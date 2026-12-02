"""Unit & integration tests for ~1-minute 9:16 Shorts Highlights selection & rendering."""

from pathlib import Path

from app.models import HighlightClip, Segment, VideoMetadata
from app.pipeline.analyze import analyze_video
from app.pipeline.highlights import (
    build_shorts_highlights_command,
    create_shorts_highlights,
    select_highlight_clips,
)


def test_select_highlight_clips_respects_budget_and_pinned_segments():
    meta = VideoMetadata(duration=400.0, width=1920, height=1080, fps=60.0, has_audio=True)
    # 20 segments of 20s each across a 400s showcase video
    segments = [
        Segment(
            id=i + 1,
            start=i * 20.0,
            end=(i + 1) * 20.0,
            text="Ultimate Finisher Boss" if i in (3, 12) else f"Gameplay Move {i + 1}",
            is_highlight=(i == 17),  # User pinned segment #18
        )
        for i in range(20)
    ]
    # Deterministic visual & audio intensity arrays (400 seconds)
    vis = [0.2] * 400
    aud = [0.2] * 400
    for peak_sec in (65, 145, 245, 345):
        for s in range(peak_sec, min(400, peak_sec + 8)):
            vis[s] = 0.95
            aud[s] = 0.90

    clips = select_highlight_clips(
        video_path="unused.mp4",
        meta=meta,
        segments=segments,
        target_duration=58.0,
        visual_scores=vis,
        audio_scores=aud,
    )
    total_dur = sum(c.end - c.start for c in clips)
    assert len(clips) >= 6
    assert 40.0 <= total_dur <= 58.5
    # Must be ordered chronologically
    assert [c.start for c in clips] == sorted(c.start for c in clips)
    # Pinned segment #18 (340s-360s) MUST be included
    assert any(340.0 <= c.start < 360.0 for c in clips)
    # Non-overlapping
    for a, b in zip(clips, clips[1:]):
        assert a.end <= b.start + 0.25


def test_build_shorts_highlights_command_structure():
    clips = [
        HighlightClip(start=2.0, end=8.0, score=0.9, label="Boss Intro"),
        HighlightClip(start=25.0, end=31.0, score=0.95, label="Ultimate Finisher"),
    ]
    cmd = build_shorts_highlights_command(
        input_video="in.mp4",
        output_video="shorts.mp4",
        clips=clips,
        has_audio=True,
        prefer_nvenc=False,
        ffmpeg_bin="ffmpeg",
    )
    assert "-filter_complex" in cmd
    fc = cmd[cmd.index("-filter_complex") + 1]
    assert "trim=start=2.000:end=8.000" in fc
    assert "trim=start=25.000:end=31.000" in fc
    assert "concat=n=2:v=1:a=1" in fc
    assert "scale=1080:1920" in fc
    assert "boxblur" in fc


def test_create_shorts_highlights_integration(sample_video: Path, tmp_path: Path):
    meta = analyze_video(sample_video)
    segments = [
        Segment(id=1, start=0.0, end=3.0, text="New Boss Raid"),
        Segment(id=2, start=3.0, end=6.0, text="Shadow Blade Finisher"),
    ]
    out, clips = create_shorts_highlights(
        input_video=sample_video,
        output_video=tmp_path / "shorts_9x16.mp4",
        meta=meta,
        segments=segments,
        target_duration=58.0,
        prefer_nvenc=False,
    )
    assert out.exists() and out.stat().st_size > 1000
    assert len(clips) >= 1
    out_meta = analyze_video(out)
    assert out_meta.width == 1080
    assert out_meta.height == 1920
    assert out_meta.has_audio is True
