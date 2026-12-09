// ---- MES common (prepended to every page widget by build_app.py) ----
// The widget never talks to ERPNext itself. It raises the Appsmith event "onCall" with
// {id, method, path, body}; the page's ErpGet/ErpPost REST queries (server-side, API key kept in the
// Appsmith datasource) run it and storeValue("mesResp_<id>", ...) the result, which flows back in
// through the widget model (appsmith.model.store).
const MES = (() => {
  const pending = {};
  const handled = new Set();
  const ERP_DESK = "http://localhost:8000/desk/";

  function uid() {
    return "r" + Date.now().toString(36) + Math.random().toString(36).slice(2, 8);
  }

  function decode(html) {
    const t = document.createElement("textarea");
    t.innerHTML = String(html == null ? "" : html).replace(/<[^>]*>/g, "");
    return t.value.trim();
  }

  function errText(r) {
    const d = r.data;
    // ERPNext answers "Failed to get method for command mes_xxx" when the MES Server Scripts are not on
    // the site: the app was imported into AppSmith by hand instead of being installed by the start script.
    const missing = /Failed to get method for command (mes_[a-z_]+)/.exec(JSON.stringify(d || ""));
    if (missing) {
      return missing[1] === "mes_oee_dashboard"
        ? "The OEE engine (the mes_oee app) is not installed on this ERPNext site."
        : "The MES is not installed on this ERPNext site (" + missing[1] + " is missing). " +
          "Run start.ps1 (Windows) or start.sh (macOS/Linux) in the MES-x-ERPNext folder: it installs the " +
          "MES on ERPNext. Importing the app into AppSmith by hand does not.";
    }
    try {
      if (d && d._server_messages) {
        return JSON.parse(d._server_messages)
          .map((x) => { try { return JSON.parse(x).message; } catch (e) { return x; } })
          .map(decode).filter(Boolean).join("\n");
      }
      if (d && Array.isArray(d.errors) && d.errors.length) {
        return d.errors.map((e) => decode(e.message || e.title || String(e.exception || e.type).split("\n").pop())).join("\n");
      }
      if (d && d.exception) return decode(String(d.exception).split("\n").filter(Boolean).pop());
      if (d && typeof d.message === "string") return decode(d.message);
      if (typeof d === "string" && d) return decode(d).slice(0, 400);
    } catch (e) { /* fall through */ }
    return r.msg || "Request failed" + (r.status ? " (HTTP " + r.status + ")" : "");
  }

  function deliver(model) {
    const store = (model && model.store) || {};
    Object.keys(pending).forEach((id) => {
      const r = store["mesResp_" + id];
      if (!r || handled.has(id)) return;
      handled.add(id);
      const p = pending[id];
      delete pending[id];
      if (r.ok) p.resolve(r.data);
      else p.reject(new Error(errText(r)));
    });
  }

  function request(method, path, body) {
    return new Promise((resolve, reject) => {
      const id = uid();
      pending[id] = { resolve, reject };
      appsmith.triggerEvent("onCall", { id: id, method: method, path: path, body: body || {} });
      setTimeout(() => {
        if (pending[id]) {
          delete pending[id];
          reject(new Error("No answer from ERPNext after 2 minutes"));
        }
      }, 120000);
    });
  }

  function qs(params) {
    const parts = [];
    Object.keys(params || {}).forEach((k) => {
      const v = params[k];
      if (v === undefined || v === null || v === "") return;
      parts.push(encodeURIComponent(k) + "=" + encodeURIComponent(typeof v === "object" ? JSON.stringify(v) : v));
    });
    return parts.length ? "?" + parts.join("&") : "";
  }

  // Read calls also go as POST /api/method/<name> with a JSON body: Frappe API server scripts accept both,
  // and it keeps each Appsmith page down to ONE REST query ("Erp") with no query strings in the path.
  async function get(method, args) {
    return post(method, args);
  }

  // POST /api/method/<name> {args} -> message
  async function post(method, args) {
    const d = await request("POST", "/api/method/" + method, args || {});
    return d && d.message !== undefined ? d.message : d;
  }

  function navigate(page, params) {
    appsmith.triggerEvent("onNavigate", { page: page, params: params || {} });
  }

  function deskUrl(doctype, name) {
    return ERP_DESK + doctype.toLowerCase().replace(/ /g, "-") + "/" + encodeURIComponent(name);
  }

  return { request, get, post, qs, navigate, deliver, decode, deskUrl };
})();

// ---- small DOM / format helpers ----
const $ = (sel, root) => (root || document).querySelector(sel);
const $$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));

function esc(v) {
  return String(v == null ? "" : v).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function num(v, dp) {
  const n = Number(v || 0);
  return n.toLocaleString("en-MY", { maximumFractionDigits: dp == null ? 2 : dp });
}

// ERPNext returns naive local datetimes "YYYY-MM-DD HH:mm:ss" (site TZ Asia/Kuala_Lumpur); keep them naive.
function parseDT(s) {
  if (!s) return null;
  const m = String(s).match(/(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{2}):(\d{2})(?::(\d{2}))?)?/);
  if (!m) return null;
  return new Date(+m[1], +m[2] - 1, +m[3], +(m[4] || 0), +(m[5] || 0), +(m[6] || 0));
}

const DOW = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const pad = (n) => String(n).padStart(2, "0");

function fmtDT(s, withDow) {
  const d = s instanceof Date ? s : parseDT(s);
  if (!d) return "";
  return (withDow === false ? "" : DOW[d.getDay()] + " ") + pad(d.getDate()) + " " + MON[d.getMonth()] + " " + pad(d.getHours()) + ":" + pad(d.getMinutes());
}

function fmtD(s) {
  const d = s instanceof Date ? s : parseDT(s);
  return d ? DOW[d.getDay()] + " " + pad(d.getDate()) + " " + MON[d.getMonth()] : "";
}

function isoDate(d) {
  return d.getFullYear() + "-" + pad(d.getMonth() + 1) + "-" + pad(d.getDate());
}

function isoDT(d) {
  return isoDate(d) + " " + pad(d.getHours()) + ":" + pad(d.getMinutes()) + ":" + pad(d.getSeconds());
}

function addDays(d, n) {
  const x = new Date(d.getTime());
  x.setDate(x.getDate() + n);
  return x;
}

function badge(status) {
  const cls = {
    "Not Started": "b-grey", "Open": "b-blue", "In Process": "b-amber", "Work In Progress": "b-amber",
    "Running": "b-amber", "Completed": "b-green", "Closed": "b-dark", "Stopped": "b-red", "Cancelled": "b-dark",
    "On Hold": "b-purple", "Paused": "b-purple", "Material Transferred": "b-cyan", "Late": "b-red", "Not started": "b-blue",
  }[status] || "b-grey";
  return '<span class="badge ' + cls + '">' + esc(status || "-") + "</span>";
}

function bar(pct, cls) {
  const p = Math.max(0, Math.min(100, Number(pct || 0)));
  return '<div class="bar ' + (cls || "") + '"><span style="width:' + p + '%"></span></div>';
}

