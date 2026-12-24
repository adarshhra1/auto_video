"""Pymunk 7 mover-splitter simulation (default format A).

The moving splitter is theme-defined (``simulation.mover`` /
``sse.mechanics``): radial sword/blade by default, or bottom
hammer, side press, spring plunger, orbiting cutter. Legacy
``blade_*`` attribute/spec names mean "the mover" and stay for
spec compatibility. Beat-drop music drives every mover kind (see ``_advance_mover``):
flat pre-drop speed, short ramp at the drop, flat post-drop
speed at least 4x pre-drop (2026-12-24). Adaptive micro-substeps
inside each fixed substep keep mover surface displacement at or
below half a ball radius, so a fast post-drop mover cannot tunnel
past a ball between physics steps.

Implements the Section 2/3 physics contract:

* fixed timestep (<= 1/240 s), logical 1080x1920 px coordinates (y down),
* one ball at the centre; zero-gravity specs (``zero_gravity: true``,
  the two simple assets) give it a seeded random direction via
  ``initial_velocity_random`` and split children fresh random
  directions (impulse mode ``random_direction``), elastic bounces,
  no pile. Legacy gravity specs omit that and centre-drop,
* 160 static wall segments with capsule radius giving 20-40 px walls,
* kinematic mover (rotating blade / hammer / press / plunger /
  orbiting cutter) as sensor-only shape (no physical response),
* ``Space.on_collision(..., begin=...)`` contact-begin callbacks with
  per-ball cooldown and queued splits applied after ``Space.step``,
* measured fill-ratio burst and queued wall-removal transition,
* seed-only randomness, safety limits and full structured event logging.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass
from typing import Any

import pymunk

from sse.events.event_log import EventLog
from sse.formation import sample_formation
from sse.gear import gear_from_spec
from sse.mechanics import mover_contract
from sse.music import (
    ball_speed_escalation_factor,
    bpm_angular_speed,
    bpm_mover_frequency,
    mover_speed_multiplier,
    music_config,
    quantise_to_next_beat,
)


@dataclass
class Entity:
    entity_id: str
    generation: int
    body: pymunk.Body
    shape: pymunk.Circle
    radius: float
    next_eligible_time: float = 0.0
    pending_split: bool = False


class SwordSplitterEngine:
    """Deterministic Pymunk 7 simulation for sub-format A.

    Name kept for compatibility; the splitter mover is whichever
    kind the spec/theme defines (see module docstring).
    """

    def __init__(self, spec: dict[str, Any], *, seed: int | None = None, run_id: str | None = None) -> None:
        if spec.get("sub_format") != "A":
            raise ValueError("SwordSplitterEngine implements default sub-format A only")
        sim = spec["simulation"]
        if sim.get("engine") != "pymunk":
            raise ValueError("spec simulation.engine must be 'pymunk'")
        self.spec = spec
        self.sim = sim
        self.seed = int(spec["seed"] if seed is None else seed)
        self.run_id = run_id or f"{spec.get('video_id', 'video')}-seed{self.seed}"
        self.fps = int(spec["fps"])
        self.duration_seconds = float(spec["duration_seconds"])
        self.dt = float(sim["timestep_seconds"])
        substeps_float = (1.0 / self.fps) / self.dt
        self.substeps_per_frame = int(round(substeps_float))
        if abs(substeps_float - self.substeps_per_frame) > 1e-6:
            raise ValueError("1/fps must be an integer multiple of timestep_seconds")

        self.rng = random.Random(self.seed)
        self.event_log = EventLog(self.run_id, self.seed)
        self.space = pymunk.Space()
        self.space.gravity = (float(sim["gravity"]["x"]), float(sim["gravity"]["y"]))
        self.space.damping = 1.0
        self.space.iterations = 20
        self.space.sleep_time_threshold = float("inf")
        self.space.idle_speed_threshold = 0.0
        self.space.collision_slop = 0.1

        self.step_index = 0
        self.time_s = 0.0
        self.state = "running"
        self.burst_reached = False
        self.burst_time: float | None = None
        self.hold_seconds: float = 2.0
        self.hold_complete = False
        self.invalid_reason: str | None = None
        self.safety_violations: list[dict[str, Any]] = []
        self.first_split_time: float | None = None
        self._pending_splits: list[dict[str, Any]] = []
        self._spawn_times: list[float] = []
        self._in_step = False
        self._event_step_index = 0
        self._event_time = 0.0
        self._next_entity_index = 0
        self.entities: dict[str, Entity] = {}

        # Geometry / tuning parsed from the validated spec.
        self._parse_config(spec, sim)
        self._create_space_contents()
        self._log_initial_spawn()

    # ------------------------------------------------------------------
    # Spec parsing
    # ------------------------------------------------------------------
    def _parse_config(self, spec: dict[str, Any], sim: dict[str, Any]) -> None:
        self.categories = {str(k): int(v) for k, v in sim["collision_filters"]["categories"].items()}
        self.masks = {
            str(k): [str(x) for x in v]
            for k, v in sim["collision_filters"]["masks"].items()
        }
        ball = sim["entities"][0]
        self.ball_radius = float(ball["radius_px"])
        self.ball_mass = float(ball["mass"])
        self.ball_restitution = float(ball["restitution"])
        self.ball_friction = float(ball["friction"])

        chamber = next(c for c in sim["colliders"] if c.get("shape") == "wall_segments")
        self.center = (float(chamber["center"]["x"]), float(chamber["center"]["y"]))
        self.inner_radius = float(chamber["inner_radius_px"])
        self.wall_thickness = float(chamber["wall_thickness_px"])
        self.wall_segments = int(chamber["segments"])
        self.wall_restitution = float(chamber["restitution"])
        self.wall_friction = float(chamber["friction"])
        spikes = chamber.get("spikes") or {}
        self.spike_count = int(spikes.get("count", 0))
        self.spike_length = float(spikes.get("length_px", 0.0))
        self.spike_half_width = float(spikes.get("half_width_rad", 0.04))

        blade = next(s for s in sim["sensors"] if s.get("id") == "blade")
        self.blade_center = (float(blade["center"]["x"]), float(blade["center"]["y"]))
        self.blade_inner = float(blade["inner_radius_px"])
        self.blade_outer = float(blade["outer_radius_px"])
        self.blade_initial_angle = math.radians(float(blade["initial_angle_deg"]))
        self.blade_angular_speed = float(blade["angular_speed_rad_per_s"])
        self.blade_profile = self._parse_blade_speed_profile(blade, sim)
        self.blade_omega_state = self.blade_angular_speed
        self.mover = sim.get("mover") or {"kind": "radial_sweep"}
        self.mover_kind = str(self.mover.get("kind", "radial_sweep"))
        self.mover_contract = mover_contract(self.mover_kind)
        self.artefact_count = int(self.mover.get("artefact_count", 1))
        if self.artefact_count not in (1, 2):
            raise ValueError("simulation.mover.artefact_count must be 1 or 2")
        if self.artefact_count == 2 and self.mover_kind not in ("radial_sweep", "gear_ball"):
            raise ValueError("artefact_count 2 supports radial_sweep and gear_ball only")
        self.zero_gravity = bool(sim.get("zero_gravity"))
        self.formation = sim.get("formation") if isinstance(
            sim.get("formation"), dict) else None
        self.formation_slots: list[dict[str, Any]] = []
        self.formation_phase = "held" if self.formation else None
        self.formation_drop_time = None
        self.formation_reform_time = None
        self.formation_mean_error = None
        self.mover_frequency = float(self.mover.get("frequency_hz", 0.8))
        self.mover_stroke = float(self.mover.get("stroke_px", 180.0))
        # Gear-ball mover: internal ring gear + planet spiked ball.
        # Orbit angle integrates profile omega * music multiplier;
        # ball phase is a pure function of orbit angle (sse.gear), so
        # teeth stay meshed at any speed.
        self.gear = gear_from_spec(sim) if self.mover_kind == "gear_ball" else None
        if self.mover_kind == "gear_ball" and self.gear is None:
            raise ValueError("gear_ball mover requires simulation.mover.gear")
        self._gear_orbit_angle = self.blade_initial_angle
        # Frequency-mover phase integral (seconds of multiplier-
        # weighted time); phase = 2*pi*frequency*integral. Music
        # off / multiplier 1 reproduces the old fixed-rate phase.
        self._mover_phase_integral_s = 0.0
        # Optional beat-synced music (spec.music); absent = disabled and
        # every multiplier below is exactly 1.0 (legacy behaviour).
        self.music = music_config(spec)
        self.gravity_magnitude = math.hypot(
            float(sim["gravity"]["x"]), float(sim["gravity"]["y"])
        )

        rules = {r["id"]: r for r in sim["rules"]}
        split = rules["split_rule"]
        burst = rules["burst_rule"]
        self.split_rule = split
        self.burst_rule = burst
        self.split_cooldown = float(split.get("cooldown_seconds", split["conditions"]["cooldown_seconds"]))
        # offset_px_min is each child's centre offset from the source.
        # The floor is radius+1 (children just touching: centre distance
        # 2*radius+2); legacy specs that set 2*radius+4 keep their wider
        # separation, new dense-pile specs can set ~radius+2 so a split
        # does not teleport children across the pile.
        self.split_offset = max(
            float(split.get("offset_px_min", 2 * self.ball_radius + 4)),
            self.ball_radius + 1.0,
        )
        impulse = split["impulse"]
        # Split impulse modes:
        # * absent / "fountain_up" (legacy): children get a fresh
        #   upward fountain velocity from up/side ranges, source
        #   velocity discarded. Kept so old specs reproduce exactly.
        # * "inherit_tangential" (new gravity winners): children inherit
        #   the source velocity plus a small opposite nudge. The
        #   tangential range acts along the separation axis
        #   (perpendicular to the blade segment / gear orbit tangent,
        #   i.e. the mover's sweep direction); the perpendicular range
        #   is a smaller opposite jitter along the blade axis.
        self.split_impulse_mode = str(impulse.get("mode", "fountain_up"))
        # Solid splitter (2026-12-24 v5): blade/gear are real
        # colliders, balls bounce off the surface and split on
        # contact; children reflect incident velocity about the
        # contact normal. Legacy sensor_only specs unchanged.
        self.solid_splitter = (
            split.get("blade_contact_mode") == "solid_bounce_split")
        self.bounce_restitution = float(
            impulse.get("restitution", self.ball_restitution))
        self.bounce_spread_deg = float(impulse.get("spread_deg", 18.0))
        # Dramatic bounce (Adarsh, 2026-12-24 v9): split children
        # react dramatically -- reflected energy boosted, mover
        # surface velocity transferred, opposite tangential pop,
        # wider spread that grows with ball-speed escalation.
        # Legacy specs omit dramatic_bounce and reproduce exactly.
        self.dramatic_bounce = impulse.get("dramatic_bounce") is True
        self.bounce_boost_multiplier = float(
            impulse.get("boost_multiplier", 1.0))
        self.surface_velocity_transfer = float(
            impulse.get("surface_velocity_transfer", 1.0))
        self.separation_pop_px_per_s = float(
            impulse.get("separation_pop_px_per_s", 0.0))
        self.min_normal_speed = float(
            impulse.get("min_normal_speed_px_per_s", 180.0))
        self.bounce_metrics = []
        self._ball_speed_factor_applied = 1.0
        self.ball_speed_factor = 1.0
        if self.split_impulse_mode in ("random_direction", "reflect_bounce"):
            # Zero-g: each child gets a fresh seeded random direction
            # and speed; source velocity discarded so balls never
            # settle into a pile or a shared drift.
            self.random_speed_range = (
                float(impulse["speed_px_per_s"][0]),
                float(impulse["speed_px_per_s"][1]),
            )
            self.tangential_range = (0.0, 0.0)
            self.perpendicular_range = (0.0, 0.0)
            self.up_range = (0.0, 0.0)
            self.side_range = (0.0, 0.0)
        elif self.split_impulse_mode == "inherit_tangential":
            self.tangential_range = (
                float(impulse["tangential_px_per_s"][0]),
                float(impulse["tangential_px_per_s"][1]),
            )
            self.perpendicular_range = (
                float(impulse["perpendicular_px_per_s"][0]),
                float(impulse["perpendicular_px_per_s"][1]),
            )
            self.up_range = (0.0, 0.0)
            self.side_range = (0.0, 0.0)
        elif self.split_impulse_mode == "fountain_up":
            self.up_range = (float(impulse["up_px_per_s"][0]), float(impulse["up_px_per_s"][1]))
            self.side_range = (float(impulse["side_px_per_s"][0]), float(impulse["side_px_per_s"][1]))
            self.tangential_range = (0.0, 0.0)
            self.perpendicular_range = (0.0, 0.0)
        else:
            raise ValueError(
                f"unknown split_rule.impulse.mode {self.split_impulse_mode!r}")

        self.fill_threshold = float(burst["conditions"]["fill_threshold"])
        # 100% packed burst (2026-12-24 v5): capacity = random
        # close packing of equal circles in the chamber,
        # floor(packing_fraction * (R/r)^2) balls; packed_percent
        # = 100 * count / capacity. Burst only at >=100, never at
        # an earlier fill threshold. packing_fraction 0.84 is the
        # 2D random-close-packing area fraction (hex max 0.9069 is
        # unreachable dynamically / with the mover inside).
        bcond = burst["conditions"]
        self.packed_percent_threshold = bcond.get(
            "packed_percent_threshold")
        self.packing_fraction = float(bcond.get("packing_fraction", 0.84))
        self.packed_capacity_count = int(
            self.packing_fraction
            * (self.inner_radius / self.ball_radius) ** 2)
        self.burst_packed_percent = None
        self.burst_source_offset = (
            float(burst["burst_source_offset"]["x"]),
            float(burst["burst_source_offset"]["y"]),
        )
        b_impulse = burst["impulse"]
        self.burst_speed_range = (float(b_impulse["speed_px_per_s"][0]), float(b_impulse["speed_px_per_s"][1]))
        self.burst_side_range = tuple(float(v) for v in b_impulse["sideways_px_per_s"])
        self.burst_up_range = tuple(float(v) for v in b_impulse["upward_px_per_s"])
        hold = burst["post_burst_hold_seconds"]
        self.post_burst_hold_range = (float(hold[0]), float(hold[1]))
        self.hold_seconds = 0.5 * (self.post_burst_hold_range[0] + self.post_burst_hold_range[1])

        self.population_cap = int(sim["population_cap"])
        self.max_total_spawned = int(sim["max_total_spawned"])
        self.spawn_rate_cap = float(sim["spawn_rate_cap_per_second"])
        self.max_speed = float(sim["max_speed_px_per_second"])
        self.min_radius = float(sim["min_entity_radius_px"])
        self.initial_position = (
            float(sim["initial_position"]["x"]),
            float(sim["initial_position"]["y"]),
        )
        self.initial_velocity = (
            float(sim["initial_velocity_px_per_second"]["x"]),
            float(sim["initial_velocity_px_per_second"]["y"]),
        )
        # Optional seeded random opening velocity (future zero-g):
        #   "initial_velocity_random": {
        #       "speed_px_per_s": [min, max],      # required
        #       "angle_deg": [min, max]}           # optional, default full circle
        # Draw order is angle first, then speed, from the seed RNG
        # before any split draws, so a seed fully determines the
        # opening. Absent = exactly initial_velocity (gravity specs
        # centre-drop from rest and omit this block).
        self.initial_velocity_random = sim.get("initial_velocity_random")
        if self.initial_velocity_random:
            raw = self.initial_velocity_random
            speed_lo, speed_hi = (float(v) for v in raw["speed_px_per_s"])
            angle_lo, angle_hi = (
                float(v) for v in raw.get("angle_deg", [-180.0, 180.0]))
            angle = math.radians(self.rng.uniform(angle_lo, angle_hi))
            speed = self.rng.uniform(speed_lo, speed_hi)
            self.initial_velocity_effective = (
                self.initial_velocity[0] + speed * math.cos(angle),
                self.initial_velocity[1] + speed * math.sin(angle),
            )
        else:
            self.initial_velocity_effective = self.initial_velocity
        self.total_spawned = 0

    def _parse_blade_speed_profile(
        self, blade: dict[str, Any], sim: dict[str, Any]
    ) -> dict[str, Any]:
        """Parse the optional deterministic blade angular-speed profile."""
        raw = blade.get("speed_profile")
        if raw is None:
            return {"type": "constant"}
        if not isinstance(raw, dict):
            raise ValueError("blade speed_profile must be an object")
        kind = raw.get("type")
        if kind == "constant":
            return {"type": "constant"}
        profiles = {
            "sine": (
                "amplitude", "period_s", "phase_rad",
            ),
            "multi_sine": (
                "amplitude", "period_s", "phase_rad",
                "amplitude_2", "period_2_s", "phase_2_rad",
            ),
            "pulse": (
                "amplitude", "period_s", "phase_rad", "sharpness",
            ),
            "chirp": (
                "amplitude", "period_start_s", "period_end_s", "phase_rad",
            ),
            "ramp": (
                "start_scale", "end_scale", "curve_power",
            ),
            "gravity_rotor": (
                "gravity_gain_rad_per_s2", "damping_per_s",
            ),
        }
        if kind not in profiles:
            raise ValueError(f"unknown blade speed_profile type {kind!r}")
        required = profiles[kind]
        missing = [key for key in required if key not in raw]
        extra = [key for key in raw if key != "type" and key not in required]
        if missing or extra:
            raise ValueError(
                f"blade speed_profile {kind!r} keys mismatch; missing={missing}, extra={extra}"
            )
        profile: dict[str, Any] = {"type": kind}
        for key in required:
            value = raw[key]
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"blade speed_profile.{key} must be a number")
            value_f = float(value)
            if not math.isfinite(value_f):
                raise ValueError(f"blade speed_profile.{key} must be finite")
            profile[key] = value_f
        return profile

    def _profile_omega(self, t: float) -> float:
        """Time-based angular speed in rad/s; gravity_rotor is advanced separately."""
        base = self.blade_angular_speed
        profile = self.blade_profile
        kind = profile["type"]
        if kind == "constant":
            return base
        if kind == "sine":
            return base * (
                1.0
                + profile["amplitude"]
                * math.sin(2.0 * math.pi * t / profile["period_s"] + profile["phase_rad"])
            )
        if kind == "multi_sine":
            first = profile["amplitude"] * math.sin(
                2.0 * math.pi * t / profile["period_s"] + profile["phase_rad"]
            )
            second = profile["amplitude_2"] * math.sin(
                2.0 * math.pi * t / profile["period_2_s"] + profile["phase_2_rad"]
            )
            return base * (1.0 + first + second)
        if kind == "pulse":
            raw = 0.5 + 0.5 * math.sin(
                2.0 * math.pi * t / profile["period_s"] + profile["phase_rad"]
            )
            sharpness = profile["sharpness"]
            shaped = 0.5 + 0.5 * math.tanh(sharpness * (raw - 0.5)) / math.tanh(sharpness / 2.0)
            return base * (1.0 + profile["amplitude"] * (2.0 * shaped - 1.0))
        if kind == "chirp":
            duration = max(1e-6, self.duration_seconds)
            u = min(max(t / duration, 0.0), 1.0)
            f0 = 1.0 / profile["period_start_s"]
            f1 = 1.0 / profile["period_end_s"]
            phase = 2.0 * math.pi * (
                f0 * t + 0.5 * (f1 - f0) * t * t / duration
            ) + profile["phase_rad"]
            return base * (1.0 + profile["amplitude"] * math.sin(phase))
        if kind == "ramp":
            duration = max(1e-6, self.duration_seconds)
            u = min(max(t / duration, 0.0), 1.0)
            smooth = u * u * (3.0 - 2.0 * u)
            shaped = smooth ** profile["curve_power"]
            scale = profile["start_scale"] + (
                profile["end_scale"] - profile["start_scale"]
            ) * shaped
            return base * scale
        raise ValueError(f"unsupported time-based profile {kind!r}")

    def _mover_music_multiplier(self, t: float) -> float:
        """Beat-sync multiplier for this theme's mover at time t.

        Same calm->chaos section envelope + beat pulse for every
        mover kind (sword/blade, hammer, press, plunger, rotor);
        radial movers scale angular speed, frequency movers scale
        frequency_hz. 1.0 when music is disabled. See sse.music.
        """
        if self.mover_contract.motion_model in ("radial", "gear_orbit"):
            return mover_speed_multiplier(
                self.music, t, self.blade_angular_speed,
                speed_kind="angular")
        return mover_speed_multiplier(
            self.music, t, self._mover_base_frequency(),
            speed_kind="frequency")

    # Back-compat alias (tests / older callers).
    _music_multiplier = _mover_music_multiplier

    def _mover_base_frequency(self) -> float:
        """Frequency-mover base Hz; bpm mode supplies it when 0."""
        if self.mover_frequency != 0.0:
            return self.mover_frequency
        if (self.music["enabled"]
                and self.music["sync_mode"] == "bpm"
                and self.music["bpm"]):
            return bpm_mover_frequency(
                self.music["bpm"], self.music["rotations_per_beat"])
        return 0.0

    def _quantise_eligible(self, t: float) -> float:
        """Split-cooldown release time; splits mode rounds up to a beat."""
        if self.music["enabled"] and self.music["sync_mode"] == "splits":
            return quantise_to_next_beat(
                t, self.music["beat_times"], self.music["start_offset_s"]
            )
        return t

    def _microstep_count(self, t: float) -> int:
        """Micro-substeps so mover surface moves <= half ball radius.

        Beat-drop post speed is >=4x pre-drop (2026-12-24); at the
        simple-format speeds one fixed substep (1/240 s) already
        satisfies this (tip displacement ~1 px), but a fast legacy
        mover would jump past balls between steps. Splitting the
        fixed substep (same total dt, same event timing) is the
        swept-collision guard. Capped at 64 for bounded cost.
        """
        model = self.mover_contract.motion_model
        mult = abs(self._mover_music_multiplier(t))
        if model in ("radial", "gear_orbit"):
            if self.blade_profile["type"] == "gravity_rotor":
                omega = abs(self.blade_omega_state) * mult
            elif (self.music["enabled"]
                    and self.music["sync_mode"] == "bpm"
                    and self.blade_angular_speed == 0.0
                    and self.music["bpm"]):
                omega = abs(bpm_angular_speed(
                    self.music["bpm"],
                    self.music["rotations_per_beat"])) * mult
            else:
                omega = abs(self._profile_omega(t)) * mult
            displacement = omega * self.blade_outer * self.dt
        else:
            frequency = self._mover_base_frequency()
            peak = (2.0 * math.pi if model == "orbit" else math.pi) \
                * self.mover_stroke * frequency * mult
            displacement = peak * self.dt
        limit = 0.5 * self.ball_radius
        if displacement <= limit or limit <= 0:
            return 1
        return min(64, int(math.ceil(displacement / limit)))

    def _advance_mover(self, dt: float | None = None,
                       t_mid: float | None = None) -> None:
        """Set kinematic mover motion for the upcoming fixed step.

        Radial mover: profile omega * music multiplier (gravity
        rotor state integrates unscaled, music scales the applied
        omega). Frequency movers: phase integrates the music
        multiplier, ``phase(t) = 2*pi*f * integral(multiplier dt)``
        (midpoint rule per fixed step, exact for multiplier 1), and
        body velocity is the analytic derivative scaled by the
        multiplier, so hammer/press/plunger/orbit speed rises with
        the calm->chaos envelope and pulses on beats exactly like
        the sword does.
        """
        dt = self.dt if dt is None else float(dt)
        if t_mid is None:
            t_mid = (self.step_index + 0.5) * self.dt
        model = self.mover_contract.motion_model
        if model == "formation":
            return
        if model == "gear_orbit":
            omega = self._profile_omega(t_mid) * self._mover_music_multiplier(t_mid)
            # Midpoint position for the step; phase locked to orbit.
            theta_mid = self._gear_orbit_angle + omega * dt / 2.0
            self._gear_orbit_angle += omega * dt
            gear = self.gear
            for body, offset in zip(self.mover_bodies, self._gear_phase_offsets):
                theta = theta_mid + offset
                body.position = gear.ball_center(self.center, theta)
                body.velocity = (
                    -gear.orbit_radius * omega * math.sin(theta),
                    gear.orbit_radius * omega * math.cos(theta),
                )
                body.angle = gear.ball_phase(theta)
                body.angular_velocity = gear.spin_ratio * omega
            return
        if model != "radial":
            mult = self._mover_music_multiplier(t_mid)
            frequency = self._mover_base_frequency()
            phase = 2.0 * math.pi * frequency * (
                self._mover_phase_integral_s + mult * dt / 2.0)
            self._mover_phase_integral_s += mult * dt
            progress = 0.5 - 0.5 * math.cos(phase)
            if model == "vertical":
                x, base_y = self.blade_center
                self.blade_body.position = (x, base_y - self.mover_stroke * progress)
                self.blade_body.velocity = (
                    0.0,
                    -self.mover_stroke * math.pi * frequency * mult
                    * math.sin(phase),
                )
            elif model == "press":
                for body, side in zip(self.mover_bodies, (-1.0, 1.0)):
                    x = self.center[0] + side * (self.inner_radius - self.mover_stroke * progress)
                    body.position = (x, self.center[1])
                    body.velocity = (
                        -side * self.mover_stroke * math.pi * frequency
                        * mult * math.sin(phase),
                        0.0,
                    )
            elif model == "orbit":
                angle = phase - math.pi / 2.0
                self.blade_body.position = (
                    self.center[0] + self.mover_stroke * math.cos(angle),
                    self.center[1] + self.mover_stroke * math.sin(angle),
                )
                self.blade_body.velocity = (
                    -self.mover_stroke * 2.0 * math.pi * frequency * mult
                    * math.sin(angle),
                    self.mover_stroke * 2.0 * math.pi * frequency * mult
                    * math.cos(angle),
                )
                self.blade_body.angle = angle + math.pi
                self.blade_body.angular_velocity = (
                    2.0 * math.pi * frequency * mult)
            return
        if self.blade_profile["type"] == "gravity_rotor":
            profile = self.blade_profile
            angle = float(self.blade_body.angle)
            omega = self.blade_omega_state
            gravity_scale = self.gravity_magnitude / 1750.0
            alpha = (
                profile["gravity_gain_rad_per_s2"] * gravity_scale * math.cos(angle)
                - profile["damping_per_s"] * (omega - self.blade_angular_speed)
            )
            omega_new = omega + alpha * dt
            self.blade_omega_state = omega_new
            # State integrates unscaled; music scales the applied omega.
            for body in self.mover_bodies:
                body.angular_velocity = omega_new * self._mover_music_multiplier(t_mid)
            return
        if (
            self.music["enabled"]
            and self.music["sync_mode"] == "bpm"
            and self.blade_angular_speed == 0.0
            and self.music["bpm"]
        ):
            # No base speed to scale: use the bpm speed directly,
            # still shaped by the calm->chaos section envelope.
            omega = bpm_angular_speed(
                self.music["bpm"], self.music["rotations_per_beat"]
            ) * self._mover_music_multiplier(t_mid)
            for body in self.mover_bodies:
                body.angular_velocity = omega
            return
        omega = self._profile_omega(t_mid) * self._mover_music_multiplier(t_mid)
        for body in self.mover_bodies:
            body.angular_velocity = omega

    # Back-compat alias (older callers/tests).
    _advance_blade = _advance_mover

    def _filter(self, role: str) -> pymunk.ShapeFilter:
        categories = self.categories[role]
        mask = 0
        for name in self.masks[role]:
            mask |= self.categories[name]
        return pymunk.ShapeFilter(categories=categories, mask=mask)

    # ------------------------------------------------------------------
    # Space construction
    # ------------------------------------------------------------------
    def _create_space_contents(self) -> None:
        self._create_chamber_walls()
        self._create_blade()
        if self.formation:
            self._create_formation_balls()
        else:
            self._create_initial_ball()

    def _create_chamber_walls(self) -> None:
        cx, cy = self.center
        half_thickness = self.wall_thickness / 2.0
        centreline_radius = self.inner_radius + half_thickness
        cat = self.categories["chamber_wall"]
        filt = self._filter("chamber_wall")
        self.wall_shapes: list[pymunk.Segment] = []
        for i in range(self.wall_segments):
            a0 = 2.0 * math.pi * i / self.wall_segments
            a1 = 2.0 * math.pi * (i + 1) / self.wall_segments
            p0 = (cx + centreline_radius * math.cos(a0), cy + centreline_radius * math.sin(a0))
            p1 = (cx + centreline_radius * math.cos(a1), cy + centreline_radius * math.sin(a1))
            segment = pymunk.Segment(self.space.static_body, p0, p1, half_thickness)
            segment.elasticity = self.wall_restitution
            segment.friction = self.wall_friction
            segment.collision_type = cat
            segment.filter = filt
            self.space.add(segment)
            self.wall_shapes.append(segment)
        # Inward chamber spikes (spiked-robot-arena): each tooth is two
        # static segments base->tip using the exact geometry the theme
        # draws, so balls bounce off the visible teeth.
        self.spike_shapes: list = []
        if self.gear is not None:
            # Ring gear teeth: static polygons with exactly the
            # geometry the theme draws (sse.gear), balls bounce off
            # the visible teeth and roll in the gaps.
            for i in range(self.gear.ring_teeth):
                tooth = pymunk.Poly(
                    self.space.static_body,
                    self.gear.ring_tooth_polygon(self.center, i))
                tooth.elasticity = self.wall_restitution
                tooth.friction = self.wall_friction
                tooth.collision_type = cat
                tooth.filter = filt
                self.space.add(tooth)
                self.spike_shapes.append(tooth)
            return
        for i in range(self.spike_count):
            a = 2.0 * math.pi * i / self.spike_count
            hw = self.spike_half_width
            tip_r = self.inner_radius - self.spike_length
            tip = (cx + tip_r * math.cos(a), cy + tip_r * math.sin(a))
            for sign in (-1.0, 1.0):
                base = (cx + self.inner_radius * math.cos(a + sign * hw),
                        cy + self.inner_radius * math.sin(a + sign * hw))
                tooth = pymunk.Segment(self.space.static_body, base, tip, 2.0)
                tooth.elasticity = self.wall_restitution
                tooth.friction = self.wall_friction
                tooth.collision_type = cat
                tooth.filter = filt
                self.space.add(tooth)
                self.spike_shapes.append(tooth)

    def _create_blade(self) -> None:
        self.mover_bodies: list[pymunk.Body] = []
        self.mover_shapes: list[pymunk.Shape] = []
        if self.mover_kind == "formation_drop":
            body = pymunk.Body(body_type=pymunk.Body.KINEMATIC)
            body.position = self.center
            self.space.add(body)
            self.mover_bodies.append(body)
            self.blade_body = body
            self.blade_shape = None
            return
        if self.mover_kind == "gear_ball":
            self._create_gear_ball()
            return
        if self.mover_kind == "radial_sweep":
            definitions = [("blade", self.blade_center, self.blade_initial_angle,
                            (self.blade_inner, 0), (self.blade_outer, 0))]
            if self.artefact_count == 2:
                definitions.append(
                    ("blade_2", self.blade_center,
                     self.blade_initial_angle + math.pi,
                     (self.blade_inner, 0), (self.blade_outer, 0)))
        elif self.mover_kind == "bottom_hammer":
            center = (self.center[0], self.center[1] + self.inner_radius - 70)
            self.blade_center = center
            definitions = [("hammer", center, 0.0, (-150, 0), (150, 0))]
        elif self.mover_kind == "spring_plunger":
            center = (self.center[0], self.center[1] + self.inner_radius - 55)
            self.blade_center = center
            definitions = [("plunger", center, 0.0, (0, -210), (0, 0))]
        elif self.mover_kind == "side_press":
            definitions = [
                ("press_left", (self.center[0] - self.inner_radius, self.center[1]), 0.0,
                 (0, -self.inner_radius), (0, self.inner_radius)),
                ("press_right", (self.center[0] + self.inner_radius, self.center[1]), 0.0,
                 (0, -self.inner_radius), (0, self.inner_radius)),
            ]
        elif self.mover_kind == "orbit_cutter":
            center = (self.center[0], self.center[1] - self.mover_stroke)
            self.blade_center = center
            definitions = [("orbit_cutter", center, math.pi / 2.0, (0, 0), (320, 0))]
        else:
            raise ValueError(f"unsupported mover kind {self.mover_kind!r}")

        for mover_id, position, angle, a, b in definitions:
            body = pymunk.Body(body_type=pymunk.Body.KINEMATIC)
            body.position = position
            body.angle = angle
            body.velocity = (0.0, 0.0)
            if self.mover_contract.motion_model == "radial":
                # Initial velocity already carries the music
                # multiplier at t=0 (beat at 0 = pulsed start).
                if (self.music["enabled"]
                        and self.music["sync_mode"] == "bpm"
                        and self.blade_angular_speed == 0.0
                        and self.music["bpm"]):
                    body.angular_velocity = bpm_angular_speed(
                        self.music["bpm"],
                        self.music["rotations_per_beat"],
                    ) * self._mover_music_multiplier(0.0)
                elif self.blade_profile["type"] == "gravity_rotor":
                    body.angular_velocity = (
                        self.blade_angular_speed
                        * self._mover_music_multiplier(0.0))
                else:
                    body.angular_velocity = (
                        self._profile_omega(0.0)
                        * self._mover_music_multiplier(0.0))
            elif self.mover_contract.motion_model == "orbit":
                frequency = self._mover_base_frequency()
                mult = self._mover_music_multiplier(0.0)
                body.velocity = (
                    self.mover_stroke * 2.0 * math.pi * frequency * mult,
                    0.0,
                )
                body.angular_velocity = 2.0 * math.pi * frequency * mult
            else:
                body.angular_velocity = 0.0
            shape = pymunk.Segment(body, a, b, 2.0)
            shape.sensor = not self.solid_splitter
            # Dramatic bounce: mover elasticity >1 makes even
            # cooldown contacts lively (product with ball
            # elasticity is the solver restitution).
            shape.elasticity = (
                max(self.ball_restitution, self.bounce_restitution)
                if self.solid_splitter else 0.0)
            shape.friction = 0.0
            shape.collision_type = self.categories["blade_sensor"]
            shape.filter = self._filter("blade_sensor")
            shape.role = "blade"
            shape.mover_id = mover_id
            shape.split_axis_offset = (math.pi / 2.0
                                       if mover_id.startswith("press_")
                                       or mover_id == "plunger" else 0.0)
            self.space.add(body, shape)
            self.mover_bodies.append(body)
            self.mover_shapes.append(shape)
            self.space.on_collision(
                self.categories["blade_sensor"], self.categories["ball"],
                begin=self._on_blade_begin)
        self.blade_body = self.mover_bodies[0]
        self.blade_shape = self.mover_shapes[0]

    def _create_gear_ball(self) -> None:
        """Spiked gear ball sensor: core circle + tooth polygons.

        Sensor only - touching any ball splits it, the ball never
        pushes or carries anything. Tooth polygons are exactly the
        drawn geometry (sse.gear ball-local trapezoids).
        """
        gear = self.gear
        omega = self._profile_omega(0.0) * self._mover_music_multiplier(0.0)
        self._gear_phase_offsets = [0.0] + ([math.pi] if self.artefact_count == 2 else [])
        self.mover_bodies = []
        self.mover_shapes = []
        for index, offset in enumerate(self._gear_phase_offsets):
            theta = self._gear_orbit_angle + offset
            body = pymunk.Body(body_type=pymunk.Body.KINEMATIC)
            body.position = gear.ball_center(self.center, theta)
            body.angle = gear.ball_phase(theta)
            body.velocity = (-gear.orbit_radius * omega * math.sin(theta),
                             gear.orbit_radius * omega * math.cos(theta))
            body.angular_velocity = gear.spin_ratio * omega
            shapes: list[pymunk.Shape] = [pymunk.Circle(body, gear.ball_root_radius)]
            for i in range(gear.ball_teeth):
                shapes.append(pymunk.Poly(body, gear.ball_tooth_polygon_local(i)))
            mover_id = "gear_ball" if index == 0 else "gear_ball_2"
            for shape in shapes:
                shape.sensor = not self.solid_splitter
                shape.elasticity = (
                    max(self.ball_restitution, self.bounce_restitution)
                    if self.solid_splitter else 0.0)
                shape.friction = 0.0
                shape.collision_type = self.categories["blade_sensor"]
                shape.filter = self._filter("blade_sensor")
                shape.role = "blade"
                shape.mover_id = mover_id
                shape.split_axis_offset = 0.0
            self.space.add(body, *shapes)
            self.mover_bodies.append(body)
            self.mover_shapes.extend(shapes)
        self.space.on_collision(
            self.categories["blade_sensor"], self.categories["ball"],
            begin=self._on_blade_begin)
        self.blade_body = self.mover_bodies[0]
        self.blade_shape = self.mover_shapes[0]


    def _new_ball(
        self,
        position: tuple[float, float],
        velocity: tuple[float, float],
        generation: int,
        next_eligible_time: float,
    ) -> Entity:
        entity_id = f"e{self._next_entity_index}"
        self._next_entity_index += 1
        body = pymunk.Body(
            self.ball_mass,
            pymunk.moment_for_circle(self.ball_mass, 0.0, self.ball_radius),
        )
        body.position = position
        body.velocity = velocity
        shape = pymunk.Circle(body, self.ball_radius)
        shape.elasticity = self.ball_restitution
        shape.friction = self.ball_friction
        shape.collision_type = self.categories["ball"]
        shape.filter = self._filter("ball")
        shape.entity_id = entity_id
        self.space.add(body, shape)
        entity = Entity(
            entity_id=entity_id,
            generation=generation,
            body=body,
            shape=shape,
            radius=self.ball_radius,
            next_eligible_time=next_eligible_time,
        )
        self.entities[entity_id] = entity
        self.total_spawned += 1
        return entity

    def _create_initial_ball(self) -> None:
        self._new_ball(
            self.initial_position,
            self.initial_velocity_effective,
            generation=0,
            next_eligible_time=0.0,
        )

    def _create_formation_balls(self) -> None:
        self.formation_slots = sample_formation(self.formation)
        # Held: no gravity until drop; balls rest exactly in shape.
        self.space.gravity = (0.0, 0.0)
        for slot in self.formation_slots:
            ent = self._new_ball((slot["x"], slot["y"]), (0.0, 0.0),
                           generation=int(slot["generation"]),
                           next_eligible_time=0.0)
            if self.formation.get("shape") in ("disc", "image"):
                # Flat-cylinder columns: balls bounce vertically on
                # the top face; no ball-ball pile collisions.
                ent.shape.filter = pymunk.ShapeFilter(
                    categories=self.categories["ball"], mask=0)
        self._disc_apex_y = [float(slot["y"]) for slot in self.formation_slots]
        self._disc_y = [float(slot["y"]) for slot in self.formation_slots]
        self._disc_vy = [0.0] * len(self.formation_slots)
        self._disc_bounce_heights = []  # (radial_fraction, height_px)
        self._disc_landings = 0
        self._formation_entities = list(self.entities.values())
        # Landing relaunch: each radial band bounces back up at its
        # own speed (pendulum-wave), so balls keep bouncing/notes
        # instead of settling in a pile.
        self._formation_relaunch: list[str] = []
        self.space.on_collision(
            self.categories["chamber_wall"], self.categories["ball"],
            begin=self._on_formation_landing)

    def _on_formation_landing(self, arbiter, space, data) -> None:
        if self.formation_phase != "dropped":
            return
        for shape in arbiter.shapes:
            eid = getattr(shape, "entity_id", None)
            if eid and eid not in self._formation_relaunch:
                self._formation_relaunch.append(eid)

    def _log_initial_spawn(self) -> None:
        if self.formation:
            self.event_log.add(
                "spawn", step_index=0, time_s=0.0,
                rule_id="formation_hold", entity_id="formation",
                generation=0, position_before=self.center,
                velocity_before=(0.0, 0.0), position_after=self.center,
                velocity_after=(0.0, 0.0), accepted=True,
                entity_count_before=0,
                entity_count_after=self.entity_count,
                fill_ratio_before=0.0, fill_ratio_after=self.fill_ratio)
            return
        entity = self.entities["e0"]
        self.event_log.add(
            "spawn",
            step_index=0,
            time_s=0.0,
            rule_id="initial_spawn",
            entity_id=entity.entity_id,
            generation=entity.generation,
            position_before=self.initial_position,
            velocity_before=self.initial_velocity_effective,
            position_after=self.initial_position,
            velocity_after=self.initial_velocity_effective,
            accepted=True,
            entity_count_before=0,
            entity_count_after=1,
            fill_ratio_before=0.0,
            fill_ratio_after=self.fill_ratio_for_count(1),
        )

    # ------------------------------------------------------------------
    # Measurements and snapshots
    # ------------------------------------------------------------------
    def fill_ratio_for_count(self, count: int) -> float:
        return float(count) * self.ball_radius ** 2 / (self.inner_radius ** 2)

    @property
    def entity_count(self) -> int:
        return len(self.entities)

    @property
    def fill_ratio(self) -> float:
        return self.fill_ratio_for_count(self.entity_count)

    @property
    def packed_percent(self) -> float:
        if not self.packed_capacity_count:
            return 0.0
        return 100.0 * self.entity_count / self.packed_capacity_count

    @property
    def payoff_reached(self) -> bool:
        """Legacy alias for burst_reached (pre-2026-12-23 name)."""
        return self.burst_reached

    @property
    def terminal_time(self) -> float | None:
        if self.burst_time is not None:
            return self.burst_time + self.hold_seconds
        return None

    @property
    def finished(self) -> bool:
        return (self.hold_complete or self.state == "invalid"
                or self.time_s >= self.duration_seconds - 1e-9)

    def snapshot(self) -> dict[str, Any]:
        entities = []
        disc = bool(self.formation
                    and self.formation.get("shape") in ("disc", "image"))
        for idx, entity in enumerate(self.entities.values()):
            body = entity.body
            if disc:
                slot = self.formation_slots[idx]
                entities.append({
                    "id": entity.entity_id,
                    "generation": entity.generation,
                    "radius": round(entity.radius, 6),
                    "x": round(float(slot["x"]), 6),
                    "y": round(float(self._disc_y[idx]), 6),
                    "vx": 0.0,
                    "vy": round(float(self._disc_vy[idx]), 6),
                    "angle": 0.0,
                    **({"color": slot["color"]} if slot.get("color") else {}),
                })
                continue
            entities.append({
                "id": entity.entity_id,
                "generation": entity.generation,
                "radius": round(entity.radius, 6),
                "x": round(float(body.position.x), 6),
                "y": round(float(body.position.y), 6),
                "vx": round(float(body.velocity.x), 6),
                "vy": round(float(body.velocity.y), 6),
                "angle": round(float(body.angle), 6),
            })
        return {
            "step_index": self.step_index,
            "time_s": round(self.time_s, 6),
            "state": self.state,
            "entity_count": self.entity_count,
            "fill_ratio": round(self.fill_ratio, 6),
            "packed_percent": round(self.packed_percent, 4),
            "ball_speed_factor": round(
                float(getattr(self, "ball_speed_factor", 1.0)), 6),
            "packed_capacity_count": self.packed_capacity_count,
            "blade_angle": round(float(self._gear_orbit_angle if self.gear is not None else self.blade_body.angle), 6) if hasattr(self, "blade_body") else None,
            "blade_angular_speed": round(float(self.blade_body.angular_velocity), 6) if hasattr(self, "blade_body") else None,
            "movers": list({shape.mover_id: {
                        "id": shape.mover_id,
                        "x": round(float(shape.body.position.x), 6),
                        "y": round(float(shape.body.position.y), 6),
                        "angle": round(float(shape.body.angle), 6)}
                       for shape in getattr(self, "mover_shapes", [])}.values()),
            "entities": entities,
            "formation_phase": self.formation_phase,
            "disc_bounce": (self.disc_bounce_metrics()
                            if self.formation and self.formation.get(
                                "shape") in ("disc", "image") else None),
            "formation_mean_error_px": (
                round(float(self.formation_mean_error), 3)
                if self.formation_mean_error is not None else None),
        }

    # ------------------------------------------------------------------
    # Collision callback (no mutations inside Space.step)
    # ------------------------------------------------------------------
    def _on_blade_begin(self, arbiter: pymunk.Arbiter, space: pymunk.Space, data: Any) -> None:
        # Solid splitter: let the solver bounce the ball off the
        # surface; split is queued after the step. Sensor legacy:
        # no collision response, ball passes through.
        arbiter.process_collision = bool(self.solid_splitter)
        if self.state != "running" or self._in_step is False:
            return
        ball_shape = None
        mover_shape = None
        for shape in arbiter.shapes:
            if hasattr(shape, "entity_id"):
                ball_shape = shape
            elif hasattr(shape, "mover_id"):
                mover_shape = shape
        if ball_shape is None:
            return
        entity_id = ball_shape.entity_id
        entity = self.entities.get(entity_id)
        if entity is None or entity.pending_split:
            return
        t = self._event_time
        step = self._event_step_index
        count = self.entity_count
        fill = self.fill_ratio
        pos = (float(entity.body.position.x), float(entity.body.position.y))
        vel = (float(entity.body.velocity.x), float(entity.body.velocity.y))
        eligible = t + 1e-12 >= entity.next_eligible_time
        cooldown_result = "eligible" if eligible else "cooldown"
        self.event_log.add(
            "collision",
            step_index=step,
            time_s=t,
            rule_id="split_rule",
            entity_id=entity_id,
            generation=entity.generation,
            position_before=pos,
            velocity_before=vel,
            contacting_object_id=(mover_shape.mover_id if mover_shape else "blade"),
            cooldown_result=cooldown_result,
            accepted=eligible,
            entity_count_before=count,
            entity_count_after=count,
            fill_ratio_before=fill,
            fill_ratio_after=fill,
        )
        if not eligible:
            self.event_log.add(
                "rejected_event",
                step_index=step,
                time_s=t,
                rule_id="split_rule",
                entity_id=entity_id,
                generation=entity.generation,
                position_before=pos,
                velocity_before=vel,
                contacting_object_id=(mover_shape.mover_id if mover_shape else "blade"),
                cooldown_result="cooldown",
                accepted=False,
                entity_count_before=count,
                entity_count_after=count,
                fill_ratio_before=fill,
                fill_ratio_after=fill,
            )
            return
        entity.next_eligible_time = self._quantise_eligible(t + self.split_cooldown)
        entity.pending_split = True
        contact_normal = None
        surface_velocity = (0.0, 0.0)
        contact_point = pos
        if self.solid_splitter and mover_shape is not None:
            try:
                cps = arbiter.contact_point_set
                nx, ny = float(cps.normal.x), float(cps.normal.y)
                if cps.points:
                    cp = cps.points[0].point_a
                    contact_point = (float(cp.x), float(cp.y))
                # Orient normal into the ball side.
                if (pos[0] - contact_point[0]) * nx + \
                        (pos[1] - contact_point[1]) * ny < 0:
                    nx, ny = -nx, -ny
                mag = math.hypot(nx, ny) or 1.0
                contact_normal = (nx / mag, ny / mag)
                mb = mover_shape.body
                rx = contact_point[0] - float(mb.position.x)
                ry = contact_point[1] - float(mb.position.y)
                omega = float(mb.angular_velocity)
                surface_velocity = (
                    float(mb.velocity.x) - omega * ry,
                    float(mb.velocity.y) + omega * rx)
            except Exception:
                contact_normal = None
        self._pending_splits.append({
            "entity_id": entity_id,
            "contact_step": step,
            "contact_time": t,
            "blade_angle": float(
                self._gear_orbit_angle if self.gear is not None else
                mover_shape.body.angle + getattr(mover_shape, "split_axis_offset", 0.0)
                if mover_shape else self.blade_body.angle),
            "mover_id": mover_shape.mover_id if mover_shape else "blade",
            "contact_normal": contact_normal,
            "incident_velocity": vel,
            "surface_velocity": surface_velocity,
            "contact_point": contact_point,
        })

    # ------------------------------------------------------------------
    # Fixed-step stepping and queued rule application
    # ------------------------------------------------------------------
    def step_substep(self) -> bool:
        """Advance exactly one fixed physics substep; return False if stopped."""
        if self.state == "invalid":
            return False
        if self.state == "post_burst" and self.burst_time is not None:
            if self.time_s >= self.burst_time + self.hold_seconds - 1e-9:
                self.hold_complete = True
                return False
        if self.state == "running" and self.time_s >= self.duration_seconds - 1e-9:
            return False

        if self.formation:
            self._formation_forces()
        self._in_step = True
        self._event_step_index = self.step_index + 1
        self._event_time = self._event_step_index * self.dt
        try:
            if (self.formation
                    and self.formation.get("shape") in ("disc", "image")):
                # Analytic column motion on float arrays (1600 balls):
                # gravity, vertical integration, flat-top floor bounce
                # with radial launch profile.  Bodies sync at snapshot.
                if self.formation_phase == "dropped":
                    g = float(self.formation.get("drop_gravity_y", 1200.0))
                    logged = 0
                    for idx, slot in enumerate(self.formation_slots):
                        vy = self._disc_vy[idx] + g * self.dt
                        y = self._disc_y[idx] + vy * self.dt
                        if y < self._disc_apex_y[idx]:
                            self._disc_apex_y[idx] = y
                        floor_y = float(slot["floor_y"])
                        if y >= floor_y and vy > 0:
                            height = floor_y - self._disc_apex_y[idx]
                            if height > 20:
                                self._disc_bounce_heights.append(
                                    (float(slot["radial_fraction"]), height))
                            self._disc_apex_y[idx] = floor_y
                            self._disc_landings += 1
                            y = floor_y
                            vy = -float(slot["launch_speed_px_per_s"])
                            if logged < 8:
                                logged += 1
                                e = self._formation_entities[idx]
                                self.event_log.add(
                                    "collision", step_index=self.step_index,
                                    time_s=self.time_s,
                                    rule_id="formation_landing",
                                    entity_id=e.entity_id,
                                    generation=e.generation,
                                    position_before=(float(slot["x"]), floor_y),
                                    velocity_before=(0.0, -vy),
                                    position_after=(float(slot["x"]), floor_y),
                                    velocity_after=(0.0, vy), accepted=True,
                                    entity_count_before=self.entity_count,
                                    entity_count_after=self.entity_count,
                                    fill_ratio_before=self.fill_ratio,
                                    fill_ratio_after=self.fill_ratio)
                        self._disc_y[idx] = y
                        self._disc_vy[idx] = vy
                elif self.formation_phase == "reforming":
                    for idx, slot in enumerate(self.formation_slots):
                        self._disc_y[idx] += self._disc_vy[idx] * self.dt
                micro = 0
            else:
                micro = self._microstep_count(self.time_s)
            micro_dt = self.dt / micro if micro else self.dt
            for i in range(micro):
                # (step + fraction) * dt keeps micro=1 bit-identical
                # to the pre-microstep midpoint time.
                self._advance_mover(
                    micro_dt,
                    (self.step_index + (i + 0.5) / micro) * self.dt)
                self.space.step(micro_dt)
        finally:
            self._in_step = False
        self.step_index += 1
        self.time_s = self.step_index * self.dt

        self._apply_pending_splits()
        if self.formation and getattr(self, "_formation_relaunch", None):
            base = float(self.formation.get("landing_bounce_speed_px_per_s", 620.0))
            for eid in self._formation_relaunch:
                e = self.entities.get(eid)
                if e is None or self.time_s < e.next_eligible_time:
                    continue
                e.next_eligible_time = self.time_s + 0.9
                speed = base * (0.72 + 0.09 * (e.generation % 7))
                vx = float(e.body.velocity.x)
                e.body.velocity = (vx * 0.55, -speed)
                self.event_log.add(
                    "collision", step_index=self.step_index,
                    time_s=self.time_s, rule_id="formation_landing",
                    entity_id=eid, generation=e.generation,
                    position_before=(float(e.body.position.x), float(e.body.position.y)),
                    velocity_before=(vx, 0.0),
                    position_after=(float(e.body.position.x), float(e.body.position.y)),
                    velocity_after=(vx * 0.55, -speed), accepted=True,
                    entity_count_before=self.entity_count,
                    entity_count_after=self.entity_count,
                    fill_ratio_before=self.fill_ratio,
                    fill_ratio_after=self.fill_ratio)
            self._formation_relaunch = []
        self._apply_ball_speed_escalation()
        self._check_safety_and_speed()
        if self.state == "running":
            self._check_burst_trigger()
        if self.state == "post_burst" and self.burst_time is not None:
            if self.time_s >= self.burst_time + self.hold_seconds - 1e-9:
                self.hold_complete = True
        return True

    def _disc_bounce_step(self) -> None:
        """Flat cylinder top: solid floor bounce per column.

        Landing surface is the flat top face (floor_y per slot in
        perspective).  Rebound launch speed follows the radial
        profile baked into slots: centre higher, edge lower, smooth
        falloff, periods quantised so the sheet realigns.
        """
        logged = 0
        for idx, (e, slot) in enumerate(
                zip(self.entities.values(), self.formation_slots)):
            x = float(slot["x"])
            y = float(e.body.position.y)
            vy = float(e.body.velocity.y)
            if y < self._disc_apex_y[idx]:
                self._disc_apex_y[idx] = y
            floor_y = float(slot["floor_y"])
            if y >= floor_y and vy > 0:
                height = floor_y - self._disc_apex_y[idx]
                if height > 20:
                    self._disc_bounce_heights.append(
                        (float(slot["radial_fraction"]), height))
                self._disc_apex_y[idx] = floor_y
                self._disc_landings += 1
                launch = float(slot["launch_speed_px_per_s"])
                e.body.position = (x, floor_y)
                e.body.velocity = (0.0, -launch)
                if logged < 16:  # sampled landing notes, not 1600/step
                    logged += 1
                    self.event_log.add(
                        "collision", step_index=self.step_index,
                        time_s=self.time_s, rule_id="formation_landing",
                        entity_id=e.entity_id, generation=e.generation,
                        position_before=(x, floor_y),
                        velocity_before=(0.0, vy),
                        position_after=(x, floor_y),
                        velocity_after=(0.0, -launch), accepted=True,
                        entity_count_before=self.entity_count,
                        entity_count_after=self.entity_count,
                        fill_ratio_before=self.fill_ratio,
                        fill_ratio_after=self.fill_ratio)
            else:
                e.body.position = (x, y)
                e.body.velocity = (0.0, vy)

    def disc_bounce_metrics(self) -> dict:
        def mean_band(lo, hi):
            vals = [h for r, h in self._disc_bounce_heights
                    if lo <= r < hi]
            return round(sum(vals) / len(vals), 1) if vals else None
        return {
            "landings": getattr(self, "_disc_landings", 0),
            "centre_bounce_height_px": mean_band(0.0, 0.2),
            "mid_bounce_height_px": mean_band(0.45, 0.55),
            "edge_bounce_height_px": mean_band(0.85, 1.01),
        }


    def _dramatic_intensity(self) -> float:
        """0.3 before drop -> 1.0 as ball escalation grows.

        Slow start stays calm; split reaction gets more
        dramatic with time/chaos instead of maxing instantly.
        """
        if not self.dramatic_bounce:
            return 0.0
        return 0.3 + 0.7 * min(
            1.0, max(0.0, self.ball_speed_factor - 1.0))

    def _apply_ball_speed_escalation(self) -> None:
        """Scale all ball velocities by per-beat factor (v9).

        Applied once per rendered frame (not every physics
        substep) as the ratio target/applied, so cumulative
        scaling is exactly ball_speed_escalation_factor(t):
        1.0 before the drop, x1.02 per beat after it, capped.
        Individual speeds stay under max_speed (anti-tunnel).
        """
        if self.state != "running":
            return
        if self.formation and self.formation.get("shape") in ("disc", "image"):
            return  # bounce periods must stay quantised to realign
        if self.step_index % self.substeps_per_frame != 0:
            return
        target = ball_speed_escalation_factor(self.music, self.time_s)
        self.ball_speed_factor = target
        applied = self._ball_speed_factor_applied
        if target <= applied + 1e-12:
            return
        ratio = target / applied
        self._ball_speed_factor_applied = target
        # Packed collisions dissipate speed; a modest late
        # minimum-speed floor keeps the chamber visibly chaotic
        # instead of jamming still before the packed burst.
        min_speed = 260.0 * target
        for entity in self.entities.values():
            vx = float(entity.body.velocity.x) * ratio
            vy = float(entity.body.velocity.y) * ratio
            mag = math.hypot(vx, vy)
            if 0 < mag < min_speed:
                vx *= min_speed / mag
                vy *= min_speed / mag
                mag = min_speed
            if mag > self.max_speed and mag > 0:
                vx *= self.max_speed / mag
                vy *= self.max_speed / mag
            entity.body.velocity = (vx, vy)
        if self.dramatic_bounce:
            intensity = self._dramatic_intensity()
            for shape in getattr(self, "mover_shapes", []):
                shape.elasticity = max(
                    self.ball_restitution,
                    1.0 + (self.bounce_restitution - 1.0) * intensity)


    def _apply_pending_splits(self) -> None:
        if not self._pending_splits:
            return
        pending = self._pending_splits
        self._pending_splits = []
        for item in pending:
            entity = self.entities.get(item["entity_id"])
            if entity is None:
                continue
            entity.pending_split = False
            projected_count = self.entity_count + 1  # one removed, two added
            spawn_cap_hit = self.total_spawned + 2 > self.max_total_spawned
            pop_cap_hit = projected_count > self.population_cap
            recent = [t for t in self._spawn_times if self.time_s - t < 1.0]
            rate_cap_hit = len(recent) + 2 > self.spawn_rate_cap
            if spawn_cap_hit or pop_cap_hit or rate_cap_hit:
                rule = "population_cap" if pop_cap_hit else ("max_total_spawned" if spawn_cap_hit else "spawn_rate_cap")
                # Cap reached: skip this split and keep simulating.
                # Not a violation and never a rejection reason.
                self.event_log.add(
                    "safety_limit",
                    step_index=self.step_index,
                    time_s=self.time_s,
                    rule_id=rule,
                    entity_id=entity.entity_id,
                    generation=entity.generation,
                    position_before=(entity.body.position.x, entity.body.position.y),
                    velocity_before=(entity.body.velocity.x, entity.body.velocity.y),
                    accepted=False,
                    entity_count_before=self.entity_count,
                    entity_count_after=self.entity_count,
                    fill_ratio_before=self.fill_ratio,
                    fill_ratio_after=self.fill_ratio,
                )
                continue
            self._split_entity(entity, item)

    def _clamp_inside(self, x: float, y: float) -> tuple[float, float]:
        cx, cy = self.center
        max_dist = self.inner_radius - self.ball_radius - 0.5
        dx, dy = x - cx, y - cy
        dist = math.hypot(dx, dy)
        if dist <= max_dist or dist == 0.0:
            return x, y
        scale = max_dist / dist
        return cx + dx * scale, cy + dy * scale

    def _split_entity(self, entity: Entity, item: dict[str, Any]) -> None:
        source_pos = (float(entity.body.position.x), float(entity.body.position.y))
        source_vel = (float(entity.body.velocity.x), float(entity.body.velocity.y))
        source_gen = entity.generation
        count_before = self.entity_count
        fill_before = self.fill_ratio
        source_id = entity.entity_id

        self.space.remove(entity.shape, entity.body)
        del self.entities[source_id]

        blade_angle = item["blade_angle"]
        perp = (-math.sin(blade_angle), math.cos(blade_angle))
        solid_normal = item.get("contact_normal") if self.solid_splitter else None
        if solid_normal:
            # Separate children along the surface tangent, lifted
            # off the surface along the normal: no overlap with
            # the splitter, no tunnelling through it.
            nx, ny = solid_normal
            tx, ty = -ny, nx
            base_x = source_pos[0] + nx * 2.0
            base_y = source_pos[1] + ny * 2.0
            p1 = self._clamp_inside(
                base_x + tx * (self.ball_radius + 1.0),
                base_y + ty * (self.ball_radius + 1.0))
            p2 = self._clamp_inside(
                base_x - tx * (self.ball_radius + 1.0),
                base_y - ty * (self.ball_radius + 1.0))
            perp = (tx, ty)
        else:
            p1 = self._clamp_inside(source_pos[0] + perp[0] * self.split_offset, source_pos[1] + perp[1] * self.split_offset)
            p2 = self._clamp_inside(source_pos[0] - perp[0] * self.split_offset, source_pos[1] - perp[1] * self.split_offset)
        if math.hypot(p1[0] - p2[0], p1[1] - p2[1]) < 2 * self.ball_radius + 1.5:
            # Extremely defensive fallback for an unusual corner clamp.
            p2 = self._clamp_inside(p1[0] + perp[0] * 2 * (self.ball_radius + 1), p1[1] + perp[1] * 2 * (self.ball_radius + 1))

        if self.split_impulse_mode == "reflect_bounce" and solid_normal:
            nx, ny = solid_normal
            inc = item.get("incident_velocity") or source_vel
            surf = item.get("surface_velocity") or (0.0, 0.0)
            rvx, rvy = inc[0] - surf[0], inc[1] - surf[1]
            vn = rvx * nx + rvy * ny
            # Reflect relative velocity about the contact normal
            # with restitution; guarantee a clear bounce away from
            # the surface (>=180 px/s normal component relative to
            # the moving surface) even for grazing contacts.
            intensity = self._dramatic_intensity()
            e = 1.0 + (self.bounce_restitution - 1.0) * intensity \
                if self.dramatic_bounce else self.bounce_restitution
            fx = rvx - (1.0 + e) * vn * nx
            fy = rvy - (1.0 + e) * vn * ny
            # Dramatic boost: children leave faster than the
            # incident ball (energy from the moving splitter),
            # not merely reflected at the same speed.
            boost = 1.0 + (self.bounce_boost_multiplier - 1.0) \
                * intensity if self.dramatic_bounce else 1.0
            fx *= boost
            fy *= boost
            fn = fx * nx + fy * ny
            min_normal = 220.0 + (self.min_normal_speed - 220.0) \
                * intensity if self.dramatic_bounce else 180.0
            if fn < min_normal:
                fx += (min_normal - fn) * nx
                fy += (min_normal - fn) * ny
            # Spread widens as ball-speed escalation grows:
            # later splits are visibly more chaotic.
            chaos = min(1.8, max(1.0, self.ball_speed_factor)) \
                if self.dramatic_bounce else 1.0
            spread_deg = (18.0 + (self.bounce_spread_deg - 18.0)
                          * intensity) * chaos \
                if self.dramatic_bounce else self.bounce_spread_deg
            transfer = 1.0 + (self.surface_velocity_transfer - 1.0) \
                * intensity if self.dramatic_bounce else 1.0
            surf_x = surf[0] * transfer
            surf_y = surf[1] * transfer
            tx, ty = -ny, nx
            incident_speed = math.hypot(inc[0], inc[1])
            velocities = []
            for sign in (1.0, -1.0):
                spread = math.radians(
                    sign * self.rng.uniform(
                        0.4 * spread_deg, spread_deg))
                jitter = self.rng.uniform(0.95, 1.10) \
                    if self.dramatic_bounce else \
                    self.rng.uniform(0.95, 1.05)
                cos_s, sin_s = math.cos(spread), math.sin(spread)
                vx = surf_x + jitter * (fx * cos_s - fy * sin_s)
                vy = surf_y + jitter * (fx * sin_s + fy * cos_s)
                # Opposite tangential separation pop: the two
                # children visibly blast apart along the surface.
                pop = self.separation_pop_px_per_s * intensity \
                    * chaos if self.dramatic_bounce else 0.0
                vx += sign * pop * tx
                vy += sign * pop * ty
                # Re-check normal reversal after spread/pop.
                rel_n = (vx - surf[0]) * nx + (vy - surf[1]) * ny
                min_child_normal = 180.0 + 160.0 * intensity \
                    if self.dramatic_bounce else 120.0
                if rel_n < min_child_normal:
                    vx += (min_child_normal - rel_n) * nx
                    vy += (min_child_normal - rel_n) * ny
                    rel_n = min_child_normal
                mag = math.hypot(vx, vy)
                if mag > self.max_speed and mag > 0:
                    vx *= self.max_speed / mag
                    vy *= self.max_speed / mag
                    mag = self.max_speed
                velocities.append((vx, vy))
                self.bounce_metrics.append({
                    "time_s": self.time_s,
                    "incident_normal_rel": vn,
                    "child_normal_rel": rel_n,
                    "incident_speed": incident_speed,
                    "child_speed": mag,
                    "child_speed_ratio": (
                        mag / incident_speed if incident_speed else None),
                    "ball_speed_factor": self.ball_speed_factor,
                    "normal": solid_normal,
                })
            v1, v2 = velocities
        elif self.split_impulse_mode == "random_direction":
            # Fresh random direction + speed per child (seeded).
            velocities = []
            for _ in range(2):
                angle = self.rng.uniform(-math.pi, math.pi)
                speed = min(self.rng.uniform(*self.random_speed_range), self.max_speed)
                velocities.append((speed * math.cos(angle), speed * math.sin(angle)))
            v1, v2 = velocities
        elif self.split_impulse_mode == "inherit_tangential":
            # Inherit source velocity; opposite small nudges only.
            # Draw order: tangential1, tangential2, perpendicular1,
            # perpendicular2. No upward fountain: a ball split in the
            # pile stays in the pile, a falling ball keeps falling.
            blade_dir = (math.cos(blade_angle), math.sin(blade_angle))
            tan1 = self.rng.uniform(*self.tangential_range)
            tan2 = self.rng.uniform(*self.tangential_range)
            per1 = self.rng.uniform(*self.perpendicular_range)
            per2 = self.rng.uniform(*self.perpendicular_range)
            v1 = (
                source_vel[0] + perp[0] * tan1 + blade_dir[0] * per1,
                source_vel[1] + perp[1] * tan1 + blade_dir[1] * per1,
            )
            v2 = (
                source_vel[0] - perp[0] * tan2 - blade_dir[0] * per2,
                source_vel[1] - perp[1] * tan2 - blade_dir[1] * per2,
            )
            # Inherited speed + nudge must not exceed the speed cap.
            clamped = []
            for vx, vy in (v1, v2):
                mag = math.hypot(vx, vy)
                if mag > self.max_speed and mag > 0:
                    vx, vy = vx * self.max_speed / mag, vy * self.max_speed / mag
                clamped.append((vx, vy))
            v1, v2 = clamped
        else:
            up1 = self.rng.uniform(*self.up_range)
            up2 = self.rng.uniform(*self.up_range)
            side1 = self.rng.uniform(*self.side_range)
            side2 = self.rng.uniform(*self.side_range)
            sign = -1.0 if self.rng.random() < 0.5 else 1.0
            v1 = (sign * side1, -up1)
            v2 = (-sign * side2, -up2)

        child_gen = source_gen + 1
        eligible = self._quantise_eligible(self.time_s + self.split_cooldown)
        child1 = self._new_ball(p1, v1, child_gen, eligible)
        child2 = self._new_ball(p2, v2, child_gen, eligible)
        self._spawn_times.extend([self.time_s, self.time_s])

        result_ids = [child1.entity_id, child2.entity_id]
        if self.first_split_time is None:
            self.first_split_time = item["contact_time"]
        count_after = self.entity_count
        fill_after = self.fill_ratio

        self.event_log.add(
            "split",
            step_index=self.step_index,
            time_s=self.time_s,
            rule_id="split_rule",
            entity_id=source_id,
            generation=source_gen,
            position_before=source_pos,
            velocity_before=source_vel,
            contacting_object_id="blade",
            cooldown_result="eligible",
            accepted=True,
            entity_count_before=count_before,
            entity_count_after=count_after,
            fill_ratio_before=fill_before,
            fill_ratio_after=fill_after,
            result_entity_ids=result_ids,
        )
        for child, pos, vel in ((child1, p1, v1), (child2, p2, v2)):
            self.event_log.add(
                "spawn",
                step_index=self.step_index,
                time_s=self.time_s,
                rule_id="split_rule",
                entity_id=child.entity_id,
                generation=child.generation,
                position_before=pos,
                velocity_before=vel,
                position_after=pos,
                velocity_after=vel,
                accepted=True,
                entity_count_before=count_before,
                entity_count_after=count_after,
                fill_ratio_before=fill_before,
                fill_ratio_after=fill_after,
            )

    def _check_safety_and_speed(self) -> None:
        if self.state == "invalid":
            return
        if self.formation and self.formation.get("shape") in ("disc", "image"):
            return  # analytic columns: finite, contained by construction
        cx, cy = self.center
        for entity in list(self.entities.values()):
            body = entity.body
            x, y = float(body.position.x), float(body.position.y)
            vx, vy = float(body.velocity.x), float(body.velocity.y)
            if not all(math.isfinite(v) for v in (x, y, vx, vy, float(body.angle))):
                self._mark_safety(
                    "invalid_coordinates",
                    entity,
                    position=(x, y),
                    velocity=(vx, vy),
                    accepted=False,
                )
                return
            if self.state == "running" and self.solid_splitter:
                # Containment: a solid gear nip (gear tip 5 px from
                # ring root) can squeeze a ball through the wall
                # segments. Project back inside and reflect the
                # outward radial velocity -- real wall bounce,
                # never an escape.
                dist0 = math.hypot(x - cx, y - cy)
                max_dist = self.inner_radius - self.ball_radius - 0.5
                if dist0 > max_dist and dist0 > 0:
                    ux, uy = (x - cx) / dist0, (y - cy) / dist0
                    body.position = (cx + ux * max_dist,
                                     cy + uy * max_dist)
                    vr = vx * ux + vy * uy
                    if vr > 0:
                        e = self.wall_restitution
                        body.velocity = (
                            vx - (1.0 + e) * vr * ux,
                            vy - (1.0 + e) * vr * uy)
                    x, y = float(body.position.x), float(body.position.y)
                    vx, vy = float(body.velocity.x), float(body.velocity.y)
            if self.state == "running":
                dist = math.hypot(x - cx, y - cy)
                # Contact solver penetration stays well inside the wall band;
                # a center beyond the inner radius is a real chamber leak.
                if dist > self.inner_radius + 2.0:
                    self._mark_safety(
                        "chamber_escape",
                        entity,
                        position=(x, y),
                        velocity=(vx, vy),
                        accepted=False,
                    )
                    return
                # Speed clamp (the burst impulse is bounded separately).
                speed = math.hypot(vx, vy)
                if speed > self.max_speed + 1e-9:
                    scale = self.max_speed / speed
                    new_v = (vx * scale, vy * scale)
                    body.velocity = new_v
                    self.event_log.add(
                        "safety_limit",
                        step_index=self.step_index,
                        time_s=self.time_s,
                        rule_id="speed_cap",
                        entity_id=entity.entity_id,
                        generation=entity.generation,
                        position_before=(x, y),
                        velocity_before=(vx, vy),
                        position_after=(x, y),
                        velocity_after=new_v,
                        accepted=True,
                        entity_count_before=self.entity_count,
                        entity_count_after=self.entity_count,
                        fill_ratio_before=self.fill_ratio,
                        fill_ratio_after=self.fill_ratio,
                    )

    def _mark_safety(
        self,
        rule: str,
        entity: Entity,
        *,
        position: tuple[float, float],
        velocity: tuple[float, float],
        accepted: bool,
    ) -> None:
        self.state = "invalid"
        self.invalid_reason = rule
        record = {
            "kind": "state",
            "rule": rule,
            "step": self.step_index,
            "time_s": self.time_s,
            "entity_id": entity.entity_id,
        }
        self.safety_violations.append(record)
        self.event_log.add(
            "safety_limit",
            step_index=self.step_index,
            time_s=self.time_s,
            rule_id=rule,
            entity_id=entity.entity_id,
            generation=entity.generation,
            position_before=position,
            velocity_before=velocity,
            accepted=accepted,
            entity_count_before=self.entity_count,
            entity_count_after=self.entity_count,
            fill_ratio_before=self.fill_ratio,
            fill_ratio_after=self.fill_ratio,
        )

    # ------------------------------------------------------------------
    # Burst: measured fill threshold + queued transition, whenever reached
    # ------------------------------------------------------------------
    def _formation_forces(self) -> None:
        cfg = self.formation
        hold = float(cfg.get("hold_seconds", 1.2))
        reform_at = float(cfg.get("reform_at_seconds", 24.0))
        if self.formation_phase == "held" and self.time_s >= hold:
            self.formation_phase = "dropped"
            self.formation_drop_time = self.time_s
            self.space.gravity = (0.0, float(cfg.get("drop_gravity_y", 1500.0)))
            # Seeded tiny jitter so the shape breaks organically
            # (disc columns stay exact: vertical bounce only).
            for e in ([] if cfg.get("shape") in ("disc", "image")
                      else self.entities.values()):
                e.body.velocity = (self.rng.uniform(-18, 18),
                                   self.rng.uniform(-6, 6))
        if self.formation_phase == "dropped" and self.time_s >= reform_at:
            self.formation_phase = "reforming"
            self.formation_reform_time = self.time_s
            self.space.gravity = (0.0, 0.0)
        if self.formation_phase == "reforming" and cfg.get("shape") in ("disc", "image"):
            k = float(cfg.get("reform_stiffness", 14.0))
            damp = float(cfg.get("reform_damping", 3.2))
            cap = float(cfg.get("reform_max_speed_px_per_s", 900.0))
            total = 0.0
            for idx, slot in enumerate(self.formation_slots):
                dy = float(slot["y"]) - self._disc_y[idx]
                total += abs(dy)
                vy = self._disc_vy[idx] + (
                    k * dy - damp * self._disc_vy[idx]) * self.dt
                self._disc_vy[idx] = max(-cap, min(cap, vy))
            self.formation_mean_error = total / max(1, len(self.entities))
            return
        if self.formation_phase == "reforming":
            k = float(cfg.get("reform_stiffness", 14.0))
            damp = float(cfg.get("reform_damping", 3.2))
            total = 0.0
            for e, slot in zip(self.entities.values(), self.formation_slots):
                x, y = float(e.body.position.x), float(e.body.position.y)
                vx, vy = float(e.body.velocity.x), float(e.body.velocity.y)
                dx, dy = slot["x"] - x, slot["y"] - y
                total += math.hypot(dx, dy)
                # Critically-damped-ish spring accel, capped speed.
                ax = k * dx - damp * vx
                ay = k * dy - damp * vy
                nvx, nvy = vx + ax * self.dt, vy + ay * self.dt
                mag = math.hypot(nvx, nvy)
                cap = float(cfg.get("reform_max_speed_px_per_s", 900.0))
                if mag > cap:
                    nvx, nvy = nvx * cap / mag, nvy * cap / mag
                e.body.velocity = (nvx, nvy)
            self.formation_mean_error = total / max(1, len(self.entities))

    def _check_burst_trigger(self) -> None:
        if self.burst_reached or self.state != "running":
            return
        if self.formation:
            if (self.formation_phase == "reforming"
                    and self.formation_mean_error is not None
                    and self.formation_mean_error <= float(
                        self.formation.get("reform_error_threshold_px", 14.0))
                    and self.time_s > float(
                        self.formation.get("reform_at_seconds", 24.0)) + 1.0):
                # Payoff: shape re-formed. Hold it, no explosion.
                self.burst_reached = True
                self.state = "post_burst"
                self.burst_time = self.time_s
                self.formation_phase = "reformed"
                for idx, (e, slot) in enumerate(zip(
                        self.entities.values(), self.formation_slots)):
                    e.body.position = (slot["x"], slot["y"])
                    e.body.velocity = (0.0, 0.0)
                    if hasattr(self, "_disc_y"):
                        self._disc_y[idx] = float(slot["y"])
                        self._disc_vy[idx] = 0.0
                self.event_log.add(
                    "burst_trigger", step_index=self.step_index,
                    time_s=self.time_s, rule_id="formation_reformed",
                    accepted=True,
                    entity_count_before=self.entity_count,
                    entity_count_after=self.entity_count,
                    fill_ratio_before=self.fill_ratio,
                    fill_ratio_after=self.fill_ratio)
            return
        if self.packed_percent_threshold is not None:
            # Burst only at 100% packed, never earlier.
            if self.packed_percent < float(
                    self.packed_percent_threshold) - 1e-9:
                return
        elif self.fill_ratio < self.fill_threshold - 1e-12:
            return
        self._perform_burst()

    def _perform_burst(self) -> None:
        self.burst_reached = True
        self.state = "post_burst"
        self.burst_time = self.time_s
        self.burst_packed_percent = self.packed_percent
        count = self.entity_count
        fill = self.fill_ratio
        self.event_log.add(
            "burst_trigger",
            step_index=self.step_index,
            time_s=self.time_s,
            rule_id="burst_rule",
            accepted=True,
            entity_count_before=count,
            entity_count_after=count,
            fill_ratio_before=fill,
            fill_ratio_after=fill,
        )

        # Queued state transition: remove walls and blade outside Space.step.
        for shape in self.wall_shapes:
            if shape in self.space.shapes:
                self.space.remove(shape)
        self.wall_shapes = []
        for shape in getattr(self, "spike_shapes", []):
            if shape in self.space.shapes:
                self.space.remove(shape)
        self.spike_shapes = []
        for shape in getattr(self, "mover_shapes", []):
            if shape in self.space.shapes:
                self.space.remove(shape)
            shape.role = "removed"
        for body in getattr(self, "mover_bodies", []):
            if body in self.space.bodies:
                self.space.remove(body)
        self.event_log.add(
            "state_transition",
            step_index=self.step_index,
            time_s=self.time_s,
            rule_id="burst_rule",
            accepted=True,
            entity_count_before=count,
            entity_count_after=count,
            fill_ratio_before=fill,
            fill_ratio_after=fill,
        )

        # Seeded outward burst impulse from a point below the chamber centre.
        sx = self.center[0] + self.burst_source_offset[0]
        sy = self.center[1] + self.burst_source_offset[1]
        up_lo, up_hi = self.burst_up_range
        for entity in self.entities.values():
            body = entity.body
            x, y = float(body.position.x), float(body.position.y)
            dx, dy = x - sx, y - sy
            dist = math.hypot(dx, dy)
            if dist > 1e-6:
                ux, uy = dx / dist, dy / dist
            else:
                ux, uy = 0.0, -1.0
            speed = self.rng.uniform(*self.burst_speed_range)
            sideways = self.rng.uniform(*self.burst_side_range)
            upward = self.rng.uniform(up_lo, up_hi)
            vx = ux * speed + (-uy) * sideways
            vy = uy * speed + (ux) * sideways - upward
            mag = math.hypot(vx, vy)
            if mag > self.max_speed and mag > 0:
                scale = self.max_speed / mag
                vx *= scale
                vy *= scale
            body.velocity = (vx, vy)
        self.event_log.add(
            "burst",
            step_index=self.step_index,
            time_s=self.time_s,
            rule_id="burst_rule",
            accepted=True,
            entity_count_before=count,
            entity_count_after=count,
            fill_ratio_before=fill,
            fill_ratio_after=fill,
        )

    # ------------------------------------------------------------------
    # Running helpers
    # ------------------------------------------------------------------
    def advance_to_time(self, target_time: float) -> None:
        while not self.finished and self.time_s < target_time - 1e-9:
            if not self.step_substep():
                break

    def advance_frame(self, frame_index: int) -> None:
        self.advance_to_time(frame_index / float(self.fps))

    def run(self, max_seconds: float | None = None) -> bool:
        """Run until terminal/post-burst hold, duration cap, or invalid state."""
        limit = self.duration_seconds if max_seconds is None else min(float(max_seconds), self.duration_seconds)
        while not self.finished and self.time_s < limit - 1e-9:
            if not self.step_substep():
                break
        return self.finished and self.state != "invalid"
