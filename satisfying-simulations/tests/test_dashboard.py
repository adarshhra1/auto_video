"""Dashboard redesign: sections, stat cards, drawer, create, settings."""
import http.client
import json
import re
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import registry as reg  # noqa: E402
import review_server  # noqa: E402
from test_review_server import Server, _post, _spec_root, make_root  # noqa: E402


def _page(root):
    with Server(root) as srv:
        status, _, body = srv.request("GET", "/")
    assert status == 200
    return body.decode()


def test_dashboard_sections_and_stat_cards(tmp_path):
    page = _page(make_root(tmp_path))
    for label in ("Home", "Jobs", "Caption Bank",
                  "Create JSONs", "Activity", "Settings",
                  "System", "Batches"):
        assert label in page, label
    for label in ("JSONs", "Rendering", "Awaiting review", "Approved",
                  "Uploaded", "Failed", "Caption bank", "Instagram"):
        assert label in page, label
    for view in ("view-pipeline", "view-jobs", "view-captions",
                 "view-create", "view-activity", "view-settings",
                 "view-system"):
        assert f'id="{view}"' in page, view
    # no external assets (upload links aside): no CDN/fonts/scripts
    assert "<script src" not in page
    assert '<link rel="stylesheet"' not in page
    assert "fonts.googleapis" not in page and "cdn" not in page.lower()
    assert "alert(" not in page  # toasts instead


def test_detail_drawer_controls_and_shortcuts(tmp_path):
    page = _page(_spec_root(tmp_path))
    for needle in ('class="card-drawer"', "data-open-drawer",
                   "timeline", "Spec SHA-256", "data-copy-text",
                   'id="shortcuts-modal"', "Keyboard shortcuts",
                   "toast-root", "progress"):
        assert needle in page, needle
    # drawer keeps full card control set
    for label in ("Save parameters", "Validate + save JSON",
                  "Duplicate JSON", "Create next variant JSON",
                  "Mark as seed", "Next story", "Save hashtags",
                  "Render video", "Delete"):
        assert label in page, label


def test_create_jsons_validation(tmp_path):
    root = _spec_root(tmp_path)
    with Server(root, command_runner=lambda a, c: (0, "planned")) as srv:
        for payload in ({"count": 0}, {"count": 51}, {"count": "3"},
                        {"count": 2, "date": "23-12-2026"},
                        {"count": 2, "date": "2026-02-30"},
                        {"count": 1, "mutations": ["nope-not-real"]},
                        {"count": 1, "combine": True},
                        {"count": 1, "combine": "yes",
                         "mutations": ["gravity-heavy"]},
                        {"mutations": ["gravity-heavy"]},
                        {"count": 1, "mutations": "gravity-heavy"}):
            status, _, body = _post(srv, "/api/create-jsons", payload)
            assert status == 400, (payload, body)
        # caption bank in fixture has 2 Ready; count 3 must refuse
        status, _, body = _post(srv, "/api/create-jsons", {"count": 3})
        assert status == 400 and "caption bank" in json.loads(body)["error"]


def test_side_press_create_catalog_uses_mover_speed(tmp_path):
    root = Path(__file__).resolve().parents[1]
    seed = json.loads((root / "specs" / "seed.json").read_text())
    review_server._apply_asset_to_spec(root, seed, "side-press")
    from batch_videos.variants import _catalog, generate_variants

    catalog = {item.slug for item in _catalog(seed)}
    assert "sword-slower" in catalog
    assert "sword-sine" not in catalog
    variant = generate_variants(
        seed, "2026-12-24", count=1,
        mutation_slugs=["sword-slower"])[0]
    assert "mover_frequency_hz" in variant["changed_parameters"]
    assert "blade_angular_speed_rad_per_s" not in variant["changed_parameters"]
    assert not review_server.validate_spec_dict(root, variant["spec"])


