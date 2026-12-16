"""Kuralların yüklenmesi, şeması ve web arayüzünden düzenlenip kaydedilmesi.

Öncelik sırası (sonraki öncekinin üstüne yazılır):
  1. varsayilan.toml (paket içi temel eşikler)
  2. Harici kural dosyası (--kurallar / BOARDAUDIT_RULES: .toml veya ```toml boardaudit``` bloğu içeren .md)
  3. kullanici_kurallar.toml (web arayüzünden 'Tüm Kartlar' için kaydedilen ayarlar)
  4. Seçili üretici profili (ör. jlcpcb_standart, pcbway, atolye_cnc)
  5. Proje klasöründeki boardaudit.toml (veya geriye dönük uyumluluk için kartdenetim.toml)
"""
from __future__ import annotations

import copy
import json
import os
import re
import tomllib
from pathlib import Path

_ENV_KURALLAR = (os.environ.get("BOARDAUDIT_RULES") or os.environ.get("KARTDENETIM_KURALLAR") or "").strip()
KURAL_SAYFASI: Path | None = Path(_ENV_KURALLAR) if _ENV_KURALLAR else None
VARSAYILAN = Path(__file__).with_name("varsayilan.toml")
KULLANICI_AYARLARI = Path(__file__).resolve().parent.parent / "kullanici_kurallar.toml"
_BLOK = re.compile(r"```toml\s+(?:boardaudit|kartdenetim)\s*\n(.*?)```", re.S)
_BARE_KEY = re.compile(r"^[A-Za-z0-9_-]+$")

PROFILLER = {
    "varsayilan": {
        "ad": "Varsayılan (Genel Kurallar)",
        "aciklama": "Varsayılan ve web üzerinden özelleştirilmiş genel tasarım eşikleri",
        "kurallar": {},
    },
    "jlcpcb_standart": {
        "ad": "JLCPCB Standart (Ek Ücretsiz)",
        "aciklama": "Ek ücret tetiklemeyen güvenli JLCPCB standart prosesi (5 mil iz/açıklık, 0,20/0,45 mm via)",
        "kurallar": {
            "drc": {"iz_min_2k": 0.127, "iz_min_ck": 0.10, "aciklik_2k": 0.127, "aciklik_ck": 0.10,
                    "via_delik_min": 0.20, "via_cap_min": 0.45, "kenar": 0.25},
        },
    },
    "jlcpcb_hassas": {
        "ad": "JLCPCB 4K+ Hassas",
        "aciklama": "Çok katmanlı yüksek yoğunluklu kartlar (3,5 mil iz/açıklık, 0,15/0,25 mm via)",
        "kurallar": {
            "drc": {"iz_min_2k": 0.10, "iz_min_ck": 0.09, "aciklik_2k": 0.10, "aciklik_ck": 0.09,
                    "via_delik_min": 0.15, "via_cap_min": 0.25, "kenar": 0.20},
        },
    },
    "pcbway": {
        "ad": "PCBWay Standart",
        "aciklama": "PCBWay standart proses sınırları (4 mil iz/açıklık, 0,20/0,45 mm via)",
        "kurallar": {
            "drc": {"iz_min_2k": 0.10, "iz_min_ck": 0.10, "aciklik_2k": 0.10, "aciklik_ck": 0.10,
                    "via_delik_min": 0.20, "via_cap_min": 0.45, "kenar": 0.25, "serigrafi_cizgi_min": 0.15},
        },
    },
    "atolye_cnc": {
        "ad": "Atölye CNC / Ev Üretimi",
        "aciklama": "Frezeli tek/çift yüzlü prototip kartlar (0,30 mm iz/açıklık, 0,60/1,20 mm via)",
        "kurallar": {
            "iz": {"sinyal_min_mm": 0.30, "guc_min_mm": 0.60},
            "via": {"cap_min_mm": 1.20, "delik_min_mm": 0.60},
            "drc": {"iz_min_2k": 0.30, "iz_min_ck": 0.30, "aciklik_2k": 0.30, "aciklik_ck": 0.30,
                    "kural_aciklik": 0.30, "via_delik_min": 0.60, "via_cap_min": 1.20, "kenar": 0.50},
        },
    },
}

GERBER_VARSAYILAN = {
    "maske_genisleme_mm": 0.05,
    "tented_via": True,
    "pasta_daraltma_mm": 0.0,
    "termal_pasta_bol": False,
    "serigrafi_yazi": True,
    "ipc_ekle": True,
    "kicad_cli_kullan": False,
}


