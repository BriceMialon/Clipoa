"""Openverse (images/sons libres) + Apple Loops (boucles du Mac) dans la chaîne de montage."""
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from config import FFMPEG_PATH
from core import apple_loops, auto_broll, media_cache, openverse
from core.sound_designer import SoundDesigner

HAS_FFMPEG = bool(shutil.which(FFMPEG_PATH) or os.path.exists(FFMPEG_PATH))


def ov_item(i, lic="by", ver="2.0", url=None, dur=None):
    return {"id": f"id{i}", "title": f"Titre {i}", "creator": "Alice", "license": lic, "license_version": ver,
            "license_url": "https://creativecommons.org/licenses/by/2.0/", "foreign_landing_url": f"https://flickr.com/p/{i}",
            "url": url or f"https://live.staticflickr.com/{i}.jpg", "duration": dur, "source": "flickr"}


class _CacheDir(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self._p = mock.patch.object(media_cache, "CACHE_DIR", Path(self.tmp) / "cache")
        self._p.start()
        openverse._STATE["offline_until"] = 0.0

    def tearDown(self):
        self._p.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)


class TestOpenverse(_CacheDir):
    def test_licences_commerciales_seulement(self):
        for ok in ("cc0", "pdm", "by", "BY"):
            self.assertTrue(openverse.license_ok(ok), ok)
        for bad in ("by-nc", "by-nd", "by-sa", "by-nc-sa", "nc-sampling+", "", None, "sampling+"):
            self.assertFalse(openverse.license_ok(bad), bad)

    def test_recherche_filtre_et_cache(self):
        payload = {"results": [ov_item(1), ov_item(2, lic="by-nc"), ov_item(3, lic="cc0"), ov_item(4, lic="by-sa")]}
        with mock.patch.object(openverse, "is_enabled", return_value=True), \
             mock.patch.object(openverse, "_get_json", return_value=payload) as g:
            res = openverse.search_audio("whoosh", "sound_effect")
            self.assertEqual([r["id"] for r in res], ["id1", "id3"])
            url = g.call_args[0][0]
            self.assertIn("license=cc0%2Cpdm%2Cby", url)
            self.assertIn("category=sound_effect", url)
            openverse.search_audio("whoosh", "sound_effect")
            self.assertEqual(g.call_count, 1)  # 2e appel servi par le cache

    def test_attribution_cc_by(self):
        c = openverse.attribution_for(ov_item(7), "image")
        self.assertTrue(c["attribution_required"])
        self.assertIn("Alice", c["text"])
        self.assertIn("CC BY 2.0", c["text"])
        self.assertFalse(openverse.attribution_for(ov_item(8, lic="cc0"), "image")["attribution_required"])
        txt = openverse.credits_text([c, c])
        self.assertEqual(txt.count("Alice"), 1)
        self.assertIn("https://flickr.com/p/7", txt)

    def test_hors_ligne_une_seule_attente(self):
        with mock.patch("urllib.request.urlopen", side_effect=OSError("pas de réseau")) as u:
            self.assertIsNone(openverse._get_json("https://api.openverse.org/v1/audio/?q=a"))
            self.assertIsNone(openverse._get_json("https://api.openverse.org/v1/audio/?q=b"))
            self.assertEqual(u.call_count, 1)

    def test_fetch_audio_respecte_la_duree(self):
        items = [ov_item(1, dur=30000, url="https://x.org/a.mp3"), ov_item(2, dur=1500, url="https://x.org/b.mp3")]
        with mock.patch.object(openverse, "search_audio", return_value=items), \
             mock.patch.object(openverse, "download", side_effect=lambda it, k: f"/tmp/{it['id']}.mp3"):
            got = openverse.fetch_audio("pop", "sound_effect", max_seconds=4.0)
        self.assertEqual(got["path"], "/tmp/id2.mp3")
        self.assertEqual(got["credit"]["kind"], "audio")


