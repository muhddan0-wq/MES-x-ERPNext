# Simulator progress log

One entry per phase. Each phase reads `docs/SIMULATOR-BRIEF.md`, this log, and the reports it points to.

## Phase 1: Repository and environment audit (2026-12-02), done

**What was done:** a read-only audit of the live ERPNext stack, the stopped p9clone stack, custom
apps and MES doctypes, the 23 `mes_*` API Server Scripts (DB bodies checked against their source
files), the Appsmith MES export, and the `mes_oee` engine (35 tests re-run, all pass).

- Nothing in ERPNext, Docker or Appsmith was changed.
- The only containers started were two throwaway `docker run --rm` containers that listed an image.
- One temporary SQL file was briefly copied into `comp_demo-db-1:/tmp` and deleted at once; later
  queries were piped through stdin.

- At the end of the audit, `comp_demo-webhook-sink-1` and `comp_demo-scheduler-1` showed
  "unhealthy". Their health log says `timed out starting health check`: the Docker daemon was too slow
  to start the probe, which is the same host slowness seen in this audit. The services themselves were
  not touched.

**Report:** [`docs/SIMULATOR-ARCHITECTURE.md`](SIMULATOR-ARCHITECTURE.md)

**Key facts for Phase 2:**

The live system:
- **Live (never touch):** Compose project `comp_demo` (`F:\ERPNEXT\erpnextcomp_demo`), ERPNext and
  Frappe 16.35.0, and one site, `frontend`. Its DB is `_3b87344c91a8f6dd` on `comp_demo-db-1`
  (MariaDB 11.8, not published to the host). Its volumes are `comp_demo_bench_sites` and
  `comp_demo_db_data`, and it serves on port 8000.
- **Do not run any Compose command in that folder.** The running bench (image
  `comp_demo-bench:v16-live`) has drifted from the Compose file.
  - **dsh_bridge and chat_widget exist only in the container's writable layer.**
  - metabase_integration, my_invois, item_tracking and barcode_shrdc are bind-mounted from
    `F:\ERPNEXT\erpnextcomp_demo\repos\`.
- **Installed apps (10):** frappe, erpnext, barcode_shrdc, shopify, eu_einvoice,
  metabase_integration, item_tracking, my_invois, dsh_bridge and chat_widget.

The p9clone stack:
- `comp_demo_p9clone` is a comp_demo checkout at `ce54eeb` (2026-11-18) seeded from the old go-kart
  dump. It has no Voltra data, no MES doctypes or scripts, and lacks 2 apps.
- **Not a usable baseline.** Reuse only its "second project beside the live one" pattern.

MES and the simulation data:
- The MES lives in the DB: 14 custom `MES *` / Virtual Work Order doctypes, custom fields, and
  23 `mes_*` API Server Scripts.
  - The scripts' source is in `F:\ERPNEXT\erpnextcomp_demo\erpnext-copilot\mes\server_scripts\`,
    installed by `mes/setup/install_server_scripts.py` with a per-site YAML.
  - Appsmith API user: `appsmith-mes@local.test`.
- **Simulation data available:** company Voltra Power Tools (VPT), plant floor `P1` with
  13 `P1-*` Workstations and 18 BOMs with operations (`time_in_mins` = cycle time).
  - Warehouses: P1 Stores, WIP, FG and Scrap.
  - 26 Not Started Voltra WOs.
  - Units are item_tracking Tracked Items (235), with 67 Serial Nos, 6 Batches and **0 Item Barcodes**.
  - Downtime Entry and Quality Inspection are unused; machine state comes only from MES Machine Issue.
  - Site `enable_scheduler = 0`.

Appsmith and OEE:
- **Appsmith:** container `appsmith` on :8081, volume `appsmith-stacks`. It has 9 custom-widget
  pages, each with one REST action `Erp` on datasource `ERPNext` (`http://host.docker.internal:8000`,
  token header). Paths are whitelisted to `/api/method/mes_*`. A selector means adding a datasource
  and an action `ErpSim` and switching inside `onCall`.
- **mes_oee:** takes `MachineEvent`s (with 4 states: RUNNING, PAUSED, DOWN, STOPPED), `OEEConfig`
  (CycleStandard, DowntimeRule) and a `Shift`. The brief's 9 states map onto the 4 through reasons
  and planned-downtime rules.

**Recommended Phase 2 design** (details are in §7 of the report):
- A separate Compose project `erpsim` with its own MariaDB, redis and volumes, site `sim.localhost`,
  on port 8010.
- Image built `FROM comp_demo-bench:v16-live`, plus apps copied read-only from the live container
  and the host repos.
- Baseline from a streamed `mariadb-dump --single-transaction` and a files tar of `frontend`, not
  `bench backup`. Then sanitise: new keys, a sim API user, muted email and Shopify, and
  `simulation_environment: 1`.
- Reset by volume snapshot (baseline volumes copied over the working volumes while the sim is
  stopped), followed by a fingerprint check.
- Hard guards: project label `erpsim`, a sentinel file, a sim flag in `site_config.json`, and a
  denylist of `comp_demo_*`, `_3b87344c91a8f6dd`, `frontend` and port 8000.

**Open questions (owner):**
- **Q1:** All 10 apps on the sim, or only the manufacturing-relevant ones?
- **Q2:** Fresh dump now, or the phase6 dump (2026-12-02 10:29)?
- **Q3:** Is port 8010 and `sim.localhost` OK?
- **Q4:** What reset time is acceptable?
- **Q5:** Downtime and quality in standard doctypes, in MES doctypes, or both?
- **Q6:** Run the Appsmith bind-mount migration before Phase 9?

**Owner decisions (2026-12-02):**
- **Q1:** Manufacturing apps only on the sim site: frappe, erpnext, barcode_shrdc, item_tracking and
  whatever the MES needs. Uninstall Shopify, eu_einvoice and DSH on the sim.
- **Q2:** The baseline is a fresh, read-only streamed dump of the live `frontend`, taken in Phase 2.
- **Q3:** Port 8010 and site `sim.localhost`. Metabase and other services stay on the live site.
- **Q4:** A reset of a few minutes is acceptable. Measure the volume snapshot and `bench restore`,
  then use the faster one.
- **Q5 (decided 2026-12-03): Both.** Downtime and quality events go into the existing MES doctypes (MES Machine Issue, MES defect records), so the Appsmith screens react unchanged. They also go into the standard Downtime Entry and Quality Inspection, so ERPNext's own reports show the simulation.
- **Q6:** Still open. It is decided before Phase 9.

## Phase 2: Disposable ERPNext environment (2026-12-02), done

**Result:** the sim is running at <http://localhost:8010>, site `sim.localhost`, with a sanitised copy of
the live manufacturing data. Reset is proven with recorded timings and fingerprints, and every guard
refuses live targets. Nothing in `comp_demo` was written by this phase, and no Compose command was run
in `F:\ERPNEXT\erpnextcomp_demo`. Nothing is committed.

### What was built
- **`sim/` in this repo.** `sim/README.md` holds the full usage, guards and sanitise list.
  - `docker-compose.yml`: project `erpsim`. It has its own MariaDB 11.8 (same flags as live), two
    redis 6.2 containers, network `erpsim_net`, and volumes `erpsim_db_data`, `erpsim_bench_sites` and
    `erpsim_bench_logs`. Port 8010 maps to 8000.
  - `erpsim.py`: the stdlib CLI that holds all the guards. Its commands are `init`, `build-context`,
    `build`, `dump-live`, `init-site`, `sanitise`, `snapshot`, `reset`, `up`, `down`, `status`,
    `fingerprint`, `smoke` and `guard-test`.
  - `bench/Dockerfile`, `bench/start.sh`, `bench/sanitise.py` and `mes/sim.yaml`.
- **Image `erpsim-bench:v16`** is `FROM comp_demo-bench:v16-live`, plus:
  - barcode_shrdc, item_tracking, metabase_integration and my_invois from the host repos;
  - chat_widget and the eu_einvoice pip dependencies, tarred read-only out of `comp_demo-bench-1`;
  - Frappe and ERPNext 16.35.0, unchanged.
  - dsh_bridge is excluded, following the DSH removal entry below. The image was rebuilt for that in
    this phase.
