"""Unit tests for Phase 12: re-planning a generated run after a manual intervention (generator_rules.replan,
carry_steps, ends_stop). No Frappe needed.

    python -m unittest discover -s sim/apps/erpsim_session/erpsim_session/tests -t sim/apps/erpsim_session -v
"""
import unittest

from erpsim_session import generator_rules as gr
from erpsim_session import workflow_rules as wr

STEADY = gr.resolve_params("steady")              # speed 0.9, no losses
ICTS = (840, 240, 180)


def op(idx, status=wr.PENDING, ws=None, good=0, rejected=0, inp=None, run_s=0.0, hold=None, carry=None, cands=None):
    return {"idx": idx, "operation": f"Op {idx}", "sequence": idx, "ict": ICTS[idx - 1],
            "candidates": cands or [f"M{idx}"], "preferred": None, "status": status, "ws": ws, "good": good,
            "rejected": rejected, "input": inp, "run_s": run_s, "hold": hold, "carry": carry or []}


def state(ops, t0=1000, epoch=1, unavailable=None, **wo):
    w = {"name": "WO-1", "qty": 5, "loaded": True, "material_check": "ok", "transferred": True,
         "manufactured": False, "completed": False, "operations": ops}
    w.update(wo)
    return {"t0": t0, "epoch": epoch, "work_orders": [w], "unavailable": unavailable or {}}


def steps(p, **kw):
    return [s for s in p["steps"] if all(s.get(k) == v for k, v in kw.items())]


