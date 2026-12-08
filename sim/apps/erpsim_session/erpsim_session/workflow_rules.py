"""Manufacturing workflow rules (Phase 5): the steps a Work Order goes through in a simulation session, what
each step needs first, how quantities flow from one operation to the next, and deterministic event ids.

Pure Python (standard library only, no Frappe), so the rules can be unit-tested on any host:

    python -m unittest discover -s sim/apps/erpsim_session/erpsim_session/tests -t sim/apps/erpsim_session

The Frappe side (workflow.py) reads every fact from the sim's ERPNext data (Work Order, BOM-derived required
items, operations, Job Cards, Bins, Employees), asks these rules whether a step may run, and then performs it
through ERPNext's own documents and methods. ERPNext validates again (operation sequence, stock, quantities),
so a step is refused if either side says no.

The 10 workflow items of the brief map onto these steps:
   1 Work Order selection          load                 (read the Work Order, operations, Job Cards, items)
   2 Material availability check   check_materials      (Bin.actual_qty in each source warehouse)
   3 Material issue / transfer     transfer_materials   (Stock Entry "Material Transfer for Manufacture")
   4 Job Card execution            start_operation      (Job Card start_timer; machine IDLE -> RUNNING)
   5 Production quantity updates   produce              (Job Card complete_job_card cycle; good + rejected)
   6 Downtime recording            machine breakdowns   (Job Card paused; Downtime Entry when repaired)
   7 Defect and quality handling   produce rejected_qty + quality hold (Job Card process loss, never FG)
   8 Operation completion          complete_operation   (Job Card submit; machine RUNNING -> IDLE)
   9 Finished goods output         manufacture          (Stock Entry "Manufacture", process loss excluded)
  10 Work Order completion         complete_work_order  (ERPNext sets Completed; the step verifies it)
"""
from __future__ import annotations

import json
import math
import re
from typing import Iterable

# --------------------------------------------------------------------------------------------------
# Steps
# --------------------------------------------------------------------------------------------------
LOAD = "load"
CHECK = "check_materials"
TRANSFER = "transfer_materials"
START = "start_operation"
PRODUCE = "produce"
COMPLETE_OP = "complete_operation"
MANUFACTURE = "manufacture"
COMPLETE_WO = "complete_work_order"
JOB_PAUSED = "job_paused"        # written by the machine hook when the machine leaves RUNNING
JOB_RESUMED = "job_resumed"      # written by the machine hook when the machine is RUNNING again

CALLER_STEPS = (LOAD, CHECK, TRANSFER, START, PRODUCE, COMPLETE_OP, MANUFACTURE, COMPLETE_WO)
HOOK_STEPS = (JOB_PAUSED, JOB_RESUMED)
STEPS = CALLER_STEPS + HOOK_STEPS
OP_STEPS = frozenset({START, PRODUCE, COMPLETE_OP, JOB_PAUSED, JOB_RESUMED})   # need an operation
REPEATABLE = frozenset({CHECK, PRODUCE})                                      # may happen more than once

BRIEF_ITEMS = {
    LOAD: (1, "Work Order selection"), CHECK: (2, "Material availability check"),
    TRANSFER: (3, "Material issue or transfer to manufacturing"), START: (4, "Job Card execution"),
    PRODUCE: (5, "Production quantity updates"), JOB_PAUSED: (6, "Downtime recording"),
    JOB_RESUMED: (6, "Downtime recording"), COMPLETE_OP: (8, "Operation completion"),
    MANUFACTURE: (9, "Finished goods output"), COMPLETE_WO: (10, "Work Order completion"),
}

# Operation status inside the workflow (the Job Card's own status is ERPNext's).
PENDING, RUNNING, PAUSED, DONE = "PENDING", "RUNNING", "PAUSED", "DONE"
OP_STATUSES = (PENDING, RUNNING, PAUSED, DONE)

