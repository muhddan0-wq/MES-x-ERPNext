# AppSmith MES: data on the host

> **Installing the MES on a new computer? Don't use this folder.** Run the start script in the
> repository root (`start.ps1` on Windows, `start.sh` on macOS/Linux; see the root `README.md`).
> It installs the MES Server Scripts and DocTypes on ERPNext, then imports this app into AppSmith
> with the datasource filled in. Importing `app/MES_TEST.json` into AppSmith by hand skips the
> ERPNext half, and every page then fails with
> `Failed to get method for command mes_... with 'mes_...'`.
>
> This folder is the developer setup: AppSmith data kept on the host, and the page tests.

The MES app (http://localhost:8081, application `6b052824bf901dfb3528487d`)
keeps all its state in `/appsmith-stacks`. `docker-compose.yml` bind-mounts that
path to `appsmith/appsmith-data/` in this repository, so the data survives
container restarts, Docker restarts and container recreation.

`appsmith-data/`, backups and `.env` are git-ignored. Do not commit them:
`appsmith-data/configuration/docker.env` holds the encryption salt and password
for every saved datasource credential.

## One-time migration from the existing container

Run from this `appsmith/` folder. Nothing below deletes the old container or
its volume. It is stopped and renamed so you can roll back.

1. Inspect the current container. Note its name, image, ports and `APPSMITH_*`
   env vars:

   ```bash
   docker ps -a --filter publish=8081
   docker inspect <old-name> --format '{{.Config.Image}}'
   docker inspect <old-name> --format '{{json .Mounts}}'
   docker inspect <old-name> --format '{{range .Config.Env}}{{println .}}{{end}}' | grep '^APPSMITH_'
   ```

2. Create `appsmith/.env` (git-ignored) holding the exact image and any
   `APPSMITH_*` lines from step 1:

   ```
   APPSMITH_IMAGE=appsmith/appsmith-ce:<same tag as the old container>
   ```

3. Stop the old container and keep it under a new name. This frees the name and
   port 8081:

   ```bash
   docker stop <old-name>
   docker rename <old-name> appsmith-old
   ```

4. Back up `/appsmith-stacks` to a tarball outside the repository. This works
   whether the old container used a named volume, an anonymous volume or a bind
   mount:

   ```bash
   docker run --rm --volumes-from appsmith-old -v "$PWD/../..":/out alpine \
     tar czf /out/appsmith-backup-$(date +%Y%m%d).tgz -C /appsmith-stacks .
   ```

   PowerShell: replace `"$PWD/../.."` with `"${PWD}\..\.."` and
   `$(date +%Y%m%d)` with `$(Get-Date -Format yyyyMMdd)`.

5. Restore the backup into the host folder. This also checks that the backup is
   readable:

   ```bash
   mkdir appsmith-data
   docker run --rm -v "$PWD/../..":/in -v "$PWD/appsmith-data":/dst alpine \
     tar xzf /in/appsmith-backup-<date>.tgz -C /dst
   ```

6. Start the new container and wait for it to report healthy (1 to 3 minutes):

   ```bash
   docker compose -p mes_appsmith up -d
   docker compose -p mes_appsmith ps
   ```

   If `up -d` hangs on Windows Docker Desktop, run
   `docker compose -p mes_appsmith create` and then
   `docker compose -p mes_appsmith start`.

7. Verify: open
   http://localhost:8081/applications/6b052824bf901dfb3528487d/pages/6b065bcabf901dfb352848ca
   and check that the pages and data are there. Then restart the container and
   check again:

   ```bash
   docker compose -p mes_appsmith restart
   ```

**Roll back:** `docker compose -p mes_appsmith stop`, then
`docker start appsmith-old`.

**Clean up:** once the new container has been running correctly for a while,
you can remove `appsmith-old` and its volume. This is irreversible, so keep the
tarball.

## Backing up the data folder

Stop the container first so the embedded MongoDB is consistent, archive the
folder, then start the container again. On Linux the files are owned by root,
so the `tar` line may need `sudo`:

```bash
docker compose -p mes_appsmith stop
tar czf ../../appsmith-backup-$(date +%Y%m%d).tgz -C appsmith-data .
docker compose -p mes_appsmith start
```

For a backup without downtime, use AppSmith's own tool:
`docker exec mes-appsmith appsmithctl backup`. It writes the backup to
`appsmith-data/data/backup/`.

To restore, stop the container, empty `appsmith-data/`, extract the tarball
into it and start the container again.

## Application export (`app/MES_TEST.json`)

AppSmith export of the **MES TEST** application: 9 pages (Work Orders, Work Order
Detail, New Plan, Schedule Board, Capacity, Workstation Queue, Shopfloor, Plant
Dashboard, Shopfloor Admin), one REST datasource `ERPNext` and one `Erp` query
per page.

**The ERPNext API key is removed.** The datasource's `Authorization` header reads
`token <ERPNEXT_API_KEY>:<ERPNEXT_API_SECRET>`. After importing, open
**Datasources → ERPNext** in AppSmith and enter the real
`token <key>:<secret>`. Never commit a re-export without removing it again.

**Import by hand (developers only):** AppSmith home → **Create new → Import** →
choose `MES_TEST.json`. The datasource points at `http://host.docker.internal:8000`
(ERPNext on the host). This imports the AppSmith half only. The ERPNext site must
already have the MES Server Scripts, or every call fails with
`Failed to get method for command mes_...`. To put them on a site, run
`docker compose run --rm setup` in the repository root, with a `.env` filled in.

**ERPNext half:** each page is a custom widget that calls ERPNext as
`POST /api/method/mes_*`. The page's `onCall` handler blocks any other path.
Those methods are Frappe **API Server Scripts**. Their source is in
`box/erpnext/server_scripts/`, and `box/setup/mesbox.py` installs them:

`mes_work_orders`, `mes_work_order_detail`, `mes_work_order_action`,
`mes_create_plan`, `mes_schedule_board`, `mes_reschedule_job_card`,
`mes_workstation_load`, `mes_workstation_queue`, `mes_sf_jobs`, `mes_sf_job`,
`mes_sf_scan`, `mes_sf_badge`, `mes_sf_progress`, `mes_sf_defect`,
`mes_sf_issue`, `mes_sf_machine_issue`, `mes_sf_dashboard`, `mes_sf_admin`,
`mes_wf_discover`, `mes_wf_workflow`

The exception is `mes_oee_dashboard`, which the `mes_oee` app in this repository
installs (below).

**OEE status: the Plant Dashboard's Availability, Performance, Quality and OEE
come from the `mes_oee` engine** (`repos/mes_oee`, a Frappe app). The page makes
two independent calls every 30 seconds:

| Call | Supplies |
| --- | --- |
| `mes_sf_dashboard` (Server Script, `box/erpnext/server_scripts/`) | complete / plan / defects, units per hour, station tiles, event feed, defect-report charts |
| `mes_oee_dashboard` → `mes_oee.api.get_oee` | the OEE card (plant figure, A × P × Q, per-station table, data-quality flags), the A / P / Q figures, the availability-by-station chart and the availability-loss pareto |

If `mes_oee_dashboard` fails, the four figures show "–" with the error and the
rest of the page still works. The page never computes OEE itself and does not
fall back to the old `mes_sf_dashboard` percentages.

**Why a Server Script wrapper and not a wider allowlist.** Every page's `onCall`
handler only lets through paths matching `^/api/method/mes_[a-z_]+$`, so the
widget cannot call the dotted `/api/method/mes_oee.api.get_oee`. Rather than
widen that security check (it is repeated in all 9 pages, and the widget runs
with the datasource's API key), the `mes_oee` app installs an API Server Script
named `mes_oee_dashboard` that forwards to the whitelisted method with
`frappe.call` (available in the Server Script sandbox; it runs the method with
the caller's permissions). The script's source is
`repos/mes_oee/mes_oee/server_scripts/mes_oee_dashboard.py`; `bench migrate`
creates or refreshes it. If you would rather widen the regex, change the
Plant Dashboard's `onCall` to `^/api/method/(mes_[a-z_]+|mes_oee\.api\.[a-z_]+)$`
and call `mes_oee.api.get_oee` directly.

Definitions now on the cards (the engine's, recorded in
`docs/OEE-ARCHITECTURE-ASSESSMENT.md` section 8):

| Figure | Before (`mes_sf_dashboard`) | Now (`mes_oee` engine) |
| --- | --- | --- |
| Availability | share of shift time machines were not stalled or down | operating time ÷ planned production time (Workstation working hours minus breaks and planned downtime) |
| Performance | units done vs units expected by now on the plan | ideal cycle time × units made ÷ operating time |
| Quality | good / (good + defective) reports | good ÷ total units (Job Card completed qty vs completed + process loss) |
| OEE | not shown | A × P × Q |

"Plan: done vs expected by now" is still shown, under the units-per-hour chart,
because it is plan attainment, not Performance.

To change the widget, edit `tools/plant_dashboard.js` / `tools/plant_dashboard_oee.css`
and run `python3 appsmith/tools/update_plant_dashboard.py`; it writes all four
copies (srcDoc and uncompiledSrcDoc, edit and published page) into the export.

![Plant Dashboard with engine figures](screenshots/plant-dashboard-oee.png)

After re-importing the export: install the `mes_oee` app on the bench (see
`repos/mes_oee/README.md`), check the Server Script `mes_oee_dashboard` exists,
then open the Plant Dashboard.

**Check the pages without AppSmith or ERPNext:**

```bash
node appsmith/tools/check_pages.js appsmith/app/MES_TEST.json [screenshot-dir]
```

This renders every page's widget in headless Chromium with a mocked AppSmith
bridge. It fails on any uncaught JavaScript error. The Plant Dashboard is
rendered three times: every call failing, with sample `mes_sf_dashboard` and
`mes_oee_dashboard` replies (checks the engine figures and captions appear), and
with only the engine call failing (checks the rest of the page still renders).
It doesn't test the ERPNext Server Scripts; the `mes_oee` API has its own unit
tests in `repos/mes_oee/tests`.

## "Host not allowed." on every ERPNext call

AppSmith v2.7.2 has a restricted-host filter that rejects a datasource host if
**any** address it resolves to is loopback, link-local or a cloud metadata
address, including IPv4 embedded in IPv6. Docker Desktop answers
`host.docker.internal` with both `192.168.65.254` and an IPv6 ULA
(`fdc4:…::254`). The filter blocks the IPv6 one, so every `mes_*` call fails and
the app shows the "shopfloor role" message even though the roles are fine.

`docker-compose.yml` pins `host.docker.internal` to Docker Desktop's IPv4 host
address, `192.168.65.254`, via `extra_hosts`. It doesn't use `host-gateway`,
because Docker 29 expands that to both IPv4 and IPv6. Check it with:

```bash
docker exec mes-appsmith grep host.docker.internal /etc/hosts
```

Only one line, with an IPv4 address, should appear. On a Docker setup other than
Docker Desktop, set `HOST_GATEWAY_IP=<IPv4 of the host as seen from containers>`
in `appsmith/.env`.

## Notes

- Windows with the WSL2 backend: if the embedded MongoDB is slow or fails to
  start on the bind mount, clone the repository inside the WSL filesystem
  (for example `\\wsl$\Ubuntu\home\<you>\`) rather than on `C:\`.
- The image is pinned to `appsmith/appsmith-ce:v2.7.2` in `docker-compose.yml`.
  To upgrade AppSmith, take a backup, change the tag there (or set
  `APPSMITH_IMAGE` in `.env`), then run `docker compose -p mes_appsmith up -d`.
