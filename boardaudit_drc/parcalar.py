"""Parça bilgisi: tür sınıflama, değer ayrıştırma, kondansatör MPN çözümü (dielektrik, gerilim, kılıf),
LDO tablosu ve net gerilimi çıkarımı."""
from __future__ import annotations

import re

def fiducial_padleri(T, tur_):
    """Fiducial pad'leri [(ad, pad)]: fiducial parçaları ve adı FID / FD / FIDUCIAL ile başlayan serbest yüzey pad'leri."""
    out = []
    for p in T.padler:
        if p.ref:
            if tur_.get(p.ref) == "fiducial":
                out.append((p.ref, p))
        elif p.delik <= 0 and re.fullmatch(r"(FID|FD|FIDUCIAL)([ _-]?\d+)?([ _-]\w+)?", (p.pin or "").strip(), re.I):
            out.append((p.pin.strip(), p))
    return out


# --------------------------------------------------------------------------- tür
def tur(p):
    """Designator önekine göre tür; önek belirsizse kütüphane / açıklama metnine bakılır."""
    r = p.ref.upper()
    t = (p.lib + " " + p.kilif + " " + p.aciklama + " " + p.deger).upper()
    m = re.match(r"[A-Z]+", r)
    pref = m.group() if m else ""
    if pref in ("FID", "FD", "FIDUCIAL") or "FIDUCIAL" in t:
        return "fiducial"
    if pref == "TP" or re.search(r"TEST ?POINT", t):
        return "test"
    if pref in ("H", "MH", "HOLE") or re.search(r"MOUNTING|MOUNT HOLE", t):
        return "delik"
    kesin = {"C": "kondansator", "CP": "kondansator", "R": "direnc", "RN": "direnc", "FB": "ferrit",
             "Y": "kristal", "XTAL": "kristal", "LED": "led", "F": "sigorta", "SW": "anahtar", "BTN": "anahtar",
             "J": "konnektor", "CN": "konnektor", "CON": "konnektor", "U": "entegre", "IC": "entegre"}
    if pref in kesin:
        return kesin[pref]
    if pref == "L":
        return "ferrit" if "FERRITE" in t else "bobin"
    if pref == "D":
        return "led" if re.search(r"\bLED\b|LED_|_LED", t) else "diyot"
    if pref in ("TVS", "ZD"):
        return "diyot"
    if pref in ("Q", "T"):
        return "transistor"
    if pref == "X":
        return "kristal" if re.search(r"CRYSTAL|XTAL|KRISTAL|RESONATOR|\d\s*[MK]HZ", t) else "konnektor"
    if re.search(r"CRYSTAL|XTAL|KRISTAL", t):
        return "kristal"
    if pref == "P" or re.search(r"CONN|HEADER", t):
        return "konnektor"
    if pref in ("M", "MOD", "A"):
        return "entegre"
    if pref in ("S", "B", "BOOT", "RESET", "RST") or re.search(r"BUTTON|SWITCH", t):
        return "anahtar"
    return "diger"


# --------------------------------------------------------------------------- değer
_SI = {"p": 1e-12, "P": 1e-12, "n": 1e-9, "N": 1e-9, "u": 1e-6, "U": 1e-6, "µ": 1e-6, "μ": 1e-6,
       "m": 1e-3, "k": 1e3, "K": 1e3, "M": 1e6, "G": 1e9, "R": 1.0, "r": 1.0, "Ω": 1.0, "": 1.0}


def deger_ayir(s, birim=""):
    """'100nF', '0.1uF', '4u7', '4k7', '10K', '100R', '1M', '22pF 50V' -> float (SI birim) ya da None."""
    if not s:
        return None
    s = s.strip().replace(",", ".")
    m = re.match(r"^(\d+)([pPnNuUµμmkKMGRrΩ])(\d+)", s)          # 4k7, 4u7, 4U7, 2R2
    if m:
        return float(f"{m.group(1)}.{m.group(3)}") * _SI[m.group(2)]
    m = re.match(r"^(\d+(?:\.\d+)?)\s*([pPnNuUµμmkKMGRrΩ]?)\s*(?:[FfHhΩRr]|(?i:ohm))?\b", s)
    if not m:
        return None
    return float(m.group(1)) * _SI.get(m.group(2), 1.0)


