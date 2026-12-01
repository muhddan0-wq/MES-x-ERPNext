# OEE + virtual machine simulation: architecture assessment

Status: **assessment done; backend engine built and tested; UI and ERPNext wiring
blocked.** Written 2026-12-01 by the scheduled "OEE module" task.

## 1. What the brief assumes vs. what this repository contains

The brief describes an *existing AppSmith MES application* with machine-issue
reporting, defect reporting, barcode scanning, and three finished goods
`FG-DRL-01`, `FG-RHD-01`, `FG-CSW-01`. I checked all of these before writing any code:

| Assumed in the brief | Found in this repository | Evidence |
| --- | --- | --- |
| AppSmith MES application | **Not present.** No AppSmith export, page, query or JS object on `main` or on any remote branch (`deployapp`, `fix/fresh-clone-setup`, `schedulerfix`, `test/frappe-v16.latest-update`). | `git grep -il appsmith` on every ref: no hits. The only AppSmith code reachable from this session is `msf4-0/carbon-footprint` (carbon accounting, unrelated). |
| Machine issue reporting | **Not present** as a feature. ERPNext's stock `Issue` doctype exists in the seed DB but has no MES customisation. | `seed/frontend-database.sql.gz` |
| Defect reporting | **Not present** beyond ERPNext's stock `Quality Inspection` doctypes. | seed DB tables |
| Products FG-DRL-01 / FG-RHD-01 / FG-CSW-01 | **Not present.** The seeded site has only `FRM-001`, `GO-KART`, `SEAT-001`. | `tabItem` rows in the seed dump |
| Workstations, downtime records | Tables exist (`tabWorkstation`, `tabDowntime Entry`) but are **empty** in the seed. | seed dump |

