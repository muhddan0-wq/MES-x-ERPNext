// Smoke test for web-preview/index.html: opens the page list and every MES page in headless Chromium, checks there is
// no JavaScript error, that the Plant Dashboard shows the sample OEE (70.4 %) and machine tiles, and that a widget's
// own page menu moves to another page.
//
//   node web-preview/check_preview.js [base-url]
//
// Without a base URL it opens index.html straight from disk (file://). With one (for example after
// `python -m http.server 8090` in the repo folder: http://localhost:8090/web-preview/) it tests that.
const path = require('path');
const { pathToFileURL } = require('url');
const { chromium } = require('playwright');

const base = process.argv[2] || pathToFileURL(path.join(__dirname, 'index.html')).href;
const pages = ['work-orders', 'work-order-detail', 'new-plan', 'schedule-board', 'capacity', 'workstation-queue',
  'shopfloor', 'plant-dashboard', 'shopfloor-admin'];

(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1400, height: 1000 } });
  const errors = [];
  let fail = 0;
  const out = (ok, label, extra) => { if (!ok) fail++; console.log(`${ok ? 'PASS' : 'FAIL'} ${label}${extra ? '  ' + extra : ''}`); };
  page.on('pageerror', (e) => errors.push(e.message));

  await page.goto(base);
  const links = await page.$$eval('a.card', (a) => a.length);
  out(links === pages.length && !errors.length, 'page list', `${links} pages`);

  for (const s of pages.concat(['plant-dashboard&view=machines'])) {
    errors.length = 0;
    await page.goto(base + '?mes_page=' + s);
    await page.waitForTimeout(1200);
    const t = (await page.innerText('body')).replace(/\s+/g, ' ');
    const ok = errors.length === 0 && t.length > 40 && (s !== 'plant-dashboard' || t.includes('70.4%'))
      && (!s.includes('machines') || t.includes('P1-DRL-01'));
    out(ok, s, (errors.length ? 'errors=' + errors.join(' | ') + ' ' : '') + t.slice(0, 90));
  }

  errors.length = 0;
  await page.goto(base + '?mes_page=capacity');
  await page.waitForTimeout(800);
  await page.click('[data-nav="Plant Dashboard"]');
  await page.waitForTimeout(1500);
  out(page.url().includes('mes_page=plant-dashboard') && (await page.innerText('body')).includes('70.4%') && !errors.length,
    'page menu: Capacity -> Plant Dashboard', page.url().split('/').pop());

  await browser.close();
  console.log(fail ? `${fail} FAILED` : 'ALL PASSED');
  process.exit(fail ? 1 : 0);
})();
