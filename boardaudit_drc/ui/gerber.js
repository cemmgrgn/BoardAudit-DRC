"use strict";
// Gerber sekmesi: set denetimi, 2B üst / alt görünüm, katman katman görünüm ve WebGL 3B kart.
// Sunucu her katmanı gri maske PNG'si olarak verir (beyaz = çizim); renklendirme burada yapılır.
// uygulama.js'nin genel adları (durum, api, bildir, esc, $, $$ ...) kullanılır.

const MASKE = {
  yesil: { bos: [18, 74, 40], bakir: [38, 110, 56], yazi: [238, 238, 228] },
  siyah: { bos: [20, 21, 23], bakir: [42, 44, 48], yazi: [238, 238, 228] },
  mavi: { bos: [16, 46, 104], bakir: [34, 76, 146], yazi: [238, 238, 228] },
  kirmizi: { bos: [128, 20, 24], bakir: [170, 40, 40], yazi: [238, 238, 228] },
  mor: { bos: [56, 28, 86], bakir: [84, 48, 120], yazi: [238, 238, 228] },
  beyaz: { bos: [222, 224, 218], bakir: [238, 238, 232], yazi: [24, 24, 24] },
};
const YUZEY = { enig: [216, 178, 96], hasl: [196, 198, 204] };
const FR4 = [176, 156, 102];
const KATMAN_RENK = {
  bakir: ["#e0a55a", "#d86f4a", "#a9c25a", "#5aa7c2", "#b77ad6", "#c2b25a", "#6ac29a", "#c25a8f"],
  maske: "#9b6fd6", serigrafi: "#f2efe2", pasta: "#9aa4ad", dishat: "#f2d14e", mekanik: "#6fa8dc",
  delik: "#ffffff", bilinmeyen: "#888888",
};

const G = {
  id: null, veri: null, sekme: "ust", img: {}, comp: {}, renkli: {}, gorus: null,
  acik: new Set(), ust3b: null, yukleniyor: false, cetvel: false, olcum: null, xor: null,
};

// ------------------------------------------------------------------ veri
async function gerberKartSec(id) {
  G.id = id;
  G.veri = null;
  G.img = {}; G.comp = {}; G.renkli = {}; G.gorus = null;
  const v = await api(`/api/gerber?id=${encodeURIComponent(id)}`).catch(() => null);
  if (G.id !== id) return;
  await gerberAyarla(v);
}

async function gerberAyarla(v) {
  G.veri = v;
  durum.gerber = v;
  G.img = {}; G.comp = {}; G.renkli = {}; G.gorus = null; G.xor = null;
  if ($("#gXorTab")) $("#gXorTab").hidden = true;
  if (G.sekme === "xor") G.sekme = "ust";
  if (v) {
    const g = v.gorunum;
    G.acik = new Set(g.katmanlar.filter((k) => k.tur === "bakir" && k.yuz === "ust" || k.dosya === g.dishat_dosya).map((k) => k.png));
    if (g.delik) G.acik.add(g.delik);
    await resimleriYukle();
  }
  const zipVar = !!(v && v.zip_url);
  if ($("#gerberZipDugme")) $("#gerberZipDugme").hidden = !zipVar;
  if ($("#zipIndirMenu")) $("#zipIndirMenu").hidden = !zipVar;
  sayacCiz();
  kaynakCiz();
  dosyaTablosu();
  katmanListesi();
  if (window.ozellikleriCiz && $("#gerberOzet")) {
    if (v && v.ozellikler && G.id === SERBEST) window.ozellikleriCiz(v.ozellikler, "#gerberOzet");
    else $("#gerberOzet").innerHTML = "";
  }
  if (durum.kip === "gerber") { gerberCiz(); bulgulariCiz(); }
}

function resimYukle(ad) {
  if (!ad) return Promise.resolve(null);
  if (G.img[ad]) return Promise.resolve(G.img[ad]);
  return new Promise((ok) => {
    const im = new Image();
    im.onload = () => { G.img[ad] = im; ok(im); };
    im.onerror = () => ok(null);
    im.src = (G.veri.png_veri && G.veri.png_veri[ad]) || (G.veri.onek + ad);
  });
}

async function resimleriYukle() {
  const g = G.veri.gorunum;
  const adlar = [g.kart, g.delik, ...Object.values(g.ozel)];
  await Promise.all(adlar.map(resimYukle));
}

function sayacCiz() {
  const b = $("#gerberSayac");
  const v = G.veri;
  b.className = "";
  if (!v) { b.textContent = ""; return; }
  if (v.ozet.hata) { b.textContent = `${v.ozet.hata} hata`; b.className = "hata"; }
  else if (v.ozet.uyari) { b.textContent = `${v.ozet.uyari} uyarı`; b.className = "uyari"; }
  else { b.textContent = "tam"; b.className = "tamam"; }
}

function kaynakCiz() {
  const p = $("#gerberKaynak");
  const v = G.veri;
  const serbest = G.id === SERBEST;
  $("#gerberBulDugme").hidden = serbest;
  if ($("#gerberUretIcDugme")) $("#gerberUretIcDugme").hidden = serbest;
  if (!v) {
    p.innerHTML = serbest
      ? "Gerber dosyalarını (ya da klasörü, zip'i) bırakın; BoardAudit-DRC eksik katman, delik, DFM ve Kart Özelliklerini çıkarır."
      : "Bu kartın Gerber seti henüz yüklenmedi. <b>PCB'den Üret</b> ile doğrudan bu uygulamada Gerber + ZIP üretebilir ya da proje çıktısını okuyabilirsiniz.";
    return;
  }
  const g = v.gorunum;
  const parca = [
    `<code>${esc(v.kaynak)}</code>`,
    `${g.bakir_sayisi} bakır katman`,
    `${g.genislik.toFixed(1)} × ${g.yukseklik.toFixed(1)} mm`,
    v.pcb_katman ? `PCB ${v.pcb_katman} katmanlı` : null,
    zaman(v.zaman),
  ].filter(Boolean);
  p.innerHTML = parca.join(", ");
}

