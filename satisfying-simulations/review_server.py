#!/usr/bin/env python3
"""Local control panel for satisfying-simulation videos.

Full workflow from the page (Adarsh, 2026-12-23): the agent only
creates the JSON (batch plan), then Adarsh opens this page and does
the rest himself — Render, watch, Approve/Reject/Revise, edit
title/caption, Upload YouTube/Instagram, Delete/Cleanup.

    cd satisfying-simulations
    ../.venv/bin/python review_server.py   # http://127.0.0.1:8766

Or double-click start-review.command. Stdlib only, binds 127.0.0.1
only, no auth (localhost only — do not expose), no external assets.
Render/upload run as background jobs (one at a time, argv lists only,
no shell) invoking the existing runner/uploader CLIs; job status and
log tail poll from the page. Upload buttons are his approval: they
set decision=approved first, so the runner upload gate still holds.
Instagram shows blocked until instagram-publisher/profiles/
twoballloop.env exists (Meta OAuth).
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import html
import json
import mimetypes
import queue
import re
import subprocess
import sys
import threading
import time
import uuid
from datetime import date as _date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import registry as reg  # noqa: E402
import review  # noqa: E402
from review_ui import DASHBOARD_CSS, DASHBOARD_JS  # noqa: E402

HOST = "127.0.0.1"
DEFAULT_PORT = 8766
SETTABLE_DECISIONS = ("approved", "rejected", "revise_requested")
DECISION_ORDER = ("awaiting_review", "revise_requested", "approved",
                  "rejected")
_LOCK = threading.Lock()
_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


# ----------------------------------------------------------------- state

def load_entries(root: Path) -> dict:
    return review._load(root)


def instagram_ready(root: Path) -> bool:
    return (root.parent / "instagram-publisher" / "profiles"
            / "twoballloop.env").is_file()


def record_decision(root, names, decision, comment=None):
    if decision not in SETTABLE_DECISIONS:
        raise ValueError(f"bad decision {decision!r}")
    if not names:
        raise ValueError("no videos selected")
    if decision == "revise_requested" and not (comment or "").strip():
        raise ValueError("a comment is required to request a revision")
    with _LOCK:
        entries = load_entries(root)
        try:
            done = review.apply_decision(
                entries, list(names), decision,
                comment if (comment or "").strip() else None)
        except SystemExit as exc:
            raise ValueError(str(exc)) from exc
        review._save(entries, root)
        return done


def record_delete(root, names, delete_spec=False):
    if not names:
        raise ValueError("no videos selected")
    with _LOCK:
        entries = load_entries(root)
        results = []
        for name in names:
            try:
                results.append(reg.delete_entry(
                    root, entries, name, delete_spec=delete_spec))
            except KeyError:
                raise ValueError(f"unknown video: {name}")
        review._save(entries, root)
        return results


def record_edit(root, name, title, caption):
    """Save editable title/caption to registry + batch manifest/files."""
    with _LOCK:
        entries = load_entries(root)
        if name not in entries:
            raise ValueError(f"unknown video: {name}")
        entry = entries[name]
        if title is not None:
            entry["title"] = title.strip() or None
        if caption is not None:
            entry["caption"] = caption
            entry["caption_story"] = caption.strip().split("\n")[0] or None
        review._save(entries, root)
        # mirror into batch manifest + caption files if this is a variant
        for manifest_path in sorted(
                (root / "batch_videos" / "batches").glob("*/manifest.json")):
            try:
                manifest = json.loads(manifest_path.read_text())
            except ValueError:
                continue
            changed = False
            for variant in manifest.get("variants", []):
                if variant.get("video_id") == name:
                    if title is not None:
                        variant["title"] = entry["title"]
                    if caption is not None:
                        variant["caption_story"] = entry["caption_story"]
                        for kind in ("youtube", "instagram"):
                            cap = (manifest_path.parent / "captions"
                                   / f"{name}.{kind}.txt")
                            cap.parent.mkdir(parents=True, exist_ok=True)
                            cap.write_text(caption.rstrip() + "\n")
                    changed = True
            if changed:
                manifest_path.write_text(
                    json.dumps(manifest, indent=2) + "\n")
        return {"name": name, "title": entry.get("title"),
                "caption": entry.get("caption")}


# ------------------------------------------------------- spec control
# Full control from the generated JSON onwards (Adarsh, 2026-12-23):
# view/edit parameters + raw JSON, duplicate, next variant, seed,
# story/hashtags. All writes validated; nothing renders/uploads here.

MOTION_PROFILES = {
    "none": None,
    "sine": {"type": "sine", "amplitude": 0.45, "period_s": 6.0,
             "phase_rad": 0.0},
    "multi_sine": {"type": "multi_sine", "amplitude": 0.35,
                   "period_s": 7.0, "phase_rad": 0.0, "amplitude_2": 0.25,
                   "period_2_s": 2.6, "phase_2_rad": 1.1},
    "pulse": {"type": "pulse", "amplitude": 0.7, "period_s": 4.0,
              "phase_rad": 0.0, "sharpness": 3.0},
    "chirp": {"type": "chirp", "amplitude": 0.55, "period_start_s": 9.0,
              "period_end_s": 2.5, "phase_rad": 0.0},
    "ramp": {"type": "ramp", "start_scale": 0.45, "end_scale": 1.6,
             "curve_power": 1.6},
    "gravity_rotor": {"type": "gravity_rotor",
                      "gravity_gain_rad_per_s2": 1.2, "damping_per_s": 0.8},
}

PARAM_FIELDS = (
    # (key, label, kind) kind: float|int|color|profile
    ("sword_speed_multiplier", "Sword speed x", "float"),
    ("bounce_multiplier", "Split bounce x", "float"),
    ("gravity_y", "Gravity y px/s2", "float"),
    ("motion_profile", "Sword motion profile", "profile"),
    ("ball_restitution", "Ball restitution", "float"),
    ("ball_friction", "Ball friction", "float"),
    ("chamber_restitution", "Chamber restitution", "float"),
    ("palette_primary", "Palette primary", "color"),
    ("palette_accent", "Palette accent", "color"),
    ("background", "Background", "color"),
    ("rivet_count", "Asset rivets", "int"),
    ("dial_ticks", "Asset dial ticks", "int"),
    ("blade_glow", "Blade glow", "float"),
    ("duration_seconds", "Duration s", "float"),
)


def _spec_path(root, entry):
    spec = entry.get("spec_path")
    if not spec:
        return None
    path = Path(spec)
    if not path.is_absolute():
        path = root / path
    try:
        resolved = path.resolve()
    except OSError:
        return None
    if root.resolve() not in resolved.parents:
        return None
    return resolved


def load_spec(root, entry):
    path = _spec_path(root, entry)
    if path is None or not path.is_file():
        return None, None
    try:
        return path, json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return path, None


def validate_spec_dict(root, spec):
    src = str(root / "src")
    if src not in sys.path:
        sys.path.insert(0, src)
    try:
        from sse.validation.spec import validate_spec
    except ImportError:
        return ["validator unavailable (src/sse not importable)"]
    return list(validate_spec(spec))


def _blade(spec):
    return next(s for s in spec["simulation"]["sensors"]
                if s.get("id") == "blade")


def spec_params(spec):
    ov = spec.get("user_overrides") or {}
    sim = spec.get("simulation") or {}
    entities = {e.get("id"): e for e in sim.get("entities", [])}
    colliders = {c.get("id"): c for c in sim.get("colliders", [])}
    palette = spec.get("palette") or []
    detail = (spec.get("visual_design") or {}).get("asset_detail") or {}
    profile = (_blade(spec).get("speed_profile") or {}).get("type", "none") \
        if sim.get("sensors") else "none"
    return {
        "sword_speed_multiplier": ov.get("blade_angular_speed_multiplier"),
        "bounce_multiplier": ov.get("split_bounce_multiplier"),
        "gravity_y": (sim.get("gravity") or {}).get("y"),
        "motion_profile": profile,
        "ball_restitution": (entities.get("ball") or {}).get("restitution"),
        "ball_friction": (entities.get("ball") or {}).get("friction"),
        "chamber_restitution": (colliders.get("chamber") or {}).get(
            "restitution"),
        "palette_primary": palette[0] if palette else None,
        "palette_accent": palette[2] if len(palette) > 2 else None,
        "background": spec.get("background"),
        "rivet_count": detail.get("rivet_count"),
        "dial_ticks": detail.get("dial_ticks"),
        "blade_glow": detail.get("blade_glow"),
        "duration_seconds": spec.get("duration_seconds"),
    }


def _apply_params(root, spec, params):
    """Apply known parameter fields; ValueError on bad values."""
    sim = spec["simulation"]
    speed = params.get("sword_speed_multiplier")
    bounce = params.get("bounce_multiplier")
    if speed is not None or bounce is not None:
        ov = spec.get("user_overrides") or {}
        speed = float(speed if speed is not None
                      else ov.get("blade_angular_speed_multiplier", 1.01))
        bounce = float(bounce if bounce is not None
                       else ov.get("split_bounce_multiplier", 1.01))
        if not (0.2 <= speed <= 6.0):
            raise ValueError("sword speed multiplier must be 0.2-6")
        if not (0.5 <= bounce <= 3.0):
            raise ValueError("bounce multiplier must be 0.5-3")
        sys.path.insert(0, str(root))
        from batch_videos.variants import _sync_speed_bounce
        _sync_speed_bounce(spec, speed, bounce,
                           (spec.get("user_overrides") or {}).get(
                               "base_video_id", spec.get("video_id")),
                           "edited in control panel")
    if params.get("gravity_y") is not None:
        gy = float(params["gravity_y"])
        if not (0 <= gy <= 4000):
            raise ValueError("gravity_y must be 0-4000")
        sim["gravity"]["y"] = gy
    if params.get("motion_profile") is not None:
        kind = str(params["motion_profile"])
        if kind not in MOTION_PROFILES:
            raise ValueError(f"bad motion profile {kind!r}")
        if MOTION_PROFILES[kind] is None:
            _blade(spec).pop("speed_profile", None)
        else:
            _blade(spec)["speed_profile"] = copy.deepcopy(
                MOTION_PROFILES[kind])
    ball = next((e for e in sim["entities"] if e.get("id") == "ball"), None)
    chamber = next((c for c in sim["colliders"]
                    if c.get("id") == "chamber"), None)
    for key, target, field in (
            ("ball_restitution", ball, "restitution"),
            ("ball_friction", ball, "friction"),
            ("chamber_restitution", chamber, "restitution")):
        if params.get(key) is not None and target is not None:
            value = float(params[key])
            if not (0 <= value <= 1.5):
                raise ValueError(f"{key} must be 0-1.5")
            target[field] = value
            mat = sim.get("materials", {}).get(
                "ball" if target is ball else "chamber")
            if isinstance(mat, dict) and field in mat:
                mat[field] = value
    palette = spec.setdefault("palette", [])
    for key, idx in (("palette_primary", 0), ("palette_accent", 2)):
        if params.get(key):
            color = str(params[key]).strip()
            if not re.fullmatch(r"#[0-9A-Fa-f]{6}", color):
                raise ValueError(f"{key} must be #RRGGBB")
            while len(palette) <= idx:
                palette.append("#FFFFFF")
            palette[idx] = color.upper()
            roles = (spec.get("visual_design") or {}).get("palette_roles")
            if isinstance(roles, dict):
                roles["primary" if idx == 0 else "accent"] = color.upper()
    if params.get("background"):
        color = str(params["background"]).strip()
        if not re.fullmatch(r"#[0-9A-Fa-f]{6}", color):
            raise ValueError("background must be #RRGGBB")
        spec["background"] = color.upper()
    detail_keys = ("rivet_count", "dial_ticks", "blade_glow")
    if any(params.get(k) is not None for k in detail_keys):
        detail = spec.setdefault("visual_design", {}).setdefault(
            "asset_detail", {})
        for key in detail_keys:
            if params.get(key) is not None:
                detail[key] = (int(params[key]) if key != "blade_glow"
                               else float(params[key]))
    if params.get("duration_seconds") is not None:
        spec["duration_seconds"] = float(params["duration_seconds"])
    return spec


def _save_spec(root, name, spec):
    """Validate + write spec, sync manifest sha + registry. Locked."""
    errors = validate_spec_dict(root, spec)
    if errors:
        raise ValueError("invalid spec: " + "; ".join(errors[:5]))
    entries = load_entries(root)
    if name not in entries:
        raise ValueError(f"unknown video: {name}")
    entry = entries[name]
    path = _spec_path(root, entry)
    if path is None:
        raise ValueError("no spec JSON recorded for this video")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(spec, indent=2, ensure_ascii=False) + "\n",
                    encoding="utf-8")
    sha = hashlib.sha256(json.dumps(
        spec, sort_keys=True).encode()).hexdigest()
    for manifest_path in sorted(
            (root / "batch_videos" / "batches").glob("*/manifest.json")):
        try:
            manifest = json.loads(manifest_path.read_text())
        except ValueError:
            continue
        changed = False
        for variant in manifest.get("variants", []):
            if variant.get("video_id") == name:
                variant["spec_sha256"] = sha
                if not entry.get("rendered_mp4"):
                    variant["render"] = {"status": "pending",
                                         "error": None}
                changed = True
        if changed:
            manifest_path.write_text(
                json.dumps(manifest, indent=2) + "\n")
    if not entry.get("rendered_mp4"):
        entry["render"] = {"status": "pending", "error": None}
    review._save(entries, root)
    return {"name": name, "spec_path": str(path), "spec_sha256": sha,
            "params": spec_params(spec)}


def record_param_edit(root, name, params):
    if not isinstance(params, dict) or not params:
        raise ValueError("no parameters given")
    unknown = set(params) - {k for k, _, _ in PARAM_FIELDS}
    if unknown:
        raise ValueError(f"unknown parameters: {sorted(unknown)}")
    with _LOCK:
        entries = load_entries(root)
        if name not in entries:
            raise ValueError(f"unknown video: {name}")
        _, spec = load_spec(root, entries[name])
        if spec is None:
            raise ValueError("spec JSON missing or unreadable")
        _apply_params(root, spec, params)
        return _save_spec(root, name, spec)


def record_raw_json(root, name, text):
    try:
        spec = json.loads(text)
    except (ValueError, TypeError) as exc:
        raise ValueError(f"bad JSON: {exc}") from exc
    if not isinstance(spec, dict):
        raise ValueError("spec must be a JSON object")
    if spec.get("video_id") != name:
        raise ValueError(
            f"video_id must stay {name!r} (got {spec.get('video_id')!r}); "
            "duplicate the JSON to make a new video")
    with _LOCK:
        return _save_spec(root, name, spec)


def _unique_name(entries, base):
    candidate, n = base, 2
    while candidate in entries:
        candidate = f"{base}-{n}"
        n += 1
    return candidate


def _add_to_batch(root, entry, spec, caption_story, title, change):
    """Append variant to today's batch manifest (create if needed)."""
    today = _date.today().isoformat()
    batch_dir = root / "batch_videos" / "batches" / today
    (batch_dir / "specs").mkdir(parents=True, exist_ok=True)
    (batch_dir / "captions").mkdir(parents=True, exist_ok=True)
    spec_path = batch_dir / "specs" / f"{entry['name']}.json"
    spec_path.write_text(json.dumps(spec, indent=2, ensure_ascii=False)
                         + "\n", encoding="utf-8")
    hashtags_yt = entry.get("hashtags") or (
        "#Shorts #satisfying #oddlysatisfying #physics #simulation "
        "#loop #asmr #history")
    hashtags_ig = hashtags_yt.replace("#Shorts ", "#reels ")
    for kind, tags in (("youtube", hashtags_yt),
                       ("instagram", hashtags_ig)):
        (batch_dir / "captions" / f"{entry['name']}.{kind}.txt").write_text(
            f"{caption_story or ''}\n\n{tags}\n", encoding="utf-8")
    manifest_path = batch_dir / "manifest.json"
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text())
    else:
        manifest = {"date": today, "seed_video_id": entry.get("parent_seed"),
                    "seed_spec_path": None, "count": 0,
                    "next_seed_video_id": entry["name"], "variants": []}
    manifest["variants"].append({
        "index": len(manifest["variants"]) + 1,
        "video_id": entry["name"], "title": title, "change": change,
        "changed_parameters": {}, "spec_path": str(spec_path),
        "spec_sha256": hashlib.sha256(json.dumps(
            spec, sort_keys=True).encode()).hexdigest(),
        "caption_story": caption_story, "video_path": None,
        "render": {"status": "pending", "error": None},
        "youtube": {"status": "pending", "video_id": None, "url": None},
        "instagram": {"status": "pending", "media_id": None, "url": None},
        "cleanup": {"status": "pending", "cleaned_at": None,
                    "bytes_freed": 0},
        "review": reg.blank_review(), "upload_gate": {"status": "pending"},
    })
    manifest["count"] = len(manifest["variants"])
    manifest["next_seed_video_id"] = entry["name"]
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    entry["spec_path"] = str(spec_path)
    return spec_path


