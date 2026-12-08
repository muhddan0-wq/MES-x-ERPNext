# BIL AI — automatic phase runbook

Each BIL AI phase runs in its **own session**, started by a one-time scheduled task. Do **one** phase per
session, then schedule the next phase as a new one-time task and stop. Set up by the owner on 2026-12-07:
Phase 1 is scheduled for Tuesday 2026-12-08 13:00 (UTC+8). The phases then follow one after another.

Repository: `C:\Users\User\OneDrive\Desktop\MESxERPNext\MES-x-ERPNext`, branch `V2`.

## 1. Start of the session

1. Read [MASTER-PROMPT.md](MASTER-PROMPT.md) (the brief), [PHASE-0-AUDIT.md](PHASE-0-AUDIT.md) (verified Flow
   API, environment, the Phase 1 plan in §9) and [DEVELOPMENT_STATUS.md](DEVELOPMENT_STATUS.md).
2. The phase to run is the **first phase in DEVELOPMENT_STATUS.md that is not marked Done**. If the status says
   a phase is **Blocked (critical)**, do not run anything: append a note saying the run stopped there, and end
   without scheduling another task.
3. If the next phase is already Done or in progress in another session, or all phases (1–9) are Done, stop.
4. Follow the brief's §13 start-of-phase steps: review the previous phase documents, inspect the current code,
   find incomplete tasks, verify existing functionality, and state this phase's objectives.
5. If a "File the session" tool is available, put this session in the sidebar section "MES x ERP".

## 2. Hard rules (always)

* **Never write to live ERPNext** (http://localhost:8000, containers `comp_demo-*`, site `frontend`). Read-only
  inspection of live is allowed. All development, installs and tests run on the **sim site** `sim.localhost`
  (http://localhost:8010, container `erpsim-bench-1`, Frappe 16.62 / ERPNext 16.61, Flow present).
* Drive the sim stack only through `sim/erpsim.py` and `sim/simsession.py`.
* **Baseline first.** As of 2026-12-07 the saved sim baseline is still the old 16.35 database. Before anything
  that resets the sim (any `simsession.py *-test`, `erpsim.py reset`, the console Reset), run
  `python sim/erpsim.py snapshot` on a clean, idle sim and record the new digest here and in DEVELOPMENT_STATUS.md.
  If the snapshot cannot run, do not reset; skip the sim tests and record why.
* Never modify Frappe core, ERPNext, or the MES server scripts. bil_ai lives in `repos/bil_ai/`, is installed on
  the sim through the sim-apps layer, as mes_oee is (`SIM_APPS` / `SIM_APP_SOURCES` in `sim/erpsim.py`), and
  must also install on a fresh ERPNext v16.60+ site.
* Never type API keys, passwords or tokens. If no enabled **Flow Model** exists on the sim, build and unit-test
  everything else and record the model-dependent tests (routing, tool choice, end-to-end chats) as
  **pending: no model**. That alone is not a critical issue.
* Never attach Flow's built-in `execute`, `delete`, `call_api` or `update` tools to BIL agents. Never use
  `ignore_permissions` inside a tool. Triggers always set `run_as` to the restricted BIL user.
* Open owner decisions (PHASE-0-AUDIT §10): take the recommended option and record it in DEVELOPMENT_STATUS.md as
  "taken on the owner's behalf, pending confirmation". D3: port `mes_resolve_scan` plus a parity test. D4: go on
  without Ahmad's assistant; Flow's native features cover RAG, local models, history and site scoping. D5: defer
  BIL Approval and use Flow confirmation plus BIL Action Log tokens.

## 3. End of the session

1. Write `docs/bil_ai/PHASE-<N>-<NAME>.md` (implementation document) and update DEVELOPMENT_STATUS.md with the
   brief's 8-point session report: implemented, files, reused functionality, tests, results, known issues,
   remaining tasks, how to start the next phase.
2. Mark the phase **Done** only if its tests ran and passed (model-dependent tests may be "pending: no model").
   If there is an unresolved **critical** issue (broken install or migrate, failing core tests, a permission
   bypass, a sim that won't start), mark the phase **Blocked (critical)**, explain why, and do **not**
   schedule the next phase.
3. Commit only this phase's files on branch `V2`, authored as the owner:
   `git -c user.name="muhddan0-wq" -c user.email="muhddan0@gmail.com" commit ...`, then `git push origin V2`.
   Never commit to or push `main`, never force-push, and never commit secrets or `docs/EDGE-OEE-PLAN.md`.
4. If the phase is Done and phases remain, create the next one-time scheduled task with the
   `create_scheduled_task` tool:
   * taskId `bil-ai-phase-<N+1>`
   * fireAt: now + 5 minutes, ISO 8601 with `+08:00`
   * prompt: the same short prompt this session was started with (it only points at this runbook)

   If the tool is not available, write "Next phase not scheduled: start it by hand" in DEVELOPMENT_STATUS.md.
5. Stop. Never start the next phase in this session.
