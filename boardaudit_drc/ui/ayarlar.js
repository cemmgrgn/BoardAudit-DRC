"use strict";
// BoardAudit-DRC — Tam web tabanlı Kural & Parametre Düzenleyici.

const AY = {
  veri: null,          // GET /api/ayarlar yanıtı
  taslak: null,        // düzenlenen kural sözlüğü kopyası
  kapsam: "genel",     // "genel" | "kart"
  aktifBolum: "uretim_drc",
  ara: "",
  degisiklik: 0,
};

function _yolOku(obj, yol) {
  let cur = obj;
  for (const p of yol.split(".")) {
    if (cur == null || typeof cur !== "object") return undefined;
    cur = cur[p];
  }
  return cur;
}

function _yolYaz(obj, yol, val) {
  const parca = yol.split(".");
  let cur = obj;
  for (let i = 0; i < parca.length - 1; i++) {
    const k = parca[i];
    if (cur[k] == null || typeof cur[k] !== "object") cur[k] = {};
    cur = cur[k];
  }
  cur[parca[parca.length - 1]] = val;
}

function _kopya(o) { return JSON.parse(JSON.stringify(o)); }

async function ayarlarYukle(zorlaKapsam) {
  const kid = durum.secili && durum.secili !== SERBEST ? durum.secili : null;
  const q = new URLSearchParams();
  if (kid) q.set("id", kid);
  if (durum.profil && durum.profil !== "varsayilan") q.set("profil", durum.profil);
  const res = await api(`/api/ayarlar${q.toString() ? "?" + q.toString() : ""}`);
  AY.veri = res;
  AY.taslak = _kopya(res.degerler);
  AY.degisiklik = 0;
  if (zorlaKapsam) AY.kapsam = zorlaKapsam;
  else if (!kid) AY.kapsam = "genel";

  const kartBtn = $("#ayarKapsamKart");
  if (kartBtn) {
    const k = kid ? durum.kartlar.find((x) => x.id === kid) : null;
    kartBtn.disabled = !k;
    kartBtn.textContent = k ? `Bu Karta Özel (${k.ad})` : "Bu Karta Özel (Kart seçin)";
    kartBtn.title = k ? "Yalnızca seçili projenin boardaudit.toml dosyasına kaydeder" : "Karta özel kural kaydetmek için soldan bir proje seçin";
  }
  $$(".ayar-kapsam button").forEach((b) => b.setAttribute("aria-pressed", b.dataset.kapsam === AY.kapsam ? "true" : "false"));

  // Üretici şablon düğmeleri
  const sb = $("#ayarSablonBar");
  if (sb && res.profiller) {
    sb.innerHTML = `<span class="sablon-etiket">Şablon uygula:</span>` +
      res.profiller.filter((p) => p.id !== "varsayilan").map((p) =>
        `<button type="button" class="kucuk-btn" data-asab="${esc(p.id)}" title="${esc(p.aciklama)}">${esc(p.ad)}</button>`
      ).join("");
    $$("button[data-asab]", sb).forEach((btn) => (btn.onclick = () => {
      const pr = res.profiller.find((x) => x.id === btn.dataset.asab);
      if (!pr || !pr.kurallar) return;
      _derinBirlestir(AY.taslak, pr.kurallar);
      AY.degisiklik++;
      ayarlariCiz();
      bildir(`"${pr.ad}" eşikleri forma yüklendi — uygulamak için Kaydet'e basın.`);
    }));
  }

  ayarlariCiz();
}

function _derinBirlestir(hedef, kaynak) {
  for (const [k, v] of Object.entries(kaynak || {})) {
    if (v && typeof v === "object" && !Array.isArray(v)) {
      if (!hedef[k] || typeof hedef[k] !== "object") hedef[k] = {};
      _derinBirlestir(hedef[k], v);
    } else {
      hedef[k] = _kopya(v);
    }
  }
}

