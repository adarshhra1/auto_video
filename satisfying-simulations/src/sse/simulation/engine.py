"""Pymunk 7 sword-splitter simulation (default format A).

Implements the Section 2/3 physics contract:

* fixed timestep (<= 1/240 s), logical 1080x1920 px coordinates (y down),
* one ball under gravity, zero initial velocity,
* 160 static wall segments with capsule radius giving 20-40 px walls,
* kinematic rotating blade as sensor-only shape (no physical response),
* ``Space.on_collision(..., begin=...)`` contact-begin callbacks with
  per-ball cooldown and queued splits applied after ``Space.step``,
* measured fill-ratio payoff and queued wall-removal burst transition,
* seed-only randomness, safety limits and full structured event logging.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass
from typing import Any

import pymunk

from sse.events.event_log import EventLog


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
    """Deterministic Pymunk 7 simulation for sub-format A (sword splitter)."""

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
        self.payoff_reached = False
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

        blade = next(s for s in sim["sensors"] if s.get("id") == "blade")
        self.blade_center = (float(blade["center"]["x"]), float(blade["center"]["y"]))
        self.blade_inner = float(blade["inner_radius_px"])
        self.blade_outer = float(blade["outer_radius_px"])
        self.blade_initial_angle = math.radians(float(blade["initial_angle_deg"]))
        self.blade_angular_speed = float(blade["angular_speed_rad_per_s"])
        self.blade_profile = self._parse_blade_speed_profile(blade, sim)
        self.blade_omega_state = self.blade_angular_speed
        self.gravity_magnitude = math.hypot(
            float(sim["gravity"]["x"]), float(sim["gravity"]["y"])
        )

        rules = {r["id"]: r for r in sim["rules"]}
        split = rules["split_rule"]
        burst = rules["burst_rule"]
        self.split_rule = split
        self.burst_rule = burst
        self.split_cooldown = float(split.get("cooldown_seconds", split["conditions"]["cooldown_seconds"]))
        self.split_offset = max(float(split.get("offset_px_min", 2 * self.ball_radius + 4)), 2 * self.ball_radius + 2)
        impulse = split["impulse"]
        self.up_range = (float(impulse["up_px_per_s"][0]), float(impulse["up_px_per_s"][1]))
        self.side_range = (float(impulse["side_px_per_s"][0]), float(impulse["side_px_per_s"][1]))

        self.fill_threshold = float(burst["conditions"]["fill_threshold"])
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

    def _advance_blade(self) -> None:
        """Set kinematic blade angular velocity for the upcoming fixed step."""
        if self.blade_profile["type"] == "gravity_rotor":
            profile = self.blade_profile
            angle = float(self.blade_body.angle)
            omega = self.blade_omega_state
            gravity_scale = self.gravity_magnitude / 1750.0
            alpha = (
                profile["gravity_gain_rad_per_s2"] * gravity_scale * math.cos(angle)
                - profile["damping_per_s"] * (omega - self.blade_angular_speed)
            )
            omega_new = omega + alpha * self.dt
            self.blade_omega_state = omega_new
            self.blade_body.angular_velocity = omega_new
            return
        t_mid = (self.step_index + 0.5) * self.dt
        self.blade_body.angular_velocity = self._profile_omega(t_mid)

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

    def _create_blade(self) -> None:
        self.blade_body = pymunk.Body(body_type=pymunk.Body.KINEMATIC)
        self.blade_body.position = self.blade_center
        self.blade_body.angle = self.blade_initial_angle
        self.blade_body.velocity = (0.0, 0.0)
        self.blade_body.angular_velocity = self.blade_angular_speed
        self.blade_shape = pymunk.Segment(
            self.blade_body,
            (self.blade_inner, 0.0),
            (self.blade_outer, 0.0),
            2.0,
        )
        self.blade_shape.sensor = True
        self.blade_shape.elasticity = 0.0
        self.blade_shape.friction = 0.0
        self.blade_shape.collision_type = self.categories["blade_sensor"]
        self.blade_shape.filter = self._filter("blade_sensor")
        self.blade_shape.role = "blade"
        self.space.add(self.blade_body, self.blade_shape)
        self.space.on_collision(
            self.categories["blade_sensor"],
            self.categories["ball"],
            begin=self._on_blade_begin,
        )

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
            self.initial_velocity,
            generation=0,
            next_eligible_time=0.0,
        )

    def _log_initial_spawn(self) -> None:
        entity = self.entities["e0"]
        self.event_log.add(
            "spawn",
            step_index=0,
            time_s=0.0,
            rule_id="initial_spawn",
            entity_id=entity.entity_id,
            generation=entity.generation,
            position_before=self.initial_position,
            velocity_before=self.initial_velocity,
            position_after=self.initial_position,
            velocity_after=self.initial_velocity,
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
    def terminal_time(self) -> float | None:
        if self.burst_time is not None:
            return self.burst_time + self.hold_seconds
        return None

    @property
    def finished(self) -> bool:
        return self.hold_complete or self.state == "invalid"

    def snapshot(self) -> dict[str, Any]:
        entities = []
        for entity in self.entities.values():
            body = entity.body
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
            "blade_angle": round(float(self.blade_body.angle), 6) if hasattr(self, "blade_body") else None,
            "blade_angular_speed": round(float(self.blade_body.angular_velocity), 6) if hasattr(self, "blade_body") else None,
            "entities": entities,
        }

    # ------------------------------------------------------------------
    # Collision callback (no mutations inside Space.step)
    # ------------------------------------------------------------------
    def _on_blade_begin(self, arbiter: pymunk.Arbiter, space: pymunk.Space, data: Any) -> None:
        arbiter.process_collision = False
        if self.state != "running" or self._in_step is False:
            return
        ball_shape = None
        for shape in arbiter.shapes:
            if hasattr(shape, "entity_id"):
                ball_shape = shape
                break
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
            contacting_object_id="blade",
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
                contacting_object_id="blade",
                cooldown_result="cooldown",
                accepted=False,
                entity_count_before=count,
                entity_count_after=count,
                fill_ratio_before=fill,
                fill_ratio_after=fill,
            )
            return
        entity.next_eligible_time = t + self.split_cooldown
        entity.pending_split = True
        self._pending_splits.append({
            "entity_id": entity_id,
            "contact_step": step,
            "contact_time": t,
            "blade_angle": float(self.blade_body.angle),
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

        self._in_step = True
        self._event_step_index = self.step_index + 1
        self._event_time = self._event_step_index * self.dt
        try:
            self._advance_blade()
            self.space.step(self.dt)
        finally:
            self._in_step = False
        self.step_index += 1
        self.time_s = self.step_index * self.dt

        self._apply_pending_splits()
        self._check_safety_and_speed()
        if self.state == "running" and not self.safety_violations:
            self._check_burst_trigger()
        if self.state == "post_burst" and self.burst_time is not None:
            if self.time_s >= self.burst_time + self.hold_seconds - 1e-9:
                self.hold_complete = True
        return True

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
                self.safety_violations.append({
                    "kind": "cap",
                    "rule": rule,
                    "step": self.step_index,
                    "time_s": self.time_s,
                    "entity_id": entity.entity_id,
                })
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
        p1 = self._clamp_inside(source_pos[0] + perp[0] * self.split_offset, source_pos[1] + perp[1] * self.split_offset)
        p2 = self._clamp_inside(source_pos[0] - perp[0] * self.split_offset, source_pos[1] - perp[1] * self.split_offset)
        if math.hypot(p1[0] - p2[0], p1[1] - p2[1]) < 2 * self.ball_radius + 1.5:
            # Extremely defensive fallback for an unusual corner clamp.
            p2 = self._clamp_inside(p1[0] + perp[0] * 2 * (self.ball_radius + 1), p1[1] + perp[1] * 2 * (self.ball_radius + 1))

        up1 = self.rng.uniform(*self.up_range)
        up2 = self.rng.uniform(*self.up_range)
        side1 = self.rng.uniform(*self.side_range)
        side2 = self.rng.uniform(*self.side_range)
        sign = -1.0 if self.rng.random() < 0.5 else 1.0
        v1 = (sign * side1, -up1)
        v2 = (-sign * side2, -up2)

        child_gen = source_gen + 1
        eligible = self.time_s + self.split_cooldown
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
            if self.state == "running":
                dist = math.hypot(x - cx, y - cy)
                # Contact solver penetration stays well inside the wall band;
                # a center beyond the inner radius is a real chamber leak.
                if dist > self.inner_radius + 2.0:
                    self._mark_safety(
                        "pre_payoff_escape",
                        entity,
                        position=(x, y),
                        velocity=(vx, vy),
                        accepted=False,
                    )
                    return
                # Pre-burst speed cap (the burst impulse is bounded separately).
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
    # Earned payoff: measured fill threshold + queued burst transition
    # ------------------------------------------------------------------
    def _check_burst_trigger(self) -> None:
        if self.payoff_reached or self.state != "running":
            return
        if self.fill_ratio < self.fill_threshold - 1e-12:
            return
        if self.safety_violations:
            return
        self._perform_burst()

    def _perform_burst(self) -> None:
        self.payoff_reached = True
        self.state = "post_burst"
        self.burst_time = self.time_s
        count = self.entity_count
        fill = self.fill_ratio
        self.event_log.add(
            "payoff_trigger",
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
        if hasattr(self, "blade_shape"):
            if self.blade_shape in self.space.shapes:
                self.space.remove(self.blade_shape, self.blade_body)
            self.blade_shape.role = "removed"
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
        return self.finished and self.payoff_reached and not self.safety_violations
