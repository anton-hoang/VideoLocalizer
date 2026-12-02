"""REST API routes for VideoLocalizer (batch multi-video/multi-market upload, progress, review, preview, audition, download)."""

from __future__ import annotations

import json
import shutil
import uuid
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse

from app.config import get_settings
from app.db import default_steps, get_db
from app.glossary import list_glossaries, load_glossary, save_glossary
from app.models import (
    FlipMode,
    GlossaryFile,
    JobArtifacts,
    JobOptions,
    JobRecord,
    JobStatus,
    PresetSummary,
    PreviewFrameRequest,
    ReviewUpdateRequest,
    Segment,
    SubtitleStyleMode,
)
from app.pipeline.ffmpeg_utils import detect_active_encoder, detect_nvenc_available
from app.pipeline.overlay import render_preview_frame
from app.pipeline.segment import is_ocr_available, is_tesseract_available
from app.pipeline.voice import VOICE_CLONING_SUPPORTED, synthesize_segment_preview
from app.presets import get_preset_store
from app.queue_worker import get_queue_manager

router = APIRouter(prefix="/api", tags=["videolocalizer"])


@router.get("/health")
def health_check():
    store = get_preset_store()
    fonts = store.validate_startup_fonts()
    settings = get_settings()
    return {
        "status": "ok",
        "nvenc_available": detect_nvenc_available(settings.ffmpeg_bin),
        "video_encoder": detect_active_encoder(settings.ffmpeg_bin, prefer_hw=settings.prefer_nvenc),
        "tesseract_available": is_tesseract_available(),
        "ocr_available": is_ocr_available(),
        "ocr_engine": "tesseract" if is_tesseract_available() else ("rapidocr" if is_ocr_available() else "none"),
        "llm_provider": settings.llm_provider,
        "llm_model": settings.llm_model,
        "tts_provider": settings.tts_provider,
        "voice_cloning_supported": VOICE_CLONING_SUPPORTED,
        "fonts": fonts,
    }


@router.get("/presets", response_model=list[PresetSummary])
def get_presets():
    store = get_preset_store()
    items = []
    for p in store.list_presets():
        items.append(
            PresetSummary(
                code=p["code"],
                name=p.get("name", p["code"]),
                language=p.get("language", "en"),
                language_name=p.get("language_name", "English"),
                font_path=p.get("_resolved_font_path"),
                font_ok=bool(p.get("_font_ok", False)),
                tts_voice=p.get("tts", {}).get("voice", ""),
                raw={k: v for k, v in p.items() if not k.startswith("_")},
            )
        )
    return items


@router.get("/glossaries", response_model=list[str])
def api_list_glossaries():
    return list_glossaries()


@router.get("/glossaries/{name}", response_model=GlossaryFile)
def api_get_glossary(name: str):
    return load_glossary(name)


@router.put("/glossaries/{name}", response_model=GlossaryFile)
def api_save_glossary(name: str, payload: GlossaryFile):
    save_glossary(name, payload)
    return payload