function _farkSay(a, b) {
  if (a === b) return 0;
  if (a == null || b == null || typeof a !== typeof b) return 1;
  if (Array.isArray(a) || Array.isArray(b)) {
    return JSON.stringify(a) === JSON.stringify(b) ? 0 : 1;
  }
  if (typeof a === "object") {
    const anahtar = new Set([...Object.keys(a), ...Object.keys(b)]);
    let n = 0;
    for (const k of anahtar) n += _farkSay(a[k], b[k]);
    return n;
  }
  return 1;
}

function ayarDurumGuncelle() {
  const el = $("#ayarDurumMetin");
  if (!el) return;
  AY.degisiklik = (AY.veri && AY.taslak) ? _farkSay(AY.veri.degerler, AY.taslak) : 0;
  const kapsamAd = AY.kapsam === "kart" ? "Bu Karta Özel (boardaudit.toml)" : "Tüm Kartlar (Genel)";
  if (AY.degisiklik > 0) {
    el.innerHTML = `<b style="color:var(--uyari)">● ${AY.degisiklik} kaydedilmemiş değişiklik</b> · Hedef: ${esc(kapsamAd)}`;
  } else {
    el.textContent = `Tüm ayarlar güncel · Hedef: ${kapsamAd}`;
  }
  const kk = $("#ayarKaynak");
  if (kk && AY.veri) {
    const rozet = [
      AY.veri.genel_ozel_var ? "Web Genel Ayarları aktif" : "Fabrika varsayılanları",
      AY.veri.kart_ozel_var ? "Bu kartta özel kural dosyası var" : null,
      AY.veri.profil !== "varsayilan" ? `Profil: ${AY.veri.profil}` : null,
    ].filter(Boolean);
    kk.textContent = `Etkin kural katmanları: ${rozet.join("  ·  ")}`;
  }
}

function ayarlariCiz() {
  if (!AY.veri || !AY.taslak) return;
  const menu = $("#ayarMenu");
  const ic = $("#ayarIcerik");
  const q = (AY.ara || "").trim().toLocaleLowerCase("tr");

  const bolumler = [
    ...AY.veri.sema.map((s) => ({ id: s.id, ad: s.ad, sayi: s.alanlar.length })),
    { id: "ozel_listeler", ad: "Gerilim, Akım, Yasak Parça & CPL", sayi: null },
    { id: "yoksay_yonet", ad: "Bastırılan Bulgular (İstisnalar)", sayi: (AY.taslak.yoksay || []).length },
  ];

  menu.innerHTML = bolumler.map((b) =>
    `<button type="button" data-ab="${esc(b.id)}" aria-current="${!q && AY.aktifBolum === b.id ? "true" : "false"}">
      <span>${esc(b.ad)}</span>${b.sayi != null ? `<b>${b.sayi}</b>` : ""}
    </button>`
  ).join("");
  $$("button", menu).forEach((b) => (b.onclick = () => {
    AY.ara = "";
    if ($("#ayarAra")) $("#ayarAra").value = "";
    AY.aktifBolum = b.dataset.ab;
    ayarlariCiz();
  }));

  if (q) {
    // Arama modu: tüm bölümlerde eşleşen alanları göster
    const eslesen = [];
    for (const bol of AY.veri.sema) {
      const f = bol.alanlar.filter((a) =>
        [a.etiket, a.aciklama, a.yol, bol.ad].join(" ").toLocaleLowerCase("tr").includes(q)
      );
      if (f.length) eslesen.push({ ...bol, alanlar: f });
    }
    if (!eslesen.length) {
      ic.innerHTML = `<div class="oz-kart"><p class="bos-gecmis">"${esc(AY.ara)}" ile eşleşen parametre bulunamadı.</p></div>`;
    } else {
      ic.innerHTML = eslesen.map((bol) => _bolumHtml(bol)).join("");
      _alanOlaylariBagla(ic);
    }
  } else if (AY.aktifBolum === "ozel_listeler") {
    ic.innerHTML = _ozelListelerHtml();
    _ozelListeOlaylariBagla(ic);
  } else if (AY.aktifBolum === "yoksay_yonet") {
    ic.innerHTML = _yoksayYonetHtml();
    _yoksayOlaylariBagla(ic);
  } else {
    const bol = AY.veri.sema.find((s) => s.id === AY.aktifBolum) || AY.veri.sema[0];
    ic.innerHTML = _bolumHtml(bol);
    _alanOlaylariBagla(ic);
  }
  ayarDurumGuncelle();
}

