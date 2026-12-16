"""BoardAudit-DRC yerel web uygulaması.

`python -m boardaudit_drc` (ya da BoardAudit-DRC.bat) yalnız bu bilgisayardan erişilen bir sunucu başlatır
(127.0.0.1) ve paneli tarayıcıda açar. Tasarım dosyaları diskten okunur, hiçbir yere gönderilmez.
Yalnız Python standart kütüphanesi ve olefile kullanılır.

Güvenlik: sunucu 127.0.0.1'e bağlanır; Host başlığı localhost olmayan istekler (DNS rebinding) ve
başlangıçta üretilen oturum anahtarını taşımayan API istekleri (başka sitelerden gelen CSRF) reddedilir.
"""
from __future__ import annotations

import copy
import datetime as dt
import json
import mimetypes
import os
import re
import secrets
import socket
import subprocess
import sys
import threading
import tomllib
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import __version__, denetimler, kurallar, rapor
from .__main__ import KARTLAR, KOK, yukle

ARAYUZ = Path(__file__).with_name("ui")
RAPORLAR = KOK / "raporlar"
ANAHTAR = secrets.token_urlsafe(24)
_ID_RE = re.compile(r"^[a-z0-9-]+$")
_kilit = threading.Lock()
_gerber_kilit = threading.Lock()


# --------------------------------------------------------------------------- kart listesi
def slug(ad):
    s = ad.lower().translate(str.maketrans("çğıöşüâî", "cgiosuai"))
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-") or "kart"


def kartlar():
    if not KARTLAR.exists():
        return []
    out = []
    for k in tomllib.loads(KARTLAR.read_text("utf-8")).get("kart", []):
        k = dict(k)
        k.setdefault("ad", Path(k["yol"]).stem)
        k["id"] = slug(k["ad"])
        out.append(k)
    return out


def _toml_dizgi(s):
    if "'" not in s and not any(ord(c) < 32 for c in s):
        return "'" + s + "'"
    return json.dumps(s, ensure_ascii=False)


def _atomik_yaz(yol: Path, icerik: str):
    tmp = yol.with_suffix(yol.suffix + ".tmp")
    tmp.write_text(icerik, "utf-8")
    os.replace(tmp, yol)


def kart_ekle(yol, ad=None, pcb=None):
    yol = Path(yol.strip().strip('"'))
    if not yol.exists():
        raise ValueError(f"Bu yol yok: {yol}")
    from .__main__ import _bul
    hedef = _bul(yol)                       # klasörse içindeki projeyi bul
    ad = (ad or "").strip() or hedef.stem
    kid = slug(ad)
    blok = f"\n[[kart]]\nad = {_toml_dizgi(ad)}\nyol = {_toml_dizgi(str(hedef))}\n"
    if pcb:
        blok += f"pcb = {_toml_dizgi(str(Path(pcb.strip().strip(chr(34)))))}\n"
    with _kilit:
        if any(k["id"] == kid for k in kartlar()):
            raise ValueError(f"'{ad}' adında bir kart zaten var; başka bir ad verin.")
        metin = KARTLAR.read_text("utf-8") if KARTLAR.exists() else "# BoardAudit-DRC kartları\n"
        yeni = metin.rstrip("\n") + "\n" + blok
        tomllib.loads(yeni)                 # diske yazmadan önce doğrula
        _atomik_yaz(KARTLAR, yeni)
    return kid


def kart_sil(kid):
    with _kilit:
        if not KARTLAR.exists():
            raise ValueError("Kart bulunamadı.")
        metin = KARTLAR.read_text("utf-8")
        parcalar = re.split(r"(?m)^(?=\[\[kart\]\])", metin)
        kalan = []
        silindi = False
        for p in parcalar:
            if p.startswith("[[kart]]"):
                kayit = tomllib.loads(p).get("kart", [{}])[0]
                ad = kayit.get("ad") or Path(kayit.get("yol", "")).stem
                if slug(ad) == kid:
                    silindi = True
                    continue
            kalan.append(p)
        if not silindi:
            raise ValueError("Kart bulunamadı.")
        _atomik_yaz(KARTLAR, "".join(kalan).rstrip("\n") + "\n")


# --------------------------------------------------------------------------- denetim
def _onbellek(kid):
    if not _ID_RE.fullmatch(kid or ""):
        raise ValueError("Geçersiz kart kimliği.")
    f = (RAPORLAR / f"{kid}.panel.json").resolve()
    if f.parent != RAPORLAR.resolve():
        raise ValueError("Geçersiz kart kimliği.")
    return f


