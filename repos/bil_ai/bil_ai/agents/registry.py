"""The BIL agents, as Flow declares them through the `flow_agents` hook.

`agents()` returns the BIL Coordinator with the five specialists as its sub-agents. Flow writes them as
system-generated Flow Agents named `bil_ai/<name>`; the desk may switch their model or disable them, nothing else.
Specialists get only bil_ai tools; Flow adds its own `subagent` tool to the coordinator. No agent ever gets Flow's
execute, delete, call_api or update tools (tests assert it)."""

from __future__ import annotations

import click
import frappe
from frappe.flow import Agent

from bil_ai.agents import business_intelligence, coordinator, inventory, manufacturing, mes_oee, procurement
from bil_ai.tools import discovery_tools as d

SPECIALISTS = {
    procurement: [d.list_companies, d.list_warehouses, d.search_items, d.search_suppliers],
    manufacturing: [d.list_companies, d.list_warehouses, d.list_workstations, d.search_items],
    inventory: [d.list_companies, d.list_warehouses, d.search_items],
    mes_oee: [d.list_companies, d.list_workstations],
    business_intelligence: [d.list_companies, d.list_warehouses, d.search_items, d.search_suppliers],
}

# Flow's built-in tools no BIL agent may hold (Flow names them frappe/<slug>).
FORBIDDEN_BUILTINS = {"frappe/execute", "frappe/delete", "frappe/call_api", "frappe/update"}


def resolve_model() -> str | None:
    """BIL Settings.default_model if set and present, else the first enabled chat (non-embedding) Flow Model."""
    model = frappe.db.get_single_value("BIL Settings", "default_model") if frappe.db.table_exists("BIL Settings") \
        else None
    if model and frappe.db.exists("Flow Model", model):
        return model
    return frappe.db.get_value("Flow Model", {"enabled": 1, "embedding": 0}, "name", order_by="creation asc")


def build_agents(model: str) -> list[Agent]:
    """The coordinator (with its five specialists) for `model`. Touches nothing until Flow syncs it."""
    subs = [Agent(name=m.NAME, model=model, description=m.DESCRIPTION, instructions=m.INSTRUCTIONS, tools=list(tools),
                  max_iterations=30)
            for m, tools in SPECIALISTS.items()]
    return [Agent(name=coordinator.NAME, model=model, description=coordinator.DESCRIPTION,
                  instructions=coordinator.INSTRUCTIONS, sub_agents=subs, max_iterations=40)]


def agents() -> list[Agent]:
    """flow_agents hook. No Flow Model on the site: nothing to sync yet (Flow Agent needs a model)."""
    model = resolve_model()
    if not model:
        click.secho("BIL AI: no enabled Flow Model on this site, so the BIL agents are not synced yet. Add a model, "
                    "then run: bench --site <site> execute bil_ai.setup.sync", fg="yellow")
        return []
    return build_agents(model)
