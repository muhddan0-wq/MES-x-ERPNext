"""Install hooks: refuse any site that is not the simulation site; create and grant the session role."""
from __future__ import annotations

import frappe

from erpsim_session.guard import assert_simulation_site

ROLE = "Simulation Manager"
SIM_API_USER = "appsmith-mes-sim@local.test"


def before_install():
    assert_simulation_site()          # raises on the live site, before any DocType is created
    if not frappe.db.exists("Role", ROLE):   # created first: the DocType permissions name it
        frappe.get_doc({"doctype": "Role", "role_name": ROLE, "desk_access": 1}).insert(ignore_permissions=True)


def after_install():
    assert_simulation_site()
    for user in ("Administrator", SIM_API_USER):
        if frappe.db.exists("User", user) and not frappe.db.exists(
                "Has Role", {"parent": user, "parenttype": "User", "role": ROLE}):
            frappe.get_doc("User", user).add_roles(ROLE)
    frappe.db.commit()
