# BoardAudit-DRC

<img src="boardaudit_drc/ui/logo.png" width="96" alt="BoardAudit-DRC logo">

[![CI](https://github.com/cemmgrgn/BoardAudit-DRC/actions/workflows/ci.yml/badge.svg)](https://github.com/cemmgrgn/BoardAudit-DRC/actions/workflows/ci.yml)
[![Web App](https://img.shields.io/badge/web%20app-GitHub%20Pages%20(Pyodide)-22c55e.svg)](https://cemmgrgn.github.io/BoardAudit-DRC/)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

🇹🇷 [Türkçe Dokümantasyon](README.tr.md) · 🌐 **[Try in Browser (GitHub Pages / WebAssembly)](https://cemmgrgn.github.io/BoardAudit-DRC/)**

Offline, read-only automated schematic, PCB, and Gerber auditing tool for **Altium Designer** (`PrjPcb`, `PcbDoc`, `SchDoc`), **KiCad 6–9** (`.kicad_pro`, `.kicad_pcb`, `.kicad_sch`), and **RS-274X / Excellon** Gerber packages. Runs manufacturing DRC/DFM, ERC, DFA, SI/PI, impedance, BOM/CPL/NeoDen YY1 checks, generates Gerber/IPC-D-356 exports, serves an interactive local 2D/3D web UI, and integrates directly with **GitHub Actions**.

---

## Screenshots

| Overview & Board Properties | Interactive 2D PCB & Findings |
| :---: | :---: |
| ![Overview & Board Properties](docs/screenshots/overview.png) | ![Interactive 2D PCB Viewer](docs/screenshots/pcb-2d.png) |

| In-App Gerber DFM & WebGL 3D Viewer | Web Rules & Manufacturer Profiles |
| :---: | :---: |
| ![Gerber DFM & 3D WebGL Viewer](docs/screenshots/gerber-3d.png) | ![Web Rules & Settings Editor](docs/screenshots/rules-editor.png) |

---

## Features

- **Read-Only CAD Parsers (No EDA Software Required):** Parses Altium binary OLE (`PrjPcb`, `PcbDoc`, `SchDoc`) and KiCad 6–9 S-expression (`.kicad_pro`, `.kicad_pcb`, `.kicad_sch`, including 4+ layer stackups) directly from disk.
- **Automated Design & Manufacturing Checks:**
  - **Manufacturer DRC (JLCPCB / PCBWay / CNC):** Short circuits, unrouted nets, trace/pad/via/board-edge clearances, via/PTH/NPTH annular ring & drill limits, dangling traces (stubs), castellated holes, gold fingers, silkscreen legibility and pad overlap.
  - **PCB & Schematic Rules:** Crystal trace length/vias/C0G load caps, decoupling capacitor distance to IC power pins, RF path (via count, GND reference plane, microstrip/stripline/CPWG Hammerstad-Jensen impedance, GND stitching vias), USB differential pairs, capacitor voltage derating / DC bias / dielectric, LDO dropout headroom, package restrictions, E12 series, and banned/NRND parts.
  - **ERC, DFA, SI/PI:** Unconnected/power/single-pin nets, I2C pull-ups, BOOT0/NRST, LED series resistors, USB-C CC, ESD protection, MCU VCAP/VDDA, adjustable regulator feedback divider verification, crystal CL matching, logic-level mismatches, reverse-polarity protection, via-in-pad, tombstoning, starved thermals, BGA, polarity/height envelope, return-path splits, buck/boost hot-loops, IPC-2221 trace ampacity.
  - **Gerber DFM & IPC-D-356:** RS-274X/X2 & Excellon parser, copper width/clearance/acid traps, solder mask bridges/exposed traces, copper balance, floating islands, paste ratio, IPC-D-356 ↔ Gerber short/open cross-check, and pixel-level XOR revision diff.
- **Board Properties & In-App Gerber Export:** Geometry, layer stackup, copper density, drill histogram & aspect ratio, JLCPCB cost/process triggers, 100×100 mm panel yield calculator, 0–100 readiness score, and direct RS-274X/Excellon/IPC-D-356/ZIP export without opening a CAD tool.
- **BOM / CPL / NeoDen YY1:** JLCPCB BOM & rotation-offset CPL CSV export, NeoDen YY1 PnP CSV export, and offline-first local LCSC cache.
- **Local Web Panel:** Stdlib HTTP server bound to `127.0.0.1` (session-token CSRF & DNS-rebinding protected), browser drag-and-drop upload for `.PcbDoc` / `.kicad_pcb` / `.zip`, interactive 2D PCB with net/component cross-probing, dependency-free WebGL 3D Gerber viewer, manufacturer rule profiles, and a full web rules editor.
- **CI / GitHub Actions Ready:** `--json`, `--markdown`, `--profil`, `--hata-varsa-cik` CLI flags and a reusable Composite GitHub Action (`action.yml`).

---

## Installation

Requires **Python 3.11+**.

```bash
git clone https://github.com/cemmgrgn/BoardAudit-DRC.git
cd BoardAudit-DRC
pip install -e .
```

With test/dev dependencies:

```bash
pip install -e ".[dev]"
```

Core dependencies: `olefile`, `shapely`, `numpy`, `Pillow`.

---

## Usage

### 0. Browser App (Zero Install — GitHub Pages / Pyodide)

Open **[https://cemmgrgn.github.io/BoardAudit-DRC/](https://cemmgrgn.github.io/BoardAudit-DRC/)** directly in your browser. The full Python engine (`boardaudit_drc`, `olefile`, `shapely`, `numpy`, `Pillow`) runs client-side in WebAssembly via Pyodide — your PCB files never leave your device. Two MIT-licensed sample projects (Altium & KiCad 9) are preloaded, and you can drag and drop your own `.PcbDoc`, `.PrjPcb`, `.SchDoc`, `.kicad_pcb`, or Gerber `.zip` files.

### 1. Local Web UI (Python)

```bash
boardaudit-drc
# or:
python -m boardaudit_drc
```

On Windows, double-click `BoardAudit-DRC.bat`. The server listens on `http://127.0.0.1:8765` (or the next free port) and opens in your browser.

- Drag and drop `.PrjPcb`, `.PcbDoc`, `.kicad_pcb`, or Gerber `.zip` files directly onto the home screen.
- For a persistent board list, copy `boards.example.toml` to `boards.toml` and add your project paths (`boards.toml` is gitignored).

### 2. Command Line (CLI)

```bash
# Audit the bundled MIT-licensed Altium or KiCad 9 sample projects (standalone HTML + JSON reports)
boardaudit-drc examples/altium_mpu6050/MPU6050_Breakout.PrjPcb --acma
boardaudit-drc examples/kicad9_mspm0/TI-MSP-KICAD9-TUTORIAL.kicad_pro --acma

# CI mode with manufacturer profile, Markdown output, and non-zero exit on errors
boardaudit-drc examples/kicad9_mspm0/TI-MSP-KICAD9-TUTORIAL.kicad_pro --profil jlcpcb_standart --markdown --hata-varsa-cik

# JSON output
boardaudit-drc path/to/project.PrjPcb --json --cikti ./reports

# Custom rules file (.toml or Markdown containing a `toml boardaudit` block)
boardaudit-drc path/to/board.PcbDoc --kurallar rules.toml --acma

# Audit all boards in boards.toml headlessly
boardaudit-drc --hepsi --acma
```

Exit codes:
- `0`: Audit completed (or `--hata-varsa-cik` not set)
- `1`: File read / runtime error
- `2`: `--hata-varsa-cik` enabled and at least one error-level finding reported

---

## GitHub Actions

Use **BoardAudit-DRC** directly in any PCB repository via the built-in Composite Action:

```yaml
name: PCB Audit

on: [push, pull_request]

jobs:
  pcb-audit:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7

      - name: Run BoardAudit-DRC
        id: audit
        uses: cemmgrgn/BoardAudit-DRC@main
        with:
          path: hardware/board.kicad_pcb   # .kicad_pcb, .kicad_pro, .PrjPcb, .PcbDoc, or project dir
          profile: jlcpcb_standart         # varsayilan | jlcpcb_standart | jlcpcb_hassas | pcbway | atolye_cnc
          fail-on-error: "true"
          step-summary: "true"

      - name: Upload HTML & JSON report
        if: always()
        uses: actions/upload-artifact@v7
        with:
          name: boardaudit-report
          path: ${{ steps.audit.outputs.report-dir }}
```

### Inputs (`with`)

| Input | Default | Description |
| :--- | :--- | :--- |
| `path` | *(required)* | Target PCB/project file or directory (newline-separated for multiple) |
| `pcb` | `""` | Optional `.PcbDoc` path when an Altium project contains multiple PCBs |
| `rules` | `""` | Custom rules file (`.toml` or Markdown containing a `toml boardaudit` block) |
| `profile` | `varsayilan` | Manufacturer profile (`varsayilan`, `jlcpcb_standart`, `jlcpcb_hassas`, `pcbway`, `atolye_cnc`) |
| `output-dir` | `boardaudit-report` | Directory where HTML/JSON reports are written |
| `fail-on-error` | `"true"` | Exit with code `2` if any error-level finding exists |
| `step-summary` | `"true"` | Append Markdown summary table to `$GITHUB_STEP_SUMMARY` |
| `python-version` | `"3.12"` | Runner Python version |

### Outputs

`errors`, `warnings`, `info`, `report-dir`, `exit-code`.

---

## Rule Precedence & Waivers

Rules merge in the following order (later entries override earlier ones):

1. `boardaudit_drc/varsayilan.toml` (package defaults)
2. External `.toml` / `.md` file via `--kurallar` or `BOARDAUDIT_RULES`
3. `kullanici_kurallar.toml` (global settings saved via the Web UI)
4. Selected manufacturer profile (`jlcpcb_standart`, `jlcpcb_hassas`, `pcbway`, `atolye_cnc`)
5. Project-local `boardaudit.toml` (per-board thresholds and `[[yoksay]]` documented waivers)

Example `boardaudit.toml`:

```toml
[genel]
tek_yuz = true

[[yoksay]]
kod = "DRC-KENAR"
net = "GND"
neden = "Intentional GND copper pour to board edge"
```

---

## Sample Projects

The `examples/` directory ships with MIT-licensed open-source reference designs for immediate testing (no private boards included):

- `examples/altium_mpu6050/` — [pms67/MPU6050_Breakout](https://github.com/pms67/MPU6050_Breakout) (Altium Designer, MIT License)
- `examples/kicad9_mspm0/` — [pms67/kicad9-ti-mspm0-tutorial](https://github.com/pms67/kicad9-ti-mspm0-tutorial) (KiCad 9, MIT License)
- `examples/kicad_sample/` — minimal synthetic KiCad 8 fixture for deterministic unit tests

---

## Testing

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

## License

Licensed under the [MIT License](LICENSE).
