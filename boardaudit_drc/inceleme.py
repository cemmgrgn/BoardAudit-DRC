"""Tasarım incelemesi: rakip araçlardaki (AllSpice DRCY, Traceformer, CADY, Flux, Polar Si8000, Saturn PCB,
Valor NPI) maddelerden veriden hesaplanabilenler.

SI-EMPEDANS     RF izinin mikroşerit empedansı (IPC-2141, katman yığınından h ve Er) ve USB çiftinin farksal
                empedansı
SI-FARK-CIFT    USB D+ / D− çiftinin birbirinden ayrı yürüdüğü boy
ERC-SEVIYE      farklı besleme gerilimli iki entegreyi doğrudan bağlayan sinyal (5 V çıkış -> 3,3 V giriş)
ERC-GERI-BESLEME ayarlı regülatörün FB bölücüsünden hesaplanan çıkış ile çıkış netinin adındaki gerilim
ERC-KRISTAL-YUK yük kondansatörlerinden kristalin gördüğü yük ile kristalin CL değeri
ERC-TERS-KUTUP  batarya / giriş konnektöründen sonra ters kutup koruması (diyot, MOSFET, sigorta) yok
DFA-FIDUCIAL    fiducial çevresinde bakır, yüz başına fiducial sayısı
DFA-TEST-NOKTASI test noktası pad boyu ve aralığı (prob)
"""
from __future__ import annotations

import math
import re

from . import parcalar as PC
from .denetimler import Bulgu, _kisalt

K_SI = "SI: IPC-2141 / Polar Si8000, HyperLynx DRC"
K_ERC = "Tasarım incelemesi: AllSpice DRCY, Traceformer, CADY"
K_DFA = "Dizgi (DFA): JLCPCB / Valor NPI"

# ayarlı regülatörlerin referans gerilimi (datasheet)
VREF = [                                   # ilk eşleşen kullanılır: özel parça numaraları önce, aileler sonra
    (r"TPS6380\d|TPS6302\d|TPS6300\d|TPS6303\d", 0.5),
    (r"TPS6108[89]|TPS61178", 1.212),
    (r"TPS6102[2-4]|TPS61023", 0.595),
    (r"TPS6123[0-9]", 0.6),
    (r"TPS5430|TPS5450|TPS5410", 1.221),
    (r"LMR14\d{3}|LM2675|LM2672", 1.21),
    (r"LM317|LM1117|AMS1117-?ADJ|LD1117.*ADJ|XL6009|XL4015|XL4016|AP3012|LM2596.*ADJ|LM2576.*ADJ|MC34063|LT1086|"
     r"XC6206.*ADJ|TLV1117.*ADJ", 1.25),
    (r"MP1584|MP2307|MP2315|MP1495|MP2359|MP1470|MP2451|AP63\d{2}|TPS54\d{3}|RT8\d{3}", 0.8),
    (r"MT3608|TPS62\d{3}|TLV62\d{3}|SY80\d{2}|SY81\d{2}|AP3015|ME3116|RT9013", 0.6),
]
SEVIYE_CEVIRICI = re.compile(r"TXS0|TXB0|LSF0|PCA9306|NTB0|74LVC1T45|74LVC2T45|74AXC|SN74LV1T|74HCT|74AHCT|"
                             r"TCA9406|GTL2003|FXMA", re.I)
GUC_PIN = re.compile(r"^(VDD|VCC|VDDIO|VCCIO|VIO|DVDD|VDD_?IO|VDDD|VCC_?IO|VDD\d?)$", re.I)


def _z0_mikroserit(w, h, t, er):
    """Yüzey mikroşerit empedansı: w/h <= 2 için IPC-2141, geniş izlerde (w/h > 2) Hammerstad-Jensen."""
    if h <= 0 or w <= 0 or er <= 0:
        return None
    u = w / h
    if u <= 2.0:
        oran = 5.98 * h / (0.8 * w + max(t, 0.0))
        if oran > 1.0:
            return 87.0 / math.sqrt(er + 1.41) * math.log(oran)
    # Geniş iz (Hammerstad-Jensen 1980, u > 2)
    e_eff = (er + 1.0) / 2.0 + (er - 1.0) / 2.0 * (1.0 + 12.0 / u) ** -0.5
    return (120.0 * math.pi) / (math.sqrt(e_eff) * (u + 1.393 + 0.667 * math.log(u + 1.444)))


def _eliptik_oran(k):
    """K(k) / K'(k) Hilberg yaklaşımı (0 < k < 1)."""
    k = min(max(k, 1e-9), 1.0 - 1e-9)
    if k <= 1.0 / math.sqrt(2.0):
        kp = math.sqrt(max(1.0 - k * k, 1e-12))
        s = math.sqrt(kp)
        return math.pi / math.log(2.0 * (1.0 + s) / max(1.0 - s, 1e-12))
    s = math.sqrt(k)
    return math.log(2.0 * (1.0 + s) / max(1.0 - s, 1e-12)) / math.pi


