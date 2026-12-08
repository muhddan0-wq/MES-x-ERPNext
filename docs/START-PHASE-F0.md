START PHASE F0 – DATA TRUTH FOUNDATIONS (MES FULL-FEATURE ROADMAP)

You are continuing the MES x ERPNext project in the repo at
C:\Users\User\OneDrive\Desktop\MESxERPNext\MES-x-ERPNext (branch V2).
There is uncommitted work in the tree (bil_ai Phase 1, sim changes). Run `git status` first. Do not discard, stash,
reset or commit anything unless the owner asks.
Numbering: this is Phase F0, the first of seven phases (F0–F6) in docs/MES-FULL-FEATURE-ROADMAP.md. It is separate
from simulator phases 1–13 and from BIL AI phases.

WHY THIS PHASE
Every later feature in the roadmap computes KPIs from shopfloor events: six-loss analysis, MTBF, SPC, labour cost,
genealogy and predictions. Today several of those events are missing or untrustworthy:
- In production nothing writes a Downtime Entry.
- The server trusts the operator email that the browser sends.
- Reported defects do not reduce OEE Quality.
- The Plant Dashboard labels two different A/P/Q sets with the same words.
- 7 of the 73 mes_oee tests fail.
F0 fixes these before anything is built on top of them.

HARD RULES
- Live ERPNext (Compose project comp_demo, site frontend, port 8000) and the live MES (AppSmith on 8081) are never
  written to. A GET of http://localhost:8081/ and `python sim/erpsim.py fingerprint --target live` (read-only) are the
  only contact allowed.
- Build and verify on the sim stack only: ERPNext on 8010, sim MES on 8082 (managed through
  `python sim/erpsim.py mes-*`).
- Credentials never go in git, docs or frontend code. They live in F:\ERPsessions\erpsim\secrets\,
  mesbox-sim.env and any .env file.
- repos/mes_oee definitions do not change without the owner. The engine never caps Performance.
- No simulator controls or SIMULATION banner inside the MES app.
- Never commit, push, stash, reset git or switch branches.
- If the owner is away and a decision is needed:
  - Take the recommended option.
  - Record it as "taken on the owner's behalf, pending confirmation" in the F0 entry of a new
    docs/MES-ROADMAP-PROGRESS.md.
  - Keep anything irreversible out of it.

FIRST: READ THESE
- docs/MES-FULL-FEATURE-ROADMAP.md (the whole plan; F0 section and the architecture rules).
- docs/MES-SYSTEM-DOCUMENTATION.md §9.1, 9.3, 9.4, 9.5, 9.7, 9.8 (the issues F0 closes).
- docs/OEE-ARCHITECTURE-ASSESSMENT.md §8.3 (open OEE design questions, items 7 and 9).
- docs/SIMULATOR-PROGRESS.md: Phase 12 (Downtime Entry at stop start, from the sim side) and Phase 11 (MES vs sim OEE
  differences).
- Code:
  - box/erpnext/server_scripts/_prelude.py (mes_operator, mes_find_employee)
  - mes_sf_machine_issue.py, mes_sf_admin.py, mes_sf_defect.py, mes_sf_progress.py, mes_sf_dashboard.py
  - repos/mes_oee/mes_oee/{api.py, plant.py, engine/calc.py}, plus its tests
  - sim/apps/erpsim_session/erpsim_session/machine.py (how the sim writes Downtime Entries that pass ERPNext 16.61
    validation; see commit 1f223bf)
  - box/setup/mes_schema.py, docs/bil_ai/PHASE-0-AUDIT.md §4

F0 WORK
A. Downtime Entries from the andon
   - mes_sf_machine_issue: a Machine Issue with machine status Stalled or Completely Down opens an ERPNext Downtime
     Entry on the workstation. Its stop_reason comes from the issue type.
   - mes_sf_admin: resolving the issue closes the Downtime Entry (to_time).
   - Reuse the sim's validated field set (commit 1f223bf) so the entry passes 16.61 validation.
   - The link is stored on the issue: a new custom field MES Machine Issue.downtime_entry, added in mes_schema.py.
   - Make it idempotent: re-submitting or re-resolving never creates a second entry.
