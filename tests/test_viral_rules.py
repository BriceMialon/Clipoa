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

    def test_retention_rules_and_et_si_template(self):
        from core.script_template import build_script_generation_prompt, list_script_templates, delete_custom_script_template
        sys_p, _ = build_script_generation_prompt("Un chat qui parle", 45)
        self.assertIn("garde la réponse promise", sys_p)
        self.assertIn("dernière phrase renvoie à la première", sys_p)
        self.assertIn("vie du spectateur", sys_p)
        tpl = next(t for t in list_script_templates() if t["id"] == "et_si")
        self.assertTrue(tpl["builtin"])
        self.assertIn("## 3. Le script", tpl["content"])  # le pipeline lit toujours le même tableau
        sys_e, _ = build_script_generation_prompt("Et si ta mère jouait à Roblox", 45, template_id="et_si")
        self.assertIn("MOULE « ET SI… ? »", sys_e)
        self.assertFalse(delete_custom_script_template("et_si"))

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
