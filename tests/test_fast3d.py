"""Rendu 3D rapide (three.js) : données envoyées au moteur, sécurité du serveur local, choix Blender / three.js."""
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core import fast3d_render as f3
from core.scene_designer import CAMERAS, PROP_KINDS, CHAR_MODELS

SPEC = {
    "_source": "ia", "_style": "roblox", "time_of_day": "day", "weather": "none",
    "palette": {"sky": "#4DA3FF", "ground": "#5DBB63", "accent": "#FFE14D"},
    "characters": [{"id": "hero", "model": "villageois_01"}],
    "locations": [{"id": "rue", "type": "village", "props": []}],
    "shots": [{"i": 0, "location": "rue", "camera": "wide", "focus": "hero", "others": [], "action": "walk", "emotion": "happy", "show": None},
              {"i": 1, "location": "rue", "camera": "face", "focus": "hero", "others": [], "action": "idle", "emotion": "sad",
               "show": {"kind": "text", "text": "NON", "color": "#FF0000"}}],
}
JS = (Path(f3.ENGINE_DIR) / "scene.js").read_text(encoding="utf-8")


class TestJob(unittest.TestCase):
    def test_shots_cover_whole_voice(self):
        job = f3.build_job(SPEC, [{"start": 0.3, "end": 4.0}, {"start": 4.0, "end": 9.5}], [{"start": 1, "end": 1.4}], 10.0, fps=24)
        self.assertEqual(job["shots"][0]["start"], 0.0)       # premier plan dès la première image
        self.assertEqual(job["shots"][-1]["end"], 10.0)       # dernier plan jusqu'à la fin de la voix
        self.assertEqual(job["frames"], 240)
        self.assertEqual(job["shots"][1]["show"]["text"], "NON")
        self.assertEqual(job["words"], [[1.0, 1.4]])

    def test_spoken_text_not_repeated(self):
        said = f3.build_job(SPEC, [{"start": 0, "end": 4}, {"start": 4, "end": 8}], [{"start": 5.0, "end": 5.3, "word": "Non !"}], 8)
        self.assertIsNone(said["shots"][1]["show"])            # déjà dans les sous-titres
        silent = f3.build_job(SPEC, [{"start": 0, "end": 4}, {"start": 4, "end": 8}], [{"start": 1.0, "end": 1.3, "word": "non"}], 8)
        self.assertEqual(silent["shots"][1]["show"]["text"], "NON")

    def test_private_keys_not_sent(self):
        job = f3.build_job(SPEC, [], None, 5)
        self.assertNotIn("_source", job["spec"])
        self.assertNotIn("_style", job["spec"])
        self.assertEqual(len(job["shots"]), 1)

    def test_bad_values_ignored(self):
        job = f3.build_job(SPEC, [{"start": "x"}, {"start": 1, "end": 2}], [{"start": "?"}, "mot"], 0)
        self.assertEqual(job["duration"], 30.0)
        self.assertEqual([s["start"] for s in job["shots"]], [0.0, 1.0])
        self.assertEqual(job["words"], [])


