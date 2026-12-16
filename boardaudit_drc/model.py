"""Okuyuculardan bağımsız ortak tasarım modeli (birim: mm).

Altium ve KiCad okuyucuları dosyayı bu yapıya çevirir; denetimler yalnız bu yapıyı görür.
Koordinatlar kaynak aracın kendi koordinatlarıdır (Altium'da y yukarı, KiCad'de y aşağı),
böylece rapordaki konum araçta doğrudan aranabilir.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field


@dataclass
class Pad:
    ref: str | None          # sahip parça (serbest pad'lerde None)
    pin: str                 # pad / pin numarası
    net: str | None
    x: float
    y: float
    w: float                 # döndürülmemiş boy
    h: float
    rot: float               # derece
    yuz: str                 # 'T' üst, 'B' alt, '*' delikli (tüm katmanlar)
    delik: float = 0.0
    sekil: str = "dikdortgen"  # 'dikdortgen' | 'yuvarlak' (w != h ise oval)
    kaplamali: bool = True     # delikli pad'de PTH mi (False = NPTH)
    ic_w: float = 0.0          # delikli pad'in iç katmanlardaki boyu (Altium midsize; 0 = dış boyla aynı)
    ic_h: float = 0.0

    def kutu(self):
        """Döndürülmüş pad'in eksen hizalı sınır kutusu (x0, y0, x1, y1)."""
        a = math.radians(self.rot)
        c, s = abs(math.cos(a)), abs(math.sin(a))
        hw = (self.w * c + self.h * s) / 2
        hh = (self.w * s + self.h * c) / 2
        return (self.x - hw, self.y - hh, self.x + hw, self.y + hh)


def kutu_arasi(a, b):
    """İki eksen hizalı kutu arasındaki en kısa uzaklık (iç içeyse 0)."""
    dx = max(a[0] - b[2], b[0] - a[2], 0.0)
    dy = max(a[1] - b[3], b[1] - a[3], 0.0)
    return math.hypot(dx, dy)


@dataclass
class Parca:
    ref: str
    deger: str = ""          # Value / Comment
    kilif: str = ""          # footprint adı
    lib: str = ""            # kütüphane sembol adı (Altium LibReference / KiCad lib_id)
    aciklama: str = ""
    params: dict = field(default_factory=dict)
    x: float | None = None
    y: float | None = None
    rot: float = 0.0
    yuz: str = "T"
    pinler: dict = field(default_factory=dict)   # pin no -> pin adı (şematikten)
    sayfa: str = ""
    # pin no -> elektriksel tür (şematik sembolünden): giris cikis gc pasif guc_giris guc_cikis
    # acik_kollektor acik_emitor uc_durum belirsiz bagsiz
    pin_tur: dict = field(default_factory=dict)
    nc_pinler: set = field(default_factory=set)  # şematikte "bağlanmayacak" (No ERC / no_connect) işaretli pinler

    def param(self, *adlar, bos=("", "*", "-", "~", "n/a", "N/A")):
        low = {k.lower(): v for k, v in self.params.items()}
        for a in adlar:
            v = low.get(a.lower())
            if v is not None and v.strip() not in bos:
                return v.strip()
        return None

    def metin(self):
        """Parça hakkında bütün serbest metin (değer, kütüphane, açıklama, parametreler)."""
        return " ".join([self.deger, self.lib, self.aciklama, self.kilif] + [str(v) for v in self.params.values()])


@dataclass
class Iz:
    katman: str
    x1: float
    y1: float
    x2: float
    y2: float
    w: float
    net: str | None
    uzunluk: float = 0.0     # yaylar için gerçek yay boyu
    yol: list | None = None  # yaylar için ara noktalar [(x, y), ...] (DRC geometrisi)

    def noktalar(self):
        return self.yol or [(self.x1, self.y1), (self.x2, self.y2)]

    def __post_init__(self):
        if not self.uzunluk:
            self.uzunluk = math.hypot(self.x2 - self.x1, self.y2 - self.y1)


@dataclass
class Via:
    x: float
    y: float
    cap: float
    delik: float
    net: str | None


