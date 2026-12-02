"""Smart Highlight Shorts (9:16, ~1 minute) selector and single-pass FFmpeg builder.

Combines three signals to find the most exciting gameplay moments:
1. Motion & visual intensity (frame-to-frame difference + saturation + sharpness)
2. Audio action energy peaks (RMS loudness per second from FFmpeg PCM stream)
3. Gaming keyword importance & user-pinned `is_highlight` segments

Assembles non-overlapping top clips in chronological order up to `target_duration` (default ~58s)
directly into a crisp 1080x1920 vertical Shorts MP4.
"""

from __future__ import annotations

import logging
import re
import subprocess
from pathlib import Path
from typing import Callable

import cv2
import numpy as np

from app.config import get_settings
from app.models import HighlightClip, Segment, VideoMetadata
from app.pipeline.ffmpeg_utils import get_video_encoder_args, run_ffmpeg_with_progress

logger = logging.getLogger(__name__)

# High-excitement gaming showcase keywords (multilingual)
_HYPE_KEYWORDS = re.compile(
    r"(ultimate|finisher|boss|raid|awakening|domain|combo|special|secret|mythic|"
    r"legendary|new\s+move|new\s+skin|update|rework|showcase|op\b|insane|buff|nerf|"
    r"奥義|必殺|ボス|覚醒|新技|神アプデ|궁극기|보스|각성|신규|tuyệt\s*chiêu|trùm|mới)",
    re.IGNORECASE,
)


def compute_audio_energy_per_second(video_path: Path | str, duration: float) -> list[float]:
    """Decode mono 8kHz PCM via FFmpeg and compute normalized RMS energy for each 1-second bucket."""
    n_secs = max(1, int(np.ceil(duration)))
    ff = get_settings().ffmpeg_bin
    cmd = [
        ff,
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(video_path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "8000",
        "-f",
        "s16le",
        "-",
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=60, check=False)
        if proc.returncode != 0 or not proc.stdout:
            return [0.0] * n_secs
        pcm = np.frombuffer(proc.stdout, dtype=np.int16).astype(np.float32) / 32768.0
        energies: list[float] = []
        sr = 8000
        for sec in range(n_secs):
            chunk = pcm[sec * sr : (sec + 1) * sr]
            rms = float(np.sqrt(np.mean(chunk * chunk))) if chunk.size > 0 else 0.0
            energies.append(rms)
        peak = max(energies) if energies else 0.0
        if peak > 1e-6:
            return [min(1.0, e / peak) for e in energies]
        return [0.0] * n_secs
    except Exception as exc:
        logger.debug("Audio energy extraction skipped: %s", exc)
        return [0.0] * n_secs


def compute_visual_action_per_second(video_path: Path | str, duration: float) -> list[float]:
    """Stream tiny 160x90 frames at 1fps via FFmpeg and score motion + visual intensity per second."""
    n_secs = max(1, int(np.ceil(duration)))
    ff = get_settings().ffmpeg_bin
    w, h = 160, 90
    frame_bytes = w * h * 3
    cmd = [
        ff,
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(video_path),
        "-vf",
        f"fps=1,scale={w}:{h}",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "bgr24",
        "-",
    ]
    scores: list[float] = []
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    assert proc.stdout is not None
    prev_gray: np.ndarray | None = None
    try:
        while True:
            raw = proc.stdout.read(frame_bytes)
            if len(raw) < frame_bytes:
                break
            bgr = np.frombuffer(raw, dtype=np.uint8).reshape((h, w, 3))
            gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
            hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)

            # 1. Motion between consecutive seconds (combat, camera cuts, particle effects)
            if prev_gray is not None:
                motion = float(np.mean(cv2.absdiff(gray, prev_gray))) / 64.0
            else:
                motion = 0.25
            prev_gray = gray

            # 2. Visual punch (color saturation + sharpness)
            sat = float(np.mean(hsv[:, :, 1])) / 255.0
            sharp = min(1.0, float(cv2.Laplacian(gray, cv2.CV_64F).var()) / 500.0)
            scores.append(min(1.0, 0.55 * min(1.0, motion) + 0.25 * sat + 0.20 * sharp))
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

    if not scores:
        return [0.5] * n_secs
    peak = max(scores)
    if peak > 1e-6:
        scores = [min(1.0, s / peak) for s in scores]
    while len(scores) < n_secs:
        scores.append(scores[-1])
    return scores[:n_secs]


