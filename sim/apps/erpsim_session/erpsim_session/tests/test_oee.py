"""Unit tests for Phase 9: simulator data -> the unchanged mes_oee engine (oee_feed), the loss buckets, and the
rule-based analytics and suggestions (oee_insights). No Frappe needed; the engine is imported from repos/mes_oee.

    python -m unittest discover -s sim/apps/erpsim_session/erpsim_session/tests -t sim/apps/erpsim_session -v

The hand-computed scenario (one machine, 08:00-10:00 of simulated time, 30 min setup allowance):
  08:00 IDLE/session_start (planned)   08:10 SETUP/changeover (40 min: 30 planned + 10 loss)
  08:50 RUNNING                        09:15 produce 7 good + 1 rejected
  09:20 DOWN/major_breakdown (10 min)  09:30 REPAIRING (5 min)
  09:35 RUNNING                        09:50 produce 9 good + 1 rejected
  09:55 IDLE/job_complete (unplanned)  10:00 window end
  Job Card: time_required 40 min for 20 units -> ideal cycle time 120 s.
By hand: planned production time = 7200 - 600 - 1800 = 4800 s; operating = 1800 + 1200 = 3000 s;
  A = 3000 / 4800 = 0.625; P = 18 x 120 / 3000 = 0.72; Q = 16 / 18; OEE = 0.625 x 0.72 x 16/18 = 0.4.
  Losses: setup over allowance 600 s (12.5 points), DOWN 600 s (12.5), REPAIRING 300 s (6.25), IDLE/job_complete
  300 s (6.25), speed 3000 - 2160 = 840 s (17.5), quality 2160 x 2/18 = 240 s (5); 40 + 60 = 100 points.
"""
import copy
import datetime as dt
import random
import sys
import unittest
from pathlib import Path

from erpsim_session import machine_state as ms
from erpsim_session import mes_view as mv
from erpsim_session import oee_feed as feed
from erpsim_session import oee_insights as ins
from erpsim_session import workflow_rules as wr

REPO = Path(__file__).resolve().parents[5]
sys.path.insert(0, str(REPO / "repos" / "mes_oee"))
from mes_oee import plant  # noqa: E402  (the unchanged engine and the live app's own helpers)
from mes_oee.engine import calc, events as mev  # noqa: E402

ENGINE = (plant, calc, mev)
T0 = dt.datetime(2026, 12, 3, 8, 0, 0)
SID = "SIM-TEST"
WO = "WO-1"
ITEM = "FG-1"


def at(s: float) -> dt.datetime:
    return T0 + dt.timedelta(seconds=s)


def mevent(seq, ws, frm, to, cause, s, **kw):
    return {"seq": seq, "workstation": ws, "from_state": frm, "to_state": to, "cause": cause,
            "sim_elapsed_seconds": s, "sim_time": at(s), "event_id": f"{SID}:{ws}:{seq}", "work_order": WO, **kw}


SCENARIO = [
    mevent(1, "M1", "IDLE", "SETUP", "changeover", 600),
    mevent(2, "M1", "SETUP", "RUNNING", "setup_complete", 3000),
    mevent(3, "M1", "RUNNING", "DOWN", "major_breakdown", 4800),
    mevent(4, "M1", "DOWN", "REPAIRING", "repair_started", 5400),
    mevent(5, "M1", "REPAIRING", "RUNNING", "repair_complete", 5700),
    mevent(6, "M1", "RUNNING", "IDLE", "job_complete", 6900),
]


def produce(n, ws, s, good, rejected, op=1, operation="Op A"):
    return {"event_id": f"{SID}:{WO}:produce:{op}:{n}", "step": "produce", "work_order": WO, "operation_idx": op,
            "operation": operation, "workstation": ws, "qty": good, "rejected_qty": rejected, "sim_time": at(s),
            "sim_elapsed_seconds": s}


PRODUCE = [produce(1, "M1", 4500, 7, 1), produce(2, "M1", 6600, 9, 1)]
JOB_CARDS = [{"name": "JC-1", "workstation": "M1", "production_item": ITEM, "time_required": 40, "for_quantity": 20}]


