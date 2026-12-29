"""Denetimler. Her denetim (Tasarim, Baglam) alır ve Bulgu listesi döndürür.

Seviyeler: 'hata' (kurala aykırı, düzeltilmeli), 'uyari' (kurala yakın / gözden geçirilmeli),
'bilgi' (ölçüm ya da belirlenemeyen durum). Her bulgu kural sayfasındaki bölümü (§) gösterir.
"""
from __future__ import annotations

import math
import re
import traceback
from collections import defaultdict
from dataclasses import dataclass, field

from . import parcalar as PC
from .model import kutu_arasi


@dataclass
class Bulgu:
    seviye: str
    kod: str
    baslik: str
    detay: str
    kural: str
    refs: list = field(default_factory=list)
    net: str | None = None
    konum: list = field(default_factory=list)      # [(x, y, yuz)]
    olcum: str = ""

    def sozluk(self):
        return dict(seviye=self.seviye, kod=self.kod, baslik=self.baslik, detay=self.detay, kural=self.kural,
                    refs=self.refs, net=self.net, konum=[[round(x, 3), round(y, 3), s] for x, y, s in self.konum],
                    olcum=self.olcum)


class Baglam:
    def __init__(self, T, K):
        self.T, self.K = T, K
        self.netler = T.netler()
        self.sch_ad = self._sch_adlari()
        self.tur = {r: PC.tur(p) for r, p in T.parcalar.items()}
        self.V, self.regs = PC.gerilimleri_cikar(T, self.netler, K, self.sch_ad)
        self.iz = defaultdict(list)
        for i in T.izler:
            self.iz[i.net].append(i)
        self.via = defaultdict(list)
        for v in T.vialar:
            self.via[v.net].append(v)
        self.pad_net = defaultdict(list)
        for p in T.padler:
            self.pad_net[p.net].append(p)
        self.kristal_netleri = {}
        for r, t in self.tur.items():
            if t == "kristal":
                for pin, n in T.pad_netleri(r).items():
                    if n and not PC.gnd_mu(n):
                        self.kristal_netleri[n] = r
        self.rf_netleri = self._rf_netleri()
        self.kond = {r: PC.kondansator_bilgi(T.parcalar[r]) for r, t in self.tur.items() if t == "kondansator"}

    # ---- yardımcılar
    def _sch_adlari(self):
        """PCB net adı -> şematikteki adı (PCB'de NetC61_1 gibi otomatik ad kaldıysa; pad bazında çoğunluk)."""
        pin = getattr(self.T, "_sch_pin_net", {})
        if not (self.T.pcb_var and pin):
            return {}
        oy = defaultdict(lambda: defaultdict(int))
        for q in self.T.padler:
            s = pin.get(q.ref, {}).get(q.pin)
            if q.net and s and not s.startswith("N$"):
                oy[q.net][s] += 1
        return {n: max(v, key=v.get) for n, v in oy.items()}

    def adlar(self, net):
        """Netin bilinen bütün adları (PCB + şematik)."""
        a = [net] if net else []
        s = self.sch_ad.get(net)
        if s and s != net:
            a.append(s)
        return a

    def guc_mu(self, net):
        v = self.V.get(net)
        return bool(v) and v[1] > 0.5 and not PC.gnd_mu(net)

    def iz_boyu(self, net):
        return sum(i.uzunluk for i in self.iz.get(net, []))

    def konum(self, ref):
        p = self.T.parcalar.get(ref)
        if p is None or p.x is None:
            return []
        return [(p.x, p.y, p.yuz)]

    def iki_uc(self, ref):
        """2 pinli parçanın net çifti."""
        n = [x for x in self.T.pad_netleri(ref).values()]
        return n if len(n) == 2 else None

    def _rf_netleri(self):
        rf = self.K.get("rf", {})
        des = re.compile(rf.get("net_desen", r"^RF"), re.I)
        kon = re.compile(rf.get("konnektor_desen", r"U\.?FL|SMA"), re.I)
        har = re.compile(rf.get("haric_desen", r"$^"), re.I)
        def dc(n):
            if self.guc_mu(n) or PC.gnd_mu(n) or any(har.search(a) for a in self.adlar(n)):
                return True
            # entegrenin besleme / öngerilim pinine (VCC_RF, V_BCKP, LNA_EN ...) giden net RF değildir;
            # GND'ye >= 10 nF kondansatörle dekuple edilen düğüm de (bias-T besleme tarafı) DC'dir
            for r, pin in self.netler.get(n, []):
                if self.tur.get(r) == "kondansator":
                    uc = self.iki_uc(r)
                    v = PC.deger_ayir(self.T.parcalar[r].deger) or 0
                    if uc and any(PC.gnd_mu(x) for x in uc if x) and v >= 10e-9:
                        return True
                if self.tur.get(r) == "entegre":
                    ad = (self.T.parcalar[r].pinler.get(pin) or "").replace(" ", "")
                    if ad and (_BESLEME_PIN.match(ad) or har.search(ad)):
                        return True
            return False
        out = {n: "ad" if des.search(n) else f"şematik adı {self.sch_ad.get(n)}" for n in self.netler
               if n and any(des.search(a) for a in self.adlar(n)) and not dc(n)}
        for r, t in self.tur.items():
            p = self.T.parcalar[r]
            if t in ("konnektor", "diger") and kon.search(p.metin()):
                for n in self.T.pad_netleri(r).values():
                    if n and not dc(n):
                        out.setdefault(n, f"{r} konnektörü")
        # seri pasifler (eşleştirme ağı, DC blok, 0 Ω) üzerinden yayılım
        for _ in range(int(rf.get("yayilim_adim", 3))):
            yeni = {}
            for r, t in self.tur.items():
                if t not in ("kondansator", "direnc", "bobin", "ferrit"):
                    continue
                if t == "direnc" and (PC.deger_ayir(self.T.parcalar[r].deger) or 0) > 100:
                    continue          # öngerilim / bölücü dirençleri RF yolu değildir
                uc = self.iki_uc(r)
                if not uc or None in uc:
                    continue
                a, b = uc
                for x, y in ((a, b), (b, a)):
                    if x in out and y not in out and not dc(y):
                        yeni[y] = f"{r} üzerinden {x}"
            if not yeni:
                break
            out.update(yeni)
        return out


