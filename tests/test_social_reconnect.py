"""Compte YouTube/TikTok dont le jeton de rafraîchissement est refusé : signalé « à reconnecter »
au lieu d'un échec 401 incompréhensible à la publication (audit du 08/12/2026)."""
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.social_publisher import FreeSocialPublisher as P, SocialAuthExpired, _is_dead_refresh


def _resp(status, payload):
    r = MagicMock()
    r.status_code = status
    r.json.return_value = payload
    r.text = str(payload)
    return r


class TestSocialReconnect(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        td = Path(self.tmp.name)
        self.patches = [
            patch("core.social_publisher.ACCOUNTS_FILE", td / "social_accounts.json"),
            patch("core.social_publisher.OAUTH_APPS_FILE", td / "oauth_apps.json"),
            patch("core.social_publisher.QUEUE_FILE", td / "publish_queue.json"),
        ]
        for p in self.patches:
            p.start()
        P.save_account("youtube", {
            "access_token": "old", "refresh_token": "rt", "expires_at": int(time.time()) - 10,
            "client_id": "cid", "client_secret": "sec", "channel_id": "UC_A", "channel_name": "Chaîne A",
        })

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def test_dead_refresh_markers(self):
        self.assertTrue(_is_dead_refresh('{"error": "invalid_grant", "error_description": "Token has been expired or revoked."}'))
        self.assertTrue(_is_dead_refresh("Token has been expired or revoked."))
        self.assertFalse(_is_dead_refresh("HTTP 503"))
        self.assertFalse(_is_dead_refresh(""))

    def test_revoked_youtube_token_flags_account_and_raises_clear_error(self):
        with patch("core.social_publisher.requests.post", return_value=_resp(400, {"error": "invalid_grant"})):
            with self.assertRaises(SocialAuthExpired) as ctx:
                P._ensure_youtube_token(P.get_account_config("youtube"))
        self.assertIn("Reconnecte YouTube", str(ctx.exception))
        st = P.get_public_accounts_status()["youtube"]
        self.assertTrue(st["needs_reconnect"])
        self.assertTrue(st["accounts"][0]["needs_reconnect"])

    def test_network_error_does_not_flag(self):
        with patch("core.social_publisher.requests.post", return_value=_resp(503, {"error": "backendError"})):
            tok = P._ensure_youtube_token(P.get_account_config("youtube"))
        self.assertEqual(tok, "old")
        self.assertFalse(P.get_public_accounts_status()["youtube"]["needs_reconnect"])

    def test_successful_refresh_or_reconnect_clears_flag(self):
        P.save_account("youtube", {"needs_reconnect": True}, account_key="UC_A")
        self.assertTrue(P.get_public_accounts_status()["youtube"]["needs_reconnect"])
        ok = _resp(200, {"access_token": "new", "expires_in": 3600})
        with patch("core.social_publisher.requests.post", return_value=ok):
            self.assertEqual(P._ensure_youtube_token(P.get_account_config("youtube")), "new")
        self.assertFalse(P.get_public_accounts_status()["youtube"]["needs_reconnect"])
        # nouvelle connexion OAuth (nouveau refresh_token) : drapeau effacé aussi
        P.save_account("youtube", {"needs_reconnect": True}, account_key="UC_A")
        P.save_account("youtube", {"access_token": "t2", "refresh_token": "rt2", "channel_id": "UC_A"})
        self.assertFalse(P.get_public_accounts_status()["youtube"]["needs_reconnect"])

    def test_publish_reports_reconnect_message(self):
        with tempfile.NamedTemporaryFile(suffix=".mp4") as f:
            f.write(b"x")
            f.flush()
            post = P.create_post(render_id="r1", video_path=f.name, title="t", caption="c", platforms=["youtube"])
            with patch("core.social_publisher.requests.post") as rp:
                rp.side_effect = [_resp(401, {}), _resp(400, {"error": "invalid_grant"})]
                # jeton encore « valide » localement : 401 à l'envoi puis refus du renouvellement
                P.save_account("youtube", {"expires_at": int(time.time()) + 3600}, account_key="UC_A")
                out = P.execute_post(post["id"])
        self.assertEqual(out["status"], "failed")
        self.assertIn("Reconnecte YouTube", out["results"]["youtube"]["message"])

    def test_startup_check_flags_only_dead_accounts(self):
        with patch("core.social_publisher.requests.post", return_value=_resp(400, {"error": "invalid_grant"})):
            res = P.check_saved_tokens()
        self.assertEqual(res, {"youtube:UC_A": True})


if __name__ == "__main__":
    unittest.main()
