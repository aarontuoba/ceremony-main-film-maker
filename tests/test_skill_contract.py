from pathlib import Path
import json
import os
import subprocess
import sys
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

    def test_all_scripts_expose_help_without_pythonpath(self):
        scripts = sorted((ROOT / "scripts").glob("*.py"))
        scripts = [path for path in scripts if path.name != "ceremony_common.py"]
        script_names = {path.name for path in scripts}
        self.assertTrue(scripts, "scripts directory must contain executable CLI modules")
        for required in ("privacy_scan.py", "validate_project.py", "render_story.py", "qc_video.py"):
            self.assertIn(required, script_names)

        # This must exercise the direct-script fallback exactly as users run it,
        # without relying on the repository being importable via PYTHONPATH.
        env = os.environ.copy()
        env.pop("PYTHONPATH", None)
        for script in scripts:
            with self.subTest(script=script.name):
                result = subprocess.run(
                    [sys.executable, str(script), "--help"],
                    cwd=ROOT,
                    env=env,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                )
                self.assertEqual(
                    result.returncode,
                    0,
                    f"{script.name} must expose --help from repository root: "
                    f"stdout={result.stdout!r}; stderr={result.stderr!r}",
                )

    def test_behavior_acceptance_prompts_cover_required_cases(self):
        text = (ROOT / "tests" / "behavior-prompts.md").read_text(encoding="utf-8")
        self.assertEqual(text.count("预期："), 8)
        for required in (
            "@ceremony-main-film-maker",
            "不扫描磁盘",
            "只读扫描",
            "拒绝蒙太奇",
            "不伪造日期",
            "旧版不覆盖",
            "不进入渲染",
            "完整时长低清预览",
        ):
            self.assertIn(required, text)

    def test_installation_docs_cover_runtime_and_release_gate(self):
        text = (ROOT / "README.md").read_text(encoding="utf-8")
        for required in (
            "%USERPROFILE%\\.codex\\skills\\",
            "@ceremony-main-film-maker",
            "Pillow",
            "source-index.json",
            "CEREMONY_MAIN_FILM_FFMPEG",
            "HYPERFRAMES_FFMPEG_PATH",
            "Private GitHub",
            "可以发布",
        ):
            self.assertIn(required, text)


if __name__ == "__main__":
    unittest.main()
