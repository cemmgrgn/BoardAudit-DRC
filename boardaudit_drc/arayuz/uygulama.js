"use strict";
// BoardAudit-DRC paneli. Sunucu: boardaudit_drc/uygulama.py (yalnız 127.0.0.1).

const $ = (s, k = document) => k.querySelector(s);
const $$ = (s, k = document) => [...k.querySelectorAll(s)];
const SEV = { hata: "Hata", uyari: "Uyarı", bilgi: "Bilgi" };

const durum = {
  kartlar: [], secili: null, veri: null, yuz: "T", bulguSecili: null,
  suzgec: { hata: true, uyari: true, bilgi: true }, ara: "", gorus: {}, kategori: "hepsi",
  kip: "ozet", gerber: null, cetvel: false, yonGoster: true, vurgu: "", profil: "varsayilan",
  bomFiltre: "hepsi", solKapali: false, bulguKapali: false, bulguElle: false, ekleSekme: "yukle",
  yuklenecekDosyalar: [],
};
const SERBEST = "serbest";
const aktifVeri = () => (durum.kip === "gerber" ? durum.gerber : durum.veri);

// ------------------------------------------------------------------ API
async function api(yol, govde) {
  if (window.BOARDAUDIT_BACKEND) {
    return window.BOARDAUDIT_BACKEND.call(yol, govde);
  }
  const r = await fetch(yol, {
    method: govde === undefined ? "GET" : "POST",
    headers: { "X-BoardAudit": window.ANAHTAR, "Content-Type": "application/json" },
    body: govde === undefined ? undefined : JSON.stringify(govde),
  });
  const j = await r.json().catch(() => ({ hata: `Sunucu yanıtı okunamadı (${r.status})` }));
  if (!r.ok) throw new Error(j && j.hata ? j.hata : `İstek başarısız (${r.status})`);
  return j;
}

function bildir(metin, hata = false) {
  const b = $("#bildirim");
  b.textContent = metin;
  b.classList.toggle("hata", hata);
  b.classList.add("goster");
  clearTimeout(bildir.t);
  bildir.t = setTimeout(() => b.classList.remove("goster"), hata ? 6000 : 2800);
}

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const zaman = (iso) => {
  if (!iso) return "";
  const d = new Date(iso);
  const bugun = new Date().toDateString() === d.toDateString();
  return bugun ? d.toLocaleTimeString("tr-TR", { hour: "2-digit", minute: "2-digit" })
               : d.toLocaleDateString("tr-TR", { day: "numeric", month: "short" }) + " " + d.toLocaleTimeString("tr-TR", { hour: "2-digit", minute: "2-digit" });
};

// ------------------------------------------------------------------ kart listesi
async function kartlariYukle(secilecek) {
  durum.kartlar = await api("/api/kartlar");
  const ul = $("#kartListe");
  ul.innerHTML = durum.kartlar.map((k) => {
    const s = k.son ? k.son.ozet : null;
    const alt = !k.mevcut ? `<span class="kayip">Proje dosyası bulunamadı</span>`
      : s ? `<span class="sayac hata">${s.hata}</span><span class="sayac uyari">${s.uyari}</span><span>${zaman(k.son.zaman)}</span>`
          : `<span>Henüz denetlenmedi</span>`;
    return `<li><button data-id="${esc(k.id)}" title="${esc(k.yol)}"><span class="ad">${esc(k.ad)}</span><span class="alt">${alt}</span></button></li>`;
  }).join("");
  $$("button", ul).forEach((b) => (b.onclick = () => kartSec(b.dataset.id)));
  const hedef = secilecek || durum.secili || "ANA";
  if (hedef === SERBEST) return kartSec(SERBEST);
  if (hedef === "ANA") return anaSayfaGoster();
  if (!durum.kartlar.length) return anaSayfaGoster();
  if (hedef && durum.kartlar.some((k) => k.id === hedef)) return kartSec(hedef);
  if (durum.secili && durum.kartlar.some((k) => k.id === durum.secili)) return kartSec(durum.secili);
  return anaSayfaGoster();
}

function panelDurumUygula() {
  const y = $("#yerlesim");
  if (!y) return;
  const genisMod = $("#anaSayfa") && !$("#anaSayfa").hidden || durum.kip === "ayarlar";
  const bulguGizli = genisMod || durum.bulguKapali;
  y.classList.toggle("sol-kapali", durum.solKapali);
  y.classList.toggle("bulgu-kapali", bulguGizli);
  const bBtn = $("#bulguPanelDugme");
  if (bBtn) {
    bBtn.setAttribute("aria-pressed", bulguGizli ? "false" : "true");
    bBtn.disabled = genisMod;
  }
}

function anaSayfaGoster() {
  durum.secili = null;
  durum.veri = null;
  $$("#kartListe button").forEach((b) => b.setAttribute("aria-current", "false"));
  $("#serbestGerberDugme").setAttribute("aria-pressed", "false");
  $("#kartAlani").hidden = true;
  $("#anaSayfa").hidden = false;
  const bol = $("#anaKartlarBolum");
  const iz = $("#anaKartIzgara");
  if (durum.kartlar.length) {
    bol.hidden = false;
    iz.innerHTML = durum.kartlar.map((k) => {
      const son = k.son ? `${k.son.ozet.hata} hata · ${k.son.ozet.uyari} uyarı · ${zaman(k.son.zaman)}` : "Henüz denetlenmedi";
      const cls = !k.son ? "bekliyor" : k.son.ozet.hata > 0 ? "hata" : k.son.ozet.uyari > 0 ? "uyari" : "hazir";
      return `<button type="button" class="ana-kart-oge durum-${cls}" data-ak="${esc(k.id)}">
        <b>${esc(k.ad)}</b>
        <span>${esc(son)}</span>
      </button>`;
    }).join("");
    $$("button[data-ak]", iz).forEach((b) => (b.onclick = () => kartSec(b.dataset.ak)));
  } else {
    bol.hidden = true;
  }
  panelDurumUygula();
  bulgulariCiz();
}

async function genelAyarlarAc() {
  if (durum.secili && durum.secili !== SERBEST) {
    kipSec("ayarlar");
    return;
  }
  durum.secili = null;
  $("#anaSayfa").hidden = true;
  $("#kartAlani").hidden = false;
  $("#kartBaslik").hidden = false;
  $("#kartAd").textContent = "Kurallar & Ayarlar";
  $("#kartMeta").textContent = "Tüm projeler için geçerli üretim, DRC, DFM, RF, gerilim ve Gerber parametrelerini buradan yönetebilirsiniz.";
  $("#kartEylem").hidden = true;
  $("#skorSerit").hidden = true;
  $("#notlar").hidden = true;
  $("#kipSec").hidden = true;
  durum.kip = "ayarlar";
  kipGoster();
  if (window.ayarlarYukle) await window.ayarlarYukle("genel");
}

async function kartSec(id, kipKoru = false) {
  const oncekiKip = durum.kip;
  durum.secili = id;
  durum.bulguSecili = null;
  durum.vurgu = "";
  if ($("#vurgulaGirdi")) $("#vurgulaGirdi").value = "";
  $$("#kartListe button").forEach((b) => b.setAttribute("aria-current", b.dataset.id === id ? "true" : "false"));
  $("#serbestGerberDugme").setAttribute("aria-pressed", id === SERBEST ? "true" : "false");
  $("#anaSayfa").hidden = true;
  $("#kartAlani").hidden = false;
  $("#kartBaslik").hidden = false;
  $("#kipSec").hidden = false;
  const serbest = id === SERBEST;
  $("#kartEylem").hidden = serbest;
  $$('#kipSec button').forEach((b) => { b.hidden = serbest && b.dataset.kip !== "gerber" && b.dataset.kip !== "ayarlar"; });
  if (serbest) {
    $("#kartAd").textContent = "Serbest Gerber Denetimi";
    $("#kartMeta").textContent = "Bir projeye bağlı olmadan Gerber setini doğrulayın, 3B inceleyin ve Kart Özelliklerini görün.";
    $("#skorSerit").hidden = true;
    $("#notlar").hidden = true;
    durum.veri = null;
    durum.kip = "gerber";
    kipGoster();
    await window.gerberKartSec(id);
    return;
  }
  const k = durum.kartlar.find((x) => x.id === id);
  if (!k) return anaSayfaGoster();
  $("#kartAd").textContent = k.ad;
  $("#denetleDugme").disabled = !k.mevcut;
  $("#gerberUretDugme").disabled = !k.mevcut;
  const [v] = await Promise.all([api(`/api/son?id=${encodeURIComponent(id)}`), window.gerberKartSec(id)]);
  durum.veri = v;
  if (durum.secili !== id) return;
  if (v && v.profil && $("#profilSec")) {
    durum.profil = v.profil;
    $("#profilSec").value = v.profil;
  }
  if (!kipKoru && ((durum.kip === "gerber" && !durum.gerber) || durum.kip === "ayarlar")) durum.kip = "ozet";
  else if (kipKoru) durum.kip = oncekiKip;
  kipGoster();
  kartiCiz(k);
  gecmisCiz(id);
}

function kipGoster() {
  $$("#kipSec button").forEach((b) => b.setAttribute("aria-selected", b.dataset.kip === durum.kip ? "true" : "false"));
  $("#ozetAlani").hidden = durum.kip !== "ozet";
  $("#pcbAlani").hidden = durum.kip !== "pcb";
  $("#gerberAlani").hidden = durum.kip !== "gerber";
  $("#bomAlani").hidden = durum.kip !== "bom";
  $("#ayarlarAlani").hidden = durum.kip !== "ayarlar";
  $("#gecmisAlani").hidden = durum.kip !== "gecmis";
  const sk = $("#skorSerit");
  if (sk) sk.hidden = (durum.kip !== "ozet") || !(durum.veri && durum.veri.ozellikler);
  if (!durum.bulguElle) {
    durum.bulguKapali = (durum.kip === "ozet" || durum.kip === "bom" || durum.kip === "ayarlar");
  }
  panelDurumUygula();
  kategoriKur();
}