def _mst(noktalar):
    """Noktalar arası en kısa yayılan ağaç boyu (yönlendirilmemiş hat için alt sınır)."""
    if len(noktalar) < 2:
        return 0.0
    icinde = {0}
    d = {i: math.dist(noktalar[0], noktalar[i]) for i in range(1, len(noktalar))}
    top = 0.0
    while d:
        j = min(d, key=d.get)
        top += d.pop(j)
        for k in d:
            d[k] = min(d[k], math.dist(noktalar[j], noktalar[k]))
    return top


def _kisalt(liste, n=25):
    liste = list(liste)
    return ", ".join(liste[:n]) + (f" … (+{len(liste) - n})" if len(liste) > n else "")


# =========================================================================== PCB denetimleri
def kristal(T, C):
    K = C.K["kristal"]
    out = []
    for r, t in C.tur.items():
        if t != "kristal":
            continue
        p = T.parcalar[r]
        netler = sorted({n for n in T.pad_netleri(r).values() if n and not PC.gnd_mu(n)})
        for n in netler:
            iz = C.iz.get(n, [])
            vias = C.via.get(n, [])
            uclar = [q for q in C.pad_net.get(n, [])]
            if T.pcb_var and iz:
                L = C.iz_boyu(n)
                kat = sorted({i.katman for i in iz})
                konum = C.konum(r) + [(v.x, v.y, "via") for v in vias]
                if L > K["hat_max_mm"]:
                    out.append(Bulgu("hata" if L > 1.5 * K["hat_max_mm"] else "uyari", "PCB-KRISTAL-BOY", f"{r} kristal hattı uzun: {n}",
                                     f"{n} netinde toplam iz {L:.1f} mm (sınır {K['hat_max_mm']} mm), katman: {', '.join(kat)}.",
                                     "§5 Kristal hatları kısa ve via'sız", [r], n, konum, f"{L:.2f} mm"))
                else:
                    out.append(Bulgu("bilgi", "PCB-KRISTAL-BOY", f"{r} kristal hattı: {n}",
                                     f"Toplam iz {L:.1f} mm (sınır {K['hat_max_mm']} mm), katman: {', '.join(kat)}.",
                                     "§5 Kristal", [r], n, konum, f"{L:.2f} mm"))
                if len(vias) > K["via_max"]:
                    out.append(Bulgu("hata", "PCB-KRISTAL-VIA", f"{r} kristal hattında via: {n}",
                                     f"{n} netinde {len(vias)} via var; kristal hattı via'sız olmalı.",
                                     "§5 Kristal hatları kısa ve via'sız", [r], n,
                                     [(v.x, v.y, "via") for v in vias], f"{len(vias)} via"))
            elif T.pcb_var and len(uclar) >= 2:
                est = _mst([(q.x, q.y) for q in uclar])
                sev = "uyari" if est > K["hat_max_mm"] else "bilgi"
                out.append(Bulgu(sev, "PCB-KRISTAL-BOY", f"{r} kristal hattı yönlendirilmemiş: {n}",
                                 f"Pad'ler arası kuş uçuşu en kısa ağaç {est:.1f} mm (sınır {K['hat_max_mm']} mm). "
                                 "Yönlendirilmiş hat bundan kısa olamaz.",
                                 "§5 Kristal hatları kısa", [r], n, [(q.x, q.y, q.yuz) for q in uclar], f"≥ {est:.2f} mm"))
            # yük kondansatörleri
            for cr in sorted(x for x, _ in C.netler.get(n, []) if C.tur.get(x) == "kondansator"):
                uc = C.iki_uc(cr)
                if not uc or not any(PC.gnd_mu(x) for x in uc if x):
                    continue
                cp = T.parcalar[cr]
                if T.pcb_var and K.get("yuk_ayni_yuz") and cp.yuz != p.yuz:
                    out.append(Bulgu("uyari", "PCB-KRISTAL-YUZ", f"{cr} yük kondansatörü kristalden farklı yüzde",
                                     f"{r} {'üst' if p.yuz == 'T' else 'alt'} yüzde, {cr} {'üst' if cp.yuz == 'T' else 'alt'} yüzde.",
                                     "§4 Kristalin kondansatörleri kristalle aynı yüzde", [r, cr], n,
                                     C.konum(r) + C.konum(cr)))
                d = C.kond.get(cr, {}).get("dielektrik")
                izin = K.get("yuk_dielektrik", ["C0G"])
                if d and d not in izin:
                    out.append(Bulgu("hata", "SCH-KRISTAL-C0G", f"{cr} kristal yük kondansatörü {d}",
                                     f"{r} kristalinin yük kondansatörü {d}; {'/'.join(izin)} olmalı "
                                     "(X7R/X5R'nin kapasitesi sıcaklık ve gerilimle kayar, frekans kayar).",
                                     "§2 Parça seçimi", [cr, r], n, C.konum(cr), d))
                elif not d:
                    out.append(Bulgu("uyari", "SCH-KRISTAL-C0G", f"{cr} kristal yük kondansatörünün dielektriği belirsiz",
                                     f"{cr} ({cp.deger}) {r} kristalinde yük kondansatörü; dielektrik MPN/açıklamadan "
                                     "çıkarılamadı, C0G olduğu teyit edilmeli.", "§2 Parça seçimi", [cr, r], n, C.konum(cr)))
    return out


_BESLEME_PIN = re.compile(r"^(A|D|P|IO)?V(DD|CC|BAT|IN|DDA|DDIO|CAP|REF|BUS|CORE|SUP|S?IO|OUT|USB|33|18|12)\w*$|"
                          r"^(VDD|VCC|VBAT|VIN|PVIN|AVDD|DVDD|VREF)\w*|^\+?V$|^VS$|^SUPPLY|^PWR$", re.I)


