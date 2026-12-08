# MASTER DEVELOPMENT PROMPT — BIL (BUSINESS INTELLIGENCE LABOURER) AI OPERATIONS ASSISTANT

(The owner's brief, saved 2026-12-07. Phase sessions follow it together with
[AUTORUN.md](AUTORUN.md), [PHASE-0-AUDIT.md](PHASE-0-AUDIT.md) and [DEVELOPMENT_STATUS.md](DEVELOPMENT_STATUS.md).)

## 1. PROJECT OBJECTIVE

Build BIL AI (Business Intelligence Labourer), a comprehensive AI-powered ERP operations assistant using Frappe Flow as its foundation.

The objective is to extend the native Frappe Flow framework with specialised business agents that can understand, analyse and execute real ERPNext operations.

The final platform must combine:

* Frappe Flow's native agent orchestration.
* Ahmad's ERPNext AI Assistant's useful architectural concepts, including RAG, multi-site architecture, analytics presentation, local AI provider support and conversation history.
* Custom ERPNext business tools.
* SHRDC MES and OEE integration.
* Existing ERPNext barcode, serial number and batch tracking functionality.

Do not build an independent chatbot that duplicates Flow.
Flow must remain the underlying agent framework, model integration layer and orchestration foundation.
The custom application should be named: `bil_ai`

## 2. CORE ARCHITECTURE

```
BIL AI Assistant
|
v
Flow Agent Orchestrator
|
+-- Procurement Agent
+-- Manufacturing Agent
+-- Inventory and Traceability Agent
+-- MES and OEE Agent
+-- Business Intelligence Agent
|
v
Shared Tool and Intelligence Layer
|
+-- ERPNext Tools
+-- RAG Knowledge Retrieval
+-- Live Data Retrieval
+-- Permission Validation
+-- Approval Management
+-- Action Logging
|
v
Connected Systems
|
+-- ERPNext v16
+-- SHRDC MES / Appsmith
+-- OEE Calculator
+-- Barcode and Serial Tracking
```

The five specialist agents must operate under a central coordinator. The coordinator must:

1. Understand the user's request.
2. Identify the relevant business function.
3. Select the appropriate agent.
4. Pass the necessary context.
5. Allow agents to use their authorised tools.
6. Combine results when multiple agents are required.
7. Return one understandable response.

Agents must not independently duplicate the same business logic.

## 3. TECHNICAL REQUIREMENTS

Before development:

* Inspect the existing Frappe Framework version.
* Verify Flow availability and its installed APIs.
* Read the actual Flow source code and documentation.
* Inspect the existing ERPNext installation.
* Inspect existing custom applications.
* Identify available DocTypes and relationships.
* Inspect existing barcode and serial tracking implementations.
* Inspect the Appsmith MES integration.
* Identify the existing OEE calculation and data sources.
* Inspect existing API endpoints and authentication.

Flow requires Frappe Framework v16.60 or later.
Use Flow's supported Python interfaces to register custom agents, tools, skills and triggers through Frappe application hooks.
Do not assume APIs exist without verifying them against the installed version.
Do not modify Frappe core files.
Do not replace working ERPNext functionality with duplicated custom implementations.

## 4. SPECIALIST AGENTS

### AGENT 1 — PROCUREMENT

Responsibilities:

* Check actual stock availability.
* Check reserved and projected stock.
* Read BOM material requirements.
* Calculate material shortages.
* Prepare Material Requests.
* Compare suppliers.
* Retrieve supplier quotations and historical purchasing information where available.
* Compare purchasing prices and lead times.
* Prepare Purchase Orders.
* Monitor outstanding Purchase Orders.
* Track incoming materials and Purchase Receipts.

Required workflow: User requests production quantity → Identify finished product → Retrieve active BOM →
Calculate required materials → Check stock availability → Identify shortages → Compare suppliers →
Prepare Material Request → Request user approval → Execute approved action.

Do not automatically submit Purchase Orders or commit purchases without explicit authorisation.

### AGENT 2 — MANUFACTURING

Responsibilities:

* Create and monitor Work Orders.
* Read BOMs and subassemblies.
* Understand manufacturing operations.
* Retrieve operation sequences.
* Track Job Cards.
* Monitor workstation assignments.
* Monitor production progress.
* Compare planned and actual production.
* Identify delayed operations.
* Identify manufacturing bottlenecks.
* Monitor material consumption.
* Track finished goods production.

