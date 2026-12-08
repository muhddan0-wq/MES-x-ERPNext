"""Machine state engine on the erpsim site (Phase 4).

Machines are the Workstations selected in a simulation session. Every state change goes through `transition()`,
which in ONE database transaction:
  1. locks the session row (SELECT ... FOR UPDATE; locking reads always see the latest committed data),
  2. returns the original event, unchanged, if the event id was already applied (idempotency),
  3. refuses unless the session is RUNNING (PAUSED / STOPPING / COMPLETED / ... refuse),
  4. reads the workstation's current state from its last event (IDLE at session start),
  5. checks (from, to, cause) against machine_state.TRANSITIONS,
  6. inserts a `Simulation Machine Event` (session, seq, sim time, cause, source, mes_oee mapping),
  7. mirrors a DOWN / REPAIRING episode into one MES Machine Issue (owner decision Q5),
  8. increments the session's generated_event_count and updates production_state.workstations[].machine_state,
  9. commits.

The event table is the source of truth; production_state is a cache of it, rebuilt by `machine_states()`.

Phase 5 additions:
  - a breakdown episode that closes (DOWN/REPAIRING -> RUNNING or IDLE) writes ONE standard ERPNext Downtime Entry
    (from/to in simulation time, stop_reason mapped from the opening fault) in the same transaction;
  - the workflow hook keeps the machine's running Job Card in step (paused when the machine leaves RUNNING,
    resumed when it is RUNNING again); its workflow events also count in generated_event_count;
  - workflow steps call transition(commit=False) inside their own locked transaction.

Phase 12: the Downtime Entry of a stop is written when the stop STARTS, open (to_time empty, downtime 0), and completed
(to_time, remarks, downtime) when the stop ends, so the MES sees a stopped machine as stopped while it lasts. ERPNext's
form marks to_time mandatory and (since ERPNext 16.61) refuses to_time <= from_time: the entry is inserted through
ERPNext's validation with a transient placeholder to_time one second after from_time (ms.open_entry_placeholder_end),
then its to_time is cleared in the same transaction to mark it open (the same representation ERPNext uses for an open
Job Card time log, and mes_oee reads an empty to_time as "until now"). The placeholder is never committed or counted.
A stop that ends at the instant it started has its open entry deleted (no entry, as before): zero-length intervals
are skipped, never padded (ms.has_duration).
"""
from __future__ import annotations

import json
import uuid

import frappe
from frappe.utils import get_datetime, get_time, now_datetime

from erpsim_session import machine_state as ms
from erpsim_session import state_machine as sm
from erpsim_session.session import DT as SESSION_DT, SessionStateError, _holder
from erpsim_session.guard import environment_key

EVENT_DT = "Simulation Machine Event"
ISSUE_DT = "MES Machine Issue"
SIM_TAG = "[SIMULATION]"


class MachineTransitionError(frappe.ValidationError):
    """The requested machine state change is not allowed (or its cause is not accepted)."""


class MachineEventConflict(frappe.ValidationError):
    """An event with this id exists but describes a different change."""


# --------------------------------------------------------------------------------------------------
# Reading
# --------------------------------------------------------------------------------------------------
def _session_row(name: str, *, lock: bool) -> dict:
    """The session fields the engine needs. With lock=True this is a locking read (latest committed data)
    that holds the session row until commit/rollback, which serialises every event of the session."""
    if not name:
        frappe.throw("A Simulation Session is required.", frappe.ValidationError)
    rows = frappe.db.sql(
        f"""SELECT name, status, environment, time_speed, sim_start_time, sim_elapsed_seconds, clock_anchor,
                   generated_event_count, production_state
            FROM `tabSimulation Session` WHERE name=%s {'FOR UPDATE' if lock else ''}""", name, as_dict=True)
    if not rows:
        frappe.throw(f"Simulation Session {name!r} not found.", frappe.DoesNotExistError)
    return rows[0]


def _now_elapsed(row: dict, now) -> float:
    anchor = get_datetime(row.clock_anchor) if row.clock_anchor else None
    return sm.elapsed_now(row.sim_elapsed_seconds, anchor, now, row.time_speed, row.status)


def _sim_dt(row: dict, elapsed: float):
    return sm.sim_time(get_datetime(row.sim_start_time), elapsed) if row.sim_start_time else None


def _workstations(name: str) -> list[str]:
    return [r.workstation for r in frappe.get_all("Simulation Session Workstation",
                                                  filters={"parent": name, "parenttype": SESSION_DT},
                                                  fields=["workstation"], order_by="idx asc")]


def _last_event(session: str, workstation: str | None = None, *, lock: bool = False):
    cond, args = "session=%s", [session]
    if workstation:
        cond += " AND workstation=%s"
        args.append(workstation)
    rows = frappe.db.sql(f"""SELECT name, seq, workstation, to_state, cause, sim_time, sim_elapsed_seconds,
                                    mes_machine_issue, event_id
                             FROM `tabSimulation Machine Event` WHERE {cond}
                             ORDER BY seq DESC LIMIT 1 {'FOR UPDATE' if lock else ''}""", args, as_dict=True)
    return rows[0] if rows else None