def dekuplaj(T, C):
    if not T.pcb_var:
        return []
    K = C.K["dekuplaj"]
    haric = set(K.get("haric", []))
    out = []
    cap_padleri = defaultdict(list)      # net -> [(cref, pad)]
    for r, t in C.tur.items():
        if t != "kondansator":
            continue
        uc = C.iki_uc(r)
        if not uc or not any(PC.gnd_mu(x) for x in uc if x):
            continue
        for q in T.padleri(r):
            if q.net and not PC.gnd_mu(q.net):
                cap_padleri[q.net].append((r, q))
    for r, t in sorted(C.tur.items()):
        if t != "entegre" or r in haric:
            continue
        p = T.parcalar[r]
        gruplar = defaultdict(list)
        for q in T.padleri(r):
            if not q.net or PC.gnd_mu(q.net) or not C.guc_mu(q.net):
                continue
            ad = p.pinler.get(q.pin)
            if ad and not _BESLEME_PIN.match(ad.replace(" ", "")):
                continue
            if not ad and p.pinler:            # pin adı biliniyor ama bu pad için yok
                continue
            gruplar[q.net].append(q)
        for net, pads in gruplar.items():
            caps = cap_padleri.get(net, [])
            if not caps:
                out.append(Bulgu("uyari", "PCB-DEKUPLAJ-YOK", f"{r} {net} besleme pininde dekuplaj kondansatörü yok",
                                 f"{r} ({p.deger}) pin {', '.join(q.pin for q in pads)} {net} netinde; bu netle GND arasında "
                                 "hiç kondansatör bulunamadı.", "§5 Dekuplaj", [r], net, [(q.x, q.y, q.yuz) for q in pads]))
                continue
            kotu = []
            for q in pads:
                d, cr = min((kutu_arasi(q.kutu(), cq.kutu()), cr) for cr, cq in caps)
                if d > K["max_mm"]:
                    kotu.append((d, q, cr))
            if kotu:
                kotu.sort(key=lambda x: -x[0])
                d, q, cr = kotu[0]
                pin_ad = lambda q: f"{q.pin}" + (f" ({p.pinler[q.pin]})" if p.pinler.get(q.pin) else "")
                out.append(Bulgu("uyari", "PCB-DEKUPLAJ-UZAK", f"{r} {net}: bypass kondansatörü pine uzak",
                                 f"{len(kotu)}/{len(pads)} besleme pininde en yakın kondansatör {K['max_mm']} mm'den uzak. "
                                 f"En kötü: pin {pin_ad(q)} → {cr} {d:.2f} mm. Diğerleri: "
                                 + (_kisalt(f"pin {pin_ad(x[1])} → {x[2]} {x[0]:.2f} mm" for x in kotu[1:]) or "—"),
                                 "§5 Bypass kondansatörü beslediği pine yapışık", [r] + sorted({x[2] for x in kotu}), net,
                                 [(x[1].x, x[1].y, x[1].yuz) for x in kotu], f"{d:.2f} mm"))
    return out


def rf(T, C):
    if not T.pcb_var:
        return []
    K = C.K["rf"]
    out = []
    if not C.rf_netleri:
        return [Bulgu("bilgi", "PCB-RF", "RF neti bulunamadı",
                      "Ne net adından (rf.net_desen) ne de RF konnektöründen (rf.konnektor_desen) RF yolu çıkarılamadı.",
                      "§5 RF kuralları")]
    sira = [k for k, _ in T.katmanlar]
    tur_kat = dict(T.katmanlar)
    toplam_via = 0
    for n, neden in sorted(C.rf_netleri.items()):
        iz = C.iz.get(n, [])
        vias = C.via.get(n, [])
        toplam_via += len(vias)
        if len(vias) > K["via_max"]:
            out.append(Bulgu("uyari", "PCB-RF-VIA", f"RF yolunda via: {n}",
                             f"{n} ({neden}) netinde {len(vias)} via, iz boyu {C.iz_boyu(n):.1f} mm. RF yolu kısa ve az via'lı olmalı.",
                             "§5 RF kuralları", [], n, [(v.x, v.y, "via") for v in vias], f"{len(vias)} via"))
        if K.get("genislik_mm") and iz:
            dar = [i for i in iz if i.w + 1e-4 < K["genislik_mm"]]
            if dar:
                out.append(Bulgu("uyari", "PCB-RF-GENISLIK", f"RF izi empedans genişliğinden dar: {n}",
                                 f"{len(dar)} parça, toplam {sum(i.uzunluk for i in dar):.1f} mm, en dar {min(i.w for i in dar):.3f} mm "
                                 f"(hedef {K['genislik_mm']} mm).", "§5 Empedansa uygun genişlik", [], n,
                                 [((i.x1 + i.x2) / 2, (i.y1 + i.y2) / 2, i.katman) for i in dar[:8]]))
        if not K.get("gnd_referans"):
            continue
        sorunlu = defaultdict(float)
        yer = []
        for i in iz:
            if i.katman not in sira:
                continue
            k = sira.index(i.katman)
            komsu = [sira[j] for j in (k - 1, k + 1) if 0 <= j < len(sira)]
            mx, my = (i.x1 + i.x2) / 2, (i.y1 + i.y2) / 2
            for L in komsu:
                for b in T.bolgeler:
                    if b.katman != L or PC.gnd_mu(b.net or "GND"):
                        continue
                    if not b.nokta or _cokgen_icinde(mx, my, b.nokta):
                        sorunlu[f"{L}: {b.net}"] += i.uzunluk
                        yer.append((mx, my, i.katman))
                if tur_kat.get(L) == "sinyal":
                    for j in T.izler:
                        if j.katman != L or j.net == n or not j.net or PC.gnd_mu(j.net):
                            continue
                        if _seg_mesafe((i.x1, i.y1, i.x2, i.y2), (j.x1, j.y1, j.x2, j.y2)) < (i.w + j.w) / 2 + 0.2:
                            sorunlu[f"{L}: {j.net}"] += min(i.uzunluk, j.uzunluk)
                            yer.append((mx, my, i.katman))
        if sorunlu:
            guc = any(C.guc_mu(k.split(": ", 1)[1]) for k in sorunlu)
            out.append(Bulgu("hata" if guc else "uyari", "PCB-RF-REFERANS", f"RF izinin altında GND olmayan bakır: {n}",
                             "Komşu katmanda: " + _kisalt(f"{k} (~{v:.1f} mm)" for k, v in sorted(sorunlu.items())) +
                             ". RF izinin altında kesintisiz GND olmalı, altından güç hattı geçmemeli.",
                             "§5 RF kuralları", [], n, yer[:12]))
    out.append(Bulgu("bilgi", "PCB-RF", f"RF yolu: {len(C.rf_netleri)} net, {toplam_via} via",
                     _kisalt(f"{n} [{C.iz_boyu(n):.1f} mm, {len(C.via.get(n, []))} via]" for n in sorted(C.rf_netleri)),
                     "§5 RF kuralları", [], None, [], f"{toplam_via} via"))
    return out


