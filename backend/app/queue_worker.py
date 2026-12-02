"""Asyncio background job queue with 2-phase execution (Prepare -> Review -> Final Render),
cancellation, and per-step intermediate persistence so errors never lose earlier work."""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path

from app.config import get_settings
from app.db import JobDatabase, get_db
from app.glossary import load_glossary
from app.models import JobRecord, JobStatus, Segment, StepStatus
from app.pipeline.analyze import analyze_video
from app.pipeline.export import export_videos
from app.pipeline.highlights import create_shorts_highlights
from app.pipeline.metadata import generate_metadata
from app.pipeline.overlay import apply_overlay, render_preview_frame
from app.pipeline.segment import detect_segments, is_ocr_available, is_tesseract_available
from app.pipeline.subtitles import burn_ass_subtitles, generate_ass, generate_srt, generate_vtt
from app.pipeline.thumbnail import generate_channel_avatar, generate_thumbnail
from app.pipeline.transform import transform_video
from app.pipeline.translate import translate_segments
from app.pipeline.voice import apply_voiceover, generate_gameplay_narrations, transcribe_speech_whisper
from app.presets import get_preset_store

logger = logging.getLogger(__name__)


class JobCancelledError(Exception):
    """Raised internally when a job is cancelled by the user."""


class JobQueueManager:
    def __init__(self, db: JobDatabase | None = None) -> None:
        self.db = db or get_db()
        self._queue: asyncio.Queue[tuple[str, str]] | None = None
        self._workers: list[asyncio.Task] = []
        self._running = False

    async def start(self) -> None:
        if self._running:
            return
        self._queue = asyncio.Queue()
        self._running = True
        concurrency = get_settings().max_concurrent_jobs
        for i in range(concurrency):
            self._workers.append(asyncio.create_task(self._worker_loop(i)))
        logger.info("JobQueueManager started with %d background workers.", concurrency)

    async def stop(self) -> None:
        self._running = False
        for w in self._workers:
            w.cancel()
        if self._workers:
            await asyncio.gather(*self._workers, return_exceptions=True)
        self._workers.clear()
        self._queue = None

    async def enqueue_prepare(self, job_id: str) -> None:
        if self._queue is None:
            await self.start()
        assert self._queue is not None
        await self._queue.put((job_id, "prepare"))

    async def enqueue_render(self, job_id: str) -> None:
        if self._queue is None:
            await self.start()
        assert self._queue is not None
        await self._queue.put((job_id, "render"))

    async def _worker_loop(self, worker_id: int) -> None:
        assert self._queue is not None
        while self._running:
            try:
                job_id, phase = await self._queue.get()
            except asyncio.CancelledError:
                break
            try:
                if phase == "prepare":
                    await asyncio.to_thread(self.run_prepare_sync, job_id)
                elif phase == "render":
                    await asyncio.to_thread(self.run_render_sync, job_id)
            except JobCancelledError:
                logger.info("[Worker %d] Job %s cancelled.", worker_id, job_id)
            except Exception as exc:
                logger.exception("[Worker %d] Job %s failed in phase %s: %s", worker_id, job_id, phase, exc)
                job = self.db.get_job(job_id)
                if job and job.status != JobStatus.CANCELLED:
                    job.status = JobStatus.FAILED
                    job.error = str(exc)
                    self.db.save_job(job)
                    self.db.append_log(job_id, f"LỖI ({phase}): {exc}")
            finally:
                self._queue.task_done()

    def _check_cancel(self, job_id: str) -> None:
        if self.db.is_cancelled(job_id):
            raise JobCancelledError(f"Job {job_id} was cancelled")

    def _job_dir(self, job_id: str) -> Path:
        p = get_settings().data_dir / "jobs" / job_id
        p.mkdir(parents=True, exist_ok=True)
        return p

    def run_prepare_sync(self, job_id: str) -> JobRecord:
        """Phase A: analyze -> segment -> translate -> metadata -> preview frame -> AWAITING_REVIEW."""
        job = self.db.get_job(job_id)
        if not job:
            raise ValueError(f"Job not found: {job_id}")
        self._check_cancel(job_id)

        job.status = JobStatus.PROCESSING
        job.error = None
        self.db.save_job(job)

        job_dir = self._job_dir(job_id)
        preset = get_preset_store().get(job.market)
        input_path = Path(job.artifacts.input_video or "")

        # Step 1: Analyze
        if not job.artifacts.analysis:
            self.db.update_step(job_id, "analyze", StepStatus.RUNNING, 20, "Đang phân tích thông số video bằng ffprobe...", 5)
            meta = analyze_video(input_path)
            job = self.db.get_job(job_id)
            assert job is not None
            job.artifacts.analysis = meta
            self.db.save_job(job)
            self.db.update_step(
                job_id,
                "analyze",
                StepStatus.DONE,
                100,
                f"Đã phân tích: {meta.width}x{meta.height} @ {meta.fps}fps, {meta.duration:.1f}s, audio={'Có' if meta.has_audio else 'Không'}",
                12,
            )
        else:
            meta = job.artifacts.analysis

        self._check_cancel(job_id)

        # Step 2: Segment (manual or OCR)
        if not job.artifacts.segments:
            self.db.update_step(job_id, "segment", StepStatus.RUNNING, 20, "Đang dò đoạn caption...", 16)
            segments: list[Segment] = []
            if job.options.manual_segments:
                segments = detect_segments(input_path, manual_segments=job.options.manual_segments)
                seg_msg = f"Đã dùng {len(segments)} đoạn nhập tay."
            elif is_ocr_available():
                cache_path = input_path.with_suffix(input_path.suffix + ".ocr_cache.json")
                if cache_path.exists():
                    cached_raw = json.loads(cache_path.read_text(encoding="utf-8"))
                    segments = [Segment.model_validate(s) for s in cached_raw]
                    seg_msg = f"Tái sử dụng kết quả OCR đã lưu ({len(segments)} đoạn caption)."
                else:
                    engine_label = "Tesseract OCR" if is_tesseract_available() else "RapidOCR"
                    # Adaptive sampling: 1s for videos <= 2 min, 2s for longer 1080p60 videos on CPU OCR
                    interval = 2.0 if (meta.duration > 120.0 and not is_tesseract_available()) else 1.0

                    def _ocr_progress(done: int, total: int, hits: int) -> None:
                        pct = min(98, max(5, int(done * 100 / max(1, total))))
                        overall = 12 + int(pct * 0.12)
                        self.db.update_step(
                            job_id,
                            "segment",
                            StepStatus.RUNNING,
                            pct,
                            f"{engine_label}: đang quét khung {done}/{total} ({hits} khung có chữ)...",
                            overall,
                        )

                    segments = detect_segments(
                        input_path,
                        interval_seconds=interval,
                        on_progress=_ocr_progress,
                        cancel_check=lambda: self._check_cancel(job_id),
                        dedup_threshold=0.025,
                    )
                    if segments:
                        cache_path.write_text(
                            json.dumps([s.model_dump() for s in segments], ensure_ascii=False, indent=2),
                            encoding="utf-8",
                        )
                    seg_msg = f"{engine_label} dò được {len(segments)} đoạn caption."
            else:
                # Graceful fallback when Tesseract is not installed locally: try Whisper or create starter segments
                speech = transcribe_speech_whisper(input_path) if meta.has_audio else []
                if speech:
                    segments = speech
                    seg_msg = f"Tesseract chưa cài cục bộ; dùng Whisper dò được {len(segments)} đoạn lời thoại."
                else:
                    # Create clean evenly spaced starter segments so the user can edit them on Page 3
                    chunk = max(3.0, min(5.0, meta.duration / 3.0))
                    t = 0.0
                    idx = 1
                    while t < meta.duration - 0.5:
                        end = min(meta.duration, round(t + chunk, 2))
                        segments.append(Segment(id=idx, start=round(t, 2), end=end, text=f"Highlight {idx}"))
                        t = end
                        idx += 1
                    seg_msg = (
                        f"Tesseract chưa có trên máy cục bộ; tạo sẵn {len(segments)} đoạn khung để chỉnh ở màn hình rà soát."
                    )

            if not segments:
                segments = [Segment(id=1, start=0.0, end=max(1.0, round(meta.duration, 2)), text="Game Update Highlight")]
                seg_msg += " (Không thấy caption, tạo 1 đoạn mặc định)."

            job = self.db.get_job(job_id)
            assert job is not None
            job.artifacts.segments = segments
            self.db.save_job(job)
            self.db.update_step(job_id, "segment", StepStatus.DONE, 100, seg_msg, 24)

        self._check_cancel(job_id)

        # Step 3: Translate with glossary
        job = self.db.get_job(job_id)
        assert job is not None
        if any(not s.translated_text for s in job.artifacts.segments):
            self.db.update_step(job_id, "translate", StepStatus.RUNNING, 30, f"Đang dịch sang thị trường {job.market.upper()}...", 28)
            glossary = load_glossary(job.options.glossary_name)
            translated = translate_segments(job.artifacts.segments, preset=preset, glossary=glossary)
            if job.options.enable_voice:
                translated = generate_gameplay_narrations(translated, preset=preset)
            job = self.db.get_job(job_id)
            assert job is not None
            job.artifacts.segments = translated
            self.db.save_job(job)
            self.db.update_step(job_id, "translate", StepStatus.DONE, 100, f"Đã dịch {len(translated)} đoạn theo bảng thuật ngữ '{job.options.glossary_name}'.", 36)

        self._check_cancel(job_id)

        # Step 4 (pre-review): Metadata generation (3 titles, description + source credit + AI disclosure, hashtags)
        job = self.db.get_job(job_id)
        assert job is not None
        if not job.artifacts.metadata:
            self.db.update_step(job_id, "metadata", StepStatus.RUNNING, 40, "Đang tạo 3 tiêu đề, mô tả & hashtag...", 40)
            gen_meta = generate_metadata(
                segments=job.artifacts.segments,
                preset=preset,
                filename=job.filename,
                video_source=job.options.video_source,
                has_synthetic_voice=job.options.enable_voice,
            )
            job = self.db.get_job(job_id)
            assert job is not None
            job.artifacts.metadata = gen_meta
            if not job.options.intro_title and gen_meta.titles:
                job.options.intro_title = gen_meta.titles[0][:38]
            self.db.save_job(job)
            self.db.update_step(job_id, "metadata", StepStatus.DONE, 100, "Đã sinh 3 tiêu đề, mô tả ghi nguồn & hashtag.", 46)

        self._check_cancel(job_id)

        # Render initial preview frame for Page 3 review screen
        job = self.db.get_job(job_id)
        assert job is not None
        first_seg = job.artifacts.segments[0] if job.artifacts.segments else None
        preview_ts = min(meta.duration * 0.25, first_seg.start + 0.5) if first_seg else min(1.5, meta.duration / 2)
        preview_png = job_dir / "preview_frame.png"
        render_preview_frame(
            input_video=input_path,
            output_image=preview_png,
            preset=preset,
            meta=meta,
            work_dir=job_dir / "overlay_work",
            timestamp=preview_ts,
            zoom=job.options.zoom,
            flip=job.options.flip.value,
            telop_text=(first_seg.telop_text or first_seg.translated_text) if first_seg else "",
            subtitle_text=(first_seg.subtitle_text or first_seg.translated_text) if (first_seg and job.options.enable_subtitles) else "",
        )
        job.artifacts.preview_frame = str(preview_png)
        job.status = JobStatus.AWAITING_REVIEW
        self.db.save_job(job)
        self.db.update_step(
            job_id,
            "review",
            StepStatus.RUNNING,
            100,
            "Sẵn sàng rà soát! Hãy kiểm tra mốc thời gian, telop, phụ đề và khung xem trước rồi bấm Render cuối.",
            50,
        )
        return self.db.get_job(job_id)  # type: ignore

    def run_render_sync(self, job_id: str) -> JobRecord:
        """Phase B (after user review): transform -> overlay -> voice -> subtitles -> thumbnail -> export."""
        job = self.db.get_job(job_id)
        if not job:
            raise ValueError(f"Job not found: {job_id}")
        self._check_cancel(job_id)

        if not job.artifacts.analysis:
            raise RuntimeError("Job has not completed analysis yet.")

        job.status = JobStatus.RENDERING
        job.error = None
        self.db.save_job(job)
        self.db.update_step(job_id, "review", StepStatus.DONE, 100, "Người dùng đã duyệt nội dung rà soát.", 52)

        job_dir = self._job_dir(job_id)
        preset = get_preset_store().get(job.market)
        meta = job.artifacts.analysis
        input_path = Path(job.artifacts.input_video or "")

        # Step 4 (Pipeline): Transform (zoom + flip BEFORE text overlay)
        transformed_path = job_dir / "step4_transformed.mp4"
        if not (job.artifacts.transformed_video and Path(job.artifacts.transformed_video).exists()):
            self.db.update_step(
                job_id,
                "transform",
                StepStatus.RUNNING,
                5,
                f"Đang zoom {job.options.zoom:.2f}x & lật ({job.options.flip.value}) trước khi chèn chữ...",
                54,
            )
            transform_video(
                input_video=input_path,
                output_video=transformed_path,
                meta=meta,
                zoom=job.options.zoom,
                flip=job.options.flip,
                on_progress=lambda pct, sp: self.db.update_step(
                    job_id,
                    "transform",
                    StepStatus.RUNNING,
                    pct,
                    f"Đang zoom {job.options.zoom:.2f}x ({pct}%{f' · {sp}' if sp else ''})...",
                    54 + int(pct * 0.08),
                ),
                cancel_check=lambda: self._check_cancel(job_id),
            )
            job = self.db.get_job(job_id)
            assert job is not None
            job.artifacts.transformed_video = str(transformed_path)
            self.db.save_job(job)
            self.db.update_step(job_id, "transform", StepStatus.DONE, 100, "Đã zoom & lật video (chữ chưa bị ngược).", 62)
        else:
            transformed_path = Path(job.artifacts.transformed_video)

        self._check_cancel(job_id)

        # Step 5: Overlay (drawtext with textfile, 4s intro title, telop, outro)
        job = self.db.get_job(job_id)
        assert job is not None
        overlay_path = job_dir / "step5_overlay.mp4"
        self.db.update_step(job_id, "overlay", StepStatus.RUNNING, 5, "Đang chèn tiêu đề mở đầu 4s, telop & màn kết...", 64)
        apply_overlay(
            input_video=transformed_path,
            output_video=overlay_path,
            segments=job.artifacts.segments,
            preset=preset,
            meta=meta,
            work_dir=job_dir / "overlay_txt",
            intro_title=job.options.intro_title,
            include_outro=True,
            on_progress=lambda pct, sp: self.db.update_step(
                job_id,
                "overlay",
                StepStatus.RUNNING,
                pct,
                f"Đang chèn telop, intro & outro ({pct}%{f' · {sp}' if sp else ''})...",
                64 + int(pct * 0.08),
            ),
            cancel_check=lambda: self._check_cancel(job_id),
        )
        job.artifacts.overlay_video = str(overlay_path)
        self.db.save_job(job)
        self.db.update_step(job_id, "overlay", StepStatus.DONE, 100, "Đã chèn telop theo preset thị trường.", 72)

        self._check_cancel(job_id)

        # Step 6: Voice (optional, with BGM ducking)
        current_video = overlay_path
        has_audio_now = meta.has_audio
        if job.options.enable_voice:
            self.db.update_step(job_id, "voice", StepStatus.RUNNING, 25, "Đang tạo giọng lồng tiếng TTS & trộn âm ducking...", 75)
            voiced_path = job_dir / "step6_voiced.mp4"
            voiced_path, voice_wav, updated_segs = apply_voiceover(
                input_video=current_video,
                output_video=voiced_path,
                segments=job.artifacts.segments,
                preset=preset,
                meta=meta,
                work_dir=job_dir / "voice_work",
                voice_mode=job.options.voice_mode,
            )
            job = self.db.get_job(job_id)
            assert job is not None
            job.artifacts.voice_audio = str(voice_wav)
            job.artifacts.voiced_video = str(voiced_path)
            job.artifacts.segments = updated_segs
            self.db.save_job(job)
            current_video = voiced_path
            has_audio_now = True
            self.db.update_step(job_id, "voice", StepStatus.DONE, 100, "Đã lồng tiếng & hạ nhạc nền tự động (ducking).", 80)
        else:
            self.db.update_step(job_id, "voice", StepStatus.SKIPPED, 100, "Không bật lồng tiếng (giữ nguyên âm thanh gốc).", 80)

        self._check_cancel(job_id)

        # Step 7: Subtitles (SRT, VTT, optional ASS hard-sub burn-in)
        job = self.db.get_job(job_id)
        assert job is not None
        if job.options.enable_subtitles:
            self.db.update_step(job_id, "subtitles", StepStatus.RUNNING, 10, "Đang xuất SRT, VTT và phụ đề ASS...", 82)
            srt_path = generate_srt(job.artifacts.segments, job_dir / f"subtitles_{job.market}.srt")
            vtt_path = generate_vtt(job.artifacts.segments, job_dir / f"subtitles_{job.market}.vtt")
            ass_path = generate_ass(
                job.artifacts.segments,
                preset=preset,
                meta=meta,
                output_path=job_dir / f"subtitles_{job.market}.ass",
                mode=job.options.subtitle_mode,
            )
            job.artifacts.srt_path = str(srt_path)
            job.artifacts.vtt_path = str(vtt_path)
            job.artifacts.ass_path = str(ass_path)

            if job.options.burn_subtitles:
                subbed_path = job_dir / "step7_subbed.mp4"
                burn_ass_subtitles(
                    input_video=current_video,
                    ass_path=ass_path,
                    output_video=subbed_path,
                    has_audio=has_audio_now,
                    total_duration=meta.duration,
                    on_progress=lambda pct, sp: self.db.update_step(
                        job_id,
                        "subtitles",
                        StepStatus.RUNNING,
                        pct,
                        f"Đang in cứng phụ đề ASS ({pct}%{f' · {sp}' if sp else ''})...",
                        82 + int(pct * 0.06),
                    ),
                    cancel_check=lambda: self._check_cancel(job_id),
                )
                current_video = subbed_path
            self.db.save_job(job)
            self.db.update_step(job_id, "subtitles", StepStatus.DONE, 100, "Đã xuất SRT/VTT và in cứng phụ đề dưới giữa.", 88)
        else:
            self.db.update_step(job_id, "subtitles", StepStatus.SKIPPED, 100, "Đã tắt phụ đề.", 88)

        self._check_cancel(job_id)

        # Step 8: Thumbnail (1280x720) & optional Avatar (800x800)
        job = self.db.get_job(job_id)
        assert job is not None
        if job.options.enable_thumbnail or job.options.enable_avatar:
            self.db.update_step(job_id, "thumbnail", StepStatus.RUNNING, 30, "Đang chọn khung hình đẹp & ghép ảnh bìa 1280x720...", 90)
            headline = (
                job.options.intro_title
                or (job.artifacts.metadata.titles[0] if job.artifacts.metadata and job.artifacts.metadata.titles else "")
                or (job.artifacts.segments[0].telop_text if job.artifacts.segments else "GAME UPDATE")
            )
            best_frames = None
            if job.options.enable_thumbnail:
                thumb_path, best_frames = generate_thumbnail(
                    video_path=transformed_path,
                    output_path=job_dir / f"thumbnail_{job.market}_1280x720.png",
                    preset=preset,
                    headline=headline[:30],
                    frame_count=2,
                )
                job.artifacts.thumbnail_path = str(thumb_path)
            if job.options.enable_avatar:
                avatar_path = generate_channel_avatar(
                    video_path=transformed_path,
                    output_path=job_dir / f"avatar_{job.market}_800x800.png",
                    preset=preset,
                    label=job.market.upper(),
                    best_frames=best_frames,
                )
                job.artifacts.avatar_path = str(avatar_path)
            self.db.save_job(job)
            self.db.update_step(job_id, "thumbnail", StepStatus.DONE, 100, "Đã tạo ảnh bìa 1280x720 (và avatar nếu chọn).", 93)
        else:
            self.db.update_step(job_id, "thumbnail", StepStatus.SKIPPED, 100, "Không tạo ảnh bìa.", 93)

        self._check_cancel(job_id)

        # Step 10: Export (H.264 CRF 20-21, light, optional 9:16 Shorts highlights or full vertical)
        self.db.update_step(job_id, "export", StepStatus.RUNNING, 10, "Đang xuất MP4 H.264 (CRF 20), bản nén nhẹ & 9:16...", 94)
        basename = f"{Path(job.filename).stem}_{job.market}"
        use_shorts_highlights = bool(job.options.export_vertical and job.options.shorts_highlights_only)
        exports = export_videos(
            input_video=current_video,
            output_dir=job_dir / "exports",
            basename=basename,
            has_audio=has_audio_now,
            crf=20,
            export_light=job.options.export_light,
            export_vertical=bool(job.options.export_vertical and not use_shorts_highlights),
            copy_main_video=True,
            total_duration=meta.duration,
            on_progress=lambda pct, lbl: self.db.update_step(
                job_id,
                "export",
                StepStatus.RUNNING,
                min(75, pct) if use_shorts_highlights else pct,
                f"Đang xuất {lbl} ({pct}%)...",
                94 + int(pct * 0.04),
            ),
            cancel_check=lambda: self._check_cancel(job_id),
        )

        shorts_path: Path | None = exports["vertical"]
        shorts_clips = []
        if use_shorts_highlights:
            self.db.update_step(
                job_id,
                "export",
                StepStatus.RUNNING,
                78,
                f"Đang chọn các cảnh hay nhất & ghép Shorts 9:16 (~{job.options.shorts_target_duration}s)...",
                97,
            )
            shorts_out = job_dir / "exports" / f"{basename}_shorts_9x16.mp4"
            shorts_path, shorts_clips = create_shorts_highlights(
                input_video=current_video,
                output_video=shorts_out,
                meta=meta,
                segments=job.artifacts.segments,
                target_duration=float(job.options.shorts_target_duration),
                has_audio=has_audio_now,
                crf=21,
                on_progress=lambda pct, sp: self.db.update_step(
                    job_id,
                    "export",
                    StepStatus.RUNNING,
                    78 + int(pct * 0.21),
                    f"Đang ghép Shorts 9:16 cảnh hay nhất ({pct}%{f' · {sp}' if sp else ''})...",
                    97 + int(pct * 0.02),
                ),
                cancel_check=lambda: self._check_cancel(job_id),
            )

        job = self.db.get_job(job_id)
        assert job is not None
        job.artifacts.final_video = str(exports["final"]) if exports["final"] else None
        job.artifacts.light_video = str(exports["light"]) if exports["light"] else None
        job.artifacts.vertical_video = str(shorts_path) if shorts_path else None
        job.artifacts.shorts_clips = shorts_clips
        job.status = JobStatus.COMPLETED
        job.progress = 100
        self.db.save_job(job)
        done_msg = (
            f"Hoàn tất xuất video! Đã ghép Shorts 9:16 từ {len(shorts_clips)} cảnh hay nhất."
            if shorts_clips
            else "Hoàn tất xuất video! Sẵn sàng tải xuống."
        )
        self.db.update_step(job_id, "export", StepStatus.DONE, 100, done_msg, 100)
        return self.db.get_job(job_id)  # type: ignore


_queue_instance: JobQueueManager | None = None


def get_queue_manager() -> JobQueueManager:
    global _queue_instance
    if _queue_instance is None:
        _queue_instance = JobQueueManager()
    return _queue_instance
