"""JLCPCB üretilebilirlik denetimi (DRC / DFM).

Bakır geometrisi (iz, yay, pad, via, döküm, footprint bakırı) shapely ile kurulur ve JLCPCB'nin
yayımladığı yeteneklere göre denetlenir: kısa devre, açıklık, açık (bağlanmamış) net, kart kenarı
açıklığı, iz genişliği, via / delik / halka boyutları, delikler arası mesafe, serigrafi, kart boyutu.
Eşikler kural sayfasındaki [drc] bölümünden gelir (kaynak: jlcpcb.com/capabilities/pcb-capabilities).

Seviyeler: 'hata' = JLC'nin üretebildiği sınırın altında ya da elektriksel hata (kısa devre, açık net);
'uyari' = JLC tablosundaki önerilen değerin ya da tasarım kuralı değerinin altında; 'bilgi' = ek ücret vb.
"""
from __future__ import annotations

import math
from collections import defaultdict

from .denetimler import Bulgu, _kisalt
from .parcalar import gnd_mu

try:
    import shapely
    from shapely.geometry import LineString, MultiLineString, Point, Polygon, box
    from shapely.affinity import rotate
    from shapely.ops import nearest_points
    from shapely.strtree import STRtree
except ImportError:          # pragma: no cover
    shapely = None

KAYNAK = "JLCPCB yetenekleri (jlcpcb.com/capabilities/pcb-capabilities)"


class _Obj:
    __slots__ = ("i", "katman", "g", "net", "tur", "ad", "dugum", "delik")

    def __init__(self, i, katman, g, net, tur, ad, dugum, delik=0.0):
        self.i, self.katman, self.g, self.net, self.tur, self.ad, self.dugum, self.delik = \
            i, katman, g, net, tur, ad, dugum, delik


def _pad_geom(p, isaret, ic=False):
    if ic and p.ic_w > 0 and p.ic_h > 0:      # delikli pad'in iç katman boyu
        from copy import copy
        q = copy(p)
        q.w, q.h = p.ic_w, p.ic_h
        p = q
    if p.w <= 0 or p.h <= 0:
        return None
    if p.sekil == "yuvarlak" and abs(p.w - p.h) < 1e-3:
        return Point(p.x, p.y).buffer(p.w / 2, 16)
    if p.sekil == "yuvarlak":
        r = min(p.w, p.h) / 2
        L = max(p.w, p.h) / 2 - r
        g = (LineString([(-L, 0), (L, 0)]) if p.w >= p.h else LineString([(0, -L), (0, L)])).buffer(r, 12)
    else:
        g = box(-p.w / 2, -p.h / 2, p.w / 2, p.h / 2)
    if p.rot % 360:
        g = rotate(g, isaret * p.rot, origin=(0, 0))
    return shapely.affinity.translate(g, p.x, p.y)


def _iz_geom(i):
    pts = i.noktalar()
    w = max(i.w, 0.01) / 2
    if len(pts) < 2 or all(math.dist(pts[0], q) < 1e-6 for q in pts[1:]):
        return Point(pts[0]).buffer(w, 12)
    return LineString(pts).buffer(w, 8)


def _bolge_geom(b):
    try:
        g = Polygon(b.nokta, [h for h in b.delikler if len(h) >= 3])
        return g if g.is_valid else g.buffer(0)
    except Exception:
        return None


