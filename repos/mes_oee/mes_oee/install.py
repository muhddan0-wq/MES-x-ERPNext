"""Install / migrate hooks.

``ensure_dashboard_script`` creates the API Server Script ``mes_oee_dashboard`` from
``server_scripts/mes_oee_dashboard.py``; ``ensure_board_script`` does the same for ``mes_oee_board``
(the read-only bridge to ``mes_oee.api.get_oee_board``). The AppSmith widgets only allow paths matching
``^/api/method/mes_[a-z_]+$``, so they cannot call ``mes_oee.api.get_oee`` directly; the
Server Script forwards to it with ``frappe.call`` (available in the Server Script sandbox).

Run by hand with:  bench --site <site> execute mes_oee.install.ensure_scripts
"""

from __future__ import annotations

import os

import frappe

API_METHOD = "mes_oee_dashboard"
BOARD_METHOD = "mes_oee_board"
MARKER = "# managed by mes_oee"
SCRIPTS_DIR = os.path.join(os.path.dirname(__file__), "server_scripts")
SCRIPT_PATH = os.path.join(SCRIPTS_DIR, "mes_oee_dashboard.py")


def after_install():
    ensure_settings()
    ensure_scripts()


def after_migrate():
    ensure_scripts()


def ensure_scripts() -> list[str]:
    return [ensure_dashboard_script(), ensure_board_script()]


def ensure_board_script() -> str:
    return ensure_script(BOARD_METHOD)


def ensure_settings():
    """Save OEE Settings once so its defaults are stored."""
    doc = frappe.get_single("OEE Settings")
    if doc.use_bom_operation_time is None:
        doc.use_bom_operation_time = 1
    if doc.unknown_time_is_loss is None:
        doc.unknown_time_is_loss = 1
    doc.save(ignore_permissions=True)


def script_source(method: str = API_METHOD) -> str:
    with open(os.path.join(SCRIPTS_DIR, method + ".py"), encoding="utf-8") as fh:
        return fh.read()


def ensure_dashboard_script() -> str:
    return ensure_script(API_METHOD)


def ensure_script(method: str) -> str:
    """Create or refresh one wrapper. Returns what happened (also printed during migrate)."""
    source = script_source(method)
    try:
        name = frappe.db.get_value("Server Script", {"script_type": "API", "api_method": method})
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
            doc = frappe.get_doc({"doctype": "Server Script", "__newname": method, "script_type": "API",
                                  "api_method": method, "allow_guest": 0, "disabled": 0, "script": source})
            doc.insert(ignore_permissions=True, set_name=method)
            msg = f"Server Script {method} created"
        frappe.db.commit()
    except Exception:
        frappe.log_error(title=f"mes_oee: could not create Server Script {method}")
        msg = (f"mes_oee: could not create the Server Script {method} (see Error Log). Server "
               "Scripts must be enabled: bench set-config -g server_script_enabled 1. Or create it by "
               f"hand from mes_oee/server_scripts/{method}.py")
    print(msg)
    return msg
