# -*- coding: utf-8 -*-
"""
Données sociales en LECTURE seule (TikTok, YouTube) par un service externe, isolé ici.

Fournisseur actuel : Monid « Free Social API » (https://monid.ai/lp/free-social-api), sorti le 07/12/2026.
- Clé gratuite à créer sur https://app.monid.ai (champ `monid_api_key`, chiffré par core/vault.py).
- Limite gratuite annoncée : 50 appels/heure, 200/jour (remise à zéro 00:00 UTC). Au-delà, Monid facture :
  on envoie toujours `maxCost: 0` pour ne JAMAIS payer sans le vouloir.
- Les données viennent de scrapers tiers : c'est pourquoi tout ce qui s'en sert reste coupé en édition
  publique (core/edition.py, routes /api/inspiration et /api/competitors).

Contrat pour le reste de l'app : les fonctions publiques renvoient des vidéos au FORMAT yt-dlp
(`id, title, description, webpage_url, view_count, like_count, comment_count, duration, upload_date,
timestamp, uploader, thumbnail, tags`) pour que le radar et le scan de concurrents les lisent comme avant.
Toute panne (pas de clé, quota, service tombé, réponse illisible) lève SocialDataUnavailable :
l'appelant retombe alors sur yt-dlp. Changer de fournisseur = réécrire ce seul fichier.
"""
import re
import threading
import time
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple

API_BASE = "https://api.monid.ai/v1"
PROVIDER = "sft"  # « Simple Free Tools », les outils gratuits de Monid
ENDPOINTS = {
    "tiktok_search": "/free/tiktok/search",
    "tiktok_videos": "/free/tiktok/videos",
    "youtube_search": "/free/youtube/search",
    "youtube_channel_videos": "/free/youtube/channel-videos",
}
TIMEOUT = 40
POLL_MAX_S = 60

# Noms possibles des champs d'entrée (le schéma exact est lu une fois par /v1/inspect, gratuit)
_INPUT_ALIASES = {
    "query": ("query", "keyword", "keywords", "q", "search", "searchQuery", "search_query", "term"),
    "limit": ("limit", "count", "maxItems", "max_items", "maxResults", "max_results", "num", "number"),
    "handle": ("handle", "username", "user", "uniqueId", "unique_id", "profile", "channel", "channelId",
               "channel_id", "channelHandle", "url", "profileUrl", "channelUrl"),
}

_SCHEMA_CACHE: Dict[str, Optional[Dict[str, Any]]] = {}
_LOCK = threading.Lock()


class SocialDataUnavailable(RuntimeError):
    """Le service de données sociales ne peut pas répondre : l'appelant doit utiliser son repli."""


# ---------- clé ----------

def get_api_key() -> str:
    try:
        from core.settings_store import load_settings
        return str(load_settings().get("monid_api_key") or "").strip()
    except Exception:
        return ""


def is_configured() -> bool:
    return bool(get_api_key())


def status() -> Dict[str, Any]:
    return {"provider": "monid", "configured": is_configured(),
            "free_limits": "50 appels/heure, 200/jour", "signup_url": "https://app.monid.ai/?onboarding=1"}


# ---------- appels HTTP ----------

