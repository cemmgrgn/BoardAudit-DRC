"""Altium Designer okuyucusu: PrjPcb, PcbDoc (ikili OLE) ve SchDoc.

Dosyalar yalnız okunur; hiçbir Altium dosyasına yazılmaz.
"""
from __future__ import annotations

import math
import os
import re
import struct
from collections import defaultdict
from pathlib import Path

import olefile

from .model import Bolge, Iz, Pad, Parca, Tasarim, Via, Yazi

U = 0.0254 / 10000           # Altium iç birimi (1/10000 mil) -> mm
NSUB = {1: 1, 2: 6, 3: 1, 4: 1, 5: 2, 6: 1, 11: 1, 12: 1}
KAT_UST, KAT_ALT, KAT_COK = 1, 32, 74
BAKIR = set(range(1, 33)) | set(range(39, 55))


def _kv(txt):
    return dict(p.split("=", 1) for p in txt.split("|") if "=" in p)


def _mil(v):
    v = v.strip().lower()
    if v.endswith("mm"):
        return float(v[:-2])
    return float(v[:-3]) * 0.0254 if v.endswith("mil") else float(v) * 0.0254


def _ole(path):
    try:
        return olefile.OleFileIO(str(path))
    except PermissionError as e:   # Altium dosyayı kilitlediyse
        raise RuntimeError(f"{path} okunamadı (Altium'da açık ve kilitli olabilir): {e}")


def _metin_kayitlari(o, akim):
    raw = o.openstream(akim).read()
    out, i = [], 0
    while i + 4 <= len(raw):
        n = struct.unpack_from("<I", raw, i)[0]
        out.append(_kv(raw[i + 4:i + 4 + n].decode("latin1").strip("\0")))
        i += 4 + n
    return out


def _ilkeller(o, akim):
    if not o.exists(akim):
        return []
    b = o.openstream(akim).read()
    out, i = [], 0
    while i < len(b):
        t = b[i]
        i += 1
        subs = []
        for _ in range(NSUB.get(t, 1)):
            n = struct.unpack_from("<I", b, i)[0]
            subs.append(b[i + 4:i + 4 + n])
            i += 4 + n
        out.append((t, subs))
    return out


# --------------------------------------------------------------------------- PrjPcb
def proje_belgeleri(prj):
    prj = Path(prj)
    sch, pcb = [], []
    for line in prj.read_text("latin1").splitlines():
        m = re.match(r"DocumentPath=(.+)", line.strip())
        if not m:
            continue
        p = (prj.parent / m.group(1).replace("\\", "/")).resolve()
        if p.suffix.lower() == ".schdoc":
            sch.append(p)
        elif p.suffix.lower() == ".pcbdoc":
            pcb.append(p)
    return sch, pcb


# --------------------------------------------------------------------------- PcbDoc
def _katman_adlari(b):
    ad = {KAT_UST: "Top", KAT_ALT: "Bottom"}
    for k in range(2, 32):
        if b.get(f"LAYER{k}NAME"):
            ad[k] = b[f"LAYER{k}NAME"]
    for k in range(39, 55):
        ad[k] = b.get(f"LAYER{k}NAME") or f"Plane{k - 38}"
    return ad


def _yigin(b):
    """LAYERnPREV bağlı listesinden bakır katman sırası (üstten alta)."""
    sonraki = {}
    for k in BAKIR:
        p = b.get(f"LAYER{k}PREV")
        if p and p != "0":
            sonraki[int(p)] = k
    sira, cur = [KAT_UST], KAT_UST
    for _ in range(64):
        cur = sonraki.get(cur)
        if cur is None or cur in sira:
            break
        sira.append(cur)
        if cur == KAT_ALT:
            break
    if KAT_ALT not in sira:
        sira.append(KAT_ALT)
    return sira


