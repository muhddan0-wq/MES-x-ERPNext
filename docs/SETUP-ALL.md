# Setting up everything on this PC

Everything this demo runs, how to bring it up, and the links. The short way is one command (step 3); the steps around it
say what that command does and how to do each part by hand.

| What | Link | Runs in |
|---|---|---|
| Live ERPNext | http://localhost:8000/app | Docker (`comp_demo`) |
| Simulator ERPNext | http://localhost:8010/app | Docker (`erpsim`) |
| Sim console | http://localhost:8010/sim-console | inside the simulator |
| **MES** (web MES, on the simulator) | http://localhost:8010/mes/ | inside the simulator (app `mes_web`) |
| MES Plant Dashboard | http://localhost:8010/mes/plant-dashboard | inside the simulator |
| Lowdefy copilot | http://localhost:3011 | Node on Windows |
| Copilot camera scanner | http://127.0.0.1:4010/scanner | Node on Windows |

The MES on 8010 reads and writes the simulator's ERPNext on 8010, the same site the sim console drives. The AppSmith
MES (8081 live, 8082 sim) is no longer used: Docker has about 2 GB on this PC and the web MES replaces it. Its data
volumes are kept; `setup-all.ps1 -WithLiveAppSmith` brings the 8081 one back.

Lowdefy copilot reads the **live** ERPNext (8000), not the simulator.

## 1. Before you start

- Docker Desktop, Python 3, Node.js 20 or newer, Git. All are installed on this PC.
- The PC has 8 GB of memory. Close what you do not need (browser tabs, VS Code windows) before starting: when Windows
  runs out, Docker freezes (see Troubleshooting).
- The simulator's settings and secrets live outside git in `C:\Users\Admin\erpsim` (the scripts find it; on the
  original PC it was `F:\ERPsessions\erpsim`).

## 2. Start Docker

Open **Docker Desktop** and wait until it says **Engine running**. (`setup-all.ps1` also starts it if it is closed.)

## 3. One command for everything

In PowerShell:

```powershell
cd C:\Users\Admin\ERPNext-Demo\MES-x-ERPNext
```

```powershell
powershell -ExecutionPolicy Bypass -File .\setup-all.ps1
```

It is safe to run again at any time; each step checks first and only does what is missing. It:

1. checks Docker answers (starts Docker Desktop if needed);
2. starts the live ERPNext containers (8000);
3. makes sure the AppSmith MES is off (removes the 8081 container, keeps its volume);
4. starts the simulator (8010), gives its API user the Simulation Manager role, installs the web MES if the site does
   not have it, and verifies it (all pages load signed in, no secrets in them, sign-in required);
5. starts Lowdefy copilot in its own minimised PowerShell window (close that window to stop it);
6. checks every link and prints the table above with `[ up ]` / `[DOWN]`, plus where each password is kept.

Everything it prints is also in `setup-all.log`. Options: `-SkipCopilot`, `-SkipSim`, `-WithLiveAppSmith`,
`-RebuildSimImage`.

## 4. The same by hand

**Live ERPNext (8000)**

```powershell
docker start comp_demo-db-1 comp_demo-redis-cache-1 comp_demo-redis-queue-1 comp_demo-bench-1
```

**Simulator and the MES (8010)**

```powershell
$env:ERPSIM_HOME = "C:\Users\Admin\erpsim"
```

```powershell
python sim/erpsim.py up
```

```powershell
python sim/erpsim.py ensure-sim
```

`ensure-sim` restores the API user's role and installs the web MES when the site lacks it. To check the MES:

```powershell
python sim/erpsim.py mes-web-verify --no-browser
```

**Lowdefy copilot (3011)**, in its own PowerShell window (it keeps running):

```powershell
cd C:\Users\Admin\ERPNext-Demo\erpnext-v16-integrations-demo\erpnext-copilot
```

```powershell
powershell -ExecutionPolicy Bypass -File .\start.ps1
```

The first start downloads Lowdefy 7.1.0 with `npx` (internet needed, a few minutes). Open http://localhost:3011.
Ctrl+C stops Lowdefy; the helper on 4010 keeps running until its `node` process ends or the PC restarts.

## 5. Sign in

| Where | User | Password kept in |
|---|---|---|
| Simulator ERPNext and sim console | `Administrator` | `ERPSIM_ADMIN_PASSWORD` in `C:\Users\Admin\erpsim\secrets\erpsim.env` |
| MES on 8010 | `MES_ADMIN_EMAIL` (sim.supervisor@example.com) | `MES_ADMIN_PASSWORD` in `C:\Users\Admin\erpsim\mesbox\mesbox-sim.env` |
| Live ERPNext | your ERPNext login | |
| Lowdefy copilot | no sign-in | it uses the API token in `erpnext-copilot\.env` |

The MES and the sim console are the same site, so one sign-in covers both.

## 6. Run a simulated day

From the sim console (http://localhost:8010/sim-console): tick Work Orders, pick a speed (1 = real time, 60 = one
hour per minute), Create, Start, then Start generator. The bar under the console's title opens the MES pages (Plant
Dashboard, Work Orders, Shopfloor, Workstation Queue, Schedule Board) and the ERPNext desk. With a session started at
the real time, the Plant Dashboard's **Today** shows it live.

From the command line, for example 20 Work Orders at real time:

```powershell
python sim/simsession.py options
```

```powershell
python sim/simsession.py create --wo MFG-WO-2026-00203 --wo MFG-WO-2026-00204 --speed 1 --title "Heavy day"
```

```powershell
python sim/simsession.py start <SIMULATION-ID>
```

```powershell
python sim/simsession.py generate --preset good_day --seed 7
```

The runner container moves the day along every 2 seconds, with or without a browser open.

## 7. Start the simulator again from clean

```powershell
python sim/simsession.py reset --stop-active
```

This restores the baseline: **every session and its documents are deleted** (simulator only; the live ERPNext is never
touched). The baseline includes the web MES, so the MES pages stay. As a safety net the reset also re-checks the API
user's role and reinstalls the web MES if a baseline without it is ever restored. After changing the simulator on
purpose, save it as the new baseline with `python sim/erpsim.py snapshot`.

## Troubleshooting

- **Docker does not answer / the sites stop responding.** Windows ran out of memory and Docker's VM froze. Restart the
  PC (quickest), or run `wsl --shutdown`, quit and reopen Docker Desktop and wait for Engine running. Then run
  `setup-all.ps1` again.
- **`/mes/...` says page not found.** The site has no web MES (a baseline from before it). Run
  `python sim/erpsim.py ensure-sim`.
- **`simsession.py` says "sim API refused: HTTP 403".** The API user lost its role. Run
  `python sim/erpsim.py ensure-sim`.
- **Lowdefy does not open.** Look at its minimised PowerShell window; the helper's logs are in
  `erpnext-copilot\data\api.log` and `api.err.log`.
