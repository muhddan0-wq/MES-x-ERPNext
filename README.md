# MES in a box

> **On the demo PC (live ERPNext, simulator, web MES on 8010, Lowdefy copilot):** one command,
> `powershell -ExecutionPolicy Bypass -File .\setup-all.ps1`. Step by step and links: [docs/SETUP-ALL.md](docs/SETUP-ALL.md).

A shop-floor MES for **ERPNext v16**: work orders, production planning, schedule board, capacity,
workstation queues, shopfloor scanning, machine issues and a plant dashboard. It runs in AppSmith and
connects to any ERPNext v16 site with an API key.

You clone this repository, answer four questions, and it installs itself on your ERPNext and opens the MES.

---

## Quick start (about 10 minutes)

| Step | What you do | Time |
|---|---|---|
| 1 | Prepare ERPNext (below) | 5 min, once |
| 2 | Clone this repository | 1 min |
| 3 | Run the start script and answer the questions | 1 min |
| 4 | Wait while it downloads AppSmith and sets everything up | 5–10 min the first time |
| 5 | Open the link it prints and sign in | done |

---

## 1. Before you start

### On your computer

- **Docker Desktop** (Windows or macOS), or **Docker Engine with the Compose plugin** (Linux).
  Start it and wait until it says it's running.
- **Git**, to clone the repository.
- About **4 GB of free disk space**.

### On your ERPNext site (v16)

Setup checks all of these and stops with a clear message if one is missing.

1. **Switch on Server Scripts.** The MES runs as ERPNext Server Scripts, which are off by default.
   On the ERPNext server, run:

   ```bash
   bench set-config -g server_script_enabled 1
   ```

   Then restart the bench. (In Docker: restart the ERPNext backend container.) You can't do this from
   the ERPNext web page or with an API key.

2. **Set up the plant** in ERPNext, if it isn't there already:
   - a **Company**;
   - a **Plant Floor** (Manufacturing → Plant Floor);
   - **Workstations** with that Plant Floor filled in. Without them, the boards are empty.
   - **Warehouses** for raw materials (stores), work in progress and finished goods.

3. **Create an API key** for a user with the **System Manager** role. Where the **Script Manager**
   role exists, give that user Script Manager too. The Administrator also works.
   - In ERPNext, open **User → (that user) → Settings → API Access → Generate Keys**.
   - Copy the **API Key** and the **API Secret**. The secret is shown only once.

   This admin key is used only to install. Setup creates its own ERPNext user,
   `mes-box-api@mesbox.local`, with only manufacturing roles. The MES uses that user every day.

4. **Choose the MES login.** Use the email of an ERPNext user with Manufacturing rights,
   for example your own. The shopfloor pages send the signed-in email to ERPNext as the operator.

---

## 2. Get the code

```bash
git clone https://github.com/muhddan0-wq/MES-x-ERPNext.git
cd MES-x-ERPNext
```

---

## 3. Start it

**Windows** (PowerShell, in the `MES-x-ERPNext` folder):

```powershell
powershell -ExecutionPolicy Bypass -File .\start.ps1
```

**macOS / Linux:**

```bash
./start.sh
```

The script asks for:

| Question | Example |
|---|---|
| ERPNext address, as you open it in your browser | `http://localhost:8000` or `https://erp.yourcompany.com` |
| ERPNext API key | `a1b2c3d4e5f6g7h` |
| ERPNext API secret (hidden as you type) | |
| MES login email | your ERPNext user's email |
| MES login password (8 or more characters, no `$`) | |

The answers are saved in `.env` in the same folder. Git never uploads that file. Next time, the script
doesn't ask again.

> **ERPNext on the same computer?** Enter `http://localhost:8000` (or your port). The MES containers
> change this to reach your computer, and links in the pages still open `localhost` in your browser.

---

## 4. Wait for setup

The first start downloads AppSmith (about 2.5 GB) and starts it. That takes **5–10 minutes**,
depending on your internet. The script waits for AppSmith's health check, then shows the setup log:

```
Waiting for AppSmith to report healthy (1 to 3 minutes on a first start) ........ healthy after 113s
== Connecting to ERPNext at http://host.docker.internal:8000
ok    signed in as you@company.com; Frappe 16.x, ERPNext 16.x
== Reading the plant from ERPNext
ok    company: Your Company
ok    plant floor: Main Floor
...
== Installing the MES on ERPNext
added DocType MES Material Scan
...
ok    server scripts: 23 added, 0 updated, 0 unchanged
== Calling the MES API with the key AppSmith will use
ok    mes_work_orders
...
== Setting up the MES app in AppSmith (http://localhost:8081)
added app MES (9 pages)
ok    published

========================================================================
MES in a box is ready
  AppSmith:  healthy (http://localhost:8081)
  MES app:   http://localhost:8081/applications/<id>/pages/<id>
  Sign in:   you@company.com (password from .env)
========================================================================
```

