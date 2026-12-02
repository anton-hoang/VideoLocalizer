"""Pydantic data models for VideoLocalizer jobs, segments, presets, and API payloads."""

from __future__ import annotations

from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


class FlipMode(str, Enum):
    NONE = "none"
    HORIZONTAL = "horizontal"
    VERTICAL = "vertical"


class SubtitleStyleMode(str, Enum):
    SENTENCE = "sentence"
    KARAOKE = "karaoke"


class JobStatus(str, Enum):
    QUEUED = "queued"
    PROCESSING = "processing"
    AWAITING_REVIEW = "awaiting_review"
    RENDERING = "rendering"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    FAILED = "failed"


class StepStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    SKIPPED = "skipped"
    FAILED = "failed"


class VideoMetadata(BaseModel):
    duration: float = Field(..., ge=0.0)
    width: int = Field(..., gt=0)
    height: int = Field(..., gt=0)
    fps: float = Field(..., gt=0.0)
    has_audio: bool = False
    video_codec: str = ""
    audio_codec: str = ""
    bitrate: int = 0


class Segment(BaseModel):
    id: int = 0
    start: float = Field(..., ge=0.0)
    end: float = Field(..., gt=0.0)
    text: str = ""
    translated_text: str = ""
    telop_text: str = ""
    subtitle_text: str = ""
    narration_text: str = ""
    audio_path: str | None = None
    is_highlight: bool = False

    @field_validator("end")
    @classmethod
    def check_end_after_start(cls, v: float, info) -> float:
        start = info.data.get("start", 0.0)
        if v <= start:
            raise ValueError("Segment end must be greater than start")
        return v


class HighlightClip(BaseModel):
    start: float = Field(..., ge=0.0)
    end: float = Field(..., gt=0.0)
    score: float = 0.0
    label: str = ""
    reason: str = ""


class JobOptions(BaseModel):
    market: str = Field(..., min_length=2, max_length=16)
    zoom: float = Field(default=1.15, ge=1.0, le=1.5)
    flip: FlipMode = FlipMode.NONE
    enable_voice: bool = False
    voice_mode: Literal["auto", "narration", "dub"] = "auto"
    enable_subtitles: bool = True
    burn_subtitles: bool = True
    subtitle_mode: SubtitleStyleMode = SubtitleStyleMode.KARAOKE
    enable_thumbnail: bool = True
    enable_avatar: bool = False
    export_vertical: bool = False
    shorts_highlights_only: bool = True
    shorts_target_duration: int = Field(default=58, ge=15, le=180)
    export_light: bool = True
    intro_title: str = ""
    glossary_name: str = "default_game"
    manual_segments: list[Segment] | None = None
    # Mandatory copyright & ethics fields
    rights_confirmed: bool = False
    video_source: str = ""
    user_commentary_note: str = ""


class GeneratedMetadata(BaseModel):
    titles: list[str] = Field(default_factory=list)
    description: str = ""
    hashtags: list[str] = Field(default_factory=list)
    features: list[str] = Field(default_factory=list)
    source_credit_included: bool = False
    ai_voice_disclosure_included: bool = False


class StepRecord(BaseModel):
    name: str
    label: str
    status: StepStatus = StepStatus.PENDING
    progress: int = 0
    message: str = ""


class JobArtifacts(BaseModel):
    input_video: str | None = None
    analysis: VideoMetadata | None = None
    segments: list[Segment] = Field(default_factory=list)
    transformed_video: str | None = None
    overlay_video: str | None = None
    voice_audio: str | None = None
    voiced_video: str | None = None
    srt_path: str | None = None
    vtt_path: str | None = None
    ass_path: str | None = None
    preview_frame: str | None = None
    thumbnail_path: str | None = None
    avatar_path: str | None = None
    final_video: str | None = None
    light_video: str | None = None
    vertical_video: str | None = None
    shorts_clips: list[HighlightClip] = Field(default_factory=list)
    metadata: GeneratedMetadata | None = None


class JobRecord(BaseModel):
    id: str
    batch_id: str | None = None
    filename: str
    market: str
    status: JobStatus = JobStatus.QUEUED
    progress: int = 0
    current_step: str = "queued"
    options: JobOptions
    steps: list[StepRecord] = Field(default_factory=list)
    artifacts: JobArtifacts = Field(default_factory=JobArtifacts)
    logs: list[str] = Field(default_factory=list)
    error: str | None = None
    created_at: str = ""
    updated_at: str = ""


class ReviewUpdateRequest(BaseModel):
    intro_title: str | None = None
    segments: list[Segment]
    titles: list[str] | None = None
    description: str | None = None
    hashtags: list[str] | None = None
    export_vertical: bool | None = None
    shorts_highlights_only: bool | None = None
    shorts_target_duration: int | None = None
    render_immediately: bool = False


class PreviewFrameRequest(BaseModel):
    timestamp: float = Field(default=2.0, ge=0.0)
    telop_text: str | None = None
    subtitle_text: str | None = None
    intro_title: str | None = None


class GlossaryTerm(BaseModel):
    source: str
    keep_original: bool = False
    translations: dict[str, str] = Field(default_factory=dict)


class GlossaryFile(BaseModel):
    game: str
    description: str = ""
    terms: list[GlossaryTerm] = Field(default_factory=list)


class PresetSummary(BaseModel):
    code: str
    name: str
    language: str
    language_name: str
    font_path: str | None = None
    font_ok: bool = False
    tts_voice: str = ""
    raw: dict[str, Any] = Field(default_factory=dict)
