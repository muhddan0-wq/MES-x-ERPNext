"""READ tools: discover master data at run time, so no agent prompt names an item, supplier, warehouse,
workstation or company. Thin wrappers over bil_ai.services.discovery."""

from __future__ import annotations

from typing import Annotated

from frappe.flow import ToolContext

from bil_ai.permissions.access import Kind, bil_action
from bil_ai.services import discovery


@bil_action(Kind.READ)
def list_companies(*, ctx: ToolContext) -> list[dict]:
    """List the companies you can see (name, abbreviation, default currency, country). Use it first when a
    question depends on the company and the user has not named one."""
    return discovery.list_companies()


@bil_action(Kind.READ)
def list_warehouses(
    company: Annotated[str | None, "Exact company name, from list_companies"] = None,
    include_groups: Annotated[bool, "Also list group (parent) warehouses"] = False,
    include_disabled: Annotated[bool, "Also list disabled warehouses"] = False,
    limit: Annotated[int | None, "Maximum rows (capped by BIL Settings)"] = None,
    *,
    ctx: ToolContext,
) -> dict:
    """List warehouses you can see, optionally for one company. Returns rows and whether the list was truncated."""
    return discovery.list_warehouses(company, include_groups, include_disabled, limit)


@bil_action(Kind.READ)
def list_workstations(
    plant_floor: Annotated[str | None, "Only this Plant Floor"] = None,
    workstation_type: Annotated[str | None, "Only this Workstation Type"] = None,
    include_disabled: Annotated[bool, "Also list disabled workstations"] = False,
    limit: Annotated[int | None, "Maximum rows (capped by BIL Settings)"] = None,
    *,
    ctx: ToolContext,
) -> dict:
    """List workstations you can see with type, plant floor, current status and warehouse."""
    return discovery.list_workstations(plant_floor, workstation_type, include_disabled, limit)


@bil_action(Kind.READ)
def search_items(
    text: Annotated[str, "Part of an item code or item name"],
    include_disabled: Annotated[bool, "Also return disabled items"] = False,
    stock_items_only: Annotated[bool, "Only items that are kept in stock"] = False,
    limit: Annotated[int | None, "Maximum rows (capped by BIL Settings)"] = None,
    *,
    ctx: ToolContext,
) -> dict:
    """Find items whose code or name contains `text`. Returns item code, name, group, stock UOM and whether the
    item is serialised or batched. Use it to turn what the user typed into an exact item code."""
    return discovery.search_items(text, include_disabled, stock_items_only, limit)


@bil_action(Kind.READ)
def search_suppliers(
    text: Annotated[str, "Part of a supplier ID or name"],
    include_disabled: Annotated[bool, "Also return disabled suppliers"] = False,
    limit: Annotated[int | None, "Maximum rows (capped by BIL Settings)"] = None,
    *,
    ctx: ToolContext,
) -> dict:
    """Find suppliers whose ID or name contains `text`, with group, country, currency and hold status."""
    return discovery.search_suppliers(text, include_disabled, limit)


DISCOVERY_TOOLS = [list_companies, list_warehouses, list_workstations, search_items, search_suppliers]
