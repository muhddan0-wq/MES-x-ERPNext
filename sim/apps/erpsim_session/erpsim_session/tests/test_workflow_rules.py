"""Unit tests for the manufacturing workflow rules (Phase 5) and the Downtime Entry mapping (no Frappe needed).

    python -m unittest discover -s sim/apps/erpsim_session/erpsim_session/tests -t sim/apps/erpsim_session -v
"""
import json
import unittest

from erpsim_session import machine_state as ms
from erpsim_session import workflow_rules as wr

WO = {"name": "WO-T", "qty": 10, "production_item": "ITEM", "company": "Co"}


def ops3():
    # deliberately unsorted; sequence_id drives the order (row 3 has no sequence_id: ordered by its row index)
    return [{"idx": 2, "operation": "Paint", "sequence_id": 2, "candidates": ["WS-B"]},
            {"idx": 1, "operation": "Cut", "sequence_id": 1, "candidates": ["WS-A"]},
            {"idx": 3, "operation": "Pack", "sequence_id": 0, "candidates": ["WS-C"]}]


def plan(transferred=False, ops=None):
    return wr.new_plan(WO, ops or ops3(), transfer_mode="Work Order", transferred=transferred)


def apply(f, step, idx=None, qty=0, rejected=0, **result):
    if step not in wr.HOOK_STEPS:  # hook steps are recorded by the machine hook, never checked as caller steps
        wr.check_step(f, step, idx=idx, qty=qty, rejected=rejected)
    return wr.apply_step(f, step, idx=idx, qty=qty, rejected=rejected, result=result)


def ready(f=None):
    """Loaded, checked and transferred."""
    f = f or plan()
    f = apply(f, wr.CHECK, available=True)
    return apply(f, wr.TRANSFER)


def refuses(test, f, step, **kw):
    with test.assertRaises(wr.WorkflowStepError):
        wr.check_step(f, step, **kw)


class TestPlan(unittest.TestCase):
    def test_operations_follow_the_sequence(self):
        f = plan()
        self.assertEqual([o["idx"] for o in f["operations"]], [1, 2, 3])
        self.assertEqual([o["sequence"] for o in f["operations"]], [1, 2, 3])
        self.assertTrue(all(o["status"] == wr.PENDING for o in f["operations"]))
        self.assertEqual(wr.stage(f), wr.LOADED)

    def test_parallel_operations_share_a_sequence(self):
        f = plan(ops=[{"idx": 1, "operation": "A", "sequence_id": 1}, {"idx": 2, "operation": "B", "sequence_id": 1},
                      {"idx": 3, "operation": "C", "sequence_id": 2}])
        self.assertEqual(wr.previous_ops(f, 2), [])
        self.assertEqual([o["idx"] for o in wr.previous_ops(f, 3)], [1, 2])

    def test_no_operations_or_bad_mode_refused(self):
        with self.assertRaises(wr.WorkflowStepError):
            wr.new_plan(WO, [], transfer_mode="Work Order")
        with self.assertRaises(wr.WorkflowStepError):
            wr.new_plan(WO, ops3(), transfer_mode="Teleport")

    def test_resolve_operation_by_row_or_name(self):
        f = plan()
        self.assertEqual(wr.resolve_op(f, "2"), 2)
        self.assertEqual(wr.resolve_op(f, "paint"), 2)
        for bad in ("9", "Weld", None):
            with self.assertRaises(wr.WorkflowStepError):
                wr.resolve_op(f, bad)