function _bolumHtml(bol) {
  return `<div class="ayar-bolum">
    <div class="ayar-bolum-baslik">
      <h3>${esc(bol.ad)}</h3>
      <p>${esc(bol.aciklama || "")}</p>
    </div>
    <div class="ayar-alan-izgara">${bol.alanlar.map((a) => _alanHtml(a)).join("")}</div>
  </div>`;
}

function _alanHtml(a) {
  const val = _yolOku(AY.taslak, a.yol);
  let kontrol = "";
  if (a.tip === "evet_hayir") {
    kontrol = `<label class="anahtar-kutu">
      <input type="checkbox" data-yol="${esc(a.yol)}" data-tip="evet_hayir" ${val ? "checked" : ""}>
      <span class="anahtar-iz"></span>
      <span class="anahtar-metin">${val ? "Açık" : "Kapalı"}</span>
    </label>`;
  } else if (a.tip === "liste") {
    const txt = Array.isArray(val) ? val.join(", ") : (val ?? "");
    kontrol = `<input type="text" data-yol="${esc(a.yol)}" data-tip="liste" value="${esc(txt)}" placeholder="Virgülle ayırın">`;
  } else if (a.tip === "metin") {
    kontrol = `<input type="text" data-yol="${esc(a.yol)}" data-tip="metin" value="${esc(val ?? "")}">`;
  } else {
    const adim = a.adim ?? (a.tip === "tamsayi" ? 1 : 0.01);
    const minA = a.min != null ? `min="${a.min}"` : "";
    const maxA = a.max != null ? `max="${a.max}"` : "";
    kontrol = `<div class="birim-girdi">
      <input type="number" data-yol="${esc(a.yol)}" data-tip="${esc(a.tip)}" step="${adim}" ${minA} ${maxA} value="${val != null ? esc(val) : ""}">
      ${a.birim ? `<span class="birim-etiket">${esc(a.birim)}</span>` : ""}
    </div>`;
  }
  return `<div class="ayar-kart">
    <div class="ayar-kart-ust">
      <label class="ayar-etiket">${esc(a.etiket)}</label>
      <code class="ayar-kod">${esc(a.yol)}</code>
    </div>
    <p class="ayar-aciklama">${esc(a.aciklama || "")}</p>
    <div class="ayar-kontrol">${kontrol}</div>
  </div>`;
}

function _alanOlaylariBagla(kok) {
  $$("[data-yol]", kok).forEach((el) => {
    const degis = () => {
      const yol = el.dataset.yol, tip = el.dataset.tip;
      let v;
      if (tip === "evet_hayir") {
        v = el.checked;
        const m = el.closest(".anahtar-kutu")?.querySelector(".anahtar-metin");
        if (m) m.textContent = v ? "Açık" : "Kapalı";
      } else if (tip === "liste") {
        v = el.value.split(",").map((x) => x.trim()).filter(Boolean);
      } else if (tip === "tamsayi") {
        v = parseInt(el.value, 10);
        if (Number.isNaN(v)) return;
      } else if (tip === "sayi") {
        v = parseFloat(el.value);
        if (Number.isNaN(v)) return;
      } else {
        v = el.value;
      }
      _yolYaz(AY.taslak, yol, v);
      AY.degisiklik++;
      ayarDurumGuncelle();
    };
    el.addEventListener(el.type === "checkbox" ? "change" : "input", degis);
  });
}

