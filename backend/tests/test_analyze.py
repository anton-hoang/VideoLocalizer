"""Unit & integration tests for Step 1: analyze."""

from pathlib import Path

import pytest

from app.pipeline.analyze import analyze_video, build_analyze_command


def test_build_analyze_command():
    cmd = build_analyze_command("demo.mp4", ffprobe_bin="ffprobe")
    assert cmd[0] == "ffprobe"
    assert "-show_streams" in cmd
    assert "-show_format" in cmd
    assert cmd[-1] == "demo.mp4"


def test_analyze_missing_file():
    with pytest.raises(FileNotFoundError):
        analyze_video(Path("non_existent_video_12345.mp4"))


def test_analyze_sample_video(sample_video: Path):
    meta = analyze_video(sample_video)
    assert meta.width == 640
    assert meta.height == 360
    assert 5.5 <= meta.duration <= 6.5
    assert 23.0 <= meta.fps <= 25.0
    assert meta.has_audio is True
    assert meta.video_codec == "h264"
