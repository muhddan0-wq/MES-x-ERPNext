START PHASE 12 – BACKGROUND AND MANUAL EXECUTION AS A SERVICE + SAFETY AND DATA INTEGRITY

You are continuing the MES x ERPNext project in the repo at
C:\Users\User\OneDrive\Desktop\MESxERPNext\MES-x-ERPNext (branch claude/intelligent-albattani-gtkeqk).
Phases 1–11 are uncommitted in the working tree: run `git status` and do not discard, stash, reset or commit anything
unless the owner asks. Numbering: this is Phase 12 of the scheduled roadmap. It covers what is still open of the brief's
"Phase 11 — Background and Manual Execution" and "Phase 12 — Safety and Data Integrity" (docs/SIMULATOR-BRIEF.md).

THE POINT
The simulator is a test tool that feeds realistic, repeatable data to the MES. Since Phase 11 a second, unchanged MES
(AppSmith on 8082) reads the sim ERPNext and its Plant Dashboard shows the simulated OEE. What is missing: production
still needs a foreground host loop to move, a manual intervention during a generated run stops the generator instead
of being absorbed, and the brief's safety list has never been audited end to end.

HARD RULES
- LIVE ERPNext (Compose project comp_demo / site frontend / port 8000) is never written to by simulation work.
- Do not touch the live MES box (AppSmith on 8081) or its Compose project. The sim MES (8082, project erpsim-mes) is
  managed only through `python sim/erpsim.py mes-*`.
- Credentials (F:\ERPsessions\erpsim\secrets\, F:\ERPsessions\erpsim\mesbox\mesbox-sim.env, the live .env) never go
  in git, docs or frontend code.
- repos/mes_oee definitions do not change without the owner. The engine never caps Performance; over 100 % shows amber
  "check data".
- No simulator controls or SIMULATION banner inside the MES app (owner decision); simulator controls stay in the sim
  console (http://localhost:8010/sim-console).
- Run only one reset at a time (never reset-watch or generate-watch alongside a live test). Ask the owner before
  wiping a session you did not create.
- If the owner is away and a decision is needed, take the recommended option, record it as "taken on the owner's
  behalf, pending confirmation" in docs/SIMULATOR-PROGRESS.md, and keep anything irreversible (live data, main branch,
  commits) out of it. If something can only be done by breaking a hard rule, skip it and record it as blocked.

FIRST: READ THESE
- docs/SIMULATOR-PROGRESS.md: the Phase 10 entry (generator, speed guard, Downtime Entries, limitations), the Phase 11
  entry (mes_oee installed on the sim, the sim MES on 8082, every MES vs sim OEE difference, open findings), the
  Phase 5 entry ("Build, install and new baseline"), the Phase 7 entry (reset-watch, the Simulation Centre controls).
- docs/SIMULATOR-API.md (all erpsim_session methods, §4.5 generator, §4.6 the MES on the simulator, §7 limitations).
- sim/README.md (guards, daily use, the MES on the simulator) and docs/SIMULATOR-WALKTHROUGH.md.
- sim/erpsim.py (guards, reset, fingerprint, mes-* commands), sim/simsession.py (host CLI: reset-watch,
  generate-watch, the live tests), sim/apps/erpsim_session/erpsim_session/ (guard.py, api.py, generator.py,
  machine.py, workflow.py, session code).

ARCHITECTURE (as of Phase 11)
- Simulator: Frappe app erpsim_session on the disposable site sim.localhost (http://localhost:8010, Compose project
  "erpsim", sim/docker-compose.yml). sim/erpsim.py is the only entry point and holds the guards (refuses the live
  project, site, DB, volumes and port). Every API call runs guard.py first (site must be the simulation site).
- mes_oee 0.2.0 is an installed app on the sim (apps.txt in the sim image); the sim has the OEE Downtime Rule
  "Excessive machine set up time" (planned, 30 min). mes_oee.api.get_oee_board (+ bridge Server Script mes_oee_board)
  feeds the MES Plant Dashboard's Machines view.
- Sim MES: sim/mes/docker-compose.yml, project erpsim-mes, AppSmith on 8082 (volume erpsim_mes_appsmith_stacks),
  installed by box/setup/mesbox.py against the sim with the sim-only API user mes-box-api@erpsim.local. The baseline
  contains the MES install, so a reset keeps it working.
- Current baseline (0 sessions, after the Phase 11 install): fingerprint digest
  0ef1ff32b4b46fda41557075fdce45d575b729912d0319b5b6cf81dd8720f43d (2026-12-04). Previous image tag
  erpsim-bench:v16-pre-phase11, previous baseline files in F:\ERPsessions\erpsim\baseline-pre-phase11.
- Generator (Phase 10): the plan and every step are on the server (generator_start / generator_tick / generator_stop,
  MariaDB GET_LOCK per session, deterministic event ids `<SIM>:gen:<key>`). Something must call generator_tick:
  today the host loop `python sim/simsession.py generate-watch` (every 2 s, foreground). Resets need Docker, so
  `python sim/simsession.py reset-watch` (host, foreground) performs resets requested from the console.
- Already in place for safety: site/DB/port/volume guards in erpsim.py and guard.py, deterministic event ids and
  duplicate refusal on machine / workflow events, validated machine transitions (9 states), the speed guard,
  fingerprint verification after every reset, a red SIMULATION ENVIRONMENT banner on every sim desk page, the sim API
  key kept outside git. Phase 12 audits this list against the brief and closes the gaps.