def denetle(kid, profil=None):
    from . import jlc, lcsc, ozellikler
    k = next((k for k in kartlar() if k["id"] == kid), None)
    if k is None:
        raise ValueError("Kart bulunamadı.")
    T, klasor = yukle(k["yol"], pcb=k.get("pcb"), ad=k["ad"])
    K = kurallar.yukle(klasor, profil=profil)
    if k.get("kurallar"):
        K = kurallar._birlestir(K, copy.deepcopy(k["kurallar"]))
        K["_kaynak"] = K["_kaynak"] + ["kartlar.toml (karta özel)"]
    B, C = denetimler.calistir(T, K)
    rapor.yaz(T, B, K, C, RAPORLAR)                  # statik HTML + JSON + arşiv
    x0, y0, x1, y1 = T.kenar_kutusu() if T.pcb_var else (0, 0, 0, 0)
    oz = ozellikler.hesapla(T, B, K, C)
    ofset = jlc.ofset_yukle(K, klasor)
    bom_ham, cpl_ham, _ = jlc.satirlar(T, ofset=ofset)
    bom_zengin = []
    for s in bom_ham:
        kayit = lcsc.bul(s["LCSC Part #"]) if s["LCSC Part #"] else None
        refs_l = [x for x in s["Designator"].split(",") if x]
        bom_zengin.append(dict(
            deger=s["Comment"], refler=s["Designator"], adet=len(refs_l), kilif=s["Footprint"],
            lcsc=s["LCSC Part #"], basic=kayit.get("basic") if kayit else None,
            stok=kayit.get("stok") if kayit else None,
        ))
    veri = dict(
        id=kid, ad=T.ad, zaman=dt.datetime.now().isoformat(timespec="seconds"), kaynak=T.kaynak,
        profil=K.get("_profil", "varsayilan"),
        dosyalar=T.dosyalar, notlar=T.notlar, kurallar=K.get("_kaynak", []),
        ozet={s: sum(1 for b in B if b.seviye == s) for s in rapor.SEV},
        kart=dict(parca=len(T.parcalar), net=len(T.netler()), iz=len(T.izler), via=len(T.vialar),
                  katman=[k_ for k_, _ in T.katmanlar], en=round(x1 - x0, 2), boy=round(y1 - y0, 2),
                  kutu=[round(x0, 3), round(y0, 3), round(x1, 3), round(y1, 3)],
                  pcb=T.pcb_var, y_yukari=T.y_yukari),
        ozellikler=oz,
        bom=bom_zengin,
        cpl=cpl_ham,
        netler=sorted(n for n in T.netler() if n)[:2000],
        parcalar=sorted(T.parcalar)[:2000],
        bulgular=[b.sozluk() for b in B],
        yoksayilan=[dict(b.sozluk(), neden=nd) for b, nd in getattr(C, "yoksayilan", [])],
        svg=dict(T=rapor._svg(T, B, "T"), B=rapor._svg(T, B, "B")) if T.pcb_var else None,
        rapor_html=f"/rapor/{rapor_adi(T.ad)}.html",
    )
    RAPORLAR.mkdir(exist_ok=True)
    _onbellek(kid).write_text(json.dumps(veri, ensure_ascii=False), "utf-8")
    return veri


def rapor_adi(ad):
    return "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in ad)


def gecmis(kid):
    k = next((k for k in kartlar() if k["id"] == kid), None)
    if k is None:
        return []
    ad = rapor_adi(k["ad"])
    out = []
    for f in sorted((RAPORLAR / "arsiv").glob(f"{ad}_*.json")):
        try:
            j = json.loads(f.read_text("utf-8"))
            out.append(dict(zaman=j["zaman"], ozet=j["ozet"]))
        except Exception:
            continue
    return out[-40:]


def fark(kid):
    """Arşivdeki son iki denetim arasındaki yeni ve çözülen bulgular."""
    k = next((k for k in kartlar() if k["id"] == kid), None)
    if k is None:
        return None
    ad = rapor_adi(k["ad"])
    dosyalar = sorted((RAPORLAR / "arsiv").glob(f"{ad}_*.json"))
    if len(dosyalar) < 2:
        return None
    try:
        eski = json.loads(dosyalar[-2].read_text("utf-8"))
        yeni = json.loads(dosyalar[-1].read_text("utf-8"))
        return rapor.fark_hesapla(eski, yeni)
    except Exception:
        return None


def _proje_toml(klasor: Path) -> Path:
    """Proje klasöründeki kural dosyasını döndürür (mevcutsa kartdenetim.toml, değilse boardaudit.toml)."""
    yeni = klasor / "boardaudit.toml"
    eski = klasor / "kartdenetim.toml"
    if yeni.exists() or not eski.exists():
        return yeni
    return eski


def yoksay_ekle(kid, kod, net=None, ref=None, baslik=None, neden=""):
    """Kartın proje klasöründeki boardaudit.toml dosyasına [[yoksay]] kuralı ekler."""
    k = next((k for k in kartlar() if k["id"] == kid), None)
    if k is None:
        raise ValueError("Kart bulunamadı.")
    if not any((kod, net, ref, baslik)):
        raise ValueError("En az bir eşleşme ölçütü (kod/net/ref/baslik) gerekli.")
    hedef = Path(k["yol"])
    klasor = hedef if hedef.is_dir() else hedef.parent
    toml_yol = _proje_toml(klasor)
    satir = ["\n[[yoksay]]"]
    if kod:
        satir.append(f"kod = {_toml_dizgi(str(kod))}")
    if net:
        satir.append(f"net = {_toml_dizgi(str(net))}")
    if ref:
        satir.append(f"ref = {_toml_dizgi(str(ref))}")
    if baslik:
        satir.append(f"baslik = {_toml_dizgi(str(baslik))}")
    satir.append(f"neden = {_toml_dizgi(str(neden or 'Panelden yoksayıldı'))}")
    blok = "\n".join(satir) + "\n"
    with _kilit:
        mevcut = toml_yol.read_text("utf-8") if toml_yol.exists() else "# BoardAudit-DRC karta özel eşikler\n"
        yeni = mevcut.rstrip("\n") + "\n" + blok
        tomllib.loads(yeni)
        _atomik_yaz(toml_yol, yeni)
    return str(toml_yol)


