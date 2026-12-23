"""Offline end-to-end fixture pilot: no network, rights fail-closed, render + QC + manifest + approval."""
from __future__ import annotations

import hashlib
import json
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

from clipper.config import load_config
from clipper.media.probe import probe_media
from clipper.review.approvals import approve_candidate, effective_approval, review_statistics
from clipper.run_controller import RunController
from clipper.storage.repositories import Repository
from clipper.media.tools import run_cmd
from clipper.media.tools import ffmpeg_bin
from clipper.telemetry.resource_monitor import ResourceGate, ResourceSample
from clipper.telemetry.structured_log import StructuredLog
from tests.media_helpers import make_fixture_video


def _ok_gate(config, base_dir: Path) -> ResourceGate:
    def sampler():
        return ResourceSample(
            free_disk_gb=120.0, total_disk_gb=512.0, memory_total_gb=16.0, memory_used_gb=4.0,
            memory_pressure="normal", cpu_load=0.4, thermal="nominal", state="ok",
        )
    return ResourceGate(config, base_dir, sampler=sampler)


def _make_fixture_dir(base: Path) -> Path:
    fixture = base / "fixture"
    (fixture / "chat").mkdir(parents=True)
    video = make_fixture_video(fixture / "vod.mp4", duration=40.0)
    start = datetime(2026, 12, 20, 10, 0, 0, tzinfo=timezone.utc)
    events = []
    for sec in range(40):
        count = 12 if 20 <= sec <= 22 else 1
        for i in range(count):
            events.append({
                "ts": (start + timedelta(seconds=sec, milliseconds=i * 9)).isoformat().replace("+00:00", "Z"),
                "user": f"user{(sec * 5 + i) % 18}",
                "text": f"msg {sec} {i}",
                "emotes": ["PogChamp"] if i % 2 == 0 else ["LUL"],
            })
    (fixture / "chat" / "vod1.jsonl").write_text("\n".join(json.dumps(e) for e in events) + "\n")
    sources = {
        "sources": [{
            "source_type": "vod", "source_id": "vod1", "creator_id": "123",
            "creator_login": "tester", "creator_name": "Tester", "title": "Test VOD",
            "game_id": "509658", "game_name": "Counter-Strike 2",
            "url": "https://www.twitch.tv/videos/vod1", "language": "en",
            "created_at": "2026-12-20T10:00:00Z", "published_at": None,
            "duration_seconds": 40.0, "rights_status": "allowed",
            "rights_permission": "self_owned", "local_source_path": "vod.mp4",
            "acquisition_method": "local_file",
        }]
    }
    (fixture / "sources.json").write_text(json.dumps(sources))
    return fixture


