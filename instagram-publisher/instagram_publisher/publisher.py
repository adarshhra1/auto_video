"""Publish a local video to Instagram Reels with resumable upload and state."""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from .config import MetaConfig, redact_secrets
from .errors import GraphAPIError, PublishError
from .graph_api import GraphClient
from .ledger import Ledger
from .validate import validate_caption, validate_cover, validate_video

SUPPORTED_COVER_URL_PREFIXES = ("https://", "http://")


@dataclass
class PublishOptions:
    video: Path
    caption: str | None = None
    cover: Path | None = None
    cover_url: str | None = None
    thumb_offset_ms: int | None = None
    share_to_feed: bool | None = None
    dry_run: bool = False
    retry_failed: bool = False
    poll_interval: float = 60.0
    max_poll_seconds: float = 300.0
    upload_retries: int = 3
    strict: bool = False


def sha256_file(path: Path | str) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _validation_error(label: str, result: dict[str, Any]) -> str:
    errors = result.get("errors") or []
    warnings = result.get("warnings") or []
    parts = [f"{label}: " + "; ".join(str(item) for item in errors)]
    if warnings:
        parts.append("warnings: " + "; ".join(str(item) for item in warnings))
    return " | ".join(parts)


def _extract_quota(limit_response: dict[str, Any]) -> dict[str, Any] | None:
    data = limit_response.get("data")
    if isinstance(data, list):
        item = data[0] if data else None
    elif isinstance(data, dict):
        item = data
    else:
        item = limit_response if "quota_usage" in limit_response else None
    if not isinstance(item, dict):
        return None
    config_block = item.get("config") if isinstance(item.get("config"), dict) else {}

    def as_int(value: Any) -> int | None:
        try:
            return int(value) if value is not None else None
        except (TypeError, ValueError):
            return None

    usage = as_int(item.get("quota_usage"))
    total = as_int(config_block.get("quota_total")) or as_int(item.get("quota_total"))
    duration = config_block.get("quota_duration", item.get("quota_duration"))
    return {"quota_usage": usage, "quota_total": total, "quota_duration": duration}


def _check_publishing_limit(limit_response: dict[str, Any]) -> dict[str, Any] | None:
    quota = _extract_quota(limit_response)
    if quota is None:
        return None
    usage = quota.get("quota_usage")
    total = quota.get("quota_total")
    if usage is not None and total is not None and usage >= total:
        raise PublishError(
            f"Instagram publishing quota reached ({usage}/{total} in the rolling window); "
            "wait for quota to reset before publishing"
        )
    return quota


def _result_from_upload(
    upload: dict[str, Any],
    *,
    already_published: bool = False,
    warnings: list[str] | None = None,
    quota: dict[str, Any] | None = None,
    receipt_warning: str | None = None,
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "ok": True,
        "published": True,
        "already_published": already_published,
        "state": upload.get("state"),
        "video_sha256": upload.get("video_sha256"),
        "container_id": upload.get("container_id"),
        "media_id": upload.get("media_id"),
        "permalink": upload.get("permalink"),
        "thumbnail_url": upload.get("thumbnail_url"),
        "published_at": upload.get("published_at"),
    }
    if warnings:
        result["warnings"] = list(warnings)
    if quota is not None:
        result["publishing_limit"] = quota
    if receipt_warning:
        result["receipt_warning"] = receipt_warning
    return result


