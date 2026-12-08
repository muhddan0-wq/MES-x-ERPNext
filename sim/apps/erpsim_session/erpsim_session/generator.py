"""Time-driven production generator on the erpsim site (Phase 10).

`start()` takes a snapshot of the session's Work Orders (quantities, operations in sequence, ideal cycle times,
candidate workstations, the Job Card's own workstation), resolves the preset + overrides, and saves both with the
seed and the start second in production_state.generator. The plan is a pure function of that record
(generator_rules.plan), so it is the same on every tick and on every run with the same seed.

`tick()` applies the steps that are due (simulated time has reached them), in order, through the existing
validated paths only:
  workflow.step(..., event_id, at_sim_seconds)            (the speed guard applies: the generator never overrides it)
  workflow.machine_action(..., event_id, at_sim_seconds)
  machine.transition(..., source=ENGINE, event_id, at_sim_seconds)
Every step has a deterministic event id "<SIM>:gen:<key>", so a retried tick finds it applied (or gets a duplicate)
and never makes a second cycle. A tick holds a MariaDB named lock, so two tick callers never interleave. At most
`max_events` steps and about `budget_s` seconds per tick (a session at 3600x has a lot to catch up).

Phase 12, absorbing manual interventions: an event in the session that the generator did not make (its event id does
not start with "<SIM>:gen:"; a breakdown, defect, shortage, paused workstation, an operation produced or completed by
hand ...) makes the next tick re-plan the rest of the run from the session's current state (generator_rules.replan),
in a new "epoch", instead of stopping with an error. Each absorbed event is recorded in production_state.generator
(absorbed: event id, what, who, source, simulated second, epoch). An operation whose machine a person stopped waits
until a person brings the machine back to RUNNING ("waiting"); that event re-plans again. A run without interventions
never re-plans, so the same seed still gives the same events. A planned step refused for any other reason still stops
the generator with status "error".

Who ticks: the sim-only runner service (Compose service "runner" in the erpsim project, sim/runner.py loop:
erpsim_session.runner) every ~2 s, with no terminal open (Phase 12); or the host loop
`python sim/simsession.py generate-watch`. Both may run: a tick holds a MariaDB named lock. Nothing runs inside the
browser.
"""
from __future__ import annotations

import json
import math
import time

import frappe
from frappe.utils import cint, flt, now_datetime

from erpsim_session import generator_rules as gr
from erpsim_session import machine
from erpsim_session import machine_state as ms
from erpsim_session import state_machine as sm
from erpsim_session import workflow
from erpsim_session import work_calendar
from erpsim_session import workflow_rules as wr

KEY = "generator"
RUNNING, DONE, STOPPED, ERROR = "running", "done", "stopped", "error"
TICK_SEEN_KEY = "erpsim_generator_tick:{}"
RUNNER_KEY = "erpsim_runner_heartbeat"
ABSORBED_KEEP = 200


class GeneratorRefused(frappe.ValidationError):
    pass


def _fail(msg: str):
    frappe.throw(msg, GeneratorRefused, title="Generator refused")


def _state(row) -> dict:
    return workflow._parse(row.production_state)


def _save(session: str, update: dict) -> dict:
    """Merge `update` into production_state.generator under the session row lock (machine / workflow events write
    production_state too, always from a fresh locked read)."""
    frappe.db.commit()
    row = machine._session_row(session, lock=True)
    state = _state(row)
    g = state.setdefault(KEY, {})
    g.update(update)
    frappe.db.sql("UPDATE `tabSimulation Session` SET production_state=%s WHERE name=%s",
                  (json.dumps(state, default=str), session))
    frappe.db.commit()
    return g


def _config(session: str) -> dict | None:
    row = machine._session_row(session, lock=False)
    return _state(row).get(KEY)


def _plan(cfg: dict) -> dict:
    """The plan being applied: epoch 0 (the start's plan) or the latest re-plan after an intervention."""
    eps = cfg.get("epochs") or []
    if not eps:
        return gr.plan(cfg["inputs"], cfg["seed"], cfg["params"])
    return gr.replan(eps[-1]["state"], cfg["seed"], cfg["params"])


