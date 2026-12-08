"""Read-only figures for the MES OEE board (overview tiles and workstation detail).

Framework-free like ``plant.py``. Nothing here adds a formula: every figure is the unchanged engine
(``calculate_oee``) run on a smaller window, and the window total is ``plant.compute_oee`` itself.

* **Series.** For a one-day window, one engine run per clock hour of each workstation's shift
  (``[max(hour, shift start), min(hour + 1 h, shift end))``, breaks and Downtime Entries as for the
  day). For a longer window, one point per day (the day results ``compute_oee`` already makes).
  A planned allowance (``OEE Downtime Rule.max_planned_minutes``) applies per occurrence *inside
  each hour*, so a planned stop that crosses an hour boundary can make the hours add up to slightly
  more planned time than the day figure. The day / window figure is the reference.
* **Current state.** What the MES knows from ERPNext records up to ``as_of``: a Job Card time log
  with no end -> running; otherwise the latest of the last time log end and the last Downtime Entry
  end -> idle since then, or stopped for that Downtime Entry's reason while it lasts. Nothing logged in
  the read range -> no data.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, time, timedelta
from typing import Any

from .engine.calc import calculate_oee
from .plant import (build_config, build_events, compute_oee, days_between, downtime_records, shift_for_day,
                    to_dt, to_time, unit_ideals)

SERIES_KEYS = ("planned_production_time_s", "operating_time_s", "total_units", "good_units")


def _ratio(num, den):
    return None if num is None or not den else num / den


def _point(label: str, start: datetime, end: datetime, sums: dict, ideal: float | None) -> dict:
    a = _ratio(sums["operating_time_s"], sums["planned_production_time_s"])
    p = _ratio(ideal, sums["operating_time_s"])
    q = _ratio(sums["good_units"], sums["total_units"])
    return {"label": label, "start": start.isoformat(sep=" "), "end": end.isoformat(sep=" "),
            **{k: sums[k] for k in SERIES_KEYS}, "rejected_units": sums["total_units"] - sums["good_units"],
            "ideal_time_s": ideal, "availability": a, "performance": p, "quality": q,
            "oee": None if None in (a, p, q) else a * p * q}


def hour_buckets(shift_start: datetime, shift_end: datetime, as_of: datetime) -> list[tuple[datetime, datetime]]:
    """Clock-hour slices of a shift, up to as_of (a slice that has not started is left out)."""
    out = []
    h = shift_start.replace(minute=0, second=0, microsecond=0)
    while h < shift_end:
        a, b = max(h, shift_start), min(h + timedelta(hours=1), shift_end)
        if a < as_of and b > a:
            out.append((a, b))
        h += timedelta(hours=1)
    return out


def current_state(workstation: str, logs: list[dict], downtime: list[dict], as_of: datetime,
                  jobs: dict[str, dict]) -> dict[str, Any]:
    """The workstation's state as ERPNext records it, at as_of."""
    open_logs, last_log = [], None
    for r in logs:
        s = to_dt(r.get("from_time"))
        if s is None or s > as_of:
            continue
        e = to_dt(r.get("to_time"))
        if e is None or e > as_of:
            open_logs.append((s, r))
        elif last_log is None or e > last_log[0]:
            last_log = (e, r)
    downs = [(to_dt(d.get("from_time")), to_dt(d.get("to_time")), d) for d in downtime]
    downs = [(s, e, d) for s, e, d in downs if s is not None and s <= as_of]

    def job(r):
        jc = jobs.get(r.get("job_card")) or {}
        return {"job_card": r.get("job_card"), "work_order": r.get("work_order") or jc.get("work_order"),
                "operation": jc.get("operation"), "item_code": r.get("item_code"),
                "for_quantity": jc.get("for_quantity"), "completed_qty": jc.get("total_completed_qty")}

    if open_logs:
        s, r = min(open_logs, key=lambda x: x[0])
        return {"state": "running", "reason": None, "since": s.isoformat(sep=" "),
                "seconds": (as_of - s).total_seconds(), "job": job(r)}
    ongoing = [(s, e, d) for s, e, d in downs if e is None or e > as_of]
    if ongoing:
        s, _e, d = max(ongoing, key=lambda x: x[0])
        r = last_log[1] if last_log else None
        return {"state": "stopped", "reason": d.get("stop_reason") or "Other", "since": s.isoformat(sep=" "),
                "seconds": (as_of - s).total_seconds(), "ref": d.get("name"), "job": job(r) if r else None}
    ends = [(last_log[0], "log", last_log[1])] if last_log else []
    ends += [(e, "down", d) for _s, e, d in downs if e is not None]
    if not ends:
        return {"state": "no_data", "reason": None, "since": None, "seconds": None, "job": None}
    e, kind, row = max(ends, key=lambda x: x[0])
    r = last_log[1] if last_log else None
    out = {"state": "idle", "reason": None, "since": e.isoformat(sep=" "), "seconds": (as_of - e).total_seconds(),
           "job": job(r) if r else None}
    if kind == "down":
        out["after"] = row.get("stop_reason") or "Other"
    return out


