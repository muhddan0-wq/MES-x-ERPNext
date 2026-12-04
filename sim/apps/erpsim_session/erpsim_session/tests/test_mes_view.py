"""Unit tests for the MES-facing API helpers (Phase 6). No Frappe needed.

    python -m unittest discover -s sim/apps/erpsim_session/erpsim_session/tests -t sim/apps/erpsim_session -v
"""
import datetime as dt
import random
import unittest

from erpsim_session import mes_view as mv
from erpsim_session import state_machine as sm


class LimitTests(unittest.TestCase):
    def test_missing_gives_default(self):
        self.assertEqual(mv.clamp_limit(None, default=50, maximum=200), 50)
        self.assertEqual(mv.clamp_limit("", default=50, maximum=200), 50)

    def test_integers_in_range_accepted_including_strings(self):
        self.assertEqual(mv.clamp_limit(1, default=50, maximum=200), 1)
        self.assertEqual(mv.clamp_limit("200", default=50, maximum=200), 200)
        self.assertEqual(mv.clamp_limit(" 7 ", default=50, maximum=200), 7)

    def test_out_of_range_is_refused_not_clamped(self):
        for bad in (0, -1, 201, 10**9):
            with self.assertRaises(ValueError, msg=bad):
                mv.clamp_limit(bad, default=50, maximum=200)

    def test_non_integers_are_refused(self):
        for bad in ("abc", "1.5", "1e3", [1], {"a": 1}, True, False):
            with self.assertRaises(ValueError, msg=repr(bad)):
                mv.clamp_limit(bad, default=50, maximum=200)


class CursorTests(unittest.TestCase):
    def test_missing_cursor_is_none(self):
        self.assertIsNone(mv.parse_seq(None, "x"))
        self.assertIsNone(mv.parse_seq("", "x"))

    def test_zero_and_positive_accepted(self):
        self.assertEqual(mv.parse_seq(0, "x"), 0)
        self.assertEqual(mv.parse_seq("42", "x"), 42)

    def test_negative_and_non_integer_refused_with_the_parameter_named(self):
        with self.assertRaisesRegex(ValueError, "machine_after_seq"):
            mv.parse_seq("-1", "machine_after_seq")
        with self.assertRaisesRegex(ValueError, "workflow_after_seq"):
            mv.parse_seq("x", "workflow_after_seq")
        with self.assertRaises(ValueError):
            mv.parse_seq(True, "x")


class StatusFilterTests(unittest.TestCase):
    def test_none_means_all(self):
        self.assertIsNone(mv.validate_status(None))
        self.assertIsNone(mv.validate_status(""))

    def test_every_session_state_accepted_case_insensitively(self):
        for state in sm.STATES:
            self.assertEqual(mv.validate_status(state), state)
            self.assertEqual(mv.validate_status(state.lower()), state)

    def test_unknown_states_refused(self):
        for bad in ("PAUSE", "DONE", "RUNNING;", "'; DROP TABLE", "OFFLINE"):
            with self.assertRaises(ValueError, msg=bad):
                mv.validate_status(bad)


def ev(kind, seq, minute, second=0):
    stamp = dt.datetime(2026, 12, 3, 12, 0, 0) + dt.timedelta(minutes=minute, seconds=second)
    return {"seq": seq, "recorded_at": stamp, "event_id": f"{kind}-{seq}"}


class FeedTests(unittest.TestCase):
    def test_merge_is_chronological_and_tags_kind(self):
        m = [ev("m", 1, 0), ev("m", 2, 5)]
        w = [ev("w", 1, 2), ev("w", 2, 7)]
        feed = mv.merge_feeds(m, w, limit=10)
        self.assertEqual([(e["kind"], e["seq"]) for e in feed],
                         [("machine", 1), ("workflow", 1), ("machine", 2), ("workflow", 2)])

    def test_ties_on_time_break_by_kind_then_seq(self):
        m = [ev("m", 1, 3), ev("m", 2, 3)]
        w = [ev("w", 1, 3)]
        feed = mv.merge_feeds(m, w, limit=10)
        self.assertEqual([(e["kind"], e["seq"]) for e in feed],
                         [("machine", 1), ("machine", 2), ("workflow", 1)])

    def test_limit_keeps_the_earliest_items(self):
        m = [ev("m", i, i) for i in range(1, 6)]
        feed = mv.merge_feeds(m, [], limit=3)
        self.assertEqual([e["seq"] for e in feed], [1, 2, 3])

    def test_inputs_are_not_mutated(self):
        m = [ev("m", 1, 0)]
        mv.merge_feeds(m, [], limit=5)
        self.assertNotIn("kind", m[0])

    def test_cursor_per_table_is_the_highest_seq_returned(self):
        feed = mv.merge_feeds([ev("m", 1, 0), ev("m", 2, 4)], [ev("w", 1, 2)], limit=10)
        self.assertEqual(mv.cursors(feed, None, None), {"machine": 2, "workflow": 1})

    def test_cursor_keeps_the_value_sent_when_nothing_new(self):
        self.assertEqual(mv.cursors([], 7, 3), {"machine": 7, "workflow": 3})
        self.assertEqual(mv.cursors([], None, None), {"machine": 0, "workflow": 0})

    def test_paging_with_cursors_never_skips_or_repeats(self):
        """Random interleavings of two tables, read in pages of random size, must reproduce every event once."""
        rnd = random.Random(20261203)
        for _ in range(200):
            minutes = sorted(rnd.sample(range(0, 500), rnd.randint(0, 40)))
            m, w = [], []
            for t in minutes:  # each event lands in one table; seq counts up within that table, in time order
                (m if rnd.random() < 0.5 else w).append(ev("x", 0, t))
            m = [dict(e, seq=i) for i, e in enumerate(m, start=1)]
            w = [dict(e, seq=i) for i, e in enumerate(w, start=1)]
            everything = mv.merge_feeds(m, w, limit=10**6)
            seen, m_after, w_after = [], None, None
            while True:
                page = mv.merge_feeds(
                    [e for e in m if m_after is None or e["seq"] > m_after],
                    [e for e in w if w_after is None or e["seq"] > w_after],
                    limit=rnd.randint(1, 6))
                if not page:
                    break
                seen += [(e["kind"], e["seq"]) for e in page]
                cur = mv.cursors(page, m_after, w_after)
                m_after, w_after = cur["machine"], cur["workflow"]
            self.assertEqual(seen, [(e["kind"], e["seq"]) for e in everything])


if __name__ == "__main__":
    unittest.main()
