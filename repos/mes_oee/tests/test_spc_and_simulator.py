"""SPC rules, the virtual machine simulator, and the full start-machine -> OEE workflow."""

import os
import sys
import unittest
from datetime import date, datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from mes_oee.engine.demo_config import DAY_SHIFT, demo_config  # noqa: E402
from mes_oee.engine.events import RUN_START, SIMULATED, UNIT  # noqa: E402
from mes_oee.engine.service import run_scenario  # noqa: E402
from mes_oee.engine.simulator import SCENARIOS, VirtualMachine  # noqa: E402
from mes_oee.engine.spc import (CONFIRMED_FAULT, STATISTICAL_WARNING, SPCThresholds,  # noqa: E402
                                consistency_report, describe, imr_chart, p_chart, xbar_r_chart)

DAY = date(2026, 12, 1)
PLAN = [("MFG-WO-DEMO-1", "FG-DRL-01"), ("MFG-WO-DEMO-2", "FG-RHD-01")]


class SPCTests(unittest.TestCase):
    def test_describe(self):
        d = describe([2, 4, 4, 4, 5, 5, 7, 9])
        self.assertEqual((d.n, d.mean, d.minimum, d.maximum), (8, 5.0, 2, 9))
        self.assertAlmostEqual(d.stdev, 2.13809, places=5)    # sample std dev
        self.assertAlmostEqual(d.cv, 2.13809 / 5, places=5)

    def test_insufficient_observations_never_flag(self):
        chart = imr_chart([10, 10, 10, 50, 10], SPCThresholds(min_observations=25))
        self.assertFalse(chart.evaluated)
        self.assertEqual(chart.signals, [])

    def test_imr_limits_hand_calculated(self):
        # values 10,12,10,12...: mean 11, MRbar 2 -> UCL 11 + 5.32 = 16.32, LCL 5.68
        chart = imr_chart([10, 12] * 15)
        self.assertAlmostEqual(chart.centre, 11)
        self.assertAlmostEqual(chart.mr_bar, 2)
        self.assertAlmostEqual(chart.ucl, 16.32)
        self.assertAlmostEqual(chart.lcl, 5.68)
        self.assertEqual(chart.signals, [])

    def test_shift_beyond_limits_is_a_warning_not_a_fault(self):
        baseline = [10, 12] * 15
        chart = imr_chart(baseline[:20] + [20] + baseline[:9], baseline=baseline)
        kinds = [s.kind for s in chart.signals]
        self.assertIn("BEYOND_CONTROL_LIMITS", kinds)
        self.assertTrue(all(s.level == STATISTICAL_WARNING for s in chart.signals))

    def test_run_and_trend_rules(self):
        base = [10, 12] * 15
        chart = imr_chart([11.5] * 8 + [10, 12] * 6 + [9, 10, 11, 12, 13, 14] + [10, 12] * 2, baseline=base)
        kinds = {s.kind for s in chart.signals}
        self.assertIn("RUN_ONE_SIDE", kinds)
        self.assertIn("TREND", kinds)

    def test_xbar_r_hand_calculated(self):
        # Subgroups of 5: [1,1,1,1,2] mean 1.2 range 1, repeated 30x.
        # centre 1.2, R-bar 1, UCL = 1.2 + 0.577 = 1.777, LCL = 0.623.
        ch = xbar_r_chart([1, 1, 1, 1, 2] * 30)
        self.assertEqual(ch["subgroups"], 30)
        self.assertTrue(ch["evaluated"])
        self.assertAlmostEqual(ch["centre"], 1.2)
        self.assertAlmostEqual(ch["ucl"], 1.777)
        self.assertAlmostEqual(ch["lcl"], 0.623)
        self.assertEqual(ch["signals"], [])
        drifted = xbar_r_chart([1, 1, 1, 1, 2] * 29 + [2, 2, 2, 2, 3])
        self.assertIn("BEYOND_CONTROL_LIMITS", {s["kind"] for s in drifted["signals"]})

    def test_xbar_needs_enough_subgroups(self):
        ch = xbar_r_chart([1, 1, 1, 1, 9] * 10)      # 10 subgroups < 25
        self.assertFalse(ch["evaluated"])
        self.assertEqual(ch["signals"], [])

    def test_p_chart(self):
        # p_bar = 10 / 1000 = 0.01; n=100 -> sigma 0.00995, UCL 0.0398
        pc = p_chart([1, 1, 1, 1, 6, 0, 0, 0, 0, 0], [100] * 10)
        self.assertAlmostEqual(pc["p_bar"], 0.01)
        self.assertAlmostEqual(pc["periods"][0]["ucl"], 0.01 + 3 * (0.01 * 0.99 / 100) ** 0.5)
        self.assertEqual([s["index"] for s in pc["signals"]], [4])

    def test_confirmed_faults_are_separate_from_warnings(self):
        rep = consistency_report([1.0] * 30, ["Jam", "Jam", "Jam"], 1.0, confirmed_faults=["ISS-0001"])
        self.assertEqual(rep["confirmed_faults"], [{"ref": "ISS-0001", "level": CONFIRMED_FAULT}])
        self.assertTrue(all(s["level"] == STATISTICAL_WARNING for s in rep["signals"]))
        self.assertIn("RECURRING_DOWNTIME_REASON", {s["kind"] for s in rep["signals"]})
        self.assertIn("FREQUENT_STOPPAGES", {s["kind"] for s in rep["signals"]})


