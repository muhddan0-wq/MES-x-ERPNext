#!/usr/bin/env python3
"""MES in a box: connect the MES to an ERPNext site with nothing but its URL and an API key.

    python mesbox.py setup   check the site, install the MES server side, import and wire the AppSmith app
    python mesbox.py check   read-only: what the site has and what is missing (no writes anywhere)
    python mesbox.py accounts  only make the ERPNext and MES logins agree (admin + sample users)
    python mesbox.py web     the web MES only (pages served by ERPNext at /mes/<page>, no AppSmith): install the MES
                             server side and the ERPNext logins; needs the mes_web app on the bench (docs/MES-WEB.md)

Configuration comes from environment variables (see .env.example at the repository root). Runs inside the
`setup` service of docker-compose.yml, but needs only the Python standard library, so it also runs on a host.

ERPNext side (over the REST API, idempotent):
  custom fields, MES DocTypes, the MES Batch Reader role, a dedicated MES API user with its own key,
  and the mes_* API Server Scripts with this site's company, plant floor and warehouses rendered in.
  Needs a key whose user is Administrator or a System Manager (plus Script Manager where that role exists).
  With a lower key it only connects, and only if the MES was already installed on that site.
AppSmith side:
  first-run admin account, import of the exact app export in appsmith/app/, datasource URL and key,
  ERPNext links in the pages, publish.
"""
import hashlib
import html
from http import cookiejar
import json
import os
import pathlib
import secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

import mes_schema

HERE = pathlib.Path(__file__).resolve().parent


def first_existing(*paths):
    for p in paths:
        if p.exists():
            return p
    return paths[-1]


APP_JSON = first_existing(pathlib.Path("/mes/app/MES_TEST.json"), HERE.parent.parent / "appsmith" / "app" / "MES_TEST.json")
SCRIPTS_DIR = first_existing(pathlib.Path("/mes/erpnext/server_scripts"), HERE.parent / "erpnext" / "server_scripts")
STATE_FILE = pathlib.Path(os.environ.get("MESBOX_STATE_DIR", "/state" if pathlib.Path("/state").is_dir() else str(HERE / ".state"))) / "mesbox.json"
IN_CONTAINER = pathlib.Path("/.dockerenv").exists()

APP_NAME = "MES"
PRELUDE_MARKER = "    @@SITE@@"
# Strings in the app export that point at the ERPNext the app was built against.
EXPORT_DESK = "http://localhost:8000/desk/"
EXPORT_PUBLIC = "http://localhost:8000"
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "0.0.0.0"}


class Blocked(Exception):
    """A precondition is not met. The message tells the person what to do."""


def log(msg=""):
    print(msg, flush=True)


def step(title):
    log("")
    log("== " + title)


# --------------------------------------------------------------------------------------------- HTTP

class HttpError(Exception):
    def __init__(self, status, body, url):
        self.status, self.body, self.url = status, body, url
        super().__init__(f"HTTP {status} from {url}: {body[:300]}")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def http(method, url, headers=None, body=None, opener=None, timeout=90):
    req = urllib.request.Request(url, data=body, method=method, headers=headers or {})
    try:
        with (opener or urllib.request.build_opener()).open(req, timeout=timeout) as r:
            return r.status, r.headers, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        if 300 <= e.code < 400:
            return e.code, e.headers, ""
        raise HttpError(e.code, e.read().decode("utf-8", "replace"), url) from None


def frappe_error(body):
    """The readable part of a Frappe error response."""
    try:
        d = json.loads(body)
    except ValueError:
        return body[:300]
    msgs = []
    for raw in json.loads(d.get("_server_messages") or "[]"):
        try:
            msgs.append(json.loads(raw).get("message", raw))
        except ValueError:
            msgs.append(raw)
    if msgs:
        return "; ".join(str(m) for m in msgs)
    if d.get("exception"):
        return str(d["exception"]).splitlines()[-1]
    return d.get("exc_type") or body[:300]


# ------------------------------------------------------------------------------------------ ERPNext

class Erp:
    def __init__(self, url, key, secret, site_name=""):
        self.url = url.rstrip("/")
        self.headers = {"Authorization": f"token {key}:{secret}", "Accept": "application/json"}
        if site_name:
            self.headers["X-Frappe-Site-Name"] = site_name

    def call(self, method, path, params=None, data=None):
        url = self.url + path
        if params:
            url += "?" + urllib.parse.urlencode({k: v if isinstance(v, str) else json.dumps(v) for k, v in params.items()})
        headers = dict(self.headers)
        body = None
        if data is not None:
            body = json.dumps(data).encode()
            headers["Content-Type"] = "application/json"
        _, _, text = http(method, url, headers, body)
        return json.loads(text) if text else {}

    def method(self, name, **kwargs):
        return self.call("POST", "/api/method/" + name, data=kwargs).get("message")

    def get_value(self, name, **kwargs):
        return self.call("GET", "/api/method/" + name, params=kwargs).get("message")

    def doc(self, doctype, name):
        try:
            return self.call("GET", f"/api/resource/{q(doctype)}/{q(name)}")["data"]
        except HttpError as e:
            if e.status == 404:
                return None
            raise

    def exists(self, doctype, name):
        return self.doc(doctype, name) is not None

    def list(self, doctype, filters=None, fields=None, limit=0):
        params = {"fields": fields or ["name"], "limit_page_length": limit}
        if filters:
            params["filters"] = filters
        return self.call("GET", f"/api/resource/{q(doctype)}", params=params)["data"]

    def insert(self, doc):
        return self.call("POST", f"/api/resource/{q(doc['doctype'])}", data=doc)["data"]

    def update(self, doctype, name, data):
        return self.call("PUT", f"/api/resource/{q(doctype)}/{q(name)}", data=data)["data"]


def q(s):
    return urllib.parse.quote(s, safe="")


# ----------------------------------------------------------------------------------------- settings

def env(name, default=""):
    return (os.environ.get(name) or default).strip()