def liste():
    out = []
    for k in kartlar():
        son = None
        f = _onbellek(k["id"])
        if f.exists():
            try:
                j = json.loads(f.read_text("utf-8"))
                son = dict(zaman=j["zaman"], ozet=j["ozet"])
            except Exception:
                pass
        out.append(dict(id=k["id"], ad=k["ad"], yol=k["yol"], pcb=k.get("pcb"), son=son,
                        mevcut=Path(k["yol"]).exists(), ozel=bool(k.get("kurallar"))))
    return out


def yoksay_sil(kid, indeks):
    """Kartın proje klasöründeki boardaudit.toml dosyasından belirtilen [[yoksay]] kuralını siler."""
    k = next((k for k in kartlar() if k["id"] == kid), None)
    if k is None:
        raise ValueError("Kart bulunamadı.")
    hedef = Path(k["yol"])
    klasor = hedef if hedef.is_dir() else hedef.parent
    toml_yol = _proje_toml(klasor)
    if not toml_yol.exists():
        raise ValueError("Bu kartta kayıtlı istisna yok.")
    idx = int(indeks)
    with _kilit:
        veri = tomllib.loads(toml_yol.read_text("utf-8"))
        lst = list(veri.get("yoksay") or [])
        if idx < 0 or idx >= len(lst):
            raise ValueError("Geçersiz istisna sırası.")
        lst.pop(idx)
        if lst:
            veri["yoksay"] = lst
        else:
            veri.pop("yoksay", None)
        kurallar.kaydet(veri, toml_yol)
    return str(toml_yol)


def ayarlar_getir(kid=None, profil=None):
    """Web ayar düzenleyicisi için şema, etkin değerler ve kaynak bilgilerini döndürür."""
    klasor = None
    kart_ozel_var = False
    if kid and kid != SERBEST:
        k = next((k for k in kartlar() if k["id"] == kid), None)
        if k is not None:
            hedef = Path(k["yol"])
            klasor = hedef if hedef.is_dir() else hedef.parent
            kart_ozel_var = (klasor / "boardaudit.toml").exists() or (klasor / "kartdenetim.toml").exists()
    K = kurallar.yukle(klasor, profil=profil)
    deg = kurallar.temiz_kopya(K)
    deg.setdefault("gerber", copy.deepcopy(kurallar.GERBER_VARSAYILAN))
    deg.setdefault("gerilim", {}).setdefault("net", [])
    deg.setdefault("akim", {}).setdefault("net", [])
    deg.setdefault("yasak_parca", {})
    deg.setdefault("cpl", {}).setdefault("ofset", {})
    deg.setdefault("yoksay", [])
    return dict(
        sema=kurallar.SEMA,
        degerler=deg,
        kaynak=K.get("_kaynak", []),
        profil=K.get("_profil", "varsayilan"),
        profiller=[dict(id=pk, ad=pv["ad"], aciklama=pv["aciklama"], kurallar=pv["kurallar"])
                   for pk, pv in kurallar.PROFILLER.items()],
        genel_ozel_var=kurallar.KULLANICI_AYARLARI.exists(),
        kart_ozel_var=kart_ozel_var,
        kart_id=kid if klasor is not None else None,
    )


def ayarlar_kaydet(kapsam, yeni_kurallar=None, kid=None, sifirla=False):
    """Web arayüzünden değiştirilen kuralları 'genel' (kullanici_kurallar.toml) veya 'kart' (boardaudit.toml) olarak kaydeder."""
    if kapsam not in ("genel", "kart"):
        raise ValueError("Kapsam 'genel' veya 'kart' olmalıdır.")
    if kapsam == "genel":
        hedef_yol = kurallar.KULLANICI_AYARLARI
    else:
        k = next((k for k in kartlar() if k["id"] == kid), None)
        if k is None:
            raise ValueError("Karta özel kayıt için geçerli bir kart seçili olmalıdır.")
        p = Path(k["yol"])
        hedef_yol = _proje_toml(p if p.is_dir() else p.parent)
    with _kilit:
        if sifirla:
            if hedef_yol.exists():
                hedef_yol.unlink()
            return dict(tamam=True, sifirlandi=True, dosya=str(hedef_yol))
        if not isinstance(yeni_kurallar, dict):
            raise ValueError("Geçersiz kural nesnesi.")
        kurallar.kaydet(yeni_kurallar, hedef_yol)
    return dict(tamam=True, sifirlandi=False, dosya=str(hedef_yol))


