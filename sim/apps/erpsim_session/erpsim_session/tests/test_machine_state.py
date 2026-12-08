"""Unit tests for the machine state engine rules (Phase 4) and the mes_oee conversion (no Frappe needed).

    python -m unittest discover -s sim/apps/erpsim_session/erpsim_session/tests -t sim/apps/erpsim_session -v

The conversion tests import the unchanged mes_oee engine from repos/mes_oee and sim/oee_adapter.py; they are
skipped if this file is not inside the repo checkout.
"""
import datetime as dt
import itertools
import sys
import unittest
from pathlib import Path

from erpsim_session import machine_state as ms

ALL_PAIRS = list(itertools.product(ms.STATES, ms.STATES))

# The documented table (docs/SIMULATOR-PROGRESS.md, Phase 4). Any change to machine_state.TRANSITIONS must
# change this set too.
EXPECTED_ALLOWED = {
    ("RUNNING", "IDLE"), ("RUNNING", "DOWN"), ("RUNNING", "SETUP"), ("RUNNING", "STARVED"),
    ("RUNNING", "BLOCKED"), ("RUNNING", "QUALITY_HOLD"),
    ("IDLE", "RUNNING"), ("IDLE", "SETUP"), ("IDLE", "DOWN"), ("IDLE", "OFFLINE"),
    ("DOWN", "REPAIRING"),
    ("REPAIRING", "RUNNING"), ("REPAIRING", "IDLE"), ("REPAIRING", "DOWN"),
    ("SETUP", "RUNNING"), ("SETUP", "IDLE"), ("SETUP", "DOWN"), ("SETUP", "QUALITY_HOLD"),
    ("STARVED", "RUNNING"), ("STARVED", "IDLE"), ("STARVED", "DOWN"),
    ("BLOCKED", "RUNNING"), ("BLOCKED", "IDLE"), ("BLOCKED", "DOWN"),
    ("QUALITY_HOLD", "RUNNING"), ("QUALITY_HOLD", "IDLE"), ("QUALITY_HOLD", "SETUP"), ("QUALITY_HOLD", "DOWN"),
    ("OFFLINE", "IDLE"),
}


def any_cause(frm, to):
    return sorted(ms.TRANSITIONS[(frm, to)])[0]


class TestStatesAndTable(unittest.TestCase):
    def test_exactly_the_nine_required_states(self):
        self.assertEqual(set(ms.STATES), {"RUNNING", "IDLE", "DOWN", "REPAIRING", "SETUP", "STARVED", "BLOCKED",
                                          "QUALITY_HOLD", "OFFLINE"})
        self.assertIn(ms.INITIAL_STATE, ms.STATES)

    def test_transition_table_is_exactly_the_documented_one(self):
        self.assertEqual(set(ms.TRANSITIONS), EXPECTED_ALLOWED)
        self.assertEqual({(a, b) for a, b in ALL_PAIRS if ms.can_transition(a, b)}, EXPECTED_ALLOWED)

    def test_every_pair_outside_the_table_is_rejected_with_any_cause(self):
        for a, b in ALL_PAIRS:
            if (a, b) in EXPECTED_ALLOWED:
                continue
            for cause in (None, "production_start", "major_breakdown", "repair_complete"):
                with self.assertRaises(ms.MachineTransitionError, msg=f"{a}->{b} ({cause})"):
                    ms.check_transition(a, b, cause)

    def test_same_state_moves_are_rejected(self):
        for s in ms.STATES:
            self.assertFalse(ms.can_transition(s, s))
            with self.assertRaises(ms.MachineTransitionError):
                ms.check_transition(s, s, "production_start")

    def test_every_allowed_move_needs_a_cause_and_only_its_own_causes(self):
        all_causes = set(ms.CAUSE_LABELS)
        for (a, b), causes in ms.TRANSITIONS.items():
            self.assertTrue(causes, f"{a}->{b} has no causes")
            with self.assertRaises(ms.MachineTransitionError):
                ms.check_transition(a, b, None)
            with self.assertRaises(ms.MachineTransitionError):
                ms.check_transition(a, b, "")
            for c in causes:
                ms.check_transition(a, b, c)
            for c in all_causes - causes:
                with self.assertRaises(ms.MachineTransitionError, msg=f"{a}->{b} accepted {c}"):
                    ms.check_transition(a, b, c)

    def test_every_cause_has_a_label(self):
        used = {c for cs in ms.TRANSITIONS.values() for c in cs} | {ms.INITIAL_CAUSE}
        self.assertEqual(used - set(ms.CAUSE_LABELS), set())
        self.assertEqual(set(ms.CAUSE_LABELS) - used, set(), "labels for causes no transition uses")

    def test_unknown_states_rejected(self):
        for a, b in (("RUN", "IDLE"), ("IDLE", "BROKEN"), ("", "IDLE"), ("running", "IDLE")):
            with self.assertRaises(ms.MachineTransitionError):
                ms.check_transition(a, b, "production_start")
        with self.assertRaises(ms.MachineTransitionError):
            ms.allowed_next("NOPE")

    def test_every_state_is_reachable_from_the_initial_state_and_can_return_to_running(self):
        def reach(start, edges):
            seen, todo = {start}, [start]
            while todo:
                s = todo.pop()
                for a, b in edges:
                    if a == s and b not in seen:
                        seen.add(b)
                        todo.append(b)
            return seen
        self.assertEqual(reach(ms.INITIAL_STATE, ms.TRANSITIONS), set(ms.STATES))
        rev = [(b, a) for a, b in ms.TRANSITIONS]
        self.assertEqual(reach(ms.RUNNING, rev), set(ms.STATES), "some state can never get back to RUNNING")

    def test_allowed_next_matches_table(self):
        for s in ms.STATES:
            nxt = ms.allowed_next(s)
            self.assertEqual(set(nxt), {b for a, b in EXPECTED_ALLOWED if a == s})
            for b, causes in nxt.items():
                self.assertEqual(set(causes), set(ms.TRANSITIONS[(s, b)]))