# Work Order stage, derived from the facts (never stored as the source of truth).
SELECTED, LOADED, MATERIAL_SHORTAGE, MATERIALS_AVAILABLE = "SELECTED", "LOADED", "MATERIAL_SHORTAGE", "MATERIALS_AVAILABLE"
MATERIALS_TRANSFERRED, IN_PRODUCTION, OPERATIONS_DONE = "MATERIALS_TRANSFERRED", "IN_PRODUCTION", "OPERATIONS_DONE"
FG_PRODUCED, COMPLETED = "FG_PRODUCED", "COMPLETED"
STAGES = (SELECTED, LOADED, MATERIAL_SHORTAGE, MATERIALS_AVAILABLE, MATERIALS_TRANSFERRED, IN_PRODUCTION,
          OPERATIONS_DONE, FG_PRODUCED, COMPLETED)

TRANSFER_MODES = ("Work Order", "Job Card", "skip")

# Machine actions a caller can apply to the machine running an operation. Each is ONE validated machine
# transition (machine_state.TRANSITIONS); the Job Card follows through the machine hook.
MACHINE_ACTIONS: dict[str, tuple[str, str]] = {
    "breakdown": ("DOWN", "major_breakdown"),
    "repair_start": ("REPAIRING", "repair_started"),
    "repair_complete": ("RUNNING", "repair_complete"),
    "quality_hold": ("QUALITY_HOLD", "defect_detected"),
    "quality_release": ("RUNNING", "quality_released"),
    "starve": ("STARVED", "material_shortage"),
    "material_available": ("RUNNING", "material_available"),
    "block": ("BLOCKED", "downstream_full"),
    "unblock": ("RUNNING", "downstream_cleared"),
}

QTY_EPS = 1e-6


class WorkflowStepError(ValueError):
    """A workflow step is not allowed in the Work Order's current state (or its quantities are wrong)."""


# --------------------------------------------------------------------------------------------------
# Facts: what the workflow knows about one Work Order (built by `load`, advanced by every step)
# --------------------------------------------------------------------------------------------------
def sequence_of(op: dict) -> int:
    """ERPNext orders operations by sequence_id; an operation without one is ordered by its row index."""
    seq = op.get("sequence_id")
    try:
        seq = int(seq or 0)
    except (TypeError, ValueError):
        seq = 0
    return seq if seq > 0 else int(op["idx"])


def new_plan(work_order: dict, operations: Iterable[dict], *, transfer_mode: str,
             transferred: bool = False) -> dict:
    """The facts at `load`. work_order: name, qty, production_item, company, bom_no, warehouses.
    operations: idx, operation, sequence_id, operation_id, job_card, workstation, candidates, time_in_mins and,
    for an operation ERPNext already completed, status DONE with good / rejected."""
    if transfer_mode not in TRANSFER_MODES:
        raise WorkflowStepError(f"unknown material transfer mode {transfer_mode!r}")
    ops = []
    for op in sorted(operations, key=lambda o: (sequence_of(o), int(o["idx"]))):
        status = op.get("status") or PENDING
        if status not in (PENDING, DONE):
            raise WorkflowStepError(f"operation {op['idx']} starts as {status}; only PENDING or DONE can be loaded")
        ops.append({"idx": int(op["idx"]), "operation": op.get("operation"), "sequence": sequence_of(op),
                    "operation_id": op.get("operation_id"), "job_card": op.get("job_card"),
                    "workstation": op.get("workstation"), "candidates": list(op.get("candidates") or []),
                    "time_in_mins": float(op.get("time_in_mins") or 0), "status": status,
                    "good": float(op.get("good") or 0), "rejected": float(op.get("rejected") or 0),
                    "cycles": 0, "open_log": False, "employee": op.get("employee")})
    if not ops:
        raise WorkflowStepError(f"Work Order {work_order.get('name')} has no operations")
    return {"work_order": work_order["name"], "qty": float(work_order["qty"]), "loaded": True,
            "production_item": work_order.get("production_item"), "company": work_order.get("company"),
            "transfer_mode": transfer_mode, "material_check": None, "transferred": bool(transferred),
            "operations": ops, "manufactured": False, "fg_qty": 0.0, "loss_qty": 0.0, "completed": False}


