"""Unit & integration tests for Step 7: SRT, VTT, ASS (sentence & karaoke) and hard-sub burn-in."""

from pathlib import Path

from app.models import Segment, SubtitleStyleMode, VideoMetadata
from app.pipeline.analyze import analyze_video
from app.pipeline.subtitles import (
    burn_ass_subtitles,
    generate_ass,
    generate_srt,
    generate_vtt,
)
from app.presets import get_preset_store


def test_generate_srt_and_vtt(tmp_path: Path):
    segments = [
        Segment(id=1, start=0.0, end=2.5, subtitle_text="Chào mừng đến với bản cập nhật Mùa 5!"),
        Segment(id=2, start=2.5, end=5.75, subtitle_text="Trang phục Shadow Blade cực ngầu!"),
    ]
    srt = generate_srt(segments, tmp_path / "out.srt")
    vtt = generate_vtt(segments, tmp_path / "out.vtt")

    srt_content = srt.read_text(encoding="utf-8")
    assert "00:00:00,000 --> 00:00:02,500" in srt_content
    assert "00:00:02,500 --> 00:00:05,750" in srt_content
    assert "Shadow Blade" in srt_content

    vtt_content = vtt.read_text(encoding="utf-8")
    assert vtt_content.startswith("WEBVTT")
    assert "00:00:00.000 --> 00:00:02.500" in vtt_content


def test_generate_ass_karaoke_and_sentence_alignment(tmp_path: Path):
    meta = VideoMetadata(duration=6.0, width=1280, height=720, fps=30.0, has_audio=True)

    # Karaoke mode for Japanese (CJK tokenization)
    ja_preset = get_preset_store().get("ja")
    ja_segs = [Segment(id=1, start=0.5, end=3.5, subtitle_text="新ボスレイド開幕")]
    ass_ja = generate_ass(ja_segs, ja_preset, meta, tmp_path / "ja.ass", mode=SubtitleStyleMode.KARAOKE)
    ja_text = ass_ja.read_text(encoding="utf-8")
    assert "{\\kf" in ja_text
    assert ",2,40,40," in ja_text  # Alignment=2 (bottom-center)

    # Sentence mode for Vietnamese
    vn_preset = get_preset_store().get("vn")
    vn_segs = [Segment(id=1, start=0.5, end=3.5, subtitle_text="Cập nhật Boss mới cực khủng")]
    ass_vn = generate_ass(vn_segs, vn_preset, meta, tmp_path / "vn.ass", mode=SubtitleStyleMode.SENTENCE)
    vn_text = ass_vn.read_text(encoding="utf-8")
    assert "{\\fad(120,120)}" in vn_text
    assert ",2,40,40," in vn_text


def test_burn_ass_subtitles_integration(sample_video: Path, tmp_path: Path):
    meta = analyze_video(sample_video)
    preset = get_preset_store().get("us")
    segments = [
        Segment(id=1, start=0.5, end=3.0, subtitle_text="Huge New Boss Raid Update!"),
        Segment(id=2, start=3.2, end=5.5, subtitle_text="Unlock Shadow Blade Skin Now!"),
    ]
    ass_path = generate_ass(segments, preset, meta, tmp_path / "us.ass", mode=SubtitleStyleMode.KARAOKE)
    out_vid = burn_ass_subtitles(
        sample_video,
        ass_path,
        tmp_path / "subbed.mp4",
        has_audio=meta.has_audio,
        prefer_nvenc=False,
    )
    assert out_vid.exists() and out_vid.stat().st_size > 1000