@router.post("/jobs/batch", response_model=list[JobRecord])
async def create_batch_jobs(
    files: list[UploadFile] = File(...),
    markets: str = Form(...),  # JSON array e.g. '["ja","vn"]' or comma-separated 'ja,vn'
    rights_confirmed: bool = Form(False),
    video_source: str = Form(""),
    user_commentary_note: str = Form(""),
    zoom: float = Form(1.15),
    flip: str = Form("none"),
    enable_voice: bool = Form(False),
    voice_mode: str = Form("auto"),
    enable_subtitles: bool = Form(True),
    burn_subtitles: bool = Form(True),
    subtitle_mode: str = Form("karaoke"),
    enable_thumbnail: bool = Form(True),
    enable_avatar: bool = Form(False),
    export_vertical: bool = Form(False),
    shorts_highlights_only: bool = Form(True),
    shorts_target_duration: int = Form(58),
    export_light: bool = Form(True),
    intro_title: str = Form(""),
    glossary_name: str = Form("default_game"),
    manual_segments_json: str = Form(""),
):
    """Upload one or more videos and launch localization jobs for one or more markets simultaneously.

    MANDATORY ETHICS CHECK: Rejects request with HTTP 400 if `rights_confirmed` is not True.
    """
    if not rights_confirmed:
        raise HTTPException(
            status_code=400,
            detail=(
                "Bạn bắt buộc phải tích xác nhận 'Tôi sở hữu video này hoặc đã được chủ sở hữu cho phép' "
                "trước khi xử lý."
            ),
        )

    if not files:
        raise HTTPException(status_code=400, detail="Vui lòng tải lên ít nhất một video.")

    # Parse market list
    try:
        parsed_markets = json.loads(markets) if markets.strip().startswith("[") else [m.strip() for m in markets.split(",")]
    except json.JSONDecodeError:
        parsed_markets = [m.strip() for m in markets.split(",")]
    market_codes = [m.lower() for m in parsed_markets if m]
    if not market_codes:
        raise HTTPException(status_code=400, detail="Vui lòng chọn ít nhất một thị trường đích.")

    store = get_preset_store()
    for code in market_codes:
        try:
            store.get(code)
        except KeyError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    manual_segments: list[Segment] | None = None
    if manual_segments_json.strip():
        try:
            raw_segs = json.loads(manual_segments_json)
            manual_segments = [Segment.model_validate(s) for s in raw_segs]
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"manual_segments_json không hợp lệ: {exc}") from exc

    if not (1.0 <= zoom <= 1.5):
        raise HTTPException(status_code=400, detail="Hệ số zoom phải nằm trong khoảng 1.0 đến 1.5.")

    batch_id = uuid.uuid4().hex[:10]
    uploads_dir = get_settings().data_dir / "uploads" / batch_id
    uploads_dir.mkdir(parents=True, exist_ok=True)

    db = get_db()
    qm = get_queue_manager()
    created_jobs: list[JobRecord] = []

    for up in files:
        safe_name = Path(up.filename or "video.mp4").name
        saved_path = uploads_dir / f"{uuid.uuid4().hex[:6]}_{safe_name}"
        with saved_path.open("wb") as out_f:
            shutil.copyfileobj(up.file, out_f)

        for market in market_codes:
            job_id = uuid.uuid4().hex[:12]
            options = JobOptions(
                market=market,
                zoom=zoom,
                flip=FlipMode(flip),
                enable_voice=enable_voice,
                voice_mode=voice_mode,  # type: ignore
                enable_subtitles=enable_subtitles,
                burn_subtitles=burn_subtitles,
                subtitle_mode=SubtitleStyleMode(subtitle_mode),
                enable_thumbnail=enable_thumbnail,
                enable_avatar=enable_avatar,
                export_vertical=export_vertical,
                shorts_highlights_only=shorts_highlights_only,
                shorts_target_duration=max(15, min(180, shorts_target_duration)),
                export_light=export_light,
                intro_title=intro_title,
                glossary_name=glossary_name,
                manual_segments=manual_segments,
                rights_confirmed=True,
                video_source=video_source.strip(),
                user_commentary_note=user_commentary_note.strip(),
            )
            job = JobRecord(
                id=job_id,
                batch_id=batch_id,
                filename=safe_name,
                market=market,
                status=JobStatus.QUEUED,
                progress=0,
                current_step="queued",
                options=options,
                steps=default_steps(),
                artifacts=JobArtifacts(input_video=str(saved_path)),
                logs=[f"Đã tạo job cho {safe_name} -> thị trường {market.upper()}."],
            )
            db.create_job(job)
            await qm.enqueue_prepare(job_id)
            created_jobs.append(job)

    return created_jobs


@router.get("/jobs", response_model=list[JobRecord])
def list_jobs(limit: int = 100):
    return get_db().list_jobs(limit=limit)


@router.get("/jobs/{job_id}", response_model=JobRecord)
def get_job(job_id: str):
    job = get_db().get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Không tìm thấy job.")
    return job