class Geometri:
    """Kartın bakır nesneleri, katman ağaçları ve bağlantı düğümleri."""

    def __init__(self, T):
        self.T = T
        isaret = 1 if T.y_yukari else -1
        self.sinyal = [k for k, t in T.katmanlar if t == "sinyal"] or ["Top", "Bottom"]
        self.duzlem = {b.katman: b.net for b in T.bolgeler if not b.dokum}
        ust, alt = self.sinyal[0], self.sinyal[-1]
        self.objeler = []
        dugum = 0

        def ekle(katman, g, net, tur, ad, d, delik=0.0):
            if g is not None and not g.is_empty:
                self.objeler.append(_Obj(len(self.objeler), katman, g, net, tur, ad, d, delik))

        for i in T.izler:
            ekle(i.katman, _iz_geom(i), i.net, "iz", f"iz {i.net or ''}", dugum)
            dugum += 1
        for i in T.ek_bakir:
            ekle(i.katman, _iz_geom(i), i.net, "fp", f"bakır {i.net or ''}", dugum)
            dugum += 1
        for b in T.bolgeler:
            if b.dokum:
                ekle(b.katman, _bolge_geom(b), b.net, "dokum", f"döküm {b.net or ''}", dugum)
                dugum += 1
        self.pad_dugum = {}
        for p in T.padler:
            g = _pad_geom(p, isaret)
            if p.delik > 0 and not p.kaplamali:
                tur = "npth"
            elif p.delik > 0:
                tur = "pth"
            else:
                tur = "pad"
            katmanlar = self.sinyal if p.yuz == "*" else [ust if p.yuz == "T" else alt]
            if g is None and p.delik > 0:          # bakırsız NPTH: yalnız delik
                g = Point(p.x, p.y).buffer(p.delik / 2, 16)
            gi = (_pad_geom(p, isaret, ic=True) or g) if p.yuz == "*" else g
            for k in katmanlar:
                ekle(k, g if k in (ust, alt) else gi, p.net, tur, f"{p.ref}.{p.pin}" if p.ref else f"pad {p.pin}",
                     dugum, p.delik)
            self.pad_dugum[id(p)] = dugum
            dugum += 1
        for v in T.vialar:
            g = Point(v.x, v.y).buffer(v.cap / 2, 16)
            for k in self.sinyal:
                ekle(k, g, v.net, "via", f"via {v.net or ''}", dugum, v.delik)
            dugum += 1
        self.dugum_sayisi = dugum
        self.katman_obj = defaultdict(list)
        for o in self.objeler:
            self.katman_obj[o.katman].append(o)
        self.agac = {k: STRtree([o.g for o in L]) for k, L in self.katman_obj.items()}
        if T.kenar:
            yuv = lambda v: round(v, 3)          # yay örneklerinin uçları birleşsin diye 1 µm'ye yuvarla
            self.kenar = MultiLineString([[(yuv(a), yuv(b)), (yuv(c), yuv(d))] for a, b, c, d in T.kenar])
            try:
                parca = list(shapely.polygonize(list(shapely.unary_union(self.kenar).geoms)).geoms)
                # dış hat en büyük çokgen; içindekiler kesik / delik
                parca.sort(key=lambda g: -g.area)
                self.kart = parca[0] if parca else None
                for g in parca[1:]:
                    if self.kart.contains(g):
                        self.kart = self.kart.difference(g)
            except Exception:
                self.kart = None
        else:
            self.kenar = self.kart = None

    def ic_halka(self, a, b, D, ck):
        """İç sinyal katmanında delikli pad'in halkası değiyor ama delik çevresi temiz mi?"""
        if a.katman in (self.sinyal[0], self.sinyal[-1]):
            return False
        gerek = D["aciklik_ck"] if ck else D["aciklik_2k"]
        for p, q in ((a, b), (b, a)):
            if p.tur == "pth" and p.delik > 0:
                c = p.g.centroid
                if q.g.distance(Point(c.x, c.y).buffer(p.delik / 2, 16)) >= gerek:
                    return True
        return False

    def ciftler(self, mesafe):
        """Aynı katmanda birbirine `mesafe`'den yakın nesne çiftleri (i < j)."""
        for k, L in self.katman_obj.items():
            agac = self.agac[k]
            for o in L:
                for j in agac.query(o.g, predicate="dwithin", distance=mesafe):
                    q = L[j]
                    if q.i > o.i:
                        yield o, q


def _yer(a, b):
    try:
        p1, p2 = nearest_points(a.g, b.g)
        return ((p1.x + p2.x) / 2, (p1.y + p2.y) / 2)
    except Exception:
        c = a.g.centroid
        return (c.x, c.y)


def _ck(T):
    return len([1 for _, t in T.katmanlar]) > 2


def _sinir(D, a, b, ck):
    """(üretim alt sınırı, JLC tablo değeri) — nesne türü çiftine göre."""
    genel = D["aciklik_ck"] if ck else D["aciklik_2k"]
    turler = {a.tur, b.tur}
    tablo = genel
    if turler <= {"pad", "pth"} and "pad" in turler:
        tablo = D["pad_pad"]
    if "via" in turler and turler & {"iz", "fp", "dokum"}:
        tablo = D["via_iz"]
    if "pth" in turler and turler & {"iz", "fp"}:
        tablo = D["pth_iz"]
    if "npth" in turler:
        tablo = max(tablo, D["npth_iz"])
    return genel, tablo


def denetle(T, C):
    if not T.pcb_var:
        return []
    if shapely is None:
        return [Bulgu("bilgi", "DRC", "DRC çalışmadı: shapely yüklü değil", "pip install shapely", KAYNAK)]
    D = C.K["drc"]
    ck = _ck(T)
    G = C.geo = Geometri(T)              # DFA / SI denetimleri aynı geometriyi kullanır
    out = []
    out += _kart(T, D, ck)
    if not T.izler and not any(b.dokum for b in T.bolgeler):
        out.append(Bulgu("bilgi", "DRC-YONLENDIRME", "Kart henüz yönlendirilmemiş",
                         "İz ve döküm yok: açıklık ve bağlantı denetimleri yönlendirmeden sonra anlam kazanır; "
                         "pad, delik, kenar ve serigrafi denetlendi.", KAYNAK))
    out += _aciklik(G, D, ck, C)
    out += _baglanti(G, T)
    out += _kenar(G, D)
    out += _iz(T, D, ck)
    out += _asili_iz(T, G, C)
    out += _delikler(T, D, ck)
    out += _yarim_delik_ve_altin_parmak(T, G)
    out += _serigrafi(T, G, D)
    return out


