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

// Page: Schedule Board (M2 read + M5 drag-and-drop). Data: mes_schedule_board; moves: mes_reschedule_job_card.
// Self-contained SVG-free Gantt (no CDN): one lane per workstation, x axis = each day's 07:00-18:00 window.
const DAY_START = 7, DAY_END = 18, ROW_H = 42, LABEL_W = 170, SNAP_MIN = 5;
const MOVABLE = ["Open", "Material Transferred"];
const COLORS = {
  "Open": "#3b82f6", "Material Transferred": "#06b6d4", "Work In Progress": "#f59e0b", "On Hold": "#a855f7",
  "Paused": "#a855f7", "Completed": "#10b981", "Submitted": "#10b981",
};
// Product lines, from the item code suffix (P1 naming: FG-DRL-800, SA-HSG-RH, SA-ARM-S = 800W motor parts, ...)
const FAMILIES = [
  { key: "DRL", label: "Drill", color: "#2563eb", test: (c) => /-DRL\b/.test(c) },
  { key: "RH", label: "Rotary Hammer", color: "#7c3aed", test: (c) => /-RH\b/.test(c) },
  { key: "CS", label: "Circular Saw", color: "#0f766e", test: (c) => /-CS\b/.test(c) },
  { key: "S", label: "800W motor parts (Drill + Hammer)", color: "#c2410c", test: (c) => /-S$/.test(c) },
  { key: "L", label: "1400W motor parts (Saw)", color: "#be185d", test: (c) => /-L$/.test(c) },
];
const family = (code) => FAMILIES.find((f) => f.test(code || "")) || { key: "?", label: "Other", color: "#6b7280" };
const shortCode = (code) => String(code || "").replace(/^(SA|FG)-/, "");
const S = { from: isoDate(new Date()), days: 7, type: "", zoom: 40, colorBy: "product", d: null, drag: null };

const dayW = () => (DAY_END - DAY_START) * S.zoom;
const fromDate = () => parseDT(S.from);

function timeToX(dt) {
  const d = dt instanceof Date ? dt : parseDT(dt);
  const day = Math.floor((new Date(d.getFullYear(), d.getMonth(), d.getDate()) - fromDate()) / 86400000);
  let h = d.getHours() + d.getMinutes() / 60;
  h = Math.max(DAY_START, Math.min(DAY_END, h));
  return day * dayW() + (h - DAY_START) * S.zoom;
}

function xToTime(x) {
  const day = Math.floor(x / dayW());
  let mins = ((x - day * dayW()) / S.zoom + DAY_START) * 60;
  mins = Math.round(mins / SNAP_MIN) * SNAP_MIN;
  const d = addDays(fromDate(), day);
  d.setHours(0, mins, 0, 0);
  return d;
}

async function load() {
  setBusy(true);
  try {
    S.d = await MES.get("mes_schedule_board", {
      from_date: S.from, to_date: isoDate(addDays(fromDate(), S.days - 1)), workstation_type: S.type,
    });
    render();
  } catch (e) {
    toast(e.message, "err");
  } finally {
    setBusy(false);
  }
}

function jobInfo(jc) {
  const blocks = S.d.items.filter((i) => i.job_card === jc).sort((a, b) => (a.start > b.start ? 1 : -1));
  return { blocks, first: blocks[0], start: blocks[0] && blocks[0].start, end: blocks.length && blocks[blocks.length - 1].end };
}

