"""BoardAudit-DRC testleri: `python testler/test_boardaudit.py` (pytest de çalıştırır).

KiCad, Altium, Gerber, DFM, ERC/DFA ve tasarım inceleme testleri depodaki MIT lisanslı açık kaynak
örnek kartlar ve sentetik kartlarla çalışır.
"""
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

KOK = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KOK))

from boardaudit_drc import altium, denetimler, kicad, kurallar          # noqa: E402
from boardaudit_drc import parcalar as PC                                # noqa: E402

K = kurallar.yukle(kural_yolu=KOK / "yok.md")      # yalnız paketteki varsayılanlar


def kodlar(B):
    return {(b.kod, b.seviye) for b in B}


def test_mpn():
    assert PC.mpn_coz("CL10B104KB8NNNC") == dict(uretici="Samsung", kilif="0603", dielektrik="X7R", gerilim=50)
    assert PC.mpn_coz("GRM1885C1H220JA01D")["dielektrik"] == "C0G"
    assert PC.mpn_coz("CC0603KRX7R9BB104")["gerilim"] == 50
    assert PC.mpn_coz("0603CG220J500NT")["dielektrik"] == "C0G"
    assert PC.deger_ayir("4u7") == 4.7e-6 and PC.deger_ayir("4k7") == 4700
    assert PC.addan_gerilim("+3V3") == 3.3 and PC.addan_gerilim("VCC_1V8") == 1.8 and PC.addan_gerilim("+5") == 5
    assert PC.gnd_mu("OBC_GND") and PC.gnd_mu("AGND") and not PC.gnd_mu("BAT_N")


def test_kicad_ornek():
    T = kicad.yukle(KOK / "ornekler" / "kicad_ornek" / "kicad_ornek.kicad_pcb")
    assert T.pcb_var and len(T.parcalar) == 6 and T.parcalar["U1"].pinler["1"] == "VDD"
    B, C = denetimler.calistir(T, K)
    k = kodlar(B)
    assert ("SCH-KRISTAL-C0G", "hata") in k                 # C2 X7R yük kondansatörü
    assert ("PCB-KRISTAL-VIA", "hata") in k                 # OSC_IN üzerinde via
    assert ("PCB-KRISTAL-YUZ", "uyari") in k                # C2 alt yüzde
    assert ("SCH-KILIF", "hata") in k                       # C1 0402
    assert ("SCH-LDO", "hata") in k                         # AP2112K-3.3, VBAT 3,5 V
    assert ("PCB-DEKUPLAJ-UZAK", "uyari") in k              # U1 pin 17'nin yakınında kondansatör yok
    assert ("PCB-IZ-SINYAL", "uyari") in k or ("PCB-IZ-GUC", "uyari") in k   # 0,15 mm VBAT izi
    assert not any(b.kod == "GENEL-DEBUG" and "SWD" in b.baslik for b in B)  # SWD J1'e çıkıyor
    # OSC_IN izi U1.1'in (+3V3) üstünden geçiyor: kısa devre
    assert any(b.kod == "DRC-KISA" and "+3V3" in b.baslik and "OSC_IN" in b.baslik for b in B)
    osc_out = [b for b in B if b.kod == "PCB-KRISTAL-BOY" and b.net == "OSC_OUT"][0]
    assert abs(float(osc_out.olcum.split()[0]) - 8.0) < 1.5  # yay boyu hesaplandı


ALTIUM_ORNEK = KOK / "ornekler" / "altium_mpu6050" / "MPU6050_Breakout.PrjPcb"
KICAD9_ORNEK = KOK / "ornekler" / "kicad9_mspm0" / "TI-MSP-KICAD9-TUTORIAL.kicad_pro"


def test_altium_mpu6050_ornek():
    T = altium.yukle(ALTIUM_ORNEK)
    assert T.pcb_var and T.kaynak == "altium" and len(T.parcalar) >= 10
    B, _ = denetimler.calistir(T, K)
    # Açık kaynak üretim-hazır örnek kartta kısa devre ve açık net olmamalı
    assert not any(b.kod in ("DRC-KISA", "DRC-ACIK-NET") for b in B), [b.baslik for b in B if b.kod.startswith("DRC-")]


def test_kicad9_mspm0_ornek():
    T = kicad.yukle(KICAD9_ORNEK)
    assert T.pcb_var and T.kaynak == "kicad" and len(T.parcalar) >= 20
    B, _ = denetimler.calistir(T, K)
    assert not any(b.kod in ("DRC-KISA", "DRC-ACIK-NET") for b in B), [b.baslik for b in B if b.kod.startswith("DRC-")]