# --------------------------------------------------------------------------- kart
def _kart(T, D, ck):
    out = []
    n = len(T.katmanlar)
    if n > 2 and n % 2 == 1:
        out.append(Bulgu("hata", "DRC-KART", f"{n} bakır katman: JLCPCB tek sayıda katman üretmez",
                         "Katman sayısı 1, 2, 4, 6 … olmalı.", KAYNAK))
    if T.kenar:
        x0, y0, x1, y1 = T.kenar_kutusu()
        en, boy = x1 - x0, y1 - y0
        if min(en, boy) < D["kart_min_mm"]:
            out.append(Bulgu("hata", "DRC-KART", f"Kart çok küçük: {en:.1f} × {boy:.1f} mm",
                             f"JLCPCB en küçük {D['kart_min_mm']} × {D['kart_min_mm']} mm (FR4).", KAYNAK))
        enb = {1: (606, 510), 2: (670, 600), 4: (663, 593)}.get(n, (656, 586))
        if max(en, boy) > enb[0] or min(en, boy) > enb[1]:
            out.append(Bulgu("hata", "DRC-KART", f"Kart çok büyük: {en:.1f} × {boy:.1f} mm",
                             f"{n} katmanda JLCPCB en büyük {enb[0]} × {enb[1]} mm.", KAYNAK))
    else:
        out.append(Bulgu("uyari", "DRC-KART", "Kart dış hattı bulunamadı",
                         "Kenar açıklığı ve kart boyutu denetlenemedi.", KAYNAK))
    return out


# --------------------------------------------------------------------------- açıklık ve kısa devre
def _aciklik(G, D, ck, C):
    out = []
    kural = D.get("kural_aciklik", 0.0)
    enbuyuk = max(D["pth_iz"], D["via_iz"], D["pad_pad"], D["npth_iz"], kural, D["aciklik_2k"])
    kisa = {}
    ihlal = {}
    ic_halka = {}
    for a, b in G.ciftler(enbuyuk):
        if a.net == b.net and a.net is not None:
            continue
        if a.net is None and b.net is None:
            continue
        if a.dugum == b.dugum:
            continue                      # aynı pad / via'nın farklı katmanları
        d = a.g.distance(b.g)
        genel, tablo = _sinir(D, a, b, ck)
        anahtar = (a.katman,) + tuple(sorted([(a.net or "—", a.tur), (b.net or "—", b.tur)]))
        if d <= 1e-4 and G.ic_halka(a, b, D, ck):
            k = (a.katman,) + tuple(sorted([a.net or "—", b.net or "—"]))
            c = a.g.intersection(b.g).centroid
            ic_halka.setdefault(k, []).append((c.x, c.y, a.ad, b.ad))
            continue
        if d <= 1e-4:
            ic = a.g.intersection(b.g)
            c = ic.centroid if not ic.is_empty else a.g.centroid
            k = (a.katman,) + tuple(sorted([a.net or "—", b.net or "—"]))
            kisa.setdefault(k, []).append((c.x, c.y, a.ad, b.ad))
            continue
        esik = max(tablo, kural)
        if d < esik:
            eski = ihlal.get(anahtar)
            if eski is None or d < eski[0]:
                ihlal[anahtar] = (d, _yer(a, b), a.ad, b.ad, genel, tablo, (eski[6] if eski else 0) + 1)
            else:
                ihlal[anahtar] = eski[:6] + (eski[6] + 1,)
    for (kat, n1, n2), yerler in sorted(kisa.items()):
        guc = any(C.guc_mu(n) or gnd_mu(n) for n in (n1, n2))
        out.append(Bulgu("hata", "DRC-KISA", f"Kısa devre: {n1} – {n2} ({kat})",
                         f"{len(yerler)} noktada farklı netlerin bakırı değiyor. Örnek: {yerler[0][2]} / {yerler[0][3]}."
                         + (" Güç / GND netleri arasında." if guc else ""),
                         f"{KAYNAK}; §9 Kısa devre sıfır olmalı", [], n1,
                         [(x, y, kat) for x, y, _, _ in yerler[:10]], f"{len(yerler)} nokta"))
    for (kat, n1, n2), yerler in sorted(ic_halka.items()):
        out.append(Bulgu("uyari", "DRC-IC-HALKA", f"İç katmanda pad halkası bakıra değiyor: {n1} – {n2} ({kat})",
                         f"{yerler[0][2]} / {yerler[0][3]}: delikli pad'in {kat} katmanındaki halkası farklı netin "
                         "bakırına değiyor, delik çevresinde yeterli açıklık var. Altium kullanılmayan iç pad'i "
                         "kaldırdıysa sorun yok; kaldırmadıysa kısa devredir ('Remove Unused Pad Shapes' ile teyit edin).",
                         KAYNAK, [], n1, [(x, y, kat) for x, y, _, _ in yerler[:10]], f"{len(yerler)} nokta"))
    hata, uyari = [], []
    for (kat, (n1, t1), (n2, t2)), (d, yer, a1, a2, genel, tablo, adet) in ihlal.items():
        (hata if d < genel else uyari).append((d, kat, n1, t1, n2, t2, yer, a1, a2, genel, tablo, adet))
    for d, kat, n1, t1, n2, t2, yer, a1, a2, genel, tablo, adet in sorted(hata):
        out.append(Bulgu("hata", "DRC-ACIKLIK", f"Açıklık {d:.3f} mm: {n1} – {n2} ({kat})",
                         f"{a1} ile {a2} arası {d:.3f} mm; JLCPCB'nin üretebildiği en az {genel} mm"
                         f"{' (çok katmanlı)' if ck else ''}. {adet} yerde.", KAYNAK, [], n1,
                         [(yer[0], yer[1], kat)], f"{d:.3f} mm"))
    if uyari:
        uyari.sort()
        ozet = defaultdict(int)
        for x in uyari:
            ozet[f"{x[3]}–{x[5]}"] += 1
        out.append(Bulgu("uyari", "DRC-ACIKLIK", f"{len(uyari)} yerde açıklık önerilen değerin altında",
                         "Üretilebilir ama JLC tablosundaki ya da kuraldaki değerden dar "
                         f"(iz–iz {D['aciklik_ck' if ck else 'aciklik_2k']}, pad–pad {D['pad_pad']}, via–iz {D['via_iz']}, "
                         f"PTH–iz {D['pth_iz']}, kural {kural} mm). Türler: "
                         + ", ".join(f"{k} {v}" for k, v in sorted(ozet.items(), key=lambda x: -x[1])) + ". En darlar: "
                         + _kisalt((f"{x[2]}–{x[4]} {x[0]:.3f} mm ({x[1]})" for x in uyari), 12),
                         f"{KAYNAK}; §5 açıklık 0,15 mm", [], None,
                         [(x[6][0], x[6][1], x[1]) for x in uyari[:40]], f"{uyari[0][0]:.3f} mm"))
    return out


