"""Solid-cutter contract for Astrolabe / Spiked Ball (2026-12-24).

The visible sword/gear is a real collider: balls bounce back from
its surface and split on contact. This supersedes the sensor-only
cutter rule for the two active assets only; archived assets keep
their legacy sensor bindings.
"""
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sse.assets import AssetError, load_asset, materialize_asset, validate_asset_binding  # noqa: E402
from sse.mechanics import SOLID_CUTTER_ASSETS, apply_solid_cutter_defaults  # noqa: E402
from sse.validation.spec import validate_spec  # noqa: E402

SPECS = ROOT / "batch_videos" / "batches" / "2026-12-24" / "specs"
V5 = {
    "astrolabe-reliquary": "simple-20261224-astrolabe-v5.json",
    "spiked-ball-arena": "simple-20261224-spiked-ball-v5.json",
}


def _spec(asset_id: str) -> dict:
    return json.loads((SPECS / V5[asset_id]).read_text())


def test_active_assets_declare_solid_cutter():
    assert SOLID_CUTTER_ASSETS == {"astrolabe-reliquary", "spiked-ball-arena"}
    for asset_id in V5:
        binding = load_asset(asset_id)["physics_binding"]
        assert binding["solid_cutter"] is True
        assert binding["contact_mode"] == "solid_bounce_split"
        assert binding["sensor_only"] is False
        assert binding["collision_response"] == "bounce"


def test_v5_specs_pass_asset_binding_and_spec_validation():
    for asset_id in V5:
        spec = _spec(asset_id)
        # V5 predates per-beat escalation record (v6); stamp it
        # as the pipeline does for new specs before validating.
        from sse.music import stamp_beat_drop_speeds
        stamp_beat_drop_speeds(spec, 0.5)
        assert validate_spec(spec) == []
        # The exact website render path: build_video -> create_run ->
        # materialize_asset -> validate_asset_binding.
        validate_asset_binding(load_asset(asset_id), spec)


def test_v5_materialize_asset_loading_path(tmp_path):
    for asset_id in V5:
        spec = _spec(asset_id)
        info = materialize_asset(asset_id, tmp_path / asset_id, spec)
        assert info["asset_id"] == asset_id
        assert (tmp_path / asset_id / "theme.py").is_file()
        assert (tmp_path / asset_id / "spec.json").is_file()


def test_solid_assets_reject_sensor_only_spec():
    for asset_id in V5:
        spec = _spec(asset_id)
        blade = next(s for s in spec["simulation"]["sensors"]
                     if s["id"] == "blade")
        blade["sensor_only"] = True
        blade["collision_response"] = "none"
        with pytest.raises(AssetError, match="solid cutter"):
            validate_asset_binding(load_asset(asset_id), spec)


def test_legacy_seed_converts_to_solid_cutter():
    spec = _spec("astrolabe-reliquary")
    blade = next(s for s in spec["simulation"]["sensors"]
                 if s["id"] == "blade")
    blade["sensor_only"] = True
    blade["collision_response"] = "none"
    split = next(r for r in spec["simulation"]["rules"]
                 if r["id"] == "split_rule")
    split.update(blade_contact_mode="sensor_only",
                 blade_collision_response="none",
                 blade_passes_through=True,
                 impulse={"mode": "random_direction",
                          "speed_px_per_s": [420, 620]})
    assert apply_solid_cutter_defaults(spec, "astrolabe-reliquary") is True
    assert blade["sensor_only"] is False
    assert blade["collision_response"] == "bounce"
    assert split["blade_contact_mode"] == "solid_bounce_split"
    assert split["blade_passes_through"] is False
    assert split["impulse"]["mode"] == "reflect_bounce"
    validate_asset_binding(load_asset("astrolabe-reliquary"), spec)


def test_archived_assets_unchanged_by_solid_defaults():
    spec = _spec("astrolabe-reliquary")
    before = copy.deepcopy(spec)
    assert apply_solid_cutter_defaults(spec, "molten-glass-kiln") is False
    assert spec == before
    archived = load_asset("molten-glass-kiln")
    assert archived["physics_binding"].get("solid_cutter") is not True