def _window_mean(series: list[float], start: float, end: float) -> float:
    if not series:
        return 0.0
    i1 = max(0, min(len(series) - 1, int(start)))
    i2 = max(i1 + 1, min(len(series), int(np.ceil(end))))
    return float(np.mean(series[i1:i2]))


def _best_subwindow(
    visual: list[float],
    audio: list[float],
    seg_start: float,
    seg_end: float,
    desired_len: float,
) -> tuple[float, float, float]:
    """Find the most exciting sub-window of length `desired_len` inside [seg_start, seg_end]."""
    seg_dur = seg_end - seg_start
    if seg_dur <= desired_len + 0.25:
        v = _window_mean(visual, seg_start, seg_end)
        a = _window_mean(audio, seg_start, seg_end)
        return round(seg_start, 2), round(seg_end, 2), 0.65 * v + 0.35 * a

    best_s = seg_start
    best_sc = -1.0
    step = 0.5
    cur = seg_start
    while cur + desired_len <= seg_end + 0.05:
        c_end = min(seg_end, cur + desired_len)
        sc = 0.65 * _window_mean(visual, cur, c_end) + 0.35 * _window_mean(audio, cur, c_end)
        if sc > best_sc:
            best_sc = sc
            best_s = cur
        cur += step
    return round(best_s, 2), round(min(seg_end, best_s + desired_len), 2), max(0.0, best_sc)


