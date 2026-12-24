"""Parallel jobs: 5 renders max, uploads serial, locking, cancel."""
import json
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import file_locking  # noqa: E402
import registry as reg  # noqa: E402
import review_server  # noqa: E402
from test_review_server import make_root  # noqa: E402


def _wait(predicate, timeout=10.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return False


def _root_with(tmp_path, names):
    entries = {}
    for name in names:
        e = reg.blank_entry(name, f"specs/approved/{name}.json")
        mp4 = tmp_path / "runs" / f"2026-12-24_{name}" / "exports" \
            / f"{name}.mp4"
        mp4.parent.mkdir(parents=True)
        mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"x" * 200)
        e["rendered_mp4"] = f"runs/2026-12-24_{name}/exports/{name}.mp4"
        spec = tmp_path / "specs" / "approved" / f"{name}.json"
        spec.parent.mkdir(parents=True, exist_ok=True)
        spec.write_text(json.dumps({"video_id": name}))
        entries[name] = e
    reg.save_registry(entries, tmp_path)
    return tmp_path


class ConcurrencyProbe:
    """Fake runner recording max simultaneous executions."""

    def __init__(self, hold=0.25):
        self.hold = hold
        self.lock = threading.Lock()
        self.current = 0
        self.max_seen = 0
        self.started = []

    def __call__(self, argv, cwd, job=None):
        with self.lock:
            self.current += 1
            self.max_seen = max(self.max_seen, self.current)
            self.started.append(job["name"] if job else "?")
        time.sleep(self.hold)
        with self.lock:
            self.current -= 1
        return 0, "ok\n"


def test_render_pool_caps_at_five(tmp_path):
    names = [f"v{i}" for i in range(8)]
    root = _root_with(tmp_path, names)
    probe = ConcurrencyProbe()
    jobs = review_server.JobQueue(root, command_runner=probe)
    assert jobs.limits == {"render": 5, "upload": 1, "other": 2}
    created = jobs.submit("render", names)
    assert len(created) == 8
    assert _wait(lambda: all(j["status"] == "done"
                             for j in jobs.jobs.values()))
    assert probe.max_seen == 5  # reached, never exceeded


def test_uploads_run_one_by_one(tmp_path, monkeypatch):
    names = ["alpha", "beta", "gamma"]
    root = _root_with(tmp_path, names)
    monkeypatch.setattr(
        review_server, "upload_receipt_ok",
        lambda root, name, platform: (True, "https://youtu.be/x"))
    monkeypatch.setattr(review_server.music_int, "mark_used",
                        lambda root, name: None)
    probe = ConcurrencyProbe(hold=0.15)
    jobs = review_server.JobQueue(root, command_runner=probe)
    jobs.submit("upload_youtube", names)
    assert _wait(lambda: all(j["status"] == "done"
                             for j in jobs.jobs.values()))
    assert probe.max_seen == 1


def test_same_video_dedupe_and_render_then_upload(tmp_path,
                                                   monkeypatch):
    root = _root_with(tmp_path, ["alpha"])
    monkeypatch.setattr(
        review_server, "upload_receipt_ok",
        lambda root, name, platform: (True, "https://youtu.be/x"))
    monkeypatch.setattr(review_server.music_int, "mark_used",
                        lambda root, name: None)
    order = []
    lock = threading.Lock()

    def runner(argv, cwd, job=None):
        with lock:
            order.append((job["action"], job["name"]))
        time.sleep(0.1)
        return 0, "ok\n"

    jobs = review_server.JobQueue(root, command_runner=runner)
    first = jobs.submit("render", ["alpha"])[0]
    dup = jobs.submit("render", ["alpha"])[0]
    assert dup["id"] == first["id"] and dup["deduped"] is True
    up = jobs.submit("upload_youtube", ["alpha"])[0]
    assert jobs.jobs[up["id"]]["depends_on"] == first["id"]
    assert _wait(lambda: all(j["status"] == "done"
                             for j in jobs.jobs.values()))
    assert order == [("render", "alpha"), ("upload_youtube", "alpha")]


