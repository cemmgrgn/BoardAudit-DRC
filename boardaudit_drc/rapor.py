"""Rapor üretimi: tek dosyalık HTML (kart görünümü + işaretli bulgular), JSON ve konsol özeti."""
from __future__ import annotations

import datetime as dt
import html
import base64
import json
import math
from pathlib import Path

_LOGO = Path(__file__).with_name("arayuz") / "logo-64.png"
FAVICON = ("<link rel=\"icon\" type=\"image/png\" href=\"data:image/png;base64,"
           + base64.b64encode(_LOGO.read_bytes()).decode() + "\">") if _LOGO.exists() else ""

SEV = {"hata": ("Hata", "#c62828"), "uyari": ("Uyarı", "#e08a00"), "bilgi": ("Bilgi", "#1f6fb2")}


def _e(s):
    return html.escape(str(s), quote=True)


def _yuz(s):
    s = str(s)
    if s in ("B", "Bottom", "B.Cu") or s.startswith("B."):
        return "B"
    if s in ("T", "Top", "F.Cu") or s.startswith("F."):
        return "T"
    return "*"


def _svg(T, B, yuz):
    if not T.pcb_var:
        return ""
    x0, y0, x1, y1 = T.kenar_kutusu()
    pad = 2.0
    W, H = x1 - x0 + 2 * pad, y1 - y0 + 2 * pad
    # Altium'da y yukarı: SVG'de çevir
    fy = (lambda y: y1 + pad - y) if T.y_yukari else (lambda y: y - y0 + pad)
    fx = lambda x: x - x0 + pad
    g = [f'<svg viewBox="0 0 {W:.2f} {H:.2f}" class="kart" data-yuz="{yuz}" xmlns="http://www.w3.org/2000/svg">']
    if T.kenar:
        d = " ".join(f"M{fx(a):.3f},{fy(b):.3f}L{fx(c):.3f},{fy(e):.3f}" for a, b, c, e in T.kenar)
        g.append(f'<path d="{d}" class="kenar"/>')
    kat_ust = {T.katmanlar[0][0]} if T.katmanlar else {"Top"}
    kat_alt = {T.katmanlar[-1][0]} if T.katmanlar else {"Bottom"}
    hedef, diger = (kat_ust, kat_alt) if yuz == "T" else (kat_alt, kat_ust)
    for i in T.izler:
        cls = "iz" if i.katman in hedef else ("iz-ic" if i.katman not in diger else None)
        if cls:
            dn = f' data-net="{_e(i.net)}"' if i.net else ""
            g.append(f'<line x1="{fx(i.x1):.3f}" y1="{fy(i.y1):.3f}" x2="{fx(i.x2):.3f}" y2="{fy(i.y2):.3f}" '
                     f'class="{cls}" stroke-width="{max(i.w, 0.08):.3f}"{dn}/>')
    for p in T.padler:
        if p.yuz not in (yuz, "*"):
            continue
        a, b, c, d = p.kutu()
        dn = f' data-net="{_e(p.net)}"' if p.net else ""
        dr = f' data-ref="{_e(p.ref)}"' if p.ref else ""
        g.append(f'<rect x="{fx(a):.3f}" y="{fy(d if T.y_yukari else b):.3f}" width="{c - a:.3f}" height="{d - b:.3f}" '
                 f'class="pad{" gnd" if p.net and "GND" in p.net.upper() else ""}"{dn}{dr}><title>{_e(p.ref)}.{_e(p.pin)} {_e(p.net or "")}</title></rect>')
    for v in T.vialar:
        dn = f' data-net="{_e(v.net)}"' if v.net else ""
        g.append(f'<circle cx="{fx(v.x):.3f}" cy="{fy(v.y):.3f}" r="{max(v.cap / 2, 0.1):.3f}" class="via"{dn}/>')
    fs = max(min(W, H) / 70, 0.5)
    for r, p in T.parcalar.items():
        if p.x is None or p.yuz != yuz:
            continue
        g.append(f'<text x="{fx(p.x):.2f}" y="{fy(p.y):.2f}" class="ref" data-ref="{_e(r)}" font-size="{fs:.2f}">{_e(r)}</text>')
        # Pin-1 / parça yön oku (rot açısı yönünde küçük işaret)
        rad = math.radians(p.rot if T.y_yukari else -p.rot)
        ok_u = max(fs * 0.9, 0.45)
        ox, oy = fx(p.x) + ok_u * math.cos(rad), fy(p.y) - ok_u * math.sin(rad) if T.y_yukari else fy(p.y) + ok_u * math.sin(rad)
        g.append(f'<line x1="{fx(p.x):.2f}" y1="{fy(p.y):.2f}" x2="{ox:.2f}" y2="{oy:.2f}" class="yon" data-ref="{_e(r)}"/>')
        g.append(f'<circle cx="{ox:.2f}" cy="{oy:.2f}" r="{max(fs * 0.22, 0.14):.2f}" class="yon-uc" data-ref="{_e(r)}"/>')
    R = max(min(W, H) / 55, 0.6)
    for k, b in enumerate(B, 1):
        for x, y, s in b.konum[:16]:
            if _yuz(s) not in (yuz, "*"):
                continue
            renk = SEV[b.seviye][1]
            g.append(f'<g class="isaret s-{b.seviye}" data-k="{k}"><circle cx="{fx(x):.3f}" cy="{fy(y):.3f}" r="{R:.2f}" '
                     f'fill="{renk}"/><text x="{fx(x):.3f}" y="{fy(y) + R * 0.38:.3f}" font-size="{R * 1.05:.2f}">{k}</text>'
                     f'<title>{k}. {_e(b.baslik)}</title></g>')
    g.append("</svg>")
    return "".join(g)


