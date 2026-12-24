"""Auto YouTube uploader: approval gate, receipts, limits, website state."""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import auto_upload_youtube as auto  # noqa: E402
import registry as reg  # noqa: E402


def _receipt(video_id: str, state: str = "READY") -> str:
    return json.dumps({
        "ok": True,
        "state": state,
        "video_id": video_id,
        "watch_url": f"https://www.youtube.com/watch?v={video_id}",
    })


def make_root(tmp_path: Path) -> tuple[Path, Path]:
    root = tmp_path / "satisfying-simulations"
    profile = (root.parent / "youtube-uploader" / "profiles"
               / "twoballloop")
    profile.mkdir(parents=True)
    (profile / "client_secrets.json").write_text("{}")
    (profile / "token.json").write_text("{}")
    batch = root / "batch_videos" / "batches" / "2026-12-24"
    (batch / "captions").mkdir(parents=True)
    (batch / "specs").mkdir(parents=True)
    (root / "batch_videos" / "caption_bank.md").write_text(
        "# bank\n\n## Ready\n- alpha story\n- beta story\n\n## Used\n")
    entries = {}
    variants = []
    specs = {
        "alpha": ("approved", "pending", False),
        "beta": ("approved", "pending", False),
        "gamma": ("rejected", "pending", False),
        "delta": ("approved", "done", False),
        "epsilon": ("approved", "pending", True),
    }
    for index, (name, (decision, yt_status, stale)) in enumerate(
            specs.items(), 1):
        mp4 = root / "runs" / f"2026-12-24_{name}" / "exports" / f"{name}.mp4"
        mp4.parent.mkdir(parents=True)
        mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"x" * 100)
        spec = batch / "specs" / f"{name}.json"
        spec.write_text("{}")
        caption = batch / "captions" / f"{name}.youtube.txt"
        caption.write_text(f"{name} story\n\n#Shorts #satisfying\n")
        title = f"{name} title #Shorts"
        youtube = {"status": yt_status, "video_id": None, "url": None}
        if yt_status == "done":
            youtube = {
                "status": "done", "video_id": f"old-{name}",
                "url": f"https://www.youtube.com/watch?v=old-{name}",
            }
        manifest_review = {
            "decision": decision, "comment": None,
            "decided_at": "2026-12-24T10:00:00+00:00" if decision !=
            "awaiting_review" else None,
            "revision_of": None, "revised_by": None, "revision_count": 0,
            "superseded": False, "interpretation": None,
            "fields_changed": [],
        }
        variants.append({
            "index": index, "video_id": name, "title": title,
            "change": "test change",
            "spec_path": str(spec), "spec_sha256": None,
            "caption_story": f"{name} story", "video_path": str(mp4),
            "render": {"status": "stale" if stale else "done",
                       "error": None, "stale": stale,
                       "rendered_spec_sha256": None},
            "youtube": youtube,
            "instagram": {"status": "pending", "media_id": None,
                          "url": None},
            "review": manifest_review,
            "upload_gate": {"status": "approved" if decision == "approved"
                            else f"skipped_{decision}"},
            "music_track_id": None,
        })
        entry = reg.blank_entry(name, str(spec))
        entry["rendered_mp4"] = str(mp4)
        entry["title"] = title
        entry["caption_story"] = f"{name} story"
        entry["review"] = dict(manifest_review)
        entry["render"] = {"status": "stale" if stale else "done",
                           "error": None, "stale": stale,
                           "rendered_spec_sha256": None}
        if yt_status == "done":
            entry["youtube"] = {
                "status": "uploaded", "video_id": f"old-{name}",
                "url": f"https://www.youtube.com/watch?v=old-{name}",
            }
        entries[name] = entry
    manifest = {"date": "2026-12-24", "count": len(variants),
                "variants": variants}
    (batch / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False))
    reg.save_registry(entries, root)
    return root, batch


def _manifest(batch: Path) -> dict:
    return json.loads((batch / "manifest.json").read_text())


