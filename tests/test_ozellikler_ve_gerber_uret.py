"""v0.3 yeni özellik testleri:
- JLCDFM Kart Özellikleri (ozellikler.hesapla & ozellikler.gerber_hesapla)
- Yeni JLCDFM DRC/DFM/DFA denetimleri (DRC-ASILI-IZ, DRC-YARIM-DELIK, DRC-ALTIN-PARMAK,
  DFM-MASKE-ACIK-IZ, DFA-BGA, DFA-ASIMETRIK-PAD, DFA-PARCA-ARALIK, DFA-TEARDROP)
- Uygulama içi Gerber / Excellon / IPC-D-356 / JLCPCB ZIP üretimi (gerber_uret.uret)
  ve round-trip (gerber.set_oku -> gerber.denetle -> gerber_dfm.denetle + KiCad Y-down)
- Gerber XOR farkı (gerber.xor_karsilastir)
- Üretici kural profilleri (kurallar.PROFILLER)
- Web API uçları (/api/profiller, /api/gerber-uret, /api/gerber-zip, /api/gerber-xor) ve PDF rapor
"""
from __future__ import annotations

import datetime as dt
import io
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

KOK = Path(__file__).resolve().parent.parent
if str(KOK) not in sys.path:
    sys.path.insert(0, str(KOK))

from boardaudit_drc import (
    denetimler,
    gerber,
    gerber_dfm,
    gerber_uret,
    kicad,
    kurallar,
    ozellikler,
    rapor,
    uygulama,
)
from boardaudit_drc.model import Bolge, Iz, Pad, Parca, Tasarim, Via, Yazi