# --------------------------------------------------------------------------- bağlantı (açık net)
def _baglanti(G, T):
    if not T.izler and not any(b.dokum for b in T.bolgeler):
        return []
    ust = list(range(G.dugum_sayisi))

    def bul(a):
        while ust[a] != a:
            ust[a] = ust[ust[a]]
            a = ust[a]
        return a

    def birles(a, b):
        ra, rb = bul(a), bul(b)
        if ra != rb:
            ust[ra] = rb

    for a, b in G.ciftler(0.0):
        if a.net is not None and a.net == b.net and a.g.intersects(b.g):
            birles(a.dugum, b.dugum)
    # iç düzlemler: aynı netteki via ve delikli pad'ler düzlem üzerinden bağlı sayılır
    for kat, net in G.duzlem.items():
        if not net:
            continue
        dugumler = {o.dugum for o in G.objeler if o.net == net and o.tur in ("via", "pth")}
        dugumler = sorted(dugumler)
        for d in dugumler[1:]:
            birles(dugumler[0], d)
    out = []
    netler = defaultdict(list)
    for p in T.padler:
        if p.net and p.ref and id(p) in G.pad_dugum:
            netler[p.net].append(p)
    acik = []
    for net, pads in netler.items():
        if len(pads) < 2:
            continue
        adalar = defaultdict(list)
        for p in pads:
            adalar[bul(G.pad_dugum[id(p)])].append(p)
        if len(adalar) > 1:
            acik.append((net, sorted(adalar.values(), key=len, reverse=True)))
    for net, adalar in sorted(acik, key=lambda x: -len(x[1])):
        kopuk = [p for ada in adalar[1:] for p in ada]
        out.append(Bulgu("hata", "DRC-ACIK-NET", f"Bağlanmamış net: {net}",
                         f"{len(adalar)} ayrı parça, {len(adalar) - 1} bağlantı eksik. Ana gruptan kopuk pad'ler: "
                         + _kisalt((f"{p.ref}.{p.pin}" for p in kopuk), 15)
                         + ". Döküm yeniden dökülmediyse ya da GND via'sı eksikse de görünür.",
                         "§9 Açık net sıfır olmalı", sorted({p.ref for p in kopuk})[:30], net,
                         [(p.x, p.y, p.yuz) for p in kopuk[:12]], f"{len(adalar) - 1} eksik"))
    return out


# --------------------------------------------------------------------------- kenar
def _kenar(G, D):
    if G.kenar is None:
        return []
    out = []
    kotu = {}
    disari = {}
    for o in G.objeler:
        if o.tur == "npth":
            continue
        d = o.g.distance(G.kenar)
        disinda = G.kart is not None and not G.kart.buffer(1e-3).contains(o.g) and d > 0
        if d < D["kenar"] or disinda:
            k = (o.net or "—", o.tur, o.katman)
            c = nearest_points(o.g, G.kenar)[0]
            hedef = disari if disinda else kotu
            if k not in hedef or d < hedef[k][0]:
                hedef[k] = (d, (c.x, c.y), o.ad)
    if disari:
        L = sorted(disari.items(), key=lambda x: x[1][0])
        out.append(Bulgu("hata", "DRC-KENAR", f"{len(L)} bakır nesne kart dış hattını taşıyor",
                         _kisalt((f"{v[2]} ({k[2]})" for k, v in L), 15), KAYNAK, [], None,
                         [(v[1][0], v[1][1], k[2]) for k, v in L[:20]]))
    if kotu:
        L = sorted(kotu.items(), key=lambda x: x[1][0])
        out.append(Bulgu("hata", "DRC-KENAR", f"{len(L)} bakır nesne kart kenarına {D['kenar']} mm'den yakın",
                         f"JLCPCB frezeli kenarda bakır açıklığı en az {D['kenar']} mm (V-cut'ta 0,4 mm). En yakınlar: "
                         + _kisalt((f"{v[2]} ({k[2]}) {v[0]:.2f} mm" for k, v in L), 15), KAYNAK, [], None,
                         [(v[1][0], v[1][1], k[2]) for k, v in L[:20]], f"{L[0][1][0]:.2f} mm"))
    return out


