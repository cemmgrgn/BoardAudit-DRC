"""Komut satırı.

  python -m boardaudit_drc                    paneli (yerel web uygulaması) başlatır
  python -m boardaudit_drc --hepsi            boards.toml / kartlar.toml içindeki kartları denetler
  python -m boardaudit_drc <yol> [<yol> ...]  PrjPcb / PcbDoc / .kicad_pro / .kicad_pcb ya da proje klasörü
  seçenekler: --cikti KLASOR  --acma  --kurallar KURAL.toml  --profil PROFIL  --pcb PCBDOC  --port N
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import sys
import tomllib
import webbrowser
from pathlib import Path

from . import altium, denetimler, kicad, kurallar, rapor

KOK = Path(__file__).resolve().parent.parent
KARTLAR = KOK / "boards.toml" if (KOK / "boards.toml").exists() or not (KOK / "kartlar.toml").exists() else KOK / "kartlar.toml"


def _bul(yol):
    yol = Path(yol)
    if yol.is_dir():
        for desen in ("*.PrjPcb", "*.PrjPCB", "*.kicad_pro", "*.PcbDoc", "*.kicad_pcb"):
            adaylar = sorted(yol.glob(desen), key=lambda p: p.stat().st_size, reverse=True)
            if adaylar:
                return adaylar[0]
        raise FileNotFoundError(f"{yol} içinde Altium ya da KiCad projesi bulunamadı")
    if not yol.exists():
        raise FileNotFoundError(yol)
    return yol


def yukle(yol, pcb=None, ad=None):
    yol = _bul(yol)
    suf = yol.suffix.lower()
    if suf in (".prjpcb", ".pcbdoc"):
        return altium.yukle(yol, pcb=pcb, ad=ad), yol.parent
    if suf in (".kicad_pro", ".kicad_pcb", ".kicad_sch"):
        return kicad.yukle(yol, ad=ad), yol.parent
    if suf == ".schdoc":
        T = altium.Tasarim(ad=ad or yol.stem, kaynak="altium")
        altium.sch_birlestir([yol], T)
        return T, yol.parent
    raise ValueError(f"desteklenmeyen dosya: {yol}")


def denetle(yol, cikti, pcb=None, ad=None, kural_yolu=None, ozel=None, sessiz=False, lcsc_guncelle=False,
            profil=None):
    T, klasor = yukle(yol, pcb=pcb, ad=ad)
    if lcsc_guncelle:
        from . import lcsc
        lcsc.tasarim_guncelle(T)
    K = kurallar.yukle(klasor, kural_yolu, profil=profil)
    if ozel:
        K = kurallar._birlestir(K, ozel)
        K["_kaynak"] = K["_kaynak"] + ["kartlar.toml (karta özel)"]
    B, C = denetimler.calistir(T, K)
    h = rapor.yaz(T, B, K, C, cikti)
    if not sessiz:
        rapor.konsol(T, B)
    return T, B, h, K, C


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(prog="boardaudit-drc", description="BoardAudit-DRC — Altium / KiCad şema, PCB ve DRC/DFM denetçisi")
    ap.add_argument("yollar", nargs="*", help="proje dosyası ya da klasörü; boşsa boards.toml / kartlar.toml")
    ap.add_argument("--cikti", default=str(KOK / "raporlar"))
    ap.add_argument("--kurallar", default=None, help="harici kural dosyası (.toml veya toml boardaudit/kartdenetim bloğu içeren .md)")
    ap.add_argument("--profil", default=None, choices=sorted(kurallar.PROFILLER.keys()),
                    help="üretici kural profili (ör. jlcpcb_standart, pcbway, atolye_cnc)")
    ap.add_argument("--pcb", default=None, help="projede birden çok PcbDoc varsa hangisi")
    ap.add_argument("--acma", action="store_true", help="raporu / paneli tarayıcıda açma")
    ap.add_argument("--hepsi", action="store_true", help="paneli açmadan kartlar.toml'daki bütün kartları denetle")
    ap.add_argument("--port", type=int, default=None, help="panel portu (varsayılan 8765'ten ilk boş)")
    ap.add_argument("--json", dest="cikti_json", action="store_true", help="sonucu stdout'a JSON olarak yaz")
    ap.add_argument("--markdown", dest="cikti_md", action="store_true", help="sonucu stdout'a Markdown olarak yaz")
    ap.add_argument("--hata-varsa-cik", action="store_true", help="herhangi bir kartta 'hata' varsa çıkış kodu 2 dön (CI/pre-commit)")
    ap.add_argument("--lcsc-guncelle", action="store_true", help="denetim öncesi LCSC önbelleğini internetten güncelle")
    a = ap.parse_args(argv)

    if not a.yollar and not a.hepsi:
        from . import uygulama
        uygulama.calistir(ac=not a.acma, port=a.port)
        return 0
    isler = []
    if a.yollar:
        isler = [dict(yol=y, pcb=a.pcb) for y in a.yollar]
    else:
        if not KARTLAR.exists():
            ap.error(f"{KARTLAR} yok; bir proje yolu verin")
        isler = tomllib.loads(KARTLAR.read_text("utf-8")).get("kart", [])
    sessiz = a.cikti_json or a.cikti_md
    sonuc, son, json_liste, md_liste = [], None, [], []
    toplam_hata = 0
    for i in isler:
        ad = i.get("ad")
        try:
            T, B, h, K, C = denetle(i["yol"], a.cikti, pcb=i.get("pcb"), ad=ad, kural_yolu=a.kurallar,
                                    ozel=copy.deepcopy(i.get("kurallar")), sessiz=sessiz,
                                    lcsc_guncelle=a.lcsc_guncelle, profil=a.profil)
            say = {s: sum(1 for b in B if b.seviye == s) for s in rapor.SEV}
            toplam_hata += say["hata"]
            sonuc.append((T.ad, h, say, None))
            son = h
            if a.cikti_json:
                json_liste.append(dict(kart=T.ad, ozet=say, bulgular=[b.sozluk() for b in B],
                                       yoksayilan=[dict(b.sozluk(), neden=nd) for b, nd in getattr(C, "yoksayilan", [])]))
            if a.cikti_md:
                md_liste.append(rapor.markdown_rapor(T, B, K, C))
        except Exception as e:
            if not sessiz:
                print(f"\n!! {ad or i['yol']}: {e}")
            sonuc.append((ad or str(i["yol"]), None, None, str(e)))
            if a.cikti_json:
                json_liste.append(dict(kart=ad or str(i["yol"]), hata=str(e)))
    if len(sonuc) > 1:
        son = rapor.dizin(sonuc, a.cikti)
    if a.cikti_json:
        print(json.dumps(json_liste if len(json_liste) > 1 else (json_liste[0] if json_liste else {}),
                         ensure_ascii=False, indent=2))
    elif a.cikti_md:
        print("\n\n---\n\n".join(md_liste))
    elif son:
        print(f"\nRapor: {son}")
        if not a.acma:
            webbrowser.open(Path(son).resolve().as_uri())
    if any(s[3] for s in sonuc):
        return 1
    if a.hata_varsa_cik and toplam_hata > 0:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
