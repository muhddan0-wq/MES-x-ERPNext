"""Whitelisted API, install hook and the mes_oee_dashboard Server Script, with frappe mocked.

A small fake ``frappe`` module is put in ``sys.modules`` before ``mes_oee.api`` is imported. Its
``db.sql`` answers by table name with the rows a site would return, so these tests check the
wiring (arguments, permissions, queries, response shape), while test_plant.py checks the maths.
"""

import os
import sys
import types
import unittest
from datetime import date, datetime, timedelta
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

NOW = datetime(2026, 12, 1, 18, 0, 0)


class Throw(Exception):
    pass


class FakeDB:
    def __init__(self):
        self.queries = []
        self.columns = {("Workstation Working Hour", "enabled")}
        self.rows = {
            "tabWorkstation Working Hour": [
                {"parent": "P1-DRL-01", "start_time": timedelta(hours=8), "end_time": timedelta(hours=12), "enabled": 1},
                {"parent": "P1-DRL-01", "start_time": timedelta(hours=13), "end_time": timedelta(hours=17), "enabled": 1}],
            "tabHoliday": [],
            "tabJob Card Time Log": [
                {"job_card": "JC-1", "workstation": "P1-DRL-01", "item_code": "FG-DRL-01", "work_order": "WO-1",
                 "time_required": 0, "for_quantity": 0, "process_loss_qty": 2, "log": "L1",
                 "from_time": datetime(2026, 12, 1, 8), "to_time": datetime(2026, 12, 1, 12), "completed_qty": 198}],
            "tabDowntime Entry": [],
            # F0: rejects come from confirmed defect reports on the product (2 scrapped). The material defect, the
            # unconfirmed one and the Use As Is one are not rejects.
            "tabMES Defect Report": [
                {"name": "D1", "job_card": "JC-1", "item_code": "FG-DRL-01", "qty_affected": 2, "status": "Accepted",
                 "disposition": "Scrap"},
                {"name": "D2", "job_card": "JC-1", "item_code": "RM-STEEL", "qty_affected": 5, "status": "Accepted",
                 "disposition": "Scrap"},
                {"name": "D3", "job_card": "JC-1", "item_code": "FG-DRL-01", "qty_affected": 3, "status": "Reported",
                 "disposition": ""},
                {"name": "D4", "job_card": "JC-1", "item_code": "FG-DRL-01", "qty_affected": 4, "status": "Resolved",
                 "disposition": "Use As Is"}],
        }
        self.doctypes = {"OEE Settings", "MES Defect Report"}
        self.values = {}

    def sql(self, query, values=None, as_dict=False):
        self.queries.append((query, values))
        for table, rows in self.rows.items():
            if f"`{table}`" in query:
                return [dict(r) for r in rows]
        raise AssertionError("unexpected query " + query)

    def has_column(self, doctype, column):
        return (doctype, column) in self.columns

    def exists(self, doctype, name=None):
        return doctype == "DocType" and name in self.doctypes

    def get_value(self, doctype, filters, *a, **k):
        return self.values.get(doctype)

    def commit(self):
        pass


