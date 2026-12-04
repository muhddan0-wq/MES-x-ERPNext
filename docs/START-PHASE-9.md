START PHASE 9 – OEE AND PRODUCTION ANALYTICS

You are continuing the MES x ERPNext project in the repo at
C:\Users\User\OneDrive\Desktop\MESxERPNext\MES-x-ERPNext (branch claude/intelligent-albattani-gtkeqk).
Phases 1–8 are uncommitted in the working tree: run `git status` and do not discard anything.

OWNER PRIORITIES (read first)
- The main goal is OEE and the suggestions it can produce.
- The ERPNext simulator is only a test tool to get OEE results. Keep simulator work light.
- Simulator UI and tooling stay under sim/. They are never in the MES Appsmith app (appsmith/app/MES_TEST.json),
  carry no permanent SIMULATION banner, and are never deployed to main (other branches are fine).
- LIVE ERPNext (comp_demo / site frontend / port 8000) must never be written to by simulation work.
- Sim credentials are in F:\ERPsessions\erpsim\secrets\ (sim-api.env, erpsim.env). Never put them in git, docs
  or frontend code.

ARCHITECTURE
- Simulator: Frappe app erpsim_session on the disposable site sim.localhost (http://localhost:8010, Compose project
  "erpsim", sim/docker-compose.yml). Its API is erpsim_session.api.* (docs/SIMULATOR-API.md).
- Sim console (Phase 8): http://localhost:8010/sim-console (erpsim_session/www/sim-console.html). Sign in to the sim
  as Administrator. It has buttons for sessions, workflow steps and machine state changes, and a live monitor.
- OEE engine: repos/mes_oee (Frappe app + pure engine mes_oee/engine/{events,config,calc}.py,
  calculate_oee(machine, window_start, window_end, events, config, breaks, downtime, as_of)). The live Plant Dashboard
  shows it through the Server Script mes_oee_dashboard → mes_oee.api.get_oee. Do not change the engine's definitions
  without the owner (docs/OEE-ARCHITECTURE-ASSESSMENT.md section 8).
- Bridge so far: api.machine_oee_events exports the sim machine history as mes_oee MachineEvent STATE events
  (RUNNING→RUNNING, DOWN/REPAIRING→DOWN, IDLE/OFFLINE→STOPPED, SETUP/STARVED/BLOCKED/QUALITY_HOLD→PAUSED, reason
  "<STATE>/<cause>") plus DowntimeRules (planned: OFFLINE, IDLE/no_work, IDLE/session_start, SETUP within an
  allowance). The host adapter sim/oee_adapter.py builds the engine inputs. `python sim/simsession.py machine-oee`
  runs the engine unchanged. Today it gives Availability only: no production counts and no ideal cycle times
  are fed in yet.

COMPLETED (do not rebuild)
- Phases 1–5: audit, guarded disposable sim + reset, session manager, 9-state machine engine, manufacturing workflow
  through ERPNext's own documents.
- Phase 6: MES read API (environment, list_sessions, events with cursors, dashboard with revision).
- Phase 7: session controls + set_speed + host reset runner (`python sim/simsession.py reset-watch`).
  The Appsmith page from that phase is archived, unused, in sim/legacy/appsmith/.
- Phase 8: api.monitor gives:
  - machines with time per state, derived from the event table in sim time;
  - breakdown episodes;
  - quantities reconciled with ERPNext (the Job Card loss = (for_quantity − op input) + rejected rule);
  - materials and shortages, revision and cursors.
  Phase 8 also built the sim console and its tests.

FIRST: READ THESE
- docs/SIMULATOR-PROGRESS.md (Phase 8 entry and its limitations), docs/SIMULATOR-API.md (monitor, machine_oee_events)
- repos/mes_oee/README.md, mes_oee/engine/calc.py (what Performance and Quality need: ideal_cycle_time_s per
  machine/item, good and reject counts), mes_oee/api.py (how live OEE is assembled)
- sim/oee_adapter.py, sim/apps/erpsim_session/erpsim_session/{machine_state.py, mes.py, mes_view.py, workflow.py}

