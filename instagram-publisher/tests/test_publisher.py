from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from instagram_publisher.config import MetaConfig
from instagram_publisher.errors import GraphAPIError, PublishError
from instagram_publisher.ledger import Ledger
from instagram_publisher.publisher import (
    PublishOptions,
    Publisher,
    get_status,
    sha256_file,
)
from instagram_publisher.validate import validate_caption


def _video(tmp_path: Path, data: bytes = b"video-bytes" * 40) -> Path:
    path = tmp_path / "reel.mp4"
    path.write_bytes(data)
    return path


def _config(tmp_path: Path) -> MetaConfig:
    return MetaConfig(
        api_version="v27.0",
        app_id="app-id",
        app_secret="app-secret",
        page_id="page-id",
        ig_user_id="1784",
        page_access_token="page-token-secret",
        upload_access_token="upload-token-secret",
        oauth_redirect_uri="http://localhost:8765/callback",
        ledger_path=tmp_path / "state.sqlite3",
        ffprobe_path=tmp_path / "ffprobe",
    )


def _valid_video(*args: Any, **kwargs: Any) -> dict[str, Any]:
    return {"ok": True, "errors": [], "warnings": [], "info": {}}


def _valid_cover(*args: Any, **kwargs: Any) -> dict[str, Any]:
    return {"ok": True, "errors": [], "warnings": [], "info": {}}


class FakeClient:
    def __init__(self) -> None:
        self.calls: list[tuple[str, Any]] = []
        self.container_response: dict[str, Any] = {
            "id": "container-1",
            "uri": "https://rupload.facebook.com/video-upload/v27.0/container-1",
        }
        self.statuses: list[dict[str, Any]] = [
            {"status_code": "FINISHED"},
            {"status_code": "FINISHED"},
        ]
        self.upload_actions: list[Any] = ["success"]
        self.upload_responses: list[dict[str, Any]] = [{"success": True}]
        self.publish_error: GraphAPIError | None = None
        self.publish_response: dict[str, Any] = {"id": "media-1"}
        self.receipt_response: dict[str, Any] = {
            "id": "media-1",
            "permalink": "https://instagram.com/p/abc",
            "thumbnail_url": "https://cdn.example/thumb.jpg",
        }
        self.limit_response: dict[str, Any] = {
            "data": [
                {
                    "quota_usage": 1,
                    "config": {"quota_total": 25, "quota_duration": 86400},
                }
            ]
        }
        self.create_kwargs: list[dict[str, Any]] = []
        self.upload_calls: list[dict[str, Any]] = []
        self.publish_calls: list[str] = []

    def create_reel_container(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("create_reel_container", kwargs))
        self.create_kwargs.append(kwargs)
        return dict(self.container_response)

    def upload_video(
        self,
        upload_uri: str,
        *,
        video_path: Path,
        offset: int,
        file_size: int,
    ) -> dict[str, Any]:
        self.calls.append(("upload_video", offset))
        self.upload_calls.append(
            {
                "upload_uri": upload_uri,
                "video_path": str(video_path),
                "offset": offset,
                "file_size": file_size,
            }
        )
        action = self.upload_actions.pop(0) if len(self.upload_actions) > 1 else self.upload_actions[0]
        if isinstance(action, Exception):
            raise action
        return dict(
            self.upload_responses.pop(0)
            if len(self.upload_responses) > 1
            else self.upload_responses[0]
        )

    def get_container_status(self, container_id: str) -> dict[str, Any]:
        self.calls.append(("get_container_status", container_id))
        if len(self.statuses) > 1:
            return dict(self.statuses.pop(0))
        return dict(self.statuses[0])

    @staticmethod
    def uploaded_bytes_from_status(status: dict[str, Any]) -> int:
        try:
            return int(
                status["video_status"]["uploading_phase"]["bytes_transfered"]
            )
        except (KeyError, TypeError, ValueError):
            return 0

    def get_publishing_limit(self) -> dict[str, Any]:
        self.calls.append(("get_publishing_limit", None))
        return dict(self.limit_response)

    def publish_reel(self, container_id: str) -> dict[str, Any]:
        self.calls.append(("publish_reel", container_id))
        self.publish_calls.append(container_id)
        if self.publish_error is not None:
            raise self.publish_error
        return dict(self.publish_response)

    def get_media_receipt(self, media_id: str) -> dict[str, Any]:
        self.calls.append(("get_media_receipt", media_id))
        return dict(self.receipt_response)


