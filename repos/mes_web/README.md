# mes_web

The MES pages served by ERPNext itself, at `/mes/<page>`, without AppSmith. Each page is the unchanged AppSmith custom
widget (HTML/CSS/JS) from `appsmith/app/MES_TEST.json`, extracted into `mes_web/pages/` by
`python appsmith/tools/extract_pages.py`, plus a small bridge (`mes_web/web/mes-bridge.js`) that provides the
`appsmith` object the widgets expect. Calls run as the signed-in ERPNext user (session cookie + CSRF token); no API key
reaches the browser. See `docs/MES-WEB.md`.