def test_dry_run_selects_only_approved_pending_and_writes_nothing(tmp_path):
    root, batch = make_root(tmp_path)
    before_manifest = (batch / "manifest.json").read_text()
    before_registry = (root / "registry.json").read_text()
    result = auto.run_uploads(root, dry_run=True, check_ready=False)
    names = [c["name"] for c in result["would_upload"]]
    assert names == ["alpha", "beta"]
    assert result["eligible"] == 2
    assert result["remaining_pending"] == 2
    assert {"name": "epsilon", "reason": "stale_render"} in result["skipped"]
    assert (batch / "manifest.json").read_text() == before_manifest
    assert (root / "registry.json").read_text() == before_registry
    limited = auto.run_uploads(root, dry_run=True, limit=1,
                               only=["beta"], check_ready=False)
    assert [c["name"] for c in limited["would_upload"]] == ["beta"]
    assert auto.exit_code(result) == 0


def test_verified_success_marks_manifest_registry_and_website(tmp_path):
    root, batch = make_root(tmp_path)
    calls = []

    def fake(argv, cwd):
        calls.append(argv)
        name = Path(argv[3]).stem
        return 0, _receipt(f"yt-{name}"), ""

    result = auto.run_uploads(root, runner=fake, check_ready=False)
    assert result["ok"] is True, result
    assert auto.exit_code(result) == 0
    assert [u["name"] for u in result["uploaded"]] == ["alpha", "beta"]
    assert result["remaining_pending"] == 0
    assert len(calls) == 2
    alpha_cmd = calls[0]
    assert alpha_cmd[2] == "publish"
    assert "--profile" in alpha_cmd and "twoballloop" in alpha_cmd
    assert "--privacy" in alpha_cmd and "public" in alpha_cmd
    assert "--description-file" in alpha_cmd
    assert "alpha title #Shorts" in alpha_cmd

    manifest = _manifest(batch)
    variants = {v["video_id"]: v for v in manifest["variants"]}
    assert variants["alpha"]["youtube"]["status"] == "done"
    assert variants["alpha"]["youtube"]["video_id"] == "yt-alpha"
    assert variants["beta"]["youtube"]["status"] == "done"
    assert variants["beta"]["youtube"]["video_id"] == "yt-beta"
    # Rejected, already-uploaded and stale videos were untouched.
    assert variants["gamma"]["youtube"]["status"] == "pending"
    assert variants["delta"]["youtube"]["video_id"] == "old-delta"
    assert variants["epsilon"]["youtube"]["status"] == "pending"

    entries = reg.load_registry(root / "registry.json")
    assert entries["alpha"]["youtube"]["status"] == "uploaded"
    assert entries["alpha"]["youtube"]["video_id"] == "yt-alpha"
    assert entries["beta"]["youtube"]["url"].endswith("v=yt-beta")
    assert entries["gamma"]["youtube"]["status"] == "not_uploaded"
    assert entries["epsilon"]["youtube"]["status"] == "not_uploaded"
    assert "yt-alpha" in (root / "registry.md").read_text()

    import review_server as rs
    loaded = rs.load_entries(root)
    assert loaded["alpha"]["youtube"]["status"] == "uploaded"
    assert loaded["beta"]["youtube"]["status"] == "uploaded"
    ok, detail = rs.upload_receipt_ok(root, "alpha", "youtube")
    assert ok is True and "yt-alpha" in detail
    ok_gamma, _ = rs.upload_receipt_ok(root, "gamma", "youtube")
    assert ok_gamma is False


