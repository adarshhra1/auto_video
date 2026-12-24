"""Automatic payoff (burst-time) mover-speed tuning.

Grid search, never binary search: burst time vs mover speed is
chaotic/non-monotonic (a faster sweep can miss the pile phase that a
slower sweep catches), so every grid multiplier is evaluated on the
exact spec that will be built -- same seed, same gravity/cooldown/
impulse, and music exactly as final (enabled music drives the mover
in the engine, disabled music means clicks only and multiplier 1).

Zero-gravity specs: mover grid first at ball-speed 1.0x; if no
grid point lands in window / within max, ball speed (initial +
split random-direction speed ranges) is scaled by
0.6/0.75/1.25/1.5 and the mover grid re-run, so payoff tuning
adjusts mover speed and ball speed as needed. Chosen ball-speed
multiplier is applied to the spec and recorded.

Selection, in order (Adarsh 2026-12-24 slow start + payoff pass):
  1. lowest multiplier with first split in the slow-start window
     (default 3-6 s: the centre ball laps the chamber a few times
     before first splitter contact) and burst in the preferred
     window (default 32-40 s);
  2. else slow-start first split and burst <= max_burst_seconds
     (default 42.5 s, so burst + post-burst hold fits a 45 s video);
  3. else burst in window, then burst <= max, then closest.
  A video passes only when payoff (burst) is within 45 s; the
  recorded ``payoff_pass`` is burst <= max_burst_seconds and the
  slow-start first-split window both holding.

Tunneling guard: grid points whose mover surface would move more
than half a ball radius per fixed physics step (substep,
timestep_seconds) are skipped (recorded in attempts with status
"skipped_tunneling_cap"), because a sensor that jumps past a ball
between steps can miss the contact-begin. With beat-drop music
(2026-12-24) the cap uses the actual post-drop multiplier
(chaos, >= 4x calm, no beat pulse on speed) on top of the base
speed; other music modes keep the MAX_SPEED_MULTIPLIER ceiling.

The chosen multiplier is applied to the spec in place (blade sensor
angular speed, simulation.mover speed field, changed_rule_numbers)
and full provenance is recorded in top-level ``spec.payoff_tuning``.
Burst itself stays fill-threshold driven; this only chooses a mover
speed before the build, it never triggers anything by time.
"""
from __future__ import annotations

import copy
import math
from typing import Any

from sse.mechanics import mover_contract
from sse.music import (
    MAX_SPEED_MULTIPLIER, MIN_POST_DROP_MOVER_SPEED_RAD_PER_S,
    beat_escalation_factor, music_config, stamp_beat_drop_speeds,
)
from sse.simulation.engine import SwordSplitterEngine

DEFAULT_GRID_MULTIPLIERS = (
    0.2, 0.25, 0.3, 0.35, 0.45, 0.55, 0.65, 0.75, 0.85, 1.0, 1.15, 1.3,
    1.5, 1.75, 2.0, 2.35, 2.7, 3.1,
)
DEFAULT_TARGET_WINDOW_SECONDS = (32.0, 40.0)
DEFAULT_MAX_BURST_SECONDS = 42.5
DEFAULT_FIRST_SPLIT_WINDOW_SECONDS = (3.0, 6.0)


def _blade_sensor(spec: dict[str, Any]) -> dict[str, Any]:
    return next(s for s in spec["simulation"]["sensors"] if s.get("id") == "blade")


def mover_speed_field(spec: dict[str, Any]) -> str:
    """Spec field that carries the mover base speed for this mover kind."""
    mover = spec["simulation"].get("mover") or {}
    kind = str(mover.get("kind", "radial_sweep"))
    return mover_contract(kind).speed_field


def base_mover_speed(spec: dict[str, Any]) -> float:
    """Current mover base speed (rad/s for radial/gear, Hz otherwise)."""
    field = mover_speed_field(spec)
    mover = spec["simulation"].get("mover") or {}
    if field in mover:
        return float(mover[field])
    # Radial sweep without a mover block: speed lives on the sensor.
    return float(_blade_sensor(spec)["angular_speed_rad_per_s"])


