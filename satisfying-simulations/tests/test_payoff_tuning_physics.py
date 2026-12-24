"""Physics/tuning tests: inherit-tangential splits, seeded random
opening velocity, payoff grid tuning, validator and seed-search tiers.

Uses a shortened inspect spec (small fill threshold / duration) so
engine runs stay fast; the full candidate specs are swept separately.
"""
from __future__ import annotations

import copy
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sse.simulation.engine import SwordSplitterEngine  # noqa: E402
from sse.simulation.payoff_tuning import (  # noqa: E402
    apply_mover_speed_multiplier,
    base_mover_speed,
    tune_payoff_speed,
    tunneling_cap_multiplier,
)
from sse.simulation.seed_search import _payoff_tier  # noqa: E402
from sse.spec_builder import _apply_overrides  # noqa: E402
from sse.validation.spec import validate_spec  # noqa: E402

CANDIDATES = ROOT / "specs" / "candidates"


def _candidate(name: str) -> dict:
    return json.loads(
        (CANDIDATES / f"candidate-{name}-gravity-splitter.json").read_text())


def _short(spec: dict, *, fill: float = 0.02, duration: float = 12.0) -> dict:
    spec = copy.deepcopy(spec)
    spec["duration_seconds"] = duration
    for rule in spec["simulation"]["rules"]:
        if rule["id"] == "burst_rule":
            rule["conditions"]["fill_threshold"] = fill
    return spec


def test_candidate_specs_are_gravity_pitch_black_clicks_only():
    for name, radius in (("astrolabe", 13), ("spiked", 11)):
        spec = _candidate(name)
        assert validate_spec(spec) == []
        assert spec["background"] == "#000000"
        assert spec["duration_seconds"] == 45
        assert "music" not in spec  # clicks primary, no mover coupling
        sim = spec["simulation"]
        assert sim["gravity"] == {"x": 0, "y": 1400}
        assert sim["initial_position"] == {"x": 540, "y": 960}
        assert sim["initial_velocity_px_per_second"] == {"x": 0, "y": 0}
        assert "initial_velocity_random" not in sim
        assert sim["entities"][0]["radius_px"] == radius
        split = next(r for r in sim["rules"] if r["id"] == "split_rule")
        assert split["cooldown_seconds"] == 0.35
        assert split["impulse"]["mode"] == "inherit_tangential"
        burst = next(r for r in sim["rules"] if r["id"] == "burst_rule")
        assert burst["conditions"]["fill_threshold"] == 0.85
        # Population cap must actually allow the fill threshold.
        inner = sim["colliders"][0]["inner_radius_px"]
        needed = math.ceil(0.85 * (inner / radius) ** 2)
        assert sim["population_cap"] >= needed
        assert len(spec["visual_design"]["generation_colors"]) == 12
        tuning = spec["payoff_tuning"]
        assert tuning["status"] == "burst_in_target_window"
        assert 32.0 <= tuning["chosen_burst_seconds"] <= 40.0
        assert tuning["seed"] == spec["seed"] == 3


def test_inherit_tangential_children_keep_source_velocity():
    spec = _short(_candidate("astrolabe"))
    engine = SwordSplitterEngine(spec, seed=3)
    engine.run()
    splits = [e for e in engine.event_log.events
              if e["type"] == "split" and e.get("accepted")]
    assert splits, "expected at least one split in short run"
    spawns = {}
    for event in engine.event_log.events:
        if event["type"] == "spawn":
            spawns[event["entity_id"]] = event
    max_nudge = math.hypot(130, 45) + 1e-6
    for split in splits[:20]:
        source_v = split["velocity_before"]
        for child_id in split["result_entity_ids"]:
            child_v = spawns[child_id]["velocity_after"]
            delta = math.hypot(child_v[0] - source_v[0],
                               child_v[1] - source_v[1])
            # Small nudge only: never a fresh 610-860 px/s fountain.
            assert delta <= max_nudge


def test_legacy_fountain_impulse_still_valid_and_runs():
    spec = _short(_candidate("astrolabe"))
    split = next(r for r in spec["simulation"]["rules"]
                 if r["id"] == "split_rule")
    split["impulse"] = {"up_px_per_s": [610, 860], "side_px_per_s": [180, 420]}
    assert validate_spec(spec) == []
    engine = SwordSplitterEngine(spec, seed=3)
    engine.run()
    assert engine.first_split_time is not None


def test_initial_velocity_random_seeded_and_optional():
    spec = _short(_candidate("astrolabe"))
    # Gravity candidate as shipped: centre drop from rest.
    engine = SwordSplitterEngine(spec, seed=5)
    assert engine.initial_velocity_effective == (0.0, 0.0)
    # Future zero-g opt-in: seeded, deterministic, within speed range.
    spec["simulation"]["gravity"] = {"x": 0, "y": 0}
    spec["simulation"]["initial_velocity_random"] = {
        "speed_px_per_s": [300, 400], "angle_deg": [-180, 180]}
    assert validate_spec(spec) == []
    a = SwordSplitterEngine(spec, seed=5)
    b = SwordSplitterEngine(spec, seed=5)
    c = SwordSplitterEngine(spec, seed=6)
    assert a.initial_velocity_effective == b.initial_velocity_effective
    assert a.initial_velocity_effective != c.initial_velocity_effective
    speed = math.hypot(*a.initial_velocity_effective)
    assert 300 <= speed <= 400
    # Validator rejects malformed random-velocity blocks.
    bad = copy.deepcopy(spec)
    bad["simulation"]["initial_velocity_random"] = {"speed_px_per_s": [400, 300]}
    assert any("initial_velocity_random" in e for e in validate_spec(bad))


