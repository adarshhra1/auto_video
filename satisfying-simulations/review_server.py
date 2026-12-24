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
Render/upload run as background jobs (renders parallel, max 5 by
default, configurable 1-8 in Settings; uploads strictly one by one;
fetch/other max 2; argv lists only, no shell) invoking the existing
runner/uploader CLIs; job status and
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
import inspect
import math
import mimetypes
import os
import shutil
import signal
import queue
import re
import subprocess
import sys
import threading
import time
import uuid
import urllib.error
import urllib.request
from datetime import date as _date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import file_locking  # noqa: E402
import meme_images as meme_int  # noqa: E402
import music_integration as music_int  # noqa: E402
import registry as reg  # noqa: E402
import review  # noqa: E402

# Injectable music fetcher for tests: fetcher(root, n, genres) -> dict.
# None = real music_pool fetch (network). Tests must set a fake.
MUSIC_FETCHER = None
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
    entries = {name: entry for name, entry in review._load(root).items()
               if not reg.is_temp_artifact(name)}
    # Manifest receipts win live: an upload recorded in a batch
    # manifest must show as Uploaded even if registry sync has not
    # run yet (2026-12-23: uploaded videos stuck in Approved).
    try:
        for manifest_path in sorted(
                (root / "batch_videos" / "batches").glob("*/manifest.json")):
            try:
                manifest = json.loads(manifest_path.read_text())
            except ValueError:
                continue
            for variant in manifest.get("variants", []):
                entry = entries.get(variant.get("video_id"))
                if entry is None:
                    continue
                for platform, id_key in (("youtube", "video_id"),
                                         ("instagram", "media_id")):
                    receipt = variant.get(platform) or {}
                    if reg.has_receipt(receipt):
                        entry[platform] = {
                            "status": "uploaded",
                            id_key: receipt.get(id_key) or receipt.get("id"),
                            "url": receipt.get("url")}
                    elif receipt.get("status") == "failed":
                        entry[platform] = {
                            "status": "failed", id_key: None, "url": None,
                            "error": receipt.get("stderr_tail") or receipt.get("error") or ""}
    except Exception:
        pass
    return entries


def render_is_stale(entry) -> bool:
    """Spec changed after rendering -> old MP4 no longer matches JSON."""
    return reg.render_is_stale(entry)


def instagram_ready(root: Path) -> bool:
    return (root.parent / "instagram-publisher" / "profiles"
            / "twoballloop.env").is_file()


def upload_receipt_ok(root, name, platform):
    """(ok, detail): manifest/registry receipt for an upload job.

    An upload job is only done when a receipt ID/URL is recorded;
    a gate skip or silent no-op must surface as a failed job
    (2026-12-23: Upload click reported done, nothing uploaded).
    """
    id_key = "video_id" if platform == "youtube" else "media_id"
    for manifest_path in sorted(
            (root / "batch_videos" / "batches").glob("*/manifest.json")):
        try:
            manifest = json.loads(manifest_path.read_text())
        except ValueError:
            continue
        for variant in manifest.get("variants", []):
            if variant.get("video_id") != name:
                continue
            up = variant.get(platform) or {}
            if up.get("status") == "done" and (up.get(id_key)
                                               or up.get("url")):
                return True, up.get("url") or up.get(id_key)
            gate = (variant.get("upload_gate") or {}).get("status")
            err = up.get("stderr_tail") or up.get("error") or up.get("note") or ""
            if "uploadLimitExceeded" in err:
                err = "YouTube daily upload limit reached (uploadLimitExceeded); retry in 24 hours"
            return False, (f"{platform} status={up.get('status')!r} "
                           f"gate={gate!r} {err}").strip()
    try:
        entry = load_entries(root).get(name) or {}
    except Exception:
        entry = {}
    up = entry.get(platform) or {}
    if up.get("status") in ("done", "uploaded") and (up.get(id_key)
                                                     or up.get("url")):
        return True, up.get("url") or up.get(id_key)
    return False, f"{platform} status={up.get('status')!r}, no receipt"


def record_upload_receipt(root, name, platform, log):
    """Record a non-batch uploader receipt from its JSON stdout."""
    id_key = "video_id" if platform == "youtube" else "media_id"
    found = {}
    for match in re.finditer(r"\{[^{}]*\}", log or ""):
        try:
            payload = json.loads(match.group(0))
        except ValueError:
            continue
        if isinstance(payload, dict) and (payload.get(id_key)
                                          or payload.get("url")):
            found = payload
    if not found:
        url = re.search(
            r"https?://(?:www\.)?(?:youtube\.com/(?:watch\?v=|shorts/)"
            r"|youtu\.be/)([\w-]{6,})", log or "")
        if platform == "youtube" and url:
            found = {"video_id": url.group(1),
                     "url": f"https://youtube.com/shorts/{url.group(1)}"}
    if not found:
        return False
    with _LOCK:
        entries = load_entries(root)
        if name not in entries:
            return False
        up = entries[name].setdefault(platform, {})
        up["status"] = "uploaded"
        if found.get(id_key):
            up[id_key] = str(found[id_key])
        if found.get("url"):
            up["url"] = found["url"]
        elif platform == "youtube" and up.get("video_id"):
            up["url"] = f"https://youtube.com/shorts/{up['video_id']}"
        review._save(entries, root)
    return True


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
        if decision == "rejected":
            for name in names:
                music_int.release(root, name)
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
        for name in names:
            # His delete releases the track (no-op if already used).
            music_int.release(root, name)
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
            # Music credit is a licence condition: keep the exact
            # credit_text in the caption whenever music is enabled.
            _, _spec = load_spec(root, entry)
            _block = (_spec or {}).get("music") or {}
            if _block.get("enabled"):
                caption = music_int.caption_with_credit(caption, _block)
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
    ("mover_speed_multiplier", "Mover speed x", "float"),
    ("bounce_multiplier", "Split bounce x", "float"),
    ("gravity_y", "Gravity y px/s2", "float"),
    ("artefact_count", "Splitter artefacts (1-2)", "int"),
    ("ball_speed_px_s", "Ball speed px/s (zero-g split mean)", "float"),
    ("motion_profile", "Mover motion profile", "profile"),
    ("mover_frequency_hz", "Mover cycles per second", "float"),
    ("mover_stroke_px", "Mover stroke / travel px", "float"),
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
    ("gear_ring_teeth", "Ring gear teeth", "int"),
    ("gear_ball_teeth", "Spiked ball teeth", "int"),
    ("gear_module_px", "Gear tooth size (module px)", "float"),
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
    # Stamp beat-drop pre/post speeds (2026-12-24) so dashboard
    # saves/creates carry a consistent >=4x, 70%/100% record;
    # direct validate_spec still fails a <4x spec record.
    music_int.stamp_spec_beat_drop(spec)
    return list(validate_spec(spec))


def _blade(spec):
    return next(s for s in spec["simulation"]["sensors"]
                if s.get("id") == "blade")


def _ball_speed_mean(sim):
    for rule in sim.get("rules", []) or []:
        if isinstance(rule, dict) and rule.get("id") == "split_rule":
            rng = (rule.get("impulse") or {}).get("speed_px_per_s")
            if isinstance(rng, list) and len(rng) == 2:
                return (float(rng[0]) + float(rng[1])) / 2.0
    return None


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
        "mover_speed_multiplier": ov.get("blade_angular_speed_multiplier"),
        # Legacy alias (pre-mover-generalisation name).
        "sword_speed_multiplier": ov.get("blade_angular_speed_multiplier"),
        "bounce_multiplier": ov.get("split_bounce_multiplier"),
        "gravity_y": (sim.get("gravity") or {}).get("y"),
        "artefact_count": (sim.get("mover") or {}).get("artefact_count", 1),
        "ball_speed_px_s": _ball_speed_mean(sim),
        "motion_profile": profile,
        "mover_frequency_hz": (sim.get("mover") or {}).get("frequency_hz"),
        "mover_stroke_px": (sim.get("mover") or {}).get("stroke_px"),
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
        "gear_ring_teeth": ((sim.get("mover") or {}).get("gear") or {}).get("ring_teeth"),
        "gear_ball_teeth": ((sim.get("mover") or {}).get("gear") or {}).get("ball_teeth"),
        "gear_module_px": ((sim.get("mover") or {}).get("gear") or {}).get("module_px"),
    }


def _apply_params(root, spec, params):
    """Apply known parameter fields; ValueError on bad values."""
    sim = spec["simulation"]
    speed = params.get("mover_speed_multiplier",
                       params.get("sword_speed_multiplier"))
    bounce = params.get("bounce_multiplier")
    if speed is not None or bounce is not None:
        ov = spec.get("user_overrides") or {}
        speed = float(speed if speed is not None
                      else ov.get("blade_angular_speed_multiplier", 1.01))
        bounce = float(bounce if bounce is not None
                       else ov.get("split_bounce_multiplier", 1.01))
        # Sanity only (Adarsh controls physics, 2026-12-23): any
        # positive finite multiplier, slower or faster than base.
        if not (math.isfinite(speed) and speed > 0):
            raise ValueError("mover speed multiplier must be a positive finite number")
        if not (math.isfinite(bounce) and bounce > 0):
            raise ValueError("bounce multiplier must be a positive finite number")
        sys.path.insert(0, str(root))
        from batch_videos.variants import _sync_speed_bounce
        _sync_speed_bounce(spec, speed, bounce,
                           (spec.get("user_overrides") or {}).get(
                               "base_video_id", spec.get("video_id")),
                           "edited in control panel")
    if params.get("gravity_y") is not None:
        gy = float(params["gravity_y"])
        if not math.isfinite(gy):
            raise ValueError("gravity_y must be a finite number")
        sim["gravity"]["y"] = gy
    if params.get("artefact_count") is not None:
        count = int(params["artefact_count"])
        if count not in (1, 2):
            raise ValueError("artefact_count must be 1 or 2")
        mover = sim.setdefault("mover", {"kind": "radial_sweep"})
        mover["artefact_count"] = count
    if params.get("ball_speed_px_s") is not None:
        mean = float(params["ball_speed_px_s"])
        if not (math.isfinite(mean) and mean > 0):
            raise ValueError("ball_speed_px_s must be a positive finite number")
        current = _ball_speed_mean(sim)
        if current:
            factor = mean / current
            for rule in sim.get("rules", []):
                if rule.get("id") == "split_rule":
                    imp = rule.get("impulse") or {}
                    if "speed_px_per_s" in imp:
                        imp["speed_px_per_s"] = [
                            round(float(v) * factor, 3) for v in imp["speed_px_per_s"]]
            rv = sim.get("initial_velocity_random")
            if isinstance(rv, dict) and "speed_px_per_s" in rv:
                rv["speed_px_per_s"] = [
                    round(float(v) * factor, 3) for v in rv["speed_px_per_s"]]
    if params.get("motion_profile") is not None:
        kind = str(params["motion_profile"])
        if kind not in MOTION_PROFILES:
            raise ValueError(f"bad motion profile {kind!r}")
        if MOTION_PROFILES[kind] is None:
            _blade(spec).pop("speed_profile", None)
        else:
            _blade(spec)["speed_profile"] = copy.deepcopy(
                MOTION_PROFILES[kind])
    mover = sim.get("mover")
    if mover is not None:
        for key, field in (("mover_frequency_hz", "frequency_hz"),
                           ("mover_stroke_px", "stroke_px")):
            if params.get(key) is None:
                continue
            value = float(params[key])
            if not math.isfinite(value) or (field == "frequency_hz" and value <= 0) or (field == "stroke_px" and value < 0):
                raise ValueError(f"{key} must be finite and non-negative (frequency must be positive)")
            mover[field] = value
    ball = next((e for e in sim["entities"] if e.get("id") == "ball"), None)
    chamber = next((c for c in sim["colliders"]
                    if c.get("id") == "chamber"), None)
    for key, target, field in (
            ("ball_restitution", ball, "restitution"),
            ("ball_friction", ball, "friction"),
            ("chamber_restitution", chamber, "restitution")):
        if params.get(key) is not None and target is not None:
            value = float(params[key])
            if not (math.isfinite(value) and 0 <= value <= 1.5):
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
                if key == "blade_glow":
                    glow = float(params[key])
                    if not (math.isfinite(glow) and glow >= 0):
                        raise ValueError("blade_glow must be a finite number >= 0")
                    detail[key] = glow
                else:
                    count = int(params[key])
                    if count < 0:
                        raise ValueError(f"{key} must be >= 0")
                    detail[key] = count
    gear_keys = ("gear_ring_teeth", "gear_ball_teeth", "gear_module_px")
    if any(params.get(k) is not None for k in gear_keys):
        mover = sim.get("mover") or {}
        gear = mover.get("gear")
        if not isinstance(gear, dict):
            raise ValueError("gear parameters only apply to gear-ball videos")
        if params.get("gear_ring_teeth") is not None:
            gear["ring_teeth"] = int(params["gear_ring_teeth"])
        if params.get("gear_ball_teeth") is not None:
            gear["ball_teeth"] = int(params["gear_ball_teeth"])
        if params.get("gear_module_px") is not None:
            gear["module_px"] = float(params["gear_module_px"])
        # Keep chamber/sensor geometry consistent with the mesh:
        # chamber inner radius = ring root, spikes count = ring teeth.
        module = float(gear["module_px"])
        ring_root = module * int(gear["ring_teeth"]) / 2.0 + 1.25 * module
        orbit = module * (int(gear["ring_teeth"]) - int(gear["ball_teeth"])) / 2.0
        ball_tip = module * int(gear["ball_teeth"]) / 2.0 + module
        if chamber is not None:
            chamber["inner_radius_px"] = ring_root
            if isinstance(chamber.get("spikes"), dict):
                chamber["spikes"]["count"] = int(gear["ring_teeth"])
                chamber["spikes"]["length_px"] = 2.25 * module
        blade = _blade(spec)
        blade["inner_radius_px"] = max(0.0, orbit - ball_tip)
        blade["outer_radius_px"] = orbit + ball_tip
    if params.get("duration_seconds") is not None:
        duration = float(params["duration_seconds"])
        if not (math.isfinite(duration) and duration > 0):
            raise ValueError("duration_seconds must be a positive finite number")
        spec["duration_seconds"] = duration
        # Keep the export range consistent with his chosen duration
        # instead of letting the validator reject his edit.
        rng = spec.get("export", {}).get("duration_seconds_range")
        if isinstance(rng, list) and len(rng) == 2:
            spec["export"]["duration_seconds_range"] = [
                min(float(rng[0]), duration), max(float(rng[1]), duration)]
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
                old_render = variant.get("render") or {}
                rendered_sha = (old_render.get("rendered_spec_sha256")
                                or variant.get("rendered_spec_sha256"))
                variant["spec_sha256"] = sha
                if variant.get("video_path") or entry.get("rendered_mp4"):
                    # Physics/raw-JSON edit after a render: the MP4 on
                    # disk is stale until re-rendered. Keep it for
                    # preview, badge it, block upload (2026-12-23).
                    if rendered_sha and rendered_sha == sha:
                        variant["render"] = {
                            **old_render, "status": "done",
                            "stale": False, "error": None}
                    else:
                        variant["render"] = {
                            **old_render, "status": "stale",
                            "stale": True, "error": None,
                            "rendered_spec_sha256": rendered_sha}
                        variant["rendered_spec_sha256"] = rendered_sha
                else:
                    variant["render"] = {"status": "pending",
                                         "error": None, "stale": False}
                changed = True
        if changed:
            manifest_path.write_text(
                json.dumps(manifest, indent=2) + "\n")
    entry["spec_sha256"] = sha
    rendered_sha = ((entry.get("render") or {}).get(
        "rendered_spec_sha256") or entry.get("rendered_spec_sha256"))
    if entry.get("rendered_mp4"):
        if rendered_sha and rendered_sha == sha:
            entry["render"] = {**(entry.get("render") or {}),
                               "status": "done", "stale": False,
                               "error": None}
        else:
            entry["render"] = {**(entry.get("render") or {}),
                               "status": "stale", "stale": True,
                               "error": None,
                               "rendered_spec_sha256": rendered_sha}
            entry["rendered_spec_sha256"] = rendered_sha
    else:
        entry["render"] = {"status": "pending", "error": None,
                           "stale": False,
                           "rendered_spec_sha256": rendered_sha}
    review._save(entries, root)
    return {"name": name, "spec_path": str(path), "spec_sha256": sha,
            "stale": render_is_stale(entry),
            "params": spec_params(spec)}


def record_param_edit(root, name, params):
    if not isinstance(params, dict) or not params:
        raise ValueError("no parameters given")
    unknown = set(params) - {k for k, _, _ in PARAM_FIELDS} \
        - {"sword_speed_multiplier"}  # legacy alias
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


def _add_to_batch(root, entry, spec, caption_story, title, change,
                  date=None, changed_parameters=None, music_info=None):
    """Append variant to a batch manifest (create if needed)."""
    today = date or _date.today().isoformat()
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
    music_block = (music_info or {}).get("block") or spec.get("music") or {}
    for kind, tags in (("youtube", hashtags_yt),
                       ("instagram", hashtags_ig)):
        caption_text = music_int.caption_with_credit(
            f"{caption_story or ''}\n\n{tags}", music_block)
        (batch_dir / "captions" / f"{entry['name']}.{kind}.txt").write_text(
            caption_text.rstrip() + "\n", encoding="utf-8")
    manifest_path = batch_dir / "manifest.json"
    # Locked read-append-write: parallel runner processes save the
    # same manifest under this file lock; an unlocked append here
    # could be truncated by a runner holding an older copy.
    with file_locking.locked(manifest_path):
        return _add_to_batch_locked(
            root, entry, spec, caption_story, title, change, today,
            batch_dir, spec_path, manifest_path, changed_parameters,
            music_info)


def _add_to_batch_locked(root, entry, spec, caption_story, title,
                         change, today, batch_dir, spec_path,
                         manifest_path, changed_parameters, music_info):
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text())
    else:
        manifest = {"date": today, "seed_video_id": entry.get("parent_seed"),
                    "seed_spec_path": None, "count": 0,
                    "next_seed_video_id": entry["name"], "variants": []}
    manifest["variants"].append({
        "index": len(manifest["variants"]) + 1,
        "video_id": entry["name"], "title": title, "change": change,
        "changed_parameters": changed_parameters or {},
        "spec_path": str(spec_path),
        "spec_sha256": hashlib.sha256(json.dumps(
            spec, sort_keys=True).encode()).hexdigest(),
        "caption_story": caption_story, "video_path": None,
        "render": {"status": "pending", "error": None},
        "youtube": {"status": "pending", "video_id": None, "url": None},
        "instagram": {"status": "pending", "media_id": None, "url": None},
        "cleanup": {"status": "pending", "cleaned_at": None,
                    "bytes_freed": 0},
        "review": reg.blank_review(), "upload_gate": {"status": "pending"},
        **music_int.music_manifest_fields(music_info or {
            "enabled": bool(music_block.get("enabled")),
            "block": music_block, "track": None, "reason": None}),
    })
    manifest["count"] = len(manifest["variants"])
    manifest["next_seed_video_id"] = entry["name"]
    file_locking.atomic_write_json(manifest_path, manifest)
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
        # A duplicate is a new video: it gets its own track assignment
        # (never shares the original's assigned song).
        music_info = music_int.assign_for_videos(
            root, [new], fetcher=MUSIC_FETCHER,
            music_enabled=False if _formation_music_off(spec) else None,
            durations={new: spec.get("duration_seconds")})[new]
        spec["music"] = music_info["block"]
        if _formation_music_off(spec):
            spec["music"] = {
                "enabled": False,
                "reason": "formation landing notes only; no song"}
        errors = validate_spec_dict(root, spec)
        if errors:
            music_int.release(root, new)
            raise ValueError("invalid spec: " + "; ".join(errors[:5]))
        entry = reg.blank_entry(new, None)
        entry["parent_seed"] = name
        entry["mutation"] = f"duplicate of {name}"
        entry["title"] = entries[name].get("title")
        entry["caption_story"] = entries[name].get("caption_story")
        entry["hashtags"] = entries[name].get("hashtags")
        _tags = entry["hashtags"] or (
            "#Shorts #satisfying #oddlysatisfying #physics "
            "#simulation #loop #asmr #history")
        entry["caption"] = music_int.caption_with_credit(
            f"{entry['caption_story'] or ''}\n\n{_tags}",
            music_info["block"])
        entry.update(music_int.music_manifest_fields(music_info))
        _add_to_batch(root, entry, spec, entry["caption_story"],
                      entry["title"], entry["mutation"],
                      music_info=music_info)
        entries[new] = entry
        review._save(entries, root)
        return {"name": new, "duplicated_from": name,
                "music": music_int.music_manifest_fields(music_info)["music"]}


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
        # A next variant is a new spec: radial blades get the
        # prompt-contact start angle; the source spec is untouched.
        sys.path.insert(0, str(root / "src"))
        from sse.mechanics import apply_radial_blade_start_angle
        if apply_radial_blade_start_angle(spec):
            changed = {**changed, "blade_initial_angle_deg": 45.0}
        spec["video_id"] = new
        spec["output_name"] = f"{new}.mp4"
        spec["title"] = f"{mutation.title_hook} #Shorts"
        spec["single_variable"] = mutation.description
        assert_invariants(spec)
        music_info = music_int.assign_for_videos(
            root, [new], fetcher=MUSIC_FETCHER,
            music_enabled=False if _formation_music_off(spec) else None,
            durations={new: spec.get("duration_seconds")})[new]
        spec["music"] = music_info["block"]
        if _formation_music_off(spec):
            spec["music"] = {
                "enabled": False,
                "reason": "formation landing notes only; no song"}
        errors = validate_spec_dict(root, spec)
        if errors:
            music_int.release(root, new)
            raise ValueError("invalid spec: " + "; ".join(errors[:5]))
        entry = reg.blank_entry(new, None)
        entry["parent_seed"] = name
        entry["mutation"] = mutation.description
        entry["title"] = spec["title"]
        entry["caption_story"] = _next_story(root, None)
        _tags = ("#Shorts #satisfying #oddlysatisfying #physics "
                 "#simulation #loop #asmr #history")
        entry["hashtags"] = _tags
        entry["caption"] = music_int.caption_with_credit(
            f"{entry['caption_story'] or ''}\n\n{_tags}",
            music_info["block"])
        entry.update(music_int.music_manifest_fields(music_info))
        _add_to_batch(root, entry, spec, entry["caption_story"],
                      entry["title"], mutation.description,
                      music_info=music_info)
        entries[new] = entry
        review._save(entries, root)
        return {"name": new, "from": name, "mutation": mutation_slug,
                "changed": changed,
                "music": music_int.music_manifest_fields(music_info)["music"]}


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
    # Never assign a story already used by another video: next-variant
    # used to always get the first Ready story, duplicating captions.
    used = {current}
    try:
        for entry in load_entries(root).values():
            if entry.get("caption_story"):
                used.add(entry["caption_story"])
    except Exception:
        pass
    for manifest_path in (root / "batch_videos" / "batches").glob(
            "*/manifest.json"):
        try:
            manifest = json.loads(manifest_path.read_text())
        except (ValueError, OSError):
            continue
        for variant in manifest.get("variants", []):
            if variant.get("caption_story"):
                used.add(variant["caption_story"])
    for story in stories:
        if story not in used:
            return story
    return None


