"""Thin host-side adapter: simulator machine events -> the existing mes_oee engine (Phase 4).

The engine in repos/mes_oee is imported unchanged; this file only builds its inputs. The input is the export of
`erpsim_session.api.machine_oee_events` (or the same shape built in a test):

    {"session": "SIM-...", "window_start": ISO, "window_end": ISO,
     "workstations": [...], "events": [MachineEvent fields...], "downtime_rules": [DowntimeRule fields...]}

Standard library only, plus mes_oee itself.
"""
from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
MES_OEE_DIR = REPO / "repos" / "mes_oee"


def engine():
    """(events, config, calc) modules of mes_oee, imported from repos/mes_oee."""
    if str(MES_OEE_DIR) not in sys.path:
        sys.path.insert(0, str(MES_OEE_DIR))
    from mes_oee.engine import calc, config, events  # noqa: WPS433 (import from the reused engine)
    return events, config, calc


def _ts(value) -> dt.datetime | None:
    if value in (None, ""):
        return None
    if isinstance(value, dt.datetime):
        return value
    return dt.datetime.fromisoformat(str(value).replace(" ", "T"))


def to_machine_events(rows: list[dict]):
    ev, _, _ = engine()
    return [ev.MachineEvent(machine=r["machine"], event_type=r["event_type"], ts=_ts(r["ts"]),
                            source=r.get("source", ev.SIMULATED), payload=dict(r.get("payload") or {}),
                            event_id=r.get("event_id"), work_order=r.get("work_order"), run_id=r.get("run_id"))
            for r in rows]


def to_config(rules: list[dict]):
    _, cfg, _ = engine()
    return cfg.OEEConfig(downtime_rules=[cfg.DowntimeRule(reason=r["reason"], planned=bool(r["planned"]),
                                                          max_planned_minutes=r.get("max_planned_minutes"),
                                                          category=r.get("category", ""))
                                         for r in rules])


def calculate(export: dict, *, as_of=None) -> dict:
    """Run mes_oee.calculate_oee for every workstation in the export over its window. Returns per machine the
    time split, availability and downtime by reason, plus the engine's issues."""
    _, _, calc = engine()
    events = to_machine_events(export["events"])
    config = to_config(export["downtime_rules"])
    ws, we = _ts(export["window_start"]), _ts(export["window_end"])
    out = {}
    machines = export.get("workstations") or sorted({e.machine for e in events})
    for m in machines:
        r = calc.calculate_oee(m, ws, we, events, config, as_of=_ts(as_of))
        out[m] = {"all_time_s": r.all_time_s, "planned_downtime_s": r.planned_downtime_s,
                  "planned_production_time_s": r.planned_production_time_s,
                  "unplanned_downtime_s": r.unplanned_downtime_s, "operating_time_s": r.operating_time_s,
                  "availability": r.availability, "performance": r.performance, "quality": r.quality,
                  "oee": r.oee, "total_units": r.total_units,
                  "downtime_by_reason": dict(r.downtime_by_reason),
                  "issues": [i.code for i in r.issues]}
    return out
