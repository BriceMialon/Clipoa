import unittest
from unittest import mock

from core import social_data as sd


class _Resp:
    def __init__(self, code, data):
        self.status_code = code
        self._d = data

    def json(self):
        return self._d


class TestSocialData(unittest.TestCase):
    def test_build_body_maps_aliases(self):
        self.assertEqual(sd.build_body({"query": "ia", "limit": 5}, ["keyword", "maxItems"]),
                         {"keyword": "ia", "maxItems": 5})
        self.assertEqual(sd.build_body({"handle": "bob"}, ["username"]), {"username": "bob"})
        self.assertEqual(sd.build_body({"query": "ia"}, None), {"query": "ia"})

    def test_find_properties_in_inspect(self):
        data = {"input": {"body": {"type": "object", "properties": {"query": {}, "count": {}}}}}
        self.assertEqual(set(sd._find_properties(data)), {"query", "count"})

    def test_tiktok_item_normalized(self):
        raw = {"data": {"videos": [{"id": "73", "desc": "Histoire IA #roblox", "createTime": 1765000000,
                                    "author": {"uniqueId": "bob"}, "stats": {"playCount": 120000, "diggCount": 9000,
                                    "commentCount": 300}, "video": {"duration": 31, "cover": "https://x/c.jpg"}}]}}
        items = sd.extract_items(raw)
        v = sd.to_ytdlp(items[0], "tiktok")
        self.assertEqual(v["webpage_url"], "https://www.tiktok.com/@bob/video/73")
        self.assertEqual((v["view_count"], v["like_count"], v["comment_count"]), (120000, 9000, 300))
        self.assertEqual(v["duration"], 31)
        self.assertEqual(len(v["upload_date"]), 8)

    def test_youtube_item_normalized(self):
        v = sd.to_ytdlp({"videoId": "abc", "title": "Short", "viewCount": "1.2M", "publishedAt": "2026-12-01T10:00:00Z",
                         "lengthSeconds": "0:45"}, "youtube")
        self.assertEqual(v["webpage_url"], "https://www.youtube.com/shorts/abc")
        self.assertEqual(v["view_count"], 1_200_000)
        self.assertEqual(v["duration"], 45)
        self.assertEqual(v["upload_date"], "20261201")

    def test_no_key_and_errors_raise_unavailable(self):
        with mock.patch.object(sd, "get_api_key", return_value=""):
            with self.assertRaises(sd.SocialDataUnavailable):
                sd.search_videos("ia")
        for code in (401, 402, 429, 500):
            with self.assertRaises(sd.SocialDataUnavailable):
                sd._read(_Resp(code, {}), "k")
        with self.assertRaises(sd.SocialDataUnavailable):
            sd.channel_videos("https://www.instagram.com/bob")

    def test_run_never_pays(self):
        sent = []

        def fake_post(path, payload, key):
            sent.append((path, payload))
            if path == "/inspect":
                return {"input": {"body": {"properties": {"keyword": {}}}}}
            return {"status": "COMPLETED", "output": [{"id": "1", "playCount": 5, "author": "bob"}]}

        sd._SCHEMA_CACHE.clear()
        with mock.patch.object(sd, "get_api_key", return_value="monid_live_x"), \
                mock.patch.object(sd, "_post", side_effect=fake_post):
            vids = sd.search_videos("ia", "tiktok", 5)
        run = [p for path, p in sent if path == "/run"][0]
        self.assertEqual(run["maxCost"], 0)
        self.assertEqual(run["input"]["body"], {"keyword": "ia"})
        self.assertEqual(vids[0]["webpage_url"], "https://www.tiktok.com/@bob/video/1")

    def test_outliers_fall_back_to_ytdlp(self):
        from core.scraper import CompetitorScraper
        with mock.patch.object(sd, "is_configured", return_value=True), \
                mock.patch.object(sd, "channel_videos", side_effect=sd.SocialDataUnavailable("down")), \
                mock.patch.object(CompetitorScraper, "get_channel_shorts",
                                  return_value=[{"id": "a", "view_count": 100, "duration": 20},
                                                {"id": "b", "view_count": 1000, "duration": 20},
                                                {"id": "c", "view_count": 100, "duration": 20}]) as yt:
            res = CompetitorScraper.find_outliers("https://www.tiktok.com/@bob", threshold=2.0)
        yt.assert_called_once()
        self.assertEqual(res["source"], "yt-dlp")
        self.assertEqual(res["outliers"][0]["id"], "b")

    def test_outliers_use_api_when_available(self):
        from core.scraper import CompetitorScraper
        vids = [{"id": i, "view_count": v, "duration": 20, "webpage_url": f"https://www.tiktok.com/@bob/video/{i}"}
                for i, v in (("a", 100), ("b", 900), ("c", 110))]
        with mock.patch.object(sd, "is_configured", return_value=True), \
                mock.patch.object(sd, "channel_videos", return_value=vids), \
                mock.patch.object(CompetitorScraper, "get_channel_shorts") as yt:
            res = CompetitorScraper.find_outliers("https://www.tiktok.com/@bob", threshold=2.0)
        yt.assert_not_called()
        self.assertEqual(res["source"], "monid")

    def test_key_route(self):
        import app as clipoa_app
        c = clipoa_app.app.test_client()
        r = c.get("/api/social-data/key")
        self.assertEqual(r.status_code, 200)
        self.assertIn("configured", r.get_json())
        r = c.post("/api/social-data/key", json={"key": "bad key!"})
        self.assertEqual(r.status_code, 400)


if __name__ == "__main__":
    unittest.main()
