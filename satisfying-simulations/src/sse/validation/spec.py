"""V2 JSON specification validator for the Satisfying Simulation Engine.

The rules come from Sections 1-3 and 6-8 of the authoritative runbook:

* ``spec_version`` is 2 and all unknown/missing fields are rejected.
* Default format A is the Pymunk 7 sword splitter with sensor-only blade,
  one-ball gravity opening, event-driven split rule, measured fill threshold and
  a queued burst transition. Timed/faked physical triggers are rejected.
* No on-screen text by default.
* Exact 1080x1920, 30 fps, H.264 High/yuv420p/BT.709 faststart export target.

Numeric policy (Adarsh, 2026-12-23): Adarsh controls the physics.
The validator checks only genuine sanity (finite numbers, positive
where a quantity must be positive, restitution/friction 0-1.5,
fill threshold within (0, 1]). Arbitrary aesthetic bounds such as
restitution 0.55-0.92 (invented in this file, 2026-12-22) are gone.
"""
from __future__ import annotations

import math
import re
from typing import Any

from sse.mechanics import MOVER_CONTRACTS, mover_contract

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
TOP_LEVEL_OPTIONAL = {"single_variable", "flat_2d", "user_overrides", "music", "payoff_tuning", "overlay"}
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
VISUAL_DESIGN_OPTIONAL_KEYS = {"asset_id", "asset_detail", "generation_colors"}

SIMULATION_KEYS = {
    "engine", "engine_version", "dimension", "world_units", "timestep_seconds",
    "gravity", "initial_entity_count", "initial_position",
    "initial_velocity_px_per_second", "entities", "colliders", "sensors",
    "collision_filters", "materials", "rules", "counters", "payoff_trigger",
    "population_cap", "spawn_rate_cap_per_second", "max_total_spawned",
    "max_speed_px_per_second", "min_entity_radius_px", "min_wall_thickness_px",
    "sleeping", "rule_queue", "seed_search", "bake", "renderer", "audio",
}
SIMULATION_OPTIONAL_KEYS = {"mover", "initial_velocity_random", "zero_gravity", "formation"}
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


def _range2(value: Any, *, min_value: float | None = None) -> bool:
    """[min, max] finite numbers with min <= max (and min >= min_value)."""
    return (
        isinstance(value, list)
        and len(value) == 2
        and all(_is_num(v) for v in value)
        and float(value[0]) <= float(value[1])
        and (min_value is None or float(value[0]) >= min_value)
    )


def _validate_payoff_tuning(spec: dict[str, Any], errors: list[str]) -> None:
    """Optional top-level payoff_tuning metadata (auto mover-speed tuning).

    Written by sse.simulation.payoff_tuning; absent = untuned spec.
    Sanity only: the recorded attempts/chosen values are provenance,
    never a physics trigger (burst stays fill-threshold driven).
    """
    if "payoff_tuning" not in spec or spec.get("payoff_tuning") is None:
        return
    tuning = spec.get("payoff_tuning")
    if not isinstance(tuning, dict):
        errors.append("payoff_tuning must be an object")
        return
    allowed = {
        "enabled", "method", "seed", "target_window_seconds",
        "first_split_window_seconds", "max_burst_seconds", "payoff_pass",
        "grid_multipliers", "attempts",
        "chosen_multiplier", "chosen_ball_speed_multiplier",
        "chosen_mover_speed", "chosen_burst_seconds",
        "chosen_first_split_seconds", "chosen_peak_entity_count",
        "base_mover_speed", "mover_speed_field", "music_evaluated_as_final",
        "tunneling_cap_multiplier", "status",
        # Beat-drop 4x provenance (2026-12-24).
        "pre_drop_mover_speed_rad_per_s",
        "post_drop_mover_speed_rad_per_s", "post_drop_speed_ratio",
        "post_drop_speed_multiplier", "chosen_cooldown_seconds",
        "chosen_initial_angle_deg", "search_note",
        "packed_capacity_count", "burst_packed_percent",
        "packed_percent_threshold", "packing_fraction",
        "measured_phase_pre_rad_per_s",
        "measured_phase_post_rad_per_s", "measured_phase_ratio",
        # Per-beat escalation provenance (2026-12-24 v6).
        "beat_escalation_factor_per_beat",
        "final_mover_speed_rad_per_s",
        "final_speed_ratio_vs_pre_drop",
        "final_speed_ratio_vs_drop",
        "measured_phase_mid_rad_per_s",
        "measured_phase_pre_burst_rad_per_s",
        # Dramatic bounce + ball escalation provenance (v9).
        "ball_speed_escalation_factor_per_beat",
        "final_ball_speed_factor",
        "measured_ball_mean_speed_early_px_per_s",
        "measured_ball_mean_speed_mid_px_per_s",
        "measured_ball_mean_speed_pre_burst_px_per_s",
        "measured_ball_p90_speed_pre_burst_px_per_s",
        "measured_child_speed_ratio_median",
        # Formation drop provenance (2026-12-24).
        "formation_shape", "formation_balls", "hold_seconds",
        "drop_time_s", "reform_at_seconds", "reformed_seconds",
        "drop_height_px", "first_landing_seconds", "end_seconds",
    }
    unknown = sorted(set(tuning) - allowed)
    if unknown:
        errors.append(f"payoff_tuning has unknown fields: {unknown}")
    if "enabled" in tuning and not isinstance(tuning["enabled"], bool):
        errors.append("payoff_tuning.enabled must be a boolean")
    if "seed" in tuning and tuning["seed"] is not None and not _is_int(tuning["seed"]):
        errors.append("payoff_tuning.seed must be an integer or null")
    if "target_window_seconds" in tuning and not _range2(
            tuning["target_window_seconds"], min_value=0.0):
        errors.append("payoff_tuning.target_window_seconds must be [min, max] >= 0")
    if "first_split_window_seconds" in tuning and not _range2(
            tuning["first_split_window_seconds"], min_value=0.0):
        errors.append(
            "payoff_tuning.first_split_window_seconds must be [min, max] >= 0")
    if "payoff_pass" in tuning and not isinstance(tuning["payoff_pass"], bool):
        errors.append("payoff_tuning.payoff_pass must be a boolean")
    for key in ("max_burst_seconds", "chosen_multiplier",
                "chosen_ball_speed_multiplier", "chosen_mover_speed",
                "chosen_burst_seconds", "chosen_first_split_seconds",
                "base_mover_speed", "tunneling_cap_multiplier",
                "pre_drop_mover_speed_rad_per_s",
                "post_drop_mover_speed_rad_per_s",
                "post_drop_speed_ratio", "post_drop_speed_multiplier",
                "chosen_cooldown_seconds", "chosen_initial_angle_deg",
                "beat_escalation_factor_per_beat",
                "final_mover_speed_rad_per_s",
                "final_speed_ratio_vs_pre_drop",
                "final_speed_ratio_vs_drop",
                "measured_phase_mid_rad_per_s",
                "measured_phase_pre_burst_rad_per_s",
                "ball_speed_escalation_factor_per_beat",
                "final_ball_speed_factor",
                "measured_ball_mean_speed_early_px_per_s",
                "measured_ball_mean_speed_mid_px_per_s",
                "measured_ball_mean_speed_pre_burst_px_per_s",
                "measured_ball_p90_speed_pre_burst_px_per_s",
                "measured_child_speed_ratio_median"):
        if key in tuning and tuning[key] is not None and not _is_num(tuning[key]):
            errors.append(f"payoff_tuning.{key} must be a finite number or null")
    if "chosen_peak_entity_count" in tuning and tuning["chosen_peak_entity_count"] is not None \
            and not _is_int(tuning["chosen_peak_entity_count"]):
        errors.append("payoff_tuning.chosen_peak_entity_count must be an integer or null")
    grid = tuning.get("grid_multipliers")
    if grid is not None and not (
            isinstance(grid, list) and grid
            and all(_is_num(v) and float(v) > 0 for v in grid)):
        errors.append("payoff_tuning.grid_multipliers must be positive numbers")
    attempts = tuning.get("attempts")
    if attempts is not None and not (
            isinstance(attempts, list)
            and all(isinstance(a, dict) for a in attempts)):
        errors.append("payoff_tuning.attempts must be a list of objects")
    for key in ("method", "mover_speed_field", "status"):
        if key in tuning and tuning[key] is not None and not _nonempty_str(tuning[key]):
            errors.append(f"payoff_tuning.{key} must be a non-empty string or null")
    if "music_evaluated_as_final" in tuning and not isinstance(
            tuning["music_evaluated_as_final"], bool):
        errors.append("payoff_tuning.music_evaluated_as_final must be a boolean")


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
    if _is_num(value) and float(value) > 0:
        return float(value)
    return 1.0


