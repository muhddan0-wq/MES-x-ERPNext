"""The sim-only generator runner (Phase 12): ticks the active session's generator every ~2 s with no terminal open.

It runs as the Compose service "runner" of the erpsim project (sim/docker-compose.yml): the same bench image, the
sim's sites volume, no Docker socket, no published port, restart: unless-stopped. It talks to the sim database and
redis directly from inside the erpsim network (no API key needed) and refuses to start unless the sites folder is
the simulation site (sentinel file, site_config simulation_environment = 1, the sim DB, not the live site / DB), and
every tick runs guard.assert_simulation_site() again.

    cd /home/frappe/frappe-bench/sites && /home/frappe/frappe-bench/env/bin/python -u -m erpsim_session.runner --site sim.localhost

Each pass: frappe.init + connect, tick the active session's generator if it is running (generator.tick takes a
MariaDB named lock, so the runner and the host loop `simsession.py generate-watch` never tick at once), write a
heartbeat to redis (generator.RUNNER_KEY, shown in the sim console and generator_status) and to
/tmp/erpsim-runner.alive (the container health check), then frappe.destroy. Resets stay on the host
(`simsession.py reset-watch`): they need Docker, which this container does not have.
"""
from __future__ import annotations

import argparse
import json
import os
import signal
import socket
import sys
import time
import traceback

SENTINEL = "SIMULATION_ENVIRONMENT"
LIVE_SITE = "frontend"
LIVE_DB = "_3b87344c91a8f6dd"
SIM_DB = "_erpsim_sim"
ALIVE = "/tmp/erpsim-runner.alive"
_stop = False


def _on_signal(*_a):
    global _stop
    _stop = True


def site_problems(sites_path: str, site: str) -> list[str]:
    """The same checks as the bench start script, before anything connects."""
    out = []
    if site == LIVE_SITE:
        out.append("site is the live site")
    if not os.path.isfile(os.path.join(sites_path, SENTINEL)):
        out.append(f"no {SENTINEL} sentinel in {sites_path}")
    try:
        with open(os.path.join(sites_path, site, "site_config.json"), encoding="utf-8") as fh:
            cfg = json.load(fh)
    except (OSError, ValueError):
        return out + ["no readable site_config.json"]
    if cfg.get("simulation_environment") != 1:
        out.append("site_config simulation_environment is not 1")
    if cfg.get("db_name") == LIVE_DB or cfg.get("db_name") != SIM_DB:
        out.append(f"site DB {cfg.get('db_name')!r} is not the sim DB")
    return out


def tick_active(max_events: int = 50) -> dict:
    """Tick the active session's generator once, if it has a running one. Returns the tick result or a note."""
    from erpsim_session import generator, guard
    from erpsim_session.session import _holder
    guard.assert_simulation_site()
    holder = _holder(guard.environment_key())
    if not holder:
        return {"note": "idle"}
    if holder.status != "RUNNING":
        return {"simulation_id": holder.name, "note": f"session {holder.status}"}
    cfg = generator._config(holder.name)
    if not cfg or cfg.get("status") != generator.RUNNING:
        return {"simulation_id": holder.name, "note": "no running generator"}
    return generator.tick(holder.name, max_events=max_events)


def _summary(r: dict) -> str:
    from erpsim_session import generator
    if r.get("note"):
        return r["note"] if not r.get("simulation_id") else f"{r['simulation_id']}: {r['note']}"
    parts = [f"{r.get('simulation_id')}: {r.get('status')}"]
    if r.get("absorbed"):
        parts.append("absorbed " + "; ".join(a["what"] for a in r["absorbed"]))
    if r.get("applied"):
        parts.append("; ".join(f"{a['at']} s {a['label']}" for a in r["applied"])[:600])
        if r.get("progress"):
            parts.append(f"[{r['progress']['applied']}/{r['progress']['total']}]")
    if r.get("error"):
        parts.append("ERROR " + str(r["error"])[:300])
    if len(parts) == 1 and (r.get("progress") or {}).get("waiting"):
        parts.append("waiting: " + "; ".join(w["reason"] for w in r["progress"]["waiting"])[:300])
    if len(parts) == 1 and r.get("status") == generator.RUNNING:
        return "quiet"                                      # a tick with nothing due: not logged
    return "  ".join(parts)