def record_duplicate(root, name, new_name=None):
    with _LOCK:
        entries = load_entries(root)
        if name not in entries:
            raise ValueError(f"unknown video: {name}")
        _, spec = load_spec(root, entries[name])
        if spec is None:
            raise ValueError("spec JSON missing or unreadable")
        new = _unique_name(entries, new_name or f"{name}-copy")
        if not _NAME_RE.match(new):
            raise ValueError(f"bad video name: {new!r}")
        spec = copy.deepcopy(spec)
        spec["video_id"] = new
        spec["output_name"] = f"{new}.mp4"
        errors = validate_spec_dict(root, spec)
        if errors:
            raise ValueError("invalid spec: " + "; ".join(errors[:5]))
        entry = reg.blank_entry(new, None)
        entry["parent_seed"] = name
        entry["mutation"] = f"duplicate of {name}"
        entry["title"] = entries[name].get("title")
        entry["caption_story"] = entries[name].get("caption_story")
        entry["caption"] = entries[name].get("caption")
        _add_to_batch(root, entry, spec, entry["caption_story"],
                      entry["title"], entry["mutation"])
        entries[new] = entry
        review._save(entries, root)
        return {"name": new, "duplicated_from": name}


def record_next_variant(root, name, mutation_slug):
    with _LOCK:
        entries = load_entries(root)
        if name not in entries:
            raise ValueError(f"unknown video: {name}")
        _, spec = load_spec(root, entries[name])
        if spec is None:
            raise ValueError("spec JSON missing or unreadable")
        sys.path.insert(0, str(root))
        from batch_videos.variants import _catalog, assert_invariants
        catalog = {m.slug: m for m in _catalog(spec)}
        if mutation_slug not in catalog:
            raise ValueError(
                f"unknown mutation {mutation_slug!r}; choose from "
                f"{sorted(catalog)}")
        mutation = catalog[mutation_slug]
        new = _unique_name(entries, f"{name}-{mutation_slug}")
        spec = copy.deepcopy(spec)
        changed = mutation.apply(spec, __import__("random").Random(new))
        spec["video_id"] = new
        spec["output_name"] = f"{new}.mp4"
        spec["title"] = f"{mutation.title_hook} #Shorts"
        spec["single_variable"] = mutation.description
        assert_invariants(spec)
        errors = validate_spec_dict(root, spec)
        if errors:
            raise ValueError("invalid spec: " + "; ".join(errors[:5]))
        entry = reg.blank_entry(new, None)
        entry["parent_seed"] = name
        entry["mutation"] = mutation.description
        entry["title"] = spec["title"]
        entry["caption_story"] = _next_story(root, None)
        _add_to_batch(root, entry, spec, entry["caption_story"],
                      entry["title"], mutation.description)
        entries[new] = entry
        review._save(entries, root)
        return {"name": new, "from": name, "mutation": mutation_slug,
                "changed": changed}


def _next_story(root, current):
    bank = root / "batch_videos" / "caption_bank.md"
    if not bank.is_file():
        return None
    stories, in_ready = [], False
    for line in bank.read_text(encoding="utf-8").splitlines():
        if line.strip() == "## Ready":
            in_ready = True
        elif line.startswith("## "):
            in_ready = False
        elif in_ready and line.startswith("- "):
            stories.append(line[2:].strip())
    for story in stories:
        if story != current:
            return story
    return stories[0] if stories else None


def record_next_story(root, name):
    with _LOCK:
        entries = load_entries(root)
        if name not in entries:
            raise ValueError(f"unknown video: {name}")
        story = _next_story(root, entries[name].get("caption_story"))
        if not story:
            raise ValueError("caption bank has no Ready stories")
    hashtags = entries[name].get("hashtags") or (
        "#Shorts #satisfying #oddlysatisfying #physics #simulation "
        "#loop #asmr #history")
    return record_edit(root, name, None, f"{story}\n\n{hashtags}")


def record_hashtags(root, name, hashtags):
    tags = " ".join(str(hashtags or "").split())
    if tags and not all(t.startswith("#") for t in tags.split()):
        raise ValueError("hashtags must each start with #")
    with _LOCK:
        entries = load_entries(root)
        if name not in entries:
            raise ValueError(f"unknown video: {name}")
        entries[name]["hashtags"] = tags or None
        story = entries[name].get("caption_story") or ""
        review._save(entries, root)
    return record_edit(root, name, None, f"{story}\n\n{tags}".strip())


def record_mark_seed(root, name):
    with _LOCK:
        entries = load_entries(root)
        if name not in entries:
            raise ValueError(f"unknown video: {name}")
        path = _spec_path(root, entries[name])
        if path is None or not path.is_file():
            raise ValueError("no spec JSON to mark as seed")
        state = root / "batch_videos" / "last_seed.json"
        state.parent.mkdir(parents=True, exist_ok=True)
        state.write_text(json.dumps({
            "spec_path": str(path), "video_id": name,
            "date": _date.today().isoformat()}, indent=2) + "\n")
        return {"name": name, "seed_spec_path": str(path)}


def mutation_slugs(root, entry):
    _, spec = load_spec(root, entry)
    if spec is None:
        return []
    try:
        sys.path.insert(0, str(root))
        from batch_videos.variants import _catalog
        return [(m.slug, m.description) for m in _catalog(spec)]
    except Exception:
        return []


def sorted_entries(entries):
    order = {d: i for i, d in enumerate(DECISION_ORDER)}
    return sorted(entries.values(), key=lambda e: (
        order.get(reg.ensure_review(e)["decision"], 9),
        not bool(e.get("rendered_mp4")), e["name"]))


def section_of(entry) -> str:
    decision = reg.ensure_review(entry)["decision"]
    uploaded = [p for p in ("youtube", "instagram")
                if entry.get(p, {}).get("status") == "uploaded"]
    if decision == "rejected" or reg.ensure_review(entry).get("superseded"):
        return "rejected"
    if len(uploaded) == 2 or entry.get("files_deleted"):
        return "uploaded"
    if not entry.get("rendered_mp4") and entry.get("spec_path"):
        return "awaiting_render"
    if decision == "approved" and entry.get("rendered_mp4"):
        return "approved_upload"
    if uploaded:
        return "uploaded"
    return "awaiting_review"


SECTIONS = (
    ("awaiting_render", "JSONs awaiting render"),
    ("awaiting_review", "Awaiting review"),
    ("approved_upload", "Approved — awaiting upload"),
    ("uploaded", "Uploaded"),
    ("rejected", "Rejected / superseded"),
)


def resolve_video_path(root, entry):
    mp4 = entry.get("rendered_mp4")
    if not mp4:
        return None
    root_resolved = root.resolve()
    candidate = Path(mp4)
    if not candidate.is_absolute():
        candidate = root_resolved / candidate
    try:
        resolved = candidate.resolve()
    except OSError:
        return None
    if root_resolved not in resolved.parents:
        return None
    return resolved