let toastTimer;
function toast(msg, kind) {
  let t = $("#toast");
  if (!t) {
    t = document.createElement("div");
    t.id = "toast";
    document.body.appendChild(t);
  }
  t.className = "show " + (kind || "ok");
  t.textContent = msg;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { t.className = ""; }, kind === "err" ? 9000 : 4000);
}

// Modal dialog inside the widget. Returns a Promise<boolean>.
function dialog(title, html, okLabel, opts) {
  opts = opts || {};
  return new Promise((resolve) => {
    const wrap = document.createElement("div");
    wrap.className = "modal-wrap";
    wrap.innerHTML =
      '<div class="modal"><h3>' + esc(title) + '</h3><div class="modal-body">' + html + "</div>" +
      '<div class="modal-actions">' + (opts.noCancel ? "" : '<button class="btn" data-x="0">Cancel</button>') +
      '<button class="btn ' + (opts.danger ? "danger" : "primary") + '" data-x="1">' + esc(okLabel || "OK") + "</button></div></div>";
    document.body.appendChild(wrap);
    wrap.addEventListener("click", (e) => {
      const x = e.target.getAttribute && e.target.getAttribute("data-x");
      if (x === null || x === undefined) return;
      const ok = x === "1";
      const values = {};
      $$("input,select,textarea", wrap).forEach((i) => { values[i.name] = i.value; });
      wrap.remove();
      resolve(opts.withValues ? (ok ? values : null) : ok);
    });
  });
}

function setBusy(on) {
  document.body.classList.toggle("busy", !!on);
}

const SITE_PREFIX = "P1 ";
function noPrefix(s) {
  s = String(s || "");
  return SITE_PREFIX && s.indexOf(SITE_PREFIX) === 0 ? s.slice(SITE_PREFIX.length) : s;
}

function navBar(active) {
  const pages = ["Work Orders", "New Plan", "Schedule Board", "Capacity", "Workstation Queue", "Shopfloor", "Plant Dashboard", "Shopfloor Admin"];
  return '<nav class="nav"><b>MES · P1 Shah Alam Plant</b>' + pages.map((p) =>
    '<a href="#" data-nav="' + esc(p) + '" class="' + (p === active ? "on" : "") + '">' + esc(p) + "</a>").join("") + "</nav>";
}

document.addEventListener("click", (e) => {
  // External links (ERPNext desk) must not open from inside the sandboxed widget frame: the new tab would inherit the
  // sandbox, so ERPNext could not use its login cookie and the page hangs. Hand them to Appsmith's navigateTo instead.
  const ext = e.target.closest && e.target.closest("a[href^='http']");
  if (ext) {
    e.preventDefault();
    appsmith.triggerEvent("onNavigate", { page: ext.getAttribute("href"), params: {} });
    return;
  }
  const a = e.target.closest && e.target.closest("[data-nav]");
  if (a) {
    e.preventDefault();
    MES.navigate(a.getAttribute("data-nav"), a.dataset.params ? JSON.parse(a.dataset.params) : {});
  }
});

function startPage(init) {
  let started = false;
  appsmith.onModelChange((model) => {
    MES.deliver(model);
  });
  appsmith.onReady(() => {
    MES.deliver(appsmith.model);
    if (!started) {
      started = true;
      init(appsmith.model || {});
    }
  });
}
// ---- end MES common ----

// ---- Shopfloor base (shared by the Shopfloor and Shopfloor Admin pages) ----
// ERPNext public files (item photos) load straight from ERPNext; private attachments open in ERPNext desk.
const ERP_PUBLIC = "http://localhost:8000";
document.body.classList.add("sf");

function operator() {
  const m = appsmith.model || {};
  return m.user || "";
}

function api(method, args) {
  return MES.post(method, Object.assign({ operator: operator(), operator_token: PREFS.get("mes.operator.token") || "" }, args || {}));
}

// Appsmith runs widgets in a sandboxed frame without same-origin, where localStorage throws. Preferences then live in
// memory and are saved through the widget's "onPref" event (Appsmith storeValue, persisted), read back from the model.
const PREFS = (() => {
  let ls = null;
  try { ls = window.localStorage; ls.getItem("x"); } catch (e) { ls = null; }
  const mem = {};
  return {
    get(k) {
      if (ls) return ls.getItem(k);
      if (k in mem) return mem[k];
      const st = (appsmith.model && appsmith.model.store) || {};
      const v = st["sfPref_" + k.replace(/[^a-zA-Z0-9]/g, "_")];
      return v === undefined || v === null ? null : String(v);
    },
    set(k, v) {
      if (ls) { if (v === null) ls.removeItem(k); else ls.setItem(k, v); return; }
      mem[k] = v;
      appsmith.triggerEvent("onPref", { key: "sfPref_" + k.replace(/[^a-zA-Z0-9]/g, "_"), value: v });
    },
  };
})();

function reqId() {
  return "w" + Date.now().toString(36) + Math.random().toString(36).slice(2, 10);
}

function fileUrl(u) {
  if (!u) return "";
  return /^https?:/.test(u) ? u : ERP_PUBLIC + encodeURI(u);
}

function pic(url, alt, size) {
  const cls = "pic" + (size ? " " + size : "");
  const ph = '<div class="' + cls + ' ph"><span>&#128247;</span>No photo</div>';
  if (!url) return ph;
  return '<img class="' + cls + '" src="' + esc(fileUrl(url)) + '" alt="' + esc(alt || "") + '" loading="lazy" data-ph="' + esc(ph) + '">';
}

document.addEventListener("error", (e) => {
  const t = e.target;
  if (t && t.tagName === "IMG" && t.dataset && t.dataset.ph) {
    const d = document.createElement("div");
    d.innerHTML = t.dataset.ph;
    t.replaceWith(d.firstChild);
  }
}, true);

function chipFor(status) {
  const map = {
    "Verified": "ok", "Valid": "ok", "Resolved": "ok", "Closed": "ok", "Completed": "ok", "Operating Normally": "ok", "Accepted": "info",
    "Partially Verified": "warn", "Awaiting Scan": "info", "Running": "info", "Work In Progress": "info", "Acknowledged": "info",
    "In Progress": "warn", "Under Review": "warn", "Rework Required": "warn", "Experiencing Problems": "warn", "High": "warn", "Medium": "info",
    "Invalid Material": "bad", "Defective Material": "bad", "Invalid": "bad", "Defective": "bad", "Reported": "bad", "Open": "bad",
    "Stalled": "bad", "Completely Down": "bad", "Critical": "bad", "Rejected": "", "Voided": "", "Low": "",
  };
  return '<span class="chip ' + (map[status] || "") + '">' + esc(status || "-") + "</span>";
}

function pbar(done, total) {
  const p = total ? Math.max(0, Math.min(100, 100 * done / total)) : 0;
  return '<div class="prog"><span style="width:' + p.toFixed(1) + '%"></span></div>';
}