// ------------------------------------------------------------------ Dinamik tablolar (Gerilim, Akım, Yasak Parça, CPL Ofset)
function _ozelListelerHtml() {
  const ger = (AY.taslak.gerilim && AY.taslak.gerilim.net) || [];
  const akim = (AY.taslak.akim && AY.taslak.akim.net) || [];
  const yasak = Object.entries(AY.taslak.yasak_parca || {});
  const cpl = Object.entries((AY.taslak.cpl && AY.taslak.cpl.ofset) || {});

  return `
  <div class="ayar-bolum">
    <div class="ayar-bolum-baslik">
      <h3>Gerilim Rayları (Kondansatör &amp; LDO Denetimi)</h3>
      <p>Belirli net adlarına min/max çalışma gerilimi tanımlayın (ör. 1S LiPo: 3,5–4,2 V, USB VBUS: 4,75–5,25 V).</p>
    </div>
    <table class="mini-tablo duzenle-tablo">
      <thead><tr><th>Net Deseni (Regex)</th><th style="width:90px">Min (V)</th><th style="width:90px">Max (V)</th><th>Açıklama</th><th style="width:52px"></th></tr></thead>
      <tbody>${ger.map((g, i) => `<tr>
        <td><input data-tab="gerilim" data-i="${i}" data-k="desen" value="${esc(g.desen || "")}"></td>
        <td><input type="number" step="0.05" data-tab="gerilim" data-i="${i}" data-k="min" value="${g.min ?? 0}"></td>
        <td><input type="number" step="0.05" data-tab="gerilim" data-i="${i}" data-k="max" value="${g.max ?? 0}"></td>
        <td><input data-tab="gerilim" data-i="${i}" data-k="aciklama" value="${esc(g.aciklama || "")}"></td>
        <td><button type="button" class="kucuk-btn tehlike" data-tsil="gerilim" data-i="${i}">Sil</button></td>
      </tr>`).join("")}</tbody>
    </table>
    <button type="button" class="ikincil kucuk-ekle" data-tekle="gerilim">+ Gerilim Rayı Ekle</button>
  </div>

  <div class="ayar-bolum">
    <div class="ayar-bolum-baslik">
      <h3>Yüksek Akım Hatları (IPC-2221 İz Genişliği)</h3>
      <p>Belirli güç hatlarının taşıması beklenen akımı (Amper) tanımlayın; ince izler otomatik uyarılır.</p>
    </div>
    <table class="mini-tablo duzenle-tablo">
      <thead><tr><th>Net Deseni (Regex)</th><th style="width:110px">Akım (A)</th><th style="width:52px"></th></tr></thead>
      <tbody>${akim.map((a, i) => `<tr>
        <td><input data-tab="akim" data-i="${i}" data-k="desen" value="${esc(a.desen || "")}"></td>
        <td><input type="number" step="0.1" min="0.1" data-tab="akim" data-i="${i}" data-k="akim_a" value="${a.akim_a ?? 1}"></td>
        <td><button type="button" class="kucuk-btn tehlike" data-tsil="akim" data-i="${i}">Sil</button></td>
      </tr>`).join("")}</tbody>
    </table>
    <button type="button" class="ikincil kucuk-ekle" data-tekle="akim">+ Akım Hattı Ekle</button>
  </div>

  <div class="ayar-bolum">
    <div class="ayar-bolum-baslik">
      <h3>Yasak / Önerilmeyen Parçalar</h3>
      <p>Üretimden kalkmış veya projede kullanılmasını istemediğiniz parçaları (örn. AMS1117, BNO055) uyarıyla işaretleyin.</p>
    </div>
    <table class="mini-tablo duzenle-tablo">
      <thead><tr><th style="width:190px">Parça / Kod</th><th>Uyarı Açıklaması</th><th style="width:52px"></th></tr></thead>
      <tbody>${yasak.map(([k, v], i) => `<tr>
        <td><input data-sozluk="yasak_parca" data-i="${i}" data-eski="${esc(k)}" data-alan="k" value="${esc(k)}"></td>
        <td><input data-sozluk="yasak_parca" data-i="${i}" data-eski="${esc(k)}" data-alan="v" value="${esc(v)}"></td>
        <td><button type="button" class="kucuk-btn tehlike" data-ssil="yasak_parca" data-k="${esc(k)}">Sil</button></td>
      </tr>`).join("")}</tbody>
    </table>
    <button type="button" class="ikincil kucuk-ekle" data-sekle="yasak_parca">+ Yasak Parça Ekle</button>
  </div>

  <div class="ayar-bolum">
    <div class="ayar-bolum-baslik">
      <h3>CPL Paket Dönüş Açısı Ofsetleri</h3>
      <p>JLCPCB veya NeoDen YY1 dizgi çıktısında belirli kılıflara (örn. SOT-23, LQFP) otomatik eklenecek dönüş açısı (°).</p>
    </div>
    <table class="mini-tablo duzenle-tablo">
      <thead><tr><th>Kılıf / Paket Deseni</th><th style="width:120px">Ofset (Derece)</th><th style="width:52px"></th></tr></thead>
      <tbody>${cpl.map(([k, v], i) => `<tr>
        <td><input data-sozluk="cpl_ofset" data-i="${i}" data-eski="${esc(k)}" data-alan="k" value="${esc(k)}"></td>
        <td><input type="number" step="90" data-sozluk="cpl_ofset" data-i="${i}" data-eski="${esc(k)}" data-alan="v" value="${v}"></td>
        <td><button type="button" class="kucuk-btn tehlike" data-ssil="cpl_ofset" data-k="${esc(k)}">Sil</button></td>
      </tr>`).join("")}</tbody>
    </table>
    <button type="button" class="ikincil kucuk-ekle" data-sekle="cpl_ofset">+ CPL Ofset Ekle</button>
  </div>`;
}

