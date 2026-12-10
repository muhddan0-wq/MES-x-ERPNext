"""/mes and /mes/<page>: one MES page, for a signed-in ERPNext user with an MES role.

The page is the AppSmith widget unchanged (mes_web/pages/, extracted from the export) plus mes-bridge.js, composed by
mes_web.render. Its calls go to /api/method/mes_* on this same ERPNext with the user's session cookie and CSRF token,
so they run as that user and the mes_* Server Scripts check that user's roles. No API key or secret is used.
"""
import ast
import re
from urllib.parse import urlencode

import frappe

from mes_web import render

no_cache = 1
sitemap = 0

# Work Orders, as in AppSmith (its first page). The Plant Dashboard is a wall display with no page menu, so opening
# /mes there left people with only the station tiles and no way to the other pages.
DEFAULT_PAGE = "work-orders"
# Who may open the pages: the roles the MES server scripts accept (planning: Manufacturing *; shopfloor also
# Maintenance *). The server scripts check again on every call, so this only spares others a page of errors.
MES_ROLES = {"Manufacturing User", "Manufacturing Manager", "System Manager", "Maintenance User", "Maintenance Manager"}


def _plant_settings():
    """Plant floor, company and brand for the page labels: site_config "mes_web" first, else what the MES install
    rendered into the prelude of the mes_work_orders Server Script ("PLANT_FLOOR": '...', "COMPANY": '...')."""
    conf = dict(frappe.conf.get("mes_web") or {})
    if conf.get("plant_floor") and conf.get("company"):
        return conf
    script = frappe.db.get_value("Server Script", "mes_work_orders", "script") or ""
    for key, field in (("PLANT_FLOOR", "plant_floor"), ("COMPANY", "company"), ("BRAND", "brand")):
        m = re.search(r'^\s*"%s":\s*(.+?),\s*$' % key, script, re.M)
        if m and not conf.get(field):
            try:
                conf[field] = ast.literal_eval(m.group(1))
            except (ValueError, SyntaxError):
                pass
    return conf


def _origin():
    req = frappe.request
    proto = (req.headers.get("X-Forwarded-Proto") or req.scheme or "http").split(",")[0].strip()
    host = req.headers.get("X-Forwarded-Host") or req.host
    return f"{proto}://{host}"


def get_context(context):
    slug = (frappe.form_dict.get("mes_page") or "").strip("/")
    if not slug:
        frappe.local.flags.redirect_location = f"/mes/{DEFAULT_PAGE}"
        raise frappe.Redirect(302)
    if frappe.session.user == "Guest":
        qs = frappe.request.query_string.decode() if frappe.request and frappe.request.query_string else ""
        here = f"/mes/{slug}" + (f"?{qs}" if qs else "")
        frappe.local.flags.redirect_location = "/login?" + urlencode({"redirect-to": here})
        raise frappe.Redirect(302)
    page = render.page_by_slug(slug)
    if not page:
        raise frappe.DoesNotExistError(f"No MES page {slug}")
    if frappe.session.user != "Administrator" and not (set(frappe.get_roles()) & MES_ROLES):
        raise frappe.PermissionError("The MES needs a Manufacturing or Maintenance role in ERPNext")

    major = int(str(frappe.__version__).split(".")[0] or 16)
    desk = "/desk/" if major >= 16 else "/app/"
    origin = _origin()
    plant = _plant_settings()
    config = {
        "user": frappe.session.user,
        "full_name": frappe.utils.get_fullname(frappe.session.user),
        "csrf": frappe.sessions.get_csrf_token(),
        "desk": origin + desk.rstrip("/"),
        "login": "/login",
        "base": "/mes/",
    }
    pairs = render.replacements(origin, desk, plant.get("plant_floor"), plant.get("company"), plant.get("brand"))
    context.no_cache = 1
    context.mes_document = render.render(slug, config, pairs)
    return context