def test_upload_limit_stops_without_marking_and_retries_later(tmp_path):
    root, batch = make_root(tmp_path)
    calls = []

    def limited(argv, cwd):
        calls.append(argv)
        return 1, "", json.dumps({
            "ok": False,
            "error": "YouTube API error 403: uploadLimitExceeded",
        })

    result = auto.run_uploads(root, runner=limited, check_ready=False)
    assert len(calls) == 1  # stopped immediately after the limit hit
    assert result["ok"] is False
    assert result["stopped"]["reason"] == "upload_limit"
    assert result["stopped"]["at"] == "alpha"
    assert result["uploaded"] == []
    assert result["failed"][0]["name"] == "alpha"
    assert result["remaining_pending"] == 2
    assert auto.exit_code(result) == 2

    manifest = _manifest(batch)
    variants = {v["video_id"]: v for v in manifest["variants"]}
    assert variants["alpha"]["youtube"]["status"] == "failed"
    assert variants["alpha"]["youtube"]["video_id"] is None
    assert variants["beta"]["youtube"]["status"] == "pending"
    entries = reg.load_registry(root / "registry.json")
    assert reg.has_receipt(entries["alpha"]["youtube"]) is False
    assert reg.has_receipt(entries["beta"]["youtube"]) is False

    # Next run (next day) retries alpha + beta; none were falsely marked.
    def success(argv, cwd):
        name = Path(argv[3]).stem
        return 0, _receipt(f"retry-{name}"), ""

    retried = auto.run_uploads(root, runner=success, check_ready=False)
    assert retried["ok"] is True
    assert [u["name"] for u in retried["uploaded"]] == ["alpha", "beta"]
    entries = reg.load_registry(root / "registry.json")
    assert entries["alpha"]["youtube"]["video_id"] == "retry-alpha"
    assert entries["beta"]["youtube"]["video_id"] == "retry-beta"


def test_exit_zero_without_verified_video_id_never_marks_uploaded(tmp_path):
    root, batch = make_root(tmp_path)

    def fake(argv, cwd):
        name = Path(argv[3]).stem
        if name == "alpha":
            # Exit 0 but no video_id/state: must NOT count as uploaded.
            return 0, json.dumps({"ok": True, "state": "READY"}), ""
        return 0, _receipt(f"yt-{name}"), ""

    result = auto.run_uploads(root, runner=fake, check_ready=False)
    assert result["ok"] is False
    assert result["uploaded"] == [{
        "name": "beta", "video_id": "yt-beta",
        "url": "https://www.youtube.com/watch?v=yt-beta",
    }]
    assert result["failed"][0]["name"] == "alpha"
    assert result["failed"][0]["kind"] == "invalid_receipt"
    assert auto.exit_code(result) == 1
    entries = reg.load_registry(root / "registry.json")
    assert reg.has_receipt(entries["alpha"]["youtube"]) is False
    assert entries["beta"]["youtube"]["video_id"] == "yt-beta"
    variants = {v["video_id"]: v for v in _manifest(batch)["variants"]}
    assert variants["alpha"]["youtube"]["status"] == "failed"
    assert variants["alpha"]["youtube"]["video_id"] is None


def test_pending_upload_session_resumes_instead_of_duplicate_publish(tmp_path):
    root, batch = make_root(tmp_path)
    calls = []

    def fake(argv, cwd):
        calls.append(argv)
        name = Path(argv[3]).stem if len(argv) > 3 else "alpha"
        if "publish" in argv:
            if name == "alpha":
                return 1, "", json.dumps({
                    "ok": False,
                    "error": "This exact video already has an upload in "
                             "state UPLOADING; run resume instead of publish",
                })
            return 0, _receipt(f"yt-{name}"), ""
        if "resume" in argv:
            return 0, _receipt("resumed-alpha"), ""
        return 1, "", "unexpected command"

    result = auto.run_uploads(root, runner=fake, check_ready=False)
    assert result["ok"] is True, result
    resume_calls = [c for c in calls if "resume" in c]
    assert len(resume_calls) == 1
    entries = reg.load_registry(root / "registry.json")
    assert entries["alpha"]["youtube"]["video_id"] == "resumed-alpha"
    assert entries["beta"]["youtube"]["video_id"] == "yt-beta"


def test_missing_auth_stops_before_any_upload_call(tmp_path):
    root, _batch = make_root(tmp_path)
    token = (root.parent / "youtube-uploader" / "profiles" / "twoballloop"
             / "token.json")
    token.unlink()
    calls = []

    def fake(argv, cwd):
        calls.append(argv)
        return 0, _receipt("should-not-happen"), ""

    result = auto.run_uploads(root, runner=fake, check_ready=True)
    assert calls == []
    assert result["stopped"]["reason"] == "auth"
    assert result["uploaded"] == []
    assert auto.exit_code(result) == 2
    entries = reg.load_registry(root / "registry.json")
    assert reg.has_receipt(entries["alpha"]["youtube"]) is False