GERBER_BAS = "%FSLAX46Y46*%\n%MOMM*%\n%ADD10C,0.150000*%\n%ADD11R,1.000000X1.000000*%\n%ADD12C,0.800000*%\n"


def _gerber_seti(klasor, atla=()):
    """30 x 20 mm, 2 katmanlı yapay set: X2 nitelikleri yok, katmanlar dosya adından tanınmalı."""
    klasor.mkdir(parents=True, exist_ok=True)
    kare = ("G36*\nX5000000Y5000000D02*\nX7000000Y5000000D01*\nX7000000Y7000000D01*\n"
            "X5000000Y7000000D01*\nX5000000Y5000000D01*\nG37*\n")
    pad = "D11*\nX10000000Y10000000D03*\nD12*\nX20000000Y10000000D03*\n"
    iz = "D10*\nX10000000Y10000000D02*\nG01*\nX20000000Y10000000D01*\n"
    # dış hat: bir köşesi çeyrek daire (G75 + G03), ucu 0,02 mm açık kalmış
    dis = ("D10*\nG01*\nX2000000Y0D02*\nX30000000Y0D01*\nX30000000Y20000000D01*\nX0Y20000000D01*\n"
           "X0Y2000000D01*\nG75*\nG03*\nX1980000Y0I2000000J0D01*\n")
    dosyalar = {"kart.GTL": pad + iz + kare, "kart.GBL": pad + iz, "kart.GTS": pad, "kart.GBS": pad,
                "kart.GTO": iz, "kart.GKO": dis}
    for ad, govde in dosyalar.items():
        if ad not in atla:
            (klasor / ad).write_text(GERBER_BAS + govde + "M02*\n")
    if "delik" not in atla:
        (klasor / "kart-RoundHoles.TXT").write_text(
            "M48\n;FILE_FORMAT=4:4\nMETRIC,LZ\n;TYPE=PLATED\nT1F00S00C0.4000\n;TYPE=NON_PLATED\nT2F00S00C3.0000\n%\n"
            "T01\nX00200000Y0010\nT02\nX00050000Y00150000\nM30\n")       # 4:4 LZ: sondaki sıfırlar atılabilir
    return klasor


def test_gerber_seti():
    import shutil
    import tempfile
    from boardaudit_drc import gerber
    kok = Path(tempfile.mkdtemp(prefix="kd_gerber_"))
    try:
        gs = gerber.set_oku(_gerber_seti(kok / "tam"))
        assert {(k.tur, k.yuz) for k in gs.katmanlar} >= {("bakir", "ust"), ("bakir", "alt"), ("maske", "ust"),
                                                         ("maske", "alt"), ("dishat", ""), ("delik", "")}
        x0, y0, x1, y1 = gs.kutu
        assert abs((x1 - x0) - 30) < 0.05 and abs((y1 - y0) - 20) < 0.05, gs.kutu      # açık uç kapatıldı
        B = gerber.denetle(gs)
        assert not [b for b in B if b.seviye == "hata"], [b.baslik for b in B]
        d = next(k.delik for k in gs.katmanlar if k.tur == "delik")
        assert [(round(h[0], 3), round(h[1], 3), h[2], h[3]) for h in d.delik] == [
            (20.0, 10.0, 0.4, True), (5.0, 15.0, 3.0, False)], d.delik
        # eksik dosyalar
        gs = gerber.set_oku(_gerber_seti(kok / "eksik", atla=("delik", "kart.GBS", "kart.GKO")))
        k = kodlar(gerber.denetle(gs, beklenen_katman=4))
        assert {("GERBER-DELIK", "hata"), ("GERBER-MASKE", "hata"), ("GERBER-DISHAT", "hata"),
                ("GERBER-KATMAN-SAYISI", "hata")} <= k, k
        # görünüm maskeleri
        g = gerber.gorunum(gerber.set_oku(kok / "tam"), kok / "cikti")
        assert g["ozel"]["bakir_ust"] and g["delik"] and len(g["delikler"]) == 2
    finally:
        shutil.rmtree(kok, ignore_errors=True)