def _existing(event_id: str, *, lock: bool = False):
    rows = frappe.db.sql(f"""SELECT * FROM `tabSimulation Machine Event` WHERE event_id=%s
                             {'FOR UPDATE' if lock else ''}""", event_id, as_dict=True)
    return rows[0] if rows else None


def _event_out(e) -> dict:
    return {"event_id": e.event_id, "name": e.name, "session": e.session, "seq": e.seq,
            "workstation": e.workstation, "from_state": e.from_state, "to_state": e.to_state, "cause": e.cause,
            "cause_label": e.cause_label, "source": e.source, "sim_time": e.sim_time,
            "sim_elapsed_seconds": e.sim_elapsed_seconds, "previous_state_seconds": e.previous_state_seconds,
            "recorded_at": e.recorded_at, "by_user": e.by_user, "work_order": e.work_order, "note": e.note,
            "oee_state": e.oee_state, "oee_reason": e.oee_reason, "mes_machine_issue": e.mes_machine_issue,
            "downtime_entry": e.get("downtime_entry")}


def _resolve_session(session: str | None) -> str:
    if session:
        return session
    holder = _holder(environment_key())
    if not holder:
        frappe.throw("No active simulation session; pass session=<Simulation ID>.", frappe.ValidationError)
    return holder.name


# --------------------------------------------------------------------------------------------------
# The production_state cache
# --------------------------------------------------------------------------------------------------
def _summarise(entries: list[dict]) -> dict:
    return ms.summarise([e.get("machine_state") for e in entries])


def _update_cache(state: dict, ws: str, entry_update: dict) -> dict:
    entries = state.setdefault("workstations", [])
    entry = next((e for e in entries if e.get("workstation") == ws), None)
    if entry is None:
        entry = ms.initial_entry(ws, frappe.db.get_value("Workstation", ws, "workstation_type"), None)
        entries.append(entry)
    entry.update(entry_update)
    state["machine_summary"] = _summarise(entries)
    return state


# --------------------------------------------------------------------------------------------------
# MES Machine Issue mirror
# --------------------------------------------------------------------------------------------------
def _mirror(action: str | None, *, session: str, ws: str, cause: str, event_id: str, sim_time, open_issue):
    """Apply the mirror action to the workstation's MES Machine Issue; returns the issue name (or None)."""
    if action is None:
        return open_issue
    user, now = frappe.session.user, now_datetime()
    label = ms.CAUSE_LABELS.get(cause, cause)
    if action == ms.MIRROR_OPEN:
        doc = frappe.get_doc({
            "doctype": ISSUE_DT, "workstation": ws, **ms.issue_fields(cause), "status": "Open",
            "description": f"{SIM_TAG} {label} on {ws} at simulation time {sim_time} "
                           f"(session {session}, event {event_id}). Generated by the simulator, not a real machine.",
            "reported_by": user if frappe.db.exists("User", user) else None,
            "reported_by_name": "Simulator", "request_id": f"sim:{event_id}"[:140],
        })
        doc.flags.ignore_permissions = True
        doc.insert(ignore_permissions=True, ignore_mandatory=False)
        return doc.name
    if not open_issue or not frappe.db.exists(ISSUE_DT, open_issue):
        return None
    doc = frappe.get_doc(ISSUE_DT, open_issue)
    note = f"{SIM_TAG} {label} at simulation time {sim_time} (event {event_id})."
    if action == ms.MIRROR_PROGRESS:
        doc.status = "In Progress"
        doc.acknowledged_by = doc.acknowledged_by or (user if frappe.db.exists("User", user) else None)
        doc.acknowledged_on = doc.acknowledged_on or now
    elif action == ms.MIRROR_REOPEN:
        doc.status = "Open"
        doc.resolution_notes = ((doc.resolution_notes or "") + "\n" + note).strip()
    elif action == ms.MIRROR_RESOLVE:
        doc.status = "Resolved"
        doc.resolved_by = user if frappe.db.exists("User", user) else None
        doc.resolved_on = now
        doc.resolution_notes = ((doc.resolution_notes or "") + "\n" + note).strip()
    doc.save(ignore_permissions=True)
    return None if action == ms.MIRROR_RESOLVE else doc.name


def close_open_mirrors(state: dict, reason: str) -> list[str]:
    """When a session ends, resolve the MES Machine Issues it still has open, so the MES does not keep showing
    a simulated breakdown. Not a machine event (the session is no longer RUNNING). Mutates `state` (the
    session's production_state); the caller saves it with the session."""
    closed = []
    for e in state.get("workstations") or []:
        name = e.get("mes_machine_issue")
        if name and frappe.db.exists(ISSUE_DT, name) and \
                frappe.db.get_value(ISSUE_DT, name, "status") in ("Open", "Acknowledged", "In Progress"):
            doc = frappe.get_doc(ISSUE_DT, name)
            doc.status = "Resolved"
            doc.resolved_on = now_datetime()
            doc.resolution_notes = ((doc.resolution_notes or "") + f"\n{SIM_TAG} {reason}").strip()
            doc.save(ignore_permissions=True)
            e["mes_machine_issue"] = None
            closed.append(name)
    if closed:
        state["mirrors_closed_at_stop"] = closed
    return closed


