from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Any

try:
    from scripts.ceremony_common import (
        ENV_FFPROBE,
        EXIF_DATETIME,
        EXIF_DATETIME_DIGITIZED,
        EXIF_DATETIME_ORIGINAL,
        EXIF_IFD,
        IMAGE_EXTENSIONS,
        VIDEO_EXTENSIONS,
        _SOURCE_FIELDS,
        assert_new_path,
        extract_filename_datetime,
        guess_kind,
        iso_local,
        parse_capture_datetime,
        probe_video,
        resolve_tool,
        sha256_file,
    )
except ModuleNotFoundError:
    from ceremony_common import (  # type: ignore
        ENV_FFPROBE,
        EXIF_DATETIME,
        EXIF_DATETIME_DIGITIZED,
        EXIF_DATETIME_ORIGINAL,
        EXIF_IFD,
        IMAGE_EXTENSIONS,
        VIDEO_EXTENSIONS,
        _SOURCE_FIELDS,
        assert_new_path,
        extract_filename_datetime,
        guess_kind,
        iso_local,
        parse_capture_datetime,
        probe_video,
        resolve_tool,
        sha256_file,
    )


def _exif_containers(exif: Any) -> list[Any]:
    containers = [exif]
    try:
        containers.append(exif.get_ifd(EXIF_IFD))
    except (AttributeError, KeyError, TypeError, ValueError):
        pass
    return containers


def _first_exif_datetime(exif: Any, tag: int) -> Any:
    for container in _exif_containers(exif):
        try:
            value = container.get(tag)
        except (AttributeError, TypeError, ValueError):
            value = None
        if value:
            return value
    return None


def _inspect_image(path: Path) -> tuple[int | None, int | None, Any, str | None]:
    try:
        from PIL import Image
    except ImportError:
        return None, None, None, "Pillow 不可用"
    try:
        with Image.open(path) as image:
            exif = image.getexif()
            return image.width, image.height, exif, None
    except (OSError, ValueError, TypeError) as exc:
        return None, None, None, f"图片读取失败：{exc}"


def _capture_from_metadata(path: Path, exif: Any, video: dict[str, Any]) -> tuple[str | None, str]:
    if exif is not None:
        candidates = (
            (EXIF_DATETIME_ORIGINAL, "exif_datetime_original"),
            (EXIF_DATETIME_DIGITIZED, "exif_datetime_digitized"),
            (EXIF_DATETIME, "exif_datetime"),
        )
        for tag, source in candidates:
            parsed = parse_capture_datetime(_first_exif_datetime(exif, tag))
            if parsed is not None:
                return parsed.isoformat(timespec="seconds"), source

    parsed = parse_capture_datetime(video.get("creation_time"))
    if parsed is not None:
        return parsed.isoformat(timespec="seconds"), "ffprobe_creation_time"

    parsed = extract_filename_datetime(path.name)
    if parsed is not None:
        return parsed.isoformat(timespec="seconds"), "filename_timestamp"
    return None, "unknown"


