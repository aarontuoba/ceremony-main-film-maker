from pathlib import Path
from tempfile import TemporaryDirectory
import io
import json
import unittest
from contextlib import redirect_stdout

from PIL import Image

from scripts.render_story import build_still_segment_command, render_page, render_project
from tests.helpers import (
    ENV_FFMPEG,
    make_integration_project,
    probe_duration,
    probe_streams,
    resolve_test_tool,
)


class RenderStoryTests(unittest.TestCase):
    def test_page_has_expected_size_and_no_motion_filters(self):
        with TemporaryDirectory() as tmp:
            source = Path(tmp) / "portrait.jpg"
            Image.new("RGB", (600, 900), "beige").save(source)
            slide = {
                "kind": "portrait_story",
                "images": [{"media_id": "m001", "fit": "contain_blur"}],
                "text_blocks": [
                    {"role": "eyebrow", "text": "示例章节"},
                    {"role": "title", "text": "示例标题"},
                    {"role": "body", "text": "示例正文", "fact_ids": []},
                ],
            }
            media = {"m001": {"id": "m001", "path": str(source), "_resolved_path": str(source)}}
            page = render_page(slide, media, 320, 180, "heirloom-scrapbook", None)
            self.assertEqual(page.size, (320, 180))
            command = build_still_segment_command("ffmpeg", Path(tmp) / "page.png", 2.0, 30, Path(tmp) / "segment.mp4")
            joined = " ".join(command).lower()
            self.assertNotIn("zoompan", joined)
            self.assertNotIn("random", joined)
            self.assertIn("-loop", joined)

    def test_duo_page_keeps_both_images_inside_safe_frame(self):
        with TemporaryDirectory() as tmp:
            first = Path(tmp) / "one.jpg"
            second = Path(tmp) / "two.jpg"
            Image.new("RGB", (400, 800), "red").save(first)
            Image.new("RGB", (800, 400), "blue").save(second)
            slide = {
                "kind": "duo",
                "images": [{"media_id": "m001", "fit": "contain"}, {"media_id": "m002", "fit": "contain"}],
                "text_blocks": [{"role": "title", "text": "两张照片"}, {"role": "body", "text": "示例正文"}],
            }
            media = {
                "m001": {"id": "m001", "_resolved_path": str(first)},
                "m002": {"id": "m002", "_resolved_path": str(second)},
            }
            page = render_page(slide, media, 640, 360, "editorial-minimal", None)
            self.assertEqual(page.size, (640, 360))
            self.assertEqual(page.getpixel((0, 0)), page.getpixel((639, 0)))


class MontageRenderTests(unittest.TestCase):
    @unittest.skipUnless(resolve_test_tool(ENV_FFMPEG, "ffmpeg"), "FFmpeg unavailable")
    def test_renderer_calls_validation_before_ffmpeg(self):
        with TemporaryDirectory() as tmp:
            project = make_integration_project(Path(tmp), montage_status="unknown")
            with self.assertRaises(ValueError) as ctx:
                render_project(project, "v1", "preview", True, str(Path(tmp) / "ffmpeg-must-not-run"), False)
            self.assertIn("montage", str(ctx.exception).lower())
            self.assertIn("unknown", str(ctx.exception).lower())
            self.assertFalse((Path(tmp) / "outputs" / "v1").exists())

    @unittest.skipUnless(resolve_test_tool(ENV_FFMPEG, "ffmpeg"), "FFmpeg unavailable")
    def test_clean_montage_render_has_full_duration_audio_and_qc_outputs(self):
        with TemporaryDirectory() as tmp:
            project = make_integration_project(Path(tmp), montage_status="clean", total_seconds=2)
            ffmpeg = resolve_test_tool(ENV_FFMPEG, "ffmpeg")
            output = render_project(project, "v1", "preview", True, ffmpeg, False)
            self.assertTrue(output.is_file())
            self.assertAlmostEqual(probe_duration(output), 2.0, delta=0.5)
            streams = probe_streams(output)
            audio = next(stream for stream in streams["streams"] if stream["codec_type"] == "audio")
            self.assertEqual(audio["codec_name"], "aac")
            self.assertEqual(int(audio["sample_rate"]), 48000)
            self.assertEqual(int(audio["channels"]), 2)
            self.assertTrue((output.parent / "qc-preview_v1.txt").is_file())
            self.assertTrue((output.parent / "preview_v1_contact_sheet.jpg").is_file())
            self.assertTrue((output.parent / "qc-preview_v1.json").is_file())
            with self.assertRaises(FileExistsError):
                render_project(project, "v1", "preview", True, ffmpeg, False)

    @unittest.skipUnless(resolve_test_tool(ENV_FFMPEG, "ffmpeg"), "FFmpeg unavailable")
    def test_final_allow_no_audio_cannot_bypass_audio_gate(self):
        with TemporaryDirectory() as tmp:
            project_path = make_integration_project(Path(tmp), montage_status="clean")
            ffmpeg = resolve_test_tool(ENV_FFMPEG, "ffmpeg")
            with self.assertRaises(ValueError) as ctx:
                render_project(project_path, "v1", "final", True, ffmpeg, False)
            self.assertIn("audio", str(ctx.exception).lower())
            self.assertFalse((Path(tmp) / "outputs" / "v1").exists())

    @unittest.skipUnless(resolve_test_tool(ENV_FFMPEG, "ffmpeg"), "FFmpeg unavailable")
    def test_missing_audio_requires_explicit_preview_allow_no_audio(self):
        with TemporaryDirectory() as tmp:
            project_path = make_integration_project(Path(tmp), montage_status="clean")
            project = json.loads(project_path.read_text(encoding="utf-8"))
            project["audio"] = {"path": None, "status": "missing", "confirmed_by": "", "notes": ""}
            project_path.write_text(json.dumps(project, ensure_ascii=False), encoding="utf-8")
            ffmpeg = resolve_test_tool(ENV_FFMPEG, "ffmpeg")
            with self.assertRaises(ValueError) as ctx:
                render_project(project_path, "v1", "preview", False, ffmpeg, False)
            self.assertIn("allow_no_audio", str(ctx.exception))
            self.assertFalse((Path(tmp) / "outputs" / "v1").exists())



    @unittest.skipUnless(resolve_test_tool(ENV_FFMPEG, "ffmpeg"), "FFmpeg unavailable")
    def test_silent_preview_is_explicit_in_stdout_and_qc_report(self):
        with TemporaryDirectory() as tmp:
            project_path = make_integration_project(Path(tmp), montage_status="clean")
            project = json.loads(project_path.read_text(encoding="utf-8"))
            project["audio"] = {"path": None, "status": "missing", "confirmed_by": "", "notes": ""}
            project_path.write_text(json.dumps(project, ensure_ascii=False), encoding="utf-8")
            ffmpeg = resolve_test_tool(ENV_FFMPEG, "ffmpeg")
            output = io.StringIO()
            with redirect_stdout(output):
                rendered = render_project(project_path, "v1", "preview", True, ffmpeg, False)
            self.assertTrue(rendered.is_file())
            self.assertIn("本预览无声", output.getvalue())
            streams = probe_streams(rendered)
            self.assertFalse(any(stream.get("codec_type") == "audio" for stream in streams["streams"]))
            report = (rendered.parent / "qc-preview_v1.txt").read_text(encoding="utf-8")
            self.assertIn("本预览无声", report)

if __name__ == "__main__":
    unittest.main()