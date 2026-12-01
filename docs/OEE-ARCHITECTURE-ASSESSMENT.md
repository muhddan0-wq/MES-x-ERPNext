# OEE + virtual machine simulation: architecture assessment

Status: **engine built and tested; packaged as the Frappe app `mes_oee` with a
whitelisted OEE API built from ERPNext data; the AppSmith Plant Dashboard shows the
engine's A / P / Q / OEE.** Written 2026-12-01 by the scheduled "OEE module" task;
updated the same day when the AppSmith export (`appsmith/app/MES_TEST.json`) arrived.
Sections 1 and 3 describe the state before that; section 8 records what was built
and the decisions taken on the open questions. Not yet verified on a running bench.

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
4. Frappe doctypes + whitelisted API around the engine — **built** (section 8):
   OEE Settings, OEE Cycle Standard, OEE Downtime Rule, `mes_oee.api.get_oee` and
   `get_workstation_oee`. Unit-tested with frappe mocked; not yet run on a bench.
5. UI — **Plant Dashboard done** (AppSmith export now in `appsmith/app/`): OEE card and
   engine A / P / Q. Configuration, simulator, monitoring and performance screens
   are still not built.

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

## 5. Proposed data architecture (partly built; see section 8 for what exists)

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

## 6. Open questions for the owner (answers chosen in section 8.3)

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
python3 -m unittest discover -s tests -v      # engine (35) + ERPNext adapter + API with frappe mocked
python3 -m mes_oee.engine.demo                 # all 5 scenarios x 3 machines, all 3 products
cd ../.. && node appsmith/tools/check_pages.js appsmith/app/MES_TEST.json /tmp/shots
```

## 8. Frappe app and dashboard integration (built 2026-12-01)

### 8.1 What exists

| Piece | Where |
| --- | --- |
| Frappe app scaffolding (`hooks.py`, `modules.txt`, `pyproject.toml`, `.frappe-app`) | `repos/mes_oee/` |
| Doctypes **OEE Settings** (single), **OEE Cycle Standard**, **OEE Downtime Rule** | `mes_oee/mes_oee/doctype/` |
| ERPNext → engine adapter, framework-free | `mes_oee/plant.py` |
| Whitelisted `mes_oee.api.get_oee`, `mes_oee.api.get_workstation_oee` | `mes_oee/api.py` |
| API Server Script `mes_oee_dashboard` (bridge for AppSmith), created on install/migrate | `mes_oee/server_scripts/`, `mes_oee/install.py` |
| Plant Dashboard widget source + export writer | `appsmith/tools/plant_dashboard.js`, `update_plant_dashboard.py` |

Not built from section 5: `OEE Machine`, `OEE Shift`, `Production Run`, `Machine Event`,
`OEE Summary`, and the `sim_command` / `record_event` / `get_consistency` /
`machine_status` endpoints. The ERPNext records below were enough for the dashboard.

### 8.2 How ERPNext data feeds the engine

| Engine input | ERPNext source |
| --- | --- |
| Machine | Workstation |
| Shift window and planned breaks | Workstation **Working Hours** rows for the day: window = first start to last end, gaps = planned breaks. No rows → OEE Settings default shift, or the workstation is skipped. Holiday List days are skipped unless work was logged (then flagged `WORK_ON_HOLIDAY`). |
| Running | Union of **Job Card Time Log** intervals (draft and submitted Job Cards). Overlapping logs count once (`PARALLEL_JOB_CARDS`). An open log runs until now (`OPEN_TIME_LOG`). |
| Not running | Any other time inside the window: an unplanned loss reported as "No job card running". It has the lowest precedence, so a Downtime Entry over the same time wins. |
| Good units | Time log `completed_qty`, spread evenly over the log, so a log that crosses the window edge is split pro rata. Fractional quantities are rounded and flagged. |
| Rejected units | Job Card `process_loss_qty`, placed at the end of the Job Card's last log |
| Downtime | **Downtime Entry** (workstation, from/to time, stop reason) |
| Planned vs unplanned | **OEE Downtime Rule** by stop reason (case-insensitive). No rule = loss. |
| Ideal cycle time | **OEE Cycle Standard** (workstation + item, effective-dated). Fallback, on by default: Job Card `time_required × 60 / for_quantity` (BOM operation time), using the fastest across Job Cards. Every item reports its `standard_source`. |

Multi-day windows run the engine for each workstation and day, then add up the
seconds and units. Ratios are recomputed from those sums, never averaged. The plant
figure is built the same way across workstations. Performance excludes workstations
that ran without any ideal cycle time; they are listed in `performance_excluded` and
flagged `PERFORMANCE_PARTIAL`, and are never treated as 100 %. Availability and
Quality cover all workstations.

### 8.3 Decisions on the open questions

1. **AppSmith app:** found. It is the export in `appsmith/app/MES_TEST.json`.
2. **Products:** no seed changes. The API reads whatever items the site's Job Cards use.
3. **Machines:** any Workstation with working hours, time logs or downtime in the window.
   No mapping table is needed. The `VM-*` demo names stay in the simulator only.
4. **Which app:** a new app, `mes_oee` (this folder), so the engine and its doctypes ship together.
5. **Route from AppSmith:** each page's `onCall` only allows `^/api/method/mes_[a-z_]+$`.
   That allowlist is kept, and the app installs the Server Script `mes_oee_dashboard`, which
   calls `frappe.call("mes_oee.api.get_oee", …)` (allowed in the Server Script sandbox,
   and permission-checked as the caller). Widening the regex was the alternative; it was
   rejected so the security check stays identical on all 9 pages.
6. **Payload:** a second call from the dashboard rather than a merge into `mes_sf_dashboard`,
   which is not in this repository. If the engine call fails, the cards show "–" and the
   error. They never fall back to the old definitions.
7. **Defects:** Quality uses Job Card `process_loss_qty`. Defect reports made through
   `mes_sf_defect` (whose doctype is not in this repository) are still charted from
   `mes_sf_dashboard` but are **not** in Quality unless they also book process loss.
   **To confirm with the owner.**
8. **Machine issues:** `mes_sf_machine_issue` records are not read; only Downtime Entry is.
   **To confirm:** should machine issues also create or feed downtime?
9. **Workstations with production capacity > 1:** running time is the union of logs while
   units add up, so Performance can exceed 100 % (flagged, not capped). **To confirm**
   whether the ideal cycle time should be divided by capacity.
10. Filters by item / work order / shift on `get_oee` are deferred.

### 8.4 Still to check on a real bench

`bench install-app mes_oee` on v16; the Server Script is created (needs
`server_script_enabled`); `frappe.call` from the Server Script returns the payload; the
SQL column names (`production_item`, `process_loss_qty`, `time_required`,
`Workstation Working Hour.enabled`, which is checked at runtime) match v16; figures for
a real day agree with a hand check.