def empty_facts(work_order: str) -> dict:
    return {"work_order": work_order, "loaded": False}


def op_of(facts: dict, idx) -> dict:
    try:
        idx = int(idx)
    except (TypeError, ValueError):
        raise WorkflowStepError(f"operation {idx!r} is not an operation row number") from None
    for op in facts.get("operations") or []:
        if op["idx"] == idx:
            return op
    raise WorkflowStepError(f"Work Order {facts.get('work_order')} has no operation row {idx} "
                            f"(rows: {', '.join(str(o['idx']) for o in facts.get('operations') or [])})")


def resolve_op(facts: dict, operation) -> int:
    """Accept an operation row number or an operation name; return the row number."""
    if operation in (None, ""):
        raise WorkflowStepError("this step needs an operation (row number or operation name)")
    s = str(operation).strip()
    if s.isdigit():
        return op_of(facts, int(s))["idx"]
    matches = [o["idx"] for o in facts.get("operations") or [] if (o.get("operation") or "").lower() == s.lower()]
    if len(matches) == 1:
        return matches[0]
    if not matches:
        raise WorkflowStepError(f"Work Order {facts.get('work_order')} has no operation named {s!r}")
    raise WorkflowStepError(f"operation name {s!r} matches rows {matches}; pass the row number")


def previous_ops(facts: dict, idx: int) -> list[dict]:
    """Operations that must be done before `idx` (a lower sequence; equal sequences may run in parallel)."""
    seq = op_of(facts, idx)["sequence"]
    return [o for o in facts["operations"] if o["sequence"] < seq]


def input_qty(facts: dict, idx: int) -> float:
    """Units that reach operation `idx`: the Work Order qty for the first operation(s), otherwise the good
    units of the previous operations (the fewest of them, so rejected units never move downstream)."""
    prev = previous_ops(facts, idx)
    return facts["qty"] if not prev else min(o["good"] for o in prev)


def processed(op: dict) -> float:
    return op["good"] + op["rejected"]


def remaining(facts: dict, idx: int) -> float:
    return max(input_qty(facts, idx) - processed(op_of(facts, idx)), 0.0)


def final_good(facts: dict) -> float:
    """Good units of the whole routing: the fewest good units of any operation."""
    return min(o["good"] for o in facts["operations"])


def stage(facts: dict) -> str:
    if not facts.get("loaded"):
        return SELECTED
    if facts.get("completed"):
        return COMPLETED
    if facts.get("manufactured"):
        return FG_PRODUCED
    ops = facts["operations"]
    if all(o["status"] == DONE for o in ops):
        return OPERATIONS_DONE
    if facts.get("transferred") and any(o["status"] != PENDING for o in ops):
        return IN_PRODUCTION
    if facts.get("transferred"):
        return MATERIALS_TRANSFERRED
    if facts.get("material_check") == "ok":
        return MATERIALS_AVAILABLE
    if facts.get("material_check") == "short":
        return MATERIAL_SHORTAGE
    return LOADED


# --------------------------------------------------------------------------------------------------
# The rule for each step
# --------------------------------------------------------------------------------------------------
def _num(value, name: str) -> float:
    try:
        v = float(value or 0)
    except (TypeError, ValueError):
        raise WorkflowStepError(f"{name} {value!r} is not a number") from None
    if v < 0 or math.isnan(v) or math.isinf(v):
        raise WorkflowStepError(f"{name} must be zero or more (got {value!r})")
    return v


