"""Dizgi (DFA), elektriksel kural (ERC) ve sinyal / güç bütünlüğü (SI / PI) denetimleri.

Rakip araçlardan (JLCDFM, NextPCB HQ DFM, Valor NPI, Altium / KiCad ERC, HyperLynx DRC, Flux / AllSpice /
Traceformer gibi şema inceleyiciler, Saturn PCB Toolkit) çıkarılan üretim, ERC ve SI/PI denetimleri:

DFA   via-in-pad, mezar taşı (tombstone) riski, aç termal / termalsiz THT pad, parça çakışması, ince adım
      (ENIG önerisi), kart kenarındaki MLCC (kırılma), alt yüzde ağır parça
ERC   bağlanmamış entegre pini, güç / GND pininin yanlış nete gitmesi, tek pinli net, benzer net adları,
      I2C pull-up, BOOT0 / NRST / EN gibi strap pinleri, LED akım direnci, TX–TX / RX–RX bağlantısı,
      çıkış–çıkış çakışması (pin türünden), direnç güç sınırı
SI/PI hızlı sinyalin dönüş yolu (komşu katmanda GND), kart kenarına yakın saat / RF izi, güç izinin akım
      kapasitesi (IPC-2221), via sayısı
"""
from __future__ import annotations

import math
import re
from collections import defaultdict

from . import parcalar as PC
from .denetimler import Bulgu, _kisalt

K_DFA = "Dizgi (DFA): JLCDFM, Valor NPI, NextPCB HQDFM"
K_ERC = "ERC: Altium / KiCad ERC, şema inceleme araçları"
K_SI = "SI/PI: HyperLynx DRC, IPC-2221"

GPIO_AD = re.compile(r"^(P[A-K]\d{1,2}|GPIO_?\d+|IO_?\d+|D\d+|A\d+|P\d_\d+|P\d\.\d+|PIO\d+)", re.I)
NC_AD = re.compile(r"^(N\.?C\.?|DNC|NC\d*|RESERVED|RSVD|RFU|N/C|NIC|DU)$", re.I)
GUC_AD = re.compile(r"^(VDD|VCC|AVDD|DVDD|VDDA|VDDIO|VDDQ|VBAT|VCCIO|VCCA|VIO|VDD_?\w*|VCC_?\w*)$", re.I)
GND_AD = re.compile(r"^(GND|VSS|AGND|DGND|PGND|VSSA|EP|EPAD|PAD|GND_?\w*|VSS_?\w*)$", re.I)


def _geo(T, C):
    g = getattr(C, "geo", None)
    if g is None:
        from .drc import Geometri
        g = C.geo = Geometri(T)
    return g


def _pg(p, T):
    from .drc import _pad_geom
    return _pad_geom(p, 1 if T.y_yukari else -1)


def _katman(T, yuz):
    s = [k for k, t in T.katmanlar if t == "sinyal"] or ["Top", "Bottom"]
    return s[0] if yuz == "T" else s[-1]


_YUKSEKLIK = [
    (r"0201", 0.35), (r"0402", 0.45), (r"0603", 0.55), (r"0805", 0.70), (r"1206", 0.85), (r"1210", 1.1), (r"2512", 1.0),
    (r"DFN|QFN|LGA|BGA|WLCSP", 0.9), (r"SOT[-_]?23|SC[-_]?70", 1.15), (r"SOT[-_]?223", 1.7), (r"SOIC|SOP|TSSOP|MSOP", 1.65),
    (r"LQFP|TQFP", 1.6), (r"USB[-_ ]?C|TYPE[-_ ]?C", 3.2), (r"MICRO[-_ ]?USB", 2.9), (r"U\.?FL|IPEX", 1.25),
    (r"SMA", 8.5), (r"PINHEADER|HEADER|JST|XT60|XT30|MOLEX", 7.5), (r"ELKO|ELECTROLYTIC|CP_Radial", 6.5),
    (r"SW|BUTTON|TACT", 2.5), (r"XTAL|CRYSTAL|HC49", 1.2), (r"IND|COIL|SHIELD", 3.0),
]


def tahmini_yukseklik(p):
    """Parçanın tahmini yüksekliği (mm): önce Height/Yukseklik parametresi, sonra kılıf tablosu."""
    h_prm = p.param("Height", "Yukseklik", "Yükseklik", "3D Height", "Max Height")
    if h_prm:
        m = re.search(r"(\d+(?:[.,]\d+)?)", h_prm)
        if m:
            v = float(m.group(1).replace(",", "."))
            if "mil" in h_prm.lower():
                v *= 0.0254
            if 0.05 <= v <= 150:
                return v
    metin = (p.kilif + " " + p.lib + " " + p.deger + " " + p.aciklama).upper()
    for desen, h in _YUKSEKLIK:
        if re.search(desen, metin):
            return h
    return 1.2


