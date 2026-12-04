# Brief: Disposable ERPNext Digital Shopfloor Simulator

This is the owner's brief for the simulator, saved so each phase can be built in its own session.
Phases are done **in order**, one session per phase. Each phase session reads this file, the
known-context section, and `docs/SIMULATOR-PROGRESS.md` (the running log the phase sessions keep).

## Known context (found 2026-12-02, verify before relying on it)

- This repository holds: `repos/mes_oee` (framework-free OEE engine, SPC, event-only
  `VirtualMachine` simulator; 35 unit tests pass; **not** a Frappe app, no API), `appsmith/`
  (Appsmith compose, `app/MES_TEST.json` export, page smoke test), and
  `docs/OEE-ARCHITECTURE-ASSESSMENT.md`.
- The live ERPNext v16 stack is **outside** this repo: Compose project `comp_demo`, file
  `F:\ERPNEXT\erpnextcomp_demo\docker-compose.yml` (containers `comp_demo-bench-1`, `-db-1`
  MariaDB 11.8, redis, scheduler, node-red, metabase, webhook-sink). This is the **original demo
  environment and must never be modified by simulation activity.**
- A stopped stack `comp_demo_p9clone` exists at `F:\ERPsessions\p9-clone\docker-compose.yml`
  (image `comp_demo-bench:p9clone`, last run ~13 days before 2026-12-02). Possibly an earlier
  clone; contents and purpose unverified.
- Appsmith container `appsmith` on http://localhost:8081. The MES calls ERPNext via
  `POST /api/method/mes_*`; those methods are **API Server Scripts stored in the ERPNext database**
  (`mes_sf_*`, `mes_work_order_*`, `mes_wf_*`, …), not files. Datasource `ERPNext` points at
  `http://host.docker.internal:8000` with a `token key:secret` header.
- The Plant Dashboard computes A/P/Q itself (`mes_sf_dashboard`), not with `mes_oee`.

---

## Project Objective

Build a realistic, stateful shopfloor simulation system that integrates with my existing ERPNext v16 environment, Appsmith MES and completed OEE calculator.

This is not a simple random-data generator.

The goal is to create a virtual manufacturing environment that behaves like a real shopfloor, including machine states, production, downtime, defects, material consumption, Job Cards, Work Orders and finished goods.

The simulator must operate on a separate disposable ERPNext site or database.

My original ERPNext demo environment must never be modified by simulation activity.

## Confirmed Requirements

1. Use a separate disposable ERPNext v16 simulation site/database.
2. Simulate the complete manufacturing workflow, including material movement and finished goods.
3. Keep the existing Appsmith MES integration and allow it to switch between normal ERPNext and simulation ERPNext.
4. Simulate stock consumption and finished goods output.
5. Support both manual controls and persistent background execution.
6. Integrate with the existing OEE calculator rather than rebuilding it.
7. Use existing ERPNext manufacturing records wherever possible.
8. Do not hardcode Workstations, Items, BOMs, Work Orders or Job Cards.
9. The simulator must dynamically discover the data available in the selected ERPNext environment.
10. Simulation-generated data must not remain permanently after reset.

## Phase 1 — Repository and Environment Audit

Before implementation:

- Inspect the existing ERPNext v16 Docker Compose setup.
- Inspect the existing Appsmith MES application and datasource configuration.
- Inspect the completed OEE calculator.
- Identify existing custom ERPNext apps and manufacturing extensions.
- Identify how Workstations, Work Orders, Job Cards, BOMs, Items and warehouses are currently represented.
- Identify the current barcode and serial-number workflows.
- Identify existing API endpoints and authentication methods.
- Identify existing persistent Docker volumes and site configuration.

Do not assume file paths or application structures.

Do not rebuild existing working components.

Produce a short architecture report before making changes.

## Phase 2 — Disposable ERPNext Environment

Create a dedicated ERPNext simulation site or database.

It must:

- Use the same ERPNext version and relevant custom apps as the original demo.
- Contain a clean baseline of demo manufacturing data.
- Have its own database and site configuration.
- Have its own integration credentials.
- Be clearly identified as a simulation environment.
- Never share the original site's database.
- Never allow the simulator's reset mechanism to target the original site.

Implement a reliable baseline restore mechanism.

The reset mechanism must restore:

- ERPNext database state
- Manufacturing records
- Stock ledger state
- Relevant site files
- Simulation-generated records
- Temporary event data

Do not rely on deleting individual submitted ERPNext documents to reverse stock or manufacturing transactions.

Test the reset mechanism before implementing production simulation.

## Phase 3 — Simulation Session Manager

Create a simulation session lifecycle.

Required states: IDLE, STARTING, RUNNING, PAUSED, STOPPING, COMPLETED, RESETTING, ERROR.

Each session must have:

- Unique Simulation ID
- Start timestamp
- Simulation time
- Configured time speed
- Selected Workstations
- Selected Work Orders
- Session status
- Generated event count
- Current production state

Prevent duplicate sessions from running against the same simulation environment.

Provide safe startup, shutdown and reset behavior.

## Phase 4 — Machine State Engine

Implement a stateful machine engine.

Supported machine states should include: RUNNING, IDLE, DOWN, REPAIRING, SETUP, STARVED, BLOCKED, QUALITY_HOLD, OFFLINE.

Machine states must be based on actual simulation events and production conditions.

A machine should not randomly switch states without a valid transition.

Examples:

- RUNNING -> DOWN -> REPAIRING -> RUNNING
- RUNNING -> IDLE -> RUNNING
- RUNNING -> QUALITY_HOLD -> RUNNING
- RUNNING -> STARVED -> RUNNING

Expose machine state through a reliable API and make it visible in ERPNext and Appsmith MES.

## Phase 5 — Manufacturing Workflow Engine

