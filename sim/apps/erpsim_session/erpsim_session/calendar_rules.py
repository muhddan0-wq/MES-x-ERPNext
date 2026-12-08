"""The plant's working calendar for the generator (2026-12-08). Pure Python, standard library only.

Why: the MES's mes_oee measures each workstation inside its shift (Workstation Working Hours, else OEE Settings'
default shift). Gaps between working-hour rows are planned breaks, and time outside the shift is not counted. A
simulator that runs machines through lunch and through the night makes data the MES cannot read the same way: units
made during a break still count, but the running time does not, so Performance goes over 100 %; and work done at night
falls outside every shift. The generator therefore runs machines only inside working periods.

A calendar is a sorted list of working periods [start, end) in session seconds (seconds since the session's simulation
start). Period starts are rounded up and ends down to whole seconds, so the sim never runs outside working time.

JSON form (stored in the generator's inputs, so a plan stays a pure function of its record):
    {"origin": "<simulation start, ISO>", "horizon_s": <last period end>,
     "periods": {"<key>": [[start_s, end_s], ...]}, "workstations": {"<workstation>": "<key>"}}
A workstation missing from "workstations" has no calendar: it runs continuously (the behaviour before the calendar).
"""
from __future__ import annotations

import datetime as dt
import math
from typing import Callable, Iterable

HORIZON_DAYS = 62            # how far ahead the generator's calendar reaches
SCHEDULED_BREAK = "scheduled_break"   # the machine cause for leaving working time (machine_state.SCHEDULED_BREAK)
UNIT_WONT_FIT = "unit_wont_fit"       # a unit that cannot finish before the next break is not started (machine_state)


class CalendarError(ValueError):
    """The plan needs working time beyond the calendar's horizon, or the calendar is malformed."""


def periods_from_shifts(shifts: Iterable[tuple], origin: dt.datetime) -> list[list[int]]:
    """Day shifts -> working periods in session seconds.

    shifts: (start, end, breaks) per day, as mes_oee.plant.shift_for_day gives them (DayShift.start / end / breaks,
            breaks = [(start, end, label)]). A period is the shift minus its breaks."""
    out: list[list[int]] = []
    for start, end, breaks in shifts:
        cuts = sorted((max(b[0], start), min(b[1], end)) for b in breaks or () if min(b[1], end) > max(b[0], start))
        cur = start
        pieces = []
        for bs, be in cuts:
            if bs > cur:
                pieces.append((cur, bs))
            cur = max(cur, be)
        if end > cur:
            pieces.append((cur, end))
        for a, b in pieces:
            s = math.ceil((a - origin).total_seconds())
            e = math.floor((b - origin).total_seconds())
            if e > s:
                out.append([s, e])
    out.sort()
    merged: list[list[int]] = []
    for s, e in out:
        if merged and s <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])
    return merged


def to_json(origin: dt.datetime, per_ws: dict[str, list[list[int]]]) -> dict:
    """Workstation -> periods, de-duplicated (most machines share one calendar)."""
    keys: dict[str, str] = {}
    periods: dict[str, list] = {}
    ws_key: dict[str, str] = {}
    for ws in sorted(per_ws):
        p = per_ws[ws]
        sig = repr(p)
        if sig not in keys:
            keys[sig] = f"c{len(keys)}"
            periods[keys[sig]] = p
        ws_key[ws] = keys[sig]
    horizon = max((p[-1][1] for p in periods.values() if p), default=0)
    return {"origin": origin.isoformat(), "horizon_s": horizon, "periods": periods, "workstations": ws_key}


class WorkCalendar:
    """Working periods of one workstation, with the two questions the planner asks."""

    def __init__(self, periods: Iterable[Iterable[float]]):
        ps = sorted((float(a), float(b)) for a, b in periods if float(b) > float(a))
        merged: list[list[float]] = []
        for a, b in ps:
            if merged and a <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], b)
            else:
                merged.append([a, b])
        if not merged:
            raise CalendarError("a working calendar needs at least one working period")
        self.periods = [(a, b) for a, b in merged]

    def period_at(self, t: float) -> tuple[float, float] | None:
        for a, b in self.periods:
            if a <= t < b:
                return a, b
            if a > t:
                return None
        return None

    def is_working(self, t: float) -> bool:
        return self.period_at(t) is not None

    def next_work(self, t: float) -> float:
        """t when it is working time, else the start of the next working period."""
        for a, b in self.periods:
            if t < b:
                return max(t, a)
        raise CalendarError(f"no working time after session second {t:.0f}: the plan runs past the calendar's "
                            f"{HORIZON_DAYS}-day horizon (lower the quantities or check the working hours)")

    def start_for(self, t: float, block_s: float) -> float:
        """The first working second at or after t from which `block_s` seconds fit inside one working period (a setup
        is not split by a break). A block longer than every period starts at the next period start."""
        t = self.next_work(t)
        while True:
            a, b = self.period_at(t)
            if t + block_s <= b or (t == a and b - a < block_s):   # fits, or fits in no whole period: start here
                return t
            t = self.next_work(b)

    def advance(self, t: float, run_s: float, on_gap: Callable[[float, float], None]) -> float:
        """Wall time after `run_s` working seconds from t. For every non-working stretch crossed (or t itself being
        outside working time while there is still running to do) calls on_gap(gap_start, gap_end)."""
        while run_s > 1e-9:
            p = self.period_at(t)
            if p is None:
                n = self.next_work(t)
                on_gap(t, n)
                t = n
                continue
            room = p[1] - t
            if run_s <= room:
                return t + run_s
            run_s -= room
            t = p[1]
        return t


def from_json(cal: dict | None) -> dict[str, WorkCalendar]:
    """The generator inputs' calendar -> {workstation: WorkCalendar}. None or {} -> no calendars (continuous)."""
    if not cal:
        return {}
    periods = cal.get("periods") or {}
    out = {}
    for ws, key in (cal.get("workstations") or {}).items():
        if key not in periods:
            raise CalendarError(f"calendar of {ws} refers to unknown periods {key!r}")
        if periods[key]:
            out[ws] = WorkCalendar(periods[key])
    return out