def test_gerber_dfm():
    """Bilerek hatalı yapay set: dar iz, yakın pad, maske köprüsü, dar halka, kart dışı bakır, çift delik."""
    import shutil
    import tempfile
    from boardaudit_drc import gerber, gerber_dfm
    kok = Path(tempfile.mkdtemp(prefix="kd_dfm_"))
    try:
        d = _gerber_seti(kok / "tam")
        gs = gerber.set_oku(d)
        temiz = [b for b in gerber_dfm.denetle(gs, K) if b.seviye == "hata"]
        assert not temiz, [b.baslik for b in temiz]
        bas = GERBER_BAS + "%ADD13C,0.060000*%\n%ADD14R,0.500000X0.500000*%\n%ADD15C,0.500000*%\n"
        bakir = ("D13*\nX3000000Y15000000D02*\nG01*\nX8000000Y15000000D01*\n"          # 0,06 mm iz
                 "D14*\nX20000000Y15000000D03*\nX20550000Y15000000D03*\n"               # 0,05 mm aralıklı pad'ler
                 "D15*\nX25000000Y5000000D03*\n"                                       # 0,4 deliğe 0,5 pad (halka 0,05)
                 "D11*\nX30200000Y10000000D03*\n")                                     # kart dışında pad
        (d / "kart.GTL").write_text(bas + bakir + "M02*\n")
        (d / "kart.GTS").write_text(bas + "D14*\nX20000000Y15000000D03*\nX20550000Y15000000D03*\nM02*\n")
        (d / "kart-RoundHoles.TXT").write_text(
            "M48\n;FILE_FORMAT=4:4\nMETRIC,LZ\n;TYPE=PLATED\nT1F00S00C0.4000\n%\n"
            "T01\nX00250000Y0005\nX00250000Y0005\nM30\n")
        k = kodlar(gerber_dfm.denetle(gerber.set_oku(d), K))
        for beklenen in [("DFM-BAKIR-DAR", "hata"), ("DFM-BAKIR-ACIKLIK", "hata"), ("DFM-MASKE-KOPRU", "uyari"),
                         ("DFM-KART-DISI", "hata"), ("DFM-DELIK-CIFT", "hata")]:
            assert beklenen in k, (beklenen, k)
        assert any(c == "DFM-HALKA" for c, _ in k), k
    finally:
        shutil.rmtree(kok, ignore_errors=True)


def _yapay_kart():
    """ERC / DFA / BOM denetimleri için elle kurulmuş küçük kart."""
    from boardaudit_drc.model import Iz, Pad, Parca, Tasarim, Via
    T = Tasarim(ad="yapay", kaynak="altium", pcb_var=True, katmanlar=[("Top", "sinyal"), ("Bottom", "sinyal")])
    T.kenar = [(0, 0, 40, 0), (40, 0, 40, 30), (40, 30, 0, 30), (0, 30, 0, 0)]
    T.parcalar["U1"] = Parca("U1", "STM32", kilif="LQFP", x=20, y=15, pinler={
        "1": "VDD", "2": "VSS", "3": "PB7", "4": "PB6", "5": "BOOT0", "6": "VREF+", "7": "PA0"},
        params={"LCSC": "C8734"})
    T.parcalar["D1"] = Parca("D1", "LED red", kilif="0805", x=5, y=5, params={"LCSC": "C84256"})
    T.parcalar["C1"] = Parca("C1", "100nF", kilif="0603", x=10, y=20, params={"LCSC": "C14663"})
    T.parcalar["C2"] = Parca("C2", "100nF", kilif="0805", x=12, y=20, params={"LCSC": "C14663"})
    T.parcalar["R1"] = Parca("R1", "10k", kilif="0603", x=30, y=25)
    p = lambda ref, pin, net, x, y, w=0.6, h=0.6: Pad(ref, pin, net, x, y, w, h, 0, "T")
    T.padler += [p("U1", "1", "GND", 19, 16), p("U1", "2", "GND", 19, 15), p("U1", "3", "I2C1_SDA", 19, 14),
                 p("U1", "4", "I2C1_SCL", 19, 13), p("U1", "5", None, 21, 16), p("U1", "6", None, 21, 15),
                 p("U1", "7", "PA0", 21, 14),
                 p("D1", "1", "+3V3", 4.5, 5), p("D1", "2", "GND", 5.5, 5),
                 p("C1", "1", "+3V3", 9.5, 20), p("C1", "2", "GND", 10.5, 20),
                 p("C2", "1", "VCC_3V3", 11.5, 20), p("C2", "2", "GND", 12.5, 20),
                 p("R1", "1", "+3V3", 29.5, 25), p("R1", "2", "VCC3V3", 30.5, 25)]
    T.vialar.append(Via(9.5, 20, 0.45, 0.2, "+3V3"))                                    # C1 pad'inin içinde
    T.izler.append(Iz("Top", 1, 1, 30, 1, 0.2, "SPI1_SCK"))                            # kenara yakın saat izi
    return T


