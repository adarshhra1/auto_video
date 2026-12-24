#!/usr/bin/env python3
"""Generate designed previews for a registered impact-mover asset.

Writes the four established prototype images into ``--out-dir``:
``opening_scene.png`` (one bead, machine at rest),
``representative_composition.png`` (dense chamber, machine mid-action),
``hero_asset.png`` (machine striking with an impact burst) and
``asset_sheet.png`` (full frame, mover close-up and palette orbs).
No text is drawn in any preview.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent


def movers_for(kind: str, action: bool) -> list[dict]:
    if kind == "side_press":
        x = 368 if action else 300
        return [{"id": "press_left", "x": x, "y": 960, "angle": 0},
                {"id": "press_right", "x": 1080 - x, "y": 960, "angle": 0}]
    if kind == "bottom_hammer":
        return [{"id": "hammer", "x": 540, "y": 1246 if action else 1368, "angle": 0}]
    if kind == "spring_plunger":
        return [{"id": "plunger", "x": 540, "y": 1306 if action else 1380, "angle": 0}]
    angle = 2.35 if action else -0.9
    return [{"id": "orbit_cutter", "x": 540, "y": 960, "angle": angle}]


def contact_for(kind: str) -> tuple[float, float]:
    return {"bottom_hammer": (540, 1204), "side_press": (540, 960),
            "spring_plunger": (540, 1124)}.get(
                kind, (540 + 320 * math.cos(2.35), 960 + 320 * math.sin(2.35)))


def spiral(count: int) -> list[dict]:
    entities = [{"id": "e0", "generation": 0, "radius": 15, "x": 540, "y": 884}]
    for index in range(1, count):
        angle = index * 2.39996
        radius = 52 + (index % 10) * 36
        entities.append({
            "id": f"e{index}", "generation": index % 5, "radius": 15,
            "x": 540 + radius * math.cos(angle), "y": 960 + radius * math.sin(angle),
            "vx": -430 * math.sin(angle), "vy": 430 * math.cos(angle),
        })
    return entities


def hero_balls(kind: str) -> list[dict]:
    cx, cy = contact_for(kind)
    entities = []
    for index in range(30):
        angle = index * 2.39996
        radius = 46 + (index % 6) * 42
        x = cx + radius * math.cos(angle)
        y = cy + radius * math.sin(angle) * 0.8
        dist = math.hypot(x - 540, y - 960)
        if dist > 425:
            x = 540 + (x - 540) * 425 / dist
            y = 960 + (y - 960) * 425 / dist
        entities.append({"id": f"h{index}", "generation": index % 5, "radius": 16,
                         "x": x, "y": y,
                         "vx": 520 * math.cos(angle), "vy": 520 * math.sin(angle)})
    entities += spiral(46)[1:]
    return entities


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-dir", type=Path, default=Path("prototypes"))
    args = parser.parse_args()
    asset_dir = Path.cwd()
    sys.path.insert(0, str(asset_dir))
    meta = json.loads((asset_dir / "asset.json").read_text())
    kind = meta["physics_binding"]["mover_defaults"]["kind"]
    spec = {
        "background": meta["background"],
        "palette": meta["palette"],
        "simulation": {"mover": meta["physics_binding"]["mover_defaults"]},
    }
    from theme import Theme
    cx, cy = contact_for(kind)
    theme = Theme(spec, meta, [{"type": "split", "time_s": 0.0, "x": cx, "y": cy}])
    out = args.out_dir
    out.mkdir(parents=True, exist_ok=True)

    def render(path: Path, entities: list[dict], action: bool, when: float) -> Image.Image:
        image = Image.new("RGB", (1080, 1920), meta["background"])
        theme.draw_frame(image, {"time_s": when, "entities": entities,
                                 "movers": movers_for(kind, action)})
        image.save(path)
        return image

    render(out / "opening_scene.png", spiral(1), action=False, when=1.4)
    render(out / "representative_composition.png", spiral(320), action=True, when=0.07)
    hero = render(out / "hero_asset.png", hero_balls(kind), action=True, when=0.06)

    # Asset sheet: full frame | mover close-up over palette orbs.
    sheet = Image.new("RGB", (1080, 720), meta["background"])
    sheet.paste(hero.resize((405, 720), Image.Resampling.LANCZOS), (0, 0))
    crop_boxes = {
        "bottom_hammer": (190, 1030, 890, 1730),
        "side_press": (40, 610, 1040, 1310),
        "spring_plunger": (240, 930, 840, 1730),
        "orbit_cutter": (40, 700, 740, 1400),
    }
    crop = hero.crop(crop_boxes.get(kind, (190, 610, 890, 1310)))
    crop = crop.resize((640, 470), Image.Resampling.LANCZOS)
    sheet.paste(crop, (425, 18))
    draw = ImageDraw.Draw(sheet, "RGBA")
    draw.rounded_rectangle((425, 18, 1065, 488), radius=18,
                           outline=(255, 255, 255, 70), width=2)
    for index, color in enumerate(meta["palette"]):
        x = 470 + index * 122
        y = 560
        draw.ellipse((x - 46, y - 40, x + 52, y + 58), fill=(0, 0, 0, 110))
        draw.ellipse((x - 48, y - 48, x + 48, y + 48), fill=color)
        draw.ellipse((x - 30, y - 36, x - 4, y - 10), fill=(255, 252, 240, 235))
        draw.arc((x - 48, y - 48, x + 48, y + 48), 25, 130,
                 fill=(255, 255, 255, 120), width=4)
    sheet.save(out / "asset_sheet.png")


if __name__ == "__main__":
    main()