B. Operator identity from the server (§9.1)
   - Find out what identity the server can actually see. All calls come from one shared API user, so recommend one of:
     (1) per-operator API keys;
     (2) a short-lived signed operator token, issued on badge-in and checked by _prelude;
     (3) AppSmith user identity passed through a server-verified header.
   - Recommended: (2). The token is HMAC-signed with a site secret; mes_sf_badge issues it, and every mes_sf_* call
     verifies it. It needs no AppSmith change beyond carrying the token.
   - Implement the chosen option behind a setting so the live box keeps working until the owner switches it on.
C. Quality counts defects (§9.3). OWNER DECISION.
   - Options:
     (1) The engine reads rejected / scrapped quantities from MES Defect Report (status Accepted, disposition Scrap or
         Rework), and the planned-quantity shortfall stops counting as scrap.
     (2) The shopfloor books rejects into Job Card process loss.
   - Recommended: (1). The definition lives in mes_oee, so ask the owner, or take it on their behalf and record it.
   - Add the reject_qty field MES Defect Report needs, if it does not have one.
D. One A/P/Q on the Plant Dashboard (§9.5). OWNER DECISION.
   - Recommended: rename the mes_sf_dashboard plant figures to "Schedule attainment", "Machine down time" and
     "Defect rate". Only the mes_oee card says Availability / Performance / Quality.
   - Update appsmith/tools/plant_dashboard.js and run update_plant_dashboard.py against the sim MES only.
E. mes_oee tests and the simulator clock (§9.7, §9.8)
   - Remove the production engine's dependency on erpsim_session. The sim supplies its clock through a test-only
     setting or hook, for example an OEE Settings field or a frappe hook the sim app registers.
   - Fix the 7 failing tests in tests/test_api.py and tests/test_board.py. Target: 73/73 plus the new tests.
F. Reconcile MES Deviation and MES Recipe (+ Parameter)
   - PHASE-0-AUDIT §4 lists them on the live site, but mes_schema.py does not install them.
   - Read their definitions from live with SELECTs only, then propose either adding them to mes_schema.py or
     documenting them as live-only.
   - Do not write to live.

OWNER QUESTIONS (recommended answer first; if the owner is away, take the first)
- Operator identity: signed badge token (recommended), per-operator API keys, or AppSmith header?
- Quality source: MES Defect Report rejects (recommended), or Job Card process loss?
- Plant view: rename the figures (recommended), or move them onto mes_oee?
- MES Deviation / Recipe: add to mes_schema.py (recommended, if they are in use) or document as live-only?
- Still open from simulator phases (list them again, do not decide them): Phase 11 downstream-operation P over 100 %;
  live box Machines view and mes_oee 0.2.0 install on live; Phase 12 decisions; the API token in the AppSmith
  datasource header.

TESTS (acceptance)
- Unit tests:
  - mes_oee 100 % green: cd repos/mes_oee; python -m unittest discover -s tests
  - new tests for the Downtime Entry writer (idempotent open and close)
  - token issue and verify
  - Quality from defects
- Sim unit tests stay green:
  python -m unittest discover -s sim/apps/erpsim_session/erpsim_session/tests -t sim/apps/erpsim_session
- Live sim check, run after `python sim/simsession.py reset --stop-active`:
  - Raise an andon "Completely Down" in the sim MES on 8082. A Downtime Entry opens.
  - Resolve it. The entry closes.
  - get_oee shows the downtime under the mapped reason.
  - A reported scrap defect lowers Quality by the expected amount.
  - A call with a forged operator email is refused when the token setting is on.
- Regressions: python sim/erpsim.py mes-verify; node appsmith/tools/check_pages.js; the sim live tests mes-oee-test
  and oee-test.
- Live MES still answers: GET http://localhost:8081/ = 200. Nothing new points at port 8000.

AT THE END
- Create docs/MES-ROADMAP-PROGRESS.md with an F0 entry:
  - decisions, and who made them
  - files changed
  - test results, including first-run failures, reported honestly
  - what is open for the owner
- Mark §9.1 / 9.3 / 9.5 / 9.7 / 9.8 in docs/MES-SYSTEM-DOCUMENTATION.md as fixed or mitigated, with the date.
- Write docs/START-PHASE-F1.md (Performance analysis) in this same format, starting from the F1 section of the
  roadmap and anything F0 changed.
