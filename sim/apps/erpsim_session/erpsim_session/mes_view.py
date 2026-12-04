"""MES-facing API helpers (Phase 6): validation and feed merging. Pure Python, no Frappe import, so the rules
run under plain unittest:

    python -m unittest discover -s sim/apps/erpsim_session/erpsim_session/tests -t sim/apps/erpsim_session

mes.py (the Frappe side) calls these and turns a ValueError into a ValidationError the MES can show.
"""
from __future__ import annotations

from typing import Iterable

from erpsim_session import machine_state as ms
from erpsim_session import state_machine as sm

API_VERSION = "phase-8"
MODE_SIMULATION = "SIMULATION"
MACHINE_KIND = "machine"
WORKFLOW_KIND = "workflow"
KIND_ORDER = {MACHINE_KIND: 0, WORKFLOW_KIND: 1}

DEFAULT_EVENT_LIMIT = 200
MAX_EVENT_LIMIT = 1000
DEFAULT_SESSION_LIMIT = 50
MAX_SESSION_LIMIT = 200
DASHBOARD_EVENTS = 20


def clamp_limit(value, *, default: int, maximum: int) -> int:
    """A page size. Missing -> default. Anything that is not an integer in 1..maximum is refused, not clamped,
    so a caller that asks for 10,000 learns the limit instead of silently getting 1,000."""
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        raise ValueError("limit must be an integer")
    try:
        n = int(str(value).strip())
    except (TypeError, ValueError):
        raise ValueError(f"limit must be an integer, got {value!r}") from None
    if not 1 <= n <= maximum:
        raise ValueError(f"limit must be between 1 and {maximum}, got {n}")
    return n


def parse_seq(value, label: str) -> int | None:
    """An event cursor (the last seq the caller has). Missing -> None. Must be a non-negative integer."""
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError(f"{label} must be an integer")
    try:
        n = int(str(value).strip())
    except (TypeError, ValueError):
        raise ValueError(f"{label} must be an integer, got {value!r}") from None
    if n < 0:
        raise ValueError(f"{label} must not be negative")
    return n


def validate_status(value) -> str | None:
    """A Simulation Session status filter. Missing -> None (all). Unknown -> refused."""
    if value is None or value == "":
        return None
    status = str(value).strip().upper()
    if status not in sm.STATES:
        raise ValueError(f"unknown session status {value!r}; one of: {', '.join(sm.STATES)}")
    return status


def _sort_key(event: dict):
    recorded = event.get("recorded_at")
    stamp = recorded.isoformat() if hasattr(recorded, "isoformat") else str(recorded or "")
    return (stamp, KIND_ORDER[event["kind"]], int(event.get("seq") or 0))


def merge_feeds(machine_events: Iterable[dict], workflow_events: Iterable[dict], *, limit: int) -> list[dict]:
    """One chronological feed from the two event tables. Each item gets `kind`. Ties on time are broken by
    kind and then seq, so the order is total and stable. The first `limit` items are returned.

    Each input list is already ordered by seq, which is also time order inside one table. Taking a prefix of
    the merged feed therefore takes a prefix of each table, so a cursor per table (the last seq returned)
    never skips an event."""
    tagged = [dict(e, kind=MACHINE_KIND) for e in machine_events]
    tagged += [dict(e, kind=WORKFLOW_KIND) for e in workflow_events]
    tagged.sort(key=_sort_key)
    return tagged[:limit]


def cursors(events: Iterable[dict], machine_after: int | None, workflow_after: int | None) -> dict:
    """The cursor to send back: the highest seq returned per table, or the one that was sent if none came."""
    m = machine_after or 0
    w = workflow_after or 0
    for e in events:
        if e["kind"] == MACHINE_KIND:
            m = max(m, int(e["seq"]))
        else:
            w = max(w, int(e["seq"]))
    return {MACHINE_KIND: m, WORKFLOW_KIND: w}


# --------------------------------------------------------------------------------------------------
# Live monitoring (Phase 8). Derived from the machine event table in simulation time; nothing is stored.
# --------------------------------------------------------------------------------------------------
# Time groups for "running / idle / down" per machine. Every state belongs to exactly one group.
TIME_GROUPS = {
    "running": (ms.RUNNING,),
    "idle": (ms.IDLE, ms.OFFLINE),
    "down": (ms.DOWN, ms.REPAIRING),
    "held": (ms.SETUP, ms.STARVED, ms.BLOCKED, ms.QUALITY_HOLD),
}