Read manufacturing configuration dynamically from ERPNext.

Support: Workstations, Work Orders, Job Cards, BOMs, Operations, Items, Warehouses, Material requirements, Production quantities, Finished goods.

The simulator must respect the actual manufacturing operation sequence.

It must not generate finished goods before the required upstream operations and materials are available.

Implement the appropriate ERPNext manufacturing workflow for:

1. Work Order selection
2. Material availability check
3. Material issue or transfer to manufacturing
4. Job Card execution
5. Production quantity updates
6. Downtime recording
7. Defect and quality handling
8. Operation completion
9. Finished goods output
10. Work Order completion

Use supported ERPNext APIs and business logic.

Do not bypass ERPNext stock or manufacturing validation by directly modifying database tables.

## Phase 6 — Realistic Production Generator

Production must be generated from time and machine behavior.

Use: Standard cycle time, Planned production time, Machine running time, Production speed, Setup time, Downtime, Good quantity, Rejected quantity.

Do not generate production quantities independently of elapsed production time.

Implement configurable distributions for: Minor breakdowns, Major breakdowns, Repair durations, Defect rates, Setup durations, Operator delays, Material shortages, Quality holds.

Allow a fixed random seed for repeatable demonstrations.

Support realistic production scenarios rather than completely arbitrary random values.

## Phase 7 — Stock and Material Simulation

Simulate: Raw material consumption, Material issue to manufacturing, Material shortages, Work-in-progress, Operation output, Finished goods, Rejected goods, Material availability.

Use the ERPNext simulation environment's real stock workflow.

If materials are unavailable:

- Pause or block the relevant operation.
- Notify the MES.
- Generate a shortage event.
- Allow the simulation to trigger an appropriate material request or replenishment workflow.
- Resume production when simulated material becomes available.

Do not permanently modify the original ERPNext stock.

## Phase 8 — Defect and Quality Simulation

Generate realistic quality events. Examples: Missing component, Assembly failure, Incorrect dimensions, Damaged item, Failed inspection.

A defect must affect: Good production quantity, Rejected production quantity, Quality percentage, MES defect interface, Relevant ERPNext quality records.

Ensure that rejected units are not incorrectly counted as good finished goods.

## Phase 9 — Appsmith MES Integration

Keep the existing Appsmith MES integration.

Implement a controlled environment selector that allows switching between Normal ERPNext and Simulation ERPNext.

The MES must continue using its existing integration patterns.

When connected to the simulation environment, it must display: Simulated Workstation states, Active Job Cards, Production quantities, Material availability, Defects, Downtime, Quality holds, Finished goods progress.

The MES must react to simulator-generated events as though real shopfloor activity were taking place.

Preserve existing MES functionality, including: Barcode and QR scanning, Material validation, BOM-based assembly instructions, Operator production confirmation, Defect reporting, Machine issue reporting, ERPNext integration.

Do not hardcode simulation data into the MES.

The MES must obtain its information from the selected ERPNext environment.

## Phase 10 — OEE Integration

Integrate the simulator with the existing OEE calculator.

Do not rebuild or duplicate the completed calculation logic.

Ensure the OEE calculator receives: Planned production time, Actual runtime, Downtime, Standard cycle time, Total production, Good production, Rejected production.

Verify Availability, Performance, Quality and overall OEE against manually calculated expected values.

Ensure machine state transitions and production events are reflected correctly in OEE.

## Phase 11 — Background and Manual Execution

Implement a persistent simulation service.

It must support: Background execution, Manual execution, Pause, Resume, Stop, Reset, Single-step execution, Configurable simulation speed.

The simulation must continue running when the Appsmith page is closed.

Manual controls must allow the user to: Trigger a machine breakdown, Trigger a defect, Pause a workstation, Create a material shortage, Resume production, Complete an operation.

Use a persistent event queue or equivalent reliable scheduling mechanism.

Avoid relying on browser timers for the simulation engine.

## Phase 12 — Safety and Data Integrity

Implement strict safeguards:

- Never target the original ERPNext database.
- Never expose integration secrets in frontend code.
- Prevent duplicate manufacturing events.
- Prevent duplicate stock transactions.
- Validate all state transitions.
- Use idempotent event processing.
- Log all simulation actions.
- Ensure reset is restricted to the simulation environment.
- Verify the baseline after every reset.
- Clearly label simulated data in the UI.

## Phase 13 — Testing

Test the complete workflow:

1. Start a simulation.
2. Load a Work Order.
3. Issue materials.
4. Start a Job Card.
5. Run a simulated machine.
6. Generate production.
7. Trigger downtime.
8. Trigger defects.
9. Resume production.
10. Complete manufacturing.
11. Produce finished goods.
12. Verify MES behavior.
13. Verify OEE results.
14. Reset the simulation.
15. Confirm the original ERPNext environment is unchanged.

Also test: API failures, Background service restart, Duplicate events, Missing materials, Invalid Work Orders, Invalid machine states, Interrupted simulation, Reset during an active session.

## Phase 14 — Documentation

Provide: Architecture overview, Docker deployment instructions, Simulation environment setup, ERPNext environment switching instructions, Simulator configuration, Machine behavior configuration, Production scenario configuration, Reset and recovery instructions, Testing guide, Future real-machine integration guide.

## Implementation Rules

- Audit before coding.
- Implement incrementally.
- Test each phase before proceeding.
- Preserve existing working ERPNext, MES and OEE functionality.
- Use the existing Docker architecture where practical.
- Store configuration in persistent project files or Docker volumes.
- Do not introduce unnecessary dependencies.
- Do not claim completion without verifying the actual workflow.

Begin with the repository audit and disposable ERPNext environment. Do not start generating production data until the isolation and reset mechanisms have been proven safe.
