"""Machine state engine rules (Phase 4): the 9 machine states, the explicit transition table with the causes
each move accepts, event ids, the simulation-time rule for events, the mapping onto mes_oee's 4 states,
and the MES Machine Issue mirror rule.

Pure Python (standard library only, no Frappe and no mes_oee import) so the rules can be unit-tested on any host:

    python -m unittest discover -s sim/apps/erpsim_session/erpsim_session/tests -t sim/apps/erpsim_session

The Frappe side (machine.py) calls these functions and never decides a transition on its own. A machine
changes state only through a (from, to) pair in TRANSITIONS *and* a cause that pair accepts: there is no
random or cause-less switch.
"""
from __future__ import annotations

import datetime as dt
import re
from typing import Iterable

RUNNING = "RUNNING"
IDLE = "IDLE"
DOWN = "DOWN"
REPAIRING = "REPAIRING"
SETUP = "SETUP"
STARVED = "STARVED"
BLOCKED = "BLOCKED"
QUALITY_HOLD = "QUALITY_HOLD"
OFFLINE = "OFFLINE"

STATES = (RUNNING, IDLE, DOWN, REPAIRING, SETUP, STARVED, BLOCKED, QUALITY_HOLD, OFFLINE)

# Every selected workstation starts a session IDLE (powered, no production yet). This start state is implicit:
# it is not stored as an event; history and the mes_oee export add it at the session's simulation start.
INITIAL_STATE = IDLE
INITIAL_CAUSE = "session_start"

# Who asked for the change. MANUAL = an operator or API caller; ENGINE = the simulator itself (production
# conditions, from Phase 5/6 on). SYSTEM is reserved for the app's own housekeeping and is not accepted
# from callers.
MANUAL = "MANUAL"
ENGINE = "ENGINE"
SYSTEM = "SYSTEM"
SOURCES = (MANUAL, ENGINE, SYSTEM)
CALLER_SOURCES = (MANUAL, ENGINE)

# --------------------------------------------------------------------------------------------------
# Causes. Each cause has a label (for desk/MES) and belongs to the states it can lead into.
# --------------------------------------------------------------------------------------------------
FAULTS = frozenset({"minor_breakdown", "major_breakdown", "mechanical_failure", "electrical_failure",
                    "tool_breakage", "safety_stop"})
SETUP_CAUSES = frozenset({"changeover", "tooling_change", "first_article_check"})
OFFLINE_CAUSES = frozenset({"shift_end", "planned_maintenance", "power_off"})

CAUSE_LABELS: dict[str, str] = {
    INITIAL_CAUSE: "Session start",
    # -> RUNNING
    "production_start": "Production started", "operator_returned": "Operator returned",
    "repair_complete": "Repair complete", "setup_complete": "Setup complete",
    "material_available": "Material available", "downstream_cleared": "Downstream cleared",
    "quality_released": "Quality hold released",
    # -> IDLE
    "no_work": "No work scheduled", "operator_break": "Operator break",
    "scheduled_break": "Outside working hours (break or end of shift)",
    "unit_wont_fit": "Too close to a break or shift end to start a unit",
    "operator_unavailable": "Operator unavailable", "job_complete": "Job complete",
    "setup_cancelled": "Setup cancelled", "power_on": "Powered on", "shift_start": "Shift start",
    # -> DOWN
    "minor_breakdown": "Minor breakdown", "major_breakdown": "Major breakdown",
    "mechanical_failure": "Mechanical failure", "electrical_failure": "Electrical failure",
    "tool_breakage": "Tool breakage", "safety_stop": "Safety stop",
    "repair_failed": "Repair failed", "spare_part_wait": "Waiting for spare part",
    # -> REPAIRING
    "repair_started": "Repair started",
    # -> SETUP
    "changeover": "Changeover", "tooling_change": "Tooling change",
    "first_article_check": "First-article check", "adjustment": "Adjustment after quality hold",
    # -> STARVED
    "material_shortage": "Material shortage", "upstream_stopped": "Upstream stopped",
    "missing_component": "Missing component",
    # -> BLOCKED
    "downstream_full": "Downstream full", "downstream_stopped": "Downstream stopped",
    # -> QUALITY_HOLD
    "defect_detected": "Defect detected", "inspection_failed": "Inspection failed",
    "spc_out_of_control": "SPC out of control", "first_article_failed": "First-article check failed",
    # -> OFFLINE
    "shift_end": "Shift end", "planned_maintenance": "Planned maintenance", "power_off": "Powered off",
}