# =========================================================================== DFA
def dfa(T, C):
    if not T.pcb_var:
        return []
    try:
        import shapely
        from shapely.geometry import Point, box
        from shapely.strtree import STRtree
    except ImportError:
        return []
    D = C.K.get("dfa", {})
    out = []
    G = _geo(T, C)
    smd = [p for p in T.padler if p.delik <= 0 and p.ref and p.yuz in ("T", "B")]
    smd_g = [_pg(p, T) for p in smd]
    ok = [(p, g) for p, g in zip(smd, smd_g) if g is not None]

    # ---- via-in-pad
    if ok:
        agac = STRtree([g for _, g in ok])
        vip = []
        for v in T.vialar:
            for i in agac.query(Point(v.x, v.y), predicate="intersects"):
                p, g = ok[i]
                if g.buffer(-0.02).contains(Point(v.x, v.y).buffer(v.delik / 2)) or g.contains(Point(v.x, v.y)):
                    vip.append((v, p))
                    break
        termal = [(v, p) for v, p in vip if p.w * p.h >= 4.0]
        vip = [(v, p) for v, p in vip if p.w * p.h < 4.0]
        if termal:
            refs = sorted({p.ref for _, p in termal})
            out.append(Bulgu("bilgi", "DFA-TERMAL-VIA", f"{len(termal)} via büyük (termal / exposed) pad'in içinde",
                             "Exposed pad'deki termal via'lar bilinçli; açık kalırlarsa lehimi emer ve entegre altında boşluk "
                             "(void) olur. 0,3 mm ve altı delik ya da dolgulu via (POFV) seçin, pasta katmanını via'lardan "
                             "kaçırın. Parçalar: " + _kisalt(refs, 15) + ".", K_DFA, refs=refs,
                             konum=[(v.x, v.y, p.yuz) for v, p in termal[:12]]))
        if vip:
            refs = sorted({p.ref for _, p in vip})
            out.append(Bulgu("uyari", "DFA-VIA-PAD", f"{len(vip)} via SMD pad'in içinde (via-in-pad)",
                             "Dolgusuz via reflow'da lehimi emer: soğuk lehim, eğik ya da mezar taşı olmuş parça. JLCPCB'de "
                             "'via-in-pad' (epoksi dolgu + kaplama) ücretli seçenektir; seçilmeyecekse via'yı pad'in "
                             "dışına alın. Parçalar: " + _kisalt(refs, 15) + ".", K_DFA, refs=refs,
                             konum=[(v.x, v.y, p.yuz) for v, p in vip[:12]]))

    # ---- döküm / düzlem bağlantısı: mezar taşı, aç termal, termalsiz THT
    dokum = defaultdict(list)          # (katman, net) -> geometriler
    for o in G.objeler:
        if o.tur == "dokum" and o.net:
            dokum[(o.katman, o.net)].append(o.g)
    dokum = {k: shapely.union_all(v) for k, v in dokum.items()}

    def temas(p, g, katman):
        """pad çevresinin aynı netteki dökümle doğrudan temas eden oranı ve pad çevresindeki döküm oranı"""
        d = dokum.get((katman, p.net))
        if d is None or g is None:
            return None
        x0, y0, x1, y1 = g.bounds
        d = shapely.clip_by_rect(d, x0 - 1, y0 - 1, x1 + 1, y1 + 1)
        if d.is_empty:
            return None
        cevre = g.exterior
        L = cevre.length or 1
        bitisik = cevre.intersection(d.buffer(0.02)).length / L
        halka = g.buffer(0.8).difference(g.buffer(0.05))
        saran = halka.intersection(d).area / max(halka.area, 1e-9)
        return bitisik, saran

    mezar, ac = [], []
    for ref, prc in T.parcalar.items():
        t = C.tur.get(ref)
        if t not in ("direnc", "kondansator", "bobin", "ferrit", "led", "diyot"):
            continue
        pads = [(p, g) for p, g in ok if p.ref == ref]
        if len(pads) != 2:
            continue
        kod = PC.kilif_kodu(prc) or ""
        if kod and kod not in ("0201", "0402", "0603", "0805"):
            continue
        tm = [temas(p, g, _katman(T, p.yuz)) for p, g in pads]
        oran = [x[0] if x else 0.0 for x in tm]
        if max(oran) > D.get("mezar_dogrudan", 0.5) and min(oran) < D.get("mezar_karsi", 0.15) \
                and pads[0][0].net != pads[1][0].net:
            p = pads[0][0] if oran[0] > oran[1] else pads[1][0]
            mezar.append((ref, p))
    for p, g in ok:
        if not p.net:
            continue
        tm = temas(p, g, _katman(T, p.yuz))
        if tm and tm[1] > 0.6 and tm[0] < D.get("ac_termal", 0.06):
            ac.append(p)
    if mezar:
        out.append(Bulgu("uyari", "DFA-MEZAR", f"{len(mezar)} küçük pasifte mezar taşı (tombstone) riski",
                         "Bir pad'i dökümle doğrudan (termalsiz) birleşik, öbürü ince izle bağlı: reflow'da iki uç farklı "
                         "ısınır, parça ayağa kalkar. Döküm bağlantısını termal rahatlamalı (spoke) yapın ya da iki ucu "
                         "benzer bakırla besleyin. " + _kisalt(sorted(r for r, _ in mezar), 20) + ".", K_DFA,
                         refs=sorted(r for r, _ in mezar), konum=[(p.x, p.y, p.yuz) for _, p in mezar[:12]]))
    if ac:
        out.append(Bulgu("uyari", "DFA-AC-TERMAL", f"{len(ac)} pad dökümün içinde ama zayıf bağlı (aç termal)",
                         "Pad aynı netin dökümüyle çevrili, ama döküme bağlantısı çok az (0–1 kol): yüksek direnç, akımda "
                         "ısınma. Termal kol sayısını / genişliğini artırın. " + _kisalt(sorted({f'{p.ref}.{p.pin}' for p in ac}), 15) + ".",
                         K_DFA, refs=sorted({p.ref for p in ac}), konum=[(p.x, p.y, p.yuz) for p in ac[:12]]))
    # THT pad'in dökümle doğrudan birleşmesi (elle lehimlenmez)
    tht_d = []
    for p in T.padler:
        if p.delik <= 0 or not p.kaplamali or not p.net or not p.ref:
            continue
        g = _pg(p, T)
        for yz in ("T", "B"):
            tm = temas(p, g, _katman(T, yz))
            if tm and tm[0] > 0.7 and tm[1] > 0.5:
                tht_d.append(p)
                break
    if tht_d:
        out.append(Bulgu("bilgi", "DFA-TERMALSIZ-THT", f"{len(tht_d)} delikli pad dökümle termalsiz birleşik",
                         "Büyük döküme doğrudan bağlı delikli pad'i havya ısıtamaz, lehim deliğe çekilmez. Bilinçli "
                         "(yüksek akım) değilse bağlantı stilini termal rahatlamalı yapın. "
                         + _kisalt(sorted({f'{p.ref}.{p.pin}' for p in tht_d}), 15) + ".", K_DFA,
                         refs=sorted({p.ref for p in tht_d}), konum=[(p.x, p.y, "*") for p in tht_d[:12]]))

    # ---- parça çakışması (pad kapsayan kutular)
    kutular = []
    for ref in T.parcalar:
        ps = [p for p in T.padler if p.ref == ref]
        if not ps:
            continue
        yuz = "B" if all(p.yuz == "B" for p in ps) else "T" if all(p.yuz in ("T", "*") for p in ps) else "*"
        kk = [p.kutu() for p in ps]
        kutular.append((ref, yuz, box(min(k[0] for k in kk), min(k[1] for k in kk), max(k[2] for k in kk), max(k[3] for k in kk))))
    if kutular:
        agac = STRtree([k[2] for k in kutular])
        cakis = set()
        for i, (ra, ya, ga) in enumerate(kutular):
            for j in agac.query(ga, predicate="intersects"):
                if j <= i:
                    continue
                rb, yb, gb = kutular[j]
                if ya != yb and "*" not in (ya, yb):
                    continue
                ortak = ga.intersection(gb).area
                if ortak > 0.25 * min(ga.area, gb.area) and ortak > 0.05:
                    # biri öbürünün içinde ve pad'leri gerçekten iç içe mi
                    pa = [g for p, g in ok if p.ref == ra]
                    pb = [g for p, g in ok if p.ref == rb]
                    if pa and pb and shapely.union_all(pa).intersects(gb) and shapely.union_all(pb).intersects(ga):
                        cakis.add(tuple(sorted((ra, rb))))
        if cakis:
            out.append(Bulgu("uyari", "DFA-CAKISMA", f"{len(cakis)} parça çifti üst üste yerleşmiş",
                             "İki parçanın pad alanları iç içe: biri öbürünün altında kalıyor ya da yanlış yere taşınmış. "
                             + _kisalt(f"{a}–{b}" for a, b in sorted(cakis)) + ".", K_DFA,
                             refs=sorted({r for c in cakis for r in c}),
                             konum=[(T.parcalar[a].x, T.parcalar[a].y, T.parcalar[a].yuz) for a, b in sorted(cakis)[:12]
                                    if T.parcalar[a].x is not None]))

    # ---- ince adım (HASL düzgün değil -> ENIG)
    ince = []
    for ref, prc in T.parcalar.items():
        if C.tur.get(ref) not in ("entegre", "konnektor"):
            continue
        ps = [p for p in T.padler if p.ref == ref and p.delik <= 0]
        if len(ps) < 8:
            continue
        en = min((d for i, a in enumerate(ps) for b in ps[i + 1:i + 6]
                  if (d := math.hypot(a.x - b.x, a.y - b.y)) > 0.05), default=9)
        if en < D.get("ince_adim_mm", 0.5) + 1e-3:
            ince.append((ref, en))
    if ince:
        out.append(Bulgu("bilgi", "DFA-INCE-ADIM", f"{len(ince)} parçada {min(e for _, e in ince):.2f} mm adım: yüzey ENIG olmalı",
                         "0,5 mm ve altı adımda HASL yüzeyi düz değildir, pad'lerde lehim tümseği köprü yapar; siparişte "
                         "ENIG seçin. " + _kisalt(f"{r} ({e:.2f} mm)" for r, e in sorted(ince)) + ".", K_DFA,
                         refs=[r for r, _ in ince], olcum=f"{min(e for _, e in ince):.2f} mm"))

    # ---- kart kenarındaki seramik kondansatör (bükülmede çatlar)
    if G.kart is not None:
        sinir = G.kart.exterior
        mlcc = []
        for ref, prc in T.parcalar.items():
            if C.tur.get(ref) != "kondansator":
                continue
            bilgi = C.kond.get(ref) or {}
            if bilgi.get("dielektrik") in (None, "") and re.search(r"ELKO|ELECTROLYTIC|TANTAL|POLYMER", prc.metin(), re.I):
                continue
            ps = [p for p in T.padler if p.ref == ref]
            if len(ps) != 2:
                continue
            d = min(sinir.distance(Point(p.x, p.y)) - max(p.w, p.h) / 2 for p in ps)
            if d < D.get("mlcc_kenar_mm", 1.0):
                mlcc.append((ref, d, ps[0]))
        if mlcc:
            out.append(Bulgu("uyari", "DFA-MLCC-KENAR", f"{len(mlcc)} seramik kondansatör kart kenarına {D.get('mlcc_kenar_mm', 1.0)} mm'den yakın",
                             "Panelden ayırma (V-cut, mouse-bite) ve montajda kart eğilince MLCC çatlar, çoğu zaman kısa devre "
                             "yapar. Kenardan uzaklaştırın, uzun kenarını kesim çizgisine paralel yerleştirin (Murata). "
                             + _kisalt(f"{r} ({d:.2f} mm)" for r, d, _ in sorted(mlcc, key=lambda x: x[1])) + ".", K_DFA,
                             refs=[r for r, _, _ in mlcc], konum=[(p.x, p.y, p.yuz) for _, _, p in mlcc[:12]],
                             olcum=f"{max(min(d for _, d, _ in mlcc), 0):.2f} mm"))

    # ---- Pin-1 / polarite serigrafi işareti
    if T.serigrafi or T.yazilar:
        from shapely.geometry import LineString as _LS
        ser_g = {"T": [], "B": []}
        for yz, iz in T.serigrafi:
            pts = iz.noktalar()
            if len(pts) >= 2:
                ser_g[yz].append(_LS(pts))
        for yz_o in T.yazilar:
            if yz_o.metin.strip() in (".", "+", "-", "1", "*", "o", "O", "K", "A"):
                ser_g[yz_o.yuz].append(Point(yz_o.x, yz_o.y))
        ser_agac = {yz: STRtree(L) for yz, L in ser_g.items() if L}
        pol_eksik = []
        for ref, prc in T.parcalar.items():
            t = C.tur.get(ref)
            polar = t in ("diyot", "led") or (
                t == "kondansator" and re.search(r"ELKO|ELECTROLYTIC|TANTAL|POLAR|CP_", prc.metin(), re.I)
            )
            ps = T.padleri(ref)
            if t == "entegre" and len(ps) >= 6:
                polar = True
            if not polar or not ps:
                continue
            p1 = next((p for p in ps if p.pin.upper() in ("1", "K", "C", "A1")), ps[0])
            yz = "B" if prc.yuz == "B" else "T"
            if yz not in ser_agac:
                pol_eksik.append((ref, p1))
                continue
            yaricap = max(p1.w, p1.h) / 2.0 + 1.5
            if len(ser_agac[yz].query(Point(p1.x, p1.y).buffer(yaricap), predicate="intersects")) == 0:
                pol_eksik.append((ref, p1))
        if pol_eksik:
            out.append(Bulgu("bilgi", "DFA-POLARITE", f"{len(pol_eksik)} polarize parçada Pin-1/polarite işareti görünmüyor",
                             "Diyot, LED, polarize kondansatör ve entegrelerin Pin-1 / katot yanında serigrafi işareti "
                             "olması dizgi ve gözle kontrolde ters montajı önler: "
                             + _kisalt(sorted(r for r, _ in pol_eksik), 15) + ".", K_DFA,
                             refs=sorted(r for r, _ in pol_eksik), konum=[(p.x, p.y, p.yuz) for _, p in pol_eksik[:12]]))

    # ---- mekanik yükseklik zarfı (boardaudit.toml [yerlesim] yukseklik_ust/alt_max_mm)
    YK = C.K.get("yerlesim", {})
    h_ust = float(YK.get("yukseklik_ust_max_mm", 0.0) or 0.0)
    h_alt = float(YK.get("yukseklik_alt_max_mm", 0.0) or 0.0)
    if h_ust > 0 or h_alt > 0:
        asan = []
        for ref, prc in T.parcalar.items():
            if prc.x is None or C.tur.get(ref) in ("fiducial", "test", "delik"):
                continue
            lim = h_alt if prc.yuz == "B" else h_ust
            if lim <= 0:
                continue
            hh = tahmini_yukseklik(prc)
            if hh > lim + 1e-4:
                asan.append((ref, prc, hh, lim))
        if asan:
            out.append(Bulgu("uyari", "DFA-YUKSEKLIK", f"{len(asan)} parça mekanik yükseklik sınırını aşıyor",
                             "; ".join(f"{r} ({hh:.1f} > {lim:.1f} mm, {'alt' if p.yuz == 'B' else 'üst'})"
                                       for r, p, hh, lim in sorted(asan, key=lambda x: -x[2])[:12]) +
                             ". Kılıftan tahmin edildi; kesin yükseklik için parçada 'Height' parametresi verilebilir.",
                             K_DFA, refs=[r for r, _, _, _ in asan],
                             konum=[(p.x, p.y, p.yuz) for _, p, _, _ in asan[:12]],
                             olcum=f"{max(x[2] for x in asan):.1f} mm"))

    # ---- JLCDFM ek DFA kontrolleri: BGA, asimetrik pasif pad, yakın parça gövdeleri, teardrop
    bga_liste = []
    for ref, prc in T.parcalar.items():
        if C.tur.get(ref) != "entegre":
            continue
        ps = [p for p in T.padleri(ref) if p.delik <= 0]
        if len(ps) < 16:
            continue
        bga_ad = bool(re.search(r"BGA|WLCSP|FBGA|TFBGA|UFBGA", (prc.kilif + " " + prc.lib + " " + prc.aciklama), re.I))
        if not bga_ad:
            continue
        adim = min((math.hypot(a.x - b.x, a.y - b.y) for i, a in enumerate(ps)
                    for b in ps[i + 1:i + 12] if math.hypot(a.x - b.x, a.y - b.y) > 0.05), default=9.0)
        bga_liste.append((ref, prc, adim))
    if bga_liste:
        out.append(Bulgu("uyari" if any(a <= 0.505 for _, _, a in bga_liste) else "bilgi", "DFA-BGA",
                         f"{len(bga_liste)} BGA / WLCSP kılıfı (en küçük adım {min(a for _, _, a in bga_liste):.2f} mm)",
                         "; ".join(f"{r} ({a:.2f} mm)" for r, _, a in bga_liste[:8]) +
                         ". 0,5 mm ve altı BGA'larda ENIG yüzey, 0,20 mm altı veya POFV (via-in-pad) ve X-ray kontrol gerekir.",
                         K_DFA, refs=[r for r, _, _ in bga_liste],
                         konum=[(p.x, p.y, p.yuz) for _, p, _ in bga_liste if p.x is not None][:8],
                         olcum=f"{min(a for _, _, a in bga_liste):.2f} mm"))

    asim = []
    for ref, prc in T.parcalar.items():
        if C.tur.get(ref) not in ("direnc", "kondansator", "bobin", "ferrit", "led", "diyot"):
            continue
        kod = PC.kilif_kodu(prc) or ""
        if kod not in ("0201", "0402", "0603"):
            continue
        ps = [p for p in T.padleri(ref) if p.delik <= 0 and p.w > 0 and p.h > 0]
        if len(ps) != 2:
            continue
        a1, a2 = ps[0].w * ps[0].h, ps[1].w * ps[1].h
        oran = max(a1, a2) / max(min(a1, a2), 1e-6)
        if oran > 1.25:
            asim.append((ref, prc, oran))
    if asim:
        out.append(Bulgu("uyari", "DFA-ASIMETRIK-PAD", f"{len(asim)} küçük pasifte asimetrik pad boyutu",
                         _kisalt(f"{r} ({o:.2f}×)" for r, _, o in asim) +
                         ". İki padin alanı %25'ten fazla farklıysa reflow'da mezar taşı (tombstone) ve kayma oluşur.",
                         K_DFA, refs=[r for r, _, _ in asim],
                         konum=[(p.x, p.y, p.yuz) for _, p, _ in asim if p.x is not None][:10]))

    # Yakın SMD parça aralığı (çakışma değil, < 0,20 mm dar nozul/köprü boşluğu)
    if kutular:
        agac_k = STRtree([k[2] for k in kutular])
        yakin_p = set()
        sinir_p = float(D.get("parca_aralik_min_mm", 0.20))
        for i, (ra, ya, ga) in enumerate(kutular):
            if ya == "*":
                continue
            for j in agac_k.query(ga, predicate="dwithin", distance=sinir_p):
                if j <= i:
                    continue
                rb, yb, gb = kutular[j]
                if ya != yb or ga.intersects(gb):
                    continue
                d_k = ga.distance(gb)
                if 0 < d_k < sinir_p:
                    yakin_p.add((min(ra, rb), max(ra, rb), round(d_k, 3)))
        if yakin_p:
            sirali_y = sorted(yakin_p, key=lambda x: x[2])
            out.append(Bulgu("uyari", "DFA-PARCA-ARALIK", f"{len(sirali_y)} parça çifti birbirine {sinir_p:.2f} mm'den yakın",
                             _kisalt(f"{a}–{b} ({d:.2f} mm)" for a, b, d in sirali_y) +
                             ". SMD dizgi nozulu çarpışması ve lehim köprüsü riski.", K_DFA,
                             refs=sorted({x for a, b, _ in sirali_y for x in (a, b)})[:25],
                             konum=[(T.parcalar[a].x, T.parcalar[a].y, T.parcalar[a].yuz) for a, _, _ in sirali_y[:10]
                                    if T.parcalar[a].x is not None], olcum=f"{sirali_y[0][2]:.2f} mm"))

    # İnce iz -> büyük PTH / via geçişinde teardrop önerisi
    ince_iz = [i for i in T.izler if 0 < i.w <= 0.15 + 1e-4]
    if ince_iz:
        buyuk_delik = [(p.x, p.y, p.delik, p.net, f"{p.ref}.{p.pin}" if p.ref else "pad")
                       for p in T.padler if p.delik >= 0.8 and p.kaplamali]
        if buyuk_delik:
            bd_pts = [Point(x, y) for x, y, *_ in buyuk_delik]
            bd_agac = STRtree(bd_pts)
            td_say = set()
            for i in ince_iz:
                for pt_xy in ((i.x1, i.y1), (i.x2, i.y2)):
                    for idx in bd_agac.query(Point(*pt_xy), predicate="dwithin", distance=0.25):
                        if buyuk_delik[idx][3] == i.net:
                            td_say.add(buyuk_delik[idx][4])
            if td_say:
                out.append(Bulgu("bilgi", "DFA-TEARDROP", f"{len(td_say)} büyük delikli pad'e ≤ 0,15 mm ince iz giriyor",
                                 "Matkap kaçıklığında ince izin pad birleşiminden kopmaması için damla (teardrop) eklenmesi önerilir: "
                                 + _kisalt(sorted(td_say), 12) + ".", K_DFA))
    return out


