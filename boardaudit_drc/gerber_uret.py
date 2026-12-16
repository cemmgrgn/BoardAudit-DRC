"""PCB tasarım modelinden (Altium PcbDoc / KiCad .kicad_pcb) uygulama içi Gerber, Excellon,
IPC-D-356 ve JLCPCB uyumlu ZIP paketi üretici.

Harici CAD yazılımı açmadan standart RS-274X / X2 dosyalarını üretir:
  - Bakır: .GTL (üst), .GBL (alt), .G1..Gn (iç sinyal), .GP1..GPn (iç düzlem)
  - Maske: .GTS / .GBS (ayarlanabilir maske genişlemesi ve tented via seçeneği)
  - Pasta: .GTP / .GBP (ayarlanabilir daraltma ve büyük termal pad pencere bölme)
  - Serigrafi: .GTO / .GBO (çizgiler + gömülü vektör yazı karakter seti)
  - Dış hat: .GKO
  - Delik: -Drill.DRL (Excellon METRIC 4:4, PLATED / NON_PLATED)
  - Netlist: .ipc (IPC-D-356, Gerber DFM öz-doğrulaması için)
"""
from __future__ import annotations

import math
import shutil
import subprocess
import zipfile
from dataclasses import dataclass
from pathlib import Path

from .model import Tasarim


@dataclass
class GerberAyar:
    maske_genisleme_mm: float = 0.05     # pad çevresi lehim maskesi açıklığı (+)
    tented_via: bool = True              # True = via'lar maskeyle kapalı, False = açık
    pasta_daraltma_mm: float = 0.0       # pasta açıklığı farkı (negatif = daralt)
    termal_pasta_bol: bool = False       # >= 4 mm² büyük SMD pad'lerde 2×2 pencere (%70)
    serigrafi_yazi: bool = True          # serigrafi yazılarını vektör fontla çiz
    ipc_ekle: bool = True                # IPC-D-356 netlist dosyası üret
    kicad_cli_kullan: bool = False       # KiCad kuruluysa kicad-cli motorunu kullan