# --------------------------------------------------------------------------------------------------
# Standard ERPNext Downtime Entry (Phase 5): one per closed breakdown episode, in simulation time
# --------------------------------------------------------------------------------------------------
DOWNTIME_DT = "Downtime Entry"


def _episode_start(session: str, ws: str):
    """The event that opened the workstation's current breakdown episode (entered DOWN from a working state)."""
    rows = frappe.db.sql("""SELECT event_id, cause, sim_time, sim_elapsed_seconds, mes_machine_issue
                            FROM `tabSimulation Machine Event`
                            WHERE session=%s AND workstation=%s AND to_state='DOWN'
                              AND from_state NOT IN ('DOWN', 'REPAIRING')
                            ORDER BY seq DESC LIMIT 1""", (session, ws), as_dict=True)
    return rows[0] if rows else None


OPEN_NOTE = "OPEN: the stop is still going on; the simulator sets the end when it ends"


def reason_available(reason: str | None) -> bool:
    """True when `reason` is an option of Downtime Entry.stop_reason on this site. The planned-idle reasons
    (ms.PLANNED_STOP_REASONS) exist only after mes_oee_setup.ensure_stop_reasons; until then they are skipped (with a
    warning) rather than failing the machine transition."""
    if reason not in ms.PLANNED_STOP_REASONS:
        return True
    options = frappe.get_meta(DOWNTIME_DT).get_field("stop_reason").options or ""
    return reason in [o.strip() for o in options.split("\n")]


def _skip_missing_reason(reason: str, ws: str, state: dict) -> None:
    msg = (f"No planned-idle Downtime Entry ({reason}) for {ws}: the stop reason is not an option on this site; run "
           "bench --site sim.localhost execute erpsim_session.mes_oee_setup.ensure_rules")
    warnings = state.setdefault("warnings", [])
    if msg not in warnings:
        warnings.append(msg)


def find_open_entry(ws: str, opened_by: str | None) -> str | None:
    """The open Downtime Entry (to_time empty) that the event `opened_by` wrote on `ws` (Phase 12)."""
    if not opened_by:
        return None
    rows = frappe.db.sql(f"""SELECT name FROM `tab{DOWNTIME_DT}` WHERE workstation=%s AND to_time IS NULL
                             AND remarks LIKE %s ORDER BY creation DESC LIMIT 1""",
                         (ws, f"%opened by event {opened_by}%"))
    return rows[0][0] if rows else None


def open_stop_entry(session: str, ws: str, *, reason: str, label: str, start_sim_time, opened_by: str,
                    state: dict) -> str | None:
    """Phase 12: the Downtime Entry of a stop that starts now, open until the stop ends. Runs in the caller's
    transaction; None (and a warning) when no Employee can be the operator."""
    from erpsim_session import workflow
    if not reason_available(reason):
        _skip_missing_reason(reason, ws, state)
        return None
    ctx = workflow.downtime_context(session, ws, state)
    if not ctx.get("operator"):
        state.setdefault("warnings", []).append(
            f"No Downtime Entry for {ws} {label} from {start_sim_time}: no active Employee in "
            f"{ctx.get('company') or 'the company'} to record as operator.")
        return None
    remarks = (f"{SIM_TAG} {label} on {ws}, simulation time {start_sim_time} onwards ({OPEN_NOTE}). Session {session}; "
               f"opened by event {opened_by}"
               + (f"; Work Order {ctx['work_order']}, Job Card {ctx['job_card']}" if ctx.get("job_card") else "")
               + ". Generated by the simulator, not a real machine.")
    doc = frappe.get_doc({"doctype": DOWNTIME_DT, "workstation": ws, "operator": ctx["operator"],
                          "from_time": get_datetime(start_sim_time),
                          # transient: ERPNext needs to_time > from_time; cleared below in this transaction
                          "to_time": ms.open_entry_placeholder_end(get_datetime(start_sim_time)),
                          "stop_reason": reason, "remarks": remarks})
    doc.insert()                                            # ERPNext validation and permissions, as for a closed one
    frappe.db.sql(f"UPDATE `tab{DOWNTIME_DT}` SET to_time=NULL, downtime=0 WHERE name=%s", doc.name)
    return doc.name


def _complete_entry(name: str, *, end_sim_time, remarks: str) -> str | None:
    """Close an open entry at end_sim_time. A stop with no duration (end at or before its start) leaves no entry:
    the open one is deleted rather than padded."""
    doc = frappe.get_doc(DOWNTIME_DT, name)
    if not ms.has_duration(get_datetime(doc.from_time), get_datetime(end_sim_time)):
        frappe.delete_doc(DOWNTIME_DT, name, ignore_permissions=True, force=True)
        return None
    doc.to_time = get_datetime(end_sim_time)
    doc.remarks = remarks
    doc.save()                                              # ERPNext validation again; downtime computed
    return doc.name