class TestStepOrder(unittest.TestCase):
    def test_nothing_before_load(self):
        f = wr.empty_facts("WO-T")
        for s in wr.CALLER_STEPS:
            if s != wr.LOAD:
                refuses(self, f, s, idx=1)
        wr.check_step(f, wr.LOAD)
        refuses(self, plan(), wr.LOAD)                       # loaded once

    def test_unknown_step_refused(self):
        refuses(self, plan(), "teleport")
        refuses(self, plan(), wr.JOB_PAUSED, idx=1)           # hook steps are not caller steps

    def test_transfer_needs_a_passing_material_check(self):
        f = plan()
        refuses(self, f, wr.TRANSFER)
        short = apply(f, wr.CHECK, available=False)
        self.assertEqual(wr.stage(short), wr.MATERIAL_SHORTAGE)
        refuses(self, short, wr.TRANSFER)
        ok = apply(short, wr.CHECK, available=True)        # stock arrived: check again
        self.assertEqual(wr.stage(ok), wr.MATERIALS_AVAILABLE)
        t = apply(ok, wr.TRANSFER)
        self.assertEqual(wr.stage(t), wr.MATERIALS_TRANSFERRED)
        refuses(self, t, wr.TRANSFER)                        # not twice
        refuses(self, t, wr.CHECK)

    def test_no_operation_before_the_transfer(self):
        f = apply(plan(), wr.CHECK, available=True)
        refuses(self, f, wr.START, idx=1)

    def test_operation_sequence_is_enforced(self):
        f = ready()
        refuses(self, f, wr.START, idx=2)                    # Paint before Cut
        refuses(self, f, wr.START, idx=3)
        f = apply(f, wr.START, 1, workstation="WS-A", job_card="JC-1")
        refuses(self, f, wr.START, idx=2)                    # Cut running, not done
        f = apply(f, wr.PRODUCE, 1, qty=10)
        refuses(self, f, wr.START, idx=2)                    # all processed, still not completed
        f = apply(f, wr.COMPLETE_OP, 1)
        wr.check_step(f, wr.START, idx=2)
        refuses(self, f, wr.START, idx=3)
        refuses(self, f, wr.START, idx=1)                    # done ops do not restart

    def test_produce_and_complete_need_a_running_operation(self):
        f = ready()
        refuses(self, f, wr.PRODUCE, idx=1, qty=1)
        refuses(self, f, wr.COMPLETE_OP, idx=1)
        f = apply(f, wr.START, 1)
        f = wr.apply_step(f, wr.JOB_PAUSED, idx=1)          # machine left RUNNING
        self.assertEqual(wr.op_of(f, 1)["status"], wr.PAUSED)
        refuses(self, f, wr.PRODUCE, idx=1, qty=1)
        refuses(self, f, wr.COMPLETE_OP, idx=1)
        f = wr.apply_step(f, wr.JOB_RESUMED, idx=1)
        wr.check_step(f, wr.PRODUCE, idx=1, qty=1)

    def test_no_finished_goods_before_every_operation_is_done(self):
        f = ready()
        refuses(self, f, wr.MANUFACTURE)
        for idx in (1, 2):
            f = apply(f, wr.START, idx)
            f = apply(f, wr.PRODUCE, idx, qty=10)
            f = apply(f, wr.COMPLETE_OP, idx)
            refuses(self, f, wr.MANUFACTURE)
        f = apply(f, wr.START, 3)
        f = apply(f, wr.PRODUCE, 3, qty=10)
        refuses(self, f, wr.MANUFACTURE)                     # last op processed but not completed
        f = apply(f, wr.COMPLETE_OP, 3)
        self.assertEqual(wr.stage(f), wr.OPERATIONS_DONE)
        refuses(self, f, wr.COMPLETE_WO)                     # no FG yet
        f = apply(f, wr.MANUFACTURE, fg_qty=10, process_loss_qty=0)
        refuses(self, f, wr.MANUFACTURE)
        f = apply(f, wr.COMPLETE_WO)
        self.assertEqual(wr.stage(f), wr.COMPLETED)
        for s in wr.CALLER_STEPS:
            refuses(self, f, s, idx=1)


