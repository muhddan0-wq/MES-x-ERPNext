"""Rule-based OEE loss analytics and suggestions (Phase 9).

Pure Python (standard library only, no Frappe, no mes_oee import). Input is the mes_oee engine's output for a
simulation session as oee.py assembles it (per station and plant summaries with their loss buckets from
oee_feed.buckets) plus the simulator's own breakdown and setup episodes and the quantities per operation.
Every figure is taken from that input; nothing is estimated beyond the arithmetic shown in each suggestion.

The output is deterministic: the same input gives the same analytics and the same suggestions in the same order
(sorted by plant OEE points lost, then rule, then workstation). Each suggestion carries the `figures` it cites.

Definitions used here:
  OEE points lost   = loss seconds / planned production time x 100 (see oee_feed); the points of all losses plus
                      the OEE in points add up to 100. A suggestion gives both the machine's points (its own planned
                      time) and the plant points (the plant's planned time): suggestions are ranked by plant points,
                      so a short loss on a machine with little planned time does not outrank a big loss elsewhere.
  share of lost     = a loss's points / (100 - OEE points).
  MTTR              = mean time from breakdown to recovery (waiting for repair + repairing) over closed episodes.
  MTBF              = operating (RUNNING) time / number of breakdowns that started in the window.
  setup share       = time in SETUP / all time of the window.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Iterable

from erpsim_session import machine_state as ms

MIN_POINTS = 1.0            # a loss smaller than this many OEE points makes no suggestion
SLOW_REPAIR_MIN = 15.0      # MTTR at or above this many minutes -> review the repair procedure
WAITING_SHARE = 0.5         # waiting for repair above this share of breakdown time -> maintenance response
FREQUENT_FAILURES = 2       # this many breakdowns or more -> preventive maintenance
OVER_ALLOWANCE = " (over allowance)"

BREAKDOWN = "breakdown"
SETUP = "setup"
MATERIAL = "material"
BLOCKED = "blocked"
QUALITY_HOLD = "quality_hold"
IDLE = "idle"
OTHER = "other"
GROUP_OF_STATE = {ms.DOWN: BREAKDOWN, ms.REPAIRING: BREAKDOWN, ms.SETUP: SETUP, ms.STARVED: MATERIAL,
                  ms.BLOCKED: BLOCKED, ms.QUALITY_HOLD: QUALITY_HOLD, ms.IDLE: IDLE, ms.OFFLINE: IDLE}
GROUP_LABEL = {BREAKDOWN: "Breakdowns", SETUP: "Setup over allowance", MATERIAL: "Starved (material)",
               BLOCKED: "Blocked (downstream)", QUALITY_HOLD: "Quality holds", IDLE: "Unplanned idle",
               OTHER: "Other stops", "performance": "Speed loss", "quality": "Quality loss (rejects)"}


# --------------------------------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------------------------------
def parse_reason(reason: str | None) -> tuple[str | None, str | None, bool]:
    """'SETUP/changeover (over allowance)' -> ('SETUP', 'changeover', True)."""
    if not reason:
        return None, None, False
    over = reason.endswith(OVER_ALLOWANCE)
    core = reason[:-len(OVER_ALLOWANCE)] if over else reason
    state, _, cause = core.partition("/")
    if state not in ms.STATES:
        return None, None, over
    return state, cause or None, over


def reason_label(reason: str) -> str:
    state, cause, over = parse_reason(reason)
    if state is None:
        return reason
    label = ms.CAUSE_LABELS.get(cause or "", cause or "unspecified")
    return f"{state.replace('_', ' ').title()}: {label}{' (over allowance)' if over else ''}"


def group_of(loss: dict) -> str:
    if loss.get("kind") in ("performance", "quality"):
        return loss["kind"]
    state, _, _ = parse_reason(loss.get("reason"))
    return GROUP_OF_STATE.get(state, OTHER)


def _r(x: float | None, nd: int = 1) -> float | None:
    return None if x is None else round(float(x), nd)


def _pct(x: float | None) -> str:
    return "n/a" if x is None else f"{100 * x:.1f}%"


def _min(seconds: float | None) -> float | None:
    return None if seconds is None else round(float(seconds) / 60.0, 1)


def state_episodes(events: Iterable[dict], state: str, now_elapsed: float) -> list[dict]:
    """Each stay of a machine in `state`: {workstation, cause, start, seconds, open}, in simulation seconds.
    `events` are machine events (workstation, to_state, cause, sim_elapsed_seconds, seq); every machine starts
    the session in the implicit IDLE state. A stay that has not ended runs to `now_elapsed`."""
    ms.check_state(state)
    now = max(float(now_elapsed or 0.0), 0.0)
    cur: dict[str, tuple[str, str | None, float]] = {}
    out: list[dict] = []
    for e in sorted(events, key=lambda x: int(x.get("seq") or 0)):
        ws = e["workstation"]
        at = min(float(e.get("sim_elapsed_seconds") or 0.0), now)
        prev = cur.get(ws, (ms.INITIAL_STATE, ms.INITIAL_CAUSE, 0.0))
        if prev[0] == state:
            out.append({"workstation": ws, "cause": prev[1], "start": prev[2], "seconds": round(at - prev[2], 3),
                        "open": False})
        cur[ws] = (e["to_state"], e.get("cause"), at)
    for ws, (st, cause, since) in cur.items():
        if st == state:
            out.append({"workstation": ws, "cause": cause, "start": since, "seconds": round(now - since, 3),
                        "open": True})
    return sorted(out, key=lambda x: (x["start"], x["workstation"]))


# --------------------------------------------------------------------------------------------------
# Analytics
# --------------------------------------------------------------------------------------------------
def top_losses(plant: dict, n: int = 5) -> list[dict]:
    """The plant's biggest losses with their OEE points and share of the lost points."""
    b = plant["buckets"]
    lost = 100.0 - (b["oee_points"] if b["oee_points"] is not None else 0.0)
    rows = sorted((l for l in b["losses"] if (l["seconds"] or 0) > 1e-6 and l["points"] is not None),
                  key=lambda l: (-l["seconds"], l["reason"]))[:n]
    return [{"reason": l["reason"], "label": reason_label(l["reason"]), "kind": l["kind"], "group": group_of(l),
             "minutes": _min(l["seconds"]), "points": _r(l["points"], 2),
             "share_of_lost_pct": _r(100.0 * l["points"] / lost, 1) if lost > 1e-9 else None} for l in rows]