def _publisher(tmp_path: Path, client: FakeClient | None = None) -> Publisher:
    config = _config(tmp_path)
    ledger = Ledger(config.ledger_path)
    fake = client or FakeClient()
    return Publisher(
        config,
        ledger,
        client=fake,
        sleep=lambda _seconds: None,
        clock=lambda: 0.0,
        validate_video_fn=_valid_video,
        validate_caption_fn=validate_caption,
        validate_cover_fn=_valid_cover,
    )


def _options(video: Path, **overrides: Any) -> PublishOptions:
    defaults = {
        "video": video,
        "caption": "A satisfying reel #test",
        "poll_interval": 0.0,
        "max_poll_seconds": 300.0,
    }
    defaults.update(overrides)
    return PublishOptions(**defaults)


def test_publish_full_flow_persists_and_prevents_duplicates(tmp_path: Path) -> None:
    video = _video(tmp_path)
    publisher = _publisher(tmp_path)
    fake = publisher.client
    assert isinstance(fake, FakeClient)

    result = publisher.publish(_options(video, share_to_feed=True))
    assert result["ok"] is True
    assert result["published"] is True
    assert result["already_published"] is False
    assert result["media_id"] == "media-1"
    assert result["permalink"] == "https://instagram.com/p/abc"
    assert result["thumbnail_url"] == "https://cdn.example/thumb.jpg"

    assert fake.create_kwargs == [
        {
            "caption": "A satisfying reel #test",
            "share_to_feed": True,
            "cover_url": None,
            "thumb_offset_ms": None,
        }
    ]
    assert fake.upload_calls[0]["offset"] == 0
    assert fake.upload_calls[0]["file_size"] == video.stat().st_size
    assert fake.publish_calls == ["container-1"]

    upload = publisher.ledger.get_upload(sha256_file(video))
    assert upload["state"] == "PUBLISHED"
    assert upload["media_id"] == "media-1"
    assert upload["permalink"] == "https://instagram.com/p/abc"
    attempts = publisher.ledger.get_attempts(sha256_file(video))
    assert len(attempts) == 1
    assert attempts[0]["state"] == "PUBLISHED"

    call_count = len(fake.calls)
    again = publisher.publish(_options(video))
    assert again["ok"] is True
    assert again["already_published"] is True
    assert again["media_id"] == "media-1"
    assert len(fake.calls) == call_count


def test_publish_resumes_partial_upload_without_new_container(tmp_path: Path) -> None:
    video = _video(tmp_path, b"x" * 300)
    config = _config(tmp_path)
    ledger = Ledger(config.ledger_path)
    sha = sha256_file(video)
    ledger.prepare_upload(
        sha,
        video_path=str(video),
        video_size_bytes=300,
        caption="saved caption",
        cover_url=None,
        thumb_offset_ms=None,
        share_to_feed=None,
    )
    ledger.record_container(
        sha,
        container_id="container-1",
        upload_uri="https://rupload.facebook.com/video-upload/v27.0/container-1",
    )
    fake = FakeClient()
    fake.statuses = [
        {
            "status_code": "IN_PROGRESS",
            "video_status": {
                "uploading_phase": {"bytes_transfered": 120},
            },
        },
        {"status_code": "FINISHED"},
        {"status_code": "FINISHED"},
    ]
    publisher = Publisher(
        config,
        ledger,
        client=fake,
        sleep=lambda _s: None,
        clock=lambda: 0.0,
        validate_video_fn=_valid_video,
        validate_caption_fn=validate_caption,
        validate_cover_fn=_valid_cover,
    )
    result = publisher.publish(_options(video, caption=None))
    assert result["ok"] is True
    assert fake.create_kwargs == []
    assert fake.upload_calls[0]["offset"] == 120
    assert fake.upload_calls[0]["file_size"] == 300
    assert fake.publish_calls == ["container-1"]
    assert len(ledger.get_attempts(sha)) == 1


