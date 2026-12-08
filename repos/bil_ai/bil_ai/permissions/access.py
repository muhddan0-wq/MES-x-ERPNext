"""`bil_action`: every BIL tool is declared READ, PREPARE or COMMIT, and this decorator turns it into a Flow
tool that enforces what that means.

READ     runs straight away (Flow may run it unapproved in a read-only transaction). Optional audit row.
PREPARE  creates draft documents only. Flow asks the user to approve each call. Needs `idempotency_key`; a retry
         with the same key returns the first result instead of creating a second document. The result names the
         draft and carries a single-use `approval_token`.
COMMIT   submits, cancels or posts. Flow asks the user to approve each call, even in an Auto-approve session, and
         bil_ai additionally refuses it unless: the user holds the ERPNext permission (`permtype`) on the target,
         and `approval_token` is an unused, unexpired token of this user's PREPARE for the same document. The
         document's docstatus is re-read afterwards and reported as it really is.

Tools run as the Flow session owner (Flow's callback sets the user), so ERPNext permissions apply natively. No
tool may bypass them; tests/test_registry.py greps tools, services, agents and permissions for any bypass flag."""

from __future__ import annotations

import functools
import inspect
import time
from collections.abc import Callable
from enum import StrEnum
from typing import Any

import frappe
from frappe import _
from frappe.flow import ToolContext
from frappe.flow import tool as flow_tool

from bil_ai.utils import action_log
from bil_ai.utils.settings import get_settings
from bil_ai.utils.validation import BILValidationError, verify_docstatus


class Kind(StrEnum):
    READ = "READ"
    PREPARE = "PREPARE"
    COMMIT = "COMMIT"


class BILDisabled(frappe.ValidationError):
    pass


def bil_action(kind: Kind, *, name: str | None = None, description: str | None = None,
               doctype: str | None = None, permtype: str = "submit", expect_docstatus: int | None = 1,
               confirm_prompt: Callable[[dict[str, Any]], str] | None = None, background: bool = False):
    """Declare a BIL tool. The function takes keyword arguments plus `*, ctx: ToolContext` and returns a dict.

    PREPARE functions take `idempotency_key: str` and return {"doctype": ..., "name": ..., ...} for the draft.
    COMMIT functions take `target_name: str`, `approval_token: str` and `idempotency_key: str`; `doctype` names the
    target doctype, `permtype` the ERPNext permission required on it, `expect_docstatus` the status to verify
    afterwards (None to skip)."""
    kind = Kind(kind)

    def wrap(func):
        params = inspect.signature(func).parameters
        if "ctx" not in params:
            raise TypeError(f"{func.__name__} must take `*, ctx: ToolContext`")
        needed = {Kind.READ: (), Kind.PREPARE: ("idempotency_key",),
                  Kind.COMMIT: ("idempotency_key", "approval_token", "target_name")}[kind]
        missing = [p for p in needed if p not in params]
        if missing:
            raise TypeError(f"{kind} tool {func.__name__} must take {', '.join(missing)}")
        if kind is Kind.COMMIT and not doctype:
            raise TypeError(f"COMMIT tool {func.__name__} must name its target doctype")
        tool_name = name or func.__name__

        @functools.wraps(func)
        def runner(*, ctx: ToolContext, **kwargs):
            return _execute(kind, tool_name, func, ctx, kwargs, doctype=doctype, permtype=permtype,
                            expect_docstatus=expect_docstatus)

        # Flow builds the schema and pydantic validates from these: keep them the original function's.
        runner.__signature__ = inspect.signature(func)
        runner.__annotations__ = dict(getattr(func, "__annotations__", {}))
        t = flow_tool(runner, name=tool_name, description=description or (inspect.getdoc(func) or "").strip(),
                      requires_confirmation=kind is not Kind.READ,
                      confirm_prompt=confirm_prompt or _default_prompt(kind, tool_name, doctype),
                      background=background)
        t.bil_kind = kind
        t.bil_func = func
        return t

    return wrap


def _default_prompt(kind: Kind, tool_name: str, doctype: str | None):
    if kind is Kind.READ:
        return None

    def prompt(args: dict[str, Any]) -> str:
        shown = {k: v for k, v in args.items() if k not in ("idempotency_key", "approval_token")}
        lines = "\n".join(f"- {k}: {v}" for k, v in shown.items())
        verb = _("prepare a draft") if kind is Kind.PREPARE else _("commit (submit or post)")
        target = f" {doctype}" if doctype else ""
        return _("BIL wants to {0}{1} with {2}:").format(verb, target, tool_name) + "\n" + lines

    return prompt


