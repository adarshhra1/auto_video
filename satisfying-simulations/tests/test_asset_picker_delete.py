"""Create JSONs asset picker: default choice, metadata, delete guards.

Everything runs against a temp root; the real assets/index.json and
theme folders are never touched.
"""
import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import review_server  # noqa: E402
from test_review_server import Server, _post, _spec_root, make_root  # noqa: E402


def add_asset(root, asset_id, *, index_extra=None, meta_extra=None,
              path=None, make_folder=True):
    entry = {
        "asset_id": asset_id,
        "name": asset_id.replace("-", " ").title(),
        "description": f"{asset_id} description",
        "status": "registered",
        "path": path or f"assets/themes/{asset_id}",
        "main_asset": f"{asset_id} mover",
        "physics_binding": {"mechanic": f"{asset_id}_mechanic"},
        "tags": [asset_id, "format-A"],
    }
    entry.update(index_extra or {})
    index_path = root / "assets" / "index.json"
    index_path.parent.mkdir(parents=True, exist_ok=True)
    index = json.loads(index_path.read_text()) if index_path.is_file() \
        else {"index_version": 1, "assets": []}
    index["assets"] = [a for a in index["assets"]
                       if a["asset_id"] != asset_id] + [entry]
    index_path.write_text(json.dumps(index, indent=2))
    if make_folder:
        folder = root / entry["path"]
        (folder / "prototypes").mkdir(parents=True, exist_ok=True)
        (folder / "prototypes" / "opening_scene.png").write_bytes(b"png")
        (folder / "theme.py").write_text("# theme\n")
        meta = {k: entry[k] for k in
                ("asset_id", "name", "description", "main_asset",
                 "physics_binding", "tags")}
        meta.update(meta_extra or {})
        (folder / "asset.json").write_text(json.dumps(meta, indent=2))
    return entry


def picker_root(tmp_path):
    root = make_root(tmp_path)
    # spiked-ball-arena is deliberately NOT first in the index.
    add_asset(root, "astrolabe-reliquary")
    add_asset(root, "spiked-ball-arena")
    add_asset(
        root, "custom-arena",
        meta_extra={"created_by": "reference-assets",
                    "reference": "https://example.com/ref/custom"})
    return root


def checked_asset(page):
    radios = re.findall(
        r'<input type="radio" name="create-asset"[^>]*>', page)
    checked = [r for r in radios if " checked" in r]
    assert len(checked) == 1, radios
    return re.search(r'value="([^"]+)"', checked[0]).group(1)


def index_ids(root):
    index = json.loads((root / "assets" / "index.json").read_text())
    return [a["asset_id"] for a in index["assets"]]


def test_default_checked_is_spiked_ball_arena(tmp_path):
    root = picker_root(tmp_path)
    with Server(root) as srv:
        status, _, body = srv.request("GET", "/")
        assert status == 200
        page = body.decode()
        status, _, body = srv.request("GET", "/api/assets")
        assert status == 200
        data = json.loads(body)
    assert checked_asset(page) == "spiked-ball-arena"
    assert data["default_asset_id"] == "spiked-ball-arena"
    # Reference is a small link, never the raw URL as visible text;
    # mechanic/tags are human-readable chips, raw ids hidden.
    assert 'href="https://example.com/ref/custom"' in page
    assert ">https://example.com/ref/custom</a>" not in page
    assert "Reference &#8599;" in page
    assert "Custom Arena Mechanic" in page
    assert "custom-arena_mechanic" not in page
    assert "custom-arena, format-A" not in page
    assert "Unused" in page
    assert 'data-asset-kind="reference"' in page
    assert 'id="asset-search"' in page
    assert 'data-asset-filter="core"' in page
    by_id = {a["asset_id"]: a for a in data["assets"]}
    assert by_id["spiked-ball-arena"]["core"] is True
    assert by_id["spiked-ball-arena"]["deletable"] is True
    assert by_id["custom-arena"]["deletable"] is True
    assert by_id["custom-arena"]["reference"] == \
        "https://example.com/ref/custom"
    # Delete + duplicate buttons on every card, outside radio label.
    for label in re.findall(
            r'<label class="asset-choice-main">.*?</label>', page, re.S):
        assert "data-delete-asset" not in label
    assert re.search(
        r'data-delete-asset="custom-arena"[^>]*aria-label="Delete ',
        page)
    assert 'data-delete-asset="spiked-ball-arena"' in page
    assert 'data-duplicate-asset="spiked-ball-arena"' in page
    assert "Protected core asset" not in page
    assert "asset-lock" not in page
    assert 'id="asset-duplicate-btn"' in page
    assert 'id="asset-register-btn"' in page
    assert "/api/assets/add" in page
    assert "Click again to delete" in page
    assert "/api/assets/delete" in page
    assert "6000" in page


