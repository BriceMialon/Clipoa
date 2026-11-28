import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core import media_cache
from core.sound_designer import SoundDesigner
from core.voice_engine import VoiceEngine


class TestMoneyPrinterTurboUpgrades(unittest.TestCase):
    def test_clean_narration_strips_markdown_and_stage_directions(self):
        raw = "# Titre du Short\n[musique tendue] **Incroyable** : découvre [ClipRoll](https://cliproll.app) en C# !\n[plan serré] C'est fini."
        cleaned = VoiceEngine.clean_narration_text(raw)
        self.assertNotIn("*", cleaned)
        self.assertNotIn("[musique", cleaned)
        self.assertNotIn("https://", cleaned)
        self.assertIn("Titre du Short", cleaned)
        self.assertIn("ClipRoll", cleaned)
        self.assertIn("C#", cleaned)

    def test_media_cache_atomic_json_and_url_sanitize(self):
        self.assertEqual(
            media_cache.sanitize_public_url("https://cdn.example.com/video.mp4?token=secret123"),
            "https://cdn.example.com/video.mp4",
        )
        self.assertIsNone(media_cache.sanitize_public_url("https://user:pass@example.com/a.mp4"))
        with tempfile.TemporaryDirectory() as td:
            with patch.object(media_cache, "CACHE_DIR", Path(td)):
                media_cache.set_json("pexels", "paris sunset", [{"id": 1}])
                got = media_cache.get_json("pexels", "paris sunset", ttl_seconds=60)
                self.assertEqual(got, [{"id": 1}])
                expired = media_cache.get_json("pexels", "paris sunset", ttl_seconds=-1)
                self.assertIsNone(expired)

    def test_sound_designer_supports_custom_music_path_and_safety_margin(self):
        with tempfile.NamedTemporaryFile(suffix=".mp3") as tf:
            cmd = SoundDesigner._build_cmd(
                voice_wav="/tmp/v.wav",
                output_wav="/tmp/out.wav",
                plan={"mood": "upbeat", "music": {"db": -16.0}, "sfx": []},
                dur=20.0,
                enable_music=True,
                enable_sfx=False,
                custom_music_path=tf.name,
            )
            self.assertIn(tf.name, cmd)
            self.assertIn("20.15", cmd)


if __name__ == "__main__":
    unittest.main()