let audioCtx = null;
function beep(ok) {
  try {
    audioCtx = audioCtx || new (window.AudioContext || window.webkitAudioContext)();
    const notes = ok ? [880, 1320] : [220, 180];
    notes.forEach((f, i) => {
      const o = audioCtx.createOscillator();
      const g = audioCtx.createGain();
      o.type = ok ? "sine" : "square";
      o.frequency.value = f;
      g.gain.value = 0.08;
      o.connect(g); g.connect(audioCtx.destination);
      const t = audioCtx.currentTime + i * 0.16;
      o.start(t); o.stop(t + 0.14);
    });
  } catch (e) { /* audio is optional */ }
}

function readFiles(fileList, maxMb) {
  const limit = (maxMb || 10) * 1024 * 1024;
  return Promise.all(Array.from(fileList || []).map((f) => new Promise((resolve, reject) => {
    if (f.size > limit) { reject(new Error(f.name + " is larger than " + (maxMb || 10) + " MB")); return; }
    const r = new FileReader();
    r.onload = () => resolve({ file_name: f.name || "photo.jpg", data: String(r.result), type: f.type || "", size: f.size });
    r.onerror = () => reject(new Error("Could not read " + f.name));
    r.readAsDataURL(f);
  })));
}

function fmtWhen(s) {
  return fmtDT(s, false);
}

function qtyFmt(v) {
  return num(v, 3);
}
// ---- end shopfloor base ----

// ---- Plant dashboard page (Tulip-style) ----
// Two independent calls, refreshed every 30 seconds:
//  * mes_sf_dashboard  - complete / plan / defects, hourly output, stations, event feed, defect charts.
//  * mes_oee_dashboard - Availability, Performance, Quality and OEE from the mes_oee engine. This API
//    Server Script forwards to the whitelisted mes_oee.api.get_oee (installed by the mes_oee app),
//    because this page may only call /api/method/mes_[a-z_]+. Ratios arrive as fractions; null means
//    "cannot be calculated" and the reason is in `issues`.
// If the engine call fails, the A/P/Q/OEE figures show "–" with the error; the rest of the page still
// works. The page never computes OEE itself and never falls back to other definitions.
document.body.classList.remove("sf");
document.body.classList.add("pd");

const D = { data: null, oee: null, oeeErr: null, days: 1, timer: null,
  // Machines view (overview tiles -> workstation detail), next to the plant view. See "Machines view" below.
  view: "plant", ws: null, metric: "oee", filter: "", range: "today", board: null, boardErr: null, boardKey: "" };
const GREEN = "#6abf3b", RED = "#e74c3c", ORANGE = "#f39a33", BLUE = "#2678c2", LINE = "#2b7bd6";

// Engine ratios are fractions; colour against the target from OEE Settings.
function fClass(f, target) { if (f === null || f === undefined) return ""; const t = target || 0.85; return f >= t ? "good" : f >= 0.8 * t ? "mid" : "bad"; }
function fTxt(f) { return f === null || f === undefined ? "–" : num(100 * f, 1) + "%"; }
function hrs(s) { return num((s || 0) / 3600, 1) + " h"; }
function shortWs(s) { return String(s).replace(/^P1-/, "").replace(/-0?/, ""); }

function lineChart(rows) {
  if (!rows.length) return '<div class="pd-empty">No units reported yet in this window</div>';
  const W = 700, H = 150, pad = 30, max = Math.max.apply(null, rows.map((r) => r.value)) || 1;
  const x = (i) => pad + (rows.length === 1 ? (W - pad * 2) / 2 : i * (W - pad * 2) / (rows.length - 1));
  const y = (v) => H - 20 - (v / max) * (H - 40);
  const pts = rows.map((r, i) => x(i).toFixed(1) + "," + y(r.value).toFixed(1)).join(" ");
  return '<svg viewBox="0 0 ' + W + " " + H + '"><line x1="' + pad + '" x2="' + (W - pad) + '" y1="' + (H - 20) + '" y2="' + (H - 20) + '" stroke="#c7ccd2"/>' +
    '<text x="0" y="' + (y(max) + 4) + '">' + num(max, 0) + "</text>" +
    '<polyline fill="none" stroke="' + LINE + '" stroke-width="2" points="' + pts + '"/>' +
    rows.map((r, i) => '<circle cx="' + x(i) + '" cy="' + y(r.value) + '" r="4" fill="' + LINE + '"><title>' + esc(r.label) + ": " + num(r.value, 0) + "</title></circle>" +
      '<text x="' + x(i) + '" y="' + (H - 4) + '" text-anchor="middle">' + esc(r.label.slice(-5)) + "</text>").join("") + "</svg>";
}

function stackBars(rows) {
  if (!rows.length) return '<div class="pd-empty">No stations</div>';
  const W = 320, H = 170, base = H - 28, top = 10, bw = Math.min(60, (W - 20) / rows.length - 8);
  const max = Math.max.apply(null, rows.map((r) => r.up_min + r.down_min)) || 1;
  return '<svg viewBox="0 0 ' + W + " " + H + '">' + rows.map((r, i) => {
    const x = 10 + i * ((W - 20) / rows.length) + 4;
    const hu = (r.up_min / max) * (base - top), hd = (r.down_min / max) * (base - top);
    return '<rect x="' + x + '" y="' + (base - hu - hd) + '" width="' + bw + '" height="' + hd + '" fill="' + RED + '"><title>' + esc(r.workstation) + " down " + r.down_min + " min</title></rect>" +
      '<rect x="' + x + '" y="' + (base - hu) + '" width="' + bw + '" height="' + hu + '" fill="' + (r.down_min ? ORANGE : GREEN) + '"><title>' + esc(r.workstation) + " up " + r.up_min + " min</title></rect>" +
      '<text x="' + (x + bw / 2) + '" y="' + (H - 12) + '" text-anchor="middle" style="font-size:8px">' + esc(shortWs(r.workstation)) + "</text>";
  }).join("") + "</svg>";
}

function bars(rows, color, unit) {
  if (!rows.length) return '<div class="pd-empty">Nothing recorded in this window</div>';
  const W = 320, H = 170, base = H - 22, top = 14, n = rows.length, bw = Math.min(70, (W - 20) / n - 10);
  const max = Math.max.apply(null, rows.map((r) => r.value)) || 1;
  return '<svg viewBox="0 0 ' + W + " " + H + '">' + rows.map((r, i) => {
    const x = 10 + i * ((W - 20) / n) + 5, h = (r.value / max) * (base - top);
    return '<rect x="' + x + '" y="' + (base - h) + '" width="' + bw + '" height="' + h + '" fill="' + color + '"><title>' + esc(r.label) + ": " + num(r.value, 1) + (unit || "") + "</title></rect>" +
      '<text x="' + (x + bw / 2) + '" y="' + (base - h - 3) + '" text-anchor="middle">' + num(r.value, r.value < 10 ? 1 : 0) + "</text>" +
      '<text x="' + (x + bw / 2) + '" y="' + (H - 6) + '" text-anchor="middle">' + esc(shortWs(r.label).slice(0, 14)) + "</text>";
  }).join("") + "</svg>";
}

