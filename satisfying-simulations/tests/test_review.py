import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import registry as reg  # noqa: E402
import review  # noqa: E402


def make_entries():
    entries = {}
    for name in ("alpha", "beta", "gamma"):
        e = reg.blank_entry(name, f"specs/approved/{name}.json")
        e["rendered_mp4"] = f"runs/2026-12-24_{name}/exports/{name}.mp4"
        e["mutation"] = f"change for {name}"
        entries[name] = e
    return entries


def test_default_awaiting_and_uploaded_approved():
    entries = make_entries()
    entries["beta"]["youtube"] = {"status": "uploaded", "video_id": "x",
                                  "url": "https://youtube.com/shorts/x"}
    for e in entries.values():
        reg.ensure_review(e)
    assert entries["alpha"]["review"]["decision"] == "awaiting_review"
    assert entries["beta"]["review"]["decision"] == "approved"
    # existing decision never overwritten by ensure
    entries["alpha"]["review"]["decision"] = "rejected"
    reg.ensure_review(entries["alpha"])
    assert entries["alpha"]["review"]["decision"] == "rejected"


def test_bulk_decisions_and_verbatim_comment(tmp_path):
    entries = make_entries()
    done = review.apply_decision(entries, ["alpha", "beta"], "approved")
    assert done == ["alpha", "beta"]
    review.apply_decision(entries, ["gamma"], "revise_requested",
                          "sword slower, balls bigger!!")
    r = entries["gamma"]["review"]
    assert r["decision"] == "revise_requested"
    assert r["comment"] == "sword slower, balls bigger!!"
    assert r["decided_at"]
    reg.save_registry(entries, tmp_path)
    md = (tmp_path / "review.md").read_text()
    assert "gamma" in md and "sword slower, balls bigger!!" in md
    assert "approve X, reject Y, revise Z" in md
    html = (tmp_path / "review.html").read_text()
    assert 'href="runs/2026-12-24_gamma/exports/gamma.mp4"' in html
    counts = reg.counts(entries)
    assert counts["decisions"] == {"awaiting_review": 0, "approved": 2,
                                   "rejected": 0, "revise_requested": 1}


def test_create_revision_links_and_supersedes(tmp_path):
    entries = make_entries()
    review.apply_decision(entries, ["alpha"], "revise_requested",
                          "make it faster")
    new = review.create_revision(
        entries, "alpha", "alpha-r1",
        spec_path="specs/approved/alpha-r1.json",
        rendered_mp4="runs/2026-12-25_alpha-r1/exports/alpha-r1.mp4",
        interpretation="blade multiplier 2x -> 3x",
        fields_changed=["blade_angular_speed_multiplier"])
    assert new["review"]["decision"] == "awaiting_review"
    assert new["review"]["revision_of"] == "alpha"
    assert new["review"]["revision_count"] == 1
    assert new["review"]["comment"] == "make it faster"
    assert new["review"]["fields_changed"] == ["blade_angular_speed_multiplier"]
    old = entries["alpha"]["review"]
    assert old["revised_by"] == "alpha-r1"
    assert old["superseded"] is True
    # second revision increments
    review.apply_decision(entries, ["alpha-r1"], "revise_requested", "more")
    newer = review.create_revision(entries, "alpha-r1", "alpha-r2")
    assert newer["review"]["revision_count"] == 2


def test_decision_mirrored_to_batch_manifest(tmp_path):
    entries = make_entries()
    batch = tmp_path / "batch_videos" / "batches" / "2026-12-24"
    batch.mkdir(parents=True)
    manifest = {"date": "2026-12-24", "count": 1, "variants": [
        {"video_id": "alpha", "review": {"decision": "awaiting_review"}}]}
    (batch / "manifest.json").write_text(json.dumps(manifest))
    review.apply_decision(entries, ["alpha"], "approved")
    review._save(entries, tmp_path)
    saved = json.loads((batch / "manifest.json").read_text())
    assert saved["variants"][0]["review"]["decision"] == "approved"