CSS = """
:root{--zemin:#f6f5f2;--kagit:#fff;--yazi:#1d1d1b;--soluk:#6b6a66;--cizgi:#e2e0da;--bakir:#c8873a;--kart:#2f5d3a}
*{box-sizing:border-box}body{margin:0;font:14px/1.45 "Segoe UI",system-ui,sans-serif;background:var(--zemin);color:var(--yazi)}
header{padding:22px 28px 14px;border-bottom:1px solid var(--cizgi);background:var(--kagit)}
h1{margin:0 0 4px;font-size:22px;letter-spacing:.2px}h1 small{font-weight:400;color:var(--soluk);font-size:14px;margin-left:8px}
.meta{color:var(--soluk);font-size:12.5px}.meta code{font-size:12px}
.ozet{display:flex;gap:10px;margin-top:12px;flex-wrap:wrap}
.chip{border:1px solid var(--cizgi);border-radius:999px;padding:4px 12px;background:var(--kagit);cursor:pointer;user-select:none;font-weight:600}
.chip i{display:inline-block;width:9px;height:9px;border-radius:50%;margin-right:6px;vertical-align:0}
.chip.kapali{opacity:.35}
main{display:grid;grid-template-columns:minmax(380px,44%) 1fr;gap:18px;padding:18px 28px}
.gorunum{position:sticky;top:10px;align-self:start}
@media(max-width:1100px){main{grid-template-columns:1fr}.gorunum{position:static}}
.sekme{display:flex;gap:6px;margin-bottom:8px}.sekme button{border:1px solid var(--cizgi);background:var(--kagit);padding:5px 12px;border-radius:6px;cursor:pointer}
.sekme button.secili{background:var(--yazi);color:#fff;border-color:var(--yazi)}
svg.kart{width:100%;height:auto;max-height:78vh;background:#16261b;border-radius:8px;display:none}svg.kart.secili{display:block}
.kenar{fill:none;stroke:#e9e4c9;stroke-width:.18}.iz{stroke:var(--bakir);stroke-linecap:round;opacity:.85}.iz-ic{stroke:#7d8f6a;stroke-linecap:round;opacity:.35}
.pad{fill:#d6a45c}.pad.gnd{fill:#9a7a44}.via{fill:#e8e8e0;stroke:#333;stroke-width:.05}
.ref{fill:#cfe3d2;opacity:.55;text-anchor:middle;font-family:Consolas,monospace;pointer-events:none}
.yon{stroke:#ffd166;stroke-width:.1;opacity:.65;pointer-events:none}.yon-uc{fill:#ffd166;opacity:.8;pointer-events:none}
.isaret circle{stroke:#fff;stroke-width:.12;opacity:.93}.isaret text{fill:#fff;text-anchor:middle;font-weight:700;font-family:"Segoe UI",sans-serif;pointer-events:none}
.isaret{cursor:pointer}.isaret.vurgu circle{stroke:#fff;stroke-width:.45;animation:nabiz .9s ease-in-out 3}
@keyframes nabiz{50%{opacity:.35}}
.gizli{display:none!important}
table{width:100%;border-collapse:collapse;background:var(--kagit);border:1px solid var(--cizgi);border-radius:8px;overflow:hidden}
th,td{text-align:left;vertical-align:top;padding:8px 10px;border-bottom:1px solid var(--cizgi)}th{font-size:12px;color:var(--soluk);font-weight:600;background:#faf9f6}
tr.satir{cursor:pointer}tr.satir:hover{background:#faf6ea}tr.secili{background:#fff3d6}
td.no{font-weight:700;width:34px;color:var(--soluk)}.rozet{display:inline-block;padding:1px 8px;border-radius:4px;color:#fff;font-size:12px;font-weight:600}
.baslik{font-weight:600}.detay{color:#3c3b38;margin-top:3px;white-space:pre-wrap;word-break:break-word}
.kural{color:var(--soluk);font-size:12px;margin-top:4px}.konum{font-family:Consolas,monospace;font-size:12px;color:var(--soluk);white-space:nowrap}
.olcum{font-family:Consolas,monospace;font-weight:600}.notlar{margin:0 28px;padding:10px 14px;background:#fff7e0;border:1px solid #f0d890;border-radius:6px;font-size:13px}
.ozellik-kart{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:10px;margin:14px 28px 0}
.ok{background:var(--kagit);border:1px solid var(--cizgi);border-radius:6px;padding:8px 12px}
.ok small{display:block;color:var(--soluk);font-size:11.5px}.ok b{font-family:Consolas,monospace;font-size:15px}
.yazdir-btn{float:right;border:1px solid var(--cizgi);background:var(--kagit);padding:5px 12px;border-radius:6px;cursor:pointer;font-size:13px}
footer{padding:16px 28px 30px;color:var(--soluk);font-size:12px}
@media print{
  body{background:#fff;font-size:11px}header,.ozellik-kart,main{padding-left:0;padding-right:0;margin-left:0;margin-right:0}
  .yazdir-btn,.sekme,.chip{display:none!important}
  main{display:block}.gorunum{position:static;margin-bottom:14px;page-break-inside:avoid}
  svg.kart{display:block!important;max-height:240px;margin-bottom:8px}
  tr{page-break-inside:avoid}
}
"""