class TestServer(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "job").mkdir()
        (self.tmp / "kit").mkdir()
        self.routes = (("/kit/", self.tmp / "kit"), ("/job/", self.tmp / "job"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_no_escape(self):
        self.assertIsNone(f3.map_path("/kit/../job/x.json", self.routes))
        self.assertIsNone(f3.map_path("/job/../../etc/passwd", self.routes))
        self.assertIsNone(f3.map_path("/storage/settings.json", self.routes))
        self.assertEqual(f3.map_path("/kit/a/b.glb?x=1", self.routes), (self.tmp / "kit" / "a" / "b.glb").resolve())


class TestChoice(unittest.TestCase):
    def test_all_blender_styles(self):
        for st in ("roblox", "paper2d", "explainer2d", "flat_vector"):
            self.assertTrue(f3.wants(st, "hq"), st)
            self.assertTrue(f3.wants(st, "fast"), st)
        for st in ("toon_svg", "geo_map", "cine3d", "custom"):
            self.assertFalse(f3.wants(st, "hq"), st)

    def test_quality_settings(self):
        self.assertEqual((f3.settings_for("hq")["w"], f3.settings_for("hq")["ao"]), (720, True))
        self.assertEqual((f3.settings_for("fast")["w"], f3.settings_for("fast")["ao"]), (540, False))
        self.assertFalse(f3.build_job(SPEC, [], None, 5, style="explainer2d")["ao"])   # aplats : pas d'occlusion
        self.assertEqual(f3.build_job(SPEC, [], None, 5, style="???")["style"], "roblox")

    def test_can_be_disabled(self):
        with mock.patch.dict(os.environ, {"CLIPOA_FAST3D": "0"}):
            self.assertFalse(f3.wants("roblox", "hq"))
            self.assertFalse(f3.is_available())

    def test_pipeline_falls_back_to_blender(self):
        from core.pipeline import ShortCrewPipeline as P
        msgs = []
        prog = lambda pct, m: msgs.append(m)
        with mock.patch.object(f3, "is_available", return_value=False), mock.patch.object(f3, "ensure_installed_async") as inst:
            self.assertIsNone(P._render_fast3d("s", SPEC, {"shots": []}, [], 10, Path("."), "roblox", "hq", prog))
            inst.assert_called_once()
        with mock.patch.object(f3, "is_available", return_value=True), \
                mock.patch.object(f3, "render", side_effect=RuntimeError("GPU")):
            self.assertIsNone(P._render_fast3d("s", SPEC, {"shots": []}, [], 10, Path("."), "roblox", "hq", prog))
        self.assertTrue(any("Blender" in m for m in msgs))
        with mock.patch.object(f3, "is_available", return_value=True), \
                mock.patch.object(f3, "render", return_value={"path": "/x.mp4", "frames": 1, "seconds": 1}):
            self.assertEqual(P._render_fast3d("s", SPEC, {"shots": []}, [], 10, Path("."), "roblox", "hq", prog), "/x.mp4")
            self.assertIsNone(P._render_fast3d("s", SPEC, {"shots": []}, [], 10, Path("."), "toon_svg", "hq", prog))


class TestWithoutBlender(unittest.TestCase):
    def test_fast_engine_is_enough(self):
        from core.pipeline import ShortCrewPipeline as P, BlenderEngine
        with mock.patch.object(BlenderEngine, "is_available", return_value=False):
            with mock.patch.object(f3, "is_available", return_value=True):
                self.assertTrue(P._can_render_3d())
            with mock.patch.object(f3, "is_available", return_value=False):
                self.assertFalse(P._can_render_3d())


class TestEngineContract(unittest.TestCase):
    """Le moteur connaît tout ce que le décorateur IA peut demander (sinon un cadrage ou un perso disparaîtrait)."""

    def test_cameras(self):
        for c in CAMERAS:
            self.assertRegex(JS, r"\b%s: \[\[" % c, c)

    def test_characters(self):
        for m in CHAR_MODELS:
            if not m.startswith("villageois_"):
                self.assertIn(m + ":", JS)
        for m in CHAR_MODELS:
            self.assertTrue((f3.KIT_DIR / "personnages" / (m + ".glb")).exists(), m)

    def test_prop_kinds(self):
        for k in PROP_KINDS:
            self.assertTrue(re.search(r"case '%s'|\b%s: \[\[" % (k, k), JS), k)

    def test_no_eval(self):
        self.assertIsNone(re.search(r"\beval\(|new Function\(|innerHTML", JS))

    @unittest.skipUnless(shutil.which("node"), "node absent")
    def test_js_syntax(self):
        r = subprocess.run(["node", "--check", "--input-type=module"], input=JS, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr[:500])


if __name__ == "__main__":
    unittest.main()
