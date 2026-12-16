"""Opsiyonel LCSC / JLCPCB parça önbelleği (çevrimdışı öncelikli).

Normal denetim sırasında asla ağa çıkmaz: yalnızca yerel `raporlar/lcsc_onbellek.json` dosyasını okur.
Kullanıcı açıkça istediğinde (`--lcsc-guncelle` ya da paneldeki "LCSC önbelleği güncelle" düğmesi)
yalnızca benzersiz LCSC parça kodları (Cxxxxx) için katalog bilgisini çekip önbelleğe yazar;
tasarım dosyaları hiçbir yere gönderilmez.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path

from . import parcalar as PC

KOK = Path(__file__).resolve().parent.parent
ONBELLEK = KOK / "raporlar" / "lcsc_onbellek.json"
_API_URL = "https://wmsc.lcsc.com/ftps/wm/product/detail?productCode={kod}"
_HAFIZA: tuple[Path | None, float, dict] = (None, -1.0, {})


def onbellek_oku(yol: Path | None = None) -> dict:
    global _HAFIZA
    p = Path(yol or ONBELLEK)
    if not p.exists():
        return {}
    try:
        mt = p.stat().st_mtime
    except OSError:
        return {}
    if _HAFIZA[0] == p and _HAFIZA[1] == mt:
        return _HAFIZA[2]
    try:
        veri = json.loads(p.read_text("utf-8"))
        if not isinstance(veri, dict):
            veri = {}
    except Exception:
        veri = {}
    _HAFIZA = (p, mt, veri)
    return veri


def onbellek_yaz(veri: dict, yol: Path | None = None) -> Path:
    global _HAFIZA
    p = Path(yol or ONBELLEK)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(veri, ensure_ascii=False, indent=2), "utf-8")
    os.replace(tmp, p)
    _HAFIZA = (p, p.stat().st_mtime, veri)
    return p


def bul(kod: str | None, yol: Path | None = None) -> dict | None:
    if not kod:
        return None
    k = str(kod).strip().upper()
    m = re.match(r"^(?:LCSC[\s:#-]*)?(C\d{3,9})$", k)
    if not m:
        return None
    return onbellek_oku(yol).get(m.group(1))


def _katalog_coz(kod: str, ham: dict) -> dict:
    """LCSC ürün JSON yanıtından standart BoardAudit-DRC kaydı çıkarır."""
    r = ham.get("result") if isinstance(ham.get("result"), dict) else ham
    mpn = str(r.get("productModel") or r.get("mpn") or "")
    aciklama = str(r.get("productIntroEn") or r.get("productNameEn") or r.get("aciklama") or "")
    kilif = str(r.get("encapStandard") or r.get("kilif") or "")
    uretici = str(r.get("brandNameEn") or r.get("uretici") or "")
    stok = int(r.get("stockNumber") or r.get("stok") or 0)
    basic = bool(r.get("isBasic") or r.get("basic") or str(r.get("componentLibraryType", "")).lower() == "base")
    param_metin = " ".join(
        f"{x.get('paramNameEn', '')} {x.get('paramValueEn', '')}"
        for x in (r.get("paramVOList") or []) if isinstance(x, dict)
    )
    tum = " ".join([mpn, aciklama, param_metin])
    bilgi = PC.mpn_coz(mpn)
    dielektrik = bilgi.get("dielektrik")
    gerilim = bilgi.get("gerilim")
    if not dielektrik:
        md = PC._DIE.search(tum)
        if md:
            dielektrik = md.group(1).upper().replace("COG", "C0G").replace("NPO", "C0G").replace("NP0", "C0G")
    if not gerilim:
        for mg in PC._GER.finditer(tum):
            v = float(mg.group(1).replace(",", ".")) if mg.group(1) else float(f"{mg.group(2)}.{mg.group(3)}")
            if 1 <= v <= 3000:
                gerilim = v
                break
    return {
        "kod": kod,
        "mpn": mpn,
        "uretici": uretici,
        "kilif": bilgi.get("kilif") or kilif,
        "aciklama": aciklama[:240],
        "dielektrik": dielektrik,
        "gerilim": gerilim,
        "basic": basic,
        "stok": stok,
        "guncel": dt.date.today().isoformat(),
    }


def parca_cek(kod: str, zaman_asimi: float = 8.0) -> dict:
    """Tek bir LCSC kodu için kamuya açık LCSC API'sinden katalog bilgisini çeker."""
    k = kod.strip().upper()
    if not re.fullmatch(r"C\d{3,9}", k):
        raise ValueError(f"Geçersiz LCSC kodu: {kod}")
    req = urllib.request.Request(
        _API_URL.format(kod=k),
        headers={"User-Agent": "BoardAudit-DRC/0.4", "Accept": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=zaman_asimi) as resp:
        ham = json.loads(resp.read().decode("utf-8", "replace"))
    return _katalog_coz(k, ham)


def guncelle(kodlar, yol: Path | None = None, zorla: bool = False) -> dict:
    """Verilen LCSC kodlarını önbelleğe çeker -> {'guncellenen': n, 'atlanan': n, 'hatalar': {...}}."""
    mevcut = dict(onbellek_oku(yol))
    temiz = sorted({k.strip().upper() for k in kodlar if k and re.fullmatch(r"C\d{3,9}", k.strip().upper())})
    guncellenen, atlanan, hatalar = 0, 0, {}
    for k in temiz:
        if not zorla and k in mevcut:
            atlanan += 1
            continue
        try:
            mevcut[k] = parca_cek(k)
            guncellenen += 1
        except (urllib.error.URLError, TimeoutError, ValueError, OSError, json.JSONDecodeError) as e:
            hatalar[k] = str(e)
    if guncellenen > 0:
        onbellek_yaz(mevcut, yol)
    return dict(guncellenen=guncellenen, atlanan=atlanan, hatalar=hatalar, toplam=len(mevcut))


def tasarim_guncelle(T, yol: Path | None = None, zorla: bool = False) -> dict:
    """Tasarim içindeki tüm benzersiz LCSC kodları için önbelleği günceller."""
    from . import jlc
    kodlar = {k for p in T.parcalar.values() if (k := jlc.lcsc(p))}
    return guncelle(kodlar, yol=yol, zorla=zorla)
