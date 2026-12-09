# MES x ERPNext: system documentation

Status as of **2026-12-07**, branch `V2` (HEAD `41904ce`). This document describes what the MES is, how it was
built, its framework and architecture, every feature and how it works, the OEE logic, how the parts stay in
sync, and the main known issues. Each claim was checked against the code in this repository. Where something
is only described in a design note or was not verified on a running bench, it says so.

Related documents (each covers one slice; this one ties them together):

| Document | Covers |
|---|---|
| [SETUP-README.md](SETUP-README.md) | Step-by-step install and troubleshooting |
| [../README.md](../README.md) | Short overview and quick start |
| [OEE-ARCHITECTURE-ASSESSMENT.md](OEE-ARCHITECTURE-ASSESSMENT.md) | OEE design decisions (section 1 is out of date, see 9.14) |
| [EDGE-OEE-PLAN.md](EDGE-OEE-PLAN.md) | Planned change to take OEE machine state from edge devices (not built) |
| [SIMULATOR-GUIDE.md](SIMULATOR-GUIDE.md), [sim/README.md](../sim/README.md) | The disposable ERPNext simulator used for testing |
| [MES-x-ERPNext-Project-Report.docx](MES-x-ERPNext-Project-Report.docx) | Earlier Word report (4 Dec), mostly consistent with this document |

---

## Contents

1. What the MES is
2. The parts at a glance
3. How it was built
4. Framework and architecture
5. Features, page by page
6. The server API (`mes_*` endpoints)
7. OEE: how it works
8. How everything syncs
9. Main issues
10. Running and rebuilding it
11. Glossary

---

## 1. What the MES is

The MES (manufacturing execution system) is a shopfloor and planning front end for **ERPNext v16**. It does not
have a database of its own and does not replace ERPNext. ERPNext holds work orders, BOMs, job cards, workstations,
stock, batches, serial numbers and employees. The MES adds:

- a **planner** (New Plan, Schedule Board, Capacity) that turns sales demand into production plans, work orders and
  job cards, and lets a planner move jobs on a Gantt board;
- a **workstation queue** that shows each machine what is next;
- a **shopfloor station** where an operator badges in, picks a job, scans materials, issues stock, reports good
  units, records defects and raises machine problems;
- **supervisor and maintenance** screens for assembly workflows, defect decisions and machine issues;
- a **plant dashboard** with output, defects, availability and OEE.

Two design rules shape everything:

1. **ERPNext is the single source of truth.** The MES keeps no copy of work orders or stock. Every rule (shift
   hours, holidays, capacity, operation order, stock, batch and serial state) is enforced on the ERPNext side.
2. **Any ERPNext v16 site can be used with an API key.** Nothing is copied from the developer's machine. The
   installer creates what the MES needs on the target site.

What it is **not**: it does not read machine signals (PLCs, sensors). Machine running state is inferred from job
card time logs and from the reasons people record (see section 7 and section 9). It is also not multi-plant yet
(section 9).

---

## 2. The parts at a glance

| Part | Where | Technology | Role |
|---|---|---|---|
| Front end | `appsmith/app/MES_TEST.json` | Appsmith CE **v2.7.2** (pinned by digest) | Nine pages. Each page is one HTML/JS widget plus one REST query. |
| Server API | `box/erpnext/server_scripts/` | ERPNext **API Server Scripts** (Python) | 23 `mes_*` endpoints plus a shared `_prelude.py`. All business rules live here. |
| ERPNext data model | `box/setup/mes_schema.py` | Frappe DocTypes, custom fields, roles | 6 MES DocTypes, 3 child tables, 2 custom fields, 1 role. |
| Installer | `box/setup/mesbox.py`, `Dockerfile` | Python standard library only | Installs the ERPNext side and imports and wires the Appsmith app. Idempotent. |
| Start scripts | `start.ps1`, `start.sh`, `.env.example` | PowerShell / bash | Ask for the connection values and run Docker Compose. |
| Containers | `docker-compose.yml` | Docker Compose | `appsmith` (the front end) and `setup` (the installer, run once per start). |
| OEE engine | `repos/mes_oee/` | Frappe app with a framework-free Python engine | Calculates availability, performance, quality and OEE from ERPNext records. |
| Simulator | `sim/`, `sim/apps/erpsim_session/` | Frappe app on a disposable ERPNext copy | Produces realistic shopfloor activity to test the MES and OEE. Not part of production. |
| Docs | `docs/` | Markdown | Design notes, phase handovers, this document. |

Repository folders outside the MES core (for example `docs/bil_ai/`, the BIL AI operations assistant audit) are not
part of the MES.

---

## 3. How it was built

The timeline below comes from the ERPmemory vault (past build sessions), the existing Word report and git
history. The git history on this branch starts on 1 December 2026, so the earlier work is documented in the vault
and in the `erpnext-copilot` repository the server scripts were copied from
([box/erpnext/SOURCE.md](../box/erpnext/SOURCE.md)).

| Date (2026) | What happened |
|---|---|
| 20 to 23 Nov | Low-code experiments (Lowdefy v7) against an ERPNext v16 sandbox: API connection, a 3D workflow, a dashboard. They showed that a front end on ERPNext's REST API works. Lowdefy was then set aside. |
| 24 Nov | MES Phase 1: work orders and finite scheduling for a demo company. The "MES in a box" idea (one repository that installs onto any site) is written down. |
| 25 Nov | Barcode and QR scanning in Appsmith. ERPNext roles for operators (Manufacturing User and Manager). |
| 26 Nov | Shopfloor reset (BOM orders, stock, batch labels). A batch and inventory discrepancy is traced and fixed. |
| 27 Nov | Demo build preparation: reset script, runbook, barcode sheets, scheduled work orders. |
| 1 to 2 Dec | Work Order DocType corrected against an earlier build. Demo ERPNext upgraded to 16.61. The `mes_oee` engine is written (`feat(mes_oee)`, 1 Dec). The AppSmith export is added to the repo. |
| 2 Dec | MES made portable: start scripts, the setup container, the installer. "Host not allowed" fixed by pinning `host.docker.internal` to IPv4. Work Order page restored. |
| 2 to 4 Dec | Simulator built in phases 1 to 13 (`erpsim_session`), each phase in its own session with a handover file. On 3 Dec (phase 11) the MES Plant Dashboard began showing simulated OEE. |
| 4 Dec | Simulator runner service and safety audit. The `mes_oee` API gains the simulator clock (`b8b502f`). The Word report is written while Phase 13 (end-to-end tests and docs) is still in progress. |
| 7 Dec | Simulator writes planned idle as Downtime Entries, so the MES availability matches the simulator console (`2f9d110`). Plan for edge-device OEE drafted (`EDGE-OEE-PLAN.md`, not built). |

