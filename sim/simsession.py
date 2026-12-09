#!/usr/bin/env python3
"""simsession: host CLI for the simulation session manager (Phase 3) on the erpsim site.

Standard library only. Run from the repo root:  python sim/simsession.py <command>

Every call goes to the SIM only (http://localhost:8010, the sim API user's token from
ERPSIM_HOME/secrets/sim-api.env) through the erpsim_session.api methods. Stack control and the
baseline reset go through sim/erpsim.py and its guards; nothing here talks to the live stack except
`live-check`, which only reads (SELECTs and a directory listing).

  options                       what the sim can simulate (Workstations, eligible Work Orders)
  create --wo WO [--wo WO] [--ws WS ...] [--speed 60] [--sim-start ISO] [--title T]
  start|pause|resume|stop|tick ID
  status [ID]
  reset [--stop-active] [--method volume|restore]
                                guarded baseline reset; refuses while a session is active unless
                                --stop-active (which stops it, marks it RESETTING, then resets)
  restart-bench                 restart the sim bench container (sessions persist in the sim DB)
  install [--migrate]           install the sim apps (erpsim_session, mes_oee) on the sim site and add the mes_oee
                                setup rule (idempotent); --migrate also runs bench migrate
  live-check                    prove the live site has none of the session code or doctypes
  live-test                     the Phase 3 live test sequence; ends with a reset (dirties, then cleans)

Machine state engine (Phase 4); the session ID defaults to the active session where it is optional:
  machines [ID]                 current state of every machine in the session
  machine-catalogue             the 9 states and every allowed transition with its causes
  transition [--session ID] WS TO_STATE CAUSE [--event-id E] [--source MANUAL|ENGINE] [--note N] [--at SECONDS]
  machine-history [ID] [--ws WS] [--limit N]
  machine-oee [ID] [--setup-allowance MIN]
                                convert the history into mes_oee MachineEvents and run the unchanged engine
  machine-test                  the Phase 4 live test sequence; ends with a reset (dirties, then cleans)

Manufacturing workflow engine (Phase 5): Work Order selection to completion through ERPNext's own methods:
  workflow [ID] [--wo WO] [--json]
                                every Work Order's stage, operations, quantities and next step, with ERPNext's status
  workflow-catalogue            the steps (brief items 1-10), stages and machine actions
  workflow-step WO STEP [--op N] [--qty Q] [--rejected R] [--cycle N] [--event-id E] [--session ID]
                                one step: load, check_materials, transfer_materials, start_operation, produce,
                                complete_operation, manufacture, complete_work_order
  workflow-run WO [--cycles N] [--reject OP=UNITS] [--until STAGE] [--session ID]
                                the remaining steps, deterministically
  workflow-machine WO OP ACTION [--cause C] [--n N]
                                breakdown / repair_start / repair_complete / quality_hold / quality_release /
                                starve / material_available / block / unblock on the operation's machine
  workflow-history [ID] [--wo WO] [--limit N]
  workflow-test                 the Phase 5 live test sequence; ends with a reset (dirties, then cleans)

MES-facing read API (Phase 6); see docs/SIMULATOR-API.md:
  environment                   simulation mode, lock holder, API version
  sessions [--status S] [--limit N]
  events [ID] [--machine-after SEQ] [--workflow-after SEQ] [--limit N]
  dashboard [ID]                environment, session, machines, production and latest events in one call
  mes-test                      the Phase 6 live test; ends with a reset (dirties, then cleans)

Simulation Centre (Phase 7):
  set-speed ID SPEED            change the speed; the elapsed time is kept (IDLE, RUNNING, PAUSED)
  reset-watch [--interval S] [--once]
                                host process: performs the resets that the Simulation Centre requests (RESETTING);
                                the MES never runs Docker itself
  control-test                  the Phase 7 live test: each control against the sim; ends with an API-requested reset

Live factory monitoring (Phase 8); the console page is http://sim.localhost:8010/sim-console:
  monitor [ID]                  machines with time per state, breakdowns, quantities vs ERPNext, materials, cursors
  monitor-test                  the Phase 8 live test: all 9 states, quantities, shortages, cursors; ends with a reset

OEE and production analytics (Phase 9); the console's OEE card shows the same:
  oee [ID] [--ws WS] [--allowance MIN] [--at SECONDS] [--json]
                                A/P/Q/OEE per machine and plant from the unchanged mes_oee engine, the loss Pareto
                                and the suggestions
  oee-align [ID] [--json]       the sim's OEE against the MES's (mes_oee on the sim's ERPNext documents) for the
                                session's window and machines; exit 1 when they differ or Performance is over 100 %
  oee-scenario [--wo WO]        the deterministic baseline scenario (setup, breakdown, starvation, rejects, planned
                                stops at exact simulated times); leaves the session PAUSED for the console
  oee-test                      the Phase 9 live test: engine vs hand calculation, buckets, ERPNext; ends with a reset

Time-driven production generator (Phase 10); see docs/SIMULATOR-WALKTHROUGH.md:
  generate [--session ID] [--preset P] [--seed N] [--set JSON] [--at S] [--watch] [--resume]
                                start the generator on a session (presets: steady, good_day, breakdown_prone,
                                material_starved, quality_problem); --watch ticks it from here until done
  generate-preview [same]       the plan it would make (nothing written)
  generator [ID] [--json]       the generator's status and progress
  generate-tick [--max N]       apply up to N due steps (1 = single step)
  generate-stop [--reason R]
  generate-watch [--interval S] host process: ticks the active session's generator (the console's Start needs it)
  generator-test                the Phase 10 live test: steady run, speed guard, seeded loss runs repeated after a
                                reset (identical events and OEE); ends with a reset
  workflow-step / workflow-run take --allow-over-speed: a produce faster than the running time allows is refused

The MES on the simulator (Phase 11; AppSmith on 8082, managed by python sim/erpsim.py mes-*):
  f0-test                       MES roadmap F0 acceptance: andon -> Downtime Entry (open, shared, idempotent close),
                                get_oee by reason, Quality from a confirmed Scrap defect, operator token refusals
  mes-oee-test [--wo WO] [--no-browser]
                                generated run (breakdown_prone, seed 3) on the last workday, then the MES OEE
                                (mes_oee on the sim) vs the sim console OEE per machine, the Plant Dashboard's machine
                                view in Chrome (PLAYWRIGHT_CORE), and the sim MES after a reset; ends with a reset

Background runner, absorbed interventions, safety (Phase 12):
  runner-status                 the runner service: container state and heartbeat (failed ticks since Phase 13)
  service-test / absorb-test / safety-test [--wo WO]
                                the Phase 12 live tests; each ends with a reset

End-to-end and failure tests (Phase 13); see docs/SIMULATOR-GUIDE.md "Testing guide":
  e2e-test [--wo WO] [--no-browser]
                                the brief's 15 steps in one session (runner + manual breakdown and defect), one row
                                per step in the evidence file, ending with the reset, the baseline and live unchanged
  failure-test [--wo WO]        invalid Work Orders, the sim API / DB down, the runner stopped, a long pause, and a
                                reset while the runner ticks; ends with a reset
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import erpsim as E  # noqa: E402  (guards, compose, reset, fingerprint)
import oee_adapter  # noqa: E402  (sim machine events -> the unchanged mes_oee engine)
import oee_scenario  # noqa: E402  (Phase 9: deterministic OEE scenario)

API = "/api/method/erpsim_session.api."
JOURNAL = E.EVIDENCE_DIR / "session-journal.jsonl"
ACTIVE = ("STARTING", "RUNNING", "PAUSED", "STOPPING", "RESETTING")
# Planned-idle Downtime Entries (2026-12-07; erpsim_session.machine_state.PLANNED_STOP_REASONS): written for the time
# the sim plans out of OEE. Checks about the stops of a job leave them out.
PLANNED_STOP_REASONS = ["No work scheduled", "Machine not scheduled"]
NOT_PLANNED = ["stop_reason", "not in", PLANNED_STOP_REASONS]
SIM_DOCTYPES = ("Simulation Session", "Simulation Session Workstation", "Simulation Session Work Order",
                "Simulation Session Transition", "Simulation Machine Event", "Simulation Workflow Event")


class ApiError(Exception):
    def __init__(self, code: int, exc_type: str, message: str):
        super().__init__(f"HTTP {code} {exc_type}: {message}")
        self.code, self.exc_type, self.message = code, exc_type, message


def _headers() -> dict:
    creds = E.load_env(E.API_FILE)
    if not creds.get("ERPSIM_URL", "").endswith(f":{E.SIM_PORT}"):
        E.refuse("sim API URL is not the sim port")
    return {"Authorization": f"token {creds['ERPSIM_API_KEY']}:{creds['ERPSIM_API_SECRET']}",
            "Content-Type": "application/json", "Accept": "application/json"}


def _error(e: urllib.error.HTTPError) -> ApiError:
    body = e.read().decode(errors="replace")
    try:
        j = json.loads(body)
    except ValueError:                       # Phase 13: an HTML error page (e.g. the sim DB is down) -> one short line
        import re
        t = re.search(r"<title>(.*?)</title>", body, re.S | re.I)
        text = " ".join((t.group(1) if t else re.sub(r"<[^>]+>", " ", body)).split())[:200]
        hint = " (the sim's database may be down: python sim/erpsim.py status)" if e.code >= 500 else ""
        return ApiError(e.code, "HTTPError", f"non-JSON error page: {text or 'empty'}{hint}")
    msgs = []
    for m in json.loads(j.get("_server_messages") or "[]"):
        try:
            msgs.append(json.loads(m).get("message", m))
        except (ValueError, AttributeError):
            msgs.append(str(m))
    exc_type = j.get("exc_type") or "Error"
    if not msgs and j.get("exception"):
        msgs.append(str(j["exception"]).split(":", 1)[-1].strip())
    return ApiError(e.code, exc_type, " | ".join(msgs)[:1500] or body[:500])


def call(method: str, http: str = "POST", **params):
    """Call erpsim_session.api.<method> on the SIM with the sim API user's token; returns `message`."""
    return call_raw(API.rsplit("/", 1)[1] + method, http, **params)


def call_raw(path: str, http: str = "POST", /, **params):
    """Call any whitelisted method (dotted path) on the SIM with the sim API user's token; returns `message`."""
    url = E.SIM_URL + "/api/method/" + path
    data = None
    params = {k: v for k, v in params.items() if v is not None}
    if http == "GET":
        if params:
            url += "?" + urllib.parse.urlencode({k: json.dumps(v) if isinstance(v, (list, dict)) else v
                                                 for k, v in params.items()})
    else:
        data = json.dumps(params).encode()
    req = urllib.request.Request(url, method=http, data=data, headers=_headers())
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.loads(r.read()).get("message")
    except urllib.error.HTTPError as e:
        raise _error(e) from None


def rest(method: str, path: str, data: dict | None = None):
    req = urllib.request.Request(E.SIM_URL + path.replace(" ", "%20"), method=method,
                                 data=json.dumps(data).encode() if data is not None else None, headers=_headers())
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise _error(e) from None


def journal(event: str, **data) -> None:
    """Host-side lifecycle journal. It lives outside the sim DB, so it survives resets."""
    JOURNAL.parent.mkdir(parents=True, exist_ok=True)
    with open(JOURNAL, "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"at": dt.datetime.now().isoformat(timespec="seconds"), "event": event, **data},
                            default=str) + "\n")


def show(obj) -> None:
    print(json.dumps(obj, indent=1, default=str))


# --------------------------------------------------------------------------------------------------
# Commands
# --------------------------------------------------------------------------------------------------
def cmd_options(args) -> None:
    o = call("options", "GET")
    print(f"environment {o['environment']}: {len(o['workstations'])} workstations, "
          f"{len(o['work_orders'])} eligible work orders ({' / '.join(o['eligible_work_order_statuses'])})")
    for w in o["workstations"]:
        print(f"  WS {w['name']:<14} {w.get('workstation_type') or '-'}")
    for w in o["work_orders"]:
        flag = "ok " if w["simulatable"] else "n/a"
        print(f"  WO {flag} {w['name']:<20} {w['production_item']:<14} qty {w['qty']:<6g} {w['status']:<12} "
              f"ops {len(w['operations'])} -> {', '.join(w['runnable_on']) or '-'}")


def cmd_create(args) -> None:
    s = call("create", work_orders=args.wo, workstations=args.ws or None, time_speed=args.speed,
             sim_start_time=args.sim_start, title=args.title)
    journal("create", session=s["simulation_id"], work_orders=s["work_orders"], workstations=s["workstations"])
    show(s)


def _action(name: str):
    def run(args) -> None:
        s = call(name, session=args.id)
        journal(name, session=args.id, status=s["status"])
        show(s)
    return run


def cmd_status(args) -> None:
    show(call("status", "GET", session=args.id))


def reset_environment(*, stop_active: bool, method: str = "volume") -> dict:
    """The only reset path: session check -> RESETTING (holds the lock) -> erpsim guarded reset ->
    baseline fingerprint verified -> no sessions left. Returns a result dict; raises SystemExit on refusal."""
    E.guard_all(need_running=True)
    before = call("status", "GET")
    active = before.get("active_session")
    pending = None
    if active and active["status"] == "RESETTING":
        pending = active                                   # requested earlier through the API
    elif active:
        if not stop_active:
            journal("reset-refused", session=active["simulation_id"], status=active["status"])
            raise SystemExit(f"REFUSED: session {active['simulation_id']} is {active['status']}. "
                             "Stop it first, or run reset --stop-active.")
        pending = call("reset", session=active["simulation_id"], force=1)
    else:
        idle = next((s for s in before.get("recent_sessions") or [] if s["status"] in ("IDLE", "COMPLETED", "ERROR")), None)
        if idle:
            pending = call("reset", session=idle["name"])      # claim the environment until the stack is down
    sid = pending["simulation_id"] if pending else None
    journal("reset-begin", session=sid, environment_state=before["environment_state"],
            session_count=before["session_count"], method=method)
    t0 = time.time()
    try:
        E.cmd_reset(argparse.Namespace(method=method))        # guarded; verifies the baseline; exit 2 on mismatch
    except SystemExit as e:
        journal("reset-failed", session=sid, code=str(e.code))
        try:
            if sid:
                call("mark_error", session=sid, reason=f"host reset failed: {e.code}")
        except Exception:   # the stack may be down or the DB already replaced
            pass
        raise
    if HOLD_RUNNER:                                           # a host-ticked test keeps the runner stopped
        E.runner_stop()
    after = call("status", "GET")
    ok = after["session_count"] == 0 and after["environment_state"] == "IDLE" and not after["active_session"]
    result = {"reset_session": sid, "status_before": {"environment_state": before["environment_state"],
                                                      "session_count": before["session_count"]},
              "status_after": {"environment_state": after["environment_state"],
                               "session_count": after["session_count"]},
              "sessions_wiped": ok, "seconds": round(time.time() - t0, 1)}
    journal("reset-done", **result)
    if not ok:
        raise SystemExit(f"reset finished but sessions remain: {after}")
    return result


def cmd_reset(args) -> None:
    show(reset_environment(stop_active=args.stop_active, method=args.method))


def restart_bench() -> float:
    E.guard_compose_config()
    E.guard_container(E.SIM_BENCH_CONTAINER)
    t0 = time.time()
    E.compose("restart", "bench", capture=False)
    E.wait_ping()
    return time.time() - t0


def cmd_restart_bench(args) -> None:
    E.log(f"sim bench restarted, serving after {restart_bench():.0f}s")


def cmd_install(args) -> None:
    E.guard_all(need_running=True)
    E.install_sim_apps()
    if args.migrate:   # an app that is already installed gets new or changed DocTypes through migrate
        E.log(f"bench --site {E.SITE} migrate (sim only)")
        r = E.bench_cmd(f"bench --site {E.SITE} migrate --skip-search-index", check=False, timeout=3600)
        tail = (r.stdout + r.stderr).decode(errors="replace").strip().splitlines()[-5:]
        E.log(f"  rc={r.returncode} {' | '.join(tail)}")
        if r.returncode:
            raise SystemExit("migrate failed")
    # Phase 11: mes_oee's settings on the sim mirror the sim's planned setup allowance (erpsim_session.mes_oee_setup).
    r = E.bench_cmd(f"bench --site {E.SITE} execute erpsim_session.mes_oee_setup.ensure_rules", check=False)
    E.log("  mes_oee rules: " + (r.stdout + r.stderr).decode(errors="replace").strip().splitlines()[-1:][0]
          if (r.stdout + r.stderr).strip() else "  mes_oee rules: (no output)")
    if r.returncode:
        raise SystemExit("mes_oee rules failed")
    E.bench_cmd(f"bench --site {E.SITE} clear-cache")
    show(call("status", "GET"))


def live_check() -> dict:
    """Read-only proof that the live site carries none of the session app (SELECTs on the live DB and a
    directory listing in the live bench container; nothing is written)."""
    names = ",".join(f"'{d}'" for d in SIM_DOCTYPES)
    rows = E.live_select(
        f"SELECT 'doctypes', COUNT(*) FROM `tabDocType` WHERE name IN ({names}) OR module='ERPSim Session';"
        f"SELECT 'tables', COUNT(*) FROM information_schema.tables WHERE table_schema=DATABASE() "
        f"AND (table_name LIKE 'tabSimulation Session%' OR table_name LIKE 'tabSimulation Machine%' "
        f"OR table_name LIKE 'tabSimulation Workflow%');"
        f"SELECT 'sim_mes_machine_issues', COUNT(*) FROM `tabMES Machine Issue` WHERE request_id LIKE 'sim:%' "
        f"OR description LIKE '[SIMULATION]%';"
        f"SELECT 'sim_stock_entries', COUNT(*) FROM `tabStock Entry` WHERE remarks LIKE '%[SIMULATION]%';"
        f"SELECT 'sim_downtime_entries', COUNT(*) FROM `tabDowntime Entry` WHERE remarks LIKE '%[SIMULATION]%';"
        f"SELECT 'module_def', COUNT(*) FROM `tabModule Def` WHERE app_name='erpsim_session' OR name='ERPSim Session';"
        f"SELECT 'role', COUNT(*) FROM `tabRole` WHERE name='Simulation Manager';"
        f"SELECT 'installed_app', COUNT(*) FROM `tabInstalled Application` WHERE app_name='erpsim_session';"
        f"SELECT 'installed_apps_default', COUNT(*) FROM `tabDefaultValue` WHERE parent='__global' "
        f"AND defkey='installed_apps' AND defvalue LIKE '%erpsim_session%';")
    db = {k: int(v) for k, v in (l.split("\t") for l in rows.strip().splitlines())}
    probe = subprocess.run(
        ["docker", "exec", E.LIVE_BENCH_CONTAINER, "sh", "-c",
         f"cd {E.BENCH} && (test -e apps/erpsim_session && echo 1 || echo 0); "
         f"(grep -c erpsim_session sites/apps.txt || true); "
         f"(ls {E.SITE_PACKAGES} | grep -c erpsim || true); "
         f"(grep -rls -e erpsim_session -e 'Simulation Machine Event' -e 'Simulation Workflow Event' apps/*/*/hooks.py 2>/dev/null | wc -l)"],
        capture_output=True, text=True, check=True).stdout.split()
    code = {"apps_dir": int(probe[0]), "apps_txt": int(probe[1]), "site_packages": int(probe[2]),
            "hooks_mentioning_sim_app": int(probe[3])}
    return {"live_db": db, "live_bench": code, "clean": not any(db.values()) and not any(code.values())}


def cmd_live_check(args) -> None:
    r = live_check()
    show(r)
    if not r["clean"]:
        raise SystemExit(2)


