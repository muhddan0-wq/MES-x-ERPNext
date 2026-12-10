# The web MES: the MES pages without AppSmith

Status 2026-12-09: built and tested on a clean Frappe 16.63 / ERPNext 16.62 (all 9 pages live, three roles); waiting
for the owner's run on the simulator (commands in section 7). The live ERPNext (8000) and live MES (8081) are not
touched. AppSmith stays as the fallback until the owner retires it.

## 1. Why

AppSmith (`appsmith/appsmith-ce`: Java, MongoDB, Redis, Node) needs about 2–3 GB per instance. On the owner's 8 GB PC
(WSL/Docker gets 4–6 GB), the sim MES on 8082 next to the sim ERPNext pushed WSL out of memory: Docker froze, health
checks timed out, and a stuck transaction held a row lock on `tabSimulation Session`, so the runner failed with
`Lock wait timeout exceeded`. The web MES serves the same pages from the sim ERPNext itself: no extra container, about
zero extra memory.

## 2. What was confirmed (Phase 0)

- `appsmith/app/MES_TEST.json` has 9 pages. Each is exactly one `CUSTOM_WIDGET` (plain HTML/CSS/JS in
  `srcDoc`, published = unpublished). The only other widget is `CODE_SCANNER_WIDGET` `CamScan` on Shopfloor.
- The widgets use only `appsmith.model` (`store`, `query`, `user`), `onModelChange`, `onReady` and
  `triggerEvent` with `onCall`, `onNavigate`, `onPref`. Every page has one REST action `Erp` (`POST {{path}}`
  with `{{body}}`, JSON) on the `ERPNext` datasource, which holds the API key.
- `onCall` on 8 pages enforces `^/api/method/mes_[a-z_]+$`; **Work Order Detail's `onCall` has no allowlist** in
  AppSmith. The web bridge enforces it on every page (stricter, same paths used).
- Each widget already draws its own page menu (`navBar()` → `data-nav` → `onNavigate`), so no extra nav bar is
  needed: the bridge maps AppSmith page names to `/mes/<slug>`.
