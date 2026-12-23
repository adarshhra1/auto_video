from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import requests

from instagram_publisher.config import MetaConfig
from instagram_publisher.errors import GraphAPIError
from instagram_publisher.graph_api import GraphClient, IS_AI_GENERATED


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


class FakeResponse:
    def __init__(
        self,
        status_code: int,
        payload: Any = None,
        *,
        text: str | None = None,
        headers: dict[str, str] | None = None,
    ):
        self.status_code = status_code
        self._payload = payload
        self.text = text if text is not None else (str(payload) if payload is not None else "")
        self.headers = headers or {}

    def json(self) -> Any:
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


class FakeSession:
    def __init__(self, responses: list[Any] | None = None):
        self.responses = list(responses or [])
        self.requests: list[dict[str, Any]] = []
        self.posts: list[dict[str, Any]] = []

    def request(self, method: str, url: str, **kwargs: Any) -> Any:
        self.requests.append({"method": method, "url": url, **kwargs})
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    def post(self, url: str, **kwargs: Any) -> Any:
        recorded = {"url": url, **kwargs}
        data = kwargs.get("data")
        if hasattr(data, "read"):
            recorded["data_bytes"] = data.read()
        self.posts.append(recorded)
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def test_create_reel_container_payload_and_is_ai_generated(tmp_path: Path) -> None:
    session = FakeSession(
        [
            FakeResponse(
                200,
                {
                    "id": "container-1",
                    "uri": "https://rupload.facebook.com/video-upload/v27.0/container-1",
                },
            )
        ]
    )
    client = GraphClient(_config(tmp_path), session=session)
    response = client.create_reel_container(
        caption="hello #tag",
        share_to_feed=False,
        cover_url="https://example.com/cover.jpg",
        thumb_offset_ms=1500,
    )
    assert response["id"] == "container-1"
    request = session.requests[0]
    assert request["method"] == "POST"
    assert request["url"].endswith("/v27.0/1784/media")
    assert request["data"]["media_type"] == "REELS"
    assert request["data"]["upload_type"] == "resumable"
    assert request["data"]["caption"] == "hello #tag"
    assert request["data"]["is_ai_generated"] == "false"
    assert IS_AI_GENERATED == "false"
    assert request["data"]["share_to_feed"] == "false"
    assert request["data"]["cover_url"] == "https://example.com/cover.jpg"
    assert request["data"]["thumb_offset"] == "1500"
    assert request["data"]["access_token"] == "page-token-secret"


def test_upload_video_streams_from_offset_with_required_headers(tmp_path: Path) -> None:
    video = tmp_path / "video.mp4"
    video.write_bytes(b"0123456789")
    session = FakeSession([FakeResponse(200, {"success": True})])
    client = GraphClient(_config(tmp_path), session=session)
    result = client.upload_video(
        "https://rupload.facebook.com/video-upload/v27.0/container-1",
        video_path=video,
        offset=4,
        file_size=10,
    )
    assert result["success"] is True
    post = session.posts[0]
    assert post["headers"]["Authorization"] == "OAuth upload-token-secret"
    assert post["headers"]["offset"] == "4"
    assert post["headers"]["file_size"] == "10"
    assert post["headers"]["Content-Length"] == "6"
    assert post["data_bytes"] == b"456789"


def test_transient_graph_error_retries_with_backoff(tmp_path: Path) -> None:
    sleeps: list[float] = []
    session = FakeSession(
        [
            FakeResponse(500, {"error": {"message": "temporary", "code": 2}}),
            FakeResponse(200, {"id": "1784", "username": "test"}),
        ]
    )
    client = GraphClient(
        _config(tmp_path),
        session=session,
        sleep=sleeps.append,
        max_retries=2,
    )
    result = client.get_ig_account()
    assert result["username"] == "test"
    assert len(session.requests) == 2
    assert sleeps == [1.0]


def test_publish_reel_does_not_retry_timeout(tmp_path: Path) -> None:
    session = FakeSession([requests.Timeout("timed out")])
    client = GraphClient(_config(tmp_path), session=session)
    with pytest.raises(GraphAPIError) as excinfo:
        client.publish_reel("container-1")
    assert excinfo.value.transient is True
    assert len(session.requests) == 1


def test_graph_errors_redact_tokens(tmp_path: Path) -> None:
    session = FakeSession(
        [
            FakeResponse(
                400,
                {
                    "error": {
                        "message": "bad token page-token-secret and upload-token-secret",
                        "code": 190,
                        "error_subcode": 463,
                    }
                },
            )
        ]
    )
    client = GraphClient(_config(tmp_path), session=session)
    with pytest.raises(GraphAPIError) as excinfo:
        client.get_ig_account()
    message = str(excinfo.value)
    assert "page-token-secret" not in message
    assert "upload-token-secret" not in message
    assert "code=190" in message
    assert excinfo.value.reauth_required is True


def test_uploaded_bytes_from_status_variants() -> None:
    assert (
        GraphClient.uploaded_bytes_from_status(
            {"video_status": {"uploading_phase": {"bytes_transfered": 12}}}
        )
        == 12
    )
    assert (
        GraphClient.uploaded_bytes_from_status(
            {"video_status": {"uploading_phase": {"bytes_transferred": 34}}}
        )
        == 34
    )
    assert GraphClient.uploaded_bytes_from_status({}) == 0


def test_throttled_buc_error_80002_is_not_retried(tmp_path: Path) -> None:
    session = FakeSession(
        [
            FakeResponse(
                400,
                {
                    "error": {
                        "message": "Business Use Case rate limit reached",
                        "code": 80002,
                    }
                },
            )
        ]
    )
    client = GraphClient(_config(tmp_path), session=session, max_retries=3)
    with pytest.raises(GraphAPIError) as excinfo:
        client.get_publishing_limit()
    assert excinfo.value.throttled is True
    assert excinfo.value.retryable is False
    assert "rate limit" in str(excinfo.value).lower()
    assert len(session.requests) == 1