function dosyaTablosu() {
  const d = $("#dosyaTablo");
  const v = G.veri;
  if (!v) { d.innerHTML = `<p class="bos-gecmis" style="color:var(--soluk);font-size:13px">Set yüklenince her dosya ve tanınan katmanı burada listelenir.</p>`; return; }
  const satir = v.gorunum.dosyalar.map((f) => `<tr class="${f.tur === "yok" ? "yok" : ""}">
      <td>${esc(f.dosya)}</td><td class="tur-${esc(f.tur)}">${esc(f.ad)}</td><td>${esc(f.kaynak)}</td>
      <td class="sayi">${f.tur === "yok" ? "" : f.nesne}</td></tr>`).join("");
  d.innerHTML = `<table><thead><tr><th>Dosya</th><th>Katman</th><th>Nasıl tanındı</th><th style="text-align:right">Nesne</th></tr></thead><tbody>${satir}</tbody></table>`;
}

// ------------------------------------------------------------------ denetim başlatma
async function gerberDenetle(govde, dugme) {
  if (G.yukleniyor) return;
  G.yukleniyor = true;
  const eski = dugme && dugme.textContent;
  if (dugme) { dugme.disabled = true; dugme.textContent = "Okunuyor"; }
  $("#gerberKaynak").textContent = "Gerber seti okunuyor ve çiziliyor…";
  try {
    const v = await api("/api/gerber", { id: G.id, ...govde });
    if (G.id !== v.id) return;
    await gerberAyarla(v);
    bildir(`Gerber: ${v.ozet.hata} hata, ${v.ozet.uyari} uyarı`);
  } catch (e) {
    bildir(e.message, true);
    kaynakCiz();
  } finally {
    G.yukleniyor = false;
    if (dugme) { dugme.disabled = false; dugme.textContent = eski; }
  }
}

function dosyaOku(f) {
  return new Promise((ok, red) => {
    const r = new FileReader();
    r.onload = () => ok({ ad: f.name, veri: String(r.result).split(",", 2)[1] || "" });
    r.onerror = () => red(r.error);
    r.readAsDataURL(f);
  });
}

async function girdiDosyalari(items) {
  // sürükle-bırak: klasörler içindeki dosyalarla birlikte
  const out = [];
  const gez = (giris) => new Promise((ok) => {
    if (giris.isFile) giris.file((f) => { out.push(f); ok(); }, () => ok());
    else if (giris.isDirectory) {
      const okuyucu = giris.createReader();
      const hepsi = [];
      const oku = () => okuyucu.readEntries(async (parti) => {
        if (!parti.length) { await Promise.all(hepsi.map(gez)); ok(); return; }
        hepsi.push(...parti); oku();
      }, () => ok());
      oku();
    } else ok();
  });
  await Promise.all(items.map((it) => it.webkitGetAsEntry && it.webkitGetAsEntry()).filter(Boolean).map(gez));
  return out;
}

async function dosyalariGonder(dosyalar) {
  if (!dosyalar.length) return;
  const boyut = dosyalar.reduce((a, f) => a + f.size, 0);
  if (boyut > 200 * 1024 * 1024) return bildir("Dosyalar 200 MB'tan büyük; klasör seçerek yerinden okutun.", true);
  const govde = await Promise.all(dosyalar.map(dosyaOku));
  await gerberDenetle({ dosyalar: govde });
}

// ------------------------------------------------------------------ 2B bileşik görüntü
function veriAl(ad) {
  const im = G.img[ad];
  if (!im) return null;
  const c = document.createElement("canvas");
  c.width = im.width; c.height = im.height;
  const x = c.getContext("2d");
  x.drawImage(im, 0, 0);
  return x.getImageData(0, 0, c.width, c.height).data;
}

function bilesik(yuz, aynala) {
  const anahtar = `${yuz}|${$("#maskeRenk").value}|${$("#yuzeyKaplama").value}|${aynala ? 1 : 0}`;
  if (G.comp[anahtar]) return G.comp[anahtar];
  const g = G.veri.gorunum, W = g.W, H = g.H;
  const kart = veriAl(g.kart), delik = veriAl(g.delik);
  const cu = veriAl(g.ozel[`bakir_${yuz}`]), mk = veriAl(g.ozel[`maske_${yuz}`]), sk = veriAl(g.ozel[`serigrafi_${yuz}`]);
  const M = MASKE[$("#maskeRenk").value], Y = YUZEY[$("#yuzeyKaplama").value];
  const c = document.createElement("canvas");
  c.width = W; c.height = H;
  const x = c.getContext("2d");
  const out = x.createImageData(W, H);
  const o = out.data;
  for (let y = 0; y < H; y++) {
    for (let xx = 0; xx < W; xx++) {
      const i = (y * W + xx) * 4;
      const j = (y * W + (aynala ? W - 1 - xx : xx)) * 4;
      if (kart && kart[j] < 128) { o[i + 3] = 0; continue; }
      if (delik && delik[j] > 128) { o[i + 3] = 0; continue; }
      const bakir = cu && cu[j] > 128, acik = mk && mk[j] > 128, yazi = sk && sk[j] > 128;
      let r;
      if (acik) r = bakir ? Y : FR4;
      else if (yazi) r = M.yazi;
      else r = bakir ? M.bakir : M.bos;
      o[i] = r[0]; o[i + 1] = r[1]; o[i + 2] = r[2]; o[i + 3] = 255;
    }
  }
  x.putImageData(out, 0, 0);
  G.comp[anahtar] = c;
  return c;
}

function renkli(ad, renk) {
  const k = ad + renk;
  if (G.renkli[k]) return G.renkli[k];
  const im = G.img[ad];
  if (!im) return null;
  const c = document.createElement("canvas");
  c.width = im.width; c.height = im.height;
  const x = c.getContext("2d");
  x.drawImage(im, 0, 0);
  const d = x.getImageData(0, 0, c.width, c.height);
  const [r, gg, b] = [1, 3, 5].map((i) => parseInt(renk.slice(i, i + 2), 16));
  for (let i = 0; i < d.data.length; i += 4) {
    const a = d.data[i];
    d.data[i] = r; d.data[i + 1] = gg; d.data[i + 2] = b; d.data[i + 3] = a;
  }
  x.putImageData(d, 0, 0);
  G.renkli[k] = c;
  return c;
}

function katmanRengi(k, i) {
  if (k.tur === "bakir") return KATMAN_RENK.bakir[i % KATMAN_RENK.bakir.length];
  return KATMAN_RENK[k.tur] || KATMAN_RENK.bilinmeyen;
}

