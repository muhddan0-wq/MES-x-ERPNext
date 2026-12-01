// Smoke test for the AppSmith MES export: renders every page's custom widget in headless
// Chromium with a mocked `appsmith` bridge (no AppSmith or ERPNext needed) and fails on any
// uncaught JavaScript error. Every ERPNext call gets an error reply, which exercises each
// page's error path; the Plant Dashboard is also rendered with sample mes_sf_dashboard data.
//
//   node appsmith/tools/check_pages.js appsmith/app/MES_TEST.json [screenshot-dir]
//
// Needs Node and the `playwright` package with Chromium.
const { chromium } = require('playwright');
const fs = require('fs');
const exp = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const shotDir = process.argv[3];
if (shotDir) fs.mkdirSync(shotDir, { recursive: true });
const SAMPLE = {
  now: '2026-12-01 10:30:00',
  totals: { complete: 412, plan: 900, target_now: 450, defects: 9, performance: 91.6, availability: 87.2, quality: 97.9, machines_down: 1 },
  hourly: [{ label: '2026-12-01 08:00', value: 120 }, { label: '2026-12-01 09:00', value: 160 }, { label: '2026-12-01 10:00', value: 132 }],
  availability_by_station: [{ workstation: 'P1-DRL-01', up_min: 140, down_min: 10 }, { workstation: 'P1-RHD-01', up_min: 110, down_min: 40 }],
  downtime_pareto: [{ label: 'Tool change', value: 30, cum_pct: 60 }, { label: 'Material', value: 20, cum_pct: 100 }],
  defects_by_station: [{ label: 'P1-DRL-01', value: 5 }, { label: 'P1-RHD-01', value: 4 }],
  defect_pareto: [{ label: 'Burr', value: 6, cum_pct: 67 }, { label: 'Scratch', value: 3, cum_pct: 100 }],
  stations: [
    { workstation: 'P1-DRL-01', done: 210, plan: 450, type: 'Drilling', state: 'run', running: { job_card: 'PO-JOB00012' }, machine_status: 'Running' },
    { workstation: 'P1-RHD-01', done: 202, plan: 450, type: 'Riveting', state: 'down', machine_status: 'Down' }],
  events: [{ at: '2026-12-01 10:12:00', kind: 'issue', title: 'P1-RHD-01 down', text: 'Tool change' }],
};
(async () => {
  const browser = await chromium.launch();
  let failures = 0;
  for (const p of exp.pageList) {
    const u = p.unpublishedPage, name = u.name;
    const w = (u.layouts[0].dsl.children || []).find((c) => c.type === 'CUSTOM_WIDGET');
    if (!w) { console.log(`${name}: no custom widget`); continue; }
    for (const mode of name === 'Plant Dashboard' ? ['error', 'data'] : ['error']) {
      const page = await browser.newPage({ viewport: { width: 1400, height: 1000 } });
      const errors = [], calls = [];
      page.on('pageerror', (e) => errors.push(e.message));
      await page.exposeFunction('__log', (m) => calls.push(m));
      const mock = (([mode, sample]) => {
        const listeners = [];
        const model = { store: {}, query: {}, user: 'tester@demo.local' };
        window.appsmith = {
          model,
          onReady: (cb) => setTimeout(cb, 0),
          onModelChange: (cb) => listeners.push(cb),
          triggerEvent: (ev, a) => {
            if (ev !== 'onCall') return;
            window.__log(a.path);
            const r = mode === 'data' && a.path.endsWith('mes_sf_dashboard')
              ? { ok: true, data: { message: sample } }
              : { ok: false, status: 502, data: { exception: 'frappe.exceptions.ValidationError: harness: ERPNext not reachable' } };
            setTimeout(() => { model.store['mesResp_' + a.id] = r; listeners.forEach((l) => l(model)); }, 10);
          },
        };
      }).toString();
      const html = `<!doctype html><html><head><meta charset="utf-8"><style>${w.srcDoc.css}</style></head><body>${w.srcDoc.html}<script>(${mock})(${JSON.stringify([mode, SAMPLE])});<\/script><script>${w.srcDoc.js}<\/script></body></html>`;
      await page.setContent(html);
      await page.waitForTimeout(800);
      const text = (await page.innerText('body')).replace(/\s+/g, ' ').slice(0, 160);
      if (shotDir) await page.screenshot({ path: `${shotDir}/${name.replace(/ /g, '_')}-${mode}.png`, fullPage: true });
      const ok = errors.length === 0;
      if (!ok) failures++;
      console.log(`${ok ? 'PASS' : 'FAIL'} ${name} [${mode}] calls=${[...new Set(calls)].join(',') || '-'} jsErrors=${errors.length}${errors.length ? ' ' + errors.join(' | ') : ''}\n     text: ${text}`);
      await page.close();
    }
  }
  await browser.close();
  process.exit(failures ? 1 : 0);
})();
