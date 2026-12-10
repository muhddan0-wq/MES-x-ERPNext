#!/usr/bin/env python3
"""erpsim: build, run, baseline and reset the disposable ERPNext v16 simulation stack.

Standard library only. Run from any folder:  python sim/erpsim.py <command>

The live demo (Compose project comp_demo, site `frontend`, DB _3b87344c91a8f6dd, port 8000) is only ever
*read*: `dump-live` streams a consistent mariadb-dump and a files tar out of it, `build-context` tars app
code out of the live bench, and `fingerprint --target live` runs SELECTs. Every command that writes,
stops or wipes anything goes through the guards below, which refuse any target that is not the erpsim
project. Data and secrets live outside git in ERPSIM_HOME (default F:\\ERPsessions\\erpsim).
"""
from __future__ import annotations

import argparse
import base64
import datetime as dt
import gzip
import hashlib
import io
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

# --------------------------------------------------------------------------------------------------
# Constants
# --------------------------------------------------------------------------------------------------
SIM_DIR = Path(__file__).resolve().parent
REPO = SIM_DIR.parent
COMPOSE_FILE = SIM_DIR / "docker-compose.yml"
HOME = Path(os.environ.get("ERPSIM_HOME", r"F:\ERPsessions\erpsim"))
SECRETS_DIR = HOME / "secrets"
ENV_FILE = SECRETS_DIR / "erpsim.env"          # DB root + Administrator password (generated)
API_FILE = SECRETS_DIR / "sim-api.env"         # sim API user key/secret (generated)
BASELINE_DIR = HOME / "baseline"
EVIDENCE_DIR = HOME / "evidence"

PROJECT = "erpsim"
SITE = "sim.localhost"
SIM_DB = "_erpsim_sim"
SIM_PORT = 8010
SIM_URL = f"http://localhost:{SIM_PORT}"
SIM_DB_CONTAINER = "erpsim-db-1"
SIM_BENCH_CONTAINER = "erpsim-bench-1"
SIM_RUNNER_CONTAINER = "erpsim-runner-1"        # Phase 12: the generator runner service
SIM_IMAGE = "erpsim-bench:v16"
SENTINEL = "SIMULATION_ENVIRONMENT"
SIM_API_USER = "appsmith-mes-sim@local.test"
# working volume -> baseline volume
VOLUME_PAIRS = {"erpsim_db_data": "erpsim_db_baseline", "erpsim_bench_sites": "erpsim_sites_baseline"}
HELPER_IMAGE = "alpine:latest"
DECOY_UNLABELLED = "erpsim_guardtest_unlabelled"
DECOY_LIVE_CFG = "erpsim_guardtest_livecfg"

# The live demo. Read-only use only; also the hard denylist.
LIVE_PROJECT = "comp_demo"
LIVE_DB = "_3b87344c91a8f6dd"
LIVE_SITE = "frontend"
LIVE_PORT = 8000
LIVE_DB_CONTAINER = "comp_demo-db-1"
LIVE_BENCH_CONTAINER = "comp_demo-bench-1"
LIVE_FOLDER = Path(r"F:\ERPNEXT\erpnextcomp_demo")
LIVE_REPOS = LIVE_FOLDER / "repos"
DENY_SUBSTRINGS = ("comp_demo", LIVE_DB)
DENY_EXACT = {LIVE_SITE, str(LIVE_PORT)}

APPS_ALL = ["frappe", "erpnext", "barcode_shrdc", "shopify", "eu_einvoice", "metabase_integration",
            "item_tracking", "my_invois", "chat_widget"]
APPS_KEEP = ["frappe", "erpnext", "barcode_shrdc", "item_tracking"]
APPS_REMOVE = ["shopify", "eu_einvoice", "chat_widget", "my_invois", "metabase_integration"]
# Retired apps: not in the sim image at all. The live DB still lists them as installed, so
# purge_retired_apps_sql() deletes their footprint straight after import, before the bench boots.
APPS_RETIRED = ["dsh_bridge"]          # the DSH assistant (DSH Assistant page + DSH Action Log)
HOST_REPO_APPS = {"barcode_shrdc": "barcode-shrdc-v16-fixed", "item_tracking": "item_tracking",
                  "metabase_integration": "metabase_integration", "my_invois": "my_invois"}
LAYER_ONLY_APPS = ["chat_widget"]
# Packages the live container gained after its image was built. Empty since 2026-12-07: the base is now
# comp_demo-bench:v16.61-live, which already ships facturx, drafthorse, saxonche and chat_widget (as a .pth).
LAYER_SITE_PACKAGES: list[str] = []
BENCH = "/home/frappe/frappe-bench"
SITE_PACKAGES = f"{BENCH}/env/lib/python3.14/site-packages"
MES_SRC = LIVE_FOLDER / "erpnext-copilot" / "mes"
# The simulator's own Frappe apps, from this repo (sim/apps). Baked into the image in their own layer and
# installed on the SIM site only; each refuses to install on a site that is not the simulation site.
SIM_APPS_DIR = SIM_DIR / "apps"
SIM_APPS = ["erpsim_session",          # Phase 3: simulation session manager
            "mes_oee",                 # Phase 11: the MES OEE app, installed on the sim site (owner decision 2026-12-03)
            "bil_ai",                  # BIL AI Phase 1 (2026-12-08): Flow agents app; develops and tests on the sim only
            "mes_web"]                 # 2026-12-09: the MES pages served by the sim ERPNext at /mes/<page> (no AppSmith)
# Where each sim app's source lives. Phase 11 reverses Phase 9's import-only mes_oee: repos/mes_oee is copied unchanged
# into the sim-apps layer and installed on sim.localhost like any Frappe app (doctypes, mes_oee_* Server Scripts), so
# the MES on the sim computes OEE from the sim's ERPNext documents. erpsim_session imports it from there.
SIM_APP_SOURCES = {"erpsim_session": SIM_APPS_DIR / "erpsim_session", "mes_oee": REPO / "repos" / "mes_oee",
                   "bil_ai": REPO / "repos" / "bil_ai", "mes_web": REPO / "repos" / "mes_web"}
# Libraries importable on the sim bench but not installed as apps. Empty since Phase 11 (mes_oee must not load twice).
SIM_LIBS: dict[str, Path] = {}

# Fingerprint: per table row count, max(modified) and an order-independent CRC over name|modified|docstatus.
FP_TABLES = [
    "Work Order", "Work Order Item", "Work Order Operation", "Job Card", "Job Card Time Log",
    "Production Plan", "Stock Entry", "Stock Entry Detail", "Stock Ledger Entry", "GL Entry", "Bin",
    "Serial No", "Batch", "Serial and Batch Bundle", "Serial and Batch Entry", "Repost Item Valuation",
    "Material Request", "Tracked Item", "Item Tracking History", "MES Material Scan", "MES Defect Report",
    "MES Machine Issue", "MES Batch Genealogy", "MES Assembly Workflow", "MES Deviation",
    "Virtual Work Order", "Downtime Entry", "Quality Inspection", "Version", "Deleted Document",
    "Comment", "File", "Item", "BOM", "Workstation", "Warehouse",
    "Simulation Session",              # Phase 3 (erpsim_session): the baseline holds none
    "Simulation Machine Event",        # Phase 4 (erpsim_session machine engine): the baseline holds none
    "Simulation Workflow Event",       # Phase 5 (erpsim_session workflow engine): the baseline holds none
    "OEE Downtime Rule",               # Phase 11 (mes_oee on the sim): the setup rule mirroring the sim allowance
    "Server Script",                   # Phase 11: the MES box scripts and mes_oee_* bridges are part of the baseline
]


class GuardError(SystemExit):
    pass


def log(msg: str) -> None:
    print(f"[{dt.datetime.now():%H:%M:%S}] {msg}", flush=True)


def refuse(msg: str) -> None:
    raise GuardError(f"GUARD REFUSED: {msg}")


# --------------------------------------------------------------------------------------------------
# Process helpers
# --------------------------------------------------------------------------------------------------
def run(cmd: list[str], *, check: bool = True, capture: bool = True, input: bytes | None = None,
        env: dict | None = None, timeout: int | None = None) -> subprocess.CompletedProcess:
    deny_check_cmd(cmd)
    return subprocess.run(cmd, check=check, capture_output=capture, input=input, env=env, timeout=timeout)


def out(cmd: list[str], **kw) -> str:
    return run(cmd, **kw).stdout.decode("utf-8", "replace").strip()


def deny_check_cmd(cmd: list[str]) -> None:
    """No docker command may *mutate* a live object. Read-only commands on the live stack are allowed
    only through the explicit live_* helpers, which call subprocess directly."""
    if not cmd or cmd[0] != "docker":
        return
    joined = " ".join(map(str, cmd))
    if any(d in joined for d in DENY_SUBSTRINGS) or f":{LIVE_PORT}" in joined:
        refuse(f"command touches a denylisted live name: {joined[:200]}")
    if "compose" in cmd:
        if "-p" not in cmd or cmd[cmd.index("-p") + 1] != PROJECT:
            refuse("docker compose must be pinned to -p erpsim")
        if Path.cwd().resolve().as_posix().lower().startswith(LIVE_FOLDER.as_posix().lower()):
            refuse("never run Compose inside the live comp_demo folder")


def deny_check(*values) -> None:
    for v in values:
        s = str(v)
        if any(d in s for d in DENY_SUBSTRINGS) or s in DENY_EXACT or s.endswith(f":{LIVE_PORT}"):
            refuse(f"'{s}' is on the live denylist")


def load_env(path: Path) -> dict:
    if not path.exists():
        raise SystemExit(f"{path} missing; run `python sim/erpsim.py init` first")
    env = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip()
    return env


def compose(*args: str, check: bool = True, capture: bool = True, timeout: int | None = None):
    cf = COMPOSE_FILE.resolve()
    if str(cf).lower().startswith(str(LIVE_FOLDER).lower()):
        refuse("compose file is inside the live folder")
    cmd = ["docker", "compose", "-p", PROJECT, "-f", str(cf), "--env-file", str(ENV_FILE), *args]
    return run(cmd, check=check, capture=capture, timeout=timeout)


def docker_exec(container: str, script: str, *, user: str | None = None, input: bytes | None = None,
                env_names: list[str] | None = None, env: dict | None = None, check: bool = True,
                timeout: int | None = None) -> subprocess.CompletedProcess:
    guard_container(container)
    cmd = ["docker", "exec", "-i"]
    if user:
        cmd += ["-u", user]
    for name in env_names or []:
        cmd += ["-e", name]          # value comes from our process env, never the command line
    cmd += [container, "bash", "-lc", script] if "bench" in container else [container, "sh", "-c", script]
    return run(cmd, input=input, env=env, check=check, timeout=timeout)


def sim_sql(sql: str, *, db: str | None = SIM_DB, check: bool = True) -> str:
    target = f"-D {db}" if db else ""
    r = docker_exec(SIM_DB_CONTAINER, f'MYSQL_PWD="$MARIADB_ROOT_PASSWORD" mariadb -uroot -N -B {target}',
                    input=sql.encode(), check=check)
    if r.returncode:
        raise SystemExit(r.stderr.decode(errors="replace"))
    return r.stdout.decode("utf-8", "replace")


def helper(volumes: dict[str, str], script: str, *, check: bool = True) -> str:
    """Run a throwaway alpine container with the given erpsim volumes mounted (name -> 'path[:ro]')."""
    cmd = ["docker", "run", "--rm", "--label", f"erpsim.helper=1"]
    for name, mount in volumes.items():
        guard_volume_name(name)
        cmd += ["-v", f"{name}:{mount}"]
    cmd += [HELPER_IMAGE, "sh", "-c", script]
    return out(cmd, check=check)


