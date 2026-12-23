from __future__ import annotations

import pytest

from conftest import fake_probe
from youtube_uploader.config import load_config
from youtube_uploader.errors import DuplicateUploadError, YouTubeAPIError
from youtube_uploader.uploader import (
    PublishOptions, plan_publish, publish_video, resume_upload,
)


class FakeClient:
    def __init__(self, *, fail_first=None, processing="succeeded"):
        self.calls = []
        self.fail_first = fail_first
        self.processing = processing

    def insert_video(self, *, body, media_path, notify_subscribers=False,
                     session_uri=None, bytes_uploaded=0, on_progress=None):
        self.calls.append({
            "body": body, "notify": notify_subscribers,
            "session_uri": session_uri, "bytes_uploaded": bytes_uploaded,
        })
        if on_progress:
            on_progress("https://upload.example/session-1", 5)
        if self.fail_first is not None:
            exc, self.fail_first = self.fail_first, None
            raise exc
        if on_progress:
            on_progress("https://upload.example/session-1", 16)
        return {"id": "vid123"}

    def get_video_status(self, video_id):
        return {
            "found": True, "video_id": video_id,
            "privacy_status": "private", "upload_status": "processed",
            "processing_status": self.processing,
            "failure_reason": None, "rejection_reason": None,
        }

    def get_my_channel(self):
        return {"channel_id": "UC1", "channel_title": "twoballloop",
                "channel_handle": "@twoballloop"}


def _setup(tmp_path):
    config = load_config("twoballloop", root=tmp_path)
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"fake-video-bytes!")
    options = PublishOptions(
        title="One ball becomes many", description="story\n#Shorts",
        tags=["satisfying"], privacy="private",
    )
    return config, video, options


def test_publish_happy_path_and_duplicate_guard(tmp_path):
    config, video, options = _setup(tmp_path)
    client = FakeClient()
    result = publish_video(
        config, client, video, options,
        probe_runner=fake_probe(), sleep=lambda _: None,
    )
    assert result["ok"] and result["state"] == "READY"
    assert result["watch_url"] == "https://www.youtube.com/watch?v=vid123"
    body = client.calls[0]["body"]
    assert body["status"]["privacyStatus"] == "private"
    assert body["status"]["selfDeclaredMadeForKids"] is False
    assert body["status"]["containsSyntheticMedia"] is False
    assert client.calls[0]["notify"] is False
    # Same bytes again: returns existing receipt, no second insert.
    again = publish_video(
        config, client, video, options,
        probe_runner=fake_probe(), sleep=lambda _: None,
    )
    assert again["duplicate"] is True and len(client.calls) == 1


def test_publish_defaults_to_public_privacy(tmp_path):
    config, video, _options = _setup(tmp_path)
    options = PublishOptions(title="One ball becomes many")
    assert options.privacy == "public"
    client = FakeClient()
    result = publish_video(
        config, client, video, options,
        probe_runner=fake_probe(), sleep=lambda _: None,
    )
    assert result["ok"] and result["privacy"] == "public"
    assert client.calls[0]["body"]["status"]["privacyStatus"] == "public"


def test_ambiguous_timeout_blocks_republish_then_resume(tmp_path):
    config, video, options = _setup(tmp_path)
    client = FakeClient(fail_first=YouTubeAPIError(
        "timeout", ambiguous=True))
    with pytest.raises(YouTubeAPIError):
        publish_video(config, client, video, options,
                      probe_runner=fake_probe(), sleep=lambda _: None)
    # Blind republish is refused; resume reuses the stored session.
    with pytest.raises(DuplicateUploadError):
        publish_video(config, client, video, options,
                      probe_runner=fake_probe(), sleep=lambda _: None)
    result = resume_upload(
        config, client, video, probe_runner=fake_probe(),
        sleep=lambda _: None,
    )
    assert result["ok"] and result["video_id"] == "vid123"
    assert client.calls[-1]["session_uri"].endswith("session-1")


def test_dry_run_plan_writes_no_record(tmp_path):
    config, video, options = _setup(tmp_path)
    plan = plan_publish(config, video, options, probe_runner=fake_probe())
    assert plan["ok"] and plan["would_upload"] and plan["existing_record"] is None
    assert plan["request_body"]["status"]["privacyStatus"] == "private"
    plan2 = plan_publish(config, video, options, probe_runner=fake_probe())
    assert plan2["existing_record"] is None
