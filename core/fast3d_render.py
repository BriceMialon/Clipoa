"""
Rendu 3D rapide (three.js) pour tous les styles Blender (Roblox, Stickman, Explainer 2D, Fête en folie),
à la place de Blender (Workbench ou EEVEE).

Même entrée que Blender : le décor décrit en JSON par core/scene_designer.py et les plans calés sur la voix.
La scène est construite par core/fast3d/scene.js avec les modèles GLB de assets/blender_kit, puis rendue
dans Chrome sans fenêtre (Playwright) et encodée par ffmpeg. Aucun code écrit par l'IA n'est exécuté
(la description n'est que des données) : compatible avec l'édition publique.

Moteur three.js, polices et navigateur : ceux du mode Ciné (core/cine_setup.py, storage/cine_runtime).
S'ils manquent, `is_available()` est faux, l'installation démarre en arrière-plan et la vidéo passe par Blender.
Désactivable avec CLIPOA_FAST3D=0.
"""
import http.server
import json
import os
import socketserver
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from config import BASE_DIR, FFMPEG_PATH

ENGINE_DIR = BASE_DIR / "core" / "fast3d"
KIT_DIR = BASE_DIR / "assets" / "blender_kit"
GPU_ARGS = ["--ignore-gpu-blocklist", "--enable-gpu-rasterization", "--no-sandbox"]
SOFT_ARGS = ["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist", "--no-sandbox"]
STYLES = ("roblox", "paper2d", "explainer2d", "flat_vector")
DEFAULT_SIZE = (720, 1280)
FAST_SIZE = (540, 960)
DEFAULT_FPS = 24
BATCH = 6


def _runtime():
    from core import cine_setup
    return cine_setup


def enabled() -> bool:
    return os.environ.get("CLIPOA_FAST3D", "1").strip() not in ("0", "false", "off", "")


def is_available() -> bool:
    """Vrai si three.js, les polices et un navigateur de rendu sont prêts (installés par le mode Ciné)."""
    if not enabled() or not (ENGINE_DIR / "scene.js").exists():
        return False
    try:
        return bool(_runtime().is_ready())
    except Exception:
        return False


def ensure_installed_async() -> None:
    """Lance l'installation du moteur en arrière-plan (la vidéo en cours passe par Blender)."""
    try:
        st = _runtime().status()
        if not st.get("ready") and not st.get("installing"):
            _runtime().start_install()
    except Exception:
        pass


def wants(style: str, quality: str = "hq") -> bool:
    return style in STYLES and enabled()


def settings_for(quality: str) -> Dict[str, Any]:
    """Haute qualité : 720x1280 + occlusion ambiante ; Rapide : 540x960 sans occlusion (même cadence 24 i/s)."""
    if quality == "fast":
        return {"w": FAST_SIZE[0], "h": FAST_SIZE[1], "fps": DEFAULT_FPS, "ao": False}
    return {"w": DEFAULT_SIZE[0], "h": DEFAULT_SIZE[1], "fps": DEFAULT_FPS, "ao": True}


