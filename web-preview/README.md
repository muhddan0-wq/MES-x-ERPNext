# web-preview

`index.html` renders the 9 MES pages straight from the extracted files (`repos/mes_web/mes_web/pages/`), with the same
bridge and toolbar ERPNext serves (`repos/mes_web/mes_web/web/`). No ERPNext, Frappe or AppSmith needed.

- Open it: double-click `index.html`, or in the repo folder run `python -m http.server 8090` and open
  <http://localhost:8090/web-preview/>.
- ERPNext is not connected. The Plant Dashboard shows the sample data the page tests use
  (`appsmith/tools/samples.js`); the other pages show their offline state. `?mode=error` shows the Plant Dashboard's
  offline state too.
- After changing the AppSmith export, run `python appsmith/tools/extract_pages.py` and reload.
- Test: `node web-preview/check_preview.js` (from disk) or `node web-preview/check_preview.js <url>`.