def _plan_hash(cfg: dict) -> str | None:
    eps = cfg.get("epochs") or []
    return eps[-1]["plan_hash"] if eps else cfg.get("plan_hash")


def _progress(cfg: dict, p: dict, applied: set[str]) -> dict:
    prog = gr.progress(p, applied)
    before = int((cfg.get("epochs") or [{}])[-1].get("applied_before") or 0) if cfg.get("epochs") else 0
    prog["applied"] += before
    prog["total"] += before
    held = p.get("held") or []
    prog["waiting"] = held
    prog["finished"] = prog["finished"] and not held
    return prog


def _prefix(session: str) -> str:
    return f"{session}:gen:"


def _event_id(session: str, key: str) -> str:
    return wr._ID_CLEAN.sub("-", _prefix(session) + key)[:140]


def _max_seqs(session: str) -> dict:
    m = frappe.db.sql(f"SELECT IFNULL(MAX(seq), 0) FROM `tab{machine.EVENT_DT}` WHERE session=%s", session)[0][0]
    w = frappe.db.sql(f"SELECT IFNULL(MAX(seq), 0) FROM `tab{workflow.WF_DT}` WHERE session=%s", session)[0][0]
    return {"machine": int(m or 0), "workflow": int(w or 0)}


def _applied(session: str) -> set[str]:
    like = _prefix(session) + "%"
    ids = frappe.db.sql(f"SELECT event_id FROM `tab{workflow.WF_DT}` WHERE session=%s AND event_id LIKE %s",
                        (session, like))
    ids += frappe.db.sql(f"SELECT event_id FROM `tab{machine.EVENT_DT}` WHERE session=%s AND event_id LIKE %s",
                         (session, like))
    n = len(_prefix(session))
    return {r[0][n:] for r in ids}


# --------------------------------------------------------------------------------------------------
# Inputs snapshot
# --------------------------------------------------------------------------------------------------
def snapshot(session: str) -> list[dict]:
    """The session's Work Orders as the planner needs them, read from this site's ERPNext data."""
    row = machine._session_row(session, lock=False)
    state = _state(row)
    cands = {(w["work_order"], int(o["idx"])): o.get("candidates") or []
             for w in state.get("work_orders") or [] for o in w.get("operations") or []}
    out = []
    for name in workflow._session_work_orders(session):
        wo = frappe.get_doc("Work Order", name)
        ops = []
        for op in wo.operations:
            jcs = frappe.get_all("Job Card", filters={"work_order": name, "operation_id": op.name, "docstatus": 0},
                                 fields=["name", "workstation", "time_required", "for_quantity"], order_by="creation asc")
            jc = jcs[0] if jcs else None
            routed = wr.routing_ict(op.time_in_mins, wr.operation_qty(wo.qty, wo.get("track_semi_finished_goods"),
                                                                       op.get("output_qty")))
            if routed:                       # 2026-12-08: the routing first, as mes_oee.plant.job_card_ideal_s
                ict, src = routed, "routing time"
            elif jc and flt(jc.time_required) > 0 and flt(jc.for_quantity) > 0:
                ict, src = flt(jc.time_required) * 60 / flt(jc.for_quantity), f"Job Card {jc.name}"
            elif flt(op.time_in_mins) > 0 and flt(wo.qty) > 0:
                ict, src = flt(op.time_in_mins) * 60 / flt(wo.qty), "routing time"
            else:
                ict, src = 0.0, None
            ops.append({"idx": int(op.idx), "operation": op.operation,
                        "sequence": wr.sequence_of({"sequence_id": op.get("sequence_id"), "idx": op.idx}),
                        "ict": round(ict, 6), "ict_source": src, "candidates": cands.get((name, int(op.idx)), []),
                        "preferred": jc.workstation if jc else None, "job_card": jc.name if jc else None})
        out.append({"name": name, "qty": flt(wo.qty), "item": wo.production_item, "operations": ops})
    return out


