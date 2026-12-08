"""Unit tests for Phase 10: the time-driven production generator's pure planner (generator_rules) and the produce
speed guard (workflow_rules.running_seconds / units_time_allows / check_speed). No Frappe needed.

    python -m unittest discover -s sim/apps/erpsim_session/erpsim_session/tests -t sim/apps/erpsim_session -v
"""
import unittest

from erpsim_session import generator_rules as gr
from erpsim_session import machine_state as ms
from erpsim_session import workflow_rules as wr

T0 = 60


def wo(name="WO-1", qty=5, icts=(840, 240, 180), cands=None, preferred=None):
    cands = cands or [[f"M{i + 1}"] for i in range(len(icts))]
    return {"name": name, "qty": qty, "operations": [
        {"idx": i + 1, "operation": f"Op {i + 1}", "sequence": i + 1, "ict": c, "candidates": cands[i],
         "preferred": (preferred or [None] * len(icts))[i]} for i, c in enumerate(icts)]}


def inputs(*wos):
    return {"t0": T0, "work_orders": list(wos) or [wo()]}


def steps_of(p, kind=None, **kw):
    return [s for s in p["steps"] if (kind is None or s["kind"] == kind)
            and all(s.get(k) == v for k, v in kw.items())]


def machine_timeline(p, ws):
    """(at, state, cause) of one machine implied by the plan, as the workflow engine would record it."""
    tl = [(0, "IDLE", "session_start")]
    act = {a: v for a, v in wr.MACHINE_ACTIONS.items()}
    for s in p["steps"]:
        if s.get("ws") != ws:
            continue
        if s["kind"] == "wf" and s["step"] == wr.START:
            tl.append((s["at"], "RUNNING", "production_start"))
        elif s["kind"] == "wf" and s["step"] == wr.COMPLETE_OP:
            tl.append((s["at"], "IDLE", s["idle_cause"]))
        elif s["kind"] == "act":
            to, cause = act[s["action"]]
            tl.append((s["at"], to, s.get("cause") or cause))
        elif s["kind"] == "mt":
            tl.append((s["at"], s["to"], s["cause"]))
    return tl


def run_and_units(p, ws):
    tl = machine_timeline(p, ws)
    run = wr.running_seconds([(a, st) for a, st, _ in tl], 0, p["end"])
    units = sum(s["qty"] + s["rejected"] for s in steps_of(p, "wf", step=wr.PRODUCE, ws=ws))
    return run, units


class Params(unittest.TestCase):
    def test_presets_resolve_and_speed_never_above_one(self):
        out = gr.presets()
        self.assertEqual(set(out["presets"]), {"steady", "good_day", "breakdown_prone", "material_starved",
                                               "quality_problem"})
        for name, v in out["presets"].items():
            self.assertLessEqual(v["params"]["speed_factor"], 1.0, name)

    def test_overrides_merge_and_validate(self):
        p = gr.resolve_params("steady", {"speed_factor": 0.8, "minor_breakdown": {"per_hour": 2}})
        self.assertEqual(p["speed_factor"], 0.8)
        self.assertEqual(p["minor_breakdown"]["per_hour"], 2)
        self.assertEqual(p["minor_breakdown"]["wait_minutes"], gr.DEFAULTS["minor_breakdown"]["wait_minutes"])
        self.assertEqual(gr.resolve_params("steady", '{"defect_rate": 0.1}')["defect_rate"], 0.1)
        for bad in ({"speed_factor": 1.2}, {"speed_factor": 0}, {"defect_rate": 1}, {"nope": 1},
                    {"setup": {"minutes": [5, 1]}}, {"quality_hold": {"per_hour": -1}},
                    {"setup": {"cause": "adjustment"}}, {"setup": {"minutes": {"dist": "weird"}}}):
            with self.assertRaises(gr.GeneratorError, msg=bad):
                gr.resolve_params("good_day", bad)
        with self.assertRaises(gr.GeneratorError):
            gr.resolve_params("no_such_preset")
        with self.assertRaises(gr.GeneratorError):
            gr.resolve_params("steady", "{not json")

    def test_duration_forms(self):
        import random
        r = random.Random(1)
        self.assertEqual(gr.draw_minutes(r, 5), 5.0)
        self.assertTrue(2 <= gr.draw_minutes(r, [2, 3]) <= 3)
        self.assertTrue(1 <= gr.draw_minutes(r, {"dist": "triangular", "lo": 1, "mode": 2, "hi": 4}) <= 4)
        self.assertEqual(gr.draw_minutes(r, {"dist": "fixed", "value": 7}), 7.0)
        self.assertGreater(gr.draw_minutes(r, {"dist": "exponential", "mean": 3}), 0)