def _alan(yol: str, etiket: str, aciklama: str, tip: str = "sayi", birim: str = "",
          adim: float | None = None, min_v: float | None = None, max_v: float | None = None):
    d = dict(yol=yol, etiket=etiket, aciklama=aciklama, tip=tip, birim=birim)
    if adim is not None:
        d["adim"] = adim
    if min_v is not None:
        d["min"] = min_v
    if max_v is not None:
        d["max"] = max_v
    return d


# Web arayüzünde son kullanıcının anlayacağı kategorize Türkçe parametre şeması
SEMA = [
    {
        "id": "uretim_drc",
        "ad": "Üretim & DRC (Bakır, Via, Delik)",
        "aciklama": "Fabrikanın üretebileceği minimum iz genişliği, açıklıklar, via/delik boyutları ve serigrafi sınırları.",
        "alanlar": [
            _alan("genel.tek_yuz", "Yalnızca Tek Yüz Dizgi", "Açık olursa alt yüzde bileşen bulunması hata/uyarı olarak işaretlenir.", "evet_hayir"),
            _alan("iz.sinyal_min_mm", "Önerilen Min. Sinyal İzi", "Tasarım kuralı olarak tercih edilen en ince sinyal izi.", "sayi", "mm", 0.01, 0.05, 2.0),
            _alan("iz.guc_min_mm", "Önerilen Min. Güç İzi", "VCC, VBAT gibi güç hatları için önerilen en ince iz genişliği.", "sayi", "mm", 0.05, 0.10, 5.0),
            _alan("via.cap_min_mm", "Önerilen Min. Via Çapı", "Tasarım kuralı olarak önerilen en küçük via dış çapı.", "sayi", "mm", 0.05, 0.20, 3.0),
            _alan("via.delik_min_mm", "Önerilen Min. Via Deliği", "Tasarım kuralı olarak önerilen en küçük via matkap çapı.", "sayi", "mm", 0.05, 0.10, 2.0),
            _alan("drc.iz_min_2k", "Fabrika Min. İz (1–2 Katman)", "1–2 katmanlı kartlarda fabrikanın üretebildiği alt iz sınırı (altı hata).", "sayi", "mm", 0.005, 0.05, 1.0),
            _alan("drc.iz_min_ck", "Fabrika Min. İz (4+ Katman)", "Çok katmanlı kartlarda fabrikanın üretebildiği alt iz sınırı.", "sayi", "mm", 0.005, 0.05, 1.0),
            _alan("drc.aciklik_2k", "Fabrika Min. Açıklık (1–2K)", "İki farklı net arasındaki mutlak alt bakır boşluğu (altı hata).", "sayi", "mm", 0.005, 0.05, 1.0),
            _alan("drc.aciklik_ck", "Fabrika Min. Açıklık (4+K)", "Çok katmanlı kartta mutlak alt bakır boşluğu.", "sayi", "mm", 0.005, 0.05, 1.0),
            _alan("drc.kural_aciklik", "Önerilen Bakır Açıklığı", "Fabrika sınırından güvenli pay bırakmak için önerilen boşluk (altı uyarı).", "sayi", "mm", 0.01, 0.05, 2.0),
            _alan("drc.pad_pad", "SMD Pad–Pad Açıklığı", "Farklı netteki iki SMD pad arasındaki en küçük mesafe.", "sayi", "mm", 0.01, 0.05, 1.0),
            _alan("drc.via_iz", "Via–İz Açıklığı", "Farklı netteki via ile iz arasındaki minimum mesafe.", "sayi", "mm", 0.01, 0.05, 1.0),
            _alan("drc.pth_iz", "Delikli Pad (PTH)–İz Açıklığı", "Kaplamalı delikli pad ile komşu iz arasındaki mesafe.", "sayi", "mm", 0.01, 0.05, 1.5),
            _alan("drc.npth_iz", "Kaplamasız Delik (NPTH)–Bakır", "Vida / montaj deliği kenarı ile en yakın bakır arasındaki boşluk.", "sayi", "mm", 0.01, 0.05, 2.0),
            _alan("drc.kenar", "Bakır–Kart Kenarı Boşluğu", "Frezeli kart kenarı ile bakır iz/döküm arasındaki minimum boşluk.", "sayi", "mm", 0.01, 0.0, 2.0),
            _alan("drc.via_delik_min", "Fabrika Min. Via Deliği", "Üretilebilecek en küçük via deliği (altı hata).", "sayi", "mm", 0.01, 0.10, 1.0),
            _alan("drc.via_cap_min", "Fabrika Min. Via Dış Çapı", "Üretilebilecek en küçük via çapı (altı hata).", "sayi", "mm", 0.01, 0.15, 2.0),
            _alan("drc.via_halka_min", "Min. Via Bakır Halkası", "Via dış çapı ile deliği arasındaki tek taraflı bakır halkası.", "sayi", "mm", 0.01, 0.03, 0.5),
            _alan("drc.via_delik_tercih", "Ek Ücretsiz Via Deliği", "Bu değerin altındaki via delikleri fabrikada ek ücret tetikler.", "sayi", "mm", 0.01, 0.15, 1.0),
            _alan("drc.pth_delik_min", "Min. PTH Delik Çapı", "En küçük kaplamalı bileşen deliği.", "sayi", "mm", 0.05, 0.10, 1.0),
            _alan("drc.pth_delik_max", "Maks. Matkap Deliği", "Bu çaptan büyük delikler frezeyle açılır.", "sayi", "mm", 0.1, 2.0, 20.0),
            _alan("drc.pth_halka_min_2k", "Min. PTH Halkası (1–2K)", "1–2 katmanda delikli pad mutlak alt bakır halkası.", "sayi", "mm", 0.01, 0.05, 0.8),
            _alan("drc.pth_halka_min_ck", "Min. PTH Halkası (4+K)", "Çok katmanlı kartta delikli pad mutlak alt bakır halkası.", "sayi", "mm", 0.01, 0.05, 0.8),
            _alan("drc.pth_halka_oneri_2k", "Önerilen PTH Halkası (1–2K)", "Sağlam lehimleme için önerilen 2K PTH halkası.", "sayi", "mm", 0.01, 0.05, 1.0),
            _alan("drc.pth_halka_oneri_ck", "Önerilen PTH Halkası (4+K)", "Sağlam lehimleme için önerilen çok katmanlı PTH halkası.", "sayi", "mm", 0.01, 0.05, 1.0),
            _alan("drc.npth_delik_min", "Min. NPTH Delik Çapı", "En küçük kaplamasız matkap deliği.", "sayi", "mm", 0.05, 0.20, 3.0),
            _alan("drc.via_delik_arasi", "Via Delikleri Arası Mesafe", "İki via deliğinin kenarları arasındaki en küçük mesafe.", "sayi", "mm", 0.01, 0.10, 2.0),
            _alan("drc.pad_delik_arasi", "PTH Delikleri Arası Mesafe", "İki kaplamalı bileşen deliği kenarları arası mesafe.", "sayi", "mm", 0.01, 0.15, 2.0),
            _alan("drc.serigrafi_cizgi_min", "Min. Serigrafi Çizgi Kalınlığı", "Baskıda kopmaması için gereken minimum serigrafi çizgi genişliği.", "sayi", "mm", 0.01, 0.08, 0.5),
            _alan("drc.serigrafi_yazi_min", "Min. Serigrafi Yazı Boyu", "Okunabilir serigrafi karakter yüksekliği.", "sayi", "mm", 0.05, 0.4, 3.0),
            _alan("drc.serigrafi_pad", "Serigrafi–Pad Boşluğu", "Serigrafi mürekkebinin çıplak lehim pad'inden uzaklığı.", "sayi", "mm", 0.01, 0.0, 1.0),
            _alan("drc.kart_min_mm", "Min. Kart Kenar Uzunluğu", "Fabrikanın kabul ettiği en küçük kart boyutu.", "sayi", "mm", 0.5, 1.0, 25.0),
        ],
    },
    {
        "id": "gerber_dfm",
        "ad": "Gerber Üretimi & DFM",
        "aciklama": "Uygulama içi Gerber üretim ayarları (tented via, maske/pasta payı) ve Gerber üretilebilirlik (DFM) eşikleri.",
        "alanlar": [
            _alan("gerber.tented_via", "Via'ları Maskeyle Kapat (Tented Via)", "Açıkken üretilen Gerber'larda via'lar lehim maskesiyle örtülür; kapalıyken açık bırakılır.", "evet_hayir"),
            _alan("gerber.maske_genisleme_mm", "Lehim Maskesi Genişlemesi", "Gerber üretirken pad çevresine eklenen maske açıklığı payı.", "sayi", "mm", 0.01, 0.0, 0.25),
            _alan("gerber.pasta_daraltma_mm", "Krem Lehim (Pasta) Farkı", "Negatif değer pasta penceresini daraltır (ör. -0,02 mm ince adım köprü önleme).", "sayi", "mm", 0.01, -0.15, 0.10),
            _alan("gerber.termal_pasta_bol", "Büyük Termal Pad'lerde 2×2 Pasta Bölme", "4 mm² ve üzeri SMD termal pad'lerde pasta penceresini ~%70 dolulukla 4'e böler.", "evet_hayir"),
            _alan("gerber.serigrafi_yazi", "Serigrafi Yazılarını Çiz", "Gömülü vektör yazı tipiyle parça referanslarını .GTO/.GBO katmanına yazar.", "evet_hayir"),
            _alan("gerber.ipc_ekle", "IPC-D-356 Netlist Üret ve Doğrula", "Üretilen Gerber'ı elektriksel kısa/açık devreye karşı otomatik doğrular.", "evet_hayir"),
            _alan("gerber.kicad_cli_kullan", "KiCad CLI Motorunu Tercih Et", "KiCad projelerinde bilgisayarda kicad-cli kuruluysa onu kullanır.", "evet_hayir"),
            _alan("dfm.kart_kalinlik_mm", "Varsayılan Kart Kalınlığı", "Katman yığınından okunamazsa en-boy oranı hesabında kullanılan FR4 kalınlığı.", "sayi", "mm", 0.1, 0.4, 3.2),
            _alan("dfm.maske_kopru", "Min. Lehim Maskesi Köprüsü", "İki pad açıklığı arasında fabrikada tutunabilecek en dar maske seti.", "sayi", "mm", 0.01, 0.05, 0.30),
            _alan("dfm.ada_min_mm2", "Yüzen Bakır Ada Eşiği", "Pad'siz ve deliksiz bakır parçası bu alandan büyükse uyarı verilir.", "sayi", "mm²", 0.5, 0.2, 50.0),
            _alan("dfm.denge_fark", "Katman Bakır Denge Farkı", "Simetrik katmanlar arası bakır yoğunluğu farkı üst sınırı (çarpılma önleme).", "sayi", "oran", 0.05, 0.10, 0.90),
            _alan("dfm.delik_kenar", "Delik–Kart Kenarı Boşluğu", "Matkap deliği kenarı ile kart dış kenarı arasındaki güvenli mesafe.", "sayi", "mm", 0.05, 0.10, 2.0),
            _alan("dfm.slot_min", "Min. Frezeli Slot Genişliği", "Üretilebilecek en dar uzun delik (slot).", "sayi", "mm", 0.05, 0.30, 2.0),
            _alan("dfm.tent_delik_max", "Tented Via Maks. Delik Çapı", "Bu çaptan büyük via deliğini maskeyle kapatmak (tented via) flux birikimi riski doğurur.", "sayi", "mm", 0.05, 0.15, 0.80),
            _alan("dfm.en_boy_max", "Maks. En-Boy Oranı (Aspect)", "Kart kalınlığı / en küçük kaplamalı delik üst sınırı.", "sayi", ":1", 0.5, 4.0, 20.0),
            _alan("dfm.pasta_buyuk_pad_max", "Büyük Pad Maks. Pasta Oranı", "4 mm² üstü pad'de krem lehim oranı bunun üstündeyse uyarı verilir.", "sayi", "oran", 0.05, 0.30, 1.0),
            _alan("dfm.via_cap_maks_mm", "Via Sayılacak Maks. Flaş Çapı", "Gerber DFM'de bu çapa kadar delikli flaşlar via olarak sınıflanır.", "sayi", "mm", 0.05, 0.40, 1.5),
        ],
    },
    {
        "id": "dizgi_dfa",
        "ad": "Dizgi (PCBA / DFA) & Yerleşim",
        "aciklama": "Reflow lehimleme kalitesi, mezar taşı riski, kenar boşlukları, montaj delikleri ve mekanik yükseklik zarfı.",
        "alanlar": [
            _alan("dfa.mezar_dogrudan", "Mezar Taşı Doğrudan Temas", "İki pinli pasifte bir pad'in bakır döküme temas oranı üst sınırı.", "sayi", "oran", 0.05, 0.10, 1.0),
            _alan("dfa.mezar_karsi", "Mezar Taşı Karşı Pad Eşiği", "Karşı pad bu oranın altındaysa asimetrik ısınma (tombstone) uyarısı çıkar.", "sayi", "oran", 0.05, 0.0, 0.80),
            _alan("dfa.ac_termal", "Aç Termal Bağlantı Eşiği", "Döküm içindeki pad'in termal köprü teması bunun altındaysa uyarır.", "sayi", "oran", 0.01, 0.01, 0.50),
            _alan("dfa.ince_adim_mm", "İnce Adım (ENIG) Eşiği", "Bu pin adımının altındaki entegreler düz lehim için ENIG yüzeyi önerir.", "sayi", "mm", 0.05, 0.25, 1.0),
            _alan("dfa.mlcc_kenar_mm", "Seramik Kondansatör–Kenar", "Panel kırılırken çatlamaması için MLCC'lerin kart kenarından uzaklığı.", "sayi", "mm", 0.1, 0.2, 5.0),
            _alan("dfa.fiducial_bosluk_mm", "Fiducial Bakır Boşluğu", "Optik hizalama noktası çevresinde bakır olmaması gereken alan.", "sayi", "mm", 0.1, 0.3, 3.0),
            _alan("dfa.test_pad_min_mm", "Min. Test Noktası Çapı", "Test probunun güvenle temas edebileceği minimum pad çapı.", "sayi", "mm", 0.05, 0.4, 2.0),
            _alan("dfa.test_aralik_mm", "Test Noktaları Arası Adım", "Test noktaları arasında gereken minimum merkez mesafesi.", "sayi", "mm", 0.05, 0.5, 5.0),
            _alan("yerlesim.mcu_kenar_min_mm", "MCU–Kart Kenarı Uzaklığı", "İşlemcinin kart kenarından güvenli içeri mesafesi.", "sayi", "mm", 0.5, 0.0, 15.0),
            _alan("yerlesim.parca_kenar_min_mm", "Parça–Kart Kenarı Uzaklığı", "Herhangi bir bileşenin kart kenarına minimum mesafesi.", "sayi", "mm", 0.1, 0.0, 5.0),
            _alan("yerlesim.alt_yuz_yasak", "Alt Yüzde İstenmeyen Parça Türleri", "Virgülle ayrılmış tür listesi (örn: entegre, kristal).", "liste"),
            _alan("yerlesim.montaj_deligi_min_mm", "Montaj Deliği Alt Çapı", "Bu çaptan büyük delikler vida/montaj deliği sayılır.", "sayi", "mm", 0.1, 1.0, 10.0),
            _alan("yerlesim.delik_cit_via_min", "Montaj Deliği GND Via Çiti", "Her vida deliği çevresinde beklenen en az GND via sayısı.", "tamsayi", "adet", 1, 0, 16),
            _alan("yerlesim.delik_cit_yaricap_mm", "Via Çiti Arama Yarıçapı", "Montaj deliği kenarından kaç mm uzağa kadar GND via aranacağı.", "sayi", "mm", 0.2, 0.5, 10.0),
            _alan("yerlesim.yukseklik_ust_max_mm", "Üst Yüz Maks. Yükseklik Zarfı", "0 ise kapalı; > 0 ise kutuya sığma için üst yüz parça yükseklik sınırı.", "sayi", "mm", 0.5, 0.0, 100.0),
            _alan("yerlesim.yukseklik_alt_max_mm", "Alt Yüz Maks. Yükseklik Zarfı", "0 ise kapalı; > 0 ise alt yüz parça yükseklik sınırı.", "sayi", "mm", 0.5, 0.0, 100.0),
        ],
    },
    {
        "id": "sinyal_rf",
        "ad": "Yüksek Hız, RF & Kristal (SI/PI)",
        "aciklama": "Empedans kontrolü, RF via dikişi, kristal hat boyu, bypass kondansatörü uzaklığı, USB farksal çift ve akım kapasitesi.",
        "alanlar": [
            _alan("kristal.hat_max_mm", "Maks. Kristal Hat Uzunluğu", "Kristal ile MCU pini arasındaki en uzun kabul edilebilir iz boyu.", "sayi", "mm", 0.5, 1.0, 30.0),
            _alan("kristal.via_max", "Kristal Hattı Maks. Via", "Kristal hatlarında izin verilen en fazla via sayısı.", "tamsayi", "adet", 1, 0, 4),
            _alan("kristal.yuk_ayni_yuz", "Yük Kondansatörleri Aynı Yüzde", "Kristal yük kondansatörlerinin kristalle aynı yüzde olmasını zorunlu kılar.", "evet_hayir"),
            _alan("kristal.yuk_dielektrik", "İstenen Kristal Yük Dielektriği", "Virgülle ayrılmış dielektrik listesi (örn: C0G, NP0).", "liste"),
            _alan("dekuplaj.max_mm", "Maks. Bypass Kondansatör Uzaklığı", "Entegre güç pini ile bypass kondansatörü pad kenarı arası mesafe.", "sayi", "mm", 0.1, 0.3, 10.0),
            _alan("dekuplaj.haric", "Dekuplaj Kontrolü Dışı Entegreler", "Virgülle ayrılmış referanslar (örn: U9, U12).", "liste"),
            _alan("usb.uzunluk_farki_max_mm", "USB D+/D− Maks. Boy Farkı", "Farksal çift hatları arasındaki izin verilen boy farkı.", "sayi", "mm", 0.1, 0.1, 10.0),
            _alan("rf.via_max", "RF Hattı Maks. Via", "RF sinyal yolunda izin verilen en fazla via sayısı.", "tamsayi", "adet", 1, 0, 6),
            _alan("rf.genislik_mm", "Hedef RF İz Genişliği", "0 ise yalnız yığından 50 Ω empedans hesabı yapılır; > 0 ise sabit genişlik denetlenir.", "sayi", "mm", 0.05, 0.0, 5.0),
            _alan("rf.gnd_referans", "RF Altında Kesintisiz GND İste", "RF izinin altındaki referans düzleminde kesinti / güç hattı geçişini denetler.", "evet_hayir"),
            _alan("rf.yayilim_adim", "RF Seri Pasif İzleme Adımı", "RF yolunun seri R/L/C/FB üzerinden kaç adım takip edileceği.", "tamsayi", "adım", 1, 1, 8),
            _alan("rf.net_desen", "RF Net Adı Deseni (Regex)", "RF kabul edilecek net adlarını eşleştiren düzenli ifade.", "metin"),
            _alan("rf.konnektor_desen", "RF Konnektör Deseni (Regex)", "SMA, U.FL gibi RF konnektörlerini tanıyan düzenli ifade.", "metin"),
            _alan("rf.haric_desen", "RF Hariç Tutulan Netler (Regex)", "VCC_RF gibi DC besleme hatlarını RF dışı tutan desen.", "metin"),
            _alan("si.rf_empedans_ohm", "Hedef RF Empedansı", "Mikroşerit / CPWG hesabında hedeflenen karakteristik empedans.", "sayi", "Ω", 1.0, 25.0, 120.0),
            _alan("si.empedans_pay", "Empedans Tolerans Payı", "Örn. 0,10 = ±%10 sapmaya kadar kabul.", "sayi", "oran", 0.01, 0.02, 0.30),
            _alan("si.rf_frekans_ghz", "RF Via Dikişi Hedef Frekansı", "λ/20 GND via dikişi aralığı hesabı için üst frekans.", "sayi", "GHz", 0.1, 0.1, 24.0),
            _alan("si.donus_bosluk_mm", "Hızlı Sinyal Dönüş Yolu Boşluğu", "Saat/USB/RF izi altında kesintisiz GND olmayan toplam boy sınırı.", "sayi", "mm", 0.2, 0.2, 10.0),
            _alan("si.kenar_mm", "Hızlı Sinyal–Kart Kenarı", "Saat / RF / USB izinin kart kenarına minimum uzaklığı.", "sayi", "mm", 0.1, 0.2, 5.0),
            _alan("si.ayrik_max_mm", "Farksal Çift Ayrık Yürüme Sınırı", "D+/D− çiftinin ayrı yürümesine izin verilen maksimum uzunluk.", "sayi", "mm", 0.5, 0.5, 25.0),
            _alan("si.hot_loop_max_mm", "Buck/Boost Sıcak Döngü Sınırı", "Giriş kondansatörünün anahtarlamalı regülatör VIN/SW pinine uzaklığı.", "sayi", "mm", 0.5, 1.0, 20.0),
            _alan("si.sicaklik_artisi_c", "İzin Verilen İz Isınması (ΔT)", "IPC-2221 iz akım kapasitesi hesabında izin verilen sıcaklık artışı.", "sayi", "°C", 1.0, 5.0, 60.0),
            _alan("si.bakir_oz", "Varsayılan Bakır Kalınlığı", "Yığın verisi yoksa IPC-2221 hesabında kullanılan bakır ağırlığı.", "sayi", "oz", 0.5, 0.5, 4.0),
            _alan("si.via_akim_a", "Via Başına Akım Kapasitesi", "Güç geçişlerinde tek via'nın taşıyabileceği varsayılan akım.", "sayi", "A", 0.1, 0.2, 5.0),
        ],
    },
    {
        "id": "elektrik_erc",
        "ad": "Elektriksel (ERC), Güç & Kondansatör",
        "aciklama": "Direnç güç payı, mantık seviye uyuşmazlığı, geri besleme bölücüsü, kondansatör gerilim payı ve LDO düşüm payı.",
        "alanlar": [
            _alan("erc.direnc_guc_pay", "Direnç Güç Kullanım Sınırı", "Hesaplanan güç anma gücünün bu oranını aşarsa uyarı verilir (0,5 = %50).", "sayi", "oran", 0.05, 0.10, 1.0),
            _alan("erc.seviye_fark_v", "Mantık Seviyesi Gerilim Farkı", "Farklı beslemeli iki entegre doğrudan bağlıysa uyarı eşiği.", "sayi", "V", 0.1, 0.2, 5.0),
            _alan("erc.fb_pay", "Regülatör FB Gerilim Toleransı", "Geri besleme bölücüsünden hesaplanan çıkış ile net adı fark eşiği.", "sayi", "oran", 0.01, 0.01, 0.25),
            _alan("erc.kristal_parazitik_pf", "Kristal Parazitik Kapasitesi", "MCU pin + PCB izi varsayılan parazitik yük kapasitesi.", "sayi", "pF", 0.5, 0.5, 15.0),
            _alan("erc.kristal_yuk_pay", "Kristal Yük Kapasite Payı", "Etkin yük kapasitesi ile kristal CL değeri arası izin verilen fark.", "sayi", "oran", 0.05, 0.05, 0.50),
            _alan("kondansator.gerilim_pay", "Kondansatör Gerilim Güvenlik Payı", "Anma gerilimi >= bu katsayı × hattın maksimum gerilimi.", "sayi", "×", 0.1, 1.0, 4.0),
            _alan("kondansator.dc_bias_pay", "MLCC DC-Bias Önerilen Pay", "X5R/X7R büyük kondansatörlerde kapasite kaybını önlemek için önerilen katsayı.", "sayi", "×", 0.1, 1.0, 5.0),
            _alan("kondansator.dc_bias_min_uf", "DC-Bias Kontrol Alt Değeri", "Bu kapasiteden büyük X5R/X7R kondansatörlerde DC-bias bilgisi verilir.", "sayi", "µF", 0.1, 0.1, 100.0),
            _alan("kondansator.yasak_dielektrik", "Yasak Kondansatör Dielektrikleri", "Virgülle ayrılmış liste (örn: Y5V, Z5U).", "liste"),
            _alan("kondansator.rf_c0g_max_pf", "RF C0G Zorunlu Üst Sınırı", "RF yolunda bu değerin altındaki kondansatörler C0G/NP0 olmalıdır.", "sayi", "pF", 10.0, 10.0, 10000.0),
            _alan("ldo.pay_min_v", "LDO Minimum Düşüm Payı", "Vin_min − Vout − Vdropout için en az güvenlik payı.", "sayi", "V", 0.05, 0.0, 2.0),
        ],
    },
    {
        "id": "parca_bom",
        "ad": "Parça, Kılıf, BOM & Zorunlu Öğeler",
        "aciklama": "Yasak kılıflar, standart değer serisi, zorunlu BOM parametreleri ve kartta bulunması gereken temel elemanlar.",
        "alanlar": [
            _alan("kilif.yasak", "Yasak Pasif Kılıfları", "El veya standart dizgi için istenmeyen küçük kılıflar (örn: 0402, 0201).", "liste"),
            _alan("kilif.led", "Tercih Edilen LED Kılıfları", "İzin verilen LED kılıf kodları (örn: 0805, 0603).", "liste"),
            _alan("deger.seri", "Standart Değer Serisi", "Pasif bileşen değerleri için standart seri (E6, E12, E24, E96).", "metin"),
            _alan("parametre.zorunlu", "Zorunlu BOM Alanları", "Her parçada dolu olması beklenen alanlar (uretici, mpn, lcsc).", "liste"),
            _alan("zorunlu.fiducial_min", "En Az Fiducial Sayısı", "Otomatik SMD dizgi hizalaması için önerilen fiducial adedi.", "tamsayi", "adet", 1, 0, 8),
            _alan("zorunlu.led_min", "En Az Gösterge/Güç LED'i", "Kartta bulunması beklenen minimum LED adedi.", "tamsayi", "adet", 1, 0, 8),
            _alan("zorunlu.test_noktasi_min", "En Az Test Noktası", "Kartta bulunması beklenen minimum test noktası adedi.", "tamsayi", "adet", 1, 0, 10),
            _alan("zorunlu.swd_desen", "Programlama (SWD) Net Deseni", "MCU programlama pinlerini arayan düzenli ifade.", "metin"),
            _alan("zorunlu.uart_desen", "Seri Hat (UART) Net Deseni", "UART TX/RX hatlarını tanıyan düzenli ifade.", "metin"),
        ],
    },
]