def test_create_jsons_runs_end_to_end_for_all_registered_assets(tmp_path):
    import shutil

    source = Path(__file__).resolve().parents[1]
    asset_ids = ("astrolabe-reliquary", "molten-glass-kiln",
                 "bottom-hammer", "side-press", "spring-plunger",
                 "orbiting-cutter")
    for asset_id in asset_ids:
        root = _spec_root(tmp_path / asset_id)
        (root / "assets").mkdir()
        shutil.copy2(source / "assets" / "index.json",
                     root / "assets" / "index.json")
        (root / "assets" / "themes").mkdir()
        shutil.copytree(source / "assets" / "themes" / asset_id,
                        root / "assets" / "themes" / asset_id)
        _expand_bank(root)
        result = review_server.record_create_jsons(root, [], {
            "count": 1,
            "seed_name": "delta",
            "date": "2026-12-24",
            "asset_id": asset_id,
        })
        created = result["created"]
        assert len(created) == 1
        spec_path = (root / "batch_videos" / "batches" / "2026-12-24"
                     / "specs" / f"{created[0]['name']}.json")
        generated = json.loads(spec_path.read_text())
        assert generated["visual_design"]["asset_id"] == asset_id
        assert not review_server.validate_spec_dict(root, generated)


def test_create_jsons_keeps_legacy_seed_flow_without_asset(tmp_path):
    root = _spec_root(tmp_path)
    result = review_server.record_create_jsons(root, [], {
        "count": 1,
        "seed_name": "delta",
        "date": "2026-12-24",
        "music_enabled": False,
    })
    assert result["count"] == 1
    assert result["asset_id"] is None


def test_asset_and_seed_mechanics_are_compatible_in_every_direction():
    root = Path(__file__).resolve().parents[1]
    base = json.loads((root / "specs" / "seed.json").read_text())
    assets = review_server.asset_catalog(root)
    from batch_videos.variants import _catalog, generate_variants

    for seed_asset in assets:
        seeded = json.loads(json.dumps(base))
        review_server._apply_asset_to_spec(root, seeded, seed_asset["asset_id"])
        for selected_asset in assets:
            spec = json.loads(json.dumps(seeded))
            review_server._apply_asset_to_spec(
                root, spec, selected_asset["asset_id"])
            assert not review_server.validate_spec_dict(root, spec), (
                seed_asset["asset_id"], selected_asset["asset_id"])
            for mutation in _catalog(spec):
                generated = generate_variants(
                    spec, "2026-12-24", count=1,
                    mutation_slugs=[mutation.slug])[0]["spec"]
                assert not review_server.validate_spec_dict(root, generated), (
                    seed_asset["asset_id"], selected_asset["asset_id"],
                    mutation.slug)


def _expand_bank(root, n=12):
    stories = "\n".join(f"- Unique story number {i} here."
                        for i in range(n))
    (root / "batch_videos" / "caption_bank.md").write_text(
        f"# bank\n\n## Ready\n{stories}\n\n## Used\n")


def test_create_jsons_count_is_always_total(tmp_path):
    root = _spec_root(tmp_path)
    _expand_bank(root)
    pool = ["sword-slower", "gravity-heavy", "sword-pulse",
            "palette-ember"]
    with Server(root) as srv:
        # 4 mutations + count 1 = exactly 1 (first selected)
        status, _, body = _post(srv, "/api/create-jsons", {
            "count": 1, "mutations": pool, "seed_name": "delta",
            "date": "2026-12-24"})
        assert status == 200, body
        data = json.loads(body)
        assert data["count"] == 1 and len(data["created"]) == 1
        assert data["created"][0]["mutations"] == ["sword-slower"]
        # count 8 with pool of 4 = each twice, unique names/titles
        status, _, body = _post(srv, "/api/create-jsons", {
            "count": 8, "mutations": pool, "seed_name": "delta",
            "date": "2026-12-25"})
        assert status == 200, body
        created = json.loads(body)["created"]
        assert len(created) == 8
        assert [c["mutations"][0] for c in created] == pool * 2
        assert len({c["name"] for c in created}) == 8
        assert len({c["title"] for c in created}) == 8
        assert len({c["caption_story"] for c in created}) == 8
        assert created[4]["cycle"] == 2
        assert "(take 2)" in created[4]["title"]
        # no mutations = full catalog pool from the top
        status, _, body = _post(srv, "/api/create-jsons", {
            "count": 3, "seed_name": "delta", "date": "2026-12-26"})
        assert status == 200, body
        created = json.loads(body)["created"]
        assert [c["mutations"][0] for c in created] == [
            "sword-slower", "sword-mid", "bounce-strong"]
        # page shows the new labels, toggle and live preview
        status, _, body = srv.request("GET", "/")
        page = body.decode()
        for needle in ("How many JSONs",
                       "Mutations to use (optional pool)",
                       "Combine selected mutations into each JSON",
                       'id="create-preview"', "Will create"):
            assert needle in page, needle
    entries = reg.load_registry(root / "registry.json")
    assert len(entries) == 1 + 1 + 8 + 3


