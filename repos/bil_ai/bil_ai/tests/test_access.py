from __future__ import annotations

import frappe
from frappe.tests.classes.context_managers import change_settings, set_user
from frappe.utils import add_to_date, now_datetime

from bil_ai.permissions.access import BILDisabled, Kind, bil_action
from bil_ai.tests import helpers as h
from bil_ai.tests.helpers import BILTestCase
from bil_ai.utils import action_log
from bil_ai.utils.validation import BILValidationError


def logs(**filters):
    return frappe.get_all("BIL Action Log", filters=filters, fields=["*"], order_by="creation asc")


class TestDecorator(BILTestCase):
    def test_confirmation_by_kind(self):
        self.assertFalse(h.echo.requires_confirmation)
        self.assertTrue(h.prepare_todo.requires_confirmation)
        self.assertTrue(h.close_todo.requires_confirmation)
        self.assertEqual((h.echo.bil_kind, h.prepare_todo.bil_kind, h.close_todo.bil_kind),
                         (Kind.READ, Kind.PREPARE, Kind.COMMIT))

    def test_schema_hides_ctx_and_keeps_arguments(self):
        props = h.prepare_todo.parameters["properties"]
        self.assertEqual(set(props), {"description", "idempotency_key"})
        self.assertEqual(set(h.prepare_todo.parameters["required"]), {"description", "idempotency_key"})
        self.assertEqual(h.echo.parameters["properties"]["value"]["type"], "integer")

    def test_arguments_validated(self):
        with self.assertRaises(Exception):
            h.echo(value="not a number", ctx=h.ctx())
        self.assertEqual(h.echo(value="7", ctx=h.ctx())["value"], 7)

    def test_declaration_errors(self):
        with self.assertRaises(TypeError):
            @bil_action(Kind.PREPARE)
            def no_key(*, ctx): ...
        with self.assertRaises(TypeError):
            @bil_action(Kind.COMMIT)
            def no_doctype(target_name: str, approval_token: str, idempotency_key: str, *, ctx): ...
        with self.assertRaises(TypeError):
            @bil_action(Kind.READ)
            def no_ctx(): ...

    def test_confirm_prompt_hides_secrets(self):
        text = h.prepare_todo.confirm_prompt({"description": "x", "idempotency_key": "k", "approval_token": "t"})
        self.assertIn("description: x", text)
        self.assertNotIn("approval_token", text)
        self.assertNotIn("idempotency_key", text)


