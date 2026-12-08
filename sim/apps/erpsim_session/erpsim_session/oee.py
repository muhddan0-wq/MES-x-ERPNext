"""OEE of a simulation session, computed by the unchanged mes_oee engine (Phase 9). Read-only.

    oee(session=None, workstation=None, setup_allowance_minutes=30, at_sim_seconds=None, include_segments=0)

The mes_oee package (repos/mes_oee) is importable on the sim bench but not installed on the sim site (owner
decision 2026-12-03): the sim image build copies it unchanged next to the sim apps. Nothing here re-implements a
formula: the engine (`mes_oee.engine.calc.calculate_oee`) computes A, P, Q and OEE per machine, and the live
app's own `mes_oee.plant` helpers build the cycle standards (`build_config`: OEE Cycle Standard, else Job Card
time_required / for_quantity) and add up stations and the plant (`summarise`, `plant_summary`).

Inputs (oee_feed.py says how each is mapped):
  STATE events and DowntimeRules     machine.oee_events (Phase 4)
  UNIT events                        the session's workflow `produce` events
  Job Card rows for cycle standards  ERPNext Job Cards of the session's Work Orders
Then oee_feed.buckets reconciles the time buckets and oee_insights adds the loss analytics and suggestions.

2026-12-08, one OEE for the sim and the MES:
  * every machine is measured inside the plant's working calendar (work_calendar.day_shifts: Workstation Working
    Hours, breaks between rows, holidays), the same windows the MES's mes_oee uses;
  * `mes_alignment` runs the MES's own calculation (mes_oee.api.load_inputs + mes_oee.plant.compute_oee, i.e. what
    the MES Plant Dashboard shows, from ERPNext's Job Cards, Downtime Entries and Defect Reports) over the same
    window and machines, and compares A, P, Q and OEE per machine and for the plant. It fails when they differ by more
    than ALIGN_TOLERANCE or when either side reads Performance above 100 %.
"""
from __future__ import annotations

import datetime as dt

import frappe
from frappe.utils import flt, now_datetime

from erpsim_session import machine
from erpsim_session import machine_state as ms
from erpsim_session import mes
from erpsim_session import mes_view as mv
from erpsim_session import oee_feed as feed
from erpsim_session import oee_insights as ins
from erpsim_session import work_calendar
from erpsim_session import workflow

JC_FIELDS = ["name", "work_order", "operation", "operation_id", "workstation", "production_item", "time_required",
             "for_quantity", "total_completed_qty", "process_loss_qty", "status", "docstatus"]
DEFINITIONS = {
    "availability": "Operating (RUNNING) time / planned production time. Planned production time = the session "
                    "window minus planned stops: OFFLINE, IDLE with no work or before the first job, and SETUP up to "
                    "the setup allowance per setup.",
    "performance": "Ideal cycle time x units made / operating time. Ideal cycle time: OEE Cycle Standard if one "
                   "exists, else the routing time per unit (Work Order Operation minutes / the quantity they are "
                   "for; else Job Card time_required / for_quantity), as in the live mes_oee.",
    "quality": "Good units / total units, per workflow produce event (good qty + rejected qty).",
    "oee": "Availability x Performance x Quality.",
    "oee_points": "A loss in seconds / planned production time x 100. OEE points + every loss's points = 100.",
    "working_time": "Each machine is measured inside its shift (Workstation Working Hours, else OEE Settings' default "
                    "shift) clipped to the session window; gaps between working-hour rows are planned breaks; time "
                    "outside the shift and holidays are not counted. The same windows as the MES's mes_oee.",
}
ALIGN_TOLERANCE = feed.ALIGN_TOLERANCE


def _engine():
    try:
        from mes_oee import __version__
        from mes_oee import plant
        from mes_oee.engine import calc, events as mev
    except ImportError as e:  # the image was built without the vendored engine
        frappe.throw(f"The mes_oee engine is not importable on this sim bench ({e}). Rebuild the sim image: "
                     "python sim/erpsim.py build, then python sim/erpsim.py up.")
    return __version__, plant, calc, mev


def _ts(value) -> dt.datetime | None:
    return feed._dt(value)


def _allowance(value) -> float:
    try:
        v = float(value if value not in (None, "") else ms.DEFAULT_SETUP_ALLOWANCE_MIN)
    except (TypeError, ValueError):
        frappe.throw(f"setup_allowance_minutes {value!r} is not a number", frappe.ValidationError)
    if v < 0:
        frappe.throw("setup_allowance_minutes must not be negative", frappe.ValidationError)
    return v