def _effective_duration_range(spec: dict[str, Any], fmt: str) -> tuple[float, float]:
    # No fixed duration window (Adarsh, 2026-12-23): duration is his
    # choice; only positivity is sanity-checked where it is used.
    return (0.0, math.inf)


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
    for key in ("blade_angular_speed_multiplier", "split_bounce_multiplier"):
        value = overrides.get(key)
        if not _is_num(value) or float(value) <= 0:
            errors.append(f"user_overrides.{key} must be a positive finite number")

MUSIC_KEYS = {
    "enabled", "reason", "track_id", "title", "artist", "credit_text", "source",
    "file_path", "bpm", "beat_times", "sync_mode", "pulse_strength",
    "rotations_per_beat", "song_volume", "click_volume", "start_offset_s",
    # Music volume envelope (2026-12-24); optional for legacy specs,
    # absent = on with pre-drop 0.70 / post-drop 1.0 (see sse.music).
    "volume_envelope", "calm_volume_factor", "chaos_volume_factor",
    # Calm -> chaos segment (2026-12-23); all optional for legacy specs.
    "intensity_curve", "onset_density_curve", "bass_curve", "drop_mode",
    "drop_behaviour", "buildup_s", "pre_drop_volume_factor",
    "post_drop_volume_factor", "post_drop_speed_multiplier",
    "pre_drop_mover_speed_rad_per_s",
    "post_drop_mover_speed_rad_per_s", "post_drop_speed_ratio",
    "speed_ramp_s", "pre_drop_pulse_factor",
    # Per-beat escalation after drop (2026-12-24 v6).
    "beat_escalation_enabled", "beat_escalation_factor_per_beat",
    "beat_escalation_ramp_s",
    "beat_escalation_max_mover_speed_rad_per_s",
    "beat_escalation_beat_times_video_s", "beat_escalation_table",
    "final_mover_speed_rad_per_s", "final_speed_ratio_vs_pre_drop",
    "final_speed_ratio_vs_drop",
    # Ball-speed escalation after drop (2026-12-24 v9).
    "ball_speed_escalation_enabled",
    "ball_speed_escalation_factor_per_beat",
    "ball_speed_escalation_ramp_s",
    "ball_speed_escalation_max_factor",
    "final_ball_speed_factor",
    "calm_multiplier", "chaos_multiplier", "drop_time_s",
    "drop_target_min_s", "drop_target_max_s", "calm_score",
    "chaos_score", "intensity_ratio", "segment_score", "segment_rank",
    "drop_confidence", "drop_novelty", "drop_bass_jump",
    "drop_onset_jump", "drop_buildup", "drop_downbeat",
}
MUSIC_SYNC_MODES = ("calm-chaos", "pulse", "bpm", "splits")