def export(machine_events, machines=("M1",), end=7200, allowance=30.0):
    """The same shape as machine.oee_events (built with the same machine_state functions)."""
    evs = [ms.initial_oee_event(SID, m, T0) for m in machines]
    for e in machine_events:
        evs.append(ms.oee_event(session=SID, workstation=e["workstation"], event_id=e["event_id"],
                                to_state=e["to_state"], cause=e["cause"], sim_time=e["sim_time"], source="MANUAL",
                                work_order=e.get("work_order"), seq=e["seq"]))
    return {"session": SID, "status": "RUNNING", "workstations": list(machines), "window_start": ms._iso(T0),
            "window_end": ms._iso(at(end)), "events": evs, "downtime_rules": ms.oee_downtime_rules(allowance)}


def run(machine_events=SCENARIO, produce_events=PRODUCE, job_cards=JOB_CARDS, machines=("M1",), end=7200,
        allowance=30.0, as_of=None, operations=None):
    out = feed.calculate(ENGINE, export(machine_events, machines, end, allowance), produce_events, {WO: ITEM},
                         job_cards, as_of=as_of)
    until = end if as_of is None else (feed._dt(as_of) - T0).total_seconds()
    evs = [e for e in machine_events if e["sim_elapsed_seconds"] < until]   # as oee.py
    ops = operations if operations is not None else [
        {"work_order": WO, "idx": 1, "operation": "Op A", "workstation": "M1", "good": 16, "rejected": 2}]
    out["analytics"] = ins.analyse(out["stations"], out["plant"], breakdowns=mv.breakdown_episodes(evs, until),
                                   setups=ins.state_episodes(evs, ms.SETUP, until), operations=ops,
                                   allowance_min=allowance)
    return out


