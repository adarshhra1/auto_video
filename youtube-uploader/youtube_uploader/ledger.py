"""SQLite upload ledger keyed by video SHA-256 (duplicate prevention)."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

STATES = (
    "NEW",
    "SESSION_CREATED",
    "UPLOADING",
    "UPLOADED",
    "PROCESSING",
    "READY",
    "FAILED",
)
# States where a video ID exists or an upload may already exist server-side.
BLOCKING_STATES = ("SESSION_CREATED", "UPLOADING", "UPLOADED", "PROCESSING", "READY")

_COLUMNS = (
    "sha256", "file_path", "file_size", "title", "description", "tags_json",
    "category_id", "privacy", "made_for_kids", "contains_synthetic_media",
    "notify_subscribers", "metadata_hash", "state", "session_uri",
    "bytes_uploaded", "video_id", "watch_url", "channel_id",
    "channel_title", "processing_status", "error", "created_at",
    "updated_at",
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def metadata_hash(metadata: dict[str, Any]) -> str:
    payload = json.dumps(metadata, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class Ledger:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.path))
        self._conn.row_factory = sqlite3.Row
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS uploads (
                sha256 TEXT PRIMARY KEY,
                file_path TEXT NOT NULL,
                file_size INTEGER NOT NULL,
                title TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                tags_json TEXT NOT NULL DEFAULT '[]',
                category_id TEXT NOT NULL DEFAULT '24',
                privacy TEXT NOT NULL,
                made_for_kids INTEGER NOT NULL DEFAULT 0,
                contains_synthetic_media INTEGER NOT NULL DEFAULT 0,
                notify_subscribers INTEGER NOT NULL DEFAULT 0,
                metadata_hash TEXT NOT NULL,
                state TEXT NOT NULL DEFAULT 'NEW',
                session_uri TEXT,
                bytes_uploaded INTEGER NOT NULL DEFAULT 0,
                video_id TEXT,
                watch_url TEXT,
                channel_id TEXT,
                channel_title TEXT,
                processing_status TEXT,
                error TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> "Ledger":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    @staticmethod
    def _row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        data = dict(row)
        data["tags"] = json.loads(data.pop("tags_json") or "[]")
        for flag in ("made_for_kids", "contains_synthetic_media",
                     "notify_subscribers"):
            data[flag] = bool(data[flag])
        # Session URIs are capability URLs; never surface them in output.
        data["has_session_uri"] = bool(data.pop("session_uri", None))
        return data

    def get(self, sha256: str) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM uploads WHERE sha256 = ?", (sha256,)
        ).fetchone()
        return self._row_to_dict(row)

    def get_session_uri(self, sha256: str) -> str | None:
        row = self._conn.execute(
            "SELECT session_uri FROM uploads WHERE sha256 = ?", (sha256,)
        ).fetchone()
        return row[0] if row else None

    def list(self, limit: int = 50) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT * FROM uploads ORDER BY updated_at DESC LIMIT ?",
            (int(limit),),
        ).fetchall()
        return [self._row_to_dict(r) for r in rows]  # type: ignore[misc]

    def create(
        self,
        *,
        sha256: str,
        file_path: str,
        file_size: int,
        title: str,
        description: str,
        tags: list[str],
        category_id: str,
        privacy: str,
        made_for_kids: bool,
        contains_synthetic_media: bool,
        notify_subscribers: bool,
    ) -> dict[str, Any]:
        meta = {
            "title": title, "description": description, "tags": tags,
            "category_id": category_id, "privacy": privacy,
            "made_for_kids": made_for_kids,
            "contains_synthetic_media": contains_synthetic_media,
            "notify_subscribers": notify_subscribers,
        }
        now = _now()
        self._conn.execute(
            """
            INSERT INTO uploads (
                sha256, file_path, file_size, title, description, tags_json,
                category_id, privacy, made_for_kids,
                contains_synthetic_media, notify_subscribers, metadata_hash,
                state, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'NEW', ?, ?)
            """,
            (
                sha256, file_path, file_size, title, description,
                json.dumps(tags, ensure_ascii=False), category_id, privacy,
                int(made_for_kids), int(contains_synthetic_media),
                int(notify_subscribers), metadata_hash(meta), now, now,
            ),
        )
        self._conn.commit()
        return self.get(sha256)  # type: ignore[return-value]

    def update(self, sha256: str, **fields: Any) -> dict[str, Any]:
        allowed = set(_COLUMNS) - {"sha256", "created_at"}
        unknown = set(fields) - allowed
        if unknown:
            raise ValueError(f"unknown ledger fields: {sorted(unknown)}")
        if "state" in fields and fields["state"] not in STATES:
            raise ValueError(f"invalid state {fields['state']!r}")
        fields["updated_at"] = _now()
        assignments = ", ".join(f"{key} = ?" for key in fields)
        self._conn.execute(
            f"UPDATE uploads SET {assignments} WHERE sha256 = ?",
            (*fields.values(), sha256),
        )
        self._conn.commit()
        return self.get(sha256)  # type: ignore[return-value]
