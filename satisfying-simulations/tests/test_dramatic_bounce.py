import copy
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from sse.mechanics import apply_zero_gravity_defaults  # noqa: E402
from sse.music import (  # noqa: E402
    ball_speed_escalation_factor, music_config, stamp_beat_drop_speeds)
from sse.validation.spec import validate_spec  # noqa: E402


def _v8(name):
    return json.loads((ROOT / "batch_videos/batches/2026-12-24/specs" /
                       f"simple-20261224-{name}-v8.json").read_text())


def _v9(name):
    spec = _v8(name)
    spec["video_id"] = f"simple-20261224-{name}-v9"
    for rule in spec["simulation"]["rules"]:
        if rule["id"] == "split_rule":
            rule["impulse"].update(
                spread_deg=30.0, restitution=1.35,
                dramatic_bounce=True, boost_multiplier=1.45,
                surface_velocity_transfer=1.15,
                separation_pop_px_per_s=260.0,
                min_normal_speed_px_per_s=420.0)
    spec["music"].update(
        ball_speed_escalation_enabled=True,
        ball_speed_escalation_factor_per_beat=1.025,
        ball_speed_escalation_ramp_s=0.18,
        ball_speed_escalation_max_factor=3.25)
    stamp_beat_drop_speeds(spec, 0.5, until_s=38.0)
    return spec


def test_ball_speed_escalation_calm_then_increasing():
    spec = _v9("astrolabe")
    cfg = music_config(spec)
    drop = cfg["drop_time_s"]
    assert ball_speed_escalation_factor(cfg, 5.0) == 1.0
    assert ball_speed_escalation_factor(cfg, drop) == 1.0
    values = [ball_speed_escalation_factor(cfg, t)
              for t in (drop + 2, 20, 25, 30, 38)]
    assert values == sorted(values)
    assert values[-1] > 2.8
    assert spec["music"]["final_ball_speed_factor"] > 2.8
    table = spec["music"]["beat_escalation_table"]
    assert table[0]["ball_speed_factor"] == 1.0
    assert table[-1]["ball_speed_factor"] > table[0]["ball_speed_factor"]


def test_legacy_v8_ball_escalation_off_and_valid():
    spec = _v8("spiked-ball")
    assert validate_spec(spec) == []
    cfg = music_config(spec)
    assert cfg["ball_speed_escalation_enabled"] is False
    assert ball_speed_escalation_factor(cfg, 35.0) == 1.0


def test_v9_specs_validate_and_validator_rejects_weak_drama():
    for name in ("astrolabe", "spiked-ball"):
        spec = _v9(name)
        assert validate_spec(spec) == []
        weak = copy.deepcopy(spec)
        for rule in weak["simulation"]["rules"]:
            if rule["id"] == "split_rule":
                rule["impulse"]["boost_multiplier"] = 1.0
        errors = validate_spec(weak)
        assert any("boost_multiplier" in e for e in errors)
        weak2 = copy.deepcopy(spec)
        weak2["music"]["ball_speed_escalation_enabled"] = False
        errors = validate_spec(weak2)
        assert any("ball_speed_escalation_enabled" in e for e in errors)


def test_zero_gravity_defaults_stamp_dramatic_bounce():
    spec = _v8("astrolabe")
    assert apply_zero_gravity_defaults(spec) is True
    split = next(r for r in spec["simulation"]["rules"]
                 if r["id"] == "split_rule")
    assert split["impulse"]["dramatic_bounce"] is True
    assert split["impulse"]["boost_multiplier"] >= 1.35
    assert spec["music"]["ball_speed_escalation_enabled"] is True
    assert spec["music"]["ball_speed_escalation_factor_per_beat"] >= 1.015