def apply_mover_speed_multiplier(
    spec: dict[str, Any], multiplier: float, *, base_speed: float | None = None,
) -> float:
    """Set mover speed = base_speed * multiplier everywhere it is recorded.

    Updates the blade sensor, simulation.mover (when present) and
    changed_rule_numbers, so physics, theme geometry and the rule
    record never disagree. Returns the new speed.
    """
    base = base_mover_speed(spec) if base_speed is None else float(base_speed)
    speed = round(base * float(multiplier), 6)
    field = mover_speed_field(spec)
    sim = spec["simulation"]
    if field == "angular_speed_rad_per_s":
        _blade_sensor(spec)["angular_speed_rad_per_s"] = speed
        if isinstance(sim.get("mover"), dict):
            sim["mover"]["angular_speed_rad_per_s"] = speed
        changed = spec.setdefault("changed_rule_numbers", {})
        if isinstance(changed, dict):
            changed["blade_angular_speed_rad_per_s"] = speed
    else:
        if not isinstance(sim.get("mover"), dict):
            raise ValueError("frequency mover spec requires simulation.mover")
        sim["mover"][field] = speed
        changed = spec.setdefault("changed_rule_numbers", {})
        if isinstance(changed, dict):
            changed[f"mover_{field}"] = speed
    # Keep recorded beat-drop pre/post speeds in sync with the
    # new base speed (ratio unchanged, >= 4x by construction).
    if isinstance(spec.get("music"), dict) and \
            spec["music"].get("enabled"):
        stamp_beat_drop_speeds(spec, speed)
    return speed


def tunneling_cap_multiplier(spec: dict[str, Any]) -> float:
    """Largest speed multiplier keeping mover step displacement safe.

    Safe = mover surface moves <= half a ball radius per fixed step.
    Radial blade: tip at outer_radius. Gear ball: farthest tooth at
    orbit_radius + ball_tip_radius from the chamber centre.
    Frequency movers: peak surface speed of the sinusoidal stroke.
    """
    sim = spec["simulation"]
    dt = float(sim["timestep_seconds"])
    ball_radius = float(sim["entities"][0]["radius_px"])
    base = abs(base_mover_speed(spec))
    if base <= 0:
        return math.inf
    cfg = music_config(spec)
    if not cfg["enabled"]:
        music_factor = 1.0
    elif cfg.get("drop_behaviour") == "beat-drop" and \
            cfg.get("drop_time_s") is not None and \
            cfg.get("drop_mode") is not False:
        # Actual peak multiplier: chaos at the drop escalating
        # per beat until the latest acceptable burst (v6),
        # bounded by the absolute safety cap. Engine adaptive
        # micro-substeps are the real anti-tunnelling guard;
        # this grid cap stays conservative at peak speed.
        esc = beat_escalation_factor(cfg, 45.0)
        music_factor = max(float(cfg["calm_multiplier"]),
                           float(cfg["chaos_multiplier"]) * esc)
        cap_speed = float(cfg[
            "beat_escalation_max_mover_speed_rad_per_s"])
        if base > 0:
            music_factor = min(music_factor, cap_speed / base)
    else:
        music_factor = MAX_SPEED_MULTIPLIER
    mover = sim.get("mover") or {}
    kind = str(mover.get("kind", "radial_sweep"))
    if kind == "gear_ball":
        from sse.gear import gear_from_spec

        gear = gear_from_spec(sim)
        surface_radius = gear.orbit_radius + gear.ball_tip_radius
        peak_surface_speed = surface_radius * base  # px/s at multiplier 1
    elif mover_contract(kind).motion_model in ("radial", "gear_orbit"):
        surface_radius = float(_blade_sensor(spec)["outer_radius_px"])
        peak_surface_speed = surface_radius * base
    else:
        stroke = float(mover.get("stroke_px", 180.0))
        # Sinusoidal stroke peak speed; orbit cutter sweeps 2*pi*stroke.
        if mover_contract(kind).motion_model == "orbit":
            peak_surface_speed = 2.0 * math.pi * stroke * base
        else:
            peak_surface_speed = math.pi * stroke * base
    if peak_surface_speed <= 0:
        return math.inf
    # Engine adaptive micro-substeps keep surface displacement
    # <= half a ball radius per physics step even at escalated
    # peak speed (v6: peak 5 rad/s needs only ~2 microsteps).
    # Grid cap budgets 4 microsteps per fixed step for bounded
    # cost, so it uses dt/4, not the fixed dt.
    return (0.5 * ball_radius) / (
        peak_surface_speed * (dt / 4.0) * music_factor)