def build_job(spec: Dict[str, Any], timed_shots: List[Dict[str, Any]], words: Optional[List[Dict[str, Any]]],
              duration: float, w: int = DEFAULT_SIZE[0], h: int = DEFAULT_SIZE[1], fps: int = DEFAULT_FPS,
              ao: bool = True, style: str = "roblox") -> Dict[str, Any]:
    """Données lues par scene.js : décor, plans en secondes (alignés sur ceux de Blender), mots prononcés."""
    dur = max(3.0, float(duration or 0) or 30.0)
    spec_shots = spec.get("shots") or []
    timed = timed_shots or [{"start": 0.0, "end": dur}]
    shots = []
    for i, ts in enumerate(timed):
        try:
            start = 0.0 if i == 0 else max(0.0, float(ts.get("start", 0.0)))
            end = dur if i == len(timed) - 1 else float(ts.get("end", dur))
        except (TypeError, ValueError, AttributeError):
            continue
        sp = spec_shots[i] if i < len(spec_shots) else (spec_shots[-1] if spec_shots else {})
        shots.append({"start": round(start, 3), "end": round(max(end, start + 0.2), 3),
                      "location": sp.get("location"), "camera": sp.get("camera", "medium"),
                      "focus": sp.get("focus"), "others": list(sp.get("others") or []),
                      "action": sp.get("action", "idle"), "emotion": sp.get("emotion", "neutral"), "show": sp.get("show")})
    if not shots:
        shots = [{"start": 0.0, "end": dur, "camera": "wide", "action": "idle", "emotion": "neutral", "others": []}]
    _drop_spoken_text(shots, words)
    spoken = []
    for wd in words or []:
        try:
            a = float(wd.get("start", 0.0))
            spoken.append([round(a, 3), round(max(a, float(wd.get("end", a))), 3)])
        except (TypeError, ValueError, AttributeError):
            continue
    clean = {k: v for k, v in spec.items() if not str(k).startswith("_")}
    return {"w": int(w), "h": int(h), "fps": int(fps), "duration": round(dur, 3), "frames": max(1, int(round(dur * fps))),
            "ao": bool(ao) and style == "roblox", "seed": 7,   # occlusion ambiante : seulement le Roblox (aplats et cel-shading n'en ont pas besoin)
            "style": style if style in STYLES else "roblox", "spec": clean, "shots": shots, "words": spoken}


def _drop_spoken_text(shots: List[Dict[str, Any]], words: Optional[List[Dict[str, Any]]]) -> None:
    """Retire le mot affiché en 3D quand la voix le dit pendant le plan : les sous-titres et les cartons le montrent déjà."""
    from core.production_method import norm_word
    for sh in shots:
        show = sh.get("show")
        if not isinstance(show, dict) or show.get("kind") != "text":
            continue
        want = {norm_word(t) for t in str(show.get("text") or "").split()} - {""}
        said = set()
        for wd in words or []:
            try:
                if sh["start"] - 0.4 <= float(wd.get("start", -1)) <= sh["end"] + 0.4:
                    said.add(norm_word(wd.get("word", "")))
            except (TypeError, ValueError, AttributeError):
                continue
        if want and want <= said:
            sh["show"] = None


# ---------------------------------------------------------------- petit serveur local (fichiers du moteur, kit GLB, travail)
def _routes(job_root: Path):
    rt = _runtime()
    return (
        ("/three/", Path(rt.THREE_DIR)),
        ("/fonts/", Path(rt.FONTS_DIR)),
        ("/kit/", KIT_DIR),
        ("/job/", job_root),
        ("/engine/", ENGINE_DIR),
    )


def map_path(url_path: str, routes) -> Optional[Path]:
    """Chemin local servi pour une URL ; refuse toute sortie du dossier (`..`, liens)."""
    p = url_path.split("?", 1)[0].split("#", 1)[0]
    for prefix, base in routes:
        if p.startswith(prefix):
            target = (base / p[len(prefix):]).resolve()
            root = base.resolve()
            if target == root or str(target).startswith(str(root) + os.sep):
                return target
            return None
    return None


def _serve(job_root: Path):
    routes = _routes(job_root)

    class H(http.server.SimpleHTTPRequestHandler):
        extensions_map = dict(http.server.SimpleHTTPRequestHandler.extensions_map,
                              **{".js": "text/javascript", ".mjs": "text/javascript", ".json": "application/json",
                                 ".glb": "model/gltf-binary", ".ttf": "font/ttf"})

        def log_message(self, *a):
            pass

        def translate_path(self, path):
            t = map_path(path, routes)
            return str(t) if t else "/nonexistent"

        def end_headers(self):
            self.send_header("Cache-Control", "no-store")
            super().end_headers()

    httpd = socketserver.ThreadingTCPServer(("127.0.0.1", 0), H)
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, httpd.server_address[1]


