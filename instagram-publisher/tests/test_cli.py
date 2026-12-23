from __future__ import annotations

import json
from pathlib import Path

from instagram_publisher.cli import main


def test_doctor_outputs_redacted_config_and_does_not_print_tokens(
    tmp_path: Path, capsys
) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "META_APP_ID=app-id\n"
        "META_APP_SECRET=super-secret-value\n"
        "META_PAGE_ID=page-1\n"
        "META_IG_USER_ID=1784\n"
        "META_PAGE_ACCESS_TOKEN=page-token-value\n",
        encoding="utf-8",
    )
    ffprobe = Path(__file__).resolve().parents[2] / ".venv" / "bin" / "ffprobe"
    exit_code = main(
        [
            "doctor",
            "--env-file",
            str(env_file),
            "--ffprobe",
            str(ffprobe),
        ]
    )
    output = capsys.readouterr().out
    report = json.loads(output)
    assert exit_code == 0
    assert report["ok"] is True
    assert report["config"]["present"]["META_PAGE_ACCESS_TOKEN"] is True
    assert "super-secret-value" not in output
    assert "page-token-value" not in output


def test_validate_cli_uses_validation_and_returns_nonzero_on_error(
    tmp_path: Path, capsys, monkeypatch
) -> None:
    video = tmp_path / "reel.mp4"
    video.write_bytes(b"not-a-real-video")
    from instagram_publisher import cli

    monkeypatch.setattr(
        cli,
        "validate_video",
        lambda *a, **k: {
            "ok": False,
            "errors": ["bad video"],
            "warnings": [],
            "info": {},
        },
    )
    exit_code = main(["validate", "--video", str(video), "--caption", "ok"])
    report = json.loads(capsys.readouterr().out)
    assert exit_code == 1
    assert report["ok"] is False
    assert "bad video" in report["video"]["errors"][0]
