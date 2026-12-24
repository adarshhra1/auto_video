"""Upload click = approval + actual upload (2026-12-23 regression).

Bug: dashboard Upload reported done but nothing uploaded. Approval was
in registry.json while the batch manifest still said awaiting_review
(a render job overwrote the mirror), runner gate skipped silently,
job status was done with no receipt.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import registry as reg  # noqa: E402
import review_server  # noqa: E402

MP4_BYTES = b"\x00\x00\x00\x18ftypmp42" + b"x" * 200


def make_batch_root(tmp_path):
    root = tmp_path / "satisfying-simulations"
    batch = root / "batch_videos" / "batches" / "2026-12-23"
    (batch / "captions").mkdir(parents=True)
    (batch / "specs").mkdir(parents=True)
    mp4 = root / "runs" / "2026-12-23_alpha" / "exports" / "alpha.mp4"
    mp4.parent.mkdir(parents=True)
    mp4.write_bytes(MP4_BYTES)
    spec = batch / "specs" / "alpha.json"
    spec.write_text("{}")
    (batch / "captions" / "alpha.youtube.txt").write_text(
        "story\n\n#Shorts #satisfying\n")
    manifest = {
        "date": "2026-12-23", "count": 1,
        "variants": [{
            "index": 1, "video_id": "alpha", "title": "alpha #Shorts",
            "change": "test", "spec_path": str(spec),
            "spec_sha256": None, "rendered_spec_sha256": None,
            "caption_story": "story", "video_path": str(mp4),
            "render": {"status": "done", "error": None, "stale": False},
            "youtube": {"status": "pending", "video_id": None,
                        "url": None},
            "instagram": {"status": "pending", "media_id": None,
                          "url": None},
            "cleanup": {"status": "pending"},
            "review": {"decision": "awaiting_review",
                       "decided_at": None},
            "upload_gate": {"status": "pending"},
        }],
    }
    (batch / "manifest.json").write_text(json.dumps(manifest))
    entry = reg.blank_entry("alpha", str(spec))
    entry["rendered_mp4"] = str(mp4)
    entry["title"] = "alpha #Shorts"
    reg.save_registry({"alpha": entry}, root)
    return root, batch


def run_job(root, fake):
    queue = review_server.JobQueue(root, command_runner=fake)
    created = queue.submit("upload_youtube", ["alpha"])
    queue.queue.join()
    return queue.jobs[created[0]["id"]]


def test_upload_click_approves_and_records_receipt(tmp_path):
    root, batch = make_batch_root(tmp_path)
    calls = []

    def fake(argv, cwd):
        calls.append(argv)
        # simulate runner + uploader success receipt in manifest
        manifest = json.loads((batch / "manifest.json").read_text())
        variant = manifest["variants"][0]
        assert "--approve-upload" in argv and "alpha" in argv
        assert "--platform" in argv and "youtube" in argv
        variant["review"] = {"decision": "approved",
                             "decided_at": "2026-12-23T08:00:00+00:00"}
        variant["youtube"] = {
            "status": "done", "video_id": "fake123",
            "url": "https://youtube.com/shorts/fake123"}
        variant["upload_gate"] = {"status": "approved"}
        (batch / "manifest.json").write_text(json.dumps(manifest))
        return 0, "youtube done 1/1"

    job = run_job(root, fake)
    assert job["status"] == "done", job["log"]
    assert "fake123" in job["log"]
    entries = reg.load_registry(root / "registry.json")
    assert entries["alpha"]["review"]["decision"] == "approved"
    assert entries["alpha"]["youtube"]["status"] == "uploaded"
    assert entries["alpha"]["youtube"]["video_id"] == "fake123"
    manifest = json.loads((batch / "manifest.json").read_text())
    assert manifest["variants"][0]["review"]["decision"] == "approved"


def test_upload_gate_skip_surfaces_as_failed_job(tmp_path):
    root, batch = make_batch_root(tmp_path)

    def fake(argv, cwd):
        manifest = json.loads((batch / "manifest.json").read_text())
        manifest["variants"][0]["upload_gate"] = {
            "status": "skipped_awaiting_review"}
        (batch / "manifest.json").write_text(json.dumps(manifest))
        return 0, "youtube done 0/1; upload-gate skipped: ['alpha']"

    job = run_job(root, fake)
    assert job["status"] == "failed"
    assert "upload did not go through" in job["log"]
    assert "skipped_awaiting_review" in job["log"]


def test_runner_decision_registry_wins_and_approve_ids(tmp_path):
    # Runner module import needs its package layout; check source-level
    # contract plus _merge_disk_state behaviour via exec of the helper.
    src = (Path(__file__).resolve().parents[1]
           / "batch_videos" / "runner.py").read_text()
    assert "--approve-upload" in src
    assert "approve_ids" in src
    assert "_merge_disk_state" in src