def loss_groups(buckets: dict) -> dict[str, dict]:
    """Losses of one station (or the plant) added up by group (breakdown, setup, material, ...)."""
    out: dict[str, dict] = {}
    for l in buckets["losses"]:
        if (l["seconds"] or 0) <= 1e-6:
            continue
        g = out.setdefault(group_of(l), {"seconds": 0.0, "points": 0.0, "reasons": []})
        g["seconds"] += l["seconds"]
        g["points"] += l["points"] or 0.0
        g["reasons"].append(l["reason"])
    for g in out.values():
        g["seconds"], g["points"] = round(g["seconds"], 3), round(g["points"], 3)
    return out


def worst_machine(stations: list[dict]) -> dict | None:
    """The station with the lowest OEE (ties: the larger planned time, then the name), with its biggest loss."""
    ranked = [s for s in stations if s.get("oee") is not None and s["buckets"]["planned_production_time_s"] > 0]
    if not ranked:
        return None
    s = min(ranked, key=lambda s: (s["oee"], -s["buckets"]["planned_production_time_s"], s["workstation"]))
    groups = loss_groups(s["buckets"])
    big = max(groups.items(), key=lambda kv: (kv[1]["seconds"], kv[0]), default=None)
    return {"workstation": s["workstation"], "oee": s["oee"], "availability": s["availability"],
            "performance": s["performance"], "quality": s["quality"],
            "biggest_loss": None if big is None else {"group": big[0], "label": GROUP_LABEL.get(big[0], big[0]),
                                                      "minutes": _min(big[1]["seconds"]),
                                                      "points": _r(big[1]["points"], 2)}}


def reliability(stations: list[dict], episodes: list[dict]) -> list[dict]:
    """MTBF / MTTR per station from the breakdown episodes (monitor's breakdown_episodes)."""
    by_ws: dict[str, list[dict]] = defaultdict(list)
    for e in episodes:
        by_ws[e["workstation"]].append(e)
    out = []
    for s in stations:
        eps = by_ws.get(s["workstation"], [])
        if not eps:
            continue
        closed = [e for e in eps if e.get("phase") == "CLOSED"]
        op = s["buckets"]["operating_time_s"]
        total = sum(float(e.get("total") or 0) for e in eps)
        wait = sum(float(e.get("waiting") or 0) for e in eps)
        g = loss_groups(s["buckets"]).get(BREAKDOWN, {"points": 0.0, "seconds": 0.0})
        out.append({
            "workstation": s["workstation"], "failures": len(eps), "closed": len(closed),
            "causes": sorted({e.get("cause") or "unspecified" for e in eps}),
            "downtime_min": _min(total), "waiting_min": _min(wait), "repairing_min": _min(total - wait),
            "mttr_min": _min(sum(float(e["total"]) for e in closed) / len(closed)) if closed else None,
            "mean_wait_min": _min(sum(float(e["waiting"]) for e in closed) / len(closed)) if closed else None,
            "mtbf_min": _min(op / len(eps)),
            "points": _r(g["points"], 2),
        })
    return sorted(out, key=lambda r: (-(r["points"] or 0), r["workstation"]))


