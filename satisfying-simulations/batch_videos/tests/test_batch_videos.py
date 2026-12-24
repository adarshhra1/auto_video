import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from batch_videos.variants import generate_variants, assert_invariants  # noqa: E402
from sse.validation.spec import validate_spec  # noqa: E402

SEED = json.loads((Path(__file__).parent / "seed_fixture.json").read_text())


@pytest.mark.parametrize("count", [1, 5, 20, 25])
def test_n_unique_valid_variants(count):
    variants = generate_variants(copy.deepcopy(SEED), "2026-12-24", count=count)
    assert len(variants) == count
    assert len({v["video_id"] for v in variants}) == count
    assert len({v["spec_sha256"] for v in variants}) == count
    for v in variants:
        assert validate_spec(v["spec"]) == [], (v["video_id"], validate_spec(v["spec"]))
        assert_invariants(v["spec"])
        assert v["spec"]["user_overrides"]["base_video_id"] == SEED["video_id"]


def test_count_must_be_positive():
    with pytest.raises(ValueError):
        generate_variants(copy.deepcopy(SEED), "2026-12-24", count=0)


def test_catalog_cycling_scales_parameters():
    variants = generate_variants(copy.deepcopy(SEED), "2026-12-24", count=25)
    cycled = variants[20:]
    assert len(cycled) == 5
    for v in cycled:
        assert v["changed_parameters"]["catalog_cycle"] == 2
        assert v["slug"].endswith("-r2")
    # cycled spec differs from its cycle-1 counterpart beyond id/seed
    first = variants[0]["spec"]["user_overrides"]["blade_angular_speed_multiplier"]
    again = cycled[0]["spec"]["user_overrides"]["blade_angular_speed_multiplier"]
    assert again != first


def test_deterministic():
    a = generate_variants(copy.deepcopy(SEED), "2026-12-24", count=7)
    b = generate_variants(copy.deepcopy(SEED), "2026-12-24", count=7)
    assert [v["spec_sha256"] for v in a] == [v["spec_sha256"] for v in b]
    c = generate_variants(copy.deepcopy(SEED), "2026-12-25", count=7)
    assert [v["video_id"] for v in a] != [v["video_id"] for v in c]


def test_catalog_covers_user_ideas():
    changes = " ".join(v["change"].lower()
                       for v in generate_variants(copy.deepcopy(SEED), "2026-12-24", count=20))
    for needle in ("sword speed", "bounce", "sine", "gravity rotor",
                   "palette", "asset detail"):
        assert needle in changes


def test_seed_rolls_forward_any_count():
    batch1 = generate_variants(copy.deepcopy(SEED), "2026-12-24", count=5)
    batch2 = generate_variants(batch1[-1]["spec"], "2026-12-25", count=3)
    assert len(batch2) == 3
    for v in batch2:
        assert validate_spec(v["spec"]) == [], (v["video_id"], validate_spec(v["spec"]))
        assert v["spec"]["user_overrides"]["base_video_id"] == batch1[-1]["video_id"]


def _bank(tmp_path, n_ready):
    (tmp_path / "caption_bank.md").write_text(
        "# bank\n\n## Used\n\n## Ready\n" +
        "".join(f"- Story number {i} happened somewhere odd.\n" for i in range(n_ready)))
    seed_path = tmp_path / "seed.json"
    seed_path.write_text(json.dumps(SEED))
    return seed_path


@pytest.mark.parametrize("count", [1, 5])
def test_plan_dry_run(tmp_path, monkeypatch, count):
    import batch_videos.runner as runner
    monkeypatch.setattr(runner, "BATCH", tmp_path)
    seed_path = _bank(tmp_path, count)
    manifest = runner.plan("2026-12-24", seed_path, count=count)
    assert manifest["count"] == count
    assert manifest["seed_video_id"] == SEED["video_id"]
    assert manifest["next_seed_video_id"] == manifest["variants"][-1]["video_id"]
    for entry in manifest["variants"]:
        assert Path(entry["spec_path"]).is_file()
        assert entry["render"]["status"] == "pending"
        assert entry["youtube"]["status"] == "pending"
        assert entry["instagram"]["status"] == "pending"
        assert entry["caption_story"]


