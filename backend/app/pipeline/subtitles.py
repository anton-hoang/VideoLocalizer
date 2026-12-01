"""Step 7: Multilingual SRT/VTT generation and preset-styled ASS hard-subtitle burn-in (sentence & karaoke)."""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any, Callable

from app.config import get_settings
from app.models import Segment, SubtitleStyleMode, VideoMetadata
from app.pipeline.ffmpeg_utils import (
    escape_filter_path,
    get_video_encoder_args,
    run_ffmpeg_with_progress,
)

logger = logging.getLogger(__name__)


def _fmt_srt_time(seconds: float) -> str:
    ms_total = max(0, int(round(seconds * 1000)))
    hrs, rem = divmod(ms_total, 3_600_000)
    mins, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1000)
    return f"{hrs:02d}:{mins:02d}:{secs:02d},{ms:03d}"


def _fmt_vtt_time(seconds: float) -> str:
    return _fmt_srt_time(seconds).replace(",", ".")


def _fmt_ass_time(seconds: float) -> str:
    cs_total = max(0, int(round(seconds * 100)))
    hrs, rem = divmod(cs_total, 360_000)
    mins, rem = divmod(rem, 6_000)
    secs, cs = divmod(rem, 100)
    return f"{hrs:d}:{mins:02d}:{secs:02d}.{cs:02d}"


def _hex_to_ass_color(color_str: str, default_alpha: int = 0) -> str:
    """Convert '#RRGGBB' or '#RRGGBB@0.55' into ASS '&HAABBGGRR' format."""
    raw = (color_str or "#FFFFFF").strip()
    alpha = default_alpha
    if "@" in raw:
        raw, a_str = raw.split("@", 1)
        try:
            opacity = max(0.0, min(1.0, float(a_str)))
            alpha = int(round((1.0 - opacity) * 255))
        except ValueError:
            pass
    raw = raw.lstrip("#")
    if len(raw) != 6:
        raw = "FFFFFF"
    rr, gg, bb = raw[0:2], raw[2:4], raw[4:6]
    return f"&H{alpha:02X}{bb.upper()}{gg.upper()}{rr.upper()}"


def _escape_ass_text(text: str) -> str:
    return text.replace("\\", r"\\").replace("{", r"\{").replace("}", r"\}").replace("\n", r"\N")


def _tokenize_for_karaoke(text: str) -> list[str]:
    """Split text into words (space-separated) or CJK character chunks for smooth karaoke timing."""
    cleaned = text.strip()
    if not cleaned:
        return []
    if " " in cleaned:
        # Preserve trailing spaces on tokens so words don't glue together
        parts = re.findall(r"\S+\s*", cleaned)
        return parts
    # CJK text without spaces: group 1-2 characters per karaoke beat
    return list(cleaned)


def _format_karaoke_line(text: str, duration: float) -> str:
    tokens = _tokenize_for_karaoke(text)
    if not tokens:
        return ""
    total_cs = max(10, int(round(duration * 100)))
    weights = [max(1, len(tok.strip())) for tok in tokens]
    weight_sum = sum(weights)
    allocated = 0
    chunks: list[str] = []
    for idx, (tok, w) in enumerate(zip(tokens, weights)):
        if idx == len(tokens) - 1:
            cs = max(5, total_cs - allocated)
        else:
            cs = max(5, int(round(total_cs * (w / weight_sum))))
            allocated += cs
        chunks.append(f"{{\\kf{cs}}}{_escape_ass_text(tok)}")
    return "".join(chunks)


def _segment_sub_text(seg: Segment) -> str:
    return (seg.subtitle_text or seg.translated_text or seg.text or "").strip()


def generate_srt(segments: list[Segment], output_path: Path | str) -> Path:
    """Write standard UTF-8 SRT subtitle file."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    blocks: list[str] = []
    idx = 1
    for seg in segments:
        txt = _segment_sub_text(seg)
        if not txt or seg.end <= seg.start:
            continue
        blocks.append(f"{idx}\n{_fmt_srt_time(seg.start)} --> {_fmt_srt_time(seg.end)}\n{txt}\n")
        idx += 1
    out.write_text("\n".join(blocks), encoding="utf-8")
    return out


def generate_vtt(segments: list[Segment], output_path: Path | str) -> Path:
    """Write standard UTF-8 WebVTT subtitle file."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    lines = ["WEBVTT", ""]
    for seg in segments:
        txt = _segment_sub_text(seg)
        if not txt or seg.end <= seg.start:
            continue
        lines.append(f"{_fmt_vtt_time(seg.start)} --> {_fmt_vtt_time(seg.end)}")
        lines.append(txt)
        lines.append("")
    out.write_text("\n".join(lines), encoding="utf-8")
    return out