class SteadyRun(unittest.TestCase):
    """No losses: units follow running time exactly, so Performance = speed factor."""

    def setUp(self):
        self.params = gr.resolve_params("steady", {"speed_factor": 0.8})
        self.p = gr.plan(inputs(), 7, self.params)

    def test_performance_equals_speed_factor(self):
        for op in self.p["ops"]:
            run, units = run_and_units(self.p, op["workstation"])
            perf = units * op["ict"] / run
            self.assertAlmostEqual(perf, 0.8, delta=0.8 * 1.0 / run + 1e-9, msg=op)   # within 1 s of rounding

    def test_unit_k_at_k_cycles(self):
        op1 = self.p["ops"][0]
        prods = steps_of(self.p, "wf", step=wr.PRODUCE, idx=1)
        self.assertEqual(len(prods), 5)
        for k, s in enumerate(prods, start=1):
            self.assertEqual(s["at"], op1["start"] + round(k * 840 / 0.8))
            self.assertEqual((s["qty"], s["rejected"]), (1, 0))

    def test_no_loss_steps_and_sequence(self):
        self.assertFalse(steps_of(self.p, "act"))
        self.assertFalse(steps_of(self.p, "mt"))
        names = [s["step"] for s in self.p["steps"]]
        self.assertEqual(names[:3], [wr.LOAD, wr.CHECK, wr.TRANSFER])
        self.assertEqual(names[-2:], [wr.MANUFACTURE, wr.COMPLETE_WO])
        o = self.p["ops"]
        self.assertEqual(o[0]["start"], T0)
        self.assertEqual(o[1]["start"], o[0]["end"])
        self.assertEqual(o[2]["start"], o[1]["end"])
        self.assertEqual([x["input"] for x in o], [5, 5, 5])

    def test_machines_without_more_work_go_to_no_work(self):
        for s in steps_of(self.p, "wf", step=wr.COMPLETE_OP):
            self.assertEqual(s["idle_cause"], "no_work")
            self.assertIn("no_work", ms.TRANSITIONS[(ms.RUNNING, ms.IDLE)])

    def test_times_monotonic_and_keys_unique(self):
        ats = [s["at"] for s in self.p["steps"]]
        self.assertEqual(ats, sorted(ats))
        keys = [s["key"] for s in self.p["steps"]]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertEqual(self.p["start"], T0)


