# BIL AI — development status

| Phase | State | Document |
|---|---|---|
| 0 System audit | **Done 2026-12-07.** Waiting for approval of D1–D5 | [PHASE-0-AUDIT.md](PHASE-0-AUDIT.md) |
| 1 Foundation | **Done 2026-12-08.** 49/49 tests pass on sim; routing tests pending: no model (D2) | [PHASE-1-FOUNDATION.md](PHASE-1-FOUNDATION.md) |
| 2 Shared intelligence | Next. **Next phase not scheduled: start it by hand** (see the session log) | — |
| 3 Procurement | Not started | — |
| 4 Manufacturing | Not started | — |
| 5 Inventory | Not started | — |
| 6 MES and OEE | Not started | — |
| 7 Business intelligence | Not started | — |
| 8 Orchestration | Not started | — |
| 9 Production hardening | Not started | — |

## D1 sim upgrade to 16.61 (approved 2026-12-07) — in progress

Done:
- Rollback image tagged `erpsim-bench:v16-pre-bil` (Frappe/ERPNext 16.35).
- Baseline files copied to `F:\ERPsessions\erpsim\baseline-pre-bil-16.35\` (digest `7fa919d3cf61d9a6`).
- Baseline volumes copied to `erpsim_db_baseline_pre_bil` and `erpsim_sites_baseline_pre_bil`.
- The sim matched that baseline exactly before the upgrade (fingerprint compare), so no reset was needed.
- `sim/bench/Dockerfile`: `FROM comp_demo-bench:v16.61-live`; ownership `frappe:frappe` → `1000:0` (in the
  16.61 image the frappe user's group is root). `sim/erpsim.py`: `LAYER_SITE_PACKAGES` emptied (the 16.61
  image already ships facturx, drafthorse, saxonche and chat_widget) and empty layer lists are skipped.
- `erpsim.py build-context` + `build` OK; `up` OK; `bench --site sim.localhost migrate` OK, no failed patches
  (log `F:\ERPsessions\erpsim\migrate-bil-16.61.log`).
- Sim now: **Frappe 16.62.0 / ERPNext 16.61.0**, barcode_shrdc, item_tracking, erpsim_session 0.3.0, mes_oee 0.2.0.
  `bench flow-server status`: running, serving sim.localhost. Ping 200, login 200, sim console → login (normal),
  MES 8082 health 200, `erpsim.py mes-verify` ok (MES points at 8010 only, 0 mentions of 8000).

**Status 2026-12-08 (Phase 1):** still open. The sim is idle but **not clean** (8 generator sessions ran on the
morning of 2026-12-08, before Phase 1), so `snapshot` was not taken, and no reset was run. A clean 16.61 baseline
needs the owner's approval for: reset to the 16.35 baseline → `bench migrate` on the 16.61 image →
`simsession.py install` (bil_ai) → `snapshot`. Until then: no sim reset and no `simsession.py *-test` that ends in one.

**Remaining. Do not reset the sim until step 1 is done:** the saved baseline is still the 16.35 database, and
every sim test ends with a reset.
1. `python sim/erpsim.py snapshot` (new 16.61 baseline). Blocked twice by the command approval check failing.
2. `python sim/simsession.py mes-oee-test`, `generator-test`, `mes-test` (each ends with a reset to the new baseline).
3. One `python sim/erpsim.py reset` to prove it matches.

Rollback: retag `erpsim-bench:v16-pre-bil` as `erpsim-bench:v16`, copy the `_pre_bil` volumes back over the
baseline volumes and the `baseline-pre-bil-16.35` folder over `baseline`, then `erpsim.py reset`.

## Session log

### 2026-12-08 — Phase 1 Foundation (scheduled task `bil-ai-phase-1`)
1. **Implemented:** the `bil_ai` app (`repos/bil_ai`), installed on sim.localhost through the sim-apps layer. It has
   the BIL Coordinator and 5 specialist Flow agents, declared in code (synced once a model exists); 5 READ discovery
   tools; the `bil_action` READ/PREPARE/COMMIT layer (approval cards, idempotency keys, single-use approval tokens,
   ERPNext permission check, docstatus verification, audit rows that survive rollback); DocTypes BIL Settings and BIL
   Action Log (write-protected); roles BIL User and BIL Manager; and the restricted trigger user
   `bil-ai-trigger@bil.local`.
2. **Files:** `repos/bil_ai/**` (new), `sim/erpsim.py` (`SIM_APPS` / `SIM_APP_SOURCES` + bil_ai),
   `docs/bil_ai/PHASE-1-FOUNDATION.md`, this file.
3. **Reused:** Flow Agent, tool, sub-agents, confirmation cards, sync hooks and locking; ERPNext permissions via
   get_list and has_permission; the sim build, up and install path.
4. **Tests:** `bench --site sim.localhost run-tests --app bil_ai` (49 tests: access, validation, discovery, registry
   and sync, install). Migrate with bil_ai, `erpsim.py mes-verify`, sim ping, a leftover-row check before and after the tests.
5. **Results:** 49/49 OK; migrate rc=0; 5 `bil_ai/*` Flow Tools synced; 0 agents synced (no model, by design);
   mes-verify ok; no leftover rows. Model-dependent routing and chat tests: **pending: no model**.
6. **Known issues:** sim baseline still 16.35 and the sim isn't clean (no snapshot or reset; owner approval
   needed). The Flow daemon doesn't restart with the container (started by hand; G6). D2 is open. Fresh-site install
   isn't tested yet (Phase 9).
7. **Remaining:** D2 model, then `bench --site sim.localhost execute bil_ai.setup.sync` and the 10-question routing
   test. Clean 16.61 baseline. Phases 2–9.
**Not committed.** The runbook's commit and push on `V2` was refused by the session's command approval check, so the
Phase 1 files are on disk but uncommitted: `repos/bil_ai/`, `sim/erpsim.py`, `docs/bil_ai/PHASE-1-FOUNDATION.md` and
this file. Commit them by hand (author muhddan0-wq) and `git push origin V2`. The Phase 2 session must not
treat these files as someone else's work. It should commit them together with its own if its commit is allowed.
8. **Next phase not scheduled: start it by hand.** Creating the one-time task `bil-ai-phase-2` needed a person's
   approval, which an unattended run can't give. Start Phase 2 (Shared intelligence) by running the `bil-ai-phase-1`
   prompt again (it picks the first phase not marked Done), or create `bil-ai-phase-2` with that prompt, from
   PHASE-1-FOUNDATION.md §9. D3, D4 and D5 were taken on the owner's behalf as recommended, **pending confirmation**
   (see PHASE-1-FOUNDATION.md §7).


### 2026-12-07 — Phase 0
1. **Implemented:** nothing (audit only, per the brief).
2. **Files:** `docs/bil_ai/PHASE-0-AUDIT.md`, `docs/bil_ai/DEVELOPMENT_STATUS.md`.
3. **Reused / inspected:** Frappe Flow (`frappe/flow`, harness 0.1.28), mes_oee, item_tracking, barcode_shrdc,
   MES server scripts (`mes_resolve_scan`), chat_widget.
4. **Tests:** read-only record counts and Flow configuration on both sites; no writes.
5. **Results:** Flow is available on live (16.62) but not configured; sim (16.35) has no Flow; mes_oee is on sim only.
6. **Known issues:** G1–G8 in the audit.
7. **Remaining:** approvals D1–D5, then Phase 1.
8. **Next phase:** start a new session with "Start BIL AI Phase 1 from docs/bil_ai/PHASE-0-AUDIT.md §9" once D1 and D2 are done.
