from __future__ import annotations

import frappe
from frappe.tests.classes.context_managers import set_user

from bil_ai.tests import helpers as h
from bil_ai.tests.helpers import BILTestCase
from bil_ai.utils import validation as v


class TestValidation(BILTestCase):
    def test_qty(self):
        self.assertEqual(v.require_qty("2.5"), 2.5)
        for bad in (0, -1, "abc", None, float("nan"), float("inf"), 1e12):
            with self.assertRaises(v.BILValidationError, msg=repr(bad)):
                v.require_qty(bad)
        self.assertEqual(v.require_qty(0, allow_zero=True), 0)
        with self.assertRaises(v.BILValidationError):
            v.require_qty(-1, allow_zero=True)

    def test_text(self):
        self.assertEqual(v.require_text("  x ", label="X"), "x")
        for bad in ("", "   ", None, 5, "y" * 141):
            with self.assertRaises(v.BILValidationError):
                v.require_text(bad, label="X")

    def test_links(self):
        item = frappe.get_all("Item", filters={"disabled": 0}, pluck="name", limit=1)[0]
        self.assertEqual(v.require_item(item), item)
        with self.assertRaises(v.BILValidationError):
            v.require_item("BIL-NO-SUCH-ITEM-XYZ")
        company = frappe.get_all("Company", pluck="name", limit=1)[0]
        self.assertEqual(v.require_company(company), company)
        supplier = frappe.get_all("Supplier", filters={"disabled": 0}, pluck="name", limit=1)
        if supplier:
            self.assertEqual(v.require_supplier(supplier[0]), supplier[0])

    def test_disabled_record(self):
        item = frappe.get_all("Item", filters={"disabled": 0}, pluck="name", limit=1)[0]
        frappe.db.set_value("Item", item, "disabled", 1)
        with self.assertRaises(v.BILValidationError):
            v.require_item(item)
        self.assertEqual(v.require_item(item, allow_disabled=True), item)

    def test_warehouse_company_and_group(self):
        companies = frappe.get_all("Company", pluck="name")
        wh = frappe.get_all("Warehouse", filters={"is_group": 0, "disabled": 0}, fields=["name", "company"], limit=1)[0]
        self.assertEqual(v.require_warehouse(wh.name, company=wh.company), wh.name)
        others = [c for c in companies if c != wh.company]
        if others:
            with self.assertRaises(v.BILValidationError):
                v.require_warehouse(wh.name, company=others[0])
        group = frappe.get_all("Warehouse", filters={"is_group": 1}, pluck="name", limit=1)
        if group:
            with self.assertRaises(v.BILValidationError):
                v.require_warehouse(group[0])
            self.assertEqual(v.require_warehouse(group[0], allow_group=True), group[0])

    def test_permission_is_checked(self):
        item = frappe.get_all("Item", pluck="name", limit=1)[0]
        user = h.make_user("bil-val-noperm", ["BIL User"])
        with set_user(user):
            with self.assertRaises(frappe.PermissionError):
                v.require_item(item)

    def test_clamp_limit(self):
        cap = int(frappe.db.get_single_value("BIL Settings", "max_list_rows") or 50)
        self.assertEqual(v.clamp_limit(None, default=20), min(20, cap))
        self.assertEqual(v.clamp_limit(10**6), cap)
        self.assertEqual(v.clamp_limit(-5), 1)
        self.assertEqual(v.clamp_limit("junk", default=7), min(7, cap))

    def test_verify_docstatus(self):
        todo = frappe.get_doc({"doctype": "ToDo", "description": "bil docstatus"}).insert()
        self.assertEqual(v.verify_docstatus("ToDo", todo.name, 0), 0)
        with self.assertRaises(v.BILValidationError):
            v.verify_docstatus("ToDo", todo.name, 1)
        with self.assertRaises(v.BILValidationError):
            v.verify_docstatus("ToDo", "no-such-todo", 0)

