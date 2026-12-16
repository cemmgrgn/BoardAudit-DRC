"""BoardAudit-DRC kapsamlı birim ve regresyon test paketi.

Çalıştırma (proje kökünden):
    python -m unittest testler/test_inceleme_paketi.py -v
    # veya doğrudan:
    python testler/test_inceleme_paketi.py
"""
from __future__ import annotations

import io
import json
import sys
import tempfile
import threading
import tomllib
import unittest
from pathlib import Path
from unittest import mock

KOK = Path(__file__).resolve().parent.parent
if str(KOK) not in sys.path:
    sys.path.insert(0, str(KOK))

from boardaudit_drc import (
    altium,
    denetimler,
    drc,
    gerber,
    gerber_dfm,
    inceleme,
    jlc,
    kicad,
    kurallar,
    parcalar,
    rapor,
    uretim,
    uygulama,
)
from boardaudit_drc.model import Iz, Pad, Parca, Tasarim


def _varsayilan_kurallar():
    return kurallar.yukle(kural_yolu=Path("__olmayan_kural_sayfasi__.md"))


class _SahteIstek:
    """BaseHTTPRequestHandler'ı soket açmadan test etmek için minimal sahte işleyici."""

    @staticmethod
    def cagir(metot, yol, headers=None, govde=b""):
        h = uygulama.Isleyici.__new__(uygulama.Isleyici)
        h.path = yol
        h.command = metot
        h.headers = {k: v for k, v in (headers or {}).items()}
        h.rfile = io.BytesIO(govde)
        h.wfile = io.BytesIO()
        durum = {}

        def _gonder(kod, veri, tur="application/json; charset=utf-8"):
            durum["kod"] = kod
            durum["tur"] = tur
            durum["veri"] = veri

        h._gonder = _gonder
        getattr(h, f"do_{metot}")()
        return durum


# =========================================================================== 1. Güvenlik ve HTTP Sunucu
class TestGuvenlikVeSunucu(unittest.TestCase):
    def test_host_basligi_localhost_disini_reddeder(self):
        # Arrange
        headers = {"Host": "saldirgan.example:8765", "X-BoardAudit": uygulama.ANAHTAR}

        # Act
        sonuc = _SahteIstek.cagir("GET", "/api/kartlar", headers=headers)

        # Assert
        self.assertEqual(sonuc["kod"], 403)

    def test_api_oturum_anahtari_olmadan_erisim_reddedilir(self):
        # Arrange
        headers = {"Host": "127.0.0.1:8765", "X-BoardAudit": "yanlis-anahtar"}

        # Act
        sonuc = _SahteIstek.cagir("GET", "/api/kartlar", headers=headers)

        # Assert
        self.assertEqual(sonuc["kod"], 403)

    def test_api_son_path_traversal_girisi_engellenmeli(self):
        # Arrange (Bulgu #1: /api/son id doğrulaması)
        with tempfile.TemporaryDirectory() as td:
            kok = Path(td)
            rapor_dir = kok / "raporlar"
            rapor_dir.mkdir()
            gizli = kok / "gizli.panel.json"
            gizli.write_text(json.dumps({"sir": "erisilmemeli"}), "utf-8")
            headers = {"Host": "127.0.0.1:8765", "X-BoardAudit": uygulama.ANAHTAR}

            # Act
            with mock.patch.object(uygulama, "RAPORLAR", rapor_dir):
                sonuc = _SahteIstek.cagir("GET", "/api/son?id=../gizli", headers=headers)

            # Assert
            self.assertEqual(sonuc["kod"], 400)
            self.assertNotEqual(sonuc.get("veri"), {"sir": "erisilmemeli"})

    def test_post_gecersiz_content_length_400_donmeli_cokmemeli(self):
        # Arrange (Bulgu #7: sayı olmayan Content-Length)
        headers = {
            "Host": "127.0.0.1:8765",
            "X-BoardAudit": uygulama.ANAHTAR,
            "Content-Length": "abc",
        }

        # Act
        sonuc = _SahteIstek.cagir("POST", "/api/denetle", headers=headers, govde=b"{}")

        # Assert
        self.assertEqual(sonuc["kod"], 400)

    def test_post_negatif_content_length_reddedilmeli(self):
        # Arrange (Bulgu #7: negatif Content-Length 300 MB sınırını baypas etmemeli)
        headers = {
            "Host": "127.0.0.1:8765",
            "X-BoardAudit": uygulama.ANAHTAR,
            "Content-Length": "-1",
        }

        # Act
        sonuc = _SahteIstek.cagir("POST", "/api/denetle", headers=headers, govde=b"{}")

        # Assert
        self.assertEqual(sonuc["kod"], 400)

    def test_post_dict_olmayan_json_govde_400_donmeli(self):
        # Arrange (Bulgu #7: [] veya null gövdede 400 dönmeli)
        govde = b'["liste"]'
        headers = {
            "Host": "127.0.0.1:8765",
            "X-BoardAudit": uygulama.ANAHTAR,
            "Content-Length": str(len(govde)),
        }

        # Act
        sonuc = _SahteIstek.cagir("POST", "/api/kart", headers=headers, govde=govde)

        # Assert
        self.assertEqual(sonuc["kod"], 400)

    def test_rapor_konum_metni_html_kacis_uygulamali(self):
        # Arrange (Bulgu #3: rapor._konum_metin XSS koruması)
        T = Tasarim(ad="test", kaynak="kicad")
        b = denetimler.Bulgu("hata", "TEST", "b", "d", "k", konum=[(1.0, 2.0, "<img src=x onerror=alert(1)>")])

        # Act
        html_parca = rapor._konum_metin(b, T)

        # Assert
        self.assertNotIn("<img", html_parca)
        self.assertIn("&lt;img", html_parca)


