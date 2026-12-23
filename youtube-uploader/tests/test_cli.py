from __future__ import annotations

import json

from youtube_uploader import cli
from youtube_uploader.config import load_config


def test_doctor_offline_reports_missing_secrets(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(
        cli, "load_config",
        lambda profile=None, ffprobe_path=None: load_config(
            profile, root=tmp_path),
    )
    code = cli.main(["doctor", "--profile", "twoballloop"])
    out = json.loads(capsys.readouterr().out)
    assert code == 1 and out["ok"] is False
    assert out["client_secrets_present"] is False
    assert out["profile"] == "twoballloop"
    assert any("youtube.upload" in s for s in out["scopes"])


def test_list_empty_ledger(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(
        cli, "load_config",
        lambda profile=None, ffprobe_path=None: load_config(
            profile, root=tmp_path),
    )
    assert cli.main(["list", "--profile", "twoballloop"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["uploads"] == []
