# MES full-feature roadmap

As of 2026-12-08. This roadmap covers the six MES areas that are only partly built and the order to finish them in.
It builds on [MES-SYSTEM-DOCUMENTATION.md](MES-SYSTEM-DOCUMENTATION.md) (known issues, section 9) and the codebase
audit of 2026-12-08. The phases are F0 to F6, so they do not clash with simulator phases 1–13 or the BIL AI phases.

| Area | Target scope |
|---|---|
| Resource management | Skills, labour and tooling |
| Quality management | Inspections, SPC, NCR and CAPA |
| Maintenance management | Preventive maintenance and asset history |
| Traceability | Complete unit-level genealogy |
| Performance analysis | Fully integrated OEE and loss analysis |
| Production intelligence | Advanced reporting and predictive insights |

---

## 1. Where each area stands, and the target

| Area | Today (audit 2026-12-08) | Target (industry reference) | Phase |
|---|---|---|---|
| **Performance** | Strong `mes_oee` engine, API and Plant Dashboard. In production nothing writes Downtime Entries; defects do not reduce Quality (§9.3); the page shows two A/P/Q definitions (§9.5); the six-loss taxonomy exists only in the sim; 7 of 73 tests fail (§9.8). | Six Big Losses reason tree, ISO 22400-2 KPI set, loss waterfall and Pareto with drill-down, shift reports, a single OEE definition | F0, F1 |
| **Maintenance** | MES Machine Issue (corrective andon, linked to Workstation). MTBF/MTTR exist only in the sim. No PM, no Asset link. | Workstation ↔ Asset; calendar PM and usage-based PM; Machine Issue → Asset Repair; ISO 14224-style failure codes; MTBF/MTTR/MTTA, PM compliance; asset history timeline | F2 |
| **Quality** | MES Defect Report with disposition (a lightweight NCR). `spc.py` engine is not wired to anything. QI checkbox on Assembly Step is not enforced. No Cp/Cpk, no CAPA. | Quality Inspection gating per operation; SPC (X̄-R / I-MR / p / u charts, Western Electric / Nelson rules, Cp/Cpk/Pp/Ppk); full NCR with MRB; 8D CAPA with effectiveness check; FPY / RTY / DPMO | F3 |
| **Resource** | Badge-in and Job Card Time Logs. Operator identity is trusted from the browser (§9.1). No skills, no people shifts, no tooling. | Skills matrix with levels and expiry; qualification gating at job start; attendance and labour cost; tool life counters and calibration blocking | F0 (identity), F4 |
| **Traceability** | MES Material Scan and MES Batch Genealogy are written but never read. Serial / unit resolution exists. | As-built record per serial / batch built during execution; serial-to-serial tree; backward and forward trace; genealogy page and recall drill | F5 |
| **Intelligence** | Dashboards. Rule-based insights exist only in the sim console. bil_ai is at Phase 1. | Report pack and export; insights on production data; anomaly detection (EWMA / CUSUM); predictive PM, risk scores and tool life; bil_ai agents with READ / PREPARE tools | F6 |

## 2. Architecture rules (apply to every phase)

1. **Use ERPNext's own documents first, and add MES DocTypes only to fill gaps.**
   - Use as-is: Quality Inspection (+ Template), Non Conformance / Quality Action, Asset / Asset Maintenance /
     Asset Maintenance Log / Asset Repair, Downtime Entry, Serial No / Batch / Serial and Batch Bundle,
     Shift Type / Employee Checkin (only if HRMS is installed).
   - Build as MES DocTypes: MES CAPA, MES Skill / MES Operator Qualification, MES Tool, MES As-Built,
     MES Failure Code, MES Loss Reason, MES PM Trigger.
2. **Where code goes.**
   - Domain logic that needs real Python goes into a new Frappe app, `repos/mes_ops/`: SPC and Cp/Cpk, MTBF,
     genealogy traversal, qualification and tool gating. It follows the `repos/mes_oee/` layout: a pure `engine/`
     package with no Frappe dependency and its own unit tests, plus a thin whitelisted `api.py`.
   - AppSmith keeps calling only `mes_*` API Server Scripts (`box/erpnext/server_scripts/`). Those scripts stay thin
     wrappers.
   - New DocTypes and custom fields go through `box/setup/mes_schema.py`, so `box/setup/mesbox.py` stays one
     installer that can be re-run safely.
