"""Integration tests for run creation, CLI phases, and failure recovery."""
from __future__ import annotations

import copy
import hashlib
import json
import wave
from pathlib import Path

import pytest

import pipeline
from sse.rendering.renderer import RenderError
from sse.run import create_run, template_placeholders
from sse.validation.spec import validate_spec


def _replace_strings(value, transformations):
    if isinstance(value, str):
        for old, new in transformations:
            value = value.replace(old, new)
        return value
    if isinstance(value, list):
        return [_replace_strings(item, transformations) for item in value]
    if isinstance(value, dict):
        return {key: _replace_strings(item, transformations) for key, item in value.items()}
    return value


def _completed_spec(template_spec: dict) -> dict:
    spec = copy.deepcopy(template_spec)
    transformations = [
        ("<YYYY-MM-DD_video-id>", "2026-12-22_probe-build-001"),
        ("replace-before-build", "probe-build-001"),
        ("Replace with", "Designed"),
        ("replace with", "define"),
        ("(replace Gate 1/2 concept fields)", "(Gate 1/2 completed)"),
    ]
    spec = _replace_strings(spec, transformations)
    assert template_placeholders(spec) == []
    assert validate_spec(spec) == []
    return spec


def _sha(path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_new_run_rejects_template_and_creates_isolated_manifest(tmp_path, template_spec) -> None:
    template_path = tmp_path / "template.json"
    template_path.write_text(json.dumps(template_spec), encoding="utf-8")
    with pytest.raises(ValueError, match="placeholders"):
        create_run(template_path, runs_dir=tmp_path / "runs")

    spec = _completed_spec(template_spec)
    spec_path = tmp_path / "completed.json"
    spec_path.write_text(json.dumps(spec), encoding="utf-8")
    run_dir = create_run(spec_path, runs_dir=tmp_path / "runs")
    assert run_dir.name.endswith("_probe-build-001")
    for sub in ("baked", "frames", "audio", "previews", "previews/design", "exports",
                "contact-sheets", "qa"):
        assert (run_dir / sub).is_dir()
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "created"
    assert manifest["video_id"] == "probe-build-001"
    assert manifest["selected_seed"] is None
    assert manifest["spec"]["seed"] == 1
    assert manifest["provenance"]["packages"]["pymunk"] == "7.4.0"
    assert manifest["provenance"]["python_executable"]
    assert manifest["spec"]["sha256"] == _sha(run_dir / "spec.json")
    assert json.loads((run_dir / "spec.json").read_text()) == spec

    # Existing runs are never overwritten.
    with pytest.raises(FileExistsError):
        create_run(spec_path, runs_dir=tmp_path / "runs")


def test_cli_validate_and_doctor(tmp_path, template_spec, capsys) -> None:
    assert pipeline.main(["doctor"]) == 0
    doctor_report = json.loads(capsys.readouterr().out)
    assert doctor_report["passed"] is True
    spec_path = tmp_path / "spec.json"
    spec_path.write_text(json.dumps(template_spec), encoding="utf-8")
    assert pipeline.main(["validate", str(spec_path)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["valid"] is True and out["errors"] == []

    bad = dict(template_spec)
    bad["on_screen_text"] = True
    bad_path = tmp_path / "bad.json"
    bad_path.write_text(json.dumps(bad), encoding="utf-8")
    assert pipeline.main(["validate", str(bad_path)]) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["valid"] is False


def test_pipeline_cli_seed_search_bake_audio_and_failed_render_recovery(
    tmp_path, template_spec, capsys
) -> None:
    spec = _completed_spec(template_spec)
    spec_path = tmp_path / "completed.json"
    spec_path.write_text(json.dumps(spec), encoding="utf-8")
    runs_dir = tmp_path / "runs"

    assert pipeline.main(["new-run", str(spec_path), "--runs-dir", str(runs_dir)]) == 0
    created = json.loads(capsys.readouterr().out)
    run_dir = Path(created["run_dir"])
    assert run_dir.is_dir()

    # Seed search (bounded to seed 1 here for test speed) selects best valid seed.
    assert pipeline.main([
        "seed-search", "--run-dir", str(run_dir), "--seed-start", "1", "--seed-end", "1",
    ]) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["selected"]["seed"] == 1
    assert summary["selected"]["valid"] is True
    assert (run_dir / "seed-search.jsonl").exists()
    assert (run_dir / "selected-seed.json").exists()
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["selected_seed"] == 1

    # Bake the selected seed from the saved spec.
    assert pipeline.main(["bake", "--run-dir", str(run_dir)]) == 0
    bake_report = json.loads(capsys.readouterr().out)
    assert bake_report["seed"] == 1
    assert bake_report["frame_count"] > 0
    assert (run_dir / "events.jsonl").exists()
    assert (run_dir / "baked" / "bake.json").exists()
    assert (run_dir / "baked" / "frames.jsonl.gz").exists()
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "baked"
    assert manifest["hashes"]["state_hash"] == bake_report["state_hash"]
    assert manifest["hashes"]["event_log_sha256"] == bake_report["event_log_sha256"]

    # Event-driven audio includes the 0.4 s presentation fade at the end.
    assert pipeline.main(["audio", "--run-dir", str(run_dir)]) == 0
    audio_report = json.loads(capsys.readouterr().out)
    assert audio_report["sample_rate"] == 48000
    assert audio_report["channels"] == 2
    assert audio_report["duration_seconds"] == pytest.approx(
        bake_report["duration_seconds"] + 0.4, abs=1e-6
    )
    wav_path = run_dir / "audio" / "audio_master.wav"
    with wave.open(str(wav_path), "rb") as handle:
        assert handle.getframerate() == 48000
        assert handle.getnchannels() == 2
    event_map = json.loads((run_dir / "audio" / "audio_event_map.json").read_text())
    assert event_map["cues"]
    assert all(c["time_s"] <= audio_report["duration_seconds"] for c in event_map["cues"][:10])
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "audio_synthesized"

    # Failed render (no Gate 2 theme.py) must not corrupt selected simulation/bake.
    protected = [
        run_dir / "spec.json",
        run_dir / "events.jsonl",
        run_dir / "baked" / "bake.json",
        run_dir / "baked" / "frames.jsonl.gz",
        run_dir / "selected-seed.json",
        run_dir / "audio" / "audio_master.wav",
    ]
    before = {path: _sha(path) for path in protected}
    with pytest.raises(RenderError, match="theme module not found"):
        pipeline.main(["render", "--run-dir", str(run_dir), "--preview"])
    assert {path: _sha(path) for path in protected} == before
    manifest_after = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest_after["status"] == "audio_synthesized"
    assert manifest_after["selected_seed"] == 1
    assert manifest_after["hashes"]["state_hash"] == bake_report["state_hash"]
    assert manifest_after["hashes"]["event_log_sha256"] == bake_report["event_log_sha256"]
    # Bake remains loadable after the failed render attempt.
    from sse.bake.baker import load_bake

    meta, frames, events = load_bake(run_dir)
    assert meta["state_hash"] == bake_report["state_hash"]
    assert len(frames) == bake_report["frame_count"]
    assert len(events) == bake_report["event_count"]
    assert not (run_dir / "exports" / "probe-build-001-preview-video-only.mp4").exists()