def _ornek_4katman_tasarim() -> Tasarim:
    """Sentetik ama eksiksiz 4 katmanlı Altium-tarzı (Y-yukarı) tasarım."""
    T = Tasarim(ad="TestKart4K", kaynak="altium", pcb_var=True, y_yukari=True)
    T.katmanlar = [
        ("Top", "sinyal"),
        ("GND", "duzlem"),
        ("PWR", "sinyal"),
        ("Bottom", "sinyal"),
    ]
    T.yigin = [
        ("Top", 0.035, 0.210, 4.05),
        ("GND", 0.0175, 1.065, 4.4),
        ("PWR", 0.0175, 0.210, 4.05),
        ("Bottom", 0.035, 0.0, 4.05),
    ]
    # 40 x 30 mm dikdörtgen dış hat
    T.kenar = [
        (0.0, 0.0, 40.0, 0.0),
        (40.0, 0.0, 40.0, 30.0),
        (40.0, 30.0, 0.0, 30.0),
        (0.0, 30.0, 0.0, 0.0),
    ]
    # İç düzlem net tanımı
    T.bolgeler.append(Bolge("GND", "GND", [(0.0, 0.0), (40.0, 0.0), (40.0, 30.0), (0.0, 30.0)], dokum=False))
    # Alt katmanda delikli bakır döküm
    T.bolgeler.append(
        Bolge(
            "Bottom",
            "GND",
            [(2.0, 2.0), (15.0, 2.0), (15.0, 12.0), (2.0, 12.0)],
            dokum=True,
            delikler=[[(6.0, 5.0), (9.0, 5.0), (9.0, 8.0), (6.0, 8.0)]],
        )
    )
    # Bileşenler: R1 (0603, üst), U1 (QFN termal pad'li, üst), J1 (PTH 2 pin), C1 (0603, alt)
    T.parcalar = {
        "R1": Parca(ref="R1", deger="10k", kilif="R_0603", yuz="T", x=10.0, y=20.0, rot=0.0,
                    params={"LCSC": "C25804"}),
        "U1": Parca(ref="U1", deger="REG3V3", kilif="QFN-16_EP", yuz="T", x=22.0, y=15.0, rot=0.0,
                    params={"LCSC": "C999999"}),
        "J1": Parca(ref="J1", deger="HDR2", kilif="PinHeader_1x02_P2.54mm", yuz="T", x=34.0, y=15.0),
        "C1": Parca(ref="C1", deger="100nF", kilif="C_0603", yuz="B", x=10.0, y=20.0, rot=0.0),
    }
    # Pad'ler: Pad(ref, pin, net, x, y, w, h, rot, yuz, delik=0, sekil='dikdortgen', kaplamali=True)
    T.padler = [
        # R1: 0603 iki pad
        Pad("R1", "1", "VCC", 9.2, 20.0, 0.8, 0.9, 0.0, "T", sekil="dikdortgen"),
        Pad("R1", "2", "SIG", 10.8, 20.0, 0.8, 0.9, 0.0, "T", sekil="dikdortgen"),
        # U1: eksen hizalı büyük termal pad (4x4 mm -> termal_pasta_bol ile 2x2 bölünür) + 45° döndürülmüş pad + oval pad
        Pad("U1", "EP", "GND", 22.0, 15.0, 4.0, 4.0, 0.0, "T", sekil="dikdortgen"),
        Pad("U1", "1", "SIG", 18.5, 20.0, 0.6, 1.0, 0.0, "T", sekil="yuvarlak"),
        Pad("U1", "2", "SIG", 26.0, 20.0, 0.8, 1.4, 45.0, "T", sekil="dikdortgen"),
        # J1: 2 PTH + 1 NPTH montaj deliği
        Pad("J1", "1", "VCC", 34.0, 13.73, 1.7, 1.7, 0.0, "*", delik=1.0, sekil="yuvarlak", kaplamali=True),
        Pad("J1", "2", "GND", 34.0, 16.27, 1.7, 1.7, 0.0, "*", delik=1.0, sekil="yuvarlak", kaplamali=True),
        Pad("H1", "1", None, 3.0, 27.0, 3.2, 3.2, 0.0, "*", delik=3.2, sekil="yuvarlak", kaplamali=False),
        # C1 alt yüz
        Pad("C1", "1", "VCC", 9.2, 20.0, 0.8, 0.9, 0.0, "B", sekil="dikdortgen"),
        Pad("C1", "2", "GND", 10.8, 20.0, 0.8, 0.9, 0.0, "B", sekil="dikdortgen"),
    ]
    # İzler: Iz(katman, x1, y1, x2, y2, w, net)
    # VCC üstte U1.EP (x=20..24, y=13..17) etrafından y=11.0 ile dolaşır; altta (9.2, 16.0) via'sına bağlanır
    T.izler = [
        Iz("Top", 10.8, 20.0, 18.5, 20.0, 0.25, "SIG"),
        Iz("Top", 18.5, 20.0, 26.0, 20.0, 0.25, "SIG"),
        Iz("Top", 9.2, 20.0, 9.2, 16.0, 0.40, "VCC"),
        Iz("Top", 9.2, 16.0, 9.2, 11.0, 0.40, "VCC"),
        Iz("Top", 9.2, 11.0, 34.0, 11.0, 0.40, "VCC"),
        Iz("Top", 34.0, 11.0, 34.0, 13.73, 0.40, "VCC"),
        Iz("Bottom", 9.2, 20.0, 9.2, 16.0, 0.30, "VCC"),
        Iz("Bottom", 10.8, 20.0, 10.8, 10.0, 0.30, "GND"),
    ]
    # Via'lar: Via(x, y, cap, delik, net)
    T.vialar = [
        Via(9.2, 16.0, 0.60, 0.30, "VCC"),
        Via(22.0, 15.0, 0.45, 0.20, "GND"),
        Via(10.8, 10.0, 0.60, 0.30, "GND"),
    ]
    # Serigrafi çizgi (yuz, Iz) + yazı Yazi(yuz, x, y, yukseklik, kalinlik, metin, rot=0.0)
    T.serigrafi = [("T", Iz("Silk", 8.5, 21.0, 11.5, 21.0, 0.15, None))]
    T.yazilar = [Yazi("T", 9.2, 21.3, 1.0, 0.15, "R1", rot=0.0)]
    return T


