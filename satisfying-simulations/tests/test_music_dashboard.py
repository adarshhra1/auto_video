"""Music dashboard + runner integration: fake pool only.

No real fetching, uploading, rendering or deleting used songs:
fetchers/command runners are fakes, and delete-used is only tested
for its confirm gate (success path is mocked).
"""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import music_integration as music_int  # noqa: E402
import registry as reg  # noqa: E402
import review_server  # noqa: E402
from test_review_server import Server, _post, _spec_root  # noqa: E402


def _track(i, status="available", assigned=None):
    return {
        "track_id": f"ncs:fake-{i}", "title": f"Fake Song {i}",
        "artist": f"Artist {i}", "source": "ncs",
        "source_url": f"https://ncs.io/fake-{i}",
        "credit_text": f"Song: Fake Song {i}\nMusic provided by "
                       f"NoCopyrightSounds\nFree Download/Stream: "
                       f"https://ncs.io/fake-{i}",
        "licence": "NCS free use with credit",
        "file_path": f"music_pool/ncs_fake-{i}.mp3",
        "sha256": f"{i:064d}", "bpm": 128.0 + i,
        "beat_times": [j * 0.469 for j in range(240)],
        "duration_s": 120.0,
        "status": status, "assigned_video": assigned,
        "assigned_videos": [assigned] if assigned else [],
        "upload_count": 0, "last_uploaded_at": None,
        "uploaded_video_ids": [],
        "downloaded_at": "2026-12-23T00:00:00+00:00",
        "used_at": None, "genre": "house",
        "intensity_curve": [0.15] * 40 + [0.85] * 80,
        "onset_density_curve": [1.0] * 40 + [6.0] * 80,
        "profile_version": 1, "analysis_method": "fake",
    }


def _write_pool(root, tracks):
    pool = Path(root) / "music_pool"
    pool.mkdir(parents=True, exist_ok=True)
    for t in tracks:
        (pool / Path(t["file_path"]).name).write_bytes(b"ID3" + b"x" * 100)
    (pool / "ledger.json").write_text(json.dumps({
        "version": 1, "cap": 10, "tracks": tracks,
        "deleted_history": [], "fetch_log": []}, indent=2))
    return pool


def _ledger(root):
    return json.loads((Path(root) / "music_pool" / "ledger.json").read_text())


def _expand_bank(root, n=12):
    stories = "\n".join(f"- Unique story number {i} here."
                        for i in range(n))
    (Path(root) / "batch_videos" / "caption_bank.md").write_text(
        f"# bank\n\n## Ready\n{stories}\n\n## Used\n")


def _music_root(tmp_path, n_tracks=3):
    root = _spec_root(tmp_path)
    _expand_bank(root)
    _write_pool(root, [_track(i) for i in range(n_tracks)])
    return root


def _create(srv, count=1, date="2026-12-24", **extra):
    status, _, body = _post(srv, "/api/create-jsons", {
        "count": count, "seed_name": "delta", "date": date, **extra})
    assert status == 200, body
    return json.loads(body)


def test_create_jsons_assigns_music_spec_manifest_caption(tmp_path):
    root = _music_root(tmp_path, 3)
    with Server(root) as srv:
        data = _create(srv, count=2)
    created = data["created"]
    assert all(c["music"]["enabled"] for c in created)
    track_ids = [c["music"]["track_id"] for c in created]
    assert len(set(track_ids)) == 2
    manifest = json.loads((root / "batch_videos/batches/2026-12-24"
                           / "manifest.json").read_text())
    for variant, c in zip(manifest["variants"], created):
        assert variant["music_track_id"] == c["music"]["track_id"]
        spec = json.loads(Path(variant["spec_path"]).read_text())
        assert spec["music"]["enabled"] is True
        assert spec["music"]["track_id"] == variant["music_track_id"]
        assert spec["music"]["sync_mode"] == "calm-chaos"
        for kind in ("youtube", "instagram"):
            caption = (root / "batch_videos/batches/2026-12-24/captions"
                       / f"{c['name']}.{kind}.txt").read_text()
            assert spec["music"]["credit_text"] in caption
            assert caption.index("#") < caption.index("Song:")
    entries = reg.load_registry(root / "registry.json")
    for c in created:
        assert entries[c["name"]]["music_track_id"] in track_ids
        assert "Song:" in entries[c["name"]]["caption"]
    assigned = [t for t in _ledger(root)["tracks"]
                if t["status"] == "assigned"]
    assert {t["assigned_video"] for t in assigned} == {
        c["name"] for c in created}