def _note_failure(generator, failures: int, failures_total: int, last_failure: dict) -> None:
    """Phase 13: add the failure counters to the last heartbeat (redis), keeping its time of the last good tick, so the
    console and runner_status show a runner that is alive but failing (e.g. the sim DB is down). Best effort."""
    try:
        import frappe
        hb = frappe.cache().get_value(generator.RUNNER_KEY) or {}
        hb = hb if isinstance(hb, dict) else json.loads(hb)
        hb.update(failures=failures, failures_total=failures_total, last_failure=last_failure)
        frappe.cache().set_value(generator.RUNNER_KEY, hb, expires_in_sec=600)
    except Exception:
        pass


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="erpsim generator runner (sim only)")
    ap.add_argument("--site", default=os.environ.get("SITE_NAME", "sim.localhost"))
    ap.add_argument("--interval", type=float, default=float(os.environ.get("ERPSIM_RUNNER_INTERVAL", "2")))
    ap.add_argument("--max", type=int, default=50)
    ap.add_argument("--once", action="store_true")
    args = ap.parse_args(argv)
    signal.signal(signal.SIGTERM, _on_signal)
    signal.signal(signal.SIGINT, _on_signal)
    sites_path = os.getcwd()
    problems = site_problems(sites_path, args.site)
    if problems:
        print("erpsim runner: REFUSED, not the simulation site: " + "; ".join(problems), flush=True)
        time.sleep(60)                                      # no hot restart loop
        return 3
    import frappe
    from erpsim_session import generator
    print(f"erpsim runner: ticking {args.site} every {args.interval:g} s (pid {os.getpid()})", flush=True)
    ticks = failures = failures_total = 0
    last_failure = None
    last = None
    started = time.strftime("%Y-%m-%d %H:%M:%S")
    while not _stop:
        t = time.monotonic()
        try:
            frappe.init(site=args.site, sites_path=sites_path)
            frappe.connect()
            frappe.set_user("Administrator")
            r = tick_active(args.max)
            frappe.db.commit()
            ticks += 1
            failures = 0
            msg = _summary(r)
            frappe.cache().set_value(generator.RUNNER_KEY, {
                "at": str(frappe.utils.now_datetime()), "host": socket.gethostname(), "pid": os.getpid(),
                "started": started, "ticks": ticks, "interval_s": args.interval, "last": msg[:300],
                "failures": 0, "failures_total": failures_total, "last_failure": last_failure},
                expires_in_sec=600)
            with open(ALIVE, "w") as fh:
                fh.write(str(time.time()))
            if msg != last and msg not in ("idle", "quiet"):
                print(f"{time.strftime('%H:%M:%S')}  {msg}", flush=True)
            last = msg
        except Exception:
            failures += 1
            failures_total += 1
            tb = traceback.format_exc()
            last_failure = {"at_utc": time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime()), "in_a_row": failures,
                            "error": (tb.strip().splitlines() or ["?"])[-1][:300]}
            print(f"{time.strftime('%H:%M:%S')}  tick failed ({failures}):\n{tb[-1500:]}", flush=True)
            _note_failure(generator, failures, failures_total, last_failure)
            if failures >= 30:                              # e.g. the DB is gone: let Docker restart the container
                return 1
        finally:
            try:
                frappe.destroy()
            except Exception:
                pass
        if args.once:
            break
        time.sleep(max(args.interval - (time.monotonic() - t), 0.2))
    print("erpsim runner: stopped", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