def kart_yukle(dosyalar, ad=None):
    """Tarayıcıdan sürüklenip bırakılan veya seçilen Altium/KiCad/Gerber dosyalarını (veya ZIP) işler."""
    import base64
    import shutil
    import zipfile
    from . import gerber
    if not dosyalar or not isinstance(dosyalar, list):
        raise ValueError("En az bir dosya yüklemelisiniz.")
    kok_yuk = (RAPORLAR / "yuklenen").resolve()
    kok_yuk.mkdir(parents=True, exist_ok=True)
    ilk_ad = Path(str(dosyalar[0].get("ad", "kart"))).stem
    temel_ad = (ad or "").strip() or ilk_ad or "yuklenen-kart"
    kid_aday = slug(temel_ad)
    hedef = (kok_yuk / kid_aday).resolve()
    say = 2
    while hedef.exists() or any(k["id"] == kid_aday for k in kartlar()):
        kid_aday = f"{slug(temel_ad)}-{say}"
        hedef = (kok_yuk / kid_aday).resolve()
        say += 1
    if kok_yuk not in hedef.parents:
        raise ValueError("Geçersiz dosya adı.")
    hedef.mkdir(parents=True, exist_ok=True)

    toplam_boyut = 0
    maks_boyut = 250 * 1024 * 1024
    try:
        for f in dosyalar:
            dosya_ad = Path(str(f.get("ad", ""))).name
            if not dosya_ad or dosya_ad.startswith("."):
                continue
            ham = base64.b64decode(f.get("veri", ""))
            toplam_boyut += len(ham)
            if toplam_boyut > maks_boyut:
                raise ValueError("Toplam yükleme boyutu 250 MB sınırını aşıyor.")
            if dosya_ad.lower().endswith(".zip"):
                z_yol = hedef / dosya_ad
                z_yol.write_bytes(ham)
                with zipfile.ZipFile(z_yol) as zf:
                    ic_toplam = 0
                    for info in zf.infolist():
                        if info.is_dir():
                            continue
                        ic_toplam += info.file_size
                        if ic_toplam > maks_boyut:
                            raise ValueError("ZIP içeriği 250 MB sınırını aşıyor.")
                        alt_ad = Path(info.filename).name
                        if not alt_ad or alt_ad.startswith("."):
                            continue
                        (hedef / alt_ad).write_bytes(zf.read(info))
                z_yol.unlink()
            else:
                (hedef / dosya_ad).write_bytes(ham)

        cad_uz = (".prjpcb", ".pcbdoc", ".schdoc", ".kicad_pro", ".kicad_pcb", ".kicad_sch")
        cad_var = any(p.is_file() and p.suffix.lower() in cad_uz for p in hedef.iterdir())
        if cad_var:
            gorunen_ad = temel_ad if slug(temel_ad) == kid_aday else f"{temel_ad} ({say - 1})"
            kid = kart_ekle(str(hedef), ad=gorunen_ad)
            return dict(tur="kart", id=kid, ad=gorunen_ad)
        # CAD projesi değilse Gerber seti olarak denetle
        g_veri = gerber_denetle(SERBEST, yol=str(hedef))
        return dict(tur="gerber", veri=g_veri)
    except Exception:
        shutil.rmtree(hedef, ignore_errors=True)
        raise


def _varsayilan_kural_dosyasi() -> Path:
    if kurallar.KURAL_SAYFASI is not None:
        return kurallar.KURAL_SAYFASI
    if kurallar.KULLANICI_AYARLARI.exists():
        return kurallar.KULLANICI_AYARLARI
    return kurallar.VARSAYILAN


def _sistemde_ac(hedef: str):
    if sys.platform.startswith("win"):
        os.startfile(hedef)
    elif sys.platform == "darwin":
        subprocess.Popen(["open", hedef])
    else:
        subprocess.Popen(["xdg-open", hedef])


def esikler():
    K = kurallar.yukle()
    goster = {b: v for b, v in K.items() if not b.startswith("_") and isinstance(v, dict) and b != "gerilim"}
    return dict(kaynak=K.get("_kaynak", []), yol=str(_varsayilan_kural_dosyasi()), bolumler=goster,
                gerilim=K.get("gerilim", {}).get("net", []))


# --------------------------------------------------------------------------- Gerber
GERBER = RAPORLAR / "gerber"
SERBEST = "serbest"          # karta bağlı olmayan Gerber denetimi


def _gerber_klasor(kid):
    if kid != SERBEST and not any(k["id"] == kid for k in kartlar()):
        raise ValueError("Kart bulunamadı.")
    d = GERBER / kid
    d.mkdir(parents=True, exist_ok=True)
    return d


def gerber_denetle(kid, yol=None, dosyalar=None):
    """Gerber setini çözümler. Kaynak: yüklenen dosyalar (base64), yerel bir klasör / zip yolu ya da
    kartın proje klasöründeki Altium 'Project Outputs' / KiCad gerber klasörü (otomatik bulunur)."""
    with _gerber_kilit:
        return _gerber_denetle_ic(kid, yol=yol, dosyalar=dosyalar)