class TestKartOzellikleri(unittest.TestCase):
    def test_ozellikler_hesapla_tum_bolumleri_ve_paneli_doldurur(self):
        T = _ornek_4katman_tasarim()
        K = kurallar.yukle()
        B, C = denetimler.calistir(T, K)
        oz = ozellikler.hesapla(T, B, K, C)

        geo = oz["geometri"]
        self.assertAlmostEqual(geo["en_mm"], 40.0, places=1)
        self.assertAlmostEqual(geo["boy_mm"], 30.0, places=1)
        self.assertEqual(geo["katman_sayisi"], 4)
        self.assertAlmostEqual(geo["alan_cm2"], 12.0, places=1)
        self.assertEqual(geo["sekil"], "Dikdörtgen")

        # 40x30 mm kart 100x100 panele sığmalı (en az 2x3 = 6 adet)
        pn = oz["panel_100"]
        self.assertIsNotNone(pn)
        self.assertGreaterEqual(pn["adet"], 6)
        self.assertGreater(pn["verim_yuzde"], 50.0)

        # Bakır & delik metrikleri
        self.assertAlmostEqual(oz["bakir"]["min_iz_mm"], 0.25, places=3)
        self.assertEqual(oz["delik"]["via"], 3)
        self.assertEqual(oz["delik"]["pth"], 2)
        self.assertEqual(oz["delik"]["npth"], 1)
        self.assertAlmostEqual(oz["delik"]["min_via_delik"], 0.20, places=2)
        self.assertGreater(oz["delik"]["en_boy_orani"], 5.0)
        self.assertGreaterEqual(oz["delik"]["takim_sayisi"], 3)

        # Bileşen istatistikleri
        pr = oz["parca"]
        self.assertEqual(pr["toplam"], 4)
        self.assertEqual(pr["yuz_tipi"], "Çift yüz")
        self.assertEqual(pr["qfn"], 1)
        self.assertEqual(pr["tht"], 1)

        # Maliyet tetikleyicileri: çift yüzlü dizgi (ayrıca 0.20/0.45mm standart, 0.15mm olsa mikro via uyarısı)
        maliyet_baslik = " | ".join(m["baslik"] for m in oz["maliyet"])
        self.assertIn("Çift yüz", maliyet_baslik)
        self.assertIn("puan", oz["hazirlik"])

    def test_panel_100_sinir_ustunde_none_doner(self):
        self.assertIsNone(ozellikler._panel_100(120.0, 80.0))
        pn = ozellikler._panel_100(45.0, 45.0)
        self.assertIsNotNone(pn)
        self.assertEqual(pn["adet"], 4)

    def test_hazirlik_puani_cok_uyarida_sifira_cokmez(self):
        from boardaudit_drc.denetimler import Bulgu
        sadece_uyari = [Bulgu("uyari", "U", f"uyari {i}", "", "test") for i in range(40)]
        sonuc = ozellikler._puan_ve_durum(sadece_uyari)
        self.assertEqual(sonuc["durum"], "uyari")
        self.assertGreaterEqual(sonuc["puan"], 75)
        hatali = [Bulgu("hata", "H", f"hata {i}", "", "test") for i in range(3)] + sadece_uyari[:20]
        sonuc_h = ozellikler._puan_ve_durum(hatali)
        self.assertEqual(sonuc_h["durum"], "hata")
        self.assertGreater(sonuc_h["puan"], 20)
        self.assertLess(sonuc_h["puan"], 70)


