"""Manufacturing workflow engine on the erpsim site (Phase 5).

A Work Order selected in a RUNNING simulation session goes through ERPNext's own manufacturing workflow, one
validated step at a time (the rules are in workflow_rules.py):

  load -> check_materials -> transfer_materials -> per operation, in sequence:
          start_operation -> produce (one or more cycles, good + rejected) -> complete_operation
       -> manufacture -> complete_work_order

Everything is read from this site's ERPNext data (Work Order, required items, operations, Job Cards, Bins,
Employees, Workstations); nothing is hardcoded. Every ERPNext change goes through ERPNext's documents and
whitelisted methods with normal permissions and validation:
  Stock Entry      work_order.make_stock_entry(...) -> insert -> submit  (Material Transfer for Manufacture,
                   Manufacture; Job Card mode: job_card.make_stock_entry)
  Job Card         start_timer / complete_job_card / pause_job / resume_job / submit
  Downtime Entry   insert (machine.write_downtime_entry, when a breakdown episode closes)
ERPNext then validates again: the operation sequence (OperationSequenceError), finished goods only for
completed operations (OperationsNotCompleteError), stock (NegativeStockError), time-log overlaps.

Each step is ONE database transaction, like a machine event:
  1. end the current transaction, then lock the session row (SELECT ... FOR UPDATE),
  2. a step whose event id was already applied returns the original (duplicate=true) and changes nothing,
  3. refuse unless the session is RUNNING and the Work Order is in the session,
  4. replay the Work Order's workflow events into facts and check the step against the rules,
  5. perform it through ERPNext; machine state changes only through machine.transition(source="ENGINE",
     deterministic event id, commit=False: inside this same transaction),
  6. insert the Simulation Workflow Event, generated_event_count + 1, production_state.workflow, commit.
Any refusal (by the rules or by ERPNext) rolls the whole step back. A deadlock victim (MariaDB snapshot
isolation) is retried, which is safe because the event id is fixed first.

The machine hook (on_machine_transition) keeps the running Job Card in step with its machine: when the machine
leaves RUNNING (breakdown, quality hold, starved, operator break ...) the Job Card is paused (On Hold, time log
closed); when it is RUNNING again the Job Card resumes. Workstation.status stays ERPNext's: its Job Card code
sets it (Production / Idle / Off) on every one of these changes; the simulator never writes it.
"""
from __future__ import annotations

import html
import json
import re

import frappe
from frappe.utils import cint, flt, now_datetime

from erpsim_session import machine
from erpsim_session import machine_state as ms
from erpsim_session import state_machine as sm
from erpsim_session import workflow_rules as wr
from erpsim_session.session import DT as SESSION_DT, ELIGIBLE_WO_STATUSES, SessionStateError

WF_DT = "Simulation Workflow Event"
SIM_TAG = machine.SIM_TAG
RETRIES = 3
EPS = wr.QTY_EPS


class WorkflowStepError(frappe.ValidationError):
    """The workflow step is not allowed now (rules), or its input is invalid."""


class WorkflowEventConflict(frappe.ValidationError):
    """A workflow event with this id exists but describes a different step."""


class ERPNextRefused(WorkflowStepError):
    """ERPNext's own validation refused the step; nothing was written."""


_TAG = re.compile(r"<[^>]+>")


def _clean(msg) -> str:
    return re.sub(r"\s+", " ", html.unescape(_TAG.sub("", str(msg or "")))).strip()


def _fail(msg: str, exc=WorkflowStepError, title="Workflow step refused"):
    frappe.throw(msg, exc, title=title)


# --------------------------------------------------------------------------------------------------
# Reading
# --------------------------------------------------------------------------------------------------
def _wf_events(session: str, work_order: str | None = None) -> list[dict]:
    cond, args = "session=%s", [session]
    if work_order:
        cond += " AND work_order=%s"
        args.append(work_order)
    return frappe.db.sql(f"""SELECT name, session, seq, event_id, step, work_order, operation_idx, operation,
                                    job_card, workstation, employee, stock_entry, machine_event, qty, rejected_qty,
                                    sim_time, sim_elapsed_seconds, source, note, params, result, recorded_at, by_user
                             FROM `tab{WF_DT}` WHERE {cond} ORDER BY seq ASC""", args, as_dict=True)


def _facts(session: str, work_order: str) -> dict:
    return wr.replay(work_order, _wf_events(session, work_order))


def _existing(event_id: str, *, lock: bool = False):
    rows = frappe.db.sql(f"SELECT * FROM `tab{WF_DT}` WHERE event_id=%s {'FOR UPDATE' if lock else ''}",
                         event_id, as_dict=True)
    return rows[0] if rows else None


def _session_work_orders(session: str) -> list[str]:
    return [r.work_order for r in frappe.get_all("Simulation Session Work Order",
                                                 filters={"parent": session, "parenttype": SESSION_DT},
                                                 fields=["work_order"], order_by="idx asc")]


def _session_workstations(session: str) -> dict[str, str | None]:
    return {r.workstation: r.workstation_type for r in frappe.get_all(
        "Simulation Session Workstation", filters={"parent": session, "parenttype": SESSION_DT},
        fields=["workstation", "workstation_type"], order_by="idx asc")}


def _machine_state(session: str, ws: str) -> str:
    last = machine._last_event(session, ws)
    return last.to_state if last else ms.INITIAL_STATE


def _event_time(row, session: str, requested=None) -> tuple[float, object]:
    """Simulation time of a step: now, but never before the session's previous machine or workflow event.
    Phase 9: a caller (the scenario runner) may ask for an earlier time with at_sim_seconds, under the same rule
    as machine_transition: not before the session's previous event and not in the future."""
    now_el = machine._now_elapsed(row, now_datetime())
    last_m = machine._last_event(session)
    last_w = frappe.db.sql(f"SELECT MAX(sim_elapsed_seconds) FROM `tab{WF_DT}` WHERE session=%s", session)[0][0]
    last = max(float(last_m.sim_elapsed_seconds) if last_m else 0.0, float(last_w or 0.0))
    try:
        at = ms.event_sim_seconds(requested, last, float(now_el))
    except ms.MachineEventError as e:
        _fail(str(e))
    return at, machine._sim_dt(row, at)


def _parse(value):
    if value in (None, ""):
        return {}
    return value if isinstance(value, dict) else json.loads(value)


def _event_out(e) -> dict:
    return {"name": e.name, "session": e.session, "seq": e.seq, "event_id": e.event_id, "step": e.step,
            "work_order": e.work_order, "operation_idx": e.operation_idx, "operation": e.operation,
            "job_card": e.job_card, "workstation": e.workstation, "employee": e.employee,
            "stock_entry": e.stock_entry, "machine_event": e.machine_event, "qty": e.qty,
            "rejected_qty": e.rejected_qty, "sim_time": e.sim_time, "sim_elapsed_seconds": e.sim_elapsed_seconds,
            "source": e.source, "note": e.note, "recorded_at": e.recorded_at, "by_user": e.by_user,
            "result": _parse(e.result)}


