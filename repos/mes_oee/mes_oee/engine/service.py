"""Thin orchestration used by the API layer (and by the end-to-end test).

``run_scenario`` is the whole workflow in one call: start a virtual machine,
step it through a shift, collect its raw events, calculate OEE and consistency
analytics from those events. The UI only ever displays what this returns.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Any

from .calc import RUN, UNPLANNED_DOWN, IDLE, DowntimeRecord, calculate_oee
from .config import OEEConfig, Shift
from .events import MachineEvent
from .simulator import SCENARIOS, SimParams, VirtualMachine
from .spc import SPCThresholds, consistency_report, describe


def standards_for(config: OEEConfig, machine: str, on: date) -> dict[str, float]:
    return {c.item_code: c.ideal_cycle_time_s for c in config.cycle_standards
            if c.applies(machine, c.item_code, on)}


def analyse(machine: str, shift: Shift, on: date, events: list[MachineEvent], config: OEEConfig,
            downtime: list[DowntimeRecord] = (), as_of: datetime | None = None,
            thresholds: SPCThresholds | None = None, period_minutes: int = 60,
            confirmed_faults: list[str] = ()) -> dict[str, Any]:
    ws, we = shift.window(on)
    res = calculate_oee(machine, ws, we, events, config, breaks=shift.break_intervals(on),
                        downtime=list(downtime), as_of=as_of)

    stops = [s.reason or s.category for s in res.segments if s.category in (UNPLANNED_DOWN, IDLE)]
    units_pp: dict[int, int] = defaultdict(int)
    defects_pp: dict[int, int] = defaultdict(int)
    ideal_pp: dict[int, float] = defaultdict(float)
    for ev in events:
        if ev.machine == machine and ev.event_type == "UNIT" and ev.ts and ws < ev.ts <= res.calculated_until:
            k = int((ev.ts - ws).total_seconds() // (period_minutes * 60))
            units_pp[k] += 1
            defects_pp[k] += 0 if ev.payload.get("good", True) else 1
            item = res.items.get(ev.payload.get("item_code"))
            ideal_pp[k] += (item.ideal_cycle_time_s or 0.0) if item else 0.0
    n_periods = int(((res.calculated_until - ws).total_seconds() + period_minutes * 60 - 1)
                    // (period_minutes * 60))
    units = [units_pp[k] for k in range(n_periods)]
    defects = [defects_pp[k] for k in range(n_periods)]
    # Output per period as ideal-seconds produced per running second (a per-period
    # performance ratio): breaks, planned stops and product mix are not read as fluctuation.
    period_s = period_minutes * 60
    run_s = [0.0] * n_periods
    for seg in res.segments:
        if seg.category != RUN:
            continue
        for k in range(n_periods):
            ps = ws + timedelta(seconds=k * period_s)
            pe = ps + timedelta(seconds=period_s)
            ov = (min(seg.end, pe) - max(seg.start, ps)).total_seconds()
            if ov > 0:
                run_s[k] += ov
    rates = [ideal_pp[k] / run_s[k] for k in range(n_periods) if run_s[k] >= 0.25 * period_s]
    # Consistency is judged against each unit's own standard so that a product mix
    # does not look like variation: ratio actual / ideal.
    ratios = [c["cycle_time_s"] / c["ideal_cycle_time_s"] for c in res.cycle_times if c["ideal_cycle_time_s"]]
    consistency = consistency_report(ratios, stops, res.operating_time_s / 3600, defects, units,
                                     thresholds, confirmed_faults, output_rate_per_period=rates)
    consistency["cycle_time_basis"] = "actual / ideal cycle time (1.0 = at standard)"
    consistency["cycle_time_by_item"] = {}
    for code in res.items:
        consistency["cycle_time_by_item"][code] = describe(
            [c["cycle_time_s"] for c in res.cycle_times if c["item_code"] == code]).to_dict()
    return {"oee": res.to_dict(), "consistency": consistency,
            "periods": {"minutes": period_minutes, "units": units, "defects": defects}}


def run_scenario(machine: str, plan: list[tuple[str, str]], scenario: str | SimParams, shift: Shift, on: date,
                 config: OEEConfig, seed: int = 1, until: datetime | None = None,
                 changeover_minutes: float = 0) -> dict[str, Any]:
    """Simulate one shift on ``machine`` running ``plan`` = [(work_order, item_code), ...] in order.

    The shift's planned breaks pause the machine (operators leave); each product
    gets an equal slice of the remaining time; a changeover is recorded between products.
    """
    params = SCENARIOS[scenario] if isinstance(scenario, str) else scenario
    vm = VirtualMachine(machine, standards_for(config, machine, on), params, seed=seed,
                        sim_id=f"SIM{on:%Y%m%d}")
    ws, we = shift.window(on)
    stop_at = min(we, until) if until else we
    breaks = shift.break_intervals(on)
    slice_s = (we - ws).total_seconds() / max(len(plan), 1)

    t = ws
    for idx, (wo, item) in enumerate(plan):
        end = ws + timedelta(seconds=slice_s * (idx + 1))
        if t >= stop_at:
            break
        vm.start(t, wo, item)
        for bs, be, label in breaks:
            if t <= bs < end and bs < stop_at:
                vm.pause(bs, "Planned break")
                if be >= stop_at:
                    break
                vm.resume(be)
        if end >= stop_at and until is not None:
            vm.advance(stop_at)          # leave the run open: an incomplete run
            break
        if idx < len(plan) - 1 and changeover_minutes:
            vm.stop(end - timedelta(minutes=changeover_minutes), reason="Changeover")
        else:
            vm.stop(end)
        t = end
    return {"scenario": scenario if isinstance(scenario, str) else "custom",
            "events": vm.events,
            **analyse(machine, shift, on, vm.events, config, as_of=stop_at if until else None)}