# Minimal tek çizgi vektör (stroke) font: 0..1 x 0..1 yerel koordinatlar
_FONT: dict[str, list[list[tuple[float, float]]]] = {
    "0": [[(0.15, 0), (0.85, 0), (0.85, 1), (0.15, 1), (0.15, 0)], [(0.2, 0.2), (0.8, 0.8)]],
    "1": [[(0.3, 0.8), (0.55, 1), (0.55, 0)], [(0.25, 0), (0.85, 0)]],
    "2": [[(0.15, 0.8), (0.35, 1), (0.75, 1), (0.85, 0.8), (0.85, 0.6), (0.15, 0), (0.85, 0)]],
    "3": [[(0.15, 0.9), (0.75, 1), (0.85, 0.75), (0.6, 0.52), (0.35, 0.52)], [(0.6, 0.52), (0.85, 0.25), (0.75, 0), (0.15, 0.1)]],
    "4": [[(0.7, 0), (0.7, 1), (0.15, 0.35), (0.9, 0.35)]],
    "5": [[(0.85, 1), (0.2, 1), (0.15, 0.55), (0.7, 0.55), (0.85, 0.35), (0.75, 0), (0.15, 0.05)]],
    "6": [[(0.8, 0.95), (0.3, 1), (0.15, 0.6), (0.15, 0.1), (0.75, 0), (0.85, 0.3), (0.7, 0.55), (0.15, 0.55)]],
    "7": [[(0.15, 1), (0.85, 1), (0.35, 0)]],
    "8": [[(0.2, 0.52), (0.8, 0.52), (0.85, 0.8), (0.7, 1), (0.3, 1), (0.15, 0.8), (0.2, 0.52), (0.15, 0.2), (0.3, 0), (0.7, 0), (0.85, 0.2), (0.8, 0.52)]],
    "9": [[(0.85, 0.5), (0.25, 0.5), (0.15, 0.75), (0.3, 1), (0.75, 1), (0.85, 0.7), (0.85, 0.2), (0.65, 0), (0.2, 0.05)]],
    "A": [[(0.1, 0), (0.5, 1), (0.9, 0)], [(0.26, 0.35), (0.74, 0.35)]],
    "B": [[(0.15, 0), (0.15, 1), (0.7, 1), (0.85, 0.82), (0.7, 0.55), (0.15, 0.55)], [(0.7, 0.55), (0.88, 0.28), (0.7, 0), (0.15, 0)]],
    "C": [[(0.85, 0.85), (0.65, 1), (0.3, 1), (0.15, 0.75), (0.15, 0.25), (0.3, 0), (0.65, 0), (0.85, 0.15)]],
    "D": [[(0.15, 0), (0.15, 1), (0.6, 1), (0.85, 0.75), (0.85, 0.25), (0.6, 0), (0.15, 0)]],
    "E": [[(0.85, 1), (0.15, 1), (0.15, 0), (0.85, 0)], [(0.15, 0.52), (0.7, 0.52)]],
    "F": [[(0.85, 1), (0.15, 1), (0.15, 0)], [(0.15, 0.52), (0.7, 0.52)]],
    "G": [[(0.85, 0.85), (0.65, 1), (0.3, 1), (0.15, 0.75), (0.15, 0.25), (0.3, 0), (0.75, 0), (0.85, 0.25), (0.85, 0.48), (0.55, 0.48)]],
    "H": [[(0.15, 0), (0.15, 1)], [(0.85, 0), (0.85, 1)], [(0.15, 0.52), (0.85, 0.52)]],
    "I": [[(0.3, 1), (0.7, 1)], [(0.5, 1), (0.5, 0)], [(0.3, 0), (0.7, 0)]],
    "J": [[(0.25, 1), (0.85, 1)], [(0.65, 1), (0.65, 0.2), (0.45, 0), (0.2, 0.15)]],
    "K": [[(0.15, 0), (0.15, 1)], [(0.85, 1), (0.15, 0.45), (0.85, 0)]],
    "L": [[(0.15, 1), (0.15, 0), (0.85, 0)]],
    "M": [[(0.1, 0), (0.1, 1), (0.5, 0.45), (0.9, 1), (0.9, 0)]],
    "N": [[(0.15, 0), (0.15, 1), (0.85, 0), (0.85, 1)]],
    "O": [[(0.3, 0), (0.7, 0), (0.85, 0.25), (0.85, 0.75), (0.7, 1), (0.3, 1), (0.15, 0.75), (0.15, 0.25), (0.3, 0)]],
    "P": [[(0.15, 0), (0.15, 1), (0.72, 1), (0.85, 0.8), (0.85, 0.62), (0.72, 0.48), (0.15, 0.48)]],
    "Q": [[(0.3, 0), (0.7, 0), (0.85, 0.25), (0.85, 0.75), (0.7, 1), (0.3, 1), (0.15, 0.75), (0.15, 0.25), (0.3, 0)], [(0.55, 0.25), (0.9, 0)]],
    "R": [[(0.15, 0), (0.15, 1), (0.72, 1), (0.85, 0.78), (0.72, 0.52), (0.15, 0.52)], [(0.55, 0.52), (0.85, 0)]],
    "S": [[(0.85, 0.85), (0.65, 1), (0.3, 1), (0.15, 0.8), (0.3, 0.55), (0.7, 0.45), (0.85, 0.25), (0.7, 0), (0.3, 0), (0.15, 0.15)]],
    "T": [[(0.1, 1), (0.9, 1)], [(0.5, 1), (0.5, 0)]],
    "U": [[(0.15, 1), (0.15, 0.2), (0.35, 0), (0.65, 0), (0.85, 0.2), (0.85, 1)]],
    "V": [[(0.1, 1), (0.5, 0), (0.9, 1)]],
    "W": [[(0.08, 1), (0.28, 0), (0.5, 0.55), (0.72, 0), (0.92, 1)]],
    "X": [[(0.15, 1), (0.85, 0)], [(0.15, 0), (0.85, 1)]],
    "Y": [[(0.12, 1), (0.5, 0.52), (0.88, 1)], [(0.5, 0.52), (0.5, 0)]],
    "Z": [[(0.15, 1), (0.85, 1), (0.15, 0), (0.85, 0)]],
    "-": [[(0.2, 0.5), (0.8, 0.5)]],
    "+": [[(0.2, 0.5), (0.8, 0.5)], [(0.5, 0.2), (0.5, 0.8)]],
    ".": [[(0.45, 0.05), (0.55, 0.05), (0.55, 0.15), (0.45, 0.15), (0.45, 0.05)]],
    "_": [[(0.1, 0.05), (0.9, 0.05)]],
    "/": [[(0.2, 0), (0.8, 1)]],
}