def apply_ball_speed_multiplier(spec, multiplier):
    """Scale zero-g ball speeds (initial + split ranges); record."""
    sim = spec["simulation"]
    for block, key in ((sim.get("initial_velocity_random"), "speed_px_per_s"),):
        if isinstance(block, dict) and key in block:
            block[key] = [round(float(v) * multiplier, 3) for v in block[key]]
    for rule in sim.get("rules", []):
        if rule.get("id") == "split_rule":
            imp = rule.get("impulse") or {}
            if imp.get("mode") == "random_direction" and "speed_px_per_s" in imp:
                imp["speed_px_per_s"] = [round(float(v) * multiplier, 3)
                                         for v in imp["speed_px_per_s"]]
    changed = spec.setdefault("changed_rule_numbers", {})
    if isinstance(changed, dict):
        split = next((r for r in sim.get("rules", []) if r.get("id") == "split_rule"), {})
        rng = (split.get("impulse") or {}).get("speed_px_per_s")
        if rng:
            changed["split_speed_min_px_per_s"] = rng[0]
            changed["split_speed_max_px_per_s"] = rng[1]
        rv = (sim.get("initial_velocity_random") or {}).get("speed_px_per_s")
        if rv:
            changed["initial_speed_min_px_per_s"] = rv[0]
            changed["initial_speed_max_px_per_s"] = rv[1]
    return multiplier


def _evaluate(spec: dict[str, Any], seed: int, max_seconds: float) -> dict[str, Any]:
    engine = SwordSplitterEngine(spec, seed=seed)
    # Run a little past the latest acceptable burst so a burst just
    # after max_burst is still measured (and ranked), not censored.
    engine.run(max_seconds)
    peak = engine.entity_count
    for event in engine.event_log.events:
        if event["type"] in ("split", "spawn"):
            peak = max(peak, int(event.get("entity_count_after") or 0))
    return {
        "first_split_seconds": (
            None if engine.first_split_time is None
            else round(float(engine.first_split_time), 4)),
        "burst_seconds": (
            None if engine.burst_time is None
            else round(float(engine.burst_time), 4)),
        "peak_entity_count": int(peak),
        "state": engine.state,
        "valid": engine.state != "invalid",
    }


def _selection_key(
    attempt: dict[str, Any], window: tuple[float, float], max_burst: float,
    first_split_window: tuple[float, float] = DEFAULT_FIRST_SPLIT_WINDOW_SECONDS,
) -> tuple[int, float, float]:
    """Rank attempts: slow-start+window, slow-start+<=max, then burst tiers."""
    burst = attempt.get("burst_seconds")
    multiplier = float(attempt["multiplier"])
    if not attempt.get("valid") or burst is None:
        return (5, math.inf, multiplier)
    first = attempt.get("first_split_seconds")
    slow = first is not None and first_split_window[0] <= first <= first_split_window[1]
    lo, hi = window
    if slow and lo <= burst <= hi:
        return (0, multiplier, burst)
    if slow and burst <= max_burst:
        return (1, multiplier, burst)
    if lo <= burst <= hi:
        return (2, multiplier, burst)
    if burst <= max_burst:
        return (3, multiplier, burst)
    distance = lo - burst if burst < lo else burst - hi
    return (4, distance, multiplier)


