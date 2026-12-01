# mes_oee — OEE engine, simulator and Frappe app

A Frappe app (ERPNext v15/v16) around a framework-free OEE engine. The engine
(`mes_oee/engine/`, standard library only, Python ≥ 3.10) holds the OEE
calculation, consistency analytics and a virtual machine simulator; simulated,
manual and future PLC events all go through the same code. The app adds three
doctypes, an adapter that turns ERPNext manufacturing records into engine input,
and whitelisted API methods. Design and decisions:
[`docs/OEE-ARCHITECTURE-ASSESSMENT.md`](../../docs/OEE-ARCHITECTURE-ASSESSMENT.md).

| Module | Purpose |
| --- | --- |
| `engine/events.py` | `MachineEvent`, data-source labels (SIMULATED / MANUAL / AUTOMATED), de-duplication and validation |
| `engine/config.py` | Effective-dated cycle standards, shifts with breaks, downtime rules, targets |
| `engine/calc.py` | `calculate_oee()`: timeline segmentation, A/P/Q/OEE, losses, data-quality issues |
| `engine/spc.py` | Descriptive stats, X-bar/R and I-MR charts, Nelson rules, p-chart, stoppage/recurrence analytics |
| `engine/simulator.py` | `VirtualMachine` + 5 scenarios; emits events only |
| `engine/service.py` | `run_scenario()` / `analyse()`: simulate → events → OEE + consistency |
| `engine/demo_config.py` | **Demonstration assumptions** for FG-DRL-01, FG-RHD-01, FG-CSW-01 |
| `plant.py` | ERPNext rows (Workstation working hours, Job Card time logs, Downtime Entry, standards) → engine → per-workstation and plant sums. No frappe import. |
| `api.py` | Whitelisted `get_oee` and `get_workstation_oee` (database reads + permission checks) |
| `install.py` | `after_install` / `after_migrate`: saves OEE Settings defaults, creates the `mes_oee_dashboard` Server Script |
| `server_scripts/mes_oee_dashboard.py` | Source of that API Server Script (bridge for the AppSmith widgets) |
| `mes_oee/doctype/` | **OEE Settings** (single), **OEE Cycle Standard**, **OEE Downtime Rule** |

## API

All ratios are fractions (0.873 = 87.3 %). `null` means the figure can't be
calculated, and `issues` says why. Values are never capped.

`POST /api/method/mes_oee.api.get_oee`, with body `{days}` (the last N days up to now, default 1)
or `{from_date, to_date}` (inclusive, at most 31 days), plus optional `workstations` (list or comma-separated):

```json
{
  "window": {"from_date": "2026-12-01", "to_date": "2026-12-01", "as_of": "2026-12-01 10:30:00"},
  "targets": {"oee": 0.85, "availability": 0.9, "performance": 0.95, "quality": 0.99},
  "plant": {"availability": 0.8, "performance": 0.9, "quality": 0.978, "oee": 0.704,
            "planned_production_time_s": 18000, "operating_time_s": 14400, "ideal_time_s": 7290,
            "performance_operating_time_s": 8100, "total_units": 412, "good_units": 403,
            "performance_excluded": ["P1-RHD-01"], "loss_by_reason_s": {"...": 0}, "issues": []},
  "stations": [{"workstation": "P1-DRL-01", "availability": 0.9, "performance": 0.9, "quality": 0.976,
                "oee": 0.791, "items": {"FG-DRL-01": {"standard_source": "OEE Cycle Standard"}},
                "issues": [{"code": "...", "severity": "warning", "count": 1, "message": "..."}]}],
  "downtime_pareto": [{"label": "No job card running", "value": 30.0, "cum_pct": 50.0}],
  "definitions": {"availability": "...", "performance": "...", "quality": "...", "oee": "..."},
  "engine_version": "0.1.0"
}
```

`POST /api/method/mes_oee.api.get_workstation_oee` takes `{workstation, days | from_date, to_date}`
and returns the same, plus `station.days[]`: the engine's full result for each day
(timeline segments, cycle times, issues).

Both methods require read permission on Workstation, Job Card and Downtime Entry.

AppSmith widgets reach `get_oee` through the API Server Script `mes_oee_dashboard`
(`POST /api/method/mes_oee_dashboard`), because they may only call `mes_*` paths.

## Install on the bench

```bash
cd frappe-bench
bench get-app --soft-link /path/to/MES-x-ERPNext/repos/mes_oee
#   or by hand: ln -s /path/to/MES-x-ERPNext/repos/mes_oee apps/mes_oee
#               ./env/bin/pip install -e apps/mes_oee && echo mes_oee >> sites/apps.txt
bench --site <site> install-app mes_oee     # creates the doctypes and the Server Script
bench --site <site> migrate
bench restart                               # or restart the web/worker containers
```

The folder has a `.frappe-app` marker for setups that discover apps under `repos/`.

Server Scripts must be enabled (`bench set-config -g server_script_enabled 1`). The other
`mes_*` scripts already need that. If the install log says the Server Script could not be
created, run `bench --site <site> execute mes_oee.install.ensure_dashboard_script`, or
create an API Server Script named `mes_oee_dashboard` by hand from
`mes_oee/server_scripts/mes_oee_dashboard.py`.

Then set up, in ERPNext:

1. **Workstation → Working Hours** for every machine. These are the planned
   production windows, and the gaps between rows are breaks. Workstations without them use
   **OEE Settings → Default Shift**, or are skipped if that is empty.
2. **OEE Cycle Standard** for each workstation + item (ideal seconds per unit).
   Without one, the Job Card's BOM operation time is used if **OEE Settings → Use BOM
   Operation Time** is ticked (default). Otherwise Performance is `null`.
3. **OEE Downtime Rule** for each Downtime Entry stop reason that is planned
   (for example "No Work Scheduled", or "Changeover" with a 15 min allowance). Reasons with no rule are losses.

Check with:

```bash
curl -s -X POST -H "Authorization: token <key>:<secret>" -H "Content-Type: application/json" \
  -d '{"days": 1}' http://localhost:8000/api/method/mes_oee_dashboard
```

## Tests

```bash
python3 -m unittest discover -s tests -v      # engine, ERPNext adapter, API (frappe mocked)
python3 -m mes_oee.engine.demo --out /tmp/oee-demo.json
```
