# ERPNext shop-floor simulator: the guide

Start here. This page explains what the simulator is, how to run it, and how to test it. Each section is either
written here or points to the document that already covers it, so nothing is said twice. The phase-by-phase history,
with every decision and test result, is in [`SIMULATOR-PROGRESS.md`](SIMULATOR-PROGRESS.md).

**Just want to run a day?** Follow [`SIM-CONSOLE-HOWTO.md`](SIM-CONSOLE-HOWTO.md), the step-by-step for the sim console.

**What it is.** A disposable copy of the ERPNext v16 manufacturing data. It runs realistic, repeatable production on
the copy: machines, Job Cards, stock, downtime, defects. That feeds an unchanged copy of the AppSmith MES and the
`mes_oee` OEE engine. Live ERPNext and the live MES are never written to.

**Commands.** All of them run from the repo root in PowerShell.
- `python sim/erpsim.py …` manages the stacks: build, start and stop, reset, fingerprint, runner, sim MES.
- `python sim/simsession.py …` drives and tests the simulation.

Neither needs anything beyond Python 3 and Docker. The browser checks also need Node, `playwright-core` and Chrome.

| Document | What it covers |
|---|---|
| [`sim/README.md`](../sim/README.md) | The stack: where things live, daily commands, rebuilding from scratch, sanitising, guards, every engine in short |
| [`SIMULATOR-WALKTHROUGH.md`](SIMULATOR-WALKTHROUGH.md) | Hands-on: start it, watch a run in the console and the MES, check the OEE by hand, clean up |
| [`SIMULATOR-API.md`](SIMULATOR-API.md) | Every `erpsim_session.api.*` method, its arguments, errors and idempotency |
| [`SIMULATOR-BRIEF.md`](SIMULATOR-BRIEF.md) | The original brief (phases, implementation rules) |
| [`SIMULATOR-ARCHITECTURE.md`](SIMULATOR-ARCHITECTURE.md) | The Phase 1 audit of the live stack (history: read §1 and §6 for the live side; the design in §7 is superseded by this page) |
| [`OEE-DASHBOARD-PLAN.md`](OEE-DASHBOARD-PLAN.md) | The owner's Phase 11 decisions for the MES on simulated data |
| [`SIMULATOR-PROGRESS.md`](SIMULATOR-PROGRESS.md) | Phases 1–13: what was built, decisions, test runs, open items |

---

## 1. Architecture overview

```
 host (Windows)                                    Docker
 ───────────────                                   ──────────────────────────────────────────────────────────────
 python sim/erpsim.py      ── guarded docker ──▶   project "erpsim"  (sim/docker-compose.yml, only port 8010)
 python sim/simsession.py  ── HTTP :8010 ─────▶     bench   erpsim-bench:v16  site sim.localhost
   reset-watch (resets)                               apps: frappe, erpnext, barcode_shrdc, item_tracking,
   e2e / failure / … tests                                  erpsim_session (the simulator), mes_oee (OEE engine)
                                                      runner  same image; ticks the generator every 2 s
 browser                                              db      MariaDB 11.8, DB _erpsim_sim
   :8010/sim-console  (sim controls, OEE card)        redis-cache, redis-queue
   :8010/mes/         (the web MES on the sim)        served by the sim bench itself (app mes_web), no container
   :8082              (optional AppSmith MES)      project "erpsim-mes" (sim/mes/docker-compose.yml, port 8082)
                                                      AppSmith with the unchanged MES app, datasource → :8010
 ─ never written ──────────────────────────────────────────────────────────────────────────────────────────────
   live ERPNext   project comp_demo, site frontend, port 8000   (read-only SELECTs for fingerprints only)
   live MES box   AppSmith on 8081                               (GET / only)
```