def test_publish_retries_transient_upload_error_from_server_offset(tmp_path: Path) -> None:
    video = _video(tmp_path, b"y" * 500)
    publisher = _publisher(tmp_path)
    fake = publisher.client
    assert isinstance(fake, FakeClient)
    fake.upload_actions = [
        GraphAPIError("temporary upload failure", transient=True, retryable=True),
        "success",
    ]
    fake.statuses = [
        {
            "status_code": "IN_PROGRESS",
            "video_status": {"uploading_phase": {"bytes_transfered": 200}},
        },
        {"status_code": "FINISHED"},
        {"status_code": "FINISHED"},
    ]
    result = publisher.publish(_options(video))
    assert result["ok"] is True
    assert [call["offset"] for call in fake.upload_calls] == [0, 200]
    assert fake.publish_calls == ["container-1"]


def test_publish_timeout_checks_container_and_records_already_published(
    tmp_path: Path,
) -> None:
    video = _video(tmp_path)
    publisher = _publisher(tmp_path)
    fake = publisher.client
    assert isinstance(fake, FakeClient)
    fake.statuses = [
        {"status_code": "FINISHED"},
        {"status_code": "FINISHED"},
        {"status_code": "PUBLISHED", "media_id": "media-from-container"},
    ]
    fake.publish_error = GraphAPIError(
        "network timeout after publish",
        transient=True,
        retryable=True,
    )
    result = publisher.publish(_options(video))
    assert result["ok"] is True
    assert result["already_published"] is True
    assert result["media_id"] == "media-from-container"
    upload = publisher.ledger.get_upload(sha256_file(video))
    assert upload["state"] == "PUBLISHED"
    assert fake.publish_calls == ["container-1"]


def test_publish_timeout_without_published_status_saves_ready_state(
    tmp_path: Path,
) -> None:
    video = _video(tmp_path)
    publisher = _publisher(tmp_path)
    fake = publisher.client
    assert isinstance(fake, FakeClient)
    fake.statuses = [
        {"status_code": "FINISHED"},
        {"status_code": "FINISHED"},
        {"status_code": "FINISHED"},
    ]
    fake.publish_error = GraphAPIError(
        "network timeout after publish",
        transient=True,
        retryable=True,
    )
    with pytest.raises(PublishError) as excinfo:
        publisher.publish(_options(video))
    assert "READY_TO_PUBLISH" in str(excinfo.value)
    upload = publisher.ledger.get_upload(sha256_file(video))
    assert upload["state"] == "READY_TO_PUBLISH"
    assert "network timeout" in upload["last_error"]
    assert fake.publish_calls == ["container-1"]

    # A later resume first checks container status; if it is already PUBLISHED
    # it records success without calling media_publish again.
    fake.publish_error = None
    fake.statuses = [{"status_code": "PUBLISHED", "media_id": "media-late"}]
    resumed = publisher.publish(_options(video, caption=None))
    assert resumed["ok"] is True
    assert resumed["already_published"] is True
    assert resumed["media_id"] == "media-late"
    assert fake.publish_calls == ["container-1"]


def test_publish_container_error_marks_failed_and_requires_retry_flag(
    tmp_path: Path,
) -> None:
    video = _video(tmp_path)
    publisher = _publisher(tmp_path)
    fake = publisher.client
    assert isinstance(fake, FakeClient)
    fake.statuses = [{"status_code": "ERROR"}]
    with pytest.raises(PublishError) as excinfo:
        publisher.publish(_options(video))
    assert "--retry-failed" in str(excinfo.value)
    upload = publisher.ledger.get_upload(sha256_file(video))
    assert upload["state"] == "FAILED"

    with pytest.raises(PublishError) as retry_excinfo:
        publisher.publish(_options(video))
    assert "Previous upload attempt failed" in str(retry_excinfo.value)
    assert len(fake.create_kwargs) == 1

    fake.statuses = [{"status_code": "FINISHED"}, {"status_code": "FINISHED"}]
    result = publisher.publish(_options(video, retry_failed=True))
    assert result["ok"] is True
    assert len(fake.create_kwargs) == 2
    assert len(publisher.ledger.get_attempts(sha256_file(video))) == 2


def test_publish_poll_timeout_leaves_processing_and_resumes_same_container(
    tmp_path: Path,
) -> None:
    video = _video(tmp_path)
    publisher = _publisher(tmp_path)
    fake = publisher.client
    assert isinstance(fake, FakeClient)
    fake.statuses = [{"status_code": "IN_PROGRESS"}]
    result = publisher.publish(_options(video, max_poll_seconds=0.0))
    assert result["ok"] is False
    assert result["pending"] is True
    assert result["state"] == "PROCESSING"
    upload = publisher.ledger.get_upload(sha256_file(video))
    assert upload["state"] == "PROCESSING"
    assert len(fake.create_kwargs) == 1
    assert fake.publish_calls == []

    fake.statuses = [{"status_code": "FINISHED"}, {"status_code": "FINISHED"}]
    resumed = publisher.publish(_options(video, caption=None))
    assert resumed["ok"] is True
    assert len(fake.create_kwargs) == 1
    assert fake.publish_calls == ["container-1"]


