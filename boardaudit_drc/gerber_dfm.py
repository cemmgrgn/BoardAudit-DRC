"""Gerber setinden üretilebilirlik (DFM) denetimi: PCB dosyası olmadan, yalnız üretime gidecek veriden.

Fab sitelerinin (JLCDFM, PCBWay / NextPCB HQ DFM, FreeDFM, Eurocircuits PCB Checker) yaptığı gibi
her katman shapely geometrisine çevrilir ve şunlara bakılır:

- bakır: en dar özellik (iz, şerit), aynı katmandaki bakır parçaları arası açıklık, dar boşluk / asit tuzağı,
  bakır–kart kenarı, kartın dışındaki bakır, bağlantısız bakır adası, katman bakır yoğunluğu ve dengesi
- delik: halka (dış katmanlar), bakırsız kaplamalı delik, kaplamasız delik–bakır, delik–kenar, delik arası,
  üst üste delik, en küçük / en büyük delik, takım sayısı
- maske: maske köprüsü (açıklıklar arası set), maskesi olmayan pad, pad'e binen maske
- serigrafi: çizgi kalınlığı, maske açıklığına (pad'e) binen ve kart dışına taşan serigrafi
- pasta: pad dışındaki pasta, pad alanına oranı

Gerber'da net bilgisi olmadığı için "aynı katmanda birbirine değmeyen iki bakır parçası" farklı sayılır;
bu, üretim açısından doğru olan bakıştır (fabrika da böyle bakar).
"""
from __future__ import annotations

import math
from collections import defaultdict

from .denetimler import Bulgu

KAYNAK = "JLCPCB DFM (Gerber)"


# =========================================================================== geometri
def _flas_geom(ap, x, y):
    from shapely import affinity
    from shapely.geometry import LineString, Point, Polygon, box
    from .gerber import _makro_noktalari
    if ap is None:
        return None
    g = None
    if ap.tip == "C" and ap.p:
        g = Point(x, y).buffer(max(ap.p[0], 1e-4) / 2, quad_segs=8)
    elif ap.tip == "R" and len(ap.p) >= 2:
        g = box(x - ap.p[0] / 2, y - ap.p[1] / 2, x + ap.p[0] / 2, y + ap.p[1] / 2)
    elif ap.tip == "O" and len(ap.p) >= 2:
        w, h = ap.p[0], ap.p[1]
        r = min(w, h) / 2
        if w >= h:
            g = LineString([(x - w / 2 + r, y), (x + w / 2 - r, y)]).buffer(r, quad_segs=8)
        else:
            g = LineString([(x, y - h / 2 + r), (x, y + h / 2 - r)]).buffer(r, quad_segs=8)
        if g.is_empty:
            g = Point(x, y).buffer(r, quad_segs=8)
    elif ap.tip == "P" and ap.p:
        n = int(ap.p[1]) if len(ap.p) > 1 else 6
        rot = math.radians(ap.p[2]) if len(ap.p) > 2 else 0
        g = Polygon([(x + ap.p[0] / 2 * math.cos(rot + 2 * math.pi * i / n),
                      y + ap.p[0] / 2 * math.sin(rot + 2 * math.pi * i / n)) for i in range(n)])
    elif ap.tip == "M" and ap.macro:
        g = None
        for kod, prm in ap.macro:
            pts = _makro_noktalari(kod, prm)
            if len(pts) < 3:
                continue
            q = Polygon(pts).buffer(0)
            if kod != 7 and prm and prm[0] == 0:
                g = g.difference(q) if g is not None else None
            else:
                g = q if g is None else g.union(q)
        if g is not None:
            g = affinity.translate(g, x, y)
    if g is not None and ap.tip in ("C", "R", "O") and len(ap.p) > (1 if ap.tip == "C" else 2):
        hr = ap.p[-1] / 2
        if hr > 0:
            g = g.difference(Point(x, y).buffer(hr, quad_segs=8))
    return g


def _cizgi_geom(ap, pts):
    from shapely.geometry import LineString, Polygon
    from .gerber import _ap_yaricap, _zarf
    if len(pts) == 1 or all(p == pts[0] for p in pts):
        return _flas_geom(ap, *pts[0]) if ap is not None else None
    if ap is not None and ap.tip == "R" and len(ap.p) >= 2:
        w, h = ap.p[0] / 2, ap.p[1] / 2
        parca = []
        for (ax, ay), (bx, by) in zip(pts, pts[1:]):
            k = [(ax - w, ay - h), (ax + w, ay - h), (ax + w, ay + h), (ax - w, ay + h),
                 (bx - w, by - h), (bx + w, by - h), (bx + w, by + h), (bx - w, by + h)]
            parca.append(Polygon(_zarf(k)))
        import shapely
        return shapely.union_all(parca)
    r = (ap.p[0] / 2 if ap is not None and ap.tip == "C" and ap.p else _ap_yaricap(ap) if ap else 0.05)
    return LineString(pts).buffer(max(r, 1e-4), quad_segs=6)