def _cokgen_icinde(x, y, pts):
    n, ic = len(pts), False
    for k in range(n):
        (x1, y1), (x2, y2) = pts[k], pts[(k + 1) % n]
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            ic = not ic
    return ic


def _seg_mesafe(a, b):
    def nokta_seg(px, py, s):
        x1, y1, x2, y2 = s
        dx, dy = x2 - x1, y2 - y1
        L2 = dx * dx + dy * dy
        t = 0 if L2 == 0 else max(0, min(1, ((px - x1) * dx + (py - y1) * dy) / L2))
        return math.hypot(px - x1 - t * dx, py - y1 - t * dy)

    def kesisir(s, t):
        def ccw(A, B, C_):
            return (C_[1] - A[1]) * (B[0] - A[0]) > (B[1] - A[1]) * (C_[0] - A[0])
        A, B, C_, D = s[:2], s[2:], t[:2], t[2:]
        return ccw(A, C_, D) != ccw(B, C_, D) and ccw(A, B, C_) != ccw(A, B, D)
    if kesisir(a, b):
        return 0.0
    return min(nokta_seg(a[0], a[1], b), nokta_seg(a[2], a[3], b), nokta_seg(b[0], b[1], a), nokta_seg(b[2], b[3], a))


def iz_genisligi(T, C):
    if not T.pcb_var or not T.izler:
        return []
    K = C.K["iz"]
    out = []
    sinyal_dar = []
    for n, iz in C.iz.items():
        if not n:
            continue
        if PC.gnd_mu(n):
            continue                      # GND dökümle çözülür (§5 GND en son, dökümle)
        guc = C.guc_mu(n)
        sinir = K["guc_min_mm"] if guc else K["sinyal_min_mm"]
        dar = [i for i in iz if i.w + 1e-4 < sinir]
        L = sum(i.uzunluk for i in dar)
        if not dar or (guc and L <= 1.0):     # entegre pad'ine girerken kısa incelme olağan
            continue
        if not guc:
            sinyal_dar.append((n, dar, L))
            continue
        out.append(Bulgu("uyari", "PCB-IZ-GUC", f"Güç izi dar: {n}",
                         f"{len(dar)} parça, toplam {L:.1f} mm, en dar {min(i.w for i in dar):.3f} mm (sınır {sinir} mm).",
                         "§5 Güç izleri sinyalden kalın (0,4–0,5 mm)", [], n,
                         [((i.x1 + i.x2) / 2, (i.y1 + i.y2) / 2, i.katman) for i in sorted(dar, key=lambda i: i.w)[:8]],
                         f"{min(i.w for i in dar):.3f} mm"))
    if sinyal_dar:
        sinyal_dar.sort(key=lambda x: -x[2])
        enk = min(i.w for _, d, _ in sinyal_dar for i in d)
        out.append(Bulgu("uyari", "PCB-IZ-SINYAL", f"{len(sinyal_dar)} sinyal netinde iz {K['sinyal_min_mm']} mm'den dar",
                         f"En dar {enk:.3f} mm. Netler (dar kısım boyu): " +
                         _kisalt((f"{n} {L:.1f} mm" for n, _, L in sinyal_dar), 40),
                         "§5 Sinyal izi 0,2 mm", [], None,
                         [((i.x1 + i.x2) / 2, (i.y1 + i.y2) / 2, i.katman) for _, d, _ in sinyal_dar for i in d[:2]][:30],
                         f"{enk:.3f} mm"))
    V = C.K["via"]
    kucuk = [v for v in T.vialar if v.cap + 1e-4 < V["cap_min_mm"] or v.delik + 1e-4 < V["delik_min_mm"]]
    if kucuk:
        boy = sorted({(round(v.cap, 3), round(v.delik, 3)) for v in kucuk})
        out.append(Bulgu("uyari", "PCB-VIA-BOYUT", f"{len(kucuk)} via kural boyutundan küçük",
                         f"Kural {V['cap_min_mm']} / {V['delik_min_mm']} mm; bulunan boyutlar (çap/delik): "
                         + _kisalt(f"{a}/{b}" for a, b in boy), "§5 Via 0,5 / 0,25 mm", [], None,
                         [(v.x, v.y, "via") for v in kucuk[:12]]))
    return out


def usb(T, C):
    if not T.pcb_var or not T.izler:
        return []
    out = []
    adlar = set(C.iz)
    goruldu = set()
    for n in sorted(x for x in adlar if x):
        u = n.upper()
        for a, b in (("D+", "D-"), ("DP", "DN"), ("DP", "DM"), ("_P", "_N")):
            if a in u and "USB" in u or (a in ("D+",) and a in u):
                es = re.sub(r"(^|_)P($|_)", r"\1N\2", u) if a == "_P" else u.replace(a, b)
                es_ad = next((x for x in adlar if x and x.upper() == es), None)
                if es_ad and (n, es_ad) not in goruldu:
                    goruldu |= {(n, es_ad), (es_ad, n)}
                    L1, L2 = C.iz_boyu(n), C.iz_boyu(es_ad)
                    fark = abs(L1 - L2)
                    sev = "uyari" if fark > C.K["usb"]["uzunluk_farki_max_mm"] else "bilgi"
                    v1, v2 = len(C.via.get(n, [])), len(C.via.get(es_ad, []))
                    out.append(Bulgu(sev, "PCB-USB", f"USB çifti {n} / {es_ad}: boy farkı {fark:.2f} mm",
                                     f"{n} {L1:.1f} mm ({v1} via), {es_ad} {L2:.1f} mm ({v2} via). "
                                     f"Sınır {C.K['usb']['uzunluk_farki_max_mm']} mm.",
                                     "§5 Diferansiyel çiftler çift olarak ve düzgün kuplajla", [], n, [], f"{fark:.2f} mm"))
    return out