# =========================================================================== 2. Kart Listesi ve Eşzamanlılık
class TestKartYonetimi(unittest.TestCase):
    def test_toml_dizgi_cr_karakteri_gecerli_toml_uretmeli(self):
        # Arrange (Bulgu #6: _toml_dizgi \r içeren metinde geçerli TOML üretmeli)
        metin = "kart\rdeneme"

        # Act
        satir = f"ad = {uygulama._toml_dizgi(metin)}\n"
        cozulmus = tomllib.loads(satir)

        # Assert
        self.assertEqual(cozulmus["ad"], metin)

    def test_kart_sil_ad_alani_olmayan_karti_silebilmeli(self):
        # Arrange (Bulgu #6: ad alanı olmayan [[kart]] bloğu silinebilmeli)
        with tempfile.TemporaryDirectory() as td:
            toml_yolu = Path(td) / "kartlar.toml"
            toml_yolu.write_text('[[kart]]\nyol = "C:/ornek/DenemeKart.PrjPcb"\n', "utf-8")

            # Act
            with mock.patch.object(uygulama, "KARTLAR", toml_yolu):
                mevcut = uygulama.kartlar()
                self.assertEqual(mevcut[0]["id"], "denemekart")
                uygulama.kart_sil("denemekart")
                kalan = uygulama.kartlar()

            # Assert
            self.assertEqual(kalan, [])

    def test_kart_ekle_eszamanli_ayni_ad_yarisi_tek_kayit_olmali(self):
        # Arrange (Bulgu #6: kart_ekle TOCTOU yarış durumu koruması)
        with tempfile.TemporaryDirectory() as td:
            proje = Path(td) / "Ortak.PrjPcb"
            proje.write_text("", "utf-8")
            toml_yolu = Path(td) / "kartlar.toml"
            toml_yolu.write_text("", "utf-8")
            basari, hatalar = [], []
            bariyer = threading.Barrier(4)

            def isci():
                bariyer.wait()
                try:
                    basari.append(uygulama.kart_ekle(str(proje), ad="AyniKart"))
                except ValueError as e:
                    hatalar.append(e)

            # Act
            with mock.patch.object(uygulama, "KARTLAR", toml_yolu):
                tlar = [threading.Thread(target=isci) for _ in range(4)]
                for t in tlar:
                    t.start()
                for t in tlar:
                    t.join()
                kayitlar = uygulama.kartlar()

            # Assert
            self.assertEqual(len(basari), 1)
            self.assertEqual(len(kayitlar), 1)


