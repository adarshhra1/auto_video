#!/usr/bin/env python3
"""Cross-batch registry for satisfying-simulation videos.

registry.json (next to this file) is the source of truth for: which spec
JSONs exist, which have a rendered final MP4, which are uploaded to
YouTube / Instagram, which are pending, and which have been cleaned.
Batch manifests (batch_videos/batches/<date>/manifest.json) hold per-batch
detail; uploader ledgers prevent duplicate bytes. Check this registry
before uploading anything old, and update it after every upload/cleanup.

Commands:
  sync            scan specs/runs/outputs/batch manifests, merge with the
                  existing registry (recorded receipts are never downgraded)
  status          print counts
  mark-uploaded   record a platform receipt for an entry
  mark-cleaned    record that generated run artifacts were cleared
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

import file_locking

ROOT = Path(__file__).resolve().parent
REGISTRY_JSON = ROOT / "registry.json"
REGISTRY_MD = ROOT / "registry.md"
REVIEW_MD = ROOT / "review.md"
REVIEW_HTML = ROOT / "review.html"

DECISIONS = ("awaiting_review", "approved", "rejected", "revise_requested")


def has_receipt(platform_entry) -> bool:
    """True if a platform entry proves upload: done/uploaded or ID/URL."""
    if not isinstance(platform_entry, dict):
        return False
    return (platform_entry.get("status") in ("uploaded", "done")
            or bool(platform_entry.get("video_id")
                    or platform_entry.get("media_id")
                    or platform_entry.get("url")))

# Receipts known from before this registry existed (2026-12-23). Seeded on
# every sync so a rebuild from scratch never loses them.
KNOWN_RECEIPTS = {
    "astrolabe-wide-scatter-003-4x-v2": {
        "youtube": {"status": "uploaded", "video_id": "XwM9pkQGveI",
                    "url": "https://youtube.com/shorts/XwM9pkQGveI"},
        "instagram": {"status": "not_uploaded", "media_id": None, "url": None},
        "caption_story": "Great Emu War (1932)",
        "files_deleted": True,
        "notes": "Uploaded via youtube-uploader 2026-12-23, public. "
                 "Local spec/run files deleted 2026-12-23 at Adarsh's "
                 "request (pre-12-23 cleanup); YouTube post remains. "
                 "Instagram upload pending Meta OAuth would need a "
                 "re-render from specs/seed.json.",
    },
    "unknown-spec-instagram-reel-dhqiqxy8rw": {
        "spec_path": None,
        "rendered_mp4": None,
        "parent_seed": None,
        "mutation": None,
        "youtube": {"status": "unknown", "video_id": None, "url": None},
        "instagram": {"status": "uploaded", "media_id": "DhQiCQxy8rW",
                      "url": "https://www.instagram.com/reel/DhQiCQxy8rW/"},
        "caption_story": "Pig War",
        "files_deleted": True,
        "notes": "First @twoballloop reel, uploaded manually by Adarsh "
                 "2026-12-22. Exact spec unknown; do not guess. "
                 "No local files (pre-12-23 cleanup 2026-12-23).",
    },
}

# Evidence for default statuses (2026-12-23): the @twoballloop YouTube
# channel held exactly one video (XwM9pkQGveI) and the youtube-uploader
# ledger held one upload, so other entries are not_uploaded on YouTube.
# Instagram had one manual reel of unknown spec, so other entries are
# unknown on Instagram unless a receipt says otherwise.
DEFAULT_YOUTUBE = "not_uploaded"
DEFAULT_INSTAGRAM = "unknown"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def spec_sha256_of(spec) -> str:
    return hashlib.sha256(
        json.dumps(spec, sort_keys=True).encode()).hexdigest()


def render_is_stale(entry) -> bool:
    render = entry.get("render") or {}
    if render.get("status") == "stale" or render.get("stale"):
        return True
    rendered = render.get("rendered_spec_sha256") or entry.get(
        "rendered_spec_sha256")
    current = entry.get("spec_sha256")
    return bool(rendered and current and rendered != current)


def _platform(status, id_key, pid=None, url=None):
    return {"status": status, id_key: pid, "url": url}


def blank_entry(name, spec_path):
    return {
        "name": name,
        "spec_path": spec_path,
        "parent_seed": None,
        "mutation": None,
        "rendered_mp4": None,
        "spec_sha256": None,
        "rendered_spec_sha256": None,
        "render": {"status": "pending", "error": None, "stale": False,
                   "rendered_spec_sha256": None, "rendered_at": None},
        "youtube": _platform(DEFAULT_YOUTUBE, "video_id"),
        "instagram": _platform(DEFAULT_INSTAGRAM, "media_id"),
        "caption_story": None,
        "title": None,
        "caption": None,
        "cleaned": False,
        "files_deleted": False,
        "deleted_at": None,
        "review": blank_review(),
        "notes": None,
    }

def blank_review(decision="awaiting_review"):
    return {"decision": decision, "comment": None, "decided_at": None,
            "revision_of": None, "revised_by": None, "revision_count": 0,
            "superseded": False, "interpretation": None,
            "fields_changed": []}


def ensure_review(entry):
    """Normalise entry['review']; seed decision from upload evidence.

    Already-uploaded entries are approved (Adarsh already let them go
    out); everything else defaults to awaiting_review. Existing
    decisions/comments are never overwritten.
    """
    review = entry.get("review")
    if not isinstance(review, dict):
        review = blank_review()
        entry["review"] = review
    for key, value in blank_review().items():
        review.setdefault(key, value)
    if review.get("decision") not in DECISIONS:
        review["decision"] = "awaiting_review"
    if review["decision"] == "awaiting_review" and not review.get("decided_at"):
        uploaded = any(entry.get(p, {}).get("status") == "uploaded"
                       for p in ("youtube", "instagram"))
        if uploaded:
            review["decision"] = "approved"
            if not review.get("comment"):
                review["comment"] = "Already uploaded before review system existed."
    return review


def is_temp_artifact(name) -> bool:
    """Transient render temp files must never become dashboard cards.

    During a render the exporter writes ``<name>.tmp.mp4`` beside the
    final MP4; a registry sync mid-render used to inventory it as an
    unknown ``<name>.tmp`` entry. Same for ``.render-tmp`` spec copies.
    """
    text = str(name or "")
    stem = Path(text).stem if "." in Path(text).name else text
    return (text.endswith(".tmp") or stem.endswith(".tmp")
            or stem.endswith(".render-tmp")
            or ".render-tmp" in text or text.endswith(".tmp.mp4")
            or text.endswith(".tmp.json"))


def _is_final_mp4(path: Path) -> bool:
    if is_temp_artifact(path.name):
        return False
    stem = path.stem
    return not (stem.endswith("-video-only") or stem.endswith("-preview")
                or stem.endswith("-preview-video-only"))


def scan(root: Path) -> dict:
    """Inventory specs, rendered finals, legacy outputs, batch manifests."""
    entries = {}

    index = {}
    index_path = root / "specs" / "index.json"
    if index_path.exists():
        try:
            for item in json.loads(index_path.read_text()).get("specs", []):
                index[item["video_id"]] = item
        except (ValueError, KeyError):
            index = {}

    specs_dir = root / "specs" / "approved"
    if specs_dir.is_dir():
        for spec in sorted(specs_dir.glob("*.json")):
            if is_temp_artifact(spec.name):
                continue
            name = spec.stem
            entry = blank_entry(name, f"specs/approved/{spec.name}")
            meta = index.get(name, {})
            entry["parent_seed"] = meta.get("base_video_id")
            bits = []
            if meta.get("blade_speed_multiplier") is not None:
                bits.append(f"blade_speed x{meta['blade_speed_multiplier']}")
            if meta.get("split_bounce_multiplier") is not None:
                bits.append(f"split_bounce x{meta['split_bounce_multiplier']}")
            if meta.get("title"):
                bits.append(meta["title"])
            entry["mutation"] = "; ".join(bits) or None
            entries[name] = entry

    # Batch variant specs (batch_videos/batches/<date>/.../*.json specs are
    # referenced from manifests; handled below via manifest merge).

    runs_dir = root / "runs"
    if runs_dir.is_dir():
        for final in sorted(runs_dir.glob("*/exports/*.mp4")):
            if not _is_final_mp4(final):
                continue
            name = final.stem
            entry = entries.setdefault(
                name, blank_entry(name, f"runs/{final.parent.parent.name}/spec.json"))
            entry["rendered_mp4"] = str(final.relative_to(root))

    outputs_dir = root / "outputs"
    if outputs_dir.is_dir():
        for final in sorted(outputs_dir.glob("*.mp4")):
            if not _is_final_mp4(final):
                continue
            name = final.stem
            entry = entries.setdefault(name, blank_entry(name, None))
            entry["rendered_mp4"] = str(final.relative_to(root))
            if entry["notes"] is None:
                entry["notes"] = "Legacy pre-spec output; no approved spec JSON."

    # Batch manifests: merge variant receipts (never downgrade).
    batches = root / "batch_videos" / "batches"
    if batches.is_dir():
        for manifest_path in sorted(batches.glob("*/manifest.json")):
            try:
                manifest = json.loads(manifest_path.read_text())
            except ValueError:
                continue
            variants = manifest.get("variants") or manifest.get("entries") or []
            if isinstance(variants, dict):
                variants = list(variants.values())
            for variant in variants:
                if not isinstance(variant, dict):
                    continue
                name = (variant.get("name") or variant.get("slug")
                        or variant.get("variant_id") or variant.get("video_id"))
                if not name or is_temp_artifact(name):
                    continue
                entry = entries.setdefault(name, blank_entry(name, variant.get("spec_path")))
                if variant.get("spec_path"):
                    entry["spec_path"] = variant["spec_path"]
                if variant.get("parent_seed") or variant.get("seed_spec"):
                    entry["parent_seed"] = variant.get("parent_seed") or variant.get("seed_spec")
                if variant.get("mutation") or variant.get("change"):
                    entry["mutation"] = variant.get("mutation") or variant.get("change")
                if variant.get("spec_sha256"):
                    entry["spec_sha256"] = variant["spec_sha256"]
                vrender = variant.get("render") or {}
                rendered_sha = (vrender.get("rendered_spec_sha256")
                                or variant.get("rendered_spec_sha256"))
                if rendered_sha:
                    entry["rendered_spec_sha256"] = rendered_sha
                rendered = variant.get("rendered_mp4") or variant.get("output_mp4") or variant.get("video_path")
                if rendered:
                    entry["rendered_mp4"] = rendered
                elif vrender.get("status") in ("running", "pending",
                                               "failed"):
                    # Manifest is truth during/after a (re)render: no
                    # video_path means the old MP4 in runs/ must not be
                    # resurrected as if it were the new render.
                    entry["rendered_mp4"] = None
                if isinstance(variant.get("render"), dict):
                    # Carry render state (incl. failure reason) so the
                    # control panel can badge failed renders instead of
                    # silently showing them as awaiting render.
                    entry["render"] = {
                        "status": variant["render"].get("status", "pending"),
                        "error": variant["render"].get("error"),
                        "stale": bool(variant["render"].get("stale")),
                        "rendered_spec_sha256": rendered_sha,
                        "rendered_at": variant["render"].get("rendered_at"),
                    }
                    if render_is_stale(entry) and \
                            entry["render"]["status"] == "done":
                        entry["render"]["status"] = "stale"
                        entry["render"]["stale"] = True
                if variant.get("title"):
                    entry["title"] = variant["title"]
                if variant.get("caption_story") or variant.get("caption"):
                    entry["caption_story"] = variant.get("caption_story") or variant.get("caption")
                for key in ("music_track_id", "music", "music_reason"):
                    if variant.get(key) is not None:
                        entry[key] = variant[key]
                if variant.get("cleaned"):
                    entry["cleaned"] = True
                if isinstance(variant.get("review"), dict):
                    entry["review"] = {**blank_review(), **variant["review"]}
                for platform, id_key in (("youtube", "video_id"), ("instagram", "media_id")):
                    receipt = variant.get(platform)
                    if has_receipt(receipt):  # runner writes done + ID/URL
                        entry[platform] = _platform(
                            "uploaded", id_key,
                            receipt.get(id_key) or receipt.get("id"),
                            receipt.get("url"))
                    elif variant.get(f"{platform}_id") or variant.get(f"{platform}_url"):
                        entry[platform] = _platform(
                            "uploaded", id_key,
                            variant.get(f"{platform}_id"), variant.get(f"{platform}_url"))

    # YouTube ledger receipts (match rendered file SHA-256): backfill
    # uploads recorded only in the uploader ledger, never re-upload.
    ledger = root.parent / "youtube-uploader" / "state" / "twoballloop.sqlite3"
    if ledger.is_file():
        try:
            import hashlib as _hashlib
            import sqlite3 as _sqlite3
            con = _sqlite3.connect(f"file:{ledger}?mode=ro", uri=True)
            try:
                rows = con.execute(
                    "SELECT sha256, video_id FROM uploads "
                    "WHERE video_id IS NOT NULL").fetchall()
            except Exception:
                rows = []
            con.close()
            by_sha = {r[0]: r[1] for r in rows if r[0] and r[1]}
            for entry in entries.values():
                if has_receipt(entry.get("youtube")) or not entry.get("rendered_mp4"):
                    continue
                mp4 = Path(entry["rendered_mp4"])
                if not mp4.is_absolute():
                    mp4 = root / mp4
                if not mp4.is_file():
                    continue
                digest = _hashlib.sha256(mp4.read_bytes()).hexdigest()
                vid = by_sha.get(digest)
                if vid:
                    entry["youtube"] = _platform(
                        "uploaded", "video_id", vid,
                        f"https://www.youtube.com/watch?v={vid}")
        except Exception:
            pass

    for name, receipt in KNOWN_RECEIPTS.items():
        entry = entries.setdefault(name, blank_entry(name, receipt.get("spec_path")))
        for key in ("spec_path", "rendered_mp4", "parent_seed", "mutation",
                    "caption_story", "notes", "files_deleted"):
            if receipt.get(key) is not None:
                entry[key] = receipt[key]
        for platform in ("youtube", "instagram"):
            if platform in receipt:
                entry[platform] = dict(receipt[platform])

    for entry in entries.values():
        entry.setdefault("render", {"status": "pending", "error": None})
        entry.setdefault("spec_sha256", None)
        entry.setdefault("rendered_spec_sha256",
                         (entry.get("render") or {}).get(
                             "rendered_spec_sha256"))
        if entry.get("rendered_mp4") and \
                entry["render"].get("status") in ("pending", None):
            entry["render"] = {**entry["render"],
                               "status": "done", "error": None}
        ensure_review(entry)
    return entries


def merge(old: dict, scanned: dict) -> dict:
    """Merge scanned inventory into existing registry entries.

    Recorded upload receipts, cleaned flags, captions and notes from the
    existing registry always win; an uploaded status is never downgraded.
    """
    merged = {}
    for name, fresh in scanned.items():
        if is_temp_artifact(name):
            continue
        entry = dict(fresh)
        prev = old.get(name)
        if prev:
            for platform in ("youtube", "instagram"):
                if has_receipt(prev.get(platform)) and not has_receipt(entry.get(platform)):
                    entry[platform] = prev[platform]
                elif entry[platform]["status"] == "unknown" and \
                        prev.get(platform, {}).get("status") == "not_uploaded":
                    entry[platform] = prev[platform]
            if prev.get("files_deleted") and entry["rendered_mp4"] is None:
                entry["files_deleted"] = True
                entry["deleted_at"] = prev.get("deleted_at")
                entry["spec_path"] = prev.get("spec_path")
                entry["cleaned"] = True
            if prev.get("cleaned"):
                entry["cleaned"] = True
                # Rendered file may be gone after cleanup; keep the record.
                if entry["rendered_mp4"] is None:
                    entry["rendered_mp4"] = prev.get("rendered_mp4")
            # Review decision/comment from existing registry always wins
            # over a fresh scan default; manifest decisions are synced
            # into the registry by review.py before they can be lost.
            if isinstance(prev.get("review"), dict) and \
                    prev["review"].get("decision") in DECISIONS and \
                    (prev["review"].get("decided_at") or
                     prev["review"]["decision"] != "awaiting_review"):
                entry["review"] = {**blank_review(), **prev["review"]}
            for key in ("spec_sha256", "rendered_spec_sha256"):
                if prev.get(key) and not entry.get(key):
                    entry[key] = prev[key]
            if (prev.get("render") or {}).get("status") == "stale" \
                    and (entry.get("render") or {}).get("status") == "done" \
                    and (entry.get("render") or {}).get(
                        "rendered_spec_sha256") == (prev.get("render")
                        or {}).get("rendered_spec_sha256") \
                    and render_is_stale({**entry,
                                         "render": prev["render"]}):
                entry["render"] = prev["render"]
            for key in ("caption_story", "notes", "parent_seed", "mutation",
                        "title", "caption", "music_track_id", "music",
                        "music_reason", "hashtags"):
                if prev.get(key) and not entry.get(key):
                    entry[key] = prev[key]
        merged[name] = entry
    # Keep entries that vanished from disk (e.g. cleaned runs) if they carry
    # receipts; dropping them would lose upload history.
    for name, prev in old.items():
        if is_temp_artifact(name):
            continue
        if name not in merged and (
                prev.get("youtube", {}).get("status") == "uploaded"
                or prev.get("instagram", {}).get("status") == "uploaded"
                or prev.get("cleaned")
                or prev.get("files_deleted")
                or prev.get("review", {}).get("decision") in
                ("rejected", "revise_requested")):
            merged[name] = prev
    return merged


def _safe_target(root: Path, rel) -> Path:
    """Resolve a registry-recorded path; refuse escapes/symlinks."""
    if not rel:
        raise ValueError("no path recorded")
    root_resolved = root.resolve()
    candidate = Path(rel)
    if not candidate.is_absolute():
        candidate = root_resolved / candidate
    if candidate.is_symlink():
        raise ValueError(f"refusing to delete symlink: {rel}")
    resolved = candidate.resolve()
    if resolved == root_resolved or root_resolved not in resolved.parents:
        raise ValueError(f"refusing to delete outside folder: {rel}")
    return resolved


def _tree_bytes(path: Path) -> int:
    if path.is_dir():
        return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())
    return path.stat().st_size if path.exists() else 0


def delete_entry(root: Path, entries: dict, name: str,
                 delete_spec: bool = False) -> dict:
    """Delete an entry's video files (+ run folder, optionally spec).

    Uploaded entries stay as tombstones (files_deleted, links kept) so
    upload history is never pretended away; others are removed from
    the registry. Caller saves. Raises KeyError unknown, ValueError
    on unsafe paths (nothing deleted then).
    """
    if name not in entries:
        raise KeyError(name)
    entry = entries[name]
    targets: list[Path] = []
    rendered = entry.get("rendered_mp4")
    if rendered:
        mp4 = _safe_target(root, rendered)
        parts = Path(rendered).parts
        if len(parts) >= 4 and parts[0] == "runs" and parts[2] == "exports":
            targets.append(_safe_target(root, str(Path(parts[0]) / parts[1])))
        else:
            targets.append(mp4)
            # legacy outputs: preview/cover/contact-sheet/render.json kin
            if mp4.parent.is_dir():
                for sib in sorted(mp4.parent.iterdir()):
                    if sib != mp4 and sib.is_file() and \
                            sib.name.startswith(mp4.stem):
                        targets.append(_safe_target(
                            root, str(sib.relative_to(root.resolve()))))
    spec_path = entry.get("spec_path")
    if delete_spec and spec_path:
        spec = _safe_target(root, spec_path)
        if spec not in targets and not any(
                t in spec.parents for t in targets):
            targets.append(spec)
    # validate all before deleting any
    for t in targets:
        if t.is_symlink():
            raise ValueError(f"refusing to delete symlink: {t}")
    freed = sum(_tree_bytes(t) for t in targets if t.exists())
    deleted = []
    for t in targets:
        if t.is_dir():
            shutil.rmtree(t)
            deleted.append(str(t.relative_to(root.resolve())))
        elif t.exists():
            t.unlink()
            deleted.append(str(t.relative_to(root.resolve())))
    uploaded = any(entry.get(p, {}).get("status") == "uploaded"
                   for p in ("youtube", "instagram"))
    if uploaded:
        entry["rendered_mp4"] = None
        if delete_spec:
            entry["spec_path"] = None
        entry["files_deleted"] = True
        entry["deleted_at"] = _now()
        entry["cleaned"] = True
        note = "Local files deleted via review page; upload remains."
        entry["notes"] = ((entry.get("notes") + " ") if entry.get("notes")
                          else "") + note
        outcome = "tombstone"
    else:
        del entries[name]
        outcome = "removed"
    return {"name": name, "outcome": outcome, "deleted": deleted,
            "bytes_freed": freed, "delete_spec": bool(delete_spec)}



def load_registry(path: Path = REGISTRY_JSON) -> dict:
    if path.exists():
        try:
            data = json.loads(path.read_text())
            return {e["name"]: e for e in data.get("entries", [])}
        except (ValueError, KeyError):
            return {}
    return {}


def mark_uploaded(root: Path, name: str, platform: str, pid: str,
                  url: str | None = None,
                  caption: str | None = None) -> dict:
    """Record a verified platform receipt in the registry (locked).

    Used by the registry CLI and the approved-video YouTube uploader.
    Raises KeyError for an unknown entry; never marks without a
    non-empty platform id. Returns the saved entries.
    """
    if platform not in ("youtube", "instagram"):
        raise ValueError(f"bad platform: {platform!r}")
    pid = str(pid or "").strip()
    if not pid:
        raise ValueError("a platform receipt id is required")
    id_key = "video_id" if platform == "youtube" else "media_id"
    if not url and platform == "youtube":
        url = f"https://youtube.com/shorts/{pid}"
    if not url and platform == "instagram":
        url = f"https://www.instagram.com/reel/{pid}/"
    with file_locking.locked(root / "registry.json"):
        entries = load_registry(root / "registry.json")
        if not entries:
            entries = merge({}, scan(root))
        entry = entries.get(name)
        if entry is None:
            raise KeyError(name)
        entry[platform] = _platform("uploaded", id_key, pid, url)
        ensure_review(entry)
        if caption:
            entry["caption_story"] = caption
        save_registry(entries, root)
        return entries


def save_registry(entries: dict, root: Path = ROOT) -> None:
    for entry in entries.values():
        ensure_review(entry)
    ordered = [entries[name] for name in sorted(entries)]
    payload = {"version": 1, "updated_at": _now(), "entries": ordered}
    # Locked + atomic: parallel job completions sync concurrently.
    with file_locking.locked(root / "registry.json"):
        file_locking.atomic_write_json(root / "registry.json", payload)
        file_locking.atomic_write_text(root / "registry.md",
                                       render_md(ordered))
        file_locking.atomic_write_text(root / "review.md",
                                       render_review_md(ordered))
        file_locking.atomic_write_text(root / "review.html",
                                       render_review_html(ordered))


def render_md(ordered) -> str:
    lines = [
        "# Satisfying-simulation video registry",
        "",
        "Generated from `registry.json` by `registry.py`. Do not edit by hand.",
        "Check here before uploading anything old; update after every "
        "upload/cleanup (`registry.py mark-uploaded` / `mark-cleaned`).",
        "",
        "| Entry | Spec | Rendered | Decision | YouTube | Instagram | Cleaned |",
        "|---|---|---|---|---|---|---|",
    ]
    for e in ordered:
        def cell(platform, id_key):
            p = e[platform]
            if p["status"] == "uploaded" and p.get("url"):
                return f"[uploaded]({p['url']})"
            return p["status"]
        lines.append(
            f"| {e['name']} | {e['spec_path'] or 'unknown'} | "
            f"{'yes' if e['rendered_mp4'] else 'no'} | "
            f"{ensure_review(e)['decision']} | "
            f"{cell('youtube', 'video_id')} | {cell('instagram', 'media_id')} | "
            f"{'yes' if e['cleaned'] else 'no'} |")
    lines.append("")
    return "\n".join(lines)

def _review_rows(ordered):
    order = {d: i for i, d in enumerate(
        ("revise_requested", "awaiting_review", "approved", "rejected"))}
    return sorted(ordered, key=lambda e: (
        order.get(ensure_review(e)["decision"], 9),
        not bool(e.get("rendered_mp4")), e["name"]))


def render_review_md(ordered) -> str:
    lines = [
        "# Video review — decide what uploads",
        "",
        "Generated from `registry.json` on every decision/sync. Do not edit",
        "by hand. Primary interface: interactive page — run",
        "`../.venv/bin/python review_server.py` from `satisfying-simulations/`",
        "(or double-click `start-review.command`), open http://127.0.0.1:8766,",
        "watch and approve/reject/comment there. Or tell any agent in chat:",
        "`approve X, reject Y, revise Z: <comment>`, or use the CLI:",
        "",
        "```bash",
        "../.venv/bin/python review.py list",
        "../.venv/bin/python review.py approve NAME [NAME...]",
        "../.venv/bin/python review.py reject NAME [NAME...]",
        "../.venv/bin/python review.py revise NAME --comment \"what to change\"",
        "../.venv/bin/python review.py show NAME",
        "```",
        "",
        "Only `approved` videos upload. `awaiting_review`, `rejected` and",
        "`revise_requested` are skipped by the runner. Revisions are picked",
        "up first on the next agent run (see batch_videos/README.md).",
        "",
        "| Video | Change made | File to open | Decision | Comment |",
        "|---|---|---|---|---|",
    ]
    for e in _review_rows(ordered):
        r = ensure_review(e)
        comment = (r.get("comment") or "").replace("|", "/").replace("\n", " ")
        if r.get("superseded"):
            comment = (comment + " [superseded]").strip()
        change = (e.get("mutation") or "").replace("|", "/")
        lines.append(
            f"| {e['name']} | {change or '-'} | "
            f"{e.get('rendered_mp4') or 'not rendered'} | "
            f"{r['decision']} | {comment or '-'} |")
    lines.append("")
    return "\n".join(lines)


def render_review_html(ordered) -> str:
    rows = []
    for e in _review_rows(ordered):
        r = ensure_review(e)
        mp4 = e.get("rendered_mp4")
        link = (f'<a href="{html.escape(mp4)}">open MP4</a>'
                if mp4 else "not rendered")
        rows.append(
            "<tr>"
            f"<td>{html.escape(e['name'])}</td>"
            f"<td>{html.escape(e.get('mutation') or '-')}</td>"
            f"<td>{link}<br><small>{html.escape(mp4 or '')}</small></td>"
            f"<td>{html.escape(r['decision'])}</td>"
            f"<td>{html.escape(r.get('comment') or '-')}</td>"
            "</tr>")
    head = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Video review</title>
<style>
body {
  font-family: ui-sans-serif, system-ui, -apple-system, "Segoe UI",
    Roboto, sans-serif;
  margin: 2rem;
  background: #0b0e14;
  color: #e8ecf4;
}
h1 { font-size: 1.4rem; }
p { max-width: 900px; line-height: 1.5; }
table {
  border-collapse: collapse;
  width: 100%;
  margin-top: 1.5rem;
}
th, td {
  border: 1px solid #232b3a;
  padding: 0.6rem;
  text-align: left;
  vertical-align: top;
}
th { background: #171c28; }
a { color: #5b8cff; }
code {
  background: #171c28;
  padding: 0.1rem 0.3rem;
  border-radius: 4px;
}
</style></head>
<body>
<h1>Video review — decide what uploads</h1>
<p>Static fallback generated from registry.json; decisions cannot be
saved from this file. Interactive page (primary): run
<code>../.venv/bin/python review_server.py</code> from
satisfying-simulations/ (or double-click start-review.command), then
open <code>http://127.0.0.1:8766</code> — watch, approve/reject, or
comment + request revision there. Chat
(<code>approve X, reject Y, revise Z: comment</code>) and the
review.py CLI still work. Only approved videos upload.</p>
<table>
<tr><th>Video</th><th>Change made</th><th>File</th>
<th>Decision</th><th>Comment</th></tr>
"""
    return head + "\n".join(rows) + "\n</table>\n</body></html>\n"


