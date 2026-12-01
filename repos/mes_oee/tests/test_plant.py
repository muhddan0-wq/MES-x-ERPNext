"""ERPNext rows -> engine -> per-workstation / plant figures, against hand-calculated values.

Base day 2026-12-01, workstation P1-DRL-01:
    working hours 08:00-10:00, 10:15-12:30, 13:00-16:30 -> window 08:00-16:30 = 30 600 s
    breaks (gaps) 10:00-10:15 + 12:30-13:00              =  2 700 s
    planned production time (PPT)                       = 27 900 s
    JC-1 FG-DRL-01 08:00-10:00 100 good, 10:15-12:00 80 good, process loss 5
    JC-2 FG-DRL-01 13:30-16:30 150 good
    Downtime Entry 13:00-13:30 "Machine malfunction"
    running = 7 200 + 6 300 + 10 800                    = 24 300 s
    ideal cycle time 60 s (OEE Cycle Standard); units 335 (330 good)
    A = 24 300 / 27 900, P = 335 x 60 / 24 300, Q = 330 / 335
"""

import os
import sys
import unittest
from datetime import date, datetime, time, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from mes_oee.plant import IDLE_REASON, SRC_BOM, SRC_STANDARD, compute_oee, pareto, shift_for_day  # noqa: E402

D = date(2026, 12, 1)


def dt(h, m=0, day=D):
    return datetime.combine(day, time(h, m))


def td(h, m=0):
    return timedelta(hours=h, minutes=m)        # frappe returns Time columns as timedelta


HOURS = [{"parent": "P1-DRL-01", "start_time": td(8), "end_time": td(10), "enabled": 1},
         {"parent": "P1-DRL-01", "start_time": td(10, 15), "end_time": td(12, 30), "enabled": 1},
         {"parent": "P1-DRL-01", "start_time": td(13), "end_time": td(16, 30), "enabled": 1}]


def log(jc, ws, item, start, end, qty, loss=0, log_name=None, time_required=0, for_quantity=0):
    return {"job_card": jc, "workstation": ws, "item_code": item, "work_order": "WO-" + jc,
            "time_required": time_required, "for_quantity": for_quantity, "process_loss_qty": loss,
            "log": log_name or f"{jc}-{start:%H%M}", "from_time": start, "to_time": end, "completed_qty": qty}


def base_inputs(**over):
    data = dict(
        from_date=D, to_date=D, as_of=dt(18),
        workstations=[{"name": "P1-DRL-01", "holiday_list": None}],
        working_hours=list(HOURS), holidays={},
        logs=[log("JC-1", "P1-DRL-01", "FG-DRL-01", dt(8), dt(10), 100, loss=5),
              log("JC-1", "P1-DRL-01", "FG-DRL-01", dt(10, 15), dt(12), 80, loss=5),
              log("JC-2", "P1-DRL-01", "FG-DRL-01", dt(13, 30), dt(16, 30), 150)],
        downtime=[{"name": "DT-1", "workstation": "P1-DRL-01", "from_time": dt(13), "to_time": dt(13, 30),
                   "stop_reason": "Machine malfunction"}],
        settings={},
        standards=[{"workstation": "P1-DRL-01", "item_code": "FG-DRL-01", "ideal_cycle_time_s": 60,
                    "effective_from": date(2026, 1, 1), "effective_to": None, "is_assumption": 0}],
        rules=[])
    data.update(over)
    return data


def codes(issues):
    return {i["code"] for i in issues}


class ShiftTest(unittest.TestCase):
    def test_gaps_between_working_hours_are_breaks(self):
        s = shift_for_day(D, HOURS, None)
        self.assertEqual((s.start, s.end), (dt(8), dt(16, 30)))
        self.assertEqual([(b[0], b[1]) for b in s.breaks], [(dt(10), dt(10, 15)), (dt(12, 30), dt(13))])

    def test_night_shift_and_string_times(self):
        s = shift_for_day(D, [{"start_time": "22:00:00", "end_time": "06:00:00"}], None)
        self.assertEqual((s.start, s.end), (dt(22), dt(6, day=D + timedelta(days=1))))

    def test_disabled_rows_ignored_and_default_used(self):
        rows = [{"start_time": td(8), "end_time": td(9), "enabled": 0}]
        self.assertIsNone(shift_for_day(D, rows, None))
        s = shift_for_day(D, rows, (time(7), time(15)))
        self.assertEqual((s.start, s.end, s.source), (dt(7), dt(15), "OEE Settings default shift"))