# --------------------------------------------------------------------------------------------------
class UnitEventTests(unittest.TestCase):
    def test_one_unit_event_per_unit_with_distinct_payloads(self):
        units, issues = feed.unit_events(PRODUCE, {WO: ITEM}, SID)
        self.assertEqual(len(units), 18)
        self.assertEqual(issues, [])
        self.assertEqual(sum(u["payload"]["good"] for u in units), 16)
        self.assertEqual(len({u["payload"]["serial_no"] for u in units}), 18)
        self.assertEqual(len({u["event_id"] for u in units}), 18)
        u = units[0]
        self.assertEqual((u["machine"], u["event_type"], u["source"], u["run_id"], u["work_order"]),
                         ("M1", "UNIT", "SIMULATED", SID, WO))
        self.assertEqual(u["payload"]["item_code"], ITEM)
        self.assertEqual(u["ts"], at(4500).isoformat())
        # good units first, then the rejects of the same produce event
        self.assertEqual([x["payload"]["good"] for x in units[:8]], [True] * 7 + [False])

    def test_engine_keeps_every_unit_of_one_produce_event(self):
        units, _ = feed.unit_events([produce(1, "M1", 4500, 5, 0)], {WO: ITEM}, SID)
        evs = [mev.MachineEvent(machine=u["machine"], event_type="UNIT", ts=feed._dt(u["ts"]), source="SIMULATED",
                                payload=u["payload"], event_id=u["event_id"]) for u in units]
        kept, issues = mev.normalise(evs)
        self.assertEqual(len(kept), 5)
        self.assertFalse([i for i in issues if i.code == "DUPLICATE_EVENT"])

    def test_other_steps_ignored_and_bad_rows_flagged(self):
        rows = [{"step": "start_operation", "event_id": "x", "workstation": "M1", "work_order": WO},
                {**produce(9, None, 10, 1, 0)},
                {**produce(8, "M1", 10, 1, 0), "work_order": "WO-UNKNOWN"},
                produce(7, "M1", 10, 2.5, 0)]
        units, issues = feed.unit_events(rows, {WO: ITEM}, SID)
        self.assertEqual(len(units), 2)
        self.assertEqual(sorted(i["code"] for i in issues), ["FRACTIONAL_QTY", "UNIT_WITHOUT_ITEM",
                                                            "UNIT_WITHOUT_MACHINE"])

    def test_negative_quantity_refused(self):
        with self.assertRaises(ValueError):
            feed.unit_events([produce(1, "M1", 10, -1, 0)], {WO: ITEM}, SID)

    def test_job_card_rows_feed_mes_oee_build_config(self):
        rows = feed.job_card_rows(JOB_CARDS + [{"name": "JC-2", "workstation": None, "production_item": ITEM,
                                                "time_required": 5, "for_quantity": 1}])
        self.assertEqual(len(rows), 1)
        cfg, sources = plant.build_config({}, [], [], rows)
        self.assertEqual(cfg.cycle_standards[0].ideal_cycle_time_s, 120.0)
        self.assertEqual(sources[("M1", ITEM)], plant.SRC_BOM)

    def test_routing_time_wins_over_a_shrunk_job_card(self):
        """2026-12-08: a downstream Job Card for 8 (2 lost upstream) keeps time_required for 10 (30 min). The ideal is
        the routing's 180 s, not 225 s, on both sides (the sim feeds mes_oee's build_config)."""
        jc = {"name": "JC-OV", "workstation": "M1", "production_item": ITEM, "time_required": 30, "for_quantity": 8,
              "op_time_mins": 30, "op_qty": wr.operation_qty(10)}
        cfg, sources = plant.build_config({}, [], [], feed.job_card_rows([jc]))
        self.assertEqual(cfg.cycle_standards[0].ideal_cycle_time_s, 180.0)
        self.assertEqual(sources[("M1", ITEM)], plant.SRC_BOM)
        cfg, _ = plant.build_config({}, [], [], feed.job_card_rows([dict(jc, op_time_mins=None)]))
        self.assertEqual(cfg.cycle_standards[0].ideal_cycle_time_s, 225.0)    # the old reading, without the routing

    def test_each_operation_is_measured_against_its_own_routing(self):
        """2026-12-08 (owner: "Yes, per operation"): the scenario's two produce events as two operations of one item on
        M1, routed at 120 s and 60 s. P = (8 x 120 + 10 x 60) / 3000, not 18 x 60 (the fastest) / 3000."""
        jcs = [{"name": "JC-A", "workstation": "M1", "production_item": ITEM, "work_order": WO, "op_idx": 1,
                "time_required": 40, "for_quantity": 20, "op_time_mins": 40, "op_qty": 20},
               {"name": "JC-B", "workstation": "M1", "production_item": ITEM, "work_order": WO, "op_idx": 2,
                "time_required": 20, "for_quantity": 20, "op_time_mins": 20, "op_qty": 20}]
        prod = [produce(1, "M1", 4500, 7, 1, op=1), produce(2, "M1", 6600, 9, 1, op=2, operation="Op B")]
        out = feed.calculate(ENGINE, export(SCENARIO), prod, {WO: ITEM}, jcs)
        st = out["stations"][0]
        self.assertAlmostEqual(st["performance"], (8 * 120 + 10 * 60) / 3000)
        self.assertAlmostEqual(st["items"][ITEM]["ideal_cycle_time_s"], (8 * 120 + 10 * 60) / 18)
        # an OEE Cycle Standard for M1 + the item still applies to both operations
        out = feed.calculate(ENGINE, export(SCENARIO), prod, {WO: ITEM}, jcs,
                             standards=[{"workstation": "M1", "item_code": ITEM, "ideal_cycle_time_s": 90}])
        self.assertAlmostEqual(out["stations"][0]["performance"], 18 * 90 / 3000)

    def test_operation_qty_and_routing_ict_follow_erpnext(self):
        self.assertEqual(wr.operation_qty(10), 10.0)
        self.assertEqual(wr.operation_qty(10, 1, 4), 4.0)                    # semi-finished goods tracked
        self.assertEqual(wr.operation_qty(10, 0, 4), 10.0)
        self.assertEqual(wr.operation_qty(10, 1, 0), 10.0)
        self.assertEqual(wr.routing_ict(30, 10), 180.0)
        self.assertIsNone(wr.routing_ict(0, 10))
        self.assertIsNone(wr.routing_ict(30, 0))

    def test_an_oee_cycle_standard_wins_over_the_routing_time(self):
        cfg, sources = plant.build_config({}, [{"workstation": "M1", "item_code": ITEM, "ideal_cycle_time_s": 90}],
                                          [], feed.job_card_rows(JOB_CARDS))
        self.assertEqual([c.ideal_cycle_time_s for c in cfg.cycle_standards], [90.0])
        self.assertEqual(sources[("M1", ITEM)], plant.SRC_STANDARD)


