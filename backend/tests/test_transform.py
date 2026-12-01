"""Unit & integration tests for Step 4: transform (zoom & flip before overlay)."""

from pathlib import Path

import pytest

from app.models import FlipMode, VideoMetadata
from app.pipeline.analyze import analyze_video
from app.pipeline.transform import build_transform_command, build_transform_filter, transform_video


def test_build_transform_filter_zoom_and_hflip():
    vf = build_transform_filter(1920, 1080, zoom=1.15, flip=FlipMode.HORIZONTAL)
    assert "crop=" in vf
    assert "scale=1920:1080:flags=lanczos" in vf
    assert vf.endswith(",hflip")


def test_build_transform_filter_vflip_no_zoom():
    vf = build_transform_filter(1280, 720, zoom=1.0, flip=FlipMode.VERTICAL)
    assert vf == "vflip"


def test_build_transform_filter_noop():
    assert build_transform_filter(1280, 720, zoom=1.0, flip=FlipMode.NONE) == "null"


def test_build_transform_filter_invalid_zoom():
    with pytest.raises(ValueError):
        build_transform_filter(1920, 1080, zoom=1.8)
    with pytest.raises(ValueError):
        build_transform_filter(1920, 1080, zoom=0.9)


def test_build_transform_command_args():
    meta = VideoMetadata(duration=10.0, width=1920, height=1080, fps=60.0, has_audio=True)
    cmd = build_transform_command(
        "in.mp4",
        "out.mp4",
        meta,
        zoom=1.2,
        flip=FlipMode.HORIZONTAL,
        prefer_nvenc=False,
        ffmpeg_bin="ffmpeg",
    )
    assert cmd[0] == "ffmpeg"
    assert "-vf" in cmd
    vf_val = cmd[cmd.index("-vf") + 1]
    assert "crop=1600:900:160:90" in vf_val
    assert "scale=1920:1080" in vf_val
    assert "hflip" in vf_val
    assert "libx264" in cmd
    assert "-c:a" in cmd


def test_transform_video_integration(sample_video: Path, tmp_path: Path):
    meta = analyze_video(sample_video)
    out = tmp_path / "transformed.mp4"
    result = transform_video(sample_video, out, meta, zoom=1.15, flip=FlipMode.HORIZONTAL, prefer_nvenc=False)
    assert result.exists() and result.stat().st_size > 1000
    out_meta = analyze_video(result)
    assert out_meta.width == meta.width
    assert out_meta.height == meta.height
    assert out_meta.has_audio is True