Understand the complete ERPNext manufacturing relationship:
BOM → Work Order → Work Order Operations → Job Cards → Stock Entries → Finished Goods.
The agent must understand relationships between documents rather than treating every document independently.

### AGENT 3 — INVENTORY AND TRACEABILITY

Responsibilities:

* Resolve scanned barcode values.
* Identify item codes.
* Retrieve serial numbers.
* Retrieve batch numbers.
* Identify current recorded locations.
* Check warehouse availability.
* Track material movements.
* Investigate stock discrepancies.
* Retrieve item history.

Integrate with the existing barcode and serial-number implementation.
Reuse existing resolver functions, including `mes_resolve_scan`, where appropriate and verified.
Respect the existing separation between serial numbers and batch identifiers.
A barcode identifies an item. ERPNext stores the complete traceability information.
Never create a second tracking database that conflicts with ERPNext.

### AGENT 4 — MES AND OEE

Responsibilities:

* Connect to the SHRDC MES backend.
* Retrieve workstation information.
* Retrieve production performance.
* Retrieve OEE calculations.
* Retrieve downtime events.
* Retrieve machine issues.
* Retrieve defect records.
* Monitor production targets.
* Calculate remaining parts.
* Calculate remaining production time.
* Identify bottlenecks.
* Explain workstation performance.

Use the existing OEE implementation as the source of truth. OEE must follow:
Availability = Runtime / Planned Production Time;
Performance = (Ideal Cycle Time × Total Count) / Runtime;
Quality = (Total Count - Defective Count) / Total Count;
OEE = Availability × Performance × Quality.

The assistant must not invent machine readings or substitute arbitrary values for unavailable data.
Support the existing MES simulator where actual machine connections are unavailable.
Use documented APIs rather than depending on Appsmith's visual interface.
Do not rebuild the MES or OEE calculator.

### AGENT 5 — BUSINESS INTELLIGENCE

Responsibilities:

* Financial summaries.
* Revenue and expenditure analysis.
* Sales performance.
* Outstanding invoices.
* Supplier performance.
* Inventory valuation.
* Stock movement analysis.
* Production output.
* Production efficiency.
* Period comparisons.
* Business charts and summaries.

Use permission-aware ERPNext reports and data retrieval tools.
Use live data for operational and financial questions.
Do not generate SQL from arbitrary natural-language input and execute it without validation.
All financial information must respect the user's ERPNext permissions.

## 5. SHARED INTELLIGENCE AND RAG

Implement a shared knowledge architecture using Flow's Knowledge functionality.
Knowledge categories:

1. General ERPNext and Frappe documentation.
2. Company SOPs and business policies.
3. Manufacturing instructions and assembly documentation.
4. Custom application documentation.
5. Technical integration documentation.

Use RAG for retrieving procedural and technical knowledge.
Use live ERPNext tools for operational data.
Do not use stale indexed information as a replacement for live stock, financial, manufacturing or OEE information.
Do not place sensitive employee, financial or restricted operational records in shared knowledge bases without an explicit access-control design.
Support automatic knowledge synchronisation where appropriate.

## 6. CUSTOM APPLICATION STRUCTURE

Create a maintainable Frappe application. Proposed modules:

```
bil_ai/
    hooks.py
    agents/        coordinator.py procurement.py manufacturing.py inventory.py mes_oee.py business_intelligence.py
    tools/         stock_tools.py purchasing_tools.py manufacturing_tools.py tracking_tools.py mes_tools.py analytics_tools.py
    integrations/  erpnext.py mes.py barcode.py
    knowledge/     indexing.py retrieval.py permissions.py
    approvals/     manager.py
    permissions/   access.py
    utils/         validation.py logging.py
    doctype/       bil_approval/ bil_integration/ bil_action_log/
    tests/
```

Adapt this structure to Frappe's conventions where necessary.
Keep business logic separate from agent instructions.
Agent prompts must not contain hardcoded ERPNext Item Codes, customer names, supplier names, warehouse names or workstation names.
Discover these dynamically from the connected ERPNext environment.

## 7. ACTION APPROVAL AND SECURITY

Implement three action categories.

READ: retrieve documents, check stock, read production data, analyse reports.
PREPARE: prepare Purchase Orders, Material Requests, Work Orders and other business documents.
COMMIT: submit documents, approve transactions, post Stock Entries, execute other irreversible or consequential operations.

