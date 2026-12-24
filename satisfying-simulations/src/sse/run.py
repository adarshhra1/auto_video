"""Timestamped run directory and manifest helpers (Section 5.3 / 8.3)."""
from __future__ import annotations

import hashlib
import json
import platform
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sse import __version__
from sse.paths import RUNS_DIR, SSE_ROOT, ffmpeg_bin, ffprobe_bin
from sse.validation.doctor import read_requirements, run_doctor
from sse.validation.spec import validate_spec

RUN_SUBDIRS = [
    "baked",
    "frames",
    "audio",
    "previews",
    "previews/design",
    "exports",
    "contact-sheets",
    "qa",
]


def slugify(value: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", value.strip().lower()).strip("-")
    return slug or "video"


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_and_validate_spec(spec_path: Path) -> dict[str, Any]:
    spec = json.loads(Path(spec_path).read_text(encoding="utf-8"))
    # Beat-drop rule (2026-12-24): stamp effective pre/post speeds
    # in memory so a legacy spec renders at >=4x post-drop speed
    # and 70%/100% volume; the file on disk is not rewritten and
    # direct validate_spec still fails a <4x record.
    music = spec.get("music")
    if isinstance(music, dict) and music.get("enabled"):
        sim = spec.get("simulation") or {}
        mover = sim.get("mover") or {}
        base = mover.get("angular_speed_rad_per_s",
                         mover.get("frequency_hz"))
        if not isinstance(base, (int, float)) or not base:
            blade = next(
                (x for x in sim.get("sensors") or []
                 if isinstance(x, dict) and x.get("id") == "blade"),
                None)
            base = (blade or {}).get("angular_speed_rad_per_s")
        if isinstance(base, (int, float)) and base:
            from sse.music import stamp_beat_drop_speeds

            stamp_beat_drop_speeds(spec, float(base))
    errors = validate_spec(spec)
    if errors:
        raise ValueError("spec validation failed:\n" + "\n".join(f" - {e}" for e in errors))
    return spec


def _tool_first_line(path: str) -> str | None:
    import subprocess

    proc = subprocess.run([path, "-version"], capture_output=True, text=True, check=False)
    lines = (proc.stdout or proc.stderr or "").strip().splitlines()
    return lines[0] if lines else None


def environment_provenance() -> dict[str, Any]:
    doctor = run_doctor()
    return {
        "python": platform.python_version(),
        "python_executable": sys.executable,
        "platform": platform.platform(),
        "sse_version": __version__,
        "packages": doctor["packages"],
        "pinned_requirements": read_requirements(),
        "pymunk": doctor["packages"].get("pymunk"),
        "ffmpeg": _tool_first_line(ffmpeg_bin()),
        "ffprobe": _tool_first_line(ffprobe_bin()),
    }


TEMPLATE_MARKERS = (
    "replace-before-build",
    "replace with",
    "replace gate 1/2 concept fields",
    "<yyyy-mm-dd_video-id>",
)


def template_placeholders(spec: dict[str, Any]) -> list[str]:
    """Return field paths that still contain template boilerplate."""
    found: list[str] = []

    def walk(value: Any, path: str) -> None:
        if isinstance(value, str):
            lowered = value.lower()
            if any(marker in lowered for marker in TEMPLATE_MARKERS):
                found.append(path)
        elif isinstance(value, list):
            for index, item in enumerate(value):
                walk(item, f"{path}[{index}]")
        elif isinstance(value, dict):
            for key, item in value.items():
                walk(item, f"{path}.{key}")

    walk(spec, "spec")
    return found


def create_run(
    spec_path: Path,
    *,
    video_id: str | None = None,
    runs_dir: Path | None = None,
    asset_id: str | None = None,
    reuse_existing: bool = False,
) -> Path:
    spec_path = Path(spec_path)
    spec = load_and_validate_spec(spec_path)
    placeholders = template_placeholders(spec)
    if placeholders:
        raise ValueError(
            "spec still contains template placeholders (complete Gate 1-3 first): "
            + ", ".join(placeholders[:8])
        )
    requested_asset = asset_id or (
        (spec.get("visual_design") or {}).get("asset_id")
        if isinstance(spec.get("visual_design"), dict)
        else None
    )
    if requested_asset is None:
        from sse.assets import infer_asset_id

        requested_asset = infer_asset_id(spec)
    if requested_asset:
        from sse.assets import load_asset

        meta = load_asset(str(requested_asset))
        from sse.assets import AssetError, assert_asset_usable

        try:
            assert_asset_usable(meta)
        except AssetError as exc:
            raise ValueError(str(exc)) from exc
    runs_dir = Path(runs_dir or RUNS_DIR)
    vid = slugify(video_id or spec["video_id"])
    date_part = datetime.now().strftime("%Y-%m-%d")
    run_dir = runs_dir / f"{date_part}_{vid}"
    if run_dir.exists() and not reuse_existing:
        raise FileExistsError(
            f"run directory already exists: {run_dir}. Never overwrite a prior run; choose a new video_id."
        )
    if run_dir.exists() and reuse_existing:
        # Retry of a failed build (2026-12-23): reuse the same run
        # folder, refresh spec.json from the current variant spec so
        # fixes actually apply, and clear stale seed-search state in
        # the manifest. Generated artifacts are overwritten in place
        # by later steps; nothing is deleted. The run-folder theme.py
        # copy is likewise refreshed from the canonical asset theme
        # (materialize_asset copy2 below), never left stale: if no
        # asset was passed or inferred from the spec, fall back to
        # the asset recorded in the existing run manifest.
        manifest_path = run_dir / "manifest.json"
        old = {}
        if manifest_path.is_file():
            try:
                old = json.loads(manifest_path.read_text(encoding="utf-8"))
            except ValueError:
                old = {}
            if old.get("video_id") not in (None, vid):
                raise FileExistsError(
                    f"run directory {run_dir} belongs to "
                    f"{old.get('video_id')!r}, not {vid!r}; refusing reuse.")
        if not requested_asset and isinstance(old.get("asset"), dict):
            requested_asset = old["asset"].get("asset_id") or None
        if requested_asset:
            from sse.assets import AssetError, assert_asset_usable, load_asset

            try:
                assert_asset_usable(load_asset(str(requested_asset)))
            except AssetError as exc:
                raise ValueError(str(exc)) from exc
        for sub in RUN_SUBDIRS:
            (run_dir / sub).mkdir(parents=True, exist_ok=True)
        run_spec = run_dir / "spec.json"
        run_spec.write_text(json.dumps(spec, indent=2, sort_keys=False) + "\n",
                            encoding="utf-8")
        update_manifest(run_dir, {
            "status": "created",
            "spec": {"path": "spec.json", "sha256": file_sha256(run_spec)},
            "selected_seed": None,
            "seed_search": None,
        })
        if requested_asset:
            from sse.assets import materialize_asset
            asset_info = materialize_asset(str(requested_asset), run_dir, spec)
            update_manifest(run_dir, {
                "asset": asset_info,
                "spec": {"sha256": file_sha256(run_spec)},
            })
        return run_dir
    for sub in RUN_SUBDIRS:
        (run_dir / sub).mkdir(parents=True, exist_ok=True)
    run_spec = run_dir / "spec.json"
    run_spec.write_text(json.dumps(spec, indent=2, sort_keys=False) + "\n", encoding="utf-8")
    now = datetime.now(timezone.utc).isoformat()
    manifest = {
        "manifest_version": 2,
        "video_id": vid,
        "run_dir": str(run_dir),
        "created_at": now,
        "updated_at": now,
        "status": "created",
        "spec": {
            "path": "spec.json",
            "sha256": file_sha256(run_spec),
            "spec_version": spec["spec_version"],
            "title": spec["title"],
            "sub_format": spec["sub_format"],
            "seed": spec["seed"],
            "duration_seconds": spec["duration_seconds"],
            "timestep_seconds": spec["simulation"]["timestep_seconds"],
            "engine": spec["simulation"]["engine"],
            "engine_version": spec["simulation"]["engine_version"],
        },
        "provenance": environment_provenance(),
        "asset": None,
        "selected_seed": None,
        "seed_search": None,
        "artifacts": {
            "events": None,
            "bake": None,
            "audio_master": None,
            "audio_event_map": None,
            "video_only": None,
            "final_mp4": None,
            "contact_sheet": None,
            "cover": None,
            "qa_report": None,
        },
        "hashes": {
            "event_log_sha256": None,
            "state_hash": None,
            "output_sha256": None,
        },
        "qa": {"score": None, "passed": None, "defects": []},
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    if requested_asset:
        from sse.assets import materialize_asset

        asset_info = materialize_asset(str(requested_asset), run_dir, spec)
        update_manifest(run_dir, {
            "asset": asset_info,
            "spec": {"sha256": file_sha256(run_spec)},
        })
    return run_dir


def update_manifest(run_dir: Path, updates: dict[str, Any]) -> dict[str, Any]:
    """Merge a partial update (nested dicts merged one level per artifact group)."""
    manifest_path = Path(run_dir) / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for key, value in updates.items():
        if isinstance(value, dict) and isinstance(manifest.get(key), dict):
            manifest[key].update(value)
        else:
            manifest[key] = value
    manifest["updated_at"] = datetime.now(timezone.utc).isoformat()
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest
