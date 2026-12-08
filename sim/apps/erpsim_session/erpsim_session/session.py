"""Simulation session service on the erpsim site.

Every state change goes through `_step()`, which:
  1. holds a row lock on the session (SELECT ... FOR UPDATE) and reloads it,
  2. checks the move against state_machine.TRANSITIONS,
  3. folds the simulation clock,
  4. sets the UNIQUE `active_lock` column (environment key in LOCK_STATES, NULL otherwise), so the
     database itself refuses a second active session in the same environment,
  5. appends a row to the session's lifecycle log and commits.

Phase 3 scope: no production, stock or Job Card activity is generated; only the simulation clock advances.
Phase 4 adds machine events (machine.py): they are written while a session is RUNNING, each one increments
`generated_event_count` under this module's session row lock, and every selected workstation starts IDLE in
`production_state`. When a session stops, the MES Machine Issues its breakdowns still hold open are resolved.
Phase 5 adds the manufacturing workflow (workflow.py), cached in `production_state.workflow`; when a session
stops, open breakdowns get their Downtime Entry and running Job Cards are paused.
"""
from __future__ import annotations

import json

import frappe
from frappe.utils import get_datetime, now_datetime

from erpsim_session import machine_state as ms
from erpsim_session import state_machine as sm
from erpsim_session.guard import assert_simulation_site, environment_key

DT = "Simulation Session"
ROLES = ("System Manager", "Simulation Manager")
ELIGIBLE_WO_STATUSES = ("Not Started", "In Process")
HOST_RESET = "python sim/simsession.py reset"


class SessionLockedError(frappe.ValidationError):
    """Another session holds this simulation environment."""


class SessionStateError(frappe.ValidationError):
    """The requested action is not allowed from the session's current state."""


# --------------------------------------------------------------------------------------------------
# Access
# --------------------------------------------------------------------------------------------------
def authorize() -> None:
    assert_simulation_site()
    frappe.only_for(ROLES)


def _as_list(value) -> list[str]:
    if value in (None, "", []):
        return []
    if isinstance(value, str):
        value = value.strip()
        value = frappe.parse_json(value) if value.startswith("[") else [v.strip() for v in value.split(",")]
    return [str(v).strip() for v in value if str(v).strip()]


# --------------------------------------------------------------------------------------------------
# Discovery and selection (nothing hardcoded: everything comes from this site's ERPNext data)
# --------------------------------------------------------------------------------------------------
def _workstations() -> dict[str, str | None]:
    return {w.name: w.workstation_type for w in
            frappe.get_all("Workstation", fields=["name", "workstation_type"], order_by="name")}


def _operations(wo_names: list[str]) -> dict[str, list[dict]]:
    by_wo: dict[str, list[dict]] = {n: [] for n in wo_names}
    if not wo_names:
        return by_wo
    for op in frappe.get_all("Work Order Operation",
                             filters={"parent": ["in", wo_names], "parenttype": "Work Order"},
                             fields=["parent", "idx", "operation", "workstation", "workstation_type",
                                     "time_in_mins", "status", "completed_qty"],
                             order_by="parent asc, idx asc"):
        by_wo[op.parent].append({"work_order": op.parent, "idx": op.idx, "operation": op.operation,
                                 "workstation": op.workstation or None,
                                 "workstation_type": op.workstation_type or None,
                                 "time_in_mins": op.time_in_mins, "status": op.status,
                                 "completed_qty": op.completed_qty})
    return by_wo


def discover() -> dict:
    """What this simulation site can simulate: its Workstations and eligible Work Orders."""
    ws = frappe.get_all("Workstation", fields=["name", "workstation_type", "status"], order_by="name")
    wos = frappe.get_all("Work Order", filters={"docstatus": 1, "status": ["in", ELIGIBLE_WO_STATUSES]},
                         fields=["name", "production_item", "qty", "produced_qty", "status", "company"],
                         order_by="name")
    ops = _operations([w.name for w in wos])
    available = {w.name: w.workstation_type for w in ws}
    for w in wos:
        w["operations"] = ops[w.name]
        w["runnable_on"] = sm.derive_workstations(ops[w.name], available)
        w["simulatable"] = bool(ops[w.name]) and not sm.match_operations(ops[w.name], available)[1]
    return {"environment": environment_key(), "workstations": ws, "work_orders": wos,
            "eligible_work_order_statuses": list(ELIGIBLE_WO_STATUSES)}