class HandComputedScenarioTests(unittest.TestCase):
    def setUp(self):
        self.out = run()
        self.s = self.out["stations"][0]
        self.b = self.s["buckets"]

    def test_a_p_q_oee_match_the_hand_computation(self):
        s = self.s
        self.assertAlmostEqual(s["availability"], 0.625, places=9)
        self.assertAlmostEqual(s["performance"], 0.72, places=9)
        self.assertAlmostEqual(s["quality"], 16 / 18, places=9)
        self.assertAlmostEqual(s["oee"], 0.4, places=9)
        self.assertEqual((s["total_units"], s["good_units"], s["rejected_units"]), (18, 16, 2))
        self.assertEqual(s["items"][ITEM]["standard_source"], plant.SRC_BOM)
        self.assertEqual(s["items"][ITEM]["ideal_cycle_time_s"], 120.0)

    def test_engine_called_directly_gives_the_same_result(self):
        """oee_feed.calculate only builds inputs: the engine's own result is identical."""
        ex = export(SCENARIO)
        units, _ = feed.unit_events(PRODUCE, {WO: ITEM}, SID)
        cfg, _ = plant.build_config({}, [], ex["downtime_rules"], feed.job_card_rows(JOB_CARDS))
        evs = [mev.MachineEvent(machine=r["machine"], event_type=r["event_type"], ts=feed._dt(r["ts"]),
                                source=r["source"], payload=r["payload"], event_id=r["event_id"])
               for r in ex["events"] + units]
        r = calc.calculate_oee("M1", T0, at(7200), evs, cfg)
        self.assertEqual((r.availability, r.performance, r.quality, r.oee),
                         (self.s["availability"], self.s["performance"], self.s["quality"], self.s["oee"]))

    def test_time_buckets(self):
        b = self.b
        self.assertEqual(b["all_time_s"], 7200)
        self.assertEqual(b["planned_downtime_s"], 2400)
        self.assertEqual(b["planned_downtime_by_reason_s"], {"SETUP/changeover": 1800, "IDLE/session_start": 600})
        self.assertEqual(b["planned_production_time_s"], 4800)
        self.assertEqual(b["operating_time_s"], 3000)
        self.assertEqual(b["availability_loss_s"], 1800)
        self.assertAlmostEqual(b["speed_loss_s"], 840)
        self.assertAlmostEqual(b["quality_loss_s"], 240)
        self.assertAlmostEqual(b["fully_productive_time_s"], 1920)
        self.assertTrue(b["reconciled"], b["checks"])
        self.assertEqual(set(b["checks"]), {"all_time", "planned_time", "losses", "oee"})

    def test_losses_in_oee_points_add_up_to_100(self):
        pts = {l["reason"]: l["points"] for l in self.b["losses"]}
        self.assertEqual(pts, {"SETUP/changeover (over allowance)": 12.5, "DOWN/major_breakdown": 12.5,
                               "REPAIRING/repair_started": 6.25, "IDLE/job_complete": 6.25,
                               feed.SPEED_LOSS: 17.5, feed.QUALITY_LOSS: 5.0})
        self.assertAlmostEqual(sum(pts.values()) + self.b["oee_points"], 100.0)

    def test_pareto(self):
        p = self.s["pareto"]
        self.assertEqual(p[0], {"reason": feed.SPEED_LOSS, "kind": "performance", "minutes": 14.0, "points": 17.5,
                                "cum_pct": 29.2})
        self.assertEqual([r["reason"] for r in p[1:3]], ["DOWN/major_breakdown", "SETUP/changeover (over allowance)"])
        self.assertEqual(p[-1]["cum_pct"], 100.0)

    def test_plant_equals_the_single_station(self):
        pl = self.out["plant"]
        self.assertAlmostEqual(pl["oee"], 0.4)
        self.assertTrue(pl["buckets"]["reconciled"])

    def test_analytics(self):
        a = self.out["analytics"]
        self.assertEqual(a["worst_machine"]["workstation"], "M1")
        self.assertEqual(a["worst_machine"]["biggest_loss"], {"group": "breakdown", "label": "Breakdowns",
                                                              "minutes": 15.0, "points": 18.75})
        r = a["reliability"][0]
        self.assertEqual((r["failures"], r["closed"], r["mttr_min"], r["mean_wait_min"], r["mtbf_min"]),
                         (1, 1, 15.0, 10.0, 50.0))
        st = a["setup"][0]
        self.assertEqual((st["setups"], st["setup_min"], st["share_pct"], st["over_allowance"], st["loss_min"],
                          st["points"]), (1, 40.0, 33.3, 1, 10.0, 12.5))
        self.assertEqual(a["quality_hotspot"]["reject_rate_pct"], 11.1)
        top = a["top_losses"][0]
        self.assertEqual((top["reason"], top["points"], top["share_of_lost_pct"]), (feed.SPEED_LOSS, 17.5, 29.2))

    def test_suggestions_are_ordered_and_cite_their_figures(self):
        sug = self.out["analytics"]["suggestions"]
        self.assertEqual([(x["rule"], x["points"]) for x in sug],
                         [("BREAKDOWNS", 18.75), ("SPEED", 17.5), ("SETUP", 12.5), ("UNPLANNED_IDLE", 6.25),
                          ("QUALITY", 5.0)])
        b = sug[0]
        self.assertIn("18.8 OEE points (18.8 plant points)", b["message"])
        self.assertEqual(b["plant_points"], 18.75)
        self.assertIn("MTTR 15 min", b["message"])
        self.assertIn("MTBF 50.0 min", b["message"])
        self.assertIn("10 of 15 min was waiting for repair", b["action"])
        self.assertIn("review the repair procedure", b["action"])
        self.assertEqual(b["figures"]["mttr_min"], 15.0)
        self.assertIn("167 s/unit against ideal FG-1 120 s", sug[1]["message"])
        self.assertIn("40 min in setup = 33.3% of the time", sug[2]["message"])
        self.assertIn("2 of 18 units rejected", sug[4]["message"])
        for x in sug:
            self.assertTrue(x["figures"])
            self.assertEqual(x["text"], f"{x['message']} -> {x['action']}")

    def test_deterministic(self):
        again = run(machine_events=random.Random(7).sample(SCENARIO, len(SCENARIO)),
                    produce_events=list(reversed(PRODUCE)))
        self.assertEqual(again["analytics"], self.out["analytics"])
        self.assertEqual(again["stations"][0]["buckets"], self.b)

    def test_partial_window_cuts_at_as_of(self):
        out = run(as_of=at(4800).isoformat())             # up to the breakdown
        s = out["stations"][0]
        self.assertEqual(s["buckets"]["planned_production_time_s"], 4800 - 600 - 1800)
        self.assertEqual(s["operating_time_s"], 1800)
        self.assertEqual(s["total_units"], 8)
        self.assertAlmostEqual(s["oee"], (1800 / 2400) * (8 * 120 / 1800) * (7 / 8))   # 0.35
        self.assertTrue(s["buckets"]["reconciled"])
        self.assertEqual(out["analytics"]["reliability"], [])


