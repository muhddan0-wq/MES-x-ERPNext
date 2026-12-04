START PHASE 10 – TIME-DRIVEN PRODUCTION (REALISTIC PRODUCTION GENERATOR)

You are continuing the MES x ERPNext project in the repo at
C:\Users\User\OneDrive\Desktop\MESxERPNext\MES-x-ERPNext (branch claude/intelligent-albattani-gtkeqk).
Phases 1–9 are uncommitted in the working tree: run `git status` and do not discard anything.
Numbering: this is Phase 10 of the scheduled roadmap. It is the brief's "Phase 6 — Realistic Production Generator"
(docs/SIMULATOR-BRIEF.md), still open.

OWNER PRIORITIES (read first)
- The main goal is OEE and the suggestions it can produce. The simulator is only a test tool to get OEE results.
  Keep simulator work light: the generator exists to feed the OEE engine realistic, repeatable data.
- Simulator UI and tooling stay under sim/. They are never in the MES Appsmith app (appsmith/app/MES_TEST.json),
  carry no permanent SIMULATION banner, and are never deployed to main (other branches are fine).
- LIVE ERPNext (comp_demo / site frontend / port 8000) must never be written to by simulation work.
- Sim credentials are in F:\ERPsessions\erpsim\secrets\ (sim-api.env, erpsim.env). Never put them in git, docs
  or frontend code.
- Do not change the mes_oee engine's definitions without the owner (docs/OEE-ARCHITECTURE-ASSESSMENT.md section 8).

ARCHITECTURE (as of Phase 9)
- Simulator: Frappe app erpsim_session on the disposable site sim.localhost (http://localhost:8010, Compose project
  "erpsim", sim/docker-compose.yml). API: erpsim_session.api.* (docs/SIMULATOR-API.md).
- Sim console: http://localhost:8010/sim-console (sign in to the sim as Administrator). Session controls, workflow
  steps, machine state changes, live monitor, and (Phase 9) an OEE card: A/P/Q/OEE per machine and plant, the loss
  Pareto and the suggestions.
- OEE: api.oee (erpsim_session/oee.py) runs the unchanged mes_oee engine. mes_oee is importable on the sim bench but
  not installed on the sim site: sim/erpsim.py (SIM_LIBS) copies repos/mes_oee into the image build
  (sim/bench/Dockerfile, /home/frappe/erpsim-libs + .pth). Inputs: STATE events (machine.oee_events), one UNIT event
  per unit of every workflow `produce` event, ideal cycle time by the live rule (OEE Cycle Standard, else Job Card
  time_required / for_quantity = routing time per unit), window = sim start → sim now (or at_sim_seconds).
  oee_feed.py (pure) builds the inputs and the reconciled loss buckets; oee_insights.py (pure) gives top losses,
  worst machine, MTBF/MTTR, setup share vs allowance, quality hotspot and ordered, figure-citing suggestions.
- Exact times: workflow_step / workflow_machine / machine_transition take at_sim_seconds (not before the previous
  event, not in the future). sim/oee_scenario.py is a deterministic scenario runner built on that
  (`python sim/simsession.py oee-scenario` leaves a PAUSED session for the console; `oee-test` checks it).
- Production today happens only through API calls (console buttons, CLI, scripts). Nothing moves by itself.

FIRST: READ THESE
- docs/SIMULATOR-PROGRESS.md: the Phase 5 "What Phase 6 needs" notes (drive steps from time, cycle/event ids,
  machine stops through machine_action, sim time vs real time, parallel Work Orders) and the Phase 9 entry with
  its limitations.
- docs/SIMULATOR-BRIEF.md "Phase 6 — Realistic Production Generator" and "Phase 11 — Background and Manual Execution".
- docs/SIMULATOR-WALKTHROUGH.md (how the owner watches a run, checks ERPNext and checks the OEE by hand; keep it
  current: add the generator to it at the end of this phase).
- docs/OEE-DASHBOARD-PLAN.md (Phase 11, after this one; nothing to build for it now, but make sure the generator
  spreads units over time so per-hour charts are meaningful).
- docs/SIMULATOR-API.md (oee, at_sim_seconds), sim/oee_scenario.py (how a scenario is placed at exact times),
  sim/apps/erpsim_session/erpsim_session/{workflow.py, workflow_rules.py, machine.py, machine_state.py,
  state_machine.py (clock, speeds), oee.py, oee_feed.py}.

PHASE 10 GOAL
Production generated from elapsed simulated time and machine behaviour, so a session left running produces OEE data
by itself, repeatably.
1. A generator that advances a RUNNING session: for each running operation, units come from running time and the
   ideal cycle time × a speed factor (never independent of elapsed time); setups, breakdowns (minor/major),
   repair durations, operator delays, material shortages, quality holds and defect rates come from configurable
   distributions with a fixed random seed. Every change goes through the existing validated paths
   (workflow.step / machine_action / machine.transition with at_sim_seconds), with deterministic event ids or cycle
   numbers so a retried tick is a duplicate, never a second cycle.
