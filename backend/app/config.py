"""Application configuration loaded exclusively from environment variables (.env)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(PROJECT_ROOT / ".env", override=False)


def _resolve_path(env_key: str, default_rel: str) -> Path:
    raw = os.getenv(env_key, "").strip()
    if not raw:
        return (PROJECT_ROOT / default_rel).resolve()
    p = Path(raw)
    if not p.is_absolute():
        return (PROJECT_ROOT / p).resolve()
    return p.resolve()


@dataclass(frozen=True)
class Settings:
    app_host: str
    app_port: int
    log_level: str

    data_dir: Path
    presets_dir: Path
    glossaries_dir: Path
    database_path: Path

    ffmpeg_bin: str
    ffprobe_bin: str
    tesseract_cmd: str
    prefer_nvenc: bool

    llm_provider: str
    llm_api_key: str
    llm_base_url: str
    llm_model: str

    tts_provider: str
    asr_provider: str
    whisper_model: str
    max_concurrent_jobs: int


def get_settings() -> Settings:
    return Settings(
        app_host=os.getenv("APP_HOST", "0.0.0.0"),
        app_port=int(os.getenv("APP_PORT", "8000")),
        log_level=os.getenv("LOG_LEVEL", "INFO"),
        data_dir=_resolve_path("DATA_DIR", "data"),
        presets_dir=_resolve_path("PRESETS_DIR", "presets"),
        glossaries_dir=_resolve_path("GLOSSARIES_DIR", "glossaries"),
        database_path=_resolve_path("DATABASE_PATH", "data/videolocalizer.db"),
        ffmpeg_bin=os.getenv("FFMPEG_BIN", "ffmpeg").strip() or "ffmpeg",
        ffprobe_bin=os.getenv("FFPROBE_BIN", "ffprobe").strip() or "ffprobe",
        tesseract_cmd=os.getenv("TESSERACT_CMD", "").strip(),
        prefer_nvenc=os.getenv("PREFER_NVENC", "true").lower() in ("1", "true", "yes"),
        llm_provider=os.getenv("LLM_PROVIDER", "mock").strip().lower(),
        llm_api_key=os.getenv("LLM_API_KEY", "").strip(),
        llm_base_url=os.getenv("LLM_BASE_URL", "https://api.openai.com/v1").strip(),
        llm_model=os.getenv("LLM_MODEL", "gpt-4o-mini").strip(),
        tts_provider=os.getenv("TTS_PROVIDER", "edge").strip().lower(),
        asr_provider=os.getenv("ASR_PROVIDER", "whisper").strip().lower(),
        whisper_model=os.getenv("WHISPER_MODEL", "base").strip(),
        max_concurrent_jobs=max(1, int(os.getenv("MAX_CONCURRENT_JOBS", "2"))),
    )
