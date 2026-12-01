"""OEE engine tests against hand-calculated values.

Base case used throughout (unless a test says otherwise):
    window 08:00-16:00            = 28 800 s
    planned break 12:00-12:30     =  1 800 s   (excluded, not a loss)
    planned production time (PPT) = 27 000 s
    ideal cycle time FG-DRL-01    =     60 s   (test value)
"""

import os
import sys
import unittest
from datetime import date, datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from mes_oee.engine.calc import DowntimeRecord, calculate_oee  # noqa: E402
from mes_oee.engine.config import CycleStandard, DowntimeRule, OEEConfig  # noqa: E402
from mes_oee.engine.events import (DOWN, MANUAL, PAUSED, RUN_END, RUN_START, RUNNING, STATE,  # noqa: E402
                                   UNIT, MachineEvent)

M = "M1"
D = date(2026, 12, 1)
WS = datetime(2026, 12, 1, 8, 0)
WE = datetime(2026, 12, 1, 16, 0)
BREAK = [(datetime(2026, 12, 1, 12, 0), datetime(2026, 12, 1, 12, 30), "Lunch")]


def at(h, m=0, s=0):
    return datetime(2026, 12, 1, h, m, s)


def cfg(**cts):
    cts = cts or {"FG-DRL-01": 60.0}
    return OEEConfig(
        cycle_standards=[CycleStandard(M, k, v, D) for k, v in cts.items()],
        downtime_rules=[DowntimeRule("Planned Maintenance", True),
                        DowntimeRule("Changeover", True, max_planned_minutes=15)])


class Stream:
    """Builds an event list. Units are spaced evenly inside given running spans."""

    def __init__(self):
        self.ev = []
        self.n = 0

    def add(self, etype, ts, eid=None, **payload):
        self.n += 1
        self.ev.append(MachineEvent(M, etype, ts, payload=payload,
                                    event_id=eid if eid is not None else f"E{self.n}",
                                    work_order="WO-1", run_id="RUN-1"))
        return self

    def state(self, ts, st, reason=None):
        return self.add(STATE, ts, state=st, **({"reason": reason} if reason else {}))

    def units(self, start, end, count, item="FG-DRL-01", bad=0):
        step = (end - start).total_seconds() / count
        for i in range(count):
            self.add(UNIT, start + timedelta(seconds=step * (i + 1)), item_code=item, good=i >= bad)
        return self


def run_full_shift(s, per_span_units=(240, 210), item="FG-DRL-01", bad=0):
    """RUNNING 08:00-16:00 with a pause for the lunch break, units spread over both spans."""
    s.add(RUN_START, WS, item_code=item).state(WS, RUNNING)
    s.units(WS, at(12), per_span_units[0], item, bad=bad)
    s.state(at(12), PAUSED, "Lunch").state(at(12, 30), RUNNING)
    s.units(at(12, 30), WE, per_span_units[1], item)
    s.add(RUN_END, WE)
    return s


def calc(s, config=None, **kw):
    return calculate_oee(M, WS, WE, s.ev, config or cfg(), breaks=BREAK, **kw)