- **Data and secrets** live in `F:\ERPsessions\erpsim` (outside git and OneDrive):
  - `secrets/erpsim.env` (DB root and sim Administrator password);
  - `secrets/sim-api.env` (the sim API user's key and secret);
  - `live-dump/20261202-195329/`, the baseline source;
  - `baseline/`, `build/` and `evidence/`.
- **Baseline source:** a read-only streamed `mariadb-dump --single-transaction` of `_3b87344c91a8f6dd`
  (9.0 MB gz, taken in 18 s) and a tar of `frontend/{public,private}/files` (1,133 files).
- **Sanitising,** applied before the sim served a request:
  - a new `encryption_key`;
  - `simulation_environment: 1`;
  - `mute_emails: 1`;
  - the scheduler off, as on live.
  - **The 3 live ngrok webhooks** (Stock Entry, Delivery Note, Stock Reconciliation) **disabled**, and
    email accounts off.
  - All encrypted `__Auth` rows (the live API secrets) deleted and every `api_key` cleared.
  - A sim-only Administrator password.
  - **Sim API user `appsmith-mes-sim@local.test`,** with the live Appsmith user's 4 roles and fresh keys.
    It is added to `API_USERS` in a sim-only copy of `_prelude.py`.
  - All 23 `mes_*` Server Scripts reinstalled from the comp_demo source, which was only read, with
    `sim/mes/sim.yaml`.
  - The sim site's apps are now frappe, erpnext, barcode_shrdc and item_tracking. shopify, eu_einvoice,
    dsh_bridge, chat_widget, my_invois and metabase_integration were uninstalled.
  - **Visible marker:** a red "SIMULATION ENVIRONMENT" banner on desk (Navbar announcement) and on
    `/login` (Website `banner_html`), and app name "ERPNext SIMULATION".
- **Baseline:** `baseline/database.sql.gz`, the files tars (in `bench restore` layout), and volumes
  `erpsim_db_baseline` and `erpsim_sites_baseline`. **Fingerprint digest `2f55de8d6be3b84a…`.** It covers
  36 tables (WO, Job Card, SLE, GL, Bin, Stock Entry, MES *, Tracked Item, Version, Comment, File and
  others), each with a count, `max(modified)` and a CRC, plus a hash of the site files list.

### How to run it (PowerShell, from the repo root)
- `python sim/erpsim.py up`
- `python sim/erpsim.py down` (keeps the volumes)
- `python sim/erpsim.py reset` (volume snapshot; this is the default)
- `python sim/erpsim.py reset --method restore` (fallback)
- `python sim/erpsim.py guard-test`
- `python sim/erpsim.py status`

Log in as Administrator with `ERPSIM_ADMIN_PASSWORD` from `secrets/erpsim.env`. The API header is
`token KEY:SECRET` from `secrets/sim-api.env`.

### Evidence (in `F:\ERPsessions\erpsim\evidence\`, run 2)
- **Sim writes** (`smoke`, through the sim API token): Stock Entry `MAT-STE-2026-00127` (Material
  Receipt, 9 rows, submitted). Then `mes_work_order_action` on `MFG-WO-2026-00205`:
  - `issue 1` produced Material Transfer for Manufacture `MAT-STE-2026-00128`, and the WO moved to
    In Process;
  - `stop` moved the WO to Stopped.

  The sim fingerprint then differed from the baseline, as expected.
- **Volume-snapshot reset:** matched the baseline (`2f55de8d…`) in **80 s**. A later run took 209 s,
  which is the host's slow Docker storage. The same smoke run produced the same document names again,
  so the naming series were reset too.
- **`bench restore` reset:** matched the baseline in **649 s**, of which the restore itself took 628 s.
  **The volume snapshot is the default.** Run 1 of the restore failed on the files tar layout; that is
  fixed.
- **Guard test:** 15 of 15 refused. The attempts covered:
  - `comp_demo_*` volumes and containers;
  - the live DB name, site and port;
  - `docker exec`/`compose` on live;
  - copying a baseline over a live volume;
  - a volume without the sentinel;
  - an `erpsim_`-named volume without the project label;
  - a labelled decoy volume whose `site_config` points at `_3b87344c91a8f6dd`.
- **Live fingerprint:** the before and after values were **not identical**, and the cause is owner
  activity on live during the runs, not the sim:
  - run 1: the DSH removal at 20:18 (4 Deleted Documents);
  - run 2: 12 Job Cards for MFG-WO-2026-00231…00237, created by Administrator at 20:37 while the sim
    was mid-restore. The owner confirmed on 2026-12-02 that these were theirs.

  Direct checks are in `isolation-direct.txt`:
  - live has 0 Stock Entries with the erpsim remark and no `MAT-STE-2026-00127/128`;
  - live `MFG-WO-2026-00205` is still Not Started (last modified 2026-11-27);
  - the sim API user does not exist on live;
  - the sim containers are only on `erpsim_net` (172.25.x), while live is on `comp_demo_default`
    (172.20.x);
  - `comp_demo-db-1` cannot even be resolved from `erpsim-bench-1`.

### For Phase 3
- Use `erpsim.py` as the only way to control the stack. Import its `guard_all()`, `reset` and
  `fingerprint` rather than re-implementing them.
- A reset takes 1.5 to 3.5 minutes (volume method). The stack is down during the reset, so the session
  manager must hold RESETTING until `reset` exits 0. It verifies the baseline itself and exits 2 on a
  mismatch.
- The sim API base URL is `http://localhost:8010`. Appsmith will use `http://host.docker.internal:8010`.
  Credentials are in `secrets/sim-api.env`; never put them in the frontend.
- Facts about the sim:
  - The site scheduler is off, as on live. Phase 11 decides whether to turn it on.
  - `disable_async: 1` is copied from live.
  - A worker and `bench schedule` run inside the bench container.
- To refresh the baseline from a newer live state, run `dump-live`, then `init-site --force`,
  `sanitise` and `snapshot`. **This full path was not re-run after the DSH change.** The purge in
  `init-site` was tested by the DSH session on a scratch copy, and is now a no-op because live no
  longer has dsh_bridge.
- Other activity seen during this phase (not caused by it): the container `appsmith` was renamed to
  `appsmith-old` and stopped at about 20:03. The `box/` folder and `appsmith/*` changes in this repo
  came from other sessions.

## DSH assistant removed from the sim build (2026-12-02)

The DSH assistant (`dsh_bridge`: the DSH Assistant page and the DSH Action Log DocType) is no longer
needed. Its source was already archived in the live repo (`6af9a5c archived dsh systems`).
- `erpsim.py` no longer copies `dsh_bridge` or its site-packages into the image, and it is out of
  `APPS_ALL`/`APPS_REMOVE`. A new `APPS_RETIRED` list drives `purge_retired_apps_sql()`, which runs
  straight after the DB import and deletes the app's Module Defs, DocTypes (and tables), Pages, roles
  and `installed_apps` entry. It was tested on a scratch copy of the live system tables: 844 to 843
  DocTypes, only DSH Action Log gone, and it is safe to re-run.
- `start.sh` trims `sites/apps.txt` to the apps in the image, so volumes made before this still boot.
- chat_widget is a separate chatbot and is unchanged.
- The `erpsim-bench:v16` image was rebuilt without dsh_bridge in Phase 2 (20:22), and the sim baseline was re-verified on it.
- **Live comp_demo (same day):** `dsh_bridge` uninstalled from `frontend` (bench backup
  `20261202_201801`), its code and package removed from `comp_demo-bench-1`, and the bench restarted.
  New live dumps no longer carry it, so the purge above becomes a no-op.

## Phase 3: Simulation session manager (2026-12-02 to 03), done

**Result:** a tested session manager runs on the sim only (`sim.localhost`, :8010). It has the 8 required
states with an explicit transition table, a DB-enforced "one active session per environment" rule, an
HTTP API for the sim API user, and a host CLI whose reset goes through Phase 2's guarded reset. No
production, stock, Job Card or machine events are generated; only the simulation clock advances. Nothing
in `comp_demo` was written and no Compose command ran in `F:\ERPNEXT\erpnextcomp_demo`. Nothing is
committed.

### Design
- **Store: a Frappe app `erpsim_session`, installed only on the sim** (`sim/apps/erpsim_session`).
  - **Why an app/DocType and not a file or redis:** the record must survive a bench restart and be wiped
    by a reset. The sim DB does both for free: the volume reset restores the baseline, which holds zero
    sessions. A UNIQUE index gives a real DB-level lock. Desk and the API see the same record, and
    Phases 4–11 can link events to it.
  - **Packaging:** the app is baked into `erpsim-bench:v16` in its own layer. `erpsim.py build` copies
    `sim/apps/*` into the build context, so a code change needs only `build` + `up`, with no new read of
    live. The pre-Phase-3 image is kept as `erpsim-bench:v16-pre-phase3`.
  - **Install:** `erpsim.py install_sim_apps()` is idempotent, adds the app to `sites/apps.txt` and runs
    `install-app`. `sanitise` and `init-site` now include it, so a rebuild from scratch gets it too.
- **Guards inside the site** (`guard.py`) mirror Phase 2's: the `SIMULATION_ENVIRONMENT` sentinel,
  `simulation_environment: 1`, `db_name == _erpsim_sim`, and the live denylist (`frontend`,
  `_3b87344c91a8f6dd`). They run in `before_install`, so **the app refuses to install on any non-sim
  site**, and on every API call. The host CLI also runs `erpsim.guard_all()` before install and reset.
- **DocType `Simulation Session`** has these fields:
  - Simulation ID `SIM-<yyyymmdd-hhmmss>-<6 hex>`, unique even across resets (a naming series would
    repeat after a reset);
  - `status`, `environment`, `active_lock`;
  - start and stop timestamps;
  - `time_speed` (simulated seconds per real second, 0.01–3600);
  - `sim_start_time`, `sim_time`, `sim_elapsed_seconds` and `clock_anchor`;
  - child tables for the selected **Workstations** and **Work Orders**;
  - `generated_event_count` (0 in Phase 3);
  - `production_state` (JSON);
  - `last_error`, reset-request fields, and a lifecycle log (child table: from, to, at, by, sim time,
    note).
  - Status can't be edited through desk or REST, and the selection is fixed once a session leaves IDLE.
- **State machine** (`state_machine.py`, pure Python, no Frappe):

  | From | Allowed to |
  |---|---|
  | IDLE | STARTING, RESETTING, ERROR |
  | STARTING | RUNNING, STOPPING, ERROR |
  | RUNNING | PAUSED, STOPPING, ERROR |
  | PAUSED | RUNNING, STOPPING, ERROR |
  | STOPPING | COMPLETED, ERROR |
  | COMPLETED | RESETTING |
  | ERROR | RESETTING |
  | RESETTING | ERROR (a successful reset wipes the record with the DB) |

  Everything else is refused, including same-state moves.
- **One active session per environment:** `active_lock` is a `UNIQUE` column. It holds the site name in
  STARTING, RUNNING, PAUSED, STOPPING and RESETTING, and NULL otherwise.
  - Every transition takes `SELECT … FOR UPDATE` on the session row.
  - A friendly pre-check names the holder, but the index is the real guard. A duplicate-key or deadlock
    error on that index becomes `SessionLockedError`, and the transaction is rolled back.
  - A reset of an idle or completed session also has to claim the lock, so **no reset can be requested
    while another session is active.**
- **Clock:** there is no background process (that is Phase 11).
  - While RUNNING: `sim_elapsed = stored + (now − anchor) × speed`. It is folded into the stored value on
    every state change and on `tick`. Pause freezes it.
  - Because it is wall-clock anchored, it keeps running while the bench restarts. Phase 11 may want to
    pause on service loss instead.
- **Start** has three steps:
  1. A pre-flight re-validates the selection. A stale selection is refused and the session stays IDLE.
  2. STARTING claims the lock.
  3. The site guard and the selection are checked again, the production snapshot is taken, and the
     session moves to RUNNING.

  A failure after STARTING moves the session to ERROR, which releases the lock and records `last_error`.
- **Selection** comes only from the site's data.
  - **Work Orders:** must exist, be submitted, be Not Started or In Process, and have operations.
  - **Workstations:** must exist. If none are given, they are derived from the Work Orders' operations.
    The Voltra routings name a workstation *type*, so every workstation of that type is selected.
  - Every operation must have at least one selected workstation that can run it.
- **Reset:** the restore needs Docker, so it runs on the host.
  - `api.reset(session, force)` moves the session to RESETTING. The lock is held, so nothing can start.
    `force=1` stops an active session first.
  - `simsession.py reset` then:
    1. runs `guard_all`;
    2. refuses if a session is active, unless `--stop-active` is given;
    3. marks the session RESETTING;
    4. runs `erpsim.cmd_reset` (volume snapshot plus fingerprint check);
    5. confirms the environment is IDLE with 0 sessions.
  - A failure marks the session ERROR if the stack is still up. Every step goes to
    `ERPSIM_HOME/evidence/session-journal.jsonl`, outside the sim DB, so it survives resets.

### New baseline (required so the app survives a reset)
- The sim was verified at the Phase 2 baseline (`2f55de8d…`), then the app was installed and a new
  snapshot was taken.
- **New baseline digest: `ace1f13efbcbf9c3…`** (2026-12-02 21:12).
- Compared with the old baseline, the install changed only two things:
  - the new `Simulation Session` table (empty), now in `FP_TABLES`;
  - 5 `Deleted Document` rows, which are stale Scheduled Job Types that Frappe prunes on any app install.
- The Phase 2 baseline files are kept in `F:\ERPsessions\erpsim\baseline-pre-phase3\`.

### API
`POST /api/method/erpsim_session.api.<method>` with header `Authorization: token KEY:SECRET`. The key
and secret come from `secrets/sim-api.env` (user `appsmith-mes-sim@local.test`, granted the new role
**Simulation Manager**). System Manager also works.
- `options` (GET): workstations, eligible work orders, operations, `runnable_on` and `simulatable`.
- `create(work_orders, workstations?, time_speed=60, sim_start_time?, title?)`: returns IDLE.
- `start`, `pause`, `resume`, `stop(session, reason?)`, `tick(session)`.
- `status(session?)` (GET): the environment state, the active session with its live sim time, recent
  sessions, or one session with its lifecycle log.
- `reset(session, force=0)` and `mark_error(session, reason)`.
- Refusals come back as HTTP 417 with `exc_type` `SessionStateError` (invalid move), `SessionLockedError`
  (environment busy) or `ValidationError` (bad selection).

### How to use (PowerShell, from the repo root)
- `python sim/simsession.py options`
- `python sim/simsession.py create --wo MFG-WO-2026-00207 --speed 60` (repeat `--wo`; `--ws` is
  optional)
- `python sim/simsession.py start|pause|resume|stop|tick <SIM-ID>`
- `python sim/simsession.py status [<SIM-ID>]`
- `python sim/simsession.py reset [--stop-active]`
- `python sim/simsession.py live-check`
- `python sim/simsession.py live-test` (dirties the sim, then resets it)

### Test evidence
- **Unit tests:** 27 of 27 pass. They cover:
  - the exact transition table over all 64 state pairs;
  - same-state and unknown states refused;
  - every action path;
  - the lock rule;
  - clock scaling, freeze, accumulation and no rewind;
  - speed bounds;
  - workstation and type matching.

  Run them with
  `python -m unittest discover -s sim/apps/erpsim_session/erpsim_session/tests -t sim/apps/erpsim_session -v`.
- **Live tests:** evidence JSONs are in `F:\ERPsessions\erpsim\evidence\phase3-live-test-*.json`.
- **Final run (run 3, 2026-12-03 09:26–09:28): 33 of 33 passed in 106 s**
  (`phase3-live-test-20261203-092806.json`). It covered:
  - Discovery: 17 workstations; 33 eligible Work Orders, 27 of them simulatable.
  - Selections refused: a missing Work Order, a draft Work Order, workstations that cannot run the
    operations, and speed 0.
  - Create two sessions in IDLE. **Start** A: IDLE→STARTING→RUNNING, with the lock and a production
    snapshot.
  - **Duplicate start** refused: A again gives `SessionStateError`; B while A is RUNNING or PAUSED gives
    `SessionLockedError`, and B stays IDLE.
  - **DB-level:** a raw SQL `UPDATE` claiming the lock for B fails with `Duplicate entry` on the UNIQUE
    index `active_lock` (Non_unique = 0).
  - **Clock:** advances at 60× while running. **Pause** freezes it with the lock kept; **resume**
    continues it.
  - Refused: double pause, resume while running, a REST `PUT status=COMPLETED`, and a reset of a running
    session without force.
  - **Bench restart** (`compose restart bench`): A is still RUNNING with the same ID, start timestamp and
    lock, the clock has continued, and B is still refused.
  - **Stop:** RUNNING→STOPPING→COMPLETED and the lock is released. Stop again and restart after
    COMPLETED are both refused.
  - **Two simultaneous starts:** one RUNNING, the other `SessionLockedError` and left IDLE.
  - **Reset during an active session:**
    - the host reset is refused while B is RUNNING;
    - `reset --stop-active` moves B through STOPPING→COMPLETED→RESETTING, runs the guarded volume reset,
      verifies the baseline (`ace1f13e…`), and confirms 0 sessions and environment IDLE;
    - the journal recorded it.
  - **Live site check** clean (details below).

  The sim was left reset to the baseline.
- **Run 1 (2026-12-02):** 29 steps passed. Then Docker Desktop's engine failed (`docker ps` returned
  HTTP 500, then the daemon disappeared; the host restarted at 09:20 on 12-03) in the middle of the
  "reset during an active session" step, so the bench never answered ping.
  - The harness wrongly reported that as a pass and has been fixed: an aborted step is now a failure.
  - After Docker came back, `erpsim.py reset` restored and verified the baseline in 89 s.
- **Run 2:** 32 of 33 passed.
  - One real finding: with two truly simultaneous starts, InnoDB chose the loser as a deadlock victim.
    Frappe raises that as `QueryDeadlockError`, which was not mapped. Safety held (one RUNNING, the
    loser rolled back and left IDLE), but the error type was wrong.
  - Fixed by treating `frappe.QueryDeadlockError` as a lock conflict. The image was rebuilt.
- **Live site check** (read-only SELECTs and a directory listing on live): 0 DocTypes, tables, Module
  Def, `Simulation Manager` role or installed-app rows. There is no `apps/erpsim_session`, no
  `apps.txt` entry and no `.pth` file in `comp_demo-bench-1`.

### What Phase 4 needs
- **Hook point:** a RUNNING session (`status()` → `active_session`). Use its `workstations`,
  `work_orders` and `production_state` (per-operation `candidates`), and its clock. Read the current sim
  time from `summary()`, or call `tick` to persist it.
- **Events:**
  - write machine events linked to the session ID;
  - increment `generated_event_count` in the same transaction (under the session row lock, as `_step`
    does);
  - fill `production_state.workstations[].machine_state`, which is `null` today.
- Only emit events while the session is RUNNING. Pause and stop are already enforced; check `status`
  under the row lock.
- Machine-state transitions get their own table, in the same style as `state_machine.py`. `mes_oee`
  stays unchanged: map onto its 4 states (SIMULATOR-ARCHITECTURE §5).
- Q5 (downtime and quality in standard or MES doctypes) is still open; decide it before Phase 4/8 writes
  records.
- Any new DocType needs a new baseline snapshot (`erpsim.py snapshot` after install), or a reset will
  remove it. Add its table to `FP_TABLES` so the baseline check proves resets wipe it.
- The host was slow and Docker Desktop failed once during this phase. Long steps should keep running in
  the background and treat a missing ping as a failure, not a pass.

## Phase 4: Machine state engine (2026-12-03), done

**Result:** a tested machine state engine runs on the sim only (`sim.localhost`, :8010), inside the
`erpsim_session` app.
- Machines are the Workstations of the session.
- They change state only through an explicit transition table with a cause.
- Every change is a persisted, idempotent event linked to the Simulation ID.
- The events convert into `mes_oee` `MachineEvent`s, and the engine was not changed.

Nothing in `comp_demo` was written, and no Compose command ran in `F:\ERPNEXT\erpnextcomp_demo`.
`repos/mes_oee` has no changes (git clean, 35/35 tests). No production quantities, stock, Job Card time
logs or Work Order changes are generated. Nothing is committed.

### Q5 decision (owner, 2026-12-03): Combination
- **Source of truth:** a new sim-only DocType, **`Simulation Machine Event`**, holds all 9 states, the
  session link, sim time, cause, source and the idempotent event id. Neither ERPNext nor the MES has a
  doctype that can hold these.
- **MES mirror:** a DOWN/REPAIRING episode also opens one **MES Machine Issue**.
  - The issue has `machine_status = Completely Down`, is tagged `[SIMULATION]`, and carries request id
    `sim:<event id>`.
  - It moves to In Progress on REPAIRING and to Resolved on recovery. Stopping the session resolves any
    issue still open.
  - The existing MES dashboard and job screens therefore show the breakdown with no Appsmith change.
- **Downtime Entry** (standard ERPNext) is **not** written in Phase 4. Phase 5 writes it in its "downtime
  recording" step.
- A reset wipes all three.

### Design
- **Pure rules** in `erpsim_session/machine_state.py` (standard library only, no Frappe), in the style of
  `state_machine.py`:
  - **States:** RUNNING, IDLE, DOWN, REPAIRING, SETUP, STARVED, BLOCKED, QUALITY_HOLD, OFFLINE.
  - **Start state:** IDLE, with cause `session_start`. It is implicit, not stored as an event.
  - **The table** `TRANSITIONS[(from, to)]` lists the causes each move accepts, 29 moves in all. A move
    outside the table, a same-state move, a missing cause, or a cause the move does not accept is refused
    (`MachineTransitionError`).

  | From | To (cause examples) |
  |---|---|
  | RUNNING | IDLE (no_work, operator_break, operator_unavailable, job_complete), DOWN (faults¹), SETUP (changeover, tooling_change, first_article_check), STARVED (material_shortage, upstream_stopped, missing_component), BLOCKED (downstream_full, downstream_stopped), QUALITY_HOLD (defect_detected, inspection_failed, spc_out_of_control) |
  | IDLE | RUNNING (production_start, operator_returned), SETUP, DOWN (faults), OFFLINE (shift_end, planned_maintenance, power_off) |
  | DOWN | REPAIRING (repair_started) **only** |
  | REPAIRING | RUNNING or IDLE (repair_complete), DOWN (repair_failed, spare_part_wait) |
  | SETUP | RUNNING (setup_complete), IDLE (setup_complete, setup_cancelled), DOWN (faults), QUALITY_HOLD (first_article_failed) |
  | STARVED | RUNNING (material_available), IDLE (material_available, no_work), DOWN (faults) |
  | BLOCKED | RUNNING (downstream_cleared), IDLE (downstream_cleared, no_work), DOWN (faults) |
  | QUALITY_HOLD | RUNNING (quality_released), IDLE (quality_released, no_work), SETUP (adjustment), DOWN (faults) |
  | OFFLINE | IDLE (power_on, shift_start) **only** |

  ¹ Faults: minor_breakdown, major_breakdown, mechanical_failure, electrical_failure, tool_breakage,
  safety_stop.

  These shortcuts are deliberately refused:
  - DOWN → RUNNING or IDLE (a breakdown is always repaired);
  - DOWN or REPAIRING → OFFLINE;
  - RUNNING → OFFLINE (production stops first);
  - OFFLINE → RUNNING.

  `python sim/simsession.py machine-catalogue` prints the full table.
- **Sources:** `MANUAL` (an operator or API caller) and `ENGINE` (the simulator; production-driven causes
  such as STARVED from Phase 5/6). `SYSTEM` is internal only.
- **Event:** the DocType `Simulation Machine Event` has these fields:
  - `session`, `seq`, `event_id` (UNIQUE), `workstation`;
  - from/to state, cause and its label, source, note and an optional `work_order`;
  - `sim_time`, `sim_elapsed_seconds`, `previous_state_seconds`, `recorded_at` (real time) and `by_user`;
  - `oee_state`, `oee_reason` and `mes_machine_issue`.

  The name is `<SIM-ID>-E<seq>`. There is a UNIQUE index on (`session`, `seq`) and an index on
  (`session`, `workstation`, `seq`). Events are read-only:
  - desk shows no New button;
  - REST insert, update and delete are refused, because the roles have read-only permission;
  - the controller refuses any write that does not come from the engine.
- **Engine** (`erpsim_session/machine.py`). One transaction per event:
  1. end the current transaction;
  2. `SELECT … FOR UPDATE` on the session row, which serialises the session's events;
  3. if the event id is already applied, return the original event (`duplicate: true`) and change nothing.
     The same id with a different change is refused (`MachineEventConflict`);
  4. refuse unless the session is RUNNING (`SessionStateError`; this covers PAUSED, STOPPING, COMPLETED
     and the rest);
  5. refuse a workstation that is not in the session;
  6. read the current state from the workstation's last event (locking read);
  7. check the move against the table;
  8. compute the sim time;
  9. insert the event;
  10. apply the MES mirror;
  11. in the same transaction, `generated_event_count + 1` and update
      `production_state.workstations[]` (`machine_state`, cause, since, `event_count`, open issue), plus
      `machine_summary`;
  12. commit.

  The event table is authoritative. `machine_states` reads it, and reports whether the cache agrees.
- **Concurrency:** MariaDB 11.8 runs with `innodb_snapshot_isolation=ON`. A locking read of a row that
  changed after the transaction's read view fails with "record has changed", which Frappe raises as
  `QueryDeadlockError`.
  - The engine therefore ends the transaction just before it takes the lock (nothing has been written by
    then), and retries a deadlock victim up to 3 times.
  - The retry is safe because the event id is fixed before the first attempt.
  - The Phase 3 session actions still surface such a race as an error rather than a stale write.
- **Sim time:** the default is the session's current sim time. A caller (for example the Phase 6
  generator) may pass `at_sim_seconds`, anywhere between the session's previous machine event and now.
  It may not go earlier or into the future, so history stays in time order.
- **Session changes (`session.py`):**
  - At start, `production_state` (now `phase: 4`) lists every selected workstation as IDLE.
  - Stop, and a forced reset, resolve the session's open mirrored MES issues.
  - The Phase 3 live test now accepts `phase >= 3`.
- **Desk:**
  - The *Simulation Machine Event* list is colour-coded by state, with filters for session, workstation,
    state, cause and source.
  - The *Simulation Session* form has a live **Machine States** table (an HTML field filled by
    `simulation_session.js` through `machine_states`) and a **Machine Events** button.
  - `Workstation.status` is **not** written: ERPNext's own Job Card code sets it (`job_card.py`), so
    Phase 5 owns it.
- **`mes_oee` mapping** (architecture §5). The engine is not changed:
  - RUNNING maps to RUNNING;
  - DOWN and REPAIRING map to DOWN;
  - IDLE and OFFLINE map to STOPPED;
  - SETUP, STARVED, BLOCKED and QUALITY_HOLD map to PAUSED.

  The reason is `<STATE>/<cause>`. `oee_downtime_rules()` gives a `DowntimeRule` for every reason:
  - planned: OFFLINE, IDLE/no_work, IDLE/session_start, and SETUP up to an allowance (default 30 min;
    the excess is a loss);
  - always a loss: SETUP/adjustment, and every reason from DOWN, REPAIRING, STARVED, BLOCKED and
    QUALITY_HOLD.

  `api.machine_oee_events` exports the history, including each machine's implicit IDLE start, as
  `MachineEvent` fields (`source` SIMULATED, `machine` = Workstation, `run_id` = Simulation ID,
  `ts` = sim time). The host adapter `sim/oee_adapter.py` builds `MachineEvent`/`DowntimeRule`/`OEEConfig`
  objects and calls `calculate_oee` from `repos/mes_oee` as it is.

### API (sim API user `appsmith-mes-sim@local.test`, role Simulation Manager; System Manager also works)
`/api/method/erpsim_session.api.<method>`. `session` defaults to the active session.
- `machine_catalogue` (GET): states, transitions with their causes, labels and the `mes_oee` mapping.
  Phase 9 can build its buttons from this.
- `machine_states(session?)` (GET): per machine the state, cause, since (sim time), seconds in state,
  `oee_state`, open MES issue and `allowed_next` (target → causes). Also the summary counts,
  `accepting_events` and `cache_consistent`.
- `machine_history(session?, workstation?, limit=200, after_seq?)` (GET): events in sequence order. Use
  `after_seq` for incremental polling.
- `machine_transition(session?, workstation, to_state, cause, event_id?, source?, note?, at_sim_seconds?, work_order?)`
  (POST): returns `applied`, `duplicate`, the event, the machine view and the session count.
- `machine_oee_events(session?, workstation?, setup_allowance_minutes=30)` (GET).
- Refusals are HTTP 417 with `exc_type` `MachineTransitionError`, `SessionStateError` or
  `MachineEventConflict`, plus 403 for direct REST writes.

### How to use (PowerShell, from the repo root)
- `python sim/simsession.py machines [ID]`
- `python sim/simsession.py transition WS TO_STATE CAUSE [--session ID] [--event-id E] [--source ENGINE] [--note N] [--at SECONDS]`
- `python sim/simsession.py machine-history [ID] [--ws WS]`
- `python sim/simsession.py machine-oee [ID]`
- `python sim/simsession.py machine-catalogue`
- `python sim/simsession.py machine-test` (dirties the sim, then resets it)
- `python sim/simsession.py install --migrate` (after a DocType change: install or migrate on the sim
  only)

### Build, install and new baseline
- **Image:** the image before this phase was tagged `erpsim-bench:v16-pre-phase4`. `erpsim.py build` then
  rebuilt only the sim-apps layer, in 3 s. `up` followed.
- **Install:** `simsession.py install --migrate` ran `bench --site sim.localhost migrate` in 68 s. Migrate
  also did the following, all harmless:
  - pruned 51 orphan standard Reports from old HR, Education and Healthcare modules, and 1 Desktop Icon
    (52 Deleted Document rows plus 52 Comment rows);
  - re-saved the Navbar announcement, where `&mdash;` became `—`. The SIMULATION banner is intact.
- **Before install:** the sim matched the Phase 3 baseline `ace1f13e…`. The only difference was the key for
  the not-yet-created table.
- **New baseline**, taken after install with zero sessions and zero events:
  **`ebccfb4413d59ac09cf57f1497a70a9c3cb7afbd6918a524f573eddfc919b3bc`** (2026-12-03 09:53).
  - `FP_TABLES` now includes `Simulation Machine Event`.
  - The Phase 3 baseline files are kept in `F:\ERPsessions\erpsim\baseline-pre-phase4\`.

### Test evidence
- **Unit:** 53 of 53 pass (27 from Phase 3 and 26 new):
  - the exact table over all 81 state pairs;
  - every pair outside the table refused with any cause;
  - same-state moves refused;
  - every move needs a cause and accepts only its own causes;
  - every state reachable from IDLE and able to get back to RUNNING;
  - the brief's four example sequences;
  - refused shortcuts and history replay;
  - event-id, source and sim-time rules;
  - the 9 → 4 mapping and downtime rules;
  - the MES mirror rule;
  - **the `mes_oee` conversion against a hand calculation:** a 240 min window with 30 min planned, 45 min
    unplanned and 165 min run gives A = 165/210, and a setup over its allowance becomes a loss.

  Run them with
  `python -m unittest discover -s sim/apps/erpsim_session/erpsim_session/tests -t sim/apps/erpsim_session -v`.
- **Live (`machine-test`): 38 of 38 passed in 76 s on the first run**
  (`F:\ERPsessions\erpsim\evidence\phase4-machine-test-20261203-095450.json`). The session used
  MFG-WO-2026-00015 on WS-ASSEMBLY, WS-CUTTING and WS-PACKING. It covered:
  - **Catalogue:** 9 states and 29 transitions.
  - **Before start:** a transition is refused while the session is IDLE. After start, every machine is IDLE
    in both `production_state` and `machine_states`.
  - **Valid sequence 1:** RUNNING → DOWN → REPAIRING → RUNNING. It opened MES-MCH-00017, which the MES
    query sees as "Completely Down", then moved it to In Progress, then to Resolved. The history has
    seq 1–4 with sim times in order.
  - **Valid sequence 2:** RUNNING → IDLE → RUNNING, → QUALITY_HOLD → RUNNING, and → STARVED → RUNNING
    (source ENGINE). Count 11 = 11 events, and the cache agrees.
  - **Refused, with state and count unchanged:**
    - RUNNING → REPAIRING, RUNNING → OFFLINE and RUNNING → RUNNING;
    - a wrong cause and a missing cause;
    - an unknown state;
    - a workstation outside the session;
    - source SYSTEM;
    - an event time in the future and an event time before the previous event.
  - **Idempotency:**
    - the same id twice is applied once, and the repeat returns the original;
    - the same id with a different change gives `MachineEventConflict`;
    - **three simultaneous requests with one id: 1 applied, 2 duplicates;**
    - **two simultaneous events on two machines: both applied, seq 14 and 15** (serialised, unique seq).
  - **Direct writes:** REST insert, update and delete of an event are refused (403).
  - **Paused:** a transition is refused while PAUSED. A retried, already-applied id while PAUSED returns
    the original and changes nothing. After resume, events are accepted again.
  - **`mes_oee`:** 21 MachineEvents (18 events plus 3 implicit starts) pass `normalise` with no issues.
    The unchanged engine's operating time equals the RUNNING time computed independently from the history:
    WS-ASSEMBLY 145.6 s = 145.6 s (A = 0.446), and WS-CUTTING 62.8 s = 62.8 s (A = 0.755).
    - Run, planned and unplanned time add up to the window.
    - The expected reasons are present (DOWN/major_breakdown, REPAIRING/repair_started,
      STARVED/material_shortage and others).
    - The only issue is `NO_OUTPUT`, which is expected because Phase 4 produces no units.
  - **Bench restart** (10 s): states, count (18) and the full history are identical, and the session is
    still RUNNING. The next event is seq 19.
  - **Stop:** a transition is refused after COMPLETED. Stop resolved the MES issue left open
    (MES-MCH-00018). The history is still readable (19 = 19).
  - **Reset** (37 s, baseline `ebccfb44…` verified): machine events went from 19 to 0, mirrored MES issues
    from 2 to 0, and sessions from 1 to 0.
  - **Live site check** clean (details below).
- **Phase 3 regression:** `live-test` on the new code passed **33 of 33** in 90 s
  (`phase3-live-test-20261203-095640.json`). It ends with a reset, which verified the new baseline
  `ebccfb44…`. The sim was left at that baseline: environment IDLE, 0 sessions, stack up.
- **Desk:** the form and list scripts are served in the DocType meta (`__js`, `__list_js`), and the event
  DocType has `in_create = 1`.
- **Live site check** (read-only SELECTs and a directory listing):
  - 0 DocTypes and 0 tables (`tabSimulation Session%` / `tabSimulation Machine%`);
  - **0 MES Machine Issues tagged `sim:` or `[SIMULATION]`**;
  - no Module Def, role or installed-app rows;
  - no `apps/erpsim_session`, no `apps.txt` entry, no `.pth` file, and no hooks mentioning the app in
    `comp_demo-bench-1`.

### What Phase 5 needs
- **Hook point:** `erpsim_session.machine.transition(session, ws, to_state, cause, source="ENGINE", event_id=…, at_sim_seconds=…)`
  is the only way to change machine state.
  - Use **deterministic event ids** (for example `<SIM>:<WO>:<op>:<step>`), so a retried workflow step
    never applies twice.
  - Call it with production-driven causes: `material_shortage` → STARVED, `material_available` →
    RUNNING, `job_complete` → IDLE, `changeover` → SETUP, and so on.
  - Use `ms.allowed_next(state)` to choose a valid move. Never write the event table or
    `production_state.workstations[].machine_state` directly.
- **`generated_event_count`** counts all generated events. Phase 5 events must also increment it under
  the session row lock (`SELECT … FOR UPDATE`, as `machine._session_row(lock=True)` does). Note that
  `seq` is per machine-event table, not the session count.
- **Downtime Entry** (Q5): write one standard ERPNext Downtime Entry when a breakdown episode closes
  (REPAIRING → RUNNING or IDLE). Its time range comes from the events' sim times, and `stop_reason` is
  mapped from the cause. Decide whether a Job Card's downtime should also link to it.
- **`Workstation.status`:** ERPNext Job Card code sets it (Production, Off, …). Decide whether the machine
  state should drive it, or leave it to ERPNext.
- **MES mirror timing:** the mirror uses real time (`creation`, `resolved_on`), while `mes_sf_dashboard`
  computes downtime from real time. Phase 9/10 should use `machine_oee_events`, which is in sim time, for
  OEE.
- **Session actions:** they do not retry the snapshot-isolation race (`QueryDeadlockError` on a pause that
  collides with an event). Retry them if Phase 11's background runner hits this.
- **New DocTypes:** run `simsession.py install --migrate`, add the table to `FP_TABLES`, then
  `erpsim.py snapshot` from a verified-clean sim.

## Phase 5: Manufacturing workflow engine (2026-12-03), done

**Result:** a tested workflow engine runs on the sim only (`sim.localhost`, :8010), inside the
`erpsim_session` app. It takes a Work Order of the session from selection to completion:
- It reads everything from the site: BOM, operations and their sequence, workstations, Job Cards,
  warehouses, stock and employees. Nothing is hardcoded.
- It acts only through ERPNext's own documents and whitelisted methods (Stock Entry, Job Card
  `start_timer` / `complete_job_card` / `pause_job` / `resume_job` / `submit`, Downtime Entry). It makes no
  direct table writes to ERPNext data.
- Every step is a validated, persisted, idempotent event. Machine state changes go only through the Phase 4
  engine with `source=ENGINE` and deterministic event ids.

Nothing in `comp_demo` was written, and no Compose command ran in `F:\ERPNEXT\erpnextcomp_demo`.
`repos/mes_oee` and Appsmith were not touched. Nothing is committed. Phase 6 was not started.

### Design
- **Pure rules** in `erpsim_session/workflow_rules.py` (standard library only):
  - **Steps** (the brief's items 1–10): `load` (1–2), `check_materials` (3), `transfer_materials` (4),
    `start_operation` (5–6), `produce` (6–7, repeatable), `complete_operation` (7), `manufacture` (8–9),
    `complete_work_order` (10). Two more, `job_paused` and `job_resumed`, are recorded only by the machine
    hook.
  - **Facts:** the Work Order's state is rebuilt by replaying its events (`replay`). The facts hold the
    plan from `load` (operations with sequence, candidates, Job Card), each operation's status (PENDING,
    RUNNING, PAUSED, DONE), good and rejected units, and the material check result.
  - **Stages:** SELECTED → LOADED → MATERIAL_SHORTAGE / MATERIALS_AVAILABLE → MATERIALS_TRANSFERRED →
    IN_PRODUCTION → OPERATIONS_DONE → FG_PRODUCED → COMPLETED.
  - **`check_step` refuses:**
    - any step before `load`, and a second `load`;
    - a transfer before a successful material check, or a second transfer;
    - starting an operation before the transfer, before every operation with a lower sequence is DONE, or
      with no input;
    - producing or completing an operation that is not RUNNING (PAUSED counts as not running);
    - producing more than is left (input − good − rejected) or nothing at all;
    - completing an operation with units left, or with no good units;
    - `manufacture` before every operation is DONE, or with no good units;
    - `complete_work_order` before `manufacture`.
  - **Quantities:** an operation's input is the Work Order qty for the first operations, then the smallest
    good count of the operations before it. Finished goods = the good units of the last operations;
    rejects are process loss and never become finished goods.
  - `next_step` gives the deterministic next step (or "blocked" with a reason), which `workflow_run` uses.
  - Event ids: `<SIM>:<WO>:<step>[:op<n>][:<cycle>]`; machine actions `<SIM>:<WO>:op<n>:<action>:<n>`.
- **Engine** in `erpsim_session/workflow.py`:
  - `step()` commits, locks the session row (`SELECT … FOR UPDATE`), replays the facts and builds the
    deterministic event id. A repeated id returns the original with `duplicate: true` (also while PAUSED);
    the same id with other parameters is refused (`WorkflowEventConflict`). Then it checks the session is
    RUNNING, that the Work Order is in the session, and `check_step`.
  - The handler calls ERPNext. If ERPNext refuses, the step rolls back and is refused as `ERPNextRefused`
    with ERPNext's message.
  - The event, the machine events of the step, the `production_state.workflow` cache and
    `generated_event_count` are written in one transaction. Machine transitions inside a step use
    `machine.transition(commit=False)`. A snapshot-isolation deadlock is retried (3 times).
  - **Step handlers:**
    - `load` refuses a Work Order that is not submitted or eligible, already has finished goods, tracks
      semi-finished goods, has a partly-done operation, more than one draft Job Card per operation, Job
      Cards with time logs, or a Job Card qty that differs from the Work Order.
    - `check_materials` compares each required item's remaining need with `Bin.actual_qty` in its source
      warehouse.
    - `transfer_materials` re-checks the stock, then submits ERPNext's Material Transfer for Manufacture:
      `make_stock_entry` for "Work Order" mode, the Job Card's `make_stock_entry` per Job Card for "Job
      Card" mode, and nothing for `skip_transfer` (ERPNext backflushes in the Manufacture entry).
    - `start_operation` picks the Job Card's workstation if it is a free IDLE machine of the session,
      otherwise another candidate (the draft Job Card is moved). It picks the operator ERPNext does not
      consider busy, calls `start_timer` at the simulation time, and moves the machine to RUNNING
      (`production_start`).
    - `produce` needs the machine RUNNING. It closes the running time log with `complete_job_card(qty=good,
      pending_qty=units still to process)`, so ERPNext's Job Card process loss equals the units rejected so
      far. A new time log starts if units remain.
    - `complete_operation` closes any open log, submits the Job Card (ERPNext updates the Work Order
      operation and its own checks run) and moves the machine to IDLE (`job_complete`).
    - `manufacture` submits ERPNext's Manufacture entry for the routing's good units plus losses. ERPNext
      takes the process loss from the operations; the engine refuses if the booked finished goods differ
      from the good units.
    - `complete_work_order` confirms ERPNext has the Work Order Completed.
  - **Machine hook** (`on_machine_transition`, called inside `machine._transition`): when a machine with a
    running Job Card leaves RUNNING, the Job Card is paused (`pause_job`); when the machine is RUNNING again,
    it is resumed (`resume_job`). Each is a `job_paused` / `job_resumed` event, counted too.
  - **`workflow_machine`**: breakdown, repair_start, repair_complete, quality_hold, quality_release, starve,
    material_available, block and unblock on the machine of a running operation.
  - **Stop** (`close_at_stop`): open breakdowns get their Downtime Entry to the stop time, and running Job
    Cards are paused, so ERPNext keeps no open time log. Failures there are warnings and never block the
    stop.
- **New DocType `Simulation Workflow Event`** (immutable, written only by the engine, read-only for System
  Manager and Simulation Manager): session, seq, event id (unique), step, Work Order, operation, qty and
  rejected qty, sim time, source, Job Card, workstation, employee, Stock Entry, machine event, params and
  result. Unique (session, seq), index (session, work_order, seq).
- `Simulation Machine Event` gained a `downtime_entry` link.
- **Desk:** the Simulation Session form shows a workflow table (Work Order, stage, operations, next step,
  ERPNext status) and a "Workflow Events" button.

### Decisions
- **Downtime Entry** (Phase 4 open item): written when a breakdown episode closes (REPAIRING → RUNNING or
  IDLE), or at stop. `from_time` is the sim time the machine went DOWN, `to_time` the sim time it recovered.
  `operator` is the operation's employee (otherwise the first active employee of the company). `stop_reason`
  is mapped from the cause: minor_breakdown, mechanical_failure and tool_breakage → Machine malfunction;
  major_breakdown → Unplanned machine maintenance; electrical_failure → Electricity down; safety_stop and
  anything else → Other. Remarks carry `[SIMULATION]`, the session, the MES Machine Issue, the Work Order
  and the Job Card.
- **Job Card ↔ downtime:** the standard Job Card has no downtime link, so the Downtime Entry remarks name
  the Work Order and Job Card, and the Job Card itself shows the pause as a gap between time logs (On Hold).
- **`Workstation.status`** (Phase 4 open item): **left to ERPNext; the simulator never writes it.**
  ERPNext's `Job Card.update_workstation_status` sets it whenever a Job Card changes. It looks at the first
  draft, not-completed Job Card on that workstation, ordered by status descending: Work In Progress →
  Production, On Hold → Idle, Open → Off; with none, Off. The machine hook pauses and resumes the Job Card, so
  the status leaves Production when the machine stops and returns to Production when it runs again.
  - **Measured nuance:** other Work Orders' Open Job Cards queued on the same workstation sort before On
    Hold, so on P1-FAL-01 a breakdown shows **Off**, not Idle. That is ERPNext's own rule; the test checks the
    status against that rule computed independently.
  - The MES reads `Workstation.status` only for display (`mes_schedule_board`, `mes_workstation_queue`);
    breakdowns reach the MES through MES Machine Issue (Phase 4).
  - *Owner can override:* a hybrid could also write `Problem` while DOWN and `Setup` while SETUP. Not done,
    because ERPNext rewrites the field on the next Job Card change anyway.
- **Time:** Job Card time logs and Downtime Entries use simulation time. Stock Entries post at real time
  (ERPNext's posting rules); their remarks carry the simulation time.
- **Quantities:** good and rejected units are given per step (or by `workflow_run`'s `--cycles` and
  `--reject`); deterministic, as the brief allows. Phase 6 makes them time-driven.

### API (sim API user, role Simulation Manager; System Manager also works)
- `GET erpsim_session.api.workflow_catalogue`
- `GET …workflow_status(session=None, work_order=None)`: stages, operations, quantities and next step, next
  to ERPNext's Work Order, Job Cards and Stock Entries, plus `counts_consistent`.
- `POST …workflow_step(work_order, step, session=None, operation=None, qty=None, rejected_qty=None,
  cycle=None, event_id=None, source=None, note=None)`
- `POST …workflow_run(work_order, session=None, cycles=1, rejects=None, until=None)`
- `POST …workflow_machine(work_order, operation, action, session=None, cause=None, n=None, event_id=None,
  note=None)`
- `GET …workflow_history(session=None, work_order=None, limit=500, after_seq=None)`
- Retrying: repeatable steps (`check_materials`, `produce`) default to the next cycle number. A caller that
  may retry should pass `cycle` or `event_id`, so a retry is a duplicate rather than a second cycle.

### How to use (PowerShell, from the repo root)
- `python sim/simsession.py workflow [ID] [--wo WO]`
- `python sim/simsession.py workflow-step WO STEP [--op N] [--qty Q] [--rejected R] [--cycle N]`
- `python sim/simsession.py workflow-run WO [--cycles N] [--reject OP=UNITS] [--until STAGE]`
- `python sim/simsession.py workflow-machine WO OP ACTION`
- `python sim/simsession.py workflow-history`, `workflow-catalogue`
- `python sim/simsession.py workflow-test` (dirties the sim, then resets it)

### Build, install and new baseline
- **Image:** the image before this phase was tagged `erpsim-bench:v16-pre-phase5`, and the Phase 4 baseline
  files are kept in `F:\ERPsessions\erpsim\baseline-pre-phase5\`. `erpsim.py build` rebuilt the sim-apps
  layer in 5 s; `up` followed (ping after 11 s).
- **Before install:** the sim matched the Phase 4 baseline `ebccfb44…`; the only difference was the key of
  the not-yet-created table.
- **Install:** `simsession.py install --migrate` ran migrate in 57 s (rc 0). As in Phase 4, migrate pruned
  51 orphan standard Reports (51 Deleted Document + 51 Comment rows). Nothing else changed.
- **New baseline**, taken after install with zero sessions and zero events:
  **`facb8cf33a58d5f05ec8d3efd53cf0cf343a317df5fb9f1c29b5a165222f1785`** (2026-12-03 10:31).
  `FP_TABLES` now includes `Simulation Workflow Event`.
- **One code fix during the live runs:** the site's Stock Entry Types all have `is_standard = 0` (the v16
  flag was never set on this data), so ERPNext's `set_stock_entry_type` finds none and the Stock Entry from
  `make_stock_entry` fails on the mandatory `stock_entry_type`. The engine now takes the Stock Entry Type with
  the same purpose (standard first, then the one named like the purpose). Site data is not changed. A
  read-only SELECT shows the live site has the same data (9 types, all `is_standard = 0`); see the follow-up
  below.

### Test evidence
- **Unit: 80 of 80 pass** (53 from Phases 3–4, 27 new in `tests/test_workflow_rules.py`): plan building and
  sequence order, every step-order refusal, quantities and rejects through the routing, finished goods from
  good units only, replay and `next_step` runs (cycles, rejects, blocked on a shortage), deterministic event
  ids and signatures, workstation and operator choice, and the Downtime Entry stop-reason mapping.
  `python -m unittest discover -s sim/apps/erpsim_session/erpsim_session/tests -t sim/apps/erpsim_session -v`
- **Live (`workflow-test`): 55 of 55 passed in 102 s**
  (`F:\ERPsessions\erpsim\evidence\phase5-workflow-test-20261203-104003.json`). Earlier runs found the Stock
  Entry Type issue above and two test-script errors; run 4 had 54/55, the one failure being a wrong
  expectation of Workstation "Idle" (see the decision above).
  - **Work Orders chosen by rule** from 15 candidates: MFG-WO-2026-00205 (FG-RH-800, qty 5, 3 operations:
    Final Assembly → Hi-Pot & Function Test → Packing) and MFG-WO-2026-00207 (SA-ARM-L) for the shortage.
  - **Refused before the work:** a step while the session is IDLE; `check_materials` before `load`; an
    unknown step; a Work Order outside the session; start before the transfer; transfer before the check.
  - **Load** read the BOM, the 3 operations in sequence with their candidate workstations and draft Job Cards.
    A second `load` is a duplicate.
  - **Transfer:** one submitted Material Transfer for Manufacture tagged `[SIMULATION]`; its 18 Stock Ledger
    rows move each of the 9 items' 5 units from P1 Stores into WIP and balance to zero. A second transfer is a
    duplicate (still 1 Stock Entry).
  - **Sequence and finished goods:** op 2 before op 1 is refused by the engine **and by ERPNext itself**
    (`run_doc_method start_timer` → `OperationSequenceError`). A Manufacture before the operations is refused
    by the engine **and by ERPNext itself** (`make_stock_entry` → `OperationsNotCompleteError`).
    `complete_work_order` before `manufacture` is refused.
  - **Op 1:** start puts Job Card PO-JOB00369 in Work In Progress with a running time log and an operator,
    the machine RUNNING and the Workstation in Production. Produce 2.
  - **Breakdown:** machine DOWN, Job Card On Hold with its log closed, op PAUSED; Workstation left Production
    (Off, by ERPNext's rule). Produce and complete are refused. After repair the Job Card is Work In Progress
    again with a new log and the Workstation is in Production. **Downtime Entry DT-00009:** P1-FAL-01, the
    Job Card's operator, from the DOWN sim time to the recovery sim time (3.1 min), stop reason "Unplanned
    machine maintenance", remarks with `[SIMULATION]`, the Work Order and the Job Card.
  - **Concurrency:** three simultaneous `produce 2 + 1 rejected` with one event id: 1 applied, 2 duplicates;
    Job Card 4 completed, 1 process loss. Over-production refused; the same id for another step refused
    (`WorkflowEventConflict`); REST insert of a workflow event refused (403).
  - **Paused session:** a step is refused; a retried, already-applied id returns the original and changes
    nothing.
  - **Complete op 1:** Job Card submitted and Completed, Work Order operation 4 completed + 1 process loss,
    machine IDLE.
  - **Op 2:** input 4 (op 1's good units). Produce 1, quality hold (Job Card On Hold, op PAUSED, produce
    refused), release, 4 more refused (only 3 left), produce 3, complete: 4 completed, 1 process loss (op 1's
    reject). **Op 3** ran through `workflow_run --until OPERATIONS_DONE` (3 steps). No finished goods yet.
  - **Bench restart** (8 s): the workflow history (18 events), every stage, the ERPNext documents and the
    counts are identical.
  - **Manufacture:** MAT-STE-2026-00128 puts **4** FG-RH-800 into the FG warehouse with **1** process loss and
    consumes the 5 units of each material from WIP. **`complete_work_order`:** ERPNext has the Work Order
    Completed, produced 4, process loss 1. All 3 Job Cards submitted and Completed. Further steps refused.
  - **Counts:** generated 31 = 11 machine + 20 workflow events.
  - **Shortage on the second Work Order:** a Material Issue leaves RM-SHAFT-L at 9 of 10 needed; the check
    reports it, the transfer is refused, and `workflow_run` stops "blocked: material shortage". After a
    Material Receipt the check passes and the transfer is made.
  - **Stop** with op 1 of the second Work Order running: Job Card PO-JOB00375 is paused (On Hold, no open log)
    and listed in `closed_at_stop`. Steps are refused after COMPLETED; the 27 workflow events stay readable.
  - **Reset** (37 s, baseline `facb8cf3…` verified): workflow events 27 → 0, `[SIMULATION]` Stock Entries
    5 → 0, Downtime Entries 1 → 0, Job Card time logs of the two Work Orders 13 → 0, sessions 1 → 0.
  - **Live site check** clean: 0 DocTypes and tables (`tabSimulation Session%` / `Machine%` / `Workflow%`),
    0 MES Machine Issues, **0 Stock Entries and 0 Downtime Entries tagged `[SIMULATION]`**, no Module Def,
    role or installed-app rows, and no app code in `comp_demo-bench-1`.
- **Regressions on the new code:** `machine-test` **38 of 38** in 65 s
  (`phase4-machine-test-20261203-104114.json`) and `live-test` **33 of 33** in 83 s
  (`phase3-live-test-20261203-104237.json`). Both end with a reset that verified `facb8cf3…`. The sim was left
  at that baseline: environment IDLE, 0 sessions, stack up.

### What Phase 6 needs
- **Drive the steps from time:** call `workflow.step()` (or the API) with quantities derived from each
  operation's `time_in_mins` (in the plan) and the session clock. Pass `cycle` (or `event_id`) so a retried
  tick is a duplicate, never a second cycle. `wr.next_step(facts)` gives the next valid step;
  `wr.remaining`, `wr.input_qty` give what is left.
- **Machine stops** go through `workflow.machine_action` (or `machine.transition(source="ENGINE")`); the hook
  keeps the Job Card in step and the Downtime Entry is written on recovery. A step must not run while its
  machine is not RUNNING (`produce` and `complete_operation` check this).
- **Sim time vs real time:** Job Card time logs and Downtime Entries are in sim time; Stock Entries post at
  real time. A later session whose sim time overlaps an earlier session's time logs on the same workstation
  or employee, **without a reset in between**, can hit ERPNext's overlap check. Start each session after a
  reset, or with a `sim_start_time` after the previous session's end.
- **Parallel Work Orders:** one running Job Card per machine (`production_state.workflow.active`); operators
  are chosen so ERPNext does not see them busy. Phase 6 should keep to that, or add capacity handling for
  machines with capacity > 1 (P1-OVN-01 has 20).
- **Phase 7 (shortages):** `check_materials` reports item, warehouse, needed and available; the transfer is
  refused while short. Starving a running machine (`starve` / `material_available`) already pauses and resumes
  its Job Card.
- **Not covered yet:** batch or serial items (the test Work Orders use none; ERPNext's own Stock Entry code
  would ask for bundles), transfer against Job Card (implemented, not exercised live; no such Work Order on
  the site), corrective Job Cards and semi-finished goods tracking (refused at load).
- **Follow-up for the owner (live site, not touched):** the live site's 9 Stock Entry Types all have
  `is_standard = 0` (read-only SELECT, 2026-12-03). ERPNext's server-side `make_stock_entry` then leaves
  `stock_entry_type` empty, so any server-side path that inserts its result without the desk form filling the
  type fails on the mandatory field. Worth checking on live; the usual fix is to mark the 9 standard types
  `is_standard = 1` there.

## Phase 6: MES integration foundation (2026-12-03), done

**Numbering note.** This phase follows the scheduled roadmap ("ERPSIM – Revised Development Roadmap", Phase 6 = MES integration foundation). The brief's own Phase 6 is the realistic production generator, which is **still open**. Phase 6 here did not build the production generator. Decide the next brief phase before reusing the Phase 7 prompt's numbering.

**Result:** Appsmith has one stable, read-only MES surface on the sim (`environment`, `list_sessions`, `events`, `dashboard`). Input is validated and refused, never silently corrected. The existing Phase 3-5 write methods are unchanged. Live test 27/27, Phase 4 machine test 38/38, Phase 5 workflow test 55/55. Unit tests 97/97. Nothing in `comp_demo` was touched and nothing is committed.

### What was built
- `sim/apps/erpsim_session/erpsim_session/mes_view.py`: pure helpers, no Frappe. Limit and cursor validation, status filter, merge of machine and workflow events into one feed, per-table cursors.
- `sim/apps/erpsim_session/erpsim_session/mes.py`: the Frappe side of the four read methods. Input is checked before any session lookup.
- `api.py`: four whitelisted GET methods, each running `authorize()`.
- `sim/simsession.py`: `environment`, `sessions`, `events`, `dashboard` CLI commands and the `mes-test` live test.
- `tests/test_mes_view.py`: validators, feed ordering, ties, and a randomised paging test (no skipped or repeated events).
- `docs/SIMULATOR-API.md`: full API reference, error table, idempotency rules, examples, known limitations.

### Behaviour verified
- `environment` shows mode SIMULATION, `simulation_environment: 1`, the lock holder and `api_version phase-6`.
- `list_sessions` refuses unknown statuses, limit 0, limit 201 and non-integers.
- `events` refuses a negative cursor (checked before the session lookup) and an unknown session. A cursor read returns nothing new when nothing happened, and exactly the new event after one transition.
- `dashboard` agrees with the session, machines and event counts. Its `revision` equals `generated_event_count`. It shows PAUSED with the clock frozen.
- Machine moves are refused while PAUSED. A repeated `event_id` returns `duplicate: true` and changes nothing.

### Files
- Created: `mes_view.py`, `mes.py`, `tests/test_mes_view.py`, `docs/SIMULATOR-API.md`.
- Modified: `api.py`, `simsession.py`, `docs/SIMULATOR-PROGRESS.md`.
- Removed: none. The leftover "Test Run" session (`SIM-20261203-110834-77F1B6`, RUNNING) was cleared by `reset --stop-active`, which is the designed disposable path.

### Operational notes
- Image rebuilt as `erpsim-bench:v16` (app layer only). No DocType changed, so no new baseline. Reset fingerprints verified on every reset.
- Reset to an idle sim took 39 s (volume method). `mes-test` took 53 s and `machine-test` / `workflow-test` 67 s / 93 s, each ending in a reset.

### Known limitations (carried into Phase 7)
- **Reset is requested through the API but carried out on the host** (`python sim/simsession.py reset`). The MES cannot run it itself. Phase 7 needs a host-side runner, or a documented host step.
- The clock is wall-clock anchored with no background loop, so production does not progress by itself (brief Phase 11). Production is still driven by workflow steps.
- The time-driven production generator (brief Phase 6) is still open.
- No OEE numbers in the API: `machine_oee_events` supplies the inputs. The calculation is Phase 9.
- One shared API user, so writes are attributed to it. No rate limit. Acceptable for a localhost sim, not for shared use.
- The path from the Appsmith container (`host.docker.internal:8010`) is not yet tested. Everything was tested from the host.

### Handover
See the START PHASE 7 prompt in the final message.

## Phase 7: MES Simulator Control Centre (2026-12-03), done (scheduled-roadmap numbering)

**Result:** the AppSmith MES has a **Simulation Centre** page that creates, starts, pauses, resumes, stops and
resets simulation sessions and changes their speed, with no CLI in normal use. It shows the current session
(status, simulation time, elapsed time, speed, events, Work Orders), the machines, production per Work Order,
the latest events and the session history. Every control is one real call to `erpsim_session.api.*`. The page
was driven end to end against the real sim in Chromium (15/15). Live ERPNext was not touched. Nothing is committed.

### What was built
- **Backend:** `session.set_speed` + `api.set_speed(session, time_speed)`. Allowed in IDLE, RUNNING and PAUSED,
  validated 0.01–3600. The clock is folded at the old speed first, so the simulated time already elapsed is kept.
- **Reset runner:** `python sim/simsession.py reset-watch` is a host process. It polls the sim every 5 s, and for
  a session in RESETTING (requested by the page) it runs the existing guarded reset. The MES never runs Docker.
  Any failure is logged to the session journal and retried. It does not kill the runner.
- **AppSmith page:**
  - `appsmith/tools/simulation_centre.js` and `.css` hold the widget.
  - `appsmith/tools/add_simulation_centre.py` (idempotent) adds the page `Simulation Centre`, the datasource
    `ErpSim` (`http://host.docker.internal:8010`, Authorization placeholder) and the query `ErpSim` to
    `appsmith/app/MES_TEST.json`.
  - The widget reuses the shared MES bridge copied from the Plant Dashboard widget.
  - Its onCall allows only `/api/method/erpsim_session.api.[a-z_]+`, so it cannot reach the live MES methods.
  - Reset needs two clicks (confirm). The page polls every 3 s. When the shown session disappears (after a
    reset), it returns to the empty state. Errors show the sim's own message.
- **Tests:**
  - `simsession.py control-test`: each control against the sim, refusals included. It ends with a reset
    requested through the API and performed by the runner code.
  - `appsmith/tools/sim_page_check.js`: renders the exported widget in Chromium. Its bridge does what
    AppSmith's ErpSim query does, so the clicks drive the real sim.
- **Docs:** `docs/SIMULATOR-API.md` (set_speed, reset runner) and `appsmith/README.md` (Simulation Centre section).

### Incident during testing and the fix (`sim/erpsim.py copy_volume`)
- One reset failed mid-wipe. `rm -rf` deleted every file in the sim DB volume but stopped on the emptied
  `_erpsim_sim` directory (Docker Desktop volume filesystem). It also deleted the `SIMULATION_ENVIRONMENT`
  sentinel, so the guarded reset then refused the volume and the sim stayed down. The old runner only caught
  SystemExit, so the CalledProcessError killed it.
- **Recovery (owner-approved):**
  1. Confirmed `erpsim_db_data` carries `com.docker.compose.project=erpsim` and `erpsim.role=working`, with no
     container using it.
  2. Wrote the sentinel back.
  3. Ran `erpsim.py reset`. The fingerprint matched the baseline `facb8cf3…`.
- **Hardening:**
  - The wipe now keeps the sentinel until the copy brings the baseline's own one.
  - It retries `rm` up to 5 times, refuses to copy over an incomplete wipe (exit 3), and refuses a baseline
    without a sentinel (exit 4).
  - A failure now raises SystemExit with Docker's stderr. The reset path then marks the session ERROR.
  - Tested on throwaway volumes: normal path, plus a forced failure (a busy mountpoint) that leaves the sentinel
    and stops with "wipe incomplete".
  - Every later reset (3) passed through the new code.
- The runner now also catches any exception.

### Tests
- Unit: 97/97.
- `control-test`: 18/18 (run 4). Runs 1–3 failed one step whose check was wrong (see below).
- `sim_page_check.js`: 15/15 (run 3). Run 1 had two harness bugs; run 2 was stopped by the reset incident.
- `mes-test` (Phase 6 regression): 27/27 after Phase 7. The sim ended IDLE with 0 sessions.
- **The control-test speed check:** a status read after the change, and even `set_speed`'s own reply (built
  ~30 ms after the fold), already include time at the new speed. That is 18–35 s at 600×. The final check
  bounds by 600 × call time, about 31 s. A missing fold would add (600−60) × ≥3 s ≈ 1,620 s.