def test_create_pool_empty_fetch_partial_then_reuse(
        tmp_path, monkeypatch):
    root = _music_root(tmp_path, 0)
    calls = []

    def fake_fetch(root_arg, n, genres):
        calls.append(n)
        _write_pool(root, [_track(7)])
        return {"fetched": [_track(7)], "errors": [
            "ncs download x: HTTP 403 (daily allowance may be exhausted: "
            "3/day signed out, 20/day signed in)"]}

    monkeypatch.setattr(review_server, "MUSIC_FETCHER", fake_fetch)
    with Server(root) as srv:
        data = _create(srv, count=2)
    assert calls == [10]
    musics = [c["music"] for c in data["created"]]
    # Reuse: the one fetched track serves both videos; assignment
    # does not consume it or count as usage.
    assert all(m["enabled"] for m in musics)
    assert len({m["track_id"] for m in musics}) == 1
    assert all(m["drop_time_s"] is not None for m in musics)
    track = _ledger(root)["tracks"][0]
    assert track["upload_count"] == 0
    assert len(track["assigned_videos"]) == 2
    assert data["music_fetch"]["attempted"] is True
    assert data["music_fetch"]["fetched"] == 1


def test_auto_fetch_cooldown_after_zero_yield(tmp_path, monkeypatch):
    root = _music_root(tmp_path, 0)
    calls = []

    def fake_fetch(root_arg, n, genres):
        calls.append(n)
        return {"fetched": [], "errors": ["allowance exhausted"]}

    monkeypatch.setattr(review_server, "MUSIC_FETCHER", fake_fetch)
    with Server(root) as srv:
        first = _create(srv, count=1, date="2026-12-24")
        second = _create(srv, count=1, date="2026-12-25")
    assert calls == [10]  # second create did not fetch again
    assert "music pending" in first["created"][0]["music"]["reason"]
    assert "cooldown" in second["created"][0]["music"]["reason"]
    state = music_int.load_fetch_state(root)
    assert state["last_fetch_yield"] == 0
    assert music_int.auto_fetch_cooldown(root)["active"] is True


def test_music_default_off_setting_skips_assignment(tmp_path, monkeypatch):
    root = _music_root(tmp_path, 2)
    (root / "dashboard_settings.json").write_text(json.dumps(
        {"music_enabled_default": False}))
    monkeypatch.setattr(
        review_server, "MUSIC_FETCHER",
        lambda *a: (_ for _ in ()).throw(AssertionError("fetched")))
    with Server(root) as srv:
        data = _create(srv, count=1)
    assert data["created"][0]["music"]["enabled"] is False
    assert all(t["status"] == "available" for t in _ledger(root)["tracks"])


def test_duplicate_and_next_variant_get_own_tracks(tmp_path):
    root = _music_root(tmp_path, 3)
    with Server(root) as srv:
        status, _, body = _post(srv, "/api/duplicate", {"name": "delta"})
        assert status == 200, body
        dup = json.loads(body)
        status, _, body = _post(srv, "/api/next-variant", {
            "name": "delta", "mutation": "gravity-heavy"})
        assert status == 200, body
        nxt = json.loads(body)
    assert dup["music"]["enabled"] and nxt["music"]["enabled"]
    assert dup["music"]["track_id"] != nxt["music"]["track_id"]


def test_reject_and_delete_release_tracks(tmp_path):
    root = _music_root(tmp_path, 3)
    with Server(root) as srv:
        data = _create(srv, count=2)
        names = [c["name"] for c in data["created"]]
        status, _, _ = srv.decide(
            {"names": [names[0]], "decision": "rejected", "comment": "no"})
        assert status == 200
        status, _, body = _post(srv, "/api/delete", {"names": [names[1]]})
        assert status == 200, body
    assert all(t["status"] == "available" for t in _ledger(root)["tracks"])