JS = """
const chips=[...document.querySelectorAll('.chip')];
chips.forEach(c=>c.onclick=()=>{c.classList.toggle('kapali');const s=c.dataset.s,k=c.classList.contains('kapali');
document.querySelectorAll('.s-'+s).forEach(e=>e.classList.toggle('gizli',k));});
const sek=[...document.querySelectorAll('.sekme button')];
sek.forEach(b=>b.onclick=()=>{sek.forEach(x=>x.classList.remove('secili'));b.classList.add('secili');
document.querySelectorAll('svg.kart').forEach(s=>s.classList.toggle('secili',s.dataset.yuz===b.dataset.yuz));});
function sec(k,kaydir){document.querySelectorAll('.isaret').forEach(e=>e.classList.toggle('vurgu',e.dataset.k===k));
document.querySelectorAll('tr.satir').forEach(e=>e.classList.toggle('secili',e.dataset.k===k));
const m=document.querySelector('.isaret[data-k="'+k+'"]');if(m){const y=m.closest('svg').dataset.yuz;
const b=document.querySelector('.sekme button[data-yuz="'+y+'"]');if(b&&!b.classList.contains('secili'))b.click();}
if(kaydir){const r=document.querySelector('tr.satir[data-k="'+k+'"]');if(r)r.scrollIntoView({block:'center',behavior:'smooth'});}}
document.querySelectorAll('tr.satir').forEach(r=>r.onclick=()=>sec(r.dataset.k,false));
document.querySelectorAll('.isaret').forEach(m=>m.onclick=()=>sec(m.dataset.k,true));
"""


