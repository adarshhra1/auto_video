"""Spec builder and approved-spec index tests."""
from __future__ import annotations

import json

import pytest

from sse.spec_builder import build_spec, refresh_spec_index
from sse.validation.spec import validate_spec


def test_build_spec_reuses_asset_and_scales_override(tmp_path) -> None:
    out = tmp_path / "variant.json"
    spec, rel = build_spec(
        "astrolabe-reliquary-001",
        video_id="astrolabe-test-variant-099",
        asset_id="astrolabe-reliquary",
        seed=25,
        duration=24,
        speed_multiplier=2.0,
        bounce_multiplier=2.0,
        override_request="User requested 2x sword speed and 2x bounce",
        sets=["simulation.rules.1.conditions.fill_threshold=0.8"],
        output=out,
    )
    assert validate_spec(spec) == []
    assert spec["visual_design"]["asset_id"] == "astrolabe-reliquary"
    assert spec["visual_design"]["design_sheet_path"].startswith("assets/themes/astrolabe-reliquary/")
    assert len(spec["visual_design"]["prototype_paths"]) == 3
    assert spec["simulation"]["sensors"][0]["angular_speed_rad_per_s"] == pytest.approx(2.9)
    # New radial specs start the blade at 45 deg (prompt contact).
    assert spec["simulation"]["sensors"][0]["initial_angle_deg"] == 45.0
    split = next(r for r in spec["simulation"]["rules"] if r["id"] == "split_rule")
    assert split["impulse"]["up_px_per_s"] == [1200, 1700]
    assert split["impulse"]["side_px_per_s"] == [300, 700]
    assert spec["simulation"]["max_speed_px_per_second"] == 1700
    assert spec["user_overrides"]["blade_angular_speed_multiplier"] == 2.0
    assert spec["user_overrides"]["split_bounce_multiplier"] == 2.0
    assert spec["duration_seconds"] == 24
    assert json.loads(out.read_text(encoding="utf-8"))["video_id"] == "astrolabe-test-variant-099"
    assert str(rel).endswith("variant.json")


def test_build_spec_infers_legacy_asset_without_flag(tmp_path) -> None:
    out = tmp_path / "inferred.json"
    spec, _ = build_spec(
        "astrolabe-reliquary-001",
        video_id="astrolabe-test-inferred-099",
        output=out,
    )
    assert validate_spec(spec) == []
    assert spec["visual_design"]["asset_id"] == "astrolabe-reliquary"
    assert spec["visual_design"]["design_sheet_path"].startswith(
        "assets/themes/astrolabe-reliquary/"
    )


def test_build_spec_refuses_overwrite_without_flag(tmp_path) -> None:
    out = tmp_path / "variant.json"
    build_spec(
        "astrolabe-reliquary-001",
        video_id="astrolabe-test-variant-099",
        asset_id="astrolabe-reliquary",
        output=out,
    )
    with pytest.raises(FileExistsError):
        build_spec(
            "astrolabe-reliquary-001",
            video_id="astrolabe-test-variant-099",
            asset_id="astrolabe-reliquary",
            output=out,
        )
    spec, _ = build_spec(
        "astrolabe-reliquary-001",
        video_id="astrolabe-test-variant-099",
        asset_id="astrolabe-reliquary",
        output=out,
        overwrite=True,
    )
    assert spec["video_id"] == "astrolabe-test-variant-099"


def test_spec_index_lists_approved_specs() -> None:
    index = refresh_spec_index()
    assert index["count"] == len(index["specs"])
    assert index["count"] >= 22
    ids = {entry["video_id"] for entry in index["specs"]}
    assert "astrolabe-reliquary-001" in ids