**Working method.** Each simulator phase had a handover file (`docs/START-PHASE-n.md`) listing what to read first,
had to pass its tests before the next began, and ended with a progress-log entry. Scope rules were written down
(for example: live ERPNext and commits are off-limits to unattended runs).

---

## 4. Framework and architecture

### 4.1 Layers

```
 Browser (operator / supervisor / planner)
   │  http://localhost:8081  (live)      http://localhost:8082  (simulator copy)
   │  (simulator, since 2026-12-09: the web MES at http://localhost:8010/mes/, see below and docs/MES-WEB.md)
   ▼
 AppSmith CE v2.7.2 ── 9 pages, each = 1 custom widget (sandboxed iframe) + 1 REST query "Erp"
   │  Erp query runs on the AppSmith server with the token stored in datasource "ERPNext"
   │  POST {{path}}  body {{body}}      (live: http://host.docker.internal:8000)
   ▼
 ERPNext v16 (Frappe)  ── /api/method/mes_*  →  API Server Scripts (23)
   │                       = _prelude.py  +  one script per endpoint (rendered per site by the installer)
   │                       /api/method/mes_oee_dashboard, mes_oee_board  →  Server Scripts  →  mes_oee.api.*
   │  reads/writes standard DocTypes: Work Order, Job Card, Job Card Time Log, Stock Entry, BOM, Workstation,
   │  Workstation Working Hour, Holiday List, Production Plan, Batch, Serial No, Item, Employee, Downtime Entry...
   │  reads/writes MES DocTypes: MES Material Scan, MES Defect Report, MES Machine Issue, MES Batch Genealogy,
   │  MES Assembly Workflow (+ child tables), MES Workflow Binding
   ▼
 MariaDB (the ERPNext site)
```

Each layer can be replaced as long as its contract holds: the widget contract (`onCall` in, `storeValue` out),
the `mes_*` endpoint contract (JSON in, JSON out) and the ERPNext document contract (the standard DocTypes).

### 4.2 Why it is built this way

- **Secrets stay on the server side.** The browser never sees the ERPNext API key. Only AppSmith's server holds it.
  In the web MES (`repos/mes_web`, pages at `<ERPNext>/mes/<page>`) there is no key in the path at all: the same
  widgets call ERPNext with the signed-in person's session, and `mes_operator` binds the operator to that person
  (docs/MES-WEB.md).
- **Rules live in one place.** The widgets only display and send. Every check runs in an ERPNext server script
  using ERPNext's own methods, so ERPNext's stock validation still applies.
- **Idempotent setup.** The installer can run any number of times and converges to the same state.
- **No code generation step.** The app is one exported JSON file and the server scripts are plain Python files.

### 4.3 Request lifecycle (one click)

