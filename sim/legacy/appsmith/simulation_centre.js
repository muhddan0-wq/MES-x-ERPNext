// ---- Simulation Centre page (Phase 7) ----
// Creates, starts, pauses, resumes, stops and resets simulation sessions on the ERPNext SIMULATION site, and
// shows machines, production, events and history. Every control is one call to erpsim_session.api.<method>
// through the page's ErpSim query (the sim API key stays in the Appsmith datasource). Nothing here talks to
// live ERPNext, and nothing computes simulation state itself: the page shows what the sim returns.
// Polling: the page refreshes every 3 s while it is open. The simulation keeps running when it is closed.
document.body.classList.add("sc");

const SC = {
  env: null, dash: null, sessions: [], options: null, current: null,
  selected: [], busy: false, err: null, msg: null, confirmReset: false, timer: null,
};
const SPEEDS = [1, 10, 60, 120, 600, 3600];
const STATE_CLASS = {
  IDLE: "st-idle", STARTING: "st-run", RUNNING: "st-run", PAUSED: "st-pause", STOPPING: "st-pause",
  COMPLETED: "st-done", RESETTING: "st-reset", ERROR: "st-err",
};
const MACHINE_CLASS = {
  RUNNING: "m-run", IDLE: "m-idle", DOWN: "m-down", REPAIRING: "m-down", SETUP: "m-setup", STARVED: "m-hold",
  BLOCKED: "m-hold", QUALITY_HOLD: "m-hold", OFFLINE: "m-off",
};

function scEsc(v) {
  return String(v == null ? "" : v).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
function scNum(v, dp) { return Number(v || 0).toLocaleString("en-MY", { maximumFractionDigits: dp == null ? 0 : dp }); }
function scHms(s) {
  s = Math.max(0, Math.round(Number(s) || 0));
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), x = s % 60;
  return (h ? h + "h " : "") + (m || h ? m + "m " : "") + x + "s";
}
function scTime(s) { return s ? String(s).slice(0, 19).replace("T", " ") : "–"; }

function sc$(sel) { return document.querySelector(sel); }

// One API call. Errors come back as Error(message) with the sim's own text (see MES.errText).
function simCall(method, body) {
  return MES.post("erpsim_session.api." + method, body || {});
}

async function scLoad() {
  if (SC.busy) return;
  try {
    SC.env = await simCall("environment", {});
    if (!SC.options) SC.options = await simCall("options", {});
    const list = await simCall("list_sessions", { limit: 20 });
    SC.sessions = list.sessions || [];
    if (!SC.current) SC.current = SC.env.active_session || (SC.sessions[0] && SC.sessions[0].name) || null;
    SC.dash = await simCall("dashboard", { session: SC.current || undefined });
    if (SC.dash.session && SC.dash.session.simulation_id) SC.current = SC.dash.session.simulation_id;
    SC.err = null;
  } catch (e) {
    SC.err = e.message || String(e);
    // The session the page was showing no longer exists (for example after a reset): show the list again.
    if (/not found/i.test(SC.err)) { SC.current = null; SC.err = null; }
  }
  scRender();
}

async function scDo(label, fn) {
  if (SC.busy) return;
  SC.busy = true;
  SC.msg = label + "…";
  scRender();
  try {
    const r = await fn();
    if (r && r.simulation_id) SC.current = r.simulation_id;
    SC.msg = label + " done";
    SC.err = null;
  } catch (e) {
    SC.msg = null;
    SC.err = label + " refused: " + (e.message || String(e));
  } finally {
    SC.busy = false;
    SC.confirmReset = false;
  }
  await scLoad();
}

function scCanDo(action, status) {
  return {
    start: status === "IDLE",
    pause: status === "RUNNING",
    resume: status === "PAUSED",
    stop: status === "RUNNING" || status === "PAUSED",
    speed: status === "IDLE" || status === "RUNNING" || status === "PAUSED",
    reset: status === "IDLE" || status === "COMPLETED" || status === "ERROR" || status === "RUNNING" || status === "PAUSED",
  }[action];
}

