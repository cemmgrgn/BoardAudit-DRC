"""IPC-D-356 / 356A netlist okuyucu ve Gerber bakır geometrisi çapraz doğrulayıcısı.

Üretime gidecek Gerber bakır katmanları ve Excellon delikleri üzerinden elektriksel bağlantı grafiği
kurar; IPC-D-356 test noktalarıyla karşılaştırarak Gerber düzeyinde kısa devre (DFM-IPC-KISA) ve
açık devre (DFM-IPC-ACIK) hatalarını yakalar.
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from .denetimler import Bulgu, _kisalt

KAYNAK = "IPC-D-356 ↔ Gerber netlist doğrulaması"


@dataclass
class IpcNokta:
    net: str
    ref: str
    pin: str
    x: float          # mm
    y: float          # mm
    yuz: str          # 'ust' | 'alt' | 'tumu'
    delikli: bool = False


@dataclass
class IpcDosya:
    ad: str
    yol: str
    birim: str = "IN"
    noktalar: list[IpcNokta] = field(default_factory=list)


def _koord(s: str, olcek: float) -> float:
    s = s.strip().lstrip("XY")
    if "." in s:
        return float(s) * (25.4 if olcek > 0.002 else 1.0)
    return int(s) * olcek


def oku(yol, ad=None) -> IpcDosya:
    """IPC-D-356 / 356A dosyasını okur (317 THT, 327 SMT, 367 slot kayıtları)."""
    p = Path(yol)
    satirlar = p.read_text("latin1", errors="replace").splitlines()
    ipc = IpcDosya(ad=ad or p.name, yol=str(p))
    # Varsayılan IPC-D-356 birimi: 0.0001 inç = 0.00254 mm; CUST 1 -> 0.001 mm
    olcek = 0.00254
    for ham in satirlar:
        if not ham.strip():
            continue
        if ham.startswith("P  UNITS CUST"):
            if "1" in ham[13:18] or "MM" in ham.upper():
                ipc.birim, olcek = "MM", 0.001
            else:
                ipc.birim, olcek = "IN", 0.00254
            continue
        if ham[:3] not in ("317", "327", "367"):
            continue
        kod = ham[:3]
        net = ham[3:17].strip()
        ref = ham[20:26].strip()
        pin = ham[27:31].strip()
        mx = re.search(r"X([+-]?\d+(?:\.\d+)?)", ham[32:])
        my = re.search(r"Y([+-]?\d+(?:\.\d+)?)", ham[32:])
        if not net or not mx or not my:
            continue
        x = _koord(mx.group(1), olcek)
        y = _koord(my.group(1), olcek)
        ma = re.search(r"A(\d{2})", ham[32:45])
        if kod == "317" or (ma and ma.group(1) == "00"):
            yuz = "tumu"
        elif ma and ma.group(1) == "02":
            yuz = "alt"
        else:
            yuz = "ust"
        ipc.noktalar.append(IpcNokta(net=net, ref=ref, pin=pin, x=x, y=y, yuz=yuz, delikli=(kod == "317")))
    return ipc


def dogrula(gs, ipc_dosyalari, bakir_geo: dict) -> list[Bulgu]:
    """IPC-D-356 noktalarını Gerber bakır poligonları ve kaplamalı deliklerle çapraz doğrular."""
    if not ipc_dosyalari or not bakir_geo:
        return []
    try:
        from shapely.geometry import Point
        from shapely.strtree import STRtree
    except ImportError:
        return []
    from .gerber_dfm import _parcalar

    # 1. Her bakır katmandaki ayrı poligonları düğüm olarak numarala
    dugum_katman = {}       # yuz/dosya -> [(dugum_id, poly)]
    agac = {}
    toplam_d = 0
    for k in gs.bakir:
        gm = bakir_geo.get(k.dosya)
        if gm is None or gm.is_empty:
            continue
        parcalar = _parcalar(gm)
        if not parcalar:
            continue
        liste = []
        for pg in parcalar:
            liste.append((toplam_d, pg))
            toplam_d += 1
        dugum_katman[k.dosya] = (k.yuz, liste)
        agac[k.dosya] = STRtree([pg for _, pg in liste])
    if toplam_d == 0:
        return []

    ust_d = list(range(toplam_d))

    def bul(a):
        while ust_d[a] != a:
            ust_d[a] = ust_d[ust_d[a]]
            a = ust_d[a]
        return a

    def birles(a, b):
        ra, rb = bul(a), bul(b)
        if ra != rb:
            ust_d[ra] = rb

    # 2. Kaplamalı (PTH) delikler temas ettikleri tüm katman düğümlerini birleştirir
    pth = [h for k in gs.katmanlar if k.tur == "delik" and k.delik for h in k.delik.delik if h[3]]
    for x, y, dia, _ in pth:
        pt = Point(x, y).buffer(max(dia / 2.0, 0.05), quad_segs=4)
        temas = []
        for dosya, (_, liste) in dugum_katman.items():
            for idx in agac[dosya].query(pt, predicate="intersects"):
                temas.append(liste[idx][0])
        for d_ in temas[1:]:
            birles(temas[0], d_)

    # 3. IPC-D-356 noktalarını Gerber düğümlerine eşle
    tum_nokta = [n for d in ipc_dosyalari for n in d.noktalar]
    if not tum_nokta:
        return []
    dugum_netleri = defaultdict(lambda: defaultdict(list))   # kok_dugum -> net -> [IpcNokta]
    net_dugumleri = defaultdict(lambda: defaultdict(list))   # net -> kok_dugum -> [IpcNokta]
    bakirsiz = []

    for nokta in tum_nokta:
        pt = Point(nokta.x, nokta.y)
        hedef_dosyalar = [d for d, (yz, _) in dugum_katman.items()
                          if nokta.yuz == "tumu" or yz == nokta.yuz]
        bulunan = []
        for dosya in hedef_dosyalar:
            _, liste = dugum_katman[dosya]
            for idx in agac[dosya].query(pt, predicate="dwithin", distance=0.05):
                bulunan.append(liste[idx][0])
        if not bulunan:
            bakirsiz.append(nokta)
            continue
        for d_ in bulunan[1:]:
            birles(bulunan[0], d_)
        kok = bul(bulunan[0])
        dugum_netleri[kok][nokta.net].append(nokta)
        net_dugumleri[nokta.net][kok].append(nokta)

    # Birleştirme sonrası kökleri yeniden indirge
    kisa_grup = defaultdict(lambda: defaultdict(list))
    acik_grup = defaultdict(lambda: defaultdict(list))
    for kok, net_map in dugum_netleri.items():
        r = bul(kok)
        for net, ns in net_map.items():
            kisa_grup[r][net].extend(ns)
            acik_grup[net][r].extend(ns)

    out = []
    # Kısa devreler
    for kok, net_map in kisa_grup.items():
        if len(net_map) >= 2:
            adlar = sorted(net_map)
            ornek = next(iter(net_map.values()))[0]
            out.append(Bulgu("hata", "DFM-IPC-KISA", f"Gerber kısa devre: {' – '.join(adlar[:3])}",
                             f"IPC-D-356 netlist'inde ayrı olan {len(adlar)} net ({_kisalt(adlar, 8)}) Gerber bakır "
                             f"katmanlarında elektriksel olarak birleşmiş. Örnek nokta: {ornek.ref}.{ornek.pin}.",
                             KAYNAK, refs=sorted({n.ref for ns in net_map.values() for n in ns if n.ref})[:15],
                             net=adlar[0], konum=[(ornek.x, ornek.y, "*")]))
    # Açık devreler
    for net, dug_map in sorted(acik_grup.items()):
        if len(dug_map) >= 2:
            parcalar_n = sorted(dug_map.values(), key=len, reverse=True)
            kopuk = [n for grp in parcalar_n[1:] for n in grp]
            out.append(Bulgu("hata", "DFM-IPC-ACIK", f"Gerber açık net: {net}",
                             f"IPC-D-356'da aynı nete bağlı noktalar Gerber'da {len(dug_map)} ayrı bakır adasına bölünmüş. "
                             f"Kopuk uçlar: {_kisalt(f'{n.ref}.{n.pin}' for n in kopuk[:10])}.",
                             KAYNAK, refs=sorted({n.ref for n in kopuk if n.ref})[:15], net=net,
                             konum=[(n.x, n.y, "*") for n in kopuk[:10]], olcum=f"{len(dug_map) - 1} kopuk"))
    if bakirsiz:
        out.append(Bulgu("uyari", "DFM-IPC-BAKIRSIZ", f"{len(bakirsiz)} IPC-D-356 test noktası Gerber bakırına düşmüyor",
                         _kisalt(f"{n.ref}.{n.pin} ({n.net})" for n in bakirsiz[:12]) +
                         ". Gerber ve IPC-D-356 orijinleri farklı olabilir ya da pad eksik.", KAYNAK,
                         konum=[(n.x, n.y, "*") for n in bakirsiz[:10]]))
    if not out:
        out.append(Bulgu("bilgi", "DFM-IPC-OK", f"IPC-D-356 netlist doğrulaması temiz ({len(tum_nokta)} nokta)",
                         "Gerber bakır geometrisi IPC-D-356 netlist'i ile tam uyumlu: kısa devre ve açık net yok.",
                         KAYNAK))
    return out