def _wo_view(facts: dict, *, cycles: int = 1) -> dict:
    out = {"work_order": facts["work_order"], "stage": wr.stage(facts), "loaded": bool(facts.get("loaded"))}
    if not facts.get("loaded"):
        out["next"] = {"step": wr.LOAD}
        return out
    out.update({k: facts.get(k) for k in ("qty", "production_item", "company", "transfer_mode", "material_check",
                                          "transferred", "manufactured", "fg_qty", "loss_qty", "completed")})
    out["operations"] = [{"idx": o["idx"], "operation": o["operation"], "sequence": o["sequence"],
                          "status": o["status"], "workstation": o["workstation"], "job_card": o["job_card"],
                          "employee": o.get("employee"), "input_qty": wr.input_qty(facts, o["idx"]),
                          "good": o["good"], "rejected": o["rejected"], "remaining": wr.remaining(facts, o["idx"]),
                          "cycles": o["cycles"], "candidates": o["candidates"]} for o in facts["operations"]]
    nxt = wr.next_step(facts, cycles=cycles)
    out["next"] = None if nxt is None else {"step": nxt[0], **nxt[1]}
    return out


def _refresh_cache(state: dict, wo: str, facts: dict) -> None:
    """production_state.workflow: a cache of the workflow (the event table is the source of truth)."""
    wf = state.setdefault("workflow", {})
    wf.setdefault("work_orders", {})
    active = wf.setdefault("active", {})
    wf["phase"] = 5
    state["phase"] = max(int(state.get("phase") or 0), 5)
    view = _wo_view(facts)
    wf["work_orders"][wo] = {k: view.get(k) for k in ("stage", "transferred", "manufactured", "fg_qty", "loss_qty",
                                                     "completed", "next")}
    wf["work_orders"][wo]["operations"] = [
        {k: o[k] for k in ("idx", "operation", "status", "workstation", "job_card", "good", "rejected", "remaining")}
        for o in view.get("operations") or []]
    for ws in [w for w, a in active.items() if a.get("work_order") == wo]:
        del active[ws]
    for o in facts.get("operations") or []:
        if o["status"] in (wr.RUNNING, wr.PAUSED) and o.get("workstation"):
            active[o["workstation"]] = {"work_order": wo, "idx": o["idx"], "operation": o["operation"],
                                        "job_card": o["job_card"], "employee": o.get("employee"),
                                        "paused": o["status"] == wr.PAUSED}
    for e in state.get("workstations") or []:                  # the machine entries show their current job
        a = active.get(e.get("workstation"))
        e["job"] = ({"work_order": a["work_order"], "operation_idx": a["idx"], "job_card": a["job_card"],
                     "paused": a["paused"]} if a else None)


def _insert_event(session: str, step: str, eid: str, wo: str, idx, *, qty=0.0, rejected=0.0, sim_dt, at: float,
                  source: str, note: str | None, sig: dict, result: dict, links: dict):
    seq = int(frappe.db.sql(f"SELECT IFNULL(MAX(seq), 0) FROM `tab{WF_DT}` WHERE session=%s", session)[0][0]) + 1
    doc = frappe.get_doc({
        "doctype": WF_DT, "session": session, "seq": seq, "event_id": eid, "step": step, "work_order": wo,
        "operation_idx": idx, "operation": links.get("operation"), "job_card": links.get("job_card"),
        "workstation": links.get("workstation"), "employee": links.get("employee"),
        "stock_entry": links.get("stock_entry"), "machine_event": links.get("machine_event"),
        "qty": flt(qty), "rejected_qty": flt(rejected), "sim_time": sim_dt, "sim_elapsed_seconds": at,
        "source": source, "note": note or None, "params": json.dumps({"signature": sig}),
        "result": json.dumps(result, default=str), "recorded_at": now_datetime(), "by_user": frappe.session.user,
    })
    doc.flags.via_workflow_engine = True
    doc.insert(ignore_permissions=True)
    return doc


# --------------------------------------------------------------------------------------------------
# ERPNext helpers (all through ERPNext's documents and methods)
# --------------------------------------------------------------------------------------------------
def _tag(session: str, eid: str, sim_dt, what: str) -> str:
    return (f"{SIM_TAG} {what}. erpsim session {session}, workflow event {eid}, simulation time {sim_dt}. "
            "Generated by the simulator.")


def _submit_stock_entry(se, ctx, what: str):
    doc = frappe.get_doc(se) if isinstance(se, dict) else se
    if not doc.get("stock_entry_type") and doc.purpose:
        # ERPNext's set_stock_entry_type looks only for an is_standard type; on this site the types predate that
        # flag (all 0), so take the type with the same purpose, preferring a standard one, then the same name.
        doc.stock_entry_type = (frappe.db.get_value("Stock Entry Type", {"purpose": doc.purpose, "is_standard": 1})
                                or (doc.purpose if frappe.db.exists("Stock Entry Type", doc.purpose) else None)
                                or frappe.db.get_value("Stock Entry Type", {"purpose": doc.purpose}))
    doc.remarks = _tag(ctx.session, ctx.eid, ctx.sim_dt, what)
    doc.insert()
    doc.submit()
    return doc


def _material_rows(wo) -> list[dict]:
    """Materials still to move to manufacturing, with what each source warehouse holds (Bin.actual_qty)."""
    skip = cint(wo.skip_transfer)
    rows = []
    for d in wo.required_items:
        wh = d.source_warehouse or wo.source_warehouse
        need = flt(d.required_qty) - flt(d.consumed_qty if skip else d.transferred_qty)
        avail = flt(frappe.db.get_value("Bin", {"item_code": d.item_code, "warehouse": wh}, "actual_qty")) if wh else 0.0
        item = frappe.get_cached_value("Item", d.item_code, ["has_batch_no", "has_serial_no"], as_dict=True) or {}
        rows.append({"item_code": d.item_code, "warehouse": wh, "required": flt(d.required_qty),
                     "transferred": flt(d.transferred_qty), "needed": max(need, 0.0), "available": avail,
                     "operation": d.operation, "has_batch_no": cint(item.get("has_batch_no")),
                     "has_serial_no": cint(item.get("has_serial_no"))})
    return wr.material_rows(rows)


def _ensure_job_card(wo, op_facts: dict) -> str:
    """The operation's draft Job Card; created through ERPNext's create_job_card if the Work Order has none."""
    if op_facts.get("job_card") and frappe.db.exists("Job Card", op_facts["job_card"]):
        return op_facts["job_card"]
    from erpnext.manufacturing.doctype.work_order.work_order import create_job_card
    row = next(r for r in wo.operations if r.name == op_facts["operation_id"])
    return create_job_card(wo, row, auto_create=True).name


