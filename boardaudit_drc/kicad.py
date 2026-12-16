"""KiCad (6–9) okuyucusu: .kicad_pro, .kicad_pcb ve .kicad_sch (S-ifadesi metin dosyaları).

PCB varsa bağlantı, pin adları (pinfunction) ve parça alanları (KiCad 7+ footprint property'leri)
PCB'den gelir; şematik yalnız eksik alanları tamamlar. PCB yoksa yalnız parça/BOM denetimleri çalışır.
"""
from __future__ import annotations

import math
import re
from pathlib import Path

from .model import Bolge, Iz, Pad, Parca, Tasarim, Via, Yazi

_TOK = re.compile(r'\(|\)|"(?:[^"\\]|\\.)*"|[^\s()"]+')


class S(str):
    """Tırnaklı dizgi (sembolden ayırmak için)."""


def sexp(text):
    stack = [[]]
    for m in _TOK.finditer(text):
        t = m.group()
        if t == "(":
            stack.append([])
        elif t == ")":
            if len(stack) == 1:
                raise ValueError("S-ifadesinde fazladan ')' var")
            x = stack.pop()
            stack[-1].append(x)
        elif t[0] == '"':
            stack[-1].append(S(t[1:-1].replace('\\"', '"').replace("\\\\", "\\")))
        else:
            stack[-1].append(t)
    if len(stack) != 1:
        raise ValueError("S-ifadesinde kapanmamış '(' var")
    return stack[0][0] if stack[0] else []


def _cocuk(node, ad):
    return [c for c in node[1:] if isinstance(c, list) and c and c[0] == ad]


def _bir(node, ad):
    c = _cocuk(node, ad)
    return c[0] if c else None


def _f(node, ad, i=1, vars=None):
    c = _bir(node, ad)
    if c is None or len(c) <= i:
        return vars
    try:
        return float(c[i])
    except ValueError:
        return vars


def _props(node):
    out = {}
    for p in _cocuk(node, "property"):
        if len(p) >= 3:
            out[str(p[1])] = str(p[2])
    for t in _cocuk(node, "fp_text"):        # KiCad 6: reference/value fp_text olarak
        if len(t) >= 3 and t[1] in ("reference", "value"):
            out.setdefault("Reference" if t[1] == "reference" else "Value", str(t[2]))
    return out


def _yay_boyu(a, m, b):
    (x1, y1), (x2, y2), (x3, y3) = a, m, b
    d = 2 * (x1 * (y2 - y3) + x2 * (y3 - y1) + x3 * (y1 - y2))
    if abs(d) < 1e-12:
        return math.dist(a, b)
    ux = ((x1 ** 2 + y1 ** 2) * (y2 - y3) + (x2 ** 2 + y2 ** 2) * (y3 - y1) + (x3 ** 2 + y3 ** 2) * (y1 - y2)) / d
    uy = ((x1 ** 2 + y1 ** 2) * (x3 - x2) + (x2 ** 2 + y2 ** 2) * (x1 - x3) + (x3 ** 2 + y3 ** 2) * (x2 - x1)) / d
    r = math.dist((ux, uy), a)
    ang = lambda p: math.atan2(p[1] - uy, p[0] - ux)
    t1, t2, t3 = ang(a), ang(m), ang(b)
    span = (t3 - t1) % (2 * math.pi)
    if (t2 - t1) % (2 * math.pi) > span:      # orta nokta öbür taraftaysa yay ters yönde
        span = 2 * math.pi - span
    return r * span


def _yay_yolu(a, m, b, adim=10):
    (x1, y1), (x2, y2), (x3, y3) = a, m, b
    d = 2 * (x1 * (y2 - y3) + x2 * (y3 - y1) + x3 * (y1 - y2))
    if abs(d) < 1e-12:
        return [a, b]
    ux = ((x1 ** 2 + y1 ** 2) * (y2 - y3) + (x2 ** 2 + y2 ** 2) * (y3 - y1) + (x3 ** 2 + y3 ** 2) * (y1 - y2)) / d
    uy = ((x1 ** 2 + y1 ** 2) * (x3 - x2) + (x2 ** 2 + y2 ** 2) * (x1 - x3) + (x3 ** 2 + y3 ** 2) * (x2 - x1)) / d
    r = math.dist((ux, uy), a)
    t1, t2, t3 = (math.atan2(p[1] - uy, p[0] - ux) for p in (a, m, b))
    span = (t3 - t1) % (2 * math.pi)
    if (t2 - t1) % (2 * math.pi) > span:
        span -= 2 * math.pi
    k = max(2, int(abs(math.degrees(span)) / adim))
    return [(ux + r * math.cos(t1 + span * j / k), uy + r * math.sin(t1 + span * j / k)) for j in range(k + 1)]