const KATEGORI = {
  pcb: [["hepsi", "Hepsi"], ["tasarim", "Tasarım"], ["uretim", "Üretim"], ["erc", "ERC"]],
  gerber: [["hepsi", "Hepsi"], ["set", "Set"], ["dfm", "DFM"]],
};
function kategoriAl(b) {
  const o = b.kod.split("-")[0];
  if (o === "DRC" || o === "DFA" || o === "BOM") return "uretim";
  if (o === "ERC") return "erc";
  if (o === "GERBER") return "set";
  if (o === "DFM") return "dfm";
  return "tasarim";
}
function kategoriKur() {
  const mod = durum.kip === "gerber" ? "gerber" : "pcb";
  const liste = KATEGORI[mod];
  if (!liste.some(([k]) => k === durum.kategori)) durum.kategori = "hepsi";
  const kutu = $("#kategori");
  kutu.innerHTML = liste.map(([k, ad]) =>
    `<button role="tab" data-k="${k}" aria-selected="${durum.kategori === k}">${ad} <b></b></button>`).join("");
  $$("button", kutu).forEach((b) => (b.onclick = () => { durum.kategori = b.dataset.k; bulgulariCiz(); }));
}
function kipSec(k) {
  if (durum.kip === k) return;
  durum.kip = k;
  durum.bulguSecili = null;
  kipGoster();
  if (k === "gerber") window.gerberCiz();
  else if (k === "pcb") tuvalCiz();
  else if (k === "bom") bomCiz();
  else if (k === "ayarlar" && window.ayarlarYukle) window.ayarlarYukle();
  bulgulariCiz();
}
window.kipSec = kipSec;

function kartiCiz(k) {
  const v = durum.veri;
  const meta = $("#kartMeta");
  const skor = $("#skorSerit");
  if (!v) {
    meta.textContent = k.mevcut ? "Bu kart henüz denetlenmedi — başlamak için Denetle'ye tıklayın." : `Proje dosyası bulunamadı: ${k.yol}`;
    skor.hidden = true;
    $("#ozellikIcerik").innerHTML = `<div class="oz-kart"><p class="bos-gecmis">${k.mevcut ? "Denetimi başlatınca JLCDFM Kart Özellikleri, katman yığını, matkap tablosu ve maliyet analizi burada görünür." : "Proje dosyası taşınmış; kartı çıkarıp yeniden ekleyin."}</p></div>`;
    $("#tuval").innerHTML = `<div class="bos" style="margin-top:16vh"><p>Önce kartı denetleyin.</p></div>`;
    $("#bomTablo").innerHTML = "";
    $("#bomSayac").textContent = "";
    $("#notlar").hidden = true;
    return bulgulariCiz();
  }
  const kk = v.kart;
  meta.textContent = [
    `${kk.parca} parça`, `${kk.net} net`,
    kk.pcb ? `${kk.en} × ${kk.boy} mm` : "PCB yok",
    kk.pcb ? `${kk.katman.length} katman` : null,
    `son denetim ${zaman(v.zaman)}`,
  ].filter(Boolean).join(" · ");
  $("#raporLink").href = v.rapor_html;
  $("#bomSayac").textContent = v.bom ? `${v.bom.length}` : "";
  const n = $("#notlar");
  n.hidden = !v.notlar.length;
  n.innerHTML = v.notlar.map((x) => `<p>${esc(x)}</p>`).join("");

  // Net / Parça Cross-Probing listesi
  const dl = $("#vurgulaListe");
  if (dl) {
    const oge = [...(v.netler || []).map((x) => `net:${x}`), ...(v.parcalar || []).map((x) => `ref:${x}`)];
    dl.innerHTML = oge.slice(0, 600).map((x) => `<option value="${esc(x)}">`).join("");
  }

  skorSeritCiz(v.ozellikler);
  ozellikleriCiz(v.ozellikler, "#ozellikIcerik");
  bomCiz();
  yoksayTabloCiz(v.yoksayilan || []);
  if (durum.kip === "pcb") tuvalCiz();
  bulgulariCiz();
}

// ------------------------------------------------------------------ JLCDFM Skor Şeridi & Kart Özellikleri
function skorSeritCiz(oz) {
  const s = $("#skorSerit");
  if (!oz) { s.hidden = true; return; }
  s.hidden = (durum.kip !== "ozet");
  const h = oz.hazirlik, g = oz.geometri, bk = oz.bakir, dl = oz.delik;
  const malUyari = (oz.maliyet || []).filter((m) => m.seviye !== "bilgi").length;
  s.innerHTML = `
    <div class="skor-kart tiklanabilir durum-${esc(h.durum)}" data-skor="hazirlik" title="Hata ve uyarıları süz"><small>Üretime Hazırlık</small><b>${esc(h.etiket)}</b><span>Puan: ${h.puan}/100 · ${h.hata} hata, ${h.uyari} uyarı</span></div>
    <div class="skor-kart tiklanabilir" data-skor="pcb" title="2B PCB görünümünü aç"><small>Boyut &amp; Alan</small><b>${g.en_mm} × ${g.boy_mm} mm</b><span>${g.alan_cm2} cm² · ${g.en_in}″ × ${g.boy_in}″</span></div>
    <div class="skor-kart tiklanabilir" data-skor="ozet" title="Katman yığını ve özellikleri gör"><small>Katman &amp; Kalınlık</small><b>${g.katman_sayisi} Katman</b><span>${g.kalinlik_mm} mm · ${esc(g.sekil)}</span></div>
    <div class="skor-kart tiklanabilir" data-skor="ozet" title="Bakır ve delik dağılımını gör"><small>Min İz / Min Via</small><b>${bk.min_iz_mm ? `${bk.min_iz_mm} mm` : "—"} / ${dl.min_via_delik ? `Ø${dl.min_via_delik}` : (dl.min_pth_delik ? `Ø${dl.min_pth_delik}` : "—")}</b><span>${bk.min_iz_mil ? `${bk.min_iz_mil} mil` : ""} ${dl.min_via_cap ? `· çap ${dl.min_via_cap} mm` : ""}</span></div>
    <div class="skor-kart tiklanabilir durum-${malUyari ? "uyari" : "hazir"}" data-skor="maliyet" title="Maliyet tetikleyicilerine git"><small>JLCPCB Maliyet Sınıfı</small><b>${malUyari ? `${malUyari} Ek Ücret Uyarısı` : "Standart"}</b><span>${(oz.maliyet || []).length ? `${oz.maliyet.length} maliyet notu` : "Ek ücret tetikleyicisi yok"}</span></div>`;
  $$(".skor-kart", s).forEach((el) => (el.onclick = () => {
    const a = el.dataset.skor;
    if (a === "hazirlik") {
      durum.suzgec = { hata: true, uyari: true, bilgi: false };
      durum.kategori = "hepsi";
      durum.bulguKapali = false; durum.bulguElle = true; panelDurumUygula();
      bulgulariCiz();
      bildir("Bulgular paneli açıldı: yalnızca Hata ve Uyarılar gösteriliyor");
    } else if (a === "pcb") {
      kipSec("pcb");
    } else if (a === "ozet" || a === "maliyet") {
      kipSec("ozet");
      const m = $("#ozellikIcerik .maliyet-liste");
      if (a === "maliyet" && m) m.scrollIntoView({ behavior: "smooth", block: "center" });
    }
  }));
}

function panelSvgCiz(pn, g) {
  if (!pn) return "";
  const a = pn.donduruldu ? g.boy_mm : g.en_mm;
  const b = pn.donduruldu ? g.en_mm : g.boy_mm;
  const r = pn.ray_mm || 0, ara = pn.ara_mm || 2;
  const rects = [];
  if (r > 0) {
    rects.push(`<rect x="0" y="0" width="${r}" height="${pn.panel_boy}" fill="#1b3a29" opacity="0.7"/>`);
    rects.push(`<rect x="${pn.panel_en - r}" y="0" width="${r}" height="${pn.panel_boy}" fill="#1b3a29" opacity="0.7"/>`);
  }
  for (let ix = 0; ix < pn.nx; ix++) {
    for (let iy = 0; iy < pn.ny; iy++) {
      const x = r + ix * (a + ara), y = iy * (b + ara);
      rects.push(`<rect x="${x.toFixed(2)}" y="${y.toFixed(2)}" width="${a.toFixed(2)}" height="${b.toFixed(2)}" fill="#256a43" stroke="#7de3ac" stroke-width="0.9" rx="1"/>`);
    }
  }
  return `<div class="panel-kutu">
    <svg class="panel-svg" viewBox="-2 -2 104 104" aria-label="100x100 mm panel yerleşimi">
      <rect x="0" y="0" width="100" height="100" fill="none" stroke="#3b6b51" stroke-dasharray="3 2" stroke-width="1"/>
      ${rects.join("")}
    </svg>
    <div class="panel-aciklama"><b>${pn.nx} × ${pn.ny} = ${pn.adet} kart / 100×100 panel</b>
      Panel: ${pn.panel_en} × ${pn.panel_boy} mm · Verim: %${pn.verim_yuzde}${r > 0 ? ` · ${r} mm V-cut ray` : ""}${pn.donduruldu ? " · 90° döndürüldü" : ""}
    </div>
  </div>`;
}