3. **Truth first.** KPIs come from events captured during execution, never from after-the-fact entry. Engines report
   data-quality codes and never cap or invent values.
4. **The simulator stays out of the MES.** The sim gains writers for each new event type (QI readings, tool cycles,
   PM, qualifications, serial builds), so the sim MES on 8082 can show them. No sim controls go into MES pages.
5. **One session per phase**, started from a `docs/START-PHASE-F*.md` handover. Each phase is built and verified on
   the sim stack (ERPNext 8010, MES 8082). Live (8000 / 8081) is never written to. Nothing is committed unless the
   owner asks.
6. **`repos/mes_oee` definitions change only with the owner's approval.** Every phase that changes how OEE is
   calculated lists the change as an owner decision, with a recommended option.

## 3. Phases, in dependency order

```
F0 Data truth ──► F1 Performance ──► F2 Maintenance ──┐
                         │                            ├─► F5 Traceability ──► F6 Intelligence
                         └──► F3 Quality ──► F4 Resource ┘
```
- F1 provides the cycle counts that usage-based PM (F2) and tool life (F4) both use.
- F3's QI results and F4's tools and qualifications are inputs to F5's as-built record.
- F6 reads everything.

### F0 — Data truth foundations
Every later KPI depends on correct events, so this phase comes first.
- **Downtime Entries in production.** The andon (`mes_sf_machine_issue`) opens an ERPNext Downtime Entry and closes
  it when the issue is resolved. `stop_reason` maps through OEE Downtime Rule.
- **Operator identity from the server (§9.1).** The server takes the operator from the session, never from the
  request body.
- **Defects count in Quality (§9.3).** Reject quantities from MES Defect Report feed OEE Quality, and the
  planned-quantity shortfall stops counting as scrap. *Owner decision.*
- **One A/P/Q on the Plant Dashboard (§9.5).** Rename the plant view's figures, or move it to `mes_oee`.
  *Owner decision.*
- **Fix the 7 failing `mes_oee` tests (§9.8)** and remove the engine's dependency on the simulator clock (§9.7).
- **Reconcile MES Deviation and MES Recipe.** The live site has them (PHASE-0-AUDIT §4) but `mes_schema.py` does not.

**Acceptance:** an andon in the sim MES produces a Downtime Entry that `get_oee` counts. A reported reject lowers
Quality. `mes_oee` tests are 100 % green. The Plant Dashboard never labels two different measures with the same name.

### F1 — Performance analysis (full OEE and loss analysis)
- **Loss reason tree.** MES Loss Reason has three levels (Six Big Loss → category → reason) and maps Downtime Entry
  `stop_reason` onto the six losses:
  1. Breakdowns
  2. Setup and adjustment
  3. Minor stops / idling (stops shorter than a threshold set in OEE Settings)
  4. Reduced speed (actual cycle vs. OEE Cycle Standard)
  5. Process defects
  6. Startup / reduced yield (scrap inside the post-changeover window)
- **Move loss grouping into the engine.** Port `loss_groups` from
  `sim/apps/erpsim_session/erpsim_session/oee_insights.py` into `repos/mes_oee/mes_oee/engine/` as a pure function,
  so production and sim use the same code.
- **ISO 22400-2 KPI subset** in `engine/kpi.py`, each formula documented with its time elements (PBT, POT, APT, PDOT,
  ADOT): OEE index, availability, effectiveness, quality ratio, allocation ratio, throughput rate, utilisation
  efficiency, NEE, scrap ratio, first-pass yield, setup ratio.
- **Plant Dashboard**:
  - loss waterfall (planned time → availability loss → performance loss → quality loss → good output)
  - Pareto by reason, with drill-down to individual events
  - trend by shift / day / week
  - roll-up from machine to line to plant
- **Shift-end report** endpoint.
- **Edge/PLC.** Real machine signals stay in [EDGE-OEE-PLAN.md](EDGE-OEE-PLAN.md). The engine reads machine state
  from Downtime Entry, so edge devices can plug in later without engine changes.

**Acceptance:** the sim session's six-loss breakdown matches the sim console within the explained differences (the
Phase 11 check). KPI unit tests match hand-worked examples. Drill-down from any Pareto bar reaches the source
Downtime Entries.

