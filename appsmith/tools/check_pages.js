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
    { workstation: 'P1-RHD-01', done: 202, plan: 450, type: 'Riveting', state: 'down', machine_status: 'Down' },
    { workstation: 'P1-TST-01', done: 0, plan: 0, type: 'Testing', state: 'idle', machine_status: 'Idle' }],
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
// Shape of mes_oee.api.get_oee_board (via the mes_oee_board Server Script): get_oee + per-hour series + current state.
// DRL: running, OEE 0.729 vs target 0.85 -> orange (within 15 points); RHD: stopped "Machine malfunction" -> red header,
// performance 1.25 -> amber "check data"; TST: no data -> grey. Plant OEE 0.656.
const pt = (label, good, rej, a, p, q) => ({ label, start: '2026-12-01 ' + label + ':00', end: '2026-12-01 ' + label.slice(0, 2) + ':59:59',
  good_units: good, rejected_units: rej, total_units: good + rej, availability: a, performance: p, quality: q, oee: a * p * q,
  planned_production_time_s: 3600, operating_time_s: 3600 * a });
const bst = (ws, a, p, q, good, total, current, series, extra) => Object.assign({ workstation: ws, availability: a, performance: p, quality: q,
  oee: p === null ? null : a * p * q, good_units: good, total_units: total, rejected_units: total - good, planned_production_time_s: 9000,
  operating_time_s: 9000 * a, current, series, issues: [], loss_by_reason_s: {} }, extra || {});
const BOARD_SAMPLE = {
  window: { from_date: '2026-12-01', to_date: '2026-12-01', as_of: '2026-12-01 10:30:00' }, bucket: 'hour', engine_version: '0.2.0',
  targets: { oee: 0.85, availability: 0.9, performance: 0.95, quality: 0.99 },
  plant: { availability: 0.8, performance: 0.9, quality: 0.911, oee: 0.656, series: [], issues: [] },
  stations: [
    bst('P1-DRL-01', 0.9, 0.9, 0.9, 205, 210, { state: 'running', since: '2026-12-01 09:48:00', seconds: 2520, job: { work_order: 'MFG-WO-1', operation: 'Drilling' } },
      [pt('08:00', 60, 2, 1, 0.9, 0.97), pt('09:00', 70, 3, 0.9, 0.9, 0.96), pt('10:00', 30, 1, 0.8, 0.9, 0.97)],
      { loss_by_reason_s: { 'Machine malfunction': 1800, 'No job card running': 600 },
        issues: [{ code: 'PLANNED_ALLOWANCE_EXCEEDED', severity: 'warning', count: 1, message: 'Excessive machine set up time ran 42.0 min against a 30 min allowance' }] }),
    bst('P1-RHD-01', 0.7, 1.25, 0.98, 198, 202, { state: 'stopped', reason: 'Machine malfunction', since: '2026-12-01 10:10:00', seconds: 1200, job: { work_order: 'MFG-WO-2', operation: 'Riveting' } },
      [pt('08:00', 99, 2, 0.7, 1.25, 0.98)]),
  ],
  downtime_pareto: [],
};
// Text each Plant Dashboard mode must show (fails the run when missing).
const EXPECT = {
  data: ['70.4%', '80%', '90%', '97.8%', 'Availability × Performance × Quality', 'Operating time ÷ planned production time',
    'Ideal cycle time × units made ÷ operating time', '2 h of ideal output in 2.3 h running', 'Good units ÷ total units', 'Performance excludes P1-RHD-01', 'Complete'],
  'no-oee': ['OEE engine not reachable', 'Complete', 'P1-DRL-01', 'Availability × Performance × Quality'],
  machines: ['Machines', 'P1-DRL-01', '42m · Running', '73%', 'A 90% · P 90% · Q 90%', 'MFG-WO-1 · Drilling', 'Machine malfunction',
    'P over 100 %: check data', 'No data', 'parts per hour', 'Plant today: OEE 65.6%'],
  'machines-old-engine': ['no mes_oee_board yet'],
  detail: ['All machines', 'Running · 42m', 'Good quantity', 'Scrap', 'Downtime by reason', 'MACHINE MALFUNCTION', 'target 85%',
    'Largest loss:', 'PLANNED_ALLOWANCE_EXCEEDED', '72.9%', '205 good of 210'],
};
// Tile / state colours the machine view must use (class names on the page).
const EXPECT_CLASS = {
  machines: ['.mv-th.run', '.mv-th.down', '.mv-th.nodata', '.mv-tile.mid', '.mv-tile.over', '.mv-tile.na'],
  detail: ['.mv-rings', '.mv-state.run'],
};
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
