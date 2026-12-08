from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

try:
    from scripts.validate_project import load_and_validate
except ModuleNotFoundError:
    from validate_project import load_and_validate  # type: ignore[no-redef]

try:
    from scripts.qc_video import run_qc
except ModuleNotFoundError:
    from qc_video import run_qc  # type: ignore[no-redef]

ENV_FFMPEG = ("CEREMONY_MAIN_FILM_FFMPEG", "HYPERFRAMES_FFMPEG_PATH")
ENV_FFPROBE = ("CEREMONY_MAIN_FILM_FFPROBE", "HYPERFRAMES_FFPROBE_PATH")
PRESET_COLORS = {
    "heirloom-scrapbook": {"paper": "#f4ecdf", "card": "#fffaf0", "ink": "#3b3028", "accent": "#a36b50"},
    "editorial-minimal": {"paper": "#fbfaf7", "card": "#ffffff", "ink": "#171717", "accent": "#777777"},
    "warm-cinematic": {"paper": "#171a1d", "card": "#25282c", "ink": "#f4eee4", "accent": "#c6a57d"},
}


def _resolve_tool(explicit: str | None, env_names: tuple[str, ...], executable: str) -> str | None:
    candidate = explicit or next((os.environ.get(name) for name in env_names if os.environ.get(name)), None)
    if candidate:
        path = Path(candidate).expanduser()
        if path.is_file():
            return str(path)
    return shutil.which(executable)


def _require_tool(explicit: str | None, env_names: tuple[str, ...], executable: str) -> str:
    tool = _resolve_tool(explicit, env_names, executable)
    if not tool:
        raise ValueError(f"找不到 {executable}；请设置 CEREMONY_MAIN_FILM_{executable.upper()} 或 HYPERFRAMES_{executable.upper()}_PATH")
    return tool


def _run(command: list[str], *, operation: str) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        raise RuntimeError(f"{operation}失败（退出码 {result.returncode}）：{detail[:700]}")
    return result

def _font_candidates(font_path: str | None) -> list[str]:
    candidates: list[str] = []
    if font_path:
        candidates.append(font_path)
    if sys.platform.startswith("win"):
        candidates.extend([
            "C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/msyhbd.ttc",
            "C:/Windows/Fonts/simhei.ttf", "C:/Windows/Fonts/arial.ttf",
        ])
    else:
        candidates.extend([
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/System/Library/Fonts/PingFang.ttc",
        ])
    return candidates


def _font(font_path: str | None, size: int, *, bold: bool = False) -> ImageFont.ImageFont:
    size = max(1, int(size))
    candidates = _font_candidates(font_path)
    if bold and font_path is None:
        candidates = ["C:/Windows/Fonts/msyhbd.ttc"] + candidates
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            try:
                return ImageFont.truetype(candidate, size)
            except OSError:
                continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _wrap_text(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont, max_width: int) -> list[str]:
    lines: list[str] = []
    for paragraph in str(text).splitlines() or [""]:
        if not paragraph:
            lines.append("")
            continue
        current = ""
        for char in paragraph:
            trial = current + char
            width = draw.textbbox((0, 0), trial, font=font)[2]
            if current and width > max_width:
                lines.append(current.rstrip())
                current = char.lstrip() if char.isspace() else char
            else:
                current = trial
        if current or not lines:
            lines.append(current.rstrip())
    return lines