def _g(v: float) -> str:
    return str(int(round(v * 1_000_000)))


class _GerberYazici:
    """RS-274X / X2 tek katman yazıcısı (MM, FSLAX46Y46)."""

    def __init__(self, islev: str, polarite: str = "Positive"):
        self.islev = islev
        self.polarite = polarite
        self.ap_harita: dict[tuple, int] = {}
        self.ap_satir: list[str] = []
        self.rot_makro = False
        self.komutlar: list[str] = []
        self.aktif_ap: int | None = None
        self.pol = "D"

    def _pol_ayarla(self, pol: str):
        if self.pol != pol:
            self.komutlar.append(f"%LP{pol}*%")
            self.pol = pol

    def ap_al(self, tip: str, *p: float) -> int:
        anahtar = (tip,) + tuple(round(float(v), 4) for v in p)
        if anahtar in self.ap_harita:
            return self.ap_harita[anahtar]
        kod = 10 + len(self.ap_harita)
        self.ap_harita[anahtar] = kod
        if tip == "C":
            self.ap_satir.append(f"%ADD{kod}C,{max(anahtar[1], 0.01):.4f}*%")
        elif tip == "R":
            self.ap_satir.append(f"%ADD{kod}R,{max(anahtar[1], 0.01):.4f}X{max(anahtar[2], 0.01):.4f}*%")
        elif tip == "O":
            self.ap_satir.append(f"%ADD{kod}O,{max(anahtar[1], 0.01):.4f}X{max(anahtar[2], 0.01):.4f}*%")
        elif tip == "RR":
            self.rot_makro = True
            self.ap_satir.append(f"%ADD{kod}ROTRECT,{max(anahtar[1], 0.01):.4f}X{max(anahtar[2], 0.01):.4f}X{anahtar[3]:.2f}*%")
        return kod

    def _sec(self, kod: int):
        if self.aktif_ap != kod:
            self.komutlar.append(f"D{kod}*")
            self.aktif_ap = kod

    def flas_daire(self, x: float, y: float, cap: float, pol: str = "D"):
        if cap <= 0:
            return
        self._pol_ayarla(pol)
        self._sec(self.ap_al("C", cap))
        self.komutlar.append(f"X{_g(x)}Y{_g(y)}D03*")

    def flas_pad(self, x: float, y: float, w: float, h: float, rot: float, sekil: str, pol: str = "D"):
        if w <= 0 or h <= 0:
            return
        self._pol_ayarla(pol)
        rot = rot % 360.0
        if sekil == "yuvarlak" and abs(w - h) < 1e-3:
            self._sec(self.ap_al("C", w))
            self.komutlar.append(f"X{_g(x)}Y{_g(y)}D03*")
            return
        if sekil == "yuvarlak":
            if abs(rot % 180.0) < 0.5:
                self._sec(self.ap_al("O", w, h))
                self.komutlar.append(f"X{_g(x)}Y{_g(y)}D03*")
                return
            if abs((rot % 180.0) - 90.0) < 0.5:
                self._sec(self.ap_al("O", h, w))
                self.komutlar.append(f"X{_g(x)}Y{_g(y)}D03*")
                return
            # Keyfi açılı oval -> çokgen bölge
            r = min(w, h) / 2.0
            L = max(w, h) / 2.0 - r
            pts_l = []
            for k in range(13):
                a = -math.pi / 2 + math.pi * k / 12
                pts_l.append((L + r * math.cos(a), r * math.sin(a)) if w >= h else (r * math.sin(a), L + r * math.cos(a)))
            for k in range(13):
                a = math.pi / 2 + math.pi * k / 12
                pts_l.append((-L + r * math.cos(a), r * math.sin(a)) if w >= h else (r * math.sin(a), -L + r * math.cos(a)))
            rad = math.radians(rot)
            c, s = math.cos(rad), math.sin(rad)
            self.bolge([(x + px * c - py * s, y + px * s + py * c) for px, py in pts_l], pol=pol)
            return
        # Dikdörtgen
        if abs(rot % 180.0) < 0.5:
            self._sec(self.ap_al("R", w, h))
        elif abs((rot % 180.0) - 90.0) < 0.5:
            self._sec(self.ap_al("R", h, w))
        else:
            self._sec(self.ap_al("RR", w, h, rot))
        self.komutlar.append(f"X{_g(x)}Y{_g(y)}D03*")

    def cizgi(self, pts: list[tuple[float, float]], w: float, pol: str = "D"):
        if len(pts) < 2 or w <= 0:
            return
        self._pol_ayarla(pol)
        self._sec(self.ap_al("C", w))
        self.komutlar.append(f"G01*X{_g(pts[0][0])}Y{_g(pts[0][1])}D02*")
        for x, y in pts[1:]:
            self.komutlar.append(f"X{_g(x)}Y{_g(y)}D01*")

    def bolge(self, pts: list[tuple[float, float]], delikler: list | None = None, pol: str = "D"):
        if len(pts) < 3:
            return
        self._pol_ayarla(pol)
        self.komutlar.append("G36*")
        self.komutlar.append(f"G01*X{_g(pts[0][0])}Y{_g(pts[0][1])}D02*")
        for x, y in pts[1:]:
            self.komutlar.append(f"X{_g(x)}Y{_g(y)}D01*")
        if pts[-1] != pts[0]:
            self.komutlar.append(f"X{_g(pts[0][0])}Y{_g(pts[0][1])}D01*")
        self.komutlar.append("G37*")
        if delikler:
            ters = "C" if pol == "D" else "D"
            for h in delikler:
                if len(h) >= 3:
                    self.bolge(h, delikler=None, pol=ters)
            self._pol_ayarla(pol)

    def metin_yaz(self, metin: str, x: float, y: float, h: float, kalinlik: float, rot: float = 0.0, ayna: bool = False):
        metin = metin.upper().strip()
        if not metin or h <= 0:
            return
        w_harf = h * 0.65
        adim = h * 0.82
        rad = math.radians(rot)
        c, s = math.cos(rad), math.sin(rad)
        kal = max(kalinlik, 0.12)
        for idx, ch in enumerate(metin):
            cizimler = _FONT.get(ch)
            if not cizimler:
                continue
            ox = idx * adim
            for seg in cizimler:
                pts = []
                for ux, uy in seg:
                    lx = ox + ux * w_harf
                    if ayna:
                        lx = -lx
                    ly = uy * h
                    pts.append((x + lx * c - ly * s, y + lx * s + ly * c))
                self.cizgi(pts, kal)

    def metin(self) -> str:
        bas = [
            "G04 BoardAudit-DRC tarafindan uretildi*",
            f"%TF.FileFunction,{self.islev}*%",
            f"%TF.FilePolarity,{self.polarite}*%",
            "%TF.GenerationSoftware,BoardAudit-DRC,0.4*%",
            "%FSLAX46Y46*%",
            "%MOMM*%",
        ]
        if self.rot_makro:
            bas.append("%AMROTRECT*21,1,$1,$2,0,0,$3*%")
        bas.extend(self.ap_satir)
        bas.append("%LPD*%")
        return "\n".join(bas + self.komutlar + ["M02*", ""])


