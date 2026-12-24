"""Generate prototype stills for Bounce Duplicate Circle from its theme.

Standalone: imports theme.py from this folder only.  Frames use the
baked-frame fields the renderer supplies, with mover geometry matching
simulation/engine.py exactly:
- radial: blade_angle drives the sensor segment inner->outer radius
- bottom_hammer: mover at (cx, cy+R-70) rising by stroke 160, sensor
  segment x-150..x+150 at the mover y
- orbit_cutter: mover orbits at radius 180, body angle = orbit angle
  + pi (blade pointing inward), sensor segment length 320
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
                       "inner_radius_px": 460, "wall_thickness_px": 40}],
        "sensors": [{"id": "blade", "shape": "segment", "sensor_only": True,
                     "center": {"x": 540, "y": 960},
                     "inner_radius_px": 40, "outer_radius_px": 460}],
    },
    "visual_design": {"asset_detail": {"level": 1.0}},
}
CX, CY, R = 540.0, 960.0, 460.0


def frame(phase, balls, state="running", time_s=1.0):
    """Baked-style frame at a mover phase in [0, 1)."""
    mech = CONFIG["mechanic"]
    movers = []
    blade_angle = -math.pi / 2 + phase * 2 * math.pi
    if mech == "bottom_hammer":
        y = CY + R - 70 - 160 * (0.5 - 0.5 * math.cos(phase * 2 * math.pi))
        movers = [{"id": "hammer", "x": CX, "y": y, "angle": 0.0}]
    elif mech == "orbit_cutter":
        a = -math.pi / 2 + phase * 2 * math.pi
        movers = [{"id": "orbit_cutter",
                   "x": CX + 180 * math.cos(a), "y": CY + 180 * math.sin(a),
                   "angle": a + math.pi}]
        blade_angle = a
    return {"time_s": time_s, "state": state, "blade_angle": blade_angle,
            "movers": movers, "entities": balls}


def pile(count=86):
    rng = random.Random(CONFIG["seed"])
    balls = []
    while len(balls) < count:
        a = rng.uniform(0, 2 * math.pi)
        r = 420 * math.sqrt(rng.uniform(0.2, 1.0))
        x, y = CX + r * math.cos(a), CY + abs(r * math.sin(a)) * 0.92
        if math.hypot(x - CX, y - CY) > 424:
            continue
        fast = len(balls) % 5 == 0
        balls.append({"x": x, "y": y,
                      "vx": rng.uniform(-640, 640) if fast else rng.uniform(-220, 220),
                      "vy": rng.uniform(-420, 420) if fast else rng.uniform(-140, 220),
                      "radius": 15, "generation": len(balls) % 6})
    return balls


def render(theme, frm):
    img = Image.new("RGB", (1080, 1920))
    theme.draw_frame(img, frm)
    return img


def main():
    theme = Theme(SPEC, {}, [{"type": "burst", "time_s": 10.0}])
    out = Path(__file__).parent / "prototypes"
    out.mkdir(exist_ok=True)
    opening = [{"x": CX - 175, "y": CY - 245, "vx": 140, "vy": 320,
                "radius": 15, "generation": 0}]
    render(theme, frame(0.0, opening)).save(out / "opening_scene.png")
    render(theme, frame(0.13, pile())).save(
        out / "representative_composition.png")
    sheet = Image.new("RGB", (2160, 1080), (8, 10, 16))
    phases = (0.0, 0.13, 0.38, 0.62)
    for i, phase in enumerate(phases):
        if i == 3:  # burst panel
            frm = frame(phase, pile(26), state="post_burst", time_s=10.35)
        else:
            frm = frame(phase, opening if i == 0 else pile(58))
        crop = render(theme, frm).crop((0, 420, 1080, 1500)).resize((540, 540))
        sheet.paste(crop, (i * 540, 270))
    sheet.save(out / "asset_sheet.png")
    hero_balls = [{"x": CX - 190, "y": CY + 210, "vx": 480, "vy": -260,
                   "radius": 15, "generation": 1},
                  {"x": CX + 230, "y": CY + 150, "vx": -520, "vy": 180,
                   "radius": 15, "generation": 2},
                  {"x": CX + 60, "y": CY - 300, "vx": 300, "vy": 420,
                   "radius": 15, "generation": 3}]
    render(theme, frame(0.09, hero_balls)).crop(
        (0, 420, 1080, 1500)).save(out / "hero_asset.png")
    print("prototypes written:", out)


if __name__ == "__main__":
    main()
