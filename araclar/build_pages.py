"""Build the static GitHub Pages WebAssembly (Pyodide) distribution into dist-pages/."""
from __future__ import annotations

import json
import shutil
import sys
import zipfile
from pathlib import Path

KOK = Path(__file__).resolve().parent.parent
if str(KOK) not in sys.path:
    sys.path.insert(0, str(KOK))

import olefile  # noqa: E402


SAMPLES = [
    {
        "dir": "altium_mpu6050",
        "ad": "Altium MPU6050 Breakout (MIT)",
        "entry": "altium_mpu6050/MPU6050_Breakout.PrjPcb",
        "files": [
            "MPU6050_Breakout.PrjPcb",
            "PCB.PcbDoc",
            "Schematic.SchDoc",
        ],
    },
    {
        "dir": "kicad9_mspm0",
        "ad": "KiCad 9 TI MSPM0 Tutorial (MIT)",
        "entry": "kicad9_mspm0/TI-MSP-KICAD9-TUTORIAL.kicad_pro",
        "files": [
            "TI-MSP-KICAD9-TUTORIAL.kicad_pro",
            "TI-MSP-KICAD9-TUTORIAL.kicad_pcb",
            "TI-MSP-KICAD9-TUTORIAL.kicad_sch",
        ],
    },
]


def _zip_dir(zf: zipfile.ZipFile, src_dir: Path, arc_prefix: str):
    for p in sorted(src_dir.rglob("*")):
        if not p.is_file():
            continue
        if "__pycache__" in p.parts or p.suffix in (".pyc", ".pyo"):
            continue
        rel = p.relative_to(src_dir).as_posix()
        zf.write(p, f"{arc_prefix}/{rel}")


def build(out_dir: Path | None = None) -> Path:
    hedef = Path(out_dir) if out_dir else KOK / "dist-pages"
    if hedef.exists():
        shutil.rmtree(hedef)
    hedef.mkdir(parents=True)

    # 1. Bundle boardaudit_drc + pure-Python olefile into app/boardaudit_bundle.zip
    app_dir = hedef / "app"
    app_dir.mkdir(parents=True)
    bundle_zip = app_dir / "boardaudit_bundle.zip"
    ole_pkg_dir = Path(olefile.__file__).resolve().parent
    with zipfile.ZipFile(bundle_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        _zip_dir(zf, KOK / "boardaudit_drc", "boardaudit_drc")
        _zip_dir(zf, ole_pkg_dir, "olefile")

    # 2. Copy static frontend assets
    statik_dir = hedef / "statik"
    shutil.copytree(KOK / "boardaudit_drc" / "arayuz", statik_dir)
    # index.html lives at root, not inside statik/
    (statik_dir / "index.html").unlink(missing_ok=True)

    # 3. Copy Pyodide worker + bridge
    shutil.copy2(KOK / "web" / "pyodide_worker.js", hedef / "pyodide_worker.js")
    shutil.copy2(KOK / "web" / "pyodide_bridge.js", hedef / "pyodide_bridge.js")

    # 4. Copy MIT open-source sample projects + write manifest.json
    samples_dir = hedef / "samples"
    samples_dir.mkdir(parents=True)
    manifest_boards = []
    for s in SAMPLES:
        src_sub = KOK / "ornekler" / s["dir"]
        dst_sub = samples_dir / s["dir"]
        dst_sub.mkdir(parents=True, exist_ok=True)
        rel_files = []
        for fname in s["files"]:
            src_f = src_sub / fname
            if src_f.is_file():
                shutil.copy2(src_f, dst_sub / fname)
                rel_files.append(f"{s['dir']}/{fname}")
        manifest_boards.append(dict(ad=s["ad"], entry=s["entry"], files=rel_files))
    (samples_dir / "manifest.json").write_text(
        json.dumps({"boards": manifest_boards}, ensure_ascii=False, indent=2),
        "utf-8",
    )

    # 5. Transform index.html for GitHub Pages (relative paths + Pyodide bridge)
    html = (KOK / "boardaudit_drc" / "arayuz" / "index.html").read_text("utf-8")
    html = html.replace('window.ANAHTAR = "{{ANAHTAR}}";', 'window.ANAHTAR = "web-pyodide";')
    html = html.replace('href="/statik/', 'href="./statik/')
    html = html.replace('src="/statik/', 'src="./statik/')
    html = html.replace(
        '<script src="./statik/uygulama.js"></script>',
        '<script src="./pyodide_bridge.js"></script>\n<script src="./statik/uygulama.js"></script>',
    )
    (hedef / "index.html").write_text(html, "utf-8")

    # 6. Prevent Jekyll processing on GitHub Pages
    (hedef / ".nojekyll").write_text("", "utf-8")

    print(f"Built GitHub Pages site at {hedef} (bundle: {bundle_zip.stat().st_size:,} bytes)")
    return hedef


if __name__ == "__main__":
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    build(out)