### Files
- Created: `appsmith/tools/simulation_centre.js`, `simulation_centre.css`, `add_simulation_centre.py`,
  `sim_page_check.js`.
- Modified: `appsmith/app/MES_TEST.json` (one page, one datasource, one action added; no existing page
  changed), `appsmith/README.md`, `sim/erpsim.py` (`copy_volume`), `sim/simsession.py`, `session.py`, `api.py`,
  `docs/SIMULATOR-API.md`.
- Removed: none.

### Known limitations (carried into Phase 8)
- **Not yet run inside the real AppSmith.** The export has not been imported into the MES AppSmith on :8081.
  The page was verified in Chromium with a bridge equivalent to the ErpSim query. To use it:
  1. Import the export, or run the start script.
  2. Set Datasources → ErpSim → Authorization to `token KEY:SECRET` from `secrets/sim-api.env`.
  3. Check that `host.docker.internal:8010` passes AppSmith's restricted-host filter (the IPv4 pin in
     `appsmith/docker-compose.yml` should cover it).
- **The reset runner is a foreground process,** not a service. If it is not running, a reset stays RESETTING and
  the page says so.
- **Scenario selection has one option (Baseline).** Real scenarios are Phase 15.
- Production is still driven only by workflow steps. The clock advances, but nothing is produced by time alone
  (time-driven production is Phase 10 of the scheduled roadmap, brief Phase 6).