def _busy_employees(exclude_job_card: str | None) -> set[str]:
    """Employees ERPNext treats as busy: they have a time log on another draft Job Card."""
    rows = frappe.db.sql("""SELECT DISTINCT tl.employee FROM `tabJob Card Time Log` tl
                            JOIN `tabJob Card` jc ON jc.name = tl.parent
                            WHERE jc.docstatus = 0 AND jc.name != %s AND IFNULL(tl.employee, '') != ''""",
                         exclude_job_card or "")
    return {r[0] for r in rows}


def _employees(company: str | None) -> list[str]:
    filters = {"status": "Active"}
    if company:
        filters["company"] = company
    return frappe.get_all("Employee", filters=filters, pluck="name", order_by="name asc")


def _open_logs(jc) -> list:
    return [t for t in jc.time_logs if t.from_time and not t.to_time]


def _require_running(session: str, ws: str, what: str) -> None:
    state = _machine_state(session, ws)
    if state != ms.RUNNING:
        _fail(f"{what}: machine {ws} is {state}; this step needs it RUNNING.")


# --------------------------------------------------------------------------------------------------
# Step handlers: each returns (result, links); ERPNext errors propagate and roll the step back
# --------------------------------------------------------------------------------------------------
def _h_load(ctx):
    wo = frappe.get_doc("Work Order", ctx.wo)
    problems = []
    if wo.docstatus != 1:
        problems.append(f"Work Order {wo.name} is not submitted.")
    if wo.status not in ELIGIBLE_WO_STATUSES:
        problems.append(f"Work Order {wo.name} is {wo.status}; only {' / '.join(ELIGIBLE_WO_STATUSES)} can run.")
    if flt(wo.produced_qty) > EPS:
        problems.append(f"Work Order {wo.name} already has {flt(wo.produced_qty):g} finished goods; Phase 5 runs a "
                        "Work Order from no finished goods.")
    if cint(wo.get("track_semi_finished_goods")):
        problems.append(f"Work Order {wo.name} tracks semi-finished goods, which Phase 5 does not simulate.")
    mode = "skip" if cint(wo.skip_transfer) else (wo.transfer_material_against or "Work Order")
    selected = _session_workstations(ctx.session)
    ops = []
    for op in sorted(wo.operations, key=lambda r: r.idx):
        cands = sm.match_operations([{"work_order": wo.name, "idx": op.idx, "operation": op.operation,
                                      "workstation": op.workstation, "workstation_type": op.workstation_type}],
                                    selected)[0][0]["candidates"]
        jcs = frappe.get_all("Job Card", filters={"work_order": wo.name, "operation_id": op.name,
                                                  "docstatus": ["<", 2], "is_corrective_job_card": 0},
                             fields=["name", "docstatus", "status", "workstation", "for_quantity"],
                             order_by="creation asc")
        done = [j for j in jcs if j.docstatus == 1]
        drafts = [j for j in jcs if j.docstatus == 0]
        entry = {"idx": op.idx, "operation": op.operation, "sequence_id": op.sequence_id, "operation_id": op.name,
                 "workstation": None, "candidates": cands, "time_in_mins": op.time_in_mins}
        if done:
            if flt(op.completed_qty) + flt(op.process_loss_qty) < flt(wo.qty) - EPS or drafts:
                problems.append(f"Operation {op.idx} ({op.operation}) is partly done in ERPNext "
                                f"({flt(op.completed_qty):g} of {flt(wo.qty):g}); Phase 5 runs whole operations.")
            entry.update(status=wr.DONE, job_card=done[-1].name, workstation=done[-1].workstation,
                         good=flt(op.completed_qty), rejected=flt(op.process_loss_qty))
        else:
            if len(drafts) > 1:
                problems.append(f"Operation {op.idx} ({op.operation}) has {len(drafts)} open Job Cards "
                                f"({', '.join(j.name for j in drafts)}); Phase 5 runs one Job Card per operation.")
            jc = drafts[0] if drafts else None
            if jc and frappe.db.count("Job Card Time Log", {"parent": jc.name}):
                problems.append(f"Job Card {jc.name} already has time logs (work started outside the simulator).")
            if jc and abs(flt(jc.for_quantity) - flt(wo.qty)) > EPS:
                problems.append(f"Job Card {jc.name} is for {flt(jc.for_quantity):g}, not the Work Order qty "
                                f"{flt(wo.qty):g}.")
            entry.update(status=wr.PENDING, job_card=jc.name if jc else None)
        if not cands and entry["status"] != wr.DONE:
            problems.append(f"Operation {op.idx} ({op.operation}) has no workstation in this session.")
        ops.append(entry)
    if not ops:
        problems.append(f"Work Order {wo.name} has no operations.")
    if problems:
        _fail(" ".join(problems), title="Work Order cannot be loaded")
    if mode == "Work Order":
        transferred = flt(wo.material_transferred_for_manufacturing) >= flt(wo.qty) - EPS
    elif mode == "Job Card":
        transferred = all(o["status"] == wr.DONE for o in ops)
    else:
        transferred = False
    plan = wr.new_plan({"name": wo.name, "qty": flt(wo.qty), "production_item": wo.production_item,
                        "company": wo.company}, ops, transfer_mode=mode, transferred=transferred)
    plan.update({"bom_no": wo.bom_no, "source_warehouse": wo.source_warehouse, "wip_warehouse": wo.wip_warehouse,
                 "fg_warehouse": wo.fg_warehouse})
    rows = _material_rows(wo)
    result = {"plan": plan, "erpnext_status": wo.status, "bom_no": wo.bom_no, "transfer_mode": mode,
              "warehouses": {"source": wo.source_warehouse, "wip": wo.wip_warehouse, "fg": wo.fg_warehouse},
              "required_items": rows,
              "operations": [{k: o.get(k) for k in ("idx", "operation", "sequence_id", "job_card", "candidates",
                                                    "time_in_mins", "status")} for o in ops]}
    return result, {}


def _h_check(ctx):
    wo = frappe.get_doc("Work Order", ctx.wo)
    rows = _material_rows(wo)
    short = wr.material_shortages(rows)
    return {"available": not short, "items": rows, "shortages": short}, {}