def _validate_music(spec: dict[str, Any], errors: list[str]) -> None:
    """Optional spec.music block; absent = disabled (legacy specs valid).

    Sanity only, no arbitrary bounds: finite numbers, volumes >= 0,
    beat_times sorted finite >= 0, known sync_mode. When enabled, a
    file_path is required, bpm mode needs bpm > 0, and pulse/splits
    need beat_times (otherwise sync would silently do nothing).
    """
    if "music" not in spec or spec.get("music") is None:
        return
    music = spec.get("music")
    if not isinstance(music, dict):
        errors.append("music must be an object")
        return
    _check_keys(music, set(), MUSIC_KEYS, "music", errors)
    enabled = music.get("enabled", False)
    if not isinstance(enabled, bool):
        errors.append("music.enabled must be a boolean")
        enabled = False
    for key in ("reason", "track_id", "title", "artist", "credit_text", "source", "file_path"):
        if key in music and not isinstance(music[key], str):
            errors.append(f"music.{key} must be a string")
    sync_mode = music.get("sync_mode", "calm-chaos")
    if sync_mode not in MUSIC_SYNC_MODES:
        errors.append(f"music.sync_mode must be one of {MUSIC_SYNC_MODES}")
    bpm = music.get("bpm")
    if bpm is not None and (not _is_num(bpm) or float(bpm) <= 0):
        errors.append("music.bpm must be a positive finite number")
    beats = music.get("beat_times", [])
    if not isinstance(beats, list) or not all(
        _is_num(b) and float(b) >= 0 for b in beats
    ):
        errors.append("music.beat_times must be a list of finite numbers >= 0")
    elif any(float(beats[i]) > float(beats[i + 1]) for i in range(len(beats) - 1)):
        errors.append("music.beat_times must be sorted ascending")
    if "volume_envelope" in music and not isinstance(
            music["volume_envelope"], bool):
        errors.append("music.volume_envelope must be a boolean")
    if "drop_behaviour" in music and music["drop_behaviour"] not in (
            "beat-drop", "gradual"):
        errors.append(
            "music.drop_behaviour must be 'beat-drop' or 'gradual'")
    for key in ("song_volume", "click_volume",
                "calm_volume_factor", "chaos_volume_factor",
                "pre_drop_volume_factor", "post_drop_volume_factor",
                "pre_drop_pulse_factor"):
        if key in music and (not _is_num(music[key]) or float(music[key]) < 0):
            errors.append(f"music.{key} must be a finite number >= 0")
    for key in ("pulse_strength", "rotations_per_beat", "start_offset_s"):
        if key in music and not _is_num(music[key]):
            errors.append(f"music.{key} must be a finite number")
    if music.get("start_offset_s") is not None and _is_num(music.get("start_offset_s")) \
            and float(music["start_offset_s"]) < 0:
        errors.append("music.start_offset_s must be >= 0")
    for key in ("buildup_s", "speed_ramp_s"):
        if key in music and (not _is_num(music[key])
                             or float(music[key]) <= 0):
            errors.append(f"music.{key} must be a positive finite number")
    for key in ("intensity_curve", "onset_density_curve", "bass_curve"):
        curve = music.get(key, [])
        if not isinstance(curve, list) or not all(
            _is_num(v) and float(v) >= 0 for v in curve
        ):
            errors.append(f"music.{key} must be a list of finite numbers >= 0")
    if "drop_mode" in music and not isinstance(music["drop_mode"], bool):
        errors.append("music.drop_mode must be a boolean")
    for key in ("calm_multiplier", "chaos_multiplier",
                "post_drop_speed_multiplier",
                "pre_drop_mover_speed_rad_per_s",
                "post_drop_mover_speed_rad_per_s",
                "post_drop_speed_ratio",
                "beat_escalation_factor_per_beat",
                "beat_escalation_ramp_s",
                "beat_escalation_max_mover_speed_rad_per_s",
                "final_mover_speed_rad_per_s",
                "final_speed_ratio_vs_pre_drop",
                "final_speed_ratio_vs_drop"):
        if key in music and music[key] is not None and (
                not _is_num(music[key]) or float(music[key]) <= 0):
            errors.append(f"music.{key} must be a positive finite number")
    for key in ("drop_time_s", "calm_score", "chaos_score",
                "intensity_ratio", "segment_score", "drop_confidence",
                "drop_novelty", "drop_bass_jump", "drop_onset_jump",
                "drop_buildup", "drop_downbeat"):
        value = music.get(key)
        if value is not None and not _is_num(value):
            errors.append(f"music.{key} must be a finite number or null")
    if music.get("drop_time_s") is not None and _is_num(music.get("drop_time_s")) \
            and float(music["drop_time_s"]) < 0:
        errors.append("music.drop_time_s must be >= 0")
    for key in ("drop_target_min_s", "drop_target_max_s"):
        if key in music and (not _is_num(music[key])
                             or float(music[key]) < 0):
            errors.append(f"music.{key} must be a finite number >= 0")
    if (_is_num(music.get("drop_target_min_s"))
            and _is_num(music.get("drop_target_max_s"))
            and float(music["drop_target_min_s"])
            > float(music["drop_target_max_s"])):
        errors.append("music.drop_target_min_s must be <= drop_target_max_s")
    rank = music.get("segment_rank")
    if rank is not None and (not _is_int(rank) or rank < 0):
        errors.append("music.segment_rank must be an integer >= 0 or null")
    # Beat-drop speed/volume rule (Adarsh, 2026-12-24): when music
    # with a chosen drop is present, post-drop mover speed must be
    # at least 4x the actual pre-drop speed (recorded pre/post
    # speeds + ratio must agree with the spec base mover speed),
    # and music volume must be exactly 0.70 pre-drop / 1.00
    # post-drop (build-up ramp 0.70 -> 1.00 approaching the drop
    # is the envelope's job; the recorded factors are exact).
    if enabled and music.get("drop_time_s") is not None \
            and music.get("drop_mode") is not False:
        calm = float(music.get("calm_multiplier", 0.65)) \
            if _is_num(music.get("calm_multiplier", 0.65)) else 0.65
        chaos = float(music.get("chaos_multiplier", 2.6)) \
            if _is_num(music.get("chaos_multiplier", 2.6)) else 2.6
        mult = music.get("post_drop_speed_multiplier")
        if not _is_num(mult) or float(mult) < 4.0:
            errors.append(
                "music.post_drop_speed_multiplier must be >= 4.0 "
                "when music/drop is present (post-drop mover speed "
                "at least 4x pre-drop)")
        if calm <= 0 or chaos / calm < 4.0 - 1e-9:
            errors.append(
                "music chaos_multiplier/calm_multiplier must be "
                ">= 4.0 when music/drop is present "
                f"(got calm={calm}, chaos={chaos}, "
                f"ratio={chaos / calm if calm else 0:.4f})")
        for key, exact in (("pre_drop_volume_factor", 0.70),
                           ("calm_volume_factor", 0.70),
                           ("post_drop_volume_factor", 1.0),
                           ("chaos_volume_factor", 1.0)):
            value = music.get(key, exact)
            if not _is_num(value) or abs(float(value) - exact) > 1e-9:
                errors.append(
                    f"music.{key} must be exactly {exact} when "
                    "music/drop is present (70% pre-drop, "
                    "100% post-drop)")
        # Per-beat escalation (Adarsh, 2026-12-24 v6): speed
        # must keep increasing on every beat after the drop
        # until burst, not stay at the 4x drop value.
        if music.get("beat_escalation_enabled") is not True:
            errors.append(
                "music.beat_escalation_enabled must be true when "
                "music/drop is present (per-beat speed escalation "
                "after the drop until burst)")
        esc_factor = music.get("beat_escalation_factor_per_beat")
        if not _is_num(esc_factor) or float(esc_factor) < 1.01:
            errors.append(
                "music.beat_escalation_factor_per_beat must be "
                ">= 1.01 when music/drop is present (speed "
                "increases a little on every beat after drop)")
        esc_cap = music.get(
            "beat_escalation_max_mover_speed_rad_per_s")
        if not _is_num(esc_cap) or float(esc_cap) < 1.2:
            errors.append(
                "music.beat_escalation_max_mover_speed_rad_per_s "
                "must be >= 1.2 when music/drop is present")
        final_speed = music.get("final_mover_speed_rad_per_s")
        post_speed = music.get("post_drop_mover_speed_rad_per_s")
        if not _is_num(final_speed):
            errors.append(
                "music must record final_mover_speed_rad_per_s "
                "(per-beat escalation final speed at burst)")
        elif _is_num(post_speed) and \
                float(final_speed) <= float(post_speed):
            errors.append(
                "music.final_mover_speed_rad_per_s must exceed "
                "post_drop_mover_speed_rad_per_s (speed keeps "
                "increasing after the drop, not flat)")
        table = music.get("beat_escalation_table")
        if not isinstance(table, list) or len(table) < 3 or \
                not all(isinstance(r, dict) for r in table):
            errors.append(
                "music.beat_escalation_table must record the "
                "per-beat speed table from drop to burst")
        else:
            speeds = [r.get("speed_rad_per_s") for r in table]
            times = [r.get("time_s") for r in table]
            if not all(_is_num(v) for v in speeds + times):
                errors.append(
                    "music.beat_escalation_table rows must have "
                    "numeric time_s and speed_rad_per_s")
            elif any(float(speeds[i]) > float(speeds[i + 1]) + 1e-9
                     for i in range(len(speeds) - 1)) or \
                    float(speeds[-1]) <= float(speeds[0]):
                errors.append(
                    "music.beat_escalation_table speeds must be "
                    "monotonic increasing, final above drop speed")
        # Recorded actual speeds must match base * calm/chaos.
        sim = spec.get("simulation") or {}
        mover = sim.get("mover") or {}
        base = mover.get("angular_speed_rad_per_s",
                         mover.get("frequency_hz"))
        if not _is_num(base):
            blade = next(
                (x for x in (sim.get("sensors") or [])
                 if isinstance(x, dict) and x.get("id") == "blade"),
                None)
            base = (blade or {}).get("angular_speed_rad_per_s")
        pre = music.get("pre_drop_mover_speed_rad_per_s")
        post = music.get("post_drop_mover_speed_rad_per_s")
        ratio = music.get("post_drop_speed_ratio")
        if not (_is_num(pre) and _is_num(post) and _is_num(ratio)):
            errors.append(
                "music must record pre_drop_mover_speed_rad_per_s, "
                "post_drop_mover_speed_rad_per_s and "
                "post_drop_speed_ratio when music/drop is present")
        else:
            if float(ratio) < 4.0 - 1e-9:
                errors.append(
                    "music.post_drop_speed_ratio must be >= 4.0")
            # Absolute post-drop floor: 4x of a very slow pre-drop
            # speed still looks static (v4: 0.47-0.57 rad/s).
            # Angular movers must reach >= 1.2 rad/s post-drop.
            if "angular_speed_rad_per_s" in mover or \
                    mover.get("kind") in ("radial_sweep", "gear_ball"):
                if float(post) < 1.2 - 1e-9:
                    errors.append(
                        "music.post_drop_mover_speed_rad_per_s must "
                        "be >= 1.2 rad/s for angular movers when "
                        "music/drop is present (4x ratio alone at "
                        f"a slow base reads as no increase; got "
                        f"{float(post):.4f})")
            if float(pre) > 0 and abs(
                    float(post) / float(pre) - float(ratio)) > 1e-3:
                errors.append(
                    "music.post_drop_speed_ratio must equal "
                    "post/pre recorded mover speeds")
            if _is_num(base) and float(base) != 0:
                if abs(float(pre) - abs(float(base)) * calm) > 1e-3 \
                        or abs(float(post)
                               - abs(float(base)) * chaos) > 1e-3:
                    errors.append(
                        "music recorded pre/post mover speeds must "
                        "equal base mover speed * calm/chaos "
                        "multipliers")
                # Tunnelling: engine adaptive micro-substeps keep
                # post-drop mover surface displacement <= half a
                # ball radius per physics step (see engine
                # _microstep_count); payoff tuning additionally
                # caps grid speeds by the same criterion.
    if enabled:
        if not _nonempty_str(music.get("file_path")):
            errors.append("music.file_path is required when music.enabled is true")
        if sync_mode == "bpm" and not (_is_num(bpm) and float(bpm) > 0):
            errors.append("music.bpm must be a positive finite number for sync_mode 'bpm'")
        if sync_mode in ("calm-chaos", "pulse", "splits") and not beats:
            errors.append(
                f"music.beat_times must be non-empty for sync_mode {sync_mode!r}"
            )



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
                "rivet_count": (0, math.inf), "bracket_plates": (0, math.inf),
                "dial_ticks": (0, math.inf), "wall_segment_count": (1, math.inf),
                "shard_count": (0, math.inf),
                # Astrolabe v1.1 detail knobs (theme ASSET_DETAIL_DEFAULTS).
                "star_count": (0, math.inf), "spark_count": (0, math.inf),
                "ambient_count": (0, math.inf),
            }
            num_ranges = {
                "blade_glow": (0.0, math.inf), "orb_halo": (0.0, math.inf),
                "bronze_tint": (-math.inf, math.inf),
                "trail_strength": (0.0, math.inf),
                "nebula_strength": (0.0, math.inf),
                # Spiked-ball decorative density.
                "level": (0.0, math.inf),
            }
            allowed = set(int_ranges) | set(num_ranges) | {
                "blade_jewel_color", "shock_color"}
            for key in sorted(set(detail) - allowed):
                errors.append(f"visual_design.asset_detail.{key} is an unknown field")
            for key, (lo, hi) in int_ranges.items():
                if key in detail and not (_is_int(detail[key]) and lo <= detail[key] <= hi):
                    errors.append(
                        f"visual_design.asset_detail.{key} must be an int >= {lo:g}")
            for key, (lo, hi) in num_ranges.items():
                if key in detail and not (_is_num(detail[key]) and lo <= float(detail[key]) <= hi):
                    errors.append(
                        f"visual_design.asset_detail.{key} must be a finite number >= {lo:g}" if lo != -math.inf else f"visual_design.asset_detail.{key} must be a finite number")
            for key in ("blade_jewel_color", "shock_color"):
                if key in detail and not (
                        isinstance(detail[key], str) and HEX_RE.match(detail[key])):
                    errors.append(f"visual_design.asset_detail.{key} must be a hex colour")
    gen_colors = vd.get("generation_colors")
    if gen_colors is not None:
        # Deterministic stage colour per generation:
        # colour = generation_colors[generation % len(...)], consumed
        # by themes in preference to their hardcoded palette.
        if not (isinstance(gen_colors, list) and gen_colors and all(
                isinstance(c, str) and HEX_RE.match(c) for c in gen_colors)):
            errors.append(
                "visual_design.generation_colors must be a non-empty list of hex colours")
    order = vd.get("layering_draw_order")
    if not isinstance(order, list) or not order or not all(_nonempty_str(x) for x in order):
        errors.append("visual_design.layering_draw_order must list layers")
    protos = vd.get("prototype_paths")
    if not isinstance(protos, list) or not all(_nonempty_str(x) for x in protos):
        errors.append("visual_design.prototype_paths must be a list of paths")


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

    # Sanity only: periods/sharpness/curve must be positive (division /
    # exponent), everything else any finite number Adarsh chooses.
    for key in ("period_s", "period_2_s", "period_start_s",
                "period_end_s", "sharpness", "curve_power"):
        if key in raw and float(raw[key]) <= 0:
            errors.append(f"{where}.{key} must be > 0")

