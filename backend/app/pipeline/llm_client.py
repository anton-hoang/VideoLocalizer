"""Configurable LLM client (OpenAI-compatible API via env vars + deterministic mock for testing)."""

from __future__ import annotations

import json
import logging
import re
from abc import ABC, abstractmethod
from typing import Any

from app.config import get_settings

logger = logging.getLogger(__name__)


class LLMClient(ABC):
    @abstractmethod
    def complete_json(self, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        """Return a parsed JSON object from the LLM."""

    @abstractmethod
    def complete_text(self, system_prompt: str, user_prompt: str) -> str:
        """Return a plain text completion from the LLM."""


class OpenAICompatibleLLMClient(LLMClient):
    """Calls any OpenAI-compatible chat completions endpoint configured via environment variables."""

    def __init__(self, api_key: str, base_url: str, model: str) -> None:
        if not api_key:
            raise ValueError("LLM_API_KEY environment variable is required for OpenAI provider.")
        self.api_key = api_key
        self.base_url = base_url
        self.model = model

    def _get_client(self):
        from openai import OpenAI

        return OpenAI(api_key=self.api_key, base_url=self.base_url)

    def complete_text(self, system_prompt: str, user_prompt: str) -> str:
        client = self._get_client()
        resp = client.chat.completions.create(
            model=self.model,
            temperature=0.4,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        )
        return (resp.choices[0].message.content or "").strip()

    def complete_json(self, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        raw = self.complete_text(
            system_prompt + "\nReturn ONLY valid JSON without markdown fences.",
            user_prompt,
        )
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip(), flags=re.IGNORECASE)
        return json.loads(cleaned)


class MockLLMClient(LLMClient):
    """Deterministic offline LLM for local tests and demo runs without API keys."""

    _PHRASE_DICT: dict[str, dict[str, str]] = {
        "ja": {
            "new": "新",
            "update": "アップデート",
            "skin": "スキン",
            "boss": "ボス",
            "raid": "レイド",
            "event": "イベント",
            "weapon": "武器",
            "character": "キャラ",
            "map": "新マップ",
            "reward": "報酬",
        },
        "ko": {
            "new": "신규",
            "update": "업데이트",
            "skin": "스킨",
            "boss": "보스",
            "raid": "레이드",
            "event": "이벤트",
            "weapon": "무기",
            "character": "캐릭터",
            "map": "신규 맵",
            "reward": "보상",
        },
        "vi": {
            "new": "Mới",
            "update": "Cập nhật",
            "skin": "Trang phục",
            "boss": "Boss",
            "raid": "Đột kích",
            "event": "Sự kiện",
            "weapon": "Vũ khí",
            "character": "Nhân vật",
            "map": "Bản đồ mới",
            "reward": "Phần thưởng",
        },
        "en": {},
    }

    def _translate_offline(self, text: str, lang: str, glossary_map: dict[str, str]) -> str:
        out = text
        # Apply glossary rules first (longest term first)
        placeholders: dict[str, str] = {}
        for idx, (src, dst) in enumerate(sorted(glossary_map.items(), key=lambda kv: -len(kv[0]))):
            pattern = re.compile(re.escape(src), re.IGNORECASE)
            if pattern.search(out):
                token = f"__GLOSS_{idx}__"
                placeholders[token] = dst
                out = pattern.sub(token, out)

        word_map = self._PHRASE_DICT.get(lang, {})
        for src_w, dst_w in word_map.items():
            out = re.sub(rf"\b{re.escape(src_w)}\b", dst_w, out, flags=re.IGNORECASE)

        for token, dst in placeholders.items():
            out = out.replace(token, dst)

        out = re.sub(r"\s{2,}", " ", out).strip()
        if lang == "ja" and out == text and not placeholders:
            out = f"【注目】{out}"
        elif lang == "ko" and out == text and not placeholders:
            out = f"[최신] {out}"
        elif lang == "vi" and out == text and not placeholders:
            out = f"Nổi bật: {out}"
        return out

    def complete_json(self, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        try:
            req = json.loads(user_prompt)
        except json.JSONDecodeError:
            return {"result": self.complete_text(system_prompt, user_prompt)}

        task = req.get("task", "")
        lang = req.get("language", "en")

        if task == "translate_segments":
            glossary_map: dict[str, str] = req.get("glossary_map", {})
            items = []
            for seg in req.get("segments", []):
                tr = self._translate_offline(seg.get("text", ""), lang, glossary_map)
                items.append(
                    {
                        "id": seg["id"],
                        "translated_text": tr,
                        "telop_text": tr[:42],
                        "subtitle_text": tr,
                    }
                )
            return {"segments": items}

        if task == "generate_metadata":
            features: list[str] = req.get("features", [])
            hooks: list[str] = req.get("hooks", ["UPDATE"])
            main_topic = features[0] if features else req.get("filename", "Game Update")
            h0 = hooks[0] if len(hooks) > 0 else "UPDATE"
            h1 = hooks[1] if len(hooks) > 1 else h0
            h2 = hooks[2] if len(hooks) > 2 else h0

            if lang == "ja":
                titles = [
                    f"{h0}{main_topic}を徹底解説！最新アプデまとめ",
                    f"{h1}今すぐチェック！{main_topic}＆新要素紹介",
                    f"{h2}{main_topic}がヤバすぎる！全変更点レビュー",
                ]
                intro = "今回の最新ゲームアップデート内容をわかりやすくまとめました！"
                tags = ["#ゲーム実況", "#神アプデ", "#最新情報", "#ゲーム解説", "#アップデート"]
            elif lang == "ko":
                titles = [
                    f"{h0} {main_topic} 완벽 정리! 신규 콘텐츠 총집합",
                    f"{h1} 꼭 봐야 할 {main_topic} 핵심 요약",
                    f"{h2} {main_topic} 실전 리뷰 & 변경점 모음",
                ]
                intro = "이번 게임 대규모 업데이트의 핵심 변경점을 한눈에 정리했습니다!"
                tags = ["#게임업데이트", "#신규콘텐츠", "#게임리뷰", "#꿀팁", "#업데이트정리"]
            elif lang == "vi":
                titles = [
                    f"{h0} {main_topic} - Tổng hợp toàn bộ tính năng mới!",
                    f"{h1} Khám phá chi tiết {main_topic} cực cuốn",
                    f"{h2} Review nhanh {main_topic} & những điểm đáng chú ý",
                ]
                intro = "Tổng hợp nhanh và chi tiết các điểm mới nổi bật trong bản cập nhật game lần này!"
                tags = ["#GameUpdate", "#CapNhatGame", "#ReviewGame", "#GamingVN", "#TinhNangMoi"]
            else:
                titles = [
                    f"{h0} {main_topic} - Full Patch Breakdown!",
                    f"{h1} Everything New in {main_topic} Explained",
                    f"{h2} {main_topic} Showcase & Key Changes",
                ]
                intro = "Full breakdown of the newest gameplay features and highlights in this update!"
                tags = ["#Gaming", "#GameUpdate", "#PatchNotes", "#Gameplay", "#NewUpdate"]

            return {
                "titles": titles,
                "intro": intro,
                "hashtags": tags,
            }

        if task == "write_narration":
            lines = []
            for seg in req.get("segments", []):
                txt = seg.get("translated_text") or seg.get("text", "")
                if lang == "ja":
                    nar = f"次は{txt}をチェックしていきましょう！"
                elif lang == "ko":
                    nar = f"이번에는 {txt} 콘텐츠를 살펴보겠습니다!"
                elif lang == "vi":
                    nar = f"Tiếp theo hãy cùng xem qua {txt} cực hấp dẫn nhé!"
                else:
                    nar = f"Next up, let's check out {txt} in action!"
                lines.append({"id": seg["id"], "narration": nar})
            return {"narrations": lines}

        return {"result": ""}

    def complete_text(self, system_prompt: str, user_prompt: str) -> str:
        # Used for shortening text to fit voice duration
        match = re.search(r"MAX_CHARS=(\d+).*?TEXT:\s*(.+)", user_prompt, re.DOTALL)
        if match:
            limit = max(8, int(match.group(1)))
            text = match.group(2).strip()
            if len(text) <= limit:
                return text
            # Trim cleanly at word boundary if possible
            trimmed = text[:limit].rsplit(" ", 1)[0].strip()
            return trimmed if len(trimmed) >= limit // 2 else text[:limit].strip()
        return user_prompt.strip()[:80]


def get_llm_client() -> LLMClient:
    settings = get_settings()
    if settings.llm_provider == "openai" and settings.llm_api_key:
        logger.info("Using OpenAI-compatible LLM client (model=%s)", settings.llm_model)
        return OpenAICompatibleLLMClient(
            api_key=settings.llm_api_key,
            base_url=settings.llm_base_url,
            model=settings.llm_model,
        )
    if settings.llm_provider == "openai" and not settings.llm_api_key:
        logger.warning("LLM_PROVIDER=openai but LLM_API_KEY is empty; falling back to MockLLMClient.")
    return MockLLMClient()