# =========================================================================== 3. Gerber ve Gerber DFM
class TestGerberVeDfm(unittest.TestCase):
    def test_gerber_makro_ifade_bilimsel_gosterimi_cozmeli(self):
        # Arrange (Bulgu #2: _ifade 1e-05 değerini çözmeli)
        deg = {1: 1e-5}

        # Act
        sonuc = gerber._ifade("$1*2", deg)

        # Assert
        self.assertAlmostEqual(sonuc, 2e-5, places=10)

    def test_gerber_makro_ifade_us_alma_operatorunu_reddetmeli(self):
        # Arrange (Bulgu #2: ** DoS engellenmeli)
        ifade = "2**30"

        # Act & Assert
        with self.assertRaises(ValueError):
            gerber._ifade(ifade, {})

    def test_gerber_makro_ifade_sifira_bolme_valueerror_donmeli(self):
        # Arrange (Bulgu #2: ZeroDivisionError yerine kontrollü ValueError)
        ifade = "1/0"

        # Act & Assert
        with self.assertRaises(ValueError):
            gerber._ifade(ifade, {})

    def test_gerber_inc_cokgen_makro_donus_acisi_olceklenmemeli(self):
        # Arrange (Bulgu #8: kod 4 dönüş açısı 25.4 ile çarpılmamalı)
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "test.gtl"
            p.write_text(
                "%FSLAX24Y24*%\n%MOIN*%\n"
                "%AMPOLY*4,1,3,0,0,1,0,0,1,0,0,90*%\n"
                "%ADD10POLY*%\nD10*\nX0Y0D03*\nM02*\n",
                "utf-8",
            )

            # Act
            g = gerber.gerber_oku(p)
            ap = g.nesne[0][2][0]

            # Assert
            self.assertAlmostEqual(ap.macro[0][1][-1], 90.0, places=3)

    def test_gerber_dfm_termal_makro_cx_sifir_iken_kaybolmamali(self):
        # Arrange (Bulgu #8: kod 7 prm[0]==0 pozlama sanılmamalı)
        ap7 = gerber.Aperture("M", [], [(7, [0.0, 0.0, 2.0, 1.0, 0.2, 0.0])])

        # Act
        geom = gerber_dfm._flas_geom(ap7, 5.0, 5.0)

        # Assert
        self.assertIsNotNone(geom)
        self.assertFalse(geom.is_empty)
        self.assertGreater(geom.area, 2.0)

    def test_gerber_dfm_negatif_katman_denetlenmeli_atlanmamali(self):
        # Arrange (Bulgu #4: %IPNEG*% katman DFM tarafından denetlenmeli)
        with tempfile.TemporaryDirectory() as td:
            kok = Path(td)
            (kok / "kart.gko").write_text(
                "%FSLAX46Y46*%\n%MOMM*%\n%ADD10C,0.1*%\nD10*\n"
                "X0Y0D02*\nX20000000Y0D01*\nX20000000Y20000000D01*\n"
                "X0Y20000000D01*\nX0Y0D01*\nM02*\n",
                "utf-8",
            )
            (kok / "kart.gp1").write_text(
                "%FSLAX46Y46*%\n%MOMM*%\n%IPNEG*%\n%ADD10C,1.0*%\nD10*\nX10000000Y10000000D03*\nM02*\n",
                "utf-8",
            )
            gs = gerber.set_oku(kok)

            # Act
            bulgular = gerber_dfm.denetle(gs, _varsayilan_kurallar())
            kodlar = {b.kod for b in bulgular}

            # Assert
            self.assertIn("DFM-KENAR", kodlar)

    def test_gerber_zip_bombasi_boyut_siniriyla_reddedilmeli(self):
        # Arrange (Bulgu #7: sınırsız zip açma koruması; büyük dosya mock'lanır)
        with tempfile.TemporaryDirectory() as td:
            z_yolu = Path(td) / "buyuk.zip"
            z_yolu.write_bytes(b"PK\x05\x06" + b"\x00" * 18)
            hedef = Path(td) / "cikti"
            sahte_info = mock.MagicMock()
            sahte_info.is_dir.return_value = False
            sahte_info.filename = "kart.gtl"
            sahte_info.file_size = 500 * 1024 * 1024
            sahte_zip = mock.MagicMock()
            sahte_zip.__enter__.return_value = sahte_zip
            sahte_zip.infolist.return_value = [sahte_info]
            sahte_zip.read.return_value = b"G04*\nM02*\n"

            # Act & Assert
            with mock.patch("boardaudit_drc.gerber.zipfile.ZipFile", return_value=sahte_zip):
                with self.assertRaises(ValueError):
                    gerber.dosyalari_topla(z_yolu, hedef)

    def test_gerber_gorunum_dishat_yokken_kapali_poligon_donmeli(self):
        # Arrange (Bulgu #14: dış hat yokken kapalı dikdörtgen dönmeli)
        with tempfile.TemporaryDirectory() as td:
            kok = Path(td)
            (kok / "kart.gtl").write_text(
                "%FSLAX46Y46*%\n%MOMM*%\n%ADD10C,1.0*%\nD10*\nX5000000Y5000000D03*\nM02*\n",
                "utf-8",
            )
            gs = gerber.set_oku(kok)

            # Act
            g = gerber.gorunum(gs, kok / "out")

            # Assert
            self.assertEqual(g["dishat"][0], g["dishat"][-1])