def _standards() -> list[dict]:
    """OEE Cycle Standards, if mes_oee's doctypes exist on this site (they do not on the sim today)."""
    if not frappe.db.exists("DocType", "OEE Cycle Standard"):
        return []
    return frappe.get_all("OEE Cycle Standard", fields=["workstation", "item_code", "ideal_cycle_time_s",
                                                        "effective_from", "effective_to", "is_assumption", "note"])


def oee(session=None, workstation=None, setup_allowance_minutes=None, at_sim_seconds=None, include_segments=0):
    version, plant, calc, mev = _engine()
    allowance = _allowance(setup_allowance_minutes)
    name = mes._resolve_active(session)
    if not name:
        frappe.throw("No active simulation session; pass session=<Simulation ID>.", frappe.ValidationError)
    if workstation and workstation not in machine._workstations(name):
        frappe.throw(f"Workstation {workstation!r} is not in session {name}.", frappe.ValidationError)
    export = machine.oee_events(name, workstation or None, allowance)
    w_start, w_end = _ts(export["window_start"]), _ts(export["window_end"])
    now_el = (w_end - w_start).total_seconds()
    as_of, until = None, now_el
    if at_sim_seconds not in (None, ""):
        try:
            until = float(at_sim_seconds)
        except (TypeError, ValueError):
            frappe.throw(f"at_sim_seconds {at_sim_seconds!r} is not a number", frappe.ValidationError)
        if until < 0 or until > now_el + 1.0:
            frappe.throw(f"at_sim_seconds {until:g} is outside the session's simulated time 0..{now_el:.3f}",
                         frappe.ValidationError)
        until = min(until, now_el)
        as_of = w_start + dt.timedelta(seconds=until)

    # --- inputs
    wf = workflow.status(name)
    wos = [v["work_order"] for v in wf["work_orders"]]
    items = {r.name: r.production_item for r in frappe.get_all("Work Order", filters={"name": ["in", wos or [""]]},
                                                               fields=["name", "production_item"])}
    produce = frappe.get_all(workflow.WF_DT, filters={"session": name, "step": feed.PRODUCE},
                             fields=["event_id", "step", "work_order", "operation_idx", "operation", "workstation",
                                     "qty", "rejected_qty", "sim_time", "sim_elapsed_seconds"],
                             order_by="seq asc", limit_page_length=0)
    jcs = frappe.get_all("Job Card", filters={"work_order": ["in", wos or [""]], "docstatus": ["<", 2]},
                         fields=JC_FIELDS, limit_page_length=0)
    rt = workflow.routing([j.name for j in jcs])        # the ideal cycle's routing time, as the MES reads it
    for j in jcs:
        j.update(rt.get(j.name) or {})
    until_dt = w_start + dt.timedelta(seconds=until)
    machines = export["workstations"]
    shifts = work_calendar.day_shifts(machines, w_start.date() - dt.timedelta(days=1), until_dt.date())
    calc_out = feed.calculate((plant, calc, mev), export, produce, items, jcs, standards=_standards(),
                              as_of=as_of, include_segments=bool(int(include_segments or 0)), shifts=shifts)
    stations, plant_sum, cfg = calc_out["stations"], calc_out["plant"], calc_out["cfg"]

    # --- reconciliation with ERPNext's Job Cards (only meaningful when the window holds every produce event)
    ops = [{**o, "work_order": v["work_order"]} for v in wf["work_orders"] for o in (v.get("operations") or [])
           if not workstation or o.get("workstation") == workstation]
    late = [p["event_id"] for p in produce if float(p.get("sim_elapsed_seconds") or 0) > until + 1e-6]
    if late:
        recon = {"match": None, "skipped": f"{len(late)} produce event(s) after the window end; ERPNext's totals "
                                           "include them", "stations": []}
    else:
        jc_map = {j.name: {"total_completed_qty": flt(j.total_completed_qty), "process_loss_qty": flt(j.process_loss_qty),
                           "for_quantity": flt(j.for_quantity)} for j in jcs}
        recon = feed.reconcile_units(stations, feed.erp_quantities(ops, jc_map))

    # --- analytics from the simulator's own episodes, cut at the window end (an event exactly at the end has no
    #     time in the window, so it starts no episode)
    m_events = frappe.get_all(machine.EVENT_DT, filters={"session": name}, fields=mes.MONITOR_EVENT_FIELDS,
                              order_by="seq asc", limit_page_length=0)
    m_events = [e for e in m_events if (not workstation or e["workstation"] == workstation)
                and float(e["sim_elapsed_seconds"] or 0) < until - 1e-6]
    breakdowns = mv.breakdown_episodes(m_events, until)
    setups = ins.state_episodes(m_events, ms.SETUP, until)
    analytics = ins.analyse(stations, plant_sum, breakdowns=breakdowns, setups=setups, operations=ops,
                            allowance_min=allowance)

    alignment = mes_alignment(stations, plant_sum, w_start, until_dt, machines)

    return {
        "simulation_id": name,
        "status": export["status"],
        "window": {"start": export["window_start"], "end": export["window_end"],
                   "calculated_until": stations[0]["calculated_until"] if stations else export["window_end"],
                   "sim_seconds": until, "partial": as_of is not None},
        "setup_allowance_minutes": allowance,
        "plant": plant_sum,
        "stations": stations,
        "reconciliation": {"units_vs_erpnext": recon, "mes": alignment,
                           "buckets": all(s["buckets"]["reconciled"] for s in stations)
                           and plant_sum["buckets"]["reconciled"]},
        "analytics": analytics,
        "breakdowns": breakdowns,
        "setups": setups,
        "inputs": {"state_events": len(export["events"]), "unit_events": len(calc_out["units"]),
                   "produce_events": len(produce), "job_cards": len(jcs), "cycle_standards": calc_out["cycle_standards"],
                   "downtime_rules": len(export["downtime_rules"])},
        "targets": {"oee": cfg.target_oee, "availability": cfg.target_availability,
                    "performance": cfg.target_performance, "quality": cfg.target_quality},
        "definitions": DEFINITIONS,
        "engine": {"package": "mes_oee", "version": version, "function": "mes_oee.engine.calc.calculate_oee",
                   "installed_on_site": bool(frappe.db.exists("DocType", "OEE Settings"))},
        "server_time": now_datetime(),
    }