def _validate_simulation(spec: dict[str, Any], errors: list[str]) -> None:
    sim = spec.get("simulation")
    if not isinstance(sim, dict):
        errors.append("simulation must be an object")
        return
    _check_keys(sim, SIMULATION_KEYS, SIMULATION_KEYS | SIMULATION_OPTIONAL_KEYS,
                "simulation", errors)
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
    if not _is_num(dt) or float(dt) <= 0:
        errors.append("simulation.timestep_seconds must be a positive number")
    gravity = sim.get("gravity")
    if not _vec2(gravity):
        errors.append("simulation.gravity must be {x, y} logical px/s^2")

    initial_velocity = sim.get("initial_velocity_px_per_second")
    if not _vec2(initial_velocity):
        errors.append("simulation.initial_velocity_px_per_second must be {x, y}")

    initial_count = sim.get("initial_entity_count")
    if not _is_int(initial_count) or initial_count < 1:
        errors.append("simulation.initial_entity_count must be a positive integer")
    else:
        if fmt in ("A", "B", "C", "F", "G") and initial_count != 1 and not isinstance(sim.get("formation"), dict):
            errors.append(f"sub-format {fmt} must start with exactly one entity")
    if fmt in ("A", "B", "C", "F", "G") and _vec2(initial_velocity):
        if abs(float(initial_velocity["x"])) > 1e-9 or abs(float(initial_velocity["y"])) > 1e-9:
            errors.append(f"sub-format {fmt} must start with initial velocity zero")
    # Optional seeded random opening velocity (future zero-g). The
    # fixed initial_velocity above stays zero; this explicit opt-in
    # block is the only way the opening ball starts moving, and the
    # seed determines angle/speed in the engine.
    random_velocity = sim.get("initial_velocity_random")
    if random_velocity is not None:
        if not isinstance(random_velocity, dict):
            errors.append("simulation.initial_velocity_random must be an object")
        else:
            unknown = sorted(set(random_velocity) - {"speed_px_per_s", "angle_deg"})
            if unknown:
                errors.append(
                    f"simulation.initial_velocity_random has unknown fields: {unknown}")
            if not _range2(random_velocity.get("speed_px_per_s"), min_value=0.0):
                errors.append(
                    "simulation.initial_velocity_random.speed_px_per_s must be [min, max] >= 0")
            if "angle_deg" in random_velocity and not _range2(random_velocity["angle_deg"]):
                errors.append(
                    "simulation.initial_velocity_random.angle_deg must be [min, max]")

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
        if not _is_num(rest) or not (0 <= float(rest) <= 1.5):
            errors.append(f"{where}.restitution must be within 0-1.5")
        fric = ent.get("friction")
        if not _is_num(fric) or not (0 <= float(fric) <= 1.5):
            errors.append(f"{where}.friction must be within 0-1.5")
    if fmt == "A" and len(entities) != 1:
        errors.append("format A must define exactly one ball entity")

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
                if not _is_num(val) or not (0 <= float(val) <= 1.5):
                    errors.append(f"{where}.{key} must be within 0-1.5")
    chamber = next((c for c in colliders if isinstance(c, dict) and c.get("shape") == "wall_segments"), None)
    if fmt == "A":
        if chamber is None:
            errors.append("format A requires a wall_segments chamber collider")
        else:
            if not _is_int(chamber.get("segments")) or chamber["segments"] < 3:
                errors.append("format A chamber segments must be an integer >= 3")
            if not _vec2(chamber.get("center")):
                errors.append("format A chamber centre must be {x, y}")
            if not _is_num(chamber.get("inner_radius_px")) or float(chamber["inner_radius_px"]) <= 0:
                errors.append("format A chamber inner_radius_px must be > 0")
            thickness = chamber.get("wall_thickness_px")
            if not _is_num(thickness) or float(thickness) <= 0:
                errors.append("format A chamber wall_thickness_px must be > 0")
            spikes = chamber.get("spikes")
            if spikes is not None:
                if not isinstance(spikes, dict):
                    errors.append("chamber spikes must be an object")
                else:
                    if not _is_int(spikes.get("count")) or spikes["count"] < 0:
                        errors.append("chamber spikes.count must be an integer >= 0")
                    if not _is_num(spikes.get("length_px")) or float(spikes["length_px"]) < 0:
                        errors.append("chamber spikes.length_px must be >= 0")
                    hw = spikes.get("half_width_rad", 0.04)
                    if not _is_num(hw) or not (0 < float(hw) < 0.5):
                        errors.append("chamber spikes.half_width_rad must be in (0, 0.5)")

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
        _split_rule = next((r for r in (sim.get("rules") or [])
                            if isinstance(r, dict)
                            and r.get("id") == "split_rule"), {})
        _solid = _split_rule.get("blade_contact_mode") == "solid_bounce_split"
        if _solid:
            if sen.get("sensor_only") is not False:
                errors.append(
                    f"{where}.sensor_only must be false for solid "
                    "bounce splitter (real collider)")
        elif sen.get("sensor_only") is not True:
            errors.append(f"{where}.sensor_only must be true (sensors never push bodies)")
        if not _nonempty_str(sen.get("collision_type")):
            errors.append(f"{where}.collision_type is required")

    blade = next((s for s in sensors if isinstance(s, dict) and s.get("id") == "blade"), None)
    if fmt == "A":
        if blade is None:
            errors.append("format A requires the rotating blade in simulation.sensors")
        else:
            _split_rule = next((r for r in (sim.get("rules") or [])
                                if isinstance(r, dict)
                                and r.get("id") == "split_rule"), {})
            _solid = (_split_rule.get("blade_contact_mode")
                      == "solid_bounce_split")
            required_blade = {
                "sensor_only": False if _solid else True,
                "collision_type": "blade_sensor",
                "body_type": "kinematic",
                "shape": "segment",
                "collision_response": "bounce" if _solid else "none",
            }
            for key, expected in required_blade.items():
                if blade.get(key) != expected:
                    errors.append(f"format A blade sensor.{key} must be {expected!r}")
            if not _vec2(blade.get("center")):
                errors.append("format A blade centre must be {x, y}")
            inner, outer = blade.get("inner_radius_px"), blade.get("outer_radius_px")
            if not _is_num(inner) or float(inner) < 0:
                errors.append("format A blade inner_radius_px must be >= 0")
            if not _is_num(outer) or (_is_num(inner) and float(outer) <= float(inner)):
                errors.append("format A blade outer_radius_px must exceed inner_radius_px")
            if not _is_num(blade.get("initial_angle_deg")):
                errors.append("format A blade initial_angle_deg must be a finite number")
            if not _is_num(blade.get("angular_speed_rad_per_s")):
                errors.append("format A blade angular_speed_rad_per_s must be a finite number")
            _validate_blade_speed_profile(blade, errors)

    mover = sim.get("mover")
    if mover is not None:
        if not isinstance(mover, dict):
            errors.append("simulation.mover must be an object")
        else:
            kind = mover.get("kind")
            allowed_mover_keys = {"kind", "angular_speed_rad_per_s",
                                  "stroke_px", "frequency_hz",
                                  "base_frequency_hz", "gear",
                                  "artefact_count"}
            unknown_mover_keys = sorted(set(mover) - allowed_mover_keys)
            if unknown_mover_keys:
                errors.append(
                    f"simulation.mover has unknown fields: {unknown_mover_keys}")
            artefact_count = mover.get("artefact_count", 1)
            if not _is_int(artefact_count) or artefact_count not in (1, 2):
                errors.append("simulation.mover.artefact_count must be 1 or 2")
            elif artefact_count == 2 and kind not in ("radial_sweep", "gear_ball"):
                errors.append(
                    "artefact_count 2 supports radial_sweep and gear_ball only")
            contract = MOVER_CONTRACTS.get(kind)
            if contract is None:
                errors.append(
                    "simulation.mover.kind must be one of "
                    f"{sorted(MOVER_CONTRACTS)}")
            elif contract.speed_field == "angular_speed_rad_per_s":
                if not _is_num(mover.get("angular_speed_rad_per_s")):
                    errors.append("simulation.mover.angular_speed_rad_per_s must be finite")
            else:
                for key in ("stroke_px", "frequency_hz"):
                    if not _is_num(mover.get(key)):
                        errors.append(f"simulation.mover.{key} must be finite")
                if _is_num(mover.get("stroke_px")) and mover["stroke_px"] < 0:
                    errors.append("simulation.mover.stroke_px must be >= 0")
                if _is_num(mover.get("frequency_hz")) and mover["frequency_hz"] <= 0:
                    errors.append("simulation.mover.frequency_hz must be > 0")
                if "base_frequency_hz" in mover and (
                        not _is_num(mover["base_frequency_hz"])
                        or mover["base_frequency_hz"] <= 0):
                    errors.append("simulation.mover.base_frequency_hz must be > 0")
            if kind == "gear_ball":
                gear = mover.get("gear")
                if not isinstance(gear, dict):
                    errors.append("gear_ball mover requires simulation.mover.gear object")
                else:
                    unknown_gear = sorted(set(gear) - {"ring_teeth", "ball_teeth",
                                                        "module_px", "backlash"})
                    if unknown_gear:
                        errors.append(f"simulation.mover.gear unknown fields: {unknown_gear}")
                    ring_t, ball_t = gear.get("ring_teeth"), gear.get("ball_teeth")
                    module = gear.get("module_px")
                    backlash = gear.get("backlash", 0.92)
                    if not _is_int(ring_t) or ring_t < 3:
                        errors.append("gear.ring_teeth must be an integer >= 3")
                    if not _is_int(ball_t) or ball_t < 3:
                        errors.append("gear.ball_teeth must be an integer >= 3")
                    if _is_int(ring_t) and _is_int(ball_t) and ring_t <= ball_t:
                        errors.append("gear.ring_teeth must exceed gear.ball_teeth (internal mesh)")
                    if not _is_num(module) or float(module) <= 0:
                        errors.append("gear.module_px must be > 0")
                    if not _is_num(backlash) or not (0 < float(backlash) <= 1):
                        errors.append("gear.backlash must be in (0, 1]")
                    if (_is_int(ring_t) and _is_num(module)
                            and isinstance(chamber, dict)
                            and _is_num(chamber.get("inner_radius_px"))):
                        ring_root = float(module) * ring_t / 2.0 + 1.25 * float(module)
                        if ring_root > float(chamber["inner_radius_px"]) + 1.0:
                            errors.append(
                                "gear ring root radius exceeds chamber inner_radius_px")
                        spikes = chamber.get("spikes") or {}
                        if spikes.get("count") not in (None, ring_t):
                            errors.append(
                                "chamber spikes.count must equal gear.ring_teeth")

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
    if isinstance(materials, dict):
        for mat_name, mat in materials.items():
            if isinstance(mat, dict):
                for key in ("restitution", "friction"):
                    if key in mat and (not _is_num(mat[key])
                                       or not (0 <= float(mat[key]) <= 1.5)):
                        errors.append(
                            f"simulation.materials.{mat_name}.{key} must be within 0-1.5")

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
            if split.get("blade_contact_mode") == "solid_bounce_split":
                invariants = {
                    "blade_contact_mode": "solid_bounce_split",
                    "blade_collision_response": "bounce",
                    "sustained_contact_force": False,
                    "blade_passes_through": False,
                    "splits_into": 2,
                }
            else:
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
            mover_kind = (sim.get("mover") or {}).get("kind", "radial_sweep")
            try:
                expected_contact_event = mover_contract(mover_kind).split_event
            except ValueError:
                expected_contact_event = "invalid_mover_kind"
            if split.get("event") != expected_contact_event:
                errors.append(
                    f"split_rule.event must be {expected_contact_event!r}")
            cooldown = split.get("cooldown_seconds")
            if not _is_num(cooldown) or float(cooldown) < 0:
                errors.append("split_rule.cooldown_seconds must be >= 0")
            if split.get("queue") != "apply_after_space_step":
                errors.append("split_rule.queue must be 'apply_after_space_step'")
            conditions = split.get("conditions")
            if isinstance(conditions, dict):
                if conditions.get("contact_begin") is not True:
                    errors.append("split_rule.conditions.contact_begin must be true")
                if "cooldown_seconds" in conditions and conditions["cooldown_seconds"] != cooldown:
                    errors.append("split_rule cooldown values must be consistent")
            impulse = split.get("impulse") if isinstance(split.get("impulse"), dict) else {}
            mode = impulse.get("mode", "fountain_up")
            if mode == "reflect_bounce":
                unknown = sorted(set(impulse) - {
                    "mode", "speed_px_per_s", "spread_deg", "restitution",
                    "dramatic_bounce", "boost_multiplier",
                    "surface_velocity_transfer",
                    "separation_pop_px_per_s",
                    "min_normal_speed_px_per_s"})
                if unknown:
                    errors.append(f"split_rule.impulse has unknown fields: {unknown}")
                if "speed_px_per_s" in impulse and not _range2(
                        impulse.get("speed_px_per_s"), min_value=0.0):
                    errors.append(
                        "split_rule.impulse.speed_px_per_s must be [min, max] >= 0")
                if split.get("blade_contact_mode") != "solid_bounce_split":
                    errors.append(
                        "reflect_bounce impulse requires solid_bounce_split")
                if impulse.get("dramatic_bounce") is True:
                    # Dramatic bounce (Adarsh, 2026-12-24 v9):
                    # children must leave faster than incident,
                    # with surface transfer + separation pop.
                    for key, floor in (
                            ("boost_multiplier", 1.35),
                            ("surface_velocity_transfer", 1.0),
                            ("separation_pop_px_per_s", 150.0),
                            ("min_normal_speed_px_per_s", 300.0),
                            ("spread_deg", 24.0),
                            ("restitution", 1.2)):
                        value = impulse.get(key)
                        if not _is_num(value) or float(value) < floor:
                            errors.append(
                                f"split_rule.impulse.{key} must be "
                                f">= {floor} for dramatic_bounce "
                                "(split children react dramatically, "
                                "faster than incident)")
                    music = spec.get("music") or {}
                    if music.get("ball_speed_escalation_enabled") \
                            is not True:
                        errors.append(
                            "music.ball_speed_escalation_enabled "
                            "must be true for dramatic_bounce "
                            "(ball speed increases every beat "
                            "after the drop)")
                    bfactor = music.get(
                        "ball_speed_escalation_factor_per_beat")
                    if not _is_num(bfactor) or float(bfactor) < 1.015:
                        errors.append(
                            "music.ball_speed_escalation_factor_"
                            "per_beat must be >= 1.015 for "
                            "dramatic_bounce")
                    bfinal = music.get("final_ball_speed_factor")
                    if not _is_num(bfinal) or float(bfinal) <= 1.5:
                        errors.append(
                            "music.final_ball_speed_factor must "
                            "record > 1.5 at burst for "
                            "dramatic_bounce (balls much faster "
                            "by payoff)")
            elif mode == "random_direction":
                unknown = sorted(set(impulse) - {"mode", "speed_px_per_s"})
                if unknown:
                    errors.append(f"split_rule.impulse has unknown fields: {unknown}")
                if not _range2(impulse.get("speed_px_per_s"), min_value=0.0):
                    errors.append(
                        "split_rule.impulse.speed_px_per_s must be [min, max] >= 0")
            elif mode == "inherit_tangential":
                # Children inherit source velocity + small opposite
                # tangential/perpendicular nudges (no fountain up).
                unknown = sorted(set(impulse) - {
                    "mode", "tangential_px_per_s", "perpendicular_px_per_s"})
                if unknown:
                    errors.append(f"split_rule.impulse has unknown fields: {unknown}")
                for key in ("tangential_px_per_s", "perpendicular_px_per_s"):
                    if not _range2(impulse.get(key), min_value=0.0):
                        errors.append(
                            f"split_rule.impulse.{key} must be [min, max] >= 0")
            elif mode == "fountain_up":
                unknown = sorted(set(impulse) - {
                    "mode", "up_px_per_s", "side_px_per_s"})
                if unknown:
                    errors.append(f"split_rule.impulse has unknown fields: {unknown}")
                for key in ("up_px_per_s", "side_px_per_s"):
                    if not _range2(impulse.get(key)):
                        errors.append(f"split_rule.impulse.{key} must be [min, max]")
            else:
                errors.append(
                    "split_rule.impulse.mode must be 'reflect_bounce', "
                    "'random_direction', 'inherit_tangential' or "
                    "'fountain_up'")
            pass  # impulse magnitudes are Adarsh's choice; [min, max] checked above
        burst = next((r for r in rules if isinstance(r, dict) and r.get("id") == "burst_rule"), {})
        if burst:
            if burst.get("event") != "fill_ratio_reaches_threshold":
                errors.append("burst_rule.event must be 'fill_ratio_reaches_threshold'")
            cond = burst.get("conditions") if isinstance(burst.get("conditions"), dict) else {}
            threshold = cond.get("fill_threshold")
            if not _is_num(threshold) or not (0 < float(threshold) <= 1):
                errors.append("burst_rule.conditions.fill_threshold must be a fill ratio within (0, 1]")
            if "packed_percent_threshold" in cond:
                if cond.get("packed_percent_threshold") != 100:
                    errors.append(
                        "burst_rule.conditions.packed_percent_threshold "
                        "must be 100 (burst only when 100% packed)")
                pf = cond.get("packing_fraction")
                if not _is_num(pf) or not (0 < float(pf) <= 0.9069):
                    errors.append(
                        "burst_rule.conditions.packing_fraction must "
                        "be in (0, 0.9069]")
                else:
                    chamber = next((c for c in (sim.get("colliders") or [])
                                    if isinstance(c, dict) and c.get("shape") == "wall_segments"), {})
                    ball = (sim.get("entities") or [{}])[0]
                    R = chamber.get("inner_radius_px")
                    r = ball.get("radius_px") if isinstance(ball, dict) else None
                    if _is_num(R) and _is_num(r) and float(r) > 0:
                        capacity = int(float(pf) * (float(R) / float(r)) ** 2)
                        if cond.get("packed_capacity_count") != capacity:
                            errors.append(
                                "burst_rule.conditions.packed_capacity_count "
                                f"must equal floor(packing_fraction*(R/r)^2)={capacity}")
                        derived = capacity * float(r) ** 2 / float(R) ** 2
                        if _is_num(threshold) and abs(float(threshold) - derived) > 0.01:
                            errors.append(
                                "burst fill_threshold must match packed "
                                f"capacity fill {derived:.4f}")
            hold = burst.get("post_burst_hold_seconds")
            if not (isinstance(hold, list) and len(hold) == 2 and all(_is_num(v) for v in hold)
                    and 0 <= float(hold[0]) <= float(hold[1])):
                errors.append("burst_rule.post_burst_hold_seconds must be [min, max] with min >= 0")
            b_impulse = burst.get("impulse") if isinstance(burst.get("impulse"), dict) else {}
            for key in ("speed_px_per_s", "sideways_px_per_s", "upward_px_per_s"):
                bounds = b_impulse.get(key)
                if not (isinstance(bounds, list) and len(bounds) == 2 and all(_is_num(v) for v in bounds)):
                    errors.append(f"burst_rule.impulse.{key} must be [min, max]")
            src = burst.get("burst_source_offset")
            if not _vec2(src):
                errors.append("burst_rule.burst_source_offset must be {x, y}")

    # Zero-gravity bundle (simple assets, 2026-12-23): declaring
    # zero_gravity requires the whole random-motion contract, so a
    # spec cannot claim zero-g while keeping a gravity pile.
    if sim.get("zero_gravity") is not None:
        if not isinstance(sim.get("zero_gravity"), bool):
            errors.append("simulation.zero_gravity must be a boolean")
        elif sim["zero_gravity"]:
            if _vec2(gravity) and (float(gravity["x"]) != 0.0 or float(gravity["y"]) != 0.0):
                errors.append("zero_gravity spec must have gravity {x: 0, y: 0}")
            rv = sim.get("initial_velocity_random")
            if not isinstance(rv, dict) or not _range2(rv.get("speed_px_per_s"), min_value=0.0) \
                    or float(rv["speed_px_per_s"][0]) <= 0:
                errors.append(
                    "zero_gravity spec requires initial_velocity_random "
                    "with speed_px_per_s min > 0 (centre ball moves in a "
                    "seeded random direction)")
            split_rule = next((r for r in (sim.get("rules") or [])
                               if isinstance(r, dict) and r.get("id") == "split_rule"), {})
            if (split_rule.get("impulse") or {}).get("mode") not in (
                    "random_direction", "reflect_bounce"):
                errors.append(
                    "zero_gravity spec requires split impulse mode "
                    "'reflect_bounce' (solid splitter) or "
                    "'random_direction'")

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
    max_speed = sim.get("max_speed_px_per_second")
    if not _is_num(max_speed) or float(max_speed) <= 0:
        errors.append("simulation.max_speed_px_per_second must be > 0")
    if _is_num(sim.get("min_entity_radius_px")) and isinstance(entities, list) and entities:
        if entities[0].get("radius_px") != sim.get("min_entity_radius_px"):
            errors.append("simulation.min_entity_radius_px must match the entity radius")
    if not _is_num(sim.get("min_entity_radius_px")) or float(sim["min_entity_radius_px"]) <= 0:
        errors.append("simulation.min_entity_radius_px must be > 0")
    if not _is_num(sim.get("min_wall_thickness_px")) or float(sim["min_wall_thickness_px"]) <= 0:
        errors.append("simulation.min_wall_thickness_px must be > 0")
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
        if not isinstance(thresholds, dict):
            errors.append("simulation.seed_search.acceptance_thresholds must be an object")
        weights = search.get("scoring_weights")
        if not isinstance(weights, dict) or not weights:
            errors.append("simulation.seed_search.scoring_weights must be a non-empty object")
        elif not all(_is_num(v) for v in weights.values()):
            errors.append("seed_search.scoring_weights values must be numbers")
        reasons = search.get("rejection_reasons")
        if not isinstance(reasons, list) or not reasons or not all(_nonempty_str(x) for x in reasons):
            errors.append("simulation.seed_search.rejection_reasons must list explicit reasons")

    bake = sim.get("bake")
    if not isinstance(bake, dict):
        errors.append("simulation.bake must be an object")
    else:
        for key in ("format", "state_hash"):
            if not _nonempty_str(bake.get(key)):
                errors.append(f"simulation.bake.{key} is required")
        if not _is_int(bake.get("precision_decimals")) or bake["precision_decimals"] < 0:
            errors.append("simulation.bake.precision_decimals must be an integer >= 0")
        for key in ("include_rotations", "include_generations", "include_entity_ids"):
            if bake.get(key) is not True:
                errors.append(f"simulation.bake.{key} must be true")

    renderer = sim.get("renderer")
    if not isinstance(renderer, dict):
        errors.append("simulation.renderer must be an object")
    else:
        if renderer.get("consumes") != "bake_only":
            errors.append("simulation.renderer.consumes must be 'bake_only'")
        overlay_on = isinstance(spec.get("overlay"), dict) and spec["overlay"].get("enabled") is True
        if renderer.get("no_text_overlays") is not (not overlay_on):
            errors.append("simulation.renderer.no_text_overlays must be false exactly when spec.overlay is enabled, true otherwise")
        if renderer.get("effects_must_not_hide_physics") is not True:
            errors.append("simulation.renderer.effects_must_not_hide_physics must be true")
        if not _nonempty_str(renderer.get("theme_module")):
            errors.append("simulation.renderer.theme_module must name the Gate 2 asset module")
        draw_order = renderer.get("draw_order")
        if not isinstance(draw_order, list) or not draw_order or not all(_nonempty_str(x) for x in draw_order):
            errors.append("simulation.renderer.draw_order must list layers")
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
        if not _is_int(renderer.get("supersampling")) or renderer["supersampling"] < 1:
            errors.append("simulation.renderer.supersampling must be an integer >= 1")

    audio = sim.get("audio")
    if not isinstance(audio, dict):
        errors.append("simulation.audio must be an object")
    else:
        if audio.get("event_driven") is not True:
            errors.append("simulation.audio.event_driven must be true")
        music_block = spec.get("music") if isinstance(spec.get("music"), dict) else {}
        music_on = music_block.get("enabled") is True
        if audio.get("voiceover") is not False or (
            audio.get("music") is not False and not (music_on and audio.get("music") is True)
        ):
            errors.append(
                "audio must have no voiceover, and music only via enabled spec.music"
            )
        if audio.get("sample_rate") != 48000 or audio.get("channels") != 2:
            errors.append("simulation.audio must be 48 kHz stereo")
        voices = audio.get("max_simultaneous_voices")
        if not _is_int(voices) or voices < 1:
            errors.append("simulation.audio.max_simultaneous_voices must be an integer >= 1")
        target = audio.get("loudness_target_lufs")
        if not _is_num(target):
            errors.append("simulation.audio.loudness_target_lufs must be a finite number")
        peak = audio.get("true_peak_max_dbtp")
        if not _is_num(peak) or float(peak) > 0:
            errors.append("simulation.audio.true_peak_max_dbtp must be <= 0 dBTP")
        bitrate = audio.get("aac_bitrate_bps")
        if not _is_int(bitrate) or bitrate <= 0:
            errors.append("simulation.audio.aac_bitrate_bps must be a positive integer")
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
    overlay_on = isinstance(spec.get("overlay"), dict) and spec["overlay"].get("enabled") is True
    if rendering.get("no_text_overlays") is not (not overlay_on):
        errors.append("rendering.no_text_overlays must be false exactly when spec.overlay is enabled, true otherwise")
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
    if not _is_int(crf) or not (0 <= crf <= 51):
        errors.append("export.crf must be within 0-51 (x264 range)")
    crf_range = export.get("crf_range")
    if not (isinstance(crf_range, list) and len(crf_range) == 2
            and all(_is_int(v) and 0 <= v <= 51 for v in crf_range)
            and crf_range[0] <= crf_range[1]):
        errors.append("export.crf_range must be [min, max] within 0-51")
    bitrate = export.get("audio_bitrate_bps")
    if not _is_int(bitrate) or bitrate <= 0:
        errors.append("export.audio_bitrate_bps must be a positive integer")
    dur_range = export.get("duration_seconds_range")
    fmt = spec.get("sub_format")
    allowed = _effective_duration_range(spec, fmt)
    if not (isinstance(dur_range, list) and len(dur_range) == 2 and all(_is_num(x) for x in dur_range)):
        errors.append("export.duration_seconds_range must be [min, max]")
    else:
        lo, hi = float(dur_range[0]), float(dur_range[1])
        if lo < 0 or hi < lo:
            errors.append("export.duration_seconds_range must be [min, max] with 0 <= min <= max")