def setup_analysis(stations: list[dict], setups: list[dict], allowance_min: float) -> list[dict]:
    """Setup time per station: count, minutes, share of the window, against the per-setup allowance."""
    by_ws: dict[str, list[dict]] = defaultdict(list)
    for e in setups:
        by_ws[e["workstation"]].append(e)
    allow_s = float(allowance_min) * 60.0
    out = []
    for s in stations:
        eps = by_ws.get(s["workstation"], [])
        if not eps:
            continue
        secs = sum(e["seconds"] for e in eps)
        over = [e for e in eps if e["seconds"] > allow_s + 1e-6]
        all_t = s["buckets"]["all_time_s"]
        g = loss_groups(s["buckets"]).get(SETUP, {"points": 0.0, "seconds": 0.0})
        out.append({"workstation": s["workstation"], "setups": len(eps), "setup_min": _min(secs),
                    "mean_setup_min": _min(secs / len(eps)), "allowance_min": float(allowance_min),
                    "share_pct": _r(100.0 * secs / all_t, 1) if all_t > 0 else None,
                    "over_allowance": len(over), "loss_min": _min(g["seconds"]), "points": _r(g["points"], 2),
                    "causes": sorted({e.get("cause") or "unspecified" for e in eps})})
    return sorted(out, key=lambda r: (-(r["points"] or 0), r["workstation"]))


def quality_by_operation(operations: list[dict], stations: list[dict]) -> list[dict]:
    """Rejects per Work Order operation, with the quality points lost on its machine."""
    q_pts = {s["workstation"]: next((l["points"] for l in s["buckets"]["losses"] if l["kind"] == "quality"), None)
             for s in stations}
    rows = []
    for o in operations:
        good, rej = float(o.get("good") or 0), float(o.get("rejected") or 0)
        if good + rej <= 0:
            continue
        rows.append({"work_order": o["work_order"], "operation_idx": o.get("idx"), "operation": o.get("operation"),
                     "workstation": o.get("workstation"), "good": good, "rejected": rej,
                     "reject_rate_pct": round(100.0 * rej / (good + rej), 1),
                     "machine_quality_points": _r(q_pts.get(o.get("workstation")), 2)})
    return sorted(rows, key=lambda r: (-r["rejected"], -r["reject_rate_pct"], r["work_order"], r["operation_idx"] or 0))


# --------------------------------------------------------------------------------------------------
# Suggestions
# --------------------------------------------------------------------------------------------------
def _suggestion(rule: str, ws: str | None, lost: float | None, message: str, action: str, **figures) -> dict:
    return {"rule": rule, "workstation": ws, "points": _r(lost, 2), "plant_points": figures.get("plant_points"),
            "message": message, "action": action, "text": f"{message} -> {action}", "figures": figures}


def _plant_pts(seconds: float | None, plant: dict) -> float | None:
    ppt = ((plant or {}).get("buckets") or {}).get("planned_production_time_s") or 0
    return None if seconds is None or ppt <= 0 else round(100.0 * seconds / ppt, 2)


def _cost(g: dict, plant: dict) -> str:
    """'12.5 OEE points (8.1 plant points)'."""
    pp = _plant_pts(g["seconds"], plant)
    return f"{g['points']:.1f} OEE points" + ("" if pp is None else f" ({pp:.1f} plant points)")


def _reason_minutes(buckets: dict, group: str) -> dict[str, float]:
    out: dict[str, float] = {}
    for l in buckets["losses"]:
        if group_of(l) == group and (l["seconds"] or 0) > 1e-6:
            out[reason_label(l["reason"])] = _min(l["seconds"])
    return out


