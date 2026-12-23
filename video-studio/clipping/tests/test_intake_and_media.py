"""Intake adapters/buffer/budget/live-capture bounds and media feature/template/render contracts."""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

import pytest

from clipper.config import load_config
from clipper.intake.live_capture import (
    LiveCaptureManager,
    LocalFileLiveAdapter,
    StreamlinkLiveAdapter,
)
from clipper.intake.segment_buffer import SegmentBuffer, SegmentBufferError
from clipper.intake.vod_acquisition import (
    CommandVodAdapter,
    LocalFileVodAdapter,
    UnsupportedAcquisition,
    VodBudget,
    process_vod,
)
from clipper.media.audio_features import audio_peaks, extract_audio_features
from clipper.media.crop import TemplateError, build_video_filter, plan_layout
from clipper.media.probe import probe_media
from clipper.media.qc import quarantine_output, run_qc
from clipper.media.render import build_render_command, compute_render_identity, fps_rational, select_output_fps
from clipper.media.visual_features import extract_visual_features, visual_activity_peaks
from clipper.storage.manifests import sha256_file
from clipper.storage.repositories import Repository
from tests.media_helpers import make_fixture_video


@pytest.fixture(scope="module")
def fixture_video(tmp_path_factory) -> Path:
    tmp = tmp_path_factory.mktemp("media_fixture")
    return make_fixture_video(tmp / "fixture.mp4")


def _seed_source(repo: Repository, run_id: str, source_id: str, **extra) -> str:
    repo.create_run(run_id, "hash", "balanced-v0.2", mode="offline_fixture")
    data = {
        "source_type": "vod", "source_id": source_id, "creator_id": "u1",
        "creator_login": "tester", "title": "Fixture", "game_id": "509658",
        "game_name": "Counter-Strike 2", "duration_seconds": 40.0,
        "created_at": "2026-12-20T10:00:00Z", "rights_status": "allowed",
        "rights_permission": "self_owned",
    }
    data.update(extra)
    return repo.upsert_source(run_id, **data)


def test_segment_buffer_atomic_corrupt_quarantine_reconcile_and_pins(repo: Repository, tmp_path: Path, fixture_video: Path) -> None:
    config = load_config().model_copy(update={"rolling_buffer_minutes": 1})
    uid = _seed_source(repo, "r1", "liveuid", source_type="live", duration_seconds=40.0)
    buffer = SegmentBuffer(repo, config, tmp_path / "data", uid)
    content = fixture_video.read_bytes()
    first = buffer.write_segment(1, 0.0, 5.0, content)
    assert Path(first["path"]).exists()
    assert not any((buffer.tmp_dir).glob("*"))
    # Corrupt bytes are quarantined and never promoted to complete segments.
    with pytest.raises(SegmentBufferError):
        buffer.write_segment(2, 5.0, 5.0, b"not an mp4")
    assert not (buffer.durable_dir / "seg_000002.mp4").exists()
    assert any(buffer.quarantine_dir.glob("seg_000002.failed*"))
    # Reconcile: missing DB-referenced file and tampered checksum get quarantined; orphan files too.
    second = buffer.write_segment(2, 300.0, 5.0, content)
    third = buffer.write_segment(3, 600.0, 5.0, content)
    old_offset = buffer.latest_offset()
    assert old_offset == 605.0
    (buffer.tmp_dir / ".tmp-orphan").write_bytes(b"partial")
    orphan = buffer.durable_dir / "orphan.mp4"
    orphan.write_bytes(content)
    Path(second["path"]).write_bytes(content + b"tamper")
    Path(third["path"]).unlink()
    report = buffer.reconcile()
    assert len(report["quarantined"]) >= 3
    rows = {r["seq"]: r for r in repo.list_segments(uid)}
    assert rows[1]["status"] == "complete"
    assert rows[2]["status"] == "quarantined"
    assert rows[3]["status"] == "quarantined"
    assert report["missing_db_rows"] == [rows[3]["segment_uid"]]
    assert first["segment_uid"] in report["recovered"]

    # Pinned segments survive rolling cleanup; unpinned old ones expire.
    uid2 = _seed_source(repo, "r2", "liveuid2", source_type="live", duration_seconds=40.0)
    buf2 = SegmentBuffer(repo, config, tmp_path / "data", uid2)
    seg_old = buf2.write_segment(1, 0.0, 5.0, content)
    seg_new = buf2.write_segment(2, 600.0, 5.0, content)
    pinned = buf2.pin_range(0.0, 5.0)
    assert pinned == [seg_old["segment_uid"]]
    removed = buf2.cleanup()
    assert removed == []
    assert Path(seg_old["path"]).exists()
    buf2.release_pins()
    removed = buf2.cleanup()
    assert seg_old["segment_uid"] in removed
    assert seg_new["segment_uid"] not in removed