def write_downtime_entry(session: str, ws: str, *, end_sim_time, closing_event_id: str | None,
                         closing_cause: str | None, state: dict, mes_issue: str | None = None,
                         why: str | None = None) -> str | None:
    """Insert the standard Downtime Entry for the workstation's breakdown episode that ends at end_sim_time.
    from/to are simulation times; stop_reason is mapped from the fault that opened the episode; the operator
    is the Employee on the machine's running Job Card, else the first active Employee of the Work Order's
    company. Runs in the caller's transaction; returns the entry name (None if no Employee exists, which is
    recorded in production_state.warnings because Downtime Entry requires an operator)."""
    from erpsim_session import workflow
    start = _episode_start(session, ws)
    if not start:
        return None
    ctx = workflow.downtime_context(session, ws, state)
    if not ctx.get("operator"):
        state.setdefault("warnings", []).append(
            f"No Downtime Entry for the {ws} breakdown from {start.sim_time}: no active Employee in "
            f"{ctx.get('company') or 'the company'} to record as operator.")
        return None
    label = ms.CAUSE_LABELS.get(start.cause, start.cause)
    remarks = (f"{SIM_TAG} {label} on {ws}, simulation time {start.sim_time} to {end_sim_time}"
               f"{' (' + why + ')' if why else ''}. Session {session}; opened by event {start.event_id}"
               + (f", closed by event {closing_event_id} ({closing_cause})" if closing_event_id else "")
               + (f"; MES Machine Issue {mes_issue or start.mes_machine_issue}" if (mes_issue or start.mes_machine_issue) else "")
               + (f"; Work Order {ctx['work_order']}, Job Card {ctx['job_card']}" if ctx.get("job_card") else "")
               + ". Generated by the simulator, not a real machine.")
    open_name = find_open_entry(ws, start.event_id)        # Phase 12: written open when the breakdown started
    if open_name:
        return _complete_entry(open_name, end_sim_time=end_sim_time, remarks=remarks)
    if not ms.has_duration(get_datetime(start.sim_time), get_datetime(end_sim_time)):
        return None                                         # a zero-length breakdown leaves no entry
    doc = frappe.get_doc({"doctype": DOWNTIME_DT, "workstation": ws, "operator": ctx["operator"],
                          "from_time": get_datetime(start.sim_time), "to_time": get_datetime(end_sim_time),
                          "stop_reason": ms.downtime_stop_reason(start.cause), "remarks": remarks})
    doc.insert()                                            # ERPNext validation and permissions (Manufacturing User)
    return doc.name


def write_stop_entry(session: str, ws: str, *, state_name: str, cause: str, start_sim_time, end_sim_time,
                     opened_by: str | None, closing_event_id: str | None, closing_cause: str | None, state: dict,
                     why: str | None = None) -> str | None:
    """Phase 10: the standard Downtime Entry for one non-breakdown stop segment (setup, starved, blocked, quality hold,
    operator delay) from start_sim_time to end_sim_time. stop_reason from ms.stop_reason_for; the cause is in the
    remarks. Runs in the caller's transaction; None when the segment is not recorded or has no duration."""
    from erpsim_session import workflow
    reason = ms.stop_reason_for(state_name, cause)
    open_name = find_open_entry(ws, opened_by) if reason else None
    if open_name:                                           # its start may be earlier (planned idle from shift start)
        start_sim_time = frappe.db.get_value(DOWNTIME_DT, open_name, "from_time") or start_sim_time
    elif reason and not reason_available(reason):
        _skip_missing_reason(reason, ws, state)
        return None
    if not reason or not ms.has_duration(get_datetime(start_sim_time) if start_sim_time else None,
                                         get_datetime(end_sim_time)):
        if open_name:                                       # a zero-length stop leaves no entry (as before Phase 12)
            frappe.delete_doc(DOWNTIME_DT, open_name, ignore_permissions=True, force=True)
        return None
    ctx = workflow.downtime_context(session, ws, state)
    if not ctx.get("operator"):
        state.setdefault("warnings", []).append(
            f"No Downtime Entry for {ws} {state_name}/{cause} from {start_sim_time}: no active Employee in "
            f"{ctx.get('company') or 'the company'} to record as operator.")
        return None
    label = ms.CAUSE_LABELS.get(cause, cause)
    remarks = (f"{SIM_TAG} {state_name} / {label} on {ws}, simulation time {start_sim_time} to {end_sim_time}"
               f"{' (' + why + ')' if why else ''}. Session {session}"
               + (f"; opened by event {opened_by}" if opened_by else "")
               + (f", closed by event {closing_event_id} ({closing_cause})" if closing_event_id else "")
               + (f"; Work Order {ctx['work_order']}, Job Card {ctx['job_card']}" if ctx.get("job_card") else "")
               + ". Generated by the simulator, not a real machine.")
    if open_name:
        return _complete_entry(open_name, end_sim_time=end_sim_time, remarks=remarks)
    doc = frappe.get_doc({"doctype": DOWNTIME_DT, "workstation": ws, "operator": ctx["operator"],
                          "from_time": get_datetime(start_sim_time), "to_time": get_datetime(end_sim_time),
                          "stop_reason": reason, "remarks": remarks})
    doc.insert()
    return doc.name


