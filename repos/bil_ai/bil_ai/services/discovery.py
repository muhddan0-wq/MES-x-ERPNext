"""Master-data discovery: companies, warehouses, workstations, items and suppliers.

Plain functions with no Flow imports, so they are tested without a model. Every query goes through
frappe.get_list, which applies the session user's role permissions and User Permissions; a user without read
access to a doctype gets frappe.PermissionError, never an empty answer that looks like "nothing exists"."""

from __future__ import annotations

import frappe
from frappe import _

from bil_ai.utils.validation import clamp_limit, require_company, require_text


def _check_read(doctype: str) -> None:
    if not frappe.has_permission(doctype, "read"):
        raise frappe.PermissionError(_("You are not permitted to read {0} records.").format(_(doctype)))


def _like(text: str) -> str:
    return "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def list_companies() -> list[dict]:
    _check_read("Company")
    return frappe.get_list("Company", fields=["name", "abbr", "default_currency", "country"], order_by="name asc")


def list_warehouses(company: str | None = None, include_groups: bool = False, include_disabled: bool = False,
                    limit: int | None = None) -> dict:
    _check_read("Warehouse")
    filters = {}
    if company:
        filters["company"] = require_company(company)
    if not include_groups:
        filters["is_group"] = 0
    if not include_disabled:
        filters["disabled"] = 0
    n = clamp_limit(limit, default=50)
    rows = frappe.get_list("Warehouse", filters=filters, limit=n + 1, order_by="name asc",
                           fields=["name", "warehouse_name", "company", "is_group", "parent_warehouse",
                                   "warehouse_type", "disabled"])
    return {"rows": rows[:n], "truncated": len(rows) > n}


def list_workstations(plant_floor: str | None = None, workstation_type: str | None = None,
                      include_disabled: bool = False, limit: int | None = None) -> dict:
    _check_read("Workstation")
    filters = {}
    if plant_floor:
        filters["plant_floor"] = require_text(plant_floor, label=_("Plant Floor"))
    if workstation_type:
        filters["workstation_type"] = require_text(workstation_type, label=_("Workstation Type"))
    if not include_disabled:
        filters["disabled"] = 0
    n = clamp_limit(limit, default=50)
    rows = frappe.get_list("Workstation", filters=filters, limit=n + 1, order_by="name asc",
                           fields=["name", "workstation_type", "plant_floor", "status", "warehouse",
                                   "production_capacity", "disabled"])
    return {"rows": rows[:n], "truncated": len(rows) > n}


def search_items(text: str, include_disabled: bool = False, stock_items_only: bool = False,
                 limit: int | None = None) -> dict:
    _check_read("Item")
    text = require_text(text, label=_("Search text"))
    filters = {}
    if not include_disabled:
        filters["disabled"] = 0
    if stock_items_only:
        filters["is_stock_item"] = 1
    n = clamp_limit(limit, default=20)
    pattern = _like(text)
    rows = frappe.get_list("Item", filters=filters,
                           or_filters=[["item_code", "like", pattern], ["item_name", "like", pattern]],
                           fields=["name as item_code", "item_name", "item_group", "stock_uom", "is_stock_item",
                                   "has_serial_no", "has_batch_no", "disabled"],
                           limit=n + 1, order_by="item_code asc")
    return {"rows": rows[:n], "truncated": len(rows) > n}


def search_suppliers(text: str, include_disabled: bool = False, limit: int | None = None) -> dict:
    _check_read("Supplier")
    text = require_text(text, label=_("Search text"))
    filters = {} if include_disabled else {"disabled": 0}
    n = clamp_limit(limit, default=20)
    pattern = _like(text)
    rows = frappe.get_list("Supplier", filters=filters,
                           or_filters=[["name", "like", pattern], ["supplier_name", "like", pattern]],
                           fields=["name", "supplier_name", "supplier_group", "country", "default_currency",
                                   "on_hold", "disabled"],
                           limit=n + 1, order_by="name asc")
    return {"rows": rows[:n], "truncated": len(rows) > n}
