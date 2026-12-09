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

// Page: New Plan (M3). Data/actions: mes_create_plan (list_items=1 | preview=1 | create).
const S = { items: [], lines: [], nextDay: "", preview: null, result: null };

function renderLines() {
  return S.lines.map((l, i) =>
    '<div class="row" style="margin-bottom:6px" data-line="' + i + '">' +
    '<label class="f grow">Finished good<select data-f="item">' + S.items.map((it) =>
      '<option value="' + esc(it.item) + '"' + (it.item === l.item ? " selected" : "") + ">" + esc(it.item + " · " + it.item_name) + "</option>").join("") + "</select></label>" +
    '<label class="f">Quantity<input data-f="qty" type="number" min="1" step="1" value="' + esc(l.qty) + '"></label>' +
    '<label class="f">Start date<input data-f="start" type="date" value="' + esc(l.start) + '"></label>' +
    '<button class="btn" data-del="' + i + '" ' + (S.lines.length < 2 ? "disabled" : "") + ">Remove</button></div>").join("");
}

function render() {
  const p = S.preview, r = S.result;
  $("#app").innerHTML =
    navBar("New Plan") +
    '<h2>New production plan <span class="spin"></span></h2>' +
    '<div class="card"><p class="muted small" style="margin-top:0">ERPNext creates a Production Plan with all sub-assemblies (combined), makes the work orders, ' +
    "sets the P1 warehouses and submits them sub-assemblies first, each parent starting when its children finish. Job cards are slotted into " +
    "workstation shifts by ERPNext's capacity planner.</p>" +
    '<div id="lines">' + renderLines() + "</div>" +
    '<div class="row"><button class="btn" id="b-add">+ Add finished good</button><span class="grow"></span>' +
    '<button class="btn" id="b-preview">Preview sub-assemblies</button><button class="btn primary" id="b-create">Create plan…</button></div></div>' +
    (p ? "<h3>Preview: " + p.work_orders_expected + " work orders will be created</h3>" +
      '<table class="t"><thead><tr><th>Item</th><th>Name</th><th>Level</th><th class="n">Qty</th><th>Used in</th><th>BOM</th></tr></thead><tbody>' +
      p.finished_goods.map((f) => "<tr><td><b>" + esc(f.item) + "</b></td><td>" + esc(f.item_name) + '</td><td>Finished good</td><td class="n">' + num(f.qty, 0) +
        '</td><td class="muted">starts ' + esc(fmtDT(f.start)) + "</td><td>" + esc(f.bom) + "</td></tr>").join("") +
      p.sub_assemblies.map((s) => "<tr><td>" + esc(s.item) + "</td><td>" + esc(s.item_name) + "</td><td>Sub-assembly L" + s.level + '</td><td class="n">' +
        num(s.qty) + "</td><td>" + esc((s.used_in || []).join(", ")) + "</td><td>" + esc(s.bom) + "</td></tr>").join("") +
      "</tbody></table>" + '<p class="muted small">Build order: ' + esc(p.build_order.join(" → ")) + "</p>" : "") +
    (r ? '<h3>Created ' + esc(r.production_plan) + "</h3>" +
      '<div class="banner ' + (r.conflicts.count || r.blocks_outside_shift.length ? "err" : "ok") + '">' + r.work_orders.length + " work orders, " + r.job_cards +
      " job cards (" + r.blocks + " scheduled blocks) from " + esc(fmtDT(r.start)) + " to " + esc(fmtDT(r.end)) + ". Blocks outside shifts: " +
      r.blocks_outside_shift.length + ". Capacity conflicts: " + r.conflicts.count + ".</div>" +
      '<table class="t"><thead><tr><th>Work order</th><th>Item</th><th class="n">Qty</th><th>Planned start</th><th>Planned end</th></tr></thead><tbody>' +
      r.work_orders.map((w) => '<tr class="click" data-wo="' + esc(w.name) + '"><td><b>' + esc(w.name) + "</b></td><td>" + esc(w.item) + '<div class="muted small">' +
        esc(w.item_name) + '</div></td><td class="n">' + num(w.qty, 0) + "</td><td>" + esc(fmtDT(w.planned_start_date)) + "</td><td>" + esc(fmtDT(w.planned_end_date)) +
        "</td></tr>").join("") + "</tbody></table>" +
      '<p><a class="lnk" href="#" data-nav="Schedule Board">Open the Schedule Board →</a></p>' : "");
}

function readLines() {
  return S.lines.map((l) => ({ item: l.item, qty: Number(l.qty), start: l.start }));
}

async function preview() {
  setBusy(true);
  try {
    S.preview = await MES.post("mes_create_plan", { items: readLines(), preview: 1 });
    S.result = null;
    render();
  } catch (e) {
    toast(e.message, "err");
  } finally {
    setBusy(false);
  }
}

async function create() {
  const lines = readLines();
  const ok = await dialog("Create production plan",
    "This creates and submits a Production Plan and its work orders in ERPNext for:<ul>" +
    lines.map((l) => "<li><b>" + esc(l.qty) + " × " + esc(l.item) + "</b> from " + esc(l.start) + "</li>").join("") + "</ul>", "Create plan");
  if (!ok) return;
  setBusy(true);
  try {
    S.result = await MES.post("mes_create_plan", { items: lines });
    S.preview = null;
    render();
    toast("Created " + S.result.production_plan + " with " + S.result.work_orders.length + " work orders");
  } catch (e) {
    toast(e.message, "err");
  } finally {
    setBusy(false);
  }
}

document.addEventListener("click", (e) => {
  if (e.target.id === "b-add") {
    const used = S.lines.map((l) => l.item);
    const next = S.items.find((it) => used.indexOf(it.item) < 0) || S.items[0];
    S.lines.push({ item: next ? next.item : "", qty: 10, start: S.nextDay });
    render();
  } else if (e.target.dataset.del !== undefined) {
    S.lines.splice(Number(e.target.dataset.del), 1);
    render();
  } else if (e.target.id === "b-preview") preview();
  else if (e.target.id === "b-create") create();
  else {
    const tr = e.target.closest("tr[data-wo]");
    if (tr) MES.navigate("Shopfloor", { wo: tr.dataset.wo });
  }
});

document.addEventListener("change", (e) => {
  const row = e.target.closest("[data-line]");
  if (row && e.target.dataset.f) {
    S.lines[Number(row.dataset.line)][e.target.dataset.f] = e.target.value;
    S.preview = null;
  }
});

startPage(async () => {
  render();
  setBusy(true);
  try {
    const m = await MES.get("mes_create_plan", { list_items: 1 });
    S.items = m.items || [];
    S.nextDay = m.next_working_day;
    S.lines = [{ item: (S.items.find((i) => i.item === "FG-DRL-800") || S.items[0] || {}).item, qty: 10, start: S.nextDay }];
    render();
  } catch (e) {
    toast(e.message, "err");
  } finally {
    setBusy(false);
  }
});
