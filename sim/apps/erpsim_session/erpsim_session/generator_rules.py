"""Time-driven production generator (Phase 10): the pure planner. Standard library only.

Given a session's Work Orders (quantities, operations in sequence, ideal cycle times, candidate workstations), a
start second, a seed and the scenario parameters, `plan()` returns every change the generator will make, each at an
exact simulated second and with a deterministic key:

  ("wf")  workflow steps: load, check_materials, transfer_materials, start_operation, produce, complete_operation,
          manufacture, complete_work_order
  ("act") machine actions on a running operation: breakdown / repair_start / repair_complete, starve /
          material_available, quality_hold / quality_release
  ("mt")  machine transitions: SETUP/changeover -> RUNNING/setup_complete, IDLE/operator_unavailable ->
          RUNNING/operator_returned

Rules:
- Units come from running time only. A unit takes ideal cycle time / speed_factor seconds of RUNNING; unit k of an
  operation is made when the operation's running time reaches k x that (rounded to whole seconds), so a run with
  no losses reads Performance = speed_factor. speed_factor is never above 1 (Performance never above 100 %).
- Stops (breakdowns, operator delays, material shortages, quality holds) arrive during running time with
  exponential gaps (a rate per running hour); their durations, setups and defects come from the parameters. The
  clock of the operation stops while the machine is stopped.
- Randomness is drawn from one random.Random per operation, seeded with "<seed>|<work order>|<operation row>", so
  the same seed, parameters and inputs always give the same plan, whatever order or speed it is applied in.
- Operations of a Work Order run in sequence (equal sequences in parallel); a later operation gets the good units
  of the previous ones. Each machine runs one job at a time. The workstation is chosen with the workflow engine's
  own rule (workflow_rules.pick_workstation) at the simulated start time, so the plan and the engine agree.
- A machine that finishes a job and has no more work in the plan goes to IDLE/no_work (planned, owner decision
  2026-12-03); otherwise IDLE/job_complete.
- Working calendar (2026-12-08, calendar_rules): when the inputs carry a calendar, a machine runs only inside its
  working periods (Workstation Working Hours minus breaks, as mes_oee reads them). An operation starts at a working
  second, and its setup is not split by a break. When running time reaches the end of a period the machine goes
  IDLE/scheduled_break (planned; the workflow hook pauses the Job Card) and RUNNING/production_start at the next
  period. Stops keep their wall-clock length and may run into a break. Without a calendar the plan is exactly the
  continuous one (same plan hash).
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import random
from typing import Any

from erpsim_session import calendar_rules as cr
from erpsim_session import workflow_rules as wr

# --------------------------------------------------------------------------------------------------
# Parameters and presets
# --------------------------------------------------------------------------------------------------
# A duration is minutes: a number (fixed), [lo, hi] (uniform), or {"dist": "uniform"|"triangular"|"exponential"|
# "fixed", ...} with lo / hi / mode / mean / value.
STOP_KINDS = ("minor_breakdown", "major_breakdown", "operator_delay", "material_shortage", "quality_hold")

DEFAULTS: dict[str, Any] = {
    "speed_factor": 0.9,            # actual speed / ideal speed, 0 < s <= 1
    "units_per_produce": 1,         # units per produce step (one Job Card time log each)
    "defect_rate": 0.0,             # probability that a unit is rejected
    "setup": {"probability": 0.0, "minutes": [10, 20], "cause": "changeover"},
    "minor_breakdown": {"per_hour": 0.0, "wait_minutes": [1, 4], "repair_minutes": [3, 8]},
    "major_breakdown": {"per_hour": 0.0, "wait_minutes": [10, 25], "repair_minutes": [20, 60]},
    "operator_delay": {"per_hour": 0.0, "minutes": [3, 10]},
    "material_shortage": {"per_hour": 0.0, "minutes": [10, 30]},
    "quality_hold": {"per_hour": 0.0, "minutes": [10, 25]},
}

PRESETS: dict[str, dict[str, Any]] = {
    "steady": {
        "description": "No losses at all, 90 % speed: Performance must read 90 % and Availability 100 % while "
                       "running. The acceptance check for 'units follow running time'.",
        "params": {"speed_factor": 0.9},
    },
    "good_day": {
        "description": "A normal day: setups within the 30 min allowance, a rare minor stop, 1 % defects, 95 % speed.",
        "params": {"speed_factor": 0.95, "defect_rate": 0.01,
                   "setup": {"probability": 1.0, "minutes": [10, 25]},
                   "minor_breakdown": {"per_hour": 0.15},
                   "operator_delay": {"per_hour": 0.1, "minutes": [2, 6]}},
    },
    "breakdown_prone": {
        "description": "An unreliable machine park: frequent minor stops and a major breakdown now and then, 85 % speed.",
        "params": {"speed_factor": 0.85, "defect_rate": 0.02,
                   "setup": {"probability": 1.0, "minutes": [15, 35]},
                   "minor_breakdown": {"per_hour": 1.0},
                   "major_breakdown": {"per_hour": 0.25},
                   "operator_delay": {"per_hour": 0.2}},
    },
    "material_starved": {
        "description": "Material does not arrive on time: frequent shortages on the line, 90 % speed.",
        "params": {"speed_factor": 0.9, "defect_rate": 0.01,
                   "setup": {"probability": 1.0, "minutes": [10, 25]},
                   "material_shortage": {"per_hour": 0.8, "minutes": [10, 40]},
                   "operator_delay": {"per_hour": 0.1}},
    },
    "quality_problem": {
        "description": "A process out of control: 12 % defects and quality holds, 90 % speed.",
        "params": {"speed_factor": 0.9, "defect_rate": 0.12,
                   "setup": {"probability": 1.0, "minutes": [10, 25]},
                   "quality_hold": {"per_hour": 0.6, "minutes": [10, 30]},
                   "minor_breakdown": {"per_hour": 0.1}},
    },
}
DEFAULT_PRESET = "good_day"
DEFAULT_SEED = 1          # the seed used when none is given (console, CLI, API): good_day seed 1 is the standing default
MAX_STEPS = 20000


class GeneratorError(ValueError):
    """Bad parameters or inputs for the generator."""


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def _check_duration(v, name: str) -> None:
    try:
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            ok = v >= 0
        elif isinstance(v, (list, tuple)) and len(v) == 2:
            ok = 0 <= float(v[0]) <= float(v[1])
        elif isinstance(v, dict):
            d = v.get("dist", "uniform")
            if d == "fixed":
                ok = float(v["value"]) >= 0
            elif d == "uniform":
                ok = 0 <= float(v["lo"]) <= float(v["hi"])
            elif d == "triangular":
                ok = 0 <= float(v["lo"]) <= float(v["mode"]) <= float(v["hi"])
            elif d == "exponential":
                ok = float(v["mean"]) > 0
            else:
                ok = False
        else:
            ok = False
    except (KeyError, TypeError, ValueError):
        ok = False
    if not ok:
        raise GeneratorError(f"{name}: {v!r} is not a duration in minutes (a number, [lo, hi], or "
                             "{'dist': uniform|triangular|exponential|fixed, ...})")


def resolve_params(preset: str | None = None, overrides: dict | str | None = None) -> dict:
    """The preset's parameters over the defaults, then the overrides; validated."""
    name = (preset or DEFAULT_PRESET).strip()
    if name not in PRESETS:
        raise GeneratorError(f"unknown preset {name!r}; expected one of {', '.join(PRESETS)}")
    if isinstance(overrides, str):
        try:
            overrides = json.loads(overrides) if overrides.strip() else {}
        except ValueError as e:
            raise GeneratorError(f"overrides are not valid JSON: {e}") from None
    if overrides is not None and not isinstance(overrides, dict):
        raise GeneratorError("overrides must be a JSON object")
    unknown = sorted(set(overrides or {}) - set(DEFAULTS))
    if unknown:
        raise GeneratorError(f"unknown parameter(s) {', '.join(unknown)}; expected {', '.join(DEFAULTS)}")
    p = _merge(_merge(DEFAULTS, PRESETS[name]["params"]), overrides or {})
    try:
        s = float(p["speed_factor"])
    except (TypeError, ValueError):
        raise GeneratorError("speed_factor must be a number") from None
    if not (0.05 <= s <= 1.0):
        raise GeneratorError(f"speed_factor {s:g} must be between 0.05 and 1 (above 1 would read Performance over "
                             "100 %)")
    if not (0.0 <= float(p["defect_rate"]) < 1.0):
        raise GeneratorError("defect_rate must be at least 0 and below 1")
    if int(p["units_per_produce"]) < 1:
        raise GeneratorError("units_per_produce must be 1 or more")
    if not (0.0 <= float(p["setup"]["probability"]) <= 1.0):
        raise GeneratorError("setup.probability must be between 0 and 1")
    if p["setup"].get("cause") not in ("changeover", "tooling_change", "first_article_check"):
        raise GeneratorError("setup.cause must be changeover, tooling_change or first_article_check")
    _check_duration(p["setup"]["minutes"], "setup.minutes")
    for k in STOP_KINDS:
        if float(p[k]["per_hour"]) < 0 or float(p[k]["per_hour"]) > 60:
            raise GeneratorError(f"{k}.per_hour must be between 0 and 60")
        for dk in ("minutes", "wait_minutes", "repair_minutes"):
            if dk in p[k]:
                _check_duration(p[k][dk], f"{k}.{dk}")
    return p