def _validate_qa(spec: dict[str, Any], errors: list[str]) -> None:
    qa = spec.get("qa")
    if not isinstance(qa, dict):
        errors.append("qa must be an object")
        return
    _check_keys(qa, QA_KEYS, QA_KEYS, "qa", errors)
    if not _is_num(qa.get("pass_score")) or not (0 <= float(qa["pass_score"]) <= 100):
        errors.append("qa.pass_score must be within 0-100")
    if not _is_num(qa.get("min_category_fraction")) or not (0 <= float(qa["min_category_fraction"]) <= 1):
        errors.append("qa.min_category_fraction must be within 0-1")
    if qa.get("critical_defect_allowed") is not False:
        errors.append("qa.critical_defect_allowed must be false")
    pct = qa.get("contact_sheet_percentages")
    if not isinstance(pct, list) or not all(_is_num(v) and 0 <= float(v) <= 100 for v in pct):
        errors.append("qa.contact_sheet_percentages must be percentages within 0-100")
    weights = qa.get("score_weights")
    if not isinstance(weights, dict) or not weights or not all(_is_num(v) for v in weights.values()):
        errors.append("qa.score_weights must be an object of numbers")
    rejections = qa.get("automatic_rejections")
    if not isinstance(rejections, list) or not all(_nonempty_str(x) for x in rejections):
        errors.append("qa.automatic_rejections must list rejection conditions")