@router.post("/jobs/{job_id}/cancel", response_model=JobRecord)
def cancel_job(job_id: str):
    job = get_db().mark_cancelled(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Không tìm thấy job.")
    get_db().append_log(job_id, "Người dùng đã yêu cầu huỷ job.")
    return job


@router.post("/jobs/{job_id}/retry", response_model=JobRecord)
async def retry_job(job_id: str):
    db = get_db()
    job = db.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Không tìm thấy job.")
    job.error = None
    qm = get_queue_manager()
    # Resume from whichever phase didn't finish, preserving earlier intermediate results
    if job.artifacts.metadata and job.artifacts.segments and job.status in (JobStatus.FAILED, JobStatus.AWAITING_REVIEW):
        job.status = JobStatus.QUEUED
        db.save_job(job)
        await qm.enqueue_render(job_id)
    else:
        job.status = JobStatus.QUEUED
        db.save_job(job)
        await qm.enqueue_prepare(job_id)
    return db.get_job(job_id)  # type: ignore


@router.put("/jobs/{job_id}/review", response_model=JobRecord)
async def update_review(job_id: str, payload: ReviewUpdateRequest):
    db = get_db()
    job = db.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Không tìm thấy job.")

    job.artifacts.segments = payload.segments
    if payload.intro_title is not None:
        job.options.intro_title = payload.intro_title
    if payload.export_vertical is not None:
        job.options.export_vertical = payload.export_vertical
    if payload.shorts_highlights_only is not None:
        job.options.shorts_highlights_only = payload.shorts_highlights_only
    if payload.shorts_target_duration is not None:
        job.options.shorts_target_duration = max(15, min(180, payload.shorts_target_duration))
    if job.artifacts.metadata:
        if payload.titles is not None:
            job.artifacts.metadata.titles = payload.titles
        if payload.description is not None:
            job.artifacts.metadata.description = payload.description
        if payload.hashtags is not None:
            job.artifacts.metadata.hashtags = payload.hashtags
    db.save_job(job)
    db.append_log(job_id, "Đã lưu chỉnh sửa rà soát (telop/phụ đề/thuyết minh).")

    if payload.render_immediately:
        job.status = JobStatus.RENDERING
        db.save_job(job)
        await get_queue_manager().enqueue_render(job_id)

    return db.get_job(job_id)  # type: ignore


@router.post("/jobs/{job_id}/render", response_model=JobRecord)
async def trigger_final_render(job_id: str):
    db = get_db()
    job = db.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Không tìm thấy job.")
    if job.status not in (JobStatus.AWAITING_REVIEW, JobStatus.FAILED, JobStatus.COMPLETED):
        raise HTTPException(status_code=400, detail=f"Job đang ở trạng thái '{job.status.value}', chưa thể render cuối.")
    job.status = JobStatus.RENDERING
    job.error = None
    db.save_job(job)
    await get_queue_manager().enqueue_render(job_id)
    return db.get_job(job_id)  # type: ignore


@router.post("/jobs/{job_id}/preview-frame")
def api_preview_frame(job_id: str, payload: PreviewFrameRequest):
    db = get_db()
    job = db.get_job(job_id)
    if not job or not job.artifacts.input_video or not job.artifacts.analysis:
        raise HTTPException(status_code=404, detail="Job chưa sẵn sàng để xem trước khung hình.")

    preset = get_preset_store().get(job.market)
    job_dir = get_settings().data_dir / "jobs" / job_id
    out_png = job_dir / "preview_frame.png"
    render_preview_frame(
        input_video=job.artifacts.input_video,
        output_image=out_png,
        preset=preset,
        meta=job.artifacts.analysis,
        work_dir=job_dir / "overlay_work",
        timestamp=payload.timestamp,
        zoom=job.options.zoom,
        flip=job.options.flip.value,
        telop_text=payload.telop_text or "",
        subtitle_text=payload.subtitle_text or "",
        intro_title=payload.intro_title or "",
    )
    job.artifacts.preview_frame = str(out_png)
    db.save_job(job)
    return FileResponse(str(out_png), media_type="image/png")


@router.post("/jobs/{job_id}/audition-voice")
def api_audition_voice(job_id: str, text: str = Form(...)):
    job = get_db().get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Không tìm thấy job.")
    preset = get_preset_store().get(job.market)
    job_dir = get_settings().data_dir / "jobs" / job_id / "audition"
    out_wav = job_dir / f"audition_{uuid.uuid4().hex[:6]}.wav"
    audio_path = synthesize_segment_preview(text=text, preset=preset, output_path=out_wav)
    return FileResponse(str(audio_path), media_type="audio/wav", filename="preview_voice.wav")


@router.get("/jobs/{job_id}/files/{artifact_key}")
def download_artifact(job_id: str, artifact_key: str):
    job = get_db().get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Không tìm thấy job.")

    mapping = {
        "final_video": (job.artifacts.final_video, "video/mp4"),
        "light_video": (job.artifacts.light_video, "video/mp4"),
        "vertical_video": (job.artifacts.vertical_video, "video/mp4"),
        "srt": (job.artifacts.srt_path, "application/x-subrip"),
        "vtt": (job.artifacts.vtt_path, "text/vtt"),
        "ass": (job.artifacts.ass_path, "text/plain"),
        "thumbnail": (job.artifacts.thumbnail_path, "image/png"),
        "avatar": (job.artifacts.avatar_path, "image/png"),
        "preview_frame": (job.artifacts.preview_frame, "image/png"),
        "voice_audio": (job.artifacts.voice_audio, "audio/wav"),
    }
    if artifact_key not in mapping:
        raise HTTPException(status_code=400, detail=f"Artifact không hợp lệ: {artifact_key}")
    path_str, media_type = mapping[artifact_key]
    if not path_str or not Path(path_str).exists():
        raise HTTPException(status_code=404, detail=f"Chưa có file '{artifact_key}'.")

    p = Path(path_str)
    return FileResponse(str(p), media_type=media_type, filename=p.name)