def test_reroll_updates_spec_manifest_caption_and_marks_stale(tmp_path):
    root = _music_root(tmp_path, 2)
    with Server(root) as srv:
        data = _create(srv, count=1)
        name = data["created"][0]["name"]
        old_track = data["created"][0]["music"]["track_id"]
        # Pretend it rendered with the old song.
        entries = reg.load_registry(root / "registry.json")
        entries[name]["rendered_mp4"] = f"runs/x/exports/{name}.mp4"
        entries[name]["rendered_spec_sha256"] = entries[name].get(
            "spec_sha256") or "old-sha"
        entries[name]["render"] = {
            "status": "done", "stale": False,
            "rendered_spec_sha256": entries[name]["rendered_spec_sha256"]}
        reg.save_registry(entries, root)
        status, _, body = _post(srv, "/api/music/reroll", {"name": name})
        assert status == 200, body
        result = json.loads(body)
    assert result["changed"] is True
    assert result["stale"] is True
    new_track = result["music"]["track_id"]
    assert new_track != old_track
    manifest = json.loads((root / "batch_videos/batches/2026-12-24"
                           / "manifest.json").read_text())
    variant = manifest["variants"][0]
    assert variant["music_track_id"] == new_track
    assert variant["render"]["stale"] is True
    caption = (root / "batch_videos/batches/2026-12-24/captions"
               / f"{name}.youtube.txt").read_text()
    assert result["music"]["credit_text"] in caption
    assert f"https://ncs.io/{old_track.split(':')[1]}" not in caption
    tracks = {t["track_id"]: t for t in _ledger(root)["tracks"]}
    assert tracks[old_track]["status"] == "available"
    assert tracks[new_track]["assigned_video"] == name


def test_toggle_off_releases_and_strips_credit_then_on_reassigns(tmp_path):
    root = _music_root(tmp_path, 2)
    with Server(root) as srv:
        data = _create(srv, count=1)
        name = data["created"][0]["name"]
        status, _, body = _post(srv, "/api/music/toggle",
                                {"name": name, "enabled": False})
        assert status == 200, body
        assert json.loads(body)["music"]["enabled"] is False
        caption = (root / "batch_videos/batches/2026-12-24/captions"
                   / f"{name}.youtube.txt").read_text()
        assert "Song:" not in caption
        assert all(t["status"] == "available"
                   for t in _ledger(root)["tracks"])
        status, _, body = _post(srv, "/api/music/toggle", {
            "name": name, "enabled": True, "sync_mode": "bpm",
            "song_volume": 0.25, "start_offset_s": 2.5})
        assert status == 200, body
        assert json.loads(body)["music"]["enabled"] is True
    spec_path = reg.load_registry(
        root / "registry.json")[name]["spec_path"]
    spec = json.loads(Path(spec_path).read_text())
    assert spec["music"]["sync_mode"] == "bpm"
    assert spec["music"]["song_volume"] == 0.25
    assert spec["music"]["start_offset_s"] == 2.5


def test_music_endpoints_status_settings_audio_and_cap(tmp_path):
    root = _music_root(tmp_path, 100)
    with Server(root) as srv:
        status, _, body = srv.request("GET", "/api/music/status")
        assert status == 200
        data = json.loads(body)
        assert data["cap"] == 100 and data["stored_count"] == 100
        assert data["used_on_upload"] == 0
        assert data["never_uploaded"] == 100
        assert data["can_fetch"] is False
        assert "Pool full (100/100" in data["fetch_label"]
        assert "3 downloads/day signed out" in data["ncs_allowance_note"]
        # Fetch at cap is refused, never exceeds cap.
        status, _, body = _post(srv, "/api/music/fetch", {"count": 10})
        assert status == 400 and "pool full" in json.loads(body)["error"]
        # Page: slots, disabled fetch, delete-used, drawer/settings.
        status, _, body = srv.request("GET", "/")
        page = body.decode()
        for needle in ('id="view-music"', 'data-view="music"',
                       "Music pool", "Fetch songs", "Delete used songs",
                       "music-cap-bar", 'id="set-music-default"',
                       'id="create-music"', "3 downloads/day signed out",
                       "Re-roll song", "Re-roll segment",
                       "music-sync-mode", "uploaded 0x",
                       "calm→chaos"):
            assert needle in page, needle
        assert 'id="music-fetch-btn" class="primary" type="button" disabled' \
            in page
        # Settings roundtrip via music endpoint.
        status, _, body = _post(srv, "/api/music/settings", {
            "music_sync_mode": "splits", "music_song_volume": 0.3,
            "music_genres": "house, phonk"})
        assert status == 200, body
        saved = json.loads(body)["settings"]
        assert saved["music_sync_mode"] == "splits"
        assert saved["music_genres"] == ["house", "phonk"]
        status, _, _ = _post(srv, "/api/music/settings",
                             {"music_sync_mode": "waltz"})
        assert status == 400
        # Audio preview + traversal guard.
        status, headers, body = srv.request(
            "GET", "/api/music/audio/ncs:fake-1")
        assert status == 200 and body.startswith(b"ID3")
        status, _, body = srv.request(
            "GET", "/api/music/audio/ncs:fake-1",
            headers={"Range": "bytes=0-2"})
        assert status == 206 and body == b"ID3"
        for bad in ("/api/music/audio/..%2Fledger.json",
                    "/api/music/audio/ncs:nope",
                    "/api/music/audio/%2e%2e%2fregistry.json"):
            status, _, _ = srv.request("GET", bad)
            assert status == 404, bad
        # Stats card data.
        status, _, body = srv.request("GET", "/api/stats")
        stats = json.loads(body)
        assert stats["music_pool_remaining"] == 100
        assert stats["music_stored"] == 100
        assert stats["music_slots_free"] == 0