def _genislik(g):
    st = _bir(g, "stroke")
    if st is not None:
        w = _f(st, "width", vars=None)
        if w is not None:
            return w
    return _f(g, "width", vars=0.12)


def _silk(T, g, don):
    L = _bir(g, "layer")
    if not L or str(L[1]) not in ("F.SilkS", "B.SilkS"):
        return
    yuz = "T" if str(L[1]) == "F.SilkS" else "B"
    w = _genislik(g)
    nok = lambda ad: (float(_bir(g, ad)[1]), float(_bir(g, ad)[2]))
    tur = g[0].split("_")[-1]
    if tur == "line":
        yol = [nok("start"), nok("end")]
    elif tur == "rect":
        (x0, y0), (x1, y1) = nok("start"), nok("end")
        yol = [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]
    elif tur == "arc" and _bir(g, "mid") is not None:
        yol = _yay_yolu(nok("start"), nok("mid"), nok("end"))
    elif tur == "circle":
        (cx, cy), (ex, ey) = nok("center"), nok("end")
        r = math.dist((cx, cy), (ex, ey))
        yol = [(cx + r * math.cos(math.radians(k * 10)), cy + r * math.sin(math.radians(k * 10))) for k in range(37)]
    else:
        return
    yol = [don(x, y) for x, y in yol]
    T.serigrafi.append((yuz, Iz(yuz, *yol[0], *yol[-1], w, None, uzunluk=1.0, yol=yol)))


def _yazi(T, g, don, frot, ref):
    L = _bir(g, "layer")
    if not L or str(L[1]) not in ("F.SilkS", "B.SilkS"):
        return
    if any(isinstance(x, list) and x and x[0] == "hide" and (len(x) == 1 or x[1] == "yes") for x in g) or "hide" in g[1:]:
        return
    ef = _bir(g, "effects")
    font = _bir(ef, "font") if ef else None
    if ef is not None and any(x == "hide" or (isinstance(x, list) and x[:2] == ["hide", "yes"]) for x in ef[1:]):
        return
    size = _bir(font, "size") if font else None
    h = float(size[1]) if size else 1.0
    th = _f(font, "thickness", vars=h * 0.15) if font else h * 0.15
    at = _bir(g, "at")
    if at is None:
        return
    x, y = don(float(at[1]), float(at[2]))
    if g[0] == "fp_text":
        tur, metin = {"reference": "designator", "value": "comment"}.get(str(g[1]), "serbest"), str(g[2])
    elif g[0] == "property":
        tur, metin = {"Reference": "designator", "Value": "comment"}.get(str(g[1]), "serbest"), str(g[2])
    else:
        tur, metin = "serbest", str(g[1])
    if tur == "designator" and ref:
        metin = ref
    T.yazilar.append(Yazi("T" if str(L[1]) == "F.SilkS" else "B", x, y, h, th, metin,
                          float(at[3]) if len(at) > 3 else 0.0, str(L[1]) == "B.SilkS", tur))


