"""JLCPCB dizgi (PCBA) dosyaları: BOM ve CPL (pick-and-place), ve bunların tutarlılık denetimi.

JLCPCB'nin istediği biçim (jlcpcb.com/help/article/bill-of-materials-for-pcb-assembly):
  BOM: Comment, Designator, Footprint, LCSC Part #   (aynı değer + kılıf + LCSC tek satırda)
  CPL: Designator, Mid X, Mid Y, Layer, Rotation     (mm, Top / Bottom)
Dizilmeyecek parçalar (DNP / "Do Not Fit" / fiducial / test noktası / montaj deliği) dosyalara girmez.
Rakiplerde (NextPCB HQDFM, Seeed, Eurocircuits PCBA Visualizer) olan BOM–CPL karşılaştırmasını yapar.
"""
from __future__ import annotations

import csv
import re
import tomllib
from collections import defaultdict
from pathlib import Path

from . import parcalar as PC
from .denetimler import Bulgu, _kisalt

KAYNAK = "JLCPCB dizgi (BOM / CPL)"
LCSC_ALAN = ("LCSC", "LCSC Part", "LCSC Part #", "LCSC Part Number", "LCSC#", "JLCPCB Part", "JLC", "LCSC_PART",
             "Supplier Part", "Supplier Part Number 1", "Supplier Part Number")
DNP = re.compile(r"\b(DNP|DNF|DNI|NC|NOT ?FITTED|DO ?NOT ?(FIT|PLACE|POPULATE)|N/?P)\b", re.I)

# JLCPCB sık karşılaşılan paket bazlı dönüş açısı ofsetleri (isteğe bağlı, boardaudit.toml [cpl.ofset] ile ezilebilir)
VARSAYILAN_OFSET: dict[str, float] = {}


def ofset_yukle(K=None, proje_klasoru=None) -> dict[str, float]:
    out = dict(VARSAYILAN_OFSET)
    if K and isinstance(K.get("cpl"), dict) and isinstance(K["cpl"].get("ofset"), dict):
        for k, v in K["cpl"]["ofset"].items():
            out[str(k)] = float(v)
    if proje_klasoru:
        p = Path(proje_klasoru) / "cpl_ofset.toml"
        if p.exists():
            try:
                veri = tomllib.loads(p.read_text("utf-8"))
                for k, v in (veri.get("ofset") or veri).items():
                    if isinstance(v, (int, float)):
                        out[str(k)] = float(v)
            except Exception:
                pass
    return out


def _donus_ofseti(p, ofset: dict[str, float] | None) -> float:
    if not ofset:
        return 0.0
    hedef = f"{p.kilif} {p.lib} {p.deger}".upper()
    for desen, aci in ofset.items():
        if desen.upper() in hedef or re.search(desen, hedef, re.I):
            return float(aci)
    return 0.0


def lcsc(p):
    for a in LCSC_ALAN:
        v = p.param(a)
        m = re.match(r"^(?:LCSC[\s:#-]*)?(C\d{3,9})$", (v or "").strip(), re.I)     # "C284168" ya da "LCSC C284168"
        if m:
            return m.group(1).upper()
    return None


def dizilir_mi(ref, p, tur):
    if tur in ("fiducial", "test", "delik"):
        return False
    if DNP.search(p.deger or "") or DNP.search(str(p.param("Variant", "Fitted", "Populate", "DNP") or "")):
        return False
    return True


def satirlar(T, ofset=None):
    """(bom satırları, cpl satırları, dizilmeyen refler)"""
    grup = defaultdict(list)
    cpl, dis = [], []
    for ref in sorted(T.parcalar, key=lambda r: (re.sub(r"\d+", "", r), int(re.sub(r"\D", "", r) or 0))):
        p = T.parcalar[ref]
        t = PC.tur(p)
        if not dizilir_mi(ref, p, t):
            dis.append(ref)
            continue
        kod = lcsc(p) or ""
        grup[(p.deger or p.lib or "", p.kilif or "", kod)].append(ref)
        if p.x is not None:
            rot = (p.rot + _donus_ofseti(p, ofset)) % 360
            cpl.append(dict(Designator=ref, **{"Mid X": f"{p.x:.4f}mm", "Mid Y": f"{p.y:.4f}mm"},
                            Layer="Bottom" if p.yuz == "B" else "Top", Rotation=f"{rot:.0f}"))
    bom = [dict(Comment=k[0], Designator=",".join(v), Footprint=k[1], **{"LCSC Part #": k[2]}) for k, v in grup.items()]
    return bom, cpl, dis