def test_plan_refuses_short_caption_bank(tmp_path, monkeypatch):
    import batch_videos.runner as runner
    monkeypatch.setattr(runner, "BATCH", tmp_path)
    seed_path = _bank(tmp_path, 2)
    with pytest.raises(SystemExit) as exc:
        runner.plan("2026-12-24", seed_path, count=5)
    assert "2 Ready stories, need 5" in str(exc.value)


def test_cli_count_required(monkeypatch):
    import batch_videos.runner as runner
    monkeypatch.setattr(sys, "argv", ["runner.py", "plan", "--date", "2026-12-24"])
    with pytest.raises(SystemExit):
        runner.main()


# ------------------------------------------------------------- cleanup
def _cleanup_fixture(tmp_path, monkeypatch, youtube=None, instagram=None):
    """Fake batch + run folder; returns (runner, entry, batch_dir, run_dir)."""
    import batch_videos.runner as runner
    root = tmp_path / "satisfying-simulations"
    batch = root / "batch_videos"
    date, video_id = "2026-12-24", "variant-001"
    batch_dir = batch / "batches" / date
    (batch_dir / "specs").mkdir(parents=True)
    (batch_dir / "captions").mkdir(parents=True)
    spec_path = batch_dir / "specs" / f"{video_id}.json"
    spec_path.write_text(json.dumps({"video_id": video_id}))
    for kind in ("youtube", "instagram"):
        (batch_dir / "captions" / f"{video_id}.{kind}.txt").write_text("story")
    run_dir = root / "runs" / f"{date}_{video_id}"
    for rel, data in {
        "exports/variant-001.mp4": b"final-video",
        "exports/variant-001-video-only.mp4": b"video-only",
        "exports/variant-001-preview-video-only.mp4": b"preview",
        "baked/frames.jsonl.gz": b"frames",
        "baked/bake.json": b"{}",
        "events.jsonl": b"events",
        "audio/audio_event_map.json": b"{}",
        "seed-search.jsonl": b"seeds",
        "selected-seed.json": b"{}",
        "qa/verify_report.json": b"{}",
        "manifest.json": b"{}",
        "spec.json": b"{}",
    }.items():
        path = run_dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    entry = {
        "index": 1, "video_id": video_id, "title": "t", "change": "c",
        "changed_parameters": {}, "spec_path": str(spec_path),
        "caption_story": "story",
        "video_path": str(run_dir / "exports" / f"{video_id}.mp4"),
        "render": {"status": "done", "run_dir": str(run_dir)},
        "youtube": youtube or {"status": "done", "video_id": "yt123",
                                "url": "https://youtube.com/shorts/yt123"},
        "instagram": instagram or {"status": "done", "media_id": "ig456",
                                    "url": "https://instagram.com/reel/ig456/"},
        "cleanup": {"status": "pending", "cleaned_at": None, "bytes_freed": 0},
    }
    manifest = {"date": date, "seed_video_id": "seed", "count": 1,
                "next_seed_video_id": video_id, "variants": [entry]}
    (batch_dir / "manifest.json").write_text(json.dumps(manifest))
    monkeypatch.setattr(runner, "ROOT", root)
    monkeypatch.setattr(runner, "BATCH", batch)
    return runner, entry, batch_dir, run_dir, date


def test_cleanup_both_uploaded_keeps_spec_and_manifest(tmp_path, monkeypatch):
    runner, entry, batch_dir, run_dir, date = _cleanup_fixture(
        tmp_path, monkeypatch)
    results = runner.cleanup_batch(date)
    assert results[0]["action"] == "cleaned"
    assert results[0]["bytes_freed"] > 0
    assert not run_dir.exists()  # final MP4, baked, audio, qa all gone
    assert not list((batch_dir / "captions").iterdir())
    assert Path(entry["spec_path"]).is_file()  # spec JSON kept
    saved = json.loads((batch_dir / "manifest.json").read_text())
    kept = saved["variants"][0]
    assert kept["youtube"]["video_id"] == "yt123"  # receipt kept
    assert kept["instagram"]["media_id"] == "ig456"
    assert kept["cleanup"]["status"] == "done"
    assert kept["cleanup"]["cleaned_at"]
    assert kept["cleanup"]["bytes_freed"] == results[0]["bytes_freed"]


def test_cleanup_instagram_blocked_keeps_final_mp4(tmp_path, monkeypatch):
    runner, entry, batch_dir, run_dir, date = _cleanup_fixture(
        tmp_path, monkeypatch,
        instagram={"status": "blocked_meta_oauth", "media_id": None,
                   "url": None})
    results = runner.cleanup_batch(date)
    assert results[0]["action"] == "skipped"
    assert (run_dir / "exports" / "variant-001.mp4").is_file()
    assert entry["cleanup"]["status"] == "pending"


