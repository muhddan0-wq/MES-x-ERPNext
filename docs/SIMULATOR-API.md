# Simulator API for the MES (Phases 6 to 11)

Part of the documentation set; start at [`SIMULATOR-GUIDE.md`](SIMULATOR-GUIDE.md).

The API that Appsmith MES uses to control and read the simulation. It is the Frappe whitelisted API of the
`erpsim_session` app, which runs only on the disposable simulation site `sim.localhost`. Live ERPNext is not
reachable through it: every call first runs the site guard (`guard.py`) and refuses unless the site is the
simulation site.

Status of this document: Phases 3 to 5 of the simulator (session manager, machine state engine, manufacturing
workflow) are the methods below. Phase 6 adds the MES-facing read methods (`environment`, `list_sessions`,
`events`, `dashboard`) and the validation rules that go with them. Phase 8 adds `monitor` (live factory monitoring)
and the sim console page that uses it. Phase 9 adds `oee` (A/P/Q/OEE from the unchanged `mes_oee` engine, loss
buckets, loss Pareto, analytics and suggestions) and `at_sim_seconds` on `workflow_step` / `workflow_machine`.
Phase 10 adds the time-driven production generator (`generator_*`, §4.5), the produce speed guard
(`allow_over_speed`), `idle_cause` on `complete_operation`, and a Downtime Entry for every stop of a running job.
Phase 11 installs `mes_oee` on the sim site and runs a second copy of the MES (AppSmith on 8082) against it (§4.6);
the `erpsim_session` methods are unchanged.

## 1. Base URL, authentication, access

| | |
|---|---|
| Base | `http://localhost:8010` from the host (the sim console at `/sim-console` uses the same origin) |
| Method path | `POST` or `GET /api/method/erpsim_session.api.<method>` |
| Auth | Header `Authorization: token KEY:SECRET`, or a signed-in browser session on the sim site (the sim console) |
| Identity | API user `appsmith-mes-sim@local.test` (role **Simulation Manager**). System Manager also works |
| Credentials | `ERPSIM_HOME/secrets/sim-api.env`, outside git. Never put them in frontend code or Appsmith exports |

Every method runs `authorize()`: the site must pass the guard, and the caller must hold System Manager or
Simulation Manager. Anything else gets HTTP 403 (`PermissionError`) or 417 (`NotSimulationEnvironment`).

Read methods are `GET` (or `POST`). Write methods are `POST`. Arguments are sent as query parameters for `GET`
and as a JSON body for `POST`. Lists and dicts are JSON-encoded in `GET` query strings.

## 2. Responses and errors

Success: HTTP 200 with `{"message": <result>}`.

Refusals: HTTP 417 with `exc_type` set. The MES shows `message`.

| `exc_type` | Meaning |
|---|---|
| `ValidationError` | Bad input: unknown status, bad limit or cursor, unknown Work Order, bad selection, no active session where one is needed |
| `SessionStateError` | The action is not allowed from the session's state (e.g. a machine move while PAUSED) |
| `SessionLockedError` | Another session holds this simulation environment |
| `MachineTransitionError` | The state move or its cause is not in the machine table |
| `DoesNotExistError` | The named session does not exist (HTTP 404) |
| `NotSimulationEnvironment` / `PermissionError` | The site guard or role check failed |

Refusals never change state. An event id that was already applied returns the original result with
`duplicate: true` (see §5).

## 3. Session states and the environment lock

`IDLE → STARTING → RUNNING ⇄ PAUSED → STOPPING → COMPLETED → RESETTING → (IDLE, record wiped)`, with `ERROR`
reachable from the active states. Only one session at a time may hold the environment: its `active_lock` is
UNIQUE in the database. The clock advances only in `RUNNING`.

## 4. Endpoints

### 4.1 MES read API (Phase 6)

**`environment()`** (GET). The mode selector's source of truth.

```json
{"api_version": "phase-8", "mode": "SIMULATION", "environment": "sim.localhost", "simulation_environment": 1,
 "label": "ERPNext SIMULATION: production, stock and machine data are simulated",
 "environment_state": "IDLE", "active_session": null, "server_time": "2026-12-03 14:40:02"}
```

**`list_sessions(status=None, limit=50)`** (GET). Newest first. `status` must be one of the 8 states
(case-insensitive). `limit` must be an integer from 1 to 200; anything else is refused, not clamped.

