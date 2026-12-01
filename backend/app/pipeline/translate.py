"""Step 3: Glossary-aware segment translation using LLM."""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from app.models import GlossaryFile, Segment
from app.pipeline.llm_client import LLMClient, get_llm_client

logger = logging.getLogger(__name__)


def build_glossary_map(glossary: GlossaryFile | None, target_lang: str) -> dict[str, str]:
    """Map source term -> required output string based on keep_original and language translations."""
    if not glossary:
        return {}
    mapping: dict[str, str] = {}
    for term in glossary.terms:
        if term.keep_original:
            mapping[term.source] = term.source
        elif target_lang in term.translations and term.translations[target_lang].strip():
            mapping[term.source] = term.translations[target_lang].strip()
    return mapping


def enforce_glossary_terms(
    source_text: str,
    translated_text: str,
    glossary: GlossaryFile | None,
    target_lang: str,
) -> str:
    """Post-verify that proper nouns marked keep_original remain intact in the translation."""
    if not glossary:
        return translated_text
    out = translated_text
    for term in glossary.terms:
        if not term.source:
            continue
        if re.search(re.escape(term.source), source_text, re.IGNORECASE):
            if term.keep_original and term.source.lower() not in out.lower():
                # Ensure proper noun is preserved if LLM inadvertently altered it
                out = f"{term.source} - {out}" if out else term.source
    return out


def translate_segments(
    segments: list[Segment],
    preset: dict[str, Any],
    glossary: GlossaryFile | None = None,
    llm_client: LLMClient | None = None,
) -> list[Segment]:
    """Translate all caption segments into the target market language honoring the game glossary."""
    if not segments:
        return []

    client = llm_client or get_llm_client()
    target_lang = str(preset.get("language", "en"))
    target_lang_name = str(preset.get("language_name", target_lang))
    tone = str(preset.get("title_style", {}).get("tone", "gaming"))
    glossary_map = build_glossary_map(glossary, target_lang)

    system_prompt = (
        f"You are an expert video game localizer translating game showcase captions into {target_lang_name} "
        f"(code: {target_lang}) with tone '{tone}'.\n"
        f"You MUST strictly obey the glossary mappings below (preserve proper nouns exactly when mapped to themselves):\n"
        f"{json.dumps(glossary_map, ensure_ascii=False)}\n"
        f"Return JSON with key 'segments': list of objects with fields "
        f"{{'id', 'translated_text', 'telop_text', 'subtitle_text'}}. "
        f"'telop_text' must be concise for a top-left gaming badge."
    )
    by_id: dict[int, dict[str, Any]] = {}
    batch_size = 20
    for i in range(0, len(segments), batch_size):
        chunk = segments[i : i + batch_size]
        user_payload = {
            "task": "translate_segments",
            "language": target_lang,
            "glossary_map": glossary_map,
            "segments": [{"id": s.id, "text": s.text} for s in chunk],
        }
        response = client.complete_json(system_prompt, json.dumps(user_payload, ensure_ascii=False))
        for item in response.get("segments", []):
            if "id" in item:
                by_id[int(item["id"])] = item

    localized: list[Segment] = []
    for seg in segments:
        item = by_id.get(seg.id, {})
        tr = str(item.get("translated_text") or seg.text).strip()
        tr = enforce_glossary_terms(seg.text, tr, glossary, target_lang)
        telop = str(item.get("telop_text") or tr).strip()
        telop = enforce_glossary_terms(seg.text, telop, glossary, target_lang)
        sub = str(item.get("subtitle_text") or tr).strip()
        localized.append(
            seg.model_copy(
                update={
                    "translated_text": tr,
                    "telop_text": telop,
                    "subtitle_text": sub,
                }
            )
        )

    logger.info("Translated %d segments into %s (%s).", len(localized), target_lang, preset.get("code"))
    return localized