def test_fetch_job_and_dashboard_load_auto_fetch(tmp_path):
    root = _music_root(tmp_path, 0)
    (root / "music_pool.py").write_text("# marker for real install\n")
    commands = []

    def fake_runner(argv, cwd):
        commands.append(argv)
        return 0, '{"fetched": [], "errors": ["allowance"]}\n'

    with Server(root, command_runner=fake_runner) as srv:
        # Dashboard load with empty active pool queues one fetch job.
        status, _, _ = srv.request("GET", "/")
        assert status == 200
        deadline = time.time() + 5
        jobs = []
        while time.time() < deadline:
            status, _, body = srv.request("GET", "/api/jobs")
            jobs = json.loads(body)["jobs"]
            if jobs and jobs[0]["status"] in ("done", "failed"):
                break
            time.sleep(0.05)
        assert jobs and jobs[0]["action"] == "music_fetch"
        assert jobs[0]["status"] == "done"
        assert commands and commands[0][1:] == [
            "music_pool.py", "fetch", "--count", "10"]
        # Zero yield -> cooldown: reload does not queue another.
        srv.request("GET", "/")
        status, _, body = srv.request("GET", "/api/jobs")
        fetch_jobs = [j for j in json.loads(body)["jobs"]
                      if j["action"] == "music_fetch"]
        assert len(fetch_jobs) == 1
        # Manual fetch is always allowed despite cooldown.
        status, _, body = _post(srv, "/api/music/fetch", {"count": 10})
        assert status == 202, body


def test_delete_used_requires_confirm_and_is_mocked(tmp_path, monkeypatch):
    root = _music_root(tmp_path, 1)
    called = []
    def fake_delete(root_arg, confirm=False):
        called.append(confirm)
        if confirm is not True:
            raise ValueError("delete-used requires explicit confirmation")
        return {"deleted_files": 0, "removed_tracks": 0, "freed_bytes": 0}

    monkeypatch.setattr(music_int, "delete_used", fake_delete)
    with Server(root) as srv:
        status, _, body = _post(srv, "/api/music/delete-used", {})
        assert status == 400
        assert "confirmation" in json.loads(body)["error"]
        status, _, body = _post(srv, "/api/music/delete-used",
                                {"confirm": True})
        assert status == 200, body
    assert called == [False, True]
    # Nothing was actually deleted from the fake pool.
    assert len(_ledger(root)["tracks"]) == 1


def test_dashboard_upload_receipt_marks_track_used(tmp_path):
    root = _music_root(tmp_path, 2)
    with Server(root) as srv:
        data = _create(srv, count=1)
    name = data["created"][0]["name"]
    track_id = data["created"][0]["music"]["track_id"]
    entries = reg.load_registry(root / "registry.json")
    mp4 = root / "runs" / f"2026-12-24_{name}" / "exports" / f"{name}.mp4"
    mp4.parent.mkdir(parents=True)
    mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"x" * 100)
    entries[name]["rendered_mp4"] = str(mp4)
    reg.save_registry(entries, root)
    manifest_path = (root / "batch_videos/batches/2026-12-24"
                     / "manifest.json")

    def fake_runner(argv, cwd):
        manifest = json.loads(manifest_path.read_text())
        manifest["variants"][0]["youtube"] = {
            "status": "done", "video_id": "abc123xyz",
            "url": "https://youtube.com/shorts/abc123xyz"}
        manifest_path.write_text(json.dumps(manifest, indent=2))
        return 0, '{"video_id": "abc123xyz", "url": ' \
                  '"https://youtube.com/shorts/abc123xyz"}\n'

    with Server(root, command_runner=fake_runner) as srv:
        status, _, body = _post(srv, "/api/job", {
            "action": "upload_youtube", "names": [name], "options": {}})
        assert status == 202, body
        deadline = time.time() + 5
        job = None
        while time.time() < deadline:
            status, _, body = srv.request("GET", "/api/jobs")
            jobs = json.loads(body)["jobs"]
            if jobs and jobs[0]["status"] in ("done", "failed"):
                job = jobs[0]
                break
            time.sleep(0.05)
    assert job and job["status"] == "done", job
    track = next(t for t in _ledger(root)["tracks"]
                 if t["track_id"] == track_id)
    assert track["status"] == "used"
    assert track["assigned_video"] == name


