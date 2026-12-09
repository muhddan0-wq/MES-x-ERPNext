// mes-ui.js: the few things AppSmith drew around the page widget, for the web MES.
//   - a small toolbar (signed-in user, ERPNext link, sign out; "Camera scan" on pages that had AppSmith's CamScan)
//   - the live camera scanner (replaces AppSmith's CODE_SCANNER_WIDGET "CamScan")
//   - a banner when the ERPNext session ends
// Everything lives in a Shadow DOM, so the widget's own CSS (body.tl *, body.pd * ...) cannot restyle it and its CSS
// cannot leak into the widget. The page widgets themselves are unchanged; they draw their own page menu.
(function () {
  "use strict";
  const CFG = window.__MES_WEB__ || {};
  const host = document.createElement("div");
  host.id = "mes-web-ui";
  host.style.cssText = "all:initial;position:fixed;z-index:2147483000;left:0;bottom:0;";
  const root = host.attachShadow({ mode: "open" });
  root.innerHTML = `
<style>
  :host { all: initial; }
  * { box-sizing: border-box; font: 12px/1.3 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; }
  .bar { position: fixed; left: 8px; bottom: 8px; display: flex; gap: 6px; align-items: center; padding: 4px 6px;
         background: rgba(17, 24, 39, .82); color: #f9fafb; border-radius: 8px; box-shadow: 0 2px 8px rgba(0,0,0,.25);
         opacity: .55; transition: opacity .15s; }
  .bar:hover, .bar:focus-within, .bar.cam { opacity: 1; }
  .bar .who { padding: 0 4px; max-width: 220px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .bar a, .bar button { color: #f9fafb; background: transparent; border: 1px solid rgba(255,255,255,.3); border-radius: 6px;
         padding: 3px 8px; cursor: pointer; text-decoration: none; }
  .bar button.cam { background: #2563eb; border-color: #2563eb; font-weight: 600; padding: 6px 12px; font-size: 13px; }
  .bar a:hover, .bar button:hover { border-color: #fff; }
  .banner { position: fixed; left: 0; right: 0; top: 0; padding: 10px 14px; background: #b91c1c; color: #fff; display: none;
            text-align: center; font-size: 14px; }
  .banner a { color: #fff; font-weight: 700; margin-left: 10px; }
  .scan { position: fixed; inset: 0; background: #000; display: none; flex-direction: column; align-items: center;
          justify-content: center; }
  .scan.on { display: flex; }
  .scan video { width: 100vw; height: 100vh; object-fit: cover; }
  .scan .frame { position: absolute; width: min(70vw, 70vh); height: min(70vw, 70vh); border: 3px solid rgba(255,255,255,.85);
                 border-radius: 16px; box-shadow: 0 0 0 100vmax rgba(0,0,0,.35); pointer-events: none; }
  .scan .top { position: absolute; top: 0; left: 0; right: 0; display: flex; justify-content: space-between; align-items: center;
               padding: 12px 14px; color: #fff; background: linear-gradient(rgba(0,0,0,.6), transparent); font-size: 15px; }
  .scan .top button { font-size: 15px; padding: 8px 16px; border-radius: 8px; border: 0; background: #fff; color: #111; cursor: pointer; }
  .scan .msg { position: absolute; bottom: 24px; left: 16px; right: 16px; text-align: center; color: #fff; font-size: 14px;
               text-shadow: 0 1px 2px #000; }
</style>
<div class="banner" part="banner"><span class="txt"></span><a class="go" href="#">Sign in</a></div>
<div class="bar" part="bar">
  <span class="who"></span>
  <button class="cam" type="button" hidden>Camera scan</button>
  <a class="desk" target="_blank" rel="noopener">ERPNext</a>
  <button class="out" type="button">Sign out</button>
</div>
<div class="scan" role="dialog" aria-label="Camera scan">
  <video playsinline muted></video>
  <div class="frame"></div>
  <div class="top"><span>Point the camera at a QR code or barcode</span><button type="button" class="close">Close</button></div>
  <div class="msg"></div>
</div>`;
  const $ = (s) => root.querySelector(s);
  $(".who").textContent = CFG.full_name ? CFG.full_name + " · " + CFG.user : CFG.user || "";
  $(".desk").href = CFG.desk || "/app";

  $(".out").addEventListener("click", async () => {
    try {
      await fetch("/api/method/logout", { method: "POST", credentials: "same-origin",
        headers: { "X-Frappe-CSRF-Token": CFG.csrf || "", "Accept": "application/json" } });
    } catch (e) { /* signed out or offline: the login page sorts it out */ }
    location.href = "/login?redirect-to=" + encodeURIComponent(location.pathname + location.search);
  });

  // banner(text, signInUrl): a red strip at the top. With a sign-in URL the button signs in again (back to this
  // page); without one it is an "OK" that hides the strip.
  function banner(text, signIn) {
    const go = $(".go");
    $(".txt").textContent = text;
    if (signIn) {
      go.textContent = "Sign in";
      go.href = signIn + (signIn.indexOf("?") < 0 ? "?redirect-to=" + encodeURIComponent(location.pathname + location.search) : "");
      go.onclick = null;
    } else {
      go.textContent = "OK";
      go.href = "#";
      go.onclick = (e) => { e.preventDefault(); $(".banner").style.display = "none"; };
    }
    $(".banner").style.display = "block";
  }

  // ---------------------------------------------------------------- live camera scan (AppSmith CamScan replacement)
  const scan = $(".scan"), video = $("video"), msg = $(".msg");
  let stream = null, timer = null, detector = null, canvas = null, busy = false;

  function stopCamera() {
    clearInterval(timer);
    timer = null;
    if (stream) stream.getTracks().forEach((t) => t.stop());
    stream = null;
    video.srcObject = null;
    scan.classList.remove("on");
    $(".bar").classList.remove("cam");
  }

  async function makeDetector() {
    if (!("BarcodeDetector" in window)) return null;
    try {
      const formats = await window.BarcodeDetector.getSupportedFormats();
      return formats && formats.length ? new window.BarcodeDetector({ formats }) : null;
    } catch (e) {
      return null;
    }
  }

  function found(code) {
    code = String(code || "").trim();
    if (!code) return;
    stopCamera();
    // Same as AppSmith's CamScan.onCodeDetected: storeValue('sfCam', {code, at}); the Shopfloor widget's
    // watchCamera(model) then calls handleScan(code).
    window.MESBridge.store("sfCam", { code: code, at: Date.now() });
  }

  async function tick() {
    if (busy || !stream || video.readyState < 2) return;
    busy = true;
    try {
      if (detector) {
        const hits = await detector.detect(video);
        if (hits && hits.length) return found(hits[0].rawValue);
      }
      if (typeof window.jsQR === "function") {
        const w = video.videoWidth, h = video.videoHeight;
        if (!w || !h) return;
        const scale = Math.min(1, 800 / Math.max(w, h));
        canvas = canvas || document.createElement("canvas");
        canvas.width = Math.round(w * scale);
        canvas.height = Math.round(h * scale);
        const ctx = canvas.getContext("2d", { willReadFrequently: true });
        ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
        const img = ctx.getImageData(0, 0, canvas.width, canvas.height);
        const r = window.jsQR(img.data, img.width, img.height, { inversionAttempts: "attemptBoth" });
        if (r && r.data) return found(r.data);
      }
    } catch (e) {
      /* a frame that fails to decode is normal */
    } finally {
      busy = false;
    }
  }

  async function startCamera() {
    if (!window.isSecureContext || !navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      banner("The camera needs HTTPS (or http://localhost on this computer). A USB/Bluetooth scanner and " +
             "\"Read photo\" work over plain http.");
      return;
    }
    detector = await makeDetector();
    if (!detector && typeof window.jsQR !== "function") {
      banner("This browser has no barcode reader. Use a USB scanner or \"Read photo\".");
      return;
    }
    msg.textContent = detector ? "Reading QR codes and barcodes" : "Reading QR codes (this browser cannot read 1D barcodes from the camera)";
    scan.classList.add("on");
    $(".bar").classList.add("cam");
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: false,
        video: { facingMode: { ideal: "environment" }, width: { ideal: 1280 }, height: { ideal: 720 } } });
      video.srcObject = stream;
      await video.play();
      timer = setInterval(tick, 200);
    } catch (e) {
      stopCamera();
      banner("Could not open the camera: " + (e && e.message ? e.message : e));
    }
  }

  $(".close").addEventListener("click", stopCamera);
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && scan.classList.contains("on")) stopCamera(); });
  if (CFG.camera) {
    $(".cam").hidden = false;
    $(".cam").addEventListener("click", startCamera);
  }

  function mount() { document.body.appendChild(host); }
  if (document.body) mount(); else document.addEventListener("DOMContentLoaded", mount);
  window.MESWebUI = { banner: banner, startCamera: startCamera, stopCamera: stopCamera, found: found };
})();