def _h_transfer(ctx):
    wo = frappe.get_doc("Work Order", ctx.wo)
    rows = _material_rows(wo)
    short = wr.material_shortages(rows)
    if short:                                   # re-checked in this transaction: stock may have moved
        _fail(f"Work Order {wo.name}: material shortage, nothing transferred: "
              + "; ".join(f"{r['item_code']} in {r['warehouse']} needs {r['needed']:g}, has {r['available']:g}"
                          for r in short), title="Material shortage")
    mode = ctx.facts["transfer_mode"]
    entries = []
    if mode == "skip":
        return {"skipped": True, "reason": "Work Order has skip_transfer: ERPNext backflushes raw materials from "
                                           "the source warehouse in the Manufacture entry", "items": rows}, {}
    if mode == "Work Order":
        from erpnext.manufacturing.doctype.work_order.work_order import make_stock_entry
        qty = flt(wo.qty) - flt(wo.material_transferred_for_manufacturing)
        se = _submit_stock_entry(make_stock_entry(wo.name, "Material Transfer for Manufacture", qty), ctx,
                                 f"Material Transfer for Manufacture of {qty:g} x {wo.production_item}")
        entries.append(se.name)
        wo.reload()
        if flt(wo.material_transferred_for_manufacturing) < flt(wo.qty) - EPS:
            _fail(f"ERPNext recorded {flt(wo.material_transferred_for_manufacturing):g} of {flt(wo.qty):g} "
                  "transferred; nothing is kept.", ERPNextRefused)
    else:                                       # transfer against Job Card: one entry per Job Card with items
        from erpnext.manufacturing.doctype.job_card.job_card import make_stock_entry as jc_stock_entry
        qty = flt(wo.qty)
        for op in ctx.facts["operations"]:
            if op["status"] == wr.DONE:
                continue
            jc = frappe.get_doc("Job Card", _ensure_job_card(wo, op))
            if jc.items and flt(jc.transferred_qty) < flt(jc.for_quantity) - EPS:
                se = _submit_stock_entry(jc_stock_entry(jc.name), ctx,
                                         f"Material Transfer for Manufacture, Job Card {jc.name}")
                entries.append(se.name)
    return ({"stock_entries": entries, "qty": qty, "transfer_mode": mode, "items": rows,
             "erpnext_status": frappe.db.get_value("Work Order", wo.name, "status")},
            {"stock_entry": entries[0] if entries else None})


def _h_start(ctx):
    op = wr.op_of(ctx.facts, ctx.idx)
    wo = frappe.get_doc("Work Order", ctx.wo)
    jc = frappe.get_doc("Job Card", _ensure_job_card(wo, op))
    if jc.docstatus != 0:
        _fail(f"Job Card {jc.name} is not a draft (docstatus {jc.docstatus}).")
    states = {w: _machine_state(ctx.session, w) for w in op["candidates"]}
    active = (ctx.state.get("workflow") or {}).get("active") or {}
    ws = wr.pick_workstation(jc.workstation, op["candidates"], idle=[w for w, s in states.items() if s == ms.IDLE],
                             busy=active.keys())
    if not ws:
        _fail(f"Operation {op['idx']} ({op['operation']}): no free IDLE machine among its workstations "
              + ", ".join(f"{w} {s}{' (busy)' if w in active else ''}" for w, s in states.items()) + ".")
    if jc.workstation != ws:
        jc.workstation = ws                      # a draft Job Card may change workstation (ERPNext allows it)
        jc.save()
        jc.reload()
    preferred = jc.employee[0].employee if jc.get("employee") else None
    emp = wr.pick_operator(_employees(wo.company), busy=_busy_employees(jc.name), preferred=preferred)
    if not emp:
        _fail(f"No free active Employee in {wo.company} to book on Job Card {jc.name}.")
    jc.start_timer(start_time=ctx.sim_dt, employees=emp)          # ERPNext: sequence, overlap, transfer checks
    m = machine.transition(ctx.session, ws, ms.RUNNING, "production_start", source=ms.ENGINE,
                           event_id=f"{ctx.eid}:machine", work_order=ctx.wo, at_sim_seconds=ctx.at,
                           note=f"start {op['operation']} ({jc.name})", commit=False, workflow_hook=False)
    jc.reload()
    return ({"job_card": jc.name, "workstation": ws, "employee": emp, "job_card_status": jc.status,
             "workstation_status": frappe.db.get_value("Workstation", ws, "status"),
             "machine_event": m["event"]["event_id"], "input_qty": wr.input_qty(ctx.facts, ctx.idx)},
            {"job_card": jc.name, "workstation": ws, "employee": emp, "machine_event": m["event"]["event_id"],
             "operation": op["operation"]})


DEFECT_DT = "MES Defect Report"


def _record_reject(ctx, jc, ws: str, op: dict) -> str | None:
    """F0 (2026-12-08): mes_oee takes rejected units from confirmed MES Defect Reports (OEE Settings reject_source), not
    from ERPNext process loss. A simulated reject is therefore also written as one: on the Job Card's product, Accepted,
    disposition Scrap, the units this cycle rejected. Then the MES Quality on the sim equals the sim console's (and a
    downstream machine is no longer charged for upstream scrap). Idempotent per step (request_id); skipped on a site
    without the MES schema."""
    if ctx.rejected <= EPS or not frappe.db.exists("DocType", DEFECT_DT):
        return None
    rid = f"{ctx.eid}"[:132] + ":reject"
    have = frappe.db.get_value(DEFECT_DT, {"request_id": rid}, "name")
    if have:
        return have
    doc = frappe.get_doc({"doctype": DEFECT_DT, "work_order": jc.work_order, "job_card": jc.name,
                          "item_code": jc.production_item, "item_name": jc.get("item_name"),
                          "qty_affected": flt(ctx.rejected), "category": "Manufacturing Defect",
                          "description": f"Simulated reject: {flt(ctx.rejected):g} unit(s) at {op['operation']} on {ws}, "
                                         f"simulated {ctx.sim_dt}. Generated by the simulator, not a real inspection.",
                          "status": "Accepted", "disposition": "Scrap", "reported_by_name": "Simulator",
                          "employee": op.get("employee") or None, "reviewed_on": ctx.sim_dt, "request_id": rid})
    doc.insert(ignore_permissions=True)
    return doc.name


def _h_produce(ctx):
    op = wr.op_of(ctx.facts, ctx.idx)
    ws = op["workstation"]
    _require_running(ctx.session, ws, f"Operation {op['idx']} ({op['operation']})")
    jc = frappe.get_doc("Job Card", op["job_card"])
    if not _open_logs(jc):
        _fail(f"Job Card {jc.name} has no running time log; the workflow and ERPNext disagree.")
    left_after = max(wr.remaining(ctx.facts, ctx.idx) - ctx.qty - ctx.rejected, 0.0)
    # One production cycle: close the running time log with the good units. pending_qty = units still to
    # process, so ERPNext's process loss on the Job Card is exactly the units rejected so far (here and upstream).
    jc.complete_job_card(qty=ctx.qty, end_time=ctx.sim_dt, pending_qty=left_after)
    jc.reload()
    defect = _record_reject(ctx, jc, ws, op)
    if left_after > EPS:
        jc.start_timer(start_time=ctx.sim_dt, employees=op.get("employee") or jc.employee[0].employee)
        jc.reload()
    return ({"job_card": jc.name, "workstation": ws, "good": ctx.qty, "rejected": ctx.rejected,
             "remaining": left_after, "job_card_status": jc.status,
             "job_card_completed_qty": flt(jc.total_completed_qty), "job_card_process_loss_qty": flt(jc.process_loss_qty),
             "job_card_pending_qty": flt(jc.pending_qty), "time_logs": len(jc.time_logs), "defect_report": defect},
            {"job_card": jc.name, "workstation": ws, "employee": op.get("employee"), "operation": op["operation"]})