def test_vod_budget_and_adapters(repo: Repository, tmp_path: Path, fixture_video: Path) -> None:
    budget = VodBudget(100.0)
    budget.charge(30.0)
    assert budget.remaining_seconds == 70.0
    budget.charge(200.0)
    assert budget.remaining_seconds == 0.0

    adapter = LocalFileVodAdapter({"voda": fixture_video})
    assert adapter.acquire({"source_id": "voda"}, tmp_path / "dest.mp4") == fixture_video
    with pytest.raises(UnsupportedAcquisition):
        adapter.acquire({"source_id": "missing"}, tmp_path / "dest.mp4")
    with pytest.raises(UnsupportedAcquisition):
        CommandVodAdapter().acquire({"source_id": "voda", "url": "https://example.com/vod"}, tmp_path / "d.mp4")
    # Without explicit permitted acquisition method, adapter fails closed.
    with pytest.raises(UnsupportedAcquisition):
        CommandVodAdapter().acquire({"source_id": "voda", "acquisition_method": "yt_dlp"}, tmp_path / "d.mp4")


def test_process_vod_chunked_resume_budget_chat_and_offsets(repo: Repository, tmp_path: Path, fixture_video: Path) -> None:
    config = load_config()
    uid = _seed_source(repo, "run-vod", "vodchunk",
                       duration_seconds=40.0, created_at="2026-12-20T10:00:00Z")
    # Chat replay file aligned to source start; burst at media seconds 20-22.
    chat_dir = tmp_path / "data" / "chat"
    chat_dir.mkdir(parents=True)
    events = []
    from datetime import datetime, timedelta, timezone
    start = datetime(2026, 12, 20, 10, 0, 0, tzinfo=timezone.utc)
    for sec in range(40):
        count = 12 if 20 <= sec <= 22 else 1
        for i in range(count):
            events.append({"ts": (start + timedelta(seconds=sec, milliseconds=i * 7)).isoformat().replace("+00:00", "Z"),
                           "user": f"u{(sec + i) % 12}", "text": f"m{sec}-{i}", "emotes": ["PogChamp"]})
    (chat_dir / "vodchunk.jsonl").write_text("\n".join(json.dumps(e) for e in events) + "\n")

    adapter = LocalFileVodAdapter({"vodchunk": fixture_video, "vncf": fixture_video, "vbad": fixture_video})
    budget = VodBudget(10.0)  # smaller than the 40s source -> partial, then resume
    first = process_vod(repo, config, "run-vod", uid, adapter, budget, chunk_seconds=10.0,
                        base_dir=tmp_path / "data")
    assert first.status == "partial"
    assert first.processed_seconds == pytest.approx(10.0)
    assert first.next_offset == pytest.approx(10.0)
    assert budget.remaining_seconds == pytest.approx(0.0)
    offset = repo.get_vod_offset(uid)
    assert offset["next_offset"] == pytest.approx(10.0)
    source = repo.get_source(uid, "run-vod")
    assert source["acquisition_status"] == "partial"
    assert source["local_path"] == str(fixture_video)

    # Next run with another budget resumes from committed offset rather than reprocessing.
    budget2 = VodBudget(300.0)
    second = process_vod(repo, config, "run-vod", uid, adapter, budget2, chunk_seconds=300.0,
                         base_dir=tmp_path / "data")
    assert second.status == "processed"
    assert second.next_offset == pytest.approx(40.0)
    assert budget2.charged_seconds == pytest.approx(30.0)
    offset2 = repo.get_vod_offset(uid)
    assert offset2["next_offset"] == pytest.approx(40.0)
    assert offset2["budget_charged_seconds"] == pytest.approx(40.0)
    # Completed source is not reprocessed.
    third = process_vod(repo, config, "run-vod", uid, adapter, VodBudget(100.0), base_dir=tmp_path / "data")
    assert third.status == "already_complete"
    # Chat buckets were aggregated and aligned to media time with a burst near 20s.
    buckets = repo.list_chat_buckets(uid)
    assert buckets
    burst = max(buckets, key=lambda b: b["messages"])
    assert 19.5 <= float(burst["bucket_start"]) <= 22.5
    assert burst["messages"] == 12
    # Features persisted with provenance and audio/visual peaks around the burst.
    features = repo.list_features(uid)
    types = {f["feature_type"] for f in features}
    assert {"audio_summary", "visual_summary", "audio_peak"} <= types
    assert any(f["feature_type"] == "visual_peak" for f in features)
    assert "scene_cut" in types

    # Rights fail-closed: unknown rights source is blocked before acquisition/indexing.
    uid_bad = _seed_source(repo, "run-vod-bad", "vbad", rights_status="unknown")
    blocked = process_vod(repo, config, "run-vod-bad", uid_bad, adapter, VodBudget(100.0), base_dir=tmp_path / "data")
    assert blocked.status == "blocked"
    assert repo.get_source(uid_bad, "run-vod-bad")["acquisition_status"] == "blocked_rights"
    # Missing chat degrades safely with a persisted missing feature.
    uid_nochat = _seed_source(repo, "run-vod-nochat", "vncf")
    res = process_vod(repo, config, "run-vod-nochat", uid_nochat, adapter, VodBudget(60.0),
                      chunk_seconds=5.0, base_dir=tmp_path / "data")
    assert any("chat_unavailable" in w for w in res.warnings)
    assert repo.list_features(uid_nochat, "chat_missing")