def _konum_metin(b, T):
    if not b.konum:
        return ""
    ad = {"T": "üst", "B": "alt", "*": "tümü"}
    parcalar = []
    for x, y, s in b.konum[:4]:
        yz = ad.get(s, s)
        parcalar.append(f"({x:.2f}, {y:.2f}) {_e(yz)}")
    ek = f" +{len(b.konum) - 4}" if len(b.konum) > 4 else ""
    return "<br>".join(parcalar) + ek


def html_rapor(T, B, K, C, zaman):
    say = {s: sum(1 for b in B if b.seviye == s) for s in SEV}
    eksen = "Altium koordinatı (mm, y yukarı, kart orijini)" if T.y_yukari else "KiCad koordinatı (mm, y aşağı)"
    satir = []
    for k, b in enumerate(B, 1):
        ad, renk = SEV[b.seviye]
        refs = f"<div class='kural'>Parçalar: {_e(', '.join(b.refs[:30]))}{' …' if len(b.refs) > 30 else ''}</div>" if b.refs and len(b.refs) <= 60 else ""
        satir.append(
            f"<tr class='satir s-{b.seviye}' data-k='{k}'><td class='no'>{k}</td>"
            f"<td><span class='rozet' style='background:{renk}'>{ad}</span></td>"
            f"<td><div class='baslik'>{_e(b.baslik)}</div><div class='detay'>{_e(b.detay)}</div>{refs}"
            f"<div class='kural'>{_e(b.kural)} · <code>{_e(b.kod)}</code></div></td>"
            f"<td class='olcum'>{_e(b.olcum)}</td><td class='konum'>{_konum_metin(b, T)}</td></tr>")
    gorunum = ""
    if T.pcb_var:
        ust = _svg(T, B, "T").replace('class="kart"', 'class="kart secili"', 1)
        gorunum = (f"<section class='gorunum'><div class='sekme'><button class='secili' data-yuz='T'>Üst yüz</button>"
                   f"<button data-yuz='B'>Alt yüz (üstten bakış)</button></div>"
                   f"{ust}{_svg(T, B, 'B')}"
                   f"<div class='meta' style='margin-top:6px'>Konumlar: {eksen}. İşarete tıklayınca bulgu seçilir.</div></section>")
    else:
        gorunum = "<section class='gorunum'><div class='notlar'>PCB yok: yalnız şematik ve BOM denetimleri çalıştı.</div></section>"
    x0, y0, x1, y1 = T.kenar_kutusu() if T.pcb_var else (0, 0, 0, 0)
    ozet = (f"{len(T.parcalar)} parça · {len(T.netler())} net"
            + (f" · {len(T.izler)} iz · {len(T.vialar)} via · {len(T.katmanlar)} bakır katman · {x1 - x0:.1f} × {y1 - y0:.1f} mm"
               if T.pcb_var else ""))
    notlar = "".join(f"<li>{_e(n)}</li>" for n in T.notlar)
    yoksayilan = getattr(C, "yoksayilan", []) or []
    yoksay_html = ""
    if yoksayilan:
        ys_satir = "".join(
            f"<li><code>{_e(b.kod)}</code> — {_e(b.baslik)} <em>({_e(neden or 'gerekçe belirtilmedi')})</em></li>"
            for b, neden in yoksayilan
        )
        yoksay_html = f"<details class='notlar' style='margin-top:12px'><summary>Bastırılan bulgular ({len(yoksayilan)})</summary><ul>{ys_satir}</ul></details>"
    from . import ozellikler as _oz
    oz = _oz.hesapla(T, B, K, C)
    geo, bk, dl, pr = oz["geometri"], oz["bakir"], oz["delik"], oz["parca"]
    iz_txt = f"{bk['min_iz_mm']} mm ({bk['min_iz_mil']} mil)" if bk["min_iz_mm"] is not None else "—"
    if dl["min_via_delik"] is not None:
        via_txt = f"{dl['min_via_cap']}/{dl['min_via_delik']} mm"
    elif dl["min_pth_delik"] is not None:
        via_txt = f"Ø{dl['min_pth_delik']} mm"
    else:
        via_txt = "—"
    ozellik_html = (
        "<section class='ozellik-kart'>"
        f"<div class='ok'><small>Hazırlık / Puan</small><b>{_e(oz['hazirlik']['etiket'])} ({oz['hazirlik']['puan']}/100)</b></div>"
        f"<div class='ok'><small>Boyut & Alan</small><b>{geo['en_mm']} × {geo['boy_mm']} mm ({geo['alan_cm2']} cm²)</b></div>"
        f"<div class='ok'><small>Katman / Kalınlık</small><b>{geo['katman_sayisi']} katman · {geo['kalinlik_mm']} mm</b></div>"
        f"<div class='ok'><small>En İnce İz</small><b>{iz_txt}</b></div>"
        f"<div class='ok'><small>En Küçük Via / Delik</small><b>{via_txt}</b></div>"
        f"<div class='ok'><small>Parça / Dizgi</small><b>{pr['toplam']} parça · {pr['yuz_tipi']} ({pr['smd']} SMD / {pr['tht']} THT)</b></div>"
        "</section>"
    )
    dosyalar = "<br>".join(f"<code>{_e(f)}</code>" for f in T.dosyalar[:6]) + (f" … (+{len(T.dosyalar) - 6})" if len(T.dosyalar) > 6 else "")
    return f"""<!DOCTYPE html><html lang="tr"><head><meta charset="utf-8"><title>BoardAudit-DRC · {_e(T.ad)}</title>
<meta name="viewport" content="width=device-width,initial-scale=1">{FAVICON}<style>{CSS}</style></head><body>
<header><button class="yazdir-btn" onclick="window.print()">PDF / Yazdır</button><h1>{_e(T.ad)}<small>BoardAudit-DRC raporu · {zaman:%d.%m.%Y %H:%M}</small></h1>
<div class="meta">{_e(ozet)} · kaynak: {_e(T.kaynak)}</div>
<div class="meta">Kurallar: {_e(' + '.join(K.get('_kaynak', [])))}</div>
<details class="meta"><summary>Okunan dosyalar</summary>{dosyalar}</details>
<div class="ozet">{''.join(f"<span class='chip' data-s='{s}'><i style='background:{c}'></i>{a}: {say[s]}</span>" for s, (a, c) in SEV.items())}</div>
</header>
{ozellik_html}
{f"<ul class='notlar'>{notlar}</ul>" if notlar else ""}{yoksay_html}
<main>{gorunum}<section><table><thead><tr><th>#</th><th>Seviye</th><th>Bulgu</th><th>Ölçüm</th><th>Konum (mm)</th></tr></thead>
<tbody>{''.join(satir) or "<tr><td colspan=5>Bulgu yok.</td></tr>"}</tbody></table></section></main>
<footer>BoardAudit-DRC — eşikler varsayılan paket kurallarından veya proje kural dosyasından gelir.
Bu rapor Altium/KiCad yerleşik DRC çıktısının yerini tutmaz; CAD içi DRC ayrıca çalıştırılmalıdır.</footer>
<script>{JS}</script></body></html>"""