def _available_stories(root, limit):
    """Ready caption stories not already assigned, up to limit."""
    stories, in_ready = [], False
    bank = root / "batch_videos" / "caption_bank.md"
    if bank.is_file():
        for line in bank.read_text(encoding="utf-8").splitlines():
            if line.strip() == "## Ready":
                in_ready = True
            elif line.startswith("## "):
                in_ready = False
            elif in_ready and line.startswith("- "):
                stories.append(line[2:].strip())
    used = set()
    try:
        for entry in load_entries(root).values():
            if entry.get("caption_story"):
                used.add(entry["caption_story"])
    except Exception:
        pass
    for manifest_path in (root / "batch_videos" / "batches").glob(
            "*/manifest.json"):
        try:
            manifest = json.loads(manifest_path.read_text())
        except (ValueError, OSError):
            continue
        for variant in manifest.get("variants", []):
            if variant.get("caption_story"):
                used.add(variant["caption_story"])
    return [story for story in stories if story not in used][:limit]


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
        src = str(root / "src")
        if src not in sys.path:
            sys.path.insert(0, src)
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
                if reg.has_receipt(entry.get(p))]
    # Any platform receipt = Done/Uploaded. Instagram still pending
    # is a badge on the card, not a reason to stay in Approved
    # awaiting upload (2026-12-23 bug: YouTube done, IG pending,
    # videos never left Approved).
    if uploaded or entry.get("files_deleted"):
        return "uploaded"
    if decision == "rejected" or reg.ensure_review(entry).get("superseded"):
        return "rejected"
    if render_is_stale(entry) and entry.get("spec_path") \
            and not entry.get("files_deleted"):
        return "awaiting_render"
    if not entry.get("rendered_mp4") and entry.get("spec_path"):
        return "awaiting_render"
    if decision == "approved" and entry.get("rendered_mp4"):
        return "approved_upload"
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

def job_category(action) -> str:
    """Pool a job runs in: renders parallel, uploads serial."""
    if action == "render":
        return "render"
    if isinstance(action, str) and action.startswith("upload"):
        return "upload"
    return "other"


class JobQueue:
    """Parallel background jobs with per-category worker pools.

    Adarsh (2026-12-23): up to 5 renders at a time (Settings
    render_concurrency, 1-8, default 5), uploads strictly one by
    one, fetch/plan/other max 2. Same video never runs two jobs at
    once: a new job for a name depends on the latest active job for
    that name (render -> upload ordering), and re-submitting the
    same action for a name already queued/running returns the
    existing job instead of queueing a duplicate. command_runner
    injectable for tests; it may accept (argv, cwd) or
    (argv, cwd, job) — job carries cancel_event for fake runners.
    """

    def __init__(self, root, command_runner=None,
                 render_concurrency=None):
        self.root = root
        self.command_runner = command_runner or self._subprocess
        self.jobs: dict[str, dict] = {}
        self._history_path = Path(root) / "jobs_history.json"
        self._persist_lock = threading.Lock()
        self._load_history()
        if render_concurrency is None:
            try:
                render_concurrency = load_settings(
                    root)["render_concurrency"]
            except Exception:
                render_concurrency = 5
        self.limits = {"render": self._clamp_concurrency(
                           render_concurrency),
                       "upload": 1, "other": 2}
        self._cond = threading.Condition()
        self._local = threading.local()
        self.thread = threading.Thread(target=self._scheduler,
                                       daemon=True)
        self.thread.start()

    @staticmethod
    def _clamp_concurrency(value):
        try:
            return max(1, min(8, int(value)))
        except (TypeError, ValueError):
            return 5

    # -- persisted history (last 500 jobs across restarts; bulk
    # meme creation queues ~100 renders + uploads) --
    def _load_history(self):
        try:
            saved = json.loads(
                self._history_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        for job in saved if isinstance(saved, list) else []:
            if not isinstance(job, dict) or not job.get("id"):
                continue
            job.setdefault("category", job_category(job.get("action")))
            job.setdefault("log", "")
            job.setdefault("options", {})
            job.setdefault("depends_on", None)
            job["commands"] = [tuple(c) if isinstance(c, list) else c
                               for c in job.get("commands") or []]
            if job.get("status") in ("queued", "running"):
                job["status"] = "failed"
                job["log"] = (job["log"] +
                              "\ninterrupted by server restart")[-8000:]
                job["finished_at"] = job.get("finished_at") or time.time()
            job["cancel_event"] = threading.Event()
            job["_proc"] = None
            self.jobs[job["id"]] = job

    def _persist_history(self):
        try:
            with self._cond:
                jobs = sorted(self.jobs.values(),
                              key=lambda j: j.get("created_at") or 0,
                              reverse=True)[:500]
                payload = [{k: j.get(k) for k in (
                    "id", "action", "name", "category", "status", "log",
                    "created_at", "started_at", "finished_at",
                    "options", "depends_on")}
                    | {"commands": [[str(x) for x in argv] if
                                     isinstance(argv, (list, tuple))
                                     else str(argv)
                                     for argv, _cwd in
                                     (j.get("commands") or [])]}
                    for j in jobs]
            with self._persist_lock:
                file_locking.atomic_write_json(
                    self._history_path, payload)
        except Exception:
            pass  # history must never break job execution

    def set_render_concurrency(self, value):
        with self._cond:
            self.limits["render"] = self._clamp_concurrency(value)
            self._cond.notify_all()
        return self.limits["render"]

    def pool_info(self):
        with self._cond:
            jobs = list(self.jobs.values())
            limits = dict(self.limits)
        info = {}
        for cat, limit in limits.items():
            info[cat] = {
                "limit": limit,
                "running": sum(1 for j in jobs
                               if j["category"] == cat
                               and j["status"] == "running"),
                "queued": sum(1 for j in jobs
                              if j["category"] == cat
                              and j["status"] == "queued"),
            }
        try:
            free = shutil.disk_usage(self.root).free
        except OSError:
            free = None
        info["disk_free_bytes"] = free
        info["disk_warning"] = bool(
            free is not None and free < 5 * 1024 ** 3)
        return info

    def _subprocess(self, argv, cwd, job=None):
        """Run pipeline, streaming output into this job's log.

        Job stays "running" until the subprocess actually finishes.
        Parallel renders cap ffmpeg/x264 threads per process via
        SSE_FFMPEG_THREADS so 5 renders do not oversubscribe the Mac.
        Cancel terminates the whole process group.
        """
        env = dict(os.environ)
        if job is not None and job.get("category") == "render" \
                and self.limits["render"] > 1:
            env.setdefault("SSE_FFMPEG_THREADS", "2")
            env.setdefault("OMP_NUM_THREADS", "2")
            env.setdefault("OPENBLAS_NUM_THREADS", "2")
        proc = subprocess.Popen(argv, cwd=cwd, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True,
                                bufsize=1, env=env,
                                start_new_session=True)
        if job is not None:
            job["_proc"] = proc
            if job["cancel_event"].is_set():
                self._terminate(job)
        chunks = []
        assert proc.stdout is not None
        for line in proc.stdout:
            chunks.append(line)
            if job is not None:
                with self._cond:
                    job["log"] = (job["log"] + line)[-8000:]
        code = proc.wait()
        if job is not None:
            job["_proc"] = None
        return code, "".join(chunks)

    @staticmethod
    def _terminate(job):
        proc = job.get("_proc")
        if proc is None or proc.poll() is not None:
            return
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        except (OSError, ProcessLookupError):
            try:
                proc.terminate()
            except OSError:
                pass

    def _call_runner(self, argv, cwd, job):
        try:
            params = inspect.signature(
                self.command_runner).parameters
            takes_job = len(params) >= 3 or any(
                p.kind == inspect.Parameter.VAR_POSITIONAL
                for p in params.values())
        except (TypeError, ValueError):
            takes_job = False
        if takes_job:
            return self.command_runner(argv, cwd, job)
        return self.command_runner(argv, cwd)

    def _new_job(self, action, name, commands, options=None,
                 depends_on=None):
        job = {"id": uuid.uuid4().hex[:8], "action": action,
               "name": name, "category": job_category(action),
               "status": "queued", "log": "",
               "created_at": time.time(), "started_at": None,
               "finished_at": None, "commands": commands,
               "options": options or {}, "depends_on": depends_on,
               "cancel_event": threading.Event(), "_proc": None}
        return job

    def _enqueue(self, job):
        with self._cond:
            self.jobs[job["id"]] = job
            self._cond.notify_all()
        self._persist_history()
        return {k: job[k] for k in ("id", "action", "name", "status")}

    def _active_for(self, name, action=None):
        return [j for j in self.jobs.values()
                if j["name"] == name
                and j["status"] in ("queued", "running")
                and (action is None or j["action"] == action)]

    def _scheduler(self):
        while True:
            with self._cond:
                job = self._next_runnable_locked()
                while job is None:
                    self._cond.wait(timeout=1.0)
                    job = self._next_runnable_locked()
                job["status"] = "running"
                job["started_at"] = time.time()
            self._persist_history()
            threading.Thread(target=self._run_job, args=(job,),
                             daemon=True).start()

    def _next_runnable_locked(self):
        running = [j for j in self.jobs.values()
                   if j["status"] == "running"]
        running_names = {j["name"] for j in running}
        counts = {cat: sum(1 for j in running
                           if j["category"] == cat)
                  for cat in self.limits}
        for job in sorted(self.jobs.values(),
                          key=lambda j: j["created_at"]):
            if job["status"] != "queued":
                continue
            dep = self.jobs.get(job.get("depends_on") or "")
            if dep is not None and dep["status"] in (
                    "queued", "running"):
                continue
            if job["name"] in running_names:
                continue
            if counts[job["category"]] >= self.limits[job["category"]]:
                continue
            return job
        return None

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
                # EVERY Render/Re-render click forces the full
                # pipeline; without --force-render the runner skips
                # done renders and the old video stays (2026-12-23).
                return [(runner + ["--date", date, "--count", str(count),
                                   "--render-only", "--force-render"],
                         self.root)]
            spec = entry.get("spec_path")
            if not spec:
                raise ValueError("no spec JSON to render")
            return [([py, "build_video.py", spec], self.root)]
        if action in ("upload_youtube", "upload_instagram", "upload_both"):
            if render_is_stale(entry):
                raise ValueError(
                    "parameters changed since render; re-render "
                    "before uploading")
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
                # Upload click = approval for exactly this variant;
                # runner records it in the manifest before its gate.
                cmd = runner + ["--date", date, "--count", str(count),
                                "--platform", platforms,
                                "--approve-upload", name,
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
            if action.startswith("upload") and \
                    reg.ensure_review(entry)["decision"] == "rejected":
                raise ValueError(
                    f"{name} is rejected; re-approve it before "
                    "uploading (upload click no longer overrides "
                    "a rejection)")
            if action in ("upload_youtube", "upload_both") and \
                    reg.has_receipt(entry.get("youtube")):
                raise ValueError(
                    f"{name} already uploaded to YouTube "
                    f"({(entry.get('youtube') or {}).get('url')}); "
                    "duplicate upload blocked")
            if action in ("upload_instagram", "upload_both") and \
                    reg.has_receipt(entry.get("instagram")):
                raise ValueError(f"{name} already uploaded to Instagram; "
                                 "duplicate upload blocked")
            with self._cond:
                existing = self._active_for(name, action)
                active = self._active_for(name)
            if existing:
                # Same video + same action already queued/running:
                # never render/upload it twice simultaneously.
                dup = existing[0]
                created.append({**{k: dup[k] for k in
                                   ("id", "action", "name", "status")},
                                "deduped": True})
                continue
            depends_on = active[-1]["id"] if active else None
            deferred = False
            try:
                commands = self.build_commands(action, name, entry,
                                               options)
            except ValueError:
                if not (depends_on and action.startswith("upload")):
                    raise
                # Upload queued behind its render: build commands at
                # run time, once the render has finished.
                commands, deferred = [], True
            if action.startswith("upload"):
                # Clicking upload is his approval; gate still holds.
                record_decision(self.root, [name], "approved")
            job = self._new_job(action, name, commands, options,
                                depends_on=depends_on)
            job["deferred_build"] = deferred
            created.append(self._enqueue(job))
        return created

    def submit_many(self, action, names, options=None):
        """Bulk submit: one bad name must not kill the rest.

        Returns (created_jobs, errors) where errors are
        {"name": ..., "error": ...} per skipped video. Duplicate
        names in the request are collapsed. Renders queue in
        parallel (pool cap), uploads serial, via _enqueue.
        """
        created, errors = [], []
        for name in dict.fromkeys(names):
            try:
                created.extend(self.submit(action, [name], options))
            except ValueError as exc:
                errors.append({"name": name, "error": str(exc)})
        return created, errors

    def _run_job(self, job):
        try:
            dep = self.jobs.get(job.get("depends_on") or "")
            if dep is not None and dep["status"] in (
                    "failed", "cancelled"):
                job["status"] = "failed"
                job["log"] = (job["log"] + f"\nerror: waiting on "
                              f"{dep['action']} {dep['name']} which "
                              f"{dep['status']}; not run")[-8000:]
                return
            if job.get("deferred_build"):
                entry = load_entries(self.root).get(job["name"])
                if entry is None:
                    raise ValueError(f"unknown video: {job['name']}")
                job["commands"] = self.build_commands(
                    job["action"], job["name"], entry,
                    job.get("options"))
            if job["action"] == "cleanup" and not job["commands"]:
                result = record_delete(self.root, [job["name"]])
                job["log"] = json.dumps(result)
                job["status"] = "done"
            else:
                for argv, cwd in job["commands"]:
                    if job["cancel_event"].is_set():
                        job["status"] = "cancelled"
                        break
                    job["log"] = (job["log"]
                                  + f"$ {' '.join(argv)}\n")[-8000:]
                    code, output = self._call_runner(argv, cwd, job)
                    if output and not job["log"].endswith(
                            output[-500:]):
                        job["log"] = (job["log"] + output)[-8000:]
                    if job["cancel_event"].is_set():
                        job["status"] = "cancelled"
                        job["log"] = (job["log"]
                                      + "\ncancelled by Adarsh")[-8000:]
                        break
                    if code != 0:
                        job["status"] = "failed"
                        break
                else:
                    job["status"] = "done"
                    if job["action"].startswith("upload"):
                        platforms = {
                            "upload_youtube": ("youtube",),
                            "upload_instagram": ("instagram",),
                            "upload_both": ("youtube", "instagram"),
                        }[job["action"]]
                        for platform in platforms:
                            record_upload_receipt(
                                self.root, job["name"], platform,
                                job["log"])
                            ok, detail = upload_receipt_ok(
                                self.root, job["name"], platform)
                            if ok:
                                # Usage accounting only on upload
                                # (YouTube or Instagram); idempotent
                                # per video in the pool ledger.
                                _entry = load_entries(self.root).get(
                                    job["name"]) or {}
                                music_int.mark_used(
                                    self.root, job["name"],
                                    track_id=_entry.get("music_track_id"))
                                job["log"] = (job["log"] +
                                    f"\n{platform} uploaded: "
                                    f"{detail}\n")[-8000:]
                            else:
                                job["status"] = "failed"
                                job["log"] = (job["log"] +
                                    f"\nerror: upload did not go "
                                    f"through ({detail})\n")[-8000:]
            if job["action"] == "music_fetch":
                music_int.ensure_profiles_async(self.root)
                after = music_int.pool_status(self.root)
                before = job.get("options", {}).get("active_before", 0)
                fetched = max(0, after["stored_count"] - before)
                music_int.record_fetch_attempt(
                    self.root,
                    {"fetched": [None] * fetched,
                     "errors": [] if job["status"] == "done"
                     else [job["log"][-300:]]},
                    manual=not job.get("options", {}).get("auto"))
                job["log"] = (job["log"] + (
                    f"\nmusic fetch {job['status']}: {fetched} new "
                    f"track(s), {after['stored_count']}/"
                    f"{after['cap']} stored, "
                    f"{after['used_on_upload']} used on upload, "
                    f"{after['never_uploaded']} never uploaded. "
                    "Partial is normal signed out "
                    "(NCS allowance 3/day, 20/day signed in); "
                    "fetch again tomorrow or click Fetch songs "
                    "for the next batch toward 100.\n"))[-8000:]
            # Reflect receipts/renders in the registry. Serialised
            # in-process; registry.py also file-locks vs subprocesses.
            with _LOCK:
                reg.cmd_sync(self.root)
        except Exception as exc:  # a job must never kill its pool
            job["status"] = ("cancelled"
                             if job["cancel_event"].is_set()
                             else "failed")
            job["log"] = (job["log"] + f"\nerror: {exc}")[-8000:]
        finally:
            job["finished_at"] = time.time()
            with self._cond:
                self._cond.notify_all()
            self._persist_history()

    def submit_plan(self, date, count):
        """Queue runner plan (JSONs only; never renders/uploads)."""
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(date)):
            raise ValueError("date must be YYYY-MM-DD")
        if isinstance(count, bool) or not isinstance(count, int) \
                or not 1 <= count <= 50:
            raise ValueError("count must be between 1 and 50")
        argv = [self._python(), "batch_videos/runner.py", "plan",
                "--date", date, "--count", str(count)]
        return self._enqueue(self._new_job(
            "plan", f"batch-{date}", [(argv, self.root)]))

    def submit_music_fetch(self, auto=False, count=10):
        """Queue a music fetch batch job (manual always allowed).

        Batches of up to 10 top the pool up toward the 100 stored
        cap, respecting the NCS allowance. Auto fetches respect the
        zero-yield cooldown and only run when the stored pool is
        empty (dashboard load); returns job dict or None if skipped.
        Beyond the cap an already-uploaded track is replaced; a full
        never-uploaded pool refuses and says so.
        """
        status = music_int.pool_status(self.root)
        if status["slots_free"] <= 0:
            if auto:
                return None
            raise ValueError(
                f"music pool full ({status['stored_count']}/"
                f"{status['cap']} stored, all never-uploaded or "
                "assigned to a pending video; nothing may be "
                "replaced); upload videos using these songs first")
        for job in self.jobs.values():
            if job["action"] == "music_fetch" and job["status"] in (
                    "queued", "running"):
                return {k: job[k] for k in
                        ("id", "action", "name", "status")}
        if auto:
            ok, _why = music_int.should_auto_fetch_on_load(self.root)
            if not ok:
                return None
        if isinstance(count, bool) or not isinstance(count, int) \
                or not 1 <= count <= 10:
            raise ValueError("count must be between 1 and 10")
        genres = music_int.load_music_settings(self.root)["music_genres"]
        argv = [self._python(), "music_pool.py", "fetch",
                "--count", str(min(count, status["slots_free"]))]
        if genres:
            argv += ["--genres", ",".join(genres)]
        job = self._new_job(
            "music_fetch", "music-pool", [(argv, self.root)],
            {"auto": bool(auto), "count": count,
             "active_before": status["stored_count"]})
        # Record the attempt at queue time so dashboard reloads
        # cannot queue a fetch loop while this one runs.
        music_int.record_fetch_attempt(self.root, None, manual=not auto)
        return self._enqueue(job)

    def cancel(self, job_id):
        """Cancel a queued job, or terminate a running one's process."""
        with self._cond:
            job = self.jobs.get(job_id)
            if job is None:
                raise ValueError(f"unknown job: {job_id}")
            if job["status"] not in ("queued", "running"):
                raise ValueError(
                    f"job is {job['status']}; nothing to cancel")
            job.setdefault("cancel_event",
                           threading.Event()).set()
            if job["status"] == "queued":
                job["status"] = "cancelled"
                job["finished_at"] = time.time()
            job["log"] = (job["log"]
                          + "\ncancelled by Adarsh")[-8000:]
            self._cond.notify_all()
        if job["status"] == "running":
            self._terminate(job)
        return {k: job[k] for k in ("id", "action", "name", "status")}

    def clear_finished(self):
        with self._cond:
            removed = 0
            for job_id in list(self.jobs.keys()):
                if self.jobs[job_id]["status"] in (
                        "done", "failed", "cancelled"):
                    del self.jobs[job_id]
                    removed += 1
            self._cond.notify_all()
        self._persist_history()
        return removed

    def status(self):
        progress = {"queued": 5, "running": 50, "done": 100,
                    "failed": 100, "cancelled": 100}
        return [{**{k: j.get(k) for k in (
                    "id", "action", "name", "status", "log",
                    "created_at", "started_at", "finished_at",
                    "category", "depends_on")},
                 "progress": progress.get(j["status"], 0)}
                for j in sorted(self.jobs.values(),
                                key=lambda j: j["created_at"],
                                reverse=True)]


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
        with file_locking.locked(bank):
            file_locking.atomic_write_text(bank, text)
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
    # Music (default ON for every new JSON)
    "music_enabled_default": True,
    "music_sync_mode": "calm-chaos",
    "_music_sync_mode_explicit": False,
    "music_pulse_strength": 0.8,
    "music_rotations_per_beat": 0.1,
    "music_song_volume": 0.4,
    "music_click_volume": 1.0,
    "music_volume_envelope": True,
    "music_calm_volume_factor": 0.70,
    "music_chaos_volume_factor": 1.0,
    "music_genres": [],
    "music_drop_mode": True,
    "music_calm_multiplier": 0.65,
    # Beat-drop rule (2026-12-24): post >= 4x pre, vol 70->100%.
    "music_chaos_multiplier": 2.6,
    "music_post_drop_speed_multiplier": 4.0,
    "music_post_drop_volume_factor": 1.0,
    "music_drop_target_min_s": 11.0,
    "music_drop_target_max_s": 16.0,
    "music_drop_behaviour": "beat-drop",
    "music_buildup_s": 4.0,
    "music_pre_drop_volume_factor": 0.70,
    "music_speed_ramp_s": 0.5,
    "music_pre_drop_pulse_factor": 0.25,
    "music_beat_escalation_factor_per_beat": 1.02,
    "music_beat_escalation_ramp_s": 0.18,
    "music_beat_escalation_max_mover_speed_rad_per_s": 5.0,
    "music_ball_speed_escalation_factor_per_beat": 1.025,
    "music_ball_speed_escalation_ramp_s": 0.18,
    "music_ball_speed_escalation_max_factor": 3.25,
    # Parallel jobs: renders at once (uploads always one by one).
    "render_concurrency": 5,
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
    # Migration: legacy saved pulse (old default, drop mode on)
    # becomes calm-chaos unless explicitly chosen after migration.
    if settings.get("music_sync_mode") == "pulse" and not settings.get(
            "_music_sync_mode_explicit"):
        settings["music_sync_mode"] = "calm-chaos"
        settings["music_drop_mode"] = True
    # Beat-drop rule (2026-12-24): pin legacy saved values.
    music_int._normalise_music_settings(settings)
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
    if "music_enabled_default" in payload:
        if not isinstance(payload["music_enabled_default"], bool):
            raise ValueError("music_enabled_default must be true or false")
        settings["music_enabled_default"] = payload["music_enabled_default"]
    if "music_sync_mode" in payload:
        if payload["music_sync_mode"] not in (
                "calm-chaos", "pulse", "bpm", "splits"):
            raise ValueError(
                "music_sync_mode must be calm-chaos, pulse, bpm or splits")
        settings["music_sync_mode"] = payload["music_sync_mode"]
        settings["_music_sync_mode_explicit"] = True
        if payload["music_sync_mode"] == "calm-chaos":
            settings["music_drop_mode"] = True
    if "music_volume_envelope" in payload:
        if not isinstance(payload["music_volume_envelope"], bool):
            raise ValueError("music_volume_envelope must be true or false")
        settings["music_volume_envelope"] = payload["music_volume_envelope"]
    for key in ("music_pulse_strength", "music_rotations_per_beat",
                "music_song_volume", "music_click_volume",
                "music_calm_volume_factor", "music_chaos_volume_factor"):
        if key in payload:
            value = payload[key]
            if isinstance(value, bool) or not isinstance(
                    value, (int, float)) or not math.isfinite(value) \
                    or value < 0:
                raise ValueError(f"{key} must be a finite number >= 0")
            settings[key] = float(value)
    if "music_drop_behaviour" in payload:
        if payload["music_drop_behaviour"] not in ("beat-drop", "gradual"):
            raise ValueError(
                "music_drop_behaviour must be beat-drop or gradual")
        settings["music_drop_behaviour"] = payload["music_drop_behaviour"]
    for key in ("music_buildup_s", "music_speed_ramp_s"):
        if key in payload:
            value = payload[key]
            if isinstance(value, bool) or not isinstance(
                    value, (int, float)) or not math.isfinite(value) \
                    or value <= 0:
                raise ValueError(f"{key} must be a finite number > 0")
            settings[key] = float(value)
    for key in ("music_pre_drop_volume_factor",
                "music_post_drop_volume_factor",
                "music_post_drop_speed_multiplier",
                "music_pre_drop_pulse_factor"):
        if key in payload:
            value = payload[key]
            if isinstance(value, bool) or not isinstance(
                    value, (int, float)) or not math.isfinite(value) \
                    or value < 0:
                raise ValueError(f"{key} must be a finite number >= 0")
            settings[key] = float(value)
    if "music_drop_mode" in payload:
        if not isinstance(payload["music_drop_mode"], bool):
            raise ValueError("music_drop_mode must be true or false")
        settings["music_drop_mode"] = payload["music_drop_mode"]
    for key in ("music_calm_multiplier", "music_chaos_multiplier",
                "music_drop_target_min_s", "music_drop_target_max_s"):
        if key in payload:
            value = payload[key]
            if isinstance(value, bool) or not isinstance(
                    value, (int, float)) or not math.isfinite(value) \
                    or value <= 0:
                raise ValueError(f"{key} must be a finite number > 0")
            settings[key] = float(value)
    music_int._normalise_music_settings(settings)
    if settings["music_drop_target_min_s"] > \
            settings["music_drop_target_max_s"]:
        raise ValueError(
            "music_drop_target_min_s must be <= music_drop_target_max_s")
    if "music_genres" in payload:
        genres = payload["music_genres"]
        if isinstance(genres, str):
            genres = [g.strip().lower() for g in genres.split(",")
                      if g.strip()]
        if not isinstance(genres, list) or not all(
                isinstance(g, str) and re.fullmatch(r"[a-z0-9 &_-]+", g)
                for g in genres):
            raise ValueError("music_genres must be a list of genre names")
        settings["music_genres"] = genres
    if "default_platform" in payload:
        if payload["default_platform"] not in ("youtube", "instagram",
                                               "both"):
            raise ValueError("default_platform must be youtube, "
                             "instagram or both")
        settings["default_platform"] = payload["default_platform"]
    if "render_concurrency" in payload:
        value = payload["render_concurrency"]
        if isinstance(value, bool) or not isinstance(value, int) \
                or not 1 <= value <= 8:
            raise ValueError(
                "render_concurrency must be an integer 1-8")
        settings["render_concurrency"] = value
    with _LOCK:
        file_locking.atomic_write_json(root / SETTINGS_FILE, settings)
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
        **_music_stats(root),
        "instagram_ready": instagram_ready(root),
        "youtube_ready": youtube_ready(root),
    }


