"""Unit tests for the working calendar (2026-12-08): the generator runs machines only in working time, so the MES's
mes_oee (which measures inside Workstation Working Hours) and the sim console read the same OEE, and Performance stays
at or below 100 %. No Frappe needed.

    python -m unittest discover -s sim/apps/erpsim_session/erpsim_session/tests -t sim/apps/erpsim_session -v
"""
import datetime as dt
import unittest

from erpsim_session import calendar_rules as cr
from erpsim_session import generator_rules as gr
from erpsim_session import machine_state as ms
from erpsim_session import oee_feed as feed
from erpsim_session import workflow_rules as wr
from erpsim_session.tests.test_generator import inputs, machine_timeline, steps_of, wo

H = 3600
ORIGIN = dt.datetime(2026, 12, 12, 7, 0, 0)           # session second 0 = 07:00


def shift(day: int, rows=((8, 12), (13, 17))):
    """A day shift as mes_oee.plant.shift_for_day gives it: first row start .. last row end, gaps as breaks."""
    d = dt.datetime(2026, 12, 12) + dt.timedelta(days=day)
    s = d + dt.timedelta(hours=rows[0][0])
    e = d + dt.timedelta(hours=rows[-1][1])
    brk = [(d + dt.timedelta(hours=a[1]), d + dt.timedelta(hours=b[0]), "Between working hours")
           for a, b in zip(rows, rows[1:])]
    return s, e, brk


def calendar_json(days=5, machines=("M1", "M2", "M3")):
    periods = cr.periods_from_shifts([shift(i) for i in range(days)], ORIGIN)
    return cr.to_json(ORIGIN, {m: periods for m in machines})


class Calendar(unittest.TestCase):
    def test_periods_are_shift_minus_breaks_in_session_seconds(self):
        p = cr.periods_from_shifts([shift(0), shift(1)], ORIGIN)
        self.assertEqual(p, [[1 * H, 5 * H], [6 * H, 10 * H], [25 * H, 29 * H], [30 * H, 34 * H]])

    def test_fractional_origin_never_runs_outside_working_time(self):
        origin = ORIGIN + dt.timedelta(microseconds=974362)
        p = cr.periods_from_shifts([shift(0)], origin)
        for s, e in p:
            self.assertGreaterEqual(origin + dt.timedelta(seconds=s), shift(0)[0])
            self.assertLessEqual(origin + dt.timedelta(seconds=e), shift(0)[1])
        self.assertEqual(p[0], [3600, 4 * H + 3599])         # 08:00:00 rounded up, 12:00:00 rounded down

    def test_json_dedupes_and_round_trips(self):
        j = calendar_json()
        self.assertEqual(len(j["periods"]), 1)
        self.assertEqual(set(j["workstations"]), {"M1", "M2", "M3"})
        cals = cr.from_json(j)
        self.assertTrue(cals["M1"].is_working(2 * H))
        self.assertFalse(cals["M1"].is_working(5.5 * H))      # lunch
        self.assertEqual(cr.from_json(None), {})

    def test_next_work_and_advance_emit_gaps(self):
        c = cr.WorkCalendar([[1 * H, 5 * H], [6 * H, 10 * H], [25 * H, 29 * H]])
        self.assertEqual(c.next_work(0), 1 * H)
        self.assertEqual(c.next_work(5 * H), 6 * H)           # an end is not working time
        gaps = []
        end = c.advance(4 * H, 2 * H, lambda a, b: gaps.append((a, b)))
        self.assertEqual(end, 7 * H)                          # 1 h before lunch + 1 h after
        self.assertEqual(gaps, [(5 * H, 6 * H)])
        gaps.clear()
        self.assertEqual(c.advance(9 * H, 2 * H, lambda a, b: gaps.append((a, b))), 26 * H)
        self.assertEqual(gaps, [(10 * H, 25 * H)])            # overnight
        gaps.clear()
        self.assertEqual(c.advance(4 * H, 1 * H, lambda a, b: gaps.append((a, b))), 5 * H)
        self.assertEqual(gaps, [])                            # ending exactly at the break needs no pause
        with self.assertRaises(cr.CalendarError):
            c.next_work(29 * H)

    def test_setup_is_not_split_by_a_break(self):
        c = cr.WorkCalendar([[1 * H, 5 * H], [6 * H, 10 * H]])
        self.assertEqual(c.start_for(4.5 * H, 20 * 60), 4.5 * H)       # fits before lunch
        self.assertEqual(c.start_for(4.8 * H, 20 * 60), 6 * H)         # would cross lunch: after it
        self.assertEqual(c.start_for(1 * H, 5 * H), 1 * H)             # longer than any period: at a start