def json_rapor(T, B, K, zaman, C=None):
    yoksayilan = getattr(C, "yoksayilan", []) if C is not None else []
    return json.dumps(dict(kart=T.ad, kaynak=T.kaynak, zaman=zaman.isoformat(timespec="seconds"), dosyalar=T.dosyalar,
                           kurallar=K.get("_kaynak"), notlar=T.notlar,
                           ozet={s: sum(1 for b in B if b.seviye == s) for s in SEV},
                           bulgular=[b.sozluk() for b in B],
                           yoksayilan=[dict(b.sozluk(), neden=neden) for b, neden in yoksayilan]),
                      ensure_ascii=False, indent=1)


def _bulgu_imza(b):
    return (b.get("kod", ""), b.get("seviye", ""), b.get("net") or "", tuple(sorted(b.get("refs") or ())), b.get("baslik", ""))


def fark_hesapla(eski, yeni):
    """İki arşiv JSON sözlüğü arasındaki yeni, çözülen ve değişmeyen bulguları döndürür."""
    eb = { _bulgu_imza(b): b for b in (eski or {}).get("bulgular", []) }
    yb = { _bulgu_imza(b): b for b in (yeni or {}).get("bulgular", []) }
    yeni_ek = [b for k, b in yb.items() if k not in eb]
    cozulen = [b for k, b in eb.items() if k not in yb]
    degismeyen = sum(1 for k in yb if k in eb)
    return dict(
        eski_zaman=(eski or {}).get("zaman"),
        yeni_zaman=(yeni or {}).get("zaman"),
        yeni=yeni_ek,
        cozulen=cozulen,
        degismeyen=degismeyen,
    )


