"""Deterministic OEE scenario runner for the simulator (Phase 9). Standard library only.

It drives ONE Work Order of a new simulation session through setups, breakdowns, starvation, rejects and planned
stops at exact simulated times (`at_sim_seconds` on workflow_step / workflow_machine / machine_transition), so the
same scenario always gives the same OEE. The session runs at 3600x; the runner waits until the clock is past the
scenario's end and then places every event in the past, in order (the API refuses events in the future or before
the previous event). The OEE is then read with `oee(at_sim_seconds=<scenario end>)`.

`plan()` and `hand_oee()` are pure: the plan is a list of steps with their simulated times, and hand_oee computes
the expected A, P, Q and OEE from the plan alone (its own arithmetic, not mes_oee), to compare with the engine.

The "baseline" scenario, for a Work Order of Q units and operations 1..n with ideal cycle times c1..cn
(routing time_in_mins x 60 / Q, the live mes_oee rule):
  t=60 s     load, check materials, transfer materials
  op 1 (M1)  start at 10 min, 1 s later SETUP/changeover for 40 min (30 planned + 10 lost against a 30 min
             allowance), RUNNING; produce Q//2 good at 80 % speed; major breakdown:
             10 min waiting, 5 min repair; produce the rest with 1 reject at 80 % speed; complete;
             5 min IDLE/job_complete (unplanned), then OFFLINE/shift_end (planned) if M1 has no later operation
  op 2 (M2)  starts when op 1 completes (M2 was IDLE/session_start: planned); half the run at 90 % speed,
             STARVED/material_shortage 15 min, the other half; produce all Q-1 good; complete; 5 min idle; OFFLINE
  op 3 (M3)  100 % speed; produce with 1 reject; complete; stays IDLE/job_complete to the end
  op 4+      100 % speed, no losses
  end        manufacture, complete the Work Order; the window ends 10 min after the last operation
"""
from __future__ import annotations

import time
from typing import Callable

SPEED = 3600.0
SETUP_START, SETUP_END = 600, 3000        # setup runs from SETUP_START + 1 to SETUP_END + 1 (40 min)
BREAKDOWN_WAIT, REPAIR = 600, 300
STARVE = 900
IDLE_BEFORE_OFFLINE = 300
TAIL = 600
ALLOWANCE_MIN = 30.0
PLANNED_IDLE = {"session_start", "no_work"}


def plan(qty: int, icts: list[float], candidates: list[list[str]] | None = None) -> dict:
    """The baseline scenario as steps with exact simulated seconds. `icts` are the ideal cycle times (s/unit) of
    the operations in sequence; `candidates` the workstations each operation may run on (to know whether a machine
    has later work before switching it OFFLINE). Steps:
      ("wf", step, op, qty, rejected, at)      workflow_step
      ("act", op, action, at)                  workflow_machine on the operation's machine
      ("mt", op, to_state, cause, at)          machine_transition on the operation's machine (MANUAL)
    Units are whole numbers; times are whole seconds."""
    if qty < 3:
        raise ValueError("the baseline scenario needs a Work Order of 3 units or more")
    if len(icts) < 2:
        raise ValueError("the baseline scenario needs 2 operations or more")
    cands = candidates or [[f"op{i + 1}"] for i in range(len(icts))]
    steps: list[tuple] = [("wf", "load", None, None, None, 60), ("wf", "check_materials", None, None, None, 60),
                          ("wf", "transfer_materials", None, None, None, 60)]
    units: list[dict] = []
    t = 0
    inp = qty
    for k, c in enumerate(icts, start=1):
        later = {w for cs in cands[k:] for w in cs}
        offline_ok = not (set(cands[k - 1]) & later)
        if k == 1:
            # start, then set up at once (the machine is only known once the operation has started on it)
            steps += [("wf", "start_operation", 1, None, None, SETUP_START),
                      ("mt", 1, "SETUP", "changeover", SETUP_START + 1),
                      ("mt", 1, "RUNNING", "setup_complete", SETUP_END + 1)]
            t = SETUP_END + 1
            k1 = inp // 2
            t += round(k1 * c / 0.8)
            steps.append(("wf", "produce", 1, k1, 0, t))
            units.append({"op": 1, "good": k1, "rejected": 0, "at": t})
            steps.append(("act", 1, "breakdown", t))
            steps.append(("act", 1, "repair_start", t + BREAKDOWN_WAIT))
            t += BREAKDOWN_WAIT + REPAIR
            steps.append(("act", 1, "repair_complete", t))
            t += round((inp - k1) * c / 0.8)
            steps.append(("wf", "produce", 1, inp - k1 - 1, 1, t))
            units.append({"op": 1, "good": inp - k1 - 1, "rejected": 1, "at": t})
            steps.append(("wf", "complete_operation", 1, None, None, t))
            if offline_ok:
                steps.append(("mt", 1, "OFFLINE", "shift_end", t + IDLE_BEFORE_OFFLINE))
            inp -= 1
        elif k == 2:
            steps.append(("wf", "start_operation", 2, None, None, t))
            half = round(inp * c / 0.9 / 2)
            t += half
            steps.append(("act", 2, "starve", t))
            t += STARVE
            steps.append(("act", 2, "material_available", t))
            t += half
            steps.append(("wf", "produce", 2, inp, 0, t))
            units.append({"op": 2, "good": inp, "rejected": 0, "at": t})
            steps.append(("wf", "complete_operation", 2, None, None, t))
            if offline_ok:
                steps.append(("mt", 2, "OFFLINE", "shift_end", t + IDLE_BEFORE_OFFLINE))
        else:
            steps.append(("wf", "start_operation", k, None, None, t))
            t += round(inp * c)
            rej = 1 if k == 3 and inp > 1 else 0
            steps.append(("wf", "produce", k, inp - rej, rej, t))
            units.append({"op": k, "good": inp - rej, "rejected": rej, "at": t})
            steps.append(("wf", "complete_operation", k, None, None, t))
            inp -= rej
    steps += [("wf", "manufacture", None, None, None, t), ("wf", "complete_work_order", None, None, None, t)]
    steps.sort(key=lambda s: s[-1])            # stable: steps at the same time keep their order
    return {"qty": qty, "icts": list(icts), "steps": steps, "units": units, "end": t + TAIL, "last_op_end": t,
            "fg_qty": inp}