### F2 — Maintenance management
- **Assets.** Custom field `Workstation.custom_asset`. MES Machine Issue carries the Asset.
- **Preventive maintenance**:
  - Calendar PM: ERPNext Asset Maintenance tasks.
  - Usage-based PM: MES PM Trigger (asset, counter type = cycles / run-hours / good units, interval, last done).
    Counters advance from Job Card completions.
  - A daily scheduler raises Asset Maintenance Logs when a trigger is due.
  - PM windows block capacity on the Schedule Board.
- **Corrective work.** Resolving a Machine Issue, or one at "Completely Down", creates an Asset Repair with downtime
  and spares (a Material Issue Stock Entry).
- **Failure coding (ISO 14224-lite).** MES Failure Code (failure mode, mechanism, cause, maintenance action) is
  required when a Machine Issue is closed.
- **KPIs:** MTBF, MTTR, MTTA (from `acknowledged_at`), PM compliance %, planned vs. reactive ratio, backlog.
- **Maintenance page and asset history.** One timeline per asset shows issues, repairs, PM logs, downtime and parts.

**Acceptance:**
- In a sim session, a PM trigger fires on the cycle count and a breakdown becomes an Asset Repair with a failure code.
- MTBF/MTTR equal the sim console's figures.
- The asset timeline shows all of these events.

### F3 — Quality management
- **Inspections.**
  - A Quality Inspection Template is bound to an Assembly Step or BOM Operation.
  - With the step's `quality_inspection` flag set, the Job Card cannot complete until there is a submitted, Accepted
    QI.
  - Sampling plans: first-off, every N units, last-off.
  - A shopfloor inspection form takes numeric readings and photos.
  - Out-of-spec readings raise an MES Defect Report automatically.
- **SPC.** Wire `mes_oee/engine/spc.py`, then extend it in `mes_ops`.
  - Charts: X̄-R, X̄-S and I-MR for QI readings; p, np, c and u for attribute defects.
  - Rules: all eight Western Electric / Nelson rules, switchable per characteristic.
  - Control limits come from a frozen baseline period and are not recalculated live.
  - Cp / Cpk / Pp / Ppk are shown only when the process is in control. Targets: 1.33 for serial production, 1.67 for
    critical characteristics.
  - A rule breach raises an alert and can hold the job (configurable).
  - SPC runs on real measured readings, not on the synthetic unit timestamps (§9.4).
- **NCR.** MES Defect Report becomes a full NCR:
  - containment actions
  - MRB review with role-based sign-off
  - cost of poor quality
  - supplier link
  - quarantine Stock Entry to a hold warehouse
  - A summary syncs to ERPNext Non Conformance.
- **CAPA.** MES CAPA follows 8D (D0–D8):
  - team
  - 5W2H problem statement
  - containment
  - root cause (5-Why and Ishikawa child tables)
  - corrective and preventive actions, with owners and due dates
  - verification
  - an effectiveness check N days later; the CAPA closes only when it passes
  - Raised from an NCR, a Machine Issue, an SPC breach or a customer complaint.
- **KPIs:** FPY, RTY, DPMO, scrap and rework cost, NCR ageing, CAPA on-time %.

**Acceptance:**
- A QI-flagged step blocks completion until an Accepted QI exists.
- A seeded drift trips the right Nelson rule.
- Cpk matches a textbook dataset.
- An NCR → CAPA → effectiveness check runs end to end.

### F4 — Resource management (skills, labour, tooling)
- **Skills.**
  - MES Skill, with levels 1 trainee, 2 supervised, 3 qualified, 4 trainer.
  - MES Operator Qualification: employee, skill, level, certified on, expires on, evidence attachment, assessor, and
    full history.
  - The required skill and level are set on the Workstation, BOM Operation or Assembly Step.
- **Gating.** Badge-in and job start refuse an operator who is unqualified or whose certificate has expired. The
  refusal gives a clear reason. A supervisor override is possible and is logged.
- **Expiry.** Notifications go out 30, 7 and 0 days before expiry. A skills matrix page shows a heat map of
  operator × skill.
- **Labour.**
  - Badge-in/out writes an Employee Checkin if HRMS is installed, otherwise an MES Shift Log.
  - People shifts.
  - Direct vs. indirect time.
  - Labour cost = Job Card Time Log × rate.
  - Worker efficiency (ISO 22400).
- **Tooling.** ISA-95 does not model tools, so they are modelled as equipment. MES Tool has:
  - type, serial and status
  - the workstation it is mounted on
  - up to three life counters (cycles, units, hours), each with a maximum and a warning %
  - calibration interval and due date
  - mount / unmount history