def test_live_capture_concurrency_bound_block_and_timeout(repo: Repository, tmp_path: Path, fixture_video: Path) -> None:
    config = load_config().model_copy(update={"segment_seconds": 2})
    run_id = "run-live"
    repo.create_run(run_id, "hash", "balanced-v0.2", mode="offline_fixture")
    sources = []
    for idx in range(3):
        uid = repo.upsert_source(
            run_id, source_type="live", source_id=f"live{idx}", creator_id=f"c{idx}",
            creator_login=f"creator{idx}", game_id=str(idx + 1), game_name="Counter-Strike 2",
            rights_status="allowed", rights_permission="self_owned",
            duration_seconds=40.0,
            acquisition_status="selected" if idx < 2 else "not_selected", disposition="queued",
            priority=100 - idx,
        )
        sources.append({"source_uid": uid, "source_id": f"live{idx}", "selected": idx < 2,
                        "rights_status": "allowed", "rights_permission": "self_owned",
                        "local_source_path": str(fixture_video), "created_at": "2026-12-20T10:00:00Z"})
    manager = LiveCaptureManager(repo, config, tmp_path / "data")
    adapters = {
        sources[0]["source_uid"]: LocalFileLiveAdapter(fixture_video, segment_seconds=2, max_segments=2),
        sources[1]["source_uid"]: None,
        sources[2]["source_uid"]: LocalFileLiveAdapter(fixture_video, segment_seconds=2, max_segments=2),
    }
    results = manager.capture_sources(run_id, sources, adapters)
    assert len(results) == 2  # third source never captured (concurrency cap 2)
    assert sources[2]["source_uid"] not in results
    captured = results[sources[0]["source_uid"]]
    assert captured.status == "completed"
    assert captured.segments == 2
    assert captured.first_segment_wall is not None
    assert len(repo.list_segments(sources[0]["source_uid"])) == 2
    # SegmentBuffer base directory is base_dir directly (no double /data).
    seg_path = Path(repo.list_segments(sources[0]["source_uid"])[0]["path"])
    assert seg_path.exists()
    assert seg_path.is_relative_to(tmp_path / "data" / "sources" / "segments")
    blocked = results[sources[1]["source_uid"]]
    assert blocked.status == "blocked" and blocked.segments == 0
    assert repo.get_source(sources[1]["source_uid"], run_id)["acquisition_status"] == "blocked"

    # Deadline: adapter yields one segment then clock passes deadline -> timed_out partial capture.
    run2 = "run-live-timeout"
    repo.create_run(run2, "hash", "balanced-v0.2", mode="offline_fixture")
    uid_to = repo.upsert_source(
        run2, source_type="live", source_id="liveto", creator_id="c", creator_login="cto",
        rights_status="allowed", rights_permission="self_owned", acquisition_status="selected",
        disposition="queued", duration_seconds=40.0,
    )
    state = {"t": 0.0}
    content = fixture_video.read_bytes()

    class TimeoutAdapter:
        name = "timeout"

        def segments(self, total, deadline, clock):
            from clipper.intake.live_capture import LiveSegment
            yield LiveSegment(seq=1, start_offset=0.0, duration=2.0, data=content)
            state["t"] = deadline + 1.0

    mgr2 = LiveCaptureManager(repo, config, tmp_path / "data2", monotonic=lambda: state["t"])
    res2 = mgr2.capture_sources(
        run2,
        [{"source_uid": uid_to, "source_id": "liveto", "selected": True, "created_at": "2026-12-20T10:00:00Z"}],
        {uid_to: TimeoutAdapter()},
    )
    outcome = res2[uid_to]
    assert outcome.status == "timed_out"
    assert outcome.segments == 1
    assert repo.get_source(uid_to, run2)["acquisition_status"] == "captured_partial_timeout"



