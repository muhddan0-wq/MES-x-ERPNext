"""Machine event model and normalisation.

Every source -- the virtual-machine simulator, an operator form, or a future
PLC/OPC-UA gateway -- produces the same ``MachineEvent`` records. Nothing
downstream knows or cares which one produced an event, apart from the
``source`` label carried for traceability.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field, asdict
from datetime import datetime
from typing import Any, Iterable

# --- data-source labels ------------------------------------------------------
SIMULATED = "SIMULATED"
MANUAL = "MANUAL"
AUTOMATED = "AUTOMATED"
SOURCES = (SIMULATED, MANUAL, AUTOMATED)

# --- event types -------------------------------------------------------------
RUN_START = "RUN_START"      # payload: work_order, item_code
RUN_END = "RUN_END"          # payload: work_order
STATE = "STATE"              # payload: state (see STATES), reason (optional)
UNIT = "UNIT"                # payload: item_code, good (bool), serial_no, defect_code, cycle_time_s
SPEED = "SPEED"              # payload: speed_factor (informational; never used by the calculation)
MAINTENANCE = "MAINTENANCE"  # payload: reason, note (a STATE event carries the time effect)
EVENT_TYPES = (RUN_START, RUN_END, STATE, UNIT, SPEED, MAINTENANCE)

# --- machine states ----------------------------------------------------------
RUNNING = "RUNNING"
PAUSED = "PAUSED"    # operator pause (reason optional)
DOWN = "DOWN"        # breakdown / fault (reason expected)
STOPPED = "STOPPED"  # production stopped, machine idle
STATES = (RUNNING, PAUSED, DOWN, STOPPED)


@dataclass
class MachineEvent:
    machine: str
    event_type: str
    ts: datetime | None
    source: str = SIMULATED
    payload: dict[str, Any] = field(default_factory=dict)
    event_id: str | None = None
    work_order: str | None = None
    run_id: str | None = None

    def fingerprint(self) -> str:
        """Content hash used to detect duplicates that arrive without an id."""
        body = {
            "machine": self.machine,
            "event_type": self.event_type,
            "ts": self.ts.isoformat() if self.ts else None,
            "payload": self.payload,
            "work_order": self.work_order,
            "run_id": self.run_id,
        }
        return hashlib.sha1(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["ts"] = self.ts.isoformat() if self.ts else None
        return d


@dataclass
class Issue:
    """A data-quality or calculation flag. Never silently corrected."""

    code: str
    message: str
    severity: str = "warning"  # "info" | "warning" | "error"
    ref: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def normalise(events: Iterable[MachineEvent]) -> tuple[list[MachineEvent], list[Issue]]:
    """Drop duplicates and untimestamped events, validate, and sort by time.

    Duplicates are matched by ``event_id`` when present, otherwise by content
    fingerprint. The first occurrence wins. Every dropped record yields an Issue.
    """
    issues: list[Issue] = []
    seen_ids: set[str] = set()
    seen_fp: set[str] = set()
    kept: list[MachineEvent] = []

    for ev in events:
        if ev.event_type not in EVENT_TYPES:
            issues.append(Issue("UNKNOWN_EVENT_TYPE", f"unknown event type {ev.event_type!r}", "error", ev.event_id))
            continue
        if ev.source not in SOURCES:
            issues.append(Issue("UNKNOWN_SOURCE", f"unknown source {ev.source!r}", "error", ev.event_id))
            continue
        if ev.ts is None:
            issues.append(Issue(
                "MISSING_TIMESTAMP",
                f"{ev.event_type} event on {ev.machine} has no timestamp and was excluded",
                "error", ev.event_id))
            continue
        if ev.event_type == STATE and ev.payload.get("state") not in STATES:
            issues.append(Issue("UNKNOWN_STATE", f"unknown state {ev.payload.get('state')!r}", "error", ev.event_id))
            continue
        fp = ev.fingerprint()
        if (ev.event_id and ev.event_id in seen_ids) or fp in seen_fp:
            issues.append(Issue("DUPLICATE_EVENT", f"duplicate {ev.event_type} at {ev.ts.isoformat()} ignored",
                                "info", ev.event_id))
            continue
        if ev.event_id:
            seen_ids.add(ev.event_id)
        seen_fp.add(fp)
        kept.append(ev)

    # Stable sort keeps source order for events sharing a timestamp.
    kept.sort(key=lambda e: e.ts)
    return kept, issues
