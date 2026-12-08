"""Simulator data -> mes_oee engine inputs, and the engine's output -> reconciled loss buckets (Phase 9).

Pure Python (standard library only, no Frappe and no mes_oee import), so it can be unit-tested on any host.
oee.py does the database reads, imports the unchanged mes_oee engine and calls these functions.

How the simulator is mapped onto mes_oee (owner decisions 2026-12-03):

* **Machine** = the session's ERPNext Workstation; **STATE** events come from `machine.oee_events` (Phase 4 mapping,
  unchanged), with its DowntimeRules (OFFLINE, IDLE/no_work, IDLE/session_start planned; SETUP planned up to the
  setup allowance; everything else a loss).
* **Units**: each workflow `produce` event (good `qty` + `rejected_qty` on one operation's workstation, at the
  event's simulation time) becomes one mes_oee UNIT event per unit, `good` True / False, item = the Work Order's
  production item (what the Job Card makes). Units carry a distinct `serial_no` so that the engine's duplicate
  check (same machine, time and payload) never merges two units of one produce event.
* **Ideal cycle time**: the same rule as the live mes_oee (`mes_oee.plant.build_config`): an OEE Cycle Standard if
  one exists (none on the sim: mes_oee is importable there, not installed), else Job Card `time_required` /
  `for_quantity`, i.e. the routing's operation time per unit. This module only builds the Job Card rows.
* **Planned production time**: the session window [simulation start, simulation now or `as_of`], minus planned
  stops (DowntimeRules). 2026-12-08: when `shifts` are given (work_calendar.day_shifts: the Workstation Working Hours,
  as mes_oee reads them), each machine is measured inside each day's shift clipped to the session window, with the
  gaps between working-hour rows as planned breaks, exactly as the MES's mes_oee measures it. Time outside the shift
  is not counted. A machine without a calendar (None) is measured over the whole session window.

Loss buckets (all in seconds; each also as OEE points = seconds / planned production time x 100):

    all time            = planned production time + planned downtime + planned breaks
    planned production  = operating time + availability losses (by reason)
    operating time      = ideal time + speed loss
    ideal time          = fully productive time + quality loss
    fully productive    = OEE x planned production time

Quality loss is ideal time x (1 - Quality), so that the buckets add up to the engine's own OEE exactly; with one
item per machine it equals the ideal time of the rejected units.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Iterable

PRODUCE = "produce"
SPEED_LOSS = "Speed loss (slower than ideal cycle)"
QUALITY_LOSS = "Quality loss (rejected units)"
NO_STATE = "No machine state"
EPS = 1e-6


# --------------------------------------------------------------------------------------------------
# Inputs
# --------------------------------------------------------------------------------------------------
def _iso(value) -> str | None:
    if value in (None, ""):
        return None
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value).replace(" ", "T")


def _whole(value, label: str, issues: list[dict], ref) -> int:
    q = float(value or 0)
    n = int(round(q))
    if abs(q - n) > EPS:
        issues.append({"code": "FRACTIONAL_QTY", "severity": "warning", "ref": ref,
                       "message": f"{label} {q:g} is not a whole number of units; counted as {n}"})
    if n < 0:
        raise ValueError(f"{label} {q:g} is negative ({ref})")
    return n


def unit_events(produce_events: Iterable[dict], items: dict[str, str], session: str) -> tuple[list[dict], list[dict]]:
    """Workflow `produce` events -> mes_oee UNIT event fields (one per unit), plus data issues.

    produce_events: Simulation Workflow Event rows (step, event_id, work_order, operation_idx, operation,
                    workstation, qty, rejected_qty, sim_time). Other steps are ignored.
    items:          {work_order: production_item}.
    """
    out: list[dict] = []
    issues: list[dict] = []
    for e in produce_events:
        if e.get("step") != PRODUCE:
            continue
        eid, wo, ws = e.get("event_id"), e.get("work_order"), e.get("workstation")
        if not ws:
            issues.append({"code": "UNIT_WITHOUT_MACHINE", "severity": "error", "ref": eid,
                           "message": f"produce event {eid} has no workstation; its units are excluded"})
            continue
        item = items.get(wo)
        if not item:
            issues.append({"code": "UNIT_WITHOUT_ITEM", "severity": "error", "ref": eid,
                           "message": f"produce event {eid}: Work Order {wo} has no production item; excluded"})
            continue
        good = _whole(e.get("qty"), "good qty", issues, eid)
        bad = _whole(e.get("rejected_qty"), "rejected qty", issues, eid)
        ts = _iso(e.get("sim_time"))
        for i in range(good + bad):
            ok = i < good
            out.append({"machine": ws, "event_type": "UNIT", "ts": ts, "source": "SIMULATED",
                        "event_id": f"{eid}:unit:{i}", "work_order": wo, "run_id": session,
                        "payload": {"item_code": item, "good": ok, "serial_no": f"{eid}#{i}",
                                    "operation": e.get("operation"), "operation_idx": e.get("operation_idx")}})
    return out, issues


def job_card_rows(job_cards: Iterable[dict]) -> list[dict]:
    """ERPNext Job Cards -> the rows mes_oee.plant.build_config reads (workstation, item_code, time_required,
    for_quantity). Job Cards without a workstation (not started yet) are skipped."""
    return [{"job_card": j.get("name"), "workstation": j.get("workstation"), "work_order": j.get("work_order"),
             "op_idx": int(j.get("op_idx") or 0),
             "item_code": j.get("production_item") or j.get("item_code"),
             "time_required": float(j.get("time_required") or 0), "for_quantity": float(j.get("for_quantity") or 0),
             "op_time_mins": float(j.get("op_time_mins") or 0), "op_qty": float(j.get("op_qty") or 0)}
            for j in job_cards if j.get("workstation")]


# --------------------------------------------------------------------------------------------------
# Loss buckets
# --------------------------------------------------------------------------------------------------
def planned_by_reason(segments: Iterable[dict]) -> dict[str, float]:
    """Planned downtime seconds per reason, from the engine's timeline segments (OEEResult.to_dict)."""
    out: dict[str, float] = defaultdict(float)
    for s in segments:
        if s.get("category") == "PLANNED_DOWNTIME":
            out[s.get("reason") or "Planned downtime"] += float(s.get("seconds") or 0)
    return dict(out)