def _gerber_denetle_ic(kid, yol=None, dosyalar=None):
    import base64
    import shutil
    import time
    from . import gerber
    d = _gerber_klasor(kid)
    k = next((k for k in kartlar() if k["id"] == kid), None)
    girdi = d / "girdi"
    if dosyalar:
        shutil.rmtree(girdi, ignore_errors=True)
        girdi.mkdir(parents=True)
        for f in dosyalar:
            ad = Path(str(f.get("ad", ""))).name
            if not ad or ad.startswith("."):
                continue
            (girdi / ad).write_bytes(base64.b64decode(f.get("veri", "")))
        zipler = list(girdi.glob("*.zip"))
        if zipler and len(list(girdi.iterdir())) == len(zipler):
            for z in zipler:
                gerber.dosyalari_topla(z, girdi)
                z.unlink()
        kaynak, kaynak_ad = girdi, "yüklenen dosyalar"
    elif yol:
        kaynak = Path(str(yol).strip().strip('"'))
        if not kaynak.exists():
            raise ValueError(f"Bu yol yok: {kaynak}")
        if kaynak.is_file() and kaynak.suffix.lower() == ".zip":
            shutil.rmtree(girdi, ignore_errors=True)
            gerber.dosyalari_topla(kaynak, girdi)
            kaynak_ad = str(kaynak)
            kaynak = girdi
        elif kaynak.is_file():
            kaynak = kaynak.parent
            kaynak_ad = str(kaynak)
        else:
            kaynak_ad = str(kaynak)
    else:
        if k is None:
            raise ValueError("Gerber dosyalarını yükleyin ya da bir klasör seçin.")
        bulunan = gerber.proje_ciktisi_bul(k["yol"], k.get("pcb"))
        if not bulunan:
            raise ValueError("Proje klasöründe Gerber çıktısı bulunamadı (Altium 'Project Outputs for …' ya da "
                             "KiCad gerber klasörü). Dosyaları sürükleyip bırakın ya da klasörü seçin.")
        kaynak, kaynak_ad = Path(bulunan), bulunan
    gs = gerber.set_oku(kaynak)
    T, pcb_yolu = None, None
    if k is not None and Path(k["yol"]).exists():
        try:
            T, _ = yukle(k["yol"], pcb=k.get("pcb"), ad=k["ad"])
            pcb_yolu = next((f for f in T.dosyalar if f.lower().endswith((".pcbdoc", ".kicad_pcb"))), None)
        except Exception:                           # PCB okunamasa da Gerber denetimi sürsün
            T = None
    B = gerber.denetle(gs, T, pcb_yolu=pcb_yolu)
    from . import gerber_dfm
    K = kurallar.yukle(Path(k["yol"]).parent if k is not None else None)
    if k is not None and k.get("kurallar"):
        K = kurallar._birlestir(K, copy.deepcopy(k["kurallar"]))
    try:
        B += gerber_dfm.denetle(gs, K, katman_sayisi=len(T.katmanlar) if T is not None and T.pcb_var else None)
    except Exception as e:                          # DFM çökerse set denetimi yine dönsün
        B.append(denetimler.Bulgu("bilgi", "DFM-HATA", "Gerber DFM tamamlanamadı", f"{e}", "BoardAudit-DRC"))
    for eski in d.glob("g*.png"):
        eski.unlink()
    damga = f"g{int(time.time()) % 100000}"
    g = gerber.gorunum(gs, d, ad=damga, T=T)
    from . import ozellikler as _oz
    goz = _oz.gerber_hesapla(gs, B, K)
    zip_var = any((d / "uretilen").glob("*_JLCPCB.zip")) if (d / "uretilen").exists() else False
    veri = dict(id=kid, zaman=dt.datetime.now().isoformat(timespec="seconds"), kaynak=kaynak_ad,
                pcb=pcb_yolu, pcb_katman=len(T.katmanlar) if T is not None and T.pcb_var else None,
                gorunum=g, bulgular=[b.sozluk() for b in B], ozellikler=goz,
                zip_url=f"/api/gerber-zip?id={kid}" if zip_var else None,
                ozet={s: sum(1 for b in B if b.seviye == s) for s in rapor.SEV}, onek=f"/gerber/{kid}/")
    (d / "sonuc.json").write_text(json.dumps(veri, ensure_ascii=False), "utf-8")
    return veri


def gerber_uret_ve_denetle(kid, ayar_dict=None):
    """Seçili kartın PCB dosyasından uygulama içi Gerber + Excellon + IPC-D-356 + ZIP üretir ve denetler."""
    from . import gerber_uret
    k = next((k for k in kartlar() if k["id"] == kid), None)
    if k is None:
        raise ValueError("Kart bulunamadı.")
    T, klasor = yukle(k["yol"], pcb=k.get("pcb"), ad=k["ad"])
    if not T.pcb_var:
        raise ValueError("Bu projede PCB dosyası yok: Gerber üretilemez.")
    pcb_yolu = next((f for f in T.dosyalar if f.lower().endswith((".pcbdoc", ".kicad_pcb"))), None)
    K_g = kurallar.yukle(klasor).get("gerber", kurallar.GERBER_VARSAYILAN)
    a = {**K_g, **(ayar_dict or {})}
    ayar = gerber_uret.GerberAyar(
        maske_genisleme_mm=float(a.get("maske_genisleme_mm", 0.05)),
        tented_via=bool(a.get("tented_via", True)),
        pasta_daraltma_mm=float(a.get("pasta_daraltma_mm", 0.0)),
        termal_pasta_bol=bool(a.get("termal_pasta_bol", False)),
        serigrafi_yazi=bool(a.get("serigrafi_yazi", True)),
        ipc_ekle=bool(a.get("ipc_ekle", True)),
        kicad_cli_kullan=bool(a.get("kicad_cli_kullan", False)),
    )
    d = _gerber_klasor(kid)
    with _gerber_kilit:
        uret_sonuc = gerber_uret.uret(T, d / "uretilen", ayar=ayar, pcb_yolu=pcb_yolu)
        veri = _gerber_denetle_ic(kid, yol=uret_sonuc["klasor"])
        veri["uretim"] = uret_sonuc
        veri["zip_url"] = f"/api/gerber-zip?id={kid}"
        (d / "sonuc.json").write_text(json.dumps(veri, ensure_ascii=False), "utf-8")
    return veri