def planned_idle_start(ws: str, sim_start) -> "dt.datetime":
    """Where the planned-idle entry at session start begins: the start of that day's shift (the Workstation's
    Working Hours, else OEE Settings' default shift), so the MES does not count the shift before the session as
    "No job card running". Never before anything already recorded on the machine that day (a Job Card time log or a
    Downtime Entry, open or closed): a planned entry over recorded running time would win over it in mes_oee."""
    import datetime as dt
    start = get_datetime(sim_start)
    enabled = ", enabled" if frappe.db.has_column("Workstation Working Hour", "enabled") else ""
    rows = frappe.db.sql(f"""SELECT start_time{enabled} FROM `tabWorkstation Working Hour`
                             WHERE parenttype='Workstation' AND parent=%s""", ws, as_dict=True)
    times = [r.start_time for r in rows if r.start_time is not None and r.get("enabled", 1) not in (0, "0")]
    if not times and frappe.db.exists("DocType", "OEE Settings"):
        default = frappe.db.get_single_value("OEE Settings", "default_shift_start")
        times = [default] if default else []
    if not times:
        return start
    shift = dt.datetime.combine(start.date(), min(get_time(t) for t in times))
    if shift >= start:
        return start
    p = {"ws": ws, "lo": shift, "start": start}
    floor = frappe.db.sql("""SELECT MAX(COALESCE(tl.to_time, %(start)s)) FROM `tabJob Card Time Log` tl
                             JOIN `tabJob Card` jc ON jc.name = tl.parent
                             WHERE jc.workstation=%(ws)s AND jc.docstatus < 2 AND tl.from_time < %(start)s
                               AND COALESCE(tl.to_time, %(start)s) > %(lo)s""", p)[0][0]
    floor2 = frappe.db.sql(f"""SELECT MAX(COALESCE(to_time, %(start)s)) FROM `tab{DOWNTIME_DT}`
                               WHERE workstation=%(ws)s AND docstatus < 2 AND from_time < %(start)s
                                 AND COALESCE(to_time, %(start)s) > %(lo)s""", p)[0][0]
    return min(start, max([shift] + [get_datetime(f) for f in (floor, floor2) if f]))


def recorded_until(workstations) -> "dt.datetime | None":
    """The latest time anything is recorded on these Workstations: the end (or, for an open one, the start) of a
    Downtime Entry or a Job Card time log. ms.default_sim_start starts a new session's clock no earlier."""
    ws = list(workstations or [])
    if not ws:
        return None
    marks = [
        frappe.db.sql(f"""SELECT MAX(COALESCE(to_time, from_time)) FROM `tab{DOWNTIME_DT}`
                          WHERE workstation IN %(ws)s AND docstatus < 2""", {"ws": tuple(ws)})[0][0],
        frappe.db.sql("""SELECT MAX(COALESCE(tl.to_time, tl.from_time)) FROM `tabJob Card Time Log` tl
                         JOIN `tabJob Card` jc ON jc.name = tl.parent
                         WHERE jc.workstation IN %(ws)s AND jc.docstatus < 2""", {"ws": tuple(ws)})[0][0],
    ]
    marks = [get_datetime(m) for m in marks if m]
    return max(marks) if marks else None


def open_initial_entries(session: str, state: dict, sim_start) -> list[str]:
    """At session start: every machine is IDLE before its first job, which the sim plans out of OEE. Open its
    planned-idle Downtime Entry (closed by the machine's first transition, or when the session stops). Runs in the
    caller's transaction; a machine with no Employee or no stop-reason option gets a warning instead."""
    out = []
    for e in state.get("workstations") or []:
        ws = e["workstation"]
        name = open_stop_entry(session, ws, reason=ms.NO_WORK_REASON,
                               label=f"{ms.INITIAL_STATE} / {ms.CAUSE_LABELS.get(ms.INITIAL_CAUSE, ms.INITIAL_CAUSE)}",
                               start_sim_time=planned_idle_start(ws, sim_start),
                               opened_by=ms.initial_opener(session, ws), state=state)
        if name:
            out.append(name)
    return out


def unscheduled_opener(session: str, workstation: str) -> str:
    return f"{session}:{workstation}:not_scheduled"


def open_unscheduled_entries(session: str, state: dict, sim_start) -> list[str]:
    """2026-12-08: the plant's other machines (not in the session) are not scheduled while the session runs. The MES
    Plant Dashboard covers every workstation, and mes_oee counts a machine with working hours and no Job Card as an
    unplanned idle loss, so without this the MES plant figure is far below the sim console's (which covers the
    session's machines). One planned "Machine not scheduled" Downtime Entry per other machine, open from the start of
    that day's shift until the session stops (close_unscheduled_entries). Recorded in state["not_scheduled"]."""
    mine = {e["workstation"] for e in state.get("workstations") or []}
    out = []
    for ws in frappe.get_all("Workstation", pluck="name", order_by="name asc"):
        if ws in mine:
            continue
        name = open_stop_entry(session, ws, reason=ms.NOT_SCHEDULED_REASON,
                               label="Not in the simulation session (not scheduled)",
                               start_sim_time=planned_idle_start(ws, sim_start),
                               opened_by=unscheduled_opener(session, ws), state=state)
        if name:
            out.append(ws)
    state["not_scheduled"] = out
    return out