class PlantTest(unittest.TestCase):
    def test_single_workstation_hand_calculated(self):
        out = compute_oee(**base_inputs())
        st = out["stations"][0]
        self.assertEqual(st["planned_production_time_s"], 27900)
        self.assertEqual(st["planned_break_s"], 2700)
        self.assertEqual(st["operating_time_s"], 24300)
        self.assertEqual((st["total_units"], st["good_units"], st["rejected_units"]), (335, 330, 5))
        self.assertAlmostEqual(st["availability"], 24300 / 27900)
        self.assertAlmostEqual(st["performance"], 335 * 60 / 24300)
        self.assertAlmostEqual(st["quality"], 330 / 335)
        self.assertAlmostEqual(st["oee"], (24300 / 27900) * (335 * 60 / 24300) * (330 / 335))
        # OEE = fully productive time / PPT
        self.assertAlmostEqual(st["oee"], 330 * 60 / 27900)
        self.assertEqual(st["loss_by_reason_s"], {IDLE_REASON: 1800, "Machine malfunction": 1800})
        self.assertEqual(st["items"]["FG-DRL-01"]["standard_source"], SRC_STANDARD)
        # one station: plant == station
        for k in ("availability", "performance", "quality", "oee"):
            self.assertAlmostEqual(out["plant"][k], st[k])
        self.assertEqual(out["downtime_pareto"][-1]["cum_pct"], 100.0)

    def test_second_station_bom_fallback_and_plant_sums(self):
        inp = base_inputs()
        inp["workstations"].append({"name": "P1-RHD-01", "holiday_list": None})
        inp["settings"] = {"default_shift_start": td(8), "default_shift_end": td(16)}
        inp["logs"].append(log("JC-3", "P1-RHD-01", "FG-RHD-01", dt(8), dt(12), 100,
                               time_required=100, for_quantity=50))      # 120 s per unit
        out = compute_oee(**inp)
        rhd = next(s for s in out["stations"] if s["workstation"] == "P1-RHD-01")
        self.assertEqual(rhd["planned_production_time_s"], 28800)
        self.assertAlmostEqual(rhd["availability"], 0.5)
        self.assertAlmostEqual(rhd["performance"], 100 * 120 / 14400)
        self.assertEqual(rhd["items"]["FG-RHD-01"]["standard_source"], SRC_BOM)
        p = out["plant"]
        self.assertAlmostEqual(p["availability"], (24300 + 14400) / (27900 + 28800))
        self.assertAlmostEqual(p["performance"], (335 * 60 + 100 * 120) / (24300 + 14400))
        self.assertAlmostEqual(p["quality"], 430 / 435)
        self.assertEqual(p["performance_excluded"], [])

    def test_missing_standard_is_not_invented(self):
        inp = base_inputs(settings={"default_shift_start": "08:00", "default_shift_end": "16:00",
                                    "use_bom_operation_time": 0})
        inp["workstations"].append({"name": "P1-RHD-01"})
        inp["logs"].append(log("JC-3", "P1-RHD-01", "FG-RHD-01", dt(8), dt(12), 100,
                               time_required=100, for_quantity=50))
        out = compute_oee(**inp)
        rhd = next(s for s in out["stations"] if s["workstation"] == "P1-RHD-01")
        self.assertIsNone(rhd["performance"])
        self.assertIsNone(rhd["oee"])
        self.assertIn("MISSING_IDEAL_CYCLE_TIME", codes(rhd["issues"]))
        p = out["plant"]
        self.assertEqual(p["performance_excluded"], ["P1-RHD-01"])
        self.assertIn("PERFORMANCE_PARTIAL", codes(p["issues"]))
        self.assertAlmostEqual(p["performance"], 335 * 60 / 24300)     # DRL only
        self.assertEqual(p["performance_operating_time_s"], 24300)
        self.assertAlmostEqual(p["availability"], (24300 + 14400) / (27900 + 28800))  # all stations

    def test_planned_downtime_entry_overrides_idle(self):
        dte = {"name": "DT-2", "workstation": "P1-DRL-01", "from_time": dt(12), "to_time": dt(12, 30),
               "stop_reason": "No Work Scheduled"}
        out = compute_oee(**base_inputs(downtime=base_inputs()["downtime"] + [dte],
                                        rules=[{"reason": "no work scheduled", "planned": 1}]))
        st = out["stations"][0]
        self.assertEqual(st["planned_downtime_s"], 1800)
        self.assertEqual(st["planned_production_time_s"], 27900 - 1800)
        self.assertAlmostEqual(st["availability"], 24300 / 26100)
        self.assertEqual(st["loss_by_reason_s"], {"Machine malfunction": 1800})

    def test_parallel_job_cards_count_running_once(self):
        inp = base_inputs(downtime=[])
        inp["logs"] = [log("JC-1", "P1-DRL-01", "FG-DRL-01", dt(8), dt(10), 60),
                       log("JC-2", "P1-DRL-01", "FG-DRL-01", dt(9), dt(10), 30)]
        st = compute_oee(**inp)["stations"][0]
        self.assertEqual(st["operating_time_s"], 7200)
        self.assertEqual(st["total_units"], 90)
        self.assertIn("PARALLEL_JOB_CARDS", codes(st["issues"]))

    def test_open_log_in_progress_shift(self):
        inp = base_inputs(as_of=dt(11), downtime=[])
        inp["logs"] = [log("JC-1", "P1-DRL-01", "FG-DRL-01", dt(8), dt(10), 100),
                       log("JC-1", "P1-DRL-01", "FG-DRL-01", dt(10, 15), None, 0)]
        st = compute_oee(**inp)["stations"][0]
        # window cut at 11:00: 3h - 15 min break = 9 900 s planned; running 7 200 + 2 700
        self.assertEqual(st["planned_production_time_s"], 9900)
        self.assertEqual(st["operating_time_s"], 9900)
        self.assertTrue({"OPEN_TIME_LOG", "PARTIAL_WINDOW"} <= codes(st["issues"]))

    def test_units_spread_across_window_boundary(self):
        # 10 units over 16:00-17:00 on a shift ending 16:30: half belong to the shift
        inp = base_inputs(downtime=[])
        inp["logs"] = [log("JC-1", "P1-DRL-01", "FG-DRL-01", dt(16), dt(17), 10)]
        st = compute_oee(**inp)["stations"][0]
        self.assertEqual(st["total_units"], 5)
        self.assertEqual(st["operating_time_s"], 1800)

    def test_multi_day_ratios_from_sums_and_holiday_skipped(self):
        d2, d3 = D + timedelta(days=1), D + timedelta(days=2)
        inp = base_inputs(to_date=d3, as_of=datetime(2026, 12, 4, 8), downtime=[],
                          holidays={"HL": {d3}})
        inp["workstations"] = [{"name": "P1-DRL-01", "holiday_list": "HL"}]
        inp["logs"] = [log("JC-1", "P1-DRL-01", "FG-DRL-01", dt(8), dt(16, 30), 300),
                       log("JC-2", "P1-DRL-01", "FG-DRL-01", dt(8, day=d2), dt(10, day=d2), 100)]
        st = compute_oee(**inp)["stations"][0]
        # day 1 runs through both breaks: 30 600 s of logged time, 27 900 s of it inside PPT
        self.assertEqual(st["planned_production_time_s"], 2 * 27900)
        self.assertEqual(st["operating_time_s"], 27900 + 7200)
        self.assertAlmostEqual(st["availability"], (27900 + 7200) / 55800)
        self.assertNotIn("WORK_ON_HOLIDAY", codes(st["issues"]))

    def test_holiday_with_activity_is_calculated_and_flagged(self):
        inp = base_inputs(holidays={"HL": {D}}, downtime=[])
        inp["workstations"] = [{"name": "P1-DRL-01", "holiday_list": "HL"}]
        st = compute_oee(**inp)["stations"][0]
        self.assertIn("WORK_ON_HOLIDAY", codes(st["issues"]))
        self.assertEqual(st["planned_production_time_s"], 27900)

    def test_future_shift_and_idle_workstations(self):
        inp = base_inputs(as_of=dt(7), logs=[], downtime=[])
        self.assertEqual(compute_oee(**inp)["stations"], [])        # shift not started yet
        inp = base_inputs(logs=[], downtime=[])
        st = compute_oee(**inp)["stations"][0]                      # working hours, nothing logged
        self.assertEqual(st["availability"], 0)
        self.assertIsNone(st["quality"])
        self.assertEqual(st["loss_by_reason_s"], {IDLE_REASON: 27900})

    def test_job_card_without_workstation_reported(self):
        inp = base_inputs()
        inp["logs"].append(log("JC-9", None, "FG-DRL-01", dt(8), dt(9), 10))
        out = compute_oee(**inp)
        self.assertIn("JOB_CARD_WITHOUT_WORKSTATION", codes(out["plant"]["issues"]))
        self.assertEqual(out["stations"][0]["total_units"], 335)

    def test_fractional_qty_flagged(self):
        inp = base_inputs(downtime=[])
        inp["logs"] = [log("JC-1", "P1-DRL-01", "FG-DRL-01", dt(8), dt(9), 10.4)]
        st = compute_oee(**inp)["stations"][0]
        self.assertEqual(st["total_units"], 10)
        self.assertIn("FRACTIONAL_QTY", codes(st["issues"]))

    def test_include_days(self):
        out = compute_oee(**base_inputs(include_days=True))
        day = out["stations"][0]["days"][0]
        self.assertEqual(day["date"], "2026-12-01")
        self.assertEqual(day["shift_source"], "Workstation Working Hours")
        self.assertTrue(day["segments"])

    def test_pareto_groups_tail(self):
        rows = pareto({str(i): 60.0 * (10 - i) for i in range(8)}, top=4)
        self.assertEqual([r["label"] for r in rows], ["0", "1", "2", "Other"])
        self.assertEqual(rows[-1]["cum_pct"], 100.0)
        self.assertEqual(rows[0]["value"], 10.0)


if __name__ == "__main__":
    unittest.main()
