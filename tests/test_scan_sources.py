from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest
from PIL import Image

from scripts.scan_sources import scan_sources


class ScanSourcesTests(unittest.TestCase):
    def test_exif_original_wins_and_missing_exif_is_not_guessed(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            exif_path = root / "with_exif.jpg"
            exif = Image.Exif()
            exif[36867] = "2024:03:02 09:10:11"
            exif[306] = "2024:03:03 10:11:12"
            Image.new("RGB", (32, 32), "red").save(exif_path, exif=exif)

            unknown = Image.new("RGB", (32, 32), "blue")
            unknown.save(root / "image_1704067200000.jpg")

            report = scan_sources(root, recursive=False, ffprobe_path=None)
            by_name = {Path(r["relative_path"]).name: r for r in report["records"]}
            self.assertEqual(by_name["with_exif.jpg"]["capture_time"], "2024-03-02T09:10:11")
            self.assertEqual(by_name["with_exif.jpg"]["time_source"], "exif_datetime_original")
            self.assertIsNone(by_name["image_1704067200000.jpg"]["capture_time"])
            self.assertEqual(by_name["image_1704067200000.jpg"]["time_source"], "unknown")
            self.assertTrue(all(r["watermark_status"] == "unknown" for r in report["records"]))
            self.assertIn("sort_reference", by_name["image_1704067200000.jpg"])

    def test_exact_duplicates_are_marked_and_original_remains_readable(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            payload = b"same-image"
            (root / "a.jpg").write_bytes(payload)
            (root / "b.jpg").write_bytes(payload)
            report = scan_sources(root, recursive=False, ffprobe_path=None)
            rows = report["records"]
            self.assertEqual(rows[0]["sha256"], rows[1]["sha256"])
            self.assertEqual(rows[1]["duplicate_of"], rows[0]["id"])
            self.assertEqual((root / "a.jpg").read_bytes(), payload)
            self.assertEqual((root / "b.jpg").read_bytes(), payload)

    def test_exif_digitized_and_datetime_fallback_order(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            digitized = Image.Exif()
            digitized[36868] = "2024:04:05 06:07:08"
            digitized[306] = "2024:04:06 07:08:09"
            Image.new("RGB", (8, 8), "green").save(root / "digitized.jpg", exif=digitized)

            datetime_only = Image.Exif()
            datetime_only[306] = "2024:05:06 07:08:09"
            Image.new("RGB", (8, 8), "white").save(root / "datetime.jpg", exif=datetime_only)

            report = scan_sources(root, recursive=False, ffprobe_path=None)
            by_name = {Path(r["relative_path"]).name: r for r in report["records"]}
            self.assertEqual(by_name["digitized.jpg"]["time_source"], "exif_datetime_digitized")
            self.assertEqual(by_name["datetime.jpg"]["time_source"], "exif_datetime")

    def test_only_well_bounded_filename_dates_are_trusted(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("20240102_120000_event.jpg", "2024-01-02.jpg", "prefix_2024_01_02_extra.jpg"):
                Image.new("RGB", (8, 8), "gray").save(root / name)
            for name in ("image_1704067200000.jpg", "20241342.jpg", "x20240102y.jpg"):
                Image.new("RGB", (8, 8), "black").save(root / name)

            report = scan_sources(root, recursive=False, ffprobe_path=None)
            by_name = {Path(r["relative_path"]).name: r for r in report["records"]}
            self.assertEqual(by_name["20240102_120000_event.jpg"]["time_source"], "filename_timestamp")
            self.assertEqual(by_name["20240102_120000_event.jpg"]["capture_time"], "2024-01-02T12:00:00")
            self.assertEqual(by_name["2024-01-02.jpg"]["capture_time"], "2024-01-02T00:00:00")
            self.assertEqual(by_name["prefix_2024_01_02_extra.jpg"]["capture_time"], "2024-01-02T00:00:00")
            for name in ("image_1704067200000.jpg", "20241342.jpg", "x20240102y.jpg"):
                self.assertIsNone(by_name[name]["capture_time"])
                self.assertEqual(by_name[name]["time_source"], "unknown")

    def test_recursive_flag_controls_subdirectories(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            sub = root / "sub"
            sub.mkdir()
            Image.new("RGB", (8, 8), "red").save(sub / "nested.jpg")
            flat = scan_sources(root, recursive=False, ffprobe_path=None)
            self.assertEqual(flat["records"], [])
            nested = scan_sources(root, recursive=True, ffprobe_path=None)
            self.assertEqual(len(nested["records"]), 1)
            self.assertEqual(nested["records"][0]["relative_path"], "sub/nested.jpg")


if __name__ == "__main__":
    unittest.main()