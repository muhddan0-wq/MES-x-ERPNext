"""Input checks shared by every BIL tool: quantities, master-data links and document status.

All lookups respect the session user's ERPNext permissions: a name the user may not read is reported as
not permitted, never silently accepted."""

from __future__ import annotations

import math

import frappe
from frappe import _

from bil_ai.utils.settings import get_settings

MAX_QTY = 1e9


class BILValidationError(frappe.ValidationError):
    pass


def require_qty(qty, *, label: str = "Quantity", allow_zero: bool = False) -> float:
    """A finite positive number (or zero when allowed) no larger than MAX_QTY."""
    try:
        value = float(qty)
    except (TypeError, ValueError):
        raise BILValidationError(_("{0} must be a number, got {1!r}.").format(label, qty))
    if math.isnan(value) or math.isinf(value):
        raise BILValidationError(_("{0} must be a finite number.").format(label))
    if value < 0 or (value == 0 and not allow_zero):
        raise BILValidationError(_("{0} must be greater than zero.").format(label) if not allow_zero
                                 else _("{0} cannot be negative.").format(label))
    if value > MAX_QTY:
        raise BILValidationError(_("{0} {1} is larger than allowed.").format(label, value))
    return value


def require_text(value, *, label: str, max_length: int = 140) -> str:
    text = (value or "").strip() if isinstance(value, str) else ""
    if not text:
        raise BILValidationError(_("{0} is required.").format(label))
    if len(text) > max_length:
        raise BILValidationError(_("{0} is longer than {1} characters.").format(label, max_length))
    return text


def require_doc(doctype: str, name, *, label: str | None = None, ptype: str = "read",
                allow_disabled: bool = False) -> str:
    """`name` exists, the user has `ptype` permission on it and (where the doctype has one) it is not disabled."""
    label = label or _(doctype)
    name = require_text(name, label=label)
    if not frappe.db.exists(doctype, name):
        raise BILValidationError(_("{0} {1} does not exist.").format(label, frappe.bold(name)))
    if not frappe.has_permission(doctype, ptype, name):
        raise frappe.PermissionError(_("You are not permitted to {0} {1} {2}.").format(ptype, label, name))
    if not allow_disabled and frappe.get_meta(doctype).has_field("disabled") and \
            frappe.db.get_value(doctype, name, "disabled"):
        raise BILValidationError(_("{0} {1} is disabled.").format(label, name))
    return name


def require_item(item_code, **kw) -> str:
    return require_doc("Item", item_code, label=_("Item"), **kw)


def require_supplier(supplier, **kw) -> str:
    return require_doc("Supplier", supplier, label=_("Supplier"), **kw)


def require_company(company, **kw) -> str:
    return require_doc("Company", company, label=_("Company"), **kw)


def require_warehouse(warehouse, *, company: str | None = None, allow_group: bool = False, **kw) -> str:
    name = require_doc("Warehouse", warehouse, label=_("Warehouse"), **kw)
    row = frappe.db.get_value("Warehouse", name, ["company", "is_group"], as_dict=True)
    if company and row.company != company:
        raise BILValidationError(_("Warehouse {0} belongs to {1}, not {2}.").format(name, row.company, company))
    if row.is_group and not allow_group:
        raise BILValidationError(_("Warehouse {0} is a group warehouse; pick one of its child warehouses.").format(name))
    return name


def clamp_limit(limit, default: int = 20) -> int:
    """A row limit between 1 and BIL Settings.max_list_rows."""
    cap = int(get_settings().max_list_rows or 50)
    try:
        value = int(limit) if limit is not None else default
    except (TypeError, ValueError):
        value = default
    return max(1, min(value, cap))


def verify_docstatus(doctype: str, name: str, expected: int) -> int:
    """Re-read the document's docstatus after an action; raise if it is not what the action promised."""
    actual = frappe.db.get_value(doctype, name, "docstatus")
    if actual is None:
        raise BILValidationError(_("{0} {1} was not found after the action.").format(doctype, name))
    if int(actual) != int(expected):
        raise BILValidationError(_("{0} {1} has docstatus {2}, expected {3}.").format(doctype, name, actual, expected))
    return int(actual)