def _dis_hat(b):
    n = 0
    while f"VX{n}" in b:
        n += 1
    pts = [(_mil(b[f"VX{i}"]), _mil(b[f"VY{i}"]), b.get(f"KIND{i}", "0"), i) for i in range(n)]
    seg = []
    for (x1, y1, kind, i), (x2, y2, _, _) in zip(pts, pts[1:]):
        if kind == "1":       # yay: merkez CX/CY, yarıçap R, açı SA..EA
            cx, cy, r = _mil(b[f"CX{i}"]), _mil(b[f"CY{i}"]), _mil(b[f"R{i}"])
            a0, a1 = float(b[f"SA{i}"]), float(b[f"EA{i}"])
            if a1 < a0:
                a1 += 360
            k = max(2, int((a1 - a0) / 15))
            q = [(cx + r * math.cos(math.radians(a0 + (a1 - a0) * j / k)), cy + r * math.sin(math.radians(a0 + (a1 - a0) * j / k))) for j in range(k + 1)]
            # yayın hangi uçtan başladığı köşe sırasına göre değişir
            if math.dist(q[0], (x1, y1)) > math.dist(q[-1], (x1, y1)):
                q.reverse()
            for (ax, ay), (bx, by) in zip(q, q[1:]):
                seg.append((ax, ay, bx, by))
        elif (x1, y1) != (x2, y2):
            seg.append((x1, y1, x2, y2))
    return seg


def pcb_oku(path, T: Tasarim):
    o = _ole(path)
    try:
        _pcb_oku_ic(o, path, T)
    finally:
        o.close()


