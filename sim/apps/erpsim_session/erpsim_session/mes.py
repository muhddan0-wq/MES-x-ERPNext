"""MES-facing read API on the erpsim site (Phase 6).

These calls give Appsmith one stable surface for the Simulation Centre:

  environment()                  is this the simulation, which session holds the environment, API version
  list_sessions(status, limit)   session history, newest first, filterable by status
  events(session, machine_after_seq, workflow_after_seq, limit)
                                 one chronological feed of machine and workflow events, with cursors
  dashboard(session)             environment + session + machines + production + the latest events in one call
  monitor(session)               live factory monitoring (Phase 8): machine states with time in each state,
                                 breakdowns and repair progress, quantities per Work Order reconciled with
                                 ERPNext, materials and shortages, and the event cursors to poll from

Every method is whitelisted in api.py and runs svc.authorize() first (simulation site, System Manager or
Simulation Manager). Nothing here writes; the write paths are the Phase 3-5 methods in api.py.
Bad input is refused with a ValidationError (HTTP 417), never silently corrected.
"""
from __future__ import annotations

import frappe
from frappe.utils import now_datetime

from erpsim_session import machine
from erpsim_session import mes_view as mv
from erpsim_session import session as svc
from erpsim_session import state_machine as sm
from erpsim_session import workflow
from erpsim_session.guard import environment_key

SESSION_FIELDS = ["name", "title", "status", "time_speed", "started_at", "stopped_at", "creation",
                  "generated_event_count", "sim_start_time"]


def _bad(exc: ValueError):
    frappe.throw(str(exc), frappe.ValidationError, title="Invalid request")