class TestYeniJlcdfmDenetimleri(unittest.TestCase):
    def _temel_kart(self) -> Tasarim:
        T = Tasarim(ad="DfmTest", kaynak="altium", pcb_var=True, y_yukari=True)
        T.katmanlar = [("Top", "sinyal"), ("Bottom", "sinyal")]
        T.kenar = [(0, 0, 50, 0), (50, 0, 50, 40), (50, 40, 0, 40), (0, 40, 0, 0)]
        return T

    def test_drc_asili_iz_stub_yakalar_ve_t_kavsagini_es_gecer(self):
        T = self._temel_kart()
        T.padler = [
            Pad("R1", "1", "NET1", 10.0, 10.0, 1.0, 1.0, 0.0, "T"),
            Pad("R2", "1", "NET1", 20.0, 10.0, 1.0, 1.0, 0.0, "T"),
            Pad("R3", "1", "NET1", 15.0, 18.0, 1.0, 1.0, 0.0, "T"),
        ]
        # Bağlı T-kavşağı + bir asılı stub (25, 25 ucu boşta)
        T.izler = [
            Iz("Top", 10.0, 10.0, 20.0, 10.0, 0.25, "NET1"),
            Iz("Top", 15.0, 10.0, 15.0, 18.0, 0.25, "NET1"),  # T-kavşağı, iki ucu bağlı
            Iz("Top", 20.0, 10.0, 25.0, 25.0, 0.25, "NET1"),  # (25, 25) asılı uç!
        ]
        B, _ = denetimler.calistir(T, kurallar.yukle())
        asili = [b for b in B if b.kod == "DRC-ASILI-IZ"]
        self.assertEqual(len(asili), 1)
        self.assertEqual(asili[0].olcum, "1 uç")

    def test_drc_yarim_delik_ve_altin_parmak_yakalanir(self):
        T = self._temel_kart()
        # Kart sol kenarında (x=0) 2 adet küçük (0.4mm) yarım delik
        T.padler = [
            Pad("J1", "1", "VCC", 0.0, 10.0, 1.0, 1.0, 0.0, "*", delik=0.4, kaplamali=True),
            Pad("J1", "2", "GND", 0.0, 10.8, 1.0, 1.0, 0.0, "*", delik=0.4, kaplamali=True),
            # Alt kenarda (y=1.5) 4 adet uzun SMD altın parmak (0.8 x 3.0 mm)
            Pad("J2", "1", "D1", 20.0, 1.5, 0.8, 3.0, 0.0, "T"),
            Pad("J2", "2", "D2", 21.5, 1.5, 0.8, 3.0, 0.0, "T"),
            Pad("J2", "3", "D3", 23.0, 1.5, 0.8, 3.0, 0.0, "T"),
            Pad("J2", "4", "D4", 24.5, 1.5, 0.8, 3.0, 0.0, "T"),
        ]
        B, _ = denetimler.calistir(T, kurallar.yukle())
        kodlar = {b.kod: b for b in B}
        self.assertIn("DRC-YARIM-DELIK", kodlar)
        self.assertEqual(kodlar["DRC-YARIM-DELIK"].seviye, "uyari")
        self.assertIn("DRC-ALTIN-PARMAK", kodlar)

    def test_dfa_bga_asimetrik_pad_parca_aralik_ve_teardrop(self):
        T = self._temel_kart()
        # 1) İnce adımlı BGA (0.4 mm adım)
        T.parcalar["U_BGA"] = Parca("U_BGA", "MCU", "BGA-16_0.4mm", yuz="T", x=10.0, y=10.0)
        for r in range(4):
            for c in range(4):
                T.padler.append(
                    Pad("U_BGA", f"A{r*4+c+1}", f"N{r}_{c}", 9.0 + c * 0.4, 9.0 + r * 0.4, 0.22, 0.22, 0.0, "T", sekil="yuvarlak")
                )
        # 2) Asimetrik pad'li 0603 direnç (mezar taşı riski)
        T.parcalar["R_ASIM"] = Parca("R_ASIM", "10k", "R_0603", yuz="T", x=25.0, y=20.0)
        T.padler.append(Pad("R_ASIM", "1", "A", 24.2, 20.0, 0.8, 0.8, 0.0, "T"))
        T.padler.append(Pad("R_ASIM", "2", "B", 25.8, 20.0, 1.8, 1.8, 0.0, "T"))
        # 3) Çok yakın SMD parçalar (pad kutuları aralığı 0.05 mm < 0.15 mm)
        T.parcalar["R_Y1"] = Parca("R_Y1", "1k", "R_0603", yuz="T", x=35.0, y=20.0)
        T.padler.append(Pad("R_Y1", "1", "P1", 34.4, 20.0, 0.8, 0.8, 0.0, "T"))
        T.padler.append(Pad("R_Y1", "2", "P2", 35.6, 20.0, 0.8, 0.8, 0.0, "T"))
        T.parcalar["R_Y2"] = Parca("R_Y2", "1k", "R_0603", yuz="T", x=37.05, y=20.0)
        T.padler.append(Pad("R_Y2", "1", "P3", 36.45, 20.0, 0.8, 0.8, 0.0, "T"))
        T.padler.append(Pad("R_Y2", "2", "P4", 37.65, 20.0, 0.8, 0.8, 0.0, "T"))
        # 4) PTH pad'e ince (0.15 mm) iz girişi (teardrop uyarısı)
        T.parcalar["J_PTH"] = Parca("J_PTH", "HDR1", "PinHeader_1x01", yuz="T", x=42.0, y=30.0)
        T.padler.append(Pad("J_PTH", "1", "S1", 42.0, 30.0, 1.6, 1.6, 0.0, "*", delik=0.9, kaplamali=True))
        T.izler.append(Iz("Top", 38.0, 30.0, 42.0, 30.0, 0.15, "S1"))

        B, _ = denetimler.calistir(T, kurallar.yukle())
        kodlar = {b.kod for b in B}
        self.assertIn("DFA-BGA", kodlar)
        self.assertIn("DFA-ASIMETRIK-PAD", kodlar)
        self.assertIn("DFA-PARCA-ARALIK", kodlar)
        self.assertIn("DFA-TEARDROP", kodlar)

    def test_dfm_maske_acik_iz_yakalanir(self):
        # Basit bir Gerber setinde uzun bir iz üzerinde pad olmayan büyük maske açıklığı
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            (d / "kart.GKO").write_text(
                "%FSLAX46Y46*%\n%MOMM*%\n%ADD10C,0.1000*%\nD10*\n"
                "X0Y0D02*\nX20000000Y0D01*\nX20000000Y20000000D01*\nX0Y20000000D01*\nX0Y0D01*\nM02*\n",
                "utf-8",
            )
            (d / "kart.GTL").write_text(
                "%FSLAX46Y46*%\n%MOMM*%\n%ADD10C,0.2500*%\nD10*\n"
                "X2000000Y10000000D02*\nX18000000Y10000000D01*\nM02*\n",
                "utf-8",
            )
            # İzin ortasında büyük bir maske penceresi (flashed pad yok)
            (d / "kart.GTS").write_text(
                "%FSLAX46Y46*%\n%MOMM*%\n%ADD10R,4.0000X2.0000*%\nD10*\n"
                "X10000000Y10000000D03*\nM02*\n",
                "utf-8",
            )
            gs = gerber.set_oku(d)
            bulgular = gerber_dfm.denetle(gs, kurallar.yukle())
            self.assertTrue(any(b.kod == "DFM-MASKE-ACIK-IZ" for b in bulgular),
                            f"DFM-MASKE-ACIK-IZ bekleniyordu, gelenler: {[b.kod for b in bulgular]}")


