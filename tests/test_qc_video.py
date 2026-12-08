from pathlib import Path
import json
import unittest

from scripts.qc_video import _sample_plan, run_qc
from tests.helpers import ENV_FFMPEG, ENV_FFPROBE, make_qc_seed, probe_streams, resolve_test_tool


class QcVideoTests(unittest.TestCase):
    def test_sample_plan_uses_global_slide_and_clip_midpoints(self):
        storyboard = {
            "slides": [
                {"id": "s001", "chapter_id": "ch01", "kind": "portrait_story", "duration": 3.0},
                {
                    "id": "s002", "chapter_id": "ch02", "kind": "montage", "duration": 4.0,
                    "clips": [
                        {"media_id": "m001", "start": 0.0, "end": 2.0},
                        {"media_id": "m002", "start": 0.0, "end": 2.0},
                    ],
                },
            ],
        }
        plan = _sample_plan(storyboard)
        by_label = {item["label"]: item["time"] for item in plan}
        self.assertAlmostEqual(by_label["ch01/s001"], 0.2)
        self.assertAlmostEqual(by_label["ch02/s002"], 3.2)
        self.assertAlmostEqual(by_label["ch02/s002/clip1"], 4.0)
        self.assertAlmostEqual(by_label["ch02/s002/clip2"], 6.0)
        self.assertAlmostEqual(by_label["片尾安全区"], 6.8)

    @unittest.skipUnless(
        resolve_test_tool(ENV_FFMPEG, "ffmpeg") and resolve_test_tool(ENV_FFPROBE, "ffprobe"),
        "FFmpeg/ffprobe unavailable",
    )
    def test_qc_checks_dimensions_duration_decode_and_contact_sheet(self):
        ffmpeg = resolve_test_tool(ENV_FFMPEG, "ffmpeg")
        ffprobe = resolve_test_tool(ENV_FFPROBE, "ffprobe")
        with make_qc_seed(Path(__file__).parent / ".tmp-qc") as (project, video, expected):
            report = run_qc(project, video, "final", ffmpeg, ffprobe, False)
            self.assertEqual(report["width"], expected["width"])
            self.assertEqual(report["height"], expected["height"])
            self.assertTrue(report["decode_ok"])
            self.assertTrue(report["passed"], report["errors"])
            self.assertGreaterEqual(len(report["sample_times"]), 4)
            self.assertTrue(Path(report["contact_sheet"]).is_file())
            self.assertTrue(Path(report["report_txt"]).is_file())
            self.assertTrue(Path(report["report_json"]).is_file())
            text = Path(report["report_txt"]).read_text(encoding="utf-8")
            self.assertIn("manual_review_required=true", text)
            self.assertIn("原水印", text)
            payload = json.loads(Path(report["report_json"]).read_text(encoding="utf-8"))
            self.assertTrue(payload["manual_review_required"])

    @unittest.skipUnless(
        resolve_test_tool(ENV_FFMPEG, "ffmpeg") and resolve_test_tool(ENV_FFPROBE, "ffprobe"),
        "FFmpeg/ffprobe unavailable",
    )
    def test_qc_reports_wrong_dimensions_as_hard_failure(self):
        ffmpeg = resolve_test_tool(ENV_FFMPEG, "ffmpeg")
        ffprobe = resolve_test_tool(ENV_FFPROBE, "ffprobe")
        with make_qc_seed(Path(__file__).parent / ".tmp-qc") as (project, video, _):
            project_payload = json.loads(Path(project).read_text(encoding="utf-8"))
            project_payload["width"] = 640
            project_payload["height"] = 360
            Path(project).write_text(json.dumps(project_payload, ensure_ascii=False), encoding="utf-8")
            report = run_qc(project, video, "final", ffmpeg, ffprobe, False)
            self.assertFalse(report["passed"])
            self.assertTrue(any("分辨率" in error for error in report["errors"]))



    @unittest.skipUnless(
        resolve_test_tool(ENV_FFMPEG, "ffmpeg") and resolve_test_tool(ENV_FFPROBE, "ffprobe"),
        "FFmpeg/ffprobe unavailable",
    )
    def test_existing_qc_artifact_is_rejected_before_generation(self):
        ffmpeg = resolve_test_tool(ENV_FFMPEG, "ffmpeg")
        ffprobe = resolve_test_tool(ENV_FFPROBE, "ffprobe")
        with make_qc_seed(Path(__file__).parent / ".tmp-qc") as (project, video, _):
            sentinel = video.parent / "final_unknown_contact_sheet.jpg"
            sentinel.write_bytes(b"do-not-overwrite")
            with self.assertRaises(FileExistsError) as ctx:
                run_qc(project, video, "final", ffmpeg, ffprobe, False)
            self.assertIn("拒绝覆盖", str(ctx.exception))
            self.assertEqual(sentinel.read_bytes(), b"do-not-overwrite")

if __name__ == "__main__":
    unittest.main()