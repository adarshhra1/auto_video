#!/usr/bin/env python3
"""Upload every approved, rendered YouTube-pending video automatically.

Run from ``satisfying-simulations/`` with the repo-local interpreter:

    ../.venv/bin/python auto_upload_youtube.py --dry-run
    ../.venv/bin/python auto_upload_youtube.py
    ../.venv/bin/python auto_upload_youtube.py --limit 5

What it does:
- selects registry entries whose review decision is ``approved`` and
  which have no YouTube receipt yet (rejected/awaiting/revise videos
  and already-uploaded videos are never selected);
- uses the exact decided title/caption file from the batch manifest
  (or registry caption for non-batch videos), uploading PUBLIC by
  default through ``youtube-uploader/publish.py``;
- marks a video uploaded ONLY after exit 0 plus a verified JSON
  receipt with ``ok=true``, an accepted state and a non-empty
  ``video_id``. The receipt is written to both the batch manifest
  (so the website overlays it live) and ``registry.json`` (plus
  generated registry/review pages);
- detects YouTube daily upload limit / quota errors and auth errors,
  stops cleanly without marking the affected video uploaded, and
  leaves it pending for a later resume run;
- resumes an ambiguous prior upload session instead of blindly
  publishing a duplicate, and supports ``--dry-run``/``--limit``/
  ``--only NAME``;
- never deletes files and never reads or prints secret file contents.

Exit codes: 0 all selected uploads verified; 1 one or more per-video
failures; 2 stopped early (upload limit/quota, auth, or network).
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import file_locking  # noqa: E402
import music_integration as music_int  # noqa: E402
import registry as reg  # noqa: E402

DEFAULT_PROFILE = "twoballloop"
DEFAULT_PRIVACY = "public"
ACCEPTED_RECEIPT_STATES = ("UPLOADED", "PROCESSING", "READY")
STOP_KINDS = ("upload_limit", "auth", "network")

LIMIT_MARKERS = (
    "uploadlimitexceeded",
    "quotaexceeded",
    "dailylimitexceeded",
    "daily upload limit",
    "quota exceeded",
    "youtube.quota",
    "quota",
)
AUTH_MARKERS = (
    "re-run auth",
    "reauth",
    "token refresh failed",
    "oauth",
    "invalid_grant",
    "authorization failed",
    "credentials are not valid",
    "api error 401",
    "token.json",
    "client_secrets.json",
)
RESUME_MARKERS = (
    "run resume",
    "already has an upload",
    "instead of publish",
    "run publish first",
    "outcome unknown",
    "do not re-run publish",
)
NETWORK_MARKERS = (
    "network failure",
    "outcome unknown",
    "timed out",
    "connection",
)

Runner = Callable[[list[str], Path], tuple[int, str, str]]


def _profile_dir(root: Path, profile: str) -> Path:
    base = root.parent / "youtube-uploader"
    if profile:
        return base / "profiles" / profile
    return base


def uploader_profile_ready(root: Path, profile: str) -> bool:
    """Both OAuth files must exist (contents are never read here)."""
    profile_dir = _profile_dir(root, profile)
    return ((profile_dir / "client_secrets.json").is_file()
            and (profile_dir / "token.json").is_file())


def _default_python() -> Path:
    venv_python = REPO / ".venv" / "bin" / "python"
    return venv_python if venv_python.is_file() else Path(sys.executable)


def _run_uploader(argv: list[str], cwd: Path) -> tuple[int, str, str]:
    proc = subprocess.run(
        argv, cwd=str(cwd), capture_output=True, text=True, check=False)
    return proc.returncode, proc.stdout, proc.stderr


def _json_objects(text: str):
    """Yield JSON objects found in possibly mixed command output."""
    decoder = json.JSONDecoder()
    index = 0
    while index < len(text):
        start = text.find("{", index)
        if start == -1:
            break
        try:
            obj, end = decoder.raw_decode(text[start:])
        except ValueError:
            index = start + 1
            continue
        if isinstance(obj, dict):
            yield obj
        index = start + max(1, end)


def parse_receipt(stdout: str) -> dict[str, Any] | None:
    """Last JSON receipt-like object printed by the uploader."""
    found = None
    for obj in _json_objects(stdout or ""):
        if "video_id" in obj or "ok" in obj or "state" in obj:
            found = obj
    return found


def verified_receipt(payload: dict[str, Any] | None) -> dict[str, str] | None:
    """Return {video_id, url, state} only for a fully verified receipt."""
    if not isinstance(payload, dict):
        return None
    if payload.get("ok") is not True:
        return None
    state = str(payload.get("state") or "")
    if state not in ACCEPTED_RECEIPT_STATES:
        return None
    video_id = str(payload.get("video_id") or "").strip()
    if not video_id:
        return None
    url = str(payload.get("watch_url") or payload.get("url") or "").strip()
    if not url:
        url = f"https://www.youtube.com/watch?v={video_id}"
    if not url.startswith(("http://", "https://")):
        return None
    return {"video_id": video_id, "url": url, "state": state}


def error_message(stdout: str, stderr: str) -> str:
    for text in (stderr, stdout):
        for obj in _json_objects(text or ""):
            if obj.get("error"):
                return str(obj["error"])[:800]
    tail = (stderr or "").strip() or (stdout or "").strip()
    return (tail or "uploader failed")[-800:]


def _text_of(stdout: str, stderr: str) -> str:
    return f"{stderr or ''}\n{stdout or ''}".lower()


def classify_failure(stdout: str, stderr: str) -> str:
    text = _text_of(stdout, stderr)
    if any(marker in text for marker in LIMIT_MARKERS):
        return "upload_limit"
    if any(marker in text for marker in AUTH_MARKERS):
        return "auth"
    if any(marker in text for marker in NETWORK_MARKERS):
        return "network"
    return "upload_failed"


def _needs_resume(stdout: str, stderr: str) -> bool:
    text = _text_of(stdout, stderr)
    return any(marker in text for marker in RESUME_MARKERS)


def _resolve_rendered_mp4(root: Path, entry: dict[str, Any]) -> Path | None:
    raw = entry.get("rendered_mp4")
    if not raw:
        return None
    candidate = Path(str(raw))
    if not candidate.is_absolute():
        candidate = root / candidate
    try:
        resolved = candidate.resolve()
        root_resolved = root.resolve()
    except OSError:
        return None
    if resolved != root_resolved and root_resolved not in resolved.parents:
        return None
    return resolved if resolved.is_file() else None


def _manifest_index(root: Path) -> dict[str, dict[str, Any]]:
    index: dict[str, dict[str, Any]] = {}
    batches = root / "batch_videos" / "batches"
    if not batches.is_dir():
        return index
    for manifest_path in sorted(batches.glob("*/manifest.json")):
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for variant in manifest.get("variants", []) or []:
            if not isinstance(variant, dict):
                continue
            name = (variant.get("video_id") or variant.get("name")
                    or variant.get("slug"))
            if not name or name in index:
                continue
            index[name] = {
                "manifest_path": manifest_path,
                "manifest": manifest,
                "variant": variant,
                "date": manifest.get("date") or manifest_path.parent.name,
            }
    return index


def _caption_info(root: Path, name: str,
                  info: dict[str, Any] | None,
                  entry: dict[str, Any]) -> tuple[Path | None, str | None]:
    """Canonical caption file (or inline non-batch caption)."""
    if info is not None:
        caption_file = (info["manifest_path"].parent / "captions"
                        / f"{name}.youtube.txt")
        if caption_file.is_file() and caption_file.read_text(
                encoding="utf-8").strip():
            return caption_file, None
    review_caption = root / ".review_captions" / f"{name}.txt"
    if review_caption.is_file() and review_caption.read_text(
            encoding="utf-8").strip():
        return review_caption, None
    inline = (entry.get("caption") or "").strip()
    if inline and info is None:
        return None, inline
    return None, None


def _candidate(root: Path, name: str, entry: dict[str, Any],
               info: dict[str, Any] | None) -> dict[str, Any]:
    video_path = _resolve_rendered_mp4(root, entry)
    variant = (info or {}).get("variant") or {}
    title = (entry.get("title") or variant.get("title") or "").strip()
    caption_file, description = _caption_info(root, name, info, entry)
    return {
        "name": name,
        "entry": entry,
        "manifest_path": (info or {}).get("manifest_path"),
        "manifest_date": (info or {}).get("date"),
        "variant": variant,
        "video_path": video_path,
        "title": title,
        "caption_file": caption_file,
        "description": description,
        "caption_story": (entry.get("caption_story")
                          or variant.get("caption_story")),
    }


def select_candidates(root: Path, *, only: list[str] | None = None,
                      limit: int | None = None) -> dict[str, Any]:
    """Select approved + rendered + un-uploaded entries, with skip reasons."""
    entries = reg.load_registry(root / "registry.json")
    if not entries:
        raise ValueError(
            "registry.json is missing or empty; run registry.py sync first")
    manifests = _manifest_index(root)
    requested = set(only or [])
    eligible: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []
    seen_requested: set[str] = set()

    for name in sorted(entries):
        if requested and name not in requested:
            continue
        if requested:
            seen_requested.add(name)
        entry = entries[name]
        decision = reg.ensure_review(entry)["decision"]
        if reg.has_receipt(entry.get("youtube")):
            if requested:
                skipped.append({"name": name, "reason": "already_uploaded"})
            continue
        if decision != "approved":
            if requested:
                skipped.append({"name": name,
                                "reason": f"decision_{decision}"})
            continue
        if entry.get("files_deleted"):
            skipped.append({"name": name, "reason": "files_deleted"})
            continue
        if reg.render_is_stale(entry):
            skipped.append({"name": name, "reason": "stale_render"})
            continue
        info = manifests.get(name)
        candidate = _candidate(root, name, entry, info)
        if candidate["video_path"] is None:
            skipped.append({"name": name, "reason": "missing_rendered_mp4"})
            continue
        if not candidate["title"]:
            skipped.append({"name": name, "reason": "missing_title"})
            continue
        if candidate["caption_file"] is None \
                and not candidate["description"]:
            skipped.append({"name": name, "reason": "missing_caption"})
            continue
        eligible.append(candidate)

    for name in sorted(requested - seen_requested):
        skipped.append({"name": name, "reason": "unknown_video"})

    selected = eligible[:limit] if limit is not None else eligible
    return {
        "candidates": selected,
        "eligible_total": len(eligible),
        "skipped": skipped,
    }


def _manifest_variant_matches(variant: dict[str, Any], name: str) -> bool:
    return (variant.get("video_id") or variant.get("name")
            or variant.get("slug")) == name


def _record_manifest(manifest_path: Path | None, name: str,
                     payload: dict[str, Any]) -> bool:
    if manifest_path is None or not manifest_path.is_file():
        return False
    with file_locking.locked(manifest_path):
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        changed = False
        for variant in manifest.get("variants", []) or []:
            if isinstance(variant, dict) and _manifest_variant_matches(
                    variant, name):
                variant["youtube"] = payload
                changed = True
        if changed:
            file_locking.atomic_write_json(manifest_path, manifest)
        return changed


def _upload_command(candidate: dict[str, Any], *, python: Path,
                    profile: str, privacy: str) -> list[str]:
    argv = [
        str(python), str(REPO / "youtube-uploader" / "publish.py"),
        "publish", str(candidate["video_path"]),
        "--profile", profile,
        "--title", candidate["title"],
    ]
    if candidate["caption_file"] is not None:
        argv += ["--description-file", str(candidate["caption_file"])]
    else:
        argv += ["--description", candidate["description"] or ""]
    argv += [
        "--privacy", privacy,
        "--no-made-for-kids",
        "--no-notify-subscribers",
    ]
    return argv


def _resume_command(candidate: dict[str, Any], *, python: Path,
                    profile: str) -> list[str]:
    return [
        str(python), str(REPO / "youtube-uploader" / "publish.py"),
        "resume", str(candidate["video_path"]),
        "--profile", profile,
    ]


def upload_candidate(candidate: dict[str, Any], *, python: Path,
                     profile: str, privacy: str,
                     runner: Runner) -> dict[str, Any]:
    """Publish one candidate; never reports success without a receipt."""
    argv = _upload_command(candidate, python=python, profile=profile,
                           privacy=privacy)
    code, stdout, stderr = runner(argv, REPO)
    if code == 0:
        receipt = parse_receipt(stdout)
        verified = verified_receipt(receipt)
        if verified:
            return {"ok": True, **verified,
                    "stdout": stdout, "stderr": stderr}
        message = (
            "uploader exited 0 without a verified YouTube receipt "
            "(video_id missing or ok/state not accepted); not marked uploaded"
        )
        return {"ok": False, "kind": "invalid_receipt",
                "error": message, "stdout": stdout, "stderr": stderr}

    if _needs_resume(stdout, stderr):
        resume_argv = _resume_command(candidate, python=python,
                                      profile=profile)
        rcode, rout, rerr = runner(resume_argv, REPO)
        if rcode == 0:
            verified = verified_receipt(parse_receipt(rout))
            if verified:
                return {"ok": True, **verified, "resumed": True,
                        "stdout": rout, "stderr": rerr}
        return {
            "ok": False,
            "kind": classify_failure(rout, rerr) if rcode != 0
            else "invalid_receipt",
            "error": error_message(rout, rerr),
            "stdout": f"{stdout}\n{rout}",
            "stderr": f"{stderr}\n{rerr}",
        }

    return {
        "ok": False,
        "kind": classify_failure(stdout, stderr),
        "error": error_message(stdout, stderr),
        "stdout": stdout,
        "stderr": stderr,
    }


def _post_upload_success(root: Path, candidate: dict[str, Any],
                         entry: dict[str, Any],
                         warnings: list[str]) -> None:
    name = candidate["name"]
    try:
        music_int.mark_used(root, name,
                            track_id=entry.get("music_track_id"))
    except Exception as exc:  # upload receipt stands; report accounting issue
        warnings.append(f"{name}: music usage not recorded: {exc}")
    story = candidate.get("caption_story")
    bank = root / "batch_videos" / "caption_bank.md"
    if story and bank.is_file():
        try:
            from batch_videos import runner as batch_runner
            batch_runner.mark_stories_used(
                bank, [story], candidate.get("manifest_date") or "")
        except Exception as exc:
            warnings.append(f"{name}: caption story not marked used: {exc}")


def _still_eligible(root: Path, candidate: dict[str, Any]) -> str | None:
    fresh = reg.load_registry(root / "registry.json").get(candidate["name"])
    if fresh is None:
        return "removed_during_run"
    decision = reg.ensure_review(fresh)["decision"]
    if decision != "approved":
        return f"decision_{decision}_during_run"
    if reg.has_receipt(fresh.get("youtube")):
        return "already_uploaded_during_run"
    if reg.render_is_stale(fresh):
        return "stale_render_during_run"
    if not Path(candidate["video_path"]).is_file():
        return "mp4_missing_during_run"
    if candidate["caption_file"] is not None \
            and not candidate["caption_file"].is_file():
        return "caption_missing_during_run"
    return None


def run_uploads(root: Path = ROOT, *, profile: str = DEFAULT_PROFILE,
                privacy: str = DEFAULT_PRIVACY, dry_run: bool = False,
                limit: int | None = None, only: list[str] | None = None,
                runner: Runner = _run_uploader,
                python: Path | None = None,
                check_ready: bool = True,
                progress: Callable[[str], None] | None = None) -> dict[str, Any]:
    """Upload all selected approved videos; returns a summary dict."""
    if privacy not in ("public", "unlisted", "private"):
        raise ValueError(f"bad privacy {privacy!r}")
    if limit is not None and limit < 1:
        raise ValueError("--limit must be at least 1")
    python = python or _default_python()
    selected = select_candidates(root, only=only, limit=limit)
    candidates = selected["candidates"]
    summary: dict[str, Any] = {
        "ok": True,
        "dry_run": dry_run,
        "profile": profile,
        "privacy": privacy,
        "eligible": selected["eligible_total"],
        "selected_count": len(candidates),
        "uploaded": [],
        "failed": [],
        "skipped": list(selected["skipped"]),
        "warnings": [],
        "stopped": None,
        "remaining_pending": selected["eligible_total"],
    }
    if dry_run:
        summary["would_upload"] = [
            {"name": c["name"], "title": c["title"],
             "video_path": str(c["video_path"]),
             "caption_source": (str(c["caption_file"])
                                if c["caption_file"] else "inline")}
            for c in candidates
        ]
        if progress:
            for c in candidates:
                progress(f"would upload {c['name']}: {c['title']}")
        return summary

    if check_ready and not uploader_profile_ready(root, profile):
        detail = (f"YouTube uploader profile {profile!r} is not ready: "
                  "run youtube-uploader/publish.py auth --profile "
                  f"{profile} (token/client secrets missing)")
        summary["ok"] = False
        summary["stopped"] = {"reason": "auth", "detail": detail}
        summary["failed"].append({
            "name": None, "kind": "auth", "error": detail})
        if progress:
            progress(f"stopped: {detail}")
        return summary

    for index, candidate in enumerate(candidates, 1):
        name = candidate["name"]
        if progress:
            progress(f"[{index}/{len(candidates)}] uploading {name} ...")
        blocked = _still_eligible(root, candidate)
        if blocked:
            summary["skipped"].append({"name": name, "reason": blocked})
            if progress:
                progress(f"skipped {name}: {blocked}")
            continue
        try:
            outcome = upload_candidate(
                candidate, python=python, profile=profile,
                privacy=privacy, runner=runner)
        except Exception as exc:  # keep the batch alive, never mark uploaded
            outcome = {"ok": False, "kind": "upload_failed",
                       "error": str(exc), "stdout": "", "stderr": ""}

        if outcome["ok"]:
            video_id = outcome["video_id"]
            url = outcome["url"]
            payload = {
                "status": "done",
                "video_id": video_id,
                "url": url,
                "stdout_tail": (outcome.get("stdout") or "")[-2000:],
                "stderr_tail": (outcome.get("stderr") or "")[-2000:],
            }
            _record_manifest(candidate.get("manifest_path"), name, payload)
            reg.mark_uploaded(root, name, "youtube", video_id, url)
            fresh_entry = reg.load_registry(root / "registry.json").get(
                name) or candidate["entry"]
            _post_upload_success(root, candidate, fresh_entry,
                                 summary["warnings"])
            summary["uploaded"].append({
                "name": name, "video_id": video_id, "url": url})
            if progress:
                progress(f"uploaded {name} -> {url}")
            continue

        kind = outcome.get("kind") or "upload_failed"
        detail = outcome.get("error") or "upload failed"
        failure_payload = {
            "status": "failed",
            "video_id": None,
            "url": None,
            "error": detail,
            "stdout_tail": (outcome.get("stdout") or "")[-2000:],
            "stderr_tail": (outcome.get("stderr") or "")[-2000:],
        }
        _record_manifest(candidate.get("manifest_path"), name,
                         failure_payload)
        summary["failed"].append({
            "name": name, "kind": kind, "error": detail})
        if progress:
            progress(f"failed {name} [{kind}]: {detail}")
        if kind in STOP_KINDS:
            summary["ok"] = False
            summary["stopped"] = {
                "reason": kind, "at": name, "detail": detail}
            break

    try:
        fresh_selection = select_candidates(root, only=only)
        summary["remaining_pending"] = fresh_selection["eligible_total"]
    except Exception:
        pass
    if summary["failed"]:
        summary["ok"] = False
    return summary


def exit_code(summary: dict[str, Any]) -> int:
    if summary.get("stopped"):
        reason = (summary["stopped"] or {}).get("reason")
        return 2 if reason in STOP_KINDS else 1
    if summary.get("failed"):
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Upload all approved, rendered, pending YouTube "
                    "Shorts with verified receipts.")
    parser.add_argument("--root", type=Path, default=ROOT,
                        help="satisfying-simulations directory "
                             "(default: script directory)")
    parser.add_argument("--profile", default=DEFAULT_PROFILE,
                        help="youtube-uploader profile (default twoballloop)")
    parser.add_argument("--privacy", choices=("public", "unlisted", "private"),
                        default=DEFAULT_PRIVACY,
                        help="visibility (default public; pass private only "
                             "when explicitly requested)")
    parser.add_argument("--dry-run", action="store_true",
                        help="list what would upload; no API calls or writes")
    parser.add_argument("--limit", type=int, default=None,
                        help="upload at most this many videos this run")
    parser.add_argument("--only", action="append", default=None,
                        metavar="NAME",
                        help="limit to one video name (repeatable)")
    args = parser.parse_args(argv)
    progress = lambda message: print(message, file=sys.stderr, flush=True)
    try:
        summary = run_uploads(
            args.root.resolve(), profile=args.profile,
            privacy=args.privacy, dry_run=args.dry_run,
            limit=args.limit, only=args.only, progress=progress)
    except ValueError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, indent=2),
              file=sys.stderr)
        return 1
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return exit_code(summary)


if __name__ == "__main__":
    raise SystemExit(main())