def test_media_features_probe_and_qc(fixture_video: Path, tmp_path: Path) -> None:
    config = load_config()
    probe = probe_media(fixture_video)
    assert probe["has_video"] and probe["has_audio"]
    assert probe["video"]["width"] == 1280 and probe["video"]["height"] == 720
    assert probe["video"]["fps"] == 30.0
    assert probe["audio"]["codec_name"] == "aac" and probe["audio"]["sample_rate"] == 48000

    audio = extract_audio_features(fixture_video, sample_rate=16000)
    assert audio["available"]
    assert audio["summary"]["peak_level_dbfs"] > -12.0
    assert audio["summary"]["silence_ratio"] > 0.4
    assert audio_peaks(audio)
    assert any(abs(p["t"] - 20.0) < 1.5 for p in audio_peaks(audio))

    visual = extract_visual_features(fixture_video, sample_fps=3.0)
    assert visual["available"]
    assert not visual["summary"]["all_black"]
    assert visual["summary"]["scene_cuts"]
    assert visual_activity_peaks(visual)

    # QC rejects non-conforming fixture output with explicit errors.
    report = run_qc(fixture_video, config)
    assert report["passed"] is False
    failed = {c["name"] for c in report["checks"] if not c["passed"]}
    assert {"dimensions_1080x1920", "aspect_ratio_9_16"} <= failed
    assert "video_codec_h264" not in failed

    qdir = tmp_path / "quarantine"
    copy = tmp_path / "copy.mp4"
    copy.write_bytes(fixture_video.read_bytes())
    moved = quarantine_output(copy, qdir, "x.mp4")
    assert moved and moved.exists() and not copy.exists()


