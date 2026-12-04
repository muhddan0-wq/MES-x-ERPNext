"""Simulation session lifecycle: states, allowed transitions, the environment-lock rule, the simulation
clock and Work Order / Workstation matching.

Pure Python (standard library only, no Frappe import) so the rules can be unit-tested on any host:

    python -m unittest discover -s sim/apps/erpsim_session/erpsim_session/tests -t sim/apps/erpsim_session

The Frappe side (session.py) calls these functions and never decides a transition on its own.
"""
from __future__ import annotations

import datetime as dt
from typing import Iterable

IDLE = "IDLE"
STARTING = "STARTING"
RUNNING = "RUNNING"
PAUSED = "PAUSED"
STOPPING = "STOPPING"
COMPLETED = "COMPLETED"
RESETTING = "RESETTING"
ERROR = "ERROR"

STATES = (IDLE, STARTING, RUNNING, PAUSED, STOPPING, COMPLETED, RESETTING, ERROR)

# The only allowed moves. Anything else (including "to the same state") is rejected.
TRANSITIONS: dict[str, frozenset[str]] = {
    IDLE: frozenset({STARTING, RESETTING, ERROR}),
    STARTING: frozenset({RUNNING, STOPPING, ERROR}),
    RUNNING: frozenset({PAUSED, STOPPING, ERROR}),
    PAUSED: frozenset({RUNNING, STOPPING, ERROR}),
    STOPPING: frozenset({COMPLETED, ERROR}),
    COMPLETED: frozenset({RESETTING}),
    ERROR: frozenset({RESETTING}),
    # A successful reset wipes the record with the rest of the database (the baseline has no sessions),
    # so RESETTING has no "success" exit. It only leaves to ERROR when the reset is refused or fails
    # while the database is still the working one.
    RESETTING: frozenset({ERROR}),
}

# States that own the environment: while a session is in one of these, no other session may enter one.
# The database enforces this through a UNIQUE column that holds the environment key in these states and
# NULL otherwise (see lock_value).
LOCK_STATES = frozenset({STARTING, RUNNING, PAUSED, STOPPING, RESETTING})

# The simulation clock only advances in RUNNING.
CLOCK_STATES = frozenset({RUNNING})

# Operator actions -> the transition path they take, per starting state.
ACTIONS: dict[str, dict[str, tuple[str, ...]]] = {
    "start": {IDLE: (STARTING, RUNNING)},
    "pause": {RUNNING: (PAUSED,)},
    "resume": {PAUSED: (RUNNING,)},
    "stop": {STARTING: (STOPPING, COMPLETED), RUNNING: (STOPPING, COMPLETED),
             PAUSED: (STOPPING, COMPLETED), STOPPING: (COMPLETED,)},
    "reset": {IDLE: (RESETTING,), COMPLETED: (RESETTING,), ERROR: (RESETTING,)},
    # reset with force=1 first stops an active session
    "reset_force": {IDLE: (RESETTING,), COMPLETED: (RESETTING,), ERROR: (RESETTING,),
                    STARTING: (STOPPING, COMPLETED, RESETTING), RUNNING: (STOPPING, COMPLETED, RESETTING),
                    PAUSED: (STOPPING, COMPLETED, RESETTING), STOPPING: (COMPLETED, RESETTING)},
}

MIN_SPEED = 0.01        # 1 real second = 0.01 simulated seconds
MAX_SPEED = 3600.0      # 1 real second = 1 simulated hour


class TransitionError(ValueError):
    """A requested state change is not in TRANSITIONS."""


class SelectionError(ValueError):
    """The selected Work Orders / Workstations cannot form a session."""


def check_state(state: str) -> None:
    if state not in STATES:
        raise TransitionError(f"unknown state {state!r}; expected one of {', '.join(STATES)}")


def can_transition(current: str, target: str) -> bool:
    return current in TRANSITIONS and target in TRANSITIONS[current]


def check_transition(current: str, target: str) -> None:
    check_state(current)
    check_state(target)
    if not can_transition(current, target):
        allowed = ", ".join(sorted(TRANSITIONS[current])) or "none"
        raise TransitionError(f"transition {current} -> {target} is not allowed (from {current}: {allowed})")


