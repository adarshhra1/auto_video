"""Generate prototype stills for Escape Concentric Rings from its theme.

Standalone: imports theme.py from this folder only. Frames use the
baked-frame fields the renderer supplies (blade_angle, movers,
entities) with mover geometry exactly as sse.simulation.engine builds
it (orbit_cutter: centre orbits at stroke 180, body angle = orbit+pi, segment (0,0)->(320,0)), so the stills show the real splitter alignment.
No text, no watermark.
"""
import math
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from PIL import Image  # noqa: E402
from theme import CONFIG, Theme  # noqa: E402

SPEC = {
    "simulation": {
        "colliders": [{"id": "chamber", "shape": "wall_segments",
                       "center": {"x": 540, "y": 960},
                       "inner_radius_px": 460}],
        "sensors": [{"id": "blade", "shape": "segment", "sensor_only": True,
                     "center": {"x": 540, "y": 960},
                     "inner_radius_px": 40, "outer_radius_px": 460}],
    },
    "visual_design": {"asset_detail": {"level": 1.0}},
}
CX, CY = 540.0, 960.0


def frame(phase, balls, time_s=0.0, state="running"):
    """Baked-style frame at a mover phase in [0, 1), engine geometry."""
    mech = CONFIG["mechanic"]
    progress = 0.5 - 0.5 * math.cos(phase * 2 * math.pi)
    movers = []
    blade_angle = -math.pi / 2 + phase * 2 * math.pi
    if mech == "bottom_hammer":
        # engine: base (CX, CY+R-70), segment (-150,0)->(150,0),
        # y = base_y - stroke(160) * progress
        y = CY + 390 - 160 * progress
        movers = [{"id": "hammer", "x": CX, "y": y, "angle": 0.0}]
    elif mech == "side_press":
        # engine: x = CX +/- (R - stroke(450) * progress),
        # vertical segment y in CY-R..CY+R
        dx = 460 - 450 * progress
        movers = [{"id": "press_left", "x": CX - dx, "y": CY, "angle": 0.0},
                  {"id": "press_right", "x": CX + dx, "y": CY, "angle": 0.0}]
    elif mech == "orbit_cutter":
        # engine: centre orbits at stroke(180), body angle = orbit + pi,
        # segment (0,0)->(320,0) pointing back across the centre
        a = -math.pi / 2 + phase * 2 * math.pi
        movers = [{"id": "orbit_cutter",
                   "x": CX + 180 * math.cos(a), "y": CY + 180 * math.sin(a),
                   "angle": a + math.pi}]
        blade_angle = a
    # radial: blade_angle alone drives the inner->outer segment
    return {"time_s": time_s, "state": state, "blade_angle": blade_angle,
            "movers": movers, "entities": balls}


def pile(count=150):
    rng = random.Random(CONFIG["seed"])
    balls = []
    while len(balls) < count:
        a = rng.uniform(0, 2 * math.pi)
        r = 425 * math.sqrt(rng.uniform(0.25, 1.0))
        x, y = CX + r * math.cos(a), CY + abs(r * math.sin(a)) * 0.92
        if math.hypot(x - CX, y - CY) > 428:
            continue
        balls.append({"x": x, "y": y, "vx": rng.uniform(-160, 160),
                      "vy": rng.uniform(-60, 160), "radius": 15,
                      "generation": len(balls) % 6})
    # a few fast balls up top so trails show in the composition
    for x, y, vx, vy, g in [(380, 720, 520, 180, 1), (700, 680, -560, 240, 2),
                            (540, 600, 120, 620, 3), (300, 900, 480, -260, 4)]:
        balls.append({"x": x, "y": y, "vx": vx, "vy": vy, "radius": 14,
                      "generation": g})
    return balls


def render(theme, frm):
    img = Image.new("RGB", (1080, 1920))
    theme.draw_frame(img, frm)
    return img


def main():
    theme = Theme(SPEC, {}, [{"type": "burst", "time_s": 10.0}])
    out = Path(__file__).parent / "prototypes"
    out.mkdir(exist_ok=True)
    opening = [{"x": CX, "y": CY - 260, "vx": 0, "vy": 420,
                "radius": 15, "generation": 0}]
    render(theme, frame(0.0, opening)).save(out / "opening_scene.png")
    render(theme, frame(0.18, pile(), time_s=2.4)).save(
        out / "representative_composition.png")
    sheet = Image.new("RGB", (2160, 1080), (8, 10, 16))
    for i, phase in enumerate((0.0, 0.14, 0.28, 0.86)):
        balls = opening if i == 0 else pile(60)
        crop = render(theme, frame(phase, balls, time_s=1.0 + i * 0.7)
                      ).crop((0, 420, 1080, 1500)).resize((540, 540))
        sheet.paste(crop, (i * 540, 270))
    sheet.save(out / "asset_sheet.png")
    hero_balls = [{"x": CX - 190, "y": CY + 210, "vx": 460, "vy": -180,
                   "radius": 15, "generation": 1},
                  {"x": CX + 220, "y": CY + 150, "vx": -480, "vy": 120,
                   "radius": 15, "generation": 2}]
    render(theme, frame(0.10, hero_balls, time_s=1.6)).crop(
        (0, 420, 1080, 1500)).save(out / "hero_asset.png")
    print("prototypes written:", out)


if __name__ == "__main__":
    main()
