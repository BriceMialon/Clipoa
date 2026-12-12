"""Reels longs : dépôt temporaire sur le relais (R2) puis lien public donné à Meta (video_url),
car l'envoi direct rupload abandonne après ~35 s de traitement (ProcessingFailedError)."""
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


class TestInstagramRelayMedia(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        td = Path(self.tmp.name)
        self.video = td / "final_short.mp4"
        self.video.write_bytes(b"\x00" * 1024)
        self.patches = [
            patch("core.social_publisher.ACCOUNTS_FILE", td / "social_accounts.json"),
            patch("core.social_publisher.OAUTH_APPS_FILE", td / "oauth_apps.json"),
            patch("core.social_publisher.QUEUE_FILE", td / "publish_queue.json"),
            patch("core.social_publisher.time.sleep", lambda s: None),
        ]
        for p in self.patches:
            p.start()
        P.save_relay_config("https://relay.example.workers.dev", enabled=True)
        self.cfg = {"ig_user_id": "1784", "access_token": "TOK"}

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def test_uses_relay_url_then_deletes(self):
        with patch.dict("os.environ", {"CLIPOA_MEDIA_TOKEN": "mt"}), \
             patch.object(P, "_probe_relay_providers", return_value={"media": True}), \
             patch("core.social_publisher.requests.post") as post, \
             patch("core.social_publisher.requests.get") as get, \
             patch("core.social_publisher.requests.delete") as delete:
            post.side_effect = [
                _resp(200, {"ok": True, "key": "k" * 28 + ".mp4", "url": "https://relay.example.workers.dev/media/" + "k" * 28 + ".mp4"}),
                _resp(200, {"id": "C1"}),
                _resp(200, {"id": "M1"}),
            ]
            get.side_effect = [_resp(200, {"status_code": "FINISHED"}), _resp(200, {"permalink": "https://instagram.com/p/x"})]
            res = P._publish_instagram(self.cfg, str(self.video), "", "légende")
        self.assertTrue(res["ok"], res)
        self.assertEqual(post.call_args_list[0].args[0], "https://relay.example.workers.dev/media/upload")
        self.assertEqual(post.call_args_list[0].kwargs["headers"]["X-Clipoa-Media-Token"], "mt")
        container = post.call_args_list[1].kwargs["data"]
        self.assertTrue(container["video_url"].startswith("https://relay.example.workers.dev/media/"))
        self.assertNotIn("upload_type", container)
        delete.assert_called_once()
        self.assertTrue(delete.call_args.args[0].endswith("/media/" + "k" * 28 + ".mp4"))

    def test_falls_back_to_rupload_without_media_relay(self):
        with patch.dict("os.environ", {"CLIPOA_MEDIA_TOKEN": "mt"}), \
             patch.object(P, "_probe_relay_providers", return_value={}), \
             patch("core.social_publisher.requests.post") as post, \
             patch("core.social_publisher.requests.get") as get, \
             patch("core.social_publisher.requests.delete") as delete:
            post.side_effect = [
                _resp(200, {"id": "C1", "uri": "https://rupload.facebook.com/ig-api-upload/v21.0/C1"}),
                _resp(200, {"success": True}),
                _resp(200, {"id": "M1"}),
            ]
            get.side_effect = [_resp(200, {"status_code": "FINISHED"}), _resp(200, {"permalink": ""})]
            res = P._publish_instagram(self.cfg, str(self.video), "", "légende")
        self.assertTrue(res["ok"], res)
        self.assertEqual(post.call_args_list[0].kwargs["data"]["upload_type"], "resumable")
        delete.assert_not_called()

    def test_no_relay_upload_without_credentials(self):
        with patch.dict("os.environ", {}, clear=False), \
             patch.object(P, "_probe_relay_providers", return_value={"media": True}), \
             patch("core.social_publisher._license_param", return_value={}):
            import os
            os.environ.pop("CLIPOA_MEDIA_TOKEN", None)
            self.assertIsNone(P._relay_media_upload(str(self.video)))

    def test_long_reel_timeout_gives_clear_message(self):
        with patch.object(P, "_probe_relay_providers", return_value={}), \
             patch("core.social_publisher.requests.post") as post:
            fail = _resp(400, {})
            fail.text = '{"debug_info":{"retriable":false,"type":"ProcessingFailedError"}}'
            post.side_effect = [_resp(200, {"id": "C1", "uri": "https://rupload.facebook.com/x/C1"}), fail]
            res = P._publish_instagram(self.cfg, str(self.video), "", "légende")
        self.assertFalse(res["ok"])
        self.assertIn("moins de 30 s", res["message"])


if __name__ == "__main__":
    unittest.main()