function _ozelListeOlaylariBagla(kok) {
  $$("input[data-tab]", kok).forEach((el) => (el.oninput = () => {
    const tab = el.dataset.tab, i = +el.dataset.i, k = el.dataset.k;
    const lst = tab === "gerilim" ? AY.taslak.gerilim.net : AY.taslak.akim.net;
    lst[i][k] = el.type === "number" ? (parseFloat(el.value) || 0) : el.value;
    AY.degisiklik++; ayarDurumGuncelle();
  }));
  $$("button[data-tsil]", kok).forEach((b) => (b.onclick = () => {
    const lst = b.dataset.tsil === "gerilim" ? AY.taslak.gerilim.net : AY.taslak.akim.net;
    lst.splice(+b.dataset.i, 1);
    AY.degisiklik++; ayarlariCiz();
  }));
  $$("button[data-tekle]", kok).forEach((b) => (b.onclick = () => {
    if (b.dataset.tekle === "gerilim") AY.taslak.gerilim.net.push({ desen: "^3V3$", min: 3.1, max: 3.5, aciklama: "3,3 V rayı" });
    else AY.taslak.akim.net.push({ desen: "^MOTOR_PWR$", akim_a: 2.0 });
    AY.degisiklik++; ayarlariCiz();
  }));
  const sozlukAl = (ad) => (ad === "yasak_parca" ? AY.taslak.yasak_parca : (AY.taslak.cpl.ofset || (AY.taslak.cpl.ofset = {})));
  $$("input[data-sozluk]", kok).forEach((el) => (el.onchange = () => {
    const ad = el.dataset.sozluk, obj = sozlukAl(ad), eski = el.dataset.eski;
    if (el.dataset.alan === "k") {
      const yeniK = el.value.trim();
      if (!yeniK || yeniK === eski) return;
      const val = obj[eski];
      delete obj[eski];
      obj[yeniK] = val;
      AY.degisiklik++; ayarlariCiz();
    } else {
      obj[eski] = el.type === "number" ? (parseFloat(el.value) || 0) : el.value;
      AY.degisiklik++; ayarDurumGuncelle();
    }
  }));
  $$("button[data-ssil]", kok).forEach((b) => (b.onclick = () => {
    delete sozlukAl(b.dataset.ssil)[b.dataset.k];
    AY.degisiklik++; ayarlariCiz();
  }));
  $$("button[data-sekle]", kok).forEach((b) => (b.onclick = () => {
    const ad = b.dataset.sekle, obj = sozlukAl(ad);
    if (ad === "yasak_parca") obj[`PARCA_${Object.keys(obj).length + 1}`] = "Kullanım gerekçesi";
    else obj[`SOT-23-${Object.keys(obj).length + 1}`] = 180;
    AY.degisiklik++; ayarlariCiz();
  }));
}