def params_hash(params: dict) -> str:
    return hashlib.sha256(json.dumps(params, sort_keys=True).encode()).hexdigest()[:16]


def presets() -> dict:
    return {"default": DEFAULT_PRESET, "default_seed": DEFAULT_SEED, "defaults": copy.deepcopy(DEFAULTS),
            "presets": {k: {"description": v["description"], "params": resolve_params(k)} for k, v in PRESETS.items()}}


# --------------------------------------------------------------------------------------------------
# Random draws
# --------------------------------------------------------------------------------------------------
def draw_minutes(rng: random.Random, v) -> float:
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, (list, tuple)):
        return rng.uniform(float(v[0]), float(v[1]))
    d = v.get("dist", "uniform")
    if d == "fixed":
        return float(v["value"])
    if d == "uniform":
        return rng.uniform(float(v["lo"]), float(v["hi"]))
    if d == "triangular":
        return rng.triangular(float(v["lo"]), float(v["hi"]), float(v["mode"]))
    return rng.expovariate(1.0 / float(v["mean"]))


def _secs(rng: random.Random, v) -> int:
    """A duration drawn in minutes, as whole seconds, at least 1."""
    return max(int(round(draw_minutes(rng, v) * 60)), 1)


def _gap(rng: random.Random, per_hour: float) -> float:
    """Running seconds until the next stop of a kind (exponential), inf when the rate is 0."""
    return rng.expovariate(per_hour / 3600.0) if per_hour > 0 else math.inf


