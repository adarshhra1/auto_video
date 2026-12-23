import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import registry


def make_root(tmp_path):
    root = tmp_path / "satisfying-simulations"
    (root / "specs" / "approved").mkdir(parents=True)
    (root / "specs" / "index.json").write_text(json.dumps({"specs": [
        {"video_id": "alpha", "path": "specs/approved/alpha.json",
         "base_video_id": None, "blade_speed_multiplier": None,
         "split_bounce_multiplier": None, "title": "Alpha"},
        {"video_id": "beta", "path": "specs/approved/beta.json",
         "base_video_id": "alpha", "blade_speed_multiplier": 2.0,
         "split_bounce_multiplier": 1.1, "title": "Beta"},
    ]}))
    (root / "specs" / "approved" / "alpha.json").write_text("{}")
    (root / "specs" / "approved" / "beta.json").write_text("{}")
    exports = root / "runs" / "2026-01-01_alpha" / "exports"
    exports.mkdir(parents=True)
    (exports / "alpha.mp4").write_bytes(b"")
    (exports / "alpha-video-only.mp4").write_bytes(b"")
    (exports / "alpha-preview-video-only.mp4").write_bytes(b"")
    (root / "outputs").mkdir()
    (root / "outputs" / "legacy.mp4").write_bytes(b"")
    (root / "outputs" / "legacy-preview.mp4").write_bytes(b"")
    return root


def test_sync_inventory(tmp_path):
    root = make_root(tmp_path)
    result = registry.cmd_sync(root)
    entries = registry.load_registry(root / "registry.json")
    assert entries["alpha"]["rendered_mp4"].endswith("exports/alpha.mp4")
    assert entries["beta"]["rendered_mp4"] is None
    assert entries["beta"]["parent_seed"] == "alpha"
    assert "blade_speed x2.0" in entries["beta"]["mutation"]
    assert entries["legacy"]["spec_path"] is None
    assert result["specs"] == 2
    assert (root / "registry.md").exists()


def test_known_receipts_seeded(tmp_path):
    root = make_root(tmp_path)
    registry.cmd_sync(root)
    entries = registry.load_registry(root / "registry.json")
    wide = entries["astrolabe-wide-scatter-003-4x-v2"]
    assert wide["youtube"]["video_id"] == "XwM9pkQGveI"
    assert wide["instagram"]["status"] == "not_uploaded"
    unknown = entries["unknown-spec-instagram-reel-dhqiqxy8rw"]
    assert unknown["instagram"]["status"] == "uploaded"
    assert unknown["spec_path"] is None


def test_sync_idempotent_and_never_downgrades(tmp_path):
    root = make_root(tmp_path)
    registry.cmd_sync(root)
    assert registry.main(["--root", str(root), "mark-uploaded", "--spec", "alpha",
                          "--platform", "instagram", "--id", "ABC123"]) == 0
    assert registry.main(["--root", str(root), "mark-cleaned",
                          "--spec", "alpha"]) == 0
    first = (root / "registry.json").read_text()
    registry.cmd_sync(root)
    entries = registry.load_registry(root / "registry.json")
    assert entries["alpha"]["instagram"]["status"] == "uploaded"
    assert entries["alpha"]["instagram"]["url"].endswith("/reel/ABC123/")
    assert entries["alpha"]["cleaned"] is True
    registry.cmd_sync(root)
    again = registry.load_registry(root / "registry.json")
    assert again == entries
    assert json.loads(first)["entries"]


def test_batch_manifest_merge(tmp_path):
    root = make_root(tmp_path)
    batch = root / "batch_videos" / "batches" / "2026-01-02"
    batch.mkdir(parents=True)
    (batch / "manifest.json").write_text(json.dumps({"variants": [
        {"name": "gamma", "spec_path": "batch_videos/batches/2026-01-02/gamma.json",
         "mutation": "sword speed x3", "rendered_mp4": "runs/x/exports/gamma.mp4",
         "youtube": {"status": "uploaded", "video_id": "YT1",
                     "url": "https://youtube.com/shorts/YT1"},
         "instagram": {"status": "blocked_meta_oauth"},
         "caption_story": "Some story", "cleaned": False},
    ]}))
    registry.cmd_sync(root)
    entries = registry.load_registry(root / "registry.json")
    assert entries["gamma"]["youtube"]["status"] == "uploaded"
    assert entries["gamma"]["instagram"]["status"] == "unknown"
    assert entries["gamma"]["caption_story"] == "Some story"


def test_mark_unknown_entry_fails(tmp_path):
    root = make_root(tmp_path)
    registry.cmd_sync(root)
    assert registry.main(["--root", str(root), "mark-cleaned",
                          "--spec", "nope"]) == 1