def generate_ass(
    segments: list[Segment],
    preset: dict[str, Any],
    meta: VideoMetadata,
    output_path: Path | str,
    mode: SubtitleStyleMode | str | None = None,
) -> Path:
    """Generate a preset-styled ASS subtitle file anchored bottom-center (Alignment=2).

    Because telop is anchored top-left, bottom-center subtitles never overlap telop badges.
    """
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    sub_cfg = preset.get("subtitles", {})
    font_family = str(preset.get("font", {}).get("family", "Noto Sans"))
    style_mode = SubtitleStyleMode(mode or sub_cfg.get("style_mode", "sentence"))

    scale = max(0.5, meta.height / 1080.0)
    font_size = max(20, int(round(int(sub_cfg.get("font_size", 44)) * scale)))
    outline_w = max(2, int(round(int(sub_cfg.get("outline_width", 4)) * scale)))
    margin_v = max(22, int(round(int(sub_cfg.get("margin_v", 46)) * scale)))
    # Force bottom-center alignment (2) so subtitles never collide with top-left telop
    alignment = int(sub_cfg.get("alignment", 2))

    # For karaoke (\kf), ASS sweeps from SecondaryColour -> PrimaryColour
    if style_mode == SubtitleStyleMode.KARAOKE:
        primary_col = _hex_to_ass_color(str(sub_cfg.get("highlight_color", "#FFE600")))
        secondary_col = _hex_to_ass_color(str(sub_cfg.get("primary_color", "#FFFFFF")))
    else:
        primary_col = _hex_to_ass_color(str(sub_cfg.get("primary_color", "#FFFFFF")))
        secondary_col = _hex_to_ass_color(str(sub_cfg.get("highlight_color", "#FFE600")))

    outline_col = _hex_to_ass_color(str(sub_cfg.get("outline_color", "#000000")))
    back_col = _hex_to_ass_color(str(sub_cfg.get("back_color", "#000000@0.55")))

    header = f"""[Script Info]
Title: VideoLocalizer Subtitles ({preset.get('code', 'default')})
ScriptType: v4.00+
WrapStyle: 0
ScaledBorderAndShadow: yes
PlayResX: {meta.width}
PlayResY: {meta.height}

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{font_family},{font_size},{primary_col},{secondary_col},{outline_col},{back_col},-1,0,0,0,100,100,0,0,1,{outline_w},1,{alignment},40,40,{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events: list[str] = []
    for seg in segments:
        txt = _segment_sub_text(seg)
        if not txt or seg.end <= seg.start:
            continue
        start_str = _fmt_ass_time(seg.start)
        end_str = _fmt_ass_time(seg.end)
        dur = max(0.2, seg.end - seg.start)
        if style_mode == SubtitleStyleMode.KARAOKE:
            body = _format_karaoke_line(txt, dur)
        else:
            body = f"{{\\fad(120,120)}}{_escape_ass_text(txt)}"
        events.append(f"Dialogue: 0,{start_str},{end_str},Default,,0,0,0,,{body}")

    out.write_text(header + "\n".join(events) + "\n", encoding="utf-8")
    logger.info("Generated ASS subtitles (%s mode, %d lines) -> %s", style_mode.value, len(events), out.name)
    return out


def build_burn_subtitles_command(
    input_video: Path | str,
    ass_path: Path | str,
    output_video: Path | str,
    has_audio: bool = True,
    crf: int = 20,
    prefer_nvenc: bool | None = None,
    ffmpeg_bin: str | None = None,
) -> list[str]:
    ff = ffmpeg_bin or get_settings().ffmpeg_bin
    vf = f"ass='{escape_filter_path(ass_path)}'"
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
    if has_audio:
        cmd.extend(["-c:a", "copy"])
    else:
        cmd.append("-an")
    cmd.extend(["-movflags", "+faststart", str(output_video)])
    return cmd


def burn_ass_subtitles(
    input_video: Path | str,
    ass_path: Path | str,
    output_video: Path | str,
    has_audio: bool = True,
    crf: int = 20,
    prefer_nvenc: bool | None = None,
    ffmpeg_bin: str | None = None,
    total_duration: float = 0.0,
    on_progress: Callable[[int, str], None] | None = None,
    cancel_check: Callable[[], None] | None = None,
) -> Path:
    out = Path(output_video)
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = build_burn_subtitles_command(
        input_video=input_video,
        ass_path=ass_path,
        output_video=out,
        has_audio=has_audio,
        crf=crf,
        prefer_nvenc=prefer_nvenc,
        ffmpeg_bin=ffmpeg_bin,
    )
    logger.info("Burning ASS subtitles into %s", out.name)
    run_ffmpeg_with_progress(
        cmd,
        total_duration=total_duration,
        on_progress=on_progress,
        cancel_check=cancel_check,
        timeout=1800,
    )
    return out
