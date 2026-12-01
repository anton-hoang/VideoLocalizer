"""Step 6: Local Whisper ASR, TTSProvider (EdgeTTS + MockTTS), duration fitting (<=1.15x / LLM shorten), and audio ducking."""

from __future__ import annotations

import asyncio
import json
import logging
import wave
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

import numpy as np

from app.config import get_settings
from app.models import Segment, VideoMetadata
from app.pipeline.ffmpeg_utils import run_subprocess
from app.pipeline.llm_client import LLMClient, get_llm_client

logger = logging.getLogger(__name__)

# Policy constant: voice cloning of real people is explicitly disabled
VOICE_CLONING_SUPPORTED = False
MAX_TEMPO_RATIO = 1.15


class TTSProvider(ABC):
    """Abstract base class for Text-to-Speech providers (no voice cloning supported)."""

    name: str = "base"

    @abstractmethod
    def synthesize(
        self,
        text: str,
        output_path: Path,
        voice: str,
        rate: str = "+0%",
        pitch: str = "+0Hz",
    ) -> Path:
        """Synthesize `text` to an audio file at `output_path` and return the path."""


class EdgeTTSProvider(TTSProvider):
    """Real TTS provider powered by Microsoft Edge Neural Voices via `edge-tts`."""

    name = "edge"

    def synthesize(
        self,
        text: str,
        output_path: Path,
        voice: str,
        rate: str = "+0%",
        pitch: str = "+0Hz",
    ) -> Path:
        import edge_tts

        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        mp3_tmp = out.with_suffix(".mp3") if out.suffix.lower() != ".mp3" else out

        async def _run() -> None:
            communicate = edge_tts.Communicate(text=text, voice=voice, rate=rate, pitch=pitch)
            await communicate.save(str(mp3_tmp))

        try:
            asyncio.get_running_loop()
            # Already inside an event loop -> run in a fresh thread with its own loop
            import concurrent.futures

            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                pool.submit(lambda: asyncio.run(_run())).result()
        except RuntimeError:
            asyncio.run(_run())

        if mp3_tmp != out:
            ff = get_settings().ffmpeg_bin
            run_subprocess(
                [ff, "-y", "-hide_banner", "-loglevel", "warning", "-i", str(mp3_tmp), "-ar", "44100", "-ac", "1", str(out)],
                timeout=60,
            )
            mp3_tmp.unlink(missing_ok=True)
        return out


