"""« Créer ma voix française » : voix conçue sur le compte de l'utilisateur (acceptée par l'API en offre gratuite)."""
import unittest
from unittest import mock

from core import voice_design as vd


class R:
    def __init__(self, code, data):
        self.status_code, self._d, self.text = code, data, str(data)

    def json(self):
        return self._d


class TestVoiceDesign(unittest.TestCase):
    def test_design_returns_three_playable_previews(self):
        data = {"previews": [{"generated_voice_id": f"g{i}", "audio_base_64": "QUJD", "media_type": "audio/mpeg", "duration_secs": 9}
                             for i in range(3)]}
        with mock.patch.object(vd.requests, "post", return_value=R(200, data)) as post:
            out = vd.design("k", "narratrice")
        self.assertEqual([p["generated_voice_id"] for p in out], ["g0", "g1", "g2"])
        self.assertTrue(out[0]["audio"].startswith("data:audio/mpeg;base64,"))
        self.assertIn("Narratrice", post.call_args.kwargs["json"]["voice_description"])

    def test_errors_are_readable(self):
        with mock.patch.object(vd.requests, "post", return_value=R(401, {"detail": {"message": "invalid key"}})):
            with self.assertRaisesRegex(vd.VoiceDesignError, "invalid key"):
                vd.design("k")
        with self.assertRaises(vd.VoiceDesignError):
            vd.design("")

    def test_save_validates_for_narration(self):
        with mock.patch.object(vd.requests, "post", return_value=R(200, {"voice_id": "abc123"})), \
                mock.patch.object(vd, "add_to_roster") as add:
            res = vd.save("k", "g1")
        self.assertEqual(res["voice_id"], "abc123")
        add.assert_called_once_with("abc123", "ClipRoll Narrateur FR", vd.PRESETS["narrateur"]["roles"])

    def test_generated_voice_is_allowed_on_free_tier(self):
        from core import voice_casting
        self.assertTrue(voice_casting.usable_on_free_tier({"voice_id": "abc123", "category": "generated", "is_owner": True}))


if __name__ == "__main__":
    unittest.main()
