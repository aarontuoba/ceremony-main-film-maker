from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

try:
    from scripts.validate_project import load_and_validate
except ModuleNotFoundError:
    from validate_project import load_and_validate  # type: ignore[no-redef]

ENV_FFMPEG = ("CEREMONY_MAIN_FILM_FFMPEG", "HYPERFRAMES_FFMPEG_PATH")
ENV_FFPROBE = ("CEREMONY_MAIN_FILM_FFPROBE", "HYPERFRAMES_FFPROBE_PATH")


def _resolve_tool(explicit: str | None, env_names: tuple[str, ...], executable: str) -> str | None:
    candidate = explicit or next((os.environ.get(name) for name in env_names if os.environ.get(name)), None)
    if candidate:
        path = Path(candidate).expanduser()
        if path.is_file():
            return str(path)
    return shutil.which(executable)


def _run(command: list[str], operation: str) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        raise RuntimeError(f"{operation}失败（退出码 {result.returncode}）：{detail[:700]}")
    return result


def _fraction(value: str | None) -> float | None:
    if not value:
        return None
    try:
        if "/" in value:
            numerator, denominator = value.split("/", 1)
            return float(numerator) / float(denominator)
        return float(value)
    except (ValueError, ZeroDivisionError):
        return None


def _infer_version(video: Path) -> str:
    match = re.search(r"(?:preview|final)_(.+?)_(?:1080p|\d+p|\d+x\d+)", video.stem)
    return match.group(1) if match else "unknown"
def _probe(ffprobe: str, video: Path) -> tuple[dict[str, Any], list[str]]:
    errors: list[str] = []
    result = subprocess.run(
        [ffprobe, "-v", "error", "-show_streams", "-show_format", "-of", "json", str(video)],
        capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
    )
    if result.returncode != 0:
        return {}, [f"ffprobe 读取失败：{(result.stderr or result.stdout).strip()[:500]}"]
    try:
        payload = json.loads(result.stdout or "{}")
    except json.JSONDecodeError as exc:
        return {}, [f"ffprobe JSON 无效：{exc}"]
    if not isinstance(payload, dict):
        errors.append("ffprobe 输出顶层不是对象")
    return payload, errors


def _storyboard_duration(storyboard: dict[str, Any]) -> float:
    total = 0.0
    for slide in storyboard.get("slides") or []:
        if isinstance(slide, dict):
            duration = slide.get("duration")
            if isinstance(duration, (int, float)) and not isinstance(duration, bool):
                total += float(duration)
    return total


def _sample_plan(storyboard: dict[str, Any]) -> list[dict[str, Any]]:
    plan: list[dict[str, Any]] = []
    offset = 0.0
    for slide in storyboard.get("slides") or []:
        if not isinstance(slide, dict):
            continue
        duration = float(slide.get("duration", 0) or 0)
        chapter_id = str(slide.get("chapter_id", ""))
        slide_id = str(slide.get("id", ""))
        kind = str(slide.get("kind", ""))
        plan.append({
            "time": offset + min(duration, 0.2), "slide_id": slide_id, "chapter_id": chapter_id,
            "kind": kind, "label": f"{chapter_id}/{slide_id}",
        })
        if kind == "montage":
            clip_offset = 0.0
            for clip_index, clip in enumerate(slide.get("clips") or []):
                if not isinstance(clip, dict):
                    continue
                start = float(clip.get("start", 0) or 0)
                end = float(clip.get("end", 0) or 0)
                clip_length = max(0.0, end - start)
                midpoint = max(0.0, min(duration, clip_offset + clip_length / 2))
                plan.append({
                    "time": offset + midpoint,
                    "slide_id": slide_id,
                    "chapter_id": chapter_id,
                    "kind": "montage",
                    "label": f"{chapter_id}/{slide_id}/clip{clip_index + 1}",
                })
                clip_offset += max(0.0, end - start)
        offset += duration
    total = offset
    if total > 0:
        plan.append({
            "time": max(0.0, total - 0.2), "slide_id": "片尾", "chapter_id": "片尾",
            "kind": "end", "label": "片尾安全区",
        })
    return plan