def _validate_overlay(spec: dict[str, Any], errors: list[str]) -> None:
    """Hook question + live ball count overlay (Adarsh, 2026-12-24)."""
    overlay = spec.get("overlay")
    if overlay is None:
        return
    if not isinstance(overlay, dict):
        errors.append("overlay must be an object")
        return
    allowed = {"enabled", "hook_text", "count_mode", "position",
               "question_font_size", "count_font_size", "text_color", "show_after_drop"}
    _check_keys(overlay, allowed, allowed, "overlay", errors)
    if overlay.get("enabled") is not True:
        errors.append("overlay.enabled must be true when overlay is present (omit overlay to disable)")
        return
    formation = isinstance((spec.get("simulation") or {}).get("formation"), dict)
    allowed_hooks = {"How many balls till the first beat drop?"}
    if formation:
        allowed_hooks.add("Wait for them to line up again")
        allowed_hooks.add("Will they line up again?")
    if overlay.get("hook_text") not in allowed_hooks:
        errors.append(f"overlay.hook_text must be one of {sorted(allowed_hooks)}")
    count_mode = overlay.get("count_mode")
    if count_mode not in ("live_peak_frozen", "lineup_percent",
                          "question_only"):
        errors.append(
            "overlay.count_mode must be 'live_peak_frozen' (exact baked "
            "entity_count), 'lineup_percent' (formation line-up "
            "percentage) or 'question_only' (formation question with "
            "no count/percentage, Adarsh 2026-12-24)")
    if count_mode in ("lineup_percent", "question_only"):
        # Formation line-up videos: percentage or question only; no
        # song, landing notes are the rhythm (Adarsh 2026-12-24).
        if not formation:
            errors.append(
                f"overlay.count_mode '{count_mode}' requires "
                "simulation.formation")
        expected_hook = ("Will they line up again?"
                         if count_mode == "question_only"
                         else "Wait for them to line up again")
        if overlay.get("hook_text") != expected_hook:
            errors.append(
                f"{count_mode} overlay hook_text must be "
                f"'{expected_hook}'")
        music = spec.get("music") if isinstance(spec.get("music"), dict) else {}
        if music.get("enabled") is True:
            errors.append(
                "formation line-up videos must have music "
                "disabled (landing notes only, no song)")
        audio = ((spec.get("simulation") or {}).get("audio") or {})
        if audio.get("music") is not False:
            errors.append(
                "formation line-up simulation.audio.music "
                "must be false (no song)")
        if audio.get("landing_notes") is not True:
            errors.append(
                "formation line-up simulation.audio."
                "landing_notes must be true")
    if overlay.get("position") != "top_centre":
        errors.append("overlay.position must be 'top_centre'")
    for key in ("question_font_size", "count_font_size"):
        if not _is_num(overlay.get(key)) or float(overlay[key]) <= 0:
            errors.append(f"overlay.{key} must be a positive number")
    if overlay.get("text_color") != "#FFFFFF":
        errors.append("overlay.text_color must be #FFFFFF (white on pitch black)")
    if overlay.get("show_after_drop") is not True:
        errors.append("overlay.show_after_drop must be true (question + value stay whole video)")