def render(spec: Dict[str, Any], timed_shots: List[Dict[str, Any]], words: Optional[List[Dict[str, Any]]],
           duration: float, out_path: str, w: int = DEFAULT_SIZE[0], h: int = DEFAULT_SIZE[1], fps: int = DEFAULT_FPS,
           ao: bool = True, soft: bool = False, style: str = "roblox", progress: Optional[Callable[[int, int], None]] = None) -> Dict[str, Any]:
    """Rend la vidéo muette dans `out_path`. Retourne {path, frames, seconds, warnings}. Lève une erreur si échec."""
    import base64
    from playwright.sync_api import sync_playwright
    out = Path(out_path).resolve()
    job_root = out.parent / (out.stem + "_fast3d")
    token = uuid.uuid4().hex[:12]
    (job_root / token).mkdir(parents=True, exist_ok=True)
    job = build_job(spec, timed_shots, words, duration, w, h, fps, ao, style)
    (job_root / token / "job.json").write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
    t0 = time.time()
    httpd, port = _serve(job_root)
    logs: List[str] = []
    ff = None
    try:
        with sync_playwright() as pw:
            chrome = _runtime().find_chrome()
            kw = {"headless": True, "args": SOFT_ARGS if (soft or os.environ.get("CLIPOA_CINE_SOFT") == "1") else GPU_ARGS}
            if chrome:
                kw["executable_path"] = chrome
            browser = pw.chromium.launch(**kw)
            try:
                page = browser.new_page(viewport={"width": job["w"], "height": job["h"]}, device_scale_factor=1)
                page.on("console", lambda m: logs.append(f"[{m.type}] {m.text}") if m.type in ("error", "warning") else None)
                page.on("pageerror", lambda e: logs.append(f"[pageerror] {e}"))
                page.goto(f"http://127.0.0.1:{port}/engine/fast3d.html?job={token}")
                try:
                    page.wait_for_function("window.__ready === true || (window.__errors && window.__errors.length > 0)", timeout=120000)
                except Exception:
                    raise RuntimeError("la scène 3D ne démarre pas (délai dépassé) " + " | ".join(logs[-4:]))
                errs = page.evaluate("window.__errors || []")
                if errs and not page.evaluate("window.__ready === true"):
                    raise RuntimeError("erreur dans la scène 3D : " + " | ".join(map(str, errs[:3])))
                info = page.evaluate("window.__info || {}")
                total = job["frames"]
                ff = subprocess.Popen([FFMPEG_PATH, "-y", "-loglevel", "error", "-f", "image2pipe", "-c:v", "mjpeg",
                                       "-framerate", str(job["fps"]), "-i", "-", "-c:v", "libx264", "-preset", "veryfast",
                                       "-crf", "18", "-pix_fmt", "yuv420p", "-r", str(job["fps"]), "-movflags", "+faststart", str(out)],
                                      stdin=subprocess.PIPE)
                done = 0
                while done < total:
                    n = min(BATCH, total - done)
                    for url in page.evaluate("([a, n]) => window.__renderBatch(a, n)", [done, n]):
                        ff.stdin.write(base64.b64decode(url.split(",", 1)[1]))
                    done += n
                    if progress and (done % (BATCH * 4) == 0 or done == total):
                        progress(done, total)
                ff.stdin.close()
                if ff.wait() != 0:
                    raise RuntimeError("encodage ffmpeg impossible")
                ff = None
            finally:
                browser.close()
    finally:
        if ff is not None:
            try:
                ff.kill()
            except Exception:
                pass
        httpd.shutdown()
    if not out.exists() or out.stat().st_size < 1000:
        raise RuntimeError("vidéo 3D vide")
    return {"path": str(out), "frames": job["frames"], "seconds": round(time.time() - t0, 1),
            "warnings": list((info or {}).get("warnings") or []) + [l for l in logs if "pageerror" in l][:5]}
