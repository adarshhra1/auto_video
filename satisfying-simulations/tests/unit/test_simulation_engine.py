"""Pymunk 7 physics contract tests (Sections 2-3, 5.4)."""
from __future__ import annotations

import copy
import math
import wave

import pytest

from sse.simulation.engine import SwordSplitterEngine


def _engine(spec: dict) -> SwordSplitterEngine:
    return SwordSplitterEngine(spec)


def _place_ball_on_blade(engine: SwordSplitterEngine) -> None:
    entity = engine.entities["e0"]
    angle = engine.blade_initial_angle
    entity.body.position = (engine.center[0] + 140.0 * math.cos(angle),
                            engine.center[1] + 140.0 * math.sin(angle))
    entity.body.velocity = (0.0, 0.0)


def test_gravity_fixed_timestep_and_chamber_walls(template_spec) -> None:
    engine = _engine(template_spec)
    assert len(engine.wall_shapes) == 160
    assert engine.dt <= 1.0 / 240.0 + 1e-12
    assert engine.substeps_per_frame == 8
    start_y = engine.entities["e0"].body.position.y
    for _ in range(96):  # 0.4 s: free fall before first wall contact
        engine.step_substep()
    assert engine.step_index == 96
    assert engine.time_s == pytest.approx(0.4, abs=1e-9)
    body = engine.entities["e0"].body
    assert body.position.y > start_y
    assert body.velocity.y > 0
    assert not engine.safety_violations
    # Continue a full second past wall bounce/rotation; still contained.
    for _ in range(144):
        engine.step_substep()
    assert engine.time_s == pytest.approx(1.0, abs=1e-9)
    assert not engine.safety_violations


def test_blade_is_sensor_only_and_never_in_colliders(template_spec) -> None:
    engine = _engine(template_spec)
    assert engine.blade_shape.sensor is True
    assert all(not hasattr(shape, "entity_id") for shape in engine.wall_shapes)
    assert engine.blade_shape.collision_type == engine.categories["blade_sensor"]
    assert template_spec["simulation"]["sensors"][0]["sensor_only"] is True


@pytest.mark.parametrize(
    ("kind", "shape_count"),
    [("radial_sweep", 1), ("bottom_hammer", 1),
     ("side_press", 2), ("spring_plunger", 1), ("orbit_cutter", 1)],
)
def test_registered_movers_keep_isolated_sensor_layouts_and_motion(
        spec_factory, kind, shape_count):
    spec = spec_factory()
    if kind != "radial_sweep":
        spec["simulation"]["mover"] = {
            "kind": kind,
            "stroke_px": 180.0,
            "frequency_hz": 0.7,
            "base_frequency_hz": 0.7,
        }
        split = next(rule for rule in spec["simulation"]["rules"]
                     if rule["id"] == "split_rule")
        split["event"] = "mover_contact_begin"
    engine = _engine(spec)
    assert len(engine.mover_shapes) == shape_count
    assert all(shape.sensor for shape in engine.mover_shapes)
    before = [(body.position.x, body.position.y, body.angle)
              for body in engine.mover_bodies]
    for _ in range(120):
        engine.step_substep()
    after = [(body.position.x, body.position.y, body.angle)
             for body in engine.mover_bodies]
    assert after != before
    assert len(engine.snapshot()["movers"]) == shape_count


def test_stationary_ball_on_blade_splits_into_two_moving_children(spec_factory) -> None:
    engine = _engine(spec_factory())
    _place_ball_on_blade(engine)
    engine.step_substep()
    splits = [e for e in engine.event_log.events if e["type"] == "split"]
    spawns = [e for e in engine.event_log.events if e["type"] == "spawn"]
    assert len(splits) == 1
    assert splits[0]["result_entity_ids"] == ["e1", "e2"]
    assert len(spawns) == 3  # initial + two children
    children = [engine.entities["e1"], engine.entities["e2"]]
    assert len(children) == 2
    for child, spawn in zip(children, [s for s in spawns if s["rule_id"] == "split_rule"]):
        assert child.generation == 1
        vx, vy = spawn["velocity_before"]
        assert -850.0 <= vy <= -600.0 or -850.0 <= spawn["velocity_after"][1] <= -600.0
        assert 150.0 <= abs(vx) <= 350.0
        assert math.hypot(*child.body.velocity) > 100
    # Sensor contact never pushed the source ball sideways.
    before_vel = splits[0]["velocity_before"]
    assert abs(before_vel[0]) < 1.0


