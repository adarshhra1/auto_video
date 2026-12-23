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
                        {"mutations": ["nope-not-real"]},
                        {"mutations": ["gravity-heavy"], "count": 5},
                        {"mutations": "gravity-heavy"}):
            status, _, body = _post(srv, "/api/create-jsons", payload)
            assert status == 400, (payload, body)
        # caption bank in fixture has 2 Ready; count 3 must refuse
        status, _, body = _post(srv, "/api/create-jsons", {"count": 3})
        assert status == 400 and "caption bank" in json.loads(body)["error"]


def test_create_jsons_mutations_and_plan_job(tmp_path):
    root = _spec_root(tmp_path)
    calls = []

    def runner(argv, cwd):
        calls.append(argv)
        return 0, "planned ok"

    with Server(root, command_runner=runner) as srv:
        status, _, body = _post(
            srv, "/api/create-jsons", {"mutations": ["gravity-heavy"]})
        assert status == 200, body
        data = json.loads(body)
        assert data["mode"] == "mutations"
        assert data["created"][0]["name"] == "delta-gravity-heavy"
        status, _, body = _post(
            srv, "/api/create-jsons",
            {"count": 2, "date": "2026-12-24"})
        assert status == 202, body
        assert json.loads(body)["mode"] == "plan"
        # wait for the queued plan job to run through the fake runner
        for _ in range(50):
            _, _, body = srv.request("GET", "/api/jobs")
            jobs = json.loads(body)["jobs"]
            if jobs and jobs[0]["status"] in ("done", "failed"):
                break
            threading.Event().wait(0.1)
    assert calls, "plan job never ran"
    argv = calls[0]
    assert argv[1:] == ["batch_videos/runner.py", "plan",
                        "--date", "2026-12-24", "--count", "2"]
    entries = reg.load_registry(root / "registry.json")
    assert "delta-gravity-heavy" in entries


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