class TestQuantities(unittest.TestCase):
    def test_produce_is_bounded_by_the_input(self):
        f = apply(ready(), wr.START, 1)
        refuses(self, f, wr.PRODUCE, idx=1, qty=11)
        refuses(self, f, wr.PRODUCE, idx=1, qty=0, rejected=0)
        refuses(self, f, wr.PRODUCE, idx=1, qty=-1)
        refuses(self, f, wr.PRODUCE, idx=1, qty="x")
        f = apply(f, wr.PRODUCE, 1, qty=6)
        self.assertTrue(wr.op_of(f, 1)["open_log"])
        refuses(self, f, wr.PRODUCE, idx=1, qty=4, rejected=1)
        refuses(self, f, wr.COMPLETE_OP, idx=1)              # 4 units left
        f = apply(f, wr.PRODUCE, 1, qty=3, rejected=1)
        self.assertEqual(wr.remaining(f, 1), 0)
        self.assertFalse(wr.op_of(f, 1)["open_log"])
        refuses(self, f, wr.PRODUCE, idx=1, qty=1)

    def test_rejected_units_never_move_downstream_or_become_finished_goods(self):
        f = apply(ready(), wr.START, 1)
        f = apply(f, wr.PRODUCE, 1, qty=9, rejected=1)
        f = apply(f, wr.COMPLETE_OP, 1)
        self.assertEqual(wr.input_qty(f, 2), 9)              # only the good units reach Paint
        f = apply(f, wr.START, 2)
        refuses(self, f, wr.PRODUCE, idx=2, qty=10)
        f = apply(f, wr.PRODUCE, 2, qty=7, rejected=2)
        f = apply(f, wr.COMPLETE_OP, 2)
        self.assertEqual(wr.input_qty(f, 3), 7)
        f = apply(f, wr.START, 3)
        f = apply(f, wr.PRODUCE, 3, qty=7)
        f = apply(f, wr.COMPLETE_OP, 3)
        q = wr.manufacture_quantities(f)
        self.assertEqual(q, {"fg_completed_qty": 10, "fg_qty": 7, "process_loss_qty": 3})
        self.assertEqual(wr.final_good(f), 7)

    def test_an_operation_with_no_good_units_cannot_complete(self):
        f = apply(ready(), wr.START, 1)
        f = apply(f, wr.PRODUCE, 1, qty=0, rejected=10)
        refuses(self, f, wr.COMPLETE_OP, idx=1)

    def test_material_shortages(self):
        rows = [{"item_code": "A", "needed": 5, "available": 10}, {"item_code": "B", "needed": 3, "available": 1},
                {"item_code": "C", "needed": 0, "available": 0}]
        short = wr.material_shortages(rows)
        self.assertEqual([(r["item_code"], r["shortage"]) for r in short], [("B", 2)])
        self.assertEqual(wr.material_rows(rows)[0]["shortage"], 0)


