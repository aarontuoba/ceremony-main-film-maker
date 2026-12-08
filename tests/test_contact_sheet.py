from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest
from contextlib import redirect_stdout
from io import StringIO
from PIL import Image

from scripts.make_contact_sheet import make_contact_sheets
from tests.helpers import make_image, write_index


class ContactSheetTests(unittest.TestCase):
    def test_groups_by_month_and_never_overwrites(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            a = make_image(root / "a.jpg", color="red")
            b = make_image(root / "b.jpg", color="blue")
            records = [
                {"id": "m001", "path": str(a), "capture_time": "2024-01-02T00:00:00", "time_source": "exif_datetime_original"},
                {"id": "m002", "path": str(b), "capture_time": "2024-02-03T00:00:00", "time_source": "filename_timestamp"},
            ]
            index = write_index(root / "index.json", records)
            out = root / "sheets"
            first = make_contact_sheets(index, out, columns=2, cell_width=100, group_by="month")
            self.assertEqual([p.name for p in first], ["contact_2024-01_001.jpg", "contact_2024-02_001.jpg"])
            with self.assertRaises(FileExistsError):
                make_contact_sheets(index, out, columns=2, cell_width=100, group_by="month")

    def test_default_page_limit_is_30_and_unknown_group_is_last(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            records = []
            for number in range(31):
                path = make_image(root / f"jan_{number:02d}.jpg", size=(16, 12))
                records.append({
                    "id": f"m{number + 1:03d}",
                    "path": str(path),
                    "capture_time": f"2024-01-{number % 28 + 1:02d}T00:00:00",
                    "time_source": "exif_datetime_original",
                })
            unknown = make_image(root / "unknown.jpg", size=(16, 12))
            records.append({"id": "m999", "path": str(unknown), "capture_time": None, "time_source": "unknown"})
            index = write_index(root / "index.json", records)
            sheets = make_contact_sheets(index, root / "out", columns=5, cell_width=80, group_by="month")
            self.assertEqual(
                [path.name for path in sheets],
                ["contact_2024-01_001.jpg", "contact_2024-01_002.jpg", "contact_unknown_001.jpg"],
            )

    def test_missing_media_creates_placeholder_and_reports_failure(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            records = [
                {"id": "m001", "path": str(root / "missing.jpg"), "capture_time": None, "time_source": "unknown"}
            ]
            index = write_index(root / "index.json", records)
            output = StringIO()
            with redirect_stdout(output):
                sheets = make_contact_sheets(index, root / "out", columns=1, cell_width=120)
            self.assertEqual([path.name for path in sheets], ["contact_all_001.jpg"])
            self.assertIn("missing.jpg", output.getvalue())
            self.assertTrue(sheets[0].is_file())

    def test_thumbnail_keeps_aspect_ratio_without_stretching(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            wide = make_image(root / "wide.jpg", size=(160, 40), color="orange")
            records = [{"id": "m001", "path": str(wide), "capture_time": None, "time_source": "unknown"}]
            index = write_index(root / "index.json", records)
            sheet_path = make_contact_sheets(index, root / "out", columns=1, cell_width=100)[0]
            with Image.open(sheet_path) as sheet:
                self.assertGreater(sheet.width, 100)
                self.assertGreater(sheet.height, 60)


if __name__ == "__main__":
    unittest.main()