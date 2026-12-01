"""Step 8: Auto-select 2-3 sharpest/highest-contrast center-focus frames, composite 1280x720 preset thumbnail
without covering detected faces/characters, and optional 800x800 channel avatar."""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from app.presets import PresetStore

logger = logging.getLogger(__name__)

THUMB_W, THUMB_H = 1280, 720
AVATAR_SIZE = 800


@dataclass
class ScoredFrame:
    timestamp: float
    score: float
    sharpness: float
    contrast: float
    center_focus: float
    frame_bgr: np.ndarray


def _load_pil_font(preset: dict[str, Any], size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    font_path = preset.get("_resolved_font_path")
    if not font_path or not Path(font_path).exists():
        found = PresetStore.resolve_font_path(preset)
        font_path = str(found) if found else None
    if font_path:
        try:
            return ImageFont.truetype(font_path, size=size)
        except OSError:
            pass
    return ImageFont.load_default()


def _detect_faces_bgr(frame_bgr: np.ndarray) -> list[tuple[int, int, int, int]]:
    """Detect faces (x, y, w, h) using OpenCV Haar cascade if available."""
    try:
        cascade_path = Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml"
        if not cascade_path.exists():
            return []
        clf = cv2.CascadeClassifier(str(cascade_path))
        gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
        faces = clf.detectMultiScale(gray, scaleFactor=1.12, minNeighbors=4, minSize=(36, 36))
        return [(int(x), int(y), int(w), int(h)) for (x, y, w, h) in faces]
    except Exception:
        return []


def score_frame(frame_bgr: np.ndarray) -> tuple[float, float, float, float]:
    """Compute composite visual quality score: sharpness + contrast + center subject presence."""
    gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
    h, w = gray.shape

    # 1. Sharpness via Laplacian variance
    sharpness = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    sharp_norm = min(1.0, sharpness / 450.0)

    # 2. Contrast via luminance std-dev
    contrast = float(gray.std())
    contrast_norm = min(1.0, contrast / 75.0)

    # 3. Center character/subject focus (edges + color saturation in middle 40% region)
    y1, y2 = int(h * 0.22), int(h * 0.78)
    x1, x2 = int(w * 0.28), int(w * 0.72)
    center_gray = gray[y1:y2, x1:x2]
    edges = cv2.Canny(center_gray, 70, 170)
    edge_density = float(np.count_nonzero(edges)) / max(1, edges.size)

    hsv = cv2.cvtColor(frame_bgr[y1:y2, x1:x2], cv2.COLOR_BGR2HSV)
    sat_mean = float(hsv[:, :, 1].mean()) / 255.0

    faces = _detect_faces_bgr(frame_bgr)
    face_bonus = 0.25 if faces else 0.0
    center_focus = min(1.0, edge_density * 4.5 + sat_mean * 0.5 + face_bonus)

    total = 0.42 * sharp_norm + 0.28 * contrast_norm + 0.30 * center_focus
    return total, sharpness, contrast, center_focus


def select_best_frames(
    video_path: Path | str,
    count: int = 2,
    max_candidates: int = 24,
) -> list[ScoredFrame]:
    """Sample candidate frames across the video and return `count` (2-3) diverse, highest-scoring frames."""
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise RuntimeError(f"Cannot open video for thumbnail selection: {video_path}")

    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    duration = total_frames / fps if fps > 0 else 0.0

    candidates: list[ScoredFrame] = []
    try:
        if total_frames <= 0:
            raise RuntimeError("Video has no readable frames")
        step = max(1, total_frames // max_candidates)
        for f_idx in range(0, total_frames, step):
            cap.set(cv2.CAP_PROP_POS_FRAMES, f_idx)
            ok, frame = cap.read()
            if not ok or frame is None:
                continue
            sc, sh, co, cf = score_frame(frame)
            candidates.append(
                ScoredFrame(
                    timestamp=round(f_idx / fps, 2),
                    score=sc,
                    sharpness=sh,
                    contrast=co,
                    center_focus=cf,
                    frame_bgr=frame,
                )
            )
    finally:
        cap.release()

    if not candidates:
        raise RuntimeError("No candidate frames extracted for thumbnail.")

    # Pick top frames spaced across distinct time buckets so split-screen shows varied moments
    candidates.sort(key=lambda c: c.score, reverse=True)
    min_sep = max(1.0, duration / (count + 1.5))
    chosen: list[ScoredFrame] = []
    for cand in candidates:
        if all(abs(cand.timestamp - prev.timestamp) >= min_sep for prev in chosen):
            chosen.append(cand)
        if len(chosen) >= count:
            break
    # Fill remaining if video is very short
    for cand in candidates:
        if len(chosen) >= count:
            break
        if cand not in chosen:
            chosen.append(cand)

    chosen.sort(key=lambda c: c.timestamp)
    logger.info(
        "Selected %d best thumbnail frames at timestamps %s",
        len(chosen),
        [c.timestamp for c in chosen],
    )
    return chosen


def _cover_fit(pil_img: Image.Image, target_w: int, target_h: int) -> Image.Image:
    src_w, src_h = pil_img.size
    scale = max(target_w / src_w, target_h / src_h)
    new_w, new_h = max(1, int(round(src_w * scale))), max(1, int(round(src_h * scale)))
    resized = pil_img.resize((new_w, new_h), Image.Resampling.LANCZOS)
    left = (new_w - target_w) // 2
    top = (new_h - target_h) // 2
    return resized.crop((left, top, left + target_w, top + target_h))


def _compose_split_background(frames: list[ScoredFrame], accent_hex: str) -> Image.Image:
    """Create a dynamic 1280x720 split-screen composite from 2 or 3 selected frames."""
    canvas = Image.new("RGB", (THUMB_W, THUMB_H), (15, 15, 25))
    if len(frames) == 1:
        rgb = cv2.cvtColor(frames[0].frame_bgr, cv2.COLOR_BGR2RGB)
        return _cover_fit(Image.fromarray(rgb), THUMB_W, THUMB_H)

    panels = frames[:3]
    n = len(panels)
    if n == 2:
        # Dynamic diagonal split
        left_img = _cover_fit(Image.fromarray(cv2.cvtColor(panels[0].frame_bgr, cv2.COLOR_BGR2RGB)), THUMB_W, THUMB_H)
        right_img = _cover_fit(Image.fromarray(cv2.cvtColor(panels[1].frame_bgr, cv2.COLOR_BGR2RGB)), THUMB_W, THUMB_H)
        mask = Image.new("L", (THUMB_W, THUMB_H), 0)
        mdraw = ImageDraw.Draw(mask)
        mdraw.polygon([(int(THUMB_W * 0.56), 0), (THUMB_W, 0), (THUMB_W, THUMB_H), (int(THUMB_W * 0.44), THUMB_H)], fill=255)
        canvas = Image.composite(right_img, left_img, mask)
        draw = ImageDraw.Draw(canvas)
        draw.line([(int(THUMB_W * 0.56), 0), (int(THUMB_W * 0.44), THUMB_H)], fill="#000000", width=16)
        draw.line([(int(THUMB_W * 0.56), 0), (int(THUMB_W * 0.44), THUMB_H)], fill=accent_hex, width=8)
        return canvas

    # 3-panel vertical split
    slot_w = THUMB_W // 3
    draw = ImageDraw.Draw(canvas)
    for i, sf in enumerate(panels):
        rgb = cv2.cvtColor(sf.frame_bgr, cv2.COLOR_BGR2RGB)
        tile = _cover_fit(Image.fromarray(rgb), slot_w + 4, THUMB_H)
        canvas.paste(tile, (i * slot_w, 0))
    for divider_x in (slot_w, slot_w * 2):
        draw.line([(divider_x, 0), (divider_x, THUMB_H)], fill="#000000", width=12)
        draw.line([(divider_x, 0), (divider_x, THUMB_H)], fill=accent_hex, width=5)
    return canvas


def _draw_sunburst_rays(img: Image.Image, color_hex: str = "#FFE600") -> Image.Image:
    """Overlay Japanese-style comic sunburst rays along the outer rim without obscuring center subjects."""
    rgba = img.convert("RGBA")
    overlay = Image.new("RGBA", rgba.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    cx, cy = THUMB_W // 2, THUMB_H // 2
    r_inner = int(min(THUMB_W, THUMB_H) * 0.44)
    r_outer = int(math.hypot(THUMB_W, THUMB_H))

    rgb = tuple(int(color_hex.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
    ray_count = 24
    for i in range(ray_count):
        a1 = math.radians(i * (360 / ray_count))
        a2 = math.radians(i * (360 / ray_count) + (360 / ray_count) * 0.42)
        poly = [
            (cx + r_inner * math.cos(a1), cy + r_inner * math.sin(a1)),
            (cx + r_outer * math.cos(a1), cy + r_outer * math.sin(a1)),
            (cx + r_outer * math.cos(a2), cy + r_outer * math.sin(a2)),
            (cx + r_inner * math.cos(a2), cy + r_inner * math.sin(a2)),
        ]
        draw.polygon(poly, fill=(rgb[0], rgb[1], rgb[2], 78))
    return Image.alpha_composite(rgba, overlay).convert("RGB")


def _detect_protected_face_boxes(composite_rgb: Image.Image) -> list[tuple[int, int, int, int]]:
    """Return list of (x1, y1, x2, y2) face/character head boxes that headline text MUST avoid."""
    bgr = cv2.cvtColor(np.array(composite_rgb), cv2.COLOR_RGB2BGR)
    faces = _detect_faces_bgr(bgr)
    if faces:
        return [(x, y, x + w, y + h) for (x, y, w, h) in faces]
    # Fallback protected zone: upper-center character torso/face region
    return [(int(THUMB_W * 0.34), int(THUMB_H * 0.24), int(THUMB_W * 0.66), int(THUMB_H * 0.62))]


def _box_overlap_area(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> int:
    ix1, iy1 = max(a[0], b[0]), max(a[1], b[1])
    ix2, iy2 = min(a[2], b[2]), min(a[3], b[3])
    if ix2 <= ix1 or iy2 <= iy1:
        return 0
    return (ix2 - ix1) * (iy2 - iy1)


def choose_safe_text_y(
    protected_boxes: list[tuple[int, int, int, int]],
    text_height: int,
) -> int:
    """Pick top or bottom headline Y position with minimal overlap against detected faces/characters."""
    candidates = [
        THUMB_H - text_height - 34,  # Bottom band (preferred if clear)
        34,                          # Top band (if faces sit low)
    ]
    best_y = candidates[0]
    best_overlap = float("inf")
    for y in candidates:
        text_box = (40, y, THUMB_W - 40, y + text_height)
        overlap = sum(_box_overlap_area(text_box, pb) for pb in protected_boxes)
        if overlap < best_overlap:
            best_overlap = overlap
            best_y = y
    return best_y


def _wrap_headline(text: str, font: ImageFont.FreeTypeFont | ImageFont.ImageFont, max_width: int) -> list[str]:
    clean = (text or "GAME UPDATE").strip()
    if " " not in clean:
        # CJK single string wrap
        lines, cur = [], ""
        for ch in clean:
            bbox = font.getbbox(cur + ch)
            if cur and (bbox[2] - bbox[0]) > max_width:
                lines.append(cur)
                cur = ch
            else:
                cur += ch
        if cur:
            lines.append(cur)
        return lines[:2]

    words = clean.split()
    lines, cur = [], ""
    for w in words:
        test = f"{cur} {w}".strip()
        bbox = font.getbbox(test)
        if cur and (bbox[2] - bbox[0]) > max_width:
            lines.append(cur)
            cur = w
        else:
            cur = test
    if cur:
        lines.append(cur)
    return lines[:2]


def generate_thumbnail(
    video_path: Path | str,
    output_path: Path | str,
    preset: dict[str, Any],
    headline: str = "",
    frame_count: int = 2,
) -> tuple[Path, list[ScoredFrame]]:
    """Generate a 1280x720 market-styled gaming thumbnail avoiding face/character regions."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    thumb_cfg = preset.get("thumbnail", {})
    accent = str(thumb_cfg.get("accent_color", "#FFE600"))
    primary_col = str(thumb_cfg.get("primary_color", "#FFE600"))
    outline_col = str(thumb_cfg.get("outline_color", "#000000"))
    outline_w = int(thumb_cfg.get("outline_width", 10))
    badge_col = str(thumb_cfg.get("badge_color", "#E60012"))
    badge_text = str(thumb_cfg.get("badge_text", "UPDATE"))
    layout = str(thumb_cfg.get("layout", "split_bold"))

    best_frames = select_best_frames(video_path, count=max(2, min(3, frame_count)))
    img = _compose_split_background(best_frames, accent_hex=accent)

    if thumb_cfg.get("sunburst_rays", False):
        img = _draw_sunburst_rays(img, color_hex=primary_col)

    # Subtle bottom/top contrast vignette for crisp readability
    rgba = img.convert("RGBA")
    vig = Image.new("RGBA", (THUMB_W, THUMB_H), (0, 0, 0, 0))
    vdraw = ImageDraw.Draw(vig)
    for dy in range(180):
        alpha = int(145 * (dy / 180))
        vdraw.line([(0, THUMB_H - 180 + dy), (THUMB_W, THUMB_H - 180 + dy)], fill=(0, 0, 0, alpha))
    img = Image.alpha_composite(rgba, vig).convert("RGB")

    protected = _detect_protected_face_boxes(img)
    draw = ImageDraw.Draw(img)

    # Corner badge (top-left pill)
    badge_font = _load_pil_font(preset, 44)
    bb = draw.textbbox((0, 0), badge_text, font=badge_font)
    bw, bh = bb[2] - bb[0], bb[3] - bb[1]
    pad_x, pad_y = 26, 14
    radius = 28 if "pastel" in layout else 12
    draw.rounded_rectangle(
        [36, 30, 36 + bw + pad_x * 2, 30 + bh + pad_y * 2],
        radius=radius,
        fill=badge_col,
        outline="#FFFFFF",
        width=4,
    )
    draw.text(
        (36 + pad_x, 30 + pad_y - 4),
        badge_text,
        font=badge_font,
        fill="#FFFFFF",
        stroke_width=3,
        stroke_fill="#000000",
    )

    # Large thick-outlined headline placed away from face/character region
    title_str = (headline or badge_text).strip()
    title_font = _load_pil_font(preset, 84)
    lines = _wrap_headline(title_str, title_font, max_width=THUMB_W - 110)
    line_heights = []
    line_widths = []
    for ln in lines:
        b = draw.textbbox((0, 0), ln, font=title_font)
        line_widths.append(b[2] - b[0])
        line_heights.append(b[3] - b[1])

    total_text_h = sum(line_heights) + max(0, len(lines) - 1) * 14
    start_y = choose_safe_text_y(protected, total_text_h)

    cur_y = start_y
    for idx, (ln, lw, lh) in enumerate(zip(lines, line_widths, line_heights)):
        x = max(40, (THUMB_W - lw) // 2)
        fill_col = primary_col if idx == 0 else str(thumb_cfg.get("secondary_color", "#FFFFFF"))
        # Optional Korean pastel pill behind headline
        if "pastel" in layout:
            draw.rounded_rectangle(
                [x - 24, cur_y - 10, x + lw + 24, cur_y + lh + 18],
                radius=26,
                fill="#220E3B",
                outline=fill_col,
                width=5,
            )
        draw.text(
            (x, cur_y),
            ln,
            font=title_font,
            fill=fill_col,
            stroke_width=outline_w,
            stroke_fill=outline_col,
        )
        cur_y += lh + 14

    img.save(out, format="PNG")
    logger.info("Generated %dx%d thumbnail -> %s", THUMB_W, THUMB_H, out.name)
    return out, best_frames


def generate_channel_avatar(
    video_path: Path | str,
    output_path: Path | str,
    preset: dict[str, Any],
    label: str = "",
    best_frames: list[ScoredFrame] | None = None,
) -> Path:
    """Generate an optional 800x800 channel avatar from the top-scored hero frame with market border."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    frames = best_frames or select_best_frames(video_path, count=1)
    hero = max(frames, key=lambda f: f.score)

    rgb = cv2.cvtColor(hero.frame_bgr, cv2.COLOR_BGR2RGB)
    avatar = _cover_fit(Image.fromarray(rgb), AVATAR_SIZE, AVATAR_SIZE)

    thumb_cfg = preset.get("thumbnail", {})
    accent = str(thumb_cfg.get("accent_color", "#FFE600"))
    primary = str(thumb_cfg.get("primary_color", "#FFFFFF"))
    badge_col = str(thumb_cfg.get("badge_color", "#E60012"))

    draw = ImageDraw.Draw(avatar)
    # Crisp gaming avatar double frame
    draw.rectangle([8, 8, AVATAR_SIZE - 9, AVATAR_SIZE - 9], outline="#000000", width=18)
    draw.rectangle([14, 14, AVATAR_SIZE - 15, AVATAR_SIZE - 15], outline=accent, width=10)

    tag = (label or str(preset.get("code", "VL")).upper()).strip()[:12]
    if tag:
        font = _load_pil_font(preset, 64)
        bb = draw.textbbox((0, 0), tag, font=font)
        tw, th = bb[2] - bb[0], bb[3] - bb[1]
        bx1 = (AVATAR_SIZE - tw) // 2 - 28
        by1 = AVATAR_SIZE - th - 58
        draw.rounded_rectangle(
            [bx1, by1, bx1 + tw + 56, by1 + th + 28],
            radius=22,
            fill=badge_col,
            outline="#FFFFFF",
            width=4,
        )
        draw.text(
            (bx1 + 28, by1 + 8),
            tag,
            font=font,
            fill=primary,
            stroke_width=4,
            stroke_fill="#000000",
        )

    avatar.save(out, format="PNG")
    logger.info("Generated %dx%d channel avatar -> %s", AVATAR_SIZE, AVATAR_SIZE, out.name)
    return out