def _h_complete_op(ctx):
    op = wr.op_of(ctx.facts, ctx.idx)
    ws = op["workstation"]
    _require_running(ctx.session, ws, f"Operation {op['idx']} ({op['operation']})")
    jc = frappe.get_doc("Job Card", op["job_card"])
    if _open_logs(jc):                           # e.g. resumed after a hold with nothing left to produce
        jc.complete_job_card(qty=0, end_time=ctx.sim_dt, pending_qty=0)
        jc.reload()
    if flt(jc.pending_qty):
        jc.pending_qty = 0
        jc.save()
        jc.reload()
    jc.submit()                                  # ERPNext: time logs, quantities, sequence; updates the Work Order
    m = machine.transition(ctx.session, ws, ms.IDLE, ctx.idle_cause or "job_complete", source=ms.ENGINE,
                           event_id=f"{ctx.eid}:machine", work_order=ctx.wo, at_sim_seconds=ctx.at,
                           note=f"completed {op['operation']} ({jc.name})", commit=False, workflow_hook=False)
    jc.reload()
    row = frappe.db.get_value("Work Order Operation", op["operation_id"],
                              ["status", "completed_qty", "process_loss_qty"], as_dict=True) or {}
    return ({"job_card": jc.name, "workstation": ws, "job_card_status": jc.status,
             "completed_qty": flt(jc.total_completed_qty), "process_loss_qty": flt(jc.process_loss_qty),
             "work_order_operation": row, "workstation_status": frappe.db.get_value("Workstation", ws, "status"),
             "machine_event": m["event"]["event_id"]},
            {"job_card": jc.name, "workstation": ws, "machine_event": m["event"]["event_id"],
             "operation": op["operation"]})


def _h_manufacture(ctx):
    from erpnext.manufacturing.doctype.work_order.work_order import make_stock_entry
    wo = frappe.get_doc("Work Order", ctx.wo)
    q = wr.manufacture_quantities(ctx.facts, flt(wo.produced_qty))
    se = _submit_stock_entry(make_stock_entry(wo.name, "Manufacture", q["fg_completed_qty"]), ctx,
                             f"Manufacture of {q['fg_qty']:g} x {wo.production_item}")
    fg = sum(flt(d.transfer_qty) for d in se.items if d.is_finished_item)
    if abs(fg - q["fg_qty"]) > EPS:              # never more finished goods than good units of the routing
        _fail(f"ERPNext would book {fg:g} finished goods but the routing produced {q['fg_qty']:g} good units; "
              "nothing is kept.", ERPNextRefused)
    wo.reload()
    return ({"stock_entry": se.name, "fg_completed_qty": flt(se.fg_completed_qty), "fg_qty": fg,
             "process_loss_qty": flt(se.process_loss_qty), "fg_warehouse": wo.fg_warehouse,
             "erpnext_status": wo.status, "produced_qty": flt(wo.produced_qty),
             "consumed": [{"item_code": d.item_code, "qty": flt(d.transfer_qty), "from": d.s_warehouse}
                          for d in se.items if d.s_warehouse]},
            {"stock_entry": se.name})


def _h_complete_wo(ctx):
    wo = frappe.get_doc("Work Order", ctx.wo)
    if wo.status != "Completed":
        _fail(f"ERPNext has Work Order {wo.name} as {wo.status} (produced {flt(wo.produced_qty):g} + process loss "
              f"{flt(wo.process_loss_qty):g} of {flt(wo.qty):g}); it is not completed.")
    open_jcs = frappe.get_all("Job Card", filters={"work_order": wo.name, "docstatus": 0}, pluck="name")
    return ({"erpnext_status": wo.status, "qty": flt(wo.qty), "produced_qty": flt(wo.produced_qty),
             "process_loss_qty": flt(wo.process_loss_qty), "actual_start_date": wo.actual_start_date,
             "actual_end_date": wo.actual_end_date, "open_job_cards": open_jcs}, {})


HANDLERS = {wr.LOAD: _h_load, wr.CHECK: _h_check, wr.TRANSFER: _h_transfer, wr.START: _h_start,
            wr.PRODUCE: _h_produce, wr.COMPLETE_OP: _h_complete_op, wr.MANUFACTURE: _h_manufacture,
            wr.COMPLETE_WO: _h_complete_wo}


# --------------------------------------------------------------------------------------------------
# The step
# --------------------------------------------------------------------------------------------------
def step(session: str | None, work_order: str, step: str, *, operation=None, qty=None, rejected_qty=None,
         cycle=None, event_id: str | None = None, source: str | None = None, note: str | None = None,
         at_sim_seconds=None, allow_over_speed=0, idle_cause: str | None = None) -> dict:
    """Run one workflow step. Returns {"applied", "duplicate", "event", "work_order", "session"}.
    Phase 10: `produce` is refused when it makes units faster than the operation's running time allows at the ideal
    cycle time (Performance over 100 %), unless allow_over_speed=1 (tests, "Run to end"). `idle_cause` on
    complete_operation is job_complete (default) or no_work (planned: the machine has no more work)."""
    session = machine._resolve_session(session)
    name = (step or "").strip().lower()
    wo = (work_order or "").strip()
    if name not in wr.CALLER_STEPS:
        _fail(f"Unknown workflow step {step!r}; expected one of {', '.join(wr.CALLER_STEPS)}.")
    if not wo:
        _fail("A Work Order is required.")
    try:
        src = ms.check_source(source or ms.ENGINE)
        eid = ms.check_event_id(event_id) if event_id not in (None, "") else None
        n = int(cycle) if cycle not in (None, "") else None
        if n is not None and n < 1:
            raise ValueError("cycle must be 1 or more")
        over = bool(cint(allow_over_speed))
        idle = (idle_cause or "job_complete").strip().lower()
        if idle not in wr.IDLE_CAUSES_AT_COMPLETE:
            raise ValueError(f"idle_cause must be one of {', '.join(wr.IDLE_CAUSES_AT_COMPLETE)}")
    except (ms.MachineEventError, ValueError) as e:
        _fail(str(e))
    for attempt in range(1, RETRIES + 1):
        try:
            return _step(session, wo, name, operation=operation, qty=qty, rejected=rejected_qty, n=n, eid=eid,
                         source=src, note=note, at=at_sim_seconds, over=over, idle=idle)
        except frappe.QueryDeadlockError:
            frappe.db.rollback()
            frappe.local.message_log = []
            if attempt == RETRIES:
                raise


