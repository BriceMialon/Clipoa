"""Apple Loops : musiques et bruitages installés avec GarageBand / Logic Pro sur le Mac de l'utilisateur.

- Index des fichiers (.caf, .aif, .aiff, .wav, .m4a) dans les dossiers Apple Loops standard,
  en cache dans storage/apple_loops_index.json (refait quand un dossier change).
- Chaque boucle reçoit des mots-clés (nom, dossiers, métadonnées texte du fichier CAF) et une durée
  lue dans l'en-tête CAF, sans lancer FFmpeg (des milliers de fichiers).
- pick_music(ambiance) et pick_sfx(type) choisissent un fichier ; rien installé = None (repli Openverse
  puis synthé FFmpeg). Hors macOS ou sans GarageBand/Logic, le module ne fait rien.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import struct
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from config import STORAGE_DIR

INDEX_PATH = STORAGE_DIR / "apple_loops_index.json"
INDEX_VERSION = 1
AUDIO_EXT = (".caf", ".aif", ".aiff", ".wav", ".m4a")
MAX_FILES = 40000


def default_roots() -> List[Path]:
    """Dossiers où GarageBand / Logic installent les Apple Loops (env CLIPOA_APPLE_LOOPS_DIRS en plus)."""
    roots: List[Path] = []
    extra = os.environ.get("CLIPOA_APPLE_LOOPS_DIRS", "")
    roots += [Path(p).expanduser() for p in extra.split(os.pathsep) if p.strip()]
    if sys.platform == "darwin":
        roots += [
            Path("/Library/Audio/Apple Loops"),
            Path.home() / "Library" / "Audio" / "Apple Loops",
            Path("/Library/Application Support/GarageBand/Instrument Library/Sampler/Sampler Files"),
        ]
    return [r for r in roots if r.is_dir()]


def is_enabled() -> bool:
    try:
        from core.settings_store import load_settings
        return bool((load_settings().get("media_sources") or {}).get("apple_loops", True))
    except Exception:
        return True


# ---------------------------------------------------------------- lecture CAF

def read_caf_info(path: str) -> Dict[str, Any]:
    """Durée (s) et texte des métadonnées d'un fichier CAF. {} si illisible ou pas un CAF."""
    out: Dict[str, Any] = {}
    try:
        with open(path, "rb") as f:
            if f.read(8)[:4] != b"caff":
                return {}
            sr = 0.0
            bytes_per_packet = frames_per_packet = 0
            valid_frames = None
            data_size = None
            texts: List[str] = []
            while True:
                head = f.read(12)
                if len(head) < 12:
                    break
                ctype, csize = head[:4], struct.unpack(">q", head[4:])[0]
                if ctype == b"desc" and csize >= 32:
                    d = f.read(32)
                    sr = struct.unpack(">d", d[:8])[0]
                    bytes_per_packet, frames_per_packet = struct.unpack(">II", d[16:24])
                    f.seek(csize - 32, 1)
                elif ctype == b"pakt" and csize >= 24:
                    d = f.read(24)
                    valid_frames = struct.unpack(">q", d[8:16])[0]
                    f.seek(csize - 24, 1)
                elif ctype in (b"info", b"uuid") and 0 < csize <= 256 * 1024:
                    raw = f.read(csize)
                    texts += [t.decode("utf-8", "ignore") for t in re.findall(rb"[A-Za-z][A-Za-z0-9 &'/_-]{2,40}", raw)]
                elif ctype == b"data":
                    if csize < 0:  # taille inconnue (dernier bloc)
                        break
                    data_size = csize - 4
                    f.seek(csize, 1)
                else:
                    if csize < 0:
                        break
                    f.seek(csize, 1)
            if sr > 0:
                if valid_frames:
                    out["duration"] = round(valid_frames / sr, 2)
                elif data_size and bytes_per_packet and frames_per_packet:
                    out["duration"] = round(data_size / bytes_per_packet * frames_per_packet / sr, 2)
            if texts:
                out["meta"] = " ".join(texts)[:600]
    except Exception:
        return out
    return out


# ---------------------------------------------------------------- mots-clés

MOOD_WORDS: Dict[str, List[str]] = {
    "dark": ["dark", "ominous", "eerie", "horror", "sinister", "grim", "drone", "haunt", "spooky", "mysterious", "cinematic"],
    "tension": ["tense", "tension", "intense", "suspense", "dramatic", "pulse", "build", "thriller", "action", "cinematic"],
    "upbeat": ["cheerful", "happy", "upbeat", "groov", "dance", "pop", "funk", "energetic", "electro", "house", "bright", "fun"],
    "calm": ["relaxed", "chill", "ambient", "lofi", "lo-fi", "piano", "soft", "mellow", "dream", "acoustic", "gentle", "pad"],
}

SFX_WORDS: Dict[str, List[str]] = {
    "whoosh": ["whoosh", "swoosh", "swish", "woosh", "riser", "sweep", "transition"],
    "hush": ["whisper", "breath", "hush", "air", "wind"],
    "impact": ["impact", "hit", "boom", "slam", "thud", "punch", "braam"],
    "drop": ["drop", "downlifter", "sub boom", "subdrop", "fall"],
    "coins": ["coin", "cash", "register", "money"],
    "ding": ["ding", "bell", "notification"],
    "knock": ["knock", "door"],
    "creak": ["creak", "squeak"],
    "pop": ["pop", "click", "bubble", "blip"],
    "chime": ["chime", "glock", "sparkle", "twinkle"],
    "heartbeat": ["heartbeat", "heart beat", "heart"],
}