def check_step(facts: dict, step: str, *, idx: int | None = None, qty=None, rejected=None) -> None:
    """Raise WorkflowStepError unless `step` may run now. ERPNext validates again when the step runs."""
    if step not in CALLER_STEPS:
        raise WorkflowStepError(f"unknown workflow step {step!r}; expected one of {', '.join(CALLER_STEPS)}")
    wo = facts.get("work_order")
    if step == LOAD:
        if facts.get("loaded"):
            raise WorkflowStepError(f"Work Order {wo} is already loaded in this session")
        return
    if not facts.get("loaded"):
        raise WorkflowStepError(f"Work Order {wo} is not loaded yet; run '{LOAD}' first")
    if facts.get("completed"):
        raise WorkflowStepError(f"Work Order {wo} is already completed in this session")
    st = stage(facts)
    if step == CHECK:
        if facts.get("transferred"):
            raise WorkflowStepError(f"Work Order {wo}: materials are already transferred ({st})")
        return
    if step == TRANSFER:
        if facts.get("transferred"):
            raise WorkflowStepError(f"Work Order {wo}: materials are already transferred")
        if facts.get("material_check") != "ok":
            raise WorkflowStepError(f"Work Order {wo}: the last material check did not pass ({st}); run "
                                    f"'{CHECK}' and transfer only when every material is available")
        return
    if step == MANUFACTURE:
        if facts.get("manufactured"):
            raise WorkflowStepError(f"Work Order {wo}: finished goods are already produced")
        open_ops = [o for o in facts["operations"] if o["status"] != DONE]
        if open_ops:
            raise WorkflowStepError(f"Work Order {wo}: finished goods need every operation done; still open: "
                                    + ", ".join(f"{o['idx']} {o['operation']} ({o['status']})" for o in open_ops))
        if final_good(facts) <= QTY_EPS:
            raise WorkflowStepError(f"Work Order {wo}: no good units left to produce as finished goods")
        return
    if step == COMPLETE_WO:
        if not facts.get("manufactured"):
            raise WorkflowStepError(f"Work Order {wo}: finished goods are not produced yet; run '{MANUFACTURE}' first")
        return

    # operation steps
    if idx is None:
        raise WorkflowStepError(f"step {step!r} needs an operation")
    op = op_of(facts, idx)
    label = f"Work Order {wo} operation {op['idx']} ({op['operation']})"
    if not facts.get("transferred"):
        raise WorkflowStepError(f"{label}: materials are not transferred to manufacturing yet ({st})")
    if step == START:
        if op["status"] != PENDING:
            raise WorkflowStepError(f"{label} is {op['status']}; only a PENDING operation can start")
        not_done = [o for o in previous_ops(facts, idx) if o["status"] != DONE]
        if not_done:
            raise WorkflowStepError(f"{label}: the operation sequence needs "
                                    + ", ".join(f"{o['idx']} {o['operation']}" for o in not_done)
                                    + " done first")
        if input_qty(facts, idx) <= QTY_EPS:
            raise WorkflowStepError(f"{label}: no good units reach this operation")
        return
    if op["status"] == PAUSED:
        raise WorkflowStepError(f"{label} is PAUSED (its machine is not running); bring the machine back to "
                                "RUNNING first")
    if op["status"] != RUNNING:
        raise WorkflowStepError(f"{label} is {op['status']}; start it first" if op["status"] == PENDING
                                else f"{label} is already {op['status']}")
    if step == PRODUCE:
        q, r = _num(qty, "qty"), _num(rejected, "rejected_qty")
        if q + r <= QTY_EPS:
            raise WorkflowStepError(f"{label}: produce needs a good qty or a rejected qty above zero")
        left = remaining(facts, idx)
        if q + r > left + QTY_EPS:
            raise WorkflowStepError(f"{label}: {q:g} good + {r:g} rejected is more than the {left:g} units still "
                                    f"to process (input {input_qty(facts, idx):g}, processed {processed(op):g})")
        return
    if step == COMPLETE_OP:
        left = remaining(facts, idx)
        if left > QTY_EPS:
            raise WorkflowStepError(f"{label}: {left:g} of {input_qty(facts, idx):g} units are not processed yet")
        if op["good"] <= QTY_EPS:
            raise WorkflowStepError(f"{label}: an operation with no good units cannot be completed")
        return