class MockTTSProvider(TTSProvider):
    """Deterministic offline TTS provider for tests & offline demos.

    Produces a pleasant formant-like speech cadence WAV whose duration scales realistically
    with text length (~0.085s per character, minimum 0.6s).
    """

    name = "mock"

    def __init__(self, seconds_per_char: float = 0.085) -> None:
        self.seconds_per_char = seconds_per_char

    def synthesize(
        self,
        text: str,
        output_path: Path,
        voice: str = "mock-voice",
        rate: str = "+0%",
        pitch: str = "+0Hz",
    ) -> Path:
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        wav_path = out if out.suffix.lower() == ".wav" else out.with_suffix(".wav")

        clean = (text or "").strip()
        duration = max(0.6, len(clean) * self.seconds_per_char)
        sr = 22050
        n_samples = int(duration * sr)
        t = np.linspace(0.0, duration, n_samples, endpoint=False)

        # Modulated voice-like envelope so sidechain ducking & audio playback sound clear
        base_f = 210.0 if "Nanami" in voice or "SunHi" in voice or "HoaiMy" in voice else 145.0
        syllable_env = 0.5 * (1.0 + np.sin(2.0 * np.pi * 4.5 * t))
        sig = (
            0.35 * np.sin(2.0 * np.pi * base_f * t)
            + 0.18 * np.sin(2.0 * np.pi * (base_f * 2.0) * t)
            + 0.08 * np.sin(2.0 * np.pi * (base_f * 3.0) * t)
        ) * (0.35 + 0.65 * syllable_env)
        pcm = np.clip(sig * 32767, -32767, 32767).astype(np.int16)

        with wave.open(str(wav_path), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            wf.writeframes(pcm.tobytes())

        if wav_path != out:
            ff = get_settings().ffmpeg_bin
            run_subprocess(
                [ff, "-y", "-hide_banner", "-loglevel", "warning", "-i", str(wav_path), str(out)],
                timeout=30,
            )
            wav_path.unlink(missing_ok=True)
        return out


def get_tts_provider(provider_name: str | None = None) -> TTSProvider:
    name = (provider_name or get_settings().tts_provider or "edge").lower()
    if name == "mock":
        return MockTTSProvider()
    if name == "edge":
        return EdgeTTSProvider()
    logger.warning("Unknown TTS_PROVIDER '%s'; falling back to MockTTSProvider.", name)
    return MockTTSProvider()


def probe_audio_duration(audio_path: Path | str, ffprobe_bin: str | None = None) -> float:
    fp = ffprobe_bin or get_settings().ffprobe_bin
    proc = run_subprocess(
        [
            fp,
            "-v",
            "quiet",
            "-print_format",
            "json",
            "-show_format",
            str(audio_path),
        ],
        timeout=20,
    )
    data = json.loads(proc.stdout or "{}")
    return float(data.get("format", {}).get("duration") or 0.0)


def transcribe_speech_whisper(
    video_path: Path | str,
    model_size: str | None = None,
) -> list[Segment]:
    """Run local Whisper ASR (faster-whisper or openai-whisper) to extract spoken lines.

    Returns an empty list if no speech is detected or Whisper is not installed locally.
    """
    settings = get_settings()
    if settings.asr_provider == "mock":
        return []

    size = model_size or settings.whisper_model or "base"

    # Prefer faster-whisper if installed
    try:
        from faster_whisper import WhisperModel

        model = WhisperModel(size, device="auto", compute_type="int8")
        segments_iter, _ = model.transcribe(str(video_path), vad_filter=True)
        results: list[Segment] = []
        for idx, s in enumerate(segments_iter, start=1):
            txt = (s.text or "").strip()
            if txt and s.end > s.start:
                results.append(Segment(id=idx, start=round(s.start, 2), end=round(s.end, 2), text=txt))
        logger.info("faster-whisper detected %d speech segments.", len(results))
        return results
    except ImportError:
        pass

    # Fallback to openai-whisper if installed
    try:
        import whisper  # type: ignore

        model = whisper.load_model(size)
        out = model.transcribe(str(video_path))
        results = []
        for idx, s in enumerate(out.get("segments", []), start=1):
            txt = str(s.get("text", "")).strip()
            if txt and float(s["end"]) > float(s["start"]):
                results.append(
                    Segment(
                        id=idx,
                        start=round(float(s["start"]), 2),
                        end=round(float(s["end"]), 2),
                        text=txt,
                    )
                )
        logger.info("openai-whisper detected %d speech segments.", len(results))
        return results
    except ImportError:
        logger.info("Local Whisper package not installed; treating video as gameplay+music (narration mode).")
        return []


def generate_gameplay_narrations(
    segments: list[Segment],
    preset: dict[str, Any],
    llm_client: LLMClient | None = None,
) -> list[Segment]:
    """Ask LLM to write short market-styled narration lines for gameplay-only segments."""
    if not segments:
        return []
    client = llm_client or get_llm_client()
    lang = str(preset.get("language", "en"))
    lang_name = str(preset.get("language_name", lang))
    tts_style = str(preset.get("tts", {}).get("style", "energetic"))

    system_prompt = (
        f"You write short, punchy gaming voiceover narration in {lang_name} ({lang}) "
        f"with style '{tts_style}'. Each line must fit cleanly inside its segment duration. "
        f"Return JSON with key 'narrations': [{{'id': int, 'narration': str}}]."
    )
    payload = {
        "task": "write_narration",
        "language": lang,
        "segments": [
            {
                "id": s.id,
                "duration": round(s.end - s.start, 2),
                "text": s.text,
                "translated_text": s.translated_text or s.telop_text or s.text,
            }
            for s in segments
        ],
    }
    resp = client.complete_json(system_prompt, json.dumps(payload, ensure_ascii=False))
    by_id = {int(x["id"]): str(x.get("narration", "")).strip() for x in resp.get("narrations", []) if "id" in x}

    out: list[Segment] = []
    for seg in segments:
        nar = seg.narration_text.strip() or by_id.get(seg.id) or seg.translated_text or seg.text
        out.append(seg.model_copy(update={"narration_text": nar}))
    return out


def _apply_atempo(input_wav: Path, output_wav: Path, ratio: float, ffmpeg_bin: str | None = None) -> Path:
    clamped = min(MAX_TEMPO_RATIO, max(0.85, ratio))
    ff = ffmpeg_bin or get_settings().ffmpeg_bin
    run_subprocess(
        [
            ff,
            "-y",
            "-hide_banner",
            "-loglevel",
            "warning",
            "-i",
            str(input_wav),
            "-filter:a",
            f"atempo={clamped:.4f}",
            "-ar",
            "44100",
            "-ac",
            "1",
            str(output_wav),
        ],
        timeout=60,
    )
    return output_wav


def synthesize_fitted_segment(
    text: str,
    target_duration: float,
    output_wav: Path,
    preset: dict[str, Any],
    tts_provider: TTSProvider,
    llm_client: LLMClient | None = None,
) -> tuple[Path, str, float]:
    """Synthesize TTS and fit within `target_duration`.

    - If actual <= target: keep as-is.
    - If 1.0 < actual/target <= 1.15: speed up with FFmpeg `atempo` (capped at 1.15x).
    - If actual/target > 1.15: ask LLM to shorten text, re-synthesize, and apply <= 1.15x atempo if still needed.
    Returns (wav_path, final_text, applied_tempo).
    """
    tts_cfg = preset.get("tts", {})
    voice = str(tts_cfg.get("voice", "en-US-GuyNeural"))
    rate = str(tts_cfg.get("rate", "+0%"))
    pitch = str(tts_cfg.get("pitch", "+0Hz"))
    lang = str(preset.get("language", "en"))

    raw_wav = output_wav.with_name(output_wav.stem + "_raw.wav")
    tts_provider.synthesize(text, raw_wav, voice=voice, rate=rate, pitch=pitch)
    dur = probe_audio_duration(raw_wav)
    safe_target = max(0.6, target_duration)
    final_text = text

    if dur <= safe_target:
        raw_wav.replace(output_wav)
        return output_wav, final_text, 1.0

    ratio = dur / safe_target
    if ratio <= MAX_TEMPO_RATIO:
        _apply_atempo(raw_wav, output_wav, ratio)
        raw_wav.unlink(missing_ok=True)
        return output_wav, final_text, round(ratio, 3)

    # Exceeds 1.15x -> ask LLM to shorten the line cleanly
    client = llm_client or get_llm_client()
    target_chars = max(10, int(len(text) * (safe_target * MAX_TEMPO_RATIO / max(0.1, dur))))
    shortened = client.complete_text(
        f"Shorten this {lang} game narration line so it can be spoken faster while keeping core meaning. "
        f"Output ONLY the shortened sentence.",
        f"MAX_CHARS={target_chars}\nTEXT: {text}",
    ).strip()
    if shortened and len(shortened) < len(text):
        final_text = shortened
        tts_provider.synthesize(final_text, raw_wav, voice=voice, rate=rate, pitch=pitch)
        dur = probe_audio_duration(raw_wav)

    final_ratio = min(MAX_TEMPO_RATIO, max(1.0, dur / safe_target))
    if final_ratio > 1.01:
        _apply_atempo(raw_wav, output_wav, final_ratio)
        raw_wav.unlink(missing_ok=True)
        return output_wav, final_text, round(final_ratio, 3)

    raw_wav.replace(output_wav)
    return output_wav, final_text, 1.0


def build_voice_track(
    segments: list[Segment],
    preset: dict[str, Any],
    work_dir: Path,
    total_duration: float,
    tts_provider: TTSProvider | None = None,
    llm_client: LLMClient | None = None,
) -> tuple[Path, list[Segment]]:
    """Synthesize each segment, fit its duration, and assemble a single timestamp-aligned voice WAV."""
    work_dir.mkdir(parents=True, exist_ok=True)
    provider = tts_provider or get_tts_provider()
    client = llm_client or get_llm_client()
    ff = get_settings().ffmpeg_bin

    clip_entries: list[tuple[float, Path]] = []
    updated_segments: list[Segment] = []

    for idx, seg in enumerate(segments):
        spoken = (seg.narration_text or seg.translated_text or seg.subtitle_text or seg.text).strip()
        if not spoken:
            updated_segments.append(seg)
            continue
        seg_wav = work_dir / f"seg_{idx:03d}.wav"
        slot_dur = max(0.8, seg.end - seg.start)
        wav_path, final_spoken, tempo = synthesize_fitted_segment(
            text=spoken,
            target_duration=slot_dur,
            output_wav=seg_wav,
            preset=preset,
            tts_provider=provider,
            llm_client=client,
        )
        logger.debug("Segment %d TTS ready (tempo=%.2fx): %s", seg.id, tempo, final_spoken)
        clip_entries.append((seg.start, wav_path))
        updated_segments.append(
            seg.model_copy(update={"narration_text": final_spoken, "audio_path": str(wav_path)})
        )

    voice_track = work_dir / "voice_track.wav"
    if not clip_entries:
        # Generate silent track
        run_subprocess(
            [
                ff,
                "-y",
                "-hide_banner",
                "-loglevel",
                "warning",
                "-f",
                "lavfi",
                "-i",
                f"anullsrc=r=44100:cl=stereo:d={max(1.0, total_duration):.3f}",
                str(voice_track),
            ],
            timeout=60,
        )
        return voice_track, updated_segments

    cmd = [ff, "-y", "-hide_banner", "-loglevel", "warning"]
    cmd.extend(["-f", "lavfi", "-i", f"anullsrc=r=44100:cl=stereo:d={max(1.0, total_duration):.3f}"])
    for _, wav in clip_entries:
        cmd.extend(["-i", str(wav)])

    filter_parts: list[str] = []
    mix_inputs = ["[0:a]"]
    for i, (start_sec, _) in enumerate(clip_entries, start=1):
        delay_ms = max(0, int(round(start_sec * 1000)))
        filter_parts.append(
            f"[{i}:a]aresample=44100,aformat=channel_layouts=stereo,adelay={delay_ms}|{delay_ms}[v{i}]"
        )
        mix_inputs.append(f"[v{i}]")

    filter_parts.append(
        f"{''.join(mix_inputs)}amix=inputs={len(mix_inputs)}:duration=first:dropout_transition=0:normalize=0[vout]"
    )
    cmd.extend(
        [
            "-filter_complex",
            ";".join(filter_parts),
            "-map",
            "[vout]",
            "-t",
            f"{total_duration:.3f}",
            "-ar",
            "44100",
            "-ac",
            "2",
            str(voice_track),
        ]
    )
    run_subprocess(cmd, timeout=300)
    return voice_track, updated_segments


def build_ducking_mix_command(
    input_video: Path | str,
    voice_track: Path | str,
    output_video: Path | str,
    has_original_audio: bool = True,
    ffmpeg_bin: str | None = None,
) -> list[str]:
    """Build FFmpeg command that ducks background music while voice speaks (sidechaincompress)."""
    ff = ffmpeg_bin or get_settings().ffmpeg_bin
    if has_original_audio:
        # Split voice into trigger [sc] and audible mix [vox]; duck BGM via sidechaincompress
        fc = (
            "[1:a]asplit=2[sc][vox];"
            "[0:a]volume=0.85[bgm];"
            "[bgm][sc]sidechaincompress=threshold=0.02:ratio=8:attack=25:release=350[ducked];"
            "[ducked][vox]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[aout]"
        )
        return [
            ff,
            "-y",
            "-hide_banner",
            "-loglevel",
            "warning",
            "-i",
            str(input_video),
            "-i",
            str(voice_track),
            "-filter_complex",
            fc,
            "-map",
            "0:v:0",
            "-map",
            "[aout]",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-shortest",
            "-movflags",
            "+faststart",
            str(output_video),
        ]

    # Original video had no audio -> simply mux voice track
    return [
        ff,
        "-y",
        "-hide_banner",
        "-loglevel",
        "warning",
        "-i",
        str(input_video),
        "-i",
        str(voice_track),
        "-map",
        "0:v:0",
        "-map",
        "1:a:0",
        "-c:v",
        "copy",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-shortest",
        "-movflags",
        "+faststart",
        str(output_video),
    ]


def apply_voiceover(
    input_video: Path | str,
    output_video: Path | str,
    segments: list[Segment],
    preset: dict[str, Any],
    meta: VideoMetadata,
    work_dir: Path,
    voice_mode: str = "auto",
    tts_provider: TTSProvider | None = None,
    llm_client: LLMClient | None = None,
) -> tuple[Path, Path, list[Segment]]:
    """Full Step 6 runner: prepare narration/dubbing, build voice track, and mix with BGM ducking."""
    prepared_segments = segments
    if voice_mode in ("auto", "narration"):
        # Write natural market commentary for any segment lacking explicit narration_text
        if any(not s.narration_text.strip() for s in segments):
            prepared_segments = generate_gameplay_narrations(segments, preset, llm_client=llm_client)

    voice_wav, updated_segments = build_voice_track(
        segments=prepared_segments,
        preset=preset,
        work_dir=work_dir,
        total_duration=meta.duration,
        tts_provider=tts_provider,
        llm_client=llm_client,
    )
    out = Path(output_video)
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = build_ducking_mix_command(
        input_video=input_video,
        voice_track=voice_wav,
        output_video=out,
        has_original_audio=meta.has_audio,
    )
    logger.info("Mixing voiceover with BGM ducking -> %s", out.name)
    run_subprocess(cmd, timeout=600)
    return out, voice_wav, updated_segments


def synthesize_segment_preview(
    text: str,
    preset: dict[str, Any],
    output_path: Path,
    tts_provider: TTSProvider | None = None,
) -> Path:
    """Generate a single-segment audio preview for the Review screen audition button."""
    provider = tts_provider or get_tts_provider()
    tts_cfg = preset.get("tts", {})
    try:
        return provider.synthesize(
            text=text,
            output_path=output_path,
            voice=str(tts_cfg.get("voice", "en-US-GuyNeural")),
            rate=str(tts_cfg.get("rate", "+0%")),
            pitch=str(tts_cfg.get("pitch", "+0Hz")),
        )
    except Exception as exc:
        logger.warning("Primary TTS '%s' failed (%s); falling back to MockTTSProvider.", provider.name, exc)
        return MockTTSProvider().synthesize(
            text=text,
            output_path=output_path,
            voice=str(tts_cfg.get("voice", "mock")),
        )