function ozetMarkdown(oz, kartAd) {
  const g = oz.geometri, bk = oz.bakir, dl = oz.delik, pr = oz.parca, pn = oz.panel_100, h = oz.hazirlik;
  const satir = [
    `## ${kartAd || "Kart"} — BoardAudit-DRC Özeti`,
    `- **Hazırlık:** ${h.etiket} (${h.puan}/100 · ${h.hata} hata, ${h.uyari} uyarı)`,
    `- **Boyut:** ${g.en_mm} × ${g.boy_mm} mm (${g.alan_cm2} cm²), ${g.katman_sayisi} katman, ${g.kalinlik_mm} mm (${g.sekil})`,
    `- **Min İz / Açıklık:** ${bk.min_iz_mm != null ? `${bk.min_iz_mm} mm (${bk.min_iz_mil} mil)` : "—"} / ${bk.min_aciklik_mm != null ? `${bk.min_aciklik_mm} mm` : "sorun yok"}`,
    `- **Delik / Via:** ${dl.toplam} toplam (${dl.via} via, ${dl.pth} PTH, ${dl.npth} NPTH), min via ${dl.min_via_delik ? `${dl.min_via_cap || "?"}/${dl.min_via_delik} mm` : "—"}, aspect ${dl.en_boy_orani ? `${dl.en_boy_orani}:1` : "—"}`,
  ];
  if (pr) satir.push(`- **PCBA:** ${pr.toplam} parça (${pr.yuz_tipi}: ${pr.ust} Üst / ${pr.alt} Alt, ${pr.smd} SMD, ${pr.tht} THT), ${pr.bom_satir} BOM satırı`);
  if (pn) satir.push(`- **100×100 Panel:** ${pn.nx}×${pn.ny} = ${pn.adet} kart (${pn.panel_en}×${pn.panel_boy} mm, %${pn.verim_yuzde})`);
  if ((oz.maliyet || []).length) {
    satir.push(`- **Maliyet Notları:** ${oz.maliyet.map((m) => m.baslik).join("; ")}`);
  }
  return satir.join("\n");
}

function ozellikleriCiz(oz, hedefSecici) {
  const kutu = $(hedefSecici);
  if (!kutu) return;
  if (!oz) { kutu.innerHTML = `<div class="oz-kart"><p class="bos-gecmis">Özellik verisi yok — kartı yeniden denetleyin.</p></div>`; return; }
  const g = oz.geometri, bk = oz.bakir, dl = oz.delik, pr = oz.parca, pn = oz.panel_100;

  const yiginHtml = (oz.yigin || []).length ? `<div class="oz-kart"><h3>Katman Yığını (Stackup) <span>${g.kalinlik_mm} mm</span></h3><div class="yigin-kutu">${
    oz.yigin.map((y, i) => `
      <div class="yigin-satir"><span>${esc(y.ad)}</span><div class="yigin-bar ${y.tur === "duzlem" ? "duzlem" : "bakir"}">${y.bakir_oz} oz (${y.bakir_mm} mm) · ${esc(y.tur)}</div><span></span></div>
      ${y.dielektrik_mm > 0 && i < oz.yigin.length - 1 ? `<div class="yigin-satir"><span style="color:var(--soluk)">Dielektrik</span><div class="yigin-bar diel">${y.dielektrik_mm} mm · εr ${y.er}</div><span></span></div>` : ""}
    `).join("")}</div></div>` : "";

  const maliyetHtml = `<div class="oz-kart"><h3>JLCPCB Maliyet &amp; Proses Tetikleyicileri</h3>${
    (oz.maliyet || []).length
      ? `<ul class="maliyet-liste">${oz.maliyet.map((m) => `<li class="maliyet-oge ${esc(m.seviye)}"><b>${esc(m.baslik)}</b><span>${esc(m.detay)}</span></li>`).join("")}</ul>`
      : `<p class="bos-gecmis" style="color:#67d89c">Standart proses sınırları içinde — ek ücret tetikleyicisi görünmüyor.</p>`
  }</div>`;

  const dagilimHtml = (dl.dagilim || []).length ? `<div class="oz-kart"><h3>Matkap Çap Dağılımı (${dl.takim_sayisi} takım)</h3>
    <table class="mini-tablo"><thead><tr><th>Çap (mm)</th><th class="sag">Via</th><th class="sag">PTH</th><th class="sag">NPTH</th><th class="sag">Toplam</th><th>Not</th></tr></thead>
    <tbody>${dl.dagilim.map((d) => `<tr><td>Ø${d.cap_mm.toFixed(2)}</td><td class="sag">${d.via || "—"}</td><td class="sag">${d.pth || "—"}</td><td class="sag">${d.npth || "—"}</td><td class="sag">${d.toplam}</td><td>${d.ek_ucret ? `<span class="rozet-k ext">Ek ücret</span>` : ""}</td></tr>`).join("")}</tbody></table></div>` : "";

  const yogHtml = (bk.yogunluk || []).length
    ? bk.yogunluk.map((y) => `<dt>${esc(y.katman)} bakır yoğunluğu</dt><dd>%${y.yuzde}</dd>`).join("") : "";

  const minIzMetin = bk.min_iz_mm != null
    ? (bk.min_iz_konum ? `<button class="konum-bag" data-kgit='${esc(JSON.stringify(bk.min_iz_konum))}'>${bk.min_iz_mm} mm (${bk.min_iz_mil} mil)</button>` : `${bk.min_iz_mm} mm (${bk.min_iz_mil} mil)`)
    : "—";
  const minAcikMetin = bk.min_aciklik_mm != null
    ? (bk.min_aciklik_konum ? `<button class="konum-bag" data-kgit='${esc(JSON.stringify(bk.min_aciklik_konum))}'>${bk.min_aciklik_mm} mm (${bk.min_aciklik_mil} mil)</button>` : `${bk.min_aciklik_mm} mm`)
    : "Sorun yok";

  const parcaKart = pr ? `<div class="oz-kart"><h3>Bileşen &amp; Dizgi (PCBA)</h3><dl class="oz-dl">
    <dt>Toplam / Dizilecek</dt><dd>${pr.toplam} (${pr.dnp} DNP/Mek.)</dd>
    <dt>Dizgi yüzü</dt><dd>${esc(pr.yuz_tipi)} (${pr.ust} Üst / ${pr.alt} Alt)</dd>
    <dt>SMD / THT</dt><dd>${pr.smd} SMD · ${pr.tht} THT</dd>
    <dt>BGA / QFN / İnce adım</dt><dd>${pr.bga} BGA · ${pr.qfn} QFN · ${pr.ince_adim} ≤0,5 mm</dd>
    <dt>En küçük kılıf / adım</dt><dd>${esc(pr.min_kilif || "—")} · ${pr.min_adim_mm ? `${pr.min_adim_mm} mm` : "—"}</dd>
    <dt>Lehim noktası / BOM satırı</dt><dd>${pr.lehim_noktasi} pad · ${pr.bom_satir} satır</dd>
    <dt>LCSC (Basic / Ext / Yok)</dt><dd>${pr.lcsc_basic} / ${pr.lcsc_extended} / ${pr.lcsc_kodsuz}</dd>
  </dl></div>` : "";

  const panelSatir = pn
    ? `<dt>100×100 mm panel</dt><dd>${pn.nx}×${pn.ny} = ${pn.adet} kart (${pn.panel_en}×${pn.panel_boy} mm, %${pn.verim_yuzde})</dd>`
    : `<dt>100×100 mm panel</dt><dd>100 mm sınırı üstünde</dd>`;

  kutu.innerHTML = `
    <div class="oz-baslik-bar">
      <h2>JLCDFM Temel Üretim Parametreleri</h2>
      <button type="button" class="ikincil oz-kopyala-btn" title="Kart özelliklerini Markdown özet olarak panoya kopyala">Özeti Kopyala</button>
    </div>
    <div class="oz-izgara">
      <div class="oz-kart"><h3>Kart Geometrisi</h3><dl class="oz-dl">
        <dt>Boyut (mm / inç)</dt><dd>${g.en_mm} × ${g.boy_mm} mm (${g.en_in}″ × ${g.boy_in}″)</dd>
        <dt>Alan</dt><dd>${g.alan_cm2} cm²</dd>
        <dt>Katman / Kalınlık</dt><dd>${g.katman_sayisi} katman · ${g.kalinlik_mm} mm</dd>
        <dt>Şekil / İç kesik</dt><dd>${esc(g.sekil)} (${g.kesik_sayisi} kesik)</dd>
        ${panelSatir}
      </dl>${panelSvgCiz(pn, g)}</div>
      <div class="oz-kart"><h3>Bakır &amp; Açıklık</h3><dl class="oz-dl">
        <dt>En ince iz</dt><dd>${minIzMetin}</dd>
        <dt>En dar açıklık</dt><dd>${minAcikMetin}</dd>
        <dt>En yakın kenar</dt><dd>${bk.min_kenar_mm != null ? `${bk.min_kenar_mm} mm` : "≥ sınır"}</dd>
        ${yogHtml}
      </dl></div>
      <div class="oz-kart"><h3>Delik &amp; Via</h3><dl class="oz-dl">
        <dt>Toplam (Via / PTH / NPTH)</dt><dd>${dl.toplam} (${dl.via} / ${dl.pth} / ${dl.npth})</dd>
        <dt>Delik yoğunluğu</dt><dd>${dl.yogunluk_cm2} / cm²</dd>
        <dt>En küçük via (çap / delik)</dt><dd>${dl.min_via_delik ? `${dl.min_via_cap || "?"} / ${dl.min_via_delik} mm` : "—"}</dd>
        <dt>En küçük PTH / Halka</dt><dd>${dl.min_pth_delik ? `Ø${dl.min_pth_delik} mm` : "—"} · ${dl.min_halka_mm != null ? `${dl.min_halka_mm} mm` : "—"}</dd>
        <dt>En-boy oranı (Aspect)</dt><dd>${dl.en_boy_orani ? `${dl.en_boy_orani}:1` : "—"}</dd>
      </dl></div>
      ${parcaKart}
    </div>
    ${maliyetHtml}
    ${yiginHtml}
    ${dagilimHtml}`;

  const kopBtn = $(".oz-kopyala-btn", kutu);
  if (kopBtn) {
    kopBtn.onclick = async () => {
      const md = ozetMarkdown(oz, durum.veri ? durum.veri.ad : "Gerber");
      try { await navigator.clipboard.writeText(md); bildir("Kart özellikleri Markdown özeti panoya kopyalandı."); }
      catch { bildir("Panoya kopyalanamadı.", true); }
    };
  }
  $$("button.konum-bag", kutu).forEach((btn) => (btn.onclick = () => {
    const c = JSON.parse(btn.dataset.kgit);
    kipSec("pcb");
    const y = yuzKodu(c[2]);
    if (y && y !== durum.yuz) yuzSec(y);
    setTimeout(() => {
      const s = $("#tuval svg");
      if (!s || !durum.veri) return;
      const kk = durum.veri.kart;
      if (kk && Array.isArray(kk.kutu) && kk.kutu.length === 4) {
        const [x0, y0, , y1] = kk.kutu;
        const pad = 2.0;
        const sx = c[0] - x0 + pad;
        const sy = kk.y_yukari ? (y1 + pad - c[1]) : (c[1] - y0 + pad);
        if (Number.isFinite(sx) && Number.isFinite(sy)) {
          noktayaGit(sx, sy);
          return;
        }
      }
      sigdir();
    }, 30);
  }));
}
window.ozellikleriCiz = ozellikleriCiz;