class TestReplayAndRun(unittest.TestCase):
    def events_for(self, f0, steps):
        evs, f = [{"step": wr.LOAD, "result": {"plan": f0}}], f0
        for s, idx, q, r, res in steps:
            f = apply(f, s, idx, qty=q, rejected=r, **res)
            evs.append({"step": s, "operation_idx": idx, "qty": q, "rejected_qty": r, "result": json.dumps(res)})
        return evs, f

    def test_replay_rebuilds_the_facts(self):
        evs, f = self.events_for(plan(), [(wr.CHECK, None, 0, 0, {"available": True}), (wr.TRANSFER, None, 0, 0, {}),
                                          (wr.START, 1, 0, 0, {"workstation": "WS-A", "job_card": "JC-1",
                                                                "employee": "E1"}),
                                          (wr.PRODUCE, 1, 4, 0, {}), (wr.JOB_PAUSED, 1, 0, 0, {}),
                                          (wr.JOB_RESUMED, 1, 0, 0, {}), (wr.PRODUCE, 1, 5, 1, {})])
        self.assertEqual(wr.replay("WO-T", evs), f)
        op = wr.op_of(f, 1)
        self.assertEqual((op["good"], op["rejected"], op["cycles"], op["workstation"], op["employee"]),
                         (9, 1, 2, "WS-A", "E1"))

    def test_deterministic_run_reaches_completion(self):
        f, seen = plan(), []
        for _ in range(100):
            nxt = wr.next_step(f, cycles=2, rejects={2: 1})
            if nxt is None:
                break
            s, p = nxt
            self.assertNotEqual(s, "blocked")
            res = {"available": True} if s == wr.CHECK else {}
            if s == wr.MANUFACTURE:
                res = {"fg_qty": wr.final_good(f), "process_loss_qty": f["qty"] - wr.final_good(f)}
            f = apply(f, s, p.get("operation"), qty=p.get("qty", 0), rejected=p.get("rejected_qty", 0), **res)
            seen.append((s, p.get("operation"), p.get("qty"), p.get("rejected_qty"), p.get("cycle")))
        self.assertEqual(wr.stage(f), wr.COMPLETED)
        self.assertEqual(seen[:3], [(wr.CHECK, None, None, None, None), (wr.TRANSFER, None, None, None, None),
                                    (wr.START, 1, None, None, None)])
        produce = [x for x in seen if x[0] == wr.PRODUCE]
        self.assertEqual(produce, [(wr.PRODUCE, 1, 5.0, 0.0, 1), (wr.PRODUCE, 1, 5.0, 0.0, 2),
                                   (wr.PRODUCE, 2, 5.0, 0.0, 1), (wr.PRODUCE, 2, 4.0, 1.0, 2),
                                   (wr.PRODUCE, 3, 5.0, 0.0, 1), (wr.PRODUCE, 3, 4.0, 0.0, 2)])
        self.assertEqual((f["fg_qty"], f["loss_qty"]), (9, 1))

    def test_run_blocks_on_shortage_and_paused_job(self):
        f = apply(plan(), wr.CHECK, available=False)
        self.assertEqual(wr.next_step(f)[0], "blocked")
        f = apply(apply(ready(), wr.START, 1), wr.PRODUCE, 1, qty=2)
        f = wr.apply_step(f, wr.JOB_PAUSED, idx=1)
        self.assertEqual(wr.next_step(f)[0], "blocked")

    def test_already_done_operations_are_loaded_as_done(self):
        ops = ops3()
        ops[1].update(status=wr.DONE, good=10, rejected=0)    # Cut finished in ERPNext before the session
        f = ready(plan(ops=ops))
        wr.check_step(f, wr.START, idx=2)
        with self.assertRaises(wr.WorkflowStepError):
            plan(ops=[{"idx": 1, "operation": "X", "status": wr.RUNNING}])


