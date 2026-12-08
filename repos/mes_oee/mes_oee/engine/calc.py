"""OEE calculation engine.

    Availability = Operating Time / Planned Production Time
    Performance  = sum(Ideal Cycle Time_i x Units_i) / Operating Time
    Quality      = Good Units / Total Units
    OEE          = Availability x Performance x Quality

All time is in seconds. The engine works only from raw events and downtime
records, so any historical window can be recalculated at any time. It never
caps a value and never invents a missing one: problems are returned as Issues.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Iterable

from .config import OEEConfig
from .events import (DOWN, PAUSED, RUN_END, RUN_START, RUNNING, STATE, STOPPED, UNIT,
                     Issue, MachineEvent, normalise)

# Timeline categories, highest precedence first.
BREAK = "PLANNED_BREAK"
PLANNED_DOWN = "PLANNED_DOWNTIME"
UNPLANNED_DOWN = "UNPLANNED_DOWNTIME"
RUN = "RUNNING"
IDLE = "UNPLANNED_IDLE"       # stopped/paused with no reason recorded
UNKNOWN = "UNKNOWN"           # no machine state known


@dataclass
class DowntimeRecord:
    """A downtime interval reported outside the event stream (e.g. ERPNext Downtime Entry)."""

    machine: str
    start: datetime | None
    end: datetime | None
    reason: str
    source: str = "MANUAL"
    ref: str | None = None


@dataclass
class Segment:
    start: datetime
    end: datetime
    category: str
    reason: str | None = None
    ref: str | None = None

    @property
    def seconds(self) -> float:
        return (self.end - self.start).total_seconds()

    def to_dict(self) -> dict[str, Any]:
        return {"start": self.start.isoformat(), "end": self.end.isoformat(),
                "category": self.category, "reason": self.reason, "ref": self.ref,
                "seconds": self.seconds}


@dataclass
class ItemOutput:
    item_code: str
    total: int = 0
    good: int = 0
    ideal_cycle_time_s: float | None = None
    standard_is_assumption: bool = False
    # 2026-12-08: a unit may carry its own ideal (payload ``ideal_cycle_time_s``, e.g. its operation's routing time
    # when one item runs several operations on a machine). Then the ideal times are summed per unit and
    # ``ideal_cycle_time_s`` is their average. None: every unit used ``ideal_cycle_time_s`` (the behaviour before).
    ideal_sum_s: float | None = None
    good_ideal_sum_s: float | None = None

    @property
    def rejected(self) -> int:
        return self.total - self.good

    @property
    def ideal_time_s(self) -> float | None:
        if self.ideal_sum_s is not None:
            return self.ideal_sum_s
        if self.ideal_cycle_time_s is None:
            return None
        return self.ideal_cycle_time_s * self.total

    @property
    def good_ideal_time_s(self) -> float | None:
        if self.good_ideal_sum_s is not None:
            return self.good_ideal_sum_s
        if self.ideal_cycle_time_s is None:
            return None
        return self.ideal_cycle_time_s * self.good


@dataclass
class OEEResult:
    machine: str
    window_start: datetime
    window_end: datetime
    calculated_until: datetime
    all_time_s: float
    planned_break_s: float
    planned_downtime_s: float
    planned_production_time_s: float
    unplanned_downtime_s: float
    operating_time_s: float
    ideal_time_s: float | None
    good_ideal_time_s: float | None
    total_units: int
    good_units: int
    availability: float | None
    performance: float | None
    quality: float | None
    oee: float | None
    items: dict[str, ItemOutput]
    downtime_by_reason: dict[str, float]
    segments: list[Segment]
    cycle_times: list[dict[str, Any]]
    issues: list[Issue] = field(default_factory=list)

    @property
    def flags(self) -> set[str]:
        return {i.code for i in self.issues}

    def to_dict(self) -> dict[str, Any]:
        return {
            "machine": self.machine,
            "window_start": self.window_start.isoformat(),
            "window_end": self.window_end.isoformat(),
            "calculated_until": self.calculated_until.isoformat(),
            "all_time_s": self.all_time_s,
            "planned_break_s": self.planned_break_s,
            "planned_downtime_s": self.planned_downtime_s,
            "planned_production_time_s": self.planned_production_time_s,
            "unplanned_downtime_s": self.unplanned_downtime_s,
            "operating_time_s": self.operating_time_s,
            "ideal_time_s": self.ideal_time_s,
            "fully_productive_time_s": self.good_ideal_time_s,
            "total_units": self.total_units,
            "good_units": self.good_units,
            "rejected_units": self.total_units - self.good_units,
            "availability": self.availability,
            "performance": self.performance,
            "quality": self.quality,
            "oee": self.oee,
            "items": {k: {"total": v.total, "good": v.good, "rejected": v.rejected,
                          "ideal_cycle_time_s": v.ideal_cycle_time_s,
                          "standard_is_assumption": v.standard_is_assumption}
                      for k, v in self.items.items()},
            "downtime_by_reason": self.downtime_by_reason,
            "segments": [s.to_dict() for s in self.segments],
            "cycle_times": self.cycle_times,
            "issues": [i.to_dict() for i in self.issues],
        }


def _ratio(num: float | None, den: float) -> float | None:
    if num is None or den <= 0:
        return None
    return num / den


def _build_state_intervals(events: list[MachineEvent], ws: datetime, we: datetime,
                           issues: list[Issue]) -> list[tuple[datetime, datetime, str, str | None]]:
    """Turn STATE / RUN_* events into (start, end, state, reason) intervals clipped to [ws, we]."""
    changes: list[tuple[datetime, str, str | None]] = []
    open_run: MachineEvent | None = None
    for ev in events:
        if ev.event_type == STATE:
            changes.append((ev.ts, ev.payload["state"], ev.payload.get("reason")))
        elif ev.event_type == RUN_START:
            if open_run is not None:
                issues.append(Issue("RUN_NOT_CLOSED",
                                    f"run {open_run.run_id or open_run.work_order} started again at "
                                    f"{ev.ts.isoformat()} without a RUN_END", "warning", open_run.run_id))
            open_run = ev
        elif ev.event_type == RUN_END:
            if open_run is None:
                issues.append(Issue("RUN_END_WITHOUT_START",
                                    f"RUN_END at {ev.ts.isoformat()} has no matching RUN_START", "warning",
                                    ev.run_id))
            open_run = None
            changes.append((ev.ts, STOPPED, None))   # a closed run always leaves the machine stopped
    if open_run is not None:
        issues.append(Issue("INCOMPLETE_RUN",
                            f"run {open_run.run_id or open_run.work_order} has no RUN_END; "
                            f"calculated up to {we.isoformat()}", "info", open_run.run_id))

    out = []
    for idx, (ts, state, reason) in enumerate(changes):
        end = changes[idx + 1][0] if idx + 1 < len(changes) else we
        s, e = max(ts, ws), min(end, we)
        if e > s:
            out.append((s, e, state, reason))
    return out


def calculate_oee(machine: str, window_start: datetime, window_end: datetime,
                  events: Iterable[MachineEvent], config: OEEConfig,
                  breaks: Iterable[tuple[datetime, datetime, str]] = (),
                  downtime: Iterable[DowntimeRecord] = (),
                  as_of: datetime | None = None) -> OEEResult:
    """Calculate OEE for one machine over [window_start, window_end).

    ``events`` may contain events before the window (used to know the state at
    window start) and for other machines (ignored). ``as_of`` closes an in-progress
    shift: time after it is not counted at all, rather than counted as a loss.
    """
    issues: list[Issue] = []
    clean, norm_issues = normalise(e for e in events if e.machine == machine)
    issues.extend(norm_issues)

    ws = window_start
    we = window_end if as_of is None else min(window_end, as_of)
    if we < window_end:
        issues.append(Issue("PARTIAL_WINDOW",
                            f"window is in progress; calculated up to {we.isoformat()}", "info"))
    if we <= ws:
        we = ws

    # Events at exactly the window end are kept: a RUN_END or unit at 16:30 belongs to the shift ending 16:30.
    in_scope = [e for e in clean if e.ts <= we]
    state_iv = _build_state_intervals(in_scope, ws, we, issues)

    # --- downtime intervals (state-derived + reported), with planned/unplanned split
    planned_iv: list[tuple[datetime, datetime, str, str | None]] = []
    unplanned_iv: list[tuple[datetime, datetime, str, str | None]] = []
    idle_iv: list[tuple[datetime, datetime]] = []
    run_iv: list[tuple[datetime, datetime]] = []

    def classify(s: datetime, e: datetime, reason: str, ref: str | None) -> None:
        rule = config.rule_for(reason)
        if rule and rule.planned:
            allowance = None if rule.max_planned_minutes is None else rule.max_planned_minutes * 60
            if allowance is None or (e - s).total_seconds() <= allowance:
                planned_iv.append((s, e, reason, ref))
            else:
                cut = s + timedelta(seconds=allowance)
                planned_iv.append((s, cut, reason, ref))
                unplanned_iv.append((cut, e, f"{reason} (over allowance)", ref))
                issues.append(Issue("PLANNED_ALLOWANCE_EXCEEDED",
                                    f"{reason} at {s.isoformat()} ran {(e - s).total_seconds() / 60:.1f} min "
                                    f"against a {rule.max_planned_minutes:g} min allowance", "warning", ref))
        else:
            unplanned_iv.append((s, e, reason, ref))

    for s, e, state, reason in state_iv:
        if state == RUNNING:
            run_iv.append((s, e))
        elif state in (DOWN, PAUSED, STOPPED) and reason:
            classify(s, e, reason, None)
        else:
            if state == DOWN:
                issues.append(Issue("DOWNTIME_WITHOUT_REASON",
                                    f"breakdown at {s.isoformat()} has no reason", "warning"))
            idle_iv.append((s, e))

    reported = [d for d in downtime if d.machine == machine]
    for d in reported:
        if d.start is None:
            issues.append(Issue("MISSING_TIMESTAMP", f"downtime record {d.ref or d.reason} has no start; excluded",
                                "error", d.ref))
            continue
        end = d.end
        if end is None:
            issues.append(Issue("OPEN_DOWNTIME", f"downtime record {d.ref or d.reason} has no end; "
                                f"treated as ongoing until {we.isoformat()}", "warning", d.ref))
            end = we
        if end <= d.start:
            issues.append(Issue("INVALID_INTERVAL", f"downtime record {d.ref or d.reason} ends before it starts",
                                "error", d.ref))
            continue
        s, e = max(d.start, ws), min(end, we)
        if e > s:
            classify(s, e, d.reason, d.ref)
            if any(rs < e and s < re for rs, re in run_iv):
                issues.append(Issue("DOWNTIME_WHILE_RUNNING",
                                    f"reported downtime {d.ref or d.reason} overlaps time the machine reported "
                                    f"RUNNING; the reported downtime takes precedence", "warning", d.ref))

    all_down = sorted(planned_iv + unplanned_iv, key=lambda x: x[0])
    for i in range(len(all_down)):
        for j in range(i + 1, len(all_down)):
            if all_down[j][0] >= all_down[i][1]:
                break
            issues.append(Issue("OVERLAPPING_DOWNTIME",
                                f"downtime '{all_down[i][2]}' and '{all_down[j][2]}' overlap; time counted once",
                                "info"))

    brk = [(max(s, ws), min(e, we), label) for s, e, label in breaks if min(e, we) > max(s, ws)]

    # --- segment the window by precedence
    points = {ws, we}
    for group in (brk, planned_iv, unplanned_iv):
        for iv in group:
            points.update((iv[0], iv[1]))
    for s, e in run_iv + idle_iv:
        points.update((s, e))
    pts = sorted(p for p in points if ws <= p <= we)

    segments: list[Segment] = []
    for a, b in zip(pts, pts[1:]):
        if b <= a:
            continue
        mid = a + (b - a) / 2

        def hit(group):
            for iv in group:
                if iv[0] <= mid < iv[1]:
                    return iv
            return None

        if (iv := hit(brk)):
            seg = Segment(a, b, BREAK, iv[2])
        elif (iv := hit(planned_iv)):
            seg = Segment(a, b, PLANNED_DOWN, iv[2], iv[3])
        elif (iv := hit(unplanned_iv)):
            seg = Segment(a, b, UNPLANNED_DOWN, iv[2], iv[3])
        elif hit(run_iv):
            seg = Segment(a, b, RUN)
        elif hit(idle_iv):
            seg = Segment(a, b, IDLE, "Stopped - no reason recorded")
        else:
            seg = Segment(a, b, UNKNOWN, "No machine state")
        if segments and segments[-1].category == seg.category and segments[-1].reason == seg.reason \
                and segments[-1].ref == seg.ref and segments[-1].end == seg.start:
            segments[-1].end = seg.end
        else:
            segments.append(seg)

    tot = defaultdict(float)
    downtime_by_reason: dict[str, float] = defaultdict(float)
    for seg in segments:
        tot[seg.category] += seg.seconds
        if seg.category in (PLANNED_DOWN, UNPLANNED_DOWN, IDLE, UNKNOWN):
            downtime_by_reason[seg.reason or seg.category] += seg.seconds

    if tot[UNKNOWN] > 0:
        issues.append(Issue("UNKNOWN_STATE_TIME",
                            f"{tot[UNKNOWN] / 60:.1f} min with no machine state "
                            f"({'counted as loss' if config.unknown_time_is_loss else 'excluded from planned time'})",
                            "warning"))

    all_time = (we - ws).total_seconds()
    excluded_unknown = 0.0 if config.unknown_time_is_loss else tot[UNKNOWN]
    ppt = all_time - tot[BREAK] - tot[PLANNED_DOWN] - excluded_unknown
    operating = tot[RUN]
    unplanned = ppt - operating

    # --- production output
    items: dict[str, ItemOutput] = {}
    cycle_times: list[dict[str, Any]] = []
    missing_std: set[str] = set()
    std_of: dict[str, float | None] = {}      # item -> its standard (None: none configured)
    per_unit: set[str] = set()                # items where some unit carried its own ideal
    run_segments = [s for s in segments if s.category == RUN]
    last_unit_by_item: dict[str, tuple[datetime, int]] = {}
    outside = 0
    for ev in in_scope:
        if ev.event_type != UNIT or ev.ts <= ws:   # a unit at the window start closed the previous window
            continue
        code = ev.payload.get("item_code")
        if not code:
            issues.append(Issue("UNIT_WITHOUT_ITEM", f"unit at {ev.ts.isoformat()} has no item_code; excluded",
                                "error", ev.event_id))
            continue
        out = items.get(code)
        if out is None:
            std = config.ideal_cycle_time(machine, code, ev.ts.date())
            out = items[code] = ItemOutput(code, ideal_cycle_time_s=std.ideal_cycle_time_s if std else None,
                                           standard_is_assumption=bool(std and std.is_assumption))
            std_of[code] = out.ideal_cycle_time_s
        unit_ideal = ev.payload.get("ideal_cycle_time_s")
        unit_ideal = float(unit_ideal) if unit_ideal and float(unit_ideal) > 0 else std_of[code]
        if unit_ideal is None:
            missing_std.add(code)
        elif ev.payload.get("ideal_cycle_time_s"):
            per_unit.add(code)
        out.total += 1
        ok = ev.payload.get("good", True)
        if ok:
            out.good += 1
        if unit_ideal is not None:
            out.ideal_sum_s = (out.ideal_sum_s or 0.0) + unit_ideal
            out.good_ideal_sum_s = (out.good_ideal_sum_s or 0.0) + (unit_ideal if ok else 0.0)

        seg_idx = next((i for i, s in enumerate(run_segments) if s.start < ev.ts <= s.end), None)
        if seg_idx is None:
            outside += 1
        ct = ev.payload.get("cycle_time_s")
        derived = False
        if ct is None and seg_idx is not None and code in last_unit_by_item:
            prev_ts, prev_idx = last_unit_by_item[code]
            if prev_idx == seg_idx:
                ct, derived = (ev.ts - prev_ts).total_seconds(), True
        if ct is not None:
            cycle_times.append({"ts": ev.ts.isoformat(), "item_code": code, "cycle_time_s": float(ct),
                                "ideal_cycle_time_s": unit_ideal, "derived": derived,
                                "source": ev.source})
        if seg_idx is not None:
            last_unit_by_item[code] = (ev.ts, seg_idx)

    if outside:
        issues.append(Issue("UNITS_OUTSIDE_RUNNING",
                            f"{outside} unit(s) recorded while the machine was not RUNNING", "warning"))
    for code in sorted(missing_std):
        issues.append(Issue("MISSING_IDEAL_CYCLE_TIME",
                            f"no ideal cycle time configured for {code} on {machine}; performance not calculated",
                            "error", code))

    for code, o in items.items():
        if code in missing_std:
            o.ideal_sum_s = o.good_ideal_sum_s = None
        elif code in per_unit and o.total:
            o.ideal_cycle_time_s = o.ideal_sum_s / o.total      # the average ideal of the units made
        else:                                                   # every unit used the standard: as before
            o.ideal_sum_s = o.good_ideal_sum_s = None
    total_units = sum(o.total for o in items.values())
    good_units = sum(o.good for o in items.values())
    if missing_std:
        ideal = good_ideal = None
    else:
        ideal = sum(o.ideal_time_s for o in items.values())
        good_ideal = sum(o.good_ideal_time_s for o in items.values())

    availability = _ratio(operating, ppt)
    performance = _ratio(ideal, operating)
    quality = _ratio(good_units, total_units) if total_units else None
    if total_units == 0 and operating > 0:
        issues.append(Issue("NO_OUTPUT", "machine ran but recorded no units", "warning"))
    if performance is not None and performance > config.performance_flag_threshold:
        issues.append(Issue("PERFORMANCE_ABOVE_100",
                            f"performance is {performance * 100:.1f}% - the ideal cycle time is probably too slow, "
                            f"or units/run time are mis-recorded. Value not capped.", "warning"))
    oee = None if None in (availability, performance, quality) else availability * performance * quality

    return OEEResult(
        machine=machine, window_start=window_start, window_end=window_end, calculated_until=we,
        all_time_s=all_time, planned_break_s=tot[BREAK], planned_downtime_s=tot[PLANNED_DOWN],
        planned_production_time_s=ppt, unplanned_downtime_s=unplanned, operating_time_s=operating,
        ideal_time_s=ideal, good_ideal_time_s=good_ideal, total_units=total_units, good_units=good_units,
        availability=availability, performance=performance, quality=quality, oee=oee,
        items=items, downtime_by_reason=dict(downtime_by_reason), segments=segments,
        cycle_times=cycle_times, issues=issues,
    )