- **Simulator (`erpsim_session`, `sim/apps/erpsim_session`).** A Frappe app installed only on `sim.localhost`. Every
  API call first runs `guard.py`: the site must have the `SIMULATION_ENVIRONMENT` sentinel and
  `simulation_environment: 1`, and its DB must be the sim DB. Its parts:
  - session manager: one active session per environment, clock, speed;
  - machine state engine: 9 states with an explicit transition table;
  - manufacturing workflow engine: Work Order → Job Cards → stock, through ERPNext's own methods;
  - time-driven generator: seeded and deterministic;
  - OEE adapter, monitor, and the sim console page.
- **Runner service** (Compose service `runner`). Ticks the active session's generator with no terminal open. It talks
  to the sim DB and redis directly: no API key, no Docker socket, no published port. Since Phase 13 its heartbeat also
  counts failed ticks. Resets stay on the host, because they need Docker.
- **The MES on the simulator.** Since 2026-12-09 the **web MES**: the same 9 pages served by the sim ERPNext at
  <http://localhost:8010/mes/> (app `repos/mes_web`, signed in with the ERPNext login, calls run as that person; no
  AppSmith, about zero extra memory). See [MES-WEB.md](MES-WEB.md). The older option, still kept as a fallback: a second AppSmith on 8082, installed by the same box installer as the live MES, with
  its datasource on the sim (`host.docker.internal:8010`). The MES app itself is unchanged and has no simulator
  controls (owner decision).
- **`mes_oee`** (`repos/mes_oee`, version 0.2.0). Installed on the sim. The sim console's OEE card runs its engine on
  the simulator's own events (`api.oee`). The MES reads the same engine through ERPNext documents (`mes_oee_board`):
  Job Card time logs, Downtime Entries and Job Card quantities.