class Replan(unittest.TestCase):
    def test_running_operation_continues_from_its_running_time(self):
        cycle = ICTS[0] / 0.9
        p = gr.replan(state([op(1, wr.RUNNING, "M1", good=2, inp=5, run_s=2 * cycle + 100), op(2), op(3)]),
                      7, STEADY)
        self.assertFalse(p["held"])
        self.assertFalse(steps(p, step=wr.START, idx=1), "a running operation is not started again")
        prod = steps(p, step=wr.PRODUCE, idx=1)
        self.assertEqual(sum(s["qty"] + s["rejected"] for s in prod), 3)
        self.assertEqual(prod[0]["at"], 1000 + round(3 * cycle - (2 * cycle + 100)))
        self.assertTrue(all(s["key"].startswith("e1:") for s in p["steps"]))
        self.assertEqual(len(steps(p, step=wr.START)), 2)
        self.assertEqual([s["step"] for s in p["steps"] if s["idx"] is None], [wr.MANUFACTURE, wr.COMPLETE_WO])
        self.assertEqual(sum(s["qty"] for s in steps(p, step=wr.PRODUCE, idx=2)), 5)

    def test_same_state_same_plan_and_epochs_differ(self):
        st = state([op(1, wr.RUNNING, "M1", good=1, inp=5, run_s=900), op(2), op(3)])
        mix = gr.resolve_params("breakdown_prone")
        a, b = gr.replan(st, 3, mix), gr.replan(st, 3, mix)
        self.assertEqual(gr.plan_hash(a), gr.plan_hash(b))
        st2 = dict(st, epoch=2)
        self.assertNotEqual(gr.plan_hash(gr.replan(st2, 3, mix)), gr.plan_hash(a))

    def test_operation_a_person_stopped_is_held(self):
        p = gr.replan(state([op(1, wr.PAUSED, "M1", good=2, inp=5, hold="M1 DOWN (manual)"), op(2), op(3)]),
                      1, STEADY)
        self.assertEqual([h["idx"] for h in p["held"]], [1])
        self.assertEqual(p["steps"], [], "nothing downstream of a held operation, no finished goods")

    def test_carried_stop_ends_first_with_its_old_keys(self):
        carry = [{"kind": "act", "at": 950, "wo": "WO-1", "idx": 1, "ws": "M1", "action": "repair_start",
                  "cause": None, "key": "WO-1:op1:repair_start:1"},
                 {"kind": "act", "at": 1300, "wo": "WO-1", "idx": 1, "ws": "M1", "action": "repair_complete",
                  "cause": None, "key": "WO-1:op1:repair_complete:1"}]
        p = gr.replan(state([op(1, wr.PAUSED, "M1", good=2, inp=5, run_s=2000, carry=carry), op(2), op(3)]),
                      1, STEADY)
        first = p["steps"][:2]
        self.assertEqual([s["key"] for s in first], ["WO-1:op1:repair_start:1", "WO-1:op1:repair_complete:1"])
        self.assertEqual([s["at"] for s in first], [1000, 1300], "a carried step is never before t0")
        self.assertGreaterEqual(steps(p, step=wr.PRODUCE, idx=1)[0]["at"], 1300)

    def test_carry_steps_from_previous_plan(self):
        prev = gr.plan({"t0": 60, "work_orders": [{"name": "WO-1", "qty": 5, "operations": [
            {"idx": 1, "operation": "Op 1", "sequence": 1, "ict": 840, "candidates": ["M1"], "preferred": None}]}]},
            2, gr.resolve_params(None, {"minor_breakdown": {"per_hour": 6}}))
        bd = next(s for s in prev["steps"] if s["kind"] == "act" and s["action"] == "breakdown")
        applied = {s["key"] for s in prev["steps"] if s["seq"] <= bd["seq"]}
        c = gr.carry_steps(prev["steps"], applied, "WO-1", 1)
        self.assertEqual([s["action"] for s in c], ["repair_start", "repair_complete"])
        self.assertTrue(gr.ends_stop(c[-1]))
        self.assertEqual(gr.carry_steps(prev["steps"], applied | {c[0]["key"], c[1]["key"]}, "WO-1", 1), [],
                         "no stop in progress, nothing to carry")

    def test_done_operation_feeds_the_next(self):
        p = gr.replan(state([op(1, wr.DONE, "M1", good=4, rejected=1, inp=5), op(2), op(3)]), 1, STEADY)
        st2 = steps(p, step=wr.START, idx=2)
        self.assertEqual(st2[0]["at"], 1000)
        self.assertEqual(sum(s["qty"] for s in steps(p, step=wr.PRODUCE, idx=2)), 4)

    def test_completed_operation_mid_group_waits_for_the_running_one(self):
        ops = [op(1, wr.RUNNING, "M1", good=4, inp=5, run_s=5000), op(2), op(3)]
        p = gr.replan(state(ops), 1, STEADY)
        end1 = steps(p, step=wr.COMPLETE_OP, idx=1)[0]["at"]
        self.assertEqual(steps(p, step=wr.START, idx=2)[0]["at"], end1)

    def test_unavailable_machine_holds_a_pending_operation(self):
        p = gr.replan(state([op(1, wr.DONE, "M1", good=5, inp=5), op(2), op(3)],
                            unavailable={"M2": "OFFLINE/planned_maintenance (manual)"}), 1, STEADY)
        self.assertEqual([h["idx"] for h in p["held"]], [2])
        self.assertIn("M2", p["held"][0]["reason"])
        self.assertFalse(steps(p, step=wr.START))

    def test_all_done_finishes_the_work_order(self):
        ops = [op(i, wr.DONE, f"M{i}", good=5, inp=5) for i in (1, 2, 3)]
        p = gr.replan(state(ops), 1, STEADY)
        self.assertEqual([(s["step"], s["at"]) for s in p["steps"]], [(wr.MANUFACTURE, 1000), (wr.COMPLETE_WO, 1000)])
        p = gr.replan(state(ops, manufactured=True), 1, STEADY)
        self.assertEqual([s["step"] for s in p["steps"]], [wr.COMPLETE_WO])
        self.assertEqual(gr.replan(state(ops, manufactured=True, completed=True), 1, STEADY)["steps"], [])

    def test_unloaded_work_order_is_loaded_first(self):
        p = gr.replan(state([op(1), op(2), op(3)], loaded=False, transferred=False, material_check=None), 1, STEADY)
        self.assertEqual([s["step"] for s in p["steps"][:3]], [wr.LOAD, wr.CHECK, wr.TRANSFER])

    def test_resumed_units_never_beat_the_ideal_cycle(self):
        mix = gr.resolve_params("breakdown_prone")
        run0 = 1500.0
        p = gr.replan(state([op(1, wr.RUNNING, "M1", good=1, rejected=0, inp=5, run_s=run0), op(2), op(3)]), 11, mix)
        tl = [(0, "RUNNING")]
        for s in p["steps"]:
            if s.get("ws") != "M1":
                continue
            if s["kind"] == "act":
                tl.append((s["at"], wr.MACHINE_ACTIONS[s["action"]][0]))
            elif s["kind"] == "mt":
                tl.append((s["at"], s["to"]))
            elif s["kind"] == "wf" and s["step"] == wr.COMPLETE_OP:
                tl.append((s["at"], "IDLE"))
        done = 1
        for s in steps(p, step=wr.PRODUCE, idx=1):
            done += s["qty"] + s["rejected"]
            run = run0 + wr.running_seconds(tl, 1000, s["at"])
            fit = wr.units_time_allows(run, ICTS[0])
            self.assertLessEqual(done, fit, f"produce at {s['at']}: {done} units after {run:.0f} s running")

    def test_every_unit_rejected_cannot_complete(self):
        with self.assertRaises(gr.GeneratorError):
            gr.replan(state([op(1, wr.RUNNING, "M1", good=0, rejected=5, inp=5), op(2), op(3)]), 1, STEADY)

    def test_epoch_zero_is_refused(self):
        with self.assertRaises(gr.GeneratorError):
            gr.replan(state([op(1)], epoch=0), 1, STEADY)


if __name__ == "__main__":
    unittest.main()