- **Tool usage and blocking.**
  - Counters advance on Job Card progress.
  - A job cannot start with a required tool that is missing, worn out or overdue for calibration. Gauges are checked
    the same way before QI readings are accepted.
  - A tool change is recorded as a setup loss (F1). Regrinding or replacing a tool goes through PM (F2).

**Acceptance:**
- An unqualified operator is blocked, and an override is logged.
- An expiring certificate notifies its owner.
- Tool life goes down with output.
- A worn-out tool or a gauge overdue for calibration blocks start.
- Labour cost appears per work order.

### F5 — Traceability (complete unit-level genealogy)
- **As-built record.** MES As-Built, one per finished serial or batch, is built during execution, never afterwards.
  It holds:
  - consumed component serials and batches (scan-to-bind, from MES Material Scan)
  - operator and their qualification level
  - workstation and asset
  - tools used
  - QI results and SPC state
  - assembly-workflow step version
  - deviations, NCRs and timestamps
- **Serial-to-serial tree.** Sub-assembly serials link recursively. Unit-level and lot-level records live in one
  model. Serial and Batch Bundle remains the stock-side source of truth.
- **Trace queries** in `mes_ops`:
  - Backward: from a unit to every input, person, machine and tool.
  - Forward (where-used): from a lot, tool, asset, operator or time window to the affected finished units and,
    through Delivery Notes, the customers.
- **Genealogy page:**
  - search by any ID
  - tree view
  - export
  - recall drill: runs a timed forward trace and lists the affected deliveries
- **Scale.** Inserts are batched. `unit_key`, `parent_serial` and `work_order` are indexed. The sim load-tests at
  shift volume.

**Acceptance:**
- For a serial built in the sim, the backward trace returns every component, operator, tool and QI.
- A forward trace from a suspect batch returns every affected unit and delivery.
- The recall drill finishes in seconds at shift volume.

### F6 — Production intelligence
- **Report pack** (Frappe script reports, with a CSV / PDF export endpoint):
  - shift / daily production
  - OEE and loss trend
  - quality (FPY, Pareto, Cpk summary)
  - maintenance (MTBF, MTTR, PM compliance)
  - labour and skills coverage
  - traceability audit
- **Rule-based insights on production data.** Port the sim's `oee_insights.py` suggestions (top loss, worst machine,
  MTBF outliers). Each suggestion cites its figures.
- **Anomaly detection before prediction.** There are too few labelled failures to train on, so start with
  statistical baselines (EWMA / CUSUM) on cycle time, minor-stop frequency, scrap rate and QI drift. Flags appear on
  the dashboard.
- **Predictive:**
  - PM due-date forecast from the usage rate
  - failure-risk score per asset (MTBF trend plus recent anomalies)
  - Cpk drift forecast
  - remaining tool life in days
- **bil_ai Phase 6 (MES and OEE agents).** Agents get READ tools over these endpoints and PREPARE actions (draft CAPA,
  draft PM log). COMMIT stays behind human approval. bil_ai is developed on branch `bil-chatbot`, not on V2.

**Acceptance:**
- Every report reproduces the dashboard figures.
- A seeded cycle-time drift in the sim raises an anomaly flag before it causes a breakdown.
- A bil_ai agent can draft a CAPA from an NCR, and the draft waits for approval.

## 4. Verification (every phase)
- Unit tests for each new engine module: SPC rules against textbook datasets, Cpk, MTBF/MTTR, genealogy traversal,
  ISO 22400 KPIs against hand-worked examples. `mes_oee` and sim test suites stay green.
- On the sim stack:
  - `python sim/simsession.py reset --stop-active`
  - a seeded session
  - check the sim MES on 8082
  - `python sim/erpsim.py mes-verify`
  - a browser walk-through of each new page
- Cross-check: dashboard KPIs equal the sim console's figures for the same session, and every difference is
  explained (the Phase 11 method).
- The sim gets a writer for each new event type. A phase that adds DocTypes takes a new zero-session baseline
  (sim Phase 5 procedure).

## 5. Files most phases touch
- `box/setup/mes_schema.py`, `box/setup/mesbox.py`
- `box/erpnext/server_scripts/` — `_prelude.py`, `mes_sf_machine_issue.py`, `mes_sf_defect.py`, `mes_sf_badge.py`,
  `mes_sf_progress.py`, `mes_work_order_action.py`, `mes_sf_admin.py`, `mes_sf_dashboard.py`
