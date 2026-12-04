# Setup: MES in a box and the OEE app, step by step

This is the one place to start if you are setting up the MES for the first time. It puts together
two parts that live in this repository:

| Part | What it is | Needed for |
|---|---|---|
| **A. MES in a box** | AppSmith front end, plus `mes_*` Server Scripts and DocTypes installed on ERPNext by the start script | Every MES page (work orders, planning, shopfloor, dashboard) |
| **B. `mes_oee` app** | A Frappe app installed on the ERPNext bench, with the OEE engine | The OEE numbers on the Plant Dashboard. Optional. |

Do **A** first. Then do **B** if you want OEE. The simulator (`sim/`) is a separate test copy of
ERPNext and is not needed for either part.

For what each page does and the full settings list, see the [root README](../README.md). This page
adds the steps that are easy to miss.

---

## 0. Before you start

Check these first. Most failed installs trace back to one of them.

- [ ] **ERPNext v16** is running and you can open it in a browser. Other versions are untested.
- [ ] You have an **admin API key and secret** from ERPNext. Use a user with the **System Manager** and
      **Script Manager** roles, or the Administrator. The secret is shown only once, so copy it then.
- [ ] **Server Scripts are switched on** on the ERPNext server. This is off by default:

  ```bash
  bench set-config -g server_script_enabled 1
  ```

  Then restart the ERPNext backend. You cannot do this from the ERPNext web page.
- [ ] The **plant is set up** in ERPNext: a Company, a Plant Floor, and Workstations with that Plant Floor
      filled in. Without a Plant Floor on the workstations, the boards are empty.
- [ ] On your own computer: **Docker Desktop** (Windows or macOS) or Docker Engine with the Compose
      plugin (Linux), **Git**, and about **4 GB** of free disk.

---

## Part A: MES in a box

### A1. Get the code

```powershell
git clone https://github.com/muhddan0-wq/MES-x-ERPNext.git
cd MES-x-ERPNext
```

### A2. Run the start script

Windows, in the `MES-x-ERPNext` folder:

```powershell
powershell -ExecutionPolicy Bypass -File .\start.ps1
```

macOS or Linux:

```bash
./start.sh
```

It asks five questions:

| Question | Example |
|---|---|
| ERPNext address, as you open it in a browser | `http://localhost:8000` |
| ERPNext API key | from step 0 |
| ERPNext API secret (hidden as you type) | from step 0 |
| MES login email | an ERPNext user with Manufacturing rights, for example your own |
| MES login password (8+ characters, no `$`) | choose one |

The answers are saved to `.env`. Git ignores that file, so it is never uploaded. Do not share it.

If ERPNext runs on the **same computer**, use `http://localhost:8000` (or your port). The containers
translate that for themselves.

### A3. Wait for the first start

The first run downloads AppSmith (about 2.5 GB). That takes 5 to 10 minutes. The script waits for
AppSmith to report healthy, then installs the ERPNext side, then sets up the app. It ends with:

```
MES in a box is ready
  AppSmith:  healthy (http://localhost:8081)
  MES app:   http://localhost:8081/applications/<id>/pages/<id>
```

Open the **MES app** link and sign in. Running the start script again is always safe. It prints the same
summary and fixes what it can.

### A4. Check it

```powershell
docker compose run --rm setup check
```

This reads ERPNext and reports problems without changing anything.

---

## Part B: the `mes_oee` app (OEE on the Plant Dashboard)

Part B changes the ERPNext server itself. The start script in Part A **does not** install it, because a
Frappe app cannot be installed with an API key. Someone with access to the ERPNext server has to do
these steps once.

The app lives in `repos/mes_oee/`. It needs ERPNext v15 or v16. The steps below use v16.

### B1. Find the bench

Your ERPNext runs either as a **bench on Linux** or as **Docker containers**. The commands differ.

- **Docker (containers):** find the backend container's name:

  ```powershell
  docker ps --format "{{.Names}}" | findstr -i backend
  ```

  The name is shown below as `<backend>`. The bench folder inside it is `/home/frappe/frappe-bench`.
- **Bench on Linux:** the bench folder is `frappe-bench`, usually in your user's home folder.

The steps below show Docker. For a Linux bench, the same commands run from inside `frappe-bench`
without `docker exec`.

### B2. Copy the app in

From the `MES-x-ERPNext` folder:

```powershell
docker cp repos\mes_oee <backend>:/home/frappe/frappe-bench/apps/mes_oee
docker exec -u root <backend> chown -R frappe:frappe /home/frappe/frappe-bench/apps/mes_oee
```

Linux bench, instead:

```bash
cd frappe-bench
bench get-app --soft-link /path/to/MES-x-ERPNext/repos/mes_oee
```

### B3. Register and install the Python package

Docker:

```powershell
docker exec -u frappe <backend> bash -c "cd /home/frappe/frappe-bench && ./env/bin/pip install -e apps/mes_oee && (grep -qx mes_oee sites/apps.txt || echo mes_oee >> sites/apps.txt)"
```

