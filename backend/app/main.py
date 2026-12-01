"""FastAPI entrypoint for VideoLocalizer."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import router as api_router
from app.config import get_settings
from app.db import get_db
from app.presets import get_preset_store
from app.queue_worker import get_queue_manager

settings = get_settings()
logging.basicConfig(
    level=getattr(logging, settings.log_level.upper(), logging.INFO),
    format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
)
logger = logging.getLogger("videolocalizer")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Initialize SQLite database & validate preset fonts (including Noto Sans CJK checks)
    get_db()
    font_report = get_preset_store().validate_startup_fonts()
    logger.info("Startup font report: %s", font_report)
    qm = get_queue_manager()
    await qm.start()
    try:
        yield
    finally:
        await qm.stop()


app = FastAPI(
    title="VideoLocalizer API",
    description="Công cụ tự động bản địa hoá video game cho các thị trường Nhật, Mỹ, Hàn, Việt.",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router)
