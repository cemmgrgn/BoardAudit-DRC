"""Gerber (RS-274X / X2) ve Excellon delik dosyalarını okur, katmanları tanır, eksik dosya denetimi yapar ve
2D/3D görünüm için katman maskeleri üretir.

- Gerber: FS / MO, C R O P aperture'lar ve aperture makroları (1 daire, 4 çokgen, 5 düzgün çokgen, 7 termal,
  20 / 21 çizgi), G01 / G02 / G03 (G74 / G75), bölgeler (G36 / G37), LPD / LPC polaritesi, negatif dosya.
- Excellon: M48 başlık, METRIC / INCH, LZ / TZ, Altium FILE_FORMAT ve ;TYPE=PLATED / NON_PLATED, KiCad
  ondalıklı koordinatlar, G85 ve G00 / G01 + M15 / M16 frezeli slotlar.
- Katman tanıma: önce X2 FileFunction (dosya başlığında ya da Altium'un G04 #@! yorumunda), sonra dosya adı
  (Altium / Protel uzantıları, KiCad, EasyEDA adları), sonra içerik (M48 ise delik).

Dosyalar yalnız okunur; yüklenen dosyalar raporlar/gerber/<kart>/ altına kopyalanır.
"""
from __future__ import annotations

import ast
import math
import operator as _op
import os
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from .denetimler import Bulgu, _kisalt

GERBER_UZ = {".gbr", ".ger", ".pho", ".art", ".gtl", ".gbl", ".gts", ".gbs", ".gto", ".gbo", ".gtp", ".gbp",
             ".gko", ".gml", ".gm", ".gbrjob"}
DELIK_UZ = {".drl", ".xln", ".nc", ".exc", ".drd", ".txt", ".tap"}
YOKSAY = re.compile(r"\.(GD\d+|GG\d+|GPT|GPB|DRR|EXTREP|REP|RUL|LDP|APR|APR_LIB|ZIP|PDF|CSV|HTML?|JSON|GBRJOB|"
                    r"PNG|JPE?G|SVG|STEP|STP|LOG)$", re.I)
KAYNAK = "JLCPCB Gerber gereksinimleri"


# =========================================================================== Gerber
@dataclass
class Aperture:
    tip: str
    p: list
    macro: list | None = None   # [(kod, [parametreler])] çözülmüş makro ilkelleri


@dataclass
class GerberDosya:
    ad: str
    yol: str
    birim: str = "MM"
    fs: tuple = (3, 6)
    sifir: str = "L"
    islevi: str | None = None       # X2 FileFunction (ham)
    sira: int | None = None         # Altium Layer_Physical_Order
    negatif: bool = False
    nesne: list = field(default_factory=list)   # (polarite, tür, veri)
    ap_kullanim: dict = field(default_factory=dict)
    uyarilar: list = field(default_factory=list)
    yazilim: str | None = None

    def kutu(self, yalniz=("cizgi", "flas", "bolge")):
        xs, ys = [], []
        for pol, tur, v in self.nesne:
            if tur not in yalniz:
                continue
            if tur == "flas":
                (x, y), r = v[1], _ap_yaricap(v[0])
                xs += [x - r, x + r]
                ys += [y - r, y + r]
            elif tur == "cizgi":
                r = _ap_yaricap(v[0])
                for x, y in v[1]:
                    xs += [x - r, x + r]
                    ys += [y - r, y + r]
            else:
                for c in v:
                    for x, y in c:
                        xs.append(x)
                        ys.append(y)
        if not xs:
            return None
        return min(xs), min(ys), max(xs), max(ys)


def _ap_yaricap(ap):
    if ap is None:
        return 0.0
    if ap.tip == "C":
        return ap.p[0] / 2 if ap.p else 0.0
    if ap.tip in ("R", "O"):
        return math.hypot(ap.p[0], ap.p[1] if len(ap.p) > 1 else ap.p[0]) / 2
    if ap.tip == "P":
        return ap.p[0] / 2
    if ap.macro:
        r = 0.0
        for kod, prm in ap.macro:
            for x, y in _makro_noktalari(kod, prm, kaba=True):
                r = max(r, math.hypot(x, y))
        return r
    return 0.0


_BINOP = {ast.Add: _op.add, ast.Sub: _op.sub, ast.Mult: _op.mul, ast.Div: _op.truediv}
_UNOP = {ast.UAdd: _op.pos, ast.USub: _op.neg}