def _excellon_yaz(pth: list[tuple[float, float, float]], npth: list[tuple[float, float, float]]) -> str:
    """METRIC 4:4 (8 basamaklı kesin biçim) Excellon delik dosyası üretir."""
    takim_pth = sorted({round(d, 3) for _, _, d in pth if d > 0})
    takim_npth = sorted({round(d, 3) for _, _, d in npth if d > 0})
    satir = ["M48", ";FILE_FORMAT=4:4", "METRIC,TZ"]
    t_no = 1
    pth_harita, npth_harita = {}, {}
    if takim_pth:
        satir.append(";TYPE=PLATED")
        for d in takim_pth:
            pth_harita[d] = t_no
            satir.append(f"T{t_no:02d}C{d:.4f}")
            t_no += 1
    if takim_npth:
        satir.append(";TYPE=NON_PLATED")
        for d in takim_npth:
            npth_harita[d] = t_no
            satir.append(f"T{t_no:02d}C{d:.4f}")
            t_no += 1
    satir.append("%")

    def _xy(v: float) -> str:
        iv = int(round(v * 10000))
        return f"-{abs(iv):08d}" if iv < 0 else f"{iv:08d}"

    for d in takim_pth:
        satir.append(f"T{pth_harita[d]:02d}")
        for x, y, dd in pth:
            if round(dd, 3) == d:
                satir.append(f"X{_xy(x)}Y{_xy(y)}")
    for d in takim_npth:
        satir.append(f"T{npth_harita[d]:02d}")
        for x, y, dd in npth:
            if round(dd, 3) == d:
                satir.append(f"X{_xy(x)}Y{_xy(y)}")
    satir += ["T00", "M30", ""]
    return "\n".join(satir)


