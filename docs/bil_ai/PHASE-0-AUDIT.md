# BIL AI — Phase 0 technical audit and Phase 1 plan

Date: 2026-12-07 · Branch: `V2` · Status: **audit complete, waiting for approval before any structural change**

Everything below was read from the running containers and source on this machine. Nothing was written to
either ERPNext site. (Read-only queries ran through a temporary module that was removed straight afterwards.)

---

## 1. Environment found

| | Live demo bench | Simulator bench |
|---|---|---|
| Container | `comp_demo-bench-1` (image `comp_demo-bench:v16.61-live`) | `erpsim-bench-1` (image `erpsim-bench:v16`, built `FROM comp_demo-bench:v16-live`) |
| URL / site | http://localhost:8000 · `frontend` | http://localhost:8010 · `sim.localhost` |
| Frappe / ERPNext | **16.62.0 / 16.61.0** | **16.35.0 / 16.35.0** |
| Python | 3.14.10 | 3.14.7 |
| Flow present | **Yes** (inside Frappe, `apps/frappe/frappe/flow`) | **No**: 16.35 predates Flow |
| Site apps | frappe, erpnext, barcode_shrdc, shopify, eu_einvoice, metabase_integration, item_tracking, my_invois, chat_widget | frappe, erpnext, barcode_shrdc, item_tracking, erpsim_session, **mes_oee** |
| MES (AppSmith) | `mes-appsmith` on 8081 | `erpsim-mes-appsmith-1` on 8082 |
| Server scripts | enabled; 23 `mes_*` API scripts | enabled; 25 `mes_*` API scripts (incl. `mes_oee_dashboard`) |

Other services on live: Metabase (3005), Node-RED (1880), production scheduler (3001), webhook sink (8088).

**Flow support verdict.** Flow needs Frappe ≥ 16.60. Only the **live** bench qualifies. The sim bench, which holds
mes_oee and the simulated shop-floor data, does not. This is the main blocker. See §7.

### Data volumes (same seed on both sites)

Company 2 · Item 136 · BOM 33 · Work Order 34 · Job Card 66 live / 54 sim · Workstation 17 · Plant Floor 1 ·
Supplier 8 · **Supplier Quotation 0** · Material Request 20 · Purchase Order 6 · Purchase Receipt 13 ·
**Sales Invoice 0** · Purchase Invoice 1 · Stock Ledger Entry 171 · **Downtime Entry 0** (sim right now) ·
Serial No 119 live / 67 sim · Batch 6 · **Item Barcode 0** · Tracked Item 242 · User 18 / 21.

The zeros matter. Supplier comparison has no quotations, BI finance has no sales invoices, and item barcodes
are empty, because labels go through Serial No, Batch and Tracked Item instead. Tests need disposable data
for those areas.

---

## 2. Frappe Flow: what is actually installed

The source is `frappe/flow/` (6,200 lines of Python), plus the harness daemon. The daemon is pip package
`frappe-flow` **0.1.28**, installed editable from `apps/frappe/flow/harness`, and runs on `litellm` 1.103.2.

### Public Python API (`from frappe.flow import ...`)

`Agent`, `tool`, `Tool`, `ToolContext`, `Trigger`, `build_schema`, `is_enabled`. Also `Knowledge` from
`frappe.flow.knowledge`.

### Registration hooks (read by `sync_agents` / `sync_tools` / `sync_triggers` after migrate and app install)

```python
flow_agents   = ["bil_ai.agents.registry.agents"]     # function -> list[Agent]
flow_tools    = ["bil_ai.tools.stock_tools.get_stock"] # @tool objects shared with desk-built agents
flow_triggers = ["bil_ai.triggers.triggers"]           # function -> list[Trigger]
# skills: <app root>/skills/<name>/SKILL.md, given to the built-in Assistant
```

### Verified behaviour that shapes the design

