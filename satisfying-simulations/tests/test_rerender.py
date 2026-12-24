"""Re-render regression tests (2026-12-23).

Bug: physics edit in dashboard + Re-render instantly showed rendered
and kept the old video, because runner.execute skipped done renders
and parameter edits never marked the render stale.
"""
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import registry as reg  # noqa: E402
import review_server  # noqa: E402
from batch_videos import runner  # noqa: E402
from test_review_server import MP4_BYTES, Server, _post, _spec_root, wait_jobs  # noqa: E402


def _batch_fixture(tmp_path, monkeypatch):
    root = tmp_path / "sim"
    batch = root / "batch_videos"
    date = "2026-12-23"
    spec_dir = batch / "batches" / date / "specs"
    spec_dir.mkdir(parents=True)
    spec = {"video_id": "delta", "simulation": {}}
    spec_path = spec_dir / "delta.json"
    spec_path.write_text(json.dumps(spec))
    sha = runner.spec_sha256(spec_path)
    run_dir = root / "runs" / f"{date}_delta"
    (run_dir / "exports").mkdir(parents=True)
    video = run_dir / "exports" / "delta.mp4"
    video.write_bytes(b"old")
    entry = {
        "index": 1, "video_id": "delta", "title": "delta #Shorts",
        "change": "x", "changed_parameters": {},
        "spec_path": str(spec_path), "spec_sha256": sha,
        "rendered_spec_sha256": sha, "caption_story": "Story.",
        "video_path": str(video),
        "render": {"status": "done", "run_dir": str(run_dir),
                   "rendered_spec_sha256": sha,
                   "rendered_at": "2026-12-23T07:00:00+00:00"},
        "youtube": {"status": "pending", "video_id": None, "url": None},
        "instagram": {"status": "pending", "media_id": None, "url": None},
        "cleanup": {"status": "pending"},
        "review": {"decision": "awaiting_review"},
        "upload_gate": {"status": "pending"},
    }
    manifest = {"date": date, "seed_video_id": "seed",
                "seed_spec_path": str(spec_path), "count": 1,
                "next_seed_video_id": "delta", "variants": [entry]}
    (batch / "batches" / date / "manifest.json").write_text(
        json.dumps(manifest))
    (batch / "caption_bank.md").write_text(
        "# bank\n\n## Used\n\n## Ready\n- Story.\n")
    monkeypatch.setattr(runner, "ROOT", root)
    monkeypatch.setattr(runner, "BATCH", batch)
    monkeypatch.setattr(runner, "REPO", tmp_path)
    monkeypatch.setattr(runner, "_ffprobe_ok", lambda p: Path(p).is_file())
    return root, batch, date, entry, video


def test_force_render_reruns_pipeline_when_already_done(tmp_path, monkeypatch):
    root, batch, date, entry, video = _batch_fixture(tmp_path, monkeypatch)
    calls = []
    seen_during = {}

    def fake_run(cmd, cwd):
        calls.append(cmd)
        m = json.loads((batch / "batches" / date / "manifest.json").read_text())
        seen_during.update(m["variants"][0])
        video.write_bytes(b"new-render")
        return subprocess.CompletedProcess(cmd, 0, "ok", "")

    monkeypatch.setattr(runner, "_run", fake_run)
    # Without force: resumable execute skips the done render.
    runner.execute(date, count=1, render_only=True, only_ids={"delta"})
    assert calls == []
    # Render click (force): full pipeline runs again.
    out = runner.execute(date, count=1, render_only=True,
                         only_ids={"delta"}, force_render=True)
    assert len(calls) == 1 and "build_video.py" in " ".join(calls[0])
    # During the run the manifest said running with no video_path.
    assert seen_during["render"]["status"] == "running"
    assert seen_during["video_path"] is None
    v = out["variants"][0]
    assert v["render"]["status"] == "done"
    assert v["render"]["rendered_spec_sha256"] == v["spec_sha256"]
    assert v["render"]["rendered_at"]
    assert video.read_bytes() == b"new-render"