def _validate_formation(spec: dict[str, Any], errors: list[str]) -> None:
    sim = spec.get("simulation") or {}
    cfg = sim.get("formation")
    if cfg is None:
        return
    if not isinstance(cfg, dict):
        errors.append("simulation.formation must be an object")
        return
    from sse.formation import SHAPES, sample_formation
    if cfg.get("shape") not in SHAPES:
        errors.append(f"simulation.formation.shape must be one of {SHAPES}")
        return
    keys = (("count", "radius_x_px", "radius_y_px", "drop_height_px",
             "cycle_seconds", "hold_seconds", "drop_gravity_y",
             "reform_at_seconds")
            if cfg.get("shape") in ("disc", "image") else
            ("size_px", "spacing_px", "hold_seconds",
             "drop_gravity_y", "reform_at_seconds"))
    for key in keys:
        if not _is_num(cfg.get(key)) or float(cfg[key]) <= 0:
            errors.append(f"simulation.formation.{key} must be positive")
    if cfg.get("shape") == "image":
        if not _nonempty_str(cfg.get("source_image")):
            errors.append("simulation.formation.source_image must be a path")
        for key in ("grid_columns", "quantize_colors"):
            if not _is_num(cfg.get(key)) or float(cfg[key]) < 2:
                errors.append(f"simulation.formation.{key} must be at least 2")
    if _is_num(cfg.get("reform_at_seconds")) and float(cfg["reform_at_seconds"]) >= 45:
        errors.append("simulation.formation.reform_at_seconds must be < 45 (payoff pass)")
    try:
        slots = sample_formation(cfg)
        if cfg.get("shape") in ("disc", "image"):
            centre = [x["bounce_height_px"] for x in slots
                      if x["radial_fraction"] < 0.2]
            edge = [x["bounce_height_px"] for x in slots
                    if x["radial_fraction"] >= 0.85]
            if centre and edge and (sum(centre) / len(centre)
                                    <= sum(edge) / len(edge)):
                errors.append(
                    "simulation.formation centre bounce must be "
                    "higher than edge bounce")
        if len(slots) < 50:
            errors.append("simulation.formation must sample at least 50 balls")
    except Exception as exc:
        errors.append(f"simulation.formation invalid: {exc}")