def compute_board(*, from_date: date, to_date: date, as_of: datetime, workstations: list[dict],
                  working_hours: list[dict], holidays: dict[str, set], logs: list[dict], downtime: list[dict],
                  settings: dict, standards: list[dict], rules: list[dict],
                  jobs: dict[str, dict] | None = None) -> dict[str, Any]:
    """``compute_oee`` for the window, plus per-station ``series`` / ``current`` and a plant ``series``."""
    jobs = jobs or {}
    out = compute_oee(from_date=from_date, to_date=to_date, as_of=as_of, workstations=workstations,
                      working_hours=working_hours, holidays=holidays, logs=logs, downtime=downtime,
                      settings=settings, standards=standards, rules=rules, include_days=True)
    day_list = days_between(from_date, to_date)
    bucket = "hour" if len(day_list) == 1 else "day"
    out["bucket"] = bucket

    jc_rows = {}
    for r in logs:
        jc_rows.setdefault(r.get("job_card"), r)
    cfg, _sources = build_config(settings, standards, rules, list(jc_rows.values()))
    logs = unit_ideals(logs, _sources)                  # each operation's own ideal, as compute_oee
    default = None
    if settings.get("default_shift_start") and settings.get("default_shift_end"):
        default = (to_time(settings["default_shift_start"]), to_time(settings["default_shift_end"]))
    hours_by_ws: dict[str, list[dict]] = defaultdict(list)
    for h in working_hours:
        hours_by_ws[h.get("parent")].append(h)
    logs_by_ws: dict[str, list[dict]] = defaultdict(list)
    for r in logs:
        if r.get("workstation"):
            logs_by_ws[r["workstation"]].append(r)
    down_by_ws: dict[str, list[dict]] = defaultdict(list)
    for d in downtime:
        if d.get("workstation"):
            down_by_ws[d["workstation"]].append(d)
    down = downtime_records(downtime)
    range_start = datetime.combine(from_date, time()) - timedelta(days=1)

    plant_pts: dict[str, dict] = {}
    for st in out["stations"]:
        ws = st["workstation"]
        days = st.pop("days", []) or []
        series = []
        if bucket == "day":
            for d in days:
                sums = {k: d[k] for k in SERIES_KEYS}
                series.append(_point(d["date"], to_dt(d["window_start"]), to_dt(d["window_end"]), sums,
                                     d.get("ideal_time_s")))
        else:
            events, _issues = build_events(ws, logs_by_ws.get(ws, []), range_start, as_of)
            calculated = {d["date"] for d in days}
            for day in day_list:
                if day.isoformat() not in calculated:
                    continue                      # holiday, no shift, or not started: as compute_oee
                shift = shift_for_day(day, hours_by_ws.get(ws, []), default)
                for a, b in hour_buckets(shift.start, shift.end, as_of):
                    res = calculate_oee(ws, a, b, events, cfg, breaks=shift.breaks, downtime=down,
                                        as_of=as_of if as_of < b else None)
                    sums = {k: getattr(res, k) for k in SERIES_KEYS}
                    series.append(_point(a.strftime("%H:00"), a, b, sums, res.ideal_time_s))
        st["series"] = series
        st["current"] = current_state(ws, logs_by_ws.get(ws, []), down_by_ws.get(ws, []), as_of, jobs)
        for pnt in series:
            agg = plant_pts.setdefault(pnt["label"], {"start": pnt["start"], "end": pnt["end"],
                                                      **{k: 0.0 for k in SERIES_KEYS},
                                                      "ideal": 0.0, "p_op": 0.0})
            agg["start"], agg["end"] = min(agg["start"], pnt["start"]), max(agg["end"], pnt["end"])
            for k in SERIES_KEYS:
                agg[k] += pnt[k]
            if pnt["ideal_time_s"] is not None:          # as plant_summary: P only where the ideal is known
                agg["ideal"] += pnt["ideal_time_s"]
                agg["p_op"] += pnt["operating_time_s"]
    plant_series = []
    for label in sorted(plant_pts, key=lambda k: plant_pts[k]["start"]):
        agg = plant_pts[label]
        pnt = _point(label, to_dt(agg["start"]), to_dt(agg["end"]), agg, agg["ideal"] if agg["p_op"] else None)
        pnt["performance"] = _ratio(agg["ideal"], agg["p_op"]) if agg["p_op"] else None
        a, p, q = pnt["availability"], pnt["performance"], pnt["quality"]
        pnt["oee"] = None if None in (a, p, q) else a * p * q
        plant_series.append(pnt)
    out["plant"]["series"] = plant_series
    return out
