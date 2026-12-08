"""Operator helpers, run with `bench --site <site> execute bil_ai.setup.<name>`."""

from __future__ import annotations

import frappe


def sync() -> dict:
    """Write the BIL agents and tools to the site now (Flow does this after migrate). Use after adding the
    site's first Flow Model, or after changing BIL Settings.default_model on a site that has no BIL agents yet."""
    from frappe.flow.lib.agent import sync_agents, sync_tools

    sync_tools()
    sync_agents()
    frappe.db.commit()
    return status()


def status() -> dict:
    """What is configured: the model BIL would use, the synced BIL agents and their tools."""
    from bil_ai.agents.registry import resolve_model

    agents = frappe.get_all("Flow Agent", filters={"app": "bil_ai"}, fields=["name", "model", "enabled"],
                            order_by="name")
    for a in agents:
        a["tools"] = frappe.get_all("Flow Agent Tool", filters={"parent": a["name"]}, pluck="tool", order_by="idx")
        a["sub_agents"] = frappe.get_all("Flow Agent Sub Agent", filters={"parent": a["name"]}, pluck="agent",
                                         order_by="idx")
    out = {"model": resolve_model(), "agents": agents,
           "tools": frappe.get_all("Flow Tool", filters={"name": ["like", "bil_ai/%"]}, pluck="name")}
    print(frappe.as_json(out))
    return out