def _dedupe_samples(plan: list[dict[str, Any]], total: float) -> list[dict[str, Any]]:
    deduped: list[dict[str, Any]] = []
    for item in plan:
        time_value = round(max(0.0, min(total - 0.001, float(item["time"]))), 3) if total > 0 else 0.0
        if any(abs(time_value - existing["time"]) < 0.05 for existing in deduped):
            continue
        item = dict(item)
        item["time"] = time_value
        deduped.append(item)
    return deduped
def _font(size: int) -> ImageFont.ImageFont:
    for candidate in ("C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/arial.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        if Path(candidate).is_file():
            try:
                return ImageFont.truetype(candidate, size)
            except OSError:
                pass
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _extract_frame(ffmpeg: str, video: Path, seconds: float, output: Path) -> None:
    _run([
        ffmpeg, "-hide_banner", "-loglevel", "error", "-ss", f"{seconds:.3f}",
        "-i", str(video), "-frames:v", "1", "-y", str(output),
    ], f"抽取 {seconds:.2f}s 关键帧")


def _make_contact_sheet(
    ffmpeg: str, video: Path, samples: list[dict[str, Any]], width: int, height: int, output: Path, work: Path
) -> None:
    frames: list[tuple[Image.Image, dict[str, Any]]] = []
    for index, sample in enumerate(samples):
        frame_path = work / f"frame_{index:03d}.png"
        _extract_frame(ffmpeg, video, float(sample["time"]), frame_path)
        with Image.open(frame_path) as image:
            frames.append((image.convert("RGB"), sample))
    if not frames:
        raise RuntimeError("没有可生成联系表的关键帧")
    columns = min(4, len(frames))
    thumb_width = min(320, max(160, width))
    thumb_height = max(90, int(thumb_width * height / width))
    label_height = 42
    padding = 10
    rows = math.ceil(len(frames) / columns)
    sheet_width = columns * thumb_width + (columns + 1) * padding
    sheet_height = rows * (thumb_height + label_height) + (rows + 1) * padding
    sheet = Image.new("RGB", (sheet_width, sheet_height), "#eeeeea")
    draw = ImageDraw.Draw(sheet)
    label_font = _font(max(10, min(16, thumb_width // 24)))
    for index, (frame, sample) in enumerate(frames):
        row, column = divmod(index, columns)
        x = padding + column * (thumb_width + padding)
        y = padding + row * (thumb_height + label_height + padding)
        highlight = Image.new("RGB", frame.size, "#111111")
        highlight.paste(frame.resize((thumb_width, thumb_height), Image.Resampling.LANCZOS), (0, 0))
        sheet.paste(highlight, (x, y))
        timecode = f"{float(sample['time']):05.2f}s"
        label = f"{timecode}  {sample['label']}"
        draw.rectangle((x, y + thumb_height, x + thumb_width, y + thumb_height + label_height), fill="#202020")
        draw.text((x + 5, y + thumb_height + 6), label[:60], font=label_font, fill="#ffffff")
    sheet.save(output, quality=92)
def run_qc(
    project_path: Path, video: Path, mode: str, ffmpeg_path: str,
    ffprobe_path: str, allow_no_audio: bool
) -> dict[str, Any]:
    if mode not in {"preview", "final"}:
        raise ValueError("QC mode 仅允许 preview|final")
    project, storyboard, validation_errors, validation_warnings = load_and_validate(project_path, mode)
    if validation_errors:
        raise ValueError("QC 前项目门禁失败：\n" + "\n".join(validation_errors))
    ffmpeg = _resolve_tool(ffmpeg_path, ENV_FFMPEG, "ffmpeg")
    ffprobe = _resolve_tool(ffprobe_path, ENV_FFPROBE, "ffprobe")
    if not ffmpeg or not ffprobe:
        raise ValueError("QC 需要 FFmpeg 与 ffprobe；请检查显式路径或环境变量")
    video = Path(video).expanduser().resolve(strict=False)
    if not video.is_file():
        raise FileNotFoundError(f"待检视频不存在：{video}")
    version = _infer_version(video)
    report_json = video.parent / f"qc-{mode}_{version}.json"
    report_txt = video.parent / f"qc-{mode}_{version}.txt"
    contact_sheet = video.parent / f"{mode}_{version}_contact_sheet.jpg"
    existing_outputs = [path for path in (report_json, report_txt, contact_sheet) if path.exists()]
    if existing_outputs:
        raise FileExistsError(
            "QC 产物已存在，拒绝覆盖："
            + "；".join(str(path) for path in existing_outputs)
        )
    errors: list[str] = []
    warnings: list[str] = list(validation_warnings)
    payload, probe_errors = _probe(ffprobe, video)
    errors.extend(probe_errors)
    streams = payload.get("streams") or [] if isinstance(payload, dict) else []
    video_stream = next((stream for stream in streams if stream.get("codec_type") == "video"), {})
    audio_stream = next((stream for stream in streams if stream.get("codec_type") == "audio"), {})
    format_info = payload.get("format") or {} if isinstance(payload, dict) else {}

    width = int(video_stream.get("width") or 0)
    height = int(video_stream.get("height") or 0)
    fps = _fraction(video_stream.get("avg_frame_rate")) or _fraction(video_stream.get("r_frame_rate"))
    duration = None
    for value in (format_info.get("duration"), video_stream.get("duration")):
        try:
            duration = float(value) if value is not None else None
        except (TypeError, ValueError):
            duration = None
        if duration is not None:
            break

    expected_width = int(project["width"]) if mode == "final" else max(2, int(project["width"]) // 2)
    expected_height = int(project["height"]) if mode == "final" else max(2, int(project["height"]) // 2)
    expected_width -= expected_width % 2
    expected_height -= expected_height % 2
    expected_duration = _storyboard_duration(storyboard)
    expected_fps = float(project["fps"])
    if width != expected_width or height != expected_height:
        errors.append(f"分辨率不符：期望 {expected_width}x{expected_height}，实际 {width}x{height}")
    if fps is None or abs(fps - expected_fps) > 0.05:
        errors.append(f"帧率不符：期望 {expected_fps:g}，实际 {fps}")
    if video_stream.get("codec_name") != "h264":
        errors.append(f"视频 codec 应为 h264，实际为 {video_stream.get('codec_name')}")
    if video_stream.get("pix_fmt") not in (None, "yuv420p"):
        warnings.append(f"像素格式为 {video_stream.get('pix_fmt')}，目标为 yuv420p")
    if duration is None:
        errors.append("无法读取视频时长")
    elif abs(duration - expected_duration) > 1.0:
        errors.append(f"时长不符：故事板 {expected_duration:.2f}s，视频 {duration:.2f}s")

    audio_status = (project.get("audio") or {}).get("status")
    silence_accepted = audio_status == "user_accepted_silence"
    audio_required = mode == "final" and not silence_accepted
    if audio_stream:
        if audio_stream.get("codec_name") != "aac":
            errors.append(f"音频 codec 应为 aac，实际为 {audio_stream.get('codec_name')}")
        try:
            sample_rate = int(audio_stream.get("sample_rate") or 0)
        except (TypeError, ValueError):
            sample_rate = 0
        if sample_rate != 48000:
            errors.append(f"音频采样率应为 48000，实际为 {sample_rate}")
        if int(audio_stream.get("channels") or 0) != 2:
            errors.append(f"音频声道应为 2，实际为 {audio_stream.get('channels')}")
    elif audio_required:
        errors.append("缺少音轨：final 需要已确认音乐")
    elif not (allow_no_audio or silence_accepted):
        errors.append("缺少音轨；只有显式 allow_no_audio 或 user_accepted_silence 才允许无声")
    decode_ok = False
    try:
        _run([
            ffmpeg, "-hide_banner", "-loglevel", "error", "-i", str(video),
            "-map", "0:v:0?", "-map", "0:a:0?", "-f", "null", "-",
        ], "全片解码")
        decode_ok = True
    except RuntimeError as exc:
        errors.append(str(exc))

    black_warnings: list[str] = []
    black_result = subprocess.run([
        ffmpeg, "-hide_banner", "-loglevel", "info", "-i", str(video),
        "-vf", "blackdetect=d=0.5:pix_th=0.10", "-an", "-f", "null", "-",
    ], capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    for match in re.finditer(r"black_start:([0-9.]+) black_end:([0-9.]+)", black_result.stderr or ""):
        black_warnings.append(f"检测到黑场 {match.group(1)}-{match.group(2)}s；若为有意淡化请人工确认")
    if black_result.returncode != 0:
        warnings.append("黑场检测命令失败；提示人工检查亮度与黑场")

    total = duration if duration is not None and duration > 0 else expected_duration
    samples = _dedupe_samples(_sample_plan(storyboard), total)
    if len(samples) < 4 and total > 0.8:
        for ratio in (0.25, 0.5, 0.75, 0.9):
            candidate = round(total * ratio, 3)
            if all(abs(candidate - item["time"]) >= 0.05 for item in samples):
                samples.append({"time": candidate, "slide_id": "技术抽帧", "chapter_id": "技术抽帧", "kind": "technical", "label": f"技术抽帧 {ratio:.0%}"})
            if len(samples) >= 4:
                break
        samples.sort(key=lambda item: float(item["time"]))
    if len(samples) < 4:
        errors.append("关键帧抽帧点少于 4 个，无法完成章节/蒙太奇/片尾覆盖")

    contact_error = None
    with tempfile.TemporaryDirectory(prefix="qc_frames_") as tmp:
        try:
            if contact_sheet.exists():
                raise FileExistsError(f"联系表已存在，拒绝覆盖：{contact_sheet}")
            _make_contact_sheet(ffmpeg, video, samples, max(1, width), max(1, height), contact_sheet, Path(tmp))
        except Exception as exc:
            contact_error = str(exc)
            errors.append(f"关键帧联系表生成失败：{exc}")

    report = {
        "passed": not errors,
        "manual_review_required": True,
        "version": version,
        "mode": mode,
        "video": str(video),
        "width": width,
        "height": height,
        "fps": fps,
        "duration": duration,
        "expected_duration": expected_duration,
        "video_codec": video_stream.get("codec_name"),
        "audio_codec": audio_stream.get("codec_name"),
        "audio_sample_rate": audio_stream.get("sample_rate"),
        "audio_channels": audio_stream.get("channels"),
        "has_audio": bool(audio_stream),
        "decode_ok": decode_ok,
        "sample_times": [float(item["time"]) for item in samples],
        "sample_labels": [item["label"] for item in samples],
        "contact_sheet": str(contact_sheet),
        "black_warnings": black_warnings,
        "errors": errors,
        "warnings": warnings,
        "manual_checks": ["文字是否裁切", "人物关键部位是否完整", "原始水印是否意外进入或未被遮挡", "静态页是否抖动或漂移"],
    }
    if mode == "preview" and not audio_stream:
        report["silent_notice"] = "本预览无声"
    lines = [
        f"QC {'PASS' if report['passed'] else 'FAIL'}",
        "manual_review_required=true",
        f"video={video}",
        f"mode={mode}",
        f"size={width}x{height} fps={fps} duration={duration}",
        f"decode_ok={decode_ok}",
        f"contact_sheet={contact_sheet}",
        "manual_checks=文字裁切|人物关键部位|原水印|画面抖动",
    ]
    if report.get("silent_notice"):
        lines.append(report["silent_notice"])
    if errors:
        lines.append("errors:")
        lines.extend(f"- {item}" for item in errors)
    if warnings or black_warnings:
        lines.append("warnings:")
        lines.extend(f"- {item}" for item in (warnings + black_warnings))
    for report_path in (report_json, report_txt):
        if report_path.exists():
            raise FileExistsError(f"QC 报告已存在，拒绝覆盖：{report_path}")
    report_json.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    report_txt.write_text("\n".join(lines) + "\n", encoding="utf-8")
    report["report_json"] = str(report_json)
    report["report_txt"] = str(report_txt)
    return report
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="对仪式主片执行 ffprobe、全片解码和关键帧 QC")
    parser.add_argument("--project", required=True, type=Path)
    parser.add_argument("--video", required=True, type=Path)
    parser.add_argument("--mode", required=True, choices=("preview", "final"))
    parser.add_argument("--ffmpeg", default=None)
    parser.add_argument("--ffprobe", default=None)
    parser.add_argument("--allow-no-audio", action="store_true")
    args = parser.parse_args(argv)
    try:
        report = run_qc(args.project, args.video, args.mode, args.ffmpeg or "", args.ffprobe or "", args.allow_no_audio)
    except (ValueError, FileNotFoundError, FileExistsError, RuntimeError, OSError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1
    print(json.dumps({"passed": report["passed"], "report": report.get("report_txt"), "contact_sheet": report.get("contact_sheet")}, ensure_ascii=False))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())