def resolve_selection(work_orders, workstations=None) -> dict:
    """Validate a selection against this site's data. Workstations default to every workstation that can
    serve the selected Work Orders' operations. Raises frappe.ValidationError listing every problem."""
    wo_names, ws_names = _as_list(work_orders), _as_list(workstations)
    problems = []
    if not wo_names:
        problems.append("Select at least one Work Order.")
    for label, names in (("Work Order", wo_names), ("Workstation", ws_names)):
        dupes = sorted({n for n in names if names.count(n) > 1})
        if dupes:
            problems.append(f"{label} selected more than once: {', '.join(dupes)}")
    wos = {w.name: w for w in frappe.get_all(
        "Work Order", filters={"name": ["in", wo_names or [""]]},
        fields=["name", "docstatus", "status", "production_item", "qty", "produced_qty", "company"])}
    for n in wo_names:
        w = wos.get(n)
        if not w:
            problems.append(f"Work Order {n} does not exist on this site.")
        elif w.docstatus == 2:                      # Phase 13: say why, not only "not submitted"
            problems.append(f"Work Order {n} is cancelled; only submitted Work Orders can be simulated.")
        elif w.docstatus != 1:
            problems.append(f"Work Order {n} is not submitted (draft).")
        elif w.status not in ELIGIBLE_WO_STATUSES:
            problems.append(f"Work Order {n} is {w.status}; only {' / '.join(ELIGIBLE_WO_STATUSES)} can be simulated.")
    ops = _operations([n for n in wo_names if n in wos])
    for n, rows in ops.items():
        if not rows:
            problems.append(f"Work Order {n} has no operations, so nothing can run on a workstation.")
    available = _workstations()
    all_ops = [op for rows in ops.values() for op in rows]
    for n in ws_names:
        if n not in available:
            problems.append(f"Workstation {n} does not exist on this site.")
    if not ws_names:
        ws_names = sm.derive_workstations(all_ops, available)
    selected = {n: available[n] for n in ws_names if n in available}
    assignments, op_problems = sm.match_operations(all_ops, selected)
    problems += op_problems
    if not selected and not problems:
        problems.append("No workstation on this site can run the selected Work Orders.")
    if problems:
        frappe.throw("<br>".join(problems), title="Invalid simulation selection")
    return {"work_orders": [wos[n] for n in wo_names], "workstations": selected,
            "operations": ops, "assignments": assignments}


def build_production_state(sel: dict, now, sim_start=None) -> dict:
    """The current production picture at start: the selected ERPNext records as they are, and every selected
    workstation IDLE (Phase 4 machine engine). Phases 5-7 extend this (Job Card progress, stock)."""
    cands = {(a["work_order"], a["idx"]): a["candidates"] for a in sel["assignments"]}
    wos = []
    for w in sel["work_orders"]:
        wos.append({"work_order": w.name, "production_item": w.production_item, "qty": w.qty,
                    "produced_qty": w.produced_qty, "status": w.status,
                    "operations": [{**op, "candidates": cands.get((w.name, op["idx"]), [])}
                                   for op in sel["operations"][w.name]]})
    planned = sum(float(w.qty or 0) for w in sel["work_orders"])
    produced = sum(float(w.produced_qty or 0) for w in sel["work_orders"])
    machines = [ms.initial_entry(n, t, sim_start) for n, t in sel["workstations"].items()]
    return {"phase": 5, "captured_at": str(now),
            "note": "Snapshot of the selected ERPNext records at start. Machine states are live (Phase 4: "
                    "erpsim_session.api.machine_states); the manufacturing workflow is live (Phase 5: "
                    "erpsim_session.api.workflow_status). Time-driven production (Phase 6) and stock shortage "
                    "handling (Phase 7) are not simulated yet.",
            "totals": {"planned_qty": planned, "produced_qty": produced, "remaining_qty": planned - produced},
            "workstations": machines, "machine_summary": ms.summarise(m["machine_state"] for m in machines),
            "work_orders": wos,
            "workflow": {"phase": 5, "work_orders": {w.name: {"stage": "SELECTED"} for w in sel["work_orders"]},
                         "active": {}}}


# --------------------------------------------------------------------------------------------------
# State changes
# --------------------------------------------------------------------------------------------------
def _load_locked(name: str):
    if not name or not frappe.db.exists(DT, name):
        frappe.throw(f"Simulation Session {name!r} not found.", frappe.DoesNotExistError)
    frappe.db.sql("SELECT name FROM `tabSimulation Session` WHERE name=%s FOR UPDATE", name)
    return frappe.get_doc(DT, name)


def _holder(env: str, exclude: str | None = None):
    filters = {"active_lock": env}
    if exclude:
        filters["name"] = ["!=", exclude]
    return frappe.db.get_value(DT, filters, ["name", "status"], as_dict=True)