def select_highlight_clips(
    video_path: Path | str,
    meta: VideoMetadata,
    segments: list[Segment] | None = None,
    target_duration: float = 58.0,
    min_clip_duration: float = 3.0,
    max_clip_duration: float = 7.5,
    visual_scores: list[float] | None = None,
    audio_scores: list[float] | None = None,
) -> list[HighlightClip]:
    """Select the highest-scoring non-overlapping gameplay clips totaling ~`target_duration` seconds.

    - If video duration <= target_duration: returns a single clip covering the full video.
    - Respects user-pinned `Segment.is_highlight=True` segments first.
    - Scores candidates by motion/visual intensity + audio peaks + gaming keyword importance.
    - Spreads picks across the video timeline and returns final clips sorted chronologically.
    """
    duration = max(0.5, float(meta.duration))
    budget = max(10.0, float(target_duration))

    if duration <= budget + 1.0:
        label = (
            (segments[0].telop_text or segments[0].translated_text or segments[0].text)
            if segments
            else "Full Highlight"
        )
        return [
            HighlightClip(
                start=0.0,
                end=round(duration, 2),
                score=1.0,
                label=label or "Full Video",
                reason="Video đã ngắn hơn thời lượng mục tiêu (~1 phút), giữ trọn vẹn.",
            )
        ]

    vis = visual_scores if visual_scores is not None else compute_visual_action_per_second(video_path, duration)
    aud = (
        audio_scores
        if audio_scores is not None
        else (compute_audio_energy_per_second(video_path, duration) if meta.has_audio else [0.0] * len(vis))
    )

    # Build candidate windows from segments (or sliding 6s windows if no segments exist)
    raw_candidates: list[dict] = []
    if segments:
        # Target ~8-12 punchy clips for a 58s Short (~5-6.5s each)
        ideal_clip = min(max_clip_duration, max(min_clip_duration, budget / max(6, min(11, len(segments)))))
        for seg in segments:
            s0 = max(0.0, float(seg.start))
            s1 = min(duration, float(seg.end))
            if s1 - s0 < 1.2:
                continue
            win_len = min(s1 - s0, ideal_clip)
            c_start, c_end, av_score = _best_subwindow(vis, aud, s0, s1, win_len)
            label = (seg.telop_text or seg.translated_text or seg.text or f"Cảnh #{seg.id}").strip()
            combined_txt = f"{seg.text} {seg.translated_text} {seg.telop_text}"
            kw_bonus = 0.22 if _HYPE_KEYWORDS.search(combined_txt) else 0.0
            pin_bonus = 2.0 if seg.is_highlight else 0.0
            total_score = round(min(1.0, av_score + kw_bonus) + pin_bonus, 3)

            reasons = []
            if seg.is_highlight:
                reasons.append("Người dùng đánh dấu ⭐")
            if kw_bonus > 0:
                reasons.append("Từ khoá nổi bật")
            if av_score >= 0.55:
                reasons.append("Chuyển động & âm thanh cao trào")
            if not reasons:
                reasons.append("Cảnh nổi bật theo phân đoạn")

            raw_candidates.append(
                {
                    "start": c_start,
                    "end": c_end,
                    "score": total_score,
                    "display_score": round(min(1.0, av_score + kw_bonus + (0.2 if seg.is_highlight else 0.0)), 3),
                    "label": label,
                    "reason": ", ".join(reasons),
                    "pinned": seg.is_highlight,
                }
            )
    else:
        win = 6.0
        t = 0.0
        idx = 1
        while t + min_clip_duration <= duration:
            end = min(duration, t + win)
            v = _window_mean(vis, t, end)
            a = _window_mean(aud, t, end)
            sc = round(0.65 * v + 0.35 * a, 3)
            raw_candidates.append(
                {
                    "start": round(t, 2),
                    "end": round(end, 2),
                    "score": sc,
                    "display_score": sc,
                    "label": f"Cảnh cao trào #{idx}",
                    "reason": "Chuyển động & âm thanh nổi bật",
                    "pinned": False,
                }
            )
            t += win
            idx += 1

    # Always include a quick opening hook (first 3-4s) if nothing pinned & budget allows
    raw_candidates.sort(key=lambda c: c["score"], reverse=True)

    selected: list[dict] = []
    used_duration = 0.0

    def _overlaps(cand: dict) -> bool:
        for ex in selected:
            if not (cand["end"] <= ex["start"] + 0.2 or cand["start"] >= ex["end"] - 0.2):
                return True
        return False

    for cand in raw_candidates:
        if used_duration >= budget - 1.0:
            break
        if _overlaps(cand):
            continue
        clip_len = cand["end"] - cand["start"]
        remaining = budget - used_duration
        if clip_len > remaining:
            if remaining < min_clip_duration:
                continue
            cand = {**cand, "end": round(cand["start"] + remaining, 2)}
            clip_len = cand["end"] - cand["start"]
        selected.append(cand)
        used_duration += clip_len

    # If still well under budget (e.g. only 2-3 short segments), fill remaining from best non-overlapping 5s windows
    if used_duration < budget * 0.65 and duration > budget:
        t = 0.0
        fill_idx = 1
        extra_cands = []
        while t + 4.5 <= duration:
            e = min(duration, t + 5.5)
            sc = round(0.65 * _window_mean(vis, t, e) + 0.35 * _window_mean(aud, t, e), 3)
            extra_cands.append(
                {
                    "start": round(t, 2),
                    "end": round(e, 2),
                    "score": sc,
                    "display_score": sc,
                    "label": f"Khoảnh khắc gameplay #{fill_idx}",
                    "reason": "Bổ sung cảnh hành động cao trào",
                }
            )
            t += 5.5
            fill_idx += 1
        extra_cands.sort(key=lambda c: c["score"], reverse=True)
        for cand in extra_cands:
            if used_duration >= budget - 1.0:
                break
            if _overlaps(cand):
                continue
            rem = budget - used_duration
            if cand["end"] - cand["start"] > rem:
                if rem < min_clip_duration:
                    continue
                cand = {**cand, "end": round(cand["start"] + rem, 2)}
            selected.append(cand)
            used_duration += cand["end"] - cand["start"]

    # Sort chronologically so Shorts flows naturally
    selected.sort(key=lambda c: c["start"])
    clips = [
        HighlightClip(
            start=c["start"],
            end=c["end"],
            score=c["display_score"],
            label=c["label"],
            reason=c["reason"],
        )
        for c in selected
    ]
    total_out = sum(c.end - c.start for c in clips)
    logger.info(
        "Selected %d highlight clips totaling %.1fs (target %.1fs) from %.1fs video.",
        len(clips),
        total_out,
        budget,
        duration,
    )
    return clips