def test_erc_dfa_bom():
    from boardaudit_drc import denetimler, jlc, uretim
    T = _yapay_kart()
    C = denetimler.Baglam(T, K)
    erc = kodlar(uretim.erc(T, C))
    for beklenen in [("ERC-GUC-PIN", "hata"), ("ERC-LED-DIRENC", "hata"), ("ERC-I2C-PULLUP", "uyari"),
                     ("ERC-STRAP", "hata"), ("ERC-BOS-PIN", "uyari"), ("ERC-NET-ADI", "uyari"),
                     ("ERC-ETIKETLI-GPIO", "bilgi")]:
        assert beklenen in erc, (beklenen, erc)
    dfa = kodlar(uretim.dfa(T, C))
    assert ("DFA-VIA-PAD", "uyari") in dfa, dfa
    si = kodlar(uretim.si(T, C))
    assert ("SI-KENAR", "uyari") in si, si
    bom, cpl, dis = jlc.satirlar(T)
    assert len(cpl) == 5 and any(s["Designator"] == "C1" and s["LCSC Part #"] == "C14663" for s in bom)
    assert ("BOM-LCSC-CAKISMA", "uyari") in kodlar(jlc.denetle(T, C))         # aynı LCSC 0603 ve 0805'te


def test_inceleme():
    """Empedans formülü, FB bölücü, kristal yükü, mantık seviyesi: elle hesaplanmış değerlerle."""
    from boardaudit_drc import denetimler, inceleme
    from boardaudit_drc.model import Pad, Parca, Tasarim
    z = inceleme._z0_mikroserit(0.38, 0.21, 0.035, 4.4)            # JLC 7628, 50 ohm RF microstrip
    assert 45 < z < 52, z
    T = Tasarim(ad="inceleme", kaynak="altium", pcb_var=True, katmanlar=[("Top", "sinyal"), ("Bottom", "sinyal")])
    pr = lambda ref, deger, **k: Parca(ref, deger, kilif="0603", x=1, y=1, **k)
    T.parcalar.update({
        "U1": pr("U1", "TPS63802DLAR", pinler={"1": "FB", "2": "VOUT", "3": "GND"}),
        "R1": pr("R1", "511k"), "R2": pr("R2", "91k"), "R3": pr("R3", "100k"), "R4": pr("R4", "100k"),
        "U2": pr("U2", "TPS61088RHLR", pinler={"1": "FB", "2": "VOUT"}),
        "Y1": pr("Y1", "8 MHz", aciklama="Crystal 8 MHz CL 12 pF"), "C1": pr("C1", "10pF"), "C2": pr("C2", "10pF"),
        "U3": pr("U3", "STM32", pinler={"1": "VDD", "2": "PA9"}), "U4": pr("U4", "NEO-M8", pinler={"1": "VCC", "2": "RXD"}),
    })
    p = lambda ref, pin, net: Pad(ref, pin, net, 0, 0, 0.5, 0.5, 0, "T")
    T.padler += [p("U1", "1", "FB1"), p("U1", "2", "+3V3"), p("U1", "3", "GND"),
                 p("R1", "1", "+3V3"), p("R1", "2", "FB1"), p("R2", "1", "FB1"), p("R2", "2", "GND"),
                 p("U2", "1", "FB2"), p("U2", "2", "+5V"),                       # 1,212 × (1 + 100k/100k) = 2,42 V ≠ 5 V
                 p("R3", "1", "+5V"), p("R3", "2", "FB2"), p("R4", "1", "FB2"), p("R4", "2", "GND"),
                 p("Y1", "1", "OSC_IN"), p("Y1", "2", "OSC_OUT"),
                 p("C1", "1", "OSC_IN"), p("C1", "2", "GND"), p("C2", "1", "OSC_OUT"), p("C2", "2", "GND"),
                 p("U3", "1", "+3V3"), p("U3", "2", "GPS_TX"), p("U4", "1", "+5V"), p("U4", "2", "GPS_TX")]
    C = denetimler.Baglam(T, K)
    B = inceleme.erc(T, C)
    fb = {b.refs[0]: b for b in B if b.kod == "ERC-GERI-BESLEME"}
    assert fb["U1"].seviye == "bilgi" and "3.31" in fb["U1"].baslik, fb["U1"].baslik
    assert fb["U2"].seviye == "hata" and "2.42" in fb["U2"].baslik, fb["U2"].baslik
    ky = next(b for b in B if b.kod == "ERC-KRISTAL-YUK")
    assert ky.seviye == "uyari" and "8.0 pF" in ky.baslik, ky.baslik           # 10·10/20 + 3 = 8 pF, CL 12 pF
    assert any(b.kod == "ERC-SEVIYE" and "GPS_TX" in b.detay for b in B)


if __name__ == "__main__":
    for ad, f in list(globals().items()):
        if ad.startswith("test_"):
            f()
            print("ok ", ad)