// ------------------------------------------------------------------ BOM & Dizgi sekmesi
function parcaGit(ref) {
  durum.vurgu = `ref:${ref}`;
  $("#vurgulaGirdi").value = durum.vurgu;
  kipSec("pcb");
  setTimeout(() => {
    const s = $("#tuval svg");
    if (!s) return;
    vurguUygula();
    let hedefler = $$(`[data-ref="${CSS.escape(ref)}"]`, s);
    if (!hedefler.length) {
      yuzSec(durum.yuz === "T" ? "B" : "T");
      setTimeout(() => {
        const s2 = $("#tuval svg");
        if (!s2) return;
        vurguUygula();
        const h2 = $$(`[data-ref="${CSS.escape(ref)}"]`, s2);
        if (h2.length) {
          const bb = h2[0].getBBox();
          noktayaGit(bb.x + bb.width / 2, bb.y + bb.height / 2);
        }
      }, 30);
      return;
    }
    try {
      const bb = hedefler[0].getBBox();
      noktayaGit(bb.x + bb.width / 2, bb.y + bb.height / 2);
    } catch {}
  }, 30);
}

function bomCiz() {
  const kutu = $("#bomTablo");
  const v = durum.veri;
  if (!kutu) return;
  if (!v || !v.bom) { kutu.innerHTML = `<p class="bos-gecmis">BOM verisi için kartı denetleyin.</p>`; return; }
  const q = ($("#bomAra")?.value || "").trim().toLocaleLowerCase("tr");
  const bf = durum.bomFiltre || "hepsi";
  const satirlar = v.bom.filter((r) => {
    if (bf === "basic" && r.basic !== true) return false;
    if (bf === "ext" && r.basic !== false) return false;
    if (bf === "yok" && r.lcsc) return false;
    return !q || [r.deger, r.refler, r.kilif, r.lcsc].join(" ").toLocaleLowerCase("tr").includes(q);
  });
  kutu.innerHTML = `<table class="mini-tablo"><thead><tr><th>Değer</th><th>Designator <span style="font-weight:400;color:var(--soluk)">(tıkla → 2B PCB)</span></th><th class="sag">Adet</th><th>Kılıf</th><th>LCSC</th><th>Durum</th></tr></thead><tbody>${
    satirlar.map((r) => {
      const rozet = !r.lcsc ? `<span class="rozet-k yok">Kod yok</span>`
        : r.basic === true ? `<span class="rozet-k basic">Basic${r.stok === 0 ? " · Stok 0" : ""}</span>`
        : r.basic === false ? `<span class="rozet-k ext">Extended${r.stok === 0 ? " · Stok 0" : ""}</span>`
        : `<span style="color:var(--soluk)">Önbellekte yok</span>`;
      const refler = (r.refler || "").split(",").map((x) => x.trim()).filter(Boolean);
      const refHtml = `<div class="ref-list">${refler.slice(0, 12).map((rf) =>
        `<button type="button" class="ref-cip" data-refgit="${esc(rf)}" title="2B PCB'de ${esc(rf)} parçasını bul">${esc(rf)}</button>`
      ).join("")}${refler.length > 12 ? `<span style="color:var(--soluk);font-size:11px">+${refler.length - 12}</span>` : ""}</div>`;
      const lcscHtml = r.lcsc
        ? `<a class="lcsc-bag" href="https://www.lcsc.com/product-detail/${encodeURIComponent(r.lcsc)}.html" target="_blank" rel="noopener" title="LCSC ürün sayfasını aç">${esc(r.lcsc)} ↗</a>`
        : "—";
      return `<tr><td>${esc(r.deger)}</td><td>${refHtml}</td><td class="sag">${r.adet}</td><td>${esc(r.kilif)}</td><td>${lcscHtml}</td><td>${rozet}</td></tr>`;
    }).join("") || `<tr><td colspan="6" style="color:var(--soluk)">Eşleşen BOM satırı yok.</td></tr>`
  }</tbody></table>`;
  $$("button.ref-cip", kutu).forEach((btn) => (btn.onclick = () => parcaGit(btn.dataset.refgit)));
}

function yoksayTabloCiz(liste) {
  const kutu = $("#yoksayTablo");
  if (!kutu) return;
  if (!liste.length) { kutu.innerHTML = `<p class="bos-gecmis">Bu kartta bastırılmış bulgu yok.</p>`; return; }
  kutu.innerHTML = `<table class="mini-tablo"><thead><tr><th>Kod</th><th>Başlık</th><th>Gerekçe</th></tr></thead><tbody>${
    liste.map((b) => `<tr><td>${esc(b.kod)}</td><td>${esc(b.baslik)}</td><td>${esc(b.neden || "")}</td></tr>`).join("")
  }</tbody></table>`;
}

// ------------------------------------------------------------------ 2B PCB görünümü & Cross-Probing
function vurguUygula() {
  const t = $("#tuval"), s = $("svg", t);
  if (!s) return;
  const q = (durum.vurgu || "").trim();
  $("#vurgulaTemizle").hidden = !q;
  $$(".vurgu-hedef", s).forEach((e) => e.classList.remove("vurgu-hedef"));
  if (!q) { t.classList.remove("vurgu-aktif"); return; }
  let tip = null, val = q;
  if (q.startsWith("net:")) { tip = "net"; val = q.slice(4); }
  else if (q.startsWith("ref:")) { tip = "ref"; val = q.slice(4); }
  const valU = val.toUpperCase();
  let bulunan = 0;
  $$("[data-net], [data-ref]", s).forEach((el) => {
    const okNet = (!tip || tip === "net") && (el.dataset.net || "").toUpperCase() === valU;
    const okRef = (!tip || tip === "ref") && (el.dataset.ref || "").toUpperCase() === valU;
    if (okNet || okRef) { el.classList.add("vurgu-hedef"); bulunan++; }
  });
  t.classList.toggle("vurgu-aktif", bulunan > 0);
}

function tuvalCiz() {
  const v = durum.veri, t = $("#tuval");
  if (!v || !v.svg) {
    t.innerHTML = `<div class="bos" style="margin-top:16vh"><p>Bu projede PCB yok; yalnız şematik ve parça denetimleri çalıştı.</p></div>`;
    $("#tuvalNot").textContent = "";
    return;
  }
  t.innerHTML = v.svg[durum.yuz];
  const svg = $("svg", t);
  svg.removeAttribute("class");
  const vb = svg.viewBox.baseVal;
  svg.dataset.ilk = [vb.x, vb.y, vb.width, vb.height].join(" ");
  $$(".isaret", svg).forEach((g) => {
    const c = $("circle", g), tx = $("text", g);
    g.dataset.r = c.getAttribute("r");
    g.dataset.fs = tx.getAttribute("font-size");
    g.dataset.ty = +tx.getAttribute("y") - +c.getAttribute("cy");
    g.onclick = (e) => { e.stopPropagation(); bulguSec(+g.dataset.k, true); };
  });
  // Pad veya ize tıklayınca doğrudan o neti vurgula (Cross-Probing)
  svg.addEventListener("click", (e) => {
    if (durum.cetvel || e.shiftKey) return;
    const el = e.target.closest("[data-net], [data-ref]");
    if (!el) return;
    const hedef = el.dataset.net ? `net:${el.dataset.net}` : `ref:${el.dataset.ref}`;
    durum.vurgu = durum.vurgu === hedef ? "" : hedef;
    $("#vurgulaGirdi").value = durum.vurgu;
    vurguUygula();
  });
  const kayitli = durum.gorus[durum.secili + durum.yuz];
  if (kayitli) svg.setAttribute("viewBox", kayitli);
  isaretOlcekle();
  isaretSuz();
  vurguUygula();
  $("#tuvalNot").textContent = (v.kart.y_yukari
    ? "Koordinatlar Altium (mm, y yukarı)." : "Koordinatlar KiCad (mm, y aşağı).")
    + " Herhangi bir pad veya ize tıklayarak neti vurgulayabilir, Shift+sürükle ile mesafe ölçebilirsiniz.";
  if (durum.bulguSecili) isaretVurgula(durum.bulguSecili);
}