def yerlesim(T, C):
    if not T.pcb_var:
        return []
    K = C.K["yerlesim"]
    out = []
    tek = C.K["genel"].get("tek_yuz")
    disari, kenar, alt = [], [], []
    for r, p in sorted(T.parcalar.items()):
        pads = T.padleri(r)
        if not pads:
            continue
        t = C.tur[r]
        if T.kenar and any(not T.kart_icinde(q.x, q.y) for q in pads):
            disari.append(r)
            continue
        if T.kenar and t not in ("konnektor", "delik", "fiducial", "test", "diger"):
            d = min(T.kenara_uzaklik(*xy) - max(q.w, q.h) / 2 for q in pads for xy in [(q.x, q.y)])
            if d < K["parca_kenar_min_mm"] - 1e-3:
                kenar.append((r, d))
        if p.yuz == "B" and t not in ("delik", "fiducial", "test"):
            if tek or t in K.get("alt_yuz_yasak", []):
                alt.append(r)
    if disari:
        out.append(Bulgu("hata", "PCB-KART-DISI", f"{len(disari)} parça kart dış hattının dışında",
                         _kisalt(disari), "§4 Kart", disari, None, sum((C.konum(r) for r in disari), [])))
    for r, d in kenar:
        out.append(Bulgu("uyari", "PCB-KENAR", f"{r} kart kenarına çok yakın",
                         f"Pad kenarı dış hatta {max(d, 0):.2f} mm (sınır {K['parca_kenar_min_mm']} mm).",
                         "§4 Kart", [r], None, C.konum(r), f"{d:.2f} mm"))
    if alt:
        out.append(Bulgu("hata" if tek else "uyari", "PCB-ALT-YUZ",
                         "Tek yüzlü kartta alt yüzde parça" if tek else "Alt yüzde entegre / yüksek parça",
                         _kisalt(f"{r} ({T.parcalar[r].deger})" for r in alt),
                         "§4 Tek yüzlü kartta arka yüze hiçbir şey konmaz" if tek else
                         "§4 Çift yüzlü kartta entegreler ve yüksek parçalar üstte", alt, None,
                         sum((C.konum(r) for r in alt), [])))
    # MCU kenar mesafesi
    for r in _mcular(T, C):
        pads = T.padleri(r)
        if not pads or not T.kenar:
            continue
        d = min(T.kenara_uzaklik(q.x, q.y) - max(q.w, q.h) / 2 for q in pads)
        if d < K["mcu_kenar_min_mm"] - 1e-3:
            out.append(Bulgu("uyari", "PCB-MCU-KENAR", f"{r} işlemci kart kenarına yakın",
                             f"{T.parcalar[r].deger}: en yakın pad kenarı dış hatta {d:.2f} mm (sınır {K['mcu_kenar_min_mm']} mm).",
                             "§4 İşlemci kenara yapışmaz", [r], None, C.konum(r), f"{d:.2f} mm"))
    # montaj delikleri ve via çiti
    delikler = [q for q in T.padler if q.delik >= K["montaj_deligi_min_mm"] and (not q.net or PC.gnd_mu(q.net))]
    if delikler:
        gnd_via = [v for v in T.vialar if v.net and PC.gnd_mu(v.net)]
        if not T.vialar:
            out.append(Bulgu("bilgi", "PCB-DELIK-CIT", f"{len(delikler)} montaj deliği; kartta henüz via yok",
                             "Via çiti yönlendirmeden sonra denetlenir.", "§5 Vida deliklerine via çiti"))
        else:
            for q in delikler:
                R = q.delik / 2 + K["delik_cit_yaricap_mm"]
                n = sum(1 for v in gnd_via if math.hypot(v.x - q.x, v.y - q.y) <= R)
                if n < K["delik_cit_via_min"]:
                    out.append(Bulgu("uyari", "PCB-DELIK-CIT", f"Montaj deliği çevresinde GND via çiti eksik ({q.ref or 'serbest'})",
                                     f"Ø{q.delik:.2f} mm delik çevresinde {R:.1f} mm içinde {n} GND via "
                                     f"(en az {K['delik_cit_via_min']}).", "§5 Vida deliklerine via çiti",
                                     [q.ref] if q.ref else [], None, [(q.x, q.y, "*")], f"{n} via"))
    return out


def _mcular(T, C):
    out = []
    for r, t in C.tur.items():
        if t != "entegre":
            continue
        txt = T.parcalar[r].metin().upper()
        if re.search(r"STM32|ESP32|RP2040|ATMEGA|ATSAM|NRF5|GD32|PIC\d|MSP430|CH32|LPC\d|EFR32|RA[246]M", txt) \
                and not re.search(r"WROOM|WROVER|MINI-1|MODULE|MODÜL", txt):
            out.append(r)
    return out


def zorunlu(T, C):
    K = C.K["zorunlu"]
    out = []
    say = lambda tt: [r for r, t in C.tur.items() if t == tt]
    for tt, anahtar, ad, kural in (("fiducial", "fiducial_min", "fiducial", "§7 Fiducial (makine dizgisi)"),
                                   ("led", "led_min", "LED", "§7 Güç LED'i ve kullanıcı LED'i"),
                                   ("test", "test_noktasi_min", "test noktası", "§7 Test noktaları")):
        # serbest pad'in adı tek olmayabilir (hepsi "FID"): parçalar ada, serbest pad'ler adede göre sayılır
        n = len(say(tt)) if tt != "fiducial" else len(say(tt)) + sum(not p.ref for _, p in PC.fiducial_padleri(T, C.tur))
        if n < K[anahtar]:
            out.append(Bulgu("uyari", "GENEL-ZORUNLU", f"Kartta {ad} eksik: {n} adet (en az {K[anahtar]})",
                             f"Kural sayfası her kartta {ad} istiyor.", kural, olcum=str(n)))
    mcu = _mcular(T, C)
    if mcu:
        erisim = lambda n: any(C.tur.get(r) in ("konnektor", "test") for r, _ in C.netler.get(n, []))
        for desen, ad in ((K["swd_desen"], "SWD"), (K["uart_desen"], "UART")):
            netler = [n for n in C.netler if n and re.search(desen, n, re.I)]
            if not netler:
                out.append(Bulgu("uyari", "GENEL-DEBUG", f"{ad} hattı bulunamadı",
                                 f"MCU'lu kartta ({', '.join(mcu)}) {ad} bağlantısı olmalı; '{desen}' desenine uyan net yok.",
                                 "§7 Programlama ve debug: SWD ve UART"))
            elif not any(erisim(n) for n in netler):
                out.append(Bulgu("uyari", "GENEL-DEBUG", f"{ad} hattı bir konnektöre / test noktasına çıkmıyor",
                                 f"Netler: {_kisalt(netler, 8)}.", "§7 Programlama ve debug: SWD ve UART", [], netler[0]))
    return out


