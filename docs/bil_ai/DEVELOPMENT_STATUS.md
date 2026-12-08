# BIL AI — development status

| Phase | State | Document |
|---|---|---|
| 0 System audit | **Done 2026-12-07.** Waiting for approval of D1–D5 | [PHASE-0-AUDIT.md](PHASE-0-AUDIT.md) |
| 1 Foundation | Scheduled: Tuesday 2026-12-08 13:00 (UTC+8), task `bil-ai-phase-1`, runbook [AUTORUN.md](AUTORUN.md). D1 done (sim on 16.61). D2 (model key) still open, so model tests stay pending | — |
| 2 Shared intelligence | Not started | — |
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

**Remaining. Do not reset the sim until step 1 is done:** the saved baseline is still the 16.35 database, and
every sim test ends with a reset.
1. `python sim/erpsim.py snapshot` (new 16.61 baseline). Blocked twice by the command approval check failing.
2. `python sim/simsession.py mes-oee-test`, `generator-test`, `mes-test` (each ends with a reset to the new baseline).
3. One `python sim/erpsim.py reset` to prove it matches.

Rollback: retag `erpsim-bench:v16-pre-bil` as `erpsim-bench:v16`, copy the `_pre_bil` volumes back over the
baseline volumes and the `baseline-pre-bil-16.35` folder over `baseline`, then `erpsim.py reset`.

## Session log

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