# --------------------------------------------------------------------------------------------------
# One operation on one machine
# --------------------------------------------------------------------------------------------------
def _operation(steps: list, **kw) -> tuple[int, int, dict]:
    try:
        return _operation_steps(steps, **kw)
    except cr.CalendarError as e:
        raise GeneratorError(f"{kw.get('wo')} operation {kw.get('idx')} on {kw.get('ws')}: {e}") from None


def _operation_steps(steps: list, *, wo: str, idx: int, ws: str, start: int, n_in: int, ict: float, params: dict,
                     seed, epoch: int = 0, resume: dict | None = None,
                     cal: "cr.WorkCalendar | None" = None) -> tuple[int, int, dict]:
    """Append the steps of one operation, from its start at `start` (whole seconds). Returns (end, good, counts).

    Phase 12, re-planning after a manual intervention (epoch > 0): keys get the prefix "e<epoch>:" and the random draws
    their own streams ("<seed>|e<epoch>|..."), so epoch 0 is exactly the Phase 10 plan. `resume` continues an operation
    that is already running: {"done": units it already processed, "good": its good units, "run_s": its running seconds
    so far}; then there is no start_operation step and no setup, and `n_in` is the number of units still to make."""
    tag = f"{seed}|{wo}|{idx}" if not epoch else f"{seed}|e{epoch}|{wo}|{idx}"
    kp = "" if not epoch else f"e{epoch}:"
    rng = random.Random(tag)
    cycle = ict / float(params["speed_factor"])
    per = int(params["units_per_produce"])
    counts = {k: 0 for k in ("setups", "units", "rejected", *STOP_KINDS)}
    nprod = 0
    n_act: dict[str, int] = {}
    n_mt: dict[str, int] = {}

    def add(kind: str, at: float, **kw):
        steps.append({"kind": kind, "at": int(round(at)), "wo": wo, "idx": idx, "ws": ws, **kw})

    def act(action: str, at: float, cause: str | None = None):
        n_act[action] = n_act.get(action, 0) + 1
        add("act", at, action=action, cause=cause, key=f"{kp}{wo}:op{idx}:{action}:{n_act[action]}")

    def mt(to: str, cause: str, at: float):
        k = f"{to}-{cause}"
        n_mt[k] = n_mt.get(k, 0) + 1
        add("mt", at, to=to, cause=cause, key=f"{kp}{wo}:op{idx}:{to}:{cause}:{n_mt[k]}")

    wall = float(start)
    done0, good0, run0 = 0, 0, 0.0
    if resume is None:
        sp = params["setup"]
        d = None
        if float(sp["probability"]) > 0 and rng.random() < float(sp["probability"]):
            d = _secs(rng, sp["minutes"])
        if cal is not None:                  # start at a working second, with the setup inside one working period
            start = int(math.ceil(cal.start_for(start, d or 0)))
            wall = float(start)
        add("wf", start, step=wr.START, key=f"{kp}{wo}:{wr.START}:op{idx}")
        if d is not None:
            mt("SETUP", sp["cause"], wall)
            wall += d
            mt("RUNNING", "setup_complete", wall)
            counts["setups"] += 1
    else:
        done0, good0, run0 = int(resume.get("done") or 0), int(resume.get("good") or 0), float(resume.get("run_s") or 0)
    wall = float(int(round(wall)))
    # defects are drawn up front, so the stop draws do not shift them
    rejects = [rng.random() < float(params["defect_rate"]) for _ in range(n_in)]
    if rejects and all(rejects) and good0 == 0:   # an operation needs at least one good unit to complete
        rejects[-1] = False
    stop_rng = {k: random.Random(f"{tag}|{k}") for k in STOP_KINDS}
    nxt = {k: run0 + _gap(stop_rng[k], float(params[k]["per_hour"])) for k in STOP_KINDS}
    run = run0                           # running seconds of this operation
    base = wall                          # wall second where running time `base_run` was reached
    base_run = run0

    def gap(a: float, b: float):         # leave working time: pause at a, run again at b
        mt("IDLE", cr.SCHEDULED_BREAK, a)
        mt("RUNNING", "production_start", b)

    def to_wall(run_target: float) -> float:
        """Wall second at which the operation's running time reaches run_target."""
        nonlocal base, base_run
        if cal is None:                  # continuous: exactly the Phase 10 arithmetic
            return base + (run_target - base_run)
        base = cal.advance(base, run_target - base_run, gap)
        base_run = run_target
        return base
    def fit_unit():
        """2026-12-08: a unit is not started when it cannot finish before the next break or shift end (with no
        stop); the machine stands IDLE/unit_wont_fit until the next working period where it fits."""
        nonlocal base, base_run
        w = to_wall(run)
        nw = cal.start_for(w, cycle)
        if nw > w + 1e-6:
            mt("IDLE", cr.UNIT_WONT_FIT if cal.is_working(w) else cr.SCHEDULED_BREAK, w)
            mt("RUNNING", "production_start", nw)
            base, base_run = float(nw), run
    made = good_batch = rej_batch = 0
    good_total = 0
    in_unit = run > done0 * cycle + 1e-6          # resumed part way through a unit
    while made < n_in:
        if cal is not None and not in_unit:
            fit_unit()
        in_unit = True
        unit_at_run = max((done0 + made + 1) * cycle, run)
        k_stop = min(STOP_KINDS, key=lambda k: (nxt[k], STOP_KINDS.index(k)))
        if nxt[k_stop] < unit_at_run:
            run = nxt[k_stop]
            t = int(round(to_wall(run)))
            sp_k = params[k_stop]
            dur_rng = stop_rng[k_stop]
            if k_stop in ("minor_breakdown", "major_breakdown"):
                wait, rep = _secs(dur_rng, sp_k["wait_minutes"]), _secs(dur_rng, sp_k["repair_minutes"])
                act("breakdown", t, k_stop)
                act("repair_start", t + wait)
                act("repair_complete", t + wait + rep)
                t_back = t + wait + rep
            elif k_stop == "operator_delay":
                d = _secs(dur_rng, sp_k["minutes"])
                mt("IDLE", "operator_unavailable", t)
                mt("RUNNING", "operator_returned", t + d)
                t_back = t + d
            elif k_stop == "material_shortage":
                d = _secs(dur_rng, sp_k["minutes"])
                act("starve", t)
                act("material_available", t + d)
                t_back = t + d
            else:
                d = _secs(dur_rng, sp_k["minutes"])
                act("quality_hold", t)
                act("quality_release", t + d)
                t_back = t + d
            counts[k_stop] += 1
            base, base_run = float(t_back), run
            nxt[k_stop] = run + _gap(dur_rng, float(sp_k["per_hour"]))
            continue
        run = unit_at_run
        made += 1
        in_unit = False
        if rejects[made - 1]:
            rej_batch += 1
        else:
            good_batch += 1
        if (good_batch + rej_batch) >= per or made == n_in:
            t = int(round(to_wall(run)))
            nprod += 1
            add("wf", t, step=wr.PRODUCE, qty=good_batch, rejected=rej_batch, n=nprod,
                key=f"{kp}{wo}:{wr.PRODUCE}:op{idx}:{nprod}")
            good_total += good_batch
            counts["units"] += good_batch + rej_batch
            counts["rejected"] += rej_batch
            good_batch = rej_batch = 0
    end = int(round(to_wall(run)))
    add("wf", end, step=wr.COMPLETE_OP, key=f"{kp}{wo}:{wr.COMPLETE_OP}:op{idx}", idle_cause="job_complete")
    return end, good_total, counts