class LossyRun(unittest.TestCase):
    PARAMS = {"speed_factor": 0.85, "defect_rate": 0.2, "setup": {"probability": 1.0, "minutes": [10, 20]},
              "minor_breakdown": {"per_hour": 2.0}, "major_breakdown": {"per_hour": 1.0},
              "operator_delay": {"per_hour": 1.5}, "material_shortage": {"per_hour": 1.5},
              "quality_hold": {"per_hour": 1.5}}

    def plan(self, seed=3, *wos):
        return gr.plan(inputs(*(wos or [wo(qty=20)])), seed, gr.resolve_params("steady", self.PARAMS))

    def test_repeatable(self):
        a, b = self.plan(11), self.plan(11)
        self.assertEqual(a["steps"], b["steps"])
        self.assertEqual(gr.plan_hash(a), gr.plan_hash(b))
        self.assertNotEqual(gr.plan_hash(a), gr.plan_hash(self.plan(12)))

    def test_every_loss_kind_occurs_and_transitions_are_valid(self):
        p = self.plan(3)
        s = p["summary"]
        for k in ("setups", "rejected", *gr.STOP_KINDS):
            self.assertGreater(s[k], 0, k)
        for op in p["ops"]:
            states = [(st, c) for _, st, c in machine_timeline(p, op["workstation"])]
            for (a, _), (b, cause) in zip(states, states[1:]):
                ms.check_transition(a, b, cause)              # raises on an invalid move

    def test_units_never_faster_than_ideal(self):
        p = self.plan(5)
        for op in p["ops"]:
            run, units = run_and_units(p, op["workstation"])
            self.assertLessEqual(units * op["ict"] / run, 1.0)
            # each produce passes the server's speed guard at the time it is applied
            tl = machine_timeline(p, op["workstation"])
            done = 0
            for st in steps_of(p, "wf", step=wr.PRODUCE, ws=op["workstation"]):
                r = wr.running_seconds([(a, x) for a, x, _ in tl], op["start"], st["at"])
                wr.check_speed(label="t", ws=op["workstation"], qty=st["qty"], rejected=st["rejected"], done=done,
                               run_s=r, ideal_cycle_s=op["ict"])
                done += st["qty"] + st["rejected"]

    def test_quantities_flow_and_each_operation_has_good_units(self):
        p = self.plan(3)
        o = p["ops"]
        for a, b in zip(o, o[1:]):
            self.assertEqual(b["input"], a["good"])
        for op in o:
            self.assertGreaterEqual(op["good"], 1)
            made = sum(s["qty"] + s["rejected"] for s in steps_of(p, "wf", step=wr.PRODUCE, idx=op["idx"]))
            self.assertEqual(made, op["input"])

    def test_all_rejects_forces_one_good(self):
        p = gr.plan(inputs(wo(qty=3)), 1, gr.resolve_params("steady", {"defect_rate": 0.999}))
        for op in p["ops"]:
            self.assertEqual(op["good"], 1)

    def test_units_per_produce_batches(self):
        p = gr.plan(inputs(wo(qty=7)), 1, gr.resolve_params("steady", {"units_per_produce": 3}))
        q = [s["qty"] for s in steps_of(p, "wf", step=wr.PRODUCE, idx=1)]
        self.assertEqual(q, [3, 3, 1])


class Machines(unittest.TestCase):
    def test_two_work_orders_share_a_machine_one_job_at_a_time(self):
        a = wo("WO-A", 2, (600, 300), [["M1"], ["M2"]])
        b = wo("WO-B", 2, (600, 300), [["M1"], ["M2"]])
        p = gr.plan(inputs(a, b), 1, gr.resolve_params("steady"))
        by = {(o["work_order"], o["idx"]): o for o in p["ops"]}
        self.assertEqual(by[("WO-B", 1)]["start"], by[("WO-A", 1)]["end"])
        for ws in ("M1", "M2"):
            jobs = sorted((o["start"], o["end"]) for o in p["ops"] if o["workstation"] == ws)
            for (s1, e1), (s2, _) in zip(jobs, jobs[1:]):
                self.assertGreaterEqual(s2, e1)
        comp = {(s["wo"], s["idx"]): s["idle_cause"] for s in steps_of(p, "wf", step=wr.COMPLETE_OP)}
        self.assertEqual(comp[("WO-A", 1)], "job_complete")     # WO-B still needs M1
        self.assertEqual(comp[("WO-B", 1)], "no_work")

    def test_pick_rule_matches_the_engine(self):
        a = wo("WO-A", 2, (600,), [["M1", "M2"]], preferred=["M2"])
        b = wo("WO-B", 2, (600,), [["M1", "M2"]], preferred=["M2"])
        p = gr.plan(inputs(a, b), 1, gr.resolve_params("steady"))
        ws = {o["work_order"]: o["workstation"] for o in p["ops"]}
        self.assertEqual(ws, {"WO-A": "M2", "WO-B": "M1"})        # preferred if free, else first free by name
        self.assertEqual(p["ops"][0]["start"], p["ops"][1]["start"])

    def test_parallel_operations_with_equal_sequence(self):
        w = wo("WO-P", 4, (300, 300, 120), [["M1"], ["M2"], ["M3"]])
        w["operations"][1]["sequence"] = 1
        w["operations"][2]["sequence"] = 2
        p = gr.plan(inputs(w), 1, gr.resolve_params("steady"))
        o = {x["idx"]: x for x in p["ops"]}
        self.assertEqual(o[1]["start"], o[2]["start"])
        self.assertEqual(o[3]["start"], max(o[1]["end"], o[2]["end"]))

    def test_bad_inputs_refused(self):
        params = gr.resolve_params("steady")
        bad = wo()
        bad["operations"][0]["candidates"] = []
        with self.assertRaises(gr.GeneratorError):
            gr.plan(inputs(bad), 1, params)
        bad = wo()
        bad["operations"][1]["ict"] = 0
        with self.assertRaises(gr.GeneratorError):
            gr.plan(inputs(bad), 1, params)
        with self.assertRaises(gr.GeneratorError):
            gr.plan(inputs(wo(qty=2.5)), 1, params)


