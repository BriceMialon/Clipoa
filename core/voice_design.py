"""
« Créer ma voix française » : une voix conçue (Voice Design ElevenLabs) sur le compte de l'utilisateur.

Pourquoi : avec une clé API gratuite, ElevenLabs refuse toutes les voix de sa bibliothèque (Orion, Tenko…),
même ajoutées au compte. Une voix conçue appartient au compte (catégorie « generated ») : l'API l'accepte
en offre gratuite. Chaque utilisateur crée la sienne en un clic, sur SON compte, avec SA clé.

1) design() : 3 essais audio d'après une description (aucune voix enregistrée, quelques crédits) ;
2) save() : enregistre l'essai choisi sur le compte et le valide dans « Mes voix » pour la narration.
"""
from typing import Any, Dict, List, Optional

import requests

API = "https://api.elevenlabs.io/v1"
MODEL = "eleven_ttv_v3"

PRESETS: Dict[str, Dict[str, Any]] = {
    "narrateur": {
        "name": "ClipRoll Narrateur FR",
        "roles": ["narrateur_recit", "narrateur_energique", "explication"],
        "description": ("Narrateur masculin français natif (accent de France, aucun accent étranger), voix chaude, "
                        "posée et grave, conteur captivant pour des histoires et des vidéos courtes, diction claire, rythme vivant."),
    },
    "narratrice": {
        "name": "ClipRoll Narratrice FR",
        "roles": ["narratrice", "explication"],
        "description": ("Narratrice française native (accent de France, aucun accent étranger), voix chaleureuse et "
                        "expressive, conteuse captivante pour des histoires et des vidéos courtes, diction claire, rythme vivant."),
    },
}
SAMPLE = ("Ce soir-là, personne ne s'attendait à ce qui allait arriver. Moi, je pensais rentrer tranquillement chez moi. "
          "Mais au coin de la rue, une lumière bizarre clignotait. Je me suis approché, doucement. "
          "Et là, j'ai compris que ma vie ne serait plus jamais la même.")


class VoiceDesignError(RuntimeError):
    pass


def _err(res) -> str:
    try:
        d = res.json().get("detail")
        msg = d.get("message") if isinstance(d, dict) else d
    except Exception:
        msg = ""
    return f"ElevenLabs a refusé ({res.status_code}) : {str(msg or res.text)[:200]}"


def design(key: str, preset: str = "narrateur", description: Optional[str] = None) -> List[Dict[str, Any]]:
    """3 essais : [{generated_voice_id, audio (data URL mp3), seconds}]. Rien n'est ajouté au compte."""
    if not key:
        raise VoiceDesignError("Branche d'abord ton compte ElevenLabs.")
    p = PRESETS.get(preset) or PRESETS["narrateur"]
    desc = (description or p["description"]).strip()[:1000]
    res = requests.post(f"{API}/text-to-voice/design", headers={"xi-api-key": key},
                        json={"voice_description": desc, "text": SAMPLE, "model_id": MODEL}, timeout=120)
    if res.status_code != 200:
        raise VoiceDesignError(_err(res))
    out = []
    for pv in (res.json().get("previews") or [])[:3]:
        if pv.get("generated_voice_id") and pv.get("audio_base_64"):
            out.append({"generated_voice_id": pv["generated_voice_id"], "seconds": pv.get("duration_secs"),
                        "audio": "data:" + (pv.get("media_type") or "audio/mpeg") + ";base64," + pv["audio_base_64"]})
    if not out:
        raise VoiceDesignError("ElevenLabs n'a renvoyé aucun essai de voix.")
    return out


def save(key: str, generated_voice_id: str, preset: str = "narrateur", name: Optional[str] = None,
         description: Optional[str] = None) -> Dict[str, Any]:
    """Enregistre l'essai choisi sur le compte, puis le valide dans « Mes voix » pour ses emplois."""
    if not key or not generated_voice_id:
        raise VoiceDesignError("Essai de voix manquant.")
    p = PRESETS.get(preset) or PRESETS["narrateur"]
    vname = (name or p["name"]).strip()[:100]
    res = requests.post(f"{API}/text-to-voice", headers={"xi-api-key": key}, timeout=60,
                        json={"voice_name": vname, "voice_description": (description or p["description"])[:1000],
                              "generated_voice_id": str(generated_voice_id),
                              "labels": {"language": "fr", "accent": "french", "use_case": "narration"}})
    if res.status_code != 200:
        raise VoiceDesignError(_err(res))
    vid = res.json().get("voice_id")
    if not vid:
        raise VoiceDesignError("ElevenLabs n'a pas renvoyé l'identifiant de la voix.")
    add_to_roster(vid, vname, p["roles"])
    return {"voice_id": vid, "name": vname, "roles": p["roles"]}


def add_to_roster(voice_id: str, name: str, roles: List[str]) -> None:
    from core import voice_casting
    from core.settings_store import save_settings
    roster = [r for r in voice_casting.load_roster() if r.get("voice_id") != voice_id]
    roster.append({"voice_id": voice_id, "name": name, "roles": list(roles)})
    save_settings({"elevenlabs": {"voice_roster": voice_casting.sanitize_roster(roster)}})