def find_batch(root, name):
    """(date, count) of the batch manifest containing variant, or None."""
    for manifest_path in sorted(
            (root / "batch_videos" / "batches").glob("*/manifest.json")):
        try:
            manifest = json.loads(manifest_path.read_text())
        except ValueError:
            continue
        if any(v.get("video_id") == name
               for v in manifest.get("variants", [])):
            return manifest.get("date") or manifest_path.parent.name, \
                manifest.get("count")
    return None


# ------------------------------------------------------------------ jobs

class JobQueue:
    """One-at-a-time background jobs; command_runner injectable."""

    def __init__(self, root, command_runner=None):
        self.root = root
        self.command_runner = command_runner or self._subprocess
        self.jobs: dict[str, dict] = {}
        self.queue: queue.Queue = queue.Queue()
        self.thread = threading.Thread(target=self._worker, daemon=True)
        self.thread.start()

    @staticmethod
    def _subprocess(argv, cwd):
        proc = subprocess.run(argv, cwd=cwd, capture_output=True,
                              text=True)
        return proc.returncode, (proc.stdout or "") + (proc.stderr or "")

    def _python(self):
        candidate = self.root.parent / ".venv" / "bin" / "python"
        return str(candidate) if candidate.is_file() else sys.executable

    def build_commands(self, action, name, entry, options=None):
        """argv lists for an action; ValueError if not applicable."""
        if not _NAME_RE.match(name):
            raise ValueError(f"bad video name: {name!r}")
        py = self._python()
        repo = self.root.parent
        batch = find_batch(self.root, name)
        runner = [py, "batch_videos/runner.py", "run", "--execute",
                  "--only", name]
        if action == "render":
            if batch:
                date, count = batch
                return [(runner + ["--date", date, "--count", str(count),
                                   "--render-only"], self.root)]
            spec = entry.get("spec_path")
            if not spec:
                raise ValueError("no spec JSON to render")
            return [([py, "build_video.py", spec,
                      "--asset", "astrolabe-reliquary"], self.root)]
        if action in ("upload_youtube", "upload_instagram", "upload_both"):
            if not entry.get("rendered_mp4"):
                raise ValueError("not rendered yet")
            platforms = {"upload_youtube": "youtube",
                         "upload_instagram": "instagram",
                         "upload_both": "both"}[action]
            if platforms in ("instagram", "both") \
                    and not instagram_ready(self.root):
                raise ValueError(
                    "Instagram blocked: Meta OAuth not set up "
                    "(instagram-publisher/profiles/twoballloop.env missing)")
            options = options or {}
            privacy = options.get("privacy", "public")
            if privacy not in ("public", "unlisted", "private"):
                raise ValueError(f"bad privacy {privacy!r}")
            if batch:
                date, count = batch
                cmd = runner + ["--date", date, "--count", str(count),
                                "--platform", platforms,
                                "--privacy", privacy]
                if options.get("made_for_kids"):
                    cmd.append("--made-for-kids")
                if options.get("notify_subscribers"):
                    cmd.append("--notify-subscribers")
                return [(cmd, self.root)]
            mp4 = resolve_video_path(self.root, entry)
            if mp4 is None:
                raise ValueError("video path not inside folder")
            title = entry.get("title") or name
            caption = entry.get("caption") or entry.get("caption_story") or ""
            cap_file = self.root / ".review_captions" / f"{name}.txt"
            cap_file.parent.mkdir(parents=True, exist_ok=True)
            cap_file.write_text(caption.rstrip() + "\n")
            cmds = []
            if platforms in ("youtube", "both"):
                yt = [py, "youtube-uploader/publish.py", "publish",
                      str(mp4), "--profile", "twoballloop",
                      "--title", title,
                      "--description-file", str(cap_file),
                      "--privacy", privacy,
                      "--made-for-kids" if options.get("made_for_kids")
                      else "--no-made-for-kids",
                      "--notify-subscribers"
                      if options.get("notify_subscribers")
                      else "--no-notify-subscribers"]
                cmds.append((yt, repo))
            if platforms in ("instagram", "both"):
                cmds.append(([py, "instagram-publisher/publish.py",
                              "publish", "--profile", "twoballloop",
                              "--video", str(mp4),
                              "--caption-file", str(cap_file)], repo))
            return cmds
        if action == "cleanup":
            if batch:
                date, _ = batch
                return [([py, "batch_videos/runner.py", "cleanup",
                          "--date", date], self.root)]
            return []  # handled inline via registry.delete_entry
        raise ValueError(f"bad action {action!r}")

    def submit(self, action, names, options=None):
        entries = load_entries(self.root)
        created = []
        for name in names:
            if name not in entries:
                raise ValueError(f"unknown video: {name}")
            entry = entries[name]
            commands = self.build_commands(action, name, entry, options)
            if action.startswith("upload"):
                # Clicking upload is his approval; gate still holds.
                record_decision(self.root, [name], "approved")
            job = {"id": uuid.uuid4().hex[:8], "action": action,
                   "name": name, "status": "queued", "log": "",
                   "created_at": time.time(), "commands": commands,
                   "options": options or {}}
            self.jobs[job["id"]] = job
            self.queue.put(job["id"])
            created.append({k: job[k] for k in
                            ("id", "action", "name", "status")})
        return created

    def _worker(self):
        while True:
            job_id = self.queue.get()
            job = self.jobs[job_id]
            if job["status"] == "cancelled":
                self.queue.task_done()
                continue
            job["status"] = "running"
            try:
                if job["action"] == "cleanup" and not job["commands"]:
                    result = record_delete(self.root, [job["name"]])
                    job["log"] = json.dumps(result)
                    job["status"] = "done"
                else:
                    for argv, cwd in job["commands"]:
                        code, output = self.command_runner(argv, cwd)
                        job["log"] = (job["log"] + f"$ {' '.join(argv)}\n"
                                      + output)[-4000:]
                        if code != 0:
                            job["status"] = "failed"
                            break
                    else:
                        job["status"] = "done"
                # reflect receipts/renders in the registry
                with _LOCK:
                    reg.cmd_sync(self.root)
            except Exception as exc:  # job must never kill the worker
                job["status"] = "failed"
                job["log"] = (job["log"] + f"\nerror: {exc}")[-4000:]
            finally:
                self.queue.task_done()

    def submit_plan(self, date, count):
        """Queue runner plan (JSONs only; never renders/uploads)."""
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(date)):
            raise ValueError("date must be YYYY-MM-DD")
        if isinstance(count, bool) or not isinstance(count, int) \
                or not 1 <= count <= 50:
            raise ValueError("count must be between 1 and 50")
        argv = [self._python(), "batch_videos/runner.py", "plan",
                "--date", date, "--count", str(count)]
        job = {"id": uuid.uuid4().hex[:8], "action": "plan",
               "name": f"batch-{date}", "status": "queued", "log": "",
               "created_at": time.time(),
               "commands": [(argv, self.root)], "options": {}}
        self.jobs[job["id"]] = job
        self.queue.put(job["id"])
        return {k: job[k] for k in ("id", "action", "name", "status")}

    def cancel(self, job_id):
        job = self.jobs.get(job_id)
        if job is None:
            raise ValueError(f"unknown job: {job_id}")
        if job["status"] != "queued":
            raise ValueError(
                f"job is {job['status']}; only queued jobs can cancel")
        job["status"] = "cancelled"
        job["log"] = (job["log"] + "\ncancelled by Adarsh")[-4000:]
        return {k: job[k] for k in ("id", "action", "name", "status")}

    def clear_finished(self):
        removed = 0
        for job_id in list(self.jobs.keys()):
            if self.jobs[job_id]["status"] in ("done", "failed", "cancelled"):
                del self.jobs[job_id]
                removed += 1
        return removed

    def status(self):
        progress = {"queued": 5, "running": 50, "done": 100,
                    "failed": 100, "cancelled": 100}
        return [{**{k: j[k] for k in ("id", "action", "name", "status",
                                      "log", "created_at")},
                 "progress": progress.get(j["status"], 0)}
                for j in sorted(self.jobs.values(),
                                key=lambda j: j["created_at"], reverse=True)]


# ------------------------------------------------------- dashboard data

def _dir_size_bytes(path: Path) -> int:
    if not path.exists():
        return 0
    total = 0
    for item in path.rglob("*"):
        try:
            if item.is_file():
                total += item.stat().st_size
        except OSError:
            continue
    return total


def _fmt_bytes(n: int) -> str:
    value = float(max(0, n))
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024
    return f"{int(n)} B"


def youtube_ready(root: Path) -> bool:
    yt_dir = root.parent / "youtube-uploader" / "profiles" / "twoballloop"
    return (yt_dir / "token.json").is_file()


def caption_bank_data(root: Path) -> dict:
    bank = root / "batch_videos" / "caption_bank.md"
    ready, used = [], []
    if not bank.is_file():
        return {"ready": ready, "used": used}
    section = None
    for line in bank.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped == "## Ready":
            section = "ready"
        elif stripped == "## Used":
            section = "used"
        elif stripped.startswith("## "):
            section = None
        elif section and stripped.startswith("- "):
            story = stripped[2:].strip()
            if story:
                (ready if section == "ready" else used).append(story)
    return {"ready": ready, "used": used}


def add_caption_story(root: Path, story: str) -> dict:
    cleaned = " ".join(str(story or "").splitlines()).strip()
    if len(cleaned) < 12:
        raise ValueError("story must be at least 12 characters")
    with _LOCK:
        bank = root / "batch_videos" / "caption_bank.md"
        bank.parent.mkdir(parents=True, exist_ok=True)
        if not bank.is_file():
            bank.write_text("# Batch-videos caption bank\n\n## Used\n\n## Ready\n\n",
                            encoding="utf-8")
        text = bank.read_text(encoding="utf-8")
        if "## Ready" not in text:
            text = text.rstrip() + "\n\n## Ready\n"
        text = text.rstrip() + f"\n- {cleaned}\n"
        bank.write_text(text, encoding="utf-8")
    return {"story": cleaned, **caption_bank_data(root)}


def system_info(root: Path) -> dict:
    import shutil
    last_seed = None
    seed_file = root / "batch_videos" / "last_seed.json"
    if seed_file.is_file():
        try:
            last_seed = json.loads(seed_file.read_text(encoding="utf-8"))
        except ValueError:
            last_seed = None
    batches = []
    for manifest_path in sorted(
            (root / "batch_videos" / "batches").glob("*/manifest.json"),
            reverse=True):
        try:
            m = json.loads(manifest_path.read_text(encoding="utf-8"))
        except ValueError:
            continue
        variants = m.get("variants") or []
        batches.append({
            "date": m.get("date") or manifest_path.parent.name,
            "count": m.get("count", len(variants)),
            "seed_video_id": m.get("seed_video_id"),
            "next_seed_video_id": m.get("next_seed_video_id"),
            "rendered": sum(1 for v in variants if v.get("video_path")),
            "uploaded_yt": sum(
                1 for v in variants
                if (v.get("youtube") or {}).get("status") == "uploaded"),
            "uploaded_ig": sum(
                1 for v in variants
                if (v.get("instagram") or {}).get("status") == "uploaded"),
        })
    ffmpeg_ok = bool(shutil.which("ffmpeg")
                     or (root.parent / ".venv" / "bin" / "ffmpeg").is_file())
    return {
        "youtube_ready": youtube_ready(root),
        "instagram_ready": instagram_ready(root),
        "python_version": sys.version.split()[0],
        "ffmpeg_available": ffmpeg_ok,
        "runs_size": _fmt_bytes(_dir_size_bytes(root / "runs")),
        "outputs_size": _fmt_bytes(_dir_size_bytes(root / "outputs")),
        "last_seed": last_seed,
        "batches": batches,
    }



