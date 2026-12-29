"""BoardAudit-DRC yeni özellikler birim ve entegrasyon testleri.

Çalıştırma:
    python -m unittest discover -s tests -v
"""
from __future__ import annotations

import io
import json
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

KOK = Path(__file__).resolve().parent.parent
if str(KOK) not in sys.path:
    sys.path.insert(0, str(KOK))

from boardaudit_drc import (
    __main__ as cli,
    denetimler,
    gerber,
    gerber_dfm,
    inceleme,
    ipc356,
    jlc,
    kicad,
    kurallar,
    lcsc,
    parcalar,
    rapor,
    uretim,
    uygulama,
)
from boardaudit_drc.model import Bolge, Iz, Pad, Parca, Tasarim, Via, Yazi


def _kurallar():
    return kurallar.yukle(kural_yolu=Path("__olmayan_kural__.md"))


class TestYoksayVeRevizyonFarki(unittest.TestCase):
    def test_yoksay_kurallari_eslesen_bulguyu_bastirir_ve_kaydeder(self):
        # Arrange
        K = _kurallar()
        K["yoksay"] = [{"kod": "DRC-KENAR", "net": "GND", "neden": "Kenara kadar GND bilinçli"}]
        b1 = denetimler.Bulgu("hata", "DRC-KENAR", "Kenar yakın", "", "JLC", net="GND")
        b2 = denetimler.Bulgu("hata", "DRC-KISA", "Kısa devre", "", "JLC", net="+3V3")

        # Act
        kalan, bastirilan = denetimler.yoksay_uygula([b1, b2], K)

        # Assert
        self.assertEqual([b.kod for b in kalan], ["DRC-KISA"])
        self.assertEqual(len(bastirilan), 1)
        self.assertEqual(bastirilan[0][1], "Kenara kadar GND bilinçli")

    def test_uygulama_yoksay_ekle_gecerli_toml_yazar(self):
        # Arrange
        with tempfile.TemporaryDirectory() as td:
            proje_dir = Path(td) / "proje"
            proje_dir.mkdir()
            prj = proje_dir / "Kart.PrjPcb"
            prj.write_text("", "utf-8")
            kartlar_toml = Path(td) / "kartlar.toml"
            kartlar_toml.write_text(f"[[kart]]\nad = 'Kart'\nyol = '{prj}'\n", "utf-8")

            # Act
            with mock.patch.object(uygulama, "KARTLAR", kartlar_toml):
                yazilan = uygulama.yoksay_ekle("kart", kod="DRC-KENAR", net="GND", neden="Test istisnası")
                veri = tomllib.loads(Path(yazilan).read_text("utf-8"))

            # Assert
            self.assertEqual(len(veri["yoksay"]), 1)
            self.assertEqual(veri["yoksay"][0]["kod"], "DRC-KENAR")
            self.assertEqual(veri["yoksay"][0]["neden"], "Test istisnası")

    def test_fark_hesapla_yeni_ve_cozulen_bulgulari_ayirir(self):
        # Arrange
        eski = {
            "zaman": "2026-12-12T10:00:00",
            "bulgular": [
                {"kod": "DRC-KISA", "seviye": "hata", "net": "+3V3", "refs": ["U1"], "baslik": "Kısa devre"},
                {"kod": "SCH-KILIF", "seviye": "hata", "net": None, "refs": ["C1"], "baslik": "0402"},
            ],
        }
        yeni = {
            "zaman": "2026-12-12T11:00:00",
            "bulgular": [
                {"kod": "SCH-KILIF", "seviye": "hata", "net": None, "refs": ["C1"], "baslik": "0402"},
                {"kod": "ERC-USBC-CC", "seviye": "uyari", "net": None, "refs": ["J1"], "baslik": "CC eksik"},
            ],
        }

        # Act
        fk = rapor.fark_hesapla(eski, yeni)

        # Assert
        self.assertEqual([b["kod"] for b in fk["yeni"]], ["ERC-USBC-CC"])
        self.assertEqual([b["kod"] for b in fk["cozulen"]], ["DRC-KISA"])
        self.assertEqual(fk["degismeyen"], 1)


