"""BoardAudit-DRC logosu: blueprint (蓝图) tarzında çizilir.

Büyük sürüm (64-256 px): bir PCB'nin teknik çizimi (dış hat, montaj delikleri, QFN entegre, izler, via'lar,
ölçü çizgisi) ve üstünde bir büyüteç; merceğin içinde kırmızı mumlu kalemle bir onay işareti.
Küçük sürüm (16-48 px): yalnız kart köşesi, büyüteç ve onay; ince çizgiler 16 px'de okunmaz.

python araclar/logo_yap.py   ->  boardaudit_drc/arayuz/logo.png, logo-64.png, logo.ico, logo-onizleme.png
"""
import math
import os
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

SKILL = Path(os.environ.get("BLUEPRINT_LIB", ".")) / "lib"
sys.path.insert(0, str(SKILL))
from blueprint import Blueprint  # noqa: E402

KOK = Path(__file__).resolve().parent.parent
CIKTI = KOK / "boardaudit_drc" / "arayuz"


def daire(cx, cy, r, n=96):
    return [(cx + r * math.cos(2 * math.pi * i / n), cy + r * math.sin(2 * math.pi * i / n)) for i in range(n)]


def yuvarlak_kutu(x0, y0, x1, y1, r, n=10):
    """ekran koordinatında (y aşağı) köşeleri yuvarlatılmış dikdörtgen"""
    pts = []
    for cx, cy, a0 in ((x1 - r, y0 + r, -90), (x1 - r, y1 - r, 0), (x0 + r, y1 - r, 90), (x0 + r, y0 + r, 180)):
        pts += [(cx + r * math.cos(math.radians(a0 + 90 * i / n)), cy + r * math.sin(math.radians(a0 + 90 * i / n)))
                for i in range(n + 1)]
    return pts


def buyutec(bp, cx, cy, r, ring, handle_len, handle_w):
    """kalın beyaz halka (dolu halka: dış daire doldur, iç daireyi kazı) + 45 derece sap"""
    bp.fill(daire(cx, cy, r + ring / 2))
    bp.erase(daire(cx, cy, r - ring / 2))
    a = math.radians(45)
    x0, y0 = cx + (r + ring * 0.35) * math.cos(a), cy + (r + ring * 0.35) * math.sin(a)
    x1, y1 = x0 + handle_len * math.cos(a), y0 + handle_len * math.sin(a)
    nx, ny = -math.sin(a) * handle_w / 2, math.cos(a) * handle_w / 2
    bp.fill([(x0 + nx, y0 + ny), (x1 + nx, y1 + ny), (x1 - nx, y1 - ny), (x0 - nx, y0 - ny)])
    bp.fill(daire(x1, y1, handle_w / 2))


def buyuk(N=1024, seed=7):
    bp = Blueprint(N, N, seed=seed, ss=3, tracing=(0, 0, N, N))
    s = N / 1024
    P = lambda *v: [(x * s, y * s) for x, y in v]
    # ---- kart dış hattı (köşeleri yuvarlatılmış), montaj delikleri
    x0, y0, x1, y1, rr = 150, 210, 830, 820, 46
    bp.line([(x * s, y * s) for x, y in yuvarlak_kutu(x0, y0, x1, y1, rr)], pen=11 * s, closed=True)
    for hx, hy in ((x0 + 58, y0 + 58), (x1 - 58, y0 + 58), (x0 + 58, y1 - 58)):
        bp.circle(hx * s, hy * s, 19 * s, pen=5 * s)
        bp.centerline(P((hx - 34, hy), (hx + 34, hy)), pen=2.2 * s)
        bp.centerline(P((hx, hy - 34), (hx, hy + 34)), pen=2.2 * s)
    # ---- QFN entegre: gövde, pin'ler, pin-1 noktası
    qx0, qy0, qx1, qy1 = 300, 340, 520, 560
    bp.line(P((qx0, qy0), (qx1, qy0), (qx1, qy1), (qx0, qy1)), pen=7 * s, closed=True)
    pins = 6
    for i in range(pins):
        t = qx0 + 30 + i * (qx1 - qx0 - 60) / (pins - 1)
        for (ax, ay, bx, by) in ((t - 7, qy0 - 26, t + 7, qy0 - 6), (t - 7, qy1 + 6, t + 7, qy1 + 26)):
            bp.fill(P((ax, ay), (bx, ay), (bx, by), (ax, by)))
        tt = qy0 + 30 + i * (qy1 - qy0 - 60) / (pins - 1)
        for (ax, ay, bx, by) in ((qx0 - 26, tt - 7, qx0 - 6, tt + 7), (qx1 + 6, tt - 7, qx1 + 26, tt + 7)):
            bp.fill(P((ax, ay), (bx, ay), (bx, by), (ax, by)))
    bp.fill([(x * s, y * s) for x, y in daire(qx0 + 28, qy0 + 28, 10)])
    bp.hatch([P((qx0 + 60, qy0 + 60), (qx1 - 60, qy0 + 60), (qx1 - 60, qy1 - 60), (qx0 + 60, qy1 - 60))],
             angle=45, spacing=11 * s, pen=2.4 * s)
    # ---- izler (45 derece kırılımlı) ve via'lar
    izler = [
        [(qx0 - 26, 368), (220, 368), (220, 300), (260, 260)],
        [(qx0 - 26, 448), (200, 448)],
        [(qx0 - 26, 528), (238, 528), (238, 640), (268, 670), (268, 760)],
        [(qx1 + 26, 368), (600, 368), (650, 318), (760, 318)],
        [(372, qy1 + 26), (372, 660), (420, 708), (560, 708)],
        [(452, qy1 + 26), (452, 620), (500, 668), (520, 668)],
        [(412, qy0 - 26), (412, 280), (452, 240), (600, 240)],
    ]
    for p in izler:
        bp.line(P(*p), pen=6 * s)
    for vx, vy in ((260, 260), (200, 448), (268, 760), (760, 318), (600, 240)):
        bp.circle(vx * s, vy * s, 13 * s, pen=5 * s)
        bp.dot(vx * s, vy * s, 3.2 * s)
    # kenar konnektörü (sol kenar)
    for i in range(4):
        yy = 420 + i * 46
        bp.line(P((x0 + 2, yy), (x0 + 50, yy)), pen=14 * s)
    # ---- ölçü çizgisi (üstte) ve bir eksen
    bp.dim(P((x0, y0))[0], P((x1, y0))[0], -70 * s, text="40.0", size=30 * s, pen=2.6 * s)
    # ---- büyüteç (sağ altta, entegrenin bir köşesine bakıyor) + kırmızı onay
    cx, cy, R = 640, 600, 168
    bp.erase([(x * s, y * s) for x, y in daire(cx, cy, R + 14)])   # mercek ve halka altı temiz
    # mercek içinde büyütülmüş pin dizisi (merceğin "gördüğü")
    for i in range(3):
        yy = 560 + i * 52
        bp.fill(P((cx - 112, yy - 14), (cx - 64, yy - 14), (cx - 64, yy + 14), (cx - 112, yy + 14)))
    buyutec(bp, cx * s, cy * s, R * s, ring=34 * s, handle_len=190 * s, handle_w=58 * s)
    bp.expose(time=1.12, contact=0.7)
    img = bp.render().convert("RGB")
    # kırmızı onay (kalın, mum kalem) - Blueprint.red 2x tuvalde çizer
    d = ImageDraw.Draw(img)
    chk = [(cx - 30, cy + 8), (cx + 22, cy + 62), (cx + 112, cy - 58)]
    d.line([(x * s, y * s) for x, y in chk], fill=(200, 38, 30), width=int(40 * s), joint="curve")
    for x, y in (chk[0], chk[-1]):
        r = 20 * s
        d.ellipse([x * s - r, y * s - r, x * s + r, y * s + r], fill=(200, 38, 30))
    return img