def mes_alignment(stations: list[dict], plant_sum: dict, w_start: dt.datetime, until: dt.datetime,
                  machines: list[str]) -> dict:
    """The MES's OEE (what the MES Plant Dashboard computes from ERPNext documents) over the session's window and
    machines, compared with the sim's. Read-only."""
    try:
        from mes_oee import api as mapi
        from mes_oee.plant import compute_oee
    except ImportError as e:
        return {"match": None, "skipped": f"mes_oee is not installed on this site ({e})"}
    if not frappe.db.exists("DocType", "OEE Settings"):
        return {"match": None, "skipped": "mes_oee is not installed on this site"}
    d0, d1 = w_start.date(), until.date()
    try:
        data = mapi.load_inputs(d0, d1, until, list(machines))
        m = compute_oee(from_date=d0, to_date=d1, as_of=until, **data)
    except Exception as e:                       # the comparison never breaks the sim's own OEE
        frappe.db.rollback()
        return {"match": None, "skipped": f"the MES calculation failed: {e}"}
    by_ws = {s["workstation"]: s for s in m["stations"]}
    rows = []
    for s in stations:
        mes = by_ws.get(s["workstation"]) or {}
        if not (s.get("total_units") or s.get("operating_time_s") or mes.get("total_units")
                or mes.get("operating_time_s")):
            continue                              # a machine that did nothing on either side
        rows.append({"workstation": s["workstation"], **feed.compare(s, mes)})
    plant_row = feed.compare(plant_sum, m["plant"])
    return {"match": plant_row["match"] and all(r["match"] for r in rows), "tolerance": ALIGN_TOLERANCE,
            "mes_window": {"from_date": d0.isoformat(), "to_date": d1.isoformat(), "as_of": until.isoformat()},
            "plant": plant_row, "stations": rows,
            "note": "MES = mes_oee.plant.compute_oee on ERPNext Job Cards, Downtime Entries and Defect Reports (the "
                    "MES Plant Dashboard's calculation) over the session's dates up to the session's simulated time."}


def alignment(session=None):
    """Sim console vs MES OEE for a session (read-only): the mes_alignment part of oee()."""
    out = oee(session=session)
    return {"simulation_id": out["simulation_id"], "window": out["window"], **out["reconciliation"]["mes"]}