function pareto(rows, unit) {
  if (!rows.length) return '<div class="pd-empty">Nothing recorded in this window</div>';
  const W = 320, H = 170, base = H - 22, top = 14, n = rows.length, slot = (W - 40) / n, bw = Math.min(70, slot - 10);
  const max = Math.max.apply(null, rows.map((r) => r.value)) || 1;
  const cx = (i) => 10 + i * slot + 5 + bw / 2;
  const cy = (p) => base - (p / 100) * (base - top);
  return '<svg viewBox="0 0 ' + W + " " + H + '">' + rows.map((r, i) => {
    const h = (r.value / max) * (base - top);
    return '<rect x="' + (cx(i) - bw / 2) + '" y="' + (base - h) + '" width="' + bw + '" height="' + h + '" fill="' + BLUE + '"><title>' + esc(r.label) + ": " + num(r.value, 1) + (unit || "") + "</title></rect>" +
      '<text x="' + cx(i) + '" y="' + (H - 6) + '" text-anchor="middle">' + esc(r.label.length > 12 ? r.label.slice(0, 11) + "…" : r.label) + "</text>";
  }).join("") +
    '<polyline fill="none" stroke="' + ORANGE + '" stroke-width="2" points="' + rows.map((r, i) => cx(i) + "," + cy(r.cum_pct)).join(" ") + '"/>' +
    rows.map((r, i) => '<circle cx="' + cx(i) + '" cy="' + cy(r.cum_pct) + '" r="4" fill="' + ORANGE + '"/>').join("") +
    '<text x="' + (W - 30) + '" y="' + (cy(100) + 4) + '">100%</text><text x="' + (W - 30) + '" y="' + (cy(50) + 4) + '">50%</text></svg>';
}

// Data-quality flags worth showing: errors and warnings (info flags stay in the API response).
function flagsOf(issues) {
  return (issues || []).filter((i) => i.severity === "error" || i.severity === "warning");
}

function flagIcon(issues) {
  const f = flagsOf(issues);
  if (!f.length) return "";
  const tip = f.map((i) => i.code + (i.count > 1 ? " ×" + i.count : "") + ": " + i.message).join("\n");
  return '<span class="pd-flag" title="' + esc(tip) + '">!</span>';
}

function oeeNote() {
  if (D.oeeErr) return '<div class="pd-note err">OEE engine not reachable (mes_oee_dashboard): ' + esc(D.oeeErr) + "</div>";
  const o = D.oee;
  if (!o) return '<div class="pd-sub">Loading engine figures&hellip;</div>';
  const p = o.plant, notes = [];
  if (p.performance === null && p.operating_time_s > 0) notes.push("Performance not calculated: no ideal cycle time for the items run. Add OEE Cycle Standards.");
  else if ((p.performance_excluded || []).length) notes.push("Performance excludes " + p.performance_excluded.join(", ") + " (no ideal cycle time).");
  if (p.planned_production_time_s === 0) notes.push("No planned production time in this window (check Workstation working hours).");
  const n = o.stations.reduce((a, s) => a + flagsOf(s.issues).length, 0);
  if (n) notes.push(n + " data check" + (n > 1 ? "s" : "") + " on stations (hover ! in the table).");
  return notes.map((t) => '<div class="pd-note">' + esc(t) + "</div>").join("");
}

function oeeCard() {
  const o = D.oee, p = o ? o.plant : {}, t = o ? o.targets : {};
  const win = o ? (o.window.from_date === o.window.to_date ? fmtD(o.window.from_date) : fmtD(o.window.from_date) + " – " + fmtD(o.window.to_date)) : "";
  const rows = o ? o.stations : [];
  const table = !o ? "" : !rows.length ? '<div class="pd-empty" style="height:120px">No workstation had planned time or activity in this window</div>' :
    '<table class="pd-oee"><thead><tr><th>Station</th><th>Availability</th><th>Performance</th><th>Quality</th><th>OEE</th><th>Good / total</th></tr></thead><tbody>' +
    rows.map((s) => "<tr><td>" + esc(s.workstation) + flagIcon(s.issues) + "</td>" +
      '<td class="' + fClass(s.availability, t.availability) + '">' + fTxt(s.availability) + "</td>" +
      '<td class="' + fClass(s.performance, t.performance) + '">' + fTxt(s.performance) + "</td>" +
      '<td class="' + fClass(s.quality, t.quality) + '">' + fTxt(s.quality) + "</td>" +
      '<td class="' + fClass(s.oee, t.oee) + '"><b>' + fTxt(s.oee) + "</b></td>" +
      "<td>" + num(s.good_units, 0) + " / " + num(s.total_units, 0) + "</td></tr>").join("") + "</tbody></table>";
  return '<div class="pd-card pd-oee-card"><h3>OEE <span class="pd-h">' + esc(win) + (o ? " · mes_oee engine " + esc(o.engine_version || "") : "") + "</span></h3>" +
    '<div class="pd-row oee"><div><div class="pd-big ' + fClass(p.oee, t.oee) + '">' + fTxt(p.oee) + "</div>" +
    '<div class="pd-sub">Availability × Performance × Quality</div>' +
    '<div class="pd-formula">' + fTxt(p.availability) + " × " + fTxt(p.performance) + " × " + fTxt(p.quality) + "</div>" +
    (o ? '<div class="pd-sub">Target ' + fTxt(t.oee) + "</div>" : "") + "</div>" +
    "<div>" + table + oeeNote() + "</div></div></div>";
}

function render() {
  if (D.view !== "plant") { renderMachines(); return; }
  renderPlant();
}