def _ipc356_yaz(T: Tasarim, fy) -> str:
    """PCB pad netlist'inden IPC-D-356 (0.001 mm) netlist dosyası üretir."""
    satir = ["C  BoardAudit-DRC IPC-D-356", "P  UNITS CUST 1"]

    def _c(v: float) -> str:
        iv = int(round(v * 1000))
        return f"{'+' if iv >= 0 else '-'}{abs(iv):06d}"

    for p in T.padler:
        if not p.net:
            continue
        kod = "317" if p.delik > 0 else "327"
        acc = "A00" if p.delik > 0 else ("A02" if p.yuz == "B" else "A01")
        net = p.net[:14].ljust(14)
        ref = (p.ref or "VIA")[:6].ljust(6)
        pin = (p.pin or "1")[:4].ljust(4)
        satir.append(f"{kod}{net}   {ref} {pin}      {acc}X{_c(p.x)}Y{_c(fy(p.y))}")
    satir += ["999", ""]
    return "\n".join(satir)


def _kicad_cli_uret(pcb_yolu: Path, hedef: Path, ad: str, ayar: GerberAyar) -> dict | None:
    cli = shutil.which("kicad-cli")
    if not cli or not pcb_yolu.exists():
        return None
    hedef.mkdir(parents=True, exist_ok=True)
    r1 = subprocess.run([cli, "pcb", "export", "gerbers", "--output", str(hedef), str(pcb_yolu)],
                        capture_output=True, text=True, timeout=60)
    r2 = subprocess.run([cli, "pcb", "export", "drill", "--output", str(hedef), "--format", "excellon",
                         "--drill-origin", "absolute", "--excellon-units", "mm", str(pcb_yolu)],
                        capture_output=True, text=True, timeout=60)
    if r1.returncode != 0 or r2.returncode != 0:
        return None
    zip_yol = hedef / f"{ad}_JLCPCB.zip"
    dosyalar = [p for p in sorted(hedef.iterdir()) if p.is_file() and p.suffix.lower() != ".zip"]
    with zipfile.ZipFile(zip_yol, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for f in dosyalar:
            zf.write(f, f.name)
    return dict(klasor=str(hedef), zip=str(zip_yol), dosyalar=[f.name for f in dosyalar], motor="kicad-cli")


def uret(T: Tasarim, hedef_klasor, ayar: GerberAyar | None = None, pcb_yolu=None) -> dict:
    """Tasarim modelinden RS-274X Gerber + Excellon + IPC-D-356 + JLCPCB ZIP üretir."""
    if not T.pcb_var:
        raise ValueError("Bu projede PCB verisi yok: Gerber üretilemez.")
    ayar = ayar or GerberAyar()
    hedef = Path(hedef_klasor)
    if hedef.exists():
        shutil.rmtree(hedef, ignore_errors=True)
    hedef.mkdir(parents=True, exist_ok=True)
    ad = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in T.ad) or "kart"

    if ayar.kicad_cli_kullan and T.kaynak == "kicad" and pcb_yolu:
        res = _kicad_cli_uret(Path(pcb_yolu), hedef, ad, ayar)
        if res is not None:
            return res

    x0, y0, x1, y1 = T.kenar_kutusu()
    # Altium: y yukarı (değişmez); KiCad: y aşağı (Gerber y yukarıya çevir)
    fy = (lambda y: y) if T.y_yukari else (lambda y: y1 + y0 - y)
    frot = (lambda r: r) if T.y_yukari else (lambda r: (-r) % 360.0)
    fpts = lambda pts: [(x, fy(y)) for x, y in pts]

    katmanlar = T.katmanlar or [("Top", "sinyal"), ("Bottom", "sinyal")]
    n_kat = len(katmanlar)
    ust_ad = katmanlar[0][0]
    alt_ad = katmanlar[-1][0]
    yazilan: list[Path] = []

    def kaydet(dosya_adi: str, icerik: str):
        p = hedef / dosya_adi
        p.write_text(icerik, "utf-8")
        yazilan.append(p)

    # Dış hat poligonu (iç düzlemler için)
    kart_poly = None
    if T.kenar:
        try:
            import shapely
            from shapely.geometry import MultiLineString
            ml = MultiLineString([[(round(a, 3), round(fy(b), 3)), (round(c, 3), round(fy(d), 3))]
                                  for a, b, c, d in T.kenar])
            polys = sorted(shapely.polygonize(list(shapely.unary_union(ml).geoms)).geoms, key=lambda g: -g.area)
            if polys:
                kart_poly = polys[0]
        except Exception:
            kart_poly = None

    # ---- 1. Bakır katmanlar
    ic_sinyal_no = 0
    ic_duzlem_no = 0
    for idx, (kat, tur) in enumerate(katmanlar):
        sira = idx + 1
        if idx == 0:
            uz, islev = "GTL", f"Copper,L1,Top"
        elif idx == n_kat - 1 and n_kat > 1:
            uz, islev = "GBL", f"Copper,L{n_kat},Bot"
        elif tur == "duzlem":
            ic_duzlem_no += 1
            uz, islev = f"GP{ic_duzlem_no}", f"Copper,L{sira},Inr,Plane"
        else:
            ic_sinyal_no += 1
            uz, islev = f"G{ic_sinyal_no}", f"Copper,L{sira},Inr"

        w = _GerberYazici(islev)
        # İç düzlem (pozitif döküm + farklı net deliklerde anti-pad kesimi)
        if tur == "duzlem":
            duz_net = next((b.net for b in T.bolgeler if b.katman == kat and not b.dokum), None)
            if kart_poly is not None:
                ic_kart = kart_poly.buffer(-0.25)
                if not ic_kart.is_empty:
                    pg = ic_kart if ic_kart.geom_type == "Polygon" else max(ic_kart.geoms, key=lambda q: q.area)
                    w.bolge(list(pg.exterior.coords))
            # Farklı netteki delikli pad ve via'lar için anti-pad kesimi
            for p in T.padler:
                if p.delik > 0 and (not p.kaplamali or (duz_net and p.net != duz_net)):
                    w.flas_daire(p.x, fy(p.y), p.delik + 0.5, pol="C")
            for v in T.vialar:
                if duz_net and v.net != duz_net:
                    w.flas_daire(v.x, fy(v.y), v.delik + 0.5, pol="C")
            kaydet(f"{ad}.{uz}", w.metin())
            continue

        # Bakır dökümler
        for b in T.bolgeler:
            if b.dokum and b.katman == kat and len(b.nokta) >= 3:
                w.bolge(fpts(b.nokta), [fpts(h) for h in b.delikler if len(h) >= 3])
        # İzler ve ek bakır
        for i in T.izler + T.ek_bakir:
            if i.katman == kat and i.w > 0:
                w.cizgi(fpts(i.noktalar()), i.w)
        # Pad'ler
        dis_kat = kat in (ust_ad, alt_ad)
        for p in T.padler:
            if p.delik > 0 and not p.kaplamali:
                continue
            uygun = (p.yuz == "*") or (p.yuz == "T" and kat == ust_ad) or (p.yuz == "B" and kat == alt_ad)
            if not uygun:
                continue
            pw = p.w if (dis_kat or p.ic_w <= 0) else p.ic_w
            ph = p.h if (dis_kat or p.ic_h <= 0) else p.ic_h
            w.flas_pad(p.x, fy(p.y), pw, ph, frot(p.rot), p.sekil)
        # Via'lar
        for v in T.vialar:
            w.flas_daire(v.x, fy(v.y), v.cap)
        kaydet(f"{ad}.{uz}", w.metin())

    # ---- 2. Lehim maskesi (.GTS / .GBS)
    mg = float(ayar.maske_genisleme_mm)
    for yz, uz, islev in (("T", "GTS", "Soldermask,Top"), ("B", "GBS", "Soldermask,Bot")):
        w = _GerberYazici(islev, polarite="Negative")
        for p in T.padler:
            if p.yuz not in (yz, "*"):
                continue
            if p.delik > 0 and not p.kaplamali and p.w <= 0:
                w.flas_daire(p.x, fy(p.y), p.delik + 2 * mg)
            elif p.w > 0 and p.h > 0:
                w.flas_pad(p.x, fy(p.y), max(p.w + 2 * mg, 0.05), max(p.h + 2 * mg, 0.05), frot(p.rot), p.sekil)
        if not ayar.tented_via:
            for v in T.vialar:
                w.flas_daire(v.x, fy(v.y), max(v.cap + 2 * mg, v.delik + 0.1))
        kaydet(f"{ad}.{uz}", w.metin())

    # ---- 3. Krem lehim / pasta (.GTP / .GBP)
    pd = float(ayar.pasta_daraltma_mm)
    for yz, uz, islev in (("T", "GTP", "Paste,Top"), ("B", "GBP", "Paste,Bot")):
        w = _GerberYazici(islev)
        for p in T.padler:
            if p.delik > 0 or p.yuz != yz or p.w <= 0 or p.h <= 0:
                continue
            pw, ph = max(p.w + 2 * pd, 0.05), max(p.h + 2 * pd, 0.05)
            if ayar.termal_pasta_bol and (pw * ph) >= 4.0 and abs(p.rot % 90.0) < 0.5:
                # Büyük termal pad: %70 dolulukla 2×2 pencere ızgarası
                ew, eh = (pw, ph) if abs(p.rot % 180.0) < 0.5 else (ph, pw)
                cw, ch = ew * 0.42, eh * 0.42
                ox, oy = ew * 0.24, eh * 0.24
                for sx in (-1, 1):
                    for sy in (-1, 1):
                        w.flas_pad(p.x + sx * ox, fy(p.y) + sy * oy, cw, ch, 0.0, "dikdortgen")
            else:
                w.flas_pad(p.x, fy(p.y), pw, ph, frot(p.rot), p.sekil)
        kaydet(f"{ad}.{uz}", w.metin())

    # ---- 4. Serigrafi (.GTO / .GBO)
    for yz, uz, islev in (("T", "GTO", "Legend,Top"), ("B", "GBO", "Legend,Bot")):
        w = _GerberYazici(islev)
        for syz, i in T.serigrafi:
            if syz == yz and i.w > 0:
                w.cizgi(fpts(i.noktalar()), max(i.w, 0.12))
        if ayar.serigrafi_yazi:
            for yz_o in T.yazilar:
                if yz_o.yuz == yz and yz_o.metin.strip():
                    w.metin_yaz(yz_o.metin, yz_o.x, fy(yz_o.y), yz_o.yukseklik, yz_o.kalinlik,
                                frot(yz_o.rot), ayna=yz_o.ayna)
        kaydet(f"{ad}.{uz}", w.metin())

    # ---- 5. Dış hat (.GKO)
    w_dis = _GerberYazici("Profile,NP")
    if T.kenar:
        for a, b, c, d in T.kenar:
            w_dis.cizgi([(a, fy(b)), (c, fy(d))], 0.10)
    else:
        w_dis.cizgi([(x0, fy(y0)), (x1, fy(y0)), (x1, fy(y1)), (x0, fy(y1)), (x0, fy(y0))], 0.10)
    kaydet(f"{ad}.GKO", w_dis.metin())

    # ---- 6. Excellon delik dosyası (-Drill.DRL)
    pth = [(v.x, fy(v.y), v.delik) for v in T.vialar if v.delik > 0] + [
        (p.x, fy(p.y), p.delik) for p in T.padler if p.delik > 0 and p.kaplamali
    ]
    npth = [(p.x, fy(p.y), p.delik) for p in T.padler if p.delik > 0 and not p.kaplamali]
    kaydet(f"{ad}-Drill.DRL", _excellon_yaz(pth, npth))

    # ---- 7. IPC-D-356 netlist (.ipc)
    if ayar.ipc_ekle:
        kaydet(f"{ad}.ipc", _ipc356_yaz(T, fy))

    # ---- 8. JLCPCB ZIP arşivi
    zip_yol = hedef / f"{ad}_JLCPCB.zip"
    with zipfile.ZipFile(zip_yol, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for f in yazilan:
            zf.write(f, f.name)

    return dict(
        klasor=str(hedef),
        zip=str(zip_yol),
        zip_ad=zip_yol.name,
        dosyalar=[f.name for f in yazilan],
        motor="yerlesik",
        ayar=dict(
            maske_genisleme_mm=ayar.maske_genisleme_mm,
            tented_via=ayar.tented_via,
            pasta_daraltma_mm=ayar.pasta_daraltma_mm,
            termal_pasta_bol=ayar.termal_pasta_bol,
            serigrafi_yazi=ayar.serigrafi_yazi,
            ipc_ekle=ayar.ipc_ekle,
        ),
    )
