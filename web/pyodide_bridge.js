"use strict";
// BoardAudit-DRC GitHub Pages / WebAssembly (Pyodide) bridge.
// Only loaded in the static GitHub Pages build; local Python server never loads this file.

(() => {
  document.documentElement.classList.add("web-mod");

  const overlay = document.createElement("div");
  overlay.id = "webYukleniyor";
  overlay.className = "web-yukleniyor";
  overlay.innerHTML = `
    <div class="web-yukleniyor-kart">
      <img src="./statik/logo-64.png" alt="BoardAudit-DRC" width="48" height="48">
      <h2>BoardAudit-DRC WebAssembly</h2>
      <p id="webYukMesaj">Python denetim motoru tarayıcıda başlatılıyor…</p>
      <div class="web-ilerleme"><div class="web-ilerleme-ic" id="webYukBar"></div></div>
      <span class="web-rozet">100% Tarayıcı İçi · Dosyalarınız Cihazınızdan Çıkmaz</span>
    </div>
  `;
  const mountOverlay = () => {
    if (!overlay.isConnected && document.body) document.body.prepend(overlay);
  };
  if (document.body) mountOverlay();
  else document.addEventListener("DOMContentLoaded", mountOverlay, { once: true });

  const worker = new Worker(new URL("./pyodide_worker.js", window.location.href));
  const bekleyen = new Map();
  let seq = 0;
  let eskiRaporUrl = null;
  let eskiZipUrl = null;

  let resolveReady;
  let rejectReady;
  const ready = new Promise((res, rej) => {
    resolveReady = res;
    rejectReady = rej;
  });

  function b64ToBlob(b64, mime) {
    const bin = atob(b64);
    const arr = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) arr[i] = bin.charCodeAt(i);
    return new Blob([arr], { type: mime });
  }

  function yanitZenginlestir(data) {
    if (!data || typeof data !== "object") return data;
    if (typeof data.rapor_html_veri === "string") {
      if (eskiRaporUrl) URL.revokeObjectURL(eskiRaporUrl);
      eskiRaporUrl = URL.createObjectURL(new Blob([data.rapor_html_veri], { type: "text/html;charset=utf-8" }));
      data.rapor_html = eskiRaporUrl;
      delete data.rapor_html_veri;
    }
    if (data.zip_veri && data.zip_veri.b64) {
      if (eskiZipUrl) URL.revokeObjectURL(eskiZipUrl);
      eskiZipUrl = URL.createObjectURL(b64ToBlob(data.zip_veri.b64, "application/zip"));
      data.zip_url = eskiZipUrl;
      data.zip_ad = data.zip_veri.ad || "BoardAudit-Gerber-JLCPCB.zip";
      delete data.zip_veri;
    }
    if (data.tur === "gerber" && data.veri) {
      yanitZenginlestir(data.veri);
    }
    return data;
  }

  function indirDosyalar(liste) {
    for (const f of liste || []) {
      const blob = new Blob([f.metin || ""], { type: "text/csv;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = f.ad || "cikti.csv";
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 5000);
    }
  }

  worker.onmessage = (ev) => {
    const m = ev.data || {};
    if (m.type === "status") {
      const msgEl = document.getElementById("webYukMesaj");
      const barEl = document.getElementById("webYukBar");
      if (msgEl) msgEl.textContent = m.msg || "";
      if (barEl) barEl.style.width = `${Math.max(5, Math.min(100, m.pct || 0))}%`;
      return;
    }
    if (m.type === "ready") {
      overlay.hidden = true;
      resolveReady();
      return;
    }
    if (m.type === "init_error") {
      const msgEl = document.getElementById("webYukMesaj");
      if (msgEl) msgEl.textContent = `Başlatma hatası: ${m.error}`;
      rejectReady(new Error(m.error || "Pyodide başlatılamadı"));
      return;
    }
    if (m.type === "resp") {
      const cb = bekleyen.get(m.id);
      if (!cb) return;
      bekleyen.delete(m.id);
      if (m.ok) cb.resolve(yanitZenginlestir(m.data));
      else cb.reject(new Error(m.error || "İşlem başarısız"));
    }
  };

  worker.onerror = (err) => {
    const msg = err && err.message ? err.message : "Web Worker hatası";
    const msgEl = document.getElementById("webYukMesaj");
    if (msgEl) msgEl.textContent = `Çalışma hatası: ${msg}`;
    rejectReady(new Error(msg));
  };

  worker.postMessage({ type: "init" });

  window.BOARDAUDIT_BACKEND = {
    isWeb: true,
    ready,
    indirDosyalar,
    async call(yol, govde) {
      await ready;
      const id = ++seq;
      const method = govde === undefined ? "GET" : "POST";
      return new Promise((resolve, reject) => {
        bekleyen.set(id, { resolve, reject });
        worker.postMessage({ type: "call", id, method, yol, govde });
      });
    },
  };
})();
