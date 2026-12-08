from pathlib import Path
from tempfile import TemporaryDirectory
import csv
import json
import unittest

from scripts.review_watermarks import (
    accept_still_watermark,
    create_watermark_review,
    main,
    set_decision,
)
from tests.helpers import make_image, read_csv_rows, write_index


class WatermarkReviewTests(unittest.TestCase):
    def _csv(self, root):
        path = root / "watermark-review.csv"
        rows = [{
            "media_id": "m001",
            "path": "",
            "kind": "image",
            "usage": "unassigned",
            "auto_result": "manual_sample_required",
            "suspected_regions": "none",
            "sample_paths": "",
            "human_decision": "unknown",
            "approval_type": "",
            "confirmed_by": "",
            "confirmed_at": "",
            "notes": "",
            "preserve_original_watermark": "no",
        }]
        with path.open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=rows[0].keys())
            writer.writeheader()
            writer.writerows(rows)
        return path

    def test_clean_requires_explicit_user_approval(self):
        with TemporaryDirectory() as tmp:
            path = self._csv(Path(tmp))
            with self.assertRaises(PermissionError):
                set_decision(path, ["m001"], "clean", False, "batch", "用户", "确认无水印")
            changed = set_decision(path, ["m001"], "clean", True, "batch", "用户", "确认整张联系表无水印")
            self.assertEqual(changed, 1)
            row = read_csv_rows(path)[0]
            self.assertEqual(row["human_decision"], "clean")
            self.assertEqual(row["approval_type"], "batch")
            self.assertTrue(row["confirmed_at"])
            self.assertEqual(row["preserve_original_watermark"], "no")

    def test_clean_requires_single_or_batch_approval(self):
        with TemporaryDirectory() as tmp:
            path = self._csv(Path(tmp))
            with self.assertRaises(ValueError):
                set_decision(path, ["m001"], "clean", True, "", "用户", "未注明范围")
            with self.assertRaises(ValueError):
                set_decision(path, ["missing"], "clean", True, "single", "用户", "未知 ID")

    def test_non_clean_decision_cannot_claim_user_approval_type_by_default(self):
        with TemporaryDirectory() as tmp:
            path = self._csv(Path(tmp))
            with self.assertRaises(ValueError):
                set_decision(path, ["m001"], "suspected_ok", True, "single", "用户", "")

    def test_create_review_keeps_filename_keyword_unknown_and_builds_samples(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            preview = make_image(root / "5分钟预览.jpg", size=(120, 80), color="red")
            clean_candidate = make_image(root / "photo.jpg", size=(90, 120), color="blue")
            records = [
                {"id": "m001", "path": str(preview), "kind": "image"},
                {"id": "m002", "path": str(clean_candidate), "kind": "image", "usage": "montage"},
            ]
            index = write_index(root / "source-index.json", records)
            csv_path, sheet_path, samples_dir = create_watermark_review(
                index, root / "review", ffmpeg_path=None, ffprobe_path=None
            )
            self.assertEqual(csv_path.name, "watermark-review.csv")
            self.assertEqual(sheet_path.name, "watermark-contact-sheet.jpg")
            self.assertTrue(samples_dir.is_dir())
            self.assertTrue(sheet_path.is_file())
            rows = {row["media_id"]: row for row in read_csv_rows(csv_path)}
            self.assertEqual(rows["m001"]["auto_result"], "filename_keyword")
            self.assertEqual(rows["m001"]["suspected_regions"], "filename")
            self.assertEqual(rows["m001"]["human_decision"], "unknown")
            self.assertEqual(rows["m002"]["human_decision"], "unknown")
            self.assertEqual(rows["m002"]["usage"], "unassigned")
            for row in rows.values():
                self.assertTrue(row["sample_paths"])
                for sample in filter(None, row["sample_paths"].split(";")):
                    self.assertTrue(Path(sample).is_file())

            with self.assertRaises(FileExistsError):
                create_watermark_review(index, root / "review", ffmpeg_path=None, ffprobe_path=None)

    def test_accept_still_watermark_is_image_only_and_preserves_usage(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = self._csv(root)
            rows = read_csv_rows(path)
            rows[0]["path"] = str(make_image(root / "still.jpg"))
            rows[0]["usage"] = "still"
            with path.open("w", encoding="utf-8-sig", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
                writer.writeheader()
                writer.writerows(rows)

            changed = accept_still_watermark(path, ["m001"], "用户", "保留原水印作为纪实细节", True)
            self.assertEqual(changed, 1)
            row = read_csv_rows(path)[0]
            self.assertEqual(row["human_decision"], "flagged")
            self.assertEqual(row["preserve_original_watermark"], "yes")
            self.assertEqual(row["usage"], "still")

            rows[0]["kind"] = "video"
            with path.open("w", encoding="utf-8-sig", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
                writer.writeheader()
                writer.writerows(rows)
            with self.assertRaises(ValueError):
                accept_still_watermark(path, ["m001"], "用户", "错误接受视频", True)

    def test_cli_state_write_without_user_approved_exits_two(self):
        with TemporaryDirectory() as tmp:
            path = self._csv(Path(tmp))
            exit_code = main([
                "set", "--csv", str(path), "--media-id", "m001", "--decision", "clean",
                "--approval-type", "single", "--confirmed-by", "用户", "--note", "确认无水印",
            ])
            self.assertEqual(exit_code, 2)


if __name__ == "__main__":
    unittest.main()