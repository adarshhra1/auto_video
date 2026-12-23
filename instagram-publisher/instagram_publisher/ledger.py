"""SQLite upload ledger with explicit stages and duplicate prevention."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import redact_secrets

STATES = (
    "NEW",
    "CONTAINER_CREATED",
    "FILE_UPLOADED",
    "PROCESSING",
    "READY_TO_PUBLISH",
    "PUBLISHED",
    "FAILED",
)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS uploads (
    video_sha256 TEXT PRIMARY KEY,
    video_path TEXT NOT NULL,
    video_size_bytes INTEGER NOT NULL DEFAULT 0,
    caption TEXT NOT NULL DEFAULT '',
    cover_url TEXT,
    thumb_offset_ms INTEGER,
    share_to_feed INTEGER,
    state TEXT NOT NULL,
    container_id TEXT,
    upload_uri TEXT,
    media_id TEXT,
    permalink TEXT,
    thumbnail_url TEXT,
    attempt_count INTEGER NOT NULL DEFAULT 0,
    last_error TEXT,
    last_error_code INTEGER,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    published_at TEXT
);

CREATE TABLE IF NOT EXISTS attempts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    video_sha256 TEXT NOT NULL,
    attempt_no INTEGER NOT NULL,
    container_id TEXT,
    upload_uri TEXT,
    state TEXT NOT NULL,
    response_json TEXT,
    error TEXT,
    error_code INTEGER,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_attempts_video
    ON attempts(video_sha256, attempt_no);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Ledger:
    """Durable local upload ledger keyed by the video's SHA-256 hash."""

    def __init__(self, path: Path | str, *, read_only: bool = False):
        self.path = Path(path).expanduser()
        self.read_only = read_only
        self._empty_read_only = read_only and not self.path.is_file()
        if not self._empty_read_only:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self._connect() as conn:
                conn.executescript(_SCHEMA)

    def _require_writable(self) -> None:
        if self.read_only:
            raise RuntimeError("Ledger opened read-only")

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.path), timeout=15)
        conn.row_factory = sqlite3.Row
        return conn

    @staticmethod
    def _row(row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        data = dict(row)
        if data.get("share_to_feed") is not None:
            data["share_to_feed"] = bool(data["share_to_feed"])
        return data

    def get_upload(self, video_sha256: str) -> dict[str, Any] | None:
        if self._empty_read_only:
            return None
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM uploads WHERE video_sha256 = ?",
                (video_sha256,),
            ).fetchone()
        return self._row(row)

    def list_uploads(self) -> list[dict[str, Any]]:
        if self._empty_read_only:
            return []
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM uploads ORDER BY updated_at DESC"
            ).fetchall()
        return [self._row(row) for row in rows if row is not None]

    def get_attempts(self, video_sha256: str) -> list[dict[str, Any]]:
        if self._empty_read_only:
            return []
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM attempts WHERE video_sha256 = ? ORDER BY attempt_no ASC",
                (video_sha256,),
            ).fetchall()
        return [dict(row) for row in rows]

    def prepare_upload(
        self,
        video_sha256: str,
        *,
        video_path: str,
        video_size_bytes: int,
        caption: str,
        cover_url: str | None,
        thumb_offset_ms: int | None,
        share_to_feed: bool | None,
        reset_failed: bool = False,
    ) -> dict[str, Any]:
        self._require_writable()
        now = _now()
        share_value = None if share_to_feed is None else int(share_to_feed)
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT * FROM uploads WHERE video_sha256 = ?",
                (video_sha256,),
            ).fetchone()
            if existing is None:
                conn.execute(
                    """
                    INSERT INTO uploads (
                        video_sha256, video_path, video_size_bytes, caption,
                        cover_url, thumb_offset_ms, share_to_feed, state,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 'NEW', ?, ?)
                    """,
                    (
                        video_sha256,
                        video_path,
                        video_size_bytes,
                        caption,
                        cover_url,
                        thumb_offset_ms,
                        share_value,
                        now,
                        now,
                    ),
                )
            else:
                state = existing["state"]
                if state == "NEW" or (reset_failed and state == "FAILED"):
                    conn.execute(
                        """
                        UPDATE uploads
                        SET video_path = ?, video_size_bytes = ?, caption = ?,
                            cover_url = ?, thumb_offset_ms = ?, share_to_feed = ?,
                            state = 'NEW', container_id = NULL, upload_uri = NULL,
                            media_id = NULL, permalink = NULL, thumbnail_url = NULL,
                            last_error = NULL, last_error_code = NULL,
                            published_at = NULL, updated_at = ?
                        WHERE video_sha256 = ?
                        """,
                        (
                            video_path,
                            video_size_bytes,
                            caption,
                            cover_url,
                            thumb_offset_ms,
                            share_value,
                            now,
                            video_sha256,
                        ),
                    )
            row = conn.execute(
                "SELECT * FROM uploads WHERE video_sha256 = ?",
                (video_sha256,),
            ).fetchone()
        return self._row(row)  # type: ignore[return-value]

    def record_container(
        self,
        video_sha256: str,
        *,
        container_id: str,
        upload_uri: str,
        response: dict[str, Any] | None = None,
        secrets: tuple[str, ...] | list[str] = (),
    ) -> dict[str, Any]:
        self._require_writable()
        now = _now()
        response_json = None
        if response is not None:
            response_json = redact_secrets(
                json.dumps(response, ensure_ascii=False, sort_keys=True),
                secrets,
            )
        with self._connect() as conn:
            row = conn.execute(
                "SELECT attempt_count FROM uploads WHERE video_sha256 = ?",
                (video_sha256,),
            ).fetchone()
            if row is None:
                raise KeyError(f"No upload record for {video_sha256}")
            attempt_no = int(row["attempt_count"]) + 1
            conn.execute(
                """
                UPDATE uploads
                SET state = 'CONTAINER_CREATED', container_id = ?, upload_uri = ?,
                    media_id = NULL, permalink = NULL, thumbnail_url = NULL,
                    attempt_count = ?, last_error = NULL, last_error_code = NULL,
                    published_at = NULL, updated_at = ?
                WHERE video_sha256 = ?
                """,
                (container_id, upload_uri, attempt_no, now, video_sha256),
            )
            conn.execute(
                """
                INSERT INTO attempts (
                    video_sha256, attempt_no, container_id, upload_uri, state,
                    response_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, 'CONTAINER_CREATED', ?, ?, ?)
                """,
                (
                    video_sha256,
                    attempt_no,
                    container_id,
                    upload_uri,
                    response_json,
                    now,
                    now,
                ),
            )
            updated = conn.execute(
                "SELECT * FROM uploads WHERE video_sha256 = ?",
                (video_sha256,),
            ).fetchone()
        return self._row(updated)  # type: ignore[return-value]

    def update_state(self, video_sha256: str, state: str, **fields: Any) -> dict[str, Any]:
        self._require_writable()
        if state not in STATES:
            raise ValueError(f"Unknown upload state: {state}")
        allowed = {
            "container_id",
            "upload_uri",
            "media_id",
            "permalink",
            "thumbnail_url",
        }
        unknown = set(fields) - allowed
        if unknown:
            raise ValueError(f"Unsupported state fields: {sorted(unknown)}")
        now = _now()
        assignments = ["state = ?", "updated_at = ?"]
        values: list[Any] = [state, now]
        for key, value in fields.items():
            assignments.append(f"{key} = ?")
            values.append(value)
        values.append(video_sha256)
        with self._connect() as conn:
            conn.execute(
                f"UPDATE uploads SET {', '.join(assignments)} WHERE video_sha256 = ?",
                values,
            )
            attempt = conn.execute(
                """
                SELECT id FROM attempts
                WHERE video_sha256 = ?
                ORDER BY attempt_no DESC, id DESC
                LIMIT 1
                """,
                (video_sha256,),
            ).fetchone()
            if attempt is not None:
                conn.execute(
                    "UPDATE attempts SET state = ?, updated_at = ? WHERE id = ?",
                    (state, now, attempt["id"]),
                )
            row = conn.execute(
                "SELECT * FROM uploads WHERE video_sha256 = ?",
                (video_sha256,),
            ).fetchone()
        if row is None:
            raise KeyError(f"No upload record for {video_sha256}")
        return self._row(row)  # type: ignore[return-value]

    def record_attempt_response(
        self,
        video_sha256: str,
        response: dict[str, Any] | str,
        *,
        secrets: tuple[str, ...] | list[str] = (),
    ) -> None:
        self._require_writable()
        now = _now()
        text = (
            response
            if isinstance(response, str)
            else json.dumps(response, ensure_ascii=False, sort_keys=True)
        )
        text = redact_secrets(text, secrets)
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE attempts
                SET response_json = ?, updated_at = ?
                WHERE id = (
                    SELECT id FROM attempts
                    WHERE video_sha256 = ?
                    ORDER BY attempt_no DESC, id DESC
                    LIMIT 1
                )
                """,
                (text, now, video_sha256),
            )

    def record_error(
        self,
        video_sha256: str,
        message: str,
        *,
        code: int | None = None,
        terminal: bool = False,
        secrets: tuple[str, ...] | list[str] = (),
    ) -> dict[str, Any]:
        self._require_writable()
        now = _now()
        clean_message = redact_secrets(str(message), secrets)
        with self._connect() as conn:
            if terminal:
                conn.execute(
                    """
                    UPDATE uploads
                    SET state = 'FAILED', last_error = ?, last_error_code = ?,
                        updated_at = ?
                    WHERE video_sha256 = ?
                    """,
                    (clean_message, code, now, video_sha256),
                )
            else:
                conn.execute(
                    """
                    UPDATE uploads
                    SET last_error = ?, last_error_code = ?, updated_at = ?
                    WHERE video_sha256 = ?
                    """,
                    (clean_message, code, now, video_sha256),
                )
            conn.execute(
                """
                UPDATE attempts
                SET error = ?, error_code = ?, updated_at = ?,
                    state = CASE WHEN ? THEN 'FAILED' ELSE state END
                WHERE id = (
                    SELECT id FROM attempts
                    WHERE video_sha256 = ?
                    ORDER BY attempt_no DESC, id DESC
                    LIMIT 1
                )
                """,
                (
                    clean_message,
                    code,
                    now,
                    1 if terminal else 0,
                    video_sha256,
                ),
            )
            row = conn.execute(
                "SELECT * FROM uploads WHERE video_sha256 = ?",
                (video_sha256,),
            ).fetchone()
        if row is None:
            raise KeyError(f"No upload record for {video_sha256}")
        return self._row(row)  # type: ignore[return-value]

    def record_published(
        self,
        video_sha256: str,
        *,
        media_id: str | None,
        permalink: str | None = None,
        thumbnail_url: str | None = None,
    ) -> dict[str, Any]:
        self._require_writable()
        now = _now()
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT media_id, permalink, thumbnail_url FROM uploads WHERE video_sha256 = ?",
                (video_sha256,),
            ).fetchone()
            if existing is None:
                raise KeyError(f"No upload record for {video_sha256}")
            final_media_id = media_id or existing["media_id"]
            final_permalink = permalink or existing["permalink"]
            final_thumbnail = thumbnail_url or existing["thumbnail_url"]
            conn.execute(
                """
                UPDATE uploads
                SET state = 'PUBLISHED', media_id = ?, permalink = ?,
                    thumbnail_url = ?, last_error = NULL, last_error_code = NULL,
                    published_at = COALESCE(published_at, ?), updated_at = ?
                WHERE video_sha256 = ?
                """,
                (
                    final_media_id,
                    final_permalink,
                    final_thumbnail,
                    now,
                    now,
                    video_sha256,
                ),
            )
            conn.execute(
                """
                UPDATE attempts
                SET state = 'PUBLISHED', updated_at = ?
                WHERE id = (
                    SELECT id FROM attempts
                    WHERE video_sha256 = ?
                    ORDER BY attempt_no DESC, id DESC
                    LIMIT 1
                )
                """,
                (now, video_sha256),
            )
            row = conn.execute(
                "SELECT * FROM uploads WHERE video_sha256 = ?",
                (video_sha256,),
            ).fetchone()
        return self._row(row)  # type: ignore[return-value]
