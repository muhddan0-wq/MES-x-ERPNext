# Sim console: step by step

How to run a simulated production day from the sim console, and see its OEE in the MES.
The background is in the [simulator guide](SIMULATOR-GUIDE.md); every control, option and limit is in the
[full reference](SIM-CONSOLE-REFERENCE.md). For all addresses, start-up after a reboot and shutdown on one page,
see the [V2 simulation guide](V2-SIMULATION-GUIDE.md).

| What | Where |
|---|---|
| Sim console | http://localhost:8010/sim-console |
| Sim ERPNext desk (the documents) | http://localhost:8010/app |
| Sim MES (web MES, OEE) | http://localhost:8010/mes/ (AppSmith copy, optional: http://localhost:8082) |
| Live ERPNext / live MES | 8000 / 8081: **never used by the simulator** |

The default generator is **`good_day`, seed 1**, in the console, the CLI (`simsession.py generate`) and the
server. The same seed always gives the same day, step for step.

## 1. Start the stack

```powershell
python sim/erpsim.py up
```
```powershell
python sim/erpsim.py runner-up
```
The MES pages are served by the sim ERPNext itself at http://localhost:8010/mes/ (installed once with
`python sim/erpsim.py mes-web-setup`). Only if you want the older AppSmith copy (2–3 GB of memory):

```powershell
python sim/erpsim.py mes-up
```

Check with `python sim/erpsim.py status`: bench, db, redis and runner should be up. The runner moves the generator
along every 2 s, so a session runs on its own even when no browser is open.

## 2. Sign in

Open http://localhost:8010/sim-console. If you are sent to the login page, sign in as `Administrator` with the password
in `ERPSIM_ADMIN_PASSWORD` in `F:\ERPsessions\erpsim\secrets\erpsim.env` (outside git). The password is never written in the repo.

## 3. Create a session (card "New session")

1. Tick the Work Orders to run. Only submitted Work Orders that have not been started are listed.
2. Give the session a title, for example `Day 1 - Thu 3 Dec`.
3. Pick a speed. At **60×** one hour on the shop floor takes one minute.
4. Press **Create**. The session appears in the **Session** card as IDLE.

## 4. Start the clock (card "Simulation")

Press **Start**. The status changes to RUNNING, and the simulated time starts at 08:00 on the last working day.

- **Pause** and **Resume** freeze and continue the clock.
- **Set speed** changes the speed while it runs. If you see "Speed … refused: QueryDeadlockError", the click collided
  with another write to the session. Nothing changed; press it again.
- **Stop** ends the session for good. **Reset sim** wipes **every** session back to the baseline. Use neither if you
  want to keep the day's results.

## 5. Start the generator (card "Generator")

1. Leave the preset at **good_day** and the seed at **1**, or pick another preset:

   | Preset | What the day looks like |
   |---|---|
   | `steady` | No unplanned stops, no defects: figures easy to check by hand |
   | `good_day` | A normal good day: setups, a few minor breakdowns, a handful of rejects |
   | `breakdown_prone` | Frequent machine failures, low Availability |
   | `material_starved` | Waits for material, low Availability |
   | `quality_problem` | Many rejects, low Quality |

2. Press **Start generator**. The card shows the plan: number of steps, units, rejects and planned stops.
3. From here on the runner produces by itself. The **Runner** line should say "alive". If it says "failing" or
   "silent", run `python sim/erpsim.py runner-status`.

## 6. Watch it run

- **Production** card: each Work Order moves IDLE → IN_PRODUCTION → COMPLETED. Every step is a real ERPNext document
  (Job Card, time log, Stock Entry).
- **OEE** card: plant OEE, Availability, Performance and Quality, with one row per machine. "time buckets reconcile"
  and "units match ERPNext Job Cards" confirm that the figures add up.
- Optional, while it runs: on a Work Order, press **Next step** to take one step by hand. Manual stops (DOWN with a
  reason) are taken into the generator's plan; they are listed under "Absorbed manual events".
- To see the documents, open http://localhost:8010/app/work-order, /job-card and /stock-entry.

## 7. When the day is done

When every Work Order shows COMPLETED (the Generator card shows all its steps done), press **Pause**. Do not press
Stop or Reset sim; the data stays either way, but Reset deletes it.

## 8. See the OEE in the MES

1. Open http://localhost:8010/mes/plant-dashboard (the web MES; or the AppSmith copy on 8082, never 8081). Sign in with `MES_ADMIN_EMAIL` / `MES_ADMIN_PASSWORD` from
   `F:\ERPsessions\erpsim\mesbox\mesbox-sim.env` (outside git).
2. Go to **Plant Dashboard** → **Machines** and pick the day you simulated (**Yesterday** for the last working day).
3. The plant line and the per-machine tiles show A × P × Q = OEE from the same mes_oee engine as the console. The MES
   counts a whole shift, so its figures differ from the console by the time with no job running. See
   [SIMULATOR-PROGRESS.md](SIMULATOR-PROGRESS.md), Phase 11.

## 9. Start again

```powershell
python sim/simsession.py reset --stop-active
```

This restores the baseline, so **all sessions are deleted**. Run one reset at a time.

## The same from the command line

```powershell
python sim/simsession.py generate --preset good_day --seed 1
```
```powershell
python sim/simsession.py generator
```

`python sim/simsession.py --help` lists every command.