E12 = [1.0, 1.2, 1.5, 1.8, 2.2, 2.7, 3.3, 3.9, 4.7, 5.6, 6.8, 8.2]
E24 = sorted(E12 + [1.1, 1.3, 1.6, 2.0, 2.4, 3.0, 3.6, 4.3, 5.1, 6.2, 7.5, 9.1])


def seride_mi(v, seri):
    if not v or v <= 0:
        return True
    import math
    e = math.floor(math.log10(v) + 1e-9)
    m = round(v / 10 ** e, 3)
    if m >= 9.995:
        m, e = 1.0, e + 1
    return any(abs(m - x) < 0.006 for x in seri)


def bicim(v, birim):
    if v is None:
        return "?"
    for k, f in (("G", 1e9), ("M", 1e6), ("k", 1e3), ("", 1), ("m", 1e-3), ("µ", 1e-6), ("n", 1e-9), ("p", 1e-12)):
        if abs(v) >= f * 0.999:
            return f"{v / f:g} {k}{birim}"
    return f"{v:g} {birim}"


# --------------------------------------------------------------------------- kılıf
_METRIK = {"0603": "0201", "1005": "0402", "1608": "0603", "2012": "0805", "3216": "1206", "3225": "1210",
           "5025": "2010", "6332": "2512"}


def kilif_kodu(p, mpn_bilgi=None):
    if mpn_bilgi and mpn_bilgi.get("kilif"):
        return mpn_bilgi["kilif"]
    t = (p.kilif + " " + p.lib).upper()
    m = re.search(r"(?<!\d)(0201|0402|0603|0805|1206|1210|2010|2512)(?!\d)", t)
    if m:
        # "CAP 0603_1608" gibi adlarda ilk eşleşme emperyal koddur; "1608Metric" yalnızsa çevir
        return m.group(1)
    m = re.search(r"(1005|1608|2012|3216|3225)\s*METRIC", t)
    return _METRIK[m.group(1)] if m else None


# --------------------------------------------------------------------------- kondansatör MPN
_SAM_D = {"A": "X5R", "B": "X7R", "C": "C0G", "F": "Y5V", "X": "X6S", "Y": "X7S", "Z": "X7T", "U": "U2J"}
_SAM_V = {"R": 4, "Q": 6.3, "P": 10, "O": 16, "A": 25, "L": 35, "B": 50, "C": 100, "D": 200, "E": 250, "G": 500,
          "H": 630, "I": 1000, "J": 2000}
_SAM_K = {"03": "0201", "05": "0402", "10": "0603", "21": "0805", "31": "1206", "32": "1210"}
_MUR_D = {"5C": "C0G", "R6": "X5R", "R7": "X7R", "C7": "X7S", "F5": "Y5V", "C8": "X6S", "D7": "X7T", "C6": "X5S",
          "7U": "U2J"}
_MUR_V = {"0E": 2.5, "0G": 4, "0J": 6.3, "1A": 10, "1C": 16, "1E": 25, "YA": 35, "1V": 35, "1H": 50, "2A": 100,
          "2D": 200, "2E": 250}
_MUR_K = {"03": "0201", "15": "0402", "18": "0603", "21": "0805", "31": "1206", "32": "1210"}
_YAG_V = {"4": 4, "5": 6.3, "6": 10, "7": 16, "8": 25, "9": 50, "0": 100, "1": 200, "2": 250}
_KEM_V = {"9": 6.3, "8": 10, "4": 16, "3": 25, "6": 35, "5": 50, "1": 100, "2": 200, "A": 250}
_KEM_D = {"G": "C0G", "R": "X7R", "P": "X5R", "U": "Z5U", "V": "Y5V"}
_TDK_V = {"0G": 4, "0J": 6.3, "1A": 10, "1C": 16, "1E": 25, "1V": 35, "1H": 50, "2A": 100}
_TDK_K = {"0603": "0201", "1005": "0402", "1608": "0603", "2012": "0805", "3216": "1206", "3225": "1210"}
_FH_V = {"6R3": 6.3, "100": 10, "160": 16, "250": 25, "350": 35, "500": 50, "101": 100, "251": 250}
_FH_D = {"B": "X7R", "X": "X5R", "CG": "C0G", "N": "C0G", "F": "Y5V"}