def _dishat_cizgisi(pts, sinir):
    """Altium dış hattı bakır / serigrafi / maske katmanlarına da çizebiliyor: bütün noktaları dış hat
    üstünde olan çizgi kartın parçası değildir."""
    from shapely.geometry import Point
    return sinir is not None and all(sinir.distance(Point(p)) < 0.02 for p in pts)


def katman_geom(g, ayir=False, sinir=None, negatif_yoksay=False):
    """GerberDosya -> shapely geometrisi (karanlık birleşik, LPC çıkarılmış).
    ayir=True: ayrıca (flaşlar, çizgiler) [(geom, ap)] listeleri döner (pad / iz ayrımı için).
    sinir: dış hat sınırı (LineString); üstüne çizilmiş çizgiler atlanır."""
    import shapely
    from shapely.geometry import Polygon
    toplam = None
    bekleyen, silinecek = [], []
    flaslar, cizgiler = [], []

    def birlestir():
        nonlocal toplam, bekleyen
        if bekleyen:
            u = shapely.union_all(bekleyen)
            toplam = u if toplam is None else toplam.union(u)
            bekleyen = []

    def sil():
        nonlocal toplam, silinecek
        if silinecek and toplam is not None:
            toplam = toplam.difference(shapely.union_all(silinecek))
        silinecek = []

    for pol, tur, v in g.nesne:
        if tur == "cizgi" and _dishat_cizgisi(v[1], sinir):
            continue
        if tur == "flas":
            q = _flas_geom(v[0], *v[1])
            if q is not None and ayir and pol == "D":
                flaslar.append((q, v[0], v[1]))
        elif tur == "cizgi":
            q = _cizgi_geom(v[0], v[1])
            if q is not None and ayir and pol == "D":
                cizgiler.append((q, v[0]))
        else:
            parca = []
            for c in v:
                if len(c) >= 3:
                    try:
                        parca.append(Polygon(c).buffer(0))
                    except Exception:
                        pass
            q = shapely.union_all(parca) if parca else None
        if q is None or q.is_empty:
            continue
        if pol == "D":
            sil()
            bekleyen.append(q)
        else:
            birlestir()
            silinecek.append(q)
    sil()
    birlestir()
    if toplam is None:
        from shapely.geometry import GeometryCollection
        toplam = GeometryCollection()
    if g.negatif and not negatif_yoksay:
        toplam = None    # negatif (IPNEG) katman: tersini kart sınırıyla alacak olan çağıran
    return (toplam, flaslar, cizgiler) if ayir else toplam


def _parcalar(geom):
    if geom is None or geom.is_empty:
        return []
    return [p for p in getattr(geom, "geoms", [geom]) if p.geom_type == "Polygon" and not p.is_empty]


def _merkezler(geom, n=12, min_alan=0.0):
    out = []
    for p in sorted(_parcalar(geom), key=lambda q: -q.area):
        if p.area <= min_alan:
            continue
        c = p.representative_point()
        out.append((round(c.x, 3), round(c.y, 3)))
        if len(out) >= n:
            break
    return out


