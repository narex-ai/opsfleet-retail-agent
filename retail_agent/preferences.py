"""User-level learning: remember simple report-format preferences."""

from __future__ import annotations

import json
from pathlib import Path


class PreferenceStore:
    def __init__(self, path: Path):
        self.path = path

    def get(self, user_id: str) -> dict[str, str]:
        data = self._load()
        return data.get(user_id, {"format": "bullets"})

    def learn_from_text(self, user_id: str, text: str) -> dict[str, str]:
        preference = self.get(user_id)
        normalized = text.lower()
        if "table" in normalized or "tabular" in normalized:
            preference["format"] = "table"
        elif "bullet" in normalized or "bullets" in normalized:
            preference["format"] = "bullets"
        data = self._load()
        data[user_id] = preference
        self._save(data)
        return preference

    def _load(self) -> dict[str, dict[str, str]]:
        if not self.path.exists():
            return {}
        with self.path.open("r", encoding="utf-8") as handle:
            return json.load(handle)

    def _save(self, data: dict[str, dict[str, str]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2, sort_keys=True)
