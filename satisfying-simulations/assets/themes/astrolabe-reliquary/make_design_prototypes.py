#!/usr/bin/env python3
"""Generate design prototypes for the astrolabe-reliquary asset.

Writes opening_scene.png, representative_composition.png, asset_sheet.png
and hero_asset.png (enlarged main asset for covers).  No text is rendered
in any prototype.  Works standalone from asset.json when the default spec
is absent, and accepts explicit --spec/--theme/--out-dir overrides.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import math
from pathlib import Path

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
SSE_ROOT = HERE.parents[2] if HERE.parent.name == "themes" else HERE
for _parent in HERE.parents:
    if (_parent / "specs" / "templates").is_dir():
        SSE_ROOT = _parent
        break


def _default_theme_path() -> Path:
    for candidate in (HERE / "theme.py", HERE.parents[1] / "theme.py"):
        if candidate.is_file():
            return candidate
    return HERE / "theme.py"


def _default_out_dir() -> Path:
    return HERE / "prototypes" if (HERE / "asset.json").is_file() else HERE


def _load_spec(spec_arg: Path | None) -> dict:
    candidates = []
    if spec_arg is not None:
        candidates.append(spec_arg)
    asset_json = HERE / "asset.json"
    meta = {}
    if asset_json.is_file():
        meta = json.loads(asset_json.read_text(encoding="utf-8"))
        if meta.get("default_spec"):
            candidates.append(SSE_ROOT / meta["default_spec"])
    candidates.append(SSE_ROOT / "specs" / "approved"
                      / "astrolabe-reliquary-001.json")
    for candidate in candidates:
        if candidate.is_file():
            return json.loads(candidate.read_text(encoding="utf-8"))
    # Standalone fallback from asset metadata.
    return {"background": meta.get("background", "#000000"),
            "palette": meta.get("palette", [])}


def load_theme_module(theme_path: Path):
    spec = importlib.util.spec_from_file_location("asset_theme", theme_path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _entity(index: int, x: float, y: float, generation: int,
            vx: float = 0.0, vy: float = 0.0) -> dict:
    return {"id": f"e{index}", "generation": generation, "radius": 15.0,
            "x": round(x, 3), "y": round(y, 3), "vx": vx, "vy": vy,
            "angle": 0.0}


def opening_scene(module, spec, design_dir: Path):
    theme = module.Theme(spec, {"seed": 1}, [])
    image = Image.new("RGB", (1080, 1920), (0, 0, 0))
    theme.draw_frame(image, {
        "frame_index": 0, "time_s": 0.0, "state": "running",
        "entity_count": 1, "fill_ratio": 0.001063,
        "blade_angle": -math.pi / 2.0,
        "entities": [_entity(0, 540.0, 960.0, 0)],
    })
    image.save(design_dir / "opening_scene.png")
    return theme


def representative_composition(module, spec, design_dir: Path):
    theme = module.Theme(spec, {"seed": 1}, [])
    entities, index = [], 0
    spacing, row_height = 33.0, 33.0 * 0.8660254
    blade_angle = -0.62
    bx, by = math.cos(blade_angle), math.sin(blade_angle)
    for row in range(-13, 14):
        for col in range(-13, 14):
            x_off = (col + (0.5 if row % 2 else 0.0)) * spacing
            y_off = row * row_height
            if math.hypot(x_off, y_off) > 421.0:
                continue
            along = x_off * bx + y_off * by
            perp = abs(-x_off * by + y_off * bx)
            if 60.0 < along < 430.0 and perp < 24.0:
                continue
            dist = math.hypot(x_off, y_off)
            # Stage colour bands: generation rises with distance, so the
            # deterministic spectrum reads as concentric stages.
            entities.append(_entity(
                index, 540.0 + x_off, 960.0 + y_off,
                int(dist // 58.0) % 12))
            index += 1
    image = Image.new("RGB", (1080, 1920), (0, 0, 0))
    theme.draw_frame(image, {
        "frame_index": 900, "time_s": 30.0, "state": "running",
        "entity_count": len(entities),
        "fill_ratio": round(len(entities) * 225.0 / (460.0 ** 2), 4),
        "blade_angle": blade_angle, "entities": entities,
    })
    image.save(design_dir / "representative_composition.png")
    return len(entities)


def asset_sheet(module, spec, theme, design_dir: Path):
    """Text-free visual sheet: palette, beads, blade, chamber, burst kit."""
    theme._ensure_prepared(1080, 1920)
    sheet = theme.background.copy().convert("RGBA")
    draw = ImageDraw.Draw(sheet, "RGBA")
    draw.rounded_rectangle([48, 48, 1032, 1872], radius=36,
                           fill=(0, 0, 0, 255), outline=(90, 90, 90, 160),
                           width=2)
    palette = list(theme.gen_colors)
    for i, rgb in enumerate(palette):
        x = 84 + i * 76
        draw.rounded_rectangle([x, 96, x + 62, 176], radius=12, fill=rgb,
                               outline=(160, 160, 160, 160), width=2)
    for i, sprite in enumerate(theme.orb_sprites):
        big = sprite.resize((120, 120), Image.Resampling.LANCZOS)
        cx = 128 + i * 76
        sheet.alpha_composite(big, (cx - 60, 250))
    # Blade panel.
    draw.rounded_rectangle([84, 580, 700, 1196], radius=24,
                           fill=(0, 0, 0, 255), outline=(90, 90, 90, 160),
                           width=2)
    src = theme.blade_sprite
    crop = src.crop((src.width // 2 - 90, src.height // 2 - 190,
                     src.width, src.height // 2 + 190))
    blade = crop.resize((616, int(616 * crop.height / crop.width)),
                        Image.Resampling.LANCZOS)
    sheet.alpha_composite(blade, (84, 580 + (616 - blade.height) // 2))
    # Chamber panel.
    draw.rounded_rectangle([736, 580, 996, 840], radius=24,
                           fill=(0, 0, 0, 255), outline=(90, 90, 90, 160),
                           width=2)
    chamber = Image.new("RGBA", (1080, 1080), (0, 0, 0, 0))
    chamber.paste(theme.background.crop((0, 420, 1080, 1500)), (0, 0))
    chamber.alpha_composite(theme.chamber_overlay.resize(
        (1080, theme.chamber_overlay.height), Image.Resampling.LANCZOS),
        (0, theme.chamber_top_px - 420))
    sheet.alpha_composite(chamber.resize((260, 260), Image.Resampling.LANCZOS),
                          (736, 580))
    # Shards + shock ring + flash.
    for i, shard in enumerate(theme.shard_sprites):
        big = shard.resize((150, 150), Image.Resampling.LANCZOS)
        sheet.alpha_composite(big, (712 + (i % 2) * 140, 880 + (i // 2) * 150))
    ring = theme.shock_sprite.resize((330, 330), Image.Resampling.LANCZOS)
    sheet.alpha_composite(ring, (110, 1300))
    for i, sprite in enumerate(theme.orb_sprites[:6]):
        big = sprite.resize((120, 120), Image.Resampling.LANCZOS)
        sheet.alpha_composite(big, (790 + (i % 2) * 110, 1260 + (i // 2) * 120))
    # Bottom bead row at native scale.
    for i in range(24):
        sprite = theme.orb_sprites[i % len(theme.orb_sprites)]
        sheet.alpha_composite(sprite, (96 + i * 38, 1740))
    sheet.convert("RGB").save(design_dir / "asset_sheet.png")
    return design_dir / "asset_sheet.png"


def hero_asset(module, spec, theme, design_dir: Path):
    """Enlarged ceremonial sword hero render for covers/thumbnails."""
    theme._ensure_prepared(1080, 1920)
    canvas = theme.background.convert("RGBA").copy()
    size = int(940 * 2.15)
    blade = theme.blade_sprite.resize((size, size), Image.Resampling.LANCZOS)
    rotated = blade.rotate(56, expand=True, resample=Image.Resampling.BICUBIC)
    canvas.alpha_composite(rotated, ((canvas.width - rotated.width) // 2 - 60,
                                     (canvas.height - rotated.height) // 2 + 120))
    # A few glossy beads orbiting the hero blade.
    for i, (x, y, s) in enumerate(((210, 420, 150), (860, 560, 120),
                                   (790, 1380, 170), (240, 1500, 110),
                                   (540, 1620, 90))):
        sprite = theme.orb_sprites[i % len(theme.orb_sprites)].resize(
            (s, s), Image.Resampling.LANCZOS)
        canvas.alpha_composite(sprite, (x - s // 2, y - s // 2))
    canvas.convert("RGB").save(design_dir / "hero_asset.png")
    return design_dir / "hero_asset.png"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--spec", type=Path, default=None)
    parser.add_argument("--theme", type=Path, default=None)
    parser.add_argument("--out-dir", type=Path, default=None)
    args = parser.parse_args()
    theme_path = (args.theme or _default_theme_path()).resolve()
    out_dir = (args.out_dir or _default_out_dir()).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    spec = _load_spec(args.spec.resolve() if args.spec else None)
    module = load_theme_module(theme_path)
    theme = opening_scene(module, spec, out_dir)
    count = representative_composition(module, spec, out_dir)
    sheet_path = asset_sheet(module, spec, theme, out_dir)
    hero_path = hero_asset(module, spec, theme, out_dir)
    print(json.dumps({
        "theme": str(theme_path), "design_dir": str(out_dir),
        "representative_entities": count,
        "asset_sheet": str(sheet_path), "hero_asset": str(hero_path),
    }, indent=2))


if __name__ == "__main__":
    main()