// yığın sırası: üst serigrafi, maske, pasta, bakırlar (üstten alta), alt pasta, maske, serigrafi, dış hat, mekanik
function yiginSirasi(k) {
  const ust = k.yuz === "ust", alt = k.yuz === "alt";
  if (k.tur === "bakir") return 10 + (ust ? 0 : alt ? 99 : k.sira);
  const yer = { serigrafi: 3, maske: 2, pasta: 1 }[k.tur];
  if (yer) return ust ? 4 - yer : 200 + yer;
  return { dishat: 300, mekanik: 310 }[k.tur] || 320;
}
function sirali(g) { return [...g.katmanlar].sort((a, b) => yiginSirasi(a) - yiginSirasi(b)); }

function katmanListesi() {
  const kutu = $("#katmanListe");
  const v = G.veri;
  if (!v) { kutu.innerHTML = ""; return; }
  const g = v.gorunum;
  let bi = 0;
  const satirlar = sirali(g).map((k) => {
    const renk = katmanRengi(k, k.tur === "bakir" ? bi++ : 0);
    k._renk = renk;
    return `<label><input type="checkbox" data-png="${esc(k.png)}" ${G.acik.has(k.png) ? "checked" : ""}>
      <i style="background:${renk}"></i><span>${esc(k.ad)}</span><small>${esc(k.dosya)}</small></label>`;
  });
  if (g.delik) satirlar.push(`<label><input type="checkbox" data-png="${esc(g.delik)}" ${G.acik.has(g.delik) ? "checked" : ""}>
      <i style="background:${KATMAN_RENK.delik}"></i><span>Delikler</span><small>Excellon</small></label>`);
  kutu.innerHTML = satirlar.join("");
  $$("input", kutu).forEach((c) => (c.onchange = async () => {
    if (c.checked) { G.acik.add(c.dataset.png); await resimYukle(c.dataset.png); } else G.acik.delete(c.dataset.png);
    ciz2b();
  }));
}

// ------------------------------------------------------------------ 2B görüntüleyici
function tuvalBoyut(cv) {
  const r = cv.getBoundingClientRect(), dpr = window.devicePixelRatio || 1;
  const w = Math.max(1, Math.round(r.width * dpr)), h = Math.max(1, Math.round(r.height * dpr));
  if (cv.width !== w || cv.height !== h) { cv.width = w; cv.height = h; }
  return { w, h, dpr };
}

function sigdir2b() {
  const g = G.veri.gorunum;
  const { w, h } = tuvalBoyut($("#g2d"));
  const pay = G.sekme === "katman" ? 250 * (window.devicePixelRatio || 1) : 0;
  const s = Math.min((w - pay) / g.W, h / g.H) * 0.94;
  G.gorus = { s, ox: pay + (w - pay - g.W * s) / 2, oy: (h - g.H * s) / 2 };
}

function ciz2b() {
  const cv = $("#g2d");
  const { w, h, dpr } = tuvalBoyut(cv);
  const x = cv.getContext("2d");
  x.setTransform(1, 0, 0, 1, 0, 0);
  x.clearRect(0, 0, w, h);
  if (!G.veri) return;
  if (!G.gorus) sigdir2b();
  const g = G.veri.gorunum, V = G.gorus;
  x.imageSmoothingEnabled = V.s < 1.5;
  x.setTransform(V.s, 0, 0, V.s, V.ox, V.oy);
  if (G.sekme === "katman") {
    x.fillStyle = "#050c08";
    x.fillRect(0, 0, g.W, g.H);
    x.globalCompositeOperation = "lighter";
    const sira = sirali(g).reverse();                 // üst katman en son (üstte) çizilsin
    for (const k of sira) {
      if (!G.acik.has(k.png)) continue;
      const c = renkli(k.png, k._renk || "#888888");
      if (c) { x.globalAlpha = 0.78; x.drawImage(c, 0, 0); }
    }
    x.globalAlpha = 1;
    x.globalCompositeOperation = "source-over";
    if (g.delik && G.acik.has(g.delik)) {
      const c = renkli(g.delik, "#000000");
      if (c) x.drawImage(c, 0, 0);
      const c2 = renkli(g.delik, "#3a3a3a");
      if (c2) { x.globalAlpha = 0.6; x.drawImage(c2, 0, 0); x.globalAlpha = 1; }
    }
  } else {
    const alt = G.sekme === "alt";
    // kart gölgesi
    x.save();
    x.shadowColor = "rgba(0,0,0,.55)"; x.shadowBlur = 18 / V.s * dpr; x.shadowOffsetY = 4 / V.s * dpr;
    x.drawImage(bilesik(alt ? "alt" : "ust", alt), 0, 0);
    x.restore();
  }
  isaretCiz(x, V);
  if (G.olcum) {
    const [a, b] = G.olcum;
    const p1 = pk(a[0], a[1]), p2 = pk(b[0], b[1]);
    const dx = b[0] - a[0], dy = b[1] - a[1], d = Math.hypot(dx, dy);
    x.save();
    x.strokeStyle = "#59d999"; x.lineWidth = 1.6 / V.s * dpr;
    x.setLineDash([6 / V.s * dpr, 4 / V.s * dpr]);
    x.beginPath(); x.moveTo(p1[0], p1[1]); x.lineTo(p2[0], p2[1]); x.stroke();
    x.setLineDash([]);
    x.fillStyle = "#59d999";
    for (const pt of [p1, p2]) { x.beginPath(); x.arc(pt[0], pt[1], 3.5 / V.s * dpr, 0, Math.PI * 2); x.fill(); }
    x.setTransform(1, 0, 0, 1, 0, 0);
    const tx = (p1[0] + p2[0]) / 2 * V.s + V.ox, ty = (p1[1] + p2[1]) / 2 * V.s + V.oy - 10 * dpr;
    x.font = `${12 * dpr}px Consolas, monospace`; x.textAlign = "center";
    const etiket = `${d.toFixed(2)} mm (Δx ${Math.abs(dx).toFixed(2)}, Δy ${Math.abs(dy).toFixed(2)})`;
    x.strokeStyle = "#0b1c12"; x.lineWidth = 3 * dpr; x.strokeText(etiket, tx, ty);
    x.fillStyle = "#e8f5ee"; x.fillText(etiket, tx, ty);
    x.restore();
  }
  x.setTransform(1, 0, 0, 1, 0, 0);
  olcekCiz(x, w, h, dpr, V, g);
  pcbBindirGuncelle();
}