def _music_stats(root: Path) -> dict:
    try:
        status = music_int.pool_status(root)
    except Exception:
        return {"music_pool_remaining": 0, "music_active": 0,
                "music_stored": 0, "music_cap": 100,
                "music_slots_free": 0, "music_used": 0,
                "music_never_uploaded": 0, "music_assigned": 0}
    return {"music_pool_remaining": status["pool_remaining"],
            "music_active": status["stored_count"],
            "music_stored": status["stored_count"],
            "music_cap": status["cap"],
            "music_slots_free": status["slots_free"],
            "music_used": status["used_on_upload"],
            "music_never_uploaded": status["never_uploaded"],
            "music_assigned": status["assigned"]}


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


def asset_catalog(root: Path) -> list[dict]:
    """Return registered visual assets that the JSON builder can select."""
    path = root / "assets" / "index.json"
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    result = []
    for item in data.get("assets", []):
        if item.get("status") != "registered" or not item.get("asset_id"):
            continue
        result.append(item)
    return result


# --- asset picker + add/delete (Create JSONs) ---
# Assets are fully free to add/remove: every registered asset,
# core included, has a trash button. An asset still referenced by
# specs/manifests/registry gets 409 with count; specs and videos
# are never deleted here. Duplicate/register add new assets.
# Final two 2026-12-23: Astrolabe, Spiked Ball (default).
# All other 21 assets archived, including Sword Crowd and Splitter Funnel;
# archived assets stay in the index with
# status="archived", out of the picker, and cannot be duplicated,
# re-registered, or uploaded via their showcase entries.
CORE_ASSET_IDS = frozenset({
    "astrolabe-reliquary", "spiked-ball-arena",
})
ARCHIVED_ASSET_IDS = frozenset({
    "orbiting-cutter", "escape-square-arena",
    "escape-concentric-rings", "bottom-hammer", "bounce-tower-disc",
    "domino-chain-reaction", "spring-plunger", "side-press",
    "neon-race-tracks", "break-glass-chamber",
    "molten-glass-kiln", "spiked-robot-arena",
    "bounce-duplicate-circle", "rotating-barrier-powers",
    "versus-split-arenas", "grow-on-collision-orbs",
    "crash-counter-chamber", "last-ball-standing-arena",
    "rainbow-spike-rim", "splitter-funnel-chamber",
    "sword-crowd-arena",
})
DEFAULT_ASSET_ID = "spiked-ball-arena"
_REFERENCE_KEYS = ("reference", "reference_url", "reference_source",
                   "source_url", "source", "inspired_by")


class AssetDeleteError(Exception):
    """Delete refused; carries the HTTP status + extra JSON fields."""

    def __init__(self, status, message, **extra):
        super().__init__(message)
        self.status = status
        self.extra = extra


def _asset_reference(item, metadata):
    for source in (metadata or {}, item or {}):
        for key in _REFERENCE_KEYS:
            value = source.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return None


def _asset_is_deletable(item, metadata):
    """Every asset is deletable; in-use count is the only guard."""
    return True


def _resolve_asset_dir(root: Path, item) -> Path:
    """Theme folder for an index entry, traversal-guarded.

    Must resolve to a direct child of assets/themes/; anything else
    (../, absolute paths, symlinks out, nested paths, the themes
    folder itself) is refused so delete can never escape.
    """
    themes = (root / "assets" / "themes").resolve()
    raw = item.get("path") or f"assets/themes/{item.get('asset_id')}"
    candidate = Path(str(raw))
    if not candidate.is_absolute():
        candidate = root / candidate
    try:
        resolved = candidate.resolve()
    except OSError:
        raise AssetDeleteError(403, "asset path is not resolvable")
    if resolved.parent != themes or resolved == themes:
        raise AssetDeleteError(
            403, f"asset path escapes assets/themes: {raw!r}")
    return resolved


