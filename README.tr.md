# BoardAudit-DRC

<img src="boardaudit_drc/ui/logo.png" width="96" alt="BoardAudit-DRC logosu">

[![CI](https://github.com/cemmgrgn/BoardAudit-DRC/actions/workflows/ci.yml/badge.svg)](https://github.com/cemmgrgn/BoardAudit-DRC/actions/workflows/ci.yml)
[![Web Uygulaması](https://img.shields.io/badge/web%20uygulamas%C4%B1-GitHub%20Pages%20(Pyodide)-22c55e.svg)](https://cemmgrgn.github.io/BoardAudit-DRC/)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

🇬🇧 [English Documentation](README.md) · 🌐 **[Tarayıcıda Hemen Dene (GitHub Pages / WebAssembly)](https://cemmgrgn.github.io/BoardAudit-DRC/)**

Altium Designer (`PrjPcb`, `PcbDoc`, `SchDoc`), KiCad 6–9 (`.kicad_pro`, `.kicad_pcb`, `.kicad_sch`) ve RS-274X / Excellon Gerber setleri için yerel, çevrimdışı çalışan otomatik şema, PCB, DRC/DFM, ERC, DFA ve SI/PI denetçisi.

---

## Ekran Görüntüleri

| Genel Bakış ve Kart Özellikleri | Etkileşimli 2B PCB ve Bulgular |
| :---: | :---: |
| ![Genel Bakış ve Kart Özellikleri](docs/screenshots/overview.png) | ![Etkileşimli 2B PCB Görünümü](docs/screenshots/pcb-2d.png) |

| Uygulama İçi Gerber DFM ve 3B WebGL | Web Kurallar ve Üretici Profilleri |
| :---: | :---: |
| ![Gerber DFM ve 3B WebGL](docs/screenshots/gerber-3d.png) | ![Kurallar ve Ayarlar Düzenleyici](docs/screenshots/rules-editor.png) |

---

## Öne Çıkan Özellikler

- **Salt Okunur CAD Okuyucuları:** Harici CAD yazılımı gerektirmeden Altium ikili OLE (`PrjPcb`, `PcbDoc`, `SchDoc`) ve KiCad 6–9 S-expression (`.kicad_pro`, `.kicad_pcb`, `.kicad_sch`, 4+ katman stackup dahil) dosyalarını doğrudan okur.
- **Kapsamlı Tasarım & Üretim Denetimleri:**
  - **JLCPCB / Üretici DRC:** Kısa devre, bağlanmamış net, iz/pad/via/kenar açıklıkları, via/PTH/NPTH halka ve delik sınırları, asılı iz (stub), yarım delik (castellated), altın parmak, serigrafi.
  - **Yerleşim & Şema (PCB / SCH):** Kristal hat uzunluğu/via/C0G kontrolü, dekuplaj kondansatörü uzaklığı, RF yolu (via, GND referans, CPWG / Hammerstad-Jensen empedans, GND via dikişi), USB farksal çift, kondansatör gerilim / DC-bias / dielektrik, LDO düşüm payı, kılıf, E12 ve yasak parça kuralları.
  - **ERC, DFA, SI/PI:** Boş/güç/tek-pinli netler, I2C pull-up, BOOT0/NRST, LED direnci, USB-C CC, ESD, MCU VCAP/VDDA, ayarlı regülatör FB bölücü hesabı, kristal CL uyumu, mantık seviyesi, ters kutup koruması, via-in-pad, mezar taşı, aç termal, BGA, polarite/yükseklik zarfı, dönüş yolu boşluğu, buck/boost hot-loop, IPC-2221 akım kapasitesi.
  - **Gerber DFM & IPC-D-356:** RS-274X/X2 ve Excellon okuyucu, bakır genişlik/açıklık/asit tuzağı, maske köprüsü/açık iz, bakır dengesi, ada, pasta oranı, IPC-D-356 ↔ Gerber kısa/açık devre çapraz doğrulaması ve piksel XOR revizyon farkı.
- **Kart Özellikleri & Uygulama İçi Gerber Üretici:** Geometri, katman yığını, bakır yoğunluğu, matkap dağılımı, JLCPCB maliyet/proses tetikleyicileri, 100×100 mm panel verim hesabı, 0–100 hazırlık puanı ve CAD açmadan doğrudan RS-274X/Excellon/IPC-D-356/ZIP üretimi.
- **BOM / CPL / NeoDen YY1:** JLCPCB BOM ve paket bazlı dönüş ofsetli CPL CSV çıktıları, NeoDen YY1 PnP CSV dışa aktarımı ve çevrimdışı öncelikli yerel LCSC önbelleği.
- **Yerel Web Paneli:** Python standart HTTP sunucusu (`127.0.0.1`, oturum anahtarlı CSRF/DNS-rebinding korumalı), tarayıcıdan sürükle-bırak `.PcbDoc` / `.kicad_pcb` / `.zip` yükleme, etkileşimli 2B PCB + net/parça cross-probing, WebGL 3B Gerber görünümü, üretici kural profilleri ve tam web **Kurallar & Ayarlar** düzenleyicisi.
- **CI / GitHub Actions Desteği:** `--json`, `--markdown`, `--profil`, `--hata-varsa-cik` seçenekleri ve doğrudan kullanılabilir Composite GitHub Action (`action.yml`).

---

## Kurulum

Gereksinim: **Python 3.11+**

```bash
git clone https://github.com/cemmgrgn/BoardAudit-DRC.git
cd BoardAudit-DRC
pip install -e .
```

Geliştirme ve test bağımlılıklarıyla birlikte:

```bash
pip install -e ".[dev]"
```

---

## Kullanım

### 0. Tarayıcıda Kurulumsuz Çalıştırma (GitHub Pages / Pyodide)

Doğrudan **[https://cemmgrgn.github.io/BoardAudit-DRC/](https://cemmgrgn.github.io/BoardAudit-DRC/)** adresini açabilirsiniz. Tüm Python motoru (`boardaudit_drc`, `olefile`, `shapely`, `numpy`, `Pillow`) Pyodide WebAssembly ile tamamen tarayıcınızda çalışır — dosyalarınız hiçbir sunucuya gönderilmez. Açık kaynak Altium ve KiCad 9 örnek kartları hazır gelir; kendi `.PcbDoc`, `.PrjPcb`, `.SchDoc`, `.kicad_pcb` veya Gerber `.zip` dosyalarınızı sürükleyip bırakabilirsiniz.

### 1. Yerel Web Paneli (Python)

```bash
boardaudit-drc
# veya:
python -m boardaudit_drc
```

Windows'ta `BoardAudit-DRC.bat` dosyasına çift tıklayabilirsiniz. Sunucu `http://127.0.0.1:8765` (doluysa sonraki boş port) adresinde açılır. Kalıcı kart listesi için `boards.example.toml` dosyasını `boards.toml` olarak kopyalayabilirsiniz (`boards.toml` ve `kartlar.toml` `.gitignore` içindedir).

### 2. Komut Satırı (CLI)

```bash
# Depodaki MIT lisanslı açık kaynak Altium veya KiCad 9 örnek projelerini denetle (HTML + JSON)
boardaudit-drc examples/altium_mpu6050/MPU6050_Breakout.PrjPcb --acma
boardaudit-drc examples/kicad9_mspm0/TI-MSP-KICAD9-TUTORIAL.kicad_pro --acma

# Üretici profili ve Markdown çıktısı ile CI modu
boardaudit-drc examples/kicad9_mspm0/TI-MSP-KICAD9-TUTORIAL.kicad_pro --profil jlcpcb_standart --markdown --hata-varsa-cik

# JSON çıktı
boardaudit-drc path/to/project.PrjPcb --json --cikti ./raporlar

# Özel kural dosyası (.toml veya `toml boardaudit` bloğu içeren .md)
boardaudit-drc path/to/board.PcbDoc --kurallar kurallar.toml --acma

# boards.toml içindeki tüm kartları panelsiz denetle
boardaudit-drc --hepsi --acma
```

---

## GitHub Actions ile Kullanım

```yaml
name: PCB Denetim

on: [push, pull_request]

jobs:
  pcb-audit:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7

      - name: BoardAudit-DRC çalıştır
        id: audit
        uses: cemmgrgn/BoardAudit-DRC@main
        with:
          path: hardware/kart.kicad_pcb
          profile: jlcpcb_standart
          fail-on-error: "true"
          step-summary: "true"

      - name: HTML & JSON raporunu yükle
        if: always()
        uses: actions/upload-artifact@v7
        with:
          name: boardaudit-report
          path: ${{ steps.audit.outputs.report-dir }}
```

---

## Kurallar ve Özelleştirme

Kurallar şu öncelik sırasıyla birleştirilir:

1. `boardaudit_drc/varsayilan.toml` (paket varsayılanları)
2. `--kurallar` veya `BOARDAUDIT_RULES` ortam değişkeniyle verilen harici `.toml` / `.md` dosyası
3. `kullanici_kurallar.toml` (web arayüzündeki **Kurallar & Ayarlar → Tüm Kartlar** kaydı)
4. Seçili üretici profili (`jlcpcb_standart`, `jlcpcb_hassas`, `pcbway`, `atolye_cnc`)
5. Proje klasöründeki `boardaudit.toml` (karta özel eşikler ve `[[yoksay]]` gerekçeli istisnaları; geriye dönük uyumluluk için `kartdenetim.toml` da desteklenir)

---

## Örnek Projeler

`examples/` klasöründe hemen denemek için MIT lisanslı açık kaynak referans tasarımlar yer alır:

- `examples/altium_mpu6050/` — [pms67/MPU6050_Breakout](https://github.com/pms67/MPU6050_Breakout) (Altium Designer, MIT Lisansı)
- `examples/kicad9_mspm0/` — [pms67/kicad9-ti-mspm0-tutorial](https://github.com/pms67/kicad9-ti-mspm0-tutorial) (KiCad 9, MIT Lisansı)
- `examples/kicad_sample/` — deterministik birim testleri için küçük sentetik KiCad 8 kartı

---

## Testler

```bash
pytest -v
python tests/test_boardaudit.py
node --check boardaudit_drc/ui/uygulama.js
node --check boardaudit_drc/ui/gerber.js
node --check boardaudit_drc/ui/ayarlar.js
node --check web/pyodide_bridge.js
node --check web/pyodide_worker.js
```

---

## Lisans

Bu proje [MIT Lisansı](LICENSE) altında lisanslanmıştır.