class TestGerberUretVeXor(unittest.TestCase):
    def test_gerber_uret_4katman_round_trip_ve_ipc356_dogrulama(self):
        T = _ornek_4katman_tasarim()
        with tempfile.TemporaryDirectory() as td:
            hedef = Path(td) / "out_tented"
            ayar = gerber_uret.GerberAyar(
                maske_genisleme_mm=0.05,
                tented_via=True,
                pasta_daraltma_mm=-0.02,
                termal_pasta_bol=True,
                serigrafi_yazi=True,
                ipc_ekle=True,
            )
            res = gerber_uret.uret(T, hedef, ayar=ayar)
            self.assertEqual(res["motor"], "yerlesik")
            self.assertTrue(Path(res["zip"]).exists())

            # ZIP içeriğini kontrol et
            with zipfile.ZipFile(res["zip"]) as zf:
                isimler = set(zf.namelist())
            for uz in (".GTL", ".GBL", ".GP1", ".G1", ".GTS", ".GBS", ".GTP", ".GBP", ".GTO", ".GKO", ".DRL", ".ipc"):
                self.assertTrue(any(n.endswith(uz) for n in isimler), f"ZIP içinde {uz} eksik: {isimler}")

            # Termal pad (4x4 mm) bölündüğü için .GTP içinde 4 pencere + 4 diğer üst SMD = 8 flash olmalı
            gtp_metin = (hedef / "TestKart4K.GTP").read_text("utf-8")
            self.assertEqual(gtp_metin.count("D03*"), 8)

            # Tented via = True iken GTS'de via koordinatında (9.2, 16.0) flash olmamalı
            gts_tented = (hedef / "TestKart4K.GTS").read_text("utf-8")
            self.assertNotIn("X9200000Y16000000D03*", gts_tented)

            # Round-trip: gerber.set_oku -> gerber.denetle + gerber_dfm.denetle + ozellikler.gerber_hesapla
            gs = gerber.set_oku(hedef)
            self.assertIsNotNone(gs.ipc)
            self.assertAlmostEqual(gs.kutu[2] - gs.kutu[0], 40.0, delta=0.3)
            self.assertAlmostEqual(gs.kutu[3] - gs.kutu[1], 30.0, delta=0.3)

            K = kurallar.yukle()
            B = gerber.denetle(gs, T) + gerber_dfm.denetle(gs, K)
            kodlar = {b.kod for b in B}
            self.assertIn("DFM-IPC-OK", kodlar, f"IPC-D-356 öz-doğrulama geçmeliydi: {[(b.kod, b.baslik) for b in B]}")
            self.assertNotIn("DFM-IPC-KISA", kodlar)
            self.assertNotIn("DFM-IPC-ACIK", kodlar)

            oz_g = ozellikler.gerber_hesapla(gs, B, K)
            self.assertEqual(oz_g["geometri"]["katman_sayisi"], 4)
            self.assertGreaterEqual(oz_g["delik"]["toplam"], 5)

            # Tented via = False iken GTS'de via koordinatında flash OLMALI
            hedef_acik = Path(td) / "out_untented"
            gerber_uret.uret(T, hedef_acik, ayar=gerber_uret.GerberAyar(tented_via=False))
            gts_acik = (hedef_acik / "TestKart4K.GTS").read_text("utf-8")
            self.assertIn("X9200000Y16000000D03*", gts_acik)

    def test_gerber_uret_kicad_y_asagi_round_trip(self):
        kicad_klasor = KOK / "examples" / "kicad_sample"
        T, _ = uygulama.yukle(kicad_klasor)
        self.assertTrue(T.pcb_var)
        self.assertFalse(T.y_yukari)
        x0, y0, x1, y1 = T.kenar_kutusu()
        beklenen_en, beklenen_boy = x1 - x0, y1 - y0

        with tempfile.TemporaryDirectory() as td:
            res = gerber_uret.uret(T, Path(td) / "kicad_gerber")
            gs = gerber.set_oku(res["klasor"])
            self.assertAlmostEqual(gs.kutu[2] - gs.kutu[0], beklenen_en, delta=0.4)
            self.assertAlmostEqual(gs.kutu[3] - gs.kutu[1], beklenen_boy, delta=0.4)
            B = gerber.denetle(gs, T) + gerber_dfm.denetle(gs, kurallar.yukle())
            self.assertIsInstance(B, list)

    def test_gerber_xor_ayni_ve_farkli_setleri_ayirt_eder(self):
        T1 = _ornek_4katman_tasarim()
        T2 = _ornek_4katman_tasarim()
        T2.izler.append(Iz("Top", 5.0, 5.0, 20.0, 5.0, 0.50, "SIG"))

        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            r1 = gerber_uret.uret(T1, d / "g1")
            r2 = gerber_uret.uret(T2, d / "g2")
            gs1 = gerber.set_oku(r1["klasor"])
            gs2 = gerber.set_oku(r2["klasor"])

            # Aynı setle XOR -> %0 fark
            ayni = gerber.xor_karsilastir(gs1, gs1, d / "xor_ayni", uzun_kenar=400)
            self.assertTrue(all(k["fark_yuzde"] == 0.0 for k in ayni["katmanlar"]))

            # Ek iz olan setle XOR -> Üst bakır katmanda > %0 fark ve PNG üretilmiş olmalı
            farkli = gerber.xor_karsilastir(gs1, gs2, d / "xor_farkli", uzun_kenar=400)
            ust = next(k for k in farkli["katmanlar"] if "Üst bakır" in k["ad"])
            self.assertGreater(ust["fark_yuzde"], 0.0)
            self.assertGreater(ust["eklenen_px"], 0)
            self.assertTrue((d / "xor_farkli" / ust["png"]).exists())

    def test_gerber_xor_kayik_orijini_otomatik_hizalar(self):
        T1 = _ornek_4katman_tasarim()
        T2 = _ornek_4katman_tasarim()
        dx, dy = 50.0, 35.0
        T2.kenar = [(a + dx, b + dy, c + dx, d + dy) for a, b, c, d in T2.kenar]
        for b in T2.bolgeler:
            b.nokta = [(x + dx, y + dy) for x, y in b.nokta]
            b.delikler = [[(x + dx, y + dy) for x, y in h] for h in b.delikler]
        for p in T2.padler:
            p.x += dx
            p.y += dy
        for i in T2.izler:
            i.x1 += dx
            i.y1 += dy
            i.x2 += dx
            i.y2 += dy
        for v in T2.vialar:
            v.x += dx
            v.y += dy
        T2.serigrafi = [(y, Iz(i.katman, i.x1 + dx, i.y1 + dy, i.x2 + dx, i.y2 + dy, i.w, i.net))
                        for y, i in T2.serigrafi]
        for yz in T2.yazilar:
            yz.x += dx
            yz.y += dy

        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            r1 = gerber_uret.uret(T1, d / "g1")
            r2 = gerber_uret.uret(T2, d / "g2")
            res = gerber.xor_karsilastir(gerber.set_oku(r1["klasor"]), gerber.set_oku(r2["klasor"]),
                                         d / "xor_hiza", uzun_kenar=400)
            self.assertTrue(res["hizalandi"])
            self.assertAlmostEqual(res["ofset"][0], dx, delta=0.2)
            self.assertAlmostEqual(res["ofset"][1], dy, delta=0.2)
            ust = next(k for k in res["katmanlar"] if "Üst bakır" in k["ad"])
            self.assertLess(ust["fark_yuzde"], 1.0)