# ------------------------------------------------------- dashboard extras
# Settings, stats, activity, create-JSONs (dashboard redesign).
# Settings persist to dashboard_settings.json beside the registry;
# they only set form defaults, never upload/delete anything by themselves.

SETTINGS_FILE = "dashboard_settings.json"
DEFAULT_SETTINGS = {
    "default_privacy": "public",
    "default_made_for_kids": False,
    "default_notify_subscribers": False,
    "default_layout": "grid",
    "default_sort": "newest",
    "default_platform": "youtube",
}


def load_settings(root: Path) -> dict:
    settings = dict(DEFAULT_SETTINGS)
    path = root / SETTINGS_FILE
    if path.is_file():
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(saved, dict):
                settings.update({k: v for k, v in saved.items()
                                 if k in DEFAULT_SETTINGS})
        except ValueError:
            pass
    return settings


def save_settings(root: Path, payload) -> dict:
    if not isinstance(payload, dict) or not payload:
        raise ValueError("no settings given")
    unknown = set(payload) - set(DEFAULT_SETTINGS)
    if unknown:
        raise ValueError(f"unknown settings: {sorted(unknown)}")
    settings = load_settings(root)
    if "default_privacy" in payload:
        if payload["default_privacy"] not in ("public", "unlisted",
                                              "private"):
            raise ValueError("default_privacy must be public, unlisted "
                             "or private")
        settings["default_privacy"] = payload["default_privacy"]
    for key in ("default_made_for_kids", "default_notify_subscribers"):
        if key in payload:
            if not isinstance(payload[key], bool):
                raise ValueError(f"{key} must be true or false")
            settings[key] = payload[key]
    if "default_layout" in payload:
        if payload["default_layout"] not in ("grid", "list"):
            raise ValueError("default_layout must be grid or list")
        settings["default_layout"] = payload["default_layout"]
    if "default_sort" in payload:
        if payload["default_sort"] not in ("newest", "name", "stage"):
            raise ValueError("default_sort must be newest, name or stage")
        settings["default_sort"] = payload["default_sort"]
    if "default_platform" in payload:
        if payload["default_platform"] not in ("youtube", "instagram",
                                               "both"):
            raise ValueError("default_platform must be youtube, "
                             "instagram or both")
        settings["default_platform"] = payload["default_platform"]
    with _LOCK:
        (root / SETTINGS_FILE).write_text(
            json.dumps(settings, indent=2) + "\n", encoding="utf-8")
    return settings


def dashboard_stats(root: Path, jobs=None) -> dict:
    entries = load_entries(root)
    by_section = {key: 0 for key, _ in SECTIONS}
    failed = 0
    for entry in entries.values():
        by_section[section_of(entry)] += 1
        rs = entry.get("render") or {}
        if rs.get("status") == "failed" and not entry.get("rendered_mp4"):
            failed += 1
    jobs_list = jobs or []
    return {
        "total": len(entries),
        "jsons_awaiting_render": by_section["awaiting_render"],
        "rendering": sum(1 for j in jobs_list
                         if j.get("status") in ("queued", "running")),
        "awaiting_review": by_section["awaiting_review"],
        "approved": by_section["approved_upload"],
        "uploaded": by_section["uploaded"],
        "rejected": by_section["rejected"],
        "failed": failed,
        "caption_bank_remaining": len(caption_bank_data(root)["ready"]),
        "instagram_ready": instagram_ready(root),
        "youtube_ready": youtube_ready(root),
    }


def activity_log(root: Path, jobs=None, limit=60) -> list:
    """Recent decisions/uploads/deletes/batches/jobs, newest first."""
    events = []

    def add(when, kind, name, detail=""):
        if when:
            events.append({"when": str(when), "kind": kind,
                           "name": name, "detail": detail})

    for entry in load_entries(root).values():
        name = entry.get("name", "?")
        review = reg.ensure_review(entry)
        add(entry.get("created_at"), "created", name,
            entry.get("mutation") or "")
        if review.get("decision") != "awaiting_review":
            add(review.get("decided_at"), "decision", name,
                review.get("decision") or "")
        for platform in ("youtube", "instagram"):
            info = entry.get(platform) or {}
            if info.get("status") == "uploaded":
                add(info.get("uploaded_at"), "upload", name,
                    f"{platform} {info.get('url') or ''}".strip())
        add(entry.get("deleted_at"), "files_deleted", name, "")
    for manifest_path in sorted(
            (root / "batch_videos" / "batches").glob("*/manifest.json")):
        try:
            manifest = json.loads(manifest_path.read_text())
        except ValueError:
            continue
        date = manifest.get("date") or manifest_path.parent.name
        add(date, "batch", f"batch {date}",
            f"{manifest.get('count', 0)} JSONs planned")
    for job in jobs or []:
        created = job.get("created_at")
        when = None
        if isinstance(created, (int, float)):
            from datetime import datetime, timezone
            when = datetime.fromtimestamp(
                created, timezone.utc).isoformat()
        add(when, "job", job.get("name", "?"),
            f"{job.get('action')} {job.get('status')}")
    events.sort(key=lambda e: e["when"], reverse=True)
    return events[:limit]


def all_mutations(root: Path, entries) -> list:
    """Mutation catalog from the first readable spec, else []."""
    for entry in sorted_entries(entries):
        slugs = mutation_slugs(root, entry)
        if slugs:
            return slugs
    return []


def seed_entry_name(root: Path, entries):
    seed_file = root / "batch_videos" / "last_seed.json"
    if seed_file.is_file():
        try:
            name = json.loads(seed_file.read_text()).get("video_id")
            if name in entries:
                return name
        except ValueError:
            pass
    for entry in sorted_entries(entries):
        if entry.get("spec_path"):
            return entry["name"]
    return None


def validate_create_payload(root: Path, payload) -> dict:
    """Validate Create-JSONs form; ValueError with a clear message."""
    if not isinstance(payload, dict):
        raise ValueError("create payload must be an object")
    mutations = payload.get("mutations") or []
    if not isinstance(mutations, list) or not all(
            isinstance(m, str) for m in mutations):
        raise ValueError("mutations must be a list of strings")
    mutations = list(dict.fromkeys(mutations))  # dedupe, keep order
    count = payload.get("count")
    if mutations:
        if count is not None and count != len(mutations):
            raise ValueError(
                "count must match the number of selected mutations "
                f"({len(mutations)}), or leave count empty")
        count = len(mutations)
    if isinstance(count, bool) or not isinstance(count, int):
        raise ValueError("count must be a whole number")
    if not 1 <= count <= 50:
        raise ValueError("count must be between 1 and 50")
    date = payload.get("date") or _date.today().isoformat()
    if not isinstance(date, str) or not re.fullmatch(
            r"\d{4}-\d{2}-\d{2}", date):
        raise ValueError("date must be YYYY-MM-DD")
    try:
        _date.fromisoformat(date)
    except ValueError:
        raise ValueError("date must be a real calendar date") from None
    seed_name = payload.get("seed_name") or None
    if seed_name is not None and not _NAME_RE.match(str(seed_name)):
        raise ValueError(f"bad seed name: {seed_name!r}")
    return {"count": count, "date": date, "mutations": mutations,
            "seed_name": seed_name}


def record_create_jsons(root: Path, jobs, payload) -> dict:
    """Create JSONs: mutations -> next-variant from seed (sync);
    plain count -> runner plan job (argv only, no render/upload)."""
    spec = validate_create_payload(root, payload)
    entries = load_entries(root)
    if spec["mutations"]:
        seed_name = spec["seed_name"] or seed_entry_name(root, entries)
        if not seed_name or seed_name not in entries:
            raise ValueError("no seed video with a spec JSON; pick one")
        catalog = {slug for slug, _ in mutation_slugs(
            root, entries[seed_name])}
        unknown = [m for m in spec["mutations"] if m not in catalog]
        if unknown:
            raise ValueError(
                f"unknown mutations: {unknown}; choose from "
                f"{sorted(catalog)}")
        created = [record_next_variant(root, seed_name, slug)
                   for slug in spec["mutations"]]
        return {"mode": "mutations", "seed_name": seed_name,
                "created": created}
    ready = len(caption_bank_data(root)["ready"])
    if ready < spec["count"]:
        raise ValueError(
            f"caption bank has {ready} Ready stories, need "
            f"{spec['count']}; add stories in Caption Bank first")
    job = jobs.submit_plan(spec["date"], spec["count"])
    return {"mode": "plan", "date": spec["date"],
            "count": spec["count"], "jobs": [job]}


# ------------------------------------------------------------------ page

PLATFORM_LABELS = {"youtube": "YouTube", "instagram": "Instagram"}


def _humanize(value):
    return str(value or "unknown").replace("_", " ")


def _fmt_date(value):
    if not value:
        return None
    text = str(value)
    return text[:10] if len(text) >= 10 else text


def _upload_status(entry):
    parts = []
    for platform in ("youtube", "instagram"):
        p = entry.get(platform) or {}
        status = p.get("status") or "unknown"
        label = PLATFORM_LABELS[platform]
        ident = p.get("video_id") or p.get("media_id")
        if status == "uploaded" and p.get("url"):
            text = f"{label} · {ident}" if ident else f"{label} · uploaded"
            parts.append(
                f'<span class="chip ok">'
                f'<a href="{html.escape(p["url"], quote=True)}">'
                f'{html.escape(text)}</a></span>')
        elif status == "uploaded":
            text = f"{label} · {ident}" if ident else f"{label} · uploaded"
            parts.append(f'<span class="chip ok">{html.escape(text)}</span>')
        else:
            parts.append(f'<span class="chip">{label}: '
                         f'{html.escape(_humanize(status))}</span>')
    return " ".join(parts)


def _date_lines(entry, review):
    bits = []
    for label, value in (
            ("created", entry.get("created_at")),
            ("decided", review.get("decided_at")),
            ("YouTube uploaded",
             (entry.get("youtube") or {}).get("uploaded_at")),
            ("Instagram uploaded",
             (entry.get("instagram") or {}).get("uploaded_at")),
            ("files deleted", entry.get("deleted_at"))):
        date = _fmt_date(value)
        if date:
            bits.append(f"{label} {date}")
    if not bits:
        return ""
    return f'<p class="muted dates">{html.escape(" · ".join(bits))}</p>'


def _stage_label(section):
    return {"awaiting_render": "JSON", "awaiting_review": "Review",
            "approved_upload": "Upload", "uploaded": "Done",
            "rejected": "Rejected"}.get(section, section)


def _primary_buttons(section, render_failed, ig_disabled):
    if section == "awaiting_render":
        label = "Retry render" if render_failed else "Render video"
        return (f'<button class="primary" data-job="render">{label}</button>')
    if section == "awaiting_review":
        return ('<button class="primary" data-job="upload_youtube">'
                'Approve + Upload YouTube</button> '
                '<button class="approve" data-act="approved">Approve</button> '
                '<button class="reject" data-act="rejected">Reject</button>')
    if section == "approved_upload":
        return ('<button class="primary" data-job="upload_youtube">'
                'Upload YouTube</button> '
                f'<button data-job="upload_both"{ig_disabled}>'
                'Upload both</button>')
    return ""