# =========================================================================== 4. Parça, İnceleme, ERC ve Denetimler
class TestParcaVeElektrikselDenetimler(unittest.TestCase):
    def test_mpn_coz_kemet_kesirli_pf_kodunu_cozmeli(self):
        # Arrange (Bulgu #9: Kemet kesirli pF kodu)
        mpn = "C0603C4R7C5GACTU"

        # Act
        bilgi = parcalar.mpn_coz(mpn)

        # Assert
        self.assertEqual(bilgi.get("uretici"), "Kemet")
        self.assertEqual(bilgi.get("dielektrik"), "C0G")
        self.assertEqual(bilgi.get("gerilim"), 50)

    def test_deger_ayir_buyuk_ve_kucuk_harf_birimlerini_cozmeli(self):
        # Arrange & Act (Bulgu #9: 100NF, 4U7, 10uf)
        v1 = parcalar.deger_ayir("100NF")
        v2 = parcalar.deger_ayir("4U7")
        v3 = parcalar.deger_ayir("10uf")

        # Assert
        self.assertAlmostEqual(v1, 100e-9)
        self.assertAlmostEqual(v2, 4.7e-6)
        self.assertAlmostEqual(v3, 10e-6)

    def test_inceleme_fb_bolucu_nominal_gerilimi_baz_almali(self):
        # Arrange (Bulgu #5: +3V3 için 3.3 V nominal değer baz alınmalı)
        K = _varsayilan_kurallar()
        T = Tasarim(ad="fb", kaynak="altium", pcb_var=True, katmanlar=[("Top", "sinyal"), ("Bottom", "sinyal")])
        T.parcalar.update({
            "U1": Parca("U1", "TPS63802", pinler={"1": "FB", "2": "VOUT"}),
            "R1": Parca("R1", "556k"), "R2": Parca("R2", "100k"),   # 3.28 V (uygun)
            "U2": Parca("U2", "TPS63802", pinler={"1": "FB", "2": "VOUT"}),
            "R3": Parca("R3", "626k"), "R4": Parca("R4", "100k"),   # 3.63 V (+%10 hata!)
        })
        p = lambda r, pin, net: Pad(r, pin, net, 0, 0, 0.5, 0.5, 0, "T")
        T.padler += [
            p("U1", "1", "FB1"), p("U1", "2", "+3V3"),
            p("R1", "1", "+3V3"), p("R1", "2", "FB1"), p("R2", "1", "FB1"), p("R2", "2", "GND"),
            p("U2", "1", "FB2"), p("U2", "2", "+3V3"),
            p("R3", "1", "+3V3"), p("R3", "2", "FB2"), p("R4", "1", "FB2"), p("R4", "2", "GND"),
        ]
        C = denetimler.Baglam(T, K)

        # Act
        fb = {b.refs[0]: b for b in inceleme.erc(T, C) if b.kod == "ERC-GERI-BESLEME"}

        # Assert
        self.assertEqual(fb["U1"].seviye, "bilgi")
        self.assertEqual(fb["U2"].seviye, "hata")

    def test_z0_mikroserit_aralik_disi_genis_izde_negatif_donmemeli(self):
        # Arrange (Bulgu #10: geniş iz / ince dielektrik negatif Ω dönmemeli)
        w, h, t, er = 3.0, 0.21, 0.035, 4.4

        # Act
        z = inceleme._z0_mikroserit(w, h, t, er)

        # Assert
        self.assertTrue(z is None or z > 0, f"Negatif empedans döndü: {z}")

    def test_erc_i2c_pullup_siradan_v_harfli_neti_guc_sanmamali(self):
        # Arrange (Bulgu #11: DEV_EN içindeki 'V' harfi pull-up sayılmamalı)
        K = _varsayilan_kurallar()
        T = Tasarim(ad="i2c", kaynak="altium", pcb_var=True, katmanlar=[("Top", "sinyal"), ("Bottom", "sinyal")])
        T.parcalar["U1"] = Parca("U1", "MCU", pinler={"1": "SDA"})
        T.parcalar["R1"] = Parca("R1", "4k7")
        p = lambda r, pin, net: Pad(r, pin, net, 0, 0, 0.5, 0.5, 0, "T")
        T.padler += [p("U1", "1", "I2C1_SDA"), p("R1", "1", "I2C1_SDA"), p("R1", "2", "DEV_EN")]
        C = denetimler.Baglam(T, K)

        # Act
        kodlar = {b.kod for b in uretim.erc(T, C)}

        # Assert
        self.assertIn("ERC-I2C-PULLUP", kodlar)

    def test_erc_direnc_gucu_ortusen_gerilim_araliginda_en_kotu_durumu_almali(self):
        # Arrange (Bulgu #11: va=(0,5) ve vb=(4.5,4.9) -> dv=4.9V olmalı)
        K = _varsayilan_kurallar()
        T = Tasarim(ad="pwr", kaynak="altium", pcb_var=True, katmanlar=[("Top", "sinyal"), ("Bottom", "sinyal")])
        T.parcalar["R1"] = Parca("R1", "100R", kilif="0603")
        T.padler += [Pad("R1", "1", "NET_A", 0, 0, 0.5, 0.5, 0, "T"), Pad("R1", "2", "NET_B", 1, 0, 0.5, 0.5, 0, "T")]
        C = denetimler.Baglam(T, K)
        C.V["NET_A"] = (0.0, 5.0, "test")
        C.V["NET_B"] = (4.5, 4.9, "test")

        # Act
        kodlar = {b.kod for b in uretim.erc(T, C)}

        # Assert
        self.assertIn("ERC-DIRENC-GUC", kodlar)

    def test_parametre_denetimi_lcsc_oneki_ve_9_haneyi_kabul_etmeli(self):
        # Arrange (Bulgu #15: jlc.py ile tutarlılık)
        K = _varsayilan_kurallar()
        T = Tasarim(ad="prm", kaynak="altium", pcb_var=False)
        T.parcalar["R1"] = Parca(
            "R1", "10k",
            params={"Manufacturer": "Yageo", "MPN": "RC0603FR-0710KL", "LCSC": "LCSC C123456789"},
        )
        C = denetimler.Baglam(T, K)

        # Act
        bulgular = denetimler.parametre(T, C)

        # Assert
        self.assertEqual(bulgular, [])

    def test_kristal_konumsuz_parca_sozluk_donusumunde_cokmemeli(self):
        # Arrange (Bulgu #15: p.x None iken Bulgu.sozluk() çökmemeli)
        K = _varsayilan_kurallar()
        T = Tasarim(ad="xtal", kaynak="altium", pcb_var=True, katmanlar=[("Top", "sinyal"), ("Bottom", "sinyal")])
        T.parcalar["Y1"] = Parca("Y1", "8MHz", x=None, y=None)
        T.padler.append(Pad("Y1", "1", "OSC_IN", 0, 0, 0.5, 0.5, 0, "T"))
        T.izler.append(Iz("Top", 0, 0, 3, 0, 0.2, "OSC_IN"))
        C = denetimler.Baglam(T, K)

        # Act
        bulgular = denetimler.kristal(T, C)
        sozlukler = [b.sozluk() for b in bulgular]

        # Assert
        self.assertTrue(len(sozlukler) >= 1)

    def test_usb_cift_alt_dizgi_bozulmadan_eslenmeli(self):
        # Arrange (Bulgu #17: USB_DP_PIN / USB_DM_PIN eşleşmesi)
        K = _varsayilan_kurallar()
        T = Tasarim(ad="usb", kaynak="altium", pcb_var=True, katmanlar=[("Top", "sinyal"), ("Bottom", "sinyal")])
        T.izler += [Iz("Top", 0, 0, 10, 0, 0.2, "USB_DP_PIN"), Iz("Top", 0, 0.4, 10, 0.4, 0.2, "USB_DM_PIN")]
        C = denetimler.Baglam(T, K)

        # Act
        ciftler = inceleme._usb_cift(C)

        # Assert
        self.assertEqual(ciftler, [("USB_DP_PIN", "USB_DM_PIN")])

    def test_drc_farkli_netler_cakistiginda_kisa_devre_bildirir(self):
        # Arrange (Normal akış: DRC kısa devre algılama)
        K = _varsayilan_kurallar()
        T = Tasarim(ad="kisa", kaynak="altium", pcb_var=True, katmanlar=[("Top", "sinyal"), ("Bottom", "sinyal")])
        T.kenar = [(0, 0, 20, 0), (20, 0, 20, 20), (20, 20, 0, 20), (0, 20, 0, 0)]
        T.izler += [
            Iz("Top", 2, 10, 18, 10, 0.25, "+3V3"),
            Iz("Top", 10, 2, 10, 18, 0.25, "GND"),
        ]
        C = denetimler.Baglam(T, K)

        # Act
        bulgular = drc.denetle(T, C)

        # Assert
        self.assertTrue(any(b.kod == "DRC-KISA" and b.seviye == "hata" for b in bulgular))

    def test_ldo_yeterli_dusum_payinda_bilgi_seviyesi_verir(self):
        # Arrange (Normal akış: LDO düşüm payı yeterli)
        K = _varsayilan_kurallar()
        T = Tasarim(ad="ldo_ok", kaynak="altium", pcb_var=True, katmanlar=[("Top", "sinyal"), ("Bottom", "sinyal")])
        T.parcalar["U1"] = Parca("U1", "AP2112K-3.3", pinler={"1": "VIN", "2": "GND", "5": "VOUT"})
        T.padler += [
            Pad("U1", "1", "+5V", 0, 0, 0.5, 0.5, 0, "T"),
            Pad("U1", "2", "GND", 1, 0, 0.5, 0.5, 0, "T"),
            Pad("U1", "5", "+3V3", 2, 0, 0.5, 0.5, 0, "T"),
        ]
        C = denetimler.Baglam(T, K)

        # Act
        bulgular = [b for b in denetimler.ldo(T, C) if b.kod == "SCH-LDO"]

        # Assert
        self.assertEqual(len(bulgular), 1)
        self.assertEqual(bulgular[0].seviye, "bilgi")


