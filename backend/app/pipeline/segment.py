"""Step 2: Fast 1-fps top-left caption sampling (FFmpeg ROI stream), white-text preprocessing,
Tesseract/RapidOCR, consecutive-frame dedup, fuzzy grouping, live progress, and cancellation."""

from __future__ import annotations

import logging
import re
import shutil
import subprocess
from collections import Counter
from difflib import SequenceMatcher
from pathlib import Path
from typing import Callable, Iterator

import cv2
import numpy as np
from PIL import Image

from app.config import get_settings
from app.models import Segment
from app.pipeline.analyze import analyze_video

logger = logging.getLogger(__name__)

try:
    from rapidfuzz import fuzz as _rapidfuzz

    def _similarity(a: str, b: str) -> float:
        return float(_rapidfuzz.ratio(a, b)) / 100.0

except ImportError:  # pragma: no cover
    def _similarity(a: str, b: str) -> float:
        return SequenceMatcher(None, a, b).ratio()


# Default top-left caption ROI as (x_ratio, y_ratio, w_ratio, h_ratio)
DEFAULT_TOP_LEFT_ROI = (0.0, 0.0, 0.48, 0.18)
_rapidocr_engine = None


def normalize_ocr_text(text: str) -> str:
    """Clean raw OCR text by collapsing whitespace and stripping stray border artifacts."""
    if not text:
        return ""
    cleaned = re.sub(r"[\r\n\t]+", " ", text)
    cleaned = re.sub(r"[|_~`^]+", "", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip()
    return cleaned


def _norm_key(text: str) -> str:
    return re.sub(r"[^0-9a-zA-Z\u3040-\u30ff\u4e00-\u9fff\uac00-\ud7af\u00c0-\u024f\u1e00-\u1eff]+", "", text.lower())


def preprocess_caption_frame(
    frame_bgr: np.ndarray,
    roi: tuple[float, float, float, float] | None = DEFAULT_TOP_LEFT_ROI,
    white_v_min: int = 205,
    white_s_max: int = 65,
    require_dark_outline: bool = True,
    upscale: int | None = None,
) -> np.ndarray:
    """Crop top-left caption ROI (if roi is provided) and isolate near-white text (with black outline).

    Returns a clean binary image (black text on white background) ideal for Tesseract/RapidOCR.
    """
    if roi is not None:
        h, w = frame_bgr.shape[:2]
        rx, ry, rw, rh = roi
        x1 = max(0, int(w * rx))
        y1 = max(0, int(h * ry))
        x2 = min(w, max(x1 + 1, int(w * (rx + rw))))
        y2 = min(h, max(y1 + 1, int(h * (ry + rh))))
        crop = frame_bgr[y1:y2, x1:x2]
    else:
        crop = frame_bgr

    # Only upscale small ROIs (<480px wide); keep HD ROIs <= 640px for fast OCR without losing clarity
    cur_w = crop.shape[1]
    if upscale is not None and upscale > 1:
        crop = cv2.resize(crop, None, fx=upscale, fy=upscale, interpolation=cv2.INTER_CUBIC)
    elif upscale is None:
        if cur_w < 420:
            crop = cv2.resize(crop, None, fx=2.0, fy=2.0, interpolation=cv2.INTER_CUBIC)
        elif cur_w > 640:
            scale = 640.0 / cur_w
            crop = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)

    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    white_mask = (hsv[:, :, 1] <= white_s_max) & (hsv[:, :, 2] >= white_v_min)

    if require_dark_outline:
        dark_mask = (hsv[:, :, 2] <= 70).astype(np.uint8)
        kernel_outline = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9))
        near_dark = cv2.dilate(dark_mask, kernel_outline, iterations=1) > 0
        combined = white_mask & near_dark
        mask = combined if int(np.count_nonzero(combined)) >= 40 else white_mask
    else:
        mask = white_mask

    binary = mask.astype(np.uint8) * 255
    kernel_clean = np.ones((2, 2), np.uint8)
    binary = cv2.morphologyEx(binary, cv2.MORPH_OPEN, kernel_clean)

    # Invert so text is black on pure white background
    return cv2.bitwise_not(binary)


def is_tesseract_available(tesseract_cmd: str | None = None) -> bool:
    cmd = tesseract_cmd or get_settings().tesseract_cmd or "tesseract"
    if Path(cmd).exists():
        return True
    return shutil.which(cmd) is not None


def is_rapidocr_available() -> bool:
    try:
        import rapidocr_onnxruntime  # noqa: F401
        return True
    except ImportError:
        return False


def is_ocr_available(tesseract_cmd: str | None = None) -> bool:
    return is_tesseract_available(tesseract_cmd) or is_rapidocr_available()