def _param_tab_content(entry, root):
    _, spec = load_spec(root, entry)
    if spec is None:
        return (
            '<p class="muted">No readable spec JSON for this entry; parameter editing unavailable.</p>',
            '<p class="muted">No spec JSON available.</p>',
            '',
        )
    params = spec_params(spec)
    fields = []
    for key, label, kind in PARAM_FIELDS:
        value = params.get(key)
        if kind == "profile":
            options = "".join(
                f'<option value="{k}"'
                f'{" selected" if value == k else ""}>{k}</option>'
                for k in MOTION_PROFILES)
            fields.append(
                f'<label class="field">{label}'
                f'<select class="param" data-param="{key}">{options}'
                '</select></label>')
        elif kind == "color":
            fields.append(
                f'<label class="field">{label}'
                f'<input class="param color" data-param="{key}" '
                f'type="color" value="{html.escape(str(value or "#FFFFFF"), quote=True)}">'
                '</label>')
        else:
            step = "1" if kind == "int" else "any"
            fields.append(
                f'<label class="field">{label}'
                f'<input class="param" data-param="{key}" type="number" '
                f'step="{step}" value="{html.escape(str(value if value is not None else ""), quote=True)}">'
                '</label>')
    raw = html.escape(json.dumps(spec, indent=2, ensure_ascii=False))
    mutations = mutation_slugs(root, entry)
    mut_options = "".join(
        f'<option value="{html.escape(slug, quote=True)}">'
        f'{html.escape(slug)} — {html.escape(desc)}</option>'
        for slug, desc in mutations)
    params_html = f"""
<div class="param-grid">{''.join(fields)}</div>
<div class="actions">
  <button class="primary sm" data-params-save="1">Save parameters</button>
  <span class="muted">Validated before saving; re-render after changes.</span>
</div>"""
    raw_html = f"""
<div class="actions">
  <button class="sm ghost" data-json-format="1">Format JSON</button>
  <button class="sm ghost" data-json-copy="1">Copy JSON</button>
</div>
<textarea class="raw-json" rows="14" spellcheck="false">{raw}</textarea>
<div class="actions">
  <button class="primary sm" data-raw-save="1">Validate + save JSON</button>
</div>"""
    create_html = f"""
<label class="field">Next variant mutation
  <select class="mutation-select">{mut_options}</select></label>
<div class="actions">
  <button class="sm" data-next-variant="1">Create next variant JSON</button>
  <button class="sm" data-duplicate="1">Duplicate JSON</button>
  <button class="sm" data-mark-seed="1">Mark as seed for next batch</button>
</div>"""
    return params_html, raw_html, create_html


def _spec_blueprint(spec, mutation, esc):
    if not spec:
        return (f'<div class="placeholder" data-open-drawer="details">'
                '<strong>JSON ready</strong>'
                f'<span class="muted">{esc(mutation or "not rendered yet")}</span></div>')
    params = spec_params(spec)
    swatches = []
    for k in ("palette_primary", "palette_accent", "background"):
        c = params.get(k)
        if c and re.fullmatch(r"#[0-9A-Fa-f]{6}", str(c)):
            swatches.append(f'<span class="swatch" title="{esc(k)}: {esc(str(c))}" style="background:{esc(str(c))}"></span>')
    swatch_html = f'<div class="swatch-row">{"".join(swatches)}</div>' if swatches else ""
    speed = params.get("sword_speed_multiplier")
    label = f"Sword {speed}x" if speed is not None else "JSON ready"
    return (
        '<div class="placeholder" data-open-drawer="details">'
        f'<strong>{esc(str(label))}</strong>'
        f'{swatch_html}'
        '</div>'
    )



def _entry_metrics(entry, spec):
    """Payoff/peak/duration/score when recorded anywhere sensible."""
    found = {}
    sources = [entry, entry.get("metrics") or {},
               (entry.get("render") or {}).get("metrics") or {},
               spec or {}]
    aliases = {
        "payoff": ("payoff", "payoff_image", "ending_payoff"),
        "peak balls": ("peak_balls", "peak_ball_count", "max_balls"),
        "duration": ("duration_seconds", "duration"),
        "score": ("score", "quality_score", "seed_score"),
    }
    for label, keys in aliases.items():
        for source in sources:
            if not isinstance(source, dict):
                continue
            for key in keys:
                value = source.get(key)
                if value not in (None, "", [], {}):
                    found[label] = value
                    break
            if label in found:
                break
    return found


def _stage_timeline(entry, section):
    steps = [("JSON", bool(entry.get("spec_path"))),
             ("Rendered", bool(entry.get("rendered_mp4"))),
             ("Reviewed", reg.ensure_review(entry)["decision"]
              != "awaiting_review"),
             ("YouTube", (entry.get("youtube") or {}).get("status")
              == "uploaded"),
             ("Instagram", (entry.get("instagram") or {}).get("status")
              == "uploaded")]
    items = "".join(
        f'<li class="{"done" if done else "todo"}">'
        f'<span class="tl-dot"></span>{label}</li>'
        for label, done in steps)
    return f'<ol class="timeline" aria-label="Stage timeline">{items}</ol>'


def _detail_extra(entry, root, section, spec):
    """Drawer-only detail: timeline, metrics, paths, sha, dates."""
    esc = html.escape
    metrics = _entry_metrics(entry, spec)
    metric_html = ""
    if metrics:
        tiles = "".join(
            f'<div class="info-tile"><div class="info-tile-label">'
            f'{esc(label)}</div><div class="info-tile-value">'
            f'{esc(str(value)[:120])}</div></div>'
            for label, value in metrics.items())
        metric_html = f'<div class="info-grid">{tiles}</div>'
    sha = ""
    if spec is not None:
        sha = hashlib.sha256(json.dumps(
            spec, sort_keys=True).encode()).hexdigest()
    rows = []
    for label, value in (
            ("Spec JSON", entry.get("spec_path")),
            ("Rendered MP4", entry.get("rendered_mp4")),
            ("Spec SHA-256", sha or None),
            ("Parent seed", entry.get("parent_seed")),
            ("Created", entry.get("created_at")),
            ("Decided", reg.ensure_review(entry).get("decided_at"))):
        if value:
            rows.append(
                f'<div class="path-row"><span class="muted">{label}</span>'
                f'<code>{esc(str(value))}</code>'
                f'<button class="sm ghost" data-copy-text='
                f'"{esc(str(value), quote=True)}">Copy</button></div>')
    return (f'<div class="detail-extra">{_stage_timeline(entry, section)}'
            f'{metric_html}{"".join(rows)}</div>')


def _card(entry, root, ig_ready, jobs=None, settings=None):
    r = reg.ensure_review(entry)
    name, esc = entry["name"], html.escape
    decision, section = r["decision"], section_of(entry)
    render_state = entry.get("render") or {}
    render_failed = render_state.get("status") == "failed" \
        and not entry.get("rendered_mp4")
    mutation = (entry.get("mutation") or "").strip()
    _, spec_obj = load_spec(root, entry)
    badge_overlay = f'<span class="media-badge">{esc(_stage_label(section))}</span>'
    if render_failed:
        badge_overlay = '<span class="media-badge bad">Failed</span>'
    elif section == "uploaded":
        badge_overlay = '<span class="media-badge ok">Live</span>'
    bulk_pick = ""
    if not entry.get("files_deleted"):
        bulk_pick = (f'<label class="card-select-wrap" title="Select for bulk">'
                     f'<input type="checkbox" class="bulk" value="{esc(name, quote=True)}">'
                     '</label>')
    if resolve_video_path(root, entry) is not None \
            and not entry.get("files_deleted"):
        media_inner = (f'<video controls preload="metadata" '
                       f'src="/video/{quote(name, safe="")}"></video>')
    elif entry.get("files_deleted"):
        media_inner = ('<div class="placeholder" data-open-drawer="details">'
                       '<strong>Archived</strong>'
                       '<span class="muted">local files deleted</span></div>')
    elif entry.get("spec_path"):
        media_inner = _spec_blueprint(spec_obj, mutation, esc)
    else:
        media_inner = ('<div class="placeholder" data-open-drawer="details">'
                       '<span class="muted">not rendered</span></div>')
    video = f'<div class="media-wrap">{bulk_pick}{media_inner}{badge_overlay}</div>'

    meta = [f'<span class="chip stage">{esc(_stage_label(section))}</span>',
            f'<span class="chip">{esc(_humanize(decision))}</span>']
    if render_failed:
        meta.append('<span class="chip bad">render failed</span>')
    if entry.get("files_deleted"):
        meta.append('<span class="chip">files deleted</span>')
    if r.get("superseded"):
        meta.append('<span class="chip warn">superseded</span>')
    if r.get("revision_of"):
        meta.append(f'<span class="chip">revision of '
                    f'{esc(str(r["revision_of"]))}</span>')

    title = entry.get("title") or ""
    display_title = title or name
    caption = entry.get("caption") or entry.get("caption_story") or ""
    hashtags = entry.get("hashtags") or ""
    if not hashtags and "\n\n#" in caption:
        hashtags = caption.rsplit("\n\n", 1)[1].strip()
    settings = settings or DEFAULT_SETTINGS
    ig_disabled = "" if ig_ready else " disabled"
    ig_note = "" if ig_ready else \
        '<p class="muted">Instagram blocked: Meta OAuth not set up yet</p>'
    tombstone = section == "uploaded" and entry.get("files_deleted")
    primary = _primary_buttons(section, render_failed, ig_disabled)
    secondary = []
    if entry.get("rendered_mp4") and not entry.get("files_deleted"):
        if section != "awaiting_review":
            secondary += [
                '<button class="sm approve" data-act="approved">Approve</button>',
                '<button class="sm reject" data-act="rejected">Reject</button>']
        secondary += [
            '<button class="sm revise" data-act="revise_requested">'
            'Request revision</button>',
            '<button class="sm" data-job="render">Re-render</button>',
            '<button class="sm" data-job="upload_youtube">Upload YouTube</button>',
            f'<button class="sm" data-job="upload_instagram"{ig_disabled}>'
            'Upload Instagram</button>',
            f'<button class="sm" data-job="upload_both"{ig_disabled}>'
            'Upload both</button>',
        ]
    if section in ("uploaded", "rejected") \
            and not entry.get("files_deleted") \
            and not entry.get("cleaned"):
        secondary.append(
            '<button class="sm" data-job="cleanup">Cleanup files</button>')
    secondary.append('<button class="sm delete" data-delete="1">Delete</button>')
    change = (f'<p class="change">{esc(mutation)}</p>'
              if mutation and mutation != "-" else "")
    render_error = ""
    if render_failed:
        render_error = (
            '<p class="error">Render failed: '
            f'{esc(str(render_state.get("error") or "unknown reason"))}'
            '</p>')
    card_jobs = [j for j in (jobs or []) if j.get("name") == name]
    job_html = ""
    if card_jobs:
        latest = card_jobs[0]
        cancel = (f'<button class="sm reject" data-cancel-job="{esc(latest["id"], quote=True)}">'
                  'Cancel queued job</button>'
                  if latest["status"] == "queued" else "")
        job_html = (
            f'<details class="panel joblog"><summary>Job: '
            f'{esc(latest["action"])} — {esc(latest["status"])}</summary>'
            f'<pre>{esc((latest.get("log") or "")[-2000:])}</pre>'
            f'{cancel}</details>')

    if tombstone:
        tomb_fields = ""
        if title:
            tomb_fields += (f'<p class="field">Title<br>'
                            f'<span class="readonly">{esc(title)}</span></p>')
        if caption:
            tomb_fields += (
                '<p class="field">Story caption (by design, unrelated '
                f'to video)<br><span class="readonly">{esc(caption)}'
                "</span></p>")
        drawer_tabs = ""
        drawer_body = f"""
      {render_error}
      {change}
      <div class="actions">{_upload_status(entry)}</div>
      {_date_lines(entry, r)}
      {job_html}
      {_detail_extra(entry, root, section, spec_obj)}
      {tomb_fields}
      <label class="field">Review comment
        <textarea class="comment" rows="2"
          placeholder="Required for revision, optional for reject"
          >{esc(r.get('comment') or '')}</textarea></label>
      <details class="panel"><summary>More actions</summary>
        <label class="pick"><input type="checkbox" class="delete-spec">
          delete spec JSON too</label>
        <div class="actions" style="margin-top:0.45rem;">{''.join(secondary)}</div>
      </details>
      <p class="muted paths">{esc(entry.get('spec_path') or 'no spec')} ·
         {esc(entry.get('rendered_mp4') or 'not rendered')}</p>"""
    else:
        params_html, raw_html, create_html = _param_tab_content(entry, root)
        drawer_tabs = """
    <div class="card-tabs" role="tablist">
      <button class="card-tab active" data-tab="details" type="button">Details</button>
      <button class="card-tab" data-tab="params" type="button">Physics &amp; Style</button>
      <button class="card-tab" data-tab="json" type="button">JSON</button>
      <button class="card-tab" data-tab="actions" type="button">Actions</button>
    </div>"""
        drawer_body = f"""
      <div class="tab-pane active" data-pane="details">
        {render_error}
        {change}
        <div class="actions">{_upload_status(entry)}</div>
        {_date_lines(entry, r)}
        {ig_note if section == "approved_upload" else ""}
        {job_html}
      {_detail_extra(entry, root, section, spec_obj)}
        <label class="field">
          <div class="field-head"><span>Title</span><span class="counter title-counter">0/100</span></div>
          <input class="title" value="{esc(title, quote=True)}"
            placeholder="YouTube title">
        </label>
        <label class="field">
          <div class="field-head"><span>Story caption (by design, unrelated to video)</span><span class="counter caption-counter">0 words</span></div>
          <textarea class="caption" rows="4">{esc(caption)}</textarea>
        </label>
        <label class="field">Hashtags
          <input class="hashtags" value="{esc(hashtags, quote=True)}"
            placeholder="#Shorts #satisfying"></label>
        <div class="actions">
          <button class="sm primary" data-save="1">Save title/caption</button>
          <button class="sm" data-next-story="1">Next story</button>
          <button class="sm" data-hashtags-save="1">Save hashtags</button>
        </div>
        <details class="panel"><summary>Upload options</summary>
          <label class="field">YouTube privacy
            <select class="privacy">{''.join(f'<option value="{v}"{chr(32)+"selected" if settings.get("default_privacy") == v else ""}>{v}</option>' for v in ("public", "unlisted", "private"))}</select></label>
          <div class="actions" style="margin-top:0.4rem;">
            <label class="pick"><input type="checkbox" class="made-for-kids"{chr(32) + "checked" if settings.get("default_made_for_kids") else ""}>
              made for kids</label>
            <label class="pick"><input type="checkbox" class="notify-subscribers"{chr(32) + "checked" if settings.get("default_notify_subscribers") else ""}>
              notify subscribers</label>
          </div>
        </details>
        <label class="field">Review comment
          <textarea class="comment" rows="2"
            placeholder="Required for revision, optional for reject"
            >{esc(r.get('comment') or '')}</textarea></label>
      </div>
      <div class="tab-pane" data-pane="params">
        {params_html}
      </div>
      <div class="tab-pane" data-pane="json">
        {raw_html}
      </div>
      <div class="tab-pane" data-pane="actions">
        {create_html}
        <div style="border-top:1px solid var(--border); padding-top:0.65rem; margin-top:0.35rem;">
          <label class="pick"><input type="checkbox" class="delete-spec">
            delete spec JSON too</label>
          <div class="actions" style="margin-top:0.5rem;">{''.join(secondary)}</div>
        </div>
        <p class="muted paths" style="margin-top:0.6rem;">{esc(entry.get('spec_path') or 'no spec')} ·
           {esc(entry.get('rendered_mp4') or 'not rendered')}</p>
      </div>"""

    # Clean, quiet YouTube-style card face
    face_sub = esc(mutation) if mutation and mutation != "-" else esc(_humanize(decision))
    theater_btn = (
        '<button class="sm ghost" data-theater="1" title="Full-size preview">Watch</button>'
        if resolve_video_path(root, entry) is not None and not entry.get("files_deleted")
        else ""
    )
    return f"""
<article class="card" tabindex="0" data-decision="{esc(decision, quote=True)}"
         data-section="{section}" data-name="{esc(name, quote=True)}"
         data-search="{esc((name + ' ' + mutation + ' ' + title).lower(), quote=True)}">
  <div class="card-face">
    {video}
    <div class="card-info">
      <div class="card-title-row">
        <h3 data-open-drawer="details" title="{esc(name, quote=True)}">{esc(display_title)}</h3>
        <button class="icon-btn" data-open-drawer="details" title="Open editor" type="button" style="width:28px;height:28px;flex-shrink:0;">⋯</button>
      </div>
      <div class="card-sub">{face_sub}</div>
      <div class="card-meta-line">{_upload_status(entry)}</div>
      <div class="card-face-actions">
        {primary}
        {theater_btn}
        <button class="sm" data-open-drawer="details" type="button">Edit</button>
      </div>
    </div>
  </div>

  <aside class="card-drawer" role="dialog" aria-label="Edit {esc(name, quote=True)}">
    <div class="drawer-header">
      <div style="min-width:0;">
        <h3>{esc(name)}</h3>
        <div class="actions" style="margin-top:0.25rem;">{' '.join(meta)}</div>
      </div>
      <div class="actions">
        <button class="sm ghost" data-copy-id="1" title="Copy video ID" type="button">Copy ID</button>
        <button class="icon-btn" data-close-drawer="1" title="Close (Esc)" type="button">✕</button>
      </div>
    </div>
    {drawer_tabs}
    <div class="drawer-body">
      {drawer_body}
      <p class="status" role="status"></p>
    </div>
  </aside>
</article>"""