def internal_url(public_url):
    """How the containers reach ERPNext. localhost in a container is the container itself."""
    override = env("ERPNEXT_INTERNAL_URL")
    if override:
        return override.rstrip("/")
    p = urllib.parse.urlsplit(public_url)
    if IN_CONTAINER and (p.hostname or "") in LOCAL_HOSTS:
        netloc = "host.docker.internal" + (f":{p.port}" if p.port else "")
        return urllib.parse.urlunsplit((p.scheme, netloc, p.path, "", "")).rstrip("/")
    return public_url.rstrip("/")


def load_settings():
    s = {
        "erp_url": env("ERPNEXT_URL").rstrip("/"),
        "key": env("ERPNEXT_API_KEY"),
        "secret": env("ERPNEXT_API_SECRET"),
        "site_name": env("ERPNEXT_SITE_NAME"),
        "api_user_mode": env("MES_API_USER", "dedicated").lower(),
        "api_user_email": env("MES_API_USER_EMAIL", "mes-box-api@mesbox.local"),
        "appsmith_url": env("APPSMITH_INTERNAL_URL", "http://appsmith" if IN_CONTAINER else "http://localhost:" + env("MES_PORT", "8081")).rstrip("/"),
        "appsmith_public": env("APPSMITH_PUBLIC_URL", "http://localhost:" + env("MES_PORT", "8081")).rstrip("/"),
        "admin_email": env("MES_ADMIN_EMAIL"),
        "admin_password": env("MES_ADMIN_PASSWORD"),
        "admin_name": env("MES_ADMIN_NAME", "MES Admin"),
    }
    missing = [k for k, v in (("ERPNEXT_URL", s["erp_url"]), ("ERPNEXT_API_KEY", s["key"]),
                              ("ERPNEXT_API_SECRET", s["secret"])) if not v]
    if missing:
        raise Blocked("Set " + ", ".join(missing) + " in .env (copy .env.example to .env first).")
    if not s["erp_url"].startswith(("http://", "https://")):
        raise Blocked(f"ERPNEXT_URL must start with http:// or https:// (got {s['erp_url']!r}).")
    if s["api_user_mode"] not in ("dedicated", "same"):
        raise Blocked("MES_API_USER must be 'dedicated' or 'same'.")
    s["erp_internal"] = internal_url(s["erp_url"])
    return s


def load_state():
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_state(state):
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2), encoding="utf-8")
    os.replace(tmp, STATE_FILE)
    try:
        os.chmod(STATE_FILE, 0o600)
    except OSError:
        pass


# ------------------------------------------------------------------------------------ ERPNext steps

def connect(s):
    step(f"Connecting to ERPNext at {s['erp_internal']}")
    erp = Erp(s["erp_internal"], s["key"], s["secret"], s["site_name"])
    try:
        user = erp.get_value("frappe.auth.get_logged_user")
    except HttpError as e:
        if e.status in (401, 403):
            raise Blocked("ERPNext rejected the API key and secret (HTTP %s). In ERPNext open the user, "
                          "API Access > Generate Keys, and copy both into .env." % e.status)
        if e.status == 404:
            raise Blocked(f"{s['erp_internal']} answered 404. Check ERPNEXT_URL, and set ERPNEXT_SITE_NAME "
                          "if the bench serves several sites.")
        raise Blocked(f"ERPNext answered HTTP {e.status}: {frappe_error(e.body)}")
    except (urllib.error.URLError, OSError) as e:
        hint = ""
        if IN_CONTAINER:
            hint = (" The setup container reaches ERPNext at this address. If ERPNext runs on this computer, "
                    "use http://localhost:<port> in ERPNEXT_URL (it is mapped to host.docker.internal), "
                    "or set ERPNEXT_INTERNAL_URL.")
        raise Blocked(f"Cannot reach ERPNext at {s['erp_internal']}: {getattr(e, 'reason', e)}.{hint}")
    versions = {}
    try:
        versions = erp.get_value("frappe.utils.change_log.get_versions") or {}
    except HttpError:
        pass
    fv = (versions.get("frappe") or {}).get("version", "?")
    ev = (versions.get("erpnext") or {}).get("version", "not installed")
    log(f"ok    signed in as {user}; Frappe {fv}, ERPNext {ev}")
    if "erpnext" not in versions and versions:
        raise Blocked("This Frappe site does not have the ERPNext app installed.")
    roles = []
    if user == "Administrator":
        admin = True
    else:
        me = erp.doc("User", user) or {}
        roles = [r["role"] for r in me.get("roles", [])]
        admin = "System Manager" in roles
    try:
        major = int(str(fv).split(".")[0])
    except ValueError:
        major = 16
    return erp, {"user": user, "roles": roles, "admin": admin, "frappe_major": major, "versions": versions}


def pick(erp, label, env_name, candidates, describe):
    """One value for a site setting: from .env, else the only candidate, else stop with the choices."""
    value = env(env_name)
    if value:
        return value
    if len(candidates) == 1:
        log(f"ok    {label}: {candidates[0]} (only one found; set {env_name} to choose another)")
        return candidates[0]
    if not candidates:
        raise Blocked(f"No {describe} found on the ERPNext site. Create one, or set {env_name} in .env.")
    shown = ", ".join(candidates[:15]) + (" ..." if len(candidates) > 15 else "")
    raise Blocked(f"Several {describe} found: {shown}. Set {env_name} in .env to the one the MES runs.")


def single_value(erp, doctype, field):
    try:
        return (erp.doc(doctype, doctype) or {}).get(field) or ""
    except HttpError:
        return ""


