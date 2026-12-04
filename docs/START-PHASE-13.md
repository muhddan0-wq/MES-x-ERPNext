START PHASE 13 – END-TO-END TESTING AND THE DOCUMENTATION SET

You are continuing the MES x ERPNext project in the repo at
C:\Users\User\OneDrive\Desktop\MESxERPNext\MES-x-ERPNext (branch claude/intelligent-albattani-gtkeqk).
Phases 1–12 are uncommitted in the working tree: run `git status` and do not discard, stash, reset or commit anything
unless the owner asks. Numbering: this is Phase 13 of the scheduled roadmap. It covers what is still open of the brief's
"Phase 13 — Testing" and "Phase 14 — Documentation" (docs/SIMULATOR-BRIEF.md). It is the last phase of the roadmap.

THE POINT
The simulator is a test tool that feeds realistic, repeatable data to the MES. Every engine is built and each has its
own live test (Phases 3–12). What is missing is the brief's single end-to-end run (start → Work Order → materials →
Job Card → machine → production → downtime → defects → resume → complete → finished goods → MES → OEE → reset → live
unchanged) as ONE test with one evidence file, the brief's failure tests that are not yet covered, and a documentation
set a newcomer can follow without reading 13 progress entries.

HARD RULES
- LIVE ERPNext (Compose project comp_demo / site frontend / port 8000) is never written to by simulation work.
  Read-only checks of live (`python sim/erpsim.py fingerprint --target live`, SELECTs only) are allowed.
- Do not touch the live MES box (AppSmith on 8081) or its Compose project; a GET of http://localhost:8081/ is the only
  allowed contact. The sim MES (8082, project erpsim-mes) is managed only through `python sim/erpsim.py mes-*`.
- Credentials (F:\ERPsessions\erpsim\secrets\, F:\ERPsessions\erpsim\mesbox\mesbox-sim.env, the live .env, any .env)
  never go in git, docs or frontend code.
- repos/mes_oee definitions do not change without the owner. The engine never caps Performance; over 100 % shows amber
  "check data".
- No simulator controls or SIMULATION banner inside the MES app (owner decision); simulator controls stay in the sim
  console (http://localhost:8010/sim-console).
- Run only one reset at a time (never reset-watch or generate-watch alongside a live test; host-ticked tests stop the
  runner service themselves). Ask the owner before wiping a session you did not create.
- Never commit, push, stash, reset git or switch branches.
- If the owner is away and a decision is needed, take the recommended option, record it as "taken on the owner's
  behalf, pending confirmation" in docs/SIMULATOR-PROGRESS.md, and keep anything irreversible (live data, main branch,
  commits) out of it. If something can only be done by breaking a hard rule, skip it and record it as blocked.

FIRST: READ THESE
- docs/SIMULATOR-BRIEF.md (Phases 13 and 14, Implementation Rules).
- docs/SIMULATOR-PROGRESS.md: the Phase 12 entry first (runner service, absorbed interventions, Downtime Entry at
  stop start, the safety audit table, open items), then Phase 11 (the sim MES on 8082, MES vs sim OEE differences),
  Phase 10 (generator), Phase 5 ("Build, install and new baseline"), Phase 2 (reset and fingerprint).
- docs/SIMULATOR-API.md, sim/README.md, docs/SIMULATOR-WALKTHROUGH.md, docs/SIMULATOR-ARCHITECTURE.md (the Phase 1
  audit; parts are now history).
- sim/erpsim.py (guards, reset, fingerprint, runner-*, mes-*), sim/simsession.py (host CLI and every live test),
  sim/apps/erpsim_session/erpsim_session/ (guard.py, api.py, generator.py, generator_rules.py, runner.py, machine.py,
  workflow.py, session code, www/sim-console.html).

ARCHITECTURE (as of Phase 12)
- Simulator: Frappe app erpsim_session on the disposable site sim.localhost (http://localhost:8010, Compose project
  "erpsim", sim/docker-compose.yml). sim/erpsim.py is the only host entry point and holds the guards (refuses the live
  project, site, DB, volumes and port). Every API call runs guard.py first.
- Runner service (Phase 12): Compose service `runner` (container erpsim-runner-1, same image, restart
  unless-stopped, no Docker socket, no published port) ticks the active session's generator every 2 s from inside the
  network. `python sim/erpsim.py runner-status | runner-up | runner-down`. Resets still need the host:
  `python sim/simsession.py reset-watch` performs resets requested from the console.
