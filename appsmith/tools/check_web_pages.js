// Smoke test for the web MES (repos/mes_web): renders every page exactly as ERPNext serves it at /mes/<page>
// (mes_web.render: the extracted AppSmith widget + mes-bridge.js + mes-ui.js) in headless Chromium, with ERPNext's
// /api/method/* answered by mocks. No ERPNext or AppSmith needed. Fails on any uncaught JavaScript error.
//
// Per page: [error] every call fails (each page's error path). Plant Dashboard also: [data] [no-oee] [machines]
// [machines-old-engine] [detail], with the same samples and expected text as check_pages.js (samples.js).
// Bridge checks: calls are POST + JSON + X-Frappe-CSRF-Token with the session cookie and no Authorization header;
// a non-mes_ path is blocked in the browser; onNavigate goes to /mes/<slug>?params and http(s) opens a new window;
// onPref persists in localStorage; a 403 session-expired reply shows the sign-in banner; the camera scan path
// (sfCam -> handleScan) reaches the Shopfloor widget; and no served page holds an API key, secret or token header.
//
//   node appsmith/tools/check_web_pages.js [screenshot-dir]
//
// Needs Node, Python 3 and the `playwright` package with Chromium (as check_pages.js).
let chromium, launchOpts = {};
try { ({ chromium } = require('playwright')); } catch (e) {
  ({ chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core'));
  launchOpts = { executablePath: process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe' };
}
const fs = require('fs');
const path = require('path');
const { execFileSync } = require('child_process');
const { SAMPLE, OEE_SAMPLE, BOARD_SAMPLE, EXPECT, EXPECT_CLASS } = require('./samples.js');

const APP = path.resolve(__dirname, '..', '..', 'repos', 'mes_web');
const ORIGIN = 'http://mes.test';
const CSRF = 'csrf-test-token-123';
const shotDir = process.argv[2];
if (shotDir) fs.mkdirSync(shotDir, { recursive: true });
const PY = process.env.PYTHON || (process.platform === 'win32' ? 'python' : 'python3');
const manifest = JSON.parse(fs.readFileSync(path.join(APP, 'mes_web', 'pages', 'pages.json'), 'utf8'));

function renderPage(slug) {
  const cfg = { origin: ORIGIN, user: 'tester@example.com', full_name: 'Test User', csrf: CSRF, desk: ORIGIN + '/desk',
    login: '/login', base: '/mes/' };
  return execFileSync(PY, ['-m', 'mes_web.render', slug, JSON.stringify(cfg)], { cwd: APP, maxBuffer: 64 << 20 }).toString('utf8');
}

// What a mocked ERPNext answers, per mode (same logic as check_pages.js).
function reply(mode, method) {
  const fail = { status: 417, body: { exception: 'frappe.exceptions.ValidationError: harness: ERPNext not reachable' } };
  if (mode !== 'error' && method === 'mes_sf_dashboard') return { status: 200, body: { message: SAMPLE } };
  if (mode === 'data' && method === 'mes_oee_dashboard') return { status: 200, body: { message: OEE_SAMPLE } };
  if ((mode === 'machines' || mode === 'detail') && method === 'mes_oee_board') return { status: 200, body: { message: BOARD_SAMPLE } };
  if (mode === 'machines-old-engine' && method === 'mes_oee_board') return { status: 404, body: { exception: 'frappe.exceptions.ValidationError: Failed to get method for command mes_oee_board with mes_oee_board' } };
  return fail;
}

const SECRET_PATTERNS = [/Authorization/i, /api[_-]?secret/i, /api[_-]?key/i, /token\s+[0-9a-f]{10,}:/i, /ERPNEXT_API/];

(async () => {
  const browser = await chromium.launch(launchOpts);
  let failures = 0;
  const result = (ok, label, extra) => { if (!ok) failures++; console.log(`${ok ? 'PASS' : 'FAIL'} ${label}${extra ? ' ' + extra : ''}`); };

  async function open(slug, query, mode, hooks) {
    const doc = renderPage(slug);
    const ctx = await browser.newContext({ viewport: { width: 1400, height: 1000 } });
    await ctx.addCookies([{ name: 'sid', value: 'test-session', url: ORIGIN }]);
    const page = await ctx.newPage();
    const errors = [], calls = [];
    page.on('pageerror', (e) => errors.push(e.message));
    await ctx.route(ORIGIN + '/**', async (route) => {
      const req = route.request();
      const u = new URL(req.url());
      if (u.pathname.startsWith('/mes/')) {
        const s = u.pathname.slice(5);
        return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: s === slug ? doc : renderPage(s) });
      }
      const m = /^\/api\/method\/(.+)$/.exec(u.pathname);
      if (m) {
        const h = req.headers();
        calls.push({ method: m[1], verb: req.method(), csrf: h['x-frappe-csrf-token'], ctype: h['content-type'],
          auth: h['authorization'], cookie: h['cookie'], body: req.postData() });
        const r = (hooks && hooks.reply && hooks.reply(m[1])) || reply(mode, m[1]);
        return route.fulfill({ status: r.status, contentType: 'application/json', body: JSON.stringify(r.body) });
      }
      return route.fulfill({ status: 404, body: 'not found' });
    });
    await page.goto(ORIGIN + '/mes/' + slug + (query || ''));
    await page.waitForTimeout(900);
    return { page, ctx, errors, calls, doc };
  }

  for (const p of manifest.pages) {
    const modes = p.name === 'Plant Dashboard' ? ['error', 'data', 'no-oee', 'machines', 'machines-old-engine', 'detail'] : ['error'];
    for (const mode of modes) {
      const query = mode === 'detail' ? '?ws=P1-DRL-01' : mode.startsWith('machines') ? '?view=machines' : '';
      const { page, ctx, errors, calls, doc } = await open(p.slug, query, mode);
      const full = (await page.innerText('body')).replace(/\s+/g, ' ');
      const missing = p.name === 'Plant Dashboard' ? (EXPECT[mode] || []).filter((t) => !full.toLowerCase().includes(t.toLowerCase())) : [];
      if (p.name === 'Plant Dashboard') for (const sel of EXPECT_CLASS[mode] || []) if (!(await page.$(sel))) missing.push('selector ' + sel);
      const bad = calls.filter((c) => c.verb !== 'POST' || c.csrf !== CSRF || !/application\/json/.test(c.ctype || '') || c.auth || !/sid=test-session/.test(c.cookie || ''));
      const secrets = SECRET_PATTERNS.filter((re) => re.test(doc)).map(String);
      const stale = /localhost:8000/.test(doc);
      if (shotDir) await page.screenshot({ path: `${shotDir}/web-${p.slug}-${mode}.png`, fullPage: true });
      result(errors.length === 0 && missing.length === 0 && calls.length > 0 && bad.length === 0 && !secrets.length && !stale,
        `${p.name} [${mode}]`, `calls=${[...new Set(calls.map((c) => c.method))].join(',') || '-'} jsErrors=${errors.length}` +
        (errors.length ? ' ' + errors.join(' | ') : '') + (missing.length ? ' missingText=' + JSON.stringify(missing) : '') +
        (bad.length ? ' badCalls=' + JSON.stringify(bad.slice(0, 2)) : '') + (secrets.length ? ' SECRET-LIKE=' + secrets : '') +
        (stale ? ' still-names-localhost:8000' : ''));
      await ctx.close();
    }
  }

  // ---- bridge behaviour (on Work Orders, a plain page) ----
  {
    const { page, ctx, calls } = await open('work-orders', '', 'error');
    const blocked = await page.evaluate(() => new Promise((res) => {
      appsmith.onModelChange((m) => { if (m.store.mesResp_blk1) res(m.store.mesResp_blk1); });
      appsmith.triggerEvent('onCall', { id: 'blk1', path: '/api/method/frappe.client.get_list', body: {} });
    }));
    result(blocked.ok === false && /Blocked/.test(blocked.msg) && !calls.some((c) => c.method.startsWith('frappe.')),
      'bridge: non-MES path blocked in the browser', JSON.stringify(blocked));

    const body = await page.evaluate(() => new Promise((res) => {
      appsmith.onModelChange((m) => { if (m.store.mesResp_ok1) res(m.store.mesResp_ok1); });
      appsmith.triggerEvent('onCall', { id: 'ok1', path: '/api/method/mes_work_orders', body: { status: 'Open', n: 2 } });
    }));
    const last = calls[calls.length - 1];
    result(body.ok === false && body.status === 417 && last.body === '{"status":"Open","n":2}',
      'bridge: JSON body sent, error reply shaped as AppSmith ({ok:false, data, status})', JSON.stringify(body).slice(0, 120));

    await page.evaluate(() => appsmith.triggerEvent('onPref', { key: 'sfPref_mes_operator_token', value: 'abc' }));
    await page.evaluate(() => appsmith.triggerEvent('onPref', { key: 'notAPref', value: 'x' }));
    const ls = await page.evaluate(() => [localStorage.getItem('mes-web:sfPref_mes_operator_token'), localStorage.getItem('mes-web:notAPref'),
      appsmith.model.store.sfPref_mes_operator_token]);
    result(ls[0] === '"abc"' && ls[1] === null && ls[2] === 'abc', 'bridge: onPref persists sfPref_* only', JSON.stringify(ls));

    const popup = ctx.waitForEvent('page', { timeout: 3000 }).catch(() => null);
    await page.evaluate(() => appsmith.triggerEvent('onNavigate', { page: 'http://mes.test/desk/work-order/WO-1', params: {} }));
    const pop = await popup;
    result(!!pop && page.url().endsWith('/mes/work-orders'), 'bridge: http(s) onNavigate opens a new window', pop ? pop.url() : 'no popup');

    await page.evaluate(() => appsmith.triggerEvent('onNavigate', { page: 'Work Order Detail', params: { name: 'MFG-WO-0001' } }));
    await page.waitForURL(/work-order-detail/, { timeout: 5000 }).catch(() => {});
    result(page.url() === ORIGIN + '/mes/work-order-detail?name=MFG-WO-0001', 'bridge: onNavigate maps the AppSmith page name to /mes/<slug>', page.url());
    await ctx.close();
  }
  {
    // The widget's own page menu (data-nav) goes through the bridge too.
    const { page, ctx } = await open('capacity', '', 'error');
    const link = await page.$('[data-nav="Schedule Board"]');
    if (link) { await link.click(); await page.waitForURL(/schedule-board/, { timeout: 5000 }).catch(() => {}); }
    result(!!link && page.url() === ORIGIN + '/mes/schedule-board', 'page menu: Capacity -> Schedule Board', page.url());
    await ctx.close();
  }
  {
    const { page, ctx } = await open('work-orders', '', 'error', {
      reply: () => ({ status: 403, body: { exc_type: 'SessionExpired', exception: 'frappe.exceptions.SessionExpired' } }) });
    await page.waitForTimeout(300);
    const shown = await page.evaluate(() => {
      const r = document.getElementById('mes-web-ui').shadowRoot.querySelector('.banner');
      return getComputedStyle(r).display !== 'none' ? r.textContent : '';
    });
    result(/session has ended/.test(shown), 'bridge: expired session shows the sign-in banner', shown.trim().slice(0, 80));
    await ctx.close();
  }
  {
    // Camera: the scanner's result takes AppSmith's CamScan path (storeValue sfCam) into the Shopfloor widget.
    const { page, ctx, calls, errors } = await open('shopfloor', '', 'error');
    const hasBtn = await page.evaluate(() => !document.getElementById('mes-web-ui').shadowRoot.querySelector('.cam').hidden);
    const before = calls.length;
    await page.evaluate(() => window.MESWebUI.found('WO-SCAN-TEST-0001'));
    await page.waitForTimeout(600);
    const after = calls.slice(before).map((c) => c.method + ' ' + (c.body || ''));
    const text = (await page.innerText('body')).replace(/\s+/g, ' ');
    const reached = after.some((c) => c.includes('WO-SCAN-TEST-0001')) || text.includes('WO-SCAN-TEST-0001');
    result(hasBtn && reached && errors.length === 0, 'camera: Camera scan button, detected code reaches handleScan',
      'newCalls=' + JSON.stringify(after).slice(0, 200));
    const noCam = await (async () => { const o = await open('plant-dashboard', '', 'error'); const v = await o.page.evaluate(() =>
      document.getElementById('mes-web-ui').shadowRoot.querySelector('.cam').hidden); await o.ctx.close(); return v; })();
    result(noCam === true, 'camera: no Camera scan button on pages without AppSmith CamScan');
    await ctx.close();
  }
  await browser.close();
  console.log(failures ? `${failures} FAILED` : 'ALL PASSED');
  process.exit(failures ? 1 : 0);
})();