class TestChoicesAndIds(unittest.TestCase):
    def test_event_ids_are_deterministic_and_valid(self):
        a = wr.event_id("SIM-1", "MFG-WO-2026-00207", wr.PRODUCE, 1, 2)
        self.assertEqual(a, "SIM-1:MFG-WO-2026-00207:produce:op1:2")
        self.assertEqual(a, wr.event_id("SIM-1", "MFG-WO-2026-00207", wr.PRODUCE, 1, 2))
        self.assertEqual(ms.check_event_id(a), a)
        self.assertEqual(wr.event_id("S", "WO X/1", wr.LOAD), "S:WO-X-1:load")
        self.assertLessEqual(len(wr.event_id("S" * 100, "W" * 100, wr.LOAD)), 140)
        self.assertEqual(wr.machine_action_event_id("S", "W", 2, "breakdown", 1), "S:W:op2:breakdown:1")

    def test_signature_distinguishes_requests(self):
        self.assertEqual(wr.signature(wr.PRODUCE, "W", 1, 5, 0), wr.signature(wr.PRODUCE, "W", "1", 5.0, None))
        self.assertNotEqual(wr.signature(wr.PRODUCE, "W", 1, 5, 0), wr.signature(wr.PRODUCE, "W", 1, 4, 1))

    def test_pick_workstation(self):
        self.assertEqual(wr.pick_workstation("WS-2", ["WS-1", "WS-2"], idle=["WS-1", "WS-2"]), "WS-2")
        self.assertEqual(wr.pick_workstation("WS-2", ["WS-1", "WS-2"], idle=["WS-1"]), "WS-1")
        self.assertEqual(wr.pick_workstation(None, ["WS-2", "WS-1"], idle=["WS-1", "WS-2"], busy=["WS-1"]), "WS-2")
        self.assertIsNone(wr.pick_workstation("WS-1", ["WS-1"], idle=[]))
        self.assertIsNone(wr.pick_workstation("WS-9", [], idle=["WS-9"]))   # not a candidate of the operation

    def test_pick_operator(self):
        self.assertEqual(wr.pick_operator(["E1", "E2"], busy=[]), "E1")
        self.assertEqual(wr.pick_operator(["E1", "E2"], busy=["E1"]), "E2")
        self.assertEqual(wr.pick_operator(["E1", "E2"], busy=[], preferred="E2"), "E2")
        self.assertEqual(wr.pick_operator(["E1", "E2"], busy=["E2"], preferred="E2"), "E1")
        self.assertIsNone(wr.pick_operator(["E1"], busy=["E1"]))

    def test_machine_actions_are_valid_transitions(self):
        for action, (to_state, cause) in wr.MACHINE_ACTIONS.items():
            self.assertIn(to_state, ms.STATES, action)
            self.assertIn(cause, {c for (_, t), cs in ms.TRANSITIONS.items() if t == to_state for c in cs}, action)
        # a breakdown repaired through the actions is the validated chain RUNNING -> DOWN -> REPAIRING -> RUNNING
        chain = [wr.MACHINE_ACTIONS[a] for a in ("breakdown", "repair_start", "repair_complete")]
        steps, state = [], ms.RUNNING
        for to, cause in chain:
            steps.append((state, to, cause))
            state = to
        self.assertEqual(ms.replay(steps, start=ms.RUNNING), ms.RUNNING)
        with self.assertRaises(wr.WorkflowStepError):
            wr.check_machine_action("explode")

    def test_catalogue_maps_the_brief(self):
        c = wr.catalogue()
        items = {s["brief_item"] for s in c["steps"]}
        self.assertEqual(items, {1, 2, 3, 4, 5, 6, 8, 9, 10})   # 7 = produce rejected_qty + quality hold
        self.assertEqual([s["step"] for s in c["steps"] if s["caller"]], list(wr.CALLER_STEPS))


class TestDowntimeEntryMapping(unittest.TestCase):
    def test_every_fault_maps_to_an_erpnext_stop_reason(self):
        for fault in ms.FAULTS:
            self.assertIn(ms.downtime_stop_reason(fault), ms.DOWNTIME_STOP_REASONS, fault)
        self.assertEqual(ms.downtime_stop_reason("electrical_failure"), "Electricity down")
        self.assertEqual(ms.downtime_stop_reason("major_breakdown"), "Unplanned machine maintenance")
        self.assertEqual(ms.downtime_stop_reason(None), "Other")

    def test_breakdown_closed(self):
        self.assertTrue(ms.breakdown_closed(ms.REPAIRING, ms.RUNNING))
        self.assertTrue(ms.breakdown_closed(ms.REPAIRING, ms.IDLE))
        self.assertFalse(ms.breakdown_closed(ms.DOWN, ms.REPAIRING))
        self.assertFalse(ms.breakdown_closed(ms.REPAIRING, ms.DOWN))
        self.assertFalse(ms.breakdown_closed(ms.RUNNING, ms.DOWN))
        closing = [(f, t) for (f, t) in ms.TRANSITIONS if ms.breakdown_closed(f, t)]
        self.assertEqual(sorted(closing), [(ms.REPAIRING, ms.IDLE), (ms.REPAIRING, ms.RUNNING)])


if __name__ == "__main__":
    unittest.main()
