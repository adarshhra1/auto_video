"""Spec validator contract tests (Sections 1-3, 6-8)."""
from __future__ import annotations

import copy

import pytest

from sse.validation.spec import validate_spec


def test_template_is_valid(template_spec) -> None:
    assert validate_spec(template_spec) == []


def test_validator_rejects_missing_and_unknown_fields(spec_factory) -> None:
    missing = spec_factory()
    del missing["theme"]
    assert any("theme" in err for err in validate_spec(missing))

    unknown = spec_factory()
    unknown["mystery_field"] = 1
    assert any("unknown" in err for err in validate_spec(unknown))


def test_validator_accepts_asset_id_and_rejects_empty(spec_factory) -> None:
    spec = spec_factory()
    spec["visual_design"]["asset_id"] = "astrolabe-reliquary"
    assert validate_spec(spec) == []

    spec["visual_design"]["asset_id"] = "  "
    errors = validate_spec(spec)
    assert any("asset_id" in err for err in errors)


@pytest.mark.parametrize(
    "mutate",
    [
        lambda s: s.update(spec_version=1),
        lambda s: s.update(on_screen_text=True),
        lambda s: s.update(width=1920, height=1080),
        lambda s: s.update(fps=60),
        lambda s: s.update(seed="1"),
        lambda s: s.update(duration_seconds=20),
        lambda s: s.update(palette=["#000000", "#111111", "#222222", "#333333"]),
        lambda s: s.update(changed_surface_elements=["one", "two"]),
        lambda s: s.update(changed_rule_numbers={"only_one": 1}),
        lambda s: s["visual_design"].update(prototype_paths=["one.png", "two.png"]),
        lambda s: s["simulation"].update(initial_entity_count=2),
        lambda s: s["simulation"].update(gravity={"x": 0, "y": 0}),
        lambda s: s["simulation"].update(initial_velocity_px_per_second={"x": 0, "y": 50}),
        lambda s: s["simulation"].update(timestep_seconds=1 / 60),
        lambda s: s["simulation"].update(sleeping=True),
        lambda s: s["simulation"].update(min_wall_thickness_px=5),
        lambda s: s["simulation"].update(population_cap=500),
        lambda s: s["simulation"].update(max_total_spawned=900),
        lambda s: s["simulation"].update(seed_search={**s["simulation"]["seed_search"], "seed_end": 0}),
        lambda s: s["simulation"]["colliders"][0].update(wall_thickness_px=5),
        lambda s: s["simulation"]["colliders"].append({"id": "blade", "shape": "segment"}),
        lambda s: s["simulation"]["sensors"][0].update(sensor_only=False),
        lambda s: s["simulation"]["sensors"].clear(),
        lambda s: s["simulation"]["rules"][0].update(blade_passes_through=False),
        lambda s: s["simulation"]["rules"][0].update(sustained_contact_force=True),
        lambda s: s["simulation"]["rules"][0].update(cooldown_seconds=3.0),
        lambda s: s["simulation"]["rules"][0].update(time_seconds=40),
        lambda s: s["simulation"]["rules"][1].update(event="timer"),
        lambda s: s["simulation"]["payoff_trigger"].update(type="fixed_time"),
        lambda s: s["simulation"]["payoff_trigger"].update(time_seconds=40),
        lambda s: s["simulation"]["renderer"].update(consumes="live_physics"),
        lambda s: s["simulation"]["renderer"].update(draw_order=["chamber", "balls", "blade", "burst_shards"]),
        lambda s: s["simulation"]["renderer"].update(draw_order=["background", "particles", "glow"]),
        lambda s: s["simulation"]["audio"].update(true_peak_max_dbtp=-0.5),
        lambda s: s["export"].update(profile="main"),
        lambda s: s["export"].update(crf=28),
        lambda s: s["export"].update(faststart=False),
        lambda s: s["export"].update(audio_sample_rate=44100),
        lambda s: s["qa"].update(pass_score=80),
        lambda s: s["qa"]["score_weights"].update(theme_originality=20),
        lambda s: s["qa"].update(contact_sheet_percentages=[0, 50, 100]),
        lambda s: s.update(sub_format="E", single_variable=None),
        lambda s: s.update(sub_format="G", flat_2d=False),
    ],
)
def test_validator_rejects_contract_violations(spec_factory, mutate) -> None:
    spec = spec_factory()
    mutate(spec)
    assert validate_spec(spec), "invalid spec unexpectedly accepted"


