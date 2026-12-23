"""Thin wrapper over the YouTube Data API v3 client (fakeable in tests).

The uploader talks to a small protocol instead of googleapiclient
directly, so tests inject a fake with the same methods:

- ``insert_video(body, media_path, notify_subscribers, session_uri,
  bytes_uploaded, on_progress) -> dict`` with ``id`` on completion;
  raises YouTubeAPIError (ambiguous=True on timeout/network loss).
- ``get_video_status(video_id) -> dict``
- ``get_my_channel() -> dict`` with id/title/handle
"""

from __future__ import annotations

import mimetypes
from pathlib import Path
from typing import Any, Callable

from .errors import PublishError, YouTubeAPIError

ProgressCallback = Callable[[str | None, int], None]
CHUNK_SIZE = 8 * 1024 * 1024  # multiple of 256 KB, per resumable protocol


def redact(text: str) -> str:
    """Strip anything token-shaped from error text before logging."""
    out = text
    for marker in ("Bearer ", "access_token", "refresh_token",
                   "client_secret", "ya29."):
        idx = out.find(marker)
        while idx != -1:
            end = idx + len(marker)
            while end < len(out) and out[end] not in " \t\n\"',}":
                end += 1
            out = out[:idx] + marker + "<redacted>" + out[end:]
            idx = out.find(marker, idx + len(marker) + 10)
    return out


def _wrap_error(exc: Exception) -> YouTubeAPIError:
    status = getattr(getattr(exc, "resp", None), "status", None)
    message = redact(str(exc))[:1000]
    if status in (401, 403) and (
        "auth" in message.lower() or "credential" in message.lower()
        or "insufficient" in message.lower()
    ):
        return YouTubeAPIError(
            f"YouTube authorization failed ({status}): {message}. "
            "Re-run auth for this profile.",
            status_code=status, reauth_required=True,
        )
    if status is not None:
        retryable = status in (500, 502, 503, 504)
        return YouTubeAPIError(
            f"YouTube API error {status}: {message}",
            status_code=status, retryable=retryable,
        )
    # No HTTP status: timeout / connection loss mid-upload. The server
    # may already have the video, so this is ambiguous, never blind-retry.
    return YouTubeAPIError(
        f"Network failure during upload (outcome unknown): {message}",
        ambiguous=True, retryable=False,
    )


class GoogleYouTubeClient:
    """Real client backed by google-api-python-client (lazy imports)."""

    def __init__(self, credentials: Any):
        try:
            from googleapiclient.discovery import build
        except ImportError as exc:
            raise PublishError(
                "google-api-python-client not installed. Run: "
                ".venv/bin/python -m pip install -r "
                "youtube-uploader/requirements.txt"
            ) from exc
        self._youtube = build(
            "youtube", "v3", credentials=credentials, cache_discovery=False
        )

    def get_my_channel(self) -> dict[str, Any]:
        try:
            response = (
                self._youtube.channels()
                .list(part="id,snippet", mine=True)
                .execute()
            )
        except Exception as exc:
            raise _wrap_error(exc) from exc
        items = response.get("items") or []
        if not items:
            raise PublishError(
                "Authenticated Google account has no YouTube channel; "
                "create/select the channel first, then re-run auth"
            )
        item = items[0]
        snippet = item.get("snippet") or {}
        return {
            "channel_id": item.get("id"),
            "channel_title": snippet.get("title"),
            "channel_handle": snippet.get("customUrl"),
        }

    def insert_video(
        self,
        *,
        body: dict[str, Any],
        media_path: Path,
        notify_subscribers: bool = False,
        session_uri: str | None = None,
        bytes_uploaded: int = 0,
        on_progress: ProgressCallback | None = None,
    ) -> dict[str, Any]:
        try:
            from googleapiclient.http import MediaFileUpload
        except ImportError as exc:
            raise PublishError(
                "google-api-python-client not installed"
            ) from exc
        mime = mimetypes.guess_type(str(media_path))[0] or "video/mp4"
        media = MediaFileUpload(
            str(media_path),
            mimetype=mime,
            chunksize=CHUNK_SIZE,
            resumable=True,
        )
        request = self._youtube.videos().insert(
            part="snippet,status",
            body=body,
            media_body=media,
            notifySubscribers=bool(notify_subscribers),
        )
        if session_uri:
            # Resume the persisted session instead of creating a new one.
            request.resumable_uri = session_uri
            if bytes_uploaded:
                request._resumable_progress = bytes_uploaded
        response = None
        try:
            while response is None:
                status, response = request.next_chunk()
                if on_progress is not None:
                    progress = (
                        int(status.resumable_progress) if status
                        else bytes_uploaded
                    )
                    on_progress(
                        getattr(request, "resumable_uri", None), progress
                    )
        except Exception as exc:
            if on_progress is not None:
                on_progress(
                    getattr(request, "resumable_uri", None),
                    int(getattr(request, "_resumable_progress", 0) or 0),
                )
            raise _wrap_error(exc) from exc
        return response or {}

    def get_video_status(self, video_id: str) -> dict[str, Any]:
        try:
            response = (
                self._youtube.videos()
                .list(part="status,processingDetails", id=video_id)
                .execute()
            )
        except Exception as exc:
            raise _wrap_error(exc) from exc
        items = response.get("items") or []
        if not items:
            return {"found": False, "video_id": video_id}
        item = items[0]
        status = item.get("status") or {}
        processing = item.get("processingDetails") or {}
        return {
            "found": True,
            "video_id": video_id,
            "privacy_status": status.get("privacyStatus"),
            "upload_status": status.get("uploadStatus"),
            "processing_status": processing.get("processingStatus"),
            "failure_reason": status.get("failureReason"),
            "rejection_reason": status.get("rejectionReason"),
        }
