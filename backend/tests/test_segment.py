"""Unit & integration tests for Step 2: segment (OCR preprocessing, fuzzy grouping, manual mode)."""

from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from app.models import Segment
from app.pipeline.segment import (
    detect_segments,
    group_ocr_samples,
    preprocess_caption_frame,
    sample_video_frames,
)


def test_group_ocr_samples_merges_noisy_variants_and_dropouts():
    # Simulated noisy per-second OCR readings from a 12s game update video
    raw_samples = [
        (0.0, "NEW BOSS RAID"),
        (1.0, "NEW B0SS RAID"),     # OCR typo '0' vs 'O'
        (2.0, ""),                  # 1-second occlusion/flash dropout
        (3.0, "NEW BOSS RA1D"),     # OCR typo '1' vs 'I'
        (4.0, "SHADOW BLADE SKIN"),
        (5.0, "SHADOW BLADE SK1N"),
        (6.0, "SHADOW BLADE SKIN"),
        (7.0, "SHADOW BLADE SKIN"),
        (8.0, "SEASON 5 BATTLE PASS"),
        (9.0, "SEASON 5 BATTLE PASS"),
        (10.0, "SEAS0N 5 BATTLE PASS"),
        (11.0, "SEASON 5 BATTLE PASS"),
    ]
    segments = group_ocr_samples(raw_samples, similarity_threshold=0.75)
    assert len(segments) == 3

    assert segments[0].start == 0.0
    assert segments[0].end == 4.0
    assert "BOSS" in segments[0].text.upper() or "B0SS" in segments[0].text.upper()

    assert segments[1].start == 4.0
    assert segments[1].end == 8.0
    assert segments[1].text == "SHADOW BLADE SKIN"

    assert segments[2].start == 8.0
    assert segments[2].end == 12.0
    assert segments[2].text == "SEASON 5 BATTLE PASS"


def test_preprocess_isolates_white_text_with_black_outline():
    # Create a busy colorful game frame with bright white text + black outline at top-left
    img = Image.new("RGB", (640, 360), (40, 120, 200))
    draw = ImageDraw.Draw(img)
    # Add colorful noisy background rectangles
    draw.rectangle([0, 0, 320, 90], fill=(180, 70, 50))
    draw.rectangle([100, 10, 260, 70], fill=(70, 190, 90))
    # Draw realistic-sized white text with black stroke in top-left ROI
    try:
        font = ImageFont.truetype("C:/Windows/Fonts/arialbd.ttf", 28)
    except OSError:
        font = ImageFont.load_default()
    draw.text((20, 18), "BOSS RAID", font=font, fill=(255, 255, 255), stroke_width=3, stroke_fill=(0, 0, 0))

    bgr = cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)
    binary = preprocess_caption_frame(bgr)

    # Preprocessed output is black text (0) on white background (255)
    assert binary.ndim == 2
    black_ratio = np.count_nonzero(binary < 128) / binary.size
    # Text should occupy a small, clean fraction (neither empty nor noisy full-screen)
    assert 0.0005 < black_ratio < 0.25


def test_detect_segments_manual_mode_bypasses_ocr(sample_video: Path):
    manual = [
        Segment(start=0.0, end=3.0, text="Manual Caption 1"),
        Segment(start=3.0, end=6.0, text="Manual Caption 2"),
    ]
    res = detect_segments(sample_video, manual_segments=manual)
    assert len(res) == 2
    assert res[0].id == 1
    assert res[1].text == "Manual Caption 2"


def test_detect_segments_with_injected_ocr_on_sample_video(sample_video: Path):
    frames = sample_video_frames(sample_video, interval_seconds=1.0)
    assert len(frames) >= 5

    # Inject a deterministic mock OCR callback to verify full sampling + preprocessing + grouping pipeline
    call_idx = {"n": 0}
    scripted = [
        "NEW BOSS RAID",
        "NEW B0SS RAID",
        "NEW BOSS RAID",
        "NEW BOSS RAID",
        "SHADOW BLADE SKIN",
        "SHADOW BLADE SK1N",
    ]

    def fake_ocr(binary_img: np.ndarray) -> str:
        assert binary_img.ndim == 2
        idx = min(call_idx["n"], len(scripted) - 1)
        call_idx["n"] += 1
        return scripted[idx]

    segs = detect_segments(sample_video, interval_seconds=1.0, ocr_fn=fake_ocr, dedup_threshold=0.0)
    assert len(segs) == 2
    assert segs[0].text == "NEW BOSS RAID"
    assert segs[1].text == "SHADOW BLADE SKIN"