function gorusAl() { const s = $("#tuval svg"); return s && s.viewBox.baseVal; }
function gorusKoy(x, y, w, h) {
  const s = $("#tuval svg");
  if (!s || ![x, y, w].every(Number.isFinite)) return;
  const [, , iw, ih] = s.dataset.ilk.split(" ").map(Number);
  w = Math.min(Math.max(w, iw / 40), iw * 1.6);
  h = w * ih / iw;
  s.setAttribute("viewBox", `${x} ${y} ${w} ${h}`);
  durum.gorus[durum.secili + durum.yuz] = s.getAttribute("viewBox");
  isaretOlcekle();
}
function isaretOlcekle() {
  const s = $("#tuval svg");
  if (!s) return;
  const iw = +s.dataset.ilk.split(" ")[2];
  const z = Math.max(1, iw / s.viewBox.baseVal.width);
  const k = 1 / Math.sqrt(z);
  $$(".isaret", s).forEach((g) => {
    const c = $("circle", g), t = $("text", g);
    c.setAttribute("r", g.dataset.r * k);
    t.setAttribute("font-size", g.dataset.fs * k);
    t.setAttribute("y", +c.getAttribute("cy") + g.dataset.ty * k);
  });
}
function sigdir() {
  const s = $("#tuval svg");
  if (!s) return;
  s.setAttribute("viewBox", s.dataset.ilk);
  delete durum.gorus[durum.secili + durum.yuz];
  isaretOlcekle();
}
function yakinlas(oran, cx, cy) {
  const vb = gorusAl();
  if (!vb) return;
  cx ??= vb.x + vb.width / 2; cy ??= vb.y + vb.height / 2;
  gorusKoy(cx - (cx - vb.x) / oran, cy - (cy - vb.y) / oran, vb.width / oran, vb.height / oran);
}
function noktayaGit(cx, cy, genislik) {
  const s = $("#tuval svg");
  if (!s) return;
  const [, , iw, ih] = s.dataset.ilk.split(" ").map(Number);
  const w = genislik || iw / 5, h = w * ih / iw;
  gorusKoy(cx - w / 2, cy - h / 2, w, h);
}

function tuvalOlaylari() {
  const t = $("#tuval");
  t.addEventListener("wheel", (e) => {
    const s = $("svg", t);
    if (!s) return;
    e.preventDefault();
    const p = s.createSVGPoint();
    p.x = e.clientX; p.y = e.clientY;
    const q = p.matrixTransform(s.getScreenCTM().inverse());
    yakinlas(e.deltaY < 0 ? 1.25 : 0.8, q.x, q.y);
  }, { passive: false });
  let surukle = null, olcum = null;
  const svgNokta = (s, e) => { const p = s.createSVGPoint(); p.x = e.clientX; p.y = e.clientY; return p.matrixTransform(s.getScreenCTM().inverse()); };
  const cetvelCiz = (s, a, b) => {
    let g = $(".cetvel-katman", s);
    if (!g) { g = document.createElementNS("http://www.w3.org/2000/svg", "g"); g.setAttribute("class", "cetvel-katman"); s.appendChild(g); }
    const dx = b.x - a.x, dy = b.y - a.y, d = Math.hypot(dx, dy);
    const iw = +s.dataset.ilk.split(" ")[2];
    const z = Math.max(1, iw / s.viewBox.baseVal.width);
    const sw = (iw / 400) / Math.sqrt(z), fs = (iw / 42) / Math.sqrt(z);
    g.innerHTML = `<line x1="${a.x}" y1="${a.y}" x2="${b.x}" y2="${b.y}" stroke="#59d999" stroke-width="${sw}" stroke-dasharray="${sw * 4} ${sw * 2}"/>
      <circle cx="${a.x}" cy="${a.y}" r="${sw * 2.5}" fill="#59d999"/><circle cx="${b.x}" cy="${b.y}" r="${sw * 2.5}" fill="#59d999"/>
      <text x="${(a.x + b.x) / 2}" y="${(a.y + b.y) / 2 - fs * 0.4}" fill="#e8f5ee" font-size="${fs}" text-anchor="middle" style="paint-order:stroke;stroke:#0b1c12;stroke-width:${fs * 0.25}">${d.toFixed(2)} mm (Δx ${Math.abs(dx).toFixed(2)}, Δy ${Math.abs(dy).toFixed(2)})</text>`;
  };
  t.addEventListener("pointerdown", (e) => {
    const s = $("svg", t);
    if (!s || e.target.closest(".isaret")) return;
    if (durum.cetvel || e.shiftKey) { olcum = { a: svgNokta(s, e) }; t.setPointerCapture(e.pointerId); return; }
    const b = s.viewBox.baseVal;
    surukle = { x: e.clientX, y: e.clientY, vb: { x: b.x, y: b.y, width: b.width, height: b.height } };
    t.setPointerCapture(e.pointerId);
  });
  t.addEventListener("pointermove", (e) => {
    const s = $("svg", t);
    if (olcum && s) { cetvelCiz(s, olcum.a, svgNokta(s, e)); return; }
    if (surukle && s) {
      const dx = e.clientX - surukle.x, dy = e.clientY - surukle.y;
      if (Math.abs(dx) + Math.abs(dy) > 3) { t.classList.add("surukle"); surukle.tasindi = true; }
      const o = Math.max(surukle.vb.width / s.clientWidth, surukle.vb.height / s.clientHeight);
      gorusKoy(surukle.vb.x - dx * o, surukle.vb.y - dy * o, surukle.vb.width, surukle.vb.height);
      return;
    }
    if (s && durum.veri && durum.veri.kart && Array.isArray(durum.veri.kart.kutu)) {
      const hud = $("#pcbHoverBilgi");
      if (hud) {
        const pt = svgNokta(s, e);
        const [x0, y0, , y1] = durum.veri.kart.kutu;
        const pad = 2.0;
        const px = pt.x - pad + x0;
        const py = durum.veri.kart.y_yukari ? (y1 + pad - pt.y) : (pt.y - pad + y0);
        const hit = e.target.closest("[data-net], [data-ref]");
        const hNet = hit ? hit.dataset.net : "";
        const hRef = hit ? hit.dataset.ref : "";
        const detay = [hRef ? `Parça: <b>${esc(hRef)}</b>` : "", hNet ? `Net: <b>${esc(hNet)}</b>` : ""].filter(Boolean).join(" · ");
        const aks = durum.vurgu ? `<span class="hud-aksiyon"><span>Vurgu: <b>${esc(durum.vurgu)}</b></span><button type="button" id="hudSuzBtn">Bulgularda süz</button><button type="button" id="hudTemizBtn">Temizle</button></span>` : "";
        hud.innerHTML = `<span>X: <b>${px.toFixed(2)}</b> mm · Y: <b>${py.toFixed(2)}</b> mm${detay ? ` &nbsp;|&nbsp; ${detay}` : ""}</span>${aks}`;
        const sb = $("#hudSuzBtn", hud), tb = $("#hudTemizBtn", hud);
        if (sb) sb.onclick = () => { const v = durum.vurgu.replace(/^(net|ref):/, ""); $("#ara").value = v; durum.ara = v; bulgulariCiz(); };
        if (tb) tb.onclick = () => { durum.vurgu = ""; $("#vurgulaGirdi").value = ""; vurguUygula(); };
      }
    }
  });
  t.addEventListener("pointerup", (e) => {
    const tik = surukle && !surukle.tasindi;
    surukle = null; olcum = null; t.classList.remove("surukle");
    if (tik && !durum.cetvel) {
      const hit = e.target.closest("[data-net], [data-ref]");
      if (hit) {
        const hedef = hit.dataset.net ? `net:${hit.dataset.net}` : (hit.dataset.ref ? `ref:${hit.dataset.ref}` : "");
        if (hedef) {
          durum.vurgu = (durum.vurgu === hedef) ? "" : hedef;
          $("#vurgulaGirdi").value = durum.vurgu;
          vurguUygula();
        }
      }
    }
  });
  t.addEventListener("dblclick", sigdir);
  t.addEventListener("keydown", (e) => {
    const vb = gorusAl();
    if (!vb) return;
    const a = vb.width / 10;
    const h = { ArrowLeft: [-a, 0], ArrowRight: [a, 0], ArrowUp: [0, -a], ArrowDown: [0, a] }[e.key];
    if (h) { e.preventDefault(); gorusKoy(vb.x + h[0], vb.y + h[1], vb.width, vb.height); }
    else if (e.key === "+" || e.key === "=") yakinlas(1.25);
    else if (e.key === "-") yakinlas(0.8);
    else if (e.key === "0") sigdir();
  });
  $("#cetvelDugme").onclick = () => {
    durum.cetvel = !durum.cetvel;
    $("#cetvelDugme").setAttribute("aria-pressed", durum.cetvel ? "true" : "false");
    t.classList.toggle("cetvel-aktif", durum.cetvel);
    if (!durum.cetvel) { const cg = $("#tuval .cetvel-katman"); if (cg) cg.remove(); }
  };
  $("#yonDugme").onclick = () => {
    durum.yonGoster = !durum.yonGoster;
    $("#yonDugme").setAttribute("aria-pressed", durum.yonGoster ? "true" : "false");
    t.classList.toggle("yon-gizli", !durum.yonGoster);
  };
  $("#vurgulaGirdi").oninput = (e) => { durum.vurgu = e.target.value; vurguUygula(); };
  $("#vurgulaTemizle").onclick = () => { durum.vurgu = ""; $("#vurgulaGirdi").value = ""; vurguUygula(); };
  $("#yakinDugme").onclick = () => yakinlas(1.4);
  $("#uzakDugme").onclick = () => yakinlas(1 / 1.4);
  $("#sigdirDugme").onclick = sigdir;
  $$(".yuz-sec button", $("#pcbAlani")).forEach((b) => (b.onclick = () => yuzSec(b.dataset.yuz)));
}

function yuzSec(y) {
  if (durum.yuz === y) return;
  durum.yuz = y;
  $$(".yuz-sec button", $("#pcbAlani")).forEach((b) => b.setAttribute("aria-selected", b.dataset.yuz === y ? "true" : "false"));
  tuvalCiz();
}
function isaretVurgula(k) { $$("#tuval .isaret").forEach((g) => g.classList.toggle("secili", +g.dataset.k === k)); }