def close_unscheduled_entries(session: str, state: dict, end_sim_time, why: str) -> list[str]:
    """Close the "Machine not scheduled" entries open_unscheduled_entries wrote, at the session's stop time."""
    done = []
    for ws in state.get("not_scheduled") or []:
        name = find_open_entry(ws, unscheduled_opener(session, ws))
        if not name:
            continue
        doc = frappe.get_doc(DOWNTIME_DT, name)
        remarks = (doc.remarks or "").replace(OPEN_NOTE, f"closed when the session {why}")
        if _complete_entry(name, end_sim_time=end_sim_time, remarks=remarks):
            done.append(name)
    return done


# --------------------------------------------------------------------------------------------------
# The transition
# --------------------------------------------------------------------------------------------------
def _same_request(e, ws, to_state, cause) -> bool:
    return e.workstation == ws and e.to_state == to_state and e.cause == cause


RETRIES = 3


def transition(session: str, workstation: str, to_state: str, cause: str, **kw) -> dict:
    """Apply one validated machine state change. Returns {"applied": bool, "duplicate": bool, "event": {...},
    "machine": {...}, "session": {...}}.

    MariaDB 11.8 runs with innodb_snapshot_isolation=ON: a locking read of a row changed after the transaction's
    read view raises "record has changed", which Frappe reports as QueryDeadlockError. So the transaction is
    ended right before the session row lock (nothing has been written yet), and a deadlock victim is retried;
    a retry is safe because the event id makes the change idempotent.

    Phase 5: a workflow step passes commit=False. It already holds the session row lock in its own transaction,
    so the machine event is written in THAT transaction (all or nothing with the step's ERPNext documents);
    nothing is committed or rolled back here and the step retries a deadlock itself. workflow_hook=False is
    passed by workflow steps that move the Job Card themselves (start / complete an operation)."""
    session = _resolve_session(session)                     # default: the environment's active session
    kw.setdefault("event_id", None)
    if kw["event_id"] in (None, ""):
        kw["event_id"] = f"{session}:{uuid.uuid4().hex}"   # fixed before any retry, so a retry cannot apply twice
    if kw.get("commit") is False:
        return _transition(session, workstation, to_state, cause, **kw)
    for attempt in range(1, RETRIES + 1):
        try:
            return _transition(session, workstation, to_state, cause, **kw)
        except frappe.QueryDeadlockError:
            frappe.db.rollback()
            frappe.local.message_log = []
            if attempt == RETRIES:
                raise


