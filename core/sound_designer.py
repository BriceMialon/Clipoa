import json
import logging
import os
import subprocess
import urllib.request
import wave
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from config import FFMPEG_PATH
from core import apple_loops, media_cache, openverse, production_method as pm
from core.settings_store import load_settings

logger = logging.getLogger("SoundDesigner")

ELEVENLABS_MUSIC_PROMPTS: Dict[str, str] = {
    "dark": "Dark atmospheric minimal cinematic underscore, subtle sub bass pulse, suspenseful, instrumental only, no vocals",
    "tension": "Modern rhythmic documentary tension beat, 112 bpm, subtle percussive pulse and low strings, instrumental only, no vocals",
    "upbeat": "Energetic modern social media creator background beat, 124 bpm, clean electronic groove, inspiring, instrumental only, no vocals",
    "calm": "Warm minimal lo-fi ambient underscore, soft keys and gentle texture, storytelling mood, instrumental only, no vocals",
}


def get_wav_duration(wav_path: str) -> float:
    try:
        with wave.open(wav_path, "rb") as w:
            frames = w.getnframes()
            rate = w.getframerate() or 24000
            return max(1.0, frames / float(rate))
    except Exception:
        return 45.0


# ---------------------------------------------------------------------------
# Musique d'ambiance générée par code (aucun Content ID) : une progression d'accords par ambiance
# ---------------------------------------------------------------------------
MUSIC_PRESETS: Dict[str, Dict[str, Any]] = {
    # Ré mineur + seconde mineure ré–mi bémol en ostinato grave (méthode Horreur)
    "dark": {
        "bar": 4.0,
        "chords": [(73.42, 110.0, 174.61), (58.27, 116.54, 146.83), (98.0, 146.83, 116.54), (110.0, 138.59, 164.81)],
        "extra": "0.10*sin(2*PI*(36.71*lt(mod(t,2),1)+38.89*gte(mod(t,2),1))*t)*exp(-3*mod(t,1))",
        "lowpass": 1100,
    },
    # La mineur, pulsation 112 bpm (méthode « Instance »)
    "tension": {
        "bar": 2.1429,
        "chords": [(110.0, 130.81, 164.81), (87.31, 130.81, 174.61), (65.41, 130.81, 164.81), (82.41, 123.47, 207.65)],
        "extra": "0.16*sin(2*PI*55*t)*exp(-14*mod(t,0.5357))*(1-exp(-300*mod(t,0.5357)))",
        "lowpass": 1500,
    },
    # Do majeur I–V–vi–IV + arpège pincé 120 bpm
    "upbeat": {
        "bar": 2.0,
        "chords": [(130.81, 164.81, 196.0), (98.0, 123.47, 146.83), (110.0, 130.81, 164.81), (87.31, 110.0, 130.81)],
        "arp": True,
        "lowpass": 3200,
    },
    # Fa majeur doux, nappes lentes
    "calm": {
        "bar": 4.0,
        "chords": [(87.31, 130.81, 164.81), (73.42, 110.0, 174.61), (58.27, 87.31, 146.83), (65.41, 98.0, 164.81)],
        "lowpass": 2000,
    },
}


def _music_expr(mood: str) -> Tuple[str, int]:
    p = MUSIC_PRESETS.get(mood, MUSIC_PRESETS["calm"])
    bar = float(p["bar"])
    chords = p["chords"]
    n = len(chords)
    k = f"floor(mod(t,{bar * n:.4f})/{bar:.4f})"
    env = f"pow(sin(PI*mod(t,{bar:.4f})/{bar:.4f}),0.5)"
    amps = (0.40, 0.27, 0.18)
    parts = []
    for j in range(3):
        f = "+".join(f"{c[j]}*eq({k},{i})" for i, c in enumerate(chords))
        parts.append(f"{amps[j]}*sin(2*PI*({f})*t)")
    expr = f"({'+'.join(parts)})*{env}"
    if p.get("arp"):
        step = bar / 8.0
        idx = f"mod(floor(t/{step:.4f}),3)"
        tones = []
        for j in range(3):
            f = "+".join(f"{c[j] * 4}*eq({k},{i})" for i, c in enumerate(chords))
            tones.append(f"({f})*eq({idx},{j})")
        ph = f"mod(t,{step:.4f})"
        expr += f"+0.16*sin(2*PI*({'+'.join(tones)})*t)*exp(-9*{ph})*(1-exp(-250*{ph}))"
    if p.get("extra"):
        expr += "+" + p["extra"]
    return expr, int(p.get("lowpass", 1800))