// ------------------------------------------------------------------ bulgular
function kategoriyeUyan(b) { return durum.kategori === "hepsi" || kategoriAl(b) === durum.kategori; }
function gorunurBulgular() {
  const v = aktifVeri();
  if (!v) return [];
  const q = durum.ara.trim().toLocaleLowerCase("tr");
  return v.bulgular.map((b, i) => ({ ...b, k: i + 1 })).filter((b) =>
    durum.suzgec[b.seviye] && kategoriyeUyan(b) &&
    (!q || [b.baslik, b.detay, b.net, b.kod, ...(b.refs || [])].join(" ").toLocaleLowerCase("tr").includes(q)));
}
function isaretSuz() {
  if (durum.kip === "gerber") return window.gerberIsaret && window.gerberIsaret();
  const gor = new Set(gorunurBulgular().map((b) => b.k));
  $$("#tuval .isaret").forEach((g) => g.classList.toggle("soluk", !gor.has(+g.dataset.k)));
}

function bulgulariCiz() {
  const v = aktifVeri();
  const oz = { hata: 0, uyari: 0, bilgi: 0 }, kat = { hepsi: 0 };
  for (const b of v ? v.bulgular : []) {
    if (kategoriyeUyan(b)) oz[b.seviye]++;
    if (b.seviye !== "bilgi") { kat.hepsi++; kat[kategoriAl(b)] = (kat[kategoriAl(b)] || 0) + 1; }
  }
  $$("#kategori button").forEach((b) => {
    $("b", b).textContent = v ? (kat[b.dataset.k] || 0) : "";
    b.setAttribute("aria-selected", durum.kategori === b.dataset.k ? "true" : "false");
  });
  $$("#suzgec button").forEach((b) => {
    $("b", b).textContent = oz[b.dataset.s];
    b.setAttribute("aria-pressed", durum.suzgec[b.dataset.s] ? "true" : "false");
  });
  const ps = $("#bulguPanelSayac");
  if (ps) ps.textContent = v ? `${oz.hata + oz.uyari}` : "0";
  const ol = $("#bulguListe");
  if (!v) {
    ol.innerHTML = `<li class="bulgu-bos">${!durum.secili ? "" : durum.kip === "gerber"
      ? "Gerber bulguları, set denetlenince veya PCB'den üretilince burada listelenir." : "Bulgular denetimden sonra burada listelenir."}</li>`;
    return;
  }
  const liste = gorunurBulgular();
  if (!liste.length) {
    ol.innerHTML = `<li class="bulgu-bos">${v.bulgular.length ? "Süzgece uyan bulgu yok." : "Bulgu yok."}</li>`;
    isaretSuz();
    return;
  }
  ol.innerHTML = liste.map((b) => {
    const acik = durum.bulguSecili === b.k;
    const konum = (b.konum || []).slice(0, 12).map((c, i) =>
      `<button data-i="${i}" title="Kartta bu noktaya git">${c[0].toFixed(2)}, ${c[1].toFixed(2)} ${esc(yuzAdi(c[2]))}</button>`).join("");
    return `<li class="bulgu s-${b.seviye}${acik ? " secili" : ""}" data-k="${b.k}">
      <button aria-expanded="${acik}"><span class="no">${b.k}</span><span class="baslik">${esc(b.baslik)}${durum.kategori === "hepsi" ? `<span class="etiket">${esc(b.kod.split("-")[0])}</span>` : ""}</span><span class="olcum">${esc(b.olcum || "")}</span></button>
      ${acik ? `<div class="ic"><p>${esc(b.detay)}</p>
        ${b.refs && b.refs.length && b.refs.length <= 60 ? `<p class="refs">Parçalar: ${esc(b.refs.join(", "))}</p>` : ""}
        <p class="kural">${esc(b.kural)} · <code>${esc(b.kod)}</code></p>
        ${konum ? `<div class="konumlar">${konum}</div>` : ""}
        ${durum.kip !== "gerber" && durum.secili && durum.secili !== SERBEST ? `<button class="yoksay-dugme" data-yk="${b.k}" title="boardaudit.toml içine [[yoksay]] ekle">Bu kartta yoksay</button>` : ""}</div>` : ""}
    </li>`;
  }).join("");
  $$(".bulgu > button", ol).forEach((btn) => (btn.onclick = () => {
    const k = +btn.parentElement.dataset.k;
    bulguSec(durum.bulguSecili === k ? null : k, false);
  }));
  $$(".yoksay-dugme", ol).forEach((btn) => (btn.onclick = async () => {
    const b = aktifVeri().bulgular[+btn.dataset.yk - 1];
    const neden = prompt(`"${b.baslik}" bulgusunu bu kartta yoksayma gerekçesi:`, "Bilinçli tasarım tercihi");
    if (neden === null) return;
    try {
      await api("/api/yoksay", {
        id: durum.secili, kod: b.kod, net: b.net || null,
        ref: (b.refs && b.refs.length === 1) ? b.refs[0] : null,
        baslik: (!b.net && !(b.refs && b.refs.length === 1)) ? b.baslik : null, neden,
      });
      bildir("İstisna eklendi; yeniden denetleniyor…");
      const v2 = await denetle(durum.secili, true);
      if (v2) await kartlariYukle(durum.secili);
    } catch (e) { bildir(e.message, true); }
  }));
  $$(".konumlar button", ol).forEach((btn) => (btn.onclick = () => {
    const k = +btn.closest(".bulgu").dataset.k;
    const b = aktifVeri().bulgular[k - 1];
    if (durum.kip === "gerber") return window.gerberNoktayaGit(b.konum[+btn.dataset.i]);
    if (durum.kip !== "pcb") kipSec("pcb");
    konumaGit(b, b.konum[+btn.dataset.i]);
  }));
  isaretSuz();
}

function yuzAdi(s) {
  if (["B", "Bottom", "B.Cu"].includes(s)) return "alt";
  if (["T", "Top", "F.Cu"].includes(s)) return "üst";
  if (s === "via") return "via";
  if (s === "*") return "";
  return s;
}
function yuzKodu(s) {
  if (["B", "Bottom", "B.Cu"].includes(s) || String(s).startsWith("B.")) return "B";
  if (["T", "Top", "F.Cu"].includes(s) || String(s).startsWith("F.")) return "T";
  return null;
}

function konumaGit(b, c) {
  const hedef = yuzKodu(c[2]);
  if (hedef && hedef !== durum.yuz) yuzSec(hedef);
  const g = $$(`#tuval .isaret[data-k="${durum.veri.bulgular.indexOf(b) + 1}"]`);
  const i = b.konum.filter((x) => { const y = yuzKodu(x[2]); return !y || y === durum.yuz; }).indexOf(c);
  const hedefG = g[i] || g[0];
  if (hedefG) {
    const cc = $("circle", hedefG);
    noktayaGit(+cc.getAttribute("cx"), +cc.getAttribute("cy"));
  }
}

function bulguSec(k, kaydir) {
  durum.bulguSecili = k;
  bulgulariCiz();
  if (durum.kip === "gerber") {
    const b = k && durum.gerber && durum.gerber.bulgular[k - 1];
    if (b && b.konum && b.konum.length && !kaydir) window.gerberNoktayaGit(b.konum[0], b.konum);
    window.gerberIsaret();
    return;
  }
  if (!k) { isaretVurgula(null); return; }
  const b = durum.veri && durum.veri.bulgular[k - 1];
  if (b && b.konum && b.konum.length && durum.kip === "pcb") {
    const ilk = b.konum[0];
    const y = yuzKodu(ilk[2]);
    if (y && y !== durum.yuz) yuzSec(y);
    if (!kaydir) {
      const g = $$(`#tuval .isaret[data-k="${k}"]`).map((x) => $("circle", x));
      if (g.length) {
        const xs = g.map((c) => +c.getAttribute("cx")), ys = g.map((c) => +c.getAttribute("cy"));
        const [, , iw] = $("#tuval svg").dataset.ilk.split(" ").map(Number);
        const w = Math.max(iw / 5, (Math.max(...xs) - Math.min(...xs)) * 1.4, (Math.max(...ys) - Math.min(...ys)) * 1.4);
        noktayaGit((Math.max(...xs) + Math.min(...xs)) / 2, (Math.max(...ys) + Math.min(...ys)) / 2, Math.min(w, iw));
      }
    }
  }
  isaretVurgula(k);
  if (kaydir) {
    const li = $(`#bulguListe .bulgu[data-k="${k}"]`);
    if (li) li.scrollIntoView({ block: "nearest" });
  }
}