def timeline(p: dict, ws_of_op: dict[int, str]) -> dict[str, list[tuple[float, str, str]]]:
    """Each machine's state changes [(at, state, cause)] implied by the plan (start: IDLE/session_start at 0)."""
    tl: dict[str, list] = {ws: [(0.0, "IDLE", "session_start")] for ws in ws_of_op.values()}
    act = {"breakdown": ("DOWN", "major_breakdown"), "repair_start": ("REPAIRING", "repair_started"),
           "repair_complete": ("RUNNING", "repair_complete"), "starve": ("STARVED", "material_shortage"),
           "material_available": ("RUNNING", "material_available")}
    for s in p["steps"]:
        if s[0] == "wf" and s[1] == "start_operation":
            tl[ws_of_op[s[2]]].append((s[5], "RUNNING", "production_start"))
        elif s[0] == "wf" and s[1] == "complete_operation":
            tl[ws_of_op[s[2]]].append((s[5], "IDLE", "job_complete"))
        elif s[0] == "act":
            tl[ws_of_op[s[1]]].append((s[3], *act[s[2]]))
        elif s[0] == "mt":
            tl[ws_of_op[s[1]]].append((s[4], s[2], s[3]))
    return tl


def hand_oee(p: dict, ws_of_op: dict[int, str], allowance_min: float = ALLOWANCE_MIN, end: float | None = None) -> dict:
    """Expected A/P/Q/OEE per machine and for the plant, from the plan alone (own arithmetic, not mes_oee), over
    [0, end] (default: the scenario end). Planned stops: OFFLINE, IDLE with no work or before the first job, SETUP
    up to the allowance per setup. A unit counts when it is made at or before the end."""
    end = float(p["end"] if end is None else end)
    tl = timeline(p, ws_of_op)
    out: dict[str, dict] = {}
    for ws, changes in tl.items():
        planned = run = 0.0
        losses: dict[str, float] = {}
        for i, (at, state, cause) in enumerate(changes):
            if at >= end:
                break
            nxt = changes[i + 1][0] if i + 1 < len(changes) else end
            d = max(min(nxt, end) - at, 0.0)
            if state == "RUNNING":
                run += d
            elif state == "OFFLINE" or (state == "IDLE" and cause in PLANNED_IDLE):
                planned += d
            elif state == "SETUP" and cause != "adjustment":
                pl = min(d, allowance_min * 60)
                planned += pl
                if d - pl > 0:
                    losses[f"SETUP/{cause} (over allowance)"] = losses.get(f"SETUP/{cause} (over allowance)", 0) + d - pl
            elif d > 0:
                losses[f"{state}/{cause}"] = losses.get(f"{state}/{cause}", 0) + d
        out[ws] = {"all": end, "planned_stops": planned, "ppt": end - planned, "run": run, "losses": losses,
                   "total": 0, "good": 0, "ideal": 0.0}
    for u in p["units"]:
        if u["at"] > end:
            continue
        o = out[ws_of_op[u["op"]]]
        o["total"] += u["good"] + u["rejected"]
        o["good"] += u["good"]
        o["ideal"] += (u["good"] + u["rejected"]) * p["icts"][u["op"] - 1]

    def ratios(o):
        a = o["run"] / o["ppt"] if o["ppt"] > 0 else None
        perf = o["ideal"] / o["run"] if o["run"] > 0 else None
        q = o["good"] / o["total"] if o["total"] else None
        o.update(availability=a, performance=perf, quality=q,
                 oee=None if None in (a, perf, q) else a * perf * q)
        return o

    for o in out.values():
        ratios(o)
    plant = {k: sum(o[k] for o in out.values()) for k in ("ppt", "run", "total", "good", "ideal")}
    return {"stations": out, "plant": ratios(plant)}