# --------------------------------------------------------------------------------------------------
# The only allowed moves, each with the causes it accepts. Anything else (including "to the same state")
# is rejected. Notes on what is deliberately NOT allowed:
#   DOWN -> RUNNING / IDLE        a breakdown is always repaired first (DOWN -> REPAIRING -> ...)
#   DOWN / REPAIRING -> OFFLINE   a broken machine is repaired before it is switched off
#   RUNNING -> OFFLINE            production stops (IDLE) before a machine goes offline
#   OFFLINE -> RUNNING            a machine powers on (IDLE) before it produces
# --------------------------------------------------------------------------------------------------
TRANSITIONS: dict[tuple[str, str], frozenset[str]] = {
    # from RUNNING
    (RUNNING, IDLE): frozenset({"no_work", "operator_break", "operator_unavailable", "job_complete",
                                "scheduled_break", "unit_wont_fit"}),
    (RUNNING, DOWN): FAULTS,
    (RUNNING, SETUP): SETUP_CAUSES,
    (RUNNING, STARVED): frozenset({"material_shortage", "upstream_stopped", "missing_component"}),
    (RUNNING, BLOCKED): frozenset({"downstream_full", "downstream_stopped"}),
    (RUNNING, QUALITY_HOLD): frozenset({"defect_detected", "inspection_failed", "spc_out_of_control"}),
    # from IDLE
    (IDLE, RUNNING): frozenset({"production_start", "operator_returned"}),
    (IDLE, SETUP): SETUP_CAUSES,
    (IDLE, DOWN): FAULTS,
    (IDLE, OFFLINE): OFFLINE_CAUSES,
    # from DOWN
    (DOWN, REPAIRING): frozenset({"repair_started"}),
    # from REPAIRING
    (REPAIRING, RUNNING): frozenset({"repair_complete"}),
    (REPAIRING, IDLE): frozenset({"repair_complete"}),
    (REPAIRING, DOWN): frozenset({"repair_failed", "spare_part_wait"}),
    # from SETUP
    (SETUP, RUNNING): frozenset({"setup_complete"}),
    (SETUP, IDLE): frozenset({"setup_complete", "setup_cancelled"}),
    (SETUP, DOWN): FAULTS,
    (SETUP, QUALITY_HOLD): frozenset({"first_article_failed"}),
    # from STARVED
    (STARVED, RUNNING): frozenset({"material_available"}),
    (STARVED, IDLE): frozenset({"material_available", "no_work"}),
    (STARVED, DOWN): FAULTS,
    # from BLOCKED
    (BLOCKED, RUNNING): frozenset({"downstream_cleared"}),
    (BLOCKED, IDLE): frozenset({"downstream_cleared", "no_work"}),
    (BLOCKED, DOWN): FAULTS,
    # from QUALITY_HOLD
    (QUALITY_HOLD, RUNNING): frozenset({"quality_released"}),
    (QUALITY_HOLD, IDLE): frozenset({"quality_released", "no_work"}),
    (QUALITY_HOLD, SETUP): frozenset({"adjustment"}),
    (QUALITY_HOLD, DOWN): FAULTS,
    # from OFFLINE
    (OFFLINE, IDLE): frozenset({"power_on", "shift_start"}),
}


class MachineTransitionError(ValueError):
    """A requested machine state change is not in TRANSITIONS, or its cause is not accepted."""


class MachineEventError(ValueError):
    """An event's id, source or simulation time is invalid."""


def check_state(state: str) -> None:
    if state not in STATES:
        raise MachineTransitionError(f"unknown machine state {state!r}; expected one of {', '.join(STATES)}")


def allowed_next(state: str) -> dict[str, list[str]]:
    """Target state -> sorted causes, for every move allowed from `state`."""
    check_state(state)
    return {to: sorted(causes) for (frm, to), causes in sorted(TRANSITIONS.items()) if frm == state}


def can_transition(current: str, target: str, cause: str | None = None) -> bool:
    causes = TRANSITIONS.get((current, target))
    if causes is None:
        return False
    return cause is None or cause in causes


def check_transition(current: str, target: str, cause: str | None) -> None:
    """Raise MachineTransitionError unless current -> target is allowed *with* this cause."""
    check_state(current)
    check_state(target)
    causes = TRANSITIONS.get((current, target))
    if causes is None:
        nxt = ", ".join(allowed_next(current)) or "none"
        raise MachineTransitionError(f"machine transition {current} -> {target} is not allowed "
                                     f"(from {current}: {nxt})")
    if not cause:
        raise MachineTransitionError(f"machine transition {current} -> {target} needs a cause "
                                     f"(one of: {', '.join(sorted(causes))})")
    if cause not in causes:
        raise MachineTransitionError(f"cause {cause!r} is not valid for {current} -> {target} "
                                     f"(valid: {', '.join(sorted(causes))})")