# =========================================================================== ERC
def _norm_ad(n):
    s = n.upper().lstrip("+/\\")
    s = re.sub(r"(\d)\.(\d+)V", r"\1V\2", s)
    return re.sub(r"[^A-Z0-9]", "", s)


def erc(T, C):
    out = []
    netler = C.netler
    pn = {ref: T.pad_netleri(ref) for ref in T.parcalar}
    D = C.K.get("erc", {})

    # ---- bağlanmamış entegre pinleri
    bos_onemli, bos_gpio = defaultdict(list), defaultdict(int)
    for ref, prc in T.parcalar.items():
        if C.tur.get(ref) != "entegre" or not prc.pinler:
            continue
        for pin, net in pn.get(ref, {}).items():
            if net:
                continue
            ad = (prc.pinler.get(pin) or "").strip()
            if pin in prc.nc_pinler or NC_AD.match(ad) or prc.pin_tur.get(pin) == "bagsiz":
                continue
            if not ad:
                continue
            if GPIO_AD.match(ad):
                bos_gpio[ref] += 1
            else:
                bos_onemli[ref].append(ad)
    if bos_onemli:
        out.append(Bulgu("uyari", "ERC-BOS-PIN", f"{sum(len(v) for v in bos_onemli.values())} entegre pini bağlı değil",
                         "GPIO dışındaki (besleme, referans, yapılandırma, analog) pinler boşta ve şemada 'bağlanmayacak' "
                         "(No ERC / X) işareti yok: " + "; ".join(f"{r}: {_kisalt(v, 8)}" for r, v in sorted(bos_onemli.items())) + ".",
                         K_ERC, refs=sorted(bos_onemli),
                         konum=[c for r in sorted(bos_onemli) for c in C.konum(r)][:12]))
    if bos_gpio:
        out.append(Bulgu("bilgi", "ERC-BOS-GPIO", f"{sum(bos_gpio.values())} boş GPIO",
                         ", ".join(f"{r}: {n}" for r, n in sorted(bos_gpio.items())) +
                         ". Kullanılmayan GPIO'yu yazılımda analog giriş ya da çıkış-düşük yapın (yüzen giriş akım çeker).",
                         K_ERC, refs=sorted(bos_gpio)))

    # ---- güç / GND pinleri
    yanlis = []
    for ref, prc in T.parcalar.items():
        if C.tur.get(ref) != "entegre":
            continue
        for pin, net in pn.get(ref, {}).items():
            ad = (prc.pinler.get(pin) or "").replace(" ", "")
            if not ad or not net:
                if ad and GUC_AD.match(ad) and not GND_AD.match(ad) and pin not in prc.nc_pinler and not net:
                    yanlis.append((ref, ad, "bağlı değil"))
                continue
            if GUC_AD.match(ad) and not re.match(r"^VSS|^GND", ad, re.I) and PC.gnd_mu(net):
                yanlis.append((ref, ad, f"GND'ye ({net}) bağlı"))
            elif re.match(r"^(GND|VSS|AGND|DGND|PGND|VSSA)\d*$", ad, re.I) and not PC.gnd_mu(net) \
                    and not any(PC.gnd_mu(a) or re.search(r"BAT_?(N|NEG|MINUS)|BAT-|^B-$|NEG|VSS", a, re.I)
                                for a in C.adlar(net)):
                yanlis.append((ref, ad, f"GND dışı nete ({net}) bağlı"))
    if yanlis:
        out.append(Bulgu("hata", "ERC-GUC-PIN", f"{len(yanlis)} besleme / GND pini yanlış bağlı",
                         "; ".join(f"{r} {a} {n}" for r, a, n in yanlis[:20]) + ". Besleme pini GND'ye ya da boşta, GND pini "
                         "başka nete gidiyorsa entegre çalışmaz ya da yanar.", K_ERC, refs=sorted({r for r, _, _ in yanlis}),
                         konum=[c for r in sorted({r for r, _, _ in yanlis}) for c in C.konum(r)][:12]))

    # ---- tek pinli netler
    tek, tek_gpio = [], []
    for n, uc in netler.items():
        if not n or len(uc) != 1:
            continue
        r, pin = uc[0]
        if C.tur.get(r) in ("test", "fiducial", "delik") or re.match(r"^(TP|MH|H|FID)\d", r):
            continue
        ad = (T.parcalar[r].pinler.get(pin) or "") if r in T.parcalar else ""
        if C.tur.get(r) == "entegre" and GPIO_AD.match(ad):
            tek_gpio.append((n, r, pin))
            continue
        tek.append((n, r, pin))
    if tek_gpio:
        out.append(Bulgu("bilgi", "ERC-ETIKETLI-GPIO", f"{len(tek_gpio)} GPIO etiketli ama başka yere gitmiyor",
                         "Net etiketi konmuş ama netin tek pini MCU'da: ileride kullanılmak üzere bırakılmış olabilir; "
                         "kullanılması gerekiyordu ise bağlantı eksik. " + _kisalt(f"{n} ({r}.{p})" for n, r, p in sorted(tek_gpio)) + ".",
                         K_ERC, refs=sorted({r for _, r, _ in tek_gpio})))
    if tek:
        out.append(Bulgu("uyari", "ERC-TEK-PIN", f"{len(tek)} netin tek bağlantısı var",
                         "Netin yalnız bir pini var: net etiketi yanlış yazılmış, bağlantı unutulmuş ya da kopuk. "
                         + _kisalt(f"{n} ({r}.{p})" for n, r, p in sorted(tek)) + ".", K_ERC,
                         refs=sorted({r for _, r, _ in tek}),
                         konum=[c for _, r, _ in tek[:12] for c in C.konum(r)]))

    # ---- benzer net adları (yazım farkıyla bölünmüş net)
    gruplar = defaultdict(set)
    for n in netler:
        if n and not re.match(r"^(Net|N\$|unconnected)", n, re.I):
            gruplar[_norm_ad(n)].add(n)
    benzer = [sorted(v) for k, v in gruplar.items() if len(v) > 1 and k]
    if benzer:
        out.append(Bulgu("uyari", "ERC-NET-ADI", f"{len(benzer)} grup benzer adlı ayrı net",
                         "Yalnız büyük-küçük harf, '+', '_' ya da '3.3V'/'3V3' yazımıyla ayrılan netler birbirine bağlı değil: "
                         + "; ".join(" / ".join(g) for g in benzer[:12]) + ". Aynı net olmaları gerekiyorsa adları eşitleyin.",
                         K_ERC))

    # ---- I2C pull-up
    i2c = [n for n in netler if n and any(re.search(r"(^|[_/])(I2C\d?_)?(SDA|SCL)\d*($|[_/])", a, re.I) for a in C.adlar(n))]
    eksik = []
    for n in i2c:
        var = False
        for r, _ in netler.get(n, []):
            if C.tur.get(r) == "direnc":
                uc = C.iki_uc(r)
                if uc and any(x and x != n and (C.guc_mu(x) or PC.addan_gerilim(x) is not None) for x in uc):
                    var = True
                    break
        if not var:
            eksik.append(n)
    if eksik:
        out.append(Bulgu("uyari", "ERC-I2C-PULLUP", f"{len(eksik)} I2C hattında pull-up yok",
                         "SDA / SCL açık-akaçlı (open-drain): besleme hattına 2,2–4,7 kΩ pull-up olmadan bus çalışmaz "
                         "(MCU'nun iç pull-up'ı ~40 kΩ, yetersiz). Pull-up başka kartta / modülde ise bunu yok sayın: "
                         + ", ".join(sorted(eksik)) + ".", K_ERC, net=eksik[0]))

    # ---- strap pinleri: BOOT0, NRST, EN
    strap = []
    for ref, prc in T.parcalar.items():
        if C.tur.get(ref) != "entegre":
            continue
        for pin, ad in prc.pinler.items():
            a = (ad or "").replace(" ", "").upper()
            if not re.match(r"^(BOOT0|BOOT|NRST|RESET|RST|NRESET|EN|CHIP_?EN|CE|PDN|SHDN|NSHDN)$", a):
                continue
            net = pn.get(ref, {}).get(pin)
            if pin in prc.nc_pinler:
                continue
            if not net:
                if a.startswith("BOOT") or a in ("EN", "CHIP_EN", "CE", "SHDN", "NSHDN", "PDN"):
                    strap.append(("hata", ref, a, "boşta: açılışta durumu belirsiz"))
                continue
            uc = netler.get(net, [])
            diger = [(r, p) for r, p in uc if r != ref]
            if PC.gnd_mu(net) or C.guc_mu(net):
                continue
            if not diger:
                strap.append(("hata" if a.startswith("BOOT") else "uyari", ref, a, f"{net} netinde başka bağlantı yok"))
                continue
            turler = {C.tur.get(r) for r, _ in diger}
            if a.startswith("BOOT") and "direnc" not in turler:
                strap.append(("uyari", ref, a, "pull-down direnci yok (doğrudan anahtar / başlık)"))
            if a in ("NRST", "RESET", "NRESET", "RST") and "kondansator" not in turler:
                strap.append(("bilgi", ref, a, "100 nF kondansatör yok (gürültüde istemsiz reset)"))
    for sev in ("hata", "uyari", "bilgi"):
        s = [x for x in strap if x[0] == sev]
        if s:
            out.append(Bulgu(sev, "ERC-STRAP", f"{len(s)} açılış / reset pininde sorun",
                             "; ".join(f"{r} {a}: {m}" for _, r, a, m in s) + ". Açılış (BOOT0, EN) pinleri tanımlı bir "
                             "seviyeye dirençle çekilmeli, reset pininde 100 nF önerilir.", K_ERC,
                             refs=sorted({r for _, r, _, _ in s}), konum=[c for r in sorted({x[1] for x in s}) for c in C.konum(r)][:8]))

    # ---- LED akım direnci
    dirençsiz = []
    for ref in T.parcalar:
        if C.tur.get(ref) != "led":
            continue
        uc = C.iki_uc(ref)
        if not uc or None in uc:
            continue
        sert = [n for n in uc if C.guc_mu(n) or PC.gnd_mu(n)]       # besleme ya da GND: seri eleman olamaz
        if len(sert) == 2 and any(C.guc_mu(n) for n in uc):
            dirençsiz.append(ref)                                     # LED doğrudan besleme ile GND arasında
            continue
        if len(sert) != 1:
            continue
        ara = next(n for n in uc if n not in sert)
        diger = [r for r, _ in netler.get(ara, []) if r != ref]
        if diger and all(C.tur.get(r) == "led" for r in diger):
            continue                                                  # seri LED zinciri: sonraki LED'e bakılır
        if diger and not any(C.tur.get(r) in ("direnc", "transistor", "entegre", "ferrit", "bobin") for r in diger):
            dirençsiz.append(ref)
    if dirençsiz:
        out.append(Bulgu("hata", "ERC-LED-DIRENC", f"{len(dirençsiz)} LED akım sınırlama dirençsiz",
                         "LED doğrudan besleme ile GND / başka nete bağlı, iki ucunda da direnç ya da sürücü yok: LED yanar. "
                         + ", ".join(sorted(dirençsiz)) + ".", K_ERC, refs=sorted(dirençsiz),
                         konum=[c for r in sorted(dirençsiz) for c in C.konum(r)][:12]))

    # ---- TX–TX / RX–RX
    capraz = []
    for n, uc in netler.items():
        tx, rx = set(), set()
        for r, pin in uc:
            if C.tur.get(r) != "entegre":
                continue
            ad = (T.parcalar[r].pinler.get(pin) or "").upper()
            if re.search(r"(^|[_/])(U?S?ART\d*_)?TXD?\d*($|[_/])", ad):
                tx.add(r)
            elif re.search(r"(^|[_/])(U?S?ART\d*_)?RXD?\d*($|[_/])", ad):
                rx.add(r)
        if len(tx) >= 2:
            capraz.append((n, "TX", sorted(tx)))
        if len(rx) >= 2:
            capraz.append((n, "RX", sorted(rx)))
    if capraz:
        out.append(Bulgu("uyari", "ERC-UART-YON", f"{len(capraz)} UART hattında aynı yönlü pinler birleşmiş",
                         "; ".join(f"{n}: {'–'.join(r)} ({y}–{y})" for n, y, r in capraz) +
                         ". UART'ta bir tarafın TX'i öbürünün RX'ine gider; bazı modüller pin adını kendi tarafından değil "
                         "karşı taraftan verir, datasheet'ten doğrulayın.", K_ERC, refs=sorted({x for _, _, r in capraz for x in r})))

    # ---- pin türü çakışması
    cakisma, surucusuz = [], []
    for n, uc in netler.items():
        turler = [(r, p, T.parcalar[r].pin_tur.get(p)) for r, p in uc if r in T.parcalar]
        cikis = [(r, p) for r, p, t in turler if t in ("cikis", "guc_cikis")]
        if len({r for r, _ in cikis}) >= 2 and not PC.gnd_mu(n):
            cakisma.append((n, cikis))
        bilinen = [t for _, _, t in turler if t]
        if bilinen and len(bilinen) == len(turler) and all(t == "giris" for t in bilinen) and len(turler) >= 1:
            surucusuz.append(n)
    if cakisma:
        out.append(Bulgu("hata", "ERC-CIKIS-CAKISMA", f"{len(cakisma)} nette iki çıkış birbirine bağlı",
                         "; ".join(f"{n}: " + ", ".join(f"{r}.{p}" for r, p in c) for n, c in cakisma[:10]) +
                         ". İki itme-çekme (push-pull) çıkış aynı nette çatışır.", K_ERC))
    if surucusuz:
        out.append(Bulgu("uyari", "ERC-SURUCUSUZ", f"{len(surucusuz)} netin yalnız girişleri var",
                         "Netteki bütün pinler giriş: süren yok, giriş yüzer. " + _kisalt(sorted(surucusuz)) + ".", K_ERC))

    # ---- direnç güç sınırı (iki ucu bilinen gerilimde)
    guc_siniri = {"0201": 0.05, "0402": 0.0625, "0603": 0.1, "0805": 0.125, "1206": 0.25, "1210": 0.5, "2010": 0.75, "2512": 1.0}
    asiri = []
    for ref, prc in T.parcalar.items():
        if C.tur.get(ref) != "direnc":
            continue
        R = PC.deger_ayir(prc.deger)
        uc = C.iki_uc(ref)
        if not R or R <= 0 or not uc or None in uc:
            continue
        va, vb = C.V.get(uc[0]), C.V.get(uc[1])
        if PC.gnd_mu(uc[0]):
            va = (0, 0)
        if PC.gnd_mu(uc[1]):
            vb = (0, 0)
        if not va or not vb:
            continue
        dv = max(abs(va[1] - vb[0]), abs(vb[1] - va[0]))
        P = dv * dv / R
        sinir = guc_siniri.get(PC.kilif_kodu(prc) or "", 0.1)
        if P > D.get("direnc_guc_pay", 0.5) * sinir:
            asiri.append((ref, P, sinir))
    if asiri:
        out.append(Bulgu("uyari", "ERC-DIRENC-GUC", f"{len(asiri)} direnç anma gücünün yarısını aşıyor",
                         "; ".join(f"{r}: {P * 1000:.0f} mW / {s * 1000:.0f} mW" for r, P, s in asiri) +
                         ". İki ucundaki net geriliminden en kötü durum; büyük kılıf seçin ya da değeri artırın.", K_ERC,
                         refs=[r for r, _, _ in asiri]))
    return out