// ------------------------------------------------------------------ geçmiş & fark
async function gecmisCiz(id) {
  const [g, fk] = await Promise.all([
    api(`/api/gecmis?id=${encodeURIComponent(id)}`),
    api(`/api/fark?id=${encodeURIComponent(id)}`).catch(() => null),
  ]);
  const kutu = $("#gecmisGrafik"), fkKutu = $("#farkKutusu");
  if (!g.length) {
    kutu.innerHTML = `<p class="bos-gecmis">Her denetim burada bir sütun olarak birikir.</p>`;
    if (fkKutu) fkKutu.innerHTML = `<p class="bos-gecmis">Fark hesabı için en az iki denetim gerekir.</p>`;
    return;
  }
  const W = 16, A = 4, H = 72;
  const enCok = Math.max(1, ...g.map((x) => x.ozet.hata + x.ozet.uyari));
  const sut = g.map((x, i) => {
    const hh = x.ozet.hata / enCok * H, hu = x.ozet.uyari / enCok * H;
    const xx = i * (W + A);
    return `<g><title>${zaman(x.zaman)}: ${x.ozet.hata} hata, ${x.ozet.uyari} uyarı, ${x.ozet.bilgi} bilgi</title>
      <rect x="${xx}" y="${H - hh - hu}" width="${W}" height="${hu}" fill="var(--uyari)"/>
      <rect x="${xx}" y="${H - hh}" width="${W}" height="${hh}" fill="var(--hata)"/>
      <rect x="${xx}" y="${H}" width="${W}" height="2" fill="var(--cizgi)"/></g>`;
  }).join("");
  const son = g[g.length - 1].ozet, onceki = g.length > 1 ? g[g.length - 2].ozet : null;
  const fark = onceki ? farkMetni(onceki, son) : "İlk denetim.";
  kutu.innerHTML = `<svg width="${g.length * (W + A)}" height="${H + 2}" role="img" aria-label="Denetim geçmişi">${sut}</svg>
    <p class="bos-gecmis" style="margin:6px 0 0">${esc(fark)}</p>`;
  if (fkKutu) {
    if (!fk || (!fk.yeni.length && !fk.cozulen.length)) {
      fkKutu.innerHTML = `<p class="bos-gecmis">${fk ? "Son iki denetim arasında yeni veya çözülen bulgu yok." : "Fark hesabı için en az iki denetim gerekir."}</p>`;
    } else {
      const yeniHtml = fk.yeni.slice(0, 15).map((b) => `<li class="fark-yeni">+ [${esc(b.kod)}] ${esc(b.baslik)}</li>`).join("");
      const cozHtml = fk.cozulen.slice(0, 15).map((b) => `<li class="fark-coz">✓ [${esc(b.kod)}] ${esc(b.baslik)}</li>`).join("");
      fkKutu.innerHTML = `<ul class="fark-liste">${yeniHtml}${cozHtml}</ul>`;
    }
  }
}
function farkMetni(a, b) {
  const p = [];
  for (const s of ["hata", "uyari"]) {
    const d = b[s] - a[s];
    if (d) p.push(`${Math.abs(d)} ${SEV[s].toLocaleLowerCase("tr")} ${d < 0 ? "azaldı" : "arttı"}`);
  }
  return p.length ? `Önceki denetime göre: ${p.join(", ")}.` : "Önceki denetimle aynı sayıda hata ve uyarı.";
}

// ------------------------------------------------------------------ eylemler
async function denetle(id = durum.secili, sessiz = false) {
  const d = $("#denetleDugme");
  if (id === durum.secili) { d.disabled = true; d.textContent = "Denetleniyor…"; }
  try {
    const v = await api("/api/denetle", { id, profil: durum.profil });
    if (!sessiz) bildir(`${v.ad}: ${v.ozet.hata} hata, ${v.ozet.uyari} uyarı`);
    return v;
  } catch (e) { bildir(e.message, true); }
  finally { d.disabled = false; d.textContent = "Denetle"; }
}

function menuKapat() { const m = $("#aktarMenu"); if (m) m.open = false; }

async function jlcCalistir() {
  menuKapat();
  try {
    const r = await api("/api/jlc", { id: durum.secili });
    bildir(`BOM ${r.bom_satir} satır, CPL ${r.cpl_parca} parça hazır`);
    if (window.BOARDAUDIT_BACKEND && r.indir_dosyalar) {
      window.BOARDAUDIT_BACKEND.indirDosyalar(r.indir_dosyalar);
    } else {
      await api("/api/ac", { ne: "jlc" });
    }
  } catch (e) { bildir(e.message, true); }
}
async function yy1Calistir() {
  menuKapat();
  try {
    const r = await api("/api/yy1", { id: durum.secili });
    const ozet = Object.entries(r.dosyalar || {}).map(([y, [, n]]) => `${y}: ${n}`).join(", ");
    bildir(`NeoDen YY1 PnP hazır (${ozet || "0"})`);
    if (window.BOARDAUDIT_BACKEND && r.indir_dosyalar) {
      window.BOARDAUDIT_BACKEND.indirDosyalar(r.indir_dosyalar);
    } else {
      await api("/api/ac", { ne: "jlc" });
    }
  } catch (e) { bildir(e.message, true); }
}
async function lcscCalistir() {
  menuKapat();
  try {
    bildir("LCSC önbelleği güncelleniyor…");
    const r = await api("/api/lcsc-guncelle", { id: durum.secili });
    bildir(`LCSC önbellek: ${r.guncellenen} yeni, ${r.atlanan} önbellekte`);
  } catch (e) { bildir(e.message, true); }
}

async function dosyaYukle(fileList, ozelAd) {
  const dosyalar = [...(fileList || [])];
  if (!dosyalar.length) return;
  bildir(`${dosyalar.length} dosya yükleniyor…`);
  const gonder = [];
  for (const f of dosyalar) {
    const buf = new Uint8Array(await f.arrayBuffer());
    let bin = "";
    for (let i = 0; i < buf.length; i += 0x8000) bin += String.fromCharCode(...buf.subarray(i, i + 0x8000));
    gonder.push({ ad: f.name, veri: btoa(bin) });
  }
  const r = await api("/api/yukle", { dosyalar: gonder, ad: ozelAd || "" });
  if (r.tur === "gerber") {
    await kartSec(SERBEST);
    await window.gerberAyarla(r.veri);
    bildir("Gerber seti yüklendi ve denetlendi.");
  } else {
    await kartlariYukle(r.id);
    const v = await denetle(r.id);
    if (v) await kartlariYukle(r.id);
  }
}

function ekleSekmeSec(s) {
  durum.ekleSekme = s;
  $$("#ekleSekme button").forEach((b) => b.setAttribute("aria-selected", b.dataset.es === s ? "true" : "false"));
  $("#ekleYukleBolum").hidden = s !== "yukle";
  $("#ekleYerelBolum").hidden = s !== "yerel";
  if (s === "yerel") $("#ekleYol").focus();
}

async function ekleAc(sekme = "yukle") {
  $("#ekleForm").reset();
  $("#ekleHata").textContent = "";
  durum.yuklenecekDosyalar = [];
  $("#diyalogDosyaAd").textContent = "Henüz dosya seçilmedi";
  ekleSekmeSec(sekme);
  $("#ekleDiyalog").showModal();
}

const GERBER_SABLON = {
  jlc:   { maske: 0.05, pasta: 0.00, tented: true,  termal: false, yazi: true,  ipc: true },
  debug: { maske: 0.05, pasta: 0.00, tented: false, termal: false, yazi: true,  ipc: true },
  qfn:   { maske: 0.04, pasta: -0.02, tented: true, termal: true,  yazi: true,  ipc: true },
  cnc:   { maske: 0.10, pasta: 0.00, tented: false, termal: false, yazi: false, ipc: false },
};
function gerberAyarUygula(a) {
  if (!a) return;
  if (a.maske != null) $("#guMaske").value = Number(a.maske).toFixed(2);
  if (a.pasta != null) $("#guPasta").value = Number(a.pasta).toFixed(2);
  if (a.tented != null) $("#guTented").checked = !!a.tented;
  if (a.termal != null) $("#guTermalPasta").checked = !!a.termal;
  if (a.yazi != null) $("#guYazi").checked = !!a.yazi;
  if (a.ipc != null) $("#guIpc").checked = !!a.ipc;
  if (a.kicadCli != null) $("#guKicadCli").checked = !!a.kicadCli;
}
function gerberUretAc() {
  $("#guHata").textContent = "";
  try {
    const kayit = JSON.parse(localStorage.getItem("boardaudit.gerberAyar") || localStorage.getItem("kartdenetim.gerberAyar") || "null");
    if (kayit) gerberAyarUygula(kayit);
  } catch {}
  $("#gerberUretDiyalog").showModal();
}