# =========================================================================== 5. Altium, KiCad, Kurallar ve JLC
class TestOkuyucularVeYardimcilar(unittest.TestCase):
    def test_altium_mil_metrik_mm_degerini_donusturmeli(self):
        # Arrange (Bulgu #12: _mil('10.5mm'))
        deger = "10.5mm"

        # Act
        sonuc = altium._mil(deger)

        # Assert
        self.assertAlmostEqual(sonuc, 10.5, places=4)

    def test_altium_pcb_oku_hata_halinde_ole_dosyasini_kapatmali(self):
        # Arrange (Bulgu #12: istisna halinde OleFileIO kapatılmalı)
        sahte_ole = mock.MagicMock()
        sahte_ole.openstream.side_effect = RuntimeError("bozuk akış")
        sahte_ole.__enter__.return_value = sahte_ole
        T = Tasarim(ad="bozuk", kaynak="altium")

        # Act
        with mock.patch.object(altium, "_ole", return_value=sahte_ole):
            with self.assertRaises(RuntimeError):
                altium.pcb_oku("sahte.PcbDoc", T)

        # Assert
        self.assertTrue(sahte_ole.close.called or sahte_ole.__exit__.called)

    def test_kicad_sexp_fazla_kapama_parantezinde_valueerror_vermeli(self):
        # Arrange (Bulgu #13: sexp("(kicad_pcb))") -> ValueError)
        bozuk = "(kicad_pcb))"

        # Act & Assert
        with self.assertRaises(ValueError):
            kicad.sexp(bozuk)

    def test_kicad_pcb_oku_dairesel_edge_cuts_kenar_uretmeli(self):
        # Arrange (Bulgu #13: gr_circle Edge.Cuts kenar üretmeli)
        pcb_icerik = (
            '(kicad_pcb (version 20240108)\n'
            '  (layers (0 "F.Cu" signal) (31 "B.Cu" signal))\n'
            '  (gr_circle (center 50 50) (end 70 50) (layer "Edge.Cuts"))\n'
            ')\n'
        )
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "daire.kicad_pcb"
            p.write_text(pcb_icerik, "utf-8")
            T = Tasarim(ad="daire", kaynak="kicad")

            # Act
            kicad.pcb_oku(p, T)

            # Assert
            self.assertGreater(len(T.kenar), 8)
            x0, y0, x1, y1 = T.kenar_kutusu()
            self.assertAlmostEqual(x1 - x0, 40.0, delta=0.5)
            self.assertAlmostEqual(y1 - y0, 40.0, delta=0.5)

    def test_kurallar_birlestir_girdi_sozluklerini_mutasyona_ugratmamali(self):
        # Arrange (Bulgu #16: derin kopya izolasyonu)
        a = {"kilif": {"yasak": ["0402"]}}
        b = {"kilif": {"yasak": ["0201"]}}

        # Act
        c = kurallar._birlestir(a, b)
        c["kilif"]["yasak"].append("0603")

        # Assert
        self.assertEqual(b["kilif"]["yasak"], ["0201"])

    def test_jlc_satirlar_dnp_ve_fiducial_parcalari_disarida_birakmali(self):
        # Arrange (Normal akış: BOM/CPL ayrımı)
        T = Tasarim(ad="jlc", kaynak="altium", pcb_var=True)
        T.parcalar["R1"] = Parca("R1", "10k", kilif="0603", x=10, y=20, rot=90, params={"LCSC": "C25804"})
        T.parcalar["R2"] = Parca("R2", "10k DNP", kilif="0603", x=12, y=20)
        T.parcalar["FID1"] = Parca("FID1", "FID", kilif="FID", x=2, y=2)

        # Act
        bom, cpl, dis = jlc.satirlar(T)

        # Assert
        self.assertEqual(len(bom), 1)
        self.assertEqual(len(cpl), 1)
        self.assertEqual(set(dis), {"R2", "FID1"})


if __name__ == "__main__":
    unittest.main(verbosity=2)