def _pts(seconds: float | None, ppt: float) -> float | None:
    return None if seconds is None or ppt <= 0 else round(100.0 * seconds / ppt, 6)


def buckets(summary: dict, planned: dict[str, float] | None = None) -> dict:
    """Loss buckets for one station or the plant, from a mes_oee.plant summary (summarise / plant_summary).

    Returns the buckets, each loss in seconds and OEE points, and the reconciliation checks. Speed and quality
    losses are None when the engine could not calculate Performance (no ideal cycle time)."""
    ppt = float(summary.get("planned_production_time_s") or 0)
    op = float(summary.get("operating_time_s") or 0)
    all_t = float(summary.get("all_time_s") or 0)
    planned_down = float(summary.get("planned_downtime_s") or 0)
    breaks = float(summary.get("planned_break_s") or 0)
    avail = {k: float(v) for k, v in (summary.get("loss_by_reason_s") or {}).items() if v}
    ideal = summary.get("ideal_time_s")
    q = summary.get("quality")
    if summary.get("performance_operating_time_s") is not None:      # plant: P is based on stations with standards
        p_op = float(summary["performance_operating_time_s"])
    else:
        p_op = op
    if ideal is None:
        speed = quality = fpt = None
    else:
        ideal = float(ideal)
        speed = p_op - ideal
        quality = ideal * (1.0 - q) if q is not None else 0.0
        fpt = ideal - quality
    oee = summary.get("oee")

    losses = [{"kind": "availability", "reason": k, "seconds": v, "points": _pts(v, ppt)}
              for k, v in sorted(avail.items(), key=lambda kv: (-kv[1], kv[0]))]
    if speed is not None:
        losses.append({"kind": "performance", "reason": SPEED_LOSS, "seconds": speed, "points": _pts(speed, ppt)})
        losses.append({"kind": "quality", "reason": QUALITY_LOSS, "seconds": quality, "points": _pts(quality, ppt)})
    avail_total = sum(avail.values())

    checks = {
        "all_time": abs(all_t - (ppt + planned_down + breaks)) <= 1e-3,
        "planned_time": abs(ppt - (op + avail_total)) <= 1e-3,
    }
    if fpt is not None and p_op == op:
        checks["losses"] = abs(ppt - (fpt + avail_total + speed + quality)) <= 1e-3
        if oee is not None and ppt > 0:
            checks["oee"] = abs(fpt / ppt - oee) <= 1e-9
    return {
        "all_time_s": all_t, "planned_downtime_s": planned_down, "planned_break_s": breaks,
        "planned_downtime_by_reason_s": dict(sorted((planned or {}).items(), key=lambda kv: (-kv[1], kv[0]))),
        "planned_production_time_s": ppt, "availability_loss_s": avail_total, "operating_time_s": op,
        "speed_loss_s": speed, "ideal_time_s": ideal, "quality_loss_s": quality, "fully_productive_time_s": fpt,
        "oee_points": None if oee is None else round(100.0 * oee, 6),
        "losses": losses, "reconciled": all(checks.values()), "checks": checks,
    }