class TestKicadStackupVeCli(unittest.TestCase):
    def test_kicad_stackup_4_katmanli_yigini_okur(self):
        # Arrange
        pcb = (
            '(kicad_pcb (version 20240108)\n'
            '  (layers (0 "F.Cu" signal) (1 "In1.Cu" power) (2 "In2.Cu" power) (31 "B.Cu" signal))\n'
            '  (setup (stackup\n'
            '    (layer "F.Cu" (type "copper") (thickness 0.035))\n'
            '    (layer "dielectric 1" (type "prepreg") (thickness 0.21) (epsilon_r 4.4))\n'
            '    (layer "In1.Cu" (type "copper") (thickness 0.0175))\n'
            '    (layer "dielectric 2" (type "core") (thickness 1.065) (epsilon_r 4.6))\n'
            '    (layer "In2.Cu" (type "copper") (thickness 0.0175))\n'
            '    (layer "dielectric 3" (type "prepreg") (thickness 0.21) (epsilon_r 4.4))\n'
            '    (layer "B.Cu" (type "copper") (thickness 0.035))\n'
            '  ))\n'
            ')\n'
        )
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "yigin.kicad_pcb"
            p.write_text(pcb, "utf-8")
            T = Tasarim(ad="yigin", kaynak="kicad")

            # Act
            kicad.pcb_oku(p, T)

            # Assert
            self.assertEqual(len(T.yigin), 4)
            self.assertEqual(T.yigin[0][0], "F.Cu")
            self.assertAlmostEqual(T.yigin[0][2], 0.21, places=3)
            self.assertAlmostEqual(T.yigin[0][3], 4.4, places=2)

    def test_cli_json_markdown_ve_hata_cikis_kodu(self):
        # Arrange
        ornek = KOK / "examples" / "kicad_sample" / "kicad_sample.kicad_pcb"
        with tempfile.TemporaryDirectory() as td:
            buf_json = io.StringIO()
            buf_md = io.StringIO()

            # Act
            with mock.patch.object(sys, "stdout", buf_json):
                kod_j = cli.main([str(ornek), "--cikti", td, "--acma", "--json", "--hata-varsa-cik"])
            with mock.patch.object(sys, "stdout", buf_md):
                kod_m = cli.main([str(ornek), "--cikti", td, "--acma", "--markdown"])

            # Assert
            self.assertEqual(kod_j, 2)
            self.assertEqual(kod_m, 0)
            veri = json.loads(buf_json.getvalue())
            self.assertGreater(veri["ozet"]["hata"], 0)
            self.assertIn("## BoardAudit-DRC —", buf_md.getvalue())