def test_cancel_queued_and_running(tmp_path):
    names = [f"v{i}" for i in range(3)]
    root = _root_with(tmp_path, names)

    def runner(argv, cwd, job=None):
        # Block until cancelled (running-cancel path).
        job["cancel_event"].wait(timeout=10)
        return 1, "killed\n"

    jobs = review_server.JobQueue(root, command_runner=runner,
                                  render_concurrency=1)
    created = jobs.submit("render", names)
    assert _wait(lambda: jobs.jobs[created[0]["id"]]["status"]
                 == "running")
    jobs.cancel(created[2]["id"])          # queued
    assert jobs.jobs[created[2]["id"]]["status"] == "cancelled"
    jobs.cancel(created[0]["id"])          # running
    assert _wait(lambda: jobs.jobs[created[0]["id"]]["status"]
                 == "cancelled")
    jobs.cancel(created[1]["id"])


def test_render_concurrency_setting_persists_and_applies(tmp_path):
    root = make_root(tmp_path)
    assert review_server.load_settings(root)["render_concurrency"] == 5
    saved = review_server.save_settings(root,
                                        {"render_concurrency": 3})
    assert saved["render_concurrency"] == 3
    assert review_server.load_settings(root)["render_concurrency"] == 3
    jobs = review_server.JobQueue(
        root, command_runner=lambda a, c: (0, ""))
    assert jobs.limits["render"] == 3
    assert jobs.set_render_concurrency(8) == 8
    for bad in (0, 9, "5", True):
        try:
            review_server.save_settings(root,
                                        {"render_concurrency": bad})
        except ValueError:
            pass
        else:
            raise AssertionError(f"accepted bad value {bad!r}")


def test_locked_json_no_lost_updates(tmp_path):
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps({"variants": []}))

    def add(i):
        def mutate(payload):
            time.sleep(0.01)  # widen the race window
            payload["variants"].append({"video_id": f"v{i}",
                                        "render": {"status": "done"}})
        file_locking.locked_update_json(path, mutate)

    threads = [threading.Thread(target=add, args=(i,))
               for i in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    data = json.loads(path.read_text())
    assert sorted(v["video_id"] for v in data["variants"]) == \
        [f"v{i}" for i in range(10)]


def test_runner_merge_keeps_sibling_render(tmp_path):
    """Parallel runner save must not revert a sibling's render."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    try:
        from batch_videos.runner import _merge_disk_state
    except ModuleNotFoundError:
        # Partial VM copy: stub runner's sibling imports.
        import types
        variants = types.ModuleType("batch_videos.variants")
        variants.HASHTAGS_INSTAGRAM = variants.HASHTAGS_YOUTUBE = ""
        variants.generate_variants = lambda *a, **k: []
        sys.modules.setdefault("batch_videos.variants", variants)
        from batch_videos.runner import _merge_disk_state
    manifest_path = tmp_path / "manifest.json"
    disk = {"variants": [
        {"video_id": "mine", "render": {"status": "pending"},
         "review": {"decision": "approved",
                    "decided_at": "2026-12-23T12:00:00+00:00"},
         "youtube": {"status": "pending"}},
        {"video_id": "sibling", "render": {"status": "done"},
         "video_path": "/runs/sibling.mp4",
         "review": {"decision": "awaiting_review"},
         "youtube": {"status": "pending"}},
    ]}
    manifest_path.write_text(json.dumps(disk))
    mine = {"variants": [
        {"video_id": "mine", "render": {"status": "done"},
         "video_path": "/runs/mine.mp4",
         "review": {"decision": "awaiting_review"},
         "youtube": {"status": "pending"}},
        {"video_id": "sibling", "render": {"status": "running"},
         "video_path": None,
         "review": {"decision": "awaiting_review"},
         "youtube": {"status": "pending"}},
    ]}
    _merge_disk_state(mine, manifest_path, only_ids=["mine"])
    assert mine["variants"][0]["render"]["status"] == "done"
    assert mine["variants"][0]["review"]["decision"] == "approved"
    assert mine["variants"][1]["render"]["status"] == "done"
    assert mine["variants"][1]["video_path"] == "/runs/sibling.mp4"
