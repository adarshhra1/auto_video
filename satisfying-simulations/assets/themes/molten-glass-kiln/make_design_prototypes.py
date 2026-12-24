#!/usr/bin/env python3
"""Generate design prototypes for the Molten Glass Kiln asset.

Writes opening_scene.png, representative_composition.png, asset_sheet.png
and hero_asset.png (enlarged radial cutter for covers).  No text is rendered
in any prototype.  Accepts --spec/--theme/--out-dir; standalone fallback
uses asset.json palette/background and default sensor/chamber geometry.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import math
from pathlib import Path

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent


def load_theme(theme_path: Path, spec: dict):
    module_spec = importlib.util.spec_from_file_location(
        "molten_glass_theme", theme_path)
    assert module_spec and module_spec.loader
    module = importlib.util.module_from_spec(module_spec)
    module_spec.loader.exec_module(module)
    return module.Theme(spec, {"seed": 1}, [])


def load_spec(spec_arg: Path | None) -> dict:
    if spec_arg is not None and spec_arg.is_file():
        return json.loads(spec_arg.read_text(encoding="utf-8"))
    metadata = json.loads((HERE / "asset.json").read_text(encoding="utf-8"))
    return {
        "background": metadata["background"],
        "palette": metadata["palette"],
        "simulation": {
            "sensors": [{"id": "blade", "inner_radius_px": 40,
                         "outer_radius_px": 460}],
            "colliders": [{"id": "chamber", "inner_radius_px": 460}],
        },
    }


def entity(index: int, x: float, y: float, generation: int,
           vx: float = 0.0, vy: float = 0.0) -> dict:
    return {"id": f"e{index}", "generation": generation, "radius": 15.0,
            "x": round(x, 3), "y": round(y, 3), "vx": vx, "vy": vy,
            "angle": 0.0}


def render(theme, destination: Path, frame: dict) -> None:
    image = Image.new("RGB", (1080, 1920), (8, 11, 15))
    theme.draw_frame(image, frame)
    image.save(destination)


def opening_frame() -> dict:
    return {"time_s": 0.0, "blade_angle": -math.pi / 2,
            "entities": [entity(0, 540, 960, 0)]}


def representative_frame() -> dict:
    entities, index = [], 0
    spacing, row_height = 33.0, 33.0 * 0.8660254
    blade_angle = 0.7
    bx, by = math.cos(blade_angle), math.sin(blade_angle)
    for row in range(-13, 14):
        for col in range(-13, 14):
            x_off = (col + (0.5 if row % 2 else 0.0)) * spacing
            y_off = row * row_height
            if math.hypot(x_off, y_off) > 421.0:
                continue
            along = x_off * bx + y_off * by
            perp = abs(-x_off * by + y_off * bx)
            if 60.0 < along < 430.0 and perp < 26.0:
                continue
            dist = math.hypot(x_off, y_off) or 1.0
            speed = 270.0 * dist / 421.0
            entities.append(entity(
                index, 540 + x_off, 960 + y_off,
                abs(int((row * 3 + col * 2) % 5)),
                vx=-y_off / dist * speed, vy=x_off / dist * speed))
            index += 1
    return {"time_s": 30.0, "blade_angle": blade_angle,
            "entities": entities}


def asset_sheet(theme, path: Path) -> None:
    """Text-free visual sheet: palette, marbles, cutter, kiln, burst kit."""
    theme._ensure_prepared(1080, 1920)
    sheet = theme.background.copy().convert("RGBA")
    draw = ImageDraw.Draw(sheet, "RGBA")
    draw.rounded_rectangle([48, 48, 1032, 1872], radius=36,
                           fill=(10, 9, 9, 172), outline=(150, 128, 110, 120),
                           width=2)
    palette = [(8, 11, 15), *theme.colors]
    for i, rgb in enumerate(palette):
        x = 84 + i * 158
        draw.rounded_rectangle([x, 96, x + 132, 216], radius=18, fill=rgb,
                               outline=(210, 196, 182, 160), width=2)
    for i, sprite in enumerate(theme.ball_sprites):
        big = sprite.resize((210, 210), Image.Resampling.LANCZOS)
        sheet.alpha_composite(big, (168 + i * 186 - 105, 300))
    draw.rounded_rectangle([84, 580, 700, 1196], radius=24,
                           fill=(14, 12, 12, 220),
                           outline=(150, 128, 110, 140), width=2)
    src = theme.cutter_sprite
    crop = src.crop((src.width // 2 - 110, src.height // 2 - 190,
                     src.width, src.height // 2 + 190))
    cutter = crop.resize((616, int(616 * crop.height / crop.width)),
                         Image.Resampling.LANCZOS)
    sheet.alpha_composite(cutter, (84, 580 + (616 - cutter.height) // 2))
    draw.rounded_rectangle([736, 580, 996, 840], radius=24,
                           fill=(8, 11, 15, 220),
                           outline=(150, 128, 110, 140), width=2)
    chamber = Image.new("RGBA", (1080, 1080), (0, 0, 0, 0))
    chamber.paste(theme.background.crop((0, 420, 1080, 1500)), (0, 0))
    chamber.alpha_composite(theme.chamber_overlay.resize(
        (1080, theme.chamber_overlay.height), Image.Resampling.LANCZOS),
        (0, theme.chamber_top_px - 420))
    sheet.alpha_composite(chamber.resize((260, 260), Image.Resampling.LANCZOS),
                          (736, 580))
    for i, shard in enumerate(theme.shard_sprites):
        big = shard.resize((150, 150), Image.Resampling.LANCZOS)
        sheet.alpha_composite(big, (712 + (i % 2) * 140, 880 + (i // 2) * 150))
    ring = theme.shock_sprite.resize((330, 330), Image.Resampling.LANCZOS)
    sheet.alpha_composite(ring, (110, 1300))
    flash = theme.flash_sprite.resize((300, 300), Image.Resampling.LANCZOS)
    sheet.alpha_composite(flash, (470, 1315))
    for i, sprite in enumerate(theme.ball_sprites):
        big = sprite.resize((120, 120), Image.Resampling.LANCZOS)
        sheet.alpha_composite(big, (790 + (i % 2) * 110, 1260 + (i // 2) * 120))
    for i in range(24):
        sprite = theme.ball_sprites[i % len(theme.ball_sprites)]
        sheet.alpha_composite(sprite, (96 + i * 38, 1740))
    sheet.convert("RGB").save(path)


def hero_asset(theme, path: Path) -> None:
    """Enlarged radial cutter hero render for covers/thumbnails."""
    theme._ensure_prepared(1080, 1920)
    canvas = theme.background.convert("RGBA").copy()
    size = int(theme.cutter_sprite.width * 2.05)
    cutter = theme.cutter_sprite.resize((size, size),
                                        Image.Resampling.LANCZOS)
    rotated = cutter.rotate(52, expand=True, resample=Image.Resampling.BICUBIC)
    canvas.alpha_composite(rotated, ((canvas.width - rotated.width) // 2 - 40,
                                     (canvas.height - rotated.height) // 2 + 110))
    for i, (x, y, s) in enumerate(((215, 430, 155), (865, 570, 125),
                                   (795, 1390, 175), (245, 1510, 115),
                                   (545, 1630, 95))):
        sprite = theme.ball_sprites[i % len(theme.ball_sprites)].resize(
            (s, s), Image.Resampling.LANCZOS)
        canvas.alpha_composite(sprite, (x - s // 2, y - s // 2))
    canvas.convert("RGB").save(path)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", type=Path, default=HERE / "prototypes")
    parser.add_argument("--spec", type=Path, default=None)
    parser.add_argument("--theme", type=Path, default=HERE / "theme.py")
    args = parser.parse_args()
    args.out_dir.mkdir(parents=True, exist_ok=True)
    theme = load_theme(args.theme.resolve(), load_spec(args.spec))
    render(theme, args.out_dir / "opening_scene.png", opening_frame())
    frame = representative_frame()
    render(theme, args.out_dir / "representative_composition.png", frame)
    asset_sheet(theme, args.out_dir / "asset_sheet.png")
    hero_asset(theme, args.out_dir / "hero_asset.png")
    print(json.dumps({
        "design_dir": str(args.out_dir),
        "representative_entities": len(frame["entities"]),
    }, indent=2))


if __name__ == "__main__":
    main()