class TestRfCpwgVeYeniErcDfa(unittest.TestCase):
    def test_cpwg_ve_hammerstad_jensen_fiziksel_deger_uretir(self):
        # Arrange & Act
        z_cpwg = inceleme._z0_cpwg(0.35, 0.20, 0.21, 0.035, 4.4)
        z_genis = inceleme._z0_mikroserit(3.0, 0.21, 0.035, 4.4)

        # Assert
        self.assertIsNotNone(z_cpwg)
        self.assertTrue(42.0 < z_cpwg < 54.0, z_cpwg)
        self.assertIsNotNone(z_genis)
        self.assertTrue(5.0 < z_genis < 20.0, z_genis)

    def test_si_cpwg_ve_rf_via_dikisi_raporlar(self):
        # Arrange
        K = _kurallar()
        T = Tasarim(ad="rf", kaynak="altium", pcb_var=True, katmanlar=[("Top", "sinyal"), ("Bottom", "sinyal")])
        T.yigin = [("Top", 0.035, 0.21, 4.4), ("Bottom", 0.035, 0.0, 4.4)]
        T.izler.append(Iz("Top", 0, 10, 20, 10, 0.35, "RF_ANT"))
        T.bolgeler.append(Bolge("Top", "GND", [(0, 10.375), (20, 10.375), (20, 15), (0, 15)], dokum=True))
        T.padler.append(Pad("J1", "1", "RF_ANT", 0, 10, 0.6, 0.6, 0, "T"))
        T.parcalar["J1"] = Parca("J1", "SMA", x=0, y=10)
        C = denetimler.Baglam(T, K)

        # Act
        bulgular = inceleme.si(T, C)
        kodlar = {b.kod for b in bulgular}

        # Assert
        self.assertIn("SI-EMPEDANS", kodlar)
        self.assertIn("SI-RF-VIA-DIKIS", kodlar)
        emp = next(b for b in bulgular if b.kod == "SI-EMPEDANS")
        self.assertIn("CPWG", emp.detay)

    def test_erc_usbc_cc_paylasimli_ve_eksik_pulldown_yakalar(self):
        # Arrange
        K = _kurallar()
        T = Tasarim(ad="usbc", kaynak="altium", pcb_var=True, katmanlar=[("Top", "sinyal"), ("Bottom", "sinyal")])
        T.parcalar["J1"] = Parca("J1", "USB-C", pinler={"A5": "CC1", "B5": "CC2", "A6": "DP1"})
        T.parcalar["J2"] = Parca("J2", "USB-C", pinler={"A5": "CC1", "B5": "CC2"})
        p = lambda r, pin, net: Pad(r, pin, net, 0, 0, 0.5, 0.5, 0, "T")
        # J1: CC1 ve CC2 aynı nete kısa (hata); J2: CC1/CC2 5.1k yok (uyarı); DP1'de ESD yok (bilgi)
        T.padler += [
            p("J1", "A5", "CC_ORTAK"), p("J1", "B5", "CC_ORTAK"), p("J1", "A6", "USB_DP"),
            p("J2", "A5", "J2_CC1"), p("J2", "B5", "J2_CC2"),
        ]
        C = denetimler.Baglam(T, K)

        # Act
        bulgular = inceleme.erc(T, C)

        # Assert
        self.assertTrue(any(b.kod == "ERC-USBC-CC" and b.seviye == "hata" and "J1" in b.refs for b in bulgular))
        self.assertTrue(any(b.kod == "ERC-USBC-CC" and b.seviye == "uyari" and "J2" in b.refs for b in bulgular))
        self.assertTrue(any(b.kod == "ERC-ESD" for b in bulgular))

    def test_erc_mcu_vcap_vdda_ve_si_hot_loop(self):
        # Arrange
        K = _kurallar()
        T = Tasarim(ad="mcu", kaynak="altium", pcb_var=True, katmanlar=[("Top", "sinyal"), ("Bottom", "sinyal")])
        T.parcalar["U1"] = Parca("U1", "STM32H753", pinler={"1": "VCAP1", "2": "VDDA"})
        T.parcalar["U2"] = Parca("U2", "TPS63802", pinler={"1": "PVIN", "2": "SW"})
        T.parcalar["C1"] = Parca("C1", "10uF")
        T.padler += [
            Pad("U1", "1", "VCAP1", 0, 0, 0.5, 0.5, 0, "T"),
            Pad("U1", "2", "VDDA", 1, 0, 0.5, 0.5, 0, "T"),
            Pad("U2", "1", "+5V", 10, 10, 0.5, 0.5, 0, "T"),
            Pad("U2", "2", "SW1", 11, 10, 0.5, 0.5, 0, "T"),
            Pad("C1", "1", "+5V", 25, 10, 0.5, 0.5, 0, "T"),   # 15 mm uzak > 5 mm sınır
            Pad("C1", "2", "GND", 26, 10, 0.5, 0.5, 0, "T"),
        ]
        C = denetimler.Baglam(T, K)

        # Act
        erc_k = {b.kod for b in inceleme.erc(T, C)}
        si_k = {b.kod for b in inceleme.si(T, C)}

        # Assert
        self.assertIn("ERC-MCU-VCAP", erc_k)
        self.assertIn("ERC-MCU-VDDA", erc_k)
        self.assertIn("SI-HOT-LOOP", si_k)

    def test_dfa_polarite_ve_yukseklik_zarfi(self):
        # Arrange
        K = _kurallar()
        K["yerlesim"]["yukseklik_ust_max_mm"] = 5.0
        T = Tasarim(ad="dfa", kaynak="altium", pcb_var=True, katmanlar=[("Top", "sinyal"), ("Bottom", "sinyal")])
        T.parcalar["D1"] = Parca("D1", "LED", kilif="0805", x=5, y=5, yuz="T")
        T.parcalar["J1"] = Parca("J1", "SMA", kilif="SMA_Edge", x=15, y=5, yuz="T")  # tahmini 8.5 mm > 5 mm
        T.padler += [
            Pad("D1", "1", "+3V3", 4.5, 5, 0.6, 0.6, 0, "T"),
            Pad("D1", "2", "GND", 5.5, 5, 0.6, 0.6, 0, "T"),
            Pad("J1", "1", "RF", 15, 5, 1.0, 1.0, 0, "T"),
        ]
        # Uzak bir serigrafi çizgisi (serigrafi var ama D1 yanında polarite işareti yok)
        T.serigrafi.append(("T", Iz("T", 30, 30, 35, 30, 0.15, None)))
        C = denetimler.Baglam(T, K)

        # Act
        kodlar = {b.kod for b in uretim.dfa(T, C)}

        # Assert
        self.assertIn("DFA-POLARITE", kodlar)
        self.assertIn("DFA-YUKSEKLIK", kodlar)

    def test_dfa_serbest_pad_fiducial_sayilir_ve_cevresi_denetlenir(self):
        # Arrange: parçaya bağlı olmayan üç fiducial; yalnız FID1'in 0,3 mm ötesinden iz geçiyor
        K = _kurallar()
        T = Tasarim(ad="fid", kaynak="altium", pcb_var=True, katmanlar=[("Top", "sinyal"), ("Bottom", "sinyal")])
        T.padler += [Pad(None, ad, None, x, 5, 1.0, 1.0, 0, yuz, sekil="yuvarlak")
                     for ad, x, yuz in (("FID1", 5, "T"), ("FID2", 25, "T"), ("FID3_B", 45, "B"))]
        T.padler.append(Pad(None, "1", "GND", 35, 5, 1.0, 1.0, 0, "T"))                 # fiducial olmayan serbest pad
        T.izler.append(Iz("Top", 0, 5.9, 10, 5.9, 0.2, "GND"))
        T.izler.append(Iz("Top", 40, 5.9, 50, 5.9, 0.2, "GND"))                          # FID3'ün karşı yüzünde
        C = denetimler.Baglam(T, K)

        # Act
        bulgu = [b for b in inceleme.dfa(T, C) if b.kod == "DFA-FIDUCIAL"]
        eksik = [b for b in denetimler.zorunlu(T, C) if "fiducial" in b.baslik]

        # Assert
        self.assertEqual(len(bulgu), 1)
        self.assertEqual(bulgu[0].konum, [(5, 5, "T")])
        self.assertEqual(bulgu[0].olcum, "0.30 mm")
        self.assertIn("FID1", bulgu[0].detay)
        self.assertEqual(eksik, [])

    def test_mlcc_kenar_onerisi_paralel_yerlesim(self):
        K = _kurallar()
        T = Tasarim(ad="mlcc", kaynak="altium", pcb_var=True, katmanlar=[("Top", "sinyal"), ("Bottom", "sinyal")])
        T.kenar = [(0, 0, 30, 0), (30, 0, 30, 20), (30, 20, 0, 20), (0, 20, 0, 0)]
        T.parcalar["C1"] = Parca("C1", "100nF", kilif="0603", x=10, y=0.8, yuz="T")
        T.padler += [Pad("C1", "1", "+3V3", 9.25, 0.8, 0.8, 0.8, 0, "T"), Pad("C1", "2", "GND", 10.75, 0.8, 0.8, 0.8, 0, "T")]
        bulgu = [b for b in uretim.dfa(T, denetimler.Baglam(T, K)) if b.kod == "DFA-MLCC-KENAR"]
        self.assertEqual(len(bulgu), 1)
        self.assertIn("kesim çizgisine paralel", bulgu[0].detay)

    def test_sematik_pcb_netlist_farki_yakalanir(self):
        # Arrange
        K = _kurallar()
        T = Tasarim(ad="eco", kaynak="altium", pcb_var=True, sch_var=True)
        T.parcalar["R1"] = Parca("R1", "10k", x=1, y=1, pinler={"1": "1"})
        T.parcalar["U1"] = Parca("U1", "MCU", x=5, y=5, pinler={"2": "PA0"})
        T.padler += [
            Pad("R1", "1", "NET_A", 1, 1, 0.5, 0.5, 0, "T"),
            Pad("U1", "2", "NET_B", 5, 5, 0.5, 0.5, 0, "T"),
        ]
        T._sch_pin_net = {"R1": {"1": "SIG_ORTAK"}, "U1": {"2": "SIG_ORTAK"}}
        C = denetimler.Baglam(T, K)

        # Act
        kodlar = {b.kod for b in denetimler.tutarlilik(T, C)}

        # Assert
        self.assertIn("GENEL-NETLIST-FARK", kodlar)