@pytest.mark.parametrize("youtube,instagram", [
    ({"status": "pending", "video_id": None, "url": None},
     {"status": "pending", "media_id": None, "url": None}),
    ({"status": "done", "video_id": "yt123", "url": None},
     {"status": "failed", "media_id": None, "url": None}),
    # done but receipt IDs/links missing: refuse to delete
    ({"status": "done", "video_id": None, "url": None},
     {"status": "done", "media_id": None, "url": None}),
])
def test_cleanup_pending_or_missing_receipt_keeps_everything(
        tmp_path, monkeypatch, youtube, instagram):
    runner, entry, batch_dir, run_dir, date = _cleanup_fixture(
        tmp_path, monkeypatch, youtube=youtube, instagram=instagram)
    results = runner.cleanup_batch(date)
    assert results[0]["action"] == "skipped"
    assert (run_dir / "exports" / "variant-001.mp4").is_file()
    assert (run_dir / "baked" / "frames.jsonl.gz").is_file()


def test_cleanup_dry_run_deletes_nothing(tmp_path, monkeypatch):
    runner, entry, batch_dir, run_dir, date = _cleanup_fixture(
        tmp_path, monkeypatch)
    results = runner.cleanup_batch(date, dry_run=True)
    assert results[0]["action"] == "would_clean"
    assert results[0]["bytes_freed"] > 0
    assert any(p["path"].endswith("variant-001.mp4")
               for p in results[0]["paths"])
    assert (run_dir / "exports" / "variant-001.mp4").is_file()
    saved = json.loads((batch_dir / "manifest.json").read_text())
    assert saved["variants"][0]["cleanup"]["status"] == "pending"


def test_cleanup_path_escape_refused(tmp_path, monkeypatch):
    runner, entry, batch_dir, run_dir, date = _cleanup_fixture(
        tmp_path, monkeypatch)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.mp4").write_bytes(b"keep")
    entry["render"]["run_dir"] = str(outside)
    entry["video_path"] = str(outside / "keep.mp4")
    result = runner.cleanup_variant(entry, date, batch_dir)
    assert result["action"] == "refused"
    assert (outside / "keep.mp4").is_file()
    assert (run_dir / "exports" / "variant-001.mp4").is_file()


def test_cleanup_symlinked_run_dir_refused(tmp_path, monkeypatch):
    runner, entry, batch_dir, run_dir, date = _cleanup_fixture(
        tmp_path, monkeypatch)
    real = tmp_path / "real-run"
    real.mkdir()
    (real / "keep.mp4").write_bytes(b"keep")
    import shutil
    shutil.rmtree(run_dir)
    run_dir.symlink_to(real, target_is_directory=True)
    result = runner.cleanup_variant(entry, date, batch_dir)
    assert result["action"] == "refused"
    assert (real / "keep.mp4").is_file()


def test_cleanup_idempotent_second_run(tmp_path, monkeypatch):
    runner, entry, batch_dir, run_dir, date = _cleanup_fixture(
        tmp_path, monkeypatch)
    first = runner.cleanup_batch(date)
    second = runner.cleanup_batch(date)
    assert first[0]["action"] == "cleaned"
    assert second[0]["action"] == "already_cleaned"
    assert second[0]["bytes_freed"] == 0
    saved = json.loads((batch_dir / "manifest.json").read_text())
    assert saved["variants"][0]["cleanup"]["bytes_freed"] == \
        first[0]["bytes_freed"]


def test_parse_receipt_ids():
    import batch_videos.runner as runner
    yt = runner._parse_receipt(
        '{"status": "done", "video_id": "abc123", '
        '"url": "https://youtube.com/shorts/abc123"}', "youtube")
    assert yt == {"video_id": "abc123",
                  "url": "https://youtube.com/shorts/abc123"}
    ig = runner._parse_receipt(
        "published https://www.instagram.com/reel/XYZ-1/ ok", "instagram")
    assert ig["url"].endswith("/reel/XYZ-1/")


