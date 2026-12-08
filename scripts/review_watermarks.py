from __future__ import annotations

import argparse
import csv
import json
import os
import re
import subprocess
import sys
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont, ImageOps

try:
    from scripts.ceremony_common import (
        ENV_FFMPEG,
        ENV_FFPROBE,
        VIDEO_EXTENSIONS,
        assert_new_path,
        guess_kind,
        load_source_index,
        probe_video,
        resolve_tool,
    )
except ModuleNotFoundError:
    from ceremony_common import (  # type: ignore
        ENV_FFMPEG,
        ENV_FFPROBE,
        VIDEO_EXTENSIONS,
        assert_new_path,
        guess_kind,
        load_source_index,
        probe_video,
        resolve_tool,
    )

FIELDNAMES = (
    "media_id", "path", "kind", "usage", "auto_result", "suspected_regions", "sample_paths",
    "human_decision", "approval_type", "confirmed_by", "confirmed_at", "notes",
    "preserve_original_watermark",
)
FILENAME_KEYWORDS = (
    "预览", "样片", "试用", "水印", "抖音", "快手", "小红书", "剪映", "视频号", "哔哩", "平台",
    "preview", "sample", "trial", "watermark", "tiktok", "douyin", "kuaishou", "xiaohongshu",
    "capcut", "bilibili", "export",
)
VALID_DECISIONS = {"clean", "flagged", "replacement_needed"}


def _font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for candidate in (
        "C:/Windows/Fonts/msyh.ttc",
        "C:/Windows/Fonts/simhei.ttf",
        "C:/Windows/Fonts/simsun.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
        "/System/Library/Fonts/PingFang.ttc",
        "DejaVuSans.ttf",
    ):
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


def _media_path(record: dict[str, Any], index_path: Path) -> Path:
    value = str(record.get("path") or "")
    path = Path(value)
    if not path.is_absolute() and value:
        path = index_path.parent / path
    return path


def _safe_id(media_id: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "_", media_id).strip("._")
    return cleaned or "media"


def _has_filename_keyword(path: Path) -> bool:
    name = path.name.casefold()
    return any(keyword.casefold() in name for keyword in FILENAME_KEYWORDS)


def _image_sample(source: Path, target: Path) -> None:
    with Image.open(source) as image:
        image = ImageOps.exif_transpose(image)
        if image.mode in ("RGBA", "LA"):
            background = Image.new("RGB", image.size, "white")
            background.paste(image, mask=image.getchannel("A"))
            image = background
        else:
            image = image.convert("RGB")
        image.thumbnail((360, 270), Image.Resampling.LANCZOS)
        image.save(target, format="JPEG", quality=90, optimize=True)


def _sample_times(duration: float) -> list[tuple[float, bool]]:
    if duration <= 0:
        return []
    if duration < 1.0:
        return [(0.0, False), (max(0.0, duration - 0.001), True)]
    return [(round(duration * fraction, 3), False) for fraction in (0.0, 0.25, 0.5, 0.75, 0.95)]


def _extract_video_sample(
    source: Path, target: Path, seconds: float, ffmpeg_path: str | None, from_end: bool = False
) -> None:
    if not ffmpeg_path:
        raise RuntimeError("ffmpeg 不可用")
    seek_args = ["-sseof", "-0.05"] if from_end else ["-ss", f"{seconds:.3f}"]
    command = [
        ffmpeg_path,
        "-hide_banner",
        "-loglevel", "error",
        *seek_args,
        "-i", str(source),
        "-frames:v", "1",
        "-vf", "scale=360:270:force_original_aspect_ratio=decrease,pad=360:270:(ow-iw)/2:(oh-ih)/2:color=white,format=yuvj420p",
        "-q:v", "2",
        "-y", str(target),
    ]
    completed = subprocess.run(command, capture_output=True, text=True, timeout=60, check=False)
    if completed.returncode != 0 or not target.is_file():
        detail = (completed.stderr or completed.stdout or "未知错误").strip()
        raise RuntimeError(f"视频抽帧失败：{detail[:400]}")


