"""Règles « Shorts viraux » : première image visage, appel à l'action en fin (commentaire d'un mot), titre court sans hashtag."""
import unittest


class ViralRulesTest(unittest.TestCase):
    def test_script_prompt_has_first_frame_cta_and_title_rules(self):
        from core.script_template import build_script_generation_prompt
        sys_p, _ = build_script_generation_prompt("Un chat qui parle", 45)
        self.assertIn("PREMIÈRE IMAGE", sys_p)
        self.assertIn("visage en gros plan", sys_p)
        self.assertIn("UN seul mot", sys_p)
        self.assertIn("50 caractères max, sans hashtag", sys_p)

    def test_title_drops_hashtags(self):
        from core.script_template import extract_title_from_template
        md = "| Champ | Valeur |\n|---|---|\n| Titre | Et si ta mère jouait à Roblox ? #shorts #roblox |\n"
        self.assertEqual(extract_title_from_template(md), "Et si ta mère jouait à Roblox ?")
        md2 = "| Titre | Le #1 du quartier |\n"
        self.assertEqual(extract_title_from_template(md2), "Le #1 du quartier")

    def test_scene_designer_opens_on_face(self):
        src = open("core/scene_designer.py", encoding="utf-8").read()
        self.assertIn("premier plan en « face »", src)
        self.assertNotIn("premier plan en « drone » ou « wide »", src)

    def test_no_subscribe_in_fallback_script(self):
        src = open("core/claude_bridge.py", encoding="utf-8").read()
        self.assertNotIn("abonne-toi pour ne pas rater", src)


if __name__ == "__main__":
    unittest.main()
