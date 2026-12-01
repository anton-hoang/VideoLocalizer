"""Unit & integration tests for Step 5: overlay (drawtext with textfile, intro, outro)."""

from pathlib import Path

from app.models import Segment, VideoMetadata
from app.pipeline.analyze import analyze_video
from app.pipeline.overlay import (
    apply_overlay,
    build_overlay_command,
    build_overlay_filters,
    render_preview_frame,
)
from app.presets import get_preset_store


def test_overlay_uses_textfile_for_special_chars(tmp_path: Path):
    preset = get_preset_store().get("ja")
    meta = VideoMetadata(duration=12.0, width=1920, height=1080, fps=60.0, has_audio=True)
    segments = [
        Segment(
            id=1,
            start=1.0,
            end=5.0,
            text="New Boss: Shadow's 100% Wrath!",
            telop_text="【速報】ボス: 100% 覚醒 'Shadow'!",
        ),
        Segment(
            id=2,
            start=5.5,
            end=9.0,
            text="Battle Pass",
            telop_text="バトルパス報酬まとめ",
        ),
    ]
    filters = build_overlay_filters(
        segments=segments,
        preset=preset,
        meta=meta,
        work_dir=tmp_path,
        intro_title="神アプデ完全解説!",
        include_outro=True,
    )
    # 1 intro + 2 telops + 1 outro
    assert len(filters) == 4
    for flt in filters:
        assert "drawtext=" in flt
        assert "textfile=" in flt
        # Ensure raw text= is NOT used (prevents ffmpeg escaping bugs)
        assert ":text=" not in flt
    # Verify textfile actually contains the unescaped special characters
    assert "100% 覚醒 'Shadow'!" in (tmp_path / "telop_000.txt").read_text(encoding="utf-8")


def test_build_overlay_command_structure(tmp_path: Path):
    preset = get_preset_store().get("vn")
    meta = VideoMetadata(duration=10.0, width=1280, height=720, fps=30.0, has_audio=True)
    segments = [Segment(id=1, start=0.5, end=4.0, telop_text="Cập nhật Boss mới cực khủng!")]
    cmd = build_overlay_command(
        input_video="transformed.mp4",
        output_video="overlay.mp4",
        segments=segments,
        preset=preset,
        meta=meta,
        work_dir=tmp_path,
        intro_title="TỔNG HỢP UPDATE MÙA 5",
        prefer_nvenc=False,
        ffmpeg_bin="ffmpeg",
    )
    assert cmd[0] == "ffmpeg"
    assert "-vf" in cmd
    vf = cmd[cmd.index("-vf") + 1]
    assert "textfile=" in vf
    assert "between(t,0,4.000)" in vf


def test_overlay_and_preview_integration(sample_video: Path, tmp_path: Path):
    meta = analyze_video(sample_video)
    preset = get_preset_store().get("vn")
    segments = [
        Segment(id=1, start=0.5, end=3.0, telop_text="Đột kích Boss mới!"),
        Segment(id=2, start=3.2, end=5.5, telop_text="Trang phục Shadow Blade"),
    ]
    out_vid = tmp_path / "overlay_vn.mp4"
    apply_overlay(
        input_video=sample_video,
        output_video=out_vid,
        segments=segments,
        preset=preset,
        meta=meta,
        work_dir=tmp_path / "txt",
        intro_title="CẬP NHẬT MÙA 5",
        prefer_nvenc=False,
    )
    assert out_vid.exists() and out_vid.stat().st_size > 1000

    preview_img = tmp_path / "preview.png"
    render_preview_frame(
        input_video=sample_video,
        output_image=preview_img,
        preset=preset,
        meta=meta,
        work_dir=tmp_path / "prev",
        timestamp=2.0,
        zoom=1.15,
        flip="horizontal",
        telop_text="Đột kích Boss mới!",
        subtitle_text="Trải nghiệm chế độ Đột kích Boss hoàn toàn mới!",
    )
    assert preview_img.exists() and preview_img.stat().st_size > 1000