def loss_pareto(losses: Iterable[dict], top: int = 8) -> list[dict]:
    """Losses (availability by reason, speed, quality) sorted by size, with minutes, points and cumulative %.
    Negative speed loss (Performance over 100 %) is not a loss and is left out of the Pareto."""
    rows = sorted((l for l in losses if (l.get("seconds") or 0) > EPS), key=lambda l: (-l["seconds"], l["reason"]))
    if len(rows) > top:
        rest = rows[top - 1:]
        rows = rows[:top - 1] + [{"kind": "other", "reason": "Other", "seconds": sum(l["seconds"] for l in rest),
                                  "points": round(sum(l["points"] or 0 for l in rest), 6)}]
    total = sum(l["seconds"] for l in rows) or 1.0
    out, cum = [], 0.0
    for l in rows:
        cum += l["seconds"]
        out.append({"reason": l["reason"], "kind": l["kind"], "minutes": round(l["seconds"] / 60, 2),
                    "points": l["points"], "cum_pct": round(100 * cum / total, 1)})
    return out


# --------------------------------------------------------------------------------------------------
# Reconciliation with ERPNext
# --------------------------------------------------------------------------------------------------
def erp_quantities(operations: Iterable[dict], job_cards: dict[str, dict]) -> dict[str, dict]:
    """Good and rejected units per workstation as ERPNext's Job Cards hold them.

    operations: workflow_status operations (workstation, job_card, input_qty, good, rejected).
    job_cards:  {name: {total_completed_qty, process_loss_qty, for_quantity}}.
    ERPNext's Job Card process loss also carries units lost upstream, so the operation's own rejects are
    process_loss_qty - (for_quantity - input_qty) (the Phase 8 rule)."""
    out: dict[str, dict] = defaultdict(lambda: {"good": 0.0, "rejected": 0.0, "job_cards": []})
    for o in operations:
        jc = job_cards.get(o.get("job_card") or "")
        ws = o.get("workstation")
        if not jc or not ws:
            continue
        good = float(jc.get("total_completed_qty") or 0)
        if good <= EPS and float(o.get("good") or 0) <= EPS and float(o.get("rejected") or 0) <= EPS:
            continue
        upstream = float(jc.get("for_quantity") or 0) - float(o.get("input_qty") or 0)
        rej = float(jc.get("process_loss_qty") or 0) - upstream
        d = out[ws]
        d["good"] += good
        d["rejected"] += rej
        d["job_cards"].append(o.get("job_card"))
    return dict(out)