class PlantAndEdgeTests(unittest.TestCase):
    def test_two_machines_plant_from_sums(self):
        m2 = [mevent(11, "M2", "IDLE", "RUNNING", "production_start", 3600),
              mevent(12, "M2", "RUNNING", "STARVED", "material_shortage", 5400),
              mevent(13, "M2", "STARVED", "RUNNING", "material_available", 6300)]
        prod = PRODUCE + [produce(3, "M2", 5000, 10, 0, op=2, operation="Op B"),
                          produce(4, "M2", 7000, 6, 0, op=2, operation="Op B")]
        jcs = JOB_CARDS + [{"name": "JC-2", "workstation": "M2", "production_item": ITEM, "time_required": 30,
                            "for_quantity": 20}]
        ops = [{"work_order": WO, "idx": 1, "operation": "Op A", "workstation": "M1", "good": 16, "rejected": 2},
               {"work_order": WO, "idx": 2, "operation": "Op B", "workstation": "M2", "good": 16, "rejected": 0}]
        out = run(machine_events=SCENARIO + m2, produce_events=prod, job_cards=jcs, machines=("M1", "M2"),
                  operations=ops)
        s2 = next(s for s in out["stations"] if s["workstation"] == "M2")
        # M2: planned = 7200 - 3600 (IDLE/session_start); running 1800 + 900 = 2700; starved 900
        self.assertAlmostEqual(s2["availability"], 2700 / 3600)
        self.assertAlmostEqual(s2["performance"], 16 * 90 / 2700)
        self.assertEqual(s2["quality"], 1.0)
        pl = out["plant"]
        self.assertAlmostEqual(pl["availability"], (3000 + 2700) / (4800 + 3600))
        self.assertAlmostEqual(pl["performance"], (18 * 120 + 16 * 90) / (3000 + 2700))
        self.assertAlmostEqual(pl["quality"], 32 / 34)
        self.assertTrue(pl["buckets"]["reconciled"], pl["buckets"]["checks"])
        self.assertAlmostEqual(sum(l["points"] for l in pl["buckets"]["losses"]) + pl["buckets"]["oee_points"], 100,
                               places=4)
        sug = out["analytics"]["suggestions"]
        rules = [(x["rule"], x["workstation"]) for x in sug]
        self.assertIn(("STARVED", "M2"), rules)
        # ranked by plant points (loss seconds / plant planned time 8400 s), not by each machine's own points
        st = next(x for x in sug if x["rule"] == "STARVED")
        self.assertEqual((st["points"], st["plant_points"]), (25.0, round(100 * 900 / 8400, 2)))
        pp = [x["plant_points"] for x in sug if x["plant_points"] is not None]
        self.assertEqual(pp, sorted(pp, reverse=True))
        self.assertEqual(out["analytics"]["worst_machine"]["workstation"], "M1")

    def test_missing_ideal_cycle_time_gives_null_and_a_data_suggestion(self):
        out = run(job_cards=[])
        s = out["stations"][0]
        self.assertIsNone(s["performance"])
        self.assertIsNone(s["oee"])
        self.assertIsNone(s["buckets"]["speed_loss_s"])
        self.assertTrue(s["buckets"]["reconciled"])            # time buckets still add up
        self.assertIn("MISSING_IDEAL_CYCLE_TIME", {i["code"] for i in s["issues"]})
        self.assertEqual(out["analytics"]["suggestions"][-1]["rule"], "MISSING_IDEAL_CYCLE_TIME")

    def test_performance_over_100_is_flagged_not_capped(self):
        out = run(job_cards=[{**JOB_CARDS[0], "time_required": 200}])    # 600 s ideal -> P = 18 x 600 / 3000
        s = out["stations"][0]
        self.assertAlmostEqual(s["performance"], 3.6)
        self.assertLess(s["buckets"]["speed_loss_s"], 0)
        self.assertNotIn(feed.SPEED_LOSS, [p["reason"] for p in s["pareto"]])
        rules = [x["rule"] for x in out["analytics"]["suggestions"]]
        self.assertIn("PERFORMANCE_OVER_100", rules)
        self.assertNotIn("SPEED", rules)

    def test_setup_within_allowance_is_no_loss(self):
        out = run(allowance=45.0)
        s = out["stations"][0]
        self.assertEqual(s["buckets"]["planned_downtime_by_reason_s"]["SETUP/changeover"], 2400)
        self.assertNotIn("SETUP", [x["rule"] for x in out["analytics"]["suggestions"]])
        self.assertEqual(out["analytics"]["setup"][0]["over_allowance"], 0)

    def test_small_losses_make_no_suggestion(self):
        st = copy.deepcopy(run()["stations"])
        for l in st[0]["buckets"]["losses"]:
            l["points"] = 0.4
        sug = ins.suggestions(st, {}, [], [], [], 30)
        self.assertEqual(sug, [])


