#!/usr/bin/env python3
"""Create a small, validated set of sword-motion and ball-reaction specs."""
from __future__ import annotations

import copy
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "specs" / "approved" / "astrolabe-reliquary-001.json"
OUTPUTS = ROOT / "specs" / "approved"
DESIGN_RUN = "runs/2026-12-22_astrolabe-reliquary-001"
PROFILES = {
    "pulse-tempo": {
        "name": "Pulse Tempo",
        "description": "The blade repeatedly eases and accelerates in a smooth pulse.",
        "profile": {"type": "pulse", "amplitude": 0.35, "period_s": 8.0, "phase_rad": -1.5708, "sharpness": 2.5},
        "up": [610, 860], "side": [155, 355], "multiplier": 1.01,
    },
    "ramping-tempo": {
        "name": "Ramping Tempo",
        "description": "The blade begins gently and smoothly builds speed through the video.",
        "profile": {"type": "ramp", "start_scale": 0.7, "end_scale": 1.35, "curve_power": 1.2},
        "up": [610, 860], "side": [155, 355], "multiplier": 1.01,
    },
    "high-lift": {
        "name": "High Lift Reaction",
        "description": "Steady blade rotation with stronger upward launches that lift split generations.",
        "profile": None,
        "up": [720, 1020], "side": [180, 420], "multiplier": 1.2,
    },
    "wide-scatter": {
        "name": "Wide Scatter Reaction",
        "description": "Steady blade rotation with stronger sideways launches for broader distribution.",
        "profile": None,
        "up": [610, 860], "side": [180, 420], "multiplier": 1.1,
    },
}


def main() -> None:
    base = json.loads(SOURCE.read_text(encoding="utf-8"))
    for slug, variant in PROFILES.items():
        spec = copy.deepcopy(base)
        video_id = f"astrolabe-{slug}-003"
        spec["video_id"] = video_id
        spec["title"] = f"The Astrolabe Reliquary — {variant['name']}"
        spec["concept_one_line"] = variant["description"]
        spec["single_variable"] = variant["name"]
        spec["duration_seconds"] = 44
        spec["output_name"] = f"{video_id}.mp4"
        spec["export"]["duration_seconds_range"] = [33, 55]
        spec["seed"] = 17 + len(slug)
        spec["visual_design"]["design_sheet_path"] = f"{DESIGN_RUN}/previews/design/visual_design_sheet.md"
        spec["visual_design"]["prototype_paths"] = [
            f"{DESIGN_RUN}/previews/design/opening_scene.png",
            f"{DESIGN_RUN}/previews/design/asset_sheet.png",
            f"{DESIGN_RUN}/previews/design/representative_composition.png",
        ]
        spec["simulation"]["sensors"][0].pop("speed_profile", None)
        if variant["profile"]:
            spec["simulation"]["sensors"][0]["speed_profile"] = variant["profile"]
        split = next(rule for rule in spec["simulation"]["rules"] if rule["id"] == "split_rule")
        split["impulse"]["up_px_per_s"] = variant["up"]
        split["impulse"]["side_px_per_s"] = variant["side"]
        spec["user_overrides"] = {
            "authorized": True,
            "request": "User requested multiple videos testing sword movement and ball reaction variations.",
            "base_video_id": "astrolabe-reliquary-001",
            "blade_angular_speed_multiplier": 1.01,
            "split_bounce_multiplier": variant["multiplier"],
        }
        spec["simulation"]["sensors"][0]["angular_speed_rad_per_s"] = 1.4645
        speed_multiplier = 1.01
        thresholds = spec["simulation"]["seed_search"]["acceptance_thresholds"]
        thresholds["first_split_seconds"] = [1.5 / speed_multiplier, 3.5 / speed_multiplier]
        thresholds["payoff_seconds"] = [35.0 / speed_multiplier, 45.0 / speed_multiplier]
        spec["export"]["duration_seconds_range"] = [33.0 / speed_multiplier, 55.0 / speed_multiplier]
        spec["mover"] = variant["description"]
        spec["objects"] = f"Split children use upward launch range {variant['up']} px/s and sideways range {variant['side']} px/s."
        spec["progression"] = variant["description"]
        spec["audio_plan"] = "Event-driven split and burst sounds only; no music or voiceover."
        spec["changed_rule_numbers"]["split_up_impulse_min_px_per_s"] = variant["up"][0]
        spec["changed_rule_numbers"]["split_up_impulse_max_px_per_s"] = variant["up"][1]
        spec["changed_rule_numbers"]["split_side_impulse_min_px_per_s"] = variant["side"][0]
        spec["changed_rule_numbers"]["split_side_impulse_max_px_per_s"] = variant["side"][1]
        path = OUTPUTS / f"{video_id}.json"
        path.write_text(json.dumps(spec, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(path.relative_to(ROOT))


if __name__ == "__main__":
    main()