# --------------------------------------------------------------------------------------------------
# API
# --------------------------------------------------------------------------------------------------
def preview(session=None, preset=None, seed=None, overrides=None, at_sim_seconds=None) -> dict:
    """The plan the generator would make, without starting it (nothing is written)."""
    session = machine._resolve_session(session)
    cfg = _build(session, preset, seed, overrides, at_sim_seconds, check=False)
    p = _plan(cfg)
    return {"simulation_id": session, "preset": cfg["preset"], "seed": cfg["seed"], "params": cfg["params"],
            "summary": p["summary"], "ops": p["ops"], "plan_hash": gr.plan_hash(p),
            "steps": [{"seq": s["seq"], "at": s["at"], "label": gr.label(s)} for s in p["steps"]]}


def _build(session, preset, seed, overrides, at_sim_seconds, *, check: bool) -> dict:
    try:
        params = gr.resolve_params(preset, overrides)
        seed = cint(seed) if seed not in (None, "") else gr.DEFAULT_SEED
    except gr.GeneratorError as e:
        _fail(str(e))
    row = machine._session_row(session, lock=False)
    now_el = machine._now_elapsed(row, now_datetime())
    if at_sim_seconds in (None, ""):
        t0 = float(int(now_el) + 1) if row.status == sm.RUNNING else float(int(now_el))
    else:
        t0 = flt(at_sim_seconds)
        if t0 < 0 or t0 > now_el + 1.0:
            _fail(f"at_sim_seconds {t0:g} is outside the session's simulated time 0..{now_el:.0f}")
    if check:
        if row.status not in (sm.RUNNING, sm.PAUSED):
            _fail(f"Session {session} is {row.status}; start the generator on a RUNNING (or PAUSED) session.")
        n_wf = frappe.db.count(workflow.WF_DT, {"session": session})
        if n_wf:
            _fail(f"Session {session} already has {n_wf} workflow event(s); the generator starts from untouched Work "
                  "Orders. Reset the sim and create a new session.")
        states = machine.machine_states(session)
        busy = [f"{m['workstation']} {m['machine_state']}" for m in states.get("machines") or []
                if m.get("machine_state") != ms.IDLE]
        if busy:
            _fail("The generator needs every machine of the session IDLE at its start; not idle: " + ", ".join(busy))
        last = machine._last_event(session)
        if last and float(last.sim_elapsed_seconds or 0) > t0:
            _fail(f"at_sim_seconds {t0:g} is before the session's last machine event ({last.sim_elapsed_seconds:g} s).")
    inputs = {"t0": int(round(t0)) if float(t0).is_integer() else int(t0) + 1, "work_orders": snapshot(session),
              # 2026-12-08: machines run only in the plant's working time (Workstation Working Hours), as mes_oee
              # measures them; None when no workstation has working hours (continuous, as before)
              "calendar": work_calendar.generator_calendar(workflow._session_workstations(session),
                                                           row.sim_start_time)}
    try:
        gr.plan(inputs, seed, params)                    # refuses bad inputs before anything is saved
    except gr.GeneratorError as e:
        _fail(str(e))
    return {"preset": (preset or gr.DEFAULT_PRESET), "seed": seed, "params": params,
            "overrides": overrides if isinstance(overrides, dict) else (json.loads(overrides) if overrides else {}),
            "inputs": inputs}


def start(session=None, preset=None, seed=None, overrides=None, at_sim_seconds=None, resume=0) -> dict:
    session = machine._resolve_session(session)
    cur = _config(session)
    if cur:
        if cint(resume) and cur.get("status") in (STOPPED, ERROR):
            _save(session, {"status": RUNNING, "last_error": None, "resumed_at": str(now_datetime())})
            return status(session)
        _fail(f"Session {session} already has a generator ({cur.get('preset')}, seed {cur.get('seed')}, "
              f"{cur.get('status')}). A stopped or failed one can be resumed with resume=1; for a new run, reset the "
              "sim and create a new session.")
    cfg = _build(session, preset, seed, overrides, at_sim_seconds, check=True)
    p = _plan(cfg)
    cfg.update(status=RUNNING, started_at=str(now_datetime()), by_user=frappe.session.user,
               plan_hash=gr.plan_hash(p), params_hash=gr.params_hash(cfg["params"]), total=len(p["steps"]),
               end=p["end"], summary=p["summary"], last_error=None, seen=_max_seqs(session), epochs=[], absorbed=[])
    _save(session, cfg)
    return status(session)