function baglantilar() {
  $("#ekleDugme").onclick = () => ekleAc("yukle");
  $("#solEkleDugme").onclick = () => ekleAc("yukle");
  $("#anaKlasorDugme").onclick = () => ekleAc("yerel");
  $("#anaAyarDugme").onclick = genelAyarlarAc;
  $("#ayarlarUstDugme").onclick = genelAyarlarAc;
  $("#anaSayfaDugme").onclick = anaSayfaGoster;
  $("#solPanelDugme").onclick = () => { durum.solKapali = !durum.solKapali; panelDurumUygula(); };
  $("#bulguPanelDugme").onclick = () => { durum.bulguKapali = !durum.bulguKapali; durum.bulguElle = true; panelDurumUygula(); };
  $("#bulguKapatDugme").onclick = () => { durum.bulguKapali = true; durum.bulguElle = true; panelDurumUygula(); };
  $$("#ekleSekme button").forEach((b) => (b.onclick = () => ekleSekmeSec(b.dataset.es)));
  $("#diyalogDosyaGirdi").onchange = (e) => {
    durum.yuklenecekDosyalar = [...e.target.files];
    $("#diyalogDosyaAd").textContent = durum.yuklenecekDosyalar.length
      ? `${durum.yuklenecekDosyalar.length} dosya seçildi: ${durum.yuklenecekDosyalar.map((f) => f.name).slice(0, 3).join(", ")}`
      : "Henüz dosya seçilmedi";
  };
  const db = $("#diyalogBirak");
  if (db) {
    db.addEventListener("dragover", (e) => { e.preventDefault(); db.classList.add("uzerinde"); });
    db.addEventListener("dragleave", () => db.classList.remove("uzerinde"));
    db.addEventListener("drop", (e) => {
      e.preventDefault(); db.classList.remove("uzerinde");
      durum.yuklenecekDosyalar = [...(e.dataTransfer.files || [])];
      $("#diyalogDosyaAd").textContent = durum.yuklenecekDosyalar.length
        ? `${durum.yuklenecekDosyalar.length} dosya hazır: ${durum.yuklenecekDosyalar.map((f) => f.name).slice(0, 3).join(", ")}`
        : "Henüz dosya seçilmedi";
    });
  }
  const ab = $("#anaBirak");
  if (ab) {
    ab.addEventListener("dragover", (e) => { e.preventDefault(); ab.classList.add("uzerinde"); });
    ab.addEventListener("dragleave", () => ab.classList.remove("uzerinde"));
    ab.addEventListener("drop", (e) => {
      e.preventDefault(); ab.classList.remove("uzerinde");
      dosyaYukle(e.dataTransfer.files).catch((err) => bildir(err.message, true));
    });
  }
  $("#anaYukleGirdi").onchange = (e) => {
    dosyaYukle(e.target.files).catch((err) => bildir(err.message, true));
    e.target.value = "";
  };
  $("#serbestGerberDugme").onclick = () => kartSec(SERBEST);
  $("#gerberUretDugme").onclick = gerberUretAc;
  $("#gerberUretIcDugme").onclick = gerberUretAc;
  $("#jlcDugme").onclick = $("#bomJlcBtn").onclick = jlcCalistir;
  $("#yy1Dugme").onclick = $("#bomYy1Btn").onclick = yy1Calistir;
  $("#lcscDugme").onclick = $("#bomLcscBtn").onclick = lcscCalistir;
  $("#bomAra").oninput = bomCiz;
  $$("#bomFiltre button").forEach((b) => (b.onclick = () => {
    durum.bomFiltre = b.dataset.bf;
    $$("#bomFiltre button").forEach((x) => x.setAttribute("aria-pressed", x === b ? "true" : "false"));
    bomCiz();
  }));
  $$("#gerberSablon button").forEach((b) => (b.onclick = () => {
    gerberAyarUygula(GERBER_SABLON[b.dataset.sab]);
    $$("#gerberSablon button").forEach((x) => x.classList.toggle("aktif", x === b));
  }));
  $("#kisayolDugme").onclick = () => $("#kisayolDiyalog").showModal();
  $$("#kipSec button").forEach((b) => (b.onclick = () => kipSec(b.dataset.kip)));
  $("#klasorDugme").onclick = () => { menuKapat(); api("/api/ac", { id: durum.secili }).catch((e) => bildir(e.message, true)); };
  $("#profilSec").onchange = async (e) => {
    durum.profil = e.target.value;
    if (durum.kip === "ayarlar" && window.ayarlarYukle) await window.ayarlarYukle();
    if (durum.secili && durum.secili !== SERBEST) {
      const v = await denetle(durum.secili);
      if (v) await kartlariYukle(durum.secili);
    }
  };
  $("#denetleDugme").onclick = async () => {
    const id = durum.secili;
    const v = await denetle(id);
    if (v) { durum.gorus = {}; await kartlariYukle(id); }
  };
  $("#hepsiDugme").onclick = async () => {
    const b = $("#hepsiDugme");
    b.disabled = true;
    const mevcut = durum.kartlar.filter((x) => x.mevcut);
    let i = 0;
    for (const k of mevcut) {
      b.textContent = `${++i}/${mevcut.length}…`;
      await denetle(k.id, true);
    }
    b.disabled = false; b.textContent = "Tümünü Denetle";
    await kartlariYukle(durum.secili || "ANA");
    bildir("Bütün projeler denetlendi.");
  };
  $("#silDugme").onclick = async () => {
    menuKapat();
    const k = durum.kartlar.find((x) => x.id === durum.secili);
    if (!k || !confirm(`"${k.ad}" listeden çıkarılsın mı? Proje dosyalarına dokunulmaz.`)) return;
    try { await api("/api/kart/sil", { id: k.id }); durum.secili = null; await kartlariYukle("ANA"); bildir(`${k.ad} listeden çıkarıldı.`); }
    catch (e) { bildir(e.message, true); }
  };
  $$("#suzgec button").forEach((b) => (b.onclick = () => {
    durum.suzgec[b.dataset.s] = !durum.suzgec[b.dataset.s];
    bulgulariCiz();
  }));
  $("#ara").oninput = (e) => { durum.ara = e.target.value; bulgulariCiz(); };
  kategoriKur();
  $$("[data-sec]").forEach((b) => (b.onclick = async () => {
    b.disabled = true;
    try {
      const r = await api("/api/sec", { tur: b.dataset.sec });
      if (r.yol) $("#ekleYol").value = r.yol.replaceAll("/", "\\");
    } catch (e) { $("#ekleHata").textContent = e.message; }
    finally { b.disabled = false; }
  }));
  $("#ekleForm").addEventListener("submit", async (e) => {
    if (e.submitter && e.submitter.value === "iptal") return;
    e.preventDefault();
    const o = $("#ekleOnay");
    o.disabled = true; $("#ekleHata").textContent = "";
    try {
      if (durum.ekleSekme === "yukle") {
        if (!durum.yuklenecekDosyalar.length) throw new Error("Önce yüklenecek dosyaları seçin veya sürükleyip bırakın.");
        $("#ekleDiyalog").close();
        await dosyaYukle(durum.yuklenecekDosyalar, $("#ekleYukleAd").value);
      } else {
        if (!$("#ekleYol").value.trim()) throw new Error("Proje yolunu girin veya seçin.");
        const r = await api("/api/kart", { yol: $("#ekleYol").value, ad: $("#ekleAd").value, pcb: $("#eklePcb").value || null });
        $("#ekleDiyalog").close();
        await kartlariYukle(r.id);
        const v = await denetle(r.id);
        if (v) await kartlariYukle(r.id);
      }
    } catch (err) { $("#ekleHata").textContent = err.message; }
    finally { o.disabled = false; }
  });
  $("#gerberUretForm").addEventListener("submit", async (e) => {
    if (e.submitter && e.submitter.value === "iptal") return;
    e.preventDefault();
    const o = $("#guOnay");
    o.disabled = true; o.textContent = "Üretiliyor…"; $("#guHata").textContent = "";
    try {
      const ayar = {
        maske_genisleme_mm: parseFloat($("#guMaske").value) || 0.05,
        pasta_daraltma_mm: parseFloat($("#guPasta").value) || 0.0,
        tented_via: $("#guTented").checked,
        termal_pasta_bol: $("#guTermalPasta").checked,
        serigrafi_yazi: $("#guYazi").checked,
        ipc_ekle: $("#guIpc").checked,
        kicad_cli_kullan: $("#guKicadCli").checked,
      };
      try {
        localStorage.setItem("boardaudit.gerberAyar", JSON.stringify({
          maske: ayar.maske_genisleme_mm, pasta: ayar.pasta_daraltma_mm,
          tented: ayar.tented_via, termal: ayar.termal_pasta_bol,
          yazi: ayar.serigrafi_yazi, ipc: ayar.ipc_ekle, kicadCli: ayar.kicad_cli_kullan,
        }));
      } catch {}
      const v = await api("/api/gerber-uret", { id: durum.secili, ayar });
      $("#gerberUretDiyalog").close();
      durum.kip = "gerber";
      kipGoster();
      await window.gerberAyarla(v);
      bildir(`Gerber + ZIP üretildi (${v.uretim.dosyalar.length} dosya, ${v.ozet.hata} hata, ${v.ozet.uyari} uyarı)`);
    } catch (err) { $("#guHata").textContent = err.message; }
    finally { o.disabled = false; o.textContent = "Üret ve Denetle"; }
  });
  document.addEventListener("keydown", (e) => {
    if (e.target.closest("input, select, textarea, dialog")) return;
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    const kipler = ["ozet", "pcb", "gerber", "bom", "ayarlar", "gecmis"];
    if (e.key >= "1" && e.key <= "6" && durum.secili && durum.secili !== SERBEST) {
      e.preventDefault();
      return kipSec(kipler[+e.key - 1]);
    }
    if (e.key === "?" || (e.shiftKey && e.key === "/")) {
      e.preventDefault();
      const d = $("#kisayolDiyalog");
      return d.open ? d.close() : d.showModal();
    }
    if (e.key === "/") {
      e.preventDefault();
      return $("#ara").focus();
    }
    if (e.key === "j" || e.key === "k") {
      const gor = gorunurBulgular();
      if (!gor.length) return;
      e.preventDefault();
      const idx = gor.findIndex((b) => b.k === durum.bulguSecili);
      const yeni = e.key === "j" ? gor[(idx + 1) % gor.length] : gor[(idx <= 0 ? gor.length - 1 : idx - 1)];
      if (durum.kip === "ozet" || durum.kip === "bom" || durum.kip === "gecmis") {
        if (yeni.konum && yeni.konum.length && durum.secili !== SERBEST) kipSec("pcb");
      }
      bulguSec(yeni.k);
      const li = $(`#bulguListe .bulgu[data-k="${yeni.k}"]`);
      if (li) li.scrollIntoView({ behavior: "smooth", block: "nearest" });
      return;
    }
    if ((e.key === "t" || e.key === "b") && durum.kip === "pcb") {
      e.preventDefault();
      return yuzSec(e.key === "t" ? "T" : "B");
    }
    if (e.key === "f") {
      e.preventDefault();
      if (durum.kip === "pcb") sigdir();
      else if (durum.kip === "gerber") $("#gSigdir").click();
      return;
    }
    if (e.key === "Escape") {
      menuKapat();
      if (durum.vurgu) { durum.vurgu = ""; $("#vurgulaGirdi").value = ""; vurguUygula(); }
      if (durum.bulguSecili) bulguSec(null);
    }
  });
}

async function kuralVeProfilYukle() {
  try {
    const prof = await api("/api/profiller").catch(() => []);
    const sel = $("#profilSec");
    if (sel && prof.length) {
      sel.innerHTML = prof.map((p) => `<option value="${esc(p.id)}" title="${esc(p.aciklama)}">${esc(p.ad)}</option>`).join("");
      sel.value = durum.profil;
    }
  } catch (err) { bildir(err.message, true); }
}

Object.assign(window, { durum, api, bildir, esc, zaman, bulgulariCiz, bulguSec, gorunurBulgular, denetle, kartlariYukle, kartSec, $, $$ });
baglantilar();
tuvalOlaylari();
(async () => {
  try {
    if (window.BOARDAUDIT_BACKEND && window.BOARDAUDIT_BACKEND.ready) {
      await window.BOARDAUDIT_BACKEND.ready;
    }
    await kuralVeProfilYukle();
    await kartlariYukle();
  } catch (e) {
    bildir(e.message || String(e), true);
  }
})();
