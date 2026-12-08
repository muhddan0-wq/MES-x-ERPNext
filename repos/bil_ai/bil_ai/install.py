"""Install and migrate hooks: the BIL roles and the restricted trigger user.

Nothing here touches ERPNext documents or Flow configuration. Runs on any ERPNext v16.60+ site."""

from __future__ import annotations

import frappe

BIL_USER_ROLE = "BIL User"
BIL_MANAGER_ROLE = "BIL Manager"
TRIGGER_USER = "bil-ai-trigger@bil.local"


def after_install() -> None:
    ensure_setup()


def after_migrate() -> None:
    ensure_setup()


def ensure_setup() -> None:
    ensure_role(BIL_USER_ROLE)
    ensure_role(BIL_MANAGER_ROLE)
    ensure_trigger_user()
    settings = frappe.get_single("BIL Settings")
    if settings.trigger_user != TRIGGER_USER:
        settings.trigger_user = TRIGGER_USER
        settings.flags.ignore_permissions = True
        settings.save()


def ensure_role(name: str) -> None:
    if not frappe.db.exists("Role", name):
        frappe.get_doc({"doctype": "Role", "role_name": name, "desk_access": 1}).insert(ignore_permissions=True)


def ensure_trigger_user() -> None:
    """The account automated BIL runs (Flow Triggers, Phase 8) run as. It holds only the BIL User role: no
    ERPNext roles, so no submit, cancel or delete rights anywhere. Read access for triggers is granted
    deliberately per doctype when the triggers arrive, never by giving this user a broad role."""
    if frappe.db.exists("User", TRIGGER_USER):
        user = frappe.get_doc("User", TRIGGER_USER)
    else:
        user = frappe.get_doc({
            "doctype": "User",
            "email": TRIGGER_USER,
            "first_name": "BIL AI",
            "last_name": "Trigger",
            "user_type": "System User",
            "send_welcome_email": 0,
            "enabled": 1,
        })
        user.flags.no_welcome_mail = True
        user.insert(ignore_permissions=True)
    roles = {r.role for r in user.roles}
    extra = roles - {BIL_USER_ROLE}
    if roles != {BIL_USER_ROLE}:
        user.set("roles", [r for r in user.roles if r.role == BIL_USER_ROLE])
        if BIL_USER_ROLE not in roles:
            user.append("roles", {"role": BIL_USER_ROLE})
        user.flags.ignore_permissions = True
        user.save()
        if extra:
            print(f"BIL AI: removed roles {sorted(extra)} from {TRIGGER_USER}; it keeps only {BIL_USER_ROLE}")