def test_merge_preserves_decision():
    old = make_entries()
    review.apply_decision(old, ["alpha"], "rejected", "boring")
    fresh = make_entries()
    merged = reg.merge(old, fresh)
    assert merged["alpha"]["review"]["decision"] == "rejected"
    assert merged["alpha"]["review"]["comment"] == "boring"


def _runner_entry(decision, superseded=False, youtube="pending",
                  instagram="pending"):
    return {"video_id": "v1",
            "review": {"decision": decision, "superseded": superseded},
            "youtube": {"status": youtube, "video_id": None, "url": None},
            "instagram": {"status": instagram, "media_id": None, "url": None}}


def test_upload_gate_decisions():
    import batch_videos.runner as runner
    assert runner._decision(_runner_entry("approved")) == "approved"
    assert runner._decision(_runner_entry("awaiting_review")) == "awaiting_review"
    assert runner._decision({"video_id": "nope"}) == "awaiting_review"


def test_cleanup_eligibility_by_decision():
    import batch_videos.runner as runner
    assert runner._cleanup_eligible(_runner_entry("rejected"))[0] is True
    assert runner._cleanup_eligible(
        _runner_entry("revise_requested", superseded=True))[0] is True
    assert runner._cleanup_eligible(_runner_entry("awaiting_review"))[0] is False
    assert runner._cleanup_eligible(_runner_entry("approved"))[0] is False
    assert runner._cleanup_eligible(
        _runner_entry("revise_requested"))[0] is False
    both = _runner_entry("approved", youtube="done", instagram="done")
    both["youtube"].update(video_id="yt", url="u")
    both["instagram"].update(media_id="ig", url="u")
    assert runner._cleanup_eligible(both)[0] is True


def test_execute_skips_non_approved(tmp_path, monkeypatch):
    import batch_videos.runner as runner
    root = tmp_path / "satisfying-simulations"
    batch = root / "batch_videos"
    date = "2026-12-24"
    batch_dir = batch / "batches" / date
    batch_dir.mkdir(parents=True)
    (batch / "caption_bank.md").write_text("# bank\n\n## Used\n\n## Ready\n")
    variants = []
    for i, decision in enumerate(
            ("awaiting_review", "rejected", "revise_requested"), 1):
        vid = f"variant-{i}"
        run_dir = root / "runs" / f"{date}_{vid}" / "exports"
        run_dir.mkdir(parents=True)
        video = run_dir / f"{vid}.mp4"
        video.write_bytes(b"video")
        variants.append({
            "index": i, "video_id": vid, "title": "t", "change": "c",
            "spec_path": str(batch_dir / f"{vid}.json"),
            "caption_story": f"story {i}", "video_path": str(video),
            "render": {"status": "done",
                       "run_dir": str(root / "runs" / f"{date}_{vid}")},
            "youtube": {"status": "pending", "video_id": None, "url": None},
            "instagram": {"status": "pending", "media_id": None, "url": None},
            "cleanup": {"status": "pending", "cleaned_at": None,
                        "bytes_freed": 0},
            "review": {"decision": decision, "comment": None,
                       "superseded": False}})
    manifest = {"date": date, "seed_video_id": "s", "count": 3,
                "next_seed_video_id": "variant-3", "variants": variants}
    (batch_dir / "manifest.json").write_text(json.dumps(manifest))
    monkeypatch.setattr(runner, "ROOT", root)
    monkeypatch.setattr(runner, "BATCH", batch)
    monkeypatch.setattr(runner, "REPO", tmp_path)
    calls = []
    monkeypatch.setattr(runner, "_run",
                        lambda cmd, cwd: calls.append(cmd))
    out = runner.execute(date, count=3)
    assert calls == []  # no uploader invoked for non-approved
    gates = [v["upload_gate"]["status"] for v in out["variants"]]
    assert gates == ["skipped_awaiting_review", "skipped_rejected",
                     "skipped_revise_requested"]
    # no-delete rule: execute deletes nothing by default, even rejected
    assert (root / "runs" / f"{date}_variant-2").exists()
    assert (root / "runs" / f"{date}_variant-1").exists()
    assert (root / "runs" / f"{date}_variant-3").exists()