- Speed changes are not written to the session's lifecycle log (no DocType change, so no new baseline).
- `appsmith/tools/check_pages.js` (the mocked smoke test for all pages) was not run. It needs the full
  `playwright` package, which is not installed here. `sim_page_check.js` covered the new page.

## Phase 8: Live factory monitoring (2026-12-03), done (scheduled-roadmap numbering)

**Result:** the simulator has a live monitor and a basic control UI, the **sim console**, served by the sim site at
http://localhost:8010/sim-console. It shows every machine state, the running / idle / down / held time per machine,
good and rejected quantities reconciled with ERPNext, Work Order and operation progress, material shortages,
breakdowns with repair progress, and the event feed, refreshed from the event cursors without a page reload. Changes
made from the console reach the backend and changes made by the simulator engine reach the console. Live ERPNext was
not touched and nothing is committed.

### Owner decisions (2026-12-03)
- **The simulator stays out of the MES.** It is a test tool for the OEE calculator, the halfway step to results; the
  main focus is OEE and the suggestions it can bring. A basic UI with buttons for the main functions is enough.
- **Not in any deployable app, no permanent simulation banner, not deployed to main** (another branch is fine).
- **Where:** served by the sim itself (recommended option), so it exists only where the simulator is installed.
- Consequences:
  - The Phase 7 Simulation Centre page, its `ErpSim` datasource and query were taken out of
    `appsmith/app/MES_TEST.json`, which is back to the committed version. The Appsmith README section was removed.
  - The Phase 7 files are kept, unused, in `sim/legacy/appsmith/` (with the Phase 7 export copy and a README).
  - The real Appsmith on :8081 was **not** changed (Phase 7 outstanding issue 1 is closed by this decision; no import,
    no sim key in Appsmith).
  - Live MES pages (Plant Dashboard, Shopfloor) are unchanged.

### What was built
- **`erpsim_session.api.monitor(session=None)`** (read-only, `mes.monitor`):
  - machines with time in each of the 9 states, groups (running, idle = IDLE + OFFLINE, down = DOWN + REPAIRING,
    held = SETUP + STARVED + BLOCKED + QUALITY_HOLD), entries per state, current job and open breakdown;
  - breakdown episodes (waiting for repair, repairing, total, repairs, MES Machine Issue, Downtime Entry);
  - Work Orders with progress, good / rejected, finished goods, reconciliation against ERPNext (`quantities_match`,
    `mismatches`) and materials read from ERPNext's Bins now (shortages) plus the last workflow check;
  - `revision`, `cursor` (for `events`), totals and consistency checks.
- **Pure helpers** in `mes_view.py` (no Frappe): `time_in_state`, `breakdown_episodes`, `reconcile`,
  `progress_pct`. Time per state is **derived from the machine event table in sim time**; no second store.
  `API_VERSION` is now `phase-8` (the Phase 6 test accepts both).
- **Sim console** `erpsim_session/www/sim-console.html` + `sim_console.py`:
  - a guest is redirected to the sim login; the page needs System Manager or Simulation Manager and the site guard;
  - calls `erpsim_session.api.*` with the browser session (CSRF token from the page context);
  - session controls, Work Order "Next step" (reject count for produce) / "Run to end", a per-machine state change
    built from `allowed_next`;
  - polls `events` every 2 s, re-reads `monitor` on new events and every 6 s while the clock runs; a failed read greys
    the monitor and shows STALE; a wiped session (after a reset) returns the page to the empty state;
  - no permanent banner (owner).
