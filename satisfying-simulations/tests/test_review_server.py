import http.client
import json
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import registry as reg  # noqa: E402
import review_server  # noqa: E402

MP4_BYTES = b"\x00\x00\x00\x18ftypmp42" + b"x" * 200


def make_root(tmp_path):
    entries = {}
    for name in ("alpha", "beta", "gamma"):
        e = reg.blank_entry(name, f"specs/approved/{name}.json")
        mp4 = tmp_path / "runs" / f"2026-12-24_{name}" / "exports" \
            / f"{name}.mp4"
        mp4.parent.mkdir(parents=True)
        mp4.write_bytes(MP4_BYTES)
        e["rendered_mp4"] = f"runs/2026-12-24_{name}/exports/{name}.mp4"
        e["mutation"] = f"change for {name}"
        entries[name] = e
    # escape attempt: recorded path outside the root
    evil = reg.blank_entry("evil", None)
    evil["rendered_mp4"] = "../outside.mp4"
    entries["evil"] = evil
    (tmp_path.parent / "outside.mp4").write_bytes(MP4_BYTES)
    reg.save_registry(entries, tmp_path)
    return tmp_path


class Server:
    def __enter__(self):
        self.httpd = review_server.make_server(
            self.root, port=0, command_runner=self.command_runner)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever,
                                       daemon=True)
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.httpd.shutdown()
        self.httpd.server_close()

    def __init__(self, root, command_runner=None):
        self.root = root
        self.command_runner = command_runner

    def request(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port,
                                          timeout=5)
        conn.request(method, path, body=body, headers=headers or {})
        resp = conn.getresponse()
        data = resp.read()
        conn.close()
        return resp.status, dict(resp.getheaders()), data

    def decide(self, payload):
        return self.request(
            "POST", "/api/decide", body=json.dumps(payload),
            headers={"Content-Type": "application/json"})


def decisions(root):
    return {name: e["review"] for name, e in
            reg.load_registry(root / "registry.json").items()}


def test_page_lists_entries_with_video_and_controls(tmp_path):
    root = make_root(tmp_path)
    with Server(root) as srv:
        status, _, body = srv.request("GET", "/")
    page = body.decode()
    assert status == 200
    for name in ("alpha", "beta", "gamma"):
        assert name in page
        assert f'src="/video/{name}?v=' in page  # cache-busted
    assert "<video controls" in page
    assert "Approve" in page and "Request revision" in page
    assert 'class="bulk"' in page  # bulk checkboxes for awaiting
    assert "Awaiting review: 4" in page


def test_post_approve_reject_revise_updates_registry_and_md(tmp_path):
    root = make_root(tmp_path)
    with Server(root) as srv:
        status, _, body = srv.decide(
            {"names": ["alpha"], "decision": "approved", "comment": ""})
        assert status == 200
        assert json.loads(body)["updated"] == ["alpha"]
        status, _, _ = srv.decide(
            {"names": ["beta"], "decision": "rejected",
             "comment": "too slow"})
        assert status == 200
        status, _, _ = srv.decide(
            {"names": ["gamma"], "decision": "revise_requested",
             "comment": "sword <faster> & \"bigger\" balls!!"})
        assert status == 200
        # page re-renders with escaped comment, no raw HTML injection
        status, _, body = srv.request("GET", "/")
        page = body.decode()
    r = decisions(root)
    assert r["alpha"]["decision"] == "approved"
    assert r["alpha"]["decided_at"]
    assert r["beta"]["decision"] == "rejected"
    assert r["beta"]["comment"] == "too slow"
    assert r["gamma"]["decision"] == "revise_requested"
    # verbatim in registry, escaped in HTML
    assert r["gamma"]["comment"] == 'sword <faster> & "bigger" balls!!'
    assert "sword &lt;faster&gt; &amp;" in page
    assert "sword <faster>" not in page
    md = (root / "review.md").read_text()
    assert "revise_requested" in md and "too slow" in md
    assert (root / "review.html").exists()


def test_bulk_approve(tmp_path):
    root = make_root(tmp_path)
    with Server(root) as srv:
        status, _, body = srv.decide(
            {"names": ["alpha", "beta"], "decision": "approved"})
    assert status == 200
    assert json.loads(body)["updated"] == ["alpha", "beta"]
    r = decisions(root)
    assert r["alpha"]["decision"] == r["beta"]["decision"] == "approved"
    assert r["gamma"]["decision"] == "awaiting_review"


