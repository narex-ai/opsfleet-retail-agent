"""Saved report library with destructive-operation confirmation."""

from __future__ import annotations

import json
import re
import secrets
import time
import uuid
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class DeleteRequest:
    token: str
    term: str
    target_ids: tuple[str, ...]
    user_id: str
    created_at: float


class SavedReportLibrary:
    def __init__(self, path: Path):
        self.path = path
        self.pending: dict[str, DeleteRequest] = {}

    def save_report(self, user_id: str, question: str, sql: str | None, report: str) -> str:
        records = self._load()
        report_id = str(uuid.uuid4())[:8]
        records.append(
            {
                "id": report_id,
                "user_id": user_id,
                "question": question,
                "sql": sql,
                "report": report,
                "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            }
        )
        self._save(records)
        return report_id

    def request_delete(self, user_id: str, question: str) -> tuple[str, int, str]:
        term = parse_delete_term(question)
        if not term:
            return "", 0, "Please specify the exact report term to delete, for example: delete my reports mentioning Client X."
        targets = self.find_mentions(user_id=user_id, term=term)
        if not targets:
            return "", 0, f"No saved reports owned by you mention '{term}'."
        token = secrets.token_hex(3).upper()
        self.pending[token] = DeleteRequest(
            token=token,
            term=term,
            target_ids=tuple(record["id"] for record in targets),
            user_id=user_id,
            created_at=time.time(),
        )
        return token, len(targets), term

    def confirm_delete(self, user_id: str, token: str) -> tuple[int, str]:
        request = self.pending.get(token.upper())
        if not request:
            return 0, "No pending delete request matched that confirmation token."
        if request.user_id != user_id:
            return 0, "That confirmation token belongs to another user."
        records = self._load()
        target_ids = set(request.target_ids)
        kept = [record for record in records if record["id"] not in target_ids]
        deleted_count = len(records) - len(kept)
        self._save(kept)
        del self.pending[request.token]
        return deleted_count, f"Deleted {deleted_count} saved report(s) mentioning '{request.term}'."

    def cancel(self) -> str:
        self.pending.clear()
        return "Pending destructive action cancelled."

    def find_mentions(self, user_id: str, term: str) -> list[dict[str, str]]:
        normalized = term.lower()
        records = self._load()
        return [
            record
            for record in records
            if record.get("user_id") == user_id
            and normalized in " ".join(str(record.get(key, "")) for key in ("question", "sql", "report")).lower()
        ]

    def _load(self) -> list[dict[str, str]]:
        if not self.path.exists():
            return []
        with self.path.open("r", encoding="utf-8") as handle:
            return json.load(handle)

    def _save(self, records: list[dict[str, str]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("w", encoding="utf-8") as handle:
            json.dump(records, handle, indent=2, sort_keys=True)


def parse_delete_term(question: str) -> str:
    normalized = question.strip().rstrip(".!?")
    patterns = [
        r"\bmentioning\s+(.+)$",
        r"\bcontaining\s+(.+)$",
        r"\babout\s+(.+)$",
        r"\bfor\s+(.+)$",
    ]
    for pattern in patterns:
        match = re.search(pattern, normalized, flags=re.IGNORECASE)
        if match:
            return match.group(1).strip(" \"'")
    return ""