def _lock_refusal(env: str, name: str, holder=None) -> None:
    holder = holder or _holder(env, exclude=name)
    who = f"session {holder.name} ({holder.status})" if holder else "another session"
    frappe.throw(f"Simulation environment {env} is in use by {who}. Only one active session is allowed "
                 f"per simulation environment; {name} was not changed.", SessionLockedError,
                 title="Simulation environment busy")


def _is_lock_conflict(e: Exception) -> bool:
    """A second claim of the environment fails on the UNIQUE index (or, under true concurrency, InnoDB may
    pick the transaction as a deadlock victim on that index). Either way nothing was written."""
    if isinstance(e, (frappe.UniqueValidationError, frappe.QueryDeadlockError)):
        return True          # Frappe raises QueryDeadlockError for InnoDB 1213 (seen in the live concurrency test)
    try:
        return bool(frappe.db.is_unique_key_violation(e) or frappe.db.is_deadlocked(e))
    except Exception:
        return False


def _step(doc, target: str, note: str | None = None, *, now=None):
    try:
        sm.check_transition(doc.status, target)
    except sm.TransitionError as e:
        frappe.throw(str(e), SessionStateError, title="Invalid session transition")
    now = now or now_datetime()
    env = doc.environment or environment_key()
    if sm.holds_lock(target) and not sm.holds_lock(doc.status):
        holder = _holder(env, exclude=doc.name)      # friendly message; the UNIQUE column is the real guard
        if holder:
            _lock_refusal(env, doc.name, holder)
    anchor = get_datetime(doc.clock_anchor) if doc.clock_anchor else None
    elapsed = sm.elapsed_now(doc.sim_elapsed_seconds, anchor, now, doc.time_speed, doc.status)
    doc.sim_elapsed_seconds = elapsed
    doc.clock_anchor = now if target in sm.CLOCK_STATES else None
    if doc.sim_start_time:
        doc.sim_time = sm.sim_time(get_datetime(doc.sim_start_time), elapsed)
    prev, doc.status = doc.status, target
    doc.append("transitions", {"from_state": prev, "to_state": target, "at": now,
                               "by_user": frappe.session.user, "sim_time": doc.sim_time, "note": note})
    doc.flags.via_transition = True
    try:
        doc.save(ignore_permissions=True)
    except Exception as e:
        if _is_lock_conflict(e):
            frappe.db.rollback()
            frappe.local.message_log = []          # drop Frappe's generic "must be unique" message
            _lock_refusal(env, doc.name)
        raise
    frappe.db.commit()
    return doc


def _run_action(name: str, action: str, note: str | None = None, before_step=None):
    doc = _load_locked(name)
    try:
        path = sm.action_path(action, doc.status)
    except sm.TransitionError as e:
        frappe.throw(f"{name}: {e}", SessionStateError, title="Invalid session action")
    for target in path:
        if before_step:
            before_step(doc, target)
        doc = _step(doc, target, note or action)
    return doc


def create(work_orders, workstations=None, time_speed=60, sim_start_time=None, title=None) -> dict:
    sel = resolve_selection(work_orders, workstations)
    try:
        speed = sm.validate_speed(time_speed)
    except ValueError as e:
        frappe.throw(str(e))
    doc = frappe.get_doc({
        "doctype": DT, "title": title or f"{len(sel['work_orders'])} WO on {len(sel['workstations'])} workstations",
        "time_speed": speed, "sim_start_time": get_datetime(sim_start_time) if sim_start_time else None,
        "workstations": [{"workstation": n, "workstation_type": t} for n, t in sel["workstations"].items()],
        "work_orders": [{"work_order": w.name, "production_item": w.production_item, "qty": w.qty,
                         "status_at_selection": w.status, "operation_count": len(sel["operations"][w.name])}
                        for w in sel["work_orders"]],
        "transitions": [{"from_state": "", "to_state": sm.IDLE, "at": now_datetime(),
                         "by_user": frappe.session.user, "note": "created"}],
    })
    doc.insert(ignore_permissions=True)
    frappe.db.commit()
    return summary(doc)


