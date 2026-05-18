"""JSONL tracing and metrics for the prototype."""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any


class EventLogger:
    def __init__(self, path: Path):
        self.path = path

    def emit(self, trace_id: str, event: str, **fields: Any) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "trace_id": trace_id,
            "event": event,
            **fields,
        }
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, default=str, sort_keys=True) + "\n")


def hash_value(value: str | None) -> str | None:
    if value is None:
        return None
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:16]