def disa_aktar(T, klasor, ofset=None):
    klasor = Path(klasor)
    klasor.mkdir(parents=True, exist_ok=True)
    bom, cpl, _ = satirlar(T, ofset=ofset)
    ad = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in T.ad)
    yb, yc = klasor / f"{ad}_BOM_JLC.csv", klasor / f"{ad}_CPL_JLC.csv"
    with open(yb, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, ["Comment", "Designator", "Footprint", "LCSC Part #"])
        w.writeheader()
        w.writerows(bom)
    with open(yc, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, ["Designator", "Mid X", "Mid Y", "Layer", "Rotation"])
        w.writeheader()
        w.writerows(cpl)
    return yb, yc, len(bom), len(cpl)


_YY1_BASLIK = [
    "Designator", "Comment", "Footprint", "Mid X(mm)", "Mid Y(mm)", "Rotation",
    "Head", "FeederNo", "Mount Speed(%)", "Pick Height(mm)", "Place Height(mm)", "Mode", "Skip",
]


def neoden_yy1_satirlar(T, ofset=None):
    """NeoDen YY1 PnP satırlarını yüz bazında ({'Top': [...], 'Bottom': [...]}) döndürür."""
    out = {"Top": [], "Bottom": []}
    for ref in sorted(T.parcalar, key=lambda r: (re.sub(r"\d+", "", r), int(re.sub(r"\D", "", r) or 0))):
        p = T.parcalar[ref]
        t = PC.tur(p)
        if not dizilir_mi(ref, p, t) or p.x is None:
            continue
        rot = (p.rot + _donus_ofseti(p, ofset)) % 360
        yuz = "Bottom" if p.yuz == "B" else "Top"
        out[yuz].append({
            "Designator": ref,
            "Comment": p.deger or p.lib or "",
            "Footprint": p.kilif or "",
            "Mid X(mm)": f"{p.x:.3f}",
            "Mid Y(mm)": f"{p.y:.3f}",
            "Rotation": f"{rot:.1f}",
            "Head": "1",
            "FeederNo": "",
            "Mount Speed(%)": "100",
            "Pick Height(mm)": "0",
            "Place Height(mm)": "0",
            "Mode": "1",
            "Skip": "0",
        })
    return out


def neoden_yy1_aktar(T, klasor, ofset=None):
    """NeoDen YY1 için üst (ve varsa alt) yüz PnP CSV dosyalarını yazar."""
    klasor = Path(klasor)
    klasor.mkdir(parents=True, exist_ok=True)
    yuzler = neoden_yy1_satirlar(T, ofset=ofset)
    ad = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in T.ad)
    dosyalar = {}
    for yuz, rows in yuzler.items():
        if not rows:
            continue
        yol = klasor / f"{ad}_YY1_{yuz}.csv"
        with open(yol, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, _YY1_BASLIK)
            w.writeheader()
            w.writerows(rows)
        dosyalar[yuz] = (str(yol), len(rows))
    return dosyalar