# --------------------------------------------------------------------------- iz genişliği
def _iz(T, D, ck):
    alt = D["iz_min_ck"] if ck else D["iz_min_2k"]
    dar = [i for i in T.izler + T.ek_bakir if 0 < i.w < alt - 1e-4]
    if not dar:
        return []
    netler = sorted({i.net or "—" for i in dar})
    return [Bulgu("hata", "DRC-IZ", f"{len(dar)} iz JLCPCB'nin en ince izinden ({alt} mm) dar",
                  f"En dar {min(i.w for i in dar):.3f} mm. Netler: {_kisalt(netler, 15)}.", KAYNAK, [], None,
                  [((i.x1 + i.x2) / 2, (i.y1 + i.y2) / 2, i.katman) for i in dar[:20]], f"{min(i.w for i in dar):.3f} mm")]


def _asili_iz(T, G, C):
    """Tek ucu boşta kalan (pad, via veya döküme değmeyen) asılı iz / anten ucu tespiti (JLCDFM)."""
    if not T.izler:
        return []
    uc_say = defaultdict(int)
    uc_iz = {}
    for i in T.izler:
        if i.uzunluk < 0.05 or i.net in C.rf_netleri:
            continue
        for x, y in ((i.x1, i.y1), (i.x2, i.y2)):
            k = (i.katman, round(x, 2), round(y, 2))
            uc_say[k] += 1
            uc_iz[k] = (x, y, i)
    asili = []
    for k, adet in uc_say.items():
        if adet != 1:
            continue
        kat, _, _ = k
        x, y, iz = uc_iz[k]
        agac = G.agac.get(kat)
        if agac is None:
            continue
        L = G.katman_obj[kat]
        pt = Point(x, y).buffer(max(iz.w / 2.0, 0.05))
        iz_g = None
        bagli = False
        for idx in agac.query(pt, predicate="intersects"):
            o = L[idx]
            if o.tur in ("pad", "pth", "via", "dokum", "fp"):
                if o.net == iz.net or iz.net is None:
                    bagli = True
                    break
            elif o.tur == "iz" and o.net == iz.net:
                # T-kavşağı: başka bir izin ortasına değiyor mu?
                if iz_g is None:
                    iz_g = _iz_geom(iz)
                if not o.g.equals(iz_g):
                    bagli = True
                    break
        if not bagli:
            asili.append((x, y, kat, iz.net or "—"))
    if not asili:
        return []
    return [Bulgu("uyari", "DRC-ASILI-IZ", f"{len(asili)} asılı iz ucu (dangling trace / stub)",
                  "Tek ucu pad, via veya başka bir ize bağlanmayan bakır çıkıntılar anten gibi EMI yayar ve "
                  "fabrikada soyulabilir: " + _kisalt((f"{n} ({k})" for _, _, k, n in asili), 12) + ".",
                  KAYNAK, [], asili[0][3] if asili[0][3] != "—" else None,
                  [(x, y, k) for x, y, k, _ in asili[:15]], f"{len(asili)} uç")]


def _yarim_delik_ve_altin_parmak(T, G):
    """Yarım delik (castellated holes) ve kenar altın parmak (gold fingers) JLCDFM kontrolleri."""
    if G.kenar is None:
        return []
    out = []
    # Yarım delikler: kenarı kesen kaplamalı delikler
    yarim = [p for p in T.padler if p.delik > 0 and p.kaplamali and G.kenar.distance(Point(p.x, p.y)) <= p.delik / 2.0 + 0.05]
    if yarim:
        sorun = []
        kucuk = [p for p in yarim if p.delik < 0.5 - 1e-4]
        if kucuk:
            sorun.append(f"{len(kucuk)} yarım delik Ø0,5 mm'den küçük")
        if len(yarim) >= 2:
            min_ar = min(math.hypot(a.x - b.x, a.y - b.y) - (a.delik + b.delik) / 2.0
                         for i, a in enumerate(yarim) for b in yarim[i + 1:])
            if min_ar < 0.5 - 1e-4:
                sorun.append(f"en dar yarım delik aralığı {min_ar:.2f} mm < 0,50 mm")
        out.append(Bulgu("uyari" if sorun else "bilgi", "DRC-YARIM-DELIK",
                         f"{len(yarim)} yarım delik (castellated hole) tespit edildi",
                         ("; ".join(sorun) + ". " if sorun else "") +
                         "JLCPCB yarım deliklerde çap ≥ 0,5 mm, aralık ≥ 0,5 mm ister ve özel kenar kaplama ücreti uygular.",
                         KAYNAK, sorted({p.ref for p in yarim if p.ref}), None,
                         [(p.x, p.y, "*") for p in yarim[:12]], f"{len(yarim)} adet"))
    # Altın parmak: kart kenarına <= 1,5 mm uzaklıkta uzun SMD pad dizisi (>= 4 adet)
    parmak = [p for p in T.padler if p.delik <= 0 and min(p.w, p.h) > 0 and max(p.w, p.h) / min(p.w, p.h) >= 2.2
              and max(p.w, p.h) >= 2.0 and G.kenar.distance(Point(p.x, p.y)) - max(p.w, p.h) / 2.0 <= 1.5]
    if len(parmak) >= 4:
        out.append(Bulgu("bilgi", "DRC-ALTIN-PARMAK", f"{len(parmak)} kenar konnektör pad'i (altın parmak / gold finger)",
                         "Kenar altın parmaklarında sert altın / ENIG yüzey, 30°/45° kenar pahı (chamfer) gerekir; "
                         "parmakların çevresinde maske ve serigrafi olmamalıdır.",
                         KAYNAK, sorted({p.ref for p in parmak if p.ref}), None,
                         [(p.x, p.y, p.yuz) for p in parmak[:12]], f"{len(parmak)} pad"))
    return out


