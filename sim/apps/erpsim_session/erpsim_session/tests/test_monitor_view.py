"""Unit tests for the live-monitor helpers (Phase 8): time in state, breakdown episodes, reconciliation with
ERPNext, Work Order progress. No Frappe needed.

    python -m unittest discover -s sim/apps/erpsim_session/erpsim_session/tests -t sim/apps/erpsim_session -v
"""
import random
import unittest

from erpsim_session import machine_state as ms
from erpsim_session import mes_view as mv


def ev(seq, ws, frm, to, at, cause="c", **kw):
    return {"seq": seq, "workstation": ws, "from_state": frm, "to_state": to, "sim_elapsed_seconds": at,
            "cause": cause, "event_id": f"E{seq}", **kw}


class TimeInStateTests(unittest.TestCase):
    def test_no_events_is_all_idle(self):
        t = mv.time_in_state([], ["A", "B"], 120)
        for ws in ("A", "B"):
            self.assertEqual(t[ws]["seconds"]["IDLE"], 120)
            self.assertEqual(t[ws]["groups"], {"running": 0, "idle": 120, "down": 0, "held": 0})
            self.assertEqual(t[ws]["total"], 120)
            self.assertEqual(t[ws]["current_state"], "IDLE")
            self.assertEqual(t[ws]["entries"]["IDLE"], 1)

    def test_every_state_is_accounted_for_and_grouped(self):
        path = [("IDLE", "SETUP"), ("SETUP", "RUNNING"), ("RUNNING", "STARVED"), ("STARVED", "RUNNING"),
                ("RUNNING", "BLOCKED"), ("BLOCKED", "RUNNING"), ("RUNNING", "QUALITY_HOLD"),
                ("QUALITY_HOLD", "RUNNING"), ("RUNNING", "DOWN"), ("DOWN", "REPAIRING"), ("REPAIRING", "IDLE"),
                ("IDLE", "OFFLINE")]
        events = [ev(i + 1, "A", f, t, 10.0 * (i + 1)) for i, (f, t) in enumerate(path)]
        t = mv.time_in_state(events, ["A"], 200)["A"]
        s = t["seconds"]
        self.assertEqual(set(s), set(ms.STATES))
        self.assertEqual(s["IDLE"], 10 + 10)            # 0-10 and 110-120
        self.assertEqual(s["SETUP"], 10)
        self.assertEqual(s["RUNNING"], 40)              # 20-30, 40-50, 60-70, 80-90
        for st in ("STARVED", "BLOCKED", "QUALITY_HOLD", "DOWN", "REPAIRING"):
            self.assertEqual(s[st], 10, st)
        self.assertEqual(s["OFFLINE"], 80)              # 120-200
        self.assertEqual(t["groups"], {"running": 40, "idle": 100, "down": 20, "held": 40})
        self.assertEqual(t["total"], 200)
        self.assertEqual(t["current_state"], "OFFLINE")
        self.assertEqual(t["entries"]["RUNNING"], 4)

    def test_groups_cover_every_state_once(self):
        flat = [s for states in mv.TIME_GROUPS.values() for s in states]
        self.assertEqual(sorted(flat), sorted(ms.STATES))

    def test_machines_are_independent_and_unknown_machines_ignored(self):
        events = [ev(1, "A", "IDLE", "RUNNING", 5), ev(2, "B", "IDLE", "DOWN", 7), ev(3, "Z", "IDLE", "RUNNING", 1)]
        t = mv.time_in_state(events, ["A", "B"], 10)
        self.assertEqual(t["A"]["seconds"]["RUNNING"], 5)
        self.assertEqual(t["B"]["seconds"]["DOWN"], 3)
        self.assertNotIn("Z", t)

    def test_events_taken_in_seq_order(self):
        events = [ev(2, "A", "RUNNING", "IDLE", 8), ev(1, "A", "IDLE", "RUNNING", 2)]
        t = mv.time_in_state(events, ["A"], 10)["A"]
        self.assertEqual(t["seconds"]["RUNNING"], 6)
        self.assertEqual(t["seconds"]["IDLE"], 4)

    def test_event_after_now_is_clamped(self):
        t = mv.time_in_state([ev(1, "A", "IDLE", "RUNNING", 12.5)], ["A"], 12.0)["A"]
        self.assertEqual(t["total"], 12.0)
        self.assertEqual(t["seconds"]["RUNNING"], 0)

    def test_time_going_backwards_is_refused(self):
        with self.assertRaises(ValueError):
            mv.time_in_state([ev(1, "A", "IDLE", "RUNNING", 10), ev(2, "A", "RUNNING", "IDLE", 5)], ["A"], 20)

    def test_unknown_state_is_refused(self):
        with self.assertRaises(ValueError):
            mv.time_in_state([ev(1, "A", "IDLE", "BROKEN", 1)], ["A"], 5)

    def test_random_histories_always_sum_to_now(self):
        rnd = random.Random(8)
        for _ in range(200):
            state, at, events = "IDLE", 0.0, []
            for i in range(rnd.randint(0, 30)):
                nxt = rnd.choice(sorted(ms.allowed_next(state)))
                at += rnd.uniform(0, 50)
                events.append(ev(i + 1, "A", state, nxt, round(at, 3)))
                state = nxt
            now = at + rnd.uniform(0, 50)
            t = mv.time_in_state(events, ["A"], now)["A"]
            self.assertAlmostEqual(t["total"], now, places=2)
            self.assertAlmostEqual(sum(t["groups"].values()), now, places=2)
            self.assertEqual(t["current_state"], state)