def _z0_cpwg(w, g, h, t, er):
    """Eş düzlemli dalga kılavuzu (CPWG: w iz genişliği, g GND döküm boşluğu, h dielektrik)."""
    if w <= 0 or g <= 0 or h <= 0 or er <= 0:
        return None
    k0 = w / (w + 2.0 * g)
    k1 = math.tanh(math.pi * w / (4.0 * h)) / max(math.tanh(math.pi * (w + 2.0 * g) / (4.0 * h)), 1e-12)
    q0, q1 = _eliptik_oran(k0), _eliptik_oran(k1)
    if q0 <= 0 or q1 <= 0:
        return None
    e_eff = (1.0 + er * q1 / q0) / (1.0 + q1 / q0)
    return (60.0 * math.pi) / (math.sqrt(e_eff) * (q0 + q1))


def _z0_serit(w, b, t, er):
    """IPC-2141 simetrik şerit hat (iç katman, iki düzlem arası toplam b)"""
    if b <= 0 or w <= 0 or er <= 0:
        return None
    oran = 4 * b / (0.67 * math.pi * (0.8 * w + max(t, 0.0)))
    if oran <= 1.0:
        return None
    return 60.0 / math.sqrt(er) * math.log(oran)


def _yigin(T):
    """katman adı -> (bakır mm, referansa h mm, Er, dış katman mı). Altium 2 katmanda yığını çoğu zaman
    varsayılan bırakır (12,6 mil): toplam 1 mm'nin altındaysa JLC 1,6 mm (h 1,51 mm, Er 4,5) varsayılır."""
    y = T.yigin
    if not y:
        return {}, "yığın bilgisi yok: JLC varsayılanı (1,6 mm, Er 4,5) kullanıldı"
    not_ = ""
    toplam = sum(cu + h for _, cu, h, _ in y)
    if len(y) == 2 and toplam < 1.0:
        y = [(y[0][0], y[0][1], 1.51, 4.5), (y[1][0], y[1][1], 0.0, 4.5)]
        not_ = f"PCB'deki yığın {toplam:.2f} mm (Altium varsayılanı); JLC 1,6 mm 2 katman (h 1,51 mm, Er 4,5) kullanıldı"
    out = {}
    for i, (ad, cu, h, er) in enumerate(y):
        if i == 0:
            out[ad] = (cu, h, er, True)
        elif i == len(y) - 1:
            hu, eru = y[i - 1][2], y[i - 1][3]
            out[ad] = (cu, hu, eru, True)
        else:
            ust, alt = y[i - 1][2], h
            out[ad] = (cu, ust + alt + cu, (y[i - 1][3] + er) / 2, False)
    return out, not_


def _z0(i, yg):
    v = yg.get(i.katman)
    if not v:
        return None
    cu, h, er, dis = v
    return _z0_mikroserit(i.w, h, cu, er) if dis else _z0_serit(i.w, h, cu, er)