- **CLI:** `simsession.py monitor [ID]` and the live test `monitor-test`.
- **Browser check:** `sim/tools/console_check.js` drives the console in Chrome against the real sim.

### Tests
- **Unit: 121/121** (97 earlier + 24 new in `tests/test_monitor_view.py`: time per state for every state and group,
  random histories always summing to the elapsed time, clamping and refusals, breakdown episodes incl. failed repairs,
  reconciliation incl. the upstream-loss rule, progress).
- **`monitor-test`: 39/39 in 98 s** (`F:\ERPsessions\erpsim\evidence\phase8-monitor-test-20261203-154253.json`).
  Run 1 had 36/39: my reconciliation rule compared each operation's rejects with its Job Card's process loss, but
  ERPNext's Job Card loss is `for_quantity − completed`, so ops 2 and 3 carry op 1's reject. The rule (and the test's
  own independent check) now use `(for_quantity − input) + rejected`; verified on a completed 3-operation Work Order.
  Covered:
  - all 9 states shown, each followed by the event feed from the cursor returning exactly the new events and
    `revision == generated_event_count`;
  - from the engine: start, breakdown, repair start, repair complete, starve, material available, quality hold and
    release, block and unblock; from MES-style calls: SETUP, IDLE, OFFLINE, IDLE (`machine_transition` MANUAL) and the
    workflow steps;
  - breakdown also in ERPNext (MES Machine Issue Open, Job Card On Hold); closed episode with its Downtime Entry
    (DT-00009, 44.2 min = the episode's 2,652 sim s);
  - time per state equal to the elapsed time and to the engine's own `previous_state_seconds` (worst 0.001 s);
  - PAUSED freezes the clock and the times; a refused change leaves the monitor unchanged;
  - quantities: produce 2 = Job Card completed 2; 1 reject = Job Card loss 1; Work Order run to the end: finished
    goods 4 and loss 1 equal ERPNext's `produced_qty` / `process_loss_qty`, status Completed, 100 %;
  - a Material Issue made in ERPNext shows as a shortage at once (available = the Bin), then MATERIAL_SHORTAGE after
    the check, and MATERIALS_AVAILABLE after a Receipt and a new check;
  - after the reset the monitor shows no session.
- **`console_check.js`: 20/20** (screenshots in `F:\ERPsessions\erpsim\evidence\phase8-console-shots\`). Run 1 had
  19/20: the "no errors" check counted the browser's expected "Failed to load resource" messages (the blocked call,
  the 404 after the reset, the sim restarting); it now counts script errors only (0). Covered: page served and live,
  create / start from the page, "Next step" ×4 to a running operation, simulator breakdown → DOWN → REPAIRING →
  RUNNING shown with the new events **without a reload** (a window marker survives), closed episode listed, a SETUP
  change from the page reaching the backend, produce with 1 reject shown and matching ERPNext, STALE on a failed read
  and recovery, pause, stop, reset (two clicks) performed by `reset-watch --once`, empty page afterwards.
- **Regressions after the change:** `mes-test` 27/27, `control-test` 18/18, `machine-test` 38/38
  (`phase4-machine-test-20261203-155054.json`), `workflow-test` 55/55 (`phase5-workflow-test-20261203-155235.json`,
  includes the read-only live-site check, clean). Each ended with a verified reset; the sim was left IDLE with 0
  sessions.
- **Not run:** `appsmith/tools/check_pages.js` (needs the full `playwright` package; the MES export is back to the
  committed version, so nothing in it changed). `playwright-core` was installed in the session scratchpad for the
  browser check, not in the repo.

### Files
- Created: `erpsim_session/www/sim-console.html`, `www/sim_console.py`, `www/__init__.py`,
  `tests/test_monitor_view.py`, `sim/tools/console_check.js`, `sim/legacy/appsmith/README.md`.
- Moved (unchanged) to `sim/legacy/appsmith/`: `simulation_centre.js`, `simulation_centre.css`,
  `add_simulation_centre.py`, `sim_page_check.js`, plus `MES_TEST.with-simulation-centre.json` and
  `README-section.diff`.
- Modified: `mes_view.py`, `mes.py`, `api.py`, `sim/simsession.py`, `sim/README.md`, `docs/SIMULATOR-API.md`, this log.
- Restored to the committed version: `appsmith/app/MES_TEST.json`, `appsmith/README.md`.
- Image rebuilt (`erpsim-bench:v16`, app layer only). No DocType changed, so no new baseline; every reset verified the
  existing fingerprint.

### Known limitations (carried into Phase 9)
- Nothing moves by itself: production and machine changes happen only through API calls (console buttons, CLI,
  tests). The time-driven generator is still open (scheduled roadmap Phase 10, brief Phase 6). OEE figures from the
  sim will be only as rich as the scenario that is driven by hand or by a script.
- The reset runner is still a foreground process (`reset-watch`); the console says so while a reset waits.
- Speed changes are still not in the session's lifecycle log.
- The console signs in with the sim's Administrator or the sim API user; there is no per-person identity.
- "Repair progress" is elapsed waiting and repair time; the sim has no planned repair duration to show a percentage.
- Reconciliation of a *running* operation after an upstream reject follows the same ERPNext formula but was verified
  live only on completed operations and on a first operation mid-run.


## Phase 9: OEE and production analytics (2026-12-03), done (scheduled-roadmap numbering)

**Result:** the simulator gives real A × P × Q × OEE, computed by the **unchanged** `mes_oee` engine
(`calculate_oee`), per machine and for the plant, with reconciled loss buckets, a loss Pareto and rule-based
analytics and suggestions that cite their figures. It is available as `erpsim_session.api.oee`, on the CLI
(`simsession.py oee`) and as an OEE card in the sim console. A deterministic scenario runner places a whole Work Order
(setup, breakdown, starvation, rejects, planned stops) at exact simulated times; on it the engine matches a hand
calculation to 1e-6 on every machine and the plant. Live ERPNext was not touched, the MES Appsmith app was not
touched, `repos/mes_oee` was not changed, and nothing is committed.

### Owner decisions (2026-12-03)
- **Ideal cycle time:** the same rule as the live mes_oee (`mes_oee.plant.build_config`): an OEE Cycle Standard if
  one exists, else Job Card `time_required` / `for_quantity` (the routing's operation time per unit; equal to the BOM
  operation time on the sim's Work Orders). Nothing invented.
- **Engine in the sim:** import-only. The sim image build copies `repos/mes_oee` unchanged into its own layer
  (`/home/frappe/erpsim-libs/mes_oee` + `.pth`, `SIM_LIBS` in `sim/erpsim.py`, `sim/bench/Dockerfile`). It is not in
  `apps.txt` and not installed on `sim.localhost`: no mes_oee doctypes, no Server Script, no migration, no new
  baseline. Consequence: there are no OEE Cycle Standards on the sim, so cycle times come from the routing (the code
  reads OEE Cycle Standards if the doctype ever exists there).
- **Scenario runner:** built now (`sim/oee_scenario.py`), with `at_sim_seconds` on `workflow_step` /
  `workflow_machine`.
- **Reset of a session the owner had open:** `SIM-20261203-155826-6D1318` ("OEE test run", 0 events) was wiped with
  the owner's permission before the live tests.

### What was built
- **`oee_feed.py`** (pure): workflow `produce` events → one mes_oee UNIT event per unit (good / rejected, item = the
  Work Order's production item, distinct `serial_no` so the engine's duplicate check keeps every unit); Job Card rows
  for `build_config`; `calculate()` runs the engine per machine and adds up stations and plant with
  `mes_oee.plant.summarise` / `plant_summary` (engine modules passed in, so the module never imports mes_oee);
  `buckets()` (all time = planned production + planned downtime; planned production = operating + availability
  losses; operating = ideal + speed loss; ideal = fully productive + quality loss, quality loss = ideal × (1 − Q) so
  the buckets add up to the engine's OEE exactly), each loss in OEE points; `loss_pareto()`; `erp_quantities()` /
  `reconcile_units()` (engine units against ERPNext's Job Cards with the Phase 8 upstream-loss rule).
- **`oee_insights.py`** (pure): top losses with their share of the lost OEE points, loss groups, worst machine,
  MTBF / MTTR from the breakdown episodes, setup share against the allowance (setup episodes from the event table),
  quality by operation and the hotspot, and ordered suggestions (BREAKDOWNS, SETUP, STARVED, BLOCKED, QUALITY_HOLDS,
  UNPLANNED_IDLE, OTHER_STOPS, SPEED, QUALITY, PERFORMANCE_OVER_100, MISSING_IDEAL_CYCLE_TIME, UNKNOWN_STATE). Each
  gives the machine's points, the plant points, a message with the numbers, an action and `figures`. Ranked by plant
  points (see "first-run findings").
- **`oee.py` + `api.oee(session, workstation, setup_allowance_minutes=30, at_sim_seconds, include_segments)`**:
  reads the inputs, runs the calculation, reconciles units with ERPNext (skipped for a window that ends before the
  last produce event), adds the analytics. Refuses an unknown session, a workstation not in the session, a negative
  allowance, a window end outside the simulated time.
- **`at_sim_seconds`** on `workflow_step` and `workflow_machine` (`workflow._event_time` uses the Phase 4 rule
  `machine_state.event_sim_seconds`: not before the previous machine or workflow event, not in the future).
- **Sim console:** an OEE card at the top of the monitor column: plant OEE / A / P / Q against the targets, a row per
  machine (A, P, Q, OEE, planned / run time, good / rejected, ideal cycle time and its source, non-info issues),
  reconciliation tags, worst machine, loss Pareto with bars, suggestions, a setup allowance field with Recalculate.
  Re-read when an event arrives and every 15th poll while the clock runs. Nothing in the MES Appsmith app.
- **Scenario runner `sim/oee_scenario.py`**: `plan()` (pure: steps with exact simulated seconds), `timeline()`,
  `hand_oee()` (own arithmetic, not mes_oee), `execute()` (creates a session at 3600×, slows the clock to 60× then
  0.01× once it is past the scenario end, places every step in the past in order, pauses). CLI:
  `simsession.py oee-scenario [--wo WO]` (leaves the session PAUSED for the console) and `oee [ID] [--ws]
  [--allowance] [--at] [--json]`.
- **Tests:** `tests/test_oee.py` (25), live `simsession.py oee-test`, OEE checks in `sim/tools/console_check.js`.

### Tests
- **Unit tests:** `python -m unittest discover -s sim/apps/erpsim_session/erpsim_session/tests -t sim/apps/erpsim_session`
  → **146/146** (121 before + 25 in `test_oee.py`). First runs were not clean: `_suggestion()` crashed (a keyword
  clash on `points`); four of my hand-computed expectations were wrong (Pareto cum % 23.3 → 29.2, partial-window OEE
  0.4667 → 0.35, a "small loss" fixture that summed to 1.0 point, points summing to 99.999 before rounding to 6
  decimals); ties in the loss sort were order-dependent (reason added as tie-breaker); an event exactly at the window
  end opened a 0 s episode (now cut with a strict `<`). `repos/mes_oee` tests: 35/35, engine unchanged.
- **`oee-test` (live):** first run **30/32**: the two failures were the test expecting `ValidationError` where the
  server correctly answered `WorkflowStepError` for an out-of-order `at_sim_seconds` (test bug, fixed). Reviewing that
  run showed a real flaw: suggestions ranked by points of the machine's own planned time let a machine with little
  planned time outrank a bigger plant loss; suggestions now carry `plant_points` and are ranked by them. Then
  **32/32** twice (16:25, and 16:37 on the final build). Work Order MFG-WO-2026-00205 (FG-RH-800) on P1-FAL-01,
  P1-TST-01, P1-PCK-01: engine = hand calculation to 1e-6 on every machine and the plant (plant A 66.2 %, P 83.6 %,
  Q 84.6 %, OEE 46.8 %), buckets reconcile, units match ERPNext's Job Cards, refusals checked, ends in a reset.
  Evidence: `F:\ERPsessions\erpsim\evidence\phase9-oee-test-20261203-162509.json`, `...-163723.json`.
- **Regressions (live, each ends in a reset):** monitor-test 39/39, mes-test 27/27, control-test 18/18,
  machine-test 38/38, workflow-test 55/55.
- **Console browser check** (`sim/tools/console_check.js`): **25/25** (20 before + 5 OEE checks: plant OEE and A
  equal `api.oee` for the same window, units = units produced, reconciliation tags, Pareto + suggestions, Recalculate
  with another allowance). Shots: `F:\ERPsessions\erpsim\evidence\phase9-console-shots\` (`3b-oee.png`). The first
  pass showed quick-click data giving Performance 1398 % with the tile coloured green; values over 100 % are now amber
  with "over 100 %, not capped: check the ideal cycle time". My first edit of that wrote the page in Windows-1252 and
  the sim served HTTP 500 (0/3); fixed to UTF-8, rebuilt, then 25/25.

### Files
- Created: `erpsim_session/oee.py`, `oee_feed.py`, `oee_insights.py`, `tests/test_oee.py`, `sim/oee_scenario.py`,
  `docs/START-PHASE-10.md`.
- Modified: `erpsim_session/api.py` (oee, at_sim_seconds), `workflow.py` (at_sim_seconds), `www/sim-console.html`
  (OEE card, amber over 100 %), `sim/simsession.py` (oee, oee-scenario, oee-test), `sim/erpsim.py` + `sim/bench/Dockerfile` (SIM_LIBS:
  mes_oee import-only), `sim/tools/console_check.js` (OEE checks), `sim/README.md`, `docs/SIMULATOR-API.md`, this log.
- Not changed: `repos/mes_oee` (its 35 tests still pass), `appsmith/`, live ERPNext.
- Image rebuilt (`erpsim-bench:v16`: app layer + the new mes_oee layer). No DocType changed, no new baseline.

### Known limitations (carried into Phase 10)
- **OEE is only as good as the scenario.** Production still happens only through API calls. Performance from console
  clicks reflects click speed; use `oee-scenario` or `at_sim_seconds` until the time-driven generator (Phase 10).
- **IDLE after a job is an unplanned loss** (`IDLE/job_complete`, Phase 4 DowntimeRules), while IDLE before the first
  job is planned. In the scenario it is the plant's largest single loss (20 min). Whether "finished, nothing queued"
  should count as planned is an owner decision (it changes Availability, not the engine); today a machine with no
  more work should be moved to OFFLINE or IDLE/no_work.
- **Plant quality loss** uses the plant's Quality (all operations' units together, as the live mes_oee plant figure
  does); it is not the sum of the machines' quality losses.
- **Machines that never ran** in a session (e.g. a second Final Assembly station) have no planned time: A/P/Q/OEE
  null, no row in the analytics. They do not affect the plant.
- **Sim-only DowntimeRules:** the Downtime Entries the sim writes on breakdown recovery are not fed to the engine (the
  STATE events already carry the breakdown; feeding both would double the downtime).
- **No working hours / breaks** on the sim: OFFLINE is the "not scheduled" state. If shifts are wanted in the sim,
  they would come from Workstation Working Hours, which the engine already supports.
- **Console clicks give Performance over 100 %** (units in seconds against an 840 s routing time). The engine does
  not cap it; the card shows it amber with the PERFORMANCE_ABOVE_100 issue and a suggestion, and on such data the
  quality-loss points exceed 100 and mean nothing. Use `oee-scenario` for meaningful figures.
- `API_VERSION` stays `phase-8` (the Phase 8 test checks it exactly); `oee` is an addition, nothing changed shape.

### After Phase 9 (2026-12-03, owner follow-up)
- **Performance over 100 %**: explained to the owner. Manual produce clicks make units faster than the routing allows.
  It is not an engine or multi-workstation bug; the engine never caps by design. The fix is moved into Phase 10: the
  generator keeps speed ≤ ideal, and there is an owner question on refusing impossible manual produce.
- **Walkthrough** for the owner: `docs/SIMULATOR-WALKTHROUGH.md`. It covers watching a run, checking the sim ERPNext
  and checking the OEE by hand. It was verified on a fresh `oee-scenario` run (plant OEE 46.8 %, P ≤ 100 % on every
  machine).
- **The MES dashboard on simulated data (owner, 2026-12-03: "that's the main point of this whole thing").** Decided:
  - a second, unchanged MES (AppSmith 8082) installed by the box installer against the sim ERPNext;
  - mes_oee installed on the sim site, reversing Phase 9's import-only;
  - the overview tiles → workstation detail dashboard built in the MES Plant Dashboard;
  - all as **Phase 11**, after the generator.

  Phase 10 is asked to write every stop as an ERPNext Downtime Entry, so the MES sees it. Plan:
  `docs/OEE-DASHBOARD-PLAN.md`. The brief's "Background and Manual Execution" moves to Phase 12.

## Phase 10: Time-driven production generator (2026-12-03 to 04), done (scheduled-roadmap numbering)

**Result:** a session left running now produces OEE data by itself, repeatably. The generator (the brief's "Phase 6 —
Realistic Production Generator") makes units from elapsed running time and the ideal cycle time × a speed factor ≤ 1.
Setups, minor and major breakdowns with repair times, operator delays, material shortages, quality holds and defects
come from seeded, configurable distributions. Every change goes through the existing validated paths with deterministic
event ids. A manual produce faster than the running time allows is now refused, and every stop of a running job is
recorded as an ERPNext Downtime Entry. Live ERPNext was not touched, the MES Appsmith app was not touched,
`repos/mes_oee` was not changed, and nothing is committed.

### Owner decisions (2026-12-03; all the recommended options)
- **How it runs:** the generator lives in the sim app (`generator_start` / `generator_tick` / `generator_stop`), and a
  host loop `python sim/simsession.py generate-watch` ticks the active session every 2 s (like `reset-watch`). No
  scheduler container. `sim/oee_scenario.py` stays unchanged for `oee-test`.
- **Presets** live in code (`generator_rules.PRESETS`): steady, good_day, breakdown_prone, material_starved,
  quality_problem. Optional JSON overrides and the seed are saved on the session (`production_state.generator`) with a
  snapshot of the inputs, so a run can always be repeated from what the session holds.
- **Performance over 100 %:** a manual produce that needs more running time than the machine has had in the operation
  (at the ideal cycle time, tolerance 2 % + 2 s) is refused with a clear message. `allow_over_speed=1` is an explicit
  override for tests and the console's "Run to end". The engine stays uncapped.
- **IDLE after a job:** the generator moves a machine that has no more work in the session to IDLE/no_work (planned).
  `IDLE/job_complete` stays unplanned; no rule or engine change.
- **Downtime Entries for every stop** (decided after the owner's Phase 11 decisions, relayed by the Phase 9 session):
  written by the machine engine for every source (console, CLI, tests, generator), one per stop segment when it ends,
  stop reason mapped to ERPNext's 7 options. SETUP → "Excessive machine set up time", QUALITY_HOLD → "On-machine press
  checks", IDLE/operator_unavailable or operator_break → "Machine operator errors", STARVED and BLOCKED → "Other" (the
  cause in the remarks). Breakdowns unchanged. No entry for IDLE before the first job, no_work, job_complete, or OFFLINE.
- **Wipe of the owner's open session** `SIM-20261203-170554-668B16` ("OEE test run", 1 event) before the rebuild:
  allowed by the owner.
- **Autonomous follow-through:** on 2026-12-04 the owner asked for the following phases to run without them; open
  decisions in later phases take the recommended option and are recorded as taken on the owner's behalf.

### What was built
- **`generator_rules.py`** (pure): parameters (speed factor 0.05..1, units per produce, defect rate, setup probability /
  duration / cause, per stop kind a rate per running hour and durations as fixed, uniform, triangular or exponential
  minutes), presets, validation. `plan(inputs, seed, params)` is a discrete-event plan of the whole session:
  - Work Orders' operations in sequence (equal sequences in parallel), the input of an operation = the good units
    before it, one job per machine.
  - The workstation is picked with the workflow engine's own `pick_workstation` at the simulated start time.
  - A unit k is made when the operation's running time reaches k × ideal / speed, rounded to whole seconds.
  - Stops arrive during running time with exponential gaps, and the clock of the operation stops while stopped.
  - One `random.Random` per operation (and per stop kind) seeded with seed | Work Order | row, so the plan does not
    depend on tick timing.
  - IDLE/no_work for a machine's last job. `plan_hash`, `due` (in order, capped per tick), `progress`.
- **`generator.py`:**
  - `snapshot` reads the session's Work Orders, operations, Job Card ideal cycle time and workstation, and candidates.
  - `preview` / `start` (refuses unless the session is RUNNING or PAUSED with no workflow events and every machine
    IDLE; `at_sim_seconds` start) / `stop` / `status` (progress, last tick from redis) / `tick`.
  - `tick` takes a MariaDB GET_LOCK per session, re-plans, checks the plan hash, and applies due steps through
    `workflow.step` / `workflow.machine_action` / `machine.transition` with `at_sim_seconds` and id
    `<SIM>:gen:<key>`. It checks the workflow picked the planned machine. A refusal sets status `error` with the
    step and reason and applies nothing more.
- **Speed guard:** `workflow_rules.running_seconds / units_time_allows / check_speed` (pure) and
  `workflow._speed_guard` (running time of the machine since the operation's start, from the machine event table).
  `allow_over_speed` on `workflow_step` / `workflow_run` (recorded in the event result). `idle_cause` on
  `complete_operation`.
- **Stop Downtime Entries:** `machine_state.stop_reason_for`, `machine.write_stop_entry` (called when a recordable
  segment ends, in the transition's transaction), and the same for open stops in `workflow.close_at_stop`.
- **API:** `generator_presets`, `generator_preview`, `generator_start`, `generator_tick`, `generator_stop`,
  `generator_status`.
- **CLI:** `generate`, `generate-preview`, `generator`, `generate-tick` (single step), `generate-stop`,
  `generate-watch`, `generator-test`. `--allow-over-speed` / `--idle-cause` on `workflow-step` / `workflow-run`.
- **Console:** a Generator card (preset, seed, Start / Stop, progress, next step, planned stops, a warning when no tick
  has come for 15 s). "Run to end" passes `allow_over_speed=1` and says so.
- **Tests:** `tests/test_generator.py` (24). The `workflow-test` and `monitor-test` step helpers pass
  `allow_over_speed=1` (they produce faster than the routing on purpose). `console_check.js` gained a check that a
  too-fast produce from the page is refused with the reason, then speeds the clock up before producing.

### Tests
- **Unit:** 170/170 (146 + 24), all passing on the first run of the new file. mes_oee engine tests 64/64, engine
  unchanged.
- **`generator-test` (live):** first run **35/36**. The one failure was my test expecting `ValidationError` where the
  server correctly answers `WorkflowStepError` for the refused produce (test bug, fixed). After adding the stop
  Downtime Entries: **37/37** (`F:\ERPsessions\erpsim\evidence\phase10-generator-test-20261203-172327.json`).
  Work Order MFG-WO-2026-00205 (FG-RH-800, qty 5, P1-FAL-01 → P1-TST-01 → P1-PCK-01).
  - **Steady run (no losses, speed 0.9):** Performance 0.8999 / 0.9002 / 0.9000 per machine, A = Q = 100 %, plant
    OEE 0.900. Machines end IDLE/no_work. No Downtime Entry. ERPNext: Work Order Completed with 5, transfer and
    Manufacture Stock Entries, every Job Card Completed. Reconciliation passes.
  - **Speed guard:** produce of the whole qty 4 min after the start was refused ("0 more fit now, the next one in
    about 10.0 min") and changed nothing.
  - **Ticks:** two ticks at once — one applied 5 steps, the other answered "another tick is running"; produce events =
    planned (15). A tick on a finished generator applies nothing.
  - **Loss mix** (seed 2 found by `generator_preview`: 3 setups over the allowance, 7 minor and 1 major breakdowns,
    1 operator delay, 2 shortages, 3 quality holds, 3 rejects of 13 units, 66 steps):
    - every loss appears in the OEE buckets (DOWN/minor, DOWN/major, REPAIRING, IDLE/operator_unavailable,
      STARVED, QUALITY_HOLD, SETUP over allowance, speed, quality);
    - units and rejects equal the plan;
    - ERPNext has one Downtime Entry per stop with the mapped reason (setup 3, malfunction 7, unplanned maintenance
      1, operator errors 1, other 2, press checks 3);
    - reconciliation passes.
  - **Repeatability:** the same seed after a reset gave the identical plan hash, 48 identical machine events, 58
    identical workflow events, and identical OEE (plant 0.2022) on every machine, bucket and the plant.
  - Ends with a verified reset.
- **Regressions (live, first run, each ends in a reset):** oee-test 32/32, monitor-test 39/39, mes-test 27/27,
  control-test 18/18, machine-test 38/38, workflow-test 55/55 (2026-12-04 00:26–00:37, evidence in
  `F:\ERPsessions\erpsim\evidence\`).
- **Console browser check:** 26/26 on the first run (25 before + the speed-guard check). Shots:
  `F:\ERPsessions\erpsim\evidence\phase10-console-shots\`.
- The sim was left reset: environment IDLE, 0 sessions.

### Files
- Created: `erpsim_session/generator_rules.py`, `generator.py`, `tests/test_generator.py`, `docs/START-PHASE-11.md`.
- Modified: `erpsim_session/api.py`, `workflow.py`, `workflow_rules.py`, `machine.py`, `machine_state.py`,
  `www/sim-console.html`, `sim/simsession.py`, `sim/tools/console_check.js`, `sim/README.md`,
  `docs/SIMULATOR-API.md`, `docs/SIMULATOR-WALKTHROUGH.md`, this log.
- Not changed: `repos/mes_oee`, `appsmith/`, live ERPNext. No DocType change, no new baseline. The image was rebuilt
  (app layer).

### Known limitations (carried into Phase 11 / 12)
- The host loop `generate-watch` is a foreground process, not a service; the console's Start needs it running.
- The generator starts only from untouched Work Orders with every machine IDLE. A manual change mid-run stops it with
  an error rather than being absorbed. `resume=1` retries.
- STARVED and BLOCKED both read "Other" in ERPNext (7 fixed stop reasons). Finer reasons need sim-only Select options
  (a migration), possible with Phase 11's mes_oee install.
- Downtime Entries mirror the machine stops, but the sim console OEE and a future MES OEE can still differ: planned
  setup up to 30 min, IDLE before the first job / no_work and OFFLINE are sim Downtime Rules; mes_oee on the sim needs
  matching settings (Phase 11).
- Production is still one Job Card per machine at a time (no capacity > 1). Batch / serial items are not covered.

### Background and Manual Execution (brief "Phase 11", now Phase 12): what Phase 10 already covers
Background execution (the host loop, with the plan and every step on the server), pause / resume, stop, reset,
single step (`generate-tick --max 1`), configurable speed, the page can be closed while it runs. Open: a service
instead of a foreground loop, and absorbing manual interventions during a generated run.

## Phase 11: The MES dashboard on simulated data, overview → detail (2026-12-04), done (scheduled-roadmap numbering)

**Result:** the simulator's OEE now shows in the MES. A second, unchanged copy of the MES runs in its own AppSmith on
**http://localhost:8082** against the sim ERPNext, installed by the box installer. `mes_oee` is an installed app on
the sim. The MES Plant Dashboard gained a **Machines** view: one tile per workstation, plus a detail page per
machine. Its figures equal `mes_oee.api.get_oee` for the same day. For a generated run, every difference between the
MES OEE and the sim console OEE is explained below and checked by a live test.

Not touched:
- live ERPNext (8000);
- the live MES box (8081, still up and answering 200 on `/`);
- live mes_oee.

`repos/mes_oee` definitions are unchanged: there is one new read-only endpoint. Nothing is committed. The owner was
away, so every decision below was **taken on the owner's behalf, pending confirmation** (they are also listed in
the shared notes, `phase11-decisions.md`).

### Decisions (taken on the owner's behalf, pending confirmation)
- **Tiles and colours:** the ring defaults to OEE, with an A / P / Q selector. Ring colours:
  - green at or above the target;
  - orange within 15 points below it;
  - red below that;
  - amber "check data" when any of A / P / Q is over 100 % (never green);
  - grey when there is no figure.

  Charts are per hour for a one-day window and per day for longer windows.
- **Read-only endpoint in repos/mes_oee:** `mes_oee.api.get_oee_board` (mes_oee 0.2.0), with a bridge Server Script
  `mes_oee_board` created by the app's install / migrate hook. It returns exactly `get_oee`'s figures plus the following:
  - per-hour series: one unchanged `calculate_oee` run per clock hour of the shift;
  - per-day series, taken from `compute_oee`'s own day results;
  - the current state, from the latest Job Card time log and Downtime Entry.

  There is no new formula; `get_oee` / `get_workstation_oee` are unchanged.
- **Next to, not instead of:** the Machines view is opened from a button in the Plant Dashboard header. The current
  plant view stays the default, and nothing was removed. Deep links: `?view=machines&range=today|yesterday|7d&ws=..`.
- **mes_oee settings mirror the sim where ERPNext allows:** OEE Downtime Rule "Excessive machine set up time",
  planned, max 30 min (the sim's setup allowance). `simsession.py install` adds it, and it is in the baseline.
- **Sim MES layout:**
  - its own compose file `sim/mes/docker-compose.yml`: project `erpsim-mes`, AppSmith on 8082, volumes
    `erpsim_mes_appsmith_stacks` / `erpsim_mes_setup_state`, same AppSmith digest as the box;
  - driven only by new guarded `sim/erpsim.py mes-*` commands, which refuse 8000 / 8081 and non-`erpsim_mes_*` volumes;
  - the repo-root compose is not used, because its setup service reads the live `.env`.
- **Keys and users:**
  - The installer uses an API key of the sim Administrator.
  - The MES's daily key belongs to a sim-only user, `mes-box-api@erpsim.local` (created by mesbox).
  - The AppSmith admin is `sim.supervisor@example.com`, a sim-only ERPNext Manufacturing Manager. AppSmith rejects
    `.test` addresses, so sup1@local.test could not be used.
  - All secrets are in `F:\ERPsessions\erpsim\mesbox\mesbox-sim.env`, outside git.
- **The baseline contains the MES install**, so a reset keeps the sim MES working without re-running the installer.
- **Live MES not re-imported** (hard rule): left for the owner (see "For the owner").

### What was built
- **repos/mes_oee:**
  - `board.py` (pure): `hour_buckets`, `current_state`, `compute_board`.
  - `api.get_oee_board`, plus `_job_cards`, which reads the current job's Job Card.
  - `install.py` creates both bridges (`mes_oee_dashboard`, `mes_oee_board`).
  - `server_scripts/mes_oee_board.py`, version 0.2.0, `tests/test_board.py` (9).
- **Sim image and site:**
  - `SIM_APPS` now includes `mes_oee`, copied from `repos/mes_oee` without its tests. The import-only `SIM_LIBS` /
    `.pth` path is removed, and `api.oee` still imports the same engine.
  - `FP_TABLES` += OEE Downtime Rule, Server Script.
  - `erpsim_session/mes_oee_setup.py`: `ensure_rules`, `ensure_mes_admin`, `admin_api_key`, all behind the
    simulation-site guard.
- **sim/erpsim.py:** `mes-init`, `mes-up`, `mes-check`, `mes-setup`, `mes-verify`, `mes-status`, `mes-down`, with
  `guard_mes_env` / `guard_mes_config` checks on the resolved compose config. `mes-verify` checks:
  - the datasource is on 8010;
  - the export has no 8000;
  - the API user key works;
  - live 8081 answers (read-only GET `/`).
- **MES app (appsmith/):**
  - `plant_dashboard.js` / `.css` gained the Machines view and the detail page;
  - `update_plant_dashboard.py` spliced them into `MES_TEST.json` (only the Plant Dashboard page changed).
  - `check_pages.js` gained machines / old-engine / detail modes (it falls back to playwright-core + Chrome).
  - The detail page shows:
    - concentric A / P / Q rings around the OEE, with the target;
    - good quantity and scrap per hour;
    - downtime by reason (horizontal bars);
    - Availability, Performance and OEE per hour with target lines;
    - "Data checks and issues": mes_oee's issues, the largest loss and over-100 % notes. mes_oee has no suggestions
      engine, so there are no suggestions.
  - When a site's mes_oee has no `mes_oee_board` yet (live today), the page says so, and the plant view still works.
- **Tests and tools:**
  - `python sim/simsession.py mes-oee-test [--wo] [--no-browser]`;
  - `sim/tools/mes_dashboard_check.js` (the Machines view on 8082 in Chrome).

### Build, install and new baseline
- The previous image was tagged `erpsim-bench:v16-pre-phase11`. The previous baseline files are kept in
  `F:\ERPsessions\erpsim\baseline-pre-phase11` (digest facb8cf3…).
- Build, `up`, then `install --migrate` (mes_oee installed, bridges created, setup rule added; rc 0). Then
  `mes-init`, `mes-up`, `mes-check` and `mes-setup`:
  - 23 MES Server Scripts updated;
  - API user created;
  - app imported into 8082;
  - datasource `http://host.docker.internal:8010`;
  - 0 mentions of 8000 in the export, 48 of 8010.
- **New baseline (0 sessions):** fingerprint digest
  `0ef1ff32b4b46fda41557075fdce45d575b729912d0319b5b6cf81dd8720f43d` (2026-12-04 01:15). The fingerprint before the
  install matched the old baseline, apart from the two new FP tables. Logs: `F:\ERPsessions\erpsim\*-phase11*.log`.
- mesbox setup rewrote the API_USERS prelude of the 23 sim MES scripts to the new sim API user. The Phase 6 user
  `appsmith-mes-sim` is no longer in that list. mes-test was re-run for this (see Tests).

### MES OEE vs the sim console OEE: every difference explained
Run: generator preset breakdown_prone, seed 3, Work Order MFG-WO-2026-00205 (FG-RH-800, qty 5,
P1-FAL-01 → P1-TST-01 → P1-PCK-01), simulated 2026-12-03 08:00–11:42 (the last workday; the MES uses `as_of = now`,
so a past day is compared).

| Figure | P1-FAL-01 MES / sim | P1-TST-01 MES / sim | P1-PCK-01 MES / sim |
|---|---|---|---|
| Running time (s) | 4942 / 4942 | 1129 / 1129 | 847 / 847 |
| Good / total units | 4 / 5 · 4 / 5 | 4 / 5 · 4 / 4 | 4 / 5 · 4 / 4 |
| Unplanned stops (s) | breakdown 1540, setup over allowance 201 (equal) | none (equal) | breakdown 378 (equal) |
| Planned setup (s) | 1800 / 1800 | 1537 / 1537 | 952 / 952 |
| Performance | 0.850 / 0.850 | 1.063 / 0.850 | 1.063 / 0.850 |
| Quality | 0.800 / 0.800 | 0.800 / 1.000 | 0.800 / 1.000 |
| Availability | 0.183 / 0.739 | 0.041 / 1.000 | 0.030 / 0.691 |
| OEE | 0.124 / 0.503 | 0.035 / 0.850 | 0.026 / 0.588 |

1. **Running time, stops and planned setup are equal on every machine.** Job Card time logs equal the sim's RUNNING
   time, and the Downtime Entries equal the sim's stops by group. The 30-min OEE Downtime Rule equals the sim's setup
   allowance.
2. **Availability: different time base, fully explained.** mes_oee plans the whole shift from the workstation's
   working hours (08–12 and 13–17 = 8 h). It treats time with no Job Card running as an unplanned loss ("No job card
   running"). The sim plans only its session window and treats idle before the first job / IDLE/no_work as planned.
   On every machine, the test checks that MES "No job card running" = (shift − session window) + sim planned idle +
   sim unplanned idle. For example, P1-FAL-01: 20317 s = (28800 − 13328) + 4845 + 0. This is the definitions working
   as designed, not an error. A full-shift run would close the gap.
3. **Downstream units (P1-TST-01, P1-PCK-01): an ERPNext data effect, for the owner.** ERPNext sets every Job Card's
   `for_quantity` to the Work Order qty, and the process loss of a downstream Job Card includes the unit scrapped
   upstream. So mes_oee counts 5 units on machines that only made 4:
   - P = sim P × 5 / 4 (1.063, shown amber "check data", never capped);
   - Q = good / WO qty (0.8).

   The test checks exactly this relation. The same applies to live ERPNext. Changing it is a mes_oee definition
   change (count total units per operation from the previous operation's good qty), so it is left to the owner.
4. **Plant line.** The page's plant figure covers all 13 plant-floor workstations (most idle all day), so it is far
   lower than the 3 machines of the run. The test checks it against `get_oee` over the same 13.

### Tests
- **mes_oee engine:** 73/73 (64 + 9 board tests), passing on the first run.
- **Sim unit tests:** 170/170.
- **AppSmith page smoke test** (`check_pages.js`): 14/14. The first run of the new machines mode failed because of my
  sample's expectations (OEE not over 100 %, no third station). I fixed the sample. I also changed the tile so that an
  OEE built on any figure over 100 % also shows amber "check data".
- **Browser dry run** of `mes_dashboard_check.js` on a dry-run session: first 14/16. Two test bugs:
  - the plant line was compared with 3 machines instead of the 13 the page uses;
  - the detail headings are CSS-uppercased.

  After fixing both: 16/16.
- **`mes-oee-test` (acceptance):**
  - Run 1: 22 passed, 1 failed. The harness aborted reading node's UTF-8 output as cp1252. Every figure check had
    passed, and the browser check run by hand on that run's data passed 16/16.
  - Run 2: 22 passed, 1 failed. The harness printed "◆" to a cp1252 console.
  - Both were test-harness bugs, fixed. **Run 3: 25/25**
    (`F:\ERPsessions\erpsim\evidence\phase11-mes-oee-test-20261204-013920.json`). It includes:
    - the browser check (16/16; shots in `evidence\phase11-mes-shots\`);
    - a reset afterwards;
    - after the reset: sim idle, `mes-verify` OK, `mes_oee_board` and `mes_work_orders` answer.
  - Each aborted run left its session paused. I reset each one by hand before the next run (one reset at a time).
- **Live 8081:** the container is still up (healthy, started before this phase) and `/` answers 200. Its datasource
  was not opened, to avoid using live credentials. Nothing in this phase wrote to it.
- **Regressions (live, each ends in a reset):** all passing on the first run (2026-12-04 01:39–01:53, evidence in
  `F:\ERPsessions\erpsim\evidence\`): generator-test 37/37, oee-test 32/32, monitor-test 39/39, mes-test 27/27 (unaffected by
  the API_USERS change to the MES scripts),
  control-test 18/18, machine-test 38/38, workflow-test 55/55. Console browser check `console_check.js`: 26/26
  (shots `evidence\phase11-console-shots\`). AppSmith page smoke test re-run on the final export: 14/14.
- The sim was left reset: environment IDLE, 0 sessions. The sim MES on 8082 stays up.

### Files
- Created:
  - `repos/mes_oee/mes_oee/board.py`, `server_scripts/mes_oee_board.py`, `tests/test_board.py`;
  - `sim/mes/docker-compose.yml`, `sim/tools/mes_dashboard_check.js`;
  - `sim/apps/erpsim_session/erpsim_session/mes_oee_setup.py`;
  - `docs/START-PHASE-12.md`.
- Modified:
  - `repos/mes_oee/mes_oee/api.py`, `install.py`, `__init__.py`, `tests/test_api.py`;
  - `sim/erpsim.py`, `sim/simsession.py`, `sim/bench/Dockerfile`;
  - `appsmith/tools/plant_dashboard.js`, `plant_dashboard_oee.css`, `check_pages.js`, `appsmith/app/MES_TEST.json`;
  - `sim/README.md`, `docs/SIMULATOR-API.md`, `docs/SIMULATOR-WALKTHROUGH.md`, this log.
- Outside git: `F:\ERPsessions\erpsim\mesbox\mesbox-sim.env` (sim secrets), the new baseline, evidence and logs.

### For the owner (pending)
- Confirm or change the decisions above.
- **Downstream units (difference 3):** keep as is (amber flag), or change mes_oee to count total units per operation
  from the upstream good qty. Live is affected too.
- **Live rollout, not done (hard rule):**
  - re-run the live box setup to import the new Plant Dashboard into 8081;
  - install / migrate mes_oee 0.2.0 on live ERPNext for `get_oee_board` and the `mes_oee_board` bridge.

  Until then, the live page shows the plant view and a clear message in the Machines view.

### Known limitations (carried into Phase 12)
- The sim writes a Downtime Entry when a stop **ends**, so the MES shows a stopped machine as idle until then.
- A planned allowance applies per occurrence inside each hour of the hourly series, so hours can add up to slightly
  more planned time than the day. The day figure is the reference.
- Running during the lunch break counts as break (mes_oee working hours).
- "Today" / "Yesterday" in the Machines view follow the browser's date.
- The generator loop is still a foreground host process. A manual intervention during a generated run stops the
  generator (Phase 12).
- STARVED and BLOCKED still map to ERPNext "Other".

## Phase 12: Background runner, absorbed interventions, safety and data integrity (2026-12-04), done (scheduled-roadmap numbering)

**Result:**
- **Production no longer needs a terminal.** A sim-only runner service in the erpsim Compose project ticks the active
  session's generator every 2 s. It carried a run to the end through a sim bench restart and a killed runner process,
  never applying a step twice.
- **Manual interventions during a generated run are absorbed**, not fatal. A person's breakdown, defect, paused
  workstation, material shortage or hand-completed operation makes the generator re-plan the rest of the run from the
  current state, and each shows in the OEE as its own loss.
- **Stops open their ERPNext Downtime Entry when they start**, so the MES on 8082 shows a stopped machine as
  stopped, with the reason.
- **The brief's ten safety items** each have a live test (31 checks, all passing). The audit found one item for the
  owner (the MES API token in the AppSmith datasource header, below).

Not touched:
- live ERPNext (8000): only read-only checks;
- the live MES box (8081): GET `/` only;
- live mes_oee.

`repos/mes_oee` is unchanged in this phase. No DocType change, so no new baseline. Nothing is committed. The owner
was away: every decision below was **taken on the owner's behalf, pending confirmation**. They are also listed in the
shared notes, `phase12-decisions.md`.

### Decisions (taken on the owner's behalf, pending confirmation)
1. **Runner: a sim-only container in the erpsim project** (the prompt's recommended option).
   - Compose service `runner`, container `erpsim-runner-1`.
   - Same image `erpsim-bench:v16`, with the sites and logs volumes.
   - No Docker socket, no published port, `restart: unless-stopped`.
   - Healthcheck: the age of an alive file the loop touches.
   - It runs `python -m erpsim_session.runner --site sim.localhost`: init, connect, tick, commit and destroy on every
     pass, talking to the sim DB and redis directly. So it needs no API key, and its ticks run as the sim
     Administrator.
   - Before connecting it refuses any site that is not the simulation site (the bench start script's checks: site
     name, DB name, sentinel file, `simulation_environment` flag). Every tick also passes through guard.py.
   - It writes a heartbeat (redis, 10 min expiry) that the console and `generator_status` / `runner_status` show.
   - Resets stay on the host (`simsession.py reset-watch`), because they need Docker. No Windows scheduled task was
     created.
   - Rejected alternative: a Frappe scheduler job. Its 1-minute granularity is too coarse, and a looping worker job
     would tie up a worker.
2. **Interventions: absorb and re-plan** (recommended).
   - A tick first looks for machine / workflow events since the last tick whose event id does not start with
     `<SIM>:gen:` (watermarks on each table's `seq`).
   - If there are any, it builds the current state and re-plans the rest of the run from it as a new **epoch**:
     - Work Order and operation progress, good / rejected units;
     - running time so far, from the machine history since the operation started;
     - machine states;
     - the rest of any stop the generator itself started.

     Step keys get the prefix `e<n>:`, and the rng is seeded per epoch, so a re-plan is still deterministic.
   - An operation whose machine a person stopped is **held** ("waiting"). The generator never ends a stop it did not
     start; the person's own RUNNING event is absorbed in turn, and the operation continues.
   - Runs with no intervention never re-plan: the same seed gives the same events and OEE as in Phase 10, checked
     again by service-test and generator-test.
3. **Downtime Entry at stop start: yes** (recommended).
   - mes_oee reads an empty `to_time` as "until as_of" (`coalesce(to_time, as_of)`), and its board reports the
     machine "stopped" with the entry's reason.
   - ERPNext marks `to_time` mandatory. So the entry is inserted through ERPNext's validation with
     `to_time = from_time`, and `to_time` is then cleared by SQL (remarks: "open: opened by event …").
   - When the stop ends, the same entry is completed with `doc.save()`, so it is validated again. A stop that ends at
     the second it started has its open entry deleted (no entry, as before).
   - mes_oee itself is not changed.
4. **Absorbed interventions are recorded in the generator record**, not as a new event type.
   - Stored in `production_state.generator.absorbed`: event id, kind, what, workstation, work order, source,
     by_user, recorded_at, simulated second and epoch; the last 200 are kept.
   - Shown in the console ("Absorbed manual events") and in `generator_status`.
   - The intervention itself is already a session event with source and user. A new event type would need a DocType
     Select change, a migration and a new baseline.
5. **Host-ticked tests stop the runner for their run.** generator-test and mes-oee-test tick the generator
   themselves, with exact tick control. They now stop the runner, keep it stopped across their resets, and start it
   again afterwards.
6. **No new baseline** (no DocType change). The image was rebuilt twice; the previous image is tagged
   `erpsim-bench:v16-pre-phase12`. The baseline digest stays `0ef1ff32b4b4…`, matched by every reset in this phase.
7. **A manual produce during a generated run still meets the speed guard.** The absorb test's "operation completed
   by hand" passes `allow_over_speed=1` (recorded on the event), so its Performance is over 100 % and shown as
   recorded, never capped.

### What was built
- **`generator_rules.py`** (pure):
  - `_operation(…, epoch, resume)` resumes an operation that is already running: no START, no setup, units after the
    running time already done;
  - `carry_steps` keeps the rest of a stop the generator started, with its old keys;
  - `replan(state, seed, params)` returns plan()'s shape plus `held` and `epoch`. It refuses epoch < 1, or a state
    where every unit is rejected.
- **`generator.py`:**
  - epoch-aware `_plan`;
  - `_foreign`, `_build_state` and `_absorb` (re-plan, record, set ERROR only when a re-plan cannot be made);
  - a refused step is re-checked for foreign events and absorbed;
  - `runner_heartbeat()`;
  - `status()` adds runner, epoch, replans, current_plan_hash, current_end, waiting and absorbed.
- **`runner.py`** (new): the loop, `site_problems`, `tick_active`, quiet summaries, the heartbeat, exit 1 after 30
  failed ticks in a row (Docker restarts it), clean exit on SIGTERM.
- **`machine.py`:** `open_stop_entry`, `find_open_entry` and `_complete_entry`. `write_downtime_entry` /
  `write_stop_entry` complete the open entry; `_transition` opens one on entering a stop.
- **`api.py`:** `runner_status()`.
- **Sim console:** the runner line in the Generator card, the re-plan count, a "waiting" warning, and the "Absorbed
  manual events" list.
- **`sim/docker-compose.yml`:** the `runner` service.
- **`sim/erpsim.py`:** `runner_state` / `runner_start` / `runner_stop`, and the commands `runner-up`, `runner-down`,
  `runner-status [--lines]`.
- **`sim/simsession.py`:**
  - `runner-status`, `service-test`, `absorb-test`, `safety-test`;
  - `host_ticks()` around generator-test / mes-oee-test;
  - generate-watch prints absorbed interventions.
- **Unit tests:** `tests/test_replan.py` (13) and `tests/test_runner.py` (5).

### Safety and data integrity audit (brief "Phase 12")
All by `python sim/simsession.py safety-test`, unless another test is named. Final run: 31/31,
`F:\ERPsessions\erpsim\evidence\phase12-safety-test-20261204-031123.json` (its `audit_table` and
`finding_datasource_header`).

| # | Brief item | Where enforced | Test | Result |
|---|---|---|---|---|
| 1 | Never target the original ERPNext DB | `sim/erpsim.py` guards: denylist of live project / containers / volumes / DB / site / port on every docker and compose command; compose config check. `guard.py` on every API call (site, DB name, sentinel, flag). Bench start script and `runner.site_problems` before connecting. The sim compose publishes only 8010 | erpsim guard-test (every live attempt refused); in-site guard probe inside the sim (sim passes, live DB name refused, runner refuses live site / DB / no sentinel); compose ports = `8010:8000` only; read-only live check before and after (0 sim DocTypes, tables, apps, modules, roles, sim Stock / Downtime Entries, MES issues on live) | PASS (5/5) |
| 2 | Never expose integration secrets in frontend code | Secrets only in `F:\ERPsessions\erpsim\secrets\` and `mesbox-sim.env` (outside git). The console calls the API with the visitor's own login, not a key. The MES calls ERPNext through AppSmith's server | 9 secret values (never printed) searched in: the served console page, its source, the MES export in git, and what a browser loads to view / edit the sim MES pages (actions, pages). No `token key:secret` literal. No secrets file tracked or unignored in git | PASS (3/3), with **one finding** (below) |
| 3 | Prevent duplicate manufacturing events | Deterministic event ids; a unique event id per table; a repeat with the same payload returns the original (duplicate), a different payload is a conflict | produce retried with its id → duplicate, no second Job Card time log; same id with other quantities → `WorkflowEventConflict`; machine event retried → duplicate; same id for another change → `MachineEventConflict`. Also service-test: 4 host tickers + the runner on one run, every event id unique, produce events = planned produce steps | PASS (4/4) |
| 4 | Prevent duplicate stock transactions | Stock writes only inside idempotent workflow steps (transfer, manufacture), behind the event id and the Work Order state | transfer retried with its id → duplicate, Stock Entries / SLE unchanged (1 / 18); a second transfer with a new id → refused (already transferred); three identical manufacture requests at once → one applied, one Manufacture Stock Entry, no extra SLE; manufacture retried later → still one | PASS (4/4) |
| 5 | Validate all state transitions | `machine_rules` (9 states, allowed moves and causes), `workflow_rules.validate` (Work Order stage), session state machine | DOWN → RUNNING refused; unknown state refused; a cause the move does not accept refused; complete_work_order again with a new id refused; resume of a RUNNING session refused; machine events refused while PAUSED | PASS (6/6) |
| 6 | Idempotent event processing | Event id format check; duplicate / conflict handling (items 3, 4); one generator tick at a time (MariaDB `GET_LOCK`); watermarks for absorbed events | invalid event id refused; items 3 and 4; service-test (runner + 4 host tickers: 398 lock waits, 0 errors, identical results) | PASS (1/1 here, plus items 3 / 4 and service-test) |
| 7 | Log all simulation actions | Every machine / workflow event stores by_user, recorded_at, simulated second, source and event id; session lifecycle transitions with user and time; host journal `evidence\session-journal.jsonl` (resets, generator starts; outside the sim DB, survives resets); absorbed interventions in the generator record | all events of the session have who / when / source / id; ≥ 3 lifecycle transitions with user and time; the journal has reset entries | PASS (2/2) |
| 8 | Reset restricted to the simulation environment | Resets only through `erpsim.py` on the host (guards of item 1, volume names `erpsim_*`); the runner, the only sim service that acts by itself, has no Docker socket | runner mounts checked (no docker.sock), together with guard-test (item 1) | PASS (1/1) |
| 9 | Verify the baseline after every reset | `erpsim.py reset` compares the restored sim's fingerprint with the baseline and fails on a mismatch | the test's own reset: digest `0ef1ff32b4b46fda…` matched, session wiped. Every reset in this phase (each live test ends in one) matched | PASS (1/1) |
| 10 | Clearly label simulated data in the UI | Red SIMULATION ENVIRONMENT banner (Navbar announcement on every desk page, Website banner on /login), app name "ERPNext SIMULATION", "[SIMULATION]" in the remarks of sim-written ERPNext documents, the sim console. **Not** in the MES app (owner decision) | banner read inside the sim (Navbar Settings is System Manager only) and on /login; console says SIMULATION; the session's Stock / Downtime Entries say [SIMULATION]; no simulator controls or SIMULATION banner in the MES export | PASS (4/4) |

**Finding (for the owner, not changed):**
- The MES's ERPNext API token sits in the AppSmith datasource's `Authorization` header. That is how
  `box/setup/mesbox.py` sets it up, so the live box is the same.
- A viewer's browser never receives it: the view-mode actions, the pages and the edit-mode page actions carry none.
- But AppSmith does not treat headers as secrets, so AppSmith developers and admins can read it in the app export and
  the datasource list. The export in git is clean.
- Recommended: let the box installer use AppSmith's API-key authentication for the datasource (encrypted, left out
  of exports). Not done, because it changes the installer the live box uses.

### Tests
Evidence is in `F:\ERPsessions\erpsim\evidence\`. Every live test ends in a reset whose fingerprint matched the baseline.
- **Unit tests:**
  - **Sim:** 188/188 (170 + 13 replan + 5 runner). First run of the new tests: 1 failure. `carry_steps` returned the
    next stop's steps when no stop was in progress. Fixed: only a continuation of a stop is carried.
  - **mes_oee:** 73/73. Nothing in `repos/mes_oee` changed in this phase.
- **Smoke run** (by hand, session SIM-20261204-023056-C2F710):
  - a manual breakdown was absorbed (epoch 1) and the operation waited;
  - the open DT-00009 (Machine malfunction, no To Time) was completed on repair (7.47 min);
  - the run finished DONE 26/26.
- **`absorb-test` (acceptance B, C):**
  - Run 1: 19 passed, 1 failed. A test bug: it read `board["workstations"]`, but the board's list is `stations`. The
    MES board check found nothing for that reason.
  - **Run 2: 20/20** (`phase12-absorb-test-20261204-024956.json`). Steady preset, seed 1, Work Order
    MFG-WO-2026-00205. Checked:
    - a manual breakdown: absorbed, operation waiting, open Downtime Entry, MES board "stopped / Machine
      malfunction";
    - nothing produced while held;
    - repaired by hand, the same entry completed (4.87 min);
    - a manual defect, a paused workstation, a shortage, and an operation produced and completed by hand;
    - 9 re-plans, run DONE, never in error;
    - all 10 manual events in the absorbed list (11 records);
    - each intervention its own OEE loss with the exact duration of the machine history (breakdown 198.09 s,
      repair, operator break, shortage);
    - Q = 4/5 from the defect;
    - op1 P = 0.900 (the speed factor) after the re-plans;
    - the hand-completed operation's P as recorded, over 100 %, not capped;
    - one Downtime Entry per manual stop, none left open;
    - Work Order Completed;
    - api.oee reconciliation passes.
- **`service-test` (acceptance A):**
  - Run 1: 15 passed, 1 failed. A test bug: the image has no `pkill`, and `|| true` hid it, so the runner was never
    killed.
  - **Run 2: 16/16** (`phase12-service-test-20261204-030313.json`), with `kill -TERM 1`; the runner is the
    container's PID 1. Checked:
    - the runner is up: project erpsim, unless-stopped, no docker.sock, no ports;
    - its heartbeat is visible through the API;
    - with no host loop it applies the plan (breakdown_prone, seed 3, 120×);
    - a **sim bench restart** mid-run (7.5 s): production went on;
    - the runner process ended inside its container: Docker restarted it (restart count 1 → 2);
    - run A DONE 42/42 by the runner alone;
    - no step applied twice;
    - event counter consistent;
    - reconciliation passes;
    - after a reset the runner is up again;
    - run B with the runner **and 4 host tickers at once**: 398 lock waits, 0 errors;
    - **same seed after a reset: identical plan, machine events (24), workflow events (38) and OEE** (plant 0.6006
      both).
- **`safety-test` (acceptance D):**
  - Run 1 aborted: erpsim's own guard refused the probe command, because it spelled the live DB / site names. The
    guard was right; the probe now reads them from the runner's constants.
  - Run 2: 5 passed, 2 failed:
    - the 8082 app export contains the MES token. That is the finding above. The check now separates frontend code
      (no secret) from what developers / admins see;
    - then an abort: a test bug, `until` in lower case.
  - Run 3: 23 passed, 2 failed, both test bugs:
    - the second `complete_work_order` reused the default event id, so it was correctly answered as a duplicate;
      it now carries a new id and is refused;
    - Navbar Settings is not readable by the API user (403); it is now read inside the sim.
  - **Run 4: 31/31** (`phase12-safety-test-20261204-031123.json`).
  - Runs 2 and 3 each left their session; I reset each one before the next run (one reset at a time).
- **Regressions (live; all passed on their first run, 2026-12-04 03:12–03:25):**
  - generator-test 37/37 (runner stopped for its run and started again);
  - oee-test 32/32;
  - monitor-test 39/39;
  - mes-test 27/27;
  - control-test 18/18;
  - machine-test 38/38;
  - workflow-test 55/55;
  - mes-oee-test 25/25, including its Chrome check of the Machines view on 8082.
- **Browser checks:**
  - `console_check.js`: 26/26 (shots `evidence\phase12-console-shots\`).
  - A one-off browser check of the new Generator card: 5/5. It showed the runner alive, a unit produced with the page
    open, and, after a manual breakdown, the waiting operation, the absorbed event and the re-plan count with no
    reload; no JavaScript errors. The script is in the session scratchpad, not in the repo: console_check.js does not
    cover the Generator card yet (Phase 13).
  - `check_pages.js`: 14/14.
- **After the tests:**
  - `mes-verify` ok (datasource on 8010, 0 mentions of 8000 in the export);
  - live 8081 GET `/` = 200;
  - no secret value in any file changed in this phase;
  - nothing new points at 8000.
- The sim was left reset: environment IDLE, 0 sessions, runner healthy. The sim MES on 8082 stays up.

### Files
- Created:
  - `sim/apps/erpsim_session/erpsim_session/runner.py`;
  - `tests/test_replan.py`, `tests/test_runner.py`;
  - `docs/START-PHASE-13.md`.
- Modified:
  - `generator.py`, `generator_rules.py`, `machine.py`, `api.py`, `www/sim-console.html` (all in
    `sim/apps/erpsim_session/erpsim_session/`);
  - `sim/docker-compose.yml`, `sim/erpsim.py`, `sim/simsession.py`;
  - `sim/README.md`, `docs/SIMULATOR-API.md`, `docs/SIMULATOR-WALKTHROUGH.md`, this log.
- Not touched: `repos/mes_oee`, `appsmith/` (the live AppSmith's own data folder changes by itself while 8081
  runs), `box/`.
- Outside git: the image tag `erpsim-bench:v16-pre-phase12`, evidence and logs.

### For the owner (pending)
- Confirm or change decisions 1–7 above.
- **Finding:** the MES API token in the AppSmith datasource header, visible to AppSmith developers / admins (live box
  too). Recommended: API-key authentication in the box installer.
- Still from Phase 11:
  - **downstream units:** P over 100 % downstream because ERPNext's process loss carries upstream scrap. A mes_oee
    definition change;
  - **live rollout:** re-run the live box setup for the Machines view on 8081; install / migrate mes_oee 0.2.0 on
    live ERPNext.

### Known limitations (carried into Phase 13)
- Resets still need the host process `python sim/simsession.py reset-watch` for resets requested from the console.
  The runner deliberately has no Docker socket.
- An absorbed intervention is recorded in the generator record, not as its own event type.
- A person who stops a machine must also bring it back to RUNNING. Until then the operation waits; the generator
  does not time out a manual stop.
- A re-plan starts from the latest second any event was recorded. A manual event recorded far ahead of the session
  clock (an explicit `at_sim_seconds`) moves the rest of the run after it.
- The runner's heartbeat shows its start time in the container's clock (UTC), not the site's time zone. Cosmetic;
  the age is right.
- console_check.js does not cover the Generator card. The one-off check above should become part of it.
- Still open from Phase 11: hourly planned allowance per occurrence; lunch-break running counts as break;
  "Today" follows the browser's date; STARVED / BLOCKED map to ERPNext "Other".

## 2026-12-07: planned idle written as Downtime Entries (MES OEE = sim console OEE)

**Why.** The MES page on 8082 and the sim console showed different OEE for the same run. The cause was not the time
speed (mes_oee already follows the sim clock, `erpsim_session.clock.sim_now`), but the time base: mes_oee counted the
shift before the session and the sim's planned idle (before the first job, no work, OFFLINE) as "No job card running",
an unplanned loss (see "MES OEE vs the sim console OEE" in Phase 11). Owner choice: the sim writes that idle time as
Downtime Entries (rather than a sim-only window in mes_oee), so mes_oee stays unchanged.

**What changed.**
- `machine_state.stop_reason_for`: IDLE/session_start and IDLE/no_work → "No work scheduled"; OFFLINE → "Machine not
  scheduled" (`PLANNED_STOP_REASONS`). IDLE/job_complete stays unrecorded (a loss on both sides).
- `machine.open_initial_entries` (called by `session.start`): an open "No work scheduled" entry per machine from
  `planned_idle_start` = the shift start of that day, never before a Job Card time log or Downtime Entry already on the
  machine (a planned entry over recorded running time would win in mes_oee). The machine's first transition, or the
  session stop, completes it (`ms.initial_opener` is its key).
- `write_stop_entry` keeps an open entry's own start; `reason_available` skips the two new reasons, with a warning, on
  a site that lacks them, so a transition never fails for it.
- `mes_oee_setup.ensure_rules` → `ensure_stop_reasons` (Property Setter adding the two options to Downtime
  Entry.stop_reason) and two planned OEE Downtime Rules with no time cap.
- Live tests (`simsession.py`): the job-stop counts leave planned-idle entries out; the steady run checks they exist;
  the Phase 11 relation becomes MES planned downtime = sim planned setup + planned idle, and "No job card running" =
  shift outside the session + the sim's unplanned idle.

**Tests.** Sim unit tests 189/189 (new `test_planned_idle_mapping`).

**Applied on the sim (2026-12-07, owner: "Apply and test").** The running session SIM-20261207-121611-7133BA was reset
away (owner agreed). `erpsim.py build` + `up`, then `simsession.py install`. The first install failed: OEE Downtime Rule
categories are a fixed list, so the two rules use "No Work". Then `erpsim.py snapshot`: new baseline digest
`7fa919d3cf61d9a6` (it carries the Property Setter and the two rules); the old baseline files are kept in
`F:\ERPsessions\erpsim\baseline-pre-20261207\`. A reset after the snapshot matched it.
- `mes-oee-test`: first run 18/24. The 6 failures were my expected relation: the test pauses the run and reads the
  past day, so each machine's last planned-idle entry is still open and covers the rest of the shift (planned on the
  MES). The check now allows that and also checks planned production time and Availability against the console.
  **Run 2: 27/27**; Availability equal on every machine (P1-FAL-01 0.739, P1-PCK-01 0.691, P1-TST-01 1.000; before:
  0.183 / 0.030 / 0.041). Evidence `phase11-mes-oee-test-20261207-141946.json`.
- `generator-test`: **38/38** (steady run: 0 job-stop entries, 7 planned-idle entries). Evidence
  `phase10-generator-test-20261207-142418.json`.
- The sim was left reset and IDLE. The other live suites (absorb, e2e, failure, mes-test, ...) were not re-run.

### For the owner (pending)
- A stopped session closes its planned-idle entries at the stop, so the rest of the shift after it is "No job card
  running" on the MES; a paused one keeps them open (planned). Decide whether a stop should leave them planned.
- The plant line still covers all 13 shop-floor workstations; machines outside the session stay "No job card running".
- Back-dating to the shift start assumes the machine had no work before the session.
- Nothing committed.

## 2026-12-08: the simulator follows the plant's working calendar (MES OEE = sim console OEE, Performance ≤ 100 %)

**Why.** The owner saw the sim MES Plant Dashboard (8082) and the sim console disagree, with Performance well over
100 % on several machines (P1-SAB-02 1,220 %, P1-WND-01 327 %, P1-IMM-01 225 %). Causes, measured on the sim:
1. **Working calendar.** Every P1 workstation works 08:00–12:00 and 13:00–17:00. mes_oee measures each day inside that
   shift, with 12:00–13:00 as a planned break; the generator ran machines straight through lunch and the night. Units
   made during the break still counted, its running time did not: P1-IMM-01 made 10 units in 12:28–13:03 and was
   credited with 213 s of running (13:00:00–13:03:33) → 225 %. Work done at night fell outside every shift.
2. **Window.** The console reports one session; the MES reports "Today" / "7 days" by date. After a session ended the
   MES fell back to the real clock (2026-12-08) and showed other data.
3. **Overlapping sessions.** A session's start only avoided time recorded on its own machines, so three sessions
   simulated 11–15 Dec on different machines and the MES plant figure mixed them.
4. **Machines outside the session.** The MES plant line covers every workstation; those not in the session were
   "No job card running" all day (pending item of 2026-12-07).

**What changed (sim side only; mes_oee unchanged, Performance still never capped).**
- `calendar_rules.py` (new, pure): working periods in session seconds (shift minus breaks, starts rounded up, ends
  down), `WorkCalendar.next_work / start_for / advance`.
- `work_calendar.py` (new): the day shifts from Workstation Working Hours / OEE Settings default shift / holidays,
  through `mes_oee.plant.shift_for_day` itself, so the sim and the MES cannot drift apart.
- `generator_rules`: with a calendar in the inputs, running time only advances inside working periods. An operation
  starts at a working second and its setup is not split by a break; at a break or shift end the machine goes
  `IDLE/scheduled_break` (the existing hook pauses the Job Card) and `RUNNING/production_start` at the next period.
  Without a calendar the plan is unchanged (same plan hash). `generator._build` stores the calendar in the inputs;
  re-plans carry it.
- `machine_state`: new cause `scheduled_break` (RUNNING → IDLE), planned in the sim's DowntimeRules, no Downtime Entry
  (mes_oee reads breaks from the working hours).
- `oee_feed.calculate` / `oee.oee`: each machine is measured per day shift clipped to the session window, breaks
  planned (the same windows as mes_oee). New `reconciliation.mes` (`oee.mes_alignment`): mes_oee's own
  `load_inputs` + `compute_oee` over the session's dates and machines, compared per machine and plant; fails above
  0.5 points or when either side reads Performance over 100 %. API `oee_alignment`, CLI `simsession.py oee-align`
  (exit 1 when not aligned), a tag on the console's OEE card.
- `session.start`: the default simulation start avoids time recorded on *any* workstation (plant-wide), so sessions
  never overlap in dates. Machines outside the session get a planned "Machine not scheduled" Downtime Entry from that
  day's shift start until the session stops (`machine.open_unscheduled_entries` / `close_unscheduled_entries`).
- `clock.sim_now` with no session running: the last simulated time the last session did anything (its last machine or
  workflow event), so the MES "Today" is the day the simulator last produced.

**Tests.** Sim unit tests 210/210 (15 new in `tests/test_calendar.py`; `test_planned_idle_mapping` exempts the
calendar cause).

**Applied on the sim (2026-12-08, owner: "Calendar-aware simulator").** Files copied into `erpsim-bench-1` and
`erpsim-runner-1` (both held HEAD versions of these files before; F0's `workflow.py` / `hooks.py` untouched); runner
restarted. No image rebuild, no reset by this work.
- Run 1, `SIM-20261208-144750-B0D490`: 3 Work Orders on 7 machines from 2026-12-15 11:15, breakdown_prone seed 3,
  124 steps. P1-MAS-01's Job Card time log stops at 12:00:00 and resumes at 13:00:00. `oee-align`: **ALIGNED**, plant
  A 76.6 / P 85.0 / Q 100.0 / OEE 65.1 % on both sides, every machine equal.
- Run 2, `SIM-20261208-145133-9BE228`: 4 Work Orders on 9 machines from 2026-12-18 15:30 (end of shift, the night,
  the weekend in the Holiday List, Monday), quality_problem seed 5, 121 steps. `oee-align`: **ALIGNED**, plant A 91.1
  / P 86.7 / Q 89.6 / OEE 70.7 % on both sides; no machine above 100 %.
- The sim was left with these two COMPLETED sessions (and two IDLE ones from the first create attempts) for the owner
  to look at; not reset.

### For the owner (pending)
- ~~A single-day MES reading can still exceed 100 % early in a day~~ (21 Dec: P1-MAS-01 181 %, then 121 %): a unit
  started before the night and finished the next morning was credited wholly to the morning. Fixed in the sim, below.
- Nothing committed.

### mes_oee: rejects go where they happened (2026-12-08, owner: "Yes, after F0")
The other half of the 181 %: a reject was placed at the end of the Job Card's last time log *in the window asked
for*, because `api.load_inputs` reads only the window's logs. A Job Card running 18 -> 21 Dec put its one reject on
18 Dec in an 18 Dec view **and** on 21 Dec in a 21 Dec view (counted twice across days; both reject sources).
- `api.load_inputs`: each time-log row also carries its Job Card's whole span (`jc_first`, `jc_last`, two correlated
  subqueries on `parent`; no extra query). The defect query also reads `creation`, `reviewed_on`.
- `plant.rejects_from_defects`: each row gets `reject_times` = [(time, qty)]; `plant.reject_time` takes the first of
  `creation` / `reviewed_on` inside the Job Card's span. On the sim `creation` is wall-clock time (outside the span),
  so `reviewed_on` (sim time) is the one used.
- `plant.build_events`: timed rejects at their time; the rest at the Job Card's real last log end (`jc_last`), which
  may lie outside the window, and then they are not counted in it.
- Tests: `tests/test_plant.py` `RejectTimingTest` (7). mes_oee 91/91 OK.
- Live (files copied into `erpsim-bench-1` and `erpsim-runner-1`): P1-MAS-01 18 Dec 7 good + 1 reject (Q 87.5 %),
  21 Dec 2 good + 0 rejects (Q 100 %, was 66.7 %). `simsession.py oee-align` on both runs: still ALIGNED.
- These edits are in F0's uncommitted mes_oee files (`api.py`, `plant.py`, `tests/test_plant.py`).

### The sim does not start a unit it cannot finish before a break (2026-12-08, owner: "Yes, change the sim")
Before, the planner split a unit across a break or a night (the calendar's `advance`); the day it finished got the
whole unit and only the last part of its running time, so that day's Performance went over 100 % (P1-MAS-01: started
18 Dec 16:56, paused 17:00, done 21 Dec 08:03: 121 % on 21 Dec).
- `generator_rules._operation_steps`: before each unit (`fit_unit`), if the unit's cycle does not fit in what is left
  of the working period, the machine goes IDLE/`unit_wont_fit` and back to RUNNING/`production_start` at the next
  period where it fits (`calendar_rules.WorkCalendar.start_for`). A stop (breakdown, hold, ...) can still carry a unit
  past a break; that is rare and real.
- `machine_state`: new cause `unit_wont_fit` on RUNNING -> IDLE. It is working time with no Job Card running, an idle
  loss in mes_oee ("No job card running"), so it is **unplanned** in the sim too and writes no Downtime Entry (like
  `job_complete`). Availability carries the few minutes lost before each break instead of Performance going over 100 %.
- Tests: `test_calendar.PlannerWithCalendar.test_a_unit_is_never_split_by_a_break` (each working period's Performance
  is the speed factor; fails on the old planner: 87.5 % in the first period); two calendar tests now accept either
  pause cause. Sim suite 211/211 OK.
- Live: SIM-20261208-151007-3FA027 (4 WOs, 9 machines, from Mon 28 Dec 15:30, quality_problem seed 5, 121 steps, then
  stopped). P1-WND-01 waited 16:57:02 -> 17:00 and P1-SAB-01 16:58:08 -> 17:00 instead of splitting a unit.
  `oee-align`: every machine equal on both sides (plant A 67.9, P 88.2, Q 89.5, OEE 53.6).

### mes_oee: the ideal cycle is the routing time per unit (2026-12-08, owner: "Yes, fix mes_oee")
`oee-align` on the run above reported P1-OVN-01 at 112.5 % on **both** sides. When no OEE Cycle Standard exists,
mes_oee took the ideal cycle as Job Card `time_required` / `for_quantity`. ERPNext creates a Job Card with
`time_required` = Work Order Operation `time_in_mins` / operation qty x Job Card qty, but later lowers a downstream Job
Card's `for_quantity` by the units lost upstream (oven: 8 instead of 10) and keeps `time_required` (30 min for 10), so
the ideal became 225 s instead of 180 s (BOM: 3 min per unit) and Performance read 25 % high. The same effect gave
exactly 100 % (instead of the sim's 90 %) on P1-OVN-01 and P1-TST-01 in the 18 Dec run.
- `repos/mes_oee/mes_oee/plant.py`: `job_card_ideal_s(row)`: Work Order Operation `op_time_mins` / `op_qty` first, else
  `time_required` / `for_quantity`; `build_config` uses it (still the fastest per workstation + item).
- `repos/mes_oee/mes_oee/api.py`: the time-log query left-joins the Work Order and the Job Card's Work Order Operation
  (`operation_id`) for `op_time_mins` and `op_qty` (ERPNext's `get_operation_qty`: `output_qty` when semi-finished
  goods are tracked, else the Work Order qty).
- Sim, the same rule everywhere: `workflow_rules.operation_qty` / `routing_ict` (pure); `workflow.routing` and
  `workflow.ideal_cycle` (the speed guard); `generator.snapshot` (the planner's unit time); `oee.py` adds the routing
  fields to the Job Cards it feeds to `mes_oee.plant.build_config` through `oee_feed.job_card_rows`.
- Tests: mes_oee `IdealCycleFromRoutingTest` (93/93 OK); sim `test_oee` routing tests (213/213 OK).
- Live (files in `erpsim-bench-1` and `erpsim-runner-1`): `oee-align` ALIGNED on all three runs; P1-OVN-01 90.0 % on
  both sides (was 112.5 %). MES per day on 28 and 29 Dec: no machine over 100 %, P 90 % everywhere but P1-IMM-01.
  Data written before today's sim change (P1-MAS-01 on 21 Dec, 121 %) keeps its split unit.

### mes_oee: each operation has its own ideal cycle (2026-12-08, owner: "Yes, per operation")
P1-IMM-01 runs two operations of one item (SA-HSG-RH: moulding 120 s, overmoulding 48 s per unit). The ideal was one
per workstation + item, the fastest, so every moulded unit was measured against 48 s (P 40-50 %).
- `repos/mes_oee/mes_oee/engine/calc.py`: a UNIT event may carry its own `ideal_cycle_time_s`; the engine sums the
  ideal per unit (`ItemOutput.ideal_sum_s`, `good_ideal_sum_s`) and reports the item's average. Units without one use
  the standard exactly as before.
- `plant.unit_ideals`: each time-log row gets its Job Card's routing ideal (`job_card_ideal_s`) when its workstation +
  item has no OEE Cycle Standard (an OEE Cycle Standard still applies to every operation); `build_events` puts it on
  the row's units and rejects. `compute_oee` and `board.compute_board` both use it. Rows with no routing fall back to
  the fastest (`build_config`, unchanged).
- Sim: `oee_feed.calculate` gives each produced unit its Job Card's ideal through the same `plant.unit_ideals`, matched
  by (Work Order, operation idx); `workflow.routing` also returns the operation idx.
- Tests: mes_oee `IdealCyclePerOperationTest` (96/96 OK); sim `test_oee` per-operation test (214/214 OK).
- Live: `oee-align` ALIGNED on all three runs; P1-IMM-01 90.0 % (was 50.3 %) and 90.0 % in the 18 Dec run (was
  43.8 %); every machine of every run now reads its run's speed factor (90 %, the 15 Dec run 85 %). MES day view
  28/29 Dec: no machine over 100 %.

### Sim console: a stopped session's OEE was not re-read (2026-12-08)
The owner still saw P1-OVN-01 at 112.5 % on the console after the fix: the console re-reads OEE only when an event
arrives or while the clock runs, so a stopped session kept the figure the page first loaded. `www/sim-console.html`
now also re-reads it every 30th poll (1 min). The API itself returned 90.0 %.

### For the owner (pending, continued)
- The 7-day view still counts days with no session at all (e.g. after a reset) as "No job card running".