def _seconds(e: dict) -> float:
    return float(e.get("sim_elapsed_seconds") or 0.0)


def time_in_state(events: Iterable[dict], workstations: Iterable[str], now_elapsed: float) -> dict[str, dict]:
    """Seconds each machine spent in each state, from session start (implicit IDLE at 0 s) to `now_elapsed`
    (the session's simulated elapsed seconds; frozen when PAUSED or COMPLETED).

    `events` are machine events with workstation, to_state and sim_elapsed_seconds; they are taken in seq order.
    An event time later than now (clock read a moment earlier) is clamped to now, an event time earlier than
    the machine's previous event is refused, so the totals always add up to now_elapsed exactly."""
    now = max(float(now_elapsed or 0.0), 0.0)
    out: dict[str, dict] = {}
    cur: dict[str, tuple[str, float]] = {}
    for ws in workstations:
        out[ws] = {"seconds": {s: 0.0 for s in ms.STATES}, "entries": {s: 0 for s in ms.STATES}}
        out[ws]["entries"][ms.INITIAL_STATE] = 1
        cur[ws] = (ms.INITIAL_STATE, 0.0)
    for e in sorted(events, key=lambda x: int(x.get("seq") or 0)):
        ws, to = e.get("workstation"), e.get("to_state")
        if ws not in cur:
            continue
        if to not in ms.STATES:
            raise ValueError(f"unknown machine state {to!r} in event {e.get('event_id')!r}")
        state, since = cur[ws]
        at = min(_seconds(e), now)
        if at < since - 1e-6:
            raise ValueError(f"machine event {e.get('event_id')!r} on {ws} goes back in time ({at} < {since})")
        out[ws]["seconds"][state] += max(at - since, 0.0)
        out[ws]["entries"][to] += 1
        cur[ws] = (to, max(at, since))
    for ws, (state, since) in cur.items():
        out[ws]["seconds"][state] += max(now - since, 0.0)
        secs = out[ws]["seconds"]
        for s in secs:
            secs[s] = round(secs[s], 3)
        out[ws]["groups"] = {g: round(sum(secs[s] for s in states), 3) for g, states in TIME_GROUPS.items()}
        out[ws]["total"] = round(sum(secs.values()), 3)
        out[ws]["current_state"] = state
    return out


def breakdown_episodes(events: Iterable[dict], now_elapsed: float) -> list[dict]:
    """Each breakdown (entering DOWN) to its recovery (leaving DOWN/REPAIRING), in simulation seconds.
    `waiting` is time DOWN before repair started, `repairing` is time in REPAIRING (repeated if a repair fails
    back to DOWN). An open episode runs to now. `phase` is DOWN, REPAIRING or CLOSED."""
    now = max(float(now_elapsed or 0.0), 0.0)
    open_: dict[str, dict] = {}
    done: list[dict] = []
    for e in sorted(events, key=lambda x: int(x.get("seq") or 0)):
        ws, to, frm, at = e.get("workstation"), e.get("to_state"), e.get("from_state"), min(_seconds(e), now)
        ep = open_.get(ws)
        if ep is not None:
            ep[ep["_in"]] += max(at - ep["_since"], 0.0)
            ep["_since"] = at
        if to == ms.DOWN and ep is None:
            open_[ws] = {"workstation": ws, "cause": e.get("cause"), "cause_label": e.get("cause_label"),
                         "down_event_id": e.get("event_id"), "work_order": e.get("work_order"),
                         "down_at": at, "down_sim_time": e.get("sim_time"), "repair_started_at": None,
                         "recovered_at": None, "waiting": 0.0, "repairing": 0.0, "repairs": 0,
                         "mes_machine_issue": e.get("mes_machine_issue"), "downtime_entry": None,
                         "_in": "waiting", "_since": at}
        elif ep is not None and to == ms.REPAIRING:
            ep["_in"] = "repairing"
            ep["repairs"] += 1
            if ep["repair_started_at"] is None:
                ep["repair_started_at"] = at
        elif ep is not None and to == ms.DOWN:            # repair failed, waiting again
            ep["_in"] = "waiting"
        elif ep is not None and frm in ms.BREAKDOWN_STATES and to not in ms.BREAKDOWN_STATES:
            ep["recovered_at"] = at
            ep["recovered_to"] = to
            ep["downtime_entry"] = e.get("downtime_entry")
            done.append(ep)
            del open_[ws]
    for ws, ep in open_.items():
        ep[ep["_in"]] += max(now - ep["_since"], 0.0)
        done.append(ep)
    out = []
    for ep in sorted(done, key=lambda x: (x["down_at"], x["workstation"])):
        phase = "CLOSED" if ep["recovered_at"] is not None else ("REPAIRING" if ep["_in"] == "repairing" else "DOWN")
        ep = {k: v for k, v in ep.items() if not k.startswith("_")}
        ep.update(phase=phase, waiting=round(ep["waiting"], 3), repairing=round(ep["repairing"], 3),
                  total=round(ep["waiting"] + ep["repairing"], 3))
        out.append(ep)
    return out


