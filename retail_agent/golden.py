"""Golden knowledge retrieval for historical Question -> SQL -> Report trios."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class GoldenExample:
    question: str
    sql: str
    report: str
    tags: tuple[str, ...] = ()


class GoldenKnowledgeBase:
    def __init__(self, path: Path):
        self.path = path
        self.examples = self._load()

    def search(self, question: str, limit: int = 3) -> list[GoldenExample]:
        query_tokens = _tokens(question)
        scored: list[tuple[float, GoldenExample]] = []
        for example in self.examples:
            example_tokens = _tokens(" ".join([example.question, " ".join(example.tags)]))
            if not example_tokens:
                continue
            overlap = len(query_tokens & example_tokens)
            score = overlap / max(len(query_tokens | example_tokens), 1)
            if score > 0:
                scored.append((score, example))
        scored.sort(key=lambda item: item[0], reverse=True)
        return [example for _, example in scored[:limit]]

    def _load(self) -> list[GoldenExample]:
        if not self.path.exists():
            return []
        with self.path.open("r", encoding="utf-8") as handle:
            raw = json.load(handle)
        return [
            GoldenExample(
                question=item["question"],
                sql=item["sql"],
                report=item.get("report", ""),
                tags=tuple(item.get("tags", [])),
            )
            for item in raw
        ]


def _tokens(text: str) -> set[str]:
    return {token for token in re.findall(r"[a-z0-9_]+", text.lower()) if len(token) > 2}
