"""The read-only board figures (mes_oee.board, api.get_oee_board, the mes_oee_board bridge).

Uses the hand-calculated day of test_plant.py (P1-DRL-01, 2026-12-01). The day figure must equal
compute_oee; the per-hour points are the engine on each hour, checked here by hand:
    08:00-09:00  running 3600 s, units at 72 s spacing (100 in 08:00-10:00) -> 50 units
    13:00-14:00  Downtime Entry 13:00-13:30 (unplanned) then running 30 min -> A 0.5
    17:00        after shift end (16:30) -> no point
"""

import os
import sys
import types
import unittest
from datetime import date, datetime, time, timedelta
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

from mes_oee.board import compute_board, current_state, hour_buckets  # noqa: E402
from mes_oee.plant import compute_oee  # noqa: E402
from test_plant import D, base_inputs, dt, log  # noqa: E402


class HourBucketTest(unittest.TestCase):
    def test_clock_hours_clipped_to_shift_and_as_of(self):
        b = hour_buckets(dt(8, 30), dt(11, 15), dt(10, 5))
        self.assertEqual(b, [(dt(8, 30), dt(9)), (dt(9), dt(10)), (dt(10), dt(11))])
        self.assertEqual(hour_buckets(dt(8), dt(9), dt(7)), [])


class BoardTest(unittest.TestCase):
    def test_window_figures_equal_compute_oee(self):
        board = compute_board(**base_inputs())
        ref = compute_oee(**base_inputs())
        for k in ("availability", "performance", "quality", "oee", "planned_production_time_s", "good_units"):
            self.assertEqual(board["plant"][k], ref["plant"][k])
            self.assertEqual(board["stations"][0][k], ref["stations"][0][k])
        self.assertNotIn("days", board["stations"][0])          # day timelines are not sent to the board
        self.assertEqual(board["bucket"], "hour")

    def test_hour_series_by_hand(self):
        st = compute_board(**base_inputs())["stations"][0]
        pts = {p["label"]: p for p in st["series"]}
        self.assertEqual(list(pts), ["08:00", "09:00", "10:00", "11:00", "12:00", "13:00", "14:00", "15:00", "16:00"])
        h8 = pts["08:00"]
        self.assertEqual((h8["planned_production_time_s"], h8["operating_time_s"]), (3600, 3600))
        self.assertEqual(h8["total_units"], 50)
        self.assertAlmostEqual(h8["performance"], 50 * 60 / 3600)
        h10 = pts["10:00"]                                        # break 10:00-10:15
        self.assertEqual(h10["planned_production_time_s"], 2700)
        h13 = pts["13:00"]
        self.assertAlmostEqual(h13["availability"], 0.5)
        self.assertEqual(pts["16:00"]["end"], "2026-12-01 16:30:00")
        # without a planned allowance crossing an hour, the hours add up to the day
        day = compute_oee(**base_inputs())["stations"][0]
        for k in ("planned_production_time_s", "operating_time_s", "good_units"):
            self.assertAlmostEqual(sum(p[k] for p in st["series"]), day[k])

    def test_plant_series_sums_stations(self):
        inp = base_inputs()
        inp["workstations"].append({"name": "P1-RHD-01", "holiday_list": None})
        inp["working_hours"] += [dict(h, parent="P1-RHD-01") for h in inp["working_hours"]]
        inp["logs"].append(log("JC-9", "P1-RHD-01", "FG-RHD-01", dt(8), dt(9), 10))
        b = compute_board(**inp)
        h8 = b["plant"]["series"][0]
        self.assertEqual(h8["label"], "08:00")
        self.assertEqual(h8["planned_production_time_s"], 7200)
        self.assertEqual(h8["operating_time_s"], 7200)
        # RHD has no ideal cycle time: plant performance uses DRL only, as plant_summary does
        self.assertAlmostEqual(h8["performance"], 50 * 60 / 3600)

    def test_day_series_for_longer_window(self):
        inp = base_inputs(from_date=D - timedelta(days=1), to_date=D)
        b = compute_board(**inp)
        self.assertEqual(b["bucket"], "day")
        st = b["stations"][0]
        self.assertEqual([p["label"] for p in st["series"]], ["2026-11-30", "2026-12-01"])
        self.assertEqual(st["series"][0]["total_units"], 0)
        self.assertEqual(st["series"][1]["good_units"], 330)

    def test_current_state(self):
        inp = base_inputs()
        jobs = {"JC-2": {"work_order": "WO-JC-2", "operation": "Drilling", "for_quantity": 200,
                         "total_completed_qty": 150}}
        st = compute_board(jobs=jobs, **inp)["stations"][0]["current"]
        self.assertEqual((st["state"], st["since"]), ("idle", "2026-12-01 16:30:00"))
        self.assertEqual(st["seconds"], 5400)
        self.assertEqual(st["job"]["operation"], "Drilling")
        # an open log -> running since its start
        logs = inp["logs"][:2] + [log("JC-2", "P1-DRL-01", "FG-DRL-01", dt(13, 30), None, 0)]
        cur = current_state("P1-DRL-01", logs, [], dt(14), jobs)
        self.assertEqual((cur["state"], cur["since"], cur["seconds"]), ("running", "2026-12-01 13:30:00", 1800))
        # a Downtime Entry that has not ended at as_of -> stopped for its reason
        down = [{"name": "DT-1", "workstation": "P1-DRL-01", "from_time": dt(13), "to_time": dt(13, 30),
                 "stop_reason": "Machine malfunction"}]
        cur = current_state("P1-DRL-01", inp["logs"][:2], down, dt(13, 10), jobs)
        self.assertEqual((cur["state"], cur["reason"], cur["seconds"]), ("stopped", "Machine malfunction", 600))
        # after it ended, with no later log -> idle after that reason
        cur = current_state("P1-DRL-01", inp["logs"][:2], down, dt(13, 40), jobs)
        self.assertEqual((cur["state"], cur["after"], cur["since"]), ("idle", "Machine malfunction", "2026-12-01 13:30:00"))
        # records after as_of (e.g. a simulated clock ahead of real time) are not known yet
        self.assertEqual(current_state("P1-DRL-01", inp["logs"], [], dt(7), jobs)["state"], "no_data")