@dataclass
class Bolge:
    """Düzlem ya da dökülmüş bakır (yalnız referans düzlemi denetimi için)."""
    katman: str
    net: str | None
    nokta: list              # çokgen köşeleri; boş liste = katmanın tamamı (Altium iç düzlemi)
    delikler: list = field(default_factory=list)   # çokgendeki boşluklar
    dokum: bool = False      # bakır döküm / bölge (DRC'de bakır sayılır); False = iç düzlem tanımı


@dataclass
class Yazi:
    yuz: str                 # 'T' | 'B'
    x: float
    y: float
    yukseklik: float
    kalinlik: float
    metin: str
    rot: float = 0.0
    ayna: bool = False
    tur: str = "serbest"     # 'serbest' | 'designator' | 'comment'


@dataclass
class Tasarim:
    ad: str
    kaynak: str                                    # 'altium' | 'kicad'
    dosyalar: list = field(default_factory=list)
    parcalar: dict = field(default_factory=dict)   # ref -> Parca
    padler: list = field(default_factory=list)
    izler: list = field(default_factory=list)
    vialar: list = field(default_factory=list)
    bolgeler: list = field(default_factory=list)
    kenar: list = field(default_factory=list)      # dış hat parçaları [(x1, y1, x2, y2)]
    katmanlar: list = field(default_factory=list)  # bakır katmanlar yığın sırasıyla: [(ad, 'sinyal'|'duzlem')]
    ek_bakir: list = field(default_factory=list)   # footprint bakırı ve döküm izleri (Iz), yalnız DRC
    serigrafi: list = field(default_factory=list)  # (yuz, Iz) serigrafi çizgileri
    yazilar: list = field(default_factory=list)    # görünen serigrafi yazıları (Yazi)
    pcb_var: bool = False
    sch_var: bool = False
    y_yukari: bool = True
    notlar: list = field(default_factory=list)     # okuma sırasında çıkan uyarılar
    # katman yığını, üstten alta: [(bakır katman adı, bakır kalınlığı mm, altındaki dielektrik mm, Er)]
    yigin: list = field(default_factory=list)

    # ---- türetilmiş görünümler
    def netler(self):
        out = {}
        if self.pcb_var:
            for p in self.padler:
                if p.ref and p.net:
                    out.setdefault(p.net, []).append((p.ref, p.pin))
        else:
            out = dict(getattr(self, "_sch_netler", {}))
        return out

    def _pad_harita(self):
        onb = getattr(self, "_pad_onbellek", None)
        if onb is None or onb[0] != len(self.padler):
            harita = {}
            for p in self.padler:
                if p.ref:
                    harita.setdefault(p.ref, []).append(p)
            onb = (len(self.padler), harita)
            self._pad_onbellek = onb
        return onb[1]

    def pad_netleri(self, ref):
        if self.pcb_var:
            out = {}
            for p in self._pad_harita().get(ref, ()):
                if p.pin not in out or (out[p.pin] is None and p.net is not None):
                    out[p.pin] = p.net
            return out
        return dict(getattr(self, "_sch_pin_net", {}).get(ref, {}))

    def padleri(self, ref):
        return list(self._pad_harita().get(ref, ()))

    def kenar_kutusu(self):
        xs = [v for s in self.kenar for v in (s[0], s[2])]
        ys = [v for s in self.kenar for v in (s[1], s[3])]
        if not xs:
            xs = [v for p in self.padler for v in (p.kutu()[0], p.kutu()[2])] or [0, 1]
            ys = [v for p in self.padler for v in (p.kutu()[1], p.kutu()[3])] or [0, 1]
        return min(xs), min(ys), max(xs), max(ys)

    def kart_icinde(self, x, y):
        if not self.kenar:
            return True
        n = 0
        for x1, y1, x2, y2 in self.kenar:
            if (y1 > y) != (y2 > y):
                xi = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
                if xi > x:
                    n += 1
        return n % 2 == 1

    def kenara_uzaklik(self, x, y):
        best = float("inf")
        for x1, y1, x2, y2 in self.kenar:
            dx, dy = x2 - x1, y2 - y1
            L2 = dx * dx + dy * dy
            t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / L2))
            best = min(best, math.hypot(x - x1 - t * dx, y - y1 - t * dy))
        return best