def counts(entries: dict) -> dict:
    vals = list(entries.values())
    return {
        "entries": len(vals),
        "specs": sum(1 for e in vals if e["spec_path"]),
        "rendered": sum(1 for e in vals if e["rendered_mp4"]),
        "youtube_uploaded": sum(1 for e in vals if e["youtube"]["status"] == "uploaded"),
        "instagram_uploaded": sum(1 for e in vals if e["instagram"]["status"] == "uploaded"),
        "pending": sum(1 for e in vals if e["rendered_mp4"] and not e["cleaned"]
                       and (e["youtube"]["status"] == "not_uploaded"
                            or e["instagram"]["status"] == "not_uploaded")),
        "unknown_platform_status": sum(
            1 for e in vals
            if "unknown" in (e["youtube"]["status"], e["instagram"]["status"])),
        "cleaned": sum(1 for e in vals if e["cleaned"]),
        "files_deleted": sum(1 for e in vals if e.get("files_deleted")),
        "decisions": {d: sum(1 for e in vals
                             if ensure_review(e)["decision"] == d)
                      for d in DECISIONS},
    }


def cmd_sync(root: Path = ROOT) -> dict:
    # Whole load-merge-save under the registry lock so parallel
    # render completions cannot lose each other's receipts.
    with file_locking.locked(root / "registry.json"):
        old = load_registry(root / "registry.json")
        merged = merge(old, scan(root))
        save_registry(merged, root)
        return counts(merged)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT,
                        help="satisfying-simulations directory (default: script dir)")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("sync", help="scan and merge inventory into registry")
    sub.add_parser("rebuild", help="alias for sync (receipts preserved)")
    sub.add_parser("status", help="print counts from registry.json")
    up = sub.add_parser("mark-uploaded", help="record a platform receipt")
    up.add_argument("--spec", required=True, help="entry name")
    up.add_argument("--platform", required=True, choices=["youtube", "instagram"])
    up.add_argument("--id", required=True, dest="pid")
    up.add_argument("--url", default=None)
    up.add_argument("--caption", default=None)
    cl = sub.add_parser("mark-cleaned", help="record cleanup of run artifacts")
    cl.add_argument("--spec", required=True, help="entry name")
    args = parser.parse_args(argv)
    root = args.root

    if args.command in ("sync", "rebuild"):
        print(json.dumps(cmd_sync(root), indent=2))
        return 0

    if args.command == "mark-uploaded":
        try:
            entries = mark_uploaded(root, args.spec, args.platform, args.pid,
                                    url=args.url, caption=args.caption)
        except KeyError:
            print(f"unknown entry: {args.spec} (run sync first)",
                  file=sys.stderr)
            return 1
        print(json.dumps(counts(entries), indent=2))
        return 0

    entries = load_registry(root / "registry.json")
    if args.command == "status":
        print(json.dumps(counts(entries), indent=2))
        return 0

    entry = entries.get(args.spec)
    if entry is None:
        print(f"unknown entry: {args.spec} (run sync first)", file=sys.stderr)
        return 1
    if args.command == "mark-cleaned":
        entry["cleaned"] = True
    save_registry(entries, root)
    print(json.dumps(counts(entries), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