def test_validator_allows_multi_entrant_exception_only_for_deh(spec_factory) -> None:
    spec = spec_factory()
    spec.update(sub_format="D", duration_seconds=20, single_variable=None, flat_2d=False)
    spec["export"]["duration_seconds_range"] = [12, 45]
    spec["simulation"]["initial_entity_count"] = 8
    spec["simulation"]["entities"] = [
        copy.deepcopy(spec["simulation"]["entities"][0]) for _ in range(8)
    ]
    for i, ent in enumerate(spec["simulation"]["entities"]):
        ent["id"] = f"entrant_{i}"
    errors = validate_spec(spec)
    assert not any("initial_entity_count" in err or "must start with exactly one" in err for err in errors)


def _make_speed_bounce_variant(spec: dict) -> None:
    spec["video_id"] = "template-variant-002"
    spec["seed"] = 14
    spec["duration_seconds"] = 24
    spec["user_overrides"] = {
        "authorized": True,
        "request": "remake with same assets, 2x sword speed and 2x split bounce reaction",
        "base_video_id": "astrolabe-reliquary-001",
        "blade_angular_speed_multiplier": 2.0,
        "split_bounce_multiplier": 2.0,
    }
    sim = spec["simulation"]
    sim["sensors"][0]["angular_speed_rad_per_s"] = 2.9
    split = next(rule for rule in sim["rules"] if rule["id"] == "split_rule")
    split["impulse"]["up_px_per_s"] = [1200, 1700]
    split["impulse"]["side_px_per_s"] = [300, 700]
    sim["max_speed_px_per_second"] = 2400
    thresholds = sim["seed_search"]["acceptance_thresholds"]
    thresholds["first_split_seconds"] = [0.75, 1.75]
    thresholds["payoff_seconds"] = [17.5, 22.5]
    spec["export"]["duration_seconds_range"] = [22, 25]


def test_validator_allows_explicit_double_speed_double_bounce_variant(spec_factory) -> None:
    spec = spec_factory()
    _make_speed_bounce_variant(spec)
    assert validate_spec(spec) == []


@pytest.mark.parametrize(
    "mutate",
    [
        lambda s: s["user_overrides"].update(authorized=False),
        lambda s: s["user_overrides"].update(request=""),
        lambda s: s["user_overrides"].update(extra=True),
        lambda s: s["user_overrides"].update(blade_angular_speed_multiplier=2.5),
        lambda s: s["simulation"]["sensors"][0].update(angular_speed_rad_per_s=3.5),
        lambda s: next(r for r in s["simulation"]["rules"] if r["id"] == "split_rule")["impulse"].update(up_px_per_s=[600, 850]),
        lambda s: next(r for r in s["simulation"]["rules"] if r["id"] == "split_rule")["impulse"].update(side_px_per_s=[150, 350]),
        lambda s: s["simulation"]["seed_search"]["acceptance_thresholds"].update(first_split_seconds=[1.5, 3.5]),
        lambda s: s["simulation"]["seed_search"]["acceptance_thresholds"].update(payoff_seconds=[10, 20]),
        lambda s: s["simulation"]["seed_search"]["acceptance_thresholds"].update(min_quality_score=60),
        lambda s: s["simulation"].update(max_speed_px_per_second=4000),
        lambda s: s.update(duration_seconds=30),
        lambda s: s["export"].update(duration_seconds_range=[22, 30]),
    ],
)
def test_validator_rejects_invalid_or_unscaled_override_variants(spec_factory, mutate) -> None:
    spec = spec_factory()
    _make_speed_bounce_variant(spec)
    mutate(spec)
    assert validate_spec(spec), "invalid override variant unexpectedly accepted"