class TestBriefExamples(unittest.TestCase):
    """The four sequences named in the brief are valid; the shortcuts they imply are not."""

    def test_down_repairing_running(self):
        self.assertEqual(ms.replay([("IDLE", "RUNNING", "production_start"), ("RUNNING", "DOWN", "major_breakdown"),
                                    ("DOWN", "REPAIRING", "repair_started"),
                                    ("REPAIRING", "RUNNING", "repair_complete")]), "RUNNING")

    def test_idle_quality_hold_starved_round_trips(self):
        self.assertEqual(ms.replay([
            ("IDLE", "RUNNING", "production_start"),
            ("RUNNING", "IDLE", "operator_break"), ("IDLE", "RUNNING", "operator_returned"),
            ("RUNNING", "QUALITY_HOLD", "defect_detected"), ("QUALITY_HOLD", "RUNNING", "quality_released"),
            ("RUNNING", "STARVED", "material_shortage"), ("STARVED", "RUNNING", "material_available"),
            ("RUNNING", "BLOCKED", "downstream_full"), ("BLOCKED", "RUNNING", "downstream_cleared"),
            ("RUNNING", "SETUP", "changeover"), ("SETUP", "RUNNING", "setup_complete"),
            ("RUNNING", "IDLE", "job_complete"), ("IDLE", "OFFLINE", "shift_end"), ("OFFLINE", "IDLE", "power_on"),
        ]), "IDLE")

    def test_shortcuts_are_refused(self):
        for a, b, c in (("DOWN", "RUNNING", "repair_complete"), ("DOWN", "IDLE", "repair_complete"),
                        ("RUNNING", "REPAIRING", "repair_started"), ("RUNNING", "OFFLINE", "power_off"),
                        ("OFFLINE", "RUNNING", "power_on"), ("DOWN", "OFFLINE", "shift_end"),
                        ("STARVED", "QUALITY_HOLD", "defect_detected"), ("IDLE", "STARVED", "material_shortage")):
            with self.assertRaises(ms.MachineTransitionError, msg=f"{a}->{b}"):
                ms.check_transition(a, b, c)

    def test_replay_rejects_a_broken_chain(self):
        with self.assertRaises(ms.MachineTransitionError):
            ms.replay([("IDLE", "RUNNING", "production_start"), ("IDLE", "SETUP", "changeover")])
        with self.assertRaises(ms.MachineTransitionError):
            ms.replay([("RUNNING", "DOWN", "major_breakdown")])          # initial state is IDLE


