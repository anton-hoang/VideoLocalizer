"""Game glossary loader and persistence (user-editable JSON files in glossaries/)."""

from __future__ import annotations

import json
import re
from pathlib import Path

from app.config import get_settings
from app.models import GlossaryFile


def _safe_name(name: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]", "_", name.strip())
    return cleaned or "default_game"


def list_glossaries(glossaries_dir: Path | None = None) -> list[str]:
    base = glossaries_dir or get_settings().glossaries_dir
    if not base.exists():
        return []
    return sorted(p.stem for p in base.glob("*.json"))


def load_glossary(name: str, glossaries_dir: Path | None = None) -> GlossaryFile:
    base = glossaries_dir or get_settings().glossaries_dir
    path = base / f"{_safe_name(name)}.json"
    if not path.exists():
        return GlossaryFile(game=name, description="", terms=[])
    data = json.loads(path.read_text(encoding="utf-8"))
    return GlossaryFile.model_validate(data)


def save_glossary(name: str, glossary: GlossaryFile, glossaries_dir: Path | None = None) -> Path:
    base = glossaries_dir or get_settings().glossaries_dir
    base.mkdir(parents=True, exist_ok=True)
    path = base / f"{_safe_name(name)}.json"
    path.write_text(
        json.dumps(glossary.model_dump(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return path