def test_default_checked_falls_back_to_first(tmp_path):
    root = make_root(tmp_path)
    add_asset(root, "bottom-hammer")
    add_asset(root, "side-press")
    with Server(root) as srv:
        status, _, body = srv.request("GET", "/")
    assert status == 200
    assert checked_asset(body.decode()) == "bottom-hammer"


def test_delete_any_asset_including_core(tmp_path):
    root = picker_root(tmp_path)
    add_asset(root, "plain-arena")  # no deletable/created_by flag
    with Server(root) as srv:
        for payload, expected in (
                ({"asset_id": "custom-arena"}, 400),
                ({"asset_id": "custom-arena", "confirm": False}, 400),
                ({"asset_id": "no-such-arena", "confirm": True}, 404)):
            status, _, body = _post(srv, "/api/assets/delete", payload)
            assert status == expected, (payload, body)
        # Core and unflagged assets delete like any other.
        for asset_id in ("spiked-ball-arena", "astrolabe-reliquary",
                         "plain-arena"):
            status, _, body = _post(
                srv, "/api/assets/delete",
                {"asset_id": asset_id, "confirm": True})
            assert status == 200, (asset_id, body)
    for asset_id in ("spiked-ball-arena", "astrolabe-reliquary",
                     "plain-arena"):
        assert not (root / "assets" / "themes" / asset_id).exists()
        assert asset_id not in index_ids(root)
    assert (root / "assets" / "themes" / "custom-arena").is_dir()


def test_delete_traversal_refused(tmp_path):
    root = picker_root(tmp_path)
    # Index entry whose path escapes assets/themes.
    outside = root / "outside-arena"
    outside.mkdir()
    (outside / "asset.json").write_text(json.dumps(
        {"asset_id": "escape-arena", "deletable": True}))
    add_asset(root, "escape-arena", path="outside-arena",
              index_extra={"deletable": True}, make_folder=False)
    with Server(root) as srv:
        for asset_id in ("../custom-arena", "a/b", "..", ""):
            status, _, body = _post(
                srv, "/api/assets/delete",
                {"asset_id": asset_id, "confirm": True})
            assert status == 400, (asset_id, body)
        status, _, body = _post(
            srv, "/api/assets/delete",
            {"asset_id": "escape-arena", "confirm": True})
        assert status == 403, body
    assert outside.is_dir()
    assert "escape-arena" in index_ids(root)
    assert (root / "assets" / "themes" / "custom-arena").is_dir()


def test_delete_in_use_refused_409_with_count(tmp_path):
    root = picker_root(tmp_path)
    spec = root / "specs" / "approved" / "uses-custom.json"
    spec.parent.mkdir(parents=True)
    spec.write_text(json.dumps(
        {"video_id": "uses-custom",
         "visual_design": {"asset_id": "custom-arena"}}))
    manifest = (root / "batch_videos" / "batches" / "2026-12-24"
                / "manifest.json")
    manifest.parent.mkdir(parents=True)
    manifest.write_text(json.dumps({"variants": [
        {"video_id": "v1", "asset_id": "custom-arena"}]}))
    (root / "registry.json").write_text(json.dumps({"entries": [
        {"name": "v1", "asset_id": "custom-arena"}]}))
    with Server(root) as srv:
        status, _, body = _post(
            srv, "/api/assets/delete",
            {"asset_id": "custom-arena", "confirm": True})
    assert status == 409, body
    data = json.loads(body)
    assert data["count"] == 3
    assert data["in_use_breakdown"] == {
        "specs": 1, "manifests": 1, "registry": 1, "total": 3}
    # Nothing removed: folder, index entry, spec all stay.
    assert (root / "assets" / "themes" / "custom-arena").is_dir()
    assert "custom-arena" in index_ids(root)
    assert spec.is_file() and manifest.is_file()


def test_delete_success_removes_folder_and_index_entry(tmp_path):
    root = picker_root(tmp_path)
    # deletable via index flag only (asset.json has no flag).
    add_asset(root, "flagged-arena", index_extra={"deletable": True})
    with Server(root) as srv:
        # created_by=reference-assets in asset.json only.
        status, _, body = _post(
            srv, "/api/assets/delete",
            {"asset_id": "custom-arena", "confirm": True})
        assert status == 200, body
        data = json.loads(body)
        assert data["deleted"] is True and data["folder_deleted"] is True
        status, _, body = _post(
            srv, "/api/assets/delete",
            {"asset_id": "flagged-arena", "confirm": True})
        assert status == 200, body
        status, _, body = srv.request("GET", "/api/assets")
        listed = [a["asset_id"] for a in json.loads(body)["assets"]]
    assert not (root / "assets" / "themes" / "custom-arena").exists()
    assert not (root / "assets" / "themes" / "flagged-arena").exists()
    assert index_ids(root) == ["astrolabe-reliquary", "spiked-ball-arena"]
    assert listed == ["astrolabe-reliquary", "spiked-ball-arena"]
    # No staging folders left behind.
    leftovers = [p.name for p in (root / "assets" / "themes").iterdir()
                 if p.name.startswith(".delete-")]
    assert leftovers == []