class TestEvents(unittest.TestCase):
    def test_event_ids(self):
        for ok in ("a", "evt-1", "SIM-20261203-101010-ABC123:P1-CW-01:0001", "x.y_z:1", "A" * 140):
            self.assertEqual(ms.check_event_id(ok), ok)
        self.assertEqual(ms.check_event_id("  evt-2 "), "evt-2")
        for bad in (None, "", " ", "-lead", "has space", "semi;colon", "A" * 141, "quote'", "slash/x"):
            with self.assertRaises(ms.MachineEventError, msg=repr(bad)):
                ms.check_event_id(bad)

    def test_sources(self):
        self.assertEqual(ms.check_source(None), "MANUAL")
        self.assertEqual(ms.check_source("engine"), "ENGINE")
        with self.assertRaises(ms.MachineEventError):
            ms.check_source("SYSTEM")                    # internal only
        self.assertEqual(ms.check_source("SYSTEM", internal=True), "SYSTEM")
        with self.assertRaises(ms.MachineEventError):
            ms.check_source("PLC")

    def test_event_time_defaults_to_now_and_never_rewinds(self):
        self.assertEqual(ms.event_sim_seconds(None, 100, 250), 250)
        self.assertEqual(ms.event_sim_seconds("", None, 5), 5)
        self.assertEqual(ms.event_sim_seconds(None, 300, 250), 300)   # never before the previous event

    def test_event_time_may_be_placed_between_previous_event_and_now(self):
        self.assertEqual(ms.event_sim_seconds(120, 100, 250), 120)
        self.assertEqual(ms.event_sim_seconds(100, 100, 250), 100)
        self.assertEqual(ms.event_sim_seconds(250.5, 100, 250), 250)  # within tolerance: clamped to now
        for bad in (99.9, -1, 252, "x"):
            with self.assertRaises(ms.MachineEventError, msg=repr(bad)):
                ms.event_sim_seconds(bad, 100, 250)


class TestOeeMapping(unittest.TestCase):
    def test_every_state_maps_onto_one_of_the_four_mes_oee_states(self):
        for s in ms.STATES:
            state4, reason = ms.oee_mapping(s, "x")
            self.assertIn(state4, ("RUNNING", "PAUSED", "DOWN", "STOPPED"))
            self.assertEqual(reason is None, s == "RUNNING")
        self.assertEqual(ms.oee_mapping("DOWN", "major_breakdown"), ("DOWN", "DOWN/major_breakdown"))
        self.assertEqual(ms.oee_mapping("REPAIRING", "repair_started"), ("DOWN", "REPAIRING/repair_started"))
        self.assertEqual(ms.oee_mapping("SETUP", "changeover")[0], "PAUSED")
        self.assertEqual(ms.oee_mapping("OFFLINE", "shift_end")[0], "STOPPED")
        with self.assertRaises(ms.MachineTransitionError):
            ms.oee_mapping("BROKEN", None)

    def test_downtime_rules_cover_every_reason_the_engine_can_emit(self):
        rules = {r["reason"]: r for r in ms.oee_downtime_rules(25)}
        emitted = {ms.oee_reason(to, c) for (_, to), cs in ms.TRANSITIONS.items() if to != "RUNNING" for c in cs}
        emitted.add(ms.oee_reason(ms.INITIAL_STATE, ms.INITIAL_CAUSE))
        self.assertEqual(set(rules), emitted)
        self.assertTrue(rules["SETUP/changeover"]["planned"])
        self.assertEqual(rules["SETUP/changeover"]["max_planned_minutes"], 25)
        self.assertFalse(rules["SETUP/adjustment"]["planned"])
        self.assertTrue(rules["OFFLINE/shift_end"]["planned"])
        self.assertTrue(rules["IDLE/no_work"]["planned"])
        self.assertTrue(rules["IDLE/session_start"]["planned"])
        self.assertFalse(rules["IDLE/operator_break"]["planned"])
        for r in rules.values():
            if r["reason"].split("/")[0] in ("DOWN", "REPAIRING", "STARVED", "BLOCKED", "QUALITY_HOLD"):
                self.assertFalse(r["planned"], r["reason"])

    def test_oee_event_shape(self):
        e = ms.oee_event(session="SIM-1", workstation="P1-CW-01", event_id="e1", to_state="STARVED",
                         cause="material_shortage", sim_time=dt.datetime(2026, 12, 3, 9, 0), source="ENGINE", seq=4)
        self.assertEqual(e["event_type"], "STATE")
        self.assertEqual(e["source"], "SIMULATED")
        self.assertEqual(e["machine"], "P1-CW-01")
        self.assertEqual(e["run_id"], "SIM-1")
        self.assertEqual(e["ts"], "2026-12-03T09:00:00")
        self.assertEqual(e["payload"], {"state": "PAUSED", "reason": "STARVED/material_shortage",
                                        "sim_state": "STARVED", "cause": "material_shortage",
                                        "trigger_source": "ENGINE", "seq": 4})
        init = ms.initial_oee_event("SIM-1", "P1-CW-01", "2026-12-03 08:00:00")
        self.assertEqual(init["payload"]["state"], "STOPPED")
        self.assertEqual(init["ts"], "2026-12-03T08:00:00")
        self.assertEqual(init["event_id"], "SIM-1:init:P1-CW-01")