function _yoksayYonetHtml() {
  const lst = AY.taslak.yoksay || [];
  const kartVar = AY.veri && AY.veri.kart_id;
  return `<div class="ayar-bolum">
    <div class="ayar-bolum-baslik">
      <h3>Bastırılan Bulgular (<code>[[yoksay]]</code>)</h3>
      <p>Bilinçli olarak kabul ettiğiniz bulgular burada listelenir. İstediğiniz zaman tek tıkla geri alabilirsiniz.</p>
    </div>
    ${lst.length ? `<table class="mini-tablo"><thead><tr><th>Kural Kodu</th><th>Net / Parça / Başlık</th><th>Gerekçe</th><th style="width:76px"></th></tr></thead><tbody>${
      lst.map((y, i) => `<tr>
        <td><code>${esc(y.kod || "*")}</code></td>
        <td>${esc([y.net ? `net:${y.net}` : "", y.ref ? `ref:${y.ref}` : "", y.baslik || ""].filter(Boolean).join(" · ") || "Tümü")}</td>
        <td>${esc(y.neden || "—")}</td>
        <td><button type="button" class="kucuk-btn tehlike" data-ysil="${i}">Geri Al</button></td>
      </tr>`).join("")
    }</tbody></table>` : `<p class="bos-gecmis">Bu kapsamda bastırılmış bulgu yok. Sağdaki bulgular listesinden herhangi bir bulguya "Bu kartta yoksay" diyerek ekleyebilirsiniz.</p>`}
    ${kartVar ? `<div class="yoksay-ekle-form">
      <h4>Yeni İstisna Ekle</h4>
      <div class="ayar-izgara">
        <label>Kural Kodu <input id="ykKod" placeholder="örn. DRC-KENAR"></label>
        <label>Net veya Parça <input id="ykNet" placeholder="örn. GND (isteğe bağlı)"></label>
      </div>
      <label>Gerekçe <input id="ykNeden" placeholder="Neden bilinçli olarak kabul edildi?"></label>
      <button type="button" class="ikincil" id="ykEkleBtn">+ İstisna Ekle</button>
    </div>` : `<p class="ayar-aciklama" style="margin-top:12px">Yeni istisna eklemek için soldan bir proje seçin.</p>`}
  </div>`;
}

function _yoksayOlaylariBagla(kok) {
  $$("button[data-ysil]", kok).forEach((b) => (b.onclick = async () => {
    const idx = +b.dataset.ysil;
    if (AY.veri && AY.veri.kart_id) {
      try {
        await api("/api/yoksay/sil", { id: AY.veri.kart_id, indeks: idx });
        bildir("İstisna kaldırıldı; yeniden denetleniyor…");
        await denetle(AY.veri.kart_id, true);
        await kartSec(AY.veri.kart_id, true);
        await ayarlarYukle();
      } catch (e) { bildir(e.message, true); }
    } else {
      AY.taslak.yoksay.splice(idx, 1);
      AY.degisiklik++; ayarlariCiz();
    }
  }));
  const btn = $("#ykEkleBtn", kok);
  if (btn) btn.onclick = async () => {
    const kod = $("#ykKod").value.trim(), net = $("#ykNet").value.trim(), neden = $("#ykNeden").value.trim();
    if (!kod && !net) return bildir("Kural kodu veya net adı girin.", true);
    try {
      await api("/api/yoksay", { id: AY.veri.kart_id, kod: kod || null, net: net || null, neden: neden || "Ayarlardan eklendi" });
      bildir("İstisna eklendi; yeniden denetleniyor…");
      await denetle(AY.veri.kart_id, true);
      await kartSec(AY.veri.kart_id, true);
      await ayarlarYukle();
    } catch (e) { bildir(e.message, true); }
  };
}

