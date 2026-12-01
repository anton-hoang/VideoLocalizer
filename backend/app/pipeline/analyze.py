"""Step 1: Video analysis via ffprobe (duration, resolution, fps, audio presence)."""

from __future__ import annotations

import json
import logging
from fractions import Fraction
from pathlib import Path

from app.config import get_settings
from app.models import VideoMetadata
from app.pipeline.ffmpeg_utils import FFmpegError, run_subprocess

logger = logging.getLogger(__name__)


def _parse_fps(raw_rate: str | None) -> float:
    if not raw_rate or raw_rate in ("0/0", "N/A"):
        return 30.0
    try:
        return round(float(Fraction(raw_rate)), 3)
    except Exception:
        return 30.0


def build_analyze_command(video_path: Path | str, ffprobe_bin: str | None = None) -> list[str]:
    bin_path = ffprobe_bin or get_settings().ffprobe_bin
    return [
        bin_path,
        "-v",
        "quiet",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(video_path),
    ]


def analyze_video(video_path: Path | str, ffprobe_bin: str | None = None) -> VideoMetadata:
    """Inspect a video file using ffprobe and return structured VideoMetadata."""
    path = Path(video_path)
    if not path.exists():
        raise FileNotFoundError(f"Video file not found: {path}")

    cmd = build_analyze_command(path, ffprobe_bin=ffprobe_bin)
    proc = run_subprocess(cmd, timeout=30)
    try:
        payload = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise FFmpegError(f"Invalid JSON from ffprobe: {exc}") from exc

    streams = payload.get("streams", [])
    fmt = payload.get("format", {})

    video_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)

    if not video_stream:
        raise FFmpegError(f"No video stream found in {path}")

    duration = float(
        fmt.get("duration")
        or video_stream.get("duration")
        or 0.0
    )
    width = int(video_stream.get("width") or 0)
    height = int(video_stream.get("height") or 0)
    fps = _parse_fps(video_stream.get("avg_frame_rate") or video_stream.get("r_frame_rate"))
    bitrate = int(fmt.get("bit_rate") or video_stream.get("bit_rate") or 0)

    meta = VideoMetadata(
        duration=round(duration, 3),
        width=width,
        height=height,
        fps=fps,
        has_audio=audio_stream is not None,
        video_codec=str(video_stream.get("codec_name") or ""),
        audio_codec=str(audio_stream.get("codec_name") or "") if audio_stream else "",
        bitrate=bitrate,
    )
    logger.info(
        "Analyzed %s: %dx%d @ %.2ffps, duration=%.2fs, has_audio=%s",
        path.name,
        meta.width,
        meta.height,
        meta.fps,
        meta.duration,
        meta.has_audio,
    )
    return meta