class Ticking(unittest.TestCase):
    def test_due_in_order_with_limit_and_progress(self):
        p = gr.plan(inputs(), 1, gr.resolve_params("steady"))
        applied = set()
        first = gr.due(p, applied, T0 + 0.6, limit=2)
        self.assertEqual([s["step"] for s in first], [wr.LOAD, wr.CHECK])
        applied |= {s["key"] for s in first}
        nxt = gr.due(p, applied, T0 + 0.6, limit=50)
        self.assertEqual([s["step"] for s in nxt], [wr.TRANSFER, wr.START])
        applied |= {s["key"] for s in nxt}
        self.assertEqual(gr.due(p, applied, T0 + 100), [])         # the first unit is not due yet
        pr = gr.progress(p, applied)
        self.assertEqual((pr["applied"], pr["finished"]), (4, False))
        everything = gr.due(p, applied, p["end"] + 1, limit=10_000)
        pr = gr.progress(p, applied | {s["key"] for s in everything})
        self.assertTrue(pr["finished"])
        self.assertEqual(pr["applied"], len(p["steps"]))


class SpeedGuard(unittest.TestCase):
    def test_running_seconds(self):
        ev = [(0, "IDLE"), (100, "RUNNING"), (200, "DOWN"), (300, "RUNNING"), (400, "IDLE")]
        self.assertEqual(wr.running_seconds(ev, 100, 400), 200)
        self.assertEqual(wr.running_seconds(ev, 150, 250), 50)
        self.assertEqual(wr.running_seconds(ev, 100, 350), 150)
        self.assertEqual(wr.running_seconds([(0, "RUNNING")], 0, 60), 60)

    def test_units_time_allows(self):
        self.assertEqual(wr.units_time_allows(840 * 3, 840), 3)
        self.assertEqual(wr.units_time_allows(840 * 3 - 30, 840), 3)       # within 2 % + 2 s
        self.assertEqual(wr.units_time_allows(840 * 3 - 80, 840), 2)
        self.assertIsNone(wr.units_time_allows(100, 0))

    def test_check_speed_refuses_the_console_case(self):
        # the owner's case: 5 units after 4 min of running at 14 min/unit
        with self.assertRaises(wr.WorkflowStepError) as c:
            wr.check_speed(label="WO op 1", ws="P1-FAL-01", qty=5, rejected=0, done=0, run_s=240, ideal_cycle_s=840)
        self.assertIn("0 more fit now", str(c.exception))
        self.assertIn("allow_over_speed=1", str(c.exception))
        wr.check_speed(label="x", ws="M", qty=2, rejected=1, done=1, run_s=4 * 840, ideal_cycle_s=840)
        with self.assertRaises(wr.WorkflowStepError):
            wr.check_speed(label="x", ws="M", qty=2, rejected=1, done=2, run_s=4 * 840, ideal_cycle_s=840)
        wr.check_speed(label="x", ws="M", qty=99, rejected=0, done=0, run_s=1, ideal_cycle_s=None)   # nothing to judge