def routing(job_cards) -> dict[str, dict]:
    """{Job Card: {"op_time_mins", "op_qty", "op_idx"}}: its Work Order Operation's planned minutes and the quantity
    they are for (wr.operation_qty), the fields mes_oee.plant.job_card_ideal_s reads first, and the operation's idx
    (the workflow's operation_idx) (2026-12-08)."""
    names = sorted({j for j in job_cards if j})
    if not names:
        return {}
    sfg = frappe.db.has_column("Work Order", "track_semi_finished_goods") and         frappe.db.has_column("Work Order Operation", "output_qty")
    extra = ", wo.track_semi_finished_goods, woo.output_qty" if sfg else ""
    rows = frappe.db.sql(f"""SELECT jc.name, woo.idx, woo.time_in_mins, wo.qty{extra}
                             FROM `tabJob Card` jc
                             JOIN `tabWork Order` wo ON wo.name = jc.work_order
                             JOIN `tabWork Order Operation` woo ON woo.name = jc.operation_id AND woo.parent = wo.name
                             WHERE jc.name IN %(n)s""", {"n": tuple(names)}, as_dict=True)
    return {r.name: {"op_time_mins": flt(r.time_in_mins), "op_idx": cint(r.idx),
                     "op_qty": wr.operation_qty(r.qty, r.get("track_semi_finished_goods"), r.get("output_qty"))}
            for r in rows}


def ideal_cycle(job_card: str) -> tuple[float | None, str]:
    """(ideal seconds per unit, where it came from) for a Job Card: the routing first, else time_required /
    for_quantity."""
    rt = routing([job_card]).get(job_card) or {}
    ict = wr.routing_ict(rt.get("op_time_mins"), rt.get("op_qty"))
    if ict:
        return ict, f" (routing time, Job Card {job_card})"
    jc = frappe.db.get_value("Job Card", job_card, ["time_required", "for_quantity"], as_dict=True) or {}
    if flt(jc.get("time_required")) > 0 and flt(jc.get("for_quantity")) > 0:
        return flt(jc["time_required"]) * 60 / flt(jc["for_quantity"]), f" (Job Card {job_card})"
    return None, ""


def _speed_guard(session: str, wo: str, facts: dict, idx: int, qty, rejected, at: float) -> None:
    """Phase 10: refuse a produce that is faster than the running time allows (see wr.check_speed)."""
    op = wr.op_of(facts, idx)
    ws = op.get("workstation")
    if not ws or not op.get("job_card"):
        return
    ict, src = ideal_cycle(op["job_card"])
    if not ict and op.get("time_in_mins") and facts.get("qty"):
        ict, src = float(op["time_in_mins"]) * 60 / float(facts["qty"]), " (routing time)"
    if not ict:
        return
    start = frappe.db.sql(f"SELECT MAX(sim_elapsed_seconds) FROM `tab{WF_DT}` WHERE session=%s AND work_order=%s "
                          "AND operation_idx=%s AND step=%s", (session, wo, idx, wr.START))[0][0]
    if start is None:
        return
    evs = frappe.db.sql(f"SELECT sim_elapsed_seconds, to_state FROM `tab{machine.EVENT_DT}` WHERE session=%s AND "
                        "workstation=%s ORDER BY seq ASC", (session, ws))
    run_s = wr.running_seconds([(float(t or 0), st) for t, st in evs], float(start), float(at))
    try:
        wr.check_speed(label=f"Work Order {wo} operation {idx} ({op['operation']})", ws=ws, qty=flt(qty),
                       rejected=flt(rejected), done=wr.processed(op), run_s=run_s, ideal_cycle_s=ict, source=src)
    except wr.WorkflowStepError as e:
        _fail(str(e), title="Faster than the ideal cycle time")


def _step(session, wo, name, *, operation, qty, rejected, n, eid, source, note, at=None, over=False,
          idle="job_complete") -> dict:
    frappe.db.commit()                                        # no read view before the lock (see machine.py)
    try:
        row = machine._session_row(session, lock=True)       # serialises every event of the session
        facts = _facts(session, wo)
        idx = None
        if name in wr.OP_STEPS and facts.get("loaded"):
            try:
                idx = wr.resolve_op(facts, operation)
            except wr.WorkflowStepError as e:
                _fail(f"Work Order {wo}: {e}")
        if name in wr.REPEATABLE and n is None:
            n = 1 + sum(1 for e in _wf_events(session, wo) if e.step == name and
                        (idx is None or e.operation_idx == idx))
        eid = eid or wr.event_id(session, wo, name, idx, n if name in wr.REPEATABLE else None)
        sig = wr.signature(name, wo, idx, qty, rejected)
        prev = _existing(eid, lock=True)
        if prev:
            if prev.session != session or _parse(prev.params).get("signature") != sig:
                _fail(f"Workflow event id {eid} was already used for {prev.step} on {prev.work_order} in "
                      f"{prev.session} with other parameters; it is not applied again.", WorkflowEventConflict,
                      title="Event id already used")
            frappe.db.rollback()
            return {"applied": False, "duplicate": True, "event": _event_out(prev),
                    "session": {"simulation_id": session, "generated_event_count": row.generated_event_count}}
        if row.status != sm.RUNNING:
            _fail(f"Session {session} is {row.status}; workflow steps run only while it is RUNNING.",
                  SessionStateError, title="Session not running")
        if wo not in _session_work_orders(session):
            _fail(f"Work Order {wo} is not part of session {session}.")
        try:
            wr.check_step(facts, name, idx=idx, qty=qty, rejected=rejected)
        except wr.WorkflowStepError as e:
            _fail(str(e))
        at, sim_dt = _event_time(row, session, at)
        if name == wr.PRODUCE and not over:
            _speed_guard(session, wo, facts, idx, qty, rejected, at)
        ctx = frappe._dict(session=session, row=row, wo=wo, facts=facts, idx=idx, qty=flt(qty),
                           rejected=flt(rejected), eid=eid, at=at, sim_dt=sim_dt, idle_cause=idle,
                           allow_over_speed=over, state=_parse(row.production_state))
        try:
            result, links = HANDLERS[name](ctx)
        except (frappe.QueryDeadlockError, WorkflowStepError, SessionStateError, WorkflowEventConflict,
                machine.MachineTransitionError, machine.MachineEventConflict):
            raise
        except Exception as e:                                # ERPNext's own validation said no
            msg = _clean(e) or _clean(" ".join(str(m) for m in frappe.local.message_log or [])) or type(e).__name__
            frappe.db.rollback()
            frappe.local.message_log = []
            _fail(f"ERPNext refused {name} for Work Order {wo} ({type(e).__name__}): {msg}", ERPNextRefused,
                  title="ERPNext refused the step")
        if over and name == wr.PRODUCE:
            result["allow_over_speed"] = True                 # recorded: this unit count skipped the speed guard
        ev = _insert_event(session, name, eid, wo, idx, qty=ctx.qty, rejected=ctx.rejected, sim_dt=sim_dt, at=at,
                           source=source, note=note, sig=sig, result=result, links=links)
        new_facts = wr.apply_step(facts, name, idx=idx, qty=ctx.qty, rejected=ctx.rejected, result=result)
        fresh = machine._session_row(session, lock=True)    # machine transitions in this step updated it
        state = _parse(fresh.production_state)
        _refresh_cache(state, wo, new_facts)
        count = int(fresh.generated_event_count or 0) + 1
        frappe.db.sql("UPDATE `tabSimulation Session` SET generated_event_count=%s, production_state=%s "
                      "WHERE name=%s", (count, json.dumps(state, default=str), session))
        frappe.db.commit()
        frappe.local.message_log = []                         # ERPNext's "created" alerts; the result says it all
    except Exception:
        frappe.db.rollback()
        raise
    return {"applied": True, "duplicate": False, "event": _event_out(ev), "work_order": _wo_view(new_facts),
            "session": {"simulation_id": session, "generated_event_count": count}}