def replay(steps: Iterable[tuple[str, str, str]], start: str = INITIAL_STATE) -> str:
    """Validate a whole history of (from, to, cause) steps from `start`; returns the final state.
    Each step's `from` must equal the state the previous step left."""
    state = start
    for i, (frm, to, cause) in enumerate(steps, 1):
        if frm != state:
            raise MachineTransitionError(f"step {i}: history says {frm} -> {to}, but the machine was {state}")
        check_transition(frm, to, cause)
        state = to
    return state


# --------------------------------------------------------------------------------------------------
# Events: ids, sources and simulation time
# --------------------------------------------------------------------------------------------------
EVENT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:\-]{0,139}$")


def check_event_id(event_id: str) -> str:
    """Caller-supplied idempotency key: 1-140 chars of letters, digits and . _ : - (starting alphanumeric)."""
    eid = str(event_id or "").strip()
    if not EVENT_ID_RE.match(eid):
        raise MachineEventError(f"event id {event_id!r} is invalid: use 1-140 characters of letters, digits "
                                "and . _ : - starting with a letter or digit")
    return eid


def check_source(source: str | None, *, internal: bool = False) -> str:
    src = (source or MANUAL).strip().upper()
    allowed = SOURCES if internal else CALLER_SOURCES
    if src not in allowed:
        raise MachineEventError(f"event source {source!r} is not one of {', '.join(allowed)}")
    return src


def event_sim_seconds(requested, last_event_s: float | None, now_s: float, *, tolerance: float = 1.0) -> float:
    """Simulated seconds (since the session's simulation start) at which an event happens.

    Default: now. A caller (e.g. the Phase 6 generator) may place an event earlier than now, but never before
    the session's previous machine event (history stays in time order) and never in the future."""
    last = float(last_event_s or 0.0)
    if requested in (None, ""):
        return max(float(now_s), last)
    try:
        at = float(requested)
    except (TypeError, ValueError):
        raise MachineEventError(f"at_sim_seconds {requested!r} is not a number") from None
    if at < 0:
        raise MachineEventError(f"at_sim_seconds {at} is negative")
    if at < last:
        raise MachineEventError(f"at_sim_seconds {at} is before the session's previous machine event ({last})")
    if at > now_s + tolerance:
        raise MachineEventError(f"at_sim_seconds {at} is in the future (simulation time is {now_s:.3f})")
    return min(at, max(now_s, last))


# --------------------------------------------------------------------------------------------------
# mes_oee mapping (SIMULATOR-ARCHITECTURE section 5). mes_oee knows 4 states: RUNNING, PAUSED, DOWN, STOPPED.
# The machine state and cause travel in the reason "<STATE>/<cause>", and oee_downtime_rules() says which
# reasons are planned (not a loss). The engine itself is not changed.
# --------------------------------------------------------------------------------------------------
OEE_RUNNING, OEE_PAUSED, OEE_DOWN, OEE_STOPPED = "RUNNING", "PAUSED", "DOWN", "STOPPED"
OEE_STATE: dict[str, str] = {
    RUNNING: OEE_RUNNING,
    DOWN: OEE_DOWN, REPAIRING: OEE_DOWN,
    IDLE: OEE_STOPPED, OFFLINE: OEE_STOPPED,
    SETUP: OEE_PAUSED, STARVED: OEE_PAUSED, BLOCKED: OEE_PAUSED, QUALITY_HOLD: OEE_PAUSED,
}
OEE_CATEGORY: dict[str, str] = {
    DOWN: "Breakdown", REPAIRING: "Repair", IDLE: "Idle", OFFLINE: "Not scheduled", SETUP: "Changeover",
    STARVED: "Material", BLOCKED: "Blocked", QUALITY_HOLD: "Quality",
}
# Planned time is removed from Planned Production Time instead of counted as a loss.
#   IDLE because there is no work (or before the first job of the session): not scheduled.
#   OFFLINE: not scheduled.  SETUP: planned, up to the setup allowance; the excess is a loss (mes_oee rule),
#   except an adjustment after a quality hold, which is always a loss.
PLANNED_IDLE_CAUSES = frozenset({"no_work", INITIAL_CAUSE})
# Calendar (2026-12-08): the generator follows the plant's working calendar (Workstation Working Hours, else OEE
# Settings' default shift). At a break or the end of a shift a running machine goes IDLE/scheduled_break (its Job
# Card pauses) and back to RUNNING when the next working period starts. That time is outside planned production in
# mes_oee (a break between working-hour rows, or outside the shift), so it is planned here too, and no Downtime
# Entry is written for it: the calendar already says it is not working time.
SCHEDULED_BREAK = "scheduled_break"
CALENDAR_IDLE_CAUSES = frozenset({SCHEDULED_BREAK})
# Owner choice 2026-12-08 ("Yes, change the sim"): a machine does not start a unit it cannot finish before the next
# break or the end of the shift; it stands IDLE/unit_wont_fit until then. That is working time with no Job Card
# running, an idle loss in mes_oee ("No job card running"), so it is unplanned here too and, like job_complete, no
# Downtime Entry is written. Without it a unit started at 16:56 and finished at 08:03 the next working day credits a
# whole unit to the morning, and that day's Performance goes over 100 %.
UNIT_WONT_FIT = "unit_wont_fit"
UNPLANNED_SETUP_CAUSES = frozenset({"adjustment"})
DEFAULT_SETUP_ALLOWANCE_MIN = 30.0