def discover_site(erp, who):
    step("Reading the plant from ERPNext")
    companies = [c["name"] for c in erp.list("Company")]
    default_company = single_value(erp, "Global Defaults", "default_company")
    if not env("MES_COMPANY") and default_company in companies and len(companies) > 1:
        os.environ["MES_COMPANY"] = default_company
        log(f"ok    company: {default_company} (the site default; set MES_COMPANY to choose another)")
    company = pick(erp, "company", "MES_COMPANY", companies, "companies")
    if company not in companies:
        raise Blocked(f"Company {company!r} does not exist (MES_COMPANY). Companies: {', '.join(companies)}")

    floors = [p["name"] for p in erp.list("Plant Floor", filters={"company": company})] \
        or [p["name"] for p in erp.list("Plant Floor")]
    plant_floor = pick(erp, "plant floor", "MES_PLANT_FLOOR", floors, "Plant Floors")
    if not erp.exists("Plant Floor", plant_floor):
        raise Blocked(f"Plant Floor {plant_floor!r} does not exist (MES_PLANT_FLOOR).")

    leaf = [w["name"] for w in erp.list("Warehouse", filters={"company": company, "is_group": 0})]
    defaults = {
        "stores": single_value(erp, "Stock Settings", "default_warehouse"),
        "wip": single_value(erp, "Manufacturing Settings", "default_wip_warehouse"),
        "fg": single_value(erp, "Manufacturing Settings", "default_fg_warehouse"),
    }
    wh = {}
    for key, env_name, label in (("stores", "MES_WH_STORES", "raw materials store"),
                                 ("wip", "MES_WH_WIP", "work in progress"),
                                 ("fg", "MES_WH_FG", "finished goods")):
        value = env(env_name) or (defaults[key] if defaults[key] in leaf else "")
        if not value:
            guess = [w for w in leaf if {"stores": "store", "wip": "progress", "fg": "finished"}[key] in w.lower()]
            if len(guess) == 1:
                value = guess[0]
        if not value:
            raise Blocked(f"Set {env_name} in .env: the {label} warehouse of {company}. "
                          f"Warehouses: {', '.join(leaf[:20]) or 'none'}")
        if value not in leaf:
            raise Blocked(f"Warehouse {value!r} ({env_name}) is not a warehouse of {company}.")
        wh[key] = value
        log(f"ok    {label} warehouse: {value}")

    stations = erp.list("Workstation", filters={"plant_floor": plant_floor})
    if stations:
        log(f"ok    {len(stations)} workstations on {plant_floor}")
    else:
        log(f"WARN  no Workstation has Plant Floor = {plant_floor}; the boards and the shopfloor will be empty.")
    employee_companies = [c.strip() for c in env("MES_EMPLOYEE_COMPANIES").split(",") if c.strip()]
    return {
        "COMPANY": company,
        "PLANT_FLOOR": plant_floor,
        "SITE_PREFIX": env("MES_SITE_PREFIX"),
        "WH": wh,
        "HORIZON_DAYS": int(env("MES_HORIZON_DAYS", "60")),
        "EMPLOYEE_COMPANIES": employee_companies,
    }


def ensure_custom_fields(erp):
    for dt, rows in mes_schema.CUSTOM_FIELDS.items():
        for row in rows:
            if erp.list("Custom Field", filters={"dt": dt, "fieldname": row["fieldname"]}):
                log(f"ok    field {dt}.{row['fieldname']}")
                continue
            erp.insert(dict(row, doctype="Custom Field", dt=dt))
            log(f"added field {dt}.{row['fieldname']}")


def ensure_doctype(erp, spec):
    name = spec["name"]
    doc = erp.doc("DocType", name)
    if not doc:
        base = {"doctype": "DocType", "name": name, "module": "Manufacturing", "custom": 1, "track_changes": 1,
                "fields": spec["fields"], "permissions": spec["permissions"]}
        if spec.get("istable"):
            base.update({"istable": 1, "editable_grid": 1})
        elif spec.get("issingle"):
            base.update({"issingle": 1})
        else:
            rule = "By fieldname" if spec["autoname"].startswith("field:") else (
                "Random" if spec["autoname"] == "hash" else "Expression (old style)")
            base.update({"autoname": spec["autoname"], "naming_rule": rule, "title_field": spec["title_field"],
                         "sort_field": "creation", "sort_order": "DESC"})
        erp.insert(base)
        log(f"added DocType {name}")
        return
    changed = []
    fields = doc["fields"]
    have = {x.get("fieldname") for x in fields}
    for x in spec["fields"]:
        if x["fieldname"] not in have:
            fields.append(dict(x))
            changed.append(x["fieldname"])
        elif x["fieldtype"] == "Select":
            for row in fields:
                if row.get("fieldname") == x["fieldname"] and row.get("options") != x["options"]:
                    row["options"] = x["options"]
                    changed.append(x["fieldname"] + " options")
    rows = {p["role"]: p for p in doc.get("permissions", []) if not p.get("permlevel")}
    for p in spec["permissions"]:
        row = rows.get(p["role"])
        if not row:
            doc["permissions"].append(dict(p))
            changed.append("perm " + p["role"])
            continue
        for k in ("read", "write", "create", "delete"):
            if int(row.get(k) or 0) != p[k]:
                row[k] = p[k]
                changed.append(f"perm {p['role']} {k}")
    if changed:
        erp.update("DocType", name, {"fields": fields, "permissions": doc["permissions"]})
        log(f"upd   DocType {name}: {', '.join(changed)}")
    else:
        log(f"ok    DocType {name}")


def ensure_role(erp, role):
    if erp.exists("Role", role):
        return False
    erp.insert({"doctype": "Role", "role_name": role, "desk_access": 1})
    log(f"added role {role}")
    return True


def ensure_read_roles(erp):
    for role, doctypes in mes_schema.READ_ROLES.items():
        ensure_role(erp, role)
        for dt in doctypes:
            if erp.list("Custom DocPerm", filters={"parent": dt, "role": role, "permlevel": 0, "read": 1}):
                log(f"ok    {role} reads {dt}")
                continue
            # The permission manager copies the standard rules first, so nobody else loses access to dt.
            erp.method("frappe.core.page.permission_manager.permission_manager.add", parent=dt, role=role, permlevel=0)
            log(f"added {role} read on {dt}")


def key_works(s, key, secret):
    try:
        return Erp(s["erp_internal"], key, secret, s["site_name"]).get_value("frappe.auth.get_logged_user")
    except (HttpError, urllib.error.URLError, OSError):
        return None


