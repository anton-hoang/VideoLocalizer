"""Unit & integration tests for Step 6: TTSProvider, duration fit (<=1.15x / shorten), and BGM ducking."""

from pathlib import Path

from app.models import Segment
from app.pipeline.analyze import analyze_video
from app.pipeline.llm_client import MockLLMClient
from app.pipeline.voice import (
    MAX_TEMPO_RATIO,
    VOICE_CLONING_SUPPORTED,
    EdgeTTSProvider,
    MockTTSProvider,
    TTSProvider,
    apply_voiceover,
    build_ducking_mix_command,
    probe_audio_duration,
    synthesize_fitted_segment,
)
from app.presets import get_preset_store


def test_tts_provider_abstraction_and_no_voice_cloning():
    assert issubclass(EdgeTTSProvider, TTSProvider)
    assert issubclass(MockTTSProvider, TTSProvider)
    assert VOICE_CLONING_SUPPORTED is False


def test_duration_fit_uses_atempo_within_1_15x_and_shortens_when_longer(tmp_path: Path):
    preset = get_preset_store().get("us")
    provider = MockTTSProvider(seconds_per_char=0.10)  # 20 chars -> 2.0s

    # Case 1: 2.2s text in 2.0s slot -> ratio 1.10 <= 1.15 -> sped up via atempo without shortening
    wav1, text1, tempo1 = synthesize_fitted_segment(
        text="A" * 22,
        target_duration=2.0,
        output_wav=tmp_path / "fit1.wav",
        preset=preset,
        tts_provider=provider,
        llm_client=MockLLMClient(),
    )
    assert wav1.exists()
    assert text1 == "A" * 22
    assert 1.0 < tempo1 <= MAX_TEMPO_RATIO

    # Case 2: 5.0s text in 2.0s slot -> ratio 2.5 > 1.15 -> LLM shortens text & tempo <= 1.15
    long_line = "This is an extraordinarily long game update description that needs shortening immediately"
    wav2, text2, tempo2 = synthesize_fitted_segment(
        text=long_line,
        target_duration=2.0,
        output_wav=tmp_path / "fit2.wav",
        preset=preset,
        tts_provider=provider,
        llm_client=MockLLMClient(),
    )
    assert wav2.exists()
    assert len(text2) < len(long_line)
    assert tempo2 <= MAX_TEMPO_RATIO
    assert probe_audio_duration(wav2) <= 2.4


def test_build_ducking_mix_command_contains_sidechaincompress():
    cmd = build_ducking_mix_command("in.mp4", "voice.wav", "out.mp4", has_original_audio=True, ffmpeg_bin="ffmpeg")
    assert "-filter_complex" in cmd
    fc = cmd[cmd.index("-filter_complex") + 1]
    assert "sidechaincompress" in fc
    assert "amix=inputs=2" in fc


def test_apply_voiceover_integration_with_ducking(sample_video: Path, tmp_path: Path):
    meta = analyze_video(sample_video)
    preset = get_preset_store().get("ja")
    segments = [
        Segment(id=1, start=0.5, end=3.0, text="New Boss Raid", translated_text="新ボスレイド開幕"),
        Segment(id=2, start=3.2, end=5.5, text="Shadow Blade Skin", translated_text="Shadow Blade 新スキン"),
    ]
    out_vid, voice_wav, updated = apply_voiceover(
        input_video=sample_video,
        output_video=tmp_path / "voiced_ja.mp4",
        segments=segments,
        preset=preset,
        meta=meta,
        work_dir=tmp_path / "voice_work",
        tts_provider=MockTTSProvider(),
        llm_client=MockLLMClient(),
    )
    assert out_vid.exists() and out_vid.stat().st_size > 1000
    assert voice_wav.exists() and voice_wav.stat().st_size > 1000
    assert all(s.narration_text for s in updated)
    out_meta = analyze_video(out_vid)
    assert out_meta.has_audio is True