def _pcb_oku_ic(o, path, T: Tasarim):
    b = _kv(o.openstream(["Board6", "Data"]).read().decode("latin1"))
    ad = _katman_adlari(b)
    netler = [r.get("NAME") for r in _metin_kayitlari(o, "Nets6/Data")]
    net = lambda i: netler[i] if i < len(netler) else None
    crec = _metin_kayitlari(o, "Components6/Data")
    refs = []
    for c in crec:
        ref = c.get("SOURCEDESIGNATOR") or c.get("NAME") or f"?{len(refs)}"
        refs.append(ref)
        T.parcalar[ref] = Parca(ref=ref, kilif=c.get("PATTERN", ""), lib=c.get("SOURCELIBREFERENCE", ""),
                                aciklama=c.get("SOURCEDESCRIPTION", ""), x=_mil(c["X"]), y=_mil(c["Y"]),
                                rot=float(c.get("ROTATION", "0")) % 360,
                                yuz="B" if c.get("LAYER") == "BOTTOM" else "T",
                                sayfa=c.get("SOURCEHIERARCHICALPATH", ""))
    for t, s in _ilkeller(o, "Pads6/Data"):
        m = s[4]
        if len(m) < 61:
            continue
        ci = struct.unpack_from("<H", m, 7)[0]
        x, y, sx, sy = struct.unpack_from("<4i", m, 13)
        hole = struct.unpack_from("<i", m, 45)[0]
        rot = struct.unpack_from("<d", m, 52)[0]
        lay = m[0]
        nm = s[0][1:1 + s[0][0]].decode("latin1") if s[0] else ""
        mx, my = struct.unpack_from("<2i", m, 29)
        T.padler.append(Pad(ref=refs[ci] if ci < len(refs) else None, pin=nm, net=net(struct.unpack_from("<H", m, 3)[0]),
                            x=x * U, y=y * U, w=sx * U, h=sy * U, rot=rot % 360, ic_w=mx * U, ic_h=my * U,
                            yuz="*" if lay == KAT_COK or hole > 0 else ("B" if lay == KAT_ALT else "T"), delik=hole * U,
                            sekil="yuvarlak" if m[49] == 1 else "dikdortgen", kaplamali=bool(m[60]) if hole > 0 else True))
    serigrafi = {33: "T", 34: "B"}
    for t, s in _ilkeller(o, "Tracks6/Data"):
        m = s[0]
        if len(m) < 33:
            continue
        lay = m[0]
        poly, ci = struct.unpack_from("<HH", m, 5)
        x1, y1, x2, y2, w = struct.unpack_from("<5i", m, 13)
        if lay in serigrafi:
            T.serigrafi.append((serigrafi[lay], Iz(serigrafi[lay], x1 * U, y1 * U, x2 * U, y2 * U, w * U, None)))
            continue
        if lay not in BAKIR or lay >= 39:
            continue          # mekanik katman ya da iç düzlem bölme çizgisi
        iz = Iz(ad.get(lay, str(lay)), x1 * U, y1 * U, x2 * U, y2 * U, w * U, net(struct.unpack_from("<H", m, 3)[0]))
        (T.izler if poly == 0xFFFF and ci == 0xFFFF else T.ek_bakir).append(iz)   # döküm / footprint bakırı ayrı
    for t, s in _ilkeller(o, "Arcs6/Data"):
        m = s[0]
        if len(m) < 45:
            continue
        lay = m[0]
        poly, ci = struct.unpack_from("<HH", m, 5)
        if not (lay in serigrafi or (lay in BAKIR and lay < 39)):
            continue
        cx, cy, r = struct.unpack_from("<3i", m, 13)
        a0, a1 = struct.unpack_from("<2d", m, 25)
        w = struct.unpack_from("<i", m, 41)[0]
        span = (a1 - a0) % 360 or 360
        k = max(2, int(span / 10))
        yol = [(cx * U + r * U * math.cos(math.radians(a0 + span * j / k)),
                cy * U + r * U * math.sin(math.radians(a0 + span * j / k))) for j in range(k + 1)]
        iz = Iz(ad.get(lay, str(lay)) if lay not in serigrafi else serigrafi[lay], *yol[0], *yol[-1], w * U,
                net(struct.unpack_from("<H", m, 3)[0]) if lay not in serigrafi else None,
                uzunluk=r * U * math.radians(span), yol=yol)
        if lay in serigrafi:
            T.serigrafi.append((serigrafi[lay], iz))
        else:
            (T.izler if poly == 0xFFFF and ci == 0xFFFF else T.ek_bakir).append(iz)
    for t, s in _ilkeller(o, "Vias6/Data"):
        m = s[0]
        if len(m) < 29:
            continue
        x, y, d, h = struct.unpack_from("<4i", m, 13)
        T.vialar.append(Via(x * U, y * U, d * U, h * U, net(struct.unpack_from("<H", m, 3)[0])))
    # dökümler: Regions6 (çokgen köşeleri double, iç birim); netleri Polygons6 üzerinden
    poligonlar = _metin_kayitlari(o, "Polygons6/Data") if o.exists("Polygons6/Data") else []
    for t, s in _ilkeller(o, "Regions6/Data"):
        m = s[0]
        if len(m) < 26 or m[0] not in BAKIR or m[0] >= 39:
            continue
        lay = m[0]
        rnet, poly, ci = struct.unpack_from("<HHH", m, 3)
        hc = struct.unpack_from("<H", m, 14)[0]
        pl = struct.unpack_from("<I", m, 18)[0]
        pr = _kv(m[22:22 + pl].decode("latin1").strip("\0"))
        if pr.get("KEEPOUT") == "TRUE" or pr.get("ISBOARDCUTOUT") == "TRUE" or m[2] == 2 or pr.get("KIND", "0") != "0":
            continue          # yasak bölge, kart kesiği ya da döküm kesiği (KIND=1): bakır değil
        j = 22 + pl
        n = struct.unpack_from("<I", m, j)[0]
        j += 4
        dis = [(a * U, b * U) for a, b in (struct.unpack_from("<dd", m, j + 16 * q) for q in range(n))]
        j += 16 * n
        ic = []
        for _ in range(hc):
            hn = struct.unpack_from("<I", m, j)[0]
            j += 4
            ic.append([(a * U, b * U) for a, b in (struct.unpack_from("<dd", m, j + 16 * q) for q in range(hn))])
            j += 16 * hn
        nn = None
        if rnet != 0xFFFF:
            nn = net(rnet)
        elif poly != 0xFFFF and poly < len(poligonlar):
            pnet = poligonlar[poly].get("NET")
            nn = net(int(pnet)) if pnet and pnet.isdigit() else None
        if len(dis) >= 3:
            T.bolgeler.append(Bolge(ad.get(lay, str(lay)), nn, dis, ic, dokum=True))
    for t, s in _ilkeller(o, "Fills6/Data"):
        m = s[0]
        if len(m) < 37 or m[0] not in BAKIR or m[0] >= 39:
            continue
        lay = m[0]
        x1, y1, x2, y2 = (v * U for v in struct.unpack_from("<4i", m, 13))
        rot = math.radians(struct.unpack_from("<d", m, 29)[0])
        cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
        pts = []
        for px, py in ((x1, y1), (x2, y1), (x2, y2), (x1, y2)):
            dx, dy = px - cx, py - cy
            pts.append((cx + dx * math.cos(rot) - dy * math.sin(rot), cy + dx * math.sin(rot) + dy * math.cos(rot)))
        T.bolgeler.append(Bolge(ad.get(lay, str(lay)), net(struct.unpack_from("<H", m, 3)[0]), pts, dokum=True))
    # serigrafi yazıları (yalnız görünenler: designator NAMEON, comment COMMENTON)
    for t, s in _ilkeller(o, "Texts6/Data"):
        m = s[0]
        if len(m) < 42 or m[0] not in serigrafi:
            continue
        ci = struct.unpack_from("<H", m, 7)[0]
        yorum, des = m[40] == 1, m[41] == 1
        c = crec[ci] if ci < len(crec) else {}
        if (des and c.get("NAMEON") == "FALSE") or (yorum and c.get("COMMENTON") != "TRUE"):
            continue
        x, y, h = struct.unpack_from("<3i", m, 13)
        metin = s[1][1:1 + s[1][0]].decode("latin1") if len(s) > 1 and s[1] else ""
        if des and ci < len(refs):
            metin = metin if metin and not metin.startswith(".") else refs[ci]
        T.yazilar.append(Yazi(serigrafi[m[0]], x * U, y * U, h * U, struct.unpack_from("<i", m, 36)[0] * U, metin,
                              struct.unpack_from("<d", m, 27)[0], bool(m[35]),
                              "designator" if des else ("comment" if yorum else "serbest")))
    sira = _yigin(b)
    for k in sira:
        if k >= 39:
            pn = b.get(f"PLANE{k - 38}NETNAME")
            T.katmanlar.append((ad[k], "duzlem"))
            T.bolgeler.append(Bolge(ad[k], None if not pn or pn == "(No Net)" else pn, []))
        else:
            T.katmanlar.append((ad[k], "sinyal"))
    for k in sira:                        # empedans hesabı için yığın (Altium LAYERnDIELHEIGHT / DIELCONST)
        try:
            cu = _mil(b.get(f"LAYER{k}COPTHICK", "1.4mil"))
            h = _mil(b.get(f"LAYER{k}DIELHEIGHT", "0mil")) if k != sira[-1] else 0.0
            er = float(b.get(f"LAYER{k}DIELCONST", "4.5") or 4.5)
        except ValueError:
            cu, h, er = 0.035, 0.0, 4.5
        T.yigin.append((ad[k], cu, h, er))
    T.kenar = _dis_hat(b)
    T.pcb_var = True
    T.y_yukari = True
    T.dosyalar.append(str(path))


