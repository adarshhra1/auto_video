"""Upload orchestration: ledger-first, duplicate-safe, resume-aware."""

from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from .config import UploaderConfig
from .errors import DuplicateUploadError, PublishError, YouTubeAPIError
from .ledger import BLOCKING_STATES, Ledger
from .validate import validate_metadata, validate_video


@dataclass
class PublishOptions:
    title: str
    description: str = ""
    tags: list[str] | None = None
    privacy: str = "public"  # default visible; override explicitly
    category_id: str = "24"  # Entertainment; override with --category-id
    made_for_kids: bool = False
    contains_synthetic_media: bool = False
    notify_subscribers: bool = False
    strict: bool = False
    poll_attempts: int = 10
    poll_delay_seconds: float = 5.0


def build_request_body(record: dict[str, Any]) -> dict[str, Any]:
    return {
        "snippet": {
            "title": record["title"],
            "description": record["description"],
            "tags": record["tags"],
            "categoryId": record["category_id"],
        },
        "status": {
            "privacyStatus": record["privacy"],
            "selfDeclaredMadeForKids": bool(record["made_for_kids"]),
            "containsSyntheticMedia": bool(
                record["contains_synthetic_media"]
            ),
        },
    }


def _receipt(record: dict[str, Any], *, duplicate: bool = False) -> dict[str, Any]:
    return {
        "ok": record["state"] in ("UPLOADED", "PROCESSING", "READY"),
        "duplicate": duplicate,
        "state": record["state"],
        "sha256": record["sha256"],
        "video_id": record.get("video_id"),
        "watch_url": record.get("watch_url"),
        "privacy": record["privacy"],
        "channel_id": record.get("channel_id"),
        "channel_title": record.get("channel_title"),
        "processing_status": record.get("processing_status"),
        "bytes_uploaded": record.get("bytes_uploaded"),
        "file_size": record.get("file_size"),
        "error": record.get("error"),
    }


def plan_publish(
    config: UploaderConfig,
    video: str | Path,
    options: PublishOptions,
    *,
    probe_runner: Any = None,
) -> dict[str, Any]:
    """Dry-run plan: validation + exact metadata, no ledger/API writes."""
    video_report = validate_video(
        video, ffprobe_path=config.ffprobe_path,
        probe_runner=probe_runner, strict=options.strict,
    )
    meta_report = validate_metadata(
        title=options.title, description=options.description,
        tags=options.tags, privacy=options.privacy,
        category_id=options.category_id,
    )
    record_like = {
        "title": meta_report["title"],
        "description": meta_report["description"],
        "tags": meta_report["tags"],
        "category_id": meta_report["category_id"],
        "privacy": meta_report["privacy"],
        "made_for_kids": options.made_for_kids,
        "contains_synthetic_media": options.contains_synthetic_media,
    }
    existing = None
    if config.ledger_path.is_file():
        with Ledger(config.ledger_path) as ledger:
            existing = ledger.get(video_report["sha256"])
    return {
        "ok": bool(video_report["ok"] and meta_report["ok"]),
        "dry_run": True,
        "profile": config.profile or "default",
        "video": video_report,
        "metadata": meta_report,
        "request_body": build_request_body(record_like),
        "notify_subscribers": options.notify_subscribers,
        "existing_record": (
            {"state": existing["state"], "video_id": existing.get("video_id")}
            if existing else None
        ),
        "would_upload": bool(
            video_report["ok"] and meta_report["ok"] and not existing
        ),
    }