# --------------------------------------------------------------------------------------------------
# The whole session
# --------------------------------------------------------------------------------------------------
def plan(inputs: dict, seed, params: dict) -> dict:
    """Every change of the run, in the order it is applied. inputs:
      t0           the simulated second the generator starts at (whole seconds)
      work_orders  [{name, qty, operations: [{idx, operation, sequence, ict, candidates, preferred}]}] in session order
    Returns {steps, end, summary, ops}. Each step: kind, at, key, wo, idx, ws and its own fields."""
    t0 = int(math.ceil(float(inputs["t0"])))
    wos = inputs["work_orders"]
    if not wos:
        raise GeneratorError("the session has no Work Orders")
    cals = _calendars(inputs.get("calendar"))
    steps: list[dict] = []
    for w in wos:
        for st in (wr.LOAD, wr.CHECK, wr.TRANSFER):
            steps.append({"kind": "wf", "at": t0, "wo": w["name"], "idx": None, "ws": None, "step": st,
                          "key": f"{w['name']}:{st}" + (":1" if st == wr.CHECK else "")})
        for op in w["operations"]:
            if not op.get("candidates"):
                raise GeneratorError(f"{w['name']} operation {op['idx']} ({op.get('operation')}) has no workstation "
                                     "in the session")
            if not op.get("ict") or float(op["ict"]) <= 0:
                raise GeneratorError(f"{w['name']} operation {op['idx']} ({op.get('operation')}) has no ideal cycle "
                                     "time (Job Card time_required / for_quantity, or the routing time)")
        if int(round(float(w["qty"]))) != float(w["qty"]) or float(w["qty"]) < 1:
            raise GeneratorError(f"{w['name']}: the generator makes whole units; qty {w['qty']} is not a whole number")
    free_at: dict[str, int] = {}
    ops_out: list[dict] = []
    summary = {k: 0 for k in ("setups", "units", "rejected", *STOP_KINDS)}
    # per Work Order: sequence groups in order; the next group is ready when the current one is done
    groups = {}
    for wi, w in enumerate(wos):
        seqs = sorted({int(o["sequence"]) for o in w["operations"]})
        groups[w["name"]] = {"wi": wi, "seqs": seqs, "pos": 0, "good": {}, "done_at": {}, "w": w}
    pending: list[tuple] = []           # (ready, wi, sequence, idx, op)

    def release(name: str, ready: int):
        g = groups[name]
        seq = g["seqs"][g["pos"]]
        prev = [i for i, s in ((o["idx"], int(o["sequence"])) for o in g["w"]["operations"]) if s < seq]
        n_in = int(round(float(g["w"]["qty"]))) if not prev else min(g["good"][i] for i in prev)
        for o in g["w"]["operations"]:
            if int(o["sequence"]) == seq:
                pending.append((ready, g["wi"], seq, int(o["idx"]), o, n_in))

    for w in wos:
        release(w["name"], t0)
    while pending:
        def earliest(p):
            return max(p[0], min(free_at.get(c, t0) for c in p[4]["candidates"]))
        pending.sort(key=lambda p: (earliest(p), p[1], p[2], p[3]))
        ready, wi, seq, idx, op, n_in = pending.pop(0)
        t = earliest((ready, wi, seq, idx, op))
        w = wos[wi]
        idle = [c for c in op["candidates"] if free_at.get(c, t0) <= t]
        ws = wr.pick_workstation(op.get("preferred"), op["candidates"], idle=idle)
        if n_in < 1:
            raise GeneratorError(f"{w['name']} operation {idx}: no good units reach it")
        end, good, counts = _operation(steps, wo=w["name"], idx=idx, ws=ws, start=t, n_in=n_in,
                                       ict=float(op["ict"]), params=params, seed=seed, cal=cals.get(ws))
        free_at[ws] = end
        for k, v in counts.items():
            summary[k] += v
        ops_out.append({"work_order": w["name"], "idx": idx, "operation": op.get("operation"), "workstation": ws,
                        "start": t, "end": end, "input": n_in, "good": good, "ict": float(op["ict"]), **counts})
        g = groups[w["name"]]
        g["good"][idx], g["done_at"][idx] = good, end
        cur = [int(o["idx"]) for o in w["operations"] if int(o["sequence"]) == g["seqs"][g["pos"]]]
        if all(i in g["done_at"] for i in cur):
            done = max(g["done_at"][i] for i in cur)
            g["pos"] += 1
            if g["pos"] < len(g["seqs"]):
                release(w["name"], done)
            else:
                steps.append({"kind": "wf", "at": done, "wo": w["name"], "idx": None, "ws": None,
                              "step": wr.MANUFACTURE, "key": f"{w['name']}:{wr.MANUFACTURE}"})
                steps.append({"kind": "wf", "at": done, "wo": w["name"], "idx": None, "ws": None,
                              "step": wr.COMPLETE_WO, "key": f"{w['name']}:{wr.COMPLETE_WO}"})
        if len(steps) > MAX_STEPS:
            raise GeneratorError(f"the plan has more than {MAX_STEPS} steps; lower the rates or the quantities")
    # a machine with no later start goes to IDLE/no_work when it completes (planned stop)
    starts: dict[str, list[int]] = {}
    for s in steps:
        if s["kind"] == "wf" and s["step"] == wr.START:
            starts.setdefault(s["ws"], []).append(s["at"])
    for s in steps:
        if s["kind"] == "wf" and s["step"] == wr.COMPLETE_OP:
            later = [a for a in starts.get(s["ws"], []) if a >= s["at"] and a != _start_of(steps, s)]
            s["idle_cause"] = "job_complete" if later else "no_work"
    order = sorted(range(len(steps)), key=lambda i: (steps[i]["at"], i))      # stable: same second keeps order
    steps = [steps[i] for i in order]
    for i, s in enumerate(steps):
        s["n"] = s.get("n")
        s["seq"] = i + 1
    end = max(s["at"] for s in steps)
    summary.update(steps=len(steps), end=end, start=t0, duration=end - t0, work_orders=len(wos),
                   operations=len(ops_out))
    return {"steps": steps, "end": end, "start": t0, "summary": summary, "ops": ops_out}


