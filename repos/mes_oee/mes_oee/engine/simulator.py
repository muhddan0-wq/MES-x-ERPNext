"""Virtual machine simulator.

The simulator only *emits events*. It never computes or edits an OEE value:
its events go through exactly the same ``calc.calculate_oee`` path as manual
and automated events. Time is simulated (driven by ``advance``) rather than
wall-clock, so a backend job can step it in real time or fast-forward a shift,
and a fixed seed reproduces the same run.
"""

from __future__ import annotations

import itertools
import random
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta

from .events import (DOWN, MAINTENANCE, PAUSED, RUN_END, RUN_START, RUNNING, SIMULATED, SPEED, STATE,
                     STOPPED, UNIT, MachineEvent)


@dataclass
class SimParams:
    speed_factor: float = 1.0            # 1.0 = ideal rate; 0.8 = 20% slower
    cycle_jitter_cv: float = 0.02        # spread of the half-normal slow-down applied to each cycle
    defect_rate: float = 0.0             # probability a unit is defective
    mtbf_minutes: float | None = None    # mean running time between random breakdowns
    mttr_minutes: float = 10.0           # mean repair time
    micro_stop_prob: float = 0.0         # per-cycle chance of a short unplanned stop
    micro_stop_seconds: float = 90.0
    recurring_issue: str | None = None   # reason that recurs on a fixed running interval
    recurring_every_minutes: float | None = None
    recurring_duration_minutes: float = 5.0
    breakdown_reasons: tuple[str, ...] = ("Motor overload", "Sensor fault", "Jam")
    defect_codes: tuple[str, ...] = ("DIM-OUT-OF-TOL", "SURFACE-SCRATCH")
    speed_drift_per_hour: float = 0.0    # speed_factor change per running hour (unstable machines)


SCENARIOS: dict[str, SimParams] = {
    "perfect": SimParams(cycle_jitter_cv=0.0),
    "frequent_breakdowns": SimParams(mtbf_minutes=35, mttr_minutes=8, defect_rate=0.01),
    "slow": SimParams(speed_factor=0.72, cycle_jitter_cv=0.04, defect_rate=0.01),
    "high_defect": SimParams(defect_rate=0.12, cycle_jitter_cv=0.03),
    "unstable": SimParams(speed_factor=0.95, cycle_jitter_cv=0.22, defect_rate=0.04, micro_stop_prob=0.03,
                          mtbf_minutes=90, mttr_minutes=12, recurring_issue="Coolant pressure low",
                          recurring_every_minutes=70, speed_drift_per_hour=-0.05),
}


