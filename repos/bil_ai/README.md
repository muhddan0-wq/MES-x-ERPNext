# bil_ai — BIL AI (Business Intelligence Labourer)

ERPNext operations agents built on **Frappe Flow** (Frappe ≥ 16.60). Flow is the agent framework, model layer and
orchestrator; bil_ai adds the business agents, the tools they use and the safety rules around those tools.

Status: **Phase 1 (Foundation)**. See `docs/bil_ai/` in the repository for the brief, the audit and every
phase document.

## What is in Phase 1

* `BIL Coordinator` with five specialist sub-agents (Procurement, Manufacturing, Inventory, MES and OEE, Business
  Intelligence), declared in code (`bil_ai/agents/`) and synced by Flow through the `flow_agents` hook.
* READ discovery tools (`bil_ai/tools/discovery_tools.py`): companies, warehouses, workstations, item search,
  supplier search. Business logic lives in `bil_ai/services/`, never in prompts.
* `bil_action` (`bil_ai/permissions/access.py`): every tool is READ, PREPARE or COMMIT. PREPARE and COMMIT always
  need Flow's approval card, an idempotency key, and are written to `BIL Action Log`; COMMIT also needs the
  ERPNext permission and a single-use approval token from its PREPARE step, and its docstatus is re-checked.
* DocTypes `BIL Settings` (single) and `BIL Action Log` (audit, idempotency, approval tokens; read-only for
  everyone).
* Roles `BIL User`, `BIL Manager`; restricted trigger user `bil-ai-trigger@bil.local` (BIL User only).

## Install

```bash
bench get-app /path/to/bil_ai          # or copy into apps/ and pip install -e
bench --site <site> install-app bil_ai
```

Requires `erpnext`. `mes_oee` is optional (used from Phase 6, detected at run time).

The agents need a Flow Model. Add a provider and model in the desk (Flow → Settings → Models), optionally set
**BIL Settings → Default Model**, then:

```bash
bench --site <site> execute bil_ai.setup.sync     # write the agents now
bench --site <site> execute bil_ai.setup.status   # model, agents, tools
```

## Tests

```bash
bench --site <site> run-tests --app bil_ai
```

Tests use disposable data inside the test transaction (rolled back) and never need a model; model-dependent
routing tests are separate (see the phase documents).