def oee_reason(state: str, cause: str | None) -> str | None:
    check_state(state)
    return None if state == RUNNING else f"{state}/{cause or 'unspecified'}"


def oee_mapping(state: str, cause: str | None) -> tuple[str, str | None]:
    """(mes_oee state, mes_oee reason) for one of the 9 machine states."""
    check_state(state)
    return OEE_STATE[state], oee_reason(state, cause)


def entry_causes(state: str) -> list[str]:
    causes = {c for (_, to), cs in TRANSITIONS.items() if to == state for c in cs}
    if state == INITIAL_STATE:
        causes.add(INITIAL_CAUSE)
    return sorted(causes)


def oee_downtime_rules(setup_allowance_minutes: float = DEFAULT_SETUP_ALLOWANCE_MIN) -> list[dict]:
    """mes_oee DowntimeRule fields for every reason this engine can emit (dicts: the app does not import
    mes_oee; the host adapter builds DowntimeRule(**rule))."""
    rules = []
    for state in STATES:
        if state == RUNNING:
            continue
        for cause in entry_causes(state):
            planned = (state == OFFLINE or (state == SETUP and cause not in UNPLANNED_SETUP_CAUSES)
                       or (state == IDLE and cause in PLANNED_IDLE_CAUSES | CALENDAR_IDLE_CAUSES))
            rules.append({"reason": oee_reason(state, cause), "planned": planned,
                          "max_planned_minutes": float(setup_allowance_minutes) if state == SETUP and planned else None,
                          "category": OEE_CATEGORY[state]})
    return rules


def _iso(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, dt.datetime):
        return value.isoformat()
    return str(value).replace(" ", "T")


def oee_event(*, session: str, workstation: str, event_id: str, to_state: str, cause: str | None,
              sim_time, source: str = MANUAL, work_order: str | None = None, seq: int | None = None) -> dict:
    """A machine event as the fields of a mes_oee MachineEvent (event_type STATE, source SIMULATED,
    machine = ERPNext Workstation, run_id = Simulation ID, ts = simulation time)."""
    state4, reason = oee_mapping(to_state, cause)
    payload = {"state": state4, "sim_state": to_state, "cause": cause, "trigger_source": source}
    if reason:
        payload["reason"] = reason
    if seq is not None:
        payload["seq"] = seq
    return {"machine": workstation, "event_type": "STATE", "ts": _iso(sim_time), "source": "SIMULATED",
            "payload": payload, "event_id": event_id, "work_order": work_order, "run_id": session}


def initial_oee_event(session: str, workstation: str, sim_start) -> dict:
    return oee_event(session=session, workstation=workstation, event_id=f"{session}:init:{workstation}",
                     to_state=INITIAL_STATE, cause=INITIAL_CAUSE, sim_time=sim_start, source=SYSTEM, seq=0)


# --------------------------------------------------------------------------------------------------
# MES Machine Issue mirror (owner decision Q5, 2026-12-03): a DOWN/REPAIRING episode is mirrored into one
# MES Machine Issue so the existing MES sees the breakdown. The sim event table stays the source of truth.
# --------------------------------------------------------------------------------------------------
BREAKDOWN_STATES = frozenset({DOWN, REPAIRING})
MIRROR_OPEN, MIRROR_PROGRESS, MIRROR_REOPEN, MIRROR_RESOLVE = "open", "in_progress", "reopen", "resolve"

