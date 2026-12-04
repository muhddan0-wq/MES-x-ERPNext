"""In-site guard: this app only ever acts on the erpsim simulation site.

It mirrors the Phase 2 guards that the bench start script and sim/erpsim.py apply on the host side:
the `SIMULATION_ENVIRONMENT` sentinel in the sites folder, `simulation_environment: 1` in
site_config.json, the sim DB name, and the live denylist (site `frontend`, DB `_3b87344c91a8f6dd`).
It runs before install (so the app cannot be installed on the live site) and on every API call.
"""
from __future__ import annotations

import os

import frappe

SIM_DB = "_erpsim_sim"
SENTINEL = "SIMULATION_ENVIRONMENT"
LIVE_DB = "_3b87344c91a8f6dd"
LIVE_SITE = "frontend"


class NotSimulationEnvironment(frappe.PermissionError):
    pass


def environment_key() -> str:
    """The key that identifies one simulation environment (the site). The UNIQUE lock column holds it."""
    return frappe.local.site


def check_simulation_site() -> list[str]:
    """Every reason this site is not the simulation site (empty list = it is)."""
    conf = frappe.local.conf or {}
    site = getattr(frappe.local, "site", None)
    problems = []
    if conf.get("simulation_environment") != 1:
        problems.append("site_config simulation_environment is not 1")
    db_name = conf.get("db_name")
    if db_name == LIVE_DB:
        problems.append("site DB is the live DB")
    elif db_name != SIM_DB:
        problems.append(f"site DB {db_name!r} is not the sim DB {SIM_DB}")
    if site == LIVE_SITE:
        problems.append("site is the live site")
    sites_path = getattr(frappe.local, "sites_path", None) or "."
    if not os.path.isfile(os.path.join(sites_path, SENTINEL)):
        problems.append(f"sites folder has no {SENTINEL} sentinel")
    return problems


def assert_simulation_site() -> None:
    problems = check_simulation_site()
    if problems:
        frappe.throw("Refused: this is not the erpsim simulation environment ("
                     + "; ".join(problems) + ").", NotSimulationEnvironment,
                     title="Not a simulation environment")