def working(cal: cr.WorkCalendar, a: float, b: float) -> bool:
    """True when [a, b) lies inside one working period."""
    p = cal.period_at(a)
    return p is not None and b <= p[1]


class PlannerWithCalendar(unittest.TestCase):
    PARAMS = gr.resolve_params("good_day")

    def plan(self, *wos, params=None, days=5):
        inp = inputs(*wos)
        inp["calendar"] = calendar_json(days)
        return gr.plan(inp, 7, params or self.PARAMS)

    def test_without_a_calendar_the_plan_is_unchanged(self):
        a = gr.plan(inputs(), 7, self.PARAMS)
        b = gr.plan(dict(inputs(), calendar=None), 7, self.PARAMS)
        self.assertEqual(gr.plan_hash(a), gr.plan_hash(b))

    def test_running_and_units_only_in_working_time(self):
        p = self.plan(wo(qty=20), params=gr.resolve_params("breakdown_prone"))
        cal = cr.from_json(calendar_json())["M1"]
        for ws in ("M1", "M2", "M3"):
            tl = machine_timeline(p, ws)
            tl.append((p["end"], "END", None))
            for (a, st, _), (b, _, _) in zip(tl, tl[1:]):
                if st == ms.RUNNING and b > a:
                    self.assertTrue(working(cal, a, b), f"{ws} RUNNING {a}..{b} outside working time")
            for s in steps_of(p, "wf", step=wr.PRODUCE, ws=ws):
                self.assertTrue(cal.is_working(s["at"] - 1), f"{ws} produced at {s['at']} outside working time")
        self.assertTrue([s for s in steps_of(p, "mt") if s["cause"] in (cr.SCHEDULED_BREAK, cr.UNIT_WONT_FIT)],
                        "a 20-unit run must stop for a break")

    def test_breaks_pause_and_resume_in_pairs_and_are_valid_moves(self):
        p = self.plan(wo(qty=20))
        for ws in ("M1", "M2", "M3"):
            tl = machine_timeline(p, ws)
            state = "IDLE"
            for at, to, cause in tl[1:]:
                if state != to:            # the timeline repeats RUNNING at start; the engine only records changes
                    ms.check_transition(state, to, cause)
                state = to
            pauses = [s for s in steps_of(p, "mt", ws=ws) if s["cause"] in (cr.SCHEDULED_BREAK, cr.UNIT_WONT_FIT)]
            resumes = [s for s in steps_of(p, "mt", ws=ws) if s["cause"] == "production_start"]
            self.assertEqual(len(pauses), len(resumes))

    def test_performance_is_the_speed_factor_in_working_time(self):
        """No losses, 90 % speed: units x ideal / running time = 0.9 even when the run crosses lunch and nights."""
        p = self.plan(wo(qty=60, icts=(600,)), params=gr.resolve_params("steady"))
        tl = machine_timeline(p, "M1")
        run = wr.running_seconds([(a, st) for a, st, _ in tl], 0, p["end"])
        units = sum(s["qty"] + s["rejected"] for s in steps_of(p, "wf", step=wr.PRODUCE, ws="M1"))
        self.assertEqual(units, 60)
        self.assertAlmostEqual(units * 600 / run, 0.9, delta=0.002)
        self.assertGreater(p["end"], 24 * H)                   # 60 x 667 s = 11.1 h of running: into day 2

    def test_a_unit_is_never_split_by_a_break(self):
        """2026-12-08 (owner: "Yes, change the sim"): with no stops, every unit runs inside one working period, so the
        Performance of each period (each shift part, each day) is the speed factor and never over 100 %."""
        p = self.plan(wo(qty=60, icts=(600,)), params=gr.resolve_params("steady"))
        cal = cr.from_json(calendar_json())["M1"]
        tl = [(a, st) for a, st, _ in machine_timeline(p, "M1")]
        produced = steps_of(p, "wf", step=wr.PRODUCE, ws="M1")
        self.assertEqual(sum(s["qty"] + s["rejected"] for s in produced), 60)
        seen = 0
        for a, b in cal.periods:
            units = sum(s["qty"] + s["rejected"] for s in produced if a < s["at"] <= b)
            if not units:
                continue
            seen += 1
            run = wr.running_seconds(tl, a, b)
            self.assertAlmostEqual(units * 600 / run, 0.9, delta=0.01, msg=f"period {a}..{b}")
        self.assertGreaterEqual(seen, 3)                        # morning, afternoon, next morning
        waits = [s for s in steps_of(p, "mt", ws="M1") if s["cause"] == cr.UNIT_WONT_FIT]
        self.assertTrue(waits)
        for s in waits:                                         # the wait is working time: an idle loss, not a break
            self.assertTrue(cal.is_working(s["at"]))
        rule = next(r for r in ms.oee_downtime_rules() if r["reason"] == "IDLE/" + cr.UNIT_WONT_FIT)
        self.assertFalse(rule["planned"])
        self.assertIsNone(ms.stop_reason_for("IDLE", cr.UNIT_WONT_FIT))

    def test_operation_starts_in_working_time(self):
        inp = inputs(wo(qty=2))
        inp["t0"] = 0                                          # 07:00, before the shift
        inp["calendar"] = calendar_json()
        p = gr.plan(inp, 7, self.PARAMS)
        first = steps_of(p, "wf", step=wr.START)[0]
        self.assertEqual(first["at"], 1 * H)                   # 08:00

    def test_same_seed_same_plan(self):
        self.assertEqual(gr.plan_hash(self.plan(wo(qty=12))), gr.plan_hash(self.plan(wo(qty=12))))

    def test_past_the_horizon_is_a_generator_error(self):
        with self.assertRaises(gr.GeneratorError):
            self.plan(wo(qty=400, icts=(1800,)), days=1)

    def test_replan_keeps_the_calendar(self):
        p = self.plan(wo(qty=20))
        cal = calendar_json()
        state = {"t0": 2 * H, "epoch": 1, "calendar": cal, "unavailable": {},
                 "work_orders": [dict(wo(qty=20), operations=[dict(o, status=wr.PENDING, ws=None, good=0, rejected=0,
                                                                   input=None, run_s=0.0, hold=None, carry=[])
                                                              for o in wo(qty=20)["operations"]])]}
        r = gr.replan(state, 7, self.PARAMS)
        c = cr.from_json(cal)["M1"]
        for s in steps_of(r, "wf", step=wr.PRODUCE):
            self.assertTrue(c.is_working(s["at"] - 1))
        self.assertTrue(p["steps"])