def test_stale_render_blocks_upload_in_runner(tmp_path, monkeypatch):
    root, batch, date, entry, video = _batch_fixture(tmp_path, monkeypatch)
    mpath = batch / "batches" / date / "manifest.json"
    m = json.loads(mpath.read_text())
    m["variants"][0]["spec_sha256"] = "0" * 64  # edited after render
    m["variants"][0]["review"]["decision"] = "approved"
    mpath.write_text(json.dumps(m))
    calls = []
    monkeypatch.setattr(runner, "_run",
                        lambda cmd, cwd: calls.append(cmd) or
                        subprocess.CompletedProcess(cmd, 0, "", ""))
    out = runner.execute(date, count=1, only_ids={"delta"},
                         platforms=("youtube",))
    # Stale spec triggers re-render first, then upload may proceed only
    # with the fresh render; it must never upload the stale MP4 as-is.
    assert calls and "build_video.py" in " ".join(calls[0])
    assert out["variants"][0]["render"]["status"] == "done"


def _rendered_spec_root(tmp_path):
    root = _spec_root(tmp_path)
    entries = reg.load_registry(root / "registry.json")
    mp4 = root / "runs/2026-12-23_delta/exports/delta.mp4"
    mp4.parent.mkdir(parents=True)
    mp4.write_bytes(MP4_BYTES)
    spec_path = root / "batch_videos/batches/2026-12-23/specs/delta.json"
    sha = reg.spec_sha256_of(json.loads(spec_path.read_text()))
    entries["delta"]["rendered_mp4"] = str(mp4)
    entries["delta"]["spec_sha256"] = sha
    entries["delta"]["rendered_spec_sha256"] = sha
    entries["delta"]["render"] = {
        "status": "done", "error": None, "stale": False,
        "rendered_spec_sha256": sha,
        "rendered_at": "2026-12-23T07:00:00+00:00"}
    reg.save_registry(entries, root)
    manifest = {"date": "2026-12-23", "count": 1, "variants": [{
        "video_id": "delta", "spec_path": str(spec_path),
        "spec_sha256": sha, "rendered_spec_sha256": sha,
        "video_path": str(mp4),
        "render": dict(entries["delta"]["render"]),
        "youtube": {"status": "pending"},
        "instagram": {"status": "pending"},
        "review": {"decision": "awaiting_review"}}]}
    (root / "batch_videos/batches/2026-12-23/manifest.json").write_text(
        json.dumps(manifest))
    return root


def test_param_edit_marks_stale_badge_and_blocks_upload(tmp_path):
    root = _rendered_spec_root(tmp_path)
    calls = []
    with Server(root, command_runner=lambda a, c: calls.append(a) or (0, "ok")) as srv:
        status, _, body = _post(srv, "/api/params", {
            "name": "delta", "params": {"gravity_y": 999}})
        assert status == 200, body
        assert json.loads(body)["stale"] is True
        status, _, body = srv.request("GET", "/")
        page = body.decode()
        assert "parameters changed since render" in page
        assert "Re-render video" in page
        # Upload blocked until re-render.
        status, _, body = _post(srv, "/api/job", {
            "action": "upload_youtube", "names": ["delta"]})
        assert status == 400
        assert "re-render" in json.loads(body)["error"]
        # Render click passes --force-render to the runner.
        status, _, _ = _post(srv, "/api/job", {
            "action": "render", "names": ["delta"]})
        assert status == 202
        jobs = wait_jobs(srv)
    assert jobs[0]["status"] == "done"
    assert "--force-render" in calls[0]
    assert "--render-only" in calls[0]
    m = json.loads((root / "batch_videos/batches/2026-12-23"
                    / "manifest.json").read_text())
    assert m["variants"][0]["render"]["status"] == "stale"


def test_video_cache_busting_and_no_cache_headers(tmp_path):
    root = _rendered_spec_root(tmp_path)
    with Server(root) as srv:
        status, _, body = srv.request("GET", "/")
        page1 = body.decode()
        assert "/video/delta?v=2026-12-23T07%3A00%3A00%2B00%3A00" in page1
        status, headers, _ = srv.request("GET", "/video/delta?v=x")
        assert status == 200
        assert "no-store" in headers.get("Cache-Control", "")
    # New render timestamp -> different URL, browser cannot reuse old.
    entries = reg.load_registry(root / "registry.json")
    entries["delta"]["render"]["rendered_at"] = "2026-12-23T08:00:00+00:00"
    reg.save_registry(entries, root)
    page2 = review_server.render_page(root, [])
    assert "/video/delta?v=2026-12-23T08%3A00%3A00%2B00%3A00" in page2
