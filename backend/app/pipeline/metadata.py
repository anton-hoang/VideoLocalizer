"""Step 9: Market-tailored titles (3 options), description with feature list, source credit & AI disclosure, and hashtags."""

from __future__ import annotations

import json
import logging
from typing import Any

from app.models import GeneratedMetadata, Segment
from app.pipeline.llm_client import LLMClient, get_llm_client

logger = logging.getLogger(__name__)


def _fmt_timestamp(sec: float) -> str:
    total = max(0, int(sec))
    mins, secs = divmod(total, 60)
    return f"{mins:02d}:{secs:02d}"


def _source_credit_line(video_source: str, lang: str) -> str:
    src = video_source.strip()
    if not src:
        return ""
    templates = {
        "ja": f"動画ソース / クレジット: {src}",
        "ko": f"영상 출처: {src}",
        "vi": f"Nguồn video: {src}",
        "en": f"Video Source / Credit: {src}",
    }
    return templates.get(lang, templates["en"])


def _ai_voice_disclosure_line(lang: str) -> str:
    templates = {
        "ja": "※本動画の一部音声にはAI合成音声を使用しています（YouTube/TikTokのAIコンテンツ開示ポリシー準拠）。",
        "ko": "※ 본 영상의 내레이션에는 AI 합성 음성이 포함되어 있습니다 (YouTube/TikTok AI 콘텐츠 표시 정책 준수).",
        "vi": "Lưu ý: Video có sử dụng giọng đọc tổng hợp AI (vui lòng bật khai báo nội dung AI khi đăng lên YouTube/TikTok).",
        "en": "Disclosure: This video includes AI-generated synthetic narration (declare altered/synthetic content per YouTube/TikTok policy).",
    }
    return templates.get(lang, templates["en"])


def _features_heading(lang: str) -> str:
    headings = {
        "ja": "▼ 今回の新機能・見どころ（タイムスタンプ）",
        "ko": "▼ 주요 신규 기능 및 타임스탬프",
        "vi": "▼ Các tính năng mới trong video (Mốc thời gian):",
        "en": "▼ New Features & Highlights (Timestamps):",
    }
    return headings.get(lang, headings["en"])


def generate_metadata(
    segments: list[Segment],
    preset: dict[str, Any],
    filename: str = "gameplay.mp4",
    video_source: str = "",
    has_synthetic_voice: bool = False,
    llm_client: LLMClient | None = None,
) -> GeneratedMetadata:
    """Generate 3 localized titles, description (with features, source credit, AI note), and hashtags."""
    client = llm_client or get_llm_client()
    lang = str(preset.get("language", "en"))
    lang_name = str(preset.get("language_name", lang))
    title_style = preset.get("title_style", {})
    hooks = list(title_style.get("hooks", []))
    guidelines = str(title_style.get("guidelines", ""))

    features: list[str] = []
    feature_lines: list[str] = []
    for seg in segments:
        label = (seg.translated_text or seg.telop_text or seg.text).strip()
        if label:
            features.append(label)
            feature_lines.append(f"{_fmt_timestamp(seg.start)} - {label}")

    system_prompt = (
        f"You are a gaming YouTube/TikTok growth strategist for the {lang_name} ({lang}) market.\n"
        f"Style guidelines: {guidelines}\n"
        f"Return JSON with keys:\n"
        f"- 'titles': array of EXACTLY 3 distinct catchy titles in {lang_name}\n"
        f"- 'intro': 2-3 sentence engaging video description intro in {lang_name}\n"
        f"- 'hashtags': array of 5-8 relevant gaming hashtags in {lang_name} starting with '#'"
    )
    user_payload = {
        "task": "generate_metadata",
        "language": lang,
        "filename": filename,
        "hooks": hooks,
        "features": features,
    }

    resp = client.complete_json(system_prompt, json.dumps(user_payload, ensure_ascii=False))
    raw_titles = [str(t).strip() for t in resp.get("titles", []) if str(t).strip()]
    while len(raw_titles) < 3:
        fallback_topic = features[0] if features else filename
        raw_titles.append(f"{fallback_topic} ({lang.upper()} #{len(raw_titles) + 1})")
    titles = raw_titles[:3]

    intro = str(resp.get("intro") or "").strip()
    hashtags = [
        h if str(h).startswith("#") else f"#{h}"
        for h in resp.get("hashtags", [])
        if str(h).strip()
    ]

    desc_parts: list[str] = []
    if intro:
        desc_parts.append(intro)
    if feature_lines:
        desc_parts.append(_features_heading(lang) + "\n" + "\n".join(feature_lines))

    source_line = _source_credit_line(video_source, lang)
    if source_line:
        desc_parts.append(source_line)

    if has_synthetic_voice:
        desc_parts.append(_ai_voice_disclosure_line(lang))

    if hashtags:
        desc_parts.append(" ".join(hashtags))

    description = "\n\n".join(desc_parts)

    meta = GeneratedMetadata(
        titles=titles,
        description=description,
        hashtags=hashtags,
        features=features,
        source_credit_included=bool(source_line),
        ai_voice_disclosure_included=bool(has_synthetic_voice),
    )
    logger.info("Generated metadata for %s: %d titles, %d features", preset.get("code"), len(titles), len(features))
    return meta