def test_sustained_overlap_splits_once_and_cooldown_rejects_retrigger(spec_factory) -> None:
    spec = spec_factory()
    spec["simulation"]["gravity"] = {"x": 0, "y": 0}
    spec["simulation"]["sensors"][0]["angular_speed_rad_per_s"] = 0.0
    engine = _engine(spec)
    _place_ball_on_blade(engine)
    for _ in range(120):
        engine.step_substep()
    accepted_collisions = [
        e for e in engine.event_log.events if e["type"] == "collision" and e["accepted"] is True
    ]
    splits = [e for e in engine.event_log.events if e["type"] == "split"]
    assert len(accepted_collisions) == 1
    assert len(splits) == 1
    assert any(e["type"] == "rejected_event" for e in engine.event_log.events)


def test_cooldown_rejects_contact_and_logs_decision(spec_factory) -> None:
    engine = _engine(spec_factory())
    entity = engine.entities["e0"]
    entity.next_eligible_time = 999.0
    _place_ball_on_blade(engine)
    engine.step_substep()
    collisions = [e for e in engine.event_log.events if e["type"] == "collision"]
    assert len(collisions) == 1
    assert collisions[0]["accepted"] is False
    assert collisions[0]["cooldown_result"] == "cooldown"
    assert any(e["type"] == "rejected_event" for e in engine.event_log.events)
    assert not any(e["type"] == "split" for e in engine.event_log.events)
    assert engine.entity_count == 1


def test_split_mutation_happens_outside_space_step(spec_factory) -> None:
    engine = _engine(spec_factory())
    in_step_flags: list[bool] = []
    original = engine._split_entity

    def wrapped(entity, item):
        in_step_flags.append(engine._in_step)
        return original(entity, item)

    engine._split_entity = wrapped  # type: ignore[method-assign]
    _place_ball_on_blade(engine)
    engine.step_substep()
    assert in_step_flags == [False]


def test_fill_ratio_formula_and_natural_burst_transition(spec_factory) -> None:
    spec = spec_factory()
    spec["simulation"]["rules"][1]["conditions"]["fill_threshold"] = 0.005
    engine = _engine(spec)
    assert engine.fill_ratio_for_count(706) == pytest.approx(
        706 * 15.0 ** 2 / 460.0 ** 2, rel=1e-12
    )
    engine.run()
    assert engine.payoff_reached is True
    assert engine.state == "post_burst"
    assert engine.burst_time is not None
    assert engine.burst_time >= engine.first_split_time
    assert engine.wall_shapes == []
    assert engine.blade_shape.role == "removed"
    types = engine.event_log.types_present()
    assert {"burst_trigger", "state_transition", "burst", "split", "spawn", "collision"} <= types
    payoff = next(e for e in engine.event_log.events if e["type"] == "burst_trigger")
    assert payoff["fill_ratio_before"] >= 0.005
    burst = next(e for e in engine.event_log.events if e["type"] == "burst")
    assert burst["accepted"] is True
    # Post-burst physics holds for the configured window and then completes.
    assert engine.hold_complete is True
    assert engine.time_s >= engine.burst_time + engine.hold_seconds - engine.dt - 1e-9
    for entity in engine.entities.values():
        assert math.isfinite(entity.body.position.x)
        assert math.isfinite(entity.body.velocity.y)