# ---------------------------------------------------------------------------
# Bibliothèque de bruitages synthétisés (méthode : chaque son est un événement ancré)
# (source lavfi, filtres) — tous normalisés ~0.9 crête, le volume vient du plan (dB)
# ---------------------------------------------------------------------------
def _ping(f: float, k: float, a: float = 0.4, dec: float = 30.0) -> str:
    return f"gte(t,{k})*{a}*sin(2*PI*{f}*(t-{k}))*exp(-{dec}*(t-{k}))"


SFX_LIBRARY: Dict[str, Tuple[str, str]] = {
    "whoosh": ("anoisesrc=d=0.75:c=pink:r=44100:a=0.9", "highpass=f=350,lowpass=f=3200,afade=t=in:d=0.4:curve=exp,afade=t=out:st=0.4:d=0.35"),
    "hush": ("anoisesrc=d=0.9:c=white:r=44100:a=0.5", "highpass=f=2800,afade=t=in:d=0.3,afade=t=out:st=0.4:d=0.5"),
    "impact": ("aevalsrc='0.9*sin(2*PI*(48+110*exp(-14*t))*t)*exp(-4.5*t)':d=1.4:s=44100", "lowpass=f=900"),
    "drop": ("aevalsrc='0.95*sin(2*PI*(70*exp(-1.2*t)+28)*t)*exp(-1.8*t)':d=2.2:s=44100", "lowpass=f=600"),
    "coins": ("aevalsrc='" + "+".join([_ping(2960, 0), _ping(3520, 0.06), _ping(4180, 0.13), _ping(3300, 0.21)]) + "':d=0.6:s=44100", "highpass=f=1500"),
    "ding": ("aevalsrc='0.6*sin(2*PI*1568*t)*exp(-5*t)+0.25*sin(2*PI*3136*t)*exp(-8*t)':d=1.1:s=44100", "anull"),
    "knock": ("aevalsrc='0.9*sin(2*PI*120*t)*exp(-45*t)+" + _ping(115, 0.2, 0.8, 45) + "':d=0.55:s=44100", "lowpass=f=700"),
    "creak": ("aevalsrc='0.5*sin(2*PI*(180+70*sin(2*PI*9*t))*t)*sin(PI*t)+0.25*sin(2*PI*(360+140*sin(2*PI*9*t))*t)*sin(PI*t)':d=1.0:s=44100", "bandpass=f=500:w=600"),
    "pop": ("aevalsrc='0.8*sin(2*PI*(520+1100*exp(-35*t))*t)*exp(-22*t)':d=0.3:s=44100", "anull"),
    "chime": ("aevalsrc='" + "+".join([_ping(1046.5, 0, 0.35, 3.5), _ping(1318.5, 0.12, 0.3, 3.5), _ping(1568, 0.24, 0.3, 3.5)]) + "':d=1.6:s=44100", "anull"),
    "heartbeat": ("aevalsrc='0.9*sin(2*PI*52*t)*exp(-16*t)+" + _ping(48, 0.3, 0.7, 16) + "':d=0.9:s=44100", "lowpass=f=300"),
}


