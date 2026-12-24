"""Zero-gravity simple format: random directions, two artefacts."""
from __future__ import annotations

import copy
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sse.mechanics import apply_zero_gravity_defaults  # noqa: E402
from sse.simulation.engine import SwordSplitterEngine  # noqa: E402
from sse.validation.spec import validate_spec  # noqa: E402

SPECS = ROOT / "batch_videos" / "batches" / "2026-12-23" / "specs"


def _v2(name: str) -> dict:
    return json.loads((SPECS / f"simple-20261223-{name}-v2.json").read_text())


def test_v2_specs_zero_gravity_bundle():
    for name in ("astrolabe", "spiked-ball"):
        spec = _v2(name)
        assert validate_spec(spec) == []
        sim = spec["simulation"]
        assert sim["zero_gravity"] is True
        assert sim["gravity"] == {"x": 0, "y": 0}
        assert sim["initial_position"] == {"x": 540, "y": 960}
        assert sim["initial_velocity_random"]["speed_px_per_s"][0] > 0
        assert sim["mover"]["artefact_count"] == 2
        split = next(r for r in sim["rules"] if r["id"] == "split_rule")
        assert split["impulse"]["mode"] == "random_direction"
        assert spec["background"] == "#000000"
        assert "music" not in spec


def test_zero_gravity_validator_rejects_gravity_pile():
    spec = _v2("astrolabe")
    spec["simulation"]["gravity"] = {"x": 0, "y": 1400}
    assert any("zero_gravity" in e for e in validate_spec(spec))


def test_two_artefacts_and_random_split_directions():
    for name, ids in (("astrolabe", {"blade", "blade_2"}),
                      ("spiked-ball", {"gear_ball", "gear_ball_2"})):
        spec = copy.deepcopy(_v2(name))
        spec["duration_seconds"] = 6
        for rule in spec["simulation"]["rules"]:
            if rule["id"] == "burst_rule":
                rule["conditions"]["fill_threshold"] = 0.99
        engine = SwordSplitterEngine(spec, seed=3)
        assert engine.space.gravity == (0.0, 0.0)
        assert math.hypot(*engine.initial_velocity_effective) > 0
        snap = engine.snapshot()
        assert {m["id"] for m in snap["movers"]} == ids
        engine.run()
        assert engine.first_split_time is not None
        spawns = [e for e in engine.event_log.events
                  if e["type"] == "spawn" and e.get("generation", 0) >= 1]
        assert spawns
        speeds = [math.hypot(*e["velocity_after"]) for e in spawns]
        lo, hi = spec["simulation"]["rules"][0]["impulse"]["speed_px_per_s"]
        assert all(lo - 1 <= s <= hi + 1 for s in speeds)


def test_spec_builder_defaults_apply_only_to_simple_assets():
    spec = _v2("astrolabe")
    spec["simulation"]["gravity"] = {"x": 0, "y": 1400}
    assert apply_zero_gravity_defaults(spec) is True
    assert spec["simulation"]["gravity"] == {"x": 0, "y": 0}
    spec["visual_design"]["asset_id"] = "molten-glass-kiln"
    spec["simulation"]["gravity"] = {"x": 0, "y": 1400}
    assert apply_zero_gravity_defaults(spec) is False
    assert spec["simulation"]["gravity"] == {"x": 0, "y": 1400}