function renderPlant() {
  const d = D.data;
  if (!d) { $("#app").innerHTML = '<div class="pd-head"><div class="logo"><i>&#9670;</i>SHRDC</div><div class="t">Plant dashboard</div></div><div style="color:#fff;padding:20px">Loading&hellip;</div>'; return; }
  const t = d.totals, o = D.oee, p = o ? o.plant : {}, tg = o ? o.targets : {};
  const plantState = t.machines_down ? "bad" : d.stations.some((s) => s.state === "warn") ? "warn" : "ok";
  const winTxt = D.days === 1 ? "today" : "last " + D.days + " days";
  // Availability chart and loss pareto come from the engine when it answered, otherwise from mes_sf_dashboard.
  const avRows = o ? o.stations.map((s) => ({ workstation: s.workstation, up_min: Math.round(s.operating_time_s / 60), down_min: Math.round(Math.max(0, s.planned_production_time_s - s.operating_time_s) / 60) })) : d.down_time_by_station;
  const lossRows = o ? o.downtime_pareto : d.downtime_pareto;
  const h = '<div class="pd-head"><div class="logo"><i>&#9670;</i>SHRDC</div><div class="t">P1 Shah Alam Plant</div>' +
    '<button data-days="1" class="' + (D.days === 1 ? "on" : "") + '">Today</button><button data-days="7" class="' + (D.days === 7 ? "on" : "") + '">7 days</button>' +
    '<button data-view="machines">Machines</button><a href="#" data-nav="Shopfloor">&larr; Station screen</a><span class="clock">' + esc(fmtDT(d.now)) + "</span></div>" +
    '<div class="pd-grid"><div class="pd-col">' +
    '<div class="pd-card pd-top"><div class="plant ' + plantState + '"><div>Plant<small>' + (t.machines_down ? t.machines_down + " machine" + (t.machines_down > 1 ? "s" : "") + " down" : plantState === "warn" ? "Machine problem reported" : "All machines running") + "</small></div></div>" +
    '<div class="k"><div class="l">Complete <span>' + winTxt + '</span></div><div class="v">' + num(t.complete, 0) + "</div></div>" +
    '<div class="k"><div class="l">Plan <span>' + winTxt + '</span></div><div class="v">' + num(t.plan, 0) + "</div></div>" +
    '<div class="k"><div class="l">Defects <span>' + winTxt + '</span></div><div class="v" style="color:' + (t.defects ? "#c0392b" : "inherit") + '">' + num(t.defects, 0) + "</div></div></div>" +
    oeeCard() +
    (o ? '<div class="pd-card"><h3>Availability</h3><div class="pd-row"><div><div class="pd-big ' + fClass(p.availability, tg.availability) + '">' + fTxt(p.availability) + '</div>' +
    '<div class="pd-sub">Operating time ÷ planned production time (working hours minus breaks and planned downtime)</div>'
      : '<div class="pd-card"><h3>Machine down time <span class="pd-h">andon issues, not Availability</span></h3><div class="pd-row"><div><div class="pd-big">' + (t.machine_down_pct === null || t.machine_down_pct === undefined ? "—" : num(t.machine_down_pct, 1) + " %") + '</div>' +
        '<div class="pd-sub">Share of 08:00–17:00 with a machine Stalled or Completely Down (OEE engine not answering)</div>') +
    (o ? '<div class="pd-sub">' + hrs(p.operating_time_s) + " running of " + hrs(p.planned_production_time_s) + " planned</div>" : "") +
    '<div class="pd-legend"><span><i style="background:' + GREEN + '"></i>' + (o ? "Running" : "Up") + '</span><span><i style="background:' + RED + '"></i>' + (o ? "Not running" : "Down") + "</span></div></div>" +
    '<div class="pd-chart">' + stackBars(avRows) + '</div><div class="pd-chart">' + pareto(lossRows, " min") + '<div class="pd-sub" style="text-align:center">' + (o ? "Availability losses by reason (minutes)" : "Downtime reasons (minutes)") + "</div></div></div></div>" +
    '<div class="pd-card"><h3>Performance</h3><div class="pd-row two"><div><div class="pd-big ' + fClass(p.performance, tg.performance) + '">' + fTxt(p.performance) + '</div>' +
    '<div class="pd-sub">Ideal cycle time × units made ÷ operating time</div>' +
    (o && p.ideal_time_s !== null ? '<div class="pd-sub">' + hrs(p.ideal_time_s) + " of ideal output in " + hrs(p.performance_operating_time_s) + " running</div>" : "") +
    '</div><div class="pd-chart">' + lineChart(d.hourly) + '<div class="pd-sub" style="text-align:center">Units per hour · schedule attainment ' + (t.schedule_attainment === null || t.schedule_attainment === undefined ? "—" : num(t.schedule_attainment, 1) + " %") + ": " + num(t.complete, 0) + " done vs " + num(t.target_now, 0) + " expected by now</div></div></div></div>" +
    '<div class="pd-card"><h3>Quality</h3><div class="pd-row"><div><div class="pd-big ' + fClass(p.quality, tg.quality) + '">' + fTxt(p.quality) + '</div>' +
    '<div class="pd-sub">' + (o && o.reject_source === "Job Card process loss" ? "Good units ÷ total units (Job Card completed qty vs completed + process loss)"
      : "Good units ÷ (good + rejected); rejected = defect reports a supervisor confirmed as Scrap or Rework") + '</div>' +
    (o ? '<div class="pd-sub">' + num(p.good_units, 0) + " good of " + num(p.total_units, 0) + "</div>" : "") + "</div>" +
    '<div class="pd-chart">' + bars(d.defects_by_station, RED) + '<div class="pd-sub" style="text-align:center">Defect reports by station</div></div><div class="pd-chart">' + pareto(d.defect_pareto) +
    '<div class="pd-sub" style="text-align:center">Defect reasons (all reports) · defect rate ' + (t.defect_rate === null || t.defect_rate === undefined ? "—" : num(t.defect_rate, 1) + " %") + '</div></div></div></div>' +
    '</div><div class="pd-col"><div class="pd-card"><h3>Stations</h3><div class="pd-stations">' + d.stations.map((s) =>
      '<div class="pd-st ' + s.state + '"><b>' + esc(s.workstation) + '</b><span class="r">' + num(s.done, 0) + " / " + num(s.plan, 0) + "</span><span>" + esc(noPrefix(s.type)) + '</span><span class="r">' +
      esc(s.state === "run" ? "Running " + s.running.job_card : s.state === "idle" ? "Idle" : s.machine_status) + "</span></div>").join("") + "</div></div>" +
    '<div class="pd-card"><h3>Events</h3><div class="pd-events">' + (d.events.length ? d.events.map((e) =>
      '<div class="pd-ev"><div class="tm">' + esc(D.days === 1 ? fmtDT(e.at).slice(-5) : fmtDT(e.at, false)) + '</div><div class="ic ' + e.kind + '">' +
      ({ done: "&#10003;", start: "&#9654;", defect: "!", issue: "!", resolved: "&#10003;" }[e.kind] || "•") + "</div><div><b>" + esc(e.title) + "</b><span>" + esc(e.text) + "</span></div></div>").join("")
      : '<div class="pd-sub">No events in this window.</div>') + "</div></div></div></div>";
  $("#app").innerHTML = h;
}

async function load() {
  if (D.view !== "plant") return loadMachines();
  return loadPlant();
}

async function loadPlant() {
  const days = D.days;
  const [dash, oee] = await Promise.allSettled([api("mes_sf_dashboard", { days: days }), MES.post("mes_oee_dashboard", { days: days })]);
  if (days !== D.days) return;          // the window changed while these were in flight
  if (oee.status === "fulfilled" && oee.value && oee.value.plant) { D.oee = oee.value; D.oeeErr = null; }
  else { D.oee = null; D.oeeErr = oee.status === "rejected" ? oee.reason.message : "unexpected reply"; }
  if (dash.status === "rejected") {
    toast(dash.reason.message, "err");
    if (!D.data) { $("#app").innerHTML = '<div class="pd-head"><div class="logo"><i>&#9670;</i>SHRDC</div><div class="t">Plant dashboard</div></div><div style="color:#fff;padding:20px;font-size:18px">' + esc(dash.reason.message) + "</div>"; return; }
  } else {
    D.data = dash.value;
  }
  render();
}

document.addEventListener("click", (e) => {
  const b = e.target.closest && e.target.closest("[data-days]");
  if (!b) return;
  D.days = +b.dataset.days;
  D.range = D.days === 7 ? "7d" : "today";
  load();
});

