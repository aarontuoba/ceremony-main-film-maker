from __future__ import annotations

import argparse
import csv
import json
import math
import os
import shutil
import subprocess
import sys
import unicodedata
from pathlib import Path
from typing import Any

from PIL import Image, UnidentifiedImageError

ENV_FFPROBE = ("CEREMONY_MAIN_FILM_FFPROBE", "HYPERFRAMES_FFPROBE_PATH")
VISUAL_PRESETS = {"heirloom-scrapbook", "editorial-minimal", "warm-cinematic"}
SLIDE_KINDS = {
    "cover", "chapter", "portrait_story", "landscape_story", "duo",
    "triptych", "quote", "end_card", "montage",
}
IMAGE_FITS = {"cover", "contain", "contain_blur"}
MEDIA_KINDS = {"image", "video", "audio"}
MEDIA_USAGES = {"still", "background", "montage", "audio", "unassigned"}
WATERMARK_STATUSES = {"unknown", "clean", "flagged", "replacement_needed"}
AUDIO_STATUSES = {"missing", "supplied_unverified", "cleared", "user_accepted_silence"}
TEXT_ROLES = {"eyebrow", "title", "body", "emphasis"}
REVIEW_FIELDS = (
    "media_id", "path", "kind", "usage", "auto_result", "suspected_regions",
    "sample_paths", "human_decision", "approval_type", "confirmed_by",
    "confirmed_at", "notes", "preserve_original_watermark",
)


def _resolve_tool(explicit: str | None, env_names: tuple[str, ...], executable: str) -> str | None:
    candidate = explicit or next((os.environ.get(name) for name in env_names if os.environ.get(name)), None)
    if candidate:
        path = Path(candidate).expanduser()
        if path.is_file():
            return str(path)
    return shutil.which(executable)


def _load_json(path: Path, label: str, errors: list[str]) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        errors.append(f"{label} 不存在：{path}")
        return {}
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        errors.append(f"{label} 无法读取或不是有效 JSON：{path}（{exc}）")
        return {}
    if not isinstance(payload, dict):
        errors.append(f"{label} 顶层必须是 JSON 对象")
        return {}
    return payload


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def _normalise_text(value: Any) -> str:
    text = unicodedata.normalize("NFKC", str(value)).casefold()
    return "".join(
        char for char in text
        if not char.isspace() and not unicodedata.category(char).startswith("P")
    )


def _path_value(value: Any, label: str, errors: list[str], *, must_exist: bool = False) -> Path | None:
    if not isinstance(value, str) or not value.strip():
        errors.append(f"{label} 必须是非空路径字符串")
        return None
    path = Path(value).expanduser()
    if not path.is_absolute():
        errors.append(f"{label} 必须使用绝对路径：{value}")
        return None
    path = path.resolve(strict=False)
    if must_exist and not path.exists():
        errors.append(f"{label} 不存在：{path}")
    return path


def _same_path(left: Path, right: Path) -> bool:
    return os.path.normcase(str(left.resolve(strict=False))) == os.path.normcase(str(right.resolve(strict=False)))


def _inside(child: Path, parent: Path) -> bool:
    try:
        common = Path(os.path.commonpath((str(child.resolve(strict=False)), str(parent.resolve(strict=False)))))
        return _same_path(child, parent) or common == parent.resolve(strict=False)
    except ValueError:
        return False