class TestReadPrepareCommit(BILTestCase):
    def setUp(self):
        h.CALLS.update(prepare=0, commit=0)

    def test_read_runs_and_is_not_logged_by_default(self):
        before = frappe.db.count("BIL Action Log")
        self.assertEqual(h.echo(value=1, ctx=h.ctx())["value"], 1)
        self.assertEqual(frappe.db.count("BIL Action Log"), before)

    def test_read_logged_when_enabled_but_not_in_read_only_transaction(self):
        with change_settings("BIL Settings", log_read_actions=1):
            frappe.clear_document_cache("BIL Settings", "BIL Settings")
            before = frappe.db.count("BIL Action Log", {"kind": "READ"})
            h.echo(value=2, ctx=h.ctx())
            self.assertEqual(frappe.db.count("BIL Action Log", {"kind": "READ"}), before + 1)
            h.echo(value=3, ctx=h.ctx(read_only=True))
            self.assertEqual(frappe.db.count("BIL Action Log", {"kind": "READ"}), before + 1)
        frappe.clear_document_cache("BIL Settings", "BIL Settings")

    def test_disabled_site_refuses_every_tool(self):
        with change_settings("BIL Settings", enabled=0):
            frappe.clear_document_cache("BIL Settings", "BIL Settings")
            with self.assertRaises(BILDisabled):
                h.echo(value=1, ctx=h.ctx())
        frappe.clear_document_cache("BIL Settings", "BIL Settings")

    def test_prepare_is_idempotent(self):
        r1 = h.prepare_todo(description="bil test", idempotency_key="k-prep-1", ctx=h.ctx())
        self.assertEqual(frappe.db.get_value("ToDo", r1["name"], "docstatus"), 0)
        self.assertTrue(r1["approval_token"])
        r2 = h.prepare_todo(description="bil test", idempotency_key="k-prep-1", ctx=h.ctx())
        self.assertTrue(r2["duplicate"])
        self.assertEqual(r2["name"], r1["name"])
        self.assertEqual(h.CALLS["prepare"], 1)
        row = logs(client_key="k-prep-1")
        self.assertEqual(len(row), 1)
        self.assertEqual((row[0].status, row[0].kind, row[0].target_doctype, row[0].target_name),
                         ("Prepared", "PREPARE", "ToDo", r1["name"]))

    def test_prepare_requires_key(self):
        with self.assertRaises(BILValidationError):
            h.prepare_todo(description="x", idempotency_key="  ", ctx=h.ctx())

    def test_commit_with_valid_token(self):
        p = h.prepare_todo(description="bil commit", idempotency_key="k-prep-2", ctx=h.ctx())
        c = h.close_todo(target_name=p["name"], approval_token=p["approval_token"], idempotency_key="k-com-2",
                         ctx=h.ctx())
        self.assertEqual(c["status"], "Closed")
        prep = frappe.get_doc("BIL Action Log", p["action_log"])
        self.assertEqual(prep.consumed_by, c["action_log"])
        commit = frappe.get_doc("BIL Action Log", c["action_log"])
        self.assertEqual((commit.status, commit.consumes), ("Committed", prep.name))
        # retry of the same commit: the stored result, no second write
        again = h.close_todo(target_name=p["name"], approval_token=p["approval_token"], idempotency_key="k-com-2",
                             ctx=h.ctx())
        self.assertTrue(again["duplicate"])
        self.assertEqual(h.CALLS["commit"], 1)
        # the token is single-use: a new commit key cannot reuse it
        with self.assertRaises(action_log.TokenRefused):
            h.close_todo(target_name=p["name"], approval_token=p["approval_token"], idempotency_key="k-com-2b",
                         ctx=h.ctx())
        self.assertEqual(logs(client_key="k-com-2b")[0].status, "Refused")

    def test_commit_without_or_with_bad_token_is_refused(self):
        p = h.prepare_todo(description="bil refuse", idempotency_key="k-prep-3", ctx=h.ctx())
        for key, token in (("k-com-3a", ""), ("k-com-3b", "not-a-token")):
            with self.assertRaises(action_log.TokenRefused):
                h.close_todo(target_name=p["name"], approval_token=token, idempotency_key=key, ctx=h.ctx())
            self.assertEqual(logs(client_key=key)[0].status, "Refused")
        self.assertEqual(h.CALLS["commit"], 0)
        self.assertEqual(frappe.db.get_value("ToDo", p["name"], "status"), "Open")

    def test_token_for_another_document_is_refused(self):
        p1 = h.prepare_todo(description="bil one", idempotency_key="k-prep-4a", ctx=h.ctx())
        p2 = h.prepare_todo(description="bil two", idempotency_key="k-prep-4b", ctx=h.ctx())
        with self.assertRaises(action_log.TokenRefused):
            h.close_todo(target_name=p2["name"], approval_token=p1["approval_token"], idempotency_key="k-com-4",
                         ctx=h.ctx())

    def test_expired_token_is_refused(self):
        p = h.prepare_todo(description="bil expired", idempotency_key="k-prep-5", ctx=h.ctx())
        frappe.db.set_value("BIL Action Log", p["action_log"], "token_expires", add_to_date(now_datetime(), minutes=-1))
        with self.assertRaises(action_log.TokenRefused):
            h.close_todo(target_name=p["name"], approval_token=p["approval_token"], idempotency_key="k-com-5",
                         ctx=h.ctx())

    def test_token_of_another_user_is_refused(self):
        p = h.prepare_todo(description="bil other user", idempotency_key="k-prep-6", ctx=h.ctx())
        other = h.make_user("bil-sysmgr", ["System Manager"])
        frappe.db.set_value("ToDo", p["name"], "allocated_to", other)  # so the other user may write it
        with set_user(other):
            with self.assertRaises(action_log.TokenRefused):
                h.close_todo(target_name=p["name"], approval_token=p["approval_token"], idempotency_key="k-com-6",
                             ctx=h.ctx())

    def test_commit_needs_erpnext_permission(self):
        p = h.prepare_todo(description="bil perm", idempotency_key="k-prep-7", ctx=h.ctx())
        nobody = h.make_user("bil-noperm", ["BIL User"])
        with set_user(nobody):
            with self.assertRaises(frappe.PermissionError):
                h.close_todo(target_name=p["name"], approval_token=p["approval_token"], idempotency_key="k-com-7",
                             ctx=h.ctx())
        self.assertEqual(logs(client_key="k-com-7")[0].status, "Refused")
        self.assertFalse(frappe.db.get_value("BIL Action Log", p["action_log"], "consumed_by"))

    def test_failed_commit_rolls_back_and_keeps_token(self):
        p = h.prepare_todo(description="bil fail", idempotency_key="k-prep-8", ctx=h.ctx())
        with self.assertRaises(RuntimeError):
            h.close_todo(target_name=p["name"], approval_token=p["approval_token"], idempotency_key="k-com-8",
                         fail=True, ctx=h.ctx())
        self.assertEqual(frappe.db.get_value("ToDo", p["name"], "status"), "Open")   # the write was undone
        row = logs(client_key="k-com-8")[0]
        self.assertEqual(row.status, "Failed")
        self.assertIn("simulated failure", row.error)
        self.assertFalse(frappe.db.get_value("BIL Action Log", p["action_log"], "consumed_by"))
        # the same key may be retried after a failure, and succeeds
        c = h.close_todo(target_name=p["name"], approval_token=p["approval_token"], idempotency_key="k-com-8",
                         ctx=h.ctx())
        self.assertEqual(c["status"], "Closed")
        self.assertEqual(len(logs(client_key="k-com-8")), 1)