def markdown_rapor(T, B, K, C=None):
    """CI / Git PR veya terminal için Markdown özet raporu."""
    say = {s: sum(1 for b in B if b.seviye == s) for s in SEV}
    satirlar = [
        f"## BoardAudit-DRC — {T.ad}",
        f"- **Özet:** {say['hata']} hata, {say['uyari']} uyarı, {say['bilgi']} bilgi",
        f"- **Parça / Net:** {len(T.parcalar)} parça, {len(T.netler())} net ({T.kaynak})",
        "",
    ]
    onemli = [b for b in B if b.seviye in ("hata", "uyari")]
    if onemli:
        satirlar += ["| Seviye | Kod | Başlık | Ölçüm |", "| :--- | :--- | :--- | :--- |"]
        for b in onemli:
            bas = b.baslik.replace("|", "\\|")
            olc = (b.olcum or "").replace("|", "\\|")
            satirlar.append(f"| {SEV[b.seviye][0]} | `{b.kod}` | {bas} | {olc} |")
    else:
        satirlar.append("_Hata veya uyarı yok._")
    ys = getattr(C, "yoksayilan", []) if C is not None else []
    if ys:
        satirlar.append(f"\n_Not: {len(ys)} bulgu `[[yoksay]]` kurallarıyla bastırıldı._")
    return "\n".join(satirlar)


def yaz(T, B, K, C, klasor):
    klasor = Path(klasor)
    klasor.mkdir(parents=True, exist_ok=True)
    zaman = dt.datetime.now()
    ad = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in T.ad)
    h = klasor / f"{ad}.html"
    h.write_text(html_rapor(T, B, K, C, zaman), "utf-8")
    jtxt = json_rapor(T, B, K, zaman, C)
    (klasor / f"{ad}.json").write_text(jtxt, "utf-8")
    arsiv = klasor / "arsiv"
    arsiv.mkdir(exist_ok=True)
    (arsiv / f"{ad}_{zaman:%Y%m%d-%H%M%S}.json").write_text(jtxt, "utf-8")
    return h


def dizin(sonuclar, klasor):
    """Birden çok kart için özet sayfası."""
    zaman = dt.datetime.now()
    satir = []
    for ad, yol, say, hata in sonuclar:
        if hata:
            satir.append(f"<tr><td>{_e(ad)}</td><td colspan=3 style='color:#c62828'>{_e(hata)}</td></tr>")
            continue
        satir.append(f"<tr><td><a href='{_e(Path(yol).name)}'>{_e(ad)}</a></td>"
                     + "".join(f"<td><span class='rozet' style='background:{SEV[s][1]}'>{say[s]}</span></td>" for s in SEV) + "</tr>")
    txt = f"""<!DOCTYPE html><html lang="tr"><head><meta charset="utf-8"><title>BoardAudit-DRC · kartlar</title>{FAVICON}<style>{CSS}
table{{max-width:760px}}td a{{font-weight:600;color:var(--yazi)}}</style></head><body>
<header><h1>BoardAudit-DRC<small>{zaman:%d.%m.%Y %H:%M}</small></h1><div class="meta">Kayıtlı kartların son denetimi</div></header>
<main style="display:block"><table><thead><tr><th>Kart</th><th>Hata</th><th>Uyarı</th><th>Bilgi</th></tr></thead>
<tbody>{''.join(satir)}</tbody></table></main></body></html>"""
    p = Path(klasor) / "index.html"
    p.write_text(txt, "utf-8")
    return p


def konsol(T, B):
    say = {s: sum(1 for b in B if b.seviye == s) for s in SEV}
    print(f"\n== {T.ad}: {say['hata']} hata, {say['uyari']} uyarı, {say['bilgi']} bilgi")
    for b in B:
        if b.seviye == "bilgi":
            continue
        print(f"  [{SEV[b.seviye][0]:5}] {b.baslik}" + (f"  ({b.olcum})" if b.olcum else ""))