2. Decide with the owner how it runs (ask before building):
   - a host-side loop (like reset-watch) that ticks a session through the API, or a bench-side scheduler job;
   - where the scenario parameters live (a JSON file under sim/, a field on the session, or presets in code), and
     which presets to offer (for example "good day", "breakdown-prone", "material-starved", "quality problem");
   - whether time-driven generation replaces or extends sim/oee_scenario.py (keep the scenario runner for oee-test);
   - PERFORMANCE OVER 100 % (owner asked on 2026-12-03, "it should only be max 100 percent"). Cause: a manual produce
     click makes units faster than the routing allows (5 units in 4 min against 14 min/unit = 1800 %). It is one
     machine reporting impossible data, not a multi-workstation or engine bug. The engine never caps by design
     (docs/OEE-ARCHITECTURE-ASSESSMENT.md "Never capped"; changing that is the owner's call, and capping would hide
     bad data). The generator must keep speed factor <= 1 so it can never exceed 100 %. Ask the owner whether the sim
     should also refuse a manual produce larger than the running time allows (running time / ideal cycle time, with a
     small tolerance) or only warn (today: amber tile + PERFORMANCE_ABOVE_100). Recommended: refuse with a clear
     message, with an explicit override for tests;
   - IDLE after a finished job (IDLE/job_complete) counts as an unplanned loss today (Phase 4 DowntimeRules); it was
     the largest loss in the Phase 9 scenario. Ask whether "finished, nothing queued" should be planned, or whether
     the generator should move machines with no more work to IDLE/no_work or OFFLINE.
3. Repeatability: the same seed + parameters + start state give the same events and the same OEE. A test runs a
   seeded generated session twice (with a reset in between) and compares the engine output.
4. The sim console: a way to start the generator with a preset and seed, and see it run (the OEE card already
   refreshes on new events). Keep it basic. Do not touch the MES Appsmith app.
5. Watch the known traps: Job Card time logs are in sim time while Stock Entries post at real time; start each
   session after a reset or with a sim_start_time after the previous session's end; one running Job Card per
   machine; operators must not be double-booked; a session at 3600x produces a lot quickly, so cap events per tick.

ACCEPTANCE
- Units produced by the generator follow elapsed running time (for a run with no losses, Performance equals the
  configured speed factor within rounding), and every loss in the parameters shows up in the OEE loss buckets.
- A seeded run is repeatable: two runs give identical events (by state, cause, simulated second, quantities) and
  identical OEE.
- Every generated change is visible in ERPNext's own documents (Job Cards, Stock Entries, Downtime Entries) and
  api.oee's reconciliation passes (time buckets, units vs Job Cards).
- Unit tests for the pure generator logic, and a live `generator-test` in sim/simsession.py, ending in a reset.

TOOLS
- Unit tests: python -m unittest discover -s sim/apps/erpsim_session/erpsim_session/tests -t sim/apps/erpsim_session
  (146 pass after Phase 9). mes_oee engine tests: cd repos/mes_oee; python -m unittest discover -s tests.
- Live tests, each ending in a reset; they need an idle sim (`python sim/simsession.py reset --stop-active` first,
  after asking the owner if a session you did not create is active):
  oee-test (32), monitor-test (39), mes-test (27), control-test (18), machine-test (38), workflow-test (55).
- Console browser check (25 checks): node sim/tools/console_check.js F:/ERPsessions/erpsim/secrets/sim-api.env [shots].
  Needs playwright-core (set PLAYWRIGHT_CORE to its path; install it outside the repo) and Chrome.
- Rebuild after server code changes: python sim/erpsim.py build, then python sim/erpsim.py up. The build also copies
  repos/mes_oee (import-only). A DocType change needs `python sim/simsession.py install --migrate` and a new baseline
  (see the Phase 5 entry).
- Run only one reset at a time (never reset-watch alongside a live test).

AT THE END
- Run the unit tests and the live tests, and report the results honestly (including first-run failures).
- Update docs/SIMULATOR-PROGRESS.md and docs/SIMULATOR-API.md.
- Update docs/SIMULATOR-WALKTHROUGH.md with how to start and watch the generator.
- Produce a self-contained "START PHASE 11" prompt, to be run in a new session. Phase 11 (owner decisions
  2026-12-03) connects a second, unchanged MES instance (AppSmith 8082) to the sim ERPNext, installs mes_oee on the
  sim site, and builds the overview tiles -> workstation detail dashboard in the MES Plant Dashboard, as planned in
  docs/OEE-DASHBOARD-PLAN.md (owner request 2026-12-03,
  reference pictures in F:\ERPsessions\erpsim\reference\). The brief's "Background and Manual Execution" moves to
  Phase 12 (fold into Phase 10 whatever of it the generator already covers, and say so).