```json
{"environment": "sim.localhost", "status_filter": "COMPLETED", "count": 1,
 "sessions": [{"name": "SIM-20261203-110834-77F1B6", "title": "Phase 6 MES test", "status": "COMPLETED",
               "time_speed": 60.0, "started_at": "...", "stopped_at": "...", "creation": "...",
               "generated_event_count": 3, "sim_start_time": "..."}]}
```

**`events(session=None, machine_after_seq=None, workflow_after_seq=None, limit=200)`** (GET). One
chronological feed of machine and workflow events, each tagged `kind` (`machine` or `workflow`). It returns
the earliest `limit` events after the given cursors (limit 1 to 1000). `cursor` gives the highest `seq`
returned per table. Send it back as the next `*_after_seq` to read only new events. With no `session` the
active session is used; with none active, the call is refused.

```json
{"simulation_id": "SIM-…", "count": 1, "limit": 1000,
 "events": [{"kind": "machine", "seq": 1, "event_id": "MES-TEST-…-1", "workstation": "P1-OVN-01",
             "from_state": "IDLE", "to_state": "RUNNING", "cause": "…", "sim_time": "…",
             "recorded_at": "…", "source": "MANUAL", "…": "…"}],
 "cursor": {"machine": 1, "workflow": 0}}
```

**`dashboard(session=None)`** (GET). Everything the Simulation Centre needs in one request: environment,
session summary, every machine's state, production progress per Work Order (with ERPNext's own records),
the 20 latest events and a `revision`. `revision` equals the session's `generated_event_count`, so the page
can poll it cheaply and refresh only when it changes. With no active session it returns the environment and
the 5 most recent sessions.

Keys: `environment`, `active_session`, `session`, `machines` (`machine_states`), `progress` (`workflow.status`,
with `counts_consistent`), `recent_events`, `revision`.

### 4.1a Live factory monitoring (Phase 8)

**`monitor(session=None)`** (GET). One read with everything the live monitor shows. With no `session` the active
session is used; with none active it returns `environment`, `session: null` and `recent_sessions`. An unknown
session is refused (`DoesNotExistError`). Read-only.

| Key | What it holds | Source |
|---|---|---|
| `session`, `simulation_time`, `sim_elapsed_seconds`, `accepting_events` | the session summary and clock | session row |
| `revision` | `generated_event_count`; moves on every machine or workflow event | session row |
| `cursor` | `{machine, workflow}`: the highest `seq` per table, ready for `events(*_after_seq=…)` | event tables |
| `machines[]` | `machine_states` fields plus `time` (seconds in each of the 9 states), `time_groups` (`running` = RUNNING, `idle` = IDLE + OFFLINE, `down` = DOWN + REPAIRING, `held` = SETUP + STARVED + BLOCKED + QUALITY_HOLD), `entries` (times each state was entered), `time_total`, `job` (Work Order, operation, Job Card, RUNNING/PAUSED), `breakdown` (the open episode) | machine event table, in sim time |
| `machine_summary` | machines per state | machine event table |
| `breakdowns[]` | each breakdown from DOWN to recovery: `phase` (DOWN, REPAIRING, CLOSED), `waiting` (DOWN before repair), `repairing`, `total`, `repairs`, cause, MES Machine Issue, Downtime Entry | machine event table |
| `work_orders[]` | the `workflow_status` view plus `progress_pct`, `good_out` (good units of the last operation), `rejected_total`, `quantities_match` and `mismatches` (against ERPNext's Job Cards and Work Order), `materials` (`items`, `shortages`, `short_now` from ERPNext's Bins now; `last_check` of the workflow) | workflow events + ERPNext records on the sim |
| `totals` | good, rejected, finished goods, loss, planned qty over the session | as above |
| `checks` | `cache_consistent`, `counts_consistent`, `time_consistent`, `quantities_match` | — |

Rules:
- **Time per state is derived, never stored.** Each machine starts IDLE at 0 s; every event closes the time in the
  state it leaves. The totals add up to `sim_elapsed_seconds` exactly, freeze while PAUSED and after COMPLETED, and
  agree with each event's `previous_state_seconds` (the live test checks both).
