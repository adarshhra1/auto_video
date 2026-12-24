"""Registered format-A mover contracts shared by physics, assets and UI.

Adding a mover starts here. The contract describes its independent spec,
contact and tuning surface; runtime geometry belongs in simulation/engine.py
and artwork belongs in the asset theme. Consumers must query this registry
instead of maintaining their own lists of mover kinds.

Music coupling (2026-12-24): every registered mover is driven by the
same beat-drop section envelope from ``sse.music``
(``mover_speed_multiplier``): flat pre-drop speed, short smooth
ramp to at least 4x pre-drop at the drop, then per-beat speed
escalation on every beat after the drop until burst (v6), music
volume exactly 70% pre-drop / 100% post-drop. Radial movers scale angular velocity;
frequency movers (hammer/press/plunger/orbit) integrate their phase
at ``frequency_hz * multiplier`` in the engine, so the moving part
speeds up with the music whatever the theme. ``label`` is the
human name for UI/docs; ``speed_unit`` names its base-speed field's
unit. Spec field names (``blade``, ``blade_angular_speed_multiplier``)
stay for compatibility and mean "the mover" for non-radial themes.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class MoverContract:
    kind: str
    split_event: str
    motion_model: str
    speed_field: str
    supports_speed_profile: bool
    supports_asset_detail: bool
    label: str = "mover"
    speed_unit: str = "rad/s"


MOVER_CONTRACTS = {
    "radial_sweep": MoverContract(
        "radial_sweep", "blade_contact_begin", "radial",
        "angular_speed_rad_per_s", True, True,
        label="sword / radial blade", speed_unit="rad/s"),
    "bottom_hammer": MoverContract(
        "bottom_hammer", "mover_contact_begin", "vertical",
        "frequency_hz", False, False,
        label="hammer", speed_unit="Hz"),
    "side_press": MoverContract(
        "side_press", "mover_contact_begin", "press",
        "frequency_hz", False, False,
        label="side press", speed_unit="Hz"),
    "spring_plunger": MoverContract(
        "spring_plunger", "mover_contact_begin", "vertical",
        "frequency_hz", False, False,
        label="spring plunger", speed_unit="Hz"),
    "orbit_cutter": MoverContract(
        "orbit_cutter", "mover_contact_begin", "orbit",
        "frequency_hz", False, False,
        label="orbiting cutter / rotor", speed_unit="Hz"),
    "gear_ball": MoverContract(
        "gear_ball", "blade_contact_begin", "gear_orbit",
        "angular_speed_rad_per_s", True, True,
        label="spiked gear ball", speed_unit="rad/s"),
    # Formation drop (2026-12-24): no splitter mover; many balls are
    # sampled into a shape, held, dropped into the disc bowl, bounce,
    # then spring back to their slots and re-form the shape (payoff).
    "formation_drop": MoverContract(
        "formation_drop", "formation_reformed", "formation",
        "angular_speed_rad_per_s", False, True,
        label="formation drop disc", speed_unit="rad/s"),
}

ASSET_MECHANICS = {
    "rotating_sensor_splitter": "radial_sweep",
    "rotating_solid_splitter": "radial_sweep",
    "radial_sensor_splitter": "radial_sweep",
    "radial_solid_splitter": "radial_sweep",
    "bottom_hammer": "bottom_hammer",
    "side_press": "side_press",
    "spring_plunger": "spring_plunger",
    "orbit_cutter": "orbit_cutter",
    "gear_ball_splitter": "gear_ball",
    "gear_ball_solid_splitter": "gear_ball",
    "formation_drop": "formation_drop",
}

# Solid splitter bounce (Adarsh, 2026-12-24): for the two active
# simple assets the visible sword/gear is a real collider. Balls
# bounce back from its surface and split on contact; it must not
# pass through them as a sensor. This supersedes the old
# sensor-only cutter rule for these assets only. Archived assets
# keep their legacy sensor bindings unchanged.
SOLID_CUTTER_ASSETS = frozenset({"astrolabe-reliquary", "spiked-ball-arena"})
SOLID_CUTTER_CONTACT_MODE = "solid_bounce_split"


def apply_solid_cutter_defaults(spec: dict, asset_id: str | None = None) -> bool:
    """Convert a spec to the solid-cutter contract for active assets.

    Used when the dashboard/spec builder binds Astrolabe or Spiked
    Ball to a seed spec that may still carry the legacy sensor-only
    cutter. Returns False for every other (including archived)
    asset, leaving its binding untouched.
    """
    resolved = asset_id or ((spec.get("visual_design") or {}).get("asset_id"))
    if resolved not in SOLID_CUTTER_ASSETS:
        return False
    sim = spec.setdefault("simulation", {})
    for sen in sim.get("sensors", []):
        if isinstance(sen, dict) and sen.get("id") == "blade":
            sen["sensor_only"] = False
            sen["collision_response"] = "bounce"
    rules = sim.get("rules") or []
    if isinstance(rules, dict):
        rules = [rules.get("split_rule") or {}]
    for rule in rules:
        if isinstance(rule, dict) and rule.get("id") == "split_rule":
            rule["blade_contact_mode"] = SOLID_CUTTER_CONTACT_MODE
            rule["blade_collision_response"] = "bounce"
            rule["blade_passes_through"] = False
            rule["sustained_contact_force"] = False
            impulse = rule.get("impulse")
            if not isinstance(impulse, dict) or impulse.get("mode") != "reflect_bounce":
                speed = [420, 620]
                if isinstance(impulse, dict) and isinstance(
                        impulse.get("speed_px_per_s"), list):
                    speed = impulse["speed_px_per_s"]
                rule["impulse"] = {
                    "mode": "reflect_bounce",
                    "speed_px_per_s": speed,
                    "spread_deg": 30.0,
                    "restitution": 1.35,
                    "dramatic_bounce": True,
                    "boost_multiplier": 1.45,
                    "surface_velocity_transfer": 1.15,
                    "separation_pop_px_per_s": 260.0,
                    "min_normal_speed_px_per_s": 420.0,
                }
    return True


def mover_contract(kind: str = "radial_sweep") -> MoverContract:
    """Return the registered contract or fail with the unsupported kind."""
    try:
        return MOVER_CONTRACTS[kind]
    except KeyError:
        raise ValueError(f"unsupported mover kind {kind!r}") from None


def asset_mover_kind(mechanic: str) -> str | None:
    """Resolve an asset metadata mechanic name to its simulation mover kind."""
    return ASSET_MECHANICS.get(mechanic)


# Zero-gravity simple format (Adarsh, 2026-12-23, supersedes the
# gravity centre-drop for these two assets): balls move in random
# directions with no gravity, elastic bounces, no pile/settling.
# First ball starts at the exact centre with a seeded random
# direction; every split sends both children off in fresh random
# directions at the next generation colour. Two splitter artefacts
# (opposing swords / opposite-phase gear balls) for repeated
# contact. Fill/coverage threshold 0.65: in zero-g the balls stay
# distributed, and 0.85 area fraction is near random close packing
# (jamming), so coverage/burst uses 0.65 (~800-1100 balls).
ZERO_GRAVITY_ASSETS = frozenset({"astrolabe-reliquary", "spiked-ball-arena"})
ZERO_GRAVITY_DEFAULTS = {
    # Multiple artefacts only sometimes (Adarsh 2026-12-24); two is
    # the current simple-format choice, one remains valid/default
    # when it works better. Music is required (NCS beat-drop,
    # restored 2026-12-24), slow start first split 3-6 s, payoff
    # (burst) must land within 45 s or the video does not pass.
    "artefact_count": 2,
    "music_required": True,
    "first_split_window_seconds": [3.0, 6.0],
    "payoff_max_seconds": 45.0,
    "initial_speed_px_per_s": [480, 560],
    "split_speed_px_per_s": [420, 620],
    "fill_threshold": 0.84,
    "packed_percent_threshold": 100,
    "packing_fraction": 0.84,
    "solid_splitter": True,
    "cooldown_seconds": 0.35,
    "ball_restitution": 0.98,
    "chamber_restitution": 0.98,
    "friction": 0.0,
    # Beat-drop rule (Adarsh, 2026-12-24).
    "post_drop_speed_multiplier": 4.0,
    "pre_drop_volume_factor": 0.70,
    "post_drop_volume_factor": 1.0,
    "calm_multiplier": 0.65,
    "chaos_multiplier": 2.6,
    # Per-beat escalation after drop (Adarsh, 2026-12-24 v6):
    # +2% mover speed on every beat, monotonic until burst.
    "beat_escalation_enabled": True,
    "beat_escalation_factor_per_beat": 1.02,
    "beat_escalation_ramp_s": 0.18,
    "beat_escalation_max_mover_speed_rad_per_s": 5.0,
    # Dramatic bounce + ball-speed escalation (Adarsh v9):
    # split children blast off the splitter, balls x1.02/beat.
    "dramatic_bounce": True,
    "split_boost_multiplier": 1.45,
    "surface_velocity_transfer": 1.15,
    "separation_pop_px_per_s": 260.0,
    "min_normal_speed_px_per_s": 420.0,
    "split_spread_deg": 30.0,
    "split_restitution": 1.35,
    "ball_speed_escalation_enabled": True,
    "ball_speed_escalation_factor_per_beat": 1.025,
    "ball_speed_escalation_ramp_s": 0.18,
    "ball_speed_escalation_max_factor": 3.25,
}


def apply_zero_gravity_defaults(spec: dict) -> bool:
    """Apply the zero-gravity bundle to a NEW spec for the two
    simple assets. Returns False for other assets. Explicit
    --set / dashboard edits afterwards can still override."""
    asset_id = ((spec.get("visual_design") or {}).get("asset_id"))
    if asset_id not in ZERO_GRAVITY_ASSETS:
        return False
    d = ZERO_GRAVITY_DEFAULTS
    sim = spec["simulation"]
    sim["zero_gravity"] = True
    sim["gravity"] = {"x": 0, "y": 0}
    sim["initial_velocity_px_per_second"] = {"x": 0, "y": 0}
    sim["initial_velocity_random"] = {
        "speed_px_per_s": list(d["initial_speed_px_per_s"]),
        "angle_deg": [-180, 180],
    }
    mover = sim.setdefault("mover", {"kind": "radial_sweep"})
    mover["artefact_count"] = d["artefact_count"]
    apply_solid_cutter_defaults(spec, asset_id)
    for ent in sim.get("entities", []):
        ent["restitution"] = d["ball_restitution"]
        ent["friction"] = d["friction"]
    for col in sim.get("colliders", []):
        if col.get("shape") == "wall_segments":
            col["restitution"] = d["chamber_restitution"]
            col["friction"] = d["friction"]
    mats = sim.get("materials") or {}
    if isinstance(mats.get("ball"), dict):
        mats["ball"].update(restitution=d["ball_restitution"], friction=d["friction"])
    if isinstance(mats.get("chamber"), dict):
        mats["chamber"].update(restitution=d["chamber_restitution"], friction=d["friction"])
    for rule in sim.get("rules", []):
        if rule.get("id") == "split_rule":
            rule["cooldown_seconds"] = d["cooldown_seconds"]
            if isinstance(rule.get("conditions"), dict):
                rule["conditions"]["cooldown_seconds"] = d["cooldown_seconds"]
            rule["blade_contact_mode"] = "solid_bounce_split"
            rule["blade_collision_response"] = "bounce"
            rule["blade_passes_through"] = False
            rule["sustained_contact_force"] = False
            rule["impulse"] = {
                "mode": "reflect_bounce",
                "speed_px_per_s": list(d["split_speed_px_per_s"]),
                "spread_deg": d["split_spread_deg"],
                "restitution": d["split_restitution"],
                "dramatic_bounce": True,
                "boost_multiplier": d["split_boost_multiplier"],
                "surface_velocity_transfer":
                    d["surface_velocity_transfer"],
                "separation_pop_px_per_s":
                    d["separation_pop_px_per_s"],
                "min_normal_speed_px_per_s":
                    d["min_normal_speed_px_per_s"],
            }
        if rule.get("id") == "burst_rule":
            if isinstance(rule.get("conditions"), dict):
                # 100% packed: capacity from chamber/ball geometry.
                chamber = next((c for c in sim.get("colliders", [])
                                if c.get("shape") == "wall_segments"), {})
                ball = (sim.get("entities") or [{}])[0]
                R = float(chamber.get("inner_radius_px", 462))
                r = float(ball.get("radius_px", 13))
                capacity = int(d["packing_fraction"] * (R / r) ** 2)
                rule["conditions"].update({
                    "fill_threshold": round(capacity * r * r / (R * R), 6),
                    "packed_percent_threshold": 100,
                    "packing_fraction": d["packing_fraction"],
                    "packed_capacity_count": capacity,
                })
            rule["burst_source_offset"] = {"x": 0, "y": 0}
            rule["impulse"] = {"speed_px_per_s": [500, 1500],
                               "sideways_px_per_s": [-200, 200],
                               "upward_px_per_s": [0, 0]}
    # Slow start: seed-search scoring expects first split 3-6 s
    # (ball laps chamber before first splitter contact).
    seed_search = sim.get("seed_search")
    if isinstance(seed_search, dict):
        thresholds = seed_search.setdefault("acceptance_thresholds", {})
        if isinstance(thresholds, dict):
            thresholds["first_split_seconds"] = list(
                d["first_split_window_seconds"])
    audio = sim.get("audio")
    if isinstance(audio, dict):
        audio["music"] = True
    changed = spec.setdefault("changed_rule_numbers", {})
    if isinstance(changed, dict):
        changed.update({
            "gravity_y_px_per_s2": 0,
            "artefact_count": d["artefact_count"],
            "split_cooldown_seconds": d["cooldown_seconds"],
            "fill_threshold": d["fill_threshold"],
            "split_speed_min_px_per_s": d["split_speed_px_per_s"][0],
            "split_speed_max_px_per_s": d["split_speed_px_per_s"][1],
            "initial_speed_min_px_per_s": d["initial_speed_px_per_s"][0],
            "initial_speed_max_px_per_s": d["initial_speed_px_per_s"][1],
        })
        for k in list(changed):
            if k.startswith(("split_tangential", "split_perpendicular")):
                del changed[k]
    # Beat-drop defaults on any music block already present (never
    # invent a track here; assignment stays with music_integration).
    music = spec.get("music")
    if isinstance(music, dict):
        music.update({
            "drop_behaviour": "beat-drop",
            "calm_multiplier": d["calm_multiplier"],
            "chaos_multiplier": d["chaos_multiplier"],
            "post_drop_speed_multiplier":
                d["post_drop_speed_multiplier"],
            "pre_drop_volume_factor": d["pre_drop_volume_factor"],
            "post_drop_volume_factor": d["post_drop_volume_factor"],
            "calm_volume_factor": d["pre_drop_volume_factor"],
            "chaos_volume_factor": d["post_drop_volume_factor"],
            "beat_escalation_enabled":
                d["beat_escalation_enabled"],
            "beat_escalation_factor_per_beat":
                d["beat_escalation_factor_per_beat"],
            "beat_escalation_ramp_s":
                d["beat_escalation_ramp_s"],
            "beat_escalation_max_mover_speed_rad_per_s":
                d["beat_escalation_max_mover_speed_rad_per_s"],
            "ball_speed_escalation_enabled":
                d["ball_speed_escalation_enabled"],
            "ball_speed_escalation_factor_per_beat":
                d["ball_speed_escalation_factor_per_beat"],
            "ball_speed_escalation_ramp_s":
                d["ball_speed_escalation_ramp_s"],
            "ball_speed_escalation_max_factor":
                d["ball_speed_escalation_max_factor"],
        })
        blade = next(
            (x for x in sim.get("sensors") or []
             if isinstance(x, dict) and x.get("id") == "blade"), None)
        base = (mover.get("angular_speed_rad_per_s")
                or (blade or {}).get("angular_speed_rad_per_s"))
        if isinstance(base, (int, float)) and base:
            from sse.music import stamp_beat_drop_speeds

            stamp_beat_drop_speeds(spec, float(base))
    return True


# Radial blade start angle for NEW specs (2026-12-23). Coordinates are
# logical px with y down: 0 deg points right, 90 deg points down
# (where the single centre-dropped ball lands), -90 deg points up.
# Positive angular speed rotates clockwise on screen, so starting at
# -90 deg forced a half turn before first contact (showcase 1x spec:
# first split 2.23 s music-off, 3.55 s music-on with the calm 0.65x
# beat-drop envelope). 45 deg was chosen empirically on that spec
# (seeds 1-3): first split 0.49 s music-off / 0.89 s music-on, with
# equal or better growth; 60 deg and above catch the ball near the
# centre at ~0.17 s, before it has visibly dropped. Existing specs
# are never rewritten: this is applied only when a new spec/variant
# is created, and gear/frequency movers are untouched.
RADIAL_BLADE_INITIAL_ANGLE_DEG = 45.0


def apply_radial_blade_start_angle(spec: dict) -> bool:
    """Set the radial blade start angle on a newly created spec.

    No-op (returns False) for gear_ball and frequency movers, whose
    opening contact is already prompt. Returns True if changed.
    """
    simulation = spec.get("simulation") or {}
    mover = simulation.get("mover") or {}
    if mover.get("kind", "radial_sweep") != "radial_sweep":
        return False
    blade = next(
        (s for s in simulation.get("sensors") or []
         if isinstance(s, dict) and s.get("id") == "blade"),
        None,
    )
    if blade is None or blade.get("initial_angle_deg") == RADIAL_BLADE_INITIAL_ANGLE_DEG:
        return False
    blade["initial_angle_deg"] = RADIAL_BLADE_INITIAL_ANGLE_DEG
    return True