startPage(() => {
  if (!operator() || operator() === "harness") {
    $("#app").innerHTML = '<div style="color:#fff;padding:20px">No signed-in user. Open this page while logged in to Appsmith.</div>';
    return;
  }
  const q = (appsmith.model && appsmith.model.query) || {};
  if (q.view === "machines" || q.ws) { D.view = "machines"; D.ws = q.ws || null; }
  if (q.metric && METRICS[q.metric]) D.metric = q.metric;
  if (q.range && RANGES[q.range]) D.range = q.range;
  render();
  load();
  D.timer = setInterval(load, 30000);
});

// ---- Machines view: overview tiles -> workstation detail (Phase 11) ----
// One read-only call, mes_oee_board (API Server Script -> mes_oee.api.get_oee_board): the same engine figures as
// mes_oee_dashboard for the window, plus each workstation's per-hour (per-day for 7 days) series and its current
// state from Job Card time logs and Downtime Entries. The page only renders; it computes no OEE of its own.
const METRICS = { oee: ["OEE", "oee"], availability: ["Availability", "availability"], performance: ["Performance", "performance"], quality: ["Quality", "quality"] };
const RANGES = { today: "Today", yesterday: "Yesterday", "7d": "7 days" };
const ST_TXT = { running: "Running", idle: "Idle", stopped: "Stopped", no_data: "No data" };
const BREAKDOWN = /malfunction|breakdown|maintenance|failure/i;
const SETUP = /set ?up|changeover/i;

// A ratio against its target: green at/above, orange within 15 points below, red below that, amber over 100 %
// ("check data": the engine never caps), grey when it cannot be calculated.
function mClass(f, target) {
  if (f === null || f === undefined) return "na";
  if (f > 1 + 1e-9) return "over";
  const t = target === null || target === undefined ? 0.85 : target;
  return f >= t ? "good" : f >= t - 0.15 ? "mid" : "bad";
}
function mTxt(f) { return f === null || f === undefined ? "–" : num(100 * f, f >= 1 ? 0 : 1) + "%"; }
function pctTxt(f) { return f === null || f === undefined ? "–" : Math.round(100 * f) + "%"; }

function dur(sec) {
  if (sec === null || sec === undefined) return "";
  const m = Math.floor(sec / 60);
  if (m < 1) return "<1m";
  if (m < 60) return m + "m";
  const h = Math.floor(m / 60);
  if (h < 24) return h + "h" + (m % 60 ? " " + (m % 60) + "m" : "");
  return Math.floor(h / 24) + "d " + (h % 24) + "h";
}

// Header colour = the state the MES knows: running green, idle blue, breakdown red, setup / other stops orange,
// no data grey.
function stateOf(st) {
  const c = (st && st.current) || { state: "no_data" };
  let cls = { running: "run", idle: "idle", stopped: "stop", no_data: "nodata" }[c.state] || "nodata";
  let txt = ST_TXT[c.state] || "No data";
  if (c.state === "stopped") {
    txt = c.reason || "Stopped";
    if (BREAKDOWN.test(c.reason || "")) cls = "down";
    else if (SETUP.test(c.reason || "")) txt = "Setup · " + c.reason;
  }
  if (c.state === "idle" && c.after) txt = "Idle after " + c.after;
  return { cls: cls, txt: txt, time: dur(c.seconds), since: c.since };
}

function windowArgs() {
  if (D.range === "yesterday") { const y = isoDate(addDays(new Date(), -1)); return { from_date: y, to_date: y }; }
  return { days: D.range === "7d" ? 7 : 1 };
}

function boardError(msg) {
  if (/mes_oee_board/.test(msg)) {
    return "This ERPNext site's OEE engine (the mes_oee app) has no mes_oee_board yet. Update mes_oee on the site " +
      "(bench migrate) to use the machine view; the plant view still works.";
  }
  return msg;
}

async function loadMachines() {
  const args = windowArgs(), key = D.view + "|" + D.range + "|" + (D.ws || "");
  if (D.ws) args.workstations = [D.ws];
  else if (D.data && D.data.stations && D.data.stations.length) args.workstations = D.data.stations.map((s) => s.workstation);
  try {
    const b = await MES.post("mes_oee_board", args);
    if (key !== D.view + "|" + D.range + "|" + (D.ws || "")) return;   // the view changed while in flight
    if (!b || !b.plant) throw new Error("unexpected reply from mes_oee_board");
    D.board = b; D.boardErr = null; D.boardKey = key;
  } catch (e) {
    if (key !== D.view + "|" + D.range + "|" + (D.ws || "")) return;
    D.board = null; D.boardErr = boardError(e.message); D.boardKey = key;
  }
  render();
  if (!D.data && !D.ws) {                       // the plant floor's workstation list, for the tiles and the filter
    api("mes_sf_dashboard", { days: 1 }).then((d) => { D.data = d; if (D.view === "machines" && !D.ws) loadMachines(); }).catch(() => {});
  }
}

function ring(value, cls, size, stroke, inner) {
  const r = (size - stroke) / 2, c = 2 * Math.PI * r, f = value === null || value === undefined ? 0 : Math.max(0, Math.min(1, value));
  return '<svg class="mv-ring ' + cls + '" viewBox="0 0 ' + size + " " + size + '" width="' + size + '" height="' + size + '">' +
    '<circle class="trk" cx="' + size / 2 + '" cy="' + size / 2 + '" r="' + r + '" stroke-width="' + stroke + '" fill="none"/>' +
    '<circle class="val" cx="' + size / 2 + '" cy="' + size / 2 + '" r="' + r + '" stroke-width="' + stroke + '" fill="none" stroke-linecap="round"' +
    ' stroke-dasharray="' + (f * c).toFixed(1) + " " + c.toFixed(1) + '" transform="rotate(-90 ' + size / 2 + " " + size / 2 + ')"/>' + (inner || "") + "</svg>";
}

function sparkBars(series, key) {
  if (!series.length) return '<div class="mv-nobars">No shift hours in this window</div>';
  const max = Math.max.apply(null, series.map((p) => p[key] || 0)) || 1;
  return '<div class="mv-bars">' + series.map((p) => '<i style="height:' + Math.max(2, Math.round(100 * (p[key] || 0) / max)) + '%" title="' +
    esc(p.label + ": " + num(p[key] || 0, 0) + " parts") + '"></i>').join("") + "</div>";
}

function jobTxt(st) {
  const j = st && st.current && st.current.job;
  if (!j) return "No job";
  return (j.work_order || j.job_card || "") + (j.operation ? " · " + j.operation : "");
}

