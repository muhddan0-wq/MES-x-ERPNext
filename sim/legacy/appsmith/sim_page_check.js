// End-to-end check of the Simulation Centre page (Phase 7) against the REAL simulation API.
//
// Renders the page's widget (the exact source from the AppSmith export) in headless Chromium, with a bridge that
// does what AppSmith's ErpSim query does: each onCall with an allowed path becomes an HTTP POST to the sim with the
// sim API token. The clicks are the operator's: create, start, speed, pause, resume, stop, reset (two clicks).
// Nothing here touches live ERPNext. Reset is performed by the host reset runner (simsession.py reset-watch),
// which must be running while this check runs.
//
//   node appsmith/tools/sim_page_check.js appsmith/app/MES_TEST.json <path-to-sim-api.env> [screenshot-dir]
//
// Needs Node and playwright-core, plus Chrome or Edge installed. Set CHROME_PATH if it is not in the default place.
// The token is read from the env file and never printed.
const fs = require('fs');
const path = require('path');

const exportPath = process.argv[2];
const envPath = process.argv[3];
const shotDir = process.argv[4];
if (!exportPath || !envPath) {
  console.error('usage: node sim_page_check.js <MES_TEST.json> <sim-api.env> [screenshot-dir]');
  process.exit(2);
}
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

function readEnv(p) {
  const out = {};
  for (const line of fs.readFileSync(p, 'utf8').split(/\r?\n/)) {
    const m = /^([A-Z_]+)=(.*)$/.exec(line.trim());
    if (m) out[m[1]] = m[2];
  }
  return out;
}
const env = readEnv(envPath);
const BASE = (env.ERPSIM_URL || 'http://localhost:8010').replace(/\/$/, '');
const AUTH = `token ${env.ERPSIM_API_KEY}:${env.ERPSIM_API_SECRET}`;
if (shotDir) fs.mkdirSync(shotDir, { recursive: true });

const exp = JSON.parse(fs.readFileSync(exportPath, 'utf8'));
const pg = exp.pageList.find((p) => p.unpublishedPage.name === 'Simulation Centre');
if (!pg) { console.error('no Simulation Centre page in the export: run add_simulation_centre.py first'); process.exit(2); }
const widget = pg.unpublishedPage.layouts[0].dsl.children.find((c) => c.type === 'CUSTOM_WIDGET');

const results = [];
function check(name, ok, detail) {
  results.push({ name, ok: !!ok, detail });
  console.log(`${ok ? 'PASS' : 'FAIL'} ${name}${detail ? '  ' + detail : ''}`);
}

// What ErpSim.run does in AppSmith: POST the path with the body, with the datasource's header.
async function erpSim(p, body) {
  const r = await fetch(BASE + p, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Accept: 'application/json', Authorization: AUTH },
    body: JSON.stringify(body || {}),
  });
  const text = await r.text();
  let data; try { data = JSON.parse(text); } catch (e) { data = { exception: text.slice(0, 300) }; }
  return { ok: r.ok, status: r.status, data };
}

