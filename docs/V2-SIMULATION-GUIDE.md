# V2: running the simulation, start to finish

The short guide for the `V2` branch: every address, how to bring the stack up (also after a reboot), how to run a
simulated day and see its OEE in the MES, and how to shut down or start over.

For more detail: [SIM-CONSOLE-HOWTO.md](SIM-CONSOLE-HOWTO.md) (step by step with the console),
[SIM-CONSOLE-REFERENCE.md](SIM-CONSOLE-REFERENCE.md) (every control), [SIMULATOR-GUIDE.md](SIMULATOR-GUIDE.md)
(architecture, reset, recovery). Installing on another computer: [SIM-SHARE.md](SIM-SHARE.md).

All commands run in PowerShell from the repository root (`MES-x-ERPNext`).

---

## 1. Addresses

### Simulator (safe to change, reset at will)

| What | Address | Sign in with |
|---|---|---|
| **Sim console** (run and watch a simulated day) | http://sim.localhost:8010/sim-console | `Administrator` / `ERPSIM_ADMIN_PASSWORD` |
| Sim ERPNext desk | http://sim.localhost:8010/app | same |
| Sim Work Orders | http://sim.localhost:8010/app/work-order | same |
| Sim Job Cards | http://sim.localhost:8010/app/job-card | same |
| Sim Stock Entries | http://sim.localhost:8010/app/stock-entry | same |
| Sim Downtime Entries | http://sim.localhost:8010/app/downtime-entry | same |
| **Sim MES** (AppSmith, Plant Dashboard with sim OEE) | http://localhost:8082 | `MES_ADMIN_EMAIL` / `MES_ADMIN_PASSWORD` |

**One account per person.** ERPNext holds the users and their roles, and the MES login is the same email and
password. The sim admin `sim.supervisor@example.com` (`MES_ADMIN_PASSWORD`) has every ERPNext role and is the
MES admin, so it signs in to the sim ERPNext desk and the sim MES alike. The sample users
`mes.operator@example.com`, `mes.supervisor@example.com` and `mes.maintenance@example.com` share
`MES_SAMPLE_PASSWORD`, and their ERPNext role decides what each can do in the MES. A reset restores ERPNext's
baseline and then puts these accounts back. To do that by hand: `python sim/erpsim.py mes-accounts`.

Open the sim at `http://sim.localhost:8010`, not `http://localhost:8010`. Browsers share cookies across ports,
so the sim and the live ERPNext (`http://localhost:8000`) would overwrite each other's login cookie (`sid`) and
keep showing "Session Expired". On `sim.localhost` each one keeps its own login. Every sim desk page has a red
**SIMULATION ENVIRONMENT** banner.

Passwords are kept outside git:

- Sim Administrator: `F:\ERPsessions\erpsim\secrets\erpsim.env` → `ERPSIM_ADMIN_PASSWORD`
- Sim admin and MES logins: `F:\ERPsessions\erpsim\mesbox\mesbox-sim.env` → `MES_ADMIN_EMAIL`, `MES_ADMIN_PASSWORD`, `MES_SAMPLE_PASSWORD`
- Sim API key (for scripts): `F:\ERPsessions\erpsim\secrets\sim-api.env`

### Live (the simulator never writes here)

| What | Address |
|---|---|
| Live ERPNext desk | http://localhost:8000/app |
| Live MES (AppSmith) | http://localhost:8081 |

### Other services of the live demo stack (`comp_demo`), not used by the simulator

| What | Address |
|---|---|
| Metabase | http://localhost:3005 |
| Node-RED | http://localhost:1880 |
| Scheduler | http://localhost:3001 |
| Webhook sink | http://localhost:8088 |

---

## 2. Start everything

Docker Desktop must be running. Then:

```powershell
python sim/erpsim.py up
```
```powershell
python sim/erpsim.py runner-up
```
```powershell
python sim/erpsim.py mes-up
```

1. `up` starts the sim ERPNext (bench, MariaDB, redis) on 8010 and waits until it answers.
2. `runner-up` starts the generator runner. It moves the active session along every 2 s, with no browser or terminal
   open.
3. `mes-up` starts the sim MES on 8082.

Check:

```powershell
python sim/erpsim.py status
```
```powershell
python sim/erpsim.py mes-status
```