def _runner_root(tmp_path, n_tracks=2):
    root = tmp_path / "satisfying-simulations"
    batch = root / "batch_videos"
    batch.mkdir(parents=True)
    stories = "\n".join(f"- Runner story {i} here." for i in range(6))
    (batch / "caption_bank.md").write_text(
        f"# bank\n\n## Ready\n{stories}\n\n## Used\n")
    seed_src = (Path(__file__).resolve().parents[1] / "batch_videos"
                / "tests" / "seed_fixture.json")
    seed = json.loads(seed_src.read_text())
    seed_path = root / "seed.json"
    seed_path.write_text(json.dumps(seed))
    _write_pool(root, [_track(i) for i in range(n_tracks)])
    return root, batch, seed_path


def test_runner_plan_assigns_music_and_caption_credit(
        tmp_path, monkeypatch):
    import batch_videos.runner as runner
    root, batch, seed_path = _runner_root(tmp_path, 2)
    monkeypatch.setattr(runner, "ROOT", root)
    monkeypatch.setattr(runner, "BATCH", batch)
    manifest = runner.plan("2026-12-24", seed_path, count=2)
    for variant in manifest["variants"]:
        assert variant["music"]["enabled"] is True
        assert variant["music_track_id"]
        spec = json.loads(Path(variant["spec_path"]).read_text())
        assert spec["music"]["track_id"] == variant["music_track_id"]
        caption = (batch / "batches/2026-12-24/captions"
                   / f"{variant['video_id']}.youtube.txt").read_text()
        assert spec["music"]["credit_text"] in caption
    assert all(t["status"] == "assigned" for t in _ledger(root)["tracks"])


def test_runner_plan_no_music_and_pending_reason(tmp_path, monkeypatch):
    import batch_videos.runner as runner
    root, batch, seed_path = _runner_root(tmp_path, 0)
    monkeypatch.setattr(runner, "ROOT", root)
    monkeypatch.setattr(runner, "BATCH", batch)
    manifest = runner.plan(
        "2026-12-24", seed_path, count=1,
        music_fetcher=lambda r, n, g: {"fetched": [],
                                       "errors": ["allowance"]})
    variant = manifest["variants"][0]
    assert variant["music"]["enabled"] is False
    assert "music pending" in variant["music_reason"]
    spec = json.loads(Path(variant["spec_path"]).read_text())
    assert spec["music"]["enabled"] is False
    manifest2 = runner.plan("2026-12-25", seed_path, count=1,
                            music_enabled=False)
    assert manifest2["variants"][0]["music"]["enabled"] is False
    assert "turned off" in manifest2["variants"][0]["music_reason"]


def test_runner_execute_marks_used_on_youtube_receipt(
        tmp_path, monkeypatch):
    import batch_videos.runner as runner
    root, batch, seed_path = _runner_root(tmp_path, 1)
    monkeypatch.setattr(runner, "ROOT", root)
    monkeypatch.setattr(runner, "BATCH", batch)
    manifest = runner.plan("2026-12-24", seed_path, count=1)
    variant = manifest["variants"][0]
    manifest_path = batch / "batches/2026-12-24/manifest.json"
    data = json.loads(manifest_path.read_text())
    data["variants"][0]["review"]["decision"] = "approved"
    manifest_path.write_text(json.dumps(data, indent=2))

    class Result:
        def __init__(self, stdout=""):
            self.returncode = 0
            self.stdout = stdout
            self.stderr = ""

    def fake_run(cmd, cwd):
        joined = " ".join(str(c) for c in cmd)
        if "build_video.py" in joined:
            video = (root / "runs" / f"2026-12-24_{variant['video_id']}"
                     / "exports" / f"{variant['video_id']}.mp4")
            video.parent.mkdir(parents=True, exist_ok=True)
            video.write_bytes(b"mp4")
            return Result()
        return Result('{"video_id": "yt123456", "url": '
                      '"https://youtube.com/shorts/yt123456"}')

    monkeypatch.setattr(runner, "_run", fake_run)
    monkeypatch.setattr(runner, "_ffprobe_ok", lambda video: True)
    result = runner.execute("2026-12-24", count=1,
                            platforms=("youtube",))
    assert result["variants"][0]["youtube"]["status"] == "done"
    track = _ledger(root)["tracks"][0]
    assert track["status"] == "used"
    assert track["assigned_video"] == variant["video_id"]


