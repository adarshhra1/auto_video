"""Strict v2 JSON specification validator for the Satisfying Simulation Engine.

The rules come from Sections 1-3 and 6-8 of the authoritative runbook:

* ``spec_version`` is 2 and all unknown/missing fields are rejected.
* Default format A is the Pymunk 7 sword splitter with sensor-only blade,
  one-ball gravity opening, event-driven split rule, measured fill threshold and
  a queued burst transition. Timed/faked physical triggers are rejected.
* No on-screen text by default.
* Exact 1080x1920, 30 fps, H.264 High/yuv420p/BT.709 faststart export target.
"""
from __future__ import annotations

import math
import re
from typing import Any

HEX_RE = re.compile(r"^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")
VALID_FORMATS = ("A", "B", "C", "D", "E", "F", "G", "H")
FORMAT_DURATION_RANGES = {
    "A": (33.0, 55.0),
    "B": (25.0, 45.0),
    "C": (12.0, 45.0),
    "D": (12.0, 45.0),
    "E": (12.0, 45.0),
    "F": (12.0, 45.0),
    "G": (12.0, 45.0),
    "H": (12.0, 45.0),
}

TOP_LEVEL_REQUIRED = {
    "spec_version", "video_id", "title", "sub_format", "concept_one_line",
    "on_screen_text", "theme", "viewer_experience", "visual_hook",
    "progression", "payoff_image", "originality", "visual_design",
    "container", "mover", "objects", "palette", "background",
    "ending_payoff", "changed_surface_elements", "changed_rule_numbers",
    "duration_seconds", "width", "height", "fps", "seed", "audio_plan",
    "script_name", "output_name", "simulation", "rendering", "export", "qa",
}
TOP_LEVEL_OPTIONAL = {"single_variable", "flat_2d", "user_overrides"}
TOP_LEVEL_ALLOWED = TOP_LEVEL_REQUIRED | TOP_LEVEL_OPTIONAL
USER_OVERRIDE_KEYS = {
    "authorized", "request", "base_video_id",
    "blade_angular_speed_multiplier", "split_bounce_multiplier",
}

VISUAL_DESIGN_KEYS = {
    "design_sheet_path", "art_direction", "material_language", "lighting",
    "background", "palette_roles", "shape_language", "edge_and_surface",
    "layering_draw_order", "progression_visual_system", "camera_framing",
    "climax_treatment", "prototype_paths",
}
VISUAL_DESIGN_OPTIONAL_KEYS = {"asset_id", "asset_detail"}

SIMULATION_KEYS = {
    "engine", "engine_version", "dimension", "world_units", "timestep_seconds",
    "gravity", "initial_entity_count", "initial_position",
    "initial_velocity_px_per_second", "entities", "colliders", "sensors",
    "collision_filters", "materials", "rules", "counters", "payoff_trigger",
    "population_cap", "spawn_rate_cap_per_second", "max_total_spawned",
    "max_speed_px_per_second", "min_entity_radius_px", "min_wall_thickness_px",
    "sleeping", "rule_queue", "seed_search", "bake", "renderer", "audio",
}
RENDERING_KEYS = {
    "camera", "canvas", "fps", "color_space", "antialiased",
    "no_text_overlays", "visual_world",
}
EXPORT_KEYS = {
    "container", "video_codec", "profile", "width", "height", "fps",
    "pixel_format", "progressive", "square_pixels", "color_space", "crf",
    "crf_range", "faststart", "audio_codec", "audio_sample_rate",
    "audio_channels", "audio_bitrate_bps", "duration_seconds_range",
}
QA_KEYS = {
    "pass_score", "min_category_fraction", "critical_defect_allowed",
    "contact_sheet_percentages", "score_weights", "automatic_rejections",
}
SPEED_PROFILE_TYPES = {
    "constant", "sine", "multi_sine", "pulse", "chirp", "ramp", "gravity_rotor",
}
SPEED_PROFILE_KEYS: dict[str, set[str]] = {
    "constant": set(),
    "sine": {"amplitude", "period_s", "phase_rad"},
    "multi_sine": {
        "amplitude", "period_s", "phase_rad",
        "amplitude_2", "period_2_s", "phase_2_rad",
    },
    "pulse": {"amplitude", "period_s", "phase_rad", "sharpness"},
    "chirp": {"amplitude", "period_start_s", "period_end_s", "phase_rad"},
    "ramp": {"start_scale", "end_scale", "curve_power"},
    "gravity_rotor": {"gravity_gain_rad_per_s2", "damping_per_s"},
}

QA_SCORE_WEIGHTS = {
    "theme_originality": 10,
    "visual_asset_design": 25,
    "opening_first_event": 10,
    "physical_correctness": 15,
    "escalation_progression": 10,
    "payoff_clarity": 10,
    "sound_design": 10,
    "ending_loop": 5,
    "technical_export": 5,
}