def _transition(session: str, workstation: str, to_state: str, cause: str, *, event_id: str | None = None,
                source: str | None = None, note: str | None = None, at_sim_seconds=None,
                work_order: str | None = None, internal: bool = False, commit: bool = True,
                workflow_hook: bool = True) -> dict:
    to_state = (to_state or "").strip().upper()
    cause = (cause or "").strip().lower()
    ws = (workstation or "").strip()
    try:
        eid = ms.check_event_id(event_id) if event_id not in (None, "") else None
        src = ms.check_source(source, internal=internal)
        ms.check_state(to_state)
    except (ms.MachineEventError, ms.MachineTransitionError) as e:
        frappe.throw(str(e), MachineTransitionError, title="Invalid machine event")

    if commit:
        frappe.db.commit()                                      # no read view before the lock (see transition)
    row = _session_row(session, lock=True)                     # serialises all events of this session
    if eid:
        prev = _existing(eid, lock=True)
        if prev:
            if prev.session != session or not _same_request(prev, ws, to_state, cause):
                frappe.throw(f"Event id {eid} was already used for {prev.workstation} {prev.from_state} -> "
                             f"{prev.to_state} ({prev.cause}) in {prev.session}; it is not applied again.",
                             MachineEventConflict, title="Event id already used")
            if commit:
                frappe.db.rollback()                            # nothing written; release the lock
            return {"applied": False, "duplicate": True, "event": _event_out(prev),
                    "session": {"simulation_id": session, "generated_event_count": row.generated_event_count}}
    else:
        eid = f"{session}:{uuid.uuid4().hex}"                 # direct callers of _transition only

    if row.status != sm.RUNNING:
        frappe.throw(f"Session {session} is {row.status}; machine events are only accepted while it is RUNNING.",
                     SessionStateError, title="Session not running")
    selected = _workstations(session)
    if ws not in selected:
        frappe.throw(f"Workstation {ws!r} is not part of session {session} (its workstations: "
                     f"{', '.join(selected)}).", MachineTransitionError, title="Unknown machine")
    if work_order and not frappe.db.exists("Simulation Session Work Order",
                                           {"parent": session, "work_order": work_order}):
        frappe.throw(f"Work Order {work_order} is not part of session {session}.", MachineTransitionError)

    last_ws = _last_event(session, ws, lock=True)
    current = last_ws.to_state if last_ws else ms.INITIAL_STATE
    try:
        ms.check_transition(current, to_state, cause)
    except ms.MachineTransitionError as e:
        frappe.throw(f"{ws}: {e}", MachineTransitionError, title="Invalid machine transition")

    now = now_datetime()
    last_any = _last_event(session, lock=True)
    try:
        at = ms.event_sim_seconds(at_sim_seconds, last_any.sim_elapsed_seconds if last_any else 0.0,
                                  _now_elapsed(row, now))
    except ms.MachineEventError as e:
        frappe.throw(str(e), MachineTransitionError, title="Invalid machine event time")
    seq = (last_any.seq if last_any else 0) + 1
    since = float(last_ws.sim_elapsed_seconds) if last_ws else 0.0
    sim_dt = _sim_dt(row, at)
    oee_state, oee_reason = ms.oee_mapping(to_state, cause)

    state = frappe.parse_json(row.production_state) if row.production_state else {}
    entry = next((e for e in state.get("workstations") or [] if e.get("workstation") == ws), {})
    open_issue = entry.get("mes_machine_issue") or (last_ws.mes_machine_issue if last_ws and
                                                     current in ms.BREAKDOWN_STATES else None)
    action = ms.mirror_action(current, to_state)
    try:
        issue = _mirror(action, session=session, ws=ws, cause=cause, event_id=eid, sim_time=sim_dt,
                        open_issue=open_issue)
        downtime = None
        if ms.breakdown_closed(current, to_state):          # Phase 5: standard ERPNext Downtime Entry
            downtime = write_downtime_entry(session, ws, end_sim_time=sim_dt, closing_event_id=eid,
                                            closing_cause=cause, state=state,
                                            mes_issue=open_issue)
        elif last_ws and ms.stop_reason_for(current, last_ws.cause):   # Phase 10: other stops of a job
            downtime = write_stop_entry(session, ws, state_name=current, cause=last_ws.cause,
                                        start_sim_time=last_ws.sim_time, end_sim_time=sim_dt,
                                        opened_by=last_ws.event_id, closing_event_id=eid, closing_cause=cause,
                                        state=state)
        elif not last_ws and row.get("sim_start_time"):      # planned idle since session start (no event yet)
            downtime = write_stop_entry(session, ws, state_name=ms.INITIAL_STATE, cause=ms.INITIAL_CAUSE,
                                        start_sim_time=row.sim_start_time, end_sim_time=sim_dt,
                                        opened_by=ms.initial_opener(session, ws), closing_event_id=eid,
                                        closing_cause=cause, state=state)
        opened = None                                       # Phase 12: the next stop's entry, open from now
        if to_state == ms.DOWN and current not in ms.BREAKDOWN_STATES:
            opened = open_stop_entry(session, ws, reason=ms.downtime_stop_reason(cause),
                                     label=ms.CAUSE_LABELS.get(cause, cause), start_sim_time=sim_dt, opened_by=eid,
                                     state=state)
        elif ms.stop_reason_for(to_state, cause):
            opened = open_stop_entry(session, ws, reason=ms.stop_reason_for(to_state, cause),
                                     label=f"{to_state} / {ms.CAUSE_LABELS.get(cause, cause)}", start_sim_time=sim_dt,
                                     opened_by=eid, state=state)
        downtime = downtime or opened
        ev = frappe.get_doc({
            "doctype": EVENT_DT, "session": session, "seq": seq, "event_id": eid, "workstation": ws,
            "from_state": current, "to_state": to_state, "cause": cause,
            "cause_label": ms.CAUSE_LABELS.get(cause, cause), "source": src, "note": (note or None),
            "sim_time": sim_dt, "sim_elapsed_seconds": at, "previous_state_seconds": max(at - since, 0.0),
            "recorded_at": now, "by_user": frappe.session.user, "work_order": work_order or None,
            "oee_state": oee_state, "oee_reason": oee_reason,
            "mes_machine_issue": issue or (open_issue if action == ms.MIRROR_RESOLVE else None),
            "downtime_entry": downtime,
        })
        ev.flags.via_machine_engine = True
        ev.insert(ignore_permissions=True)
        _update_cache(state, ws, {"machine_state": to_state, "cause": cause, "since_sim_time": str(sim_dt),
                                  "since_sim_seconds": at, "last_event_id": eid,
                                  "event_count": int(entry.get("event_count") or 0) + 1,
                                  "mes_machine_issue": issue})
        extra = 0
        if workflow_hook:                                   # Phase 5: the Job Card follows the machine
            from erpsim_session import workflow
            extra = workflow.on_machine_transition(session=session, ws=ws, from_state=current,
                                                   to_state=to_state, cause=cause, sim_dt=sim_dt, at=at,
                                                   machine_event_id=eid, state=state)
        count = int(row.generated_event_count or 0) + 1 + extra
        frappe.db.sql("UPDATE `tabSimulation Session` SET generated_event_count=%s, production_state=%s "
                      "WHERE name=%s", (count, json.dumps(state, default=str), session))
        if commit:
            frappe.db.commit()
    except Exception as e:
        if not commit:                                      # the workflow step owns the transaction
            raise
        frappe.db.rollback()
        if isinstance(e, frappe.QueryDeadlockError):
            raise
        if isinstance(e, frappe.UniqueValidationError) or _unique_violation(e):
            frappe.local.message_log = []
            prev = _existing(eid)
            if prev and prev.session == session and _same_request(prev, ws, to_state, cause):
                return {"applied": False, "duplicate": True, "event": _event_out(prev),
                        "session": {"simulation_id": session}}
        raise
    return {"applied": True, "duplicate": False, "event": _event_out(ev),
            "machine": machine_view(session, ws, ev, now_elapsed=at, row=row),
            "session": {"simulation_id": session, "status": row.status, "generated_event_count": count}}


