from __future__ import annotations

import pytest

from youtube_uploader.config import load_config, validate_profile_name
from youtube_uploader.errors import ConfigError
from youtube_uploader.ledger import Ledger


def test_profile_paths(tmp_path):
    config = load_config("twoballloop", root=tmp_path)
    assert config.client_secrets_path == (
        tmp_path / "profiles" / "twoballloop" / "client_secrets.json"
    )
    assert config.token_path == (
        tmp_path / "profiles" / "twoballloop" / "token.json"
    )
    assert config.ledger_path == tmp_path / "state" / "twoballloop.sqlite3"
    default = load_config(None, root=tmp_path)
    assert default.ledger_path == tmp_path / "state" / "uploads.sqlite3"


def test_profile_name_normalization_and_rejection():
    assert validate_profile_name("@TwoBallLoop") == "twoballloop"
    assert validate_profile_name(None) == ""
    with pytest.raises(ConfigError):
        validate_profile_name("../escape")


def test_ledger_roundtrip_hides_session_uri(tmp_path):
    with Ledger(tmp_path / "state" / "x.sqlite3") as ledger:
        record = ledger.create(
            sha256="a" * 64, file_path="/tmp/clip.mp4", file_size=10,
            title="t", description="d", tags=["one"], category_id="24",
            privacy="private", made_for_kids=False,
            contains_synthetic_media=False, notify_subscribers=False,
        )
        assert record["state"] == "NEW" and record["tags"] == ["one"]
        ledger.update(
            "a" * 64, state="SESSION_CREATED",
            session_uri="https://upload.example/secret-session",
        )
        fetched = ledger.get("a" * 64)
        assert fetched["has_session_uri"] is True
        assert "session_uri" not in fetched
        assert ledger.get_session_uri("a" * 64).endswith("secret-session")
        assert len(ledger.list()) == 1