async function ayarlarKaydetCalistir() {
  const btn = $("#ayarKaydet");
  btn.disabled = true; btn.textContent = "Kaydediliyor…";
  try {
    const kid = AY.kapsam === "kart" ? (durum.secili && durum.secili !== SERBEST ? durum.secili : null) : null;
    await api("/api/ayarlar", { kapsam: AY.kapsam, id: kid, kurallar: AY.taslak });
    AY.degisiklik = 0;
    // Gerber ayarlarını localStorage ile de eşitle
    if (AY.taslak.gerber) {
      try {
        const g = AY.taslak.gerber;
        localStorage.setItem("boardaudit.gerberAyar", JSON.stringify({
          maske: g.maske_genisleme_mm, pasta: g.pasta_daraltma_mm, tented: g.tented_via,
          termal: g.termal_pasta_bol, yazi: g.serigrafi_yazi, ipc: g.ipc_ekle, kicadCli: g.kicad_cli_kullan,
        }));
      } catch {}
    }
    if (durum.secili && durum.secili !== SERBEST) {
      bildir("Kurallar kaydedildi; kart yeni kurallarla yeniden denetleniyor…");
      const v = await denetle(durum.secili, true);
      if (v) await kartSec(durum.secili, true);
    } else {
      bildir("Genel kurallar kaydedildi.");
    }
    await ayarlarYukle(AY.kapsam);
  } catch (e) { bildir(e.message, true); }
  finally { btn.disabled = false; btn.textContent = "Kaydet ve Yeniden Denetle"; }
}

function ayarlarOlaylariKur() {
  $$(".ayar-kapsam button").forEach((b) => (b.onclick = () => {
    if (b.disabled) return;
    AY.kapsam = b.dataset.kapsam;
    $$(".ayar-kapsam button").forEach((x) => x.setAttribute("aria-pressed", x === b ? "true" : "false"));
    ayarDurumGuncelle();
  }));
  const ara = $("#ayarAra");
  if (ara) ara.oninput = (e) => { AY.ara = e.target.value; ayarlariCiz(); };
  $("#ayarKaydet").onclick = ayarlarKaydetCalistir;
  $("#ayarSifirla").onclick = async () => {
    const ad = AY.kapsam === "kart" ? "bu kartın özel kuralları" : "genel web kuralları";
    if (!confirm(`${ad} sıfırlanıp varsayılan değerlere dönülsün mü?`)) return;
    try {
      const kid = AY.kapsam === "kart" ? durum.secili : null;
      await api("/api/ayarlar", { kapsam: AY.kapsam, id: kid, sifirla: true });
      bildir("Kurallar varsayılana sıfırlandı.");
      if (durum.secili && durum.secili !== SERBEST) {
        await denetle(durum.secili, true);
        await kartSec(durum.secili, true);
      }
      await ayarlarYukle(AY.kapsam);
    } catch (e) { bildir(e.message, true); }
  };
  $("#ayarJsonIndir").onclick = () => {
    if (!AY.taslak) return;
    const blob = new Blob([JSON.stringify(AY.taslak, null, 2)], { type: "application/json" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `boardaudit-kurallar-${AY.kapsam}.json`;
    a.click();
    URL.revokeObjectURL(a.href);
    bildir("Kurallar JSON olarak indirildi.");
  };
  $("#ayarJsonYukle").onchange = async (e) => {
    const f = e.target.files[0];
    e.target.value = "";
    if (!f) return;
    try {
      const j = JSON.parse(await f.text());
      if (!j || typeof j !== "object") throw new Error("Geçersiz JSON dosyası");
      _derinBirlestir(AY.taslak, j);
      AY.degisiklik++;
      ayarlariCiz();
      bildir("JSON kuralları forma yüklendi — uygulamak için Kaydet'e basın.");
    } catch (err) { bildir(err.message, true); }
  };
}

Object.assign(window, { ayarlarYukle, ayarlariCiz, ayarlarOlaylariKur });
ayarlarOlaylariKur();