# --------------------------------------------------------------------------------------------------
# Guards
# --------------------------------------------------------------------------------------------------
def guard_volume_name(name: str) -> None:
    deny_check(name)
    if not name.startswith("erpsim_"):
        refuse(f"volume {name} does not start with erpsim_")


def guard_volume(name: str, *, sentinel: bool = True) -> None:
    guard_volume_name(name)
    r = subprocess.run(["docker", "volume", "inspect", name], capture_output=True)
    if r.returncode:
        refuse(f"volume {name} does not exist")
    labels = json.loads(r.stdout)[0].get("Labels") or {}
    if labels.get("com.docker.compose.project") != PROJECT:
        refuse(f"volume {name} is not labelled com.docker.compose.project={PROJECT}")
    users = subprocess.run(["docker", "ps", "-a", "--filter", f"volume={name}", "--format",
                            '{{.Names}}|{{.Label "com.docker.compose.project"}}|{{.Label "erpsim.helper"}}'],
                           capture_output=True, text=True).stdout.split()
    for u in users:
        cname, proj, hlp = (u.split("|") + ["", ""])[:3]
        deny_check(cname)
        if proj != PROJECT and hlp != "1":
            refuse(f"volume {name} is used by container {cname} of project '{proj}'")
    if sentinel:
        probe = helper({name: "/v:ro"}, f"test -f /v/{SENTINEL} && echo yes || echo no")
        if probe.strip() != "yes":
            refuse(f"volume {name} has no /{SENTINEL} sentinel")


def guard_sites_volume(name: str) -> dict:
    guard_volume(name)
    raw = helper({name: "/v:ro"}, f"ls /v; echo ---; cat /v/{SITE}/site_config.json")
    listing, _, cfg_text = raw.partition("---")
    if LIVE_SITE in listing.split():
        refuse(f"volume {name} contains a '{LIVE_SITE}' site directory")
    try:
        cfg = json.loads(cfg_text)
    except json.JSONDecodeError:
        refuse(f"volume {name} has no readable {SITE}/site_config.json")
    if cfg.get("simulation_environment") != 1:
        refuse(f"{name}: site_config simulation_environment is not 1")
    if cfg.get("db_name") in (None, LIVE_DB) or cfg.get("db_name") != SIM_DB:
        refuse(f"{name}: site_config db_name {cfg.get('db_name')!r} is not the sim DB")
    return cfg


def guard_container(name: str) -> None:
    deny_check(name)
    r = subprocess.run(["docker", "inspect", name, "--format",
                        '{{json .Config.Labels}}|{{json .HostConfig.PortBindings}}'],
                       capture_output=True, text=True)
    if r.returncode:
        refuse(f"container {name} does not exist")
    labels, ports = r.stdout.strip().split("|", 1)
    proj = (json.loads(labels) or {}).get("com.docker.compose.project", "")
    if proj != PROJECT:
        refuse(f"container {name} belongs to project '{proj}', not {PROJECT}")
    for binding in (json.loads(ports) or {}).values():
        for b in binding or []:
            if str(b.get("HostPort")) == str(LIVE_PORT):
                refuse(f"container {name} publishes the live port {LIVE_PORT}")


def guard_compose_config() -> None:
    cfg = json.loads(compose("config", "--format", "json").stdout)
    if cfg.get("name") != PROJECT:
        refuse(f"compose project name is {cfg.get('name')!r}")
    for v in (cfg.get("volumes") or {}).values():
        guard_volume_name(v.get("name", ""))
    for svc, s in cfg["services"].items():
        for p in s.get("ports") or []:
            if str(p.get("published")) == str(LIVE_PORT):
                refuse(f"service {svc} publishes the live port")


def guard_all(*, need_running: bool = False) -> dict:
    """Every check from SIMULATOR-ARCHITECTURE.md §7. Returns the sim site_config."""
    guard_compose_config()
    for vol in list(VOLUME_PAIRS) + list(VOLUME_PAIRS.values()):
        guard_volume(vol)
    cfg = guard_sites_volume("erpsim_bench_sites")
    guard_sites_volume("erpsim_sites_baseline")
    if need_running:
        guard_container(SIM_BENCH_CONTAINER)
        guard_container(SIM_DB_CONTAINER)
    return cfg


# --------------------------------------------------------------------------------------------------
# The MES on the simulator (Phase 11): a second, unchanged MES in its own AppSmith on 8082
# --------------------------------------------------------------------------------------------------
MES_COMPOSE_FILE = SIM_DIR / "mes" / "docker-compose.yml"
MES_PROJECT = "erpsim-mes"
MES_PORT = 8082
MES_URL = f"http://localhost:{MES_PORT}"
MES_HOME = HOME / "mesbox"
MES_ENV = MES_HOME / "mesbox-sim.env"           # sim MES settings + keys (generated, outside git)
MES_API_USER = "mes-box-api@erpsim.local"       # the MES's daily ERPNext user on the sim (created by mesbox)
# AppSmith admin = an ERPNext Manufacturing Manager on the sim. AppSmith refuses @local.test (no real top-level domain),
# so it is a sim-only user at the reserved example.com domain (erpsim_session.mes_oee_setup.ensure_mes_admin).
MES_ADMIN_EMAIL = "sim.supervisor@example.com"
MES_VOLUME_PREFIX = "erpsim_mes_"
LIVE_MES_PORT = 8081                            # the live MES box: never touched
MES_FORBIDDEN = (f":{LIVE_PORT}", f":{LIVE_MES_PORT}", "comp_demo", "mes_appsmith", "mesbox_", "appsmith-stacks")


def guard_mes_env(env: dict) -> None:
    """The sim MES settings may only point at the sim ERPNext and the sim MES port."""
    want = {"ERPNEXT_URL": SIM_URL, "ERPNEXT_SITE_NAME": SITE, "MES_PORT": str(MES_PORT),
            "MES_API_USER": "dedicated", "MES_API_USER_EMAIL": MES_API_USER}
    for k, v in want.items():
        if env.get(k) != v:
            refuse(f"{MES_ENV.name}: {k} must be {v!r} (got {env.get(k)!r})")
    if env.get("ERPNEXT_INTERNAL_URL", "") not in ("", f"http://host.docker.internal:{SIM_PORT}"):
        refuse(f"{MES_ENV.name}: ERPNEXT_INTERNAL_URL must point at the sim ({SIM_PORT})")
    for k, v in env.items():
        if k in ("ERPNEXT_API_KEY", "ERPNEXT_API_SECRET", "MES_ADMIN_PASSWORD"):
            continue
        if any(f in v for f in MES_FORBIDDEN) or v.endswith(f":{LIVE_PORT}"):
            refuse(f"{MES_ENV.name}: {k} names the live stack ({v})")


def mes_compose(*args: str, check: bool = True, capture: bool = True, timeout: int | None = None):
    """docker compose for the sim MES only: project erpsim-mes, sim/mes/docker-compose.yml, the sim MES env file."""
    guard_mes_env(load_env(MES_ENV))
    cf = MES_COMPOSE_FILE.resolve()
    if str(cf).lower().startswith(str(LIVE_FOLDER).lower()) or Path.cwd().resolve().as_posix().lower().startswith(
            LIVE_FOLDER.as_posix().lower()):
        refuse("never run the sim MES compose inside the live folder")
    cmd = ["docker", "compose", "-p", MES_PROJECT, "-f", str(cf), "--env-file", str(MES_ENV), *args]
    joined = " ".join(cmd)
    if any(d in joined for d in DENY_SUBSTRINGS) or any(f in joined for f in MES_FORBIDDEN):
        refuse(f"command touches a live name: {joined[:200]}")
    env = dict(os.environ, ERPSIM_MES_ENV=str(MES_ENV))
    return subprocess.run(cmd, check=check, capture_output=capture, env=env, timeout=timeout)


def guard_mes_config() -> dict:
    cfg = json.loads(mes_compose("--profile", "setup", "config", "--format", "json").stdout)
    if cfg.get("name") != MES_PROJECT:
        refuse(f"sim MES compose project name is {cfg.get('name')!r}")
    for key, v in (cfg.get("volumes") or {}).items():
        if not str(v.get("name", "")).startswith(MES_VOLUME_PREFIX):
            refuse(f"sim MES volume {key} is named {v.get('name')!r}, not {MES_VOLUME_PREFIX}*")
    for svc, sv in cfg["services"].items():
        for prt in sv.get("ports") or []:
            if str(prt.get("published")) != str(MES_PORT):
                refuse(f"sim MES service {svc} publishes port {prt.get('published')}")
        for k, v in (sv.get("environment") or {}).items():
            if k in ("ERPNEXT_API_KEY", "ERPNEXT_API_SECRET", "MES_ADMIN_PASSWORD"):
                continue
            if any(f in str(v) for f in MES_FORBIDDEN):
                refuse(f"sim MES service {svc}: {k} names the live stack")
    if cfg["services"]["setup"]["environment"].get("ERPNEXT_URL") != SIM_URL:
        refuse("sim MES setup does not point at the sim ERPNext")
    return cfg


def cmd_mes_init(args) -> None:
    """Write the sim MES settings file (once): an API key for the SIM Administrator (install key for mesbox setup),
    the AppSmith admin and the plant settings. Refuses to overwrite an existing file."""
    guard_all(need_running=True)
    if MES_ENV.exists():
        log(f"{MES_ENV} exists; left unchanged")
        return
    bench_cmd(f"bench --site {SITE} execute erpsim_session.mes_oee_setup.ensure_mes_admin --args \"['{MES_ADMIN_EMAIL}']\"")
    r = bench_cmd(f"bench --site {SITE} execute erpsim_session.mes_oee_setup.admin_api_key")
    keys = json.loads(r.stdout.decode().strip().splitlines()[-1])
    MES_HOME.mkdir(parents=True, exist_ok=True)
    body = "\n".join([
        "# Sim MES settings (Phase 11, generated by `python sim/erpsim.py mes-init`). Never copy into git or docs.",
        f"ERPNEXT_URL={SIM_URL}", f"ERPNEXT_SITE_NAME={SITE}", "ERPNEXT_INTERNAL_URL=",
        f"ERPNEXT_API_KEY={keys['api_key']}", f"ERPNEXT_API_SECRET={keys['api_secret']}",
        f"MES_ADMIN_EMAIL={MES_ADMIN_EMAIL}", f"MES_ADMIN_PASSWORD={secrets.token_urlsafe(18)}",
        "MES_ADMIN_NAME=Sim MES Admin", f"MES_PORT={MES_PORT}",
        "MES_SITE_PREFIX=P1 ", "MES_HORIZON_DAYS=60", "MES_BRAND=SHRDC", "MES_EMPLOYEE_COMPANIES=SHRDC",
        # the sim holds two companies; the plant (sim/mes/sim.yaml) is Voltra Power Tools' P1 Shah Alam Plant
        "MES_COMPANY=Voltra Power Tools Sdn Bhd", "MES_PLANT_FLOOR=P1 Shah Alam Plant", "MES_WH_STORES=P1 Stores - VPT",
        "MES_WH_WIP=P1 Work In Progress - VPT", "MES_WH_FG=P1 Finished Goods - VPT",
        "MES_API_USER=dedicated", f"MES_API_USER_EMAIL={MES_API_USER}", "HOST_GATEWAY_IP=192.168.65.254", ""])
    MES_ENV.write_text(body, encoding="utf-8")
    log(f"wrote {MES_ENV} (sim Administrator API key, AppSmith admin {MES_ADMIN_EMAIL})")


def mes_health(timeout_s: int = 600) -> float:
    t0 = time.time()
    while time.time() - t0 < timeout_s:
        try:
            with urllib.request.urlopen(f"{MES_URL}/api/v1/health", timeout=5) as resp:
                if resp.status == 200:
                    return time.time() - t0
        except Exception:
            pass
        time.sleep(5)
    raise SystemExit(f"sim MES AppSmith at {MES_URL} not healthy after {timeout_s}s")