function render() {
  const d = S.d || { groups: [], items: [], conflicts: { count: 0, job_cards: [] }, workstation_types: [] };
  const conflictSet = new Set(d.conflicts.job_cards || []);
  const totalW = S.days * dayW();
  const now = new Date();
  let header = "", shade = "";
  for (let i = 0; i < S.days; i++) {
    const day = addDays(fromDate(), i);
    const wk = day.getDay() === 0 || day.getDay() === 6;
    header += '<div class="g-day' + (wk ? " wk" : "") + '" style="left:' + i * dayW() + "px;width:" + dayW() + 'px">' + fmtD(day) +
      '<span class="g-hrs">' + [8, 12, 13, 17].map((h) => '<i style="left:' + (h - DAY_START) * S.zoom + 'px">' + h + "</i>").join("") + "</span></div>";
    // non-working bands: before 08:00, lunch 12-13, after 17:00 (from the P1 shift calendar), whole weekend days
    shade += wk ? '<div class="g-off" style="left:' + i * dayW() + "px;width:" + dayW() + 'px"></div>'
      : [[7, 8], [12, 13], [17, 18]].map((b) => '<div class="g-off" style="left:' + (i * dayW() + (b[0] - DAY_START) * S.zoom) + "px;width:" + (b[1] - b[0]) * S.zoom + 'px"></div>').join("") +
        '<div class="g-sep" style="left:' + i * dayW() + 'px"></div>';
  }
  const nowX = now >= fromDate() && now < addDays(fromDate(), S.days) ? timeToX(now) : -1;
  const lanes = d.groups.map((g, gi) => {
    const bars = d.items.filter((it) => it.group === g.id).map((it) => {
      const x = timeToX(it.start), w = Math.max(4, timeToX(it.end) - x);
      const movable = MOVABLE.indexOf(it.status) >= 0;
      const fill = S.colorBy === "status" ? COLORS[it.status] || "#6b7280" : family(it.item).color;
      const st = it.status === "Completed" ? " st-done" : it.status === "Work In Progress" ? " st-wip" : (it.status === "On Hold" || it.status === "Paused") ? " st-hold" : "";
      // shrink the label to fit: "ARM-S ×65" -> "ARM-S" -> "" (about 7px per character); the hover card has everything
      const tick = it.status === "Completed" ? "✓ " : "";
      const full = tick + shortCode(it.item) + " ×" + num(it.qty, 0), codeOnly = tick + shortCode(it.item);
      const fits = (t) => t.length * 7 + 12 <= w;
      const label = fits(full) ? full : fits(codeOnly) ? codeOnly : "";
      return '<div class="g-bar' + (movable ? " mv" : "") + st + (conflictSet.has(it.job_card) ? " cf" : "") + '" data-jc="' + esc(it.job_card) + '" data-id="' + esc(it.id) +
        '" style="left:' + x + "px;width:" + w + "px;background:" + fill + '">' + esc(label) + "</div>";
    }).join("");
    return '<div class="g-row" data-row="' + gi + '" style="top:' + gi * ROW_H + "px;height:" + ROW_H + 'px"><div class="g-label"><b>' + esc(g.id) + "</b><span>" +
      esc(noPrefix(g.workstation_type)) + (g.capacity > 1 ? " · cap " + g.capacity : "") + '</span></div><div class="g-lane" style="width:' + totalW + 'px">' + bars + "</div></div>";
  }).join("");

  $("#app").innerHTML =
    navBar("Schedule Board") +
    '<div class="row" style="margin-bottom:6px">' +
    '<h2 style="margin:0 12px 0 0">Schedule Board <span class="spin"></span></h2>' +
    '<label class="f">From<input type="date" id="f-from" value="' + esc(S.from) + '"></label>' +
    '<label class="f">Days<select id="f-days">' + [7, 14, 21, 30, 45, 60].map((n) => "<option" + (n === S.days ? " selected" : "") + ">" + n + "</option>").join("") + "</select></label>" +
    '<label class="f">Workstation type<select id="f-type"><option value="">All types</option>' + (d.workstation_types || []).map((t) =>
      "<option" + (t === S.type ? " selected" : "") + ">" + esc(t) + "</option>").join("") + "</select></label>" +
    '<label class="f">Zoom<select id="f-zoom">' + [[12, "S"], [24, "M"], [40, "L"], [64, "XL"]].map((z) =>
      '<option value="' + z[0] + '"' + (z[0] === S.zoom ? " selected" : "") + ">" + z[1] + "</option>").join("") + "</select></label>" +
    '<label class="f">Colour by<select id="f-color"><option value="product"' + (S.colorBy === "product" ? " selected" : "") + ">Product line</option>" +
    '<option value="status"' + (S.colorBy === "status" ? " selected" : "") + ">Job status</option></select></label>" +
    '<button class="btn" id="b-refresh">Refresh</button></div>' +
    '<div class="g-legend small">' + (S.colorBy === "status"
      ? ["Open", "Work In Progress", "On Hold", "Completed"].map((k) => '<span><i style="background:' + COLORS[k] + '"></i>' + k + "</span>").join("")
      : FAMILIES.map((f) => '<span><i style="background:' + f.color + '"></i>' + esc(f.label) + "</span>").join("") +
        '<span class="muted">✓ completed · striped = in progress · dashed = on hold</span>') +
    '<span class="muted">Bar label = item code without SA-/FG- and quantity, e.g. "ARM-S ×65". Hover a bar for details.</span></div>' +
    (d.conflicts.count
      ? '<div class="banner err">⚠ ' + d.conflicts.count + " capacity conflict slot(s): " + esc(d.conflicts.job_cards.join(", ")) + " (outlined red)</div>"
      : '<div class="banner ok">No capacity conflicts · ' + d.job_card_count + " job cards, " + d.items.length + " scheduled blocks in view</div>") +
    '<div class="g-wrap" id="gwrap"><div class="g-inner" style="width:' + (totalW + LABEL_W) + "px;height:" + (d.groups.length * ROW_H + 40) + 'px">' +
    '<div class="g-head" style="width:' + (totalW + LABEL_W) + 'px"><div class="g-corner">Workstation</div><div class="g-days" style="width:' + totalW + 'px">' + header + "</div></div>" +
    '<div class="g-body" style="height:' + d.groups.length * ROW_H + 'px"><div class="g-shade" style="left:' + LABEL_W + "px;width:" + totalW + 'px">' + shade +
    (nowX >= 0 ? '<div class="g-now" style="left:' + nowX + 'px"></div>' : "") + "</div>" + lanes + "</div></div></div>" +
    '<p class="muted small">Drag an open job card along its row (or to another workstation of the same type). ERPNext checks shift, holiday, capacity and ' +
    "operation order first and refuses invalid moves; you confirm valid ones. Click a bar for details.</p>" +
    '<div id="g-tip" class="g-tip"></div>';
}