def apply_step(facts: dict, step: str, *, idx: int | None = None, qty=0.0, rejected=0.0,
               result: dict | None = None) -> dict:
    """The facts after an applied step (a new dict; `facts` is not changed). Used to replay the history."""
    result = result or {}
    if step == LOAD:
        return json.loads(json.dumps(result["plan"]))
    f = json.loads(json.dumps(facts))
    if step == CHECK:
        f["material_check"] = "ok" if result.get("available") else "short"
    elif step == TRANSFER:
        f["transferred"] = True
    elif step == MANUFACTURE:
        f["manufactured"] = True
        f["fg_qty"] = float(result.get("fg_qty", final_good(f)))
        f["loss_qty"] = float(result.get("process_loss_qty", f["qty"] - final_good(f)))
    elif step == COMPLETE_WO:
        f["completed"] = True
    else:
        op = op_of(f, idx)
        if step == START:
            op.update(status=RUNNING, open_log=True, workstation=result.get("workstation") or op["workstation"],
                      job_card=result.get("job_card") or op["job_card"], employee=result.get("employee"))
        elif step == PRODUCE:
            op["good"] += float(qty or 0)
            op["rejected"] += float(rejected or 0)
            op["cycles"] += 1
            op["open_log"] = remaining(f, idx) > QTY_EPS
        elif step == JOB_PAUSED:
            op.update(status=PAUSED, open_log=False)
        elif step == JOB_RESUMED:
            op.update(status=RUNNING, open_log=True)
        elif step == COMPLETE_OP:
            op.update(status=DONE, open_log=False)
        else:
            raise WorkflowStepError(f"unknown workflow step {step!r}")
    return f


def replay(work_order: str, events: Iterable[dict]) -> dict:
    """Facts of one Work Order from its workflow events, in sequence order. Each event: step, operation_idx,
    qty, rejected_qty, result (dict)."""
    facts = empty_facts(work_order)
    for e in events:
        result = e.get("result") or {}
        if isinstance(result, str):
            result = json.loads(result)
        facts = apply_step(facts, e["step"], idx=e.get("operation_idx"), qty=e.get("qty") or 0,
                           rejected=e.get("rejected_qty") or 0, result=result)
    return facts


# --------------------------------------------------------------------------------------------------
# Deterministic choices
# --------------------------------------------------------------------------------------------------
def next_step(facts: dict, *, cycles: int = 1, rejects: dict | None = None) -> tuple[str, dict] | None:
    """The next step a deterministic run takes, as (step, params), or ("blocked", {"reason"}), or None when the
    Work Order is completed. Each operation processes its input in `cycles` produce steps; `rejects` maps an
    operation row number to the units it rejects (booked in its last cycle)."""
    rejects = {int(k): float(v) for k, v in (rejects or {}).items()}
    cycles = max(int(cycles or 1), 1)
    if not facts.get("loaded"):
        return LOAD, {}
    if facts.get("completed"):
        return None
    if not facts.get("transferred"):
        if facts.get("material_check") == "ok":
            return TRANSFER, {}
        if facts.get("material_check") == "short":
            return "blocked", {"reason": "material shortage at the last check; run check_materials again "
                                         "when stock is available"}
        return CHECK, {}
    for op in facts["operations"]:
        if op["status"] == DONE:
            continue
        if any(o["status"] != DONE for o in previous_ops(facts, op["idx"])):
            continue
        if op["status"] == PENDING:
            return START, {"operation": op["idx"]}
        if op["status"] == PAUSED:
            return "blocked", {"reason": f"operation {op['idx']} is paused: its machine {op['workstation']} is "
                                         "not running"}
        left = remaining(facts, op["idx"])
        if left <= QTY_EPS:
            return COMPLETE_OP, {"operation": op["idx"]}
        target_rej = min(rejects.get(op["idx"], 0.0), input_qty(facts, op["idx"]))
        rej_left = max(target_rej - op["rejected"], 0.0)
        good_left = max(left - rej_left, 0.0)
        cycles_left = max(cycles - op["cycles"], 1)
        q = good_left if cycles_left == 1 else min(float(math.ceil(good_left / cycles_left)), good_left)
        last = q + rej_left >= left - QTY_EPS
        return PRODUCE, {"operation": op["idx"], "qty": q, "rejected_qty": rej_left if last else 0.0,
                         "cycle": op["cycles"] + 1}
    if not facts.get("manufactured"):
        return MANUFACTURE, {}
    return COMPLETE_WO, {}