class ReconciliationTests(unittest.TestCase):
    def test_erp_quantities_use_the_upstream_loss_rule(self):
        ops = [{"workstation": "M1", "job_card": "JC-1", "input_qty": 5, "good": 4, "rejected": 1},
               {"workstation": "M2", "job_card": "JC-2", "input_qty": 4, "good": 4, "rejected": 0},
               {"workstation": "M3", "job_card": "JC-3", "input_qty": 4, "good": 0, "rejected": 0}]
        jcs = {"JC-1": {"total_completed_qty": 4, "process_loss_qty": 1, "for_quantity": 5},
               "JC-2": {"total_completed_qty": 4, "process_loss_qty": 1, "for_quantity": 5},
               "JC-3": {"total_completed_qty": 0, "process_loss_qty": 0, "for_quantity": 5}}
        q = feed.erp_quantities(ops, jcs)
        self.assertEqual({k: (v["good"], v["rejected"]) for k, v in q.items()}, {"M1": (4, 1), "M2": (4, 0)})
        st = [{"workstation": "M1", "good_units": 4, "rejected_units": 1},
              {"workstation": "M2", "good_units": 4, "rejected_units": 0},
              {"workstation": "M3", "good_units": 0, "rejected_units": 0}]
        self.assertTrue(feed.reconcile_units(st, q)["match"])
        st[1]["rejected_units"] = 1
        r = feed.reconcile_units(st, q)
        self.assertFalse(r["match"])
        self.assertEqual([x["match"] for x in r["stations"]], [True, False, True])


