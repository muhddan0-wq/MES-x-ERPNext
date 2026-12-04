START PHASE 11 – THE MES DASHBOARD ON SIMULATED DATA + THE OVERVIEW → DETAIL OEE DASHBOARD

You are continuing the MES x ERPNext project in the repo at
C:\Users\User\OneDrive\Desktop\MESxERPNext\MES-x-ERPNext (branch claude/intelligent-albattani-gtkeqk).
Phases 1–10 are uncommitted in the working tree: run `git status` and do not discard, stash, reset or commit anything
unless the owner asks. Numbering: this is Phase 11 of the scheduled roadmap (owner request and decisions 2026-12-03).
The brief's "Background and Manual Execution" (docs/SIMULATOR-BRIEF.md "Phase 11") moves to Phase 12; see "What
Phase 10 already covers of Phase 12" below.

THE POINT (owner, 2026-12-03)
"The simulator's OEE must show in the MES dashboard, that's the main point of this whole thing." The simulator is a
test tool that feeds realistic, repeatable data. The MES is the product. Read docs/OEE-DASHBOARD-PLAN.md first: it is
the plan for this phase, and this prompt follows it.

OWNER DECISIONS FOR THIS PHASE (2026-12-03)
1. A second, unchanged MES instance on the simulator: the box installer (box/setup/mesbox.py) installs the MES against
   the sim ERPNext (http://localhost:8010) in its own AppSmith on port 8082. The MES on 8081 stays on live ERPNext
   (8000) and is not touched.
2. mes_oee installed on the sim site. This reverses Phase 9's import-only. It is a sim migration and needs a new sim
   baseline.
3. The overview tiles → workstation detail dashboard is built in the MES Plant Dashboard
   (appsmith/app/MES_TEST.json) and reads mes_oee. It is MES product work, so live gets it too (same app).
4. No simulator UI or SIMULATION banner inside the MES app. Simulator controls stay in the sim console
   (http://localhost:8010/sim-console).

HARD RULES
- LIVE ERPNext (comp_demo / site frontend / port 8000) is never written to by simulation work. The sim copy of the
  MES writes only to the sim ERPNext. Check that nothing in the 8082 instance points at 8000.
- Do not touch the live MES box (8081) or its Compose project; the sim MES gets its own Compose project name,
  container, volume and .env, kept outside git under F:\ERPsessions\erpsim\.
- Credentials (F:\ERPsessions\erpsim\secrets\, the live .env) never go in git, docs or frontend code.
- repos/mes_oee definitions do not change without the owner. A read-only endpoint for per-hour series is a code
  change to repos/mes_oee: ask first (it adds no formula).
- The engine never caps Performance; a value over 100 % shows amber "check data", never green.
- Run only one reset at a time (never reset-watch or generate-watch alongside a live test). Ask the owner before
  wiping a session you did not create.
- If the owner is away and a decision is needed, take the recommended option, record it as "taken on the owner's
  behalf, pending confirmation" in docs/SIMULATOR-PROGRESS.md, and keep anything irreversible (live data, main branch,
  commits) out of it.

FIRST: READ THESE
- docs/OEE-DASHBOARD-PLAN.md (the plan: A connect the MES to the simulator, B the dashboard, tests, owner questions).
- docs/SIMULATOR-PROGRESS.md: the Phase 9 entry (sim OEE, api.oee) and the Phase 10 entry (generator, speed guard,
  Downtime Entries for every stop, limitations); the Phase 5 entry for "Build, install and new baseline".
- docs/SIMULATOR-WALKTHROUGH.md (how the owner runs and checks a session; add the MES-on-sim section at the end).
- box/setup/mesbox.py (setup / check), box/setup/mes_schema.py, the root docker-compose.yml and .env.example (how the
  live box runs), appsmith/app/MES_TEST.json (Plant Dashboard page, its OEE card), repos/mes_oee/mes_oee/api.py
  (get_oee, get_workstation_oee) and plant.py (build_config: Job Cards, Downtime Entries with stop_reason, working
  hours, OEE Cycle Standards, Downtime Rules).
- docs/OEE-ARCHITECTURE-ASSESSMENT.md (engine definitions; "never capped").

ARCHITECTURE (as of Phase 10)
- Simulator: Frappe app erpsim_session on the disposable site sim.localhost (http://localhost:8010, Compose project
  "erpsim", sim/docker-compose.yml, sim/erpsim.py is the only entry point and holds the guards). API:
  erpsim_session.api.* (docs/SIMULATOR-API.md). Today repos/mes_oee is copied into the sim image as import-only
  (SIM_LIBS in sim/erpsim.py, sim/bench/Dockerfile, a .pth); api.oee runs the engine from simulator machine states.
- Generator (Phase 10): production from running time. Presets steady, good_day, breakdown_prone, material_starved,
  quality_problem; seed + JSON overrides; the same seed gives the same events and OEE. Run:
  `python sim/simsession.py generate --preset breakdown_prone --seed 3 --watch` on a fresh RUNNING session, or the
  console's Generator card with `python sim/simsession.py generate-watch` running.
- What ERPNext records of a sim run (what mes_oee will read): Job Card time logs in simulated time (paused during
  every stop), completed qty and process loss; Stock Entries (posted at real time, remarks carry the sim time); a
  Downtime Entry for every stop of a running job (breakdowns "Machine malfunction" / "Unplanned machine maintenance",
  setup "Excessive machine set up time", quality hold "On-machine press checks", operator delay "Machine operator
  errors", starved / blocked "Other"). No entry for idle without a job or OFFLINE. No working hours on the sim.
- Known difference to explain in this phase: the sim console's OEE comes from machine states (with sim Downtime
  Rules: setup up to 30 min planned, IDLE before the first job and IDLE/no_work planned). The MES OEE comes only
  from ERPNext documents plus mes_oee's own settings (OEE Downtime Rules keyed on stop_reason, working hours). Set up
  mes_oee's settings on the sim so they mirror the sim rules where possible (for example a Downtime Rule for
  "Excessive machine set up time" with max_planned_minutes 30), and document every remaining difference.

