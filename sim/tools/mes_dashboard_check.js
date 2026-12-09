// Phase 11: the MES Plant Dashboard's machine view on the SIM MES (AppSmith on 8082), checked in a real browser.
//
//   node sim/tools/mes_dashboard_check.js <sim MES env file> <expected.json> [shot-dir] [appsmith|web]
//
// web (2026-12-09): the web MES served by the sim ERPNext itself, http://localhost:8010/mes/plant-dashboard, signed in
// with ERPNext's login (the same admin email and password). appsmith (default): AppSmith on 8082, as below.
// Signs in to http://localhost:8082 as the sim MES admin (MES_ADMIN_EMAIL / MES_ADMIN_PASSWORD from the env file,
// which stays outside git; the password is never printed), opens the Plant Dashboard with ?view=machines&range=yesterday
// and checks every machine tile against expected.json (written by `python sim/simsession.py mes-oee-test` from
// mes_oee_board for the same day): ring %, good parts, the A · P · Q line, header state colour, and the plant line.
// Then opens one machine's detail and checks its OEE, and goes back to the plant view.
// Needs playwright-core (PLAYWRIGHT_CORE=<path>) and Chrome (CHROME_PATH, default the Windows install).
const fs = require('fs');
const path = require('path');
let chromium, launchOpts = {};
if (process.env.PLAYWRIGHT_CORE) {
  ({ chromium } = require(process.env.PLAYWRIGHT_CORE));
  launchOpts = { executablePath: process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe' };
} else {
  ({ chromium } = require('playwright'));
}

const [envFile, expFile, shotDirArg, modeArg] = process.argv.slice(2);
const shotDir = shotDirArg && shotDirArg !== '-' ? shotDirArg : null;
const WEB = modeArg === 'web';
if (!envFile || !expFile) { console.error('usage: mes_dashboard_check.js <env> <expected.json> [shots]'); process.exit(2); }
const env = Object.fromEntries(fs.readFileSync(envFile, 'utf8').split(/\r?\n/).filter((l) => l.includes('=') && !l.startsWith('#'))
  .map((l) => [l.slice(0, l.indexOf('=')).trim(), l.slice(l.indexOf('=') + 1).trim()]));
const exp = JSON.parse(fs.readFileSync(expFile, 'utf8'));
const BASE = WEB ? 'http://localhost:8010' : 'http://localhost:8082';
if (shotDir) fs.mkdirSync(shotDir, { recursive: true });

const pct = (f) => (f === null || f === undefined ? '–' : Math.round(100 * f) + '%');
const mtxt = (f) => (f === null || f === undefined ? '–' : (100 * f).toLocaleString('en-MY', { maximumFractionDigits: f >= 1 ? 0 : 1 }) + '%');
const STATE_CLASS = { running: ['run'], idle: ['idle'], stopped: ['stop', 'down'], no_data: ['nodata'] };

let failures = 0;
function check(label, ok, detail) {
  if (!ok) failures++;
  console.log(`${ok ? 'PASS' : 'FAIL'} ${label}${detail ? '  ' + JSON.stringify(detail) : ''}`);
}

async function widgetFrame(page, selector, timeoutMs) {
  const end = Date.now() + timeoutMs;
  while (Date.now() < end) {
    for (const f of page.frames()) {
      try { if (await f.$(selector)) return f; } catch (e) { /* frame navigating */ }
    }
    await page.waitForTimeout(500);
  }
  return null;
}

(async () => {
  const browser = await chromium.launch(launchOpts);
  const ctx = await browser.newContext({ viewport: { width: 1600, height: 1000 } });
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', (e) => errors.push(e.message));
  try {
    let url;
    if (WEB) {
      const login = await page.request.post(BASE + '/api/method/login', { data: { usr: env.MES_ADMIN_EMAIL, pwd: env.MES_ADMIN_PASSWORD } });
      check('signed in to the sim ERPNext (8010) as the MES admin', login.ok(), { status: login.status() });
      url = BASE + '/mes/plant-dashboard?view=machines&range=yesterday';
    } else {
    await page.goto(BASE + '/user/login', { waitUntil: 'domcontentloaded' });
    await page.request.get(BASE + '/api/v1/users/me');
    const xsrf = ((await ctx.cookies(BASE)).find((c) => c.name === 'XSRF-TOKEN') || {}).value || '';
    const login = await page.request.post(BASE + '/api/v1/login', {
      form: { username: env.MES_ADMIN_EMAIL, password: env.MES_ADMIN_PASSWORD },
      headers: { 'X-Requested-By': 'Appsmith', 'X-XSRF-TOKEN': xsrf, Origin: BASE }, maxRedirects: 0 });
    const me = await (await page.request.get(BASE + '/api/v1/users/me')).json();
    check('signed in to the sim MES (8082) as its admin', me.data && me.data.email === env.MES_ADMIN_EMAIL, { status: login.status() });
    const ws = (await (await page.request.get(BASE + '/api/v1/workspaces/home')).json()).data[0];
    let apps = (await (await page.request.get(BASE + '/api/v1/applications/home?workspaceId=' + ws.id)).json()).data;
    apps = Array.isArray(apps) ? apps : apps.applications;
    const app = apps.find((a) => a.name === 'MES');
    const pages = (await (await page.request.get(BASE + '/api/v1/pages?applicationId=' + app.id + '&mode=PUBLISHED')).json()).data;
    const pd = (pages.pages || pages).find((p) => p.name === 'Plant Dashboard');
    url = `${BASE}/app/${app.slug || 'mes'}/${pd.slug || 'plant-dashboard'}-${pd.id}?view=machines&range=yesterday`;
    }
    console.log('open', url);
    await page.goto(url, { waitUntil: 'domcontentloaded' });
    const frame = await widgetFrame(page, '.mv-tile', 120000);
    check('the machine view rendered tiles', !!frame);
    if (!frame) throw new Error('no machine tiles');
    await page.waitForTimeout(1500);
    if (shotDir) await page.screenshot({ path: path.join(shotDir, '1-machines.png'), fullPage: true });
    const foot = await frame.$eval('.mv-foot', (e) => e.innerText);
    const plantOk = foot.includes('OEE ' + mtxt(exp.plant.oee));
    // Phase 13: if it does not match, say whether it matches mes_oee_board over EVERY workstation instead (the page's
    // machine view asked before its plant-floor list had loaded); still a failure
    const asAll = !plantOk && exp.plant_all && foot.includes('A ' + mtxt(exp.plant_all.availability));
    check('plant line (all plant-floor machines) = mes_oee_board plant OEE for ' + exp.day, plantOk,
      { foot, want: mtxt(exp.plant.oee), ...(asAll ? { note: 'the page shows mes_oee_board over every workstation (no list): its plant-floor list had not loaded yet' } : {}) });
    for (const name of exp.names) {
      const t = exp.tiles[name];
      const tile = await frame.$(`.mv-tile[data-ws="${name}"]`);
      if (!tile) { check(name + ': tile present', false); continue; }
      const txt = (await tile.innerText()).replace(/\s+/g, ' ');
      const head = await tile.$eval('.mv-th', (e) => e.className);
      const over = ['availability', 'performance', 'quality'].some((k) => t[k] !== null && t[k] > 1);
      const ring = over ? mtxt(t.oee) : pct(t.oee);
      const apq = `A ${pct(t.availability)} · P ${pct(t.performance)} · Q ${pct(t.quality)}`;
      check(`${name}: ring ${ring}, ${t.good_units} good parts, "${apq}"`,
        txt.includes(ring) && txt.includes(String(t.good_units)) && txt.includes(apq), { txt: txt.slice(0, 200) });
      check(`${name}: header colour is the MES state (${t.state})`, STATE_CLASS[t.state].some((c) => head.split(' ').includes(c)), { head });
      if (over) check(`${name}: over 100 % shown amber with "check data"`, txt.includes('check data') && (await tile.getAttribute('class')).includes('over'));
    }
    const first = exp.names[0];
    await frame.click(`.mv-tile[data-ws="${first}"]`);
    const det = await widgetFrame(page, '.mv-rings', 60000);
    check(first + ': detail opened', !!det);
    if (det) {
      await page.waitForTimeout(1000);
      const dtxt = (await det.$eval('#app', (e) => e.innerText)).replace(/\s+/g, ' ').toLowerCase();   // headings are CSS-uppercased
      const want = mtxt(exp.tiles[first].oee);
      check(`${first}: detail OEE ${want}, charts and downtime by reason`, dtxt.includes(want.toLowerCase()) && dtxt.includes('good quantity')
        && dtxt.includes('downtime by reason') && dtxt.includes('data checks and issues'), { head: dtxt.slice(0, 160) });
      if (shotDir) await page.screenshot({ path: path.join(shotDir, '2-detail-' + first + '.png'), fullPage: true });
      await det.click('[data-mv="back"]');
      await page.waitForTimeout(1500);
      const back = await widgetFrame(page, '.mv-grid', 30000);
      check('back button returns to the machine overview', !!back);
      if (back) {
        await back.click('[data-view="plant"]');
        const plant = await widgetFrame(page, '.pd-oee-card', 60000);
        check('the existing plant view still renders (OEE card)', !!plant);
        if (plant) { await page.waitForTimeout(2500); if (shotDir) await page.screenshot({ path: path.join(shotDir, '3-plant.png'), fullPage: true }); }
      }
    }
    check('no JavaScript errors on the page', errors.length === 0, errors.slice(0, 3));
  } catch (e) {
    check('dashboard check aborted', false, { error: String(e && e.message || e).slice(0, 300) });
  } finally {
    await browser.close();
  }
  console.log(failures ? `${failures} FAILED` : 'ALL PASSED');
  process.exit(failures ? 1 : 0);
})();