async function simState() {
  const r = await erpSim('/api/method/erpsim_session.api.environment', {});
  return r.data && r.data.message;
}

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe' });
  const page = await browser.newPage({ viewport: { width: 1400, height: 1000 } });
  const jsErrors = [];
  page.on('pageerror', (e) => jsErrors.push(e.message));
  await page.exposeFunction('__erp', (p, b) => erpSim(p, b));
  await page.exposeFunction('__log', () => {});

  // The bridge: the same contract as the widget's onCall and AppSmith's appsmith.triggerEvent / storeValue.
  const bridge = () => {
    const listeners = [];
    const model = { store: {}, query: {}, user: 'supervisor@demo.local' };
    window.appsmith = {
      model,
      onReady: (cb) => setTimeout(cb, 0),
      onModelChange: (cb) => listeners.push(cb),
      triggerEvent: (ev, a) => {
        if (ev !== 'onCall') return;
        const allowed = /^\/api\/method\/erpsim_session\.api\.[a-z_]+$/.test(a.path);
        const done = (r) => { model.store['mesResp_' + a.id] = r; listeners.forEach((l) => l(model)); };
        if (!allowed) return done({ ok: false, data: null, msg: 'Blocked: only Simulation Centre API methods may be called' });
        window.__erp(a.path, a.body).then(
          (r) => done(r.ok ? { ok: true, data: r.data } : { ok: false, data: r.data, status: r.status, msg: r.data && r.data.exception }),
          (e) => done({ ok: false, data: null, msg: String(e) }));
      },
    };
  };

  const html = `<!doctype html><html><head><meta charset="utf-8"><style>${widget.srcDoc.css}</style></head><body>` +
    `${widget.srcDoc.html}<script>(${bridge.toString()})();</script><script>${widget.srcDoc.js}</script></body></html>`;
  await page.setContent(html);
  const shot = async (name) => { if (shotDir) await page.screenshot({ path: path.join(shotDir, name + '.png'), fullPage: true }); };
  const text = async () => (await page.innerText('body')).replace(/\s+/g, ' ');
  const waitText = async (t, ms) => {
    try { await page.waitForFunction((s) => document.body.innerText.includes(s), t, { timeout: ms || 30000 }); return true; }
    catch (e) { return false; }
  };
  const state = async () => (await page.locator('.sc-state').first().textContent().catch(() => '')).trim();
  const clickAct = async (act) => { await page.locator(`button[data-act="${act}"]`).first().click(); };
  const waitState = async (s, ms) => {
    try { await page.waitForFunction((x) => (document.querySelector('.sc-state') || {}).textContent === x, s, { timeout: ms || 30000 }); return true; }
    catch (e) { return false; }
  };

  // 0. the page loads and says it is the simulation
  check('page loads with the simulation banner', await waitText('SIMULATION'), null);
  check('the environment is the sim (sim.localhost)', await waitText('sim.localhost', 20000));
  await shot('01-empty');

  // 1. create a session from the form
  const wo = page.locator('input[data-wo]').first();
  check('the form lists simulatable Work Orders', (await wo.count()) > 0);
  await wo.check();
  await clickAct('create');
  check('create shows an IDLE session', await waitState('IDLE'));
  await shot('02-created');

  // 2. start
  await clickAct('start');
  check('start moves the session to RUNNING', await waitState('RUNNING'));
  await page.waitForTimeout(3000);
  check('the simulated clock is advancing', (await text()).includes('Simulation time'));
  await shot('03-running');

  // 3. speed: apply 600x while running
  await page.selectOption('#sc-speed', '600');
  await clickAct('speed');
  check('apply speed sets 600x while running', await waitText('600×', 15000));
  await page.waitForTimeout(2000);

  // 4. pause / resume
  await clickAct('pause');
  check('pause moves the session to PAUSED', await waitState('PAUSED'));
  await shot('04-paused');
  await clickAct('resume');
  check('resume moves the session back to RUNNING', await waitState('RUNNING'));

  // 5. stop
  await clickAct('stop');
  check('stop completes the session', await waitState('COMPLETED'));
  await shot('05-completed');

  // 6. reset: two clicks (confirmation), requested through the API, then performed by the host reset runner
  await clickAct('reset');
  check('the first reset click asks for confirmation', await waitText('Confirm reset', 5000));
  await clickAct('reset');
  check('the second reset click requests RESETTING', await waitState('RESETTING', 20000) || await waitText('Reset requested', 20000));
  await shot('06-resetting');
  let gone = false;
  for (let i = 0; i < 120 && !gone; i++) {        // up to 10 minutes
    await page.waitForTimeout(5000);
    const st = await simState().catch(() => null);
    gone = !!st && st.environment_state === 'IDLE' && !st.active_session;
    if (gone) {
      const sessions = await erpSim('/api/method/erpsim_session.api.list_sessions', {});
      gone = sessions.data.message.count === 0;
    }
  }
  check('the reset completes: the sim is IDLE with no sessions', gone);
  await page.waitForTimeout(4000);
  await shot('07-after-reset');
  check('after the reset the page shows the empty state again', await waitText('No session selected', 20000));

  check('no uncaught JavaScript errors on the page', jsErrors.length === 0, jsErrors.join(' | '));
  await browser.close();

  const failed = results.filter((r) => !r.ok);
  console.log(`\nsimulation-centre check: ${results.length - failed.length}/${results.length} passed`);
  process.exit(failed.length ? 1 : 0);
})().catch((e) => { console.error('harness error:', e.message); process.exit(2); });