def mpn_coz(mpn):
    """Kondansatör parça numarasından dielektrik, anma gerilimi ve kılıf (bilinen üreticiler)."""
    if not mpn:
        return {}
    s = mpn.strip().upper().replace(" ", "")
    m = re.match(r"^CL(\d\d)([A-Z])(\d{3})([A-Z])([A-Z])", s)                       # Samsung
    if m:
        return dict(uretici="Samsung", kilif=_SAM_K.get(m.group(1)), dielektrik=_SAM_D.get(m.group(2)),
                    gerilim=_SAM_V.get(m.group(5)))
    m = re.match(r"^G[RCJ]M(\d\d)\w([0-9A-Z]{2})([0-9A-Z]{2})(\d{3}|R\d{2}|\dR\d)", s)  # Murata GRM/GCM/GJM
    if m:
        return dict(uretici="Murata", kilif=_MUR_K.get(m.group(1)), dielektrik=_MUR_D.get(m.group(2)),
                    gerilim=_MUR_V.get(m.group(3)))
    m = re.match(r"^CC(\d{4})[A-Z]{2}(NPO|NP0|X7R|X5R|Y5V|X7S|C0G)(\d)", s)            # Yageo
    if m:
        d = {"NPO": "C0G", "NP0": "C0G"}.get(m.group(2), m.group(2))
        return dict(uretici="Yageo", kilif=m.group(1), dielektrik=d, gerilim=_YAG_V.get(m.group(3)))
    m = re.match(r"^C(\d{4})(C0G|X7R|X5R|X7S|X6S|Y5V|NP0)([0-9][A-Z])", s)            # TDK
    if m:
        return dict(uretici="TDK", kilif=_TDK_K.get(m.group(1)), dielektrik=m.group(2).replace("NP0", "C0G"),
                    gerilim=_TDK_V.get(m.group(3)))
    m = re.match(r"^C(\d{4})C(\d{3}|\dR\d)[A-Z]([0-9A])([GRPUV])", s)                # Kemet
    if m:
        return dict(uretici="Kemet", kilif=m.group(1), dielektrik=_KEM_D.get(m.group(4)), gerilim=_KEM_V.get(m.group(3)))
    m = re.match(r"^(\d{4})(CG|B|X|N|F)(\d{3}|\dR\d)[A-Z](6R3|\d{3})N", s)             # Fenghua (LCSC temel)
    if m:
        return dict(uretici="Fenghua", kilif=m.group(1), dielektrik=_FH_D.get(m.group(2)), gerilim=_FH_V.get(m.group(4)))
    return {}


_DIE = re.compile(r"\b(C0G|COG|NP0|NPO|X7R|X5R|X7S|X6S|X7T|Y5V|Z5U|U2J)\b", re.I)
_GER = re.compile(r"(?<![\w.])(\d+(?:[.,]\d+)?)\s*V(?:DC)?\b|(?<![\w.])(\d+)V(\d)\b", re.I)


def kondansator_bilgi(p):
    """{deger, dielektrik, gerilim, kilif, kaynak} — MPN'den, yoksa metinden, yoksa yerel LCSC önbelleğinden."""
    mpn = p.param("Manufacturer Part Number", "MPN", "Part Number", "Manufacturer Part Number 1",
                  "Manufacturer_Part_Number", "MFR PN", "Mfr. Part #")
    out = {}
    for adayi in (mpn, p.lib, p.deger, p.param("Comment")):
        b = mpn_coz(adayi)
        if b:
            out = dict(b, kaynak=f"MPN {adayi}")
            break
    metin = " ".join(x for x in (p.deger, p.aciklama, p.param("Comment") or "", p.param("Description") or "",
                                 p.param("Voltage", "Rated Voltage", "Gerilim", "Voltage Rating") or "",
                                 p.param("Dielectric", "Temperature Coefficient", "TC") or "") if x)
    if not out.get("dielektrik"):
        m = _DIE.search(metin)
        if m:
            d = m.group(1).upper().replace("COG", "C0G").replace("NPO", "C0G").replace("NP0", "C0G")
            out["dielektrik"] = d
            out.setdefault("kaynak", "metin")
    if not out.get("gerilim"):
        for m in _GER.finditer(metin):
            v = float(m.group(1).replace(",", ".")) if m.group(1) else float(f"{m.group(2)}.{m.group(3)}")
            if 1 <= v <= 3000:
                out["gerilim"] = v
                out.setdefault("kaynak", "metin")
                break
    # Yerel LCSC önbelleğinden eksikleri tamamla (ağa çıkmaz)
    if not out.get("dielektrik") or not out.get("gerilim"):
        kod = p.param("LCSC", "LCSC Part", "LCSC Part #", "LCSC Part Number", "LCSC#", "JLCPCB Part", "JLC",
                      "LCSC_PART", "Supplier Part Number 1", "Supplier Part Number")
        if kod:
            from . import lcsc as _lcsc
            kayit = _lcsc.bul(kod)
            if kayit:
                if not out.get("dielektrik") and kayit.get("dielektrik"):
                    out["dielektrik"] = kayit["dielektrik"]
                    out.setdefault("kaynak", f"LCSC önbellek ({kayit.get('kod', kod)})")
                if not out.get("gerilim") and kayit.get("gerilim"):
                    out["gerilim"] = float(kayit["gerilim"])
                    out.setdefault("kaynak", f"LCSC önbellek ({kayit.get('kod', kod)})")
                if not out.get("kilif") and kayit.get("kilif"):
                    out["kilif"] = kayit["kilif"]
    out["deger"] = deger_ayir(p.deger) if p.deger else None
    if out["deger"] is None:
        out["deger"] = deger_ayir(p.param("Value", "Capacitance") or "")
    return out