# --------------------------------------------------------------------------------------------------
# Machine hook: the running Job Card follows its machine (called inside machine._transition)
# --------------------------------------------------------------------------------------------------
def on_machine_transition(*, session: str, ws: str, from_state: str, to_state: str, cause: str, sim_dt, at: float,
                          machine_event_id: str, state: dict) -> int:
    """Pause the machine's running Job Card when the machine leaves RUNNING; resume it when the machine is RUNNING
    again. Records a workflow event (job_paused / job_resumed) and returns how many events it generated."""
    act = ((state.get("workflow") or {}).get("active") or {}).get(ws)
    if not act:
        return 0
    if from_state == ms.RUNNING and to_state != ms.RUNNING and not act.get("paused"):
        name = wr.JOB_PAUSED
    elif to_state == ms.RUNNING and from_state != ms.RUNNING and act.get("paused"):
        name = wr.JOB_RESUMED
    else:
        return 0
    jc = frappe.get_doc("Job Card", act["job_card"])
    if jc.docstatus != 0:
        return 0
    if name == wr.JOB_PAUSED:
        jc.pause_job(end_time=sim_dt)              # ERPNext: time log closed, On Hold, Workstation -> Idle
    else:
        jc.resume_job(start_time=sim_dt)           # ERPNext: new time log, Work In Progress, Workstation -> Production
    jc.reload()
    wo, idx = act["work_order"], int(act["idx"])
    before = _facts(session, wo)                  # read before this event is inserted
    eid = f"{machine_event_id}:job"[:140]
    result = {"job_card": jc.name, "job_card_status": jc.status, "machine_from": from_state, "machine_to": to_state,
              "cause": cause, "workstation_status": frappe.db.get_value("Workstation", ws, "status")}
    _insert_event(session, name, eid, wo, idx, sim_dt=sim_dt, at=at, source=ms.ENGINE,
                  note=f"machine {ws} {from_state} -> {to_state} ({cause})",
                  sig=wr.signature(name, wo, idx), result=result,
                  links={"job_card": jc.name, "workstation": ws, "machine_event": machine_event_id,
                         "operation": act.get("operation"), "employee": act.get("employee")})
    _refresh_cache(state, wo, wr.apply_step(before, name, idx=idx, result=result))
    return 1


def downtime_context(session: str, ws: str, state: dict) -> dict:
    """Operator, Work Order and Job Card for a Downtime Entry on `ws` (machine.write_downtime_entry)."""
    act = ((state.get("workflow") or {}).get("active") or {}).get(ws) or {}
    wo = act.get("work_order") or next(iter(_session_work_orders(session)), None)
    company = frappe.db.get_value("Work Order", wo, "company") if wo else None
    operator = act.get("employee") or next(iter(_employees(company)), None)
    return {"operator": operator, "work_order": wo if act else None, "job_card": act.get("job_card"),
            "company": company}


def close_at_stop(session: str, state: dict, sim_dt, why: str) -> dict:
    """When a session stops: write the Downtime Entry of every breakdown still open (to the stop time) and pause
    every running Job Card, so ERPNext keeps no open time log for a session that no longer runs. Not events
    (the session is no longer RUNNING); recorded in production_state.workflow.closed_at_stop. A failure is
    recorded as a warning and never blocks the stop."""
    done = {"downtime_entries": [], "paused_job_cards": [], "at": str(sim_dt), "why": why}
    for e in state.get("workstations") or []:
        if e.get("machine_state") in ms.BREAKDOWN_STATES:
            def downtime(e=e):
                name = machine.write_downtime_entry(
                    session, e["workstation"], end_sim_time=sim_dt, closing_event_id=None, closing_cause=None,
                    state=state, mes_issue=e.get("mes_machine_issue"), why=f"closed when the session {why}")
                if name:
                    done["downtime_entries"].append(name)
            _guarded(state, f"Downtime Entry for {e['workstation']}", downtime)
        elif ms.stop_reason_for(e.get("machine_state"), e.get("cause")) and e.get("since_sim_time"):
            def stop_entry(e=e):                     # Phase 10: an open setup / hold / shortage / operator delay
                name = machine.write_stop_entry(
                    session, e["workstation"], state_name=e["machine_state"], cause=e["cause"],
                    start_sim_time=e["since_sim_time"], end_sim_time=sim_dt,
                    opened_by=e.get("last_event_id") or ms.initial_opener(session, e["workstation"]),
                    closing_event_id=None, closing_cause=None, state=state, why=f"closed when the session {why}")
                if name:
                    done["downtime_entries"].append(name)
            _guarded(state, f"Downtime Entry for {e['workstation']}", stop_entry)
    for ws, act in ((state.get("workflow") or {}).get("active") or {}).items():
        if act.get("paused"):
            continue

        def pause(ws=ws, act=act):
            jc = frappe.get_doc("Job Card", act["job_card"])
            if jc.docstatus == 0 and _open_logs(jc):
                jc.pause_job(end_time=sim_dt)
                act["paused"] = True
                done["paused_job_cards"].append(jc.name)
        _guarded(state, f"pause Job Card {act.get('job_card')}", pause)
    if done["downtime_entries"] or done["paused_job_cards"]:
        state.setdefault("workflow", {})["closed_at_stop"] = done
    return done