class BreakdownTests(unittest.TestCase):
    def test_closed_episode(self):
        events = [ev(1, "A", "IDLE", "RUNNING", 10), ev(2, "A", "RUNNING", "DOWN", 20, cause="major_breakdown"),
                  ev(3, "A", "DOWN", "REPAIRING", 50), ev(4, "A", "REPAIRING", "RUNNING", 80, downtime_entry="DT-1")]
        [e] = mv.breakdown_episodes(events, 100)
        self.assertEqual(e["phase"], "CLOSED")
        self.assertEqual((e["waiting"], e["repairing"], e["total"]), (30, 30, 60))
        self.assertEqual((e["down_at"], e["repair_started_at"], e["recovered_at"]), (20, 50, 80))
        self.assertEqual(e["cause"], "major_breakdown")
        self.assertEqual(e["downtime_entry"], "DT-1")
        self.assertEqual(e["recovered_to"], "RUNNING")

    def test_open_down_and_open_repairing_run_to_now(self):
        events = [ev(1, "A", "IDLE", "DOWN", 10), ev(2, "B", "IDLE", "DOWN", 10), ev(3, "B", "DOWN", "REPAIRING", 30)]
        eps = {e["workstation"]: e for e in mv.breakdown_episodes(events, 70)}
        self.assertEqual(eps["A"]["phase"], "DOWN")
        self.assertEqual(eps["A"]["waiting"], 60)
        self.assertEqual(eps["B"]["phase"], "REPAIRING")
        self.assertEqual((eps["B"]["waiting"], eps["B"]["repairing"]), (20, 40))

    def test_failed_repair_counts_both_repairs(self):
        events = [ev(1, "A", "IDLE", "DOWN", 0), ev(2, "A", "DOWN", "REPAIRING", 10),
                  ev(3, "A", "REPAIRING", "DOWN", 20, cause="repair_failed"), ev(4, "A", "DOWN", "REPAIRING", 25),
                  ev(5, "A", "REPAIRING", "IDLE", 40)]
        [e] = mv.breakdown_episodes(events, 50)
        self.assertEqual(e["repairs"], 2)
        self.assertEqual((e["waiting"], e["repairing"], e["total"]), (15, 25, 40))
        self.assertEqual(e["repair_started_at"], 10)

    def test_two_episodes_on_one_machine(self):
        events = [ev(1, "A", "IDLE", "DOWN", 0), ev(2, "A", "DOWN", "REPAIRING", 5), ev(3, "A", "REPAIRING", "IDLE", 9),
                  ev(4, "A", "IDLE", "DOWN", 20)]
        eps = mv.breakdown_episodes(events, 30)
        self.assertEqual([e["phase"] for e in eps], ["CLOSED", "DOWN"])
        self.assertEqual(eps[1]["waiting"], 10)

    def test_no_breakdown_no_episode(self):
        self.assertEqual(mv.breakdown_episodes([ev(1, "A", "IDLE", "RUNNING", 1)], 10), [])


def wo_view(**kw):
    v = {"work_order": "WO-1", "loaded": True, "qty": 5, "manufactured": False, "fg_qty": 0, "loss_qty": 0,
         "operations": [{"idx": 1, "operation": "Op1", "sequence": 1, "status": "RUNNING", "job_card": "JC-1",
                         "input_qty": 5, "good": 2, "rejected": 1}],
         "erpnext": {"work_order": {"produced_qty": 0, "process_loss_qty": 0},
                     "job_cards": [{"name": "JC-1", "for_quantity": 5, "total_completed_qty": 2, "process_loss_qty": 1}]}}
    v.update(kw)
    return v