def _layout_blocks(
    draw: ImageDraw.ImageDraw, blocks: list[dict[str, Any]], max_width: int, max_height: int,
    page_height: int, font_path: str | None
) -> list[dict[str, Any]]:
    factors = {"eyebrow": 0.030, "title": 0.070, "body": 0.035, "emphasis": 0.045}
    for scale in [1.0, 0.94, 0.88, 0.82, 0.76, 0.70, 0.64, 0.58, 0.52, 0.46]:
        layouts: list[dict[str, Any]] = []
        total_height = 0
        for index, block in enumerate(blocks):
            role = block.get("role", "body")
            size = max(8, int(page_height * factors.get(role, 0.035) * scale))
            font = _font(font_path, size, bold=role in {"title", "emphasis"})
            lines = _wrap_text(draw, block.get("text", ""), font, max_width)
            line_bbox = draw.textbbox((0, 0), "国Ag", font=font)
            line_height = max(size + 3, line_bbox[3] - line_bbox[1] + 2)
            block_height = line_height * max(1, len(lines))
            gap = max(2, int(page_height * 0.007 * scale)) if index else 0
            total_height += gap + block_height
            layouts.append({"block": block, "font": font, "lines": lines, "line_height": line_height, "gap": gap, "height": block_height})
        if total_height <= max_height:
            return layouts
    raise ValueError("文字过多，无法在 5% 安全区内完整换行；请缩短文案或拆分页面")