def _awaiting_music_root(tmp_path, segment=None):
    """One awaiting video + one assigned track, no batch manifest."""
    root = tmp_path
    track = _track(0, status="assigned", assigned="delta")
    _write_pool(root, [track])
    spec_dir = root / "specs"
    spec_dir.mkdir(parents=True, exist_ok=True)
    block = {
        "enabled": True, "track_id": track["track_id"],
        "title": track["title"], "artist": track["artist"],
        "source": "ncs", "credit_text": track["credit_text"],
        "sync_mode": "pulse", "drop_mode": True,
        "start_offset_s": 0.0,
    }
    if segment:
        block.update(segment)
    spec = {"video_id": "delta", "duration_seconds": 25.0,
            "music": block}
    spec_path = spec_dir / "delta.json"
    spec_path.write_text(json.dumps(spec, indent=2))
    entry = reg.blank_entry("delta", str(spec_path))
    entry["music_track_id"] = track["track_id"]
    entry["caption"] = "Story."
    reg.save_registry({"delta": entry}, root)
    return root, spec_path


class _FakeJobs:
    def __init__(self):
        self.submitted = []

    def submit(self, action, names, options=None):
        self.submitted.append((action, list(names)))
        return [{"id": f"job{len(self.submitted)}", "action": action,
                 "name": names[0], "status": "queued"}]


def test_refresh_segments_queues_parallel_rerenders(tmp_path, monkeypatch):
    # Minimal spec fixture: validator covered elsewhere.
    monkeypatch.setattr(review_server, "validate_spec_dict",
                        lambda root, spec: [])
    root, spec_path = _awaiting_music_root(tmp_path)
    jobs = _FakeJobs()
    result = review_server.refresh_music_segments(root, jobs)
    assert result["updated"] == ["delta"]
    # Apply must queue the re-render, not only mark stale.
    assert jobs.submitted == [("render", ["delta"])]
    assert result["queued_renders"] == ["delta"]
    assert result["render_jobs"][0]["action"] == "render"
    assert result["render_errors"] == []
    spec = json.loads(spec_path.read_text())
    assert spec["music"]["drop_time_s"] is not None
    # Second click: already segmented but render stale -> still queues.
    entries = reg.load_registry(root / "registry.json")
    entries["delta"]["render"] = {"status": "stale", "stale": True}
    reg.save_registry(entries, root)
    jobs2 = _FakeJobs()
    result2 = review_server.refresh_music_segments(root, jobs2)
    assert result2["updated"] == []
    assert result2["queued_renders"] == ["delta"]
    assert jobs2.submitted == [("render", ["delta"])]


def test_music_tab_scores_match_drawer_applied_segment(tmp_path):
    # Drawer values from the spec; generic preview would differ.
    segment = {"start_offset_s": 31.0, "drop_time_s": 12.0,
               "calm_score": 0.51, "chaos_score": 0.93,
               "intensity_ratio": 1.82, "segment_score": 2.5,
               "intensity_curve": [0.15] * 40 + [0.85] * 80,
               "sync_mode": "calm-chaos"}
    root, _ = _awaiting_music_root(tmp_path, segment=segment)
    status = review_server._music_status(root)
    track = status["tracks"][0]
    assert track["segment_source"] == "applied"
    assert track["applied_segments"][0]["name"] == "delta"
    for key in ("start_offset_s", "drop_time_s", "calm_score",
                "chaos_score", "intensity_ratio"):
        assert track["best_segment"][key] == segment[key]
        assert track["applied_segments"][0][key] == segment[key]
    html = review_server._music_section_html(root)
    assert "applied segment for delta" in html
    assert "calm 0.51 → chaos 0.93" in html
    assert "ratio 1.82x" in html
    assert "Apply calm→chaos segments + re-render" in html