def scan_sources(root: Path, recursive: bool = False, ffprobe_path: str | None = None) -> dict[str, Any]:
    """Scan supported media read-only and return a deterministic source index."""
    root = Path(root).expanduser().resolve()
    if not root.is_dir():
        raise NotADirectoryError(f"素材目录不存在：{root}")

    iterator = root.rglob("*") if recursive else root.iterdir()
    files = sorted(
        (path for path in iterator if path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS | VIDEO_EXTENSIONS),
        key=lambda path: path.relative_to(root).as_posix().casefold(),
    )
    resolved_ffprobe = resolve_tool(ffprobe_path, ENV_FFPROBE, "ffprobe") if any(
        guess_kind(path) == "video" for path in files
    ) else None

    records: list[dict[str, Any]] = []
    seen_hashes: dict[str, str] = {}
    for number, path in enumerate(files, start=1):
        kind = guess_kind(path)
        stat = path.stat()
        errors: list[str] = []
        try:
            digest = sha256_file(path)
        except OSError as exc:
            digest = None
            errors.append(f"哈希读取失败：{exc}")

        width = height = duration = None
        exif = None
        video: dict[str, Any] = {}
        if kind == "image":
            width, height, exif, image_error = _inspect_image(path)
            if image_error:
                errors.append(image_error)
        elif kind == "video":
            video = probe_video(path, resolved_ffprobe)
            width = video.get("width")
            height = video.get("height")
            duration = video.get("duration")
            if video.get("error"):
                errors.append(str(video["error"]))

        capture_time, time_source = _capture_from_metadata(path, exif, video)
        duplicate_of = None
        if digest:
            duplicate_of = seen_hashes.get(digest)
            seen_hashes.setdefault(digest, f"m{number:03d}")

        records.append({
            "id": f"m{number:03d}",
            "path": str(path),
            "relative_path": path.relative_to(root).as_posix(),
            "kind": kind,
            "size": stat.st_size,
            "sha256": digest,
            "capture_time": capture_time,
            "time_source": time_source,
            "watermark_status": "unknown",
            "width": width,
            "height": height,
            "duration": duration,
            "error": "; ".join(errors) if errors else None,
            "duplicate_of": duplicate_of,
            "sort_reference": {
                "created_at": iso_local(stat.st_ctime),
                "modified_at": iso_local(stat.st_mtime),
                "usage": "sort_reference_only",
            },
        })

    duplicate_groups: dict[str, list[str]] = {}
    for record in records:
        digest = record.get("sha256")
        if digest:
            duplicate_groups.setdefault(digest, []).append(record["id"])
    duplicate_groups = {key: value for key, value in duplicate_groups.items() if len(value) > 1}

    return {
        "schema_version": 1,
        "source_root": str(root),
        "recursive": recursive,
        "records": records,
        "duplicate_groups": [
            {"sha256": digest, "media_ids": ids}
            for digest, ids in duplicate_groups.items()
        ],
    }


def _write_csv(path: Path, records: list[dict[str, Any]]) -> None:
    assert_new_path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(_SOURCE_FIELDS), extrasaction="ignore", lineterminator="\n")
        writer.writeheader()
        for record in records:
            row = dict(record)
            row["sort_reference"] = json.dumps(row.get("sort_reference"), ensure_ascii=False)
            writer.writerow(row)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="只读扫描图片/视频并记录日期来源与精确重复")
    parser.add_argument("source", nargs="?", help="素材目录")
    parser.add_argument("--source", dest="source_option", help="素材目录（替代位置参数）")
    parser.add_argument("--recursive", action="store_true", help="递归扫描子目录")
    parser.add_argument("--json", "--index", dest="json_path", default="source-index.json", help="输出的 JSON 索引")
    parser.add_argument("--csv", dest="csv_path", help="可选的 CSV 索引")
    parser.add_argument("--ffprobe", dest="ffprobe_path", help="ffprobe 可执行文件路径")
    args = parser.parse_args(argv)

    source_text = args.source_option or args.source
    if not source_text:
        parser.print_usage(sys.stderr)
        return 2
    try:
        report = scan_sources(Path(source_text), recursive=args.recursive, ffprobe_path=args.ffprobe_path)
        json_path = Path(args.json_path)
        csv_path = Path(args.csv_path) if args.csv_path else None
        assert_new_path(json_path)
        if csv_path is not None:
            assert_new_path(csv_path)
        json_path.parent.mkdir(parents=True, exist_ok=True)
        json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        if csv_path is not None:
            _write_csv(csv_path, report["records"])
        unknown = sum(record["time_source"] == "unknown" for record in report["records"])
        duplicates = sum(record["duplicate_of"] is not None for record in report["records"])
        print(
            f"已扫描 {len(report['records'])} 个素材；日期未知 {unknown}；重复副本 {duplicates}；"
            f"输出 {json_path}"
        )
        if args.csv_path:
            print(f"CSV：{args.csv_path}")
        return 0
    except (OSError, ValueError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())