#!/usr/bin/env python3
"""Generate design prototypes for the formation-drop-disc asset.

Writes opening_scene.png, representative_composition.png, asset_sheet.png
and hero_asset.png (flat ball sheet over the flat cylinder, for covers).
No text is rendered in any prototype. Works standalone from asset.json
when no spec is given, and accepts --spec/--theme/--out-dir overrides,
matching the other asset prototype generators.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import math
from pathlib import Path

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
W, H = 1080, 1920
CX, CY, R = 540.0, 1040.0, 485.0


def _default_theme_path() -> Path:
    for candidate in (HERE / "theme.py", HERE.parents[1] / "theme.py"):
        if candidate.is_file():
            return candidate
    return HERE / "theme.py"


def _default_out_dir() -> Path:
    return HERE / "prototypes" if (HERE / "asset.json").is_file() else HERE


def _load_spec(spec_arg: Path | None) -> dict:
    if spec_arg is not None and spec_arg.is_file():
        return json.loads(spec_arg.read_text(encoding="utf-8"))
    asset_json = HERE / "asset.json"
    meta = {}
    if asset_json.is_file():
        meta = json.loads(asset_json.read_text(encoding="utf-8"))
    return {"background": meta.get("background", "#000000"),
            "palette": meta.get("palette", [])}


def load_theme_module(theme_path: Path):
    spec = importlib.util.spec_from_file_location("asset_theme", theme_path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _entity(index: int, x: float, y: float, generation: int,
            radius: float = 9.0) -> dict:
    return {"id": f"e{index}", "generation": generation, "radius": radius,
            "x": round(x, 3), "y": round(y, 3), "vx": 0.0, "vy": 0.0,
            "angle": 0.0}


def _ring_entities(count: int = 1600, ring_radius: float = 460.0,
                   ball_radius: float = 7.0) -> list[dict]:
    """Flat spiral sheet over the flat cylinder top (phyllotaxis)."""
    entities = []
    golden = math.pi * (3.0 - math.sqrt(5.0))
    for i in range(count):
        r = math.sqrt((i + 0.5) / count)
        a = i * golden
        entities.append(_entity(
            i, CX + ring_radius * r * math.cos(a),
            CY - 250.0 + ring_radius * 0.48 * r * math.sin(a),
            int(round(r * 11)), ball_radius))
    return entities

def _draw(module, spec, entities, out_path: Path) -> None:
    theme = module.Theme(spec, {"seed": 1}, [])
    image = Image.new("RGB", (W, H), (0, 0, 0))
    theme.draw_frame(image, {
        "frame_index": 0, "time_s": 0.0, "state": "running",
        "entity_count": len(entities), "entities": entities,
    })
    image.save(out_path)


def opening_scene(module, spec, design_dir: Path) -> None:
    """Held flat sheet over the flat cylinder top."""
    _draw(module, spec, _ring_entities(), design_dir / "opening_scene.png")


def representative_composition(module, spec, design_dir: Path) -> int:
    """Mid-bounce dome over the flat cylinder top."""
    entities = []
    for i, ent in enumerate(_ring_entities()):
        r = math.hypot(ent["x"] - CX, (ent["y"] - CY + 250.0) / 0.48) / 460.0
        dome = 210.0 * max(0.0, 1.0 - r * r)
        entities.append(_entity(
            i, ent["x"], ent["y"] + 250.0 - dome,
            ent["generation"], ent["radius"]))
    _draw(module, spec, entities, design_dir / "representative_composition.png")
    return len(entities)


def asset_sheet(module, spec, design_dir: Path) -> Path:
    """Text-free sheet: radial palette, flat sheet, flat cylinder."""
    image = Image.new("RGB", (W, H), (0, 0, 0))
    theme = module.Theme(spec, {"seed": 1}, [])
    theme.draw_frame(image, {"entities": _ring_entities(900, 430.0, 8.0)})
    draw = ImageDraw.Draw(image, "RGBA")
    draw.rounded_rectangle([48, 48, W - 48, H - 48], radius=36,
                           outline=(90, 90, 90, 160), width=2)
    for i in range(12):
        x = 84 + i * 76
        draw.rounded_rectangle(
            [x, 96, x + 62, 176], radius=12,
            fill=module.generation_color(i) + (255,),
            outline=(160, 160, 160, 160), width=2)
    image.save(design_dir / "asset_sheet.png")
    return design_dir / "asset_sheet.png"


def hero_asset(module, spec, design_dir: Path) -> Path:
    """Enlarged flat-sheet hero render for covers/thumbnails."""
    _draw(module, spec, _ring_entities(1600, 470.0, 8.0),
          design_dir / "hero_asset.png")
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
    opening_scene(module, spec, out_dir)
    count = representative_composition(module, spec, out_dir)
    sheet_path = asset_sheet(module, spec, out_dir)
    hero_path = hero_asset(module, spec, out_dir)
    print(json.dumps({
        "theme": str(theme_path), "design_dir": str(out_dir),
        "representative_entities": count,
        "asset_sheet": str(sheet_path), "hero_asset": str(hero_path),
    }, indent=2))


if __name__ == "__main__":
    main()