ISSUE_TYPE = {
    "minor_breakdown": "Machine Stalled", "major_breakdown": "Machine Breakdown",
    "mechanical_failure": "Mechanical Failure", "electrical_failure": "Electrical Failure",
    "tool_breakage": "Mechanical Failure", "safety_stop": "Safety Concern",
}
ISSUE_SEVERITY = {
    "minor_breakdown": "Medium", "major_breakdown": "High", "mechanical_failure": "High",
    "electrical_failure": "High", "tool_breakage": "Medium", "safety_stop": "Critical",
}


def mirror_action(current: str, target: str) -> str | None:
    """What a transition does to the workstation's mirrored MES Machine Issue."""
    if target == DOWN and current != REPAIRING:
        return MIRROR_OPEN
    if current == DOWN and target == REPAIRING:
        return MIRROR_PROGRESS
    if current == REPAIRING and target == DOWN:
        return MIRROR_REOPEN
    if current in BREAKDOWN_STATES and target not in BREAKDOWN_STATES:
        return MIRROR_RESOLVE
    return None


def issue_fields(cause: str) -> dict:
    return {"issue_type": ISSUE_TYPE.get(cause, "Other"), "severity": ISSUE_SEVERITY.get(cause, "Medium"),
            "machine_status": "Completely Down"}


# --------------------------------------------------------------------------------------------------
# Standard ERPNext Downtime Entry (Phase 5, owner decision Q5): one entry per closed breakdown episode
# (the machine left DOWN/REPAIRING for RUNNING or IDLE). Its time range is the episode in simulation time and
# its stop_reason (a fixed ERPNext Select) is mapped from the fault that opened the episode.
# --------------------------------------------------------------------------------------------------
DOWNTIME_STOP_REASONS = ("Excessive machine set up time", "Unplanned machine maintenance", "On-machine press checks",
                         "Machine operator errors", "Machine malfunction", "Electricity down", "Other")
DOWNTIME_STOP_REASON: dict[str, str] = {
    "minor_breakdown": "Machine malfunction",
    "major_breakdown": "Unplanned machine maintenance",
    "mechanical_failure": "Machine malfunction",
    "electrical_failure": "Electricity down",
    "tool_breakage": "Machine malfunction",
    "safety_stop": "Other",
}


def downtime_stop_reason(cause: str | None) -> str:
    return DOWNTIME_STOP_REASON.get(cause or "", "Other")


# Phase 10 (owner, 2026-12-03): every stop of a running job is also recorded as an ERPNext Downtime Entry, so the MES's
# mes_oee (which sees only ERPNext documents) can explain it. One entry per state segment, written when it ends, for
# every source. Breakdowns keep their own episode entry (DOWN + REPAIRING, above). No entry for "no job" states:
# IDLE before the first job / no_work / job_complete, and OFFLINE.
STOP_STATE_REASON: dict[str, str] = {
    SETUP: "Excessive machine set up time",
    QUALITY_HOLD: "On-machine press checks",
    STARVED: "Other",
    BLOCKED: "Other",
}
OPERATOR_IDLE_CAUSES = frozenset({"operator_unavailable", "operator_break"})

# Planned idle (owner choice 2026-12-07, "Sim writes idle downtime"): the time the sim plans out of OEE (IDLE before
# the first job, IDLE/no_work, OFFLINE) is also written as a Downtime Entry, with a stop reason that mes_oee's OEE
# Downtime Rules mark planned (mes_oee_setup). Without it, mes_oee counts that time as "No job card running", an
# unplanned loss, and the MES availability is far below the sim console's. ERPNext's stop_reason Select has no such
# option, so the sim site adds these two through a Property Setter (mes_oee_setup.ensure_stop_reasons). IDLE/
# job_complete stays unrecorded: the sim counts it as an idle loss, as mes_oee does.
NO_WORK_REASON = "No work scheduled"
NOT_SCHEDULED_REASON = "Machine not scheduled"
PLANNED_STOP_REASONS = (NO_WORK_REASON, NOT_SCHEDULED_REASON)


