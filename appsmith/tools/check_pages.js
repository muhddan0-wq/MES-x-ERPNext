// Smoke test for the AppSmith MES export: renders every page's custom widget in headless
// Chromium with a mocked `appsmith` bridge (no AppSmith or ERPNext needed) and fails on any
// uncaught JavaScript error. Every ERPNext call gets an error reply, which exercises each
// page's error path. The Plant Dashboard is also rendered (machines / detail: the Phase 11 machine view from a
// sample mes_oee_board reply, and with a site whose mes_oee has no mes_oee_board yet)
//   [data]   with sample mes_sf_dashboard + mes_oee_dashboard (engine) replies, and checks the
//            engine's OEE / A / P / Q figures and captions are on the page;
//   [no-oee] with mes_sf_dashboard data but a failing engine call, and checks the rest of the
//            page still renders and the OEE card says why it is empty.
//
//   node appsmith/tools/check_pages.js appsmith/app/MES_TEST.json [screenshot-dir]
//
// Needs Node and the `playwright` package with Chromium.
// playwright (with its Chromium), or playwright-core from PLAYWRIGHT_CORE plus Chrome from CHROME_PATH.
let chromium, launchOpts = {};
try { ({ chromium } = require('playwright')); } catch (e) {
  ({ chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core'));
  launchOpts = { executablePath: process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe' };
}
const fs = require('fs');
const exp = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const shotDir = process.argv[3];
if (shotDir) fs.mkdirSync(shotDir, { recursive: true });
const { SAMPLE, OEE_SAMPLE, BOARD_SAMPLE, EXPECT, EXPECT_CLASS } = require('./samples.js');
(async () => {
  const browser = await chromium.launch(launchOpts);
  let failures = 0;
  for (const p of exp.pageList) {
    const u = p.unpublishedPage, name = u.name;
    const w = (u.layouts[0].dsl.children || []).find((c) => c.type === 'CUSTOM_WIDGET');
    if (!w) { console.log(`${name}: no custom widget`); continue; }
    for (const mode of name === 'Plant Dashboard' ? ['error', 'data', 'no-oee', 'machines', 'machines-old-engine', 'detail'] : ['error']) {
      const page = await browser.newPage({ viewport: { width: 1400, height: 1000 } });
      const errors = [], calls = [];
      page.on('pageerror', (e) => errors.push(e.message));
      await page.exposeFunction('__log', (m) => calls.push(m));
      const mock = (([mode, sample, oeeSample, boardSample]) => {
        const listeners = [];
        const query = mode === 'detail' ? { ws: 'P1-DRL-01' } : mode.startsWith('machines') ? { view: 'machines' } : {};
        const model = { store: {}, query, user: 'tester@demo.local' };
        window.appsmith = {
          model,
          onReady: (cb) => setTimeout(cb, 0),
          onModelChange: (cb) => listeners.push(cb),
          triggerEvent: (ev, a) => {
            if (ev !== 'onCall') return;
            window.__log(a.path);
            const fail = { ok: false, status: 502, data: { exception: 'frappe.exceptions.ValidationError: harness: ERPNext not reachable' } };
            const r = mode !== 'error' && a.path.endsWith('/mes_sf_dashboard') ? { ok: true, data: { message: sample } }
              : mode === 'data' && a.path.endsWith('/mes_oee_dashboard') ? { ok: true, data: { message: oeeSample } }
              : (mode === 'machines' || mode === 'detail') && a.path.endsWith('/mes_oee_board') ? { ok: true, data: { message: boardSample } }
              : mode === 'machines-old-engine' && a.path.endsWith('/mes_oee_board') ? { ok: false, status: 404, data: { exception: 'frappe.exceptions.ValidationError: Failed to get method for command mes_oee_board with mes_oee_board' } }
              : fail;
            setTimeout(() => { model.store['mesResp_' + a.id] = r; listeners.forEach((l) => l(model)); }, 10);
          },
        };
      }).toString();
      const html = `<!doctype html><html><head><meta charset="utf-8"><style>${w.srcDoc.css}</style></head><body>${w.srcDoc.html}<script>(${mock})(${JSON.stringify([mode, SAMPLE, OEE_SAMPLE, BOARD_SAMPLE])});<\/script><script>${w.srcDoc.js}<\/script></body></html>`;
      await page.setContent(html);
      await page.waitForTimeout(800);
      const full = (await page.innerText('body')).replace(/\s+/g, ' ');
      const text = full.slice(0, 160);
      const missing = name === 'Plant Dashboard' ? (EXPECT[mode] || []).filter((t) => !full.toLowerCase().includes(t.toLowerCase())) : [];
      if (name === 'Plant Dashboard') {
        for (const sel of EXPECT_CLASS[mode] || []) if (!(await page.$(sel))) missing.push('selector ' + sel);
      }
      if (shotDir) await page.screenshot({ path: `${shotDir}/${name.replace(/ /g, '_')}-${mode}.png`, fullPage: true });
      const ok = errors.length === 0 && missing.length === 0;
      if (!ok) failures++;
      console.log(`${ok ? 'PASS' : 'FAIL'} ${name} [${mode}] calls=${[...new Set(calls)].join(',') || '-'} jsErrors=${errors.length}${errors.length ? ' ' + errors.join(' | ') : ''}${missing.length ? ' missingText=' + JSON.stringify(missing) : ''}\n     text: ${text}`);
      await page.close();
    }
  }
  await browser.close();
  process.exit(failures ? 1 : 0);
})();