def _probe_video(path: Path, errors: list[str], warnings: list[str]) -> dict[str, Any] | None:
    ffprobe = _resolve_tool(None, ENV_FFPROBE, "ffprobe")
    if not ffprobe:
        warnings.append(f"ffprobe 不可用，视频 {path.name} 仅按 manifest 字段校验")
        return None
    result = subprocess.run(
        [ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=width,height,duration,codec_name:format=duration", "-of", "json", str(path)],
        capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
    )
    if result.returncode != 0:
        errors.append(f"视频不可读或无法解析：{path}（{result.stderr.strip()[:300]}）")
        return None
    try:
        payload = json.loads(result.stdout or "{}")
    except json.JSONDecodeError:
        errors.append(f"视频 ffprobe 输出无效：{path}")
        return None
    streams = payload.get("streams") or []
    if not streams:
        errors.append(f"视频没有可用视频流：{path}")
        return None
    stream = streams[0]
    duration = stream.get("duration") or (payload.get("format") or {}).get("duration")
    try:
        duration = float(duration)
    except (TypeError, ValueError):
        duration = None
    return {
        "width": stream.get("width"), "height": stream.get("height"),
        "duration": duration, "codec_name": stream.get("codec_name"),
    }


def _load_review(path: Path | None, errors: list[str]) -> list[dict[str, str]]:
    if path is None:
        return []
    if not path.is_file():
        errors.append(f"水印确认表不存在：{path}")
        return []
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            fields = tuple(reader.fieldnames or ())
            missing = [field for field in REVIEW_FIELDS if field not in fields]
            if missing:
                errors.append(f"水印确认表缺少字段：{', '.join(missing)}")
                return []
            return [dict(row) for row in reader]
    except (OSError, UnicodeError, csv.Error) as exc:
        errors.append(f"水印确认表无法读取：{path}（{exc}）")
        return []


def _validate_project_fields(project: dict[str, Any], project_path: Path, errors: list[str], warnings: list[str]) -> None:
    if project.get("schema_version") != 1:
        errors.append("project.schema_version 必须为 1")
    for field in ("project_name", "event_type"):
        if not isinstance(project.get(field), str) or not project[field].strip():
            errors.append(f"project.{field} 必须是非空字符串")
    if project.get("mode") != "ceremony_main_film":
        errors.append("project.mode 必须为 ceremony_main_film")

    source_paths: list[Path] = []
    source_dirs = project.get("source_dirs")
    if not isinstance(source_dirs, list) or not source_dirs:
        errors.append("project.source_dirs 必须是非空绝对路径数组")
    else:
        for index, value in enumerate(source_dirs):
            path = _path_value(value, f"project.source_dirs[{index}]", errors, must_exist=True)
            if path is not None:
                if not path.is_dir():
                    errors.append(f"project.source_dirs[{index}] 不是目录：{path}")
                else:
                    source_paths.append(path)

    work_dir = _path_value(project.get("work_dir"), "project.work_dir", errors)
    output_dir = _path_value(project.get("output_dir"), "project.output_dir", errors)
    if work_dir is not None:
        project["_resolved_work_dir"] = str(work_dir)
    if output_dir is not None:
        project["_resolved_output_dir"] = str(output_dir)
    for label, path in (("work_dir", work_dir), ("output_dir", output_dir)):
        if path is not None and any(_inside(path, source) for source in source_paths):
            errors.append(f"project.{label} 不得位于 source_dirs 内：{path}")
    if work_dir is not None and output_dir is not None and (_inside(work_dir, output_dir) or _inside(output_dir, work_dir)):
        errors.append("project.work_dir 与 project.output_dir 不得互相包含")

    width, height, fps = project.get("width"), project.get("height"), project.get("fps")
    if not isinstance(width, int) or isinstance(width, bool) or width <= 0:
        errors.append("project.width 必须是正整数")
    if not isinstance(height, int) or isinstance(height, bool) or height <= 0:
        errors.append("project.height 必须是正整数")
    if not isinstance(fps, int) or isinstance(fps, bool) or fps <= 0:
        errors.append("project.fps 必须是正整数")
    elif fps not in {24, 25, 30, 50, 60}:
        warnings.append(f"project.fps={fps} 不是常用帧率，请确认")

    preset = project.get("visual_preset")
    if preset not in VISUAL_PRESETS:
        errors.append(f"project.visual_preset 不受支持：{preset}")
    font_path = project.get("font_path")
    if font_path is not None:
        resolved_font = _path_value(font_path, "project.font_path", errors, must_exist=True)
        if resolved_font is not None and not resolved_font.is_file():
            errors.append(f"project.font_path 不是文件：{resolved_font}")

    for field in ("facts_file", "storyboard_file", "watermark_review_file"):
        resolved = _path_value(project.get(field), f"project.{field}", errors, must_exist=True)
        if resolved is not None:
            project[f"_resolved_{field}"] = str(resolved)

    audio = project.get("audio")
    if not isinstance(audio, dict):
        errors.append("project.audio 必须是对象")
        return
    status = audio.get("status")
    if status not in AUDIO_STATUSES:
        errors.append(f"project.audio.status 不受支持：{status}")
    audio_path_value = audio.get("path")
    audio_path = None
    if audio_path_value not in (None, ""):
        audio_path = _path_value(audio_path_value, "project.audio.path", errors, must_exist=True)
        if audio_path is not None and not audio_path.is_file():
            errors.append(f"project.audio.path 不是文件：{audio_path}")
    if audio_path is not None:
        project["_resolved_audio_path"] = str(audio_path)
    if status == "cleared" and audio_path is None:
        errors.append("audio.status=cleared 时必须提供存在的 audio.path")
    if status == "user_accepted_silence" and audio_path is not None:
        errors.append("audio.status=user_accepted_silence 时不得提供 audio.path")
    if status == "missing" and audio_path is not None:
        errors.append("audio.status=missing 时不得提供 audio.path")


def _validate_media(project: dict[str, Any], errors: list[str], warnings: list[str]) -> dict[str, dict[str, Any]]:
    media_items = project.get("media")
    if not isinstance(media_items, list):
        errors.append("project.media 必须是数组")
        return {}
    if not media_items:
        warnings.append("project.media 为空")
    result: dict[str, dict[str, Any]] = {}
    for index, media in enumerate(media_items):
        prefix = f"project.media[{index}]"
        if not isinstance(media, dict):
            errors.append(f"{prefix} 必须是对象")
            continue
        media_id = media.get("id")
        if not isinstance(media_id, str) or not media_id.strip():
            errors.append(f"{prefix}.id 必须是非空字符串")
            continue
        if media_id in result:
            errors.append(f"project.media 中 id 重复：{media_id}")
            continue
        kind = media.get("kind")
        if kind not in MEDIA_KINDS:
            errors.append(f"{prefix}.kind 不受支持：{kind}")
        usage = media.get("usage", "unassigned")
        if usage not in MEDIA_USAGES:
            errors.append(f"{prefix}.usage 不受支持：{usage}")
        watermark_status = media.get("watermark_status", "unknown")
        if watermark_status not in WATERMARK_STATUSES:
            errors.append(f"{prefix}.watermark_status 不受支持：{watermark_status}")
        path = _path_value(media.get("path"), f"{prefix}.path", errors, must_exist=True)
        if path is not None:
            media["_resolved_path"] = str(path)
            if not path.is_file():
                errors.append(f"{prefix}.path 不是可读文件：{path}")
        if kind == "image" and path is not None and path.is_file():
            try:
                with Image.open(path) as image:
                    image.verify()
            except (OSError, UnidentifiedImageError) as exc:
                errors.append(f"图片不可读：{path}（{exc}）")
        duration_value = media.get("duration")
        if duration_value is not None and (not _is_number(duration_value) or float(duration_value) <= 0):
            errors.append(f"{prefix}.duration 必须是正数或 null")
        if kind == "video" and path is not None and path.is_file():
            probed = _probe_video(path, errors, warnings)
            if probed:
                media["_actual_width"] = probed["width"]
                media["_actual_height"] = probed["height"]
                if probed["duration"] is not None:
                    media["_actual_duration"] = probed["duration"]
                    if duration_value is None:
                        media["duration"] = round(probed["duration"], 6)
                elif duration_value is None:
                    errors.append(f"{prefix} 视频时长未知：{path}")
        result[media_id] = media
    return result


def _validate_facts(project: dict[str, Any], errors: list[str]) -> dict[str, dict[str, Any]]:
    facts_path_value = project.get("_resolved_facts_file")
    if not facts_path_value:
        return {}
    document = _load_json(Path(facts_path_value), "facts.json", errors)
    if document and document.get("schema_version") != 1:
        errors.append("facts.schema_version 必须为 1")
    facts = document.get("facts")
    if not isinstance(facts, list):
        errors.append("facts.facts 必须是数组")
        return {}
    result: dict[str, dict[str, Any]] = {}
    allowed_statuses = {"verified", "unverified", "conflicted"}
    for index, fact in enumerate(facts):
        prefix = f"facts[{index}]"
        if not isinstance(fact, dict):
            errors.append(f"{prefix} 必须是对象")
            continue
        fact_id = fact.get("fact_id")
        if not isinstance(fact_id, str) or not fact_id.strip():
            errors.append(f"{prefix}.fact_id 必须是非空字符串")
            continue
        if fact_id in result:
            errors.append(f"facts 中 fact_id 重复：{fact_id}")
            continue
        value = fact.get("value")
        if not isinstance(value, (str, int, float)) or not str(value).strip():
            errors.append(f"{prefix}.value 必须是非空文本或数字")
        for field in ("source_type", "source_ref"):
            if not isinstance(fact.get(field), str) or not fact[field].strip():
                errors.append(f"{prefix}.{field} 必须是非空字符串")
        if fact.get("status") not in allowed_statuses:
            errors.append(f"{prefix}.status 不受支持：{fact.get('status')}")
        allowed_usage = fact.get("allowed_usage")
        if not isinstance(allowed_usage, list) or not allowed_usage or not all(isinstance(item, str) and item for item in allowed_usage):
            errors.append(f"{prefix}.allowed_usage 必须是非空字符串数组")
        result[fact_id] = fact
    return result


def _validate_storyboard(
    project: dict[str, Any], media_by_id: dict[str, dict[str, Any]], facts_by_id: dict[str, dict[str, Any]], errors: list[str]
) -> dict[str, Any]:
    storyboard_path_value = project.get("_resolved_storyboard_file")
    if not storyboard_path_value:
        return {}
    storyboard = _load_json(Path(storyboard_path_value), "storyboard.json", errors)
    if not storyboard:
        return {}
    if storyboard.get("schema_version") != 1:
        errors.append("storyboard.schema_version 必须为 1")
    chapters = storyboard.get("chapters")
    slides = storyboard.get("slides")
    if not isinstance(chapters, list) or not chapters:
        errors.append("storyboard.chapters 必须是非空数组")
        chapters = []
    if not isinstance(slides, list) or not slides:
        errors.append("storyboard.slides 必须是非空数组")
        slides = []
    chapter_ids: set[str] = set()
    for index, chapter in enumerate(chapters):
        prefix = f"storyboard.chapters[{index}]"
        if not isinstance(chapter, dict):
            errors.append(f"{prefix} 必须是对象")
            continue
        chapter_id = chapter.get("id")
        if not isinstance(chapter_id, str) or not chapter_id.strip():
            errors.append(f"{prefix}.id 必须是非空字符串")
            continue
        if chapter_id in chapter_ids:
            errors.append(f"storyboard.chapters 中 id 重复：{chapter_id}")
        chapter_ids.add(chapter_id)
        if not isinstance(chapter.get("title"), str) or not chapter["title"].strip():
            errors.append(f"{prefix}.title 必须是非空字符串")

    slide_ids: set[str] = set()
    referenced_media: set[str] = set()
    for index, slide in enumerate(slides):
        prefix = f"storyboard.slides[{index}]"
        if not isinstance(slide, dict):
            errors.append(f"{prefix} 必须是对象")
            continue
        slide_id = slide.get("id")
        if not isinstance(slide_id, str) or not slide_id.strip():
            errors.append(f"{prefix}.id 必须是非空字符串")
        elif slide_id in slide_ids:
            errors.append(f"storyboard.slides 中 id 重复：{slide_id}")
        else:
            slide_ids.add(slide_id)
        chapter_id = slide.get("chapter_id")
        if chapter_id not in chapter_ids:
            errors.append(f"{prefix}.chapter_id 无效：{chapter_id}")
        kind = slide.get("kind")
        if kind not in SLIDE_KINDS:
            errors.append(f"{prefix}.kind 不受支持：{kind}")
        duration = slide.get("duration")
        if not _is_number(duration) or float(duration) <= 0:
            errors.append(f"{prefix}.duration 必须是正数")

        image_refs = slide.get("images", [])
        if image_refs is None:
            image_refs = []
        if not isinstance(image_refs, list):
            errors.append(f"{prefix}.images 必须是数组")
            image_refs = []
        for image_index, reference in enumerate(image_refs):
            ref_prefix = f"{prefix}.images[{image_index}]"
            if not isinstance(reference, dict):
                errors.append(f"{ref_prefix} 必须是对象")
                continue
            media_id = reference.get("media_id")
            fit = reference.get("fit")
            if media_id not in media_by_id:
                errors.append(f"{ref_prefix}.media_id 不存在：{media_id}")
            else:
                referenced_media.add(media_id)
                if media_by_id[media_id].get("kind") != "image":
                    errors.append(f"{ref_prefix} 必须引用 image：{media_id}")
            if fit not in IMAGE_FITS:
                errors.append(f"{ref_prefix}.fit 不受支持：{fit}")

        clips = slide.get("clips", [])
        if clips is None:
            clips = []
        if not isinstance(clips, list):
            errors.append(f"{prefix}.clips 必须是数组")
            clips = []
        if kind == "montage" and not clips:
            errors.append(f"{prefix} montage 必须至少包含一个 clip")
        clip_seconds = 0.0
        for clip_index, clip in enumerate(clips):
            ref_prefix = f"{prefix}.clips[{clip_index}]"
            if not isinstance(clip, dict):
                errors.append(f"{ref_prefix} 必须是对象")
                continue
            media_id = clip.get("media_id")
            media = media_by_id.get(media_id)
            if media is None:
                errors.append(f"{ref_prefix}.media_id 不存在：{media_id}")
            else:
                referenced_media.add(media_id)
                if media.get("kind") != "video":
                    errors.append(f"{ref_prefix} 必须引用 video：{media_id}")
                if media.get("usage") != "montage":
                    errors.append(f"{ref_prefix} 引用素材 usage 必须为 montage：{media_id}")
            start, end = clip.get("start"), clip.get("end")
            if not _is_number(start) or float(start) < 0:
                errors.append(f"{ref_prefix}.start 必须是非负数")
            if not _is_number(end):
                errors.append(f"{ref_prefix}.end 必须是数字")
            if _is_number(start) and _is_number(end):
                if float(end) <= float(start):
                    errors.append(f"{ref_prefix}.end 必须大于 start")
                else:
                    clip_seconds += float(end) - float(start)
                    if media and media.get("duration") is not None and float(end) > float(media["duration"]) + 0.05:
                        errors.append(f"{ref_prefix}.end 超出素材时长：{media_id}")
            if clip.get("framing") not in {"cover", "contain"}:
                errors.append(f"{ref_prefix}.framing 不受支持：{clip.get('framing')}")
            if clip.get("clip_audio") not in {"mute", "keep"}:
                errors.append(f"{ref_prefix}.clip_audio 不受支持：{clip.get('clip_audio')}")
            if clip.get("clip_audio") == "keep" and clip.get("clip_audio_approved") is not True:
                errors.append(f"{ref_prefix} 保留原声必须逐片段设置 clip_audio_approved=true")
        if kind == "montage" and clips and _is_number(duration) and clip_seconds > 0:
            if abs(clip_seconds - float(duration)) > 0.1:
                errors.append(f"{prefix}.duration 必须等于蒙太奇 clips 总时长（误差 <= 0.1 秒）")

        blocks = slide.get("text_blocks", [])
        if blocks is None:
            blocks = []
        if not isinstance(blocks, list):
            errors.append(f"{prefix}.text_blocks 必须是数组")
            blocks = []
        for block_index, block in enumerate(blocks):
            block_prefix = f"{prefix}.text_blocks[{block_index}]"
            if not isinstance(block, dict):
                errors.append(f"{block_prefix} 必须是对象")
                continue
            if block.get("role") not in TEXT_ROLES:
                errors.append(f"{block_prefix}.role 不受支持：{block.get('role')}")
            text = block.get("text")
            if not isinstance(text, str) or not text.strip():
                errors.append(f"{block_prefix}.text 必须是非空字符串")
                continue
            fact_ids = block.get("fact_ids", [])
            if not isinstance(fact_ids, list) or not all(isinstance(item, str) and item for item in fact_ids):
                errors.append(f"{block_prefix}.fact_ids 必须是字符串数组")
                fact_ids = []
            for fact_id in fact_ids:
                fact = facts_by_id.get(fact_id)
                if fact is None:
                    errors.append(f"{block_prefix}.fact_ids 引用了不存在的事实：{fact_id}")
                elif fact.get("status") != "verified":
                    errors.append(f"{block_prefix}.fact_ids 引用了未核实事实：{fact_id}")
            contains_specific = block.get("contains_specific_facts") is True
            if contains_specific and not fact_ids:
                errors.append(f"{block_prefix} 包含具体事实但未引用 fact_ids")
            normalised_text = _normalise_text(text)
            for fact_id, fact in facts_by_id.items():
                value = _normalise_text(fact.get("value", ""))
                if len(value) >= 2 and value in normalised_text and fact_id not in fact_ids:
                    errors.append(f"{block_prefix}.text 含事实 {fact_id} 的 value，但 fact_ids 未引用")
                if len(value) >= 2 and value in normalised_text and not contains_specific:
                    errors.append(f"{block_prefix} 含具体事实但 contains_specific_facts 不为 true")
    return storyboard


def _validate_watermarks(
    project: dict[str, Any], media_by_id: dict[str, dict[str, Any]], storyboard: dict[str, Any], errors: list[str], warnings: list[str]
) -> None:
    review_path_value = project.get("_resolved_watermark_review_file")
    review_path = Path(review_path_value) if review_path_value else None
    rows = _load_review(review_path, errors)
    rows_by_id: dict[str, dict[str, str]] = {}
    for index, row in enumerate(rows):
        media_id = (row.get("media_id") or "").strip()
        if not media_id:
            errors.append(f"watermark-review 第 {index + 2} 行 media_id 为空")
            continue
        if media_id in rows_by_id:
            errors.append(f"watermark-review 中 media_id 重复：{media_id}")
        rows_by_id[media_id] = row

    visual_ids = {media_id for media_id, media in media_by_id.items() if media.get("kind") in {"image", "video"}}
    if visual_ids != set(rows_by_id):
        only_manifest = sorted(visual_ids - set(rows_by_id))
        only_csv = sorted(set(rows_by_id) - visual_ids)
        if only_manifest:
            errors.append(f"watermark-review 缺少 manifest 视觉素材：{', '.join(only_manifest)}")
        if only_csv:
            errors.append(f"watermark-review 含 manifest 不存在的视觉素材：{', '.join(only_csv)}")

    referenced: set[str] = set()
    for slide in storyboard.get("slides", []) if isinstance(storyboard.get("slides"), list) else []:
        if not isinstance(slide, dict):
            continue
        for key in ("images", "clips"):
            for reference in slide.get(key, []) if isinstance(slide.get(key), list) else []:
                if isinstance(reference, dict) and reference.get("media_id"):
                    referenced.add(reference["media_id"])

    for media_id, media in media_by_id.items():
        if media.get("kind") not in {"image", "video"}:
            continue
        row = rows_by_id.get(media_id)
        if row is None:
            continue
        decision = row.get("human_decision", "")
        if decision not in WATERMARK_STATUSES:
            errors.append(f"watermark-review {media_id} human_decision 不受支持：{decision}")
        if media.get("watermark_status") != decision:
            errors.append(f"watermark-review {media_id} human_decision 与 manifest watermark_status 不一致")
        row_path = row.get("path", "")
        media_path = Path(media["_resolved_path"]) if media.get("_resolved_path") else None
        if media_path is not None and row_path and not _same_path(Path(row_path), media_path):
            errors.append(f"watermark-review {media_id} path 与 manifest 不一致")
        if decision == "clean":
            if row.get("approval_type") not in {"single", "batch"}:
                errors.append(f"watermark-review {media_id} clean 必须由用户按 single/batch 审批")
            if not (row.get("confirmed_by") or "").strip() or not (row.get("confirmed_at") or "").strip():
                errors.append(f"watermark-review {media_id} clean 缺少 confirmed_by/confirmed_at")

        if media_id not in referenced:
            continue
        usage = media.get("usage")
        status = media.get("watermark_status")
        if usage == "montage":
            if status != "clean":
                errors.append(f"montage 素材 {media_id} 水印状态为 {status}，禁止进入蒙太奇")
            if decision != "clean":
                errors.append(f"montage 素材 {media_id} 未获人工 clean 确认，当前为 {decision}")
            if row.get("preserve_original_watermark", "no") != "no":
                errors.append(f"montage 素材 {media_id} 不得保留原水印")
        elif media.get("kind") == "image" and usage == "still":
            if status == "flagged":
                if row.get("preserve_original_watermark") != "yes":
                    errors.append(f"仍图 {media_id} 状态为 flagged，必须显式 preserve_original_watermark=yes")
                if not (row.get("confirmed_by") or "").strip() or not (row.get("confirmed_at") or "").strip():
                    errors.append(f"仍图 {media_id} 保留原水印缺少用户确认记录")
            elif status == "clean":
                if decision != "clean":
                    errors.append(f"仍图 {media_id} 虽标注 clean，但水印确认表未确认")
            else:
                errors.append(f"watermark 已引用仍图 {media_id} 状态为 {status}，禁止进入画面")
        else:
            if status != "clean" and not (media.get("kind") == "image" and status == "flagged"):
                errors.append(f"watermark 已引用素材 {media_id} 状态为 {status}，禁止进入画面")
    if not referenced:
        warnings.append("故事板未引用任何媒体")


def load_and_validate(
    project_path: Path, render_mode: str = "preview"
) -> tuple[dict[str, Any], dict[str, Any], list[str], list[str]]:
    if render_mode not in {"inventory", "preview", "final"}:
        raise ValueError("render_mode 仅允许 inventory|preview|final")
    errors: list[str] = []
    warnings: list[str] = []
    project_path = Path(project_path).expanduser().resolve(strict=False)
    project = _load_json(project_path, "project.json", errors)
    if not project:
        return project, {}, errors, warnings
    project["_project_path"] = str(project_path)
    _validate_project_fields(project, project_path, errors, warnings)
    media_by_id = _validate_media(project, errors, warnings)
    facts_by_id = _validate_facts(project, errors)
    storyboard = _validate_storyboard(project, media_by_id, facts_by_id, errors)
    _validate_watermarks(project, media_by_id, storyboard, errors, warnings)

    if render_mode == "final":
        audio = project.get("audio") if isinstance(project.get("audio"), dict) else {}
        audio_status = audio.get("status")
        audio_path_value = project.get("_resolved_audio_path")
        audio_ok = (
            (audio_status == "cleared" and bool(audio_path_value) and Path(audio_path_value).is_file())
            or (audio_status == "user_accepted_silence" and not audio_path_value)
        )
        if not audio_ok:
            errors.append(f"audio 门禁失败：final 需要 cleared 音乐或 user_accepted_silence，当前为 {audio_status}")
    elif render_mode == "preview":
        audio = project.get("audio") if isinstance(project.get("audio"), dict) else {}
        if audio.get("status") == "supplied_unverified":
            warnings.append("预览将使用 supplied_unverified 音乐；正式片前必须确认音乐来源与授权")
        if audio.get("status") == "missing":
            warnings.append("音频状态为 missing；预览仅可在 --allow-no-audio 时生成无声版")

    return project, storyboard, errors, warnings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="校验仪式主片项目门禁")
    parser.add_argument("--project", required=True, type=Path)
    parser.add_argument("--mode", default="preview", choices=("inventory", "preview", "final"))
    args = parser.parse_args(argv)
    _, _, errors, warnings = load_and_validate(args.project, args.mode)
    print(json.dumps({"ok": not errors, "errors": errors, "warnings": warnings}, ensure_ascii=False, indent=2))
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())