class BoardAPITest(unittest.TestCase):
    def setUp(self):
        import test_api
        self.frappe, utils = test_api.make_frappe()
        self.frappe.all_rows["Job Card"] = [{"name": "JC-1", "work_order": "WO-1", "operation": "Drilling",
                                            "for_quantity": 200, "total_completed_qty": 198, "status": "Completed"}]
        self.patch = mock.patch.dict(sys.modules, {"frappe": self.frappe, "frappe.utils": utils})
        self.patch.start()
        sys.modules.pop("mes_oee.api", None)
        import mes_oee.api as api
        self.api = api

    def tearDown(self):
        self.patch.stop()
        sys.modules.pop("mes_oee.api", None)

    def test_board_endpoint(self):
        board = self.api.get_oee_board(days=1, operator="x@y")
        ref = self.api.get_oee(days=1)
        self.assertEqual(board["plant"]["oee"], ref["plant"]["oee"])
        st = board["stations"][0]
        self.assertEqual(st["current"]["job"]["operation"], "Drilling")
        self.assertEqual(st["series"][0]["label"], "08:00")
        self.assertEqual(board["engine_version"], self.api.__version__)
        self.assertIn(("Job Card", {"name": ["in", ["JC-1"]]}), self.frappe.get_all_calls)
        self.frappe.denied.add("Downtime Entry")
        with self.assertRaises(Exception):
            self.api.get_oee_board()


class BoardScriptTest(unittest.TestCase):
    def test_bridge_forwards_to_board(self):
        with open(os.path.join(ROOT, "mes_oee", "server_scripts", "mes_oee_board.py")) as fh:
            src = fh.read()
        self.assertTrue(src.startswith("# managed by mes_oee"))
        self.assertNotIn("import", src.replace("# ", ""))
        calls = []
        fr = types.SimpleNamespace(form_dict={"from_date": "2026-12-01", "workstations": '["P1-DRL-01"]'},
                                   response={}, call=lambda m, **kw: calls.append((m, kw)) or {"plant": {}})
        exec(compile(src, "mes_oee_board", "exec"), {"frappe": fr})
        self.assertEqual(calls, [("mes_oee.api.get_oee_board", {"from_date": "2026-12-01", "to_date": None,
                                                                "days": None, "workstations": '["P1-DRL-01"]'})])

    def test_install_manages_both_bridges(self):
        import test_api
        fr, utils = test_api.make_frappe()
        docs = []

        def get_doc(arg, name=None):
            d = types.SimpleNamespace(**arg)
            d.insert = mock.Mock()
            docs.append(d)
            return d

        fr.get_doc = get_doc
        with mock.patch.dict(sys.modules, {"frappe": fr, "frappe.utils": utils}), mock.patch("builtins.print"):
            sys.modules.pop("mes_oee.install", None)
            import mes_oee.install as install
            msgs = install.ensure_scripts()
            sys.modules.pop("mes_oee.install", None)
        self.assertEqual([d.api_method for d in docs], ["mes_oee_dashboard", "mes_oee_board"])
        self.assertTrue(all("created" in m for m in msgs))


if __name__ == "__main__":
    unittest.main()