@dataclass
class VirtualMachine:
    machine: str
    ideal_cycle_time_s: dict[str, float]           # item_code -> seconds, from configuration
    params: SimParams = field(default_factory=SimParams)
    seed: int = 0
    sim_id: str = "SIM"

    def __post_init__(self) -> None:
        self.rng = random.Random(self.seed)
        self.clock: datetime | None = None
        self.state = STOPPED
        self.work_order: str | None = None
        self.item_code: str | None = None
        self.run_id: str | None = None
        self.events: list[MachineEvent] = []
        self._seq = itertools.count(1)
        self._runs = itertools.count(1)
        self._cycle_progress = 0.0           # seconds of the current cycle already done
        self._current_cycle = 0.0
        self._resume_at: datetime | None = None
        self._resume_state = RUNNING
        self._running_s = 0.0
        self._next_breakdown_s: float | None = None
        self._next_recurring_s: float | None = None
        self._serial = itertools.count(1)

    # --- helpers -----------------------------------------------------------
    def _emit(self, event_type: str, **payload) -> MachineEvent:
        ev = MachineEvent(machine=self.machine, event_type=event_type, ts=self.clock, source=SIMULATED,
                          payload=payload, event_id=f"{self.sim_id}-{self.machine}-{next(self._seq):06d}",
                          work_order=self.work_order, run_id=self.run_id)
        self.events.append(ev)
        return ev

    def _set_state(self, state: str, reason: str | None = None) -> None:
        self.state = state
        self._emit(STATE, state=state, **({"reason": reason} if reason else {}))

    def _draw_cycle(self) -> float:
        base = self.ideal_cycle_time_s[self.item_code] / max(self.params.speed_factor, 0.05)
        if self.params.cycle_jitter_cv:
            # The ideal cycle time is the fastest the machine can run, so random
            # variation only ever slows a cycle down (half-normal).
            base *= 1.0 + abs(self.rng.gauss(0.0, self.params.cycle_jitter_cv))
        return base

    def _schedule_failures(self) -> None:
        p = self.params
        self._next_breakdown_s = (self._running_s + self.rng.expovariate(1 / (p.mtbf_minutes * 60))
                                  if p.mtbf_minutes else None)
        if p.recurring_issue and p.recurring_every_minutes and self._next_recurring_s is None:
            self._next_recurring_s = self._running_s + p.recurring_every_minutes * 60

    # --- operator / supervisor commands ------------------------------------
    def start(self, at: datetime, work_order: str, item_code: str) -> None:
        if item_code not in self.ideal_cycle_time_s:
            raise ValueError(f"no ideal cycle time configured for {item_code} on {self.machine}")
        if self.run_id is not None:
            raise RuntimeError(f"{self.machine} already has run {self.run_id} open")
        self.clock = at
        self.work_order, self.item_code = work_order, item_code
        self.run_id = f"{self.sim_id}-{self.machine}-RUN{next(self._runs):04d}"
        self._emit(RUN_START, item_code=item_code)
        self._set_state(RUNNING)
        self._current_cycle, self._cycle_progress = self._draw_cycle(), 0.0
        self._schedule_failures()

    def stop(self, at: datetime, reason: str | None = None) -> None:
        """End the run. ``reason`` (e.g. "Changeover") explains the idle time that follows."""
        self.advance(at)
        self._emit(RUN_END)
        self.state = STOPPED
        self.run_id = self.work_order = self.item_code = None
        self._resume_at = None
        if reason:
            self._set_state(STOPPED, reason)

    def pause(self, at: datetime, reason: str | None = None) -> None:
        self.advance(at)
        self._set_state(PAUSED, reason)

    def resume(self, at: datetime) -> None:
        self.advance(at)
        self._resume_at = None
        self._set_state(RUNNING)

    def set_speed(self, at: datetime, speed_factor: float) -> None:
        self.advance(at)
        self.params = replace(self.params, speed_factor=speed_factor)
        self._emit(SPEED, speed_factor=speed_factor)

    def trigger_breakdown(self, at: datetime, reason: str, minutes: float) -> None:
        self.advance(at)
        self._down(reason, minutes * 60)

    def record_maintenance(self, at: datetime, reason: str, minutes: float, note: str = "") -> None:
        """Maintenance stops the machine; whether it is planned is decided by the downtime rules."""
        self.advance(at)
        self._emit(MAINTENANCE, reason=reason, note=note)
        self._down(reason, minutes * 60)

    def _down(self, reason: str, seconds: float) -> None:
        self._resume_state = RUNNING if self.state == RUNNING else self.state
        self._set_state(DOWN, reason)
        self._resume_at = self.clock + timedelta(seconds=seconds)

    # --- time stepping ------------------------------------------------------
    def advance(self, until: datetime) -> list[MachineEvent]:
        """Run the machine forward to ``until``, emitting every event on the way."""
        start_len = len(self.events)
        if self.clock is None:
            self.clock = until
            return []
        p = self.params
        while self.clock < until:
            if self.state == DOWN:
                if self._resume_at and self._resume_at <= until:
                    self.clock = self._resume_at
                    self._resume_at = None
                    self._set_state(self._resume_state)
                    if self.state == RUNNING:
                        self._schedule_failures()
                    continue
                self.clock = until
                break
            if self.state != RUNNING or self.run_id is None:
                self.clock = until
                break

            remaining = self._current_cycle - self._cycle_progress
            to_break = (self._next_breakdown_s - self._running_s) if self._next_breakdown_s is not None else None
            to_rec = (self._next_recurring_s - self._running_s) if self._next_recurring_s is not None else None
            avail = (until - self.clock).total_seconds()
            step = min(x for x in (remaining, to_break, to_rec, avail) if x is not None)
            step = max(step, 0.0)
            self.clock += timedelta(seconds=step)
            self._cycle_progress += step
            self._running_s += step
            if p.speed_drift_per_hour:
                self.params = p = replace(p, speed_factor=max(0.3, p.speed_factor
                                                              + p.speed_drift_per_hour * step / 3600))

            if self._cycle_progress >= self._current_cycle - 1e-9:
                good = self.rng.random() >= p.defect_rate
                payload = dict(item_code=self.item_code, good=good, cycle_time_s=round(self._current_cycle, 3),
                               serial_no=f"{self.sim_id}-{self.item_code}-{next(self._serial):06d}")
                if not good:
                    payload["defect_code"] = self.rng.choice(p.defect_codes)
                self._emit(UNIT, **payload)
                self._current_cycle, self._cycle_progress = self._draw_cycle(), 0.0
                if p.micro_stop_prob and self.rng.random() < p.micro_stop_prob:
                    self._down("Micro-stop", p.micro_stop_seconds)
                    continue
            if to_rec is not None and step >= to_rec - 1e-9:
                self._next_recurring_s = self._running_s + p.recurring_every_minutes * 60
                self._down(p.recurring_issue, p.recurring_duration_minutes * 60)
                continue
            if to_break is not None and step >= to_break - 1e-9:
                repair = self.rng.expovariate(1 / (p.mttr_minutes * 60))
                self._down(self.rng.choice(p.breakdown_reasons), max(60.0, repair))
        return self.events[start_len:]