def _poll_processing(
    client: Any,
    ledger: Ledger,
    sha256: str,
    *,
    attempts: int,
    delay: float,
    sleep: Callable[[float], None],
) -> dict[str, Any]:
    record = ledger.get(sha256)
    for attempt in range(max(1, attempts)):
        status = client.get_video_status(record["video_id"])
        processing = status.get("processing_status")
        upload_status = status.get("upload_status")
        if not status.get("found"):
            record = ledger.update(
                sha256, state="PROCESSING",
                processing_status="not_found_yet",
            )
        elif processing == "succeeded" or upload_status == "processed":
            record = ledger.update(
                sha256, state="READY", processing_status="succeeded",
                error=None,
            )
            break
        elif processing in ("failed", "terminated") or upload_status in (
            "failed", "rejected",
        ):
            reason = (
                status.get("failure_reason")
                or status.get("rejection_reason")
                or processing or upload_status
            )
            record = ledger.update(
                sha256, state="FAILED",
                processing_status=processing or upload_status,
                error=f"YouTube processing failed: {reason}",
            )
            break
        else:
            record = ledger.update(
                sha256, state="PROCESSING",
                processing_status=processing or upload_status or "processing",
            )
        if attempt < attempts - 1 and delay:
            sleep(delay)
    return record


def _run_upload(
    config: UploaderConfig,
    client: Any,
    ledger: Ledger,
    record: dict[str, Any],
    *,
    poll_attempts: int,
    poll_delay_seconds: float,
    sleep: Callable[[float], None],
) -> dict[str, Any]:
    sha256 = record["sha256"]
    session_uri = ledger.get_session_uri(sha256)

    def on_progress(uri: str | None, progress: int) -> None:
        fields: dict[str, Any] = {
            "bytes_uploaded": int(progress),
            "state": "UPLOADING" if progress else "SESSION_CREATED",
        }
        if uri:
            fields["session_uri"] = uri
            if not progress:
                fields["state"] = "SESSION_CREATED"
        ledger.update(sha256, **fields)

    try:
        response = client.insert_video(
            body=build_request_body(record),
            media_path=Path(record["file_path"]),
            notify_subscribers=bool(record["notify_subscribers"]),
            session_uri=session_uri,
            bytes_uploaded=int(record.get("bytes_uploaded") or 0),
            on_progress=on_progress,
        )
    except YouTubeAPIError as exc:
        current = ledger.get(sha256)
        if exc.ambiguous:
            # Outcome unknown: keep session/state so `resume` reconciles
            # the same session. A fresh insert could duplicate the video.
            ledger.update(
                sha256,
                state=current["state"] if current["state"] in BLOCKING_STATES
                else "UPLOADING",
                error=(
                    f"{exc} Do not re-run publish; run resume for this "
                    "video so the existing session is reconciled first."
                ),
            )
        elif exc.reauth_required:
            ledger.update(sha256, error=str(exc))
        else:
            ledger.update(sha256, state="FAILED", error=str(exc))
        raise

    video_id = (response or {}).get("id")
    if not video_id:
        ledger.update(
            sha256, state="UPLOADING",
            error="Upload returned no video id; outcome unknown, run resume",
        )
        raise PublishError(
            "Upload completed without a video id in the response; "
            "check YouTube Studio before retrying (duplicate risk)"
        )
    record = ledger.update(
        sha256,
        state="UPLOADED",
        video_id=video_id,
        watch_url=f"https://www.youtube.com/watch?v={video_id}",
        bytes_uploaded=record["file_size"],
        error=None,
    )
    record = _poll_processing(
        client, ledger, sha256,
        attempts=poll_attempts, delay=poll_delay_seconds, sleep=sleep,
    )
    return _receipt(record)


