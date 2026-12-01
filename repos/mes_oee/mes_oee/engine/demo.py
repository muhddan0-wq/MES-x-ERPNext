"""Generate a labelled demonstration dataset and print its OEE summary.

    python -m mes_oee.engine.demo                     # all scenarios, summary table
    python -m mes_oee.engine.demo --out demo.json     # also write raw events + results

Every event is source=SIMULATED and every serial starts with "SIM", so the data
can never be mistaken for real production. Cycle times are the demonstration
assumptions in demo_config.py.
"""

from __future__ import annotations

import argparse
import json
from datetime import date

from .demo_config import DAY_SHIFT, demo_config
from .service import run_scenario
from .simulator import SCENARIOS

DEMO_LINES = {
    # machine: production plan for the shift (work order placeholders until linked to ERPNext)
    "VM-ASSY-01": [("SIM-WO-DRL", "FG-DRL-01"), ("SIM-WO-RHD", "FG-RHD-01")],
    "VM-ASSY-02": [("SIM-WO-CSW", "FG-CSW-01")],
    "VM-TEST-01": [("SIM-WO-DRL", "FG-DRL-01"), ("SIM-WO-RHD", "FG-RHD-01"), ("SIM-WO-CSW", "FG-CSW-01")],
}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default="2026-12-01")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--out")
    args = ap.parse_args()
    on = date.fromisoformat(args.date)
    cfg = demo_config()
    dump = []
    pct = lambda v: "  n/a" if v is None else f"{v * 100:5.1f}"  # noqa: E731
    print(f"{'machine':<11} {'scenario':<20} {'A%':>5} {'P%':>5} {'Q%':>5} {'OEE%':>5} {'units':>5}  signals")
    for machine, plan in DEMO_LINES.items():
        for sc in SCENARIOS:
            r = run_scenario(machine, plan, sc, DAY_SHIFT, on, cfg, seed=args.seed, changeover_minutes=12)
            o = r["oee"]
            kinds = sorted({s["kind"] for s in r["consistency"]["signals"]})
            print(f"{machine:<11} {sc:<20} {pct(o['availability'])} {pct(o['performance'])} "
                  f"{pct(o['quality'])} {pct(o['oee'])} {o['total_units']:>5}  {', '.join(kinds) or '-'}")
            dump.append({"machine": machine, "scenario": sc, "data_source": "SIMULATED",
                         "assumption": "cycle times are DEMONSTRATION ASSUMPTIONS",
                         "events": [e.to_dict() for e in r["events"]],
                         "oee": o, "consistency": r["consistency"]})
    if args.out:
        with open(args.out, "w") as fh:
            json.dump(dump, fh, indent=1, default=str)
        print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