READ actions can execute immediately if the user has permission.
PREPARE actions should display the proposed changes.
COMMIT actions require explicit authorisation and the necessary ERPNext permissions.

Additional requirements:

* Never bypass ERPNext permissions.
* Never expose API secrets to the language model.
* Prevent duplicate document creation.
* Validate all quantities, Item Codes and supplier information.
* Verify document status after execution.
* Record action history.
* Handle failures without falsely reporting success.
* Use idempotency protection for retryable operations.
* Use restricted accounts for automated triggers.

## 8. MULTI-SITE ARCHITECTURE

Design the application to support multiple ERPNext installations in the future.
Each installation must have its own site configuration, authentication credentials, integration settings,
knowledge configuration, agent configuration, permission context and audit records.
Never allow one site's data to leak into another site's context.
For the initial release, prioritise a single ERPNext installation.
Do not implement cross-site operations until the single-site implementation is stable.

## 9. AI MODEL CONFIGURATION

Use Flow's model configuration. Do not hardcode one AI provider.
Support compatible configured model providers, including cloud and local models where supported.
Allow different agents to use different models.
Consider reasoning capability, tool-calling reliability, response accuracy, latency, token consumption and operating costs.
Begin with one reliable model configuration and benchmark alternatives later.

## 10. DEVELOPMENT PHASES

Work sequentially.

* PHASE 0 — SYSTEM AUDIT: inspect the existing environment, versions, applications, integrations and data structures.
* PHASE 1 — FOUNDATION: create bil_ai, register tools and agents, establish the coordinator and implement logging.
* PHASE 2 — SHARED INTELLIGENCE: implement RAG, live data retrieval, permissions and context management.
* PHASE 3 — PROCUREMENT AGENT: implement and test purchasing workflows.
* PHASE 4 — MANUFACTURING AGENT: implement and test manufacturing workflows.
* PHASE 5 — INVENTORY AGENT: implement and test barcode, serial and batch tracking.
* PHASE 6 — MES AND OEE AGENT: integrate the SHRDC MES and existing OEE calculator.
* PHASE 7 — BUSINESS INTELLIGENCE: implement business analytics and reporting.
* PHASE 8 — ORCHESTRATION: connect agents, implement multi-agent requests, triggers and automation.
* PHASE 9 — PRODUCTION HARDENING: security testing, performance, error recovery, deployment and documentation.

## 11. TESTING REQUIREMENTS

Every agent must have independent tests. Test: correct agent selection, correct tool selection, accurate
ERPNext retrieval, custom DocType compatibility, permission restrictions, missing data handling, invalid
inputs, duplicate actions, approval handling, document creation, document submission, integration failures,
model failures.

Create realistic test scenarios using disposable test data.
Do not use live client data for experimental testing.
A phase is not complete merely because the code has been generated. It must be tested and its results documented.

## 12. DEVELOPMENT RULES

1. Do not attempt to implement all five agents at once.
2. Do not rewrite working ERPNext applications.
3. Do not hardcode demo-specific values.
4. Do not assume the contents of a DocType without inspecting its schema.
5. Do not invent API endpoints.
6. Do not bypass permissions for convenience.
7. Do not claim a feature works without testing it.
8. Keep existing functionality operational.
9. Use reusable Python tools rather than duplicating business logic in prompts.
10. Document every integration and dependency.
11. Make Docker deployment and persistent storage compatible with the existing environment.
12. Maintain compatibility with a fresh ERPNext installation that has the required custom applications installed.

## 13. SESSION MANAGEMENT

Work in clearly separated development phases. At the beginning of every phase: review previous phase
documentation, inspect the current code, identify incomplete tasks, verify existing functionality, and
state the objectives of the current phase.

At the end of every development session, provide:

1. What was implemented.
2. What files were created or modified.
3. What existing functionality was reused.
4. Tests performed.
5. Test results.
6. Known issues.
7. Remaining tasks.
8. Instructions to start the next development phase.

Maintain a DEVELOPMENT_STATUS.md file. Update it after every session.
Create a separate implementation document for every completed phase.
Do not proceed to the next phase automatically if the current phase has unresolved critical issues.

## 14. FINAL OBJECTIVE

A unified, reliable BIL AI Operations Assistant that can understand the business, retrieve accurate
information, coordinate multiple agents and execute authorised ERPNext operations. Build this as a
maintainable product that can be deployed to different ERPNext installations, not a hardcoded demonstration.
