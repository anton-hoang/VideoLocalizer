"""Unit tests for Stage 3: translate (glossary enforcement) and metadata (3 titles, source credit, AI disclosure)."""

import pytest

from app.glossary import load_glossary
from app.models import Segment
from app.pipeline.llm_client import MockLLMClient
from app.pipeline.metadata import generate_metadata
from app.pipeline.translate import translate_segments
from app.presets import get_preset_store


@pytest.mark.parametrize("market,expected_boss", [
    ("ja", "ボスレイド"),
    ("kr", "보스 레이드"),
    ("vn", "Đột kích Boss"),
    ("us", "Boss Raid"),
])
def test_translate_respects_glossary_and_preserves_proper_nouns(market: str, expected_boss: str):
    preset = get_preset_store().get(market)
    glossary = load_glossary("default_game")
    segments = [
        Segment(id=1, start=0.0, end=4.0, text="New Boss Raid in Aether Arena"),
        Segment(id=2, start=4.0, end=8.0, text="Shadow Blade New Skin"),
        Segment(id=3, start=8.0, end=12.0, text="Season 5 Battle Pass"),
    ]
    translated = translate_segments(segments, preset, glossary=glossary, llm_client=MockLLMClient())
    assert len(translated) == 3

    # Glossary translated term present
    assert expected_boss in translated[0].translated_text
    # Proper nouns marked keep_original MUST be preserved verbatim
    assert "Aether Arena" in translated[0].translated_text
    assert "Shadow Blade" in translated[1].translated_text
    assert translated[1].telop_text != ""
    assert translated[1].subtitle_text != ""


def test_metadata_generates_3_titles_features_source_credit_and_ai_disclosure():
    preset = get_preset_store().get("vn")
    segments = [
        Segment(id=1, start=0.0, end=4.0, text="New Boss Raid", translated_text="Đột kích Boss mới"),
        Segment(id=2, start=4.0, end=8.0, text="Shadow Blade", translated_text="Trang phục Shadow Blade"),
    ]
    meta = generate_metadata(
        segments=segments,
        preset=preset,
        filename="showcase.mp4",
        video_source="https://example.com/official-game-trailer",
        has_synthetic_voice=True,
        llm_client=MockLLMClient(),
    )
    assert len(meta.titles) == 3
    assert len(meta.hashtags) >= 3
    assert len(meta.features) == 2
    assert "00:00 - Đột kích Boss mới" in meta.description
    assert "00:04 - Trang phục Shadow Blade" in meta.description
    assert "Nguồn video: https://example.com/official-game-trailer" in meta.description
    assert meta.source_credit_included is True
    assert meta.ai_voice_disclosure_included is True
    assert "AI" in meta.description