def test_population_cap_intervenes_and_logs_safety_limit(spec_factory) -> None:
    spec = spec_factory()
    spec["simulation"]["population_cap"] = 1
    engine = _engine(spec)
    engine.run(max_seconds=8.0)
    assert engine.entity_count == 1
    limits = [e for e in engine.event_log.events if e["type"] == "safety_limit"]
    assert limits and limits[0]["rule_id"] == "population_cap"


def test_speed_cap_clamps_pre_burst_velocity(spec_factory) -> None:
    spec = spec_factory()
    spec["simulation"]["max_speed_px_per_second"] = 100.0
    engine = _engine(spec)
    entity = engine.entities["e0"]
    entity.body.velocity = (5000.0, 0.0)
    engine.step_substep()
    assert math.hypot(entity.body.velocity.x, entity.body.velocity.y) <= 100.0 + 1e-6
    assert any(
        e["type"] == "safety_limit" and e["rule_id"] == "speed_cap"
        for e in engine.event_log.events
    )


def test_wall_seams_contain_high_speed_impacts(spec_factory) -> None:
    spec = spec_factory()
    spec["simulation"]["max_speed_px_per_second"] = 1700.0
    engine = _engine(spec)
    ball = engine.entities["e0"]
    for angle in range(0, 360, 45):
        ent = engine._new_ball(
            (engine.center[0] + 380 * math.cos(math.radians(angle)),
             engine.center[1] + 380 * math.sin(math.radians(angle))),
            (-1650 * math.cos(math.radians(angle)), -1650 * math.sin(math.radians(angle))),
            generation=0,
            next_eligible_time=0.0,
        )
        assert ent.entity_id.startswith("e")
    for _ in range(240):
        if engine.state == "invalid":
            break
        engine.step_substep()
    assert engine.state == "running"
    assert not any(v["rule"] == "chamber_escape" for v in engine.safety_violations)


def test_ball_ball_collision_transfers_momentum(spec_factory) -> None:
    spec = spec_factory()
    spec["simulation"]["gravity"] = {"x": 0, "y": 0}
    spec["simulation"]["sensors"][0]["angular_speed_rad_per_s"] = 0.0
    engine = _engine(spec)
    ball = engine.entities["e0"]
    # Park the initial ball above the blade path, then add two colliding balls
    # at the chamber centre with equal and opposite horizontal velocities.
    ball.body.position = (540.0, 650.0)
    ball.body.velocity = (0.0, 0.0)
    left = engine._new_ball((420.0, 960.0), (300.0, 0.0), generation=0, next_eligible_time=0.0)
    right = engine._new_ball((660.0, 960.0), (-300.0, 0.0), generation=0, next_eligible_time=0.0)
    for _ in range(120):  # 0.5 s covers the ~0.4 s gap at 600 px/s closing speed
        engine.step_substep()
    assert left.body.velocity.x < 0.0
    assert right.body.velocity.x > 0.0
    assert left.body.position.x < right.body.position.x


def test_spawn_rate_cap_blocks_split_and_logs_safety_limit(spec_factory) -> None:
    spec = spec_factory()
    spec["simulation"]["spawn_rate_cap_per_second"] = 1
    engine = _engine(spec)
    _place_ball_on_blade(engine)
    engine.step_substep()
    assert engine.entity_count == 1
    limits = [e for e in engine.event_log.events if e["type"] == "safety_limit"]
    assert limits and limits[0]["rule_id"] == "spawn_rate_cap"
    assert not engine.safety_violations