def publish_video(
    config: UploaderConfig,
    client: Any,
    video: str | Path,
    options: PublishOptions,
    *,
    probe_runner: Any = None,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    video_report = validate_video(
        video, ffprobe_path=config.ffprobe_path,
        probe_runner=probe_runner, strict=options.strict,
    )
    meta_report = validate_metadata(
        title=options.title, description=options.description,
        tags=options.tags, privacy=options.privacy,
        category_id=options.category_id,
    )
    if not video_report["ok"] or not meta_report["ok"]:
        problems = video_report["errors"] + meta_report["errors"]
        raise PublishError("Validation failed: " + "; ".join(problems))

    with Ledger(config.ledger_path) as ledger:
        existing = ledger.get(video_report["sha256"])
        if existing is not None:
            if existing["state"] in BLOCKING_STATES:
                if existing.get("video_id"):
                    return _receipt(existing, duplicate=True)
                raise DuplicateUploadError(
                    "This exact video already has an upload in state "
                    f"{existing['state']} for profile "
                    f"{config.profile or 'default'}; run resume instead "
                    "of publish to avoid a duplicate"
                )
            # FAILED with no video id: allow a fresh attempt by resetting.
            ledger.update(
                existing["sha256"], state="NEW", session_uri=None,
                bytes_uploaded=0, error=None,
            )
            record = ledger.get(existing["sha256"])
        else:
            record = ledger.create(
                sha256=video_report["sha256"],
                file_path=video_report["path"],
                file_size=video_report["size_bytes"],
                title=meta_report["title"],
                description=meta_report["description"],
                tags=meta_report["tags"],
                category_id=meta_report["category_id"],
                privacy=meta_report["privacy"],
                made_for_kids=options.made_for_kids,
                contains_synthetic_media=options.contains_synthetic_media,
                notify_subscribers=options.notify_subscribers,
            )
        return _run_upload(
            config, client, ledger, record,
            poll_attempts=options.poll_attempts,
            poll_delay_seconds=options.poll_delay_seconds,
            sleep=sleep,
        )


def resume_upload(
    config: UploaderConfig,
    client: Any,
    video: str | Path | None = None,
    *,
    sha256: str | None = None,
    poll_attempts: int = 10,
    poll_delay_seconds: float = 5.0,
    probe_runner: Any = None,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    if sha256 is None:
        if video is None:
            raise PublishError("resume needs a video path or --sha256")
        sha256 = validate_video(
            video, ffprobe_path=config.ffprobe_path,
            probe_runner=probe_runner,
        )["sha256"]
    with Ledger(config.ledger_path) as ledger:
        record = ledger.get(sha256)
        if record is None:
            raise PublishError(
                "No upload record for this video in profile "
                f"{config.profile or 'default'}; run publish first"
            )
        if record["state"] == "READY":
            return _receipt(record, duplicate=True)
        if record.get("video_id"):
            record = _poll_processing(
                client, ledger, sha256, attempts=poll_attempts,
                delay=poll_delay_seconds, sleep=sleep,
            )
            return _receipt(record)
        if record["state"] == "FAILED":
            raise PublishError(
                "Record is FAILED with no video id; fix the cause, then "
                "run publish again for a fresh attempt. Last error: "
                f"{record.get('error')}"
            )
        # NEW / SESSION_CREATED / UPLOADING: continue the same session.
        return _run_upload(
            config, client, ledger, record,
            poll_attempts=poll_attempts,
            poll_delay_seconds=poll_delay_seconds,
            sleep=sleep,
        )


def get_status(
    config: UploaderConfig,
    *,
    video: str | Path | None = None,
    sha256: str | None = None,
    client: Any = None,
    probe_runner: Any = None,
) -> dict[str, Any]:
    if sha256 is None:
        if video is None:
            raise PublishError("status needs a video path or --sha256")
        sha256 = validate_video(
            video, ffprobe_path=config.ffprobe_path,
            probe_runner=probe_runner,
        )["sha256"]
    with Ledger(config.ledger_path) as ledger:
        record = ledger.get(sha256)
        if record is None:
            return {
                "ok": False, "found": False, "sha256": sha256,
                "profile": config.profile or "default",
            }
        if client is not None and record.get("video_id") and (
            record["state"] in ("UPLOADED", "PROCESSING")
        ):
            record = _poll_processing(
                client, ledger, sha256, attempts=1, delay=0,
                sleep=lambda _: None,
            )
        result = _receipt(record)
        result.update({
            "found": True,
            "profile": config.profile or "default",
            "title": record["title"],
            "file_path": record["file_path"],
        })
        return result
