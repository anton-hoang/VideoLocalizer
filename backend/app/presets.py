"""Dynamic market preset loader and startup CJK/Latin font validation."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from app.config import get_settings

logger = logging.getLogger(__name__)


class PresetStore:
    def __init__(self, presets_dir: Path | None = None) -> None:
        self.presets_dir = presets_dir or get_settings().presets_dir
        self._cache: dict[str, dict[str, Any]] = {}

    def reload(self) -> dict[str, dict[str, Any]]:
        self._cache.clear()
        if not self.presets_dir.exists():
            logger.warning("Presets directory does not exist: %s", self.presets_dir)
            return self._cache

        for json_file in sorted(self.presets_dir.glob("*.json")):
            try:
                data = json.loads(json_file.read_text(encoding="utf-8"))
                code = str(data.get("code") or json_file.stem).lower()
                data["code"] = code
                resolved_font = self.resolve_font_path(data)
                data["_resolved_font_path"] = str(resolved_font) if resolved_font else None
                data["_font_ok"] = resolved_font is not None
                if resolved_font is None:
                    logger.warning(
                        "Preset '%s': No font found from candidates %s. "
                        "Install Noto Sans CJK or update primary_paths.",
                        code,
                        data.get("font", {}).get("primary_paths", []),
                    )
                else:
                    logger.info("Preset '%s' loaded (font: %s)", code, resolved_font)
                self._cache[code] = data
            except Exception as exc:
                logger.error("Failed to load preset %s: %s", json_file, exc)
        return self._cache

    @staticmethod
    def resolve_font_path(preset: dict[str, Any]) -> Path | None:
        font_cfg = preset.get("font", {})
        candidates = list(font_cfg.get("primary_paths", []))
        # Global safe fallbacks
        candidates.extend(
            [
                "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
                "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
                "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                "C:/Windows/Fonts/arialbd.ttf",
                "C:/Windows/Fonts/segoeui.ttf",
            ]
        )
        for cand in candidates:
            p = Path(cand)
            if p.exists() and p.is_file():
                return p
        return None

    def list_presets(self) -> list[dict[str, Any]]:
        if not self._cache:
            self.reload()
        return list(self._cache.values())

    def get(self, code: str) -> dict[str, Any]:
        if not self._cache:
            self.reload()
        key = code.lower().strip()
        if key not in self._cache:
            # Hot-reload in case a user dropped a new JSON file into presets/
            self.reload()
        if key not in self._cache:
            raise KeyError(f"Unknown market preset: '{code}'. Available: {list(self._cache.keys())}")
        return self._cache[key]

    def validate_startup_fonts(self, force_reload: bool = False) -> dict[str, dict[str, Any]]:
        """Validate fonts for all presets on startup and report missing CJK fonts."""
        if force_reload or not self._cache:
            self.reload()
        report: dict[str, dict[str, Any]] = {}
        for code, data in self._cache.items():
            resolved = data.get("_resolved_font_path")
            cjk_req = bool(data.get("font", {}).get("cjk_required", False))
            noto_match = bool(resolved and "noto" in resolved.lower())
            report[code] = {
                "font_path": resolved,
                "font_ok": bool(resolved),
                "cjk_required": cjk_req,
                "is_noto_cjk": noto_match,
            }
            if cjk_req and not noto_match:
                logger.warning(
                    "[FontCheck] Market '%s' recommends Noto Sans CJK; currently using fallback: %s",
                    code,
                    resolved or "NONE",
                )
        return report


_default_store: PresetStore | None = None


def get_preset_store() -> PresetStore:
    global _default_store
    if _default_store is None:
        _default_store = PresetStore()
    return _default_store