def test_validator_rejects_bad_impulse_and_payoff_tuning():
    spec = _candidate("spiked")
    bad = copy.deepcopy(spec)
    split = next(r for r in bad["simulation"]["rules"] if r["id"] == "split_rule")
    split["impulse"] = {"mode": "inherit_tangential",
                        "tangential_px_per_s": [130, 55],
                        "perpendicular_px_per_s": [0, 45]}
    assert any("tangential" in e for e in validate_spec(bad))
    bad2 = copy.deepcopy(spec)
    bad2["payoff_tuning"] = {"enabled": True, "bogus_field": 1}
    assert any("payoff_tuning" in e for e in validate_spec(bad2))


def test_apply_mover_speed_multiplier_syncs_sensor_and_mover():
    spec = _candidate("spiked")
    base = base_mover_speed(spec)
    speed = apply_mover_speed_multiplier(spec, 0.75, base_speed=base)
    blade = next(s for s in spec["simulation"]["sensors"] if s["id"] == "blade")
    assert blade["angular_speed_rad_per_s"] == speed
    assert spec["simulation"]["mover"]["angular_speed_rad_per_s"] == speed
    assert spec["changed_rule_numbers"]["blade_angular_speed_rad_per_s"] == speed


def test_tunneling_cap_bounds_grid():
    astro = _candidate("astrolabe")
    spiked = _candidate("spiked")
    # Half ball radius per 1/240 s step at the mover surface; cap is
    # relative to each candidate's current (tuned) mover speed.
    # dt/4 microstep budget (v6 escalation): cap is 4x the old
    # fixed-step cap.
    assert 12.0 < tunneling_cap_multiplier(astro) * base_mover_speed(astro) < 14.4
    assert 10.4 < tunneling_cap_multiplier(spiked) * base_mover_speed(spiked) < 12.8


def test_tune_payoff_speed_grid_records_attempts_and_choice():
    # Shortened spec: burst is early, so the lowest grid speed that
    # bursts inside a (shifted) target window must be chosen, and
    # above-cap grid points recorded as skipped, never evaluated.
    spec = _short(_candidate("astrolabe"), fill=0.02, duration=20.0)
    tuning = tune_payoff_speed(
        spec,
        seed=3,
        grid_multipliers=[1.0, 1.5, 99.0],
        target_window_seconds=(0.0, 20.0),
        max_burst_seconds=20.0,
        first_split_window_seconds=(0.0, 20.0),
    )
    assert validate_spec(spec) == []
    assert tuning["status"] == "burst_in_target_window"
    assert tuning["payoff_pass"] is True
    assert tuning["first_split_window_seconds"] == [0.0, 20.0]
    assert tuning["chosen_multiplier"] == 1.0  # lowest in window
    assert tuning["chosen_burst_seconds"] is not None
    assert tuning["music_evaluated_as_final"] is True
    by_mult = {a["multiplier"]: a for a in tuning["attempts"]}
    assert by_mult[99.0]["status"] == "skipped_tunneling_cap"
    assert by_mult[1.0]["status"] == "evaluated"
    blade = next(s for s in spec["simulation"]["sensors"] if s["id"] == "blade")
    assert blade["angular_speed_rad_per_s"] == tuning["chosen_mover_speed"]


def test_seed_search_payoff_tiers():
    spec = _candidate("astrolabe")
    spec.pop("payoff_tuning", None)
    assert _payoff_tier(spec, {"metrics": {"burst_time_s": 35.0}}) == 2
    spec["payoff_tuning"] = {
        "enabled": True, "target_window_seconds": [32.0, 40.0],
        "max_burst_seconds": 42.5}
    assert _payoff_tier(spec, {"metrics": {"burst_time_s": 35.0}}) == 0
    assert _payoff_tier(spec, {"metrics": {"burst_time_s": 41.0}}) == 1
    assert _payoff_tier(spec, {"metrics": {"burst_time_s": 44.0}}) == 2
    assert _payoff_tier(spec, {"metrics": {"burst_time_s": None}}) == 2


def test_spec_builder_bounce_scales_inherit_impulse():
    base = _candidate("spiked")
    spec = copy.deepcopy(base)
    _apply_overrides(
        spec, base, speed_multiplier=1.5, bounce_multiplier=1.5,
        override_request="test", duration=None)
    split = next(r for r in spec["simulation"]["rules"] if r["id"] == "split_rule")
    assert split["impulse"]["tangential_px_per_s"] == [82, 195]
    assert spec["simulation"]["mover"]["angular_speed_rad_per_s"] == \
        spec["changed_rule_numbers"]["blade_angular_speed_rad_per_s"]
    assert validate_spec(spec) == []