class StopDowntimeEntries(unittest.TestCase):
    """Phase 10 owner decision: every stop of a running job gets a Downtime Entry with a mapped stop reason; since
    2026-12-07 planned idle (before the first job, no_work, OFFLINE) gets one too."""

    def test_mapping(self):
        self.assertEqual(ms.stop_reason_for("SETUP", "changeover"), "Excessive machine set up time")
        self.assertEqual(ms.stop_reason_for("SETUP", "adjustment"), "Excessive machine set up time")
        self.assertEqual(ms.stop_reason_for("QUALITY_HOLD", "defect_detected"), "On-machine press checks")
        self.assertEqual(ms.stop_reason_for("STARVED", "material_shortage"), "Other")
        self.assertEqual(ms.stop_reason_for("BLOCKED", "downstream_full"), "Other")
        self.assertEqual(ms.stop_reason_for("IDLE", "operator_unavailable"), "Machine operator errors")
        self.assertEqual(ms.stop_reason_for("IDLE", "operator_break"), "Machine operator errors")
        for state, cause in (("IDLE", "job_complete"), ("RUNNING", "production_start"), ("DOWN", "major_breakdown"),
                             ("REPAIRING", "repair_started")):
            self.assertIsNone(ms.stop_reason_for(state, cause), (state, cause))

    def test_planned_idle_mapping(self):
        """2026-12-07: the time the sim plans out of OEE is written too, with a reason mes_oee marks planned."""
        self.assertEqual(ms.stop_reason_for("IDLE", "session_start"), ms.NO_WORK_REASON)
        self.assertEqual(ms.stop_reason_for("IDLE", "no_work"), ms.NO_WORK_REASON)
        for cause in ms.entry_causes("OFFLINE"):
            self.assertEqual(ms.stop_reason_for("OFFLINE", cause), ms.NOT_SCHEDULED_REASON, cause)
        # every reason the sim console plans (except SETUP, which has its own capped rule) gets a planned-idle reason
        for rule in ms.oee_downtime_rules():
            state, cause = rule["reason"].split("/", 1)
            if cause in ms.CALENDAR_IDLE_CAUSES:
                # 2026-12-08: a break or shift end is planned, but mes_oee reads it from the working hours, so no
                # Downtime Entry is written for it
                self.assertTrue(rule["planned"], rule["reason"])
                self.assertIsNone(ms.stop_reason_for(state, cause), rule["reason"])
                continue
            if rule["planned"] and state != "SETUP":
                self.assertIn(ms.stop_reason_for(state, cause), ms.PLANNED_STOP_REASONS, rule["reason"])
            if not rule["planned"]:
                self.assertNotIn(ms.stop_reason_for(state, cause), ms.PLANNED_STOP_REASONS, rule["reason"])
        self.assertEqual(ms.initial_opener("SIM-1", "M1"), "SIM-1:M1:session_start")

    def test_every_reason_is_an_erpnext_option(self):
        for r in (*ms.STOP_STATE_REASON.values(), "Machine operator errors"):
            self.assertIn(r, ms.DOWNTIME_STOP_REASONS)
        # the planned-idle reasons are not ERPNext's: the sim site adds them (mes_oee_setup.ensure_stop_reasons)
        for r in ms.PLANNED_STOP_REASONS:
            self.assertNotIn(r, ms.DOWNTIME_STOP_REASONS)


if __name__ == "__main__":
    unittest.main()