| Capability | How Flow does it (verified in source) | Consequence for BIL AI |
|---|---|---|
| **Multi-agent** | `Agent(sub_agents=[...])`. Sub-agents sync first, and the parent hands tasks to them through the built-in `subagent` tool. | The coordinator is a Flow Agent whose `sub_agents` are the five specialists. **No custom orchestration engine.** |
| Agent docs | Synced as `Flow Agent` named `bil_ai/<name>`, `is_system_generated=1`. The desk can only enable or disable them and switch the model. | Prompts and tools stay in code (versioned). Sites pick models. |
| **Tools** | `@tool` functions must be module-level in an installed app (called back by import path). Exposed to the model as `bil_ai__<name>`. Args are validated by pydantic from type hints. | Tool modules are thin wrappers over plain service functions, so they can be tested without a model. |
| **Permissions** | `daemon/callback.py` runs every tool as the **session owner** (`frappe.set_user(session.owner)`) and rolls back on error. | `frappe.get_list` and `get_doc().has_permission` inside tools enforce ERPNext permissions natively. Never use `ignore_permissions` in a tool. |
| **Approval** | `@tool(requires_confirmation=bool or callable(args), confirm_prompt=callable)` pauses the run for an approval card. Session `approval_mode` is `Ask` / `Auto` / `Auto-approve`. Triggers run as `Auto-approve`. An auto-reviewer applies `REVIEW_INSTRUCTIONS`. | READ → no confirmation. PREPARE/COMMIT → `requires_confirmation=True` always, so even an Auto-approve session cannot skip a COMMIT that bil_ai itself refuses without a valid approval token (see §8). |
| Read-only calls | `ToolContext.read_only` means the call ran unapproved in a read-only transaction. | READ tools are safe to run without a card. |
| Background | `@tool(background=True)` runs on the long queue. | For heavy BI and OEE windows. |
| **Knowledge (RAG)** | `Knowledge(title)` with `add_text`, `add_file`, `add_local_file`, `add_url`, and `add_doctype(content_fields, filters, auto_sync)`. Store: site-scoped **SQLite + sqlite-vec**; MariaDB `Flow Knowledge Chunk` is the source of truth. Needs `Flow Knowledge Settings.embedding_model`. | Five knowledge categories become five KBs, attached per agent through `Agent(knowledge=...)`. Each site has its own store, so there is no cross-site leakage. |
| Models | `Flow Provider` (API key) + `Flow Model` (litellm route, optional `base_url` for Ollama or LM Studio). Each agent names a model. | Per-agent models, cloud or local, are already supported. |
| Memory | `Flow Agent Memory` per agent and user. | No separate conversation-history store is needed. |
| Triggers | `Trigger(doctype=..., doc_event=...)` or `cron=...`, plus `condition` and `run_as`. **Without `run_as` they run as Administrator.** | Always set `run_as` to a restricted `bil-ai-trigger@…` user. |
| Built-in tools | 25 rows: `read_records`, `describe`, `find_doctypes`, `run_report`, `create`, `update`, `delete`, `run_action`, `call_api`, **`execute` (arbitrary Python)**, `search_docs`, `web_fetch`, `web_search`, … | Specialists get **only** bil_ai tools plus `read_records`, `describe` and `run_report`. Never `execute`, `delete`, `call_api` or `update`. |
| Daemon | One per bench (`flow-server/flow.sock`). Live: running, serving `frontend`. **Nothing restarts it after a crash or reboot** unless `flow_server_manager: supervisor` is set. | A Phase 9 hardening item. |

### Flow state on the live site today

