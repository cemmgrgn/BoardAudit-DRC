"""JLCDFM benzeri Kart Özellikleri (Board Info / Basic Parameters) ve maliyet tetikleyici analizi.

Hem PCB tasarım modelinden (`hesapla`) hem de bağımsız Gerber setinden (`gerber_hesapla`) kartın
temel üretim parametrelerini, katman yığınını, matkap dağılımını, 100×100 mm panel hesaplamasını
ve JLCPCB ek ücret tetikleyicilerini çıkarır.
"""
from __future__ import annotations

import math
import re
from collections import defaultdict

from . import jlc, lcsc, parcalar as PC

_KILIF_SIRA = {"0201": 1, "0402": 2, "0603": 3, "0805": 4, "1206": 5, "1210": 6, "2010": 7, "2512": 8}


def _mm_mil(v: float | None) -> float | None:
    return round(v / 0.0254, 2) if v is not None else None


def _panel_100(en: float, boy: float, ray: float = 5.0, ara: float = 2.0) -> dict | None:
    """JLCPCB 100×100 mm promosyon sınırına sığan en verimli N×M panel dizilimi."""
    if en <= 0 or boy <= 0 or min(en, boy) > 100:
        return None
    en_iyi = None
    for a, b, don in ((en, boy, False), (boy, en, True)):
        for ray_var in (False, True):
            r = ray if ray_var else 0.0
            nx = int((100.0 - 2 * r + ara) // (a + ara))
            ny = int((100.0 + ara) // (b + ara))
            if nx < 1 or ny < 1:
                continue
            p_en = nx * a + (nx - 1) * ara + 2 * r
            p_boy = ny * b + (ny - 1) * ara
            if p_en > 100.01 or p_boy > 100.01:
                continue
            adet = nx * ny
            verim = round(100.0 * (adet * en * boy) / max(p_en * p_boy, 1e-6), 1)
            aday = (adet, 1 if ray_var else 0, verim, dict(
                nx=nx, ny=ny, adet=adet, panel_en=round(p_en, 1), panel_boy=round(p_boy, 1),
                ray_mm=r, ara_mm=ara, donduruldu=don, verim_yuzde=verim,
            ))
            if en_iyi is None or aday[:3] > en_iyi[:3]:
                en_iyi = aday
    return en_iyi[3] if en_iyi else None


def _puan_ve_durum(B) -> dict:
    hata = sum(1 for b in B if b.seviye == "hata")
    uyari = sum(1 for b in B if b.seviye == "uyari")
    bilgi = sum(1 for b in B if b.seviye == "bilgi")
    hata_ceza = min(75, round(75 * (1.0 - math.exp(-hata / 5.0)))) if hata else 0
    uyari_ceza = min(22, round(22 * (1.0 - math.exp(-uyari / 18.0)))) if uyari else 0
    puan = max(0, 100 - hata_ceza - uyari_ceza)
    if hata > 0:
        durum, etiket = "hata", "Üretim engeli var"
    elif uyari > 0:
        durum, etiket = "uyari", "İnceleme önerilir"
    else:
        durum, etiket = "hazir", "Üretime hazır"
    return dict(durum=durum, etiket=etiket, puan=puan, hata=hata, uyari=uyari, bilgi=bilgi)


def hesapla(T, B, K, C) -> dict:
    """PCB tasarımından tüm JLCDFM Kart Özellikleri sözlüğünü üretir."""
    x0, y0, x1, y1 = T.kenar_kutusu() if T.pcb_var else (0.0, 0.0, 0.0, 0.0)
    en, boy = round(x1 - x0, 2), round(y1 - y0, 2)
    alan_cm2 = round((en * boy) / 100.0, 2)
    G = getattr(C, "geo", None)
    kesik = len(G.kart.interiors) if G is not None and getattr(G, "kart", None) is not None else 0
    dikdortgen = (len(T.kenar) == 4 and kesik == 0) if T.kenar else True
    kalinlik = round(sum(cu + h for _, cu, h, _ in T.yigin), 2) if T.yigin else 1.6
    if kalinlik < 0.4:
        kalinlik = 1.6

    # Katman yığını
    tur_harita = dict(T.katmanlar)
    yigin = []
    if T.yigin:
        for ad, cu, h, er in T.yigin:
            yigin.append(dict(
                ad=ad, tur=tur_harita.get(ad, "sinyal"),
                bakir_mm=round(cu, 4), bakir_oz=round(cu / 0.035, 2) if cu else 1.0,
                dielektrik_mm=round(h, 3), er=round(er, 2),
            ))
    else:
        n_k = len(T.katmanlar)
        for idx, (ad, tur) in enumerate(T.katmanlar):
            h_v = (1.51 if n_k == 2 else 0.21) if idx < n_k - 1 else 0.0
            yigin.append(dict(ad=ad, tur=tur, bakir_mm=0.035, bakir_oz=1.0, dielektrik_mm=h_v, er=4.5))

    # Bakır & iz istatistikleri
    tum_iz = [i for i in (T.izler + T.ek_bakir) if i.w > 0]
    min_iz_obj = min(tum_iz, key=lambda i: i.w) if tum_iz else None
    min_iz_mm = round(min_iz_obj.w, 3) if min_iz_obj else None
    min_iz_konum = [round((min_iz_obj.x1 + min_iz_obj.x2) / 2, 2), round((min_iz_obj.y1 + min_iz_obj.y2) / 2, 2),
                    min_iz_obj.katman] if min_iz_obj else None

    # En dar açıklık ve kenar açıklığı (DRC bulgularından veya geometriden)
    drc_acik = [b for b in B if b.kod in ("DRC-KISA", "DRC-ACIKLIK")]
    min_aciklik_mm = None
    min_aciklik_konum = None
    for b in drc_acik:
        if b.kod == "DRC-KISA":
            min_aciklik_mm = 0.0
            min_aciklik_konum = list(b.konum[0]) if b.konum else None
            break
        m = re.search(r"(\d+(?:\.\d+)?)\s*mm", b.olcum or "")
        if m:
            v = float(m.group(1))
            if min_aciklik_mm is None or v < min_aciklik_mm:
                min_aciklik_mm = round(v, 3)
                min_aciklik_konum = list(b.konum[0]) if b.konum else None

    min_kenar_mm = None
    for b in B:
        if b.kod == "DRC-KENAR":
            m = re.search(r"(\d+(?:\.\d+)?)\s*mm", b.olcum or "")
            if m:
                v = float(m.group(1))
                min_kenar_mm = v if min_kenar_mm is None else min(min_kenar_mm, v)
            elif "taşıyor" in b.baslik:
                min_kenar_mm = 0.0

    # Katman bakır yoğunluğu
    yogunluk = []
    if G is not None and G.kart is not None and G.kart.area > 1e-6:
        try:
            import shapely
            for kat, tur in T.katmanlar:
                if tur == "duzlem":
                    yogunluk.append(dict(katman=kat, yuzde=85.0))
                    continue
                objs = [o.g for o in G.katman_obj.get(kat, []) if o.tur != "npth"]
                if not objs:
                    yogunluk.append(dict(katman=kat, yuzde=0.0))
                    continue
                alan = shapely.union_all(objs).intersection(G.kart).area
                yogunluk.append(dict(katman=kat, yuzde=round(100.0 * alan / G.kart.area, 1)))
        except Exception:
            pass

    # Delikler & Via dağılımı
    via_delik = [(v.delik, v.cap, True, True) for v in T.vialar if v.delik > 0]
    pad_delik = [(p.delik, min(p.w, p.h), p.kaplamali, False) for p in T.padler if p.delik > 0]
    tum_delik = via_delik + pad_delik
    pth_say = sum(1 for _, _, pl, is_v in tum_delik if pl and not is_v)
    npth_say = sum(1 for _, _, pl, _ in tum_delik if not pl)
    via_say = len(via_delik)
    min_via_delik = round(min((d for d, *_ in via_delik), default=0.0), 3) or None
    min_via_cap = round(min((c for _, c, *_ in via_delik), default=0.0), 3) or None
    min_pth_delik = round(min((d for d, _, pl, is_v in tum_delik if pl and not is_v), default=0.0), 3) or None
    halkalar = [(c - d) / 2.0 for d, c, pl, _ in tum_delik if pl and c > d]
    min_halka = round(min(halkalar), 3) if halkalar else None
    en_kucuk_pth = min((d for d, _, pl, _ in tum_delik if pl and d > 0), default=None)
    en_boy = round(kalinlik / en_kucuk_pth, 1) if en_kucuk_pth else None

    # Matkap çap dağılım tablosu
    dag = defaultdict(lambda: [0, 0, 0])  # cap -> [via, pth, npth]
    for d, _, pl, is_v in tum_delik:
        key = round(d, 3)
        if is_v:
            dag[key][0] += 1
        elif pl:
            dag[key][1] += 1
        else:
            dag[key][2] += 1
    dagilim = []
    for cap, (nv, np_, nn) in sorted(dag.items()):
        dagilim.append(dict(
            cap_mm=cap, via=nv, pth=np_, npth=nn, toplam=nv + np_ + nn,
            ek_ucret=(cap < 0.20 - 1e-4) or (cap > 6.3),
        ))

    # Parça & Dizgi özeti
    bom, cpl, dis = jlc.satirlar(T)
    ust_say = sum(1 for r in cpl if r["Layer"] == "Top")
    alt_say = sum(1 for r in cpl if r["Layer"] == "Bottom")
    yuz_tipi = "Çift yüz" if (ust_say and alt_say) else ("Tek yüz" if (ust_say or alt_say) else "Yok")
    smd_say = tht_say = bga_say = qfn_say = ince_adim_say = 0
    min_kilif = None
    min_adim = None
    for ref, p in T.parcalar.items():
        if p.x is None or C.tur.get(ref) in ("fiducial", "test", "delik"):
            continue
        ps = T.padleri(ref)
        if any(q.delik > 0 for q in ps):
            tht_say += 1
        elif ps:
            smd_say += 1
        metin = (p.kilif + " " + p.lib + " " + p.aciklama).upper()
        if "BGA" in metin or "WLCSP" in metin:
            bga_say += 1
        if "QFN" in metin or "DFN" in metin:
            qfn_say += 1
        kk = PC.kilif_kodu(p, C.kond.get(ref))
        if kk in _KILIF_SIRA and (min_kilif is None or _KILIF_SIRA[kk] < _KILIF_SIRA[min_kilif]):
            min_kilif = kk
        smd_ps = [q for q in ps if q.delik <= 0]
        if len(smd_ps) >= 4:
            adim = min((math.hypot(a.x - b.x, a.y - b.y) for i, a in enumerate(smd_ps)
                        for b in smd_ps[i + 1:] if math.hypot(a.x - b.x, a.y - b.y) > 0.05), default=None)
            if adim is not None:
                if min_adim is None or adim < min_adim:
                    min_adim = round(adim, 3)
                if adim <= 0.505:
                    ince_adim_say += 1

    lcsc_basic = lcsc_ext = lcsc_kodsuz = 0
    for s in bom:
        kod = s["LCSC Part #"]
        if not kod:
            lcsc_kodsuz += 1
        else:
            kayit = lcsc.bul(kod)
            if kayit and kayit.get("basic"):
                lcsc_basic += 1
            elif kayit:
                lcsc_ext += 1

    # JLCPCB Maliyet Tetikleyicileri
    maliyet = _maliyet_tetikleyicileri(
        en=en, boy=boy, katman=len(T.katmanlar), min_iz=min_iz_mm, min_acik=min_aciklik_mm,
        min_via_delik=min_via_delik, min_via_cap=min_via_cap, bga_say=bga_say,
        ince_adim_say=ince_adim_say, ust_say=ust_say, alt_say=alt_say,
        lcsc_ext=lcsc_ext, B=B,
    )

    return dict(
        hazirlik=_puan_ve_durum(B),
        geometri=dict(
            en_mm=en, boy_mm=boy, en_in=round(en / 25.4, 2), boy_in=round(boy / 25.4, 2),
            alan_cm2=alan_cm2, kalinlik_mm=kalinlik,
            sekil="Dikdörtgen" if dikdortgen else "Karmaşık / Kesikli",
            kesik_sayisi=kesik, katman_sayisi=len(T.katmanlar),
            katmanlar=[k for k, _ in T.katmanlar],
        ),
        yigin=yigin,
        bakir=dict(
            min_iz_mm=min_iz_mm, min_iz_mil=_mm_mil(min_iz_mm), min_iz_konum=min_iz_konum,
            min_aciklik_mm=min_aciklik_mm, min_aciklik_mil=_mm_mil(min_aciklik_mm), min_aciklik_konum=min_aciklik_konum,
            min_kenar_mm=min_kenar_mm, yogunluk=yogunluk,
        ),
        delik=dict(
            toplam=len(tum_delik), pth=pth_say, npth=npth_say, via=via_say, slot=0,
            yogunluk_cm2=round(len(tum_delik) / max(alan_cm2, 0.01), 1) if alan_cm2 else 0.0,
            min_via_cap=min_via_cap, min_via_delik=min_via_delik, min_pth_delik=min_pth_delik,
            min_halka_mm=min_halka, en_boy_orani=en_boy,
            takim_sayisi=len(dagilim), dagilim=dagilim,
        ),
        parca=dict(
            toplam=len(T.parcalar), ust=ust_say, alt=alt_say, yuz_tipi=yuz_tipi,
            smd=smd_say, tht=tht_say, bga=bga_say, qfn=qfn_say, ince_adim=ince_adim_say,
            min_kilif=min_kilif, min_adim_mm=min_adim,
            lehim_noktasi=len([p for p in T.padler if p.ref]),
            bom_satir=len(bom), lcsc_basic=lcsc_basic, lcsc_extended=lcsc_ext, lcsc_kodsuz=lcsc_kodsuz,
            dnp=len(dis),
        ),
        maliyet=maliyet,
        panel_100=_panel_100(en, boy),
    )


def _maliyet_tetikleyicileri(en, boy, katman, min_iz, min_acik, min_via_delik, min_via_cap,
                             bga_say, ince_adim_say, ust_say, alt_say, lcsc_ext, B):
    out = []
    if en > 100.05 or boy > 100.05:
        out.append(dict(seviye="uyari", baslik="100 × 100 mm promosyon sınırı aşıldı",
                        detay=f"Kart {en:.1f} × {boy:.1f} mm; JLCPCB $2/$7 standart promosyon kapsamı dışına çıkar."))
    if katman > 2 and katman % 2 == 1:
        out.append(dict(seviye="hata", baslik=f"{katman} katman: tek sayı üretilmez",
                        detay="Katman sayısı 2, 4, 6 … çift sayıya tamamlanmalıdır."))
    if min_via_delik is not None and min_via_delik < 0.20 - 1e-4:
        out.append(dict(seviye="uyari", baslik=f"0,15 mm mikro via ({min_via_delik:.2f} mm)",
                        detay="JLCPCB'de 0,15 mm delik her çapta ek ücretlidir; mümkünse 0,20/0,45 mm veya 0,30/0,60 mm kullanın."))
    elif min_via_delik is not None and min_via_delik <= 0.25 + 1e-4 and min_via_cap is not None and min_via_cap < 0.45 - 1e-4:
        out.append(dict(seviye="uyari", baslik=f"Küçük via çapı ({min_via_cap:.2f}/{min_via_delik:.2f} mm)",
                        detay="0,20–0,25 mm delikte 0,45 mm altı via çapı JLCPCB'de ek ücret doğurur."))
    if min_iz is not None and min_iz < (0.09 if katman > 2 else 0.127) - 1e-4:
        out.append(dict(seviye="uyari", baslik=f"İnce iz ({min_iz:.3f} mm / {_mm_mil(min_iz)} mil)",
                        detay="Standart 5 mil (2K) veya 3,5 mil (4K+) sınırının altında özel proses / ek ücret gerekebilir."))
    if any(b.kod == "DFA-VIA-PAD" for b in B):
        out.append(dict(seviye="uyari", baslik="Via-in-pad (POFV) gereksinimi",
                        detay="SMD pad içindeki via'lar epoksi dolgu + kaplama (POFV) ek ücreti gerektirir."))
    if bga_say > 0 or ince_adim_say > 0:
        out.append(dict(seviye="bilgi", baslik=f"ENIG yüzey önerisi ({bga_say} BGA, {ince_adim_say} ince adım)",
                        detay="0,5 mm ve altı adımda düz lehim yüzeyi için HASL yerine ENIG seçilmelidir."))
    if ust_say > 0 and alt_say > 0:
        out.append(dict(seviye="bilgi", baslik=f"Çift yüzlü dizgi ({ust_say} üst, {alt_say} alt)",
                        detay="JLCPCB çift yüzlü PCBA için ek kurulum ve ikinci reflow ücreti uygular."))
    if lcsc_ext > 0:
        out.append(dict(seviye="bilgi", baslik=f"{lcsc_ext} Extended LCSC parçası (~${lcsc_ext * 3})",
                        detay="Her benzersiz Extended parça için JLCPCB $3 besleyici kurulum ücreti alır."))
    if any(b.kod == "DRC-YARIM-DELIK" for b in B):
        out.append(dict(seviye="uyari", baslik="Yarım delik (Castellated holes)",
                        detay="Kenarda yarım delik bulunan kartlar özel kesim / ek ücret gerektirir."))
    if any(b.kod == "DRC-ALTIN-PARMAK" for b in B):
        out.append(dict(seviye="uyari", baslik="Altın parmak (Gold fingers)",
                        detay="Kenar konnektör parmakları ENIG/sert altın ve kenar pahı (bevel) ek ücreti gerektirir."))
    return out


def gerber_hesapla(gs, B, K) -> dict:
    """Bağımsız Gerber setinden (PCB olmadan) Kart Özellikleri sözlüğü çıkarır."""
    x0, y0, x1, y1 = gs.kutu
    en, boy = round(x1 - x0, 2), round(y1 - y0, 2)
    alan_cm2 = round((en * boy) / 100.0, 2)
    delikler = [h for k in gs.katmanlar if k.tur == "delik" and k.delik for h in k.delik.delik]
    slotlar = [s for k in gs.katmanlar if k.tur == "delik" and k.delik for s in k.delik.slot]
    pth = [h for h in delikler if h[3]]
    npth = [h for h in delikler if not h[3]]
    min_d = round(min((h[2] for h in pth), default=0.0), 3) or None
    kal = float(K.get("dfm", {}).get("kart_kalinlik_mm", 1.6))
    dag = defaultdict(lambda: [0, 0])
    for _, _, d, pl in delikler:
        dag[round(d, 3)][0 if pl else 1] += 1
    dagilim = [dict(cap_mm=c, via=0, pth=a, npth=b, toplam=a + b, ek_ucret=(c < 0.20 - 1e-4 or c > 6.3))
               for c, (a, b) in sorted(dag.items())]
    yogunluk = []
    for k in gs.bakir:
        v = getattr(k, "_yogunluk", None)
        if v is not None:
            from .gerber import katman_adi
            yogunluk.append(dict(katman=katman_adi(k), yuzde=round(100.0 * v, 1)))
    maliyet = _maliyet_tetikleyicileri(
        en=en, boy=boy, katman=len(gs.bakir), min_iz=None, min_acik=None,
        min_via_delik=min_d, min_via_cap=None, bga_say=0, ince_adim_say=0,
        ust_say=0, alt_say=0, lcsc_ext=0, B=B,
    )
    return dict(
        hazirlik=_puan_ve_durum(B),
        geometri=dict(
            en_mm=en, boy_mm=boy, en_in=round(en / 25.4, 2), boy_in=round(boy / 25.4, 2),
            alan_cm2=alan_cm2, kalinlik_mm=kal,
            sekil="Karmaşık / Kesikli" if gs.kesikler else "Dikdörtgen / Standart",
            kesik_sayisi=len(gs.kesikler), katman_sayisi=len(gs.bakir),
            katmanlar=[k.dosya for k in gs.bakir],
        ),
        yigin=[],
        bakir=dict(min_iz_mm=None, min_iz_mil=None, min_iz_konum=None,
                   min_aciklik_mm=None, min_aciklik_mil=None, min_aciklik_konum=None,
                   min_kenar_mm=None, yogunluk=yogunluk),
        delik=dict(
            toplam=len(delikler), pth=len(pth), npth=len(npth), via=0, slot=len(slotlar),
            yogunluk_cm2=round(len(delikler) / max(alan_cm2, 0.01), 1) if alan_cm2 else 0.0,
            min_via_cap=None, min_via_delik=min_d, min_pth_delik=min_d,
            min_halka_mm=None, en_boy_orani=round(kal / min_d, 1) if min_d else None,
            takim_sayisi=len(dagilim), dagilim=dagilim,
        ),
        parca=None,
        maliyet=maliyet,
        panel_100=_panel_100(en, boy),
    )