def stop(session=None, reason=None) -> dict:
    session = machine._resolve_session(session)
    cur = _config(session)
    if not cur:
        _fail(f"Session {session} has no generator.")
    if cur.get("status") == RUNNING:
        _save(session, {"status": STOPPED, "stopped_at": str(now_datetime()), "stop_reason": reason or "stopped"})
    return status(session)


def runner_heartbeat() -> dict | None:
    """The sim-only runner service's last heartbeat (erpsim_session.runner), with its age in seconds."""
    hb = frappe.cache().get_value(RUNNER_KEY)
    if not hb:
        return None
    hb = hb if isinstance(hb, dict) else json.loads(hb)
    try:
        hb["age_s"] = round((now_datetime() - frappe.utils.get_datetime(hb.get("at"))).total_seconds(), 1)
    except Exception:
        hb["age_s"] = None
    return hb


def status(session=None) -> dict:
    session = machine._resolve_session(session)
    row = machine._session_row(session, lock=False)
    cfg = _state(row).get(KEY)
    out = {"simulation_id": session, "session_status": row.status,
           "sim_elapsed_seconds": machine._now_elapsed(row, now_datetime()), "generator": None,
           "presets": list(gr.PRESETS), "runner": runner_heartbeat()}
    if not cfg:
        return out
    p = _plan(cfg)
    prog = _progress(cfg, p, _applied(session))
    seen = frappe.cache().get_value(TICK_SEEN_KEY.format(session))
    out["generator"] = {k: cfg.get(k) for k in ("preset", "seed", "params", "overrides", "status", "started_at",
                                                 "plan_hash", "total", "end", "summary", "last_error", "stop_reason")}
    eps = cfg.get("epochs") or []
    out["generator"].update(progress=prog, start=p["start"], ops=p["ops"], last_tick=seen,
                            last_tick_age_s=(now_datetime() - frappe.utils.get_datetime(seen)).total_seconds()
                            if seen else None,
                            epoch=eps[-1]["n"] if eps else 0, replans=len(eps),
                            current_plan_hash=_plan_hash(cfg), current_end=p["end"],
                            waiting=prog["waiting"], absorbed=(cfg.get("absorbed") or [])[-20:],
                            absorbed_count=len(cfg.get("absorbed") or []))
    return out


def tick(session=None, max_events=20, budget_s=20) -> dict:
    """Apply the due steps. Returns {applied: [...], status, progress}."""
    session = machine._resolve_session(session)
    frappe.cache().set_value(TICK_SEEN_KEY.format(session), str(now_datetime()), expires_in_sec=3600)
    cfg = _config(session)
    if not cfg:
        return {"simulation_id": session, "status": None, "applied": [], "note": "no generator in this session"}
    if cfg.get("status") != RUNNING:
        return {"simulation_id": session, "status": cfg.get("status"), "applied": []}
    lock = f"erpsim_gen_{session}"[:64]
    if not frappe.db.sql("SELECT GET_LOCK(%s, 0)", lock)[0][0]:
        return {"simulation_id": session, "status": RUNNING, "applied": [], "note": "another tick is running"}
    try:
        return _tick(session, cfg, max(min(cint(max_events) or 20, 200), 1), max(flt(budget_s) or 20, 1))
    finally:
        frappe.db.sql("SELECT RELEASE_LOCK(%s)", lock)