- **Quantities against ERPNext:** per operation, good = the Job Card's `total_completed_qty`; once the operation has
  output, the Job Card's `process_loss_qty` = (`for_quantity` − operation input) + rejected. ERPNext counts the units
  lost upstream as loss on every later Job Card, so an operation after a reject shows loss with 0 rejects of its own.
  Finished goods = the Work Order's `produced_qty`, loss = its `process_loss_qty` once manufactured (0 before).
- **Progress:** units through each operation (good + rejected) over its input, operations weighted equally, up to
  95 %; 100 % once the finished goods are booked.
- **Materials:** the same read the `check_materials` step makes (needed = required − transferred, available =
  `Bin.actual_qty` in the source warehouse), taken at the time of the call, so a shortage made in ERPNext shows before
  the workflow checks again.

**Polling.** Read `events` with the `cursor` every few seconds; when it returns events (or `revision` moved), read
`monitor` again. While the clock runs, read `monitor` now and then for the moving times. On a failed read, show the
data as stale; do not keep showing it as live.

### 4.1b OEE and production analytics (Phase 9)

**`oee(session=None, workstation=None, setup_allowance_minutes=30, at_sim_seconds=None, include_segments=0)`** (GET).
Read-only. Runs `mes_oee.engine.calc.calculate_oee` (repos/mes_oee, unchanged) on the session's data, per machine,
and adds up the plant with the live app's own `mes_oee.plant.summarise` / `plant_summary`. All ratios are fractions;
`null` means "cannot be calculated" and the station's `issues` say why. Values are never capped.

Since Phase 11 `mes_oee` is an **installed app** on the sim site (in the image's `apps.txt`, copied from
`repos/mes_oee` without its tests; the Phase 9 import-only `.pth` path is gone). `oee` still imports the same engine
modules, so its figures are unchanged. The installed app also brings its doctypes (OEE Settings, OEE Cycle Standard,
OEE Downtime Rule) and the MES bridge Server Scripts `mes_oee_dashboard` and `mes_oee_board`.

| Input to the engine | From |
|---|---|
| STATE events | `machine_oee_events` (Phase 4 mapping: RUNNING; DOWN/REPAIRING → DOWN; IDLE/OFFLINE → STOPPED; SETUP/STARVED/BLOCKED/QUALITY_HOLD → PAUSED; reason `<STATE>/<cause>`) |
| DowntimeRules (planned stops) | OFFLINE, IDLE/no_work, IDLE/session_start planned; SETUP planned up to `setup_allowance_minutes` per setup (the excess is a loss, `… (over allowance)`), SETUP/adjustment always a loss; everything else a loss |
| UNIT events | each workflow `produce` event: one UNIT per unit (good `qty` + `rejected_qty`) on the operation's workstation at the event's simulated time, item = the Work Order's production item |
| Ideal cycle time | the live rule (`mes_oee.plant.build_config`): OEE Cycle Standard if one exists (none on the sim), else Job Card `time_required` / `for_quantity` = the routing's operation time per unit; reported as `standard_source` |
| Window | simulation start → simulation now, or → `at_sim_seconds`. No shifts or breaks: OFFLINE is the sim's "not scheduled" state |