class Publisher:
    """Stateful publisher that can safely resume after interruption."""

    def __init__(
        self,
        config: MetaConfig,
        ledger: Ledger,
        *,
        client: Any | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        validate_video_fn: Callable[..., dict[str, Any]] = validate_video,
        validate_caption_fn: Callable[..., dict[str, Any]] = validate_caption,
        validate_cover_fn: Callable[..., dict[str, Any]] = validate_cover,
    ):
        self.config = config
        self.ledger = ledger
        self.sleep = sleep
        self.clock = clock
        self.validate_video_fn = validate_video_fn
        self.validate_caption_fn = validate_caption_fn
        self.validate_cover_fn = validate_cover_fn
        self.client = client or GraphClient(config, sleep=sleep)

    def _redact(self, text: Any) -> str:
        return redact_secrets(str(text), self.config.secrets())

    def publish(self, options: PublishOptions) -> dict[str, Any]:
        video = Path(options.video).expanduser()
        video_validation = self.validate_video_fn(
            video,
            ffprobe_path=self.config.ffprobe_path,
            strict=options.strict,
        )
        if not video_validation.get("ok"):
            raise PublishError(_validation_error("Video validation failed", video_validation))
        warnings = list(video_validation.get("warnings") or [])

        if not video.is_file():
            raise PublishError(f"Video file not found: {video}")
        file_size = video.stat().st_size
        video_sha = sha256_file(video)
        existing = self.ledger.get_upload(video_sha)

        caption = options.caption
        if caption is None:
            if existing is not None and existing.get("caption") is not None:
                caption = str(existing["caption"])
            else:
                raise PublishError(
                    "Caption is required for a new upload (--caption, --caption-file, or --metadata)"
                )
        caption_validation = self.validate_caption_fn(caption, strict=options.strict)
        if not caption_validation.get("ok"):
            raise PublishError(
                _validation_error("Caption validation failed", caption_validation)
            )
        warnings.extend(caption_validation.get("warnings") or [])

        cover_url = options.cover_url
        if cover_url is None and existing is not None:
            cover_url = existing.get("cover_url")
        if cover_url:
            if not cover_url.startswith(SUPPORTED_COVER_URL_PREFIXES):
                raise PublishError("--cover-url must be an http(s) URL")
        if options.cover is not None:
            cover_validation = self.validate_cover_fn(options.cover, strict=options.strict)
            if not cover_validation.get("ok"):
                raise PublishError(
                    _validation_error("Cover validation failed", cover_validation)
                )
            warnings.extend(cover_validation.get("warnings") or [])
        if options.thumb_offset_ms is not None and options.thumb_offset_ms < 0:
            raise PublishError("--thumb-offset must be non-negative milliseconds")

        if options.dry_run:
            plan = {
                "profile": self.config.profile or None,
                "ig_username": self.config.ig_username or None,
                "video": str(video),
                "video_sha256": video_sha,
                "video_size_bytes": file_size,
                "caption_characters": len(caption),
                "cover": str(options.cover) if options.cover else None,
                "cover_url": cover_url,
                "thumb_offset_ms": options.thumb_offset_ms,
                "share_to_feed": options.share_to_feed,
                "is_ai_generated": False,
                "existing_state": existing.get("state") if existing else None,
                "existing_media_id": existing.get("media_id") if existing else None,
            }
            return {
                "ok": True,
                "dry_run": True,
                "plan": plan,
                "warnings": warnings,
            }

        if existing is not None and existing.get("state") == "PUBLISHED":
            return _result_from_upload(
                existing,
                already_published=True,
                warnings=warnings,
            )

        if existing is not None and existing.get("state") == "FAILED":
            if not options.retry_failed:
                raise PublishError(
                    "Previous upload attempt failed: "
                    + self._redact(existing.get("last_error") or "unknown error")
                    + ". Inspect the error, then rerun with --retry-failed to create a new container."
                )
            existing = self.ledger.prepare_upload(
                video_sha,
                video_path=str(video),
                video_size_bytes=file_size,
                caption=caption,
                cover_url=cover_url,
                thumb_offset_ms=(
                    options.thumb_offset_ms
                    if options.thumb_offset_ms is not None
                    else existing.get("thumb_offset_ms")
                ),
                share_to_feed=(
                    options.share_to_feed
                    if options.share_to_feed is not None
                    else existing.get("share_to_feed")
                ),
                reset_failed=True,
            )
        else:
            existing = self.ledger.prepare_upload(
                video_sha,
                video_path=str(video),
                video_size_bytes=file_size,
                caption=caption,
                cover_url=cover_url,
                thumb_offset_ms=(
                    options.thumb_offset_ms
                    if options.thumb_offset_ms is not None
                    else (existing.get("thumb_offset_ms") if existing else None)
                ),
                share_to_feed=(
                    options.share_to_feed
                    if options.share_to_feed is not None
                    else (existing.get("share_to_feed") if existing else None)
                ),
                reset_failed=False,
            )

        if existing.get("state") in {
            "CONTAINER_CREATED",
            "FILE_UPLOADED",
            "PROCESSING",
            "READY_TO_PUBLISH",
        } and existing.get("container_id"):
            return self._resume_existing(
                existing,
                video=video,
                file_size=file_size,
                options=options,
                warnings=warnings,
            )

        return self._create_container_and_publish(
            existing,
            video=video,
            file_size=file_size,
            caption=caption,
            cover_url=cover_url,
            options=options,
            warnings=warnings,
        )

    def _create_container_and_publish(
        self,
        upload: dict[str, Any],
        *,
        video: Path,
        file_size: int,
        caption: str,
        cover_url: str | None,
        options: PublishOptions,
        warnings: list[str],
    ) -> dict[str, Any]:
        video_sha = upload["video_sha256"]
        response = self.client.create_reel_container(
            caption=caption,
            share_to_feed=options.share_to_feed,
            cover_url=cover_url,
            thumb_offset_ms=options.thumb_offset_ms,
        )
        container_id = str(response["id"])
        upload_uri = str(response.get("uri") or response.get("upload_uri"))
        upload = self.ledger.record_container(
            video_sha,
            container_id=container_id,
            upload_uri=upload_uri,
            response=response,
            secrets=self.config.secrets(),
        )
        self._upload_bytes(
            video_sha=video_sha,
            container_id=container_id,
            upload_uri=upload_uri,
            video=video,
            file_size=file_size,
            options=options,
            start_offset=0,
        )
        self.ledger.update_state(video_sha, "PROCESSING")
        return self._poll_and_publish(
            container_id=container_id,
            video_sha=video_sha,
            options=options,
            warnings=warnings,
            initial_status=None,
        )

    def _resume_existing(
        self,
        upload: dict[str, Any],
        *,
        video: Path,
        file_size: int,
        options: PublishOptions,
        warnings: list[str],
    ) -> dict[str, Any]:
        video_sha = upload["video_sha256"]
        container_id = str(upload["container_id"])
        upload_uri = str(upload.get("upload_uri") or "")
        status = self.client.get_container_status(container_id)
        status_code = status.get("status_code")
        self.ledger.record_attempt_response(
            video_sha,
            status,
            secrets=self.config.secrets(),
        )

        if status_code == "PUBLISHED":
            updated = self.ledger.record_published(
                video_sha,
                media_id=status.get("media_id") or upload.get("media_id"),
                permalink=status.get("permalink") or upload.get("permalink"),
                thumbnail_url=status.get("thumbnail_url") or upload.get("thumbnail_url"),
            )
            return _result_from_upload(
                updated,
                already_published=True,
                warnings=warnings,
            )
        if status_code in {"ERROR", "EXPIRED"}:
            message = (
                f"Container {container_id} status {status_code}; "
                f"details: {json.dumps(status, ensure_ascii=False)[:600]}"
            )
            self.ledger.record_error(
                video_sha,
                message,
                terminal=True,
                secrets=self.config.secrets(),
            )
            raise PublishError(
                self._redact(message)
                + ". Rerun with --retry-failed to create a fresh container."
            )

        current_state = upload.get("state")
        if status_code == "FINISHED":
            self.ledger.update_state(video_sha, "READY_TO_PUBLISH")
            return self._publish_ready(
                container_id=container_id,
                video_sha=video_sha,
                options=options,
                warnings=warnings,
            )

        if current_state == "CONTAINER_CREATED":
            if not upload_uri:
                raise PublishError(
                    f"Ledger is missing upload URI for container {container_id}"
                )
            already_uploaded = self.client.uploaded_bytes_from_status(status)
            if already_uploaded >= file_size:
                self.ledger.update_state(video_sha, "FILE_UPLOADED")
                self.ledger.update_state(video_sha, "PROCESSING")
            else:
                self._upload_bytes(
                    video_sha=video_sha,
                    container_id=container_id,
                    upload_uri=upload_uri,
                    video=video,
                    file_size=file_size,
                    options=options,
                    start_offset=already_uploaded,
                )
                self.ledger.update_state(video_sha, "PROCESSING")
            return self._poll_and_publish(
                container_id=container_id,
                video_sha=video_sha,
                options=options,
                warnings=warnings,
                initial_status=status if status_code == "IN_PROGRESS" else None,
            )

        if current_state in {"FILE_UPLOADED", "PROCESSING", "READY_TO_PUBLISH"}:
            if status_code == "IN_PROGRESS" or status_code is None:
                self.ledger.update_state(video_sha, "PROCESSING")
                return self._poll_and_publish(
                    container_id=container_id,
                    video_sha=video_sha,
                    options=options,
                    warnings=warnings,
                    initial_status=status if status_code == "IN_PROGRESS" else None,
                )
            self.ledger.record_error(
                video_sha,
                f"Unexpected container status: {status}",
                terminal=False,
                secrets=self.config.secrets(),
            )
            raise PublishError(
                f"Unexpected container status for {container_id}: "
                + self._redact(json.dumps(status, ensure_ascii=False)[:500])
            )

        raise PublishError(
            f"Cannot resume upload in state {current_state!r} without a container"
        )

    def _upload_bytes(
        self,
        *,
        video_sha: str,
        container_id: str,
        upload_uri: str,
        video: Path,
        file_size: int,
        options: PublishOptions,
        start_offset: int,
    ) -> None:
        offset = max(0, int(start_offset))
        attempts = max(0, int(options.upload_retries)) + 1
        last_error: GraphAPIError | None = None
        for attempt in range(attempts):
            if offset >= file_size:
                self.ledger.update_state(video_sha, "FILE_UPLOADED")
                return
            try:
                response = self.client.upload_video(
                    upload_uri,
                    video_path=video,
                    offset=offset,
                    file_size=file_size,
                )
            except GraphAPIError as exc:
                last_error = exc
                if not exc.retryable or attempt >= attempts - 1:
                    terminal = not exc.retryable
                    self.ledger.record_error(
                        video_sha,
                        f"Binary upload failed: {exc}",
                        code=exc.code,
                        terminal=terminal,
                        secrets=self.config.secrets(),
                    )
                    if terminal:
                        raise PublishError(
                            "Binary upload failed permanently: " + self._redact(exc)
                        ) from None
                    raise PublishError(
                        "Binary upload interrupted: "
                        + self._redact(exc)
                        + ". State saved; rerun publish/resume to continue from the uploaded offset."
                    ) from None
                # Ask Meta how many bytes arrived, then resume from that offset.
                try:
                    status = self.client.get_container_status(container_id)
                except GraphAPIError as status_exc:
                    self.ledger.record_error(
                        video_sha,
                        f"Could not query upload offset after error: {status_exc}",
                        code=status_exc.code,
                        terminal=False,
                        secrets=self.config.secrets(),
                    )
                    raise PublishError(
                        "Upload failed and the container status could not be queried; "
                        "state saved for resume."
                    ) from None
                transferred = self.client.uploaded_bytes_from_status(status)
                offset = max(offset, min(file_size, transferred))
                self.ledger.record_error(
                    video_sha,
                    f"Transient upload error; retrying from offset {offset}: {exc}",
                    code=exc.code,
                    terminal=False,
                    secrets=self.config.secrets(),
                )
                if offset < file_size:
                    self.sleep(min(30.0, 2.0**attempt))
                continue
            self.ledger.record_attempt_response(
                video_sha,
                response,
                secrets=self.config.secrets(),
            )
            self.ledger.update_state(video_sha, "FILE_UPLOADED")
            return
        if last_error is not None:
            raise PublishError(
                "Binary upload failed: " + self._redact(last_error)
            )
        raise PublishError("Binary upload failed")

    def _poll_and_publish(
        self,
        *,
        container_id: str,
        video_sha: str,
        options: PublishOptions,
        warnings: list[str],
        initial_status: dict[str, Any] | None,
    ) -> dict[str, Any]:
        started = self.clock()
        status = initial_status
        while True:
            if status is None:
                status = self.client.get_container_status(container_id)
            status_code = status.get("status_code")
            self.ledger.record_attempt_response(
                video_sha,
                status,
                secrets=self.config.secrets(),
            )
            if status_code == "FINISHED":
                self.ledger.update_state(video_sha, "READY_TO_PUBLISH")
                return self._publish_ready(
                    container_id=container_id,
                    video_sha=video_sha,
                    options=options,
                    warnings=warnings,
                )
            if status_code == "PUBLISHED":
                existing = self.ledger.get_upload(video_sha) or {}
                updated = self.ledger.record_published(
                    video_sha,
                    media_id=status.get("media_id") or existing.get("media_id"),
                    permalink=status.get("permalink") or existing.get("permalink"),
                    thumbnail_url=status.get("thumbnail_url")
                    or existing.get("thumbnail_url"),
                )
                return _result_from_upload(
                    updated,
                    already_published=True,
                    warnings=warnings,
                )
            if status_code in {"ERROR", "EXPIRED"}:
                message = (
                    f"Container {container_id} status {status_code}; "
                    f"details: {json.dumps(status, ensure_ascii=False)[:600]}"
                )
                self.ledger.record_error(
                    video_sha,
                    message,
                    terminal=True,
                    secrets=self.config.secrets(),
                )
                raise PublishError(
                    self._redact(message)
                    + ". Rerun with --retry-failed to create a fresh container."
                )
            if status_code == "IN_PROGRESS":
                self.ledger.update_state(video_sha, "PROCESSING")
                elapsed = self.clock() - started
                if elapsed >= options.max_poll_seconds:
                    return {
                        "ok": False,
                        "pending": True,
                        "state": "PROCESSING",
                        "video_sha256": video_sha,
                        "container_id": container_id,
                        "message": (
                            "Container is still processing after the bounded wait. "
                            "State saved; rerun publish/resume later to continue polling."
                        ),
                    }
                remaining = options.max_poll_seconds - elapsed
                wait = min(options.poll_interval, remaining)
                if wait > 0:
                    self.sleep(wait)
                status = None
                continue
            message = (
                f"Unexpected container status for {container_id}: "
                f"{json.dumps(status, ensure_ascii=False)[:500]}"
            )
            self.ledger.record_error(
                video_sha,
                message,
                terminal=False,
                secrets=self.config.secrets(),
            )
            raise PublishError(self._redact(message))

    def _publish_ready(
        self,
        *,
        container_id: str,
        video_sha: str,
        options: PublishOptions,
        warnings: list[str],
    ) -> dict[str, Any]:
        upload = self.ledger.get_upload(video_sha)
        if upload is None:
            raise PublishError(f"No upload record for {video_sha}")
        if upload.get("state") == "PUBLISHED":
            return _result_from_upload(upload, already_published=True, warnings=warnings)

        # Always re-check container status immediately before publishing so a
        # restart or timeout cannot publish the same Reel twice.
        status = self.client.get_container_status(container_id)
        status_code = status.get("status_code")
        self.ledger.record_attempt_response(
            video_sha,
            status,
            secrets=self.config.secrets(),
        )
        if status_code == "PUBLISHED":
            updated = self.ledger.record_published(
                video_sha,
                media_id=status.get("media_id") or upload.get("media_id"),
                permalink=status.get("permalink") or upload.get("permalink"),
                thumbnail_url=status.get("thumbnail_url") or upload.get("thumbnail_url"),
            )
            return _result_from_upload(
                updated,
                already_published=True,
                warnings=warnings,
            )
        if status_code in {"ERROR", "EXPIRED"}:
            message = (
                f"Container {container_id} status {status_code}; "
                f"details: {json.dumps(status, ensure_ascii=False)[:600]}"
            )
            self.ledger.record_error(
                video_sha,
                message,
                terminal=True,
                secrets=self.config.secrets(),
            )
            raise PublishError(
                self._redact(message)
                + ". Rerun with --retry-failed to create a fresh container."
            )
        if status_code == "IN_PROGRESS":
            self.ledger.update_state(video_sha, "PROCESSING")
            return self._poll_and_publish(
                container_id=container_id,
                video_sha=video_sha,
                options=options,
                warnings=warnings,
                initial_status=status,
            )
        if status_code != "FINISHED":
            message = (
                f"Container {container_id} is not ready to publish: "
                f"{json.dumps(status, ensure_ascii=False)[:500]}"
            )
            self.ledger.record_error(
                video_sha,
                message,
                terminal=False,
                secrets=self.config.secrets(),
            )
            raise PublishError(self._redact(message))
        self.ledger.update_state(video_sha, "READY_TO_PUBLISH")

        try:
            limit_response = self.client.get_publishing_limit()
            quota = _check_publishing_limit(limit_response)
        except PublishError as exc:
            self.ledger.record_error(
                video_sha,
                f"Publishing limit check failed: {exc}",
                terminal=False,
                secrets=self.config.secrets(),
            )
            raise
        except GraphAPIError as exc:
            self.ledger.record_error(
                video_sha,
                f"Publishing limit check failed: {exc}",
                code=exc.code,
                terminal=False,
                secrets=self.config.secrets(),
            )
            raise PublishError(
                "Could not check Instagram publishing limit: " + self._redact(exc)
            ) from None
        if quota is None:
            warnings.append(
                "Publishing limit response had no quota fields; proceeding with publish"
            )

        try:
            result = self.client.publish_reel(container_id)
        except GraphAPIError as exc:
            # Never blindly retry media_publish. Check whether Meta already
            # published the container before reporting failure.
            try:
                check = self.client.get_container_status(container_id)
            except GraphAPIError:
                check = {}
            if isinstance(check, dict) and check.get("status_code") == "PUBLISHED":
                updated = self.ledger.record_published(
                    video_sha,
                    media_id=check.get("media_id") or upload.get("media_id"),
                    permalink=check.get("permalink") or upload.get("permalink"),
                    thumbnail_url=check.get("thumbnail_url")
                    or upload.get("thumbnail_url"),
                )
                return _result_from_upload(
                    updated,
                    already_published=True,
                    warnings=warnings,
                    quota=quota,
                )
            self.ledger.record_error(
                video_sha,
                f"media_publish failed: {exc}",
                code=exc.code,
                terminal=False,
                secrets=self.config.secrets(),
            )
            if exc.transient or exc.retryable:
                raise PublishError(
                    "Publish request did not return a confirmed result and the container "
                    "is not confirmed PUBLISHED. State saved as READY_TO_PUBLISH; rerun "
                    "resume to re-check container status before retrying."
                ) from None
            raise PublishError(
                "Instagram media_publish failed: " + self._redact(exc)
            ) from None

        media_id = str(result.get("id"))
        return self._finalize_published(
            video_sha=video_sha,
            container_id=container_id,
            media_id=media_id,
            warnings=warnings,
            quota=quota,
        )

    def _finalize_published(
        self,
        *,
        video_sha: str,
        container_id: str,
        media_id: str | None,
        warnings: list[str],
        quota: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        permalink = None
        thumbnail_url = None
        receipt_warning = None
        if media_id:
            try:
                receipt = self.client.get_media_receipt(media_id)
                permalink = receipt.get("permalink")
                thumbnail_url = receipt.get("thumbnail_url")
            except GraphAPIError as exc:
                receipt_warning = (
                    "Published, but media receipt lookup failed: " + self._redact(exc)
                )
                warnings.append(receipt_warning)
        updated = self.ledger.record_published(
            video_sha,
            media_id=media_id,
            permalink=permalink,
            thumbnail_url=thumbnail_url,
        )
        result = _result_from_upload(
            updated,
            already_published=False,
            warnings=warnings,
            quota=quota,
            receipt_warning=receipt_warning,
        )
        result["container_id"] = container_id
        return result


def publish_video(
    config: MetaConfig,
    ledger: Ledger,
    options: PublishOptions,
    **kwargs: Any,
) -> dict[str, Any]:
    result = Publisher(config, ledger, **kwargs).publish(options)
    result.setdefault("profile", config.profile or None)
    result.setdefault("ig_username", config.ig_username or None)
    return result


def get_status(
    config: MetaConfig,
    ledger: Ledger,
    *,
    video: Path | str | None = None,
    video_sha256: str | None = None,
    check_api: bool = False,
    client: Any | None = None,
) -> dict[str, Any]:
    if video_sha256 is None:
        if video is None:
            raise PublishError("Provide --video or --sha256")
        path = Path(video).expanduser()
        if not path.is_file():
            raise PublishError(f"Video file not found: {path}")
        video_sha256 = sha256_file(path)
    upload = ledger.get_upload(video_sha256)
    result: dict[str, Any] = {
        "ok": True,
        "profile": config.profile or None,
        "ig_username": config.ig_username or None,
        "found": upload is not None,
        "video_sha256": video_sha256,
        "upload": upload,
        "attempts": ledger.get_attempts(video_sha256),
    }
    if upload is None:
        return result
    if check_api and upload.get("container_id"):
        api_client = client or GraphClient(config)
        try:
            status = api_client.get_container_status(str(upload["container_id"]))
            result["api_container_status"] = status
        except GraphAPIError as exc:
            result["api_error"] = redact_secrets(str(exc), config.secrets())
    return result


def load_caption_from_metadata(metadata_path: Path | str) -> str:
    path = Path(metadata_path).expanduser()
    if not path.is_file():
        raise PublishError(f"Metadata file not found: {path}")
    try:
        metadata = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise PublishError(f"Metadata JSON is invalid: {exc}") from exc
    if not isinstance(metadata, dict):
        raise PublishError("Metadata JSON must be an object")
    platform = metadata.get("platform")
    if platform is not None and platform != "instagram":
        raise PublishError(
            f"Metadata platform is {platform!r}; generate it with --platform instagram"
        )
    caption = metadata.get("caption")
    if not isinstance(caption, str):
        raise PublishError("Metadata JSON does not contain a string caption")
    return caption