So the UI half of the brief cannot be built "as a native extension of the
current AppSmith application" from this repository. Building a new AppSmith app
here would break two explicit rules of the brief ("do not create a separate
application", "do not create disconnected demo data"). **That part was not done.**

## 2. What can be reused

| Need | Reuse | Where |
| --- | --- | --- |
| Machines | ERPNext **Workstation** (+ Workstation Working Hour for shift hours) | erpnext core |
| Product ↔ order ↔ BOM | **Work Order**, **BOM**, **Job Card** (Job Card time logs already carry operator + workstation + qty) | erpnext core; demo data via `scheduler/` + `seed_planner_demo.py` |
| Operator | **Employee** on Job Card time logs | erpnext core |
| Downtime (manual) | **Downtime Entry** (workstation, from/to time, stop reason) — read by the engine as `DowntimeRecord(source=MANUAL)` | erpnext core |
| Quality | **Quality Inspection** (accepted/rejected, readings) | erpnext core |
| Unit identity / scanning | **Serial No** + `item_tracking` (`Tracked Item`, QR/barcode, scan popup) + `barcode_shrdc` | `repos/item_tracking`, `repos/barcode-shrdc-v16-fixed` |
| Production output | **Stock Entry (Manufacture)** against the Work Order; `item_tracking` already hooks `Stock Entry.on_submit` | `repos/item_tracking/item_tracking/hooks.py` |
| Dashboards | Metabase (already embedded at `/metabase`) for historical trend charts | `repos/metabase_integration` |
| Planner UI conventions | `scheduler/` (React + Node, ERPNext REST) | `scheduler/` |

## 3. What had to be developed

1. **A framework-free OEE engine** (`repos/mes_oee/mes_oee/engine/`) — **done, tested.**
   It is the single code path for SIMULATED, MANUAL and AUTOMATED events.
2. **A virtual machine simulator** that only emits events — **done, tested.**
3. **Consistency analytics / SPC** — **done, tested.**
4. Frappe doctypes + whitelisted API around the engine — **designed (below), not built.**
   Needs a running bench to verify, and the target app to be confirmed.
5. UI (configuration, simulator, dashboard, monitoring, performance screens) —
   **not built**: the AppSmith app it must extend is not in this repository.

## 4. Engine design (built)

```
 simulator.VirtualMachine ─┐
 operator forms (MANUAL) ──┼──► events.MachineEvent ──► events.normalise ──► calc.calculate_oee ──► OEEResult
 PLC / gateway (AUTOMATED)─┘          (raw, kept)        dedupe, reject      timeline by precedence     + issues
 ERPNext Downtime Entry ───────────► calc.DowntimeRecord ─────────────────────┘            │
                                                                                          ▼
                                                                 spc.consistency_report (warnings only)
```

### Calculation rules

* Seconds everywhere. `Availability = Operating / Planned Production Time`,
  `Performance = Σ(ideal_ct_i × units_i) / Operating`, `Quality = good / total`,
  `OEE = A × P × Q`. The tests also check `OEE = fully productive time / PPT`.
* The shift window is split into segments, each with exactly one category, by
  precedence: **planned break > planned downtime > unplanned downtime > running >
  stopped-without-reason > unknown**. Overlapping downtime is therefore counted once.
* **Planned breaks** come from the shift and are never a loss, whatever the machine reports.
* **Downtime rules** decide planned vs unplanned per reason. Reasons without a
  rule are unplanned — nothing (changeover, maintenance) is excluded by default. A
  rule can cap the planned allowance per occurrence (e.g. changeover 15 min: a
  25 min changeover is 15 min planned + 10 min loss, flagged).
* **Ideal cycle time** is looked up per *machine + item + date* (effective-dated),
  so mixed-product runs use each product's own standard.
* **Never capped / never invented:** performance > 100 % is returned as-is and
  flagged `PERFORMANCE_ABOVE_100`; a missing standard gives `performance = None`
  with `MISSING_IDEAL_CYCLE_TIME`.
* **Data quality** flags: `DUPLICATE_EVENT` (by id or content), `MISSING_TIMESTAMP`
  (excluded), `INCOMPLETE_RUN`/`PARTIAL_WINDOW` (calculated up to `as_of`; time after
  it is not counted as loss), `OVERLAPPING_DOWNTIME`, `DOWNTIME_WHILE_RUNNING`,
  `UNITS_OUTSIDE_RUNNING`, `UNKNOWN_STATE_TIME`, `OPEN_DOWNTIME`, `RUN_NOT_CLOSED`.
* Raw events are the source of truth; recalculation is deterministic (tested).

### Consistency analytics

Cycle-time mean/min/max/σ/CV per item; X-bar/R chart on actual÷ideal ratios
(subgroups of 5, so product mix and the skew of cycle times don't cause false
alarms); I-MR chart utility; Nelson rules 1–3; p-chart for defect rate per period;
unplanned stops per operating hour; recurring reasons; output fluctuation
normalised by running time and product standard. Nothing is evaluated below
`min_observations` (25 subgroups / 5 periods by default). Every output is a
`STATISTICAL_WARNING`; `CONFIRMED_FAULT` only comes from a referenced machine-issue
record. Even an in-control process gives a false alarm now and then (about 1 in
370 points per limit rule), so a warning is an invitation to look, not a verdict.

### Simulator

Seeded and simulated-time (stepped by `advance`), so a backend job can run it in
real time or fast-forward a shift. Commands: start, stop (optional reason, e.g.
changeover), pause, resume, set speed, trigger breakdown, record maintenance.
Parameters: speed factor, cycle variation, defect rate, MTBF/MTTR, micro-stops,
recurring issue, speed drift. Scenarios: `perfect`, `frequent_breakdowns`, `slow`,
`high_defect`, `unstable`. Every event is `source=SIMULATED` with an id prefixed
`SIM…`; every unit gets a `SIM-…` serial, its `run_id` and its `work_order`.

### Demonstration assumptions

`demo_config.py` — **all cycle times are DEMONSTRATION ASSUMPTIONS**
(`is_assumption=True`), machine names `VM-ASSY-01`, `VM-ASSY-02`, `VM-TEST-01` are
placeholders until mapped to Workstations:

| Machine | FG-DRL-01 | FG-RHD-01 | FG-CSW-01 |
| --- | --- | --- | --- |
| VM-ASSY-01 | 48 s | 75 s | — |
| VM-ASSY-02 | — | 70 s | 110 s |
| VM-TEST-01 | 30 s | 30 s | 40 s |

Day shift 08:00–16:30, breaks 10:00–10:15, 12:30–13:00, 15:00–15:15. Rules:
Planned Maintenance / No Work Scheduled planned; Changeover planned up to 15 min;
everything else unplanned.

## 5. Proposed data architecture (to build once the target app is confirmed)

Separate stores, raw records kept so history can be recalculated:

| Layer | Doctype (proposed) | Key fields |
| --- | --- | --- |
| Machine configuration | `OEE Machine` (1:1 Workstation) | workstation, target OEE/A/P/Q, simulator_enabled, data_source default |
| | `OEE Cycle Standard` | workstation, item, ideal_cycle_time_s, effective_from/to, is_assumption, note |
| | `OEE Shift` (+ child `OEE Planned Break`) | start/end, breaks, effective_from/to |
| | `OEE Downtime Rule` | reason, planned, max_planned_minutes, category |
| Production runs | `Production Run` | workstation, work_order, job_card, item, operator (Employee), start/end, status, data_source |
| Machine status events | `Machine Event` (append-only, insert-only) | event_id (unique), workstation, run, ts, event_type, state, reason, payload JSON, data_source |
| Downtime records | ERPNext `Downtime Entry` (+ custom fields run, data_source, planned) | |
| Production output | `Machine Event` UNIT rows → rolled into Job Card time logs / Stock Entry (Manufacture) | serial_no, good, defect_code |
| Quality records | ERPNext `Quality Inspection` (reference: Production Run / Serial No) | |
| Cycle observations | derived from UNIT events (not stored twice) | |
| OEE summaries | `OEE Summary` (cache, rebuildable) | workstation, shift, date, item, A/P/Q/OEE, flags JSON, engine_version |

API (whitelisted, all calculations server-side): `mes_oee.api.sim_command`,
`mes_oee.api.record_event`, `mes_oee.api.get_oee(workstation, from, to, item, work_order, shift)`,
`mes_oee.api.get_consistency(...)`, `mes_oee.api.machine_status()`. The UI only
renders what these return.

To avoid entering things twice: a defective UNIT event with a defect code
pre-fills the Quality Inspection; a breakdown event pre-fills the machine-issue
record; a scan of a serial resolves to its Production Run → Work Order.

## 6. Open questions for the owner

1. **Where is the AppSmith MES application?** Repository URL or export (JSON) needed
   — it is not in `msf4-0/erpnext-v16-integrations-demo`.
2. Where do `FG-DRL-01`, `FG-RHD-01`, `FG-CSW-01` live (which site / seed)? Should they
   be added to this repo's seed, or does the MES use a different ERPNext site?
3. Which Workstations should the three virtual machines map to?
4. Should the doctypes live in a new Frappe app (`mes_oee`) or in an existing app
   (e.g. `item_tracking`)?

## 7. How to verify

```bash
cd repos/mes_oee
python3 -m unittest discover -s tests -v      # 35 tests, hand-calculated expectations
python3 -m mes_oee.engine.demo                 # all 5 scenarios x 3 machines, all 3 products
```
