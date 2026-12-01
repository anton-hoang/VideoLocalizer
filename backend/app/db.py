"""SQLite job state store with intermediate step persistence and cancellation tracking."""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

from app.config import get_settings
from app.models import JobArtifacts, JobOptions, JobRecord, JobStatus, StepRecord, StepStatus

PIPELINE_STEP_DEFS: list[tuple[str, str]] = [
    ("analyze", "1. Phân tích video (ffprobe)"),
    ("segment", "2. Dò đoạn & OCR caption"),
    ("translate", "3. Dịch thuật & bảng thuật ngữ"),
    ("metadata", "4. Tạo tiêu đề, mô tả & hashtag"),
    ("review", "5. Chờ rà soát nội dung"),
    ("transform", "6. Zoom & lật khung hình"),
    ("overlay", "7. Chèn telop, intro & outro"),
    ("voice", "8. Lồng tiếng & trộn âm (ducking)"),
    ("subtitles", "9. Xuất phụ đề SRT/VTT/ASS"),
    ("thumbnail", "10. Tạo ảnh bìa & ảnh đại diện"),
    ("export", "11. Xuất video H.264 / nén / 9:16"),
]


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def default_steps() -> list[StepRecord]:
    return [StepRecord(name=code, label=label) for code, label in PIPELINE_STEP_DEFS]


class JobDatabase:
    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or get_settings().database_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY,
                    batch_id TEXT,
                    filename TEXT NOT NULL,
                    market TEXT NOT NULL,
                    status TEXT NOT NULL,
                    progress INTEGER NOT NULL DEFAULT 0,
                    current_step TEXT NOT NULL DEFAULT 'queued',
                    options_json TEXT NOT NULL,
                    steps_json TEXT NOT NULL,
                    artifacts_json TEXT NOT NULL,
                    logs_json TEXT NOT NULL,
                    error TEXT,
                    cancelled INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def create_job(self, job: JobRecord) -> JobRecord:
        now = _utc_now()
        job.created_at = job.created_at or now
        job.updated_at = now
        if not job.steps:
            job.steps = default_steps()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO jobs (
                    id, batch_id, filename, market, status, progress, current_step,
                    options_json, steps_json, artifacts_json, logs_json, error,
                    cancelled, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
                """,
                (
                    job.id,
                    job.batch_id,
                    job.filename,
                    job.market,
                    job.status.value,
                    job.progress,
                    job.current_step,
                    job.options.model_dump_json(),
                    json.dumps([s.model_dump() for s in job.steps], ensure_ascii=False),
                    job.artifacts.model_dump_json(),
                    json.dumps(job.logs, ensure_ascii=False),
                    job.error,
                    job.created_at,
                    job.updated_at,
                ),
            )
            conn.commit()
        return job

    def _row_to_job(self, row: sqlite3.Row) -> JobRecord:
        return JobRecord(
            id=row["id"],
            batch_id=row["batch_id"],
            filename=row["filename"],
            market=row["market"],
            status=JobStatus(row["status"]),
            progress=int(row["progress"]),
            current_step=row["current_step"],
            options=JobOptions.model_validate_json(row["options_json"]),
            steps=[StepRecord.model_validate(x) for x in json.loads(row["steps_json"])],
            artifacts=JobArtifacts.model_validate_json(row["artifacts_json"]),
            logs=json.loads(row["logs_json"]),
            error=row["error"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def get_job(self, job_id: str) -> JobRecord | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            return self._row_to_job(row) if row else None

    def list_jobs(self, limit: int = 100) -> list[JobRecord]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
            return [self._row_to_job(r) for r in rows]

    def save_job(self, job: JobRecord) -> JobRecord:
        job.updated_at = _utc_now()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                UPDATE jobs SET
                    status = ?,
                    progress = ?,
                    current_step = ?,
                    options_json = ?,
                    steps_json = ?,
                    artifacts_json = ?,
                    logs_json = ?,
                    error = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    job.status.value,
                    job.progress,
                    job.current_step,
                    job.options.model_dump_json(),
                    json.dumps([s.model_dump() for s in job.steps], ensure_ascii=False),
                    job.artifacts.model_dump_json(),
                    json.dumps(job.logs, ensure_ascii=False),
                    job.error,
                    job.updated_at,
                    job.id,
                ),
            )
            conn.commit()
        return job

    def append_log(self, job_id: str, message: str) -> None:
        with self._lock:
            job = self.get_job(job_id)
            if not job:
                return
            ts = datetime.now().strftime("%H:%M:%S")
            job.logs.append(f"[{ts}] {message}")
            if len(job.logs) > 500:
                job.logs = job.logs[-500:]
            self.save_job(job)

    def update_step(
        self,
        job_id: str,
        step_name: str,
        status: StepStatus,
        progress: int | None = None,
        message: str = "",
        overall_progress: int | None = None,
    ) -> JobRecord | None:
        with self._lock:
            job = self.get_job(job_id)
            if not job:
                return None
            prev_status = None
            for st in job.steps:
                if st.name == step_name:
                    prev_status = st.status
                    st.status = status
                    if progress is not None:
                        st.progress = progress
                    if message:
                        st.message = message
                    break
            job.current_step = step_name
            if overall_progress is not None:
                job.progress = max(0, min(100, overall_progress))
            if message and (prev_status != status or status in (StepStatus.DONE, StepStatus.FAILED, StepStatus.SKIPPED)):
                ts = datetime.now().strftime("%H:%M:%S")
                job.logs.append(f"[{ts}] [{step_name}] {message}")
            return self.save_job(job)

    def mark_cancelled(self, job_id: str) -> JobRecord | None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE jobs SET cancelled = 1, status = ?, updated_at = ? WHERE id = ?",
                (JobStatus.CANCELLED.value, _utc_now(), job_id),
            )
            conn.commit()
        return self.get_job(job_id)

    def is_cancelled(self, job_id: str) -> bool:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT cancelled FROM jobs WHERE id = ?", (job_id,)).fetchone()
            return bool(row and row["cancelled"])


_db_instance: JobDatabase | None = None


def get_db() -> JobDatabase:
    global _db_instance
    if _db_instance is None:
        _db_instance = JobDatabase()
    return _db_instance
