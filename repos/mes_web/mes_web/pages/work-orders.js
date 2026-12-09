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

// Page: Work Orders (M1) — KPI tiles + filterable table. Data: mes_work_orders.
const S = { status: "All", item: "", search: "", hist: false, sort: "planned_start_date", dir: 1, data: null };

async function load() {
  setBusy(true);
  try {
    S.data = await MES.get("mes_work_orders", { status: S.status, item: S.item, search: S.search, include_history: S.hist ? 1 : 0 });
    render();
  } catch (e) {
    toast(e.message, "err");
  } finally {
    setBusy(false);
  }
}

function kpiTile(key, label, value, cls) {
  return '<div class="kpi ' + cls + (S.status === key ? " sel" : "") + '" data-status="' + esc(key) + '"><div class="v">' + num(value, 0) +
    '</div><div class="l">' + esc(label) + "</div></div>";
}

function render() {
  const d = S.data || { kpi: {}, rows: [] };
  const k = d.kpi || {};
  // full item list from the server (does not shrink when a status/item filter is applied)
  const items = d.items || Array.from(new Set((d.rows || []).map((r) => r.production_item))).sort();
  const rows = (d.rows || []).slice().sort((a, b) => {
    const x = a[S.sort], y = b[S.sort];
    return (x > y ? 1 : x < y ? -1 : 0) * S.dir;
  });
  const th = (key, label, cls) => '<th class="sort ' + (cls || "") + '" data-sort="' + key + '">' + esc(label) + (S.sort === key ? (S.dir > 0 ? " ▲" : " ▼") : "") + "</th>";
  $("#app").innerHTML =
    navBar("Work Orders") +
    '<div class="row" style="justify-content:space-between"><h2>Work Orders <span class="spin"></span></h2>' +
    '<span class="muted small">As of ' + esc(fmtDT(d.as_of)) + " · company SHRDC</span></div>" +
    '<div class="kpis">' +
    kpiTile("Not Started", "Not Started", k.not_started, "k-grey") +
    kpiTile("In Process", "In Process", k.in_process, "k-amber") +
    kpiTile("Completed", "Completed", k.completed, "k-green") +
    kpiTile("Late", "Late (past planned end)", k.late, "k-red") +
    kpiTile("All", "All work orders" + (k.stopped ? " · " + k.stopped + " stopped" : ""), k.total, "k-blue") +
    "</div>" +
    '<div class="row" style="margin-bottom:10px">' +
    '<label class="f">Status<select id="f-status">' + ["All", "Not Started", "In Process", "Completed", "Stopped", "Closed", "Late"].map((s) =>
      "<option" + (s === S.status ? " selected" : "") + ">" + s + "</option>").join("") + "</select></label>" +
    '<label class="f">Item<select id="f-item"><option value="">All items</option>' + items.map((i) =>
      '<option' + (i === S.item ? " selected" : "") + ">" + esc(i) + "</option>").join("") + "</select></label>" +
    '<label class="f grow">Search<input id="f-search" placeholder="Work order, item code or name" value="' + esc(S.search) + '"></label>' +
    '<label class="f"><span>&nbsp;</span><span><input type="checkbox" id="f-hist" ' + (S.hist ? "checked" : "") + '> include simulated history</span></label>' +
    '<button class="btn" id="b-refresh">Refresh</button></div>' +
    (rows.length ? '<table class="t"><thead><tr>' + th("name", "Work order") + th("production_item", "Item") + th("qty", "Qty", "n") +
      th("produced_qty", "Produced", "n") + th("progress_pct", "Progress") + th("planned_start_date", "Planned start") +
      th("planned_end_date", "Planned end") + th("status", "Status") + th("production_plan", "Plan") + "</tr></thead><tbody>" +
      rows.map((r) => '<tr class="click" data-wo="' + esc(r.name) + '"><td><b>' + esc(r.name) + "</b></td><td>" + esc(r.production_item) +
        '<div class="muted small">' + esc(r.item_name) + '</div></td><td class="n">' + num(r.qty, 0) + '</td><td class="n">' + num(r.produced_qty, 0) +
        "</td><td>" + bar(r.progress_pct) + '<span class="muted small">' + num(r.progress_pct, 0) + "%</span></td><td>" + esc(fmtDT(r.planned_start_date)) +
        "</td><td>" + esc(fmtDT(r.planned_end_date)) + "</td><td>" + badge(r.status) + (r.late ? " " + badge("Late") : "") +
        '</td><td class="small">' + esc(r.production_plan || "") + (r.plan_tag ? '<div class="muted">' + esc(r.plan_tag) + "</div>" : "") + "</td></tr>").join("") +
      "</tbody></table>" : '<div class="card empty">No work orders match these filters.</div>') +
    '<p class="muted small">' + rows.length + " work order(s). Click a row to open it on the shopfloor: work order detail, issue materials and build.</p>";
}

document.addEventListener("click", (e) => {
  const tile = e.target.closest(".kpi");
  if (tile) { S.status = tile.dataset.status; load(); return; }
  const th = e.target.closest("th.sort");
  if (th) {
    const key = th.dataset.sort;
    S.dir = S.sort === key ? -S.dir : 1;
    S.sort = key;
    render();
    return;
  }
  const tr = e.target.closest("tr[data-wo]");
  if (tr) { MES.navigate("Shopfloor", { wo: tr.dataset.wo }); return; }
  if (e.target.id === "b-refresh") load();
});

document.addEventListener("change", (e) => {
  if (e.target.id === "f-status") { S.status = e.target.value; load(); }
  if (e.target.id === "f-item") { S.item = e.target.value; load(); }
  if (e.target.id === "f-hist") { S.hist = e.target.checked; load(); }
});

let searchTimer;
document.addEventListener("input", (e) => {
  if (e.target.id === "f-search") {
    clearTimeout(searchTimer);
    S.search = e.target.value;
    searchTimer = setTimeout(async () => {
      await load();
      const i = $("#f-search");
      if (i) { i.focus(); i.setSelectionRange(i.value.length, i.value.length); }
    }, 400);
  }
});

startPage(() => { render(); load(); });
