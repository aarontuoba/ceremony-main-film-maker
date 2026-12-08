from pathlib import Path
import json
import unittest

ROOT = Path(__file__).resolve().parents[1]


class SkillContractTests(unittest.TestCase):
    def test_frontmatter_name_and_trigger_are_explicit(self):
        text = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        self.assertTrue(text.startswith("---\n"))
        self.assertIn("name: ceremony-main-film-maker", text)
        self.assertIn("ceremony-main-film-maker", text.split("---", 2)[1])
        self.assertIn("@ceremony-main-film-maker", text)

    def test_first_use_card_is_embedded_and_does_not_start_work(self):
        text = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        for phrase in ("新主片", "修改版本", "素材门禁", "成片检查", "不要自动扫描用户磁盘"):
            self.assertIn(phrase, text)

    def test_example_json_is_parseable_and_uses_placeholders(self):
        for name in ("project.example.json", "facts.example.json", "storyboard.example.json"):
            payload = json.loads((ROOT / "assets" / name).read_text(encoding="utf-8"))
            self.assertEqual(payload["schema_version"], 1)
        combined = "".join(
            (ROOT / "assets" / name).read_text(encoding="utf-8")
            for name in ("project.example.json", "facts.example.json", "storyboard.example.json")
        )
        self.assertIn("示例家庭", combined)
        self.assertNotIn("C:\\Users\\", combined)


if __name__ == "__main__":
    unittest.main()