def denetle(T, C):
    """BOM–CPL tutarlılığı: dizilecek her parçanın konumu, LCSC kodu, aynı LCSC'nin farklı değer/kılıfta kullanılması."""
    if not T.pcb_var:
        return []
    out = []
    bom, cpl, dis = satirlar(T)
    konumlu = {r["Designator"] for r in cpl}
    dizilecek = [r for satir in bom for r in satir["Designator"].split(",")]
    konumsuz = [r for r in dizilecek if r not in konumlu]
    if konumsuz:
        out.append(Bulgu("hata", "BOM-CPL-KONUM", f"{len(konumsuz)} parça BOM'da var, PCB'de konumu yok",
                         "Şematikte olup PCB'ye yerleştirilmemiş parçalar CPL'ye giremez; JLCPCB siparişi bekletir: "
                         + _kisalt(konumsuz) + ".", KAYNAK, refs=konumsuz))
    kodsuz = sorted({r for s in bom if not s["LCSC Part #"] for r in s["Designator"].split(",")
                     if C.tur.get(r) not in ("konnektor", "anahtar", "diger")})
    if kodsuz:
        out.append(Bulgu("bilgi", "BOM-LCSC", f"{len(kodsuz)} dizilecek parçanın LCSC kodu yok",
                         "JLCPCB dizgide parçayı LCSC kodundan eşler; kodsuz satırları sipariş ekranında elle aramak "
                         "gerekir ya da dizilmez: " + _kisalt(kodsuz) + ".", KAYNAK, refs=kodsuz))
    ayni = defaultdict(set)
    for s in bom:
        if s["LCSC Part #"]:
            ayni[s["LCSC Part #"]].add((s["Comment"], s["Footprint"]))
    cakisan = {k: v for k, v in ayni.items() if len({f for _, f in v}) > 1}
    if cakisan:
        out.append(Bulgu("uyari", "BOM-LCSC-CAKISMA", f"{len(cakisan)} LCSC kodu farklı kılıflarda kullanılmış",
                         "Aynı LCSC parçası iki farklı footprint'e atanmış: biri yanlış (ör. 0603 kod 0805 kılıfta). "
                         + "; ".join(f"{k}: " + ", ".join(sorted(f for _, f in v)) for k, v in list(cakisan.items())[:8]) + ".",
                         KAYNAK))
    alt = [r for r in cpl if r["Layer"] == "Bottom"]
    if alt and len(alt) < len(cpl):
        out.append(Bulgu("bilgi", "BOM-IKI-YUZ", f"Dizgi iki yüzde: {len(cpl) - len(alt)} üst, {len(alt)} alt parça",
                         "JLCPCB'de iki yüzlü dizgi ayrı ücretlendirilir ve alt yüz ikinci bir reflow geçirir. Alt yüzdeki "
                         "parçalar elle lehimlenebiliyorsa yalnız üst yüz sipariş edilebilir.", KAYNAK))
    # Yerel LCSC önbelleği varsa stok ve Basic/Extended uyarısı (ağa çıkmaz)
    from . import lcsc as _lcsc
    stoksuz, extended = [], []
    for s in bom:
        kod = s["LCSC Part #"]
        if not kod:
            continue
        kayit = _lcsc.bul(kod)
        if not kayit:
            continue
        if kayit.get("stok", 1) == 0:
            stoksuz.append(f"{kod} ({s['Designator']})")
        if not kayit.get("basic"):
            extended.append(kod)
    if stoksuz:
        out.append(Bulgu("uyari", "BOM-LCSC-STOK", f"{len(stoksuz)} LCSC parçası önbelleğe göre stokta yok",
                         _kisalt(stoksuz, 12) + ". Önbelleği güncelleyip alternatif parça seçin.", KAYNAK))
    if extended:
        out.append(Bulgu("bilgi", "BOM-LCSC-EXTENDED", f"{len(extended)} farklı Extended LCSC parçası (~${len(extended) * 3} kurulum ücreti)",
                         "JLCPCB her farklı Extended parça için ek besleyici (feeder) ücreti alır: "
                         + _kisalt(sorted(set(extended)), 12) + ".", KAYNAK))
    out.append(Bulgu("bilgi", "BOM-OZET", f"BOM {len(bom)} satır, CPL {len(cpl)} parça",
                     (f"Dizilmeyen (DNP / fiducial / test / delik): {_kisalt(dis, 20)}. " if dis else "")
                     + "Panelde 'JLC dosyaları' ile BOM ve CPL CSV'si üretilir. JLCPCB'nin dönüş açısı tanımı bazı "
                     "kılıflarda kütüphaneden farklıdır: siparişte dizgi önizlemesinde polariteyi ve yönü kontrol edin.",
                     KAYNAK))
    return out