# Recherche Openverse (catégorie « sound_effect ») pour chaque type de bruitage du plan
OPENVERSE_SFX_QUERIES: Dict[str, str] = {
    "whoosh": "whoosh", "hush": "whisper breath", "impact": "cinematic impact", "drop": "sub drop",
    "coins": "coins", "ding": "ding bell", "knock": "door knock", "creak": "door creak",
    "pop": "pop", "chime": "chime", "heartbeat": "heartbeat",
}

OPENVERSE_MUSIC_QUERIES: Dict[str, str] = {
    "dark": "dark ambient cinematic", "tension": "suspense cinematic",
    "upbeat": "upbeat electronic", "calm": "calm ambient piano",
}


class SoundDesigner:
    """
    Générateur et mixeur audio local (100% FFmpeg, 0 clé API) appliquant la méthode ClipRoll :
    - Musique d'ambiance par ambiance (sombre / tension / dynamique / calme), à -16..-18 dB, qui
      s'efface sous la voix (sidechain) et se COUPE juste avant le twist (silence franc).
    - Bruitages ancrés sur des événements du plan (hook, coupes espacées, mots, twist, CTA), <= 20.
    - Version « sans musique » (voix + bruitages) produite en même temps.
    """

    @classmethod
    def _fallback_plan(cls, voice_wav: str, spoken_script: str, title: str, shots: Optional[List[Dict[str, Any]]]) -> Dict[str, Any]:
        dur = get_wav_duration(voice_wav)
        toks = (spoken_script or "").split()
        step = max(0.12, (dur - 0.3) / max(1, len(toks)))
        words = [{"word": w, "start": round(i * step, 2), "end": round((i + 1) * step, 2)} for i, w in enumerate(toks)]
        return pm.build_plan({"title": title, "full_spoken_script": spoken_script}, words, dur, shots)

    @classmethod
    def _try_elevenlabs_music(cls, mood: str, dur: float) -> Optional[str]:
        """Génère (ou lit en cache 24h) une musique instrumentale IA via ElevenLabs Music API si activée.
        Retourne None silencieusement si la clé est absente, désactivée ou refusée (ex. compte gratuit)."""
        try:
            cfg = (load_settings().get("elevenlabs") or {})
            if not cfg.get("music_enabled", False):
                return None
            api_key = (cfg.get("api_key") or os.getenv("ELEVENLABS_API_KEY") or "").strip()
            if not api_key:
                return None
            dur_ms = max(10000, min(120000, int((dur + 2.0) * 1000)))
            cache_key = f"{mood}_{dur_ms // 5000}"
            cached = media_cache.get_file("el_bgm", cache_key, ext=".mp3")
            if cached:
                return str(cached)
            prompt = ELEVENLABS_MUSIC_PROMPTS.get(mood, ELEVENLABS_MUSIC_PROMPTS["calm"])
            payload = json.dumps({"prompt": prompt, "music_length_ms": dur_ms}).encode("utf-8")
            req = urllib.request.Request(
                "https://api.elevenlabs.io/v1/music",
                data=payload,
                headers={"xi-api-key": api_key, "Content-Type": "application/json", "Accept": "audio/mpeg"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=35) as resp:
                audio_bytes = resp.read()
            if len(audio_bytes) > 2000:
                saved = media_cache.put_file("el_bgm", cache_key, audio_bytes, ext=".mp3")
                return str(saved)
        except Exception as e:
            logger.info(f"ElevenLabs Music indisponible ({e}) — bascule sur le synthétiseur local FFmpeg.")
        return None

    @classmethod
    def _build_cmd(
        cls,
        voice_wav: str,
        output_wav: str,
        plan: Dict[str, Any],
        dur: float,
        enable_music: bool,
        enable_sfx: bool,
        custom_music_path: Optional[str] = None,
        sfx_files: Optional[Dict[str, str]] = None,
    ) -> List[str]:
        mood = plan.get("mood") or "calm"
        dark = pm.is_dark_mood(mood)
        twist_t = plan.get("twist_t")
        music_cfg = plan.get("music") or {}
        fade_out = max(0.5, dur - 1.8)

        inputs: List[str] = ["-i", voice_wav]
        parts: List[str] = []
        idx = 1
        n_sc = (1 if enable_music else 0) + (1 if (enable_music and dark) else 0)

        voice_chain = (
            "[0:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,"
            "highpass=f=80,equalizer=f=3200:t=q:w=1.0:g=2.5,"
            "acompressor=threshold=-20dB:ratio=2.5:attack=12:release=140:makeup=1.4"
        )
        if n_sc:
            outs = "[vmix]" + "".join(f"[vsc{i}]" for i in range(n_sc))
            parts.append(f"{voice_chain},asplit={n_sc + 1}{outs}")
        else:
            parts.append(f"{voice_chain}[vmix]")
        mix = ["[vmix]"]
        sc_i = 0

        if enable_music:
            cut = ""
            cut_len = float(music_cfg.get("cut_before_twist_s") or 0.0)
            if twist_t is not None and cut_len > 0:
                a, b = max(0.0, float(twist_t) - cut_len), float(twist_t) + 0.15
                cut = f",volume=enable='between(t,{a:.2f},{b:.2f})':volume=0"
            if custom_music_path and os.path.exists(custom_music_path):
                inputs += ["-stream_loop", "-1", "-t", f"{dur + 0.15:.2f}", "-i", custom_music_path]
                parts.append(
                    f"[{idx}:a]aformat=sample_rates=44100:channel_layouts=stereo,"
                    f"afade=t=in:st=0:d=1.0,afade=t=out:st={fade_out:.2f}:d=1.6,"
                    f"volume={float(music_cfg.get('db', -17.0)):.1f}dB{cut}[mus_raw]"
                )
            else:
                expr, lp = _music_expr(mood)
                inputs += ["-f", "lavfi", "-t", f"{dur + 0.15:.2f}", "-i", f"aevalsrc='{expr}':s=44100"]
                parts.append(
                    f"[{idx}:a]aformat=sample_rates=44100:channel_layouts=stereo,lowpass=f={lp},"
                    "aecho=0.8:0.8:70|140:0.25|0.15,"
                    f"afade=t=in:st=0:d=1.2,afade=t=out:st={fade_out:.2f}:d=1.6,"
                    f"volume={float(music_cfg.get('db', -17.0)):.1f}dB{cut}[mus_raw]"
                )
            parts.append(f"[mus_raw][vsc{sc_i}]sidechaincompress=threshold=0.05:ratio=3:attack=25:release=420[mus]")
            sc_i += 1
            mix.append("[mus]")
            idx += 1

            if dark:
                # Nappe d'air / vent / salle, très basse et ducked
                inputs += ["-f", "lavfi", "-t", f"{dur:.2f}", "-i", "anoisesrc=c=pink:r=44100:a=0.5"]
                parts.append(
                    f"[{idx}:a]aformat=sample_rates=44100:channel_layouts=stereo,bandpass=f=420:width_type=h:w=500,"
                    f"afade=t=in:st=0:d=1.5,afade=t=out:st={fade_out:.2f}:d=1.6,volume=-27dB[amb_raw]"
                )
                parts.append(f"[amb_raw][vsc{sc_i}]sidechaincompress=threshold=0.04:ratio=3:attack=30:release=500[amb]")
                sc_i += 1
                mix.append("[amb]")
                idx += 1

        if enable_sfx:
            labels = []
            for e_i, ev in enumerate(plan.get("sfx") or []):
                kind = str(ev.get("kind"))
                src = SFX_LIBRARY.get(kind)
                sample = (sfx_files or {}).get(kind)
                if not src and not sample:
                    continue
                at = float(ev.get("at", 0.0))
                if at >= dur - 0.15:
                    continue
                ms = int(round(at * 1000))
                if sample and os.path.exists(sample):
                    # vrai bruitage (Apple Loops / Openverse) : 2,5 s max, fin en fondu
                    inputs += ["-i", sample]
                    head = "atrim=0:2.5,asetpts=PTS-STARTPTS,afade=t=out:st=2.0:d=0.5"
                else:
                    inputs += ["-f", "lavfi", "-i", src[0]]
                    head = src[1]
                parts.append(
                    f"[{idx}:a]{head},aformat=sample_rates=44100:channel_layouts=stereo,"
                    f"volume={float(ev.get('db', -14.0)):.1f}dB,adelay=delays={ms}:all=1[s{e_i}]"
                )
                labels.append(f"[s{e_i}]")
                idx += 1
            if len(labels) == 1:
                mix.append(labels[0])
            elif labels:
                parts.append(f"{''.join(labels)}amix=inputs={len(labels)}:duration=longest:normalize=0[sfxbus]")
                mix.append("[sfxbus]")

        if len(mix) == 1:
            parts.append("[vmix]alimiter=limit=0.95:level=0[outa]")
        else:
            parts.append(f"{''.join(mix)}amix=inputs={len(mix)}:duration=first:dropout_transition=2:normalize=0,alimiter=limit=0.95:level=0[outa]")

        return [
            FFMPEG_PATH, "-y", *inputs,
            "-filter_complex", ";".join(parts),
            "-map", "[outa]", "-c:a", "pcm_s16le", "-ar", "44100", "-t", f"{dur:.2f}",
            output_wav,
        ]

    @staticmethod
    def tighten_voice(voice_wav: str, tempo: float = 1.0, trim_silence: bool = True) -> bool:
        """
        Narration dense (réf. Stickman : ~3,7 mots/s, presque sans pause) : raccourcit les silences de plus de
        0,18 s (on en garde 0,12 s pour ne jamais couper un mot) puis accélère la voix sans changer sa hauteur.
        Remplace le WAV sur place ; renvoie False (voix intacte) si FFmpeg échoue.
        """
        tempo = max(0.8, min(1.4, float(tempo or 1.0)))
        filters = []
        if trim_silence:
            filters.append("silenceremove=start_periods=1:start_threshold=-45dB:stop_periods=-1:"
                           "stop_duration=0.18:stop_threshold=-42dB:stop_silence=0.12")
        if abs(tempo - 1.0) > 0.01:
            filters.append(f"atempo={tempo:.3f}")
        if not filters or not os.path.exists(voice_wav):
            return False
        tmp = voice_wav + ".tight.wav"
        try:
            r = subprocess.run([FFMPEG_PATH, "-y", "-i", voice_wav, "-af", ",".join(filters), tmp],
                               capture_output=True, text=True, timeout=180)
            if r.returncode != 0 or not os.path.exists(tmp) or get_wav_duration(tmp) < 0.5:
                logger.warning(f"tighten_voice ignoré : {r.stderr[-300:] if r.stderr else 'sortie vide'}")
                return False
            os.replace(tmp, voice_wav)
            return True
        finally:
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass

    @classmethod
    def _run(cls, cmd: List[str], output_wav: str) -> bool:
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=240)
            if res.returncode == 0 and os.path.exists(output_wav) and os.path.getsize(output_wav) > 1000:
                return True
            logger.warning(f"SoundDesigner mix failed: {res.stderr[-400:]}")
        except Exception as e:
            logger.warning(f"SoundDesigner error: {e}")
        return False

    @classmethod
    def mix_ambient_and_sfx(
        cls,
        voice_wav: str,
        output_wav: str,
        spoken_script: str = "",
        title: str = "",
        shots: Optional[List[Dict[str, Any]]] = None,
        enable_music: bool = True,
        enable_sfx: bool = True,
        plan: Optional[Dict[str, Any]] = None,
        output_no_music_wav: Optional[str] = None,
    ) -> str:
        """
        Mixe voix + musique + bruitages selon le plan de production. Renvoie le WAV mixé
        (ou la voix seule si le mix échoue). Si `output_no_music_wav` est fourni, écrit aussi
        la version sans musique (voix + bruitages).
        """
        if not enable_music and not enable_sfx:
            return voice_wav
        if not os.path.exists(voice_wav):
            return voice_wav
        dur = get_wav_duration(voice_wav)
        if not plan:
            plan = cls._fallback_plan(voice_wav, spoken_script, title, shots)

        credits: List[Dict[str, Any]] = []
        seed = f"{title}|{dur:.1f}"
        mood = plan.get("mood") or "calm"
        custom_music = cls._resolve_music(mood, dur, seed, credits) if enable_music else None
        sfx_files = cls._resolve_sfx(plan, seed, credits) if enable_sfx else {}
        ok = cls._run(cls._build_cmd(voice_wav, output_wav, plan, dur, enable_music, enable_sfx,
                                     custom_music_path=custom_music, sfx_files=sfx_files), output_wav)
        if not ok and (custom_music or sfx_files):
            # Repli garanti vers le synthétiseur FFmpeg si un fichier externe pose problème
            credits = []
            ok = cls._run(cls._build_cmd(voice_wav, output_wav, plan, dur, enable_music, enable_sfx, custom_music_path=None), output_wav)
            sfx_files = {}
        if output_no_music_wav and enable_music:
            cls._run(cls._build_cmd(voice_wav, output_no_music_wav, plan, dur, False, True, sfx_files=sfx_files), output_no_music_wav)
        if ok:
            used_kinds = {str(e.get("kind")) for e in (plan.get("sfx") or [])} if enable_sfx else set()
            plan["media_credits"] = [c for c in credits if c.get("role") != "sfx" or c.get("sfx_kind") in used_kinds]
        return output_wav if ok else voice_wav

    @classmethod
    def _resolve_music(cls, mood: str, dur: float, seed: str, credits: List[Dict[str, Any]]) -> Optional[str]:
        """Musique : ElevenLabs Music (si activée) > Apple Loops du Mac > Openverse > None (synthé FFmpeg)."""
        path = cls._try_elevenlabs_music(mood, dur)
        if path:
            credits.append({"source": "elevenlabs", "kind": "audio", "role": "music", "attribution_required": False,
                            "text": "Musique générée par ElevenLabs Music"})
            return path
        try:
            path = apple_loops.pick_music(mood, seed)
        except Exception as e:
            logger.info(f"Apple Loops indisponibles ({e}).")
            path = None
        if path:
            credits.append(dict(apple_loops.credit_for(path), role="music"))
            return path
        try:
            got = openverse.fetch_audio(OPENVERSE_MUSIC_QUERIES.get(mood, OPENVERSE_MUSIC_QUERIES["calm"]),
                                        "music", min_seconds=20, max_seconds=600, seed=seed)
        except Exception as e:
            logger.info(f"Musique Openverse indisponible ({e}).")
            got = None
        if got:
            credits.append(dict(got["credit"], role="music"))
            return got["path"]
        return None

    @classmethod
    def _resolve_sfx(cls, plan: Dict[str, Any], seed: str, credits: List[Dict[str, Any]]) -> Dict[str, str]:
        """Vrai bruitage par type du plan : Apple Loops > Openverse ; absent = synthé FFmpeg."""
        out: Dict[str, str] = {}
        kinds = []
        for ev in plan.get("sfx") or []:
            k = str(ev.get("kind"))
            if k and k not in kinds:
                kinds.append(k)
        for k in kinds:
            path = None
            try:
                path = apple_loops.pick_sfx(k, seed)
            except Exception:
                path = None
            if path:
                out[k] = path
                credits.append(dict(apple_loops.credit_for(path), role="sfx", sfx_kind=k))
                continue
            q = OPENVERSE_SFX_QUERIES.get(k)
            if not q:
                continue
            try:
                got = openverse.fetch_audio(q, "sound_effect", max_seconds=4.0, seed=f"{seed}|{k}")
            except Exception:
                got = None
            if got:
                out[k] = got["path"]
                credits.append(dict(got["credit"], role="sfx", sfx_kind=k))
        return out
