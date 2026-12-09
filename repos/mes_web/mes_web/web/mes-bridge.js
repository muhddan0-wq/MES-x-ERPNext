// mes-bridge.js: the `appsmith` object the MES page widgets expect, without AppSmith.
//
// Each MES page is an AppSmith custom widget (plain HTML/CSS/JS, extracted unchanged from appsmith/app/MES_TEST.json
// by appsmith/tools/extract_pages.py). Inside AppSmith the widget talks to the page through a small bridge:
//   appsmith.model        { store, query, user }   store = AppSmith storeValue()s, query = URL params, user = email
//   appsmith.onReady(cb), appsmith.onModelChange(cb)
//   appsmith.triggerEvent("onCall", {id, path, body})   the page's REST query runs POST path with body against
//                                                       ERPNext, then storeValue("mesResp_" + id, {ok, data | msg})
//   appsmith.triggerEvent("onNavigate", {page, params}) navigateTo (an http(s) URL opens a new window)
//   appsmith.triggerEvent("onPref", {key, value})       persistent storeValue for sfPref_* keys
// This file provides the same contract on a page served by ERPNext (/mes/<page>). Calls go to the same ERPNext with
// the signed-in user's session cookie and CSRF token; no API key or secret ever reaches the browser.
(function () {
  "use strict";
  const CFG = window.__MES_WEB__ || {};
  const CALL_RE = /^\/api\/method\/mes_[a-z_]+$/;          // the onCall allowlist of the AppSmith pages
  const PREF_RE = /^sfPref_[A-Za-z0-9_]+$/;                // the onPref allowlist of the AppSmith pages
  const PREF_NS = "mes-web:";                              // localStorage namespace for persisted prefs
  const KEEP_REPLIES = 60;                                 // replies kept in the store (AppSmith kept them all)
  const events = new Set(CFG.events || ["onCall", "onNavigate", "onPref"]);
  const listeners = [];
  const replies = [];

  // Routing: ERPNext serves /mes/<slug>?params. The static preview (web-preview/index.html) is one file, so there the
  // page goes in the query instead (CFG.route === "query": index.html?mes_page=<slug>&params).
  const QUERY_ROUTE = CFG.route === "query";

  function parseQuery() {
    const q = {};
    new URLSearchParams(location.search).forEach((v, k) => { if (!(QUERY_ROUTE && k === "mes_page")) q[k] = v; });
    return q;
  }

  function loadPrefs() {
    const out = {};
    try {
      for (let i = 0; i < localStorage.length; i++) {
        const k = localStorage.key(i);
        if (k && k.indexOf(PREF_NS) === 0) {
          const key = k.slice(PREF_NS.length);
          if (PREF_RE.test(key)) {
            try { out[key] = JSON.parse(localStorage.getItem(k)); } catch (e) { /* ignore a bad entry */ }
          }
        }
      }
    } catch (e) { /* storage off: prefs live in memory for this page */ }
    return out;
  }

  const model = { store: loadPrefs(), query: parseQuery(), user: CFG.user || "" };

  function notify() {
    // AppSmith hands the widget a fresh model object on every change; listeners read model.store.
    for (const cb of listeners.slice()) {
      try { cb(model); } catch (e) { setTimeout(() => { throw e; }, 0); }
    }
  }

  function store(key, value) {
    model.store = Object.assign({}, model.store, { [key]: value });
    notify();
  }

  function remember(key) {
    replies.push(key);
    while (replies.length > KEEP_REPLIES) {
      const old = replies.shift();
      if (old in model.store) {
        const s = Object.assign({}, model.store);
        delete s[old];
        model.store = s;
      }
    }
  }

  let signedOutShown = false;
  function signedOut() {
    if (signedOutShown || !window.MESWebUI) return;
    signedOutShown = true;
    window.MESWebUI.banner("Your ERPNext session has ended. Sign in again to keep working.", CFG.login || "/login");
  }

  async function call(id, path, body) {
    const key = "mesResp_" + id;
    if (!CALL_RE.test(String(path || ""))) {
      remember(key);
      return store(key, { ok: false, data: null, msg: "Blocked: only MES API methods may be called" });
    }
    let reply;
    try {
      const res = await fetch(path, {
        method: "POST",
        credentials: "same-origin",
        headers: {
          "Content-Type": "application/json",
          "Accept": "application/json",
          "X-Frappe-CSRF-Token": CFG.csrf || "",
          "X-Requested-With": "XMLHttpRequest",
        },
        body: typeof body === "string" ? body : JSON.stringify(body == null ? {} : body),
      });
      const text = await res.text();
      let data = text;
      try { data = text ? JSON.parse(text) : null; } catch (e) { /* keep the text, as AppSmith does */ }
      if (res.ok) {
        reply = { ok: true, data: data };
      } else {
        reply = { ok: false, data: data, status: res.status, msg: "Request failed with status code " + res.status };
        const blob = typeof data === "string" ? data : JSON.stringify(data || "");
        if (res.status === 401 || (res.status === 403 && /SessionExpired|CSRFTokenError|Not permitted.*Guest|login/i.test(blob))) signedOut();
      }
    } catch (e) {
      reply = { ok: false, data: null, msg: "Cannot reach ERPNext: " + (e && e.message ? e.message : e) };
    }
    remember(key);
    store(key, reply);
  }

  function pageUrl(page, params) {
    const pages = CFG.pages || [];
    const hit = pages.find((p) => p.name === page || p.slug === page);
    if (!hit) return null;
    const qs = new URLSearchParams();
    Object.keys(params || {}).forEach((k) => {
      const v = params[k];
      if (v === undefined || v === null) return;
      qs.set(k, typeof v === "object" ? JSON.stringify(v) : String(v));
    });
    const s = qs.toString();
    if (QUERY_ROUTE) return (CFG.base || "index.html") + "?mes_page=" + encodeURIComponent(hit.slug) + (s ? "&" + s : "");
    return (CFG.base || "/mes/") + hit.slug + (s ? "?" + s : "");
  }

  function navigate(page, params) {
    page = String(page || "");
    if (/^https?:/i.test(page)) {
      window.open(page, "_blank", "noopener");
      return;
    }
    const url = pageUrl(page, params);
    if (url) location.href = url;
    else console.warn("mes-bridge: no MES page called", page);
  }

  function pref(key, value) {
    if (!PREF_RE.test(String(key || ""))) return;
    try { localStorage.setItem(PREF_NS + key, JSON.stringify(value)); } catch (e) { /* memory only */ }
    store(key, value);
  }

  let ready = false;
  const readyQueue = [];
  function whenReady() {
    ready = true;
    readyQueue.splice(0).forEach((cb) => { try { cb(); } catch (e) { setTimeout(() => { throw e; }, 0); } });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", () => setTimeout(whenReady, 0));
  else setTimeout(whenReady, 0);

  window.appsmith = {
    model: model,
    get mode() { return "VIEW"; },
    onReady(cb) { if (ready) setTimeout(cb, 0); else readyQueue.push(cb); },
    onModelChange(cb) { listeners.push(cb); return () => { const i = listeners.indexOf(cb); if (i >= 0) listeners.splice(i, 1); }; },
    onUiChange() { return () => {}; },
    updateModel(patch) { Object.assign(model, patch || {}); notify(); },
    triggerEvent(name, args) {
      args = args || {};
      if (!events.has(name)) { console.warn("mes-bridge: this page has no", name, "event"); return; }
      if (name === "onCall") return call(args.id, args.path, args.body);
      if (name === "onNavigate") return navigate(args.page, args.params);
      if (name === "onPref") return pref(args.key, args.value);
    },
  };
  // Used by mes-camera.js: the same path AppSmith's CamScan.onCodeDetected took (storeValue sfCam {code, at}).
  window.MESBridge = { store: store, model: model, navigate: navigate, config: CFG };
})();
