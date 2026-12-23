from __future__ import annotations

from pathlib import Path

from instagram_publisher.ledger import Ledger


def _prepare(ledger: Ledger, sha: str = "a" * 64) -> None:
    ledger.prepare_upload(
        sha,
        video_path="/tmp/video.mp4",
        video_size_bytes=300,
        caption="caption",
        cover_url=None,
        thumb_offset_ms=None,
        share_to_feed=True,
        reset_failed=False,
    )


def test_ledger_persists_states_and_attempt_history(tmp_path: Path) -> None:
    path = tmp_path / "state" / "uploads.sqlite3"
    ledger = Ledger(path)
    sha = "a" * 64
    _prepare(ledger, sha)
    assert ledger.get_upload(sha)["state"] == "NEW"

    ledger.record_container(
        sha,
        container_id="c1",
        upload_uri="https://rupload.facebook.com/x",
        response={"id": "c1", "uri": "https://rupload.facebook.com/x"},
    )
    assert ledger.get_upload(sha)["state"] == "CONTAINER_CREATED"
    assert ledger.get_upload(sha)["attempt_count"] == 1

    ledger.update_state(sha, "FILE_UPLOADED")
    ledger.update_state(sha, "PROCESSING")
    ledger.record_error(sha, "temporary error", code=1, terminal=False)
    assert ledger.get_upload(sha)["state"] == "PROCESSING"
    assert ledger.get_upload(sha)["last_error"] == "temporary error"

    ledger.record_error(sha, "expired", code=2, terminal=True)
    assert ledger.get_upload(sha)["state"] == "FAILED"
    assert ledger.get_attempts(sha)[-1]["state"] == "FAILED"

    ledger.prepare_upload(
        sha,
        video_path="/tmp/video.mp4",
        video_size_bytes=300,
        caption="new caption",
        cover_url=None,
        thumb_offset_ms=None,
        share_to_feed=True,
        reset_failed=True,
    )
    reset = ledger.get_upload(sha)
    assert reset["state"] == "NEW"
    assert reset["container_id"] is None
    assert reset["caption"] == "new caption"
    assert reset["attempt_count"] == 1

    ledger.record_container(
        sha,
        container_id="c2",
        upload_uri="https://rupload.facebook.com/y",
    )
    ledger.update_state(sha, "READY_TO_PUBLISH")
    ledger.record_published(
        sha,
        media_id="m1",
        permalink="https://instagram.com/p/x",
        thumbnail_url="https://cdn/x.jpg",
    )
    published = ledger.get_upload(sha)
    assert published["state"] == "PUBLISHED"
    assert published["media_id"] == "m1"
    assert published["permalink"] == "https://instagram.com/p/x"
    assert published["thumbnail_url"] == "https://cdn/x.jpg"
    assert published["attempt_count"] == 2

    attempts = ledger.get_attempts(sha)
    assert [attempt["attempt_no"] for attempt in attempts] == [1, 2]
    assert attempts[-1]["state"] == "PUBLISHED"

    reopened = Ledger(path)
    assert reopened.get_upload(sha)["media_id"] == "m1"
    assert len(reopened.list_uploads()) == 1


def test_ledger_redacts_secrets_in_errors_and_responses(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "state.sqlite3")
    sha = "b" * 64
    _prepare(ledger, sha)
    ledger.record_container(
        sha,
        container_id="c1",
        upload_uri="https://rupload.facebook.com/x",
        response={"id": "c1", "debug": "token-123"},
        secrets=("token-123",),
    )
    ledger.record_error(
        sha,
        "failed with token-123 and access_token=token-123",
        terminal=False,
        secrets=("token-123",),
    )
    ledger.record_attempt_response(
        sha,
        {"error": "token-123"},
        secrets=("token-123",),
    )
    attempts = ledger.get_attempts(sha)
    assert "token-123" not in ledger.get_upload(sha)["last_error"]
    assert "token-123" not in attempts[-1]["error"]
    assert "token-123" not in attempts[-1]["response_json"]


def test_ledger_read_only_missing_file_does_not_create(tmp_path: Path) -> None:
    path = tmp_path / "missing" / "state.sqlite3"
    ledger = Ledger(path, read_only=True)
    assert ledger.get_upload("c" * 64) is None
    assert ledger.list_uploads() == []
    assert ledger.get_attempts("c" * 64) == []
    assert not path.exists()