# =========================================================================== denetim
def denetle(gs, K, katman_sayisi=None):
    try:
        from shapely.geometry import Point, Polygon
        from shapely.strtree import STRtree
    except ImportError:
        return [Bulgu("bilgi", "DFM-YOK", "Gerber DFM çalışmadı", "shapely kurulu değil (pip install shapely).", KAYNAK)]
    D = dict(K.get("drc", {}))
    D.update(K.get("dfm", {}))
    n_bakir = katman_sayisi or len(gs.bakir) or 2
    ck = n_bakir > 2
    sec = lambda a, b: D.get(b if ck else a, D.get(a, 0))
    iz_min = sec("iz_min_2k", "iz_min_ck") or 0.10
    acik_min = sec("aciklik_2k", "aciklik_ck") or 0.10
    out = []
    kart = Polygon(gs.dishat_poly).buffer(0) if gs.dishat_poly else None
    if kart is not None:
        for k_ in gs.kesikler:
            kart = kart.difference(Polygon(k_))
    kart_alan = kart.area if kart is not None else None
    dis_sinir = Polygon(gs.dishat_poly).exterior if gs.dishat_poly else None
    yuz_katman = lambda tur, yuz: next((k for k in gs.katmanlar if k.tur == tur and k.yuz == yuz and k.gerber), None)

    delikler = [h for k in gs.katmanlar if k.tur == "delik" and k.delik for h in k.delik.delik]
    slotlar = [s for k in gs.katmanlar if k.tur == "delik" and k.delik for s in k.delik.slot]

    # ------------------------------------------------------------ bakır katmanları
    geo = {}
    pad_flaslari = {}
    for k in gs.bakir:
        if not k.gerber:
            continue
        try:
            gm, fl, _ = katman_geom(k.gerber, ayir=True, sinir=dis_sinir)
        except Exception as e:
            out.append(Bulgu("bilgi", "DFM-OKUMA", f"{k.dosya}: geometri kurulamadı", str(e), KAYNAK))
            continue
        if gm is None:                 # negatif katman (iç düzlem): kart eksi çizim
            ham = katman_geom(k.gerber, sinir=dis_sinir, negatif_yoksay=True)
            gm = kart.difference(ham) if kart is not None and ham is not None else None
            if gm is None:
                continue
        geo[k.dosya] = gm
        pad_flaslari[k.dosya] = fl
    from .gerber import katman_adi

    for k in gs.bakir:
        gm = geo.get(k.dosya)
        if gm is None or gm.is_empty:
            continue
        ad = katman_adi(k)
        dis = k.yuz in ("ust", "alt")
        # en dar bakır: açma (önce içe, sonra dışa, köşe korumalı) sonrası kalan fark
        try:
            r = iz_min / 2 * 0.98
            acilmis = gm.buffer(-r, join_style="mitre", mitre_limit=10).buffer(r, join_style="mitre", mitre_limit=10)
            dar = gm.difference(acilmis.buffer(0.002))
            dar = [p for p in _parcalar(dar) if p.area > (iz_min * 0.5) ** 2 and p.length > 3 * iz_min]
            if dar:
                out.append(Bulgu("hata", "DFM-BAKIR-DAR", f"{ad}: {len(dar)} yerde bakır {iz_min:.2f} mm'den ince",
                                 f"JLCPCB {iz_min:.2f} mm'den ince bakırı (iz, şerit, döküm uzantısı) üretemez ya da "
                                 "kopabilir. Döküm köşelerinde kalan ince şeritler de sayılır (sliver).", KAYNAK,
                                 konum=[(*c, k.yuz or "ic") for c in _merkezler(dar_geom(dar))], olcum=f"< {iz_min:.2f} mm"))
        except Exception:
            pass
        # dar boşluk: kapama (önce dışa, sonra içe) sonrası dolan yer = açıklığı az olan boşluk / asit tuzağı
        try:
            r = acik_min / 2 * 0.98
            kapali = gm.buffer(r, join_style="mitre", mitre_limit=10).buffer(-r, join_style="mitre", mitre_limit=10)
            bosluk = kapali.difference(gm.buffer(0.002))
            if kart is not None:
                bosluk = bosluk.intersection(kart)
            bosluk = [p for p in _parcalar(bosluk) if p.area > (acik_min * 0.4) ** 2]
            # iki ayrı bakır parçası arasındaki dar boşluk = açıklık; tek parçanın kendi çentiği = asit tuzağı
            parcalar = _parcalar(gm)
            agac_p = STRtree(parcalar) if parcalar else None
            ayri, centik = [], []
            for p in bosluk:
                komsu = len(agac_p.query(p, predicate="dwithin", distance=0.005)) if agac_p is not None else 0
                (ayri if komsu >= 2 else centik).append(p)
            if ayri:
                out.append(Bulgu("hata", "DFM-BAKIR-ACIKLIK", f"{ad}: {len(ayri)} yerde iki bakır arası {acik_min:.2f} mm'den az",
                                 "Aynı katmanda birbirine değmeyen iki bakır parçası bu kadar yakın: aşındırmada köprü (kısa "
                                 "devre) kalır. PCB'nin DRC'si aynı netteki parçaları atlar; fabrika atlamaz.", KAYNAK,
                                 konum=[(*c, k.yuz or "ic") for c in _merkezler(dar_geom(ayri))], olcum=f"< {acik_min:.2f} mm"))
            if centik:
                out.append(Bulgu("uyari", "DFM-ASIT-TUZAGI", f"{ad}: {len(centik)} dar açılı çentik (asit tuzağı)",
                                 "Bakırın kendi içinde dar açılı köşe ya da çentik (iz döküme / pad'e keskin açıyla girmiş): "
                                 "aşındırma sıvısı burada kalır, bakırı fazla yer. İzi 45° ya da dik bağlayın.", KAYNAK,
                                 konum=[(*c, k.yuz or "ic") for c in _merkezler(dar_geom(centik))], olcum=f"< {acik_min:.2f} mm"))
        except Exception:
            pass
        # kart kenarı ve kart dışı
        if kart is not None:
            kenar = D.get("kenar", 0.2)
            disari = gm.difference(kart.buffer(0.01))
            disari = [p for p in _parcalar(disari) if p.area > 0.01]
            if disari:
                out.append(Bulgu("hata", "DFM-KART-DISI", f"{ad}: bakır kart dış hattının dışında",
                                 f"{len(disari)} parça; frezede kesilir ya da kenarda çıplak bakır kalır.", KAYNAK,
                                 konum=[(*c, k.yuz or "ic") for c in _merkezler(dar_geom(disari))]))
            if kenar:
                serit = kart.difference(kart.buffer(-kenar))
                yakin = [p for p in _parcalar(gm.intersection(serit)) if p.area > 0.002]
                if yakin:
                    out.append(Bulgu("uyari", "DFM-KENAR", f"{ad}: bakır kart kenarına {kenar:.2f} mm'den yakın",
                                     f"{len(yakin)} yerde. Freze bakırı açığa çıkarabilir ya da çapak bırakır; dökümü kenardan "
                                     "çekin (pull-back).", KAYNAK,
                                     konum=[(*c, k.yuz or "ic") for c in _merkezler(dar_geom(yakin))], olcum=f"< {kenar:.2f} mm"))
            yog = gm.intersection(kart).area / max(kart_alan, 1e-9)
            k._yogunluk = yog
        # bağlantısız bakır adası (deliği ve flaşı olmayan, belli büyüklükte parça): yalnız dış katmanlarda anlamlı
        if dis:
            noktalar = [Point(h[0], h[1]) for h in delikler] + [Point(*f[2]) for f in pad_flaslari.get(k.dosya, [])]
            agac = STRtree(noktalar) if noktalar else None
            ada = []
            for p in _parcalar(gm):
                if p.area < D.get("ada_min_mm2", 2.0):
                    continue
                if agac is not None and len(agac.query(p, predicate="contains")):
                    continue
                ada.append(p)
            if ada:
                out.append(Bulgu("uyari", "DFM-ADA", f"{ad}: {len(ada)} bağlantısız bakır adası",
                                 "İçinde pad ya da delik olmayan bakır parçası (yüzen döküm, unutulmuş parça). Yazı / logo "
                                 "değilse kaldırın ya da via ile GND'ye bağlayın; yüzen bakır anten gibi davranır.", KAYNAK,
                                 konum=[(*c, k.yuz) for c in _merkezler(dar_geom(ada))]))

    # bakır yoğunluğu ve dengesi (eğilme / warp)
    if kart is not None and len(gs.bakir) >= 2:
        yg = [(katman_adi(k), getattr(k, "_yogunluk", None)) for k in gs.bakir]
        yg = [(a, v) for a, v in yg if v is not None]
        if yg:
            metin = ", ".join(f"{a} %{100 * v:.0f}" for a, v in yg)
            out.append(Bulgu("bilgi", "DFM-BAKIR-YOGUNLUK", "Bakır yoğunluğu", metin + ".", KAYNAK))
            n = len(yg)
            esik = D.get("denge_fark", 0.40)
            for i in range(n // 2):
                (a1, v1), (a2, v2) = yg[i], yg[n - 1 - i]
                if abs(v1 - v2) > esik:
                    out.append(Bulgu("uyari", "DFM-BAKIR-DENGE", f"Bakır dengesiz: {a1} %{100 * v1:.0f}, {a2} %{100 * v2:.0f}",
                                     "Simetrik katmanlar arasında büyük bakır farkı, reflow'da kartın eğilmesine (warp) yol "
                                     "açar. Az bakırlı yüze GND dökümü ya da tarama (hatch) ekleyin.", KAYNAK,
                                     olcum=f"fark %{100 * abs(v1 - v2):.0f}"))

    # ------------------------------------------------------------ delikler
    if delikler:
        caplar = sorted({round(h[2], 3) for h in delikler})
        out.append(Bulgu("bilgi", "DFM-DELIK-TAKIM", f"{len(caplar)} delik çapı",
                         ", ".join(f"{c:g}" for c in caplar) + " mm.", KAYNAK))
        en_kucuk = min(h[2] for h in delikler)
        if en_kucuk < D.get("via_delik_min", 0.15) - 1e-6:
            out.append(Bulgu("hata", "DFM-DELIK-KUCUK", f"En küçük delik {en_kucuk:.2f} mm",
                             f"JLCPCB'nin delebildiği en küçük delik {D.get('via_delik_min', 0.15):.2f} mm.", KAYNAK,
                             konum=[(h[0], h[1], "*") for h in delikler if h[2] == en_kucuk][:10]))
        kal = D.get("kart_kalinlik_mm", 1.6)
        pth_min = min((h[2] for h in delikler if h[3]), default=None)
        if pth_min and kal / pth_min > D.get("en_boy_max", 10):
            out.append(Bulgu("uyari", "DFM-EN-BOY", f"Delik en-boy oranı {kal / pth_min:.1f}:1",
                             f"{kal} mm kartta {pth_min:.2f} mm kaplamalı delik: 10:1'in üstünde delik duvarı iyi kaplanmaz.",
                             KAYNAK, olcum=f"{kal / pth_min:.1f}:1"))
        buyuk = [h for h in delikler if h[2] > D.get("pth_delik_max", 6.3)]
        if buyuk:
            out.append(Bulgu("uyari", "DFM-DELIK-BUYUK", f"{len(buyuk)} delik {D.get('pth_delik_max', 6.3)} mm'den büyük",
                             "Matkapla değil frezeyle açılır; dış hatta ya da mekanik katmanda kesik olarak çizmek daha doğru.",
                             KAYNAK, konum=[(h[0], h[1], "*") for h in buyuk[:10]]))
        npth_kucuk = [h for h in delikler if not h[3] and h[2] < D.get("npth_delik_min", 0.5) - 1e-6]
        if npth_kucuk:
            out.append(Bulgu("hata", "DFM-NPTH-KUCUK", f"{len(npth_kucuk)} kaplamasız delik {D.get('npth_delik_min', 0.5)} mm'den küçük",
                             "JLCPCB kaplamasız delikte en az 0,5 mm ister.", KAYNAK,
                             konum=[(h[0], h[1], "*") for h in npth_kucuk[:10]]))
        # üst üste ve çok yakın delikler
        P = [Point(h[0], h[1]).buffer(h[2] / 2, quad_segs=6) for h in delikler]
        agac = STRtree(P)
        cift, yakin, binen = [], [], []
        ara_min = D.get("via_delik_arasi", 0.2)
        for i, j in zip(*agac.query(P, predicate="dwithin", distance=ara_min)):
            if i >= j:
                continue
            a, b = delikler[i], delikler[j]
            d = math.hypot(a[0] - b[0], a[1] - b[1])
            if d < 0.02:
                cift.append(a)
                continue
            kenar_ara = d - a[2] / 2 - b[2] / 2
            if not a[3] and not b[3]:
                continue              # panel kesme / mouse-bite delikleri
            if kenar_ara <= 0:
                binen.append((a, b))
            elif kenar_ara < ara_min:
                yakin.append((a, b, kenar_ara))
        if cift:
            out.append(Bulgu("hata", "DFM-DELIK-CIFT", f"{len(cift)} delik aynı yere iki kez delinmiş",
                             "Matkap ucunu kırar; delik dosyasında yinelenen kayıt (genelde iki ayrı pad ya da via üst üste).",
                             KAYNAK, konum=[(h[0], h[1], "*") for h in cift[:10]]))
        if binen:
            out.append(Bulgu("uyari", "DFM-DELIK-BINDIRME", f"{len(binen)} delik çifti üst üste biniyor",
                             "Yan yana delikle slot yapılmış olabilir: matkap kayar, kenar pürüzlü çıkar. Uzun delik "
                             "gerekiyorsa slot (frezeli delik) olarak çizin.", KAYNAK,
                             konum=[((a[0] + b[0]) / 2, (a[1] + b[1]) / 2, "*") for a, b in binen[:10]]))
        if yakin:
            en = min(y[2] for y in yakin)
            out.append(Bulgu("uyari", "DFM-DELIK-ARASI", f"{len(yakin)} delik çifti {ara_min:.2f} mm'den yakın",
                             "Delik kenarları arası çok dar: delikler birleşebilir ya da aradaki malzeme çatlar.", KAYNAK,
                             konum=[((a[0] + b[0]) / 2, (a[1] + b[1]) / 2, "*") for a, b, _ in yakin[:10]],
                             olcum=f"{max(en, 0):.2f} mm"))
        # delik – kart kenarı
        if kart is not None:
            sinir = kart.boundary
            kenar_d = [(h, sinir.distance(Point(h[0], h[1])) - h[2] / 2) for h in delikler]
            esik = D.get("delik_kenar", 0.3)
            yk = [(h, d) for h, d in kenar_d if d < esik and Polygon(gs.dishat_poly).contains(Point(h[0], h[1]))]
            yk = [(h, d) for h, d in yk if h[3] or h[2] < 1.0]          # mouse-bite / yarım delik deseni hariç
            if yk:
                out.append(Bulgu("uyari", "DFM-DELIK-KENAR", f"{len(yk)} delik kart kenarına {esik:.2f} mm'den yakın",
                                 "Kenarla delik arasında kalan ince malzeme frezede kırılabilir.", KAYNAK,
                                 konum=[(h[0], h[1], "*") for h, _ in yk[:10]], olcum=f"{max(min(d for _, d in yk), 0):.2f} mm"))
        # halka (dış katmanlar) ve kaplamasız delik – bakır
        for k in gs.bakir:
            gm = geo.get(k.dosya)
            if gm is None or k.yuz not in ("ust", "alt"):
                continue
            ad = katman_adi(k)
            sinir = gm.boundary
            agac_b = STRtree(_parcalar(gm))
            bakirsiz, ince, npth_yakin = [], [], []
            for h in delikler:
                x, y, d, pl = h
                pt = Point(x, y)
                if pl:
                    if not gm.contains(pt):
                        bakirsiz.append(h)
                        continue
                    halka = sinir.distance(pt) - d / 2
                    lim = D.get("via_halka_min", 0.05) if d <= 0.5 else sec("pth_halka_min_2k", "pth_halka_min_ck")
                    if halka < lim - 1e-4:
                        ince.append((h, halka, lim))
                else:
                    lim = D.get("npth_iz", 0.2)
                    c = pt.buffer(d / 2 + lim, quad_segs=6)
                    if len(agac_b.query(c, predicate="intersects")):
                        # NPTH'nin kendi bakır halkası (pad) varsa bilinçlidir: deliği tam saran bakır
                        if gm.contains(pt.buffer(d / 2 + 0.05)):
                            continue
                        npth_yakin.append(h)
            if bakirsiz:
                out.append(Bulgu("hata", "DFM-PTH-BAKIRSIZ", f"{ad}: {len(bakirsiz)} kaplamalı delik bakırsız",
                                 "Kaplamalı (PTH) delik bu katmanda hiçbir bakırın üstüne düşmüyor: pad eksik, katman kaymış "
                                 "ya da delik aslında kaplamasız (NPTH) olmalı.", KAYNAK,
                                 konum=[(h[0], h[1], k.yuz) for h in bakirsiz[:12]]))
            if ince:
                en = min(i[1] for i in ince)
                out.append(Bulgu("hata" if en < 0 else "uyari", "DFM-HALKA",
                                 f"{ad}: {len(ince)} delikte halka dar" + (" (delik pad'den taşıyor)" if en < 0 else ""),
                                 f"Bakır halka (pad kenarı – delik kenarı) via'da {D.get('via_halka_min', 0.05):.2f}, delikli pad'de "
                                 f"{sec('pth_halka_min_2k', 'pth_halka_min_ck'):.2f} mm'den az. Matkap kaçıklığında halka kopar "
                                 "(breakout).", KAYNAK, konum=[(h[0], h[1], k.yuz) for h, _, _ in ince[:12]],
                                 olcum=f"{en:.3f} mm"))
            if npth_yakin:
                out.append(Bulgu("uyari", "DFM-NPTH-BAKIR", f"{ad}: {len(npth_yakin)} kaplamasız delik bakıra {D.get('npth_iz', 0.2):.2f} mm'den yakın",
                                 "Kaplamasız delik kaplamadan sonra açıldığı için yakın bakır yırtılabilir; vida deliğinde "
                                 "vida başı bakıra değer.", KAYNAK, konum=[(h[0], h[1], k.yuz) for h in npth_yakin[:10]]))
    if slotlar:
        dar_slot = [s for s in slotlar if s[4] < D.get("slot_min", 0.5)]
        if dar_slot:
            out.append(Bulgu("uyari", "DFM-SLOT", f"{len(dar_slot)} slot {D.get('slot_min', 0.5)} mm'den dar",
                             "JLCPCB'nin en dar frezeli slotu 0,5 mm (kaplamalı), kaplamasız slotta 1,0 mm önerilir.", KAYNAK,
                             konum=[((s[0] + s[2]) / 2, (s[1] + s[3]) / 2, "*") for s in dar_slot[:10]]))

    # ------------------------------------------------------------ maske, serigrafi, pasta
    for yz in ("ust", "alt"):
        yad = "Üst" if yz == "ust" else "Alt"
        km = yuz_katman("maske", yz)
        cu = next((k for k in gs.bakir if k.yuz == yz), None)
        cu_g = geo.get(cu.dosya) if cu else None
        mg = None
        if km:
            try:
                mg = katman_geom(km.gerber, sinir=dis_sinir)
            except Exception:
                mg = None
        if mg is not None and not mg.is_empty:
            # maske köprüsü: iki açıklık arasında kalan dar maske seti
            kopru = D.get("maske_kopru", 0.10)
            try:
                r = kopru / 2 * 0.98
                kap = mg.buffer(r, join_style="mitre", mitre_limit=10).buffer(-r, join_style="mitre", mitre_limit=10)
                dar = [p for p in _parcalar(kap.difference(mg.buffer(0.002))) if p.area > (kopru * 0.3) ** 2]
                if dar:
                    out.append(Bulgu("uyari", "DFM-MASKE-KOPRU", f"{yad} maske: {len(dar)} yerde maske köprüsü {kopru:.2f} mm'den dar",
                                     "İki pad'in maske açıklıkları arasındaki set fabrikada tutmaz, kaldırılır; ince adımlı "
                                     "entegrede pad'ler arasında lehim köprüsü riski. Maske genişlemesini (expansion) küçültün "
                                     "ya da grup açıklığı bilinçli kullanın.", KAYNAK,
                                     konum=[(*c, yz) for c in _merkezler(dar_geom(dar))], olcum=f"< {kopru:.2f} mm"))
            except Exception:
                pass
            # maskesiz pad ve pad'e binen maske (yalnız flaş pad'lerde; via'lar kapalı olabilir)
            if cu is not None:
                kapali, binen, tent_buyuk = [], [], []
                from .gerber import _ap_yaricap
                delik_nokta = [Point(h[0], h[1]) for h in delikler]
                delik_agac = STRtree(delik_nokta) if delik_nokta else None
                for q, ap, (x, y) in pad_flaslari.get(cu.dosya, []):
                    yakin_idx = delik_agac.query(Point(x, y), predicate="dwithin", distance=0.01) if delik_agac is not None else []
                    delikli = len(yakin_idx) > 0
                    if delikli and 2 * _ap_yaricap(ap) <= D.get("via_cap_maks_mm", 0.8):
                        dl = delikler[yakin_idx[0]][2]
                        if dl > D.get("tent_delik_max", 0.3) and q.intersection(mg).area < 0.05 * q.area:
                            tent_buyuk.append((x, y))
                        continue          # via: maskeyle kapatılması (tenting) normal
                    acik = q.intersection(mg).area / max(q.area, 1e-9)
                    if acik < 0.05:
                        kapali.append((x, y))
                    elif acik < 0.85:
                        binen.append((x, y))
                if kapali:
                    out.append(Bulgu("uyari", "DFM-MASKE-PAD", f"{yad}: {len(kapali)} pad maskeyle kapalı",
                                     "Bakır katmanında flaş (pad) var ama maske açıklığı yok: lehimlenemez. Test noktası ya da "
                                     "bilinçli kapatılmış pad değilse footprint'in maske katmanını kontrol edin.", KAYNAK,
                                     konum=[(x, y, yz) for x, y in kapali[:12]]))
                if tent_buyuk:
                    out.append(Bulgu("bilgi", "DFM-VIA-KAPATMA", f"{yad}: {len(tent_buyuk)} via {D.get('tent_delik_max', 0.3)} mm'den büyük delikle maskeyle kapatılmış",
                                     "0,3 mm üstü deliklerde maske deliği tam örtmez, yarı açık via içinde flux / kir kalır. "
                                     "Via'yı küçültün ya da açık bırakın.", KAYNAK, konum=[(x, y, yz) for x, y in tent_buyuk[:10]]))
                if binen:
                    out.append(Bulgu("uyari", "DFM-MASKE-BINME", f"{yad}: {len(binen)} pad'e maske biniyor",
                                     "Maske açıklığı pad'den küçük ya da kaymış (pad alanının %85'inden azı açık): lehim alanı "
                                     "küçülür. Negatif maske genişlemesi ya da hizasız maske katmanı.", KAYNAK,
                                     konum=[(x, y, yz) for x, y in binen[:12]]))
                # Maske açıklığı komşu ayrı bir bakır parçasını (izi) açığa çıkarıyor mu? (JLCDFM)
                if cu_g is not None:
                    try:
                        import shapely
                        flas_list = pad_flaslari.get(cu.dosya) or []
                        if flas_list:
                            flas_u = shapely.union_all([q for q, _, _ in flas_list])
                            acik_bakir = cu_g.intersection(mg).difference(flas_u.buffer(0.05))
                            acik_parca = [p for p in _parcalar(acik_bakir) if p.area > 0.02]
                            # Sadece kendi pad'ine değmeyen (ayrı netteki) açığa çıkmış bakır parçalarını bildir
                            komsu_acik = [p for p in acik_parca if not p.buffer(0.01).intersects(flas_u)]
                        else:
                            komsu_acik = [p for p in _parcalar(cu_g.intersection(mg)) if p.area > 0.02]
                        if komsu_acik:
                            out.append(Bulgu("uyari", "DFM-MASKE-ACIK-IZ",
                                             f"{yad}: maske açıklığı {len(komsu_acik)} yerde komşu bakırı açığa çıkarıyor",
                                             "Lehim maskesi genişlemesi komşu izi/bakırı açıkta bırakmış: reflow'da lehim "
                                             "köprüsü riski.", KAYNAK,
                                             konum=[(*c, yz) for c in _merkezler(dar_geom(komsu_acik))]))
                    except Exception:
                        pass
        # serigrafi
        ks = yuz_katman("serigrafi", yz)
        if ks:
            ince_cizgi = defaultdict(int)
            for pol, tur, v in ks.gerber.nesne:
                if tur == "cizgi" and v[0] is not None and v[0].tip == "C" and v[0].p:
                    if v[0].p[0] < D.get("serigrafi_cizgi_min", 0.15) - 1e-4:
                        ince_cizgi[round(v[0].p[0], 3)] += 1
            if ince_cizgi:
                out.append(Bulgu("uyari", "DFM-SERIGRAFI-INCE", f"{yad} serigrafi: {sum(ince_cizgi.values())} çizgi "
                                 f"{D.get('serigrafi_cizgi_min', 0.15):.2f} mm'den ince",
                                 "Kalınlıklar: " + ", ".join(f"{w:g} mm ({n})" for w, n in sorted(ince_cizgi.items()))
                                 + ". İnce serigrafi baskıda kopuk çıkar.", KAYNAK))
            try:
                sg = katman_geom(ks.gerber, sinir=dis_sinir)
            except Exception:
                sg = None
            if sg is not None and not sg.is_empty:
                if mg is not None and not mg.is_empty:
                    ust = [p for p in _parcalar(sg.intersection(mg)) if p.area > 0.005]
                    if ust:
                        out.append(Bulgu("uyari", "DFM-SERIGRAFI-PAD", f"{yad}: serigrafi {len(ust)} yerde maske açıklığına biniyor",
                                         "Pad üstüne düşen serigrafi fabrikada kırpılır (yazı yarım kalır) ya da pad'i kirletir.",
                                         KAYNAK, konum=[(*c, yz) for c in _merkezler(dar_geom(ust))]))
                if kart is not None:
                    tas = [p for p in _parcalar(sg.difference(kart)) if p.area > 0.005]
                    if tas:
                        out.append(Bulgu("bilgi", "DFM-SERIGRAFI-DIS", f"{yad}: serigrafi kart dışına taşıyor",
                                         f"{len(tas)} parça; kesilir.", KAYNAK,
                                         konum=[(*c, yz) for c in _merkezler(dar_geom(tas))]))
        # pasta
        kp = yuz_katman("pasta", yz)
        if kp and cu_g is not None:
            try:
                pg = katman_geom(kp.gerber, sinir=dis_sinir)
            except Exception:
                pg = None
            if pg is not None and not pg.is_empty:
                bos, buyuk = [], []
                for p in _parcalar(pg):
                    ic = p.intersection(cu_g).area
                    if ic < 0.2 * p.area:
                        bos.append(p)
                    elif p.area - ic > max(0.15 * p.area, 0.02):
                        buyuk.append(p)
                if buyuk:
                    out.append(Bulgu("bilgi", "DFM-PASTA-BUYUK", f"{yad}: {len(buyuk)} pasta açıklığı pad'den büyük",
                                     "Stencil açıklığı pad'i aşıyor (pozitif pasta genişlemesi): fazla lehim, lehim topu ve "
                                     "ince adımda köprü riski. Pasta genişlemesi 0 ya da negatif olmalı.", KAYNAK,
                                     konum=[(*c, yz) for c in _merkezler(dar_geom(buyuk))]))
                if bos:
                    out.append(Bulgu("uyari", "DFM-PASTA-BAKIRSIZ", f"{yad}: {len(bos)} pasta açıklığı bakırın dışında",
                                     "Krem lehim bakır olmayan yere basılır, lehim topu oluşur. Pasta katmanı kaymış olabilir.",
                                     KAYNAK, konum=[(*c, yz) for c in _merkezler(dar_geom(bos))]))
                # pad başına pasta oranı (büyük termal pad'lerde %50–80 önerilir)
                if cu is not None:
                    fazla = []
                    for q, ap, (x, y) in pad_flaslari.get(cu.dosya, []):
                        if q.area < 4.0:
                            continue
                        oran = q.intersection(pg).area / q.area
                        if oran > D.get("pasta_buyuk_pad_max", 0.85):
                            fazla.append((x, y, oran))
                    if fazla:
                        out.append(Bulgu("bilgi", "DFM-PASTA-TERMAL", f"{yad}: {len(fazla)} büyük pad'de pasta tam açık",
                                         "4 mm²'den büyük (termal / exposed) pad'de pasta %50–80'e bölünmezse entegre lehimde "
                                         "yüzer, kenar pinleri havada kalır ve boşluk (void) oluşur.", KAYNAK,
                                         konum=[(x, y, yz) for x, y, _ in fazla[:10]],
                                         olcum=f"%{100 * max(o for _, _, o in fazla):.0f}"))
    # ------------------------------------------------------------ IPC-D-356 netlist çapraz doğrulama
    if getattr(gs, "ipc", None):
        from . import ipc356
        out += ipc356.dogrula(gs, gs.ipc, geo)
    return out


def dar_geom(parcalar):
    from shapely.geometry import MultiPolygon
    return MultiPolygon(parcalar) if parcalar else None
