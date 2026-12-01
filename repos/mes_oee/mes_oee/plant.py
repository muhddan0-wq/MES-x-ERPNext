"""ERPNext records -> OEE engine inputs -> per-workstation and plant-level figures.

Framework-free on purpose: every function takes plain rows (dicts, as ``frappe.db.sql(...,
as_dict=True)`` returns them) so it can be unit-tested without a bench. ``api.py`` does the
database reads and calls ``compute_oee``.

How ERPNext data is mapped (decisions recorded in docs/OEE-ARCHITECTURE-ASSESSMENT.md, section 8):

* **Machine** = ERPNext Workstation.
* **Shift / planned production window** = the Workstation's *Working Hours* rows for each day.
  The window runs from the first row's start to the last row's end; gaps between rows are
  planned breaks (not a loss). A Workstation with no working hours uses the default shift in
  OEE Settings. Days in the Workstation's Holiday List are skipped unless something was logged.
* **Running** = the union of Job Card Time Log intervals on the Workstation. Time inside the
  shift with no time log running is an unplanned stop, reported as ``IDLE_REASON``. It has the
  lowest precedence, so a Downtime Entry covering the same time wins (and an OEE Downtime Rule can
  make that entry's reason planned, e.g. "No Work Scheduled").
* **Output** = Job Card Time Log ``completed_qty`` (good units), spread evenly over the log.
  Job Card ``process_loss_qty`` is the rejected count, placed at the end of the Job Card's last
  log. Total units = good + rejected.
* **Downtime** = ERPNext Downtime Entry (workstation, from/to time, stop reason).
* **Ideal cycle time** = OEE Cycle Standard (workstation + item, effective-dated). Optionally,
  when no standard exists for a workstation + item, Job Card ``time_required`` / ``for_quantity``
  (the BOM operation time) is used and reported as ``standard_source = "BOM operation time"``.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Any, Iterable

from .engine.calc import IDLE, UNKNOWN, UNPLANNED_DOWN, DowntimeRecord, OEEResult, calculate_oee
from .engine.config import CycleStandard, DowntimeRule, OEEConfig
from .engine.events import MANUAL, RUNNING, STATE, STOPPED, UNIT, Issue, MachineEvent

IDLE_REASON = "No job card running"
SRC_STANDARD = "OEE Cycle Standard"
SRC_BOM = "BOM operation time"
FAR_PAST = date(2000, 1, 1)


# --------------------------------------------------------------------------- helpers
def to_time(v: Any) -> time | None:
    """Frappe returns Time columns as ``timedelta``; accept that, ``time`` or 'HH:MM[:SS]'."""
    if v is None or v == "":
        return None
    if isinstance(v, time):
        return v
    if isinstance(v, timedelta):
        secs = int(v.total_seconds()) % 86400
        return time(secs // 3600, secs % 3600 // 60, secs % 60)
    parts = [int(float(p)) for p in str(v).split(":")]
    parts += [0] * (3 - len(parts))
    return time(parts[0] % 24, parts[1], parts[2])


def to_dt(v: Any) -> datetime | None:
    if v is None or v == "":
        return None
    if isinstance(v, datetime):
        return v
    if isinstance(v, date):
        return datetime.combine(v, time())
    return datetime.fromisoformat(str(v).replace("T", " ").split(".")[0])


def to_date(v: Any) -> date:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    return date.fromisoformat(str(v)[:10])


def days_between(d0: date, d1: date) -> list[date]:
    return [d0 + timedelta(days=i) for i in range((d1 - d0).days + 1)]


# --------------------------------------------------------------------------- shift
@dataclass
class DayShift:
    start: datetime
    end: datetime
    breaks: list[tuple[datetime, datetime, str]] = field(default_factory=list)
    source: str = "Workstation Working Hours"


def shift_for_day(day: date, working_hours: list[dict], default: tuple[time, time] | None) -> DayShift | None:
    """Planned window for ``day`` from Workstation Working Hour rows (gaps = planned breaks)."""
    periods = []
    for row in working_hours:
        if row.get("enabled", 1) in (0, "0", False):
            continue
        s, e = to_time(row.get("start_time")), to_time(row.get("end_time"))
        if s is None or e is None:
            continue
        ps = datetime.combine(day, s)
        pe = datetime.combine(day, e)
        if pe <= ps:                      # crosses midnight
            pe += timedelta(days=1)
        periods.append((ps, pe))
    source = "Workstation Working Hours"
    if not periods:
        if default is None:
            return None
        ps, pe = datetime.combine(day, default[0]), datetime.combine(day, default[1])
        if pe <= ps:
            pe += timedelta(days=1)
        periods, source = [(ps, pe)], "OEE Settings default shift"
    periods.sort()
    merged: list[list[datetime]] = []
    for ps, pe in periods:
        if merged and ps <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], pe)
        else:
            merged.append([ps, pe])
    breaks = [(a[1], b[0], "Between working hours") for a, b in zip(merged, merged[1:])]
    return DayShift(merged[0][0], merged[-1][1], breaks, source)


# --------------------------------------------------------------------------- events
def build_events(workstation: str, logs: list[dict], range_start: datetime,
                 as_of: datetime) -> tuple[list[MachineEvent], list[Issue]]:
    """Job Card Time Logs on one workstation -> engine events.

    ``logs`` rows: job_card, log (row name), from_time, to_time, completed_qty, item_code,
    work_order, process_loss_qty (Job Card level, repeated on each of its rows).
    """
    issues: list[Issue] = []
    events: list[MachineEvent] = []

    def ev(etype: str, ts: datetime, eid: str, wo: str | None = None, **payload) -> None:
        events.append(MachineEvent(workstation, etype, ts, source=MANUAL, payload=payload,
                                   event_id=eid, work_order=wo))

    # State before any log: machine idle (not unknown) -- a Workstation with no Job Card running
    # inside its working hours is not producing, and that is an availability loss.
    # No reason on purpose: a reason-less stop is the engine's lowest-precedence category, so
    # reported downtime (planned or not) overrides it. It is labelled IDLE_REASON in the output.
    ev(STATE, range_start - timedelta(seconds=1), f"{workstation}:IDLE0", state=STOPPED)

    intervals: list[tuple[datetime, datetime]] = []
    last_end: dict[str, tuple[datetime, dict]] = {}
    for row in logs:
        start = to_dt(row.get("from_time"))
        if start is None:
            issues.append(Issue("MISSING_TIMESTAMP", f"time log {row.get('log')} on {row.get('job_card')} has "
                                f"no from_time; excluded", "error", row.get("job_card")))
            continue
        end = to_dt(row.get("to_time"))
        if end is None:
            issues.append(Issue("OPEN_TIME_LOG", f"{row.get('job_card')} has a time log still running "
                                f"(no to_time); counted as running until {as_of:%Y-%m-%d %H:%M}", "info",
                                row.get("job_card")))
            end = max(as_of, start)
        if end < start:
            issues.append(Issue("INVALID_INTERVAL", f"time log {row.get('log')} on {row.get('job_card')} ends "
                                f"before it starts; excluded", "error", row.get("job_card")))
            continue
        intervals.append((start, end))
        jc = row.get("job_card") or "?"
        if jc not in last_end or end > last_end[jc][0]:
            last_end[jc] = (end, row)

        item = row.get("item_code")
        qty = float(row.get("completed_qty") or 0)
        n = int(round(qty))
        if abs(qty - n) > 1e-6:
            issues.append(Issue("FRACTIONAL_QTY", f"{jc} logged {qty:g} units; counted as {n}", "warning", jc))
        span = (end - start).total_seconds()
        for i in range(n):
            ts = start + timedelta(seconds=span * (i + 1) / n)
            ev(UNIT, ts, f"{jc}:{row.get('log')}:{i}", row.get("work_order"),
               item_code=item, good=True, seq=f"{jc}:{row.get('log')}:{i}")

    for jc, (end, row) in last_end.items():
        loss = float(row.get("process_loss_qty") or 0)
        n = int(round(loss))
        if abs(loss - n) > 1e-6:
            issues.append(Issue("FRACTIONAL_QTY", f"{jc} process loss {loss:g}; counted as {n}", "warning", jc))
        for i in range(n):
            ev(UNIT, end, f"{jc}:LOSS:{i}", row.get("work_order"),
               item_code=row.get("item_code"), good=False, seq=f"{jc}:LOSS:{i}")

    intervals.sort()
    merged: list[list[datetime]] = []
    for s, e in intervals:
        if merged and s < merged[-1][1]:
            issues.append(Issue("PARALLEL_JOB_CARDS", f"time logs overlap on {workstation} at "
                                f"{s:%Y-%m-%d %H:%M}; running time counted once, units from both",
                                "info", workstation))
            merged[-1][1] = max(merged[-1][1], e)
        elif merged and s == merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])
    for k, (s, e) in enumerate(merged):
        ev(STATE, s, f"{workstation}:RUN{k}", state=RUNNING)
        # An open log ends at as_of; the engine never counts time after as_of, so this is harmless.
        ev(STATE, e, f"{workstation}:STOP{k}", state=STOPPED)
    return events, issues


def downtime_records(rows: Iterable[dict]) -> list[DowntimeRecord]:
    """ERPNext Downtime Entry rows -> engine downtime records."""
    return [DowntimeRecord(machine=r.get("workstation"), start=to_dt(r.get("from_time")),
                           end=to_dt(r.get("to_time")), reason=r.get("stop_reason") or "Other",
                           source=MANUAL, ref=r.get("name"))
            for r in rows if r.get("workstation")]


# --------------------------------------------------------------------------- config
def _flag(settings: dict, key: str, default: bool) -> bool:
    """A Check field; unset (a Single that was never saved) means the default, not False."""
    v = settings.get(key)
    return default if v in (None, "") else bool(int(v))


def build_config(settings: dict, standards: list[dict], rules: list[dict],
                 job_cards: list[dict]) -> tuple[OEEConfig, dict[tuple[str, str], str]]:
    """Engine config + where each (workstation, item) standard came from."""
    cs: list[CycleStandard] = []
    source: dict[tuple[str, str], str] = {}
    for r in standards:
        if not r.get("workstation") or not r.get("item_code") or not float(r.get("ideal_cycle_time_s") or 0):
            continue
        cs.append(CycleStandard(r["workstation"], r["item_code"], float(r["ideal_cycle_time_s"]),
                                to_date(r.get("effective_from") or FAR_PAST),
                                to_date(r["effective_to"]) if r.get("effective_to") else None,
                                bool(r.get("is_assumption")), r.get("note") or ""))
        source[(r["workstation"], r["item_code"])] = SRC_STANDARD
    if _flag(settings, "use_bom_operation_time", True):
        derived: dict[tuple[str, str], float] = {}
        for jc in job_cards:
            key = (jc.get("workstation"), jc.get("item_code"))
            mins, qty = float(jc.get("time_required") or 0), float(jc.get("for_quantity") or 0)
            if not all(key) or key in source or mins <= 0 or qty <= 0:
                continue
            ct = mins * 60 / qty
            derived[key] = min(ct, derived.get(key, ct))     # fastest planned rate = the ideal
        for (ws, item), ct in derived.items():
            cs.append(CycleStandard(ws, item, ct, FAR_PAST, None, False,
                                    "derived from Job Card time_required / for_quantity"))
            source[(ws, item)] = SRC_BOM
    dr = [DowntimeRule(r["reason"], bool(int(r.get("planned") or 0)),
                       float(r["max_planned_minutes"]) if r.get("max_planned_minutes") else None,
                       r.get("category") or "")
          for r in rules if r.get("reason")]

    def f(key: str, default: float) -> float:
        v = settings.get(key)
        return float(v) / 100 if v not in (None, "") else default

    cfg = OEEConfig(cycle_standards=cs, downtime_rules=dr,
                    target_oee=f("target_oee", 0.85), target_availability=f("target_availability", 0.90),
                    target_performance=f("target_performance", 0.95), target_quality=f("target_quality", 0.99),
                    unknown_time_is_loss=_flag(settings, "unknown_time_is_loss", True))
    return cfg, source


# --------------------------------------------------------------------------- aggregation
SUM_KEYS = ("all_time_s", "planned_break_s", "planned_downtime_s", "planned_production_time_s",
            "unplanned_downtime_s", "operating_time_s", "total_units", "good_units")


def _ratio(num: float | None, den: float) -> float | None:
    return None if num is None or not den else num / den


def _issue_summary(issues: Iterable[Issue], limit: int = 25) -> list[dict]:
    grouped: dict[str, dict] = {}
    for i in issues:
        g = grouped.setdefault(i.code, {"code": i.code, "severity": i.severity, "count": 0,
                                        "message": i.message, "refs": []})
        g["count"] += 1
        if i.ref and i.ref not in g["refs"] and len(g["refs"]) < 10:
            g["refs"].append(i.ref)
    order = {"error": 0, "warning": 1, "info": 2}
    return sorted(grouped.values(), key=lambda g: (order.get(g["severity"], 3), g["code"]))[:limit]


def _loss_by_reason(results: Iterable[OEEResult], unknown_is_loss: bool) -> dict[str, float]:
    """Unplanned (availability-loss) seconds per reason, from engine segments."""
    out: dict[str, float] = defaultdict(float)
    cats = {UNPLANNED_DOWN, IDLE} | ({UNKNOWN} if unknown_is_loss else set())
    for r in results:
        for s in r.segments:
            if s.category == IDLE:
                out[IDLE_REASON] += s.seconds
            elif s.category in cats:
                out[s.reason or s.category] += s.seconds
    return dict(out)


def summarise(name: str, results: list[OEEResult], extra_issues: list[Issue], cfg: OEEConfig,
              sources: dict[tuple[str, str], str], days: list[dict] | None = None) -> dict[str, Any]:
    """Add up one workstation's per-day engine results. Ratios are recomputed from the sums."""
    tot = {k: sum(getattr(r, k) for r in results) for k in SUM_KEYS}
    ideal_known = all(r.ideal_time_s is not None for r in results)
    ideal = sum(r.ideal_time_s for r in results) if ideal_known else None
    good_ideal = sum(r.good_ideal_time_s for r in results) if ideal_known else None
    items: dict[str, dict] = {}
    for r in results:
        for code, o in r.items.items():
            it = items.setdefault(code, {"total": 0, "good": 0, "rejected": 0,
                                         "ideal_cycle_time_s": o.ideal_cycle_time_s,
                                         "standard_is_assumption": o.standard_is_assumption,
                                         "standard_source": sources.get((name, code))})
            it["total"] += o.total
            it["good"] += o.good
            it["rejected"] += o.rejected
    a = _ratio(tot["operating_time_s"], tot["planned_production_time_s"])
    p = _ratio(ideal, tot["operating_time_s"])
    q = _ratio(tot["good_units"], tot["total_units"])
    loss = _loss_by_reason(results, cfg.unknown_time_is_loss)
    out = {
        "workstation": name,
        **tot,
        "rejected_units": tot["total_units"] - tot["good_units"],
        "ideal_time_s": ideal,
        "fully_productive_time_s": good_ideal,
        "availability": a, "performance": p, "quality": q,
        "oee": None if None in (a, p, q) else a * p * q,
        "items": items,
        "loss_by_reason_s": dict(sorted(loss.items(), key=lambda kv: -kv[1])),
        "issues": _issue_summary([i for r in results for i in r.issues] + list(extra_issues)),
    }
    if days is not None:
        out["days"] = days
    return out