def _birlestir(a, b):
    out = copy.deepcopy(a)
    for k, v in b.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _birlestir(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def _toml_anahtar(k: str) -> str:
    return k if _BARE_KEY.fullmatch(k) else json.dumps(k, ensure_ascii=False)


def _toml_deger(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        s = repr(round(v, 6))
        if "." not in s and "e" not in s and "E" not in s:
            s += ".0"
        return s
    if isinstance(v, str):
        return json.dumps(v, ensure_ascii=False)
    if isinstance(v, list):
        return "[" + ", ".join(_toml_deger(x) for x in v) + "]"
    return json.dumps(str(v), ensure_ascii=False)


def toml_yaz(veri: dict) -> str:
    """Sözlük yapısını geçerli, okunabilir TOML metnine çevirir ve ayrıştırarak doğrular."""
    satir: list[str] = ["# BoardAudit-DRC web arayüzünden kaydedilen kurallar", ""]

    def _tablo_yaz(onek: list[str], d: dict):
        skaler = []
        alt_sozluk = []
        dizi_tablo = []
        for k, v in d.items():
            if str(k).startswith("_") or v is None:
                continue
            if isinstance(v, dict):
                alt_sozluk.append((k, v))
            elif isinstance(v, list) and v and all(isinstance(x, dict) for x in v):
                dizi_tablo.append((k, v))
            elif isinstance(v, list) and not v and k in ("yoksay",):
                continue
            else:
                skaler.append((k, v))
        if skaler:
            if onek:
                satir.append("[" + ".".join(_toml_anahtar(p) for p in onek) + "]")
            for k, v in skaler:
                satir.append(f"{_toml_anahtar(str(k))} = {_toml_deger(v)}")
            satir.append("")
        for k, v in alt_sozluk:
            _tablo_yaz(onek + [str(k)], v)
        for k, lst in dizi_tablo:
            baslik = ".".join(_toml_anahtar(p) for p in onek + [str(k)])
            for oge in lst:
                satir.append(f"[[{baslik}]]")
                for ok, ov in oge.items():
                    if ov is None or str(ok).startswith("_"):
                        continue
                    satir.append(f"{_toml_anahtar(str(ok))} = {_toml_deger(ov)}")
                satir.append("")

    _tablo_yaz([], veri)
    metin = "\n".join(satir).rstrip() + "\n"
    tomllib.loads(metin)  # geçerlilik doğrulaması
    return metin


def temiz_kopya(K: dict) -> dict:
    """İç (_ ile başlayan) alanları ayıklayarak JSON/TOML serileştirilebilir kopya döndürür."""
    out = {}
    for k, v in K.items():
        if str(k).startswith("_"):
            continue
        out[k] = temiz_kopya(v) if isinstance(v, dict) else copy.deepcopy(v)
    return out


def kaydet(veri: dict, hedef_yol: Path) -> Path:
    """Kuralları doğrulanmış TOML olarak atomik biçimde diske yazar."""
    metin = toml_yaz(temiz_kopya(veri))
    hedef_yol = Path(hedef_yol)
    hedef_yol.parent.mkdir(parents=True, exist_ok=True)
    tmp = hedef_yol.with_suffix(hedef_yol.suffix + ".tmp")
    tmp.write_text(metin, "utf-8")
    os.replace(tmp, hedef_yol)
    return hedef_yol


def md_blogu(md_yolu):
    txt = Path(md_yolu).read_text("utf-8")
    m = _BLOK.search(txt)
    if not m:
        return None, None
    guncel = re.search(r"^updated:\s*(\S+)", txt, re.M)
    return tomllib.loads(m.group(1)), (guncel.group(1) if guncel else "?")


def yukle(proje_klasoru=None, kural_yolu=None, profil=None):
    ky = Path(kural_yolu) if kural_yolu else KURAL_SAYFASI
    kaynak = []
    temel = tomllib.loads(VARSAYILAN.read_text("utf-8"))
    temel.setdefault("gerber", copy.deepcopy(GERBER_VARSAYILAN))
    if ky is not None:
        blok, tarih = None, None
        try:
            if ky.suffix.lower() == ".toml":
                blok = tomllib.loads(ky.read_text("utf-8"))
            else:
                blok, tarih = md_blogu(ky)
        except FileNotFoundError:
            blok, tarih = None, None
        if blok is not None:
            K = _birlestir(temel, blok)
            kaynak.append(f"{ky} (updated {tarih})" if tarih else str(ky))
        else:
            K = temel
            kaynak.append(f"UYARI: {ky} içinde geçerli kural bulunamadı; paketteki varsayilan.toml kullanıldı")
    else:
        K = temel
        kaynak.append("varsayilan.toml (paket varsayılanları)")
    if KULLANICI_AYARLARI.exists():
        try:
            K = _birlestir(K, tomllib.loads(KULLANICI_AYARLARI.read_text("utf-8")))
            kaynak.append("Web Genel Ayarları")
        except Exception:
            pass
    if profil and profil in PROFILLER and PROFILLER[profil]["kurallar"]:
        K = _birlestir(K, PROFILLER[profil]["kurallar"])
        kaynak.append(f"Profil: {PROFILLER[profil]['ad']}")
    if proje_klasoru:
        pk = Path(proje_klasoru)
        for ad_toml in ("boardaudit.toml", "kartdenetim.toml"):
            pt = pk / ad_toml
            if pt.exists():
                K = _birlestir(K, tomllib.loads(pt.read_text("utf-8")))
                kaynak.append(str(pt))
                break
    K["_kaynak"] = kaynak
    K["_profil"] = profil or "varsayilan"
    return K
