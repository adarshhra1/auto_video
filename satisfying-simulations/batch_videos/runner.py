#!/usr/bin/env python3
"""Batch-videos runner: plan (dry-run) and execute one batch of N videos.

N is set by Adarsh per request via --count N (required; never assume a
number, ask if he did not give one).

    cd satisfying-simulations
    ../.venv/bin/python batch_videos/runner.py plan --date 2026-12-24 --count N
    ../.venv/bin/python batch_videos/runner.py run  --date 2026-12-24 --count N --execute
    ../.venv/bin/python batch_videos/runner.py status --date 2026-12-24
    ../.venv/bin/python batch_videos/runner.py cleanup --date 2026-12-24 [--dry-run]

plan:    generate N variant JSONs + captions + manifest, validate
         every spec. No rendering, no uploading.
run:     without --execute prints the plan only. With --execute:
         render each variant (build_video.py), technical check only
         (file exists + ffprobe), upload YouTube public
         (--profile twoballloop), upload Instagram
         (--profile twoballloop) if Meta OAuth profile exists else
         record blocked_meta_oauth. Resumable: manifest is updated
         after every step; done steps are skipped on re-run.
         Agents must NOT watch/QC videos (Adarsh checks payoff).
cleanup: post-upload cleanup, MANUAL ONLY (user rule 2026-12-23,
         superseding the earlier same-day auto-cleanup rule: only
         Adarsh deletes stuff). Execute never deletes anything by
         default; cleanup runs only when Adarsh explicitly asks,
         via this standalone command, the control-panel buttons, or
         run --cleanup. Agents must never delete/trash files in
         auto_videos on their own.
         Only when BOTH YouTube and Instagram are done in the manifest
         WITH receipt IDs/links recorded. Deletes the variant's run
         folder (baked frames/events, audio maps, preview/video-only
         exports, final MP4, seed-search, qa) and its caption files.
         Keeps the spec JSON, manifest receipt, caption-bank Used
         entry and upload ledgers. If either upload is pending,
         failed or blocked_meta_oauth, nothing is deleted.

Review gate (user rule 2026-12-23): Adarsh may not want every video
uploaded. Newly rendered variants default to awaiting_review in the
manifest + registry; execute uploads ONLY approved variants (decisions
via ../review.py or telling an agent in chat). awaiting_review /
rejected / revise_requested variants are rendered, reported, and
skipped for upload. --upload-all overrides the gate and must be used
only when Adarsh explicitly says upload all. Before a new batch, the
agent first processes revise_requested entries (review.py revisions):
new spec JSON applying his comment, render, create-revision record.
Rejected/superseded variants are cleanup-eligible only when Adarsh
himself triggers cleanup; awaiting and approved-pending-upload
never are. Nothing is ever deleted automatically.

Seed: batch_videos/last_seed.json if present, else specs/seed.json
(copy of the astrolabe-wide-scatter-003-4x-v2 spec, kept when all
pre-2026-12-23 artifacts were deleted at Adarsh's request that day).
After an execute run, last_seed.json rolls to the last variant's spec.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from datetime import date as _date, datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent          # satisfying-simulations/
REPO = ROOT.parent                                     # auto_videos/
BATCH = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from batch_videos.variants import (  # noqa: E402
    HASHTAGS_INSTAGRAM, HASHTAGS_YOUTUBE, generate_variants,
)

INITIAL_SEED = ROOT / "specs/seed.json"
PYTHON = REPO / ".venv/bin/python"


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
                    encoding="utf-8")


def resolve_seed(explicit: str | None) -> Path:
    if explicit:
        return Path(explicit)
    state = BATCH / "last_seed.json"
    if state.is_file():
        return Path(_read_json(state)["spec_path"])
    return INITIAL_SEED


def ready_stories(bank: Path) -> list[str]:
    stories, in_ready = [], False
    for line in bank.read_text(encoding="utf-8").splitlines():
        if line.strip() == "## Ready":
            in_ready = True
        elif in_ready and line.startswith("- "):
            stories.append(line[2:].strip())
    return stories


def mark_stories_used(bank: Path, used: list[str], date: str) -> None:
    lines = bank.read_text(encoding="utf-8").splitlines()
    out, in_ready = [], False
    for line in lines:
        if line.strip() == "## Ready":
            in_ready = True
            out.append(line)
            continue
        if in_ready and line.startswith("- ") and line[2:].strip() in used:
            continue
        out.append(line)
    text = "\n".join(out)
    marker = "## Used\n"
    additions = "".join(f"- {s} (batch_videos {date})\n" for s in used)
    bank.write_text(text.replace(marker, marker + additions, 1), encoding="utf-8")


def validate(spec: dict[str, Any]) -> list[str]:
    try:
        from sse.validation.spec import validate_spec
    except ImportError:
        return ["validator unavailable (src/sse not importable)"]
    return validate_spec(spec)


def plan(date: str, seed_path: Path, count: int) -> dict[str, Any]:
    seed_spec = _read_json(seed_path)
    stories = ready_stories(BATCH / "caption_bank.md")
    if len(stories) < count:
        raise SystemExit(
            f"caption bank has {len(stories)} Ready stories, need {count} "
            f"for --count {count}. Agent: search for engaging short random "
            f"stories and top batch_videos/caption_bank.md up to >={count} "
            "Ready before planning.")
    variants = generate_variants(seed_spec, date, count=count)
    batch_dir = BATCH / "batches" / date
    entries = []
    for variant, story in zip(variants, stories):
        errors = validate(variant["spec"])
        if errors:
            raise SystemExit(f"{variant['video_id']} invalid: {errors}")
        spec_path = batch_dir / "specs" / f"{variant['video_id']}.json"
        _write_json(spec_path, variant["spec"])
        caption_yt = f"{story}\n\n{HASHTAGS_YOUTUBE}"
        caption_ig = f"{story}\n\n{HASHTAGS_INSTAGRAM}"
        (batch_dir / "captions").mkdir(parents=True, exist_ok=True)
        (batch_dir / "captions" / f"{variant['video_id']}.youtube.txt").write_text(
            caption_yt + "\n", encoding="utf-8")
        (batch_dir / "captions" / f"{variant['video_id']}.instagram.txt").write_text(
            caption_ig + "\n", encoding="utf-8")
        entries.append({
            "index": variant["index"],
            "video_id": variant["video_id"],
            "title": variant["title"],
            "change": variant["change"],
            "changed_parameters": variant["changed_parameters"],
            "spec_path": str(spec_path),
            "spec_sha256": variant["spec_sha256"],
            "caption_story": story,
            "video_path": None,
            "render": {"status": "pending"},
            "youtube": {"status": "pending", "video_id": None, "url": None},
            "instagram": {"status": "pending", "media_id": None, "url": None},
            "cleanup": {"status": "pending", "cleaned_at": None,
                        "bytes_freed": 0},
            "review": {"decision": "awaiting_review", "comment": None,
                       "decided_at": None, "revision_of": None,
                       "revised_by": None, "revision_count": 0,
                       "superseded": False, "interpretation": None,
                       "fields_changed": []},
            "upload_gate": {"status": "pending"},
        })
    manifest = {
        "date": date,
        "seed_video_id": seed_spec["video_id"],
        "seed_spec_path": str(seed_path),
        "count": count,
        "next_seed_video_id": entries[-1]["video_id"],
        "variants": entries,
    }
    _write_json(batch_dir / "manifest.json", manifest)
    return manifest


def _run(cmd: list[str], cwd: Path) -> subprocess.CompletedProcess:
    print("+", " ".join(cmd), flush=True)
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)


def _failure_record(result: subprocess.CompletedProcess,
                    run_dir: Path | None = None,
                    attempt_started_at: float | None = None) -> dict[str, Any]:
    """Human-readable failure reason + both output tails.

    build_video.py steps print progress/failures to STDOUT (pipeline.py
    prints JSON there) and exit nonzero with empty stderr, so saving
    only stderr_tail hid the reason entirely (2026-12-23 render fail).
    """
    error = None
    if run_dir is not None:
        selected = run_dir / "selected-seed.json"
        # Ignore stale selected-seed.json from a previous attempt: on
        # 2026-12-23 a retry died before seed search and the runner
        # reported the old attempt's rejection reasons as if fresh.
        fresh = (attempt_started_at is None
                 or selected.stat().st_mtime >= attempt_started_at - 1)
        if selected.is_file() and fresh:
            try:
                payload = json.loads(selected.read_text())
                if payload.get("selected_seed") is None:
                    reasons = payload.get("rejection_reasons_by_seed") or {}
                    flat = sorted({r for rs in reasons.values() for r in rs})
                    error = ("seed search found no valid candidate "
                             f"({payload.get('candidates_evaluated')} tried; "
                             f"{', '.join(flat) or 'see selected-seed.json'})")
            except (ValueError, OSError):
                pass
    if not error:
        lines = [ln.strip() for ln in
                 (result.stderr or result.stdout or "").splitlines()
                 if ln.strip()]
        error = lines[-1][:500] if lines else (
            f"command exited {result.returncode} with no output")
    return {"status": "failed", "error": error,
            "returncode": result.returncode,
            "stdout_tail": (result.stdout or "")[-2000:],
            "stderr_tail": (result.stderr or "")[-2000:]}


def _ffprobe_ok(video: Path) -> bool:
    ffprobe = REPO / ".venv/bin/ffprobe"
    if not ffprobe.is_file() or not video.is_file() or video.stat().st_size == 0:
        return video.is_file() and video.stat().st_size > 0
    result = subprocess.run(
        [str(ffprobe), "-v", "error", "-show_entries",
         "stream=width,height,codec_name", "-of", "json", str(video)],
        capture_output=True, text=True)
    return result.returncode == 0 and '"width": 1080' in result.stdout



# ---------------------------------------------------------------- review
# Upload gate: only Adarsh-approved variants upload. Decision lives in
# the manifest entry's review dict, mirrored from registry.json by
# review.py; registry is consulted as fallback for older manifests.

def _decision(entry: dict[str, Any]) -> str:
    review = entry.get("review") or {}
    if review.get("decision"):
        return review["decision"]
    try:
        import registry as _reg
        entries = _reg.load_registry(ROOT / "registry.json")
        found = entries.get(entry.get("video_id"))
        if found:
            return _reg.ensure_review(found)["decision"]
    except Exception:
        pass
    return "awaiting_review"


def _cleanup_eligible(entry: dict[str, Any]) -> tuple[bool, str]:
    """Both-uploaded, OR rejected/superseded (never awaiting/approved)."""
    ok, reason = _receipt_ok(entry)
    if ok:
        return True, ""
    review = entry.get("review") or {}
    decision = _decision(entry)
    if decision == "rejected":
        return True, "rejected by Adarsh"
    if review.get("superseded"):
        return True, "superseded by a revision"
    return False, reason

# ---------------------------------------------------------------- cleanup
# Post-upload cleanup (user rule 2026-12-23). A variant's generated run
# artifacts are deleted only after BOTH uploads are verified done in the
# manifest with receipt IDs/links recorded. Pending/failed/blocked
# uploads keep the final MP4 and everything needed to resume.

def _receipt_ok(entry: dict[str, Any]) -> tuple[bool, str]:
    yt, ig = entry.get("youtube", {}), entry.get("instagram", {})
    if yt.get("status") != "done":
        return False, f"youtube status is {yt.get('status')!r}, not done"
    if ig.get("status") != "done":
        return False, f"instagram status is {ig.get('status')!r}, not done"
    if not (yt.get("video_id") or yt.get("url")):
        return False, "youtube receipt ID/link missing from manifest"
    if not (ig.get("media_id") or ig.get("url")):
        return False, "instagram receipt ID/link missing from manifest"
    return True, ""


def _parse_receipt(stdout: str, platform: str) -> dict[str, Any]:
    """Best-effort receipt IDs/links from an uploader's stdout.

    Uploaders print JSON receipts; fall back to URL patterns. Returns
    only the ID/link fields cleanup requires, never secrets.
    """
    found: dict[str, Any] = {}
    candidates = [stdout or ""] + (stdout or "").splitlines()
    candidates += [m.group(0) for m in
                   re.finditer(r"\{[^{}]*\}", stdout or "")]
    for match in candidates:
        try:
            payload = json.loads(match)
        except (ValueError, TypeError):
            continue
        if not isinstance(payload, dict):
            continue
        for value in list(payload.values()):
            if isinstance(value, dict):
                payload = {**value, **payload}
                break
        if platform == "youtube":
            for key in ("video_id", "youtube_video_id", "id"):
                if payload.get(key):
                    found["video_id"] = str(payload[key])
                    break
            for key in ("url", "watch_url", "youtube_url", "permalink"):
                if payload.get(key):
                    found["url"] = str(payload[key])
                    break
        else:
            for key in ("media_id", "instagram_media_id", "id"):
                if payload.get(key):
                    found["media_id"] = str(payload[key])
                    break
            for key in ("url", "permalink", "instagram_url"):
                if payload.get(key):
                    found["url"] = str(payload[key])
                    break
    if platform == "youtube" and not found.get("url"):
        m = re.search(r"https?://(?:www\.)?(?:youtube\.com/(?:watch\?v=|shorts/)|youtu\.be/)([\w-]{6,})",
                      stdout or "")
        if m:
            found.setdefault("video_id", m.group(1))
            found["url"] = f"https://youtube.com/shorts/{m.group(1)}"
    if platform == "instagram" and not found.get("url"):
        m = re.search(r"https?://(?:www\.)?instagram\.com/(?:reel|p)/[\w-]+/?",
                      stdout or "")
        if m:
            found["url"] = m.group(0)
    return found


def _tree_files(path: Path) -> list[tuple[Path, int]]:
    """Files under path with sizes; symlinks listed, never followed."""
    if path.is_symlink() or path.is_file():
        return [(path, path.lstat().st_size)]
    out: list[tuple[Path, int]] = []
    for child in sorted(path.rglob("*")):
        if child.is_symlink() or child.is_file():
            out.append((child, child.lstat().st_size))
    return out


def cleanup_variant(entry: dict[str, Any], date: str, batch_dir: Path,
                    dry_run: bool = False) -> dict[str, Any]:
    """Delete generated artifacts iff both uploads done, or the
    variant was rejected/superseded. Awaiting-review and
    approved-pending-upload variants are never cleaned.

    Safety: the only deletable paths are this variant's own run folder
    (ROOT/runs/<date>_<video_id>, name-checked, resolved inside
    ROOT/runs, not a symlink) and its two caption files inside the
    batch folder. Spec JSON, manifest, caption bank and ledgers are
    never touched. Idempotent: already-cleaned is ok.
    """
    video_id = entry["video_id"]
    result: dict[str, Any] = {"video_id": video_id, "action": "skipped",
                              "reason": "", "bytes_freed": 0, "paths": []}
    ok, reason = _cleanup_eligible(entry)
    if not ok:
        result["reason"] = reason
        return result
    if reason:
        result["reason"] = reason

    runs_root = (ROOT / "runs").resolve()
    run_dir = ROOT / "runs" / f"{date}_{video_id}"
    recorded = entry.get("render", {}).get("run_dir")
    if recorded and Path(recorded).resolve() != run_dir.resolve():
        result.update(action="refused",
                      reason=f"recorded run_dir {recorded} is not this "
                             f"variant's run folder {run_dir}")
        return result
    if run_dir.is_symlink():
        result.update(action="refused",
                      reason=f"run folder {run_dir} is a symlink; refusing")
        return result
    if run_dir.resolve().parent != runs_root or \
            run_dir.resolve().name != f"{date}_{video_id}":
        result.update(action="refused",
                      reason=f"run folder {run_dir} escapes {runs_root}")
        return result
    spec_path = Path(entry.get("spec_path") or "")
    if spec_path and run_dir.resolve() in spec_path.resolve().parents:
        result.update(action="refused",
                      reason="spec JSON is inside the run folder; refusing "
                             "to delete the kept spec")
        return result
    video_path = entry.get("video_path")
    if video_path and run_dir.resolve() not in Path(video_path).resolve().parents:
        result.update(action="refused",
                      reason=f"video_path {video_path} is outside the "
                             f"variant's run folder; refusing")
        return result

    targets = [run_dir] + [batch_dir / "captions" / f"{video_id}.{kind}.txt"
                           for kind in ("youtube", "instagram")]
    existing = [t for t in targets if t.exists() or t.is_symlink()]
    files: list[tuple[Path, int]] = []
    for target in existing:
        if target.is_symlink():
            result.update(action="refused",
                          reason=f"{target} is a symlink; refusing")
            return result
        files.extend(_tree_files(target))
    total = sum(size for _, size in files)
    result["paths"] = [{"path": str(path), "bytes": size}
                       for path, size in files]

    cleanup = entry.setdefault("cleanup", {"status": "pending",
                                           "cleaned_at": None,
                                           "bytes_freed": 0})
    if not existing:
        if cleanup.get("status") == "done":
            result["action"] = "already_cleaned"
        elif dry_run:
            result["action"] = "would_clean"
            result["reason"] = "nothing on disk to delete"
        else:
            cleanup.update(status="done",
                           cleaned_at=datetime.now(timezone.utc).isoformat())
            result["action"] = "cleaned"
            result["reason"] = "nothing on disk to delete"
        return result
    if dry_run:
        result.update(action="would_clean", bytes_freed=total)
        return result

    for target in existing:
        if target.is_dir():
            shutil.rmtree(target)  # unlinks symlinks inside, never follows
        else:
            target.unlink()
    cleanup.update(
        status="done",
        cleaned_at=datetime.now(timezone.utc).isoformat(),
        bytes_freed=int(cleanup.get("bytes_freed") or 0) + total,
        deleted_run_dir=str(run_dir),
        deleted_file_count=len(files),
    )
    result.update(action="cleaned", bytes_freed=total)
    return result


def cleanup_batch(date: str, dry_run: bool = False) -> list[dict[str, Any]]:
    batch_dir = BATCH / "batches" / date
    manifest_path = batch_dir / "manifest.json"
    if not manifest_path.is_file():
        raise SystemExit(f"no manifest for {date}; nothing to clean")
    manifest = _read_json(manifest_path)
    results = [cleanup_variant(entry, date, batch_dir, dry_run=dry_run)
               for entry in manifest["variants"]]
    if not dry_run:
        _write_json(manifest_path, manifest)
    return results


def execute(date: str, count: int | None = None,
            upload_all: bool = False, only_ids=None,
            render_only: bool = False,
            platforms=("youtube", "instagram"),
            cleanup: bool = False, privacy: str = "public",
            made_for_kids: bool = False,
            notify_subscribers: bool = False) -> dict[str, Any]:
    # cleanup: explicit opt-in only (Adarsh rule 2026-12-23: only he
    # deletes stuff). Default False = execute deletes nothing, ever.
    # only_ids/render_only/platforms: control-panel single-item actions.
    # render_only stops after render (review gate untouched); platforms
    # limits upload legs. Defaults = original full-batch behaviour.
    batch_dir = BATCH / "batches" / date
    manifest_path = batch_dir / "manifest.json"
    if not manifest_path.is_file():
        raise SystemExit(f"no manifest for {date}; run plan first")
    manifest = _read_json(manifest_path)
    if count is not None and manifest["count"] != count:
        raise SystemExit(
            f"manifest for {date} has count {manifest['count']}, "
            f"but --count {count} was given; re-plan or match the count")
    ig_ready = (REPO / "instagram-publisher/profiles/twoballloop.env").is_file()
    uploaded_stories = []
    for entry in manifest["variants"]:
        if only_ids and entry["video_id"] not in only_ids:
            continue
        def save() -> None:
            _write_json(manifest_path, manifest)

        if entry["render"]["status"] != "done":
            import time as _time
            attempt_started_at = _time.time()
            result = _run([str(PYTHON), "build_video.py", entry["spec_path"],
                           "--asset", "astrolabe-reliquary"], cwd=ROOT)
            run_dir = ROOT / "runs" / f"{date}_{entry['video_id']}"
            video = run_dir / "exports" / f"{entry['video_id']}.mp4"
            if result.returncode != 0 or not _ffprobe_ok(video):
                entry["render"] = _failure_record(result, run_dir, attempt_started_at)
                if result.returncode == 0:
                    entry["render"]["error"] = (
                        "render command succeeded but no valid MP4 at "
                        f"{video}")
                print(f"render failed {entry['video_id']}: "
                      f"{entry['render']['error']}", flush=True)
                save()
                continue
            entry["render"] = {"status": "done", "run_dir": str(run_dir)}
            entry["video_path"] = str(video)
            entry.setdefault("review", {"decision": "awaiting_review"})
            save()

        if render_only:
            save()
            continue
        # Upload gate: only approved variants upload (unless Adarsh
        # explicitly said upload all -> --upload-all).
        decision = _decision(entry)
        if decision != "approved" and not upload_all:
            entry["upload_gate"] = {
                "status": f"skipped_{decision}",
                "note": "not approved by Adarsh; see review.py / "
                        "review.md. Approve then re-run execute."}
            print(f"upload gate {entry['video_id']}: skipped "
                  f"({decision})", flush=True)
            cleaned = (cleanup_variant(entry, date, batch_dir)
                       if cleanup else {"action": "skipped_no_cleanup"})
            if cleaned["action"] in ("cleaned", "refused"):
                print(f"cleanup {entry['video_id']}: {cleaned['action']} "
                      f"{cleaned['bytes_freed']} bytes {cleaned['reason']}",
                      flush=True)
            save()
            continue
        entry["upload_gate"] = {"status": "approved" if decision == "approved"
                                else "upload_all_override"}
        video = Path(entry["video_path"])
        if "youtube" in platforms and entry["youtube"]["status"] != "done":
            caption = batch_dir / "captions" / f"{entry['video_id']}.youtube.txt"
            result = _run([str(PYTHON), "youtube-uploader/publish.py", "publish",
                           str(video), "--profile", "twoballloop",
                           "--title", entry["title"],
                           "--description-file", str(caption),
                           "--privacy", privacy,
                           "--made-for-kids" if made_for_kids
                           else "--no-made-for-kids",
                           "--notify-subscribers" if notify_subscribers
                           else "--no-notify-subscribers"], cwd=REPO)
            entry["youtube"] = {"status": "done" if result.returncode == 0 else "failed",
                                "video_id": None, "url": None,
                                "stdout_tail": result.stdout[-2000:],
                                "stderr_tail": result.stderr[-2000:]}
            if result.returncode == 0:
                entry["youtube"].update(
                    _parse_receipt(result.stdout, "youtube"))
            save()

        if "instagram" in platforms and entry["instagram"]["status"] not in ("done",):
            if not ig_ready:
                entry["instagram"] = {"status": "blocked_meta_oauth",
                                      "note": "instagram-publisher/profiles/"
                                              "twoballloop.env missing; finish Meta "
                                              "app + OAuth, then re-run execute"}
                save()
            else:
                caption = batch_dir / "captions" / f"{entry['video_id']}.instagram.txt"
                result = _run([str(PYTHON), "instagram-publisher/publish.py", "publish",
                               "--profile", "twoballloop", "--video", str(video),
                               "--caption-file", str(caption)], cwd=REPO)
                entry["instagram"] = {
                    "status": "done" if result.returncode == 0 else "failed",
                    "media_id": None, "url": None,
                    "stdout_tail": result.stdout[-2000:],
                    "stderr_tail": result.stderr[-2000:]}
                if result.returncode == 0:
                    entry["instagram"].update(
                        _parse_receipt(result.stdout, "instagram"))
                save()

        # Post-upload cleanup: MANUAL ONLY (Adarsh deletes stuff).
        # Fires only with explicit cleanup=True (run --cleanup, his
        # explicit ask) and only when BOTH uploads are done with
        # receipts recorded; otherwise keeps everything.
        cleaned = (cleanup_variant(entry, date, batch_dir)
                   if cleanup else {"action": "skipped_no_cleanup"})
        if cleaned["action"] in ("cleaned", "refused"):
            print(f"cleanup {entry['video_id']}: {cleaned['action']} "
                  f"{cleaned['bytes_freed']} bytes {cleaned['reason']}",
                  flush=True)
            save()

        if entry["youtube"]["status"] == "done":
            uploaded_stories.append(entry["caption_story"])

    if uploaded_stories:
        mark_stories_used(BATCH / "caption_bank.md", uploaded_stories, date)
    last = manifest["variants"][-1]
    if last["render"]["status"] == "done":
        _write_json(BATCH / "last_seed.json", {
            "spec_path": last["spec_path"],
            "video_id": last["video_id"],
            "date": date,
        })
    _write_json(manifest_path, manifest)
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("plan", "run", "status", "cleanup"):
        p = sub.add_parser(name)
        p.add_argument("--date", default=_date.today().isoformat())
        p.add_argument("--seed-spec", default=None)
        if name in ("plan", "run"):
            p.add_argument("--count", type=int, required=True,
                           help="number of videos in this batch, set by "
                                "Adarsh per request (no default)")
        if name == "run":
            p.add_argument("--execute", action="store_true",
                           help="actually render + upload (default: plan only)")
            p.add_argument("--only", default=None,
                           help="comma-separated video_ids to act on")
            p.add_argument("--render-only", action="store_true",
                           help="render only, no upload (control panel)")
            p.add_argument("--platform", default="both",
                           choices=("youtube", "instagram", "both"))
            p.add_argument("--cleanup", action="store_true",
                           help="delete run folders of fully-uploaded/"
                                "rejected variants after execute; "
                                "ONLY when Adarsh explicitly asks "
                                "for deletion (default: delete nothing)")
            p.add_argument("--privacy", default="public",
                           choices=("public", "unlisted", "private"),
                           help="YouTube visibility (default public; "
                                "Adarsh rule: no private unless he asks)")
            p.add_argument("--made-for-kids", action="store_true")
            p.add_argument("--notify-subscribers", action="store_true")
            p.add_argument("--upload-all", action="store_true",
                           help="override review gate; ONLY when Adarsh "
                                "explicitly says upload all")
        if name == "cleanup":
            p.add_argument("--dry-run", action="store_true",
                           help="list what would be deleted and sizes, "
                                "delete nothing")
    args = parser.parse_args()

    if args.command == "status":
        manifest = _read_json(BATCH / "batches" / args.date / "manifest.json")
        for e in manifest["variants"]:
            cleanup = e.get("cleanup", {})
            print(e["index"], e["video_id"], e["render"]["status"],
                  "review:" + _decision(e),
                  e["youtube"]["status"], e["instagram"]["status"],
                  "cleanup:" + str(cleanup.get("status", "pending")))
        cleaned = [e for e in manifest["variants"]
                   if e.get("cleanup", {}).get("status") == "done"]
        freed = sum(int(e["cleanup"].get("bytes_freed") or 0)
                    for e in cleaned)
        print(f"cleaned {len(cleaned)}/{manifest['count']} "
              f"({freed} bytes freed)")
        return 0
    if args.command == "cleanup":
        results = cleanup_batch(args.date, dry_run=args.dry_run)
        for r in results:
            print(r["video_id"], r["action"], r["bytes_freed"], "bytes",
                  r["reason"])
            if args.dry_run:
                for item in r["paths"]:
                    print("  would delete", item["path"], item["bytes"],
                          "bytes")
        total = sum(r["bytes_freed"] for r in results)
        verb = "would free" if args.dry_run else "freed"
        print(f"cleanup {verb} {total} bytes across "
              f"{sum(1 for r in results if r['action'] in ('cleaned', 'would_clean'))} "
              f"variant(s)")
        return 0
    if args.command == "plan" or not args.execute:
        manifest = plan(args.date, resolve_seed(args.seed_spec), args.count)
        print(json.dumps({k: manifest[k] for k in
                          ("date", "seed_video_id", "count", "next_seed_video_id")},
                         indent=2))
        for e in manifest["variants"]:
            print(e["index"], e["video_id"], "-", e["change"])
        if args.command == "run":
            print("dry-run only; pass --execute to render + upload")
        return 0
    manifest = execute(
        args.date, args.count, upload_all=args.upload_all,
        only_ids=set(args.only.split(",")) if args.only else None,
        render_only=args.render_only,
        platforms=("youtube", "instagram") if args.platform == "both"
        else (args.platform,), cleanup=args.cleanup,
        privacy=args.privacy, made_for_kids=args.made_for_kids,
        notify_subscribers=args.notify_subscribers)
    done = sum(1 for e in manifest["variants"] if e["youtube"]["status"] == "done")
    skipped = [e["video_id"] for e in manifest["variants"]
               if str(e.get("upload_gate", {}).get("status", ""))
               .startswith("skipped_")]
    print(f"youtube done {done}/{manifest['count']}; "
          f"upload-gate skipped (not approved): {skipped}; "
          f"instagram blocked/failed: "
          f"{[e['video_id'] for e in manifest['variants'] if e['instagram']['status'] != 'done']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