def test_invalid_decision_and_missing_comment_are_400(tmp_path):
    root = make_root(tmp_path)
    with Server(root) as srv:
        for payload in (
                {"names": ["alpha"], "decision": "upload_now"},
                {"names": ["alpha"], "decision": "awaiting_review"},
                {"names": [], "decision": "approved"},
                {"names": ["gamma"], "decision": "revise_requested",
                 "comment": "   "},
                {"names": ["nope"], "decision": "approved"}):
            status, _, body = srv.decide(payload)
            assert status == 400, payload
            assert "error" in json.loads(body)
    r = decisions(root)
    assert all(v["decision"] == "awaiting_review" for v in r.values())


def test_video_range_and_full(tmp_path):
    root = make_root(tmp_path)
    with Server(root) as srv:
        status, headers, body = srv.request("GET", "/video/alpha")
        assert status == 200
        assert body == MP4_BYTES
        assert headers["Accept-Ranges"] == "bytes"
        status, headers, body = srv.request(
            "GET", "/video/alpha", headers={"Range": "bytes=10-19"})
        assert status == 206
        assert body == MP4_BYTES[10:20]
        assert headers["Content-Range"] == \
            f"bytes 10-19/{len(MP4_BYTES)}"
        status, headers, body = srv.request(
            "GET", "/video/alpha", headers={"Range": "bytes=-5"})
        assert status == 206
        assert body == MP4_BYTES[-5:]
        status, _, _ = srv.request(
            "GET", "/video/alpha",
            headers={"Range": f"bytes={len(MP4_BYTES) + 10}-"})
        assert status == 416


def test_video_path_escape_refused(tmp_path):
    root = make_root(tmp_path)
    with Server(root) as srv:
        status, _, _ = srv.request("GET", "/video/evil")
        assert status == 403
        status, _, _ = srv.request("GET", "/video/..%2Foutside")
        assert status == 404
        status, _, _ = srv.request("GET", "/video/unknown-name")
        assert status == 404


def test_binds_localhost_only(tmp_path):
    root = make_root(tmp_path)
    httpd = review_server.make_server(root, port=0)
    try:
        assert httpd.server_address[0] == "127.0.0.1"
    finally:
        httpd.server_close()


def delete(srv, payload):
    return srv.request("POST", "/api/delete", body=json.dumps(payload),
                       headers={"Content-Type": "application/json"})


def test_delete_removes_files_and_entry_keeps_spec(tmp_path):
    root = make_root(tmp_path)
    spec = root / "specs/approved/alpha.json"
    spec.parent.mkdir(parents=True)
    spec.write_text("{}")
    with Server(root) as srv:
        status, _, body = srv.request("GET", "/")
        assert 'data-delete="1"' in body.decode()
        assert "delete spec JSON too" in body.decode()
        assert "Delete all rejected" in body.decode()
        status, _, body = delete(srv, {"names": ["alpha"]})
    assert status == 200
    result = json.loads(body)["results"][0]
    assert result["outcome"] == "removed" and result["bytes_freed"] > 0
    assert not (root / "runs/2026-12-24_alpha").exists()
    assert spec.exists()
    assert "alpha" not in reg.load_registry(root / "registry.json")


def test_delete_with_spec_too(tmp_path):
    root = make_root(tmp_path)
    spec = root / "specs/approved/beta.json"
    spec.parent.mkdir(parents=True)
    spec.write_text("{}")
    with Server(root) as srv:
        status, _, _ = delete(srv, {"names": ["beta"],
                                    "delete_spec": True})
    assert status == 200
    assert not spec.exists()
    assert not (root / "runs/2026-12-24_beta").exists()


def test_delete_uploaded_keeps_tombstone(tmp_path):
    root = make_root(tmp_path)
    entries = reg.load_registry(root / "registry.json")
    entries["gamma"]["youtube"] = {
        "status": "uploaded", "video_id": "abc123",
        "url": "https://youtube.com/shorts/abc123"}
    reg.save_registry(entries, root)
    with Server(root) as srv:
        status, _, body = delete(srv, {"names": ["gamma"],
                                       "delete_spec": True})
    assert status == 200
    assert json.loads(body)["results"][0]["outcome"] == "tombstone"
    e = reg.load_registry(root / "registry.json")["gamma"]
    assert e["files_deleted"] is True and e["deleted_at"]
    assert e["rendered_mp4"] is None and e["spec_path"] is None
    assert e["youtube"]["url"] == "https://youtube.com/shorts/abc123"
    assert not (root / "runs/2026-12-24_gamma").exists()
    # sync does not resurrect files or drop the tombstone
    reg.cmd_sync(root)
    e = reg.load_registry(root / "registry.json")["gamma"]
    assert e["files_deleted"] is True
    assert e["youtube"]["status"] == "uploaded"