function tile(st, name, targets) {
  const [label, key] = METRICS[D.metric];
  const v = st ? st[key] : null, s = stateOf(st);
  // A figure over 100 % anywhere (usually Performance) makes the OEE built on it suspect too: amber, "check data".
  const over = st ? ["availability", "performance", "quality"].filter((k) => st[k] !== null && st[k] > 1 + 1e-9) : [];
  const cls = over.length && v !== null ? "over" : mClass(v, targets[key]);
  const series = (st && st.series) || [];
  const first = series[0], last = series[series.length - 1];
  const inner = '<text x="80" y="62" class="mv-pct">' + esc(cls === "over" ? mTxt(v) : pctTxt(v)) + '</text><text x="80" y="78" class="mv-lab">' +
    esc(label.toUpperCase()) + '</text><text x="80" y="112" class="mv-parts">' + num(st ? st.good_units : 0, 0) + '</text><text x="80" y="128" class="mv-lab">GOOD PARTS</text>';
  return '<div class="mv-tile ' + cls + '" data-ws="' + esc(name) + '" title="Open ' + esc(name) + '">' +
    '<div class="mv-th ' + s.cls + '"><b>' + esc(name) + "</b><span>" + esc((s.time ? s.time + " · " : "") + s.txt) + "</span></div>" +
    '<div class="mv-tb">' + ring(v, cls, 160, 14, inner) +
    (cls === "over" ? '<div class="mv-check">' + esc(over.length ? over.map((k) => k[0].toUpperCase()).join(", ") + " " : "") + "over 100 %: check data</div>" : "") +
    '<div class="mv-apq">A ' + pctTxt(st && st.availability) + " · P " + pctTxt(st && st.performance) + " · Q " + pctTxt(st && st.quality) + "</div>" +
    '<div class="mv-job">' + esc(jobTxt(st)) + "</div></div>" +
    '<div class="mv-tf">' + sparkBars(series, "total_units") +
    '<div class="mv-ax"><span>' + esc(first ? (D.board.bucket === "day" ? first.label.slice(5) : first.start.slice(11, 16)) : "") + "</span><span>" +
    esc(D.board.bucket === "day" ? "parts per day" : "parts per hour") + "</span><span>" +
    esc(last ? (D.board.bucket === "day" ? last.label.slice(5) : last.end.slice(11, 16)) : "") + "</span></div></div></div>";
}

function machinesHead(title) {
  const names = D.data && D.data.stations ? D.data.stations.map((s) => s.workstation) : (D.board ? D.board.stations.map((s) => s.workstation) : []);
  return '<div class="pd-head mv-head"><div class="logo"><i>&#9670;</i>SHRDC</div><div class="t">' + title + "</div>" +
    (D.ws ? '<button data-mv="back">&larr; All machines</button>' : '<button data-view="plant">&larr; Plant view</button>') +
    Object.keys(RANGES).map((k) => '<button data-range="' + k + '" class="' + (D.range === k ? "on" : "") + '">' + RANGES[k] + "</button>").join("") +
    (D.ws ? "" : '<select data-mv="filter"><option value="">All machines</option>' + names.map((n) =>
      '<option value="' + esc(n) + '"' + (D.filter === n ? " selected" : "") + ">" + esc(n) + "</option>").join("") + "</select>" +
      '<select data-mv="metric">' + Object.keys(METRICS).map((k) => '<option value="' + k + '"' + (D.metric === k ? " selected" : "") + ">" +
        METRICS[k][0] + "</option>").join("") + "</select>") +
    '<button data-mv="full" title="Full screen">&#x26F6;</button>' +
    '<span class="clock">' + esc(D.board ? fmtDT(D.board.window.as_of) : "") + "</span></div>";
}

function renderMachines() {
  if (D.ws) { renderDetail(); return; }
  const b = D.board;
  let body;
  if (D.boardErr) body = '<div class="mv-msg err">' + esc(D.boardErr) + "</div>";
  else if (!b) body = '<div class="mv-msg">Loading machine figures&hellip;</div>';
  else {
    const by = {};
    b.stations.forEach((s) => { by[s.workstation] = s; });
    let names = D.data && D.data.stations ? D.data.stations.map((s) => s.workstation) : b.stations.map((s) => s.workstation);
    if (D.filter) names = names.filter((n) => n === D.filter);
    body = names.length ? '<div class="mv-grid">' + names.map((n) => tile(by[n], n, b.targets)).join("") + "</div>"
      : '<div class="mv-msg">No workstation had planned time or activity in this window.</div>';
    body += '<div class="mv-foot">Plant ' + esc(RANGES[D.range].toLowerCase()) + ": OEE " + mTxt(b.plant.oee) + " · A " + mTxt(b.plant.availability) +
      " · P " + mTxt(b.plant.performance) + " · Q " + mTxt(b.plant.quality) + " · targets OEE " + pctTxt(b.targets.oee) +
      " · mes_oee engine " + esc(b.engine_version || "") + ". Click a machine for its detail.</div>";
  }
  $("#app").innerHTML = machinesHead("Machines · P1 Shah Alam Plant") + body;
}

function chart(series, key, opts) {
  if (!series.length) return '<div class="pd-empty">No shift hours in this window</div>';
  const W = 520, H = 190, L = 34, B = 24, T = 10, n = series.length, slot = (W - L - 6) / n, bw = Math.max(3, Math.min(34, slot - 6));
  const vals = series.map((p) => p[key]);
  const max = opts.pct ? Math.max(1, ...vals.filter((v) => v !== null && v !== undefined)) : (Math.max(0, ...vals.filter((v) => v !== null && v !== undefined)) || 1);
  const y = (v) => H - B - (v / max) * (H - B - T);
  const ticks = opts.pct ? [0, 0.5, 1] : [0, max / 2, max];
  let svg = '<svg viewBox="0 0 ' + W + " " + H + '">' + ticks.map((t) => '<line x1="' + L + '" x2="' + W + '" y1="' + y(t) + '" y2="' + y(t) + '" class="grid"/>' +
    '<text x="' + (L - 4) + '" y="' + (y(t) + 3) + '" text-anchor="end">' + (opts.pct ? Math.round(100 * t) + "%" : num(t, t < 10 ? 1 : 0)) + "</text>").join("");
  svg += series.map((p, i) => {
    const v = p[key], x = L + 3 + i * slot + (slot - bw) / 2;
    const lab = D.board.bucket === "day" ? p.label.slice(8) : p.label.slice(0, 2);
    const bar = v === null || v === undefined ? "" : '<rect x="' + x.toFixed(1) + '" y="' + y(v).toFixed(1) + '" width="' + bw.toFixed(1) + '" height="' + (H - B - y(v)).toFixed(1) +
      '" class="' + (opts.pct ? "b-" + mClass(v, opts.target) : opts.cls) + '"><title>' + esc(p.label + ": " + (opts.pct ? mTxt(v) : num(v, 0))) + "</title></rect>";
    return bar + '<text x="' + (x + bw / 2).toFixed(1) + '" y="' + (H - 8) + '" text-anchor="middle">' + esc(lab) + "</text>";
  }).join("");
  if (opts.target !== undefined && opts.target !== null) {
    svg += '<line x1="' + L + '" x2="' + W + '" y1="' + y(opts.target) + '" y2="' + y(opts.target) + '" class="tgt"/><text x="' + W + '" y="' + (y(opts.target) - 3) +
      '" text-anchor="end" class="tgt-t">target ' + pctTxt(opts.target) + "</text>";
  }
  return svg + "</svg>";
}

function lossBars(loss) {
  const rows = Object.keys(loss || {}).map((k) => [k, loss[k]]).filter((r) => r[1] > 0).sort((a, b) => b[1] - a[1]).slice(0, 10);
  if (!rows.length) return '<div class="pd-empty">No availability loss recorded in this window</div>';
  const max = rows[0][1];
  return '<div class="mv-loss">' + rows.map((r) => '<div class="r"><span class="t">' + esc(dur(r[1])) + '</span><span class="b ' + (BREAKDOWN.test(r[0]) ? "down" : SETUP.test(r[0]) ? "setup" : /job card/i.test(r[0]) ? "idle" : "stop") +
    '" style="width:' + Math.max(4, Math.round(100 * r[1] / max)) + '%">' + esc(r[0]) + "</span></div>").join("") + "</div>";
}