def run_rapidocr(binary_img: np.ndarray) -> str:
    """Fast local OCR using RapidOCR (ONNX, no angle cls, 384px limit) when Tesseract is not installed."""
    global _rapidocr_engine
    if _rapidocr_engine is None:
        from rapidocr_onnxruntime import RapidOCR

        _rapidocr_engine = RapidOCR(use_cls=False, det_limit_side_len=384, det_limit_type="max")
    result, _ = _rapidocr_engine(binary_img)
    if not result:
        return ""
    texts = [str(item[1]).strip() for item in result if len(item) >= 2 and float(item[2]) >= 0.45]
    return normalize_ocr_text(" ".join(texts))


def run_tesseract_ocr(
    binary_img: np.ndarray,
    lang: str = "eng",
    tesseract_cmd: str | None = None,
) -> str:
    """Run Tesseract OCR on a preprocessed binary caption image (falls back to RapidOCR if Tesseract binary missing)."""
    import pytesseract

    cmd = tesseract_cmd or get_settings().tesseract_cmd
    if cmd:
        pytesseract.pytesseract.tesseract_cmd = cmd

    if not is_tesseract_available(cmd):
        if is_rapidocr_available():
            return run_rapidocr(binary_img)
        raise RuntimeError(
            "Tesseract OCR binary not found. Install Tesseract (or run via Docker Compose) "
            "or provide manual_segments in job options."
        )

    pil_img = Image.fromarray(binary_img)
    config = "--oem 3 --psm 6"
    raw = pytesseract.image_to_string(pil_img, lang=lang, config=config)
    return normalize_ocr_text(raw)


def group_ocr_samples(
    samples: list[tuple[float, str]],
    similarity_threshold: float = 0.78,
    min_duration: float = 1.0,
    max_gap_seconds: float = 1.5,
    sample_interval: float = 1.0,
) -> list[Segment]:
    """Group consecutive per-second OCR readings into merged segments using fuzzy similarity."""
    cleaned_samples: list[tuple[float, str]] = [
        (float(ts), normalize_ocr_text(txt)) for ts, txt in sorted(samples, key=lambda x: x[0])
    ]

    clusters: list[dict] = []

    for ts, text in cleaned_samples:
        key = _norm_key(text)
        if len(key) < 2:
            continue

        if clusters:
            prev = clusters[-1]
            gap = ts - prev["end"]
            best_text = _pick_canonical(prev["variants"])
            sim = _similarity(_norm_key(best_text), key)
            if gap <= max_gap_seconds + sample_interval and sim >= similarity_threshold:
                prev["end"] = ts + sample_interval
                prev["variants"].append(text)
                continue

        clusters.append(
            {
                "start": ts,
                "end": ts + sample_interval,
                "variants": [text],
            }
        )

    segments: list[Segment] = []
    for cl in clusters:
        dur = cl["end"] - cl["start"]
        if dur < min_duration:
            continue
        canonical = _pick_canonical(cl["variants"])
        segments.append(
            Segment(
                id=len(segments) + 1,
                start=round(cl["start"], 2),
                end=round(cl["end"], 2),
                text=canonical,
            )
        )
    return segments


def _pick_canonical(variants: list[str]) -> str:
    counts = Counter(variants)
    return max(
        counts.keys(),
        key=lambda s: (
            counts[s],
            sum(ch.isalnum() for ch in s) / max(1, len(s)),
            len(s),
        ),
    )


def sample_video_frames(
    video_path: Path | str,
    interval_seconds: float = 1.0,
) -> list[tuple[float, np.ndarray]]:
    """Extract one BGR frame every `interval_seconds` using sequential OpenCV grab (for small videos/tests)."""
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise RuntimeError(f"Failed to open video for OCR sampling: {video_path}")

    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    step = max(1, int(round(fps * interval_seconds)))
    frames: list[tuple[float, np.ndarray]] = []
    idx = 0
    try:
        while True:
            if idx % step == 0:
                ok, frame = cap.read()
                if not ok or frame is None:
                    break
                frames.append((round(idx / fps, 2), frame))
            else:
                if not cap.grab():
                    break
            idx += 1
    finally:
        cap.release()
    return frames


