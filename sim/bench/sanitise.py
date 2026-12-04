"""Sanitise the freshly loaded simulation site. Runs inside erpsim-bench-1 from the sites folder:
    ERPSIM_SITE=sim.localhost ERPSIM_API_USER=... ERPSIM_ADMIN_PASSWORD=... ../env/bin/python sanitise.py
Copied in and started by `python sim/erpsim.py sanitise`. Prints ERPSIM_API_KEY / ERPSIM_API_SECRET lines,
which erpsim.py moves into the secrets file without echoing them.
"""
import os

import frappe
from frappe.utils.password import update_password

LIVE_DB = "_3b87344c91a8f6dd"
SOURCE_API_USER = "appsmith-mes@local.test"
BANNER = ('<div style="background:#b91c1c;color:#fff;padding:6px 12px;font-weight:700;text-align:center">'
          "SIMULATION ENVIRONMENT &mdash; sim.localhost:8010 &mdash; disposable data, reset at any time. "
          "This is not the live demo.</div>")

site = os.environ["ERPSIM_SITE"]
api_user = os.environ["ERPSIM_API_USER"]
frappe.init(site=site, sites_path=".")
conf = frappe.get_site_config()
if conf.get("simulation_environment") != 1 or conf.get("db_name") in (None, LIVE_DB) or site == "frontend":
    raise SystemExit("refusing: not a simulation site")
frappe.connect()
frappe.set_user("Administrator")

# 1. Integrations off (the live site posts Stock Entry / Delivery Note / Stock Reconciliation webhooks to ngrok).
for name in frappe.get_all("Webhook", pluck="name"):
    frappe.db.set_value("Webhook", name, "enabled", 0, update_modified=False)
for name in frappe.get_all("Email Account", pluck="name"):
    frappe.db.set_value("Email Account", name, {"enable_incoming": 0, "enable_outgoing": 0}, update_modified=False)
frappe.db.set_single_value("System Settings", "enable_scheduler", 0)
if frappe.db.table_exists("Sessions"):
    frappe.db.delete("Sessions")

# 2. Visible marker.
if frappe.get_meta("Navbar Settings").has_field("announcement_widget"):
    frappe.db.set_single_value("Navbar Settings", "announcement_widget", BANNER)
if frappe.get_meta("Website Settings").has_field("banner_html"):     # website pages incl. /login
    frappe.db.set_single_value("Website Settings", "banner_html", BANNER)
for doctype in ("System Settings", "Website Settings"):
    if frappe.get_meta(doctype).has_field("app_name"):
        frappe.db.set_single_value(doctype, "app_name", "ERPNext SIMULATION")

# 3. Sim-only Administrator password.
update_password("Administrator", os.environ["ERPSIM_ADMIN_PASSWORD"])

# 4. Sim-only API user with the same roles as the live Appsmith API user.
roles = frappe.get_all("Has Role", filters={"parent": SOURCE_API_USER, "parenttype": "User"}, pluck="role")
if frappe.db.exists("User", api_user):
    user = frappe.get_doc("User", api_user)
else:
    user = frappe.get_doc({"doctype": "User", "email": api_user, "first_name": "Appsmith MES", "last_name": "SIM",
                           "user_type": "System User", "send_welcome_email": 0, "enabled": 1})
    user.insert(ignore_permissions=True)
user.set("roles", [])
for r in roles:
    user.append("roles", {"role": r})
api_key = frappe.generate_hash(length=15)
api_secret = frappe.generate_hash(length=15)
user.api_key = api_key
user.api_secret = api_secret
user.save(ignore_permissions=True)
frappe.db.commit()

print("installed apps:", ", ".join(frappe.get_installed_apps()))
print("webhooks enabled:", frappe.db.count("Webhook", {"enabled": 1}))
print("users with api keys:", frappe.get_all("User", filters={"api_key": ["is", "set"]}, pluck="name"))
print("sim api user roles:", ", ".join(sorted(roles)))
print(f"ERPSIM_API_KEY={api_key}")
print(f"ERPSIM_API_SECRET={api_secret}")
frappe.destroy()
