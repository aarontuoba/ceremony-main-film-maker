from pathlib import Path
from tempfile import TemporaryDirectory
import csv
import json
import unittest

from scripts.validate_project import load_and_validate
from tests.helpers import make_integration_project


class ValidateProjectTests(unittest.TestCase):
    def _mutate(self, project_path: Path, status: str, decision: str | None = None, audio_status: str | None = None):
        project = json.loads(project_path.read_text(encoding="utf-8"))
        project["media"][1]["watermark_status"] = status
        if audio_status is not None:
            project["audio"]["status"] = audio_status
        project_path.write_text(json.dumps(project, ensure_ascii=False, indent=2), encoding="utf-8")
        review = Path(project["watermark_review_file"])
        with review.open("r", encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.DictReader(handle))
        for row in rows:
            if row["media_id"] == "m002":
                row["human_decision"] = decision or status
                if (decision or status) != "clean":
                    row["approval_type"] = ""
                    row["confirmed_by"] = ""
                    row["confirmed_at"] = ""
        with review.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=rows[0].keys())
            writer.writeheader()
            writer.writerows(rows)
        return project_path

    def test_unknown_and_flagged_montage_are_blocked(self):
        for status in ("unknown", "flagged", "replacement_needed"):
            with self.subTest(status=status), TemporaryDirectory() as tmp:
                project = self._mutate(make_integration_project(Path(tmp)), status=status)
                _, _, errors, _ = load_and_validate(project, "preview")
                self.assertTrue(any("montage" in error and status in error for error in errors), errors)

    def test_clean_montage_passes_preview(self):
        with TemporaryDirectory() as tmp:
            project = make_integration_project(Path(tmp), montage_status="clean")
            _, _, errors, warnings = load_and_validate(project, "preview")
            self.assertEqual(errors, [], errors)
            self.assertTrue(any("supplied_unverified" in warning for warning in warnings), warnings)

    def test_visual_media_require_watermark_review_rows(self):
        with TemporaryDirectory() as tmp:
            project_path = make_integration_project(Path(tmp), montage_status="clean")
            payload = json.loads(project_path.read_text(encoding="utf-8"))
            review = Path(payload["watermark_review_file"])
            with review.open("r", encoding="utf-8-sig", newline="") as handle:
                fieldnames = list(csv.DictReader(handle).fieldnames or [])
            with review.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=fieldnames)
                writer.writeheader()
            _, _, errors, _ = load_and_validate(project_path, "preview")
            self.assertTrue(any("缺少 manifest 视觉素材" in error for error in errors), errors)

    def test_final_requires_cleared_audio_or_explicit_silence(self):
        with TemporaryDirectory() as tmp:
            project = self._mutate(make_integration_project(Path(tmp), montage_status="clean"), status="clean", audio_status="supplied_unverified")
            _, _, errors, _ = load_and_validate(project, "final")
            self.assertTrue(any("audio" in error for error in errors), errors)

    def test_fact_value_requires_verified_reference(self):
        with TemporaryDirectory() as tmp:
            project = make_integration_project(Path(tmp), montage_status="clean")
            project_path = Path(project)
            payload = json.loads(project_path.read_text(encoding="utf-8"))
            fact = {
                "fact_id": "f001", "value": "示例宝宝一岁", "source_type": "user_confirmed",
                "source_ref": "示例对话", "status": "verified", "allowed_usage": ["caption"],
            }
            Path(payload["facts_file"]).write_text(json.dumps({"schema_version": 1, "facts": [fact]}, ensure_ascii=False), encoding="utf-8")
            storyboard_path = Path(payload["storyboard_file"])
            story = json.loads(storyboard_path.read_text(encoding="utf-8"))
            story["slides"][0]["text_blocks"][2].update({"text": "示例宝宝一岁", "fact_ids": [], "contains_specific_facts": True})
            storyboard_path.write_text(json.dumps(story, ensure_ascii=False), encoding="utf-8")
            _, _, errors, _ = load_and_validate(project_path, "preview")
            self.assertTrue(any("fact" in error.lower() for error in errors), errors)

    def test_flagged_still_requires_explicit_preservation_and_is_allowed(self):
        with TemporaryDirectory() as tmp:
            project_path = make_integration_project(Path(tmp), montage_status="clean")
            payload = json.loads(project_path.read_text(encoding="utf-8"))
            payload["media"][0]["watermark_status"] = "flagged"
            project_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            review = Path(payload["watermark_review_file"])
            with review.open("r", encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.DictReader(handle))
            rows[0]["human_decision"] = "flagged"
            rows[0]["preserve_original_watermark"] = "yes"
            with review.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=rows[0].keys())
                writer.writeheader()
                writer.writerows(rows)
            _, _, errors, _ = load_and_validate(project_path, "preview")
            self.assertEqual(errors, [], errors)

    def test_work_output_cannot_be_inside_sources(self):
        with TemporaryDirectory() as tmp:
            project_path = make_integration_project(Path(tmp), montage_status="clean")
            payload = json.loads(project_path.read_text(encoding="utf-8"))
            payload["output_dir"] = str(Path(payload["source_dirs"][0]) / "outputs")
            project_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            _, _, errors, _ = load_and_validate(project_path, "preview")
            self.assertTrue(any("source_dirs" in error for error in errors), errors)


if __name__ == "__main__":
    unittest.main()