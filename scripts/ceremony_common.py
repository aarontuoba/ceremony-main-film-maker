from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

ENV_FFMPEG = ("CEREMONY_MAIN_FILM_FFMPEG", "HYPERFRAMES_FFMPEG_PATH")
ENV_FFPROBE = ("CEREMONY_MAIN_FILM_FFPROBE", "HYPERFRAMES_FFPROBE_PATH")

IMAGE_EXTENSIONS = {
    ".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif", ".tif", ".tiff", ".heic", ".heif",
}
VIDEO_EXTENSIONS = {
    ".mp4", ".mov", ".m4v", ".mkv", ".avi", ".webm", ".wmv", ".mts", ".m2ts", ".mpg", ".mpeg",
}

EXIF_DATETIME_ORIGINAL = 36867
EXIF_DATETIME_DIGITIZED = 36868
EXIF_DATETIME = 306
EXIF_IFD = 0x8769

_SOURCE_FIELDS = (
    "id", "path", "relative_path", "kind", "size", "sha256", "capture_time",
    "time_source", "watermark_status", "width", "height", "duration", "error",
    "duplicate_of", "sort_reference",
)


def resolve_tool(explicit: str | None, env_names: tuple[str, ...], executable: str) -> str | None:
    """Resolve an explicit/env tool path, then fall back to PATH."""
    candidate = explicit or next((os.environ.get(key) for key in env_names if os.environ.get(key)), None)
    if candidate:
        expanded = Path(candidate).expanduser()
        if expanded.is_file():
            return str(expanded)
    return shutil.which(executable)


def _to_naive_utc(value: datetime) -> datetime | None:
    if value.year < 1970 or value.year > 2100:
        return None
    if value.tzinfo is not None:
        value = value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def parse_capture_datetime(value: object) -> datetime | None:
    """Parse supported capture timestamps without inventing missing parts."""
    if value is None:
        return None
    if isinstance(value, bytes):
        value = value.decode("utf-8", errors="ignore")
    if isinstance(value, datetime):
        return _to_naive_utc(value)
    text = str(value).replace("\x00", "").strip()
    if not text:
        return None

    month_formats = (
        "%Y:%m:%d %H:%M:%S",
        "%Y-%m-%d %H:%M:%S",
        "%Y:%m:%d",
        "%Y-%m-%d",
        "%Y%m%d_%H%M%S",
        "%Y_%m_%d_%H%M%S",
        "%Y%m%d",
    )
    for fmt in month_formats:
        try:
            parsed = datetime.strptime(text[:len(datetime.now().strftime(fmt))], fmt)
            return _to_naive_utc(parsed)
        except ValueError:
            continue

    normalized = text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    return _to_naive_utc(parsed)


def extract_filename_datetime(filename: str) -> datetime | None:
    """Return a date only from a bounded, complete filename timestamp token."""
    stem = Path(filename).stem
    patterns = (
        r"(?<![A-Za-z0-9])(?P<date>\d{8})_(?P<time>\d{6})(?![0-9])",
        r"(?<![A-Za-z0-9])(?P<date>\d{4}-\d{2}-\d{2})(?![A-Za-z0-9])",
        r"(?<![A-Za-z0-9])(?P<date>\d{4}_\d{2}_\d{2})(?:_(?P<time>\d{6}))?(?![0-9])",
        r"(?<![A-Za-z0-9])(?P<date>\d{8})(?![0-9])",
    )
    for pattern in patterns:
        match = re.search(pattern, stem)
        if not match:
            continue
        candidate = match.group("date")
        if match.groupdict().get("time"):
            candidate += "_" + match.group("time")
        if candidate.count("_") == 2 and len(candidate) == 10:
            candidate += "_000000"
        parsed = parse_capture_datetime(candidate)
        if parsed is not None:
            return parsed
    return None


def assert_new_path(path: Path) -> None:
    if path.exists():
        raise FileExistsError(f"输出已存在，不覆盖：{path}")


def guess_kind(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in IMAGE_EXTENSIONS:
        return "image"
    if suffix in VIDEO_EXTENSIONS:
        return "video"
    return "other"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def iso_local(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp).astimezone().isoformat(timespec="seconds")


def load_source_index(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("records"), list):
        raise ValueError(f"无效的 source-index.json：{path}")
    return payload


def media_sort_key(record: dict[str, Any]) -> tuple[Any, ...]:
    capture = record.get("capture_time")
    parsed = parse_capture_datetime(capture) if capture else None
    return (
        parsed is None,
        parsed.timestamp() if parsed else float("inf"),
        str(record.get("relative_path") or record.get("path") or "").casefold(),
        str(record.get("id") or "").casefold(),
    )


def probe_video(path: Path, ffprobe_path: str | None, timeout: int = 30) -> dict[str, Any]:
    """Read dimensions/duration/tags from ffprobe without modifying the source."""
    if not ffprobe_path:
        return {"error": "ffprobe 不可用"}
    command = [
        ffprobe_path, "-v", "error", "-show_entries",
        "format=duration:format_tags=creation_time:stream=width,height,duration",
        "-of", "json", str(path),
    ]
    try:
        completed = subprocess.run(command, capture_output=True, text=True, timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"error": f"ffprobe 失败：{exc}"}
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "未知错误").strip()
        return {"error": f"ffprobe 失败：{detail[:500]}"}
    try:
        payload = json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        return {"error": f"ffprobe 返回无效 JSON：{exc}"}

    streams = payload.get("streams") or []
    stream = next((item for item in streams if item.get("width") and item.get("height")), {})
    format_info = payload.get("format") or {}
    creation_time = (format_info.get("tags") or {}).get("creation_time")
    duration_value = format_info.get("duration") or stream.get("duration")
    try:
        duration = float(duration_value) if duration_value is not None else None
    except (TypeError, ValueError):
        duration = None
    return {
        "width": stream.get("width"),
        "height": stream.get("height"),
        "duration": duration,
        "creation_time": creation_time,
        "error": None,
    }