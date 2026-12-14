"""Instagram sans Page Facebook (« Instagram API with Unified Login ») : le client se connecte avec
son compte Instagram Pro ; Meta ne propose plus « Instagram Login » aux nouvelles apps (12/12/2026)."""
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

    def test_instagram_uses_facebook_login_until_ig_configured(self):
        self.assertEqual(P.resolve_provider_and_target("instagram"), ("meta", "instagram"))
        P.save_oauth_app("meta", "123", "sec")
        P.save_oauth_app("ig", "", "", "cfg42")  # ID et secret repris de l'app Meta
        self.assertEqual(P.load_oauth_apps()["ig"], {"client_id": "123", "client_secret": "sec", "config_id": "cfg42"})
        self.assertEqual(P.resolve_provider_and_target("instagram"), ("ig", "instagram"))
        self.assertEqual(P.resolve_provider_and_target("facebook"), ("meta", "facebook"))

    def test_ig_requires_config_id(self):
        P.save_oauth_app("meta", "123", "sec")
        with self.assertRaises(ValueError):
            P.save_oauth_app("ig", "", "", "")

    def test_authorize_url(self):
        P.save_oauth_app("ig", "123", "sec", "cfg42")
        url = P.build_oauth_authorize_url("instagram", "http://localhost:8080")
        u = urlparse(url)
        self.assertEqual(u.netloc, "www.facebook.com")
        self.assertTrue(u.path.endswith("/dialog/oauth"))
        q = parse_qs(u.query)
        self.assertEqual(q["client_id"], ["123"])
        self.assertEqual(q["config_id"], ["cfg42"])
        self.assertEqual(q["redirect_uri"], ["http://localhost:8080/oauth/ig/callback"])
        self.assertNotIn("scope", q)

    def test_callback_saves_account(self):
        P.save_oauth_app("ig", "123", "sec", "cfg42")
        tok = _resp(200, {"access_token": "suat"})
        accs = _resp(200, {"data": [{"id": "17841400000000000", "username": "docshark"}]})
        with patch("core.social_publisher.requests.get", side_effect=[tok, accs]) as get:
            res = P.handle_oauth_callback("ig", "CODE", "http://localhost:8080", target="instagram")
        self.assertEqual(res["connected_platforms"], ["instagram"])
        self.assertIn("assigned_instagram_accounts", get.call_args_list[1].args[0])
        acc = P.load_accounts()["instagram"]
        self.assertEqual(acc["access_token"], "suat")
        self.assertEqual(acc["ig_user_id"], "17841400000000000")
        self.assertEqual(acc["username"], "@docshark")
        self.assertEqual(acc["auth_api"], "unified_login")

    def test_callback_without_shared_account_explains(self):
        P.save_oauth_app("ig", "123", "sec", "cfg42")
        with patch("core.social_publisher.requests.get", side_effect=[_resp(200, {"access_token": "t"}), _resp(200, {"data": []})]):
            with self.assertRaises(RuntimeError) as ctx:
                P.handle_oauth_callback("ig", "CODE", "http://localhost:8080")
        self.assertIn("Aucun compte Instagram", str(ctx.exception))

    def test_relay_done_saves_account(self):
        res = P.handle_relay_done("ig", {"access_token": "tok", "ig_user_id": "1784", "username": "docshark"})
        self.assertEqual(res["connected_platforms"], ["instagram"])
        acc = P.load_accounts()["instagram"]
        self.assertEqual(acc["username"], "@docshark")
        self.assertTrue(acc["via_relay"])




if __name__ == "__main__":
    unittest.main()