function mmAl(px, py) {
  const g = G.veri.gorunum;
  const gx = G.sekme === "alt" ? g.W - px : px;
  return [g.x0 + gx / g.px_mm, g.y1 - py / g.px_mm];
}

function pcbBindirGuncelle() {
  const kutu = $("#gerberPcbBindir");
  const kay = $("#pcbBindir");
  if (!kutu || !kay) return;
  const op = +kay.value / 100;
  if (!op || !durum.veri || !durum.veri.svg || G.sekme === "3b" || !G.gorus) {
    kutu.hidden = true;
    return;
  }
  const yz = G.sekme === "alt" ? "B" : "T";
  if (kutu.dataset.yuz !== yz || kutu.dataset.kart !== durum.secili) {
    kutu.innerHTML = durum.veri.svg[yz] || "";
    kutu.dataset.yuz = yz;
    kutu.dataset.kart = durum.secili || "";
  }
  const dpr = window.devicePixelRatio || 1;
  const g = G.veri.gorunum, V = G.gorus;
  kutu.hidden = false;
  kutu.style.opacity = String(op);
  kutu.style.left = `${V.ox / dpr}px`;
  kutu.style.top = `${V.oy / dpr}px`;
  kutu.style.width = `${g.W * V.s / dpr}px`;
  kutu.style.height = `${g.H * V.s / dpr}px`;
}

function pk(xmm, ymm) {
  // mm -> görüntü pikseli (alt yüzde aynalı)
  const g = G.veri.gorunum;
  let px = (xmm - g.x0) * g.px_mm;
  if (G.sekme === "alt") px = g.W - px;
  return [px, (g.y1 - ymm) * g.px_mm];
}

function isaretCiz(x, V) {
  const v = G.veri;
  if (!v || G.sekme === "3b") return;
  const gor = new Set(gorunurBulgular().map((b) => b.k));
  const r = 7 / V.s * (window.devicePixelRatio || 1);
  v.bulgular.forEach((b, i) => {
    if (!b.konum || !b.konum.length || !gor.has(i + 1)) return;
    const secili = durum.bulguSecili === i + 1;
    x.fillStyle = getComputedStyle(document.body).getPropertyValue(`--${b.seviye}`) || "#e5533d";
    x.strokeStyle = secili ? "#e8e4d0" : "#0b1c12";
    x.lineWidth = (secili ? 3 : 1) / V.s * (window.devicePixelRatio || 1);
    for (const c of b.konum) {
      const [px, py] = pk(c[0], c[1]);
      x.beginPath(); x.arc(px, py, r, 0, Math.PI * 2); x.fill(); x.stroke();
    }
  });
}

function olcekCiz(x, w, h, dpr, V, g) {
  // 10 mm'lik ölçek çubuğu ve yön notu
  const mmPx = g.px_mm * V.s;
  const adimlar = [1, 2, 5, 10, 20, 50, 100];
  const mm = adimlar.find((a) => a * mmPx > 70 * dpr) || 100;
  const L = mm * mmPx, x0 = 16 * dpr, y0 = h - 16 * dpr;
  x.strokeStyle = "#e8e4d0"; x.lineWidth = 1.5 * dpr;
  x.beginPath(); x.moveTo(x0, y0 - 5 * dpr); x.lineTo(x0, y0); x.lineTo(x0 + L, y0); x.lineTo(x0 + L, y0 - 5 * dpr); x.stroke();
  x.fillStyle = "#e8e4d0"; x.font = `${12 * dpr}px Bahnschrift, Segoe UI, sans-serif`;
  x.fillText(`${mm} mm`, x0 + L + 6 * dpr, y0 - 1 * dpr);
}

function gerberNoktayaGit(c, hepsi) {
  if (!G.veri) return;
  if (G.sekme === "3b") sekmeSec("ust");
  const g = G.veri.gorunum;
  const { w, h } = tuvalBoyut($("#g2d"));
  const nokta = (hepsi || [c]).map((k) => pk(k[0], k[1]));
  const xs = nokta.map((p) => p[0]), ys = nokta.map((p) => p[1]);
  const gen = Math.max(g.px_mm * 12, (Math.max(...xs) - Math.min(...xs)) * 1.3, (Math.max(...ys) - Math.min(...ys)) * 1.3);
  const s = Math.min(w / gen, h / gen, 12);
  const cx = (Math.max(...xs) + Math.min(...xs)) / 2, cy = (Math.max(...ys) + Math.min(...ys)) / 2;
  G.gorus = { s, ox: w / 2 - cx * s, oy: h / 2 - cy * s };
  ciz2b();
}

function yakinlas2b(oran, mx, my) {
  const V = G.gorus;
  if (!V) return;
  const { w, h } = tuvalBoyut($("#g2d"));
  mx ??= w / 2; my ??= h / 2;
  const s = Math.min(Math.max(V.s * oran, 0.05), 40);
  const k = s / V.s;
  G.gorus = { s, ox: mx - (mx - V.ox) * k, oy: my - (my - V.oy) * k };
  ciz2b();
}

// ------------------------------------------------------------------ 3B (WebGL, kütüphanesiz)
const M4 = {
  carp(a, b) {
    const o = new Float32Array(16);
    for (let i = 0; i < 4; i++) for (let j = 0; j < 4; j++) {
      let t = 0;
      for (let k = 0; k < 4; k++) t += a[k * 4 + j] * b[i * 4 + k];
      o[i * 4 + j] = t;
    }
    return o;
  },
  perspektif(fov, en, yakin, uzak) {
    const f = 1 / Math.tan(fov / 2), n = 1 / (yakin - uzak);
    return new Float32Array([f / en, 0, 0, 0, 0, f, 0, 0, 0, 0, (uzak + yakin) * n, -1, 0, 0, 2 * uzak * yakin * n, 0]);
  },
  bak(goz, hedef, yukari) {
    const z = norm(sub(goz, hedef)), x = norm(cross(yukari, z)), y = cross(z, x);
    return new Float32Array([x[0], y[0], z[0], 0, x[1], y[1], z[1], 0, x[2], y[2], z[2], 0,
      -dot(x, goz), -dot(y, goz), -dot(z, goz), 1]);
  },
};
const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const norm = (a) => { const l = Math.hypot(...a) || 1; return [a[0] / l, a[1] / l, a[2] / l]; };