Linux bench: `./env/bin/pip install -e apps/mes_oee`, then add the line `mes_oee` to `sites/apps.txt` if it
is not there.

### B4. Install the app on your site

Replace `<site>` with your site name (the folder name under `sites/`, often the same as the address):

```bash
bench --site <site> install-app mes_oee
bench --site <site> migrate
```

In Docker, prefix each line with `docker exec -u frappe <backend>` and run them from the bench folder.

### B5. Restart

```powershell
docker restart <backend>
```

Restart the worker container as well if you run one. On a Linux bench, `bench restart`.

### B6. Check it

```bash
bench --site <site> list-apps                 # mes_oee should be listed
bench --site <site> execute mes_oee.install.ensure_scripts
```

The second command creates or refreshes two API Server Scripts, `mes_oee_dashboard` and
`mes_oee_board`. You can see them in ERPNext under **Server Script**. Both must be **enabled**.

Then test the API with your API key:

```bash
curl -s -X POST -H "Authorization: token <key>:<secret>" -H "Content-Type: application/json" \
  -d '{"days": 1}' http://localhost:8000/api/method/mes_oee_dashboard
```

A JSON reply with `plant` and `stations` means it works. On a day with no job card time logs, the
figures show `null`, and that is expected. The `issues` list says why.

### B7. Set up the data ERPNext needs for OEE

OEE uses data you enter in ERPNext. Without it the numbers are empty.

1. **Workstation → Working Hours** on every machine. These are the planned production windows. Gaps
   between rows count as breaks. A workstation without working hours uses **OEE Settings → Default
   Shift**, or is skipped if that is empty.
2. **OEE Cycle Standard** for each workstation and item: the ideal seconds per unit. Without one,
   Performance uses the BOM operation time when **OEE Settings → Use BOM Operation Time** is ticked
   (the default). Otherwise Performance shows `null`.
3. **OEE Downtime Rule** for each planned stop reason, for example "No Work Scheduled", or "Changeover"
   with an allowance of 15 minutes. A stop reason with no rule counts as a loss.

---

## Troubleshooting

| What you see | What to do |
|---|---|
| `Server Scripts are switched off` (MES in a box) | Run `bench set-config -g server_script_enabled 1` on the ERPNext server, restart it, then run the start script again. |
| `may not write Server Scripts` | Give the API key's user the **Script Manager** and **System Manager** roles, or use the Administrator's key. |
| Every MES page says `Failed to get method for command mes_...` | The `mes_*` Server Scripts are missing on the ERPNext site. Run the start script again. Do **not** import `appsmith/app/MES_TEST.json` by hand; that leaves ERPNext without the scripts. |
| `Several Plant Floors found` | Copy the name it lists into `.env` as `MES_PLANT_FLOOR`, then run the start script again. |
| Dashboard boards are empty | Set the **Plant Floor** on each Workstation in ERPNext. |
| The OEE card says "OEE engine not reachable" or `mes_oee_dashboard` is missing | `mes_oee` is not installed on the ERPNext site, or the Server Scripts were not created. Redo B3 to B6. |
| `ModuleNotFoundError: mes_oee` or `install-app` says the app is not found | The app folder is not in `apps/` or `sites/apps.txt` does not list it. Redo B2 and B3. |
| OEE is `null` everywhere | No Job Card time logs for that day, or no Working Hours. See B7. |
| Performance is `null` only | No OEE Cycle Standard, and BOM operation time is not used. See B7. |
| Performance above 100 % | The ideal cycle time is probably too slow. Correct the OEE Cycle Standard. The issue is shown in the `issues` list. |
| `AppSmith already has an admin` | `.env` has a different login from the first start. Put the original back, or run `docker compose down -v` to start fresh (this deletes AppSmith's data on this computer only). |
| `Host not allowed.` in the app | Run `docker compose exec appsmith grep host.docker.internal /etc/hosts`. It should show one IPv4 line. If not, fix `HOST_GATEWAY_IP` in `.env`. |
| The app stops working after you rebuild or replace the ERPNext container | A new container image does not contain the copied app. Redo B2 to B5. The data in the site is kept. |

To see the full MES setup log again: `docker compose logs setup`.

---

## Notes for whoever maintains this

- **The start script does not install `mes_oee`.** That is deliberate. It is a Frappe app and needs a
  bench-level install. This page is the way to do it by hand.
- **Part B has not been run end to end on a clean ERPNext server yet.** The steps follow the app's
  own README and install code. Please record what you find, and fix this page if a step differs.
- **The app's own tests** are in `repos/mes_oee/tests`. The README there shows `/tmp/...` paths, which do
  not exist on Windows. Use a path such as `%TEMP%\oee-demo.json` instead.
- **Never commit `.env`.** It holds the API secret and the AppSmith password.
