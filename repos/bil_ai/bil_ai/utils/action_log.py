"""The only writer of BIL Action Log (the brief's utils/logging.py; renamed so it never shadows `logging`).

Rows are the audit trail, the idempotency record and the approval-token store. They are inserted with
ignore_permissions because no role may create or edit them by hand (an audit row a user could write would let
them forge approvals). This is the one place in bil_ai that uses ignore_permissions, and only for this doctype;
tools never do."""

from __future__ import annotations

import hashlib
import json

import frappe
from frappe.utils import add_to_date, now_datetime

DOCTYPE = "BIL Action Log"
DONE = ("Success", "Prepared", "Committed")


def key_hash(user: str, tool: str, client_key: str) -> str:
    return hashlib.sha256(f"{user}\n{tool}\n{client_key}".encode()).hexdigest()[:40]


def _dump(value) -> str | None:
    if value is None:
        return None
    return json.dumps(value, default=str, indent=1, sort_keys=True)[:100000]


def _save(doc) -> None:
    doc.flags.bil_writer = True
    doc.flags.ignore_permissions = True
    if doc.is_new():
        doc.insert()
    else:
        doc.save()


def find(user: str, tool: str, client_key: str):
    name = frappe.db.get_value(DOCTYPE, {"idempotency_key": key_hash(user, tool, client_key)})
    return frappe.get_doc(DOCTYPE, name) if name else None


def start(kind: str, tool: str, *, user: str, agent: str | None = None, session: str | None = None,
          client_key: str | None = None, request: dict | None = None, existing=None):
    """A Pending row for this call (or the earlier failed row of the same key, reused for the retry)."""
    doc = existing or frappe.new_doc(DOCTYPE)
    doc.update({
        "kind": kind, "tool": tool, "status": "Pending", "user": user, "agent": agent, "session": session,
        "client_key": client_key, "idempotency_key": key_hash(user, tool, client_key) if client_key else None,
        "request": _dump(request), "error": None, "result": None, "consumes": None,
    })
    _save(doc)
    return doc


def finish(doc, status: str, *, result=None, error: str | None = None, duration_ms: int | None = None,
           target_doctype: str | None = None, target_name: str | None = None) -> None:
    doc.status = status
    doc.result = _dump(result)
    doc.error = (error or "")[:2000] or None
    doc.duration_ms = duration_ms
    if target_doctype:
        doc.target_doctype = target_doctype
        doc.target_name = target_name
    _save(doc)


def issue_token(doc, ttl_minutes: int) -> str:
    """Give a Prepared row a single-use approval token for the COMMIT that follows it."""
    doc.approval_token = frappe.generate_hash(length=32)
    doc.token_expires = add_to_date(now_datetime(), minutes=int(ttl_minutes))
    _save(doc)
    return doc.approval_token


class TokenRefused(frappe.PermissionError):
    pass


def consume_token(token: str, *, user: str, target_doctype: str, target_name: str, commit_doc) -> str:
    """Mark the PREPARE row that owns `token` as used by `commit_doc`. Raises TokenRefused, with the reason,
    if the token is unknown, someone else's, used, expired or for another document. Returns the PREPARE row."""
    if not token:
        raise TokenRefused("An approval token from the PREPARE step is required.")
    name = frappe.db.get_value(DOCTYPE, {"approval_token": token, "kind": "PREPARE"}, for_update=True)
    if not name:
        raise TokenRefused("Unknown approval token.")
    prep = frappe.get_doc(DOCTYPE, name)
    if prep.user != user:
        raise TokenRefused("This approval token belongs to another user.")
    if prep.status != "Prepared":
        raise TokenRefused(f"The prepared action {prep.name} is {prep.status}, not Prepared.")
    if prep.consumed_by:
        raise TokenRefused(f"This approval token was already used by {prep.consumed_by}.")
    if prep.token_expires and prep.token_expires < now_datetime():
        raise TokenRefused("This approval token has expired; prepare the action again.")
    if (prep.target_doctype, prep.target_name) != (target_doctype, target_name):
        raise TokenRefused(f"This approval token is for {prep.target_doctype} {prep.target_name}, "
                           f"not {target_doctype} {target_name}.")
    prep.consumed_by = commit_doc.name
    _save(prep)
    commit_doc.consumes = prep.name
    return prep.name