const VS = `
attribute vec3 p; attribute vec3 n; attribute vec2 uv;
uniform mat4 mvp; varying vec3 vn; varying vec2 vuv; varying vec3 vp;
void main() { vn = n; vuv = uv; vp = p; gl_Position = mvp * vec4(p, 1.0); }`;
const FS = `
precision mediump float;
varying vec3 vn; varying vec2 vuv; varying vec3 vp;
uniform sampler2D tex; uniform int dokulu; uniform vec3 renk; uniform vec3 goz;
void main() {
  vec4 c = dokulu == 1 ? texture2D(tex, vuv) : vec4(renk, 1.0);
  if (c.a < 0.5) discard;
  vec3 N = normalize(vn);
  vec3 L1 = normalize(vec3(0.35, 0.55, 0.9)), L2 = normalize(vec3(-0.6, -0.4, -0.7));
  float d = max(dot(N, L1), 0.0) * 0.75 + max(dot(N, L2), 0.0) * 0.35 + 0.28;
  vec3 V = normalize(goz - vp);
  float parlak = dokulu == 1 ? smoothstep(0.55, 0.85, (c.r + c.g) * 0.5) * 0.35 + 0.12 : 0.08;
  float s = pow(max(dot(reflect(-L1, N), V), 0.0), 28.0) * parlak;
  gl_FragColor = vec4(c.rgb * d + vec3(s), 1.0);
}`;

function gl3bKur() {
  const cv = $("#g3d");
  const gl = cv.getContext("webgl", { antialias: true, premultipliedAlpha: false });
  if (!gl) return null;
  const sh = (tur, kod) => { const s = gl.createShader(tur); gl.shaderSource(s, kod); gl.compileShader(s); return s; };
  const pr = gl.createProgram();
  gl.attachShader(pr, sh(gl.VERTEX_SHADER, VS));
  gl.attachShader(pr, sh(gl.FRAGMENT_SHADER, FS));
  gl.linkProgram(pr);
  if (!gl.getProgramParameter(pr, gl.LINK_STATUS)) { console.error(gl.getProgramInfoLog(pr)); return null; }
  return { gl, pr, loc: {
    p: gl.getAttribLocation(pr, "p"), n: gl.getAttribLocation(pr, "n"), uv: gl.getAttribLocation(pr, "uv"),
    mvp: gl.getUniformLocation(pr, "mvp"), tex: gl.getUniformLocation(pr, "tex"), dokulu: gl.getUniformLocation(pr, "dokulu"),
    renk: gl.getUniformLocation(pr, "renk"), goz: gl.getUniformLocation(pr, "goz"),
  } };
}

function sahne3b() {
  // kart: üst / alt yüz (bileşik dokulu dörtgen, dışı ve delikleri saydam), kenar duvarları, delik duvarları
  const g = G.veri.gorunum, T = 1.6;
  const x0 = g.x0, x1 = g.x0 + g.W / g.px_mm, y1 = g.y1, y0 = g.y1 - g.H / g.px_mm;
  const yuz = (z, nz) => {
    const v = [];
    const k = [[x0, y0], [x1, y0], [x1, y1], [x0, y1]];
    const uv = (x, y) => [(x - x0) / (x1 - x0), (y1 - y) / (y1 - y0)];
    for (const i of [0, 1, 2, 0, 2, 3]) v.push(k[i][0], k[i][1], z, 0, 0, nz, ...uv(k[i][0], k[i][1]));
    return new Float32Array(v);
  };
  const duvar = (halka, renkDisa) => {
    const v = [];
    for (let i = 0; i < halka.length - 1; i++) {
      const [ax, ay] = halka[i], [bx, by] = halka[i + 1];
      const dx = bx - ax, dy = by - ay, l = Math.hypot(dx, dy) || 1;
      let nx = dy / l, ny = -dx / l;
      if (!renkDisa) { nx = -nx; ny = -ny; }
      const q = [[ax, ay, -T / 2], [bx, by, -T / 2], [bx, by, T / 2], [ax, ay, T / 2]];
      for (const j of [0, 1, 2, 0, 2, 3]) v.push(...q[j], nx, ny, 0, 0, 0);
    }
    return v;
  };
  // dış hat saat yönünün tersine olsun (normal dışa baksın)
  let dis = g.dishat.slice();
  let alan = 0;
  for (let i = 0; i < dis.length - 1; i++) alan += dis[i][0] * dis[i + 1][1] - dis[i + 1][0] * dis[i][1];
  if (alan < 0) dis = dis.reverse();
  const kenar = duvar(dis, true);
  for (const k of g.kesikler || []) kenar.push(...duvar(k, false));
  const delik = [];
  for (const [x, y, d, pl] of g.delikler || []) {
    if (d < 0.15) continue;
    const n = d > 1.5 ? 20 : 10, r = d / 2;
    const halka = [];
    for (let i = 0; i <= n; i++) halka.push([x + r * Math.cos(-2 * Math.PI * i / n), y + r * Math.sin(-2 * Math.PI * i / n)]);
    (pl ? delik : kenar).push(...duvar(halka, false));
  }
  const parcaV = [];
  const kutuEkle = (x0_, y0_, x1_, y1_, z0, z1) => {
    const yuzler = [
      [[x0_, y0_, z1], [x1_, y0_, z1], [x1_, y1_, z1], [x0_, y1_, z1], [0, 0, 1]],
      [[x0_, y1_, z0], [x1_, y1_, z0], [x1_, y0_, z0], [x0_, y0_, z0], [0, 0, -1]],
      [[x0_, y0_, z0], [x1_, y0_, z0], [x1_, y0_, z1], [x0_, y0_, z1], [0, -1, 0]],
      [[x1_, y1_, z0], [x0_, y1_, z0], [x0_, y1_, z1], [x1_, y1_, z1], [0, 1, 0]],
      [[x0_, y1_, z0], [x0_, y0_, z0], [x0_, y0_, z1], [x0_, y1_, z1], [-1, 0, 0]],
      [[x1_, y0_, z0], [x1_, y1_, z0], [x1_, y1_, z1], [x1_, y0_, z1], [1, 0, 0]],
    ];
    for (const [a, b, c, d_, nm] of yuzler) {
      for (const q of [a, b, c, a, c, d_]) parcaV.push(q[0], q[1], q[2], nm[0], nm[1], nm[2], 0, 0);
    }
  };
  for (const [, px0, py0, px1, py1, ph, yz] of g.parcalar_3b || []) {
    if (yz === "B") kutuEkle(px0, py0, px1, py1, -T / 2 - ph, -T / 2);
    else kutuEkle(px0, py0, px1, py1, T / 2, T / 2 + ph);
  }
  return { ust: yuz(T / 2, 1), alt: yuz(-T / 2, -1), kenar: new Float32Array(kenar), delik: new Float32Array(delik),
           parca: new Float32Array(parcaV),
           merkez: [(x0 + x1) / 2, (y0 + y1) / 2, 0], boyut: Math.max(x1 - x0, y1 - y0) };
}

