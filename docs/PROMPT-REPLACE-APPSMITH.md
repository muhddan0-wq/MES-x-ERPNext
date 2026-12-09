# Task: replace the AppSmith shell of the MES with a lightweight web app (sim first)

## Why
The MES runs inside AppSmith (`appsmith/appsmith-ce`, about 2–3 GB of memory per instance: Java, MongoDB, Redis,
Node). The owner's PC has 8 GB of RAM, and WSL/Docker gets about 4–6 GB of it. Starting the sim MES (`python sim/erpsim.py mes-up`,
AppSmith on port 8082) next to the sim ERPNext pushes WSL out of memory: Docker freezes (`docker ps` hangs, health
checks fail with "timed out starting health check"), and a stuck transaction then holds a row lock on
`tabSimulation Session`, so the generator runner fails with `Lock wait timeout exceeded`. Goal: the same MES pages,
without AppSmith, using near-zero extra memory.

## What is already true (verified, do not re-derive at length)
- `appsmith/app/MES_TEST.json` has **9 pages** (Work Orders, Work Order Detail, New Plan, Schedule Board, Capacity,
  Workstation Queue, Shopfloor, Plant Dashboard, Shopfloor Admin). **Each page is one AppSmith CUSTOM_WIDGET of plain
  HTML/CSS/JS** (`srcDoc.html/css/js`, about 16,800 lines in total; Shopfloor is about 11,700, and has `jsQR` bundled in it).
  No other AppSmith widgets are used, except one `CODE_SCANNER_WIDGET` (`CamScan`) on Shopfloor.
- The widgets use only this part of the AppSmith bridge: `appsmith.triggerEvent` (events `onCall`, `onNavigate`,
  `onPref`), `appsmith.model` (`store`, `query` = URL params, `user` = logged-in email), `appsmith.onModelChange`,
  `appsmith.onReady`. Read the exact event handlers on each widget in the export (`onCall` etc.).
- `onCall(rid, path, body)` allows only `^/api/method/mes_[a-z_]+$`, runs the page's AppSmith REST action
  (`POST {{path}}` with `{{body}}` to the `ERPNext` datasource, which adds `Authorization: token KEY:SECRET` on the
  server side), then `storeValue('mesResp_' + rid, {ok, data | msg})`. The widget reads the reply from `model.store`.
- `onNavigate(page, params)` → `navigateTo` (an http(s) URL opens a new window). `onPref(key, value)` → persistent
  `storeValue` for `sfPref_*` keys only.
- The business logic lives in ERPNext: 24 API Server Scripts in `box/erpnext/server_scripts/` (with
  `_prelude.py`), installed by `box/setup/mesbox.py`. The prelude requires Manufacturing User / Manufacturing Manager /
  System Manager on `frappe.session.user`. Today that is the dedicated MES API user (`API_USERS`), and the operator
  identity comes from the `operator` argument, the AppSmith user's email (see `mes_operator` in `_prelude.py`, and the
  F0 badge-token mode in MES Shopfloor Settings).
- Scanning on Shopfloor: (1) keyboard-wedge USB/Bluetooth scanners (scan box + document `keydown` buffer) and
  (2) "Read photo" (`<input type=file capture>` → `BarcodeDetector`, else `jsQR`) are plain browser code. Only
  (3) the live camera scan comes from AppSmith: `CamScan.onCodeDetected` stores `sfCam {code, at}` and
  `watchCamera` → `handleScan(code)`.
- `appsmith/tools/check_pages.js` already renders every page's widget in headless Chromium with a **mocked
  appsmith bridge**. Start from it: it is the closest thing to the adapter you need.
- Sim tooling: `sim/erpsim.py` (`mes-*` commands, guards), `sim/mes/docker-compose.yml`, `sim/simsession.py`
  (`e2e-test`, `mes-oee-test` use the 8082 page), docs `docs/SIMULATOR-GUIDE.md`, `docs/SIM-CONSOLE-HOWTO.md`,
  `sim/README.md`, `docs/MES-SYSTEM-DOCUMENTATION.md`.

