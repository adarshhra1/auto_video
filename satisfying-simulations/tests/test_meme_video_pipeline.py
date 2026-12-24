"""Generic meme-image -> formation-video pipeline (2026-12-24).

Any image in the watched meme_images/ folder works: dynamic scan,
auto background/grid, Create video JSON + render queue. No hardcoded
image list.
"""
import io
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

import meme_images  # noqa: E402
from PIL import Image  # noqa: E402
from sse.formation import analyze_image_formation, sample_formation  # noqa: E402


def _png(color=(200, 40, 40), size=(320, 240)):
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return buf.getvalue()


def test_dynamic_scan_discovers_new_images_without_index(tmp_path):
    (tmp_path / "meme_images" / "cats").mkdir(parents=True)
    (tmp_path / "meme_images" / "brand-new").mkdir(parents=True)
    (tmp_path / "meme_images" / "cats" / "cool-cat.png").write_bytes(_png())
    (tmp_path / "meme_images" / "brand-new" / "odd one.webp").write_bytes(
        _png((10, 200, 90)))
    (tmp_path / "meme_images" / "loose-dog.jpg").write_bytes(_png())
    data = meme_images.list_images(tmp_path)
    assert data["total"] == 3
    assert data["counts"]["cat"] == 1
    entry = meme_images.resolve_image(tmp_path, "cool-cat")
    assert entry["name"] == "Cool Cat"
    assert meme_images.resolve_thumbnail(tmp_path, "../secret") is None


def test_add_image_upload_then_listed(tmp_path):
    result = meme_images.add_image(
        tmp_path, "My Meme.png", _png(), category="dog")
    assert result["total"] == 1
    assert meme_images.resolve_image(tmp_path, "my-meme")["category"] == "dog"


def test_arbitrary_image_samples_about_1600_balls(tmp_path):
    path = tmp_path / "scene.png"
    img = Image.new("RGB", (640, 480), (240, 220, 60))
    for x in range(200, 440):
        for y in range(120, 380):
            img.putpixel((x, y), (30, 30, 30))
    img.save(path)
    cfg = {"shape": "image", "source_image": str(path),
           "target_count": 1600}
    auto = analyze_image_formation(cfg)
    cfg.update(grid_columns=auto["grid_columns"],
               spacing_px=auto["spacing_px"],
               formation_center=auto["formation_center"])
    slots = sample_formation(cfg)
    assert 900 <= len(slots) <= 2400
    ordered = sorted(slots, key=lambda s: s["radial_fraction"])
    centre = [s["bounce_height_px"] for s in ordered[:50]]
    edge = [s["bounce_height_px"] for s in ordered[-50:]]
    assert sum(centre) / len(centre) > sum(edge) / len(edge)


def test_create_meme_video_json_and_render_queue(tmp_path, monkeypatch):
    import registry as reg
    import review_server as rs
    # Minimal repo root: src (validator), template formation spec,
    # caption bank, one meme image.
    shutil.copytree(ROOT / "src", tmp_path / "src",
                    ignore=shutil.ignore_patterns("__pycache__"))
    specs = tmp_path / "batch_videos" / "batches" / "2026-12-24" / "specs"
    specs.mkdir(parents=True)
    template = next((ROOT / "batch_videos" / "batches").glob(
        "*/specs/formation-*-meme-*-v1.json"), None)
    if template is None:
        import pytest
        pytest.skip("no meme formation template spec in repo")
    shutil.copy(template, specs / template.name)
    (tmp_path / "batch_videos" / "caption_bank.md").write_text(
        "# Caption Bank\n## Ready\n- A story about a patient seagull.\n"
        "- A story about a village bell.\n## Used\n")
    (tmp_path / "meme_images" / "other").mkdir(parents=True)
    (tmp_path / "meme_images" / "other" / "fresh-meme.png").write_bytes(
        _png((40, 90, 220), (400, 300)))
    entry = reg.blank_entry(template.stem, None)
    entry["title"] = "template meme line up #Shorts"
    entry["spec_path"] = str(specs / template.name)
    reg.save_registry({entry["name"]: entry}, tmp_path)

    class FakeJobs:
        def submit(self, action, names):
            return [{"id": "job1", "action": action,
                     "name": names[0], "status": "queued"}]

    monkeypatch.chdir(tmp_path)
    result = rs.record_create_meme_videos(
        tmp_path, FakeJobs(), {"id": "fresh-meme", "render": True})
    assert result["errors"] == []
    created = result["created"][0]
    assert created["status"] == "render_queued"
    assert 900 <= created["balls"] <= 2400
    spec = json.loads((specs / f"{created['name']}.json").read_text())
    assert spec["music"]["enabled"] is False
    assert spec["overlay"]["hook_text"] == "Will they line up again?"
    assert spec["simulation"]["formation"]["source_image"] == \
        "meme_images/other/fresh-meme.png"
    manifest = json.loads(
        (specs.parent / "manifest.json").read_text())
    assert manifest["variants"][-1]["video_id"] == created["name"]