class TestMesMirror(unittest.TestCase):
    def test_a_breakdown_episode_opens_progresses_and_resolves_one_issue(self):
        self.assertEqual(ms.mirror_action("RUNNING", "DOWN"), "open")
        self.assertEqual(ms.mirror_action("IDLE", "DOWN"), "open")
        self.assertEqual(ms.mirror_action("DOWN", "REPAIRING"), "in_progress")
        self.assertEqual(ms.mirror_action("REPAIRING", "DOWN"), "reopen")
        self.assertEqual(ms.mirror_action("REPAIRING", "RUNNING"), "resolve")
        self.assertEqual(ms.mirror_action("REPAIRING", "IDLE"), "resolve")

    def test_other_moves_do_not_touch_the_mirror(self):
        for (a, b) in ms.TRANSITIONS:
            if "DOWN" not in (a, b) and "REPAIRING" not in (a, b):
                self.assertIsNone(ms.mirror_action(a, b), f"{a}->{b}")

    def test_issue_fields_use_the_mes_options(self):
        mes_types = {"Machine Stalled", "Machine Breakdown", "Mechanical Failure", "Electrical Failure",
                     "Abnormal Noise", "Overheating", "Safety Concern", "Maintenance Required", "Other"}
        for c in ms.FAULTS | {"unknown"}:
            f = ms.issue_fields(c)
            self.assertIn(f["issue_type"], mes_types)
            self.assertIn(f["severity"], {"Low", "Medium", "High", "Critical"})
            self.assertEqual(f["machine_status"], "Completely Down")


REPO = Path(__file__).resolve().parents[5]
HAVE_ENGINE = (REPO / "repos" / "mes_oee" / "mes_oee" / "engine" / "calc.py").is_file() and \
    (REPO / "sim" / "oee_adapter.py").is_file()