# --------------------------------------------------------------------------- delikler
def _delikler(T, D, ck):
    out = []
    via_sorun, via_ucret = defaultdict(list), defaultdict(list)
    for v in T.vialar:
        sorun = []
        halka = (v.cap - v.delik) / 2
        if v.delik + 1e-4 < D["via_delik_min"]:
            sorun.append(f"delik {v.delik:.2f} < {D['via_delik_min']}")
        if v.cap + 1e-4 < D["via_cap_min"]:
            sorun.append(f"çap {v.cap:.2f} < {D['via_cap_min']}")
        if halka + 1e-4 < D["via_halka_min"]:
            sorun.append(f"halka {halka:.3f} < {D['via_halka_min']}")
        k = (round(v.cap, 3), round(v.delik, 3))
        if sorun:
            via_sorun[k + (", ".join(sorun),)].append(v)
        elif v.delik + 1e-4 < D["via_delik_tercih"] or (v.delik <= 0.25 + 1e-4 and v.cap < 0.45 - 1e-4):
            via_ucret[k].append(v)
    for (cap, delik, neden), L in via_sorun.items():
        out.append(Bulgu("hata", "DRC-VIA", f"{len(L)} via üretilemez: {cap}/{delik} mm",
                         f"{neden} mm (JLCPCB via en az {D['via_delik_min']}/{D['via_cap_min']} mm, halka {D['via_halka_min']} mm).",
                         KAYNAK, [], None, [(v.x, v.y, "via") for v in L[:20]], f"{cap}/{delik} mm"))
    for (cap, delik), L in via_ucret.items():
        out.append(Bulgu("bilgi", "DRC-VIA-UCRET", f"{len(L)} via ek ücretli boyutta: {cap}/{delik} mm",
                         "JLCPCB: 0,15 mm delik her çapta, 0,2–0,25 mm delik 0,45 mm'den küçük çapta ek ücret; "
                         f"tercih edilen en küçük delik {D['via_delik_tercih']} mm.", KAYNAK, [], None,
                         [(v.x, v.y, "via") for v in L[:10]], f"{cap}/{delik} mm"))
    pth_hata, pth_uyari, npth = [], [], []
    halka_min = D["pth_halka_min_ck"] if ck else D["pth_halka_min_2k"]
    halka_oneri = D["pth_halka_oneri_ck"] if ck else D["pth_halka_oneri_2k"]
    for p in T.padler:
        if p.delik <= 0:
            continue
        ad = f"{p.ref}.{p.pin}" if p.ref else f"pad {p.pin}"
        boy = min(p.w, p.h)
        if not p.kaplamali or boy <= p.delik + 1e-4:
            if p.delik + 1e-4 < D["npth_delik_min"]:
                npth.append((p, ad))
            continue
        halka = (boy - p.delik) / 2
        via_gibi = p.delik <= 0.3 + 1e-4 and boy <= 0.6 + 1e-4      # pad içi via / termal via
        if via_gibi:
            if p.delik + 1e-4 < D["via_delik_min"] or halka + 1e-4 < D["via_halka_min"]:
                pth_hata.append((p, ad, f"pad içi via {boy:.2f}/{p.delik:.2f} mm, halka {halka:.3f} mm"))
            continue
        if p.delik + 1e-4 < D["pth_delik_min"]:
            pth_hata.append((p, ad, f"delik {p.delik:.2f} < {D['pth_delik_min']} mm"))
        elif halka + 1e-4 < halka_min:
            pth_hata.append((p, ad, f"halka {halka:.3f} < {halka_min} mm"))
        elif halka + 1e-4 < halka_oneri:
            pth_uyari.append((p, ad, f"halka {halka:.3f} mm"))
        if p.delik > D["pth_delik_max"]:
            out.append(Bulgu("bilgi", "DRC-DELIK", f"{ad}: {p.delik:.2f} mm delik frezeyle açılır",
                             f"JLCPCB {D['pth_delik_max']} mm üstü delikleri CNC frezeyle açar.", KAYNAK,
                             [p.ref] if p.ref else [], p.net, [(p.x, p.y, "*")]))
    if pth_hata:
        out.append(Bulgu("hata", "DRC-HALKA", f"{len(pth_hata)} delikli pad üretim sınırının altında",
                         _kisalt((f"{ad}: {n}" for _, ad, n in pth_hata), 15)
                         + f". JLCPCB PTH halkası en az {halka_min} mm{' (çok katman)' if ck else ' (2 katman)'}.",
                         KAYNAK, sorted({p.ref for p, _, _ in pth_hata if p.ref}), None,
                         [(p.x, p.y, "*") for p, _, _ in pth_hata[:20]]))
    if pth_uyari:
        out.append(Bulgu("uyari", "DRC-HALKA", f"{len(pth_uyari)} delikli pad'de halka önerilenden dar",
                         _kisalt((f"{ad}: {n}" for _, ad, n in pth_uyari), 15) + f". Önerilen {halka_oneri} mm ve üstü.",
                         KAYNAK, sorted({p.ref for p, _, _ in pth_uyari if p.ref}), None,
                         [(p.x, p.y, "*") for p, _, _ in pth_uyari[:20]]))
    if npth:
        out.append(Bulgu("hata", "DRC-NPTH", f"{len(npth)} kaplamasız delik {D['npth_delik_min']} mm'den küçük",
                         _kisalt((f"{ad} Ø{p.delik:.2f}" for p, ad in npth), 15), KAYNAK,
                         sorted({p.ref for p, _ in npth if p.ref}), None, [(p.x, p.y, "*") for p, _ in npth[:20]]))
    # delikler arası
    via_gibi = lambda p: p.delik <= 0.3 + 1e-4 and min(p.w, p.h) <= 0.6 + 1e-4     # pad içi / termal via
    delik = [(v.x, v.y, v.delik / 2, "via", f"via {v.net or ''}", None) for v in T.vialar] + \
            [(p.x, p.y, p.delik / 2, "via" if via_gibi(p) else ("npth" if not p.kaplamali else "pad"),
              f"{p.ref}.{p.pin}" if p.ref else "pad", (p.ref, p.pin)) for p in T.padler if p.delik > 0]
    if delik:
        noktalar = [Point(x, y) for x, y, *_ in delik]
        agac = STRtree(noktalar)
        enbuyuk_r = max(r for _, _, r, *_ in delik)
        yakin_h, yakin_u = [], []
        for i, (x, y, r, t, ad, pid) in enumerate(delik):
            for j in agac.query(noktalar[i], predicate="dwithin", distance=r + enbuyuk_r + D["pad_delik_arasi"]):
                if j <= i:
                    continue
                x2, y2, r2, t2, ad2, pid2 = delik[j]
                mrk = math.hypot(x - x2, y - y2)
                if t == t2 == "npth":
                    continue                   # kaplamasız delik çiftleri (panel kesme delikleri / mouse bite)
                if mrk < 1e-3 or (pid is not None and pid == pid2 and pid[0]):
                    continue                   # üst üste delik ya da aynı pad'in delikleri (oval delik / slot)
                d = mrk - r - r2
                if d < D["via_delik_arasi"] - 1e-4:
                    yakin_h.append((d, ad, ad2, x, y, x2, y2))
                elif {"pad", "npth"} & {t, t2} and d < D["pad_delik_arasi"] - 1e-4:
                    yakin_u.append((d, ad, ad2, x, y, x2, y2))
        for L, sev, sinir in ((sorted(yakin_h), "hata", D["via_delik_arasi"]), (sorted(yakin_u), "uyari", D["pad_delik_arasi"])):
            if L:
                out.append(Bulgu(sev, "DRC-DELIK-ARASI", f"{len(L)} delik çifti birbirine {sinir} mm'den yakın",
                                 "Delik kenarları arası: " + _kisalt((f"{a}–{b} {d:.2f} mm" for d, a, b, *_ in L), 12)
                                 + f". JLCPCB: via delikleri arası {D['via_delik_arasi']} mm, pad delikleri arası {D['pad_delik_arasi']} mm.",
                                 KAYNAK, [], None, [((x + x2) / 2, (y + y2) / 2, "*") for _, _, _, x, y, x2, y2 in L[:20]],
                                 f"{L[0][0]:.2f} mm"))
    return out