def start(name: str) -> dict:
    doc = _load_locked(name)
    try:
        sm.action_path("start", doc.status)
    except sm.TransitionError as e:
        frappe.throw(f"{name}: {e}", SessionStateError, title="Invalid session action")
    # Pre-flight: a selection that went stale since create (e.g. a Work Order completed) leaves the session
    # IDLE; nothing has been claimed yet.
    resolve_selection([r.work_order for r in doc.work_orders], [r.workstation for r in doc.workstations])
    doc = _step(doc, sm.STARTING, "start requested")          # claims the environment (UNIQUE lock)
    try:
        assert_simulation_site()
        sel = resolve_selection([r.work_order for r in doc.work_orders], [r.workstation for r in doc.workstations])
        doc = _load_locked(name)
        now = now_datetime()
        doc.started_at = now
        doc.stopped_at = None
        from erpsim_session import machine                    # planned idle until each machine's first job
        if not doc.sim_start_time:                            # never replay time already recorded in the plant
            # 2026-12-08: plant-wide, not just this session's machines. The MES reports by date, so two sessions that
            # simulate the same dates on different machines would be mixed in one plant figure.
            doc.sim_start_time = ms.default_sim_start(
                now, machine.recorded_until(frappe.get_all("Workstation", pluck="name")))
        doc.sim_elapsed_seconds = 0
        doc.sim_time = doc.sim_start_time
        doc.last_error = None
        state = build_production_state(sel, now, doc.sim_start_time)
        machine.open_initial_entries(doc.name, state, doc.sim_start_time)
        machine.open_unscheduled_entries(doc.name, state, doc.sim_start_time)
        doc.production_state = json.dumps(state, default=str)
        doc = _step(doc, sm.RUNNING, "started", now=now)
    except Exception as e:
        frappe.db.rollback()
        msg = str(e) or e.__class__.__name__
        frappe.local.message_log = []
        failed = _load_locked(name)
        if failed.status == sm.STARTING:
            failed.last_error = f"start failed: {msg}"[:1000]
            _step(failed, sm.ERROR, failed.last_error)
        frappe.throw(f"Session {name} failed to start and is now {failed.status}: {msg}", title="Start failed")
    return summary(doc)


def pause(name: str) -> dict:
    return summary(_run_action(name, "pause"))


def resume(name: str) -> dict:
    return summary(_run_action(name, "resume"))


def _close_machine_mirrors(doc, why: str) -> None:
    """When the session ends (saved with the session): write the Downtime Entry of every breakdown still open and
    pause every running Job Card (Phase 5, workflow.close_at_stop), then resolve the MES Machine Issues the
    session's breakdowns still hold open (Phase 4)."""
    from erpsim_session import machine, workflow
    state = frappe.parse_json(doc.production_state) if doc.production_state else {}
    changed = bool(doc.sim_time and workflow.close_at_stop(doc.name, state, doc.sim_time, why).get("at"))
    if doc.sim_time and state.get("not_scheduled"):       # 2026-12-08: the plant's machines outside the session
        try:
            state["not_scheduled_closed"] = machine.close_unscheduled_entries(doc.name, state, doc.sim_time, why)
        except Exception as e:                             # never blocks the stop, as close_at_stop
            state.setdefault("warnings", []).append(f"could not close the not-scheduled Downtime Entries: {e}")
        changed = True
    if machine.close_open_mirrors(state, f"Simulation session {doc.name} {why}.") or changed:
        doc.production_state = json.dumps(state, default=str)


def stop(name: str, reason: str | None = None) -> dict:
    def stamp(doc, target):
        if target == sm.COMPLETED:
            doc.stopped_at = now_datetime()
            _close_machine_mirrors(doc, "stopped")
    return summary(_run_action(name, "stop", reason or "stop", before_step=stamp))


def tick(name: str) -> dict:
    """Persist the running clock (sim_time / elapsed) without changing state."""
    doc = _load_locked(name)
    if doc.status in sm.CLOCK_STATES:
        now = now_datetime()
        anchor = get_datetime(doc.clock_anchor) if doc.clock_anchor else None
        doc.sim_elapsed_seconds = sm.elapsed_now(doc.sim_elapsed_seconds, anchor, now, doc.time_speed, doc.status)
        doc.clock_anchor = now
        doc.sim_time = sm.sim_time(get_datetime(doc.sim_start_time), doc.sim_elapsed_seconds)
        doc.save(ignore_permissions=True)
        frappe.db.commit()
    return summary(doc)


SPEED_STATES = (sm.IDLE, sm.RUNNING, sm.PAUSED)