| Key | What it holds |
|---|---|
| `plant`, `stations[]` | `availability`, `performance`, `quality`, `oee`, times (`all_time_s`, `planned_production_time_s`, `operating_time_s`, …), units, `items` (ideal cycle time + `standard_source`), `loss_by_reason_s`, `issues` (engine data-quality flags), `buckets`, `pareto` |
| `…buckets` | `planned_downtime_by_reason_s`, `availability_loss_s`, `speed_loss_s`, `quality_loss_s`, `fully_productive_time_s`, `losses[]` (each `kind` availability / performance / quality, `reason`, `seconds`, `points`), `oee_points`, `reconciled` and `checks` |
| `…pareto` | losses by size: `reason`, `kind`, `minutes`, `points`, `cum_pct` (a negative speed loss, Performance > 100 %, is left out) |
| `reconciliation` | `buckets` (every bucket check passed) and `units_vs_erpnext` (engine good / rejected per machine against ERPNext's Job Cards; skipped for a window that ends before the last produce event) |
| `analytics` | `top_losses` (with share of the lost OEE points), `loss_groups`, `worst_machine`, `reliability` (MTBF / MTTR per machine), `setup` (setups, minutes, share of the window, over the allowance), `quality_by_operation`, `quality_hotspot`, `suggestions[]`, `rules` (thresholds) |
| `breakdowns`, `setups` | the episodes the analytics used, cut at the window end |
| `inputs`, `targets`, `definitions`, `engine`, `window` | what went in (`cycle_standards` with their source), the engine's targets, the definitions, `mes_oee` version, the window (`partial` when `at_sim_seconds` was given) |

Buckets (seconds; each loss also in OEE points = seconds / planned production time × 100, so OEE points + all losses
= 100): all time = planned production time + planned downtime (+ breaks, none on the sim); planned production time =
operating time + availability losses; operating time = ideal time + speed loss; ideal time = fully productive time +
quality loss (ideal time × (1 − Quality), so the buckets add up to the engine's own OEE exactly).

Suggestions are rule-based and deterministic (`oee_insights.py`, pure and unit-tested). Each has `rule`
(BREAKDOWNS, SETUP, STARVED, BLOCKED, QUALITY_HOLDS, UNPLANNED_IDLE, OTHER_STOPS, SPEED, QUALITY,
PERFORMANCE_OVER_100, MISSING_IDEAL_CYCLE_TIME, UNKNOWN_STATE), `workstation`, `points` (on the machine's own planned
time), `plant_points` (on the plant's planned time), `message` (with the figures), `action`, `text` and `figures`
(the numbers it cites). Order: plant points, then machine points, rule, workstation; data-quality rules last. A loss
under 1 OEE point on its machine makes no suggestion.

Refusals (`ValidationError` unless noted): unknown session (`DoesNotExistError`); no session and none active; a
workstation not in the session; a negative or non-numeric `setup_allowance_minutes`; `at_sim_seconds` outside
0 … simulation now. A session that has not started has no simulated time (refused by `machine_oee_events`).

### 4.2 Session lifecycle (Phase 3)

| Method | Verb | Arguments | Result |
|---|---|---|---|
| `options` | GET | — | Workstations and Work Orders the sim can use, with `simulatable` and `runnable_on` |
| `create` | POST | `work_orders` (list, required), `workstations`?, `time_speed` (0.01–3600, default 60), `sim_start_time`?, `title`? | IDLE session |
| `start` | POST | `session` | RUNNING (takes the lock) |
| `pause` / `resume` | POST | `session` | PAUSED / RUNNING |
| `stop` | POST | `session`, `reason`? | COMPLETED (through STOPPING) |
| `tick` | POST | `session` | Persists the running clock |
| `set_speed` | POST | `session`, `time_speed` (0.01–3600) | Changes the speed in IDLE, RUNNING or PAUSED. The clock is folded at the old speed first, so the simulated time already elapsed is kept (Phase 7) |
| `status` | GET | `session`? | Environment state, active session or one session in full |
| `reset` | POST | `session`, `force`? | Requests RESETTING. The host reset runner performs the restore (see §7) |
| `mark_error` | POST | `session`, `reason` | ERROR |

### 4.3 Machines (Phase 4)

| Method | Verb | Arguments |
|---|---|---|
| `machine_catalogue` | GET | — the 9 states and the allowed moves with their causes |
| `machine_states` | GET | `session`? — current state of each machine, `allowed_next`, `cache_consistent` |
| `machine_history` | GET | `session`?, `workstation`?, `limit`?, `after_seq`? |
| `machine_transition` | POST | `session`?, `workstation`, `to_state`, `cause`, `event_id`?, `source`? (`MANUAL`/`ENGINE`), `note`?, `at_sim_seconds`?, `work_order`? |
| `machine_oee_events` | GET | `session`?, `workstation`?, `setup_allowance_minutes`? — history as `mes_oee` MachineEvent fields (the STATE inputs of `oee`) |

Machine states: RUNNING, IDLE, DOWN, REPAIRING, SETUP, STARVED, BLOCKED, QUALITY_HOLD, OFFLINE.
A breakdown episode that closes also writes a standard ERPNext Downtime Entry (Phase 5). Since Phase 10 every other
stop segment of a machine does too when it ends, from any source: SETUP → "Excessive machine set up time",
QUALITY_HOLD → "On-machine press checks", IDLE/operator_unavailable or operator_break → "Machine operator errors",
STARVED and BLOCKED → "Other" (the cause is in the remarks). IDLE before the first job, IDLE/no_work,
IDLE/job_complete and OFFLINE write none. A stop still open when the session stops is closed at the stop time. This
lets the MES's mes_oee, which reads only ERPNext documents, explain every stop (owner decision 2026-12-03).

### 4.4 Manufacturing workflow (Phase 5)

| Method | Verb | Arguments |
|---|---|---|
| `workflow_catalogue` | GET | — steps, stages, machine actions |
| `workflow_status` | GET | `session`?, `work_order`? — stage, operations, quantities, next step, ERPNext Work Order / Job Card / Stock Entry records, `counts_consistent` |
| `workflow_step` | POST | `work_order`, `step`, `session`?, `operation`?, `qty`?, `rejected_qty`?, `cycle`?, `event_id`?, `source`?, `note`?, `at_sim_seconds`?, `allow_over_speed`?, `idle_cause`? |
| `workflow_run` | POST | `work_order`, `session`?, `cycles`?, `rejects`?, `until`?, `allow_over_speed`? |
| `workflow_machine` | POST | `work_order`, `operation`, `action`, `session`?, `cause`?, `n`?, `event_id`?, `note`?, `at_sim_seconds`? |
| `workflow_history` | GET | `session`?, `work_order`?, `limit`?, `after_seq`? |

`at_sim_seconds` (Phase 9) places the step at that simulated second instead of now, under the same rule as
`machine_transition`: not before the session's previous machine or workflow event, not in the future
(`WorkflowStepError` otherwise). The Job Card time logs, Stock Entries and machine events of the step use that time.
The OEE scenario runner (`sim/oee_scenario.py`) uses it for exact, repeatable scenarios.

**Speed guard (Phase 10, owner decision 2026-12-03).** A `produce` is refused (`WorkflowStepError`, "faster than the
ideal cycle time allows") when the operation's units processed so far plus the new ones need more running time than
the machine has had in this operation. The ideal cycle time is the Job Card's `time_required` / `for_quantity` (else
the routing time per unit), and the tolerance is 2 % + 2 s. The message says how many units fit now and when the next
one does. `allow_over_speed=1` skips the guard (tests, the console's "Run to end"; the event's result records
`allow_over_speed: true`). Performance then reads over 100 %. The engine is not capped.

**`idle_cause`** on `complete_operation`: `job_complete` (default) or `no_work`. The generator passes `no_work` when the
machine has no more work in the session, so the wait is a planned stop.

### 4.5 Time-driven production generator (Phase 10)

| Method | Verb | Arguments |
|---|---|---|
| `generator_presets` | GET | — presets with their resolved parameters, the defaults |
| `generator_preview` | GET | `session`?, `preset`?, `seed`?, `overrides`?, `at_sim_seconds`? — the plan (steps with simulated seconds, operations with machine / start / end / units, summary, `plan_hash`); writes nothing |
| `generator_start` | POST | `session`?, `preset`?, `seed`?, `overrides`?, `at_sim_seconds`?, `resume`? |
| `generator_tick` | POST | `session`?, `max_events`? (default 20, max 200) — applies the due steps in order |
| `generator_stop` | POST | `session`?, `reason`? |
| `generator_status` | GET | `session`? — preset, seed, parameters, status (running / done / stopped / error), progress (applied / total, next step, `waiting`), plan summary, operations, last tick, last error; since Phase 12 also `runner` (the runner service's heartbeat), `epoch` / `replans`, `current_plan_hash`, `current_end`, `absorbed` (last 20) and `absorbed_count` |
| `runner_status` | GET | — (Phase 12) the runner service's last heartbeat: `at`, `age_s`, `host`, `pid`, `started`, `ticks`, `interval_s`, `last` (summary of its last non-idle tick); since Phase 13 also `failures` (failed ticks in a row now), `failures_total` (since the runner process started) and `last_failure` (`at_utc`, `in_a_row`, `error`), kept on the last good heartbeat while the sim DB cannot be reached; `null` when no runner has ticked in the last 10 min |

- **Start conditions:** the session is RUNNING or PAUSED, it has no workflow events yet, and every machine is IDLE.
  `at_sim_seconds` (default: now) is the start second; tests use a fixed one so two runs line up. The preset,
  overrides, seed and a snapshot of the inputs (Work Orders, operations, ideal cycle times, candidate workstations,
  the Job Card's workstation) are saved in `production_state.generator`. The plan is a pure function of that record.
- **Parameters** (`overrides` is a JSON object over the preset): `speed_factor` (0.05..1), `units_per_produce`,
  `defect_rate`, `setup` {probability, minutes, cause}, and per stop kind `minor_breakdown` / `major_breakdown`
  {per_hour, wait_minutes, repair_minutes}, `operator_delay` / `material_shortage` / `quality_hold` {per_hour,
  minutes}. A duration is minutes: a number, `[lo, hi]` (uniform), or `{"dist": "triangular"|"exponential"|"fixed",
  ...}`. Stops arrive during running time with exponential gaps.
- **Ticks:** `generator_tick` applies the steps whose simulated second has come, strictly in plan order, through
  `workflow.step` / `workflow.machine_action` / `machine.transition` with `at_sim_seconds` and event id
  `<SIM>:gen:<key>`. A tick holds a database named lock: a concurrent tick returns "another tick is running".
  `resume=1` on `generator_start` retries after a stop or an error. A PAUSED session gets no steps.
- **Manual interventions are absorbed (Phase 12).** Before applying steps, a tick looks for machine or workflow
  events of the session that the generator did not write (event id not starting with `<SIM>:gen:`) since the last
  tick. For any, it re-plans the rest of the run from the current state (Work Order and operation progress, machine
  states, running time so far) as a new **epoch** (`epoch` 1, 2, …; step keys `e<n>:…`), and records each such event
  in `production_state.generator.absorbed` (event id, kind, what, workstation, work order, source, by_user,
  recorded_at, simulated second, epoch; the last 200 kept). Then it goes on. Rules:
  - an operation whose machine a person stopped (breakdown, pause, shortage, hold) is **held**: the generator plans
    nothing more on it and never ends that stop; `progress.waiting` lists it. When a person brings the machine back to
    RUNNING, that event is absorbed too and the operation continues;
  - a stop the generator started and a person did not touch finishes as planned;
  - a defect or a unit produced by hand counts in the new plan (units still follow the running time and the speed
    factor); an operation completed by hand is done, and the next one is planned;
  - a step refused because of a change made between the check and the step is re-checked the same way, so it is
    absorbed instead of setting `error`. `error` is left for a re-plan that cannot be made (for example every unit
    rejected), with the reason;
  - a run with no intervention never re-plans: the same seed gives the same events and OEE as before Phase 12.
- **Driver (Phase 12):** the sim-only **runner service** (Compose service `runner` in project `erpsim`, container
  `erpsim-runner-1`) ticks the active session every 2 s, with no terminal open, and survives a bench restart
  (`restart: unless-stopped`). It runs `erpsim_session.runner` inside the erpsim network: direct DB and redis access,
  no API key, no Docker socket, no published port. It checks the site is the simulation site before each tick, and
  refuses to run otherwise. `python sim/erpsim.py runner-up | runner-down | runner-status`. The host loop
  `python sim/simsession.py generate-watch` still works (the tick lock keeps one tick at a time). Nothing runs in the
  browser.

### 4.6 The MES on the simulator (Phase 11)

Not part of `erpsim_session`: what the second MES copy reads from the sim site. Both are the installed `mes_oee` app's
methods, reached by the MES through the bridge Server Scripts (`/api/method/mes_oee_dashboard`, `mes_oee_board`) with
the sim-only API user `mes-box-api@erpsim.local`.

| Method | What it returns |
|---|---|
| `mes_oee.api.get_oee(from_date, to_date, days?, workstations?)` (bridge `mes_oee_dashboard`) | unchanged: A / P / Q / OEE per workstation and the plant for the window, from ERPNext Job Card time logs, Downtime Entries, working hours and mes_oee's settings |
| `mes_oee.api.get_oee_board(from_date, to_date, days?, workstations?)` (bridge `mes_oee_board`, new in mes_oee 0.2.0) | read-only: exactly `get_oee`'s figures, plus per workstation `series` (one unchanged engine run per clock hour of the shift for a one-day window, one point per day for longer windows), `current` (running / stopped with reason / idle since / no data, and the current job from the Job Card), and a plant `series`. No new formula; values are never capped |

Host commands (`python sim/erpsim.py …`, guarded: refuse port 8000 / 8081 and any volume that is not `erpsim_mes_*`):
`mes-init` (writes the settings file `F:\ERPsessions\erpsim\mesbox\mesbox-sim.env`, outside git), `mes-up`,
`mes-check` (the box installer's read-only check), `mes-setup` (the box installer against the sim, then `mes-verify`),
`mes-verify`, `mes-status`, `mes-down`. Compose file `sim/mes/docker-compose.yml`, project `erpsim-mes`.

## 5. Idempotency

- A write that carries an `event_id` (machine transition, workflow step) is applied at most once. A repeat
  returns the original event with `duplicate: true` and changes nothing.
- Repeatable workflow steps (`check_materials`, `produce`) take a `cycle` number. A retry with the same cycle
  is a duplicate, not a second cycle.
- Use deterministic ids such as `<SIM-ID>:<WO>:<op>:<step>` so a retried request never applies twice.

## 6. Examples

Replace `KEY:SECRET` with the values from `secrets/sim-api.env`.

```bash
# Mode selector
curl -s -H "Authorization: token KEY:SECRET" "http://localhost:8010/api/method/erpsim_session.api.environment"

# Sessions that are running
curl -s -H "Authorization: token KEY:SECRET" \
  "http://localhost:8010/api/method/erpsim_session.api.list_sessions?status=%22RUNNING%22&limit=10"

# One call for the Simulation Centre
curl -s -H "Authorization: token KEY:SECRET" "http://localhost:8010/api/method/erpsim_session.api.dashboard"

# New events since the last poll (cursor from the previous response)
curl -s -H "Authorization: token KEY:SECRET" \
  "http://localhost:8010/api/method/erpsim_session.api.events?machine_after_seq=12&workflow_after_seq=3"

# A machine state change, retry-safe
curl -s -X POST -H "Authorization: token KEY:SECRET" -H "Content-Type: application/json" \
  -d '{"workstation":"P1-WND-01","to_state":"DOWN","cause":"…","event_id":"SIM-…:P1-WND-01:down-1","source":"MANUAL"}' \
  "http://localhost:8010/api/method/erpsim_session.api.machine_transition"

# OEE of the active session, with a 20 min setup allowance (Phase 9)
curl -s -H "Authorization: token KEY:SECRET" \
  "http://localhost:8010/api/method/erpsim_session.api.oee?setup_allowance_minutes=20"
```

The same from the host: `python sim/simsession.py oee [ID] [--ws WS] [--allowance MIN] [--at SECONDS] [--json]`.

Use the `*_after_seq` cursors from `events` for polling. Do not poll `dashboard` faster than the page needs. Its
`revision` is cheap to compare.

## 7. What the API cannot do yet (known limitations)

- **Reset needs the host reset runner.** `reset` moves the session to RESETTING. The volume restore needs Docker,
  so a host process performs it: `python sim/simsession.py reset-watch` (Phase 7). It polls the sim every 5 s and
  runs the guarded reset for a session in RESETTING. If the runner is not running, the session stays in
  RESETTING (the sim console says so). The MES itself never runs Docker. The runner is a foreground
  process today; it is not installed as a service.
- **Simulation time is wall-clock anchored.** The clock advances while `RUNNING` in real time, scaled by
  `time_speed`. Production moves by itself while the runner service (Phase 12) or `generate-watch` runs.
- **The generator starts from untouched Work Orders.** It needs a fresh session (no workflow events, machines IDLE).
  Manual changes during the run are absorbed (Phase 12), but an absorbed intervention is recorded in the generator
  record, not as its own event type (that would need a DocType change and a new baseline).
- **IDLE after a job.** `IDLE/job_complete` stays unplanned (Phase 4 DowntimeRules). The generator ends a machine that
  has no more work with `IDLE/no_work` (planned). By hand, pass `idle_cause=no_work` or move the machine to OFFLINE.
- **Stop reasons are ERPNext's 7.** STARVED and BLOCKED both map to "Other" (the cause is in the remarks). Finer
  reasons would need sim-only Select options (a migration); not done in Phase 11.
- **Downtime Entry at stop start (Phase 12).** A stop that maps to an ERPNext stop reason opens its Downtime Entry
  when it starts: inserted through ERPNext's validation with `to_time = from_time`, then `to_time` cleared (the
  remarks say "open: opened by event …"). mes_oee reads an empty `to_time` as "until now", so the MES board shows the
  machine stopped with the reason. When the stop ends, the same entry gets its `to_time` and is validated again; a
  stop that ends at the second it started has its open entry deleted. While a stop is open, ERPNext's own Downtime
  Entry list shows an empty To Time.
- **Cursors are per table.** `seq` is assigned per table, so a feed cursor has one value per table.
- **Auth is one shared API user.** Every write is attributed to it (`by_user`) and to the caller's `note`. There
  is no per-person identity and no rate limit. Both are reasonable for a disposable sim on localhost, not for
  a shared service.
- **Not used from Appsmith (owner decision, Phase 8).** The simulator is a test tool and stays out of the MES app.
  Its UI is the sim console on the sim site (`/sim-console`). The Phase 7 Appsmith page is kept in
  `sim/legacy/appsmith/`, unused; the path from the Appsmith container was never needed.
- **Batch and serial items, corrective Job Cards, semi-finished tracking:** refused or not covered (see
  `docs/SIMULATOR-PROGRESS.md`, Phase 5).

## 8. Tests

- Unit (no Frappe): `python -m unittest discover -s sim/apps/erpsim_session/erpsim_session/tests -t sim/apps/erpsim_session`
  covers the validators, the feed merge, the cursor paging rules and the monitor helpers (time in state, breakdown
  episodes, reconciliation, progress) and, since Phase 9, the OEE feed, buckets, analytics and suggestions with a
  hand-computed scenario run through the real engine and, since Phase 10, the generator planner, the speed guard and
  the stop-reason mapping and, since Phase 12, the re-planner (`replan`, carried stops, held operations) and the
  runner's site check: 188 tests in total for the app, all passing.
- Live: `python sim/simsession.py mes-test` runs every MES-facing method against the sim, including refusals,
  idempotency, cursors, a pause and a stop, then resets the sim. It needs an idle sim: run
  `python sim/simsession.py reset --stop-active` first if a session is active.
- Live, monitoring: `python sim/simsession.py monitor-test` drives all 9 machine states (from the engine and from
  MES-style calls), quantities, a shortage made in ERPNext, pause and stop, and checks `monitor` against the event
  tables and ERPNext's own records; ends with a reset.
- Live, OEE: `python sim/simsession.py oee-test` runs the deterministic scenario through ERPNext's documents and checks
  the engine's A/P/Q/OEE against a hand calculation per machine and for the plant, the buckets, units against the Job
  Cards, the analytics and suggestions, the refusals and a partial window; ends with a reset.
- Live, generator: `python sim/simsession.py generator-test` runs a steady run (Performance = speed factor, A = Q =
  100 %), the speed guard, concurrent and retried ticks, and a seeded mix of every loss twice with a reset in
  between: identical events and OEE, every loss in the buckets, one Downtime Entry per stop. Ends with a reset.
- Live, MES on the sim (Phase 11): `python sim/simsession.py mes-oee-test [--no-browser]` runs a generated session
  (breakdown_prone, seed 3) on the last workday 08:00, then checks `mes_oee_board` = `get_oee`, and the MES figures
  against the sim console OEE per machine (running time, units, every stop group, planned setup, "No job card
  running", P and Q). With `PLAYWRIGHT_CORE` set it also runs `node sim/tools/mes_dashboard_check.js` (the Plant
  Dashboard's machine view on 8082 in Chrome). Ends with a reset and checks the sim MES still works.
- Live, runner and interventions (Phase 12): `python sim/simsession.py service-test` (the runner service alone runs a
  generated session to the end across a sim bench restart and a restarted runner process; runner + 4 host tickers at
  once never apply a step twice; the same seed after a reset gives identical events and OEE), `absorb-test` (a manual
  breakdown, defect, paused workstation, shortage and hand-completed operation during one generated run: each absorbed,
  each its own OEE loss, Downtime Entry open while stopped and completed on repair, the MES board shows the stop) and
  `safety-test` (the brief's ten safety items; results in the Phase 12 entry of `docs/SIMULATOR-PROGRESS.md`). Each
  ends with a reset.
- Browser: `node sim/tools/console_check.js <sim-api.env> [shots-dir]` drives the sim console in Chrome against the
  real sim, including the OEE card (needs `playwright-core`; set `PLAYWRIGHT_CORE` to its path if it is not
  resolvable).