def test_event_ordering_and_required_log_fields(spec_factory) -> None:
    from sse.events.event_log import EVENT_FIELDS

    engine = _engine(spec_factory())
    engine.run(max_seconds=4.0)
    events = engine.event_log.events
    assert events
    for event in events:
        assert tuple(event.keys()) == EVENT_FIELDS
        assert event["run_id"] == engine.run_id
        assert event["seed"] == engine.seed
    # Fixed-step time/index ordering is monotonic.
    keys = [(e["step_index"], e["time_s"]) for e in events]
    assert keys == sorted(keys)
    # Initial spawn is first; collision decisions precede split, split precedes children.
    assert events[0]["type"] == "spawn" and events[0]["entity_id"] == "e0"
    first_collision = next(
        e for e in events if e["type"] == "collision" and e["accepted"] is True
    )
    split = next(e for e in events if e["type"] == "split")
    assert first_collision["step_index"] == split["step_index"]
    assert first_collision["time_s"] == split["time_s"]
    assert first_collision["entity_id"] == split["entity_id"] == "e0"
    assert split["result_entity_ids"] == ["e1", "e2"]
    child_spawns = [e for e in events if e["type"] == "spawn" and e["rule_id"] == "split_rule"]
    assert [e["entity_id"] for e in child_spawns[:2]] == ["e1", "e2"]
    assert all(e["generation"] == 1 for e in child_spawns[:2])


def test_determinism_same_seed_identical_event_log_and_state(spec_factory) -> None:
    a = _engine(spec_factory())
    b = _engine(spec_factory())
    a.run(max_seconds=6.0)
    b.run(max_seconds=6.0)
    assert a.event_log.sha256() == b.event_log.sha256()
    assert a.snapshot() == b.snapshot()
    # Template blade starts at 45 deg: prompt first split, not the
    # old -90 deg half-turn wait (2.225 s).
    assert a.first_split_time == pytest.approx(0.487, abs=0.01)


def test_ball_wall_collision_bounces_and_stays_contained(spec_factory) -> None:
    spec = spec_factory()
    spec["simulation"]["gravity"] = {"x": 0, "y": 0}
    spec["simulation"]["sensors"][0]["angular_speed_rad_per_s"] = 0.0
    engine = _engine(spec)
    ball = engine.entities["e0"]
    # Aim the initial ball downward at the bottom wall; blade is elsewhere.
    ball.body.position = (540.0, 1280.0)
    ball.body.velocity = (0.0, 900.0)
    bounced = False
    for _ in range(120):  # 0.5 s
        engine.step_substep()
        if ball.body.velocity.y < 0:
            bounced = True
            break
    assert bounced is True
    assert ball.body.position.y < engine.center[1] + engine.inner_radius
    assert not any(v["rule"] == "chamber_escape" for v in engine.safety_violations)


def test_max_total_spawned_cap_intervenes(spec_factory) -> None:
    spec = spec_factory()
    spec["simulation"]["max_total_spawned"] = 2
    engine = _engine(spec)
    _place_ball_on_blade(engine)
    engine.step_substep()
    assert engine.entity_count == 1
    limits = [e for e in engine.event_log.events if e["type"] == "safety_limit"]
    assert limits and limits[0]["rule_id"] == "max_total_spawned"
    assert not engine.safety_violations


def test_chamber_escape_is_detected_and_logged(spec_factory) -> None:
    engine = _engine(spec_factory())
    ball = engine.entities["e0"]
    ball.body.position = (1100.0, 960.0)  # well outside the chamber
    engine.step_substep()
    assert engine.state == "invalid"
    assert engine.invalid_reason == "chamber_escape"
    assert engine.finished is True
    limit = next(
        e for e in engine.event_log.events
        if e["type"] == "safety_limit" and e["rule_id"] == "chamber_escape"
    )
    assert limit["accepted"] is False


def test_different_seed_changes_split_impulse(spec_factory) -> None:
    a = SwordSplitterEngine(spec_factory(), seed=1)
    b = SwordSplitterEngine(spec_factory(), seed=99)
    a.run(max_seconds=3.0)
    b.run(max_seconds=3.0)
    spawns_a = [
        e["velocity_after"]
        for e in a.event_log.events
        if e["type"] == "spawn" and e["rule_id"] == "split_rule"
    ]
    spawns_b = [
        e["velocity_after"]
        for e in b.event_log.events
        if e["type"] == "spawn" and e["rule_id"] == "split_rule"
    ]
    assert spawns_a and spawns_b
    assert spawns_a != spawns_b
    assert a.event_log.sha256() != b.event_log.sha256()
