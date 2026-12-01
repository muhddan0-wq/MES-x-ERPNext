"""OEE configuration: ideal cycle times, shift schedules and downtime rules.

All configuration is effective-dated so a historical shift is always
recalculated with the standards that applied at the time.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta


@dataclass
class CycleStandard:
    """Ideal cycle time for one product on one machine."""

    machine: str
    item_code: str
    ideal_cycle_time_s: float
    effective_from: date
    effective_to: date | None = None
    is_assumption: bool = False   # True for demo values not measured on a real machine
    note: str = ""

    @property
    def standard_rate_per_hour(self) -> float:
        return 3600.0 / self.ideal_cycle_time_s

    def applies(self, machine: str, item_code: str, on: date) -> bool:
        return (self.machine == machine and self.item_code == item_code
                and self.effective_from <= on
                and (self.effective_to is None or on <= self.effective_to))


@dataclass
class PlannedBreak:
    """A recurring break inside a shift, given as clock times."""

    label: str
    start: time
    end: time


@dataclass
class Shift:
    name: str
    start: time
    end: time                      # may be earlier than start for a night shift
    breaks: list[PlannedBreak] = field(default_factory=list)
    effective_from: date = date(2000, 1, 1)
    effective_to: date | None = None

    def window(self, on: date) -> tuple[datetime, datetime]:
        s = datetime.combine(on, self.start)
        e = datetime.combine(on, self.end)
        if e <= s:
            e += timedelta(days=1)
        return s, e

    def break_intervals(self, on: date) -> list[tuple[datetime, datetime, str]]:
        ws, we = self.window(on)
        out = []
        for b in self.breaks:
            for day in (on, on + timedelta(days=1)):
                bs = datetime.combine(day, b.start)
                be = datetime.combine(day, b.end)
                if be <= bs:
                    be += timedelta(days=1)
                if bs >= ws and be <= we:
                    out.append((bs, be, b.label))
                    break
        return out


@dataclass
class DowntimeRule:
    """How a downtime reason is treated.

    ``planned=True`` removes the time from Planned Production Time (not a loss).
    ``max_planned_minutes`` caps the planned allowance per occurrence: a 25 min
    changeover against a 15 min allowance is 15 min planned + 10 min loss.
    Reasons with no rule are unplanned (a loss) -- nothing is excluded by default.
    """

    reason: str
    planned: bool
    max_planned_minutes: float | None = None
    category: str = ""            # e.g. "Breakdown", "Changeover", "Maintenance", "Material"


@dataclass
class OEEConfig:
    cycle_standards: list[CycleStandard] = field(default_factory=list)
    downtime_rules: list[DowntimeRule] = field(default_factory=list)
    target_oee: float = 0.85
    target_availability: float = 0.90
    target_performance: float = 0.95
    target_quality: float = 0.99
    # How time with no machine state at all (before the first event) is treated.
    unknown_time_is_loss: bool = True
    # Performance above this ratio is flagged as a likely bad standard or bad data.
    performance_flag_threshold: float = 1.0

    def ideal_cycle_time(self, machine: str, item_code: str, on: date) -> CycleStandard | None:
        matches = [c for c in self.cycle_standards if c.applies(machine, item_code, on)]
        if not matches:
            return None
        # Latest effective_from wins when ranges overlap.
        return max(matches, key=lambda c: c.effective_from)

    def rule_for(self, reason: str | None) -> DowntimeRule | None:
        if not reason:
            return None
        for r in self.downtime_rules:
            if r.reason.lower() == reason.lower():
                return r
        return None