# --------------------------------------------------------------------------- LDO tablosu
# desen -> (düşüm gerilimi V, bu düşümün verildiği akım A, en büyük çıkış akımı A, kaynak notu)
# Değerler veri sayfalarının tipik/en kötü durum satırlarından yaklaşık alınmıştır; kesin karar için
# veri sayfasına bakılmalı. Proje kural dosyasında [ldo.<ref>] ile değiştirilebilir.
LDO = [
    (r"AMS1117|LM1117|LD1117|NCP1117", 1.3, 0.8, 1.0, "1117 ailesi, ~1,1–1,3 V @ 800 mA"),
    (r"AP2112", 0.40, 0.6, 0.6, "AP2112 maks. 400 mV @ 600 mA"),
    (r"TLV755", 0.24, 0.5, 0.5, "TLV755P tip. 238 mV @ 500 mA (3,3 V)"),
    (r"TLV757", 0.31, 1.0, 1.0, "TLV757P ~310 mV @ 1 A"),
    (r"TLV700|TLV702", 0.175, 0.2, 0.3, "TLV700 tip. 175 mV @ 200 mA"),
    (r"LP5907", 0.12, 0.25, 0.25, "LP5907 maks. 120 mV @ 250 mA"),
    (r"LP2985", 0.28, 0.15, 0.15, "LP2985 tip. 280 mV @ 150 mA"),
    (r"XC6206", 0.25, 0.1, 0.2, "XC6206 tip. 250 mV @ 100 mA"),
    (r"XC6220", 0.12, 0.5, 1.0, "XC6220 ~120 mV @ 500 mA"),
    (r"ME6211", 0.10, 0.1, 0.5, "ME6211 tip. 100 mV @ 100 mA"),
    (r"RT9013", 0.25, 0.5, 0.5, "RT9013 tip. 250 mV @ 500 mA"),
    (r"RT9080", 0.20, 0.6, 0.6, "RT9080 ~200 mV @ 600 mA"),
    (r"MCP1700", 0.178, 0.25, 0.25, "MCP1700 tip. 178 mV @ 250 mA"),
    (r"MCP1825|MCP1826", 0.21, 0.5, 0.5, "MCP1825 tip. 210 mV @ 500 mA"),
    (r"SPX3819", 0.34, 0.5, 0.5, "SPX3819 tip. 340 mV @ 500 mA"),
    (r"MIC5219", 0.35, 0.5, 0.5, "MIC5219 ~350 mV @ 500 mA"),
    (r"MIC5504|MIC5501", 0.26, 0.3, 0.3, "MIC5504 ~260 mV @ 300 mA"),
    (r"TPS7A20", 0.14, 0.3, 0.3, "TPS7A20 ~140 mV @ 300 mA"),
    (r"TPS7A02", 0.20, 0.2, 0.2, "TPS7A02 ~200 mV @ 200 mA"),
    (r"HT73\d\d|HT75\d\d", 0.10, 0.03, 0.1, "HT73xx ~100 mV @ 30 mA"),
    (r"AP7361", 0.36, 1.0, 1.0, "AP7361C tip. 360 mV @ 1 A"),
    (r"AP2210", 0.25, 0.3, 0.3, "AP2210 ~250 mV @ 300 mA"),
    (r"LDL1117", 0.35, 1.2, 1.2, "LDL1117 tip. 350 mV @ 1,2 A"),
    (r"NCP167|NCP163", 0.15, 0.25, 0.25, "NCP16x ~150 mV @ 250 mA"),
]


