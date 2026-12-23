from __future__ import annotations

import pytest

from conftest import fake_probe
from youtube_uploader.errors import ValidationError
from youtube_uploader.validate import validate_metadata, validate_video


def _video(tmp_path):
    path = tmp_path / "clip.mp4"
    path.write_bytes(b"fake-video-bytes")
    return path


def test_vertical_short_is_eligible(tmp_path):
    report = validate_video(_video(tmp_path), probe_runner=fake_probe())
    assert report["ok"] and report["shorts_eligible"]
    assert report["orientation"] == "vertical"
    assert len(report["sha256"]) == 64


def test_landscape_warns_not_shorts(tmp_path):
    report = validate_video(
        _video(tmp_path), probe_runner=fake_probe(1920, 1080)
    )
    assert report["ok"] and not report["shorts_eligible"]
    assert any("Shorts" in w for w in report["warnings"])
    strict = validate_video(
        _video(tmp_path), probe_runner=fake_probe(1920, 1080), strict=True
    )
    assert not strict["ok"]


def test_over_three_minutes_not_shorts(tmp_path):
    report = validate_video(
        _video(tmp_path), probe_runner=fake_probe(duration=181)
    )
    assert not report["shorts_eligible"]


def test_missing_and_empty_file(tmp_path):
    with pytest.raises(ValidationError):
        validate_video(tmp_path / "nope.mp4", probe_runner=fake_probe())
    empty = tmp_path / "empty.mp4"
    empty.write_bytes(b"")
    with pytest.raises(ValidationError):
        validate_video(empty, probe_runner=fake_probe())


def test_metadata_limits_and_default_public_privacy():
    ok = validate_metadata(
        title="Ball split", description="story #Shorts",
        tags=["satisfying", "ball physics"], privacy="private",
    )
    assert ok["ok"] and ok["tags"] == ["satisfying", "ball physics"]
    assert not validate_metadata(
        title="x" * 101, description="", privacy="private")["ok"]
    assert not validate_metadata(
        title="t", description="x" * 5001, privacy="private")["ok"]
    assert not validate_metadata(
        title="t", description="", tags=["x" * 501],
        privacy="private")["ok"]
    # Privacy omitted defaults to public (visible to everyone);
    # explicit private/unlisted overrides still work.
    defaulted = validate_metadata(title="t", description="")
    assert defaulted["ok"] and defaulted["privacy"] == "public"
    assert validate_metadata(
        title="t", description="", privacy=None)["privacy"] == "public"
    assert validate_metadata(
        title="t", description="", privacy="unlisted")["privacy"] == "unlisted"
    assert not validate_metadata(
        title="t", description="", privacy="friends")["ok"]