# --------------------------------------------------------------------------- SchDoc
def _sch_kayitlari(path):
    o = _ole(path)
    try:
        data = o.openstream("FileHeader").read()
    finally:
        o.close()
    out, pos = [], 0
    while pos + 4 <= len(data):
        ln = struct.unpack_from("<I", data, pos)[0] & 0xFFFFFF
        typ = data[pos + 3]
        body = data[pos + 4:pos + 4 + ln]
        pos += 4 + ln
        if typ != 0:
            out.append({"_BIN": True})
            continue
        d = {}
        for part in body.rstrip(b"\x00").split(b"|"):
            if b"=" in part:
                k, v = part.split(b"=", 1)
                key = k.decode("latin1").upper()
                if key.startswith("%UTF8%"):
                    d[key[6:]] = v.decode("utf-8", "replace")
                else:
                    d.setdefault(key, v.decode("cp1254", "replace"))
        out.append(d)
    return out[1:] if out and "HEADER" in out[0] else out


def _koord(r, k):
    return int(r.get(k, 0) or 0) * 100000 + int(r.get(k + "_FRAC", 0) or 0)


def _ustunde(p, a, b):
    (x, y), (x1, y1), (x2, y2) = p, a, b
    if (x2 - x1) * (y - y1) != (y2 - y1) * (x - x1):
        return False
    return min(x1, x2) <= x <= max(x1, x2) and min(y1, y2) <= y <= max(y1, y2)


