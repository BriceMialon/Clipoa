"""B-roll automatique : une image Openverse par plan, animée (zoom lent) et montée en vidéo 9:16 par FFmpeg.

Utilisé quand l'utilisateur choisit « Vidéo B-roll » sans fournir de MP4. Les plans viennent du plan de
production (calés sur la voix). Claude (modèle léger) traduit chaque plan en une requête courte en anglais,
car l'index Openverse est surtout anglophone ; sans IA, on cherche avec les mots-clés du script.
Les crédits (licence, auteur, lien) sont renvoyés pour être stockés dans les métadonnées de la vidéo.
"""

from __future__ import annotations

import json
import logging
import os
import re
import subprocess
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from config import FFMPEG_PATH
from core import openverse

logger = logging.getLogger("AutoBroll")

W, H, FPS = 1080, 1920, 30
MAX_SHOTS = 14
STOP_WORDS = set("""le la les un une des de du et ou en au aux ce cet cette ces que qui quoi dont il elle ils elles on nous vous
je tu mon ma mes ton ta tes son sa ses leur leurs pour par sur dans avec sans pas plus mais donc car est sont a ont
the and of to in on for with this that what why how""".split())


def _merge_shots(shots: List[Dict[str, Any]], duration: float, max_shots: int = MAX_SHOTS) -> List[Dict[str, Any]]:
    """Regroupe les plans voisins pour ne pas dépasser max_shots images (une image toutes les 2 s minimum)."""
    segs = [dict(s) for s in shots if float(s.get("end", 0)) > float(s.get("start", 0))]
    if not segs:
        n = max(1, min(max_shots, int(duration // 4) or 1))
        step = duration / n
        return [{"start": i * step, "end": (i + 1) * step, "desc": ""} for i in range(n)]
    while len(segs) > max_shots:
        i = min(range(len(segs) - 1), key=lambda k: segs[k + 1]["end"] - segs[k]["start"])
        a, b = segs[i], segs.pop(i + 1)
        a["end"] = b["end"]
        a["desc"] = " ".join(x for x in (a.get("desc"), b.get("desc")) if x)
    segs[0]["start"] = 0.0
    segs[-1]["end"] = max(float(segs[-1]["end"]), duration)
    for i in range(1, len(segs)):
        segs[i]["start"] = segs[i - 1]["end"]
    return segs


def fallback_query(text: str, extra: str = "") -> str:
    words = [w for w in re.findall(r"[A-Za-zÀ-ÿ']{3,}", f"{text} {extra}".lower()) if w not in STOP_WORDS]
    return " ".join(list(dict.fromkeys(words))[:3])


def ai_queries(script: Dict[str, Any], segs: List[Dict[str, Any]]) -> Optional[List[str]]:
    """Une requête d'image en anglais (2-4 mots, objet concret photographiable) par plan, via Claude."""
    try:
        from core.claude_bridge import ClaudeBridge
    except Exception:
        return None
    lines = "\n".join(f"{i + 1}. {(s.get('desc') or '')[:160]}" for i, s in enumerate(segs))
    prompt = (
        f"Short vidéo : « {(script.get('title') or '')[:100]} ».\n"
        f"Plans (dans l'ordre) :\n{lines}\n\n"
        "Pour chaque plan, donne une requête de recherche de PHOTO libre de droits en anglais, 2 à 4 mots, "
        "un sujet concret et photographiable (objet, lieu, action), sans nom de marque ni de personne célèbre. "
        f'Réponds uniquement en JSON : {{"queries": ["...", ...]}} avec exactement {len(segs)} éléments.'
    )
    try:
        raw = ClaudeBridge.query(prompt, action="broll_queries", model="haiku") or ""
        data = json.loads(raw[raw.find("{"): raw.rfind("}") + 1])
        qs = [str(q).strip()[:60] for q in data.get("queries") or []]
    except Exception as e:
        logger.info(f"Requêtes B-roll par l'IA indisponibles ({e}).")
        return None
    return qs if len(qs) == len(segs) and all(qs) else None


def _clip_cmd(image: str, out: str, secs: float, zoom_in: bool) -> List[str]:
    frames = max(2, int(round(secs * FPS)))
    z = "min(1+0.10*on/{n},1.10)".format(n=frames) if zoom_in else "max(1.10-0.10*on/{n},1.0)".format(n=frames)
    # fond : même image floutée plein cadre ; devant : image entière centrée, puis zoom lent (Ken Burns)
    vf = (
        f"[0:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},boxblur=30:2,eq=brightness=-0.12[bg];"
        f"[0:v]scale={W}:{H}:force_original_aspect_ratio=decrease[fg];"
        f"[bg][fg]overlay=(W-w)/2:(H-h)/2,scale={W * 3 // 2}:{H * 3 // 2},"
        f"zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={W}x{H}:fps={FPS},"
        "format=yuv420p[v]"
    )
    return [FFMPEG_PATH, "-y", "-loop", "1", "-i", image, "-filter_complex", vf, "-map", "[v]",
            "-frames:v", str(frames), "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-an", out]


def build(
    plan: Dict[str, Any],
    script: Dict[str, Any],
    duration: float,
    out_dir: Path,
    session_id: str,
    progress: Optional[Callable[[int, str], None]] = None,
) -> Optional[Dict[str, Any]]:
    """Fabrique le fond B-roll. Renvoie {'video': chemin, 'credits': [...]} ou None (repli fond animé)."""
    if not openverse.is_enabled():
        return None
    segs = _merge_shots(plan.get("shots") or [], float(duration))
    queries = ai_queries(script, segs) or []
    kw = plan.get("keywords") or {}
    kw_txt = " ".join(str(x) for v in (kw.values() if isinstance(kw, dict) else []) for x in (v or []))
    work = Path(out_dir) / f"{session_id}_broll"
    work.mkdir(parents=True, exist_ok=True)
    used_ids, credits, clips = set(), [], []
    last_image = None
    for i, seg in enumerate(segs):
        q = queries[i] if i < len(queries) else fallback_query(seg.get("desc") or "", kw_txt or script.get("title") or "")
        image, credit = None, None
        for cand in openverse.search_images(q or (script.get("title") or "")):
            if cand.get("id") in used_ids:
                continue
            path = openverse.download(cand, "image")
            if path:
                image, credit = path, openverse.attribution_for(cand, "image")
                used_ids.add(cand.get("id"))
                break
        if not image:
            image = last_image  # pas de résultat : on garde l'image précédente (zoom inverse)
        if not image:
            continue
        last_image = image
        if credit:
            credits.append(dict(credit, query=q, shot=i))
        clip = str(work / f"clip_{i:02d}.mp4")
        secs = float(seg["end"]) - float(seg["start"])
        try:
            r = subprocess.run(_clip_cmd(image, clip, secs, zoom_in=(i % 2 == 0)), capture_output=True, text=True, timeout=180)
        except Exception as e:
            logger.warning(f"Plan B-roll {i} ignoré ({e}).")
            continue
        if r.returncode == 0 and os.path.exists(clip):
            clips.append(clip)
        if progress:
            progress(60 + int(25 * (i + 1) / len(segs)), f"🖼️ B-roll Openverse : plan {i + 1}/{len(segs)}")
    if not clips or not credits:
        return None
    lst = work / "clips.txt"
    lst.write_text("".join(f"file '{Path(c).name}'\n" for c in clips), encoding="utf-8")
    out = str(Path(out_dir) / f"{session_id}_broll.mp4")
    r = subprocess.run([FFMPEG_PATH, "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", out],
                       capture_output=True, text=True, timeout=180)
    if r.returncode != 0 or not os.path.exists(out):
        logger.warning(f"Assemblage B-roll échoué : {r.stderr[-300:]}")
        return None
    return {"video": out, "credits": credits}