# --------------------------------------------------------------------------------------------------
# Execution against the sim (call = simsession.call)
# --------------------------------------------------------------------------------------------------
def _elapsed(call: Callable, sid: str) -> float:
    return float((call("status", "GET", session=sid).get("session") or {}).get("sim_elapsed_seconds") or 0)


def execute(call: Callable, rest: Callable, wo: str, *, title: str = "OEE scenario: baseline",
            sim_start: str | None = None, log: Callable = print, before_steps: Callable | None = None) -> dict:
    """Create a session for `wo`, run the baseline scenario at exact simulated times, pause the session at the
    end, and return {session, plan, ws_of_op, end}. The session is left PAUSED (no reset).

    The clock runs at 3600x until it is near the scenario end, then at 60x until it is past it, then at 0.01x
    while the events are placed, so the session's own window (simulation now) ends just after the scenario.
    `before_steps(sid)` is called once the clock is past the end, before the events are placed (tests)."""
    doc = rest("GET", f"/api/resource/Work Order/{wo}")["data"]
    qty = int(round(float(doc["qty"])))
    ops = sorted(doc["operations"], key=lambda o: (o.get("sequence_id") or o["idx"], o["idx"]))
    icts = [float(o["time_in_mins"]) * 60.0 / float(doc["qty"]) for o in ops]
    a = call("create", work_orders=[wo], time_speed=SPEED, title=title, sim_start_time=sim_start)
    sid = a["simulation_id"]
    call("start", session=sid)
    # load first (at 60 s) to learn each operation's candidate workstations, then plan the rest
    while _elapsed(call, sid) < 61:
        time.sleep(0.2)
    load = call("workflow_step", session=sid, work_order=wo, step="load", at_sim_seconds=60)["event"]["result"]
    cands = [next(o["candidates"] for o in load["operations"] if o["idx"] == op["idx"]) for op in ops]
    p = plan(qty, icts, cands)
    idx_of = {k: ops[k - 1]["idx"] for k in range(1, len(ops) + 1)}
    need = p["end"] + 2
    log(f"{sid}: {wo} qty {qty}, ideal cycle times {[round(c, 1) for c in icts]} s; scenario end {p['end']} s; "
        f"waiting for the clock ({need / SPEED:.1f} s real)")
    while _elapsed(call, sid) < need - 1200:
        time.sleep(0.1)
    call("set_speed", session=sid, time_speed=60)
    while _elapsed(call, sid) < need:
        time.sleep(0.1)
    call("set_speed", session=sid, time_speed=0.01)
    if before_steps:
        before_steps(sid)
    ws_of_op: dict[int, str] = {}
    for s in p["steps"]:
        kind = s[0]
        if kind == "wf":
            _, step, op, q, rej, at = s
            if step == "load":
                continue
            r = call("workflow_step", session=sid, work_order=wo, step=step,
                     operation=idx_of[op] if op else None, qty=q, rejected_qty=rej, at_sim_seconds=at,
                     note="oee scenario")
            if step == "start_operation":
                ws_of_op[op] = r["event"]["workstation"]
        elif kind == "act":
            _, op, action, at = s
            call("workflow_machine", session=sid, work_order=wo, operation=idx_of[op], action=action,
                 at_sim_seconds=at, note="oee scenario")
        else:
            _, op, to, cause, at = s
            ws = ws_of_op[op]
            call("machine_transition", session=sid, workstation=ws, to_state=to, cause=cause, source="MANUAL",
                 at_sim_seconds=at, work_order=wo, event_id=f"{sid}:scenario:{op}:{to}:{at}", note="oee scenario")
    call("pause", session=sid)
    return {"session": sid, "work_order": wo, "plan": p, "ws_of_op": ws_of_op, "end": p["end"], "icts": icts}