def validate_spec(spec: Any) -> list[str]:
    """Return a list of schema/contract errors (empty means valid)."""
    errors: list[str] = []
    if not isinstance(spec, dict):
        return ["spec must be a JSON object"]

    _check_keys(spec, TOP_LEVEL_REQUIRED, TOP_LEVEL_ALLOWED, "spec", errors)
    _validate_overlay(spec, errors)
    _validate_formation(spec, errors)
    _validate_user_overrides(spec, errors)
    _validate_music(spec, errors)
    _validate_payoff_tuning(spec, errors)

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
    overlay_on = isinstance(spec.get("overlay"), dict) and spec["overlay"].get("enabled") is True
    if spec.get("on_screen_text") is not overlay_on:
        errors.append(
            "on_screen_text must be true exactly when the hook ball-count overlay "
            "(spec.overlay, Adarsh 2026-12-24) is enabled, false otherwise: no other "
            "title/caption/number/watermark overlay"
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
    if not isinstance(palette, list) or not palette:
        errors.append("palette must contain hex colours")
    elif not all(isinstance(c, str) and HEX_RE.match(c) for c in palette):
        errors.append("palette entries must be hex colours")
    if not (isinstance(spec.get("background"), str) and HEX_RE.match(spec["background"])):
        errors.append("background must be a hex colour")

    changed = spec.get("changed_surface_elements")
    if not isinstance(changed, list):
        errors.append("changed_surface_elements must be a list")
    else:
        if not all(_nonempty_str(c) for c in changed):
            errors.append("changed_surface_elements must list surface changes")

    changed_rules = spec.get("changed_rule_numbers")
    if not isinstance(changed_rules, dict):
        errors.append("changed_rule_numbers must record rule parameter values")
    elif not all(_is_num(v) for v in changed_rules.values()):
        errors.append("changed_rule_numbers values must be numbers")

    duration = spec.get("duration_seconds")
    if not _is_num(duration) or float(duration) <= 0:
        errors.append("duration_seconds must be a positive number")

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