function scBanner() {
  const e = SC.env || {};
  return '<div class="sc-banner"><b>SIMULATION</b><span>' + scEsc(e.label || "Simulated data, not live ERPNext") +
    '</span><span class="sc-site">site ' + scEsc(e.environment || "–") + "</span></div>";
}

function scSessionCard() {
  const s = SC.dash && SC.dash.session;
  if (!s) return '<div class="sc-card"><h3>Session</h3><div class="sc-empty">No session selected. Create one below.</div></div>';
  const cls = STATE_CLASS[s.status] || "st-idle";
  const holder = s.holds_environment_lock ? '<span class="sc-tag">holds the environment</span>' : "";
  const reset = s.status === "RESETTING"
    ? '<div class="sc-note">Reset requested. The host reset runner performs it (<code>python sim/simsession.py reset-watch</code>). This can take 1 to 3 minutes.</div>' : "";
  return '<div class="sc-card"><div class="sc-head"><h3>' + scEsc(s.title || s.simulation_id) + '</h3><span class="sc-state ' + cls + '">' +
    scEsc(s.status) + "</span>" + holder + "</div>" +
    '<div class="sc-kv">' +
    "<div><span>Simulation ID</span><b>" + scEsc(s.simulation_id) + "</b></div>" +
    "<div><span>Simulation time</span><b>" + scEsc(scTime(s.simulation_time)) + "</b></div>" +
    "<div><span>Elapsed (simulated)</span><b>" + scHms(s.sim_elapsed_seconds) + "</b></div>" +
    "<div><span>Speed</span><b>" + scNum(s.time_speed, 0) + "×</b></div>" +
    "<div><span>Started (real)</span><b>" + scEsc(scTime(s.start_timestamp)) + "</b></div>" +
    "<div><span>Generated events</span><b>" + scNum(s.generated_event_count, 0) + "</b></div>" +
    "<div><span>Work Orders</span><b>" + scEsc((s.work_orders || []).join(", ") || "–") + "</b></div>" +
    "<div><span>Workstations</span><b>" + scNum((s.workstations || []).length, 0) + "</b></div>" +
    "</div>" + reset + (s.last_error ? '<div class="sc-err">' + scEsc(s.last_error) + "</div>" : "") + "</div>";
}

function scControls() {
  const s = SC.dash && SC.dash.session;
  const st = s ? s.status : null;
  const btn = (action, label, cls) => '<button data-act="' + action + '" class="' + (cls || "") + '"' +
    (s && scCanDo(action, st) ? "" : " disabled") + ">" + label + "</button>";
  const speedNow = s ? s.time_speed : 60;
  const speedOpts = SPEEDS.map((v) => '<option value="' + v + '"' + (v === speedNow ? " selected" : "") + ">" + v + "×</option>").join("");
  const resetLabel = SC.confirmReset ? "Confirm reset: deletes the sim's simulated records" : "Reset simulation";
  return '<div class="sc-card"><h3>Controls</h3><div class="sc-btns">' +
    btn("start", "Start", "pri") + btn("pause", "Pause") + btn("resume", "Resume") + btn("stop", "Stop") +
    '<button data-act="reset" class="' + (SC.confirmReset ? "danger" : "") + '"' +
    (s && (scCanDo("reset", st)) ? "" : " disabled") + ">" + resetLabel + "</button>" +
    "</div>" +
    '<div class="sc-speed"><label>Speed <select id="sc-speed">' + speedOpts + "</select></label>" +
    '<button data-act="speed"' + (s && scCanDo("speed", st) ? "" : " disabled") + ">Apply speed</button>" +
    '<span class="sc-hint">Changing speed keeps the simulated time already elapsed.</span></div></div>';
}