def _execute(kind: Kind, tool_name: str, func, ctx: ToolContext, kwargs: dict, *, doctype: str | None,
             permtype: str, expect_docstatus: int | None):
    settings = get_settings()
    if not settings.enabled:
        raise BILDisabled(_("BIL AI is turned off on this site (BIL Settings)."))
    user = frappe.session.user
    agent, session = getattr(ctx, "agent", None), getattr(ctx, "session_id", None)

    if kind is Kind.READ:
        if not settings.log_read_actions or getattr(ctx, "read_only", False):
            return func(ctx=ctx, **kwargs)
        row = action_log.start("READ", tool_name, user=user, agent=agent, session=session, request=kwargs)
        t0 = time.monotonic()
        try:
            result = func(ctx=ctx, **kwargs)
        except Exception as e:
            action_log.finish(row, "Failed", error=str(e), duration_ms=_ms(t0))
            raise
        action_log.finish(row, "Success", result=_summary(result), duration_ms=_ms(t0))
        return result

    client_key = (kwargs.get("idempotency_key") or "").strip()
    if not client_key or len(client_key) > 140:
        raise BILValidationError(_("idempotency_key is required (1 to 140 characters)."))
    existing = action_log.find(user, tool_name, client_key)
    if existing and existing.status in action_log.DONE:
        result = frappe.parse_json(existing.result) if existing.result else {}
        return {**(result or {}), "duplicate": True, "action_log": existing.name,
                "note": "Already done for this idempotency_key; nothing was repeated."}
    if existing and existing.status == "Pending":
        raise BILValidationError(_("The action for this idempotency_key is still running ({0}).").format(existing.name))

    row = action_log.start(kind.value, tool_name, user=user, agent=agent, session=session, client_key=client_key,
                           request={k: v for k, v in kwargs.items() if k != "approval_token"}, existing=existing)
    t0 = time.monotonic()
    savepoint = f"bil_{frappe.generate_hash(length=10)}"
    frappe.db.savepoint(savepoint)
    try:
        if kind is Kind.COMMIT:
            target_name = kwargs["target_name"]
            if not frappe.db.exists(doctype, target_name):
                raise action_log.TokenRefused(f"{doctype} {target_name} does not exist.")
            if not frappe.has_permission(doctype, permtype, target_name):
                raise frappe.PermissionError(_("You are not permitted to {0} {1} {2}.").format(permtype, doctype,
                                                                                            target_name))
            row.target_doctype, row.target_name = doctype, target_name
            action_log.consume_token(kwargs.get("approval_token"), user=user, target_doctype=doctype,
                                     target_name=target_name, commit_doc=row)
        result = func(ctx=ctx, **kwargs)
        if not isinstance(result, dict):
            raise BILValidationError(_("{0} returned {1}, expected a dict.").format(tool_name, type(result).__name__))
        if kind is Kind.PREPARE:
            t_dt, t_name = result.get("doctype"), result.get("name")
            if not (t_dt and t_name and frappe.db.exists(t_dt, t_name)):
                raise BILValidationError(_("{0} did not return an existing draft document.").format(tool_name))
            if frappe.db.get_value(t_dt, t_name, "docstatus") not in (0, None):
                raise BILValidationError(_("PREPARE tools create drafts only; {0} {1} is not a draft.").format(t_dt, t_name))
            result = {**result, "approval_token": action_log.issue_token(row, settings.approval_token_ttl_minutes)}
            action_log.finish(row, "Prepared", result=result, duration_ms=_ms(t0), target_doctype=t_dt,
                              target_name=t_name)
        else:
            if expect_docstatus is not None:
                result = {**result, "verified_docstatus": verify_docstatus(doctype, kwargs["target_name"],
                                                                           expect_docstatus)}
            action_log.finish(row, "Committed", result=result, duration_ms=_ms(t0))
        return {**result, "action_log": row.name}
    except Exception as e:
        frappe.db.rollback(save_point=savepoint)
        refused = isinstance(e, (action_log.TokenRefused, frappe.PermissionError))
        row.reload()
        if kind is Kind.COMMIT:
            row.target_doctype, row.target_name = doctype, kwargs.get("target_name")
        action_log.finish(row, "Refused" if refused else "Failed", error=str(e) or type(e).__name__,
                          duration_ms=_ms(t0))
        _persist()
        raise


def _persist() -> None:
    """Keep the Failed/Refused audit row although Flow rolls the call back after an error. Tests keep their
    transaction instead."""
    if not frappe.flags.in_test:
        frappe.db.commit()  # nosemgrep: frappe-manual-commit - the audit row of a failed action must survive


def _ms(t0: float) -> int:
    return int((time.monotonic() - t0) * 1000)


def _summary(result) -> Any:
    if isinstance(result, list):
        return {"rows": len(result)}
    if isinstance(result, dict) and isinstance(result.get("rows"), list):
        return {**{k: v for k, v in result.items() if k != "rows"}, "rows": len(result["rows"])}
    return result