def pick_workstation(preferred: str | None, candidates: Iterable[str], *, idle: Iterable[str],
                     busy: Iterable[str] = ()) -> str | None:
    """The machine an operation runs on: the Job Card's own workstation when it is a free, IDLE candidate,
    otherwise the first free IDLE candidate in name order."""
    idle, busy = set(idle), set(busy)
    free = [w for w in sorted(set(candidates)) if w in idle and w not in busy]
    if preferred in free:
        return preferred
    return free[0] if free else None


def pick_operator(employees: Iterable[str], *, busy: Iterable[str] = (), preferred: str | None = None) -> str | None:
    """The Employee booked on the Job Card time log: the preferred one if free, else the first free in order.
    ERPNext refuses one employee on two open Job Cards at the same time."""
    busy = set(busy)
    employees = list(employees)
    if preferred and preferred in employees and preferred not in busy:
        return preferred
    return next((e for e in employees if e not in busy), None)


def material_rows(required: Iterable[dict]) -> list[dict]:
    """Normalise the materials still to move: item_code, warehouse, needed, available -> + shortage."""
    rows = []
    for r in required:
        need = max(float(r.get("needed") or 0), 0.0)
        avail = float(r.get("available") or 0)
        rows.append({**r, "needed": round(need, 6), "available": round(avail, 6),
                     "shortage": round(max(need - avail, 0.0), 6)})
    return rows


def material_shortages(rows: Iterable[dict]) -> list[dict]:
    return [r for r in material_rows(rows) if r["shortage"] > QTY_EPS]


def manufacture_quantities(facts: dict, produced_before: float = 0.0) -> dict:
    """What the Manufacture entry books: fg_completed_qty (ERPNext's 'For Quantity', good + loss) and the good
    units that reach the finished goods warehouse. Rejected units are process loss, never finished goods."""
    good = final_good(facts)
    total = facts["qty"] - float(produced_before or 0)
    return {"fg_completed_qty": total, "fg_qty": good, "process_loss_qty": max(total - good, 0.0)}


# --------------------------------------------------------------------------------------------------
# Event ids
# --------------------------------------------------------------------------------------------------
_ID_CLEAN = re.compile(r"[^A-Za-z0-9._:\-]")


def event_id(session: str, work_order: str, step: str, idx: int | None = None, n: int | None = None) -> str:
    """Deterministic idempotency key, e.g. SIM-...:MFG-WO-2026-00207:produce:op1:2. A retried step with the same
    key is applied once."""
    parts = [session, work_order, step]
    if idx is not None:
        parts.append(f"op{int(idx)}")
    if n is not None:
        parts.append(str(int(n)))
    return _ID_CLEAN.sub("-", ":".join(parts))[:140]


def machine_action_event_id(session: str, work_order: str, idx: int, action: str, n: int) -> str:
    return _ID_CLEAN.sub("-", f"{session}:{work_order}:op{int(idx)}:{action}:{int(n)}")[:140]


def signature(step: str, work_order: str, idx=None, qty=None, rejected=None) -> dict:
    """What makes two requests 'the same step' for idempotency (a same id with another signature conflicts)."""
    return {"step": step, "work_order": work_order, "operation_idx": None if idx is None else int(idx),
            "qty": round(float(qty or 0), 6), "rejected_qty": round(float(rejected or 0), 6)}


def check_machine_action(action: str) -> tuple[str, str]:
    if action not in MACHINE_ACTIONS:
        raise WorkflowStepError(f"unknown machine action {action!r}; expected one of {', '.join(MACHINE_ACTIONS)}")
    return MACHINE_ACTIONS[action]


def catalogue() -> dict:
    return {
        "steps": [{"step": s, "brief_item": BRIEF_ITEMS[s][0], "brief_name": BRIEF_ITEMS[s][1],
                   "needs_operation": s in OP_STEPS, "repeatable": s in REPEATABLE, "caller": s in CALLER_STEPS}
                  for s in STEPS],
        "stages": list(STAGES), "operation_statuses": list(OP_STATUSES), "transfer_modes": list(TRANSFER_MODES),
        "machine_actions": {a: {"to_state": t, "default_cause": c} for a, (t, c) in MACHINE_ACTIONS.items()},
    }