# --------------------------------------------------------------------------------------------------
# Phase 12: re-planning from the current state after a manual intervention
# --------------------------------------------------------------------------------------------------
BACK_TO_RUNNING_ACTIONS = frozenset({"repair_complete", "material_available", "quality_release", "unblock"})


def ends_stop(s: dict) -> bool:
    """True for a planned step that brings its machine back to RUNNING (the end of a stop the generator made)."""
    return (s["kind"] == "act" and s.get("action") in BACK_TO_RUNNING_ACTIONS) or \
        (s["kind"] == "mt" and s.get("to") == "RUNNING")


def carry_steps(prev_steps: list[dict], applied: set[str], wo: str, idx: int) -> list[dict]:
    """The rest of a stop the generator started on operation (wo, idx): its next unapplied steps from the previous
    plan, in order, up to and including the one that brings the machine back to RUNNING. Empty when the operation's
    next unapplied step does not continue a stop (a produce, or the start of another stop)."""
    out = []
    for s in prev_steps:
        if s["key"] in applied or s.get("wo") != wo or s.get("idx") != idx:
            continue
        if not (ends_stop(s) or (s["kind"] == "act" and s.get("action") == "repair_start")):
            return []
        out.append(dict(s))
        if ends_stop(s):
            return out
    return []