def _jobs_line(jobs):
    if not jobs:
        return "Jobs: idle"
    active = [j for j in jobs if j["status"] in ("queued", "running")]
    if active:
        return "Jobs: " + " · ".join(
            f'{j["action"]} {j["name"]}: {j["status"]}' for j in active)
    last = jobs[0]
    line = (f'Jobs: idle · last {last["action"]} {last["name"]}: '
            f'{last["status"]}')
    if last["status"] == "failed":
        tail = [ln.strip() for ln in (last.get("log") or "").splitlines()
                if ln.strip() and not ln.startswith("$")]
        if tail:
            line += "\n" + tail[-1][:300]
    return line


STAGES = (("awaiting_render", "JSON"), ("awaiting_review", "Review"),
          ("approved_upload", "Upload"), ("uploaded", "Done"),
          ("rejected", "Rejected"))


def render_page(root, jobs=None):
    entries = load_entries(root)
    ig_ready = instagram_ready(root)
    yt_ready = youtube_ready(root)
    bank = caption_bank_data(root)
    ready_stories_count = len(bank["ready"])
    runs_size = _fmt_bytes(_dir_size_bytes(root / "runs"))
    settings = load_settings(root)
    stats = dashboard_stats(root, jobs)
    mutations = all_mutations(root, entries)
    seed_name = seed_entry_name(root, entries)
    seed_options = "".join(
        f'<option value="{html.escape(e["name"], quote=True)}"'
        f'{" selected" if e["name"] == seed_name else ""}>'
        f'{html.escape(e["name"])}</option>'
        for e in sorted_entries(entries) if e.get("spec_path"))
    mutation_checks = "".join(
        f'<label class="pick mutation-pick">'
        f'<input type="checkbox" class="create-mutation" '
        f'value="{html.escape(slug, quote=True)}"> '
        f'<span><strong>{html.escape(slug)}</strong> '
        f'<span class="muted">{html.escape(desc)}</span></span></label>'
        for slug, desc in mutations) or (
        '<p class="muted">No mutation catalog yet (no readable spec '
        'JSON). Plain count still works via runner plan.</p>')
    activity_items = "".join(
        f'<div class="activity-row"><span class="chip">'
        f'{html.escape(e["kind"])}</span><strong>'
        f'{html.escape(e["name"])}</strong><span class="muted">'
        f'{html.escape(e["detail"][:140])}</span>'
        f'<span class="muted activity-when">'
        f'{html.escape(e["when"][:19])}</span></div>'
        for e in activity_log(root, jobs)) or (
        '<div class="muted">No activity yet.</div>')
    by_section = {key: [] for key, _ in SECTIONS}
    failed_count = 0
    for entry in sorted_entries(entries):
        by_section[section_of(entry)].append(entry)
        rs = entry.get("render") or {}
        if rs.get("status") == "failed" and not entry.get("rendered_mp4"):
            failed_count += 1
    total_count = sum(len(v) for v in by_section.values())
    counts = " · ".join(f"{label}: {len(by_section[key])}"
                         for key, label in SECTIONS)
    rejected_count = len(by_section["rejected"])
    delete_rejected = (
        '<button id="delete-rejected" class="delete sm">Delete all rejected</button>'
        if rejected_count else
        '<button id="delete-rejected" disabled class="sm" '
        'title="No rejected videos">Delete all rejected</button>')
    stage_buttons = ['<button class="stage-btn active" '
                     'data-filter-section="all">All '
                     f'<strong>{total_count}</strong></button>']
    for key, label in STAGES:
        stage_buttons.append(
            f'<button class="stage-btn" data-filter-section="{key}">'
            f'{label} <strong>{len(by_section[key])}</strong></button>')
    pipeline = ' <span class="arrow">→</span> '.join(stage_buttons)
    sections_html = []
    for key, label in SECTIONS:
        if not by_section[key]:
            sections_html.append(
                f'<section data-section="{key}" '
                f'class="empty"><h2>{label} (0) '
                '<span class="muted">none</span></h2></section>')
            continue
        cards = "\n".join(_card(e, root, ig_ready, jobs, settings)
                          for e in by_section[key])
        bulk = ""
        if key == "awaiting_render":
            bulk = ('<button class="sm primary" data-bulk-job="render">Render all</button> '
                    '<button class="sm" data-bulk-job-selected="render">'
                    'Render selected</button>')
        if key == "awaiting_review":
            bulk = ('<button class="sm approve" data-bulk-decide="approved">'
                    'Approve selected</button> '
                    '<button class="sm reject" data-bulk-decide="rejected">'
                    'Reject selected</button>')
        if key == "uploaded":
            bulk = ('<button class="sm" data-bulk-job-selected="cleanup">'
                    'Cleanup selected</button>')
        if key == "rejected":
            bulk = ('<button class="sm delete" id="delete-rejected-section">'
                    'Delete selected</button>')
        if key == "approved_upload":
            bulk = ('<button class="sm primary" data-bulk-job="upload_youtube">'
                    'Upload all to YouTube</button> '
                    '<button class="sm" data-bulk-job-selected="upload_youtube">'
                    'Upload selected to YouTube</button>')
        select_all = ""
        if key in ("awaiting_render", "awaiting_review",
                   "approved_upload", "uploaded", "rejected"):
            select_all = (f'<label class="pick"><input type="checkbox" '
                          f'class="select-all" '
                          f'data-select-all-section="{key}">'
                          'select all</label>')
        head_right = ""
        if select_all or bulk:
            head_right = f'<div class="actions">{select_all} {bulk}</div>'
        sections_html.append(
            f'<section data-section="{key}">'
            f'<div class="section-head"><h2>{label} ({len(by_section[key])})</h2>{head_right}</div>'
            f'<div class="grid">{cards}</div></section>')
    jobs_list = jobs or []
    active_jobs = sum(1 for j in jobs_list if j["status"] in ("queued", "running"))
    jobs_badge = active_jobs if active_jobs else len(jobs_list)
    page = f"""<!DOCTYPE html>
<html lang="en" data-theme="dark"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>TwoBallLoop Studio</title>
<link rel="icon" href="data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'><rect width='100' height='100' rx='22' fill='%23ff0033'/><circle cx='38' cy='50' r='16' fill='white'/><circle cx='62' cy='50' r='16' fill='rgba(255,255,255,0.68)'/></svg>">
<style>
__CSS__
</style></head><body>
<div class="drawer-backdrop" id="drawer-backdrop"></div>
<div class="app-shell">
  <aside class="sidebar">
    <div class="sidebar-brand">
      <div class="brand-mark">
        <svg viewBox="0 0 24 24" fill="none">
          <circle cx="9" cy="12" r="4.2" fill="white"/>
          <circle cx="15" cy="12" r="4.2" fill="rgba(255,255,255,0.68)"/>
        </svg>
      </div>
      <div>
        <div class="brand-title">TwoBallLoop</div>
        <div class="brand-sub">Studio</div>
      </div>
    </div>

    <div class="nav-group">
      <button class="nav-item active" data-view="pipeline" type="button">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 9.5L12 3l9 6.5V20a1 1 0 0 1-1 1h-5v-7H9v7H4a1 1 0 0 1-1-1z"/></svg>
        <span>Home</span>
        <span class="nav-badge">{total_count}</span>
      </button>
      <button class="nav-item" data-view="jobs" type="button">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/></svg>
        <span>Jobs</span>
        <span class="nav-badge" id="nav-jobs-count">{jobs_badge if jobs_badge else ''}</span>
      </button>
      <button class="nav-item" data-view="captions" type="button">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20"/><path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z"/></svg>
        <span>Caption Bank</span>
        <span class="nav-badge" id="nav-captions-count">{ready_stories_count}</span>
      </button>
      <button class="nav-item" data-view="create" type="button">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/></svg>
        <span>Create JSONs</span>
      </button>
      <button class="nav-item" data-view="activity" type="button">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="9"/><polyline points="12 7 12 12 15 14"/></svg>
        <span>Activity</span>
      </button>
      <button class="nav-item" data-view="settings" type="button">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><line x1="4" y1="6" x2="20" y2="6"/><circle cx="9" cy="6" r="2"/><line x1="4" y1="12" x2="20" y2="12"/><circle cx="15" cy="12" r="2"/><line x1="4" y1="18" x2="20" y2="18"/><circle cx="7" cy="18" r="2"/></svg>
        <span>Settings</span>
      </button>
      <button class="nav-item" data-view="system" type="button">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9c.26.6.77 1.02 1.41 1.12H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/></svg>
        <span>System</span>
      </button>
    </div>

    <div class="sidebar-spacer"></div>

    <div class="sidebar-status">
      <div class="status-row">
        <span>YouTube</span>
        <span class="status-pill"><span class="dot {'ok' if yt_ready else 'bad'}"></span>{'Ready' if yt_ready else 'No token'}</span>
      </div>
      <div class="status-row">
        <span>Instagram</span>
        <span class="status-pill"><span class="dot {'ok' if ig_ready else 'warn'}"></span>{'Ready' if ig_ready else 'Blocked'}</span>
      </div>
      <div class="status-row">
        <span>Worker</span>
        <span class="status-pill"><span class="dot ok" id="sidebar-job-dot"></span><span id="sidebar-job-label">Idle</span></span>
      </div>
      <div class="status-row">
        <span>Runs</span>
        <span class="status-pill">{html.escape(runs_size)}</span>
      </div>
    </div>
  </aside>

  <div class="workspace">
    <header>
      <div class="topbar">
        <div class="brand">
          <h1 id="view-heading">Home</h1>
        </div>
        <div class="search-wrap">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>
          <input type="search" id="search" placeholder="Search videos">
          <kbd class="search-kbd">/</kbd>
        </div>
        <div class="toolbar">
          <select id="sort" aria-label="Sort videos">
            <option value="newest">Newest</option>
            <option value="name">A–Z</option>
            <option value="stage">Stage</option>
          </select>
          <button id="layout-toggle" class="icon-btn" type="button" title="Toggle grid / list">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><line x1="8" y1="6" x2="21" y2="6"/><line x1="8" y1="12" x2="21" y2="12"/><line x1="8" y1="18" x2="21" y2="18"/><circle cx="4" cy="6" r="1"/><circle cx="4" cy="12" r="1"/><circle cx="4" cy="18" r="1"/></svg>
          </button>
          <button id="sync" class="sm" type="button">Sync</button>
          {delete_rejected}
          <button id="shortcuts-btn" class="sm ghost" type="button" title="Keyboard shortcuts (?)">?</button>
          <button id="theme-toggle" class="icon-btn" type="button" title="Toggle theme">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/></svg>
          </button>
          <span class="status" id="bulk-status" role="status"></span>
        </div>
      </div>
      <div class="chips-bar" id="stage-nav-wrap">
        <div class="stage-nav">{pipeline}</div>
        <div class="meta-right">
          <div id="jobs">{html.escape(_jobs_line(jobs_list))}</div>
        </div>
      </div>
    </header>

    <main>
      <div id="view-pipeline" class="view-panel active">
        <div class="sr-summary">
          <span>{html.escape(counts)} · Instagram: {"ready" if ig_ready else "blocked (Meta OAuth)"}</span>
          <span>Click any video or <strong>Edit</strong> to open the Studio drawer</span>
        </div>
<div class="kpi-grid" aria-label="Pipeline stats">
          <button class="kpi-card" data-kpi-filter="awaiting_render" type="button">
            <span class="kpi-label">JSONs</span>
            <span class="kpi-value accent">{stats["jsons_awaiting_render"]}</span>
            <span class="kpi-sub">awaiting render</span>
          </button>
          <button class="kpi-card" data-kpi-filter="jobs" type="button">
            <span class="kpi-label">Rendering</span>
            <span class="kpi-value">{stats["rendering"]}</span>
            <span class="kpi-sub">queued / running jobs</span>
          </button>
          <button class="kpi-card" data-kpi-filter="awaiting_review" type="button">
            <span class="kpi-label">Awaiting review</span>
            <span class="kpi-value warn">{stats["awaiting_review"]}</span>
            <span class="kpi-sub">keys <kbd>a</kbd> / <kbd>r</kbd></span>
          </button>
          <button class="kpi-card" data-kpi-filter="approved_upload" type="button">
            <span class="kpi-label">Approved</span>
            <span class="kpi-value">{stats["approved"]}</span>
            <span class="kpi-sub">ready to upload</span>
          </button>
          <button class="kpi-card" data-kpi-filter="uploaded" type="button">
            <span class="kpi-label">Uploaded</span>
            <span class="kpi-value ok">{stats["uploaded"]}</span>
            <span class="kpi-sub">live on YT / IG</span>
          </button>
          <button class="kpi-card" data-kpi-filter="awaiting_render" type="button">
            <span class="kpi-label">Failed</span>
            <span class="kpi-value {'bad' if stats["failed"] else ''}">{stats["failed"]}</span>
            <span class="kpi-sub">render failures</span>
          </button>
          <button class="kpi-card" data-kpi-filter="captions" type="button">
            <span class="kpi-label">Caption bank</span>
            <span class="kpi-value">{stats["caption_bank_remaining"]}</span>
            <span class="kpi-sub">stories remaining</span>
          </button>
          <button class="kpi-card" data-kpi-filter="settings" type="button">
            <span class="kpi-label">Instagram</span>
            <span class="kpi-value {'ok' if ig_ready else 'warn'}">{'Ready' if ig_ready else 'Blocked'}</span>
            <span class="kpi-sub">{'OAuth profile found' if ig_ready else 'Meta OAuth pending'}</span>
          </button>
        </div>

                {''.join(sections_html)}
      </div>

      <div id="view-jobs" class="view-panel">
        <div class="panel-card">
          <div class="panel-card-head">
            <h2>Background Jobs</h2>
            <button id="clear-jobs" class="sm ghost" type="button">Clear finished</button>
          </div>
          <div id="jobs-list"><p class="muted">Loading jobs…</p></div>
        </div>
      </div>

      <div id="view-captions" class="view-panel">
        <div class="panel-card">
          <div class="panel-card-head">
            <h2>Add Story</h2>
          </div>
          <textarea id="new-story-input" rows="3" placeholder="Paste a short, engaging, unrelated story…"></textarea>
          <div class="actions" style="margin-top:0.6rem;">
            <button id="add-story-btn" class="primary sm" type="button">Add to Ready</button>
            <span id="add-story-status" class="status"></span>
          </div>
        </div>
        <div class="panel-card">
          <div class="panel-card-head">
            <h2>Ready (<span id="caption-ready-count">{ready_stories_count}</span>)</h2>
          </div>
          <div id="caption-ready-list"><p class="muted">Open this tab to load stories.</p></div>
        </div>
        <div class="panel-card">
          <div class="panel-card-head">
            <h2>Used (<span id="caption-used-count">{len(bank["used"])}</span>)</h2>
          </div>
          <div id="caption-used-list"></div>
        </div>
      </div>

      <div id="view-system" class="view-panel">
        <div class="panel-card">
          <div class="panel-card-head">
            <h2>System Health &amp; Seed</h2>
          </div>
          <div class="info-grid" id="system-info-grid">
            <p class="muted">Loading system info…</p>
          </div>
        </div>
        <div class="panel-card">
          <div class="panel-card-head">
            <h2>Batches</h2>
          </div>
          <div class="table-wrap">
            <table class="data-table">
              <thead>
                <tr>
                  <th>Date</th>
                  <th>Count</th>
                  <th>Seed</th>
                  <th>Next Seed</th>
                  <th>Rendered</th>
                  <th>Uploads</th>
                </tr>
              </thead>
              <tbody id="batch-table-body">
                <tr><td colspan="6" class="muted">Loading batches…</td></tr>
              </tbody>
            </table>
          </div>
        </div>
      </div>

      <div id="view-create" class="view-panel">
        <div class="panel-card">
          <div class="panel-card-head"><h2>Create new JSONs</h2>
          <span class="muted">JSONs only. Nothing renders or uploads.</span></div>
          <div class="form-grid">
            <label class="field">Count (1-50)
              <input id="create-count" type="number" min="1" max="50" step="1" value="3"></label>
            <label class="field">Batch date
              <input id="create-date" type="date"></label>
            <label class="field">Seed video (for mutations)
              <select id="create-seed">{seed_options}</select></label>
          </div>
          <p class="muted">No mutations selected: queues
            <code>batch_videos/runner.py plan --date DATE --count N</code>
            (needs that many Ready caption stories; currently
            {ready_stories_count}). Mutations selected: creates one
            next-variant JSON per mutation from the seed, count is
            ignored.</p>
          <div class="mutation-grid">{mutation_checks}</div>
          <div class="actions">
            <button id="create-jsons-btn" class="primary" type="button">Create JSONs</button>
            <span id="create-status" class="status" role="status"></span>
          </div>
        </div>
      </div>

      <div id="view-activity" class="view-panel">
        <div class="panel-card">
          <div class="panel-card-head"><h2>Activity log</h2>
          <button id="activity-refresh" class="sm ghost" type="button">Refresh</button></div>
          <div id="activity-list">{activity_items}</div>
        </div>
      </div>

      <div id="view-settings" class="view-panel">
        <div class="panel-card">
          <div class="panel-card-head"><h2>Settings</h2>
          <span class="muted">Saved to dashboard_settings.json; form defaults only.</span></div>
          <div class="form-grid">
            <label class="field">Default YouTube privacy
              <select id="set-privacy">
                {''.join(f'<option value="{v}"{" selected" if settings["default_privacy"] == v else ""}>{v}</option>' for v in ("public", "unlisted", "private"))}
              </select></label>
            <label class="field">Default platform
              <select id="set-platform">
                {''.join(f'<option value="{v}"{" selected" if settings["default_platform"] == v else ""}>{v}</option>' for v in ("youtube", "instagram", "both"))}
              </select></label>
            <label class="field">Default layout
              <select id="set-layout">
                {''.join(f'<option value="{v}"{" selected" if settings["default_layout"] == v else ""}>{v}</option>' for v in ("grid", "list"))}
              </select></label>
            <label class="field">Default sort
              <select id="set-sort">
                {''.join(f'<option value="{v}"{" selected" if settings["default_sort"] == v else ""}>{v}</option>' for v in ("newest", "name", "stage"))}
              </select></label>
          </div>
          <div class="actions">
            <label class="pick"><input type="checkbox" id="set-kids"{' checked' if settings["default_made_for_kids"] else ''}> made for kids by default</label>
            <label class="pick"><input type="checkbox" id="set-notify"{' checked' if settings["default_notify_subscribers"] else ''}> notify subscribers by default</label>
          </div>
          <div class="actions">
            <button id="settings-save" class="primary sm" type="button">Save settings</button>
            <span id="settings-status" class="status" role="status"></span>
          </div>
        </div>
        <div class="panel-card">
          <div class="panel-card-head"><h2>Instagram status</h2></div>
          <p>{'Ready: instagram-publisher/profiles/twoballloop.env found.' if ig_ready else 'Blocked: Meta OAuth not set up yet. Finish Meta developer registration, create the app, run OAuth for @twoballloop so instagram-publisher/profiles/twoballloop.env exists, then restart this server. YouTube uploads work meanwhile.'}</p>
          <p class="muted">YouTube: {'ready (token found)' if yt_ready else 'no token found'}.</p>
        </div>
        <div class="panel-card">
          <div class="panel-card-head"><h2>Seed for next batch</h2></div>
          <p class="muted">Current seed entry: {html.escape(seed_name or 'none')}</p>
          <div class="actions">
            <select id="seed-select">{seed_options}</select>
            <button id="seed-change" class="sm" type="button">Mark as seed</button>
            <span id="seed-status" class="status" role="status"></span>
          </div>
        </div>
      </div>
    </main>
  </div>
</div>

<div class="bulk-bar" id="bulk-bar">
  <strong id="bulk-bar-count">0 selected</strong>
  <button class="sm primary" data-global-bulk-job="render" type="button">Render selected</button>
  <button class="sm approve" data-global-bulk-decide="approved" type="button">Approve selected</button>
  <button class="sm reject" data-global-bulk-decide="rejected" type="button">Reject selected</button>
  <button class="sm ghost" id="bulk-bar-clear" type="button">Clear</button>
</div>

<div class="modal-backdrop" id="theater-modal" role="dialog" aria-modal="true" aria-label="Video preview">
  <div class="modal-box">
    <div class="panel-card-head" style="margin-bottom:0;">
      <h3 id="theater-title">Preview</h3>
      <button class="sm ghost" id="theater-close" type="button">Close</button>
    </div>
    <video id="theater-video" controls autoplay loop></video>
    <div class="actions" style="justify-content:flex-end;">
      <button class="sm reject" id="theater-reject" type="button">Reject</button>
      <button class="sm approve" id="theater-approve" type="button">Approve</button>
    </div>
  </div>
</div>


<div class="modal-backdrop" id="shortcuts-modal" role="dialog" aria-modal="true" aria-label="Keyboard shortcuts">
  <div class="modal-box shortcuts-box">
    <div class="panel-card-head"><h3>Keyboard shortcuts</h3>
    <button class="sm ghost" id="shortcuts-close" type="button">Close</button></div>
    <table class="data-table"><tbody>
      <tr><td><kbd>/</kbd></td><td>Search</td></tr>
      <tr><td><kbd>?</kbd></td><td>This help</td></tr>
      <tr><td><kbd>a</kbd> / <kbd>r</kbd></td><td>Approve / reject focused card</td></tr>
      <tr><td><kbd>d</kbd></td><td>Open details drawer for focused card</td></tr>
      <tr><td><kbd>1</kbd>-<kbd>5</kbd></td><td>Filter pipeline stage</td></tr>
      <tr><td><kbd>g</kbd></td><td>Toggle grid / list</td></tr>
      <tr><td><kbd>Esc</kbd></td><td>Close drawer / modal</td></tr>
    </tbody></table>
  </div>
</div>

<div id="toast-root" aria-live="polite"></div>

<script>
__JS__
</script>
</body></html>
"""
    return (page.replace("__CSS__", DASHBOARD_CSS)
                .replace("__JS__", DASHBOARD_JS))



