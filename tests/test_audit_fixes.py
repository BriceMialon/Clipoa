"""Petits correctifs de l'audit du 08/12/2026."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.scraper import CompetitorScraper  # noqa: E402


class YtDlpErrorTests(unittest.TestCase):
    def test_python_warning_no_longer_hides_real_error(self):
        err = ("/x/venv/lib/python3.9/site-packages/urllib3/__init__.py:35: NotOpenSSLWarning: urllib3 v2 only "
               "supports OpenSSL 1.1.1+, currently the 'ssl' module is compiled with 'LibreSSL 2.8.3'.\n"
               "  warnings.warn(\n"
               "WARNING: [youtube] something\n"
               "ERROR: [youtube] abc: Video unavailable\n")
        self.assertEqual(CompetitorScraper._clean_stderr(err), "ERROR: [youtube] abc: Video unavailable")

    def test_plain_message_kept(self):
        self.assertEqual(CompetitorScraper._clean_stderr("boom\n"), "boom")
        self.assertEqual(CompetitorScraper._clean_stderr(None), "")



class AvatarExpiryTests(unittest.TestCase):
    def test_signed_tiktok_avatar_expiry(self):
        from core.workspace import _avatar_expired
        self.assertTrue(_avatar_expired("https://p16.tiktokcdn-eu.com/a.jpeg?dr=1&x-expires=1796000000&x-signature=z", now=1796500000))
        self.assertFalse(_avatar_expired("https://p16.tiktokcdn-eu.com/a.jpeg?x-expires=1796000000", now=1795000000))
        self.assertFalse(_avatar_expired("https://yt3.ggpht.com/abc=s88"))
        self.assertFalse(_avatar_expired(""))


class ClaudeNoSilentFallbackTests(unittest.TestCase):
    """Sans Claude, plus de faux script « Le secret derrière… » fabriqué en silence."""

    def _run(self, env):
        import os
        from unittest.mock import patch
        from core import claude_bridge as cb
        with patch.object(cb, "CLAUDE_CLI_PATH", "/nonexistent/claude"), \
             patch.object(cb.ClaudeBridge, "_api_mode", classmethod(lambda c: False)), \
             patch("core.anthropic_api.has_api_key", return_value=False), \
             patch.dict(os.environ, env, clear=False):
            return cb.ClaudeBridge.query("Sujet : les chats", system_prompt="Tu es le scénariste")

    def test_raises_clear_error(self):
        from core.claude_bridge import ClaudeUnavailableError
        import os
        env = {k: v for k, v in os.environ.items() if k != "CLIPOA_DEMO_FALLBACK"}
        from unittest.mock import patch
        with patch.dict(os.environ, env, clear=True):
            with self.assertRaisesRegex(ClaudeUnavailableError, "Connecte ton compte Claude"):
                self._run({})

    def test_demo_fallback_only_on_request(self):
        self.assertIn("full_spoken_script", self._run({"CLIPOA_DEMO_FALLBACK": "1"}))


if __name__ == "__main__":
    unittest.main()