def ensure_api_user(erp, s, state):
    """A dedicated, least-privilege ERPNext user whose key the AppSmith datasource uses."""
    email = s["api_user_email"]
    missing = [r for r in mes_schema.API_USER_ROLES if not erp.exists("Role", r)]
    if missing:
        raise Blocked("ERPNext has no role " + ", ".join(missing) + ". Is the ERPNext app installed on this site?")
    u = erp.doc("User", email)
    if not u:
        erp.insert({"doctype": "User", "email": email, "first_name": "MES API", "user_type": "System User",
                    "send_welcome_email": 0, "enabled": 1,
                    "roles": [{"role": r} for r in mes_schema.API_USER_ROLES]})
        log(f"added user {email}")
    else:
        have = {r["role"] for r in u.get("roles", [])}
        need = [r for r in mes_schema.API_USER_ROLES if r not in have]
        if need or not u.get("enabled"):
            roles = u.get("roles", []) + [{"role": r} for r in need]
            erp.update("User", email, {"roles": roles, "enabled": 1})
            log(f"upd   user {email}: {', '.join(need) or 'enabled'}")
        else:
            log(f"ok    user {email}")
    saved = state.get("api_user") or {}
    # Reuse a saved key whenever it still works on this ERPNext (the web install reaches it at another address than
    # the AppSmith setup container does). A new key would rotate the secret and break the other installer's copy.
    if saved.get("email") == email and key_works(s, saved.get("key", ""), saved.get("secret", "")) == email:
        log("ok    reusing its API key")
        return saved["key"], saved["secret"]
    res = erp.method("frappe.core.doctype.user.user.generate_keys", user=email) or {}
    secret = res.get("api_secret")
    key = res.get("api_key") or (erp.doc("User", email) or {}).get("api_key")
    if not (key and secret):
        raise Blocked("ERPNext did not return an API key for the MES API user.")
    state["api_user"] = {"erp": s["erp_internal"], "email": email, "key": key, "secret": secret}
    save_state(state)
    log("added API key for the MES API user (stored in the setup state volume)")
    return key, secret


def render_prelude(site, api_users, script=None):
    text = (SCRIPTS_DIR / "_prelude.py").read_text(encoding="utf-8")
    if PRELUDE_MARKER not in text:
        raise Blocked("_prelude.py has no @@SITE@@ marker")
    values = dict(site, API_USERS=api_users)
    if script:
        values["SCRIPT"] = script            # the prelude's role gate differs for the shopfloor scripts
    lines = [f'    "{k}": {v!r},' for k, v in values.items()]
    return text.replace(PRELUDE_MARKER, "\n".join(lines))


def ensure_server_scripts(erp, site, api_users):
    counts = {"added": 0, "updated": 0, "unchanged": 0}
    for path in sorted(SCRIPTS_DIR.glob("mes_*.py")):
        name = path.stem
        body = render_prelude(site, api_users, name) + "\n" + path.read_text(encoding="utf-8")
        doc = erp.doc("Server Script", name)
        try:
            if not doc:
                erp.insert({"doctype": "Server Script", "name": name, "__newname": name, "script_type": "API",
                            "api_method": name, "allow_guest": 0, "disabled": 0, "script": body})
                counts["added"] += 1
            elif (doc.get("script") != body or doc.get("disabled") or doc.get("script_type") != "API"
                  or doc.get("api_method") != name):
                # A script of this name made by hand (another type, or another api_method) would leave
                # /api/method/<name> unregistered, so those fields are set too, not only the body.
                erp.update("Server Script", name, {"script_type": "API", "api_method": name, "allow_guest": 0,
                                                   "script": body, "disabled": 0})
                counts["updated"] += 1
            else:
                counts["unchanged"] += 1
        except HttpError as e:
            msg = frappe_error(e.body)
            if "disabled" in msg.lower() or "server_script_enabled" in msg:
                raise Blocked("Server Scripts are switched off on this ERPNext site. On the ERPNext server run: "
                              "bench set-config -g server_script_enabled 1   (then restart the bench) and run setup again.")
            if e.status == 403 or "Script Manager" in msg:
                raise Blocked(f"The API key's user may not write Server Scripts ({msg}). Give the user the "
                              "Script Manager role (and System Manager), or use the Administrator's key.")
            raise Blocked(f"Installing server script {name} failed: {msg}")
    log("ok    server scripts: " + ", ".join(f"{v} {k}" for k, v in counts.items()))
    verify_server_scripts(erp)


def verify_server_scripts(erp):
    """Every mes_* file must be an enabled API Server Script whose api_method is its own name: that is what
    ERPNext looks up for /api/method/mes_xxx. A miss is what AppSmith shows as
    "Failed to get method for command mes_xxx", so stop here instead of handing over a broken app."""
    wanted = sorted(p.stem for p in SCRIPTS_DIR.glob("mes_*.py"))
    rows = erp.list("Server Script", filters=[["name", "like", "mes_%"]],
                    fields=["name", "script_type", "api_method", "disabled"])
    registered = {r["api_method"] for r in rows if r.get("script_type") == "API" and not r.get("disabled")}
    missing = [n for n in wanted if n not in registered]
    if missing:
        raise Blocked("These MES API methods are not registered on ERPNext after installing: "
                      + ", ".join(missing) + ". Check the Server Script list on the site, then run setup again.")
    log(f"ok    all {len(wanted)} MES API methods are registered on ERPNext")


def check_scripts_enabled(erp):
    try:
        enabled = erp.get_value("frappe.core.doctype.server_script.server_script.enabled")
    except HttpError:
        return
    if enabled is False:
        raise Blocked("Server Scripts are switched off on this ERPNext site. On the ERPNext server run: "
                      "bench set-config -g server_script_enabled 1   (then restart the bench) and run setup again.")
    if enabled:
        log("ok    Server Scripts are enabled on the site")