def plant_summary(stations: list[dict], cfg: OEEConfig) -> dict[str, Any]:
    """Plant figures from the stations' summed times and counts (never an average of ratios).

    Performance only uses stations whose ideal time is known; stations that ran without a cycle
    standard are listed in ``performance_excluded`` and flagged, never silently given 100 %.
    """
    tot = {k: sum(s[k] for s in stations) for k in SUM_KEYS}
    p_in = [s for s in stations if s["ideal_time_s"] is not None]
    p_out = [s["workstation"] for s in stations if s["ideal_time_s"] is None and s["operating_time_s"] > 0]
    ideal = sum(s["ideal_time_s"] for s in p_in) if p_in else None
    p_op = sum(s["operating_time_s"] for s in p_in)
    a = _ratio(tot["operating_time_s"], tot["planned_production_time_s"])
    p = _ratio(ideal, p_op)
    q = _ratio(tot["good_units"], tot["total_units"])
    loss: dict[str, float] = defaultdict(float)
    for s in stations:
        for k, v in s["loss_by_reason_s"].items():
            loss[k] += v
    issues = []
    if p_out:
        issues.append({"code": "PERFORMANCE_PARTIAL", "severity": "warning", "count": len(p_out),
                       "message": "performance excludes stations with no ideal cycle time: " + ", ".join(p_out),
                       "refs": p_out[:10]})
    return {
        **tot,
        "rejected_units": tot["total_units"] - tot["good_units"],
        "ideal_time_s": ideal,
        "performance_operating_time_s": p_op,     # the operating time performance is based on
        "availability": a, "performance": p, "quality": q,
        "oee": None if None in (a, p, q) else a * p * q,
        "performance_excluded": p_out,
        "loss_by_reason_s": dict(sorted(loss.items(), key=lambda kv: -kv[1])),
        "issues": issues,
    }