def _draw_text_blocks(
    draw: ImageDraw.ImageDraw, blocks: list[dict[str, Any]], box: tuple[int, int, int, int],
    page_height: int, font_path: str | None, ink: str, accent: str, align: str = "left"
) -> None:
    x, y, right, bottom = box
    max_width = right - x
    layouts = _layout_blocks(draw, blocks, max_width, bottom - y, page_height, font_path)
    total_height = sum(item["height"] + item["gap"] for item in layouts)
    cursor_y = y + max(0, (bottom - y - total_height) // 2)
    for item in layouts:
        cursor_y += item["gap"]
        role = item["block"].get("role", "body")
        color = accent if role == "eyebrow" else ink
        for line in item["lines"]:
            line_width = draw.textbbox((0, 0), line, font=item["font"])[2]
            draw_x = x if align == "left" else x + (max_width - line_width) // 2
            draw.text((draw_x, cursor_y), line, font=item["font"], fill=color)
            cursor_y += item["line_height"]
def _open_image(path: str | Path) -> Image.Image:
    with Image.open(path) as image:
        return ImageOps.exif_transpose(image).convert("RGB")


def _cover_image(image: Image.Image, width: int, height: int) -> Image.Image:
    ratio = max(width / image.width, height / image.height)
    resized = image.resize((max(width, int(image.width * ratio)), max(height, int(image.height * ratio)),), Image.Resampling.LANCZOS)
    left = max(0, (resized.width - width) // 2)
    top = max(0, (resized.height - height) // 2)
    return resized.crop((left, top, left + width, top + height))


def _contain_image(image: Image.Image, width: int, height: int, background: str) -> Image.Image:
    ratio = min(width / image.width, height / image.height)
    size = (max(1, int(image.width * ratio)), max(1, int(image.height * ratio)))
    resized = image.resize(size, Image.Resampling.LANCZOS)
    panel = Image.new("RGB", (width, height), background)
    panel.paste(resized, ((width - resized.width) // 2, (height - resized.height) // 2))
    return panel


def _fit_image_panel(image: Image.Image, width: int, height: int, fit: str, paper: str) -> Image.Image:
    if fit == "cover":
        return _cover_image(image, width, height)
    if fit == "contain_blur":
        background = _cover_image(image, width, height).filter(ImageFilter.GaussianBlur(max(2, min(width, height) // 18)))
        overlay = Image.new("RGBA", background.size, (0, 0, 0, 65))
        background = Image.alpha_composite(background.convert("RGBA"), overlay).convert("RGB")
        contained = _contain_image(image, width, height, paper)
        if contained.getpixel((0, 0)) == tuple(bytes.fromhex(paper.lstrip("#"))):
            mask = Image.new("L", contained.size, 255)
            draw = ImageDraw.Draw(mask)
            draw.rectangle((0, 0, width - 1, height - 1), fill=0)
            margin = max(1, min(width, height) // 20)
            draw.rectangle((margin, margin, width - margin - 1, height - margin - 1), fill=255)
            background.paste(contained, (0, 0), mask)
        else:
            background.paste(contained, (0, 0))
        return background
    return _contain_image(image, width, height, paper)


def _draw_photo_panel(
    canvas: Image.Image, image_paths: list[str], box: tuple[int, int, int, int], fits: list[str],
    paper: str, accent: str, preset: str
) -> None:
    x, y, right, bottom = box
    width, height = right - x, bottom - y
    if width <= 0 or height <= 0 or not image_paths:
        return
    if preset == "heirloom-scrapbook":
        card = Image.new("RGB", (width, height), paper)
        card_draw = ImageDraw.Draw(card)
        card_draw.rounded_rectangle((0, 0, width - 1, height - 1), radius=max(3, width // 80), outline="#d8cbb8", width=max(1, width // 220))
        inner_box = (max(3, width // 60), max(3, width // 60), width - max(3, width // 60), height - max(3, width // 60))
        tape_height = max(4, height // 35)
        tape_width = max(18, width // 7)
        card_draw.rectangle((width // 2 - tape_width // 2, 0, width // 2 + tape_width // 2, tape_height), fill="#d8c4a5")
    else:
        card = Image.new("RGB", (width, height), paper)
        inner_box = (0, 0, width, height)
    ix1, iy1, ix2, iy2 = inner_box
    gap = max(3, width // 90)
    count = len(image_paths)
    cell_width = (ix2 - ix1 - gap * (count - 1)) // count
    for index, (path, fit) in enumerate(zip(image_paths, fits)):
        image = _open_image(path)
        cell = _fit_image_panel(image, cell_width, iy2 - iy1, fit if fit in {"cover", "contain_blur"} else "contain", paper)
        card.paste(cell, (ix1 + index * (cell_width + gap), iy1))
    canvas.paste(card, (x, y))
def render_page(
    slide: dict[str, Any], media: dict[str, dict[str, Any]], width: int, height: int,
    preset: str, font_path: str | None
) -> Image.Image:
    if width <= 0 or height <= 0:
        raise ValueError("页面尺寸必须为正数")
    colors = PRESET_COLORS.get(preset, PRESET_COLORS["heirloom-scrapbook"])
    paper, card, ink, accent = colors["paper"], colors["card"], colors["ink"], colors["accent"]
    canvas = Image.new("RGB", (width, height), paper)
    draw = ImageDraw.Draw(canvas)
    margin = max(4, int(min(width, height) * 0.05))
    blocks = slide.get("text_blocks") or []
    references = slide.get("images") or []
    image_paths = [media[ref["media_id"]]["_resolved_path"] for ref in references if ref.get("media_id") in media]
    fits = [ref.get("fit", "contain") for ref in references]
    kind = slide.get("kind")

    if kind == "cover" and image_paths:
        background = _cover_image(_open_image(image_paths[0]), width, height)
        shade = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        shade_draw = ImageDraw.Draw(shade)
        box_top = max(0, int(height * 0.52))
        shade_draw.rectangle((0, box_top, width, height), fill=(0, 0, 0, 135))
        canvas = Image.alpha_composite(background.convert("RGBA"), shade).convert("RGB")
        draw = ImageDraw.Draw(canvas)
        text_box = (margin, max(margin, int(height * 0.58)), width - margin, height - margin)
        _draw_text_blocks(draw, blocks, text_box, height, font_path, "#fffdf8", "#ecd7b5")
    elif kind in {"chapter", "quote", "end_card"} or not image_paths:
        if preset == "heirloom-scrapbook":
            draw.rectangle((margin * 2, margin * 2, width - margin * 2, height - margin * 2), outline="#d8cbb8", width=max(1, width // 700))
        text_box = (margin * 2, margin * 2, width - margin * 2, height - margin * 2)
        _draw_text_blocks(draw, blocks, text_box, height, font_path, ink, accent, align="center")
    else:
        image_height = int((height - 2 * margin) * 0.66)
        image_box = (margin, margin, width - margin, margin + image_height)
        _draw_photo_panel(canvas, image_paths, image_box, fits, card, accent, preset)
        text_top = image_box[3] + max(4, int(height * 0.015))
        text_box = (margin, text_top, width - margin, height - margin)
        _draw_text_blocks(draw, blocks, text_box, height, font_path, ink, accent)

    date_label = slide.get("date_label")
    if isinstance(date_label, str) and date_label.strip():
        date_font = _font(font_path, max(8, int(height * 0.028)))
        bbox = draw.textbbox((0, 0), date_label.strip(), font=date_font)
        label_width = bbox[2] - bbox[0]
        label_height = bbox[3] - bbox[1]
        label_x = width - margin - label_width
        label_y = height - margin - label_height - max(1, int(height * 0.005))
        draw.rounded_rectangle(
            (label_x - 4, label_y - 3, min(width - margin, label_x + label_width + 4), min(height - margin, label_y + label_height + 3)),
            radius=3, fill=paper, outline=accent, width=1,
        )
        draw.text((label_x, label_y), date_label.strip(), font=date_font, fill=accent)
    return canvas
def _render_montage_overlay(slide: dict[str, Any], width: int, height: int, preset: str, font_path: str | None) -> Image.Image | None:
    blocks = slide.get("text_blocks") or []
    if not blocks:
        return None
    colors = PRESET_COLORS.get(preset, PRESET_COLORS["heirloom-scrapbook"])
    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    margin = max(4, int(min(width, height) * 0.05))
    box_height = max(36, int(height * 0.28))
    box = (margin, height - margin - box_height, int(width * 0.62), height - margin)
    draw.rounded_rectangle(box, radius=max(3, height // 90), fill=(0, 0, 0, 150))
    text_box = (box[0] + margin // 2, box[1] + margin // 3, box[2] - margin // 2, box[3] - margin // 3)
    _draw_text_blocks(draw, blocks, text_box, height, font_path, "#fffdf8", colors["accent"])
    return overlay


def build_still_segment_command(ffmpeg: str, page: Path, duration: float, fps: int, out: Path) -> list[str]:
    if duration <= 0 or fps <= 0:
        raise ValueError("duration 和 fps 必须为正数")
    return [
        ffmpeg, "-hide_banner", "-loglevel", "warning", "-loop", "1",
        "-i", str(page), "-t", f"{duration:.3f}", "-r", str(fps),
        "-c:v", "libx264", "-preset", "medium", "-crf", "18",
        "-pix_fmt", "yuv420p", "-an", "-movflags", "+faststart", str(out),
    ]


def _build_montage_segment_command(
    ffmpeg: str, clip: dict[str, Any], media_path: Path, fps: int, width: int, height: int,
    out: Path, overlay: Path | None = None
) -> list[str]:
    start = float(clip["start"])
    end = float(clip["end"])
    if end <= start:
        raise ValueError("蒙太奇 clip 的 end 必须大于 start")
    framing = clip.get("framing", "cover")
    if framing == "cover":
        scale = f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height}"
    else:
        scale = f"scale={width}:{height}:force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2"
    filters = f"setpts=PTS-STARTPTS,fps={fps},{scale},setsar=1"
    command = [
        ffmpeg, "-hide_banner", "-loglevel", "warning", "-ss", f"{start:.3f}",
        "-to", f"{end:.3f}", "-i", str(media_path),
    ]
    if overlay is not None:
        command.extend(["-loop", "1", "-i", str(overlay)])
        command.extend(["-filter_complex", f"[0:v]{filters}[v];[v][1:v]overlay=0:0:format=auto"])
    else:
        command.extend(["-vf", filters])
    command.extend([
        "-t", f"{end - start:.3f}", "-r", str(fps), "-c:v", "libx264",
        "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p", "-an",
        "-movflags", "+faststart", str(out),
    ])
    return command
def _render_segments(
    project: dict[str, Any], storyboard: dict[str, Any], media_by_id: dict[str, dict[str, Any]],
    ffmpeg: str, work: Path, width: int, height: int, fps: int
) -> tuple[list[Path], float]:
    slides = storyboard.get("slides") or []
    segments: list[Path] = []
    total_seconds = 0.0
    for index, slide in enumerate(slides):
        if slide.get("kind") == "montage":
            clips = slide.get("clips") or []
            for clip_index, clip in enumerate(clips):
                if clip.get("clip_audio") == "keep":
                    raise ValueError("第一版不支持保留片段原声；请改为 clip_audio=mute，不能静默丢弃或保留")
                media = media_by_id[clip["media_id"]]
                overlay_path = None
                overlay = _render_montage_overlay(slide, width, height, project["visual_preset"], project.get("font_path"))
                if overlay is not None:
                    overlay_path = work / f"slide_{index:03d}_clip_{clip_index:03d}_overlay.png"
                    overlay.save(overlay_path)
                segment = work / f"slide_{index:03d}_clip_{clip_index:03d}.mp4"
                command = _build_montage_segment_command(
                    ffmpeg, clip, Path(media["_resolved_path"]), fps, width, height, segment, overlay_path
                )
                _run(command, operation=f"渲染蒙太奇 {slide.get('id')}/{clip_index}")
                segments.append(segment)
                total_seconds += float(clip["end"]) - float(clip["start"])
        else:
            page = render_page(
                slide, media_by_id, width, height, project["visual_preset"], project.get("font_path")
            )
            page_path = work / f"slide_{index:03d}.png"
            page.save(page_path)
            segment = work / f"slide_{index:03d}.mp4"
            command = build_still_segment_command(ffmpeg, page_path, float(slide["duration"]), fps, segment)
            _run(command, operation=f"渲染静态页 {slide.get('id')}")
            segments.append(segment)
            total_seconds += float(slide["duration"])
    return segments, total_seconds


def _concat_segments(ffmpeg: str, segments: list[Path], work: Path) -> Path:
    concat_file = work / "segments.txt"
    lines = []
    for segment in segments:
        escaped = str(segment.resolve()).replace("'", "'\\''").replace("\\", "/")
        lines.append(f"file '{escaped}'")
    concat_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    output = work / "concat.mp4"
    _run([
        ffmpeg, "-hide_banner", "-loglevel", "warning", "-f", "concat", "-safe", "0",
        "-i", str(concat_file), "-c", "copy", "-movflags", "+faststart", str(output),
    ], operation="拼接视频段")
    return output
def _finalize_video(
    ffmpeg: str, concat_video: Path, audio_path: Path | None, total_seconds: float,
    fps: int, out: Path
) -> None:
    if total_seconds <= 0:
        raise ValueError("故事板总时长必须大于 0")
    command = [ffmpeg, "-hide_banner", "-loglevel", "warning", "-i", str(concat_video)]
    if audio_path is not None:
        command.extend(["-stream_loop", "-1", "-i", str(audio_path)])
        fade_out_start = max(0.0, total_seconds - 1.0)
        command.extend([
            "-t", f"{total_seconds:.3f}", "-map", "0:v:0", "-map", "1:a:0",
            "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2",
            "-af", f"afade=t=in:st=0:d=0.5,afade=t=out:st={fade_out_start:.3f}:d=1.0",
        ])
    else:
        command.extend(["-t", f"{total_seconds:.3f}", "-map", "0:v:0", "-c:v", "copy", "-an"])
    command.extend(["-movflags", "+faststart", str(out)])
    _run(command, operation="加入连续音乐并封装成片")


def _output_name(mode: str, version: str, width: int, height: int) -> str:
    if mode == "preview":
        return f"preview_{version}_{width}x{height}.mp4"
    height_label = f"{height}p" if width == 1920 else f"{width}x{height}"
    return f"final_{version}_{height_label}.mp4"


def render_project(
    project_path: Path, version: str, mode: str, allow_no_audio: bool,
    ffmpeg_path: str, keep_work: bool
) -> Path:
    if mode not in {"preview", "final"}:
        raise ValueError("render_project mode 仅允许 preview|final")
    if not version or any(char in version for char in ("/", "\\", "..")):
        raise ValueError("version 只能包含单级安全目录名")
    project, storyboard, errors, warnings = load_and_validate(project_path, render_mode=mode)
    if errors:
        raise ValueError("项目门禁失败：\n" + "\n".join(errors))
    ffmpeg = _require_tool(ffmpeg_path, ENV_FFMPEG, "ffmpeg")

    output_root = Path(project["_resolved_output_dir"])
    version_dir = output_root / version
    if version_dir.exists():
        raise FileExistsError(f"版本目录已存在，拒绝覆盖：{version_dir}")
    base_width, base_height = int(project["width"]), int(project["height"])
    if mode == "preview":
        width, height = max(2, base_width // 2), max(2, base_height // 2)
        width -= width % 2
        height -= height % 2
    else:
        width, height = base_width, base_height
    output_name = _output_name(mode, version, width, height)
    output_path = version_dir / output_name
    if output_path.exists():
        raise FileExistsError(f"输出已存在，拒绝覆盖：{output_path}")

    audio_status = (project.get("audio") or {}).get("status")
    audio_path_value = project.get("_resolved_audio_path")
    audio_path = Path(audio_path_value) if audio_path_value else None
    if mode == "final" and audio_status != "user_accepted_silence" and audio_path is None:
        raise ValueError("final 门禁失败：没有已确认音乐")
    if audio_path is None and not allow_no_audio:
        raise ValueError("没有可用音乐；低清预览如确认需要无声，必须显式指定 allow_no_audio=True")

    media_by_id = {media["id"]: media for media in project.get("media", [])}
    work_root = Path(project["_resolved_work_dir"])
    work_root.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix=f"render_{version}_", dir=work_root))
    try:
        segments, total_seconds = _render_segments(
            project, storyboard, media_by_id, ffmpeg, work, width, height, int(project["fps"])
        )
        if not segments:
            raise ValueError("故事板没有可渲染片段")
        concat_video = _concat_segments(ffmpeg, segments, work)
        finalized = work / output_name
        _finalize_video(ffmpeg, concat_video, audio_path, total_seconds, int(project["fps"]), finalized)

        output_root.mkdir(parents=True, exist_ok=True)
        if version_dir.exists():
            raise FileExistsError(f"版本目录在渲染期间出现，拒绝覆盖：{version_dir}")
        version_dir.mkdir()
        final_path = version_dir / output_name
        if final_path.exists():
            raise FileExistsError(f"输出在渲染期间出现，拒绝覆盖：{final_path}")
        os.rename(finalized, final_path)
        ffprobe = _require_tool(None, ENV_FFPROBE, "ffprobe")
        qc_report = run_qc(
            project_path, final_path, mode=mode, ffmpeg_path=ffmpeg,
            ffprobe_path=ffprobe, allow_no_audio=allow_no_audio,
        )
        if not qc_report.get("passed"):
            details = "；".join(qc_report.get("errors") or ["未知 QC 失败"])
            raise RuntimeError(f"技术 QC 失败，不交付成片：{details}")
        silent_notice = "本预览无声" if mode == "preview" and audio_path is None else ""
        print(json.dumps({
            "output": str(final_path),
            "qc_report": qc_report.get("report_txt"),
            "contact_sheet": qc_report.get("contact_sheet"),
            "silent_notice": silent_notice,
            "warnings": warnings,
        }, ensure_ascii=False))
        return final_path
    except Exception:
        if version_dir.exists():
            shutil.rmtree(version_dir, ignore_errors=True)
        raise
    finally:
        if not keep_work:
            shutil.rmtree(work, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="渲染仪式主片完整预览或正式片")
    parser.add_argument("--project", required=True, type=Path)
    parser.add_argument("--version", required=True)
    parser.add_argument("--mode", required=True, choices=("preview", "final"))
    parser.add_argument("--allow-no-audio", action="store_true")
    parser.add_argument("--ffmpeg", default=None)
    parser.add_argument("--keep-work", action="store_true")
    args = parser.parse_args(argv)
    try:
        render_project(args.project, args.version, args.mode, args.allow_no_audio, args.ffmpeg or "", args.keep_work)
    except (ValueError, FileExistsError, RuntimeError, OSError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())