WHAT PHASE 10 / 11 ALREADY COVER OF "BACKGROUND AND MANUAL EXECUTION"
Covered: background execution while the host loop runs; pause / resume; stop; reset; single step
(`generate-tick --max 1`); configurable speed (session clock); the page can be closed while it runs; manual
breakdown / defect / material shortage / pause / complete through the console and CLI.
Open:
1. The loop is a foreground host process, not a service, and needs a terminal left open.
2. No persistent event queue beyond the saved plan (acceptable if the plan + tick lock is shown to be equivalent).
3. A manual intervention during a generated run stops the generator with an error instead of being absorbed.

PHASE 12 WORK
A. Background execution as a service
   - Make generator ticks independent of a terminal. Recommended: a sim-only "runner" service in the erpsim Compose
     project (same bench image, no Docker socket) that runs the generate-watch loop against the sim site from inside
     the network, with restart: unless-stopped, health shown in the console ("last tick" already exists). Resets keep
     using the host reset runner (they need Docker); document how to start it, or offer a Windows scheduled task for
     reset-watch only if the owner wants it.
   - Alternative to weigh: a Frappe background job / scheduler event inside the sim bench (no new container, but the
     scheduler's 1-minute granularity is too coarse unless a long-running worker job loops).
   - Prove: production continues with no terminal open, survives a bench restart, and never runs two ticks at once.
B. Absorbing manual interventions
   - A manual breakdown, defect, shortage, pause of a workstation or completion during a generated run should be
     absorbed: the generator re-plans from the current state instead of stopping with an error. Keep the plan
     repeatable for runs without interventions (same seed → same events and OEE). Record each absorbed intervention
     in the session's events.
C. Downtime Entry at stop start (open from Phase 11)
   - The sim writes a Downtime Entry only when a stop ends, so the MES shows a stopped machine as idle until then.
     Recommended: write the entry when the stop starts (to_time empty or provisional) and complete it when it ends,
     if ERPNext's Downtime Entry allows it; check what mes_oee does with an open entry before changing anything
     (mes_oee itself is not changed).
D. Safety and data integrity audit (brief "Phase 12")
   - For each brief item, show where it is enforced and add a live test that proves it: never target the original DB;
     no secrets in frontend code (grep the sim console, the AppSmith export and the sim MES export); no duplicate
     manufacturing events; no duplicate stock transactions (retry a produce / manufacture with the same event id and
     check Stock Ledger Entries); every state transition validated; idempotent event processing; every simulation
     action logged (who, when, source, event id); reset restricted to the simulation environment; baseline verified
     after every reset; simulated data clearly labelled in the sim UI (not in the MES app: owner decision).
   - Write the results as a table in the Phase 12 progress entry (item, where enforced, test, result).

OWNER QUESTIONS (recommended answer first; if the owner is away, take the first)
- Runner: a sim-only container in the erpsim project (recommended), a Windows scheduled task, or a Frappe background job?
- Interventions: absorb and re-plan (recommended), or keep stopping the generator with a clear message?
- Downtime Entry at stop start: yes if mes_oee handles an open entry correctly (recommended), else leave as is?
- Findings from Phase 11 still waiting for the owner (do not decide them in this phase, list them again at the end):
  1. Downstream operations: ERPNext Job Card process loss carries units scrapped upstream, so mes_oee counts the WO qty
     as total units on downstream machines (P over 100 %, shown amber). Applies to live too. A mes_oee definition
     change, owner only.
  2. The live MES box (8081) does not have the new Machines view until the owner re-runs the live box setup; live
     ERPNext does not have mes_oee 0.2.0 (get_oee_board) until the owner installs / migrates it there.

TESTS (acceptance)
- Generator runs to the end with no terminal open (the runner), survives a sim bench restart, and the same seed still
  gives identical events and OEE across a reset.
- Manual interventions during a generated run are absorbed (if chosen) and appear in the OEE as the right loss.
- The safety audit table: every brief item has a passing live test or a written reason.
- A sim reset leaves the sim MES (8082) working; `python sim/simsession.py mes-oee-test` still passes.
- Regressions, reported honestly including first-run failures: mes_oee tests (cd repos/mes_oee; python -m unittest
  discover -s tests: 73 after Phase 11), sim unit tests (python -m unittest discover -s
  sim/apps/erpsim_session/erpsim_session/tests -t sim/apps/erpsim_session: 170 after Phase 11), and the live tests
  generator-test, oee-test, monitor-test, mes-test, control-test, machine-test, workflow-test, mes-oee-test, plus
  node sim/tools/console_check.js F:/ERPsessions/erpsim/secrets/sim-api.env [shots] and
  node appsmith/tools/check_pages.js (PLAYWRIGHT_CORE = path of playwright-core installed outside the repo; Chrome).
- The live MES on 8081 still answers (GET / = 200) and nothing new points at 8000.

TOOLS
- Live tests need an idle sim: `python sim/simsession.py reset --stop-active` first.
- Rebuild after server code changes: python sim/erpsim.py build, then python sim/erpsim.py up; a DocType change also
  needs `python sim/simsession.py install --migrate` and a NEW BASELINE with zero sessions (Phase 5 entry: tag the
  previous image, keep the previous baseline files, record the new fingerprint, update FP_TABLES if needed). After a
  new baseline check `python sim/erpsim.py mes-verify`.
- Sim MES: python sim/erpsim.py mes-status | mes-up | mes-verify | mes-down.

AT THE END
- Update docs/SIMULATOR-PROGRESS.md (Phase 12 entry: decisions, the safety audit table, tests, files, limitations),
  docs/SIMULATOR-API.md if the API changed, sim/README.md and docs/SIMULATOR-WALKTHROUGH.md (how to start the runner).
- Produce a self-contained "START PHASE 13" prompt (the brief's Testing and Documentation phases, as far as still
  open) for a new session.