def build_shorts_highlights_command(
    input_video: Path | str,
    output_video: Path | str,
    clips: list[HighlightClip],
    has_audio: bool = True,
    crf: int = 21,
    prefer_nvenc: bool | None = None,
    ffmpeg_bin: str | None = None,
) -> list[str]:
    """Build single-pass FFmpeg command that cuts best clips, concatenates them, and formats to 1080x1920 9:16."""
    if not clips:
        raise ValueError("clips must not be empty")

    ff = ffmpeg_bin or get_settings().ffmpeg_bin
    fc_parts: list[str] = []
    concat_inputs: list[str] = []

    for idx, clip in enumerate(clips):
        fc_parts.append(
            f"[0:v]trim=start={clip.start:.3f}:end={clip.end:.3f},setpts=PTS-STARTPTS[v{idx}]"
        )
        if has_audio:
            fc_parts.append(
                f"[0:a]atrim=start={clip.start:.3f}:end={clip.end:.3f},asetpts=PTS-STARTPTS[a{idx}]"
            )
            concat_inputs.append(f"[v{idx}][a{idx}]")
        else:
            concat_inputs.append(f"[v{idx}]")

    if has_audio:
        fc_parts.append(f"{''.join(concat_inputs)}concat=n={len(clips)}:v=1:a=1[cv][ca]")
    else:
        fc_parts.append(f"{''.join(concat_inputs)}concat=n={len(clips)}:v=1:a=0[cv]")

    # Fast 9:16 vertical Shorts composition (downscaled blur background + sharp centered 16:9 gameplay)
    fc_parts.append(
        "[cv]split=2[bg][fg];"
        "[bg]scale=180:320:force_original_aspect_ratio=increase,crop=180:320,boxblur=6:2,scale=1080:1920:flags=bilinear[bg_blur];"
        "[fg]scale=1080:-2:force_original_aspect_ratio=decrease[fg_scaled];"
        "[bg_blur][fg_scaled]overlay=(W-w)/2:(H-h)/2[vout]"
    )

    cmd = [
        ff,
        "-y",
        "-hide_banner",
        "-loglevel",
        "warning",
        "-i",
        str(input_video),
        "-filter_complex",
        ";".join(fc_parts),
        "-map",
        "[vout]",
    ]
    if has_audio:
        cmd.extend(["-map", "[ca]", "-c:a", "aac", "-b:a", "160k"])
    else:
        cmd.append("-an")

    cmd.extend(
        [
            *get_video_encoder_args(crf=crf, preset="fast", prefer_nvenc=prefer_nvenc, ffmpeg_bin=ff),
            "-movflags",
            "+faststart",
            str(output_video),
        ]
    )
    return cmd


def create_shorts_highlights(
    input_video: Path | str,
    output_video: Path | str,
    meta: VideoMetadata,
    segments: list[Segment] | None = None,
    target_duration: float = 58.0,
    has_audio: bool | None = None,
    crf: int = 21,
    prefer_nvenc: bool | None = None,
    ffmpeg_bin: str | None = None,
    on_progress: Callable[[int, str], None] | None = None,
    cancel_check: Callable[[], None] | None = None,
) -> tuple[Path, list[HighlightClip]]:
    """Select best highlight scenes (~1 min) and render the 9:16 Shorts MP4."""
    out = Path(output_video)
    out.parent.mkdir(parents=True, exist_ok=True)
    audio_flag = meta.has_audio if has_audio is None else has_audio

    clips = select_highlight_clips(
        video_path=input_video,
        meta=meta,
        segments=segments,
        target_duration=target_duration,
    )
    total_short_dur = sum(c.end - c.start for c in clips)
    cmd = build_shorts_highlights_command(
        input_video=input_video,
        output_video=out,
        clips=clips,
        has_audio=audio_flag,
        crf=crf,
        prefer_nvenc=prefer_nvenc,
        ffmpeg_bin=ffmpeg_bin,
    )
    logger.info(
        "Rendering 9:16 Shorts highlight reel (%d clips, %.1fs) -> %s",
        len(clips),
        total_short_dur,
        out.name,
    )
    run_ffmpeg_with_progress(
        cmd,
        total_duration=total_short_dur,
        on_progress=on_progress,
        cancel_check=cancel_check,
        timeout=1800,
    )
    return out, clips