def action_path(action: str, current: str) -> tuple[str, ...]:
    """The states an operator action walks through from `current`, validated step by step."""
    if action not in ACTIONS:
        raise TransitionError(f"unknown action {action!r}")
    check_state(current)
    path = ACTIONS[action].get(current)
    if path is None:
        allowed = ", ".join(s for s in STATES if s in ACTIONS[action])
        raise TransitionError(f"cannot {action.replace('_force', '')} a session in {current} "
                              f"(allowed from: {allowed})")
    state = current
    for nxt in path:
        check_transition(state, nxt)
        state = nxt
    return path


def holds_lock(state: str) -> bool:
    return state in LOCK_STATES


def lock_value(state: str, environment: str) -> str | None:
    """Value of the UNIQUE `active_lock` column: the environment key while active, else NULL."""
    if not environment:
        raise ValueError("environment key is required")
    return environment if holds_lock(state) else None


# --------------------------------------------------------------------------------------------------
# Simulation clock: sim_elapsed is persisted when the clock stops; while RUNNING the current value is
# sim_elapsed + (now - anchor) * speed, so no background process is needed to keep time.
# --------------------------------------------------------------------------------------------------
def validate_speed(speed) -> float:
    try:
        s = float(speed)
    except (TypeError, ValueError):
        raise ValueError(f"time speed {speed!r} is not a number") from None
    if not (MIN_SPEED <= s <= MAX_SPEED):
        raise ValueError(f"time speed {s} is outside {MIN_SPEED}..{MAX_SPEED} (simulated seconds per real second)")
    return s


def elapsed_now(elapsed_s: float, anchor: dt.datetime | None, now: dt.datetime, speed: float,
                state: str) -> float:
    """Simulated seconds since the session's simulation start, as of `now`."""
    elapsed_s = float(elapsed_s or 0)
    if state not in CLOCK_STATES or anchor is None:
        return elapsed_s
    wall = (now - anchor).total_seconds()
    return elapsed_s + max(wall, 0.0) * float(speed)   # a clock step backwards never rewinds sim time


def sim_time(origin: dt.datetime, elapsed_s: float) -> dt.datetime:
    return origin + dt.timedelta(seconds=float(elapsed_s or 0))


# --------------------------------------------------------------------------------------------------
# Selection: which workstations can serve which Work Order operations. ERPNext routings here name a
# workstation *type* (e.g. "P1 Coil Winding"); some legacy ones name a workstation directly.
# --------------------------------------------------------------------------------------------------
def derive_workstations(operations: Iterable[dict], available: dict[str, str | None]) -> list[str]:
    """Every available workstation that can serve at least one operation.
    operations: dicts with keys workstation, workstation_type. available: workstation -> type."""
    chosen = set()
    for op in operations:
        ws, wst = op.get("workstation"), op.get("workstation_type")
        if ws:
            if ws in available:
                chosen.add(ws)
        elif wst:
            chosen.update(n for n, t in available.items() if t == wst)
    return sorted(chosen)


def match_operations(operations: Iterable[dict], selected: dict[str, str | None]) -> tuple[list[dict], list[str]]:
    """Assign each operation the selected workstations that can run it.
    operations: dicts with work_order, idx, operation, workstation, workstation_type.
    selected: workstation -> workstation_type for the selected workstations.
    Returns (assignments, problems); a non-empty problems list means the selection is not runnable."""
    assignments, problems = [], []
    for op in operations:
        ws, wst = op.get("workstation"), op.get("workstation_type")
        label = f"{op.get('work_order')} op {op.get('idx')} ({op.get('operation')})"
        if ws:
            candidates = [ws] if ws in selected else []
            need = f"workstation {ws}"
        elif wst:
            candidates = sorted(n for n, t in selected.items() if t == wst)
            need = f"a workstation of type {wst}"
        else:
            problems.append(f"{label} has neither a workstation nor a workstation type")
            continue
        if not candidates:
            problems.append(f"{label} needs {need}, which is not selected")
        assignments.append({**op, "candidates": candidates})
    return assignments, problems