def reconcile_units(stations: Iterable[dict], erp: dict[str, dict]) -> dict:
    """Engine good / rejected units per station against ERPNext's Job Card totals."""
    rows, ok = [], True
    for s in stations:
        ws = s["workstation"]
        e = erp.get(ws, {"good": 0.0, "rejected": 0.0, "job_cards": []})
        good, rej = int(s.get("good_units") or 0), int(s.get("rejected_units") or 0)
        match = abs(good - e["good"]) <= EPS and abs(rej - e["rejected"]) <= EPS
        ok = ok and match
        rows.append({"workstation": ws, "engine_good": good, "engine_rejected": rej, "erpnext_good": e["good"],
                     "erpnext_rejected": e["rejected"], "job_cards": e["job_cards"], "match": match})
    return {"match": ok, "stations": rows}


# --------------------------------------------------------------------------------------------------
# The whole calculation (the engine modules are passed in, so this file never imports mes_oee)
# --------------------------------------------------------------------------------------------------
def _dt(value):
    import datetime as dt
    if value in (None, ""):
        return None
    if isinstance(value, dt.datetime):
        return value
    return dt.datetime.fromisoformat(str(value).replace(" ", "T"))


def windows(w_start, w_end, shifts) -> list[tuple]:
    """(start, end, breaks) measuring windows: each shift clipped to [w_start, w_end]; shifts None -> the whole window.
    A shift that does not overlap the session window is left out."""
    if shifts is None:
        return [(w_start, w_end, [])]
    out = []
    for s, e, brk in shifts:
        a, b = max(s, w_start), min(e, w_end)
        if b > a:
            out.append((a, b, list(brk or [])))
    return out


def calculate(engine, export: dict, produce: list[dict], items: dict[str, str], job_cards: list[dict], *,
              standards: Iterable[dict] = (), as_of=None, include_segments: bool = False,
              shifts: dict | None = None) -> dict:
    """Run mes_oee for every machine of a `machine.oee_events` export plus the session's produce events.

    engine:    (mes_oee.plant, mes_oee.engine.calc, mes_oee.engine.events) modules, unchanged.
    export:    machine.oee_events output (window, STATE events, DowntimeRules, workstations).
    produce:   workflow produce events; items: {work_order: production_item}; job_cards: ERPNext Job Card rows.
    Returns {stations, plant, units, cycle_standards, cfg} with each summary's loss buckets and Pareto."""
    plant, calc, mev = engine
    machines = export["workstations"]
    session = export.get("session")
    units, feed_issues = unit_events(produce, items, session)
    jc_rows = job_card_rows(job_cards)
    cfg, sources = plant.build_config({}, list(standards), export["downtime_rules"], jc_rows)
    # 2026-12-08: each unit is measured against its own operation's routing time, as the MES does
    # (mes_oee.plant.unit_ideals: only where the workstation + item has no OEE Cycle Standard)
    ideal_of = {(r["work_order"], r["op_idx"]): r["unit_ideal_s"] for r in plant.unit_ideals(jc_rows, sources)
                if r.get("unit_ideal_s") and r.get("op_idx")}
    for u in units:
        ideal = ideal_of.get((u.get("work_order"), int(u["payload"].get("operation_idx") or 0)))
        if ideal:
            u["payload"]["ideal_cycle_time_s"] = ideal
    events = [mev.MachineEvent(machine=r["machine"], event_type=r["event_type"], ts=_dt(r["ts"]), source=r["source"],
                               payload=dict(r.get("payload") or {}), event_id=r.get("event_id"),
                               work_order=r.get("work_order"), run_id=r.get("run_id"))
              for r in list(export["events"]) + units]
    ws_of = {p.get("event_id"): p.get("workstation") for p in produce}
    w_start, w_end, as_of = _dt(export["window_start"]), _dt(export["window_end"]), _dt(as_of)
    until = min(w_end, as_of) if as_of else w_end
    stations = []
    for m in machines:
        wins = windows(w_start, until, None if shifts is None else shifts.get(m))
        results = [calc.calculate_oee(m, a, b, events, cfg, breaks=brk) for a, b, brk in wins]
        segs = [seg for r in results for seg in r.to_dict()["segments"]]
        mine = [mev.Issue(i["code"], i["message"], i["severity"], i.get("ref")) for i in feed_issues
                if ws_of.get(i.get("ref")) == m]
        if not results:              # the session window holds no working time of this machine yet
            mine.append(mev.Issue("NO_WORKING_TIME", f"{m} has no working time in the session window yet", "info"))
        s = plant.summarise(m, results, mine, cfg, sources)
        s["buckets"] = buckets(s, planned_by_reason(segs))
        s["pareto"] = loss_pareto(s["buckets"]["losses"])
        s["calculated_until"] = until.isoformat()
        s["measured_windows"] = [{"start": a.isoformat(), "end": b.isoformat(), "breaks": len(brk)} for a, b, brk in wins]
        if include_segments:
            s["segments"] = segs
        stations.append(s)
    plant_sum = plant.plant_summary(stations, cfg)
    planned_all: dict[str, float] = defaultdict(float)
    for s in stations:
        for k, v in s["buckets"]["planned_downtime_by_reason_s"].items():
            planned_all[k] += v
    plant_sum["buckets"] = buckets(plant_sum, dict(planned_all))
    plant_sum["pareto"] = loss_pareto(plant_sum["buckets"]["losses"])
    unattributed = [i for i in feed_issues if ws_of.get(i.get("ref")) not in machines]
    if unattributed:
        plant_sum["issues"] = list(plant_sum.get("issues") or []) + [
            {"code": i["code"], "severity": i["severity"], "count": 1, "message": i["message"], "refs": [i.get("ref")]}
            for i in unattributed]
    return {"stations": stations, "plant": plant_sum, "units": units, "cfg": cfg,
            "cycle_standards": [{"workstation": c.machine, "item_code": c.item_code,
                                 "ideal_cycle_time_s": c.ideal_cycle_time_s,
                                 "source": sources.get((c.machine, c.item_code)), "note": c.note}
                                for c in cfg.cycle_standards if c.machine in machines]}


