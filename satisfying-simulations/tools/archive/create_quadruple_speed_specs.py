#!/usr/bin/env python3
"""Create 4x sword-speed variants from the four completed 2x specs."""
from __future__ import annotations

import copy
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parent
SOURCES = (
    "astrolabe-pulse-tempo-005-2x",
    "astrolabe-high-lift-003-2x",
    "astrolabe-wide-scatter-003-2x",
    "astrolabe-gentle-chirp-004-2x",
)
DESIGN_RUN = "runs/2026-12-22_astrolabe-reliquary-001"


def main() -> None:
    for source_id in SOURCES:
        source_path = ROOT / "specs" / "approved" / f"{source_id}.json"
        spec = copy.deepcopy(json.loads(source_path.read_text(encoding="utf-8")))
        video_id = f"{source_id.removesuffix('-2x')}-4x-v2"
        spec["video_id"] = video_id
        spec["title"] = f"{spec['title'].replace(' — Double Sword Speed', '')} — 4x Sword Speed"
        spec["concept_one_line"] += " Sword angular speed is increased to four times the base rate."
        spec["mover"] = "Sensor-only sword needle rotating at 5.8 rad/s (4x the 1.45 rad/s base rate), with its source variation profile retained where applicable."
        spec["duration_seconds"] = 24
        spec["output_name"] = f"{video_id}.mp4"
        spec["visual_design"]["design_sheet_path"] = f"{DESIGN_RUN}/previews/design/visual_design_sheet.md"
        spec["visual_design"]["prototype_paths"] = [
            f"{DESIGN_RUN}/previews/design/opening_scene.png",
            f"{DESIGN_RUN}/previews/design/asset_sheet.png",
            f"{DESIGN_RUN}/previews/design/representative_composition.png",
        ]
        spec["simulation"]["sensors"][0]["angular_speed_rad_per_s"] = 5.8
        thresholds = spec["simulation"]["seed_search"]["acceptance_thresholds"]
        thresholds["first_split_seconds"] = [0.375, 0.875]
        thresholds["payoff_seconds"] = [17.5, 22.5]
        spec["export"]["duration_seconds_range"] = [16.5, 27.5]
        spec["user_overrides"]["blade_angular_speed_multiplier"] = 4.0
        spec["user_overrides"]["request"] = "User explicitly requested rerunning each variation with sword speed increased to 4x base speed."
        spec["changed_rule_numbers"]["blade_angular_speed_rad_per_s"] = 5.8
        spec["single_variable"] = f"{spec.get('single_variable') or source_id} at 4x sword speed"
        output = ROOT / "specs" / "approved" / f"{video_id}.json"
        output.write_text(json.dumps(spec, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(output.relative_to(ROOT))


if __name__ == "__main__":
    main()
