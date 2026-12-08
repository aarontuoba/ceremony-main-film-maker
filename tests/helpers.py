from __future__ import annotations

import csv
import json
import os
import shutil
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from PIL import Image

ENV_FFMPEG = ("CEREMONY_MAIN_FILM_FFMPEG", "HYPERFRAMES_FFMPEG_PATH")
ENV_FFPROBE = ("CEREMONY_MAIN_FILM_FFPROBE", "HYPERFRAMES_FFPROBE_PATH")


def resolve_test_tool(env_names: tuple[str, ...], executable: str) -> str | None:
    candidate = next((os.environ.get(name) for name in env_names if os.environ.get(name)), None)
    if candidate and Path(candidate).expanduser().is_file():
        return str(Path(candidate).expanduser())
    return shutil.which(executable)


def _run(command: list[str]) -> None:
    result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    if result.returncode != 0:
        raise RuntimeError((result.stderr or result.stdout or "command failed")[:700])


def _ffmpeg_and_probe() -> tuple[str, str]:
    ffmpeg = resolve_test_tool(ENV_FFMPEG, "ffmpeg")
    ffprobe = resolve_test_tool(ENV_FFPROBE, "ffprobe")
    if not ffmpeg or not ffprobe:
        raise RuntimeError("FFmpeg/ffprobe unavailable")
    return ffmpeg, ffprobe


def _write_review(path: Path, rows: list[dict[str, str]]) -> None:
    fields = [
        "media_id", "path", "kind", "usage", "auto_result", "suspected_regions",
        "sample_paths", "human_decision", "approval_type", "confirmed_by",
        "confirmed_at", "notes", "preserve_original_watermark",
    ]
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in fields})


def _clean_row(media_id: str, path: Path, kind: str, usage: str) -> dict[str, str]:
    return {
        "media_id": media_id, "path": str(path), "kind": kind, "usage": usage,
        "auto_result": "none", "suspected_regions": "none", "sample_paths": f"work/{media_id}.jpg",
        "human_decision": "clean", "approval_type": "single", "confirmed_by": "示例用户",
        "confirmed_at": "2026-12-08T10:00:00", "notes": "示例测试确认",
        "preserve_original_watermark": "no",
    }
def probe_duration(path: Path) -> float:
    _, ffprobe = _ffmpeg_and_probe()
    result = subprocess.run(
        [ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(path)],
        capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip())
    return float(result.stdout.strip())