def _close(a, b, eps: float = 1e-6) -> bool:
    return abs(float(a or 0) - float(b or 0)) <= eps


def reconcile(view: dict) -> list[str]:
    """Where the simulator's quantities for one Work Order differ from ERPNext's own records (the
    workflow_status view of the Work Order). An empty list means they agree.
      - each operation: good == Job Card total_completed_qty, and once it has output (or is DONE) its Job Card
        process_loss_qty == (Job Card for_quantity - operation input) + rejected. ERPNext's Job Card loss is
        for_quantity - completed - pending, so a later operation also carries the units lost upstream
        (Phase 5: op 2 of a Work Order whose op 1 rejected 1 shows process loss 1 with 0 rejected of its own).
      - finished goods: fg_qty == Work Order produced_qty and loss_qty == process_loss_qty once manufactured,
        and produced_qty == 0 before."""
    out: list[str] = []
    erp = view.get("erpnext") or {}
    jcs = {j.get("name"): j for j in erp.get("job_cards") or []}
    for o in view.get("operations") or []:
        jc = jcs.get(o.get("job_card"))
        if not o.get("job_card") or jc is None:
            if float(o.get("good") or 0) or float(o.get("rejected") or 0):
                out.append(f"op {o.get('idx')} {o.get('operation')}: units recorded but no Job Card")
            continue
        if not _close(o.get("good"), jc.get("total_completed_qty")):
            out.append(f"op {o.get('idx')} {o.get('operation')}: good {o.get('good')} vs Job Card "
                       f"{jc.get('name')} completed {jc.get('total_completed_qty')}")
        produced = float(o.get("good") or 0) + float(o.get("rejected") or 0)
        if produced > 1e-9 or o.get("status") == "DONE":
            upstream = max(float(jc.get("for_quantity") or 0) - float(o.get("input_qty") or 0), 0.0)
            expect = upstream + float(o.get("rejected") or 0)
            if not _close(expect, jc.get("process_loss_qty")):
                out.append(f"op {o.get('idx')} {o.get('operation')}: rejected {o.get('rejected')} + {upstream:g} lost "
                           f"upstream vs Job Card {jc.get('name')} process loss {jc.get('process_loss_qty')}")
        elif float(jc.get("process_loss_qty") or 0) > 1e-9:
            out.append(f"op {o.get('idx')} {o.get('operation')}: no output yet but Job Card {jc.get('name')} "
                       f"process loss {jc.get('process_loss_qty')}")
    wo = erp.get("work_order") or {}
    if view.get("loaded"):
        fg = float(view.get("fg_qty") or 0) if view.get("manufactured") else 0.0
        if not _close(fg, wo.get("produced_qty")):
            out.append(f"finished goods {fg} vs Work Order produced {wo.get('produced_qty')}")
        if view.get("manufactured") and not _close(view.get("loss_qty"), wo.get("process_loss_qty")):
            out.append(f"process loss {view.get('loss_qty')} vs Work Order {wo.get('process_loss_qty')}")
    return out


def progress_pct(view: dict) -> float:
    """Work Order progress: units through the last operation(s) (good + rejected) over the Work Order qty.
    100 once finished goods are booked. Operations are weighted equally until then."""
    qty = float(view.get("qty") or 0)
    ops = view.get("operations") or []
    if not view.get("loaded") or qty <= 0 or not ops:
        return 0.0
    if view.get("manufactured"):
        return 100.0
    done = 0.0
    for o in ops:
        inp = float(o.get("input_qty") or 0)
        if o.get("status") == "DONE":
            done += 1.0
        elif inp > 0:
            done += min((float(o.get("good") or 0) + float(o.get("rejected") or 0)) / inp, 1.0)
    # 95 % is the most the operations can show: the last 5 % is the finished-goods entry
    return round(95.0 * done / len(ops), 1)