- Generator: pure planner + server ticks, deterministic event ids `<SIM>:gen:<key>`, MariaDB GET_LOCK per tick.
  Manual interventions during a run are absorbed by re-planning (epochs); an operation a person stopped waits for a
  person. A Downtime Entry is opened when a stop starts and completed when it ends.
- mes_oee 0.2.0 is installed on the sim; the second, unchanged MES on 8082 reads the sim (Plant Dashboard → Machines).
- Baseline (0 sessions): fingerprint digest 0ef1ff32b4b46fda41557075fdce45d575b729912d0319b5b6cf81dd8720f43d
  (unchanged since Phase 11; Phase 12 changed no DocType). Image erpsim-bench:v16; previous tags
  erpsim-bench:v16-pre-phase11, erpsim-bench:v16-pre-phase12.

WHAT IS ALREADY TESTED (each live test ends in a reset; evidence in F:\ERPsessions\erpsim\evidence\)
- Brief steps 1–14 are each covered by some live test: session lifecycle (mes-test, control-test), machine states
  (machine-test, monitor-test), workflow incl. material transfer, Job Cards, produce, defects, complete, finished goods
  (workflow-test), generator incl. downtime and defects (generator-test), OEE vs hand calculation (oee-test), MES
  figures on the sim (mes-oee-test), absorbed interventions (absorb-test), runner + bench restart (service-test),
  the safety list (safety-test). Step 15 (live unchanged) is checked read-only inside safety-test (no sim code or data
  on live) and by the 8081 GET.
- Failure tests already covered somewhere: duplicate events (safety-test, mes-test, workflow-test), invalid machine
  states (machine-test, safety-test), background service restart (service-test), missing materials (workflow-test /
  monitor-test shortage), interrupted simulation (pause / stop in mes-test, control-test), reset during an active
  session (control-test / `reset --stop-active`). Check each claim against the test code before relying on it.

PHASE 13 WORK
A. One end-to-end acceptance test (brief "Phase 13", steps 1–15)
   - Add `python sim/simsession.py e2e-test [--wo]`: one session that walks the brief's 15 steps in order, mixing the
     generator (runner) with manual actions where the brief says "trigger": start session → pick a Work Order the
     sim discovers (not hardcoded) → transfer materials → Job Card started → machine RUNNING → generated production →
     a manual breakdown (absorbed, open Downtime Entry, MES shows stopped) → a manual defect → repair / resume → the
     run completes → Manufacture Stock Entry and finished goods in stock (Stock Ledger) → MES (mes_oee_board on the
     sim = get_oee; optional Chrome check of 8082) → OEE (engine vs the sim console's figures, every difference
     explained as in Phase 11) → reset → baseline digest matches → live unchanged (`fingerprint --target live`
     compared with the earliest live fingerprint kept, read-only; plus GET 8081 = 200).
   - One evidence file with one row per brief step (step, what was checked, result).
B. The failure tests the brief lists, as far as not yet covered
   - API failures: the sim API down or returning errors (stop the backend container through a guarded erpsim.py
     command, or point the host CLI at a closed port) → the CLI and the runner report it and recover with no
     duplicate events once it is back; the runner's failure counter and restart.
   - Invalid Work Orders: unknown name, cancelled / completed / draft WO, a WO with no BOM operations → refused with a
     clear message and nothing written.
   - Interrupted simulation: the runner stopped mid-run (runner-down), then started again → the run continues from
     where it was; a session paused for a long time and resumed.
   - Reset during an active session with the runner ticking → no tick runs against the restored DB, the reset is
     verified, the runner idles.
   - Decide for each: add to an existing test or a new `failure-test`. Report first-run failures honestly.
   - Fold Phase 12's one-off Generator card check into sim/tools/console_check.js: the runner line, a waiting
     operation and the "Absorbed manual events" list after a manual breakdown, with no reload.