def test_delete_path_escape_refused_and_unknown_404(tmp_path):
    root = make_root(tmp_path)
    with Server(root) as srv:
        status, _, body = delete(srv, {"names": ["evil"]})
        assert status == 400
        assert "error" in json.loads(body)
        status, _, _ = delete(srv, {"names": ["nope"]})
        assert status == 404
    assert (tmp_path.parent / "outside.mp4").exists()
    assert "evil" in reg.load_registry(root / "registry.json")


def wait_jobs(srv, timeout=5):
    import time
    deadline = time.time() + timeout
    while time.time() < deadline:
        _, _, body = srv.request("GET", "/api/jobs")
        jobs = json.loads(body)["jobs"]
        if jobs and all(j["status"] in ("done", "failed") for j in jobs):
            return jobs
        time.sleep(0.05)
    raise AssertionError("jobs did not finish")


def test_control_panel_sections_and_blocked_instagram(tmp_path):
    root = make_root(tmp_path)
    entries = reg.load_registry(root / "registry.json")
    spec_only = reg.blank_entry("delta", "specs/approved/delta.json")
    entries["delta"] = spec_only
    reg.save_registry(entries, root)
    with Server(root) as srv:
        status, _, body = srv.request("GET", "/")
    page = body.decode()
    assert status == 200
    for label in ("JSONs awaiting render", "Awaiting review",
                  "Approved — awaiting upload", "Uploaded",
                  "Rejected / superseded", "Render video",
                  "Upload YouTube", "blocked (Meta OAuth)"):
        assert label in page, label
    assert "disabled" in page  # instagram buttons blocked, no Meta OAuth


def test_render_job_with_fake_command(tmp_path):
    root = make_root(tmp_path)
    entries = reg.load_registry(root / "registry.json")
    entries["delta"] = reg.blank_entry("delta", "specs/approved/delta.json")
    reg.save_registry(entries, root)
    calls = []

    def fake(argv, cwd):
        calls.append(argv)
        # simulate build_video.py creating the run export
        run = root / "runs/2026-12-24_delta/exports"
        run.mkdir(parents=True)
        (run / "delta.mp4").write_bytes(MP4_BYTES)
        return 0, "rendered"

    with Server(root, command_runner=fake) as srv:
        status, _, body = srv.request(
            "POST", "/api/job",
            body=json.dumps({"action": "render", "names": ["delta"]}),
            headers={"Content-Type": "application/json"})
        assert status == 202
        jobs = wait_jobs(srv)
    assert jobs[0]["status"] == "done"
    assert "build_video.py" in " ".join(calls[0])
    e = reg.load_registry(root / "registry.json")["delta"]
    assert e["rendered_mp4"].endswith("delta.mp4")


def test_upload_job_sets_approved_and_uses_fake_uploader(tmp_path):
    root = make_root(tmp_path)
    calls = []

    def fake(argv, cwd):
        calls.append(argv)
        return 0, '{"video_id": "fake123", "url": "https://youtube.com/shorts/fake123"}'

    with Server(root, command_runner=fake) as srv:
        status, _, _ = srv.request(
            "POST", "/api/job",
            body=json.dumps({"action": "upload_youtube",
                             "names": ["alpha"]}),
            headers={"Content-Type": "application/json"})
        assert status == 202
        jobs = wait_jobs(srv)
        # instagram upload refused while Meta OAuth missing
        status, _, body = srv.request(
            "POST", "/api/job",
            body=json.dumps({"action": "upload_instagram",
                             "names": ["beta"]}),
            headers={"Content-Type": "application/json"})
        assert status == 400
        assert "blocked" in json.loads(body)["error"]
    assert jobs[0]["status"] == "done"
    assert "youtube-uploader/publish.py" in " ".join(calls[0])
    r = decisions(root)
    assert r["alpha"]["decision"] == "approved"  # upload click = approval