def make_frappe():
    fr = types.ModuleType("frappe")
    utils = types.ModuleType("frappe.utils")
    utils.cint = lambda v: int(float(v or 0))
    utils.getdate = lambda v=None: v.date() if isinstance(v, datetime) else (
        v if isinstance(v, date) else date.fromisoformat(str(v)[:10]))
    utils.now_datetime = lambda: NOW
    fr.utils = utils
    fr.db = FakeDB()
    fr.whitelisted = []
    fr.whitelist = lambda *a, **k: (lambda fn: fr.whitelisted.append(fn) or fn)
    fr.permission_checks = []
    fr.denied = set()

    def has_permission(doctype, ptype="read", throw=False):
        fr.permission_checks.append((doctype, ptype))
        if doctype in fr.denied:
            if throw:
                raise Throw(f"No permission for {doctype}")
            return False
        return True

    fr.has_permission = has_permission

    def throw(msg, *a, **k):
        raise Throw(msg)

    fr.throw = throw
    fr.all_rows = {
        "Workstation": [{"name": "P1-DRL-01", "holiday_list": None}],
        "OEE Cycle Standard": [{"workstation": "P1-DRL-01", "item_code": "FG-DRL-01", "ideal_cycle_time_s": 60,
                                "effective_from": date(2026, 1, 1), "effective_to": None, "is_assumption": 0,
                                "note": ""}],
        "OEE Downtime Rule": [],
    }
    fr.get_all_calls = []

    def get_all(doctype, filters=None, fields=None, **k):
        fr.get_all_calls.append((doctype, filters))
        return [dict(r) for r in fr.all_rows[doctype]]

    fr.get_all = get_all
    settings = types.SimpleNamespace(default_shift_start=None, default_shift_end=None, use_bom_operation_time=1,
                                     unknown_time_is_loss=1, target_oee=80, target_availability=None,
                                     target_performance=None, target_quality=None)
    settings.get = lambda k: getattr(settings, k, None)
    fr.get_cached_doc = lambda dt: settings
    fr.log_error = mock.Mock()
    fr.hooks = {}
    fr.get_hooks = lambda name=None, *a, **k: list(fr.hooks.get(name, []))
    fr.attrs = {}
    fr.get_attr = lambda path: fr.attrs[path]
    fr.settings = settings
    return fr, utils