C. Documentation set (brief "Phase 14")
   Write what is missing; link, do not duplicate, what exists. Recommended: one entry page `docs/SIMULATOR-GUIDE.md`
   with these sections (each either written there or pointing at the existing document):
   - architecture overview (current, not the Phase 1 audit: the sim stack, runner, sim MES, mes_oee, guards, data flow);
   - Docker deployment (erpsim and erpsim-mes projects, volumes, ports, images, rebuild);
   - simulation environment setup from scratch (sim/README.md "Rebuilding from scratch");
   - ERPNext environment switching (the owner chose a second MES on 8082 instead of a switch inside the MES: say so
     and how to use each);
   - simulator configuration (session speed, presets, overrides);
   - machine behaviour configuration (the 9 states, causes, DowntimeRules, stop-reason mapping);
   - production scenario configuration (presets and their parameters, seeds, repeatability);
   - reset and recovery (reset methods, fingerprint, baseline, what to do when a reset fails or a session is stuck in
     RESETTING, runner stuck);
   - testing guide (every unit and live test, what it proves, how long it takes, prerequisites);
   - future real-machine integration (replace the generator / machine events with real machine signals: which API
     calls a PLC / IoT gateway would make, event ids, source = MACHINE, what changes and what does not).
   Check every command in the docs by running it (read-only ones) or against the code.

OWNER QUESTIONS (recommended answer first; if the owner is away, take the first)
- e2e-test as a new command (recommended) or an extension of mes-oee-test?
- Documentation: one entry guide that links the existing docs (recommended), or rewrite everything into one file?
- Still waiting for the owner from earlier phases (list them again at the end, do not decide them):
  1. Phase 11: downstream operations — ERPNext Job Card process loss carries units scrapped upstream, so mes_oee counts
     the WO qty as total units on downstream machines (P over 100 %, amber). A mes_oee definition change, owner only.
  2. Phase 11: the live MES box (8081) does not have the Machines view until the owner re-runs the live box setup;
     live ERPNext does not have mes_oee 0.2.0 (get_oee_board) until the owner installs / migrates it there.
  3. Phase 12: confirm or change the decisions taken on the owner's behalf (runner container, absorb and re-plan,
     Downtime Entry at stop start, absorbed events recorded in the generator record, no new baseline).
  4. Phase 12 finding: the MES's ERPNext API token sits in the AppSmith datasource's Authorization header
     (box/setup/mesbox.py, live box too). Viewers never receive it, but AppSmith developers / admins see it in the
     app export and the datasource list. Recommended: API-key authentication in the box installer. Changing the
     installer the live box uses is the owner's call.

TESTS (acceptance)
- e2e-test passes, one row per brief step, ending with the reset, the baseline match and live unchanged.
- Each brief failure test has a passing live test or a written reason.
- Regressions, reported honestly including first-run failures: mes_oee tests (cd repos/mes_oee; python -m unittest
  discover -s tests: 73 after Phase 12), sim unit tests (python -m unittest discover -s
  sim/apps/erpsim_session/erpsim_session/tests -t sim/apps/erpsim_session: 188 after Phase 12), and the live tests
  generator-test, oee-test, monitor-test, mes-test, control-test, machine-test, workflow-test, mes-oee-test,
  service-test, absorb-test, safety-test, plus node sim/tools/console_check.js F:/ERPsessions/erpsim/secrets/sim-api.env
  [shots] and node appsmith/tools/check_pages.js (PLAYWRIGHT_CORE = path of playwright-core installed outside the
  repo; Chrome).
- The live MES on 8081 still answers (GET / = 200) and nothing new points at 8000.

TOOLS
- Live tests need an idle sim: `python sim/simsession.py reset --stop-active` first.
- Rebuild after server code changes: python sim/erpsim.py build, then python sim/erpsim.py up (starts the runner too);
  a DocType change also needs `python sim/simsession.py install --migrate` and a NEW BASELINE with zero sessions
  (Phase 5 entry). After a new baseline check `python sim/erpsim.py mes-verify`.
- Runner: python sim/erpsim.py runner-status | runner-up | runner-down.
- Sim MES: python sim/erpsim.py mes-status | mes-up | mes-verify | mes-down.

AT THE END
- Update docs/SIMULATOR-PROGRESS.md (Phase 13 entry: decisions, the e2e table, failure tests, the documentation set,
  tests, files, what is still open for the owner), and the other docs the work touched.
- Write a short closing summary for the owner (what the simulator can do, how to start it, what is still waiting for
  them), in the Phase 13 entry. There is no Phase 14 session in the roadmap.
