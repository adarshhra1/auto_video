#!/usr/bin/env python3
"""Create doubled sword-speed copies of the four completed variations."""
from __future__ import annotations

import copy
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parent
SOURCES = (
    "astrolabe-pulse-tempo-003",
    "astrolabe-high-lift-003",
    "astrolabe-wide-scatter-003",
    "astrolabe-gentle-chirp-004",
)
DESIGN_RUN = "runs/2026-12-22_astrolabe-reliquary-001"


def main() -> None:
    for source_id in SOURCES:
        source_path = ROOT / "specs" / "approved" / f"{source_id}.json"
        spec = copy.deepcopy(json.loads(source_path.read_text(encoding="utf-8")))
        video_id = f"{source_id}-2x"
        spec["video_id"] = video_id
        spec["title"] = f"{spec['title']} — Double Sword Speed"
        spec["concept_one_line"] += " The sword rotates at twice the established angular speed."
        spec["mover"] += " Sword angular speed is doubled to 2.9 rad/s."
        spec["duration_seconds"] = 24
        spec["output_name"] = f"{video_id}.mp4"
        spec["visual_design"]["design_sheet_path"] = f"{DESIGN_RUN}/previews/design/visual_design_sheet.md"
        spec["visual_design"]["prototype_paths"] = [
            f"{DESIGN_RUN}/previews/design/opening_scene.png",
            f"{DESIGN_RUN}/previews/design/asset_sheet.png",
            f"{DESIGN_RUN}/previews/design/representative_composition.png",
        ]
        spec["simulation"]["sensors"][0]["angular_speed_rad_per_s"] = 2.9
        spec["simulation"]["seed_search"]["acceptance_thresholds"]["first_split_seconds"] = [0.75, 1.75]
        spec["simulation"]["seed_search"]["acceptance_thresholds"]["payoff_seconds"] = [17.5, 22.5]
        spec["export"]["duration_seconds_range"] = [16.5, 27.5]
        spec["user_overrides"] = {
            "authorized": True,
            "request": "User explicitly requested rerunning each successful variation with sword speed increased by 2x.",
            "base_video_id": source_id,
            "blade_angular_speed_multiplier": 2.0,
            "split_bounce_multiplier": float(spec["user_overrides"]["split_bounce_multiplier"]),
        }
        spec["changed_rule_numbers"]["blade_angular_speed_rad_per_s"] = 2.9
        spec["single_variable"] = f"{spec.get('single_variable') or source_id} with sword speed doubled"
        output = ROOT / "specs" / "approved" / f"{video_id}.json"
        output.write_text(json.dumps(spec, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(output.relative_to(ROOT))


if __name__ == "__main__":
    main()