def smoke(s, key, secret):
    step("Calling the MES API with the key AppSmith will use")
    erp = Erp(s["erp_internal"], key, secret, s["site_name"])
    failed = []
    # Shopfloor calls act for an operator: the AppSmith user's email. A refusal of that person is a user
    # setup matter (reported by check_operator), not a broken install.
    for method, args in (("mes_work_orders", {}), ("mes_schedule_board", {}), ("mes_workstation_load", {}),
                         ("mes_wf_discover", {"operator": s["admin_email"]})):
        try:
            erp.call("POST", "/api/method/" + method, data=args)
            log(f"ok    {method}")
        except HttpError as e:
            msg = frappe_error(e.body)
            if args.get("operator") and (args["operator"] in msg or "Operator" in msg):
                log(f"WARN  {method}: {msg}")
                continue
            failed.append(method)
            log(f"FAIL  {method}: HTTP {e.status} {msg}")
    return failed


def check_operator(erp, email):
    """Shopfloor pages send the AppSmith login email to ERPNext as the operator."""
    u = erp.doc("User", email) if email else None
    if not u or not u.get("enabled"):
        log(f"WARN  {email or 'MES_ADMIN_EMAIL'} is not an enabled ERPNext user. Shopfloor pages act as the "
            "AppSmith user's email, so sign in to AppSmith with an email that is also an ERPNext user.")
        return
    roles = {r["role"] for r in u.get("roles", [])}
    if not roles & {"Manufacturing User", "Manufacturing Manager", "System Manager", "Maintenance User", "Maintenance Manager"}:
        log(f"WARN  ERPNext user {email} has no Manufacturing or Maintenance role; the shopfloor will refuse it.")
    else:
        log(f"ok    {email} is an ERPNext user with shopfloor rights")


# ------------------------------------------------------------------------------------------ AppSmith

class AppSmith:
    def __init__(self, url, public):
        self.url, self.public = url, public
        self.jar = cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar), NoRedirect())

    def xsrf(self):
        for c in self.jar:
            if c.name == "XSRF-TOKEN":
                return c.value
        self.call("GET", "/api/v1/users/me")
        return next((c.value for c in self.jar if c.name == "XSRF-TOKEN"), "")

    def headers(self, extra=None):
        h = {"X-Requested-By": "Appsmith", "Origin": self.public, "Accept": "application/json"}
        h.update(extra or {})
        return h

    def call(self, method, path, data=None, form=None, files=None):
        headers, body = {}, None
        if method != "GET":
            headers["X-XSRF-TOKEN"] = self.xsrf()
        if data is not None:
            body, headers["Content-Type"] = json.dumps(data).encode(), "application/json"
        elif form is not None:
            body = urllib.parse.urlencode(form).encode()
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        elif files is not None:
            boundary = uuid.uuid4().hex
            parts = []
            for field, (filename, content, ctype) in files.items():
                parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"; filename="{filename}"\r\n'
                             f"Content-Type: {ctype}\r\n\r\n".encode() + content + b"\r\n")
            body = b"".join(parts) + f"--{boundary}--\r\n".encode()
            headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
        status, rh, text = http(method, self.url + path, self.headers(headers), body, self.opener, timeout=300)
        if status in (301, 302, 303):
            return {"redirect": rh.get("Location", "")}
        d = json.loads(text) if text else {}
        meta = d.get("responseMeta") or {}
        if meta and not meta.get("success"):
            raise HttpError(meta.get("status", status), text, self.url + path)
        return d.get("data")

    def wait_ready(self, minutes=10):
        deadline = time.time() + minutes * 60
        last = ""
        while time.time() < deadline:
            try:
                self.call("GET", "/api/v1/users/me")
                return
            except (HttpError, urllib.error.URLError, OSError, ValueError) as e:
                last = str(e)[:120]
            time.sleep(5)
        raise Blocked(f"AppSmith at {self.url} did not become ready in {minutes} minutes ({last}). "
                      "Check: docker compose logs appsmith")

    def sign_in(self, email, password, name):
        me = self.call("GET", "/api/v1/users/me") or {}
        if me.get("isEmptyInstance"):
            r = self.call("POST", "/api/v1/users/super", form={
                "name": name, "email": email, "password": password, "allowCollectingAnonymousData": "false",
                "signupForNewsletter": "false", "role": "other", "useCase": "other"})
            if "error" in (r or {}).get("redirect", ""):
                raise Blocked("AppSmith refused the admin account: " + urllib.parse.unquote(r["redirect"]))
            log(f"added AppSmith admin {email}")
        else:
            r = self.call("POST", "/api/v1/login", form={"username": email, "password": password})
            if "error" in (r or {}).get("redirect", ""):
                raise Blocked(f"AppSmith already has an admin, and {email} with MES_ADMIN_PASSWORD cannot sign in. "
                              "Use that admin's email and password in .env, or start from an empty AppSmith volume.")
        me = self.call("GET", "/api/v1/users/me") or {}
        if me.get("email") != email:
            raise Blocked(f"Signed in to AppSmith as {me.get('email')!r}, not {email!r}.")
        log(f"ok    signed in to AppSmith as {email}")


# ------------------------------------------------------------------------------------------ accounts
# One account per person. ERPNext holds the user and its roles; the MES (AppSmith) login is the same email with
# the same password, and AppSmith only decides who may open the app. What a person may do in the MES is decided
# by their ERPNext roles on every call (_prelude.py mes_operator). AppSmith CE cannot sign in through ERPNext
# (OIDC is a paid AppSmith feature), so setup keeps the two copies in step from .env.
#
# The admin (MES_ADMIN_EMAIL) gets every ERPNext role and is the AppSmith instance and workspace admin.
# The sample users (created when MES_SAMPLE_PASSWORD is set) show one MES role each. AppSmith refuses emails
# without a real top-level domain (e.g. @local.test), so they use the reserved example.com domain.
SAMPLE_USERS = [
    ("mes.operator@example.com", "MES", "Operator", ["Manufacturing User"]),
    ("mes.supervisor@example.com", "MES", "Supervisor", ["Manufacturing Manager", "Manufacturing User"]),
    ("mes.maintenance@example.com", "MES", "Maintenance", ["Maintenance User"]),
]
# Roles Frappe gives by itself, and Employee, which HRMS removes from any user not linked to an Employee record.
AUTOMATIC_ROLES = {"Administrator", "Guest", "All", "Desk User", "Employee", "Employee Self Service"}