- Shopfloor bundles `jsQR` as a global (`window.jsQR`); "Read photo" and keyboard-wedge scanners are plain browser
  code. Only the live camera came from AppSmith (`CamScan.onCodeDetected` → `storeValue('sfCam', {code, at})` →
  the widget's `watchCamera` → `handleScan`).
- Strings the box installer rewrites at import (`mesbox.app_replacements`): `http://localhost:8000/desk/`,
  `http://localhost:8000`, the plant floor, brand and company labels. The web page applies the same list at render
  time, with links pointing at the same ERPNext the page came from.

## 3. Design (as built)

| Part | Where | What |
|---|---|---|
| Extraction | `appsmith/tools/extract_pages.py` | Writes each page's widget HTML/CSS/JS unchanged to `repos/mes_web/mes_web/pages/<slug>.{html,css,js}` plus `pages.json` (name, slug, events, allowlist flag, camera flag, export sha256). `--check` fails when stale. The export stays the single source; never edit the extracted files. |
| Frappe app `mes_web` | `repos/mes_web` | Route rules `/mes` → `/mes/work-orders` (as AppSmith; the Plant Dashboard has no page menu) and `/mes/<page>` → `www/mes_page.py`. Signed out → 302 to `/login?redirect-to=…`; signed in without an MES role → 403; unknown page → 404. No DocTypes, no document hooks. |
| Page | `mes_web/render.py` | One HTML document: widget CSS, widget HTML, `window.__MES_WEB__` (user, full name, CSRF token, page list), `mes-bridge.js`, `mes-ui.js`, widget JS. Same order as AppSmith's widget frame. |
| Bridge | `mes_web/web/mes-bridge.js` | The `appsmith` object: `model.store` (memory; `sfPref_*` persisted in `localStorage` as `mes-web:sfPref_*`), `model.query` (URL), `model.user` (ERPNext session user), `onReady`, `onModelChange`, `triggerEvent`. `onCall` → `fetch` POST JSON with `X-Frappe-CSRF-Token` and the session cookie → `store['mesResp_' + id] = {ok, data}` or `{ok:false, data, status, msg}` (AppSmith's shape). Keeps the last 60 replies. A 401/403 session-expired reply shows a sign-in banner. |
| UI | `mes_web/web/mes-ui.js` | In a Shadow DOM (the widgets' `body.tl *` / `body.pd *` CSS cannot reach it): a small toolbar (user, ERPNext link, Sign out; Camera scan on Shopfloor), the session banner, and the live camera scanner. |
| Camera | `mes-ui.js` | Full-screen `getUserMedia` (rear camera), decodes 5×/s with `BarcodeDetector` (all supported formats) else `jsQR`, then stores `sfCam {code, at}`: the same path as AppSmith's CamScan, so the widget's `handleScan` runs unchanged. |

Why served by ERPNext (not nginx or a new container): same origin, so ERPNext's own login, session cookie and CSRF token
do all the authentication; the API key never exists in the browser path; no extra memory. Why no iframe: the widget's
CSS is global but the toolbar is in a Shadow DOM, and the widget gets the whole page, as in AppSmith.

## 4. Identity and permissions (server-script changes)

Through AppSmith every call ran as the MES API user (`API_USERS`), and the operator was the `operator` email AppSmith
sent. Through the web MES a call runs as the signed-in person. Changes in `box/erpnext/server_scripts/_prelude.py`:

1. `mes_operator`: if the caller (`frappe.session.user`) is **not** in `API_USERS`, `operator` must be empty or the
   caller's own email; the person is the caller. Anything else is refused (`PermissionError: Operator X is not the
   signed-in user Y`). API users (AppSmith, the sim tests) keep the old behaviour.
2. Token mode (MES Shopfloor Settings → `require_operator_token`): a personal caller must also be the badge session's
   station login or its user; `mes_issue_token` binds a new token to the signed-in station login.
3. Role gate at the top of the prelude: the `mes_sf_*` scripts and `mes_work_order_detail` also accept
   **Maintenance User / Maintenance Manager** (as `mes_operator` always did). Before, the gate only ever saw the API
   user. `mesbox` renders `"SCRIPT": "<name>"` into each script's prelude for this; an install without it keeps the
   strict list.

`box/setup/mesbox.py`:
- `web`: the ERPNext half of `setup` (custom fields, DocTypes, roles, the dedicated MES API user and key in the state
  file, the 23 scripts, the admin and sample ERPNext logins), no AppSmith. `web-accounts`: ERPNext logins only.
- A saved API key is reused whenever it still works, wherever the installer runs (a new key would rotate the secret
  and break the AppSmith copy).
- `MES_API_USER=same` with the Administrator key now lists Administrator in `API_USERS` (otherwise the AppSmith pages
  could no longer name the operator).

Who can use what (tested on the clean ERPNext, section 6):

| User | Planning pages (Work Orders … Workstation Queue) | Shopfloor | Plant Dashboard | Shopfloor Admin |
|---|---|---|---|---|
| Manufacturing Manager (`mes.supervisor`, `sim.supervisor`) | yes | yes | yes, with OEE | yes |
| Manufacturing User (`mes.operator`) | yes | yes | yes, with OEE | refused (needs supervisor) |
| Maintenance User (`mes.maintenance`) | refused (role gate) | yes | yes, **OEE card empty** | yes (maintenance actions) |

The empty OEE card for maintenance-only users is ERPNext permissions at work: `mes_oee.api.get_oee` checks read
permission on Job Card, Workstation and Downtime Entry, which Maintenance User lacks. Under AppSmith they saw it through
the API user. To show it, give Maintenance User read on those DocTypes (Role Permission Manager) — an owner decision.

## 5. Risks and notes

- **Baseline:** a `reset` restores the saved baseline. Until a new `snapshot` is taken after `mes-web-setup`, a reset
  brings back the baseline's scripts and an ERPNext without `mes_web` (the reset prints a note). Take a snapshot once
  the web MES is verified.
- **Camera needs a secure context** (HTTPS or `http://localhost` on the same PC). Over plain `http://<pc-ip>:8010` a
  tablet's camera is blocked by the browser; keyboard-wedge scanners and "Read photo" still work. For tablets, put
  HTTPS in front of 8010 (e.g. Caddy with a local certificate) or use a USB/Bluetooth scanner.
- **iOS:** Safari has no `BarcodeDetector`, so the live camera on iPhone/iPad reads **QR codes only** (jsQR). 1D
  barcodes (Code 128, EAN …) from the camera on iOS would need ZXing (e.g. `zxing-wasm`, about 1 MB). Not added; "Read
  photo" has the same limit on iOS. Android Chrome and desktop Chrome/Edge read 1D and QR.
- Widget text still says "Your Appsmith email must also be an enabled ERPNext user…" in one Shopfloor error; it lives in
  the export, which is not edited by hand. Change it in AppSmith (or the page's build script) and re-extract.
- `mes_create_plan` answers 417 on New Plan's first load (empty items) in both AppSmith and the web MES; expected.
- The pages are not cached (`no_cache`), about 85 KB (Plant Dashboard) to 400 KB (Shopfloor, with jsQR).

## 6. Tests

- `node appsmith/tools/check_web_pages.js [shots]`: every page exactly as served, mocked ERPNext. Plant Dashboard in 6
  modes with the same samples and expected text as `check_pages.js` (`samples.js`). Plus: POST + JSON + CSRF + cookie
  and no `Authorization` header; non-`mes_` path blocked in the browser; `onNavigate` to `/mes/<slug>?params` and http(s)
  in a new window; widget page menu; `onPref` persistence; session-expired banner; camera → `handleScan`; no camera
  button elsewhere; no API key/secret/`localhost:8000` in any page. 23 checks, all pass.
- `node appsmith/tools/check_pages.js appsmith/app/MES_TEST.json`: the AppSmith export (14 checks, all pass; the
  Quality caption expectation was updated to the text the export has had since the OEE fix).
- `node appsmith/tools/check_web_live.js <url> <email> <password> [shots] [--expect-oee]`: live, through the real
  ERPNext login; every page loads, no JS error, no bad call, no secret.
- Done here on a clean Frappe 16.63.1 / ERPNext 16.62.0 + `mes_web` + `mes_oee` (docker compose, test data seeded):
  `mesbox.py web` installed 23 scripts and the logins; all 9 pages passed for `sim.supervisor`, `mes.operator` and
  `mes.maintenance`; CSRF enforced (400 without the header); signed-out 302 to login; spoofed operator 403; API-user
  path (AppSmith) still names the operator.

## 7. On the owner's PC (sim only)

PowerShell, in `C:\Users\Admin\ERPNext-Demo\MES-x-ERPNext`, with `ERPSIM_HOME` = `F:\ERPsessions\erpsim`. Free the memory
first (AppSmith stays installed; its volume is kept):

```powershell
python sim/erpsim.py mes-down
```

Rebuild the sim image with the `mes_web` app, then start the sim:

```powershell
python sim/erpsim.py build
```

```powershell
python sim/erpsim.py up
```

Install the web MES on the sim and verify (pages, no secrets, identity, every page in Chrome):

```powershell
python sim/erpsim.py mes-web-setup
```

Open <http://localhost:8010/mes/> and sign in with the ERPNext login (`MES_ADMIN_EMAIL` / `MES_ADMIN_PASSWORD` in
`F:\ERPsessions\erpsim\mesbox\mesbox-sim.env`, or a sample user). Then the OEE comparison and the full end-to-end run
against the web MES (AppSmith off):

```powershell
$env:ERPSIM_MES = "web"; python sim/simsession.py mes-oee-test
```

```powershell
$env:ERPSIM_MES = "web"; python sim/simsession.py e2e-test
```

When it all passes, keep it in the baseline:

```powershell
python sim/erpsim.py snapshot
```

Memory before and after (one with AppSmith up, one after `mes-down`):

```powershell
docker stats --no-stream --format "table {{.Name}}\t{{.MemUsage}}"
```

The browser checks need Node and Playwright (`PLAYWRIGHT_CORE` + `CHROME_PATH` as for the existing tests, or the
`playwright` package); `--no-browser` skips them.