class OEETests(unittest.TestCase):
    def assertPct(self, value, expected, places=6):
        self.assertIsNotNone(value)
        self.assertAlmostEqual(value, expected, places=places)

    def test_100_percent(self):
        # 450 units x 60 s = 27 000 s ideal = PPT.
        r = calc(run_full_shift(Stream()))
        self.assertEqual(r.planned_production_time_s, 27000)
        self.assertEqual(r.operating_time_s, 27000)
        self.assertEqual(r.total_units, 450)
        for v in (r.availability, r.performance, r.quality, r.oee):
            self.assertPct(v, 1.0)
        self.assertEqual(r.flags, set())

    def test_break_is_not_a_loss_even_if_machine_keeps_state_running(self):
        # Machine never paused for lunch: the break is still excluded, not counted as running.
        s = Stream().add(RUN_START, WS, item_code="FG-DRL-01").state(WS, RUNNING)
        s.units(WS, at(12), 240).units(at(12, 30), WE, 210).add(RUN_END, WE)
        r = calc(s)
        self.assertEqual(r.planned_break_s, 1800)
        self.assertPct(r.availability, 1.0)

    def test_availability_loss(self):
        # Breakdown 09:00-09:45 = 2 700 s. Operating 24 300 s. A = 24300/27000 = 0.9.
        # 405 units x 60 = 24 300 s ideal -> P = 1.0.
        s = Stream().add(RUN_START, WS, item_code="FG-DRL-01").state(WS, RUNNING)
        s.units(WS, at(9), 60).state(at(9), DOWN, "Motor overload").state(at(9, 45), RUNNING)
        s.units(at(9, 45), at(12), 135).state(at(12), PAUSED, "Lunch").state(at(12, 30), RUNNING)
        s.units(at(12, 30), WE, 210).add(RUN_END, WE)
        r = calc(s)
        self.assertEqual(r.unplanned_downtime_s, 2700)
        self.assertPct(r.availability, 0.9)
        self.assertPct(r.performance, 1.0)
        self.assertPct(r.quality, 1.0)
        self.assertPct(r.oee, 0.9)
        self.assertEqual(r.downtime_by_reason["Motor overload"], 2700)

    def test_performance_loss(self):
        # 360 units (one per 75 s) x 60 s ideal = 21 600 s / 27 000 s = 0.8.
        r = calc(run_full_shift(Stream(), per_span_units=(192, 168)))
        self.assertPct(r.availability, 1.0)
        self.assertPct(r.performance, 0.8)
        self.assertPct(r.oee, 0.8)

    def test_quality_loss(self):
        # 450 units, 45 rejected -> Q = 405/450 = 0.9.
        r = calc(run_full_shift(Stream(), bad=45))
        self.assertEqual(r.good_units, 405)
        self.assertPct(r.quality, 0.9)
        self.assertPct(r.oee, 0.9)

    def test_combined_losses(self):
        # A: 45 min breakdown -> 24 300 / 27 000 = 0.9
        # P: 324 units x 60 = 19 440 / 24 300 = 0.8
        # Q: 27 rejected -> 297 / 324 = 0.916667
        # OEE = 0.9 x 0.8 x 0.916667 = 0.66 = fully productive time 297 x 60 / 27 000
        s = Stream().add(RUN_START, WS, item_code="FG-DRL-01").state(WS, RUNNING)
        s.units(WS, at(9), 48, bad=27).state(at(9), DOWN, "Jam").state(at(9, 45), RUNNING)
        s.units(at(9, 45), at(12), 108).state(at(12), PAUSED, "Lunch").state(at(12, 30), RUNNING)
        s.units(at(12, 30), WE, 168).add(RUN_END, WE)
        r = calc(s)
        self.assertPct(r.availability, 0.9)
        self.assertPct(r.performance, 0.8)
        self.assertPct(r.quality, 297 / 324)
        self.assertPct(r.oee, 0.66)
        self.assertPct(r.good_ideal_time_s / r.planned_production_time_s, 0.66)

    def test_multiple_products_different_cycle_times(self):
        # Window 08:00-12:00 (14 400 s), no break.
        # FG-DRL-01: 140 x 48 s = 6 720 s;  FG-RHD-01: 80 x 75 s = 6 000 s.
        # P = 12 720 / 14 400 = 0.883333. (A single 60 s standard would give 220 x 60/14 400 = 0.9167.)
        c = cfg(**{"FG-DRL-01": 48.0, "FG-RHD-01": 75.0})
        s = Stream().add(RUN_START, WS, item_code="FG-DRL-01").state(WS, RUNNING)
        s.units(WS, at(10), 140, "FG-DRL-01").add(RUN_END, at(10))
        s.add(RUN_START, at(10), item_code="FG-RHD-01").state(at(10), RUNNING)
        s.units(at(10), at(12), 80, "FG-RHD-01").add(RUN_END, at(12))
        r = calculate_oee(M, WS, at(12), s.ev, c)
        self.assertPct(r.availability, 1.0)
        self.assertPct(r.performance, 12720 / 14400)
        self.assertEqual(r.items["FG-DRL-01"].total, 140)
        self.assertEqual(r.items["FG-RHD-01"].ideal_cycle_time_s, 75.0)

    def test_planned_downtime_excluded_by_rule(self):
        # Planned Maintenance 14:00-15:00 (rule: planned). PPT = 27 000 - 3 600 = 23 400.
        # 390 units x 60 = 23 400 -> A = P = 1.
        s = Stream().add(RUN_START, WS, item_code="FG-DRL-01").state(WS, RUNNING)
        s.units(WS, at(12), 240).state(at(12), PAUSED, "Lunch").state(at(12, 30), RUNNING)
        s.units(at(12, 30), at(14), 90).state(at(14), DOWN, "Planned Maintenance").state(at(15), RUNNING)
        s.units(at(15), WE, 60).add(RUN_END, WE)
        r = calc(s)
        self.assertEqual(r.planned_downtime_s, 3600)
        self.assertEqual(r.planned_production_time_s, 23400)
        self.assertPct(r.availability, 1.0)
        self.assertPct(r.oee, 1.0)

    def test_changeover_over_allowance_is_partly_a_loss(self):
        # Changeover 10:00-10:25 against a 15 min allowance: 900 s planned, 600 s unplanned.
        # PPT = 27 000 - 900 = 26 100; operating = 26 100 - 600 = 25 500.
        s = Stream().add(RUN_START, WS, item_code="FG-DRL-01").state(WS, RUNNING)
        s.units(WS, at(10), 120).state(at(10), DOWN, "Changeover").state(at(10, 25), RUNNING)
        s.units(at(10, 25), at(12), 95).state(at(12), PAUSED, "Lunch").state(at(12, 30), RUNNING)
        s.units(at(12, 30), WE, 210).add(RUN_END, WE)
        r = calc(s)
        self.assertEqual(r.planned_downtime_s, 900)
        self.assertEqual(r.unplanned_downtime_s, 600)
        self.assertPct(r.availability, 25500 / 26100)
        self.assertIn("PLANNED_ALLOWANCE_EXCEEDED", r.flags)
        self.assertPct(r.performance, 425 * 60 / 25500)

    def test_unplanned_downtime_reported_manually_overlapping_events(self):
        # Event stream: DOWN 09:00-09:30 (Jam). Operator also reports Jam 09:15-09:45.
        # Union 09:00-09:45 = 2 700 s counted once -> A = 0.9.
        s = Stream().add(RUN_START, WS, item_code="FG-DRL-01").state(WS, RUNNING)
        s.units(WS, at(9), 60).state(at(9), DOWN, "Jam").state(at(9, 30), RUNNING)
        s.units(at(9, 45), at(12), 135).state(at(12), PAUSED, "Lunch").state(at(12, 30), RUNNING)
        s.units(at(12, 30), WE, 210).add(RUN_END, WE)
        manual = [DowntimeRecord(M, at(9, 15), at(9, 45), "Jam", MANUAL, "DT-0001")]
        r = calc(s, downtime=manual)
        self.assertEqual(r.unplanned_downtime_s, 2700)
        self.assertPct(r.availability, 0.9)
        self.assertIn("OVERLAPPING_DOWNTIME", r.flags)
        self.assertIn("DOWNTIME_WHILE_RUNNING", r.flags)

    def test_duplicate_events_counted_once(self):
        s = run_full_shift(Stream())
        dup_by_id = s.ev[5]
        s.ev.append(MachineEvent(M, UNIT, dup_by_id.ts, payload=dict(dup_by_id.payload),
                                 event_id=dup_by_id.event_id, work_order="WO-1", run_id="RUN-1"))
        dup_by_content = s.ev[10]
        s.ev.append(MachineEvent(M, UNIT, dup_by_content.ts, payload=dict(dup_by_content.payload),
                                 event_id=None, work_order="WO-1", run_id="RUN-1"))
        s.ev.append(MachineEvent(M, STATE, at(9), payload={"state": DOWN, "reason": "Jam"}, event_id="E3"))
        r = calc(s)
        self.assertEqual(r.total_units, 450)
        self.assertPct(r.oee, 1.0)
        self.assertEqual(sum(1 for i in r.issues if i.code == "DUPLICATE_EVENT"), 3)

    def test_missing_timestamps_are_excluded_and_flagged(self):
        s = run_full_shift(Stream())
        s.add(UNIT, None, item_code="FG-DRL-01", good=True)
        r = calc(s, downtime=[DowntimeRecord(M, None, at(9), "Jam")])
        self.assertEqual(r.total_units, 450)
        self.assertEqual(sum(1 for i in r.issues if i.code == "MISSING_TIMESTAMP"), 2)

    def test_incomplete_run(self):
        # Shift in progress at 11:00 and the run has no RUN_END yet.
        # Window counted only to 11:00: 10 800 s, 180 units x 60 = 10 800 -> 100 %.
        s = Stream().add(RUN_START, WS, item_code="FG-DRL-01").state(WS, RUNNING).units(WS, at(11), 180)
        r = calc(s, as_of=at(11))
        self.assertEqual(r.planned_production_time_s, 10800)
        self.assertPct(r.oee, 1.0)
        self.assertIn("INCOMPLETE_RUN", r.flags)
        self.assertIn("PARTIAL_WINDOW", r.flags)

    def test_performance_above_100_is_flagged_not_capped(self):
        # 540 units in 27 000 s against a 60 s standard: P = 32 400 / 27 000 = 1.2.
        r = calc(run_full_shift(Stream(), per_span_units=(288, 252)))
        self.assertPct(r.performance, 1.2)
        self.assertPct(r.oee, 1.2)
        self.assertIn("PERFORMANCE_ABOVE_100", r.flags)

    def test_missing_standard_gives_no_performance(self):
        r = calc(run_full_shift(Stream(), item="FG-CSW-01"))
        self.assertIsNone(r.performance)
        self.assertIsNone(r.oee)
        self.assertIn("MISSING_IDEAL_CYCLE_TIME", r.flags)

    def test_unknown_state_before_first_event_is_a_loss(self):
        # Nothing reported until 08:30: 1 800 s unknown, counted as loss by default.
        s = Stream().add(RUN_START, at(8, 30), item_code="FG-DRL-01").state(at(8, 30), RUNNING)
        s.units(at(8, 30), at(12), 210).state(at(12), PAUSED, "Lunch").state(at(12, 30), RUNNING)
        s.units(at(12, 30), WE, 210).add(RUN_END, WE)
        r = calc(s)
        self.assertPct(r.availability, 25200 / 27000)
        self.assertIn("UNKNOWN_STATE_TIME", r.flags)

    def test_effective_dated_standard(self):
        c = OEEConfig(cycle_standards=[
            CycleStandard(M, "FG-DRL-01", 75.0, date(2026, 1, 1), date(2026, 11, 30)),
            CycleStandard(M, "FG-DRL-01", 60.0, date(2026, 12, 1)),
        ])
        r = calc(run_full_shift(Stream()), config=c)
        self.assertEqual(r.items["FG-DRL-01"].ideal_cycle_time_s, 60.0)
        self.assertPct(r.performance, 1.0)

    def test_recalculation_is_deterministic(self):
        s = run_full_shift(Stream(), bad=10)
        self.assertEqual(calc(s).to_dict(), calc(s).to_dict())


if __name__ == "__main__":
    unittest.main()