class _UF:
    def __init__(self):
        self.p = {}

    def f(self, a):
        self.p.setdefault(a, a)
        while self.p[a] != a:
            self.p[a] = self.p[self.p[a]]
            a = self.p[a]
        return a

    def u(self, a, b):
        self.p[self.f(a)] = self.f(b)


# SchDoc pin kaydındaki ELECTRICAL alanı
_ALTIUM_PIN = {"0": "giris", "1": "gc", "2": "cikis", "3": "acik_kollektor", "4": "pasif", "5": "uc_durum",
               "6": "acik_emitor", "7": "guc"}


def sch_oku(path):
    """Bir SchDoc'tan parçalar ve sayfa içi geometrik bağlantı.
    Döner: parcalar {ref: Parca}, baglar [(ad_kumesi, [(ref, pin), ...])]"""
    recs = _sch_kayitlari(path)
    sayfa = Path(path).stem
    comps, pins, wires, labels, juncs, noerc = {}, [], [], [], [], []
    for i, r in enumerate(recs):
        t = r.get("RECORD")
        if t == "1":
            comps[i] = dict(lib=r.get("LIBREFERENCE", ""), desc=r.get("COMPONENTDESCRIPTION", ""),
                            part=r.get("CURRENTPARTID", "1"), mode=r.get("DISPLAYMODE", "0"),
                            ref=None, params={}, fp="")
        elif t == "2":
            o = int(r.get("OWNERINDEX", -1))
            c = comps.get(o)
            if c is None or r.get("OWNERPARTID", "-1") not in ("-1", "0", c["part"]) \
                    or r.get("OWNERPARTDISPLAYMODE", "0") != c["mode"]:
                continue
            x, y, L = _koord(r, "LOCATION.X"), _koord(r, "LOCATION.Y"), _koord(r, "PINLENGTH")
            dx, dy = [(1, 0), (0, 1), (-1, 0), (0, -1)][int(r.get("PINCONGLOMERATE", 0)) & 3]
            pins.append((o, r.get("NAME", ""), r.get("DESIGNATOR", ""), (x + dx * L, y + dy * L),
                         _ALTIUM_PIN.get(r.get("ELECTRICAL", "0"), "giris")))
        elif t == "34":
            o = int(r.get("OWNERINDEX", -1))
            if o in comps:
                comps[o]["ref"] = r.get("TEXT")
        elif t == "41":
            o = int(r.get("OWNERINDEX", -1))
            if o in comps and r.get("NAME"):
                comps[o]["params"][r["NAME"]] = r.get("TEXT", "")
        elif t == "45":
            o = int(r.get("OWNERINDEX", -1))
            if r.get("MODELTYPE") == "PCBLIB" and r.get("ISCURRENT") == "T":
                # 45 kaydının sahibi bir 44 (implementation list); onun sahibi parça
                own = int(recs[o].get("OWNERINDEX", -1)) if 0 <= o < len(recs) else -1
                if own in comps:
                    comps[own]["fp"] = r.get("MODELNAME", "")
        elif t == "27":
            n = int(r.get("LOCATIONCOUNT", 0))
            wires.append([(_koord(r, f"X{k}"), _koord(r, f"Y{k}")) for k in range(1, n + 1)])
        elif t in ("25", "17"):
            labels.append((r.get("TEXT", ""), (_koord(r, "LOCATION.X"), _koord(r, "LOCATION.Y")), t))
        elif t == "18":
            x, y, w = _koord(r, "LOCATION.X"), _koord(r, "LOCATION.Y"), _koord(r, "WIDTH")
            vert = int(r.get("STYLE", 0) or 0) >= 4
            labels.append((r.get("NAME", ""), (x, y), "18"))
            labels.append((r.get("NAME", ""), (x, y + w) if vert else (x + w, y), "18"))
        elif t == "29":
            juncs.append((_koord(r, "LOCATION.X"), _koord(r, "LOCATION.Y")))
        elif t == "22":                                     # No ERC işareti
            noerc.append((_koord(r, "LOCATION.X"), _koord(r, "LOCATION.Y")))

    parcalar = {}
    for i, c in comps.items():
        ref = c["ref"]
        if not ref or ref.endswith("?"):
            continue
        prm = dict(c["params"])
        com = prm.get("Comment", "")
        if com.startswith("="):           # Altium dolaylı parametre: "=Value"
            com = prm.get(com[1:], com)
        p = parcalar.get(ref) or Parca(ref=ref, lib=c["lib"], aciklama=c["desc"], kilif=c["fp"], sayfa=sayfa)
        p.params.update(prm)
        p.deger = p.deger or prm.get("Value") or com
        p.kilif = p.kilif or c["fp"]
        parcalar[ref] = p
    for o, name, num, pt, tur in pins:
        ref = comps[o]["ref"]
        if ref in parcalar:
            parcalar[ref].pinler[num] = name
            parcalar[ref].pin_tur[num] = tur
            if any(abs(pt[0] - a) < 1e-3 and abs(pt[1] - b) < 1e-3 for a, b in noerc):
                parcalar[ref].nc_pinler.add(num)

    # sayfa içi geometrik bağlantı (ızgara indeksli: O(W))
    uf = _UF()
    segs = [(w[k], w[k + 1], ("w", wi)) for wi, w in enumerate(wires) for k in range(len(w) - 1)]
    for wi in range(len(wires)):
        uf.f(("w", wi))
    H = 1000000  # 100 mil (100000 = 10 mil iç birimi) ızgara hücresi
    izgara = defaultdict(list)

    def _hucreler(a, b):
        x0, x1 = (a[0], b[0]) if a[0] <= b[0] else (b[0], a[0])
        y0, y1 = (a[1], b[1]) if a[1] <= b[1] else (b[1], a[1])
        return [(cx, cy) for cx in range(x0 // H, x1 // H + 1) for cy in range(y0 // H, y1 // H + 1)]

    for idx, (a, b, wid) in enumerate(segs):
        for hc in _hucreler(a, b):
            izgara[hc].append(idx)
    for a, b, i1 in segs:
        aday = set(izgara.get((a[0] // H, a[1] // H), ())) | set(izgara.get((b[0] // H, b[1] // H), ()))
        for idx in aday:
            c, d, i2 = segs[idx]
            if i1 != i2 and (_ustunde(a, c, d) or _ustunde(b, c, d)):
                uf.u(i1, i2)
    for j in juncs:
        hit = [segs[idx][2] for idx in izgara.get((j[0] // H, j[1] // H), ()) if _ustunde(j, segs[idx][0], segs[idx][1])]
        for h in hit[1:]:
            uf.u(hit[0], h)
    nokta = {}

    def bagla(node, p):
        uf.f(node)
        for idx in izgara.get((p[0] // H, p[1] // H), ()):
            a, b, wid = segs[idx]
            if _ustunde(p, a, b):
                uf.u(node, wid)
        if p in nokta:
            uf.u(node, nokta[p])
        nokta.setdefault(p, node)

    for i, (o, name, num, p, _) in enumerate(pins):
        bagla(("p", i), p)
    for i, (txt, p, k) in enumerate(labels):
        bagla(("l", i), p)
    gr = defaultdict(lambda: (set(), []))
    for i, (txt, p, k) in enumerate(labels):
        gr[uf.f(("l", i))][0].add(txt)
    for i, (o, name, num, p, _) in enumerate(pins):
        ref = comps[o]["ref"]
        if ref in parcalar:
            gr[uf.f(("p", i))][1].append((ref, num))
    return parcalar, [(adlar, uc) for adlar, uc in gr.values() if uc]


def sch_birlestir(dosyalar, T: Tasarim):
    """Sayfaları okur; parçaları T'ye ekler, PCB yoksa adlara göre (düz) birleştirilmiş netlist kurar."""
    uf = _UF()
    adlar = {}
    tum = []
    okunan = 0
    for f in dosyalar:
        try:
            parcalar, baglar = sch_oku(f)
        except Exception as e:      # bozuk / farklı sürüm sayfa: raporda not düş, devam et
            T.notlar.append(f"{Path(f).name} okunamadı: {e}")
            continue
        T.dosyalar.append(str(f))
        okunan += 1
        for ref, p in parcalar.items():
            q = T.parcalar.get(ref)
            if q is None:
                T.parcalar[ref] = p
            else:            # PCB'den gelen parçayı şematik bilgisiyle zenginleştir
                q.params.update(p.params)
                q.deger = q.deger or p.deger
                q.lib = p.lib or q.lib
                q.aciklama = q.aciklama or p.aciklama
                q.pinler.update(p.pinler)
                q.pin_tur.update(p.pin_tur)
                q.nc_pinler |= p.nc_pinler
                q.sayfa = p.sayfa or q.sayfa
        for k, (ad, uc) in enumerate(baglar):
            node = (str(f), k)
            uf.f(node)
            tum.append((node, ad, uc))
            for a in ad:
                key = a.upper()
                if key in adlar:
                    uf.u(node, adlar[key])
                adlar.setdefault(key, node)
    nets = defaultdict(lambda: (set(), []))
    for node, ad, uc in tum:
        r = uf.f(node)
        nets[r][0].update(ad)
        nets[r][1].extend(uc)
    out, pin_net = {}, defaultdict(dict)
    for i, (ad, uc) in enumerate(nets.values()):
        if not ad and len(uc) < 2:
            continue
        name = sorted(ad, key=lambda s: (len(s), s))[0] if ad else f"N${i}"
        out.setdefault(name, []).extend(uc)
        for ref, pin in uc:
            pin_net[ref][pin] = name
    T._sch_netler = out
    T._sch_pin_net = pin_net
    T.sch_var = okunan > 0


def yukle(yol, pcb=None, sch=None, ad=None):
    """PrjPcb, PcbDoc ya da SchDoc listesinden Tasarim kurar."""
    yol = Path(yol)
    notlar = []
    if yol.suffix.lower() == ".prjpcb":
        s, p = proje_belgeleri(yol)
        sch = sch or s
        if pcb is None and p:
            # birden çok PcbDoc varsa en dolu olanı (dosya boyu) al; kartlar.toml'da açıkça seçilebilir
            mevcut = [x for x in p if x.exists()]
            pcb = max(mevcut, key=os.path.getsize) if mevcut else None
            if len(mevcut) > 1:
                notlar.append(f"projede {len(mevcut)} PcbDoc var, {pcb.name} seçildi "
                              "(kartlar.toml'da 'pcb' ile değiştirilebilir)")
        ad = ad or yol.stem
    elif yol.suffix.lower() == ".pcbdoc":
        pcb = yol
        ad = ad or yol.stem
    T = Tasarim(ad=ad or yol.stem, kaynak="altium", notlar=notlar)
    if pcb:
        pcb_oku(pcb, T)
    eksik = [str(f) for f in (sch or []) if not Path(f).exists()]
    if eksik:
        T.notlar.append("projede listelenen ama bulunamayan sayfalar: " + ", ".join(Path(e).name for e in eksik))
    sch_birlestir([f for f in (sch or []) if Path(f).exists()], T)
    return T
