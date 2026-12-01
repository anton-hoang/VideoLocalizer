"""Step 4: Geometric transforms (center zoom & flip) executed BEFORE text overlays."""

from __future__ import annotations

import logging
from pathlib import Path

from typing import Callable

from app.config import get_settings
from app.models import FlipMode, VideoMetadata
from app.pipeline.ffmpeg_utils import get_video_encoder_args, run_ffmpeg_with_progress

logger = logging.getLogger(__name__)


def build_transform_filter(
    width: int,
    height: int,
    zoom: float = 1.15,
    flip: FlipMode | str = FlipMode.NONE,
) -> str:
    """Build FFmpeg video filter string for center-crop zoom + scale back + optional flip.

    This filter MUST be applied before overlay/drawtext so text is never mirrored.
    """
    if not (1.0 <= zoom <= 1.5):
        raise ValueError(f"Zoom factor must be between 1.0 and 1.5, got {zoom}")

    flip_mode = FlipMode(flip) if isinstance(flip, str) else flip
    filters: list[str] = []

    if zoom > 1.0001:
        # Crop around center (ensure even dimensions for yuv420p compatibility), then scale back
        crop_w = max(2, int((width / zoom) // 2) * 2)
        crop_h = max(2, int((height / zoom) // 2) * 2)
        crop_x = max(0, (width - crop_w) // 2)
        crop_y = max(0, (height - crop_h) // 2)
        filters.append(f"crop={crop_w}:{crop_h}:{crop_x}:{crop_y}")
        filters.append(f"scale={width}:{height}:flags=lanczos")

    if flip_mode == FlipMode.HORIZONTAL:
        filters.append("hflip")
    elif flip_mode == FlipMode.VERTICAL:
        filters.append("vflip")

    return ",".join(filters) if filters else "null"


def build_transform_command(
    input_video: Path | str,
    output_video: Path | str,
    meta: VideoMetadata,
    zoom: float = 1.15,
    flip: FlipMode | str = FlipMode.NONE,
    crf: int = 20,
    prefer_nvenc: bool | None = None,
    ffmpeg_bin: str | None = None,
) -> list[str]:
    ff = ffmpeg_bin or get_settings().ffmpeg_bin
    vf = build_transform_filter(meta.width, meta.height, zoom=zoom, flip=flip)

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


def transform_video(
    input_video: Path | str,
    output_video: Path | str,
    meta: VideoMetadata,
    zoom: float = 1.15,
    flip: FlipMode | str = FlipMode.NONE,
    crf: int = 20,
    prefer_nvenc: bool | None = None,
    ffmpeg_bin: str | None = None,
    on_progress: Callable[[int, str], None] | None = None,
    cancel_check: Callable[[], None] | None = None,
) -> Path:
    """Apply zoom & flip to input_video and write transformed output_video."""
    out = Path(output_video)
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = build_transform_command(
        input_video=input_video,
        output_video=out,
        meta=meta,
        zoom=zoom,
        flip=flip,
        crf=crf,
        prefer_nvenc=prefer_nvenc,
        ffmpeg_bin=ffmpeg_bin,
    )
    logger.info("Transforming video (zoom=%.2f, flip=%s) -> %s", zoom, flip, out.name)
    run_ffmpeg_with_progress(
        cmd,
        total_duration=meta.duration,
        on_progress=on_progress,
        cancel_check=cancel_check,
        timeout=1800,
    )
    return out
