"""Cache disque atomique (TTL 24 h) pour les recherches médias et pistes musicales IA de ClipRoll.

Inspiré des bonnes pratiques d'écriture atomique (.tmp -> os.replace) et de nettoyage
des paramètres d'URL sensibles pour éviter de stocker des tokens sur disque.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlsplit, urlunsplit

from config import STORAGE_DIR

CACHE_DIR = STORAGE_DIR / "media_cache"
DEFAULT_TTL_SECONDS = 24 * 60 * 60
_LOCK = threading.Lock()


def sanitize_public_url(url: str) -> Optional[str]:
    """Supprime les paramètres de requête et identifiants d'une URL avant mise en cache."""
    if not isinstance(url, str) or not url.strip():
        return None
    try:
        parsed = urlsplit(url.strip())
    except Exception:
        return None
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return None
    if parsed.username is not None or parsed.password is not None:
        return None
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, "", ""))


def _key_path(namespace: str, key: str, ext: str = ".json") -> Path:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(f"{namespace}:{key}".encode("utf-8")).hexdigest()
    return CACHE_DIR / f"{namespace}_{digest[:24]}{ext}"


def get_json(namespace: str, key: str, ttl_seconds: int = DEFAULT_TTL_SECONDS) -> Optional[Any]:
    path = _key_path(namespace, key, ".json")
    if not path.exists():
        return None
    try:
        age = time.time() - path.stat().st_mtime
        if age > ttl_seconds:
            path.unlink(missing_ok=True)
            return None
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def set_json(namespace: str, key: str, payload: Any) -> Path:
    path = _key_path(namespace, key, ".json")
    data = json.dumps(payload, ensure_ascii=False)
    with _LOCK:
        fd, tmp = tempfile.mkstemp(prefix=".mc_", suffix=".tmp", dir=str(path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(data)
            os.replace(tmp, path)
        finally:
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass
    return path


def get_file(namespace: str, key: str, ext: str = ".mp3", ttl_seconds: int = DEFAULT_TTL_SECONDS) -> Optional[Path]:
    path = _key_path(namespace, key, ext)
    if not path.exists() or path.stat().st_size < 1000:
        return None
    try:
        if (time.time() - path.stat().st_mtime) > ttl_seconds:
            path.unlink(missing_ok=True)
            return None
        return path
    except Exception:
        return None


def put_file(namespace: str, key: str, content: bytes, ext: str = ".mp3") -> Path:
    path = _key_path(namespace, key, ext)
    with _LOCK:
        fd, tmp = tempfile.mkstemp(prefix=".mc_", suffix=".tmp", dir=str(path.parent))
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(content)
            os.replace(tmp, path)
        finally:
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass
    return path
