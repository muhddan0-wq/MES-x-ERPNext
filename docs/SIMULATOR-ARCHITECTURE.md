# Simulator Phase 1: architecture audit

> History: this is the Phase 1 audit (2026-12-02). The current architecture is in
> [`SIMULATOR-GUIDE.md` §1](SIMULATOR-GUIDE.md#1-architecture-overview).

Audit date: 2026-12-02. All reads only. Every fact below comes from the running system: Compose files,
`docker inspect`, `bench` and read-only `SELECT`s against the site DB, or the source files named. No
container was stopped, started or recreated, apart from two throwaway `docker run --rm ... ls`
containers used to list an image's contents. No secret values are copied here, only where they live.

## 1. Live ERPNext stack (`comp_demo`): the original, never to be touched

| Item | Fact |
|---|---|
| Compose file | `F:\ERPNEXT\erpnextcomp_demo\docker-compose.yml`, project `comp_demo`, a git repo whose latest commit is `85aa3a0`. Versions are pinned in `versions.env`. |
| Versions | ERPNext and Frappe **16.35.0** (base `frappe/erpnext:v16.35.0`), MariaDB 11.8, redis 6.2, Node-RED 5.0.9, Metabase v0.58.38.2 |
| Running services | `bench` (web on :8000, plus `bench schedule` and a worker started inside the same container), `db`, `redis-cache`, `redis-queue`, `node-red` :1880, `scheduler` :3001, `metabase` :3005, `webhook-sink` :8088. `seed` is one-shot (exited 0). The `dsh-sidecar` defined in the file is **not** running. |
| Bench image | `comp_demo-bench:v16-live`, created 2026-11-02 and set by `BENCH_IMAGE` in `.env`. The container was created 2026-11-17. |
| Volumes | `comp_demo_bench_sites` → `/home/frappe/frappe-bench/sites`, `comp_demo_db_data` → `/var/lib/mysql`, `comp_demo_node_red_data`, `comp_demo_webhook_sink_data`, plus an anonymous logs volume |
| DB server | `comp_demo-db-1`. Not published to the host. Port 3306 only on network `comp_demo_default`. |
| Databases | `_3b87344c91a8f6dd` (site `frontend`, about 74 MB) and `metabase` (about 21 MB, Metabase's app metadata). There are no other site databases. |
| Sites | **One site: `frontend`.** It is the `default_site`, with `host_name` `http://localhost:8000`, `allow_tests` on and `server_script_enabled` set in `common_site_config.json`. |
| Site config keys | `db_name`, `db_user`, `db_password`, `db_type`, `encryption_key`, `host_name`, `installed_apps`, `metabase_dashboard_url`, `shopify_*`, `disable_async`, `allow_tests`. The secrets are set, but not reproduced here. |
| Site files | `public/files` 6.9 MB, `private/files` 2.1 MB. Backups are in `sites/frontend/private/backups`; the newest is 2026-12-02 10:29. |
| Site settings | System time zone Asia/Kuala_Lumpur. **`enable_scheduler = 0`** in System Settings, so the scheduler process runs but site jobs are paused. |

**Installed apps** (`bench version` and `tabInstalled Application`): frappe 16.35.0, erpnext 16.35.0,
barcode_shrdc 0.0.2, shopify 0.0.1, eu_einvoice 16.3.0, metabase_integration 0.0.1, item_tracking 0.0.2,
my_invois 0.0.1, dsh_bridge 0.1.0, chat_widget 0.0.1.

**Where each app's code physically lives in the running bench container.** This matters for cloning:

| Source | Apps |
|---|---|
| Baked into image `v16-live` | frappe, erpnext, eu_einvoice, barcode_shrdc, item_tracking, shopify |
| Bind mounts from `F:\ERPNEXT\erpnextcomp_demo\repos\` | `barcode-shrdc-v16-fixed` → barcode_shrdc, `item_tracking`, `metabase_integration`, `my_invois` (the mounts override the baked copies) |
| **Only in the container's writable layer** (not in the image, not mounted, no host repo) | **dsh_bridge, chat_widget** |

The running container also does not match the current Compose file. The file mounts `./repos/dsh` as
`dsh_bridge` and has no app bind mounts. The container has four app bind mounts and no dsh mount, and
`repos/dsh` does not exist on the host. A `docker compose up` in `comp_demo` would therefore recreate
`bench` and lose dsh_bridge and chat_widget. **No simulator phase may run Compose commands in
`F:\ERPNEXT\erpnextcomp_demo`.**

## 2. Stopped `comp_demo_p9clone` stack

- `F:\ERPsessions\p9-clone` is a **git checkout of the same comp_demo repo at commit `ce54eeb`
  (2026-11-18)**. It is a "deploy a clone beside a live stack" test. Its `.env` sets
  `COMPOSE_PROJECT_NAME=comp_demo_p9clone`, ERPNext :18008, Node-RED :11885, scheduler :13012,
  Metabase :13013 and webhook :18093. The image is `comp_demo-bench:p9clone`, built 2026-11-18. The containers stopped on 2026-11-19.
- Its Compose file is an older copy of the live one: no dsh mount, no dsh-sidecar, and a hardcoded
  Shopify store fallback. It has its own volumes, `comp_demo_p9clone_{bench_sites,db_data,node_red_data,webhook_sink_data}`.
  Similar leftover volume sets exist for `comp_demo_p7_*` and `comp_demo_p12_*`.
- Its site was seeded from `seed/frontend-database.sql.gz`, which has the same MD5 as the live repo's
  seed. That dump is the **old SHRDC go-kart dataset**. It contains no "Voltra" rows and no MES doctypes.
- **Verdict: do not use p9clone as the simulation baseline.** It has no Voltra P1 plant data, no
  `MES *` doctypes, no `mes_*` Server Scripts, and lacks dsh_bridge and chat_widget. What it does prove
  useful is the pattern: a second Compose project with its own name, ports and volumes running beside
  the live stack. Phase 2 should reuse that pattern with fresh data, not this stack.

## 3. Custom apps, MES extensions and API

### 3.1 Custom apps and doctypes
- **barcode_shrdc**: Barcode Printing, Barcode/QR Code Configuration and Barcode Generator Items.
  It produces CODE128 and QR images. There are 6 Barcode Printing docs.
- **item_tracking**: Tracked Item (235 units), Item Tracking History, and Stock Entry Tracked Item.
  This is the per-unit label system.
- **dsh_bridge**: DSH Action Log. **chat_widget**: Chat Message, Chat Session and Chatbot Settings.
  **metabase_integration**: Metabase Dashboard. **shopify**, **eu_einvoice** and **my_invois** are not
  related to manufacturing.
- **Custom doctypes, module Manufacturing, all `custom=1`, so they live in the DB, not in an app:**
  MES Material Scan (0 rows), MES Defect Report (0), MES Machine Issue (0), MES Assembly Workflow (5)
  with its Step and Version children, MES Batch Genealogy (0) with Input, MES Recipe (8) with Parameter,
  MES Deviation (0), MES Workflow Binding (1), and Virtual Work Order (0, submittable) with Sub.
- **Custom fields:** Job Card `custom_work_instructions`; Job Card Time Log `custom_rejected_qty`;
  Production Plan `custom_mes_tag`; Stock Entry `scan_stock_entry_barcode`, `stock_check`,
  `stock_entry_outward_git` and `tracked_items`; Stock Entry Detail `checking_qty`.
- Other Server Script: `planner_shift_job_card` (API, legacy; replaced by `mes_reschedule_job_card`).

### 3.2 `mes_*` API Server Scripts (23, all enabled, guests not allowed)
- **Source:** `F:\ERPNEXT\erpnextcomp_demo\erpnext-copilot\mes\server_scripts\*.py`. They are installed
  by `mes/setup/install_server_scripts.py`, which prepends `_prelude.py` to every script.
- The installer renders the prelude from a site YAML (`erp.site`, company, plant floor, warehouses).
  Company and warehouse names are therefore configuration, not code. A sim site can be installed with
  its own YAML.
- **I checked every script body in the DB against its file.** All 23 contain the current file plus the
  prelude. They were last installed 2026-12-02 09:58.
- Allowed API users (`M["SF"]["API_USERS"]`): `appsmith-mes@local.test` and
  `copilot-api@copilot.local`. Both are enabled and have API keys. The Appsmith user has the roles
  Manufacturing Manager, Manufacturing User, Stock User and MES Batch Reader.
- The operator (Employee) is passed in each call as the `operator` argument. Badges are resolved by
  `mes_sf_badge`, which looks Employees up only in `EMPLOYEE_COMPANIES` = SHRDC.

| Method | Reads | Writes (all through doc API / ERPNext's own methods) |
|---|---|---|
| `mes_work_orders` | Work Orders and KPI tiles; history plans with `custom_mes_tag` `history-*` are hidden | none |
| `mes_work_order_detail` | WO, operations with Job Cards, materials against Bin in P1 Stores | none |
| `mes_work_order_action` | WO, Batch | stop, resume and close via whitelisted WO methods; issue and finish via `make_stock_entry`, then insert and submit; output Batch and MES Batch Genealogy |
| `mes_create_plan` | BOM explosion, Workstations | Production Plan (`custom_mes_tag`) submitted, then Work Orders submitted in BOM order |
| `mes_schedule_board`, `mes_schedule_conflicts`, `mes_workstation_load`, `mes_workstation_queue` | Job Card schedule, workstation capacity, holidays and shifts | none (queue actions use ERPNext's whitelisted methods) |
| `mes_reschedule_job_card` | Job Card, WO, capacity, shifts | Job Card times (validated replacement for `planner_shift_job_card`) |
| `mes_sf_badge` | Employee | none |
| `mes_sf_jobs`, `mes_sf_job` | Workstations, open Job Cards and Time Logs, materials with verification state, gates | none |
| `mes_sf_scan` | `resolve_scan`: Tracked Item barcode or serial → Serial No → Batch → Item Barcode → Item code; Bin; Batch state | **MES Material Scan** (every attempt), with WO row lock and `request_id` idempotency |
| `mes_sf_issue` | Bin, scanned batches and serials | Material Transfer for Manufacture Stock Entry via `work_order.make_stock_entry`, submitted |
| `mes_sf_progress` | Job Card, gates | start, report, pause and complete: Job Card Time Logs (`completed_qty`, `custom_rejected_qty`), submits the Job Card |
| `mes_sf_defect` | Job Card, WO, Item | **MES Defect Report** plus private Files. A blocking status gates start and completion. |
| `mes_sf_machine_issue` | Workstation | **MES Machine Issue** (`machine_status`: Operating Normally, Experiencing Problems, Stalled or Completely Down; `status`: Open through Closed) and a notification. "Completely Down" blocks Job Cards on that workstation. |
| `mes_sf_admin` | defects, issues, scans | defect and issue status updates, `void_scan`, Comments |
| `mes_sf_dashboard` | Job Card Time Logs, MES Machine Issue, defects, shifts | none; computes its own A/P/Q, **not** with mes_oee |
| `mes_wf_discover`, `mes_wf_workflow` | live BOM tree, images, operations | MES Assembly Workflow versions (generate, save, approve) |
| `mes_batch_create`, `mes_batch_labels` | Item, Batch | Batch plus a Material Receipt Stock Entry; Barcode Printing labels |

### 3.3 How the manufacturing master data is represented (live counts)
- **Companies:** SHRDC (the old go-kart dataset) and **Voltra Power Tools Sdn Bhd (VPT)**, which is
  the one the MES targets.
- **Workstations (17):** 13 are on the `P1-*` plant floor: FAL-01/02, GKA-01, IMM-01/02, MAS-01,
  OVN-01 (capacity 20), PCK-01, SAB-01/02, TST-01 and WND-01/02. They have 9 Workstation Types and all
  use warehouse `P1 Work In Progress - VPT`. The other 4 are legacy `WS-*`. All have status `Off`.
  **There is no live machine-state field.** Machine state today is derived from open MES Machine Issues.
- **Warehouses:** `P1 Stores`, `P1 Work In Progress`, `P1 Finished Goods` and `P1 Scrap` under
  `P1 Shah Alam Plant - VPT`, plus the standard VPT and SHRDC sets.
- **Items, BOMs, Operations:** 136 Items, 33 BOMs (24 active and default), and 20 Operations. The 18
  Voltra BOMs carry routings by `workstation_type`. For example, FG-DRL-800 runs Final Assembly → Run
  Test → Packing, for 15 minutes per unit. Sub-assemblies cover winding, oven, moulding, motor and
  bench work. The 6 older BOMs (FG-BENCH, FG-CABINET, GO-KART, SUB-*) have no operations. `BOM Operation.time_in_mins` is the only
  cycle-time source in ERPNext.
- **Work Orders 33 / Job Cards 54:** 26 Voltra WOs are Not Started. SHRDC has 3 Not Started, 3 In
  Process and 1 Draft. Job Cards: 51 Open (draft) and 3 Completed.
- **Manufacturing Settings:** backflush based on BOM, capacity planning 60 days, no overproduction,
  `job_card_excess_transfer = 0`, time logs not enforced.
- **Stock:** 14 Stock Entries and 165 SLEs. **Downtime Entry 0 and Quality Inspection 0**, so the
  standard ERPNext downtime and QI doctypes are unused today.
- **Barcodes and serials:** there are **0 Item Barcode rows**. Unit labels are item_tracking
  **Tracked Items**: 8-digit or prefixed barcodes such as `MOT-00809`, often linked to a `Serial No`.
  There are 67 Serial No rows on FRM-001, SEAT-001, STR-001 and WHL-001; 3 items are `has_serial_no`.
  There are 6 Batches (60-unit batches of 6 `RM-*-B` items); 7 items are `has_batch_no`; and 52
  Serial and Batch Bundles. QR scans may be URLs carrying `tracking_id`, `serial_no`, `batch_no`,
  `barcode` or `item_code` parameters.

### 3.4 Existing reset tooling (affects the original, so must not be reused as-is)
`mes/setup/demo_reset.py`, `demo_cleanup.py` and `data_audit.py` (copies are in `sites/mes_seed/`)
reset the **original** site by closing WOs and voiding scans. `F:\ERPNEXT\erpnextcomp_demo\backups\phase2…phase6-*` hold `bench backup` dumps of `frontend`. The newest, phase6
(2026-12-02 10:29, about 9 MB gz), postdates the last Server Script install.

## 4. Appsmith MES

- The container is `appsmith` (image `appsmith/appsmith-ce`) on **:8081**. It uses the **named volume
  `appsmith-stacks`** and has no Compose project label. The bind-mount migration in
  `appsmith/README.md` (`mes_appsmith` → `appsmith-data/`) has **not** been applied yet.
- The export `appsmith/app/MES_TEST.json` has 9 pages: Work Orders, Work Order Detail, New Plan,
  Schedule Board, Capacity, Workstation Queue, Shopfloor, Plant Dashboard and Shopfloor Admin. Each
  page is one **Custom Widget** (18 custom widgets and 2 code scanners in total) with shared "MES
  common" JS.
- **Data path:** a widget emits `onCall(id, path, body)`. Appsmith then:
  1. checks `path` against `^/api/method/mes_[a-z_]+$` and blocks anything else;
  2. runs that page's single REST action `Erp` (`POST {{this.params.path}}`, JSON body);
  3. stores the result in `mesResp_<id>`.
- **Datasource:** one datasource, `ERPNext` (restapi-plugin), URL `http://host.docker.internal:8000`,
  header `Authorization: token <key>:<secret>`. The export holds placeholders; the real values are
  encrypted in the Appsmith volume and **never reach the browser**.
- **Fitting an environment selector into these patterns:**
  1. Add a second datasource, `ERPNext SIM` (`http://host.docker.internal:<sim port>`, with the sim
     site's own API user token).
  2. Add a second action, `ErpSim`, on each page.
  3. Make the `onCall` binding pick `appsmith.store.mesEnv === 'SIM' ? ErpSim : Erp`, keeping the
     same `mes_*` whitelist.
  4. Pass `env` into each widget's model so it can show a persistent "SIMULATION" banner.

  Appsmith CE datasources have a fixed base URL, so one action per environment is the CE-compatible
  way. Secrets stay server-side.

## 5. `repos/mes_oee` engine

- Framework-free, standard library only, Python ≥ 3.10. **35 tests pass** (re-run today). It is not a
  Frappe app and has no API.
- **Input:**
  - `MachineEvent(machine, event_type, ts, source, payload, event_id, work_order, run_id)` with
    `event_type` ∈ RUN_START, RUN_END, STATE, UNIT, SPEED, MAINTENANCE.
  - `STATE` payload `state` ∈ **RUNNING, PAUSED, DOWN, STOPPED**, plus `reason`.
  - `UNIT` payload `item_code`, `good`, `serial_no`, `defect_code` and `cycle_time_s`.
  - `source` ∈ SIMULATED, MANUAL or AUTOMATED. `normalise()` removes duplicates by `event_id` or a
    content fingerprint.
- **Config:** `OEEConfig(cycle_standards=[CycleStandard(machine, item_code, ideal_cycle_time_s, effective_from…)], downtime_rules=[DowntimeRule(reason, planned, max_planned_minutes, category)], targets)`,
  plus `Shift(start, end, breaks)` and optional `DowntimeRecord`s (for example from ERPNext Downtime Entry).
- **Call:** `calculate_oee(machine, window_start, window_end, events, config, breaks, downtime, as_of)`
  returns an `OEEResult`. Alternatively, `service.analyse(machine, shift, on, events, config, …)`
  returns the OEE plus SPC.
- **Output:** `OEEResult` holds planned production time, operating time, unplanned and planned
  downtime, total and good units, A/P/Q/OEE, per-item output, downtime by reason, timeline segments,
  cycle times and data-quality issues.
- **What the simulator needs in order to feed it:**
  1. Emit `MachineEvent`s with `source=SIMULATED`, `machine` = ERPNext Workstation name, and
     `work_order` / `run_id`.
  2. Map the brief's 9 states onto the engine's 4 states using reason codes. Proposed mapping:
     - RUNNING → RUNNING
     - DOWN and REPAIRING → DOWN
     - IDLE, STARVED, BLOCKED and QUALITY_HOLD → PAUSED or STOPPED with that reason
     - SETUP → STATE with a reason that has a planned `DowntimeRule` (and `max_planned_minutes`)
     - OFFLINE → STOPPED, or outside the shift

     Do not change the engine for this.
  3. Build `CycleStandard`s from `BOM Operation.time_in_mins` per workstation and item. Today only
     `demo_config.py` assumptions exist (FG-DRL-01 and others, which are not the live item codes).
  4. Build `Shift`s from the Workstation working hours or Shift Type.
  5. Add a thin adapter that runs the engine. The engine stays unchanged.

## 6. Persistence, ports, credentials

- **Volumes:** see §1. The other projects' volumes are `appsmith-stacks`, `barcode-demo_*`, and
  `comp_demo_{p7,p9clone,p12}_*`.
- **Ports in use:** 8000 (ERPNext), 8081 (Appsmith), 8088, 1880, 3001 and 3005. The p9clone port set
  (18008…) is free while that stack is stopped. Earlier clone runs also planned ERPNext on 18007
  (`comp_demo_p12`, per `F:\ERPsessions\p12.env`) and 18004 (`comp_demo_p9`, per
  `F:\ERPsessions\p9-test.env`), so Phase 2 should avoid the 180xx range.
- **Credentials live in:**
  - `F:\ERPNEXT\erpnextcomp_demo\.env`: DB root, admin, API tokens, Shopify, ngrok and Metabase.
  - `site_config.json`: db_password and encryption_key.
  - User API keys in the DB.
  - The Appsmith encrypted datasource, in the `appsmith-stacks` volume.
  - `mes/setup/create_api_user.py`, which writes `appsmith-mes.env` when it generates keys.

  All read-only queries in this audit used the DB container's own `$MARIADB_ROOT_PASSWORD` environment
  variable without printing it.

## 7. Recommended Phase 2 design

**Isolation: a separate Compose project, not a second site on the live bench.**
- **Project:** a new project such as `erpsim`, kept in this repo (for example `sim/docker-compose.yml`).
- **Containers:** its own `bench`, `db` (MariaDB 11.8), `redis-cache` and `redis-queue`. Leave out
  node-red, shopify, scheduler and metabase. Give it its own network and **its own named volumes**
  (`erpsim_bench_sites`, `erpsim_db_data`).
- **Site:** a distinct site name such as `sim.localhost` (not `frontend`), published on a free port
  such as **8010**.

  A second site inside `comp_demo-bench-1` would share the live MariaDB server, redis, workers and
  sites volume. It would also require writes to the original container. Reject it.
- **Image:** the live image lacks dsh_bridge and chat_widget, and 4 apps come from host bind mounts.
  1. Build `erpsim-bench:v16` `FROM comp_demo-bench:v16-live`.
  2. Get the two layer-only apps with `docker cp comp_demo-bench-1:/home/frappe/frappe-bench/apps/<app>`,
     which is a read of the live container.
  3. Copy the four bind-mounted apps from `F:\ERPNEXT\erpnextcomp_demo\repos\…` (read-only), then
     re-register the `.pth` files and assets.

  This keeps "same ERPNext version and custom apps". Alternatively, keep only the apps the MES needs
  and `bench uninstall-app` the rest on the sim site (Shopify, einvoice, dsh). That is decision Q1.
- **Baseline:**
  1. Take a consistent read-only dump: `mariadb-dump --single-transaction _3b87344c91a8f6dd`, streamed
     out of `comp_demo-db-1` to a host file, plus a `tar` of `sites/frontend/{public,private}/files`
     streamed out of the bench.
  2. Do **not** run `bench backup` on the original, because it writes into its sites volume. The
     existing `backups/phase6-20261202` dump is a fallback.
  3. Restore into the sim site with `bench --site sim.localhost restore`.
  4. Then sanitise:
     - new `encryption_key`;
     - re-create API keys for a **sim-only** API user, such as `appsmith-mes-sim@local.test` added to
       `API_USERS` via the sim site YAML;
     - `mute_emails: 1`;
     - disable the Shopify, webhook and notification integrations;
     - `simulation_environment: 1` in `site_config.json`;
     - a visible marker, such as a System Settings banner or `app_name` "ERPNext SIMULATION".
  5. Re-install the `mes_*` scripts with a sim YAML. Make the sim's own decision about
     `enable_scheduler`.
- **Reset: a volume snapshot, not a document rollback.** The script:
  1. Stops the `erpsim` stack.
  2. Replaces `erpsim_db_data` and `erpsim_bench_sites` from baseline volumes `erpsim_db_baseline` and
     `erpsim_sites_baseline`. Copy with `docker run --rm -v src:/from:ro -v dst:/to alpine` and
     `cp -a` after wiping `/to`.
  3. Starts the stack, waits for `/api/method/ping`, and verifies a baseline fingerprint: row counts
     and a max-modified per key doctype (WO, Job Card, SLE, Stock Entry, Bin, MES *) stored with the
     baseline.

  Redis and the queue are wiped by recreating the sim's own redis containers.

  Fallback if volume copies are too slow on this host: keep the baseline `.sql.gz` and use
  `bench restore` (the seed README says a restore takes about 6 minutes here). Phase 2 must time both.
- **Guards so that reset can never target the original:** the reset script must refuse unless **all**
  of these hold:
  1. Every volume it touches has the label `com.docker.compose.project=erpsim` and a name starting
     with `erpsim_`.
  2. A sentinel file `/SIMULATION_ENVIRONMENT` exists inside the volume it is about to wipe.
  3. The target site's `site_config.json` has `simulation_environment: 1` and a `db_name` different
     from `_3b87344c91a8f6dd`.
  4. No container from project `comp_demo` is in the target set.

  The script hardcodes a denylist (`comp_demo_*`, `_3b87344c91a8f6dd`, `frontend`, port 8000) and
  never runs Compose in `F:\ERPNEXT\erpnextcomp_demo`.

  Test the reset before Phase 3:
  1. Create and submit a stock entry on the sim site.
  2. Reset.
  3. Confirm that the fingerprint matches the baseline.
  4. Confirm that the live site's fingerprint is unchanged.

## 8. Risks

1. **Live-stack fragility:** recreating `comp_demo-bench-1` would lose dsh_bridge and chat_widget. The
   live Compose file has drifted from the running container, and `repos/dsh` is missing. This is not
   caused by the simulator, but any Compose command run in that folder would trigger it.
2. **Slow container storage** on this host (DB queries and `docker run` took more than 2 minutes). Volume
   snapshot and restore times must be measured. A reset may take minutes.
3. **The MES depends on DB-resident config.** Server Scripts, custom doctypes and custom fields travel
   with the DB dump, but the Server Script *source* lives in the comp_demo repo. The sim copy must be
   re-installed from the same files to stay in step.
4. **`enable_scheduler = 0` on the original.** Background simulation (Phase 11) cannot rely on Frappe
   scheduled jobs unless the sim site enables them.
5. **The 9 brief states and the 4 engine states** need a documented mapping (§5). Planned versus
   unplanned classification decides A/P/Q.
6. **Unused standard doctypes:** Downtime Entry and Quality Inspection are unused, and machine state
   today lives only in MES Machine Issue. Phases 4 and 8 must choose where the state and quality
   records go.
7. **Low headroom on the dataset:** 26 Not Started Voltra WOs, 6 batches and limited stock. Long
   simulations will hit shortages. That is realistic, but the baseline should hold enough stock.
8. **Duplicate integrations:** a restored dump carries Shopify credentials and webhooks. If not
   sanitised, the sim could call real external services.

## 9. Open questions (for the owner)

- **Q1:** Should the sim site carry all 10 apps (exact parity, including Shopify, e-invoicing and DSH),
  or only those the MES and manufacturing need?
- **Q2:** Which snapshot should be the baseline: a fresh dump of `frontend` taken now, or the phase6
  dump of 2026-12-02 10:29?
- **Q3:** Which port and host name should the sim use? The proposal is 8010 and `sim.localhost`. Should
  Metabase or other services also point at the sim?
- **Q4:** Is a reset of several minutes acceptable, or must reset be fast (under 1 minute), which would
  favour a volume snapshot?
- **Q5:** Should the simulator record downtime and quality in standard ERPNext doctypes (Downtime Entry,
  Quality Inspection), in the existing MES doctypes, or both?
- **Q6:** Should the Appsmith bind-mount migration (`appsmith/README.md`) happen before Phase 9 adds the
  second datasource?