function doku(gl, kaynak) {
  const t = gl.createTexture();
  gl.bindTexture(gl.TEXTURE_2D, t);
  gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, false);
  gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, kaynak);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
  return t;
}

function ciz3b() {
  if (!G.veri) return;
  if (!G.ust3b) {
    const k = gl3bKur();
    if (!k) { $("#gerberNot").textContent = "Bu tarayıcıda WebGL açık değil; 3B görünüm çizilemiyor."; return; }
    G.ust3b = { ...k, yaw: -0.5, pitch: 0.75, uzak: null, pan: [0, 0, 0] };
  }
  const S = G.ust3b, gl = S.gl;
  const anahtar = `${G.veri.gorunum.kart}|${$("#maskeRenk").value}|${$("#yuzeyKaplama").value}`;
  if (S.anahtar !== anahtar) {
    if (S.tampon) Object.values(S.tampon).forEach((t) => gl.deleteBuffer(t.b));
    if (S.doku) Object.values(S.doku).forEach((tx) => gl.deleteTexture(tx));
    const sc = sahne3b();
    const kartDegisti = S.kartAnahtar !== G.veri.gorunum.kart;
    S.sahne = sc;
    S.tampon = {};
    for (const ad of ["ust", "alt", "kenar", "delik", "parca"]) {
      const b = gl.createBuffer();
      gl.bindBuffer(gl.ARRAY_BUFFER, b);
      gl.bufferData(gl.ARRAY_BUFFER, sc[ad], gl.STATIC_DRAW);
      S.tampon[ad] = { b, n: sc[ad].length / 8 };
    }
    S.doku = { ust: doku(gl, bilesik("ust", false)), alt: doku(gl, bilesik("alt", false)) };
    if (S.uzak == null || kartDegisti) {
      S.uzak = sc.boyut * 1.9;
      S.pan = [0, 0, 0];
    }
    S.kartAnahtar = G.veri.gorunum.kart;
    S.anahtar = anahtar;
  }
  const cv = $("#g3d");
  const { w, h } = tuvalBoyut(cv);
  gl.viewport(0, 0, w, h);
  gl.clearColor(0.031, 0.078, 0.051, 1);
  gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
  gl.enable(gl.DEPTH_TEST);
  gl.useProgram(S.pr);
  const m = S.sahne.merkez.map((v, i) => v + S.pan[i]);
  const goz = [m[0] + S.uzak * Math.cos(S.pitch) * Math.sin(S.yaw), m[1] - S.uzak * Math.cos(S.pitch) * Math.cos(S.yaw),
               m[2] + S.uzak * Math.sin(S.pitch)];
  const yukari = Math.abs(Math.cos(S.pitch)) < 1e-3 ? [Math.sin(S.yaw), -Math.cos(S.yaw), 0] : [0, 0, 1];
  const mvp = M4.carp(M4.perspektif(0.7, w / h, S.uzak * 0.05, S.uzak * 6), M4.bak(goz, m, yukari));
  gl.uniformMatrix4fv(S.loc.mvp, false, mvp);
  gl.uniform3fv(S.loc.goz, goz);
  const ciz = (ad, dokuAd, renk) => {
    const t = S.tampon[ad];
    if (!t.n) return;
    gl.bindBuffer(gl.ARRAY_BUFFER, t.b);
    gl.enableVertexAttribArray(S.loc.p); gl.vertexAttribPointer(S.loc.p, 3, gl.FLOAT, false, 32, 0);
    gl.enableVertexAttribArray(S.loc.n); gl.vertexAttribPointer(S.loc.n, 3, gl.FLOAT, false, 32, 12);
    gl.enableVertexAttribArray(S.loc.uv); gl.vertexAttribPointer(S.loc.uv, 2, gl.FLOAT, false, 32, 24);
    gl.uniform1i(S.loc.dokulu, dokuAd ? 1 : 0);
    if (dokuAd) { gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, S.doku[dokuAd]); gl.uniform1i(S.loc.tex, 0); }
    else gl.uniform3fv(S.loc.renk, renk);
    gl.drawArrays(gl.TRIANGLES, 0, t.n);
  };
  ciz("ust", "ust");
  ciz("alt", "alt");
  const mr = MASKE[$("#maskeRenk").value].bos.map((v) => v / 255);
  ciz("kenar", null, [0.55 * mr[0] + 0.3, 0.55 * mr[1] + 0.27, 0.55 * mr[2] + 0.17]);
  ciz("delik", null, YUZEY[$("#yuzeyKaplama").value].map((v) => v / 255 * 0.85));
  if ($("#gParca3b") && $("#gParca3b").checked) ciz("parca", null, [0.16, 0.17, 0.20]);
}

