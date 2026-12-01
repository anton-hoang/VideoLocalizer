"""Generate a synthetic game-showcase sample video with top-left white-bordered captions and BGM."""

from __future__ import annotations

import argparse
import math
import subprocess
import wave
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for cand in [
        "C:/Windows/Fonts/arialbd.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
    ]:
        if Path(cand).exists():
            return ImageFont.truetype(cand, size=size)
    return ImageFont.load_default()


def _generate_bgm_wav(path: Path, duration: float, sample_rate: int = 44100) -> None:
    n_samples = int(duration * sample_rate)
    t = np.linspace(0, duration, n_samples, endpoint=False)
    # Upbeat chiptune-like gaming arpeggio
    notes = [261.63, 329.63, 392.00, 523.25, 392.00, 329.63]
    beat = (t * 4).astype(int) % len(notes)
    freqs = np.array([notes[i] for i in beat])
    wave_main = 0.16 * np.sin(2 * np.pi * np.cumsum(freqs) / sample_rate)
    bass = 0.12 * np.sin(2 * np.pi * 130.81 * t)
    audio = np.clip((wave_main + bass) * 32767, -32767, 32767).astype(np.int16)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(audio.tobytes())


def create_sample_video(
    output_path: Path,
    duration: float = 12.0,
    width: int = 1280,
    height: int = 720,
    fps: int = 30,
) -> Path:
    """Render a game showcase MP4 with 3 distinct scenes, animated hero/boss, top-left captions, and BGM."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_dir = output_path.parent / "_sample_tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    audio_wav = tmp_dir / "bgm.wav"
    _generate_bgm_wav(audio_wav, duration)

    scenes = [
        (0.0, 4.0, "NEW BOSS RAID", (26, 36, 74), (255, 90, 50)),
        (4.0, 8.0, "SHADOW BLADE SKIN", (46, 20, 68), (50, 210, 255)),
        (8.0, 12.0, "SEASON 5 BATTLE PASS", (20, 58, 48), (255, 215, 40)),
    ]

    font = _load_font(int(height * 0.052))
    hud_font = _load_font(int(height * 0.032))
    total_frames = int(duration * fps)

    cmd = [
        "ffmpeg",
        "-y",
        "-hide_banner",
        "-loglevel",
        "warning",
        "-f",
        "rawvideo",
        "-vcodec",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        f"{width}x{height}",
        "-r",
        str(fps),
        "-i",
        "-",
        "-i",
        str(audio_wav),
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-crf",
        "20",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        "-shortest",
        str(output_path),
    ]

    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    assert proc.stdin is not None

    try:
        for i in range(total_frames):
            t = i / fps
            caption, bg, accent = scenes[-1][2], scenes[-1][3], scenes[-1][4]
            for s_start, s_end, s_cap, s_bg, s_acc in scenes:
                if s_start <= t < s_end:
                    caption, bg, accent = s_cap, s_bg, s_acc
                    break

            img = Image.new("RGB", (width, height), bg)
            draw = ImageDraw.Draw(img)

            # Arena floor grid for high sharpness/contrast
            horizon = int(height * 0.62)
            draw.rectangle([0, horizon, width, height], fill=(bg[0] // 2, bg[1] // 2, bg[2] // 2))
            for gx in range(0, width + 1, 80):
                draw.line([(width // 2, horizon), (gx, height)], fill=accent, width=2)
            for gy in range(horizon, height, 38):
                draw.line([(0, gy), (width, gy)], fill=(90, 90, 120), width=1)

            # Animated central character silhouette & glowing aura (for thumbnail center-focus scoring)
            cx = int(width * 0.5 + math.sin(t * 2.2) * width * 0.04)
            cy = int(height * 0.52 + math.cos(t * 4.0) * 10)
            r_body = int(height * 0.14)
            draw.ellipse([cx - r_body - 16, cy - r_body - 16, cx + r_body + 16, cy + r_body + 16], outline=accent, width=6)
            draw.ellipse([cx - r_body, cy - r_body, cx + r_body, cy + r_body], fill=(235, 220, 200), outline=(20, 20, 30), width=5)
            # Eyes + visor
            eye_y = cy - int(r_body * 0.2)
            draw.ellipse([cx - 38, eye_y - 12, cx - 14, eye_y + 12], fill=(20, 20, 40))
            draw.ellipse([cx + 14, eye_y - 12, cx + 38, eye_y + 12], fill=(20, 20, 40))
            draw.arc([cx - 30, cy + 5, cx + 30, cy + 45], start=10, end=170, fill=(40, 20, 20), width=4)
            # Weapon slash spark
            sx = cx + int(math.cos(t * 6.0) * 180)
            sy = cy + int(math.sin(t * 6.0) * 90)
            draw.line([(cx + 60, cy), (sx, sy)], fill=(255, 255, 255), width=8)
            draw.line([(cx + 60, cy), (sx, sy)], fill=accent, width=3)

            # Top-left white caption with thick black outline (typical game showcase HUD)
            tx, ty = int(width * 0.04), int(height * 0.05)
            draw.text(
                (tx, ty),
                caption,
                font=font,
                fill=(255, 255, 255),
                stroke_width=5,
                stroke_fill=(0, 0, 0),
            )
            # Bottom-right fake FPS/HUD indicator
            draw.text(
                (width - 210, height - 48),
                f"HP 9999 | {t:04.1f}s",
                font=hud_font,
                fill=(200, 240, 255),
                stroke_width=2,
                stroke_fill=(0, 0, 0),
            )

            proc.stdin.write(img.tobytes())
    finally:
        proc.stdin.close()
        ret = proc.wait()
        if audio_wav.exists():
            audio_wav.unlink(missing_ok=True)
        try:
            tmp_dir.rmdir()
        except OSError:
            pass
    if ret != 0:
        raise RuntimeError(f"ffmpeg failed generating sample video (code {ret})")
    return output_path


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="data/sample_game_showcase.mp4")
    parser.add_argument("--duration", type=float, default=12.0)
    parser.add_argument("--width", type=int, default=1280)
    parser.add_argument("--height", type=int, default=720)
    parser.add_argument("--fps", type=int, default=30)
    args = parser.parse_args()
    out = create_sample_video(Path(args.out), args.duration, args.width, args.height, args.fps)
    print(f"Generated sample video: {out.resolve()}")


if __name__ == "__main__":
    main()
