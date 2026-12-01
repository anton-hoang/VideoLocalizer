"""Unit & integration tests for Step 8: thumbnail (1280x720, face avoidance) and channel avatar (800x800)."""

from pathlib import Path

from PIL import Image

from app.pipeline.thumbnail import (
    AVATAR_SIZE,
    THUMB_H,
    THUMB_W,
    choose_safe_text_y,
    generate_channel_avatar,
    generate_thumbnail,
)
from app.presets import get_preset_store


def test_choose_safe_text_y_avoids_face_region():
    # Face sits in lower band -> headline should automatically move to top band
    low_face = [(400, 480, 880, 700)]
    y_when_low = choose_safe_text_y(low_face, text_height=120)
    assert y_when_low < 200

    # Face sits in upper band -> headline should automatically stay in bottom band
    high_face = [(400, 20, 880, 260)]
    y_when_high = choose_safe_text_y(high_face, text_height=120)
    assert y_when_high > 450


def test_generate_thumbnail_and_avatar_for_ja_and_kr(sample_video: Path, tmp_path: Path):
    for market, title in [("ja", "神アプデ！新ボスレイド"), ("kr", "대박 업뎃! 신규 보스 레이드")]:
        preset = get_preset_store().get(market)
        thumb_path, frames = generate_thumbnail(
            video_path=sample_video,
            output_path=tmp_path / f"thumb_{market}.png",
            preset=preset,
            headline=title,
            frame_count=2,
        )
        assert thumb_path.exists()
        assert len(frames) == 2
        with Image.open(thumb_path) as im:
            assert im.size == (THUMB_W, THUMB_H)

        avatar_path = generate_channel_avatar(
            video_path=sample_video,
            output_path=tmp_path / f"avatar_{market}.png",
            preset=preset,
            label=market.upper(),
            best_frames=frames,
        )
        assert avatar_path.exists()
        with Image.open(avatar_path) as av:
            assert av.size == (AVATAR_SIZE, AVATAR_SIZE)