# --------------------------------------------------------------------------- serigrafi
def _yazi_kutusu(y, y_yukari):
    w = max(len(y.metin), 1) * y.yukseklik * 0.8
    h = y.yukseklik
    if y_yukari:              # Altium: konum sol-alt köşe, saat yönü tersine dönüş, alt yüzde ayna
        x0 = -w if y.ayna else 0
        g = box(x0, 0, x0 + w, h)
        g = rotate(g, -y.rot if y.ayna else y.rot, origin=(0, 0))
    else:                     # KiCad: konum yazının ortası, y aşağı
        g = box(-w / 2, -h / 2, w / 2, h / 2)
        g = rotate(g, -y.rot, origin=(0, 0))
    return shapely.affinity.translate(g, y.x, y.y)


def _serigrafi(T, G, D):
    out = []
    yazilar = [y for y in T.yazilar if y.metin.strip()]
    kucuk = [y for y in yazilar if y.yukseklik + 1e-4 < D["serigrafi_yazi_min"]]
    if kucuk:
        boy = sorted({round(y.yukseklik, 2) for y in kucuk})
        out.append(Bulgu("bilgi", "DRC-SERIGRAFI-YAZI", f"{len(kucuk)} yazı {D['serigrafi_yazi_min']} mm'den kısa",
                         f"Yükseklikler: {', '.join(f'{b} mm' for b in boy)}. JLCPCB en az 1,0 mm (40 mil) yazıyı garanti eder; "
                         "kural sayfası küçük yazıyı (0,8 mm) bilinçli tercih ediyor, okunaklılık riski kabul edilmiş sayılır.",
                         f"{KAYNAK}; §6 Yazı küçük", [], None,
                         [(y.x, y.y, y.yuz) for y in kucuk[:6]], f"{min(boy)} mm"))
    ince = [y for y in yazilar if 0 < y.kalinlik + 1e-4 < D["serigrafi_cizgi_min"]]
    if ince:
        out.append(Bulgu("uyari", "DRC-SERIGRAFI-YAZI", f"{len(ince)} yazının çizgisi {D['serigrafi_cizgi_min']} mm'den ince",
                         _kisalt((f"{y.metin} {y.kalinlik:.2f} mm" for y in ince), 20)
                         + f". JLCPCB serigrafi çizgisi en az {D['serigrafi_cizgi_min']} mm; incesi kopuk basılabilir.",
                         KAYNAK, [], None, [(y.x, y.y, y.yuz) for y in ince[:20]]))
    cizgi = [(yz, i) for yz, i in T.serigrafi if 0 < i.w + 1e-4 < D["serigrafi_cizgi_min"]]
    if cizgi:
        kalin = sorted({round(i.w, 3) for _, i in cizgi})
        out.append(Bulgu("uyari", "DRC-SERIGRAFI-CIZGI", f"{len(cizgi)} serigrafi çizgisi {D['serigrafi_cizgi_min']} mm'den ince",
                         f"Kalınlıklar: {', '.join(f'{k} mm' for k in kalin[:8])}. Çoğu footprint çerçevesidir; JLCPCB'de soluk ya da kopuk çıkabilir.",
                         KAYNAK, [], None, [((i.x1 + i.x2) / 2, (i.y1 + i.y2) / 2, yz) for yz, i in cizgi[:12]],
                         f"{kalin[0]} mm"))
    # serigrafi pad'e binmesin / pad'e yakın olmasın (JLC pad üstündeki serigrafiyi kırpar)
    pads = {"T": [], "B": []}
    isaret = 1 if T.y_yukari else -1
    for p in T.padler:
        g = _pad_geom(p, isaret)
        if g is None:
            continue
        for yz in (("T", "B") if p.yuz == "*" else (p.yuz,)):
            pads[yz].append((p, g))
    agac = {yz: STRtree([g for _, g in L]) for yz, L in pads.items() if L}
    sinir = D["serigrafi_pad"]
    cakisan_cizgi = defaultdict(lambda: [9.0, None, 0])
    cakisan_yazi = []
    for yz, i in T.serigrafi:
        if yz not in agac:
            continue
        g = _iz_geom(i)
        for j in agac[yz].query(g, predicate="dwithin", distance=sinir):
            p, pg = pads[yz][j]
            d = g.distance(pg)
            k = p.ref or "—"
            e = cakisan_cizgi[k]
            if d < e[0]:
                c = nearest_points(g, pg)[0]
                e[0], e[1] = d, (c.x, c.y, yz)
            e[2] += 1
    for y in yazilar:
        if y.yuz not in agac:
            continue
        g = _yazi_kutusu(y, T.y_yukari).buffer(-y.yukseklik * 0.1)
        if g.is_empty:
            continue
        for j in agac[y.yuz].query(g, predicate="intersects"):
            p, pg = pads[y.yuz][j]
            if g.intersection(pg).area > 0.01:
                cakisan_yazi.append((y, p))
                break
    if cakisan_cizgi:
        L = sorted(cakisan_cizgi.items(), key=lambda x: x[1][0])
        out.append(Bulgu("uyari", "DRC-SERIGRAFI-PAD", f"{len(L)} parçada serigrafi çizgisi pad'e {sinir} mm'den yakın",
                         _kisalt((f"{k} {v[0]:.2f} mm" for k, v in L), 25)
                         + ". JLCPCB pad üstündeki serigrafiyi kırpar; çerçeve kopuk görünür.",
                         f"{KAYNAK}; §6 Numaralar pede binmez", [k for k, _ in L][:40], None,
                         [v[1] for _, v in L[:25]], f"{L[0][1][0]:.2f} mm"))
    if cakisan_yazi:
        out.append(Bulgu("uyari", "DRC-SERIGRAFI-PAD", f"{len(cakisan_yazi)} yazı pad'in üstüne biniyor (yaklaşık)",
                         _kisalt((f"{y.metin} → {p.ref}.{p.pin}" for y, p in cakisan_yazi), 20)
                         + ". Yazı kutusu karakter sayısından tahmin edildi; Altium'da teyit edin.",
                         "§6 Numaralar pede, başka yazıya ya da çerçeveye binmez", [], None,
                         [(y.x, y.y, y.yuz) for y, _ in cakisan_yazi[:25]]))
    return out
