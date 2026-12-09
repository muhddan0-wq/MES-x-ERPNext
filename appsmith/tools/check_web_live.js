// Live check of the web MES on a running ERPNext (the sim at http://localhost:8010): signs in through the ERPNext
// login page, opens every MES page at /mes/<page> in headless Chromium and reports each page's MES calls (HTTP status)
// and JavaScript errors. Read-only: it only opens pages (their load-time calls are reads).
//
//   node appsmith/tools/check_web_live.js <base-url> <email> <password> [screenshot-dir] [--expect-oee]
//
// Fails when: the login fails, a page does not load, a page has an uncaught JS error, a load-time MES call answers
// 5xx / 403 / 404 / CSRF error, or a served page holds something that looks like an API key or secret.
// With --expect-oee the OEE engine (mes_oee) must answer on the Plant Dashboard and its card must render; the figures
// it shows (OEE / A / P / Q, when the day has production) are printed, for comparing with `simsession.py oee`.
let chromium, launchOpts = {};
try { ({ chromium } = require('playwright')); } catch (e) {
  ({ chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core'));
  launchOpts = { executablePath: process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe' };
}
const fs = require('fs');
const path = require('path');
const [base, email, password, shotArg, ...rest] = process.argv.slice(2);
const expectOee = [shotArg, ...rest].includes('--expect-oee');
const shotDir = shotArg && !shotArg.startsWith('--') ? shotArg : null;
if (!base || !email || !password) {
  console.error('usage: node check_web_live.js <base-url> <email> <password> [screenshot-dir] [--expect-oee]');
  process.exit(2);
}
if (shotDir) fs.mkdirSync(shotDir, { recursive: true });
const manifest = JSON.parse(fs.readFileSync(path.resolve(__dirname, '..', '..', 'repos', 'mes_web', 'mes_web', 'pages', 'pages.json'), 'utf8'));
const SECRET_PATTERNS = [/Authorization/i, /api[_-]?secret/i, /token\s+[0-9a-f]{10,}:[0-9a-f]{10,}/i, /ERPNEXT_API/];

(async () => {
  const browser = await chromium.launch(launchOpts);
  const ctx = await browser.newContext({ viewport: { width: 1400, height: 1000 } });
  const page = await ctx.newPage();
  let failures = 0;
  const out = (ok, label, extra) => { if (!ok) failures++; console.log(`${ok ? 'PASS' : 'FAIL'} ${label}${extra ? ' ' + extra : ''}`); };

  // Sign in with ERPNext's own login (the same POST /api/method/login the login page makes).
  const login = await page.request.post(base + '/api/method/login', { data: { usr: email, pwd: password } });
  out(login.ok(), `sign in as ${email}`, `HTTP ${login.status()}`);
  if (!login.ok()) { await browser.close(); process.exit(1); }

  for (const p of manifest.pages) {
    const errors = [], calls = [];
    const onErr = (e) => errors.push(e.message);
    const onResp = async (r) => {
      const m = /\/api\/method\/(mes_[a-z_]+)/.exec(r.url());
      if (m) {
        let note = '';
        if (r.status() >= 400) { try { const j = await r.json(); note = (j.exc_type || '') + ' ' + String(j.exception || j._server_messages || '').slice(0, 140); } catch (e) { /* not JSON */ } }
        calls.push({ method: m[1], status: r.status(), note });
      }
    };
    page.on('pageerror', onErr);
    page.on('response', onResp);
    const res = await page.goto(`${base}/mes/${p.slug}`, { waitUntil: 'load' });
    await page.waitForTimeout(3500);
    const html = res ? await res.text() : '';
    const secrets = SECRET_PATTERNS.filter((re) => re.test(html)).map(String);
    // A refused call that the page explains (e.g. Shopfloor before a station is chosen) is fine; these are not.
    const bad = calls.filter((c) => c.status >= 500 || c.status === 404 || (c.status === 403 && !/PermissionError/.test(c.note)) ||
      /CSRFTokenError|SessionExpired/.test(c.note));
    const text = (await page.innerText('body')).replace(/\s+/g, ' ');
    if (shotDir) await page.screenshot({ path: `${shotDir}/live-${p.slug}.png`, fullPage: false });
    out(res && res.status() === 200 && errors.length === 0 && bad.length === 0 && secrets.length === 0 && calls.length > 0,
      `${p.name} (/mes/${p.slug})`,
      `HTTP ${res && res.status()} calls=${calls.map((c) => c.method + ':' + c.status).join(',') || '-'} jsErrors=${errors.length}` +
      (errors.length ? ' ' + errors.join(' | ').slice(0, 300) : '') + (bad.length ? ' bad=' + JSON.stringify(bad).slice(0, 400) : '') +
      (secrets.length ? ' SECRET-LIKE=' + secrets : '') + `\n     text: ${text.slice(0, 160)}`);
    if (p.slug === 'plant-dashboard' && expectOee) {
      // The OEE engine (mes_oee) must answer and the card must render. Figures appear only when the day has production
      // (a freshly reset sim has none yet), so they are printed, not required.
      const card = await page.evaluate(() => (document.body.innerText || '').replace(/\s+/g, ' '));
      const oeeCall = calls.find((c) => c.method === 'mes_oee_dashboard');
      out(!!oeeCall && oeeCall.status === 200 && !/OEE engine not reachable|not installed/i.test(card) && /mes_oee engine/.test(card),
        'Plant Dashboard: OEE engine answers and the OEE card renders', oeeCall ? 'mes_oee_dashboard:' + oeeCall.status : 'no OEE call');
      const m = /OEE[^%]{0,60}?(\d+(?:\.\d+)?)%/.exec(card);
      console.log('     OEE card: ' + (m ? 'OEE ' + m[1] + '% ' : 'no figures yet (no production in the window) ') +
        (card.match(/(Availability|Performance|Quality)\s*[\d.]+%/g) || []).join(' · '));
    }
    page.off('pageerror', onErr);
    page.off('response', onResp);
  }
  await browser.close();
  console.log(failures ? `${failures} FAILED` : 'ALL PASSED');
  process.exit(failures ? 1 : 0);
})();