def all_roles(erp):
    rows = erp.list("Role", filters={"disabled": 0}, fields=["name"])
    return sorted(r["name"] for r in rows if r["name"] not in AUTOMATIC_ROLES)


def erp_password_ok(s, email, password):
    """True when ERPNext accepts this email and password (a fresh session, nothing is kept)."""
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if s["site_name"]:
        headers["X-Frappe-Site-Name"] = s["site_name"]
    try:
        http("POST", s["erp_internal"] + "/api/method/login", headers,
             json.dumps({"usr": email, "pwd": password}).encode())
        return True
    except HttpError as e:
        if e.status in (401, 403, 417):
            return False
        raise


def ensure_erp_account(erp, s, email, first, last, roles, password):
    """The ERPNext side of a person: enabled System User with at least these roles and this password."""
    for r in roles:
        if not erp.exists("Role", r):
            raise Blocked(f"ERPNext has no role {r!r} (needed by {email}).")
    u = erp.doc("User", email)
    if not u:
        erp.insert({"doctype": "User", "email": email, "first_name": first, "last_name": last,
                    "user_type": "System User", "send_welcome_email": 0, "enabled": 1,
                    "roles": [{"role": r} for r in roles], "new_password": password})
        log(f"added ERPNext user {email} ({len(roles)} roles)")
        return
    have = {r["role"] for r in u.get("roles", [])}
    need = [r for r in roles if r not in have]
    changes = {}
    if need or not u.get("enabled") or u.get("user_type") != "System User":
        changes.update({"roles": u.get("roles", []) + [{"role": r} for r in need], "enabled": 1,
                        "user_type": "System User"})
    if not erp_password_ok(s, email, password):
        changes["new_password"] = password
    if changes:
        erp.update("User", email, changes)
        what = ([f"{len(need)} roles"] if need else []) + (["password"] if "new_password" in changes else [])
        log(f"upd   ERPNext user {email}: {', '.join(what) or 'enabled'}")
    else:
        log(f"ok    ERPNext user {email}")


def ensure_appsmith_account(s, email, password, name):
    """The AppSmith side of a person who is not the admin: sign up with the same password if new."""
    b = AppSmith(s["appsmith_url"], s["appsmith_public"])
    r = b.call("POST", "/api/v1/login", form={"username": email, "password": password}) or {}
    if "error" not in r.get("redirect", "") and (b.call("GET", "/api/v1/users/me") or {}).get("email") == email:
        log(f"ok    AppSmith login {email}")
        return True
    r = b.call("POST", "/api/v1/users", form={"email": email, "password": password, "name": name}) or {}
    if "error" in r.get("redirect", ""):
        log(f"WARN  AppSmith login {email} exists with another password, or sign-up is off "
            f"({urllib.parse.unquote(r['redirect'])[:160]}). Reset it in AppSmith to the .env password.")
        return False
    log(f"added AppSmith login {email}")
    return True


def ensure_accounts(erp, s, admin_appsmith=None, ws_id=None, appsmith=True):
    """Make ERPNext and the MES agree on the admin and the sample users (idempotent). appsmith=False: the web MES,
    which signs in with ERPNext itself, so only the ERPNext side is made."""
    step("Accounts: one login for ERPNext and the MES")
    email, password = s["admin_email"], s["admin_password"]
    if not email or not password:
        raise Blocked("Set MES_ADMIN_EMAIL and MES_ADMIN_PASSWORD in .env (the shared ERPNext and MES admin).")
    if len(password) < 8:
        raise Blocked("MES_ADMIN_PASSWORD must be at least 8 characters.")
    a = admin_appsmith
    if a is None and appsmith:
        a = AppSmith(s["appsmith_url"], s["appsmith_public"])
        a.wait_ready()
        a.sign_in(email, password, s["admin_name"])       # proves the MES admin password before ERPNext changes
    first, _, last = (s["admin_name"] or "MES Admin").partition(" ")
    ensure_erp_account(erp, s, email, first, last, all_roles(erp), password)

    sample_pw = env("MES_SAMPLE_PASSWORD")
    if not sample_pw:
        log("info  no sample users (set MES_SAMPLE_PASSWORD to add them)")
        return
    if len(sample_pw) < 8:
        raise Blocked("MES_SAMPLE_PASSWORD must be at least 8 characters.")
    if not appsmith:
        for m_email, m_first, m_last, roles in SAMPLE_USERS:
            ensure_erp_account(erp, s, m_email, m_first, m_last, roles, sample_pw)
        return
    if ws_id is None:
        ws_id = ((a.call("GET", "/api/v1/workspaces/home") or [{}])[0]).get("id")
    groups = a.call("GET", f"/api/v1/workspaces/{ws_id}/permissionGroups") or []
    viewer = next((g for g in groups if g["name"].startswith("App Viewer")), None)
    if not viewer:
        raise Blocked("The AppSmith workspace has no App Viewer role.")
    members = {m["username"] for m in (a.call("GET", f"/api/v1/workspaces/{ws_id}/members") or [])}
    for m_email, m_first, m_last, roles in SAMPLE_USERS:
        ensure_erp_account(erp, s, m_email, m_first, m_last, roles, sample_pw)
        if ensure_appsmith_account(s, m_email, sample_pw, f"{m_first} {m_last}") and m_email not in members:
            a.call("POST", "/api/v1/users/invite", data={"usernames": [m_email], "permissionGroupId": viewer["id"]})
            log(f"added {m_email} to the MES workspace as App Viewer")


def app_replacements(s, who, site):
    """(old, new) pairs for the strings in the export that name the ERPNext and plant it was built against.
    The labels sit inside HTML built in single-quoted JS strings, so they are HTML-escaped (which also
    escapes quotes)."""
    desk = s["erp_url"] + ("/desk/" if who["frappe_major"] >= 16 else "/app/")
    plant = html.escape(site["PLANT_FLOOR"], quote=True)
    company = html.escape(site["COMPANY"], quote=True)
    brand = html.escape(env("MES_BRAND") or site["COMPANY"], quote=True)
    return [
        (EXPORT_DESK, desk),
        (EXPORT_PUBLIC, s["erp_url"]),
        ("P1 Shah Alam Plant", plant),
        ("MES · P1 Shah Alam</b>", f"MES · {plant}</b>"),
        ("</i>SHRDC</div>", f"</i>{brand}</div>"),
        (" · company SHRDC<", f" · company {company}<"),
    ]


