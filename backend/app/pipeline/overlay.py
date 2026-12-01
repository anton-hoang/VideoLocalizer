"""Step 5: Market-styled telop, 4-second intro title, and outro overlays using drawtext + textfile."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Callable

from app.config import get_settings
from app.models import Segment, VideoMetadata
from app.pipeline.ffmpeg_utils import (
    escape_filter_path,
    get_video_encoder_args,
    normalize_ffmpeg_color,
    run_ffmpeg_with_progress,
    run_subprocess,
)
from app.presets import PresetStore

logger = logging.getLogger(__name__)


def _write_textfile(work_dir: Path, name: str, text: str) -> Path:
    work_dir.mkdir(parents=True, exist_ok=True)
    path = work_dir / name
    # Strip trailing newlines to keep box tight; UTF-8 without BOM
    clean = (text or "").replace("\r\n", "\n").strip()
    path.write_text(clean, encoding="utf-8")
    return path


def _resolve_preset_font(preset: dict[str, Any]) -> str:
    resolved = preset.get("_resolved_font_path")
    if resolved and Path(resolved).exists():
        return resolved
    found = PresetStore.resolve_font_path(preset)
    if found:
        return str(found)
    return ""


def _scale_font_size(base_size: int, video_height: int) -> int:
    """Scale preset 1080p font size proportionally to actual video height."""
    ratio = max(0.45, video_height / 1080.0)
    return max(18, int(round(base_size * ratio)))


def build_overlay_filters(
    segments: list[Segment],
    preset: dict[str, Any],
    meta: VideoMetadata,
    work_dir: Path,
    intro_title: str = "",
    include_outro: bool = True,
) -> list[str]:
    """Generate FFmpeg drawtext filter list using textfile= for every text element.

    - Intro title: centered banner for first 4.0s (clamped to video duration).
    - Telop: top-left market-styled badge per segment (never overlaps bottom-center subtitles).
    - Outro: centered end-card during the final 3.0s (when video is long enough).
    """
    telop_cfg = preset.get("telop", {})
    font_path = _resolve_preset_font(preset)
    font_opt = f"fontfile='{escape_filter_path(font_path)}':" if font_path else ""

    font_size = _scale_font_size(int(telop_cfg.get("font_size", 46)), meta.height)
    intro_font_size = _scale_font_size(int(telop_cfg.get("intro_font_size", 66)), meta.height)
    font_color = normalize_ffmpeg_color(str(telop_cfg.get("font_color", "#FFFFFF")))
    border_color = normalize_ffmpeg_color(str(telop_cfg.get("border_color", "#000000")))
    border_w = max(2, int(round(int(telop_cfg.get("border_width", 4)) * (meta.height / 1080.0))))
    box_color = normalize_ffmpeg_color(str(telop_cfg.get("box_color", "#000000@0.75")))
    box_border = max(6, int(round(int(telop_cfg.get("box_border_width", 14)) * (meta.height / 1080.0))))
    margin_x = max(16, int(round(int(telop_cfg.get("margin_x", 44)) * (meta.width / 1920.0))))
    margin_y = max(16, int(round(int(telop_cfg.get("margin_y", 38)) * (meta.height / 1080.0))))
    style_effect = str(telop_cfg.get("style_effect", ""))

    filters: list[str] = []

    # 1. Intro title (4 seconds by default)
    intro_dur = min(float(telop_cfg.get("intro_duration", 4.0)), max(0.0, meta.duration * 0.45))
    if intro_title.strip() and intro_dur >= 0.5:
        intro_file = _write_textfile(work_dir, "intro_title.txt", intro_title.strip())
        filters.append(
            f"drawtext={font_opt}"
            f"textfile='{escape_filter_path(intro_file)}':"
            f"fontsize={intro_font_size}:"
            f"fontcolor={font_color}:"
            f"borderw={border_w + 1}:bordercolor={border_color}:"
            f"box=1:boxcolor={box_color}:boxborderw={box_border + 6}:"
            f"x=(w-text_w)/2:y=(h-text_h)/2:"
            f"enable='between(t,0,{intro_dur:.3f})'"
        )

    # 2. Per-segment top-left telop
    for idx, seg in enumerate(segments):
        display_text = (seg.telop_text or seg.translated_text or seg.text or "").strip()
        if not display_text:
            continue
        start = max(0.0, float(seg.start))
        end = min(meta.duration, float(seg.end)) if meta.duration > 0 else float(seg.end)
        if end <= start:
            continue

        txt_file = _write_textfile(work_dir, f"telop_{idx:03d}.txt", display_text)

        # Market-specific dynamic motion: Korean preset uses gentle pop/bounce entry
        if style_effect == "pastel_neon_bounce":
            y_expr = f"{margin_y}+max(0,12*sin((t-{start:.3f})*14)*exp(-4*(t-{start:.3f})))"
        else:
            y_expr = str(margin_y)

        filters.append(
            f"drawtext={font_opt}"
            f"textfile='{escape_filter_path(txt_file)}':"
            f"fontsize={font_size}:"
            f"fontcolor={font_color}:"
            f"borderw={border_w}:bordercolor={border_color}:"
            f"box=1:boxcolor={box_color}:boxborderw={box_border}:"
            f"x={margin_x}:y='{y_expr}':"
            f"enable='between(t,{start:.3f},{end:.3f})'"
        )

    # 3. Outro card (last 3s when video duration >= 6s)
    outro_text = str(telop_cfg.get("outro_text", "")).strip()
    outro_dur = float(telop_cfg.get("outro_duration", 3.0))
    if include_outro and outro_text and meta.duration >= max(6.0, outro_dur + 2.0):
        outro_start = max(0.0, meta.duration - outro_dur)
        outro_file = _write_textfile(work_dir, "outro_card.txt", outro_text)
        filters.append(
            f"drawtext={font_opt}"
            f"textfile='{escape_filter_path(outro_file)}':"
            f"fontsize={_scale_font_size(52, meta.height)}:"
            f"fontcolor={font_color}:"
            f"borderw={border_w + 1}:bordercolor={border_color}:"
            f"box=1:boxcolor={box_color}:boxborderw={box_border + 6}:"
            f"x=(w-text_w)/2:y=(h-text_h)/2:"
            f"enable='between(t,{outro_start:.3f},{meta.duration:.3f})'"
        )

    return filters


def build_overlay_command(
    input_video: Path | str,
    output_video: Path | str,
    segments: list[Segment],
    preset: dict[str, Any],
    meta: VideoMetadata,
    work_dir: Path,
    intro_title: str = "",
    include_outro: bool = True,
    crf: int = 20,
    prefer_nvenc: bool | None = None,
    ffmpeg_bin: str | None = None,
) -> list[str]:
    ff = ffmpeg_bin or get_settings().ffmpeg_bin
    filters = build_overlay_filters(
        segments=segments,
        preset=preset,
        meta=meta,
        work_dir=work_dir,
        intro_title=intro_title,
        include_outro=include_outro,
    )
    vf = ",".join(filters) if filters else "null"

    cmd = [
        ff,
        "-y",
        "-hide_banner",
        "-loglevel",
        "warning",
        "-i",
        str(input_video),
        "-vf",
        vf,
        *get_video_encoder_args(crf=crf, preset="fast", prefer_nvenc=prefer_nvenc, ffmpeg_bin=ff),
    ]
    if meta.has_audio:
        cmd.extend(["-c:a", "copy"])
    else:
        cmd.append("-an")
    cmd.extend(["-movflags", "+faststart", str(output_video)])
    return cmd


def apply_overlay(
    input_video: Path | str,
    output_video: Path | str,
    segments: list[Segment],
    preset: dict[str, Any],
    meta: VideoMetadata,
    work_dir: Path,
    intro_title: str = "",
    include_outro: bool = True,
    crf: int = 20,
    prefer_nvenc: bool | None = None,
    ffmpeg_bin: str | None = None,
    on_progress: Callable[[int, str], None] | None = None,
    cancel_check: Callable[[], None] | None = None,
) -> Path:
    """Burn intro title, per-segment telop, and outro card onto video."""
    out = Path(output_video)
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = build_overlay_command(
        input_video=input_video,
        output_video=out,
        segments=segments,
        preset=preset,
        meta=meta,
        work_dir=work_dir,
        intro_title=intro_title,
        include_outro=include_outro,
        crf=crf,
        prefer_nvenc=prefer_nvenc,
        ffmpeg_bin=ffmpeg_bin,
    )
    logger.info("Applying %s overlay (%d segments) -> %s", preset.get("code"), len(segments), out.name)
    run_ffmpeg_with_progress(
        cmd,
        total_duration=meta.duration,
        on_progress=on_progress,
        cancel_check=cancel_check,
        timeout=1800,
    )
    return out


def render_preview_frame(
    input_video: Path | str,
    output_image: Path | str,
    preset: dict[str, Any],
    meta: VideoMetadata,
    work_dir: Path,
    timestamp: float = 2.0,
    zoom: float = 1.15,
    flip: str = "none",
    telop_text: str = "",
    subtitle_text: str = "",
    intro_title: str = "",
    ffmpeg_bin: str | None = None,
) -> Path:
    """Render a single preview PNG frame with transform + telop + sample subtitle for the Review UI."""
    from app.pipeline.transform import build_transform_filter

    ff = ffmpeg_bin or get_settings().ffmpeg_bin
    out = Path(output_image)
    out.parent.mkdir(parents=True, exist_ok=True)
    preview_dir = work_dir / "preview_txt"
    preview_dir.mkdir(parents=True, exist_ok=True)

    filters: list[str] = []
    tf = build_transform_filter(meta.width, meta.height, zoom=zoom, flip=flip)
    if tf != "null":
        filters.append(tf)

    telop_cfg = preset.get("telop", {})
    sub_cfg = preset.get("subtitles", {})
    font_path = _resolve_preset_font(preset)
    font_opt = f"fontfile='{escape_filter_path(font_path)}':" if font_path else ""

    if telop_text.strip():
        t_file = _write_textfile(preview_dir, "preview_telop.txt", telop_text.strip())
        margin_x = max(16, int(round(int(telop_cfg.get("margin_x", 44)) * (meta.width / 1920.0))))
        margin_y = max(16, int(round(int(telop_cfg.get("margin_y", 38)) * (meta.height / 1080.0))))
        filters.append(
            f"drawtext={font_opt}"
            f"textfile='{escape_filter_path(t_file)}':"
            f"fontsize={_scale_font_size(int(telop_cfg.get('font_size', 46)), meta.height)}:"
            f"fontcolor={normalize_ffmpeg_color(str(telop_cfg.get('font_color', '#FFFFFF')))}:"
            f"borderw=4:bordercolor={normalize_ffmpeg_color(str(telop_cfg.get('border_color', '#000000')))}:"
            f"box=1:boxcolor={normalize_ffmpeg_color(str(telop_cfg.get('box_color', '#000000@0.75')))}:boxborderw=14:"
            f"x={margin_x}:y={margin_y}"
        )

    if intro_title.strip():
        i_file = _write_textfile(preview_dir, "preview_intro.txt", intro_title.strip())
        filters.append(
            f"drawtext={font_opt}"
            f"textfile='{escape_filter_path(i_file)}':"
            f"fontsize={_scale_font_size(int(telop_cfg.get('intro_font_size', 62)), meta.height)}:"
            f"fontcolor={normalize_ffmpeg_color(str(telop_cfg.get('font_color', '#FFFFFF')))}:"
            f"borderw=5:bordercolor={normalize_ffmpeg_color(str(telop_cfg.get('border_color', '#000000')))}:"
            f"box=1:boxcolor={normalize_ffmpeg_color(str(telop_cfg.get('box_color', '#000000@0.75')))}:boxborderw=16:"
            f"x=(w-text_w)/2:y=(h-text_h)/2"
        )

    if subtitle_text.strip():
        s_file = _write_textfile(preview_dir, "preview_sub.txt", subtitle_text.strip())
        margin_v = max(24, int(round(int(sub_cfg.get("margin_v", 46)) * (meta.height / 1080.0))))
        filters.append(
            f"drawtext={font_opt}"
            f"textfile='{escape_filter_path(s_file)}':"
            f"fontsize={_scale_font_size(int(sub_cfg.get('font_size', 44)), meta.height)}:"
            f"fontcolor={normalize_ffmpeg_color(str(sub_cfg.get('primary_color', '#FFFFFF')))}:"
            f"borderw=4:bordercolor={normalize_ffmpeg_color(str(sub_cfg.get('outline_color', '#000000')))}:"
            f"box=1:boxcolor={normalize_ffmpeg_color(str(sub_cfg.get('back_color', '#000000@0.55')))}:boxborderw=10:"
            f"x=(w-text_w)/2:y=h-text_h-{margin_v}"
        )

    clamped_ts = min(max(0.0, timestamp), max(0.0, meta.duration - 0.1))
    vf = ",".join(filters) if filters else "null"
    cmd = [
        ff,
        "-y",
        "-hide_banner",
        "-loglevel",
        "warning",
        "-ss",
        f"{clamped_ts:.3f}",
        "-i",
        str(input_video),
        "-frames:v",
        "1",
        "-vf",
        vf,
        str(out),
    ]
    run_subprocess(cmd, timeout=60)
    return out
