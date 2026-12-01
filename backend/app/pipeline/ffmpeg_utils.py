"""Shared FFmpeg/FFprobe helpers, NVENC/QSV GPU detection with libx264 fallback, live progress streaming, and path escaping."""

from __future__ import annotations

import logging
import subprocess
import threading
import time
from collections import deque
from functools import lru_cache
from pathlib import Path
from typing import Callable

from app.config import get_settings

logger = logging.getLogger(__name__)


class FFmpegError(RuntimeError):
    """Raised when an ffmpeg/ffprobe invocation fails."""


def escape_filter_path(path: Path | str) -> str:
    """Escape a file path for FFmpeg filter options (e.g. fontfile, textfile, ass)."""
    raw = str(path).replace("\\", "/")
    raw = raw.replace(":", r"\:")
    raw = raw.replace("'", r"\'")
    return raw


def normalize_ffmpeg_color(color: str) -> str:
    """Convert '#RRGGBB' or '#RRGGBB@0.8' into FFmpeg drawtext color syntax."""
    if not color:
        return "white"
    c = color.strip()
    if c.startswith("#"):
        return "0x" + c[1:]
    return c


def run_subprocess(
    cmd: list[str],
    timeout: int | None = None,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    logger.debug("Running command: %s", " ".join(cmd))
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    if check and proc.returncode != 0:
        stderr_tail = (proc.stderr or "")[-1200:]
        raise FFmpegError(
            f"Command failed (code {proc.returncode}): {' '.join(cmd[:6])}...\n{stderr_tail}"
        )
    return proc


def run_ffmpeg_with_progress(
    cmd: list[str],
    total_duration: float = 0.0,
    on_progress: Callable[[int, str], None] | None = None,
    cancel_check: Callable[[], None] | None = None,
    timeout: int = 3600,
) -> None:
    """Run an FFmpeg command while streaming `-progress pipe:1` updates and supporting instant cancellation."""
    if not on_progress and not cancel_check:
        run_subprocess(cmd, timeout=timeout, check=True)
        return

    # Inject -progress pipe:1 -nostats right after ffmpeg binary
    prog_cmd = [cmd[0], "-progress", "pipe:1", "-nostats", *cmd[1:]]
    logger.debug("Running FFmpeg with progress: %s", " ".join(prog_cmd[:10]))

    proc = subprocess.Popen(
        prog_cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert proc.stdout is not None
    assert proc.stderr is not None

    # Drain stderr continuously in a background thread so FFmpeg NEVER deadlocks on a full stderr pipe buffer
    stderr_tail: deque[str] = deque(maxlen=40)

    def _drain_stderr() -> None:
        assert proc.stderr is not None
        try:
            for err_line in proc.stderr:
                stderr_tail.append(err_line)
        except Exception:
            pass

    stderr_thread = threading.Thread(target=_drain_stderr, daemon=True)
    stderr_thread.start()

    start_wall = time.monotonic()
    last_emit = 0.0
    cur_speed = ""
    cur_pct = 0

    try:
        for raw_line in proc.stdout:
            if cancel_check:
                try:
                    cancel_check()
                except BaseException:
                    proc.terminate()
                    try:
                        proc.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                    raise

            if timeout and (time.monotonic() - start_wall) > timeout:
                proc.kill()
                raise FFmpegError(f"FFmpeg timed out after {timeout}s")

            line = raw_line.strip()
            if line.startswith("speed="):
                cur_speed = line.split("=", 1)[1].strip()
            elif line.startswith("out_time_us=") and total_duration > 0:
                val = line.split("=", 1)[1].strip()
                if val.isdigit():
                    sec = int(val) / 1_000_000.0
                    pct = min(99, max(1, int(round((sec / total_duration) * 100))))
                    now = time.monotonic()
                    if on_progress and (pct != cur_pct and (now - last_emit >= 1.0 or pct >= 99)):
                        cur_pct = pct
                        last_emit = now
                        on_progress(pct, cur_speed)
            elif line == "progress=end":
                if on_progress:
                    on_progress(100, cur_speed)

        ret = proc.wait(timeout=30)
        stderr_thread.join(timeout=5)
        if ret != 0:
            raise FFmpegError(
                f"FFmpeg failed (code {ret}): {' '.join(cmd[:6])}...\n{''.join(stderr_tail)[-1200:]}"
            )
    finally:
        if proc.poll() is None:
            proc.kill()


@lru_cache(maxsize=4)
def _probe_hw_encoder(ffmpeg_bin: str, encoder_name: str) -> bool:
    try:
        enc_check = run_subprocess([ffmpeg_bin, "-hide_banner", "-encoders"], check=False, timeout=10)
        if encoder_name not in (enc_check.stdout or ""):
            return False
        probe = run_subprocess(
            [
                ffmpeg_bin,
                "-hide_banner",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=c=black:s=128x128:d=0.05",
                "-frames:v",
                "1",
                "-c:v",
                encoder_name,
                "-f",
                "null",
                "-",
            ],
            check=False,
            timeout=10,
        )
        ok = probe.returncode == 0
        logger.info("Hardware encoder probe '%s': %s", encoder_name, "AVAILABLE" if ok else "UNAVAILABLE")
        return ok
    except Exception as exc:
        logger.info("Hardware encoder probe '%s' skipped (%s)", encoder_name, exc)
        return False


def detect_nvenc_available(ffmpeg_bin: str = "ffmpeg") -> bool:
    """Probe whether h264_nvenc actually works on this host."""
    return _probe_hw_encoder(ffmpeg_bin, "h264_nvenc")


def detect_qsv_available(ffmpeg_bin: str = "ffmpeg") -> bool:
    """Probe whether Intel QuickSync h264_qsv works on this host."""
    return _probe_hw_encoder(ffmpeg_bin, "h264_qsv")


def detect_active_encoder(ffmpeg_bin: str = "ffmpeg", prefer_hw: bool = True) -> str:
    if prefer_hw:
        if detect_nvenc_available(ffmpeg_bin):
            return "h264_nvenc"
        if detect_qsv_available(ffmpeg_bin):
            return "h264_qsv"
    return "libx264"


def get_video_encoder_args(
    crf: int = 20,
    preset: str = "medium",
    prefer_nvenc: bool | None = None,
    ffmpeg_bin: str | None = None,
) -> list[str]:
    """Return H.264 encoder args: h264_nvenc -> h264_qsv -> libx264 fallback."""
    settings = get_settings()
    ff = ffmpeg_bin or settings.ffmpeg_bin
    use_hw = settings.prefer_nvenc if prefer_nvenc is None else prefer_nvenc

    if use_hw and detect_nvenc_available(ff):
        return [
            "-c:v",
            "h264_nvenc",
            "-preset",
            "p4",
            "-rc",
            "vbr",
            "-cq",
            str(crf),
            "-pix_fmt",
            "yuv420p",
        ]
    if use_hw and detect_qsv_available(ff):
        return [
            "-c:v",
            "h264_qsv",
            "-preset",
            "fast",
            "-global_quality",
            str(crf),
            "-pix_fmt",
            "nv12",
        ]
    cpu_preset = "veryfast" if preset == "fast" else preset
    return [
        "-c:v",
        "libx264",
        "-preset",
        cpu_preset,
        "-crf",
        str(crf),
        "-pix_fmt",
        "yuv420p",
    ]