def gerber_xor(kid, yol_a=None, yol_b=None):
    """İki Gerber setini piksel XOR farkıyla karşılaştırır (boşsa CAD çıktısı ↔ uygulama içi üretilen)."""
    import time
    from . import gerber
    d = _gerber_klasor(kid)
    k = next((k for k in kartlar() if k["id"] == kid), None)
    if not yol_a and k is not None:
        yol_a = gerber.proje_ciktisi_bul(k["yol"], k.get("pcb"))
    if not yol_b and (d / "uretilen").exists():
        yol_b = str(d / "uretilen")
    if not yol_a or not yol_b:
        raise ValueError("Karşılaştırma için iki Gerber klasörü/zip'i gerekli (veya önce PCB'den Gerber üretin).")
    pa, pb = Path(str(yol_a).strip().strip('"')), Path(str(yol_b).strip().strip('"'))
    if not pa.exists() or not pb.exists():
        raise ValueError("Seçilen Gerber yollarından biri bulunamadı.")
    with _gerber_kilit:
        for eski in d.glob("xor_*.png"):
            eski.unlink()
        gs_a = gerber.set_oku(pa)
        gs_b = gerber.set_oku(pb)
        damga = f"xor_{int(time.time()) % 100000}"
        sonuc = gerber.xor_karsilastir(gs_a, gs_b, d, ad=damga)
        sonuc["kaynak_a"] = str(pa)
        sonuc["kaynak_b"] = str(pb)
        sonuc["onek"] = f"/gerber/{kid}/"
        return sonuc


def jlc_dosyalari(kid):
    """JLCPCB dizgi için BOM ve CPL CSV'si: raporlar/jlc/<kart>_BOM_JLC.csv, _CPL_JLC.csv"""
    from . import jlc
    k = next((k for k in kartlar() if k["id"] == kid), None)
    if k is None:
        raise ValueError("Kart bulunamadı.")
    T, klasor = yukle(k["yol"], pcb=k.get("pcb"), ad=k["ad"])
    if not T.pcb_var:
        raise ValueError("Bu projede PCB yok: parça konumları (CPL) çıkarılamaz.")
    K = kurallar.yukle(klasor)
    ofset = jlc.ofset_yukle(K, klasor)
    yb, yc, nb, nc = jlc.disa_aktar(T, RAPORLAR / "jlc", ofset=ofset)
    return dict(bom=str(yb), cpl=str(yc), bom_satir=nb, cpl_parca=nc, klasor=str(RAPORLAR / "jlc"))


def yy1_dosyalari(kid):
    """NeoDen YY1 dizgi makinesi için PnP CSV dosyaları."""
    from . import jlc
    k = next((k for k in kartlar() if k["id"] == kid), None)
    if k is None:
        raise ValueError("Kart bulunamadı.")
    T, klasor = yukle(k["yol"], pcb=k.get("pcb"), ad=k["ad"])
    if not T.pcb_var:
        raise ValueError("Bu projede PCB yok: PnP konumları çıkarılamaz.")
    K = kurallar.yukle(klasor)
    ofset = jlc.ofset_yukle(K, klasor)
    dosyalar = jlc.neoden_yy1_aktar(T, RAPORLAR / "jlc", ofset=ofset)
    return dict(dosyalar=dosyalar, klasor=str(RAPORLAR / "jlc"))


def lcsc_guncelle(kid):
    """Seçili karttaki LCSC kodları için yerel önbelleği günceller."""
    from . import lcsc
    k = next((k for k in kartlar() if k["id"] == kid), None)
    if k is None:
        raise ValueError("Kart bulunamadı.")
    T, _ = yukle(k["yol"], pcb=k.get("pcb"), ad=k["ad"])
    return lcsc.tasarim_guncelle(T)


def gerber_son(kid):
    f = GERBER / kid / "sonuc.json"
    return json.loads(f.read_text("utf-8")) if f.exists() else None


def klasor_sec(tur):
    """Bu bilgisayarda yerel dosya/klasör seçme penceresi (Tkinter ana iş parçacığında izole alt süreçle)."""
    betik = (
        "import sys, tkinter as tk\n"
        "from tkinter import filedialog\n"
        "tur = sys.argv[1]\n"
        "kok = tk.Tk(); kok.withdraw(); kok.attributes('-topmost', True)\n"
        "try:\n"
        "    if tur == 'gerber':\n"
        "        p = filedialog.askdirectory(parent=kok, title='Gerber klasörünü seçin')\n"
        "    elif tur == 'gerberzip':\n"
        "        p = filedialog.askopenfilename(parent=kok, title='Gerber zip dosyasını seçin', filetypes=[('Zip', '*.zip'), ('Tümü', '*.*')])\n"
        "    elif tur == 'dosya':\n"
        "        p = filedialog.askopenfilename(parent=kok, title='Proje dosyası seçin', filetypes=[('Altium / KiCad', '*.PrjPcb *.PrjPCB *.PcbDoc *.kicad_pro *.kicad_pcb'), ('Tümü', '*.*')])\n"
        "    else:\n"
        "        p = filedialog.askdirectory(parent=kok, title='Proje klasörü seçin')\n"
        "    print(p or '', end='')\n"
        "finally:\n"
        "    kok.destroy()\n"
    )
    sonuc = subprocess.run([sys.executable, "-c", betik, str(tur)], capture_output=True, text=True, timeout=300)
    if sonuc.returncode != 0:
        raise RuntimeError(sonuc.stderr.strip() or "Dosya seçici açılamadı")
    return sonuc.stdout.strip() or None