# ---------------------------------------------------------------- server

def make_handler(root, jobs: JobQueue):
    class Handler(BaseHTTPRequestHandler):
        server_version = "ReviewServer/2.0"

        def log_message(self, fmt, *args):
            sys.stderr.write("%s - %s\n" % (self.address_string(),
                                            fmt % args))

        def _send(self, code, body, content_type, extra_headers=None):
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            for k, v in (extra_headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _json(self, code, payload):
            self._send(code, json.dumps(payload).encode(),
                       "application/json")

        def do_GET(self):
            parsed = urlparse(self.path)
            if parsed.path in ("/", "/index.html"):
                self._send(200, render_page(root, jobs.status()).encode(),
                           "text/html; charset=utf-8")
            elif parsed.path.startswith("/video/"):
                self._serve_video(unquote(parsed.path[len("/video/"):]))
            elif parsed.path == "/api/jobs":
                self._json(200, {"jobs": jobs.status()})
            elif parsed.path == "/api/caption-bank":
                self._json(200, caption_bank_data(root))
            elif parsed.path == "/api/system":
                self._json(200, system_info(root))
            elif parsed.path == "/api/settings":
                self._json(200, {"settings": load_settings(root),
                                 "instagram_ready": instagram_ready(root),
                                 "youtube_ready": youtube_ready(root)})
            elif parsed.path == "/api/activity":
                self._json(200, {"activity": activity_log(
                    root, jobs.status())})
            elif parsed.path == "/api/stats":
                self._json(200, dashboard_stats(root, jobs.status()))
            elif parsed.path == "/api/entries":
                entries = load_entries(root)
                self._json(200, {"entries": [
                    {"name": e["name"], "section": section_of(e),
                     "decision": reg.ensure_review(e)["decision"]}
                    for e in sorted_entries(entries)]})
            else:
                self._json(404, {"error": "not found"})

        def _serve_video(self, name):
            entry = load_entries(root).get(name)
            if entry is None:
                self._json(404, {"error": f"unknown video: {name}"})
                return
            path = resolve_video_path(root, entry)
            if path is None:
                self._json(403, {"error": "video path not servable"})
                return
            if not path.is_file():
                self._json(404, {"error": "video file missing"})
                return
            size = path.stat().st_size
            ctype = mimetypes.guess_type(path.name)[0] or "video/mp4"
            start, end = 0, size - 1
            range_header = self.headers.get("Range")
            if range_header:
                parsed_range = _parse_range(range_header, size)
                if parsed_range is None:
                    self._send(416, b"", ctype,
                               {"Content-Range": f"bytes */{size}"})
                    return
                start, end = parsed_range
            length = end - start + 1
            self.send_response(206 if range_header else 200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(length))
            self.send_header("Accept-Ranges", "bytes")
            if range_header:
                self.send_header("Content-Range",
                                 f"bytes {start}-{end}/{size}")
            self.end_headers()
            if self.command == "HEAD":
                return
            with path.open("rb") as fh:
                fh.seek(start)
                remaining = length
                while remaining > 0:
                    chunk = fh.read(min(1024 * 256, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)

        def do_POST(self):
            parsed = urlparse(self.path)
            if parsed.path not in ("/api/decide", "/api/delete",
                                   "/api/job", "/api/edit", "/api/sync",
                                   "/api/params", "/api/raw-json",
                                   "/api/duplicate", "/api/next-variant",
                                   "/api/next-story", "/api/hashtags",
                                   "/api/mark-seed", "/api/job/cancel",
                                   "/api/jobs/clear",
                                   "/api/caption-bank/add",
                                   "/api/settings",
                                   "/api/create-jsons"):
                self._json(404, {"error": "not found"})
                return
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = 0
            raw = self.rfile.read(length) if length > 0 else b""
            try:
                if "application/json" in self.headers.get(
                        "Content-Type", ""):
                    data = json.loads(raw.decode() or "{}")
                else:
                    form = parse_qs(raw.decode())
                    data = {k: v[0] for k, v in form.items()}
                    if "names" in form:
                        data["names"] = form["names"]
            except (ValueError, UnicodeDecodeError):
                self._json(400, {"error": "bad request body"})
                return
            names = data.get("names") or (
                [data["name"]] if data.get("name") else [])
            if not isinstance(names, list) or not all(
                    isinstance(n, str) for n in names):
                self._json(400, {"error": "names must be a list of strings"})
                return
            try:
                if parsed.path == "/api/sync":
                    with _LOCK:
                        self._json(200, {"ok": True,
                                         "counts": reg.cmd_sync(root)})
                elif parsed.path == "/api/decide":
                    comment = data.get("comment")
                    if comment is not None and not isinstance(comment, str):
                        raise ValueError("comment must be a string")
                    done = record_decision(root, names,
                                           data.get("decision"), comment)
                    self._json(200, {"ok": True,
                                     "decision": data.get("decision"),
                                     "updated": done})
                elif parsed.path == "/api/delete":
                    entries = load_entries(root)
                    unknown = [n for n in names if n not in entries]
                    if unknown:
                        self._json(404, {"error":
                                         f"unknown video: {unknown[0]}"})
                        return
                    results = record_delete(
                        root, names, bool(data.get("delete_spec")))
                    self._json(200, {"ok": True, "results": results})
                elif parsed.path == "/api/edit":
                    result = record_edit(root, data.get("name"),
                                         data.get("title"),
                                         data.get("caption"))
                    self._json(200, {"ok": True, **result})
                elif parsed.path == "/api/job":
                    created = jobs.submit(data.get("action"), names,
                                          data.get("options") or {})
                    self._json(202, {"ok": True, "jobs": created})
                elif parsed.path == "/api/job/cancel":
                    self._json(200, {"ok": True,
                                     "job": jobs.cancel(data.get("id"))})
                elif parsed.path == "/api/jobs/clear":
                    self._json(200, {"ok": True,
                                     "removed": jobs.clear_finished()})
                elif parsed.path == "/api/caption-bank/add":
                    result = add_caption_story(root, data.get("story") or "")
                    self._json(200, {"ok": True, **result})
                elif parsed.path == "/api/params":
                    result = record_param_edit(
                        root, data.get("name"), data.get("params") or {})
                    self._json(200, {"ok": True, **result})
                elif parsed.path == "/api/raw-json":
                    result = record_raw_json(
                        root, data.get("name"), data.get("text") or "")
                    self._json(200, {"ok": True, **result})
                elif parsed.path == "/api/duplicate":
                    result = record_duplicate(
                        root, data.get("name"), data.get("new_name"))
                    self._json(200, {"ok": True, **result})
                elif parsed.path == "/api/next-variant":
                    result = record_next_variant(
                        root, data.get("name"), data.get("mutation"))
                    self._json(200, {"ok": True, **result})
                elif parsed.path == "/api/next-story":
                    result = record_next_story(root, data.get("name"))
                    self._json(200, {"ok": True, **result})
                elif parsed.path == "/api/hashtags":
                    result = record_hashtags(
                        root, data.get("name"), data.get("hashtags"))
                    self._json(200, {"ok": True, **result})
                elif parsed.path == "/api/settings":
                    self._json(200, {"ok": True,
                                     "settings": save_settings(root, data)})
                elif parsed.path == "/api/create-jsons":
                    result = record_create_jsons(root, jobs, data)
                    self._json(202 if result["mode"] == "plan" else 200,
                               {"ok": True, **result})
                elif parsed.path == "/api/mark-seed":
                    result = record_mark_seed(root, data.get("name"))
                    self._json(200, {"ok": True, **result})
            except ValueError as exc:
                self._json(400, {"error": str(exc)})

    return Handler


def _parse_range(header, size):
    try:
        unit, _, spec = header.partition("=")
        if unit.strip() != "bytes" or "," in spec:
            return None
        start_s, _, end_s = spec.partition("-")
        if start_s.strip() == "":
            count = int(end_s)
            if count <= 0:
                return None
            return max(0, size - count), size - 1
        start = int(start_s)
        end = int(end_s) if end_s.strip() else size - 1
    except ValueError:
        return None
    if start > end or start >= size:
        return None
    return start, min(end, size - 1)


def make_server(root=ROOT, port=DEFAULT_PORT, command_runner=None):
    jobs = JobQueue(root, command_runner=command_runner)
    server = ThreadingHTTPServer((HOST, port), make_handler(root, jobs))
    server.jobs = jobs
    return server


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args(argv)
    server = make_server(args.root, args.port)
    print(f"Video control panel: http://{HOST}:{args.port}")
    print("Render / review / upload / delete from the page. Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
