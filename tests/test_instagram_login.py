"""Connexion Instagram directe (« Instagram API with Instagram Login ») : le client se connecte
avec son compte Instagram Pro, sans Page Facebook (12/12/2026)."""
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.social_publisher import FreeSocialPublisher as P


def _resp(status, payload):
    r = MagicMock()
    r.status_code = status
    r.json.return_value = payload
    r.text = str(payload)
    return r


class TestInstagramLogin(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        td = Path(self.tmp.name)
        self.patches = [
            patch("core.social_publisher.ACCOUNTS_FILE", td / "social_accounts.json"),
            patch("core.social_publisher.OAUTH_APPS_FILE", td / "oauth_apps.json"),
            patch("core.social_publisher.QUEUE_FILE", td / "publish_queue.json"),
            # pas d'appel réseau au relais pendant les tests
            patch.object(P, "_probe_relay_providers", return_value={}),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def test_instagram_uses_facebook_login_until_ig_app_configured(self):
        self.assertEqual(P.resolve_provider_and_target("instagram"), ("meta", "instagram"))
        P.save_oauth_app("ig", "123", "sec")
        self.assertEqual(P.resolve_provider_and_target("instagram"), ("ig", "instagram"))
        self.assertEqual(P.resolve_provider_and_target("facebook"), ("meta", "facebook"))

    def test_authorize_url(self):
        P.save_oauth_app("ig", "123", "sec")
        url = P.build_oauth_authorize_url("instagram", "http://localhost:8080")
        u = urlparse(url)
        self.assertEqual(u.netloc + u.path, "www.instagram.com/oauth/authorize")
        q = parse_qs(u.query)
        self.assertEqual(q["client_id"], ["123"])
        self.assertEqual(q["redirect_uri"], ["http://localhost:8080/oauth/ig/callback"])
        self.assertEqual(q["scope"], ["instagram_business_basic,instagram_business_content_publish"])

    def test_callback_saves_account(self):
        P.save_oauth_app("ig", "123", "sec")
        short = _resp(200, {"data": [{"access_token": "short", "user_id": "app-scoped"}]})
        long_ = _resp(200, {"access_token": "long", "expires_in": 5184000})
        me = _resp(200, {"user_id": "17841400000000000", "username": "docshark"})
        with patch("core.social_publisher.requests.post", return_value=short) as post, \
                patch("core.social_publisher.requests.get", side_effect=[long_, me]):
            res = P.handle_oauth_callback("ig", "CODE#_", "http://localhost:8080", target="instagram")
        self.assertEqual(res["connected_platforms"], ["instagram"])
        self.assertEqual(post.call_args.kwargs["data"]["code"], "CODE")
        acc = P.load_accounts()["instagram"]
        self.assertEqual(acc["access_token"], "long")
        self.assertEqual(acc["ig_user_id"], "17841400000000000")
        self.assertEqual(acc["auth_api"], "instagram_login")
        self.assertGreater(int(acc["expires_at"]), time.time() + 50 * 86400)

    def test_relay_done_saves_account(self):
        res = P.handle_relay_done("ig", {
            "access_token": "tok", "expires_in": "5184000", "ig_user_id": "1784", "username": "docshark",
        })
        self.assertEqual(res["connected_platforms"], ["instagram"])
        acc = P.load_accounts()["instagram"]
        self.assertEqual(acc["username"], "@docshark")
        self.assertTrue(acc["via_relay"])

    def test_publish_uses_instagram_graph_host(self):
        cfg = {"access_token": "tok", "ig_user_id": "1784", "auth_api": "instagram_login",
               "expires_at": int(time.time()) + 30 * 86400}
        created = _resp(200, {"id": "C1"})
        published = _resp(200, {"id": "M1"})
        status = _resp(200, {"status_code": "FINISHED"})
        perma = _resp(200, {"permalink": "https://instagram.com/reel/x"})
        with patch("core.social_publisher.requests.post", side_effect=[created, published]) as post, \
                patch("core.social_publisher.requests.get", side_effect=[status, perma]), \
                patch("core.social_publisher.time.sleep"):
            out = P._publish_instagram(cfg, public_video_url="https://example.com/v.mp4", caption="hi")
        self.assertTrue(out["ok"], out)
        self.assertTrue(post.call_args_list[0].args[0].startswith("https://graph.instagram.com/"))

    def test_expiring_token_is_refreshed(self):
        cfg = {"access_token": "old", "ig_user_id": "1784", "auth_api": "instagram_login",
               "expires_at": int(time.time()) + 2 * 86400}
        with patch("core.social_publisher.requests.get",
                   return_value=_resp(200, {"access_token": "new", "expires_in": 5184000})):
            out = P._refresh_ig_login_token(cfg)
        self.assertEqual(out["access_token"], "new")
        # un compte connecté par Facebook Login n'est jamais touché
        fb_cfg = {"access_token": "x", "expires_at": 1}
        self.assertIs(P._refresh_ig_login_token(fb_cfg), fb_cfg)


if __name__ == "__main__":
    unittest.main()