# =========================================================================== SI / PI
HIZLI = re.compile(r"USB_?D[PMN+\-]|^D[PMN+\-]$|(^|_)(SCK|SCLK|SPI\d?_SCK|CLK|MCLK|BCLK|SDIO_?CK|SD_?CLK|QSPI_?CLK|ETH|RMII|"
                   r"XTAL|OSC|HSE|LSE)", re.I)


def si(T, C):
    if not T.pcb_var:
        return []
    try:
        import shapely
        from shapely.geometry import LineString, Point
    except ImportError:
        return []
    D = C.K.get("si", {})
    out = []
    G = _geo(T, C)
    sira = [k for k, t in T.katmanlar]
    hizli = {n for n in set(C.netler) | set(C.iz) if n and (any(HIZLI.search(a) for a in C.adlar(n)) or n in C.kristal_netleri)}
    # ---- dönüş yolu: hızlı izin komşu katmanında GND bakırı
    gnd_kat = defaultdict(list)
    for o in G.objeler:
        if o.net and PC.gnd_mu(o.net) and o.tur in ("dokum", "iz", "fp", "pad", "via", "pth"):
            gnd_kat[o.katman].append(o.g)
    tam = {b.katman for b in T.bolgeler if not b.dokum and not b.nokta and PC.gnd_mu(b.net or "")}
    gnd_kat = {k: shapely.union_all(v) for k, v in gnd_kat.items()}
    acik = defaultdict(float)
    yer = defaultdict(list)
    for i in T.izler:
        if i.net not in hizli or i.katman not in sira:
            continue
        k = sira.index(i.katman)
        komsu = [sira[j] for j in (k - 1, k + 1) if 0 <= j < len(sira)]
        if not komsu or any(L in tam for L in komsu):
            continue
        cizgi = LineString(i.noktalar()) if len(i.noktalar()) > 1 else None
        if cizgi is None or cizgi.length == 0:
            continue
        en_iyi = min((cizgi.difference(gnd_kat[L]).length if L in gnd_kat else cizgi.length) for L in komsu)
        if en_iyi > 0.3:
            acik[i.net] += en_iyi
            yer[i.net].append(((i.x1 + i.x2) / 2, (i.y1 + i.y2) / 2, i.katman))
    kotu = {n: v for n, v in acik.items() if v > D.get("donus_bosluk_mm", 1.0)}
    if kotu:
        out.append(Bulgu("uyari", "SI-DONUS-YOLU", f"{len(kotu)} hızlı sinyalin altında GND yok",
                         "Saat, USB, SPI / SDIO saati ve kristal izlerinin komşu katmanında kesintisiz GND olmalı; boşluk "
                         "ya da bölünmüş döküm üstünden geçen iz dönüş akımını dolaştırır (EMI, sinyal bozulması). "
                         + _kisalt(f"{n} (~{v:.1f} mm)" for n, v in sorted(kotu.items(), key=lambda x: -x[1])) + ".", K_SI,
                         net=max(kotu, key=kotu.get), konum=[c for n in kotu for c in yer[n][:3]][:12]))
    # ---- kenara yakın hızlı iz
    if G.kart is not None:
        sinir = G.kart.exterior
        esik = D.get("kenar_mm", 1.0)
        kenar = defaultdict(list)
        for i in T.izler:
            if i.net in hizli or i.net in C.rf_netleri:
                pts = i.noktalar()
                d = min(sinir.distance(Point(p)) for p in pts) - i.w / 2
                if d < esik:
                    kenar[i.net].append((pts[0][0], pts[0][1], i.katman, d))
        if kenar:
            out.append(Bulgu("uyari", "SI-KENAR", f"{len(kenar)} saat / RF / USB izi kart kenarına {esik} mm'den yakın",
                             "Kenardaki hızlı iz dönüş akımı için GND kenarını kaybeder ve yayın yapar (EMI). İçeri alın ya "
                             "da kenara GND via çiti koyun. " + _kisalt(sorted(kenar)) + ".", K_SI,
                             konum=[c[:3] for v in kenar.values() for c in v[:2]][:12],
                             olcum=f"{max(min(c[3] for v in kenar.values() for c in v), 0):.2f} mm"))
    # ---- güç izinin akım kapasitesi (IPC-2221, 1 oz, ΔT 10 °C)
    dT = D.get("sicaklik_artisi_c", 10)
    oz = D.get("bakir_oz", 1.0)
    dis = {sira[0], sira[-1]} if sira else set()

    def kapasite(w, katman):
        alan_mil2 = (w / 0.0254) * (1.378 * oz)
        k = 0.048 if katman in dis else 0.024
        return k * dT ** 0.44 * alan_mil2 ** 0.725

    akimlar = C.K.get("akim", {}).get("net", [])
    tablo, yetmez = [], []
    for n in sorted(C.netler):
        if not n or not C.guc_mu(n) or PC.gnd_mu(n):
            continue
        iz = [i for i in C.iz.get(n, []) if i.uzunluk > 0.5]
        if not iz:
            continue
        en = min(iz, key=lambda i: kapasite(i.w, i.katman))
        cap = kapasite(en.w, en.katman)
        tablo.append(f"{n} {en.w:.2f} mm → {cap:.1f} A")
        for a in akimlar:
            if any(re.search(a["desen"], x, re.I) for x in C.adlar(n)) and cap < a["akim_a"]:
                yetmez.append((n, en, cap, a["akim_a"]))
                break
    if tablo:
        out.append(Bulgu("bilgi", "PI-AKIM", "Güç netlerinin en dar izi ve taşıyabileceği akım",
                         "; ".join(tablo) + f". IPC-2221, {oz:g} oz, sıcaklık artışı {dT} °C; iç katmanda yarıya düşer.", K_SI))
    if yetmez:
        out.append(Bulgu("uyari", "PI-AKIM-YETERSIZ", f"{len(yetmez)} güç netinde iz beklenen akımı taşımıyor",
                         "; ".join(f"{n}: en dar {e.w:.2f} mm ({c:.1f} A), beklenen {a:g} A" for n, e, c, a in yetmez) +
                         ". İzi genişletin ya da dökümle besleyin; beklenen akımlar [[akim.net]] eşiklerinden.", K_SI,
                         net=yetmez[0][0], konum=[((e.x1 + e.x2) / 2, (e.y1 + e.y2) / 2, e.katman) for _, e, _, _ in yetmez]))
    # ---- güç netinde katman değişimi için via sayısı (her via ~1 A, 0,3 mm delik)
    via_az = []
    for a in akimlar:
        for n in C.netler:
            if not n or not any(re.search(a["desen"], x, re.I) for x in C.adlar(n)):
                continue
            v = C.via.get(n, [])
            if v and len(v) < math.ceil(a["akim_a"] / D.get("via_akim_a", 1.0)):
                via_az.append((n, len(v), a["akim_a"]))
    if via_az:
        out.append(Bulgu("bilgi", "PI-VIA", f"{len(via_az)} güç netinde via az",
                         "; ".join(f"{n}: {k} via, {a:g} A" for n, k, a in via_az) +
                         ". Katman değiştiren akım yolu için yaklaşık 1 A / via (0,3 mm delik) hesaplayın.", K_SI))
    return out