def replace_strings(node, pairs):
    if isinstance(node, str):
        for old, new in pairs:
            node = node.replace(old, new)
        return node
    if isinstance(node, list):
        return [replace_strings(x, pairs) for x in node]
    if isinstance(node, dict):
        return {k: replace_strings(v, pairs) for k, v in node.items()}
    return node


def render_app(s, who, site, key, secret):
    d = replace_strings(json.loads(APP_JSON.read_text(encoding="utf-8")), app_replacements(s, who, site))
    for ds in d.get("datasourceList", []):
        if ds.get("name") == "ERPNext":
            ds["datasourceConfiguration"] = datasource_config(s, key, secret)
    return d


def datasource_config(s, key, secret):
    headers = [{"key": "Authorization", "value": f"token {key}:{secret}"}]
    if s["site_name"]:
        headers.append({"key": "X-Frappe-Site-Name", "value": s["site_name"]})
    return {"connection": {"ssl": {"authType": "DEFAULT"}}, "url": s["erp_internal"], "headers": headers,
            "queryParameters": []}


def app_build_id(pairs):
    h = hashlib.sha256(APP_JSON.read_bytes())
    h.update(json.dumps(pairs).encode())
    for p in sorted(SCRIPTS_DIR.glob("*.py")):
        h.update(p.read_bytes())
    return h.hexdigest()[:16]


def install_app(s, who, site, key, secret, state):
    step(f"Setting up the MES app in AppSmith ({s['appsmith_public']})")
    a = AppSmith(s["appsmith_url"], s["appsmith_public"])
    a.wait_ready()
    email, password = s["admin_email"], s["admin_password"]
    if not email or not password:
        raise Blocked("Set MES_ADMIN_EMAIL and MES_ADMIN_PASSWORD in .env (the AppSmith admin account).")
    if len(password) < 8:
        raise Blocked("MES_ADMIN_PASSWORD must be at least 8 characters.")
    a.sign_in(email, password, s["admin_name"])

    workspaces = a.call("GET", "/api/v1/workspaces/home") or []
    if not workspaces:
        raise Blocked("The AppSmith admin has no workspace.")
    ws = next((w for w in workspaces if w["id"] == state.get("workspace_id")), workspaces[0])
    apps = a.call("GET", f"/api/v1/applications/home?workspaceId={ws['id']}") or []
    if isinstance(apps, dict):
        apps = apps.get("applications", [])
    app = next((x for x in apps if x["id"] == state.get("app_id")), None) \
        or next((x for x in apps if x["name"] == APP_NAME), None)
    build = app_build_id(app_replacements(s, who, site))
    export_name = json.loads(APP_JSON.read_text(encoding="utf-8"))["exportedApplication"]["name"]

    if app and state.get("app_build") != build:
        log(f"upd   the app or scripts changed since the last import; replacing app {app['name']}")
        app = None
    if not app:
        # Ours: the MES app, and imports a broken earlier run left under the export's name.
        for old in apps:
            if old["name"] == APP_NAME or old["name"] == export_name or old["name"].startswith(export_name + " ("):
                a.call("DELETE", f"/api/v1/applications/{old['id']}")
                log(f"del   old app {old['name']}")
        rendered = json.dumps(render_app(s, who, site, key, secret)).encode("utf-8")
        res = a.call("POST", f"/api/v1/applications/import/{ws['id']}",
                     files={"file": ("MES.json", rendered, "application/json")})
        app = res["application"]
        state.update({"workspace_id": ws["id"], "app_id": app["id"], "app_build": build})
        save_state(state)
        a.call("PUT", f"/api/v1/applications/{app['id']}", data={"name": APP_NAME})
        log(f"added app {APP_NAME} ({len(app.get('pages', []))} pages)")
    else:
        log(f"ok    app {app['name']} is already imported")

    # Point the datasource at this ERPNext with this key, every run (keys rotate, URLs move).
    sources = a.call("GET", f"/api/v1/datasources?workspaceId={ws['id']}") or []
    ds = next((x for x in sources if x["name"] == "ERPNext"), None)
    if not ds:
        raise Blocked("The imported app has no ERPNext datasource.")
    for env_id in (ds.get("datasourceStorages") or {"unused_env": {}}):
        a.call("PUT", "/api/v1/datasources/datasource-storages", data={
            "datasourceId": ds["id"], "environmentId": env_id,
            "datasourceConfiguration": datasource_config(s, key, secret), "isConfigured": True})
    log(f"ok    datasource ERPNext -> {s['erp_internal']}")
    a.call("POST", f"/api/v1/applications/publish/{app['id']}")
    pages = app.get("pages") or []
    if not pages:
        try:
            res = a.call("GET", f"/api/v1/pages?applicationId={app['id']}&mode=PUBLISHED") or {}
            pages = res.get("pages", []) if isinstance(res, dict) else res
        except HttpError:
            pages = []
    page = next((p for p in pages if p.get("isDefault")), pages[0] if pages else None)
    state.update({"workspace_id": ws["id"], "app_id": app["id"], "app_build": build})
    save_state(state)
    url = f"{s['appsmith_public']}/applications/{app['id']}" + (f"/pages/{page['id']}" if page else "")
    log(f"ok    published")
    return url


# -------------------------------------------------------------------------------------------- main