def kucuk(N=512, seed=3):
    """16-48 px için sade sürüm: kart köşesi, büyüteç, onay"""
    bp = Blueprint(N, N, seed=seed, ss=2, tracing=(0, 0, N, N))
    # kart köşesi (sol üstte L) ve iki pad
    bp.line([(70, 300), (70, 110), (110, 70), (300, 70)], pen=34)
    cx, cy, R = 250, 250, 132
    buyutec(bp, cx, cy, R, ring=46, handle_len=120, handle_w=72)
    bp.expose(time=1.1, contact=0.2)
    img = bp.render().convert("RGB")
    d = ImageDraw.Draw(img)
    chk = [(cx - 62, cy + 4), (cx - 14, cy + 54), (cx + 70, cy - 52)]
    d.line(chk, fill=(205, 40, 30), width=46, joint="curve")
    for x, y in (chk[0], chk[-1]):
        d.ellipse([x - 23, y - 23, x + 23, y + 23], fill=(205, 40, 30))
    return img


def yuvarlat(img, oran=0.2):
    W = img.width
    k = 4
    m = Image.new("L", (W * k, W * k), 0)
    ImageDraw.Draw(m).rounded_rectangle([0, 0, W * k - 1, W * k - 1], radius=int(W * k * oran), fill=255)
    out = img.convert("RGBA")
    out.putalpha(m.resize((W, W), Image.LANCZOS))
    return out


def main():
    CIKTI.mkdir(parents=True, exist_ok=True)
    B = yuvarlat(buyuk())
    S = yuvarlat(kucuk())
    B.resize((256, 256), Image.LANCZOS).save(CIKTI / "logo.png")
    B.resize((64, 64), Image.LANCZOS).save(CIKTI / "logo-64.png")
    boylar = [(256, B), (128, B), (64, B), (48, S), (32, S), (24, S), (16, S)]
    imgs = [src.resize((n, n), Image.LANCZOS) for n, src in boylar]
    imgs[0].save(KOK / "logo.ico", format="ICO", sizes=[(n, n) for n, _ in boylar], append_images=imgs[1:])
    # önizleme: her boy yan yana, koyu ve açık zeminde
    W = sum(n for n, _ in boylar) + 20 * (len(boylar) + 1)
    on = Image.new("RGBA", (W, 2 * 276), (18, 36, 25, 255))
    ImageDraw.Draw(on).rectangle([0, 276, W, 552], fill=(240, 238, 230, 255))
    x = 20
    for im in imgs:
        for y0 in (10, 286):
            on.alpha_composite(im, (x, y0 + (256 - im.height) // 2))
        x += im.width + 20
    on.convert("RGB").save(CIKTI.parent.parent / "logo-onizleme.png")
    print("ok")


if __name__ == "__main__":
    main()