def _tick(session: str, cfg: dict, max_events: int, budget_s: float) -> dict:
    row = machine._session_row(session, lock=False)
    if row.status != sm.RUNNING:
        return {"simulation_id": session, "status": RUNNING, "applied": [], "note": f"session is {row.status}"}
    if "seen" not in cfg:                                  # a generator started before Phase 12
        cfg = _save(session, {"seen": _max_seqs(session), "epochs": cfg.get("epochs") or [],
                              "absorbed": cfg.get("absorbed") or []})
    absorbed = []
    foreign = _foreign(session, cfg)
    if foreign:
        cfg, absorbed = _absorb(session, cfg, foreign)
        if cfg.get("status") != RUNNING:
            return {"simulation_id": session, "status": cfg.get("status"), "applied": [], "absorbed": absorbed,
                    "error": cfg.get("last_error")}
    p = _plan(cfg)
    if gr.plan_hash(p) != _plan_hash(cfg):
        _save(session, {"status": ERROR, "last_error": "the plan no longer matches the one saved at start "
                                                        "(code changed?); nothing applied"})
        return {"simulation_id": session, "status": ERROR, "applied": []}
    applied = _applied(session)
    now_el = machine._now_elapsed(row, now_datetime())
    todo = gr.due(p, applied, now_el, limit=max_events)
    done, t_begin = [], time.monotonic()
    for s in todo:
        if time.monotonic() - t_begin > budget_s:
            break
        try:
            r = _apply(session, s)
        except Exception as e:                                # a refusal
            frappe.db.rollback()
            frappe.local.message_log = []
            msg = workflow._clean(e) or type(e).__name__
            late = _foreign(session, cfg)
            if late:                                          # a person changed the session meanwhile: absorb it
                cfg, more = _absorb(session, cfg, late, refused=f"step {s['seq']} ({gr.label(s)}): {msg}")
                return {"simulation_id": session, "status": cfg.get("status"), "applied": done,
                        "absorbed": absorbed + more, "progress": _progress(cfg, _plan(cfg), _applied(session))}
            _save(session, {"status": ERROR, "last_error": f"step {s['seq']} at {s['at']} s ({gr.label(s)}): {msg}",
                            "failed_at": str(now_datetime())})
            return {"simulation_id": session, "status": ERROR, "applied": done, "error": msg, "absorbed": absorbed,
                    "progress": _progress(cfg, p, _applied(session))}
        done.append({"seq": s["seq"], "at": s["at"], "label": gr.label(s), "duplicate": r})
    prog = _progress(cfg, p, _applied(session))
    st = RUNNING
    if prog["finished"]:
        st = DONE
        _save(session, {"status": DONE, "finished_at": str(now_datetime())})
    return {"simulation_id": session, "status": st, "applied": done, "progress": prog, "absorbed": absorbed,
            "sim_elapsed_seconds": now_el}


# --------------------------------------------------------------------------------------------------
# Phase 12: absorbing manual interventions
# --------------------------------------------------------------------------------------------------
def _foreign(session: str, cfg: dict) -> list[dict]:
    """Events of the session that the generator did not make, newer than the last ones it absorbed."""
    seen = cfg.get("seen") or {}
    like = _prefix(session) + "%"
    m = frappe.db.sql(f"""SELECT 'machine' AS kind, seq, event_id, workstation, work_order, to_state, cause, source,
                                 by_user, recorded_at, sim_elapsed_seconds, note
                          FROM `tab{machine.EVENT_DT}` WHERE session=%s AND seq>%s AND event_id NOT LIKE %s
                          ORDER BY seq""", (session, int(seen.get("machine") or 0), like), as_dict=True)
    w = frappe.db.sql(f"""SELECT 'workflow' AS kind, seq, event_id, workstation, work_order, step, operation_idx, qty,
                                 rejected_qty, source, by_user, recorded_at, sim_elapsed_seconds, note
                          FROM `tab{workflow.WF_DT}` WHERE session=%s AND seq>%s AND event_id NOT LIKE %s
                          ORDER BY seq""", (session, int(seen.get("workflow") or 0), like), as_dict=True)
    return sorted(m + w, key=lambda e: (float(e.sim_elapsed_seconds or 0), str(e.recorded_at), e.kind, e.seq))