class FeedWindows(unittest.TestCase):
    def test_shift_windows_are_clipped_to_the_session(self):
        w0, w1 = dt.datetime(2026, 12, 12, 10), dt.datetime(2026, 12, 13, 9)
        wins = feed.windows(w0, w1, [shift(0), shift(1), shift(2)])
        self.assertEqual([(a.hour, b.day, b.hour) for a, b, _ in wins], [(10, 12, 17), (8, 13, 9)])
        self.assertEqual(len(wins[0][2]), 1)                   # the lunch break is kept
        self.assertEqual(feed.windows(w0, w1, None), [(w0, w1, [])])


class Alignment(unittest.TestCase):
    def test_compare(self):
        a = {"availability": 0.8, "performance": 0.9, "quality": 0.95, "oee": 0.684, "total_units": 20}
        self.assertTrue(feed.compare(a, dict(a, availability=0.803))["match"])
        r = feed.compare(a, dict(a, performance=2.25, oee=1.71))
        self.assertFalse(r["match"])
        self.assertTrue(any("above 100" in x for x in r["problems"]))
        self.assertFalse(feed.compare(a, dict(a, total_units=19))["match"])
        self.assertFalse(feed.compare(a, {})["match"])          # the MES has nothing for a machine the sim ran


if __name__ == "__main__":
    unittest.main()
