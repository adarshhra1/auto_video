"""Generate prototype stills for Rainbow Spike Rim from its theme.

Standalone: imports theme.py from this folder only. Frames use the
baked-frame fields the renderer supplies (blade_angle, movers,
entities); no text, no watermark.
Gear-ball phases use the exact sse.gear meshing math (orbit 310,
spin -(43-12)/12 * theta - pi/12).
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
        "sensors": [{"id": "blade", "shape": "segment",
                     "sensor_only": True,
                     "center": {"x": 540, "y": 960},
                     "inner_radius_px": 40, "outer_radius_px": 460}],
        "mover": {"kind": "gear_ball", "gear": {
            "ring_teeth": 43, "ball_teeth": 12, "module_px": 20,
            "backlash": 0.92}},
    },
    "visual_design": {"asset_detail": {"level": 1.0}},
}
CX, CY = 540.0, 960.0


def frame(phase, balls):
    """Baked-style frame at a mover phase in [0, 1)."""
    movers = []
    blade_angle = -math.pi / 2 + phase * 2 * math.pi
    if CONFIG["mechanic"] == "gear_ball":
        # Rolling without slipping inside the ring gear: orbit radius
        # = ring pitch - ball pitch = 310; spin = -(ring-ball)/ball
        # * theta, offset half a ball tooth so a ball gap receives
        # the ring tooth at the contact direction (sse.gear math).
        theta = blade_angle
        movers = [{"id": "gear_ball",
                   "x": CX + 310 * math.cos(theta),
                   "y": CY + 310 * math.sin(theta),
                   "angle": -(43 - 12) / 12 * theta - math.pi / 12}]
    return {"time_s": 0.0, "state": "running",
            "blade_angle": blade_angle,
            "movers": movers, "entities": balls}


def pile(count=160):
    rng = random.Random(CONFIG["seed"])
    balls = []
    while len(balls) < count:
        a = rng.uniform(0, 2 * math.pi)
        r = 420 * math.sqrt(rng.uniform(0.18, 1.0))
        x, y = CX + r * math.cos(a), CY + abs(r * math.sin(a)) * 0.94
        if math.hypot(x - CX, y - CY) > 424:
            continue
        fast = len(balls) % 5 == 0
        balls.append({"x": x, "y": y,
                      "vx": rng.uniform(-520, 520) if fast
                      else rng.uniform(-170, 170),
                      "vy": rng.uniform(-420, 420) if fast
                      else rng.uniform(-80, 170),
                      "radius": 15,
                      "generation": len(balls) % 6})
    return balls


def render(theme, frm):
    img = Image.new("RGB", (1080, 1920))
    theme.draw_frame(img, frm)
    return img


def main():
    theme = Theme(SPEC, {}, [{"type": "burst", "time_s": 10.0}])
    out = Path(__file__).parent / "prototypes"
    out.mkdir(exist_ok=True)
    opening = [{"x": CX + 185, "y": CY - 255, "vx": -140, "vy": 330,
                "radius": 15, "generation": 0}]
    render(theme, frame(0.0, opening)).save(out / "opening_scene.png")
    render(theme, frame(0.18, pile())).save(
        out / "representative_composition.png")
    sheet = Image.new("RGB", (2160, 1080), (8, 10, 16))
    for i, phase in enumerate((0.0, 0.22, 0.47, 0.71)):
        crop = render(theme, frame(phase, opening if i == 0 else pile(60))
                      ).crop((0, 420, 1080, 1500)).resize((540, 540))
        sheet.paste(crop, (i * 540, 270))
    sheet.save(out / "asset_sheet.png")
    render(theme, frame(0.08, [])).crop((0, 420, 1080, 1500)).save(
        out / "hero_asset.png")
    print("prototypes written:", out)


if __name__ == "__main__":
    main()