def replan(state: dict, seed, params: dict) -> dict:
    """The plan of the rest of a run from the session's current state (Phase 12). A manual intervention during a
    generated run (a breakdown, defect, shortage, paused workstation, an operation completed by hand ...) makes the
    generator re-plan from what the session now holds instead of stopping with an error.

    state:
      t0         the simulated second to plan from (not before the session's last event), epoch (1, 2, ...)
      work_orders [{name, qty, loaded, material_check, transferred, manufactured, completed,
                    operations: [{idx, operation, sequence, ict, candidates, preferred,
                                  status (PENDING|RUNNING|PAUSED|DONE), ws, good, rejected, input, run_s,
                                  hold (why a person must act first, or None), carry (steps that end a stop the
                                  generator started, with their old keys)}]}]
      unavailable {workstation: why} machines without a job that are not IDLE (a person stopped them)

    Rules: an operation that a person stopped waits ("held") until a person brings its machine back to RUNNING; the
    next intervention re-plans again. A running operation continues on its machine with the units it still has to
    make, from its running time so far (so Performance stays at the speed factor). A stop the generator started ends
    as planned (carried steps keep their keys). Everything else is planned as in plan(), with the epoch's own random
    streams and keys "e<epoch>:...". Returns plan()'s shape plus held and epoch."""
    t0 = int(math.ceil(float(state["t0"])))
    n = int(state["epoch"])
    if n < 1:
        raise GeneratorError("a re-plan has epoch 1 or more")
    kp = f"e{n}:"
    wos = state["work_orders"]
    cals = _calendars(state.get("calendar"))
    INF = math.inf
    steps: list[dict] = []
    held: list[dict] = []
    free_at: dict[str, float] = {ws: INF for ws in (state.get("unavailable") or {})}
    ops_out: list[dict] = []
    summary = {k: 0 for k in ("setups", "units", "rejected", *STOP_KINDS)}
    groups: dict[str, dict] = {}
    pending: list[tuple] = []

    def wo_step(name: str, step: str, at: int, suffix: str = ""):
        steps.append({"kind": "wf", "at": at, "wo": name, "idx": None, "ws": None, "step": step,
                      "key": f"{kp}{name}:{step}{suffix}"})

    def finish_wo(g: dict, at: int):
        w = g["w"]
        if not w.get("manufactured"):
            wo_step(w["name"], wr.MANUFACTURE, at)
        wo_step(w["name"], wr.COMPLETE_WO, at)

    def release(g: dict, ready: float):
        seq = g["seqs"][g["pos"]]
        prev = [int(o["idx"]) for o in g["w"]["operations"] if int(o["sequence"]) < seq]
        n_in = int(round(float(g["w"]["qty"]))) if not prev else min(int(g["good"][i]) for i in prev)
        for o in g["w"]["operations"]:
            if int(o["sequence"]) == seq and int(o["idx"]) not in g["done_at"] and int(o["idx"]) not in g["busy"]:
                pending.append((ready, g["wi"], seq, int(o["idx"]), o, n_in))

    def advance(g: dict):
        """Release the next sequence group when the current one is done (or finish the Work Order)."""
        while not g["blocked"]:
            seq = g["seqs"][g["pos"]]
            cur = [int(o["idx"]) for o in g["w"]["operations"] if int(o["sequence"]) == seq]
            if not all(i in g["done_at"] for i in cur):
                return
            done = int(max([g["done_at"][i] for i in cur] + [t0]))
            g["pos"] += 1
            if g["pos"] >= len(g["seqs"]):
                finish_wo(g, done)
                return
            release(g, done)
            return

    def record(w, o, ws, start, end, n_in, good, counts):
        for k, v in counts.items():
            summary[k] += v
        ops_out.append({"work_order": w["name"], "idx": int(o["idx"]), "operation": o.get("operation"),
                        "workstation": ws, "start": start, "end": end, "input": n_in, "good": good,
                        "ict": float(o["ict"]), **counts})

    for wi, w in enumerate(wos):
        if w.get("completed"):
            continue
        name = w["name"]
        if not w.get("loaded"):
            wo_step(name, wr.LOAD, t0)
            wo_step(name, wr.CHECK, t0, ":1")
            wo_step(name, wr.TRANSFER, t0)
        elif not w.get("transferred"):
            if w.get("material_check") != "ok":
                wo_step(name, wr.CHECK, t0, ":1")
            wo_step(name, wr.TRANSFER, t0)
        seqs = sorted({int(o["sequence"]) for o in w["operations"]})
        g = {"wi": wi, "seqs": seqs, "pos": 0, "good": {}, "done_at": {}, "busy": set(), "blocked": False, "w": w}
        groups[name] = g
        for o in w["operations"]:
            idx, st = int(o["idx"]), o.get("status") or wr.PENDING
            if st == wr.DONE:
                g["good"][idx], g["done_at"][idx] = int(round(float(o.get("good") or 0))), t0
            elif st in (wr.RUNNING, wr.PAUSED):
                g["busy"].add(idx)
                ws = o.get("ws")
                carry = [dict(c) for c in o.get("carry") or []]
                if st == wr.PAUSED and not carry and not o.get("hold"):
                    o = dict(o, hold="its machine is stopped and the plan has nothing that restarts it")
                if o.get("hold"):
                    held.append({"work_order": name, "idx": idx, "operation": o.get("operation"), "workstation": ws,
                                 "reason": o["hold"]})
                    free_at[ws] = INF
                    g["blocked"] = True
                    continue
                t = t0
                for c in carry:
                    c["at"] = max(int(c["at"]), t)
                    t = c["at"]
                    steps.append(c)
                good0, rej0 = int(round(float(o.get("good") or 0))), int(round(float(o.get("rejected") or 0)))
                n_in = int(round(float(o.get("input") or 0)))
                left = max(n_in - good0 - rej0, 0)
                if left == 0 and good0 == 0:
                    raise GeneratorError(f"{name} operation {idx}: every unit is rejected; it cannot be completed")
                end, good, counts = _operation(steps, wo=name, idx=idx, ws=ws, start=t, n_in=left,
                                               ict=float(o["ict"]), params=params, seed=seed, epoch=n,
                                               resume={"done": good0 + rej0, "good": good0,
                                                       "run_s": float(o.get("run_s") or 0)}, cal=cals.get(ws))
                free_at[ws] = end
                g["good"][idx], g["done_at"][idx] = good0 + good, end
                record(w, o, ws, t, end, left, good, counts)
        if g["blocked"]:
            continue
        ready = t0
        while g["pos"] < len(seqs):
            cur = [int(o["idx"]) for o in w["operations"] if int(o["sequence"]) == seqs[g["pos"]]]
            if not all(i in g["done_at"] for i in cur):
                break
            ready = int(max([ready] + [g["done_at"][i] for i in cur]))
            g["pos"] += 1
        if g["pos"] >= len(seqs):
            finish_wo(g, ready)
            continue
        release(g, ready)

    def earliest(p):
        return max(p[0], min(free_at.get(c, t0) for c in p[4]["candidates"]))

    while pending:
        pending.sort(key=lambda p: (earliest(p), p[1], p[2], p[3]))
        item = pending.pop(0)
        ready, wi, seq, idx, op, n_in = item
        w = wos[wi]
        g = groups[w["name"]]
        if g["blocked"]:
            continue
        t = earliest(item)
        if t == INF:
            held.append({"work_order": w["name"], "idx": idx, "operation": op.get("operation"), "workstation": None,
                         "reason": "no machine for it is available: " + ", ".join(
                             f"{c} ({(state.get('unavailable') or {}).get(c) or 'held'})" for c in op["candidates"])})
            g["blocked"] = True
            continue
        t = int(t)
        idle = [c for c in op["candidates"] if free_at.get(c, t0) <= t]
        ws = wr.pick_workstation(op.get("preferred"), op["candidates"], idle=idle)
        if n_in < 1:
            raise GeneratorError(f"{w['name']} operation {idx}: no good units reach it")
        end, good, counts = _operation(steps, wo=w["name"], idx=idx, ws=ws, start=t, n_in=n_in,
                                       ict=float(op["ict"]), params=params, seed=seed, epoch=n, cal=cals.get(ws))
        free_at[ws] = end
        record(w, op, ws, t, end, n_in, good, counts)
        g["good"][idx], g["done_at"][idx] = good, end
        advance(g)
        if len(steps) > MAX_STEPS:
            raise GeneratorError(f"the plan has more than {MAX_STEPS} steps; lower the rates or the quantities")
    starts: dict[str, list[int]] = {}
    for s in steps:
        if s["kind"] == "wf" and s["step"] == wr.START:
            starts.setdefault(s["ws"], []).append(s["at"])
    for s in steps:
        if s["kind"] == "wf" and s["step"] == wr.COMPLETE_OP:
            later = [a for a in starts.get(s["ws"], []) if a >= s["at"] and a != _start_of(steps, s)]
            s["idle_cause"] = "job_complete" if later else "no_work"
    order = sorted(range(len(steps)), key=lambda i: (steps[i]["at"], i))
    steps = [steps[i] for i in order]
    for i, s in enumerate(steps):
        s["n"] = s.get("n")
        s["seq"] = i + 1
    end = max([s["at"] for s in steps] + [t0])
    summary.update(steps=len(steps), end=end, start=t0, duration=end - t0, work_orders=len(wos),
                   operations=len(ops_out), held=len(held))
    return {"steps": steps, "end": end, "start": t0, "summary": summary, "ops": ops_out, "held": held, "epoch": n}


