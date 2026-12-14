"""Publication d'une image Instagram (image_url) : pas de dépôt relais, pas de Reel."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.social_publisher import FreeSocialPublisher as P


def _resp(status, payload):
    r = MagicMock()
    r.status_code = status
    r.json.return_value = payload
    r.text = str(payload)
    return r


class TestInstagramImage(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        td = Path(self.tmp.name)
        self.video = td / "final_short.mp4"
        self.video.write_bytes(b"\x00" * 1024)
        self.patches = [
            patch("core.social_publisher.OAUTH_APPS_FILE", td / "oauth_apps.json"),
            patch("core.social_publisher.time.sleep", lambda s: None),
        ]
        for p in self.patches:
            p.start()
        self.cfg = {"ig_user_id": "1784", "access_token": "TOK"}

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def test_image_post_uses_image_url_and_skips_relay(self):
        with patch.object(P, "_relay_media_upload") as relay, \
             patch("core.social_publisher.requests.post") as post, \
             patch("core.social_publisher.requests.get") as get:
            post.side_effect = [_resp(200, {"id": "C1"}), _resp(200, {"id": "M1"})]
            get.side_effect = [_resp(200, {"status_code": "FINISHED"}), _resp(200, {"permalink": "https://instagram.com/p/x"})]
            res = P._publish_instagram(self.cfg, str(self.video), "", "légende",
                                       public_image_url="https://cliproll.app/media/og.jpg")
        self.assertTrue(res["ok"], res)
        relay.assert_not_called()
        data = post.call_args_list[0].kwargs["data"]
        self.assertEqual(data["image_url"], "https://cliproll.app/media/og.jpg")
        self.assertNotIn("media_type", data)


if __name__ == "__main__":
    unittest.main()