# =========================================================================== şematik / BOM denetimleri
def kondansator(T, C):
    K = C.K["kondansator"]
    out = []
    gerilimsiz = []
    for r in sorted(C.kond):
        b = C.kond[r]
        p = T.parcalar[r]
        netler = [n for n in T.pad_netleri(r).values() if n]
        bilinen = [C.V[n][1] for n in netler if n in C.V and not PC.gnd_mu(n)]
        vmax = max(bilinen) if bilinen and max(bilinen) > 0.5 else None
        d, va = b.get("dielektrik"), b.get("gerilim")
        if d in K.get("yasak_dielektrik", []):
            out.append(Bulgu("uyari", "SCH-DIELEKTRIK", f"{r} {d} dielektrik",
                             f"{r} ({p.deger}) {d}: kapasitesi sıcaklık ve DC gerilimle %80'e kadar düşer.",
                             "§2 Kaliteden ödün verilmez", [r], None, C.konum(r), d))
        rfn = [n for n in netler if n in C.rf_netleri]
        if rfn and b.get("deger") and b["deger"] < K["rf_c0g_max_pf"] * 1e-12 and d and d != "C0G":
            out.append(Bulgu("uyari", "SCH-RF-C0G", f"{r} RF yolunda {d}",
                             f"{r} ({p.deger}) RF yolunda ({rfn[0]}); {K['rf_c0g_max_pf']} pF altı RF kondansatörü C0G olmalı.",
                             "§5 RF kuralları", [r], rfn[0], C.konum(r), d))
        if vmax is None:
            continue
        if va is None:
            gerilimsiz.append(f"{r} ({p.deger}, {vmax:.2f} V)")
            continue
        if va < vmax:
            out.append(Bulgu("hata", "SCH-GERILIM", f"{r} anma gerilimi netin geriliminden düşük",
                             f"{r} ({p.deger}) {va:g} V; bağlı netin en yüksek gerilimi {vmax:.2f} V.",
                             "§2 Parça seçimi", [r], None, C.konum(r), f"{va:g} V < {vmax:.2f} V"))
        elif va < K["gerilim_pay"] * vmax:
            out.append(Bulgu("uyari", "SCH-GERILIM", f"{r} gerilim payı az",
                             f"{r} ({p.deger}) {va:g} V; net {vmax:.2f} V, önerilen en az {K['gerilim_pay']}× = {K['gerilim_pay'] * vmax:.1f} V.",
                             "§2 Parça seçimi", [r], None, C.konum(r), f"{va / vmax:.2f}×"))
        elif d in ("X5R", "X7R", "X6S", "X7S") and (b.get("deger") or 0) >= K["dc_bias_min_uf"] * 1e-6 \
                and va < K["dc_bias_pay"] * vmax:
            out.append(Bulgu("bilgi", "SCH-DC-BIAS", f"{r} DC bias kaybı olabilir",
                             f"{r} ({p.deger} {d} {va:g} V) {vmax:.2f} V altında çalışıyor; büyük değerli MLCC'de etkin kapasite "
                             "anma geriliminin yarısının üstünde belirgin düşer.", "§2 Kaliteden ödün verilmez", [r], None,
                             C.konum(r), f"{va / vmax:.2f}×"))
    if gerilimsiz:
        out.append(Bulgu("uyari", "SCH-GERILIM-BILINMIYOR", f"{len(gerilimsiz)} kondansatörün anma gerilimi belirlenemedi",
                         "MPN, açıklama ya da 'Voltage' parametresinde gerilim yok: " + _kisalt(gerilimsiz, 30),
                         "§3 Her parçada üretici ve üretici parça numarası", [x.split(" ")[0] for x in gerilimsiz]))
    return out