- **Guards.** `sim/erpsim.py` refuses any docker or compose action on the live project, its containers, volumes, DB,
  site or port 8000. The full list is in [`sim/README.md` → Guards](../sim/README.md#guards-in-erpsimpy). The runner
  and the bench start script check the site again before they connect.

**Data flow of one run.**
1. `generator_start` saves a plan: every step at an exact simulated second, keyed `<SIM>:gen:<key>`.
2. The runner applies the due steps through the workflow and machine engines.
3. Those call ERPNext:
   - Stock Entries (Material Transfer for Manufacture, Manufacture);
   - Job Card time logs, pauses and submits;
   - Downtime Entries (opened when a stop starts, completed when it ends).
4. The simulator records each change as a Simulation Machine / Workflow Event.
5. The console reads the events. The MES reads the ERPNext documents. Both show the same run.

## 2. Docker deployment

| | Simulator | Sim MES |
|---|---|---|
| Compose project / file | `erpsim` / `sim/docker-compose.yml` | `erpsim-mes` / `sim/mes/docker-compose.yml` |
| Services | `db`, `redis-cache`, `redis-queue`, `bench`, `runner` | AppSmith |
| Port | 8010 → bench 8000 (nothing else published) | 8082 |
| Image | `erpsim-bench:v16` (previous builds tagged `v16-pre-phase<N>`) | `appsmith/appsmith-ce:v2.7.2` (pinned by digest) |
| Volumes | `erpsim_db_data`, `erpsim_bench_sites`, `erpsim_bench_logs`; baselines `erpsim_db_baseline`, `erpsim_sites_baseline` | `erpsim_mes_*` |
| Settings and secrets (outside git) | `F:\ERPsessions\erpsim\secrets\erpsim.env`, `sim-api.env` | `F:\ERPsessions\erpsim\mesbox\mesbox-sim.env` |
| Managed by | `python sim/erpsim.py up / down / status / build` | `python sim/erpsim.py mes-up / mes-down / mes-status / mes-verify` |

- **Start or stop.** `python sim/erpsim.py up` starts every erpsim service, the runner included, and waits for the
  ping. `down` stops them and keeps the volumes.
- **Rebuild after a server code change** (anything under `sim/apps/erpsim_session` or `repos/mes_oee`):

```powershell
docker tag erpsim-bench:v16 erpsim-bench:v16-pre-phase<N>
```
```powershell
python sim/erpsim.py build
```
```powershell
python sim/erpsim.py up
```

  `build` copies the sim apps into the build context and builds in about half a minute. `up` recreates `bench` and
  `runner` on the new image, and the volumes stay. A DocType change also needs
  `python sim/simsession.py install --migrate` and a **new baseline** taken with zero sessions (Phase 5 entry,
  "Build, install and new baseline"), then `python sim/erpsim.py mes-verify`.
- **The sim MES:** see [`sim/README.md` → The MES on the simulator](../sim/README.md#the-mes-on-the-simulator-phase-11).
  Only use `python sim/erpsim.py mes-*` for it. Never touch the live box's compose project.

## 3. Simulation environment setup

- **From scratch** (new machine, or the volumes are gone): follow
  [`sim/README.md` → Rebuilding from scratch](../sim/README.md#rebuilding-from-scratch). The steps are `init`,
  `build-context`, `build`, `dump-live` (a read-only dump), `init-site`, `sanitise` and `snapshot`. Then, as in
  Phases 3 and 11:
  - `python sim/simsession.py install --migrate` installs the sim apps and the mes_oee rule;
  - `python sim/erpsim.py mes-init` writes the sim MES settings; `mes-web-setup` installs the web MES (8010/mes);
    optionally `mes-up` + `mes-setup` for the AppSmith copy on 8082 (2–3 GB of memory);
  - take a new baseline with zero sessions (`python sim/erpsim.py snapshot`);
  - check with `python sim/erpsim.py fingerprint --target sim --compare F:\ERPsessions\erpsim\baseline\baseline-fingerprint.json`.
- **Every day:**

```powershell
python sim/erpsim.py up
```
```powershell
python sim/simsession.py status
```
```powershell
python sim/simsession.py reset-watch
```

  - `up` starts the sim; the runner comes up with it.
  - `status` should show `IDLE` with `session_count: 0`. If not, run `python sim/simsession.py reset --stop-active`.
  - `reset-watch` is only needed if you will press Reset in the console. Keep it running in its own terminal.
  - Then open <http://localhost:8010/sim-console>. Sign in as Administrator; the password is in
    `secrets\erpsim.env`.
  - [`SIMULATOR-WALKTHROUGH.md`](SIMULATOR-WALKTHROUGH.md) takes it from there.

## 4. ERPNext environment switching

The brief asked for an environment selector inside the MES. **The owner chose a second MES instead** (Phase 11,
[`OEE-DASHBOARD-PLAN.md`](OEE-DASHBOARD-PLAN.md)): the MES app must not carry simulator controls or a simulation
banner, and the live MES must not be able to reach the sim by mistake.

| You want | Open | It reads |
|---|---|---|
| The real factory | the live MES, <http://localhost:8081> | live ERPNext (8000) |
| Simulated data | the web MES, <http://localhost:8010/mes/>, or the AppSmith copy <http://localhost:8082> (sign in with `MES_ADMIN_EMAIL` / `MES_ADMIN_PASSWORD` from `mesbox-sim.env`) | the sim (8010) |
| Simulator controls | the sim console, <http://localhost:8010/sim-console> | the sim (8010) |

- "Switching" means opening the other URL. Both MES copies are the same app: the same pages and the same
  `mes_*` scripts. Each installation keeps its own datasource, which the box installer sets.
- `python sim/erpsim.py mes-verify` proves that the sim MES's datasource is 8010 and that its app export never
  mentions port 8000.

## 5. Simulator configuration

- **Session:** `python sim/simsession.py create --wo WO [--wo WO …] [--ws WS …] [--speed S] [--sim-start ISO] [--title T]`,
  or the console's Create.
  - **Work Orders** must be submitted, Not Started or In Process, with operations. `options` lists which ones can
    run, and the console offers only those.
  - **Workstations** default to every one that can serve the operations.
  - **Speed** is simulated seconds per real second, 0.01 to 3600, changeable while running (`set-speed ID S`; the
    elapsed time is kept).
  - **Sim start** sets the simulated clock's start, so a run can be placed on any day. The OEE tests use the last
    working day at 08:00.
- **Lifecycle:** `start`, `pause`, `resume` and `stop` (with the session ID), or the console buttons. The clock only
  moves while the session is RUNNING. Only one session can be active at a time; the database enforces this.
- **Generator** (production by itself): `python sim/simsession.py generate --preset P --seed N [--set JSON] [--at S]`,
  or the console's Generator card.
  - Preview without writing: `generate-preview` (same arguments).
  - Single step: `generate-tick --max 1` with the runner down.
  - Stop: `generate-stop`.
  - Parameters and presets: §7 below and [`SIMULATOR-API.md` §4.5](SIMULATOR-API.md).
- **OEE settings.** The setup allowance is 30 min by default (`oee --allowance MIN`, or the console's Recalculate).
  On the sim, mes_oee has the matching OEE Downtime Rule. Targets and the cycle-time rule are in
  [`sim/README.md` → OEE](../sim/README.md#oee-from-the-simulator-phase-9).
- **Runner:** `python sim/erpsim.py runner-status | runner-up | runner-down`. Its tick interval is
  `ERPSIM_RUNNER_INTERVAL` (2 s) in `sim/docker-compose.yml`.

## 6. Machine behaviour configuration

The rules are pure Python in `sim/apps/erpsim_session/erpsim_session/machine_state.py`, with unit tests.
`python sim/simsession.py machine-catalogue` prints them.

- **The 9 states:** RUNNING, IDLE, DOWN, REPAIRING, SETUP, STARVED, BLOCKED, QUALITY_HOLD, OFFLINE. Every machine
  starts a session IDLE.
- **Transitions.** `TRANSITIONS` maps each allowed (from, to) pair to the causes it accepts. Anything else is
  refused (`MachineTransitionError`), and so is a cause the move does not accept. Deliberately not allowed:
  - DOWN → RUNNING (a breakdown is always repaired first: DOWN → REPAIRING → RUNNING or IDLE);
  - RUNNING → OFFLINE (a machine goes IDLE first);
  - OFFLINE → RUNNING (OFFLINE → IDLE first).
- **Causes:** `CAUSE_LABELS`. Faults are `minor_breakdown`, `major_breakdown`, `mechanical_failure`,
  `electrical_failure`, `tool_breakage` and `safety_stop`. Setup causes are `changeover`, `tooling_change` and
  `first_article_check`. Offline causes are `shift_end`, `planned_maintenance` and `power_off`. There are more for
  starved, blocked, quality hold and idle.
- **OEE mapping:**
  - `OEE_STATE` maps the 9 states onto mes_oee's 4: running; down (DOWN, REPAIRING); stopped (IDLE, OFFLINE);
    paused (SETUP, STARVED, BLOCKED, QUALITY_HOLD).
  - The reason is `<STATE>/<cause>`.
  - **DowntimeRules** (`oee_downtime_rules`) make three things planned: OFFLINE; IDLE with `no_work` or before the
    first job; and SETUP up to the setup allowance. Any excess setup is a loss, and so is an adjustment after a
    quality hold. Everything else is unplanned.
- **ERPNext stop reasons** (Downtime Entry `stop_reason`, a fixed ERPNext list):
  - breakdowns use `DOWNTIME_STOP_REASON`: minor / mechanical / tool → Machine malfunction; major → Unplanned machine
    maintenance; electrical → Electricity down; safety → Other;
  - other stops use `STOP_STATE_REASON`: SETUP → Excessive machine set up time; QUALITY_HOLD → On-machine press
    checks; STARVED / BLOCKED → Other; IDLE for an operator → Machine operator errors.
  - An entry opens when the stop starts and is completed when it ends.
- **Changing them.** Edit `machine_state.py` and run the unit tests. Then rebuild (§2) and re-run `machine-test`,
  `oee-test` and `mes-oee-test`.
  - A new state or cause that must reach ERPNext also needs a stop-reason mapping.
  - A new mes_oee state or rule is a `repos/mes_oee` definition change, which is the owner's call.

## 7. Production scenario configuration

- **Presets** (`generator_rules.PRESETS`). `python sim/simsession.py generate-preview --preset P` shows a plan, and
  `generator_presets` shows the resolved parameters.

| Preset | Speed factor | Losses |
|---|---|---|
| `steady` | 0.90 | none (the acceptance check: Performance = 90 %, Availability 100 % while running) |
| `good_day` | 0.95 | setups within the 30 min allowance, rare minor stops, 1 % defects |
| `breakdown_prone` | 0.85 | setups 15–35 min, minor stops 1/h, major breakdowns 0.25/h, operator delays, 2 % defects |
| `material_starved` | 0.90 | material shortages 0.8/h (10–40 min), 1 % defects |
| `quality_problem` | 0.90 | 12 % defects, quality holds 0.6/h |

- **Parameters.** `--set '{"defect_rate": 0.05, "minor_breakdown": {"per_hour": 2}}'` overrides any part of a
  preset. The keys and duration forms are in [`SIMULATOR-API.md` §4.5](SIMULATOR-API.md). A unit takes ideal cycle
  time ÷ speed factor of RUNNING time. The speed factor is never above 1, so the generator never makes Performance
  over 100 %. A person can, with `allow_over_speed`; that is shown amber and never capped.
- **Seeds and repeatability.** The draws are seeded per operation (`<seed>|<work order>|<operation row>`). The same
  seed, parameters, Work Order and start second give the same plan, events and OEE, at any speed and in any tick
  order. `service-test` and `generator-test` prove it across a reset.
- **Manual interventions** during a run are absorbed: the generator re-plans and records each one. An operation whose
  machine a person stopped waits for that person. See
  [`sim/README.md` → Phase 12](../sim/README.md#background-runner-absorbed-interventions-safety-audit-phase-12).
- **Fixed scripted scenario:** `python sim/simsession.py oee-scenario` (exact times, for the hand calculation in
  [`SIMULATOR-WALKTHROUGH.md` §5](SIMULATOR-WALKTHROUGH.md)).

## 8. Reset and recovery

- **Reset methods.**
  - `python sim/simsession.py reset [--stop-active]` is the normal path. It refuses while a session is active,
    unless `--stop-active` is given; that stops the session first. The reset runs through the guards, and the
    session is marked RESETTING while it runs.
  - Underneath it, `python sim/erpsim.py reset` copies the baseline volumes back over the working volumes (about
    50 s).
  - `--method restore` is the slower fallback: a `bench restore` of `baseline/database.sql.gz`.
  - A reset requested from the console is carried out by `python sim/simsession.py reset-watch` on the host.
  - **Run one reset at a time.** Never run `reset-watch` or `generate-watch` next to a live test.
- **Fingerprint and baseline.** After every reset, `erpsim.py` compares the sim's fingerprint with
  `F:\ERPsessions\erpsim\baseline\baseline-fingerprint.json` and fails on any difference. The fingerprint covers row
  counts, last-modified times and checksums of the manufacturing, stock, MES and sim tables, plus the file list.
  - The baseline has 0 sessions. Its digest is `0ef1ff32b4b46fda41557075fdce45d575b729912d0319b5b6cf81dd8720f43d`,
    unchanged since Phase 11.
  - Check it at any time:
    `python sim/erpsim.py fingerprint --target sim --compare F:\ERPsessions\erpsim\baseline\baseline-fingerprint.json`.
- **When things go wrong:**

| Symptom | What to do |
|---|---|
| A reset fails with a fingerprint MISMATCH | The diffs are printed and saved under `evidence\reset-*.json`. Run the reset again. If it still differs, `reset --method restore`. If the baseline itself is wrong (after a DocType change), take a new one with zero sessions (Phase 5 entry) |
| A session is stuck in RESETTING | A console reset is waiting for the host. Run `python sim/simsession.py reset-watch --once`, or `python sim/simsession.py reset` (it picks up the RESETTING session) |
| A session is stuck RUNNING or in ERROR | `python sim/simsession.py reset --stop-active`. A generator in error can also be retried: `generate --resume` |
| "an active session exists" before a test | `python sim/simsession.py reset --stop-active` (ask the owner first if it is not your session) |
| The console says "No tick for …" | Check the runner: `python sim/erpsim.py runner-status --lines 30`. Start it with `runner-up`, or tick from the host with `generate-watch` |
| The runner line says "failing", or shows failed ticks | The runner cannot reach the sim DB or redis. `python sim/erpsim.py status` and `runner-status --lines 30` show the error. After 30 failed ticks in a row it exits, and Docker restarts it; it recovers by itself once the DB is back (`failure-test`) |
| The runner is stuck or unhealthy | `python sim/erpsim.py runner-down`, then `runner-up`. Stopping it never loses steps: the next tick applies whatever is due, each exactly once |
| The CLI says "sim API unreachable at http://localhost:8010" | The bench is down or starting. `python sim/erpsim.py status`, then `python sim/erpsim.py up` |
| The sim MES on 8082 shows errors after a reset | `python sim/erpsim.py mes-verify`. The baseline holds the MES install and its API key, so a reset should not break it |

## 9. Testing guide

Every live test needs an idle sim (`python sim/simsession.py reset --stop-active` first). It writes one evidence
JSON to `F:\ERPsessions\erpsim\evidence\` and ends with a guarded reset whose fingerprint must match the baseline.
Run them one at a time. Times are from the last run.

**Unit tests (no Docker, a few seconds):**

```powershell
python -m unittest discover -s sim/apps/erpsim_session/erpsim_session/tests -t sim/apps/erpsim_session
```
```powershell
cd repos/mes_oee; python -m unittest discover -s tests
```

The sim tests (188) cover the pure rules: session states and speed; machine transitions, event ids and the OEE
mapping; workflow rules; the generator plan, re-plan and determinism; the runner's site check. The mes_oee tests
(73) cover the engine, the API and the board.

**Live tests (`python sim/simsession.py <name>`):**

| Test | Proves | Time |
|---|---|---|
| `e2e-test [--wo WO] [--no-browser]` | **The brief's 15 steps in one session** (Phase 13): start, a discovered Work Order, materials issued, Job Card, machine RUNNING, generated production, a manual breakdown (absorbed, open Downtime Entry, MES shows it stopped), a manual defect, resume, completion, finished goods in stock, MES = get_oee (and the 8082 page in Chrome), engine vs MES with every difference explained, reset, baseline, live unchanged. One row per brief step | ~8 min |
| `failure-test [--wo WO]` | **The brief's failure tests** (Phase 13): unknown / draft / cancelled / completed / no-operation Work Orders refused with nothing written; sim API down (CLI and host loops report it, the runner keeps producing); sim DB down briefly (failed ticks counted, recovery) and long (runner exits, Docker restarts it); runner stopped and restarted; a 90 s pause; a reset while the runner ticks | ~20 min |
| `live-test` | Phase 3: sessions, the environment lock, states, reset wipes sessions, live has no sim code | ~1.5 min |
| `machine-test` | Phase 4: all 9 states, transitions, causes, refusals, duplicates, MES Machine Issue mirror, mes_oee export | ~1 min |
| `workflow-test` | Phase 5: a Work Order through ERPNext (transfer, Job Cards, produce, rejects, Manufacture, Completed), stock ledger, missing materials, duplicates | ~1.5 min |
| `mes-test` | Phase 6: every MES-facing read method and its refusals | ~1.5 min |
| `control-test` | Phase 7: each console control by API, reset requested through the API | ~1.5 min |
| `monitor-test` | Phase 8: monitor figures, all states, quantities vs ERPNext, shortages, cursors | ~1.5 min |
| `oee-test` | Phase 9: engine A/P/Q/OEE vs a hand calculation, buckets, ERPNext | ~1.5 min |
| `generator-test` | Phase 10: steady run (P = speed factor), speed guard, concurrent ticks, same seed after a reset → identical events and OEE | ~4 min |
| `mes-oee-test [--no-browser]` | Phase 11: MES OEE (mes_oee on the sim) vs the console OEE per machine, the 8082 page in Chrome | ~2 min |
| `service-test` | Phase 12: the runner alone across a bench restart and a killed runner; runner + 4 host tickers; same seed → identical | ~6 min |
| `absorb-test` | Phase 12: manual breakdown, defect, pause, shortage and hand completion absorbed, each its own OEE loss | ~4.5 min |
| `safety-test` | Phase 12: the brief's 10 safety items (31 checks) | ~1.5 min |

`generator-test` and `mes-oee-test` tick the generator themselves: they stop the runner for their run and start it
again afterwards. Every other generated run is ticked by the runner.

**Browser checks** (set `PLAYWRIGHT_CORE` to a `playwright-core` installed outside the repo; Chrome at its default
path, or `CHROME_PATH`):

```powershell
node sim/tools/console_check.js F:/ERPsessions/erpsim/secrets/sim-api.env F:/ERPsessions/erpsim/evidence/console-shots
```
```powershell
node appsmith/tools/check_pages.js
```

- `console_check.js` drives the sim console like an operator, without reloading the page: create, start, steps,
  machine changes, the OEE card, the STALE state and a reset. Since Phase 13 it also checks the Generator card while
  the runner ticks a run: the runner line, and after a manual breakdown the waiting operation, the re-plan count and
  the absorbed event. It needs an idle sim, performs two resets, and takes ~3 min.
- `check_pages.js` is the MES page smoke test.
- `mes-oee-test` and `e2e-test` also run `sim/tools/mes_dashboard_check.js`: against AppSmith on 8082 when it runs,
  else the web MES on 8010 (`ERPSIM_MES=web|appsmith` picks one). `mes-web-verify` checks the web MES (read-only);
  `check_web_pages.js` is its smoke test with mocked replies.

**Read-only checks of live** (allowed at any time):
- `python sim/erpsim.py fingerprint --target live`;
- `python sim/simsession.py live-check` (no sim code, DocTypes or labelled data on live);
- a GET of <http://localhost:8081/>.

**Brief "Testing" phase coverage:**

| Brief item | Covered by |
|---|---|
| Steps 1–15 of the workflow | `e2e-test` (one session, one evidence file); each step also has its own phase test |
| API failures | `failure-test` (sim API down, sim DB down, error answers) |
| Background service restart | `service-test` (bench restart, runner killed); `failure-test` (runner restarted by Docker after DB loss) |
| Duplicate events | `safety-test` items 3, 4 and 6; `service-test`; `workflow-test`; `failure-test` (no step applied twice across outages) |
| Missing materials | `workflow-test` (transfer refused while short); `monitor-test` (shortages) |
| Invalid Work Orders | `failure-test` (unknown, draft, cancelled, completed, no operations: refused, nothing written) |
| Invalid machine states | `machine-test`; `safety-test` item 5 |
| Interrupted simulation | `failure-test` (runner stopped and restarted, 90 s pause); `mes-test` / `control-test` (pause, stop) |
| Reset during an active session | `failure-test` (reset while the runner ticks); `control-test`; `reset --stop-active` |

## 10. Future real-machine integration

The simulator was built so that real machine signals can replace the generator later without changing the MES, the
OEE engine or the ERPNext side. Today **nothing reads a real machine**. This section describes the seam and what
would change. It is a design note, not something built.

**What a machine gateway would call.** A PLC, an IoT gateway or an edge service turns signals into the same calls
the generator makes. The gateway does not call a different API; it replaces the generator as the caller of these:

| Signal on the machine | Call | Notes |
|---|---|---|
| State change (run, stop, fault, setup, starved, blocked, quality hold, off) | `POST erpsim_session.api.machine_transition` with `workstation`, `to_state`, `cause`, `event_id`, `source`, `note`, `at_sim_seconds` | Only moves in the transition table are accepted, so the gateway maps its fault codes onto the causes (§6) |
| Part counter (good / scrap) | `POST erpsim_session.api.workflow_step` with `step=produce`, `operation`, `qty`, `rejected_qty`, `event_id` | Cycles faster than the routing allows are refused unless `allow_over_speed=1`; a real machine that beats the routing should have its routing time corrected instead |
| Job start / end from the operator panel | `workflow_step` with `start_operation` / `complete_operation` | Or leave these to the MES's own operator screens |
| Breakdown with repair | `machine_transition` DOWN → REPAIRING → RUNNING | The Downtime Entry opens at DOWN and closes at the repair, with the stop reason from the cause |

**Event ids and retries.** Every call carries an `event_id` (letters, digits and `._:-`, up to 140 characters).
- The gateway must make it deterministic, for example `<machine>:<signal>:<PLC sequence or timestamp>`. A resent
  message is then answered as a duplicate (`duplicate: true`), never applied twice.
- The same id with a different payload is refused as a conflict. Store-and-forward buffering at the gateway is
  therefore safe.
- Events must arrive in time order: an event placed with `at_sim_seconds` before the session's previous machine event,
  or in the future, is refused. A gateway buffering several machines must send them in timestamp order.

**Source.** Events record who made them in `source`, which today is `MANUAL`, `ENGINE` or `SYSTEM` (callers may send
`MANUAL` or `ENGINE`).
- A real machine should get its own value, `MACHINE`.
- That is a Select change on the two event DocTypes, a migration and a new baseline, plus `CALLER_SOURCES` in
  `machine_state.py`. **Not done:** the owner decides when to start the integration.
- Until then a gateway would send `ENGINE`, which the generator's absorb logic treats as a manual intervention
  unless its event ids start with `<SIM>:gen:`.

**What changes:**
- **Time.** The simulator runs on a session clock (speed, simulated seconds). Real signals run on wall time: a
  session at speed 1 that starts now, or better, `at_sim_seconds` computed from the machine's timestamp. A production
  integration would take the session out of the picture and write against the real ERPNext. That is a separate
  project: the simulator's guards deliberately refuse live ERPNext.
- **The generator is not used:** no `generator_start`. With a gateway feeding a session, the runner has nothing to
  tick (it only ticks a running generator).
- **Units** come from the machine's counter, not from running time ÷ cycle time, so Performance can exceed 100 %.
  The OEE shows that amber as "check data" and never caps it.

**What does not change:**
- the ERPNext side: the workflow engine still submits Stock Entries and Job Cards and writes Downtime Entries, with
  the same rules and idempotency;
- the MES: it reads ERPNext documents, so it cannot tell a real machine from a simulated one;
- `mes_oee`: the same engine, the same reasons and planned-downtime rules.

**Recommended path when the owner starts it:**
1. Add `MACHINE` as a source (DocType change, new baseline).
2. Write a small gateway adapter: signal map → `machine_transition` / `workflow_step`, with deterministic ids and a
   retry buffer.
3. Test it against the sim at speed 1 with a recorded signal file, comparing the OEE with the generator's for the
   same events.
4. Only then design the live path. That needs its own guards, review and owner approval, because the simulator's
   guards deliberately refuse live ERPNext.