class APITest(unittest.TestCase):
    def setUp(self):
        self.frappe, utils = make_frappe()
        self.patch = mock.patch.dict(sys.modules, {"frappe": self.frappe, "frappe.utils": utils})
        self.patch.start()
        for m in ("mes_oee.api", "mes_oee.install"):
            sys.modules.pop(m, None)
        import mes_oee.api as api
        self.api = api

    def tearDown(self):
        self.patch.stop()
        for m in ("mes_oee.api", "mes_oee.install"):
            sys.modules.pop(m, None)

    def test_endpoints_are_whitelisted(self):
        self.assertEqual({f.__name__ for f in self.frappe.whitelisted}, {"get_oee", "get_workstation_oee", "get_oee_board"})

    def test_get_oee_today(self):
        out = self.api.get_oee(days=1, operator="tester@demo.local")     # extra widget key ignored
        self.assertEqual(out["window"], {"from_date": "2026-12-01", "to_date": "2026-12-01",
                                         "as_of": "2026-12-01 18:00:00"})
        st = out["stations"][0]
        # 08:00-17:00 with a 12:00-13:00 gap: PPT 8 h; ran 4 h; 200 units at 60 s, 198 good
        self.assertEqual(st["planned_production_time_s"], 8 * 3600)
        self.assertAlmostEqual(out["plant"]["availability"], 0.5)
        self.assertAlmostEqual(out["plant"]["performance"], 200 * 60 / (4 * 3600))
        self.assertAlmostEqual(out["plant"]["quality"], 198 / 200)
        self.assertAlmostEqual(out["plant"]["oee"], 198 * 60 / (8 * 3600))
        self.assertEqual(out["targets"]["oee"], 0.80)                  # from OEE Settings (percent)
        self.assertEqual(out["targets"]["quality"], 0.99)              # unset -> engine default
        self.assertEqual(set(out["definitions"]), {"availability", "performance", "quality", "oee"})
        self.assertTrue(out["engine_version"])
        self.assertEqual(out["downtime_pareto"][0]["label"], "No job card running")
        self.assertEqual({d for d, _ in self.frappe.permission_checks}, {"Workstation", "Job Card", "Downtime Entry"})

    def test_quality_from_defect_reports(self):
        # JC-1 process loss is 2 in the fake; set it to 7 to prove the defect source ignores it
        self.frappe.db.rows["tabJob Card Time Log"][0]["process_loss_qty"] = 7
        out = self.api.get_oee(days=1)
        self.assertEqual(out["reject_source"], "MES Defect Report")
        self.assertEqual(out["plant"]["rejected_units"], 2)
        self.assertAlmostEqual(out["plant"]["quality"], 198 / 200)
        self.assertIn("MES Defect Report", out["definitions"]["quality"])
        q, v = next(x for x in self.frappe.db.queries if "MES Defect Report" in x[0])
        self.assertEqual(v["jcs"], ("JC-1",))

    def test_quality_from_process_loss_setting(self):
        self.frappe.settings.reject_source = "Job Card process loss"
        self.frappe.db.rows["tabJob Card Time Log"][0]["process_loss_qty"] = 7
        out = self.api.get_oee(days=1)
        self.assertEqual(out["reject_source"], "Job Card process loss")
        self.assertAlmostEqual(out["plant"]["quality"], 198 / 205)
        self.assertFalse(any("MES Defect Report" in q for q, _ in self.frappe.db.queries))

    def test_quality_falls_back_without_mes_schema(self):
        self.frappe.db.doctypes.discard("MES Defect Report")
        out = self.api.get_oee(days=1)
        self.assertEqual(out["reject_source"], "Job Card process loss")
        self.assertAlmostEqual(out["plant"]["quality"], 198 / 200)

    def test_real_clock_without_clock_hook(self):
        self.assertEqual(self.api._now(), NOW)

    def test_clock_hook_supplies_the_window_clock(self):
        sim = datetime(2026, 12, 5, 10, 30, 15, 999)
        self.frappe.hooks["mes_oee_clock"] = ["simapp.clock.now"]
        self.frappe.attrs["simapp.clock.now"] = lambda: sim
        self.assertEqual(self.api._now(), sim.replace(microsecond=0))
        self.assertEqual(self.api.get_oee(days=1)["window"]["to_date"], "2026-12-05")

    def test_clock_hook_none_or_failing_falls_back(self):
        self.frappe.hooks["mes_oee_clock"] = ["a.none", "b.boom"]
        self.frappe.attrs["a.none"] = lambda: None
        self.frappe.attrs["b.boom"] = mock.Mock(side_effect=RuntimeError("no session"))
        self.assertEqual(self.api._now(), NOW)

    def test_engine_does_not_name_the_simulator(self):
        with open(os.path.join(ROOT, "mes_oee", "api.py"), encoding="utf-8") as fh:
            self.assertNotIn("erpsim", fh.read())

    def test_days_window_and_explicit_dates(self):
        out = self.api.get_oee(days="7")
        self.assertEqual((out["window"]["from_date"], out["window"]["to_date"]), ("2026-11-25", "2026-12-01"))
        out = self.api.get_oee(from_date="2026-11-30", to_date="2026-12-01")
        self.assertEqual(out["window"]["from_date"], "2026-11-30")
        # time-log query is widened by a day each side so night shifts and earlier open logs are seen
        q, v = next(x for x in self.frappe.db.queries[::-1] if "Job Card Time Log" in x[0])
        self.assertEqual(v["lo"], datetime(2026, 11, 29))
        self.assertEqual(v["hi"], datetime(2026, 12, 3))
        self.assertIn("jc.docstatus < 2", q)

    def test_bad_windows_rejected(self):
        with self.assertRaises(Throw):
            self.api.get_oee(from_date="2026-12-02", to_date="2026-12-01")
        with self.assertRaises(Throw):
            self.api.get_oee(days=40)

    def test_permission_denied(self):
        self.frappe.denied.add("Job Card")
        with self.assertRaises(Throw):
            self.api.get_oee()
        self.assertEqual(self.frappe.db.queries, [])

    def test_workstation_filter_forms(self):
        for value in ('["P1-DRL-01"]', "P1-DRL-01, ", ["P1-DRL-01"]):
            self.frappe.db.queries.clear()
            self.api.get_oee(workstations=value)
            q, v = next(x for x in self.frappe.db.queries if "Job Card Time Log" in x[0])
            self.assertIn("jc.workstation in %(names)s", q)
            self.assertEqual(v["names"], ("P1-DRL-01",))
        self.api.get_oee()
        q, _ = next(x for x in self.frappe.db.queries[::-1] if "Job Card Time Log" in x[0])
        self.assertNotIn("jc.workstation in", q)

    def test_working_hour_enabled_column_optional(self):
        self.frappe.db.columns.clear()
        self.api.get_oee()
        q, _ = next(x for x in self.frappe.db.queries if "Workstation Working Hour" in x[0])
        self.assertNotIn("enabled", q)

    def test_get_workstation_oee_has_days(self):
        out = self.api.get_workstation_oee("P1-DRL-01", days=1)
        self.assertEqual(out["station"]["workstation"], "P1-DRL-01")
        self.assertEqual(out["station"]["days"][0]["date"], "2026-12-01")
        with self.assertRaises(Throw):
            self.api.get_workstation_oee("")


