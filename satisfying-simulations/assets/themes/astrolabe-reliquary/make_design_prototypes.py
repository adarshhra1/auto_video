#!/usr/bin/env python3
"""Generate Gate 1-2 design prototypes for the astrolabe-reliquary asset.

Works both from the canonical asset library directory and from a run's copied
``previews/design/`` directory. Examples:

  # from the asset directory (writes prototypes/*.png)
  ../../../../.venv/bin/python assets/themes/astrolabe-reliquary/make_design_prototypes.py

  # from a run's design copy (writes beside the script)
  ../../../../.venv/bin/python runs/<run>/previews/design/make_design_prototypes.py

  # explicit spec/theme/output
  ../.venv/bin/python assets/themes/astrolabe-reliquary/make_design_prototypes.py \
      --spec specs/approved/astrolabe-reliquary-001.json \
      --out-dir assets/themes/astrolabe-reliquary/prototypes
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
SSE_ROOT = HERE.parents[2] if HERE.parent.name == "astrolabe-reliquary" else HERE.parents[3]
if not (SSE_ROOT / "specs").is_dir():
    # Fallback for arbitrary layouts: walk up until specs/templates is found.
    for parent in HERE.parents:
        if (parent / "specs" / "templates").is_dir():
            SSE_ROOT = parent
            break


def _default_theme_path() -> Path:
    candidates = [HERE / "theme.py", HERE.parents[1] / "theme.py"]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return candidates[0]


def _default_out_dir() -> Path:
    if (HERE / "asset.json").is_file() or (HERE / "prototypes").is_dir():
        return HERE / "prototypes"
    return HERE


def _default_spec_path() -> Path:
    asset_json = HERE / "asset.json"
    if asset_json.is_file():
        meta = json.loads(asset_json.read_text(encoding="utf-8"))
        default_spec = meta.get("default_spec")
        if default_spec:
            candidate = SSE_ROOT / default_spec
            if candidate.is_file():
                return candidate
    return SSE_ROOT / "specs" / "approved" / "astrolabe-reliquary-001.json"


def _asset_title() -> str:
    asset_json = HERE / "asset.json"
    if asset_json.is_file():
        meta = json.loads(asset_json.read_text(encoding="utf-8"))
        if meta.get("name"):
            return str(meta["name"]).upper()
    return "THE ASTROLABE RELIQUARY"


def load_theme_module(theme_path: Path):
    spec = importlib.util.spec_from_file_location("asset_theme", theme_path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def font(size: int):
    for path in (
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
    ):
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def opening_scene(module, spec, design_dir: Path):
    theme = module.Theme(spec, {"seed": 1}, [])
    image = Image.new("RGB", (1080, 1920), (7, 9, 13))
    frame = {
        "frame_index": 0,
        "time_s": 0.0,
        "state": "running",
        "entity_count": 1,
        "fill_ratio": 0.001063,
        "blade_angle": -math.pi / 2.0,
        "entities": [
            {
                "id": "e0",
                "generation": 0,
                "radius": 15.0,
                "x": 540.0,
                "y": 960.0,
                "vx": 0.0,
                "vy": 0.0,
                "angle": 0.0,
            }
        ],
    }
    theme.draw_frame(image, frame)
    out = design_dir / "opening_scene.png"
    image.save(out)
    return theme


def representative_composition(module, spec, design_dir: Path):
    theme = module.Theme(spec, {"seed": 1}, [])
    entities = []
    spacing = 33.0
    row_height = spacing * 0.8660254
    center = (540.0, 960.0)
    max_radius = 421.0
    index = 0
    for row in range(-13, 14):
        y_offset = row * row_height
        for col in range(-13, 14):
            x_offset = (col + (0.5 if row % 2 else 0.0)) * spacing
            x = center[0] + x_offset
            y = center[1] + y_offset
            dist = math.hypot(x_offset, y_offset)
            if dist > max_radius:
                continue
            # Leave a readable sweep of blade-negative space near the right edge.
            blade_angle = -0.62
            bx = math.cos(blade_angle)
            by = math.sin(blade_angle)
            along = x_offset * bx + y_offset * by
            perp = abs(-x_offset * by + y_offset * bx)
            if 60.0 < along < 430.0 and perp < 24.0:
                continue
            generation = int((row * 2 + col * 3) % 5)
            entities.append({
                "id": f"s{index}",
                "generation": abs(generation),
                "radius": 15.0,
                "x": round(x, 3),
                "y": round(y, 3),
                "vx": 0.0,
                "vy": 0.0,
                "angle": 0.0,
            })
            index += 1
    frame = {
        "frame_index": 900,
        "time_s": 30.0,
        "state": "running",
        "entity_count": len(entities),
        "fill_ratio": round(len(entities) * 225.0 / (460.0 ** 2), 4),
        "blade_angle": -0.62,
        "entities": entities,
    }
    image = Image.new("RGB", (1080, 1920), (7, 9, 13))
    theme.draw_frame(image, frame)
    out = design_dir / "representative_composition.png"
    image.save(out)
    return len(entities)


def asset_sheet(module, spec, theme, design_dir: Path):
    theme._ensure_prepared(1080, 1920)
    sheet = Image.new("RGB", (1080, 1920), (7, 9, 13))
    draw = ImageDraw.Draw(sheet)
    draw.text((64, 54), f"{_asset_title()} — ASSET SHEET", fill=(247, 232, 195), font=font(38))
    draw.text(
        (64, 108),
        "Original local PIL artwork / 5 alchemical glass bead generations / rest state",
        fill=(98, 216, 207),
        font=font(22),
    )

    # Palette band.
    palette = [
        ("INK", "#07090D"),
        ("IVORY", "#F7E8C3"),
        ("BRONZE", "#E0A84C"),
        ("TEAL", "#62D8CF"),
        ("CORAL", "#FF7A59"),
        ("AMETHYST", "#9A86F5"),
    ]
    for i, (name, hex_value) in enumerate(palette):
        x = 64 + i * 164
        rgb = tuple(int(hex_value[j:j + 2], 16) for j in (1, 3, 5))
        draw.rounded_rectangle([x, 164, x + 140, 268], radius=12, fill=rgb, outline=(70, 76, 82), width=2)
        draw.text((x, 280), name, fill=(230, 226, 214), font=font(20))
        draw.text((x, 306), hex_value, fill=(150, 156, 164), font=font(16))

    # Bead generations at 3x sprite size.
    draw.text((64, 376), "EMBER-GLASS BEAD SPRITES  ·  generation 0 → 4  ·  collision radius 15 px", fill=(247, 232, 195), font=font(22))
    for i, sprite in enumerate(theme.orb_sprites):
        big = sprite.resize((192, 192), Image.Resampling.LANCZOS)
        cx = 132 + i * 204
        cy = 520
        sheet.paste(big, (cx - 96, cy - 96), big)
        draw.text((cx - 56, cy + 104), f"gen {i}", fill=(230, 226, 214), font=font(22))

    # Blade panel.
    draw.text((64, 704), "CEREMONIAL SENSOR BLADE  ·  40 → 460 px", fill=(247, 232, 195), font=font(22))
    blade_panel = Image.new("RGB", (620, 620), (11, 15, 20))
    blade_art = theme.blade_sprite.resize((620, 620), Image.Resampling.LANCZOS)
    blade_panel.paste(blade_art, (0, 0), blade_art)
    sheet.paste(blade_panel, (64, 748))
    draw.rectangle([64, 748, 684, 1368], outline=(62, 70, 78), width=2)

    # Chamber crop panel.
    draw.text((716, 704), "ARMILLARY CHAMBER", fill=(247, 232, 195), font=font(22))
    chamber_panel = Image.new("RGB", (300, 360), (7, 9, 13))
    chamber_crop = theme.background.crop((0, 420, 1080, 1500)).resize((300, 300), Image.Resampling.LANCZOS)
    chamber_panel.paste(chamber_crop, (0, 0))
    overlay = theme.chamber_overlay.resize((300, 300), Image.Resampling.LANCZOS)
    chamber_panel.paste(overlay, (0, 0), overlay)
    draw.rectangle([716, 748, 1016, 1048], outline=(62, 70, 78), width=2)
    sheet.paste(chamber_panel, (716, 748))

    draw.text((716, 1090), "160 BRONZE SHARDS", fill=(247, 232, 195), font=font(22))
    for i, shard in enumerate(theme.shard_sprites):
        big = shard.resize((128, 128), Image.Resampling.LANCZOS)
        x = 716 + i * 74 - 16
        y = 1136
        sheet.paste(big, (x, y), big)

    # Shock ring sprite.
    draw.text((64, 1420), "BURST SHOCK RING (post-burst only)", fill=(247, 232, 195), font=font(22))
    ring = theme.shock_sprite.resize((280, 280), Image.Resampling.LANCZOS)
    sheet.paste(ring, (64, 1464), ring)
    draw.text(
        (390, 1480),
        "Shards + shock ring appear only after\nthe baked burst event. Walls and blade\nare absent in post_burst frames.",
        fill=(186, 192, 198),
        font=font(22),
        spacing=10,
    )
    draw.text(
        (390, 1640),
        "No text overlays in video. No external\nassets. No stock or AI imagery.",
        fill=(98, 216, 207),
        font=font(22),
        spacing=10,
    )

    out = design_dir / "asset_sheet.png"
    sheet.save(out)
    return out


def hero_asset(module, spec, theme, design_dir: Path):
    """Render the enlarged main-asset hero image used for covers/thumbnails."""
    theme._ensure_prepared(1080, 1920)
    canvas = theme.background.convert("RGBA").copy()
    scale = 2.2
    size = int(940 * scale)
    blade = theme.blade_sprite.resize((size, size), Image.Resampling.LANCZOS)
    rotated = blade.rotate(58, expand=True, resample=Image.Resampling.BICUBIC)
    x = (canvas.width - rotated.width) // 2 - 80
    y = (canvas.height - rotated.height) // 2 + 160
    canvas.alpha_composite(rotated, (x, y))
    out = design_dir / "hero_asset.png"
    canvas.convert("RGB").save(out)
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--spec", type=Path, default=None, help="Spec JSON for palette/theme context")
    parser.add_argument("--theme", type=Path, default=None, help="Path to the asset theme.py")
    parser.add_argument("--out-dir", type=Path, default=None, help="Directory for the 3 prototype PNGs")
    args = parser.parse_args()

    theme_path = (args.theme or _default_theme_path()).resolve()
    spec_path = (args.spec or _default_spec_path()).resolve()
    out_dir = (args.out_dir or _default_out_dir()).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    module = load_theme_module(theme_path)
    theme = opening_scene(module, spec, out_dir)
    count = representative_composition(module, spec, out_dir)
    sheet_path = asset_sheet(module, spec, theme, out_dir)
    hero_path = hero_asset(module, spec, theme, out_dir)
    print(json.dumps({
        "theme": str(theme_path),
        "spec": str(spec_path),
        "design_dir": str(out_dir),
        "representative_entities": count,
        "asset_sheet": str(sheet_path),
        "hero_asset": str(hero_path),
    }, indent=2))


if __name__ == "__main__":
    main()