def run(check_only=False):
    s = load_settings()
    state = load_state()
    erp, who = connect(s)
    site = discover_site(erp, who)

    step("ERPNext prerequisites")
    if who["admin"]:
        check_scripts_enabled(erp)
    installed = erp.exists("Server Script", "mes_work_orders") if who["admin"] else None
    if check_only:
        log(f"info  MES server scripts installed: {'yes' if installed else 'no' if installed is False else 'unknown (key is not an admin)'}")
        log(f"info  the key can install the MES: {'yes' if who['admin'] else 'no (needs System Manager)'}")
        check_operator(erp, s["admin_email"]) if who["admin"] else None
        log("\nCHECK PASSED: setup can run.")
        return 0

    if who["admin"]:
        step("Installing the MES on ERPNext")
        ensure_custom_fields(erp)
        for spec in mes_schema.CHILD_DOCTYPES + mes_schema.DOCTYPES:
            ensure_doctype(erp, spec)
        ensure_read_roles(erp)
        if s["api_user_mode"] == "dedicated":
            key, secret = ensure_api_user(erp, s, state)
            api_users = [s["api_user_email"]]
        else:
            key, secret = s["key"], s["secret"]
            # The key's user is a trusted integration: its calls may name the operator. Administrator too, since the
            # web MES binds every other (signed-in) caller to itself (_prelude.mes_operator).
            api_users = [who["user"]]
            log(f"info  AppSmith will call ERPNext as {who['user']} (MES_API_USER=same)")
        ensure_server_scripts(erp, site, api_users)
        check_operator(erp, s["admin_email"])
    else:
        step("Connect-only mode")
        log(f"info  {who['user']} is not a System Manager, so nothing is installed on ERPNext; "
            "AppSmith will use this key as it is.")
        key, secret = s["key"], s["secret"]

    failed = smoke(s, key, secret)
    if failed and not who["admin"]:
        raise Blocked("The MES is not installed on this ERPNext site, or this key's user lacks the Manufacturing "
                      "roles. Run setup once with a System Manager's API key (it installs the MES and creates its "
                      "own API user), or give this user Manufacturing User/Manager.")
    if failed:
        raise Blocked("Some MES calls failed (above). The installed scripts and the site data do not agree yet.")

    url = install_app(s, who, site, key, secret, state)
    if who["admin"]:
        ensure_accounts(erp, s)
    log("")
    log("=" * 72)
    log("MES is ready.")
    log(f"  Open:     {url}")
    log(f"  Sign in:  {s['admin_email']} (MES_ADMIN_PASSWORD from .env), the same login on ERPNext and the MES")
    if env("MES_SAMPLE_PASSWORD"):
        log("  Samples:  " + ", ".join(u[0] for u in SAMPLE_USERS) + " (MES_SAMPLE_PASSWORD)")
    log(f"  ERPNext:  {s['erp_url']}  (company {site['COMPANY']}, plant floor {site['PLANT_FLOOR']})")
    log("=" * 72)
    return 0


def run_accounts(appsmith=True):
    s = load_settings()
    erp, who = connect(s)
    if not who["admin"]:
        raise Blocked("Syncing accounts needs a System Manager's API key in ERPNEXT_API_KEY.")
    ensure_accounts(erp, s, appsmith=appsmith)
    check_operator(erp, s["admin_email"])
    log("")
    log("ACCOUNTS OK.")
    return 0


def run_web():
    """The web MES (mes_web app, pages at <ERPNext>/mes/<page>): the ERPNext half of `setup`, without AppSmith.
    The dedicated MES API user and its key are kept (setup state file), for tools and an AppSmith MES on the same site;
    the web pages never use them: they call ERPNext with the signed-in person's session."""
    s = load_settings()
    erp, who = connect(s)
    if not who["admin"]:
        raise Blocked("The web MES install needs a System Manager's API key in ERPNEXT_API_KEY.")
    site = discover_site(erp, who)
    step("ERPNext prerequisites")
    check_scripts_enabled(erp)
    step("Installing the MES on ERPNext (web MES)")
    ensure_custom_fields(erp)
    for spec in mes_schema.CHILD_DOCTYPES + mes_schema.DOCTYPES:
        ensure_doctype(erp, spec)
    ensure_read_roles(erp)
    if s["api_user_mode"] == "dedicated":
        # Kept for integrations and test tools (the sim's simsession.py) and for an AppSmith MES on the same site.
        # Its key stays in the setup state file; the web pages never see it.
        ensure_api_user(erp, s, load_state())
        api_users = [s["api_user_email"]]
    else:
        api_users = [who["user"]]
    ensure_server_scripts(erp, site, api_users)
    ensure_accounts(erp, s, appsmith=False)
    check_operator(erp, s["admin_email"])
    step("Web MES pages")
    try:
        hdr = {"X-Frappe-Site-Name": s["site_name"]} if s["site_name"] else {}
        status, _h, _t = http("GET", s["erp_internal"] + "/mes/plant-dashboard", hdr, None,
                              urllib.request.build_opener(NoRedirect), timeout=30)
    except HttpError as e:
        status = e.status
    if status in (301, 302, 303):
        log("ok    /mes/ answers (sends a signed-out visitor to the ERPNext login)")
    else:
        log(f"WARN  {s['erp_url']}/mes/plant-dashboard answered HTTP {status}: install the mes_web app on the bench "
            "(bench --site <site> install-app mes_web)")
    log("")
    log("=" * 72)
    log("Web MES is ready.")
    log(f"  Open:     {s['erp_url']}/mes/   (sign in with your ERPNext login)")
    log(f"  Admin:    {s['admin_email']} (MES_ADMIN_PASSWORD)")
    if env("MES_SAMPLE_PASSWORD"):
        log("  Samples:  " + ", ".join(u[0] for u in SAMPLE_USERS) + " (MES_SAMPLE_PASSWORD)")
    log("=" * 72)
    return 0


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "setup"
    if cmd not in ("setup", "check", "accounts", "web", "web-accounts"):
        log(__doc__)
        return 2
    try:
        if cmd == "web":
            return run_web()
        if cmd in ("accounts", "web-accounts"):
            return run_accounts(appsmith=cmd == "accounts")
        return run(check_only=cmd == "check")
    except Blocked as e:
        log("")
        log("SETUP STOPPED: " + str(e))
        return 1
    except HttpError as e:
        log("")
        log(f"SETUP FAILED: HTTP {e.status} from {e.url}: {frappe_error(e.body)}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