def test_edit_title_caption_saved(tmp_path):
    root = make_root(tmp_path)
    with Server(root) as srv:
        status, _, body = srv.request(
            "POST", "/api/edit",
            body=json.dumps({"name": "alpha", "title": "new title #Shorts",
                             "caption": "story line\n\n#Shorts"}),
            headers={"Content-Type": "application/json"})
    assert status == 200
    e = reg.load_registry(root / "registry.json")["alpha"]
    assert e["title"] == "new title #Shorts"
    assert e["caption"].startswith("story line")


def test_polish_empty_sections_and_idle_jobs(tmp_path):
    root = make_root(tmp_path)
    with Server(root) as srv:
        status, _, body = srv.request("GET", "/")
    page = body.decode()
    assert status == 200
    # empty sections collapse to one compact line, no grid/none block
    assert 'class="empty"><h2>Uploaded (0)' in page
    assert 'class="empty"><h2>Rejected / superseded (0)' in page
    assert "<p class=muted>none</p>" not in page
    # delete-all-rejected disabled with reason at 0 rejected
    assert 'id="delete-rejected" disabled' in page
    assert 'title="No rejected videos"' in page
    # idle job status visible in header
    assert '<div id="jobs">Jobs: idle</div>' in page
    # bulk controls exist where checkboxes are shown (awaiting review)
    assert "Approve selected" in page and "Reject selected" in page
    assert 'class="bulk"' in page
    # story caption label explains unrelated-by-design
    assert "Story caption (by design, unrelated to video)" in page
    # humanized statuses, no raw not_uploaded
    assert "YouTube: not uploaded" in page
    assert "not_uploaded" not in page


def test_polish_uploaded_tombstone_card(tmp_path):
    root = make_root(tmp_path)
    entries = reg.load_registry(root / "registry.json")
    e = entries["gamma"]
    e["youtube"] = {"status": "uploaded", "video_id": "abc123",
                    "url": "https://youtube.com/shorts/abc123",
                    "uploaded_at": "2026-12-23T05:00:00+00:00"}
    e["caption_story"] = "Great Emu War (1932)"
    e["files_deleted"] = True
    e["cleaned"] = True
    e["deleted_at"] = "2026-12-23T05:58:29+00:00"
    e["rendered_mp4"] = None
    e["mutation"] = "-"
    e["review"]["decision"] = "approved"
    e["review"]["decided_at"] = "2026-12-23T04:00:00+00:00"
    reg.save_registry(entries, root)
    with Server(root) as srv:
        status, _, body = srv.request("GET", "/")
    page = body.decode()
    assert status == 200
    card = page.split('data-name="gamma"')[1].split("</article>")[0]
    # no cleanup button, no bulk checkbox, no editable title/caption
    assert "Cleanup files" not in card
    assert 'class="bulk"' not in card
    assert 'class="title"' not in card
    assert 'class="caption"' not in card
    assert "Save title/caption" not in card
    # read-only story caption with by-design label
    assert "Story caption (by design, unrelated to video)" in card
    assert "Great Emu War (1932)" in card
    # upload badge links with platform + id; bare "-" description hidden
    assert "YouTube · abc123" in card
    assert '<p class="change">-</p>' not in card
    # dates shown
    assert "decided 2026-12-23" in card
    assert "YouTube uploaded 2026-12-23" in card
    assert "files deleted 2026-12-23" in card


def _spec_root(tmp_path):
    """Root with one real spec (seed fixture) awaiting render."""
    import shutil
    root = tmp_path
    spec_src = (Path(__file__).resolve().parents[1] / "batch_videos"
                / "tests" / "seed_fixture.json")
    spec = json.loads(spec_src.read_text())
    spec["video_id"] = "delta"
    spec["output_name"] = "delta.mp4"
    spec_dir = root / "batch_videos" / "batches" / "2026-12-23" / "specs"
    spec_dir.mkdir(parents=True)
    (spec_dir / "delta.json").write_text(json.dumps(spec, indent=2))
    (root / "batch_videos" / "caption_bank.md").write_text(
        "# bank\n\n## Ready\n- Story one.\n- Story two.\n\n## Used\n")
    # validator + variants code, as on the Mac
    real = Path(__file__).resolve().parents[1]
    shutil.copytree(real / "src", root / "src")
    shutil.copytree(real / "batch_videos", root / "batch_videos",
                    dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns(
                        "batches", "tests", "__pycache__"))
    entry = reg.blank_entry("delta", str(spec_dir / "delta.json"))
    entry["title"] = "delta #Shorts"
    entry["caption_story"] = "Story one."
    reg.save_registry({"delta": entry}, root)
    return root