@unittest.skipUnless(HAVE_ENGINE, "repos/mes_oee or sim/oee_adapter.py not found next to this app")
class TestMesOeeConversion(unittest.TestCase):
    """Machine events convert into mes_oee MachineEvents and the unchanged engine gives the expected split."""

    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(REPO / "sim"))
        import oee_adapter
        cls.adapter = oee_adapter

    def export(self):
        t = lambda h, m: dt.datetime(2026, 12, 3, h, m)
        steps = [((8, 10), "RUNNING", "production_start"), ((9, 0), "DOWN", "major_breakdown"),
                 ((9, 10), "REPAIRING", "repair_started"), ((9, 30), "RUNNING", "repair_complete"),
                 ((10, 0), "SETUP", "changeover"), ((10, 20), "RUNNING", "setup_complete"),
                 ((11, 0), "STARVED", "material_shortage"), ((11, 15), "RUNNING", "material_available")]
        ms.replay([(a[1], b[1], b[2]) for a, b in zip([(None, "IDLE", None)] + steps, steps)])
        events = [ms.initial_oee_event("SIM-T", "WS-1", t(8, 0))]
        for i, ((h, m), state, cause) in enumerate(steps, 1):
            events.append(ms.oee_event(session="SIM-T", workstation="WS-1", event_id=f"SIM-T-E{i}",
                                       to_state=state, cause=cause, sim_time=t(h, m), seq=i))
        return {"session": "SIM-T", "window_start": t(8, 0).isoformat(), "window_end": t(12, 0).isoformat(),
                "workstations": ["WS-1"], "events": events, "downtime_rules": ms.oee_downtime_rules(30)}

    def test_events_become_mes_oee_machine_events(self):
        evs = self.adapter.to_machine_events(self.export()["events"])
        ev_mod, _, _ = self.adapter.engine()
        self.assertTrue(all(isinstance(e, ev_mod.MachineEvent) for e in evs))
        clean, issues = ev_mod.normalise(evs)
        self.assertEqual(len(clean), 9)
        self.assertEqual(issues, [])

    def test_engine_time_split_matches_hand_calculation(self):
        r = self.adapter.calculate(self.export())["WS-1"]
        # 240 min window. Planned: IDLE/session_start 10 + SETUP/changeover 20 = 30 min.
        # Unplanned: DOWN 10 + REPAIRING 20 + STARVED 15 = 45 min. Running: 50 + 30 + 40 + 45 = 165 min.
        self.assertAlmostEqual(r["all_time_s"], 240 * 60)
        self.assertAlmostEqual(r["planned_downtime_s"], 30 * 60)
        self.assertAlmostEqual(r["planned_production_time_s"], 210 * 60)
        self.assertAlmostEqual(r["unplanned_downtime_s"], 45 * 60)
        self.assertAlmostEqual(r["operating_time_s"], 165 * 60)
        self.assertAlmostEqual(r["availability"], 165 / 210)
        self.assertAlmostEqual(r["downtime_by_reason"]["DOWN/major_breakdown"], 10 * 60)
        self.assertAlmostEqual(r["downtime_by_reason"]["REPAIRING/repair_started"], 20 * 60)
        self.assertAlmostEqual(r["downtime_by_reason"]["STARVED/material_shortage"], 15 * 60)
        self.assertNotIn("DOWNTIME_WITHOUT_REASON", r["issues"])

    def test_setup_over_allowance_becomes_a_loss(self):
        exp = self.export()
        exp["downtime_rules"] = ms.oee_downtime_rules(5)
        r = self.adapter.calculate(exp)["WS-1"]
        self.assertAlmostEqual(r["planned_downtime_s"], (10 + 5) * 60)
        self.assertAlmostEqual(r["unplanned_downtime_s"], (45 + 15) * 60)
        self.assertIn("PLANNED_ALLOWANCE_EXCEEDED", r["issues"])


class TestDowntimeIntervals(unittest.TestCase):
    """ERPNext 16.61 refuses a Downtime Entry with to_time <= from_time ("To Time must be after From Time"):
    zero-length and reversed intervals must be skipped, and an open entry's insert must use a later placeholder."""

    T = dt.datetime(2026, 12, 8, 8, 0, 0)

    def test_real_interval(self):
        self.assertTrue(ms.has_duration(self.T, self.T + dt.timedelta(seconds=1)))
        self.assertTrue(ms.has_duration(self.T, self.T + dt.timedelta(microseconds=1)))
        self.assertTrue(ms.has_duration("2026-12-08 08:00:00", "2026-12-08 08:00:05"))

    def test_zero_length_is_skipped(self):
        self.assertFalse(ms.has_duration(self.T, self.T))
        self.assertFalse(ms.has_duration("2026-12-08 08:00:00", "2026-12-08 08:00:00.000000"))

    def test_reversed_is_skipped(self):
        self.assertFalse(ms.has_duration(self.T, self.T - dt.timedelta(seconds=1)))

    def test_missing_end_or_start(self):
        self.assertFalse(ms.has_duration(self.T, None))
        self.assertFalse(ms.has_duration(None, self.T))
        self.assertFalse(ms.has_duration("", self.T))

    def test_open_placeholder_passes_erpnext_check(self):
        end = ms.open_entry_placeholder_end(self.T)
        self.assertTrue(ms.has_duration(self.T, end))      # what Downtime Entry.validate requires
        self.assertEqual(end - self.T, dt.timedelta(seconds=1))
        self.assertEqual(ms.open_entry_placeholder_end("2026-12-08 08:00:00"), end)

    def test_new_session_never_replays_recorded_time(self):
        now = self.T
        self.assertEqual(ms.default_sim_start(now), now)                        # nothing recorded yet
        self.assertEqual(ms.default_sim_start(now, now - dt.timedelta(hours=1)), now)
        ahead = now + dt.timedelta(hours=12)                                     # a 3600x session ran ahead
        self.assertEqual(ms.default_sim_start(now, ahead), ahead)
        self.assertEqual(ms.default_sim_start(now, "2026-12-08 20:20:25.276485"),
                         dt.datetime(2026, 12, 8, 20, 20, 25, 276485))


if __name__ == "__main__":
    unittest.main()