function olaylar3b() {
  const cv = $("#g3d");
  let s = null;
  cv.addEventListener("contextmenu", (e) => e.preventDefault());
  cv.addEventListener("pointerdown", (e) => {
    s = { x: e.clientX, y: e.clientY, kaydir: e.button === 2 || e.shiftKey };
    cv.setPointerCapture(e.pointerId);
  });
  cv.addEventListener("pointermove", (e) => {
    if (!s || !G.ust3b) return;
    const S = G.ust3b, dx = e.clientX - s.x, dy = e.clientY - s.y;
    s.x = e.clientX; s.y = e.clientY;
    if (s.kaydir) {
      const k = S.uzak / cv.clientHeight * 0.9;
      const sag = [Math.cos(S.yaw), Math.sin(S.yaw)], ileri = [-Math.sin(S.yaw), Math.cos(S.yaw)];
      S.pan[0] += (-dx * sag[0] + dy * ileri[0]) * k;
      S.pan[1] += (-dx * sag[1] + dy * ileri[1]) * k;
    } else {
      S.yaw -= dx * 0.008;
      S.pitch = Math.min(Math.PI / 2, Math.max(-Math.PI / 2, S.pitch + dy * 0.008));
    }
    ciz3b();
  });
  cv.addEventListener("pointerup", () => (s = null));
  cv.addEventListener("wheel", (e) => {
    if (!G.ust3b) return;
    e.preventDefault();
    G.ust3b.uzak *= e.deltaY < 0 ? 0.88 : 1.14;
    ciz3b();
  }, { passive: false });
}

// ------------------------------------------------------------------ sekmeler ve çizim
function sekmeSec(s) {
  G.sekme = s;
  $$("#gerberSekme button").forEach((b) => b.setAttribute("aria-selected", b.dataset.g === s ? "true" : "false"));
  G.gorus = null;
  gerberCiz();
}

function gerberCiz() {
  const v = G.veri;
  const t = $("#gerberTuval");
  const xorMod = G.sekme === "xor";
  t.classList.toggle("bos", !v && !xorMod);
  const uc = G.sekme === "3b";
  $("#g2d").hidden = uc || xorMod;
  $("#g3d").hidden = !uc;
  if ($("#xorAlani")) $("#xorAlani").hidden = !xorMod;
  $("#katmanListe").hidden = !v || G.sekme !== "katman";
  $(".gerber-ayar").style.visibility = (G.sekme === "katman" || xorMod) ? "hidden" : "visible";
  const not = $("#gerberNot");
  if (xorMod) {
    not.textContent = "XOR piksel farkı: Yeşil = yalnız B'de (eklenen), Kırmızı = yalnız A'da (silinen), Gri = ortak.";
    return;
  }
  if (!v) { not.textContent = ""; ciz2b(); return; }
  const g = v.gorunum;
  not.textContent = uc
    ? "Sürükleyerek döndür, sağ tuş ya da Shift ile kaydır, tekerlekle yakınlaştır. Kalınlık 1,6 mm varsayıldı."
    : G.sekme === "alt" ? "Alt yüz, kartı çevirmiş gibi aynalı çizilir." :
      G.sekme === "katman" ? "Katmanları açıp kapatın; renkler üst üste toplanır. Delikler siyah delinir." :
      `Üretimde göreceğiniz yüz: maske, ${$("#yuzeyKaplama").value === "enig" ? "ENIG" : "HASL"} pad'ler, serigrafi ve delikler. Çözünürlük ${g.px_mm.toFixed(1)} px/mm.`;
  if (uc) ciz3b(); else ciz2b();
}

async function xorCalistir() {
  try {
    let govde = { id: G.id };
    if (G.id === SERBEST) {
      const a = await api("/api/sec", { tur: "gerber" });
      if (!a.yol) return;
      const b = await api("/api/sec", { tur: "gerber" });
      if (!b.yol) return;
      govde = { id: G.id, yol_a: a.yol, yol_b: b.yol };
    }
    bildir("Gerber XOR karşılaştırması hesaplanıyor…");
    const r = await api("/api/gerber-xor", govde);
    G.xor = r;
    const kutu = $("#xorAlani");
    const hizaNot = r.hizalandi ? ` · <b style="color:#9ae5bc">Orijin otomatik hizalandı (Δx=${r.ofset[0]} mm, Δy=${r.ofset[1]} mm)</b>` : "";
    kutu.innerHTML = `<p style="margin:0 0 10px;font-size:12.5px;color:var(--soluk)">A (kırmızı): <code>${esc(r.kaynak_a)}</code> ↔ B (yeşil): <code>${esc(r.kaynak_b)}</code>${hizaNot}</p>
      <div class="xor-kartlar">${r.katmanlar.map((k) => `<div class="xor-kart"><header><b>${esc(k.ad)}</b><span style="color:${k.fark_yuzde > 0.1 ? "var(--uyari)" : "#67d89c"}">%${k.fark_yuzde} fark</span></header>
      <img src="${esc((r.png_veri && r.png_veri[k.png]) || (r.onek + k.png))}" alt="${esc(k.ad)}"></div>`).join("")}</div>`;
    $("#gXorTab").hidden = false;
    sekmeSec("xor");
    bildir(`XOR farkı hazır (${r.katmanlar.length} katman)`);
  } catch (e) { bildir(e.message, true); }
}

function zipIndir() {
  if (!G.veri || !G.veri.zip_url) return bildir("Önce PCB'den Gerber üretin.", true);
  if (G.veri.zip_url.startsWith("blob:")) {
    const a = document.createElement("a");
    a.href = G.veri.zip_url;
    a.download = G.veri.zip_ad || "BoardAudit-Gerber-JLCPCB.zip";
    a.click();
    return;
  }
  window.open(`${G.veri.zip_url}&k=${encodeURIComponent(window.ANAHTAR)}`, "_blank");
}

function gerberIsaret() { if (G.veri && G.sekme !== "3b" && durum.kip === "gerber") ciz2b(); }

