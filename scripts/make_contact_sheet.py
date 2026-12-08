from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont, ImageOps

try:
    from scripts.ceremony_common import assert_new_path, load_source_index, media_sort_key, parse_capture_datetime
except ModuleNotFoundError:
    from ceremony_common import assert_new_path, load_source_index, media_sort_key, parse_capture_datetime  # type: ignore

PAGE_SIZE = 30
_MARGIN = 12
_HEADER_HEIGHT = 38


def _font_candidates() -> tuple[str, ...]:
    return (
        "C:/Windows/Fonts/msyh.ttc",
        "C:/Windows/Fonts/simhei.ttf",
        "C:/Windows/Fonts/simsun.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
        "/System/Library/Fonts/PingFang.ttc",
        "DejaVuSans.ttf",
    )


def _font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for candidate in _font_candidates():
        try:
            return ImageFont.truetype(candidate, max(9, size))
        except OSError:
            continue
    return ImageFont.load_default()


def _fit_text(draw: ImageDraw.ImageDraw, value: str, font: Any, max_width: int) -> str:
    value = str(value)
    if draw.textlength(value, font=font) <= max_width:
        return value
    suffix = "..."
    while value and draw.textlength(value + suffix, font=font) > max_width:
        value = value[:-1]
    return value + suffix if value else suffix


def _month_group(record: dict[str, Any]) -> str:
    capture = record.get("capture_time")
    parsed = parse_capture_datetime(capture) if capture else None
    return parsed.strftime("%Y-%m") if parsed else "unknown"


def _groups(records: list[dict[str, Any]], group_by: str) -> list[tuple[str, list[dict[str, Any]]]]:
    if group_by == "none":
        return [("all", sorted(records, key=media_sort_key))]
    if group_by != "month":
        raise ValueError("group_by 只支持 none 或 month")
    grouped: dict[str, list[dict[str, Any]]] = {}
    for record in records:
        grouped.setdefault(_month_group(record), []).append(record)
    ordered_names = sorted((name for name in grouped if name != "unknown"))
    if "unknown" in grouped:
        ordered_names.append("unknown")
    return [(name, sorted(grouped[name], key=media_sort_key)) for name in ordered_names]


def _planned_outputs(output_dir: Path, groups: list[tuple[str, list[dict[str, Any]]]]) -> list[tuple[Path, str, list[dict[str, Any]]]]:
    plans: list[tuple[Path, str, list[dict[str, Any]]]] = []
    for group_name, records in groups:
        page_count = math.ceil(len(records) / PAGE_SIZE)
        for page in range(1, page_count + 1):
            batch = records[(page - 1) * PAGE_SIZE:page * PAGE_SIZE]
            path = output_dir / f"contact_{group_name}_{page:03d}.jpg"
            plans.append((path, group_name, batch))
    return plans


