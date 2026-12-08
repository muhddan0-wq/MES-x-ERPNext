from __future__ import annotations

import frappe

from bil_ai.tests.helpers import BILTestCase

from bil_ai.install import BIL_MANAGER_ROLE, BIL_USER_ROLE, TRIGGER_USER, ensure_setup


class TestInstall(BILTestCase):
    def test_roles_and_settings(self):
        self.assertTrue(frappe.db.exists("Role", BIL_USER_ROLE))
        self.assertTrue(frappe.db.exists("Role", BIL_MANAGER_ROLE))
        self.assertEqual(frappe.db.get_single_value("BIL Settings", "trigger_user"), TRIGGER_USER)
        self.assertEqual(frappe.db.get_single_value("BIL Settings", "enabled"), 1)

    def test_trigger_user_is_restricted(self):
        user = frappe.get_doc("User", TRIGGER_USER)
        self.assertTrue(user.enabled)
        self.assertEqual({r.role for r in user.roles}, {BIL_USER_ROLE})
        for doctype in ("Stock Entry", "Purchase Order", "Material Request", "Work Order", "Sales Invoice",
                        "Purchase Receipt", "Job Card"):
            for ptype in ("submit", "cancel", "delete", "create", "write"):
                self.assertFalse(frappe.has_permission(doctype, ptype, user=TRIGGER_USER), (doctype, ptype))

    def test_setup_is_idempotent_and_strips_extra_roles(self):
        user = frappe.get_doc("User", TRIGGER_USER)
        user.append("roles", {"role": "Stock Manager"})
        user.save(ignore_permissions=True)
        ensure_setup()
        ensure_setup()
        self.assertEqual({r.role for r in frappe.get_doc("User", TRIGGER_USER).roles}, {BIL_USER_ROLE})
        self.assertEqual(frappe.db.count("User", {"name": TRIGGER_USER}), 1)