def _post(path: str, payload: Dict[str, Any], key: str) -> Any:
    import requests
    try:
        r = requests.post(f"{API_BASE}{path}", json=payload, timeout=TIMEOUT,
                          headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    except Exception as e:
        raise SocialDataUnavailable(f"Monid injoignable : {str(e)[:120]}")
    return _read(r, key)


def _read(r: Any, key: str) -> Any:
    code = getattr(r, "status_code", 0)
    if code in (401, 403):
        raise SocialDataUnavailable("Clé Monid refusée.")
    if code == 402:
        raise SocialDataUnavailable("Quota gratuit Monid épuisé (on ne paie jamais : repli sur la méthode locale).")
    if code == 429:
        raise SocialDataUnavailable("Trop d'appels Monid (limite gratuite 50/heure, 200/jour).")
    if code >= 500 or code == 408:
        raise SocialDataUnavailable(f"Monid indisponible (HTTP {code}).")
    try:
        data = r.json()
    except Exception:
        raise SocialDataUnavailable(f"Réponse Monid illisible (HTTP {code}).")
    if code == 202 and isinstance(data, dict) and data.get("runId"):
        return _poll(str(data["runId"]), key)
    if code >= 400:
        msg = data.get("message") or data.get("error") if isinstance(data, dict) else ""
        raise SocialDataUnavailable(f"Monid a refusé la requête (HTTP {code}) {str(msg or '')[:120]}".strip())
    return data


def _poll(run_id: str, key: str) -> Any:
    import requests
    if not re.fullmatch(r"[A-Za-z0-9_\-:.]{1,128}", run_id):
        raise SocialDataUnavailable("Identifiant de tâche Monid invalide.")
    deadline = time.time() + POLL_MAX_S
    while time.time() < deadline:
        time.sleep(2)
        try:
            r = requests.get(f"{API_BASE}/runs/{run_id}", timeout=TIMEOUT,
                             headers={"Authorization": f"Bearer {key}"})
            data = r.json()
        except Exception:
            continue
        st = str((data or {}).get("status") or "")
        if st not in ("READY", "RUNNING", "STOPPING"):
            return data
    raise SocialDataUnavailable("Monid trop lent (plus d'une minute).")


def _schema_fields(endpoint: str, key: str) -> Optional[List[str]]:
    """Noms des champs d'entrée de l'endpoint (via /v1/inspect, gratuit, mis en cache). None si inconnu."""
    with _LOCK:
        if endpoint in _SCHEMA_CACHE:
            sch = _SCHEMA_CACHE[endpoint]
            return list(sch.keys()) if sch else None
    props: Optional[Dict[str, Any]] = None
    try:
        data = _post("/inspect", {"provider": PROVIDER, "endpoint": endpoint}, key)
        props = _find_properties(data)
    except SocialDataUnavailable:
        props = None
    with _LOCK:
        _SCHEMA_CACHE[endpoint] = props
    return list(props.keys()) if props else None


def _find_properties(node: Any, depth: int = 0) -> Optional[Dict[str, Any]]:
    """Cherche le premier bloc JSON-Schema `properties` du corps de requête dans la réponse d'inspect."""
    if depth > 6:
        return None
    if isinstance(node, dict):
        for k in ("body", "inputSchema", "input_schema", "input", "schema", "requestBody"):
            sub = node.get(k)
            found = _find_properties(sub, depth + 1) if sub is not None else None
            if found:
                return found
        props = node.get("properties")
        if isinstance(props, dict) and props and not ({"body", "queryParams"} & set(props.keys())):
            return props
        for v in node.values():
            if isinstance(v, (dict, list)):
                found = _find_properties(v, depth + 1)
                if found:
                    return found
    elif isinstance(node, list):
        for v in node[:20]:
            found = _find_properties(v, depth + 1)
            if found:
                return found
    return None


def build_body(wanted: Dict[str, Any], fields: Optional[Iterable[str]]) -> Dict[str, Any]:
    """Place nos valeurs (query, limit, handle) sous les noms que l'endpoint attend."""
    body: Dict[str, Any] = {}
    flist = list(fields or [])
    lower = {f.lower(): f for f in flist}
    for k, v in wanted.items():
        if v in (None, ""):
            continue
        if not flist:
            body[k] = v
            continue
        for alias in _INPUT_ALIASES.get(k, (k,)):
            if alias.lower() in lower:
                body[lower[alias.lower()]] = v
                break
    return body


def run(endpoint_key: str, wanted: Dict[str, Any]) -> Any:
    """Lance un endpoint gratuit et renvoie la sortie brute du fournisseur."""
    key = get_api_key()
    if not key:
        raise SocialDataUnavailable("Pas de clé Monid.")
    endpoint = ENDPOINTS[endpoint_key]
    body = build_body(wanted, _schema_fields(endpoint, key))
    if not body:
        raise SocialDataUnavailable("Schéma Monid inattendu (aucun champ reconnu).")
    data = _post("/run", {"provider": PROVIDER, "endpoint": endpoint, "maxCost": 0,
                          "input": {"body": body}, "tag": "cliproll"}, key)
    if isinstance(data, dict):
        if data.get("status") == "BLOCKED":
            raise SocialDataUnavailable("Monid a bloqué l'appel (quota ou budget).")
        if "output" in data:
            return data.get("output")
    return data


# ---------- normalisation au format yt-dlp ----------

_LIST_KEYS = ("items", "videos", "results", "data", "posts", "aweme_list", "contents", "list")


def extract_items(raw: Any, depth: int = 0) -> List[Dict[str, Any]]:
    if depth > 4 or raw is None:
        return []
    if isinstance(raw, list):
        dicts = [x for x in raw if isinstance(x, dict)]
        if dicts and any(_looks_like_video(d) for d in dicts[:5]):
            return dicts
        for d in dicts[:3]:
            sub = extract_items(d, depth + 1)
            if sub:
                return sub
        return dicts
    if isinstance(raw, dict):
        for k in _LIST_KEYS:
            if k in raw:
                sub = extract_items(raw[k], depth + 1)
                if sub:
                    return sub
        if _looks_like_video(raw):
            return [raw]
    return []


def _looks_like_video(d: Dict[str, Any]) -> bool:
    keys = {k.lower() for k in d.keys()}
    return bool(keys & {"playcount", "play_count", "viewcount", "view_count", "views", "videoid", "video_id",
                        "awemeid", "aweme_id", "url", "weburl", "webvideourl", "shareurl", "link"})


def _get(d: Any, *paths: str) -> Any:
    for path in paths:
        cur = d
        for part in path.split("."):
            if isinstance(cur, dict) and part in cur:
                cur = cur[part]
            else:
                cur = None
                break
        if cur not in (None, ""):
            return cur
    return None


def _num(v: Any) -> int:
    if v is None:
        return 0
    if isinstance(v, (int, float)):
        return int(v)
    s = str(v).strip().replace(",", "").replace(" ", "").replace(" ", "").upper()
    m = re.match(r"^([\d.]+)([KMB])?", s)
    if not m:
        return 0
    try:
        n = float(m.group(1))
    except ValueError:
        return 0
    return int(n * {"K": 1e3, "M": 1e6, "B": 1e9}.get(m.group(2) or "", 1))


def _date(v: Any) -> Tuple[str, Optional[float]]:
    """(upload_date AAAAMMJJ, timestamp) depuis un epoch ou une date ISO."""
    if v in (None, ""):
        return "", None
    try:
        if isinstance(v, (int, float)) or str(v).isdigit():
            ts = float(v)
            if ts > 1e12:
                ts /= 1000.0
            return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y%m%d"), ts
        s = str(v).strip()
        if re.fullmatch(r"\d{8}", s):
            return s, None
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.strftime("%Y%m%d"), dt.timestamp()
    except Exception:
        return "", None


def _duration(v: Any) -> int:
    if v in (None, ""):
        return 0
    if isinstance(v, (int, float)):
        return int(v / 1000) if v > 10_000 else int(v)
    s = str(v)
    m = re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", s)
    if m:
        h, mi, se = (int(x or 0) for x in m.groups())
        return h * 3600 + mi * 60 + se
    parts = s.split(":")
    if all(p.isdigit() for p in parts) and 1 < len(parts) <= 3:
        tot = 0
        for p in parts:
            tot = tot * 60 + int(p)
        return tot
    return _num(s)


def to_ytdlp(item: Dict[str, Any], platform: str) -> Optional[Dict[str, Any]]:
    """Une vidéo du fournisseur -> dict au format yt-dlp. None si ni lien ni identifiant."""
    vid = str(_get(item, "id", "videoId", "video_id", "awemeId", "aweme_id", "aweme_info.aweme_id") or "")
    author = str(_get(item, "author.uniqueId", "author.unique_id", "authorMeta.name", "author.username",
                      "author.name", "channelTitle", "channel.name", "channelName", "channel_title",
                      "uploader", "username", "author", "channel") or "")
    if isinstance(_get(item, "author"), dict) and author.startswith("{"):
        author = ""
    url = str(_get(item, "webVideoUrl", "web_video_url", "url", "link", "shareUrl", "share_url", "videoUrl") or "")
    if not url.startswith("http"):
        if platform == "youtube" and vid:
            url = f"https://www.youtube.com/shorts/{vid}"
        elif platform == "tiktok" and vid and author:
            url = f"https://www.tiktok.com/@{author.lstrip('@')}/video/{vid}"
        else:
            url = ""
    if not url and not vid:
        return None
    title = str(_get(item, "title", "desc", "description", "caption", "text", "snippet.title") or "").strip()
    upload_date, ts = _date(_get(item, "createTime", "create_time", "createTimeISO", "publishedAt",
                                 "published_at", "publishDate", "uploadDate", "upload_date", "published",
                                 "date", "snippet.publishedAt"))
    thumb = _get(item, "thumbnail", "thumbnailUrl", "cover", "video.cover", "covers.default",
                 "videoMeta.coverUrl", "thumbnails.high.url", "snippet.thumbnails.high.url")
    if isinstance(thumb, list):
        thumb = (thumb[-1] or {}).get("url") if thumb and isinstance(thumb[-1], dict) else (thumb[-1] if thumb else "")
    tags = _get(item, "hashtags", "tags", "challenges", "keywords") or []
    if isinstance(tags, list):
        tags = [str(t.get("name") or t.get("title") or "") if isinstance(t, dict) else str(t) for t in tags]
    else:
        tags = []
    return {
        "id": vid,
        "title": title.splitlines()[0][:200] if title else "",
        "description": title[:1000],
        "webpage_url": url,
        "url": url,
        "view_count": _num(_get(item, "playCount", "play_count", "stats.playCount", "statistics.play_count",
                                "viewCount", "view_count", "views", "statistics.viewCount")),
        "like_count": _num(_get(item, "diggCount", "digg_count", "stats.diggCount", "statistics.digg_count",
                                "likeCount", "like_count", "likes", "statistics.likeCount")),
        "comment_count": _num(_get(item, "commentCount", "comment_count", "stats.commentCount",
                                   "statistics.comment_count", "comments", "statistics.commentCount")),
        "duration": _duration(_get(item, "duration", "videoMeta.duration", "video.duration",
                                   "lengthSeconds", "length_seconds", "contentDetails.duration")),
        "upload_date": upload_date,
        "timestamp": ts,
        "uploader": author.lstrip("@"),
        "thumbnail": str(thumb or ""),
        "tags": [t for t in tags if t][:20],
    }


def _videos(endpoint_key: str, wanted: Dict[str, Any], platform: str, limit: int) -> List[Dict[str, Any]]:
    raw = run(endpoint_key, wanted)
    items = extract_items(raw)
    out = [v for v in (to_ytdlp(i, platform) for i in items) if v]
    if items and not out:
        raise SocialDataUnavailable("Format de réponse Monid inconnu.")
    return out[:limit]


# ---------- API publique (utilisée par le radar et le scan de concurrents) ----------

def search_videos(query: str, platform: str = "tiktok", limit: int = 20) -> List[Dict[str, Any]]:
    """Vidéos trouvées par mot-clé sur TikTok ou YouTube."""
    if platform not in ("tiktok", "youtube"):
        raise SocialDataUnavailable(f"Plateforme non couverte : {platform}")
    return _videos(f"{platform}_search", {"query": str(query)[:200], "limit": int(limit)}, platform, limit)


def handle_from_url(url: str, platform: str) -> str:
    """@pseudo ou identifiant de chaîne tiré d'une URL de compte (ou d'un @pseudo brut)."""
    s = (url or "").strip()
    m = re.search(r"/@([A-Za-z0-9_.\-]+)", s)
    if m:
        return m.group(1)
    if platform == "youtube":
        m = re.search(r"/(channel|c|user)/([A-Za-z0-9_\-]+)", s)
        if m:
            return m.group(2)
    if s.startswith("@"):
        return s[1:]
    return s if re.fullmatch(r"[A-Za-z0-9_.\-]{2,60}", s) else ""


def channel_videos(channel_url: str, limit: int = 30) -> List[Dict[str, Any]]:
    """Dernières vidéos d'un compte TikTok ou d'une chaîne YouTube."""
    u = (channel_url or "").lower()
    platform = "tiktok" if "tiktok.com" in u else ("youtube" if ("youtube.com" in u or "youtu.be" in u or u.startswith("@")) else "")
    if not platform:
        raise SocialDataUnavailable("Compte non couvert (seulement TikTok et YouTube).")
    handle = handle_from_url(channel_url, platform)
    if not handle:
        raise SocialDataUnavailable("Pseudo du compte introuvable dans le lien.")
    ep = "tiktok_videos" if platform == "tiktok" else "youtube_channel_videos"
    return _videos(ep, {"handle": handle, "limit": int(limit)}, platform, limit)


def test_key(key: str) -> Dict[str, Any]:
    """Vérifie la clé avec un appel gratuit (/v1/inspect), sans entamer le quota de recherches."""
    key = (key or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_\-]{10,200}", key):
        return {"ok": False, "error": "Format de clé invalide (attendu : monid_live_…)."}
    try:
        _post("/inspect", {"provider": PROVIDER, "endpoint": ENDPOINTS["tiktok_search"]}, key)
    except SocialDataUnavailable as e:
        return {"ok": False, "error": str(e)}
    return {"ok": True}