def pcb_oku(path, T: Tasarim):
    root = sexp(Path(path).read_text("utf-8"))
    netno = {}
    for n in _cocuk(root, "net"):
        if len(n) >= 3:
            netno[str(n[1])] = str(n[2]) or None

    def net_of(node):
        n = _bir(node, "net")
        if n is None or len(n) < 2:
            return None
        if len(n) >= 3:                         # (net 3 "GND")
            return str(n[2]) or None
        v = str(n[1])
        return netno.get(v, v if isinstance(n[1], S) else None) or None

    katman_turu = {}
    lay = _bir(root, "layers")
    sira = []
    if lay:
        for L in lay[1:]:
            if isinstance(L, list) and len(L) >= 3 and str(L[1]).endswith(".Cu"):
                sira.append(str(L[1]))
                katman_turu[str(L[1])] = str(L[2])
    ic = sorted([k for k in sira if k.startswith("In")], key=lambda k: int(re.findall(r"\d+", k)[0]))
    sira = ["F.Cu"] + ic + ["B.Cu"]
    T.katmanlar = [(k, "duzlem" if katman_turu.get(k) == "power" else "sinyal") for k in sira]
    # KiCad 7-9 katman yığını (setup -> stackup)
    setup = _bir(root, "setup")
    st = _bir(setup, "stackup") if setup else None
    if st:
        ogeler = []
        for ly in _cocuk(st, "layer"):
            if len(ly) < 2:
                continue
            lad = str(ly[1])
            ltur = str((_bir(ly, "type") or [None, ""])[1]).lower()
            kal = _f(ly, "thickness", vars=0.0) or 0.0
            er = _f(ly, "epsilon_r", vars=4.5) or 4.5
            ogeler.append((lad, ltur, kal, er))
        bakir_idx = [i for i, (lad, ltur, _, _) in enumerate(ogeler) if lad.endswith(".Cu") or ltur == "copper"]
        for pos, bi in enumerate(bakir_idx):
            lad, _, cu, _ = ogeler[bi]
            cu = cu or 0.035
            h_alt, er_top, er_agir = 0.0, 0.0, 0.0
            if pos + 1 < len(bakir_idx):
                for j in range(bi + 1, bakir_idx[pos + 1]):
                    _, dt, dk, der = ogeler[j]
                    if dt in ("core", "prepreg", "dielectric") or "dielectric" in ogeler[j][0].lower():
                        h_alt += dk
                        er_top += dk * der
                        er_agir += dk
            er_ort = (er_top / er_agir) if er_agir > 0 else 4.5
            T.yigin.append((lad, cu, h_alt, er_ort))

    for fp in _cocuk(root, "footprint") + _cocuk(root, "module"):
        pr = _props(fp)
        ref = pr.get("Reference", "?")
        at = _bir(fp, "at")
        fx, fy = float(at[1]), float(at[2])
        frot = float(at[3]) if len(at) > 3 else 0.0
        side = "B" if str(_bir(fp, "layer")[1]) == "B.Cu" else "T"
        p = Parca(ref=ref, deger=pr.get("Value", ""), kilif=str(fp[1]).split(":")[-1], lib=str(fp[1]),
                  aciklama=pr.get("Description", ""), x=fx, y=fy, rot=frot, yuz=side,
                  params={k: v for k, v in pr.items() if k not in ("Reference", "Value", "Footprint")},
                  sayfa=pr.get("Sheetname", ""))
        T.parcalar[ref] = p
        a = math.radians(frot)
        for pad in _cocuk(fp, "pad"):
            pat = _bir(pad, "at")
            px, py = float(pat[1]), float(pat[2])
            prot = float(pat[3]) if len(pat) > 3 else frot
            size = _bir(pad, "size")
            X = fx + px * math.cos(a) + py * math.sin(a)       # KiCad: y aşağı, açı saat yönünün tersi
            Y = fy - px * math.sin(a) + py * math.cos(a)
            lays = [str(x) for x in (_bir(pad, "layers") or [])[1:]]
            drill = _bir(pad, "drill")
            dl = 0.0
            if drill:
                nums = [x for x in drill[1:] if not isinstance(x, list) and re.match(r"^[\d.]+$", str(x))]
                dl = float(nums[0]) if nums else 0.0
            yuz = "*" if ("*.Cu" in lays or dl > 0) else ("B" if "B.Cu" in lays else "T")
            pin = str(pad[1])
            fn = _bir(pad, "pinfunction")
            if fn and pin:
                p.pinler[pin] = str(fn[1])
            T.padler.append(Pad(ref=ref, pin=pin, net=net_of(pad), x=X, y=Y, w=float(size[1]), h=float(size[2]),
                                rot=prot, yuz=yuz, delik=dl,
                                sekil="yuvarlak" if str(pad[3]) in ("circle", "oval") else "dikdortgen",
                                kaplamali=str(pad[2]) != "np_thru_hole"))
        # footprint serigrafisi ve yazıları (footprint'e göre yerel koordinat)
        don = lambda px, py: (fx + px * math.cos(a) + py * math.sin(a), fy - px * math.sin(a) + py * math.cos(a))
        for g in _cocuk(fp, "fp_line") + _cocuk(fp, "fp_arc") + _cocuk(fp, "fp_rect") + _cocuk(fp, "fp_circle"):
            _silk(T, g, don)
        for tx in _cocuk(fp, "fp_text") + _cocuk(fp, "property"):
            _yazi(T, tx, don, frot, ref)
    for s in _cocuk(root, "segment"):
        st, en = _bir(s, "start"), _bir(s, "end")
        T.izler.append(Iz(str(_bir(s, "layer")[1]), float(st[1]), float(st[2]), float(en[1]), float(en[2]),
                          _f(s, "width", vars=0.0), net_of(s)))
    for s in _cocuk(root, "arc"):
        st, md, en = _bir(s, "start"), _bir(s, "mid"), _bir(s, "end")
        a_, m_, b_ = (float(st[1]), float(st[2])), (float(md[1]), float(md[2])), (float(en[1]), float(en[2]))
        T.izler.append(Iz(str(_bir(s, "layer")[1]), *a_, *b_, _f(s, "width", vars=0.0), net_of(s),
                          uzunluk=_yay_boyu(a_, m_, b_), yol=_yay_yolu(a_, m_, b_)))
    for v in _cocuk(root, "via"):
        at = _bir(v, "at")
        T.vialar.append(Via(float(at[1]), float(at[2]), _f(v, "size", vars=0.0), _f(v, "drill", vars=0.0), net_of(v)))
    for z in _cocuk(root, "zone"):
        nn = _bir(z, "net_name")
        name = str(nn[1]) if nn and len(nn) > 1 and nn[1] else None
        layers = [str(x) for x in ((_bir(z, "layers") or _bir(z, "layer") or [None])[1:])]
        dolu = _cocuk(z, "filled_polygon")
        for fp_ in dolu or _cocuk(z, "polygon")[:1]:
            pts = _bir(fp_, "pts")
            if not pts:
                continue
            poly = [(float(q[1]), float(q[2])) for q in pts[1:] if isinstance(q, list) and q[0] == "xy"]
            fl = _bir(fp_, "layer")
            for L in ([str(fl[1])] if fl else layers):
                T.bolgeler.append(Bolge(L, name, poly, dokum=bool(dolu)))
    # dış hat: Edge.Cuts üzerindeki çizgi/yay/dikdörtgen/çokgen
    for g in root[1:]:
        if not isinstance(g, list) or g[0] not in ("gr_line", "gr_arc", "gr_rect", "gr_poly", "gr_circle"):
            continue
        L = _bir(g, "layer")
        if not L or str(L[1]) != "Edge.Cuts":
            continue
        if g[0] == "gr_line":
            a, b = _bir(g, "start"), _bir(g, "end")
            T.kenar.append((float(a[1]), float(a[2]), float(b[1]), float(b[2])))
        elif g[0] == "gr_rect":
            a, b = _bir(g, "start"), _bir(g, "end")
            x0, y0, x1, y1 = float(a[1]), float(a[2]), float(b[1]), float(b[2])
            T.kenar += [(x0, y0, x1, y0), (x1, y0, x1, y1), (x1, y1, x0, y1), (x0, y1, x0, y0)]
        elif g[0] == "gr_poly":
            pts = [(float(q[1]), float(q[2])) for q in _bir(g, "pts")[1:] if q[0] == "xy"]
            T.kenar += [(*pts[i], *pts[(i + 1) % len(pts)]) for i in range(len(pts))]
        elif g[0] == "gr_arc":
            a, m, b = _bir(g, "start"), _bir(g, "mid"), _bir(g, "end")
            if m is not None:
                pts = _yay_yolu((float(a[1]), float(a[2])), (float(m[1]), float(m[2])), (float(b[1]), float(b[2])))
                T.kenar += [(*pts[i], *pts[i + 1]) for i in range(len(pts) - 1)]
        elif g[0] == "gr_circle":
            c, e = _bir(g, "center"), _bir(g, "end")
            if c and e:
                cx, cy = float(c[1]), float(c[2])
                r = math.dist((cx, cy), (float(e[1]), float(e[2])))
                pts = [(cx + r * math.cos(math.radians(k * 10)), cy + r * math.sin(math.radians(k * 10))) for k in range(37)]
                T.kenar += [(*pts[i], *pts[i + 1]) for i in range(len(pts) - 1)]
    kimlik = lambda px, py: (px, py)
    for g in root[1:]:
        if isinstance(g, list) and g and g[0] in ("gr_line", "gr_arc", "gr_rect", "gr_circle"):
            _silk(T, g, kimlik)
        elif isinstance(g, list) and g and g[0] == "gr_text":
            _yazi(T, g, kimlik, 0.0, None)
    T.pcb_var = True
    T.y_yukari = False
    T.dosyalar.append(str(path))