def _what(e) -> str:
    if e.kind == "machine":
        return f"{e.workstation} -> {e.to_state}/{e.cause}"
    q = f" {flt(e.qty):g}+{flt(e.rejected_qty):g}r" if e.step == wr.PRODUCE else ""
    op = f" op{e.operation_idx}" if e.operation_idx else ""
    return f"{e.work_order} {e.step}{op}{q}"


def _build_state(session: str, cfg: dict, t0: int, prev: dict, applied: set[str], epoch: int) -> dict:
    """The session as generator_rules.replan needs it, at simulated second t0."""
    static = {(w["name"], int(o["idx"])): o for w in cfg["inputs"]["work_orders"] for o in w["operations"]}
    gen = _prefix(session)
    last = {}
    for ws in workflow._session_workstations(session):
        last[ws] = machine._last_event(session, ws)
    busy = set()
    wos = []
    for w in cfg["inputs"]["work_orders"]:
        name = w["name"]
        facts = workflow._facts(session, name)
        entry = {"name": name, "qty": w["qty"], "loaded": bool(facts.get("loaded")),
                 "material_check": facts.get("material_check"), "transferred": bool(facts.get("transferred")),
                 "manufactured": bool(facts.get("manufactured")), "completed": bool(facts.get("completed")),
                 "operations": []}
        if not facts.get("loaded"):
            entry["operations"] = [dict(o, status=wr.PENDING, ws=None, good=0, rejected=0, input=None, run_s=0.0,
                                        hold=None, carry=[]) for o in w["operations"]]
            wos.append(entry)
            continue
        for fo in facts["operations"]:
            idx = int(fo["idx"])
            st = static.get((name, idx)) or {}
            o = {"idx": idx, "operation": fo["operation"], "sequence": st.get("sequence", fo["sequence"]),
                 "ict": st.get("ict"), "candidates": st.get("candidates") or fo.get("candidates") or [],
                 "preferred": st.get("preferred"), "status": fo["status"], "ws": fo.get("workstation"),
                 "good": fo["good"], "rejected": fo["rejected"], "input": wr.input_qty(facts, idx), "run_s": 0.0,
                 "hold": None, "carry": []}
            if fo["status"] in (wr.RUNNING, wr.PAUSED) and fo.get("workstation"):
                ws = fo["workstation"]
                busy.add(ws)
                start = frappe.db.sql(f"SELECT MAX(sim_elapsed_seconds) FROM `tab{workflow.WF_DT}` WHERE session=%s "
                                      "AND work_order=%s AND operation_idx=%s AND step=%s",
                                      (session, name, idx, wr.START))[0][0]
                evs = frappe.db.sql(f"SELECT sim_elapsed_seconds, to_state FROM `tab{machine.EVENT_DT}` WHERE "
                                    "session=%s AND workstation=%s ORDER BY seq ASC", (session, ws))
                o["run_s"] = round(wr.running_seconds([(float(t or 0), x) for t, x in evs], float(start or 0),
                                                      float(t0)), 3)
                ev = last.get(ws)
                state_now = ev.to_state if ev else ms.INITIAL_STATE
                if state_now != ms.RUNNING:
                    if ev and str(ev.event_id or "").startswith(gen):
                        o["carry"] = gr.carry_steps(prev["steps"], applied, name, idx)
                        if not o["carry"]:
                            o["hold"] = f"{ws} is {state_now}/{ev.cause} and no planned step ends it"
                    else:
                        o["hold"] = (f"{ws} is {state_now}/{ev.cause if ev else ''}, set by a person; the generator "
                                     "waits until the machine is RUNNING again")
            entry["operations"].append(o)
        wos.append(entry)
    unavailable = {}
    for ws, ev in last.items():
        if ws in busy or not ev or ev.to_state == ms.IDLE:
            continue
        unavailable[ws] = f"{ev.to_state}/{ev.cause}"
    return {"t0": t0, "epoch": epoch, "work_orders": wos, "unavailable": unavailable,
            "calendar": cfg["inputs"].get("calendar")}