def probe_streams(path: Path) -> dict[str, Any]:
    _, ffprobe = _ffmpeg_and_probe()
    result = subprocess.run(
        [ffprobe, "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
        capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip())
    return json.loads(result.stdout)


def make_integration_project(root: Path, montage_status: str = "clean", total_seconds: float = 2.0) -> Path:
    ffmpeg, _ = _ffmpeg_and_probe()
    root = Path(root)
    source = root / "source"
    work = root / "work"
    outputs = root / "outputs"
    source.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    image_path = source / "still.jpg"
    Image.new("RGB", (640, 360), "#d8c8b4").save(image_path, quality=92)
    video_path = source / "clip.mp4"
    _run([
        ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi",
        "-i", "testsrc2=size=640x360:rate=30", "-t", "1.2", "-c:v", "libx264",
        "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(video_path),
    ])
    music_path = source / "music.m4a"
    _run([
        ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi",
        "-i", "sine=frequency=440:sample_rate=48000", "-t", "3", "-c:a", "aac",
        "-b:a", "160k", "-ar", "48000", "-ac", "2", str(music_path),
    ])
    facts = {"schema_version": 1, "facts": []}
    (root / "facts.json").write_text(json.dumps(facts, ensure_ascii=False), encoding="utf-8")
    montage_seconds = max(0.2, float(total_seconds) - 1.0)
    storyboard = {
        "schema_version": 1,
        "project_title": "示例家庭仪式主片",
        "chapters": [{"id": "ch01", "title": "第一章：示例", "narrative_goal": "测试"}],
        "slides": [
            {
                "id": "s001", "chapter_id": "ch01", "kind": "portrait_story", "duration": 1.0,
                "images": [{"media_id": "m001", "fit": "contain_blur"}],
                "text_blocks": [
                    {"role": "eyebrow", "text": "示例章节"},
                    {"role": "title", "text": "示例标题"},
                    {"role": "body", "text": "示例正文", "fact_ids": []},
                ],
            },
            {
                "id": "s002", "chapter_id": "ch01", "kind": "montage", "duration": montage_seconds,
                "clips": [{
                    "media_id": "m002", "start": 0.0, "end": montage_seconds,
                    "framing": "cover", "clip_audio": "mute",
                }],
                "text_blocks": [],
            },
        ],
    }
    (root / "storyboard.json").write_text(json.dumps(storyboard, ensure_ascii=False, indent=2), encoding="utf-8")
    review = root / "watermark-review.csv"
    rows = [
        _clean_row("m001", image_path, "image", "still"),
        _clean_row("m002", video_path, "video", "montage"),
    ]
    for row in rows:
        if row["media_id"] == "m002":
            row["human_decision"] = montage_status
            if montage_status != "clean":
                row["approval_type"] = ""
                row["confirmed_by"] = ""
                row["confirmed_at"] = ""
    _write_review(review, rows)
    project = {
        "schema_version": 1,
        "project_name": "示例家庭仪式主片",
        "event_type": "家庭纪念仪式",
        "mode": "ceremony_main_film",
        "source_dirs": [str(source)],
        "work_dir": str(work),
        "output_dir": str(outputs),
        "width": 640,
        "height": 360,
        "fps": 30,
        "visual_preset": "heirloom-scrapbook",
        "font_path": None,
        "audio": {"path": str(music_path), "status": "supplied_unverified", "confirmed_by": "", "notes": "测试音乐"},
        "facts_file": str(root / "facts.json"),
        "storyboard_file": str(root / "storyboard.json"),
        "watermark_review_file": str(review),
        "media": [
            {"id": "m001", "path": str(image_path), "kind": "image", "watermark_status": "clean", "usage": "still"},
            {"id": "m002", "path": str(video_path), "kind": "video", "watermark_status": montage_status, "usage": "montage", "duration": 1.2},
        ],
    }
    project_path = root / "project.json"
    project_path.write_text(json.dumps(project, ensure_ascii=False, indent=2), encoding="utf-8")
    return project_path
@contextmanager
def make_qc_seed(target: Path) -> Iterator[tuple[Path, Path, dict[str, Any]]]:
    ffmpeg, _ = _ffmpeg_and_probe()
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix=".tmp-qc-", dir=target.parent))
    try:
        source = root / "source"
        work = root / "work"
        outputs = root / "outputs"
        source.mkdir()
        work.mkdir()
        video = source / "qc-seed.mp4"
        _run([
            ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=30",
            "-f", "lavfi", "-i", "sine=frequency=523:sample_rate=48000",
            "-t", "6", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2", str(video),
        ])
        music = source / "music.m4a"
        _run([
            ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi",
            "-i", "sine=frequency=440:sample_rate=48000", "-t", "6", "-c:a", "aac",
            "-b:a", "160k", "-ar", "48000", "-ac", "2", str(music),
        ])
        (root / "facts.json").write_text(json.dumps({"schema_version": 1, "facts": []}), encoding="utf-8")
        storyboard = {
            "schema_version": 1,
            "project_title": "示例 QC 项目",
            "chapters": [{"id": "ch01", "title": "第一章：示例", "narrative_goal": "QC"}],
            "slides": [{
                "id": "s001", "chapter_id": "ch01", "kind": "montage", "duration": 6.0,
                "clips": [{"media_id": "m001", "start": 0.0, "end": 6.0, "framing": "cover", "clip_audio": "mute"}],
                "text_blocks": [],
            }],
        }
        (root / "storyboard.json").write_text(json.dumps(storyboard, ensure_ascii=False), encoding="utf-8")
        review = root / "watermark-review.csv"
        _write_review(review, [_clean_row("m001", video, "video", "montage")])
        project = {
            "schema_version": 1,
            "project_name": "示例 QC 项目",
            "event_type": "家庭纪念仪式",
            "mode": "ceremony_main_film",
            "source_dirs": [str(source)],
            "work_dir": str(work),
            "output_dir": str(outputs),
            "width": 320,
            "height": 180,
            "fps": 30,
            "visual_preset": "warm-cinematic",
            "font_path": None,
            "audio": {"path": str(music), "status": "cleared", "confirmed_by": "示例用户", "notes": "示例音乐"},
            "facts_file": str(root / "facts.json"),
            "storyboard_file": str(root / "storyboard.json"),
            "watermark_review_file": str(review),
            "media": [{"id": "m001", "path": str(video), "kind": "video", "watermark_status": "clean", "usage": "montage", "duration": 6.0}],
        }
        project_path = root / "project.json"
        project_path.write_text(json.dumps(project, ensure_ascii=False, indent=2), encoding="utf-8")
        expected = {"width": 320, "height": 180, "duration": 6.0}
        yield project_path, video, expected
    finally:
        shutil.rmtree(root, ignore_errors=True)

def make_image(path: Path, size: tuple[int, int] = (80, 60), color: str = "red", exif: Image.Exif | None = None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGB", size, color)
    if exif is None:
        image.save(path)
    else:
        image.save(path, exif=exif)
    return path


def write_index(path: Path, records: list[dict[str, Any]]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"schema_version": 1, "records": list(records)}
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def read_csv_rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))