_KICAD_PIN = {"input": "giris", "output": "cikis", "bidirectional": "gc", "tri_state": "uc_durum",
              "passive": "pasif", "power_in": "guc_giris", "power_out": "guc_cikis", "open_collector": "acik_kollektor",
              "open_emitter": "acik_emitor", "unspecified": "belirsiz", "free": "belirsiz", "no_connect": "bagsiz"}


def _sch_dosya(path, T, gorulen, lib_pin):
    path = Path(path).resolve()
    if path in gorulen or not path.exists():
        return
    gorulen.add(path)
    root = sexp(path.read_text("utf-8"))
    T.dosyalar.append(str(path))
    libs = _bir(root, "lib_symbols")
    if libs:
        for sym in _cocuk(libs, "symbol"):
            pins, turler = {}, {}
            for sub in [sym] + _cocuk(sym, "symbol"):
                for pin in _cocuk(sub, "pin"):
                    nm, nu = _bir(pin, "name"), _bir(pin, "number")
                    if nu:
                        pins[str(nu[1])] = str(nm[1]) if nm else ""
                        if len(pin) > 1:
                            turler[str(nu[1])] = _KICAD_PIN.get(str(pin[1]), "belirsiz")
            lib_pin[str(sym[1])] = pins
            lib_pin["tur:" + str(sym[1])] = turler
    for sym in _cocuk(root, "symbol"):
        pr = _props(sym)
        ref = pr.get("Reference", "")
        inst = _bir(sym, "instances")              # hiyerarşide gerçek designator
        if inst:
            for proj in _cocuk(inst, "project"):
                for pth in _cocuk(proj, "path"):
                    r = _bir(pth, "reference")
                    if r:
                        ref = str(r[1])
        if not ref or ref.startswith("#") or ref.endswith("?"):
            continue                                # güç sembolleri ve numarasız parçalar
        lid = str((_bir(sym, "lib_id") or [None, ""])[1])
        q = T.parcalar.get(ref)
        prm = {k: v for k, v in pr.items() if k not in ("Reference", "Value", "Footprint")}
        if q is None:
            T.parcalar[ref] = Parca(ref=ref, deger=pr.get("Value", ""), kilif=pr.get("Footprint", "").split(":")[-1],
                                    lib=lid, aciklama=pr.get("Description", ""), params=prm,
                                    pinler=dict(lib_pin.get(lid, {})), sayfa=path.stem,
                                    pin_tur=dict(lib_pin.get("tur:" + lid, {})))
        else:
            for k, v in prm.items():
                q.params.setdefault(k, v)
            q.deger = q.deger or pr.get("Value", "")
            q.lib = lid or q.lib
            for k, v in lib_pin.get(lid, {}).items():
                q.pinler.setdefault(k, v)
            q.pin_tur.update(lib_pin.get("tur:" + lid, {}))
            q.sayfa = q.sayfa or path.stem
    for sh in _cocuk(root, "sheet"):
        f = _props(sh).get("Sheetfile") or _props(sh).get("Sheet file")
        if f:
            _sch_dosya(path.parent / f, T, gorulen, lib_pin)


def yukle(yol, ad=None):
    yol = Path(yol)
    base = yol.with_suffix("")
    pcb = base.with_suffix(".kicad_pcb") if yol.suffix != ".kicad_pcb" else yol
    sch = base.with_suffix(".kicad_sch") if yol.suffix != ".kicad_sch" else yol
    T = Tasarim(ad=ad or base.name, kaynak="kicad")
    if pcb.exists():
        pcb_oku(pcb, T)
    if sch.exists():
        n0 = len(T.dosyalar)
        _sch_dosya(sch, T, set(), {})
        T.sch_var = len(T.dosyalar) > n0
    if not T.pcb_var:
        T.notlar.append("KiCad PCB yok: bağlantıya dayalı denetimler (dekuplaj, kristal, LDO girişi) çalışmaz")
    return T