def iter_roi_frames_ffmpeg(
    video_path: Path | str,
    roi: tuple[float, float, float, float] = DEFAULT_TOP_LEFT_ROI,
    interval_seconds: float = 1.0,
    max_roi_width: int = 640,
) -> tuple[int, Iterator[tuple[float, np.ndarray]]]:
    """Stream ONLY the cropped top-left ROI at 1/interval fps using FFmpeg (tiny RAM, 10x faster on 1080p60)."""
    meta = analyze_video(video_path)
    rx, ry, rw, rh = roi
    crop_x = max(0, int(meta.width * rx))
    crop_y = max(0, int(meta.height * ry))
    crop_w = max(2, int(meta.width * rw) // 2 * 2)
    crop_h = max(2, int(meta.height * rh) // 2 * 2)

    out_w = min(crop_w, max_roi_width) // 2 * 2
    out_h = max(2, int(round(crop_h * (out_w / crop_w))) // 2 * 2)
    expected_total = max(1, int(meta.duration / max(0.2, interval_seconds)))

    ff = get_settings().ffmpeg_bin
    fps_expr = f"1/{interval_seconds:g}" if interval_seconds != 1.0 else "1"
    vf = f"fps={fps_expr},crop={crop_w}:{crop_h}:{crop_x}:{crop_y},scale={out_w}:{out_h}"

    cmd = [
        ff,
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(video_path),
        "-vf",
        vf,
        "-f",
        "rawvideo",
        "-pix_fmt",
        "bgr24",
        "-",
    ]
    frame_bytes = out_w * out_h * 3

    def _gen() -> Iterator[tuple[float, np.ndarray]]:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        assert proc.stdout is not None
        i = 0
        try:
            while True:
                raw = proc.stdout.read(frame_bytes)
                if len(raw) < frame_bytes:
                    break
                arr = np.frombuffer(raw, dtype=np.uint8).reshape((out_h, out_w, 3)).copy()
                yield round(i * interval_seconds, 2), arr
                i += 1
        finally:
            try:
                proc.stdout.close()
            except Exception:
                pass
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()

    return expected_total, _gen()


def detect_segments(
    video_path: Path | str,
    manual_segments: list[Segment] | None = None,
    interval_seconds: float = 1.0,
    roi: tuple[float, float, float, float] = DEFAULT_TOP_LEFT_ROI,
    similarity_threshold: float = 0.78,
    ocr_lang: str = "eng",
    ocr_fn: Callable[[np.ndarray], str] | None = None,
    on_progress: Callable[[int, int, int], None] | None = None,
    cancel_check: Callable[[], None] | None = None,
    dedup_threshold: float = 0.015,
) -> list[Segment]:
    """Detect caption segments via fast streaming 1fps ROI OCR + frame-diff deduplication,
    or return validated manual segments if supplied."""
    if manual_segments:
        normalized: list[Segment] = []
        for idx, seg in enumerate(manual_segments, start=1):
            normalized.append(seg.model_copy(update={"id": idx}))
        logger.info("Using %d manual segments (OCR bypassed).", len(normalized))
        return normalized

    use_rapid = ocr_fn is None and not is_tesseract_available()
    expected_total, frame_iter = iter_roi_frames_ffmpeg(
        video_path=video_path,
        roi=roi,
        interval_seconds=interval_seconds,
        max_roi_width=384 if use_rapid else 640,
    )
    reader = ocr_fn or (lambda img: run_tesseract_ocr(img, lang=ocr_lang))
    samples: list[tuple[float, str]] = []

    prev_binary: np.ndarray | None = None
    prev_text: str = ""
    ocr_calls = 0
    non_empty_hits = 0

    for idx, (ts, roi_bgr) in enumerate(frame_iter, start=1):
        if cancel_check:
            cancel_check()

        # Frame is already cropped to ROI by FFmpeg
        preprocessed = preprocess_caption_frame(roi_bgr, roi=None, upscale=1 if use_rapid else None)
        black_pixels = int(np.count_nonzero(preprocessed < 128))
        if black_pixels < 30:
            text = ""
            prev_binary = preprocessed
            prev_text = ""
        else:
            # Skip redundant OCR when consecutive frame's binary text mask is nearly identical
            reuse = False
            if dedup_threshold > 0 and prev_binary is not None and prev_binary.shape == preprocessed.shape:
                diff_ratio = float(np.count_nonzero(prev_binary != preprocessed)) / preprocessed.size
                if diff_ratio < dedup_threshold:
                    text = prev_text
                    reuse = True
            if not reuse:
                try:
                    text = reader(preprocessed)
                    ocr_calls += 1
                except Exception as exc:
                    logger.warning("OCR error at t=%.1fs: %s", ts, exc)
                    raise
                prev_binary = preprocessed
                prev_text = text

        if text:
            non_empty_hits += 1
        samples.append((ts, text))

        if on_progress and (idx == 1 or idx % 2 == 0 or idx >= expected_total):
            on_progress(idx, max(expected_total, idx), non_empty_hits)

    segments = group_ocr_samples(
        samples,
        similarity_threshold=similarity_threshold,
        sample_interval=interval_seconds,
    )
    logger.info(
        "Processed %d frames (%d OCR calls, skipped %d unchanged) -> %d merged segments.",
        len(samples),
        ocr_calls,
        max(0, len(samples) - ocr_calls),
        len(segments),
    )
    return segments