function issueList(st, plantIssues) {
  const all = (st.issues || []).concat(plantIssues || []);
  const loss = Object.keys(st.loss_by_reason_s || {}).map((k) => [k, st.loss_by_reason_s[k]]).sort((a, b) => b[1] - a[1]);
  const lines = [];
  if (loss.length && st.planned_production_time_s) {
    lines.push('<li class="tip"><b>Largest loss:</b> ' + esc(loss[0][0]) + ", " + esc(dur(loss[0][1])) + " (" +
      num(100 * loss[0][1] / st.planned_production_time_s, 1) + " % of planned production time).</li>");
  }
  if (st.performance !== null && st.performance > 1 + 1e-9) {
    lines.push('<li class="warning"><b>Performance over 100 %:</b> more units than the ideal cycle time allows. Check the ideal cycle time (OEE Cycle Standard or the routing) and the reported quantities.</li>');
  }
  all.forEach((i) => lines.push('<li class="' + esc(i.severity) + '"><b>' + esc(i.code) + (i.count > 1 ? " ×" + i.count : "") + ":</b> " + esc(i.message) + "</li>"));
  return lines.length ? '<ul class="mv-issues">' + lines.join("") + "</ul>" : '<div class="pd-empty">No data checks raised for this window.</div>';
}

function renderDetail() {
  const b = D.board, ws = D.ws;
  let body;
  const st = b && b.stations.find((s) => s.workstation === ws);
  if (D.boardErr) body = '<div class="mv-msg err">' + esc(D.boardErr) + "</div>";
  else if (!b || D.boardKey !== D.view + "|" + D.range + "|" + ws) body = '<div class="mv-msg">Loading ' + esc(ws) + "&hellip;</div>";
  else if (!st) body = '<div class="mv-msg">' + esc(ws) + " had no planned time or activity in this window.</div>";
  else {
    const t = b.targets, s = stateOf(st), series = st.series || [];
    const rings = ring(st.availability, "a", 230, 13) + '<div class="mv-rp">' + ring(st.performance, "p", 196, 13) + '</div><div class="mv-rq">' + ring(st.quality, "q", 162, 13) +
      '</div><div class="mv-ro"><div class="v ' + mClass(st.oee, t.oee) + '">' + mTxt(st.oee) + "</div><div>OEE</div></div>";
    const per = b.bucket === "day" ? "per day" : "per hour";
    body = '<div class="mv-detail">' +
      '<div class="pd-card mv-oee"><h3>OEE <span class="pd-h">' + esc(RANGES[D.range].toLowerCase()) + "</span></h3>" +
      '<div class="mv-state ' + s.cls + '">' + esc(s.txt) + (s.time ? " · " + esc(s.time) : "") + (s.since ? '<small>since ' + esc(fmtDT(s.since)) + "</small>" : "") + "</div>" +
      '<div class="mv-rings">' + rings + "</div>" +
      '<div class="mv-kv"><div><span>Target</span><b>' + pctTxt(t.oee) + '</b></div><div class="a"><span>Availability</span><b class="' + mClass(st.availability, t.availability) + '">' + mTxt(st.availability) +
      '</b></div><div class="p"><span>Performance</span><b class="' + mClass(st.performance, t.performance) + '">' + mTxt(st.performance) + '</b></div><div class="q"><span>Quality</span><b class="' +
      mClass(st.quality, t.quality) + '">' + mTxt(st.quality) + "</b></div></div>" +
      '<div class="pd-sub">' + num(st.good_units, 0) + " good of " + num(st.total_units, 0) + " · " + hrs(st.operating_time_s) + " running of " + hrs(st.planned_production_time_s) +
      " planned · " + esc(jobTxt(st)) + "</div></div>" +
      '<div class="pd-card"><h3>Good quantity <span class="pd-h">' + per + '</span></h3><div class="mv-ch">' + chart(series, "good_units", { cls: "b-qty" }) + "</div></div>" +
      '<div class="pd-card"><h3>Scrap <span class="pd-h">rejected units ' + per + '</span></h3><div class="mv-ch">' + chart(series, "rejected_units", { cls: "b-scrap" }) + "</div></div>" +
      '<div class="pd-card"><h3>Downtime by reason <span class="pd-h">availability losses</span></h3>' + lossBars(st.loss_by_reason_s) + "</div>" +
      '<div class="pd-card"><h3>Availability <span class="pd-h">' + per + '</span></h3><div class="mv-ch">' + chart(series, "availability", { pct: 1, target: t.availability }) + "</div></div>" +
      '<div class="pd-card"><h3>Performance <span class="pd-h">' + per + '</span></h3><div class="mv-ch">' + chart(series, "performance", { pct: 1, target: t.performance }) + "</div></div>" +
      '<div class="pd-card mv-two"><h3>OEE <span class="pd-h">' + per + '</span></h3><div class="mv-ch">' + chart(series, "oee", { pct: 1, target: t.oee }) + "</div></div>" +
      '<div class="pd-card"><h3>Data checks and issues <span class="pd-h">mes_oee engine ' + esc(b.engine_version || "") + "</span></h3>" + issueList(st, b.plant.issues) + "</div>" +
      "</div>";
  }
  $("#app").innerHTML = machinesHead(esc(ws)) + body;
}

function setView(view, ws) {
  D.view = view; D.ws = ws || null;
  if (view === "plant") { if (D.range === "yesterday") D.range = "today"; D.days = D.range === "7d" ? 7 : 1; }
  render();
  load();
}

document.addEventListener("click", (e) => {
  const v = e.target.closest && e.target.closest("[data-view]");
  if (v) { setView(v.dataset.view); return; }
  const r = e.target.closest && e.target.closest("[data-range]");
  if (r) { D.range = r.dataset.range; D.days = D.range === "7d" ? 7 : 1; render(); load(); return; }
  const m = e.target.closest && e.target.closest("[data-mv]");
  if (m && m.dataset.mv === "back") { setView("machines"); return; }
  if (m && m.dataset.mv === "full") {
    const el = document.documentElement;
    const p = el.requestFullscreen ? el.requestFullscreen() : null;
    if (p && p.catch) p.catch(() => document.body.classList.toggle("mv-kiosk"));
    else if (!p) document.body.classList.toggle("mv-kiosk");
    return;
  }
  const t = e.target.closest && e.target.closest(".mv-tile[data-ws]");
  if (t) setView("machines", t.dataset.ws);
});

document.addEventListener("change", (e) => {
  const m = e.target.closest && e.target.closest("[data-mv]");
  if (!m) return;
  if (m.dataset.mv === "metric") D.metric = m.value;
  if (m.dataset.mv === "filter") D.filter = m.value;
  render();
});
// ---- end Plant dashboard ----