def cmd_mes_up(args) -> None:
    guard_mes_config()
    mes_compose("up", "-d", "appsmith", capture=False)
    log(f"sim MES AppSmith healthy after {mes_health():.0f}s at {MES_URL}")


def mes_setup_run(command: str) -> int:
    guard_mes_config()
    mes_compose("--profile", "setup", "build", "setup", capture=False)
    r = mes_compose("--profile", "setup", "run", "--rm", "--no-deps", "setup", command, check=False, capture=False)
    return r.returncode


def cmd_mes_check(args) -> None:
    guard_all(need_running=True)
    rc = mes_setup_run("check")
    if rc:
        raise SystemExit(f"mesbox check failed (rc {rc})")


def cmd_mes_setup(args) -> None:
    guard_all(need_running=True)
    mes_health()
    rc = mes_setup_run("setup")
    if rc:
        raise SystemExit(f"mesbox setup failed (rc {rc})")
    cmd_mes_verify(args)


def mes_box():
    sys.path.insert(0, str(REPO / "box" / "setup"))
    import mesbox                      # stdlib only; used here as a client for the sim AppSmith
    return mesbox


def cmd_mes_verify(args) -> dict:
    """Read-only: the sim MES answers, its ERPNext datasource points at the sim (8010) and nothing in the imported
    app names port 8000; the MES API user's key works on the sim; the live MES (8081) is only pinged."""
    env = load_env(MES_ENV)
    guard_mes_env(env)
    mb = mes_box()
    out = {"sim_mes_health_s": round(mes_health(60), 1)}
    a = mb.AppSmith(MES_URL, MES_URL)
    a.sign_in(env["MES_ADMIN_EMAIL"], env["MES_ADMIN_PASSWORD"], env.get("MES_ADMIN_NAME", ""))
    ws = (a.call("GET", "/api/v1/workspaces/home") or [])[0]
    sources = a.call("GET", f"/api/v1/datasources?workspaceId={ws['id']}") or []
    ds = next(x for x in sources if x["name"] == "ERPNext")
    urls = sorted({(st.get("datasourceConfiguration") or {}).get("url", "")
                   for st in (ds.get("datasourceStorages") or {}).values()})
    apps = a.call("GET", f"/api/v1/applications/home?workspaceId={ws['id']}") or []
    apps = apps.get("applications", []) if isinstance(apps, dict) else apps
    app = next(x for x in apps if x["name"] == mb.APP_NAME)
    status, _h, text = mb.http("GET", f"{MES_URL}/api/v1/applications/export/{app['id']}",
                               a.headers(), None, a.opener, timeout=120)
    hits_8000 = text.count("localhost:8000") + text.count(":8000/")
    hits_8010 = text.count("localhost:8010")
    out.update({"datasource_urls": urls, "app_id": app["id"], "export_bytes": len(text),
                "export_mentions_8000": hits_8000, "export_mentions_8010": hits_8010,
                "app_url": f"{MES_URL}/app/mes/plant-dashboard"})
    state = json.loads(subprocess.run(
        ["docker", "run", "--rm", "-v", f"{MES_VOLUME_PREFIX}setup_state:/state:ro", HELPER_IMAGE, "cat",
         "/state/mesbox.json"], capture_output=True, check=True).stdout)
    api = state.get("api_user") or {}
    req = urllib.request.Request(f"{SIM_URL}/api/method/frappe.auth.get_logged_user",
                                 headers={"Authorization": f"token {api.get('key')}:{api.get('secret')}"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        out["mes_api_user"] = json.loads(resp.read())["message"]
    try:
        # GET / only (the live box's older AppSmith does not answer /api/v1/health quickly)
        with urllib.request.urlopen(f"http://localhost:{LIVE_MES_PORT}/", timeout=20) as resp:
            out["live_mes_http"] = resp.status
    except Exception as e:                      # a ping only; the live box is never changed
        out["live_mes_health"] = f"unreachable: {e}"
    ok = (urls == [f"http://host.docker.internal:{SIM_PORT}"] and hits_8000 == 0
          and out["mes_api_user"] == MES_API_USER)
    out["ok"] = ok
    print(json.dumps(out, indent=2))
    if not ok:
        raise SystemExit("sim MES verify FAILED")
    return out


def cmd_mes_status(args) -> None:
    print(mes_compose("ps", "-a").stdout.decode())


def cmd_mes_down(args) -> None:
    guard_mes_config()
    running = mes_compose("ps", "-q", "--status", "running").stdout.decode().split()
    if not running:
        log("sim MES (AppSmith, 8082) is not running; nothing to stop (volumes kept)")
        return
    mes_compose("stop", capture=False)          # keeps the volumes; `docker compose down -v` is never run here
    log(f"stopped the sim MES (AppSmith, 8082): {len(running)} container(s); volumes kept, `mes-up` starts it again")


# --------------------------------------------------------------------------------------------------
# The web MES on the simulator (2026-12-09): the same MES pages served by the sim ERPNext itself at
# http://localhost:8010/mes/<page> (app repos/mes_web), so AppSmith (2-3 GB) does not have to run. docs/MES-WEB.md
# --------------------------------------------------------------------------------------------------
MES_WEB_URL = f"{SIM_URL}/mes"
MES_HOST_STATE = MES_HOME / "host-state"        # mesbox state for installs run on the host (holds the API user key)
MES_WEB_PAGES = REPO / "repos" / "mes_web" / "mes_web" / "pages" / "pages.json"
# Text only the session-bound prelude has (box/erpnext/server_scripts/_prelude.py, mes_operator).
MES_WEB_PRELUDE_MARK = "is not the signed-in user"


def mes_mode() -> str:
    """Which MES the sim tests drive: ERPSIM_MES=web|appsmith, else AppSmith when it answers on 8082, else web."""
    want = os.environ.get("ERPSIM_MES", "").lower()
    if want in ("web", "appsmith"):
        return want
    try:
        urllib.request.urlopen(f"{MES_URL}/api/v1/health", timeout=5)
        return "appsmith"
    except Exception:
        return "web"


def mes_state() -> dict:
    """The sim MES setup state (holds the dedicated MES API user's key): the AppSmith setup volume when it has one,
    else the host-run web install's file. Kept outside git; never served to a browser."""
    r = subprocess.run(["docker", "run", "--rm", "-v", f"{MES_VOLUME_PREFIX}setup_state:/state:ro", HELPER_IMAGE, "cat",
                        "/state/mesbox.json"], capture_output=True)
    if r.returncode == 0 and r.stdout.strip():
        return json.loads(r.stdout)
    f = MES_HOST_STATE / "mesbox.json"
    if f.exists():
        return json.loads(f.read_text(encoding="utf-8"))
    raise SystemExit("no sim MES setup state: run `python sim/erpsim.py mes-web-setup` (or mes-setup)")


def run_mesbox_host(command: str, env: dict) -> subprocess.CompletedProcess:
    """box/setup/mesbox.py on the host against the SIM (settings from the sim MES env file, already guarded)."""
    guard_mes_env(env)
    MES_HOST_STATE.mkdir(parents=True, exist_ok=True)
    return subprocess.run([sys.executable, str(REPO / "box" / "setup" / "mesbox.py"), command],
                          env={**os.environ, **env, "MESBOX_STATE_DIR": str(MES_HOST_STATE)},
                          capture_output=True, text=True, encoding="utf-8", errors="replace")


def cmd_mes_web_setup(args) -> None:
    """Install the web MES on the sim: the mes_web app on sim.localhost (needs `build` + `up` first), then the MES
    server side and the sim logins (mesbox.py web: server scripts with the session-bound prelude, sample users), then
    verify. AppSmith does not need to run. Writes only to the sim."""
    guard_all(need_running=True)
    env = load_env(MES_ENV)
    guard_mes_env(env)
    rc = subprocess.run([sys.executable, str(REPO / "appsmith" / "tools" / "extract_pages.py"), "--check"]).returncode
    if rc:
        raise SystemExit("the web MES pages are older than appsmith/app/MES_TEST.json: run "
                         "python appsmith/tools/extract_pages.py, then build + up")
    install_sim_apps()
    # Seed the host state from the AppSmith setup volume, so the dedicated API user's key is reused (a new key would
    # rotate its secret and break the AppSmith MES, which stays as the fallback).
    if not (MES_HOST_STATE / "mesbox.json").exists():
        r = subprocess.run(["docker", "run", "--rm", "-v", f"{MES_VOLUME_PREFIX}setup_state:/state:ro", HELPER_IMAGE,
                            "cat", "/state/mesbox.json"], capture_output=True)
        if r.returncode == 0 and r.stdout.strip():
            MES_HOST_STATE.mkdir(parents=True, exist_ok=True)
            (MES_HOST_STATE / "mesbox.json").write_bytes(r.stdout)
            log("reusing the AppSmith setup state (MES API user key) for the web install")
    r = run_mesbox_host("web", env)
    print(r.stdout[-6000:] + r.stderr[-2000:])
    if r.returncode:
        raise SystemExit(f"mesbox web failed (rc {r.returncode})")
    bench_cmd(f"bench --site {SITE} clear-cache")
    cmd_mes_web_verify(args)


def cmd_mes_web_verify(args) -> dict:
    """Read-only check of the web MES on the sim. Signed out, /mes/<page> sends to the ERPNext login; signed in as the
    sim MES admin every page answers 200 and holds no API key, secret or token; a call with the session + CSRF token
    acts for the signed-in user and one naming another operator is refused; the installed prelude is the
    session-bound one. Then (unless --no-browser) every page in Chromium (appsmith/tools/check_web_live.js)."""
    from http import cookiejar
    env = load_env(MES_ENV)
    guard_mes_env(env)
    pages = json.loads(MES_WEB_PAGES.read_text(encoding="utf-8"))["pages"]
    out: dict = {"url": MES_WEB_URL + "/", "pages": {}}

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None

    try:
        urllib.request.build_opener(NoRedirect).open(f"{MES_WEB_URL}/plant-dashboard", timeout=30)
        out["signed_out"] = "answered without a login"
    except urllib.error.HTTPError as e:
        out["signed_out"] = f"{e.code} -> {e.headers.get('Location', '')}"
    jar = cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    op.open(urllib.request.Request(f"{SIM_URL}/api/method/login", method="POST",
                                   data=json.dumps({"usr": env["MES_ADMIN_EMAIL"], "pwd": env["MES_ADMIN_PASSWORD"]}).encode(),
                                   headers={"Content-Type": "application/json"}), timeout=60)
    secrets_ = [v for k, v in env.items() if k in ("ERPNEXT_API_KEY", "ERPNEXT_API_SECRET", "MES_ADMIN_PASSWORD") and v]
    try:
        st = mes_state().get("api_user") or {}
        secrets_ += [v for v in (st.get("key"), st.get("secret")) if v]
    except SystemExit:
        pass
    csrf = ""
    for p in pages:
        with op.open(f"{MES_WEB_URL}/{p['slug']}", timeout=60) as resp:
            body = resp.read().decode("utf-8", "replace")
            leaks = [f"secret #{i}" for i, v in enumerate(secrets_) if v in body]
            leaks += [w for w in ("Authorization", "api_secret", "ERPNEXT_API") if w in body]
            out["pages"][p["slug"]] = {"http": resp.status, "bytes": len(body), "leaks": leaks,
                                       "names_8000": "localhost:8000" in body}
            m = re.search(r'"csrf": "([0-9a-f]+)"', body)
            csrf = m.group(1) if m else csrf

    def mes_call(body: dict):
        req = urllib.request.Request(f"{SIM_URL}/api/method/mes_sf_dashboard", method="POST", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json", "X-Frappe-CSRF-Token": csrf})
        try:
            with op.open(req, timeout=120) as r:
                return 200, json.loads(r.read())["message"]
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}").get("exc_type")

    code, msg = mes_call({"operator": env["MES_ADMIN_EMAIL"]})
    out["call_as_self"] = {"http": code, "operator": (msg or {}).get("operator", {}).get("user") if code == 200 else msg}
    code2, msg2 = mes_call({"operator": "mes.operator@example.com"})
    out["call_as_someone_else"] = {"http": code2, "refused": code2 == 403, "exc": msg2 if code2 != 200 else None}
    script = sim_sql("SELECT script FROM `tabServer Script` WHERE name='mes_sf_dashboard';")
    out["prelude_session_bound"] = MES_WEB_PRELUDE_MARK in script
    try:
        urllib.request.urlopen(f"{MES_URL}/api/v1/health", timeout=5)
        out["appsmith_8082"] = "running (optional fallback)"
    except Exception:
        out["appsmith_8082"] = "not running (not needed)"
    ok = (out["signed_out"].startswith(("301", "302")) and "/login" in out["signed_out"]
          and all(v["http"] == 200 and not v["leaks"] and not v["names_8000"] for v in out["pages"].values())
          and out["call_as_self"]["operator"] == env["MES_ADMIN_EMAIL"] and out["call_as_someone_else"]["refused"]
          and out["prelude_session_bound"])
    if ok and not getattr(args, "no_browser", False) and shutil.which("node"):
        shots = EVIDENCE_DIR / "mes-web-shots"
        r = subprocess.run(["node", str(REPO / "appsmith" / "tools" / "check_web_live.js"), SIM_URL, env["MES_ADMIN_EMAIL"],
                            env["MES_ADMIN_PASSWORD"], str(shots), "--expect-oee"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900)
        enc = sys.stdout.encoding or "utf-8"
        print(r.stdout[-5000:].encode(enc, "replace").decode(enc) + r.stderr[-1500:])
        out["browser"] = {"rc": r.returncode, "shots": str(shots)}
        ok = ok and r.returncode == 0
    out["mes_api_user"] = env.get("MES_API_USER_EMAIL")
    out["ok"] = ok
    print(json.dumps(out, indent=2))
    if not ok:
        raise SystemExit("web MES verify FAILED")
    return out


def mes_verify_current(args) -> dict:
    """The MES check the sim tests use: AppSmith (mes-verify) when it runs, else the web MES (mes-web-verify)."""
    if mes_mode() == "appsmith":
        return cmd_mes_verify(args)
    out = cmd_mes_web_verify(argparse.Namespace(no_browser=True))
    st = mes_state().get("api_user") or {}
    req = urllib.request.Request(f"{SIM_URL}/api/method/frappe.auth.get_logged_user",
                                 headers={"Authorization": f"token {st.get('key')}:{st.get('secret')}"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        out["mes_api_user"] = json.loads(resp.read())["message"]
    out.update({"datasource_urls": [SIM_URL], "export_mentions_8000": 0, "mode": "web"})
    return out


# --------------------------------------------------------------------------------------------------
# Live, read-only
# --------------------------------------------------------------------------------------------------
def live_select(sql: str) -> str:
    for stmt in [s for s in sql.split(";") if s.strip()]:
        if not stmt.lstrip().upper().startswith("SELECT"):
            raise SystemExit("live access is SELECT-only")
    r = subprocess.run(["docker", "exec", "-i", LIVE_DB_CONTAINER, "sh", "-c",
                        f'MYSQL_PWD="$MARIADB_ROOT_PASSWORD" mariadb -uroot -N -B -D {LIVE_DB}'],
                       input=sql.encode(), capture_output=True, check=True)
    return r.stdout.decode("utf-8", "replace")


def live_stream(container: str, script: str, dest: Path, *, gzip_out: bool = False) -> str:
    """Stream stdout of a read-only command in a live container to a host file; return sha256."""
    if container not in (LIVE_DB_CONTAINER, LIVE_BENCH_CONTAINER):
        raise SystemExit("unexpected live container")
    h = hashlib.sha256()
    proc = subprocess.Popen(["docker", "exec", container, "sh", "-c", script],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    opener = (lambda p: gzip.open(p, "wb", compresslevel=6)) if gzip_out else (lambda p: open(p, "wb"))
    with opener(dest) as fh:
        while chunk := proc.stdout.read(1 << 20):
            fh.write(chunk)
    err = proc.stderr.read().decode(errors="replace")
    if proc.wait():
        raise SystemExit(f"live stream failed: {err}")
    with open(dest, "rb") as fh:
        while chunk := fh.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


# --------------------------------------------------------------------------------------------------
# Fingerprint
# --------------------------------------------------------------------------------------------------
def fingerprint(target: str) -> dict:
    if target == "live":
        q = live_select
        files_cmd = (["docker", "exec", LIVE_BENCH_CONTAINER, "sh", "-c",
                      f"cd {BENCH}/sites/{LIVE_SITE} && find public/files private/files -type f -printf '%p %s\\n' | sort"])
    elif target == "sim":
        guard_container(SIM_DB_CONTAINER)
        q = sim_sql
        files_cmd = None
    else:
        raise SystemExit("target must be live or sim")
    existing = set(q("SELECT table_name FROM information_schema.tables WHERE table_schema=DATABASE();").split("\n"))
    parts = []
    for t in FP_TABLES:
        tn = f"tab{t}"
        if tn in existing:
            parts.append(f"SELECT '{t}', COUNT(*), IFNULL(MAX(modified),''), "
                         f"IFNULL(BIT_XOR(CRC32(CONCAT_WS('|',name,modified,docstatus))),0) FROM `{tn}`")
    rows = q("\nUNION ALL\n".join(parts) + ";")
    tables = {}
    for line in rows.strip().split("\n"):
        name, count, mx, crc = line.split("\t")
        tables[name] = {"count": int(count), "max_modified": mx, "crc": int(crc)}
    for t in FP_TABLES:
        tables.setdefault(t, {"missing": True})
    if files_cmd:
        listing = subprocess.run(files_cmd, capture_output=True, check=True).stdout
    else:
        guard_container(SIM_BENCH_CONTAINER)
        listing = docker_exec(SIM_BENCH_CONTAINER,
                              f"cd {BENCH}/sites/{SITE} && find public/files private/files -type f -printf '%p %s\\n' | sort").stdout
    files = {"count": len([l for l in listing.splitlines() if l.strip()]),
             "sha256": hashlib.sha256(listing).hexdigest()}
    digest = hashlib.sha256(json.dumps([tables, files], sort_keys=True).encode()).hexdigest()
    return {"target": target, "taken_at": dt.datetime.now().isoformat(timespec="seconds"),
            "digest": digest, "files": files, "tables": tables}


def fp_diff(a: dict, b: dict) -> list[str]:
    diffs = []
    for t in sorted(set(a["tables"]) | set(b["tables"])):
        if a["tables"].get(t) != b["tables"].get(t):
            diffs.append(f"{t}: {a['tables'].get(t)} != {b['tables'].get(t)}")
    if a["files"] != b["files"]:
        diffs.append(f"files: {a['files']} != {b['files']}")
    return diffs


def save_json(path: Path, data: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1, sort_keys=True), encoding="utf-8")
    return path


# --------------------------------------------------------------------------------------------------
# Commands: setup
# --------------------------------------------------------------------------------------------------
def cmd_init(args) -> None:
    for d in (HOME, SECRETS_DIR, BASELINE_DIR, EVIDENCE_DIR, HOME / "live-dump", HOME / "build"):
        d.mkdir(parents=True, exist_ok=True)
    if ENV_FILE.exists():
        log(f"{ENV_FILE} exists; keeping it")
    else:
        ENV_FILE.write_text("# erpsim secrets (generated). Never commit.\n"
                            f"ERPSIM_DB_ROOT_PASSWORD={secrets.token_hex(20)}\n"
                            f"ERPSIM_ADMIN_PASSWORD={secrets.token_hex(12)}\n", encoding="utf-8")
        log(f"wrote {ENV_FILE}")


def cmd_build_context(args) -> None:
    ctx = HOME / "build"
    if ctx.resolve().parent != HOME.resolve():
        raise SystemExit("unexpected build path")
    shutil.rmtree(ctx, ignore_errors=True)
    (ctx / "apps").mkdir(parents=True)
    (ctx / "site-packages").mkdir()
    ignore = shutil.ignore_patterns(".git", "__pycache__", "*.pyc", "node_modules")
    for app, repo in HOST_REPO_APPS.items():
        shutil.copytree(LIVE_REPOS / repo, ctx / "apps" / app, ignore=ignore)
        log(f"copied host repo {repo} -> apps/{app}")
    for src, names, dest in ((f"{BENCH}/apps", LAYER_ONLY_APPS, ctx / "apps"),
                             (SITE_PACKAGES, LAYER_SITE_PACKAGES, ctx / "site-packages")):
        if not names:
            continue
        tmp = ctx / "_layer.tar"
        live_stream(LIVE_BENCH_CONTAINER,
                    f"tar -cf - --exclude=__pycache__ -C {src} " + " ".join(names), tmp)
        with tarfile.open(tmp) as tf:
            tf.extractall(dest, filter="data")
        tmp.unlink()
        log(f"copied from live container {src}: {', '.join(names)}")
    (ctx / "start.sh").write_bytes((SIM_DIR / "bench" / "start.sh").read_bytes().replace(b"\r\n", b"\n"))
    (ctx / "apps.txt").write_text("\n".join(APPS_ALL) + "\n", encoding="utf-8", newline="\n")
    refresh_sim_apps_context(ctx)
    log(f"build context ready at {ctx}")


def refresh_sim_apps_context(ctx: Path) -> None:
    """Copy this repo's sim apps (sim/apps) and the Dockerfile into the build context. `build` calls it
    too, so a change to a sim app needs only `build` + `up`, not a new read of the live bench."""
    if ctx.resolve().parent != HOME.resolve():
        raise SystemExit("unexpected build path")
    dest = ctx / "sim-apps"
    shutil.rmtree(dest, ignore_errors=True)
    dest.mkdir(parents=True)
    ignore = shutil.ignore_patterns(".git", "__pycache__", "*.pyc", "node_modules")
    for app in SIM_APPS:
        shutil.copytree(SIM_APP_SOURCES[app], dest / app,
                        ignore=shutil.ignore_patterns(".git", "__pycache__", "*.pyc", "node_modules", "tests")
                        if app == "mes_oee" else ignore)
    (ctx / "sim-apps.txt").write_text("\n".join(SIM_APPS) + "\n", encoding="utf-8", newline="\n")
    libs = ctx / "sim-libs"
    shutil.rmtree(libs, ignore_errors=True)
    libs.mkdir(parents=True)
    for lib, src in SIM_LIBS.items():
        shutil.copytree(src, libs / lib, ignore=shutil.ignore_patterns(".git", "__pycache__", "*.pyc",
                                                                         "node_modules", "tests"))
    (ctx / "sim-libs.txt").write_text("\n".join(SIM_LIBS) + "\n", encoding="utf-8", newline="\n")
    shutil.copy(SIM_DIR / "bench" / "Dockerfile", ctx / "Dockerfile")


def cmd_build(args) -> None:
    ctx = HOME / "build"
    refresh_sim_apps_context(ctx)
    t0 = time.time()
    subprocess.run(["docker", "build", "-t", SIM_IMAGE, "-f", str(ctx / "Dockerfile"), str(ctx)], check=True)
    log(f"built {SIM_IMAGE} in {time.time() - t0:.0f}s")


def cmd_dump_live(args) -> None:
    ts = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    dest = HOME / "live-dump" / ts
    dest.mkdir(parents=True)
    t0 = time.time()
    fp_before = fingerprint("live")
    sql_sha = live_stream(
        LIVE_DB_CONTAINER,
        f'MYSQL_PWD="$MARIADB_ROOT_PASSWORD" mariadb-dump -uroot --single-transaction --quick '
        f'--lock-tables=false --skip-triggers {LIVE_DB}',
        dest / "database.sql.gz", gzip_out=True)
    files_sha = live_stream(LIVE_BENCH_CONTAINER,
                            f"tar -cf - -C {BENCH}/sites/{LIVE_SITE} public/files private/files",
                            dest / "files.tar")
    manifest = {"taken_at": ts, "source": f"{LIVE_DB_CONTAINER}:{LIVE_DB} + {LIVE_BENCH_CONTAINER}:sites/{LIVE_SITE}",
                "method": "mariadb-dump --single-transaction (read-only) + tar (read-only)",
                "database.sql.gz": {"sha256": sql_sha, "bytes": (dest / "database.sql.gz").stat().st_size},
                "files.tar": {"sha256": files_sha, "bytes": (dest / "files.tar").stat().st_size},
                "seconds": round(time.time() - t0, 1), "live_fingerprint_digest": fp_before["digest"]}
    save_json(dest / "manifest.json", manifest)
    save_json(dest / "live-fingerprint.json", fp_before)
    log(json.dumps(manifest, indent=1))


def wait_db() -> None:
    for _ in range(120):
        r = subprocess.run(["docker", "inspect", SIM_DB_CONTAINER, "--format", "{{.State.Health.Status}}"],
                           capture_output=True, text=True)
        if r.stdout.strip() == "healthy":
            return
        time.sleep(5)
    raise SystemExit("sim db did not become healthy")


def wait_ping(timeout_s: int = 1200) -> float:
    t0 = time.time()
    while time.time() - t0 < timeout_s:
        try:
            with urllib.request.urlopen(f"{SIM_URL}/api/method/ping", timeout=10) as r:
                if json.loads(r.read()).get("message") == "pong":
                    return time.time() - t0
        except (urllib.error.URLError, OSError, ValueError):
            pass
        time.sleep(3)
    raise SystemExit(f"{SIM_URL} did not answer ping within {timeout_s}s")


def cmd_up(args) -> None:
    guard_compose_config()
    compose("up", "-d", capture=False)
    if not args.no_wait:
        wait_db()
        log(f"ping after {wait_ping():.0f}s")


def cmd_down(args) -> None:
    guard_compose_config()
    compose("down", capture=False)          # never -v: volumes are kept


def cmd_status(args) -> None:
    print(compose("ps", "-a").stdout.decode())
    for v in list(VOLUME_PAIRS) + list(VOLUME_PAIRS.values()):
        r = subprocess.run(["docker", "volume", "inspect", v, "--format", "{{json .Labels}}"],
                           capture_output=True, text=True)
        print(v, r.stdout.strip() or "(missing)")


def latest_live_dump() -> Path:
    dumps = sorted((HOME / "live-dump").glob("*/manifest.json"))
    if not dumps:
        raise SystemExit("no live dump; run dump-live")
    return dumps[-1].parent


def stream_into(container: str, script: str, src: Path, *, gunzip: bool = False, user: str | None = None) -> None:
    guard_container(container)
    cmd = ["docker", "exec", "-i"] + (["-u", user] if user else []) + [container, "sh", "-c", script]
    deny_check_cmd(cmd)
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    opener = gzip.open if gunzip else open
    with opener(src, "rb") as fh:
        while chunk := fh.read(1 << 20):
            proc.stdin.write(chunk)
    proc.stdin.close()
    err = proc.stderr.read().decode(errors="replace")
    if proc.wait():
        raise SystemExit(f"stream into {container} failed: {err}")


def cmd_init_site(args) -> None:
    """First-time load: empty erpsim stack + latest live dump -> unsanitised-then-sanitised sim site."""
    dump = Path(args.dump) if args.dump else latest_live_dump()
    env = load_env(ENV_FILE)
    guard_compose_config()
    compose("up", "-d", capture=False)
    wait_db()
    for vol in VOLUME_PAIRS:
        guard_volume(vol, sentinel=False)
    probe = helper({"erpsim_bench_sites": "/v:ro"}, f"test -e /v/{SITE} && echo exists || echo new")
    if probe.strip() == "exists" and not args.force:
        raise SystemExit("sim site already exists in erpsim_bench_sites; use reset, or --force to reload")

    log("writing sentinels and site config")
    docker_exec(SIM_DB_CONTAINER, f"echo 'erpsim simulation DB volume - safe to wipe' > /var/lib/mysql/{SENTINEL}")
    db_password = secrets.token_hex(16)
    site_cfg = {"db_name": SIM_DB, "db_user": SIM_DB, "db_password": db_password, "db_type": "mariadb",
                "encryption_key": base64.urlsafe_b64encode(os.urandom(32)).decode(),
                "host_name": f"http://sim.localhost:{SIM_PORT}", "simulation_environment": 1,
                "mute_emails": 1, "disable_async": 1, "allow_tests": True}
    common = {"db_host": "db", "db_port": 3306, "default_site": SITE, "redis_cache": "redis://redis-cache:6379",
              "redis_queue": "redis://redis-queue:6379", "server_script_enabled": 1}
    payload = json.dumps({"site": site_cfg, "common": common, "apps": APPS_ALL + SIM_APPS}).encode()
    docker_exec(SIM_BENCH_CONTAINER, (
        "cd sites && python3 -c \"import json,sys,os;p=json.load(sys.stdin);"
        f"os.makedirs('{SITE}/public/files',exist_ok=True);os.makedirs('{SITE}/private/files',exist_ok=True);"
        f"os.makedirs('{SITE}/private/backups',exist_ok=True);os.makedirs('{SITE}/logs',exist_ok=True);"
        f"open('{SITE}/site_config.json','w').write(json.dumps(p['site'],indent=1));"
        "open('common_site_config.json','w').write(json.dumps(p['common'],indent=1));"
        "open('apps.txt','w').write(chr(10).join(p['apps'])+chr(10));"
        f"open('{SENTINEL}','w').write('erpsim simulation sites volume - safe to wipe'+chr(10))\""),
        input=payload)
    guard_sites_volume("erpsim_bench_sites")

    log(f"creating {SIM_DB} and importing {dump / 'database.sql.gz'}")
    sim_sql(f"DROP DATABASE IF EXISTS `{SIM_DB}`; CREATE DATABASE `{SIM_DB}` CHARACTER SET utf8mb4 "
            f"COLLATE utf8mb4_unicode_ci; CREATE USER IF NOT EXISTS '{SIM_DB}'@'%' IDENTIFIED BY '{db_password}';"
            f" ALTER USER '{SIM_DB}'@'%' IDENTIFIED BY '{db_password}'; GRANT ALL PRIVILEGES ON `{SIM_DB}`.* "
            f"TO '{SIM_DB}'@'%'; FLUSH PRIVILEGES;", db=None)
    t0 = time.time()
    stream_into(SIM_DB_CONTAINER, f'MYSQL_PWD="$MARIADB_ROOT_PASSWORD" mariadb -uroot {SIM_DB}',
                dump / "database.sql.gz", gunzip=True)
    log(f"import done in {time.time() - t0:.0f}s")
    purge_retired_apps_sql()
    pre_sanitise_sql()
    log("extracting site files")
    stream_into(SIM_BENCH_CONTAINER, f"tar -xf - -C {BENCH}/sites/{SITE}", dump / "files.tar", user="frappe")
    compose("restart", "bench", capture=False)
    log(f"ping after {wait_ping():.0f}s")


def purge_retired_apps_sql() -> None:
    """Remove apps that are not in the sim image from the imported DB. Frappe cannot boot a site whose
    installed_apps names an app missing from the bench, and `bench uninstall-app` needs the app's code,
    so this is done in SQL before the bench serves a single request."""
    for app in APPS_RETIRED:
        doctypes = sim_sql(f"SELECT name FROM `tabDocType` WHERE module IN "
                           f"(SELECT name FROM `tabModule Def` WHERE app_name='{app}')").splitlines()
        log(f"purging retired app {app} from the imported DB (doctypes: {', '.join(doctypes) or 'none'})")
        sim_sql(f"""
CREATE TEMPORARY TABLE erpsim_mods AS SELECT name FROM `tabModule Def` WHERE app_name='{app}';
CREATE TEMPORARY TABLE erpsim_dts AS SELECT name FROM `tabDocType` WHERE module IN (SELECT name FROM erpsim_mods);
CREATE TEMPORARY TABLE erpsim_pages AS SELECT name FROM `tabPage` WHERE module IN (SELECT name FROM erpsim_mods);
DELETE FROM `tabDocField` WHERE parent IN (SELECT name FROM erpsim_dts);
DELETE FROM `tabDocPerm` WHERE parent IN (SELECT name FROM erpsim_dts);
DELETE FROM `tabCustom DocPerm` WHERE parent IN (SELECT name FROM erpsim_dts);
DELETE FROM `tabCustom Field` WHERE dt IN (SELECT name FROM erpsim_dts);
DELETE FROM `tabProperty Setter` WHERE doc_type IN (SELECT name FROM erpsim_dts);
DELETE FROM `tabDocType` WHERE name IN (SELECT name FROM erpsim_dts);
DELETE FROM `tabHas Role` WHERE parenttype='Page' AND parent IN (SELECT name FROM erpsim_pages);
DELETE FROM `tabPage` WHERE name IN (SELECT name FROM erpsim_pages);
DELETE FROM `tabWorkspace` WHERE module IN (SELECT name FROM erpsim_mods);
DELETE FROM `tabModule Def` WHERE name IN (SELECT name FROM erpsim_mods);
DELETE FROM `tabInstalled Application` WHERE app_name='{app}';
UPDATE `tabDefaultValue` SET defvalue=JSON_REMOVE(defvalue, JSON_UNQUOTE(JSON_SEARCH(defvalue, 'one', '{app}')))
 WHERE parent='__global' AND defkey='installed_apps' AND JSON_SEARCH(defvalue, 'one', '{app}') IS NOT NULL;
""" + "".join(f"DROP TABLE IF EXISTS `tab{dt}`;" + chr(10) for dt in doctypes))


def pre_sanitise_sql() -> None:
    """Applied straight after import, before the sim bench serves a single request."""
    log("pre-sanitise: webhooks off, encrypted secrets and API keys dropped, scheduler off")
    sim_sql("""
UPDATE `tabWebhook` SET enabled=0;
DELETE FROM `__Auth` WHERE encrypted=1;
UPDATE `tabUser` SET api_key=NULL;
UPDATE `tabEmail Account` SET enable_incoming=0, enable_outgoing=0;
UPDATE `tabSingles` SET value='0' WHERE doctype='System Settings' AND field='enable_scheduler';
""")


def bench_cmd(script: str, *, env_names=None, env=None, check=True, timeout=None):
    guard_sites_volume("erpsim_bench_sites")
    return docker_exec(SIM_BENCH_CONTAINER, f"cd {BENCH} && {script}", user="frappe",
                       env_names=env_names, env=env, check=check, timeout=timeout)


def cmd_sanitise(args) -> None:
    env = {**os.environ, **load_env(ENV_FILE)}
    for app in APPS_REMOVE:
        installed = bench_cmd(f"bench --site {SITE} list-apps").stdout.decode()
        if app not in installed:
            log(f"{app}: not installed")
            continue
        log(f"uninstalling {app}")
        r = bench_cmd(f"bench --site {SITE} uninstall-app {app} --yes --no-backup --force", check=False)
        tail = (r.stdout + r.stderr).decode(errors="replace").strip().splitlines()[-3:]
        log(f"  rc={r.returncode} {' | '.join(tail)}")
        if r.returncode:
            raise SystemExit(f"uninstall {app} failed")
    # copy the sanitise script in and run it; the API secret comes back on stdout and goes straight to
    # the secrets file, never to the console.
    script = (SIM_DIR / "bench" / "sanitise.py").read_bytes()
    docker_exec(SIM_BENCH_CONTAINER, "mkdir -p /tmp/erpsim && cat > /tmp/erpsim/sanitise.py", user="frappe",
                input=script)
    r = bench_cmd(f"cd sites && ERPSIM_SITE={SITE} ERPSIM_API_USER={SIM_API_USER} ../env/bin/python /tmp/erpsim/sanitise.py",
                  env_names=["ERPSIM_ADMIN_PASSWORD"], env=env, check=False)
    lines = r.stdout.decode(errors="replace").splitlines()
    for l in lines:
        if l.startswith("ERPSIM_API_KEY=") or l.startswith("ERPSIM_API_SECRET="):
            continue
        print("  " + l)
    if r.returncode:
        raise SystemExit("sanitise failed: " + r.stderr.decode(errors="replace")[-2000:])
    creds = [l for l in lines if l.startswith(("ERPSIM_API_KEY=", "ERPSIM_API_SECRET="))]
    if len(creds) == 2:
        API_FILE.write_text("# sim API user (generated). Header: Authorization: token KEY:SECRET\n"
                            f"ERPSIM_API_USER={SIM_API_USER}\nERPSIM_URL={SIM_URL}\n" + "\n".join(creds) + "\n",
                            encoding="utf-8")
        log(f"sim API credentials written to {API_FILE}")
    install_mes_scripts()
    install_sim_apps()
    bench_cmd(f"bench --site {SITE} clear-cache")
    compose("restart", "bench", capture=False)
    log(f"ping after {wait_ping():.0f}s")


def install_sim_apps() -> None:
    """Install the simulator's own apps (SIM_APPS, from sim/apps) on the SIM site. Idempotent. The app's
    before_install hook also refuses any site without the sentinel, the sim flag and the sim DB name."""
    guard_sites_volume("erpsim_bench_sites")
    for app in SIM_APPS:
        probe = docker_exec(SIM_BENCH_CONTAINER, f"test -f {BENCH}/apps/{app}/{app}/hooks.py && echo yes || echo no",
                            user="frappe").stdout.decode().strip()
        if probe != "yes":
            raise SystemExit(f"{app} is not in the running {SIM_IMAGE} image; run `build` then `up` first")
        bench_cmd(f"sed -i -e '$a\\' sites/apps.txt; grep -qx {app} sites/apps.txt || echo {app} >> sites/apps.txt")
        if app in bench_cmd(f"bench --site {SITE} list-apps").stdout.decode():
            log(f"{app}: already installed on {SITE}")
            continue
        log(f"installing {app} on {SITE}")
        r = bench_cmd(f"bench --site {SITE} install-app {app}", check=False)
        tail = (r.stdout + r.stderr).decode(errors="replace").strip().splitlines()[-5:]
        log(f"  rc={r.returncode} {' | '.join(tail)}")
        if r.returncode:
            raise SystemExit(f"install {app} failed")


def install_mes_scripts() -> None:
    """Install the mes_* API Server Scripts from the comp_demo source (read) with the sim YAML.
    The only change to the source is the rendered API_USERS list, which gets the sim API user."""
    stage = HOME / "build" / "mes_install"
    shutil.rmtree(stage, ignore_errors=True)
    (stage / "src").mkdir(parents=True)
    for f in (MES_SRC / "server_scripts").glob("*.py"):
        shutil.copy(f, stage / "src" / f.name)
    prelude = (stage / "src" / "_prelude.py").read_text(encoding="utf-8")
    old = '"API_USERS": ["appsmith-mes@local.test", "copilot-api@copilot.local"],'
    if old not in prelude:
        raise SystemExit("_prelude.py API_USERS line changed; update erpsim.install_mes_scripts")
    prelude = prelude.replace(old, f'"API_USERS": ["appsmith-mes@local.test", "copilot-api@copilot.local", "{SIM_API_USER}"],')
    (stage / "src" / "_prelude.py").write_text(prelude, encoding="utf-8", newline="\n")
    shutil.copy(MES_SRC / "setup" / "install_server_scripts.py", stage / "install_server_scripts.py")
    shutil.copy(MES_SRC / "site_config.py", stage / "site_config.py")
    shutil.copy(SIM_DIR / "mes" / "sim.yaml", stage / "site.yaml")
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tf:
        tf.add(stage, arcname="mes_install")
    docker_exec(SIM_BENCH_CONTAINER, "rm -rf /tmp/erpsim/mes_install && mkdir -p /tmp/erpsim && tar -xf - -C /tmp/erpsim",
                user="frappe", input=buf.getvalue())
    r = bench_cmd(f"cd sites && FRAPPE_SITE={SITE} ../env/bin/python -W ignore /tmp/erpsim/mes_install/install_server_scripts.py "
                  "/tmp/erpsim/mes_install/src /tmp/erpsim/mes_install/site.yaml", check=False)
    print(r.stdout.decode(errors="replace"))
    if r.returncode:
        raise SystemExit("MES script install failed: " + r.stderr.decode(errors="replace")[-2000:])
    docker_exec(SIM_BENCH_CONTAINER, "rm -rf /tmp/erpsim/mes_install", user="frappe")


# --------------------------------------------------------------------------------------------------
# Baseline snapshot and reset
# --------------------------------------------------------------------------------------------------
def ensure_baseline_volume(name: str) -> None:
    guard_volume_name(name)
    r = subprocess.run(["docker", "volume", "inspect", name], capture_output=True)
    if r.returncode:
        run(["docker", "volume", "create", "--label", f"com.docker.compose.project={PROJECT}",
             "--label", "erpsim.role=baseline", name])
        log(f"created volume {name}")


# The wipe keeps the sentinel until the copy brings the baseline's own one, so a wipe that fails half way still
# leaves a volume the guards recognise (on 2026-12-03 an `rm -rf` that stopped on an emptied 120 KB directory left
# erpsim_db_data with no sentinel, and the guarded reset then refused to repair it). Docker Desktop's volume
# filesystem sometimes reports "Directory not empty" on a large directory it has just emptied, so the wipe retries.
COPY_SCRIPT = f"""
for i in 1 2 3 4 5; do
  find /to -mindepth 1 -maxdepth 1 ! -name {SENTINEL} -exec rm -rf {{}} + && break
  echo "wipe attempt $i failed; retrying" >&2; sleep 2
done
left=$(find /to -mindepth 1 -maxdepth 1 ! -name {SENTINEL} | head -5)
if [ -n "$left" ]; then echo "wipe incomplete, left: $left" >&2; exit 3; fi
test -f /from/{SENTINEL} || {{ echo "baseline has no {SENTINEL}" >&2; exit 4; }}
cp -a /from/. /to/ && sync && test -f /to/{SENTINEL}
"""


def copy_volume(src: str, dst: str) -> None:
    guard_volume(src)
    guard_volume_name(dst)
    try:
        helper({src: "/from:ro", dst: "/to"}, COPY_SCRIPT)
    except subprocess.CalledProcessError as e:
        err = (e.stderr or b"").decode("utf-8", "replace").strip()[-1500:]
        raise SystemExit(f"copy {src} -> {dst} failed (exit {e.returncode}): {err or 'no error output'}")


def cmd_snapshot(args) -> None:
    """Freeze the current (sanitised) sim as the baseline: SQL + files tars and baseline volumes."""
    guard_compose_config()
    guard_sites_volume("erpsim_bench_sites")
    guard_volume("erpsim_db_data")
    fp = fingerprint("sim")
    BASELINE_DIR.mkdir(parents=True, exist_ok=True)
    log("dumping sim DB to baseline/database.sql.gz (for the bench-restore method)")
    h = hashlib.sha256()
    guard_container(SIM_DB_CONTAINER)
    proc = subprocess.Popen(["docker", "exec", SIM_DB_CONTAINER, "sh", "-c",
                             f'MYSQL_PWD="$MARIADB_ROOT_PASSWORD" mariadb-dump -uroot --single-transaction --quick '
                             f'--lock-tables=false {SIM_DB}'], stdout=subprocess.PIPE)
    with gzip.open(BASELINE_DIR / "database.sql.gz", "wb", compresslevel=6) as fh:
        while chunk := proc.stdout.read(1 << 20):
            fh.write(chunk)
    if proc.wait():
        raise SystemExit("sim dump failed")
    for kind in ("public", "private"):
        # bench restore extracts with `tar --strip 2` inside the site folder, so members must be
        # ./<site>/<kind>/files/... (the layout `bench backup --with-files` writes).
        r = docker_exec(SIM_BENCH_CONTAINER, f"tar -cf - -C {BENCH}/sites ./{SITE}/{kind}/files", user="frappe")
        (BASELINE_DIR / f"{kind}-files.tar").write_bytes(r.stdout)
    log("stopping stack and copying working volumes to baseline volumes")
    compose("down", capture=False)
    t0 = time.time()
    for work, base in VOLUME_PAIRS.items():
        ensure_baseline_volume(base)
        copy_volume(work, base)
    log(f"volume snapshot took {time.time() - t0:.0f}s")
    save_json(BASELINE_DIR / "baseline-fingerprint.json", fp)
    save_json(BASELINE_DIR / "manifest.json", {"taken_at": dt.datetime.now().isoformat(timespec="seconds"),
                                               "fingerprint_digest": fp["digest"],
                                               "volumes": VOLUME_PAIRS, "site": SITE, "db": SIM_DB})
    compose("up", "-d", capture=False)
    wait_db()
    log(f"ping after {wait_ping():.0f}s; baseline digest {fp['digest'][:16]}")


def verify_baseline() -> dict:
    base = json.loads((BASELINE_DIR / "baseline-fingerprint.json").read_text(encoding="utf-8"))
    now = fingerprint("sim")
    diffs = fp_diff(base, now)
    return {"match": not diffs, "baseline_digest": base["digest"], "sim_digest": now["digest"], "diffs": diffs}


def cmd_reset(args) -> None:
    t0 = time.time()
    guard_all()
    timings = {}
    if args.method == "volume":
        compose("down", capture=False)                       # removes containers (and redis state)
        timings["down"] = time.time() - t0
        for work, base in VOLUME_PAIRS.items():
            guard_volume(work)                               # re-check right before the wipe
            copy_volume(base, work)
        timings["copy"] = time.time() - t0
        compose("up", "-d", capture=False)
    else:  # bench restore
        compose("down", capture=False)
        timings["down"] = time.time() - t0
        compose("up", "-d", "db", capture=False)
        wait_db()
        helper({"erpsim_bench_sites": "/s"},
               f"rm -rf /s/{SITE}/public/files /s/{SITE}/private/files /s/{SITE}/files && "
               f"mkdir -p /s/{SITE}/public/files /s/{SITE}/private/files && chown -R 1000:1000 /s/{SITE}")
        r = compose("run", "--rm", "--no-deps", "-T", "-v", f"{BASELINE_DIR.as_posix()}:/baseline:ro", "--entrypoint", "bash",
                    "bench", "-lc",
                    "set -e; mkdir -p /tmp/bl && cp /baseline/database.sql.gz /baseline/public-files.tar "
                    "/baseline/private-files.tar /tmp/bl/ && cd /home/frappe/frappe-bench && "
                    f"bench --site {SITE} restore /tmp/bl/database.sql.gz --db-root-username root "
                    '--db-root-password "$DB_ROOT_PASSWORD" --with-public-files /tmp/bl/public-files.tar '
                    "--with-private-files /tmp/bl/private-files.tar --force", check=False)
        print(r.stdout.decode(errors="replace")[-3000:])
        if r.returncode:
            raise SystemExit("bench restore failed: " + r.stderr.decode(errors="replace")[-3000:])
        timings["restore"] = time.time() - t0
        compose("up", "-d", capture=False)
    wait_db()
    wait_ping()
    timings["serving"] = time.time() - t0
    result = verify_baseline()
    timings["verified"] = time.time() - t0
    result.update({"method": args.method, "seconds": {k: round(v, 1) for k, v in timings.items()},
                   "finished_at": dt.datetime.now().isoformat(timespec="seconds")})
    path = save_json(EVIDENCE_DIR / f"reset-{args.method}-{dt.datetime.now():%Y%m%d-%H%M%S}.json", result)
    log(f"reset ({args.method}) {'OK' if result['match'] else 'MISMATCH'} in {timings['verified']:.0f}s -> {path}")
    if not result["match"]:
        for d in result["diffs"]:
            print("  " + d)
        raise SystemExit(2)
    ensure_sim_employees()          # after the baseline check, so the check still matches the saved baseline
    ensure_install_key()            # before the accounts: they are made with this key
    ensure_sim_accounts()
    ensure_sim_api_role()
    ensure_web_mes_after_reset()


# The sim API user (simsession.py, the console's host tools) needs this role: erpsim_session.session.authorize() refuses
# without it. The session app grants it once at install; a baseline saved without it would refuse every simsession call.
SIM_API_ROLE_SCRIPT = f'''
import frappe
frappe.init(site="{SITE}"); frappe.connect()
from erpsim_session.guard import assert_simulation_site
assert_simulation_site()
frappe.set_user("Administrator")
user = "{SIM_API_USER}"
if frappe.db.exists("User", user) and "Simulation Manager" not in frappe.get_roles(user):
    frappe.get_doc("User", user).add_roles("Simulation Manager")
    frappe.db.commit()
    print("sim api role: granted Simulation Manager to " + user)
else:
    print("sim api role: ok")
'''


def ensure_sim_api_role() -> None:
    """Give the sim API user the Simulation Manager role back when the restored baseline lacks it. Idempotent."""
    r = subprocess.run(["docker", "exec", "-i", "-u", "frappe", SIM_BENCH_CONTAINER, "sh", "-c",
                        f"cd {BENCH}/sites && ../env/bin/python -"],
                       input=SIM_API_ROLE_SCRIPT.encode(), capture_output=True)
    out = (r.stdout.decode(errors="replace") + r.stderr.decode(errors="replace")).strip().splitlines()
    msg = [line for line in out if "sim api role:" in line]
    log(msg[-1] if not r.returncode and msg else "WARNING: could not check the sim API user's role: " + " | ".join(out[-3:]))


def cmd_ensure_sim(args) -> None:
    """`ensure-sim`: the post-reset checks on their own (setup-all.ps1 runs it on every start)."""
    guard_all(need_running=True)
    ensure_install_key()
    ensure_sim_api_role()
    ensure_web_mes_after_reset()


def ensure_install_key() -> None:
    """The sim MES settings file holds an install key for the sim Administrator (mes-init). A baseline saved before
    that key existed, or after it was rotated, rejects it (HTTP 401), and then the MES logins and server scripts cannot
    be installed. Test it; when ERPNext refuses it, generate a fresh key and write it into the settings file."""
    if not MES_ENV.exists():
        return
    env = load_env(MES_ENV)
    guard_mes_env(env)
    req = urllib.request.Request(f"{SIM_URL}/api/method/frappe.auth.get_logged_user",
                                 headers={"Authorization": f"token {env.get('ERPNEXT_API_KEY')}:{env.get('ERPNEXT_API_SECRET')}"})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            if json.loads(resp.read()).get("message") == "Administrator":
                log("sim install key: ok")
                return
    except urllib.error.HTTPError as e:
        if e.code not in (401, 403):
            log(f"WARNING: could not test the sim install key (HTTP {e.code})")
            return
    r = bench_cmd(f"bench --site {SITE} execute erpsim_session.mes_oee_setup.admin_api_key")
    keys = json.loads(r.stdout.decode().strip().splitlines()[-1])
    if not (keys.get("api_key") and keys.get("api_secret")):
        log("WARNING: could not generate a new sim install key")
        return
    lines = MES_ENV.read_text(encoding="utf-8").splitlines()
    out = []
    for line in lines:
        if line.startswith("ERPNEXT_API_KEY="):
            line = f"ERPNEXT_API_KEY={keys['api_key']}"
        elif line.startswith("ERPNEXT_API_SECRET="):
            line = f"ERPNEXT_API_SECRET={keys['api_secret']}"
        out.append(line)
    MES_ENV.write_text("\n".join(out) + "\n", encoding="utf-8", newline="\n")
    log(f"sim install key: ERPNext refused the old one; wrote a new key for the sim Administrator to {MES_ENV}")


def ensure_web_mes_after_reset() -> None:
    """A reset restores the baseline; a baseline saved before the web MES existed has no mes_web on the site, so
    /mes/<page> answers 404. When the image carries mes_web, install it again (mes-web-setup) so the pages never
    disappear after a reset. `snapshot` afterwards keeps it in the baseline and makes this a no-op."""
    if "mes_web" in bench_cmd(f"bench --site {SITE} list-apps", check=False).stdout.decode(errors="replace"):
        return
    probe = docker_exec(SIM_BENCH_CONTAINER, f"test -f {BENCH}/apps/mes_web/mes_web/hooks.py && echo yes || echo no",
                        user="frappe").stdout.decode().strip()
    if probe != "yes" or not MES_ENV.exists():
        log("note: the baseline has no web MES (mes_web) and this image cannot add it; run `build`, `up`, `mes-web-setup`")
        return
    log("the restored baseline has no web MES: installing it again (mes-web-setup); `snapshot` keeps it in the baseline")
    try:
        cmd_mes_web_setup(argparse.Namespace(no_browser=True))
    except SystemExit as e:
        log(f"WARNING: reinstalling the web MES after the reset failed ({e}); run `python sim/erpsim.py mes-web-setup`")


# The sim's shop-floor staff: Voltra needs 20 active employees so concurrent operations can book one each.
# Added after every reset (a reset restores the baseline, which does not carry them). Idempotent.
SIM_EMPLOYEE_TARGET = 20
SIM_EMPLOYEE_COMPANY = "Voltra Power Tools Sdn Bhd"
SIM_EMPLOYEE_NAMES = [("Hafiz", "Rahman", "Male"), ("Aina", "Sofea", "Female"), ("Kevin", "Ong", "Male"),
                      ("Priya", "Devi", "Female"), ("Zul", "Amir", "Male"), ("Mei Fen", "Lee", "Female"),
                      ("Ravi", "Shankar", "Male"), ("Nor", "Hidayah", "Female"), ("Daniel", "Yap", "Male"),
                      ("Siti", "Zulaikha", "Female")]
SIM_EMPLOYEE_SCRIPT = f'''
import frappe
COMPANY = {SIM_EMPLOYEE_COMPANY!r}
TARGET = {SIM_EMPLOYEE_TARGET}
NEW = {SIM_EMPLOYEE_NAMES!r}
frappe.init(site="{SITE}")
frappe.connect()
frappe.set_user("Administrator")
have = frappe.db.count("Employee", {{"company": COMPANY, "status": "Active"}})
added = 0
for f, l, g in NEW:
    if have + added >= TARGET:
        break
    if frappe.db.exists("Employee", {{"first_name": f, "last_name": l, "company": COMPANY}}):
        continue
    frappe.get_doc({{"doctype": "Employee", "first_name": f, "last_name": l, "gender": g,
                    "date_of_birth": "1992-05-14", "date_of_joining": "2024-01-02",
                    "company": COMPANY, "status": "Active"}}).insert(ignore_permissions=True)
    added += 1
frappe.db.commit()
print("sim employees:", have, "->", have + added, "active")
'''


def ensure_sim_employees() -> None:
    """Top the Voltra employee pool up to SIM_EMPLOYEE_TARGET on the sim site. Runs inside the bench container."""
    r = subprocess.run(["docker", "exec", "-i", SIM_BENCH_CONTAINER, "sh", "-c",
                        f"cd {BENCH}/sites && ../env/bin/python -"],
                       input=SIM_EMPLOYEE_SCRIPT.encode(), capture_output=True)
    out = (r.stdout.decode(errors="replace") + r.stderr.decode(errors="replace")).strip().splitlines()
    msg = [line for line in out if "sim employees:" in line]
    if r.returncode or not msg:
        log("WARNING: could not top up the sim employees: " + " | ".join(out[-3:]))
    else:
        log(msg[-1])


def ensure_sim_accounts() -> None:
    """One login for the sim ERPNext and the sim MES: the admin (every role, same password) and the sample users.
    A reset restores ERPNext's baseline, which does not carry them; the MES (AppSmith) keeps its own. Idempotent."""
    if not MES_ENV.exists():
        return
    env = load_env(MES_ENV)
    guard_mes_env(env)
    command = "accounts"
    try:
        urllib.request.urlopen(f"{MES_URL}/api/v1/health", timeout=10)
    except Exception:
        # AppSmith is not running: the web MES signs in with ERPNext itself, so make the ERPNext side only.
        command = "web-accounts"
        log("sim MES AppSmith is not running; syncing the ERPNext logins only (web MES)")
    r = run_mesbox_host(command, env)
    out = (r.stdout + r.stderr).strip().splitlines()
    if r.returncode:
        log("WARNING: could not sync the sim accounts: " + " | ".join(out[-3:]))
    else:
        log("sim accounts: " + ("; ".join(x for x in out if x.startswith(("added", "upd", "WARN"))) or "in step"))


def cmd_mes_accounts(args) -> None:
    guard_all(need_running=True)
    ensure_sim_accounts()


def cmd_fingerprint(args) -> None:
    fp = fingerprint(args.target)
    if args.out:
        save_json(Path(args.out), fp)
    if args.compare:
        other = json.loads(Path(args.compare).read_text(encoding="utf-8"))
        diffs = fp_diff(other, fp)
        print(json.dumps({"digest": fp["digest"], "compare_digest": other["digest"], "match": not diffs,
                          "diffs": diffs}, indent=1))
        if diffs:
            raise SystemExit(2)
    else:
        print(json.dumps({"digest": fp["digest"], "files": fp["files"],
                          "counts": {k: v.get("count") for k, v in fp["tables"].items()}}, indent=1))


# --------------------------------------------------------------------------------------------------
# Phase 12: the generator runner service (Compose service "runner"; erpsim_session.runner)
# --------------------------------------------------------------------------------------------------
def runner_state() -> dict:
    """The runner container's state (read-only): running, health, restart count and policy, mounts, ports."""
    r = subprocess.run(["docker", "inspect", SIM_RUNNER_CONTAINER, "--format", "{{json .}}"], capture_output=True,
                       text=True)
    if r.returncode:
        return {"exists": False, "running": False}
    j = json.loads(r.stdout)
    st = j.get("State") or {}
    return {"exists": True, "running": bool(st.get("Running")), "status": st.get("Status"),
            "health": (st.get("Health") or {}).get("Status"), "restart_count": j.get("RestartCount"),
            "started_at": st.get("StartedAt"), "restart_policy": (j.get("HostConfig") or {}).get("RestartPolicy", {}).get("Name"),
            "project": (j.get("Config", {}).get("Labels") or {}).get("com.docker.compose.project"),
            "mounts": [m.get("Source") or m.get("Name") for m in j.get("Mounts") or []],
            "mount_targets": [m.get("Destination") for m in j.get("Mounts") or []],
            "port_bindings": (j.get("HostConfig") or {}).get("PortBindings") or {}}


def runner_start(wait_s: int = 120) -> dict:
    guard_compose_config()
    compose("up", "-d", "--no-deps", "runner", capture=False)
    t_end = time.time() + wait_s
    while time.time() < t_end:
        st = runner_state()
        if st.get("running") and st.get("health") in ("healthy", None):
            return st
        time.sleep(2)
    return runner_state()


def runner_stop() -> dict:
    guard_compose_config()
    if runner_state().get("exists"):
        guard_container(SIM_RUNNER_CONTAINER)
        compose("stop", "runner", capture=False)
    return runner_state()


def cmd_runner_up(args) -> None:
    print(json.dumps(runner_start(), indent=1))


def cmd_runner_down(args) -> None:
    print(json.dumps(runner_stop(), indent=1))


def cmd_runner_status(args) -> None:
    st = runner_state()
    print(json.dumps(st, indent=1))
    if st.get("exists"):
        guard_container(SIM_RUNNER_CONTAINER)
        logs = run(["docker", "logs", "--tail", str(args.lines), SIM_RUNNER_CONTAINER], check=False)
        print((logs.stdout + logs.stderr).decode("utf-8", "replace"))


def sim_api(method: str, path: str, data: dict | None = None) -> dict:
    """Call the SIM site with the sim API user's own token (never the live one)."""
    creds = load_env(API_FILE)
    if not creds.get("ERPSIM_URL", "").endswith(f":{SIM_PORT}"):
        refuse("sim API URL is not the sim port")
    req = urllib.request.Request(SIM_URL + path.replace(" ", "%20"), method=method,
                                 data=json.dumps(data).encode() if data is not None else None,
                                 headers={"Authorization": f"token {creds['ERPSIM_API_KEY']}:{creds['ERPSIM_API_SECRET']}",
                                          "Content-Type": "application/json", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")
        raise SystemExit(f"{method} {path} -> {e.code}: {body[:1500]}")


def cmd_smoke(args) -> None:
    """Simulation-style writes on the SIM only: a submitted Material Receipt Stock Entry, then MES Work Order
    actions (issue materials = submitted Material Transfer for Manufacture, then stop) through the mes_* API."""
    guard_container(SIM_BENCH_CONTAINER)
    company = "Voltra Power Tools Sdn Bhd"
    q = urllib.parse.quote
    wos = sim_api("GET", "/api/resource/Work Order?limit_page_length=100&order_by=name%20asc&fields="
                  + q(json.dumps(["name", "production_item", "qty"])) + "&filters="
                  + q(json.dumps([["company", "=", company], ["status", "=", "Not Started"], ["docstatus", "=", 1]])))["data"]
    chosen = None
    for w in wos:
        doc = sim_api("GET", f"/api/resource/Work Order/{q(w['name'])}")["data"]
        items = doc.get("required_items") or []
        if not items:
            continue
        plain = True
        for it in items:
            item = sim_api("GET", f"/api/resource/Item/{q(it['item_code'])}")["data"]
            if item.get("has_batch_no") or item.get("has_serial_no") or not item.get("is_stock_item"):
                plain = False
                break
        if plain:
            chosen = doc
            break
    if not chosen:
        raise SystemExit("no Not Started Voltra work order with plain (non batch/serial) materials")
    wo = chosen["name"]
    log(f"work order {wo} ({chosen['production_item']}, qty {chosen['qty']}), {len(chosen['required_items'])} materials")
    rows = []
    for it in chosen["required_items"]:
        per_unit = float(it["required_qty"]) / float(chosen["qty"])
        rows.append({"item_code": it["item_code"], "qty": round(per_unit * 2 + 1, 3),
                     "t_warehouse": it.get("source_warehouse") or chosen.get("source_warehouse") or "P1 Stores - VPT",
                     "basic_rate": 10})
    se = sim_api("POST", "/api/resource/Stock Entry", {"doctype": "Stock Entry", "stock_entry_type": "Material Receipt",
                                                      "purpose": "Material Receipt", "company": company, "docstatus": 1,
                                                      "remarks": "erpsim Phase 2 isolation proof", "items": rows})["data"]
    log(f"submitted Stock Entry {se['name']} (Material Receipt, docstatus {se['docstatus']}, {len(rows)} rows)")
    r1 = sim_api("POST", "/api/method/mes_work_order_action", {"work_order": wo, "action": "issue", "qty": 1})
    log(f"mes_work_order_action issue 1: {json.dumps(r1.get('message'))[:400]}")
    r2 = sim_api("POST", "/api/method/mes_work_order_action", {"work_order": wo, "action": "stop"})
    log(f"mes_work_order_action stop: {json.dumps(r2.get('message'))[:300]}")
    after = sim_api("GET", f"/api/resource/Work Order/{q(wo)}")["data"]
    result = {"work_order": wo, "stock_entry": se["name"], "issue": r1.get("message"), "stop": r2.get("message"),
              "wo_status_after": after["status"], "material_transferred": after.get("material_transferred_for_manufacturing")}
    save_json(EVIDENCE_DIR / f"smoke-{dt.datetime.now():%Y%m%d-%H%M%S}.json", result)
    log(f"work order now {after['status']}, transferred {after.get('material_transferred_for_manufacturing')}")


def cmd_guard_test(args) -> None:
    """Show that every guard refuses a target pointing at the live project / DB / site / port."""
    names = subprocess.run(["docker", "ps", "-a", "--format", "{{.Names}}"], capture_output=True, text=True).stdout.split()
    other = next(n for n in names if not n.startswith("erpsim") and not any(d in n for d in DENY_SUBSTRINGS))
    attempts = [
        ("volume comp_demo_db_data", lambda: guard_volume("comp_demo_db_data")),
        ("volume comp_demo_bench_sites", lambda: guard_volume("comp_demo_bench_sites")),
        ("volume without erpsim_ prefix (appsmith-stacks)", lambda: guard_volume("appsmith-stacks")),
        ("container comp_demo-db-1", lambda: guard_container("comp_demo-db-1")),
        ("container comp_demo-bench-1", lambda: guard_container("comp_demo-bench-1")),
        (f"container {other} (another project, not denylisted)", lambda: guard_container(other)),
        ("live DB name", lambda: deny_check(LIVE_DB)),
        ("live site name", lambda: deny_check(LIVE_SITE)),
        ("live port", lambda: deny_check("localhost:8000")),
        ("docker command on the live DB", lambda: run(["docker", "exec", "comp_demo-db-1", "true"])),
        ("compose on another project", lambda: run(["docker", "compose", "-p", "comp_demo", "ps"])),
        ("copy baseline over a live volume", lambda: copy_volume("erpsim_db_baseline", "comp_demo_db_data")),
        ("wipe a volume with no sentinel (erpsim_bench_logs)", lambda: guard_volume("erpsim_bench_logs")),
        ("erpsim_-named volume without the erpsim project label", lambda: guard_volume(DECOY_UNLABELLED)),
        ("labelled sim volume whose site_config points at the live DB", lambda: guard_sites_volume(DECOY_LIVE_CFG)),
    ]
    # Decoys that pass the name denylist, so the deeper checks (label, site_config/db_name) are exercised.
    run(["docker", "volume", "create", DECOY_UNLABELLED])
    run(["docker", "volume", "create", "--label", f"com.docker.compose.project={PROJECT}", DECOY_LIVE_CFG])
    bad_cfg = json.dumps({"db_name": "_" + "3b87344c91a8f6dd", "simulation_environment": 1})
    run(["docker", "run", "--rm", "-i", "-v", f"{DECOY_LIVE_CFG}:/v", HELPER_IMAGE, "sh", "-c",
         f"mkdir -p /v/{SITE} && touch /v/{SENTINEL} && cat > /v/{SITE}/site_config.json"], input=bad_cfg.encode())
    results = []
    try:
        for label, fn in attempts:
            try:
                fn()
                results.append((label, "NOT REFUSED"))
            except GuardError as e:
                results.append((label, str(e)))
    finally:
        for v in (DECOY_UNLABELLED, DECOY_LIVE_CFG):
            subprocess.run(["docker", "volume", "rm", v], capture_output=True)
    ok = all(r != "NOT REFUSED" for _, r in results)
    for label, r in results:
        print(f"- {label}: {r}")
    save_json(EVIDENCE_DIR / f"guard-test-{dt.datetime.now():%Y%m%d-%H%M%S}.json",
              {"all_refused": ok, "results": results})
    if not ok:
        raise SystemExit(2)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init", help="create ERPSIM_HOME folders and generate secrets").set_defaults(fn=cmd_init)
    sub.add_parser("build-context", help="copy app code read-only from the live bench + host repos").set_defaults(fn=cmd_build_context)
    sub.add_parser("build", help="docker build erpsim-bench:v16").set_defaults(fn=cmd_build)
    sub.add_parser("dump-live", help="read-only streamed dump + files tar of the live site").set_defaults(fn=cmd_dump_live)
    s = sub.add_parser("init-site", help="first-time load of a live dump into the sim")
    s.add_argument("--dump"); s.add_argument("--force", action="store_true"); s.set_defaults(fn=cmd_init_site)
    sub.add_parser("sanitise", help="uninstall non-manufacturing apps, sim API user, marker, MES scripts").set_defaults(fn=cmd_sanitise)
    sub.add_parser("snapshot", help="save the current sim as the baseline (SQL, files, volumes)").set_defaults(fn=cmd_snapshot)
    s = sub.add_parser("reset", help="restore the baseline and verify its fingerprint")
    s.add_argument("--method", choices=["volume", "restore"], default="volume"); s.set_defaults(fn=cmd_reset)
    s = sub.add_parser("up"); s.add_argument("--no-wait", action="store_true"); s.set_defaults(fn=cmd_up)
    sub.add_parser("down").set_defaults(fn=cmd_down)
    sub.add_parser("status").set_defaults(fn=cmd_status)
    s = sub.add_parser("fingerprint")
    s.add_argument("--target", choices=["live", "sim"], default="sim"); s.add_argument("--out")
    s.add_argument("--compare"); s.set_defaults(fn=cmd_fingerprint)
    sub.add_parser("guard-test", help="prove the guards refuse live targets").set_defaults(fn=cmd_guard_test)
    sub.add_parser("smoke", help="submit a Stock Entry + MES work order actions on the SIM (dirties it)").set_defaults(fn=cmd_smoke)
    sub.add_parser("mes-init", help="write the sim MES settings file (once)").set_defaults(fn=cmd_mes_init)
    sub.add_parser("mes-up", help="start the sim MES AppSmith on 8082").set_defaults(fn=cmd_mes_up)
    sub.add_parser("mes-check", help="mesbox check against the sim (read-only)").set_defaults(fn=cmd_mes_check)
    sub.add_parser("mes-setup", help="mesbox setup against the sim, then verify").set_defaults(fn=cmd_mes_setup)
    sub.add_parser("mes-accounts", help="one login for sim ERPNext and the sim MES (admin + sample users)").set_defaults(fn=cmd_mes_accounts)
    sub.add_parser("mes-verify", help="read-only: sim MES points at 8010, nothing at 8000").set_defaults(fn=cmd_mes_verify)
    sub.add_parser("mes-status").set_defaults(fn=cmd_mes_status)
    sub.add_parser("mes-down", help="stop the sim MES (volumes kept)").set_defaults(fn=cmd_mes_down)
    s = sub.add_parser("mes-web-setup", help="web MES on the sim ERPNext (/mes, no AppSmith): install, then verify")
    s.add_argument("--no-browser", action="store_true"); s.set_defaults(fn=cmd_mes_web_setup)
    s = sub.add_parser("mes-web-verify", help="read-only: web MES pages, no secrets, calls act for the signed-in user")
    s.add_argument("--no-browser", action="store_true"); s.set_defaults(fn=cmd_mes_web_verify)
    sub.add_parser("ensure-sim", help="what every reset re-checks: the sim API user's role and the web MES on the site "
                                      "(installs it when missing); idempotent").set_defaults(fn=cmd_ensure_sim)
    sub.add_parser("runner-up", help="start the generator runner service (Phase 12)").set_defaults(fn=cmd_runner_up)
    sub.add_parser("runner-down", help="stop the generator runner service").set_defaults(fn=cmd_runner_down)
    s = sub.add_parser("runner-status", help="runner container state and its last log lines")
    s.add_argument("--lines", type=int, default=30); s.set_defaults(fn=cmd_runner_status)
    args = p.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