def ldo_bul(p):
    t = " ".join([p.deger, p.lib, p.aciklama, p.param("Manufacturer Part Number", "MPN", "Comment") or ""]).upper()
    for desen, vdo, i_do, imax, notu in LDO:
        if re.search(desen, t):
            return dict(desen=desen, dusum=vdo, akim=i_do, imax=imax, not_=notu)
    return None


def ldo_cikis(p):
    """Parça adından sabit çıkış gerilimi (AP2112K-3.3, TLV75533, XC6206P332, ME6211C33, LP5907MFX-4.5)."""
    t = " ".join([p.deger, p.lib, p.param("Manufacturer Part Number", "MPN") or ""]).upper()
    for desen in (r"-(\d)\.(\d)", r"-(\d)(\d)\b", r"TLV7[05]5(\d)(\d)", r"XC62\d\d[A-Z](\d)(\d)", r"ME6211C(\d)(\d)",
                  r"RT90\d\d-(\d)(\d)", r"MCP1700-(\d)(\d)", r"HT7[35](\d)(\d)", r"TLV70[02](\d)(\d)",
                  r"AMS1117-(\d)\.(\d)", r"SPX3819M5-L-(\d)-(\d)"):
        m = re.search(desen, t)
        if m:
            v = float(f"{m.group(1)}.{m.group(2)}")
            if 0.8 <= v <= 12:
                return v
    m = re.search(r"-(\d{1,2})V?(?![.\d])\b", t)          # AMS1117-5, LM1117-12
    if m and 1 <= int(m.group(1)) <= 12:
        return float(m.group(1))
    return None


# --------------------------------------------------------------------------- net gerilimi
GND_DESEN = re.compile(r"(^|[_\-/.])(A|D|P|S|C|SYS)?GND(\d*|_?[A-Z0-9]*)$|^(A|D|P)?GND|^VSS\w*$|^0V$|^EARTH$", re.I)


def gnd_mu(net):
    return bool(net) and bool(GND_DESEN.search(net.strip().lstrip("+-")))


def addan_gerilim(net):
    """'3V3', '+3.3V', 'VCC_3V3', '1V8_A', '+5V', '5V0', 'VDD_12V' -> V."""
    if not net:
        return None
    s = net.upper()
    m = re.search(r"(?<![0-9A-Z])\+?(\d{1,2})V(\d{1,2})(?![0-9])", s) or re.search(r"(?<![0-9])(\d{1,2})V(\d)(?![0-9])", s)
    if m:
        return float(f"{m.group(1)}.{m.group(2)}")
    m = re.fullmatch(r"\+(\d{1,2}(?:\.\d{1,2})?)", s)          # "+5", "+12"
    if m:
        return float(m.group(1))
    m = re.search(r"(?<![0-9.])\+?(\d{1,2}(?:\.\d{1,2})?)V(?![0-9A-Z])", s) or re.search(r"(?<![0-9.])\+?(\d{1,2}(?:\.\d{1,2})?)V(?=_|$)", s)
    if m:
        return float(m.group(1))
    return None