def _is_num(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _nonempty_str(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _vec2(value: Any) -> bool:
    return (
        isinstance(value, dict)
        and set(value) == {"x", "y"}
        and _is_num(value["x"])
        and _is_num(value["y"])
    )


def _check_keys(obj: dict[str, Any], required: set[str], allowed: set[str], where: str, errors: list[str]) -> None:
    missing = sorted(required - set(obj))
    unknown = sorted(set(obj) - allowed)
    for key in missing:
        errors.append(f"{where}.{key} is required")
    for key in unknown:
        errors.append(f"{where}.{key} is an unknown field")


def _override_multiplier(spec: dict[str, Any], key: str) -> float:
    """Return an explicitly user-authorised rule multiplier (default 1.0).

    This is only used for narrowly scoped remake requests where the user
    explicitly asks to change a default format-A rule (for example, 2x blade
    speed and 2x split bounce). Without a fully authorised override block the
    original default ranges apply unchanged.
    """
    overrides = spec.get("user_overrides")
    if not isinstance(overrides, dict) or overrides.get("authorized") is not True:
        return 1.0
    value = overrides.get(key)
    max_multiplier = 4.0 if key == "blade_angular_speed_multiplier" else 2.0
    if _is_num(value) and 1.0 < float(value) <= max_multiplier:
        return float(value)
    return 1.0


def _effective_duration_range(spec: dict[str, Any], fmt: str) -> tuple[float, float]:
    base = FORMAT_DURATION_RANGES.get(fmt, (12.0, 45.0))
    speed_mult = _override_multiplier(spec, "blade_angular_speed_multiplier")
    # Split cooldown limits how quickly a dense pile can reach payoff. Faster
    # blade speeds shorten the expected duration through 2x; higher speeds
    # keep that proven window instead of assuming another proportional gain.
    timing_mult = min(speed_mult, 2.0)
    return base[0] / timing_mult, base[1] / timing_mult


def _validate_user_overrides(spec: dict[str, Any], errors: list[str]) -> None:
    if "user_overrides" not in spec:
        return
    overrides = spec.get("user_overrides")
    if not isinstance(overrides, dict):
        errors.append("user_overrides must be an object")
        return
    _check_keys(overrides, USER_OVERRIDE_KEYS, USER_OVERRIDE_KEYS, "user_overrides", errors)
    if overrides.get("authorized") is not True:
        errors.append("user_overrides.authorized must be true (explicit user request required)")
    for key in ("request", "base_video_id"):
        if not _nonempty_str(overrides.get(key)):
            errors.append(f"user_overrides.{key} must be a non-empty string")
    valid_multipliers = True
    for key in ("blade_angular_speed_multiplier", "split_bounce_multiplier"):
        value = overrides.get(key)
        max_multiplier = 4.0 if key == "blade_angular_speed_multiplier" else 2.0
        if not _is_num(value) or not (1.0 < float(value) <= max_multiplier):
            errors.append(f"user_overrides.{key} must be within (1.0, {max_multiplier:g}]")
            valid_multipliers = False

    # Timing windows scale with blade speed; never allow silently relaxed,
    # arbitrary thresholds for an authorised speed variant.
    sim = spec.get("simulation")
    search = sim.get("seed_search") if isinstance(sim, dict) else None
    thresholds = search.get("acceptance_thresholds") if isinstance(search, dict) else None
    if valid_multipliers and isinstance(thresholds, dict):
        speed_mult = float(overrides["blade_angular_speed_multiplier"])
        expected_first = [1.5 / speed_mult, 3.5 / speed_mult]
        # No payoff_seconds check: payoff whenever fill threshold is
        # reached (Adarsh, 2026-12-23). Legacy specs carrying the field
        # are accepted and it is ignored.
        for key, expected in (
            ("first_split_seconds", expected_first),
        ):
            actual = thresholds.get(key)
            if not (
                isinstance(actual, list)
                and len(actual) == 2
                and all(_is_num(v) for v in actual)
                and abs(float(actual[0]) - expected[0]) <= 1e-6
                and abs(float(actual[1]) - expected[1]) <= 1e-6
            ):
                errors.append(
                    f"user_overrides requires seed_search.acceptance_thresholds.{key} "
                    f"={expected} for {speed_mult:g}x blade speed"
                )
        min_score = thresholds.get("min_quality_score")
        if not _is_num(min_score) or float(min_score) < 75.0:
            errors.append("user_overrides cannot lower min_quality_score below 75")


def _validate_visual_design(spec: dict[str, Any], errors: list[str]) -> None:
    vd = spec.get("visual_design")
    if not isinstance(vd, dict):
        errors.append("visual_design must be an object (Gate 1-2 design record)")
        return
    _check_keys(
        vd,
        VISUAL_DESIGN_KEYS,
        VISUAL_DESIGN_KEYS | VISUAL_DESIGN_OPTIONAL_KEYS,
        "visual_design",
        errors,
    )
    if "asset_id" in vd and not _nonempty_str(vd["asset_id"]):
        errors.append("visual_design.asset_id must be a non-empty string")
    for key in (
        "design_sheet_path", "art_direction", "material_language", "lighting",
        "background", "shape_language", "edge_and_surface",
        "progression_visual_system", "camera_framing", "climax_treatment",
    ):
        if key in vd and not _nonempty_str(vd[key]):
            errors.append(f"visual_design.{key} must be a non-empty string")
    roles = vd.get("palette_roles")
    if not isinstance(roles, dict) or not roles:
        errors.append("visual_design.palette_roles must be a non-empty object")
    else:
        for role in ("primary", "secondary", "accent", "payoff"):
            if role not in roles:
                errors.append(f"visual_design.palette_roles.{role} is required")
            elif not isinstance(roles[role], str) or not HEX_RE.match(roles[role]):
                errors.append(f"visual_design.palette_roles.{role} must be a hex colour")
    detail = vd.get("asset_detail")
    if detail is not None:
        # Theme detail knobs consumed by assets/themes/*/theme.py
        # (ASSET_DETAIL_DEFAULTS). Batch-videos asset-look mutations use these.
        if not isinstance(detail, dict):
            errors.append("visual_design.asset_detail must be an object")
        else:
            int_ranges = {
                "rivet_count": (0, 96), "bracket_plates": (0, 24),
                "dial_ticks": (0, 240), "wall_segment_count": (80, 320),
                "shard_count": (0, 400),
            }
            num_ranges = {
                "blade_glow": (0.0, 3.0), "orb_halo": (0.0, 3.0),
                "bronze_tint": (-0.6, 0.6),
            }
            allowed = set(int_ranges) | set(num_ranges) | {
                "blade_jewel_color", "shock_color"}
            for key in sorted(set(detail) - allowed):
                errors.append(f"visual_design.asset_detail.{key} is an unknown field")
            for key, (lo, hi) in int_ranges.items():
                if key in detail and not (_is_int(detail[key]) and lo <= detail[key] <= hi):
                    errors.append(
                        f"visual_design.asset_detail.{key} must be an int within {lo}..{hi}")
            for key, (lo, hi) in num_ranges.items():
                if key in detail and not (_is_num(detail[key]) and lo <= float(detail[key]) <= hi):
                    errors.append(
                        f"visual_design.asset_detail.{key} must be within {lo}..{hi}")
            for key in ("blade_jewel_color", "shock_color"):
                if key in detail and not (
                        isinstance(detail[key], str) and HEX_RE.match(detail[key])):
                    errors.append(f"visual_design.asset_detail.{key} must be a hex colour")
    order = vd.get("layering_draw_order")
    if not isinstance(order, list) or len(order) < 2 or not all(_nonempty_str(x) for x in order):
        errors.append("visual_design.layering_draw_order must list at least 2 layers")
    protos = vd.get("prototype_paths")
    if not isinstance(protos, list) or len(protos) < 3 or not all(_nonempty_str(x) for x in protos):
        errors.append(
            "visual_design.prototype_paths must list at least 3 artefacts "
            "(opening still, asset sheet, representative composition)"
        )


def _validate_blade_speed_profile(blade: dict[str, Any], errors: list[str]) -> None:
    raw = blade.get("speed_profile")
    if raw is None:
        return
    where = "simulation.sensors[blade].speed_profile"
    if not isinstance(raw, dict):
        errors.append(f"{where} must be an object")
        return
    kind = raw.get("type")
    if kind not in SPEED_PROFILE_TYPES:
        errors.append(
            f"{where}.type must be one of {sorted(SPEED_PROFILE_TYPES)}"
        )
        return
    allowed = {"type"} | SPEED_PROFILE_KEYS[kind]
    missing = sorted(allowed - set(raw))
    unknown = sorted(set(raw) - allowed)
    for key in missing:
        errors.append(f"{where}.{key} is required for type {kind!r}")
    for key in unknown:
        errors.append(f"{where}.{key} is an unknown field for type {kind!r}")
    if missing or unknown:
        return
    for key, value in raw.items():
        if key == "type":
            continue
        if not _is_num(value):
            errors.append(f"{where}.{key} must be a finite number")
    if any(not _is_num(v) for k, v in raw.items() if k != "type"):
        return

    def _range(key: str, lo: float, hi: float) -> None:
        value = float(raw[key])
        if not (lo <= value <= hi):
            errors.append(f"{where}.{key} must be within {lo}..{hi}")

    def _phase(key: str) -> None:
        _range(key, -math.pi, math.pi)

    if kind == "constant":
        return
    if kind == "sine":
        _range("amplitude", 0.05, 1.2)
        _range("period_s", 1.5, 24.0)
        _phase("phase_rad")
    elif kind == "multi_sine":
        _range("amplitude", 0.02, 0.8)
        _range("amplitude_2", 0.02, 0.8)
        if float(raw["amplitude"]) + float(raw["amplitude_2"]) > 1.25:
            errors.append(f"{where} combined amplitudes must be <= 1.25")
        _range("period_s", 1.5, 24.0)
        _range("period_2_s", 1.5, 24.0)
        _phase("phase_rad")
        _phase("phase_2_rad")
    elif kind == "pulse":
        _range("amplitude", 0.05, 0.95)
        _range("period_s", 1.5, 16.0)
        _phase("phase_rad")
        _range("sharpness", 0.5, 8.0)
    elif kind == "chirp":
        _range("amplitude", 0.05, 0.95)
        _range("period_start_s", 1.5, 24.0)
        _range("period_end_s", 1.5, 24.0)
        _phase("phase_rad")
    elif kind == "ramp":
        _range("start_scale", 0.35, 1.4)
        _range("end_scale", 0.6, 1.8)
        _range("curve_power", 0.4, 4.0)
    elif kind == "gravity_rotor":
        _range("gravity_gain_rad_per_s2", 0.2, 5.0)
        _range("damping_per_s", 0.1, 4.0)


def _validate_simulation(spec: dict[str, Any], errors: list[str]) -> None:
    sim = spec.get("simulation")
    if not isinstance(sim, dict):
        errors.append("simulation must be an object")
        return
    _check_keys(sim, SIMULATION_KEYS, SIMULATION_KEYS, "simulation", errors)
    fmt = spec.get("sub_format")

    if sim.get("engine") != "pymunk":
        errors.append("simulation.engine must be 'pymunk'")
    if not _nonempty_str(sim.get("engine_version")):
        errors.append("simulation.engine_version is required (pin Pymunk 7.x)")
    if sim.get("dimension") != "2d":
        errors.append("simulation.dimension must be '2d'")
    if sim.get("world_units") != "logical_px_1080x1920":
        errors.append("simulation.world_units must be 'logical_px_1080x1920'")

    dt = sim.get("timestep_seconds")
    if not _is_num(dt) or not (0 < float(dt) <= 1.0 / 240.0 + 1e-12):
        errors.append("simulation.timestep_seconds must be a number <= 1/240 second")
    gravity = sim.get("gravity")
    if not _vec2(gravity):
        errors.append("simulation.gravity must be {x, y} logical px/s^2")
    elif fmt == "A" and float(gravity["y"]) <= 0:
        errors.append("simulation.gravity.y must point downward (> 0) for format A")

    initial_velocity = sim.get("initial_velocity_px_per_second")
    if not _vec2(initial_velocity):
        errors.append("simulation.initial_velocity_px_per_second must be {x, y}")

    initial_count = sim.get("initial_entity_count")
    if not _is_int(initial_count) or initial_count < 1:
        errors.append("simulation.initial_entity_count must be a positive integer")
    else:
        if fmt in ("A", "B", "C", "F", "G") and initial_count != 1:
            errors.append(f"sub-format {fmt} must start with exactly one entity")
        if fmt == "E" and initial_count not in (3, 4):
            errors.append("sub-format E must start with 3-4 track entrants")
        if fmt == "H" and initial_count != 2:
            errors.append("sub-format H must start with one entrant per side (2)")
        if fmt == "D" and not (4 <= initial_count <= 50):
            errors.append("sub-format D must start with 4-50 entrants")
    if fmt in ("A", "B", "C", "F", "G") and _vec2(initial_velocity):
        if abs(float(initial_velocity["x"])) > 1e-9 or abs(float(initial_velocity["y"])) > 1e-9:
            errors.append(f"sub-format {fmt} must start with initial velocity zero")

    initial_pos = sim.get("initial_position")
    if not _vec2(initial_pos):
        errors.append("simulation.initial_position must be {x, y}")
    elif fmt == "A":
        if float(initial_pos["x"]) != 540.0 or float(initial_pos["y"]) != 960.0:
            errors.append("format A initial ball must be at (540, 960)")

    entities = sim.get("entities")
    if not isinstance(entities, list) or not entities:
        errors.append("simulation.entities must be a non-empty list")
        entities = []
    for index, ent in enumerate(entities):
        where = f"simulation.entities[{index}]"
        if not isinstance(ent, dict):
            errors.append(f"{where} must be an object")
            continue
        for key in ("id", "shape", "radius_px", "mass", "generation", "restitution", "friction"):
            if key not in ent:
                errors.append(f"{where}.{key} is required")
        if not _nonempty_str(ent.get("id")):
            errors.append(f"{where}.id must be a non-empty string")
        if ent.get("shape") != "circle":
            errors.append(f"{where}.shape must be 'circle'")
        radius = ent.get("radius_px")
        if not _is_num(radius) or radius <= 0:
            errors.append(f"{where}.radius_px must be > 0")
        mass = ent.get("mass")
        if not _is_num(mass) or mass <= 0:
            errors.append(f"{where}.mass must be > 0")
        if not _is_int(ent.get("generation")) or ent.get("generation", -1) < 0:
            errors.append(f"{where}.generation must be a non-negative integer")
        rest = ent.get("restitution")
        if not _is_num(rest) or not (0.55 <= float(rest) <= 0.92):
            errors.append(f"{where}.restitution must be within 0.55-0.92")
        fric = ent.get("friction")
        if not _is_num(fric) or not (0.03 <= float(fric) <= 0.4):
            errors.append(f"{where}.friction must be within 0.03-0.4")
    if fmt == "A" and len(entities) != 1:
        errors.append("format A must define exactly one ball entity")
    if fmt == "A" and entities and entities[0].get("radius_px") != 15:
        errors.append("format A ball radius_px must be 15")

    colliders = sim.get("colliders")
    if not isinstance(colliders, list) or not colliders:
        errors.append("simulation.colliders must be a non-empty list")
        colliders = []
    collider_ids: list[str] = []
    for index, col in enumerate(colliders):
        where = f"simulation.colliders[{index}]"
        if not isinstance(col, dict):
            errors.append(f"{where} must be an object")
            continue
        cid = col.get("id")
        if not _nonempty_str(cid):
            errors.append(f"{where}.id must be a non-empty string")
        else:
            collider_ids.append(cid)
            if cid == "blade":
                errors.append("blade must never be listed in physical colliders")
        if not _nonempty_str(col.get("shape")):
            errors.append(f"{where}.shape is required")
        for key in ("restitution", "friction"):
            if key in col:
                val = col[key]
                if key == "restitution" and (not _is_num(val) or not (0.55 <= float(val) <= 0.92)):
                    errors.append(f"{where}.restitution must be within 0.55-0.92")
                if key == "friction" and (not _is_num(val) or not (0.03 <= float(val) <= 0.4)):
                    errors.append(f"{where}.friction must be within 0.03-0.4")
    chamber = next((c for c in colliders if isinstance(c, dict) and c.get("shape") == "wall_segments"), None)
    if fmt == "A":
        if chamber is None:
            errors.append("format A requires a wall_segments chamber collider")
        else:
            if (chamber.get("segments") != 160):
                errors.append("format A chamber must use approximately 160 wall segments (160 required)")
            if chamber.get("center") != {"x": 540, "y": 960}:
                errors.append("format A chamber centre must be (540, 960)")
            if chamber.get("inner_radius_px") != 460:
                errors.append("format A chamber inner_radius_px must be 460")
            thickness = chamber.get("wall_thickness_px")
            if not _is_num(thickness) or not (20 <= float(thickness) <= 40):
                errors.append("format A chamber wall_thickness_px must be within 20-40 px")

    sensors = sim.get("sensors")
    if not isinstance(sensors, list):
        errors.append("simulation.sensors must be a list")
        sensors = []
    sensor_ids: list[str] = []
    for index, sen in enumerate(sensors):
        where = f"simulation.sensors[{index}]"
        if not isinstance(sen, dict):
            errors.append(f"{where} must be an object")
            continue
        sid = sen.get("id")
        if not _nonempty_str(sid):
            errors.append(f"{where}.id must be a non-empty string")
        else:
            sensor_ids.append(sid)
        if "sensor_only" in sen and not isinstance(sen["sensor_only"], bool):
            errors.append(f"{where}.sensor_only must be a boolean")
        if sen.get("sensor_only") is not True:
            errors.append(f"{where}.sensor_only must be true (sensors never push bodies)")
        if not _nonempty_str(sen.get("collision_type")):
            errors.append(f"{where}.collision_type is required")

    blade = next((s for s in sensors if isinstance(s, dict) and s.get("id") == "blade"), None)
    if fmt == "A":
        if blade is None:
            errors.append("format A requires the rotating blade in simulation.sensors")
        else:
            required_blade = {
                "sensor_only": True,
                "collision_type": "blade_sensor",
                "body_type": "kinematic",
                "shape": "segment",
                "collision_response": "none",
            }
            for key, expected in required_blade.items():
                if blade.get(key) != expected:
                    errors.append(f"format A blade sensor.{key} must be {expected!r}")
            if blade.get("center") != {"x": 540, "y": 960}:
                errors.append("format A blade centre must be (540, 960)")
            if blade.get("inner_radius_px") != 40:
                errors.append("format A blade must start approximately 40 px off-centre")
            if blade.get("outer_radius_px") != 460:
                errors.append("format A blade must extend to the chamber wall (460 px)")
            if blade.get("initial_angle_deg") != -90:
                errors.append("format A blade must start pointing upward (-90 deg with y down)")
            speed = blade.get("angular_speed_rad_per_s")
            speed_mult = _override_multiplier(spec, "blade_angular_speed_multiplier")
            if not _is_num(speed) or not (1.2 * speed_mult <= float(speed) <= 1.7 * speed_mult):
                if speed_mult == 1.0:
                    errors.append("format A blade angular_speed_rad_per_s must be approximately 1.45")
                else:
                    errors.append(
                        "format A blade angular_speed_rad_per_s must be approximately "
                        f"{1.45 * speed_mult:.2f} for the {speed_mult:g}x user override"
                    )
            _validate_blade_speed_profile(blade, errors)

    filters = sim.get("collision_filters")
    if not isinstance(filters, dict):
        errors.append("simulation.collision_filters must be an object")
    else:
        categories = filters.get("categories")
        masks = filters.get("masks")
        if not isinstance(categories, dict) or not categories:
            errors.append("simulation.collision_filters.categories must be a non-empty object")
        elif not all(_is_int(v) and v > 0 for v in categories.values()):
            errors.append("collision filter category values must be positive integers")
        if not isinstance(masks, dict) or not masks:
            errors.append("simulation.collision_filters.masks must be a non-empty object")
        elif isinstance(categories, dict):
            for key, value in masks.items():
                if key not in categories:
                    errors.append(f"collision filter mask key {key!r} is not a category")
                if not isinstance(value, list) or not value:
                    errors.append(f"collision filter mask {key!r} must be a non-empty list")
                elif any(item not in categories for item in value):
                    errors.append(f"collision filter mask {key!r} references an unknown category")
            if fmt == "A" and "blade_sensor" in masks and masks["blade_sensor"] != ["ball"]:
                errors.append("blade_sensor mask must only detect 'ball' and never push it")

    materials = sim.get("materials")
    if not isinstance(materials, dict) or not materials:
        errors.append("simulation.materials must be a non-empty object")
    elif fmt == "A" and not {"ball", "chamber", "blade"}.issubset(materials):
        errors.append("format A materials must describe ball, chamber and blade")

    rules = sim.get("rules")
    if not isinstance(rules, list) or not rules:
        errors.append("simulation.rules must be a non-empty list")
        rules = []
    rule_ids: list[str] = []
    for index, rule in enumerate(rules):
        where = f"simulation.rules[{index}]"
        if not isinstance(rule, dict):
            errors.append(f"{where} must be an object")
            continue
        for key in ("id", "event", "trigger", "conditions", "action", "queue", "state_changes"):
            if key not in rule:
                errors.append(f"{where}.{key} is required")
        if _nonempty_str(rule.get("id")):
            rule_ids.append(rule["id"])
        if not _nonempty_str(rule.get("event")) or not _nonempty_str(rule.get("trigger")):
            errors.append(f"{where}.event and trigger must be non-empty strings")
        if not isinstance(rule.get("conditions"), dict) or not rule.get("conditions"):
            errors.append(f"{where}.conditions must be a non-empty object")
        if not _nonempty_str(rule.get("action")):
            errors.append(f"{where}.action must be a non-empty string")
        if not _nonempty_str(rule.get("queue")):
            errors.append(f"{where}.queue must be a non-empty string")
        if not isinstance(rule.get("state_changes"), list) or not rule.get("state_changes"):
            errors.append(f"{where}.state_changes must be a non-empty list")
        for key in ("time_seconds", "fixed_time", "timestamp"):
            if key in rule:
                errors.append(f"{where}.{key}: physical events may not be triggered by fixed time")

    if fmt == "A":
        if not {"split_rule", "burst_rule"}.issubset(set(rule_ids)):
            errors.append("format A requires rules with ids 'split_rule' and 'burst_rule'")
        split = next((r for r in rules if isinstance(r, dict) and r.get("id") == "split_rule"), {})
        if split:
            invariants = {
                "blade_contact_mode": "sensor_only",
                "blade_collision_response": "none",
                "sustained_contact_force": False,
                "blade_passes_through": True,
                "splits_into": 2,
            }
            for key, expected in invariants.items():
                if split.get(key) != expected:
                    errors.append(f"split_rule.{key} must be {expected!r}")
            if split.get("event") != "blade_contact_begin":
                errors.append("split_rule.event must be 'blade_contact_begin'")
            cooldown = split.get("cooldown_seconds")
            if not _is_num(cooldown) or not (1.0 <= float(cooldown) <= 1.5):
                errors.append("split_rule.cooldown_seconds must be approximately 1.2 s")
            if split.get("queue") != "apply_after_space_step":
                errors.append("split_rule.queue must be 'apply_after_space_step'")
            conditions = split.get("conditions")
            if isinstance(conditions, dict):
                if conditions.get("contact_begin") is not True:
                    errors.append("split_rule.conditions.contact_begin must be true")
                if "cooldown_seconds" in conditions and conditions["cooldown_seconds"] != cooldown:
                    errors.append("split_rule cooldown values must be consistent")
            for key in ("up_px_per_s", "side_px_per_s"):
                bounds = (split.get("impulse") or {}).get(key) if isinstance(split.get("impulse"), dict) else None
                if not (isinstance(bounds, list) and len(bounds) == 2 and all(_is_num(v) for v in bounds)
                        and 0 <= float(bounds[0]) <= float(bounds[1])):
                    errors.append(f"split_rule.impulse.{key} must be [min, max]")
            bounce_mult = _override_multiplier(spec, "split_bounce_multiplier")
            impulse = split.get("impulse") if isinstance(split.get("impulse"), dict) else {}
            if "up_px_per_s" in impulse and isinstance(impulse.get("up_px_per_s"), list) and len(impulse["up_px_per_s"]) == 2:
                up = impulse["up_px_per_s"]
                if not (
                    550 * bounce_mult <= float(up[0]) <= 700 * bounce_mult
                    and 750 * bounce_mult <= float(up[1]) <= 950 * bounce_mult
                    and up[1] >= up[0]
                ):
                    if bounce_mult == 1.0:
                        errors.append("split_rule up impulse must be approximately 600-850 px/s")
                    else:
                        errors.append(
                            "split_rule up impulse must be approximately "
                            f"{600 * bounce_mult:g}-{850 * bounce_mult:g} px/s for the "
                            f"{bounce_mult:g}x bounce override"
                        )
            if "side_px_per_s" in impulse and isinstance(impulse.get("side_px_per_s"), list) and len(impulse["side_px_per_s"]) == 2:
                side = impulse["side_px_per_s"]
                if not (
                    100 * bounce_mult <= float(side[0]) <= 220 * bounce_mult
                    and 300 * bounce_mult <= float(side[1]) <= 420 * bounce_mult
                    and side[1] >= side[0]
                ):
                    if bounce_mult == 1.0:
                        errors.append("split_rule sideways impulse must be approximately 150-350 px/s")
                    else:
                        errors.append(
                            "split_rule sideways impulse must be approximately "
                            f"{150 * bounce_mult:g}-{350 * bounce_mult:g} px/s for the "
                            f"{bounce_mult:g}x bounce override"
                        )

        burst = next((r for r in rules if isinstance(r, dict) and r.get("id") == "burst_rule"), {})
        if burst:
            if burst.get("event") != "fill_ratio_reaches_threshold":
                errors.append("burst_rule.event must be 'fill_ratio_reaches_threshold'")
            cond = burst.get("conditions") if isinstance(burst.get("conditions"), dict) else {}
            threshold = cond.get("fill_threshold")
            if not _is_num(threshold) or not (0.5 <= float(threshold) <= 0.9):
                errors.append("burst_rule.conditions.fill_threshold must be a measured fill ratio (0.5-0.9)")
            if isinstance(threshold, (int, float)) and isinstance(sensors, list) and isinstance(entities, list) and entities:
                r = entities[0].get("radius_px")
                R = chamber.get("inner_radius_px") if isinstance(chamber, dict) else None
                if _is_num(r) and _is_num(R) and float(r) > 0:
                    needed = math.ceil(float(threshold) * (float(R) / float(r)) ** 2)
                    cap = sim.get("population_cap")
                    if _is_int(cap) and needed > cap:
                        errors.append(
                            f"population_cap {cap} is below the {needed} entities needed to reach fill threshold {threshold}"
                        )
                    max_total = sim.get("max_total_spawned")
                    if _is_num(max_total) and needed > 0 and (2 * needed - 1) > float(max_total):
                        errors.append(
                            f"max_total_spawned {max_total} cannot supply the {2 * needed - 1} spawns "
                            f"needed for {needed} entities (one initial + two per split)"
                        )
            hold = burst.get("post_burst_hold_seconds")
            if not (isinstance(hold, list) and len(hold) == 2 and all(_is_num(v) for v in hold)
                    and 1.5 <= float(hold[0]) <= float(hold[1]) <= 2.5):
                errors.append("burst_rule.post_burst_hold_seconds must be within 1.5-2.5 s")
            b_impulse = burst.get("impulse") if isinstance(burst.get("impulse"), dict) else {}
            for key in ("speed_px_per_s", "sideways_px_per_s", "upward_px_per_s"):
                bounds = b_impulse.get(key)
                if not (isinstance(bounds, list) and len(bounds) == 2 and all(_is_num(v) for v in bounds)):
                    errors.append(f"burst_rule.impulse.{key} must be [min, max]")
            src = burst.get("burst_source_offset")
            if not _vec2(src):
                errors.append("burst_rule.burst_source_offset must be {x, y}")

    counters = sim.get("counters")
    if not isinstance(counters, dict) or not counters:
        errors.append("simulation.counters must be a non-empty object")

    payoff = sim.get("payoff_trigger")
    if not isinstance(payoff, dict):
        errors.append("simulation.payoff_trigger must be an object describing a state condition")
    else:
        if payoff.get("type") != "state_threshold":
            errors.append("simulation.payoff_trigger.type must be 'state_threshold' (never a fixed timestamp)")
        if fmt == "A" and payoff.get("metric") != "fill_ratio":
            errors.append("format A payoff_trigger.metric must be 'fill_ratio'")
        if payoff.get("not_time_based") is not True:
            errors.append("simulation.payoff_trigger.not_time_based must be true")
        for key in ("time_seconds", "fixed_time", "timestamp"):
            if key in payoff:
                errors.append("payoff_trigger must not be driven by a fixed timestamp")

    for key in ("population_cap", "spawn_rate_cap_per_second", "max_total_spawned"):
        val = sim.get(key)
        if not _is_num(val) or float(val) <= 0:
            errors.append(f"simulation.{key} must be a positive number")
    if _is_int(sim.get("population_cap")) and _is_num(sim.get("max_total_spawned")):
        if float(sim["max_total_spawned"]) < float(sim["population_cap"]):
            errors.append("simulation.max_total_spawned must be >= population_cap")
    max_speed = sim.get("max_speed_px_per_second")
    speed_mult = _override_multiplier(spec, "blade_angular_speed_multiplier")
    bounce_mult = _override_multiplier(spec, "split_bounce_multiplier")
    max_speed_cap = 1700.0 * max(speed_mult, bounce_mult)
    if not _is_num(max_speed) or not (0 < float(max_speed) <= max_speed_cap):
        if max_speed_cap == 1700.0:
            errors.append("simulation.max_speed_px_per_second must be within (0, 1700] pre-burst")
        else:
            errors.append(
                "simulation.max_speed_px_per_second must be within "
                f"(0, {max_speed_cap:g}] pre-burst for the user override"
            )
    if _is_num(sim.get("min_entity_radius_px")) and isinstance(entities, list) and entities:
        if entities[0].get("radius_px") != sim.get("min_entity_radius_px"):
            errors.append("simulation.min_entity_radius_px must match the entity radius")
    if not _is_num(sim.get("min_entity_radius_px")) or float(sim["min_entity_radius_px"]) <= 0:
        errors.append("simulation.min_entity_radius_px must be > 0")
    if not _is_num(sim.get("min_wall_thickness_px")) or float(sim["min_wall_thickness_px"]) < 20:
        errors.append("simulation.min_wall_thickness_px must be >= 20 px (no leaky thin walls)")
    if isinstance(chamber, dict) and isinstance(chamber.get("wall_thickness_px"), (int, float)) and _is_num(sim.get("min_wall_thickness_px")):
        if float(chamber["wall_thickness_px"]) < float(sim["min_wall_thickness_px"]):
            errors.append("chamber wall_thickness_px is below simulation.min_wall_thickness_px")
    if sim.get("sleeping") is not False:
        errors.append("simulation.sleeping must be false while active splitting")

    queue = sim.get("rule_queue")
    if not isinstance(queue, dict):
        errors.append("simulation.rule_queue must be an object")
    else:
        if not _nonempty_str(queue.get("applied_after")):
            errors.append("simulation.rule_queue.applied_after is required")
        forbidden = queue.get("forbidden_inside_callback")
        if not isinstance(forbidden, list) or not forbidden or not all(_nonempty_str(x) for x in forbidden):
            errors.append("simulation.rule_queue.forbidden_inside_callback must be a non-empty list")

    search = sim.get("seed_search")
    if not isinstance(search, dict):
        errors.append("simulation.seed_search must be an object")
    else:
        for key in ("seed_start", "seed_end"):
            if not _is_int(search.get(key)):
                errors.append(f"simulation.seed_search.{key} must be an integer")
        if _is_int(search.get("seed_start")) and _is_int(search.get("seed_end")):
            if search["seed_end"] < search["seed_start"]:
                errors.append("simulation.seed_search.seed_end must be >= seed_start")
            seed = spec.get("seed")
            if _is_int(seed) and not (search["seed_start"] <= seed <= search["seed_end"]):
                errors.append("spec.seed must lie inside simulation.seed_search range")
        thresholds = search.get("acceptance_thresholds")
        if not isinstance(thresholds, dict) or not thresholds:
            errors.append("simulation.seed_search.acceptance_thresholds must be a non-empty object")
        weights = search.get("scoring_weights")
        if not isinstance(weights, dict) or not weights:
            errors.append("simulation.seed_search.scoring_weights must be a non-empty object")
        elif not all(_is_num(v) for v in weights.values()):
            errors.append("seed_search.scoring_weights values must be numbers")
        elif abs(sum(float(v) for v in weights.values()) - 1.0) > 0.01:
            errors.append("simulation.seed_search.scoring_weights must sum to 1.0")
        reasons = search.get("rejection_reasons")
        if not isinstance(reasons, list) or len(reasons) < 3 or not all(_nonempty_str(x) for x in reasons):
            errors.append("simulation.seed_search.rejection_reasons must list at least 3 explicit reasons")

    bake = sim.get("bake")
    if not isinstance(bake, dict):
        errors.append("simulation.bake must be an object")
    else:
        for key in ("format", "state_hash"):
            if not _nonempty_str(bake.get(key)):
                errors.append(f"simulation.bake.{key} is required")
        if not _is_int(bake.get("precision_decimals")) or not (3 <= bake["precision_decimals"] <= 9):
            errors.append("simulation.bake.precision_decimals must be 3-9")
        for key in ("include_rotations", "include_generations", "include_entity_ids"):
            if bake.get(key) is not True:
                errors.append(f"simulation.bake.{key} must be true")

    renderer = sim.get("renderer")
    if not isinstance(renderer, dict):
        errors.append("simulation.renderer must be an object")
    else:
        if renderer.get("consumes") != "bake_only":
            errors.append("simulation.renderer.consumes must be 'bake_only'")
        if renderer.get("no_text_overlays") is not True:
            errors.append("simulation.renderer.no_text_overlays must be true unless text was explicitly requested")
        if renderer.get("effects_must_not_hide_physics") is not True:
            errors.append("simulation.renderer.effects_must_not_hide_physics must be true")
        if not _nonempty_str(renderer.get("theme_module")):
            errors.append("simulation.renderer.theme_module must name the Gate 2 asset module")
        draw_order = renderer.get("draw_order")
        if not isinstance(draw_order, list) or len(draw_order) < 3 or not all(_nonempty_str(x) for x in draw_order):
            errors.append("simulation.renderer.draw_order must list at least 3 layers")
        elif fmt == "A":
            required_layers = ("chamber", "blade", "balls")
            if not all(layer in draw_order for layer in required_layers):
                errors.append(
                    "format A renderer.draw_order must include chamber, blade and balls"
                )
            elif draw_order.index("blade") > draw_order.index("balls"):
                errors.append(
                    "format A renderer.draw_order must draw the blade behind the balls"
                )
        if not _is_int(renderer.get("supersampling")) or not (1 <= renderer["supersampling"] <= 4):
            errors.append("simulation.renderer.supersampling must be 1-4")

    audio = sim.get("audio")
    if not isinstance(audio, dict):
        errors.append("simulation.audio must be an object")
    else:
        if audio.get("event_driven") is not True:
            errors.append("simulation.audio.event_driven must be true")
        if audio.get("music") is not False or audio.get("voiceover") is not False:
            errors.append("default audio must have no music and no voiceover")
        if audio.get("sample_rate") != 48000 or audio.get("channels") != 2:
            errors.append("simulation.audio must be 48 kHz stereo")
        voices = audio.get("max_simultaneous_voices")
        if not _is_int(voices) or not (6 <= voices <= 10):
            errors.append("simulation.audio.max_simultaneous_voices must be 6-10")
        target = audio.get("loudness_target_lufs")
        if not _is_num(target) or abs(float(target) + 14.0) > 0.6:
            errors.append("simulation.audio.loudness_target_lufs must be approximately -14 LUFS")
        peak = audio.get("true_peak_max_dbtp")
        if not _is_num(peak) or not (-6.0 <= float(peak) <= -1.5):
            errors.append("simulation.audio.true_peak_max_dbtp must be <= -1.5 dBTP")
        bitrate = audio.get("aac_bitrate_bps")
        if not _is_int(bitrate) or not (160000 <= bitrate <= 192000):
            errors.append("simulation.audio.aac_bitrate_bps must be 160000-192000")
        if audio.get("sound_only_for_accepted_events") is not True:
            errors.append("simulation.audio.sound_only_for_accepted_events must be true")


def _validate_rendering(spec: dict[str, Any], errors: list[str]) -> None:
    rendering = spec.get("rendering")
    if not isinstance(rendering, dict):
        errors.append("rendering must be an object")
        return
    _check_keys(rendering, RENDERING_KEYS, RENDERING_KEYS, "rendering", errors)
    if rendering.get("camera") != "static_centered_no_drift":
        errors.append("rendering.camera must be 'static_centered_no_drift'")
    canvas = rendering.get("canvas")
    if canvas != {"width": 1080, "height": 1920}:
        errors.append("rendering.canvas must be {width: 1080, height: 1920}")
    if rendering.get("fps") != 30:
        errors.append("rendering.fps must be 30")
    if rendering.get("color_space") != "bt709_sdr":
        errors.append("rendering.color_space must be 'bt709_sdr'")
    if rendering.get("antialiased") is not True:
        errors.append("rendering.antialiased must be true")
    if rendering.get("no_text_overlays") is not True:
        errors.append("rendering.no_text_overlays must be true by default")
    if not _nonempty_str(rendering.get("visual_world")):
        errors.append("rendering.visual_world is required")


def _validate_export(spec: dict[str, Any], errors: list[str]) -> None:
    export = spec.get("export")
    if not isinstance(export, dict):
        errors.append("export must be an object")
        return
    _check_keys(export, EXPORT_KEYS, EXPORT_KEYS, "export", errors)
    expected = {
        "container": "mp4",
        "video_codec": "h264",
        "profile": "high",
        "width": 1080,
        "height": 1920,
        "fps": 30,
        "pixel_format": "yuv420p",
        "progressive": True,
        "square_pixels": True,
        "color_space": "bt709",
        "faststart": True,
        "audio_codec": "aac",
        "audio_sample_rate": 48000,
        "audio_channels": 2,
    }
    for key, value in expected.items():
        if export.get(key) != value:
            errors.append(f"export.{key} must be {value!r}")
    crf = export.get("crf")
    if not _is_int(crf) or not (18 <= crf <= 20):
        errors.append("export.crf must be 18-20")
    crf_range = export.get("crf_range")
    if crf_range != [18, 20]:
        errors.append("export.crf_range must be [18, 20]")
    bitrate = export.get("audio_bitrate_bps")
    if not _is_int(bitrate) or not (160000 <= bitrate <= 192000):
        errors.append("export.audio_bitrate_bps must be 160000-192000")
    dur_range = export.get("duration_seconds_range")
    fmt = spec.get("sub_format")
    allowed = _effective_duration_range(spec, fmt)
    if not (isinstance(dur_range, list) and len(dur_range) == 2 and all(_is_num(x) for x in dur_range)):
        errors.append("export.duration_seconds_range must be [min, max]")
    else:
        lo, hi = float(dur_range[0]), float(dur_range[1])
        if lo < allowed[0] - 1e-9 or hi > allowed[1] + 1e-9:
            errors.append(f"export.duration_seconds_range must fit sub-format {fmt} range {allowed}")
        duration = spec.get("duration_seconds")
        if _is_num(duration) and not (lo <= float(duration) <= hi):
            errors.append("spec.duration_seconds must lie within export.duration_seconds_range")


def _validate_qa(spec: dict[str, Any], errors: list[str]) -> None:
    qa = spec.get("qa")
    if not isinstance(qa, dict):
        errors.append("qa must be an object")
        return
    _check_keys(qa, QA_KEYS, QA_KEYS, "qa", errors)
    if qa.get("pass_score") != 85:
        errors.append("qa.pass_score must be 85")
    if qa.get("min_category_fraction") != 0.6:
        errors.append("qa.min_category_fraction must be 0.6")
    if qa.get("critical_defect_allowed") is not False:
        errors.append("qa.critical_defect_allowed must be false")
    pct = qa.get("contact_sheet_percentages")
    required_pct = [0, 5, 10, 25, 50, 75, 90, 95, 100]
    if not isinstance(pct, list) or any(p not in pct for p in required_pct):
        errors.append("qa.contact_sheet_percentages must include 0,5,10,25,50,75,90,95,100")
    weights = qa.get("score_weights")
    if not isinstance(weights, dict) or weights != QA_SCORE_WEIGHTS:
        errors.append(f"qa.score_weights must equal the Section 4 Phase 8 rubric {QA_SCORE_WEIGHTS}")
    rejections = qa.get("automatic_rejections")
    if not isinstance(rejections, list) or len(rejections) < 9 or not all(_nonempty_str(x) for x in rejections):
        errors.append("qa.automatic_rejections must list all automatic rejection conditions")


def validate_spec(spec: Any) -> list[str]:
    """Return a list of schema/contract errors (empty means valid)."""
    errors: list[str] = []
    if not isinstance(spec, dict):
        return ["spec must be a JSON object"]

    _check_keys(spec, TOP_LEVEL_REQUIRED, TOP_LEVEL_ALLOWED, "spec", errors)
    _validate_user_overrides(spec, errors)

    if spec.get("spec_version") != 2:
        errors.append("spec_version must be 2")
    if not _nonempty_str(spec.get("video_id")):
        errors.append("video_id must be a non-empty string")
    if not _nonempty_str(spec.get("title")):
        errors.append("title must be a non-empty string")
    fmt = spec.get("sub_format")
    if fmt not in VALID_FORMATS:
        errors.append("sub_format must be one of A, B, C, D, E, F, G, H")
        fmt = "?"
    if spec.get("on_screen_text") is not False:
        errors.append(
            "on_screen_text must be false: no title/caption/number/watermark overlay by default "
            "(requires explicit user request to change this core rule)"
        )

    for key in (
        "concept_one_line", "theme", "viewer_experience", "visual_hook",
        "progression", "payoff_image", "originality", "container", "mover",
        "objects", "ending_payoff", "audio_plan",
    ):
        if not _nonempty_str(spec.get(key)):
            errors.append(f"{key} must be a non-empty string")

    _validate_visual_design(spec, errors)

    palette = spec.get("palette")
    if not isinstance(palette, list) or not (5 <= len(palette) <= 6):
        errors.append("palette must contain 5 to 6 hex colours")
    elif not all(isinstance(c, str) and HEX_RE.match(c) for c in palette):
        errors.append("palette entries must be hex colours")
    if not (isinstance(spec.get("background"), str) and HEX_RE.match(spec["background"])):
        errors.append("background must be a hex colour")

    changed = spec.get("changed_surface_elements")
    if not isinstance(changed, list):
        errors.append("changed_surface_elements must be a list")
    else:
        good = [c for c in changed if _nonempty_str(c)]
        if len(good) < 3 or len(set(good)) != len(good):
            errors.append("changed_surface_elements must list at least 3 distinct surface changes")

    changed_rules = spec.get("changed_rule_numbers")
    if not isinstance(changed_rules, dict) or len(changed_rules) < 3:
        errors.append("changed_rule_numbers must record at least 3 own rule parameter values")
    elif not all(_is_num(v) for v in changed_rules.values()):
        errors.append("changed_rule_numbers values must be numbers")

    duration = spec.get("duration_seconds")
    if not _is_num(duration):
        errors.append("duration_seconds must be a number")
    else:
        allowed = _effective_duration_range(spec, fmt)
        if not (allowed[0] <= float(duration) <= allowed[1]):
            errors.append(f"duration_seconds must be within {allowed} for sub-format {fmt}")

    if spec.get("width") != 1080 or spec.get("height") != 1920:
        errors.append("width must be 1080 and height must be 1920")
    if spec.get("fps") != 30:
        errors.append("fps must be exactly 30")
    if not _is_int(spec.get("seed")):
        errors.append("seed must be an integer")

    if fmt in ("E", "H") and not _nonempty_str(spec.get("single_variable")):
        errors.append(f"single_variable is required for sub-format {fmt}")
    if fmt == "G" and spec.get("flat_2d") is not True:
        errors.append("flat_2d must be true for sub-format G (3D needs separate approval)")

    script_name = spec.get("script_name")
    if not _nonempty_str(script_name) or not script_name.endswith(".py"):
        errors.append("script_name must end with .py")
    output_name = spec.get("output_name")
    if not _nonempty_str(output_name) or not output_name.endswith(".mp4"):
        errors.append("output_name must end with .mp4")

    _validate_simulation(spec, errors)
    _validate_rendering(spec, errors)
    _validate_export(spec, errors)
    _validate_qa(spec, errors)
    return errors