def _post(srv, path, payload):
    return srv.request("POST", path, body=json.dumps(payload),
                       headers={"Content-Type": "application/json"})


def test_failed_render_badge_error_and_retry(tmp_path):
    root = _spec_root(tmp_path)
    entries = reg.load_registry(root / "registry.json")
    entries["delta"]["render"] = {
        "status": "failed",
        "error": "seed search found no valid candidate (40 tried)"}
    reg.save_registry(entries, root)
    with Server(root) as srv:
        status, _, body = srv.request("GET", "/")
    page = body.decode()
    assert status == 200
    assert "render failed" in page
    assert "seed search found no valid candidate" in page
    assert "Retry render" in page
    # pipeline stages + search/sort present
    for label in ("JSON", "Review", "Upload", "Done",
                  'id="search"', 'id="sort"', "data-filter-section"):
        assert label in page, label


def test_param_edit_validates_and_saves(tmp_path):
    root = _spec_root(tmp_path)
    with Server(root) as srv:
        status, _, body = _post(srv, "/api/params", {
            "name": "delta",
            "params": {"sword_speed_multiplier": 2.0,
                       "gravity_y": 1500, "motion_profile": "sine"}})
        assert status == 200, body
        # invalid value rejected with message
        status, _, body = _post(srv, "/api/params", {
            "name": "delta", "params": {"sword_speed_multiplier": 99}})
        assert status == 400
        assert "sword speed" in json.loads(body)["error"]
        # raw JSON: bad json and wrong video_id rejected
        status, _, _ = _post(srv, "/api/raw-json",
                             {"name": "delta", "text": "{nope"})
        assert status == 400
    spec = json.loads((root / "batch_videos/batches/2026-12-23/specs"
                       / "delta.json").read_text())
    assert spec["user_overrides"]["blade_angular_speed_multiplier"] == 2.0
    assert spec["simulation"]["gravity"]["y"] == 1500
    blade = next(s for s in spec["simulation"]["sensors"]
                 if s["id"] == "blade")
    assert blade["speed_profile"]["type"] == "sine"


def test_duplicate_next_variant_seed_story_hashtags(tmp_path):
    root = _spec_root(tmp_path)
    with Server(root) as srv:
        status, _, body = _post(srv, "/api/duplicate", {"name": "delta"})
        assert status == 200, body
        assert json.loads(body)["name"] == "delta-copy"
        status, _, body = _post(srv, "/api/next-variant",
                                {"name": "delta",
                                 "mutation": "gravity-heavy"})
        assert status == 200, body
        assert json.loads(body)["name"] == "delta-gravity-heavy"
        status, _, body = _post(srv, "/api/mark-seed", {"name": "delta"})
        assert status == 200
        status, _, body = _post(srv, "/api/next-story", {"name": "delta"})
        assert status == 200
        status, _, body = _post(srv, "/api/hashtags",
                                {"name": "delta",
                                 "hashtags": "#Shorts #physics"})
        assert status == 200
        status, _, _ = _post(srv, "/api/hashtags",
                             {"name": "delta", "hashtags": "no-hash"})
        assert status == 400
    entries = reg.load_registry(root / "registry.json")
    assert "delta-copy" in entries and "delta-gravity-heavy" in entries
    seed = json.loads((root / "batch_videos/last_seed.json").read_text())
    assert seed["video_id"] == "delta"
    assert entries["delta"]["caption_story"] == "Story two."
    assert entries["delta"]["hashtags"] == "#Shorts #physics"


def test_cancel_queued_job(tmp_path):
    root = make_root(tmp_path)
    jobs = review_server.JobQueue(root, command_runner=lambda a, c: (0, ""))
    job = {"id": "abc123", "action": "render", "name": "alpha",
           "status": "queued", "log": "", "created_at": 0, "commands": []}
    jobs.jobs["abc123"] = job
    assert jobs.cancel("abc123")["status"] == "cancelled"
    try:
        jobs.cancel("abc123")
        raise AssertionError("second cancel should fail")
    except ValueError:
        pass