// ---- hover card ----
document.addEventListener("pointerover", (e) => {
  const tip = $("#g-tip");
  if (!tip) return;
  const bar = e.target.closest && e.target.closest(".g-bar");
  if (!bar || S.drag) { tip.style.display = "none"; return; }
  const it = S.d.items.find((i) => i.id === bar.dataset.id);
  if (!it) return;
  const info = jobInfo(it.job_card), fam = family(it.item);
  tip.innerHTML = '<div class="t1"><i style="background:' + fam.color + '"></i>' + esc(it.item) + " × " + num(it.qty, 0) + "</div>" +
    '<div class="t2">' + esc(it.item_name || "") + "</div><table>" +
    [["Operation", it.operation], ["Job card", it.job_card + " · " + it.status], ["Work order", it.work_order + (it.plan ? " · " + it.plan : "")],
      ["Product line", fam.label], ["This block", fmtDT(it.start) + " → " + fmtDT(it.end).slice(-5)],
      ["Whole job", fmtDT(info.start) + " → " + fmtDT(info.end) + (info.blocks.length > 1 ? " (" + info.blocks.length + " blocks)" : "")],
      ["Done", num(it.completed_qty, 0) + " of " + num(it.qty, 0)]].map((r) => "<tr><td>" + esc(r[0]) + "</td><td>" + esc(r[1]) + "</td></tr>").join("") +
    '</table><div class="t3">' + (MOVABLE.indexOf(it.status) >= 0 ? "Drag to reschedule · click for options" : "Started or finished: cannot be moved") + "</div>";
  tip.style.display = "block";
});
document.addEventListener("pointermove", (e) => {
  const tip = $("#g-tip");
  if (!tip || tip.style.display !== "block") return;
  if (S.drag) { tip.style.display = "none"; return; }
  const x = Math.min(e.clientX + 14, innerWidth - tip.offsetWidth - 8);
  const y = e.clientY + 16 + tip.offsetHeight > innerHeight ? e.clientY - tip.offsetHeight - 10 : e.clientY + 16;
  tip.style.left = x + "px";
  tip.style.top = y + "px";
});

// ---- drag & drop ----
document.addEventListener("pointerdown", (e) => {
  const bar = e.target.closest(".g-bar");
  if (!bar || e.button > 0) return;
  const jc = bar.dataset.jc;
  const info = jobInfo(jc);
  const row = bar.closest(".g-row");
  S.drag = {
    jc, info, bar, x0: e.clientX, y0: e.clientY, row0: Number(row.dataset.row), moved: false,
    movable: bar.classList.contains("mv"), els: $$('.g-bar[data-jc="' + CSS.escape(jc) + '"]'),
  };
  S.drag.els.forEach((el) => { el.dataset.left = el.style.left; });
  bar.setPointerCapture(e.pointerId);
  e.preventDefault();
});

document.addEventListener("pointermove", (e) => {
  const g = S.drag;
  if (!g) return;
  const dx = e.clientX - g.x0, dy = e.clientY - g.y0;
  if (!g.moved && Math.abs(dx) + Math.abs(dy) < 4) return;
  g.moved = true;
  if (!g.movable) return;
  const rows = Math.round(dy / ROW_H);
  g.dx = dx;
  g.rowTo = Math.max(0, Math.min(S.d.groups.length - 1, g.row0 + rows));
  g.els.forEach((el) => {
    el.classList.add("ghost");
    el.style.left = parseFloat(el.dataset.left) + dx + "px";
    el.style.transform = "translateY(" + (g.rowTo - g.row0) * ROW_H + "px)";
  });
  const t = xToTime(timeToX(g.info.start) + dx);
  g.bar.setAttribute("data-tip", fmtDT(t) + (g.rowTo !== g.row0 ? " · " + S.d.groups[g.rowTo].id : ""));
});

