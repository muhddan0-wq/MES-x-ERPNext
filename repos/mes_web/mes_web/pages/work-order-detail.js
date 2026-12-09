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

function navBar(active) {
  const pages = ["Work Orders", "Work Order Detail", "New Plan", "Schedule Board", "Capacity", "Workstation Queue"];
  return '<nav class="nav"><b>MES · P1 Shah Alam</b>' + pages.map((p) =>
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

// Page: Work Order Detail (M1 read + M4 actions). Data: mes_work_order_detail; actions: mes_work_order_action.
const S = { wo: "", d: null, list: [] };

async function load() {
  if (!S.wo) return renderPicker();
  setBusy(true);
  try {
    S.d = await MES.get("mes_work_order_detail", { work_order: S.wo });
    render();
  } catch (e) {
    S.d = null;
    render();
    toast(e.message, "err");
  } finally {
    setBusy(false);
  }
}

async function renderPicker() {
  $("#app").innerHTML = navBar("Work Order Detail") + '<h2>Work Order Detail</h2><div class="card"><div class="row">' +
    '<label class="f grow">Work order<select id="pick"><option value="">Loading…</option></select></label>' +
    '<button class="btn primary" id="b-open">Open</button></div></div>';
  try {
    const m = await MES.get("mes_work_orders", {});
    S.list = m.rows || [];
    $("#pick").innerHTML = '<option value="">Choose…</option>' + S.list.map((r) =>
      '<option value="' + esc(r.name) + '">' + esc(r.name + " · " + r.production_item + " × " + r.qty + " · " + r.status) + "</option>").join("");
  } catch (e) {
    toast(e.message, "err");
  }
}

function kv(k, v) {
  return '<div class="kv"><div class="k">' + esc(k) + '</div><div class="v">' + v + "</div></div>";
}

function render() {
  const d = S.d;
  if (!d) {
    $("#app").innerHTML = navBar("Work Order Detail") + '<h2>Work Order ' + esc(S.wo) + '</h2><div class="card empty">Could not load this work order.</div>';
    return;
  }
  const h = d.header, a = d.actions;
  const transferPct = h.qty ? (100 * (h.transferred_qty || 0)) / h.qty : 0;
  $("#app").innerHTML =
    navBar("Work Order Detail") +
    '<div class="row" style="justify-content:space-between"><h2>' + esc(h.name) + " · " + esc(h.production_item) + ' <span class="spin"></span></h2>' +
    '<div class="row"><a class="lnk" href="#" data-nav="Work Orders">← All work orders</a>' +
    '<a class="lnk" target="_blank" rel="noopener" href="' + MES.deskUrl("Work Order", h.name) + '">Open in ERPNext ↗</a></div></div>' +
    '<div class="card"><div class="grid2">' +
    kv("Item", esc(h.item_name)) + kv("Status", badge(h.status) + (h.late ? " " + badge("Late") : "")) +
    kv("Qty to make", num(h.qty, 0)) + kv("Produced", num(h.produced_qty, 0)) +
    kv("Planned start", esc(fmtDT(h.planned_start_date))) + kv("Planned end", esc(fmtDT(h.planned_end_date))) +
    kv("Actual start", esc(fmtDT(h.actual_start_date) || "-")) + kv("Actual end", esc(fmtDT(h.actual_end_date) || "-")) +
    kv("BOM", esc(h.bom_no)) + kv("Production plan", esc(h.production_plan || "-")) +
    kv("Source / WIP", esc((h.source_warehouse || "") + " → " + (h.wip_warehouse || ""))) + kv("Target", esc(h.fg_warehouse || "")) +
    "</div>" +
    '<div class="row" style="margin-top:12px"><div class="grow"><div class="small muted">Produced ' + num(h.produced_qty, 0) + " / " + num(h.qty, 0) +
    " (" + num(h.progress_pct, 0) + "%)</div>" + bar(h.progress_pct, "lg") + "</div>" +
    '<div class="grow"><div class="small muted">Materials issued for ' + num(h.transferred_qty, 0) + " / " + num(h.qty, 0) + "</div>" + bar(transferPct, "lg blue") + "</div></div>" +
    '<div class="row" style="margin-top:12px">' +
    '<button class="btn" data-act="stop" ' + (a.stop ? "" : "disabled") + ">Stop</button>" +
    '<button class="btn" data-act="resume" ' + (a.resume ? "" : "disabled") + ">Resume</button>" +
    '<button class="btn primary" data-act="issue" ' + (a.issue ? "" : "disabled") + ">Issue materials…</button>" +
    '<button class="btn primary" data-act="finish" ' + (a.finish ? "" : "disabled") + ">Finish (manufacture)…</button>" +
    '<button class="btn danger" data-act="close" ' + (a.close ? "" : "disabled") + ">Close…</button>" +
    '<span class="muted small">Every action is validated by ERPNext.</span></div><div id="msg"></div></div>' +
    "<h3>Operations</h3>" +
    '<table class="t"><thead><tr><th>#</th><th>Operation</th><th>Workstation</th><th class="n">Mins</th><th>Job card</th><th>Status</th>' +
    "<th>Scheduled start</th><th>Scheduled end</th><th>Actual</th></tr></thead><tbody>" +
    d.operations.map((o) => "<tr><td>" + o.idx + "</td><td>" + esc(o.operation) + '<div class="muted small">' + esc(o.workstation_type) + "</div></td><td>" +
      esc(o.workstation || "-") + '</td><td class="n">' + num(o.time_in_mins, 0) + "</td><td>" +
      (o.job_card ? '<a class="lnk" target="_blank" rel="noopener" href="' + MES.deskUrl("Job Card", o.job_card) + '">' + esc(o.job_card) + "</a>" : "-") +
      "</td><td>" + badge(o.job_card_status || o.op_status) + "</td><td>" + esc(fmtDT(o.scheduled_start)) + "</td><td>" + esc(fmtDT(o.scheduled_end)) +
      '</td><td class="small">' + esc(o.actual_start ? fmtDT(o.actual_start) + " → " + (fmtDT(o.actual_end) || "…") : "-") + "</td></tr>").join("") +
    "</tbody></table>" +
    "<h3>Materials</h3>" +
    '<table class="t"><thead><tr><th>Item</th><th>Source</th><th class="n">Required</th><th class="n">Transferred</th><th class="n">Consumed</th>' +
    '<th class="n">In stock</th><th class="n">Short</th></tr></thead><tbody>' +
    d.materials.map((m) => "<tr><td><b>" + esc(m.item_code) + '</b><div class="muted small">' + esc(m.item_name) + '</div></td><td class="small">' +
      esc(m.source_warehouse) + '</td><td class="n">' + num(m.required_qty) + '</td><td class="n">' + num(m.transferred_qty) + '</td><td class="n">' +
      num(m.consumed_qty) + '</td><td class="n">' + num(m.in_stock) + '</td><td class="n ' + (m.short > 0 ? "red" : "") + '">' + (m.short > 0 ? num(m.short) : "–") + "</td></tr>").join("") +
    "</tbody></table>" +
    '<p class="muted small">In stock = actual qty in the source warehouse. Short = still to transfer minus in stock.</p>';
}

async function doAction(act) {
  const h = S.d.header, a = S.d.actions;
  let qty = 0;
  if (act === "issue" || act === "finish") {
    const max = act === "issue" ? a.max_issue_qty : a.max_finish_qty;
    const v = await dialog(act === "issue" ? "Issue materials" : "Finish (manufacture)",
      (act === "issue"
        ? "Creates and submits a <b>Material Transfer for Manufacture</b> stock entry from " + esc(h.source_warehouse) + " to " + esc(h.wip_warehouse) + "."
        : "Creates and submits a <b>Manufacture</b> stock entry into " + esc(h.fg_warehouse) + ". ERPNext requires the job cards for this quantity to be completed.") +
      '<br><br><label class="f">Quantity (max ' + num(max) + ')<input name="qty" type="number" min="1" max="' + max + '" value="' + max + '"></label>',
      act === "issue" ? "Issue" : "Finish", { withValues: true });
    if (!v) return;
    qty = Number(v.qty);
  } else {
    const text = {
      stop: "Stop work order " + h.name + "? Job cards cannot be worked on while it is stopped.",
      resume: "Resume work order " + h.name + "?",
      close: "Close work order " + h.name + "? A closed work order cannot be reopened, and no more stock entries can be made against it.",
    }[act];
    if (!(await dialog(act[0].toUpperCase() + act.slice(1) + " work order", esc(text), act[0].toUpperCase() + act.slice(1), { danger: act === "close" }))) return;
  }
  setBusy(true);
  try {
    const r = await MES.post("mes_work_order_action", { work_order: h.name, action: act, qty: qty });
    const se = r.stock_entry ? ' Stock entry <a class="lnk" target="_blank" rel="noopener" href="' + MES.deskUrl("Stock Entry", r.stock_entry) + '">' + esc(r.stock_entry) + "</a> submitted." : "";
    await load();
    $("#msg").innerHTML = '<div class="banner ok">' + esc(act) + " done: " + esc(r.before) + " → " + esc(r.status) + "." + se + "</div>";
  } catch (e) {
    $("#msg").innerHTML = '<div class="banner err">ERPNext refused: ' + esc(e.message) + "</div>";
  } finally {
    setBusy(false);
  }
}

document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-act]");
  if (b && !b.disabled) { doAction(b.dataset.act); return; }
  if (e.target.id === "b-open") {
    const v = $("#pick").value;
    if (v) MES.navigate("Work Order Detail", { wo: v });
  }
});

startPage((model) => {
  S.wo = ((model.query || {}).wo || "").trim();
  load();
  // navigateTo() to this same page with another ?wo= does not reload the widget: follow the URL param
  appsmith.onModelChange((m) => {
    const w = (((m || {}).query || {}).wo || "").trim();
    if (w && w !== S.wo) { S.wo = w; load(); }
  });
});