class InsightHelperTests(unittest.TestCase):
    def test_parse_reason_and_label(self):
        self.assertEqual(ins.parse_reason("SETUP/changeover (over allowance)"), ("SETUP", "changeover", True))
        self.assertEqual(ins.parse_reason("DOWN/major_breakdown"), ("DOWN", "major_breakdown", False))
        self.assertEqual(ins.parse_reason("No machine state"), (None, None, False))
        self.assertEqual(ins.reason_label("DOWN/major_breakdown"), "Down: Major breakdown")
        self.assertEqual(ins.reason_label("QUALITY_HOLD/defect_detected"), "Quality Hold: Defect detected")

    def test_state_episodes(self):
        eps = ins.state_episodes(SCENARIO, "SETUP", 7200)
        self.assertEqual(eps, [{"workstation": "M1", "cause": "changeover", "start": 600, "seconds": 2400,
                                "open": False}])
        open_ = ins.state_episodes(SCENARIO[:1], "SETUP", 1000)
        self.assertEqual(open_[0]["seconds"], 400)
        self.assertTrue(open_[0]["open"])
        idle = ins.state_episodes(SCENARIO, "IDLE", 7200)
        self.assertEqual([(e["cause"], e["seconds"]) for e in idle], [("session_start", 600), ("job_complete", 300)])
        with self.assertRaises(ValueError):
            ins.state_episodes(SCENARIO, "BROKEN", 10)

    def test_worst_machine_none_without_oee(self):
        self.assertIsNone(ins.worst_machine([]))


if __name__ == "__main__":
    unittest.main()