## Hard rules
- **Sim first, live untouched.** Never write to the live ERPNext (port 8000, project `comp_demo`, site `frontend`)
  or the live MES (8081). Keep every guard in `sim/erpsim.py`. Do not edit `appsmith/app/MES_TEST.json` by hand.
- **No secret in the browser.** The API key/secret must never reach page code or static files.
- **Keep AppSmith working as a fallback** until the owner says to retire it. The page code must stay usable in both
  (one source of truth for each page's HTML/CSS/JS, extracted from the export by a script, not copied by hand).
- The owner runs Docker on Windows (PowerShell, repo at `C:\Users\Admin\ERPNext-Demo\MES-x-ERPNext`,
  `ERPSIM_HOME` = `F:\ERPsessions\erpsim`). You cannot reach their Docker: give exact commands for them to run, one per
  code block, and ask for the output. Test what you can locally (Node + Playwright against mocked replies).
- Work on the session's development branch; commit in small steps; no pull request unless asked.

## Design (preferred; confirm or argue against it in Phase 0)
- Serve the pages **from the sim ERPNext itself** (for example `www/mes/<page>` in a small Frappe app on the sim, such as
  the existing sim apps under `sim/apps/`, or another way you justify), so users sign in with ERPNext and calls use
  the ERPNext session cookie + CSRF token. No extra container, about zero extra memory.
- A small **bridge adapter** (`mes-bridge.js`, about 150–300 lines) that provides the `appsmith` object the widgets
  expect: `onReady`, `model` (`store` in memory + `localStorage` for `sfPref_*`, `query` from `location.search`,
  `user` from the ERPNext session), `onModelChange`, and `triggerEvent` for `onCall` (same allowlist regex, `fetch`
  POST to `/api/method/mes_*` with `X-Frappe-CSRF-Token`, reply into `store['mesResp_' + rid]`), `onNavigate`
  (map AppSmith page names to the new URLs) and `onPref`. A shared nav bar replaces AppSmith's page menu.
- **Identity and permissions:** calls now run as the signed-in user, not the API user. Work out what changes in
  `_prelude.py` / `mes_operator` (`operator` must equal `frappe.session.user` unless token mode or a supervisor
  rule applies; API_USERS handling) and that every MES user has a role the prelude accepts. List the changes, then
  get the owner's OK before you change them.
- **Live camera scan:** a module that opens a full-screen `getUserMedia` view, decodes with `BarcodeDetector` or
  `jsQR` a few times a second, then calls the same path as `sfCam` → `handleScan`. Note that camera access needs HTTPS
  or localhost; keyboard scanners and "Read photo" work over plain http. Say whether 1D barcodes on iOS need ZXing.

## Phases (stop after each one, report, and wait for the owner)
0. **Read and plan (no code):** confirm the facts above, pick the hosting and auth design, list the server-script
   changes and the risks. Short written plan in `docs/`.
1. **Proof:** extraction script + bridge + **Plant Dashboard** served by the sim ERPNext with AppSmith stopped.
   Passes `check_pages.js`-style tests with mocked replies; the owner confirms it on their PC with the commands you give.
2. **All pages:** the other 8 pages, nav, live camera module, identity/permission changes (after OK).
3. **Tooling and docs:** `erpsim.py` commands (for example `mes-web-up` / `mes-web-verify`, or `mes-*` repointed), and
   `e2e-test` / `mes-oee-test` / `mes-verify` against the new pages; update the docs listed above; AppSmith stays
   optional. Report the memory saved (`docker stats` before and after, from the owner).

## Done when
All 9 pages work on the sim at the new address without AppSmith running; the OEE figures match `simsession.py oee`;
the scan paths work (keyboard wedge, photo, live camera on HTTPS or localhost); no API secret in any served file; the live
stack and live MES are untouched; tests and docs are updated; and the owner has confirmed on their machine.