class TestProfillerRaporVeApi(unittest.TestCase):
    def test_kurallar_profiller_esikleri_uygular(self):
        self.assertIn("jlcpcb_standart", kurallar.PROFILLER)
        self.assertIn("atolye_cnc", kurallar.PROFILLER)
        k_cnc = kurallar.yukle(profil="atolye_cnc")
        k_has = kurallar.yukle(profil="jlcpcb_hassas")
        self.assertEqual(k_cnc["_profil"], "atolye_cnc")
        self.assertAlmostEqual(k_cnc["drc"]["iz_min_2k"], 0.30, places=3)
        self.assertAlmostEqual(k_cnc["drc"]["via_delik_min"], 0.60, places=3)
        self.assertAlmostEqual(k_has["drc"]["iz_min_ck"], 0.09, places=3)

    def test_html_rapor_pdf_yazdirma_ve_svg_cross_probing_ozellikleri(self):
        T = _ornek_4katman_tasarim()
        K = kurallar.yukle()
        B, C = denetimler.calistir(T, K)
        html = rapor.html_rapor(T, B, K, C, dt.datetime(2026, 4, 17, 12, 0))
        self.assertIn("@media print", html)
        self.assertIn("window.print()", html)
        self.assertIn("ozellik-kart", html)
        self.assertIn('data-net="SIG"', html)
        self.assertIn('data-ref="R1"', html)

    def test_api_profiller_gerber_uret_zip_ve_xor_uclari(self):
        class _SahteIstek:
            def __init__(self, path, method="GET", body=b"", headers=None):
                self.path = path
                self.command = method
                self.headers = {"Host": "127.0.0.1:8765", **(headers or {})}
                if body:
                    self.headers["Content-Length"] = str(len(body))
                self.rfile = io.BytesIO(body)
                self.wfile = io.BytesIO()
                self.status = None
                self.resp_headers = {}

            def send_response(self, code):
                self.status = code

            def send_header(self, k, v):
                self.resp_headers[k] = v

            def end_headers(self):
                pass

            def send_error(self, code, msg=""):
                self.status = code

        def _calistir(path, method="GET", payload=None, auth=True):
            hdr = {"X-BoardAudit": uygulama.ANAHTAR} if auth else {}
            body = json.dumps(payload).encode("utf-8") if payload is not None else b""
            ist = _SahteIstek(path, method=method, body=body, headers=hdr)
            h = uygulama.Isleyici.__new__(uygulama.Isleyici)
            h.path, h.command, h.headers, h.rfile, h.wfile = ist.path, ist.command, ist.headers, ist.rfile, ist.wfile
            h.send_response, h.send_header, h.end_headers, h.send_error = (
                ist.send_response, ist.send_header, ist.end_headers, ist.send_error
            )
            if method == "GET":
                h.do_GET()
            else:
                h.do_POST()
            return ist.status, ist.wfile.getvalue(), ist.resp_headers

        # 1) GET /api/profiller
        st, raw, _ = _calistir("/api/profiller")
        self.assertEqual(st, 200)
        profiller = json.loads(raw.decode("utf-8"))
        self.assertTrue(any(p["id"] == "jlcpcb_standart" for p in profiller))

        # 2) İzole çalışma klasöründe kart ekle + /api/gerber-uret + /api/gerber-zip + /api/gerber-xor
        kicad_klasor = KOK / "examples" / "kicad_sample"
        with tempfile.TemporaryDirectory() as td:
            kok = Path(td)
            with (
                mock.patch.object(uygulama, "KARTLAR", kok / "kartlar.toml"),
                mock.patch.object(uygulama, "RAPORLAR", kok / "raporlar"),
                mock.patch.object(uygulama, "GERBER", kok / "raporlar" / "gerber"),
            ):
                kid = uygulama.kart_ekle(str(kicad_klasor), ad="KiCadApi")

                st, raw, _ = _calistir(
                    "/api/gerber-uret",
                    method="POST",
                    payload={"id": kid, "ayar": {"tented_via": False, "maske_genisleme_mm": 0.06}},
                )
                self.assertEqual(st, 200, raw.decode("utf-8", errors="ignore"))
                veri = json.loads(raw.decode("utf-8"))
                self.assertIn("ozellikler", veri)
                self.assertIn("zip_url", veri)

                # Yetkisiz ZIP indirme -> 403
                st_y, _, _ = _calistir(f"/api/gerber-zip?id={kid}", auth=False)
                self.assertEqual(st_y, 403)

                # Yetkili ZIP indirme (?k=ANAHTAR) -> 200 ve geçerli ZIP
                st_z, zip_bytes, hdr_z = _calistir(
                    f"/api/gerber-zip?id={kid}&k={uygulama.ANAHTAR}", auth=False
                )
                self.assertEqual(st_z, 200)
                self.assertIn("application/zip", hdr_z.get("Content-Type", ""))
                with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
                    self.assertGreater(len(zf.namelist()), 5)

                # XOR (kendi ürettiği klasörle kendini karşılaştır -> %0 fark)
                klasor_u = veri["uretim"]["klasor"]
                st_x, raw_x, _ = _calistir(
                    "/api/gerber-xor",
                    method="POST",
                    payload={"id": kid, "yol_a": klasor_u, "yol_b": klasor_u},
                )
                self.assertEqual(st_x, 200, raw_x.decode("utf-8", errors="ignore"))
                xveri = json.loads(raw_x.decode("utf-8"))
                self.assertTrue(len(xveri["katmanlar"]) >= 2)
                self.assertTrue(all(k["fark_yuzde"] == 0.0 for k in xveri["katmanlar"]))

                # 3) GET /api/ayarlar + POST /api/ayarlar (genel & kart) + POST /api/yoksay/sil
                kullanici_toml = kok / "kullanici_kurallar.toml"
                with mock.patch.object(kurallar, "KULLANICI_AYARLARI", kullanici_toml):
                    st_a, raw_a, _ = _calistir(f"/api/ayarlar?id={kid}")
                    self.assertEqual(st_a, 200)
                    ay = json.loads(raw_a.decode("utf-8"))
                    self.assertGreaterEqual(len(ay["sema"]), 6)
                    self.assertIn("gerber", ay["degerler"])

                    # Genel ayarı değiştir ve kaydet
                    yeni_k = ay["degerler"]
                    yeni_k["drc"]["kenar"] = 0.42
                    yeni_k["gerber"]["tented_via"] = False
                    st_k, _, _ = _calistir("/api/ayarlar", method="POST",
                                          payload={"kapsam": "genel", "kurallar": yeni_k})
                    self.assertEqual(st_k, 200)
                    self.assertTrue(kullanici_toml.exists())
                    k_yuk = kurallar.yukle()
                    self.assertAlmostEqual(k_yuk["drc"]["kenar"], 0.42, places=3)
                    self.assertFalse(k_yuk["gerber"]["tented_via"])

                    # Sıfırla -> dosya silinir
                    st_s, _, _ = _calistir("/api/ayarlar", method="POST",
                                          payload={"kapsam": "genel", "sifirla": True})
                    self.assertEqual(st_s, 200)
                    self.assertFalse(kullanici_toml.exists())

                # 4) POST /api/yukle (tarayıcıdan .kicad_pcb yükleme + yoksay ekle/sil)
                import base64
                pcb_dosya = kicad_klasor / "kicad_sample.kicad_pcb"
                b64 = base64.b64encode(pcb_dosya.read_bytes()).decode("ascii")
                st_u, raw_u, _ = _calistir(
                    "/api/yukle",
                    method="POST",
                    payload={"ad": "TarayiciKart", "dosyalar": [{"ad": pcb_dosya.name, "veri": b64}]},
                )
                self.assertEqual(st_u, 200, raw_u.decode("utf-8", errors="ignore"))
                uy = json.loads(raw_u.decode("utf-8"))
                self.assertEqual(uy["tur"], "kart")
                uid = uy["id"]

                # İstisna ekle ve /api/yoksay/sil ile geri al
                st_ye, _, _ = _calistir("/api/yoksay", method="POST",
                                       payload={"id": uid, "kod": "DRC-KENAR", "net": "GND", "neden": "test"})
                self.assertEqual(st_ye, 200)
                st_ys, _, _ = _calistir("/api/yoksay/sil", method="POST", payload={"id": uid, "indeks": 0})
                self.assertEqual(st_ys, 200)

    def test_kurallar_toml_yaz_round_trip(self):
        import tomllib
        veri = {
            "genel": {"tek_yuz": True},
            "drc": {"iz_min_2k": 0.127, "kenar": 0.25},
            "kilif": {"yasak": ["0402", "0201"]},
            "yasak_parca": {"AMS1117": "LDO tercih et", "ICM-20948": "NRND"},
            "cpl": {"ofset": {"SOT-23": 180}},
            "gerilim": {"net": [{"desen": "^3V3$", "min": 3.1, "max": 3.5, "aciklama": "3V3 rayı"}]},
            "yoksay": [{"kod": "DRC-KENAR", "net": "GND", "neden": "bilinçli"}],
        }
        metin = kurallar.toml_yaz(veri)
        okunan = tomllib.loads(metin)
        self.assertEqual(okunan["genel"]["tek_yuz"], True)
        self.assertAlmostEqual(okunan["drc"]["iz_min_2k"], 0.127, places=4)
        self.assertEqual(okunan["yasak_parca"]["ICM-20948"], "NRND")
        self.assertEqual(okunan["cpl"]["ofset"]["SOT-23"], 180)
        self.assertEqual(okunan["gerilim"]["net"][0]["desen"], "^3V3$")
        self.assertEqual(okunan["yoksay"][0]["kod"], "DRC-KENAR")


if __name__ == "__main__":
    unittest.main(verbosity=2)
