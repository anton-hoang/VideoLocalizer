"""Unit & integration tests for Step 10: export (H.264 CRF 20-21, light, 9:16 vertical)."""

from pathlib import Path

import pytest

from app.pipeline.analyze import analyze_video
from app.pipeline.export import (
    build_export_light_command,
    build_export_main_command,
    build_export_vertical_command,
    export_videos,
)


def test_build_export_commands_flags():
    main_cmd = build_export_main_command("in.mp4", "final.mp4", crf=21, prefer_nvenc=False, ffmpeg_bin="ffmpeg")
    assert "libx264" in main_cmd
    assert "-crf" in main_cmd and main_cmd[main_cmd.index("-crf") + 1] == "21"
    assert "+faststart" in main_cmd

    light_cmd = build_export_light_command("in.mp4", "light.mp4", prefer_nvenc=False, ffmpeg_bin="ffmpeg")
    assert "-crf" in light_cmd and light_cmd[light_cmd.index("-crf") + 1] == "27"

    vert_cmd = build_export_vertical_command("in.mp4", "vert.mp4", prefer_nvenc=False, ffmpeg_bin="ffmpeg")
    assert "-filter_complex" in vert_cmd
    fc = vert_cmd[vert_cmd.index("-filter_complex") + 1]
    assert "1080:1920" in fc
    assert "boxblur" in fc


def test_export_invalid_crf_raises():
    with pytest.raises(ValueError):
        build_export_main_command("in.mp4", "out.mp4", crf=35, prefer_nvenc=False)


def test_export_videos_integration(sample_video: Path, tmp_path: Path):
    res = export_videos(
        input_video=sample_video,
        output_dir=tmp_path,
        basename="demo_vn",
        has_audio=True,
        crf=21,
        export_light=True,
        export_vertical=True,
        prefer_nvenc=False,
    )
    assert res["final"] and res["final"].exists()
    assert res["light"] and res["light"].exists()
    assert res["vertical"] and res["vertical"].exists()

    vert_meta = analyze_video(res["vertical"])
    assert vert_meta.width == 1080
    assert vert_meta.height == 1920
    assert vert_meta.has_audio is True
