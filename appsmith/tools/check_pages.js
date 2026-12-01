// Smoke test for the AppSmith MES export: renders every page's custom widget in headless
// Chromium with a mocked `appsmith` bridge (no AppSmith or ERPNext needed) and fails on any
// uncaught JavaScript error. Every ERPNext call gets an error reply, which exercises each
// page's error path. The Plant Dashboard is also rendered
//   [data]   with sample mes_sf_dashboard + mes_oee_dashboard (engine) replies, and checks the
//            engine's OEE / A / P / Q figures and captions are on the page;
//   [no-oee] with mes_sf_dashboard data but a failing engine call, and checks the rest of the
//            page still renders and the OEE card says why it is empty.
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
// Shape of mes_oee.api.get_oee (via the mes_oee_dashboard Server Script). Ratios are fractions.
// DRL: A 8100/9000 = 0.9, P 7290/8100 = 0.9, Q 205/210. RHD: A 0.7, no ideal cycle time -> P null.
// Plant: A 14400/18000 = 0.8, P (DRL only) 0.9, Q 403/412 -> OEE 0.8 x 0.9 x 0.97816 = 70.4 %.
const st = (ws, ppt, op, ideal, total, good, issues) => ({
  workstation: ws, planned_production_time_s: ppt, operating_time_s: op, ideal_time_s: ideal,
  total_units: total, good_units: good, rejected_units: total - good,
  availability: op / ppt, performance: ideal === null ? null : ideal / op, quality: good / total,
  oee: ideal === null ? null : (op / ppt) * (ideal / op) * (good / total), issues: issues || [],
});
const OEE_SAMPLE = {
  window: { from_date: '2026-12-01', to_date: '2026-12-01', as_of: '2026-12-01 10:30:00' },
  targets: { oee: 0.85, availability: 0.9, performance: 0.95, quality: 0.99 },
  engine_version: '0.1.0',
  plant: {
    planned_production_time_s: 18000, operating_time_s: 14400, ideal_time_s: 7290, performance_operating_time_s: 8100, total_units: 412, good_units: 403,
    availability: 0.8, performance: 0.9, quality: 403 / 412, oee: 0.8 * 0.9 * (403 / 412),
    performance_excluded: ['P1-RHD-01'], issues: [],
  },
  stations: [
    st('P1-DRL-01', 9000, 8100, 7290, 210, 205),
    st('P1-RHD-01', 9000, 6300, null, 202, 198, [{ code: 'MISSING_IDEAL_CYCLE_TIME', severity: 'error', count: 1, message: 'no ideal cycle time configured for FG-RHD-01 on P1-RHD-01' }]),
  ],
  downtime_pareto: [{ label: 'No job card running', value: 30, cum_pct: 50 }, { label: 'Machine malfunction', value: 30, cum_pct: 100 }],
};
// Text each Plant Dashboard mode must show (fails the run when missing).
const EXPECT = {
  data: ['70.4%', '80%', '90%', '97.8%', 'Availability × Performance × Quality', 'Operating time ÷ planned production time',
    'Ideal cycle time × units made ÷ operating time', '2 h of ideal output in 2.3 h running', 'Good units ÷ total units', 'Performance excludes P1-RHD-01', 'Complete'],
  'no-oee': ['OEE engine not reachable', 'Complete', 'P1-DRL-01', 'Availability × Performance × Quality'],
};
(async () => {
  const browser = await chromium.launch();
  let failures = 0;
  for (const p of exp.pageList) {
    const u = p.unpublishedPage, name = u.name;
    const w = (u.layouts[0].dsl.children || []).find((c) => c.type === 'CUSTOM_WIDGET');
    if (!w) { console.log(`${name}: no custom widget`); continue; }
    for (const mode of name === 'Plant Dashboard' ? ['error', 'data', 'no-oee'] : ['error']) {
      const page = await browser.newPage({ viewport: { width: 1400, height: 1000 } });
      const errors = [], calls = [];
      page.on('pageerror', (e) => errors.push(e.message));
      await page.exposeFunction('__log', (m) => calls.push(m));
      const mock = (([mode, sample, oeeSample]) => {
        const listeners = [];
        const model = { store: {}, query: {}, user: 'tester@demo.local' };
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
              : fail;
            setTimeout(() => { model.store['mesResp_' + a.id] = r; listeners.forEach((l) => l(model)); }, 10);
          },
        };
      }).toString();
      const html = `<!doctype html><html><head><meta charset="utf-8"><style>${w.srcDoc.css}</style></head><body>${w.srcDoc.html}<script>(${mock})(${JSON.stringify([mode, SAMPLE, OEE_SAMPLE])});<\/script><script>${w.srcDoc.js}<\/script></body></html>`;
      await page.setContent(html);
      await page.waitForTimeout(800);
      const full = (await page.innerText('body')).replace(/\s+/g, ' ');
      const text = full.slice(0, 160);
      const missing = name === 'Plant Dashboard' ? (EXPECT[mode] || []).filter((t) => !full.toLowerCase().includes(t.toLowerCase())) : [];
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
