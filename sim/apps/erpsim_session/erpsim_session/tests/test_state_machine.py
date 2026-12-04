"""Unit tests for the session state machine (no Frappe needed).

    python -m unittest discover -s sim/apps/erpsim_session/erpsim_session/tests -t sim/apps/erpsim_session -v
"""
import datetime as dt
import itertools
import unittest

from erpsim_session import state_machine as sm

ALL_PAIRS = list(itertools.product(sm.STATES, sm.STATES))

EXPECTED_ALLOWED = {
    ("IDLE", "STARTING"), ("IDLE", "RESETTING"), ("IDLE", "ERROR"),
    ("STARTING", "RUNNING"), ("STARTING", "STOPPING"), ("STARTING", "ERROR"),
    ("RUNNING", "PAUSED"), ("RUNNING", "STOPPING"), ("RUNNING", "ERROR"),
    ("PAUSED", "RUNNING"), ("PAUSED", "STOPPING"), ("PAUSED", "ERROR"),
    ("STOPPING", "COMPLETED"), ("STOPPING", "ERROR"),
    ("COMPLETED", "RESETTING"),
    ("ERROR", "RESETTING"),
    ("RESETTING", "ERROR"),
}


class TestStates(unittest.TestCase):
    def test_exactly_the_eight_required_states(self):
        self.assertEqual(set(sm.STATES), {"IDLE", "STARTING", "RUNNING", "PAUSED", "STOPPING", "COMPLETED",
                                          "RESETTING", "ERROR"})
        self.assertEqual(set(sm.TRANSITIONS), set(sm.STATES))

    def test_transition_table_is_exactly_the_documented_one(self):
        allowed = {(a, b) for a, b in ALL_PAIRS if sm.can_transition(a, b)}
        self.assertEqual(allowed, EXPECTED_ALLOWED)

    def test_every_pair_outside_the_table_is_rejected(self):
        for a, b in ALL_PAIRS:
            if (a, b) in EXPECTED_ALLOWED:
                sm.check_transition(a, b)
            else:
                with self.assertRaises(sm.TransitionError, msg=f"{a}->{b}"):
                    sm.check_transition(a, b)

    def test_self_transitions_rejected(self):
        for s in sm.STATES:
            with self.assertRaises(sm.TransitionError):
                sm.check_transition(s, s)

    def test_unknown_states_rejected(self):
        for a, b in (("IDLE", "FLYING"), ("FLYING", "IDLE"), ("running", "PAUSED"), ("", "IDLE")):
            with self.assertRaises(sm.TransitionError):
                sm.check_transition(a, b)

    def test_every_state_reachable_from_idle(self):
        seen, todo = {sm.IDLE}, [sm.IDLE]
        while todo:
            for nxt in sm.TRANSITIONS[todo.pop()]:
                if nxt not in seen:
                    seen.add(nxt)
                    todo.append(nxt)
        self.assertEqual(seen, set(sm.STATES))

    def test_no_shortcut_from_running_to_completed(self):
        self.assertFalse(sm.can_transition(sm.RUNNING, sm.COMPLETED))
        self.assertFalse(sm.can_transition(sm.IDLE, sm.RUNNING))
        self.assertFalse(sm.can_transition(sm.RUNNING, sm.RESETTING))   # must stop first
        self.assertFalse(sm.can_transition(sm.COMPLETED, sm.RUNNING))   # no restart of a finished run