- `repos/mes_oee/mes_oee/engine/` (`calc.py`, `spc.py`, `service.py`, `plant.py`), `api.py`, `board.py`
- new `repos/mes_ops/`
- `appsmith/app/MES_TEST.json`, `appsmith/tools/plant_dashboard.js`, `appsmith/tools/check_pages.js`
- `sim/apps/erpsim_session/erpsim_session/` (`machine.py`, `generator.py`, `generator_rules.py`, `oee_insights.py`)

## 6. References
Most of these sources are vendor or practitioner pages. The standards themselves (ISA-95 / IEC 62264, ISO 22400-2,
ISO 14224) are paid; check formulas against them before treating a KPI definition as final.

**MES functions and resources**
- [Manufacturing execution system (MESA-11, ISA-95)](https://www.wikipedia.org/wiki/Manufacturing_execution_system)
- [MES standards overview](https://www.getmaintainx.com/learning-center/what-are-mes-standards)

**Skills and qualification gating**
- [Oracle: equipment and operator qualifications](https://docs.oracle.com/en/cloud/saas/supply-chain-and-manufacturing/26a/faumf/ensure-equipment-and-operator-qualifications.html)
- [Infor MES skills matrix](https://docs.infor.com/mes/2026.x/en-us/mesuaal/messmog/ppt1765773773287.html)
- [Manufacturing training matrix](https://www.vectorsolutions.com/resources/blogs/manufacturing-training-matrix/)

**Tool life**
- [Infor MES tools](https://docs.infor.com/mes/2026.x/en-us/mesuaal/mes_tools/bot1743601073092.html)
- [MachineMetrics tool life monitoring](https://docs.machinemetrics.com/docs/product-guides/tool-life-monitoring-guide)
- [42Q tooling control](https://42qrpt1.42-q.com/mes_wiki/index.php/42Q-MES0142_Tooling_Control)

**SPC, capability and CAPA**
- [Nelson vs. Western Electric rules](https://parsec-corp.com/blog/nelson-vs-western-electric/)
- [Process capability](https://www.symestic.com/en-us/what-is/process-capability)
- [DELMIA Apriso issue management (8D / CAPA)](https://www.3ds.com/products-services/delmia/products/delmia-apriso/quality/issue-management/)

**ERPNext**
- [Non Conformance](https://docs.frappe.io/erpnext/non-conformance)
- [Quality Inspection Template](https://docs.frappe.io/erpnext/quality-inspection-template)
- [Asset Maintenance](https://docs.frappe.io/erpnext/asset-maintenance)
- [Asset Repair](https://docs.frappe.io/erpnext/asset-repair)
- [Downtime Entry](https://docs.frappe.io/erpnext/downtime-entry)

**Maintenance**
- [ISO 14224:2016](https://www.iso.org/standard/64076.html)
- [Maintenance KPIs (IBM)](https://www.ibm.com/think/topics/maintenance-kpis)
- [MES and AI for preventive and predictive maintenance](https://www.automationworld.com/process/plant-maintenance/article/55319129/delmia-leveraging-mes-and-ai-for-smarter-maintenance-combining-preventive-and-predictive-approaches/)

**Traceability**
- [Serialized production traceability](https://tulip.co/blog/serialized-production-traceability/)
- [Building a traceable as-built record](https://www.epsilon3.io/behind-the-console/building-a-traceable-as-built-record)
- [Lot traceability](https://www.siemens.com/fi-fi/technology/lot-traceability/)
- [Single-device tracking at scale](https://blogs.sw.siemens.com/electronics-semiconductors/2026/04/07/single-device-tracking-how-semiconductor-leaders-transform-the-advanced-packaging-challenge/2/)

**OEE and ISO 22400**
- [OEE six big losses](https://oee.com/oee-six-big-losses)
- [OEE and ISO 22400](https://www.fabrico.io/blog/oee-iso-22400/)
- [OPC 40501-1 KPI calculation (from ISO 22400-2)](https://reference.opcfoundation.org/specs/OPC-40501-1/19)

**Intelligence**
- [AI and predictive manufacturing enablement](https://umbrex.com/resources/manufacturing-execution-system-playbook/ai-and-predictive-manufacturing-enablement-2/)
- [MES, AI and predictive maintenance](https://www.atc.gr/mes-ai-predictive-maintenance-factory-floor/)