document.addEventListener("pointerup", async (e) => {
  const g = S.drag;
  if (!g) return;
  S.drag = null;
  g.els.forEach((el) => { el.classList.remove("ghost"); el.style.left = el.dataset.left; el.style.transform = ""; });
  g.bar.removeAttribute("data-tip");
  if (!g.moved) return showDetails(g.jc);
  if (!g.movable) return toast(g.jc + " has started or finished (" + g.info.first.status + "); only open job cards can be moved.", "err");
  const newStart = xToTime(timeToX(g.info.start) + g.dx);
  const ws = S.d.groups[g.rowTo].id;
  const body = { job_card: g.jc, new_start: isoDT(newStart) };
  if (ws !== g.info.first.group) body.workstation = ws;
  setBusy(true);
  let check;
  try {
    check = await MES.post("mes_reschedule_job_card", Object.assign({ dry_run: 1 }, body));
  } catch (err) {
    setBusy(false);
    return dialog("Move refused by ERPNext", '<div class="banner err">' + esc(err.message) + "</div>", "OK", { noCancel: true });
  }
  setBusy(false);
  const f = g.info.first;
  const ok = await dialog("Reschedule " + g.jc + "?",
    "<b>" + esc(f.operation) + "</b> · " + esc(f.work_order) + " · " + esc(f.item) + " × " + esc(f.qty) + "<br><br>" +
    "From: " + esc(f.group + " · " + fmtDT(g.info.start) + " → " + fmtDT(g.info.end)) + "<br>" +
    "To: <b>" + esc(check.workstation + " · " + fmtDT(check.start) + " → " + fmtDT(check.end)) + "</b><br>" +
    '<span class="muted small">' + check.blocks.length + " block(s): " + check.blocks.map((b) => esc(fmtDT(b.from_time, false) + "–" + fmtDT(b.to_time, false).slice(-5))).join(", ") + "</span>",
    "Save move");
  if (!ok) return;
  setBusy(true);
  try {
    const r = await MES.post("mes_reschedule_job_card", body);
    toast("Saved: " + r.job_card + " now " + r.workstation + " " + fmtDT(r.start) + " → " + fmtDT(r.end));
    await load();
  } catch (err) {
    dialog("Move refused by ERPNext", '<div class="banner err">' + esc(err.message) + "</div>", "OK", { noCancel: true });
  } finally {
    setBusy(false);
  }
});

async function showDetails(jc) {
  const info = jobInfo(jc), f = info.first;
  const go = await dialog(jc + " · " + f.operation,
    '<div class="grid2">' +
    [["Work order", f.work_order], ["Item", f.item + " · " + (f.item_name || "")], ["Workstation", f.group + " (" + f.workstation_type + ")"], ["Status", f.status],
      ["Qty", num(f.qty, 0) + " (done " + num(f.completed_qty, 0) + ")"], ["Scheduled", fmtDT(info.start) + " → " + fmtDT(info.end)]].map((p) =>
      '<div class="kv"><div class="k">' + esc(p[0]) + '</div><div class="v">' + esc(p[1]) + "</div></div>").join("") + "</div>" +
    '<p class="muted small">' + info.blocks.length + " scheduled block(s). " + (MOVABLE.indexOf(f.status) >= 0 ? "Drag the bar to reschedule." : "Started/finished jobs cannot be moved.") + "</p>",
    "Open work order");
  if (go) MES.navigate("Shopfloor", { wo: f.work_order });
}

document.addEventListener("change", (e) => {
  if (e.target.id === "f-from") S.from = e.target.value || isoDate(new Date());
  if (e.target.id === "f-days") S.days = Number(e.target.value);
  if (e.target.id === "f-type") S.type = e.target.value;
  if (e.target.id === "f-zoom") { S.zoom = Number(e.target.value); return render(); }
  if (e.target.id === "f-color") { S.colorBy = e.target.value; return render(); }
  if (["f-from", "f-days", "f-type"].indexOf(e.target.id) >= 0) load();
});
document.addEventListener("click", (e) => { if (e.target.id === "b-refresh") load(); });

startPage(() => { render(); load(); });
