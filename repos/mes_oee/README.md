# mes_oee — OEE engine and virtual machine simulator

A framework-free Python package (standard library only, Python ≥ 3.10). It holds the
OEE calculation, consistency analytics, and a virtual machine simulator for the MES.
Simulated, manual and future PLC events all go through the same code.

**Not a Frappe app yet.** There are no doctypes, hooks or API endpoints, and no
`.frappe-app` marker. See [`docs/OEE-ARCHITECTURE-ASSESSMENT.md`](../../docs/OEE-ARCHITECTURE-ASSESSMENT.md)
for why, for the proposed doctypes, and for the open questions.

| Module | Purpose |
| --- | --- |
| `engine/events.py` | `MachineEvent`, data-source labels (SIMULATED / MANUAL / AUTOMATED), de-duplication and validation |
| `engine/config.py` | Effective-dated cycle standards, shifts with breaks, downtime rules, targets |
| `engine/calc.py` | `calculate_oee()`: timeline segmentation, A/P/Q/OEE, losses, data-quality issues |
| `engine/spc.py` | Descriptive stats, X-bar/R and I-MR charts, Nelson rules, p-chart, stoppage/recurrence analytics |
| `engine/simulator.py` | `VirtualMachine` + 5 scenarios; emits events only |
| `engine/service.py` | `run_scenario()` / `analyse()`: simulate → events → OEE + consistency |
| `engine/demo_config.py` | **Demonstration assumptions** for FG-DRL-01, FG-RHD-01, FG-CSW-01 |
| `engine/demo.py` | CLI that generates a labelled demo dataset |

```bash
python3 -m unittest discover -s tests -v
python3 -m mes_oee.engine.demo --out /tmp/oee-demo.json
```