def stop_reason_for(state: str | None, cause: str | None) -> str | None:
    """The Downtime Entry stop_reason for a non-breakdown stop segment, or None when the segment is not recorded."""
    if state in STOP_STATE_REASON:
        return STOP_STATE_REASON[state]
    if state == IDLE and cause in OPERATOR_IDLE_CAUSES:
        return "Machine operator errors"
    if state == IDLE and cause in PLANNED_IDLE_CAUSES:
        return NO_WORK_REASON
    if state == OFFLINE:
        return NOT_SCHEDULED_REASON
    return None


def initial_opener(session: str, workstation: str) -> str:
    """The `opened by` key of a machine's planned-idle Downtime Entry from session start (it has no machine event)."""
    return f"{session}:{workstation}:{INITIAL_CAUSE}"


# Downtime Entry intervals. ERPNext 16.61's Downtime Entry.validate refuses to_time <= from_time ("To Time must be
# after From Time") and to_time is mandatory, so:
#  - an OPEN entry (Phase 12) is inserted through ERPNext's validation with a placeholder end one second after its
#    start, and its to_time is cleared in the same transaction right after the insert. The placeholder is never
#    committed, never read and never counted (downtime is reset to 0 with it), so it moves no OEE or timeline time;
#  - a stop with no duration (it ends at the instant it started, e.g. two transitions in one tick at a fast speed)
#    writes NO entry: an open one is deleted, a closed one is never inserted. Nothing is padded.
OPEN_ENTRY_PLACEHOLDER = dt.timedelta(seconds=1)


def _as_datetime(value) -> dt.datetime | None:
    if value in (None, ""):
        return None
    if isinstance(value, dt.datetime):
        return value
    if isinstance(value, dt.date):
        return dt.datetime.combine(value, dt.time())
    return dt.datetime.fromisoformat(str(value).strip().replace("T", " "))


def has_duration(start, end) -> bool:
    """True when [start, end) is a real interval ERPNext accepts (end strictly after start). False for a missing
    end or start, a zero-length interval and a reversed one."""
    s, e = _as_datetime(start), _as_datetime(end)
    return s is not None and e is not None and e > s


def open_entry_placeholder_end(start) -> dt.datetime:
    """The transient to_time an open Downtime Entry is inserted with (cleared before the transaction ends)."""
    return _as_datetime(start) + OPEN_ENTRY_PLACEHOLDER


def default_sim_start(now, recorded_until=None) -> dt.datetime:
    """Where a session's simulation clock starts when no start time was chosen: the wall clock, but never before
    the latest time already recorded on its machines (a Downtime Entry or Job Card time log of an earlier session).
    A fast session runs simulation time ahead of the wall clock; restarting at the wall clock would replay a
    period already recorded on the same machines (two states at once, counted twice by mes_oee, and refused by
    ERPNext 16.61's Downtime Entry overlap check)."""
    n, r = _as_datetime(now), _as_datetime(recorded_until)
    return max(n, r) if r is not None else n


def breakdown_closed(current: str, target: str) -> bool:
    """True when this transition ends a breakdown episode (a Downtime Entry is written)."""
    return current in BREAKDOWN_STATES and target not in BREAKDOWN_STATES


def initial_entry(workstation: str, workstation_type: str | None, sim_start) -> dict:
    """A workstation's entry in the session's production_state at session start (the implicit IDLE)."""
    return {"workstation": workstation, "workstation_type": workstation_type, "machine_state": INITIAL_STATE,
            "cause": INITIAL_CAUSE, "since_sim_time": str(sim_start) if sim_start else None,
            "since_sim_seconds": 0.0, "last_event_id": None, "event_count": 0, "mes_machine_issue": None}


def summarise(states: Iterable[str | None]) -> dict[str, int]:
    """Count of machines per state, in STATES order, without zero entries."""
    states = list(states)
    return {s: states.count(s) for s in STATES if states.count(s)}


def catalogue() -> dict:
    """Everything a UI needs to offer valid transitions (states, moves with causes, labels, mapping)."""
    return {
        "states": list(STATES), "initial_state": INITIAL_STATE, "initial_cause": INITIAL_CAUSE,
        "sources": list(CALLER_SOURCES),
        "transitions": [{"from": f, "to": t, "causes": sorted(c)} for (f, t), c in sorted(TRANSITIONS.items())],
        "cause_labels": dict(sorted(CAUSE_LABELS.items())),
        "oee_state": dict(OEE_STATE), "oee_category": dict(OEE_CATEGORY),
        "oee_downtime_rules": oee_downtime_rules(),
        "downtime_stop_reason": dict(sorted(DOWNTIME_STOP_REASON.items())),
    }
