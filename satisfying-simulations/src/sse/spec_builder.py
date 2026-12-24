"""Build new approved specs by reusing an existing base spec and asset.

This keeps spec creation cheap for agents: no need to read a 400+ line JSON
spec or retype boilerplate. Example:

    ../.venv/bin/python pipeline.py new-spec \
        --base astrolabe-reliquary-001 \
        --video-id astrolabe-reliquary-006-2x \
        --asset astrolabe-reliquary \
        --title "The Astrolabe Reliquary — Double Tempo 006" \
        --speed-multiplier 2 --bounce-multiplier 2 \
        --seed 25 --duration 24 \
        --override-request "User requested a 2x sword speed and 2x bounce remake"

Any field can also be changed with repeatable ``--set path=json_value``.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from sse.assets import AssetError, assert_asset_usable, infer_asset_id, load_asset
from sse.mechanics import (
    apply_radial_blade_start_angle,
    apply_zero_gravity_defaults,
    asset_mover_kind,
)
from sse.paths import APPROVED_SPECS_DIR, SSE_ROOT
from sse.validation.spec import validate_spec


def resolve_spec_ref(ref: str | Path) -> Path:
    path = Path(ref)
    if path.is_file():
        return path.resolve()
    candidate = APPROVED_SPECS_DIR / f"{ref}.json"
    if candidate.is_file():
        return candidate.resolve()
    raise FileNotFoundError(
        f"base spec not found: {ref!r} (looked at path and {APPROVED_SPECS_DIR}/<ref>.json)"
    )


def _set_path(obj: Any, dotted: str, value: Any) -> None:
    parts = dotted.split(".")
    current = obj
    for index, part in enumerate(parts):
        is_last = index == len(parts) - 1
        if isinstance(current, list):
            try:
                idx = int(part)
            except ValueError as exc:
                raise ValueError(f"expected list index in path {dotted!r}, got {part!r}") from exc
            if not (0 <= idx < len(current)):
                raise ValueError(f"list index {idx} out of range in path {dotted!r}")
            if is_last:
                current[idx] = value
            else:
                current = current[idx]
        elif isinstance(current, dict):
            if is_last:
                current[part] = value
            else:
                if part not in current:
                    current[part] = {}
                current = current[part]
        else:
            raise ValueError(f"cannot descend into {type(current).__name__} at {part!r} in {dotted!r}")


def _parse_set_value(raw: str) -> Any:
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return raw


def _apply_overrides(
    spec: dict[str, Any],
    base: dict[str, Any],
    *,
    speed_multiplier: float | None,
    bounce_multiplier: float | None,
    override_request: str | None,
    duration: float | None,
) -> None:
    old_overrides = base.get("user_overrides") if isinstance(base.get("user_overrides"), dict) else None
    old_speed = (
        float(old_overrides["blade_angular_speed_multiplier"])
        if old_overrides and old_overrides.get("authorized") is True
        else 1.0
    )
    old_bounce = (
        float(old_overrides["split_bounce_multiplier"])
        if old_overrides and old_overrides.get("authorized") is True
        else 1.0
    )
    if speed_multiplier is None:
        new_speed = old_speed if old_speed > 1.0 else 1.01
    else:
        new_speed = float(speed_multiplier)
    if bounce_multiplier is None:
        new_bounce = old_bounce if old_bounce > 1.0 else 1.01
    else:
        new_bounce = float(bounce_multiplier)
    if not (1.0 < new_speed <= 4.0):
        raise ValueError("speed multiplier must be within (1.0, 4.0]")
    if not (1.0 < new_bounce <= 2.0):
        raise ValueError("bounce multiplier must be within (1.0, 2.0]")

    sim = spec["simulation"]
    blade = next(sensor for sensor in sim["sensors"] if sensor.get("id") == "blade")
    base_blade = next(sensor for sensor in base["simulation"]["sensors"] if sensor.get("id") == "blade")
    nominal_speed = float(base_blade["angular_speed_rad_per_s"]) / old_speed
    blade["angular_speed_rad_per_s"] = round(nominal_speed * new_speed, 4)
    # Gear/other angular movers record the same speed in
    # simulation.mover; keep sensor, mover and rule record in sync.
    if isinstance(sim.get("mover"), dict) and "angular_speed_rad_per_s" in sim["mover"]:
        sim["mover"]["angular_speed_rad_per_s"] = blade["angular_speed_rad_per_s"]

    split = next(rule for rule in sim["rules"] if rule.get("id") == "split_rule")
    base_split = next(rule for rule in base["simulation"]["rules"] if rule.get("id") == "split_rule")
    impulse_mode = base_split["impulse"].get("mode", "fountain_up")
    impulse_keys = (
        ("speed_px_per_s",)
        if impulse_mode == "random_direction"
        else ("tangential_px_per_s", "perpendicular_px_per_s")
        if impulse_mode == "inherit_tangential"
        else ("up_px_per_s", "side_px_per_s"))
    for key in impulse_keys:
        base_bounds = base_split["impulse"][key]
        scaled = [
            int(round(float(value) / old_bounce * new_bounce))
            for value in base_bounds
        ]
        split["impulse"][key] = scaled

    timing_mult = min(new_speed, 2.0)
    thresholds = sim["seed_search"]["acceptance_thresholds"]
    thresholds["first_split_seconds"] = [
        round(1.5 / new_speed, 6),
        round(3.5 / new_speed, 6),
    ]
    thresholds.pop("payoff_seconds", None)
    thresholds.pop("zero_pre_payoff_escapes", None)
    base_max_speed = float(base["simulation"]["max_speed_px_per_second"])
    max_speed_cap = 1700.0 * max(new_speed, new_bounce)
    if base_max_speed <= max_speed_cap:
        sim["max_speed_px_per_second"] = base_max_speed
    else:
        sim["max_speed_px_per_second"] = round(max_speed_cap, 3)

    lo = round(33.0 / timing_mult, 6)
    hi = round(55.0 / timing_mult, 6)
    spec["export"]["duration_seconds_range"] = [lo, hi]
    if duration is not None:
        spec["duration_seconds"] = duration
    elif not (lo <= float(spec.get("duration_seconds", 0)) <= hi):
        spec["duration_seconds"] = round(min(24.0, hi), 3) if hi >= 24.0 >= lo else hi

    spec["user_overrides"] = {
        "authorized": True,
        "request": override_request
        or f"Create {spec['video_id']} from {base.get('video_id', 'base spec')} "
        f"with {new_speed:g}x blade speed and {new_bounce:g}x split bounce.",
        "base_video_id": base.get("video_id", ""),
        "blade_angular_speed_multiplier": new_speed,
        "split_bounce_multiplier": new_bounce,
    }
    changed = spec.setdefault("changed_rule_numbers", {})
    changed["blade_angular_speed_rad_per_s"] = blade["angular_speed_rad_per_s"]
    for key in impulse_keys:
        stem = key.removesuffix("_px_per_s")
        changed[f"split_{stem}_impulse_min_px_per_s"] = split["impulse"][key][0]
        changed[f"split_{stem}_impulse_max_px_per_s"] = split["impulse"][key][1]
    changed["max_speed_px_per_second"] = sim["max_speed_px_per_second"]


def build_spec(
    base_ref: str | Path,
    *,
    video_id: str,
    title: str | None = None,
    asset_id: str | None = None,
    seed: int | None = None,
    duration: float | None = None,
    speed_multiplier: float | None = None,
    bounce_multiplier: float | None = None,
    override_request: str | None = None,
    sets: list[str] | None = None,
    output: Path | None = None,
    overwrite: bool = False,
    tune_payoff: bool = False,
    payoff_grid: list[float] | None = None,
) -> tuple[dict[str, Any], Path]:
    # tune_payoff: after all overrides/sets, grid-tune mover speed on
    # the exact final spec (seed/music as built) for a 32-40 s burst
    # (<=42.5 s acceptable); provenance lands in spec.payoff_tuning.
    # Without it, inherited payoff_tuning metadata is dropped whenever
    # seed/duration/speed/bounce/sets change the physics, because the
    # recorded attempts would no longer describe this spec.
    base_path = resolve_spec_ref(base_ref)
    base = json.loads(base_path.read_text(encoding="utf-8"))
    spec = copy.deepcopy(base)
    spec["video_id"] = video_id
    spec["output_name"] = f"{video_id}.mp4"
    if title is not None:
        spec["title"] = title
    elif base.get("video_id") != video_id:
        spec["title"] = f"{base.get('title', video_id)} — {video_id}"
    if seed is not None:
        spec["seed"] = int(seed)
    if duration is not None:
        spec["duration_seconds"] = duration

    if asset_id is None:
        asset_id = infer_asset_id(base)
    if asset_id is not None:
        try:
            meta = load_asset(asset_id)
        except AssetError as exc:
            raise ValueError(str(exc)) from exc
        try:
            assert_asset_usable(meta)
        except AssetError as exc:
            raise ValueError(str(exc)) from exc
        vd = spec["visual_design"]
        vd["asset_id"] = asset_id
        vd["design_sheet_path"] = meta["design_sheet"]
        vd["prototype_paths"] = list(meta["prototypes"])

    # New radial specs get the prompt-contact blade start angle
    # (explicit --set below can still override it); gear/other
    # movers keep their inherited angle.
    asset_kind = None
    if asset_id is not None:
        asset_kind = asset_mover_kind(
            (meta.get("physics_binding") or {}).get("mechanic", ""))
    if asset_kind in (None, "radial_sweep"):
        apply_radial_blade_start_angle(spec)
    # Zero-gravity is the default for the two simple assets on every
    # NEW spec (2026-12-23); explicit --set below can override.
    apply_zero_gravity_defaults(spec)
    # Hook question + live ball count overlay default (2026-12-24).
    from sse.rendering.overlay import apply_overlay_defaults
    apply_overlay_defaults(spec)

    if speed_multiplier is not None or bounce_multiplier is not None:
        _apply_overrides(
            spec,
            base,
            speed_multiplier=speed_multiplier,
            bounce_multiplier=bounce_multiplier,
            override_request=override_request,
            duration=duration,
        )

    for assignment in sets or []:
        if "=" not in assignment:
            raise ValueError(f"--set expects path=json_value, got {assignment!r}")
        dotted, raw_value = assignment.split("=", 1)
        _set_path(spec, dotted.strip(), _parse_set_value(raw_value))

    if tune_payoff:
        from sse.simulation.payoff_tuning import tune_payoff_speed

        tune_payoff_speed(spec, grid_multipliers=payoff_grid)
    elif (seed is not None or duration is not None
          or speed_multiplier is not None or bounce_multiplier is not None
          or sets):
        spec.pop("payoff_tuning", None)

    errors = validate_spec(spec)
    if errors:
        raise ValueError("generated spec is invalid:\n" + "\n".join(f" - {err}" for err in errors))

    out_path = Path(output) if output else APPROVED_SPECS_DIR / f"{video_id}.json"
    if out_path.exists() and not overwrite:
        raise FileExistsError(
            f"approved spec already exists: {out_path}; choose a new video_id or pass --overwrite"
        )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(spec, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if out_path.parent.resolve() == APPROVED_SPECS_DIR.resolve():
        refresh_spec_index()
    try:
        rel = str(out_path.resolve().relative_to(SSE_ROOT.resolve()))
    except ValueError:
        rel = str(out_path)
    return spec, Path(rel)


def refresh_spec_index() -> dict[str, Any]:
    """Write a compact index of approved specs for cheap agent discovery."""
    entries: list[dict[str, Any]] = []
    if APPROVED_SPECS_DIR.is_dir():
        for path in sorted(APPROVED_SPECS_DIR.glob("*.json")):
            try:
                spec = json.loads(path.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                continue
            overrides = spec.get("user_overrides") if isinstance(spec.get("user_overrides"), dict) else {}
            vd = spec.get("visual_design") if isinstance(spec.get("visual_design"), dict) else {}
            try:
                rel = str(path.resolve().relative_to(SSE_ROOT.resolve()))
            except ValueError:
                rel = str(path)
            entries.append({
                "video_id": spec.get("video_id", path.stem),
                "title": spec.get("title", ""),
                "path": rel,
                "asset_id": vd.get("asset_id") or infer_asset_id(spec),
                "base_video_id": overrides.get("base_video_id"),
                "blade_speed_multiplier": overrides.get("blade_angular_speed_multiplier"),
                "split_bounce_multiplier": overrides.get("split_bounce_multiplier"),
                "seed": spec.get("seed"),
                "duration_seconds": spec.get("duration_seconds"),
                "output_name": spec.get("output_name"),
            })
    index = {
        "index_version": 1,
        "specs_dir": "specs/approved",
        "count": len(entries),
        "specs": entries,
    }
    path = APPROVED_SPECS_DIR.parent / "index.json"
    path.write_text(json.dumps(index, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return index