def tune_payoff_speed(
    spec: dict[str, Any],
    *,
    seed: int | None = None,
    grid_multipliers: tuple[float, ...] | list[float] | None = None,
    target_window_seconds: tuple[float, float] = DEFAULT_TARGET_WINDOW_SECONDS,
    max_burst_seconds: float = DEFAULT_MAX_BURST_SECONDS,
    first_split_window_seconds: tuple[float, float] = DEFAULT_FIRST_SPLIT_WINDOW_SECONDS,
) -> dict[str, Any]:
    """Grid-tune mover speed on the exact spec; apply + record the choice.

    Mutates ``spec`` (mover speed + payoff_tuning metadata) and
    returns the payoff_tuning dict. Evaluation horizon is
    max_burst + post-burst hold + 2 s, capped by spec duration, so
    late bursts are measured for ranking without simulating a full
    no-burst video at every grid point beyond what ranking needs.
    """
    seed = int(spec["seed"] if seed is None else seed)
    grid = [float(m) for m in (grid_multipliers or DEFAULT_GRID_MULTIPLIERS)]
    if not grid or any(m <= 0 for m in grid):
        raise ValueError("grid_multipliers must be positive numbers")
    grid = sorted(set(grid))
    window = (float(target_window_seconds[0]), float(target_window_seconds[1]))
    first_window = (float(first_split_window_seconds[0]),
                    float(first_split_window_seconds[1]))
    base_speed = base_mover_speed(spec)
    field = mover_speed_field(spec)
    cap = tunneling_cap_multiplier(spec)
    music_on = bool(music_config(spec)["enabled"])
    hold = 2.0
    for rule in spec["simulation"]["rules"]:
        if rule.get("id") == "burst_rule":
            bounds = rule.get("post_burst_hold_seconds") or [1.5, 2.5]
            hold = 0.5 * (float(bounds[0]) + float(bounds[1]))
    horizon = min(
        float(spec["duration_seconds"]),
        float(max_burst_seconds) + hold + 2.0,
    )

    attempts: list[dict[str, Any]] = []
    ball_multipliers = [1.0]
    if spec["simulation"].get("zero_gravity"):
        ball_multipliers = [1.0, 0.75, 1.25, 0.6, 1.5]
    for ball_multiplier in ball_multipliers:
     # Stop early once a stage lands in the preferred window.
     _evaluated = [a for a in attempts if a["status"] == "evaluated"]
     if _evaluated and min(_selection_key(a, window, max_burst_seconds, first_window)[0]
                         for a in _evaluated) == 0:
        break
     for multiplier in grid:
            # Absolute post-drop floor (angular movers): never tune
            # payoff by slowing the mover until the 4x jump is
            # invisible (v4 post 0.47-0.57 rad/s). Skip grid points
            # whose post-drop speed is below the floor.
            _cfg = music_config(spec)
            if (field == "angular_speed_rad_per_s" and music_on
                    and _cfg.get("drop_time_s") is not None
                    and abs(base_speed * multiplier)
                    * float(_cfg["chaos_multiplier"])
                    < MIN_POST_DROP_MOVER_SPEED_RAD_PER_S - 1e-9):
                attempts.append({
                    "multiplier": multiplier,
                    "mover_speed": round(base_speed * multiplier, 6),
                    "status": "skipped_post_drop_speed_floor",
                    "ball_speed_multiplier": ball_multiplier,
                    "valid": False,
                    "first_split_seconds": None,
                    "burst_seconds": None,
                    "peak_entity_count": None,
                })
                continue
            if multiplier > cap + 1e-9:
                attempts.append({
                    "multiplier": multiplier,
                    "mover_speed": round(base_speed * multiplier, 6),
                    "status": "skipped_tunneling_cap",
                "ball_speed_multiplier": ball_multiplier,
                    "valid": False,
                    "first_split_seconds": None,
                    "burst_seconds": None,
                    "peak_entity_count": None,
                })
                continue
            candidate = copy.deepcopy(spec)
            if ball_multiplier != 1.0:
                apply_ball_speed_multiplier(candidate, ball_multiplier)
            speed = apply_mover_speed_multiplier(
                candidate, multiplier, base_speed=base_speed)
            result = _evaluate(candidate, seed, horizon)
            attempts.append({
                "multiplier": multiplier,
                "mover_speed": speed,
                "status": "evaluated",
                "ball_speed_multiplier": ball_multiplier,
                **result,
            })

    evaluated = [a for a in attempts if a["status"] == "evaluated"]
    if not evaluated:
        raise ValueError(
            "payoff tuning grid has no evaluated point (tunneling cap / "
            "post-drop speed floor); grid is entirely above the tunneling cap "
            f"({cap:.3f}x); lower the grid or the base mover speed")
    chosen = min(evaluated, key=lambda a: _selection_key(a, window, max_burst_seconds, first_window))
    tier = _selection_key(chosen, window, max_burst_seconds, first_window)[0]
    status = {
        0: "burst_in_target_window",
        1: "burst_within_max",
        2: "burst_in_target_window_fast_start",
        3: "burst_within_max_fast_start",
        4: "no_grid_point_in_window",
        5: "no_grid_point_burst",
    }[tier]
    payoff_pass = tier in (0, 1)
    chosen_ball_multiplier = float(chosen.get("ball_speed_multiplier", 1.0))
    if chosen_ball_multiplier != 1.0:
        apply_ball_speed_multiplier(spec, chosen_ball_multiplier)
    chosen_speed = apply_mover_speed_multiplier(
        spec, float(chosen["multiplier"]), base_speed=base_speed)
    tuning = {
        "enabled": True,
        "method": "grid_mover_speed_multiplier_exact_spec",
        "seed": seed,
        "target_window_seconds": [window[0], window[1]],
        "first_split_window_seconds": [first_window[0], first_window[1]],
        "max_burst_seconds": float(max_burst_seconds),
        "payoff_pass": payoff_pass,
        "grid_multipliers": grid,
        "attempts": attempts,
        "chosen_multiplier": float(chosen["multiplier"]),
        "chosen_ball_speed_multiplier": chosen_ball_multiplier,
        "chosen_mover_speed": chosen_speed,
        "chosen_burst_seconds": chosen.get("burst_seconds"),
        "chosen_first_split_seconds": chosen.get("first_split_seconds"),
        "chosen_peak_entity_count": chosen.get("peak_entity_count"),
        "base_mover_speed": base_speed,
        "mover_speed_field": field,
        "music_evaluated_as_final": True,
        "tunneling_cap_multiplier": (
            None if math.isinf(cap) else round(cap, 6)),
        "status": status,
    }
    # Music state is part of "exact spec"; record it in method terms
    # via status-independent field reuse: enabled music was evaluated
    # with its mover coupling, disabled music is clicks-only.
    tuning["method"] = (
        "grid_mover_speed_multiplier_exact_spec_music_on"
        if music_on else
        "grid_mover_speed_multiplier_exact_spec_music_off_clicks_only")
    # Record beat-drop + per-beat escalation speeds for the
    # chosen base speed, beat table ending at predicted burst.
    if music_on:
        stamp_beat_drop_speeds(
            spec, chosen_speed,
            until_s=chosen.get("burst_seconds"))
        music = spec.get("music") or {}
        for key in ("pre_drop_mover_speed_rad_per_s",
                    "post_drop_mover_speed_rad_per_s",
                    "post_drop_speed_ratio",
                    "post_drop_speed_multiplier",
                    "beat_escalation_factor_per_beat",
                    "ball_speed_escalation_factor_per_beat",
                    "final_ball_speed_factor",
                    "final_mover_speed_rad_per_s",
                    "final_speed_ratio_vs_pre_drop",
                    "final_speed_ratio_vs_drop"):
            if music.get(key) is not None:
                tuning[key] = music[key]
    spec["payoff_tuning"] = tuning
    return tuning