def set_speed(name: str, time_speed) -> dict:
    """Change the simulation speed. The clock is folded at the OLD speed first, so the simulated time already
    elapsed is kept and only the time after this call runs at the new speed. Allowed in IDLE, RUNNING, PAUSED."""
    try:
        speed = sm.validate_speed(time_speed)
    except ValueError as e:
        frappe.throw(str(e), frappe.ValidationError, title="Invalid time speed")
    doc = _load_locked(name)
    if doc.status not in SPEED_STATES:
        frappe.throw(f"Session {name} is {doc.status}; the speed can only be changed while it is "
                     f"{', '.join(SPEED_STATES)}.", SessionStateError, title="Speed not changeable")
    now = now_datetime()
    if doc.status in sm.CLOCK_STATES:
        anchor = get_datetime(doc.clock_anchor) if doc.clock_anchor else None
        doc.sim_elapsed_seconds = sm.elapsed_now(doc.sim_elapsed_seconds, anchor, now, doc.time_speed, doc.status)
        doc.clock_anchor = now
        doc.sim_time = sm.sim_time(get_datetime(doc.sim_start_time), doc.sim_elapsed_seconds)
    doc.time_speed = speed
    doc.save(ignore_permissions=True)
    frappe.db.commit()
    return summary(doc)


def request_reset(name: str, force=False) -> dict:
    """Move a session to RESETTING (it keeps the environment lock, so nothing can start). The baseline
    restore itself needs Docker, so it runs on the host: `python sim/simsession.py reset`."""
    force = str(force).strip().lower() in ("1", "true", "yes")

    def stamp(doc, target):
        if target == sm.COMPLETED:
            doc.stopped_at = now_datetime()
            _close_machine_mirrors(doc, "stopped for a reset")
        if target == sm.RESETTING:
            doc.reset_requested_at = now_datetime()
            doc.reset_requested_by = frappe.session.user
    doc = _load_locked(name)
    if not force and sm.holds_lock(doc.status) and doc.status != sm.RESETTING:
        frappe.throw(f"Session {name} is {doc.status}. Stop it first, or request the reset with force=1 "
                     "(which stops it, then resets).", SessionStateError, title="Session is active")
    if doc.status != sm.RESETTING:
        doc = _run_action(name, "reset_force" if force else "reset", "reset requested", before_step=stamp)
    out = summary(doc)
    out["next"] = f"The baseline restore runs on the host: {HOST_RESET}"
    return out


def mark_error(name: str, reason: str) -> dict:
    doc = _load_locked(name)
    doc.last_error = (reason or "error")[:1000]
    return summary(_step(doc, sm.ERROR, doc.last_error))


# --------------------------------------------------------------------------------------------------
# Read
# --------------------------------------------------------------------------------------------------
def summary(doc, *, full: bool = False) -> dict:
    now = now_datetime()
    anchor = get_datetime(doc.clock_anchor) if doc.clock_anchor else None
    elapsed = sm.elapsed_now(doc.sim_elapsed_seconds, anchor, now, doc.time_speed, doc.status)
    out = {
        "simulation_id": doc.name, "title": doc.title, "status": doc.status, "environment": doc.environment,
        "holds_environment_lock": bool(doc.active_lock), "start_timestamp": doc.started_at,
        "stop_timestamp": doc.stopped_at, "time_speed": doc.time_speed, "sim_start_time": doc.sim_start_time,
        "simulation_time": sm.sim_time(get_datetime(doc.sim_start_time), elapsed) if doc.sim_start_time else None,
        "sim_elapsed_seconds": round(elapsed, 3), "clock_running": doc.status in sm.CLOCK_STATES,
        "generated_event_count": doc.generated_event_count or 0,
        "workstations": [r.workstation for r in doc.workstations],
        "work_orders": [r.work_order for r in doc.work_orders],
        "production_state": frappe.parse_json(doc.production_state) if doc.production_state else None,
        "last_error": doc.last_error, "reset_requested_at": doc.reset_requested_at,
        "allowed_next_states": sorted(sm.TRANSITIONS[doc.status]),
    }
    if full:
        out["transitions"] = [{"from": t.from_state, "to": t.to_state, "at": t.at, "by": t.by_user,
                               "sim_time": t.sim_time, "note": t.note} for t in doc.transitions]
    return out


def status(name: str | None = None) -> dict:
    env = environment_key()
    holder = _holder(env)
    out = {"environment": env, "simulation_environment": 1, "server_time": now_datetime(),
           "environment_state": holder.status if holder else sm.IDLE,
           "active_session": summary(frappe.get_doc(DT, holder.name)) if holder else None,
           "session_count": frappe.db.count(DT)}
    if name:
        if not frappe.db.exists(DT, name):
            frappe.throw(f"Simulation Session {name!r} not found.", frappe.DoesNotExistError)
        out["session"] = summary(frappe.get_doc(DT, name), full=True)
    else:
        out["recent_sessions"] = frappe.get_all(DT, fields=["name", "status", "title", "creation", "started_at"],
                                                order_by="creation desc", limit=10)
    return out
