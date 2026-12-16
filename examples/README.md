# Sample PCB Projects

All sample designs in this directory are either public open-source hardware designs under the **MIT License** or minimal synthetic test fixtures. No private or personal board designs are included.

| Folder | CAD Format | Source & License | Purpose |
| :--- | :--- | :--- | :--- |
| `altium_mpu6050/` | Altium Designer (`.PrjPcb`, `.PcbDoc`, `.SchDoc`) | [pms67/MPU6050_Breakout](https://github.com/pms67/MPU6050_Breakout) — MIT License (Phil's Lab) | Real-world Altium OLE parsing, DRC/DFM, ERC, and GitHub Actions demo |
| `kicad9_mspm0/` | KiCad 9 (`.kicad_pro`, `.kicad_pcb`, `.kicad_sch`) | [pms67/kicad9-ti-mspm0-tutorial](https://github.com/pms67/kicad9-ti-mspm0-tutorial) — MIT License (Phil's Lab) | Real-world 4-layer KiCad 9 parsing, stackup, crystal, USB, and DRC demo |
| `kicad_sample/` | KiCad 8 (`.kicad_pcb`) | Synthetic minimal 6-part fixture (MIT) | Deterministic unit-test board with intentional DRC/ERC/layout flaws |
