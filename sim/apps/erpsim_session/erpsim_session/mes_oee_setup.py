"""mes_oee settings on the SIM site (Phase 11): mirror the simulator's planned-stop rules where ERPNext data allows.

The sim console's OEE (Phase 9) treats SETUP up to the setup allowance (30 min) as planned. The MES's OEE (mes_oee on
this site) sees a setup only as the Downtime Entry the machine engine writes ("Excessive machine set up time", Phase
10), so an OEE Downtime Rule with the same allowance makes the two agree. The sim's other planned states (IDLE before
the first job, IDLE/no_work, OFFLINE) write no Downtime Entry before 2026-12-07; the differences are listed in
docs/SIMULATOR-PROGRESS.md (Phase 11).

Since 2026-12-07 (owner choice "Sim writes idle downtime") they do: the machine engine writes a Downtime Entry with stop
reason "No work scheduled" (IDLE before the first job, back-dated to the shift start; IDLE/no_work) or "Machine not
scheduled" (OFFLINE). ERPNext's stop_reason Select lacks both, so `ensure_stop_reasons` adds them on this site through a
Property Setter, and RULES marks both planned with no time limit, like the sim console.

Run on the sim only:  bench --site sim.localhost execute erpsim_session.mes_oee_setup.ensure_rules
"""

from __future__ import annotations

import frappe

from . import machine_state as ms
from .guard import assert_simulation_site

SETUP_REASON = "Excessive machine set up time"
RULES = [
    {"reason": SETUP_REASON, "planned": 1, "max_planned_minutes": 30, "category": "Changeover"},
    {"reason": ms.NO_WORK_REASON, "planned": 1, "max_planned_minutes": 0, "category": "No Work"},
    {"reason": ms.NOT_SCHEDULED_REASON, "planned": 1, "max_planned_minutes": 0, "category": "No Work"},
]


def ensure_stop_reasons() -> str:
    """Add the sim's planned-idle stop reasons to Downtime Entry.stop_reason (a Property Setter on this site only;
    ERPNext's own options are kept, in their order). Sim only; idempotent."""
    assert_simulation_site()
    from frappe.custom.doctype.property_setter.property_setter import make_property_setter

    field = frappe.get_meta("Downtime Entry").get_field("stop_reason")
    have = [o for o in (field.options or "").split("\n") if o.strip()]
    missing = [r for r in ms.PLANNED_STOP_REASONS if r not in have]
    if not missing:
        return "ok stop reasons"
    make_property_setter("Downtime Entry", "stop_reason", "options", "\n".join(have + missing), "Text",
                         validate_fields_for_doctype=False)
    frappe.clear_cache(doctype="Downtime Entry")
    return f"added stop reasons {missing}"


def ensure_rules() -> list[str]:
    assert_simulation_site()
    out = [ensure_stop_reasons()]                         # the sim writes them even without mes_oee
    if not frappe.db.exists("DocType", "OEE Downtime Rule"):
        frappe.db.commit()
        frappe.throw("mes_oee is not installed on this site (no OEE Downtime Rule DocType)")
    for rule in RULES:
        name = frappe.db.get_value("OEE Downtime Rule", {"reason": rule["reason"]})
        if name:
            doc = frappe.get_doc("OEE Downtime Rule", name)
            changed = {k: v for k, v in rule.items() if doc.get(k) != v}
            if changed:
                doc.update(changed)
                doc.save(ignore_permissions=True)
                out.append(f"updated {rule['reason']}: {changed}")
            else:
                out.append(f"ok {rule['reason']}")
        else:
            frappe.get_doc({"doctype": "OEE Downtime Rule", **rule}).insert(ignore_permissions=True)
            out.append(f"added {rule['reason']}")
    frappe.db.commit()
    print("; ".join(out))
    return out


def admin_api_key() -> dict:
    """A fresh API key for the SIM Administrator: the install key `python sim/erpsim.py mes-init` puts in the sim MES
    settings file (outside git) for mesbox setup. Sim only; prints one JSON line for the caller to read."""
    assert_simulation_site()
    import json

    from frappe.core.doctype.user.user import generate_keys

    frappe.set_user("Administrator")
    res = generate_keys("Administrator") or {}
    key = res.get("api_key") or frappe.db.get_value("User", "Administrator", "api_key")
    frappe.db.commit()
    print(json.dumps({"api_key": key, "api_secret": res.get("api_secret")}))


def ensure_mes_admin(email: str = "sim.supervisor@example.com") -> str:
    """The sim MES's AppSmith admin must also be an ERPNext user with shopfloor rights (the shopfloor pages act as the
    AppSmith login). AppSmith refuses emails whose domain has no real top-level domain (e.g. @local.test), so the sim
    gets its own supervisor at the reserved example.com domain. Sim only; idempotent."""
    assert_simulation_site()
    roles = ["Manufacturing Manager", "Manufacturing User"]
    if frappe.db.exists("User", email):
        user = frappe.get_doc("User", email)
        have = {r.role for r in user.roles}
        missing = [r for r in roles if r not in have]
        if missing or not user.enabled:
            user.enabled = 1
            user.add_roles(*missing)
        msg = f"ok {email}" if not missing else f"updated {email}: {missing}"
    else:
        user = frappe.get_doc({"doctype": "User", "email": email, "first_name": "Sim", "last_name": "Supervisor",
                               "user_type": "System User", "send_welcome_email": 0, "enabled": 1,
                               "roles": [{"role": r} for r in roles]})
        user.insert(ignore_permissions=True)
        msg = f"added {email}"
    frappe.db.commit()
    print(msg)
    return msg