def _unique_violation(e) -> bool:
    try:
        return bool(frappe.db.is_unique_key_violation(e))
    except Exception:
        return False


def machine_view(session: str, ws: str, last, *, now_elapsed: float, row=None, ws_type=None) -> dict:
    state = last.to_state if last else ms.INITIAL_STATE
    cause = last.cause if last else ms.INITIAL_CAUSE
    since = float(last.sim_elapsed_seconds) if last else 0.0
    oee_state, oee_reason = ms.oee_mapping(state, cause)
    return {"workstation": ws, "workstation_type": ws_type, "machine_state": state, "cause": cause,
            "cause_label": ms.CAUSE_LABELS.get(cause, cause),
            "since_sim_time": last.sim_time if last else (row.sim_start_time if row else None),
            "seconds_in_state": round(max(now_elapsed - since, 0.0), 3),
            "last_event_id": last.event_id if last else None, "oee_state": oee_state, "oee_reason": oee_reason,
            "mes_machine_issue": (last.mes_machine_issue if last and state in ms.BREAKDOWN_STATES else None),
            "allowed_next": ms.allowed_next(state)}


# --------------------------------------------------------------------------------------------------
# Read API
# --------------------------------------------------------------------------------------------------
def machine_states(session: str | None = None) -> dict:
    """Current state of every machine in a session, from the event table (the source of truth); also says
    whether the production_state cache agrees."""
    name = _resolve_session(session)
    row = _session_row(name, lock=False)
    now_el = _now_elapsed(row, now_datetime())
    types = dict(frappe.get_all("Simulation Session Workstation", filters={"parent": name},
                                fields=["workstation", "workstation_type"], as_list=True))
    last = {r.workstation: r for r in frappe.db.sql(
        """SELECT e.* FROM `tabSimulation Machine Event` e
           JOIN (SELECT workstation, MAX(seq) AS seq FROM `tabSimulation Machine Event` WHERE session=%s
                 GROUP BY workstation) m ON m.workstation=e.workstation AND m.seq=e.seq
           WHERE e.session=%s""", (name, name), as_dict=True)}
    machines = [machine_view(name, ws, last.get(ws), now_elapsed=now_el, row=row, ws_type=types.get(ws))
                for ws in _workstations(name)]
    cache = frappe.parse_json(row.production_state) if row.production_state else {}
    cached = {e.get("workstation"): e.get("machine_state") for e in cache.get("workstations") or []}
    return {"simulation_id": name, "status": row.status, "accepting_events": row.status == sm.RUNNING,
            "simulation_time": _sim_dt(row, now_el), "sim_elapsed_seconds": round(now_el, 3),
            "generated_event_count": row.generated_event_count or 0,
            "machine_event_count": frappe.db.count(EVENT_DT, {"session": name}),
            "summary": _summarise(machines), "machines": machines,
            "cache_consistent": all(cached.get(m["workstation"]) == m["machine_state"] for m in machines)}


def machine_history(session: str | None = None, workstation: str | None = None, limit=200,
                    after_seq=None) -> dict:
    name = _resolve_session(session)
    filters = {"session": name}
    if workstation:
        filters["workstation"] = workstation
    if after_seq not in (None, ""):
        filters["seq"] = [">", int(after_seq)]
    limit = max(1, min(int(limit or 200), 5000))
    rows = frappe.get_all(EVENT_DT, filters=filters, fields=["*"], order_by="seq asc", limit_page_length=limit)
    return {"simulation_id": name, "workstation": workstation, "count": len(rows),
            "events": [_event_out(frappe._dict(r)) for r in rows]}


def oee_events(session: str | None = None, workstation: str | None = None,
               setup_allowance_minutes=ms.DEFAULT_SETUP_ALLOWANCE_MIN) -> dict:
    """The session's machine history as mes_oee MachineEvent fields (plus the implicit IDLE start of each
    machine), the DowntimeRule fields for every reason, and the window [simulation start, simulation now]."""
    name = _resolve_session(session)
    row = _session_row(name, lock=False)
    if not row.sim_start_time:
        frappe.throw(f"Session {name} has not started; it has no simulation time yet.")
    now_el = _now_elapsed(row, now_datetime())
    machines = [workstation] if workstation else _workstations(name)
    events = [ms.initial_oee_event(name, ws, get_datetime(row.sim_start_time)) for ws in machines]
    for r in machine_history(name, workstation, limit=5000)["events"]:
        events.append(ms.oee_event(session=name, workstation=r["workstation"], event_id=r["event_id"],
                                   to_state=r["to_state"], cause=r["cause"], sim_time=get_datetime(r["sim_time"]),
                                   source=r["source"], work_order=r["work_order"], seq=r["seq"]))
    return {"session": name, "status": row.status, "workstations": machines,
            "window_start": ms._iso(get_datetime(row.sim_start_time)),
            "window_end": ms._iso(_sim_dt(row, now_el)), "events": events,
            "downtime_rules": ms.oee_downtime_rules(float(setup_allowance_minutes)),
            "note": "Feed to mes_oee unchanged: MachineEvent(**event) with ts parsed; DowntimeRule(**rule)."}