function scNewForm() {
  const wos = ((SC.options && SC.options.work_orders) || []).filter((w) => w.simulatable);
  if (!wos.length) return '<div class="sc-card"><h3>New session</h3><div class="sc-empty">No simulatable Work Order on this site.</div></div>';
  const rows = wos.map((w) => '<label class="sc-wo"><input type="checkbox" data-wo="' + scEsc(w.name) + '"' +
    (SC.selected.indexOf(w.name) >= 0 ? " checked" : "") + "> <b>" + scEsc(w.name) + "</b> " + scEsc(w.production_item) +
    " · qty " + scNum(w.qty, 0) + " · " + scEsc(w.status) + "</label>").join("");
  return '<div class="sc-card"><h3>New session</h3>' +
    '<div class="sc-form"><label>Title <input id="sc-title" value="Simulation ' + scEsc(new Date().toISOString().slice(0, 16).replace("T", " ")) + '"></label>' +
    '<label>Scenario <select id="sc-scenario"><option value="baseline">Baseline (live ERPNext records, no injected faults)</option></select></label>' +
    '<label>Speed <select id="sc-new-speed">' + SPEEDS.map((v) => '<option value="' + v + '"' + (v === 60 ? " selected" : "") + ">" + v + "×</option>").join("") + "</select></label></div>" +
    '<div class="sc-wos">' + rows + "</div>" +
    '<div class="sc-btns"><button data-act="create" class="pri">Create session</button>' +
    '<span class="sc-hint">Creates an IDLE session. Then press Start. The scenario list grows in Phase 15.</span></div></div>';
}

function scMachines() {
  const m = SC.dash && SC.dash.machines;
  if (!m) return "";
  const cards = m.machines.map((x) => '<div class="sc-mc ' + (MACHINE_CLASS[x.machine_state] || "") + '"><b>' + scEsc(x.workstation) + "</b>" +
    '<span class="sc-ms">' + scEsc(x.machine_state) + "</span><span>" + scEsc(x.cause_label || "") + "</span>" +
    "<small>" + scEsc(x.workstation_type || "") + " · " + scHms(x.seconds_in_state) + " in state</small></div>").join("");
  return '<div class="sc-card"><h3>Machines <span class="sc-hint">' + scNum(m.summary ? Object.keys(m.summary).length : 0, 0) + " states</span></h3>" +
    '<div class="sc-machines">' + (cards || '<div class="sc-empty">No machines in this session.</div>') + "</div></div>";
}

function scProgress() {
  const p = SC.dash && SC.dash.progress;
  if (!p || !p.work_orders || !p.work_orders.length) return "";
  const rows = p.work_orders.map((w) => {
    const erp = (w.erpnext && w.erpnext.work_order) || {};
    const ops = (w.operations || []).map((o) => '<span class="sc-op">' + scEsc(o.operation) + " · " + scEsc(o.status || "") + " · " +
      scNum(o.good, 0) + " good / " + scNum(o.rejected, 0) + " rej</span>").join("");
    return '<tr><td><b>' + scEsc(w.work_order) + "</b><small>" + scEsc(w.production_item || "") + "</small></td>" +
      "<td>" + scEsc(w.stage || "") + "</td><td>" + scEsc(erp.status || "–") + "</td>" +
      "<td>" + scNum(w.fg_qty, 0) + " / " + scNum(w.qty, 0) + "</td><td>" + ops + "</td></tr>";
  }).join("");
  return '<div class="sc-card"><h3>Production</h3><table class="sc-t"><thead><tr><th>Work Order</th><th>Stage</th>' +
    "<th>ERPNext status</th><th>Finished / planned</th><th>Operations</th></tr></thead><tbody>" + rows + "</tbody></table></div>";
}

function scEvents() {
  const ev = (SC.dash && SC.dash.recent_events) || [];
  const rows = ev.slice().reverse().map((e) => {
    const what = e.kind === "machine"
      ? scEsc(e.workstation) + " " + scEsc(e.from_state || "") + " → " + scEsc(e.to_state || "") + " (" + scEsc(e.cause_label || e.cause || "") + ")"
      : scEsc(e.workstation || "") + " " + scEsc(e.step || "") + (e.qty ? " qty " + scNum(e.qty, 0) : "") + (e.rejected_qty ? " rejected " + scNum(e.rejected_qty, 0) : "");
    return '<div class="sc-ev"><span class="sc-k sc-k-' + e.kind + '">' + scEsc(e.kind) + "</span><span>" + what + "</span><small>" + scEsc(scTime(e.recorded_at)) + "</small></div>";
  }).join("");
  return '<div class="sc-card"><h3>Latest events</h3><div class="sc-events">' + (rows || '<div class="sc-empty">No events yet.</div>') + "</div></div>";
}

