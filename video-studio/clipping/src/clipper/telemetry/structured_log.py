"""JSONL structured logging with redaction."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from clipper.config import redact
from clipper.paths import atomic_write_text, iso_utc, utcnow


class StructuredLog:
    def __init__(self, path: Path, secrets: dict[str, str] | None = None, run_id: str | None = None):
        self.path = path
        self.secrets = secrets or {}
        self.run_id = run_id
        path.parent.mkdir(parents=True, exist_ok=True)

    def write(self, level: str, event: str, **fields: Any) -> dict[str, Any]:
        record = {
            "ts": iso_utc(utcnow()),
            "level": level,
            "event": event,
            "run_id": self.run_id,
            "fields": redact(fields, self.secrets),
        }
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, sort_keys=True) + "\n")
        return record

    def info(self, event: str, **fields: Any) -> dict[str, Any]:
        return self.write("info", event, **fields)

    def warn(self, event: str, **fields: Any) -> dict[str, Any]:
        return self.write("warning", event, **fields)

    def error(self, event: str, **fields: Any) -> dict[str, Any]:
        return self.write("error", event, **fields)


def write_text(path: Path, text: str) -> None:
    atomic_write_text(path, text)