PHASE 11 WORK (from docs/OEE-DASHBOARD-PLAN.md)
A. Connect the MES to the simulator
   - Install mes_oee on sim.localhost: add it to the sim image's apps (apps.txt / the build), keep it from loading
     twice (remove or guard the import-only SIM_LIBS path and check api.oee still works), run
     `python sim/simsession.py install --migrate`, then take a NEW BASELINE with zero sessions (Phase 5 entry: tag
     the previous image, keep the previous baseline files, record the new fingerprint, update FP_TABLES if needed).
   - Run `mesbox.py check` (read-only) against the sim, then `mesbox.py setup` with a sim-only API user and a separate
     .env under F:\ERPsessions\erpsim\, its own AppSmith container and volume on 8082 and its own Compose project.
   - A sim reset must leave the sim MES working: either the baseline already contains the MES install (custom
     fields, DocTypes, Server Scripts, API user) or the reset re-runs the installer. Prefer the former (install,
     then baseline).
B. The dashboard in the MES Plant Dashboard (appsmith/app/MES_TEST.json)
   - Overview: one tile per workstation; header = name + "time in state · state" coloured by the state the MES knows
     (running green, idle blue, down red, setup / other stops orange, no data grey); ring = OEE by default with an
     A / P / Q selector, the big number = parts today, an A · P · Q line; body colour vs target, amber "check data"
     over 100 %; footer = current job and parts per hour as bars across the shift; top bar = machine filter, metric
     selector, full screen. Click → detail.
   - Detail: OEE ring with A / P / Q rings and target; charts per hour (or per day for longer ranges) for scrap, good
     quantity, A / P / OEE with target lines; downtime by reason (horizontal bars); mes_oee suggestions and issues;
     back button.
   - Data: mes_oee.api.get_oee and get_workstation_oee. Per-hour series may need a read-only mes_oee endpoint (ask).
   - Build your own design in the MES style. Reference pictures (layout only, copy no vendor's look, names or logo):
     F:\ERPsessions\erpsim\reference\dashboard-overview.webp and dashboard-detail.webp.

QUESTIONS TO ASK THE OWNER BEFORE BUILDING (recommended answer first)
- Ring default metric: OEE (recommended), or A / P / Q; colours: green at/above target, orange within 15 points, red
  below, amber over 100 % (recommended); charts per hour (recommended) or per shift.
- May a read-only per-window endpoint be added to repos/mes_oee for the per-hour charts? (Recommended: yes; it runs
  the unchanged engine per window, no new formula.)
- Replace the current Plant Dashboard page, or add the new dashboard next to it? (Recommended: next to it first.)
- Mirror the sim's planned-stop rules in mes_oee's settings on the sim (recommended), or keep mes_oee's defaults and
  only explain the difference?

TESTS (acceptance)
- The sim copy's dashboard figures equal mes_oee.api.get_oee on the sim for the same day.
- The MES OEE and the sim console OEE agree for a generated run, or every difference is explained in the progress log.
- The live MES on 8081 still loads and still points at 8000; the repo's AppSmith page smoke test passes.
- A sim reset leaves the sim copy of the MES working.
- mes_oee engine tests, all sim unit tests (170 after Phase 10) and every live test still pass: generator-test,
  oee-test, monitor-test, mes-test, control-test, machine-test, workflow-test, and
  node sim/tools/console_check.js F:/ERPsessions/erpsim/secrets/sim-api.env [shots] (PLAYWRIGHT_CORE = path of
  playwright-core installed outside the repo; Chrome). Report them honestly, including first-run failures.

TOOLS
- Unit tests: python -m unittest discover -s sim/apps/erpsim_session/erpsim_session/tests -t sim/apps/erpsim_session
- mes_oee engine tests: cd repos/mes_oee; python -m unittest discover -s tests (64 after Phase 10).
- Live tests need an idle sim: `python sim/simsession.py reset --stop-active` first.
- Rebuild after server code changes: python sim/erpsim.py build, then python sim/erpsim.py up.

WHAT PHASE 10 ALREADY COVERS OF PHASE 12 ("Background and Manual Execution")
Covered: background execution by the host loop `generate-watch` with the plan and every step on the server; pause /
resume (a paused session gets no steps and continues on resume); stop (`generator_stop` or session stop); reset;
single step (`generate-tick --max 1`); configurable speed (the session clock); the page can be closed while it runs;
manual controls for breakdown / defect / material shortage / pause / complete through the console and CLI.
Still open for Phase 12: the loop is a foreground host process, not a service; no persistent event queue beyond the
saved plan; a manual intervention during a generated run stops the generator with an error instead of being absorbed.

AT THE END
- Update docs/SIMULATOR-PROGRESS.md (Phase 11 entry, with every decision and every OEE difference explained),
  docs/SIMULATOR-API.md if the sim API changed, sim/README.md (mes_oee installed, the sim MES), and
  docs/SIMULATOR-WALKTHROUGH.md (open http://localhost:8082, run a generated session, watch the Plant Dashboard).
- Produce a self-contained "START PHASE 12" prompt (Background and Manual Execution, and Safety / Data Integrity as
  far as still open) for a new session.
