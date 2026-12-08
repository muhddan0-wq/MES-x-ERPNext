"""Disposable test fixtures. Everything is created inside the test transaction, which IntegrationTestCase rolls
back; cleanup() also deletes the test users explicitly in case anything committed."""

from __future__ import annotations

from typing import Annotated

import frappe
from frappe.flow import ToolContext
from frappe.tests import IntegrationTestCase

from bil_ai.permissions.access import Kind, bil_action

TEST_USER_DOMAIN = "bil-test.example.com"


def ctx(user: str | None = None, read_only: bool = False) -> ToolContext:
    return ToolContext(session_id="bil-test-session", agent="bil_ai/test", user=user or frappe.session.user,
                       read_only=read_only)


def make_user(local: str, roles: list[str]) -> str:
    email = f"{local}@{TEST_USER_DOMAIN}"
    if frappe.db.exists("User", email):
        frappe.delete_doc("User", email, ignore_permissions=True, force=True)
    user = frappe.get_doc({"doctype": "User", "email": email, "first_name": local, "send_welcome_email": 0,
                           "user_type": "System User", "roles": [{"role": r} for r in roles]})
    user.flags.no_welcome_mail = True
    user.insert(ignore_permissions=True)
    return email


def purge_leftovers() -> None:
    """Safety net, run after Frappe's class rollback: remove anything a test user left behind if some code
    committed. Normally finds nothing."""
    users = frappe.get_all("User", filters={"name": ["like", f"%@{TEST_USER_DOMAIN}"]}, pluck="name")
    contacts = frappe.get_all("Contact", filters={"email_id": ["like", f"%@{TEST_USER_DOMAIN}"]}, pluck="name")
    if not users and not contacts:
        return
    for email in users:
        for doctype, field in (("User Permission", "user"), ("Has Role", "parent"), ("DocShare", "user"),
                               ("Notification Settings", "name"), ("User", "name")):
            frappe.db.delete(doctype, {field: email})
    for name in contacts:
        frappe.db.delete("Contact Email", {"parent": name})
        frappe.db.delete("Contact", {"name": name})
    frappe.db.commit()  # nosemgrep: frappe-manual-commit - test cleanup after the rollback


class BILTestCase(IntegrationTestCase):
    @classmethod
    def setUpClass(cls):
        cls.addClassCleanup(purge_leftovers)  # registered first, so it runs after Frappe's rollback cleanup
        super().setUpClass()


# Test-only tools on the ToDo doctype (core, present on every site). Module-level, like real tools.
CALLS = {"prepare": 0, "commit": 0}


@bil_action(Kind.PREPARE)
def prepare_todo(description: Annotated[str, "Text"], idempotency_key: str, *, ctx: ToolContext) -> dict:
    """Test PREPARE: a draft ToDo."""
    CALLS["prepare"] += 1
    doc = frappe.get_doc({"doctype": "ToDo", "description": description}).insert()
    return {"doctype": "ToDo", "name": doc.name}


@bil_action(Kind.COMMIT, doctype="ToDo", permtype="write", expect_docstatus=None)
def close_todo(target_name: str, approval_token: str, idempotency_key: str, fail: bool = False, *,
               ctx: ToolContext) -> dict:
    """Test COMMIT: close the ToDo."""
    CALLS["commit"] += 1
    doc = frappe.get_doc("ToDo", target_name)
    doc.status = "Closed"
    doc.save()
    if fail:
        raise RuntimeError("simulated failure after the write")
    return {"doctype": "ToDo", "name": doc.name, "status": doc.status}


@bil_action(Kind.READ)
def echo(value: Annotated[int, "A number"], *, ctx: ToolContext) -> dict:
    """Test READ."""
    return {"value": value, "user": frappe.session.user}