This is the same for every page. The code is the shared `MES` object at the top of each page's widget script
(in `appsmith/app/MES_TEST.json`, the custom widget's `srcDoc.js`).

1. The user clicks. The page calls `MES.post(method, args)`. On the Shopfloor page, `api()` adds
   `operator: appsmith.model.user`, the signed-in AppSmith user's email.
2. `MES.request()` makes a random request id, stores a pending promise, and raises the Appsmith event
   `onCall` with `{id, method, path: "/api/method/<method>", body}`.
3. The widget's `onCall` handler checks that `path` matches `^/api/method/mes_[a-z_]+$`. Anything else is
   answered with "Blocked". It then runs the `Erp` query with `path` and `body`.
4. Appsmith makes the REST call to ERPNext, authenticated as the MES API user (`token key:secret`).
5. ERPNext checks the API user's roles in `_prelude.py` (`ROLES`) and runs the script. The script validates,
   writes through the document API or ERPNext's own methods, and returns `message`.
6. Appsmith stores the result in `mesResp_<id>` as `{ok, data}` or `{ok: false, msg}`.
7. The model changes, `onModelChange` calls `MES.deliver()`, and the pending promise resolves. `errText()` turns
   ERPNext's error messages into readable text. A missing endpoint produces a clear "MES is not installed" message.
8. A request with no answer after 120 seconds is rejected.

There is no websocket or push channel. Pages fetch when they open and on their own timers (section 8).

### 4.4 The server-script framework

Each `mes_*` endpoint is an **API Server Script** in ERPNext: `script_type = API`, `api_method` equal to the
script name, `allow_guest = 0`. The installer builds each script body as:

```
prelude (_prelude.py, with the site values filled in)  +  the endpoint's own code
```

Server scripts run in separate namespaces, so the prelude passes state explicitly. Everything shared lives in a
dict named `M`, and every helper takes `M` as its first argument (for example `M["operator"](M, "operate")`).

The prelude provides:

| Helper group | Examples | Purpose |
|---|---|---|
| Site settings (`M`) | `COMPANY`, `PLANT_FLOOR`, `WH` (stores, WIP, finished goods), `HORIZON_DAYS`, `SF` (shopfloor settings: `API_USERS`, `EMPLOYEE_COMPANIES`, `OPEN_ISSUE`, `BLOCKING_DEFECT`, `UNIT_DOCTYPE`) | Values written by the installer into every script (`@@SITE@@` placeholder) |
| Access | `mes_operator` | Resolves the `operator` email to an enabled ERPNext user and their shopfloor rights (operate, supervisor, maintenance, admin) |
| Badges | `mes_find_employee`, `mes_employee` | Resolves an ID badge (Employee ID, attendance device ID or full name) and checks it is an active employee of the plant company |
| Calendar | `mes_calendar`, `mes_conflicts` | Shifts, breaks, holidays and capacity per workstation; detects overlapping bookings |
| Scans | `mes_resolve_scan`, `mes_batch_state`, `mes_batch_split`, `mes_unit_state` | Works out what a scanned code is (tracked unit label, serial, batch, barcode or item code) and its state |
| Materials | `mes_materials`, `mes_kits`, `mes_gate` | Required versus verified materials per work order; "complete sets"; every reason production may not start or finish |
| Stock | `mes_batch_moves`, `mes_attach_units`, `mes_batch_available` | Batch and unit bookkeeping for stock entries |
| BOM | `mes_bom_tree`, `mes_bom_node`, `mes_bom_diff`, `mes_signature` | Walks the BOM, makes the workflow signature, and compares live BOM changes against an approved workflow |
| Files | `mes_attach`, `mes_files`, `mes_item_image` | Private attachments on MES records; item photos |
| Notify | `mes_notify` | Sends an ERPNext notification to roles or users |

Errors are raised with `frappe.throw(...)` and reach the user as readable messages. Every write that the
shopfloor needs to be retried safely (scans, defects, machine issues) carries a `request_id`; a repeated
request is recognised and not counted twice.

### 4.5 The data model

**MES DocTypes** (`box/setup/mes_schema.py`, all created by the installer):

| DocType | Naming | Purpose |
|---|---|---|
| MES Material Scan | `MES-SCN-.#####` | Every scan attempt at a station, valid or not. The unit key is unique, so two people cannot record the same unit. |
| MES Defect Report | `MES-DEF-.#####` | A defect on a material or finished unit, with photos. Its status can block start or completion. |
| MES Machine Issue | `MES-MCH-.#####` | A machine problem from the andon button: type, severity, machine status (Operating Normally, Experiencing Problems, Stalled, Completely Down) and workflow status. |
| MES Batch Genealogy | named by `output_batch` | Which input batches went into an output batch (child table: MES Batch Genealogy Input). |
| MES Assembly Workflow | `MES-WF-.#####` | Steps for a finished product, approved versions, sync state against the BOM (child tables: MES Assembly Step, MES Assembly Version). |
| MES Workflow Binding | named by `work_order` | Which workflow version a work order uses. |

**Custom fields** (on standard DocTypes): `Job Card.custom_work_instructions` and `Production Plan.custom_mes_tag`
(marks plans the MES made, and "history" plans for simulated data).

**Roles and users.** The installer creates the role **MES Batch Reader** (read on Batch) and a dedicated ERPNext
user `mes-box-api@mesbox.local` with the roles **Manufacturing User, Manufacturing Manager, Stock User and MES
Batch Reader**. AppSmith uses that user's key; the admin key is used only for installation.

**Standard ERPNext objects the MES uses.** Work Order, BOM and BOM Operation, Production Plan, Job Card and Job
Card Time Log (the actual production clock), Stock Entry (material transfer for manufacture, and manufacture),
Bin, Batch, Serial No, Item and Item Barcode, Workstation and Workstation Working Hour, Holiday List, Plant Floor,
Employee, Downtime Entry (used by OEE), Comment and Notification.

**Optional companion apps.** Unit-level scanning uses the `Tracked Item` DocType from the `item_tracking` app and
barcode labels use `barcode_shrdc`. Neither is installed by the MES installer. The endpoints check whether they
exist and fall back to serials, batches and item codes (`M["has_units"]`).

---

## 5. Features, page by page

The nine pages are the nine AppSmith pages in the export. Endpoint names are the server scripts in section 6.

### 5.1 Work Orders (`mes_work_orders`)
Lists work orders for the plant company with status, lateness and progress, plus KPI tiles.
Filters: status (including "Late"), item, search, plan, and a toggle to show history plans. The tiles count every
work order in scope and ignore the status filter. Clicking a row opens Work Order Detail.

### 5.2 Work Order Detail (`mes_work_order_detail`, `mes_work_order_action`, `mes_work_orders`)
- Header and progress bars (units produced; materials issued).
- Actions listed above depend on the order's state.
- Operations with their job cards, and materials compared with stock in the stores warehouse.
- Actions (`mes_work_order_action`): **stop**, **resume** and **close** (ERPNext's own work order methods);
  **issue** (a Material Transfer for Manufacture stock entry from stores to WIP, built with ERPNext's
  `make_stock_entry`, then inserted and submitted); **finish** (a Manufacture stock entry). A batch-tracked product
  gets an output batch and an MES Batch Genealogy record on finish.
- ERPNext's stock validation applies unchanged to every stock entry.

### 5.3 New Plan (`mes_create_plan`)
Choose finished goods and quantities with start dates. The endpoint explodes the active BOMs, returns the
sub-assemblies, and (with `preview = 1`) changes nothing. Creating a plan writes a Production Plan tagged
`custom_mes_tag = "mes-api"` with combined sub-items, submits it, then creates and submits the work orders in BOM
order, so each parent starts when its children finish. It refuses a product with no active BOM.

### 5.4 Schedule Board (`mes_schedule_board`, `mes_reschedule_job_card`)
A Gantt view: one row per workstation, one block per scheduled job card, over a date range (default: 7 days back
and 60 ahead). Drag a block to move it. `mes_reschedule_job_card` is the validated replacement for ERPNext's
`planner_shift_job_card`. It refuses the move when:

- the job card is not open and not yet started;
- the workstation is not on the plant floor, or is a different workstation type;
- the new start is in the past, beyond the horizon, on a holiday, or outside a shift;
- the time would exceed the workstation's `production_capacity`;
- it would start before the previous operation (or a needed sub-assembly) ends, or end after the next one starts.

Otherwise it rewrites the scheduled time blocks (split across shifts and days) and mirrors the change on the work
order operation. `dry_run` checks without writing.

### 5.5 Capacity (`mes_workstation_load`)
Scheduled minutes against available minutes (shift minutes times capacity; zero on holidays) for each workstation
and day. Default range is 14 days.

### 5.6 Workstation Queue (`mes_workstation_queue`)
For one workstation: unfinished job cards scheduled up to the end of the chosen date, overdue first, in scheduled
order, plus anything completed today. Start, pause, resume and complete call ERPNext's standard job card methods
(`start_timer`, `pause_job`, `resume_job`, `complete_job_card`) through the standard document API. The page
refreshes every 60 seconds unless a dialog is open.

### 5.7 Shopfloor (`mes_sf_badge`, `mes_sf_jobs`, `mes_sf_job`, `mes_sf_scan`, `mes_sf_issue`, `mes_sf_progress`, `mes_sf_defect`, `mes_sf_machine_issue`, `mes_sf_dashboard`, `mes_sf_admin`)

The operator-facing station. It is the largest page (about 340 KB of JavaScript, including a bundled jsQR QR
decoder used for camera scanning). Flow:

1. **Badge in.** The operator scans an ID badge. `mes_sf_badge` returns the employee who is then recorded on every
   scan, issue, time log and report from this station.
2. **Pick a job.** `mes_sf_jobs` lists the station's open job cards, or all open job cards for an order. Each card
   shows its status, and `mes_sf_job` returns one card's detail: materials with verification state, scans,
   defects, machine issues, progress and the back end's own list of what still blocks start or completion.
3. **Scan materials.** `mes_sf_scan` validates each scan against the work order's BOM materials and the live unit
   or stock state. Accepted scans count towards verification. Every attempt is stored as an MES Material Scan.
   The work order row is locked for the request, so two people cannot record the same unit or overshoot a quantity.
4. **Issue materials.** `mes_sf_issue` creates the stores-to-WIP stock entry for the quantity not yet transferred,
   and reports shortages in plain language first.
5. **Progress.** `mes_sf_progress` with `action` = `start`, `report`, `pause` or `complete`:
   - `start` opens a Job Card Time Log;
   - `report` and `pause` close it with the good quantity made;
   - `complete` submits the job card, and ERPNext updates the work order operation.
   The back end re-checks every gate on each call (materials verified, defects decided, machine not down,
   quantity valid), so the page cannot skip them.
6. **Defect.** `mes_sf_defect` records a defect with photos (stored as private files). It moves no stock:
   disposition is a supervisor decision. A defective unit that was verified stops counting as verified.
7. **Andon (machine issue).** `mes_sf_machine_issue` stores an MES Machine Issue on the workstation, raises its
   priority to match the machine state, attaches photos and notifies maintenance and manufacturing managers.
   **A "Completely Down" machine blocks starting or completing job cards on that workstation** until the issue is
   resolved.
8. **Dashboard and my reports.** `mes_sf_dashboard` (the plant view, see 5.9) and `mes_sf_admin` with
   `my_reports` (the operator's own defects and machine issues).

Permissions: anyone with Manufacturing User (or Maintenance) can operate. Supervisors (Manufacturing Manager) and
System Managers have supervisor rights, which the operator-side checks enforce.

### 5.8 Shopfloor Admin (`mes_wf_discover`, `mes_wf_workflow`, `mes_sf_admin`)
For supervisors and maintenance.

- **Assembly workflows** (`mes_wf_workflow`, supervisor only): list workflows, generate a draft from the ERPNext BOM
  (never overwriting an approved one), get a workflow with its history, save a new version, approve a version,
  archive, check sync against live BOMs (flag only, never delete), and acknowledge a BOM change as the new baseline.
  Shopfloor operators only see approved versions.
- **Discovery** (`mes_wf_discover`): lists finished products (items with an active BOM that no other active BOM
  uses as a component), with a summary of their BOM tree. Flags missing images, cycles and other problems.
- **Defect review** (`mes_sf_admin`, supervisor): update a defect's status and disposition, with comments.
- **Machine issues** (maintenance): update status, assignee and notes. A supervisor may only acknowledge.
  Defects and machine issues trigger an ERPNext notification to the relevant roles (`M["notify"]`).
- **Void scan** (supervisor): withdraw a valid scan that was made by mistake, with a reason.
- **Overview**: open defects, machine issues and recent invalid scans.

### 5.9 Plant Dashboard (`mes_sf_dashboard`, `mes_oee_dashboard`, `mes_oee_board`)
Three data sources feed one page, refreshed every 30 seconds:

- **Plant view** (`mes_sf_dashboard`): output today and this week, hourly output, station table, event feed,
  defect charts, and the schedule attainment figure.
- **OEE card** (`mes_oee_dashboard`): plant and per-station A, P, Q and OEE from the `mes_oee` engine, with
  targets. It shows "OEE engine not reachable" if `mes_oee` is not installed on the ERPNext site.
- **Machines** (`mes_oee_board`): one tile per workstation with the state the MES knows, an OEE ring with an
  A/P/Q selector, good parts and parts per hour, and a detail view per machine.

Note that the first two sources both report "Availability" and "Performance" with different definitions. See 9.5.

### 5.10 Notes that apply to all pages
- Every page works on the plant company and plant floor set at install time.
- Times from ERPNext are naive local times (site time zone, Asia/Kuala_Lumpur in the demo). The widgets keep them
  naive and do not convert them.
- The page JavaScript can call only `/api/method/mes_*`. This is enforced by the widget (see 9.2).

---

## 6. The server API (`mes_*` endpoints)

All 23 are API Server Scripts with `allow_guest = 0`. Callers are Appsmith (the MES API user) or the installer
(smoke test). "Pages" lists which of the nine pages call the endpoint in the export.

| Endpoint | Method | Reads | Writes | Pages | Notes |
|---|---|---|---|---|---|
| `mes_work_orders` | POST | Work Orders, KPI tiles | none | Work Orders, Detail | History plans (`custom_mes_tag` = `history-*`) hidden by default |
| `mes_work_order_detail` | GET/POST | WO, operations, job cards, stores bins | none | Detail, Shopfloor | Allowed actions per state |
| `mes_work_order_action` | POST | WO, batches | stop, resume, close; issue and finish stock entries; output batch; MES Batch Genealogy | Detail | Batch items are issued from scanned batches |
| `mes_create_plan` | POST | BOM explosion, workstations | Production Plan, Work Orders | New Plan | `preview = 1` writes nothing |
| `mes_schedule_board` | GET/POST | job cards, workstations | none | Schedule Board | Gantt data |
| `mes_schedule_conflicts` | GET | job cards, capacity | none | **none in export** | Overbooked slots; no caller in the pages |
| `mes_reschedule_job_card` | POST | job card, WO, capacity, shifts | job card times | Schedule Board | `dry_run` available |
| `mes_workstation_load` | GET/POST | shifts, holidays, job cards | none | Capacity | Scheduled vs available minutes |
| `mes_workstation_queue` | POST | job cards, workstations | via ERPNext job card methods | Workstation Queue | No workstation = list of stations |
| `mes_sf_badge` | POST | Employee | none | Shopfloor | Badge resolution |
| `mes_sf_jobs` | POST | workstations, open job cards | none | Shopfloor | `work_order` lists that order's cards at every station |
| `mes_sf_job` | POST | job card, materials, scans, gates | none | Shopfloor | The "what blocks me" list |
| `mes_sf_scan` | POST | scan resolution, bins, batch state | MES Material Scan | Shopfloor | Row lock plus `request_id` idempotency |
| `mes_sf_issue` | POST | bins, scanned batches and serials | Material Transfer for Manufacture stock entry | Shopfloor | Submitted |
| `mes_sf_progress` | POST | job card, gates | Job Card Time Log; Job Card submit | Shopfloor | `start`, `report`, `pause`, `complete` |
| `mes_sf_defect` | POST | job card, WO, item | MES Defect Report (+ private files) | Shopfloor | Blocking statuses gate start and completion |
| `mes_sf_machine_issue` | POST | workstation | MES Machine Issue, notification | Shopfloor | "Completely Down" blocks the station |
| `mes_sf_admin` | POST | defects, issues, scans | status updates, void scan, comments | Shopfloor, Shopfloor Admin | Actions by role |
| `mes_sf_dashboard` | POST | time logs, machine issues, defects, shifts | none | Plant Dashboard, Shopfloor | Own availability and schedule attainment (not mes_oee) |
| `mes_wf_discover` | POST | BOMs, images, operations | none | Shopfloor Admin | Finished products and BOM trees |
| `mes_wf_workflow` | POST | BOMs, workflows | MES Assembly Workflow versions | Shopfloor Admin | Supervisor only |
| `mes_batch_create` | POST | Item, Batch | Batch, Material Receipt stock entry | **none in export** | Roles: Manufacturing Manager, Stock Manager |
| `mes_batch_labels` | POST | Item, Batch | Barcode Printing document | **none in export** | One label per batch |

Two MES scripts reach ERPNext's own standard methods rather than writing fields directly, on purpose: stock entries
use `work_order.make_stock_entry`, and job card state changes use the standard job card methods. That keeps
ERPNext's validation and its audit trail in effect.

The three endpoints marked "none in export" are still installed on every site. Either the pages that called them
were removed or they were written for another front end. See 9.10.

---

## 7. OEE: how it works

OEE is calculated by the **`mes_oee` engine**, a framework-free Python package
(`repos/mes_oee/mes_oee/engine/`) wrapped by a Frappe app. The app reads ERPNext records, runs the engine, and
returns the result through whitelisted methods. All calculation is on the server. The browser only renders.

### 7.1 Where the pieces are

| File | Role |
|---|---|
| `engine/calc.py` | `calculate_oee()`: segments the shift by precedence, computes A, P, Q, OEE, the losses and the data-quality issues |
| `engine/config.py` | Cycle standards (ideal seconds per unit, effective-dated), shifts with breaks, downtime rules, targets |
| `engine/events.py` | Machine events, de-duplication, validation |
| `engine/spc.py` | Consistency analytics: X-bar/R and I-MR charts, Nelson rules, p-chart (warnings only) |
| `engine/simulator.py` | Virtual machine used by the engine's own demos and tests |
| `plant.py` | The ERPNext adapter: Workstation hours, Job Card time logs, Downtime Entries, OEE Settings and standards into engine input; sums results to station and plant level. No `frappe` import. |
| `api.py` | Whitelisted `get_oee`, `get_workstation_oee`, `get_oee_board`. Reads with permission checks. |
| `board.py` | The Machines tile data: current state and per-hour series |
| `install.py` | Installs OEE Settings defaults and the API Server Scripts `mes_oee_dashboard` and `mes_oee_board` |
| `mes_oee/doctype/` | OEE Settings (single), OEE Cycle Standard, OEE Downtime Rule |

### 7.2 The formulas

All time is in seconds. All ratios are fractions (0.873 = 87.3 %). A missing input gives `null` with a reason,
never an invented value. Values above 100 % are returned unchanged and flagged.

```
Planned Production Time (PPT) = shift time  −  planned breaks  −  planned downtime  −  unknown time (excluded)
Operating Time                = time the machine is RUNNING

Availability (A) = Operating Time / PPT
Performance  (P) = Σ (ideal cycle time_i × total units_i) / Operating Time
Quality      (Q) = good units / total units
OEE              = A × P × Q

total units = good + rejected (rejected = process loss)
```

Definitions as returned by the API: availability = operating time over planned production time; performance =
ideal cycle time times units made over operating time; quality = good over total; OEE = the product.

**Worked example (illustrative numbers, not from a real run).** One workstation, one shift of 480 minutes:
30 minutes of planned breaks and 15 minutes of planned downtime (for example a changeover within its allowance).

| Quantity | Value |
|---|---|
| PPT | 480 − 30 − 15 = 435 min = 26,100 s |
| Operating time | 330 min = 19,800 s |
| Ideal cycle time | 48 s per unit |
| Total units | 400 (380 good, 20 rejected) |
| Ideal time | 48 × 400 = 19,200 s |
| **A** | 19,800 / 26,100 = **75.9 %** |
| **P** | 19,200 / 19,800 = **97.0 %** |
| **Q** | 380 / 400 = **95.0 %** |
| **OEE** | 0.759 × 0.970 × 0.950 = **69.9 %** |

### 7.3 How the shift is split (the precedence rule)

The shift window is cut into segments. Each segment gets exactly one category, using this precedence (highest first):

1. **Planned break**: gaps between a workstation's working-hour rows. Never a loss, whatever the machine reports.
2. **Planned downtime**: a downtime reason that has an OEE Downtime Rule with `planned = 1`. If the rule has a
   maximum allowance (for example changeover 15 min), the time beyond it becomes unplanned, and an
   `PLANNED_ALLOWANCE_EXCEEDED` issue is raised.
3. **Unplanned downtime**: any other downtime reason. Reasons without a rule are unplanned. Nothing is excluded
   by default.
4. **Running**: time covered by a job card time log (see 7.4).
5. **Stopped with no reason**: "Stopped - no reason recorded".
6. **Unknown**: no machine state at all. Counted as a loss unless the setting says otherwise.

Overlapping downtime is counted once. The engine notes the overlap as an `OVERLAPPING_DOWNTIME` info item.

### 7.4 Where each input comes from (ERPNext → engine)

| Engine input | ERPNext source | Notes |
|---|---|---|
| Machine | Workstation | Only workstations with working hours, time logs or downtime in the window are included |
| Shift and planned breaks | Workstation Working Hour rows for the day | Window = first start to last end; gaps between rows = planned breaks. No rows: OEE Settings default shift, or skipped. |
| Holidays | Workstation's Holiday List | Skipped unless work was logged (then `WORK_ON_HOLIDAY`) |
| **Running** | Union of Job Card Time Log intervals on the workstation | Overlapping logs count once (`PARALLEL_JOB_CARDS`). An open log runs until `as_of` (`OPEN_TIME_LOG`). |
| Not running | Any shift time that no time log covers | An unplanned loss labelled "No job card running". It has the lowest precedence, so a Downtime Entry over the same time wins. |
| Good units | Time log `completed_qty` | **Spread evenly over the log's duration**, so each unit gets a timestamp (see 9.4) |
| Rejected units | Job Card `process_loss_qty` | Placed at the end of the job card's last log |
| Downtime | ERPNext **Downtime Entry** (workstation, from, to, stop reason) | Reasons matched case-insensitively to OEE Downtime Rules |
| Ideal cycle time | **OEE Cycle Standard** (workstation + item, effective-dated) | Fallback (on by default, OEE Settings → Use BOM Operation Time): Job Card `time_required × 60 / for_quantity`, the fastest rate seen. Each item reports its `standard_source`. |
| Targets | OEE Settings | Defaults: OEE 85 %, availability 90 %, performance 95 %, quality 99 % |

Multi-day windows run the engine for each workstation and each day, then **add up the seconds and units**.
Ratios are recomputed from those sums, never averaged. The plant figure is built the same way from the
workstations. Performance leaves out a workstation that ran with no ideal cycle time, lists it in
`performance_excluded`, and flags the figure `PERFORMANCE_PARTIAL`. It is never treated as 100 %.

### 7.5 Data-quality issues

Every result carries an `issues` list with a code, a severity and a count. The main codes:

| Code | Meaning |
|---|---|
| `MISSING_IDEAL_CYCLE_TIME` | No standard for that item on that machine; performance is `null` |
| `PERFORMANCE_ABOVE_100` | Performance over 100 %: the ideal cycle time is probably too slow, or units/run time are wrong |
| `UNITS_OUTSIDE_RUNNING` | Units recorded while the machine was not running |
| `DOWNTIME_WHILE_RUNNING` | A reported stop overlaps time that was recorded as running (the stop wins) |
| `OPEN_DOWNTIME`, `OPEN_TIME_LOG`, `PARTIAL_WINDOW` | Something still in progress |
| `NO_SHIFT`, `UNKNOWN_STATE_TIME` | No working hours to measure against, or time without state |
| `PLANNED_ALLOWANCE_EXCEEDED` | A planned stop ran past its allowance |
| `PARALLEL_JOB_CARDS` | Two time logs overlap on one machine (time counted once, units from both) |
| `FRACTIONAL_QTY` | A non-whole quantity was rounded |

### 7.6 Where the OEE numbers appear

- **Plant Dashboard → OEE card**: `mes_oee_dashboard` → `mes_oee.api.get_oee`.
- **Plant Dashboard → Machines**: `mes_oee_board` → `mes_oee.api.get_oee_board`, with per-hour series.
- **Simulator console OEE card** (port 8010): the same engine, fed by the simulator's own events (`erpsim_session.oee`).
  It is not the MES source.

---

## 8. How everything syncs

### 8.1 The sync model

There is **no push**. The MES is a set of pull-based pages on top of one source of truth:

| Trigger | What happens |
|---|---|
| Page opens | The widget requests what it needs (for example `mes_work_orders`). |
| Timer | Plant Dashboard refreshes every **30 s**; Workstation Queue every **60 s** (paused while a dialog is open). Shopfloor reloads its job list after the actions that change it. |
| User action | The action endpoint validates and writes. The page then re-reads the affected records. |
| ERPNext event | Notifications go to ERPNext users when a machine is down or a defect needs a decision. |

Concurrency is handled on the server:

- **Row locks** on the work order (and on a tracked unit's row) while a scan or stock entry is recorded, with
  `unit_key` unique on MES Material Scan, so two people cannot record one unit.
- **`request_id` idempotency** on scans, defects and machine issues. A retried request is recognised and not
  counted twice.
- **Gates** re-checked on every progress call, so a stale screen cannot start or finish a job that is blocked.

### 8.2 The sync paths

| From → to | Mechanism | Direction | Consistency |
|---|---|---|---|
| Browser → AppSmith widget → ERPNext | `onCall` event, then the `Erp` REST query | Request | Synchronous; 120 s timeout |
| ERPNext → browser | `storeValue("mesResp_<id>")` → model change → promise | Response | Same request |
| Shopfloor → ERPNext job cards | `mes_sf_progress` writes time logs and submits the job card | Write | Standard ERPNext validation |
| Shopfloor → ERPNext stock | `mes_sf_issue`, `mes_work_order_action` create stock entries | Write | ERPNext stock validation; submitted entries are the record |
| ERPNext job cards → OEE | `mes_oee` reads Job Card Time Logs, Job Card quantities and Downtime Entries at request time | Read | Computed on each request; no stored copy |
| Simulator → ERPNext | The simulator writes the same documents a shopfloor would: stock entries, time logs, Downtime Entries (including planned idle, since 7 Dec) | Write | So the MES reads the same records as the simulator |
| Simulator → simulator console | The simulator keeps its own events and computes OEE from them | Read | Matches the MES only if both see the same inputs (see 9.3 and 9.4) |
| Repository → live site (configuration) | Re-running the installer | Push | Installer re-renders scripts; re-imports the app if its build changed (see 9.9) |

### 8.3 Keeping the copies in step

- **Server scripts are copied** from the `erpnext-copilot` repository (`box/erpnext/SOURCE.md`, pinned commit).
  The only local change is that `API_USERS` and `EMPLOYEE_COMPANIES` read values the installer supplies. Updating
  means copying the newer files back and re-applying that change.
- **DocType definitions are copied** from the same repository's installer (`box/setup/mes_schema.py`).
- **The AppSmith app is one JSON file.** The installer fills in datasource settings and site-specific labels at
  import time (section 4.5 and `mesbox.py` `app_replacements`).
- **The installer checks its work.** It verifies that every `mes_*` file is an enabled API Server Script whose
  `api_method` equals its name, then calls four endpoints as the MES API user (smoke test). It also checks the
  operator setup and the site's readiness (Server Scripts enabled, the key's rights).

### 8.4 The simulator and the MES

The simulator (`sim/`) is a separate, disposable ERPNext copy on port **8010**, with its own MES: the web MES served by
the sim ERPNext at **8010/mes/** (same pages without AppSmith, [MES-WEB.md](MES-WEB.md)), or the AppSmith copy on **8082**.
The live system is on **8000** (ERPNext) and **8081** (MES). The simulator's scripts refuse to touch the live
ports, volumes or database (`sim/erpsim.py` guards). Its purpose is to produce realistic data:

- **Machine states**: nine states with an explicit transition table: running, idle, down, repairing, setup,
  starved, blocked, quality hold and offline (`sim/apps/erpsim_session/erpsim_session/machine_state.py`).
- **Production generator**: time-driven from a seeded plan. The same seed and parameters give the same events and
  the same OEE, so runs can be repeated.
- **Downtime Entries for every stop**, so the MES can explain each stop from ERPNext documents alone.

Its key test: the MES OEE and the simulator console OEE for the same session should agree. They do not agree in
general, for the reasons in 9.3 and 9.4 (inputs differ), and the engine change in 9.7 must be kept in step.

---

## 9. Main issues

Ranked by how much they matter for the MES in production. "Verified" means the code was read and the behaviour
follows from it. Items marked "to verify on a bench" depend on ERPNext behaviour that this repository does not
show.

### 9.1 Operator identity is asserted by the client (high)
The shopfloor sends the operator as `appsmith.model.user` in the request body
(`operator()` in the Shopfloor page's widget script, around line 262). The server accepts that email
as-is and checks only that it is an enabled ERPNext user with the right roles (`_prelude.py`, `mes_operator`,
lines 115 to 137). All calls come from one shared API user. So the audit trail (who scanned, who defected, who
approved a defect) is only as trustworthy as the AppSmith session and the widget code.

**Mitigation to consider:** derive the operator on the server from the AppSmith user identity, or give each
operator their own API key.

### 9.2 The "only mes_* paths" rule is enforced in the browser (high)
The rule that the page may call only `/api/method/mes_[a-z_]+` is checked in each widget's `onCall` handler. The
`Erp` query itself forwards any `path` it is given (`{{this.params.path}}`). Anyone who can run code inside the
widget frame can therefore call other ERPNext methods that the MES API user may call. The real limit is that
user's roles: **Manufacturing Manager** and **Stock User** are broad (see 4.5).

**Mitigation:** narrow the MES API user's roles, or restrict the datasource path in AppSmith to `mes_*`.

### 9.3 Quality does not measure scrap (high for OEE accuracy)
`mes_oee` takes rejects from the Job Card field `process_loss_qty`. The shopfloor never records a reject count: it
writes only good quantity on time logs (`mes_sf_progress`, `completed_qty`), and a defect report
(`MES Defect Report`) does not touch the job card. ERPNext sets `process_loss_qty` itself, as planned quantity minus
completed minus pending (the simulator's reconciliation rule, `sim/.../mes_view.py` around lines 207 to 209). So in
MES production:

- Quality counts the **shortfall against the planned quantity** as rejects, not scrap. A job card completed with
  fewer units than planned lowers Quality even when nothing was scrapped.
- A defect reported on the shopfloor (for example a rejected unit) **does not reduce Quality** at all.

Both points are verified from the code paths. The exact ERPNext behaviour should be confirmed on a bench. The
simulator counts rejects from its own events instead, which is one reason the two OEE figures can differ.

**Mitigation:** record rejects at the station and book them as process loss, or have the engine read MES Defect
Report counts; and stop treating the planned-quantity shortfall as scrap. The design choice is recorded as an open question in
[OEE-ARCHITECTURE-ASSESSMENT.md](OEE-ARCHITECTURE-ASSESSMENT.md) (section 8.3, item 7).

### 9.4 Running time is a proxy, and units get made-up timestamps (high for OEE meaning)
- **Availability measures logged running time, not machine running time.** Running means "a job card time log
  is open". ERPNext has no live machine state (the architecture notes say there is no machine-state field on
  Workstation). A stopped machine with an open log counts as running. An operator who forgets to close a log
  makes it look busy. This is why the edge-device plan exists ([EDGE-OEE-PLAN.md](EDGE-OEE-PLAN.md), not built).
- **Units are spread evenly over each time log** (`plant.py`, `build_events`: each unit is placed at
  `start + span × (i + 1) / n`). ERPNext has no per-unit timestamps, so the timestamps are synthetic. Any cycle-time
  or statistical analysis (`spc.py`) run on this data reflects the spreading, not the process.

### 9.5 The Plant Dashboard shows two different "A / P / Q" (medium-high)
| Measure | `mes_sf_dashboard` (plant view) | `mes_oee` (OEE card) |
|---|---|---|
| Availability | Elapsed calendar window minus Machine Issue downtime (status Stalled or Completely Down), averaged across all workstations ([mes_sf_dashboard.py](../box/erpnext/server_scripts/mes_sf_dashboard.py) lines 97 to 116) | Operating time over planned production time from shift hours and time logs |
| Performance | Output against a schedule target ("schedule attainment") | Ideal cycle time times units over operating time |
| Quality | From defects | Good over total, from process loss (9.3) |

Both are labelled with the same words on one page, and they will not agree. Users will compare them. Either
rename the first set (for example "schedule attainment" and "machine down time") or move the plant view to
`mes_oee`.

### 9.6 Performance can exceed 100 % with capacity above 1 (medium)
Running time is the union of time logs, while units add up across parallel logs. A workstation with
`production_capacity` of 2 can therefore report more than 100 % performance. The engine flags this
(`PERFORMANCE_ABOVE_100`) and does not cap it, as designed. The ideal cycle time is not divided by capacity. This
is an open question in the design notes (section 8.3, item 9).

### 9.7 The OEE engine knows about the simulator (medium)
`mes_oee/api.py` `_now()` checks whether the `erpsim_session` app is installed and, if so, uses the simulator's
clock. Production code therefore depends on a test tool, and the engine's tests were not updated when this was
added (see 9.8). Production should use the real clock, and the simulator should supply the clock through a
test-only setting.

### 9.8 The `mes_oee` test suite is failing (medium)
`python -m unittest discover -s tests` in `repos/mes_oee` runs 73 tests: **66 pass and 7 error**. All seven are in
`tests/test_api.py` and `tests/test_board.py`, with `AttributeError: module 'frappe' has no attribute
'get_installed_apps'`. The cause is the 4 Dec change to `_now()` (commit `b8b502f`), whose test mock was not
updated. This was run on 7 Dec 2026 on this machine. The engine tests pass.

### 9.9 Re-installing replaces the AppSmith app (medium)
When the installer's build hash changes (any change to the export, the scripts or the site values), it **deletes
the MES app in AppSmith and imports it again** (`mesbox.py`, `install_app`: `if app and state.get("app_build") !=
build: app = None`). The app ID changes, bookmarks break, and any change made in the AppSmith editor that was not
exported back into `MES_TEST.json` is lost at that point. While the build is unchanged, editor changes persist.
The JSON file is the source of truth, so permanent changes should be made there.

### 9.10 Unused endpoints and dead code paths (low)
`mes_batch_create`, `mes_batch_labels` and `mes_schedule_conflicts` have no caller in the exported pages. The
installer still installs every file in `box/erpnext/server_scripts/` on every site, and the smoke test does not call
them. Either attach them to a page or delete the files, so that sites do not carry unused code.

### 9.11 Single plant floor, hard-coded labels and stale comments (medium)
- The design assumes one company and one plant floor. The installer chooses them at install time
  (`MES_COMPANY`, `MES_PLANT_FLOOR`). Two plants on one site are not supported.
- Many comments and some labels still say "Voltra", "P1" and "SHRDC" (for example the headers of
  `mes_schedule_board.py`, `mes_work_orders.py`, `mes_reschedule_job_card.py`). The code uses the installed
  values, so the comments are wrong, not the behaviour.
- The installer replaces specific strings in the AppSmith export (`mesbox.py`, `app_replacements`: "P1 Shah
  Alam Plant", "SHRDC", and the demo ERPNext address). Any new hard-coded label in the export must be added to
  that list, or it will show the demo name on another site.

### 9.12 Copied code and a large vendored library (medium-low)
- The server scripts are copied from another repository (`erpnext-copilot`, pinned commit). Two copies exist and
  can drift. The installer does not check which version is on the site.
- `Shopfloor.js` contains a bundled copy of the **jsQR** QR decoder (a webpack bundle of about 10,000 lines, used for
  camera scanning). It is maintained by copy, not as a dependency, and the copy has no licence or version header.

### 9.13 Secrets are stored in plain text (medium)
- `.env` holds the ERPNext API secret and the AppSmith admin password. It is git-ignored, but any copy of the
  folder carries them.
- The MES API user's key and secret are stored in a JSON state file in the `setup_state` volume (mode 600 inside
  the container).
- The AppSmith datasource holds the key and secret in its configuration.
- Mitigation: a dedicated API user with a narrow role set (9.2), a rotation procedure, and a note in the install
  guide to delete `.env` after setup.

### 9.14 Documentation has drifted (low)
- [SETUP-README.md](SETUP-README.md), "Other folders", says `repos/mes_oee/` "isn't used yet". It is: the Plant
  Dashboard's OEE card depends on it.
- [OEE-ARCHITECTURE-ASSESSMENT.md](OEE-ARCHITECTURE-ASSESSMENT.md) section 1 says no AppSmith application exists.
  That was true on 1 Dec and is superseded by section 8 of the same file.
- [SIMULATOR-ARCHITECTURE.md](SIMULATOR-ARCHITECTURE.md) is a Phase 1 audit with old `F:\` paths and counts. The
  current architecture is [SIMULATOR-GUIDE.md](SIMULATOR-GUIDE.md) section 1.
- This document supersedes the summaries in the Word report where they differ.

### 9.15 Assumptions that are not enforced (low)
- Naive local times: the code assumes the ERPNext site time zone (Asia/Kuala_Lumpur in the demo) throughout.
- Job cards are assumed to be created by ERPNext from work orders, one per operation.
- A workstation's working-hour rows are assumed to cover its shifts; there is no check for overlapping rows.

### 9.16 Testing coverage (medium)
- The installer's smoke test calls four endpoints. Nothing exercises the full shopfloor flow automatically.
- Page checks (`appsmith/tools/check_pages.js`) need a browser and are run by hand.
- The simulator has live tests run through `sim/simsession.py` (for example `generator-test`, `oee-test` and
  `mes-oee-test`). They need Docker and the simulator stack.
- `mes_oee` engine tests are good (see 9.8 for the failing API tests).

### 9.17 Reproducibility of the live environment (medium)
This repository contains the MES, not the ERPNext it runs on. The live ERPNext bench lives in a separate Compose
project outside this repository (`comp_demo`, site `frontend`). Its bench image and some of its apps are kept
outside this repository too.
A clean ERPNext v16 site plus `start.ps1` rebuilds the MES, but the demo data and the exact bench image are not
reproducible from this repository alone. [SIMULATOR-ARCHITECTURE.md](SIMULATOR-ARCHITECTURE.md) records that the
live container has app mounts that the Compose file does not describe.

---

## 10. Running and rebuilding it

**Install (MES only).** Follow [SETUP-README.md](SETUP-README.md) Part A. In short: ERPNext v16 with Server Scripts on,
a Company, Plant Floor and Workstations, then `start.ps1` (Windows) or `start.sh`, which asks for five values,
writes `.env`, builds the setup image, starts AppSmith, waits for healthy, runs the installer and prints the link.

**Install (OEE, optional).** Install `mes_oee` on the ERPNext bench (`bench get-app`, `install-app`, `migrate`),
then fill in Working Hours, OEE Cycle Standards and OEE Downtime Rules. Part B of the same guide has the steps.

**Daily commands** (from the repository folder):

```powershell
docker compose stop
```

```powershell
docker compose start
```

```powershell
powershell -ExecutionPolicy Bypass -File .\start.ps1
```

**Check a site without changing it:**

```powershell
docker compose run --rm setup check
```

**Run the OEE engine tests:**

```powershell
cd repos\mes_oee
python -m unittest discover -s tests -v
```

**Rebuild the MES on a site from scratch.** Run `start.ps1` again. The installer creates missing DocTypes, fields
and scripts, updates existing scripts, and re-imports the app if its build changed (9.9). Removing AppSmith's data
(`docker compose down -v`) resets only the front end. ERPNext data is not touched.

---

## 11. Glossary

| Term | Meaning |
|---|---|
| **Appsmith** | The low-code front-end tool that hosts the MES pages and holds the ERPNext key |
| **API Server Script** | An ERPNext Server Script exposed at `/api/method/<name>` |
| **Job Card** | ERPNext's record of one operation of one work order at one workstation |
| **Job Card Time Log** | One period of work on a job card, with the good quantity made |
| **Work Order** | An order to make a quantity of an item, with its operations |
| **BOM** | Bill of materials: the components and operations for an item |
| **Workstation Working Hour** | A planned production window on a workstation (a shift) |
| **Downtime Entry** | An ERPNext record of a stop on a workstation, with a stop reason |
| **OEE Downtime Rule** | Says whether a stop reason is planned, and how long it may last |
| **OEE Cycle Standard** | The ideal seconds per unit for an item on a workstation |
| **PPT** | Planned production time: shift time minus planned breaks and planned downtime |
| **A / P / Q** | Availability, performance, quality (the three factors of OEE) |
| **Andon** | The machine issue button on the shopfloor, which can block a station |
| **Gate** | A backend rule that must hold before a job can start or be completed |
| **prelude** | The shared code prepended to every `mes_*` server script |
| **`@@SITE@@`** | Placeholder in the prelude that the installer replaces with the site's values |
| **Simulator (`erpsim`)** | A disposable ERPNext copy that produces realistic production data for tests |