def make_caf(path, seconds, sr=44100.0, meta=b""):
    frames = int(seconds * sr)
    desc = struct.pack(">dIIIIII", sr, 0x61616320, 0, 0, 1024, 2, 0)  # aac, framesPerPacket 1024
    pakt = struct.pack(">qqii", frames // 1024 + 1, frames, 0, 0)
    with open(path, "wb") as f:
        f.write(b"caff" + struct.pack(">HH", 1, 0))
        f.write(b"desc" + struct.pack(">q", len(desc)) + desc)
        if meta:
            f.write(b"info" + struct.pack(">q", len(meta)) + meta)
        f.write(b"pakt" + struct.pack(">q", len(pakt)) + pakt)
        f.write(b"data" + struct.pack(">q", 8) + b"\0" * 8)


class TestAppleLoops(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_duree_et_meta_caf(self):
        p = self.tmp / "x.caf"
        make_caf(p, 7.5, meta=b"\0genre\0Cinematic\0mood\0Dark\0")
        info = apple_loops.read_caf_info(str(p))
        self.assertAlmostEqual(info["duration"], 7.5, places=1)
        self.assertIn("Cinematic", info["meta"])
        self.assertEqual(apple_loops.read_caf_info(str(self.tmp / "absent.caf")), {})

    def test_index_et_choix(self):
        root = self.tmp / "Apple Loops"
        (root / "Loops").mkdir(parents=True)
        (root / "Sound Effects").mkdir(parents=True)
        make_caf(root / "Loops" / "Upbeat Groove Beat 01.caf", 8.0)
        make_caf(root / "Loops" / "Dark Ominous Drone.caf", 16.0)
        make_caf(root / "Loops" / "Chair Short.caf", 8.0)
        make_caf(root / "Sound Effects" / "Whoosh Fast.caf", 1.2)
        make_caf(root / "Sound Effects" / "Pop Bubble.caf", 0.4)
        idx = self.tmp / "index.json"
        items = apple_loops.load_index([root], index_path=idx)
        self.assertEqual(len(items), 5)
        self.assertTrue(idx.exists())
        self.assertTrue(apple_loops.pick_music("dark", "s", items).endswith("Dark Ominous Drone.caf"))
        self.assertTrue(apple_loops.pick_music("upbeat", "s", items).endswith("Upbeat Groove Beat 01.caf"))
        self.assertIsNone(apple_loops.pick_music("upbeat", "s", [i for i in items if "Groove" not in i["path"]]))
        self.assertTrue(apple_loops.pick_sfx("whoosh", "s", items).endswith("Whoosh Fast.caf"))
        self.assertTrue(apple_loops.pick_sfx("pop", "s", items).endswith("Pop Bubble.caf"))
        # « air » ne doit pas trouver « Chair »
        self.assertIsNone(apple_loops.pick_sfx("hush", "s", items))
        self.assertIsNone(apple_loops.pick_sfx("inconnu", "s", items))

    def test_aucun_dossier(self):
        self.assertEqual(apple_loops.load_index([], index_path=self.tmp / "i.json"), [])


@unittest.skipUnless(HAS_FFMPEG, "FFmpeg absent")
class TestMixAvecVraisSons(_CacheDir):
    def _wav(self, name, expr, secs):
        p = os.path.join(self.tmp, name)
        subprocess.run([FFMPEG_PATH, "-y", "-f", "lavfi", "-i", f"aevalsrc='{expr}':s=44100:d={secs}", p],
                       capture_output=True, check=True)
        return p

    def test_sources_et_credits(self):
        voice = self._wav("voice.wav", "0.3*sin(2*PI*220*t)", 6)
        music = self._wav("loop.wav", "0.3*sin(2*PI*110*t)", 2)
        sfx = self._wav("whoosh.wav", "0.5*sin(2*PI*900*t)", 1)
        plan = {"mood": "calm", "twist_t": None, "music": {"db": -17.0},
                "sfx": [{"kind": "whoosh", "at": 1.0, "db": -14.0}, {"kind": "ding", "at": 3.0, "db": -14.0}]}
        cmd = SoundDesigner._build_cmd(voice, "/tmp/o.wav", plan, 6.0, True, True, custom_music_path=music,
                                       sfx_files={"whoosh": sfx})
        self.assertIn(sfx, cmd)
        self.assertIn("atrim=0:2.5", " ".join(cmd))
        with mock.patch.object(apple_loops, "pick_music", return_value=music), \
             mock.patch.object(apple_loops, "pick_sfx", side_effect=lambda k, s: sfx if k == "whoosh" else None), \
             mock.patch.object(openverse, "fetch_audio", return_value=None), \
             mock.patch.object(SoundDesigner, "_try_elevenlabs_music", return_value=None):
            out = os.path.join(self.tmp, "mix.wav")
            res = SoundDesigner.mix_ambient_and_sfx(voice, out, title="t", plan=plan,
                                                    output_no_music_wav=os.path.join(self.tmp, "nm.wav"))
        self.assertEqual(res, out)
        roles = sorted(c["role"] for c in plan["media_credits"])
        self.assertEqual(roles, ["music", "sfx"])
        self.assertTrue(all(c["source"] == "apple_loops" for c in plan["media_credits"]))


@unittest.skipUnless(HAS_FFMPEG, "FFmpeg absent")
class TestAutoBroll(_CacheDir):
    def test_regroupe_les_plans(self):
        shots = [{"start": i * 2.0, "end": (i + 1) * 2.0, "desc": f"p{i}"} for i in range(30)]
        segs = auto_broll._merge_shots(shots, 60.0, max_shots=10)
        self.assertEqual(len(segs), 10)
        self.assertEqual(segs[0]["start"], 0.0)
        self.assertEqual(segs[-1]["end"], 60.0)
        self.assertTrue(all(abs(segs[i]["start"] - segs[i - 1]["end"]) < 1e-9 for i in range(1, 10)))
        self.assertEqual(len(auto_broll._merge_shots([], 12.0)), 3)

    def test_requete_de_repli(self):
        self.assertEqual(auto_broll.fallback_query("La maison était vide dans la ville"), "maison était vide")

    def test_fabrique_le_fond(self):
        img = os.path.join(self.tmp, "img.png")
        subprocess.run([FFMPEG_PATH, "-y", "-f", "lavfi", "-i", "testsrc=s=640x480", "-frames:v", "1", img],
                       capture_output=True, check=True)
        plan = {"shots": [{"start": 0, "end": 1.0, "desc": "ville"}, {"start": 1.0, "end": 2.0, "desc": "mer"}]}
        with mock.patch.object(openverse, "is_enabled", return_value=True), \
             mock.patch.object(auto_broll, "ai_queries", return_value=["city", "sea"]), \
             mock.patch.object(openverse, "search_images", side_effect=lambda q: [ov_item(q)]), \
             mock.patch.object(openverse, "download", return_value=img):
            got = auto_broll.build(plan, {"title": "t"}, 2.0, Path(self.tmp), "s1")
        self.assertTrue(os.path.exists(got["video"]))
        self.assertEqual([c["query"] for c in got["credits"]], ["city", "sea"])

    def test_rien_trouve(self):
        with mock.patch.object(openverse, "is_enabled", return_value=True), \
             mock.patch.object(auto_broll, "ai_queries", return_value=None), \
             mock.patch.object(openverse, "search_images", return_value=[]):
            self.assertIsNone(auto_broll.build({"shots": []}, {"title": "t"}, 4.0, Path(self.tmp), "s2"))


class TestCreditsVideo(_CacheDir):
    def test_credits_stockes(self):
        from core.pipeline import ShortCrewPipeline
        video = os.path.join(self.tmp, "final_short.mp4")
        Path(video).write_bytes(b"0" * 10)  # pas une vraie vidéo : la balise MP4 est ignorée sans erreur
        credits = [openverse.attribution_for(ov_item(1), "image"), apple_loops.credit_for("/x/Loop.caf")]
        result = {"social_caption": "Ma vidéo"}
        ShortCrewPipeline._store_media_credits(video, credits, result)
        self.assertEqual(len(result["media_credits"]), 2)
        self.assertIn("Crédits : ", result["social_caption"])
        self.assertIn("Alice", (Path(self.tmp) / "credits.txt").read_text(encoding="utf-8"))
        ShortCrewPipeline._store_media_credits(video, credits, result)
        self.assertEqual(result["social_caption"].count("Crédits : "), 1)


if __name__ == "__main__":
    unittest.main()