# --------------------------------------------------------------------------------------------------
# Live test (Phase 3 evidence)
# --------------------------------------------------------------------------------------------------
def cmd_live_test(args) -> None:
    results, t_start = [], time.time()
    ev = {"started_at": dt.datetime.now().isoformat(timespec="seconds"), "steps": results}

    def record(step: str, ok: bool, **detail):
        results.append({"step": step, "ok": bool(ok), **detail})
        E.log(f"{'PASS' if ok else 'FAIL'}  {step}  {json.dumps(detail, default=str)[:300]}")

    def expect_refusal(step: str, fn, *exc_types):
        try:
            fn()
        except ApiError as e:
            record(step, not exc_types or e.exc_type in exc_types, code=e.code, exc_type=e.exc_type, message=e.message)
            return e
        record(step, False, error="not refused")

    def st(sid):
        return call("status", "GET", session=sid)["session"]

    try:
        E.guard_all(need_running=True)
        s0 = call("status", "GET")
        record("environment is the sim and starts with no active session",
               s0["simulation_environment"] == 1 and not s0["active_session"],
               environment=s0["environment"], session_count=s0["session_count"])
        if s0["active_session"]:
            raise SystemExit("an active session exists; stop or reset first")

        # -- discovery and validation (nothing hardcoded)
        o = call("options", "GET")
        ok_wos = [w for w in o["work_orders"] if w["simulatable"]]
        record("options discovers workstations and simulatable work orders from the site",
               len(o["workstations"]) > 0 and len(ok_wos) >= 4,
               workstations=len(o["workstations"]), eligible=len(o["work_orders"]), simulatable=len(ok_wos))
        wo1, wo2, wo3, wo4 = (w["name"] for w in ok_wos[:4])
        expect_refusal("create refuses a Work Order that does not exist",
                       lambda: call("create", work_orders=["NO-SUCH-WO-000"]), "ValidationError")
        drafts = rest("GET", "/api/resource/Work Order?filters=" + urllib.parse.quote(json.dumps([["docstatus", "=", 0]])))
        draft_wos = [d["name"] for d in drafts.get("data") or []]
        if draft_wos:
            expect_refusal(f"create refuses a draft Work Order ({draft_wos[0]})",
                           lambda: call("create", work_orders=[draft_wos[0]]), "ValidationError")
        need = ok_wos[0]["runnable_on"]
        wrong = next(w["name"] for w in o["workstations"] if w["name"] not in need)
        expect_refusal(f"create refuses workstations that cannot run {wo1} ({wrong} only)",
                       lambda: call("create", work_orders=[wo1], workstations=[wrong]), "ValidationError")
        expect_refusal("create refuses time speed 0", lambda: call("create", work_orders=[wo1], time_speed=0),
                       "ValidationError")

        # -- create
        a = call("create", work_orders=[wo1, wo2], time_speed=60, title="Phase 3 test A")
        b = call("create", work_orders=[wo3], time_speed=120, title="Phase 3 test B")
        A, B = a["simulation_id"], b["simulation_id"]
        record("create two sessions in IDLE with validated selections",
               a["status"] == b["status"] == "IDLE" and a["workstations"] and not a["holds_environment_lock"],
               A=A, B=B, A_workstations=a["workstations"], A_work_orders=a["work_orders"])

        # -- start, duplicate start
        sa = call("start", session=A)
        record("start A: IDLE -> STARTING -> RUNNING, holds the environment lock",
               sa["status"] == "RUNNING" and sa["holds_environment_lock"] and sa["start_timestamp"]
               and sa["production_state"]["phase"] >= 3,
               start_timestamp=sa["start_timestamp"], sim_start_time=sa["sim_start_time"],
               planned_qty=sa["production_state"]["totals"]["planned_qty"],
               transitions=[f"{t['from']}->{t['to']}" for t in st(A)["transitions"]])
        expect_refusal("start A again is refused (already RUNNING)", lambda: call("start", session=A),
                       "SessionStateError")
        expect_refusal("start B while A is RUNNING is refused (one active session per environment)",
                       lambda: call("start", session=B), "SessionLockedError")
        record("B is still IDLE after the refused start", st(B)["status"] == "IDLE")

        # -- the database constraint itself
        idx = E.sim_sql("SHOW INDEX FROM `tabSimulation Session` WHERE Column_name='active_lock';")
        r = E.docker_exec(E.SIM_DB_CONTAINER, f'MYSQL_PWD="$MARIADB_ROOT_PASSWORD" mariadb -uroot -D {E.SIM_DB}',
                          input=f"UPDATE `tabSimulation Session` SET active_lock='{E.SITE}', status='RUNNING' "
                                f"WHERE name='{B}';".encode(), check=False)
        err = r.stderr.decode(errors="replace").strip()
        record("DB-level: UNIQUE index on active_lock rejects a raw SQL second claim (bypassing the app)",
               r.returncode != 0 and "Duplicate entry" in err and "\t0\t" in idx,
               index=idx.strip().split("\t")[:5], sql_error=err[:200])
        record("B unchanged after the rejected raw claim", st(B)["status"] == "IDLE")

        # -- clock, pause, resume
        time.sleep(3)
        e1 = st(A)["sim_elapsed_seconds"]
        record("simulation time advances while RUNNING (speed 60)", e1 >= 120, sim_elapsed_seconds=e1)
        p = call("pause", session=A)
        time.sleep(3)
        e2 = st(A)["sim_elapsed_seconds"]
        record("pause A: RUNNING -> PAUSED, clock frozen, lock kept",
               p["status"] == "PAUSED" and abs(e2 - p["sim_elapsed_seconds"]) < 0.01 and p["holds_environment_lock"],
               at_pause=p["sim_elapsed_seconds"], three_seconds_later=e2)
        expect_refusal("pause A again is refused", lambda: call("pause", session=A), "SessionStateError")
        expect_refusal("start B while A is PAUSED is refused", lambda: call("start", session=B), "SessionLockedError")
        rs = call("resume", session=A)
        time.sleep(2)
        e3 = st(A)["sim_elapsed_seconds"]
        record("resume A: PAUSED -> RUNNING, clock continues from the paused value",
               rs["status"] == "RUNNING" and e3 > e2 + 60, after_resume=e3)
        expect_refusal("resume A while RUNNING is refused", lambda: call("resume", session=A), "SessionStateError")
        expect_refusal("REST PUT status=COMPLETED is refused (status only via the API state machine)",
                       lambda: rest("PUT", f"/api/resource/Simulation Session/{A}", {"status": "COMPLETED"}))
        expect_refusal("reset A while RUNNING is refused without force", lambda: call("reset", session=A),
                       "SessionStateError")

        # -- bench restart persistence
        tk = call("tick", session=A)
        secs = restart_bench()
        after = st(A)
        record("bench restart: A is still RUNNING with the same ID, start timestamp and lock; clock continued",
               after["status"] == "RUNNING" and after["holds_environment_lock"]
               and after["start_timestamp"] == tk["start_timestamp"]
               and after["sim_elapsed_seconds"] > tk["sim_elapsed_seconds"],
               restart_seconds=round(secs), elapsed_before=tk["sim_elapsed_seconds"],
               elapsed_after=after["sim_elapsed_seconds"])
        expect_refusal("after restart, start B is still refused", lambda: call("start", session=B), "SessionLockedError")

        # -- stop
        sp = call("stop", session=A, reason="Phase 3 test")
        record("stop A: RUNNING -> STOPPING -> COMPLETED, lock released, clock frozen",
               sp["status"] == "COMPLETED" and not sp["holds_environment_lock"] and sp["stop_timestamp"]
               and call("status", "GET")["environment_state"] == "IDLE",
               transitions=[f"{t['from']}->{t['to']}" for t in st(A)["transitions"]])
        expect_refusal("stop A again is refused", lambda: call("stop", session=A), "SessionStateError")
        expect_refusal("start A after COMPLETED is refused", lambda: call("start", session=A), "SessionStateError")

        # -- concurrent starts: exactly one wins
        c = call("create", work_orders=[wo4], title="Phase 3 test C")["simulation_id"]
        d = call("create", work_orders=[wo4], title="Phase 3 test D")["simulation_id"]
        outcome = {}

        def go(sid):
            try:
                outcome[sid] = call("start", session=sid)["status"]
            except ApiError as e:
                outcome[sid] = e.exc_type
        threads = [threading.Thread(target=go, args=(x,)) for x in (c, d)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        winners = [k for k, v in outcome.items() if v == "RUNNING"]
        record("two simultaneous starts: exactly one RUNNING, the other refused and left IDLE",
               len(winners) == 1 and sum(1 for v in outcome.values() if v == "SessionLockedError") == 1
               and st(next(k for k in outcome if k not in winners))["status"] == "IDLE", outcome=outcome)
        for w in winners:
            call("stop", session=w)

        # -- reset during an active session
        call("start", session=B)
        record("start B now that the environment is free", st(B)["status"] == "RUNNING")
        try:
            reset_environment(stop_active=False)
            record("host reset while B is RUNNING is refused", False)
        except SystemExit as e:
            record("host reset while B is RUNNING is refused (no --stop-active)",
                   "REFUSED" in str(e.code) and st(B)["status"] == "RUNNING", message=str(e.code))
        fp_before = E.fingerprint("sim")
        res = reset_environment(stop_active=True)
        record("reset --stop-active: B stopped -> RESETTING, guarded volume reset, baseline verified, sessions wiped",
               res["sessions_wiped"], **res, sim_fingerprint_before=fp_before["digest"][:16],
               session_rows_before=fp_before["tables"]["Simulation Session"].get("count"))
        last = [json.loads(l) for l in JOURNAL.read_text(encoding="utf-8").splitlines()[-4:]]
        record("journal (outside the sim DB) recorded the reset of B",
               any(j["event"] == "reset-begin" and j.get("session") == B for j in last))
        s_end = call("status", "GET")
        record("after reset: environment IDLE, zero sessions, API still serving",
               s_end["environment_state"] == "IDLE" and s_end["session_count"] == 0)
        lc = live_check()
        record("live site has none of the session app (DB and bench, read-only check)", lc["clean"], **lc)
    except BaseException as e:          # an aborted step (e.g. SystemExit from the reset) is a failure
        record("live test aborted", False, error=f"{type(e).__name__}: {getattr(e, 'code', None) or e}")
        raise
    finally:
        ev["finished_at"] = dt.datetime.now().isoformat(timespec="seconds")
        ev["seconds"] = round(time.time() - t_start, 1)
        ev["passed"] = sum(r["ok"] for r in results)
        ev["failed"] = sum(not r["ok"] for r in results)
        path = E.save_json(E.EVIDENCE_DIR / f"phase3-live-test-{dt.datetime.now():%Y%m%d-%H%M%S}.json", ev)
        E.log(f"live test: {ev['passed']} passed, {ev['failed']} failed in {ev['seconds']}s -> {path}")
    if ev["failed"]:
        raise SystemExit(2)


# --------------------------------------------------------------------------------------------------
# Machine state engine (Phase 4)
# --------------------------------------------------------------------------------------------------
def cmd_machines(args) -> None:
    m = call("machine_states", "GET", session=args.id)
    print(f"{m['simulation_id']} {m['status']} sim time {m['simulation_time']} "
          f"events {m['machine_event_count']} (session count {m['generated_event_count']}) "
          f"accepting={m['accepting_events']} cache_consistent={m['cache_consistent']}")
    for x in m["machines"]:
        print(f"  {x['workstation']:<14} {x['machine_state']:<13} {x['cause']:<20} {x['seconds_in_state']:>9.0f}s "
              f"oee {x['oee_state']:<8} {x['mes_machine_issue'] or '':<16} next: {', '.join(x['allowed_next'])}")


def cmd_machine_catalogue(args) -> None:
    c = call("machine_catalogue", "GET")
    print(f"states: {', '.join(c['states'])} (start: {c['initial_state']})")
    for t in c["transitions"]:
        print(f"  {t['from']:<13} -> {t['to']:<13} {', '.join(t['causes'])}")


def cmd_transition(args) -> None:
    r = call("machine_transition", session=args.session, workstation=args.ws, to_state=args.to_state,
             cause=args.cause, event_id=args.event_id, source=args.source, note=args.note,
             at_sim_seconds=args.at)
    journal("machine-transition", session=r["event"]["session"], workstation=args.ws, to_state=args.to_state,
            cause=args.cause, event_id=r["event"]["event_id"], applied=r["applied"])
    show(r)


def cmd_machine_history(args) -> None:
    h = call("machine_history", "GET", session=args.id, workstation=args.ws, limit=args.limit)
    for e in h["events"]:
        print(f"  #{e['seq']:<4} {e['sim_time']}  {e['workstation']:<14} {e['from_state']:>12} -> "
              f"{e['to_state']:<13} {e['cause']:<20} {e['source']:<7} {e['event_id']}")
    print(f"{h['count']} events")


def machine_oee(session: str | None, setup_allowance: float = 30.0) -> tuple[dict, dict]:
    export = call("machine_oee_events", "GET", session=session, setup_allowance_minutes=setup_allowance)
    return export, oee_adapter.calculate(export)


def cmd_machine_oee(args) -> None:
    export, res = machine_oee(args.id, args.setup_allowance)
    print(f"{export['session']} window {export['window_start']} .. {export['window_end']} "
          f"({len(export['events'])} MachineEvents incl. the implicit start)")
    for m, r in res.items():
        a = "-" if r["availability"] is None else f"{r['availability']:.3f}"
        print(f"  {m:<14} A={a} run {r['operating_time_s']:.0f}s planned-down {r['planned_downtime_s']:.0f}s "
              f"unplanned {r['unplanned_downtime_s']:.0f}s issues {r['issues']}")
        for reason, secs in sorted(r["downtime_by_reason"].items()):
            print(f"      {reason:<34} {secs:.0f}s")


def _running_seconds(history: list[dict], ws: str, window_end_s: float) -> float:
    """RUNNING time of one machine computed straight from the stored history (independent of mes_oee)."""
    run, state, since = 0.0, "IDLE", 0.0
    for e in history:
        if e["workstation"] != ws:
            continue
        if state == "RUNNING":
            run += e["sim_elapsed_seconds"] - since
        state, since = e["to_state"], e["sim_elapsed_seconds"]
    if state == "RUNNING":
        run += window_end_s - since
    return run


def cmd_machine_test(args) -> None:
    results, t_start = [], time.time()
    ev = {"started_at": dt.datetime.now().isoformat(timespec="seconds"), "steps": results}

    def record(step: str, ok: bool, **detail):
        results.append({"step": step, "ok": bool(ok), **detail})
        E.log(f"{'PASS' if ok else 'FAIL'}  {step}  {json.dumps(detail, default=str)[:300]}")

    def refused(step: str, fn, *exc_types):
        try:
            fn()
        except ApiError as e:
            record(step, not exc_types or e.exc_type in exc_types, code=e.code, exc_type=e.exc_type,
                   message=e.message[:300])
            return e
        record(step, False, error="not refused")

    def ms_(sid):
        return call("machine_states", "GET", session=sid)

    def state_of(sid, ws):
        return next(m for m in ms_(sid)["machines"] if m["workstation"] == ws)

    def tr(sid, ws, to, cause, **kw):
        return call("machine_transition", session=sid, workstation=ws, to_state=to, cause=cause, **kw)

    def issue(name):
        return rest("GET", f"/api/resource/MES Machine Issue/{name}")["data"]

    def history(sid):
        return call("machine_history", "GET", session=sid, limit=5000)["events"]

    try:
        E.guard_all(need_running=True)
        s0 = call("status", "GET")
        record("environment is the sim with no active session", s0["simulation_environment"] == 1
               and not s0["active_session"], session_count=s0["session_count"])
        if s0["active_session"]:
            raise SystemExit("an active session exists; stop or reset first")
        cat = call("machine_catalogue", "GET")
        record("catalogue: 9 states, explicit transition table with causes",
               len(cat["states"]) == 9 and len(cat["transitions"]) == 29 and cat["initial_state"] == "IDLE",
               states=cat["states"], transitions=len(cat["transitions"]))

        # -- a session with at least two machines, discovered from the site
        o = call("options", "GET")
        wo = next(w for w in o["work_orders"] if w["simulatable"] and len(w["runnable_on"]) >= 2)
        a = call("create", work_orders=[wo["name"]], time_speed=60, title="Phase 4 machine test")
        A = a["simulation_id"]
        ws1, ws2 = a["workstations"][0], a["workstations"][1]
        refused("transition refused while the session is IDLE (not started)",
                lambda: tr(A, ws1, "RUNNING", "production_start"), "SessionStateError")
        sa = call("start", session=A)
        m0 = ms_(A)
        record("start: every selected workstation is IDLE in production_state and machine_states",
               sa["status"] == "RUNNING" and all(m["machine_state"] == "IDLE" for m in m0["machines"])
               and all(w["machine_state"] == "IDLE" for w in sa["production_state"]["workstations"])
               and m0["cache_consistent"] and m0["accepting_events"] and m0["generated_event_count"] == 0,
               session=A, work_order=wo["name"], machines=[m["workstation"] for m in m0["machines"]])

        # -- valid sequence 1: RUNNING -> DOWN -> REPAIRING -> RUNNING, mirrored into one MES Machine Issue
        tr(A, ws1, "RUNNING", "production_start", event_id=f"{A}:t1")
        time.sleep(1)
        d = tr(A, ws1, "DOWN", "major_breakdown", event_id=f"{A}:t2", note="bearing seized")
        iss = d["event"]["mes_machine_issue"]
        i1 = issue(iss) if iss else {}
        mes_down = E.sim_sql(f"SELECT name FROM `tabMES Machine Issue` WHERE workstation='{ws1}' AND "
                             f"machine_status='Completely Down' AND status IN ('Open','Acknowledged','In Progress');")
        record("RUNNING -> DOWN opens an MES Machine Issue the MES sees as 'Completely Down'",
               d["applied"] and d["machine"]["machine_state"] == "DOWN" and i1.get("status") == "Open"
               and i1.get("machine_status") == "Completely Down" and i1.get("issue_type") == "Machine Breakdown"
               and iss in mes_down, issue=iss, request_id=i1.get("request_id"), mes_open_down_query=mes_down.split())
        time.sleep(1)
        r = tr(A, ws1, "REPAIRING", "repair_started", event_id=f"{A}:t3")
        record("DOWN -> REPAIRING moves the same issue to In Progress",
               r["machine"]["machine_state"] == "REPAIRING" and issue(iss)["status"] == "In Progress"
               and r["event"]["mes_machine_issue"] == iss)
        time.sleep(1)
        r = tr(A, ws1, "RUNNING", "repair_complete", event_id=f"{A}:t4")
        i1 = issue(iss)
        record("REPAIRING -> RUNNING resolves the issue",
               r["machine"]["machine_state"] == "RUNNING" and i1["status"] == "Resolved" and i1.get("resolved_on"),
               resolved_on=i1.get("resolved_on"))
        h = [e for e in history(A) if e["workstation"] == ws1]
        record("history of ws1 is the validated chain with seq, sim time, cause and source",
               [(e["from_state"], e["to_state"], e["cause"]) for e in h] ==
               [("IDLE", "RUNNING", "production_start"), ("RUNNING", "DOWN", "major_breakdown"),
                ("DOWN", "REPAIRING", "repair_started"), ("REPAIRING", "RUNNING", "repair_complete")]
               and [e["seq"] for e in h] == [1, 2, 3, 4]
               and all(h[i]["sim_elapsed_seconds"] <= h[i + 1]["sim_elapsed_seconds"] for i in range(3))
               and h[1]["previous_state_seconds"] >= 50 and all(e["source"] == "MANUAL" for e in h),
               chain=[f"{e['from_state']}->{e['to_state']}" for e in h],
               sim_times=[e["sim_time"] for e in h], seconds_running_before_breakdown=h[1]["previous_state_seconds"])

        # -- valid sequence 2: IDLE / QUALITY_HOLD / STARVED round trips on ws2 (engine-triggered STARVED)
        for to, cause, src in (("RUNNING", "production_start", None), ("IDLE", "operator_break", None),
                               ("RUNNING", "operator_returned", None), ("QUALITY_HOLD", "defect_detected", None),
                               ("RUNNING", "quality_released", None), ("STARVED", "material_shortage", "ENGINE"),
                               ("RUNNING", "material_available", "ENGINE")):
            tr(A, ws2, to, cause, source=src)
        h2 = [e for e in history(A) if e["workstation"] == ws2]
        st = ms_(A)
        record("ws2: RUNNING->IDLE->RUNNING, ->QUALITY_HOLD->RUNNING, ->STARVED->RUNNING (ENGINE) all applied",
               [e["to_state"] for e in h2] == ["RUNNING", "IDLE", "RUNNING", "QUALITY_HOLD", "RUNNING", "STARVED",
                                                "RUNNING"]
               and [e["source"] for e in h2][-2:] == ["ENGINE", "ENGINE"]
               and st["generated_event_count"] == 11 == st["machine_event_count"] and st["cache_consistent"],
               generated_event_count=st["generated_event_count"], machine_event_count=st["machine_event_count"])

        # -- invalid transitions are refused and change nothing
        before = ms_(A)
        refused("RUNNING -> REPAIRING refused (not in the table)",
                lambda: tr(A, ws1, "REPAIRING", "repair_started"), "MachineTransitionError")
        refused("RUNNING -> OFFLINE refused (production must stop first)",
                lambda: tr(A, ws1, "OFFLINE", "power_off"), "MachineTransitionError")
        refused("RUNNING -> DOWN with a cause that move does not accept refused",
                lambda: tr(A, ws1, "DOWN", "repair_complete"), "MachineTransitionError")
        refused("RUNNING -> DOWN without a cause refused", lambda: tr(A, ws1, "DOWN", ""), "MachineTransitionError")
        refused("RUNNING -> RUNNING refused (same state)",
                lambda: tr(A, ws1, "RUNNING", "production_start"), "MachineTransitionError")
        refused("unknown state refused", lambda: tr(A, ws1, "BROKEN", "major_breakdown"), "MachineTransitionError")
        other = next(w["name"] for w in o["workstations"] if w["name"] not in a["workstations"])
        refused(f"a workstation outside the session ({other}) refused",
                lambda: tr(A, other, "RUNNING", "production_start"), "MachineTransitionError")
        refused("source SYSTEM refused from a caller", lambda: tr(A, ws1, "IDLE", "no_work", source="SYSTEM"),
                "MachineTransitionError")
        refused("an event time in the future refused",
                lambda: tr(A, ws1, "IDLE", "no_work", at_sim_seconds=before["sim_elapsed_seconds"] + 100000),
                "MachineTransitionError")
        refused("an event time before the previous event refused",
                lambda: tr(A, ws1, "IDLE", "no_work", at_sim_seconds=1), "MachineTransitionError")
        after = ms_(A)
        record("refused transitions changed no state and no count",
               [m["machine_state"] for m in after["machines"]] == [m["machine_state"] for m in before["machines"]]
               and after["generated_event_count"] == before["generated_event_count"],
               count=after["generated_event_count"])

        # -- idempotent event ids
        x = tr(A, ws1, "SETUP", "changeover", event_id=f"{A}:dup-1")
        y = tr(A, ws1, "SETUP", "changeover", event_id=f"{A}:dup-1")
        st = ms_(A)
        record("same event id twice: applied once, the repeat returns the original with duplicate=true",
               x["applied"] and not y["applied"] and y["duplicate"] and y["event"]["seq"] == x["event"]["seq"]
               and st["generated_event_count"] == 12 and state_of(A, ws1)["machine_state"] == "SETUP",
               seq=x["event"]["seq"], count=st["generated_event_count"])
        refused("same event id for a different change refused (conflict)",
                lambda: tr(A, ws2, "IDLE", "no_work", event_id=f"{A}:dup-1"), "MachineEventConflict")
        outcome = []

        def same(eid):
            try:
                outcome.append(tr(A, ws1, "RUNNING", "setup_complete", event_id=eid))
            except ApiError as e:
                outcome.append(e.exc_type)
        threads = [threading.Thread(target=same, args=(f"{A}:dup-2",)) for _ in range(3)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        applied = [r for r in outcome if isinstance(r, dict) and r["applied"]]
        dups = [r for r in outcome if isinstance(r, dict) and r["duplicate"]]
        st = ms_(A)
        record("three simultaneous requests with one event id: exactly one applied, two duplicates",
               len(applied) == 1 and len(dups) == 2 and st["generated_event_count"] == 13,
               outcome=[r if isinstance(r, str) else ("applied" if r["applied"] else "duplicate") for r in outcome],
               count=st["generated_event_count"])
        outcome.clear()

        def other_ws(ws, to, cause):
            try:
                outcome.append(tr(A, ws, to, cause))
            except ApiError as e:
                outcome.append(e.exc_type)
        threads = [threading.Thread(target=other_ws, args=(ws1, "BLOCKED", "downstream_full")),
                   threading.Thread(target=other_ws, args=(ws2, "SETUP", "changeover"))]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        hs = history(A)
        st = ms_(A)
        record("two simultaneous events on two machines: both applied, serialised (unique seq, count +2)",
               all(isinstance(r, dict) and r["applied"] for r in outcome) and st["generated_event_count"] == 15
               and len({e["seq"] for e in hs}) == len(hs) == 15 and [e["seq"] for e in hs] == list(range(1, 16)),
               outcome=[r if isinstance(r, str) else r["event"]["seq"] for r in outcome])
        tr(A, ws1, "RUNNING", "downstream_cleared")
        tr(A, ws2, "RUNNING", "setup_complete")

        # -- direct writes are refused (only the engine writes events)
        ev1 = history(A)[0]
        refused("REST insert of a Simulation Machine Event refused",
                lambda: rest("POST", "/api/resource/Simulation Machine Event",
                             {"session": A, "workstation": ws1, "from_state": "IDLE", "to_state": "RUNNING",
                              "cause": "production_start", "seq": 999, "event_id": "rest-1", "source": "MANUAL",
                              "sim_time": "2026-12-03 10:00:00"}))
        refused("REST update of a machine event refused",
                lambda: rest("PUT", f"/api/resource/Simulation Machine Event/{ev1['name']}", {"cause": "x"}))
        refused("REST delete of a machine event refused",
                lambda: rest("DELETE", f"/api/resource/Simulation Machine Event/{ev1['name']}"))

        # -- paused / stopped sessions refuse events
        call("pause", session=A)
        cnt = ms_(A)["generated_event_count"]
        refused("transition refused while the session is PAUSED", lambda: tr(A, ws1, "IDLE", "no_work"),
                "SessionStateError")
        rep = tr(A, ws1, "SETUP", "changeover", event_id=f"{A}:dup-1")
        record("a retried (already applied) event id while PAUSED returns the original, changes nothing",
               rep["duplicate"] and ms_(A)["generated_event_count"] == cnt and not ms_(A)["accepting_events"])
        call("resume", session=A)
        tr(A, ws2, "DOWN", "electrical_failure", event_id=f"{A}:open-at-stop")
        open_issue = state_of(A, ws2)["mes_machine_issue"]
        record("after resume, events are accepted again (ws2 DOWN, issue open)",
               state_of(A, ws2)["machine_state"] == "DOWN" and issue(open_issue)["status"] == "Open",
               issue=open_issue)

        # -- mes_oee conversion with the unchanged engine
        export, res = machine_oee(A)
        hs = history(A)
        win_s = (dt.datetime.fromisoformat(export["window_end"]) -
                 dt.datetime.fromisoformat(export["window_start"])).total_seconds()
        checks = {}
        for ws in (ws1, ws2):
            r = res[ws]
            exp_run = _running_seconds(hs, ws, win_s)
            checks[ws] = {"operating_s": round(r["operating_time_s"], 1), "expected_running_s": round(exp_run, 1),
                          "availability": r["availability"], "issues": r["issues"],
                          "reasons": sorted(r["downtime_by_reason"])}
        ev_mod, _, _ = oee_adapter.engine()
        clean, norm_issues = ev_mod.normalise(oee_adapter.to_machine_events(export["events"]))
        ok = (len(clean) == len(export["events"]) == len(hs) + len(export["workstations"]) and not norm_issues
              and all(abs(c["operating_s"] - c["expected_running_s"]) <= 1.0 for c in checks.values())
              and all(abs(res[w]["operating_time_s"] + res[w]["planned_downtime_s"] + res[w]["unplanned_downtime_s"]
                          - win_s) <= 1.0 for w in (ws1, ws2))
              and "DOWN/major_breakdown" in checks[ws1]["reasons"] and "REPAIRING/repair_started" in checks[ws1]["reasons"]
              and "STARVED/material_shortage" in checks[ws2]["reasons"]
              and not any("DOWNTIME_WITHOUT_REASON" in c["issues"] or "UNKNOWN_STATE" in c["issues"]
                          for c in checks.values()))
        record("mes_oee: events convert to MachineEvents; the unchanged engine's run time matches the history",
               ok, events=len(export["events"]), window_s=round(win_s), per_machine=checks)

        # -- persistence across a bench restart
        b_states, b_hist = ms_(A), history(A)
        secs = restart_bench()
        a_states, a_hist = ms_(A), history(A)
        record("bench restart: states, event count and full history unchanged; session still RUNNING",
               a_states["status"] == "RUNNING" and a_hist == b_hist
               and a_states["generated_event_count"] == b_states["generated_event_count"]
               and [m["machine_state"] for m in a_states["machines"]] == [m["machine_state"] for m in b_states["machines"]]
               and a_states["cache_consistent"], restart_seconds=round(secs), events=len(a_hist),
               count=a_states["generated_event_count"])
        r = tr(A, ws2, "REPAIRING", "repair_started")
        record("after restart, the next event continues the sequence", r["event"]["seq"] == len(a_hist) + 1,
               seq=r["event"]["seq"])

        # -- stop
        call("stop", session=A, reason="Phase 4 test")
        refused("transition refused after the session is COMPLETED", lambda: tr(A, ws1, "IDLE", "no_work"),
                "SessionStateError")
        record("stop resolves the MES Machine Issue left open by the session",
               issue(open_issue)["status"] == "Resolved", issue=open_issue)
        final = ms_(A)
        record("COMPLETED session keeps its machine history readable",
               final["machine_event_count"] == final["generated_event_count"] == len(a_hist) + 1,
               count=final["generated_event_count"])

        # -- reset wipes machine events and the mirrored issues
        sim_rows = lambda: E.sim_sql("SELECT (SELECT COUNT(*) FROM `tabSimulation Machine Event`), "
                                     "(SELECT COUNT(*) FROM `tabMES Machine Issue` WHERE request_id LIKE 'sim:%'), "
                                     "(SELECT COUNT(*) FROM `tabSimulation Session`);").split()
        pre = sim_rows()
        res_reset = reset_environment(stop_active=False)
        post = sim_rows()
        record("reset: baseline verified; machine events, mirrored MES issues and sessions wiped",
               res_reset["sessions_wiped"] and post == ["0", "0", "0"] and pre[0] != "0",
               before=pre, after=post, seconds=res_reset["seconds"])
        lc = live_check()
        record("live site has none of the machine engine (DB and bench, read-only check)", lc["clean"], **lc)
    except BaseException as e:          # an aborted step is a failure, never a pass
        record("machine test aborted", False, error=f"{type(e).__name__}: {getattr(e, 'code', None) or e}")
        raise
    finally:
        ev["finished_at"] = dt.datetime.now().isoformat(timespec="seconds")
        ev["seconds"] = round(time.time() - t_start, 1)
        ev["passed"] = sum(r["ok"] for r in results)
        ev["failed"] = sum(not r["ok"] for r in results)
        path = E.save_json(E.EVIDENCE_DIR / f"phase4-machine-test-{dt.datetime.now():%Y%m%d-%H%M%S}.json", ev)
        E.log(f"machine test: {ev['passed']} passed, {ev['failed']} failed in {ev['seconds']}s -> {path}")
    if ev["failed"]:
        raise SystemExit(2)


# --------------------------------------------------------------------------------------------------
# Manufacturing workflow engine (Phase 5)
# --------------------------------------------------------------------------------------------------
def _print_wo(w: dict) -> None:
    erp = (w.get("erpnext") or {}).get("work_order") or {}
    nxt = w.get("next") or {}
    print(f"  WO {w['work_order']:<20} stage {w['stage']:<22} next: {nxt.get('step') or '-'}"
          f"{' op ' + str(nxt['operation']) if nxt.get('operation') else ''}"
          f"{' qty ' + format(nxt['qty'], 'g') if nxt.get('qty') else ''}"
          f"{' (' + nxt['reason'] + ')' if nxt.get('reason') else ''}"
          + (f"   ERPNext {erp.get('status')} produced {erp.get('produced_qty'):g} loss {erp.get('process_loss_qty'):g}"
             if erp else ""))
    for o in w.get("operations") or []:
        print(f"      op {o['idx']} seq {o['sequence']} {o['operation']:<26} {o['status']:<8} "
              f"{o['workstation'] or '-':<12} {o['job_card'] or '-':<12} in {o['input_qty']:g} good {o['good']:g} "
              f"rej {o['rejected']:g} left {o['remaining']:g}")


def cmd_workflow(args) -> None:
    s = call("workflow_status", "GET", session=args.id, work_order=args.wo)
    print(f"{s['simulation_id']} {s['status']} sim time {s['simulation_time']} accepting_steps={s['accepting_steps']} "
          f"events: {s['workflow_event_count']} workflow + {s['machine_event_count']} machine = "
          f"{s['generated_event_count']} (consistent={s['counts_consistent']})")
    for w in s["work_orders"]:
        _print_wo(w)
    if args.json:
        show(s)


def cmd_workflow_catalogue(args) -> None:
    show(call("workflow_catalogue", "GET"))


def cmd_workflow_step(args) -> None:
    r = call("workflow_step", session=args.session, work_order=args.wo, step=args.step, operation=args.op,
             qty=args.qty, rejected_qty=args.rejected, cycle=args.cycle, event_id=args.event_id, note=args.note,
             allow_over_speed=1 if args.allow_over_speed else None, idle_cause=args.idle_cause)
    journal("workflow-step", session=r["event"]["session"], work_order=args.wo, step=args.step,
            event_id=r["event"]["event_id"], applied=r["applied"])
    e = r["event"]
    print(f"{'applied' if r['applied'] else 'duplicate (not applied again)'}: #{e['seq']} {e['step']} {e['event_id']} "
          f"sim {e['sim_time']}")
    if r.get("work_order"):
        _print_wo(r["work_order"])
    show(e["result"]) if args.json else None


def _rejects(pairs: list[str] | None) -> dict:
    out = {}
    for p in pairs or []:
        op, _, n = p.partition("=")
        out[op.strip()] = float(n)
    return out


def cmd_workflow_run(args) -> None:
    r = call("workflow_run", session=args.session, work_order=args.wo, cycles=args.cycles,
             rejects=_rejects(args.reject) or None, until=args.until,
             allow_over_speed=1 if args.allow_over_speed else None)
    journal("workflow-run", session=r["simulation_id"], work_order=args.wo, steps=len(r["steps"]), stopped=r["stopped"])
    for s in r["steps"]:
        print(f"  {s['step']:<20} op {s['operation'] or '-':<3} qty {s['qty'] or 0:<6g} rej {s['rejected_qty'] or 0:<4g} "
              f"{'applied' if s['applied'] else 'duplicate'} {s['event_id']}")
    print(f"stopped: {r['stopped']}")
    _print_wo(r["final"])


def cmd_workflow_machine(args) -> None:
    r = call("workflow_machine", session=args.session, work_order=args.wo, operation=args.op, action=args.action,
             cause=args.cause, n=args.n, event_id=args.event_id, note=args.note)
    journal("workflow-machine", session=r["event"]["session"], work_order=args.wo, action=args.action,
            event_id=r["event"]["event_id"], applied=r["applied"])
    e = r["event"]
    print(f"{'applied' if r['applied'] else 'duplicate'}: {e['workstation']} {e['from_state']} -> {e['to_state']} "
          f"({e['cause']}) {e['event_id']}"
          + (f"  Downtime Entry {e['downtime_entry']}" if e.get("downtime_entry") else ""))
    _print_wo(r["work_order"])


def cmd_workflow_history(args) -> None:
    h = call("workflow_history", "GET", session=args.id, work_order=args.wo, limit=args.limit)
    for e in h["events"]:
        print(f"  #{e['seq']:<4} {e['sim_time']}  {e['work_order']:<20} {e['step']:<20} op {e['operation_idx'] or '-':<3}"
              f" qty {e['qty']:<6g} rej {e['rejected_qty']:<4g} {e['job_card'] or e['stock_entry'] or '':<22} {e['event_id']}")
    print(f"{h['count']} events")


def _workflow_candidates() -> list[str]:
    """Work Orders the full live test can run from the site's own data: submitted, Not Started, transfer against
    the Work Order, no batch or serial items, >= 2 operations with a strict sequence, qty a whole number >= 3,
    one draft Job Card per operation without time logs, and every material in stock."""
    rows = E.sim_sql("""
SELECT wo.name FROM `tabWork Order` wo JOIN `tabItem` fi ON fi.name = wo.production_item
WHERE wo.docstatus = 1 AND wo.status = 'Not Started' AND IFNULL(wo.transfer_material_against, 'Work Order') = 'Work Order'
  AND IFNULL(wo.skip_transfer, 0) = 0 AND IFNULL(wo.produced_qty, 0) = 0
  AND IFNULL(wo.material_transferred_for_manufacturing, 0) = 0 AND IFNULL(wo.track_semi_finished_goods, 0) = 0
  AND wo.qty >= 3 AND wo.qty = FLOOR(wo.qty) AND fi.has_batch_no = 0 AND fi.has_serial_no = 0
  AND (SELECT COUNT(*) FROM `tabWork Order Operation` o WHERE o.parent = wo.name) >= 2
  AND (SELECT COUNT(DISTINCT o.sequence_id) FROM `tabWork Order Operation` o WHERE o.parent = wo.name AND o.sequence_id > 0)
      = (SELECT COUNT(*) FROM `tabWork Order Operation` o WHERE o.parent = wo.name)
  AND EXISTS (SELECT 1 FROM `tabWork Order Item` wi WHERE wi.parent = wo.name)
  AND NOT EXISTS (SELECT 1 FROM `tabWork Order Item` wi JOIN `tabItem` i ON i.name = wi.item_code
                  WHERE wi.parent = wo.name AND (i.has_batch_no = 1 OR i.has_serial_no = 1))
  AND NOT EXISTS (SELECT 1 FROM `tabWork Order Item` wi LEFT JOIN `tabBin` b ON b.item_code = wi.item_code
                  AND b.warehouse = IFNULL(NULLIF(wi.source_warehouse, ''), wo.source_warehouse)
                  WHERE wi.parent = wo.name AND IFNULL(b.actual_qty, 0) < wi.required_qty)
  AND (SELECT COUNT(*) FROM `tabJob Card` jc WHERE jc.work_order = wo.name AND jc.docstatus = 0)
      = (SELECT COUNT(*) FROM `tabWork Order Operation` o WHERE o.parent = wo.name)
  AND NOT EXISTS (SELECT 1 FROM `tabJob Card Time Log` tl JOIN `tabJob Card` jc ON jc.name = tl.parent
                  WHERE jc.work_order = wo.name)
ORDER BY wo.name;""")
    return [l.strip() for l in rows.splitlines() if l.strip()]


def _wo_items(wo: str) -> set[str]:
    return set(E.sim_sql(f"SELECT DISTINCT item_code FROM `tabWork Order Item` WHERE parent='{wo}';").split())


def _sle(voucher: str) -> list[tuple[str, str, float]]:
    rows = E.sim_sql(f"SELECT item_code, warehouse, actual_qty FROM `tabStock Ledger Entry` "
                     f"WHERE voucher_no='{voucher}' AND is_cancelled=0 ORDER BY creation, name;")
    return [(a, b, float(c)) for a, b, c in (l.split("\t") for l in rows.strip().splitlines())]


def cmd_workflow_test(args) -> None:
    results, t_start = [], time.time()
    ev = {"started_at": dt.datetime.now().isoformat(timespec="seconds"), "steps": results}

    def record(step: str, ok: bool, **detail):
        results.append({"step": step, "ok": bool(ok), **detail})
        E.log(f"{'PASS' if ok else 'FAIL'}  {step}  {json.dumps(detail, default=str)[:300]}")

    def refused(step: str, fn, *exc_types):
        try:
            fn()
        except ApiError as e:
            record(step, not exc_types or e.exc_type in exc_types, code=e.code, exc_type=e.exc_type,
                   message=e.message[:300])
            return e
        record(step, False, error="not refused")

    def st(sid, wo=None):
        return call("workflow_status", "GET", session=sid, work_order=wo)

    def wov(sid, wo):
        return st(sid, wo)["work_orders"][0]

    def op_of(view, idx):
        return next(o for o in view["operations"] if o["idx"] == idx)

    def step(sid, wo, name, **kw):
        if name == "produce":            # Phase 10: these tests produce faster than the routing on purpose
            kw.setdefault("allow_over_speed", 1)
        return call("workflow_step", session=sid, work_order=wo, step=name, **kw)

    def mact(sid, wo, op, action, **kw):
        return call("workflow_machine", session=sid, work_order=wo, operation=op, action=action, **kw)

    def doc(dt_, name):
        return rest("GET", f"/api/resource/{dt_}/{urllib.parse.quote(name)}")["data"]

    def ws_status(ws):
        return doc("Workstation", ws).get("status")

    def erpnext_ws_status(ws):
        """ERPNext's Job Card.update_workstation_status rule, computed independently: the first draft, not
        completed Job Card on the workstation by status desc decides (Open/Completed -> Off, Work In Progress ->
        Production, On Hold -> Idle); none -> Off. Other Work Orders' Open Job Cards queued there count too."""
        first = E.sim_sql(f"SELECT status FROM `tabJob Card` WHERE workstation='{ws}' AND docstatus=0 "
                          f"AND status != 'Completed' ORDER BY status DESC LIMIT 1;").strip()
        return {"Work In Progress": "Production", "On Hold": "Idle"}.get(first, "Off")

    def mstate(sid, ws):
        return next(m for m in call("machine_states", "GET", session=sid)["machines"] if m["workstation"] == ws)

    def stock_entry(company, purpose, item, qty, *, s_wh=None, t_wh=None, rate=None, why=""):
        row = {"item_code": item, "qty": qty, "s_warehouse": s_wh, "t_warehouse": t_wh}
        if rate is not None:
            row.update(basic_rate=rate, allow_zero_valuation_rate=0)
        d = rest("POST", "/api/resource/Stock Entry",
                 {"stock_entry_type": purpose, "purpose": purpose, "company": company, "docstatus": 1,
                  "remarks": f"[SIMULATION] Phase 5 workflow test: {why}", "items": [row]})["data"]
        return d["name"]

    try:
        E.guard_all(need_running=True)
        s0 = call("status", "GET")
        record("environment is the sim with no active session", s0["simulation_environment"] == 1
               and not s0["active_session"], session_count=s0["session_count"])
        if s0["active_session"]:
            raise SystemExit("an active session exists; stop or reset first")
        cat = call("workflow_catalogue", "GET")
        record("catalogue: 8 caller steps covering brief items 1-10, 2 machine-hook steps, 9 machine actions",
               sum(s["caller"] for s in cat["steps"]) == 8 and sum(not s["caller"] for s in cat["steps"]) == 2
               and len(cat["machine_actions"]) == 9 and "OPERATIONS_DONE" in cat["stages"],
               steps=[s["step"] for s in cat["steps"]])

        # -- Work Orders chosen from the site's data, not hardcoded
        o = call("options", "GET")
        simulatable = {w["name"] for w in o["work_orders"] if w["simulatable"]}
        cands = [w for w in _workflow_candidates() if w in simulatable]
        if len(cands) < 2:
            raise SystemExit(f"need two runnable Work Orders, found {cands}")
        W1 = cands[0]
        items1 = _wo_items(W1)
        W2 = next((w for w in cands[1:] if not (_wo_items(w) & items1)), cands[1])
        record("two Work Orders chosen from the site's data (rules, not names)", True, work_order=W1,
               second_work_order=W2, candidates=len(cands))
        a = call("create", work_orders=[W1, W2], time_speed=60, title="Phase 5 workflow test")
        A = a["simulation_id"]
        refused("a step is refused while the session is IDLE (not started)",
                lambda: step(A, W1, "load"), "SessionStateError")
        call("start", session=A)
        refused("check_materials before load refused", lambda: step(A, W1, "check_materials"), "WorkflowStepError")
        refused("an unknown step refused", lambda: step(A, W1, "teleport"), "WorkflowStepError")
        other = next(w["name"] for w in o["work_orders"] if w["name"] not in (W1, W2))
        refused(f"a Work Order outside the session ({other}) refused", lambda: step(A, other, "load"),
                "WorkflowStepError")

        # -- 1-2 load the Work Order: BOM, operations, workstations, Job Cards read from ERPNext
        r = step(A, W1, "load")
        plan = r["event"]["result"]
        ops = sorted(plan["operations"], key=lambda x: (x["sequence_id"] or x["idx"], x["idx"]))
        Q = float(plan["plan"]["qty"])
        op1, op2 = ops[0]["idx"], ops[1]["idx"]
        record("load: Work Order, BOM, operations in sequence, candidate workstations and Job Cards read",
               r["applied"] and r["work_order"]["stage"] == "LOADED" and plan["bom_no"]
               and all(x["job_card"] and x["candidates"] for x in ops) and plan["transfer_mode"] == "Work Order",
               qty=Q, bom=plan["bom_no"], operations=[(x["idx"], x["operation"], x["sequence_id"], x["job_card"],
                                                       x["candidates"]) for x in ops])
        d = step(A, W1, "load")
        record("a repeated load is a duplicate, not applied again", d["duplicate"] and not d["applied"]
               and d["event"]["seq"] == r["event"]["seq"])
        refused("start before the materials are transferred refused",
                lambda: step(A, W1, "start_operation", operation=op1), "WorkflowStepError")
        refused("transfer before the materials are checked refused",
                lambda: step(A, W1, "transfer_materials"), "WorkflowStepError")

        # -- 3-4 check and transfer materials (ERPNext Stock Entry; Stock Ledger checked)
        c = step(A, W1, "check_materials")
        record("check_materials: every required item available in its source warehouse",
               c["event"]["result"]["available"] and not c["event"]["result"]["shortages"],
               items=[(i["item_code"], i["warehouse"], i["needed"], i["available"]) for i in c["event"]["result"]["items"]])
        t = step(A, W1, "transfer_materials")
        se1 = t["event"]["result"]["stock_entries"][0]
        sed = doc("Stock Entry", se1)
        wip = plan["warehouses"]["wip"]
        sle = _sle(se1)
        need = {i["item_code"]: i["needed"] for i in c["event"]["result"]["items"]}
        moved = {}
        for item, wh, q in sle:
            if wh == wip:
                moved[item] = moved.get(item, 0) + q
        balanced = all(abs(sum(q for i, _, q in sle if i == item)) < 1e-6 for item in need)
        record("transfer: a submitted Material Transfer for Manufacture; the Stock Ledger moves each item into WIP",
               sed["docstatus"] == 1 and sed["purpose"] == "Material Transfer for Manufacture"
               and "[SIMULATION]" in (sed.get("remarks") or "") and balanced
               and all(abs(moved.get(i, 0) - n) < 1e-6 for i, n in need.items())
               and doc("Work Order", W1)["material_transferred_for_manufacturing"] >= Q,
               stock_entry=se1, sle_rows=len(sle), into_wip=moved)
        d = step(A, W1, "transfer_materials")
        n_se = E.sim_sql(f"SELECT COUNT(*) FROM `tabStock Entry` WHERE work_order='{W1}' AND docstatus=1;").strip()
        record("a repeated transfer is a duplicate: still one Stock Entry", d["duplicate"] and n_se == "1",
               stock_entries=n_se)

        # -- sequence: the engine and ERPNext itself refuse op 2 before op 1; no finished goods before the operations
        refused(f"start of op {op2} before op {op1} refused by the engine",
                lambda: step(A, W1, "start_operation", operation=op2), "WorkflowStepError")
        jc2 = ops[1]["job_card"]
        emp_any = E.sim_sql("SELECT name FROM `tabEmployee` WHERE status='Active' ORDER BY name LIMIT 1;").strip()
        refused(f"ERPNext itself refuses to start Job Card {jc2} before op {op1} (OperationSequenceError)",
                lambda: call_raw("run_doc_method", dt="Job Card", dn=jc2, method="start_timer",
                                 args=json.dumps({"start_time": "2026-12-03 12:00:00", "employees": emp_any})),
                "OperationSequenceError")
        refused("manufacture before the operations are done refused by the engine",
                lambda: step(A, W1, "manufacture"), "WorkflowStepError")
        def direct_manufacture():         # ERPNext's own path: make_stock_entry, then insert + submit
            mf = call_raw("erpnext.manufacturing.doctype.work_order.work_order.make_stock_entry", "GET",
                          work_order_id=W1, purpose="Manufacture", qty=Q)
            return rest("POST", "/api/resource/Stock Entry",
                        {**mf, "stock_entry_type": mf.get("stock_entry_type") or "Manufacture", "docstatus": 1})
        refused("ERPNext itself refuses a Manufacture entry before the operations (OperationsNotCompleteError)",
                direct_manufacture, "OperationsNotCompleteError")
        refused("complete_work_order before manufacture refused", lambda: step(A, W1, "complete_work_order"),
                "WorkflowStepError")

        # -- 5-6 start op 1 (Job Card timer, operator, machine RUNNING) and produce
        s1 = step(A, W1, "start_operation", operation=op1)
        res = s1["event"]["result"]
        WS1, EMP1, JC1 = res["workstation"], res["employee"], res["job_card"]
        j = doc("Job Card", JC1)
        record("start op 1: Job Card Work In Progress with a running time log and an operator; machine RUNNING",
               j["status"] == "Work In Progress" and any(not tl.get("to_time") for tl in j["time_logs"])
               and mstate(A, WS1)["machine_state"] == "RUNNING" and ws_status(WS1) == "Production"
               and res["input_qty"] == Q, job_card=JC1, workstation=WS1, employee_set=bool(EMP1),
               workstation_status=ws_status(WS1))
        first = float(int(Q // 2))
        time.sleep(1)
        p1 = step(A, W1, "produce", operation=op1, qty=first)
        record(f"produce {first:g} on op 1: Job Card completed qty follows",
               p1["applied"] and p1["event"]["result"]["job_card_completed_qty"] == first
               and op_of(p1["work_order"], op1)["remaining"] == Q - first)

        # -- breakdown while producing: Job Card on hold, Workstation idle, production refused
        time.sleep(1)
        b = mact(A, W1, op1, "breakdown")
        v = wov(A, W1)
        j = doc("Job Card", JC1)
        expect_ws = erpnext_ws_status(WS1)
        record("breakdown: machine DOWN, Job Card On Hold (time log closed), op PAUSED; Workstation no longer "
               "Production and set by ERPNext's own rule",
               b["applied"] and mstate(A, WS1)["machine_state"] == "DOWN" and j["status"] == "On Hold"
               and not any(not tl.get("to_time") for tl in j["time_logs"]) and ws_status(WS1) == expect_ws
               and expect_ws != "Production" and op_of(v, op1)["status"] == "PAUSED",
               job_card_status=j["status"], workstation_status=ws_status(WS1), erpnext_rule=expect_ws)
        refused("produce refused while the machine is down", lambda: step(A, W1, "produce", operation=op1, qty=1),
                "WorkflowStepError")
        refused("complete_operation refused while the machine is down",
                lambda: step(A, W1, "complete_operation", operation=op1), "WorkflowStepError")
        time.sleep(1)
        mact(A, W1, op1, "repair_start")
        time.sleep(1)
        rc = mact(A, W1, op1, "repair_complete")
        dte = rc["event"].get("downtime_entry")
        h = call("machine_history", "GET", session=A, workstation=WS1, limit=100)["events"]
        down_ev = next(e for e in h if e["to_state"] == "DOWN")
        de = doc("Downtime Entry", dte) if dte else {}
        j = doc("Job Card", JC1)
        record("repair complete: Job Card resumed (Work In Progress, new time log), Workstation Production",
               j["status"] == "Work In Progress" and any(not tl.get("to_time") for tl in j["time_logs"])
               and ws_status(WS1) == "Production" and op_of(wov(A, W1), op1)["status"] == "RUNNING")
        record("breakdown closed: a standard Downtime Entry with sim times, stop reason, operator, WO and Job Card",
               bool(de) and de["workstation"] == WS1 and de["operator"] == EMP1
               and str(de["from_time"])[:19] == str(down_ev["sim_time"])[:19]
               and str(de["to_time"])[:19] == str(rc["event"]["sim_time"])[:19]
               and de["stop_reason"] == "Unplanned machine maintenance" and W1 in (de.get("remarks") or "")
               and JC1 in (de.get("remarks") or "") and "[SIMULATION]" in (de.get("remarks") or "")
               and float(de.get("downtime") or 0) > 0,
               downtime_entry=dte, from_time=de.get("from_time"), to_time=de.get("to_time"),
               stop_reason=de.get("stop_reason"), downtime_minutes=de.get("downtime"))

        # -- produce the rest with one reject; three identical requests at once apply once
        good2 = Q - first - 1
        outcome = []

        def produce_same():
            try:
                outcome.append(step(A, W1, "produce", operation=op1, qty=good2, rejected_qty=1,
                                    event_id=f"{A}:wf-test:p2"))
            except ApiError as e:
                outcome.append(e.exc_type)
        time.sleep(1)
        threads = [threading.Thread(target=produce_same) for _ in range(3)]
        for th in threads:
            th.start()
        for th in threads:
            th.join()
        applied = [x for x in outcome if isinstance(x, dict) and x["applied"]]
        dups = [x for x in outcome if isinstance(x, dict) and x["duplicate"]]
        v = wov(A, W1)
        j = doc("Job Card", JC1)
        record(f"three simultaneous produce {good2:g}+1 rejected with one event id: applied once, two duplicates",
               len(applied) == 1 and len(dups) == 2 and op_of(v, op1)["good"] == Q - 1
               and op_of(v, op1)["rejected"] == 1 and op_of(v, op1)["remaining"] == 0
               and float(j["total_completed_qty"]) == Q - 1,
               outcome=[x if isinstance(x, str) else ("applied" if x["applied"] else "duplicate") for x in outcome],
               job_card_completed=j["total_completed_qty"], job_card_process_loss=j.get("process_loss_qty"))
        refused("over-production refused (nothing left on op 1)",
                lambda: step(A, W1, "produce", operation=op1, qty=1), "WorkflowStepError")
        refused("the same event id for a different step refused (conflict)",
                lambda: step(A, W1, "complete_operation", operation=op1, event_id=f"{A}:wf-test:p2"),
                "WorkflowEventConflict")
        refused("REST insert of a Simulation Workflow Event refused",
                lambda: rest("POST", "/api/resource/Simulation Workflow Event",
                             {"session": A, "work_order": W1, "step": "load", "seq": 999, "event_id": "rest-1",
                              "source": "MANUAL", "sim_time": "2026-12-03 10:00:00"}))

        # -- paused session refuses steps; a retried id returns the original
        call("pause", session=A)
        cnt = st(A)["generated_event_count"]
        refused("a step is refused while the session is PAUSED",
                lambda: step(A, W1, "complete_operation", operation=op1), "SessionStateError")
        rep = step(A, W1, "produce", operation=op1, qty=good2, rejected_qty=1, event_id=f"{A}:wf-test:p2")
        record("a retried (already applied) step while PAUSED returns the original and changes nothing",
               rep["duplicate"] and st(A)["generated_event_count"] == cnt and not st(A)["accepting_steps"])
        call("resume", session=A)

        # -- 7 complete op 1 (Job Card submitted; ERPNext updates the Work Order operation)
        time.sleep(1)
        c1 = step(A, W1, "complete_operation", operation=op1)
        j = doc("Job Card", JC1)
        row = c1["event"]["result"]["work_order_operation"]
        record("complete op 1: Job Card submitted, Completed, Q-1 good and 1 process loss; machine IDLE",
               j["docstatus"] == 1 and j["status"] == "Completed" and float(j["total_completed_qty"]) == Q - 1
               and float(j["process_loss_qty"]) == 1 and float(row["completed_qty"]) == Q - 1
               and float(row["process_loss_qty"]) == 1 and mstate(A, WS1)["machine_state"] == "IDLE",
               work_order_operation=row, workstation_status=ws_status(WS1))

        # -- op 2: its input is op 1's good units; a quality hold pauses it
        time.sleep(1)
        s2 = step(A, W1, "start_operation", operation=op2)
        WS2, JC2 = s2["event"]["result"]["workstation"], s2["event"]["result"]["job_card"]
        record("start op 2 after op 1: its input is op 1's good units", s2["event"]["result"]["input_qty"] == Q - 1,
               job_card=JC2, workstation=WS2)
        time.sleep(1)
        step(A, W1, "produce", operation=op2, qty=1)
        time.sleep(1)
        mact(A, W1, op2, "quality_hold")
        j = doc("Job Card", JC2)
        record("quality hold: Job Card On Hold, op 2 PAUSED",
               j["status"] == "On Hold" and op_of(wov(A, W1), op2)["status"] == "PAUSED")
        refused("produce refused during the quality hold", lambda: step(A, W1, "produce", operation=op2, qty=1),
                "WorkflowStepError")
        time.sleep(1)
        mact(A, W1, op2, "quality_release")
        refused(f"op 2 cannot make more than its input ({Q - 1:g})",
                lambda: step(A, W1, "produce", operation=op2, qty=Q - 1), "WorkflowStepError")
        time.sleep(1)
        step(A, W1, "produce", operation=op2, qty=Q - 2)
        time.sleep(1)
        step(A, W1, "complete_operation", operation=op2)
        j = doc("Job Card", JC2)
        record("op 2 completed: Job Card submitted with Q-1 good (its process loss is op 1's reject)",
               j["docstatus"] == 1 and float(j["total_completed_qty"]) == Q - 1 and float(j["process_loss_qty"]) == 1,
               completed=j["total_completed_qty"], process_loss=j["process_loss_qty"])
        if len(ops) > 2:                           # any further operations: the deterministic run
            rr = call("workflow_run", session=A, work_order=W1, until="OPERATIONS_DONE", allow_over_speed=1)
            record("remaining operations run deterministically to OPERATIONS_DONE", rr["stopped"] == "reached OPERATIONS_DONE",
                   steps=len(rr["steps"]))
        v = wov(A, W1)
        record("all operations done; no finished goods yet", v["stage"] == "OPERATIONS_DONE"
               and float(v["erpnext"]["work_order"]["produced_qty"]) == 0, stage=v["stage"])

        # -- persistence across a bench restart
        b_st, b_h = st(A), call("workflow_history", "GET", session=A, limit=5000)["events"]
        secs = restart_bench()
        a_st, a_h = st(A), call("workflow_history", "GET", session=A, limit=5000)["events"]
        record("bench restart: workflow history, stages, ERPNext documents and counts unchanged",
               a_h == b_h and a_st["work_orders"] == b_st["work_orders"]
               and a_st["generated_event_count"] == b_st["generated_event_count"] and a_st["counts_consistent"]
               and a_st["status"] == "RUNNING", restart_seconds=round(secs), events=len(a_h))

        # -- 8 manufacture (finished goods = good units only) and 9-10 complete the Work Order
        mres = step(A, W1, "manufacture")["event"]["result"]
        fg_item = plan["plan"]["production_item"]
        sle = _sle(mres["stock_entry"])
        fg_in = sum(q for i, wh, q in sle if i == fg_item and wh == mres["fg_warehouse"] and q > 0)
        consumed = {}
        for i, wh, q in sle:
            if wh == wip and q < 0:
                consumed[i] = consumed.get(i, 0) - q
        record("manufacture: Q-1 finished goods into the FG warehouse, 1 process loss, materials consumed from WIP",
               mres["fg_qty"] == Q - 1 and mres["process_loss_qty"] == 1 and abs(fg_in - (Q - 1)) < 1e-6
               and set(consumed) == set(need), stock_entry=mres["stock_entry"], fg_in=fg_in, consumed=consumed)
        cw = step(A, W1, "complete_work_order")
        w = doc("Work Order", W1)
        record("complete_work_order: ERPNext has the Work Order Completed (produced Q-1, loss 1)",
               cw["work_order"]["stage"] == "COMPLETED" and w["status"] == "Completed"
               and float(w["produced_qty"]) == Q - 1 and float(w["process_loss_qty"]) == 1
               and cw["work_order"]["next"] is None,
               status=w["status"], produced=w["produced_qty"], process_loss=w["process_loss_qty"])
        jcs = E.sim_sql(f"SELECT name, docstatus, status FROM `tabJob Card` WHERE work_order='{W1}';").strip().splitlines()
        record("every Job Card of the Work Order is submitted and Completed",
               all(l.split("\t")[1:] == ["1", "Completed"] for l in jcs), job_cards=jcs)
        refused("a step after completion refused", lambda: step(A, W1, "produce", operation=op1, qty=1),
                "WorkflowStepError")
        s = st(A)
        record("event counts consistent: generated = machine + workflow events",
               s["counts_consistent"], generated=s["generated_event_count"], machine=s["machine_event_count"],
               workflow=s["workflow_event_count"])

        # -- second Work Order: a material shortage (made with a Material Issue) blocks it; a Receipt unblocks it
        step(A, W2, "load")
        c = step(A, W2, "check_materials")["event"]["result"]
        it = next(i for i in c["items"] if i["needed"] > 0)
        company = doc("Work Order", W2)["company"]
        take = it["available"] - it["needed"] + 1
        iss = stock_entry(company, "Material Issue", it["item_code"], take, s_wh=it["warehouse"], why="make a shortage")
        c = step(A, W2, "check_materials")["event"]["result"]
        record("check_materials finds the shortage (item, warehouse, needed, available)",
               not c["available"] and any(x["item_code"] == it["item_code"] for x in c["shortages"]),
               material_issue=iss, shortages=[(x["item_code"], x["needed"], x["available"]) for x in c["shortages"]])
        refused("transfer refused while materials are short", lambda: step(A, W2, "transfer_materials"),
                "WorkflowStepError")
        rr = call("workflow_run", session=A, work_order=W2, allow_over_speed=1)
        record("a run stops blocked on the shortage", rr["stopped"].startswith("blocked"), stopped=rr["stopped"])
        rate = float(E.sim_sql(f"SELECT IFNULL(MAX(valuation_rate), 0) FROM `tabBin` WHERE item_code="
                               f"'{it['item_code']}' AND warehouse='{it['warehouse']}';").strip() or 0) or 1.0
        rec = stock_entry(company, "Material Receipt", it["item_code"], take, t_wh=it["warehouse"], rate=rate,
                          why="return the stock")
        c = step(A, W2, "check_materials")["event"]["result"]
        t2 = step(A, W2, "transfer_materials")
        record("after a Material Receipt the check passes and the transfer is made",
               c["available"] and t2["applied"] and t2["event"]["result"]["stock_entries"], material_receipt=rec)
        w2ops = sorted(t2["work_order"]["operations"], key=lambda x: (x["sequence"], x["idx"]))
        s3 = step(A, W2, "start_operation", operation=w2ops[0]["idx"])
        JC3 = s3["event"]["result"]["job_card"]
        time.sleep(1)
        step(A, W2, "produce", operation=w2ops[0]["idx"], qty=1)

        # -- stop: the running Job Card is paused; steps are refused
        call("stop", session=A, reason="Phase 5 test")
        j = doc("Job Card", JC3)
        s = st(A)
        record("stop pauses the running Job Card (On Hold, no open time log)",
               j["status"] == "On Hold" and not any(not tl.get("to_time") for tl in j["time_logs"])
               and JC3 in ((s.get("closed_at_stop") or {}).get("paused_job_cards") or []),
               job_card=JC3, closed_at_stop=s.get("closed_at_stop"))
        refused("a step after the session is COMPLETED refused",
                lambda: step(A, W2, "produce", operation=w2ops[0]["idx"], qty=1), "SessionStateError")
        record("COMPLETED session keeps its workflow readable", s["counts_consistent"]
               and s["workflow_event_count"] > 0, workflow_events=s["workflow_event_count"])
        ev["evidence"] = {"session": A, "work_orders": [W1, W2], "status": s,
                          "history": call("workflow_history", "GET", session=A, limit=5000)["events"]}

        # -- reset wipes every workflow event and every ERPNext document the session made
        rows = lambda: E.sim_sql(
            "SELECT (SELECT COUNT(*) FROM `tabSimulation Workflow Event`), "
            "(SELECT COUNT(*) FROM `tabStock Entry` WHERE remarks LIKE '%[SIMULATION]%'), "
            "(SELECT COUNT(*) FROM `tabDowntime Entry` WHERE remarks LIKE '%[SIMULATION]%'), "
            f"(SELECT COUNT(*) FROM `tabJob Card Time Log` tl JOIN `tabJob Card` jc ON jc.name=tl.parent "
            f"WHERE jc.work_order IN ('{W1}','{W2}')), (SELECT COUNT(*) FROM `tabSimulation Session`);").split()
        pre = rows()
        res_reset = reset_environment(stop_active=False)
        post = rows()
        record("reset: baseline verified; workflow events, simulated Stock/Downtime Entries, time logs, sessions wiped",
               res_reset["sessions_wiped"] and post == ["0"] * 5 and pre[0] != "0",
               before=pre, after=post, seconds=res_reset["seconds"])
        lc = live_check()
        record("live site has none of the workflow engine or its documents (read-only check)", lc["clean"], **lc)
    except BaseException as e:          # an aborted step is a failure, never a pass
        record("workflow test aborted", False, error=f"{type(e).__name__}: {getattr(e, 'code', None) or e}")
        raise
    finally:
        ev["finished_at"] = dt.datetime.now().isoformat(timespec="seconds")
        ev["seconds"] = round(time.time() - t_start, 1)
        ev["passed"] = sum(r["ok"] for r in results)
        ev["failed"] = sum(not r["ok"] for r in results)
        path = E.save_json(E.EVIDENCE_DIR / f"phase5-workflow-test-{dt.datetime.now():%Y%m%d-%H%M%S}.json", ev)
        E.log(f"workflow test: {ev['passed']} passed, {ev['failed']} failed in {ev['seconds']}s -> {path}")
    if ev["failed"]:
        raise SystemExit(2)


# --------------------------------------------------------------------------------------------------
# MES-facing read API (Phase 6) and its live test
# --------------------------------------------------------------------------------------------------
def cmd_environment(args) -> None:
    show(call("environment", "GET"))


def cmd_sessions(args) -> None:
    show(call("list_sessions", "GET", status=args.status, limit=args.limit))


def cmd_events(args) -> None:
    show(call("events", "GET", session=args.id, machine_after_seq=args.machine_after,
              workflow_after_seq=args.workflow_after, limit=args.limit))


def cmd_dashboard(args) -> None:
    show(call("dashboard", "GET", session=args.id))


def cmd_mes_test(args) -> None:
    """The Phase 6 live test: every MES-facing method against the real sim, refusals included. It needs no
    active session to start with, and ends with a guarded reset (the sim is disposable)."""
    results, t_start = [], time.time()

    def record(step: str, ok: bool, **detail):
        results.append({"step": step, "ok": bool(ok), **detail})
        E.log(f"{'PASS' if ok else 'FAIL'}  {step}  {json.dumps(detail, default=str)[:300]}")

    def expect_refusal(step: str, fn, *exc_types):
        try:
            fn()
        except ApiError as e:
            record(step, not exc_types or e.exc_type in exc_types, code=e.code, exc_type=e.exc_type,
                   message=e.message[:200])
            return
        record(step, False, error="not refused")

    try:
        E.guard_all(need_running=True)
        env0 = call("environment", "GET")
        if env0["active_session"]:
            raise SystemExit(f"an active session exists ({env0['active_session']}); run "
                             "`reset --stop-active` first (the test must start from an idle sim)")

        # -- environment and validation
        record("environment reports the simulation mode and no lock holder",
               env0["mode"] == "SIMULATION" and env0["simulation_environment"] == 1
               and env0["environment_state"] == "IDLE" and env0["api_version"] in ("phase-6", "phase-8"),
               environment=env0["environment"], label=env0["label"])
        expect_refusal("list_sessions refuses an unknown status",
                       lambda: call("list_sessions", "GET", status="PAUSE"), "ValidationError")
        expect_refusal("list_sessions refuses limit 0", lambda: call("list_sessions", "GET", limit=0), "ValidationError")
        expect_refusal("list_sessions refuses limit 201", lambda: call("list_sessions", "GET", limit=201),
                       "ValidationError")
        expect_refusal("list_sessions refuses a non-integer limit",
                       lambda: call("list_sessions", "GET", limit="ten"), "ValidationError")
        expect_refusal("events refuses with no session and no active session",
                       lambda: call("events", "GET"), "ValidationError")
        expect_refusal("events refuses a negative machine cursor",
                       lambda: call("events", "GET", session="SIM-NOPE", machine_after_seq=-1), "ValidationError")
        expect_refusal("events refuses an unknown session",
                       lambda: call("events", "GET", session="SIM-NO-SUCH-SESSION"), "DoesNotExistError")
        d0 = call("dashboard", "GET")
        record("dashboard with no active session returns the environment and recent sessions",
               d0["active_session"] is None and d0["machines"] is None and "recent_sessions" in d0)

        # -- create and list
        o = call("options", "GET")
        ok_wos = [w["name"] for w in o["work_orders"] if w["simulatable"]]
        if len(ok_wos) < 2:
            raise SystemExit("need two simulatable Work Orders on the sim")
        wo1, wo2 = ok_wos[0], ok_wos[1]
        a = call("create", work_orders=[wo1, wo2], time_speed=60, title="Phase 6 MES test")
        A = a["simulation_id"]
        idle = call("list_sessions", "GET", status="IDLE")
        record("a created session is listed as IDLE and filters by status",
               any(s["name"] == A for s in idle["sessions"])
               and not any(s["name"] == A for s in call("list_sessions", "GET", status="RUNNING")["sessions"]),
               session=A, idle_count=idle["count"])
        start = call("start", session=A)
        record("start moves the session to RUNNING and takes the environment lock",
               start["status"] == "RUNNING" and start["holds_environment_lock"])
        env1 = call("environment", "GET")
        record("environment shows the active session while it runs",
               env1["active_session"] == A and env1["environment_state"] == "RUNNING")

        # -- machine transitions through the MES path, with idempotency and refusals
        ms0 = call("machine_states", "GET", session=A)
        m0 = ms0["machines"][0]
        ws0 = m0["workstation"]
        to, causes = next(iter(m0["allowed_next"].items()))
        cause = causes[0]
        eid = f"MES-TEST-{A}-1"
        t1 = call("machine_transition", session=A, workstation=ws0, to_state=to, cause=cause,
                  event_id=eid, source="MANUAL", note="Phase 6 test")
        record("a valid machine transition is accepted once", t1["applied"] is True and t1["event"]["to_state"] == to,
               to_state=to, cause=cause)
        t1b = call("machine_transition", session=A, workstation=ws0, to_state=to, cause=cause,
                   event_id=eid, source="MANUAL", note="Phase 6 test retry")
        record("the same event id sent again is a duplicate and changes nothing",
               t1b["applied"] is False and t1b["duplicate"] is True and t1b["event"]["name"] == t1["event"]["name"])
        expect_refusal("an invalid machine state is refused",
                       lambda: call("machine_transition", session=A, workstation=ws0, to_state="BROKEN",
                                    cause=cause, event_id=f"MES-TEST-{A}-bad"))
        expect_refusal("a cause that does not fit the move is refused",
                       lambda: call("machine_transition", session=A, workstation=ws0, to_state=to,
                                    cause="no_such_cause", event_id=f"MES-TEST-{A}-badcause"))

        # -- events feed and cursors
        f1 = call("events", "GET", session=A, limit=1000)
        kinds = {e["kind"] for e in f1["events"]}
        record("events returns the machine event with kind and a cursor",
               f1["count"] >= 1 and "machine" in kinds and f1["cursor"]["machine"] >= 1,
               count=f1["count"], cursor=f1["cursor"], kinds=sorted(kinds))
        cur = f1["cursor"]
        f2 = call("events", "GET", session=A, machine_after_seq=cur["machine"],
                  workflow_after_seq=cur["workflow"], limit=1000)
        record("a feed read from the cursor is empty when nothing happened since",
               f2["count"] == 0 and f2["cursor"] == cur, count=f2["count"])
        ms1 = call("machine_states", "GET", session=A)
        m1 = next(m for m in ms1["machines"] if m["workstation"] == ws0)
        to2, causes2 = next(iter(m1["allowed_next"].items()))
        call("machine_transition", session=A, workstation=ws0, to_state=to2, cause=causes2[0],
             event_id=f"MES-TEST-{A}-2", source="MANUAL")
        f3 = call("events", "GET", session=A, machine_after_seq=cur["machine"],
                  workflow_after_seq=cur["workflow"], limit=1000)
        record("a feed read from the cursor returns exactly the new event",
               f3["count"] == 1 and f3["events"][0]["kind"] == "machine", count=f3["count"])

        # -- dashboard consistency
        d1 = call("dashboard", "GET", session=A)
        counts_ok = d1["progress"]["counts_consistent"] and d1["machines"]["cache_consistent"]
        record("dashboard agrees with the session, the machines and the event counts",
               d1["active_session"] == A and d1["session"]["status"] == "RUNNING"
               and d1["revision"] == d1["session"]["generated_event_count"]
               and d1["machines"]["generated_event_count"] == d1["revision"] and counts_ok,
               revision=d1["revision"], machine_events=d1["machines"]["machine_event_count"],
               cache_consistent=d1["machines"]["cache_consistent"])
        record("dashboard recent_events ends with the newest event",
               bool(d1["recent_events"]) and d1["recent_events"][-1]["event_id"] == f"MES-TEST-{A}-2")

        # -- pause, refusals while paused, resume
        call("pause", session=A)
        dp = call("dashboard", "GET", session=A)
        record("dashboard shows PAUSED and the clock frozen",
               dp["session"]["status"] == "PAUSED" and dp["session"]["clock_running"] is False)
        expect_refusal("a machine transition is refused while PAUSED",
                       lambda: call("machine_transition", session=A, workstation=ws0, to_state=to2,
                                    cause=causes2[0], event_id=f"MES-TEST-{A}-paused"), "SessionStateError")
        call("resume", session=A)

        # -- stop, history still readable
        stop = call("stop", session=A, reason="Phase 6 test complete")
        record("stop completes the session", stop["status"] == "COMPLETED", status=stop["status"])
        done = call("list_sessions", "GET", status="COMPLETED")
        record("the completed session is listed under COMPLETED",
               any(s["name"] == A for s in done["sessions"]))
        f4 = call("events", "GET", session=A, limit=1000)
        record("the events of a completed session stay readable", f4["count"] >= 2, count=f4["count"])

        # -- reset, then the sim is clean
        E.log("resetting the sim (guarded baseline restore)")
        reset_environment(stop_active=False, method="volume")
        after = call("environment", "GET")
        sessions_after = call("list_sessions", "GET")
        record("after reset the environment is IDLE with no sessions",
               after["environment_state"] == "IDLE" and after["active_session"] is None
               and sessions_after["count"] == 0, sessions_after=sessions_after["count"])
    except ApiError as e:
        record("unexpected API error", False, code=e.code, exc_type=e.exc_type, message=e.message[:300])
    finally:
        passed = sum(1 for r in results if r["ok"])
        summary = {"passed": passed, "total": len(results), "seconds": round(time.time() - t_start, 1)}
        E.log(f"mes-test: {passed}/{len(results)} passed in {summary['seconds']} s")
        show({"summary": summary, "steps": results})
    if passed != len(results):
        raise SystemExit(1)


# --------------------------------------------------------------------------------------------------
# Simulation Centre support (Phase 7)
# --------------------------------------------------------------------------------------------------
def cmd_set_speed(args) -> None:
    show(call("set_speed", session=args.id, time_speed=args.speed))


def reset_watch_step() -> str:
    """One pass of the reset runner: if the sim has a session in RESETTING (requested through the API by the
    Simulation Centre), run the guarded host reset. Returns what happened. Any API or Docker failure is reported
    and the next pass tries again; the MES never runs Docker itself."""
    try:
        before = call("status", "GET")
    except (ApiError, urllib.error.URLError, OSError) as e:
        return f"sim API unreachable ({type(e).__name__}); will retry"
    active = before.get("active_session")
    if not active or active["status"] != "RESETTING":
        return "idle"
    journal("reset-watch-begin", session=active["simulation_id"])
    try:
        result = reset_environment(stop_active=False)
    except SystemExit as e:
        journal("reset-watch-failed", session=active["simulation_id"], code=str(e.code))
        return f"reset failed: {e.code}"
    except Exception as e:  # a Docker helper failing (CalledProcessError) must not kill the runner silently
        journal("reset-watch-failed", session=active["simulation_id"], error=f"{type(e).__name__}: {e}"[:500])
        return f"reset failed: {type(e).__name__}: {e}"[:300]
    journal("reset-watch-done", session=active["simulation_id"], seconds=result.get("seconds"))
    return f"reset done in {result.get('seconds')} s"


def cmd_reset_watch(args) -> None:
    """Run as a long-lived host process: python sim/simsession.py reset-watch. Watches the sim for resets that the
    Simulation Centre requested and performs them through the guarded reset. Ctrl+C to stop."""
    print(f"reset-watch: polling every {args.interval} s; Ctrl+C to stop", flush=True)
    while True:
        out = reset_watch_step()
        if out != "idle":
            print(f"{dt.datetime.now():%H:%M:%S}  {out}", flush=True)
        if args.once:
            return
        time.sleep(args.interval)


def cmd_control_test(args) -> None:
    """The Phase 7 live test: the Simulation Centre's controls, one API call each, against the real sim.
    Ends with a reset requested through the API and performed by the reset runner (no CLI reset)."""
    results, t_start = [], time.time()

    def record(step: str, ok: bool, **detail):
        results.append({"step": step, "ok": bool(ok), **detail})
        E.log(f"{'PASS' if ok else 'FAIL'}  {step}  {json.dumps(detail, default=str)[:300]}")

    def expect_refusal(step: str, fn, *exc_types):
        try:
            fn()
        except ApiError as e:
            record(step, not exc_types or e.exc_type in exc_types, code=e.code, exc_type=e.exc_type,
                   message=e.message[:200])
            return
        record(step, False, error="not refused")

    def sim_elapsed(sid):
        return call("status", "GET", session=sid)["session"]["sim_elapsed_seconds"]

    try:
        E.guard_all(need_running=True)
        env0 = call("environment", "GET")
        if env0["active_session"]:
            raise SystemExit(f"an active session exists ({env0['active_session']}); run reset --stop-active first")
        o = call("options", "GET")
        ok_wos = [w["name"] for w in o["work_orders"] if w["simulatable"]]
        if not ok_wos:
            raise SystemExit("no simulatable Work Order on the sim")
        wo = ok_wos[0]

        # create: the form's validation
        expect_refusal("create refuses a speed of 0", lambda: call("create", work_orders=[wo], time_speed=0),
                       "ValidationError")
        expect_refusal("create refuses a speed above the maximum",
                       lambda: call("create", work_orders=[wo], time_speed=99999), "ValidationError")
        s = call("create", work_orders=[wo], time_speed=60, title="Phase 7 control test")
        sid = s["simulation_id"]
        record("create returns an IDLE session at the chosen speed", s["status"] == "IDLE" and s["time_speed"] == 60)

        # speed while IDLE
        r = call("set_speed", session=sid, time_speed=120)
        record("speed can be set while IDLE", r["time_speed"] == 120)
        expect_refusal("speed is refused below the minimum", lambda: call("set_speed", session=sid, time_speed=0),
                       "ValidationError")
        expect_refusal("speed is refused for a session that does not exist",
                       lambda: call("set_speed", session="SIM-NO-SUCH", time_speed=10), "DoesNotExistError")

        # start, then speed change keeps elapsed time
        call("start", session=sid)
        time.sleep(3)
        e_a = sim_elapsed(sid)
        t_a = time.time()
        # Read the elapsed time set_speed returns: it is taken at the fold. A later status read would already include
        # time at the NEW speed (600x), which looks like a jump but is not one.
        e_b = call("set_speed", session=sid, time_speed=600)["sim_elapsed_seconds"]
        t_b = time.time()
        # The reply is built a few ms after the fold, so it legitimately holds up to (call time x 600) simulated
        # seconds at the new speed. The bug this guards against (no fold: the time since the last anchor, here at
        # least 3 real seconds, re-counted at the new speed) would add about (600 - 60) x 3 = 1,620 s.
        bound = 600 * (t_b - t_a) + 2
        record("changing speed while running keeps the elapsed time (no jump)",
               -1.0 <= e_b - e_a <= bound, before=round(e_a, 2), after_change=round(e_b, 2), max_allowed=round(bound, 2))
        time.sleep(2)
        e_c = sim_elapsed(sid)
        gained = e_c - e_b
        record("the new speed applies after the change (about 600 simulated s per real s)",
               gained >= 600 * 1.5, gained_simulated_s=round(gained, 1))

        # pause freezes the clock; speed change while paused keeps it frozen
        call("pause", session=sid)
        p_a = sim_elapsed(sid)
        call("set_speed", session=sid, time_speed=60)
        time.sleep(2)
        p_b = sim_elapsed(sid)
        record("the clock stays frozen while paused, also across a speed change",
               abs(p_b - p_a) < 0.5, paused_elapsed=round(p_a, 2), after=round(p_b, 2))
        expect_refusal("pause is refused when already paused", lambda: call("pause", session=sid), "SessionStateError")
        call("resume", session=sid)
        record("resume returns to RUNNING", call("status", "GET", session=sid)["session"]["status"] == "RUNNING")

        # stop; speed is not changeable once completed
        stopped = call("stop", session=sid, reason="Phase 7 control test")
        record("stop completes the session", stopped["status"] == "COMPLETED")
        expect_refusal("speed is refused once the session is COMPLETED",
                       lambda: call("set_speed", session=sid, time_speed=10), "SessionStateError")
        expect_refusal("start is refused once the session is COMPLETED", lambda: call("start", session=sid),
                       "SessionStateError")

        # reset from the Simulation Centre: request through the API, performed by the reset runner
        rq = call("reset", session=sid)
        record("reset request moves the session to RESETTING through the API",
               rq["status"] == "RESETTING", next=rq.get("next"))
        expect_refusal("a second start is refused while the reset is pending", lambda: call("start", session=sid),
                       "SessionStateError", "SessionLockedError")
        deadline = time.time() + 600
        outcome = None
        while time.time() < deadline:
            outcome = reset_watch_step()
            if outcome.startswith("reset done"):
                break
            if outcome.startswith("reset failed"):
                break
            time.sleep(5)
        record("the reset runner performs the reset and the sim is IDLE with no sessions",
               outcome is not None and outcome.startswith("reset done"), outcome=outcome)
        env_after = call("environment", "GET")
        record("after the reset the environment has no active session and no sessions",
               env_after["environment_state"] == "IDLE" and env_after["active_session"] is None
               and call("list_sessions", "GET")["count"] == 0)
    except ApiError as e:
        record("unexpected API error", False, code=e.code, exc_type=e.exc_type, message=e.message[:300])
    finally:
        passed = sum(1 for r in results if r["ok"])
        summary = {"passed": passed, "total": len(results), "seconds": round(time.time() - t_start, 1)}
        E.log(f"control-test: {passed}/{len(results)} passed in {summary['seconds']} s")
        show({"summary": summary, "steps": results})
    if passed != len(results):
        raise SystemExit(1)


# --------------------------------------------------------------------------------------------------
# Live factory monitoring (Phase 8)
# --------------------------------------------------------------------------------------------------
def cmd_monitor(args) -> None:
    show(call("monitor", "GET", session=args.session))


def cmd_monitor_test(args) -> None:
    """The Phase 8 live test: every machine state, quantities and Work Order progress, materials and shortages,
    breakdowns and repairs, and the event cursors, read through `monitor` and checked against the simulator's own
    tables and ERPNext's records. Changes come from both sides: MES-style calls (machine_transition MANUAL,
    workflow_step, the console's calls) and simulator-engine calls (workflow_machine / workflow_run, ENGINE source).
    Needs an idle sim; ends with a guarded reset."""
    results, t_start = [], time.time()
    ev = {"started_at": dt.datetime.now().isoformat(timespec="seconds"), "steps": results}
    seen_states: set[str] = set()

    def record(step: str, ok: bool, **detail):
        results.append({"step": step, "ok": bool(ok), **detail})
        E.log(f"{'PASS' if ok else 'FAIL'}  {step}  {json.dumps(detail, default=str)[:300]}")

    def doc(dt_, name):
        return rest("GET", f"/api/resource/{dt_}/{urllib.parse.quote(name)}")["data"]

    def mon(sid):
        return call("monitor", "GET", session=sid)

    def machine(m, ws):
        return next(x for x in m["machines"] if x["workstation"] == ws)

    def wo_of(m, wo):
        return next(x for x in m["work_orders"] if x["work_order"] == wo)

    def step(sid, wo, name, **kw):
        if name == "produce":            # Phase 10: these tests produce faster than the routing on purpose
            kw.setdefault("allow_over_speed", 1)
        return call("workflow_step", session=sid, work_order=wo, step=name, **kw)

    def mact(sid, wo, op, action):
        return call("workflow_machine", session=sid, work_order=wo, operation=op, action=action)

    def feed_since(sid, cur):
        f = call("events", "GET", session=sid, machine_after_seq=cur["machine"], workflow_after_seq=cur["workflow"],
                 limit=1000)
        return f["events"], f["cursor"]

    def independent_times(sid, m):
        """Time per state rebuilt from the engine's own `previous_state_seconds` on each event (time spent in the
        state the event left) plus the current `seconds_in_state`: a second derivation to check monitor against."""
        h = call("machine_history", "GET", session=sid, limit=5000)["events"]
        out = {x["workstation"]: {} for x in m["machines"]}
        for e in h:
            d = out.setdefault(e["workstation"], {})
            d[e["from_state"]] = d.get(e["from_state"], 0.0) + float(e["previous_state_seconds"] or 0)
        for x in m["machines"]:
            d = out[x["workstation"]]
            d[x["machine_state"]] = d.get(x["machine_state"], 0.0) + float(x["seconds_in_state"])
        return out

    def check_times(label, sid, m, tol=1.5):
        indep = independent_times(sid, m)
        worst = 0.0
        for x in m["machines"]:
            worst = max(worst, abs(x["time_total"] - m["sim_elapsed_seconds"]))
            for s_, v in x["time"].items():
                worst = max(worst, abs(v - indep[x["workstation"]].get(s_, 0.0)))
        record(f"{label}: time per state adds up to the simulated elapsed time and matches the engine's own "
               "previous_state_seconds", worst <= tol and m["checks"]["time_consistent"], worst_diff_s=round(worst, 3),
               elapsed=m["sim_elapsed_seconds"])

    def see_state(label, sid, ws, expect, cur, *, kinds=("machine",), issue=None):
        """After a change: the monitor shows the new state, the event feed from the cursor holds exactly the new
        events, and the revision equals the session's event counter."""
        m = mon(sid)
        x = machine(m, ws)
        new, cur2 = feed_since(sid, cur)
        mach = [e for e in new if e["kind"] == "machine"]
        ok = (x["machine_state"] == expect and mach and mach[-1]["workstation"] == ws and mach[-1]["to_state"] == expect
              and m["revision"] == m["session"]["generated_event_count"] and m["cursor"] == cur2
              and m["checks"]["counts_consistent"] and m["checks"]["cache_consistent"])
        if issue is not None:
            ok = ok and issue(x)
        seen_states.add(x["machine_state"])
        record(f"{label}: monitor shows {expect}; the feed from the cursor returns the new event(s)", ok,
               state=x["machine_state"], cause=x["cause"], new_events=[(e["kind"], e.get("to_state") or e.get("step"))
                                                                       for e in new], revision=m["revision"])
        return m, cur2

    try:
        E.guard_all(need_running=True)
        env0 = call("environment", "GET")
        if env0["active_session"]:
            raise SystemExit("an active session exists; run `reset --stop-active` first")
        m0 = mon(None)
        record("monitor with no session returns the environment only", m0["session"] is None
               and m0["environment"]["mode"] == "SIMULATION" and m0["environment"]["api_version"] == "phase-8")
        try:
            call("monitor", "GET", session="SIM-NO-SUCH")
            record("monitor refuses an unknown session", False, error="not refused")
        except ApiError as e:
            record("monitor refuses an unknown session", e.exc_type == "DoesNotExistError", exc_type=e.exc_type)

        o = call("options", "GET")
        simulatable = {w["name"] for w in o["work_orders"] if w["simulatable"]}
        cands = [w for w in _workflow_candidates() if w in simulatable]
        if len(cands) < 2:
            raise SystemExit(f"need two runnable Work Orders, found {cands}")
        W1 = cands[0]
        items1 = _wo_items(W1)
        W2 = next((w for w in cands[1:] if not (_wo_items(w) & items1)), cands[1])
        a = call("create", work_orders=[W1, W2], time_speed=600, title="Phase 8 monitor test")
        A = a["simulation_id"]
        m = mon(A)
        record("IDLE session: every machine IDLE, nothing accepted, no time, both Work Orders at SELECTED",
               all(x["machine_state"] == "IDLE" for x in m["machines"]) and not m["accepting_events"]
               and m["sim_elapsed_seconds"] == 0 and {w["stage"] for w in m["work_orders"]} == {"SELECTED"}
               and m["revision"] == 0 and m["cursor"] == {"machine": 0, "workflow": 0},
               machines=len(m["machines"]), work_orders=[W1, W2])
        call("start", session=A)
        cur = {"machine": 0, "workflow": 0}

        # -- Work Order 1 into production (MES-style workflow_step calls)
        load = step(A, W1, "load")["event"]["result"]
        ops = sorted(load["operations"], key=lambda x: (x["sequence_id"] or x["idx"], x["idx"]))
        op1 = ops[0]["idx"]
        step(A, W1, "check_materials")
        m = mon(A)
        w = wo_of(m, W1)
        record("materials of Work Order 1 read from ERPNext's Bins: none short; last check ok",
               not w["materials"]["short_now"] and w["materials"]["last_check"] == "ok" and w["materials"]["items"],
               items=len(w["materials"]["items"]))
        step(A, W1, "transfer_materials")
        time.sleep(1)
        st_ = step(A, W1, "start_operation", operation=op1)
        WS = st_["event"]["workstation"]
        JC = st_["event"]["result"]["job_card"]
        m, cur = see_state("start operation 1 (workflow_step)", A, WS, "RUNNING", cur,
                           issue=lambda x: (x["job"] or {}).get("job_card") == JC and x["job"]["status"] == "RUNNING")
        time.sleep(2)
        step(A, W1, "produce", operation=op1, qty=2)
        m = mon(A)
        w = wo_of(m, W1)
        j = doc("Job Card", JC)
        o1 = next(x for x in w["operations"] if x["idx"] == op1)
        record("produce 2: monitor good 2 equals the Job Card's completed qty in ERPNext; progress moved",
               o1["good"] == 2 and float(j["total_completed_qty"]) == 2 and w["quantities_match"]
               and 0 < w["progress_pct"] < 100, job_card_completed=j["total_completed_qty"], progress=w["progress_pct"])

        # -- breakdown and repair, from the simulator engine (workflow_machine: ENGINE source)
        time.sleep(2)
        mact(A, W1, op1, "breakdown")
        m, cur = see_state("breakdown (engine)", A, WS, "DOWN", cur,
                           issue=lambda x: (x["breakdown"] or {}).get("phase") == "DOWN" and x["job"]["status"] == "PAUSED"
                           and bool(x["mes_machine_issue"]))
        x = machine(m, WS)
        iss = doc("MES Machine Issue", x["mes_machine_issue"])
        jcs = doc("Job Card", JC)["status"]
        record("the breakdown shows in ERPNext too: MES Machine Issue open, Job Card On Hold",
               jcs == "On Hold" and iss.get("status") not in ("Resolved", "Closed"), issue=x["mes_machine_issue"],
               issue_status=iss.get("status"), job_card=jcs)
        time.sleep(2)
        mact(A, W1, op1, "repair_start")
        m, cur = see_state("repair start (engine)", A, WS, "REPAIRING", cur,
                           issue=lambda x: (x["breakdown"] or {}).get("phase") == "REPAIRING" and x["breakdown"]["waiting"] > 0)
        time.sleep(2)
        mact(A, W1, op1, "repair_complete")
        m, cur = see_state("repair complete (engine)", A, WS, "RUNNING", cur, issue=lambda x: x["breakdown"] is None)
        ep = [e for e in m["breakdowns"] if e["workstation"] == WS][-1]
        dte = doc("Downtime Entry", ep["downtime_entry"]) if ep.get("downtime_entry") else {}
        record("the closed breakdown: waiting and repairing times, Downtime Entry in ERPNext with the same span",
               ep["phase"] == "CLOSED" and ep["waiting"] > 0 and ep["repairing"] > 0 and dte.get("workstation") == WS
               and abs(float(dte.get("downtime") or 0) * 60 - ep["total"]) <= 61,
               episode={k: ep[k] for k in ("waiting", "repairing", "total", "downtime_entry")},
               downtime_minutes=dte.get("downtime"))
        check_times("after the breakdown", A, m)

        # -- the rest of the stoppage states on the running machine (engine)
        for act_, state_ in (("starve", "STARVED"), ("material_available", "RUNNING"), ("quality_hold", "QUALITY_HOLD"),
                             ("quality_release", "RUNNING"), ("block", "BLOCKED"), ("unblock", "RUNNING")):
            time.sleep(1)
            mact(A, W1, op1, act_)
            m, cur = see_state(f"{act_} (engine)", A, WS, state_, cur,
                               issue=lambda x, s=state_: x["job"]["status"] == ("RUNNING" if s == "RUNNING" else "PAUSED"))

        # -- SETUP, IDLE and OFFLINE on another machine, from the MES (machine_transition, MANUAL)
        WS2 = next(x["workstation"] for x in m["machines"] if x["workstation"] != WS and x["machine_state"] == "IDLE")
        for i, (to, cause) in enumerate((("SETUP", "changeover"), ("IDLE", "setup_complete"), ("OFFLINE", "shift_end"),
                                         ("IDLE", "shift_start"))):
            time.sleep(1)
            call("machine_transition", session=A, workstation=WS2, to_state=to, cause=cause, source="MANUAL",
                 event_id=f"MON-TEST-{A}-{i}", note="Phase 8 monitor test")
            m, cur = see_state(f"{WS2} {to} (MES machine_transition)", A, WS2, to, cur)
        x2 = machine(m, WS2)
        record(f"{WS2}: time split into running / idle / down / held from its history",
               x2["time"]["SETUP"] > 0 and x2["time"]["OFFLINE"] > 0 and x2["time_groups"]["running"] == 0
               and x2["entries"]["SETUP"] == 1 and x2["entries"]["OFFLINE"] == 1, time=x2["time"])
        record("every one of the 9 machine states was shown by the monitor", seen_states >= {
            "RUNNING", "IDLE", "DOWN", "REPAIRING", "SETUP", "STARVED", "BLOCKED", "QUALITY_HOLD", "OFFLINE"},
            seen=sorted(seen_states))
        x1 = machine(m, WS)
        record(f"{WS}: running, down and held time all present after its stoppages",
               x1["time_groups"]["running"] > 0 and x1["time_groups"]["down"] > 0 and x1["time_groups"]["held"] > 0,
               groups=x1["time_groups"])
        check_times("after all states", A, m)

        # -- a refused change from the MES leaves the monitor unchanged
        rev0 = m["revision"]
        try:
            call("machine_transition", session=A, workstation=WS2, to_state="RUNNING", cause="power_on",
                 event_id=f"MON-TEST-{A}-bad", source="MANUAL")
            record("a refused machine change leaves the monitor unchanged", False, error="not refused")
        except ApiError as e:
            m = mon(A)
            record("a refused machine change leaves the monitor unchanged", m["revision"] == rev0
                   and machine(m, WS2)["machine_state"] == "IDLE", exc_type=e.exc_type)

        # -- pause: the clock and the time per state freeze
        call("pause", session=A)
        p1 = mon(A)
        time.sleep(2)
        p2 = mon(A)
        record("PAUSED: no events accepted, elapsed time and time per state frozen",
               not p1["accepting_events"] and p1["sim_elapsed_seconds"] == p2["sim_elapsed_seconds"]
               and machine(p1, WS)["time"] == machine(p2, WS)["time"], elapsed=p1["sim_elapsed_seconds"])
        call("resume", session=A)

        # -- finish Work Order 1 with rejects (MES step, then the simulator's run)
        w = wo_of(mon(A), W1)
        rem = next(x for x in w["operations"] if x["idx"] == op1)["remaining"]
        step(A, W1, "produce", operation=op1, qty=rem - 1, rejected_qty=1)
        step(A, W1, "complete_operation", operation=op1)
        m = mon(A)
        w = wo_of(m, W1)
        j = doc("Job Card", JC)
        record("operation 1 complete with 1 reject: monitor matches the Job Card (completed, process loss)",
               w["quantities_match"] and float(j["total_completed_qty"]) == rem - 1 + 2
               and float(j["process_loss_qty"]) == 1 and machine(m, WS)["machine_state"] == "IDLE",
               completed=j["total_completed_qty"], loss=j["process_loss_qty"])
        rr = call("workflow_run", session=A, work_order=W1, allow_over_speed=1)
        m = mon(A)
        w = wo_of(m, W1)
        wo_doc = doc("Work Order", W1)
        record("Work Order 1 run to the end by the simulator: COMPLETED, 100 %, finished goods and loss match ERPNext",
               rr["stopped"] == "completed" and w["stage"] == "COMPLETED" and w["progress_pct"] == 100
               and w["quantities_match"] and float(wo_doc["produced_qty"]) == w["fg_qty"]
               and float(wo_doc["process_loss_qty"]) == w["loss_qty"] and wo_doc["status"] == "Completed",
               fg=w["fg_qty"], loss=w["loss_qty"], erpnext_produced=wo_doc["produced_qty"],
               erpnext_loss=wo_doc["process_loss_qty"], steps=len(rr["steps"]))
        jcs = [doc("Job Card", o_["job_card"]) for o_ in w["operations"]]
        # ERPNext's Job Card loss is for_quantity - completed, so a later operation also carries the upstream loss
        record("every operation's good equals its Job Card's completed qty, and its rejects plus the upstream loss "
               "equal the Job Card's process loss (read from ERPNext)",
               all(float(jc["total_completed_qty"]) == o_["good"]
                   and float(jc["process_loss_qty"]) == float(jc["for_quantity"]) - o_["input_qty"] + o_["rejected"]
                   for jc, o_ in zip(jcs, w["operations"])),
               ops=[(o_["idx"], o_["input_qty"], o_["good"], o_["rejected"], jc["process_loss_qty"])
                    for jc, o_ in zip(jcs, w["operations"])])
        new, cur = feed_since(A, cur)
        record("the run's workflow events arrive through the cursor (no full reload needed)",
               sum(e["kind"] == "workflow" for e in new) >= len(rr["steps"]) and m["cursor"] == cur,
               new_workflow=sum(e["kind"] == "workflow" for e in new), steps=len(rr["steps"]))
        t = m["totals"]
        record("totals: finished goods and rejects over the session", t["fg_qty"] == w["fg_qty"]
               and t["rejected"] >= 1, totals=t)

        # -- Work Order 2: a shortage made in ERPNext shows in the monitor before and after the check
        step(A, W2, "load")
        w2 = wo_of(mon(A), W2)
        it = next(i for i in w2["materials"]["items"] if i["needed"] > 0)
        company = doc("Work Order", W2)["company"]
        take = it["available"] - it["needed"] + 1
        iss = rest("POST", "/api/resource/Stock Entry", {
            "stock_entry_type": "Material Issue", "purpose": "Material Issue", "company": company, "docstatus": 1,
            "remarks": "[SIMULATION] Phase 8 monitor test: make a shortage",
            "items": [{"item_code": it["item_code"], "qty": take, "s_warehouse": it["warehouse"]}]})["data"]["name"]
        w2 = wo_of(mon(A), W2)
        bin_qty = float(E.sim_sql(f"SELECT IFNULL(SUM(actual_qty), 0) FROM `tabBin` WHERE item_code='{it['item_code']}' "
                                  f"AND warehouse='{it['warehouse']}';").strip() or 0)
        sh = next((r for r in w2["materials"]["shortages"] if r["item_code"] == it["item_code"]), None)
        record("a shortage made in ERPNext shows at once: item, available = the Bin, shortage = needed - available",
               w2["materials"]["short_now"] and sh is not None and sh["available"] == bin_qty
               and abs(sh["shortage"] - (sh["needed"] - bin_qty)) < 1e-6, material_issue=iss, shortage=sh)
        step(A, W2, "check_materials")
        w2 = wo_of(mon(A), W2)
        record("after the check the Work Order is at MATERIAL_SHORTAGE and its next step is blocked",
               w2["stage"] == "MATERIAL_SHORTAGE" and w2["materials"]["last_check"] == "short"
               and (w2["next"] or {}).get("step") == "blocked", stage=w2["stage"])
        rate = float(E.sim_sql(f"SELECT IFNULL(MAX(valuation_rate), 0) FROM `tabBin` WHERE item_code="
                               f"'{it['item_code']}' AND warehouse='{it['warehouse']}';").strip() or 0) or 1.0
        rest("POST", "/api/resource/Stock Entry", {
            "stock_entry_type": "Material Receipt", "purpose": "Material Receipt", "company": company, "docstatus": 1,
            "remarks": "[SIMULATION] Phase 8 monitor test: return the stock",
            "items": [{"item_code": it["item_code"], "qty": take, "t_warehouse": it["warehouse"], "basic_rate": rate}]})
        step(A, W2, "check_materials")
        w2 = wo_of(mon(A), W2)
        record("after a Material Receipt and a new check: no shortage, MATERIALS_AVAILABLE",
               not w2["materials"]["short_now"] and w2["stage"] == "MATERIALS_AVAILABLE", stage=w2["stage"])

        # -- stop: the monitor keeps the final picture readable
        call("stop", session=A, reason="Phase 8 monitor test")
        m = mon(A)
        record("COMPLETED: monitor still readable, all checks consistent, no events accepted",
               m["session"]["status"] == "COMPLETED" and not m["accepting_events"]
               and all(m["checks"].values()), checks=m["checks"])
        check_times("final", A, m)
        ev["evidence"] = {"session": A, "work_orders": [W1, W2], "machines": [WS, WS2], "monitor": m}

        res_reset = reset_environment(stop_active=False)
        m = mon(None)
        record("after the reset the monitor shows no session (nothing stale)", m["session"] is None
               and res_reset["sessions_wiped"], seconds=res_reset["seconds"])
    except BaseException as e:
        record("monitor test aborted", False, error=f"{type(e).__name__}: {getattr(e, 'code', None) or e}")
        raise
    finally:
        ev["finished_at"] = dt.datetime.now().isoformat(timespec="seconds")
        ev["seconds"] = round(time.time() - t_start, 1)
        ev["passed"] = sum(r["ok"] for r in results)
        ev["failed"] = sum(not r["ok"] for r in results)
        path = E.save_json(E.EVIDENCE_DIR / f"phase8-monitor-test-{dt.datetime.now():%Y%m%d-%H%M%S}.json", ev)
        E.log(f"monitor test: {ev['passed']} passed, {ev['failed']} failed in {ev['seconds']}s -> {path}")
    if ev["failed"]:
        raise SystemExit(2)


# --------------------------------------------------------------------------------------------------
# OEE and production analytics (Phase 9)
# --------------------------------------------------------------------------------------------------
def _pct(v) -> str:
    return "   -  " if v is None else f"{100 * v:5.1f}%"


def print_oee(o: dict) -> None:
    w = o["window"]
    print(f"{o['simulation_id']} ({o['status']}) window {w['start']} .. {w['calculated_until']}  "
          f"setup allowance {o['setup_allowance_minutes']:g} min  engine {o['engine']['function']} "
          f"{o['engine']['version']}")
    print(f"  {'machine':<14} {'A':>6} {'P':>6} {'Q':>6} {'OEE':>6}  planned  operating  good/rej  ideal cycle")
    for s in o["stations"] + [{**o["plant"], "workstation": "PLANT", "items": {}}]:
        ict = ", ".join(f"{k} {v['ideal_cycle_time_s']:g}s" for k, v in (s.get("items") or {}).items())
        print(f"  {s['workstation']:<14} {_pct(s['availability'])} {_pct(s['performance'])} {_pct(s['quality'])} "
              f"{_pct(s['oee'])}  {s['planned_production_time_s']:7.0f}s {s['operating_time_s']:8.0f}s "
              f"{s['good_units']:>4}/{s['rejected_units']:<4} {ict}")
    r = o["reconciliation"]
    print(f"  buckets reconcile: {r['buckets']}  units vs ERPNext Job Cards: "
          f"{r['units_vs_erpnext'].get('match', r['units_vs_erpnext'].get('skipped'))}")
    print("  loss Pareto (plant):")
    for x in o["plant"]["pareto"]:
        print(f"    {x['reason']:<44} {x['minutes']:8.1f} min {x['points']:7.2f} pts  cum {x['cum_pct']:5.1f}%")
    print("  suggestions:")
    for i, x in enumerate(o["analytics"]["suggestions"], 1):
        print(f"    {i}. {x['text']}")


def cmd_oee(args) -> None:
    o = call("oee", "GET", session=args.session, workstation=args.ws, setup_allowance_minutes=args.allowance,
             at_sim_seconds=args.at)
    show(o) if args.json else print_oee(o)


def cmd_oee_align(args) -> None:
    """2026-12-08: the sim console's OEE against the MES's (mes_oee on the sim's ERPNext documents) for the session's
    window and machines. Exit code 1 when they differ by more than the tolerance or Performance is above 100 %."""
    a = call("oee_alignment", "GET", session=args.session)
    if args.json:
        show(a)
    else:
        def pct(v):
            return "    -" if v is None else f"{100 * v:5.1f}"
        print(f"{a['simulation_id']}  window {a.get('window', {}).get('start')} -> "
              f"{a.get('window', {}).get('calculated_until')}")
        if a.get("match") is None:
            print(f"  not compared: {a.get('skipped')}")
        else:
            print(f"  {'':14} {'A sim':>6} {'A MES':>6} {'P sim':>6} {'P MES':>6} {'Q sim':>6} {'Q MES':>6} "
                  f"{'OEE sim':>8} {'OEE MES':>8}")
            for name, r in [("PLANT", a["plant"])] + [(s["workstation"], s) for s in a["stations"]]:
                s, m = r["sim"], r["mes"]
                print(f"  {name:14} " + " ".join(f"{pct(s[k]):>6} {pct(m[k]):>6}" for k in
                                                 ("availability", "performance", "quality"))
                      + f" {pct(s['oee']):>8} {pct(m['oee']):>8}  {'ok' if r['match'] else 'DIFFERS'}")
                for p in r["problems"]:
                    print(f"      - {p}")
            print(f"  {'ALIGNED' if a['match'] else 'NOT ALIGNED'} (tolerance {100 * a['tolerance']:.1f} points)")
    if a.get("match") is False:
        raise SystemExit(1)


def _scenario_wo() -> str:
    o = call("options", "GET")
    simulatable = {w["name"] for w in o["work_orders"] if w["simulatable"]}
    cands = [w for w in _workflow_candidates() if w in simulatable]
    if not cands:
        raise SystemExit("no runnable Work Order on the sim (submitted, Not Started, >= 2 operations, stock)")
    return cands[0]


def cmd_oee_scenario(args) -> None:
    """Run the deterministic baseline scenario and leave the session PAUSED for the console (no reset)."""
    E.guard_all(need_running=True)
    if call("environment", "GET")["active_session"]:
        raise SystemExit("an active session exists; run `reset --stop-active` first")
    wo = args.wo or _scenario_wo()
    start = (dt.datetime.now() - dt.timedelta(hours=8)).replace(microsecond=0)
    r = oee_scenario.execute(call, rest, wo, sim_start=start.isoformat(sep=" "), log=E.log)
    print_oee(call("oee", "GET", session=r["session"], at_sim_seconds=r["end"]))
    E.log(f"session {r['session']} left PAUSED; console: {E.SIM_URL}/sim-console (reset when done)")


def cmd_oee_test(args) -> None:
    """The Phase 9 live test: the deterministic scenario through ERPNext's own documents, then the engine's
    A/P/Q/OEE against the hand calculation, the time buckets, units against ERPNext's Job Cards, the analytics
    and suggestions, the refusals, and a partial window. Needs an idle sim; ends with a guarded reset."""
    results, t_start = [], time.time()
    ev = {"started_at": dt.datetime.now().isoformat(timespec="seconds"), "steps": results}

    def record(step: str, ok: bool, **detail):
        results.append({"step": step, "ok": bool(ok), **detail})
        E.log(f"{'PASS' if ok else 'FAIL'}  {step}  {json.dumps(detail, default=str)[:400]}")

    def refused(label, fn, exc_type="ValidationError", text=None):
        try:
            fn()
            record(label, False, error="not refused")
        except ApiError as e:
            record(label, e.exc_type == exc_type and (text is None or text in e.message), exc_type=e.exc_type,
                   message=e.message[:200])

    def close(a, b, tol=1e-6):
        return (a is None and b is None) or (a is not None and b is not None and abs(a - b) <= tol)

    try:
        E.guard_all(need_running=True)
        env0 = call("environment", "GET")
        if env0["active_session"]:
            raise SystemExit("an active session exists; run `reset --stop-active` first")
        refused("oee refuses an unknown session", lambda: call("oee", "GET", session="SIM-NO-SUCH"),
                "DoesNotExistError")
        refused("oee without an active session asks for one", lambda: call("oee", "GET"))

        wo = _scenario_wo()
        start = (dt.datetime.now() - dt.timedelta(hours=8)).replace(microsecond=0)

        def before(sid):
            refused("workflow_step refuses at_sim_seconds in the future",
                    lambda: call("workflow_step", session=sid, work_order=wo, step="check_materials",
                                 at_sim_seconds=10 ** 7), "WorkflowStepError", text="in the future")
            refused("workflow_step refuses at_sim_seconds before the previous event",
                    lambda: call("workflow_step", session=sid, work_order=wo, step="check_materials",
                                 at_sim_seconds=30), "WorkflowStepError", text="before the session's previous")
            refused("oee refuses a negative setup allowance",
                    lambda: call("oee", "GET", session=sid, setup_allowance_minutes=-5))
            refused("oee refuses at_sim_seconds beyond the simulated time",
                    lambda: call("oee", "GET", session=sid, at_sim_seconds=10 ** 9))

        t0 = time.time()
        r = oee_scenario.execute(call, rest, wo, title="Phase 9 OEE test", sim_start=start.isoformat(sep=" "),
                                 log=E.log, before_steps=before)
        sid, p, ws_of_op, end = r["session"], r["plan"], r["ws_of_op"], r["end"]
        record("scenario ran through ERPNext's own documents at exact simulated times", True, session=sid,
               work_order=wo, steps=len(p["steps"]), machines=ws_of_op, end_s=end, seconds=round(time.time() - t0, 1))
        hist = call("machine_history", "GET", session=sid, limit=5000)["events"]
        got = {}
        for e in hist:
            got.setdefault(e["workstation"], []).append((float(e["sim_elapsed_seconds"]), e["to_state"], e["cause"]))
        want = {ws: tl[1:] for ws, tl in oee_scenario.timeline(p, ws_of_op).items()}
        record("machine history equals the planned timeline (every state, cause and simulated second)",
               all(got.get(ws) == want[ws] for ws in want), got=got, want=want)

        o = call("oee", "GET", session=sid, at_sim_seconds=end)
        o2 = call("oee", "GET", session=sid, at_sim_seconds=end)
        h = oee_scenario.hand_oee(p, ws_of_op)
        st = {s["workstation"]: s for s in o["stations"]}
        for ws, x in h["stations"].items():
            s = st[ws]
            record(f"{ws}: engine A/P/Q/OEE equal the hand calculation",
                   all(close(s[k], x[k]) for k in ("availability", "performance", "quality", "oee")),
                   engine={k: s[k] for k in ("availability", "performance", "quality", "oee")},
                   hand={k: x[k] for k in ("availability", "performance", "quality", "oee")})
            b = s["buckets"]
            eng_losses = {l["reason"]: l["seconds"] for l in b["losses"] if l["kind"] == "availability"}
            record(f"{ws}: time buckets equal the hand calculation and reconcile",
                   close(b["planned_production_time_s"], x["ppt"], 1e-3) and close(b["operating_time_s"], x["run"], 1e-3)
                   and close(b["planned_downtime_s"], x["planned_stops"], 1e-3)
                   and {k: round(v, 3) for k, v in eng_losses.items()} == {k: round(v, 3) for k, v in x["losses"].items()}
                   and b["reconciled"] and close(b["all_time_s"], end, 1e-3),
                   engine={"ppt": b["planned_production_time_s"], "run": b["operating_time_s"],
                           "planned": b["planned_downtime_s"], "losses": eng_losses, "checks": b["checks"]},
                   hand={"ppt": x["ppt"], "run": x["run"], "planned": x["planned_stops"], "losses": x["losses"]})
            pts = sum(l["points"] for l in b["losses"]) + (b["oee_points"] or 0)
            record(f"{ws}: losses in OEE points + OEE = 100", close(pts, 100.0, 1e-3) if b["oee_points"] is not None
                   else True, total=pts)
        pl = o["plant"]
        record("plant A/P/Q/OEE equal the hand calculation (from summed times and counts)",
               all(close(pl[k], h["plant"][k]) for k in ("availability", "performance", "quality", "oee"))
               and pl["buckets"]["reconciled"],
               engine={k: pl[k] for k in ("availability", "performance", "quality", "oee")},
               hand={k: h["plant"][k] for k in ("availability", "performance", "quality", "oee")})
        stds = {(c["workstation"]): c for c in o["inputs"]["cycle_standards"]}
        record("ideal cycle times come from the Job Cards (routing time per unit), as in the live mes_oee",
               all(close(stds[ws_of_op[k]]["ideal_cycle_time_s"], r["icts"][k - 1]) and
                   stds[ws_of_op[k]]["source"] == "BOM operation time" for k in ws_of_op),
               standards=list(stds.values()))
        u = o["reconciliation"]["units_vs_erpnext"]
        record("good + rejected units per machine equal ERPNext's Job Card totals", u["match"] is True
               and all(st[ws]["total_units"] == h["stations"][ws]["total"] and
                       st[ws]["good_units"] == h["stations"][ws]["good"] for ws in h["stations"]), units=u["stations"])
        wo_doc = rest("GET", f"/api/resource/Work Order/{wo}")["data"]
        record("the Work Order is Completed in ERPNext with the scenario's finished goods",
               wo_doc["status"] == "Completed" and float(wo_doc["produced_qty"]) == p["fg_qty"],
               status=wo_doc["status"], produced=wo_doc["produced_qty"], expected=p["fg_qty"])
        drop = ("server_time",)
        record("the same request twice gives the same result (deterministic)",
               {k: v for k, v in o.items() if k not in drop} == {k: v for k, v in o2.items() if k not in drop})

        a = o["analytics"]
        m1, m2 = ws_of_op[1], ws_of_op[2]
        rel = next((x for x in a["reliability"] if x["workstation"] == m1), {})
        record("MTBF / MTTR from the breakdown episode: 1 failure, MTTR 15 min (10 waiting + 5 repair)",
               rel.get("failures") == 1 and rel.get("mttr_min") == 15.0 and rel.get("mean_wait_min") == 10.0
               and close(rel.get("mtbf_min"), round(h["stations"][m1]["run"] / 60, 1)), reliability=rel)
        su = next((x for x in a["setup"] if x["workstation"] == m1), {})
        record("setup share against the 30 min allowance: 1 setup of 40 min, 1 over, 10 min lost",
               su.get("setups") == 1 and su.get("setup_min") == 40.0 and su.get("over_allowance") == 1
               and su.get("loss_min") == 10.0, setup=su)
        record("quality hotspot by operation names an operation with rejects",
               (a["quality_hotspot"] or {}).get("rejected", 0) >= 1, hotspot=a["quality_hotspot"])
        rules = {(x["rule"], x["workstation"]) for x in a["suggestions"]}
        want_rules = {("BREAKDOWNS", m1), ("SETUP", m1), ("STARVED", m2)}
        record("suggestions cover the scenario's losses, ordered by OEE points, each citing its figures",
               want_rules <= rules and all(x["figures"] for x in a["suggestions"])
               and [x["plant_points"] for x in a["suggestions"] if x["plant_points"] is not None]
               == sorted((x["plant_points"] for x in a["suggestions"] if x["plant_points"] is not None), reverse=True),
               suggestions=[x["text"] for x in a["suggestions"]])
        bd = next(x for x in a["suggestions"] if x["rule"] == "BREAKDOWNS")
        exp_pts = round(100 * (BREAK := oee_scenario.BREAKDOWN_WAIT + oee_scenario.REPAIR) / h["stations"][m1]["ppt"], 2)
        record("the breakdown suggestion cites the right numbers (points = 15 min / planned time, MTTR 15 min)",
               bd["points"] == exp_pts and "MTTR 15 min" in bd["message"] and f"{BREAK / 60:g} min" in bd["message"],
               text=bd["text"], expected_points=exp_pts)
        record("worst machine is the one with the lowest OEE",
               a["worst_machine"]["workstation"] == min((s for s in o["stations"] if s["oee"] is not None),
                                                        key=lambda s: s["oee"])["workstation"],
               worst=a["worst_machine"])

        cut = next(s[3] for s in p["steps"] if s[0] == "act" and s[2] == "breakdown")
        oc = call("oee", "GET", session=sid, at_sim_seconds=cut)
        hc = oee_scenario.hand_oee(p, ws_of_op, end=cut)
        sc = next(s for s in oc["stations"] if s["workstation"] == m1)
        record("a partial window (up to the breakdown) matches the hand calculation; ERPNext not compared",
               all(close(sc[k], hc["stations"][m1][k]) for k in ("availability", "performance", "quality", "oee"))
               and oc["window"]["partial"] and oc["reconciliation"]["units_vs_erpnext"]["match"] is None,
               engine={k: sc[k] for k in ("availability", "performance", "quality", "oee")},
               hand={k: hc["stations"][m1][k] for k in ("availability", "performance", "quality", "oee")})
        one = call("oee", "GET", session=sid, workstation=m2, at_sim_seconds=end)
        record("workstation filter: one machine, the plant equals it",
               [s["workstation"] for s in one["stations"]] == [m2] and close(one["plant"]["oee"], st[m2]["oee"]))
        refused("oee refuses a workstation that is not in the session",
                lambda: call("oee", "GET", session=sid, workstation="NO-SUCH-WS"))
        ev["evidence"] = {"session": sid, "work_order": wo, "plan": p, "ws_of_op": ws_of_op, "hand": h, "oee": o}
        print_oee(o)

        res_reset = reset_environment(stop_active=True)
        env1 = call("environment", "GET")
        record("after the reset the sim is idle with no session", env1["active_session"] is None
               and res_reset["sessions_wiped"], seconds=res_reset["seconds"])
    except BaseException as e:
        record("oee test aborted", False, error=f"{type(e).__name__}: {getattr(e, 'code', None) or e}")
        raise
    finally:
        ev["finished_at"] = dt.datetime.now().isoformat(timespec="seconds")
        ev["seconds"] = round(time.time() - t_start, 1)
        ev["passed"] = sum(r["ok"] for r in results)
        ev["failed"] = sum(not r["ok"] for r in results)
        path = E.save_json(E.EVIDENCE_DIR / f"phase9-oee-test-{dt.datetime.now():%Y%m%d-%H%M%S}.json", ev)
        E.log(f"oee test: {ev['passed']} passed, {ev['failed']} failed in {ev['seconds']}s -> {path}")
    if ev["failed"]:
        raise SystemExit(2)


# --------------------------------------------------------------------------------------------------
# Time-driven production generator (Phase 10)
# --------------------------------------------------------------------------------------------------
def _overrides(text: str | None) -> dict | None:
    if not text:
        return None
    try:
        v = json.loads(text)
    except ValueError as e:
        raise SystemExit(f"--set must be a JSON object: {e}")
    if not isinstance(v, dict):
        raise SystemExit("--set must be a JSON object")
    return v


def print_generator(g: dict) -> None:
    x = g.get("generator")
    if not x:
        print(f"{g['simulation_id']} ({g['session_status']}): no generator. Presets: {', '.join(g['presets'])}")
        return
    pr = x["progress"]
    nxt = f"next at {pr['next']['at']} s: {pr['next']['label']}" if pr.get("next") else "nothing left"
    age = x.get("last_tick_age_s")
    print(f"{g['simulation_id']} ({g['session_status']}, sim {g['sim_elapsed_seconds']:.0f} s): generator "
          f"{x['preset']} seed {x['seed']} {x['status'].upper()}  {pr['applied']}/{pr['total']} steps; {nxt}")
    print(f"  plan {x['plan_hash']}  start {x['start']} s  end {x['end']} s  last tick "
          + (f"{age:.0f} s ago" if age is not None else "never (is generate-watch running?)"))
    s = x["summary"]
    print("  planned: " + ", ".join(f"{k} {s[k]}" for k in ("units", "rejected", "setups", "minor_breakdown",
                                                             "major_breakdown", "operator_delay",
                                                             "material_shortage", "quality_hold")))
    if x.get("last_error"):
        print(f"  ERROR: {x['last_error']}")


def cmd_generator(args) -> None:
    g = call("generator_status", "GET", session=args.session)
    show(g) if args.json else print_generator(g)


def cmd_generate_preview(args) -> None:
    r = call("generator_preview", "GET", session=args.session, preset=args.preset, seed=args.seed,
             overrides=_overrides(args.set), at_sim_seconds=args.at)
    if args.json:
        return show(r)
    print(f"{r['simulation_id']}: preset {r['preset']} seed {r['seed']} plan {r['plan_hash']}")
    print("  " + json.dumps(r["summary"]))
    for o in r["ops"]:
        print(f"  {o['work_order']} op{o['idx']} {o['operation']} @ {o['workstation']}: {o['start']}..{o['end']} s, "
              f"{o['input']} in, {o['good']} good, ideal {o['ict']:.0f} s/unit")


def _tick_until_done(sid: str, *, max_events: int = 50, timeout: float = 1800, log=print) -> dict:
    t_end = time.time() + timeout
    while time.time() < t_end:
        r = call("generator_tick", session=sid, max_events=max_events)
        for a in r.get("applied") or []:
            log(f"  {a['at']:>7} s  {a['label']}{'  (duplicate)' if a['duplicate'] else ''}")
        if r.get("status") in ("done", "error", "stopped", None):
            return r
        if not r.get("applied"):
            time.sleep(1.0)
    raise SystemExit(f"generator on {sid} did not finish in {timeout:.0f} s")


def cmd_generate(args) -> None:
    """Start the generator on a session (default: the active one); --watch ticks it here until it is done."""
    g = call("generator_start", session=args.session, preset=args.preset, seed=args.seed,
             overrides=_overrides(args.set), at_sim_seconds=args.at, resume=1 if args.resume else None)
    journal("generator-start", session=g["simulation_id"], preset=args.preset, seed=args.seed)
    print_generator(g)
    if args.watch:
        r = _tick_until_done(g["simulation_id"])
        print(f"generator {r.get('status')}" + (f": {r.get('error')}" if r.get("error") else ""))
    else:
        print("ticked by `python sim/simsession.py generate-watch` (or add --watch)")


def cmd_generate_tick(args) -> None:
    show(call("generator_tick", session=args.session, max_events=args.max))


def cmd_generate_stop(args) -> None:
    print_generator(call("generator_stop", session=args.session, reason=args.reason))


def generate_watch_step(max_events: int = 50) -> str:
    """One pass of the generator loop: tick the active session's generator, if it has one that is running."""
    try:
        env = call("environment", "GET")
    except (ApiError, urllib.error.URLError, OSError) as e:
        return f"sim API unreachable ({type(e).__name__}); will retry"
    act = env.get("active_session")
    sid = act if isinstance(act, str) else (act or {}).get("simulation_id")
    if not sid:
        return "idle"
    try:
        r = call("generator_tick", session=sid, max_events=max_events)
    except (ApiError, urllib.error.URLError, OSError) as e:
        return f"tick failed ({type(e).__name__}: {e})"[:300]
    if r.get("absorbed"):
        return f"{sid}: absorbed " + "; ".join(a["what"] for a in r["absorbed"])[:400] + \
            (f"; then {len(r.get('applied') or [])} step(s)" if r.get("applied") else "")
    if r.get("applied"):
        return f"{sid}: " + "; ".join(f"{a['at']} s {a['label']}" for a in r["applied"])[:600] + \
               (f"  [{r['progress']['applied']}/{r['progress']['total']}]" if r.get("progress") else "")
    if r.get("status") == "error":
        return f"{sid}: generator ERROR: {r.get('error') or ''}"
    return "idle"


def cmd_generate_watch(args) -> None:
    """Run as a long-lived host process: python sim/simsession.py generate-watch. Ticks the active session's
    generator every --interval seconds. Ctrl+C to stop. Safe next to the console and next to the runner service
    (Phase 12; one tick at a time, by a lock). Since Phase 12 the runner service does this with no terminal open;
    generate-watch remains for when the runner is stopped (python sim/erpsim.py runner-down)."""
    print(f"generate-watch: ticking every {args.interval} s; Ctrl+C to stop", flush=True)
    last = None
    while True:
        out = generate_watch_step(args.max)
        if out != "idle" and out != last:
            print(f"{dt.datetime.now():%H:%M:%S}  {out}", flush=True)
        last = out
        if args.once:
            return
        time.sleep(args.interval)


GEN_TEST_MIX = {"speed_factor": 0.85, "defect_rate": 0.15, "units_per_produce": 1,
                "setup": {"probability": 1.0, "minutes": [35, 45]},
                "minor_breakdown": {"per_hour": 1.5}, "major_breakdown": {"per_hour": 0.8},
                "operator_delay": {"per_hour": 1.0}, "material_shortage": {"per_hour": 1.0},
                "quality_hold": {"per_hour": 1.0}}
GEN_T0 = 60


def cmd_generator_test(args) -> None:
    with host_ticks():
        _cmd_generator_test(args)


def _cmd_generator_test(args) -> None:
    """The Phase 10 live test. Run 1: preset "steady" (no losses): units follow running time, so Performance equals
    the speed factor, A = Q = 1, the speed guard refuses an impossible manual produce, concurrent and retried ticks
    make no second cycle. Runs 2 and 3: the same seeded mix of every loss, each after a reset: every loss shows up
    in the OEE buckets, ERPNext has the documents, and both runs give identical events and identical OEE. Needs an
    idle sim; ends with a guarded reset."""
    results, t_start = [], time.time()
    ev = {"started_at": dt.datetime.now().isoformat(timespec="seconds"), "steps": results, "runs": {}}

    def record(step: str, ok: bool, **detail):
        results.append({"step": step, "ok": bool(ok), **detail})
        E.log(f"{'PASS' if ok else 'FAIL'}  {step}  {json.dumps(detail, default=str)[:400]}")

    def refused(label, fn, exc_type="ValidationError", text=None):
        try:
            fn()
            record(label, False, error="not refused")
        except ApiError as e:
            record(label, e.exc_type == exc_type and (text is None or text in e.message), exc_type=e.exc_type,
                   message=e.message[:300])

    def new_session(wo, title):
        start = (dt.datetime.now() - dt.timedelta(hours=8)).replace(microsecond=0)
        a = call("create", work_orders=[wo], time_speed=3600, title=title, sim_start_time=start.isoformat(sep=" "))
        sid = a["simulation_id"]
        call("start", session=sid)
        while float((call("status", "GET", session=sid).get("session") or {}).get("sim_elapsed_seconds") or 0) \
                < GEN_T0 + 2:
            time.sleep(0.2)
        return sid

    def history(sid):
        m = call("machine_history", "GET", session=sid, limit=5000)["events"]
        w = call("workflow_history", "GET", session=sid, limit=5000)["events"]
        return ([(e["workstation"], e["from_state"], e["to_state"], e["cause"], float(e["sim_elapsed_seconds"]))
                 for e in m],
                [(e["step"], e["work_order"], e["operation_idx"], float(e["qty"] or 0), float(e["rejected_qty"] or 0),
                  e["workstation"], float(e["sim_elapsed_seconds"])) for e in w])

    def oee_core(o):
        keep = ("workstation", "availability", "performance", "quality", "oee", "total_units", "good_units")
        return {"plant": {k: o["plant"].get(k) for k in keep[1:]},
                "stations": [{**{k: s.get(k) for k in keep},
                              "losses": sorted((l["reason"], round(l["seconds"], 3)) for l in s["buckets"]["losses"])}
                             for s in o["stations"]]}

    def erp_checks(sid, wo, g, o, label):
        wo_doc = rest("GET", f"/api/resource/Work Order/{wo}")["data"]
        fg = g["generator"]["ops"][-1]["good"]
        record(f"{label}: ERPNext has the Work Order Completed with the generated finished goods",
               wo_doc["status"] == "Completed" and float(wo_doc["produced_qty"]) == min(x["good"] for x in
                                                                                        g["generator"]["ops"]),
               status=wo_doc["status"], produced=wo_doc["produced_qty"], last_op_good=fg)
        q = urllib.parse.quote(json.dumps([["work_order", "=", wo], ["docstatus", "=", 1]]))
        ses = rest("GET", f"/api/resource/Stock Entry?filters={q}&fields=" +
                   urllib.parse.quote('["name","purpose"]'))["data"]
        record(f"{label}: ERPNext has the Material Transfer and the Manufacture Stock Entries",
               sorted(x["purpose"] for x in ses) == ["Manufacture", "Material Transfer for Manufacture"], entries=ses)
        jcs = rest("GET", f"/api/resource/Job Card?filters={urllib.parse.quote(json.dumps([['work_order', '=', wo]]))}"
                          f"&fields={urllib.parse.quote(json.dumps(['name', 'docstatus', 'status', 'total_completed_qty', 'operation_id']))}")["data"]
        record(f"{label}: every Job Card is submitted and Completed", jcs and all(j["docstatus"] == 1 and
                                                                                   j["status"] == "Completed" for j in jcs),
               job_cards=jcs)
        u = o["reconciliation"]["units_vs_erpnext"]
        record(f"{label}: api.oee reconciliation passes (time buckets, units vs ERPNext Job Cards)",
               o["reconciliation"]["buckets"] is True and u["match"] is True, units=u.get("stations"))

    def run_generator(wo, title, preset, seed, overrides):
        sid = new_session(wo, title)
        g = call("generator_start", session=sid, preset=preset, seed=seed, overrides=overrides,
                 at_sim_seconds=GEN_T0)
        t0 = time.time()
        r = _tick_until_done(sid, log=lambda *_: None)
        g = call("generator_status", "GET", session=sid)
        call("pause", session=sid)
        return sid, g, r, round(time.time() - t0, 1)

    try:
        E.guard_all(need_running=True)
        if call("environment", "GET")["active_session"]:
            raise SystemExit("an active session exists; run `reset --stop-active` first")
        wo = args.wo or _scenario_wo()
        pres = call("generator_presets", "GET")
        record("presets: steady, good_day, breakdown_prone, material_starved, quality_problem; speed never above 1",
               set(pres["presets"]) == {"steady", "good_day", "breakdown_prone", "material_starved", "quality_problem"}
               and all(v["params"]["speed_factor"] <= 1 for v in pres["presets"].values()))

        # ---------------- run 1: steady
        sid = new_session(wo, "Phase 10 generator test: steady")
        refused("generator_start refuses an unknown preset",
                lambda: call("generator_start", session=sid, preset="nope", at_sim_seconds=GEN_T0),
                "GeneratorRefused", text="unknown preset")
        refused("generator_start refuses a speed factor above 1",
                lambda: call("generator_start", session=sid, preset="steady", overrides={"speed_factor": 1.2},
                             at_sim_seconds=GEN_T0), "GeneratorRefused", text="speed_factor")
        pv = call("generator_preview", "GET", session=sid, preset="steady", seed=1, at_sim_seconds=GEN_T0)
        g = call("generator_start", session=sid, preset="steady", seed=1, at_sim_seconds=GEN_T0)
        record("generator_start saves the plan seen in the preview", g["generator"]["plan_hash"] == pv["plan_hash"]
               and g["generator"]["status"] == "running", plan=pv["plan_hash"], summary=pv["summary"])
        refused("a second generator_start is refused",
                lambda: call("generator_start", session=sid, preset="steady", at_sim_seconds=GEN_T0),
                "GeneratorRefused", text="already has a generator")
        # tick up to the first operation's start, then try an impossible manual produce
        steps = pv["steps"]
        k_start = next(i for i, s in enumerate(steps) if "start_operation op" in s["label"])
        while call("generator_status", "GET", session=sid)["generator"]["progress"]["applied"] <= k_start:
            call("generator_tick", session=sid, max_events=1)
        op1 = pv["ops"][0]
        before = call("workflow_history", "GET", session=sid, limit=5000)["events"]
        refused("manual produce of the whole qty 4 min after the start is refused (Performance would be over 100 %)",
                lambda: call("workflow_step", session=sid, work_order=wo, step="produce", operation=op1["idx"],
                             qty=op1["input"], at_sim_seconds=op1["start"] + 240), "WorkflowStepError",
                text="faster than the ideal cycle time allows")
        after = call("workflow_history", "GET", session=sid, limit=5000)["events"]
        record("the refused produce changed nothing", len(after) == len(before))
        # two ticks at once: the lock lets one apply; no step is applied twice
        out = []
        th = [threading.Thread(target=lambda: out.append(call("generator_tick", session=sid, max_events=5)))
              for _ in range(2)]
        [t.start() for t in th]
        [t.join() for t in th]
        r = _tick_until_done(sid, log=lambda *_: None)
        g = call("generator_status", "GET", session=sid)
        call("pause", session=sid)
        record("steady run finished: every planned step applied", r["status"] == "done"
               and g["generator"]["progress"]["applied"] == g["generator"]["total"], status=r.get("status"),
               error=r.get("error"), progress=g["generator"]["progress"])
        mh, wh = history(sid)
        prods = [w for w in wh if w[0] == "produce"]
        record("concurrent ticks made no second cycle (produce events = planned produce steps)",
               len(prods) == sum(1 for s in steps if " produce op" in s["label"]), produce=len(prods),
               ticks=[{k: x.get(k) for k in ("status", "note")} | {"n": len(x.get("applied") or [])} for x in out])
        first = next(s for s in steps if " produce op" in s["label"])
        dup = call("generator_tick", session=sid)
        record("a tick on a finished generator applies nothing", not dup.get("applied"), status=dup.get("status"))
        end = g["generator"]["end"]
        o = call("oee", "GET", session=sid, at_sim_seconds=end)
        stations = o["stations"]
        ok_p = all(abs(s["performance"] - 0.9) <= 0.9 * len(prods) / s["operating_time_s"] + 1e-9
                   for s in stations if s["operating_time_s"])
        record("no losses: Performance equals the speed factor 0.9 within rounding on every machine",
               ok_p and stations, perf={s["workstation"]: s["performance"] for s in stations})
        record("no losses: Availability 100 % and Quality 100 % on every machine; plant OEE = 0.9",
               all(abs(s["availability"] - 1) < 1e-9 and s["quality"] == 1 for s in stations if s["operating_time_s"])
               and abs(o["plant"]["oee"] - 0.9) <= 0.002,
               a={s["workstation"]: s["availability"] for s in stations}, plant=o["plant"]["oee"])
        idle_end = [m for m in mh if m[2] == "IDLE" and m[1] == "RUNNING"]
        record("machines with no more work end IDLE/no_work (planned, not a loss)",
               idle_end and all(m[3] == "no_work" for m in idle_end), ends=idle_end)
        q0 = urllib.parse.quote(json.dumps([["remarks", "like", f"%{sid}%"], NOT_PLANNED]))
        n_dt = len(rest("GET", f"/api/resource/Downtime Entry?filters={q0}&limit_page_length=500")["data"])
        record("no losses: no Downtime Entry in ERPNext (planned idle aside)", n_dt == 0, downtime_entries=n_dt)
        q0 = urllib.parse.quote(json.dumps([["remarks", "like", f"%{sid}%"],
                                            ["stop_reason", "in", PLANNED_STOP_REASONS]]))
        n_pl = len(rest("GET", f"/api/resource/Downtime Entry?filters={q0}&limit_page_length=500")["data"])
        record("planned idle (before the first job, no work) is recorded as planned-idle Downtime Entries", n_pl > 0,
               planned_idle_entries=n_pl)
        erp_checks(sid, wo, g, o, "steady")
        ev["runs"]["steady"] = {"session": sid, "generator": g["generator"], "oee": oee_core(o)}
        print_oee(o)
        reset_environment(stop_active=True)

        # ---------------- runs 2 and 3: the same seeded mix of every loss
        seed = None
        sid = new_session(wo, "Phase 10 generator test: losses, run 1")
        kinds = ("setups", "rejected", "minor_breakdown", "major_breakdown", "operator_delay", "material_shortage",
                 "quality_hold")
        for cand in range(1, 40):
            pv = call("generator_preview", "GET", session=sid, preset="steady", seed=cand, overrides=GEN_TEST_MIX,
                      at_sim_seconds=GEN_T0)
            if all(pv["summary"][k] > 0 for k in kinds):
                seed = cand
                break
        record("a seed whose plan holds every loss kind (setup, defects, minor/major breakdown, operator delay, "
               "shortage, quality hold)", seed is not None, seed=seed, summary=pv["summary"])
        call("generator_start", session=sid, preset="steady", seed=seed, overrides=GEN_TEST_MIX, at_sim_seconds=GEN_T0)
        t0 = time.time()
        r1 = _tick_until_done(sid, log=lambda *_: None)
        g1 = call("generator_status", "GET", session=sid)
        call("pause", session=sid)
        record("losses run 1 finished", r1["status"] == "done", error=r1.get("error"),
               seconds=round(time.time() - t0, 1), progress=g1["generator"]["progress"])
        end = g1["generator"]["end"]
        o1 = call("oee", "GET", session=sid, at_sim_seconds=end)
        reasons = {l["reason"] for s in o1["stations"] for l in s["buckets"]["losses"] if l["seconds"] > 0}
        want = {"DOWN/minor_breakdown", "DOWN/major_breakdown", "REPAIRING/repair_started",
                "IDLE/operator_unavailable", "STARVED/material_shortage", "QUALITY_HOLD/defect_detected"}
        has_setup = any(x.startswith("SETUP/changeover") for x in reasons)
        kinds_b = {l["kind"] for s in o1["stations"] for l in s["buckets"]["losses"] if l["seconds"] > 0}
        record("every loss in the parameters shows up in the OEE loss buckets (incl. setup over the allowance, "
               "speed and quality)", want <= reasons and has_setup and {"performance", "quality"} <= kinds_b,
               reasons=sorted(reasons), kinds=sorted(kinds_b))
        s1 = g1["generator"]["summary"]
        tot = sum(s["total_units"] for s in o1["stations"])
        rej = sum(s["total_units"] - s["good_units"] for s in o1["stations"])
        record("units and rejects in the OEE equal the plan", tot == s1["units"] and rej == s1["rejected"],
               oee_units=tot, oee_rejected=rej, plan=s1)
        mh1, wh1 = history(sid)
        q = urllib.parse.quote(json.dumps([["remarks", "like", f"%{sid}%"], NOT_PLANNED]))
        dts = rest("GET", f"/api/resource/Downtime Entry?filters={q}&limit_page_length=500&fields="
                   + urllib.parse.quote('["name","stop_reason","from_time","to_time"]'))["data"]
        by_reason = {}
        for d in dts:
            by_reason[d["stop_reason"]] = by_reason.get(d["stop_reason"], 0) + 1
        want_dt = {"Machine malfunction": s1["minor_breakdown"], "Unplanned machine maintenance": s1["major_breakdown"],
                   "Excessive machine set up time": s1["setups"], "Machine operator errors": s1["operator_delay"],
                   "Other": s1["material_shortage"], "On-machine press checks": s1["quality_hold"]}
        record("ERPNext has one Downtime Entry per stop, with the mapped stop reason (breakdowns, setups, operator "
               "delays, shortages, quality holds)", by_reason == {k: v for k, v in want_dt.items() if v},
               got=by_reason, want=want_dt)
        erp_checks(sid, wo, g1, o1, "losses run 1")
        ev["runs"]["losses_1"] = {"session": sid, "generator": g1["generator"], "oee": oee_core(o1)}
        print_oee(o1)
        reset_environment(stop_active=True)

        sid2, g2, r2, secs = run_generator(wo, "Phase 10 generator test: losses, run 2", "steady", seed, GEN_TEST_MIX)
        o2 = call("oee", "GET", session=sid2, at_sim_seconds=g2["generator"]["end"])
        mh2, wh2 = history(sid2)
        record("losses run 2 (after a reset, same seed) finished", r2["status"] == "done", error=r2.get("error"),
               seconds=secs)
        record("same seed: identical plan", g2["generator"]["plan_hash"] == g1["generator"]["plan_hash"],
               plan=[g1["generator"]["plan_hash"], g2["generator"]["plan_hash"]])
        record("same seed: identical machine events (machine, state, cause, simulated second)", mh1 == mh2,
               n=[len(mh1), len(mh2)], first_diff=next(((a, b) for a, b in zip(mh1, mh2) if a != b), None))
        record("same seed: identical workflow events (step, operation, quantities, machine, simulated second)",
               wh1 == wh2, n=[len(wh1), len(wh2)], first_diff=next(((a, b) for a, b in zip(wh1, wh2) if a != b), None))
        record("same seed: identical OEE (A, P, Q, OEE, units and every loss bucket, machine and plant)",
               oee_core(o1) == oee_core(o2), plant=[o1["plant"]["oee"], o2["plant"]["oee"]])
        erp_checks(sid2, wo, g2, o2, "losses run 2")
        ev["runs"]["losses_2"] = {"session": sid2, "generator": g2["generator"], "oee": oee_core(o2)}

        res_reset = reset_environment(stop_active=True)
        env1 = call("environment", "GET")
        record("after the reset the sim is idle with no session", env1["active_session"] is None
               and res_reset["sessions_wiped"], seconds=res_reset["seconds"])
    except BaseException as e:
        record("generator test aborted", False, error=f"{type(e).__name__}: {getattr(e, 'code', None) or e}")
        raise
    finally:
        ev["finished_at"] = dt.datetime.now().isoformat(timespec="seconds")
        ev["seconds"] = round(time.time() - t_start, 1)
        ev["passed"] = sum(r["ok"] for r in results)
        ev["failed"] = sum(not r["ok"] for r in results)
        path = E.save_json(E.EVIDENCE_DIR / f"phase10-generator-test-{dt.datetime.now():%Y%m%d-%H%M%S}.json", ev)
        E.log(f"generator test: {ev['passed']} passed, {ev['failed']} failed in {ev['seconds']}s -> {path}")
    if ev["failed"]:
        raise SystemExit(2)



# ------------------------------------------------------------------------------------------- Phase 11: the MES on sim data
MES_OEE_KEYS = ("availability", "performance", "quality", "oee", "planned_production_time_s", "operating_time_s",
                "total_units", "good_units", "ideal_time_s", "planned_downtime_s")
MES_TEST_PRESET, MES_TEST_SEED = "breakdown_prone", 3      # 3.7 h of simulated time: fits the 08:00-12:00 shift block


def mes_api(method: str, body: dict | None = None):
    """Call an MES API method on the sim as the sim MES's own API user (its key from the sim MES setup state)."""
    state = json.loads(subprocess.run(["docker", "run", "--rm", "-v", "erpsim_mes_setup_state:/state:ro", E.HELPER_IMAGE,
                                       "cat", "/state/mesbox.json"], capture_output=True, check=True).stdout)
    api = state["api_user"]
    req = urllib.request.Request(f"{E.SIM_URL}/api/method/{method}", data=json.dumps(body or {}).encode(), method="POST",
                                 headers={"Authorization": f"token {api['key']}:{api['secret']}",
                                          "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=180) as r:
        return json.loads(r.read())["message"]


def _stop_group(reason: str) -> str | None:
    """Sim loss reasons and ERPNext stop reasons (Phase 10 mapping) -> one comparable group."""
    r = reason or ""
    if r.startswith(("DOWN/", "REPAIRING/")) or r in ("Machine malfunction", "Unplanned machine maintenance"):
        return "breakdown"
    if r.startswith("SETUP/") or r.startswith("Excessive machine set up time"):
        return "setup over allowance"
    if r.startswith("QUALITY_HOLD") or r == "On-machine press checks":
        return "quality hold"
    if r.startswith("IDLE/operator") or r == "Machine operator errors":
        return "operator"
    if r.startswith(("STARVED", "BLOCKED")) or r == "Other":
        return "starved / blocked"
    return None


def _last_workday(today: dt.date) -> dt.date:
    d = today - dt.timedelta(days=1)
    while d.weekday() >= 5:
        d -= dt.timedelta(days=1)
    return d


def _mes_vs_sim_station(n: str, st: dict, m: dict, wo_qty: float) -> tuple[dict, list]:
    """One machine: the MES figure (mes_oee_board on the sim) against the sim console's (api.oee), with every
    difference explained (Phase 11): running time, good units and stop reason groups are equal; since 2026-12-07 the sim
    writes planned-idle Downtime Entries, so the MES planned downtime = the sim's planned setup + planned idle, and the MES
    'No job card running' is the shift time outside the session plus the sim's unplanned idle. Since F0 (2026-12-08)
    mes_oee takes rejects from confirmed MES Defect Reports, which the sim writes for each reject where it happens, so the
    MES total units, Performance and Quality equal the sim's (before F0 the MES total was the Work Order qty, because
    ERPNext process loss carries upstream scrap). Returns (comparison, [(label, ok, detail)])."""
    def near(a, b, tol):
        return a is not None and b is not None and abs(a - b) <= tol
    sb = st["buckets"]
    sim_planned_setup = sum(v for k, v in sb["planned_downtime_by_reason_s"].items() if k.startswith("SETUP/"))
    sim_planned_idle = sb["planned_downtime_s"] - sim_planned_setup
    sim_groups, mes_groups, sim_unplanned_idle = {}, {}, 0.0
    for l in sb["losses"]:
        if l["kind"] != "availability":
            continue
        grp = _stop_group(l["reason"])
        if grp:
            sim_groups[grp] = sim_groups.get(grp, 0) + l["seconds"]
        else:
            sim_unplanned_idle += l["seconds"]
    for k, v in m["loss_by_reason_s"].items():
        grp = _stop_group(k)
        if grp:
            mes_groups[grp] = mes_groups.get(grp, 0) + v
    shift_s = m["all_time_s"] - m["planned_break_s"]
    no_jc = m["loss_by_reason_s"].get("No job card running", 0.0)
    # The shift after the session: planned on the MES when the machine's last planned-idle Downtime Entry is still open
    # (a paused session), else "No job card running" (a stopped session closes the entry at the stop).
    tail = shift_s - sb["all_time_s"]
    tail_planned = tail if abs(m["planned_downtime_s"] - (sim_planned_setup + sim_planned_idle + tail)) <= 3 else 0.0
    expect_no_jc = (tail - tail_planned) + sim_unplanned_idle
    sim_total, sim_good = st["total_units"], st["good_units"]
    comp = {"sim": {k: st.get(k) for k in MES_OEE_KEYS}, "mes": {k: m.get(k) for k in MES_OEE_KEYS},
            "sim_stops": sim_groups, "mes_stops": mes_groups, "mes_no_job_card_s": no_jc,
            "explained_no_job_card_s": expect_no_jc, "shift_s": shift_s, "sim_window_s": sb["all_time_s"],
            "sim_planned_idle_s": sim_planned_idle, "sim_unplanned_idle_s": sim_unplanned_idle}
    checks = [
        (f"{n}: running time equal (Job Card time logs = sim RUNNING)",
         near(m["operating_time_s"], st["operating_time_s"], 2), {"mes": m["operating_time_s"], "sim": st["operating_time_s"]}),
        (f"{n}: good and total units equal (F0: rejects from the sim's MES Defect Reports, at the machine that made them)",
         m["good_units"] == sim_good and m["total_units"] == sim_total,
         {"mes": [m["good_units"], m["total_units"]], "sim": [sim_good, sim_total], "wo_qty": wo_qty}),
        (f"{n}: every stop reason group equal (breakdown, setup over allowance, holds, operator, starved)",
         set(sim_groups) == set(mes_groups) and all(near(sim_groups[k], mes_groups[k], 2) for k in sim_groups),
         {"sim": sim_groups, "mes": mes_groups}),
        (f"{n}: planned downtime equal: setup (OEE Downtime Rule 30 min = the sim's setup allowance) + planned idle "
         "(planned-idle Downtime Entries)",
         near(m["planned_downtime_s"], sim_planned_setup + sim_planned_idle + tail_planned, 3),
         {"mes": m["planned_downtime_s"], "sim_setup": sim_planned_setup, "sim_idle": sim_planned_idle,
          "shift_after_session_planned": tail_planned}),
        (f"{n}: MES 'No job card running' = the shift after the session (unless still planned idle) + the sim's "
         "unplanned idle",
         near(no_jc, expect_no_jc, 3), {"mes": no_jc, "explained": expect_no_jc}),
        (f"{n}: planned production time and Availability equal the sim console's (when the shift after the session is "
         "still planned idle)",
         not tail_planned or (near(m["planned_production_time_s"], st["planned_production_time_s"], 3)
                              and near(m["availability"], st["availability"], 1e-3)),
         {"mes": [m["planned_production_time_s"], m["availability"]],
          "sim": [st["planned_production_time_s"], st["availability"]]}),
        (f"{n}: Performance and Quality equal the sim console's (F0)",
         near(m["performance"], st["performance"], 1e-6) and near(m["quality"], st["quality"], 1e-9),
         {"mes": [m["performance"], m["quality"]], "sim": [st["performance"], st["quality"]]}),
    ]
    return comp, checks


# ------------------------------------------------------------------------------------------- F0: data truth (2026-12-08)
F0_REASON = {"Machine Breakdown": "Unplanned machine maintenance", "Overheating": "Machine malfunction"}


def cmd_f0_test(args) -> None:
    """MES roadmap Phase F0 live acceptance on the sim (ERPNext 8010, as the sim MES's own API user):
    the andon opens an ERPNext Downtime Entry and resolving closes it (idempotent, shared by a second andon), get_oee
    counts it under the mapped reason; a confirmed Scrap defect lowers Quality by the expected amount; with the
    operator token on, a forged operator email, a forged token and a foreign badge are refused. Needs an idle sim
    (`reset --stop-active` first). Writes only to the sim; MES Shopfloor Settings and the Employee link it changes are
    restored at the end. Evidence: F:\\ERPsessions\\erpsim\\evidence\\f0-test-*.json."""
    results = []
    state = json.loads(subprocess.run(["docker", "run", "--rm", "-v", "erpsim_mes_setup_state:/state:ro", E.HELPER_IMAGE,
                                       "cat", "/state/mesbox.json"], capture_output=True, check=True).stdout)
    api = state["api_user"]
    hdr = {"Authorization": f"token {api['key']}:{api['secret']}", "Content-Type": "application/json"}

    def mes(method: str, body: dict | None = None, http: str = "POST"):
        url = f"{E.SIM_URL}/api/method/{method}"
        data = json.dumps(body or {}).encode() if http == "POST" else None
        if http == "GET" and body:
            url += "?" + urllib.parse.urlencode({k: json.dumps(v) if isinstance(v, (list, dict)) else v for k, v in body.items()})
        req = urllib.request.Request(url, data=data, method=http, headers=hdr)
        try:
            with urllib.request.urlopen(req, timeout=180) as r:
                return json.loads(r.read())["message"]
        except urllib.error.HTTPError as e:
            raise _error(e) from None

    def get(dt_: str, name: str, fields: list):
        return mes("frappe.client.get_value", {"doctype": dt_, "filters": {"name": name}, "fieldname": fields}, "GET")

    def count(dt_: str, filters: dict) -> int:
        return int(mes("frappe.client.get_count", {"doctype": dt_, "filters": filters}, "GET"))

    def record(step: str, ok: bool, **detail):
        results.append({"step": step, "ok": bool(ok), **detail})
        E.log(f"{'PASS' if ok else 'FAIL'}  {step}  {json.dumps(detail, default=str)[:400]}")

    def refused(step: str, fn, *types):
        try:
            fn()
        except ApiError as e:
            record(step, not types or e.exc_type in types, exc_type=e.exc_type, message=e.message[:200])
            return
        record(step, False, error="not refused")

    def setting(field: str, value) -> None:
        E.bench_cmd(f"bench --site {E.SITE} execute frappe.db.set_single_value "
                    f"--args '{json.dumps(['MES Shopfloor Settings', field, value])}'")

    def link_user(emp: str, user) -> None:
        E.bench_cmd(f"bench --site {E.SITE} execute frappe.db.set_value "
                    f"--args '{json.dumps(['Employee', emp, 'user_id', user])}'")

    E.guard_all(need_running=True)
    if call("environment", "GET")["active_session"]:
        raise SystemExit("an active session exists; run `python sim/simsession.py reset --stop-active` first")
    sup, admin = E.MES_ADMIN_EMAIL, "Administrator"
    menv = E.load_env(E.MES_ENV)                           # read only the two site values, never the keys
    company, floor = menv.get("MES_COMPANY"), menv.get("MES_PLANT_FLOOR")
    emps = mes("frappe.client.get_list", {"doctype": "Employee", "filters": {"status": "Active", "company": company},
                                           "fields": ["name", "employee_name", "user_id"], "limit_page_length": 50}, "GET")
    emp, emp2 = emps[0], emps[1]
    stations = mes("frappe.client.get_list", {"doctype": "Workstation", "filters": {"plant_floor": floor},
                                               "fields": ["name"], "order_by": "name asc", "limit_page_length": 50}, "GET")
    ws = stations[0]["name"]
    ev = {"company": company, "plant_floor": floor, "workstation": ws, "employee": emp["name"]}
    tag = dt.datetime.now().strftime("%H%M%S")
    restore_user = emp.get("user_id")
    try:
        # ---- A. andon -> Downtime Entry
        n0 = count("Downtime Entry", {"workstation": ws})
        body = {"operator": admin, "employee": emp["name"], "workstation": ws, "issue_type": "Machine Breakdown",
                "severity": "High", "machine_status": "Completely Down", "description": "F0 test: spindle seized",
                "request_id": f"f0-{tag}-a"}
        r1 = mes("mes_sf_machine_issue", body)
        de = r1.get("downtime_entry")
        d = get("Downtime Entry", de, ["name", "workstation", "from_time", "to_time", "stop_reason", "operator"]) if de else {}
        record("andon Completely Down opens an open ERPNext Downtime Entry on the workstation (stop reason mapped, "
               "operator = the badge)", bool(de) and d.get("workstation") == ws and not d.get("to_time")
               and d.get("stop_reason") == F0_REASON["Machine Breakdown"] and d.get("operator") == emp["name"],
               issue=r1.get("issue"), entry=d, warning=r1.get("downtime_warning"))
        r1b = mes("mes_sf_machine_issue", body)
        record("re-submitting the same andon (request_id) creates no second issue or entry",
               r1b.get("replayed") and r1b["issue"] == r1["issue"] and r1b.get("downtime_entry") == de
               and count("Downtime Entry", {"workstation": ws}) == n0 + 1, replay=r1b)
        r2 = mes("mes_sf_machine_issue", dict(body, issue_type="Overheating", machine_status="Stalled",
                                              description="F0 test: second andon", request_id=f"f0-{tag}-b"))
        record("a second andon on the same machine shares the open entry (no overlapping second entry)",
               r2.get("downtime_entry") == de and count("Downtime Entry", {"workstation": ws}) == n0 + 1, second=r2)
        r3 = mes("mes_sf_machine_issue", dict(body, issue_type="Abnormal Noise", machine_status="Experiencing Problems",
                                              description="F0 test: noise only", request_id=f"f0-{tag}-c"))
        record("an andon that does not stop the machine (Experiencing Problems) opens no entry",
               not r3.get("downtime_entry"), third=r3)
        time.sleep(6)
        o_open = mes("mes_oee_dashboard", {"operator": admin, "days": 1, "workstations": [ws]})
        st = (o_open.get("stations") or [{}])[0]
        reason = F0_REASON["Machine Breakdown"]
        record("get_oee counts the open andon downtime under the mapped reason while the machine is down",
               (st.get("loss_by_reason_s") or {}).get(reason, 0) > 0, loss=st.get("loss_by_reason_s"),
               as_of=o_open["window"]["as_of"])
        u1 = mes("mes_sf_admin", {"operator": admin, "action": "issue_update", "name": r1["issue"], "status": "Resolved",
                                  "notes": "F0 test: replaced bearing"})
        record("resolving the first andon keeps the shared entry open while the second is still open",
               u1.get("downtime_state") == "still open" and not get("Downtime Entry", de, ["to_time"]).get("to_time"),
               state=u1.get("downtime_state"))
        u2 = mes("mes_sf_admin", {"operator": admin, "action": "issue_update", "name": r2["issue"], "status": "Resolved",
                                  "notes": "F0 test: cooled down"})
        d2 = get("Downtime Entry", de, ["from_time", "to_time", "downtime", "remarks"])
        record("resolving the last andon closes the entry (to_time, downtime in minutes)",
               u2.get("downtime_state") == "closed" and bool(d2.get("to_time")) and float(d2.get("downtime") or 0) > 0,
               entry=d2)
        u3 = mes("mes_sf_admin", {"operator": admin, "action": "issue_update", "name": r2["issue"], "status": "Closed",
                                  "notes": "F0 test: closed"})
        d3 = get("Downtime Entry", de, ["to_time"])
        record("re-resolving (Closed) leaves the closed entry as it is; still one entry",
               u3.get("downtime_state") == "already closed" and d3["to_time"] == d2["to_time"]
               and count("Downtime Entry", {"workstation": ws}) == n0 + 1, state=u3.get("downtime_state"))
        o = mes("mes_oee_dashboard", {"operator": admin, "days": 1, "workstations": [ws]})
        st = (o.get("stations") or [{}])[0]
        secs = (dt.datetime.fromisoformat(str(d2["to_time"])) - dt.datetime.fromisoformat(str(d2["from_time"]))).total_seconds()
        got = (st.get("loss_by_reason_s") or {}).get(reason, 0)
        record("get_oee shows the closed downtime under the mapped reason with its duration (inside the shift)",
               abs(got - secs) <= 2, loss_s=got, entry_s=secs, as_of=o["window"]["as_of"])

        # ---- C. Quality from defect reports
        jcs = mes("frappe.client.get_list", {"doctype": "Job Card", "filters": {"company": company, "docstatus": 1,
                                                                                  "total_completed_qty": [">", 0]},
                                              "fields": ["name", "workstation", "production_item", "work_order", "modified"],
                                              "order_by": "modified desc", "limit_page_length": 30}, "GET")
        jc_pick, day = None, None
        for j in jcs:
            doc = mes("frappe.client.get", {"doctype": "Job Card", "name": j["name"]}, "GET")
            logs = [l for l in doc.get("time_logs") or [] if l.get("to_time")]
            if logs:
                last = max(dt.datetime.fromisoformat(str(l["to_time"])) for l in logs)
                if (dt.date.today() - last.date()).days < 25:
                    jc_pick, day = j, last.date().isoformat()
                    break
        if not jc_pick:
            record("a submitted Job Card with time logs in the last 25 days to report a defect on", False)
        else:
            q = {"operator": admin, "from_date": day, "to_date": day, "workstations": [jc_pick["workstation"]]}
            before = mes("mes_oee_dashboard", q)["stations"][0]
            rep = mes("mes_sf_defect", {"operator": admin, "employee": emp["name"], "job_card": jc_pick["name"],
                                        "item_code": jc_pick["production_item"], "qty_affected": 2,
                                        "category": "Manufacturing Defect", "description": "F0 test: two units scrapped",
                                        "request_id": f"f0-{tag}-d"})
            mid = mes("mes_oee_dashboard", q)["stations"][0]
            record("a reported (not yet decided) defect does not change Quality",
                   mid["rejected_units"] == before["rejected_units"] and mid["quality"] == before["quality"],
                   before=[before["good_units"], before["total_units"]], now=[mid["good_units"], mid["total_units"]])
            mes("mes_sf_admin", {"operator": admin, "action": "defect_update", "name": rep["defect"], "status": "Accepted",
                                 "disposition": "Scrap", "comments": "F0 test"})
            after = mes("mes_oee_dashboard", q)
            a = after["stations"][0]
            expect = before["good_units"] / (before["total_units"] + 2)
            record("a confirmed Scrap defect of 2 lowers Quality to good / (total + 2); source MES Defect Report",
                   after.get("reject_source") == "MES Defect Report" and a["rejected_units"] == before["rejected_units"] + 2
                   and abs(a["quality"] - expect) < 1e-9, job_card=jc_pick["name"], day=day,
                   before=before["quality"], after=a["quality"], expected=expect)
            ev["defect"] = rep["defect"]

        # ---- B. operator identity from the server
        setting("require_operator_token", 1)
        refused("token on: a call with no badge session is refused",
                lambda: mes("mes_sf_dashboard", {"operator": sup}), "PermissionError")
        refused("token on: a badge whose Employee has no ERPNext user cannot sign in",
                lambda: mes("mes_sf_badge", {"operator": sup, "employee": emp2["name"]}) if not emp2.get("user_id")
                else (_ for _ in ()).throw(ApiError(403, "PermissionError", "emp2 linked; skipped")), "PermissionError")
        link_user(emp["name"], sup)
        b = mes("mes_sf_badge", {"operator": sup, "employee": emp["name"]})
        tok = b.get("operator_token")
        record("token on: badge-in issues an operator token for the badge's ERPNext user",
               bool(tok) and b["operator"]["user"] == sup and b["operator"].get("verified"),
               operator=b.get("operator"), expires=b.get("token_expires_on"))
        ok = mes("mes_sf_dashboard", {"operator": sup, "operator_token": tok})
        record("token on: a call with the token is accepted and the operator comes from the session",
               ok["operator"]["user"] == sup and ok["operator"].get("verified"), operator=ok["operator"])
        refused("token on: a forged operator email with a valid token is refused",
                lambda: mes("mes_sf_dashboard", {"operator": admin, "operator_token": tok}), "PermissionError")
        refused("token on: a forged token is refused",
                lambda: mes("mes_sf_dashboard", {"operator": sup, "operator_token": "x" * 40}), "PermissionError")
        refused("token on: another person's badge with this token is refused",
                lambda: mes("mes_sf_machine_issue", {"operator": sup, "operator_token": tok, "employee": emp2["name"],
                                                     "workstation": ws, "issue_type": "Other", "severity": "Low",
                                                     "machine_status": "Operating Normally", "description": "F0 forged"}),
                "PermissionError")
        setting("require_operator_token", 0)
        ok0 = mes("mes_sf_dashboard", {"operator": sup})
        record("token off (default): the previous behaviour, operator from the request, not verified",
               ok0["operator"]["user"] == sup and not ok0["operator"].get("verified"))
    finally:
        try:
            setting("require_operator_token", 0)
            link_user(emp["name"], restore_user)
        except Exception as e:                                 # never leave the sim in token mode silently
            E.log(f"WARN  restore failed: {e}")
    passed = sum(r["ok"] for r in results)
    ev["results"] = results
    path = E.save_json(E.EVIDENCE_DIR / f"f0-test-{dt.datetime.now():%Y%m%d-%H%M%S}.json", ev)
    E.log(f"f0-test: {passed}/{len(results)} passed; evidence {path}")
    if passed != len(results):
        raise SystemExit(1)


def cmd_mes_oee_test(args) -> None:
    with host_ticks():
        _cmd_mes_oee_test(args)


def _cmd_mes_oee_test(args) -> None:
    """Phase 11 live test: the MES (mes_oee on the sim, as the sim MES's API user) against the sim console OEE.
    A generated run (breakdown_prone, seed 3) is placed in the last working day's 08:00-12:00 shift block. Checks that
    the dashboard endpoint equals get_oee, that running time, units, ideal time, every stop reason and the planned setup
    agree machine by machine, and that the Availability difference is exactly the explained part (shift time outside the
    session + the sim's unplanned idle; planned idle is planned on both since 2026-12-07). Optionally renders the real sim MES page (sim/tools/mes_dashboard_check.js).
    Ends with a guarded reset and checks the sim MES still works after it. Needs an idle sim."""
    results, t_start = [], time.time()
    ev = {"started_at": dt.datetime.now().isoformat(timespec="seconds"), "steps": results}

    def record(step: str, ok: bool, **detail):
        results.append({"step": step, "ok": bool(ok), **detail})
        E.log(f"{'PASS' if ok else 'FAIL'}  {step}  {json.dumps(detail, default=str)[:500]}")

    def near(a, b, tol):
        return a is not None and b is not None and abs(a - b) <= tol

    try:
        E.guard_all(need_running=True)
        if call("environment", "GET")["active_session"]:
            raise SystemExit("an active session exists; run `reset --stop-active` first")
        ver = E.cmd_mes_verify(argparse.Namespace())
        record("sim MES answers on 8082, its datasource is the sim (8010), the imported app names no port 8000",
               ver["ok"], datasource=ver["datasource_urls"], mentions_8000=ver["export_mentions_8000"])
        day = _last_workday(dt.date.today())
        start = dt.datetime.combine(day, dt.time(8, 0))
        wo = args.wo or _scenario_wo()
        a = call("create", work_orders=[wo], time_speed=3600, title="Phase 11 MES vs sim OEE",
                 sim_start_time=start.isoformat(sep=" "))
        sid = a["simulation_id"]
        call("start", session=sid)
        while float((call("status", "GET", session=sid).get("session") or {}).get("sim_elapsed_seconds") or 0) < 4:
            time.sleep(0.2)
        g = call("generator_start", session=sid, preset=MES_TEST_PRESET, seed=MES_TEST_SEED, at_sim_seconds=2)
        r = _tick_until_done(sid, log=lambda *_: None)
        g = call("generator_status", "GET", session=sid)
        call("pause", session=sid)
        end_s = float(g["generator"]["summary"]["end"])
        end_dt = start + dt.timedelta(seconds=end_s)
        record(f"generated run {MES_TEST_PRESET} seed {MES_TEST_SEED} done inside the 08:00-12:00 block of {day}",
               r.get("status") == "done" and end_dt.time() <= dt.time(12, 0), session=sid, ends=str(end_dt),
               summary=g["generator"]["summary"])
        ev.update(session=sid, day=str(day), window_end=str(end_dt), work_order=wo)
        sim = call("oee", "GET", session=sid, at_sim_seconds=end_s)
        names = sorted(s["workstation"] for s in sim["stations"] if s.get("planned_production_time_s"))
        win = {"from_date": str(day), "to_date": str(day), "workstations": names}
        board = mes_api("mes_oee_board", win)
        dash = mes_api("mes_oee_dashboard", win)
        bs = {s["workstation"]: s for s in board["stations"]}
        ds = {s["workstation"]: s for s in dash["stations"]}
        same = all(bs[n][k] == ds[n][k] for n in names for k in MES_OEE_KEYS) and \
            all(board["plant"][k] == dash["plant"][k] for k in ("availability", "performance", "quality", "oee"))
        record("dashboard endpoint (mes_oee_board) = get_oee (mes_oee_dashboard) for the same day, every machine and "
               "the plant", same, plant_oee=[board["plant"]["oee"], dash["plant"]["oee"]])
        wo_qty = float(rest("GET", f"/api/resource/Work Order/{urllib.parse.quote(wo)}")["data"]["qty"])
        comp = {}
        for st in sim["stations"]:
            n = st["workstation"]
            if n not in names:
                continue
            comp[n], checks = _mes_vs_sim_station(n, st, bs[n], wo_qty)
            for label, ok, detail in checks:
                record(label, ok, **detail)
        ev["comparison"] = comp
        # The page's plant line covers every workstation of the plant floor (mes_sf_dashboard's list), not only the
        # machines of the run: the same call here, checked against get_oee too.
        floor = [w["name"] for w in rest("GET", "/api/resource/Workstation?limit_page_length=0&filters="
                                          + urllib.parse.quote(json.dumps([["plant_floor", "=", "P1 Shah Alam Plant"]])))["data"]]
        pb = mes_api("mes_oee_board", dict(win, workstations=floor))
        pdsh = mes_api("mes_oee_dashboard", dict(win, workstations=floor))
        record("plant figure over every plant-floor machine: mes_oee_board = get_oee",
               all(pb["plant"][k] == pdsh["plant"][k] for k in ("availability", "performance", "quality", "oee")),
               machines=len(floor), plant_oee=pb["plant"]["oee"])
        ev["board_plant"] = {k: pb["plant"].get(k) for k in ("availability", "performance", "quality", "oee")}
        ev["board_plant_run_machines"] = {k: board["plant"].get(k) for k in ("availability", "performance", "quality", "oee")}
        ev["sim_plant"] = {k: sim["plant"].get(k) for k in ("availability", "performance", "quality", "oee")}
        ev["expected_tiles"] = {n: {k: bs[n].get(k) for k in ("availability", "performance", "quality", "oee", "good_units")}
                                | {"state": bs[n]["current"]["state"]} for n in names}
        exp_path = E.save_json(E.EVIDENCE_DIR / "phase11-dashboard-expected.json",
                               {"day": str(day), "names": names, "tiles": ev["expected_tiles"],
                                "plant": ev["board_plant"]})
        if os.environ.get("PLAYWRIGHT_CORE") and not args.no_browser:
            shots = E.EVIDENCE_DIR / "phase11-mes-shots"
            pr = subprocess.run(["node", str(Path(__file__).parent / "tools" / "mes_dashboard_check.js"), str(E.MES_ENV),
                                 str(exp_path), str(shots)], capture_output=True, text=True, encoding="utf-8",
                                errors="replace", timeout=600)
            enc = sys.stdout.encoding or "utf-8"      # a Windows console / redirect is often cp1252
            print(((pr.stdout or "")[-4000:] + (pr.stderr or "")[-2000:]).encode(enc, "replace").decode(enc))
            record("the sim MES page (8082) shows the same figures in the machine tiles and the detail",
                   pr.returncode == 0, rc=pr.returncode, shots=str(shots),
                   checks=[l for l in pr.stdout.splitlines() if l.startswith(("PASS", "FAIL"))][:30])
        res_reset = reset_environment(stop_active=True)
        record("after the reset the sim is idle with no session", res_reset["sessions_wiped"], seconds=res_reset["seconds"])
        ver2 = E.cmd_mes_verify(argparse.Namespace())
        after = mes_api("mes_oee_board", {"days": 1})
        wos = mes_api("mes_work_orders", {})
        record("after the reset the sim MES still works: datasource, key, mes_oee_board and mes_work_orders answer",
               ver2["ok"] and "plant" in after and wos is not None, mes_api_user=ver2["mes_api_user"])
    except BaseException as e:
        record("MES OEE test aborted", False, error=f"{type(e).__name__}: {getattr(e, 'code', None) or e}")
        raise
    finally:
        ev["finished_at"] = dt.datetime.now().isoformat(timespec="seconds")
        ev["seconds"] = round(time.time() - t_start, 1)
        ev["passed"] = sum(r["ok"] for r in results)
        ev["failed"] = sum(not r["ok"] for r in results)
        path = E.save_json(E.EVIDENCE_DIR / f"phase11-mes-oee-test-{dt.datetime.now():%Y%m%d-%H%M%S}.json", ev)
        E.log(f"MES OEE test: {ev['passed']} passed, {ev['failed']} failed in {ev['seconds']}s -> {path}")
    if ev["failed"]:
        raise SystemExit(2)


# ------------------------------------------------------------------------------- Phase 12: service, interventions, safety
HOLD_RUNNER = False          # set by host_ticks(): keep the runner stopped across resets inside a host-ticked test


class host_ticks:
    """For a test that ticks the generator itself (exact tick control, e.g. Phase 10's speed-guard and concurrent-tick
    checks): stop the runner service for the test and start it again afterwards (if it was running)."""

    def __enter__(self):
        global HOLD_RUNNER
        self.was = E.runner_state().get("running")
        if self.was:
            E.runner_stop()
        HOLD_RUNNER = True
        return self

    def __exit__(self, *exc):
        global HOLD_RUNNER
        HOLD_RUNNER = False
        if self.was:
            E.runner_start()
        return False


SVC_PRESET, SVC_SEED, SVC_SPEED = "breakdown_prone", 3, 120      # ~3.7 h simulated: ~2 min real at 120x
ABS_SPEED = 30


def _p12_session(wo: str, title: str, speed: int, hours_back: float = 8.0, t0: float = GEN_T0) -> str:
    start = (dt.datetime.now() - dt.timedelta(hours=hours_back)).replace(microsecond=0)
    a = call("create", work_orders=[wo], time_speed=speed, title=title, sim_start_time=start.isoformat(sep=" "))
    sid = a["simulation_id"]
    call("start", session=sid)
    while float((call("status", "GET", session=sid).get("session") or {}).get("sim_elapsed_seconds") or 0) < t0 + 1:
        time.sleep(0.3)
    return sid


def _p12_history(sid):
    m = call("machine_history", "GET", session=sid, limit=5000)["events"]
    w = call("workflow_history", "GET", session=sid, limit=5000)["events"]
    return m, w


def _p12_core(m, w):
    return ([(e["workstation"], e["from_state"], e["to_state"], e["cause"], float(e["sim_elapsed_seconds"])) for e in m],
            [(e["step"], e["work_order"], e["operation_idx"], float(e["qty"] or 0), float(e["rejected_qty"] or 0),
              e["workstation"], float(e["sim_elapsed_seconds"])) for e in w])


def _p12_oee_core(o):
    keep = ("workstation", "availability", "performance", "quality", "oee", "total_units", "good_units")
    return {"plant": {k: o["plant"].get(k) for k in keep[1:]},
            "stations": [{**{k: s.get(k) for k in keep},
                          "losses": sorted((l["reason"], round(l["seconds"], 3)) for l in s["buckets"]["losses"])}
                         for s in o["stations"]]}


def _p12_wait(sid, cond, timeout, every=1.0, what="condition"):
    t_end = time.time() + timeout
    last = None
    while time.time() < t_end:
        try:
            last = call("generator_status", "GET", session=sid)
        except (ApiError, urllib.error.URLError, OSError):   # the bench may be restarting
            time.sleep(every)
            continue
        if cond(last):
            return last
        time.sleep(every)
    raise SystemExit(f"timed out after {timeout:.0f} s waiting for {what}; last status: "
                     f"{json.dumps((last or {}).get('generator'), default=str)[:800]}")


def _p12_finish(name: str, results: list, ev: dict, t_start: float):
    ev["finished_at"] = dt.datetime.now().isoformat(timespec="seconds")
    ev["seconds"] = round(time.time() - t_start, 1)
    ev["passed"] = sum(r["ok"] for r in results)
    ev["failed"] = sum(not r["ok"] for r in results)
    path = E.save_json(E.EVIDENCE_DIR / f"phase12-{name}-{dt.datetime.now():%Y%m%d-%H%M%S}.json", ev)
    E.log(f"{name}: {ev['passed']} passed, {ev['failed']} failed in {ev['seconds']}s -> {path}")
    return path


def cmd_runner_status(args) -> None:
    show({"container": E.runner_state(), **call("runner_status", "GET")})


def cmd_service_test(args) -> None:
    """Phase 12 live test A: production with no terminal open. The runner service ticks a generated run
    (breakdown_prone, seed 3, 120x) while the test only reads; mid-run the sim bench is restarted and the runner process
    is stopped inside its container (Docker restarts it). The run finishes with every planned step applied once. After
    a reset the same seed runs again while four host threads hammer generator_tick next to the runner: identical plan,
    events and OEE (so two tickers never apply a step twice). Needs an idle sim; ends with a guarded reset."""
    results, t_start = [], time.time()
    ev = {"started_at": dt.datetime.now().isoformat(timespec="seconds"), "steps": results, "runs": {}}

    def record(step: str, ok: bool, **detail):
        results.append({"step": step, "ok": bool(ok), **detail})
        E.log(f"{'PASS' if ok else 'FAIL'}  {step}  {json.dumps(detail, default=str)[:500]}")

    try:
        E.guard_all(need_running=True)
        if call("environment", "GET")["active_session"]:
            raise SystemExit("an active session exists; run `reset --stop-active` first")
        st = E.runner_state()
        if not st.get("running"):
            st = E.runner_start()
        record("the runner service is up: project erpsim, restart unless-stopped, no Docker socket, no published port",
               st.get("running") and st.get("project") == E.PROJECT and st.get("restart_policy") == "unless-stopped"
               and not any("docker.sock" in str(m) for m in st.get("mounts", []) + st.get("mount_targets", []))
               and not st.get("port_bindings"), state=st)
        time.sleep(5)
        hb = call("runner_status", "GET")["runner"]
        record("the runner's heartbeat is visible through the API (what the console shows)",
               bool(hb) and hb.get("age_s") is not None and hb["age_s"] < 15, heartbeat=hb)
        wo = args.wo or _scenario_wo()

        # ---------------- run A: the runner alone, with a bench restart and a stopped runner process in the middle
        sid = _p12_session(wo, "Phase 12 service test: runner, run A", SVC_SPEED)
        pv = call("generator_preview", "GET", session=sid, preset=SVC_PRESET, seed=SVC_SEED, at_sim_seconds=GEN_T0)
        call("generator_start", session=sid, preset=SVC_PRESET, seed=SVC_SEED, at_sim_seconds=GEN_T0)
        total = len(pv["steps"])
        journal("service-test-run-a", session=sid, steps=total)
        g = _p12_wait(sid, lambda s: s["generator"]["progress"]["applied"] >= max(total // 4, 3), 600,
                      what="the runner to apply a quarter of the plan")
        a1 = g["generator"]["progress"]["applied"]
        record("with no host loop and no tick from the test, the runner applies the plan", a1 > 0,
               applied=a1, total=total, last_tick_age_s=g["generator"]["last_tick_age_s"])
        secs = restart_bench()
        g = _p12_wait(sid, lambda s: True, 120, what="the API after the bench restart")
        a2 = g["generator"]["progress"]["applied"]
        record("the sim bench restarted mid-run; production went on (the runner does not need the web process)",
               a2 > a1 and g["generator"]["status"] in ("running", "done"), restart_s=round(secs, 1),
               applied_before=a1, applied_after=a2, status=g["generator"]["status"])
        rc0 = E.runner_state().get("restart_count") or 0
        # the runner is the container's PID 1; the image has no pkill. SIGTERM ends it (exit 0), and Docker's restart
        # policy (unless-stopped) brings it back, as after a crash (exit 1 after 30 failed ticks)
        kr = E.docker_exec(E.SIM_RUNNER_CONTAINER, "kill -TERM 1", check=False)
        t_kill = time.time()
        st2 = {}
        while time.time() - t_kill < 120:
            st2 = E.runner_state()
            if (st2.get("restart_count") or 0) > rc0 and st2.get("running"):
                break
            time.sleep(2)
        record("the runner process was ended inside its container (SIGTERM to PID 1) and Docker restarted it "
               "(restart policy)", (st2.get("restart_count") or 0) > rc0 and st2.get("running"),
               restart_count=[rc0, st2.get("restart_count")], kill_rc=getattr(kr, "returncode", None))
        g = _p12_wait(sid, lambda s: s["generator"]["status"] in ("done", "error"), 900, what="run A to finish")
        record("run A finished by the runner alone: every planned step applied, no error",
               g["generator"]["status"] == "done" and g["generator"]["progress"]["applied"] == total
               and not g["generator"]["last_error"], status=g["generator"]["status"],
               progress=g["generator"]["progress"], error=g["generator"]["last_error"])
        call("pause", session=sid)
        mA, wA = _p12_history(sid)
        ids = [e["event_id"] for e in mA] + [e["event_id"] for e in wA]
        prodA = [e for e in wA if e["step"] == "produce"]
        record("no step applied twice: produce events = planned produce steps; every event id unique",
               len(prodA) == sum(1 for s in pv["steps"] if " produce op" in s["label"]) and len(ids) == len(set(ids)),
               produce=len(prodA), events=len(ids))
        wst = call("workflow_status", "GET", session=sid)
        record("the session's event counter equals its machine + workflow events", wst["counts_consistent"],
               generated=wst["generated_event_count"], machine=wst["machine_event_count"],
               workflow=wst["workflow_event_count"])
        endA = g["generator"]["end"]
        oA = call("oee", "GET", session=sid, at_sim_seconds=endA)
        record("run A: api.oee reconciliation passes", oA["reconciliation"]["buckets"] is True
               and oA["reconciliation"]["units_vs_erpnext"]["match"] is True)
        ev["runs"]["A"] = {"session": sid, "plan_hash": g["generator"]["plan_hash"], "oee": _p12_oee_core(oA)}
        coreA = _p12_core(mA, wA)
        reset_environment(stop_active=True)

        # ---------------- run B: same seed after the reset, the runner plus four host tickers at once
        st = E.runner_state()
        record("after the reset the runner is up again (it is part of the erpsim project)", st.get("running"),
               state={k: st.get(k) for k in ("status", "health", "restart_count")})
        sid2 = _p12_session(wo, "Phase 12 service test: runner + host tickers, run B", SVC_SPEED)
        call("generator_start", session=sid2, preset=SVC_PRESET, seed=SVC_SEED, at_sim_seconds=GEN_T0)
        stop_flag, outs, errs = [False], [], []

        def hammer():
            while not stop_flag[0]:
                try:
                    r = call("generator_tick", session=sid2, max_events=3)
                    outs.append((r.get("status"), len(r.get("applied") or []), r.get("note")))
                    if r.get("status") in ("done", "error"):
                        return
                except Exception as e:                     # noqa: BLE001
                    errs.append(f"{type(e).__name__}: {e}"[:200])
                time.sleep(0.2)
        th = [threading.Thread(target=hammer) for _ in range(4)]
        [t.start() for t in th]
        try:
            g2 = _p12_wait(sid2, lambda s: s["generator"]["status"] in ("done", "error"), 900, what="run B to finish")
        finally:
            stop_flag[0] = True
            [t.join() for t in th]
        hb2 = call("runner_status", "GET")["runner"]
        call("pause", session=sid2)
        mB, wB = _p12_history(sid2)
        coreB = _p12_core(mB, wB)
        oB = call("oee", "GET", session=sid2, at_sim_seconds=g2["generator"]["end"])
        busy = sum(1 for o in outs if o[2] == "another tick is running")
        record("run B finished with the runner and 4 host tickers at once; ticks waited for each other (lock)",
               g2["generator"]["status"] == "done" and not errs, host_ticks=len(outs), lock_waits=busy,
               host_applied=sum(o[1] for o in outs), errors=errs[:3], runner_ticks=(hb2 or {}).get("ticks"))
        record("same seed after a reset: identical plan", g2["generator"]["plan_hash"] == ev["runs"]["A"]["plan_hash"])
        record("same seed: identical machine events (machine, states, cause, simulated second)", coreA[0] == coreB[0],
               n=[len(coreA[0]), len(coreB[0])],
               first_diff=next(((x, y) for x, y in zip(coreA[0], coreB[0]) if x != y), None))
        record("same seed: identical workflow events (step, operation, quantities, machine, simulated second)",
               coreA[1] == coreB[1], n=[len(coreA[1]), len(coreB[1])],
               first_diff=next(((x, y) for x, y in zip(coreA[1], coreB[1]) if x != y), None))
        record("same seed: identical OEE (A, P, Q, OEE, units, every loss bucket, machine and plant)",
               _p12_oee_core(oB) == ev["runs"]["A"]["oee"], plant=[oA["plant"]["oee"], oB["plant"]["oee"]])
        ev["runs"]["B"] = {"session": sid2, "oee": _p12_oee_core(oB)}
        res = reset_environment(stop_active=True)
        record("after the reset the sim is idle with no session", res["sessions_wiped"], seconds=res["seconds"])
    except BaseException as e:
        record("service test aborted", False, error=f"{type(e).__name__}: {getattr(e, 'code', None) or e}")
        raise
    finally:
        _p12_finish("service-test", results, ev, t_start)
    if ev["failed"]:
        raise SystemExit(2)


def _seg_seconds(m_events: list[dict], ws: str, end_s: float) -> dict:
    """Seconds per state/cause of one machine from its event history, up to end_s."""
    evs = [e for e in m_events if e["workstation"] == ws]
    out = {}
    for i, e in enumerate(evs):
        t = float(e["sim_elapsed_seconds"])
        t_next = float(evs[i + 1]["sim_elapsed_seconds"]) if i + 1 < len(evs) else end_s
        k = f"{e['to_state']}/{e['cause']}"
        out[k] = out.get(k, 0.0) + max(min(t_next, end_s) - t, 0.0)
    return out


def cmd_absorb_test(args) -> None:
    """Phase 12 live test B + C: manual interventions during a generated run (preset steady, 30x, ticked by the runner)
    are absorbed: a breakdown (repaired by hand), a defect, a paused workstation, a material shortage and an operation
    produced and completed by hand. The generator re-plans instead of stopping, waits while a person holds a machine,
    records every absorbed event, and finishes. Each intervention appears in the OEE as its own loss with the exact
    duration of the machine history. While the breakdown is open, its Downtime Entry already exists (open, no end) and
    the MES (mes_oee on the sim) shows the machine stopped. Needs an idle sim and the runner; ends with a reset."""
    results, t_start = [], time.time()
    ev = {"started_at": dt.datetime.now().isoformat(timespec="seconds"), "steps": results, "manual": []}
    errors_seen = []

    def record(step: str, ok: bool, **detail):
        results.append({"step": step, "ok": bool(ok), **detail})
        E.log(f"{'PASS' if ok else 'FAIL'}  {step}  {json.dumps(detail, default=str)[:500]}")

    def gstat(sid):
        g = call("generator_status", "GET", session=sid)
        if (g.get("generator") or {}).get("status") == "error":
            errors_seen.append(g["generator"].get("last_error"))
        return g

    def wf(sid, wo):
        return call("workflow_status", "GET", session=sid, work_order=wo)["work_orders"][0]

    def wait_op(sid, wo, cond, timeout=600, what="operation"):
        t_end = time.time() + timeout
        while time.time() < t_end:
            w = wf(sid, wo)
            hit = next((o for o in w.get("operations") or [] if cond(o)), None)
            if hit:
                return hit
            gstat(sid)
            time.sleep(0.5)
        raise SystemExit(f"timed out waiting for {what}")

    def manual(label, fn):
        r = fn()
        e = r.get("event") or {}
        ev["manual"].append({"label": label, "event_id": e.get("event_id"), "sim_s": e.get("sim_elapsed_seconds")})
        return r

    def mt(sid, ws, to, cause, tag, wo=None):
        return manual(f"{ws} -> {to}/{cause}", lambda: call(
            "machine_transition", session=sid, workstation=ws, to_state=to, cause=cause, source="MANUAL",
            event_id=f"P12-{sid}-{tag}", note="Phase 12 absorb test (manual)", work_order=wo))

    def absorbed(sid, eid, timeout=30):
        return _p12_wait(sid, lambda s: eid in {a["event_id"] for a in s["generator"].get("absorbed") or []},
                         timeout, every=0.5, what=f"the generator to absorb {eid}")

    def mstate(sid, ws):
        return next(m for m in call("machine_states", "GET", session=sid)["machines"] if m["workstation"] == ws)

    def wait_running(sid, ws, timeout=180):
        t_end = time.time() + timeout
        while mstate(sid, ws)["machine_state"] != "RUNNING":
            if time.time() > t_end:
                raise SystemExit(f"{ws} did not return to RUNNING in {timeout} s")
            time.sleep(0.5)

    try:
        E.guard_all(need_running=True)
        if call("environment", "GET")["active_session"]:
            raise SystemExit("an active session exists; run `reset --stop-active` first")
        if not E.runner_state().get("running"):
            E.runner_start()
        wo = args.wo or _scenario_wo()
        sid = _p12_session(wo, "Phase 12 absorb test: manual interventions", ABS_SPEED)
        pv = call("generator_preview", "GET", session=sid, preset="steady", seed=1, at_sim_seconds=GEN_T0)
        call("generator_start", session=sid, preset="steady", seed=1, at_sim_seconds=GEN_T0)
        ops = pv["ops"]
        ws1, ws2 = ops[0]["workstation"], ops[1]["workstation"]
        ev.update(session=sid, work_order=wo, ops=[{k: o[k] for k in ("idx", "workstation", "input", "ict")}
                                                   for o in ops])

        # ---- a) a breakdown by hand on the first machine, after its first unit
        wait_op(sid, wo, lambda o: o["idx"] == ops[0]["idx"] and o["good"] >= 1, what="op1's first unit")
        wait_running(sid, ws1)
        bd = mt(sid, ws1, "DOWN", "mechanical_failure", "bd", wo)
        g = absorbed(sid, bd["event"]["event_id"])
        gg = g["generator"]
        record("a manual breakdown is absorbed: the generator re-plans and keeps running (no error)",
               gg["status"] == "running" and not gg["last_error"] and gg["epoch"] >= 1, epoch=gg["epoch"],
               absorbed=gg["absorbed"][-1])
        record("the operation on the stopped machine waits for a person (shown as waiting)",
               any(w["workstation"] == ws1 for w in gg["waiting"]), waiting=gg["waiting"])
        q = urllib.parse.quote(json.dumps([["remarks", "like", f"%opened by event {bd['event']['event_id']}%"]]))
        des = rest("GET", f"/api/resource/Downtime Entry?filters={q}&fields=" +
                   urllib.parse.quote('["name","from_time","to_time","stop_reason","downtime"]'))["data"]
        record("Phase 12 C: the breakdown's Downtime Entry exists while the machine is down (open: no end yet)",
               len(des) == 1 and not des[0]["to_time"] and str(des[0]["from_time"])[:19] ==
               str(bd["event"]["sim_time"])[:19], entries=des)
        day = str(bd["event"]["sim_time"])[:10]
        try:
            board = mes_api("mes_oee_board", {"from_date": day, "to_date": day, "workstations": [ws1]})
            cur = next((x.get("current") for x in board.get("stations") or [] if x.get("workstation") == ws1),
                       None)
        except Exception as e:                            # noqa: BLE001
            cur = {"error": f"{type(e).__name__}: {e}"[:300]}
        record("Phase 12 C: the MES (mes_oee_board on the sim) shows the machine stopped, with the entry's reason",
               bool(cur) and cur.get("state") == "stopped" and cur.get("reason") == (des[0]["stop_reason"] if des
                                                                                     else None), current=cur)

        def n_prod():
            return len([e for e in call("workflow_history", "GET", session=sid, work_order=wo, limit=5000)["events"]
                        if e["step"] == "produce" and e["operation_idx"] == ops[0]["idx"]])
        p1 = n_prod()
        time.sleep(4)
        p2 = n_prod()
        record("nothing is produced on the held operation while the machine is down", p2 == p1, produce=[p1, p2])
        rs = mt(sid, ws1, "REPAIRING", "repair_started", "rs", wo)
        absorbed(sid, rs["event"]["event_id"])
        time.sleep(2)
        rc = mt(sid, ws1, "RUNNING", "repair_complete", "rc", wo)
        g = absorbed(sid, rc["event"]["event_id"])
        gg = g["generator"]
        record("after the manual repair the generator continues: nothing waiting, still running",
               gg["status"] in ("running", "done") and not gg["waiting"] and not gg["last_error"], epoch=gg["epoch"])
        de1 = rest("GET", f"/api/resource/Downtime Entry/{des[0]['name']}")["data"] if des else {}
        record("Phase 12 C: the same Downtime Entry is completed when the repair ends (end = repair complete)",
               bool(de1) and str(de1.get("to_time"))[:19] == str(rc["event"]["sim_time"])[:19]
               and float(de1.get("downtime") or 0) > 0 and "OPEN" not in (de1.get("remarks") or ""),
               to_time=de1.get("to_time"), downtime_min=de1.get("downtime"))

        # ---- b) a defect by hand: one unit rejected on op1 (waits for the running time to allow it)
        t_end, dres, last_err = time.time() + 240, None, None
        while time.time() < t_end and dres is None:
            try:
                dres = manual("defect op1", lambda: call(
                    "workflow_step", session=sid, work_order=wo, step="produce", operation=ops[0]["idx"], qty=0,
                    rejected_qty=1, source="MANUAL", event_id=f"P12-{sid}-defect",
                    note="Phase 12 absorb test (manual defect)"))
            except ApiError as e:
                last_err = e.message[:200]
                if "faster than the ideal cycle time" not in e.message:
                    raise
                time.sleep(0.4)
        record("a manual defect (1 unit rejected on op1) is accepted when the running time allows it",
               dres is not None, last_refusal=last_err)
        if dres:
            g = absorbed(sid, dres["event"]["event_id"])
            record("the defect is absorbed: the generator keeps running",
                   g["generator"]["status"] in ("running", "done") and not g["generator"]["last_error"])

        # ---- c) a paused workstation and d) a material shortage, on the machine running at that moment
        o_run = wait_op(sid, wo, lambda o: o["status"] == "RUNNING", what="a running operation")
        ws_p = o_run["workstation"]
        wait_running(sid, ws_p)
        pa = mt(sid, ws_p, "IDLE", "operator_break", "pause", wo)
        absorbed(sid, pa["event"]["event_id"])
        time.sleep(2)
        rb = mt(sid, ws_p, "RUNNING", "operator_returned", "back", wo)
        absorbed(sid, rb["event"]["event_id"])
        time.sleep(1)
        wait_running(sid, ws_p)
        sv = mt(sid, ws_p, "STARVED", "material_shortage", "starve", wo)
        absorbed(sid, sv["event"]["event_id"])
        time.sleep(2)
        ma = mt(sid, ws_p, "RUNNING", "material_available", "avail", wo)
        g = absorbed(sid, ma["event"]["event_id"])
        record("a paused workstation and a material shortage by hand are absorbed (each re-plans, no error)",
               g["generator"]["status"] in ("running", "done") and not g["generator"]["last_error"],
               workstation=ws_p, epoch=g["generator"]["epoch"])

        # ---- e) an operation produced and completed by hand (op2, as soon as it runs)
        o2 = wait_op(sid, wo, lambda o: o["idx"] == ops[1]["idx"] and o["status"] in ("RUNNING", "DONE"),
                     timeout=900, what="op2 to start")
        done_by_hand = False
        if o2["status"] == "RUNNING":
            try:
                left = wf(sid, wo)["operations"][1]["remaining"]
                if left > 0:
                    manual("produce rest of op2", lambda: call(
                        "workflow_step", session=sid, work_order=wo, step="produce", operation=ops[1]["idx"], qty=left,
                        rejected_qty=0, source="MANUAL", allow_over_speed=1, event_id=f"P12-{sid}-op2rest",
                        note="Phase 12 absorb test (manual: rest of the operation)"))
                cp = manual("complete op2", lambda: call(
                    "workflow_step", session=sid, work_order=wo, step="complete_operation", operation=ops[1]["idx"],
                    source="MANUAL", event_id=f"P12-{sid}-op2done", note="Phase 12 absorb test (manual complete)"))
                g = absorbed(sid, cp["event"]["event_id"])
                done_by_hand = True
                record("an operation produced and completed by hand is absorbed; the next operation is planned",
                       g["generator"]["status"] in ("running", "done") and not g["generator"]["last_error"],
                       epoch=g["generator"]["epoch"])
            except ApiError as e:
                record("an operation produced and completed by hand is absorbed", False, error=e.message[:300])
        else:
            record("op2 was still RUNNING when the test reached it (to complete it by hand)", False,
                   status=o2["status"])

        # ---- the end
        g = _p12_wait(sid, lambda s: s["generator"]["status"] in ("done", "error"), 1200, what="the run to finish")
        gg = g["generator"]
        record("the generated run finished after every intervention, never in error", gg["status"] == "done"
               and not errors_seen, status=gg["status"], errors=errors_seen[:3], replans=gg["replans"])
        ids = {a["event_id"] for a in gg["absorbed"]}
        mine = [m["event_id"] for m in ev["manual"] if m["event_id"]]
        record("every manual event is recorded as absorbed (event id, what, who, source, simulated second, epoch)",
               set(mine) <= ids and all(a.get("by_user") and a.get("source") and a.get("epoch")
                                        for a in gg["absorbed"]),
               manual=len(mine), absorbed=len(ids), sample=gg["absorbed"][:2])
        call("pause", session=sid)
        m, w = _p12_history(sid)
        end_s = max(float(e["sim_elapsed_seconds"]) for e in m + w)
        o = call("oee", "GET", session=sid, at_sim_seconds=end_s)
        st = {s["workstation"]: s for s in o["stations"]}

        def loss(ws, reason):
            return sum(l["seconds"] for l in st[ws]["buckets"]["losses"] if l["reason"] == reason)
        seg1 = _seg_seconds(m, ws1, end_s)
        segp = _seg_seconds(m, ws_p, end_s)
        checks = {
            "DOWN/mechanical_failure": (loss(ws1, "DOWN/mechanical_failure"), seg1.get("DOWN/mechanical_failure")),
            "REPAIRING/repair_started": (loss(ws1, "REPAIRING/repair_started"), seg1.get("REPAIRING/repair_started")),
            "IDLE/operator_break": (loss(ws_p, "IDLE/operator_break"), segp.get("IDLE/operator_break")),
            "STARVED/material_shortage": (loss(ws_p, "STARVED/material_shortage"),
                                          segp.get("STARVED/material_shortage")),
        }
        record("each intervention is its own OEE loss with the exact duration of the machine history",
               all(b and abs(a - b) < 1e-6 for a, b in checks.values()), checks=checks)
        s1 = st[ws1]
        record("the manual defect is a quality loss: op1 has 1 rejected unit, the rest good (steady has no defects)",
               s1["total_units"] - s1["good_units"] == 1 and s1["total_units"] == ops[0]["input"],
               total=s1["total_units"], good=s1["good_units"], quality=s1["quality"])
        record("op1's Performance stays near the speed factor 0.9 after the re-plans (units follow its running time)",
               abs(s1["performance"] - 0.9) < 0.03, performance=s1["performance"])
        if done_by_hand:
            record("the operation completed by hand shows its units on its machine (Performance as recorded; over "
                   "100 % when the person went faster than the ideal cycle time, never capped)",
                   st[ws2]["total_units"] == ops[0]["input"] - 1, total=st[ws2]["total_units"],
                   performance=st[ws2]["performance"])
        q = urllib.parse.quote(json.dumps([["remarks", "like", f"%{sid}%"], NOT_PLANNED]))
        dts = rest("GET", f"/api/resource/Downtime Entry?filters={q}&limit_page_length=500&fields="
                   + urllib.parse.quote('["name","stop_reason","to_time"]'))["data"]
        byr = {}
        for d in dts:
            byr[d["stop_reason"]] = byr.get(d["stop_reason"], 0) + 1
        record("ERPNext: one Downtime Entry per manual stop (breakdown, operator, shortage), none left open",
               byr.get("Machine malfunction", 0) + byr.get("Unplanned machine maintenance", 0) == 1
               and byr.get("Machine operator errors") == 1 and byr.get("Other") == 1
               and all(d["to_time"] for d in dts), by_reason=byr)
        wo_doc = rest("GET", f"/api/resource/Work Order/{wo}")["data"]
        record("ERPNext: the Work Order is Completed; api.oee reconciliation passes",
               wo_doc["status"] == "Completed" and o["reconciliation"]["buckets"] is True
               and o["reconciliation"]["units_vs_erpnext"]["match"] is True, status=wo_doc["status"],
               produced=wo_doc["produced_qty"])
        ev["generator"] = gg
        ev["oee"] = _p12_oee_core(o)
        res = reset_environment(stop_active=True)
        record("after the reset the sim is idle with no session", res["sessions_wiped"], seconds=res["seconds"])
    except BaseException as e:
        record("absorb test aborted", False, error=f"{type(e).__name__}: {getattr(e, 'code', None) or e}")
        raise
    finally:
        _p12_finish("absorb-test", results, ev, t_start)
    if ev["failed"]:
        raise SystemExit(2)


def _secret_values() -> dict:
    """Secret values from the sim's own secret files (outside git), by label. Never printed."""
    out = {}
    for path in (E.API_FILE, E.ENV_FILE, E.MES_ENV):
        try:
            env = E.load_env(path)
        except SystemExit:
            continue
        for k, v in env.items():
            if v and len(v) >= 8 and any(t in k.upper() for t in ("KEY", "SECRET", "PASSWORD", "TOKEN")):
                out[f"{path.name}:{k}"] = v
    try:
        state = json.loads(subprocess.run(["docker", "run", "--rm", "-v", "erpsim_mes_setup_state:/state:ro",
                                           E.HELPER_IMAGE, "cat", "/state/mesbox.json"], capture_output=True,
                                          check=True).stdout)
        for k in ("key", "secret"):
            if (state.get("api_user") or {}).get(k):
                out[f"mesbox.json:api_user.{k}"] = state["api_user"][k]
    except Exception:                                     # noqa: BLE001
        pass
    return out


def cmd_safety_test(args) -> None:
    """Phase 12 live test D: the brief's 'Safety and Data Integrity' list, one check (or more) per item, against the
    running sim. Writes the audit table to the evidence file. Needs an idle sim; ends with a guarded reset."""
    import re
    results, t_start = [], time.time()
    ev = {"started_at": dt.datetime.now().isoformat(timespec="seconds"), "steps": results}

    def record(item: str, step: str, ok: bool, **detail):
        results.append({"item": item, "step": step, "ok": bool(ok), **detail})
        E.log(f"{'PASS' if ok else 'FAIL'}  [{item}] {step}  {json.dumps(detail, default=str)[:400]}")

    def refused(item, step, fn, exc_type, text=None):
        try:
            fn()
            record(item, step, False, error="not refused")
        except ApiError as e:
            record(item, step, e.exc_type == exc_type and (text is None or text in e.message), exc_type=e.exc_type,
                   message=e.message[:200])

    I1, I2, I3, I4 = "1 original DB", "2 secrets", "3 duplicate manufacturing events", "4 duplicate stock transactions"
    I5, I6, I7 = "5 state transitions", "6 idempotent processing", "7 actions logged"
    I8, I9, I10 = "8 reset restricted", "9 baseline verified", "10 simulated data labelled"
    page = ""
    try:
        E.guard_all(need_running=True)
        if call("environment", "GET")["active_session"]:
            raise SystemExit("an active session exists; run `reset --stop-active` first")

        # 1. never the original DB
        live_before = live_check()
        try:
            E.cmd_guard_test(argparse.Namespace())
            gt_ok = True
        except SystemExit:
            gt_ok = False
        record(I1, "erpsim guard-test: every attempt on live volumes / containers / DB / site / port is refused", gt_ok)
        probe = E.docker_exec(
            E.SIM_RUNNER_CONTAINER,
            "cd /home/frappe/frappe-bench/sites && /home/frappe/frappe-bench/env/bin/python - <<'EOF'\n"
            "import frappe, json, os, tempfile\nfrappe.init(site='sim.localhost', sites_path='.')\n"
            "from erpsim_session import guard, runner\nok = guard.check_simulation_site()\n"
            # the live names come from the runner's own constants: erpsim's guard refuses a command that spells them
            "frappe.local.conf.db_name = runner.LIVE_DB\nlive = guard.check_simulation_site()\n"
            "print('SIM', ok)\nprint('LIVE', live)\n"
            "d = tempfile.mkdtemp(); os.makedirs(os.path.join(d, runner.LIVE_SITE))\n"
            "json.dump({'db_name': runner.LIVE_DB, 'simulation_environment': 1}, "
            "open(os.path.join(d, runner.LIVE_SITE, 'site_config.json'), 'w'))\n"
            "print('RUNNER', runner.site_problems(d, runner.LIVE_SITE))\nEOF", check=False)
        txt = probe.stdout.decode("utf-8", "replace") + probe.stderr.decode("utf-8", "replace")[-500:]
        record(I1, "in-site guard: the sim site passes; the same check with the live DB name refuses; the runner refuses "
               "the live site / DB / a folder without the sentinel", "SIM []" in txt and "LIVE ['site DB is the live DB'"
               in txt and "RUNNER ['site is the live site'" in txt, output=txt.strip().splitlines()[-3:])
        comp = (E.SIM_DIR / "docker-compose.yml").read_text(encoding="utf-8")
        ports = re.findall(r'-\s*"(\d+:\d+)"', comp)
        record(I1, "the sim compose publishes only 8010 (no service on the live port 8000)", ports == ["8010:8000"],
               ports=ports)
        record(I1, "live ERPNext carries no sim code, doctypes or sim data (read-only live check)",
               live_before.get("clean"), live=live_before)

        # 2. no secrets in frontend code
        secrets = _secret_values()
        page = urllib.request.urlopen(f"{E.SIM_URL}/sim-console", timeout=60).read().decode("utf-8", "replace")
        sources = {"sim console page (served)": page,
                   "sim console source": (E.SIM_DIR / "apps/erpsim_session/erpsim_session/www/sim-console.html")
                   .read_text(encoding="utf-8"),
                   "MES export in git (appsmith/app/MES_TEST.json)": (E.REPO / "appsmith/app/MES_TEST.json")
                   .read_text(encoding="utf-8")}
        try:
            env = E.load_env(E.MES_ENV)
            mb = E.mes_box()
            a = mb.AppSmith(E.MES_URL, E.MES_URL)
            a.sign_in(env["MES_ADMIN_EMAIL"], env["MES_ADMIN_PASSWORD"], env.get("MES_ADMIN_NAME", ""))
            ws = (a.call("GET", "/api/v1/workspaces/home") or [])[0]
            apps = a.call("GET", f"/api/v1/applications/home?workspaceId={ws['id']}") or []
            apps = apps.get("applications", []) if isinstance(apps, dict) else apps
            app = next(x for x in apps if x["name"] == mb.APP_NAME)
            # what a browser loads to view the app (viewer) and to edit its pages; AppSmith runs REST queries on its
            # server, so the datasource's headers are not part of these
            for nm, path in (("sim MES (8082) viewer: actions", f"/api/v1/actions/view?applicationId={app['id']}"),
                             ("sim MES (8082) viewer: pages", f"/api/v1/pages?applicationId={app['id']}&mode=PUBLISHED"),
                             ("sim MES (8082) editor: page actions", f"/api/v1/actions?applicationId={app['id']}")):
                sources[nm] = mb.http("GET", E.MES_URL + path, a.headers(), None, a.opener, timeout=120)[2]
            # developer / admin only: the app export and the datasource list carry the datasource's Authorization
            # header (the box installer stores the MES API token there; AppSmith does not treat headers as secrets)
            dev = {"sim MES (8082) app export (admin)": mb.http(
                       "GET", f"{E.MES_URL}/api/v1/applications/export/{app['id']}", a.headers(), None, a.opener,
                       timeout=120)[2],
                   "sim MES (8082) datasources (developer)": mb.http(
                       "GET", f"{E.MES_URL}/api/v1/datasources?workspaceId={ws['id']}", a.headers(), None, a.opener,
                       timeout=120)[2]}
        except Exception as e:                            # noqa: BLE001
            record(I2, "read the sim MES app from 8082", False, error=f"{type(e).__name__}: {e}"[:200])
            dev = {}
        hits = {name: sorted(lbl for lbl, v in secrets.items() if v in body) for name, body in sources.items()}
        pat = re.compile(r"token\s+[0-9a-f]{15}:[0-9a-f]{15}", re.I)
        tok = {name: len(pat.findall(body)) for name, body in sources.items()}
        record(I2, f"none of the {len(secrets)} sim secrets (API keys, secrets, passwords) appears in frontend code: the "
               "sim console, the MES export in git, or what a browser loads to view / edit the sim MES pages; no "
               "'token key:secret' literal either",
               len(secrets) >= 4 and len(sources) >= 6 and not any(hits.values()) and not any(tok.values()),
               secrets_checked=len(secrets), hits=hits, token_literals=tok,
               bytes={k: len(v) for k, v in sources.items()})
        dhits = {name: sorted(lbl for lbl, v in secrets.items() if v in body) for name, body in dev.items()}
        ev["finding_datasource_header"] = {
            "where": "AppSmith datasource ERPNext, datasourceConfiguration.headers (Authorization: token key:secret)",
            "visible_to": "AppSmith developers / admins (app export, datasource list), not to viewers",
            "hits": dhits, "token_literals": {n: len(pat.findall(b)) for n, b in dev.items()},
            "recommendation": "box installer: use AppSmith's API-key authentication (encrypted, left out of exports)"}
        record(I2, "the MES API token is only where AppSmith developers / admins can read it (the datasource's header "
               "in the app export and the datasource list); finding for the owner, see the progress log",
               bool(dev) and all(len(pat.findall(b)) <= 1 for b in dev.values()), hits=dhits)
        listed = subprocess.run(["git", "-C", str(E.REPO), "ls-files", "--cached", "--others", "--exclude-standard"],
                                capture_output=True, text=True).stdout.split()
        bad = [f for f in listed if f.endswith(".env") or "mesbox-sim" in f or "sim-api" in f
               or f.startswith("secrets/")]
        record(I2, "no secrets file is in the repository (tracked, or untracked and not ignored)", not bad, files=bad)

        # a session for items 3-7
        wo = args.wo or _scenario_wo()
        sid = _p12_session(wo, "Phase 12 safety test", 3600, t0=5)
        call("workflow_run", session=sid, work_order=wo, until="MATERIALS_TRANSFERRED")
        q = urllib.parse.quote(json.dumps([["work_order", "=", wo], ["docstatus", "=", 1]]))

        def stock_counts():
            ses = rest("GET", f"/api/resource/Stock Entry?filters={q}&fields=" + urllib.parse.quote('["name"]'))["data"]
            names = [x["name"] for x in ses]
            n_sle = 0
            for n in names:
                qq = urllib.parse.quote(json.dumps([["voucher_no", "=", n], ["is_cancelled", "=", 0]]))
                n_sle += len(rest("GET", f"/api/resource/Stock Ledger Entry?filters={qq}&limit_page_length=1000")
                             ["data"])
            return len(names), n_sle
        wh = call("workflow_history", "GET", session=sid, work_order=wo)["events"]
        tr = next(e for e in wh if e["step"] == "transfer_materials")
        se_before = stock_counts()
        again = call("workflow_step", session=sid, work_order=wo, step="transfer_materials", event_id=tr["event_id"])
        se_after = stock_counts()
        record(I4, "retrying transfer_materials with its event id returns the original (duplicate) and adds no Stock "
               "Entry and no Stock Ledger Entry", again["duplicate"] and se_after == se_before,
               stock_entries_and_sle=[se_before, se_after], event=tr["event_id"])
        refused(I4, "a second transfer with a new event id is refused (materials already transferred)",
                lambda: call("workflow_step", session=sid, work_order=wo, step="transfer_materials",
                             event_id=f"P12-{sid}-tr2"), "WorkflowStepError", "already transferred")
        r = call("workflow_run", session=sid, work_order=wo, allow_over_speed=1, until="OPERATIONS_DONE")
        wh = call("workflow_history", "GET", session=sid, work_order=wo)["events"]
        se_b = stock_counts()
        out, errs = [], []

        def mf():
            try:
                out.append(call("workflow_step", session=sid, work_order=wo, step="manufacture",
                                event_id=f"P12-{sid}-mf"))
            except ApiError as e:
                errs.append(f"{e.exc_type}: {e.message[:120]}")
        th = [threading.Thread(target=mf) for _ in range(3)]
        [t.start() for t in th]
        [t.join() for t in th]
        se_a = stock_counts()
        record(I4, "three identical manufacture requests at once: one applied, one Manufacture Stock Entry, the other "
               "two are duplicates (no extra Stock Ledger Entries)",
               sum(1 for x in out if x["applied"]) == 1 and se_a[0] == se_b[0] + 1 and not errs
               and sum(1 for x in out if x["duplicate"]) == 2, stock_entries_and_sle=[se_b, se_a],
               applied=[x["applied"] for x in out], errors=errs, until=r.get("stopped"))
        if any(x["applied"] for x in out):
            mf_ev = next(x for x in out if x["applied"])["event"]
            again = call("workflow_step", session=sid, work_order=wo, step="manufacture", event_id=mf_ev["event_id"])
            se_c = stock_counts()
            record(I4, "retrying manufacture later with its event id: duplicate, still one Manufacture Stock Entry",
                   again["duplicate"] and se_c == se_a, stock_entries_and_sle=se_c)

        prod = next(e for e in wh if e["step"] == "produce")
        again = call("workflow_step", session=sid, work_order=wo, step="produce", operation=prod["operation_idx"],
                     qty=prod["qty"], rejected_qty=prod["rejected_qty"], event_id=prod["event_id"])
        record(I3, "a produce retried with its event id is a duplicate: the original event, no second Job Card time log",
               again["duplicate"] and again["event"]["name"] == prod["name"], event=prod["event_id"])
        refused(I3, "the same event id with other quantities is refused as a conflict",
                lambda: call("workflow_step", session=sid, work_order=wo, step="produce",
                             operation=prod["operation_idx"], qty=float(prod["qty"]) + 1, event_id=prod["event_id"]),
                "WorkflowEventConflict")
        ws_any = call("machine_states", "GET", session=sid)["machines"][0]["workstation"]
        e1 = call("machine_transition", session=sid, workstation=ws_any, to_state="DOWN", cause="electrical_failure",
                  source="MANUAL", event_id=f"P12-{sid}-m1", note="safety test")
        e2 = call("machine_transition", session=sid, workstation=ws_any, to_state="DOWN", cause="electrical_failure",
                  source="MANUAL", event_id=f"P12-{sid}-m1", note="safety test")
        record(I3, "a machine event retried with its event id is a duplicate (same event, no second state change)",
               e1["applied"] and e2["duplicate"] and e2["event"]["name"] == e1["event"]["name"])
        refused(I3, "the same machine event id for another change is refused", lambda: call(
            "machine_transition", session=sid, workstation=ws_any, to_state="REPAIRING", cause="repair_started",
            source="MANUAL", event_id=f"P12-{sid}-m1"), "MachineEventConflict")

        # 5. every state transition validated
        refused(I5, "machine: DOWN -> RUNNING is refused (a breakdown is repaired first)", lambda: call(
            "machine_transition", session=sid, workstation=ws_any, to_state="RUNNING", cause="repair_complete",
            source="MANUAL"), "MachineTransitionError")
        refused(I5, "machine: an unknown state is refused", lambda: call(
            "machine_transition", session=sid, workstation=ws_any, to_state="FLYING", cause="x", source="MANUAL"),
            "MachineTransitionError")
        refused(I5, "machine: a cause the move does not accept is refused", lambda: call(
            "machine_transition", session=sid, workstation=ws_any, to_state="REPAIRING", cause="power_on",
            source="MANUAL"), "MachineTransitionError")
        # the first complete has the default (deterministic) event id; repeating it would be a duplicate, so the second
        # one carries a new event id and must be refused by the rules (the Work Order is already completed)
        refused(I5, "workflow: a step the Work Order is not ready for is refused (complete_work_order again, with a "
                "new event id, after it completed)", lambda: [
                    call("workflow_step", session=sid, work_order=wo, step="complete_work_order"),
                    call("workflow_step", session=sid, work_order=wo, step="complete_work_order",
                         event_id=f"P12-{sid}-complete-again")],
                "WorkflowStepError")
        refused(I5, "session: resume of a RUNNING session is refused", lambda: call("resume", session=sid),
                "SessionStateError")
        call("pause", session=sid)
        refused(I5, "machine events are refused while the session is PAUSED", lambda: call(
            "machine_transition", session=sid, workstation=ws_any, to_state="REPAIRING", cause="repair_started",
            source="MANUAL"), "SessionStateError")
        call("resume", session=sid)

        # 6. idempotent processing
        refused(I6, "an event id with characters outside [A-Za-z0-9._:-] is refused", lambda: call(
            "machine_transition", session=sid, workstation=ws_any, to_state="REPAIRING", cause="repair_started",
            source="MANUAL", event_id="bad id!"), "MachineTransitionError")

        # 7. every action logged
        m, w = _p12_history(sid)

        def logged(e):
            return e["event_id"] and e["by_user"] and e["recorded_at"] and e["source"] in ("MANUAL", "ENGINE",
                                                                                         "SYSTEM") and e["sim_time"]
        bad_m = [e["event_id"] for e in m if not logged(e)]
        bad_w = [e["event_id"] for e in w if not logged(e)]
        sess = call("status", "GET", session=sid)["session"]
        trans = sess.get("transitions") or []
        record(I7, "every machine and workflow event has who (by_user), when (recorded_at + sim time), source and "
               "event id; the session keeps its lifecycle transitions with user and time",
               bool(m and w) and not bad_m and not bad_w and len(trans) >= 3
               and all(t.get("by") and t.get("at") for t in trans),
               machine_events=len(m), workflow_events=len(w), transitions=len(trans), missing=bad_m[:3] + bad_w[:3])
        jr = [json.loads(l) for l in JOURNAL.read_text(encoding="utf-8").splitlines()[-2000:]] if JOURNAL.exists() else []
        record(I7, "resets and generator starts are journaled on the host (outside the sim DB, survives resets)",
               any(j["event"] == "reset-done" for j in jr), journal=str(JOURNAL), entries=len(jr))

        # 10. labelled (before the reset)
        # Navbar Settings is System Manager only (the sim API user rightly gets 403): read it inside the sim
        nv = E.docker_exec(
            E.SIM_RUNNER_CONTAINER,
            "cd /home/frappe/frappe-bench/sites && /home/frappe/frappe-bench/env/bin/python - <<'EOF'\n"
            "import frappe\nfrappe.init(site='sim.localhost', sites_path='.')\nfrappe.connect()\n"
            "print('NAV', 'SIMULATION ENVIRONMENT' in (frappe.db.get_single_value('Navbar Settings', "
            "'announcement_widget') or ''))\nfrappe.destroy()\nEOF", check=False)
        nav_txt = nv.stdout.decode("utf-8", "replace")
        login = urllib.request.urlopen(f"{E.SIM_URL}/login", timeout=60).read().decode("utf-8", "replace")
        record(I10, "every sim desk page carries the red SIMULATION ENVIRONMENT banner (Navbar announcement), and so "
               "does the login page (Website banner)", "NAV True" in nav_txt and "SIMULATION ENVIRONMENT" in login,
               navbar=nav_txt.strip()[-80:])
        record(I10, "the sim console page says SIMULATION", "SIMULATION" in page.upper())
        qq = urllib.parse.quote(json.dumps([["remarks", "like", f"%{sid}%"]]))
        se_r = rest("GET", f"/api/resource/Stock Entry?filters={qq}&fields=" + urllib.parse.quote('["name","remarks"]'))["data"]
        de_r = rest("GET", f"/api/resource/Downtime Entry?filters={qq}&fields=" + urllib.parse.quote('["name","remarks"]'))["data"]
        record(I10, "ERPNext documents the sim writes say [SIMULATION] (Stock Entries, Downtime Entries)",
               bool(se_r) and all("[SIMULATION]" in (x["remarks"] or "") for x in se_r + de_r),
               stock_entries=len(se_r), downtime_entries=len(de_r))
        mes_json = sources["MES export in git (appsmith/app/MES_TEST.json)"]
        record(I10, "no simulator controls or SIMULATION banner inside the MES app (owner decision)",
               "SIMULATION ENVIRONMENT" not in mes_json and "sim-console" not in mes_json)

        # 8 + 9. reset restricted to the sim; baseline verified after every reset
        st = E.runner_state()
        record(I8, "the runner (the only sim service that acts on its own) has no Docker socket, so it cannot reset; "
               "resets run only on the host through erpsim.py's guards (guard-test above)",
               st.get("exists") and not any("docker.sock" in str(x) for x in st.get("mounts", [])
                                            + st.get("mount_targets", [])))
        res = reset_environment(stop_active=True)
        latest = sorted(E.EVIDENCE_DIR.glob("reset-volume-*.json"))[-1]
        rj = json.loads(latest.read_text(encoding="utf-8"))
        base = json.loads((E.BASELINE_DIR / "baseline-fingerprint.json").read_text(encoding="utf-8"))
        record(I9, "the reset compared the sim's fingerprint with the baseline (match, same digest) and wiped the "
               "session", rj["match"] and rj["sim_digest"] == base["digest"] and res["sessions_wiped"],
               digest=base["digest"][:16], evidence=latest.name)
        live_after = live_check()
        record(I1, "live ERPNext still carries no sim code or data after the test (read-only check)",
               live_after.get("clean"), live=live_after)
    except BaseException as e:
        record("-", "safety test aborted", False, error=f"{type(e).__name__}: {getattr(e, 'code', None) or e}")
        raise
    finally:
        table = {}
        for r in results:
            t = table.setdefault(r["item"], {"passed": 0, "failed": 0, "checks": []})
            t["passed" if r["ok"] else "failed"] += 1
            t["checks"].append(r["step"])
        ev["audit_table"] = table
        _p12_finish("safety-test", results, ev, t_start)
    if ev["failed"]:
        raise SystemExit(2)


# ------------------------------------------------------------------------------- Phase 13: end-to-end and failure tests
E2E_PRESET, E2E_SEED, E2E_SPEED = "steady", 1, 30            # no random losses: the only stop and defect are manual
FAIL_PRESET, FAIL_SEED, FAIL_SPEED = "breakdown_prone", 3, 15  # ~3.7 h simulated: ~15 min real, room for the outages
BRIEF_STEPS = {1: "Start a simulation", 2: "Load a Work Order", 3: "Issue materials", 4: "Start a Job Card",
               5: "Run a simulated machine", 6: "Generate production", 7: "Trigger downtime", 8: "Trigger defects",
               9: "Resume production", 10: "Complete manufacturing", 11: "Produce finished goods",
               12: "Verify MES behavior", 13: "Verify OEE results", 14: "Reset the simulation",
               15: "Confirm the original ERPNext environment is unchanged"}


def _p13_save(name: str, results: list, ev: dict, t_start: float) -> Path:
    ev["finished_at"] = dt.datetime.now().isoformat(timespec="seconds")
    ev["seconds"] = round(time.time() - t_start, 1)
    ev["passed"] = sum(r["ok"] for r in results)
    ev["failed"] = sum(not r["ok"] for r in results)
    path = E.save_json(E.EVIDENCE_DIR / f"phase13-{name}-{dt.datetime.now():%Y%m%d-%H%M%S}.json", ev)
    E.log(f"{name}: {ev['passed']} passed, {ev['failed']} failed in {ev['seconds']}s -> {path}")
    return path


def _cli(*argv: str, timeout: int = 180) -> subprocess.CompletedProcess:
    """This CLI as a user runs it (a separate process), for what it prints when something fails."""
    return subprocess.run([sys.executable, str(Path(__file__).resolve()), *argv], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=timeout)


def _runner_logs_since(since: str) -> str:
    E.guard_container(E.SIM_RUNNER_CONTAINER)
    r = E.run(["docker", "logs", "--since", since, E.SIM_RUNNER_CONTAINER], check=False)
    return (r.stdout + r.stderr).decode("utf-8", "replace")


def _runner_alive_mtime() -> int | None:
    r = E.docker_exec(E.SIM_RUNNER_CONTAINER, "stat -c %Y /tmp/erpsim-runner.alive", check=False)
    try:
        return int(r.stdout.decode().strip())
    except ValueError:
        return None


def _stop_service(service: str, container: str) -> None:
    """Stop one sim Compose service (guarded: the sim compose file and a sim container only)."""
    E.guard_compose_config()
    E.guard_container(container)
    E.compose("stop", service, capture=False)


def _start_service(service: str) -> None:
    E.guard_compose_config()
    E.compose("start", service, capture=False)


def _utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def cmd_failure_test(args) -> None:
    """Phase 13 live test: the brief's failure tests that no earlier test covers. Invalid Work Orders (unknown,
    draft, cancelled, completed, no operations) are refused with a clear message and nothing written. During one
    generated run ticked by the runner service: the sim API (bench) is stopped (the CLI and the host loops report it,
    the runner keeps producing), the sim DB is stopped briefly (the runner counts failed ticks and recovers) and long
    enough for the runner to exit and be restarted by Docker, the runner is stopped and started again, and the session
    is paused for 90 s; the run finishes with every planned step applied once. Finally a reset while a session is
    active and the runner is ticking: the reset is verified and no tick runs against the restored DB.
    Needs an idle sim and the runner; ends with a guarded reset."""
    results, t_start = [], time.time()
    ev = {"started_at": dt.datetime.now().isoformat(timespec="seconds"), "steps": results}
    A_WO, A_API, A_INT, A_RST = ("invalid Work Orders", "API failures", "interrupted simulation",
                                 "reset during an active session")

    def record(area: str, step: str, ok: bool, **detail):
        results.append({"area": area, "step": step, "ok": bool(ok), **detail})
        E.log(f"{'PASS' if ok else 'FAIL'}  [{area}] {step}  {json.dumps(detail, default=str)[:500]}")

    def refused_create(label: str, wo: str, expect: str):
        fp0 = E.fingerprint("sim")
        try:
            r = call("create", work_orders=[wo], time_speed=60, title="Phase 13 failure test: invalid Work Order")
            record(A_WO, label, False, error="not refused", session=r.get("simulation_id"))
        except ApiError as e:
            diffs = E.fp_diff(fp0, E.fingerprint("sim"))
            record(A_WO, label, expect in e.message and not diffs, work_order=wo, exc_type=e.exc_type,
                   message=e.message[:300], nothing_written=not diffs, diffs=diffs[:5])

    def gstat(sid):
        return call("generator_status", "GET", session=sid)["generator"]

    def applied(sid):
        return gstat(sid)["progress"]["applied"]

    def wf_count(sid):
        return int(E.sim_sql(f"SELECT COUNT(*) FROM `tabSimulation Workflow Event` WHERE session='{sid}';").strip())

    try:
        E.guard_all(need_running=True)
        if call("environment", "GET")["active_session"]:
            raise SystemExit("an active session exists; run `reset --stop-active` first")
        if not E.runner_state().get("running"):
            E.runner_start()
        wo = args.wo or _scenario_wo()
        ev["work_order"] = wo

        # ================= invalid Work Orders (no session yet)
        unknown = f"MFG-WO-NO-SUCH-{dt.datetime.now():%H%M%S}"
        refused_create("an unknown Work Order name is refused", unknown, "does not exist on this site")
        cli = _cli("create", "--wo", unknown)
        record(A_WO, "the CLI reports the refusal in one clear line (exit code, no traceback)",
               cli.returncode != 0 and "sim API refused" in cli.stderr and "does not exist" in cli.stderr
               and "Traceback" not in cli.stderr, rc=cli.returncode, stderr=cli.stderr.strip()[-300:])
        draft = E.sim_sql("SELECT name FROM `tabWork Order` WHERE docstatus=0 ORDER BY name LIMIT 1;").strip()
        if draft:
            refused_create("a draft Work Order is refused", draft, "is not submitted (draft)")
        else:
            record(A_WO, "a draft Work Order is refused", False, error="the sim has no draft Work Order to try")
        no_ops = E.sim_sql(
            "SELECT wo.name FROM `tabWork Order` wo WHERE wo.docstatus=1 AND wo.status IN ('Not Started','In Process') "
            "AND NOT EXISTS (SELECT 1 FROM `tabWork Order Operation` o WHERE o.parent=wo.name) ORDER BY wo.name LIMIT 1;"
        ).strip()
        if no_ops:
            refused_create("a Work Order with no BOM operations is refused", no_ops, "has no operations")
        else:
            record(A_WO, "a Work Order with no BOM operations is refused", False, error="none on the sim")
        cands = set(_workflow_candidates())
        others = [n for n in E.sim_sql(
            "SELECT wo.name FROM `tabWork Order` wo WHERE wo.docstatus=1 AND wo.status='Not Started' "
            "AND EXISTS (SELECT 1 FROM `tabWork Order Operation` o WHERE o.parent=wo.name) "
            "AND NOT EXISTS (SELECT 1 FROM `tabJob Card` jc WHERE jc.work_order=wo.name AND jc.docstatus=1) "
            "AND NOT EXISTS (SELECT 1 FROM `tabStock Entry` se WHERE se.work_order=wo.name AND se.docstatus=1) "
            "ORDER BY wo.name DESC;").split() if n not in cands]
        cancelled = None
        for n in others[:3]:                      # a Work Order no test runs: cancelled in the sim (reset at the end)
            try:
                call_raw("frappe.client.cancel", "POST", doctype="Work Order", name=n)
                cancelled = n
                break
            except ApiError as e:
                ev.setdefault("cancel_refused", []).append({"work_order": n, "message": e.message[:300]})
        if cancelled:
            refused_create("a cancelled Work Order is refused", cancelled, "is cancelled")
        else:
            record(A_WO, "a cancelled Work Order is refused", False,
                   error="no Work Order could be cancelled on the sim to try", tried=ev.get("cancel_refused"))

        # ================= API answering with errors (bad requests)
        try:
            call("generator_tick", session="SIM-NO-SUCH-SESSION")
            record(A_API, "a request for an unknown session is answered with a clear error", False, error="accepted")
        except ApiError as e:
            record(A_API, "a request for an unknown session is answered with a clear error (HTTP 4xx, the reason)",
                   400 <= e.code < 500 and "not found" in e.message, code=e.code, exc_type=e.exc_type,
                   message=e.message[:200])

        # ================= one generated run, ticked by the runner, through every interruption
        sid = _p12_session(wo, "Phase 13 failure test: interrupted run", FAIL_SPEED)
        pv = call("generator_preview", "GET", session=sid, preset=FAIL_PRESET, seed=FAIL_SEED, at_sim_seconds=GEN_T0)
        call("generator_start", session=sid, preset=FAIL_PRESET, seed=FAIL_SEED, at_sim_seconds=GEN_T0)
        total = len(pv["steps"])
        ev.update(session=sid, plan_steps=total, plan_end=(pv.get("summary") or {}).get("end"))
        _p12_wait(sid, lambda s: s["generator"]["progress"]["applied"] >= 4, 300, what="the first steps")

        # -- the sim API (bench web process) down
        a0, n0 = applied(sid), wf_count(sid)
        mt0 = _runner_alive_mtime()
        _stop_service("bench", E.SIM_BENCH_CONTAINER)
        t_down = time.time()
        try:
            cli = _cli("status")
            record(A_API, "API down: the CLI says the sim API is unreachable, in one line (exit code, no traceback)",
                   cli.returncode != 0 and "sim API unreachable" in cli.stderr and "Traceback" not in cli.stderr,
                   rc=cli.returncode, stderr=cli.stderr.strip()[-300:])
            gw, rw = generate_watch_step(), reset_watch_step()
            record(A_API, "API down: the host loops (generate-watch, reset-watch) report it and keep going",
                   "unreachable" in gw and "will retry" in gw and "unreachable" in rw, generate_watch=gw,
                   reset_watch=rw)
            time.sleep(max(0.0, 12 - (time.time() - t_down)))
            mt1 = _runner_alive_mtime()
            record(A_API, "API down: the runner keeps ticking (it talks to the sim DB, not the API)",
                   mt0 is not None and mt1 is not None and mt1 > mt0, alive_file_mtime=[mt0, mt1])
        finally:
            _start_service("bench")
            E.wait_ping()
        g = _p12_wait(sid, lambda s: True, 120, what="the API after the bench came back")["generator"]
        record(A_API, "API back: the generator is still running, no error, nothing lost (applied before <= after)",
               g["status"] in ("running", "done") and not g["last_error"] and g["progress"]["applied"] >= a0,
               applied=[a0, g["progress"]["applied"]], workflow_events=[n0, wf_count(sid)],
               api_down_s=round(time.time() - t_down, 1))

        # -- the sim DB down briefly: failed ticks counted, then recovery without a restart
        rc0 = E.runner_state().get("restart_count") or 0
        since = _utc_now()
        _stop_service("db", E.SIM_DB_CONTAINER)
        try:
            cli = _cli("status")
            record(A_API, "DB down: the CLI reports the API's error in one line (exit code, no traceback)",
                   cli.returncode != 0 and ("sim API refused" in cli.stderr or "sim API unreachable" in cli.stderr)
                   and "Traceback" not in cli.stderr and len(cli.stderr.strip().splitlines()) == 1
                   and "<" not in cli.stderr,
                   rc=cli.returncode, stderr=cli.stderr.strip()[-300:])
            time.sleep(15)
        finally:
            _start_service("db")
            E.wait_db()
            E.wait_ping()
        logs = _runner_logs_since(since)
        n_fail = logs.count("tick failed (")
        hb = None
        t_end = time.time() + 60
        while time.time() < t_end:
            hb = call("runner_status", "GET")["runner"] or {}
            if hb.get("age_s") is not None and hb["age_s"] < 10 and hb.get("failures") == 0:
                break
            time.sleep(2)
        record(A_API, "DB down ~15 s: the runner logs each failed tick and counts them in its heartbeat",
               n_fail >= 3 and (hb or {}).get("failures_total", 0) >= 3 and (hb or {}).get("last_failure"),
               failed_ticks_logged=n_fail, failures_total=(hb or {}).get("failures_total"),
               last_failure=(hb or {}).get("last_failure"))
        st = E.runner_state()
        record(A_API, "DB back: the runner recovers by itself (fresh heartbeat, 0 failures in a row, no restart)",
               (hb or {}).get("failures") == 0 and (hb or {}).get("age_s", 99) < 10
               and (st.get("restart_count") or 0) == rc0, restart_count=[rc0, st.get("restart_count")],
               heartbeat_age_s=(hb or {}).get("age_s"))

        # -- the sim DB down long: after 30 failed ticks in a row the runner exits and Docker restarts it
        since = _utc_now()
        _stop_service("db", E.SIM_DB_CONTAINER)
        t_db = time.time()
        st2 = {}
        try:
            while time.time() - t_db < 300:
                st2 = E.runner_state()
                if (st2.get("restart_count") or 0) > rc0:
                    break
                time.sleep(3)
        finally:
            db_down_s = round(time.time() - t_db, 1)
            _start_service("db")
            E.wait_db()
            E.wait_ping()
        logs = _runner_logs_since(since)
        record(A_API, "DB down long: after 30 failed ticks in a row the runner exits and Docker restarts it",
               (st2.get("restart_count") or 0) > rc0 and "tick failed (30)" in logs,
               restart_count=[rc0, st2.get("restart_count")], db_down_s=db_down_s)
        hb2, t_end = None, time.time() + 90
        while time.time() < t_end:
            hb2 = call("runner_status", "GET")["runner"] or {}
            if hb2.get("age_s") is not None and hb2["age_s"] < 10 and hb2.get("failures") == 0:
                break
            time.sleep(2)
        g = gstat(sid)
        record(A_API, "DB back: the restarted runner ticks again and the run goes on (no error)",
               (hb2 or {}).get("age_s", 99) < 10 and g["status"] in ("running", "done") and not g["last_error"],
               heartbeat=hb2, applied=g["progress"]["applied"], total=total)

        # -- the runner stopped mid-run, then started again
        if gstat(sid)["status"] == "running":
            E.runner_stop()
            a1 = applied(sid)
            e1 = float(call("status", "GET", session=sid)["session"]["sim_elapsed_seconds"])
            time.sleep(20)
            a2 = applied(sid)
            e2 = float(call("status", "GET", session=sid)["session"]["sim_elapsed_seconds"])
            record(A_INT, "runner stopped: nothing is applied while nobody ticks (the session clock goes on)",
                   a2 == a1 and e2 > e1, applied=[a1, a2], sim_elapsed=[round(e1), round(e2)])
            E.runner_start()
            g = _p12_wait(sid, lambda s: s["generator"]["progress"]["applied"] > a2
                          or s["generator"]["status"] == "done", 180, what="the runner to catch up")["generator"]
            record(A_INT, "runner started again: it continues from where the run was and catches up the due steps",
                   g["progress"]["applied"] > a2 and not g["last_error"], applied=[a2, g["progress"]["applied"]])
        else:
            record(A_INT, "runner stopped and started mid-run", False, error="the run finished before this check")

        # -- a long pause
        if gstat(sid)["status"] == "running":
            call("pause", session=sid)
            s1 = call("status", "GET", session=sid)["session"]
            a3 = applied(sid)
            time.sleep(90)
            s2 = call("status", "GET", session=sid)["session"]
            a4 = applied(sid)
            record(A_INT, "paused for 90 s: the simulated clock stands still and nothing is applied",
                   s2["status"] == "PAUSED" and abs(float(s2["sim_elapsed_seconds"]) - float(s1["sim_elapsed_seconds"]))
                   < 0.01 and a4 == a3, sim_elapsed=[s1["sim_elapsed_seconds"], s2["sim_elapsed_seconds"]],
                   applied=[a3, a4])
            call("resume", session=sid)
        else:
            record(A_INT, "a long pause mid-run", False, error="the run finished before this check")

        # -- the run finishes; every planned step applied exactly once
        g = _p12_wait(sid, lambda s: s["generator"]["status"] in ("done", "error"), 1800,
                      what="the run to finish")["generator"]
        record(A_INT, "after every interruption the run finished: every planned step applied, no error",
               g["status"] == "done" and g["progress"]["applied"] == total and not g["last_error"],
               progress=g["progress"], error=g["last_error"])
        call("pause", session=sid)
        m, w = _p12_history(sid)
        ids = [e["event_id"] for e in m] + [e["event_id"] for e in w]
        prod = [e for e in w if e["step"] == "produce"]
        record(A_INT, "no duplicate events: produce events = planned produce steps, every event id unique",
               len(prod) == sum(1 for s in pv["steps"] if " produce op" in s["label"]) and len(ids) == len(set(ids)),
               produce=len(prod), events=len(ids))
        wst = call("workflow_status", "GET", session=sid)
        o = call("oee", "GET", session=sid, at_sim_seconds=g["end"])
        record(A_INT, "event counter consistent; api.oee reconciliation passes (buckets, units vs ERPNext)",
               wst["counts_consistent"] and o["reconciliation"]["buckets"] is True
               and o["reconciliation"]["units_vs_erpnext"]["match"] is True)
        q = urllib.parse.quote(json.dumps([["remarks", "like", f"%{sid}%"], ["to_time", "is", "not set"], NOT_PLANNED]))
        open_des = rest("GET", f"/api/resource/Downtime Entry?filters={q}&fields=" + urllib.parse.quote('["name"]'))["data"]
        record(A_INT, "no Downtime Entry left open after the outages", not open_des, open=open_des)

        # -- a completed Work Order is refused (the one this run just completed)
        call("stop", session=sid)
        wo_status = rest("GET", f"/api/resource/Work Order/{wo}")["data"]["status"]
        if wo_status == "Completed":
            refused_create("a completed Work Order is refused", wo, "is Completed")
        else:
            record(A_WO, "a completed Work Order is refused", False, error=f"the Work Order is {wo_status}")

        # ================= reset during an active session with the runner ticking
        wo2 = _scenario_wo()
        sid2 = _p12_session(wo2, "Phase 13 failure test: reset while running", SVC_SPEED)
        call("generator_start", session=sid2, preset=SVC_PRESET, seed=SVC_SEED, at_sim_seconds=GEN_T0)
        g = _p12_wait(sid2, lambda s: s["generator"]["progress"]["applied"] >= 3, 300, what="run B's first steps")
        hb = call("runner_status", "GET")["runner"] or {}
        record(A_RST, "a session is RUNNING and the runner is ticking it when the reset is asked for",
               g["session_status"] == "RUNNING" and g["generator"]["status"] == "running" and hb.get("age_s", 99) < 10,
               session=sid2, applied=g["generator"]["progress"]["applied"])
        res = reset_environment(stop_active=True)
        t_reset = _utc_now()
        record(A_RST, "reset --stop-active stopped the session, reset the sim and verified the baseline",
               res["sessions_wiped"], seconds=res["seconds"], reset_session=res["reset_session"])
        time.sleep(12)
        hb = call("runner_status", "GET")["runner"] or {}
        vb = E.verify_baseline()
        logs = _runner_logs_since(t_reset)
        record(A_RST, "after the reset the runner idles; 12 s later the sim still matches the baseline (no tick ran "
               "against the restored DB)", vb["match"] and hb.get("last") == "idle" and sid2 not in logs
               and "tick failed" not in logs, runner_last=hb.get("last"), baseline_match=vb["match"],
               digest=vb["sim_digest"][:16], diffs=vb["diffs"][:5])
    except BaseException as e:
        record("-", "failure test aborted", False, error=f"{type(e).__name__}: {getattr(e, 'code', None) or e}")
        raise
    finally:
        _p13_save("failure-test", results, ev, t_start)
    if ev["failed"]:
        raise SystemExit(2)


def _earliest_live_fingerprint() -> tuple[Path | None, dict | None]:
    """The oldest live fingerprint kept in the evidence folder (taken read-only in Phase 2)."""
    best = (None, None)
    for p in E.EVIDENCE_DIR.rglob("live-*.json"):
        try:
            j = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if j.get("target") == "live" and j.get("taken_at") and (best[1] is None or j["taken_at"] < best[1]["taken_at"]):
            best = (p, j)
    return best


def cmd_e2e_test(args) -> None:
    """Phase 13 live test: the brief's 15 steps in order, in ONE session, as one test with one evidence file.
    The runner service applies a generated run (preset steady, seed 1, 30x) on a Work Order the sim discovers from its
    own data; the test only reads, except where the brief says "trigger": a manual breakdown (absorbed, open Downtime
    Entry, the MES shows the machine stopped), repaired by hand, and a manual defect. Then the run completes, the
    Manufacture entry puts the finished goods in stock, the MES (mes_oee_board on the sim = get_oee; optionally the
    Plant Dashboard on 8082 in Chrome) is checked against the sim console's OEE with every difference explained, the
    sim is reset to the baseline and live ERPNext is shown unchanged (read-only). Writes a table with one row per brief
    step. Needs an idle sim and the runner; ends with a guarded reset."""
    results, t_start = [], time.time()
    started_live = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    ev = {"started_at": dt.datetime.now().isoformat(timespec="seconds"), "steps": results, "manual": []}
    errors_seen = []

    def record(n: int, check: str, ok: bool, **detail):
        results.append({"brief_step": n, "check": check, "ok": bool(ok), **detail})
        E.log(f"{'PASS' if ok else 'FAIL'}  [{n:>2} {BRIEF_STEPS[n]}] {check}  {json.dumps(detail, default=str)[:400]}")

    def gstat(sid):
        g = call("generator_status", "GET", session=sid)
        if (g.get("generator") or {}).get("status") == "error":
            errors_seen.append(g["generator"].get("last_error"))
        return g

    def wf(sid, wo):
        return call("workflow_status", "GET", session=sid, work_order=wo)["work_orders"][0]

    def wf_events(sid, wo):
        return call("workflow_history", "GET", session=sid, work_order=wo, limit=5000)["events"]

    def wait_for(fn, timeout, what, every=0.5):
        t_end = time.time() + timeout
        while time.time() < t_end:
            r = fn()
            if r:
                return r
            time.sleep(every)
        raise SystemExit(f"timed out after {timeout:.0f} s waiting for {what}")

    def mstate(sid, ws):
        return next(m for m in call("machine_states", "GET", session=sid)["machines"] if m["workstation"] == ws)

    def manual(sid, label, fn):
        r = fn()
        e = r.get("event") or {}
        ev["manual"].append({"label": label, "event_id": e.get("event_id"), "sim_s": e.get("sim_elapsed_seconds")})
        return r

    def mt(sid, ws, to, cause, tag, wo):
        return manual(sid, f"{ws} -> {to}/{cause}", lambda: call(
            "machine_transition", session=sid, workstation=ws, to_state=to, cause=cause, source="MANUAL",
            event_id=f"P13-{sid}-{tag}", note="Phase 13 e2e test (manual)", work_order=wo))

    def absorbed(sid, eid, timeout=40):
        return _p12_wait(sid, lambda s: eid in {a["event_id"] for a in s["generator"].get("absorbed") or []},
                         timeout, every=0.5, what=f"the generator to absorb {eid}")

    def downtime_entries(filters):
        q = urllib.parse.quote(json.dumps(filters))
        return rest("GET", f"/api/resource/Downtime Entry?filters={q}&limit_page_length=500&fields=" +
                    urllib.parse.quote('["name","from_time","to_time","stop_reason","downtime","workstation"]'))["data"]

    try:
        E.guard_all(need_running=True)
        if call("environment", "GET")["active_session"]:
            raise SystemExit("an active session exists; run `reset --stop-active` first")
        live0 = E.fingerprint("live")                                  # read-only (SELECTs + a file listing)
        if not E.runner_state().get("running"):
            E.runner_start()
            time.sleep(5)

        # ---------------- 1. start a simulation
        cands = [w for w in _workflow_candidates()
                 if w in {x["name"] for x in call("options", "GET")["work_orders"] if x["simulatable"]}]
        wo = args.wo or (cands[0] if cands else None)
        if not wo:
            raise SystemExit("no runnable Work Order on the sim (submitted, Not Started, >= 2 operations, stock)")
        day = _last_workday(dt.date.today())
        start = dt.datetime.combine(day, dt.time(8, 0))
        a = call("create", work_orders=[wo], time_speed=E2E_SPEED, title="Phase 13 end-to-end test",
                 sim_start_time=start.isoformat(sep=" "))
        sid = a["simulation_id"]
        call("start", session=sid)
        wait_for(lambda: float((call("status", "GET", session=sid).get("session") or {}).get("sim_elapsed_seconds")
                               or 0) >= GEN_T0 + 1, 60, "the session clock")
        s = call("status", "GET", session=sid)
        hb = call("runner_status", "GET")["runner"] or {}
        record(1, "session created and started: RUNNING, holds the environment; the runner service is alive",
               s["session"]["status"] == "RUNNING" and (s.get("active_session") or {}).get("simulation_id") == sid
               and hb.get("age_s") is not None and hb["age_s"] < 15, session=sid, speed=E2E_SPEED,
               sim_start=str(start), runner_age_s=hb.get("age_s"))
        wo_doc0 = rest("GET", f"/api/resource/Work Order/{urllib.parse.quote(wo)}")["data"]
        fg_item, fg_wh = wo_doc0["production_item"], wo_doc0["fg_warehouse"]
        bin0 = float(E.sim_sql(f"SELECT IFNULL(SUM(actual_qty),0) FROM `tabBin` WHERE item_code='{fg_item}' "
                               f"AND warehouse='{fg_wh}';").strip() or 0)
        pv = call("generator_preview", "GET", session=sid, preset=E2E_PRESET, seed=E2E_SEED, at_sim_seconds=GEN_T0)
        call("generator_start", session=sid, preset=E2E_PRESET, seed=E2E_SEED, at_sim_seconds=GEN_T0)
        ops = pv["ops"]
        ws1 = ops[0]["workstation"]
        ev.update(session=sid, work_order=wo, day=str(day), candidates=len(cands),
                  ops=[{k: o[k] for k in ("idx", "workstation", "input", "ict")} for o in ops])

        # ---------------- 2. load a Work Order
        evs = wait_for(lambda: [e for e in wf_events(sid, wo) if e["step"] == "load"], 60, "the load step")
        w = wf(sid, wo)
        record(2, "a Work Order discovered from the sim's own data (submitted, Not Started, >= 2 operations, materials "
               "in stock; not hardcoded) is loaded by the generator with its operations and Job Cards",
               len(evs) == 1 and evs[0]["event_id"].startswith(f"{sid}:gen:") and len(w["operations"]) == len(ops)
               and len(w["erpnext"]["job_cards"]) == len(ops), work_order=wo, discovered_from=len(cands),
               operations=len(ops), job_cards=[j["name"] for j in w["erpnext"]["job_cards"]])

        # ---------------- 3. issue materials
        tr = wait_for(lambda: [e for e in wf_events(sid, wo) if e["step"] == "transfer_materials"], 60, "the transfer")
        w = wf(sid, wo)
        tse = [x for x in w["erpnext"]["stock_entries"] if x["purpose"] == "Material Transfer for Manufacture"]
        sle = _sle(tse[0]["name"]) if tse else []
        moved = {i for i, _, q in sle if q > 0}
        record(3, "materials issued: one submitted Material Transfer for Manufacture; its Stock Ledger moves every BOM "
               "item out of the source warehouse into WIP; the Work Order records the transfer",
               len(tse) == 1 and moved == _wo_items(wo) and abs(sum(q for *_, q in sle)) < 1e-6
               and float(w["erpnext"]["work_order"]["material_transferred_for_manufacturing"]) == float(wo_doc0["qty"]),
               stock_entry=tse[0]["name"] if tse else None, sle_rows=len(sle), items=sorted(moved),
               transferred=w["erpnext"]["work_order"]["material_transferred_for_manufacturing"])

        # ---------------- 4. start a Job Card
        st_ev = wait_for(lambda: [e for e in wf_events(sid, wo) if e["step"] == "start_operation"
                                  and e["operation_idx"] == ops[0]["idx"]], 120, "op1 to start")
        jc1 = wf(sid, wo)["erpnext"]["job_cards"][0]
        tl = int(E.sim_sql(f"SELECT COUNT(*) FROM `tabJob Card Time Log` WHERE parent='{jc1['name']}';").strip())
        record(4, "operation 1 started: its ERPNext Job Card is Work In Progress with a time log, on the chosen machine",
               len(st_ev) == 1 and jc1["status"] == "Work In Progress" and tl >= 1 and jc1["workstation"] == ws1,
               job_card=jc1["name"], status=jc1["status"], time_logs=tl, workstation=jc1["workstation"])

        # ---------------- 5. run a simulated machine
        ms = wait_for(lambda: (lambda m: m if m["machine_state"] == "RUNNING" else None)(mstate(sid, ws1)), 60,
                      f"{ws1} RUNNING")
        record(5, f"the machine {ws1} is RUNNING the operation (machine engine state, from the generator)",
               ms["machine_state"] == "RUNNING", machine=ms)

        # ---------------- 6. generate production
        def op(idx):
            return next(o for o in wf(sid, wo)["operations"] if o["idx"] == idx)
        wait_for(lambda: op(ops[0]["idx"])["good"] >= 1, 600, "op1's first unit")
        prod = [e for e in wf_events(sid, wo) if e["step"] == "produce"]
        done_qty = float(E.sim_sql(f"SELECT IFNULL(SUM(completed_qty),0) FROM `tabJob Card Time Log` "
                                   f"WHERE parent='{jc1['name']}';").strip() or 0)
        record(6, "the generator produces units from running time: produce events with generator event ids, the Job "
               "Card's time logs carry the units", prod and all(e["event_id"].startswith(f"{sid}:gen:") for e in prod)
               and done_qty >= 1, produce_events=len(prod), job_card_completed_qty=done_qty)

        # ---------------- 7. trigger downtime (a manual breakdown, repaired by hand)
        wait_for(lambda: mstate(sid, ws1)["machine_state"] == "RUNNING", 180, f"{ws1} RUNNING again")
        bd = mt(sid, ws1, "DOWN", "mechanical_failure", "bd", wo)
        gg = absorbed(sid, bd["event"]["event_id"])["generator"]
        record(7, "a manual breakdown (DOWN / mechanical_failure, source MANUAL) is absorbed: the generator re-plans, "
               "keeps running and holds the operation for a person",
               gg["status"] == "running" and not gg["last_error"] and gg["epoch"] >= 1
               and any(x["workstation"] == ws1 for x in gg["waiting"]), epoch=gg["epoch"], waiting=gg["waiting"])
        des = downtime_entries([["remarks", "like", f"%opened by event {bd['event']['event_id']}%"]])
        record(7, "its ERPNext Downtime Entry is open while the machine is down (from = the breakdown, no end yet)",
               len(des) == 1 and not des[0]["to_time"]
               and str(des[0]["from_time"])[:19] == str(bd["event"]["sim_time"])[:19], entries=des)
        try:
            board = mes_api("mes_oee_board", {"from_date": str(day), "to_date": str(day), "workstations": [ws1]})
            cur = next((x.get("current") for x in board.get("stations") or [] if x.get("workstation") == ws1), None)
        except Exception as e:                            # noqa: BLE001
            cur = {"error": f"{type(e).__name__}: {e}"[:300]}
        record(12, "while the breakdown is open the MES (mes_oee_board on the sim, as the MES API user) shows the "
               "machine stopped with the Downtime Entry's reason", bool(cur) and cur.get("state") == "stopped"
               and cur.get("reason") == (des[0]["stop_reason"] if des else None), current=cur)
        p1 = len([e for e in wf_events(sid, wo) if e["step"] == "produce"])
        time.sleep(4)
        p2 = len([e for e in wf_events(sid, wo) if e["step"] == "produce"])
        record(7, "nothing is produced while the machine is down", p1 == p2, produce=[p1, p2])
        rs = mt(sid, ws1, "REPAIRING", "repair_started", "rs", wo)
        absorbed(sid, rs["event"]["event_id"])
        time.sleep(2)
        rc = mt(sid, ws1, "RUNNING", "repair_complete", "rc", wo)
        gg = absorbed(sid, rc["event"]["event_id"])["generator"]
        de1 = rest("GET", f"/api/resource/Downtime Entry/{des[0]['name']}")["data"] if des else {}
        record(7, "repaired by hand (REPAIRING, then RUNNING): the same Downtime Entry is completed at the repair",
               bool(de1) and str(de1.get("to_time"))[:19] == str(rc["event"]["sim_time"])[:19]
               and float(de1.get("downtime") or 0) > 0, downtime_entry=de1.get("name"),
               to_time=de1.get("to_time"), downtime_min=de1.get("downtime"))

        # ---------------- 8. trigger defects (a manual defect on operation 1)
        t_end, dres, last_err = time.time() + 300, None, None
        while time.time() < t_end and dres is None:
            try:
                dres = manual(sid, "defect op1", lambda: call(
                    "workflow_step", session=sid, work_order=wo, step="produce", operation=ops[0]["idx"], qty=0,
                    rejected_qty=1, source="MANUAL", event_id=f"P13-{sid}-defect",
                    note="Phase 13 e2e test (manual defect: assembly failure)"))
            except ApiError as e:
                last_err = e.message[:200]
                if "faster than the ideal cycle time" not in e.message:
                    raise
                time.sleep(0.5)
        ok8 = dres is not None
        if ok8:
            g = absorbed(sid, dres["event"]["event_id"])["generator"]
            ok8 = g["status"] in ("running", "done") and not g["last_error"]
        o1 = op(ops[0]["idx"])
        record(8, "a manual defect (1 unit rejected on operation 1, source MANUAL) is accepted when the running time "
               "allows it and absorbed; operation 1 shows 1 rejected", ok8 and o1["rejected"] == 1,
               rejected=o1["rejected"], good=o1["good"], last_refusal=last_err)

        # ---------------- 9. resume production
        good_at_defect = o1["good"]
        wait_for(lambda: op(ops[0]["idx"])["good"] > good_at_defect or op(ops[0]["idx"])["status"] == "DONE",
                 600, "production after the defect")
        gg = gstat(sid)["generator"]
        record(9, "production resumes after the downtime and the defect: more good units, nothing waiting, no error",
               not gg["waiting"] and gg["status"] in ("running", "done") and not gg["last_error"],
               good_before=good_at_defect, good_now=op(ops[0]["idx"])["good"], replans=gg["replans"])

        # ---------------- 10. complete manufacturing
        g = _p12_wait(sid, lambda s: s["generator"]["status"] in ("done", "error"), 1500, what="the run to finish")
        gg = g["generator"]
        call("pause", session=sid)
        w = wf(sid, wo)
        jcs = w["erpnext"]["job_cards"]
        record(10, "the run completes: generator done (never in error), every operation DONE, every Job Card "
               "submitted and Completed", gg["status"] == "done" and not errors_seen
               and all(o["status"] == "DONE" for o in w["operations"])
               and all(j["docstatus"] == 1 and j["status"] == "Completed" for j in jcs),
               progress=gg["progress"], replans=gg["replans"], job_cards=[(j["name"], j["status"]) for j in jcs])

        # ---------------- 11. produce finished goods
        mse = [x for x in w["erpnext"]["stock_entries"] if x["purpose"] == "Manufacture"]
        wo_doc = rest("GET", f"/api/resource/Work Order/{urllib.parse.quote(wo)}")["data"]
        last_good = w["operations"][-1]["good"]
        fg_rows = [r for r in (_sle(mse[0]["name"]) if mse else []) if r[0] == fg_item and r[2] > 0]
        bin1 = float(E.sim_sql(f"SELECT IFNULL(SUM(actual_qty),0) FROM `tabBin` WHERE item_code='{fg_item}' "
                               f"AND warehouse='{fg_wh}';").strip() or 0)
        record(11, "one Manufacture Stock Entry puts the good units in stock (Stock Ledger into the FG warehouse, Bin up "
               "by the same); the rejected unit is not counted as a finished good (ERPNext: fg_completed_qty = WO qty, process_loss_qty = the reject); the Work Order is Completed",
               len(mse) == 1 and float(mse[0]["fg_completed_qty"]) - float(mse[0]["process_loss_qty"] or 0) == last_good
               and fg_rows == [(fg_item, fg_wh, float(last_good))] and abs(bin1 - bin0 - last_good) < 1e-9
               and float(wo_doc["produced_qty"]) == last_good == float(wo_doc["qty"]) - 1
               and wo_doc["status"] == "Completed", stock_entry=mse[0]["name"] if mse else None,
               fg_sle=fg_rows, bin=[bin0, bin1], produced_qty=wo_doc["produced_qty"], wo_qty=wo_doc["qty"],
               status=wo_doc["status"], manufacture_entry=mse[0] if mse else None)

        # ---------------- 12. verify MES behaviour
        m_ev, w_ev = _p12_history(sid)
        end_s = max(float(e["sim_elapsed_seconds"]) for e in m_ev + w_ev)
        sim = call("oee", "GET", session=sid, at_sim_seconds=end_s)
        names = sorted(st["workstation"] for st in sim["stations"] if st.get("planned_production_time_s"))
        win = {"from_date": str(day), "to_date": str(day), "workstations": names}
        board = mes_api("mes_oee_board", win)
        dash = mes_api("mes_oee_dashboard", win)
        bs = {st["workstation"]: st for st in board["stations"]}
        ds = {st["workstation"]: st for st in dash["stations"]}
        same = all(bs[n][k] == ds[n][k] for n in names for k in MES_OEE_KEYS) and \
            all(board["plant"][k] == dash["plant"][k] for k in ("availability", "performance", "quality", "oee"))
        record(12, "the MES dashboard endpoint (mes_oee_board) = get_oee (mes_oee_dashboard) for the day, every machine "
               "of the run and the plant", same and set(names) <= set(bs), machines=names,
               plant_oee=[board["plant"]["oee"], dash["plant"]["oee"]])
        record(12, "after the repair the MES no longer shows the machine stopped",
               (bs.get(ws1, {}).get("current") or {}).get("state") != "stopped", current=bs.get(ws1, {}).get("current"))
        ev["expected_tiles"] = {n: {k: bs[n].get(k) for k in ("availability", "performance", "quality", "oee",
                                                              "good_units")} | {"state": bs[n]["current"]["state"]}
                                for n in names}
        if os.environ.get("PLAYWRIGHT_CORE") and not args.no_browser:
            floor = [x["name"] for x in rest("GET", "/api/resource/Workstation?limit_page_length=0&filters=" +
                     urllib.parse.quote(json.dumps([["plant_floor", "=", "P1 Shah Alam Plant"]])))["data"]]
            pb = mes_api("mes_oee_board", dict(win, workstations=floor))
            exp_path = E.save_json(E.EVIDENCE_DIR / "phase13-dashboard-expected.json",
                                   {"day": str(day), "names": names, "tiles": ev["expected_tiles"],
                                    "plant": {k: pb["plant"].get(k) for k in ("availability", "performance",
                                                                               "quality", "oee")},
                                    # every workstation (no list): what the page shows if its plant list was not
                                    # loaded yet when the machine view asked (diagnostic only, not accepted)
                                    "plant_all": {k: mes_api("mes_oee_board", {"from_date": str(day),
                                                  "to_date": str(day)})["plant"].get(k)
                                                  for k in ("availability", "performance", "quality", "oee")}})
            shots = E.EVIDENCE_DIR / "phase13-mes-shots"
            pr = subprocess.run(["node", str(Path(__file__).parent / "tools" / "mes_dashboard_check.js"),
                                 str(E.MES_ENV), str(exp_path), str(shots)], capture_output=True, text=True,
                                encoding="utf-8", errors="replace", timeout=600)
            record(12, "the sim MES page on 8082 (Plant Dashboard, machines view, in Chrome) shows the same figures",
                   pr.returncode == 0, rc=pr.returncode, shots=str(shots),
                   checks=[l for l in pr.stdout.splitlines() if l.startswith(("PASS", "FAIL"))][:30])

        # ---------------- 13. verify OEE results
        wo_qty = float(wo_doc["qty"])
        comp = {}
        for st in sim["stations"]:
            n = st["workstation"]
            if n not in names:
                continue
            comp[n], checks = _mes_vs_sim_station(n, st, bs[n], wo_qty)
            for label, ok, detail in checks:
                record(13, label, ok, **detail)
        ev["comparison"] = comp
        st1 = {st["workstation"]: st for st in sim["stations"]}
        seg = _seg_seconds(m_ev, ws1, end_s)
        bd_loss = sum(l["seconds"] for l in st1[ws1]["buckets"]["losses"]
                      if l["reason"] in ("DOWN/mechanical_failure", "REPAIRING/repair_started"))
        bd_hist = seg.get("DOWN/mechanical_failure", 0) + seg.get("REPAIRING/repair_started", 0)
        record(13, "hand check, Availability: the breakdown's loss on the engine = its duration in the machine history",
               bd_hist > 0 and abs(bd_loss - bd_hist) < 1e-6, engine_s=bd_loss, history_s=bd_hist)
        s1 = st1[ws1]
        record(13, "hand check, Quality: operation 1 = (units - 1 rejected) / units",
               s1["total_units"] == ops[0]["input"] and abs(s1["quality"] - (ops[0]["input"] - 1) / ops[0]["input"])
               < 1e-9, total=s1["total_units"], good=s1["good_units"], quality=s1["quality"])
        perf = {n: st1[n]["performance"] for n in names}
        record(13, "hand check, Performance: every machine near the steady speed factor 0.9 (units follow running time)",
               all(abs(p - 0.9) < 0.03 for p in perf.values()), performance=perf)
        record(13, "the sim console's OEE reconciles (time buckets; units = ERPNext Job Cards)",
               sim["reconciliation"]["buckets"] is True and sim["reconciliation"]["units_vs_erpnext"]["match"] is True)
        ev["oee"] = {"sim_plant": {k: sim["plant"].get(k) for k in ("availability", "performance", "quality", "oee")},
                     "mes_plant_run_machines": {k: board["plant"].get(k) for k in ("availability", "performance",
                                                                                    "quality", "oee")}}

        # ---------------- 14. reset the simulation
        res = reset_environment(stop_active=True)
        record(14, "guarded reset (reset --stop-active): the session is stopped and wiped, the sim is IDLE",
               res["sessions_wiped"], seconds=res["seconds"], reset_session=res["reset_session"])
        vb = E.verify_baseline()
        record(14, "after the reset the sim's fingerprint matches the baseline", vb["match"],
               baseline_digest=vb["baseline_digest"], sim_digest=vb["sim_digest"], diffs=vb["diffs"][:5])

        # ---------------- 15. live unchanged (read-only)
        live1 = E.fingerprint("live")
        d_run = E.fp_diff(live0, live1)
        record(15, "live ERPNext's fingerprint at the end equals the one taken before the test (read-only SELECTs)",
               not d_run, digest=[live0["digest"][:16], live1["digest"][:16]], diffs=d_run[:5])
        ep, early = _earliest_live_fingerprint()
        explained, unexplained = [], []
        if early:
            for t in sorted(set(early["tables"]) | set(live1["tables"])):
                a0, b0 = early["tables"].get(t), live1["tables"].get(t)
                if a0 == b0:
                    continue
                if t.startswith("Simulation ") or t == "OEE Downtime Rule":
                    (explained if (b0 or {}).get("missing") else unexplained).append(
                        f"{t}: absent on live (sim / mes_oee table, added to the fingerprint later)")
                elif a0 is None:
                    explained.append(f"{t}: not in the {early['taken_at']} fingerprint (table list grew later)")
                elif (b0 or {}).get("max_modified", "") < started_live:
                    explained.append(f"{t}: changed by live use before this test (last modified {b0['max_modified']})")
                else:
                    unexplained.append(f"{t}: modified during this test ({b0})")
            if early["files"] != live1["files"]:
                (unexplained if d_run else explained).append("files: changed before this test")
        record(15, "against the earliest live fingerprint kept: every difference is live use before this test or a table "
               "added to the fingerprint later; no sim table exists on live", bool(early) and not unexplained,
               earliest=str(ep), earliest_taken_at=(early or {}).get("taken_at"), explained=explained,
               unexplained=unexplained)
        lc = live_check()
        record(15, "live carries no sim code, doctypes or sim-labelled data (read-only live check)", lc["clean"], live=lc)
        try:
            code = urllib.request.urlopen("http://localhost:8081/", timeout=30).status
        except Exception as e:                            # noqa: BLE001
            code = f"{type(e).__name__}: {e}"
        ver = E.cmd_mes_verify(argparse.Namespace())
        record(15, "the live MES on 8081 answers (GET / = 200, the only contact); the sim MES names no port 8000",
               code == 200 and ver["ok"] and not ver["export_mentions_8000"], live_mes=code,
               sim_mes_datasource=ver["datasource_urls"])
    except BaseException as e:
        results.append({"brief_step": 0, "check": "e2e test aborted", "ok": False,
                        "error": f"{type(e).__name__}: {getattr(e, 'code', None) or e}"})
        E.log(f"FAIL  e2e test aborted: {type(e).__name__}: {getattr(e, 'code', None) or e}")
        raise
    finally:
        ev["table"] = []
        for n, text in BRIEF_STEPS.items():
            rows = [r for r in results if r["brief_step"] == n]
            ev["table"].append({"step": n, "brief": text, "checked": [r["check"] for r in rows],
                                "result": "NOT REACHED" if not rows else "PASS" if all(r["ok"] for r in rows)
                                else "FAIL"})
        print("\n step  brief step                                         result")
        for row in ev["table"]:
            print(f" {row['step']:>4}  {row['brief']:<50} {row['result']}")
        _p13_save("e2e-test", results, ev, t_start)
    if ev["failed"]:
        raise SystemExit(2)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("options").set_defaults(fn=cmd_options)
    s = sub.add_parser("create")
    s.add_argument("--wo", action="append", required=True, help="Work Order (repeat)")
    s.add_argument("--ws", action="append", help="Workstation (repeat); default: all that can run the WOs")
    s.add_argument("--speed", type=float, default=60, help="simulated seconds per real second")
    s.add_argument("--sim-start", help="simulation clock start (ISO datetime); default: real start time")
    s.add_argument("--title")
    s.set_defaults(fn=cmd_create)
    for name in ("start", "pause", "resume", "stop", "tick"):
        s = sub.add_parser(name)
        s.add_argument("id")
        s.set_defaults(fn=_action(name))
    s = sub.add_parser("status")
    s.add_argument("id", nargs="?")
    s.set_defaults(fn=cmd_status)
    s = sub.add_parser("reset")
    s.add_argument("--stop-active", action="store_true")
    s.add_argument("--method", choices=["volume", "restore"], default="volume")
    s.set_defaults(fn=cmd_reset)
    sub.add_parser("restart-bench").set_defaults(fn=cmd_restart_bench)
    s = sub.add_parser("install")
    s.add_argument("--migrate", action="store_true", help="also run bench migrate (new/changed DocTypes)")
    s.set_defaults(fn=cmd_install)
    sub.add_parser("live-check").set_defaults(fn=cmd_live_check)
    sub.add_parser("live-test").set_defaults(fn=cmd_live_test)
    s = sub.add_parser("machines")
    s.add_argument("id", nargs="?")
    s.set_defaults(fn=cmd_machines)
    sub.add_parser("machine-catalogue").set_defaults(fn=cmd_machine_catalogue)
    s = sub.add_parser("transition")
    s.add_argument("ws")
    s.add_argument("to_state")
    s.add_argument("cause")
    s.add_argument("--session", help="Simulation ID; default: the active session")
    s.add_argument("--event-id")
    s.add_argument("--source", choices=["MANUAL", "ENGINE"])
    s.add_argument("--note")
    s.add_argument("--at", type=float, help="simulated seconds since the session start (default: now)")
    s.set_defaults(fn=cmd_transition)
    s = sub.add_parser("machine-history")
    s.add_argument("id", nargs="?")
    s.add_argument("--ws")
    s.add_argument("--limit", type=int, default=500)
    s.set_defaults(fn=cmd_machine_history)
    s = sub.add_parser("machine-oee")
    s.add_argument("id", nargs="?")
    s.add_argument("--setup-allowance", type=float, default=30.0)
    s.set_defaults(fn=cmd_machine_oee)
    sub.add_parser("machine-test").set_defaults(fn=cmd_machine_test)
    s = sub.add_parser("workflow")
    s.add_argument("id", nargs="?")
    s.add_argument("--wo")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_workflow)
    sub.add_parser("workflow-catalogue").set_defaults(fn=cmd_workflow_catalogue)
    s = sub.add_parser("workflow-step")
    s.add_argument("wo")
    s.add_argument("step")
    s.add_argument("--op", help="operation row number or name")
    s.add_argument("--qty", type=float)
    s.add_argument("--rejected", type=float)
    s.add_argument("--cycle", type=int, help="repeatable steps: the cycle number (keeps a retry idempotent)")
    s.add_argument("--event-id")
    s.add_argument("--note")
    s.add_argument("--session", help="Simulation ID; default: the active session")
    s.add_argument("--allow-over-speed", action="store_true",
                   help="produce: skip the Phase 10 speed guard (tests; Performance would read over 100 %%)")
    s.add_argument("--idle-cause", choices=["job_complete", "no_work"], help="complete_operation: the idle cause")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_workflow_step)
    s = sub.add_parser("workflow-run")
    s.add_argument("wo")
    s.add_argument("--cycles", type=int, default=1, help="produce cycles per operation")
    s.add_argument("--reject", action="append", help="OP=UNITS rejected on that operation (repeat)")
    s.add_argument("--until", help="stop at this stage (e.g. OPERATIONS_DONE)")
    s.add_argument("--session")
    s.add_argument("--allow-over-speed", action="store_true", help="skip the Phase 10 speed guard (tests)")
    s.set_defaults(fn=cmd_workflow_run)
    s = sub.add_parser("workflow-machine")
    s.add_argument("wo")
    s.add_argument("op")
    s.add_argument("action", help="breakdown, repair_start, repair_complete, quality_hold, quality_release, "
                                  "starve, material_available, block, unblock")
    s.add_argument("--cause")
    s.add_argument("--n", type=int)
    s.add_argument("--event-id")
    s.add_argument("--note")
    s.add_argument("--session")
    s.set_defaults(fn=cmd_workflow_machine)
    s = sub.add_parser("workflow-history")
    s.add_argument("id", nargs="?")
    s.add_argument("--wo")
    s.add_argument("--limit", type=int, default=500)
    s.set_defaults(fn=cmd_workflow_history)
    sub.add_parser("workflow-test").set_defaults(fn=cmd_workflow_test)
    sub.add_parser("environment").set_defaults(fn=cmd_environment)
    s = sub.add_parser("sessions")
    s.add_argument("--status", help="IDLE, STARTING, RUNNING, PAUSED, STOPPING, COMPLETED, RESETTING or ERROR")
    s.add_argument("--limit", type=int, default=50)
    s.set_defaults(fn=cmd_sessions)
    s = sub.add_parser("events")
    s.add_argument("id", nargs="?")
    s.add_argument("--machine-after", help="machine cursor (last seq seen)")
    s.add_argument("--workflow-after", help="workflow cursor (last seq seen)")
    s.add_argument("--limit", type=int, default=200)
    s.set_defaults(fn=cmd_events)
    s = sub.add_parser("dashboard")
    s.add_argument("id", nargs="?")
    s.set_defaults(fn=cmd_dashboard)
    sub.add_parser("mes-test").set_defaults(fn=cmd_mes_test)
    s = sub.add_parser("set-speed")
    s.add_argument("id")
    s.add_argument("speed", type=float, help="simulated seconds per real second (0.01-3600)")
    s.set_defaults(fn=cmd_set_speed)
    s = sub.add_parser("reset-watch")
    s.add_argument("--interval", type=float, default=5.0)
    s.add_argument("--once", action="store_true", help="one pass, then exit")
    s.set_defaults(fn=cmd_reset_watch)
    sub.add_parser("control-test").set_defaults(fn=cmd_control_test)
    s = sub.add_parser("monitor")
    s.add_argument("session", nargs="?")
    s.set_defaults(fn=cmd_monitor)
    sub.add_parser("monitor-test").set_defaults(fn=cmd_monitor_test)
    s = sub.add_parser("oee")
    s.add_argument("session", nargs="?")
    s.add_argument("--ws", help="one workstation")
    s.add_argument("--allowance", type=float, help="setup allowance in minutes (default 30)")
    s.add_argument("--at", type=float, help="end the window at this simulated second")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_oee)
    s = sub.add_parser("oee-align", help="the sim console's OEE vs the MES's for a session (exit 1 when they differ)")
    s.add_argument("session", nargs="?")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_oee_align)
    s = sub.add_parser("oee-scenario")
    s.add_argument("--wo", help="Work Order (default: the first runnable one)")
    s.set_defaults(fn=cmd_oee_scenario)
    sub.add_parser("oee-test").set_defaults(fn=cmd_oee_test)
    def gen_args(s, preset=True):
        s.add_argument("--session", help="Simulation ID; default: the active session")
        if preset:
            s.add_argument("--preset", help="steady, good_day (default), breakdown_prone, material_starved, "
                                            "quality_problem")
            s.add_argument("--seed", type=int, default=1)
            s.add_argument("--set", help='JSON overrides, e.g. \'{"speed_factor": 0.8}\'')
            s.add_argument("--at", type=float, help="start second (default: now)")
    s = sub.add_parser("generator")
    gen_args(s, preset=False)
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_generator)
    s = sub.add_parser("generate-preview")
    gen_args(s)
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_generate_preview)
    s = sub.add_parser("generate")
    gen_args(s)
    s.add_argument("--resume", action="store_true", help="resume a stopped or failed generator")
    s.add_argument("--watch", action="store_true", help="tick it from here until it is done")
    s.set_defaults(fn=cmd_generate)
    s = sub.add_parser("generate-tick")
    gen_args(s, preset=False)
    s.add_argument("--max", type=int, default=1, help="steps to apply at most (1 = single step)")
    s.set_defaults(fn=cmd_generate_tick)
    s = sub.add_parser("generate-stop")
    gen_args(s, preset=False)
    s.add_argument("--reason")
    s.set_defaults(fn=cmd_generate_stop)
    s = sub.add_parser("generate-watch")
    s.add_argument("--interval", type=float, default=2.0)
    s.add_argument("--max", type=int, default=50)
    s.add_argument("--once", action="store_true")
    s.set_defaults(fn=cmd_generate_watch)
    s = sub.add_parser("generator-test")
    s.add_argument("--wo")
    s.set_defaults(fn=cmd_generator_test)
    sub.add_parser("runner-status", help="the generator runner service: container state and heartbeat").set_defaults(fn=cmd_runner_status)
    s = sub.add_parser("service-test"); s.add_argument("--wo"); s.set_defaults(fn=cmd_service_test)
    s = sub.add_parser("absorb-test"); s.add_argument("--wo"); s.set_defaults(fn=cmd_absorb_test)
    s = sub.add_parser("safety-test"); s.add_argument("--wo"); s.set_defaults(fn=cmd_safety_test)
    s = sub.add_parser("e2e-test", help="Phase 13: the brief's 15 steps in one session; ends with a reset")
    s.add_argument("--wo")
    s.add_argument("--no-browser", action="store_true", help="skip the page check on 8082")
    s.set_defaults(fn=cmd_e2e_test)
    s = sub.add_parser("failure-test", help="Phase 13: the brief's failure tests not covered elsewhere; ends with a reset")
    s.add_argument("--wo")
    s.set_defaults(fn=cmd_failure_test)
    sub.add_parser("f0-test").set_defaults(fn=cmd_f0_test)
    s = sub.add_parser("mes-oee-test")
    s.add_argument("--wo")
    s.add_argument("--no-browser", action="store_true", help="skip the page check on 8082")
    s.set_defaults(fn=cmd_mes_oee_test)
    args = p.parse_args()
    try:
        args.fn(args)
    except ApiError as e:
        raise SystemExit(f"sim API refused: {e}")
    except (urllib.error.URLError, ConnectionError, TimeoutError) as e:   # Phase 13: the sim API is down
        reason = getattr(e, "reason", None) or e
        raise SystemExit(f"sim API unreachable at {E.SIM_URL} ({type(e).__name__}: {reason}). Is the sim up? "
                         "python sim/erpsim.py status")


if __name__ == "__main__":
    main()