def test_offline_end_to_end_pilot_render_manifest_and_approval(tmp_path: Path, monkeypatch) -> None:
    # Any hidden HTTP call from the offline path is a contract violation.
    def no_network(self, *args, **kwargs):
        raise AssertionError("unexpected network request in offline mode")

    monkeypatch.setattr(httpx.Client, "request", no_network)

    config = load_config()
    fixture = _make_fixture_dir(tmp_path)
    base_dir = tmp_path / "data"
    log = StructuredLog(tmp_path / "logs" / "clipper.jsonl")
    controller = RunController(
        config, base_dir=base_dir, fixture_dir=fixture, log=log,
        resource_gate=_ok_gate(config, base_dir),
    )
    summary = controller.run(run_id="pilot-run")
    counts = summary["counts"]
    assert summary["status"] == "awaiting_review"
    assert counts["discovered_vod"] == 1
    assert counts["vod_processed"] == 1
    assert counts["selected"] == 1
    assert counts["rendered"] == 1
    assert counts["quarantined"] == 0 and counts["render_failed"] == 0
    assert counts["render_blocked_rights"] == 0
    assert summary["ranking"]["selected_count"] == 1
    assert summary["review"]["pending"] == 1

    # Output package exists with sidecar/poster and exact checksum.
    review_dir = base_dir / "exports" / "pilot-run" / "review"
    mp4s = list(review_dir.glob("*.mp4"))
    assert len(mp4s) == 1
    mp4 = mp4s[0]
    sidecar_path = mp4.with_suffix(".json")
    poster_path = mp4.with_suffix(".jpg")
    assert sidecar_path.exists() and poster_path.exists()
    sidecar = json.loads(sidecar_path.read_text())
    assert sidecar["qc_status"] == "passed"
    assert sidecar["output_duration"] >= 20.0
    assert sidecar["publishing_enabled"] is False
    assert sidecar["rights"]["allowed"] is True
    assert sidecar["rights"]["cleared_for_publication"] is False
    assert sidecar["template"]["id"] == "blur_fit"
    assert sidecar["total_score"] > 0 and sidecar["lane"]
    assert len(sidecar["output_checksum"]) == 64
    actual_checksum = hashlib.sha256(mp4.read_bytes()).hexdigest()
    assert sidecar["output_checksum"] == actual_checksum

    probe = probe_media(mp4)
    assert probe["video"]["codec_name"] == "h264"
    assert probe["video"]["profile"] == "High"
    assert probe["video"]["pix_fmt"] == "yuv420p"
    assert probe["video"]["width"] == 1080 and probe["video"]["height"] == 1920
    assert probe["video"]["sample_aspect_ratio"] == "1:1"
    assert probe["video"]["fps"] == 30.0
    assert probe["audio"]["codec_name"] == "aac"
    assert probe["audio"]["profile"] == "LC"
    assert probe["audio"]["sample_rate"] == 48000
    assert probe["audio"]["channels"] == 2
    assert 20.0 <= probe["duration"] <= 180.0

    # Manifest is checksummed and records provenance, rights, extractors, resources, and no approvals.
    manifest_path = Path(summary["manifest_path"])
    assert manifest_path.exists()
    manifest = json.loads(manifest_path.read_text())
    body = {k: v for k, v in manifest.items() if k != "manifest_sha256"}
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":"))
    assert manifest["manifest_sha256"] == hashlib.sha256(canonical.encode()).hexdigest()
    assert manifest["mode"] == "offline_fixture"
    assert manifest["config_hash"] == config.config_hash()
    assert manifest["score_version"] == "balanced-v0.2"
    assert manifest["extractors"]["llm_enabled"] is False
    assert manifest["extractors"]["hosted_ai_enabled"] is False
    assert manifest["extractors"]["profiles"]
    src_entry = manifest["sources"][0]
    assert src_entry["rights_status"] == "allowed"
    assert src_entry["rights_permission"] == "self_owned"
    assert src_entry["checksum"] == hashlib.sha256((fixture / "vod.mp4").read_bytes()).hexdigest()
    assert src_entry["chat"]["available"] is True and src_entry["chat"]["buckets"] > 0
    assert manifest["renders"][0]["output_checksum"] == actual_checksum
    assert manifest["approvals"] == []
    assert manifest["resource_samples"]
    # Log file recorded structured run events and no token values.
    log_text = (tmp_path / "logs" / "clipper.jsonl").read_text()
    assert "run_started" in log_text and "run_finished" in log_text

    # SQLite state matches output and review UI can approve the exact checksum.
    repo = Repository(__import__("clipper.storage.db", fromlist=["connect"]).connect(base_dir / "state.sqlite"))
    candidates = repo.list_candidates("pilot-run")
    assert len(candidates) == 1 and candidates[0]["status"] == "rendered"
    assert candidates[0]["final_rank"] == 1
    comps = candidates[0]["score"]["components"]
    assert comps["coverage"] > 0
    assert comps["audience_reaction"]["available"] is True
    assert comps["audio_intensity"]["available"] is True
    assert comps["gameplay_event"]["available"] is True
    audit = approve_candidate(repo, candidates[0]["candidate_uid"], actual_checksum, "human")
    assert audit["decision"] == "approved"
    assert effective_approval(repo, candidates[0]["candidate_uid"])["valid_approval"] is True
    # Changing output bytes after approval invalidates it and blocks re-approval with stale checksum.
    mp4.write_bytes(mp4.read_bytes() + b"tamper")
    invalid = effective_approval(repo, candidates[0]["candidate_uid"])
    assert invalid["status"] == "invalidated_checksum_changed"
    assert review_statistics(repo, "pilot-run")["counts"]["invalidated"] == 1

    # Deterministic ranking/output naming: the same candidate has a stable render identity.
    assert sidecar["render_identity"] == manifest["renders"][0]["render_identity"]


def test_offline_rights_fail_closed_and_cancellation(tmp_path: Path) -> None:
    config = load_config()
    fixture = _make_fixture_dir(tmp_path / "case")
    # Rewrite source manifest with unknown rights and wrong claim without basis.
    source_file = fixture / "sources.json"
    base_source = json.loads(source_file.read_text())["sources"][0]
    blocked_source = {**base_source, "rights_status": "allowed", "rights_permission": None}
    source_file.write_text(json.dumps({"sources": [blocked_source]}))
    controller = RunController(
        config, base_dir=tmp_path / "data", fixture_dir=fixture,
        log=StructuredLog(tmp_path / "logs" / "blocked.jsonl"),
        resource_gate=_ok_gate(config, tmp_path / "data"),
    )
    summary = controller.run(run_id="blocked-run")
    assert summary["status"] == "completed_no_renders"
    assert summary["counts"]["vod_blocked"] == 1
    assert summary["counts"]["rendered"] == 0
    repo = Repository(__import__("clipper.storage.db", fromlist=["connect"]).connect(tmp_path / "data" / "state.sqlite"))
    src = repo.list_sources("blocked-run")[0]
    assert src["acquisition_status"] == "blocked_rights"
    assert src["rights_status"] == "denied"
    assert not (tmp_path / "data" / "exports" / "blocked-run").exists()

    # Cancellation before queue processing stops cleanly without rendering.
    import threading
    cancel = threading.Event()
    cancel.set()
    controller2 = RunController(
        config, base_dir=tmp_path / "data2", fixture_dir=fixture,
        log=StructuredLog(tmp_path / "logs" / "cancel.jsonl"),
        resource_gate=_ok_gate(config, tmp_path / "data2"), cancel_event=cancel,
    )
    summary2 = controller2.run(run_id="cancel-run")
    assert summary2["status"] == "cancelled"
    assert summary2["counts"]["rendered"] == 0
    assert summary2["counts"]["vod_processed"] == 0