# --------------------------------------------------------------------------------------------------
# Phase 10: units the running time allows (the produce speed guard)
# --------------------------------------------------------------------------------------------------
SPEED_TOLERANCE_FRACTION = 0.02      # 2 % of the running time ...
SPEED_TOLERANCE_SECONDS = 2.0        # ... plus 2 s, for whole-second event times
IDLE_CAUSES_AT_COMPLETE = ("job_complete", "no_work")


def running_seconds(events: Iterable[tuple[float, str]], start: float, end: float, running: str = "RUNNING") -> float:
    """Seconds the machine was in `running` between start and end. events: (sim seconds, to_state) of the machine in
    order; the state before the first event in the window is the state of the last event at or before `start`."""
    total, state, since = 0.0, None, float(start)
    for at, to in events:
        at = float(at)
        if at <= start:
            state = to
            continue
        if at >= end:
            break
        if state == running:
            total += at - since
        state, since = to, at
    if state == running and end > since:
        total += end - since
    return max(total, 0.0)


def operation_qty(wo_qty, track_semi_finished_goods=0, output_qty=0) -> float:
    """The quantity a Work Order Operation's time_in_mins is planned for (ERPNext's get_operation_qty): the operation's
    output quantity when semi-finished goods are tracked, else the Work Order quantity."""
    if int(track_semi_finished_goods or 0) and float(output_qty or 0) > 0:
        return float(output_qty)
    return float(wo_qty or 0)


def routing_ict(time_in_mins, op_qty) -> float | None:
    """Ideal seconds per unit from the routing (2026-12-08, the rule of mes_oee.plant.job_card_ideal_s). Job Card
    time_required / for_quantity is not used first: ERPNext lowers a later Job Card's for_quantity by the units lost
    upstream but keeps time_required for the full quantity, which overstates the ideal."""
    mins, qty = float(time_in_mins or 0), float(op_qty or 0)
    return mins * 60 / qty if mins > 0 and qty > 0 else None


def units_time_allows(run_s: float, ideal_cycle_s: float, *, tol_fraction: float = SPEED_TOLERANCE_FRACTION,
                      tol_seconds: float = SPEED_TOLERANCE_SECONDS) -> int | None:
    """Whole units that fit in `run_s` seconds of running at the ideal cycle time (Performance <= 100 %), with a
    small tolerance. None when there is no ideal cycle time to judge by."""
    if not ideal_cycle_s or ideal_cycle_s <= 0:
        return None
    return int(math.floor((float(run_s) * (1 + tol_fraction) + tol_seconds) / float(ideal_cycle_s) + 1e-9))


def check_speed(*, label: str, ws: str, qty: float, rejected: float, done: float, run_s: float,
                ideal_cycle_s: float | None, source: str = "") -> None:
    """Refuse a produce that makes units faster than the ideal cycle time allows (it would read Performance over
    100 %). `done` = units this operation already processed."""
    fit = units_time_allows(run_s, ideal_cycle_s or 0)
    if fit is None:
        return
    want = float(qty or 0) + float(rejected or 0)
    if done + want <= fit + QTY_EPS:
        return
    more = max(fit - done, 0)
    need = (done + want) * float(ideal_cycle_s)
    nxt = (done + max(more, 0) + 1) * float(ideal_cycle_s) - float(run_s)
    raise WorkflowStepError(
        f"{label}: {want:g} more unit(s) would be faster than the ideal cycle time allows. {done + want:g} units need "
        f"{need / 60:.1f} min of running at {float(ideal_cycle_s) / 60:.1f} min/unit{source}; machine {ws} has run "
        f"{float(run_s) / 60:.1f} min in this operation, so {more:g} more fit now (the next one in about "
        f"{max(nxt, 0) / 60:.1f} min of running). Wait for the clock, or pass allow_over_speed=1 for a test "
        "(Performance would read over 100 %).")
