// End-to-end check of the sim console (Phase 8) against the REAL simulation site, in Chrome.
//
// Opens http://localhost:8010/sim-console as the sim API user (token header on every request), then drives it the
// way an operator would and changes the simulation from the simulator side at the same time:
//   - MES side (page buttons): create, start, workflow "Next step" (load ... start operation, produce with a reject),
//     a machine state change (SETUP), pause, stop, reset (two clicks).
//   - Simulator side (API calls from this script, ENGINE source): breakdown, repair start, repair complete.
// After each change it waits for the page to show it, without reloading the page (a marker on window must survive),
// and checks the event feed grew. It also blocks the events call for a moment and checks the page says STALE
// instead of showing old data as live. The reset is performed by `simsession.py reset-watch --once`.
// Phase 10: a produce faster than the running time allows is refused from the page (then the clock is sped up).
// Phase 9: after the produce step it checks the OEE card (plant tiles equal api.oee for the same window, a row per
// machine, reconciliation tags, loss Pareto and suggestions, Recalculate with another setup allowance).
//
//   node sim/tools/console_check.js <path-to-sim-api.env> [screenshot-dir]
//
// Needs Node, playwright-core (PLAYWRIGHT_CORE=<path> if not resolvable) and Chrome (CHROME_PATH). Needs an idle sim.
// Live ERPNext is never touched. The token is read from the env file and never printed.
const fs = require('fs');
const path = require('path');
const { execFileSync } = require('child_process');

const envPath = process.argv[2];
const shotDir = process.argv[3];
if (!envPath) { console.error('usage: node console_check.js <sim-api.env> [screenshot-dir]'); process.exit(2); }
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const REPO = path.resolve(__dirname, '..', '..');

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
if (!/:8010$/.test(BASE)) { console.error('refusing: the sim URL is not the sim port 8010'); process.exit(2); }
const AUTH = `token ${env.ERPSIM_API_KEY}:${env.ERPSIM_API_SECRET}`;
if (shotDir) fs.mkdirSync(shotDir, { recursive: true });

const results = [];
function check(name, ok, detail) {
  results.push({ name, ok: !!ok, detail });
  console.log(`${ok ? 'PASS' : 'FAIL'} ${name}${detail ? '  ' + detail : ''}`);
}

async function api(method, args, verb) {
  verb = verb || 'POST';
  let url = `${BASE}/api/method/erpsim_session.api.${method}`;
  const opts = { method: verb, headers: { Authorization: AUTH, Accept: 'application/json', 'Content-Type': 'application/json' } };
  if (verb === 'GET') { const q = new URLSearchParams(args || {}); if ([...q].length) url += '?' + q; } else opts.body = JSON.stringify(args || {});
  const r = await fetch(url, opts);
  const j = await r.json();
  if (!r.ok) throw new Error(`${method}: HTTP ${r.status} ${j.exc_type || ''}`);
  return j.message;
}

function py(code) {
  return execFileSync('python', ['-c', `import sys; sys.path.insert(0, 'sim'); import simsession as s; ${code}`],
    { cwd: REPO, encoding: 'utf8' }).trim();
}

