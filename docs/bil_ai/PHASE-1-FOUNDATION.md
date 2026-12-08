# BIL AI — Phase 1: Foundation

Date: 2026-12-08 · Branch: `V2` · Run by the scheduled task `bil-ai-phase-1` ([AUTORUN.md](AUTORUN.md))
Status: **Done.** 49 of 49 tests pass on the sim. Model-dependent tests are **pending: no model**.

All work ran on the sim site `sim.localhost` (http://localhost:8010, Frappe 16.62 / ERPNext 16.61). Nothing was
written to live ERPNext (8000).

## 1. Objectives (from PHASE-0-AUDIT §9)

Create the `bil_ai` app, register its tools and agents with Flow, set up the coordinator, and add the logging,
validation and action-class layer that every later phase builds on. Not in scope: RAG (Phase 2), PREPARE and COMMIT
business tools (Phases 3 to 7), triggers (Phase 8).

## 2. Start-of-phase review (brief §13)

* **Previous documents:** Phase 0 audit and the D1 notes. D1 (sim on 16.61) is done. D2 (model key) is still open.
* **Sim state found:** the sim is running 16.61, Flow is present and `is_enabled()` is False: 0 providers, 0 models
  and 0 agents, 25 built-in tools. Its working data is **not** the post-migrate state: there were 8 generator sessions
  this morning (WO-2026-00212 to 00215, 91 Downtime Entries, 303 Job Card Time Logs). The fingerprint against the
  saved baseline does not match.
* **Baseline:** `F:\ERPsessions\erpsim\baseline` is still the 16.35 database (taken 2026-12-07 14:14, digest
  `7fa919d3cf61d9a6`; the database dump is the same size as `baseline-pre-bil-16.35`). The runbook requires a clean,
  idle sim for `snapshot`. The sim is idle but not clean, so **no snapshot was taken**. Phase 1 needs no reset, so
  **no reset was run either** (runbook rule: no reset without a new baseline). See §8.
* **Incomplete tasks carried in:** the D1 remaining steps (snapshot, the three sim tests, one reset). They stay open.

## 3. What was built

```
repos/bil_ai/
  pyproject.toml, README.md, .frappe-app, .gitignore
  bil_ai/
    hooks.py              required_apps erpnext; after_install/after_migrate; flow_agents; flow_tools
    install.py            roles BIL User + BIL Manager; trigger user bil-ai-trigger@bil.local (BIL User only)
    setup.py              bench execute bil_ai.setup.sync | bil_ai.setup.status
    agents/               common.py (shared rules), coordinator.py, procurement.py, manufacturing.py,
                          inventory.py, mes_oee.py, business_intelligence.py, registry.py
    tools/discovery_tools.py   5 READ tools (thin wrappers)
    services/discovery.py      the logic behind them (no Flow imports)
    permissions/access.py      bil_action decorator: READ / PREPARE / COMMIT
    utils/action_log.py        the only writer of BIL Action Log (the brief's utils/logging.py)
    utils/validation.py        qty, text, link, warehouse, limit and docstatus checks
    utils/settings.py          BIL Settings with defaults
    bil_ai/doctype/bil_settings/, bil_action_log/
    tests/                     helpers.py + 5 test modules, 49 tests
```

### 3.1 Agents (Flow `flow_agents` hook)

| Flow Agent | Role | Tools (Phase 1) |
|---|---|---|
| `bil_ai/BIL Coordinator` | Routes to specialists, combines answers, holds no data | Flow's `frappe/subagent` (added by Flow) |
| `bil_ai/Procurement` | Purchasing | list_companies, list_warehouses, search_items, search_suppliers |
| `bil_ai/Manufacturing` | Production chain BOM → WO → operations → job cards → stock entries | list_companies, list_warehouses, list_workstations, search_items |
| `bil_ai/Inventory` | Barcodes, serials, batches, stock | list_companies, list_warehouses, search_items |
| `bil_ai/MES and OEE` | Shop floor, OEE (formulas stated, mes_oee is the source of truth) | list_companies, list_workstations |
| `bil_ai/Business Intelligence` | Analytics | list_companies, list_warehouses, search_items, search_suppliers |

* Prompts carry no site data. A test collects every Item, Supplier, Customer, Warehouse, Workstation, Company, Plant
  Floor, Item Group and Employee name on the site and fails if one appears as a whole word in any prompt. ERPNext's
  own default names, such as "Finished Goods", don't count. A second test plants a real item name to prove the check
  catches one.
* Every specialist says when a capability doesn't exist yet ("not available yet"). None of them estimates.
* **Model.** `Flow Agent.model` is a required link, so the hook resolves the model at sync time: BIL Settings →
  Default Model if set, otherwise the first enabled chat Flow Model. With **no model** the hook returns no agents
  and prints why. Migrate stays clean and the tools still sync. After a model is added:
  `bench --site sim.localhost execute bil_ai.setup.sync`.
* Flow locks synced agents (`is_system_generated`): the desk can switch the model or disable an agent, nothing else.
  A test proves that an edit to the instructions is refused.

### 3.2 Action classes (`permissions/access.py`)

`@bil_action(Kind.READ | Kind.PREPARE | Kind.COMMIT, ...)` wraps Flow's `@tool`. Flow builds the schema from the
original signature, and `ctx` stays hidden from the model.

| | Flow approval card | Idempotency key | Audit row | Extra checks |
|---|---|---|---|---|
| READ | no | — | only if BIL Settings → Log READ Actions, and never inside Flow's read-only transaction | — |
| PREPARE | always | required; a retry returns the first result with `duplicate: true` | always | the result must be an existing **draft** (docstatus 0); a single-use `approval_token` is issued (TTL in BIL Settings, default 60 min) |
| COMMIT | always, even in an Auto-approve session | required | always | the target exists; the user holds the ERPNext `permtype` permission (default `submit`); the token is this user's, unused, unexpired and for the same document; docstatus is re-read afterwards (`verified_docstatus`) |

* Failures: business writes roll back to a savepoint, and the audit row is kept as **Failed** (an error) or
  **Refused** (a permission or token problem). Outside tests that row is committed, so it survives Flow's rollback. A
  failed COMMIT doesn't use up its token, and the same idempotency key can retry.
* The confirm prompt lists the arguments but never shows `approval_token` or `idempotency_key`.
* BIL Settings → Enabled off: every BIL tool refuses to run.

### 3.3 DocTypes

* **BIL Settings** (single): enabled, default_model (chat models only), trigger_user (read-only, set at install),
  approval_token_ttl_minutes, max_list_rows (1 to 500, default 50), log_read_actions. Editable by System Manager and
  BIL Manager.
* **BIL Action Log**: kind, tool, status (Pending / Success / Prepared / Committed / Failed / Refused), user, agent,
  Flow session, target doctype/name, idempotency_key (unique hash of user, tool and key), client_key,
  approval_token, token_expires, consumed_by, consumes, request, result, error, duration_ms. **No role can create,
  write or delete rows.** Only `utils/action_log.py` writes them. The DocType's own guards refuse any other insert,
  save or delete, even one with `ignore_permissions`, so nobody can forge an approval token. Readers: System Manager
  and BIL Manager (all rows), BIL User (own rows).

### 3.4 Discovery tools (READ)

`list_companies`, `list_warehouses(company, include_groups, include_disabled, limit)`,
`list_workstations(plant_floor, workstation_type, include_disabled, limit)`,
`search_items(text, include_disabled, stock_items_only, limit)`, `search_suppliers(text, include_disabled, limit)`.
They all go through `frappe.get_list`, so role permissions and User Permissions apply. A user without read access
gets a `PermissionError`, never an empty list that looks like "nothing exists". Results are capped by
`max_list_rows` and report `truncated`. `%` and `_` in search text are matched literally.

### 3.5 Restricted trigger user

`bil-ai-trigger@bil.local` holds the **BIL User role only**. A test proves it has no create, write, submit, cancel
or delete right on Stock Entry, Purchase Order, Material Request, Work Order, Sales Invoice, Purchase Receipt or Job
Card. Every migrate removes any role someone adds to it. No triggers exist yet.

## 4. Reused, not rebuilt

Flow `Agent`, `tool`, `ToolContext`, sub-agents and the `subagent` tool, Flow's confirmation cards, its sync hooks
and its system-generated locking. ERPNext permission checks through `frappe.get_list` and `frappe.has_permission`.
The sim-apps layer, used the same way as for mes_oee (`SIM_APPS` / `SIM_APP_SOURCES` in `sim/erpsim.py`),
`erpsim.py build`/`up` and `simsession.py install`.

## 5. Tests

Run: `docker exec -u frappe erpsim-bench-1 bash -lc 'cd ~/frappe-bench && bench --site sim.localhost run-tests --app bil_ai'`

| Module | Tests | Covers |
|---|---|---|
| test_access | 19 | confirmation by kind; schema hides ctx; pydantic argument validation; declaration errors; confirm prompt hides secrets; READ logging on/off and read-only transaction; disabled site; PREPARE idempotency; missing key; COMMIT with a valid token, a retry and token reuse; no or bad token; another document's token; expired token; another user's token; missing ERPNext permission; failure rollback with the token kept and a successful retry; forged and edited log rows refused; per-user log visibility |
| test_validation | 8 | quantities (0, negative, NaN, inf, too large, text), text, links, disabled records, warehouse company and group, permission check, limit clamp, docstatus verification |
| test_discovery | 10 | each tool against ERPNext counts; unknown company; literal wildcards; limit cap; a user with no access gets PermissionError; a User Permission on one company restricts warehouses and companies |
| test_registry | 9 | six agents and their structure; Phase 1 tools are READ only; no site data in prompts (plus the planted-name check); no Jinja; no model means no agents; sync against a disposable, disabled, keyless Flow Model writes 6 locked agents, gives the coordinator `frappe/subagent`, and gives no agent `frappe/execute`, `delete`, `call_api` or `update` or any non-BIL tool; desk edits refused; no `ignore_permissions`, `ignore_user_permissions` or raw `frappe.db.sql(` in tools, services, agents or permissions |
| test_install | 3 | roles and settings; trigger user restricted; setup idempotent and removes added roles |

**Result: `Ran 49 tests ... OK`** (19 s). A before-and-after count of ToDo, BIL Action Log, Error Log, Contact,
Notification Settings, DocShare, Comment, User, User Permission, Flow Agent, Flow Model, Flow Tool, Version and Item
on the sim showed **no leftovers**.

Also checked: `bench --site sim.localhost migrate` rc=0 with bil_ai installed. `list-apps` shows bil_ai 0.1.0. The 5
Flow Tools `bil_ai/*` synced; agents were not synced (no model). `erpsim.py mes-verify` ok. Sim ping 200, bench and
runner healthy.

**Pending: no model** (D2): Phase 0 audit §9 step 7, the routing smoke test (10 scripted questions, 2 per domain,
with the chosen sub-agent read from `Flow Run`). Also model failure handling and tool choice in end-to-end chats.

## 6. Issues found and fixed during the phase

* The first test runs committed disposable rows (5 ToDos, 2 action-log rows, test-user contacts) to the sim. The cause
  was a `tearDownClass` commit that ran before Frappe's class rollback (`addClassCleanup`). Fix: `BILTestCase`
  registers its cleanup before Frappe's, so it runs after the rollback, and it commits only if it finds leaked test
  users. Those rows were removed from the sim. The trigger-user role cleanup no longer writes an Error Log.
* The site-data check flagged "finished goods" (ERPNext's default warehouse name). ERPNext defaults are now exempt,
  and the check no longer prints the site's records when it fails.

## 7. Decisions taken on the owner's behalf (pending confirmation)

* **D3**: port `mes_resolve_scan`, with a parity test, in Phase 5.
* **D4**: go on without Ahmad's assistant. Flow covers RAG, local models, history and site scoping.
* **D5**: defer `BIL Approval`. Use Flow confirmation plus BIL Action Log tokens, as built here.
* bil_ai is developed on **`V2`** (AUTORUN rule), not on the separate `bil-ai` branch the audit proposed.
* **BIL Manager** role added. It reads every log and edits settings, so log oversight doesn't need System Manager.

## 8. Known issues

1. **The sim baseline is still 16.35** and the sim's current data is not clean. A clean 16.61 baseline needs: reset
   to the 16.35 baseline (volume copy), `bench migrate` on the 16.61 image, reinstall bil_ai, then `snapshot`. That
   reset breaks the runbook rule, so it is left for the owner to approve. Until then, **no sim reset, and no
   `simsession.py *-test` command that ends with one**.
2. **The Flow daemon doesn't survive a container restart.** Flow starts it only after install or migrate. After this
   phase's `erpsim.py up` it was down, and it was started with `bench flow-server start`. Later fix: start it in
   `sim/bench/start.sh`, or set `flow_server_manager: supervisor` (audit G6, Phase 9).
3. **No Flow Model (D2)**, so the agents are not synced on the sim and the routing tests are pending.
4. A fresh-site install (new ERPNext v16.60+ site with only bil_ai) has not been tested yet. bil_ai has no sim-specific
   code and needs only `erpnext`. Planned for Phase 9.
5. Agent access is not restricted by role yet. Flow Agent `roles` can be set in the desk; that decision belongs to
   Phase 8 and 9.

## 9. Next phase

Phase 2, Shared intelligence: RAG with Flow Knowledge (five knowledge bases, an embedding model needed: G3), live-data
retrieval helpers, permission and context management. It starts from this document, [PHASE-0-AUDIT.md](PHASE-0-AUDIT.md)
§2 (Knowledge API) and [DEVELOPMENT_STATUS.md](DEVELOPMENT_STATUS.md).