def test_create_jsons_combine_applies_all_mutations(tmp_path):
    root = _spec_root(tmp_path)
    _expand_bank(root)
    with Server(root) as srv:
        status, _, body = _post(srv, "/api/create-jsons", {
            "count": 2, "combine": True, "seed_name": "delta",
            "mutations": ["gravity-heavy", "sword-pulse"],
            "date": "2026-12-24"})
        assert status == 200, body
        created = json.loads(body)["created"]
        assert len(created) == 2
        assert all(c["mutations"] == ["gravity-heavy", "sword-pulse"]
                   for c in created)
        assert len({c["title"] for c in created}) == 2
    for c in created:
        spec = json.loads((root / "batch_videos" / "batches"
                           / "2026-12-24" / "specs"
                           / f"{c['name']}.json").read_text())
        assert spec["simulation"]["gravity"]["y"] == 2150
        blade = next(s for s in spec["simulation"]["sensors"]
                     if s["id"] == "blade")
        assert blade["speed_profile"]["type"] == "pulse"


def test_settings_roundtrip_and_validation(tmp_path):
    root = make_root(tmp_path)
    with Server(root) as srv:
        status, _, body = srv.request("GET", "/api/settings")
        assert status == 200
        assert json.loads(body)["settings"]["default_privacy"] == "public"
        status, _, body = _post(srv, "/api/settings", {
            "default_privacy": "unlisted",
            "default_made_for_kids": True,
            "default_layout": "list"})
        assert status == 200, body
        for bad in ({"default_privacy": "everyone"},
                    {"default_layout": "masonry"},
                    {"default_made_for_kids": "yes"},
                    {"surprise": 1}, {}):
            status, _, _ = _post(srv, "/api/settings", bad)
            assert status == 400, bad
        # defaults show up in the page forms
        page = _page(root)
    saved = json.loads((root / "dashboard_settings.json").read_text())
    assert saved["default_privacy"] == "unlisted"
    assert 'value="unlisted" selected' in page
    assert 'id="set-layout"' in page


def test_stats_and_activity_endpoints(tmp_path):
    root = make_root(tmp_path)
    entries = reg.load_registry(root / "registry.json")
    entries["alpha"]["review"]["decision"] = "approved"
    entries["alpha"]["review"]["decided_at"] = "2026-12-23T10:00:00+00:00"
    reg.save_registry(entries, root)
    with Server(root) as srv:
        status, _, body = srv.request("GET", "/api/stats")
        assert status == 200
        stats = json.loads(body)
        assert stats["total"] == 4
        assert stats["approved"] == 1
        assert "instagram_ready" in stats
        status, _, body = srv.request("GET", "/api/activity")
        assert status == 200
        activity = json.loads(body)["activity"]
    assert any(e["kind"] == "decision" and e["name"] == "alpha"
               for e in activity)


def test_existing_endpoints_still_routed(tmp_path):
    root = make_root(tmp_path)
    with Server(root) as srv:
        for path in ("/", "/index.html", "/api/jobs",
                     "/api/caption-bank", "/api/system", "/api/entries",
                     "/api/settings", "/api/activity", "/api/stats"):
            status, _, _ = srv.request("GET", path)
            assert status == 200, path
        status, _, _ = srv.request("GET", "/api/nope")
        assert status == 404
        status, _, _ = _post(srv, "/api/nope", {})
        assert status == 404
    assert review_server.HOST == "127.0.0.1"