def gerilimleri_cikar(T, netler, kurallar, adlar=None):
    """Her net için (en düşük, en yüksek, açıklama). Kaynak sırası: kural dosyasındaki desenler,
    net adındaki gerilim, regülatör çıkışları; sonra diyot / MOSFET / bobin / 0 Ω üzerinden yayılım."""
    V = {}
    desenler = kurallar.get("gerilim", {}).get("net", [])
    sch_ad = adlar or {}
    for n in netler:
        if gnd_mu(n):
            V[n] = (0.0, 0.0, "GND")
            continue
        for d in desenler:
            if re.search(d["desen"], n, re.I):
                V[n] = (float(d["min"]), float(d["max"]), d.get("aciklama", d["desen"]))
                break
        else:
            for a in [n] + ([sch_ad[n]] if sch_ad.get(n) else []):
                v = addan_gerilim(a)
                if v is not None:
                    V[n] = (v * 0.95, v * 1.05, f"net adı {a} (±%5)")
                    break
                for d in desenler:
                    if a != n and re.search(d["desen"], a, re.I):
                        V[n] = (float(d["min"]), float(d["max"]), d.get("aciklama", d["desen"]))
                        break
                if n in V:
                    break
    # regülatör çıkışları
    regs = {}
    for ref, p in T.parcalar.items():
        if tur(p) != "entegre":
            continue
        ld = ldo_bul(p)
        if not ld:
            continue
        pn = T.pad_netleri(ref)
        rol = pin_rolleri(p, pn)
        vout = ldo_cikis(p)
        regs[ref] = dict(ld, rol=rol, vout=vout)
        on = rol.get("cikis")
        if on and vout and on not in V:
            V[on] = (vout * 0.98, vout * 1.02, f"{ref} çıkışı")
    # yayılım
    gecis = []
    for ref, p in T.parcalar.items():
        k = tur(p)
        pn = {pin: n for pin, n in T.pad_netleri(ref).items() if n}
        adlar = {pin: (p.pinler.get(pin) or pin).upper() for pin in pn}
        if k in ("bobin", "ferrit", "sigorta") and len(set(pn.values())) == 2:
            a, b = list(set(pn.values()))
            gecis += [(a, b, 0.0, ref), (b, a, 0.0, ref)]
        elif k == "direnc" and deger_ayir(p.deger) == 0 and len(set(pn.values())) == 2:
            a, b = list(set(pn.values()))
            gecis += [(a, b, 0.0, ref), (b, a, 0.0, ref)]
        elif k == "diyot" and not re.search(r"TVS|ESD|ZENER|PESD|SMBJ|SMAJ|USBLC|LED", p.metin().upper()):
            an = [n for pin, n in pn.items() if adlar[pin] in ("A", "ANODE", "+") or pin.upper() == "A"]
            ka = [n for pin, n in pn.items() if adlar[pin] in ("K", "C", "CATHODE", "-") or pin.upper() in ("K", "C")]
            if len(pn) == 2 and not (an and ka):         # pin adı yoksa 1 = katot, 2 = anot (yaygın)
                ka, an = [pn.get("1")], [pn.get("2")]
            if an and ka and an[0] and ka[0] and an[0] != ka[0]:
                gecis.append((an[0], ka[0], 0.45, ref))
        elif k == "transistor":
            s_ = [n for pin, n in pn.items() if adlar[pin] in ("S", "SOURCE")]
            d_ = [n for pin, n in pn.items() if adlar[pin] in ("D", "DRAIN")]
            if s_ and d_ and s_[0] != d_[0] and not gnd_mu(s_[0]) and not gnd_mu(d_[0]):
                gecis += [(s_[0], d_[0], 0.05, ref), (d_[0], s_[0], 0.05, ref)]
    for _ in range(12):
        degisti = False
        topla = {}
        for a, b, dv, ref in gecis:
            if a in V and b not in V and V[a][1] > 0.6:
                lo, hi = max(0.0, V[a][0] - dv), V[a][1]
                q = topla.get(b)
                topla[b] = (min(lo, q[0]), max(hi, q[1]), q[2] + f", {ref}←{a}") if q else (lo, hi, f"{ref}←{a}")
        for b, v in topla.items():
            V[b] = v
            degisti = True
        if not degisti:
            break
    return V, regs


def pin_rolleri(p, pad_net):
    """Regülatör pinlerinden giriş/çıkış/EN netleri."""
    rol = {}
    for pin, net in pad_net.items():
        ad = (p.pinler.get(pin) or "").upper().replace("_", "")
        if not net:
            continue
        if re.fullmatch(r"V?IN\d?|VI|VCC|VDDIN|INPUT|VBAT", ad):
            rol.setdefault("giris", net)
        elif re.fullmatch(r"V?OUT\d?|VO|OUTPUT|VOUT\d?", ad):
            rol.setdefault("cikis", net)
        elif re.fullmatch(r"EN|ENABLE|CE|SHDN|ON/?OFF", ad):
            rol.setdefault("en", net)
    return rol