Open the **MES app** link. Every later run of the start script checks AppSmith's health again and
prints the same summary, so it's also the quickest way to find the link.

If AppSmith doesn't report healthy within 10 minutes, the script stops and tells you to run
`docker compose logs appsmith`. If it stops with `SETUP STOPPED: ...`, the message says what to fix. Fix it, then run the start
script again. Running it again is always safe. See [Troubleshooting](#troubleshooting).

---

## 5. Use the MES

Open the link and sign in with the email and password you gave. The top bar has the 9 pages:

| Page | What it's for |
|---|---|
| Work Orders | All work orders with status, lateness and progress. Click one to open its detail. |
| New Plan | Plan production for finished goods. Creates the production plan, work orders and job cards. |
| Schedule Board | Job cards on a timeline per workstation. Drag to reschedule. |
| Capacity | Load per workstation against its working hours. |
| Workstation Queue | What's next on each workstation. |
| Shopfloor | Operators scan, issue material, report progress, defects and machine issues. |
| Plant Dashboard | Today's and this week's output, defects, availability and performance. |
| Shopfloor Admin | Assembly workflows and shopfloor settings for supervisors. |

**OEE card on the Plant Dashboard:** it needs the optional `mes_oee` Frappe app (`repos/mes_oee/`)
installed on the ERPNext bench. You can't install a Frappe app with an API key, so MES in a box doesn't
install it. Without it, the card shows "OEE engine not reachable", and the rest of the dashboard works
normally. To get OEE, install the app on the ERPNext server with `bench get-app` and
`bench --site <site> install-app mes_oee` (see `repos/mes_oee/README.md`).

Everything reads and writes your ERPNext directly, and the MES brings no sample data. A new
ERPNext site with no work orders shows empty boards until you plan production.

**Address afterwards:** `http://localhost:8081` (or the `MES_PORT` you set).

---

## Adding people

Each person has one account: an ERPNext user. Their MES login uses the same email and password, and their
ERPNext roles decide what they can do in the MES. The MES checks those roles again on every action.

- **The admin** (`MES_ADMIN_EMAIL`) is one account for both systems. Setup gives it every ERPNext role, makes it
  the AppSmith admin, and sets its ERPNext password to `MES_ADMIN_PASSWORD`.
- **Sample users** (when `MES_SAMPLE_PASSWORD` is set): `mes.operator@example.com` (Manufacturing User),
  `mes.supervisor@example.com` (Manufacturing Manager) and `mes.maintenance@example.com` (Maintenance User).
  Setup creates them on both systems.

To add a real person:

1. In ERPNext, give them an enabled user with the right role:
   - **Manufacturing User**: operators;
   - **Manufacturing Manager**: supervisors;
   - **Maintenance User / Manager**: machine issues.
2. In the MES, click **Share** (top right) and invite them by the **same email** as their ERPNext user, then
   have them set the same password they use for ERPNext. AppSmith's free edition cannot sign people in through
   ERPNext (that is a paid AppSmith feature), so the two passwords are kept the same by hand.

To make the admin and sample users agree again after a password change: `docker compose run --rm setup accounts`.

---

## Everyday commands

Run these in the `MES-x-ERPNext` folder.

Stop the MES:

```powershell
docker compose stop
```

Start it again (seconds):

```powershell
docker compose start
```

Re-run setup, for example after changing `.env` or pulling a newer version of this repository:

```powershell
powershell -ExecutionPolicy Bypass -File .\start.ps1
```

Change the ERPNext address or key (asks the questions again):

```powershell
powershell -ExecutionPolicy Bypass -File .\start.ps1 -Reconfigure
```

On macOS / Linux use `./start.sh` and `./start.sh --reconfigure`.

Check an ERPNext site without changing anything:

```powershell
docker compose run --rm setup check
```

Update to the latest version of this repository:

```powershell
git pull
```

```powershell
powershell -ExecutionPolicy Bypass -File .\start.ps1
```

Setup updates the scripts on ERPNext and reloads the app.

Remove the MES from this computer:

```powershell
docker compose down -v
```

This deletes the AppSmith data and logins on this computer. ERPNext and its data are not touched.
The MES scripts and DocTypes stay on the ERPNext site.

---

## Settings (`.env`)

The start script fills in the first five. Everything else is optional.

| Setting | Meaning |
|---|---|
| `ERPNEXT_URL` | ERPNext address as your browser opens it |
| `ERPNEXT_API_KEY`, `ERPNEXT_API_SECRET` | Admin API key, used to install |
| `MES_ADMIN_EMAIL`, `MES_ADMIN_PASSWORD` | The one admin login for both ERPNext and the MES: every ERPNext role, AppSmith admin |
| `MES_SAMPLE_PASSWORD` | Optional. Adds the sample users `mes.operator@`, `mes.supervisor@` and `mes.maintenance@example.com` to both |
| `MES_PORT` | Port of the MES on this computer (default `8081`) |
| `MES_COMPANY`, `MES_PLANT_FLOOR` | Which company and plant floor to run. Blank: setup picks the only one, or asks you to choose. |
| `MES_WH_STORES`, `MES_WH_WIP`, `MES_WH_FG` | Store, work-in-progress and finished-goods warehouses. Blank: read from ERPNext. |
| `MES_BRAND` | Name shown as the logo on the dashboards (default: the company name) |
| `MES_SITE_PREFIX` | Planning counts only BOM operations whose Workstation Type starts with this (blank = all) |
| `MES_HORIZON_DAYS` | How far ahead the planner looks (default 60) |
| `MES_EMPLOYEE_COMPANIES` | Extra companies whose Employees may badge in, comma separated |
| `ERPNEXT_SITE_NAME` | Only if one ERPNext server hosts several sites and the address alone doesn't pick yours |
| `ERPNEXT_INTERNAL_URL` | Only if the containers must reach ERPNext at a different address than your browser |
| `MES_API_USER` | `dedicated` (default): the MES uses its own low-permission user. `same`: it uses the key above. |
| `HOST_GATEWAY_IP` | How containers reach this computer. The start script sets it. |

After changing `.env`, run the start script again.

---

## Troubleshooting

| Message or symptom | Fix |
|---|---|
| `Docker is not running` | Start Docker Desktop and wait until it says it's running. |
| `Set ERPNEXT_URL, ERPNEXT_API_KEY ...` | You ran `docker compose up` without a `.env`. Use the start script, or copy `.env.example` to `.env` and fill it in. |
| `ERPNext rejected the API key and secret` | Generate the keys again in ERPNext and enter both. The secret is shown only once. |
| `Cannot reach ERPNext` | Check the address opens in your browser. On a Linux server, use `./start.sh` so `HOST_GATEWAY_IP` is set correctly. |
| `Server Scripts are switched off` | Run `bench set-config -g server_script_enabled 1` on the ERPNext server, restart it, and start again. |
| `may not write Server Scripts` | Give the key's user the **Script Manager** and **System Manager** roles, or use the Administrator's key. |
| `Several Plant Floors found` / `Set MES_WH_...` | Copy the name it lists into `.env` (`MES_PLANT_FLOOR`, `MES_WH_STORES`, ...) and start again. |
| `no Workstation has Plant Floor = ...` (warning) | In ERPNext, set the Plant Floor on your Workstations. Otherwise the boards are empty. |
| `AppSmith already has an admin` | `.env` has a different login from the one created on the first start. Put the original back, or run `docker compose down -v` to start fresh. |
| Shopfloor says "not an active ERPNext user" or "no shopfloor role" | Sign in to the MES with an email that is an ERPNext user with a Manufacturing or Maintenance role. |
| "Host not allowed." in the app | Run `docker compose exec appsmith grep host.docker.internal /etc/hosts`. It must show one IPv4 line. If not, fix `HOST_GATEWAY_IP` in `.env`. |
| Every page says `Failed to get method for command mes_... with 'mes_...'`, or "The MES is not installed on this ERPNext site" | The MES Server Scripts are not on the ERPNext site the app calls. This happens when `appsmith/app/MES_TEST.json` is imported into AppSmith by hand. Run the start script instead: it installs the scripts, checks that every one is registered, and imports the app. If you set up AppSmith yourself, delete the hand-imported app first. If the ERPNext site was reset or replaced, run the start script again. |
| Only the OEE card says `mes_oee_dashboard` is missing | Expected without the optional `mes_oee` app. See the OEE note under "Use the MES". |
| Page looks blank for a moment | The first load after a start takes a few seconds. Refresh once. |

To see the full setup log again:

```powershell
docker compose logs setup
```

---

## What's in this repository

| Part | Where |
|---|---|
| Start scripts | `start.ps1`, `start.sh` |
| Containers | `docker-compose.yml`: AppSmith `appsmith-ce:v2.7.2`, pinned by digest, plus the setup job |
| The MES app (9 pages) | `appsmith/app/MES_TEST.json` |
| ERPNext server scripts (23 `mes_*` APIs) | `box/erpnext/server_scripts/`, with their origin in `box/erpnext/SOURCE.md` |
| MES DocTypes, custom fields and roles | `box/setup/mes_schema.py` |
| Setup program | `box/setup/mesbox.py` (Python standard library only) |

Nothing has to be copied from another computer. The only download is the public AppSmith image.

**Supported:** ERPNext and Frappe **v16**. Other versions are untested.

### Other folders (not needed to run the MES)

- `appsmith/`: the developer AppSmith setup, with data stored on the host, plus page tests. Don't
  install from there: importing `MES_TEST.json` by hand leaves ERPNext without the MES scripts.
- `repos/mes_oee/`: the OEE engine. The app doesn't use it yet.
- `sim/`: a disposable ERPNext copy used for testing. It needs a locally built image.