class TestActions(unittest.TestCase):
    def test_start(self):
        self.assertEqual(sm.action_path("start", sm.IDLE), (sm.STARTING, sm.RUNNING))
        for s in set(sm.STATES) - {sm.IDLE}:
            with self.assertRaises(sm.TransitionError):
                sm.action_path("start", s)          # duplicate start of a running session, etc.

    def test_pause_resume(self):
        self.assertEqual(sm.action_path("pause", sm.RUNNING), (sm.PAUSED,))
        self.assertEqual(sm.action_path("resume", sm.PAUSED), (sm.RUNNING,))
        for s in (sm.IDLE, sm.PAUSED, sm.COMPLETED, sm.ERROR, sm.RESETTING):
            with self.assertRaises(sm.TransitionError):
                sm.action_path("pause", s)
        for s in (sm.IDLE, sm.RUNNING, sm.COMPLETED, sm.ERROR, sm.RESETTING):
            with self.assertRaises(sm.TransitionError):
                sm.action_path("resume", s)

    def test_stop(self):
        for s in (sm.STARTING, sm.RUNNING, sm.PAUSED):
            self.assertEqual(sm.action_path("stop", s), (sm.STOPPING, sm.COMPLETED))
        self.assertEqual(sm.action_path("stop", sm.STOPPING), (sm.COMPLETED,))
        for s in (sm.IDLE, sm.COMPLETED, sm.ERROR, sm.RESETTING):
            with self.assertRaises(sm.TransitionError):
                sm.action_path("stop", s)

    def test_reset_refuses_active_without_force(self):
        for s in (sm.IDLE, sm.COMPLETED, sm.ERROR):
            self.assertEqual(sm.action_path("reset", s), (sm.RESETTING,))
        for s in (sm.STARTING, sm.RUNNING, sm.PAUSED, sm.STOPPING, sm.RESETTING):
            with self.assertRaises(sm.TransitionError):
                sm.action_path("reset", s)

    def test_forced_reset_stops_first(self):
        self.assertEqual(sm.action_path("reset_force", sm.RUNNING), (sm.STOPPING, sm.COMPLETED, sm.RESETTING))
        self.assertEqual(sm.action_path("reset_force", sm.PAUSED), (sm.STOPPING, sm.COMPLETED, sm.RESETTING))
        self.assertEqual(sm.action_path("reset_force", sm.STOPPING), (sm.COMPLETED, sm.RESETTING))
        with self.assertRaises(sm.TransitionError):
            sm.action_path("reset_force", sm.RESETTING)

    def test_every_action_path_is_made_of_allowed_steps(self):
        for action, table in sm.ACTIONS.items():
            for start, path in table.items():
                state = start
                for nxt in path:
                    self.assertTrue(sm.can_transition(state, nxt), f"{action}: {state}->{nxt}")
                    state = nxt

    def test_unknown_action(self):
        with self.assertRaises(sm.TransitionError):
            sm.action_path("explode", sm.RUNNING)


class TestLock(unittest.TestCase):
    def test_lock_states(self):
        self.assertEqual(sm.LOCK_STATES, {sm.STARTING, sm.RUNNING, sm.PAUSED, sm.STOPPING, sm.RESETTING})
        for s in sm.STATES:
            self.assertEqual(sm.lock_value(s, "sim.localhost"), "sim.localhost" if s in sm.LOCK_STATES else None)

    def test_lock_needs_environment(self):
        with self.assertRaises(ValueError):
            sm.lock_value(sm.RUNNING, "")

    def test_lock_is_held_continuously_from_start_to_completed(self):
        # start -> pause -> resume -> stop never drops the lock until COMPLETED
        path = [sm.IDLE, *sm.action_path("start", sm.IDLE), sm.PAUSED, sm.RUNNING, sm.STOPPING]
        self.assertFalse(sm.holds_lock(path[0]))
        self.assertTrue(all(sm.holds_lock(s) for s in path[1:]))
        self.assertFalse(sm.holds_lock(sm.COMPLETED))

    def test_forced_reset_keeps_environment_claimable_only_between_completed_and_resetting(self):
        # COMPLETED releases; RESETTING claims again (the DB unique constraint then refuses the reset
        # if another session has started in between)
        self.assertFalse(sm.holds_lock(sm.COMPLETED))
        self.assertTrue(sm.holds_lock(sm.RESETTING))


