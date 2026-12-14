"""Openverse (api.openverse.org) : images et sons sous licence libre pour les Shorts ClipRoll.

Règles :
- Licences retenues par défaut : CC0, domaine public (PDM) et CC BY (attribution obligatoire).
  Les licences NC (pas d'usage commercial), ND (pas de modification) et SA (partage à l'identique)
  sont exclues, y compris si l'API en renvoie malgré le filtre.
- Chaque média utilisé produit une « attribution » stockée dans les métadonnées de la vidéo.
- Recherches et fichiers en cache disque (core.media_cache) pour limiter les appels anonymes
  (l'API anonyme est limitée en nombre de requêtes).
- Aucune erreur réseau ne doit casser une fabrication : toutes les fonctions renvoient [] / None.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import time
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional

from core import media_cache
from core.settings_store import load_settings

logger = logging.getLogger("Openverse")

API_BASE = "https://api.openverse.org/v1"
USER_AGENT = "ClipRoll/1.0 (application locale de montage video)"
COMMERCIAL_LICENSES = ("cc0", "pdm", "by")
SEARCH_TTL = 7 * 24 * 3600
FILE_TTL = 30 * 24 * 3600
MAX_DOWNLOAD_BYTES = 15 * 1024 * 1024
ALLOWED_IMAGE_EXT = (".jpg", ".jpeg", ".png", ".webp")
ALLOWED_AUDIO_EXT = (".mp3", ".wav", ".ogg", ".flac", ".m4a", ".aif", ".aiff")

LICENSE_LABELS = {"cc0": "CC0", "pdm": "Domaine public", "by": "CC BY"}


def is_enabled() -> bool:
    try:
        return bool((load_settings().get("media_sources") or {}).get("openverse", True))
    except Exception:
        return True


def license_ok(lic: Any) -> bool:
    """Vrai seulement pour CC0, PDM et CC BY (jamais NC, ND ni SA)."""
    lic = str(lic or "").strip().lower()
    if not lic or any(bad in lic for bad in ("nc", "nd", "sa")):
        return False
    return lic in COMMERCIAL_LICENSES


def attribution_for(item: Dict[str, Any], kind: str) -> Dict[str, Any]:
    """Crédit prêt à stocker (et à afficher en description pour les CC BY)."""
    lic = str(item.get("license") or "").lower()
    ver = str(item.get("license_version") or "").strip()
    label = LICENSE_LABELS.get(lic, lic.upper())
    if lic == "by" and ver:
        label = f"CC BY {ver}"
    title = (item.get("title") or "Sans titre").strip()
    creator = (item.get("creator") or "").strip()
    text = item.get("attribution") or f"« {title} »" + (f" par {creator}" if creator else "") + f", {label}"
    return {
        "source": "openverse",
        "kind": kind,
        "id": item.get("id", ""),
        "title": title,
        "creator": creator,
        "license": lic,
        "license_version": ver,
        "license_url": item.get("license_url") or "",
        "landing_url": item.get("foreign_landing_url") or "",
        "provider": item.get("source") or item.get("provider") or "",
        "attribution_required": lic == "by",
        "text": str(text).strip(),
    }


_STATE = {"offline_until": 0.0}
OFFLINE_PAUSE_S = 300.0


def _get_json(url: str, timeout: float = 8.0) -> Optional[Dict[str, Any]]:
    # Après un échec réseau, on n'insiste pas pendant 5 min : une vidéo sans Internet ne doit pas attendre
    # un délai d'expiration par bruitage.
    if time.time() < _STATE["offline_until"]:
        return None
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception as e:
        _STATE["offline_until"] = time.time() + OFFLINE_PAUSE_S
        logger.info(f"Openverse indisponible ({e}), pause de 5 min.")
        return None


def _search(media: str, query: str, extra: Dict[str, str], page_size: int = 20) -> List[Dict[str, Any]]:
    query = " ".join((query or "").split())[:120]
    if not query or not is_enabled():
        return []
    params = {
        "q": query,
        "license": ",".join(COMMERCIAL_LICENSES),
        "page_size": str(max(1, min(50, page_size))),
        "mature": "false",
        **extra,
    }
    key = hashlib.sha1(f"{media}|{json.dumps(params, sort_keys=True)}".encode("utf-8")).hexdigest()
    cached = media_cache.get_json("openverse_search", key, ttl_seconds=SEARCH_TTL)
    if isinstance(cached, list):
        return cached
    data = _get_json(f"{API_BASE}/{media}/?{urllib.parse.urlencode(params)}")
    if data is None:
        return []
    results = [r for r in (data.get("results") or []) if isinstance(r, dict) and license_ok(r.get("license")) and r.get("url")]
    try:
        media_cache.set_json("openverse_search", key, results)
    except Exception:
        pass
    return results


def search_images(query: str, page_size: int = 20, vertical: bool = True) -> List[Dict[str, Any]]:
    extra = {"aspect_ratio": "tall"} if vertical else {}
    res = _search("images", query, extra, page_size)
    if vertical and len(res) < 3:
        # peu d'images verticales : on accepte les autres (recadrage/flou de fond au montage)
        res = res + [r for r in _search("images", query, {}, page_size) if r not in res]
    return res


def search_audio(query: str, category: str = "", page_size: int = 20) -> List[Dict[str, Any]]:
    extra = {"category": category} if category in ("music", "sound_effect") else {}
    return _search("audio", query, extra, page_size)


def _ext_for(url: str, allowed: tuple, default: str) -> str:
    ext = os.path.splitext(urllib.parse.urlsplit(url).path)[1].lower()
    return ext if ext in allowed else default


def download(item: Dict[str, Any], kind: str) -> Optional[str]:
    """Télécharge le média (avec cache). kind = 'image' | 'audio'. Renvoie le chemin local ou None."""
    url = str(item.get("url") or "").strip()
    # sanitize_public_url sert de contrôle (http/https, pas d'identifiants dans l'URL)
    if not media_cache.sanitize_public_url(url) or not license_ok(item.get("license")):
        return None
    allowed, default = (ALLOWED_IMAGE_EXT, ".jpg") if kind == "image" else (ALLOWED_AUDIO_EXT, ".mp3")
    ext = _ext_for(url, allowed, default)
    key = hashlib.sha1(f"{item.get('id', '')}|{url}".encode("utf-8")).hexdigest()
    ns = "openverse_img" if kind == "image" else "openverse_audio"
    cached = media_cache.get_file(ns, key, ext=ext, ttl_seconds=FILE_TTL)
    if cached:
        return str(cached)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            ctype = (resp.headers.get("Content-Type") or "").lower()
            if ctype and not (ctype.startswith(kind) or "octet-stream" in ctype or (kind == "audio" and "ogg" in ctype)):
                return None
            data = resp.read(MAX_DOWNLOAD_BYTES + 1)
    except Exception as e:
        logger.info(f"Téléchargement Openverse refusé ({e}).")
        return None
    if len(data) < 1000 or len(data) > MAX_DOWNLOAD_BYTES:
        return None
    return str(media_cache.put_file(ns, key, data, ext=ext))


def fetch_audio(query: str, category: str, max_seconds: Optional[float] = None,
                min_seconds: Optional[float] = None, seed: str = "") -> Optional[Dict[str, Any]]:
    """Premier son téléchargeable qui respecte la durée voulue. Renvoie {'path', 'credit'} ou None."""
    cands = []
    for r in search_audio(query, category):
        d = r.get("duration")  # millisecondes
        secs = float(d) / 1000.0 if isinstance(d, (int, float)) and d else None
        if secs is not None and ((max_seconds and secs > max_seconds) or (min_seconds and secs < min_seconds)):
            continue
        cands.append(r)
    if seed and cands:
        k = int(hashlib.sha1(seed.encode("utf-8")).hexdigest(), 16) % len(cands)
        cands = cands[k:] + cands[:k]
    for r in cands[:4]:
        path = download(r, "audio")
        if path:
            return {"path": path, "credit": attribution_for(r, "audio")}
    return None


def credits_text(credits: List[Dict[str, Any]]) -> str:
    """Bloc de crédits à coller en description (obligatoire pour les CC BY, conseillé pour les autres)."""
    seen, lines = set(), []
    for c in credits or []:
        if c.get("source") != "openverse":
            continue
        line = c.get("text") or ""
        if c.get("landing_url"):
            line += f" ({c['landing_url']})"
        if line and line not in seen:
            seen.add(line)
            lines.append(f"- {line}")
    return ("Crédits médias (Openverse) :\n" + "\n".join(lines)) if lines else ""