def _ifade(s, deg):
    s = s.strip().replace("x", "*").replace("X", "*")
    s = re.sub(r"\$(\d+)", lambda m: repr(float(deg.get(int(m.group(1)), 0.0))), s)

    def _coz(n):
        if isinstance(n, ast.Expression):
            return _coz(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return float(n.value)
        if isinstance(n, ast.UnaryOp) and type(n.op) in _UNOP:
            return _UNOP[type(n.op)](_coz(n.operand))
        if isinstance(n, ast.BinOp) and type(n.op) in _BINOP:
            b = _coz(n.right)
            if isinstance(n.op, ast.Div) and b == 0:
                raise ValueError("makro ifadesinde sıfıra bölme")
            return _BINOP[type(n.op)](_coz(n.left), b)
        raise ValueError(f"makro ifadesi çözülemedi: {s}")

    try:
        return float(_coz(ast.parse(s, mode="eval")))
    except (SyntaxError, TypeError, ValueError, ZeroDivisionError, OverflowError) as e:
        raise ValueError(f"makro ifadesi çözülemedi: {s}") from e


def _makro_coz(govde, parametreler):
    deg = {i + 1: v for i, v in enumerate(parametreler)}
    out = []
    for satir in govde:
        satir = satir.strip()
        if not satir or satir.startswith("0"):
            continue
        m = re.match(r"^\$(\d+)\s*=(.+)$", satir)
        if m:
            deg[int(m.group(1))] = _ifade(m.group(2), deg)
            continue
        parca = satir.split(",")
        try:
            kod = int(parca[0])
            out.append((kod, [_ifade(x, deg) for x in parca[1:] if x.strip()]))
        except ValueError:
            continue
    return out


def _don(pts, aci):
    if not aci:
        return pts
    c, s = math.cos(math.radians(aci)), math.sin(math.radians(aci))
    return [(x * c - y * s, x * s + y * c) for x, y in pts]


def _daire(cx, cy, r, n=None):
    n = n or max(12, min(64, int(r * 40)))
    return [(cx + r * math.cos(2 * math.pi * i / n), cy + r * math.sin(2 * math.pi * i / n)) for i in range(n)]


def _makro_noktalari(kod, p, kaba=False):
    """makro ilkelini (pozlama hariç) yerel mm koordinatında çokgene çevirir"""
    try:
        if kod == 1:          # daire: exp, çap, x, y, [rot]
            pts = _daire(p[2], p[3], p[1] / 2, 12 if kaba else None)
            return _don(pts, p[4] if len(p) > 4 else 0)
        if kod in (20, 2):    # vektör çizgi: exp, w, x1, y1, x2, y2, rot
            w, x1, y1, x2, y2, rot = p[1], p[2], p[3], p[4], p[5], (p[6] if len(p) > 6 else 0)
            L = math.hypot(x2 - x1, y2 - y1) or 1e-9
            nx, ny = -(y2 - y1) / L * w / 2, (x2 - x1) / L * w / 2
            return _don([(x1 + nx, y1 + ny), (x2 + nx, y2 + ny), (x2 - nx, y2 - ny), (x1 - nx, y1 - ny)], rot)
        if kod == 21:         # merkez çizgisi: exp, w, h, cx, cy, rot
            w, h, cx, cy, rot = p[1], p[2], p[3], p[4], (p[5] if len(p) > 5 else 0)
            return _don([(cx - w / 2, cy - h / 2), (cx + w / 2, cy - h / 2), (cx + w / 2, cy + h / 2),
                         (cx - w / 2, cy + h / 2)], rot)
        if kod == 22:         # alt sol köşe çizgisi (eski)
            w, h, x, y, rot = p[1], p[2], p[3], p[4], (p[5] if len(p) > 5 else 0)
            return _don([(x, y), (x + w, y), (x + w, y + h), (x, y + h)], rot)
        if kod == 4:          # çokgen: exp, n, x0, y0, ..., rot
            n = int(p[1])
            pts = [(p[2 + 2 * i], p[3 + 2 * i]) for i in range(n + 1)]
            return _don(pts, p[2 + 2 * (n + 1)] if len(p) > 2 + 2 * (n + 1) else 0)
        if kod == 5:          # düzgün çokgen: exp, n, cx, cy, çap, rot
            n, cx, cy, d, rot = int(p[1]), p[2], p[3], p[4], (p[5] if len(p) > 5 else 0)
            return _don([(cx + d / 2 * math.cos(2 * math.pi * i / n), cy + d / 2 * math.sin(2 * math.pi * i / n))
                         for i in range(n)], rot)
        if kod == 7:          # termal: dış halka (yaklaşık: dış daire)
            return _daire(p[0], p[1], p[2] / 2, 16)
    except (IndexError, ZeroDivisionError):
        pass
    return []


def _sayi_coz(s, fs, sifir):
    if s is None:
        return None
    if "." in s:
        return float(s)
    isaret = -1 if s.startswith("-") else 1
    s = s.lstrip("+-")
    i, d = fs
    if sifir == "T":          # sondaki sıfırlar atılmış
        s = s.ljust(i + d, "0")
    else:                     # baştaki sıfırlar atılmış
        s = s.rjust(i + d, "0")
    return isaret * float(s[:len(s) - d] + "." + s[len(s) - d:])


_KOMUT = re.compile(r"(?:G0*(36|37|74|75|54|55|70|71|90|91|[1-3])(?!\d))|(?:X([+-]?[\d.]+))|(?:Y([+-]?[\d.]+))|"
                    r"(?:I([+-]?[\d.]+))|(?:J([+-]?[\d.]+))|(?:D0*(\d+))|(?:M0?([0-2]))")


def gerber_oku(yol, ad=None):
    metin = Path(yol).read_text("latin1", errors="replace")
    g = GerberDosya(ad=ad or Path(yol).name, yol=str(yol))
    aps, makrolar = {}, {}
    x = y = 0.0
    mod, ceyrek = 1, 75
    ap = None
    pol = "D"
    bolge, kontur = None, []
    yol_nokta = None          # sürmekte olan çizgi
    olcek = 1.0

    def bitir_cizgi():
        nonlocal yol_nokta
        if yol_nokta and len(yol_nokta) >= 2:
            g.nesne.append((pol, "cizgi", (aps.get(ap), yol_nokta)))
        yol_nokta = None

    # %...% blokları ve * ile biten komutlar
    i, n = 0, len(metin)
    while i < n:
        c = metin[i]
        if c in " \r\n\t":
            i += 1
            continue
        if c == "%":
            j = metin.find("%", i + 1)
            if j < 0:
                break
            blok = metin[i + 1:j].replace("\r", "").replace("\n", "")
            i = j + 1
            for k in [b for b in blok.split("*") if b]:
                if k.startswith("FS"):
                    m = re.match(r"FS([LTD]?)([AI]?)X(\d)(\d)Y(\d)(\d)", k)
                    if m:
                        g.sifir = "T" if m.group(1) == "T" else "L"
                        g.fs = (int(m.group(3)), int(m.group(4)))
                elif k.startswith("MO"):
                    g.birim = "IN" if "IN" in k else "MM"
                    olcek = 25.4 if g.birim == "IN" else 1.0
                elif k.startswith("AD"):
                    m = re.match(r"ADD(\d+)([A-Za-z_.$][^,]*)(?:,(.*))?$", k)
                    if not m:
                        continue
                    kod, tip, prm = int(m.group(1)), m.group(2), m.group(3)
                    vals = [float(v) * olcek for v in prm.split("X")] if prm else []
                    if tip in ("C", "R", "O", "P"):
                        if tip == "P" and len(vals) > 1:
                            vals[1] /= olcek
                            if len(vals) > 2:
                                vals[2] /= olcek
                        aps[kod] = Aperture(tip, vals)
                    elif tip in makrolar:
                        try:
                            prim = _makro_coz(makrolar[tip], [float(v) for v in prm.split("X")] if prm else [])
                            # makro birimleri dosya birimindedir; çokgen (4) ve termal (7) açıları ölçeklenmez
                            olcekli = []
                            for k_, p_ in prim:
                                muaf = set(_ACISIZ.get(k_, ()))
                                if k_ == 4 and len(p_) >= 2:
                                    muaf.add(2 + 2 * (int(p_[1]) + 1))
                                olcekli.append((k_, [v if idx in muaf else v * olcek for idx, v in enumerate(p_)]))
                            aps[kod] = Aperture("M", [], olcekli)
                        except ValueError as e:
                            g.uyarilar.append(str(e))
                            aps[kod] = Aperture("C", [0.1])
                    else:
                        g.uyarilar.append(f"tanımsız aperture makrosu: {tip}")
                elif k.startswith("AM"):
                    ad_ = k[2:]
                    govde = []
                    for k2 in blok.split("*")[1:]:
                        if k2.strip():
                            govde.append(k2)
                    makrolar[ad_] = govde
                    break
                elif k.startswith("LP"):
                    bitir_cizgi()
                    pol = "C" if k[2:3] == "C" else "D"
                elif k.startswith("IPNEG"):
                    g.negatif = True
                elif k[:2] in ("MI", "SF", "OF", "IR", "AS"):
                    bos = {"MI": r"^MI(A0)?(B0)?$", "SF": r"^SF(A1(\.0*)?)?(B1(\.0*)?)?$",
                           "OF": r"^OF(A0(\.0*)?)?(B0(\.0*)?)?$", "IR": r"^IR0$", "AS": r"^ASAXBY$"}[k[:2]]
                    if not re.match(bos, k):
                        g.uyarilar.append(f"kaldırılmış (deprecated) %{k}% komutu: görüntüyü aynalar / ölçekler / "
                                          "kaydırır; birçok fabrika ve görüntüleyici bunu yok sayar, kart farklı çıkar")
                elif k.startswith("TF"):
                    _x2(g, k)
                elif k.startswith("SR") and k != "SR":
                    g.uyarilar.append("adım-tekrar (SR) bloğu tek kopya olarak çizildi")
            continue
        j = metin.find("*", i)
        if j < 0:
            break
        k = metin[i:j].strip()
        i = j + 1
        if not k:
            continue
        if k.startswith("G04"):
            m = re.search(r"#@!\s*(TF\.[^*]+)", k)
            if m:
                _x2(g, m.group(1))
            m = re.search(r"Layer_Physical_Order=(\d+)", k)
            if m:
                g.sira = int(m.group(1))
            continue
        nx = ny = None
        ii = jj = 0.0
        d = None
        for m in _KOMUT.finditer(k):
            gk, xs, ys, is_, js_, dk, mk = m.groups()
            if gk:
                gk = int(gk)
                if gk in (1, 2, 3):
                    mod = gk
                elif gk == 36:
                    bitir_cizgi()
                    bolge, kontur = [], []
                elif gk == 37:
                    if kontur and len(kontur) >= 3:
                        bolge.append(kontur)
                    if bolge:
                        g.nesne.append((pol, "bolge", bolge))
                    bolge, kontur = None, []
                elif gk in (74, 75):
                    ceyrek = gk
                elif gk == 70:
                    olcek = 25.4
                elif gk == 71:
                    olcek = 1.0
            elif xs is not None:
                nx = _sayi_coz(xs, g.fs, g.sifir) * olcek
            elif ys is not None:
                ny = _sayi_coz(ys, g.fs, g.sifir) * olcek
            elif is_ is not None:
                ii = _sayi_coz(is_, g.fs, g.sifir) * olcek
            elif js_ is not None:
                jj = _sayi_coz(js_, g.fs, g.sifir) * olcek
            elif dk is not None:
                d = int(dk)
            elif mk is not None and int(mk) == 2:
                bitir_cizgi()
        hx = x if nx is None else nx
        hy = y if ny is None else ny
        if d is not None and d >= 10:
            bitir_cizgi()
            ap = d
            g.ap_kullanim.setdefault(d, 0)
            continue
        if d is None and (nx is not None or ny is not None):
            d = 1             # kipli: son D kodu (genelde D01)
        if d == 2:
            bitir_cizgi()
            if bolge is not None and len(kontur) >= 3:
                bolge.append(kontur)
            kontur = [(hx, hy)] if bolge is not None else []
        elif d == 1:
            pts = [(hx, hy)] if mod == 1 else _yay(x, y, hx, hy, ii, jj, mod == 2, ceyrek)
            if bolge is not None:
                if not kontur:
                    kontur = [(x, y)]
                kontur += pts
            else:
                if yol_nokta is None:
                    yol_nokta = [(x, y)]
                yol_nokta += pts
                g.ap_kullanim[ap] = g.ap_kullanim.get(ap, 0) + 1
        elif d == 3:
            bitir_cizgi()
            g.nesne.append((pol, "flas", (aps.get(ap), (hx, hy))))
            g.ap_kullanim[ap] = g.ap_kullanim.get(ap, 0) + 1
        x, y = hx, hy
    bitir_cizgi()
    return g


_ACISIZ = {1: (0, 4), 20: (0, 6), 2: (0, 6), 21: (0, 5), 22: (0, 5), 4: (0, 1), 5: (0, 1, 5), 7: (5,)}



def _yay(x0, y0, x1, y1, i, j, saat, ceyrek):
    if ceyrek == 74:          # tek çeyrek: I/J işaretsiz, tutarlı merkezi seç
        en = None
        for sx in (1, -1):
            for sy in (1, -1):
                cx, cy = x0 + sx * abs(i), y0 + sy * abs(j)
                fark = abs(math.hypot(x1 - cx, y1 - cy) - math.hypot(x0 - cx, y0 - cy))
                a0, a1 = math.atan2(y0 - cy, x0 - cx), math.atan2(y1 - cy, x1 - cx)
                sweep = (a0 - a1) % (2 * math.pi) if saat else (a1 - a0) % (2 * math.pi)
                if sweep <= math.pi / 2 + 1e-3 and (en is None or fark < en[0]):
                    en = (fark, cx, cy)
        cx, cy = (en[1], en[2]) if en else (x0 + i, y0 + j)
    else:
        cx, cy = x0 + i, y0 + j
    r = math.hypot(x0 - cx, y0 - cy)
    a0, a1 = math.atan2(y0 - cy, x0 - cx), math.atan2(y1 - cy, x1 - cx)
    if saat:
        sweep = -((a0 - a1) % (2 * math.pi))
    else:
        sweep = (a1 - a0) % (2 * math.pi)
    if abs(sweep) < 1e-9 and ceyrek == 75:
        sweep = -2 * math.pi if saat else 2 * math.pi
    k = min(256, max(2, int(abs(sweep) * max(r, 0.2) * 6)))
    return [(cx + r * math.cos(a0 + sweep * t / k), cy + r * math.sin(a0 + sweep * t / k)) for t in range(1, k + 1)]


def _x2(g, k):
    k = k.lstrip(".")
    if k.startswith("TF."):
        k = k[3:]
    if k.startswith("FileFunction,"):
        g.islevi = k.split(",", 1)[1]
    # FilePolarity,Negative (maskede Altium yazar) yalnız anlamdır: çizilen = malzemenin olmadığı yer
    # (maske açıklığı). Görüntü tersine çevrilmez; tersine çevirme yalnız %IPNEG*% ile.
    elif k.startswith("GenerationSoftware,"):
        g.yazilim = k.split(",", 2)[1] if "," in k else k


# =========================================================================== Excellon
@dataclass
class DelikDosya:
    ad: str
    yol: str
    birim: str = "MM"
    takim: dict = field(default_factory=dict)        # T -> (çap mm, kaplamalı?)
    delik: list = field(default_factory=list)        # (x, y, çap, kaplamalı)
    slot: list = field(default_factory=list)         # (x0, y0, x1, y1, çap, kaplamalı)
    uyarilar: list = field(default_factory=list)
    bicim: str = ""


def delik_oku(yol, ad=None):
    satirlar = Path(yol).read_text("latin1", errors="replace").splitlines()
    dd = DelikDosya(ad=ad or Path(yol).name, yol=str(yol))
    fs = None
    sifir = "L"               # Excellon: LZ = baştaki sıfırlar VAR (sondakiler atılmış) -> biz "T" sayarız
    olcek = 1.0
    kaplama = True
    t = None
    x = y = 0.0
    rout, rota = False, []
    for ham in satirlar:
        s = ham.strip()
        if not s:
            continue
        if s.startswith(";"):
            m = re.search(r"FILE_FORMAT=(\d+):(\d+)", s)
            if m:
                fs = (int(m.group(1)), int(m.group(2)))
            if "TYPE=NON_PLATED" in s.upper() or "NPTH" in s.upper() and "TYPE" in s.upper():
                kaplama = False
            elif "TYPE=PLATED" in s.upper():
                kaplama = True
            continue
        U = s.upper()
        if U.startswith("METRIC") or U.startswith("M71"):
            dd.birim, olcek = "MM", 1.0
            if "TZ" in U:
                sifir = "L"
            elif "LZ" in U:
                sifir = "T"
            m = re.search(r"(0+)\.(0+)", U)
            if m:
                fs = (len(m.group(1)), len(m.group(2)))
            continue
        if U.startswith("INCH") or U.startswith("M72"):
            dd.birim, olcek = "IN", 25.4
            if "TZ" in U:
                sifir = "L"
            elif "LZ" in U:
                sifir = "T"
            m = re.search(r"(0+)\.(0+)", U)
            if m:
                fs = (len(m.group(1)), len(m.group(2)))
            continue
        m = re.match(r"^T(\d+)(?:F[\d.]+)?(?:S[\d.]+)?C([\d.]+)", U)
        if m:
            dd.takim[int(m.group(1))] = (float(m.group(2)) * olcek, kaplama)
            continue
        m = re.match(r"^T(\d+)$", U)
        if m:
            t = int(m.group(1))
            continue
        if U in ("M15",):
            rout, rota = True, [(x, y)]
            continue
        if U in ("M16", "M17"):
            if len(rota) >= 2 and t in dd.takim:
                d, pl = dd.takim[t]
                for a, b in zip(rota, rota[1:]):
                    dd.slot.append((*a, *b, d, pl))
            rout, rota = False, []
            continue
        if fs is None:
            fs = (3, 3) if dd.birim == "MM" else (2, 4)
        if "G85" in U:
            a, b = U.split("G85", 1)
            p0 = _xy(a, x, y, fs, sifir, olcek)
            p1 = _xy(b, *p0, fs, sifir, olcek)
            if t in dd.takim:
                d, pl = dd.takim[t]
                dd.slot.append((*p0, *p1, d, pl))
            x, y = p1
            continue
        if re.match(r"^(G0[01])?X|^(G0[01])?Y", U):
            nx, ny = _xy(U, x, y, fs, sifir, olcek)
            if U.startswith("G00"):
                x, y = nx, ny
                rota = [(x, y)]
                continue
            if rout or U.startswith("G01"):
                rota.append((nx, ny))
            elif t in dd.takim:
                d, pl = dd.takim[t]
                dd.delik.append((nx, ny, d, pl))
            elif t is not None:
                dd.uyarilar.append(f"T{t} için çap tanımı yok")
            x, y = nx, ny
    dd.bicim = f"{dd.birim} {fs[0]}:{fs[1]} {'LZ' if sifir == 'T' else 'TZ'}" if fs else dd.birim
    return dd


def _xy(s, x, y, fs, sifir, olcek):
    mx = re.search(r"X([+-]?[\d.]+)", s)
    my = re.search(r"Y([+-]?[\d.]+)", s)
    if mx:
        x = _sayi_coz(mx.group(1), fs, sifir) * olcek
    if my:
        y = _sayi_coz(my.group(1), fs, sifir) * olcek
    return x, y


# =========================================================================== katman tanıma
@dataclass
class Katman:
    dosya: str
    tur: str                  # bakir maske serigrafi pasta dishat mekanik delik bilinmeyen
    yuz: str = ""             # ust alt ic
    sira: int = 0             # bakır sırası (1 = üst)
    kaynak: str = ""          # nasıl tanındı
    gerber: GerberDosya | None = None
    delik: DelikDosya | None = None
    plane: bool = False


_AD_KURALI = [
    (r"\.gtl$|f[_.]cu|top[_ ]?layer|toplayer|\.cmp$|copper[_ ]?top", "bakir", "ust"),
    (r"\.gbl$|b[_.]cu|bottom[_ ]?layer|bottomlayer|\.sol$|copper[_ ]?bot", "bakir", "alt"),
    (r"\.g(\d+)$|in(\d+)[_.]cu|inner[_ ]?layer[_ ]?(\d+)|\.in(\d+)$|\.l(\d+)$", "bakir", "ic"),
    (r"\.gp(\d+)$|internal[_ ]?plane[_ ]?(\d+)", "bakir", "ic"),
    (r"\.gts$|f[_.]mask|top[_ ]?solder|topsoldermask|\.stc$|soldermask[_ ]?top", "maske", "ust"),
    (r"\.gbs$|b[_.]mask|bottom[_ ]?solder|bottomsoldermask|\.sts$|soldermask[_ ]?bot", "maske", "alt"),
    (r"\.gto$|f[_.]silk|top[_ ]?silk|topsilklayer|\.plc$|silkscreen[_ ]?top|legend[_ ]?top", "serigrafi", "ust"),
    (r"\.gbo$|b[_.]silk|bottom[_ ]?silk|bottomsilklayer|\.pls$|silkscreen[_ ]?bot|legend[_ ]?bot", "serigrafi", "alt"),
    (r"\.gtp$|f[_.]paste|top[_ ]?paste|\.crc$", "pasta", "ust"),
    (r"\.gbp$|b[_.]paste|bottom[_ ]?paste|\.crs$", "pasta", "alt"),
    (r"\.gko$|edge[_.]cuts|board[_ ]?outline|boardoutline|outline|profile|\.gml$|\.gm1$|keep[_ ]?out", "dishat", ""),
    (r"\.gm\d*$|mech", "mekanik", ""),
]


def katman_tani(yol, ad):
    ad_l = ad.lower()
    bas = Path(yol).read_bytes()[:4000].decode("latin1", "replace")
    delik_mi = bas.lstrip().upper().startswith("M48") or re.search(r"^\s*M48", bas, re.M) is not None
    if delik_mi or (Path(ad).suffix.lower() in (".drl", ".xln", ".exc") and "%FS" not in bas):
        d = delik_oku(yol, ad)
        k = Katman(ad, "delik", kaynak="içerik (Excellon)", delik=d)
        return k
    if "%FS" not in bas and "%MO" not in bas and "G04" not in bas:
        return Katman(ad, "bilinmeyen", kaynak="Gerber ya da Excellon değil")
    g = gerber_oku(yol, ad)
    k = Katman(ad, "bilinmeyen", gerber=g)
    if g.islevi:
        f = g.islevi.split(",")
        anah = f[0].lower()
        if anah == "copper":
            k.tur = "bakir"
            m = re.match(r"L(\d+)", f[1] if len(f) > 1 else "")
            k.sira = int(m.group(1)) if m else 0
            k.yuz = {"top": "ust", "bot": "alt", "inr": "ic"}.get((f[2] if len(f) > 2 else "").lower(), "ic")
            k.plane = len(f) > 3 and "plane" in f[3].lower()
        elif anah in ("soldermask",):
            k.tur, k.yuz = "maske", "ust" if "top" in g.islevi.lower() else "alt"
        elif anah in ("legend",):
            k.tur, k.yuz = "serigrafi", "ust" if "top" in g.islevi.lower() else "alt"
        elif anah in ("paste",):
            k.tur, k.yuz = "pasta", "ust" if "top" in g.islevi.lower() else "alt"
        elif anah in ("profile",):
            k.tur = "dishat"
        elif anah in ("plated", "nonplated"):
            k.tur = "delik"
        else:
            k.tur = "mekanik"
        k.kaynak = f"X2 FileFunction ({g.islevi})"
        if k.tur != "mekanik":
            return k
    for desen, tur, yuz in _AD_KURALI:
        m = re.search(desen, ad_l)
        if m:
            k.tur, k.yuz = tur, yuz
            k.kaynak = "dosya adı"
            if tur == "bakir" and yuz == "ic":
                num = next((int(v) for v in m.groups() if v), 1)
                k.sira = 1 + num
                k.plane = ".gp" in ad_l or "plane" in ad_l
            if tur == "bakir" and g.sira:
                k.sira = g.sira
            return k
    if g.sira:
        k.tur, k.sira, k.kaynak = "bakir", g.sira, "Altium Layer_Physical_Order"
    return k


# =========================================================================== set
@dataclass
class GerberSet:
    klasor: str
    katmanlar: list
    dishat: Katman | None
    dishat_poly: list | None
    kutu: tuple
    yoksayilan: list
    bakir: list
    kesikler: list = field(default_factory=list)
    ipc: list = field(default_factory=list)


MAX_ZIP_BAYT = 250 * 1024 * 1024


def dosyalari_topla(kaynak, hedef_klasor=None):
    """Klasör ya da zip -> [(ad, yol)]. Zip ise hedef_klasor'e açar (yalnız dosya adları, iç klasörler düz)."""
    kaynak = Path(kaynak)
    if kaynak.is_file() and kaynak.suffix.lower() == ".zip":
        hedef = Path(hedef_klasor or kaynak.with_suffix(""))
        hedef.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(kaynak) as z:
            toplam = 0
            for info in z.infolist():
                if info.is_dir():
                    continue
                ad = Path(info.filename).name
                if not ad or ad.startswith("."):
                    continue
                toplam += info.file_size
                if toplam > MAX_ZIP_BAYT:
                    raise ValueError(f"Zip arşivi açıldığında {MAX_ZIP_BAYT // (1024 * 1024)} MB sınırını aşıyor.")
                veri = z.read(info)
                if len(veri) > MAX_ZIP_BAYT:
                    raise ValueError(f"Zip içindeki dosya {MAX_ZIP_BAYT // (1024 * 1024)} MB sınırını aşıyor.")
                (hedef / ad).write_bytes(veri)
        kaynak = hedef
    if kaynak.is_dir():
        out = []
        for p in sorted(kaynak.iterdir()):
            if p.is_file():
                if p.suffix.lower() == ".zip":
                    continue
                out.append((p.name, str(p)))
        return out
    raise FileNotFoundError(kaynak)


def set_oku(klasor):
    dosyalar = dosyalari_topla(klasor)
    katmanlar, yoksayilan, ipc_liste = [], [], []
    for ad, yol in dosyalar:
        if YOKSAY.search(ad):
            yoksayilan.append(ad)
            continue
        suf = Path(ad).suffix.lower()
        if suf in (".ipc", ".356", ".d356"):
            try:
                from . import ipc356
                d_ipc = ipc356.oku(yol, ad)
                if d_ipc.noktalar:
                    ipc_liste.append(d_ipc)
                    continue
            except Exception:
                pass
        try:
            bas = Path(yol).read_bytes()[:600]
        except OSError:
            continue
        metin_mi = all(c in b"\r\n\t" or 32 <= c < 127 for c in bas[:200])
        if not metin_mi:
            yoksayilan.append(ad)
            continue
        if suf not in GERBER_UZ | DELIK_UZ and not re.match(r"\.g[a-z0-9]{1,3}$", suf) and not bas.lstrip().startswith((b"G04", b"%", b"M48")):
            yoksayilan.append(ad)
            continue
        try:
            k = katman_tani(yol, ad)
        except Exception as e:      # bozuk dosya: rapora düş
            k = Katman(ad, "bilinmeyen", kaynak=f"okunamadı: {e}")
        if k.tur == "bilinmeyen" and k.gerber is None and k.delik is None:
            yoksayilan.append(ad)
            continue
        katmanlar.append(k)
    bakir = sorted([k for k in katmanlar if k.tur == "bakir"],
                   key=lambda k: (0 if k.yuz == "ust" else 2 if k.yuz == "alt" else 1, k.sira))
    # dış hat: kapalı bir döngü oluşturan aday
    dishat, poly, kesik, _ = _dishat_bul(katmanlar, bakir)
    kutu = _kutu(katmanlar, poly)
    return GerberSet(str(klasor), katmanlar, dishat, poly, kutu, yoksayilan, bakir, kesik, ipc_liste)


def _segmentler(g):
    seg = []
    for pol, tur, v in g.nesne:
        if tur == "cizgi":
            pts = v[1]
            seg += list(zip(pts, pts[1:]))
        elif tur == "bolge":
            for c in v:
                seg += list(zip(c, c[1:] + c[:1]))
    return seg


def _dishat_bul(katmanlar, bakir):
    """Dış hat adaylarından kartın şeklini çıkarır. Çizgiler kalınlıklarıyla (en az 0,05 mm) şişirilip
    birleştirilir; ortaya çıkan şeklin en büyük iç boşluğu kartın kendisidir. Böylece uçları birkaç
    mikron açık kalan çizgiler de kapanır. Döner: (katman, dış çokgen, [kesikler], not)"""
    try:
        import shapely
        from shapely.geometry import LineString, Polygon, box
    except ImportError:
        return None, None, [], ""
    adaylar = [k for k in katmanlar if k.tur == "dishat"] + [k for k in katmanlar if k.tur == "mekanik"]
    bk = None
    for k in bakir:
        b = k.gerber.kutu() if k.gerber else None
        if b:
            bk = b if bk is None else (min(bk[0], b[0]), min(bk[1], b[1]), max(bk[2], b[2]), max(bk[3], b[3]))
    en = None
    for k in adaylar:
        if not k.gerber:
            continue
        parcalar, yaricap = [], []
        for pol, tur, v in k.gerber.nesne:
            if tur == "cizgi" and len(v[1]) >= 2:
                w = (v[0].p[0] if v[0] is not None and v[0].tip == "C" and v[0].p else 0.1)
                yaricap.append(max(w / 2, 0.05))
                parcalar.append(LineString(v[1]).buffer(yaricap[-1], quad_segs=4))
            elif tur == "bolge":
                for c in v:
                    if len(c) >= 3:
                        try:
                            parcalar.append(Polygon(c).exterior.buffer(0.05, quad_segs=4))
                        except Exception:
                            pass
        if len(parcalar) < 1:
            continue
        try:
            u = shapely.unary_union(parcalar)
        except Exception:
            continue
        delikler = []
        for g in getattr(u, "geoms", [u]):
            for ring in getattr(g, "interiors", []):
                delikler.append(Polygon(ring))
        if not delikler:
            continue
        delikler.sort(key=lambda q: q.area, reverse=True)
        ic = delikler[0]
        if ic.area < 4:
            continue
        # çizginin ortasına geri gel: iç boşluğu yarım çizgi kalınlığı kadar büyüt
        r = sorted(yaricap)[len(yaricap) // 2] if yaricap else 0.05
        p = ic.buffer(r, join_style="mitre", quad_segs=4).simplify(0.005)
        kesik = [d.simplify(0.005) for d in delikler[1:] if p.contains(d) and d.area > 0.05]
        kapsam = 1.0
        if bk:
            bb = box(*bk)
            kapsam = p.buffer(0.5).intersection(bb).area / max(bb.area, 1e-9)
        puan = (kapsam > 0.9, k.tur == "dishat", p.area)
        if en is None or puan > en[0]:
            en = (puan, k, p, kesik)
    if en is None:
        return None, None, [], ""
    _, k, p, kesik = en
    if p.geom_type != "Polygon":
        p = max(p.geoms, key=lambda q: q.area)
    return (k, [tuple(map(float, c)) for c in p.exterior.coords],
            [[tuple(map(float, c)) for c in d.exterior.coords] for d in kesik], "")


def _kutu(katmanlar, poly):
    if poly:
        xs, ys = zip(*poly)
        return min(xs), min(ys), max(xs), max(ys)
    b = None
    for k in katmanlar:
        kb = k.gerber.kutu() if k.gerber else None
        if k.delik and k.delik.delik:
            xs = [d[0] for d in k.delik.delik]
            ys = [d[1] for d in k.delik.delik]
            kb = (min(xs), min(ys), max(xs), max(ys)) if kb is None else kb
        if kb:
            b = kb if b is None else (min(b[0], kb[0]), min(b[1], kb[1]), max(b[2], kb[2]), max(b[3], kb[3]))
    return b or (0, 0, 10, 10)


# =========================================================================== çizim (maske)
class Cizici:
    def __init__(self, kutu, px_mm, pay=1.0):
        x0, y0, x1, y1 = kutu
        self.x0, self.y1 = x0 - pay, y1 + pay
        self.s = px_mm
        self.W = max(8, int(math.ceil((x1 - x0 + 2 * pay) * px_mm)))
        self.H = max(8, int(math.ceil((y1 - y0 + 2 * pay) * px_mm)))

    def P(self, x, y):
        return ((x - self.x0) * self.s, (self.y1 - y) * self.s)

    def gerber(self, g):
        im = Image.new("L", (self.W, self.H), 0)
        d = ImageDraw.Draw(im)
        for pol, tur, v in g.nesne:
            renk = 255 if pol == "D" else 0
            if tur == "flas":
                self._flas(d, v[0], v[1], renk)
            elif tur == "cizgi":
                self._cizgi(d, v[0], v[1], renk)
            elif tur == "bolge":
                for c in v:
                    if len(c) >= 3:
                        d.polygon([self.P(*p) for p in c], fill=renk)
        a = np.asarray(im)
        if g.negatif:
            a = 255 - a
        return a

    def _flas(self, d, ap, xy, renk):
        if ap is None:
            return
        x, y = xy
        cx, cy = self.P(x, y)
        s = self.s
        if ap.tip == "C":
            r = max(ap.p[0] * s / 2, 0.5)
            d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=renk)
        elif ap.tip == "R":
            w, h = ap.p[0] * s / 2, ap.p[1] * s / 2
            d.rectangle([cx - w, cy - h, cx + w, cy + h], fill=renk)
        elif ap.tip == "O":
            w, h = ap.p[0] * s, ap.p[1] * s
            r = min(w, h) / 2
            d.rounded_rectangle([cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2], radius=r, fill=renk)
        elif ap.tip == "P":
            n = int(ap.p[1]) if len(ap.p) > 1 else 6
            rot = ap.p[2] if len(ap.p) > 2 else 0
            pts = [(x + ap.p[0] / 2 * math.cos(math.radians(rot) + 2 * math.pi * i / n),
                    y + ap.p[0] / 2 * math.sin(math.radians(rot) + 2 * math.pi * i / n)) for i in range(n)]
            d.polygon([self.P(*p) for p in pts], fill=renk)
        elif ap.tip == "M":
            for kod, prm in ap.macro:
                pts = _makro_noktalari(kod, prm)
                if len(pts) >= 3:
                    pozlama = 1 if kod == 7 else (prm[0] if prm else 1)
                    r_ = renk if pozlama else (0 if renk else 255)
                    d.polygon([self.P(x + px, y + py) for px, py in pts], fill=r_)
        # aperture deliği (C/R/O'nun son parametresi)
        if ap.tip in ("C", "R", "O") and len(ap.p) > (1 if ap.tip == "C" else 2):
            hr = ap.p[-1] * s / 2
            if hr > 0.5:
                d.ellipse([cx - hr, cy - hr, cx + hr, cy + hr], fill=0 if renk else 255)

    def _cizgi(self, d, ap, pts, renk):
        P = [self.P(*p) for p in pts]
        if ap is None or ap.tip in ("C", "M", "P", "O"):
            w = max((ap.p[0] if ap and ap.p else 0.1) * self.s, 1.0) if not (ap and ap.tip == "M") else max(
                2 * _ap_yaricap(ap) * self.s, 1.0)
            d.line(P, fill=renk, width=int(round(w)), joint="curve")
            r = w / 2
            for cx, cy in P:
                if r > 1.2:
                    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=renk)
        else:                  # dikdörtgen aperture: her parçada iki dikdörtgenin dışbükey zarfı
            w, h = ap.p[0] * self.s / 2, ap.p[1] * self.s / 2
            for (ax, ay), (bx, by) in zip(P, P[1:]):
                kose = [(ax - w, ay - h), (ax + w, ay - h), (ax + w, ay + h), (ax - w, ay + h),
                        (bx - w, by - h), (bx + w, by - h), (bx + w, by + h), (bx - w, by + h)]
                d.polygon(_zarf(kose), fill=renk)

    def delikler(self, dosyalar, yalniz=None):
        im = Image.new("L", (self.W, self.H), 0)
        d = ImageDraw.Draw(im)
        for dd in dosyalar:
            for x, y, dia, pl in dd.delik:
                if yalniz is not None and pl != yalniz:
                    continue
                cx, cy = self.P(x, y)
                r = max(dia * self.s / 2, 0.6)
                d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=255)
            for x0, y0, x1, y1, dia, pl in dd.slot:
                if yalniz is not None and pl != yalniz:
                    continue
                a, b = self.P(x0, y0), self.P(x1, y1)
                w = max(dia * self.s, 1.2)
                d.line([a, b], fill=255, width=int(round(w)))
                for cx, cy in (a, b):
                    d.ellipse([cx - w / 2, cy - w / 2, cx + w / 2, cy + w / 2], fill=255)
        return np.asarray(im)

    def poligonlar(self, polys):
        im = Image.new("L", (self.W, self.H), 0)
        d = ImageDraw.Draw(im)
        for poly in polys:
            if len(poly) >= 3:
                d.polygon([self.P(*p) for p in poly], fill=255)
        return np.asarray(im)

    def poligon(self, poly):
        im = Image.new("L", (self.W, self.H), 0)
        if poly:
            ImageDraw.Draw(im).polygon([self.P(*p) for p in poly], fill=255)
        return np.asarray(im)


