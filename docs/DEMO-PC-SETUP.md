# Demo PC: from an outdated checkout to a running simulator

How to get a new computer ready for a showcase: the latest code, the simulator on 8010 and the sim MES on 8082.

**Why not build the simulator on the demo PC?** It can't be built from this repository alone. The bench image is
`FROM comp_demo-bench:v16.61-live`, and its data is a dump of the live `comp_demo` ERPNext
(`F:\ERPNEXT\erpnextcomp_demo`). Neither exists on a new computer. So the simulator is **moved** from the computer
where it already works (the "dev PC"): images, volumes and `ERPSIM_HOME`. Two scripts do it.

All commands are PowerShell, run from the `MES-x-ERPNext` folder.

---

## 0. On the demo PC: install the tools

- **Docker Desktop**, started, with about **25 GB** free on its disk.
- **Git**.
- **Python 3.12 or newer** from python.org, with "Add python.exe to PATH" ticked.
- Internet for the first start: the sim MES downloads AppSmith once (about 2.5 GB).

## 1. On the demo PC: bring the repository up to date

The latest code is on the **`V2`** branch. If you have changes in the old checkout you want to keep, copy them out
first: `git stash` keeps them; `git reset --hard` throws them away.

```powershell
git fetch origin
```
```powershell
git status
```
```powershell
git checkout V2
```
```powershell
git pull origin V2
```
```powershell
git log -1 --oneline
```

The last line should show the same commit as `origin/V2` on GitHub.

> Until these scripts are merged into `V2`, take them from the branch `claude/bold-ptolemy-sb5r5b`
> (`V2` plus this page and `sim/tools/demo-*.ps1`): `git checkout claude/bold-ptolemy-sb5r5b`.

## 2. On the dev PC: pack the simulator

Update the dev PC to the same commit first (step 1), so the image you pack matches the demo PC's code. Then, with a
USB drive or a shared folder as `-Out`:

```powershell
powershell -ExecutionPolicy Bypass -File .\sim\tools\demo-export.ps1 -Out E:\erpsim-transfer
```

- It stops the simulator and the sim MES, packs everything (10 to 20 GB), and starts them again.
- Add `-IncludePublicImages` if the demo PC's internet is slow: it also packs MariaDB, redis and alpine.
- The live stack (`comp_demo`, 8000) is never read or touched.
- The folder holds the sim passwords and API keys (sim-only). Delete it once the demo PC runs.

## 3. On the demo PC: unpack and start

Copy the folder over, then:

```powershell
powershell -ExecutionPolicy Bypass -File .\sim\tools\demo-import.ps1 -From E:\erpsim-transfer
```

It:

1. loads the images and recreates every `erpsim_*` volume with its original labels, so `erpsim.py`'s guards accept
   them;
2. copies `ERPSIM_HOME` to `F:\ERPsessions\erpsim` (or `C:\ERPsessions\erpsim` when there is no F: drive) and saves
   `ERPSIM_HOME` as a user variable;
3. rebuilds `erpsim-bench:v16` from this checkout (about 30 s), so the sim runs the code you just pulled. The
   packed image stays as `erpsim-bench:v16-packed`. Use `-NoRebuild` to skip this;
4. starts the simulator and the sim MES, then runs `status`, `mes-verify` and `simsession.py status`.

It ends with **"The demo PC is ready"** and the addresses. If the demo PC already has an old simulator, it stops
and changes nothing. Run it again with `-Replace` to swap the old one out.

**Open a new terminal afterwards**, so `ERPSIM_HOME` is set there too.

## 4. Before the audience arrives

```powershell
python sim/erpsim.py up
```
```powershell
python sim/erpsim.py mes-up
```
```powershell
python sim/simsession.py status
```

`status` should show `IDLE` and `session_count: 0`. If not, start clean:

```powershell
python sim/simsession.py reset --stop-active
```

Then open, and sign in to each once so the first page loads fast:

| What | Address | Sign in |
|---|---|---|
| Sim console | http://localhost:8010/sim-console | `Administrator` / `ERPSIM_ADMIN_PASSWORD` in `ERPSIM_HOME\secrets\erpsim.env` |
| Sim ERPNext | http://localhost:8010/app | same |
| Sim MES | http://localhost:8082 | `MES_ADMIN_EMAIL` / `MES_ADMIN_PASSWORD` in `ERPSIM_HOME\mesbox\mesbox-sim.env` |

To run the day itself, follow [SIM-CONSOLE-HOWTO.md](SIM-CONSOLE-HOWTO.md) (the default `good_day`, seed 1, gives
the same day every time). For start-up after a reboot and shutdown, see [V2-SIMULATION-GUIDE.md](V2-SIMULATION-GUIDE.md).

## If something fails

| What you see | What to do |
|---|---|
| `Python 3.12 or newer is needed` | Install Python from python.org with "Add to PATH", open a new terminal. |
| `This computer already has erpsim_...` | An old simulator is there. Run the import again with `-Replace`. |
| `erpsim.py build` fails | Run the import again with `-NoRebuild`: the packed image is used. Then repack from a dev PC on the same commit. |
| `mes-verify` fails | `python sim/erpsim.py mes-setup` reinstalls the MES on the sim, then verifies. |
| `volume ... is not labelled` (guard) | The volume was not made by `demo-import.ps1`. Remove it and import again with `-Replace`. |
| http://localhost:8010 does not load | `python sim/erpsim.py up`, and wait for the ping (a few minutes on a first start). |

The live MES box (`start.ps1`, AppSmith on 8081) needs a real ERPNext on 8000 and is not part of the demo set-up.
