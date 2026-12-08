from pathlib import Path
from tempfile import TemporaryDirectory
import json
import subprocess
import sys
import unittest

from scripts.privacy_scan import scan_repository

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "privacy_scan.py"


class PrivacyScanTests(unittest.TestCase):
    def test_finds_denied_placeholder_media_and_redacts_value(self):
        # Assemble the marker at runtime so this test does not itself place the
        # sentinel literally in the repository being scanned.
        marker = "PRIVATE" + "_" + "SENTINEL"
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "README.md").write_text(f"{marker} 示例文字", encoding="utf-8")
            (root / "photo.jpg").write_bytes(b"not-a-real-photo")
            findings = scan_repository(root, [marker])
            codes = {f["code"] for f in findings}
            self.assertIn("denied_term", codes)
            self.assertIn("media_file", codes)
            self.assertNotIn(marker, json.dumps(findings, ensure_ascii=False))

    def test_clean_skill_text_tree_passes(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "SKILL.md").write_text(
                "name: example\n使用合成占位内容。", encoding="utf-8"
            )
            self.assertEqual(scan_repository(root, []), [])

    def test_detects_github_token_and_credential_assignment_without_echoing_value(self):
        generated_value = "ghp" + "_" + ("A" * 36)
        assignment_name = "pass" + "word"
        payload = generated_value + "\n" + assignment_name + "=" + generated_value + "\n"
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config.md").write_text(payload, encoding="utf-8")
            findings = scan_repository(root, [])
            codes = {f["code"] for f in findings}
            self.assertIn("credential_pattern", codes)
            dumped = json.dumps(findings, ensure_ascii=False)
            self.assertNotIn(generated_value, dumped)
            self.assertNotIn(assignment_name + "=", dumped)

    def test_detects_private_key_header_without_echoing_marker(self):
        marker = "-----BEGIN " + "RSA " + "PRIVATE" + " KEY-----"
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "key.txt").write_text(marker, encoding="utf-8")
            findings = scan_repository(root, [])
            self.assertEqual([item["code"] for item in findings], ["credential_pattern"])
            self.assertNotIn(marker, json.dumps(findings, ensure_ascii=False))

    def test_detects_machine_paths_but_allows_documented_placeholders(self):
        home_example = "C:" + "\\" + "Users" + "\\" + "example-user" + "\\" + "source"
        workspace = str(Path.cwd())
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "safe.md").write_text(
                "E:/example/source\nE:\\...\\01_素材\n%USERPROFILE%\\.codex\\skills",
                encoding="utf-8",
            )
            self.assertEqual(scan_repository(root, []), [])

            (root / "machine.md").write_text(workspace, encoding="utf-8")
            findings = scan_repository(root, [])
            self.assertIn("private_path", {item["code"] for item in findings})

            (root / "home.md").write_text(home_example, encoding="utf-8")
            findings = scan_repository(root, [])
            self.assertIn("private_path", {item["code"] for item in findings})
            self.assertNotIn(home_example, json.dumps(findings, ensure_ascii=False))

            actual_home = str(Path.home())
            (root / "actual-home.md").write_text(actual_home, encoding="utf-8")
            findings = scan_repository(root, [])
            self.assertIn("private_path", {item["code"] for item in findings})
            self.assertNotIn(actual_home, json.dumps(findings, ensure_ascii=False))

    def test_blocks_repository_local_denylist_files(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".privacy-blocklist.local").write_text("占位词", encoding="utf-8")
            findings = scan_repository(root, [])
            self.assertEqual([item["code"] for item in findings], ["denylist_in_repository"])

    def test_external_denylist_file_is_loaded_by_cli(self):
        marker = "PRIVATE" + "_" + "SENTINEL"
        with TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "repo"
            root.mkdir()
            (root / "README.md").write_text(marker, encoding="utf-8")
            policy = base / "privacy-denylist.txt"
            policy.write_text(f"# local policy\n{marker}\n", encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(SCRIPT), "--root", str(root), "--denylist", str(policy)],
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertIn("denied_term", result.stdout)
            self.assertNotIn(marker, result.stdout + result.stderr)

    def test_cli_blocks_arbitrary_denylist_path_inside_repository(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            root.mkdir()
            (root / "README.md").write_text("合成占位文本", encoding="utf-8")
            policy = root / "local-policy.txt"
            policy.write_text("占位词\n", encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(SCRIPT), "--root", str(root), "--denylist", str(policy)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertIn("denylist_in_repository", result.stdout)
            self.assertNotIn(str(root), result.stdout + result.stderr)

    def test_cli_passes_clean_tree_and_help_contract(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "README.md").write_text("合成占位文本", encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(SCRIPT), "--root", str(root)],
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("privacy scan passed", result.stdout)

        help_result = subprocess.run(
            [sys.executable, str(SCRIPT), "--help"],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(help_result.returncode, 0, help_result.stderr)
        self.assertIn("--deny-term", help_result.stdout)
        self.assertIn("--denylist", help_result.stdout)


if __name__ == "__main__":
    unittest.main()