class ReconcileTests(unittest.TestCase):
    def test_agreement_is_empty(self):
        self.assertEqual(mv.reconcile(wo_view()), [])

    def test_good_and_rejected_mismatch_reported(self):
        v = wo_view()
        v["erpnext"]["job_cards"][0].update(total_completed_qty=3, process_loss_qty=0)
        out = mv.reconcile(v)
        self.assertEqual(len(out), 2)
        self.assertIn("good 2", out[0])
        self.assertIn("rejected 1", out[1])

    def test_later_operation_carries_the_upstream_loss(self):
        # op 1 rejected 1 of 5, so op 2's input is 4; ERPNext's Job Card for op 2 (for_quantity 5) shows loss 1
        v = wo_view(operations=[
            {"idx": 1, "operation": "Op1", "status": "DONE", "job_card": "JC-1", "input_qty": 5, "good": 4, "rejected": 1},
            {"idx": 2, "operation": "Op2", "status": "DONE", "job_card": "JC-2", "input_qty": 4, "good": 4, "rejected": 0},
            {"idx": 3, "operation": "Op3", "status": "PENDING", "job_card": "JC-3", "input_qty": 4, "good": 0, "rejected": 0}])
        v["erpnext"]["job_cards"] = [
            {"name": "JC-1", "for_quantity": 5, "total_completed_qty": 4, "process_loss_qty": 1},
            {"name": "JC-2", "for_quantity": 5, "total_completed_qty": 4, "process_loss_qty": 1},
            {"name": "JC-3", "for_quantity": 5, "total_completed_qty": 0, "process_loss_qty": 0}]
        self.assertEqual(mv.reconcile(v), [])
        v["erpnext"]["job_cards"][1]["process_loss_qty"] = 0
        self.assertEqual(len(mv.reconcile(v)), 1)

    def test_loss_on_an_operation_without_output_reported(self):
        v = wo_view()
        v["operations"][0].update(good=0, rejected=0)
        v["erpnext"]["job_cards"][0].update(total_completed_qty=0, process_loss_qty=2)
        self.assertEqual(len(mv.reconcile(v)), 1)

    def test_units_without_a_job_card_reported(self):
        v = wo_view()
        v["erpnext"]["job_cards"] = []
        self.assertEqual(len(mv.reconcile(v)), 1)

    def test_finished_goods_against_work_order(self):
        v = wo_view(manufactured=True, fg_qty=4, loss_qty=1)
        v["erpnext"]["work_order"] = {"produced_qty": 4, "process_loss_qty": 1}
        self.assertEqual(mv.reconcile(v), [])
        v["erpnext"]["work_order"] = {"produced_qty": 5, "process_loss_qty": 0}
        self.assertEqual(len(mv.reconcile(v)), 2)

    def test_produced_before_manufacture_is_a_mismatch(self):
        v = wo_view()
        v["erpnext"]["work_order"]["produced_qty"] = 1
        self.assertEqual(len(mv.reconcile(v)), 1)

    def test_not_loaded_has_nothing_to_compare(self):
        self.assertEqual(mv.reconcile({"work_order": "WO", "loaded": False}), [])


class ProgressTests(unittest.TestCase):
    def test_progress_runs_from_zero_to_hundred(self):
        self.assertEqual(mv.progress_pct({"loaded": False}), 0.0)
        v = wo_view()
        v["operations"][0].update(good=0, rejected=0)
        self.assertEqual(mv.progress_pct(v), 0.0)
        v["operations"][0].update(good=2, rejected=1)
        self.assertEqual(mv.progress_pct(v), 57.0)       # 3 of 5 units through the only operation
        v["operations"][0]["status"] = "DONE"
        self.assertEqual(mv.progress_pct(v), 95.0)
        self.assertEqual(mv.progress_pct(wo_view(manufactured=True)), 100.0)

    def test_operations_weighted_equally(self):
        v = wo_view(operations=[{"status": "DONE", "input_qty": 5, "good": 5, "rejected": 0},
                                {"status": "RUNNING", "input_qty": 5, "good": 0, "rejected": 0}])
        self.assertEqual(mv.progress_pct(v), 47.5)


if __name__ == "__main__":
    unittest.main()