class TestActionLogProtection(BILTestCase):
    def test_cannot_insert_or_edit_without_writer(self):
        with self.assertRaises(frappe.PermissionError):
            frappe.get_doc({"doctype": "BIL Action Log", "kind": "PREPARE", "tool": "forged", "status": "Prepared",
                            "user": "Administrator", "approval_token": "forged"}).insert(ignore_permissions=True)
        p = h.prepare_todo(description="bil protect", idempotency_key="k-prep-9", ctx=h.ctx())
        doc = frappe.get_doc("BIL Action Log", p["action_log"])
        doc.status = "Committed"
        with self.assertRaises(frappe.PermissionError):
            doc.save(ignore_permissions=True)
        with self.assertRaises(frappe.PermissionError):
            frappe.delete_doc("BIL Action Log", doc.name, ignore_permissions=True)

    def test_users_see_only_their_own_rows(self):
        u1 = h.make_user("bil-u1", ["BIL User", "System Manager"])
        u2 = h.make_user("bil-u2", ["BIL User"])
        with set_user(u1):
            p = h.prepare_todo(description="bil mine", idempotency_key="k-prep-10", ctx=h.ctx())
        with set_user(u2):
            self.assertFalse(frappe.has_permission("BIL Action Log", "read", p["action_log"]))
            self.assertFalse(frappe.has_permission("BIL Action Log", "create"))
        with set_user(u1):
            self.assertTrue(frappe.has_permission("BIL Action Log", "read", p["action_log"]))

