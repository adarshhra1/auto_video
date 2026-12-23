from __future__ import annotations

from pathlib import Path

import pytest

from instagram_publisher.config import (
    ConfigError,
    load_config,
    load_environment,
    parse_dotenv_text,
    redact_secrets,
)


def test_parse_dotenv_text_supports_quotes_comments_and_export() -> None:
    parsed = parse_dotenv_text(
        """
        # comment
        META_IG_USER_ID=1784
        export META_PAGE_ACCESS_TOKEN="token with spaces"
        META_APP_SECRET='abc#123'
        META_GRAPH_API_VERSION=v27.0 # trailing comment
        INVALID LINE
        """
    )
    assert parsed["META_IG_USER_ID"] == "1784"
    assert parsed["META_PAGE_ACCESS_TOKEN"] == "token with spaces"
    assert parsed["META_APP_SECRET"] == "abc#123"
    assert parsed["META_GRAPH_API_VERSION"] == "v27.0"


def test_load_environment_env_overrides_file(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "META_IG_USER_ID=from-file\nMETA_PAGE_ACCESS_TOKEN=file-token\n",
        encoding="utf-8",
    )
    values = load_environment(
        env_file,
        environ={
            "META_IG_USER_ID": "from-env",
            "META_PAGE_ACCESS_TOKEN": "",
        },
    )
    assert values["META_IG_USER_ID"] == "from-env"
    assert values["META_PAGE_ACCESS_TOKEN"] == ""


def test_load_config_requires_credentials_and_supports_legacy(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("META_GRAPH_API_VERSION=v27.0\n", encoding="utf-8")
    with pytest.raises(ConfigError) as excinfo:
        load_config(env_file)
    assert "META_IG_USER_ID" in str(excinfo.value)
    assert "META_PAGE_ACCESS_TOKEN" in str(excinfo.value)

    legacy = tmp_path / "legacy.env"
    legacy.write_text(
        "INSTAGRAM_USER_ID=123\nINSTAGRAM_ACCESS_TOKEN=legacy-token\n",
        encoding="utf-8",
    )
    config = load_config(legacy)
    assert config.ig_user_id == "123"
    assert config.page_access_token == "legacy-token"
    assert config.upload_access_token == "legacy-token"


def test_load_config_rejects_bad_api_version(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "META_GRAPH_API_VERSION=vNext\n"
        "META_IG_USER_ID=123\n"
        "META_PAGE_ACCESS_TOKEN=token\n",
        encoding="utf-8",
    )
    with pytest.raises(ConfigError):
        load_config(env_file)


def test_redact_secrets_removes_values_and_query_parameters() -> None:
    text = (
        "failed for token-123 at https://graph.facebook.com/v27.0/x"
        "?access_token=token-123&fields=id and input_token=other-secret"
    )
    cleaned = redact_secrets(text, ("token-123", "other-secret"))
    assert "token-123" not in cleaned
    assert "other-secret" not in cleaned
    assert "access_token=[REDACTED]" in cleaned
    assert "input_token=[REDACTED]" in cleaned


def test_profile_env_and_ledger_paths(tmp_path: Path, monkeypatch) -> None:
    from instagram_publisher import config as config_module

    profiles = tmp_path / "profiles"
    profiles.mkdir()
    (profiles / "twoballloop.env").write_text(
        "META_IG_USER_ID=111\nMETA_IG_USERNAME=twoballloop\nMETA_PAGE_ACCESS_TOKEN=page-token\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(config_module, "PROFILES_DIR", profiles)
    monkeypatch.setattr(config_module, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(config_module, "PUBLISHER_ROOT", tmp_path)
    config = load_config(profile="@TwoBallLoop", environ={})
    assert config.profile == "twoballloop"
    assert config.ig_username == "twoballloop"
    assert config.ledger_path.name == "twoballloop.sqlite3"
    with pytest.raises(ConfigError):
        load_config(profile="../escape", environ={})