class InstallTest(unittest.TestCase):
    def setUp(self):
        self.frappe, utils = make_frappe()
        self.patch = mock.patch.dict(sys.modules, {"frappe": self.frappe, "frappe.utils": utils})
        self.patch.start()
        sys.modules.pop("mes_oee.install", None)
        import mes_oee.install as install
        self.install = install
        self.quiet = mock.patch("builtins.print")
        self.quiet.start()
        self.docs = []

        def get_doc(arg, name=None):
            if isinstance(arg, dict):
                d = types.SimpleNamespace(**arg)
                d.insert = mock.Mock()
                self.docs.append(d)
                return d
            return self.existing

        self.frappe.get_doc = get_doc

    def tearDown(self):
        self.quiet.stop()
        self.patch.stop()
        sys.modules.pop("mes_oee.install", None)

    def test_creates_wrapper(self):
        msg = self.install.ensure_dashboard_script()
        self.assertIn("created", msg)
        d = self.docs[0]
        self.assertEqual((d.doctype, d.script_type, d.api_method, d.allow_guest), ("Server Script", "API",
                                                                                    "mes_oee_dashboard", 0))
        self.assertTrue(d.script.startswith(self.install.MARKER))
        d.insert.assert_called_once_with(ignore_permissions=True, set_name="mes_oee_dashboard")

    def test_updates_managed_and_keeps_local_edits(self):
        self.frappe.db.values["Server Script"] = "mes_oee_dashboard"
        self.existing = types.SimpleNamespace(script=self.install.MARKER + "\nold", disabled=1, save=mock.Mock())
        self.assertIn("updated", self.install.ensure_dashboard_script())
        self.assertEqual(self.existing.script, self.install.script_source())
        self.assertIn("up to date", self.install.ensure_dashboard_script())
        self.existing = types.SimpleNamespace(script="# my version", disabled=0, save=mock.Mock())
        self.assertIn("local edits", self.install.ensure_dashboard_script())
        self.existing.save.assert_not_called()

    def test_failure_is_logged_not_raised(self):
        self.frappe.db.get_value = mock.Mock(side_effect=RuntimeError("server scripts disabled"))
        self.assertIn("could not create", self.install.ensure_dashboard_script())
        self.frappe.log_error.assert_called_once()


class ServerScriptTest(unittest.TestCase):
    """Runs the Server Script body the way the Frappe sandbox does: a script with ``frappe`` in scope."""

    def test_forwards_to_get_oee(self):
        with open(os.path.join(ROOT, "mes_oee", "server_scripts", "mes_oee_dashboard.py")) as fh:
            src = fh.read()
        self.assertNotIn("import", src.replace("# ", ""))        # sandbox has no imports
        calls = []
        fr = types.SimpleNamespace(form_dict={"days": 7, "operator": "x@y"}, response={},
                                   call=lambda m, **kw: calls.append((m, kw)) or {"plant": {}})
        exec(compile(src, "mes_oee_dashboard", "exec"), {"frappe": fr})
        self.assertEqual(calls, [("mes_oee.api.get_oee", {"from_date": None, "to_date": None, "days": 7,
                                                          "workstations": None})])
        self.assertEqual(fr.response["message"], {"plant": {}})


if __name__ == "__main__":
    unittest.main()