def _checked(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except ValueError as e:  # from mes_view validators
        _bad(e)


def environment() -> dict:
    env = environment_key()
    holder = svc._holder(env)
    return {
        "api_version": mv.API_VERSION,
        "mode": mv.MODE_SIMULATION,
        "environment": env,
        "simulation_environment": 1,
        "label": "ERPNext SIMULATION: production, stock and machine data are simulated",
        "environment_state": holder.status if holder else sm.IDLE,
        "active_session": holder.name if holder else None,
        "server_time": now_datetime(),
    }


def list_sessions(status=None, limit=None) -> dict:
    flt = _checked(mv.validate_status, status)
    n = _checked(mv.clamp_limit, limit, default=mv.DEFAULT_SESSION_LIMIT, maximum=mv.MAX_SESSION_LIMIT)
    filters = {"status": flt} if flt else {}
    rows = frappe.get_all(svc.DT, filters=filters, fields=SESSION_FIELDS, order_by="creation desc, name desc",
                          limit_page_length=n)
    return {"environment": environment_key(), "status_filter": flt, "count": len(rows), "sessions": rows}


def _tail(doctype: str, name: str, n: int) -> list[dict]:
    rows = frappe.get_all(doctype, filters={"session": name}, fields=["*"], order_by="seq desc",
                          limit_page_length=n)
    return list(reversed(rows))


def _resolve_active(session: str | None) -> str | None:
    if session:
        if not frappe.db.exists(svc.DT, session):
            frappe.throw(f"Simulation Session {session!r} not found.", frappe.DoesNotExistError)
        return session
    holder = svc._holder(environment_key())
    return holder.name if holder else None


def events(session=None, machine_after_seq=None, workflow_after_seq=None, limit=None) -> dict:
    # Input is checked before the session is looked up, so a malformed request is always a ValidationError.
    n = _checked(mv.clamp_limit, limit, default=mv.DEFAULT_EVENT_LIMIT, maximum=mv.MAX_EVENT_LIMIT)
    m_after = _checked(mv.parse_seq, machine_after_seq, "machine_after_seq")
    w_after = _checked(mv.parse_seq, workflow_after_seq, "workflow_after_seq")
    name = _resolve_active(session)
    if not name:
        frappe.throw("No active simulation session; pass session=<Simulation ID>.", frappe.ValidationError)
    m_events = machine.machine_history(name, None, n, m_after)["events"]
    w_events = workflow.history(name, None, n, w_after)["events"]
    feed = mv.merge_feeds(m_events, w_events, limit=n)
    return {"simulation_id": name, "count": len(feed), "events": feed,
            "cursor": mv.cursors(feed, m_after, w_after), "limit": n}


def _recent_events(name: str, n: int) -> list[dict]:
    m = [machine._event_out(frappe._dict(r)) for r in _tail(machine.EVENT_DT, name, n)]
    w = [workflow._event_out(frappe._dict(r)) for r in _tail(workflow.WF_DT, name, n)]
    return mv.merge_feeds(m, w, limit=10**9)[-n:]


def dashboard(session=None) -> dict:
    name = _resolve_active(session)
    env = environment()
    if not name:
        return {"environment": env, "active_session": None, "session": None, "machines": None,
                "progress": None, "recent_events": [],
                "recent_sessions": list_sessions(limit=5)["sessions"]}
    doc = frappe.get_doc(svc.DT, name)
    return {
        "environment": env,
        "active_session": name if doc.active_lock else None,
        "session": svc.summary(doc),
        "machines": machine.machine_states(name),
        "progress": workflow.status(name),
        "recent_events": _recent_events(name, mv.DASHBOARD_EVENTS),
        # One number the page can compare between polls: it moves on every machine or workflow event.
        "revision": doc.generated_event_count or 0,
    }


# --------------------------------------------------------------------------------------------------
# Live factory monitoring (Phase 8)
# --------------------------------------------------------------------------------------------------
MONITOR_EVENT_FIELDS = ["name", "seq", "event_id", "workstation", "from_state", "to_state", "cause", "cause_label",
                        "source", "sim_time", "sim_elapsed_seconds", "work_order", "mes_machine_issue",
                        "downtime_entry"]


def _materials(wo: str, view: dict) -> dict:
    """The Work Order's materials as ERPNext holds them now (the same read the check_materials step makes),
    plus the result of the workflow's last material check."""
    try:
        rows = workflow._material_rows(frappe.get_doc("Work Order", wo))
    except frappe.DoesNotExistError:
        return {"items": [], "shortages": [], "last_check": view.get("material_check"), "error": "Work Order not found"}
    short = [r for r in rows if r["shortage"] > 1e-9]
    keep = ("item_code", "warehouse", "operation", "required", "transferred", "needed", "available", "shortage")
    return {"items": [{k: r.get(k) for k in keep} for r in rows],
            "shortages": [{k: r.get(k) for k in keep} for r in short],
            "short_now": bool(short), "last_check": view.get("material_check"),
            "transferred": bool(view.get("transferred"))}


def monitor(session=None) -> dict:
    """Everything the live monitor shows, from the simulator's own tables and ERPNext's own records on the sim.
    Per-machine time in each state is derived from the machine event table in simulation time (no second
    store). Poll `revision` (or the `events` cursors in `cursor`) and re-read when it moves."""
    name = _resolve_active(session)
    env = environment()
    if not name:
        return {"environment": env, "session": None, "recent_sessions": list_sessions(limit=10)["sessions"]}
    doc = frappe.get_doc(svc.DT, name)
    summ = svc.summary(doc)
    summ.pop("production_state", None)
    states = machine.machine_states(name)
    now_el = states["sim_elapsed_seconds"]
    events = frappe.get_all(machine.EVENT_DT, filters={"session": name}, fields=MONITOR_EVENT_FIELDS,
                            order_by="seq asc", limit_page_length=0)
    wss = [m["workstation"] for m in states["machines"]]
    times = _checked(mv.time_in_state, events, wss, now_el)
    episodes = _checked(mv.breakdown_episodes, events, now_el)
    progress = workflow.status(name)

    jobs, work_orders = {}, []
    totals = {"good": 0.0, "rejected": 0.0, "fg_qty": 0.0, "loss_qty": 0.0, "planned": 0.0}
    for v in progress["work_orders"]:
        wo = v["work_order"]
        for o in v.get("operations") or []:
            if o.get("status") in ("RUNNING", "PAUSED") and o.get("workstation"):
                jobs[o["workstation"]] = {"work_order": wo, "operation_idx": o["idx"], "operation": o["operation"],
                                          "job_card": o.get("job_card"), "status": o["status"]}
        ops = v.get("operations") or []
        last_seq = max((o.get("sequence") or 0 for o in ops), default=0)
        last_ops = [o for o in ops if (o.get("sequence") or 0) == last_seq]
        good_out = sum(float(o.get("good") or 0) for o in last_ops)
        rejected = sum(float(o.get("rejected") or 0) for o in ops)
        erp_wo = (v.get("erpnext") or {}).get("work_order") or {}
        qty = float(v.get("qty") or erp_wo.get("qty") or 0)
        mismatches = mv.reconcile(v)
        work_orders.append({
            **v, "progress_pct": mv.progress_pct(v), "good_out": good_out, "rejected_total": rejected,
            "quantities_match": not mismatches, "mismatches": mismatches, "materials": _materials(wo, v)})
        totals["good"] += good_out
        totals["rejected"] += rejected
        totals["fg_qty"] += float(v.get("fg_qty") or 0) if v.get("manufactured") else 0.0
        totals["loss_qty"] += float(v.get("loss_qty") or 0) if v.get("manufactured") else 0.0
        totals["planned"] += qty

    open_eps = {e["workstation"]: e for e in episodes if e["phase"] != "CLOSED"}
    machines = []
    for m in states["machines"]:
        ws = m["workstation"]
        t = times[ws]
        machines.append({**m, "time": t["seconds"], "time_groups": t["groups"], "entries": t["entries"],
                         "time_total": t["total"], "job": jobs.get(ws), "breakdown": open_eps.get(ws),
                         "time_consistent": t["current_state"] == m["machine_state"]})
    wf_max = frappe.db.sql("SELECT COALESCE(MAX(seq), 0) FROM `tabSimulation Workflow Event` WHERE session=%s",
                           name)[0][0]
    return {
        "environment": env,
        "session": summ,
        "revision": doc.generated_event_count or 0,
        "cursor": {mv.MACHINE_KIND: max([int(e["seq"]) for e in events] or [0]), mv.WORKFLOW_KIND: int(wf_max)},
        "simulation_time": states["simulation_time"],
        "sim_elapsed_seconds": now_el,
        "accepting_events": states["accepting_events"],
        "machine_summary": states["summary"],
        "machines": machines,
        "breakdowns": episodes,
        "work_orders": work_orders,
        "totals": {k: round(v, 6) for k, v in totals.items()},
        "checks": {"cache_consistent": states["cache_consistent"],
                   "counts_consistent": progress["counts_consistent"],
                   "time_consistent": all(m["time_consistent"] for m in machines),
                   "quantities_match": all(w["quantities_match"] for w in work_orders)},
        "time_groups": {g: list(s) for g, s in mv.TIME_GROUPS.items()},
    }