# =========================================================================== SI
def si(T, C):
    if not T.pcb_var:
        return []
    D = C.K.get("si", {})
    out = []
    yg, yg_not = _yigin(T)
    if not yg:
        yg = {k: (0.035, 1.51, 4.5, True) for k, _ in T.katmanlar}
    # ---- RF empedansı (mikroşerit / CPWG) ve GND via dikişi
    hedef = D.get("rf_empedans_ohm", 50.0)
    pay = D.get("empedans_pay", 0.10)
    satir, kotu, dikis_sorun = [], [], []
    gnd_dokum = {}
    try:
        import shapely as _sh
        from shapely.geometry import LineString as _LS, Point as _Pt, Polygon as _Pg
        for b in T.bolgeler:
            if b.dokum and b.net and PC.gnd_mu(b.net) and len(b.nokta) >= 3:
                try:
                    pg = _Pg(b.nokta, [h_ for h_ in b.delikler if len(h_) >= 3]).buffer(0)
                    gnd_dokum.setdefault(b.katman, []).append(pg)
                except Exception:
                    pass
        gnd_dokum = {k: _sh.union_all(v) for k, v in gnd_dokum.items() if v}
    except ImportError:
        _LS = _Pt = None
    gnd_vialar = [v for v in T.vialar if v.net and PC.gnd_mu(v.net)]
    f_ghz = max(float(D.get("rf_frekans_ghz", 2.4)), 0.05)
    for n in sorted(C.rf_netleri):
        iz = [i for i in C.iz.get(n, []) if i.uzunluk > 0.3]
        if not iz:
            continue
        ana = max(iz, key=lambda i: i.uzunluk)
        v = yg.get(ana.katman)
        z = _z0(ana, yg)
        tip = "mikroşerit"
        if v and _LS is not None and ana.katman in gnd_dokum and v[3]:
            cu, h, er, _ = v
            hat = _LS(ana.noktalar())
            d_gnd = hat.distance(gnd_dokum[ana.katman]) - ana.w / 2.0
            if 0.03 <= d_gnd <= 3.0 * max(ana.w, h):
                zc = _z0_cpwg(ana.w, d_gnd, h, cu, er)
                if zc is not None:
                    z, tip = zc, f"CPWG g={d_gnd:.2f} mm"
        if z is None:
            continue
        satir.append(f"{n}: {ana.w:.2f} mm {ana.katman} ({tip}) → {z:.0f} Ω")
        if abs(z - hedef) > pay * hedef:
            kotu.append((n, ana, z))
        # RF GND via dikişi (stitching): λ / 20
        if v and _LS is not None and ana.uzunluk >= 3.0:
            er = max(v[2], 1.0)
            lambda_20 = 300.0 / (20.0 * f_ghz * math.sqrt(er))
            if ana.uzunluk > lambda_20 * 1.5:
                hat = _LS(ana.noktalar())
                yakin_t = sorted(hat.project(_Pt(vv.x, vv.y)) for vv in gnd_vialar
                                 if hat.distance(_Pt(vv.x, vv.y)) <= max(2.5, 4.0 * ana.w))
                araliklar_v = ([ana.uzunluk] if not yakin_t else
                               [yakin_t[0], ana.uzunluk - yakin_t[-1]] +
                               [yakin_t[k + 1] - yakin_t[k] for k in range(len(yakin_t) - 1)])
                en_buyuk = max(araliklar_v)
                if en_buyuk > lambda_20 * 1.25:
                    dikis_sorun.append((n, ana, en_buyuk, lambda_20))
    if satir:
        out.append(Bulgu("bilgi", "SI-EMPEDANS", "RF izlerinin hesaplanan empedansı",
                         "; ".join(satir) + "." + (f" {yg_not}." if yg_not else ""), K_SI))
    if kotu:
        out.append(Bulgu("uyari", "SI-EMPEDANS-RF", f"{len(kotu)} RF izi {hedef:.0f} Ω'dan uzak",
                         "; ".join(f"{n}: {z:.0f} Ω" for n, _, z in kotu) + f". Hedef {hedef:.0f} Ω ±%{pay * 100:.0f}. "
                         "İz genişliğini veya CPWG boşluğunu JLC empedans hesabına göre güncelleyin.", K_SI, net=kotu[0][0],
                         konum=[((i.x1 + i.x2) / 2, (i.y1 + i.y2) / 2, i.katman) for _, i, _ in kotu[:10]],
                         olcum=f"{kotu[0][2]:.0f} Ω"))
    if dikis_sorun:
        out.append(Bulgu("bilgi", "SI-RF-VIA-DIKIS", f"{len(dikis_sorun)} RF hattında GND via dikişi seyrek",
                         "; ".join(f"{n}: maks {e:.1f} mm (λ/20≈{l:.1f} mm @ {f_ghz:g} GHz)"
                                   for n, _, e, l in dikis_sorun[:8]) +
                         ". RF izinin iki yanına λ/20 aralıkla GND dikiş via'sı eklemek dönüş yolunu ve yalıtımı iyileştirir.",
                         K_SI, net=dikis_sorun[0][0],
                         konum=[((i.x1 + i.x2) / 2, (i.y1 + i.y2) / 2, i.katman) for _, i, _, _ in dikis_sorun[:8]],
                         olcum=f"{dikis_sorun[0][2]:.1f} mm"))
    # ---- USB farksal çift
    try:
        from shapely.geometry import LineString, Point
        from shapely.ops import unary_union
    except ImportError:
        return out
    cift = _usb_cift(C)
    hs = any(re.search(r"ULPI|USB_?HS|HS_?USB|USB3|SS_?(TX|RX)", n, re.I) for n in set(C.netler) | set(C.iz) if n)
    for p, m in cift:
        ip = [i for i in C.iz.get(p, []) if i.uzunluk > 0]
        im = [i for i in C.iz.get(m, []) if i.uzunluk > 0]
        if not ip or not im:
            continue
        hat_m = unary_union([LineString(i.noktalar()) for i in im if len(i.noktalar()) > 1])
        w = sorted(i.w for i in ip)[len(ip) // 2]
        araliklar, ayri = [], 0.0
        for i in ip:
            pts = i.noktalar()
            if len(pts) < 2:
                continue
            L = LineString(pts)
            adim = max(1, int(L.length / 0.2))
            for k in range(adim):
                q = L.interpolate((k + 0.5) / adim * L.length)
                d = hat_m.distance(Point(q))
                araliklar.append(d)
                if d > 3 * w + 0.3:
                    ayri += L.length / adim
        if not araliklar:
            continue
        eslesik = sorted(d for d in araliklar if d <= 3 * w + 0.3)
        if eslesik:
            s = max(eslesik[len(eslesik) // 2] - w, 0.05)       # kenar kenar boşluk
            ana = max(ip, key=lambda i: i.uzunluk)
            z0 = _z0(ana, yg)
            v = yg.get(ana.katman)
            if z0 and v:
                zd = 2 * z0 * (1 - 0.48 * math.exp(-0.96 * s / max(v[1], 1e-3)))
                ok = abs(zd - 90) <= 90 * D.get("empedans_pay", 0.10) * 1.5
                if not ok and not hs:
                    ok = None                    # Full Speed: 12 Mb/s'de empedans kritik değil, bilgi olarak geç
                out.append(Bulgu("bilgi" if ok is not False else "uyari", "SI-USB-EMPEDANS",
                                 f"{p}/{m} farksal empedansı ~{zd:.0f} Ω (USB: 90 Ω)",
                                 f"İz {w:.2f} mm, boşluk {s:.2f} mm, {ana.katman}. "
                                 + ("" if ok else "Kartta High Speed (ULPI / USB_HS) izi yok, Full Speed (12 Mb/s) için sorun değil; High Speed "
                                    "kullanılacaksa çifti 90 Ω'a göre boyutlayın. " if ok is None else
                                    "High Speed (480 Mb/s) hattı: çifti 90 Ω'a göre boyutlayın (JLC empedans hesaplayıcısı). ") + (yg_not + "." if yg_not else ""),
                                 K_SI, net=p, olcum=f"{zd:.0f} Ω"))
        if ayri > D.get("ayrik_max_mm", 5.0):
            out.append(Bulgu("uyari", "SI-FARK-CIFT", f"{p}/{m} çifti {ayri:.1f} mm ayrı yürüyor",
                             "Farksal çiftin iki izi birbirinden 3 iz genişliğinden fazla uzaklaşıyor: ortak mod gürültüsü ve "
                             "empedans kırığı. Çifti birlikte yönlendirin, pad'lerin hemen öncesine kadar yan yana tutun.",
                             K_SI, net=p, olcum=f"{ayri:.1f} mm"))
    # ---- anahtarlamalı regülatör hot-loop (giriş kondansatörü mesafesi)
    hl_max = float(D.get("hot_loop_max_mm", 5.0))
    hl_kotu = []
    for ref, prc in T.parcalar.items():
        if C.tur.get(ref) != "entegre":
            continue
        sw_var = any(re.match(r"^(SW\d?|LX\d?|PH)$", (ad or "").replace(" ", ""), re.I) for ad in prc.pinler.values())
        if not sw_var:
            continue
        vin_pads = [p for p in T.padleri(ref) if p.net and re.match(r"^(PVIN|VIN\d?|AVIN|IN)$",
                    (prc.pinler.get(p.pin) or "").replace(" ", ""), re.I)]
        for vp in vin_pads:
            cap_pads = [q for r_, _ in C.netler.get(vp.net, []) if C.tur.get(r_) == "kondansator"
                        for q in T.padleri(r_) if q.net == vp.net]
            if not cap_pads:
                continue
            d_min = min(math.hypot(vp.x - q.x, vp.y - q.y) for q in cap_pads)
            if d_min > hl_max:
                hl_kotu.append((ref, vp, d_min))
    if hl_kotu:
        out.append(Bulgu("uyari", "SI-HOT-LOOP", f"{len(hl_kotu)} anahtarlamalı regülatörde giriş kondansatörü uzak",
                         "; ".join(f"{r} ({vp.net}): {d:.1f} mm" for r, vp, d in hl_kotu[:8]) +
                         f" (sınır {hl_max:g} mm). Buck/Boost giriş çevrimi (VIN → SW → GND) ne kadar küçükse EMI ve "
                         "gerilim sıçraması o kadar düşük olur.", K_SI, refs=sorted({r for r, _, _ in hl_kotu}),
                         konum=[(vp.x, vp.y, vp.yuz) for _, vp, _ in hl_kotu[:8]], olcum=f"{max(d for _, _, d in hl_kotu):.1f} mm"))
    return out


def _usb_cift(C):
    adlar = {n: " ".join(C.adlar(n)).upper() for n in set(C.netler) | set(C.iz) if n}
    p = [n for n, a in adlar.items() if re.search(r"USB.*D(P|\+)|D\+|USB_?P\b|USBDP|DP$", a)]
    out = []
    for n in p:
        ad = adlar[n]
        adaylar = set()
        if "D+" in ad:
            adaylar.add(ad.replace("D+", "D-"))
        if re.search(r"(^|[_/])DP($|[_/])", ad):
            adaylar.add(re.sub(r"(^|[_/])DP($|[_/])", r"\1DM\2", ad))
            adaylar.add(re.sub(r"(^|[_/])DP($|[_/])", r"\1DN\2", ad))
        if re.search(r"(^|[_/])P($|[_/])", ad):
            adaylar.add(re.sub(r"(^|[_/])P($|[_/])", r"\1N\2", ad))
        if "USBDP" in ad:
            adaylar.add(ad.replace("USBDP", "USBDM"))
            adaylar.add(ad.replace("USBDP", "USBDN"))
        if ad.endswith("DP"):
            adaylar.add(ad[:-2] + "DM")
            adaylar.add(ad[:-2] + "DN")
        aday = [m for m, a in adlar.items() if m != n and a in adaylar]
        if aday:
            out.append((n, aday[0]))
    return out


# =========================================================================== ERC / inceleme
def _besleme(ref, C, T):
    """entegrenin besleme gerilimi: VDD / VCC adlı pinlerinin netlerinden bilinen en yüksek gerilim"""
    prc = T.parcalar[ref]
    vs = []
    for pin, net in T.pad_netleri(ref).items():
        ad = (prc.pinler.get(pin) or "").replace(" ", "")
        if net and GUC_PIN.match(ad) and C.V.get(net):
            vs.append(C.V[net][1])
    return max(vs) if vs else None


def erc(T, C):
    out = []
    netler = C.netler
    D = C.K.get("erc", {})

    # ---- mantık seviyesi
    besleme = {r: _besleme(r, C, T) for r, t in C.tur.items() if t == "entegre"}
    seviye = []
    for n, uc in netler.items():
        if not n or C.guc_mu(n) or PC.gnd_mu(n) or n in C.V:
            continue
        ic = sorted({r for r, _ in uc if besleme.get(r)})
        if len(ic) < 2:
            continue
        if any(SEVIYE_CEVIRICI.search(T.parcalar[r].metin()) for r in ic):
            continue
        if any(C.tur.get(r) == "direnc" for r, _ in uc) and len([1 for r, _ in uc if C.tur.get(r) == "direnc"]) >= 2:
            continue                                          # gerilim bölücü olabilir
        vs = {r: besleme[r] for r in ic}
        if max(vs.values()) - min(vs.values()) >= D.get("seviye_fark_v", 1.0):
            yuksek = max(vs, key=vs.get)
            dusuk = min(vs, key=vs.get)
            seviye.append((n, yuksek, vs[yuksek], dusuk, vs[dusuk]))
    if seviye:
        out.append(Bulgu("uyari", "ERC-SEVIYE", f"{len(seviye)} sinyal farklı besleme gerilimli entegreleri doğrudan bağlıyor",
                         "; ".join(f"{n}: {a} ({va:g} V) – {b} ({vb:g} V)" for n, a, va, b, vb in seviye[:12]) +
                         ". Yüksek taraf sürüyorsa düşük taraf girişinin mutlak sınırı aşılır (koruma diyotundan akım, latch-up); "
                         "düşük taraf sürüyorsa yüksek tarafın VIH eşiğine (çoğunlukla 0,7 × VDD) ulaşmayabilir. "
                         "Giriş 5 V toleranslı (STM32 'FT' pin) değilse seviye çevirici ya da bölücü kullanın.", K_ERC,
                         refs=sorted({x for s in seviye for x in (s[1], s[3])}), net=seviye[0][0]))

    # ---- ayarlı regülatör geri beslemesi
    for ref, prc in T.parcalar.items():
        if C.tur.get(ref) != "entegre":
            continue
        pn = T.pad_netleri(ref)
        fb = [(pin, net) for pin, net in pn.items() if net and re.match(r"^(V?FB|ADJ|FB\d?|VADJ)$",
                                                                      (prc.pinler.get(pin) or "").replace(" ", ""), re.I)]
        if not fb:
            continue
        net = fb[0][1]
        vref = next((v for d, v in VREF if re.search(d, prc.metin(), re.I)), None)
        ust = alt = None
        for r, _ in netler.get(net, []):
            if C.tur.get(r) != "direnc":
                continue
            uc = C.iki_uc(r)
            R = PC.deger_ayir(T.parcalar[r].deger)
            if not uc or not R:
                continue
            diger = uc[1] if uc[0] == net else uc[0]
            if PC.gnd_mu(diger):
                alt = (r, R)
            elif diger:
                ust = (r, R, diger)
        if not (ust and alt):
            continue
        v_aralik = C.V.get(ust[2])
        hedef = PC.addan_gerilim(ust[2]) or ((v_aralik[0] + v_aralik[1]) / 2 if v_aralik else None)
        if vref is None:
            out.append(Bulgu("bilgi", "ERC-GERI-BESLEME", f"{ref}: FB bölücü {ust[0]}/{alt[0]} = {ust[1] / alt[1]:.3f}",
                             f"Vout = Vref × (1 + {ust[1]:g} / {alt[1]:g}). {prc.deger} için referans gerilimi tabloda yok; "
                             "datasheet'ten doğrulayın.", K_ERC, refs=[ref, ust[0], alt[0]]))
            continue
        vout = vref * (1 + ust[1] / alt[1])
        if hedef and abs(vout - hedef) / hedef > D.get("fb_pay", 0.05):
            out.append(Bulgu("hata", "ERC-GERI-BESLEME", f"{ref} çıkışı {vout:.2f} V, net {ust[2]} ({hedef:g} V)",
                             f"Vref {vref} V × (1 + {ust[0]} {ust[1]:g} Ω / {alt[0]} {alt[1]:g} Ω) = {vout:.2f} V. "
                             "Bölücü dirençleri yanlış ya da yer değiştirmiş olabilir.", K_ERC,
                             refs=[ref, ust[0], alt[0]], net=ust[2], konum=C.konum(ref), olcum=f"{vout:.2f} V"))
        else:
            out.append(Bulgu("bilgi", "ERC-GERI-BESLEME", f"{ref} çıkışı {vout:.2f} V (bölücüden)",
                             f"Vref {vref} V, {ust[0]} {ust[1]:g} Ω, {alt[0]} {alt[1]:g} Ω; çıkış neti {ust[2]}.", K_ERC,
                             refs=[ref, ust[0], alt[0]]))

    # ---- kristal yük kondansatörü
    cs = D.get("kristal_parazitik_pf", 3.0)
    for ref, prc in T.parcalar.items():
        if C.tur.get(ref) != "kristal":
            continue
        if re.search(r"OSC|TCXO|OSCILLATOR|SIT\d|ASE|DSB", prc.metin(), re.I):
            continue                                          # osilatör modülü: yük kondansatörü yok
        m = re.search(r"C\s*L\s*[=:]?\s*(\d+(?:[.,]\d+)?)\s*p", prc.metin(), re.I) or \
            re.search(r"\b(\d+(?:[.,]\d+)?)\s*pF", prc.metin(), re.I)
        cl = float(m.group(1).replace(",", ".")) if m else None
        sinyal = [n for n in T.pad_netleri(ref).values() if n and not PC.gnd_mu(n)]
        yukler = []
        for n in dict.fromkeys(sinyal):
            for r, _ in netler.get(n, []):
                if C.tur.get(r) == "kondansator":
                    uc = C.iki_uc(r)
                    v = PC.deger_ayir(T.parcalar[r].deger)
                    if uc and any(PC.gnd_mu(x) for x in uc if x) and v:
                        yukler.append((r, v * 1e12))
                        break
        if len(yukler) != 2:
            continue
        c1, c2 = yukler[0][1], yukler[1][1]
        etkin = c1 * c2 / (c1 + c2) + cs
        if not cl:
            out.append(Bulgu("bilgi", "ERC-KRISTAL-YUK", f"{ref}: yük {etkin:.1f} pF",
                             f"{yukler[0][0]} {c1:g} pF, {yukler[1][0]} {c2:g} pF, parazitik {cs:g} pF. Kristalin CL değeri "
                             "açıklamada yok; datasheet'le karşılaştırın.", K_ERC, refs=[ref] + [r for r, _ in yukler]))
        elif abs(etkin - cl) / cl > D.get("kristal_yuk_pay", 0.20):
            dogru = 2 * (cl - cs)
            out.append(Bulgu("uyari", "ERC-KRISTAL-YUK", f"{ref}: yük {etkin:.1f} pF, kristal CL {cl:g} pF",
                             f"Yük kondansatörleri {yukler[0][0]} {c1:g} pF ve {yukler[1][0]} {c2:g} pF, parazitik {cs:g} pF: "
                             f"kristal {'yavaş' if etkin > cl else 'hızlı'} salınır (ppm kayması). CL = C1·C2/(C1+C2) + "
                             f"Cparazitik; eşit seçilirse her biri ≈ {dogru:.0f} pF olmalı.", K_ERC,
                             refs=[ref] + [r for r, _ in yukler], konum=C.konum(ref), olcum=f"{etkin:.1f} pF"))
        else:
            out.append(Bulgu("bilgi", "ERC-KRISTAL-YUK", f"{ref}: yük {etkin:.1f} pF, CL {cl:g} pF (uygun)",
                             f"{yukler[0][0]} {c1:g} pF, {yukler[1][0]} {c2:g} pF, parazitik {cs:g} pF.", K_ERC,
                             refs=[ref] + [r for r, _ in yukler]))

    # ---- ters kutup koruması (batarya / giriş konnektörü)
    giris = re.compile(r"^\+?V?BAT|^VIN|LIPO|^VBATT|^BAT_?P|^\+?12V|^VSUPPLY|^VEXT", re.I)
    korumasiz = []
    for ref, prc in T.parcalar.items():
        if C.tur.get(ref) != "konnektor" or re.search(r"USB", prc.metin(), re.I):
            continue
        for n in set(T.pad_netleri(ref).values()):
            if not n or not any(giris.search(a) for a in C.adlar(n)):
                continue
            turler = {C.tur.get(r) for r, _ in netler.get(n, []) if r != ref}
            if not turler & {"diyot", "transistor", "ferrit", "diger"} and not any(
                    re.search(r"FUSE|PTC|SIGORTA|DW01|BQ29|TPS2\d{3}|LTC4359|IDEAL", T.parcalar[r].metin(), re.I)
                    for r, _ in netler.get(n, [])):
                korumasiz.append((ref, n))
    if korumasiz:
        out.append(Bulgu("bilgi", "ERC-TERS-KUTUP", f"{len(korumasiz)} besleme girişinde ters kutup koruması görünmüyor",
                         "; ".join(f"{r} → {n}" for r, n in korumasiz) + ". Batarya / harici besleme konnektöründen sonra "
                         "seri Schottky, P-MOSFET ya da ideal diyot yoksa ters takılan batarya kartı yakar (yarışma "
                         "kartlarında sık).", K_ERC, refs=sorted({r for r, _ in korumasiz})))

    # ---- USB-C CC1 / CC2 5,1 kΩ pull-down kontrolü
    for ref, prc in T.parcalar.items():
        if C.tur.get(ref) != "konnektor":
            continue
        pn = T.pad_netleri(ref)
        cc_pin = {}
        for pin, net in pn.items():
            ad = (prc.pinler.get(pin) or "").replace(" ", "").upper()
            if ad in ("CC1", "CC2"):
                cc_pin[ad] = net
        if not cc_pin and re.search(r"USB[-_\s]?C|TYPE[-_\s]?C", prc.metin(), re.I):
            for pin, net in pn.items():
                if net and re.search(r"(^|_)CC[12]($|_)", net, re.I):
                    cc_pin["CC1" if "CC1" in net.upper() else "CC2"] = net
        if not cc_pin:
            continue
        if len(cc_pin) == 2 and cc_pin.get("CC1") and cc_pin.get("CC1") == cc_pin.get("CC2"):
            out.append(Bulgu("hata", "ERC-USBC-CC", f"{ref}: USB-C CC1 ve CC2 aynı nete bağlı ({cc_pin['CC1']})",
                             "CC1 ve CC2 tek 5,1 kΩ direnci paylaşırsa e-marked USB-C kablolarda güç gelmez; her biri ayrı "
                             "5,1 kΩ ile GND'ye çekilmelidir.", K_ERC, refs=[ref], net=cc_pin["CC1"], konum=C.konum(ref)))
            continue
        eksik_cc = []
        for ad, net in sorted(cc_pin.items()):
            if not net:
                eksik_cc.append(f"{ad} boşta")
                continue
            ok_5k1 = False
            for r, _ in netler.get(net, []):
                if C.tur.get(r) == "direnc":
                    uc = C.iki_uc(r)
                    R = PC.deger_ayir(T.parcalar[r].deger)
                    if uc and any(PC.gnd_mu(x) for x in uc if x) and R and 4500 <= R <= 5600:
                        ok_5k1 = True
                        break
            if not ok_5k1:
                eksik_cc.append(f"{ad} ({net})")
        if eksik_cc:
            out.append(Bulgu("uyari", "ERC-USBC-CC", f"{ref}: USB-C CC hattında 5,1 kΩ pull-down yok",
                             ", ".join(eksik_cc) + ". USB-C sink kartta her CC pini ayrı 5,1 kΩ ile GND'ye bağlanmazsa "
                             "USB-C kaynak 5 V VBUS vermez.", K_ERC, refs=[ref], konum=C.konum(ref)))

    # ---- Harici arayüz (USB / CAN / RS-485) ESD koruması
    esd_desen = re.compile(r"TVS|ESD|USBLC|PESD|TPD\d|SMBJ|SMAJ|PRTR|SRV05|NUP\d|SP05|TClamp", re.I)
    harici_desen = re.compile(r"USB_?D[PMN+\-]|^D[+-]$|CAN_?[HL]|RS485_[AB]|485_[AB]", re.I)
    esd_eksik = []
    for n, uc in netler.items():
        if not n or not any(harici_desen.search(a) for a in C.adlar(n)):
            continue
        if not any(C.tur.get(r) == "konnektor" for r, _ in uc):
            continue
        korumali = any(C.tur.get(r) == "diyot" or esd_desen.search(T.parcalar[r].metin())
                       for r, _ in uc if r in T.parcalar)
        if not korumali:
            esd_eksik.append(n)
    if esd_eksik:
        out.append(Bulgu("bilgi", "ERC-ESD", f"{len(esd_eksik)} harici veri hattında ESD/TVS koruması görünmüyor",
                         _kisalt(sorted(esd_eksik), 10) + ". USB / CAN / RS-485 konnektörlerine yakın düşük kapasitanslı "
                         "TVS diyot dizisi (ör. USBLC6, PESD) eklenmesi önerilir.", K_ERC, net=esd_eksik[0]))

    # ---- MCU VCAP / VDDA filtreleme
    for ref, prc in T.parcalar.items():
        if C.tur.get(ref) != "entegre" or not prc.pinler:
            continue
        pn = T.pad_netleri(ref)
        vcap_eksik, vdda_eksik = [], []
        for pin, ad_ham in prc.pinler.items():
            ad = (ad_ham or "").replace(" ", "").upper()
            net = pn.get(pin)
            if re.match(r"^VCAP\d*$", ad):
                cap_var = bool(net) and any(
                    C.tur.get(r) == "kondansator" and C.iki_uc(r) and any(PC.gnd_mu(x) for x in C.iki_uc(r) if x)
                    for r, _ in netler.get(net, [])
                )
                if not cap_var:
                    vcap_eksik.append(f"{ad} ({net or 'boş'})")
            elif re.match(r"^(VDDA|VREF\+)$", ad) and net and not PC.gnd_mu(net):
                cap_var = any(
                    C.tur.get(r) == "kondansator" and C.iki_uc(r) and any(PC.gnd_mu(x) for x in C.iki_uc(r) if x)
                    for r, _ in netler.get(net, [])
                )
                if not cap_var:
                    vdda_eksik.append(f"{ad} ({net})")
        if vcap_eksik:
            out.append(Bulgu("hata", "ERC-MCU-VCAP", f"{ref}: VCAP pininde GND kondansatörü yok",
                             ", ".join(vcap_eksik) + ". Dahili çekirdek regülatörü (STM32 vb.) VCAP kondansatörü olmadan "
                             "kararsız çalışır veya hiç açılmaz (genelde 2,2 µF X7R).", K_ERC, refs=[ref], konum=C.konum(ref)))
        if vdda_eksik:
            out.append(Bulgu("uyari", "ERC-MCU-VDDA", f"{ref}: analog besleme/referans pininde kondansatör yok",
                             ", ".join(vdda_eksik) + ". VDDA / VREF+ hattında GND'ye dekuplaj kondansatörü (100 nF + 1 µF) "
                             "olmadan ADC gürültülü ölçer.", K_ERC, refs=[ref], konum=C.konum(ref)))
    return out


# =========================================================================== DFA: fiducial ve test noktası
def dfa(T, C):
    if not T.pcb_var:
        return []
    D = C.K.get("dfa", {})
    out = []
    fid = PC.fiducial_padleri(T, C.tur)
    if fid:
        try:
            from shapely.geometry import Point
            from .uretim import _geo
            G = _geo(T, C)
            yakin, konum, en_az = [], [], None
            bosluk = D.get("fiducial_bosluk_mm", 1.0)
            for ad, p in fid:
                kendi = G.pad_dugum.get(id(p))
                merkez = Point(p.x, p.y)
                r = max(p.w, p.h) / 2
                cevre = merkez.buffer(r + bosluk - 0.02)   # tam sınırdaki dökümü yay yuvarlaması yüzünden bildirme
                kat = [k for k in G.agac if (p.yuz == "B") == (k == G.sinyal[-1]) and k in (G.sinyal[0], G.sinyal[-1])]
                ara = [max(merkez.distance(o.g) - r, 0.0) for k in kat
                       for o in (G.katman_obj[k][j] for j in G.agac[k].query(cevre, predicate="intersects"))
                       if o.dugum != kendi and not (p.ref and o.ad.startswith(f"{p.ref}."))]
                if ara:
                    yakin.append(ad)
                    konum.append((p.x, p.y, p.yuz))
                    en_az = min(ara) if en_az is None else min(en_az, min(ara))
            if yakin:
                out.append(Bulgu("uyari", "DFA-FIDUCIAL", f"{len(yakin)} fiducial çevresinde bakır var",
                                 f"Fiducial pad'inin kenarından {bosluk:g} mm içinde bakır ve maske açıklığı dışında hiçbir şey "
                                 "olmamalı; dizgi makinesinin kamerası işareti bulamaz. " + ", ".join(sorted(set(yakin))) + ".",
                                 K_DFA, refs=sorted({p.ref for _, p in fid if p.ref in yakin}),
                                 konum=konum[:10], olcum=f"{en_az:.2f} mm"))
        except ImportError:
            pass
        alt_parca = any(p.yuz == "B" for r, p in T.parcalar.items() if C.tur.get(r) not in ("fiducial", "test", "delik"))
        yuz_say = lambda y: len({p.ref or id(p) for _, p in fid if p.yuz == y})
        alt_fid = yuz_say("B")
        if alt_parca and alt_fid < 2 and yuz_say("T") >= 2:
            out.append(Bulgu("bilgi", "DFA-FIDUCIAL-ALT", "Alt yüzde parça var, alt yüzde fiducial az",
                             f"Alt yüzde {alt_fid} fiducial. İki yüzlü dizgide her yüze en az iki (tercihen üç, çaprazlama) "
                             "fiducial konur; JLC kart kenarındaki işaretleri de kullanabilir.", K_DFA))
    tp = [p for p in T.padler if p.ref and C.tur.get(p.ref) == "test"]
    kucuk = [p for p in tp if min(p.w, p.h) < D.get("test_pad_min_mm", 0.8) and p.delik <= 0]
    if kucuk:
        out.append(Bulgu("uyari", "DFA-TEST-NOKTASI", f"{len(kucuk)} test noktası {D.get('test_pad_min_mm', 0.8)} mm'den küçük",
                         "Prob ya da krokodil uç bu pad'e güvenle oturmaz (en az 0,8–1,0 mm). "
                         + _kisalt(sorted({p.ref for p in kucuk})) + ".", K_DFA, refs=sorted({p.ref for p in kucuk}),
                         konum=[(p.x, p.y, p.yuz) for p in kucuk[:10]], olcum=f"{min(min(p.w, p.h) for p in kucuk):.2f} mm"))
    sik = set()
    for i, a in enumerate(tp):
        for b in tp[i + 1:]:
            if a.ref != b.ref and a.yuz == b.yuz and math.hypot(a.x - b.x, a.y - b.y) < D.get("test_aralik_mm", 1.27):
                sik.update((a.ref, b.ref))
    if sik:
        out.append(Bulgu("bilgi", "DFA-TEST-ARALIK", f"{len(sik)} test noktası birbirine 1,27 mm'den yakın",
                         "Yan yana iki prob aynı anda oturmaz. " + _kisalt(sorted(sik)) + ".", K_DFA, refs=sorted(sik)))
    return out