def _guarded(state: dict, what: str, fn) -> None:
    frappe.db.savepoint("erpsim_close")
    try:
        fn()
    except Exception as e:
        frappe.db.rollback(save_point="erpsim_close")
        frappe.local.message_log = []
        state.setdefault("warnings", []).append(f"At stop, {what} failed: {_clean(e) or type(e).__name__}")


# --------------------------------------------------------------------------------------------------
# Convenience: machine actions on an operation, a deterministic run, and reading
# --------------------------------------------------------------------------------------------------
def machine_action(session: str | None, work_order: str, operation, action: str, *, cause: str | None = None,
                   n=None, event_id: str | None = None, note: str | None = None, at_sim_seconds=None) -> dict:
    """Apply one machine transition (breakdown, repair_start, repair_complete, quality_hold, quality_release,
    starve, material_available, block, unblock) to the machine running the operation. ENGINE source, with a
    deterministic event id <SIM>:<WO>:op<idx>:<action>:<n>; the Job Card follows through the machine hook, and a
    closed breakdown writes the Downtime Entry."""
    session = machine._resolve_session(session)
    wo = (work_order or "").strip()
    try:
        to_state, default_cause = wr.check_machine_action((action or "").strip().lower())
        facts = _facts(session, wo)
        if not facts.get("loaded"):
            raise wr.WorkflowStepError(f"Work Order {wo} is not loaded in session {session}")
        idx = wr.resolve_op(facts, operation)
        op = wr.op_of(facts, idx)
        if op["status"] not in (wr.RUNNING, wr.PAUSED):
            raise wr.WorkflowStepError(f"operation {idx} ({op['operation']}) is {op['status']}; a machine action "
                                       "needs a running (or paused) operation")
    except wr.WorkflowStepError as e:
        _fail(str(e))
    action = action.strip().lower()
    if n in (None, ""):
        prefix = wr.machine_action_event_id(session, wo, idx, action, 0)[:-1]
        n = 1 + frappe.db.count(machine.EVENT_DT, {"session": session, "event_id": ["like", f"{prefix}%"]})
    eid = event_id or wr.machine_action_event_id(session, wo, idx, action, int(n))
    out = machine.transition(session, op["workstation"], to_state, cause or default_cause, source=ms.ENGINE,
                             event_id=eid, work_order=wo, note=note or f"{action} on {op['operation']}",
                             at_sim_seconds=at_sim_seconds)
    out["work_order"] = _wo_view(_facts(session, wo))
    return out


def run(session: str | None, work_order: str, *, cycles=1, rejects=None, until: str | None = None,
        max_steps: int = 200, allow_over_speed=0) -> dict:
    """Run the Work Order's remaining steps deterministically (each through step(), so each is validated,
    idempotent and its own transaction). Stops at the end, at `until` (a stage), or when blocked."""
    session = machine._resolve_session(session)
    rejects = _parse(rejects) if isinstance(rejects, str) else (rejects or {})
    cycles = max(cint(cycles) or 1, 1)
    if until and until not in wr.STAGES:
        _fail(f"until must be one of {', '.join(wr.STAGES)}")
    done, stop = [], None
    for _ in range(max(int(max_steps), 1)):
        facts = _facts(session, work_order)
        if until and wr.stage(facts) == until:
            stop = f"reached {until}"
            break
        nxt = wr.next_step(facts, cycles=cycles, rejects=rejects)
        if nxt is None:
            stop = "completed"
            break
        name, p = nxt
        if name == "blocked":
            stop = f"blocked: {p['reason']}"
            break
        r = step(session, work_order, name, operation=p.get("operation"), qty=p.get("qty"),
                 rejected_qty=p.get("rejected_qty"), cycle=p.get("cycle"), allow_over_speed=allow_over_speed)
        done.append({"step": name, "operation": p.get("operation"), "qty": p.get("qty"),
                     "rejected_qty": p.get("rejected_qty"), "event_id": r["event"]["event_id"],
                     "applied": r["applied"], "duplicate": r["duplicate"], "result": r["event"]["result"]})
        if name == wr.CHECK and not r["event"]["result"].get("available"):
            stop = "blocked: material shortage"
            break
    return {"simulation_id": session, "work_order": work_order, "steps": done, "stopped": stop or "max_steps",
            "final": _wo_view(_facts(session, work_order), cycles=cycles)}


def status(session: str | None = None, work_order: str | None = None) -> dict:
    """The workflow of every Work Order in the session (from the event table), next to ERPNext's own records."""
    name = machine._resolve_session(session)
    row = machine._session_row(name, lock=False)
    now_el = machine._now_elapsed(row, now_datetime())
    wos = [work_order] if work_order else _session_work_orders(name)
    out_wos = []
    for wo in wos:
        view = _wo_view(_facts(name, wo))
        erp = frappe.db.get_value("Work Order", wo, ["status", "qty", "produced_qty", "process_loss_qty",
                                                     "material_transferred_for_manufacturing"], as_dict=True)
        view["erpnext"] = {
            "work_order": erp,
            "job_cards": frappe.get_all("Job Card", filters={"work_order": wo, "docstatus": ["<", 2]},
                                        fields=["name", "operation", "workstation", "status", "docstatus",
                                                "for_quantity", "total_completed_qty", "process_loss_qty",
                                                "is_paused"], order_by="sequence_id asc, name asc"),
            "stock_entries": frappe.get_all("Stock Entry", filters={"work_order": wo, "docstatus": 1},
                                            fields=["name", "purpose", "fg_completed_qty", "process_loss_qty"],
                                            order_by="creation asc"),
        }
        out_wos.append(view)
    wf_count = frappe.db.count(WF_DT, {"session": name})
    m_count = frappe.db.count(machine.EVENT_DT, {"session": name})
    return {"simulation_id": name, "status": row.status, "accepting_steps": row.status == sm.RUNNING,
            "simulation_time": machine._sim_dt(row, now_el), "sim_elapsed_seconds": round(now_el, 3),
            "generated_event_count": row.generated_event_count or 0, "machine_event_count": m_count,
            "workflow_event_count": wf_count,
            "counts_consistent": (row.generated_event_count or 0) == m_count + wf_count,
            "work_orders": out_wos,
            "closed_at_stop": (_parse(row.production_state).get("workflow") or {}).get("closed_at_stop")}


def history(session: str | None = None, work_order: str | None = None, limit=500, after_seq=None) -> dict:
    name = machine._resolve_session(session)
    filters = {"session": name}
    if work_order:
        filters["work_order"] = work_order
    if after_seq not in (None, ""):
        filters["seq"] = [">", int(after_seq)]
    limit = max(1, min(int(limit or 500), 5000))
    rows = frappe.get_all(WF_DT, filters=filters, fields=["*"], order_by="seq asc", limit_page_length=limit)
    return {"simulation_id": name, "work_order": work_order, "count": len(rows),
            "events": [_event_out(frappe._dict(r)) for r in rows]}