PHASE 9 GOAL
Real A × P × Q × OEE from simulated production, computed by the unchanged mes_oee engine, plus analytics that point at
the biggest losses and suggest what to fix.
1. Feed the engine everything it needs from the sim:
   - Production counts: each workflow `produce` event gives good and rejected units per workstation, Work Order and
     item, at sim time. Map them to mes_oee production events (check events.py for the event type and payload).
   - Ideal cycle times: decide with the owner where they come from. Options: the routing's operation time_in_mins
     ÷ batch size, the BOM operation, or the mes_oee config (ideal_cycle_time_s per workstation/item). Do not
     invent numbers.
   - Planned production time: the sim session window, minus planned stops (OFFLINE, planned idle, setup allowance).
     Use the existing DowntimeRules and any Workstation working hours/breaks the engine already supports.
2. A read endpoint (for example `api.oee(session, workstation=None, setup_allowance_minutes=30)`) that runs the engine
   on the sim's data. It returns:
   - per machine and for the plant: A, P, Q, OEE, with the engine's issues and data-quality flags;
   - the time buckets: planned, operating, and the losses by reason;
   - the loss Pareto: downtime by reason, speed loss, quality loss.
   The engine needs repos/mes_oee importable inside the sim bench: either install the mes_oee app on sim.localhost
   (sim only) or vendor the pure engine into the image build. Explain the choice; do not copy and fork the formulas.
3. Analytics and suggestions, rule-based and explainable, from the engine's output:
   - top loss reasons with their share of lost OEE points;
   - the worst machine;
   - an MTBF/MTTR estimate from breakdown episodes;
   - the setup share compared with the allowance;
   - the quality hotspot by operation.
   Each suggestion cites its numbers (for example "P1-FAL-01: major breakdowns cost 12.4 OEE points; MTTR 22 min →
   review the repair procedure"). Keep the rules in a pure, unit-tested module.
4. Show it in the sim console only: an OEE card (A/P/Q/OEE per machine and plant), the loss Pareto and the
   suggestions. Keep it basic. Do not touch the MES Appsmith app.
5. Optional, only if the owner wants it: a scripted scenario runner, a deterministic Python script under sim/ that
   drives a session through breakdowns, setups, rejects and starvation. It would give repeatable OEE test cases
   while the time-driven generator (scheduled-roadmap Phase 10) is still open.
Ask the owner before deciding: the ideal-cycle-time source, how to make the engine available in the sim,
and whether to build the scenario runner now.

ACCEPTANCE
- OEE comes from mes_oee's calculate_oee unchanged. A hand-computed scenario matches it: known run, down and setup
  times, known good and rejected units, known ideal cycle time, giving expected A, P, Q and OEE within rounding.
- Every loss bucket reconciles: planned time = operating time + all losses, and good + rejected = Job Card totals
  in ERPNext.
- Suggestions are deterministic and each one cites the figures it is based on.
- Unit tests and a live `oee-test` in sim/simsession.py, ending in a reset.

TOOLS
- Unit tests: python -m unittest discover -s sim/apps/erpsim_session/erpsim_session/tests -t sim/apps/erpsim_session
  (121 pass). The mes_oee engine has its own tests in repos/mes_oee/tests (35 pass).
- Live tests, each ending in a reset; they need an idle sim (`python sim/simsession.py reset --stop-active` first):
  monitor-test (39), mes-test (27), control-test (18), machine-test (38), workflow-test (55).
- Console browser check:
  - node sim/tools/console_check.js F:/ERPsessions/erpsim/secrets/sim-api.env [shots] (20). It needs
    playwright-core (set PLAYWRIGHT_CORE to its path; install it outside the repo) and Chrome.
- Rebuild after server code changes: python sim/erpsim.py build, then python sim/erpsim.py up. A DocType change needs
  `python sim/simsession.py install --migrate` and a new baseline (see the Phase 5 entry).
- Run only one reset at a time (never reset-watch alongside a live test).

AT THE END
- Run the unit tests and the live tests, and report the results honestly (including first-run failures).
- Update docs/SIMULATOR-PROGRESS.md and docs/SIMULATOR-API.md.
- Produce a self-contained "START PHASE 10" prompt for the next scheduled phase (time-driven production), to be run
  in a new session.
