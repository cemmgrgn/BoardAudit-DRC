"""GitHub Actions Composite Action çalıştırıcısı."""
from __future__ import annotations

import os
import sys
from pathlib import Path

_KOK = Path(__file__).resolve().parent.parent
if str(_KOK) not in sys.path:
    sys.path.insert(0, str(_KOK))

from boardaudit_drc import __main__ as cli
from boardaudit_drc import rapor


def _gercek_bool(val: str | None, varsayilan: bool = False) -> bool:
    if val is None or not str(val).strip():
        return varsayilan
    return str(val).strip().lower() in ("1", "true", "yes", "on", "evet")


def _cikti_yaz(dosya: str | None, ciftler: dict[str, str]):
    if not dosya:
        return
    with open(dosya, "a", encoding="utf-8") as f:
        for k, v in ciftler.items():
            f.write(f"{k}={v}\n")


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    ham_yol = (os.environ.get("INPUT_PATH") or "").strip()
    if not ham_yol:
        print("::error::BoardAudit-DRC Action requires the 'path' input.", file=sys.stderr)
        return 1

    yollar = [satir.strip() for satir in ham_yol.splitlines() if satir.strip()]
    pcb = (os.environ.get("INPUT_PCB") or "").strip() or None
    kurallar_yolu = (os.environ.get("INPUT_RULES") or "").strip() or None
    profil = (os.environ.get("INPUT_PROFILE") or "varsayilan").strip() or None
    cikti = Path((os.environ.get("INPUT_OUTPUT_DIR") or "boardaudit-report").strip())
    hata_varsa_cik = _gercek_bool(os.environ.get("INPUT_FAIL_ON_ERROR"), varsayilan=True)
    ozet_yaz = _gercek_bool(os.environ.get("INPUT_STEP_SUMMARY"), varsayilan=True)

    cikti.mkdir(parents=True, exist_ok=True)

    sonuclar = []
    md_parcalar = []
    toplam = {"hata": 0, "uyari": 0, "bilgi": 0}
    calisma_hatasi = False

    for y in yollar:
        try:
            T, B, h, K, C = cli.denetle(
                y,
                cikti,
                pcb=pcb,
                kural_yolu=kurallar_yolu,
                sessiz=False,
                profil=profil,
            )
            say = {s: sum(1 for b in B if b.seviye == s) for s in rapor.SEV}
            for s in toplam:
                toplam[s] += say[s]
            sonuclar.append((T.ad, h, say, None))
            md_parcalar.append(rapor.markdown_rapor(T, B, K, C))
        except Exception as e:
            calisma_hatasi = True
            print(f"::error::{y}: {e}", file=sys.stderr)
            sonuclar.append((str(y), None, None, str(e)))
            md_parcalar.append(f"## BoardAudit-DRC — {y}\n\n**Error:** `{e}`")

    if len(sonuclar) > 1:
        rapor.dizin(sonuclar, cikti)

    md_metin = "\n\n---\n\n".join(md_parcalar)
    if ozet_yaz:
        ozet_dosya = os.environ.get("GITHUB_STEP_SUMMARY")
        if ozet_dosya:
            with open(ozet_dosya, "a", encoding="utf-8") as f:
                f.write(md_metin + "\n")

    if calisma_hatasi:
        cikis_kodu = 1
    elif hata_varsa_cik and toplam["hata"] > 0:
        cikis_kodu = 2
    else:
        cikis_kodu = 0

    _cikti_yaz(
        os.environ.get("GITHUB_OUTPUT"),
        {
            "errors": str(toplam["hata"]),
            "warnings": str(toplam["uyari"]),
            "info": str(toplam["bilgi"]),
            "report-dir": str(cikti.resolve()),
            "exit-code": str(cikis_kodu),
        },
    )
    return cikis_kodu


if __name__ == "__main__":
    sys.exit(main())