class TestLcscCplYy1VeIpc356(unittest.TestCase):
    def test_lcsc_onbellek_cevrimdisi_zenginlestirme_ve_mock_guncelleme(self):
        # Arrange
        with tempfile.TemporaryDirectory() as td:
            onb = Path(td) / "lcsc_onbellek.json"
            sahte_yanit = json.dumps({
                "result": {
                    "productModel": "CL10B104KB8NNNC",
                    "brandNameEn": "Samsung",
                    "encapStandard": "0603",
                    "productIntroEn": "100nF 50V X7R 0603",
                    "stockNumber": 0,
                    "isBasic": False,
                }
            }).encode("utf-8")
            sahte_resp = mock.MagicMock()
            sahte_resp.__enter__.return_value = sahte_resp
            sahte_resp.read.return_value = sahte_yanit

            # Act
            with mock.patch.object(lcsc, "ONBELLEK", onb):
                with mock.patch("boardaudit_drc.lcsc.urllib.request.urlopen", return_value=sahte_resp):
                    ozet = lcsc.guncelle(["C14663"])
                # Çevrimdışı okuma: MPN'siz kondansatör dielektrik/gerilimi önbellekten dolmalı
                p = Parca("C1", "100nF", kilif="0603", params={"LCSC": "C14663"})
                bilgi = parcalar.kondansator_bilgi(p)

            # Assert
            self.assertEqual(ozet["guncellenen"], 1)
            self.assertEqual(bilgi["dielektrik"], "X7R")
            self.assertEqual(bilgi["gerilim"], 50.0)

    def test_cpl_ofset_ve_neoden_yy1_disa_aktarim(self):
        # Arrange
        T = Tasarim(ad="yy1kart", kaynak="altium", pcb_var=True)
        T.parcalar["U1"] = Parca("U1", "STM32", kilif="LQFP-48", x=10, y=20, rot=90, yuz="T", params={"LCSC": "C8734"})
        T.parcalar["R1"] = Parca("R1", "10k", kilif="0603", x=5, y=5, rot=0, yuz="B")
        ofset = {"LQFP": 270}

        # Act
        _, cpl, _ = jlc.satirlar(T, ofset=ofset)
        with tempfile.TemporaryDirectory() as td:
            dosyalar = jlc.neoden_yy1_aktar(T, td, ofset=ofset)
            ust_csv = Path(dosyalar["Top"][0]).read_text("utf-8-sig")

        # Assert
        u1_cpl = next(r for r in cpl if r["Designator"] == "U1")
        self.assertEqual(u1_cpl["Rotation"], "0")   # (90 + 270) % 360 == 0
        self.assertIn("Top", dosyalar)
        self.assertIn("Bottom", dosyalar)
        self.assertIn("Mid X(mm)", ust_csv)
        self.assertIn("U1", ust_csv)

    def test_ipc356_gerber_kisa_ve_acik_devre_dogrulamasi(self):
        # Arrange
        with tempfile.TemporaryDirectory() as td:
            kok = Path(td)
            (kok / "k.gko").write_text(
                "%FSLAX46Y46*%\n%MOMM*%\n%ADD10C,0.1*%\nD10*\n"
                "X0Y0D02*\nX20000000Y0D01*\nX20000000Y20000000D01*\nX0Y20000000D01*\nX0Y0D01*\nM02*\n",
                "utf-8",
            )
            # İki pad bir izle birleşmiş (5,10)-(10,10) ve ayrı bir pad (15,10)
            (kok / "k.gtl").write_text(
                "%FSLAX46Y46*%\n%MOMM*%\n%ADD10C,0.5*%\n%ADD11C,1.2*%\n"
                "D11*\nX5000000Y10000000D03*\nX10000000Y10000000D03*\nX15000000Y10000000D03*\n"
                "D10*\nX5000000Y10000000D02*\nX10000000Y10000000D01*\nM02*\n",
                "utf-8",
            )
            # IPC-D-356 (MM, 0.001 mm):
            # (5,10) NET1 ve (10,10) NET2 -> Gerber'da birleşik (KISA!)
            # (15,10) NET1 -> (5,10) NET1 ile kopuk (ACIK!)
            (kok / "k.ipc").write_text(
                "P  UNITS CUST 1\n"
                "327NET1             R1    1         A01X+005000Y+010000\n"
                "327NET2             R2    1         A01X+010000Y+010000\n"
                "327NET1             R3    1         A01X+015000Y+010000\n"
                "999\n",
                "utf-8",
            )

            # Act
            gs = gerber.set_oku(kok)
            bulgular = gerber_dfm.denetle(gs, _kurallar())
            kodlar = {b.kod for b in bulgular}

            # Assert
            self.assertEqual(len(gs.ipc), 1)
            self.assertIn("DFM-IPC-KISA", kodlar)
            self.assertIn("DFM-IPC-ACIK", kodlar)

    def test_gerber_gorunum_3b_parca_govdelerini_ekler(self):
        # Arrange
        with tempfile.TemporaryDirectory() as td:
            kok = Path(td)
            (kok / "k.gtl").write_text(
                "%FSLAX46Y46*%\n%MOMM*%\n%ADD10C,1.0*%\nD10*\nX5000000Y5000000D03*\nM02*\n",
                "utf-8",
            )
            T = Tasarim(ad="k", kaynak="altium", pcb_var=True)
            T.kenar = [(0, 0, 20, 0), (20, 0, 20, 20), (20, 20, 0, 20), (0, 20, 0, 0)]
            T.parcalar["U1"] = Parca("U1", "STM32", kilif="LQFP-48", x=10, y=10, yuz="T")
            T.padler.append(Pad("U1", "1", "VDD", 10, 10, 1.0, 1.0, 0, "T"))
            gs = gerber.set_oku(kok)

            # Act
            g = gerber.gorunum(gs, kok / "out", T=T)

            # Assert
            self.assertEqual(len(g["parcalar_3b"]), 1)
            self.assertEqual(g["parcalar_3b"][0][0], "U1")
            self.assertGreater(g["parcalar_3b"][0][5], 1.0)

    def test_klasor_sec_alt_surecle_guvenli_calisir(self):
        # Arrange
        sahte = mock.MagicMock(returncode=0, stdout="C:\\Projects\\SampleBoard", stderr="")

        # Act
        with mock.patch("boardaudit_drc.uygulama.subprocess.run", return_value=sahte) as m_run:
            yol = uygulama.klasor_sec("klasor")

        # Assert
        self.assertEqual(yol, "C:\\Projects\\SampleBoard")
        self.assertTrue(m_run.called)


if __name__ == "__main__":
    unittest.main(verbosity=2)