bench, db, redis, runner and the MES AppSmith should all be **Up**, bench and runner **(healthy)**.

### After a reboot or a Docker Desktop restart

The live stack and both AppSmith containers come back by themselves. **The sim ERPNext does not**: its bench, db and
redis stay at `Exited (255)`, and the runner restarts over and over (unhealthy) because it cannot reach the database.
Run `python sim/erpsim.py up` and the runner turns healthy again within a minute. Nothing is lost; the data lives in
the volumes.

---

## 3. Run a simulated day

In the sim console, http://sim.localhost:8010/sim-console:

1. **New session**: tick the Work Orders to run, give a title (for example `Day 1`), pick a speed (**60×** = one
   shop-floor hour per minute), press **Create**.
2. **Simulation**: press **Start**. The clock starts at 08:00 on the last working day.
3. **Generator**: keep preset **good_day**, seed **1** (or pick another, below), press **Start generator**.
4. Watch the **Production** card (each Work Order goes IDLE → IN_PRODUCTION → COMPLETED) and the **OEE** card.
5. When every Work Order shows COMPLETED, press **Pause**. Do not press **Stop** or **Reset sim** if you want to keep
   the results.

| Preset | The day it makes |
|---|---|
| `steady` | No breakdowns, no rejects: easy to check by hand |
| `good_day` | Normal day: setups, a few short breakdowns, some rejects |
| `breakdown_prone` | Frequent failures: low Availability |
| `material_starved` | Waits for material: low Availability |
| `quality_problem` | Many rejects: low Quality |

The same preset and seed always give the same day.

From the command line instead of the console:

```powershell
python sim/simsession.py generate --preset good_day --seed 1
```
```powershell
python sim/simsession.py generator
```

`python sim/simsession.py --help` lists every command.

---

## 4. See the OEE in the MES

1. Open http://localhost:8082 (the **sim** MES, not 8081) and sign in.
2. **Plant Dashboard** → **Machines**, and pick the simulated day (**Yesterday** for the last working day).
3. The plant line and the machine tiles show Availability × Performance × Quality = OEE, from the same `mes_oee`
   engine the console uses. The MES counts the whole shift, so its figures are a little lower than the console's
   (the console counts only time with a job running).

---

## 5. Start over

```powershell
python sim/simsession.py reset --stop-active
```

This puts the sim back to the baseline. **Every session and every document made since is deleted.** It takes about
1.5 minutes. Run one reset at a time.

**Reset sim** in the console only *asks* for a reset: the session goes to RESETTING and waits until a watcher on this
computer carries it out. If no watcher is running, it waits forever. Either keep one open in its own terminal before
you press Reset sim:

```powershell
python sim/simsession.py reset-watch
```

or, after pressing it, carry out the waiting reset once:

```powershell
python sim/simsession.py reset-watch --once
```

---

## 6. Shut down

```powershell
python sim/erpsim.py runner-down
```
```powershell
python sim/erpsim.py mes-down
```
```powershell
python sim/erpsim.py down
```

All three keep their data (volumes are never removed). Start again with section 2.

---

## 7. When something is wrong

| What you see | What to do |
|---|---|
| http://sim.localhost:8010 does not load | `python sim/erpsim.py up` (common after a reboot, see section 2) |
| Console **Runner** line says "failing" or "silent" | `python sim/erpsim.py runner-status`; if the db was down, `up` fixes it |
| Console sends you to a login page | Sign in as `Administrator` with `ERPSIM_ADMIN_PASSWORD` |
| Reset sim never finishes (session stuck in RESETTING) | No reset watcher is running: `python sim/simsession.py reset-watch --once` (section 5) |
| "Speed … refused: QueryDeadlockError" | The click met another write. Nothing changed: press it again |
| No Work Orders to tick in **New session** | They were all used. Reset (section 5) |
| MES Plant Dashboard empty or "OEE engine not reachable" | Check you are on **8082**; then `python sim/erpsim.py mes-verify` |
| The sim seems different from the baseline | `python sim/erpsim.py fingerprint --target sim --compare F:\ERPsessions\erpsim\baseline\baseline-fingerprint.json` |

Safety: every `erpsim.py` command refuses to touch the live stack (port 8000, project `comp_demo`).
`python sim/erpsim.py guard-test` proves it.