SFX_FOLDER_HINTS = ("sound effect", "sfx", "foley", "fx", "one shot", "one-shot")


def _tags_for(path: Path, root: Path, meta: str = "") -> str:
    try:
        rel = str(path.relative_to(root))
    except ValueError:
        rel = path.name
    txt = f"{rel} {meta}".lower()
    return re.sub(r"[_\-.]+", " ", txt)


def build_index(roots: Optional[List[Path]] = None) -> Dict[str, Any]:
    roots = default_roots() if roots is None else roots
    items: List[Dict[str, Any]] = []
    for root in roots:
        for dirpath, _dirs, files in os.walk(root):
            for name in files:
                if not name.lower().endswith(AUDIO_EXT):
                    continue
                p = Path(dirpath) / name
                info = read_caf_info(str(p)) if name.lower().endswith(".caf") else {}
                items.append({
                    "path": str(p),
                    "tags": _tags_for(p, root, info.get("meta", "")),
                    "duration": info.get("duration"),
                })
                if len(items) >= MAX_FILES:
                    break
    return {"version": INDEX_VERSION, "signature": _signature(roots), "items": items}


def _signature(roots: List[Path]) -> str:
    parts = []
    for r in roots:
        try:
            parts.append(f"{r}:{int(r.stat().st_mtime)}")
            for sub in sorted(r.iterdir())[:200]:
                if sub.is_dir():
                    parts.append(f"{sub.name}:{int(sub.stat().st_mtime)}")
        except OSError:
            continue
    return hashlib.sha1("|".join(parts).encode("utf-8")).hexdigest()


_INDEX_MEMO: Dict[str, Any] = {}


def load_index(roots: Optional[List[Path]] = None, index_path: Path = INDEX_PATH) -> List[Dict[str, Any]]:
    roots = default_roots() if roots is None else roots
    if not roots:
        return []
    sig = _signature(roots)
    if _INDEX_MEMO.get("signature") == sig and _INDEX_MEMO.get("path") == str(index_path):
        return _INDEX_MEMO["items"]
    data = None
    try:
        data = json.loads(Path(index_path).read_text(encoding="utf-8"))
    except Exception:
        data = None
    if not isinstance(data, dict) or data.get("version") != INDEX_VERSION or data.get("signature") != sig:
        data = build_index(roots)
        try:
            Path(index_path).parent.mkdir(parents=True, exist_ok=True)
            tmp = Path(str(index_path) + ".tmp")
            tmp.write_text(json.dumps(data), encoding="utf-8")
            os.replace(tmp, index_path)
        except OSError:
            pass
    _INDEX_MEMO.update({"signature": sig, "path": str(index_path), "items": data.get("items") or []})
    return _INDEX_MEMO["items"]


def _score(tags: str, words: List[str]) -> int:
    """Nombre de mots-clés présents en début de mot (« air » ne compte pas dans « chair »)."""
    return sum(1 for w in words if re.search(r"\b" + re.escape(w), tags))


def _is_sfx_like(it: Dict[str, Any]) -> bool:
    d = it.get("duration")
    return any(re.search(r"\b" + re.escape(h) + r"\b", it["tags"]) for h in SFX_FOLDER_HINTS) or (isinstance(d, (int, float)) and d <= 3.0)


def _pick(cands: List[Dict[str, Any]], seed: str) -> Optional[str]:
    cands = [c for c in cands if os.path.exists(c["path"])]
    if not cands:
        return None
    k = int(hashlib.sha1((seed or "x").encode("utf-8")).hexdigest(), 16) % len(cands)
    return cands[k]["path"]


def pick_music(mood: str, seed: str = "", items: Optional[List[Dict[str, Any]]] = None) -> Optional[str]:
    """Boucle musicale (>= 4 s, pas un bruitage) qui correspond le mieux à l'ambiance."""
    if items is None:
        if not is_enabled():
            return None
        items = load_index()
    words = MOOD_WORDS.get(mood) or MOOD_WORDS["calm"]
    scored = []
    for it in items:
        d = it.get("duration")
        if (isinstance(d, (int, float)) and d < 4.0) or _is_sfx_like(it):
            continue
        s = _score(it["tags"], words)
        if s:
            scored.append((s, it))
    if not scored:
        return None
    best = max(s for s, _ in scored)
    # les mieux notées ; parmi elles, les plus longues (moins de répétition audible)
    top = [it for s, it in scored if s == best]
    top.sort(key=lambda it: -(it.get("duration") or 0))
    return _pick(top[:12], seed)


def pick_sfx(kind: str, seed: str = "", items: Optional[List[Dict[str, Any]]] = None) -> Optional[str]:
    """Bruitage court (<= 4 s) du type demandé (whoosh, impact, ding...)."""
    if items is None:
        if not is_enabled():
            return None
        items = load_index()
    words = SFX_WORDS.get(kind)
    if not words:
        return None
    cands = []
    for it in items:
        d = it.get("duration")
        if isinstance(d, (int, float)) and d > 4.0:
            continue
        if _score(it["tags"], words) and (_is_sfx_like(it) or d is not None):
            cands.append(it)
    return _pick(cands, f"{seed}|{kind}")


def credit_for(path: str) -> Dict[str, Any]:
    return {"source": "apple_loops", "kind": "audio", "title": Path(path).stem,
            "attribution_required": False, "text": f"Apple Loops : {Path(path).stem}"}
