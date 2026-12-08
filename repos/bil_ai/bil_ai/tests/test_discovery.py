from __future__ import annotations

import frappe
from frappe.tests.classes.context_managers import set_user

from bil_ai.tests import helpers as h
from bil_ai.tests.helpers import BILTestCase
from bil_ai.tools import discovery_tools as t


class TestDiscoveryTools(BILTestCase):
    def test_list_companies_matches_erpnext(self):
        got = {r["name"] for r in t.list_companies(ctx=h.ctx())}
        self.assertEqual(got, set(frappe.get_all("Company", pluck="name")))

    def test_list_warehouses_by_company(self):
        for company in frappe.get_all("Company", pluck="name"):
            res = t.list_warehouses(company=company, limit=500, ctx=h.ctx())
            expected = set(frappe.get_all("Warehouse", filters={"company": company, "is_group": 0, "disabled": 0},
                                          pluck="name"))
            cap = int(frappe.db.get_single_value("BIL Settings", "max_list_rows"))
            self.assertEqual(len(res["rows"]), min(len(expected), cap))
            self.assertTrue({r["name"] for r in res["rows"]} <= expected)
            self.assertEqual(res["truncated"], len(expected) > cap)
            self.assertTrue(all(r["company"] == company for r in res["rows"]))

    def test_list_warehouses_unknown_company(self):
        with self.assertRaises(frappe.ValidationError):
            t.list_warehouses(company="BIL No Such Company", ctx=h.ctx())

    def test_list_workstations(self):
        res = t.list_workstations(limit=500, ctx=h.ctx())
        self.assertEqual({r["name"] for r in res["rows"]},
                         set(frappe.get_all("Workstation", filters={"disabled": 0}, pluck="name"))
                         if not res["truncated"] else {r["name"] for r in res["rows"]})
        self.assertTrue(res["rows"])

    def test_search_items(self):
        item = frappe.get_all("Item", filters={"disabled": 0}, fields=["name", "item_name"], limit=1)[0]
        res = t.search_items(text=item.name, ctx=h.ctx())
        self.assertIn(item.name, [r["item_code"] for r in res["rows"]])
        by_name = t.search_items(text=item.item_name[:6], ctx=h.ctx())
        self.assertTrue(by_name["rows"])
        none = t.search_items(text="zz-bil-no-item-matches-this", ctx=h.ctx())
        self.assertEqual(none["rows"], [])
        with self.assertRaises(frappe.ValidationError):
            t.search_items(text="   ", ctx=h.ctx())

    def test_search_wildcards_are_literal(self):
        for pattern in ("%", "_"):
            rows = t.search_items(text=pattern, limit=500, ctx=h.ctx())["rows"]
            self.assertTrue(all(pattern in r["item_code"] + (r["item_name"] or "") for r in rows), pattern)

    def test_search_suppliers(self):
        sup = frappe.get_all("Supplier", filters={"disabled": 0}, fields=["name", "supplier_name"], limit=1)
        if not sup:
            self.skipTest("no supplier on this site")
        res = t.search_suppliers(text=sup[0].supplier_name[:5], ctx=h.ctx())
        self.assertIn(sup[0].name, [r["name"] for r in res["rows"]])

    def test_limit_is_capped(self):
        res = t.search_items(text="a", limit=1, ctx=h.ctx())
        self.assertLessEqual(len(res["rows"]), 1)


class TestDiscoveryPermissions(BILTestCase):
    def test_user_without_read_access_gets_permission_error(self):
        user = h.make_user("bil-disc-noperm", ["BIL User"])
        with set_user(user):
            for call in (lambda: t.list_companies(ctx=h.ctx()), lambda: t.list_warehouses(ctx=h.ctx()),
                         lambda: t.list_workstations(ctx=h.ctx()), lambda: t.search_items(text="a", ctx=h.ctx()),
                         lambda: t.search_suppliers(text="a", ctx=h.ctx())):
                with self.assertRaises(frappe.PermissionError):
                    call()

    def test_user_permission_restricts_rows(self):
        companies = frappe.get_all("Company", pluck="name")
        if len(companies) < 2:
            self.skipTest("needs two companies")
        allowed = next(c for c in companies if frappe.db.count("Warehouse", {"company": c, "is_group": 0}))
        user = h.make_user("bil-disc-restricted", ["Stock User"])
        frappe.get_doc({"doctype": "User Permission", "user": user, "allow": "Company", "for_value": allowed,
                        "apply_to_all_doctypes": 1}).insert(ignore_permissions=True)
        frappe.clear_cache(user=user)
        with set_user(user):
            seen = t.list_warehouses(limit=500, ctx=h.ctx())["rows"]
            self.assertTrue(seen)
            self.assertEqual({r["company"] for r in seen}, {allowed})
            self.assertEqual({r["name"] for r in t.list_companies(ctx=h.ctx())}, {allowed})