# --------------------------------------------------------------------------- HTTP
class Isleyici(BaseHTTPRequestHandler):
    server_version = f"BoardAudit-DRC/{__version__}"

    def log_message(self, fmt, *a):            # konsolu sessiz tut
        pass

    def _host_ok(self):
        h = (self.headers.get("Host") or "").split(":")[0]
        return h in ("127.0.0.1", "localhost")

    def _gonder(self, kod, govde, tur="application/json; charset=utf-8"):
        if govde is None or isinstance(govde, (dict, list)):
            govde = json.dumps(govde, ensure_ascii=False).encode("utf-8")
        elif isinstance(govde, str):
            govde = govde.encode("utf-8")
        self.send_response(kod)
        self.send_header("Content-Type", tur)
        self.send_header("Content-Length", str(len(govde)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(govde)

    def _api_ok(self):
        tok = self.headers.get("X-BoardAudit") or self.headers.get("X-KartDenetim") or ""
        return secrets.compare_digest(tok, ANAHTAR)

    def do_GET(self):
        if not self._host_ok():
            return self._gonder(403, {"hata": "yalnız localhost"})
        u = urlparse(self.path)
        if u.path == "/":
            html = (ARAYUZ / "index.html").read_text("utf-8").replace("{{ANAHTAR}}", ANAHTAR)
            return self._gonder(200, html, "text/html; charset=utf-8")
        if u.path.startswith("/static/") or u.path.startswith("/statik/"):
            rel_s = u.path.split("/", 2)[2]
            f = (ARAYUZ / rel_s).resolve()
            if ARAYUZ.resolve() in f.parents and f.is_file():
                return self._gonder(200, f.read_bytes(), mimetypes.guess_type(f.name)[0] or "application/octet-stream")
            return self._gonder(404, {"hata": "yok"})
        if u.path.startswith("/rapor/"):
            f = (RAPORLAR / Path(u.path).name).resolve()
            if f.parent == RAPORLAR.resolve() and f.suffix == ".html" and f.is_file():
                return self._gonder(200, f.read_bytes(), "text/html; charset=utf-8")
            return self._gonder(404, {"hata": "Rapor yok; önce kartı denetleyin."})
        if u.path.startswith("/gerber/"):
            parca = u.path.split("/")
            if len(parca) == 4 and re.fullmatch(r"[a-z0-9-]+", parca[2]) and re.fullmatch(r"(?:g|xor_)[\w-]*\.png", parca[3]):
                f = GERBER / parca[2] / parca[3]
                if f.is_file():
                    return self._gonder(200, f.read_bytes(), "image/png")
            return self._gonder(404, {"hata": "yok"})
        if u.path == "/api/gerber-zip":
            q_z = {k: v[0] for k, v in parse_qs(u.query).items()}
            kid = q_z.get("id", "")
            if not _ID_RE.fullmatch(kid):
                return self._gonder(400, {"hata": "geçersiz kart kimliği"})
            if not self._api_ok() and q_z.get("k") != ANAHTAR:
                return self._gonder(403, {"hata": "oturum anahtarı geçersiz"})
            klasor_u = (GERBER / kid / "uretilen").resolve()
            if GERBER.resolve() in klasor_u.parents and klasor_u.is_dir():
                zipler = sorted(klasor_u.glob("*_JLCPCB.zip"))
                if zipler:
                    zf = zipler[-1]
                    govde = zf.read_bytes()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/zip")
                    self.send_header("Content-Disposition", f'attachment; filename="{zf.name}"')
                    self.send_header("Content-Length", str(len(govde)))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    self.wfile.write(govde)
                    return
            return self._gonder(404, {"hata": "Henüz üretilmiş Gerber ZIP yok."})
        if not u.path.startswith("/api/"):
            return self._gonder(404, {"hata": "yok"})
        if not self._api_ok():
            return self._gonder(403, {"hata": "oturum anahtarı geçersiz; sayfayı yenileyin"})
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        try:
            if u.path == "/api/kartlar":
                return self._gonder(200, liste())
            if u.path == "/api/son":
                kid = q.get("id", "")
                if not _ID_RE.fullmatch(kid):
                    return self._gonder(400, {"hata": "geçersiz kart kimliği"})
                f = _onbellek(kid)
                return self._gonder(200, json.loads(f.read_text("utf-8")) if f.exists() else None)
            if u.path == "/api/gecmis":
                return self._gonder(200, gecmis(q.get("id", "")))
            if u.path == "/api/fark":
                return self._gonder(200, fark(q.get("id", "")))
            if u.path == "/api/esikler":
                return self._gonder(200, esikler())
            if u.path == "/api/ayarlar":
                kid = q.get("id") or None
                if kid and kid != SERBEST and not _ID_RE.fullmatch(kid):
                    return self._gonder(400, {"hata": "geçersiz kart kimliği"})
                return self._gonder(200, ayarlar_getir(kid=kid, profil=q.get("profil") or None))
            if u.path == "/api/profiller":
                return self._gonder(200, [dict(id=k, ad=v["ad"], aciklama=v["aciklama"]) for k, v in kurallar.PROFILLER.items()])
            if u.path == "/api/gerber":
                kid = q.get("id", "")
                return self._gonder(200, gerber_son(kid) if re.fullmatch(r"[a-z0-9-]+", kid) else None)
        except Exception as e:
            return self._gonder(500, {"hata": str(e)})
        return self._gonder(404, {"hata": "yok"})

    def do_POST(self):
        if not self._host_ok() or not self._api_ok():
            return self._gonder(403, {"hata": "izin yok"})
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return self._gonder(400, {"hata": "geçersiz Content-Length"})
        if n < 0:
            return self._gonder(400, {"hata": "geçersiz Content-Length"})
        if n > 300 * 1024 * 1024:
            return self._gonder(413, {"hata": "Yükleme 300 MB'tan büyük."})
        try:
            j = json.loads(self.rfile.read(n) or b"{}")
        except json.JSONDecodeError:
            return self._gonder(400, {"hata": "geçersiz istek"})
        if not isinstance(j, dict):
            return self._gonder(400, {"hata": "JSON nesnesi bekleniyor"})
        u = urlparse(self.path).path
        try:
            if u == "/api/denetle":
                if not j.get("id"):
                    raise ValueError("Kart kimliği gerekli.")
                return self._gonder(200, denetle(j["id"], profil=j.get("profil")))
            if u == "/api/kart":
                return self._gonder(200, {"id": kart_ekle(j.get("yol", ""), j.get("ad"), j.get("pcb"))})
            if u == "/api/kart/sil":
                if not j.get("id"):
                    raise ValueError("Kart kimliği gerekli.")
                kart_sil(j["id"])
                return self._gonder(200, {"tamam": True})
            if u == "/api/gerber":
                return self._gonder(200, gerber_denetle(j.get("id") or SERBEST, j.get("yol"), j.get("dosyalar")))
            if u == "/api/gerber-uret":
                if not j.get("id"):
                    raise ValueError("Kart kimliği gerekli.")
                return self._gonder(200, gerber_uret_ve_denetle(j["id"], j.get("ayar")))
            if u == "/api/gerber-xor":
                return self._gonder(200, gerber_xor(j.get("id") or SERBEST, j.get("yol_a"), j.get("yol_b")))
            if u == "/api/jlc":
                return self._gonder(200, jlc_dosyalari(j.get("id", "")))
            if u == "/api/yy1":
                return self._gonder(200, yy1_dosyalari(j.get("id", "")))
            if u == "/api/lcsc-guncelle":
                return self._gonder(200, lcsc_guncelle(j.get("id", "")))
            if u == "/api/yoksay":
                yol = yoksay_ekle(j.get("id", ""), j.get("kod"), j.get("net"), j.get("ref"), j.get("baslik"), j.get("neden", ""))
                return self._gonder(200, {"tamam": True, "dosya": yol})
            if u == "/api/yoksay/sil":
                yol = yoksay_sil(j.get("id", ""), j.get("indeks", -1))
                return self._gonder(200, {"tamam": True, "dosya": yol})
            if u == "/api/ayarlar":
                son = ayarlar_kaydet(j.get("kapsam", "genel"), j.get("kurallar"), j.get("id"), bool(j.get("sifirla", False)))
                return self._gonder(200, son)
            if u == "/api/yukle":
                return self._gonder(200, kart_yukle(j.get("dosyalar"), j.get("ad")))
            if u == "/api/sec":
                return self._gonder(200, {"yol": klasor_sec(j.get("tur", "klasor"))})
            if u == "/api/ac":                       # kural dosyasını ya da proje klasörünü varsayılan uygulamada aç
                hedef = {"kurallar": str(_varsayilan_kural_dosyasi()), "jlc": str(RAPORLAR / "jlc")}.get(j.get("ne"))
                if hedef is None and j.get("id"):
                    k = next((k for k in kartlar() if k["id"] == j["id"]), None)
                    hedef = str(Path(k["yol"]).parent) if k else None
                if not hedef:
                    return self._gonder(404, {"hata": "yok"})
                _sistemde_ac(hedef)
                return self._gonder(200, {"tamam": True})
        except ValueError as e:
            return self._gonder(400, {"hata": str(e)})
        except Exception as e:
            return self._gonder(500, {"hata": f"{e}", "iz": traceback.format_exc(limit=4)})
        return self._gonder(404, {"hata": "yok"})


def _bos_port(bas=8765):
    for p in range(bas, bas + 40):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", p))
                return p
            except OSError:
                continue
    raise RuntimeError("boş port bulunamadı")


def calistir(ac=True, port=None):
    port = port or _bos_port()
    srv = ThreadingHTTPServer(("127.0.0.1", port), Isleyici)
    adres = f"http://127.0.0.1:{port}/"
    print(f"BoardAudit-DRC paneli: {adres}\nKapatmak için bu pencereyi kapatın (Ctrl+C).")
    if ac:
        threading.Timer(0.4, lambda: webbrowser.open(adres)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