def _render_page(path: Path, group_name: str, records: list[dict[str, Any]], columns: int, cell_width: int) -> None:
    thumbnail_height = max(60, int(cell_width * 0.70))
    label_height = max(62, int(cell_width * 0.33))
    cell_height = thumbnail_height + label_height
    rows = max(1, math.ceil(len(records) / columns))
    sheet = Image.new(
        "RGB",
        (columns * cell_width + _MARGIN * 2, _HEADER_HEIGHT + rows * cell_height + _MARGIN * 2),
        "#f2eee7",
    )
    draw = ImageDraw.Draw(sheet)
    header_font = _font(max(12, min(20, cell_width // 16)))
    label_font = _font(max(9, min(15, cell_width // 21)))
    title = f"contact_{group_name} | {len(records)} item(s) | page items are kept in timeline order"
    draw.text((_MARGIN, 9), _fit_text(draw, title, header_font, sheet.width - _MARGIN * 2), fill="#2f2924", font=header_font)

    for index, record in enumerate(records):
        row, column = divmod(index, columns)
        left = _MARGIN + column * cell_width
        top = _HEADER_HEIGHT + _MARGIN + row * cell_height
        right = left + cell_width
        bottom = top + cell_height
        draw.rectangle((left, top, right, bottom), fill="#ffffff", outline="#b9afa3", width=1)

        image_box = (left + 5, top + 5, right - 5, top + thumbnail_height - 5)
        image_path_text = record.get("path") or ""
        image_path = Path(image_path_text) if image_path_text else None
        media_id = str(record.get("id") or "?")
        filename = Path(image_path_text).name if image_path_text else "missing path"
        capture = record.get("capture_time") or "unknown"
        source = record.get("time_source") or "unknown"
        try:
            if image_path is None:
                raise OSError("missing path")
            with Image.open(image_path) as source_image:
                source_image = ImageOps.exif_transpose(source_image).convert("RGB")
                display = ImageOps.contain(
                    source_image,
                    (max(1, image_box[2] - image_box[0]), max(1, image_box[3] - image_box[1])),
                    method=Image.Resampling.LANCZOS,
                )
            x = image_box[0] + (image_box[2] - image_box[0] - display.width) // 2
            y = image_box[1] + (image_box[3] - image_box[1] - display.height) // 2
            sheet.paste(display, (x, y))
        except (OSError, ValueError, TypeError, Image.UnidentifiedImageError) as exc:
            draw.rectangle(image_box, fill="#eee9e3")
            placeholder_font = _font(max(10, cell_width // 18))
            draw.text(
                (image_box[0] + 5, image_box[1] + 5),
                f"无法读取\n{exc}",
                fill="#9a3028",
                font=placeholder_font,
                spacing=3,
            )
            print(f"联系表占位：{image_path_text} ({exc})")

        label_top = top + thumbnail_height + 2
        available = cell_width - 12
        lines = (
            f"[{media_id}] {_fit_text(draw, filename, label_font, available)}",
            _fit_text(draw, str(capture), label_font, available),
            _fit_text(draw, str(source), label_font, available),
        )
        line_height = max(13, label_height // 3)
        for line_number, line in enumerate(lines):
            draw.text((left + 6, label_top + line_number * line_height), line, fill="#34302c", font=label_font)

    path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(path, format="JPEG", quality=92, optimize=True, progressive=True)


def make_contact_sheets(
    index_path: Path,
    output_dir: Path,
    columns: int = 5,
    cell_width: int = 300,
    group_by: str = "none",
) -> list[Path]:
    """Create paginated review sheets without overwriting any existing output."""
    if columns < 1:
        raise ValueError("columns 必须大于 0")
    if cell_width < 64:
        raise ValueError("cell_width 至少为 64")
    payload = load_source_index(Path(index_path))
    records = [record for record in payload["records"] if isinstance(record, dict)]
    if not records:
        return []

    output_dir = Path(output_dir)
    groups = _groups(records, group_by)
    plans = _planned_outputs(output_dir, groups)
    for path, _, _ in plans:
        assert_new_path(path)

    output_paths: list[Path] = []
    for path, group_name, batch in plans:
        _render_page(path, group_name, batch, columns=columns, cell_width=cell_width)
        output_paths.append(path)
        print(f"已生成联系表：{path}")
    return output_paths


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="按时间/月份生成选片联系表，每页最多 30 个素材")
    parser.add_argument("--index", required=True, help="source-index.json")
    parser.add_argument("--output-dir", required=True, help="联系表输出目录")
    parser.add_argument("--columns", type=int, default=5)
    parser.add_argument("--cell-width", type=int, default=300)
    parser.add_argument("--group-by", choices=("none", "month"), default="none")
    args = parser.parse_args(argv)
    try:
        paths = make_contact_sheets(
            Path(args.index), Path(args.output_dir), args.columns, args.cell_width, args.group_by
        )
        print(f"完成：{len(paths)} 张联系表")
        return 0
    except (OSError, ValueError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())