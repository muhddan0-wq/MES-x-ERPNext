"""Install / migrate hooks.

``ensure_dashboard_script`` creates the API Server Script ``mes_oee_dashboard`` from
``server_scripts/mes_oee_dashboard.py``. The AppSmith widgets only allow paths matching
``^/api/method/mes_[a-z_]+$``, so they cannot call ``mes_oee.api.get_oee`` directly; the
Server Script forwards to it with ``frappe.call`` (available in the Server Script sandbox).

Run by hand with:  bench --site <site> execute mes_oee.install.ensure_dashboard_script
"""

from __future__ import annotations

import os

import frappe

API_METHOD = "mes_oee_dashboard"
MARKER = "# managed by mes_oee"
SCRIPT_PATH = os.path.join(os.path.dirname(__file__), "server_scripts", "mes_oee_dashboard.py")


def after_install():
    ensure_settings()
    ensure_dashboard_script()


def after_migrate():
    ensure_dashboard_script()


def ensure_settings():
    """Save OEE Settings once so its defaults are stored."""
    doc = frappe.get_single("OEE Settings")
    if doc.use_bom_operation_time is None:
        doc.use_bom_operation_time = 1
    if doc.unknown_time_is_loss is None:
        doc.unknown_time_is_loss = 1
    doc.save(ignore_permissions=True)


def script_source() -> str:
    with open(SCRIPT_PATH, encoding="utf-8") as fh:
        return fh.read()


def ensure_dashboard_script() -> str:
    """Create or refresh the wrapper. Returns what happened (also printed during migrate)."""
    source = script_source()
    try:
        name = frappe.db.get_value("Server Script", {"script_type": "API", "api_method": API_METHOD})
        if name:
            doc = frappe.get_doc("Server Script", name)
            if not (doc.script or "").startswith(MARKER):
                msg = f"Server Script {name} has local edits (no '{MARKER}' line); left unchanged"
            elif doc.script == source and not doc.disabled:
                msg = f"Server Script {name} is up to date"
            else:
                doc.script, doc.disabled = source, 0
                doc.save(ignore_permissions=True)
                msg = f"Server Script {name} updated"
        else:
            doc = frappe.get_doc({"doctype": "Server Script", "__newname": API_METHOD, "script_type": "API",
                                  "api_method": API_METHOD, "allow_guest": 0, "disabled": 0, "script": source})
            doc.insert(ignore_permissions=True, set_name=API_METHOD)
            msg = f"Server Script {API_METHOD} created"
        frappe.db.commit()
    except Exception:
        frappe.log_error(title="mes_oee: could not create Server Script mes_oee_dashboard")
        msg = ("mes_oee: could not create the Server Script mes_oee_dashboard (see Error Log). Server "
               "Scripts must be enabled: bench set-config -g server_script_enabled 1. Or create it by "
               "hand from mes_oee/server_scripts/mes_oee_dashboard.py")
    print(msg)
    return msg