class TestClock(unittest.TestCase):
    T0 = dt.datetime(2026, 12, 2, 8, 0, 0)

    def test_running_clock_scales_with_speed(self):
        now = self.T0 + dt.timedelta(seconds=10)
        self.assertEqual(sm.elapsed_now(0, self.T0, now, 60, sm.RUNNING), 600.0)
        self.assertEqual(sm.elapsed_now(100, self.T0, now, 0.5, sm.RUNNING), 105.0)

    def test_clock_frozen_outside_running(self):
        now = self.T0 + dt.timedelta(hours=1)
        for s in set(sm.STATES) - {sm.RUNNING}:
            self.assertEqual(sm.elapsed_now(42, self.T0, now, 60, s), 42.0)
        self.assertEqual(sm.elapsed_now(42, None, now, 60, sm.RUNNING), 42.0)

    def test_clock_never_runs_backwards(self):
        self.assertEqual(sm.elapsed_now(42, self.T0, self.T0 - dt.timedelta(seconds=5), 60, sm.RUNNING), 42.0)

    def test_pause_resume_accumulates(self):
        # run 10 s at 60x, pause 1 h, run 5 s more -> 900 simulated seconds
        e = sm.elapsed_now(0, self.T0, self.T0 + dt.timedelta(seconds=10), 60, sm.RUNNING)
        resume_at = self.T0 + dt.timedelta(hours=1, seconds=10)
        e = sm.elapsed_now(e, resume_at, resume_at + dt.timedelta(seconds=5), 60, sm.RUNNING)
        self.assertEqual(e, 900.0)
        self.assertEqual(sm.sim_time(self.T0, e), self.T0 + dt.timedelta(minutes=15))

    def test_speed_validation(self):
        self.assertEqual(sm.validate_speed("60"), 60.0)
        for bad in (0, -1, 3601, "fast", None, float("nan")):
            with self.assertRaises(ValueError):
                sm.validate_speed(bad)


class TestSelection(unittest.TestCase):
    AVAILABLE = {"P1-WND-01": "P1 Coil Winding", "P1-WND-02": "P1 Coil Winding",
                 "P1-OVN-01": "P1 Varnish Impregnation Oven", "WS-CNC": None}
    OPS = [{"work_order": "WO-1", "idx": 1, "operation": "Winding", "workstation": None,
            "workstation_type": "P1 Coil Winding"},
           {"work_order": "WO-1", "idx": 2, "operation": "Varnish", "workstation": None,
            "workstation_type": "P1 Varnish Impregnation Oven"},
           {"work_order": "WO-2", "idx": 1, "operation": "Cutting", "workstation": "WS-CNC",
            "workstation_type": None}]

    def test_derive_by_type_and_by_name(self):
        self.assertEqual(sm.derive_workstations(self.OPS, self.AVAILABLE),
                         ["P1-OVN-01", "P1-WND-01", "P1-WND-02", "WS-CNC"])

    def test_full_selection_has_no_problems(self):
        assignments, problems = sm.match_operations(self.OPS, self.AVAILABLE)
        self.assertEqual(problems, [])
        self.assertEqual(assignments[0]["candidates"], ["P1-WND-01", "P1-WND-02"])
        self.assertEqual(assignments[2]["candidates"], ["WS-CNC"])

    def test_missing_type_and_missing_named_workstation_reported(self):
        selected = {"P1-WND-01": "P1 Coil Winding"}
        _, problems = sm.match_operations(self.OPS, selected)
        self.assertEqual(len(problems), 2)
        self.assertIn("P1 Varnish Impregnation Oven", problems[0])
        self.assertIn("WS-CNC", problems[1])

    def test_operation_without_workstation_or_type(self):
        _, problems = sm.match_operations([{"work_order": "WO-3", "idx": 1, "operation": "X"}], self.AVAILABLE)
        self.assertEqual(len(problems), 1)


if __name__ == "__main__":
    unittest.main()