def _calendars(cal: dict | None) -> dict:
    try:
        return cr.from_json(cal)
    except cr.CalendarError as e:
        raise GeneratorError(str(e)) from None


def _start_of(steps: list[dict], complete: dict) -> int | None:
    for s in steps:
        if s["kind"] == "wf" and s["step"] == wr.START and s["wo"] == complete["wo"] and s["idx"] == complete["idx"]:
            return s["at"]
    return None


def plan_hash(p: dict) -> str:
    """A fingerprint of the plan (keys, times, quantities): two runs with the same seed must have the same one."""
    rows = [(s["key"], s["at"], s.get("qty"), s.get("rejected"), s.get("ws"), s.get("cause"), s.get("idle_cause"))
            for s in p["steps"]]
    return hashlib.sha256(json.dumps(rows).encode()).hexdigest()[:16]


def due(p: dict, applied: set[str], now_s: float, *, limit: int = 20, margin: float = 0.5) -> list[dict]:
    """The next steps to apply: in plan order, not yet applied, at or before now - margin; at most `limit`. Stops
    at the first step that is not due yet (steps are applied strictly in order)."""
    out = []
    for s in p["steps"]:
        if s["key"] in applied:
            continue
        if s["at"] > now_s - margin or len(out) >= limit:
            break
        out.append(s)
    return out


def progress(p: dict, applied: set[str]) -> dict:
    done = sum(1 for s in p["steps"] if s["key"] in applied)
    nxt = next((s for s in p["steps"] if s["key"] not in applied), None)
    return {"applied": done, "total": len(p["steps"]), "finished": nxt is None,
            "next": None if nxt is None else {"at": nxt["at"], "label": label(nxt)}}


def label(s: dict) -> str:
    if s["kind"] == "wf":
        q = f" {s.get('qty', 0):g}+{s.get('rejected', 0):g}r" if s["step"] == wr.PRODUCE else ""
        op = f" op{s['idx']}" if s.get("idx") else ""
        return f"{s['wo']} {s['step']}{op}{q}"
    if s["kind"] == "act":
        return f"{s['wo']} op{s['idx']} {s['action']}" + (f" ({s['cause']})" if s.get("cause") else "")
    return f"{s['ws']} -> {s['to']}/{s['cause']}"