function scHistory() {
  if (!SC.sessions.length) return "";
  const rows = SC.sessions.map((s) => '<tr data-pick="' + scEsc(s.name) + '" class="' + (s.name === SC.current ? "cur" : "") + '"><td>' + scEsc(s.name) +
    "</td><td>" + scEsc(s.title || "") + "</td><td>" + scEsc(s.status) + "</td><td>" + scEsc(scTime(s.started_at || s.creation)) +
    "</td><td>" + scNum(s.generated_event_count, 0) + "</td></tr>").join("");
  return '<div class="sc-card"><h3>Session history</h3><table class="sc-t"><thead><tr><th>Simulation ID</th><th>Title</th>' +
    "<th>Status</th><th>Started</th><th>Events</th></tr></thead><tbody>" + rows + "</tbody></table></div>";
}

function scRender() {
  const notice = SC.err ? '<div class="sc-alert">' + scEsc(SC.err) + "</div>" : (SC.msg ? '<div class="sc-ok">' + scEsc(SC.msg) + "</div>" : "");
  const env = SC.env || {};
  const head = '<div class="sc-head-bar"><h2>Simulation Centre</h2><span class="sc-env">Environment: ' +
    scEsc(env.environment_state || "–") + "</span></div>";
  sc$("#app").innerHTML = scBanner() + head + notice +
    '<div class="sc-grid"><div class="sc-col">' + scSessionCard() + scControls() + scNewForm() + "</div>" +
    '<div class="sc-col">' + scMachines() + scProgress() + scEvents() + scHistory() + "</div></div>";
}

document.addEventListener("click", async (e) => {
  const pick = e.target.closest && e.target.closest("[data-pick]");
  if (pick) { SC.current = pick.dataset.pick; SC.confirmReset = false; scLoad(); return; }
  const wo = e.target.closest && e.target.closest("[data-wo]");
  if (wo) { const i = SC.selected.indexOf(wo.dataset.wo); if (i >= 0) SC.selected.splice(i, 1); else SC.selected.push(wo.dataset.wo); return; }
  const b = e.target.closest && e.target.closest("button[data-act]");
  if (!b || b.disabled) return;
  const act = b.dataset.act;
  const s = SC.dash && SC.dash.session;
  const sid = s && s.simulation_id;
  if (act === "create") {
    const works = SC.selected.slice();
    if (!works.length) { SC.err = "Select at least one Work Order."; scRender(); return; }
    const title = (sc$("#sc-title") || {}).value || "";
    const speed = Number((sc$("#sc-new-speed") || {}).value || 60);
    return scDo("Create session", () => simCall("create", { work_orders: works, time_speed: speed, title: title }));
  }
  if (act === "start") return scDo("Start", () => simCall("start", { session: sid }));
  if (act === "pause") return scDo("Pause", () => simCall("pause", { session: sid }));
  if (act === "resume") return scDo("Resume", () => simCall("resume", { session: sid }));
  if (act === "stop") return scDo("Stop", () => simCall("stop", { session: sid, reason: "Stopped from the Simulation Centre" }));
  if (act === "speed") {
    const v = Number((sc$("#sc-speed") || {}).value);
    return scDo("Apply speed " + v + "×", () => simCall("set_speed", { session: sid, time_speed: v }));
  }
  if (act === "reset") {
    if (!SC.confirmReset) { SC.confirmReset = true; scRender(); return; }
    const running = s && (s.status === "RUNNING" || s.status === "PAUSED");
    return scDo("Reset", () => simCall("reset", { session: sid, force: running ? 1 : 0 }));
  }
});

startPage(() => {
  scRender();
  scLoad();
  SC.timer = setInterval(scLoad, 3000);
});
// ---- end Simulation Centre ----