0 providers · 0 models · 0 agents (the built-in Assistant isn't synced either) · 25 tools · 1 skill · 0 KBs ·
embedding model unset · `frappe.flow.is_enabled()` = **False**. Flow is installed but not configured.

---

## 3. Barcode, serial and batch tracking

| Component | What it is | Reuse |
|---|---|---|
| ERPNext `Serial No`, `Batch`, `Item Barcode`, SLE | The source of truth | Read directly |
| `item_tracking` app | `Tracked Item` (one physical unit, unique ID, QR or barcode, history in `Item Tracking History`). Whitelisted `lookup_tracked_item`, `add_tracked_item_to_stock_entry`, bulk transfer. | Call `lookup_tracked_item` for unit history |
| `barcode_shrdc` app | `Barcode Printing` labels and QR. Whitelisted `search_item_serial_or_batch_or_barcode_number`, `scan_barcode`, `get_serial_summary`, `get_tracked_items`. | Reuse the read functions. Never call `create_serials` or `ensure_serials` from a READ tool. |
| `mes_resolve_scan` | In `box/erpnext/server_scripts/_prelude.py:198`. Order of precedence: tracked unit (barcode or serial) → Serial No → tracked unit by name → legacy 8-digit → Batch → Item Barcode → Item code. Also unpacks QR URLs with `tracking_id`, `serial_no`, `batch_no`, `barcode` or `item_code`. | **Not importable.** It is text prepended to API Server Scripts, and the only scripts that use it (`mes_sf_scan`, `mes_sf_defect`) *write* scan records. |

**Decision needed (D3).** To reuse the resolver read-only, bil_ai gets a Python port, `integrations/barcode.py`,
with the same precedence. A **parity test** runs both the prelude function (through `safe_exec`) and the port
over a fixture set and fails on any difference. That keeps one behaviour without a second tracking store. The
alternative, refactoring the MES prelude into an importable app, changes working MES code, which the brief rules
out.

---

## 4. SHRDC MES and how it talks to ERPNext

* **There is no separate MES backend.** AppSmith calls ERPNext only through the `mes_*` **API Server Scripts**
  (`box/erpnext/server_scripts/`, installed by `box/setup/mesbox.py`). MES state lives in ERPNext DocTypes:
  Work Order, Job Card and Workstation, plus 12 custom ones: MES Machine Issue, MES Defect Report, MES Material
  Scan, MES Deviation, MES Batch Genealogy (+Input), MES Assembly Workflow/Version/Step, MES Workflow Binding,
  MES Recipe (+Parameter).
* Read endpoints the agent can mirror: `mes_work_orders`, `mes_work_order_detail`, `mes_workstation_queue`,
  `mes_workstation_load`, `mes_schedule_board`, `mes_schedule_conflicts`, `mes_sf_dashboard`, `mes_sf_jobs`,
  `mes_sf_progress`.
* Server-script APIs can't be imported in-process. bil_ai reads the same DocTypes with `frappe.get_list`, which
  applies permissions. Where an exact MES figure matters (queue and load maths), Phase 6 calls the script
  through `frappe.call` and logs which path it used. The plan needs no AppSmith UI dependency at all.

## 5. OEE source of truth

* App `repos/mes_oee` 0.2.0 (this repo). It is a framework-free engine (`engine/calc.py`, `spc.py`) plus
  `plant.py`, which turns Workstation working hours, Job Card time logs, **Downtime Entry**, OEE Cycle Standard,
  OEE Downtime Rule and OEE Settings (single; target OEE 85 % on sim) into A/P/Q/OEE.
* Whitelisted methods: `mes_oee.api.get_oee`, `get_workstation_oee` and `get_oee_board`. They check read
  permission on Workstation, Job Card and Downtime Entry, cap windows at 31 days, return `null` plus `issues`
  when a figure can't be computed, and **never cap values**.
* Its formulas match the brief: A = run / planned, P = ideal × count / run, Q = good / total.
* **Installed on the sim site only, not on live.** The MES & OEE agent therefore needs Flow and mes_oee on the
  same site.

## 6. Existing AI assistants

* `chat_widget` (live): a website and desk chatbot (`send_message`, `Chatbot Settings`, `Chat Session`). It
  stays as it is and BIL AI doesn't touch it. Retiring it later is a separate decision.
* Opencode workspaces under `F:/ERPNEXT` (ERPNext-AI-Script, ERPNEXT-AI-FIX, SHRDCOpenCodeERP) are for app
  development, not runtime assistants.
* **"Ahmad's ERPNext AI Assistant" was not found on this machine.** I need its repository link to take
  concepts from it (D4). Most of what the brief lists from it is already native in Flow: RAG, local providers,
  conversation history and multi-site scoping.

---

## 7. Gaps and blockers

| # | Gap | Severity | Proposed fix |
|---|---|---|---|
| G1 | Flow-capable site (live 16.62) ≠ mes_oee + sim-data site (sim 16.35). Development must not happen on live. | **Blocker** | **Upgrade the sim bench to the 16.61 image** (D1, below). |
| G2 | No Flow Provider or Model, so nothing can run | Blocker | You add a provider API key in the desk (I won't type secrets). One model to start. |
| G3 | No embedding model, so no RAG | Phase 2 | Add an embedding Flow Model (cloud, or local through Ollama) |
| G4 | `mes_resolve_scan` not importable | Phase 5 | Port plus parity test (D3) |
| G5 | Empty Supplier Quotation, Sales Invoice, Item Barcode and Downtime Entry data | Test data | Disposable fixtures per phase, on sim only |
| G6 | Flow daemon not supervised | Phase 9 | `flow_server_manager: supervisor` |
| G7 | Triggers default to Administrator | Design | Restricted `run_as` user, created by bil_ai install |
| G8 | Built-in `execute`, `delete` and `call_api` are powerful | Design | Never attached to BIL agents. A test asserts that. |

### D1 — upgrading "all the Frappe apps to 16.6"

* **Live is already there** (Frappe 16.62, ERPNext 16.61), so nothing needs to change on live.
* **The sim bench is on 16.35.** `sim/bench/Dockerfile` builds `FROM comp_demo-bench:v16-live` (4 weeks old). The
  image `comp_demo-bench:v16.61-live` already exists locally. The upgrade is:
  1. Tag the current image `erpsim-bench:v16-pre-bil` (rollback, as for earlier phases).
  2. Change the Dockerfile base to `comp_demo-bench:v16.61-live` and rebuild through `sim/erpsim.py`.
  3. `bench --site sim.localhost migrate` (ERPNext 16.35 → 16.61 patches, plus mes_oee and erpsim_session migrate).
  4. Re-run the sim smoke checks: sim console, generator `good_day` seed 1, MES on 8082, and `get_oee` against
     the console figures.
  5. Write a new sim baseline.
* Risks: erpsim_session and mes_oee against 16.61 patches. Server Scripts are unchanged. Rollback is one image
  tag. Estimate: one short session.
* The other sim apps (barcode_shrdc, item_tracking) come from the same image as live, so they arrive at the
  live versions automatically.

---

## 8. Architecture (adapted to what Flow really offers)

```
Flow Agent  bil_ai/BIL Coordinator          (routes; holds no business logic)
  sub_agents:
    bil_ai/Procurement      tools: stock_tools, purchasing_tools          KB: SOPs, ERPNext docs
    bil_ai/Manufacturing    tools: manufacturing_tools, stock_tools(read)  KB: assembly docs
    bil_ai/Inventory        tools: tracking_tools, stock_tools(read)       KB: custom-app docs
    bil_ai/MES & OEE        tools: mes_tools (→ mes_oee.api, MES DocTypes) KB: integration docs
    bil_ai/Business Intel.  tools: analytics_tools (run_report, aggregates)
        │
  bil_ai.services.*   plain Python, no Flow imports, unit-tested   ← business logic lives here only
        │
  ERPNext ORM (session-owner permissions) · mes_oee.api · item_tracking / barcode_shrdc read APIs
```

* **Action classes.** Each tool is declared `READ`, `PREPARE` or `COMMIT` with a `bil_action(kind=...)`
  decorator in `bil_ai/permissions/access.py`, which wraps `@tool`.
  * READ: no confirmation.
  * PREPARE: creates **draft** docs only (docstatus 0), with `requires_confirmation=True` and a confirm prompt
    that lists the fields.
  * COMMIT: submit, cancel or post. Needs `requires_confirmation=True` **and** an ERPNext `submit` permission
    check **and** an unused approval token from a `BIL Action Log` row of the PREPARE step. Every COMMIT
    re-reads the doc afterwards and reports its true `docstatus`.
* **Idempotency.** Each PREPARE or COMMIT tool takes an `idempotency_key`. `BIL Action Log` has a unique key
  column, so a retry returns the earlier result instead of creating a duplicate.
* **No hardcoded master data.** Prompts say "discover", and a `discovery_tools` module lists companies,
  warehouses, workstations and suppliers at run time. A test greps agent prompts for any Item, Supplier,
  Warehouse or Workstation name that exists on the site.
* **Multi-site.** Flow docs, KB vector store and BIL DocTypes are all site-scoped. The daemon is shared but
  keyed per site. `BIL Settings` (single) holds per-site config. Nothing cross-site until single-site is stable.
* **Proposed DocTypes.** `BIL Settings` (single; replaces the brief's `bil_integration` while there is one
  site) and `BIL Action Log` (audit, idempotency, approval tokens). **`BIL Approval` is deferred**: Flow's
  confirmation cards already gate in-chat actions. A separate approval DocType only pays off for asynchronous
  or second-person approvals (Phase 8).
* **App location.** `repos/bil_ai/` in this repository, next to `mes_oee`, installed on the sim site by soft
  link, as mes_oee is (README pattern). It needs `required_apps = ["erpnext"]`. mes_oee is optional, detected at
  run time, so a fresh ERPNext without mes_oee still installs.

---

## 9. Phase 1 implementation plan (Foundation)

**Prerequisites (need your OK):** D1 sim upgrade done · D2 Flow Provider key and one model added by you on
the sim site · branch for bil_ai work (proposed: a new `bil-ai` branch off `V2`; nothing to `main`).

| Step | Deliverable | Test |
|---|---|---|
| 1 | `repos/bil_ai` app skeleton (`hooks.py`, `modules.txt`, `pyproject.toml`), installed on `sim.localhost` | `bench --site sim.localhost list-apps`; migrate clean |
| 2 | DocTypes `BIL Settings`, `BIL Action Log` (fields: kind, tool, agent, user, idempotency_key unique, target doctype/name, request JSON, result JSON, status, approval_token, error) | Unit tests: insert, unique-key retry, permissions (System Manager / BIL User role) |
| 3 | `utils/validation.py` (item, warehouse, supplier, qty checks against the live DB), `utils/logging.py` (Action Log writer), `permissions/access.py` (`bil_action` decorator, READ/PREPARE/COMMIT, approval-token check) | Pure unit tests, plus "COMMIT without token refused" |
| 4 | `tools/discovery_tools.py`: READ tools listing companies, warehouses, workstations, item search, supplier search (permission-aware `get_list`) | Run as a restricted test user, who sees only permitted rows |
| 5 | `agents/registry.py`: `BIL Coordinator` + 5 specialist Agents with routing descriptions and instructions. Specialists get discovery tools only in Phase 1; their domain tools arrive in Phases 3–7. `hooks.py`: `flow_agents`. | `bench migrate` syncs 6 `Flow Agent` docs; a test asserts no `execute`, `delete` or `call_api` tool is attached and no hardcoded master data appears in prompts |
| 6 | Restricted user `bil-ai-trigger@bil.local` with read-only roles (no triggers yet) | Exists after install; has no Submit rights |
| 7 | Routing smoke test with the configured model: 10 scripted questions (2 per domain) → assert the chosen sub-agent from `Flow Run` entries. Results recorded. | Documented pass rate |
| 8 | `docs/bil_ai/PHASE-1-FOUNDATION.md` + update `DEVELOPMENT_STATUS.md` | — |

Out of Phase 1: RAG (Phase 2), any PREPARE or COMMIT tool, triggers, and work on live.

## 10. Decisions needed

* **D1** Upgrade the sim bench to the 16.61 image as in §7 (recommended). Live needs nothing.
* **D2** Which model provider to start with. You enter the API key in the desk at Flow Provider.
* **D3** Port `mes_resolve_scan` with a parity test (recommended) rather than refactor the MES prelude.
* **D4** Link to "Ahmad's ERPNext AI Assistant", or confirm that Flow's native features cover it.
* **D5** Defer `BIL Approval` and use Flow confirmation plus `BIL Action Log` tokens (recommended).