function olaylar() {
  $$("#gerberSekme button").forEach((b) => (b.onclick = () => sekmeSec(b.dataset.g)));
  $("#maskeRenk").onchange = $("#yuzeyKaplama").onchange = () => gerberCiz();
  if ($("#gParca3b")) $("#gParca3b").onchange = () => { if (G.sekme === "3b") ciz3b(); };
  if ($("#pcbBindir")) $("#pcbBindir").oninput = () => pcbBindirGuncelle();
  if ($("#gCetvel")) $("#gCetvel").onclick = () => {
    G.cetvel = !G.cetvel;
    $("#gCetvel").setAttribute("aria-pressed", G.cetvel ? "true" : "false");
    $("#gerberTuval").classList.toggle("cetvel-aktif", G.cetvel);
    if (!G.cetvel) { G.olcum = null; ciz2b(); }
  };
  $("#gerberBulDugme").onclick = (e) => gerberDenetle({}, e.currentTarget);
  if ($("#gerberXorDugme")) $("#gerberXorDugme").onclick = xorCalistir;
  if ($("#gerberZipDugme")) $("#gerberZipDugme").onclick = zipIndir;
  if ($("#zipIndirMenu")) $("#zipIndirMenu").onclick = () => { const m = $("#aktarMenu"); if (m) m.open = false; zipIndir(); };
  $$("[data-gsec]").forEach((b) => (b.onclick = async () => {
    b.disabled = true;
    try {
      const r = await api("/api/sec", { tur: b.dataset.gsec });
      if (r.yol) await gerberDenetle({ yol: r.yol });
    } catch (e) { bildir(e.message, true); }
    finally { b.disabled = false; }
  }));
  $("#gerberDosya").onchange = async (e) => { await dosyalariGonder([...e.target.files]); e.target.value = ""; };
  const t = $("#gerberTuval");
  t.addEventListener("dragover", (e) => { e.preventDefault(); t.classList.add("uzerinde"); });
  t.addEventListener("dragleave", (e) => { if (!t.contains(e.relatedTarget)) t.classList.remove("uzerinde"); });
  t.addEventListener("drop", async (e) => {
    e.preventDefault();
    t.classList.remove("uzerinde");
    const items = [...(e.dataTransfer.items || [])].filter((i) => i.kind === "file");
    const dosyalar = items.length && items[0].webkitGetAsEntry ? await girdiDosyalari(items) : [...e.dataTransfer.files];
    await dosyalariGonder(dosyalar);
  });
  // 2B kaydır / yakınlaştır
  const cv = $("#g2d");
  let s = null;
  cv.addEventListener("wheel", (e) => {
    if (!G.veri) return;
    e.preventDefault();
    const r = cv.getBoundingClientRect(), dpr = window.devicePixelRatio || 1;
    yakinlas2b(e.deltaY < 0 ? 1.25 : 0.8, (e.clientX - r.left) * dpr, (e.clientY - r.top) * dpr);
  }, { passive: false });
  cv.addEventListener("pointerdown", (e) => {
    if (!G.gorus) return;
    if (G.cetvel || e.shiftKey) {
      const r = cv.getBoundingClientRect(), dpr = window.devicePixelRatio || 1;
      const mx = ((e.clientX - r.left) * dpr - G.gorus.ox) / G.gorus.s;
      const my = ((e.clientY - r.top) * dpr - G.gorus.oy) / G.gorus.s;
      const p0 = mmAl(mx, my);
      G.olcum = [p0, p0];
      s = { olc: true };
      cv.setPointerCapture(e.pointerId);
      ciz2b();
      return;
    }
    s = { x: e.clientX, y: e.clientY, ox: G.gorus.ox, oy: G.gorus.oy };
    cv.setPointerCapture(e.pointerId);
    t.classList.add("surukle");
  });
  cv.addEventListener("pointermove", (e) => {
    const dpr = window.devicePixelRatio || 1;
    if (!s) {
      if (G.veri && G.gorus && G.sekme !== "3b") {
        const r = cv.getBoundingClientRect();
        const mx = ((e.clientX - r.left) * dpr - G.gorus.ox) / G.gorus.s;
        const my = ((e.clientY - r.top) * dpr - G.gorus.oy) / G.gorus.s;
        const [xmm, ymm] = mmAl(mx, my);
        $("#gerberNot").textContent = `X: ${xmm.toFixed(2)} mm · Y: ${ymm.toFixed(2)} mm · Tekerlek = yakınlaştır, Shift+sürükle = mesafe ölç`;
      }
      return;
    }
    if (s.olc && G.olcum) {
      const r = cv.getBoundingClientRect();
      const mx = ((e.clientX - r.left) * dpr - G.gorus.ox) / G.gorus.s;
      const my = ((e.clientY - r.top) * dpr - G.gorus.oy) / G.gorus.s;
      G.olcum[1] = mmAl(mx, my);
      ciz2b();
      return;
    }
    G.gorus.ox = s.ox + (e.clientX - s.x) * dpr;
    G.gorus.oy = s.oy + (e.clientY - s.y) * dpr;
    ciz2b();
  });
  cv.addEventListener("pointerup", () => { s = null; t.classList.remove("surukle"); });
  cv.addEventListener("dblclick", () => { G.gorus = null; ciz2b(); });
  $("#gYakin").onclick = () => (G.sekme === "3b" ? (G.ust3b && (G.ust3b.uzak *= 0.8, ciz3b())) : yakinlas2b(1.4));
  $("#gUzak").onclick = () => (G.sekme === "3b" ? (G.ust3b && (G.ust3b.uzak *= 1.25, ciz3b())) : yakinlas2b(1 / 1.4));
  $("#gSigdir").onclick = () => {
    if (G.sekme === "3b") { if (G.ust3b) { Object.assign(G.ust3b, { yaw: -0.5, pitch: 0.75, uzak: null, pan: [0, 0, 0], anahtar: null }); ciz3b(); } }
    else { G.gorus = null; ciz2b(); }
  };
  t.addEventListener("keydown", (e) => {
    if (G.sekme === "3b" || !G.gorus) return;
    const a = 40 * (window.devicePixelRatio || 1);
    const h = { ArrowLeft: [a, 0], ArrowRight: [-a, 0], ArrowUp: [0, a], ArrowDown: [0, -a] }[e.key];
    if (h) { e.preventDefault(); G.gorus.ox += h[0]; G.gorus.oy += h[1]; ciz2b(); }
    else if (e.key === "+" || e.key === "=") yakinlas2b(1.25);
    else if (e.key === "-") yakinlas2b(0.8);
    else if (e.key === "0") { G.gorus = null; ciz2b(); }
  });
  new ResizeObserver(() => { if (durum.kip === "gerber" && G.veri) gerberCiz(); }).observe(t);
  olaylar3b();
}

Object.assign(window, { gerberKartSec, gerberAyarla, gerberCiz, gerberNoktayaGit, gerberIsaret });
olaylar();
