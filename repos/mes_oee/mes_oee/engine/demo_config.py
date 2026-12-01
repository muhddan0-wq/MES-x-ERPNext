"""Demonstration configuration.

EVERY production rate in this file is a DEMONSTRATION ASSUMPTION, not a measured
standard. Each CycleStandard is marked ``is_assumption=True`` and the dashboard
must show it as such. Replace them with time-study values before using OEE for
real decisions.

Machine names are placeholders until they are mapped to real ERPNext
Workstations (see docs/OEE-ARCHITECTURE-ASSESSMENT.md, "Open questions").
"""

from datetime import date, time

from .config import CycleStandard, DowntimeRule, OEEConfig, PlannedBreak, Shift

EFFECTIVE = date(2026, 12, 1)
ASSUMED = "DEMONSTRATION ASSUMPTION - not a measured standard"

# machine -> {item: ideal cycle time in seconds}
ASSUMED_CYCLE_TIMES = {
    "VM-ASSY-01": {"FG-DRL-01": 48.0, "FG-RHD-01": 75.0},
    "VM-ASSY-02": {"FG-RHD-01": 70.0, "FG-CSW-01": 110.0},
    "VM-TEST-01": {"FG-DRL-01": 30.0, "FG-RHD-01": 30.0, "FG-CSW-01": 40.0},
}

DAY_SHIFT = Shift(
    name="Day",
    start=time(8, 0), end=time(16, 30),
    breaks=[PlannedBreak("Tea break", time(10, 0), time(10, 15)),
            PlannedBreak("Lunch", time(12, 30), time(13, 0)),
            PlannedBreak("Tea break", time(15, 0), time(15, 15))],
    effective_from=EFFECTIVE,
)

DOWNTIME_RULES = [
    DowntimeRule("Planned Maintenance", planned=True, category="Maintenance"),
    DowntimeRule("Changeover", planned=True, max_planned_minutes=15, category="Changeover"),
    DowntimeRule("No Work Scheduled", planned=True, category="Schedule"),
    DowntimeRule("Unplanned Maintenance", planned=False, category="Maintenance"),
    DowntimeRule("Material Shortage", planned=False, category="Material"),
]


def demo_config() -> OEEConfig:
    stds = [CycleStandard(m, item, ct, EFFECTIVE, is_assumption=True, note=ASSUMED)
            for m, items in ASSUMED_CYCLE_TIMES.items() for item, ct in items.items()]
    return OEEConfig(cycle_standards=stds, downtime_rules=list(DOWNTIME_RULES), target_oee=0.85)