def ldo(T, C):
    K = C.K.get("ldo", {})
    out = []
    for r, g in sorted(C.regs.items()):
        p = T.parcalar[r]
        ozel = K.get(r, {}) if isinstance(K.get(r), dict) else {}
        if re.search(r"AMS1117|LM1117|LD1117|NCP1117", g["desen"]):
            pass   # yasak parça denetimi ayrıca bildirir
        gir, cik = g["rol"].get("giris"), g["rol"].get("cikis")
        vout = g.get("vout") or (C.V[cik][0] + C.V[cik][1]) / 2 if cik in C.V else g.get("vout")
        if not gir or gir not in C.V:
            out.append(Bulgu("uyari", "SCH-LDO", f"{r} giriş gerilimi çıkarılamadı",
                             f"{r} ({p.deger}) giriş neti {gir or '?'}; gerilimi net adından ya da kaynağından çıkarılamadı. "
                             "Kural dosyasında [[gerilim.net]] ile tanımlanabilir.", "§3 Regülatör hesapları", [r], gir,
                             C.konum(r)))
            continue
        if not vout:
            out.append(Bulgu("uyari", "SCH-LDO", f"{r} çıkış gerilimi belirlenemedi", f"{r} ({p.deger}).",
                             "§3 Regülatör hesapları", [r], cik, C.konum(r)))
            continue
        vin_min, vin_max, kaynak = C.V[gir]
        dusum = ozel.get("dusum_v", g["dusum"])
        akim = ozel.get("akim_a")
        if akim and "dusum_v" not in ozel:
            dusum = g["dusum"] * akim / g["akim"]
        akim_not = f"{akim * 1000:.0f} mA yükte (doğrusal ölçek)" if akim else f"{g['akim'] * 1000:.0f} mA'de ({g['not_']})"
        pay = vin_min - vout - dusum
        metin = (f"{r} ({p.deger}): giriş {gir} en düşük {vin_min:.2f} V [{kaynak}], çıkış {vout:.2f} V, "
                 f"düşüm {dusum:.2f} V {akim_not} → pay {pay:+.2f} V (en az {K.get('pay_min_v', 0.1)} V).")
        if pay < 0:
            out.append(Bulgu("hata", "SCH-LDO", f"{r} LDO düşüm payı yetersiz", metin +
                             f" Giriş {vout + dusum:.2f} V altına inince çıkış regülasyondan çıkar.",
                             "§3 Regülatör ve dönüştürücü devrelerinde hesaplar", [r], gir, C.konum(r), f"{pay:+.2f} V"))
        elif pay < K.get("pay_min_v", 0.1):
            out.append(Bulgu("uyari", "SCH-LDO", f"{r} LDO düşüm payı az", metin,
                             "§3 Regülatör hesapları", [r], gir, C.konum(r), f"{pay:+.2f} V"))
        else:
            out.append(Bulgu("bilgi", "SCH-LDO", f"{r} LDO düşüm payı yeterli", metin,
                             "§3 Regülatör hesapları", [r], gir, C.konum(r), f"{pay:+.2f} V"))
    # tabloda olmayan ama regülatöre benzeyen parçalar
    for r, t in sorted(C.tur.items()):
        if t == "entegre" and r not in C.regs and re.search(r"\bLDO\b|LINEAR REG|VOLTAGE REG", T.parcalar[r].metin().upper()):
            out.append(Bulgu("bilgi", "SCH-LDO", f"{r} regülatör düşüm tablosunda yok",
                             f"{T.parcalar[r].deger}: düşüm gerilimi bilinmediği için pay hesaplanmadı; "
                             f"[ldo.{r}] dusum_v ile verilebilir.", "§3 Regülatör hesapları", [r], None, C.konum(r)))
    return out


_PASIF = ("kondansator", "direnc", "bobin", "ferrit", "led", "diyot")


def kilif(T, C):
    K = C.K["kilif"]
    out = []
    yasak, led = [], []
    for r, t in sorted(C.tur.items()):
        if t not in _PASIF:
            continue
        p = T.parcalar[r]
        k = PC.kilif_kodu(p, C.kond.get(r))
        if k in K["yasak"]:
            yasak.append((r, k))
        if t == "led" and k and k not in K["led"]:
            led.append((r, k))
    if yasak:
        out.append(Bulgu("hata", "SCH-KILIF", f"{len(yasak)} pasif yasak kılıfta",
                         _kisalt(f"{r} ({k})" for r, k in yasak), "§2 En küçük pasif 0603; 0402 kullanılmaz",
                         [r for r, _ in yasak], None, sum((C.konum(r) for r, _ in yasak), [])))
    if led:
        out.append(Bulgu("uyari", "SCH-KILIF-LED", f"{len(led)} LED 0805 değil", _kisalt(f"{r} ({k})" for r, k in led),
                         "§2 LED 0805", [r for r, _ in led], None, sum((C.konum(r) for r, _ in led), [])))
    return out


def deger_serisi(T, C):
    seri = PC.E12 if C.K["deger"].get("seri", "E12") == "E12" else PC.E24
    out = []
    disi = []
    for r, t in sorted(C.tur.items()):
        if t not in ("direnc", "kondansator"):
            continue
        p = T.parcalar[r]
        v = PC.deger_ayir(p.deger)
        if v is None or v == 0:
            continue
        if not PC.seride_mi(v, seri):
            disi.append(f"{r} {p.deger}")
    if disi:
        out.append(Bulgu("uyari", "SCH-E12", f"{len(disi)} pasif {C.K['deger'].get('seri', 'E12')} serisinin dışında",
                         _kisalt(disi, 40) + ". Bölücü / filtre hesabı gerektiriyorsa bilinçli olabilir.",
                         "§2 Pasifler yaygın E12 değerlerinden", [x.split()[0] for x in disi]))
    return out


_PARAM = {
    "uretici": ("Manufacturer", "Manufacturer 1", "Manufacturer Name", "MFR", "Mfr", "Üretici", "Uretici"),
    "mpn": ("Manufacturer Part Number", "Manufacturer Part Number 1", "MPN", "Part Number", "MFR PN", "Mfr. Part #",
            "Manufacturer_Part_Number", "MP"),
    "lcsc": ("LCSC", "LCSC Part", "LCSC Part #", "LCSC Part Number", "LCSC#", "JLCPCB Part", "JLC", "LCSC_PART"),
}


def parametre(T, C):
    out = []
    zor = C.K["parametre"].get("zorunlu", [])
    eksik = defaultdict(list)
    for r, t in sorted(C.tur.items()):
        if t in ("fiducial", "test", "delik"):
            continue
        p = T.parcalar[r]
        if not p.params and not p.deger:
            continue
        for alan in zor:
            v = p.param(*_PARAM.get(alan, (alan,)))
            if alan == "lcsc" and not v:
                sup = p.param("Supplier 1", "Supplier")
                if sup and "LCSC" in sup.upper():
                    v = p.param("Supplier Part Number 1", "Supplier Part Number")
            if alan == "lcsc" and v and not re.match(r"^(?:LCSC[\s:#-]*)?C\d{3,9}$", v.strip(), re.I):
                v = None
            if not v:
                eksik[alan].append(r)
    adi = {"uretici": "üretici", "mpn": "üretici parça numarası", "lcsc": "LCSC kodu"}
    for alan, refs in eksik.items():
        out.append(Bulgu("uyari", "SCH-PARAMETRE", f"{len(refs)} parçada {adi.get(alan, alan)} eksik",
                         _kisalt(refs, 60), "§3 Her parçada üretici, üretici parça numarası ve LCSC kodu", refs))
    return out