def test_meme_section_has_create_and_bulk_controls(tmp_path):
    import review_server as rs
    (tmp_path / "meme_images" / "cats").mkdir(parents=True)
    (tmp_path / "meme_images" / "cats" / "cool-cat.png").write_bytes(_png())
    html = rs._meme_images_section_html(tmp_path)
    assert 'data-meme-create="cool-cat"' in html
    assert "Create video" in html
    assert "Create selected videos" in html
    assert "meme-add-file" in html


def test_bulk_create_skips_existing_and_does_not_burn_story(
        tmp_path, monkeypatch):
    """Bulk select-all: existing meme skipped, remaining created.

    Only ONE Ready story exists: if the skipped image burned a
    story (old zip allocation) or duplicates were versioned, this
    fails. Mirrors Nyan Cat + Business Cat already existing when
    bulk-creating all 100 (expect 98 created, 2 skipped).
    """
    import registry as reg
    import review_server as rs
    shutil.copytree(ROOT / "src", tmp_path / "src",
                    ignore=shutil.ignore_patterns("__pycache__"))
    specs = tmp_path / "batch_videos" / "batches" / "2026-12-24" / "specs"
    specs.mkdir(parents=True)
    template = next((ROOT / "batch_videos" / "batches").glob(
        "*/specs/formation-*-meme-*-v1.json"), None)
    if template is None:
        import pytest
        pytest.skip("no meme formation template spec in repo")
    # Existing video for meme id "already-made" (name-encoded, like
    # Nyan Cat before meme.id was recorded in the spec).
    existing_name = "formation-20261224-meme-already-made-v1"
    spec = json.loads(template.read_text())
    spec["video_id"] = existing_name
    formation = spec.setdefault("simulation", {}).setdefault(
        "formation", {})
    formation["meme"] = {"id": "already-made", "name": "Already Made",
                         "category": "cat",
                         "file": "cats/already-made.png",
                         "source_url": ""}
    formation["source_image"] = "meme_images/cats/already-made.png"
    (specs / f"{existing_name}.json").write_text(json.dumps(spec))
    (tmp_path / "batch_videos" / "caption_bank.md").write_text(
        "# Caption Bank\n## Ready\n- The only story available.\n"
        "## Used\n")
    (tmp_path / "meme_images" / "cats").mkdir(parents=True)
    (tmp_path / "meme_images" / "cats" / "already-made.png").write_bytes(
        _png((200, 40, 40), (400, 300)))
    (tmp_path / "meme_images" / "cats" / "brand-new.png").write_bytes(
        _png((40, 90, 220), (400, 300)))
    entry = reg.blank_entry(existing_name, None)
    entry["title"] = "already made meme line up #Shorts"
    entry["spec_path"] = str(specs / f"{existing_name}.json")
    reg.save_registry({entry["name"]: entry}, tmp_path)

    class FakeJobs:
        def submit(self, action, names):
            return [{"id": "job1", "action": action,
                     "name": names[0], "status": "queued"}]

    monkeypatch.chdir(tmp_path)
    result = rs.record_create_meme_videos(
        tmp_path, FakeJobs(),
        {"ids": ["already-made", "brand-new"], "render": True})
    assert result["errors"] == []
    assert result["counts"] == {"requested": 2, "created": 1,
                                 "skipped_existing": 1, "errors": 0}
    assert result["skipped"][0]["existing_video"] == existing_name
    assert result["created"][0]["meme_id"] == "brand-new"
    entries = rs.load_entries(tmp_path)
    assert entries[result["created"][0]["name"]]["caption_story"] == \
        "The only story available."
    # Re-running bulk creates nothing new (idempotent).
    again = rs.record_create_meme_videos(
        tmp_path, FakeJobs(),
        {"ids": ["already-made", "brand-new"], "render": False})
    assert again["created"] == []
    assert again["counts"]["skipped_existing"] == 2
