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


class ClaudeCliErrorNotStreamedTests(unittest.TestCase):
    """« Not logged in · Please run /login » ne doit jamais devenir le texte du script."""

    def _fake_cli(self, tmp, rc, msg="Not logged in · Please run /login"):
        import json
        import os
        import stat
        ev = {"type": "result", "subtype": "success", "is_error": True,
              "result": msg}
        path = os.path.join(tmp, "claude")
        with open(path, "w") as f:
            f.write("#!/bin/sh\necho '" + json.dumps(ev) + "'\nexit " + str(rc) + "\n")
        os.chmod(path, os.stat(path).st_mode | stat.S_IEXEC)
        return path

    def _patched(self, cli):
        from unittest.mock import patch
        from core import claude_bridge as cb
        return [patch.object(cb, "CLAUDE_CLI_PATH", cli), patch.object(cb, "USE_CLAUDE_CLI", True),
                patch.object(cb.ClaudeBridge, "_api_mode", classmethod(lambda c: False)),
                patch("core.anthropic_api.has_api_key", return_value=False)]

    def test_stream_raises_instead_of_yielding_error(self):
        import tempfile
        from contextlib import ExitStack
        from core import claude_bridge as cb
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as st:
            for p in self._patched(self._fake_cli(tmp, 1)):
                st.enter_context(p)
            with self.assertRaisesRegex(cb.ClaudeUnavailableError, "pas connecté"):
                list(cb.ClaudeBridge.stream_query("Sujet : les chats"))

    def test_query_with_exit_zero_does_not_return_error_text(self):
        import os
        import tempfile
        from contextlib import ExitStack
        from unittest.mock import patch
        from core import claude_bridge as cb
        env = {k: v for k, v in os.environ.items() if k != "CLIPOA_DEMO_FALLBACK"}
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as st:
            for p in self._patched(self._fake_cli(tmp, 0, "API Error: 500 Internal server error")):
                st.enter_context(p)
            st.enter_context(patch.dict(os.environ, env, clear=True))
            with self.assertRaises(cb.ClaudeUnavailableError):
                cb.ClaudeBridge.query("Sujet : les chats")


if __name__ == "__main__":
    unittest.main()