def test_crop_templates_and_render_identity_contract() -> None:
    plan = plan_layout("blur_fit", 1920, 1080)
    assert plan["canvas_width"] == 1080 and plan["canvas_height"] == 1920
    assert plan["stretch"] is False
    fg = plan["regions"]["foreground"]
    assert fg["w"] == 1080 and fg["h"] == 608
    blur_filter = build_video_filter(plan)
    assert "1080:1920" in blur_filter and "boxblur" in blur_filter and blur_filter.endswith("[vout]")

    dual = plan_layout("dual_view", 1920, 1080)
    dual_filter = build_video_filter(dual)
    assert "crop=iw*0.62" in dual_filter and "overlay=(W-w)/2:1300" in dual_filter

    with pytest.raises(TemplateError):
        plan_layout("center_crop", 1920, 1080)
    diag = plan_layout("center_crop", 1920, 1080, allow_diagnostic=True)
    assert diag["template_id"] == "center_crop"
    with pytest.raises(TemplateError):
        plan_layout("smart_crop", 1920, 1080)
    with pytest.raises(TemplateError):
        plan_layout("stacked_facecam", 1920, 1080)
    stacked = plan_layout("stacked_facecam", 1920, 1080, facecam_region={"x": 1400, "y": 600, "w": 400, "h": 400})
    assert stacked["facecam_region"]["w"] == 400
    with pytest.raises(TemplateError):
        plan_layout("gameplay_facecam", 1920, 1080, facecam_region={"x": 1900, "y": 600, "w": 400, "h": 400})

    assert select_output_fps(24.0) == (30.0, "source_below_30_converted_to_30")
    assert select_output_fps(30.0) == (30.0, "source_fps_30_preserved")
    assert select_output_fps(50.0) == (50.0, "source_fps_preserved")
    assert select_output_fps(60.0) == (60.0, "source_fps_preserved")
    assert select_output_fps(120.0) == (60.0, "source_above_60_capped_to_60")
    assert select_output_fps(0.0) == (30.0, "missing_source_fps_fallback_30")
    assert fps_rational(59.94) == "60000/1001"

    config = load_config()
    plan = plan_layout("blur_fit", 1920, 1080)
    cmd, settings = build_render_command(
        Path("in.mp4"), Path("out.mp4"), 5.0, 20.0, plan, config, 30.0, True, 2,
    )
    joined = " ".join(cmd)
    assert "libx264" in cmd and "high" in cmd and "yuv420p" in cmd
    assert "+faststart" in cmd and "bt709" in cmd and "1080:1920" in joined
    assert "-c:a" in cmd and "48000" in cmd
    assert settings["faststart"] is True and settings["add_background_music"] is False
    assert settings["watermark"] is False and settings["closed_gop"] is True
    candidate = {"source_uid": "s", "start_seconds": 5.0, "end_seconds": 25.0}
    id1 = compute_render_identity("srcsum", candidate, plan, config, 30.0, True, 2)
    other_plan = plan_layout("dual_view", 1920, 1080)
    id2 = compute_render_identity("srcsum", candidate, other_plan, config, 30.0, True, 2)
    id3 = compute_render_identity("srcsum2", candidate, plan, config, 30.0, True, 2)
    id4 = compute_render_identity("srcsum", candidate, plan, config, 60.0, True, 2)
    assert len({id1, id2, id3, id4}) == 4


def test_streamlink_adapter_binary_and_guards() -> None:
    from clipper.twitch.auth import AuthRequired

    binary = StreamlinkLiveAdapter.find_binary()
    assert binary is not None and binary.exists()
    assert StreamlinkLiveAdapter(url="", quality="720p")._streamlink_quality() == "720p60"
    assert StreamlinkLiveAdapter(url="", quality="1080p")._streamlink_quality() == "1080p60"
    assert StreamlinkLiveAdapter(url="", quality="best")._streamlink_quality() == "best"
    with pytest.raises(AuthRequired):
        list(StreamlinkLiveAdapter(url="").segments(0.0, time.monotonic() + 1.0, time.monotonic))