def _duration_for_record(record: dict[str, Any], path: Path, ffprobe_path: str | None) -> float | None:
    value = record.get("duration")
    try:
        duration = float(value) if value is not None else None
    except (TypeError, ValueError):
        duration = None
    if duration is not None and duration > 0:
        return duration
    probed = probe_video(path, ffprobe_path)
    probed_duration = probed.get("duration")
    try:
        return float(probed_duration) if probed_duration is not None else None
    except (TypeError, ValueError):
        return None


def _review_contact_sheet(entries: list[dict[str, str]], target: Path) -> None:
    columns = 5
    cell_width = 220
    thumb_height = 156
    label_height = 54
    margin = 12
    header_height = 38
    rows = max(1, (len(entries) + columns - 1) // columns)
    sheet = Image.new(
        "RGB",
        (columns * cell_width + margin * 2, header_height + rows * (thumb_height + label_height) + margin * 2),
        "#f4f0ea",
    )
    draw = ImageDraw.Draw(sheet)
    header_font = _font(15)
    label_font = _font(10)
    draw.text((margin, 8), "watermark review samples | human approval required", fill="#2c2925", font=header_font)
    if not entries:
        draw.text((margin, header_height + 20), "No samples available; inspect source files manually.", fill="#9a3028", font=header_font)

    for index, entry in enumerate(entries):
        row, column = divmod(index, columns)
        left = margin + column * cell_width
        top = header_height + margin + row * (thumb_height + label_height)
        image_box = (left + 5, top + 5, left + cell_width - 5, top + thumb_height - 5)
        draw.rectangle((left, top, left + cell_width, top + thumb_height + label_height), fill="white", outline="#b8aea2")
        try:
            sample_path = Path(entry["path"])
            with Image.open(sample_path) as sample:
                sample = sample.convert("RGB")
                display = ImageOps.contain(
                    sample,
                    (image_box[2] - image_box[0], image_box[3] - image_box[1]),
                    method=Image.Resampling.LANCZOS,
                )
            x = image_box[0] + (image_box[2] - image_box[0] - display.width) // 2
            y = image_box[1] + (image_box[3] - image_box[1] - display.height) // 2
            sheet.paste(display, (x, y))
        except (OSError, ValueError, TypeError, Image.UnidentifiedImageError):
            draw.rectangle(image_box, fill="#eee8e1")
            draw.text((image_box[0] + 6, image_box[1] + 6), "sample unavailable", fill="#9a3028", font=label_font)

        _label = _fit_text(draw, entry["label"], label_font, cell_width - 12)
        draw.text((left + 6, top + thumb_height + 7), _label, fill="#37322d", font=label_font)
        draw.text((left + 6, top + thumb_height + 24), "HUMAN DECISION: unknown", fill="#9a3028", font=label_font)

    sheet.save(target, format="JPEG", quality=92, optimize=True, progressive=True)


def _write_rows(path: Path, rows: list[dict[str, Any]], fieldnames: tuple[str, ...]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(fieldnames), extrasaction="ignore", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def _read_rows(path: Path) -> tuple[list[dict[str, str]], tuple[str, ...]]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            raise ValueError(f"CSV 缺少表头：{path}")
        rows = list(reader)
        return rows, tuple(reader.fieldnames)


def _atomic_write_rows(path: Path, rows: list[dict[str, str]], fieldnames: tuple[str, ...]) -> None:
    temp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        _write_rows(temp, rows, fieldnames)
        os.replace(temp, path)
    finally:
        if temp.exists():
            temp.unlink()


def _selected_rows(rows: list[dict[str, str]], media_ids: list[str]) -> list[dict[str, str]]:
    requested = [str(media_id).strip() for media_id in media_ids if str(media_id).strip()]
    if not requested:
        raise ValueError("至少需要一个 media_id")
    ids = {row.get("media_id") for row in rows}
    missing = sorted(set(requested) - ids)
    if missing:
        raise ValueError(f"CSV 中不存在这些 media_id：{', '.join(missing)}")
    selected = set(requested)
    return [row for row in rows if row.get("media_id") in selected]


def set_decision(
    csv_path: Path,
    media_ids: list[str],
    decision: str,
    user_approved: bool,
    approval_type: str,
    confirmed_by: str,
    note: str,
) -> int:
    """Record a human watermark decision; automatic code can never pass user_approved."""
    if decision not in VALID_DECISIONS:
        raise ValueError(f"无效的水印决策：{decision}")
    if not user_approved:
        raise PermissionError("写入人工水印结论必须显式提供 --user-approved")
    if not confirmed_by.strip():
        raise ValueError("confirmed_by 不能为空")
    if approval_type not in ("", "single", "batch"):
        raise ValueError("approval_type 只支持 single 或 batch")
    if decision == "clean" and approval_type not in ("single", "batch"):
        raise ValueError("clean 必须明确 approval_type=single 或 batch")

    path = Path(csv_path)
    rows, fieldnames = _read_rows(path)
    selected = _selected_rows(rows, media_ids)
    confirmed_at = datetime.now().astimezone().isoformat(timespec="seconds")
    for row in selected:
        row["human_decision"] = decision
        row["approval_type"] = approval_type
        row["confirmed_by"] = confirmed_by
        row["confirmed_at"] = confirmed_at
        row["notes"] = note
        if decision == "clean":
            row["preserve_original_watermark"] = "no"
    _atomic_write_rows(path, rows, fieldnames)
    return len(selected)


def accept_still_watermark(
    csv_path: Path,
    media_ids: list[str],
    confirmed_by: str,
    note: str,
    user_approved: bool,
) -> int:
    """Accept an original watermarked still without changing its usage or claiming clean."""
    if not user_approved:
        raise PermissionError("接受原水印仍图必须显式提供 --user-approved")
    if not confirmed_by.strip():
        raise ValueError("confirmed_by 不能为空")
    path = Path(csv_path)
    rows, fieldnames = _read_rows(path)
    selected = _selected_rows(rows, media_ids)
    non_images = [row.get("media_id") for row in selected if row.get("kind") != "image"]
    if non_images:
        raise ValueError(f"accept-still-watermark 只允许图片：{', '.join(non_images)}")
    approval_type = "batch" if len(selected) > 1 else "single"
    confirmed_at = datetime.now().astimezone().isoformat(timespec="seconds")
    for row in selected:
        row["human_decision"] = "flagged"
        row["approval_type"] = approval_type
        row["confirmed_by"] = confirmed_by
        row["confirmed_at"] = confirmed_at
        row["notes"] = note
        row["preserve_original_watermark"] = "yes"
    _atomic_write_rows(path, rows, fieldnames)
    return len(selected)


def create_watermark_review(
    index_path: Path,
    work_dir: Path,
    ffmpeg_path: str | None,
    ffprobe_path: str | None,
) -> tuple[Path, Path, Path]:
    """Create unknown-state CSV, media samples and a review contact sheet."""
    index_path = Path(index_path)
    work_dir = Path(work_dir)
    payload = load_source_index(index_path)
    records = [record for record in payload["records"] if isinstance(record, dict)]
    csv_path = work_dir / "watermark-review.csv"
    contact_sheet_path = work_dir / "watermark-contact-sheet.jpg"
    samples_dir = work_dir / "samples"
    for target in (csv_path, contact_sheet_path, samples_dir):
        assert_new_path(target)
    work_dir.mkdir(parents=True, exist_ok=True)
    samples_dir.mkdir()

    resolved_ffmpeg = resolve_tool(ffmpeg_path, ENV_FFMPEG, "ffmpeg")
    resolved_ffprobe = resolve_tool(ffprobe_path, ENV_FFPROBE, "ffprobe")
    rows: list[dict[str, Any]] = []
    contact_entries: list[dict[str, str]] = []
    failures: list[str] = []

    for number, record in enumerate(records, start=1):
        media_id = str(record.get("id") or f"m{number:03d}")
        source_path = _media_path(record, index_path)
        kind = str(record.get("kind") or guess_kind(source_path))
        keyword = _has_filename_keyword(source_path)
        sample_paths: list[str] = []
        sample_error: str | None = None

        if kind == "image" and source_path.is_file():
            sample_path = samples_dir / f"{_safe_id(media_id)}_thumb.jpg"
            try:
                _image_sample(source_path, sample_path)
                sample_paths.append(str(sample_path))
            except (OSError, ValueError, TypeError, Image.UnidentifiedImageError) as exc:
                sample_error = f"图片缩略图失败：{exc}"
        elif kind == "video" and source_path.is_file():
            duration = _duration_for_record(record, source_path, resolved_ffprobe)
            if duration is None:
                sample_error = "视频时长未知，无法确定抽样点"
            else:
                for sample_number, (seconds, from_end) in enumerate(_sample_times(duration), start=1):
                    sample_path = samples_dir / f"{_safe_id(media_id)}_{sample_number:02d}_{seconds:.3f}.jpg"
                    try:
                        _extract_video_sample(source_path, sample_path, seconds, resolved_ffmpeg, from_end=from_end)
                        sample_paths.append(str(sample_path))
                    except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
                        sample_error = str(exc)
                        break
        elif not source_path.is_file():
            sample_error = "源文件不存在"
        else:
            sample_error = "不支持的素材类型，需人工查看原文件"

        if sample_error:
            failures.append(f"{media_id}: {sample_error}")
        if sample_paths:
            for sample_path in sample_paths:
                contact_entries.append({"path": sample_path, "label": f"{media_id} | {source_path.name}"})
        else:
            contact_entries.append({"path": "", "label": f"{media_id} | {source_path.name} | no sample"})

        rows.append({
            "media_id": media_id,
            "path": str(source_path) if str(source_path) else "",
            "kind": kind,
            "usage": "unassigned",
            "auto_result": "filename_keyword" if keyword else "manual_sample_required",
            "suspected_regions": "filename" if keyword else "none",
            "sample_paths": ";".join(sample_paths),
            "human_decision": "unknown",
            "approval_type": "",
            "confirmed_by": "",
            "confirmed_at": "",
            "notes": "",
            "preserve_original_watermark": "no",
        })

    _write_rows(csv_path, rows, FIELDNAMES)
    _review_contact_sheet(contact_entries, contact_sheet_path)

    print(f"水印确认表：{csv_path}")
    print(f"水印联系表：{contact_sheet_path}")
    print(f"抽样目录：{samples_dir}")
    print("所有文件仍为 human_decision=unknown；自动检查不会授予 clean。")
    if failures:
        print("以下素材需要人工重点查看：")
        for failure in failures:
            print(f"- {failure}")
    return csv_path, contact_sheet_path, samples_dir


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="人工水印抽样与确认门禁")
    subparsers = parser.add_subparsers(dest="command", required=True)

    create = subparsers.add_parser("create", help="生成 unknown 状态的水印抽样和联系表")
    create.add_argument("--index", required=True)
    create.add_argument("--work-dir", required=True)
    create.add_argument("--ffmpeg")
    create.add_argument("--ffprobe")

    set_parser = subparsers.add_parser("set", help="写入人工水印结论")
    set_parser.add_argument("--csv", required=True)
    set_parser.add_argument("--media-id", nargs="+", required=True)
    set_parser.add_argument("--decision", choices=sorted(VALID_DECISIONS), required=True)
    set_parser.add_argument("--approval-type", choices=("single", "batch"), default="")
    set_parser.add_argument("--confirmed-by", required=True)
    set_parser.add_argument("--note", default="")
    set_parser.add_argument("--user-approved", action="store_true")

    accept = subparsers.add_parser("accept-still-watermark", help="仅接受仍图中的原始水印")
    accept.add_argument("--csv", required=True)
    accept.add_argument("--media-id", nargs="+", required=True)
    accept.add_argument("--confirmed-by", required=True)
    accept.add_argument("--note", default="")
    accept.add_argument("--user-approved", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 2

    if args.command in {"set", "accept-still-watermark"} and not args.user_approved:
        print("错误：写入人工水印结论必须提供 --user-approved", file=sys.stderr)
        return 2
    if args.command == "set" and args.decision == "clean" and not args.approval_type:
        print("错误：clean 必须提供 --approval-type single 或 batch", file=sys.stderr)
        return 2

    try:
        if args.command == "create":
            create_watermark_review(Path(args.index), Path(args.work_dir), args.ffmpeg, args.ffprobe)
        elif args.command == "set":
            changed = set_decision(
                Path(args.csv), args.media_id, args.decision, args.user_approved,
                args.approval_type, args.confirmed_by, args.note,
            )
            print(f"已更新 {changed} 条水印结论")
        else:
            changed = accept_still_watermark(
                Path(args.csv), args.media_id, args.confirmed_by, args.note, args.user_approved
            )
            print(f"已接受 {changed} 张带原水印仍图")
        return 0
    except (OSError, ValueError, PermissionError, RuntimeError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())