# --------------------------------------------------------------------------------------------------
# Sim vs MES alignment (2026-12-08): the sim's figures against the MES's mes_oee for the same window and machines
# --------------------------------------------------------------------------------------------------
ALIGN_TOLERANCE = 0.005          # 0.5 percentage points on A, P, Q and OEE
ALIGN_KEYS = ("availability", "performance", "quality", "oee")


def _pick(d: dict) -> dict:
    return {k: d.get(k) for k in ALIGN_KEYS + ("planned_production_time_s", "operating_time_s", "total_units",
                                               "good_units")}


def compare(sim: dict, mes: dict, tolerance: float = ALIGN_TOLERANCE) -> dict:
    """One machine (or the plant): the sim's figures against the MES's. Pure; returns the row with its problems."""
    problems = []
    for k in ALIGN_KEYS:
        a, b = sim.get(k), mes.get(k)
        if a is None and b is None:
            continue
        if a is None or b is None:
            problems.append(f"{k}: sim {_pct(a)}, MES {_pct(b)}")
        elif abs(a - b) > tolerance:
            problems.append(f"{k}: sim {_pct(a)}, MES {_pct(b)}")
    for side, d in (("sim", sim), ("MES", mes)):
        p = d.get("performance")
        if p is not None and p > 1.0 + 1e-9:
            problems.append(f"{side} performance {_pct(p)} is above 100 %")
    if int(sim.get("total_units") or 0) != int(mes.get("total_units") or 0):
        problems.append(f"units: sim {int(sim.get('total_units') or 0)}, MES {int(mes.get('total_units') or 0)}")
    return {"sim": _pick(sim), "mes": _pick(mes), "match": not problems, "problems": problems}


def _pct(v) -> str:
    return "-" if v is None else f"{100 * v:.1f} %"