(async () => {
  const env0 = await api('environment', {}, 'GET');
  if (env0.active_session) { console.error(`an active session exists (${env0.active_session}); reset first`); process.exit(2); }
  const WO = py('print(s._workflow_candidates()[0])');
  const browser = await chromium.launch({ executablePath: process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe' });
  const ctx = await browser.newContext({ viewport: { width: 1500, height: 1100 }, extraHTTPHeaders: { Authorization: AUTH } });
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', (e) => errors.push(e.message));
  // Network failures are expected here (the blocked call, the 404 once the reset wipes the session, the sim
  // restarting during the reset); the browser logs them as "Failed to load resource". Only script errors count.
  const netErrors = [];
  page.on('console', (m) => { if (m.type() === 'error') (/^Failed to load resource/.test(m.text()) ? netErrors : errors).push(m.text()); });
  const shot = async (n) => { if (shotDir) await page.screenshot({ path: path.join(shotDir, n + '.png'), fullPage: true }); };
  const waitFor = async (name, fn, arg, timeout) => {
    try { await page.waitForFunction(fn, arg, { timeout: timeout || 15000 }); return true; } catch (e) { check(name, false, 'timed out'); return false; }
  };
  const tileState = (ws) => page.evaluate((w) => { const t = document.querySelector(`.m[data-ws="${CSS.escape(w)}"] [data-state]`); return t && t.textContent; }, ws);
  const feedCount = () => page.evaluate(() => document.querySelectorAll('#feed [data-seq]').length);
  const click = (sel) => page.evaluate((s) => { const b = document.querySelector(s); if (!b || b.disabled) throw new Error('not clickable: ' + s); b.click(); }, sel);

  try {
    const resp = await page.goto(BASE + '/sim-console', { waitUntil: 'domcontentloaded' });
    check('the console page is served by the sim site', resp.status() === 200 && (await page.title()) === 'ERPsim console', `status ${resp.status()}`);
    await page.evaluate(() => { window.__noReload = 'marker'; });
    if (await waitFor('page goes live with no session', () => /live/.test(document.getElementById('h-live').textContent) && /No session selected/.test(document.body.textContent)))
      check('page goes live with no session', true);

    // -- MES side: create and start
    await page.waitForSelector(`input[data-wo="${WO}"]`);
    await page.evaluate((wo) => { const c = document.querySelector(`input[data-wo="${wo}"]`); c.click(); }, WO);
    await click('button[data-act="create"]');
    if (await waitFor('create from the page gives an IDLE session with machines', () => /IDLE/.test((document.querySelector('#left .kv') || {}).textContent || '') && document.querySelectorAll('.m').length > 0))
      check('create from the page gives an IDLE session with machines', true, `${await page.evaluate(() => document.querySelectorAll('.m').length)} machines`);
    const sid = (await api('list_sessions', { limit: 1 }, 'GET')).sessions[0].name;
    await click('button[data-act="start"]');
    if (await waitFor('start from the page: RUNNING', () => /RUNNING/.test(document.querySelector('#left .kv').textContent)))
      check('start from the page: RUNNING', true, sid);

    // -- MES side: the production steps through "Next step" until operation 1 runs
    let ws1 = null;
    for (let i = 0; i < 6 && !ws1; i++) {
      await page.waitForFunction((wo) => { const b = document.querySelector(`button[data-act="next"][data-wo="${wo}"]`); return b && !b.disabled; }, WO, { timeout: 15000 });
      await click(`button[data-act="next"][data-wo="${WO}"]`);
      await page.waitForFunction(() => /done|refused/.test((document.getElementById('notice') || {}).textContent || ''), null, { timeout: 30000 });
      const m = await api('monitor', { session: sid }, 'GET');
      const run = m.machines.find((x) => x.machine_state === 'RUNNING');
      if (run) ws1 = run.workstation;
    }
    if (ws1 && await waitFor('Next step x4 from the page: operation 1 RUNNING on its machine', (w) => { const t = document.querySelector(`.m[data-ws="${CSS.escape(w)}"] [data-state]`); return t && t.textContent === 'RUNNING'; }, ws1))
      check('Next step x4 from the page: operation 1 RUNNING on its machine', true, ws1);
    await shot('1-running');

    // -- Simulator side: breakdown, repair start, repair complete (ENGINE) show without a reload
    for (const [action, expect] of [['breakdown', 'DOWN'], ['repair_start', 'REPAIRING'], ['repair_complete', 'RUNNING']]) {
      const before = await feedCount();
      await api('workflow_machine', { session: sid, work_order: WO, operation: 1, action });
      const ok = await waitFor(`simulator ${action}: page shows ${expect}`, ([w, e, n]) => {
        const t = document.querySelector(`.m[data-ws="${CSS.escape(w)}"] [data-state]`);
        return t && t.textContent === e && document.querySelectorAll('#feed [data-seq]').length > n;
      }, [ws1, expect, before]);
      if (ok) check(`simulator ${action}: page shows ${expect} and the new event, no reload`, await page.evaluate(() => window.__noReload === 'marker'), `feed ${before} -> ${await feedCount()}`);
      if (expect === 'DOWN') {
        const txt = await page.evaluate((w) => document.querySelector(`.m[data-ws="${CSS.escape(w)}"]`).textContent, ws1);
        check('the DOWN tile shows the breakdown and the paused job', /Breakdown DOWN/.test(txt) && /PAUSED/.test(txt));
        await shot('2-down');
      }
    }
    const brk = await page.evaluate(() => document.body.textContent);
    check('the breakdowns table lists the closed episode', /Breakdowns and repairs/.test(brk) && /CLOSED/.test(brk));

    // -- MES side: a machine state change on another machine (SETUP)
    const m1 = await api('monitor', { session: sid }, 'GET');
    const ws2 = m1.machines.find((x) => x.workstation !== ws1 && x.machine_state === 'IDLE').workstation;
    await page.evaluate((w) => {
      const sel = document.querySelector(`select[data-move="${CSS.escape(w)}"]`);
      sel.value = 'SETUP|changeover';
      document.querySelector(`button[data-act="move"][data-ws="${CSS.escape(w)}"]`).click();
    }, ws2);
    if (await waitFor('a state change from the page: SETUP', (w) => { const t = document.querySelector(`.m[data-ws="${CSS.escape(w)}"] [data-state]`); return t && t.textContent === 'SETUP'; }, ws2)) {
      const m2 = await api('monitor', { session: sid }, 'GET');
      check('a state change from the page reaches the backend (SETUP, MANUAL) and shows on the tile',
        m2.machines.find((x) => x.workstation === ws2).machine_state === 'SETUP', ws2);
    }

    // -- Phase 10: producing the whole quantity straight away is faster than the routing allows: refused from the page
    await page.waitForFunction((wo) => { const b = document.querySelector(`button[data-act="next"][data-wo="${wo}"]`); return b && !b.disabled && document.getElementById('rej-' + wo); }, WO, { timeout: 15000 });
    await page.evaluate((wo) => { document.getElementById('rej-' + wo).value = '1'; document.querySelector(`button[data-act="next"][data-wo="${wo}"]`).click(); }, WO);
    await page.waitForFunction(() => /produce: done|refused/.test(document.getElementById('notice').textContent), null, { timeout: 30000 });
    const fast = await page.evaluate(() => document.getElementById('notice').textContent);
    check('Phase 10: produce faster than the running time allows is refused from the page, with the reason',
      /refused/.test(fast) && /faster than the ideal cycle time allows/.test(fast), fast.slice(0, 200));
    // give the machine enough running time (6 simulated hours at 3600x, about 6 s), then produce from the page
    await api('set_speed', { session: sid, time_speed: 3600 });
    for (let i = 0; i < 60; i++) {
      const mm = await api('monitor', { session: sid }, 'GET');
      if ((mm.machines.find((x) => x.workstation === ws1).time_groups.running || 0) >= 6 * 3600) break;
      await page.waitForTimeout(500);
    }
    await api('set_speed', { session: sid, time_speed: 60 });

    // -- MES side: produce with one reject; quantities agree with ERPNext
    await page.waitForFunction((wo) => { const b = document.querySelector(`button[data-act="next"][data-wo="${wo}"]`); return b && !b.disabled && document.getElementById('rej-' + wo); }, WO, { timeout: 15000 });
    await page.evaluate((wo) => { document.getElementById('rej-' + wo).value = '1'; document.querySelector(`button[data-act="next"][data-wo="${wo}"]`).click(); }, WO);
    await page.waitForFunction(() => /produce: done|refused/.test(document.getElementById('notice').textContent), null, { timeout: 30000 });
    const m3 = await api('monitor', { session: sid }, 'GET');
    const w3 = m3.work_orders.find((x) => x.work_order === WO);
    if (await waitFor('the page shows the rejected unit', () => /1 rejected/.test(document.body.textContent)))
      check('produce with 1 reject from the page: page shows it and the monitor matches ERPNext',
        w3.rejected_total === 1 && w3.quantities_match && /matches ERPNext/.test(await page.evaluate(() => document.body.textContent)),
        `good ${w3.good_out}, rejected ${w3.rejected_total}`);
    await shot('3-produced');

    // -- Phase 9: the OEE card shows the mes_oee engine's figures for this session, refreshed by the events
    if (await waitFor('the OEE card shows the plant tiles and a row per machine', (n) => {
      const c = document.getElementById('oee-card');
      return c && c.querySelectorAll('[data-kpi]').length === 4 && c.querySelectorAll('tr[data-ws]').length === n
        && typeof S !== 'undefined' && S.oee && S.oeeRev === S.mon.revision;
    }, m3.machines.length, 30000)) {
      const pg = await page.evaluate(() => ({ at: S.oee.window.sim_seconds, oee: S.oee.plant.oee, a: S.oee.plant.availability,
        tile: document.querySelector('#oee-card [data-kpi="oee"] b').textContent, units: S.oee.plant.total_units,
        recon: document.querySelector('#oee-card').textContent, sug: document.querySelectorAll('#oee-card ol.sug li').length,
        par: document.querySelectorAll('#oee-card table.pareto tbody tr').length }));
      const o = await api('oee', { session: sid, at_sim_seconds: pg.at }, 'GET');
      const fmt = (v) => (v == null ? '–' : (100 * v).toFixed(1) + '%');
      check('OEE card: plant OEE and availability equal api.oee for the same window; the tile shows it',
        o.plant.oee === pg.oee && o.plant.availability === pg.a && pg.tile === fmt(o.plant.oee), `OEE ${pg.tile}, A ${fmt(pg.a)}`);
      const made = w3.operations.reduce((t, x) => t + Number(x.good || 0) + Number(x.rejected || 0), 0);
      check('OEE card: units are the units produced so far (good + rejected over the operations)',
        pg.units === made && o.plant.total_units === made, `units ${pg.units}, produced ${made}`);
      check('OEE card: reconciliation shown (time buckets reconcile, units match ERPNext Job Cards)',
        /time buckets reconcile/.test(pg.recon) && /units match ERPNext Job Cards/.test(pg.recon));
      check('OEE card: loss Pareto and suggestions listed (the breakdown is a loss)', pg.par > 0 && pg.sug > 0,
        `${pg.par} Pareto rows, ${pg.sug} suggestions`);
      await page.evaluate(() => { document.getElementById('allow').value = '0'; document.querySelector('button[data-act="oee"]').click(); });
      if (await waitFor('Recalculate with a 0 min setup allowance', () => S.oee && S.oee.setup_allowance_minutes === 0, null, 30000))
        check('Recalculate with another setup allowance re-reads the OEE (allowance 0)', true);
      await shot('3b-oee');
    }

    // -- a failed read is shown as STALE, not as live data
    await page.route('**/erpsim_session.api.events*', (r) => r.abort());
    if (await waitFor('a failed read marks the page STALE', () => /STALE/.test(document.getElementById('h-live').textContent) && document.body.classList.contains('stale')))
      check('a failed read marks the page STALE and greys the monitor', true);
    await shot('4-stale');
    await page.unroute('**/erpsim_session.api.events*');
    if (await waitFor('the page recovers when reads work again', () => /live/.test(document.getElementById('h-live').textContent) && !document.body.classList.contains('stale')))
      check('the page recovers to live when reads work again', true);

    // -- pause, stop, reset (two clicks; the host runner performs it)
    await click('button[data-act="pause"]');
    if (await waitFor('pause from the page', () => /PAUSED/.test(document.querySelector('#left .kv').textContent))) check('pause from the page: PAUSED', true);
    await click('button[data-act="stop"]');
    if (await waitFor('stop from the page', () => /COMPLETED/.test(document.querySelector('#left .kv').textContent))) check('stop from the page: COMPLETED', true);
    await click('button[data-act="reset"]');
    await click('button[data-act="reset"]');
    if (await waitFor('reset requested from the page', () => /RESETTING/.test(document.querySelector('#left .kv').textContent))) check('reset (two clicks) from the page: RESETTING', true);
    const out = execFileSync('python', ['sim/simsession.py', 'reset-watch', '--once'], { cwd: REPO, encoding: 'utf8' });
    check('the host reset runner performed the reset', /reset done/.test(out), out.trim().split(/\r?\n/).pop());
    if (await waitFor('after the reset the page shows no session', () => /No session selected/.test(document.body.textContent) && /live/.test(document.getElementById('h-live').textContent), null, 30000))
      check('after the reset the page shows no session (nothing stale), still no reload', await page.evaluate(() => window.__noReload === 'marker'));
    await shot('5-after-reset');

    // -- Phase 13 (Phase 12's one-off check, folded in): the Generator card while the runner service ticks a run.
    //    Same page, no reload: the runner line, then a manual breakdown -> the waiting operation, the re-plan count
    //    and the "Absorbed manual events" list. Cleaned up with a guarded reset (one at a time).
    let rs = (await api('runner_status', {}, 'GET')).runner;
    if (!rs || rs.age_s == null || rs.age_s > 15) {
      execFileSync('python', ['sim/erpsim.py', 'runner-up'], { cwd: REPO, encoding: 'utf8' });
      await page.waitForTimeout(6000);
    }
    const g0 = await api('create', { work_orders: [WO], time_speed: 30, title: 'console check: Generator card' });
    const gsid = g0.simulation_id;
    await api('start', { session: gsid });
    for (let i = 0; i < 40; i++) {
      const s = await api('status', { session: gsid }, 'GET');
      if (Number((s.session || {}).sim_elapsed_seconds || 0) >= 61) break;
      await page.waitForTimeout(500);
    }
    await api('generator_start', { session: gsid, preset: 'steady', seed: 1, at_sim_seconds: 60 });
    if (await waitFor('Generator card: the runner line says alive', () => {
      const r = document.querySelector('#gen-card [data-runner]'); return r && /Runner: alive/.test(r.textContent);
    }, null, 30000)) {
      const txt = await page.evaluate(() => document.querySelector('#gen-card [data-runner]').textContent);
      check('Generator card: the runner line shows the runner service alive (heartbeat, ticks)', /last good beat .* ago, [\d,]+ ticks since/.test(txt), txt.slice(0, 160));
    }
    const pv = await api('generator_status', { session: gsid }, 'GET');
    const op1 = pv.generator.ops ? pv.generator.ops[0] : null;
    let gws = op1 && op1.workstation;
    for (let i = 0; i < 240; i++) {                 // the runner produces op1's first unit (steady, 30x)
      const w = (await api('workflow_status', { session: gsid, work_order: WO }, 'GET')).work_orders[0];
      const o = (w.operations || [])[0];
      if (o && o.good >= 1) { gws = gws || o.workstation; break; }
      await page.waitForTimeout(500);
    }
    if (!gws) gws = (await api('monitor', { session: gsid }, 'GET')).machines.find((x) => x.machine_state === 'RUNNING').workstation;
    for (let i = 0; i < 60; i++) {
      const mm = await api('monitor', { session: gsid }, 'GET');
      if (mm.machines.find((x) => x.workstation === gws).machine_state === 'RUNNING') break;
      await page.waitForTimeout(500);
    }
    const bdId = `CC-${gsid}-bd`;
    await api('machine_transition', { session: gsid, workstation: gws, to_state: 'DOWN', cause: 'mechanical_failure', source: 'MANUAL', event_id: bdId, note: 'console check: manual breakdown' });
    if (await waitFor('Generator card: the manual breakdown is absorbed and the operation waits', (w) => {
      const c = document.getElementById('gen-card'); if (!c) return false;
      const wait = c.querySelector('[data-gen-waiting]'); const ep = c.querySelector('[data-gen-epoch]');
      const lis = [...c.querySelectorAll('details li')].map((li) => li.textContent);
      return wait && /Waiting for a person/.test(wait.textContent) && ep && /Re-planned/.test(c.textContent)
        && /Absorbed manual events/.test(c.textContent) && lis.some((t) => t.includes(w + ' -> DOWN/mechanical_failure') && /MANUAL/.test(t));
    }, gws, 60000)) {
      const card = await page.evaluate(() => {
        const c = document.getElementById('gen-card');
        return { waiting: c.querySelector('[data-gen-waiting]').textContent, epoch: c.querySelector('[data-gen-epoch]').textContent,
                 absorbed: [...c.querySelectorAll('details li')].map((li) => li.textContent).slice(0, 2) };
      });
      check('Generator card: after a manual breakdown it shows the waiting operation, the re-plan count and the absorbed event, no reload',
        await page.evaluate(() => window.__noReload === 'marker'), `${card.waiting.slice(0, 90)} | ${card.epoch} | ${card.absorbed[0]}`);
    }
    await shot('6-generator-card');
    execFileSync('python', ['sim/simsession.py', 'reset', '--stop-active'], { cwd: REPO, encoding: 'utf8' });
    if (await waitFor('after the second reset the page shows no session', () => /No session selected/.test(document.body.textContent) && /live/.test(document.getElementById('h-live').textContent), null, 60000))
      check('after the guarded reset the page shows no session again, still no reload', await page.evaluate(() => window.__noReload === 'marker'));
    check('no JavaScript errors on the page', errors.length === 0, errors.length ? errors.slice(0, 3).join(' | ') : `${netErrors.length} expected network failures logged`);
  } catch (e) {
    check('console check aborted', false, e.message);
  } finally {
    await browser.close();
    const passed = results.filter((r) => r.ok).length;
    console.log(`console check: ${passed}/${results.length} passed`);
    process.exit(passed === results.length ? 0 : 1);
  }
})();