def _asset_metadata(root: Path, item):
    """asset.json dict for an entry, or {} if missing/unreadable."""
    try:
        folder = _resolve_asset_dir(root, item)
    except AssetDeleteError:
        return {}
    try:
        data = json.loads((folder / "asset.json").read_text(
            encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _strings_reference(value, asset_id) -> bool:
    """True if any string in value names asset_id as a whole token.

    Matches visual_design.asset_id == id and paths like
    assets/themes/<id>/prototypes/... but not a longer id that
    merely contains this one (spiked-ball vs spiked-ball-arena).
    """
    pattern = re.compile(
        r"(?<![A-Za-z0-9_-])" + re.escape(asset_id)
        + r"(?![A-Za-z0-9_-])")
    stack = [value]
    while stack:
        current = stack.pop()
        if isinstance(current, str):
            if pattern.search(current):
                return True
        elif isinstance(current, dict):
            stack.extend(current.values())
        elif isinstance(current, (list, tuple)):
            stack.extend(current)
    return False


def _asset_reference_counts(root: Path, asset_ids) -> dict:
    """In-use counts per asset from specs, manifests and registry.

    Spec files count once each; manifests/registry count referencing
    variants/entries. Read-only: nothing here is ever deleted.
    """
    counts = {asset_id: {"specs": 0, "manifests": 0, "registry": 0,
                         "total": 0}
              for asset_id in asset_ids}
    if not counts:
        return counts

    def load(path):
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            try:
                return path.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                return None

    spec_files = sorted((root / "specs").rglob("*.json")) \
        if (root / "specs").is_dir() else []
    batches = root / "batch_videos" / "batches"
    if batches.is_dir():
        spec_files += sorted(batches.glob("*/specs/*.json"))
    for path in spec_files:
        data = load(path)
        if data is None:
            continue
        for asset_id in counts:
            if _strings_reference(data, asset_id):
                counts[asset_id]["specs"] += 1
    if batches.is_dir():
        for path in sorted(batches.glob("*/manifest.json")):
            data = load(path)
            if data is None:
                continue
            variants = data.get("variants") if isinstance(data, dict) \
                else None
            for asset_id in counts:
                hits = sum(1 for v in variants or []
                           if _strings_reference(v, asset_id))
                if not hits and _strings_reference(data, asset_id):
                    hits = 1
                counts[asset_id]["manifests"] += hits
    registry_path = root / "registry.json"
    if registry_path.is_file():
        data = load(registry_path)
        if data is not None:
            entries = data.get("entries") if isinstance(data, dict) \
                else None
            if isinstance(entries, dict):
                entries = list(entries.values())
            for asset_id in counts:
                hits = sum(1 for e in entries or []
                           if _strings_reference(e, asset_id))
                if not hits and _strings_reference(data, asset_id):
                    hits = 1
                counts[asset_id]["registry"] += hits
    for entry in counts.values():
        entry["total"] = (entry["specs"] + entry["manifests"]
                          + entry["registry"])
    return counts


def asset_picker_items(root: Path) -> list[dict]:
    """Picker/API view of registered assets with delete metadata."""
    catalog = asset_catalog(root)
    counts = _asset_reference_counts(
        root, [a["asset_id"] for a in catalog])
    items = []
    for item in catalog:
        metadata = _asset_metadata(root, item)
        if metadata.get("status") == "archived":
            continue
        merged = {**item, **{k: v for k, v in metadata.items()
                              if v not in (None, "", [])}}
        binding = merged.get("physics_binding") or {}
        tags = merged.get("tags") or []
        items.append({
            "asset_id": item["asset_id"],
            "name": merged.get("name") or item["asset_id"],
            "description": merged.get("description") or "",
            "main_asset": merged.get("main_asset") or "not declared",
            "mechanic": binding.get("mechanic") or "binding missing",
            "tags": [str(t) for t in tags] if isinstance(tags, list)
                    else [str(tags)],
            "reference": _asset_reference(item, metadata),
            "core": item["asset_id"] in CORE_ASSET_IDS,
            "deletable": _asset_is_deletable(item, metadata),
            "in_use": counts[item["asset_id"]]["total"],
            "in_use_breakdown": counts[item["asset_id"]],
        })
    return items


def default_asset_id(items) -> str | None:
    """spiked-ball-arena when present, else the first asset."""
    ids = [item["asset_id"] for item in items]
    if DEFAULT_ASSET_ID in ids:
        return DEFAULT_ASSET_ID
    return ids[0] if ids else None


_ASSET_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")


def _slugify_asset(value):
    slug = re.sub(r"[^a-z0-9]+", "-", str(value or "").lower()).strip("-")
    return slug[:64].strip("-")


def _load_asset_index(root: Path):
    index_path = root / "assets" / "index.json"
    try:
        index = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        index = {"index_version": 1, "assets": []}
    if not isinstance(index, dict) or not isinstance(
            index.get("assets"), list):
        raise AssetDeleteError(409, "asset index has no assets list")
    return index_path, index


def _save_asset_index(index_path, index):
    from datetime import datetime, timezone
    index["updated_at"] = datetime.now(timezone.utc).isoformat()
    index_path.parent.mkdir(parents=True, exist_ok=True)
    file_locking.atomic_write_json(index_path, index)


def _validate_new_asset_id(root, index, asset_id, name):
    asset_id = _slugify_asset(asset_id or name)
    if not asset_id or not _ASSET_SLUG_RE.match(asset_id):
        raise AssetDeleteError(
            400, "asset id must be lowercase letters, numbers, hyphens")
    if any(isinstance(e, dict) and e.get("asset_id") == asset_id
           for e in index["assets"]):
        raise AssetDeleteError(409, f"asset id already exists: {asset_id}")
    if (root / "assets" / "themes" / asset_id).exists():
        raise AssetDeleteError(
            409, f"theme folder already exists: {asset_id}; "
            "register it instead of duplicating")
    return asset_id


def _rewrite_asset_paths(value, old_id, new_id):
    if isinstance(value, str):
        return value.replace(
            f"assets/themes/{old_id}", f"assets/themes/{new_id}")
    if isinstance(value, dict):
        return {k: _rewrite_asset_paths(v, old_id, new_id)
                for k, v in value.items() if k != "sha256"}
    if isinstance(value, list):
        return [_rewrite_asset_paths(v, old_id, new_id) for v in value]
    return value


def duplicate_asset(root: Path, source_asset_id, name, asset_id=None):
    """Copy an existing theme folder under a new name/id + register."""
    name = str(name or "").strip()
    if not name:
        raise AssetDeleteError(400, "new asset name is required")
    with _LOCK, file_locking.locked(root / "assets" / "index.json"):
        index_path, index = _load_asset_index(root)
        source = next((e for e in index["assets"] if isinstance(e, dict)
                       and e.get("asset_id") == source_asset_id), None)
        if source is None:
            raise AssetDeleteError(
                404, f"unknown source asset: {source_asset_id}")
        if source.get("status") != "registered":
            raise AssetDeleteError(
                409, f"source asset is {source.get('status') or 'not registered'} "
                f"and cannot be duplicated: {source_asset_id}")
        new_id = _validate_new_asset_id(root, index, asset_id, name)
        src_folder = _resolve_asset_dir(root, source)
        if not (src_folder / "theme.py").is_file() or not (
                src_folder / "asset.json").is_file():
            raise AssetDeleteError(
                409, f"source asset theme files missing: {source_asset_id}")
        dst_folder = root / "assets" / "themes" / new_id
        staging = dst_folder.with_name(
            f".add-{new_id}-{uuid.uuid4().hex[:8]}")
        try:
            shutil.copytree(src_folder, staging)
            meta_path = staging / "asset.json"
            metadata = json.loads(meta_path.read_text(encoding="utf-8"))
            if not isinstance(metadata, dict):
                metadata = {}
            metadata = _rewrite_asset_paths(
                metadata, source_asset_id, new_id)
            for key in ("archived_reason", "archived_at"):
                metadata.pop(key, None)
            metadata.update({
                "asset_id": new_id, "name": name, "status": "registered",
                "deletable": True, "created_by": "dashboard-duplicate",
                "duplicated_from": source_asset_id})
            meta_path.write_text(json.dumps(metadata, indent=2) + "\n",
                                 encoding="utf-8")
            staging.rename(dst_folder)
            entry = _rewrite_asset_paths(
                copy.deepcopy(source), source_asset_id, new_id)
            entry.update({
                "asset_id": new_id, "name": name, "status": "registered",
                "path": f"assets/themes/{new_id}",
                "theme_module": f"assets/themes/{new_id}/theme.py",
                "design_sheet": f"assets/themes/{new_id}/design_sheet.md",
                "deletable": True, "created_by": "dashboard-duplicate",
                "duplicated_from": source_asset_id})
            for key in ("default_spec", "source_run", "sha256",
                        "archived_reason", "archived_at"):
                entry.pop(key, None)
            index["assets"].append(entry)
            _save_asset_index(index_path, index)
        except BaseException:
            # Clean only the partial copy this request created.
            if staging.exists():
                shutil.rmtree(staging, ignore_errors=True)
            if dst_folder.exists() and not any(
                    isinstance(e, dict) and e.get("asset_id") == new_id
                    for e in index["assets"]):
                shutil.rmtree(dst_folder, ignore_errors=True)
            raise
        return {"asset_id": new_id, "name": name, "added": True,
                "mode": "duplicate", "source_asset_id": source_asset_id}


def unregistered_assets(root: Path) -> list[dict]:
    """Theme folders on disk not yet in the index (addable)."""
    themes = root / "assets" / "themes"
    if not themes.is_dir():
        return []
    # Any indexed asset (registered or archived) is not addable;
    # archived folders must never resurface as "unregistered".
    try:
        _, index = _load_asset_index(root)
    except AssetDeleteError:
        index = {"assets": []}
    indexed = {e.get("asset_id") for e in index["assets"]
               if isinstance(e, dict)}
    result = []
    for folder in sorted(themes.iterdir()):
        if not folder.is_dir() or folder.name.startswith(".") \
                or folder.name in indexed \
                or folder.name in ARCHIVED_ASSET_IDS:
            continue
        if not (folder / "theme.py").is_file():
            continue
        name = folder.name.replace("-", " ").title()
        try:
            metadata = json.loads(
                (folder / "asset.json").read_text(encoding="utf-8"))
            if isinstance(metadata, dict) and \
                    metadata.get("status") == "archived":
                continue
            if isinstance(metadata, dict) and metadata.get("name"):
                name = str(metadata["name"])
        except (OSError, ValueError):
            pass
        result.append({"folder": folder.name, "name": name,
                       "has_asset_json": (folder / "asset.json").is_file()})
    return result


def register_asset(root: Path, folder_name, name=None, asset_id=None):
    """Register an existing unregistered theme folder in the index."""
    folder_name = str(folder_name or "").strip().strip("/")
    if not folder_name or "/" in folder_name or ".." in folder_name:
        raise AssetDeleteError(
            400, "folder must be a theme folder name under assets/themes")
    with _LOCK, file_locking.locked(root / "assets" / "index.json"):
        index_path, index = _load_asset_index(root)
        folder = _resolve_asset_dir(
            root, {"asset_id": folder_name,
                   "path": f"assets/themes/{folder_name}"})
        if not folder.is_dir():
            raise AssetDeleteError(404, f"theme folder not found: {folder_name}")
        if not (folder / "theme.py").is_file():
            raise AssetDeleteError(
                409, f"theme.py missing in assets/themes/{folder_name}")
        if not (folder / "asset.json").is_file():
            raise AssetDeleteError(
                409, f"asset.json missing in assets/themes/{folder_name}")
        try:
            metadata = json.loads(
                (folder / "asset.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise AssetDeleteError(409, "asset.json unreadable")
        if not isinstance(metadata, dict):
            metadata = {}
        if metadata.get("status") == "archived" or \
                folder_name in ARCHIVED_ASSET_IDS or any(
                    isinstance(e, dict)
                    and (e.get("asset_id") == folder_name
                         or e.get("path")
                         == f"assets/themes/{folder_name}")
                    for e in index["assets"]):
            raise AssetDeleteError(
                409, f"asset folder is archived/indexed and cannot "
                f"be registered: {folder_name}")
        new_id = _slugify_asset(
            asset_id or metadata.get("asset_id") or folder_name)
        if not _ASSET_SLUG_RE.match(new_id or ""):
            raise AssetDeleteError(400, f"bad asset id: {new_id!r}")
        if any(isinstance(e, dict) and e.get("asset_id") == new_id
               for e in index["assets"]):
            raise AssetDeleteError(409, f"asset id already exists: {new_id}")
        display_name = str(name or metadata.get("name")
                           or folder_name.replace("-", " ").title()).strip()
        prototypes = [
            f"assets/themes/{folder_name}/prototypes/{p.name}"
            for p in sorted((folder / "prototypes").glob("*.png"))
        ] if (folder / "prototypes").is_dir() else []
        entry = {
            "asset_id": new_id, "name": display_name,
            "version": metadata.get("version", "1.0.0"),
            "status": "registered",
            "description": metadata.get("description", ""),
            "path": f"assets/themes/{folder_name}",
            "theme_module": f"assets/themes/{folder_name}/theme.py",
            "design_sheet": f"assets/themes/{folder_name}/design_sheet.md",
            "prototypes": prototypes,
            "main_asset": metadata.get("main_asset", "designed chamber"),
            "physics_binding": metadata.get("physics_binding", {}),
            "tags": metadata.get("tags", []),
            "deletable": True, "created_by": "dashboard-register",
        }
        index["assets"].append(entry)
        _save_asset_index(index_path, index)
        return {"asset_id": new_id, "name": display_name, "added": True,
                "mode": "register", "folder": folder_name}


def add_asset(root: Path, payload) -> dict:
    payload = payload or {}
    mode = payload.get("mode")
    if mode == "duplicate":
        return duplicate_asset(root, payload.get("source_asset_id"),
                               payload.get("name"),
                               payload.get("asset_id"))
    if mode == "register":
        return register_asset(root, payload.get("folder"),
                              payload.get("name"),
                              payload.get("asset_id"))
    raise AssetDeleteError(400, "mode must be duplicate or register")



def delete_asset(root: Path, asset_id, confirm) -> dict:
    """Delete an asset folder + its index entry.

    Adarsh's dashboard button only (confirm=true mandatory).
    Any asset, core included; one still referenced by
    specs/manifests/registry gets 409 with the count
    and nothing is touched (specs/videos are never deleted here).
    Folder and index are updated under lock: the folder is renamed
    aside first, the index is written atomically, and only then is
    the renamed folder removed (renamed back if the index write
    fails), so the picker never points at a half-deleted asset.
    """
    if not isinstance(asset_id, str) or not _NAME_RE.match(asset_id) \
            or ".." in asset_id:
        raise AssetDeleteError(400, f"bad asset id: {asset_id!r}")
    if confirm is not True:
        raise AssetDeleteError(400, "confirm=true is required")
    index_path = root / "assets" / "index.json"
    with _LOCK, file_locking.locked(index_path):
        try:
            index = json.loads(index_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise AssetDeleteError(404, "asset index missing/unreadable")
        entries = index.get("assets") if isinstance(index, dict) \
            else None
        if not isinstance(entries, list):
            raise AssetDeleteError(404, "asset index has no assets list")
        matches = [e for e in entries if isinstance(e, dict)
                   and e.get("asset_id") == asset_id]
        if not matches:
            raise AssetDeleteError(404, f"unknown asset: {asset_id}")
        item = matches[0]
        folder = _resolve_asset_dir(root, item)  # 403 on traversal
        metadata = {}
        if (folder / "asset.json").is_file():
            try:
                metadata = json.loads((folder / "asset.json").read_text(
                    encoding="utf-8"))
            except (OSError, ValueError):
                metadata = {}
            if not isinstance(metadata, dict):
                metadata = {}
            if metadata.get("asset_id") not in (None, asset_id):
                raise AssetDeleteError(
                    403, "asset.json asset_id does not match index entry")
        usage = _asset_reference_counts(root, [asset_id])[asset_id]
        if usage["total"]:
            raise AssetDeleteError(
                409,
                f"{asset_id} is still in use by {usage['total']} "
                f"spec/manifest/registry reference(s); delete refused, "
                "nothing was removed",
                count=usage["total"], in_use=usage["total"],
                in_use_breakdown=usage)
        if folder.exists() and not folder.is_dir():
            raise AssetDeleteError(
                409, f"asset path is not a folder: {folder.name}")
        staging = None
        if folder.is_dir():
            staging = folder.with_name(
                f".delete-{asset_id}-{uuid.uuid4().hex[:8]}")
            folder.rename(staging)
        try:
            index["assets"] = [e for e in entries
                               if not (isinstance(e, dict)
                                       and e.get("asset_id") == asset_id)]
            from datetime import datetime, timezone
            index["updated_at"] = datetime.now(timezone.utc).isoformat()
            file_locking.atomic_write_json(index_path, index)
        except BaseException:
            if staging is not None and staging.exists() \
                    and not folder.exists():
                staging.rename(folder)
            raise
        if staging is not None:
            shutil.rmtree(staging)
        return {"asset_id": asset_id, "deleted": True,
                "folder_deleted": staging is not None,
                "index_entries_removed": len(matches)}


def _apply_asset_to_spec(root: Path, spec: dict, asset_id: str) -> None:
    """Bind a generated JSON to an asset's palette and materialized theme."""
    match = next((a for a in asset_catalog(root)
                  if a.get("asset_id") == asset_id), None)
    if match is None:
        available = ", ".join(a["asset_id"] for a in asset_catalog(root))
        raise ValueError(
            f"unknown or unregistered asset: {asset_id}; "
            f"available: {available or 'none — add an asset first'}")
    metadata_path = _resolve_asset_dir(root, match) / "asset.json"
    try:
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ValueError(f"asset metadata unreadable: {asset_id}") from None
    if isinstance(metadata, dict) and metadata.get("status") == "archived":
        raise ValueError(f"asset is archived: {asset_id}")
    if str(root / "src") not in sys.path:
        sys.path.insert(0, str(root / "src"))
    from sse.assets import AssetError, validate_asset_binding
    from sse.mechanics import mover_contract
    mover_defaults = (metadata.get("physics_binding") or {}).get("mover_defaults")
    if mover_defaults:
        mover = copy.deepcopy(mover_defaults)
        contract = mover_contract(mover.get("kind", "radial_sweep"))
        if contract.speed_field == "frequency_hz":
            multiplier = float((spec.get("user_overrides") or {}).get(
                "blade_angular_speed_multiplier", 1.0))
            base_frequency = float(mover.get(
                "base_frequency_hz", mover["frequency_hz"]))
            mover["base_frequency_hz"] = base_frequency
            mover["frequency_hz"] = round(base_frequency * multiplier, 5)
        spec.setdefault("simulation", {})["mover"] = mover
        gear = mover.get("gear") if isinstance(mover, dict) else None
        if isinstance(gear, dict):
            module = float(gear["module_px"])
            ring_root = module * int(gear["ring_teeth"]) / 2.0 + 1.25 * module
            orbit = module * (int(gear["ring_teeth"]) - int(gear["ball_teeth"])) / 2.0
            ball_tip = module * int(gear["ball_teeth"]) / 2.0 + module
            sim = spec["simulation"]
            for col in sim.get("colliders", []):
                if col.get("shape") == "wall_segments":
                    col["inner_radius_px"] = ring_root
                    col["spikes"] = {"count": int(gear["ring_teeth"]),
                                     "length_px": 2.25 * module,
                                     "half_width_rad": 0.033}
            for sen in sim.get("sensors", []):
                if sen.get("id") == "blade":
                    sen["inner_radius_px"] = max(0.0, orbit - ball_tip)
                    sen["outer_radius_px"] = orbit + ball_tip
                    sen["angular_speed_rad_per_s"] = float(
                        mover.get("angular_speed_rad_per_s", 2.0))
    else:
        spec.setdefault("simulation", {}).pop("mover", None)
        # Radial asset: new specs start the blade at 45 deg for
        # prompt first contact (see sse.mechanics). Gear/frequency
        # assets take the mover_defaults branch above, untouched.
        from sse.mechanics import apply_radial_blade_start_angle
        apply_radial_blade_start_angle(spec)
    split_rule = next((rule for rule in spec["simulation"].get("rules", [])
                       if rule.get("id") == "split_rule"), None)
    if split_rule is not None:
        split_rule["event"] = (metadata.get("physics_binding") or {}).get(
            "split_event", "blade_contact_begin")
    # Astrolabe/Spiked Ball are solid cutters (2026-12-24): a seed
    # spec with the legacy sensor-only blade is converted to real
    # bounce+split before binding validation. Archived assets are
    # untouched by the helper.
    from sse.mechanics import apply_solid_cutter_defaults
    apply_solid_cutter_defaults(spec, asset_id)
    # Formation Drop Disc: stamp formation block defaults.
    if asset_id == "formation-drop-disc":
        sim = spec.setdefault("simulation", {})
        sim.pop("zero_gravity", None)
        sim.pop("initial_velocity_random", None)
        formation = dict(sim.get("formation") or {})
        formation.setdefault("shape", "disc")
        formation.setdefault("mode", "flat_cylinder_wave")
        formation.setdefault("fill", True)
        formation.setdefault("center", {"x": 540, "y": 1040})
        formation.setdefault("platform", {
            "center": {"x": 540, "y": 1040}, "radius_x_px": 485,
            "radius_y_px": 233, "thickness_px": 26})
        formation.setdefault("count", 1600)
        formation.setdefault("radius_x_px", 460)
        formation.setdefault("radius_y_px", 221)
        formation["drop_height_px"] = 500
        formation.setdefault("cycle_seconds", 35.0)
        formation.setdefault("centre_oscillations", 30)
        formation.setdefault("centre_launch_speed_px_per_s", 700)
        formation.setdefault("edge_launch_speed_px_per_s", 545)
        formation.setdefault("edge_oscillations", 35)
        formation.setdefault("size_px", 460)
        formation.setdefault("spacing_px", 14)
        formation.setdefault("hold_seconds", 0.7)
        formation.setdefault("drop_gravity_y", 1200)
        formation.setdefault("reform_at_seconds", 36.35)
        formation.setdefault("reform_stiffness", 30.0)
        formation.setdefault("reform_damping", 5.0)
        formation.setdefault("reform_max_speed_px_per_s", 1200)
        formation.setdefault("reform_error_threshold_px", 14.0)
        formation.setdefault("landing_bounce_speed_px_per_s", 950)
        formation.setdefault(
            "colour_mode",
            "image_quantized" if formation.get("shape") == "image"
            else "radial_bands")
        if formation.get("shape") == "image":
            formation.setdefault("grid_columns", 63)
            formation.setdefault("quantize_colors", 14)
            formation.setdefault("background_saturation_min", 35)
            formation.setdefault("background_dark_max", 175)
            formation.setdefault("mask_threshold", 90)
            formation.setdefault("formation_center", {"x": 540, "y": 470})
        sim["formation"] = formation
        sim["gravity"] = {"x": 0, "y": 0}
        # Formation line-up (Adarsh 2026-12-24): no song, landing
        # notes are the rhythm; overlay is question only.
        spec["music"] = {
            "enabled": False,
            "reason": "formation landing notes only; no song",
        }
        audio = sim.setdefault("audio", {})
        audio["music"] = False
        audio["landing_notes"] = True
        audio["max_simultaneous_voices"] = 10
        for col in sim.get("colliders", []):
            if col.get("shape") == "wall_segments":
                col["center"] = {"x": 540, "y": 1040}
                col["inner_radius_px"] = 500.0
                col.pop("spikes", None)
    # Hook question + live ball count overlay (2026-12-24).
    from sse.rendering.overlay import apply_overlay_defaults
    apply_overlay_defaults(spec)
    if asset_id == "formation-drop-disc":
        spec["overlay"]["hook_text"] = "Will they line up again?"
        spec["overlay"]["count_mode"] = "question_only"
    try:
        validate_asset_binding(metadata, spec)
    except AssetError as exc:
        raise ValueError(str(exc)) from None
    spec["palette"] = list(metadata.get("palette") or spec.get("palette", []))
    spec["background"] = metadata.get("background") or spec.get("background")
    spec["theme"] = (f"{metadata.get('name', asset_id)}: "
                     f"{metadata.get('description', '')}")
    spec["visual_hook"] = (f"A single luminous glass bead inside the "
                           f"{metadata.get('main_asset', 'designed chamber')}")
    visual = spec.setdefault("visual_design", {})
    visual["asset_id"] = asset_id
    visual["art_direction"] = metadata.get("description", metadata.get("name", asset_id))
    palette = spec["palette"] if isinstance(spec.get("palette"), list) else []
    def palette_color(index):
        # Simple assets may define fewer than six palette roles;
        # cycle existing colours instead of assuming fixed length.
        return palette[index % len(palette)] if palette else "#000000"
    visual["palette_roles"] = {
        "primary": palette_color(0), "secondary": palette_color(1),
        "accent": palette_color(2), "payoff": palette_color(3),
        "supporting_1": palette_color(4),
        "supporting_2": palette_color(5),
    }
    visual["background"] = metadata.get("description", metadata.get("name", asset_id))
    visual["material_language"] = metadata.get("description", metadata.get("name", asset_id))
    visual["prototype_paths"] = [
        f"{match['path']}/prototypes/{name}" for name in
        ("opening_scene.png", "asset_sheet.png", "representative_composition.png")]
    visual["design_sheet_path"] = f"{match['path']}/design_sheet.md"
    spec.setdefault("simulation", {}).setdefault("renderer", {})[
        "theme_module"] = "theme.py"
    spec["single_variable"] = f"Visual asset: {metadata.get('name', asset_id)}"
    spec["mover"] = (f"{metadata.get('main_asset', metadata.get('name', asset_id))}; "
                     f"motion and contact are defined by simulation.mover "
                     f"({(metadata.get('physics_binding') or {}).get('mechanic', 'unknown')}).")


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
    """Validate Create-JSONs form; ValueError with a clear message.

    Count is always the total number of JSONs created. Mutations are
    an optional pool to cycle through (empty = full catalog).
    """
    if not isinstance(payload, dict):
        raise ValueError("create payload must be an object")
    mutations = payload.get("mutations") or []
    if not isinstance(mutations, list) or not all(
            isinstance(m, str) for m in mutations):
        raise ValueError("mutations must be a list of strings")
    mutations = list(dict.fromkeys(mutations))  # dedupe, keep order
    count = payload.get("count")
    if isinstance(count, bool) or not isinstance(count, int):
        raise ValueError("count must be a whole number")
    if not 1 <= count <= 50:
        raise ValueError("count must be between 1 and 50")
    combine = payload.get("combine", False)
    if not isinstance(combine, bool):
        raise ValueError("combine must be true or false")
    if combine and not mutations:
        raise ValueError(
            "combine needs at least one selected mutation")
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
    music_enabled = payload.get("music_enabled")
    if music_enabled is not None and not isinstance(music_enabled, bool):
        raise ValueError("music_enabled must be true or false")
    asset_id = payload.get("asset_id") or None
    if asset_id is not None and not _NAME_RE.match(str(asset_id)):
        raise ValueError(f"bad asset id: {asset_id!r}")
    formation_shape = payload.get("formation_shape") or None
    if formation_shape is not None and formation_shape not in (
            "circle", "disc", "ring", "heart", "star", "triangle", "square",
            "diamond", "line", "spiral", "text", "image"):
        raise ValueError(f"bad formation shape: {formation_shape!r}")
    formation_text = payload.get("formation_text") or None
    formation_image = payload.get("formation_image") or None
    if formation_image is not None and not isinstance(formation_image, str):
        raise ValueError("formation image must be a source image path")
    formation_grid_columns = payload.get("formation_grid_columns")
    if formation_grid_columns is not None and (
            isinstance(formation_grid_columns, bool)
            or not isinstance(formation_grid_columns, int)
            or not 8 <= formation_grid_columns <= 160):
        raise ValueError("formation grid columns must be 8-160")
    formation_quantize_colors = payload.get("formation_quantize_colors")
    if formation_quantize_colors is not None and (
            isinstance(formation_quantize_colors, bool)
            or not isinstance(formation_quantize_colors, int)
            or not 2 <= formation_quantize_colors <= 32):
        raise ValueError("formation quantize colors must be 2-32")
    formation_background_threshold = payload.get(
        "formation_background_threshold")
    if formation_background_threshold is not None and (
            isinstance(formation_background_threshold, bool)
            or not isinstance(formation_background_threshold, (int, float))
            or not 0 <= float(formation_background_threshold) <= 255):
        raise ValueError("formation background threshold must be 0-255")
    reform_at = payload.get("formation_reform_at_seconds")
    if reform_at is not None and not (isinstance(reform_at, (int, float))
                                      and 5 <= float(reform_at) < 45):
        raise ValueError("formation reform time must be 5-44 seconds")
    return {"count": count, "date": date, "mutations": mutations,
            "combine": combine, "seed_name": seed_name,
            "asset_id": asset_id, "music_enabled": music_enabled,
            "formation_shape": formation_shape,
            "formation_text": formation_text,
            "formation_image": formation_image,
            "formation_grid_columns": formation_grid_columns,
            "formation_quantize_colors": formation_quantize_colors,
            "formation_background_threshold":
                formation_background_threshold,
            "formation_reform_at_seconds": reform_at}


def _formation_music_off(spec: dict) -> bool:
    """Formation line-up specs never get a song assigned."""
    overlay = spec.get("overlay") or {}
    return overlay.get("count_mode") in ("lineup_percent", "question_only")


def record_create_jsons(root: Path, jobs, payload) -> dict:
    """Create exactly count JSONs from the seed. JSONs only.

    Mutation pool cycles in order (empty pool = full catalog);
    combine applies every selected mutation to each JSON. Captions
    are unique Ready stories excluding already-assigned ones.
    """
    spec = validate_create_payload(root, payload)
    with _LOCK:
        entries = load_entries(root)
        seed_name = spec["seed_name"] or seed_entry_name(root, entries)
        if not seed_name or seed_name not in entries:
            raise ValueError("no seed video with a spec JSON; pick one")
        _, seed_spec = load_spec(root, entries[seed_name])
        if seed_spec is None:
            raise ValueError("seed spec JSON missing or unreadable")
        # Deleted/missing asset never breaks creation: fall back to
        # the default (spiked-ball if present, else first available).
        available_assets = asset_picker_items(root)
        requested_asset = spec["asset_id"] or (
            (seed_spec.get("visual_design") or {}).get("asset_id"))
        available_ids = [a["asset_id"] for a in available_assets]
        spec["asset_fallback_from"] = None
        if requested_asset and requested_asset not in available_ids:
            if not available_assets:
                raise ValueError(
                    f"asset {requested_asset} is not registered and no "
                    "visual assets remain; add or duplicate an asset "
                    "in Create JSONs first")
            spec["asset_fallback_from"] = requested_asset
            spec["asset_id"] = default_asset_id(available_assets)
        elif requested_asset:
            spec["asset_id"] = requested_asset
        if spec["asset_id"]:
            if spec.get("formation_shape"):
                sim = seed_spec.setdefault("simulation", {})
                formation = dict(sim.get("formation") or {})
                formation["shape"] = spec["formation_shape"]
                if spec.get("formation_text"):
                    formation["text"] = str(spec["formation_text"])[:12]
                if spec.get("formation_shape") == "image":
                    if spec.get("formation_image"):
                        formation["source_image"] = str(
                            spec["formation_image"])
                    formation["grid_columns"] = int(
                        spec.get("formation_grid_columns") or 63)
                    formation["quantize_colors"] = int(
                        spec.get("formation_quantize_colors") or 14)
                    if spec.get("formation_background_threshold") is not None:
                        formation["background_saturation_min"] = float(
                            spec["formation_background_threshold"])
                    formation["colour_mode"] = "image_quantized"
                    formation["formation_center"] = {"x": 540, "y": 470}
                if spec.get("formation_reform_at_seconds"):
                    formation["reform_at_seconds"] = float(
                        spec["formation_reform_at_seconds"])
                sim["formation"] = formation
            _apply_asset_to_spec(root, seed_spec, spec["asset_id"])
        sys.path.insert(0, str(root))
        src = str(root / "src")
        if src not in sys.path:
            sys.path.insert(0, src)
        from batch_videos.variants import _catalog, assert_invariants, generate_variants
        catalog = {mutation.slug for mutation in _catalog(seed_spec)}
        unknown = [m for m in spec["mutations"] if m not in catalog]
        if unknown:
            raise ValueError(
                f"unknown mutations: {unknown}; choose from "
                f"{sorted(catalog)}")
        stories = _available_stories(root, spec["count"])
        if len(stories) < spec["count"]:
            raise ValueError(
                f"caption bank has {len(stories)} unassigned Ready "
                f"stories, need {spec['count']}; add stories in "
                "Caption Bank first")
        variants = generate_variants(
            seed_spec, spec["date"], count=spec["count"],
            mutation_slugs=spec["mutations"] or None,
            combine=spec["combine"])
        # Validate everything before writing anything.
        prepared = []
        taken = set(entries)
        for variant, story in zip(variants, stories):
            vspec = variant["spec"]
            name = variant["video_id"]
            if name in taken:
                name = _unique_name({n: None for n in taken}, name)
                vspec["video_id"] = name
                vspec["output_name"] = f"{name}.mp4"
            taken.add(name)
            assert_invariants(vspec)
            errors = validate_spec_dict(root, vspec)
            if errors:
                raise ValueError(
                    f"invalid spec {name}: " + "; ".join(errors[:5]))
            prepared.append((name, variant, story))
        # Music: assign one track per JSON (auto-fetch top-up first
        # if the pool is short; pending videos get a clear reason).
        music_infos = music_int.assign_for_videos(
            root, [name for name, _v, _s in prepared],
            fetcher=MUSIC_FETCHER,
            music_enabled=(False if spec.get("asset_id") ==
                           "formation-drop-disc"
                           else spec["music_enabled"]),
            durations={name: variant["spec"].get("duration_seconds")
                       for name, variant, _s in prepared})
        for name, variant, _story in prepared:
            variant["spec"]["music"] = music_infos[name]["block"]
            errors = validate_spec_dict(root, variant["spec"])
            if errors:
                for vid in music_infos:
                    music_int.release(root, vid)
                raise ValueError(
                    f"invalid spec {name}: " + "; ".join(errors[:5]))
        created = []
        for name, variant, story in prepared:
            entry = reg.blank_entry(name, None)
            entry["parent_seed"] = seed_name
            entry["mutation"] = variant["change"]
            entry["title"] = variant["title"]
            entry["caption_story"] = story
            hashtags = ("#Shorts #satisfying #oddlysatisfying #physics "
                        "#simulation #loop #asmr #history")
            entry["hashtags"] = hashtags
            music_info = music_infos[name]
            entry["caption"] = music_int.caption_with_credit(
                f"{story}\n\n{hashtags}", music_info["block"])
            entry.update(music_int.music_manifest_fields(music_info))
            _add_to_batch(root, entry, variant["spec"], story,
                          variant["title"], variant["change"],
                          date=spec["date"],
                          changed_parameters=variant["changed_parameters"],
                          music_info=music_info)
            entries[name] = entry
            created.append({
                "name": name, "from": seed_name,
                "mutations": variant["mutations"],
                "cycle": variant["cycle"],
                "combine": variant["combine"],
                "title": variant["title"],
                "caption_story": story,
                "music": music_int.music_manifest_fields(
                    music_infos[name])["music"],
                "changed": variant["changed_parameters"]})
        review._save(entries, root)
        return {"mode": "create", "count": spec["count"],
                "date": spec["date"], "seed_name": seed_name,
                "mutations": spec["mutations"],
                "asset_id": spec["asset_id"],
                "asset_fallback_from": spec.get("asset_fallback_from"),
                "combine": spec["combine"], "created": created,
                "music_fetch": next(
                    (i.get("fetch") for i in music_infos.values()), None)}



# ------------------------------------------------- meme image -> video
# Generic pipeline (2026-12-24): any image in the watched
# meme_images/ folder (current 100, later additions, any category)
# becomes a formation video like Nyan Cat: auto background removal,
# auto grid for ~1600 balls, 500px drop on flat cylinder, landing
# notes only, "Will they line up again?", reform, story caption.

def _meme_template_spec(root, entries):
    """Best existing formation spec to clone; clear error if none."""
    candidates = []
    for name, entry in entries.items():
        _, spec = load_spec(root, entry)
        if not spec:
            continue
        formation = (spec.get("simulation") or {}).get("formation") or {}
        asset = (spec.get("visual_design") or {}).get("asset_id")
        if asset != "formation-drop-disc" and not formation:
            continue
        score = (2 if formation.get("shape") == "image" else
                 1 if formation else 0)
        candidates.append((score, name, spec))
    if not candidates:
        raise ValueError(
            "no formation-drop-disc spec to clone; create one "
            "formation JSON first (Create JSONs, Formation Drop Disc)")
    candidates.sort(key=lambda item: -item[0])
    return candidates[0][1], copy.deepcopy(candidates[0][2])



def _existing_meme_videos(root, entries):
    """meme image id -> existing video name (bulk duplicate guard).

    Detected from spec formation.meme.id, spec source_image stem,
    or the formation-...-meme-<slug>-vN video name (Nyan Cat was
    created before the generic pipeline recorded meme.id).
    """
    found = {}
    for name, entry in entries.items():
        meme_id = None
        match = re.match(r"formation-\d+-meme-(.+)-v\d+(?:-\d+)?$", name)
        if match:
            meme_id = match.group(1)
        _, spec = load_spec(root, entry)
        formation = ((spec or {}).get("simulation") or {}).get(
            "formation") or {}
        recorded = (formation.get("meme") or {}).get("id")
        if recorded:
            meme_id = recorded
        elif formation.get("shape") == "image" and \
                formation.get("source_image"):
            stem = Path(str(formation["source_image"])).stem
            meme_id = meme_id or stem
        if meme_id:
            found.setdefault(str(meme_id), name)
    return found


def record_create_meme_videos(root: Path, jobs, payload) -> dict:
    """Create formation JSON(s) from meme image id(s); queue renders.

    Payload: {id} or {ids: [...]}, render: bool (default true).
    Bulk-ready: per-image errors are reported, successes still land.
    Images that already have a meme video are skipped (reported in
    "skipped"), never versioned into duplicates: bulk-select-all
    after Nyan Cat + Business Cat creates only the remaining images.
    Caption stories are allocated only to successfully created
    videos, so skips/errors never burn a story.
    """
    if not isinstance(payload, dict):
        raise ValueError("payload must be an object")
    ids = payload.get("ids") or ([payload["id"]]
                                  if payload.get("id") else [])
    if not isinstance(ids, list) or not ids or not all(
            isinstance(i, str) for i in ids):
        raise ValueError("pick at least one meme image")
    ids = list(dict.fromkeys(ids))
    render = payload.get("render", True)
    if not isinstance(render, bool):
        raise ValueError("render must be true or false")
    src = str(root / "src")
    if src not in sys.path:
        sys.path.insert(0, src)
    from sse.formation import analyze_image_formation, sample_formation
    created, errors, skipped = [], [], []
    with _LOCK:
        entries = load_entries(root)
        template_name, template = _meme_template_spec(root, entries)
        existing = _existing_meme_videos(root, entries)
        todo = []
        for image_id in ids:
            if image_id in existing:
                skipped.append({
                    "id": image_id,
                    "existing_video": existing[image_id],
                    "reason": "already has a meme video; skipped"})
            else:
                todo.append(image_id)
        stories = _available_stories(root, len(todo))
        if len(stories) < len(todo):
            raise ValueError(
                f"caption bank has {len(stories)} unassigned Ready "
                f"stories, need {len(todo)} for the {len(todo)} "
                f"not-yet-created images ({len(skipped)} skipped as "
                "already created); add stories in Caption Bank first")
        today = _date.today().isoformat()
        stamp = today.replace("-", "")
        for image_id in todo:
            try:
                image = meme_int.resolve_image(root, image_id)
                if image is None:
                    raise ValueError(f"unknown meme image: {image_id}")
                source_rel = f"meme_images/{image['file']}"
                formation = dict(
                    (template.get("simulation") or {}).get(
                        "formation") or {})
                formation.update({
                    "shape": "image", "mode": "flat_cylinder_wave",
                    "fill": True, "source_image": source_rel,
                    "target_count": 1600, "quantize_colors": 24,
                    "colour_mode": "image_quantized",
                    "drop_height_px": 500, "hold_seconds": 0.7,
                    "centre_launch_speed_px_per_s": 760,
                    "edge_launch_speed_px_per_s": 580,
                })
                formation.pop("source_crop", None)
                for key in ("grid_columns", "spacing_px",
                            "formation_center"):
                    formation.pop(key, None)
                auto = analyze_image_formation(
                    {**formation, "source_image": str(image["path"])})
                formation.update({
                    "grid_columns": auto["grid_columns"],
                    "spacing_px": auto["spacing_px"],
                    "formation_center": auto["formation_center"],
                    "meme": {"id": image["id"], "name": image["name"],
                             "category": image["category"],
                             "file": image["file"],
                             "source_url": image["source_url"]},
                })
                slots = sample_formation(
                    {**formation, "source_image": str(image["path"])})
                # One correction pass toward ~1600 balls: grid-cell
                # mask fraction differs from pixel fraction.
                if not 1250 <= len(slots) <= 1850:
                    scale = (1600 / max(1, len(slots))) ** 0.5
                    formation["grid_columns"] = max(
                        24, min(120, int(round(
                            formation["grid_columns"] * scale))))
                    formation["spacing_px"] = round(max(
                        8.0, min(16.0, formation["spacing_px"] / scale)), 2)
                    slots = sample_formation(
                        {**formation,
                         "source_image": str(image["path"])})
                count = len(slots)
                if count < 50:
                    raise ValueError(
                        f"{image['name']} sampled only {count} balls; "
                        "image too small or background removal ate it")
                formation["count"] = count
                spec = copy.deepcopy(template)
                slug = re.sub(r"[^a-z0-9]+", "-",
                              image["id"].lower()).strip("-")
                name = _unique_name(
                    entries, f"formation-{stamp}-meme-{slug}-v1")
                title = f"{image['name'].lower()} meme line up #Shorts"
                spec.update({
                    "video_id": name, "title": title,
                    "output_name": f"{name}.mp4",
                    "script_name": f"{name}.py",
                    "concept_one_line": (
                        f"{count} balls arranged as {image['name']} "
                        "drop from 500px onto a flat cylindrical "
                        "platform, centre bouncing higher than edges, "
                        "landing notes making the rhythm, then line "
                        "up again as the meme."),
                    "theme": ("Formation Drop Disc: pitch black, "
                              "flat-top silver cylinder, "
                              f"{count} image-sampled "
                              f"{image['name']} balls."),
                    "objects": (f"{count} small glossy balls in "
                                f"{image['name']} image formation"),
                    "changed_surface_elements": [
                        f"{image['name']} ball formation",
                        "flat cylindrical platform",
                        "question-only overlay",
                        "landing-note rhythm"],
                    "music": {"enabled": False,
                              "reason": "formation landing notes "
                                        "only; no song"},
                    "overlay": {
                        "enabled": True,
                        "hook_text": "Will they line up again?",
                        "count_mode": "question_only",
                        "position": "top_centre",
                        "question_font_size": 44,
                        "count_font_size": 110,
                        "text_color": "#FFFFFF",
                        "show_after_drop": True},
                })
                spec.setdefault("visual_design", {})[
                    "asset_id"] = "formation-drop-disc"
                sim = spec.setdefault("simulation", {})
                sim["formation"] = formation
                sim["initial_entity_count"] = count
                sim.setdefault("audio", {}).update(
                    {"music": False, "landing_notes": True})
                sim["mover"] = {"kind": "formation_drop",
                                "angular_speed_rad_per_s": 0.5,
                                "artefact_count": 1}
                numbers = dict(spec.get("changed_rule_numbers") or {})
                numbers.update({
                    "formation_balls": count, "hold_seconds": 0.7,
                    "drop_height_px": 500, "music_enabled": 0,
                    "overlay_question_only": 1})
                spec["changed_rule_numbers"] = numbers
                payoff = dict(spec.get("payoff_tuning") or {})
                payoff.update({
                    "formation_shape": "image",
                    "formation_balls": count,
                    "drop_height_px": 500,
                    "search_note": (
                        f"{image['name']} image formation {count} "
                        "balls, drop 500px, landing notes no song, "
                        "question only")})
                spec["payoff_tuning"] = payoff
                errors_spec = validate_spec_dict(root, spec)
                if errors_spec:
                    raise ValueError(
                        "invalid spec: " + "; ".join(errors_spec[:5]))
                if not stories:
                    raise ValueError(
                        "caption bank ran out of unassigned Ready "
                        "stories during bulk creation")
                story = stories.pop(0)
                entry = reg.blank_entry(name, None)
                entry["parent_seed"] = template_name
                entry["mutation"] = (
                    f"meme image formation: {image['name']}")
                entry["title"] = title
                entry["caption_story"] = story
                hashtags = ("#Shorts #satisfying #oddlysatisfying "
                            "#physics #simulation #loop #asmr #history")
                entry["hashtags"] = hashtags
                entry["caption"] = f"{story}\n\n{hashtags}"
                music_info = {"enabled": False,
                              "block": spec["music"], "track": None,
                              "reason": "formation landing notes only"}
                entry.update(music_int.music_manifest_fields(music_info))
                _add_to_batch(root, entry, spec, story, title,
                              entry["mutation"], date=today,
                              changed_parameters={
                                  "meme_image": image["id"],
                                  "formation_balls": count,
                                  "grid_columns":
                                      auto["grid_columns"]},
                              music_info=music_info)
                entries[name] = entry
                created.append({
                    "name": name, "title": title,
                    "search": title.replace(" #Shorts", ""),
                    "meme_id": image["id"],
                    "meme_name": image["name"],
                    "balls": count, "status": "awaiting_render"})
            except ValueError as exc:
                errors.append({"id": image_id, "error": str(exc)})
        if created:
            review._save(entries, root)
    # Queue renders outside _LOCK (submit loads entries itself).
    if render and jobs is not None:
        for item in created:
            try:
                item["jobs"] = jobs.submit("render", [item["name"]])
                item["status"] = "render_queued"
            except ValueError as exc:
                item["render_error"] = str(exc)
    return {"created": created, "errors": errors,
            "skipped": skipped, "render": render,
            "counts": {"requested": len(ids),
                       "created": len(created),
                       "skipped_existing": len(skipped),
                       "errors": len(errors)}}


# ------------------------------------------------------- music control
# Per-video music card actions. Spec edits go through _save_spec, so a
# re-roll/toggle/volume change marks any existing render stale and
# blocks upload until re-render. Caption credit always follows the
# current track (old credit stripped, new credit appended).

def _sync_music_metadata(root, name, block, reason=None):
    """Mirror music block into registry entry, manifest, captions.

    Caller holds _LOCK and has already saved the spec.
    """
    entries = load_entries(root)
    entry = entries.get(name)
    if entry is None:
        raise ValueError(f"unknown video: {name}")
    info = {"enabled": bool(block.get("enabled")), "block": block,
            "track": None, "reason": reason}
    fields = music_int.music_manifest_fields(info)
    old_credit = ((entry.get("music") or {}).get("credit_text") or "")
    entry.update(fields)
    caption = music_int.strip_credit(entry.get("caption") or "", old_credit)
    if block.get("enabled"):
        caption = music_int.caption_with_credit(caption, block)
    entry["caption"] = caption or None
    review._save(entries, root)
    for manifest_path in sorted(
            (root / "batch_videos" / "batches").glob("*/manifest.json")):
        try:
            manifest = json.loads(manifest_path.read_text())
        except ValueError:
            continue
        changed = False
        for variant in manifest.get("variants", []):
            if variant.get("video_id") != name:
                continue
            variant.update(fields)
            for kind in ("youtube", "instagram"):
                cap = (manifest_path.parent / "captions"
                       / f"{name}.{kind}.txt")
                if cap.is_file():
                    text = music_int.strip_credit(
                        cap.read_text(encoding="utf-8"), old_credit)
                    if block.get("enabled"):
                        text = music_int.caption_with_credit(text, block)
                    cap.write_text(text.rstrip() + "\n", encoding="utf-8")
            changed = True
        if changed:
            manifest_path.write_text(
                json.dumps(manifest, indent=2) + "\n")
    return fields


def _music_overrides_from(payload, current):
    """Validated per-video music settings from a drawer payload."""
    overrides = {}
    if not isinstance(payload, dict):
        return overrides
    if payload.get("sync_mode") is not None:
        if payload["sync_mode"] not in (
                "calm-chaos", "pulse", "bpm", "splits"):
            raise ValueError(
                "sync_mode must be calm-chaos, pulse, bpm or splits")
        overrides["sync_mode"] = payload["sync_mode"]
    for key in ("pulse_strength", "rotations_per_beat", "song_volume",
                "click_volume", "calm_volume_factor",
                "chaos_volume_factor", "start_offset_s",
                "calm_multiplier", "chaos_multiplier",
                "drop_target_min_s", "drop_target_max_s",
                "buildup_s", "pre_drop_volume_factor", "speed_ramp_s",
                "post_drop_volume_factor",
                "post_drop_speed_multiplier",
                "pre_drop_pulse_factor"):
        if payload.get(key) is not None:
            value = payload[key]
            if isinstance(value, bool) or not isinstance(
                    value, (int, float)) or not math.isfinite(value) \
                    or value < 0:
                raise ValueError(f"{key} must be a finite number >= 0")
            overrides[key] = float(value)
    if payload.get("drop_mode") is not None:
        if not isinstance(payload["drop_mode"], bool):
            raise ValueError("drop_mode must be true or false")
        overrides["drop_mode"] = payload["drop_mode"]
    if payload.get("drop_behaviour") is not None:
        if payload["drop_behaviour"] not in ("beat-drop", "gradual"):
            raise ValueError(
                "drop_behaviour must be beat-drop or gradual")
        overrides["drop_behaviour"] = payload["drop_behaviour"]
    if payload.get("volume_envelope") is not None:
        if not isinstance(payload["volume_envelope"], bool):
            raise ValueError("volume_envelope must be true or false")
        overrides["volume_envelope"] = payload["volume_envelope"]
    lo = overrides.get("drop_target_min_s",
                       current.get("drop_target_min_s", 11.0))
    hi = overrides.get("drop_target_max_s",
                       current.get("drop_target_max_s", 16.0))
    if lo is not None and hi is not None and float(lo) > float(hi):
        raise ValueError("drop_target_min_s must be <= drop_target_max_s")
    # Beat-drop rule (2026-12-24): pin volumes, floor ratio.
    overrides["pre_drop_volume_factor"] = 0.70
    overrides["post_drop_volume_factor"] = 1.0
    overrides["calm_volume_factor"] = 0.70
    overrides["chaos_volume_factor"] = 1.0
    mult = max(4.0, float(overrides.get(
        "post_drop_speed_multiplier",
        current.get("post_drop_speed_multiplier", 4.0) or 4.0)))
    overrides["post_drop_speed_multiplier"] = mult
    calm = float(overrides.get(
        "calm_multiplier", current.get("calm_multiplier", 0.65)))
    chaos = float(overrides.get(
        "chaos_multiplier", current.get("chaos_multiplier", 2.6)))
    overrides["calm_multiplier"] = calm
    overrides["chaos_multiplier"] = max(chaos, calm * mult)
    return overrides


def _current_music_block(root, entry):
    _, spec = load_spec(root, entry)
    if spec is None:
        raise ValueError("spec JSON missing or unreadable")
    return spec, dict(spec.get("music") or {})


def record_music_reroll(root, name):
    """Release old track, assign a different one, update everything."""
    if not name or not _NAME_RE.match(str(name)):
        raise ValueError(f"bad video name: {name!r}")
    with _LOCK:
        entries = load_entries(root)
        if name not in entries:
            raise ValueError(f"unknown video: {name}")
        spec, current = _current_music_block(root, entries[name])
        settings = music_int.load_music_settings(root)
        # Reuse is allowed, so any other stored track is an
        # alternative; only an empty pool needs a fetch batch first.
        status = music_int.pool_status(root)
        if status["stored_count"] < 1:
            music_int.ensure_tracks(root, 1, settings, MUSIC_FETCHER)
        track = music_int.reroll(root, name)
        if track is None:
            track = music_int.assign_for_videos(
                root, [name], settings, MUSIC_FETCHER,
                music_enabled=True,
                durations={name: spec.get("duration_seconds")}
                )[name]["track"]
        if track is None:
            raise ValueError(
                "no music track stored to re-roll to; fetch songs "
                "in the Music tab first (NCS signed-out allowance "
                "is 3/day)")
        # start_offset_s/segment are track-specific; never carry
        # them to a different song. Dropping them lets
        # make_music_block choose the new track's calm->chaos
        # segment. Drop settings themselves are kept.
        keep = {k: current[k] for k in (
            "sync_mode", "pulse_strength", "rotations_per_beat",
            "song_volume", "click_volume", "volume_envelope",
            "calm_volume_factor", "chaos_volume_factor", "drop_mode",
            "calm_multiplier", "chaos_multiplier",
            "drop_target_min_s", "drop_target_max_s",
            "drop_behaviour", "buildup_s", "pre_drop_volume_factor",
            "post_drop_volume_factor", "post_drop_speed_multiplier",
            "speed_ramp_s", "pre_drop_pulse_factor")
            if current.get(k) is not None}
        if not keep:
            keep = music_int._block_overrides(settings)
        block = music_int.make_music_block(
            track, duration_s=spec.get("duration_seconds"), **keep)
        changed = track["track_id"] != current.get("track_id")
        spec["music"] = block
        result = _save_spec(root, name, spec)
        fields = _sync_music_metadata(root, name, block)
        return {"name": name, "changed": changed,
                "music": fields["music"], "stale": result["stale"],
                "note": None if changed else
                "only one track in the pool; kept the same song"}


def record_music_toggle(root, name, payload):
    """Toggle music on/off for one video and/or save its settings."""
    if not name or not _NAME_RE.match(str(name)):
        raise ValueError(f"bad video name: {name!r}")
    if not isinstance(payload, dict):
        raise ValueError("payload must be an object")
    enabled = payload.get("enabled")
    if enabled is not None and not isinstance(enabled, bool):
        raise ValueError("enabled must be true or false")
    with _LOCK:
        entries = load_entries(root)
        if name not in entries:
            raise ValueError(f"unknown video: {name}")
        spec, current = _current_music_block(root, entries[name])
        settings = music_int.load_music_settings(root)
        overrides = _music_overrides_from(payload, current)
        want = bool(current.get("enabled")) if enabled is None else enabled
        if not want:
            music_int.release(root, name)
            block = music_int.disabled_block(settings)
            block.update(overrides)
            block["enabled"] = False
            spec["music"] = block
            result = _save_spec(root, name, spec)
            fields = _sync_music_metadata(
                root, name, block,
                reason="music turned off for this video")
            return {"name": name, "music": fields["music"],
                    "stale": result["stale"]}
        # Turning on (or saving settings while on).
        if current.get("enabled") and current.get("track_id"):
            block = dict(current)
            block.update(overrides)
            block["enabled"] = True
            block = music_int.music_config(block)
            # Segment scores must follow a manual offset/drop-target
            # change; recompute them for the saved offset. Turning
            # drop mode off clears the drop (pulse-only again).
            if block.get("drop_mode") is False:
                block["drop_time_s"] = None
            elif block.get("intensity_curve") and (
                    "start_offset_s" in overrides
                    or "drop_target_min_s" in overrides
                    or "drop_target_max_s" in overrides
                    or block.get("drop_time_s") is None):
                try:
                    refreshed = music_int.segment_for_block(
                        root, block,
                        duration_s=spec.get("duration_seconds"))
                    if "start_offset_s" in overrides:
                        # Keep the user's offset; take only scores/drop.
                        for key in ("drop_time_s", "calm_score",
                                    "chaos_score", "intensity_ratio",
                                    "segment_score", "segment_rank",
                                    "drop_confidence", "drop_novelty",
                                    "drop_bass_jump", "drop_onset_jump",
                                    "drop_buildup", "drop_downbeat",
                                    "bass_curve"):
                            block[key] = refreshed.get(key)
                    else:
                        block = refreshed
                except ValueError:
                    pass  # keep saved settings; segment stays as-is
        else:
            info = music_int.assign_for_videos(
                root, [name], settings, MUSIC_FETCHER,
                music_enabled=True,
                durations={name: spec.get("duration_seconds")})[name]
            if not info["enabled"]:
                spec["music"] = info["block"]
                _save_spec(root, name, spec)
                fields = _sync_music_metadata(
                    root, name, info["block"], reason=info["reason"])
                return {"name": name, "music": fields["music"],
                        "stale": False, "pending": True}
            block = dict(info["block"])
            # Offset 0 from the drawer means "auto" for a newly
            # assigned track; only an explicit offset > 0 overrides
            # the auto-chosen start offset in info["block"].
            if not overrides.get("start_offset_s"):
                overrides.pop("start_offset_s", None)
            block.update(overrides)
            block = music_int.music_config(block)
        spec["music"] = block
        result = _save_spec(root, name, spec)
        fields = _sync_music_metadata(root, name, block)
        return {"name": name, "music": fields["music"],
                "stale": result["stale"]}


def record_music_reroll_segment(root, name):
    """Same song, next-best calm->chaos segment; marks render stale."""
    if not name or not _NAME_RE.match(str(name)):
        raise ValueError(f"bad video name: {name!r}")
    with _LOCK:
        entries = load_entries(root)
        if name not in entries:
            raise ValueError(f"unknown video: {name}")
        spec, current = _current_music_block(root, entries[name])
        block = music_int.reroll_segment(
            root, name, current,
            duration_s=spec.get("duration_seconds"))
        spec["music"] = block
        result = _save_spec(root, name, spec)
        fields = _sync_music_metadata(root, name, block)
        return {"name": name, "music": fields["music"],
                "stale": result["stale"],
                "segment": {k: block.get(k) for k in (
                    "start_offset_s", "drop_time_s", "calm_score",
                    "chaos_score", "intensity_ratio", "segment_score")}}


def refresh_music_segments(root, jobs=None):
    """Upgrade awaiting-review/stale specs to calm->chaos segments.

    Also stamps volume-envelope defaults onto segmented specs that
    predate the envelope (explicit off is respected).

    Lazy dashboard action (Music tab button / endpoint): specs with
    music enabled but no segment yet get their track profiled and
    the best segment applied, marking any render stale, then a
    parallel re-render job is queued automatically for every video
    that was updated (and for already-segmented videos whose render
    is still stale, so a second click is not a no-op). Review
    decisions are never touched; uploaded and rejected videos are
    untouched. Returns {updated, skipped, errors, render_jobs,
    queued_renders, render_errors}.
    """
    updated, skipped, errors = [], [], []
    stale_skipped = []
    with _LOCK:
        entries = load_entries(root)
        for name, entry in sorted(entries.items()):
            decision = reg.ensure_review(entry)["decision"]
            uploaded = any(reg.has_receipt(entry.get(platform))
                           for platform in ("youtube", "instagram"))
            if uploaded or decision == "rejected" \
                    or entry.get("files_deleted"):
                continue
            if decision != "awaiting_review" \
                    and not render_is_stale(entry):
                continue
            try:
                spec, current = _current_music_block(root, entry)
            except ValueError:
                continue
            if not current.get("enabled") or not current.get("track_id"):
                continue
            if current.get("drop_time_s") is not None \
                    and current.get("intensity_curve"):
                if any(key not in current for key in (
                        "volume_envelope", "calm_volume_factor",
                        "chaos_volume_factor", "drop_behaviour",
                        "buildup_s", "pre_drop_volume_factor",
                        "speed_ramp_s")):
                    # Segmented spec predating the volume envelope:
                    # stamp the settings defaults, mark stale, and
                    # queue the re-render below like a segment
                    # upgrade. An explicit volume_envelope=false is
                    # present in the spec and respected (skipped).
                    settings = music_int.load_music_settings(root)
                    block = music_int.music_config(current)
                    block["volume_envelope"] = settings.get(
                        "music_volume_envelope", True) is not False
                    block["calm_volume_factor"] = float(settings.get(
                        "music_calm_volume_factor", 0.70))
                    block["chaos_volume_factor"] = float(settings.get(
                        "music_chaos_volume_factor", 1.0))
                    # Beat-drop defaults (explicit gradual respected:
                    # key present in spec means user chose it).
                    if "drop_behaviour" not in current:
                        block["drop_behaviour"] = settings.get(
                            "music_drop_behaviour", "beat-drop")
                    if "buildup_s" not in current:
                        block["buildup_s"] = float(settings.get(
                            "music_buildup_s", 4.0))
                    if "pre_drop_volume_factor" not in current:
                        block["pre_drop_volume_factor"] = float(
                            settings.get(
                                "music_pre_drop_volume_factor", 0.70))
                    if "speed_ramp_s" not in current:
                        block["speed_ramp_s"] = float(settings.get(
                            "music_speed_ramp_s", 0.35))
                    if "pre_drop_pulse_factor" not in current:
                        block["pre_drop_pulse_factor"] = float(
                            settings.get(
                                "music_pre_drop_pulse_factor", 0.25))
                    spec["music"] = block
                    _save_spec(root, name, spec)
                    _sync_music_metadata(root, name, block)
                    updated.append(name)
                    continue
                skipped.append(name)  # already has a segment
                if render_is_stale(entry):
                    stale_skipped.append(name)
                continue
            if current.get("drop_mode") is False and \
                    current.get("sync_mode") != "calm-chaos":
                skipped.append(name)  # Adarsh turned drop mode off
                continue
            try:
                block = music_int.segment_for_block(
                    root, current,
                    duration_s=spec.get("duration_seconds"))
            except ValueError as exc:
                errors.append({"name": name, "error": str(exc)})
                continue
            spec["music"] = block
            _save_spec(root, name, spec)
            _sync_music_metadata(root, name, block)
            updated.append(name)
    # Auto-queue re-renders (render pool runs up to 5 in parallel;
    # same-video dedupe in JobQueue prevents duplicates). Queue
    # outside _LOCK: submit() loads entries itself.
    render_jobs, render_errors, queued = [], [], []
    if jobs is not None:
        for name in updated + [n for n in stale_skipped
                               if n not in updated]:
            try:
                render_jobs.extend(jobs.submit("render", [name]))
                queued.append(name)
            except ValueError as exc:
                render_errors.append({"name": name, "error": str(exc)})
    return {"updated": updated, "skipped": skipped, "errors": errors,
            "render_jobs": render_jobs, "queued_renders": queued,
            "render_errors": render_errors}


def _intensity_svg(block, width=260, height=48):
    """Intensity + volume-envelope curves for the segment + drop.

    Shows the video window [start_offset, start_offset+30s]: solid
    = per-second intensity, dashed = volume gain factor (fraction
    of song_volume, scaled to the chaos factor), vertical line =
    drop. Server-rendered SVG, no JS needed.
    """
    curve = block.get("intensity_curve") or []
    if not curve:
        return ""
    offset = float(block.get("start_offset_s") or 0.0)
    window = 30.0
    points = []
    for i in range(61):
        t = window * i / 60.0
        song_t = offset + t
        idx = int(song_t)
        if idx >= len(curve):
            value = float(curve[-1])
        elif idx + 1 < len(curve):
            frac = song_t - idx
            value = float(curve[idx]) * (1 - frac) + float(curve[idx + 1]) * frac
        else:
            value = float(curve[idx])
        x = width * i / 60.0
        y = height - 3 - min(1.0, max(0.0, value)) * (height - 6)
        points.append(f"{x:.1f},{y:.1f}")
    # Volume-envelope overlay (dashed), same x scale.
    volume_points = []
    cfg = music_int.music_config(block)
    scale = max(1.0, float(cfg.get("chaos_volume_factor") or 1.0))
    for i in range(61):
        t = window * i / 60.0
        factor = music_int.volume_gain_factor(cfg, t) / scale
        x = width * i / 60.0
        y = height - 3 - min(1.0, max(0.0, factor)) * (height - 6)
        volume_points.append(f"{x:.1f},{y:.1f}")
    # Mover-speed overlay (dotted), normalised to chaos multiplier.
    speed_points = []
    speed_scale = max(0.1, float(cfg.get("chaos_multiplier") or 2.6))
    for i in range(61):
        t = window * i / 60.0
        factor = music_int.mover_section_multiplier(cfg, t) / speed_scale
        x = width * i / 60.0
        y = height - 3 - min(1.0, max(0.0, factor)) * (height - 6)
        speed_points.append(f"{x:.1f},{y:.1f}")
    volume_line = (
        f'<polyline points="{" ".join(volume_points)}" fill="none" '
        f'stroke="currentColor" stroke-width="1.5" '
        f'stroke-dasharray="4,2" opacity="0.65"/>'
        f'<polyline points="{" ".join(speed_points)}" fill="none" '
        f'stroke="currentColor" stroke-width="1.5" '
        f'stroke-dasharray="1,2" opacity="0.9"/>'
        f'<text x="{width - 150}" y="10" font-size="8" '
        f'fill="currentColor">— intensity · - - volume · · speed</text>')
    drop = block.get("drop_time_s")
    marker = ""
    if drop is not None and 0 <= float(drop) <= window:
        dx = width * float(drop) / window
        marker = (f'<line x1="{dx:.1f}" y1="0" x2="{dx:.1f}" '
                  f'y2="{height}" stroke="currentColor" '
                  f'stroke-width="1.5" stroke-dasharray="3,2"/>'
                  f'<text x="{min(dx + 3, width - 34):.1f}" y="10" '
                  f'font-size="9" fill="currentColor">'
                  f'drop {float(drop):.1f}s</text>')
    return (f'<svg class="music-curve" viewBox="0 0 {width} {height}" '
            f'width="100%" height="{height}" role="img" '
            f'aria-label="Music intensity, volume and mover speed '
            f'curves with drop marker">'
            f'<polyline points="{" ".join(points)}" fill="none" '
            f'stroke="currentColor" stroke-width="1.5"/>'
            f'{volume_line}{marker}</svg>')


def _segment_line(block):
    """One-line calm->chaos segment summary for drawer/track list."""
    if block.get("drop_time_s") is None:
        if block.get("drop_mode") is False:
            return "Drop mode off (beat pulse only)."
        return ("No calm→chaos segment yet — re-roll segment or use "
                "Apply segments in the Music tab.")
    def fmt(key, suffix=""):
        value = block.get(key)
        return "?" if value is None else f"{float(value):.2f}{suffix}"
    if block.get("volume_envelope") is False:
        volume = " · volume envelope off"
    else:
        calm_pct = round(100 * float(
            block.get("calm_volume_factor", 0.70)))
        chaos_pct = round(100 * float(
            block.get("chaos_volume_factor", 1.0)))
        pre_pct = round(100 * float(
            block.get("pre_drop_volume_factor", 0.70)))
        volume = (f" · volume {pre_pct}% pre-drop, build-up "
                  f"{pre_pct}%→{chaos_pct}% at drop, "
                  f"{chaos_pct}% post-drop · mover ≥4x at drop")
    conf = block.get("drop_confidence")
    conf_txt = (f" · drop confidence {float(conf):.2f}"
                if conf is not None else "")
    return (f"Calm→chaos segment: starts {fmt('start_offset_s', 's')} "
            f"into the song, drop at {fmt('drop_time_s', 's')} · "
            f"calm {fmt('calm_score')} → chaos {fmt('chaos_score')} "
            f"(ratio {fmt('intensity_ratio')}x, "
            f"score {fmt('segment_score')}){conf_txt}{volume}")


_LEDGER_CACHE = {}


def _ledger_track(root, track_id):
    """Track dict from music_pool/ledger.json (mtime-cached)."""
    path = Path(root) / "music_pool" / "ledger.json"
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return None
    cached = _LEDGER_CACHE.get(str(path))
    if not cached or cached[0] != mtime:
        try:
            ledger = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        cached = (mtime, {x.get("track_id"): x
                           for x in ledger.get("tracks", [])})
        _LEDGER_CACHE[str(path)] = cached
    return cached[1].get(track_id)


def _fmt_duration(seconds):
    try:
        total = int(round(float(seconds)))
    except (TypeError, ValueError):
        return ""
    return f"{total // 60}:{total % 60:02d}"


def _audio_preview_html(track_id, duration_s=None):
    label = _fmt_duration(duration_s)
    return (f'<span class="audio-preview">'
            f'<audio controls preload="metadata" '
            f'data-duration="{html.escape(str(duration_s or ""), quote=True)}" '
            f'src="/api/music/audio/{quote(str(track_id), safe=":")}"></audio>'
            + (f'<span class="muted audio-duration">{label}</span>'
               if label else "")
            + '</span>')


def _music_card_html(entry, root, spec):
    """Per-video drawer music card: track, segment, mode, re-rolls."""
    esc = html.escape
    block = (spec or {}).get("music") or {}
    reason = entry.get("music_reason") or (
        (entry.get("music") or {}).get("reason"))
    enabled = bool(block.get("enabled"))
    settings = music_int.load_music_settings(root)
    mode = block.get("sync_mode") or settings["music_sync_mode"]
    if mode == "pulse" and block.get("drop_mode", True) is not False:
        mode = "calm-chaos"  # legacy default, drop mode was on

    def num(key, default):
        value = block.get(key)
        return esc(str(default if value is None else value), quote=True)

    if enabled and block.get("track_id"):
        bpm = block.get("bpm")
        head = (f"<strong>{esc(str(block.get('title') or 'Untitled'))}</strong>"
                f" — {esc(str(block.get('artist') or 'Unknown artist'))}"
                f"<br><span class=\"muted\">"
                f"{esc(str(block.get('source') or ''))}"
                f"{' · ' + format(bpm, '.1f') + ' BPM' if bpm else ''}"
                f" · {esc(str(block['track_id']))}</span>")
        _trk = _ledger_track(root, block["track_id"]) or {}
        preview = _audio_preview_html(
            block["track_id"], _trk.get("duration_s"))
        credit = (f'<p class="muted music-credit">Caption credit:<br>'
                  f'{esc(str(block.get("credit_text") or ""))}</p>')
        _display_block = dict(block)
        if not _display_block.get("intensity_curve") and \
                _trk.get("intensity_curve"):
            _display_block["intensity_curve"] = _trk["intensity_curve"]
        segment = (f'<p class="music-segment">{esc(_segment_line(block))}</p>'
                   f'{_intensity_svg(_display_block)}')
    elif reason:
        head = f'<span class="chip warn">{esc(str(reason))}</span>'
        preview = credit = segment = ""
    else:
        head = '<span class="muted">No music assigned to this video.</span>'
        preview = credit = segment = ""
    mode_options = "".join(
        f'<option value="{m}"{" selected" if mode == m else ""}>{m}</option>'
        for m in ("calm-chaos", "pulse", "bpm", "splits"))
    drop_checked = (" checked" if block.get("drop_mode", True) is not False
                    else "")
    envelope_checked = (
        " checked" if block.get("volume_envelope", True) is not False
        else "")

    def pct(key, default):
        value = block.get(key)
        factor = default if value is None else float(value)
        return esc(f"{100 * factor:g}", quote=True)
    return f"""
      <details class="panel music-card" open>
        <summary>Music {'on' if enabled else 'off'}</summary>
        <p>{head}</p>
        {preview}
        {segment}
        {credit}
        <div class="form-grid">
          <label class="field">Sync mode
            <select class="music-sync-mode">{mode_options}</select></label>
          <label class="field">Pulse strength
            <input class="music-pulse" type="number" step="0.05" min="0" max="1.5"
              title="0-1.5; 0.8 = 1.8x on beat, 0.6x between beats"
              value="{num('pulse_strength', settings['music_pulse_strength'])}"></label>
          <label class="field">Song volume
            <input class="music-song-vol" type="number" step="any" min="0"
              value="{num('song_volume', settings['music_song_volume'])}"></label>
          <label class="field">Click volume
            <input class="music-click-vol" type="number" step="any" min="0"
              value="{num('click_volume', settings['music_click_volume'])}"></label>
          <label class="field">Start offset s
            <input class="music-offset" type="number" step="any" min="0"
              value="{num('start_offset_s', 0)}"></label>
          <label class="field">Rotations / beat (bpm mode)
            <input class="music-rot" type="number" step="any" min="0"
              value="{num('rotations_per_beat', settings['music_rotations_per_beat'])}"></label>
          <label class="field">Calm mover x (before drop)
            <input class="music-calm" type="number" step="0.05" min="0.1" max="2"
              title="Mover speed (sword/hammer/press/plunger/rotor) before the drop"
              value="{num('calm_multiplier', settings['music_calm_multiplier'])}"></label>
          <label class="field">Chaos mover x (after drop)
            <input class="music-chaos" type="number" step="0.05" min="0.1" max="3"
              title="Mover speed (sword/hammer/press/plunger/rotor) after the drop"
              value="{num('chaos_multiplier', settings['music_chaos_multiplier'])}"></label>
          <label class="field">Calm volume % (of song volume)
            <input class="music-calm-vol" type="number" step="1" min="0"
              title="Song volume before the drop, % of song volume"
              value="{pct('calm_volume_factor', settings['music_calm_volume_factor'])}"></label>
          <label class="field">Chaos volume % (of song volume)
            <input class="music-chaos-vol" type="number" step="1" min="0"
              title="Song volume after the drop, % of song volume"
              value="{pct('chaos_volume_factor', settings['music_chaos_volume_factor'])}"></label>
          <label class="field">Drop earliest s
            <input class="music-drop-min" type="number" step="any" min="0"
              value="{num('drop_target_min_s', settings['music_drop_target_min_s'])}"></label>
          <label class="field">Drop latest s
            <input class="music-drop-max" type="number" step="any" min="0"
              value="{num('drop_target_max_s', settings['music_drop_target_max_s'])}"></label>
          <label class="field">Drop behaviour
            <select class="music-drop-behaviour">
              <option value="beat-drop"{' selected' if block.get('drop_behaviour', settings.get('music_drop_behaviour', 'beat-drop')) == 'beat-drop' else ''}>beat-drop (flat calm, jump at drop)</option>
              <option value="gradual"{' selected' if block.get('drop_behaviour', settings.get('music_drop_behaviour', 'beat-drop')) == 'gradual' else ''}>gradual (old intensity scaling)</option>
            </select></label>
          <label class="field">Build-up s (volume rise before drop)
            <input class="music-buildup" type="number" step="any" min="0.1"
              value="{num('buildup_s', settings.get('music_buildup_s', 4.0))}"></label>
          <label class="field">Pre-drop volume % (just before drop)
            <input class="music-pre-drop-vol" type="number" step="1" min="0"
              value="{pct('pre_drop_volume_factor', settings.get('music_pre_drop_volume_factor', 0.70))}"></label>
          <label class="field">Speed ramp s (at drop)
            <input class="music-speed-ramp" type="number" step="any" min="0.05"
              value="{num('speed_ramp_s', settings.get('music_speed_ramp_s', 0.5))}"></label>
          <label class="field">Pre-drop pulse % (small before drop)
            <input class="music-pre-drop-pulse" type="number" step="1" min="0"
              value="{pct('pre_drop_pulse_factor', settings.get('music_pre_drop_pulse_factor', 0.25))}"></label>
        </div>
        <div class="actions">
          <label class="pick"><input type="checkbox" class="music-drop-mode"{drop_checked}>
            calm→chaos drop mode (mover speeds up at the drop)</label>
          <label class="pick"><input type="checkbox" class="music-volume-envelope"{envelope_checked}>
            volume envelope (music quiet in calm, full in chaos)</label>
        </div>
        <div class="actions">
          <button class="sm" data-music-reroll="1" type="button">Re-roll song</button>
          <button class="sm" data-music-reroll-segment="1" type="button">Re-roll segment</button>
          <button class="sm" data-music-toggle="1" type="button">
            {'Turn music off' if enabled else 'Turn music on'}</button>
          <button class="sm primary" data-music-save="1" type="button">Save music settings</button>
        </div>
        <p class="muted">Changing the song, segment or settings marks the
          render stale; re-render before uploading. Reuse is allowed:
          usage counts only when a video is uploaded.</p>
      </details>"""


def _music_status(root, jobs=None):
    """Pool status with applied segment scores for pending videos.

    The Music tab used to show a generic best-segment preview
    (settings drop targets, no video duration) while the drawer
    shows the segment actually applied to the pending video's spec
    (its duration/drop targets) — same song, different calm/chaos
    numbers (2026-12-23: 0.48/0.90 vs 0.51/0.93). For a track with
    pending videos the applied spec segment is canonical: expose it
    as applied_segments and as best_segment, so Music tab and
    drawer read the exact same computed values from the spec.
    """
    status = music_int.pool_status(root, jobs)
    try:
        entries = load_entries(root)
    except Exception:
        entries = {}
    for track in status.get("tracks", []):
        applied = []
        for name in track.get("assigned_videos") or []:
            entry = entries.get(name)
            if entry is None or entry.get("files_deleted"):
                continue
            if reg.ensure_review(entry)["decision"] == "rejected":
                continue
            if any(reg.has_receipt(entry.get(platform))
                   for platform in ("youtube", "instagram")):
                continue
            _, spec = load_spec(root, entry)
            block = (spec or {}).get("music") or {}
            if not block.get("enabled") \
                    or block.get("track_id") != track.get("track_id") \
                    or block.get("drop_time_s") is None:
                # Fall back to mirrored registry music fields.
                block = entry.get("music") or {}
                if not block.get("enabled") \
                        or block.get("track_id") != track.get("track_id") \
                        or block.get("drop_time_s") is None:
                    continue
            applied.append({
                "name": name,
                **{k: block.get(k) for k in (
                    "start_offset_s", "drop_time_s", "calm_score",
                    "chaos_score", "intensity_ratio", "segment_score")}})
        track["applied_segments"] = applied
        if applied:
            track["best_segment"] = {
                k: applied[0].get(k) for k in (
                    "start_offset_s", "drop_time_s", "calm_score",
                    "chaos_score", "intensity_ratio", "segment_score")}
            track["segment_source"] = "applied"
        else:
            track["segment_source"] = "preview"
    return status


def _music_section_html(root, jobs=None):
    """Music tab: 100 stored cap, upload counts, fetch/delete, tracks."""
    esc = html.escape
    status = _music_status(root, jobs)
    stored = status["stored_count"]
    pct = round(100 * stored / status["cap"]) if status["cap"] else 0
    rows = []
    for t in status["tracks"]:
        bpm = t.get("bpm")
        uploads = int(t.get("upload_count") or 0)
        pending = t.get("assigned_videos") or []
        segment = t.get("best_segment")
        if segment:
            applied = t.get("applied_segments") or []
            label = (f"applied segment for {applied[0]['name']}"
                     if applied else "best segment")
            seg_line = (
                f"{label}: offset {segment['start_offset_s']:.1f}s, "
                f"drop {segment['drop_time_s']:.1f}s, calm "
                f"{segment['calm_score']:.2f} → chaos "
                f"{segment['chaos_score']:.2f} "
                f"(ratio {segment['intensity_ratio']:.2f}x)")
        elif t.get("profile_ready"):
            seg_line = "profile ready, no segment found"
        else:
            seg_line = "intensity profile analysing in background…"
        rows.append(f"""
        <div class="music-track">
          <div class="music-track-head">
            <strong>{esc(str(t.get('title') or 'Untitled'))}</strong>
            <span class="muted">{esc(str(t.get('artist') or ''))}</span>
            <span class="chip">{esc(str(t.get('source') or ''))}</span>
            <span class="chip">{format(bpm, '.1f') + ' BPM' if bpm else 'BPM ?'}</span>
            <span class="chip {'ok' if uploads == 0 else 'warn'}">uploaded {uploads}x</span>
            {f'<span class="muted">pending: {esc(", ".join(pending))}</span>' if pending else ''}
            {f'<span class="muted">last uploaded {esc(str(t["last_uploaded_at"]))}</span>' if t.get('last_uploaded_at') else ''}
          </div>
          <p class="muted music-segment">{esc(seg_line)}</p>
          {''.join(
              f'<p class="muted music-segment">applied segment for '
              f'{esc(str(a["name"]))}: offset '
              f'{float(a["start_offset_s"] or 0):.1f}s, drop '
              f'{float(a["drop_time_s"] or 0):.1f}s, calm '
              f'{float(a["calm_score"] or 0):.2f} → chaos '
              f'{float(a["chaos_score"] or 0):.2f} (ratio '
              f'{float(a["intensity_ratio"] or 0):.2f}x)</p>'
              for a in (t.get("applied_segments") or [])[1:])}
          {_audio_preview_html(t['track_id'], t.get('duration_s'))}
          <p class="muted music-credit">{esc(str(t.get('credit_text') or ''))}</p>
        </div>""")
    fetch_state = status["fetch_state"]
    last_fetch = ""
    if fetch_state.get("last_fetch_attempt_at"):
        last_fetch = (
            f'<p class="muted">Last fetch attempt: '
            f'{esc(str(fetch_state["last_fetch_attempt_at"]))} · '
            f'yielded {esc(str(fetch_state.get("last_fetch_yield", 0)))}'
            f' track(s)</p>')
    cooldown = status["auto_fetch_cooldown"]
    cooldown_note = (
        f'<p class="error">Auto-fetch on cooldown until '
        f'{esc(str(cooldown["until"]))} (last fetch yielded 0). '
        'Manual Fetch is always allowed.</p>'
        if cooldown["active"] else "")
    fetch_disabled = "" if status["can_fetch"] else " disabled"
    delete_disabled = "" if status["used_on_upload"] else " disabled"
    return f"""
      <div id="view-music" class="view-panel">
        <div class="panel-card">
          <div class="panel-card-head"><h2>Music pool</h2>
          <span class="muted">{stored}/{status['cap']} stored ·
            {status['used_on_upload']} used on upload ·
            {status['never_uploaded']} never uploaded ·
            {status['total_uploads']} total uploads ·
            {status['assigned']} with pending videos</span></div>
          <div id="music-slots"><div class="music-cap-bar" role="img"
            aria-label="{stored} of {status['cap']} songs stored">
            <span style="width:{pct}%"></span></div></div>
          <p class="muted">Reuse is allowed: assignment and rendering
            never consume a song; usage counts only on upload.
            Fetching beyond {status['cap']} replaces an
            already-uploaded song (least recently uploaded first);
            never-uploaded songs are never replaced.</p>
          <p class="muted">{esc(status['ncs_allowance_note'])}</p>
          {cooldown_note}
          {last_fetch}
          <div class="actions">
            <button id="music-fetch-btn" class="primary" type="button"{fetch_disabled}>
              {esc(status['fetch_label'])}</button>
            <button id="music-refresh-segments-btn" type="button">
              Apply calm→chaos segments + re-render awaiting/stale videos</button>
            <button id="music-delete-used-btn" class="delete" type="button"{delete_disabled}>
              Delete used songs ({status['used_on_upload']})</button>
            <span id="music-status" class="status" role="status"></span>
          </div>
          <div id="music-fetch-log"></div>
        </div>
        <div class="panel-card">
          <div class="panel-card-head"><h2>Tracks</h2>
          <span class="muted">Preview, upload count, best segment and
            credit per song.</span></div>
          <div id="music-track-list">
            {''.join(rows) or '<p class="muted">No songs yet. Click Fetch songs to download the first batch (toward 100 stored).</p>'}
          </div>
        </div>
      </div>"""


# ------------------------------------------------- meme upload progress

def meme_upload_progress(entries) -> dict:
    """Live meme-video upload progress from registry receipts.

    Generic: counts every formation-...-meme-... entry and its
    YouTube/Instagram receipts, so the panel updates itself as the
    daily upload schedule marks videos uploaded. Nothing hardcoded
    except the schedule note in the panel copy.
    """
    values = entries.values() if isinstance(entries, dict) else entries
    memes = [e for e in values
             if re.search(r"-meme-", str(e.get("name") or ""))]
    out = {"total": len(memes)}
    for platform in ("youtube", "instagram"):
        uploaded = []
        for idx, entry in enumerate(memes):
            receipt = entry.get(platform) or {}
            if receipt.get("status") == "uploaded" or receipt.get("url"):
                uploaded.append((idx, entry))
        last = None
        if uploaded:
            # Timestamp first; registry order breaks ties (batch
            # receipts share one reconcile timestamp, YouTube
            # receipts may have none).
            last = max(uploaded, key=lambda pair: (
                str((pair[1].get(platform) or {}).get("uploaded_at")
                    or (pair[1].get("review") or {}).get("decided_at")
                    or ""),
                pair[0]))[1]
        out[platform] = {
            "uploaded": len(uploaded),
            "remaining": len(memes) - len(uploaded),
            "last_name": (last or {}).get("title") or (last or {}).get("name"),
            "last_url": ((last or {}).get(platform) or {}).get("url"),
            "last_at": ((last or {}).get(platform) or {}).get("uploaded_at"),
        }
    return out


def _meme_upload_progress_html(root, entries=None) -> str:
    if entries is None:
        entries = load_entries(root)
    prog = meme_upload_progress(entries)
    total = prog["total"]
    if not total:
        return ""
    esc = html.escape
    rows = []
    for platform, label in (("youtube", "YouTube"),
                            ("instagram", "Instagram")):
        d = prog[platform]
        pct = round(100 * d["uploaded"] / total) if total else 0
        last = ""
        if d["last_name"]:
            name = esc(str(d["last_name"]))
            if d["last_url"]:
                name = (f'<a href="{esc(str(d["last_url"]), quote=True)}" '
                        f'target="_blank" rel="noopener">{name}</a>')
            when = f' · {esc(str(d["last_at"])[:10])}' if d["last_at"] else ""
            last = f'<span class="muted">last: {name}{when}</span>'
        rows.append(f"""
          <div class="meme-progress-row">
            <strong>{label}</strong>
            <span class="meme-progress-count">{d['uploaded']}/{total} uploaded</span>
            <span class="muted">{d['remaining']} remaining</span>
            {last}
            <div class="meme-progress-bar" role="img"
              aria-label="{label} {d['uploaded']} of {total} uploaded">
              <span style="width:{pct}%"></span></div>
          </div>""")
    return f"""
        <div class="panel-card meme-progress-panel">
          <div class="panel-card-head"><h2>Meme video uploads</h2>
          <span class="muted">{total} meme videos · counts from registry receipts</span></div>
          {''.join(rows)}
          <p class="muted">Daily limits hit 2026-12-24. Next batch
            daily around 10am IST (schedule
            <code>meme-videos-daily-upload</code>), within YouTube and
            Instagram daily limits. Each upload is marked uploaded
            here from its registry receipt.</p>
        </div>"""


def _meme_images_section_html(root):
    """Meme Images tab: famous cat/dog meme library for formations."""
    esc = html.escape
    data = meme_int.list_images(root)
    counts = data["counts"]
    cards = []
    for img in data["images"]:
        if not img["exists"]:
            continue
        dims = (f"{img['width']}x{img['height']}"
                if img.get("width") and img.get("height") else "?")
        source = img.get("source_url") or ""
        source_html = (f'<a href="{esc(source, quote=True)}" '
                       f'target="_blank" rel="noopener">source</a>'
                       if source.startswith(("http://", "https://"))
                       else esc(source))
        cards.append(f"""
        <div class="meme-card" data-meme-card
             data-category="{esc(str(img['category']), quote=True)}"
             data-search="{esc((str(img['name']) + ' ' + str(img['category'])).lower(), quote=True)}">
          <img class="meme-thumb" loading="lazy"
               src="{esc(img['thumbnail_url'], quote=True)}"
               alt="{esc(str(img['name']), quote=True)}">
          <div class="meme-card-body">
            <strong>{esc(str(img['name']))}</strong>
            <div class="meme-meta">
              <span class="chip">{esc(str(img['category']))}</span>
              <span class="chip">{esc(dims)}</span>
              {source_html}
            </div>
            <p class="muted meme-fame">{esc(str(img.get('fame_note') or ''))}</p>
            <label class="meme-select"><input type="checkbox"
              data-meme-select="{esc(str(img['id']), quote=True)}">
              Select</label>
            <div class="actions meme-card-actions">
              <button class="primary meme-create" type="button"
                data-meme-create="{esc(str(img['id']), quote=True)}">Create video</button>
              <button class="delete meme-delete" type="button"
                data-meme-delete="{esc(str(img['id']), quote=True)}">Delete</button>
            </div>
          </div>
        </div>""")
    return f"""
      <div id="view-memes" class="view-panel">
        {_meme_upload_progress_html(root)}
        <div class="panel-card">
          <div class="panel-card-head"><h2>Meme Images</h2>
          <span class="muted" id="meme-counts">{counts.get('cat', 0)} cats \u00b7 {counts.get('dog', 0)} dogs \u00b7 {counts.get('other', 0)} other \u00b7 {data['total']} total</span></div>
          <p class="muted">Any image here becomes a bouncing-ball
            formation video: Create video makes the JSON and queues
            the render. Drop new images into
            <code>meme_images/cats</code>, <code>dogs</code> or
            <code>other</code> (any subfolder works) and reload, or
            add one below. Delete removes the image file.</p>
          <div class="actions meme-controls">
            <button type="button" id="meme-select-all">Select all visible</button>
            <button type="button" class="primary"
              id="meme-create-selected">Create selected videos</button>
            <span class="muted" id="meme-selected-count">0 selected</span>
          </div>
          <div class="actions meme-controls">
            <input type="file" id="meme-add-file" accept="image/*">
            <select id="meme-add-category">
              <option value="cat">cat</option>
              <option value="dog">dog</option>
              <option value="other" selected>other</option>
            </select>
            <button type="button" id="meme-add-btn">Add image</button>
          </div>
          <div class="actions meme-controls">
            <input type="search" id="meme-search"
              placeholder="Search meme images">
            <button type="button" class="meme-filter active"
              data-meme-filter="all">All</button>
            <button type="button" class="meme-filter"
              data-meme-filter="cat">Cats ({counts['cat']})</button>
            <button type="button" class="meme-filter"
              data-meme-filter="dog">Dogs ({counts['dog']})</button>
            <span id="meme-status" class="status" role="status"></span>
          </div>
          <div id="meme-grid" class="meme-grid">
            {''.join(cards) or '<p class="muted">No meme images yet.</p>'}
          </div>
        </div>
      </div>"""

# ------------------------------------------------------------------ page

PLATFORM_LABELS = {"youtube": "YouTube", "instagram": "Instagram"}


def _humanize(value):
    return str(value or "unknown").replace("_", " ")


def _fmt_date(value):
    if not value:
        return None
    text = str(value)
    return text[:10] if len(text) >= 10 else text


def _upload_status(entry, ig_ready=None):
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
            if status in ("unknown", "not_uploaded", "pending", None, ""):
                if platform == "instagram" and ig_ready is False:
                    text = "Instagram: blocked (Meta OAuth)"
                else:
                    text = f"{label}: not uploaded"
            elif status == "failed" and "uploadLimitExceeded" in str(p.get("error") or ""):
                text = f"{label}: daily upload limit reached, retry in 24h"
            else:
                text = f"{label}: {_humanize(status)}"
            parts.append(f'<span class="chip">{html.escape(text)}</span>')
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


def _primary_buttons(section, render_failed, ig_disabled, stale=False,
                     entry=None):
    if section == "awaiting_render":
        label = ("Re-render video" if stale else
                 "Retry render" if render_failed else "Render video")
        return (f'<button class="primary" data-job="render">{label}</button>')
    if section == "awaiting_review":
        return ('<button class="primary" data-job="upload_youtube">'
                'Approve + Upload YouTube</button> '
                '<button class="approve" data-act="approved">Approve</button> '
                '<button class="reject" data-act="rejected">Reject</button>')
    if section == "uploaded":
        yt = (entry or {}).get("youtube") or {}
        if yt.get("url"):
            return (f'<a class="primary btn" target="_blank" rel="noopener" '
                    f'href="{html.escape(yt["url"], quote=True)}">'
                    'View on YouTube</a>')
        return '<button class="primary" disabled>Uploaded</button>'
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
    mover_kind = (spec.get("simulation", {}).get("mover") or {}).get("kind", "radial_sweep")
    src = str(root / "src")
    if src not in sys.path:
        sys.path.insert(0, src)
    from sse.mechanics import mover_contract
    contract = mover_contract(mover_kind)
    for key, label, kind in PARAM_FIELDS:
        value = params.get(key)
        if key == "motion_profile" and not contract.supports_speed_profile:
            continue
        if key in {"mover_frequency_hz", "mover_stroke_px"} and value is None:
            continue
        if key in {"rivet_count", "dial_ticks", "blade_glow"} and value is None:
            continue
        if key.startswith("gear_") and value is None:
            continue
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
    speed = params.get("mover_speed_multiplier")
    label = f"Mover {speed}x" if speed is not None else "JSON ready"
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
    stale = render_is_stale(entry)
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
    _video_path = resolve_video_path(root, entry)
    _video_ok = bool(_video_path is not None and _video_path.is_file()
                     and _video_path.stat().st_size > 0)
    if _video_ok and not entry.get("files_deleted"):
        version = quote(str(
            render_state.get("rendered_at")
            or render_state.get("rendered_spec_sha256")
            or entry.get("rendered_spec_sha256") or "1"), safe="")
        media_inner = (f'<video controls preload="metadata" '
                       f'src="/video/{quote(name, safe="")}'
                       f'?v={version}"></video>')
    elif entry.get("files_deleted"):
        media_inner = ('<div class="placeholder" data-open-drawer="details">'
                       '<strong>Archived</strong>'
                       '<span class="muted">local files deleted</span></div>')
    elif entry.get("rendered_mp4"):
        media_inner = ('<div class="placeholder" data-open-drawer="details">'
                       '<strong>Video unavailable</strong>'
                       '<span class="muted">rendered file missing or '
                       'empty on disk; re-render to recreate it</span></div>')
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
    if stale:
        meta.append('<span class="chip warn">parameters changed '
                    'since render</span>')
    if entry.get("files_deleted"):
        meta.append('<span class="chip">files deleted</span>')
    if reg.has_receipt(entry.get("youtube")) and \
            not reg.has_receipt(entry.get("instagram")):
        meta.append('<span class="chip warn">Instagram pending</span>')
    if r.get("superseded"):
        meta.append('<span class="chip warn">superseded</span>')
    _mblock = (spec_obj or {}).get("music") or {}
    if _mblock.get("enabled") and _mblock.get("track_id"):
        _drop = _mblock.get("drop_time_s")
        meta.append(
            f'<span class="chip ok">music: '
            f'{esc(str(_mblock.get("title") or _mblock["track_id"]))}'
            f'{f" · drop {float(_drop):.0f}s" if _drop is not None else ""}'
            f'</span>')
    elif entry.get("music_reason"):
        meta.append('<span class="chip warn">music pending</span>')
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
    primary = _primary_buttons(section, render_failed, ig_disabled,
                               stale=stale, entry=entry)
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
            ('<button class="sm" disabled>YouTube uploaded</button>'
             if reg.has_receipt(entry.get("youtube")) else
             '<button class="sm" data-job="upload_youtube">Upload YouTube</button>'),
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
    if stale:
        render_error = ('<p class="error">Parameters changed since '
                        'render — preview is the old render. '
                        'Re-render before uploading.</p>')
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
                  'Cancel job</button>'
                  if latest["status"] in ("queued", "running")
                  else "")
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
      <div class="actions">{_upload_status(entry, ig_ready)}</div>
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
        <div class="actions">{_upload_status(entry, ig_ready)}</div>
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
        {_music_card_html(entry, root, spec_obj)}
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
        if _video_ok and not entry.get("files_deleted")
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
      <div class="card-meta-line">{_upload_status(entry, ig_ready)}</div>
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
    assets = asset_catalog(root)
    seed_name = seed_entry_name(root, entries)
    mutation_by_asset = {}
    if seed_name and seed_name in entries:
        _, seed_spec = load_spec(root, entries[seed_name])
        if seed_spec is not None:
            sys.path.insert(0, str(root))
            from batch_videos.variants import _catalog
            for asset in assets:
                asset_spec = copy.deepcopy(seed_spec)
                try:
                    _apply_asset_to_spec(root, asset_spec, asset["asset_id"])
                    mutation_by_asset[asset["asset_id"]] = {
                        mutation.slug: (mutation.title_hook, mutation.description)
                        for mutation in _catalog(asset_spec)}
                except (ValueError, KeyError, TypeError):
                    mutation_by_asset[asset["asset_id"]] = {}
    mutation_union = {}
    for catalog in mutation_by_asset.values():
        mutation_union.update(catalog)
    mutation_asset_ids = {
        slug: [asset_id for asset_id, catalog in mutation_by_asset.items()
               if slug in catalog]
        for slug in mutation_union}
    if not assets:
        mutation_union = {
            slug: (slug.replace("sword", "mover"), description)
            for slug, description in all_mutations(root, entries)}
    seed_options = "".join(
        f'<option value="{html.escape(e["name"], quote=True)}"'
        f'{" selected" if e["name"] == seed_name else ""}>'
        f'{html.escape(e["name"])}</option>'
        for e in sorted_entries(entries) if e.get("spec_path"))
    mutation_checks = "".join(
        f'<label class="pick mutation-pick" '
        f'data-assets="{html.escape(",".join(mutation_asset_ids.get(slug, [])), quote=True)}">'
        f'<input type="checkbox" class="create-mutation" '
        f'value="{html.escape(slug, quote=True)}"> '
        f'<span><strong>{html.escape(details[0])}</strong> '
        f'<span class="muted">{html.escape(details[1])}</span></span></label>'
        for slug, details in mutation_union.items()) or (
        '<p class="muted">No mutation catalog yet (no readable spec '
        'JSON). Plain count still works via runner plan.</p>')
    picker_assets = asset_picker_items(root)
    chosen_asset = default_asset_id(picker_assets)

    def _human(value):
        return re.sub(r"[_-]+", " ", str(value or "")).strip()

    def _asset_card(a):
        asset_id = html.escape(a["asset_id"], quote=True)
        name = html.escape(a["name"])
        description = html.escape(a["description"])
        reference = a["reference"]
        reference_html = ""
        if reference and re.match(r"https?://", reference):
            reference_html = (
                f'<a class="asset-reference" '
                f'href="{html.escape(reference, quote=True)}" '
                f'target="_blank" rel="noopener noreferrer" '
                f'title="Open reference">Reference &#8599;</a>')
        trash = ('<svg viewBox="0 0 24 24" fill="none" '
                 'stroke="currentColor" stroke-width="2" aria-hidden="true">'
                 '<path d="M3 6h18M8 6V4h8v2m1 0-1 14H8L7 6"/>'
                 '<path d="M10 11v6M14 11v6"/></svg>')
        delete_btn = (
            f'<button type="button" class="asset-delete" '
            f'data-delete-asset="{asset_id}" '
            f'data-icon="{html.escape(trash, quote=True)}" '
            f'aria-label="Delete {name}" title="Delete asset">'
            f'{trash}</button>'
            f'<button type="button" class="asset-duplicate" '
            f'data-duplicate-asset="{asset_id}" '
            f'data-asset-name="{name}" '
            f'aria-label="Duplicate {name}" title="Duplicate asset">'
            f'&#10697;</button>')
        kind = "core" if a["core"] else "reference"
        kind_label = "Core" if a["core"] else "Reference"
        mechanic = _human(a["mechanic"])
        chips = []
        if mechanic and mechanic != "binding missing":
            chips.append(
                f'<span class="asset-chip mechanic">'
                f'{html.escape(mechanic.title())}</span>')
        seen = {mechanic.lower()}
        for tag in a["tags"]:
            label = _human(tag)
            if not label or label.lower() in seen \
                    or label.lower() in ("format a", "format-a"):
                continue
            seen.add(label.lower())
            chips.append(
                f'<span class="asset-chip">{html.escape(label)}</span>')
            if len(chips) >= 4:
                break
        search_text = html.escape(" ".join([
            a["name"], a["description"], a["main_asset"], mechanic,
            " ".join(a["tags"]), kind_label]).lower(), quote=True)
        use_label = (f'{a["in_use"]} in use' if a["in_use"]
                     else "Unused")
        # Delete/reference sit outside the radio label so clicking
        # them never selects the asset. Card click selects via JS.
        return (
            f'<div class="asset-choice" data-asset-card="{asset_id}" '
            f'data-asset-kind="{kind}" data-search="{search_text}">'
            f'{delete_btn}'
            f'<label class="asset-choice-main">'
            f'<input type="radio" name="create-asset" class="create-asset" '
            f'value="{asset_id}"'
            f'{" checked" if a["asset_id"] == chosen_asset else ""}>'
            f'<span class="asset-thumb">'
            f'<img src="/asset-preview/{quote(a["asset_id"])}/opening_scene.png" '
            f'alt="{name} preview" loading="lazy">'
            f'<span class="asset-selected-check" aria-hidden="true">'
            f'&#10003;</span></span>'
            f'<span class="asset-copy"><strong title="{name}">{name}</strong>'
            f'<span class="asset-desc" title="{description}">'
            f'{description}</span>'
            f'<span class="asset-chips">{"".join(chips)}</span>'
            f'</span></label>'
            f'<div class="asset-foot">'
            f'<span class="asset-use">{use_label}</span>'
            f'<span aria-hidden="true">&middot;</span>'
            f'<span class="asset-kind">{kind_label}</span>'
            f'{reference_html}</div></div>')

    asset_cards = "".join(_asset_card(a) for a in picker_assets) or (
        '<p class="muted">No registered visual assets found. Duplicate or register an asset above.</p>')
    if picker_assets:
        asset_cards += (
            '<div class="asset-empty" id="asset-empty" hidden>'
            'No assets match this search.</div>')
    unregistered = unregistered_assets(root)
    duplicate_options = "".join(
        f'<option value="{html.escape(a["asset_id"], quote=True)}">'
        f'{html.escape(a["name"])}</option>' for a in picker_assets)
    register_options = "".join(
        f'<option value="{html.escape(u["folder"], quote=True)}">'
        f'{html.escape(u["name"])} ({html.escape(u["folder"])})</option>'
        for u in unregistered)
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
            bulk = ('<button class="sm primary" type="button" data-bulk-job="render">Render all</button> '
                    '<button class="sm" type="button" data-bulk-job-selected="render">'
                    'Render selected</button>')
        if key == "awaiting_review":
            bulk = ('<button class="sm approve" type="button" data-bulk-decide="approved">'
                    'Approve selected</button> '
                    '<button class="sm reject" type="button" data-bulk-decide="rejected">'
                    'Reject selected</button>')
        if key == "uploaded":
            bulk = ('<button class="sm" type="button" data-bulk-job-selected="cleanup">'
                    'Cleanup selected</button>')
        if key == "rejected":
            bulk = ('<button class="sm delete" type="button" id="delete-rejected-section">'
                    'Delete selected</button>')
        if key == "approved_upload":
            bulk = ('<button class="sm primary" type="button" data-bulk-job="upload_youtube">'
                    'Upload all to YouTube</button> '
                    '<button class="sm" type="button" data-bulk-job-selected="upload_youtube">'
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
</style></head><body data-view="pipeline">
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
      <button class="nav-item" data-view="music" type="button">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/></svg>
        <span>Music</span>
        <span class="nav-badge" id="nav-music-count">{stats["music_pool_remaining"]}</span>
      </button>
      <button class="nav-item" data-view="memes" type="button">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="8.5" cy="8.5" r="1.5"/><polyline points="21 15 16 10 5 21"/></svg>
        <span>Meme Images</span>
        <span class="nav-badge" id="nav-memes-count">{meme_int.list_images(root)["total"]}</span>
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
          <button class="kpi-card" data-kpi-filter="music" type="button">
            <span class="kpi-label">Music pool</span>
            <span class="kpi-value accent">{stats["music_pool_remaining"]}</span>
            <span class="kpi-sub">songs stored (reuse ok) · {stats["music_stored"]}/{stats["music_cap"]} · {stats["music_used"]} used on upload</span>
          </button>
          <button class="kpi-card" data-kpi-filter="settings" type="button">
            <span class="kpi-label">Instagram</span>
            <span class="kpi-value {'ok' if ig_ready else 'warn'}">{'Ready' if ig_ready else 'Blocked'}</span>
            <span class="kpi-sub">{'OAuth profile found' if ig_ready else 'Meta OAuth pending'}</span>
          </button>
        </div>

        {_meme_upload_progress_html(root, entries)}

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

{_music_section_html(root, jobs_list)}

{_meme_images_section_html(root)}

      <div id="view-create" class="view-panel">
        <div class="panel-card">
          <div class="panel-card-head"><h2>Create new JSONs</h2>
          <span class="muted">JSONs only. Nothing renders or uploads.</span></div>
          <div class="form-grid create-form-grid">
            <label class="field">How many JSONs (1-50)
              <input id="create-count" type="number" min="1" max="50" step="1" value="3"></label>
            <label class="field">Batch date
              <input id="create-date" type="date"></label>
            <label class="field">Seed video
              <select id="create-seed">{seed_options}</select></label>
          </div>
          <h3>Visual asset</h3>
          <p class="muted asset-intro">Choose the visual theme for every JSON in this batch.</p>
          <div class="asset-toolbar">
            <input id="asset-search" class="asset-search" type="search"
              placeholder="Search assets" aria-label="Search assets">
            <div class="asset-filter" role="group" aria-label="Filter assets">
              <button type="button" class="active" data-asset-filter="all">All</button>
              <button type="button" data-asset-filter="core">Core</button>
              <button type="button" data-asset-filter="reference">Reference</button>
            </div>
            <span class="asset-count" id="asset-count" role="status"></span>
          </div>
          <div class="asset-add-panel">
            <div class="asset-add-box">
              <strong>Add asset: duplicate existing</strong>
              <select id="asset-duplicate-source" aria-label="Source asset">{duplicate_options}</select>
              <input id="asset-duplicate-name" type="text" placeholder="New asset name">
              <input id="asset-duplicate-id" type="text" placeholder="New id (optional, slug)">
              <button type="button" id="asset-duplicate-btn">Duplicate asset</button>
            </div>
            <div class="asset-add-box">
              <strong>Add asset: register theme folder</strong>
              <select id="asset-register-folder" aria-label="Unregistered theme folder">{register_options}</select>
              <input id="asset-register-folder-name" type="text" placeholder="or folder name in assets/themes">
              <input id="asset-register-name" type="text" placeholder="Display name (optional)">
              <input id="asset-register-id" type="text" placeholder="Asset id (optional, slug)">
              <button type="button" id="asset-register-btn">Register folder</button>
            </div>
            <span id="asset-add-status" class="status" role="status"></span>
          </div>
          <div class="asset-grid" id="asset-grid">{asset_cards}</div>
          <p class="muted">Count is always the total created.
            Mutations are a pool to cycle through in order; none
            selected uses the full catalog. Needs that many unassigned
            Ready caption stories (currently {ready_stories_count}
            Ready in the bank).</p>
          <h3>Mutations to use (optional pool)</h3>
          <div class="mutation-grid">{mutation_checks}</div>
          <label class="pick"><input type="checkbox" id="create-combine">
            <span><strong>Combine selected mutations into each JSON</strong>
            <span class="muted">Off: one mutation per JSON, cycling.
            On: every JSON gets all selected mutations together.</span>
            </span></label>
          <label class="pick"><input type="checkbox" id="create-music"{' checked' if settings["music_enabled_default"] else ''}>
            <span><strong>Assign music to each JSON</strong>
            <span class="muted">One random pool song per video; auto-fetches
            first if the pool is empty ({stats["music_stored"]}/{stats["music_cap"]}
            stored, reuse allowed, usage counts only on upload). Each video
            gets a calm→chaos segment. Videos that get no song
            are created music-off with the reason shown.</span></span></label>
          <div class="form-grid">
            <label class="field">Formation shape (Formation Drop Disc)
              <select id="create-formation-shape">
                <option value="">asset default (ring)</option>
                <option value="ring">ring</option><option value="heart">heart</option>
                <option value="star">star</option><option value="circle">circle</option>
                <option value="triangle">triangle</option><option value="square">square</option>
                <option value="diamond">diamond</option><option value="line">line</option>
                <option value="spiral">spiral</option><option value="text">text / letter</option>
                <option value="image">image / meme</option>
              </select></label>
            <label class="field">Formation text (for text shape)
              <input id="create-formation-text" type="text" maxlength="12" placeholder="A"></label>
            <label class="field">Formation image path (for image shape)
              <input id="create-formation-image" type="text" placeholder="assets/themes/formation-drop-disc/meme_sources/nyan-cat-source.webp"></label>
            <label class="field">Formation grid columns
              <input id="create-formation-grid-columns" type="number" min="8" max="160" step="1" placeholder="63"></label>
            <label class="field">Formation quantize colours
              <input id="create-formation-quantize-colors" type="number" min="2" max="32" step="1" placeholder="14"></label>
            <label class="field">Formation background threshold
              <input id="create-formation-background-threshold" type="number" min="0" max="255" step="1" placeholder="35"></label>
            <label class="field">Formation reform at (seconds)
              <input id="create-formation-reform" type="number" min="5" max="44" step="1" placeholder="20"></label>
          </div>
          <p id="create-preview" class="muted" role="status"></p>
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
          <h3>Parallel jobs</h3>
          <p class="muted">Applies immediately on Save — no restart
            needed. Renders run in parallel up to this many at
            once (1-8, default 5). Uploads always run one by one.
            Bulk Render all queues every selected video; the pool
            starts them as slots free up.</p>
          <div class="form-grid">
            <label class="field">Renders at a time
              <input id="set-render-concurrency" type="number" step="1"
                min="1" max="8" value="{settings['render_concurrency']}"></label>
          </div>
          <h3>Music defaults</h3>
          <p class="muted">Applied to every new JSON. NCS allowance:
            3 downloads/day signed out, 20/day signed in; a fetch of 10
            signed out usually lands about 3.</p>
          <div class="form-grid">
            <label class="field">Sync mode
              <select id="set-music-mode">
                {''.join(f'<option value="{v}"{" selected" if settings["music_sync_mode"] == v else ""}>{v}</option>' for v in ("calm-chaos", "pulse", "bpm", "splits"))}
              </select></label>
            <label class="field">Pulse strength
              <input id="set-music-pulse" type="number" step="0.05" min="0" max="1.5" title="0-1.5; 0.8 = 1.8x on beat, 0.6x between beats" value="{settings['music_pulse_strength']}"></label>
            <label class="field">Song volume
              <input id="set-music-song-vol" type="number" step="any" min="0" value="{settings['music_song_volume']}"></label>
            <label class="field">Click volume
              <input id="set-music-click-vol" type="number" step="any" min="0" value="{settings['music_click_volume']}"></label>
            <label class="field">Rotations / beat (bpm mode)
              <input id="set-music-rot" type="number" step="any" min="0" value="{settings['music_rotations_per_beat']}"></label>
            <label class="field">Genre filter (comma separated, blank = all wanted)
              <input id="set-music-genres" type="text" placeholder="house, phonk, dubstep"
                value="{html.escape(', '.join(settings['music_genres']), quote=True)}"></label>
            <label class="field">Calm mover x (before drop)
              <input id="set-music-calm" type="number" step="0.05" min="0.1" max="2" title="Mover speed (sword/hammer/press/plunger/rotor) before the drop" value="{settings['music_calm_multiplier']}"></label>
            <label class="field">Chaos mover x (after drop)
              <input id="set-music-chaos" type="number" step="0.05" min="0.1" max="10" title="Mover speed (sword/hammer/press/plunger/rotor) after the drop" value="{settings['music_chaos_multiplier']}"></label>
            <label class="field">Calm volume % (of song volume)
              <input id="set-music-calm-vol" type="number" step="1" min="0" value="{100 * settings['music_calm_volume_factor']:g}"></label>
            <label class="field">Chaos volume % (of song volume)
              <input id="set-music-chaos-vol" type="number" step="1" min="0" value="{100 * settings['music_chaos_volume_factor']:g}"></label>
            <label class="field">Drop earliest s into video
              <input id="set-music-drop-min" type="number" step="any" min="0" value="{settings['music_drop_target_min_s']}"></label>
            <label class="field">Drop latest s into video
              <input id="set-music-drop-max" type="number" step="any" min="0" value="{settings['music_drop_target_max_s']}"></label>
            <label class="field">Drop behaviour
              <select id="set-music-drop-behaviour">
                <option value="beat-drop"{' selected' if settings.get('music_drop_behaviour', 'beat-drop') == 'beat-drop' else ''}>beat-drop (flat calm, jump at drop)</option>
                <option value="gradual"{' selected' if settings.get('music_drop_behaviour', 'beat-drop') == 'gradual' else ''}>gradual (old intensity scaling)</option>
              </select></label>
            <label class="field">Build-up s (volume rise before drop)
              <input id="set-music-buildup" type="number" step="any" min="0.1" value="{settings.get('music_buildup_s', 4.0)}"></label>
            <label class="field">Pre-drop volume % (just before drop)
              <input id="set-music-pre-drop-vol" type="number" step="1" min="0" value="{100 * settings.get('music_pre_drop_volume_factor', 0.70):g}"></label>
            <label class="field">Speed ramp s (at drop)
              <input id="set-music-speed-ramp" type="number" step="any" min="0.05" value="{settings.get('music_speed_ramp_s', 0.5)}"></label>
            <label class="field">Pre-drop pulse % (small before drop)
              <input id="set-music-pre-drop-pulse" type="number" step="1" min="0" value="{100 * settings.get('music_pre_drop_pulse_factor', 0.25):g}"></label>
          </div>
          <div class="actions">
            <label class="pick"><input type="checkbox" id="set-music-default"{' checked' if settings["music_enabled_default"] else ''}> music on by default for new JSONs</label>
            <label class="pick"><input type="checkbox" id="set-music-drop-mode"{' checked' if settings["music_drop_mode"] else ''}> calm→chaos drop mode (quiet start, drop at 11-16s, mover speeds up)</label>
            <label class="pick"><input type="checkbox" id="set-music-volume-envelope"{' checked' if settings["music_volume_envelope"] else ''}> volume envelope (music volume rises with the mover: calm % → chaos %)</label>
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
                # Active pool empty -> auto-fetch 10 as a job
                # (cooldown-guarded; manual Fetch always allowed).
                try:
                    jobs.submit_music_fetch(auto=True)
                except Exception:
                    pass
                self._send(200, render_page(root, jobs.status()).encode(),
                           "text/html; charset=utf-8")
            elif parsed.path == "/api/meme-images":
                self._json(200, meme_int.list_images(root))
            elif parsed.path.startswith("/api/meme-images/thumb/"):
                self._serve_meme_thumb(unquote(
                    parsed.path[len("/api/meme-images/thumb/"):]))
            elif parsed.path == "/api/music/status":
                self._json(200, _music_status(root, jobs.status()))
            elif parsed.path == "/api/music/settings":
                self._json(200, {"settings": {
                    k: load_settings(root)[k]
                    for k in music_int.DEFAULT_MUSIC_SETTINGS}})
            elif parsed.path.startswith("/api/music/audio/"):
                self._serve_music_audio(unquote(
                    parsed.path[len("/api/music/audio/"):]))
            elif parsed.path.startswith("/video/"):
                self._serve_video(unquote(parsed.path[len("/video/"):]))
            elif parsed.path.startswith("/asset-preview/"):
                self._serve_asset_preview(parsed.path)
            elif parsed.path == "/api/assets":
                items = asset_picker_items(root)
                self._json(200, {"assets": items,
                                 "unregistered": unregistered_assets(root),
                                 "default_asset_id":
                                     default_asset_id(items)})
            elif parsed.path == "/api/jobs":
                self._json(200, {"jobs": jobs.status(),
                                 "pools": jobs.pool_info()})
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

        def _serve_asset_preview(self, path):
            parts = [unquote(part) for part in path.split("/") if part]
            if len(parts) != 3 or parts[0] != "asset-preview":
                self._json(404, {"error": "unknown asset preview"})
                return
            asset = next((item for item in asset_catalog(root)
                          if item.get("asset_id") == parts[1]), None)
            if asset is None or parts[2] not in {
                    "opening_scene.png", "asset_sheet.png",
                    "representative_composition.png"}:
                self._json(404, {"error": "unknown asset preview"})
                return
            try:
                folder = _resolve_asset_dir(root, asset)
            except AssetDeleteError:
                self._json(404, {"error": "unknown asset preview"})
                return
            candidate = (folder / "prototypes" / parts[2]).resolve()
            expected = (folder / "prototypes").resolve()
            if expected not in candidate.parents or not candidate.is_file():
                # Preview fallback: generated placeholder, never broken img.
                label = html.escape(str(asset.get("name") or parts[1]))
                initial = html.escape(label[:1].upper() or "A")
                svg = (
                    '<svg xmlns="http://www.w3.org/2000/svg" '
                    'viewBox="0 0 360 640"><rect width="360" height="640" '
                    'fill="#101820"/><circle cx="180" cy="300" r="120" '
                    'fill="none" stroke="#39c2d7" stroke-width="10"/>'
                    f'<text x="180" y="330" font-size="90" fill="#fff" '
                    f'text-anchor="middle" font-family="sans-serif">'
                    f'{initial}</text><text x="180" y="480" font-size="24" '
                    f'fill="#cbd5e1" text-anchor="middle" '
                    f'font-family="sans-serif">{label}</text></svg>')
                self._send(200, svg.encode(), "image/svg+xml")
                return
            self._send(200, candidate.read_bytes(), "image/png")


        def _serve_meme_thumb(self, image_id):
            path = meme_int.resolve_thumbnail(root, image_id)
            if path is None:
                self._json(404, {"error": "unknown meme image"})
                return
            ctype = mimetypes.guess_type(path.name)[0] or "image/jpeg"
            self._send(200, path.read_bytes(), ctype,
                       {"Cache-Control": "no-cache"})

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
            # Re-render overwrites the same path; never serve a cached
            # old MP4 after physics changes.
            self.send_header("Cache-Control",
                             "no-cache, no-store, must-revalidate")
            self.send_header("Pragma", "no-cache")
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

        def _serve_music_audio(self, track_id):
            path = music_int.resolve_audio_path(root, track_id)
            if path is None:
                self._json(404, {"error": "unknown or unservable track"})
                return
            size = path.stat().st_size
            ctype = mimetypes.guess_type(path.name)[0] or "audio/mpeg"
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
            self.send_header("Cache-Control", "no-cache")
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
                                   "/api/music/fetch",
                                   "/api/music/reroll",
                                   "/api/music/reroll-segment",
                                   "/api/music/refresh-segments",
                                   "/api/music/toggle",
                                   "/api/music/settings",
                                   "/api/music/delete-used",
                                   "/api/assets/delete",
                                   "/api/meme-images/delete",
                                   "/api/meme-images/create-video",
                                   "/api/meme-images/add",
                                   "/api/assets/add",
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
                    if not names:
                        self._json(400, {"error": "no videos selected"})
                        return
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
                    if not names:
                        self._json(400, {"error": "no videos selected"})
                        return
                    created, errors = jobs.submit_many(
                        data.get("action"), names,
                        data.get("options") or {})
                    if not created and errors:
                        self._json(400, {"error": errors[0]["error"],
                                         "errors": errors})
                        return
                    self._json(202, {"ok": True, "jobs": created,
                                     "errors": errors})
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
                    saved = save_settings(root, data)
                    jobs.set_render_concurrency(
                        saved["render_concurrency"])
                    self._json(200, {"ok": True, "settings": saved})
                elif parsed.path == "/api/assets/delete":
                    # Adarsh's button only; confirm + path/in-use
                    # in-use guards all live in delete_asset.
                    result = delete_asset(root, data.get("asset_id"),
                                          data.get("confirm"))
                    self._json(200, {"ok": True, **result})
                elif parsed.path == "/api/assets/add":
                    result = add_asset(root, data)
                    self._json(200, {"ok": True, **result})
                elif parsed.path == "/api/create-jsons":
                    result = record_create_jsons(root, jobs, data)
                    self._json(200,
                               {"ok": True, **result})
                elif parsed.path == "/api/music/fetch":
                    count = data.get("count", 10)
                    job = jobs.submit_music_fetch(auto=False, count=count)
                    self._json(202, {"ok": True, "job": job,
                                     "music": music_int.pool_status(
                                         root, jobs.status())})
                elif parsed.path == "/api/music/reroll":
                    result = record_music_reroll(root, data.get("name"))
                    self._json(200, {"ok": True, **result})
                elif parsed.path == "/api/music/reroll-segment":
                    result = record_music_reroll_segment(
                        root, data.get("name"))
                    self._json(200, {"ok": True, **result})
                elif parsed.path == "/api/music/refresh-segments":
                    result = refresh_music_segments(root, jobs)
                    self._json(200, {"ok": True, **result})
                elif parsed.path == "/api/music/toggle":
                    result = record_music_toggle(
                        root, data.get("name"), data)
                    self._json(200, {"ok": True, **result})
                elif parsed.path == "/api/music/settings":
                    unknown = set(data) - set(
                        music_int.DEFAULT_MUSIC_SETTINGS)
                    if unknown:
                        raise ValueError(
                            f"unknown music settings: {sorted(unknown)}")
                    saved = save_settings(root, data)
                    self._json(200, {"ok": True, "settings": {
                        k: saved[k]
                        for k in music_int.DEFAULT_MUSIC_SETTINGS}})
                elif parsed.path == "/api/music/delete-used":
                    # Adarsh's button only; confirm is mandatory.
                    result = music_int.delete_used(
                        root, confirm=data.get("confirm") is True)
                    self._json(200, {"ok": True, **result,
                                     "music": music_int.pool_status(
                                         root, jobs.status())})
                elif parsed.path == "/api/meme-images/create-video":
                    result = record_create_meme_videos(root, jobs, data)
                    if not result["created"] and result["errors"]:
                        self._json(400, {
                            "error": result["errors"][0]["error"],
                            "errors": result["errors"]})
                        return
                    self._json(202, {"ok": True, **result})
                elif parsed.path == "/api/meme-images/add":
                    import base64 as _b64
                    raw_b64 = str(data.get("data_base64") or "")
                    try:
                        blob = _b64.b64decode(raw_b64, validate=True)
                    except Exception:
                        raise ValueError("bad image upload data")
                    result = meme_int.add_image(
                        root, data.get("filename") or "image.png",
                        blob, category=data.get("category") or "other",
                        name=data.get("name") or "")
                    self._json(200, {"ok": True, **result})
                elif parsed.path == "/api/meme-images/delete":
                    # Adarsh's button only; confirm is mandatory.
                    result = meme_int.delete_image(
                        root, data.get("id"),
                        confirm=data.get("confirm") is True)
                    self._json(200, {"ok": True, **result})
                elif parsed.path == "/api/mark-seed":
                    result = record_mark_seed(root, data.get("name"))
                    self._json(200, {"ok": True, **result})
            except AssetDeleteError as exc:
                self._json(exc.status,
                           {"error": str(exc), **exc.extra})
            except ValueError as exc:
                self._json(400, {"error": str(exc)})
            except OSError as exc:
                self._json(500, {"error": f"filesystem error: {exc}"})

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


def _reload_source_files(root: Path) -> list[Path]:
    """Python files that affect the control panel or its APIs."""
    paths = [root / name for name in (
        "review_server.py", "review_ui.py", "registry.py", "review.py",
        "file_locking.py", "music_integration.py", "music_pool.py",
        "meme_images.py")]
    for folder in (root / "src" / "sse", root / "batch_videos"):
        if folder.is_dir():
            paths.extend(path for path in folder.rglob("*.py")
                         if "__pycache__" not in path.parts
                         and "tests" not in path.parts
                         and "batches" not in path.parts)
    return sorted(path for path in paths if path.is_file())


def _source_signature(root: Path) -> tuple[tuple[str, int, int], ...]:
    signature = []
    for path in _reload_source_files(root):
        try:
            stat = path.stat()
        except OSError:
            continue
        signature.append((str(path), stat.st_mtime_ns, stat.st_size))
    return tuple(signature)


def _server_has_active_jobs(port: int) -> bool:
    """Avoid reloading the server while its render/upload workers run."""
    try:
        with urllib.request.urlopen(
                f"http://{HOST}:{port}/api/jobs", timeout=0.5) as response:
            jobs = json.loads(response.read()).get("jobs", [])
    except (OSError, ValueError, urllib.error.URLError):
        return False
    return any(job.get("status") in {"queued", "running"} for job in jobs)


def _run_with_reload(root: Path, port: int) -> int:
    """Keep a stable launcher while replacing the server after source edits."""
    command = [sys.executable, str(Path(__file__).resolve()),
               "--port", str(port), "--root", str(root), "--no-reload"]
    stop = threading.Event()
    child = None

    def request_stop(_signum, _frame):
        stop.set()

    previous_handlers = {}
    for sig in (signal.SIGINT, signal.SIGTERM):
        previous_handlers[sig] = signal.signal(sig, request_stop)

    def start_child():
        print("Starting review page worker…", flush=True)
        return subprocess.Popen(command, cwd=ROOT)

    try:
        signature = _source_signature(ROOT)
        print("Watching app source. Refresh the page after edits; active jobs finish before reload.",
              flush=True)
        child = start_child()
        pending_reload = False
        announced_wait = False
        while not stop.wait(0.5):
            current = _source_signature(ROOT)
            if current != signature:
                signature = current
                pending_reload = True
            if child.poll() is not None:
                if stop.is_set():
                    break
                print("Review page worker stopped; starting it again…",
                      flush=True)
                child = start_child()
            if pending_reload:
                if _server_has_active_jobs(port):
                    if not announced_wait:
                        print("Source updated; waiting for current jobs to finish before reloading…",
                              flush=True)
                        announced_wait = True
                    continue
                print("Source updated; reloading review page worker…",
                      flush=True)
                child.terminate()
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()
                child = start_child()
                pending_reload = False
                announced_wait = False
    finally:
        if child is not None and child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
        for sig, handler in previous_handlers.items():
            signal.signal(sig, handler)
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--root", type=Path, default=ROOT)
    reload_group = parser.add_mutually_exclusive_group()
    reload_group.add_argument("--reload", dest="reload", action="store_true")
    reload_group.add_argument("--no-reload", dest="reload", action="store_false")
    parser.set_defaults(reload=True)
    args = parser.parse_args(argv)
    if args.reload:
        return _run_with_reload(args.root.resolve(), args.port)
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