def yasak_parca(T, C):
    out = []
    for anahtar, neden in C.K.get("yasak_parca", {}).items():
        des = re.compile(r"(?<![A-Z0-9])" + re.escape(anahtar.upper()))
        for r, p in sorted(T.parcalar.items()):
            if des.search(" ".join([p.deger, p.lib, p.aciklama, p.param("Manufacturer Part Number", "MPN") or ""]).upper()):
                out.append(Bulgu("hata", "SCH-YASAK", f"{r}: {anahtar}", f"{r} ({p.deger}). {neden}",
                                 "§2 Parça seçimi", [r], None, C.konum(r)))
    return out


def tutarlilik(T, C):
    if not (T.pcb_var and T.sch_var):
        return []
    pcb = {r for r, p in T.parcalar.items() if p.x is not None}
    sch = {r for r, p in T.parcalar.items() if p.pinler or p.params}
    mek = {r for r, t in C.tur.items() if t in ("fiducial", "delik")}
    yalniz_pcb = sorted(r for r in pcb - sch - mek if T.padleri(r))
    yalniz_sch = sorted(sch - pcb - mek)
    out = []
    if yalniz_pcb:
        out.append(Bulgu("uyari", "GENEL-ESLESME", f"{len(yalniz_pcb)} parça PCB'de var, şematikte yok",
                         _kisalt(yalniz_pcb) + ". Şematikten kaldırılmış ama PCB'ye aktarılmamış olabilir (ECO).",
                         "§9 Doğrulama", yalniz_pcb, None, sum((C.konum(r) for r in yalniz_pcb), [])))
    if yalniz_sch:
        out.append(Bulgu("uyari", "GENEL-ESLESME", f"{len(yalniz_sch)} parça şematikte var, PCB'de yok",
                         _kisalt(yalniz_sch) + ". PCB güncel değil ya da parça 'No BOM / PCB'ye aktarma' işaretli olabilir.",
                         "§9 Doğrulama", yalniz_sch))
    # Şematik ↔ PCB netlist farkı (ortak parçalarda pin eşdeğerliği)
    sch_pn = getattr(T, "_sch_pin_net", None)
    if sch_pn:
        ortak = pcb & sch
        sch_grup = defaultdict(list)
        for r in ortak:
            for pin, snet in sch_pn.get(r, {}).items():
                if snet and not snet.startswith("N$"):
                    sch_grup[snet].append((r, pin))
        pcb_pn = {r: T.pad_netleri(r) for r in ortak}
        farklar = []
        for snet, uclar in sorted(sch_grup.items()):
            pcb_uclar = [(r, pin, pcb_pn[r].get(pin)) for r, pin in uclar if pin in pcb_pn[r]]
            if len(pcb_uclar) < 2:
                continue
            dolu = {pn for _, _, pn in pcb_uclar if pn}
            bos = [(r, pin) for r, pin, pn in pcb_uclar if not pn]
            if len(dolu) > 1:
                farklar.append(f"{snet} → PCB'de bölünmüş ({', '.join(sorted(dolu)[:4])})")
            elif dolu and bos:
                farklar.append(f"{snet} → PCB'de kopuk pin ({', '.join(f'{r}.{p}' for r, p in bos[:4])})")
        if farklar:
            out.append(Bulgu("uyari", "GENEL-NETLIST-FARK",
                             f"Şematik ve PCB netlist'i arasında {len(farklar)} bağlantı farkı",
                             "; ".join(farklar[:10]) + ". Şematik değişiklikleri PCB'ye ECO ile aktarılmamış olabilir.",
                             "§9 Doğrulama"))
    return out


def yoksay_uygula(bulgular, K):
    """K['yoksay'] listesindeki kurallara uyan bulguları ayırır -> (kalan, [(bulgu, neden)])."""
    kurallar = K.get("yoksay") or []
    if not kurallar:
        return bulgular, []
    kalan, bastirilan = [], []
    for b in bulgular:
        eslesen = None
        for y in kurallar:
            if not isinstance(y, dict):
                continue
            if y.get("kod") and b.kod != y["kod"]:
                continue
            if y.get("net") and (b.net or "") != y["net"]:
                continue
            if y.get("ref") and y["ref"] not in (b.refs or ()):
                continue
            if y.get("baslik") and y["baslik"].lower() not in b.baslik.lower():
                continue
            if any(y.get(k) for k in ("kod", "net", "ref", "baslik")):
                eslesen = y.get("neden", "boardaudit.toml [[yoksay]]")
                break
        if eslesen is not None:
            bastirilan.append((b, eslesen))
        else:
            kalan.append(b)
    return kalan, bastirilan


DENETIMLER = [
    ("Kristal hatları", kristal), ("Dekuplaj", dekuplaj), ("RF yolu", rf), ("İz ve via boyutları", iz_genisligi),
    ("USB çifti", usb), ("Yerleşim", yerlesim), ("Zorunlu öğeler", zorunlu), ("Kondansatör gerilim/dielektrik", kondansator),
    ("LDO düşüm payı", ldo), ("Kılıf", kilif), ("Değer serisi", deger_serisi), ("Parça parametreleri", parametre),
    ("Yasak parçalar", yasak_parca), ("Şematik–PCB eşleşmesi", tutarlilik),
]


def calistir(T, K):
    from . import drc, inceleme, jlc, uretim  # Bulgu'yu bu modülden aldıkları için burada içe aktarılır
    C = Baglam(T, K)
    out = []
    ek = [("JLCPCB DRC", drc.denetle), ("Dizgi (DFA)", uretim.dfa), ("ERC", uretim.erc), ("SI / PI", uretim.si),
          ("JLC BOM / CPL", jlc.denetle), ("Empedans / farksal çift", inceleme.si),
          ("Tasarım incelemesi", inceleme.erc), ("Fiducial / test noktası", inceleme.dfa)]
    for ad, f in DENETIMLER + ek:
        try:
            out += f(T, C)
        except Exception as e:      # bir denetim çökerse rapor yine çıkar
            out.append(Bulgu("bilgi", "DENETIM-HATASI", f"'{ad}' denetimi çalışmadı", f"{e}\n{traceback.format_exc(limit=3)}",
                             "—"))
    sira = {"hata": 0, "uyari": 1, "bilgi": 2}
    out.sort(key=lambda b: (sira[b.seviye], b.kod, b.baslik))
    out, bastirilan = yoksay_uygula(out, K)
    C.yoksayilan = bastirilan
    return out, C
