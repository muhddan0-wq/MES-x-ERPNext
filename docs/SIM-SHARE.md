# Installing the simulator on another computer

The simulator cannot be built from git alone. Its Docker image is built on top of the owner's live ERPNext image,
and its data is a copy of the owner's ERPNext. So the owner packs both into a **bundle folder**, which is shared
outside git (Google Drive, USB). Together with this repo, the bundle is all another computer needs.

## What is in the bundle

| File | Size (about) | What |
|---|---|---|
| `erpsim-bench-v16.tar.gz` | 2 GB | The sim's Docker image (ERPNext v16 and the sim apps), built from this repo's code |
| `baseline/database.sql.gz` | 60 MB | The sim's starting data: items, BOMs, workstations, customers, suppliers, work orders |
| `baseline/public-files.tar`, `baseline/private-files.tar` | 8 MB | Attachments |
| `bundle.json` | small | Checksums, and the repo commit the image was built from |

The bundle contains **no passwords or keys**. The export leaves out every password hash and encrypted secret, the
sessions, the webhook headers and request logs, and the access, activity and error logs. The import generates a new
Administrator password, a new API key and a new encryption key.

The data is still a copy of a real company's manufacturing records. Share the bundle only with people the owner
agrees to share it with, and do not commit it to git.

## For the owner: making a bundle

From the repo folder, with the sim stack set up (`python sim/erpsim.py status` shows it):

```powershell
python sim/erpsim.py export-bundle
```

This takes about 10 minutes. It builds the image `erpsim-bench:v16-share` from this checkout's sim apps (your own
`erpsim-bench:v16` is not changed), saves it, copies the baseline without the rows listed above, and writes
everything to `F:\ERPsessions\erpsim\share\erpsim-bundle-<date>`. Upload that whole folder.

Make the bundle from the same branch your friend clones (V2), so the code and the image match.

## For the friend: installing

### 1. What you need

- **Docker Desktop**, running, with at least 8 GB of memory for Docker and 25 GB of free disk.
- **Python 3.11 or newer** (`python --version`).
- **Git**.
- Ports **8010** and **8082** free.

### 2. Get the code

```powershell
git clone -b V2 https://github.com/muhddan0-wq/MES-x-ERPNext.git
```
```powershell
cd MES-x-ERPNext
```

### 3. Get the bundle

Download the bundle folder from Google Drive. Drive downloads a folder as one or more zip files: unzip them all into
one folder, for example `C:\erpsim-bundle`, so that it holds `bundle.json`, `erpsim-bench-v16.tar.gz` and
`baseline\`.

### 4. Install

```powershell
python sim/erpsim.py import-bundle C:\erpsim-bundle
```

This takes 20 to 40 minutes. It checks the files, loads the image, creates the sim site from the baseline,
generates new passwords and keys, updates the database to the image's code, and saves the result as the baseline
that a reset returns to. If a checksum differs, the download is incomplete: download that file again.

Your settings and passwords are written to `%USERPROFILE%\erpsim` (on Mac or Linux, `~/erpsim`). To put them
somewhere else, set `ERPSIM_HOME` before the import and keep it set afterwards.

### 5. Start the generator and open the console

```powershell
python sim/erpsim.py runner-up
```

Open <http://sim.localhost:8010/sim-console> and sign in as `Administrator`. The password is
`ERPSIM_ADMIN_PASSWORD` in `%USERPROFILE%\erpsim\secrets\erpsim.env`. If `sim.localhost` does not open in your
browser, use <http://localhost:8010/sim-console> instead.

From here, [SIM-CONSOLE-HOWTO.md](SIM-CONSOLE-HOWTO.md) shows how to run a simulated day.

### 6. Optional: the MES on the simulator (port 8082)

```powershell
python sim/erpsim.py mes-init
```
```powershell
python sim/erpsim.py mes-up
```
```powershell
python sim/erpsim.py mes-setup
```
```powershell
python sim/erpsim.py mes-accounts
```

Then open <http://localhost:8082> and sign in with `MES_ADMIN_EMAIL` and `MES_ADMIN_PASSWORD` from
`%USERPROFILE%\erpsim\mesbox\mesbox-sim.env`.

### 7. Every day, and after a restart

Docker Desktop must be running. The sim does not start by itself after a reboot:

```powershell
python sim/erpsim.py up
```
```powershell
python sim/erpsim.py runner-up
```
```powershell
python sim/erpsim.py mes-up
```

The **Reset sim** button in the console needs a reset watcher running in a terminal:
`python sim/simsession.py reset-watch`. Everything else is in
[V2-SIMULATION-GUIDE.md](V2-SIMULATION-GUIDE.md).

## If something goes wrong

| What you see | What to do |
|---|---|
| `a sim site is already installed here` | It is already installed: use `up`. To install again from scratch, add `--force`. |
| `checksum differs` | That file did not download completely. Download it again. |
| `port is already allocated` | Something else uses 8010 or 8082. Stop it, then run the command again. |
| The import stops at `migrate failed` | Send the last lines of the output to the owner. |
| Docker runs out of memory or disk | Give Docker Desktop more in its Settings, Resources. |
