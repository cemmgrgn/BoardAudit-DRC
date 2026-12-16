"use strict";
// BoardAudit-DRC Pyodide Web Worker — runs the full Python engine in WebAssembly (zero server).

const PYODIDE_BASE = "https://cdn.jsdelivr.net/pyodide/v0.28.3/full/";
let pyodide = null;
let readyPromise = null;

function status(pct, msg) {
  self.postMessage({ type: "status", pct, msg });
}

async function initEngine() {
  status(10, "Pyodide WebAssembly çalışma zamanı yükleniyor…");
  importScripts(PYODIDE_BASE + "pyodide.js");

  pyodide = await loadPyodide({ indexURL: PYODIDE_BASE });

  status(38, "NumPy, Pillow ve Shapely (GEOS WASM) yükleniyor…");
  await pyodide.loadPackage(["numpy", "pillow", "shapely"]);

  status(68, "BoardAudit-DRC paketi ve Altium okuyucu hazırlanıyor…");
  const bundleUrl = new URL("./app/boardaudit_bundle.zip", self.location.href).href;
  const bundleResp = await fetch(bundleUrl);
  if (!bundleResp.ok) throw new Error(`Paket indirilemedi (${bundleResp.status})`);
  const bundleBuf = new Uint8Array(await bundleResp.arrayBuffer());
  pyodide.unpackArchive(bundleBuf, "zip", { extractDir: "/app" });

  status(82, "Açık kaynak örnek kartlar hazırlanıyor…");
  const samples = [];
  try {
    const manUrl = new URL("./samples/manifest.json", self.location.href).href;
    const manResp = await fetch(manUrl);
    if (manResp.ok) {
      const manifest = await manResp.json();
      for (const board of manifest.boards || []) {
        const files = [];
        for (const rel of board.files || []) {
          const u = new URL("./samples/" + rel, self.location.href).href;
          const fr = await fetch(u);
          if (fr.ok) {
            files.push({ rel, data: new Uint8Array(await fr.arrayBuffer()) });
          }
        }
        samples.push({ ad: board.ad, entry: board.entry, files });
      }
    }
  } catch (e) {
    console.warn("Örnek kartlar yüklenemedi:", e);
  }

  // Write sample files into MEMFS /work/samples
  pyodide.FS.mkdirTree("/work/samples");
  pyodide.FS.mkdirTree("/work/raporlar/gerber");
  const boardEntries = [];
  for (const s of samples) {
    for (const f of s.files) {
      const fullPath = "/work/samples/" + f.rel;
      const parent = fullPath.slice(0, fullPath.lastIndexOf("/"));
      pyodide.FS.mkdirTree(parent);
      pyodide.FS.writeFile(fullPath, f.data);
    }
    boardEntries.push({ ad: s.ad, yol: "/work/samples/" + s.entry });
  }

  pyodide.globals.set("_INIT_BOARDS_JSON", JSON.stringify(boardEntries));

  status(92, "Denetim motoru başlatılıyor…");
  await pyodide.runPythonAsync(`
import base64, json, re, sys
from pathlib import Path
from urllib.parse import parse_qs, urlparse

if "/app" not in sys.path:
    sys.path.insert(0, "/app")

from boardaudit_drc import __main__ as cli_mod
from boardaudit_drc import kurallar, uygulama

WORK = Path("/work")
WORK.mkdir(parents=True, exist_ok=True)
uygulama.KARTLAR = WORK / "boards.toml"
cli_mod.KARTLAR = uygulama.KARTLAR
uygulama.RAPORLAR = WORK / "raporlar"
uygulama.GERBER = uygulama.RAPORLAR / "gerber"
uygulama.RAPORLAR.mkdir(parents=True, exist_ok=True)
uygulama.GERBER.mkdir(parents=True, exist_ok=True)
kurallar.KULLANICI_AYARLARI = WORK / "kullanici_kurallar.toml"

_init_boards = json.loads(_INIT_BOARDS_JSON)
if _init_boards and not uygulama.KARTLAR.exists():
    lines = ["# BoardAudit-DRC web örnek kartları", ""]
    for b in _init_boards:
        lines.append("[[kart]]")
        lines.append(f"ad = {json.dumps(b['ad'], ensure_ascii=False)}")
        lines.append(f"yol = {json.dumps(b['yol'], ensure_ascii=False)}")
        lines.append("")
    uygulama.KARTLAR.write_text("\\n".join(lines), "utf-8")

def _ekle_html_rapor(v):
    if not isinstance(v, dict):
        return v
    rh = v.get("rapor_html")
    if rh and isinstance(rh, str) and rh.startswith("/rapor/"):
        f = uygulama.RAPORLAR / Path(rh).name
        if f.is_file():
            v["rapor_html_veri"] = f.read_text("utf-8")
    return v

def _ekle_gerber_medya(v, kid):
    if not isinstance(v, dict):
        return v
    d = uygulama.GERBER / kid
    png_map = {}
    if d.is_dir():
        for pf in d.glob("*.png"):
            png_map[pf.name] = "data:image/png;base64," + base64.b64encode(pf.read_bytes()).decode("ascii")
    if png_map:
        v["png_veri"] = png_map
    klasor_u = d / "uretilen"
    if klasor_u.is_dir():
        zipler = sorted(klasor_u.glob("*_JLCPCB.zip"))
        if zipler:
            zf = zipler[-1]
            v["zip_veri"] = {
                "ad": zf.name,
                "b64": base64.b64encode(zf.read_bytes()).decode("ascii"),
            }
    return v

def _web_api_dispatch(method, yol, govde_json):
    u = urlparse(yol)
    q = {k: v[0] for k, v in parse_qs(u.query).items()}
    j = json.loads(govde_json) if govde_json else {}
    if not isinstance(j, dict):
        raise ValueError("JSON nesnesi bekleniyor.")

    p = u.path
    if method == "GET":
        if p == "/api/kartlar":
            return uygulama.liste()
        if p == "/api/son":
            kid = q.get("id", "")
            f = uygulama._onbellek(kid)
            v = json.loads(f.read_text("utf-8")) if f.exists() else None
            return _ekle_html_rapor(v)
        if p == "/api/gecmis":
            return uygulama.gecmis(q.get("id", ""))
        if p == "/api/fark":
            return uygulama.fark(q.get("id", ""))
        if p == "/api/esikler":
            return uygulama.esikler()
        if p == "/api/ayarlar":
            kid = q.get("id") or None
            return uygulama.ayarlar_getir(kid=kid, profil=q.get("profil") or None)
        if p == "/api/profiller":
            return [dict(id=k, ad=v["ad"], aciklama=v["aciklama"]) for k, v in kurallar.PROFILLER.items()]
        if p == "/api/gerber":
            kid = q.get("id", "")
            v = uygulama.gerber_son(kid) if re.fullmatch(r"[a-z0-9-]+", kid) else None
            return _ekle_gerber_medya(v, kid) if v else None
        raise ValueError(f"Bilinmeyen GET uç noktası: {p}")

    # POST
    if p == "/api/denetle":
        if not j.get("id"):
            raise ValueError("Kart kimliği gerekli.")
        return _ekle_html_rapor(uygulama.denetle(j["id"], profil=j.get("profil")))
    if p == "/api/kart":
        return {"id": uygulama.kart_ekle(j.get("yol", ""), j.get("ad"), j.get("pcb"))}
    if p == "/api/kart/sil":
        if not j.get("id"):
            raise ValueError("Kart kimliği gerekli.")
        uygulama.kart_sil(j["id"])
        return {"tamam": True}
    if p == "/api/yukle":
        r = uygulama.kart_yukle(j.get("dosyalar"), j.get("ad"))
        if isinstance(r, dict) and r.get("tur") == "gerber" and isinstance(r.get("veri"), dict):
            _ekle_gerber_medya(r["veri"], uygulama.SERBEST)
        return r
    if p == "/api/gerber":
        kid = j.get("id") or uygulama.SERBEST
        return _ekle_gerber_medya(uygulama.gerber_denetle(kid, j.get("yol"), j.get("dosyalar")), kid)
    if p == "/api/gerber-uret":
        if not j.get("id"):
            raise ValueError("Kart kimliği gerekli.")
        kid = j["id"]
        ayar = dict(j.get("ayar") or {})
        ayar["kicad_cli_kullan"] = False
        return _ekle_gerber_medya(uygulama.gerber_uret_ve_denetle(kid, ayar), kid)
    if p == "/api/gerber-xor":
        kid = j.get("id") or uygulama.SERBEST
        return _ekle_gerber_medya(uygulama.gerber_xor(kid, j.get("yol_a"), j.get("yol_b")), kid)
    if p == "/api/jlc":
        r = uygulama.jlc_dosyalari(j.get("id", ""))
        indir = []
        for anahtar in ("bom", "cpl"):
            fp = Path(r[anahtar])
            if fp.is_file():
                indir.append({"ad": fp.name, "metin": fp.read_text("utf-8")})
        r["indir_dosyalar"] = indir
        return r
    if p == "/api/yy1":
        r = uygulama.yy1_dosyalari(j.get("id", ""))
        indir = []
        for fp_str, _adet in (r.get("dosyalar") or {}).values():
            fp = Path(fp_str)
            if fp.is_file():
                indir.append({"ad": fp.name, "metin": fp.read_text("utf-8")})
        r["indir_dosyalar"] = indir
        return r
    if p == "/api/yoksay":
        yol_t = uygulama.yoksay_ekle(j.get("id", ""), j.get("kod"), j.get("net"), j.get("ref"), j.get("baslik"), j.get("neden", ""))
        return {"tamam": True, "dosya": yol_t}
    if p == "/api/yoksay/sil":
        yol_t = uygulama.yoksay_sil(j.get("id", ""), j.get("indeks", -1))
        return {"tamam": True, "dosya": yol_t}
    if p == "/api/ayarlar":
        return uygulama.ayarlar_kaydet(j.get("kapsam", "genel"), j.get("kurallar"), j.get("id"), bool(j.get("sifirla", False)))
    if p in ("/api/sec", "/api/ac", "/api/lcsc-guncelle"):
        raise ValueError("Bu işlem yalnız yerel Python uygulamasında desteklenir.")
    raise ValueError(f"Bilinmeyen POST uç noktası: {p}")

def _web_api_json(method, yol, govde_json):
    try:
        res = _web_api_dispatch(method, yol, govde_json)
        return json.dumps({"ok": True, "data": res}, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False)
`);

  status(100, "Hazır");
  self.postMessage({ type: "ready" });
}

self.onmessage = async (ev) => {
  const m = ev.data || {};
  if (m.type === "init") {
    if (!readyPromise) {
      readyPromise = initEngine().catch((err) => {
        self.postMessage({ type: "init_error", error: err && err.message ? err.message : String(err) });
        throw err;
      });
    }
    return;
  }
  if (m.type === "call") {
    try {
      await readyPromise;
      const fn = pyodide.globals.get("_web_api_json");
      const raw = fn(m.method, m.yol, m.govde === undefined ? "" : JSON.stringify(m.govde));
      fn.destroy();
      const parsed = JSON.parse(raw);
      if (parsed.ok) {
        self.postMessage({ type: "resp", id: m.id, ok: true, data: parsed.data });
      } else {
        self.postMessage({ type: "resp", id: m.id, ok: false, error: parsed.error || "Bilinmeyen hata" });
      }
    } catch (err) {
      self.postMessage({ type: "resp", id: m.id, ok: false, error: err && err.message ? err.message : String(err) });
    }
  }
};