def pareto(loss_s: dict[str, float], top: int = 6) -> list[dict]:
    """Loss seconds per reason -> [{label, value (minutes), cum_pct}] for the dashboard chart."""
    rows = [(k, v / 60) for k, v in sorted(loss_s.items(), key=lambda kv: -kv[1]) if v > 0]
    if len(rows) > top:
        rows = rows[:top - 1] + [("Other", sum(v for _, v in rows[top - 1:]))]
    total = sum(v for _, v in rows) or 1
    out, cum = [], 0.0
    for k, v in rows:
        cum += v
        out.append({"label": k, "value": round(v, 1), "cum_pct": round(100 * cum / total, 1)})
    return out


# --------------------------------------------------------------------------- whole calculation
def compute_oee(*, from_date: date, to_date: date, as_of: datetime, workstations: list[dict],
                working_hours: list[dict], holidays: dict[str, set], logs: list[dict],
                downtime: list[dict], settings: dict, standards: list[dict], rules: list[dict],
                include_days: bool = False) -> dict[str, Any]:
    """Run the engine for every workstation and day in [from_date, to_date] and add it up.

    workstations : [{name, holiday_list}]
    working_hours: [{parent, start_time, end_time, enabled}]  (Workstation Working Hour)
    holidays     : {holiday_list: {date, ...}}
    logs         : Job Card Time Log rows joined to their Job Card (see build_events)
    downtime     : Downtime Entry rows {name, workstation, from_time, to_time, stop_reason}
    """
    default = None
    if settings.get("default_shift_start") and settings.get("default_shift_end"):
        default = (to_time(settings["default_shift_start"]), to_time(settings["default_shift_end"]))

    jc_rows = {}
    for r in logs:
        jc_rows.setdefault(r.get("job_card"), r)
    cfg, sources = build_config(settings, standards, rules, list(jc_rows.values()))

    hours_by_ws: dict[str, list[dict]] = defaultdict(list)
    for h in working_hours:
        hours_by_ws[h.get("parent")].append(h)
    logs_by_ws: dict[str, list[dict]] = defaultdict(list)
    orphan = []
    for r in logs:
        (logs_by_ws[r["workstation"]] if r.get("workstation") else orphan).append(r)
    down = downtime_records(downtime)
    down_ws = {d.machine for d in down}

    names = {w["name"]: w for w in workstations}
    active = [n for n in names if hours_by_ws.get(n) or logs_by_ws.get(n) or n in down_ws]
    for n in list(logs_by_ws) + sorted(down_ws):
        if n not in names:                  # logged against a workstation we were not given
            names[n] = {"name": n}
            active.append(n)
    active = sorted(set(active))

    day_list = days_between(from_date, to_date)
    range_start = datetime.combine(from_date, time()) - timedelta(days=1)
    stations = []
    for ws in active:
        events, extra = build_events(ws, logs_by_ws.get(ws, []), range_start, as_of)
        hol = holidays.get(names[ws].get("holiday_list") or "", set())
        results, day_rows = [], []
        for day in day_list:
            shift = shift_for_day(day, hours_by_ws.get(ws, []), default)
            if shift is None:
                extra.append(Issue("NO_SHIFT", f"{ws} has no working hours and OEE Settings has no default "
                                   f"shift; {day} not calculated", "error", ws))
                continue
            if shift.start >= as_of:
                continue                   # shift has not started yet
            active_today = any(shift.start < e.ts <= shift.end for e in events if e.event_type == UNIT) or \
                any(d.start and d.start < shift.end and (d.end or as_of) > shift.start
                    for d in down if d.machine == ws)
            if day in hol and not active_today:
                continue
            if day in hol:
                extra.append(Issue("WORK_ON_HOLIDAY", f"{ws} logged work on holiday {day}", "info", ws))
            res = calculate_oee(ws, shift.start, shift.end, events, cfg, breaks=shift.breaks,
                                downtime=down, as_of=as_of if as_of < shift.end else None)
            results.append(res)
            if include_days:
                d = res.to_dict()
                d["date"] = day.isoformat()
                d["shift_source"] = shift.source
                day_rows.append(d)
        if not results:
            continue
        stations.append(summarise(ws, results, extra, cfg, sources, day_rows if include_days else None))

    plant = plant_summary(stations, cfg)
    if orphan:
        plant["issues"].append({"code": "JOB_CARD_WITHOUT_WORKSTATION", "severity": "warning",
                                "count": len({r.get("job_card") for r in orphan}),
                                "message": "time logs on Job Cards with no workstation were left out",
                                "refs": sorted({r.get("job_card") for r in orphan})[:10]})
    return {
        "window": {"from_date": from_date.isoformat(), "to_date": to_date.isoformat(),
                   "as_of": as_of.isoformat(sep=" ", timespec="seconds")},
        "targets": {"oee": cfg.target_oee, "availability": cfg.target_availability,
                    "performance": cfg.target_performance, "quality": cfg.target_quality},
        "plant": plant,
        "stations": stations,
        "downtime_pareto": pareto(plant["loss_by_reason_s"]),
    }
