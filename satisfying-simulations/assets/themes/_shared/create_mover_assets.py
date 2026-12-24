#!/usr/bin/env python3
"""Create the four mechanic-bound format-A impact mover asset packages.

Each package is a designed machine (forge hammer, hydraulic side press,
spring plunger, orbiting saw) rendered by the shared ``mover_theme.py``;
the copies in each theme folder are byte-identical to the shared files.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent
THEMES = ROOT.parent
PALETTE = ["#FFE0AD", "#FF9742", "#37DCC7", "#F15B4C", "#A37EFF"]

ASSETS = [
    ("bottom-hammer", "Bottom Hammer", "bottom_hammer",
     "A riveted forge hammer with a glowing strike plate, chrome piston and "
     "hazard-striped floor housing strikes upward from the chamber floor.",
     160, 0.7,
     "Charcoal anvil steel, molten orange working light, amber jewel, ember "
     "particles and a warm radial glow behind the segmented chamber wall."),
    ("side-press", "Side Press", "side_press",
     "Two hydraulic ram plates on chrome piston rods close from wall-mounted "
     "cylinder barrels, gauges reading the squeeze, and split balls on contact.",
     450, 0.6,
     "Gunmetal and cyan hydraulic light, blueprint grid backdrop, finned "
     "barrels, pressure gauges, hoses and glowing contact faces."),
    ("spring-plunger", "Spring Plunger", "spring_plunger",
     "A mushroom-headed plunger on a shaded violet coil spring cycles upward "
     "from a ringed pedestal and splits balls it meets.",
     240, 0.6,
     "Violet and magenta energy light, dotted orbit-ring backdrop, chrome "
     "guide rod, pulsing energy rings and a glowing contact rim."),
    ("orbiting-cutter", "Orbiting Cutter", "orbit_cutter",
     "A toothed saw disc on a truss arm orbits the chamber centre hub, its "
     "hot rim ending exactly at the sensor tip, crossing balls on a "
     "repeatable path.",
     180, 0.55,
     "Electric blue working light, radial spoke backdrop, dashed orbit "
     "track, motion arc trail, rim sparks and a jewelled centre hub."),
]


def design_sheet(name: str, kind: str, description: str, materials: str) -> str:
    return f'''# {name} — Physics and Visual Design

## Viewer experience

{description} One initial glass bead grows through contact-triggered splits inside a segmented, bracketed machine chamber, then the measured fill threshold blows the wall outward in a shard-and-shock-ring burst. The machine, chamber and beads carry distinct materials, glow, shadows and depth at phone size; no text is drawn.

## Main object

The {name.lower()} is the visible interpretation of `simulation.mover`. Its position is taken from each baked mover transform; the renderer never invents motion and never moves a contact surface. The mover silhouette stays inside the original envelope (hammer head 300x64, press plate 56x300 with wedge tip 38px from centre, plunger cap/spring envelope, cutter arm 320px with the disc rim at the tip), and the chamber wall stays at radius 460 around (540, 960). Balls are drawn in front of the mover so contact remains readable; the chamber rim is drawn last so balls read as contained.

## Materials and palette

{materials} Background `#080B0F`; generation-coded glossy glass beads `{', '.join(PALETTE)}` with specular highlights, fresnel rim light, halos and speed trails. Chamber: segmented machined wall, bracket plates, rivets, dial ticks, glass highlight sweep and inner shadow.

## Detail scaling

`visual_design.asset_detail` scales the design without touching geometry: `rivet_count`, `bracket_plates`, `dial_ticks`, `wall_segment_count`, `shard_count`, `blade_glow` (mover glow), `orb_halo`, `bronze_tint` (metal tint), `blade_jewel_color` and `shock_color`. Defaults are rich; extremes stay readable.

## Physics binding

- Format: A, Pymunk 7, sensor-only mover.
- Mechanic: `{kind}`.
- Sensor id: `blade`; accepted contact event: `blade_contact_begin`.
- Mover settings are stored in `simulation.mover`; baked transforms drive artwork.
- The mover does not push balls. Contact only queues a split after the physics step.
- Chamber collision, split impulse, cooldown, burst threshold and audio remain in the JSON spec.
- Split/contact events with positions render as impact spark rings; the burst event renders the exploding wall, shards and shock rings.

## Preview checklist

Opening hook, dense representative composition, hero striking pose and asset sheet (full frame, mover close-up, palette orbs) are generated locally by the asset prototype script.
'''


def main() -> None:
    theme_source = ROOT / "mover_theme.py"
    prototype_source = ROOT / "make_mover_prototypes.py"
    for asset_id, name, kind, description, stroke, frequency, materials in ASSETS:
        asset_dir = THEMES / asset_id
        prototypes = asset_dir / "prototypes"
        prototypes.mkdir(parents=True, exist_ok=True)
        shutil.copy2(theme_source, asset_dir / "theme.py")
        shutil.copy2(prototype_source, asset_dir / "make_design_prototypes.py")
        binding = {
            "format": "A", "mechanic": kind, "sensor_id": "blade",
            "geometry_source": "simulation.mover",
            "split_event": "mover_contact_begin",
            "mover_defaults": {"kind": kind, "stroke_px": stroke,
                               "frequency_hz": frequency,
                               "base_frequency_hz": frequency},
        }
        metadata = {
            "asset_id": asset_id, "name": name, "version": "2.0.0",
            "status": "draft", "description": description,
            "theme_module": f"assets/themes/{asset_id}/theme.py",
            "design_sheet": f"assets/themes/{asset_id}/design_sheet.md",
            "prototype_generator": f"assets/themes/{asset_id}/make_design_prototypes.py",
            "prototypes": [f"assets/themes/{asset_id}/prototypes/{file}"
                           for file in ("opening_scene.png", "asset_sheet.png",
                                        "representative_composition.png")],
            "main_asset": name.lower(), "main_asset_image": "prototypes/hero_asset.png",
            "physics_binding": binding, "default_spec": None, "source_run": None,
            "palette": PALETTE, "background": "#080B0F",
            "generation_colors": PALETTE,
            "tags": [kind.replace("_", "-"), "format-A", "impact-splitter", "rich-render"],
            "notes": "Designed machine renderer; the visible mover uses baked "
                     "positions from the matching Pymunk sensor configuration "
                     "and stays inside the original sensor envelope.",
        }
        (asset_dir / "asset.json").write_text(json.dumps(metadata, indent=2) + "\n")
        (asset_dir / "design_sheet.md").write_text(
            design_sheet(name, kind, description, materials))
        subprocess.run([str(Path(__file__).resolve().parents[4] / ".venv/bin/python"),
                        str(asset_dir / "make_design_prototypes.py"),
                        "--out-dir", str(prototypes)], cwd=asset_dir, check=True)


if __name__ == "__main__":
    main()