def test_publish_checks_limit_before_publishing(tmp_path: Path) -> None:
    video = _video(tmp_path)
    publisher = _publisher(tmp_path)
    fake = publisher.client
    assert isinstance(fake, FakeClient)
    fake.limit_response = {
        "data": [
            {
                "quota_usage": 25,
                "config": {"quota_total": 25, "quota_duration": 86400},
            }
        ]
    }
    with pytest.raises(PublishError) as excinfo:
        publisher.publish(_options(video))
    assert "quota" in str(excinfo.value).lower()
    assert fake.publish_calls == []
    upload = publisher.ledger.get_upload(sha256_file(video))
    assert upload["state"] == "READY_TO_PUBLISH"
    assert "Publishing limit check failed" in upload["last_error"]


def test_publish_redacts_tokens_in_errors(tmp_path: Path) -> None:
    video = _video(tmp_path)
    publisher = _publisher(tmp_path)
    fake = publisher.client
    assert isinstance(fake, FakeClient)
    fake.publish_error = GraphAPIError(
        "bad request with page-token-secret and upload-token-secret",
        code=100,
    )
    with pytest.raises(PublishError) as excinfo:
        publisher.publish(_options(video))
    assert "page-token-secret" not in str(excinfo.value)
    assert "upload-token-secret" not in str(excinfo.value)
    upload = publisher.ledger.get_upload(sha256_file(video))
    assert "page-token-secret" not in upload["last_error"]
    assert "upload-token-secret" not in upload["last_error"]


def test_publish_dry_run_does_not_call_api_or_create_ledger(tmp_path: Path) -> None:
    video = _video(tmp_path)
    config = _config(tmp_path)
    ledger_path = tmp_path / "missing" / "state.sqlite3"
    ledger = Ledger(ledger_path, read_only=True)
    fake = FakeClient()
    publisher = Publisher(
        config,
        ledger,
        client=fake,
        validate_video_fn=_valid_video,
        validate_caption_fn=validate_caption,
        validate_cover_fn=_valid_cover,
    )
    result = publisher.publish(_options(video, dry_run=True))
    assert result["ok"] is True
    assert result["dry_run"] is True
    assert result["plan"]["is_ai_generated"] is False
    assert result["plan"]["existing_state"] is None
    assert fake.calls == []
    assert not ledger_path.exists()


def test_publish_rejects_bad_caption_before_network(tmp_path: Path) -> None:
    video = _video(tmp_path)
    publisher = _publisher(tmp_path)
    fake = publisher.client
    assert isinstance(fake, FakeClient)
    with pytest.raises(PublishError) as excinfo:
        publisher.publish(_options(video, caption="x" * 2201))
    assert "Caption validation failed" in str(excinfo.value)
    assert fake.calls == []


def test_get_status_reads_ledger_and_optional_api(tmp_path: Path) -> None:
    video = _video(tmp_path)
    config = _config(tmp_path)
    ledger = Ledger(config.ledger_path)
    missing = get_status(config, ledger, video=video)
    assert missing["ok"] is True
    assert missing["found"] is False

    publisher = _publisher(tmp_path)
    publisher.publish(_options(video))
    status = get_status(config, ledger, video=video)
    assert status["found"] is True
    assert status["upload"]["state"] == "PUBLISHED"
    assert len(status["attempts"]) == 1


def test_publish_container_expired_marks_failed(tmp_path: Path) -> None:
    video = _video(tmp_path)
    publisher = _publisher(tmp_path)
    fake = publisher.client
    assert isinstance(fake, FakeClient)
    fake.statuses = [{"status_code": "EXPIRED"}]
    with pytest.raises(PublishError) as excinfo:
        publisher.publish(_options(video))
    assert "EXPIRED" in str(excinfo.value)
    assert "--retry-failed" in str(excinfo.value)
    upload = publisher.ledger.get_upload(sha256_file(video))
    assert upload["state"] == "FAILED"
    assert fake.publish_calls == []