def _zarf(pts):
    pts = sorted(set(pts))
    if len(pts) <= 2:
        return pts
    def capraz(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    alt, ust = [], []
    for p in pts:
        while len(alt) >= 2 and capraz(alt[-2], alt[-1], p) <= 0:
            alt.pop()
        alt.append(p)
    for p in reversed(pts):
        while len(ust) >= 2 and capraz(ust[-2], ust[-1], p) <= 0:
            ust.pop()
        ust.append(p)
    return alt[:-1] + ust[:-1]


# =========================================================================== denetim
_TUR_AD = {"bakir": "bakır", "maske": "lehim maskesi", "serigrafi": "serigrafi", "pasta": "krem lehim (pasta)",
           "dishat": "dış hat", "mekanik": "mekanik", "delik": "delik", "bilinmeyen": "tanınmadı"}


def katman_adi(k):
    if k.tur == "bakir":
        if k.yuz == "ust":
            return "Üst bakır"
        if k.yuz == "alt":
            return "Alt bakır"
        return f"İç bakır L{k.sira}" + (" (düzlem)" if k.plane else "")
    if k.tur in ("maske", "serigrafi", "pasta"):
        return f"{'Üst' if k.yuz == 'ust' else 'Alt'} {_TUR_AD[k.tur]}"
    return _TUR_AD.get(k.tur, k.tur).capitalize()


def denetle(gs: GerberSet, T=None, beklenen_katman=None, pcb_yolu=None):
    """Eksik dosya ve tutarlılık denetimi. T verilirse (PcbDoc / KiCad) onunla karşılaştırır."""
    out = []
    K = gs.katmanlar
    bakir = gs.bakir
    n = len(bakir)
    var = lambda tur, yuz=None: [k for k in K if k.tur == tur and (yuz is None or k.yuz == yuz)]
    delikler = [k.delik for k in K if k.tur == "delik" and k.delik]
    if beklenen_katman is None and T is not None and T.pcb_var:
        beklenen_katman = len(T.katmanlar)
    # ---- bakır katmanlar
    if n == 0:
        out.append(Bulgu("hata", "GERBER-BAKIR", "Bakır katmanı yok", "Hiçbir Gerber bakır katmanı olarak tanınmadı.",
                         KAYNAK))
    else:
        if not var("bakir", "ust"):
            out.append(Bulgu("hata", "GERBER-BAKIR", "Üst bakır (GTL / F_Cu) yok", "", KAYNAK))
        if n > 1 and not var("bakir", "alt"):
            out.append(Bulgu("hata", "GERBER-BAKIR", "Alt bakır (GBL / B_Cu) yok", "", KAYNAK))
        ic = sorted(k.sira for k in var("bakir", "ic"))
        if n > 2 and n % 2 == 1:
            out.append(Bulgu("hata", "GERBER-BAKIR", f"{n} bakır katman: tek sayı",
                             "JLCPCB tek sayıda katman üretmez; bir iç katman eksik olabilir.", KAYNAK))
        if ic:
            beklenen_ic = list(range(2, 2 + len(ic)))
            if ic != beklenen_ic and len(set(ic)) == len(ic):
                out.append(Bulgu("uyari", "GERBER-BAKIR", "İç katman numaraları atlıyor",
                                 f"Bulunan: {', '.join(f'L{x}' for x in ic)}. Arada bir iç katman dosyası eksik olabilir.",
                                 KAYNAK))
        if beklenen_katman and n != beklenen_katman:
            eksik_ic = sorted(set(range(2, beklenen_katman)) - set(ic))
            out.append(Bulgu("hata", "GERBER-KATMAN-SAYISI",
                             f"Gerber'da {n} bakır katman var, PCB {beklenen_katman} katmanlı",
                             (("Eksik iç katman: " + ", ".join(f"L{x}" for x in eksik_ic) + ". " if eksik_ic and n < beklenen_katman else "")
                              + "PCB'deki iç katmanların Gerber'ı eksik: Altium'da iç düzlemler "
                              "GP1 / GP2, iç sinyal katmanları G1 / G2 olarak çıkar; Gerber çıktısında 'Plot' işaretli mi bakın."
                              if n < beklenen_katman else "Gerber'da PCB'de olmayan bakır katmanı var: başka bir kartın "
                              "çıktısı karışmış olabilir."), KAYNAK))
        for k in bakir:
            if k.gerber and not k.gerber.nesne:
                out.append(Bulgu("uyari", "GERBER-BOS", f"{katman_adi(k)} boş: {k.dosya}",
                                 "Dosyada hiç çizim yok.", KAYNAK))
    # ---- maske, serigrafi, pasta
    yuzler = ["ust", "alt"] if n > 1 else ["ust"]
    for yz in yuzler:
        if not var("maske", yz):
            out.append(Bulgu("hata", "GERBER-MASKE", f"{'Üst' if yz == 'ust' else 'Alt'} lehim maskesi (G{'T' if yz == 'ust' else 'B'}S) yok",
                             "Maske dosyası olmadan JLCPCB kartı maskesiz üretir ya da siparişi bekletir.", KAYNAK))
    for yz in yuzler:
        if not var("serigrafi", yz):
            out.append(Bulgu("bilgi", "GERBER-SERIGRAFI", f"{'Üst' if yz == 'ust' else 'Alt'} serigrafi yok",
                             "O yüzde yazı yoksa sorun değil.", KAYNAK))
    if not var("pasta"):
        out.append(Bulgu("bilgi", "GERBER-PASTA", "Krem lehim (paste) katmanı yok",
                         "Yalnız stencil sipariş edilecekse gerekir.", KAYNAK))
    # ---- dış hat
    if gs.dishat is None:
        adaylar = [k.dosya for k in K if k.tur in ("dishat", "mekanik")]
        out.append(Bulgu("hata", "GERBER-DISHAT", "Kart dış hattı yok ya da kapalı değil",
                         ("Dış hat adayları: " + ", ".join(adaylar) + " — hiçbiri kapalı bir döngü oluşturmuyor."
                          if adaylar else "GKO / GM1 / Edge_Cuts dosyası yok.")
                         + " JLCPCB kartın şeklini bu dosyadan keser.", KAYNAK))
    else:
        if gs.dishat.tur == "mekanik":
            out.append(Bulgu("uyari", "GERBER-DISHAT-MEKANIK", f"Dış hat mekanik katmanda: {gs.dishat.dosya}",
                             "Kartın şekli yalnız bir mekanik katmanda var; GKO / GM1 yok ya da boş. JLCPCB hangi dosyanın "
                             "dış hat olduğunu bilemez: Gerber çıktısında dış hattı Keep-Out / Board Outline olarak verin "
                             "ya da siparişte bu dosyayı belirtin.", KAYNAK))
        out.append(Bulgu("bilgi", "GERBER-DISHAT", f"Dış hat: {gs.dishat.dosya}",
                         f"{gs.kutu[2] - gs.kutu[0]:.2f} × {gs.kutu[3] - gs.kutu[1]:.2f} mm"
                         + (f", {len(gs.kesikler)} iç kesik." if gs.kesikler else "."), KAYNAK))
        # bakır dış hattın dışına taşıyor mu (katmanlar hizalı mı)
        try:
            from shapely.geometry import Polygon, box
            pg = Polygon(gs.dishat_poly).buffer(1.0)
            for k in bakir:
                b = k.gerber.kutu() if k.gerber else None
                if b and not pg.contains(box(*b)):
                    bb = box(*b)
                    if bb.intersection(pg).area < 0.5 * bb.area:
                        out.append(Bulgu("hata", "GERBER-HIZA", f"{katman_adi(k)} dış hatla hizalı değil",
                                         f"{k.dosya} çizimlerinin çoğu kart dışında: farklı orijin ya da birim.", KAYNAK))
        except Exception:
            pass
    # ---- delik
    if not delikler:
        out.append(Bulgu("hata", "GERBER-DELIK", "Delik (drill) dosyası yok",
                         "Excellon dosyası (.DRL / .TXT / -RoundHoles.TXT / PTH.drl) bulunamadı; via ve delikli pad'ler "
                         "delinmez.", KAYNAK))
    else:
        toplam = sum(len(d.delik) for d in delikler)
        slot = sum(len(d.slot) for d in delikler)
        pth = sum(1 for d in delikler for h in d.delik if h[3])
        npth = toplam - pth
        out.append(Bulgu("bilgi", "GERBER-DELIK", f"{toplam} delik ({pth} PTH, {npth} NPTH), {slot} slot",
                         "Dosyalar: " + ", ".join(f"{d.ad} [{d.bicim}]" for d in delikler), KAYNAK))
        # delikler bakırla hizalı mı (birim / biçim hatası)
        if bakir and bakir[0].gerber and toplam:
            kx0, ky0, kx1, ky1 = gs.kutu
            px_hiza = min(8.0, 4096.0 / max(kx1 - kx0 + 2, ky1 - ky0 + 2, 1.0))
            c = Cizici(gs.kutu, px_hiza)
            cu = c.gerber(bakir[0].gerber)
            iceride = 0
            ornek = [h for d in delikler for h in d.delik if h[3]][:400]
            for x, y, dia, pl in ornek:
                px, py = c.P(x, y)
                ix, iy = int(px), int(py)
                if 0 <= ix < c.W and 0 <= iy < c.H and cu[iy, ix] > 0:
                    iceride += 1
            if ornek and iceride / len(ornek) < 0.6:
                out.append(Bulgu("hata", "GERBER-DELIK-HIZA", "Delikler bakır pad'lerle çakışmıyor",
                                 f"Kaplamalı deliklerin yalnız %{100 * iceride / len(ornek):.0f}'i üst bakırın üstünde. "
                                 "Delik dosyasının birimi / sayı biçimi (FILE_FORMAT, LZ/TZ) ya da orijini yanlış olabilir.",
                                 KAYNAK))
        if gs.dishat_poly and toplam:
            try:
                from shapely.geometry import Point, Polygon
                pg = Polygon(gs.dishat_poly)
                disari = [h for d in delikler for h in d.delik if not pg.buffer(0.2).contains(Point(h[0], h[1]))]
                if disari:
                    out.append(Bulgu("uyari", "GERBER-DELIK-DIS", f"{len(disari)} delik kart dış hattının dışında",
                                     "Panel kesme deliği değilse delik dosyası başka bir kartın olabilir.", KAYNAK,
                                     konum=[(h[0], h[1], "*") for h in disari[:10]]))
            except Exception:
                pass
        for d in delikler:
            for u in d.uyarilar[:3]:
                out.append(Bulgu("uyari", "GERBER-DELIK", f"{d.ad}: {u}", "", KAYNAK))
        # PCB ile karşılaştır
        if T is not None and T.pcb_var:
            pcb_npth = sum(1 for p in T.padler if p.delik > 0 and not p.kaplamali)
            pcb_pth = sum(1 for p in T.padler if p.delik > 0 and p.kaplamali) + len(T.vialar)
            if abs(pcb_pth - pth) > max(2, 0.02 * pcb_pth):
                out.append(Bulgu("uyari", "GERBER-DELIK-SAYI", f"Delik sayısı PCB'den farklı: Gerber {pth}, PCB {pcb_pth} PTH",
                                 "Gerber'lar PCB'nin eski bir hâlinden çıkmış olabilir.", KAYNAK))
            if pcb_npth and npth == 0:
                out.append(Bulgu("hata", "GERBER-NPTH", f"PCB'de {pcb_npth} kaplamasız delik var, delik dosyalarında yok",
                                 "NPTH dosyası (Altium'da aynı dosyada ;TYPE=NON_PLATED, KiCad'de -NPTH.drl) eksik.",
                                 KAYNAK))
    # ---- PCB ile boyut ve tarih
    if T is not None and T.pcb_var and gs.dishat_poly:
        x0, y0, x1, y1 = T.kenar_kutusu()
        gw, gh = gs.kutu[2] - gs.kutu[0], gs.kutu[3] - gs.kutu[1]
        if abs(gw - (x1 - x0)) > 0.3 or abs(gh - (y1 - y0)) > 0.3:
            out.append(Bulgu("uyari", "GERBER-BOYUT", f"Kart boyutu PCB'den farklı: Gerber {gw:.1f} × {gh:.1f}, "
                             f"PCB {x1 - x0:.1f} × {y1 - y0:.1f} mm",
                             "Gerber'lar başka bir PCB'den ya da eski bir hâlinden çıkmış olabilir.", KAYNAK))
    if pcb_yolu and Path(pcb_yolu).exists():
        tarihler = [os.path.getmtime(Path(gs.klasor) / k.dosya) for k in K if (Path(gs.klasor) / k.dosya).exists()]
        if tarihler:
            fark = os.path.getmtime(pcb_yolu) - max(tarihler)
            if fark > 600:
                gun = fark / 86400
                out.append(Bulgu("uyari", "GERBER-ESKI", "Gerber'lar PCB'den eski",
                                 f"{Path(pcb_yolu).name}, Gerber'lardan "
                                 + (f"{gun:.0f} gün" if gun >= 1 else f"{fark / 3600:.1f} saat")
                                 + " sonra kaydedilmiş: üretime göndermeden önce Gerber'ları yeniden çıkarın.", KAYNAK))
        stem = Path(pcb_yolu).stem.lower()
        adlar = {Path(k.dosya).stem.lower().split("-")[0] for k in K if k.tur in ("bakir", "maske")}
        if adlar and stem not in adlar:
            out.append(Bulgu("bilgi", "GERBER-AD", f"Gerber adları ({_kisalt(sorted(adlar), 3)}) PCB adıyla ({Path(pcb_yolu).stem}) aynı değil",
                             "Başka bir PcbDoc'un çıktısı olabilir.", KAYNAK))
    if gs.yoksayilan:
        out.append(Bulgu("bilgi", "GERBER-YOKSAY", f"{len(gs.yoksayilan)} dosya katman sayılmadı",
                         _kisalt(gs.yoksayilan, 12) + " (rapor, delik çizimi, pad master vb.).", KAYNAK))
    for k in K:
        if k.tur in ("maske", "serigrafi", "pasta", "dishat") and k.gerber and not k.gerber.nesne:
            out.append(Bulgu("uyari" if k.tur in ("maske", "dishat") else "bilgi", "GERBER-BOS",
                             f"{katman_adi(k)} dosyası boş: {k.dosya}", "Dosyada hiç çizim yok.", KAYNAK))
        if k.tur == "bilinmeyen":
            out.append(Bulgu("uyari", "GERBER-TANINMADI", f"{k.dosya}: katmanı tanınamadı", k.kaynak, KAYNAK))
        if k.gerber:
            for u in k.gerber.uyarilar[:2]:
                out.append(Bulgu("uyari", "GERBER-OKUMA", f"{k.dosya}: {u}", "", KAYNAK))
    return out


# =========================================================================== görünüm verisi
def _parcalar_3b(gs: GerberSet, T):
    """PCB tasarımından 3B görünüm için basit parça kutuları [[ref, x0, y0, x1, y1, h, yuz, tur]]."""
    if T is None or not T.pcb_var:
        return []
    from . import parcalar as PC
    from .uretim import tahmini_yukseklik
    gx0, gy0, gx1, gy1 = gs.kutu
    px0, py0, px1, py1 = T.kenar_kutusu()
    # Altium/KiCad PCB koordinatlarını Gerber dış hat kutusuna hizala
    dx, dy = gx0 - px0, gy0 - py0
    out = []
    for ref, p in T.parcalar.items():
        if p.x is None:
            continue
        t = PC.tur(p)
        if t in ("fiducial", "test", "delik"):
            continue
        ps = T.padleri(ref)
        if ps:
            kk = [q.kutu() for q in ps]
            x0, y0 = min(k[0] for k in kk), min(k[1] for k in kk)
            x1, y1 = max(k[2] for k in kk), max(k[3] for k in kk)
        else:
            x0, y0, x1, y1 = p.x - 0.8, p.y - 0.8, p.x + 0.8, p.y + 0.8
        if not T.y_yukari:
            # KiCad'de y aşağı: Gerber (y yukarı) koordinatına çevir
            y0, y1 = py0 + py1 - y1, py0 + py1 - y0
        h = tahmini_yukseklik(p)
        out.append([ref, round(x0 + dx, 2), round(y0 + dy, 2), round(x1 + dx, 2), round(y1 + dy, 2),
                    round(h, 2), "B" if p.yuz == "B" else "T", t])
    return out[:600]


def gorunum(gs: GerberSet, klasor_cikti, uzun_kenar=2048, ad="g", T=None):
    """Her katman için gri maske PNG'si (beyaz = çizim) ve 3B için dış hat; döner: dict (URL'siz dosya adları)"""
    klasor_cikti = Path(klasor_cikti)
    klasor_cikti.mkdir(parents=True, exist_ok=True)
    x0, y0, x1, y1 = gs.kutu
    px_mm = min(30.0, uzun_kenar / max(x1 - x0 + 2, y1 - y0 + 2, 1))
    c = Cizici(gs.kutu, px_mm)
    katmanlar = []
    sec = lambda tur, yuz: next((k for k in gs.katmanlar if k.tur == tur and k.yuz == yuz and k.gerber), None)

    def kaydet(a, adi):
        Image.fromarray(a.astype(np.uint8)).save(klasor_cikti / adi, optimize=True)
        return adi

    for i, k in enumerate(gs.katmanlar):
        if not k.gerber:
            continue
        a = c.gerber(k.gerber)
        katmanlar.append(dict(dosya=k.dosya, ad=katman_adi(k), tur=k.tur, yuz=k.yuz, sira=k.sira,
                              png=kaydet(a, f"{ad}_k{i}.png")))
    delikler = [k.delik for k in gs.katmanlar if k.tur == "delik" and k.delik]
    dl = kaydet(c.delikler(delikler), f"{ad}_delik.png") if delikler else None
    km = c.poligon(gs.dishat_poly) if gs.dishat_poly else np.full((c.H, c.W), 255, np.uint8)
    if gs.kesikler:
        km = np.minimum(km, 255 - c.poligonlar(gs.kesikler))
    kart = kaydet(km, f"{ad}_kart.png")
    ozel = {}
    for tur in ("bakir", "maske", "serigrafi", "pasta"):
        for yz in ("ust", "alt"):
            k = sec(tur, yz)
            if k:
                ozel[f"{tur}_{yz}"] = next(L["png"] for L in katmanlar if L["dosya"] == k.dosya)
    return dict(W=c.W, H=c.H, px_mm=px_mm, x0=c.x0, y1=c.y1, kutu=gs.kutu,
                genislik=x1 - x0, yukseklik=y1 - y0, katmanlar=katmanlar, delik=dl, kart=kart, ozel=ozel,
                dishat=[[round(p[0], 3), round(p[1], 3)] for p in (gs.dishat_poly or
                        [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)])],
                kesikler=[[[round(p[0], 3), round(p[1], 3)] for p in k_] for k_ in gs.kesikler],
                delikler=[[round(h[0], 3), round(h[1], 3), round(h[2], 3), 1 if h[3] else 0]
                          for d_ in delikler for h in d_.delik][:20000],
                parcalar_3b=_parcalar_3b(gs, T),
                bakir_sayisi=len(gs.bakir), dishat_dosya=gs.dishat.dosya if gs.dishat else None,
                dosyalar=[dict(dosya=k.dosya, ad=katman_adi(k), tur=k.tur, kaynak=k.kaynak,
                               nesne=len(k.gerber.nesne) if k.gerber else (len(k.delik.delik) + len(k.delik.slot) if k.delik else 0))
                          for k in gs.katmanlar] + [dict(dosya=y, ad="—", tur="yok", kaynak="katman değil", nesne=0)
                                                     for y in gs.yoksayilan])