# ------------------------------------------- no auto-delete (2026-12-23 rule)
def _execute_fixture(tmp_path, monkeypatch):
    """Fully-uploaded approved variant; execute should delete nothing
    unless cleanup=True is passed explicitly (only Adarsh deletes)."""
    runner, entry, batch_dir, run_dir, date = _cleanup_fixture(
        tmp_path, monkeypatch)
    entry["review"] = {"decision": "approved"}
    manifest = {"date": date, "seed_video_id": "seed", "count": 1,
                "next_seed_video_id": entry["video_id"], "variants": [entry]}
    (batch_dir / "manifest.json").write_text(json.dumps(manifest))
    (batch_dir.parent.parent / "caption_bank.md").write_text(
        "# bank\n\n## Used\n\n## Ready\n- story\n")
    return runner, entry, batch_dir, run_dir, date


def test_execute_never_deletes_by_default(tmp_path, monkeypatch):
    runner, entry, batch_dir, run_dir, date = _execute_fixture(
        tmp_path, monkeypatch)
    runner.execute(date, count=1)
    assert run_dir.is_dir()
    assert (run_dir / "exports" / "variant-001.mp4").is_file()
    assert list((batch_dir / "captions").iterdir())
    saved = json.loads((batch_dir / "manifest.json").read_text())
    assert saved["variants"][0]["cleanup"]["status"] == "pending"


def test_execute_cleanup_only_with_explicit_opt_in(tmp_path, monkeypatch):
    runner, entry, batch_dir, run_dir, date = _execute_fixture(
        tmp_path, monkeypatch)
    runner.execute(date, count=1, cleanup=True)
    assert not run_dir.exists()
    assert Path(entry["spec_path"]).is_file()


def test_failure_record_captures_stdout_and_seed_reason(tmp_path):
    import subprocess as sp
    import batch_videos.runner as runner
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    (run_dir / "selected-seed.json").write_text(json.dumps({
        "selected_seed": None, "candidates_evaluated": 40,
        "rejection_reasons_by_seed": {
            "1": ["score_below_threshold"]}}))
    result = sp.CompletedProcess(
        args=["build"], returncode=1,
        stdout='== Search valid seeds ==\n{"selected": null}\n', stderr="")
    record = runner._failure_record(result, run_dir)
    assert record["status"] == "failed"
    assert "seed search found no valid candidate" in record["error"]
    assert "score_below_threshold" in record["error"]
    assert record["stdout_tail"] and record["returncode"] == 1


def test_no_fixed_payoff_time_in_generated_variant():
    # Adarsh 2026-12-23: payoff whenever fill threshold is reached.
    # No payoff_seconds window, no payoff_timing_impact weight; remaining
    # weights renormalized to 1.0 so min score 75 stays reachable
    # (empirical candidate: 64.524 with timing scored 0 -> 75.9 renorm).
    v = generate_variants(copy.deepcopy(SEED), "2026-12-23", count=1)[0]
    ss = v["spec"]["simulation"]["seed_search"]
    assert "payoff_seconds" not in ss["acceptance_thresholds"]
    assert "payoff_timing_impact" not in ss["scoring_weights"]
    assert abs(sum(ss["scoring_weights"].values()) - 1.0) < 1e-6
    assert validate_spec(v["spec"]) == []
    assert 64.524 / 0.85 >= 75


def test_new_radial_variants_start_blade_at_45_seed_untouched():
    seed = copy.deepcopy(SEED)
    assert seed["simulation"]["sensors"][0]["initial_angle_deg"] == -90
    variants = generate_variants(seed, "2026-12-24", count=3)
    for v in variants:
        blade = v["spec"]["simulation"]["sensors"][0]
        assert blade["initial_angle_deg"] == 45.0
        assert v["changed_parameters"]["blade_initial_angle_deg"] == 45.0
        assert_invariants(v["spec"])
    # The seed spec itself is never rewritten.
    assert seed["simulation"]["sensors"][0]["initial_angle_deg"] == -90


def test_gear_variants_keep_inherited_blade_angle():
    seed = copy.deepcopy(SEED)
    seed["simulation"]["mover"] = {
        "kind": "gear_ball", "angular_speed_rad_per_s": 2.0,
        "gear": {"ring_teeth": 43, "ball_teeth": 12,
                 "module_px": 20, "backlash": 0.92}}
    variants = generate_variants(seed, "2026-12-24", count=2)
    for v in variants:
        assert v["spec"]["simulation"]["sensors"][0]["initial_angle_deg"] == -90
        assert "blade_initial_angle_deg" not in v["changed_parameters"]