def _absorb(session: str, cfg: dict, foreign: list, refused: str | None = None) -> tuple[dict, list]:
    """Re-plan the rest of the run from the current state after events the generator did not make."""
    last_m = machine._last_event(session)
    last_w = frappe.db.sql(f"SELECT MAX(sim_elapsed_seconds) FROM `tab{workflow.WF_DT}` WHERE session=%s",
                           session)[0][0]
    t0 = int(math.ceil(max(float(last_m.sim_elapsed_seconds) if last_m else 0.0, float(last_w or 0.0),
                           float(cfg["inputs"]["t0"]))))
    prev = _plan(cfg)
    applied = _applied(session)
    eps = list(cfg.get("epochs") or [])
    n = (eps[-1]["n"] if eps else 0) + 1
    # the Job Card pause / resume that the machine hook writes for a person's machine event is part of that event
    rec = [{"event_id": e.event_id, "kind": e.kind, "what": _what(e), "workstation": e.workstation,
            "work_order": e.work_order, "source": e.source, "by_user": e.by_user, "recorded_at": str(e.recorded_at),
            "sim_seconds": float(e.sim_elapsed_seconds or 0), "epoch": n}
           for e in foreign if not (e.kind == "workflow" and e.step in wr.HOOK_STEPS)]
    seen = dict(cfg.get("seen") or {})
    for e in foreign:
        seen[e.kind] = max(int(seen.get(e.kind) or 0), int(e.seq))
    absorbed = (list(cfg.get("absorbed") or []) + rec)[-ABSORBED_KEEP:]
    try:
        state = _build_state(session, cfg, t0, prev, applied, n)
        p = gr.replan(state, cfg["seed"], cfg["params"])
    except (gr.GeneratorError, Exception) as e:            # nothing applied; the reason is shown
        frappe.db.rollback()
        msg = workflow._clean(e) or type(e).__name__
        g = _save(session, {"status": ERROR, "seen": seen, "absorbed": absorbed, "failed_at": str(now_datetime()),
                            "last_error": f"could not re-plan after {', '.join(r['what'] for r in rec)}: {msg}"})
        return g, rec
    keys = {s["key"] for s in p["steps"]}
    real = {k for k in applied if not (k.endswith(":machine") or k.endswith(":job"))}
    for e in eps:
        e.pop("state", None)                                # only the latest state is needed to re-plan
    eps.append({"n": n, "t0": t0, "state": state, "plan_hash": gr.plan_hash(p), "applied_before": len(real - keys),
                "steps": len(p["steps"]), "end": p["end"], "held": p.get("held") or [],
                "events": [r["event_id"] for r in rec], "refused": refused, "at": str(now_datetime())})
    g = _save(session, {"epochs": eps, "seen": seen, "absorbed": absorbed, "last_error": None})
    return g, rec


def _apply(session: str, s: dict) -> bool:
    """Apply one planned step through the validated paths. Returns True when it was a duplicate."""
    eid = _event_id(session, s["key"])
    note = f"generator: {gr.label(s)}"
    if s["kind"] == "wf":
        r = workflow.step(session, s["wo"], s["step"], operation=s.get("idx"), qty=s.get("qty"),
                          rejected_qty=s.get("rejected"), event_id=eid, source=ms.ENGINE, note=note,
                          at_sim_seconds=s["at"], idle_cause=s.get("idle_cause"))
        if s["step"] == wr.START and r["event"].get("workstation") != s["ws"]:
            raise GeneratorRefused(f"the workflow started operation {s['idx']} on {r['event'].get('workstation')}, "
                                   f"the plan expected {s['ws']}")
        return bool(r.get("duplicate"))
    if s["kind"] == "act":
        r = workflow.machine_action(session, s["wo"], s["idx"], s["action"], cause=s.get("cause"), event_id=eid,
                                    note=note, at_sim_seconds=s["at"])
        return bool(r.get("duplicate"))
    r = machine.transition(session, s["ws"], s["to"], s["cause"], source=ms.ENGINE, event_id=eid,
                           work_order=s["wo"], at_sim_seconds=s["at"], note=note)
    return bool(r.get("duplicate"))