def proje_ciktisi_bul(proje_yolu, pcb_yolu=None):
    """Altium 'Project Outputs for *' / KiCad gerber klasörlerinde Gerber ara; en yeni ve PCB adına uyanı seç."""
    kok = Path(proje_yolu)
    kok = kok if kok.is_dir() else kok.parent
    adaylar = []
    for d in [kok] + [p for p in kok.iterdir() if p.is_dir() and not p.name.lower() in ("history", "__previews")]:
        try:
            dosyalar = [p for p in d.iterdir() if p.is_file()]
        except OSError:
            continue
        gerb = [p for p in dosyalar if re.search(r"\.(gtl|gbl|gts|gbs)$|f[_.]cu\.gbr$|b[_.]cu\.gbr$", p.name, re.I)]
        if not gerb:
            continue
        stem = Path(pcb_yolu).stem.lower() if pcb_yolu else ""
        uyum = sum(1 for p in gerb if p.stem.lower() == stem)
        adaylar.append((uyum, max(p.stat().st_mtime for p in gerb), d))
    if not adaylar:
        return None
    adaylar.sort(key=lambda t: (t[0] > 0, t[1]), reverse=True)
    return str(adaylar[0][2])


def xor_karsilastir(gs_a: GerberSet, gs_b: GerberSet, klasor_cikti, uzun_kenar: int = 1600, ad: str = "xor") -> dict:
    """İki Gerber setini (eski A ↔ yeni B) katman bazında piksel XOR farkıyla karşılaştırır.
    Yeşil = yalnız B'de (eklenen), Kırmızı = yalnız A'da (silinen), Gri = ortak.
    Aynı boyutlu iki setin orijini kayıksa (ör. göreli vs mutlak orijin) otomatik hizalar."""
    klasor_cikti = Path(klasor_cikti)
    klasor_cikti.mkdir(parents=True, exist_ok=True)
    xa0, ya0, xa1, ya1 = gs_a.kutu
    xb0, yb0, xb1, yb1 = gs_b.kutu
    en_a, boy_a = xa1 - xa0, ya1 - ya0
    en_b, boy_b = xb1 - xb0, yb1 - yb0
    ayni_boyut = abs(en_a - en_b) <= 1.5 and abs(boy_a - boy_b) <= 1.5
    orijin_kayik = abs(xa0 - xb0) > 1.0 or abs(ya0 - yb0) > 1.0
    hizalandi = ayni_boyut and orijin_kayik
    if hizalandi:
        kutu_a = (xa0, ya0, xa0 + max(en_a, en_b), ya0 + max(boy_a, boy_b))
        kutu_b = (xb0, yb0, xb0 + max(en_a, en_b), yb0 + max(boy_a, boy_b))
        px_mm = min(20.0, uzun_kenar / max(max(en_a, en_b) + 2, max(boy_a, boy_b) + 2, 1.0))
        ca = Cizici(kutu_a, px_mm)
        cb = Cizici(kutu_b, px_mm)
    else:
        kutu = (min(xa0, xb0), min(ya0, yb0), max(xa1, xb1), max(ya1, yb1))
        px_mm = min(20.0, uzun_kenar / max(kutu[2] - kutu[0] + 2, kutu[3] - kutu[1] + 2, 1.0))
        ca = cb = Cizici(kutu, px_mm)

    def _harita(gs: GerberSet):
        out = {}
        for k in gs.katmanlar:
            if k.gerber and k.tur in ("bakir", "maske", "serigrafi", "pasta", "dishat"):
                anahtar = (k.tur, k.yuz, k.sira if k.tur == "bakir" and k.yuz == "ic" else 0)
                out.setdefault(anahtar, k)
        return out

    ha, hb = _harita(gs_a), _harita(gs_b)
    anahtarlar = sorted(set(ha) | set(hb))
    H, W = min(ca.H, cb.H), min(ca.W, cb.W)
    sonuclar = []
    for idx, an in enumerate(anahtarlar):
        ka, kb = ha.get(an), hb.get(an)
        a_im = (ca.gerber(ka.gerber)[:H, :W] > 127) if ka and ka.gerber else np.zeros((H, W), dtype=bool)
        b_im = (cb.gerber(kb.gerber)[:H, :W] > 127) if kb and kb.gerber else np.zeros((H, W), dtype=bool)
        ortak = a_im & b_im
        eklenen = b_im & (~a_im)
        silinen = a_im & (~b_im)
        birlesim = int((a_im | b_im).sum())
        fark_px = int((eklenen | silinen).sum())
        fark_yuzde = round(100.0 * fark_px / max(birlesim, 1), 2) if birlesim else 0.0
        rgba = np.zeros((H, W, 4), dtype=np.uint8)
        rgba[ortak] = (145, 160, 150, 140)
        rgba[eklenen] = (56, 224, 128, 255)
        rgba[silinen] = (238, 78, 66, 255)
        png_ad = f"{ad}_{idx}.png"
        Image.fromarray(rgba, mode="RGBA").save(klasor_cikti / png_ad, optimize=True)
        sonuclar.append(dict(
            ad=katman_adi(kb or ka),
            dosya_a=ka.dosya if ka else None,
            dosya_b=kb.dosya if kb else None,
            fark_yuzde=fark_yuzde,
            eklenen_px=int(eklenen.sum()),
            silinen_px=int(silinen.sum()),
            png=png_ad,
        ))
    return dict(W=W, H=H, px_mm=px_mm, hizalandi=hizalandi,
                ofset=[round(xb0 - xa0, 3), round(yb0 - ya0, 3)] if hizalandi else [0.0, 0.0],
                katmanlar=sonuclar)
