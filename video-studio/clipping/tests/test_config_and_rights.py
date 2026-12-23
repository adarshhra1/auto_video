"""Config contract, secret handling/redaction, and fail-closed rights ledger."""
from __future__ import annotations

import json
import os
import stat
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from clipper.config import Config, load_config, load_secrets, redact
from clipper.rights import (
    evaluate_rights,
    require_acquisition_rights,
    require_derivative_rights,
    revoke_source,
)


def test_default_config_matches_section_11_contract(config: Config) -> None:
    assert config.trigger_mode == "manual"
    assert config.platforms == ["twitch"]
    assert config.max_live_run_hours == 2.0
    assert config.max_concurrent_live_captures == 2
    assert config.max_vod_source_hours_per_run == 4.0
    assert config.vod_lookback_hours == 24
    assert config.vod_type == "archive"
    assert config.max_candidates_total == 100
    assert config.max_candidates_per_source == 10
    assert config.score_version == "balanced-v0.2"
    assert config.llm_enabled is False
    assert config.hosted_ai_enabled is False
    assert config.publishing_enabled is False
    assert config.review_bind_host == "127.0.0.1"
    assert len(config.config_hash()) == 64
    assert config.config_hash() == load_config().config_hash()


def test_retired_and_unknown_config_keys_rejected(tmp_path: Path) -> None:
    cfg_dir = tmp_path / "config"
    cfg_dir.mkdir()
    base = yaml.safe_load((Path(__file__).resolve().parents[1] / "config" / "default.yaml").read_text())
    for retired in ("max_run_hours", "live_capture_max_hours", "vod_source_hours_per_run"):
        bad = dict(base)
        bad[retired] = 2
        (cfg_dir / "default.yaml").write_text(yaml.safe_load(yaml.safe_dump(bad)) and yaml.safe_dump(bad))
        with pytest.raises(ValueError, match="retired"):
            load_config(cfg_dir, cfg_dir / "missing.yaml")
    bad = dict(base)
    bad["surprise_key"] = 1
    (cfg_dir / "default.yaml").write_text(yaml.safe_dump(bad))
    with pytest.raises(ValidationError):
        load_config(cfg_dir, cfg_dir / "missing.yaml")


def test_invariant_fail_closed_values() -> None:
    for overrides in (
        {"platforms": ["youtube"]},
        {"trigger_mode": "scheduled"},
        {"publishing_enabled": True},
        {"llm_enabled": True},
        {"hosted_ai_enabled": True},
        {"review_bind_host": "0.0.0.0"},
        {"max_live_run_hours": 3},
        {"max_concurrent_live_captures": 3},
        {"capture_fps": 120},
        {"max_candidates_total": 101},
        {"candidate_target_max_seconds": 200},
    ):
        with pytest.raises(ValidationError):
            Config.model_validate(overrides)
    cfg = Config()
    assert cfg.score_version == "balanced-v0.2"
    assert cfg.export.width == 1080 and cfg.export.height == 1920


def test_secrets_file_permissions_env_and_redaction(tmp_path: Path) -> None:
    secrets_file = tmp_path / "secrets.env"
    secrets_file.write_text("TWITCH_CLIENT_ID=file-id\nTWITCH_CLIENT_SECRET=supersecret123\n")
    secrets_file.chmod(0o600)
    secrets = load_secrets({"CLIPPER_SECRETS_FILE": str(secrets_file), "TWITCH_USER_ACCESS_TOKEN": "tok-abcdef"})
    assert secrets["TWITCH_CLIENT_ID"] == "file-id"
    assert secrets["TWITCH_USER_ACCESS_TOKEN"] == "tok-abcdef"

    secrets_file.chmod(0o644)
    with pytest.raises(ValueError, match="not be group/world readable"):
        load_secrets({"CLIPPER_SECRETS_FILE": str(secrets_file)})

    payload = {
        "client_secret": "supersecret123",
        "Authorization": "Bearer tok-abcdef",
        "nested": {"note": "value supersecret123 leaked", "count": 2},
        "safe": "ok",
    }
    cleaned = redact(payload, secrets)
    text = json.dumps(cleaned)
    assert "supersecret123" not in text
    assert "tok-abcdef" not in text
    assert cleaned["safe"] == "ok"
    assert cleaned["nested"]["count"] == 2


def test_rights_fail_closed_matrix() -> None:
    assert not evaluate_rights({"source_id": "1"}).allowed
    assert not evaluate_rights({"source_id": "1", "rights_status": "denied"}).allowed
    assert not evaluate_rights({"source_id": "1", "rights_status": "expired"}).allowed
    assert not evaluate_rights({"source_id": "1", "rights_status": "revoked"}).allowed
    assert not evaluate_rights({"source_id": "1", "rights_status": "allowed"}).allowed  # no basis
    allowed = evaluate_rights(
        {"source_id": "1", "rights_status": "allowed", "rights_permission": "self_owned"}
    )
    assert allowed.allowed and not allowed.cleared_for_publication
    policy_allowed = evaluate_rights(
        {"source_id": "2", "rights_status": "allowed"}, {"allow_public_discovery": True}
    )
    assert policy_allowed.allowed
    policy_default = evaluate_rights(
        {"source_id": "2b", "rights_status": "unknown"},
        {"default_source_rights": "allowed", "allow_public_discovery": True},
    )
    assert policy_default.allowed
    assert not evaluate_rights(
        {"source_id": "2c", "rights_status": "denied"},
        {"default_source_rights": "allowed", "allow_public_discovery": True},
    ).allowed
    revoked = evaluate_rights(
        {"source_id": "3", "rights_status": "allowed", "rights_permission": "self_owned"},
        {"revoked_source_ids": ["3"]},
    )
    assert not revoked.allowed and revoked.status == "revoked"

    with pytest.raises(PermissionError):
        require_acquisition_rights({"source_id": "x", "rights_status": "unknown"})
    derivative = require_derivative_rights(
        {"source_id": "1", "rights_status": "allowed", "rights_permission": "explicit_creator_permission"},
        "render",
    )
    assert derivative.allowed and derivative.cleared_for_publication is False
    assert revoke_source({"rights_status": "allowed"})["rights_status"] == "revoked"