def suggestions(stations: list[dict], plant: dict, rel: list[dict], setups: list[dict], quality: list[dict],
                allowance_min: float) -> list[dict]:
    out: list[dict] = []
    rel_by = {r["workstation"]: r for r in rel}
    set_by = {r["workstation"]: r for r in setups}
    for s in stations:
        ws, b = s["workstation"], s["buckets"]
        groups = loss_groups(b)

        g = groups.get(BREAKDOWN)
        if g and g["points"] >= MIN_POINTS:
            r = rel_by.get(ws, {})
            parts = []
            if r.get("downtime_min") and (r.get("waiting_min") or 0) > WAITING_SHARE * r["downtime_min"]:
                parts.append(f"{r['waiting_min']:g} of {r['downtime_min']:g} min was waiting for repair: "
                             "speed up the maintenance response")
            if r.get("mttr_min") is not None and r["mttr_min"] >= SLOW_REPAIR_MIN:
                parts.append("review the repair procedure and spare parts")
            if (r.get("failures") or 0) >= FREQUENT_FAILURES:
                parts.append(f"{r['failures']} failures: plan preventive maintenance")
            action = "; ".join(parts) or "log the failure causes and watch for repeats"
            mttr = "n/a (still down)" if r.get("mttr_min") is None else f"{r['mttr_min']:g} min"
            out.append(_suggestion(
                "BREAKDOWNS", ws, g["points"],
                f"{ws}: breakdowns cost {_cost(g, plant)} ({_min(g['seconds']):g} min, "
                f"{r.get('failures', 0)} failure(s)); MTTR {mttr}, MTBF {r.get('mtbf_min', 'n/a')} min of running",
                action, points=_r(g["points"], 2), plant_points=_plant_pts(g["seconds"], plant),
                minutes=_min(g["seconds"]), failures=r.get("failures"),
                mttr_min=r.get("mttr_min"), mtbf_min=r.get("mtbf_min"), waiting_min=r.get("waiting_min"),
                causes=r.get("causes"), reasons=_reason_minutes(b, BREAKDOWN)))

        g = groups.get(SETUP)
        if g and g["points"] >= MIN_POINTS:
            r = set_by.get(ws, {})
            out.append(_suggestion(
                "SETUP", ws, g["points"],
                f"{ws}: setup beyond the {allowance_min:g} min allowance cost {_cost(g, plant)} "
                f"({_min(g['seconds']):g} min lost; {r.get('setups', 0)} setup(s), {r.get('setup_min', 0):g} min in "
                f"setup = {r.get('share_pct', 0):g}% of the time; {r.get('over_allowance', 0)} over the allowance)",
                "shorten changeovers (prepare tools and material while running, SMED) or review the allowance",
                points=_r(g["points"], 2), plant_points=_plant_pts(g["seconds"], plant), loss_min=_min(g["seconds"]),
                setups=r.get("setups"),
                setup_min=r.get("setup_min"), share_pct=r.get("share_pct"), allowance_min=allowance_min,
                over_allowance=r.get("over_allowance"), reasons=_reason_minutes(b, SETUP)))

        for group, rule, action in (
                (MATERIAL, "STARVED", "secure material supply to the machine (kitting, earlier transfer, reorder levels)"),
                (BLOCKED, "BLOCKED", "relieve the downstream bottleneck or add buffer space after this machine"),
                (QUALITY_HOLD, "QUALITY_HOLDS", "find and remove the root cause of the quality holds"),
                (IDLE, "UNPLANNED_IDLE", "schedule the next job before the current one ends, or record planned "
                                         "idle as no_work / OFFLINE when there is no work"),
                (OTHER, "OTHER_STOPS", "record a reason for these stops")):
            g = groups.get(group)
            if g and g["points"] >= MIN_POINTS:
                reasons = _reason_minutes(b, group)
                out.append(_suggestion(
                    rule, ws, g["points"],
                    f"{ws}: {GROUP_LABEL[group].lower()} cost {_cost(g, plant)} ({_min(g['seconds']):g} min: "
                    + ", ".join(f"{k} {v:g} min" for k, v in reasons.items()) + ")",
                    action, points=_r(g["points"], 2), plant_points=_plant_pts(g["seconds"], plant),
                    minutes=_min(g["seconds"]), reasons=reasons))

        units = int(s.get("total_units") or 0)
        items = s.get("items") or {}
        icts = {k: v.get("ideal_cycle_time_s") for k, v in items.items()}
        srcs = sorted({v.get("standard_source") or "unknown" for v in items.values()})
        g = groups.get("performance")
        if g and g["points"] >= MIN_POINTS and units:
            actual = b["operating_time_s"] / units
            out.append(_suggestion(
                "SPEED", ws, g["points"],
                f"{ws}: running slower than the ideal cycle cost {_cost(g, plant)} "
                f"(Performance {_pct(s.get('performance'))}; {units} units in {_min(b['operating_time_s']):g} min "
                f"running = {actual:.0f} s/unit against ideal "
                + ", ".join(f"{k} {v:g} s" for k, v in icts.items() if v is not None) + ")",
                "look for minor stops and reduced speed while RUNNING, or check that the ideal cycle time is realistic",
                points=_r(g["points"], 2), plant_points=_plant_pts(g["seconds"], plant),
                performance=_r(s.get("performance"), 4), units=units,
                actual_cycle_s=round(actual, 1), ideal_cycle_s=icts, standard_source=srcs))
        if s.get("performance") is not None and s["performance"] > 1.0 + 1e-9:
            out.append(_suggestion(
                "PERFORMANCE_OVER_100", ws, None,
                f"{ws}: Performance is {_pct(s['performance'])} (over 100 %, not capped): {units} units in "
                f"{_min(b['operating_time_s']):g} min running against ideal "
                + ", ".join(f"{k} {v:g} s" for k, v in icts.items() if v is not None) + f" from {', '.join(srcs)}",
                "check the ideal cycle time (it is slower than the machine really is) or how units are recorded",
                performance=_r(s["performance"], 4), units=units, ideal_cycle_s=icts, standard_source=srcs))
        if s.get("performance") is None and units:
            missing = sorted(k for k, v in icts.items() if v is None)
            out.append(_suggestion(
                "MISSING_IDEAL_CYCLE_TIME", ws, None,
                f"{ws}: no ideal cycle time for {', '.join(missing) or 'its items'}, so Performance and OEE are not "
                "calculated", "add an OEE Cycle Standard, or a routing operation time on the Work Order",
                items=missing))

        g = groups.get("quality")
        if g and g["points"] >= MIN_POINTS:
            hot = next((q for q in quality if q["workstation"] == ws and q["rejected"] > 0), None)
            where = (f"worst operation {hot['work_order']} op {hot['operation_idx']} {hot['operation']}: "
                     f"{hot['rejected']:g} of {hot['good'] + hot['rejected']:g} rejected ({hot['reject_rate_pct']:g}%)"
                     if hot else "")
            out.append(_suggestion(
                "QUALITY", ws, g["points"],
                f"{ws}: rejects cost {_cost(g, plant)} (Quality {_pct(s.get('quality'))}, "
                f"{s.get('rejected_units', 0)} of {units} units rejected{'; ' + where if where else ''})",
                "root-cause the defects at this operation (first-article check, SPC on the critical dimension)",
                points=_r(g["points"], 2), plant_points=_plant_pts(g["seconds"], plant),
                quality=_r(s.get("quality"), 4), rejected=s.get("rejected_units"),
                units=units, hotspot=hot))

        if "No machine state" in (b.get("planned_downtime_by_reason_s") or {}) or any(
                l["reason"] == "No machine state" for l in b["losses"]):
            out.append(_suggestion("UNKNOWN_STATE", ws, None, f"{ws}: part of the window has no machine state",
                                   "check that the machine's events cover the whole session"))

    data_rules = [x for x in out if x["points"] is None]
    ranked = sorted((x for x in out if x["points"] is not None),
                    key=lambda x: (-(x["plant_points"] if x["plant_points"] is not None else x["points"]),
                                   -x["points"], x["rule"], x["workstation"] or ""))
    return ranked + sorted(data_rules, key=lambda x: (x["rule"], x["workstation"] or ""))


def analyse(stations: list[dict], plant: dict, *, breakdowns: list[dict], setups: list[dict],
            operations: list[dict], allowance_min: float) -> dict:
    """All Phase 9 analytics for one session: top losses, worst machine, MTBF/MTTR, setup share against the
    allowance, quality by operation, and the ordered suggestions."""
    rel = reliability(stations, breakdowns)
    st = setup_analysis(stations, setups, allowance_min)
    qual = quality_by_operation(operations, stations)
    return {
        "top_losses": top_losses(plant),
        "loss_groups": {k: {**v, "label": GROUP_LABEL.get(k, k)} for k, v in sorted(loss_groups(plant["buckets"]).items(),
                                                                                    key=lambda kv: -kv[1]["seconds"])},
        "worst_machine": worst_machine(stations),
        "reliability": rel,
        "setup": st,
        "quality_by_operation": qual,
        "quality_hotspot": qual[0] if qual and qual[0]["rejected"] > 0 else None,
        "suggestions": suggestions(stations, plant, rel, st, qual, allowance_min),
        "rules": {"min_points": MIN_POINTS, "slow_repair_min": SLOW_REPAIR_MIN, "waiting_share": WAITING_SHARE,
                  "frequent_failures": FREQUENT_FAILURES},
    }
