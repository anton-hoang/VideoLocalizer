"""Step 10: Final H.264 MP4 export (CRF 20-21, NVENC w/ libx264 fallback), light version, and optional 9:16 vertical."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Callable

from app.config import get_settings
from app.pipeline.ffmpeg_utils import get_video_encoder_args, run_ffmpeg_with_progress

logger = logging.getLogger(__name__)


def build_export_main_command(
    input_video: Path | str,
    output_video: Path | str,
    crf: int = 20,
    has_audio: bool = True,
    prefer_nvenc: bool | None = None,
    ffmpeg_bin: str | None = None,
) -> list[str]:
    """Build command for high-quality main MP4 H.264 export (CRF 20-21)."""
    if not (18 <= crf <= 24):
        raise ValueError(f"Main export CRF should be around 20-21 (allowed 18-24), got {crf}")
    ff = ffmpeg_bin or get_settings().ffmpeg_bin
    cmd = [
        ff,
        "-y",
        "-hide_banner",
        "-loglevel",
        "warning",
        "-i",
        str(input_video),
        *get_video_encoder_args(crf=crf, preset="medium", prefer_nvenc=prefer_nvenc, ffmpeg_bin=ff),
    ]
    if has_audio:
        cmd.extend(["-c:a", "aac", "-b:a", "192k"])
    else:
        cmd.append("-an")
    cmd.extend(["-movflags", "+faststart", str(output_video)])
    return cmd


def build_export_light_command(
    input_video: Path | str,
    output_video: Path | str,
    has_audio: bool = True,
    prefer_nvenc: bool | None = None,
    ffmpeg_bin: str | None = None,
) -> list[str]:
    """Build command for a smaller lightweight MP4 (max 720p, CRF 27, AAC 96k)."""
    ff = ffmpeg_bin or get_settings().ffmpeg_bin
    cmd = [
        ff,
        "-y",
        "-hide_banner",
        "-loglevel",
        "warning",
        "-i",
        str(input_video),
        "-vf",
        "scale=-2:'min(720,ih)'",
        *get_video_encoder_args(crf=27, preset="fast", prefer_nvenc=prefer_nvenc, ffmpeg_bin=ff),
    ]
    if has_audio:
        cmd.extend(["-c:a", "aac", "-b:a", "96k"])
    else:
        cmd.append("-an")
    cmd.extend(["-movflags", "+faststart", str(output_video)])
    return cmd


def build_export_vertical_command(
    input_video: Path | str,
    output_video: Path | str,
    has_audio: bool = True,
    prefer_nvenc: bool | None = None,
    ffmpeg_bin: str | None = None,
) -> list[str]:
    """Build command for a 9:16 vertical Shorts/TikTok/Reels MP4 (1080x1920) with blurred ambient background."""
    ff = ffmpeg_bin or get_settings().ffmpeg_bin
    # Downscale background before blur, then upscale back to 1080x1920 (visually identical blur, ~15x faster!)
    fc = (
        "[0:v]split=2[bg][fg];"
        "[bg]scale=180:320:force_original_aspect_ratio=increase,crop=180:320,boxblur=6:2,scale=1080:1920:flags=bilinear[bg_blur];"
        "[fg]scale=1080:-2:force_original_aspect_ratio=decrease[fg_scaled];"
        "[bg_blur][fg_scaled]overlay=(W-w)/2:(H-h)/2[vout]"
    )
    cmd = [
        ff,
        "-y",
        "-hide_banner",
        "-loglevel",
        "warning",
        "-i",
        str(input_video),
        "-filter_complex",
        fc,
        "-map",
        "[vout]",
    ]
    if has_audio:
        cmd.extend(["-map", "0:a:0", "-c:a", "aac", "-b:a", "160k"])
    else:
        cmd.append("-an")
    cmd.extend(
        [
            *get_video_encoder_args(crf=21, preset="fast", prefer_nvenc=prefer_nvenc, ffmpeg_bin=ff),
            "-movflags",
            "+faststart",
            str(output_video),
        ]
    )
    return cmd


def export_videos(
    input_video: Path | str,
    output_dir: Path | str,
    basename: str,
    has_audio: bool = True,
    crf: int = 20,
    export_light: bool = True,
    export_vertical: bool = False,
    prefer_nvenc: bool | None = None,
    ffmpeg_bin: str | None = None,
    copy_main_video: bool = False,
    total_duration: float = 0.0,
    on_progress: Callable[[int, str], None] | None = None,
    cancel_check: Callable[[], None] | None = None,
) -> dict[str, Path | None]:
    """Export final MP4 (CRF 20-21), optional light version, and optional 9:16 vertical version."""
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    ff = ffmpeg_bin or get_settings().ffmpeg_bin

    main_path = out_dir / f"{basename}_final.mp4"
    if copy_main_video:
        main_cmd = [
            ff,
            "-y",
            "-hide_banner",
            "-loglevel",
            "warning",
            "-i",
            str(input_video),
            "-c:v",
            "copy",
        ]
        if has_audio:
            main_cmd.extend(["-c:a", "aac", "-b:a", "192k"])
        else:
            main_cmd.append("-an")
        main_cmd.extend(["-movflags", "+faststart", str(main_path)])
    else:
        main_cmd = build_export_main_command(
            input_video, main_path, crf=crf, has_audio=has_audio, prefer_nvenc=prefer_nvenc, ffmpeg_bin=ffmpeg_bin
        )

    run_ffmpeg_with_progress(
        main_cmd,
        total_duration=total_duration,
        on_progress=(lambda p, sp: on_progress(int(p * 0.45), f"bản chính ({sp})") if on_progress else None),
        cancel_check=cancel_check,
        timeout=3600,
    )
    logger.info("Exported main MP4 -> %s", main_path.name)

    light_path: Path | None = None
    if export_light:
        light_path = out_dir / f"{basename}_light.mp4"
        run_ffmpeg_with_progress(
            build_export_light_command(
                input_video, light_path, has_audio=has_audio, prefer_nvenc=prefer_nvenc, ffmpeg_bin=ffmpeg_bin
            ),
            total_duration=total_duration,
            on_progress=(lambda p, sp: on_progress(45 + int(p * 0.35), f"bản nén nhẹ ({sp})") if on_progress else None),
            cancel_check=cancel_check,
            timeout=3600,
        )
        logger.info("Exported light MP4 -> %s", light_path.name)

    vertical_path: Path | None = None
    if export_vertical:
        vertical_path = out_dir / f"{basename}_vertical_9x16.mp4"
        run_ffmpeg_with_progress(
            build_export_vertical_command(
                input_video, vertical_path, has_audio=has_audio, prefer_nvenc=prefer_nvenc, ffmpeg_bin=ffmpeg_bin
            ),
            total_duration=total_duration,
            on_progress=(lambda p, sp: on_progress(80 + int(p * 0.20), f"bản dọc 9:16 ({sp})") if on_progress else None),
            cancel_check=cancel_check,
            timeout=3600,
        )
        logger.info("Exported 9:16 vertical MP4 -> %s", vertical_path.name)

    return {
        "final": main_path,
        "light": light_path,
        "vertical": vertical_path,
    }