def test_create_json_payload_asset_validation_existing(tmp_path):
    # Existing validation still applies to the picked asset.
    with pytest.raises(ValueError):
        review_server.validate_create_payload(
            tmp_path, {"count": 1, "asset_id": "../evil"})
    ok = review_server.validate_create_payload(
        tmp_path, {"count": 1, "asset_id": "spiked-ball-arena"})
    assert ok["asset_id"] == "spiked-ball-arena"
    # Unknown/unregistered asset is refused at create time.
    root = _spec_root(tmp_path / "spec-root")
    with Server(root) as srv:
        status, _, body = _post(srv, "/api/create-jsons", {
            "count": 1, "seed_name": "delta", "date": "2026-12-24",
            "asset_id": "nope-arena"})
    assert status == 400, body
    assert "no visual assets remain" in json.loads(body)["error"]


def test_asset_picker_layout_css():
    import review_ui
    css = review_ui.DASHBOARD_CSS
    js = review_ui.DASHBOARD_JS
    # Compact multi-column grid, fixed-height cards.
    assert "minmax(min(252px, 100%), 1fr)" in css
    assert "height: 238px" in css
    # Portrait thumbnail, whole arena visible, strong selected state.
    assert "aspect-ratio: 9 / 16" in css
    assert "object-fit: contain" in css
    assert ".asset-choice:has(input:checked)" in css
    assert "box-shadow: 0 0 0 1px var(--accent)" in css
    assert ".asset-selected-check" in css
    # Delete trash top-right on every card.
    assert ".asset-choice .asset-delete" in css
    assert "position: absolute; top: 8px; right: 8px" in css
    assert ".asset-duplicate" in css
    assert ".asset-add-panel" in css
    # Aligned create form + dark date input.
    assert ".create-form-grid" in css
    assert 'input[type="date"]' in css
    assert "color-scheme: dark" in css
    # Home-only header controls hidden off pipeline view.
    assert 'body:not([data-view="pipeline"]) .search-wrap' in css
    assert 'body:not([data-view="pipeline"]) #delete-rejected' in css
    assert "document.body.dataset.view = viewName" in js
    # Search/filter + click-card-selects wiring.
    assert "function filterAssets()" in js
    assert "data-asset-filter" in js
    assert "card.querySelector('.create-asset')" in js
    # Assign-music row block-level; will-create line clears it.
    assert "#view-create .pick" in css
    assert "#create-preview" in css
    assert "clear: both" in css


def test_duplicate_and_register_asset(tmp_path):
    root = picker_root(tmp_path)
    with Server(root) as srv:
        status, _, body = _post(srv, "/api/assets/add", {
            "mode": "duplicate", "source_asset_id": "spiked-ball-arena",
            "name": "My Arena"})
        assert status == 200, body
        assert json.loads(body)["asset_id"] == "my-arena"
        # Duplicate id refused.
        status, _, body = _post(srv, "/api/assets/add", {
            "mode": "duplicate", "source_asset_id": "spiked-ball-arena",
            "name": "My Arena"})
        assert status == 409, body
        # Unregistered folder register.
        folder = root / "assets" / "themes" / "loose-arena"
        folder.mkdir(parents=True)
        (folder / "theme.py").write_text("# theme\n")
        (folder / "asset.json").write_text(json.dumps({
            "asset_id": "loose-arena", "name": "Loose Arena",
            "description": "loose", "main_asset": "mover",
            "physics_binding": {"mechanic": "loose_mechanic"},
            "tags": []}))
        status, _, body = srv.request("GET", "/api/assets")
        assert [u["folder"] for u in json.loads(body)["unregistered"]] == ["loose-arena"]
        status, _, body = _post(srv, "/api/assets/add", {
            "mode": "register", "folder": "loose-arena"})
        assert status == 200, body
        # Preview fallback for asset with no prototypes.
        status, headers, body = srv.request(
            "GET", "/asset-preview/loose-arena/opening_scene.png")
        assert status == 200
        assert b"<svg" in body
    assert "my-arena" in index_ids(root)
    assert "loose-arena" in index_ids(root)
    meta = json.loads((root / "assets" / "themes" / "my-arena"
                       / "asset.json").read_text())
    assert meta["asset_id"] == "my-arena" and meta["name"] == "My Arena"
    assert (root / "assets" / "themes" / "my-arena" / "theme.py").is_file()


def test_deleted_default_falls_back(tmp_path):
    root = picker_root(tmp_path)
    # Delete default, picker default becomes first available.
    review_server.delete_asset(root, "spiked-ball-arena", True)
    items = review_server.asset_picker_items(root)
    assert review_server.default_asset_id(items) == "astrolabe-reliquary"