class SimulatorTests(unittest.TestCase):
    def test_all_five_scenarios_exist(self):
        self.assertEqual(set(SCENARIOS),
                         {"perfect", "frequent_breakdowns", "slow", "high_defect", "unstable"})

    def test_same_seed_same_events(self):
        a = run_scenario("VM-ASSY-01", PLAN, "unstable", DAY_SHIFT, DAY, demo_config(), seed=7)
        b = run_scenario("VM-ASSY-01", PLAN, "unstable", DAY_SHIFT, DAY, demo_config(), seed=7)
        self.assertEqual([e.to_dict() for e in a["events"]], [e.to_dict() for e in b["events"]])

    def test_records_are_simulated_and_traceable(self):
        r = run_scenario("VM-ASSY-01", PLAN, "high_defect", DAY_SHIFT, DAY, demo_config(), seed=3)
        evs = r["events"]
        self.assertTrue(all(e.source == SIMULATED for e in evs))
        units = [e for e in evs if e.event_type == UNIT]
        serials = [u.payload["serial_no"] for u in units]
        self.assertEqual(len(serials), len(set(serials)))
        self.assertTrue(all(s.startswith("SIM") for s in serials))
        runs = {e.run_id: e.work_order for e in evs if e.event_type == RUN_START}
        for u in units:   # every unit -> its run -> its work order
            self.assertIn(u.run_id, runs)
            self.assertEqual(u.work_order, runs[u.run_id])
        self.assertTrue(any("defect_code" in u.payload for u in units if not u.payload["good"]))

    def test_manual_controls(self):
        vm = VirtualMachine("VM-TEST-01", {"FG-CSW-01": 40.0}, SCENARIOS["perfect"], seed=1)
        t = lambda h, m=0: datetime(2026, 12, 1, h, m)  # noqa: E731
        vm.start(t(8), "WO-X", "FG-CSW-01")
        vm.advance(t(9))
        vm.set_speed(t(9), 0.5)
        vm.pause(t(10), "Operator called away")
        vm.resume(t(10, 10))
        vm.trigger_breakdown(t(11), "Sensor fault", 20)
        vm.record_maintenance(t(12), "Planned Maintenance", 30)
        vm.stop(t(13))
        from mes_oee.engine.calc import calculate_oee
        cfg = demo_config()
        r = calculate_oee("VM-TEST-01", t(8), t(13), vm.events, cfg)
        # 08-09 at full speed = 90 units; 09-13 at half speed with 60 min of stops.
        self.assertEqual(r.planned_downtime_s, 1800)                         # Planned Maintenance (rule)
        self.assertEqual(r.unplanned_downtime_s, 600 + 1200)                # pause + breakdown
        self.assertAlmostEqual(r.availability, (16200 - 1800) / 16200)
        self.assertLess(r.performance, 0.75)
        self.assertGreater(r.performance, 0.6)

    def test_scenarios_drive_the_expected_loss(self):
        cfg = demo_config()
        out = {s: run_scenario("VM-ASSY-01", PLAN, s, DAY_SHIFT, DAY, cfg, seed=11)["oee"] for s in SCENARIOS}
        p = out["perfect"]
        self.assertGreater(p["availability"], 0.999)
        self.assertGreater(p["performance"], 0.99)
        self.assertEqual(p["quality"], 1.0)
        self.assertLess(out["frequent_breakdowns"]["availability"], p["availability"] - 0.05)
        self.assertLess(out["slow"]["performance"], 0.8)
        self.assertLess(out["high_defect"]["quality"], 0.93)
        self.assertLess(out["unstable"]["oee"], out["perfect"]["oee"] - 0.15)

    def test_unstable_raises_consistency_warnings_but_perfect_does_not(self):
        cfg = demo_config()
        perfect = run_scenario("VM-ASSY-01", PLAN, "perfect", DAY_SHIFT, DAY, cfg, seed=5)["consistency"]
        unstable = run_scenario("VM-ASSY-01", PLAN, "unstable", DAY_SHIFT, DAY, cfg, seed=5)["consistency"]
        self.assertEqual(perfect["signals"], [])
        kinds = {s["kind"] for s in unstable["signals"]}
        self.assertTrue({"HIGH_CYCLE_VARIATION", "RECURRING_DOWNTIME_REASON"} <= kinds)

    def test_full_workflow_incomplete_shift(self):
        # Start the virtual machine, stop observing at 11:00: OEE covers 08:00-11:00 only.
        r = run_scenario("VM-ASSY-02", [("MFG-WO-DEMO-3", "FG-CSW-01")], "perfect", DAY_SHIFT, DAY,
                         demo_config(), until=datetime(2026, 12, 1, 11, 0))
        o = r["oee"]
        self.assertEqual(o["calculated_until"], "2026-12-01T11:00:00")
        self.assertEqual(o["planned_production_time_s"], 3 * 3600 - 900)   # tea break 10:00-10:15
        flags = {i["code"] for i in o["issues"]}
        self.assertIn("INCOMPLETE_RUN", flags)
        self.assertGreater(o["oee"], 0.98)

    def test_all_three_products_have_assumed_standards(self):
        stds = demo_config().cycle_standards
        self.assertEqual({s.item_code for s in stds}, {"FG-DRL-01", "FG-RHD-01", "FG-CSW-01"})
        self.assertTrue(all(s.is_assumption for s in stds))
        self.assertGreater(len({s.ideal_cycle_time_s for s in stds}), 3)   # not one time for everything


if __name__ == "__main__":
    unittest.main()
