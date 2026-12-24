"""Generate prototype stills from the theme at several orbit phases.

Uses sse.gear when importable, else the same meshing math inline:
orbit radius = ring pitch - ball pitch; ball spin for rolling
without slipping inside the ring is -(ring-ball)/ball * theta,
offset by half a ball tooth so a ball gap receives the ring tooth
at the contact direction.  Synthetic bake frames only.

Simple pitch-black look: silver ring gear, silver spiked gear ball
scooping through the pile at the bottom, glossy stage-colour balls
(deterministic spectrum hue per generation).  No text.
"""
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "src"))
sys.path.insert(0, str(Path(__file__).parent))
from PIL import Image
from theme import Theme

try:
    from sse.gear import GearMesh
    _gear = GearMesh(43, 12, 20, 0.92)

    def ball_center(theta):
        return _gear.ball_center((540, 960), theta)

    def ball_phase(theta):
        return _gear.ball_phase(theta)
except Exception:
    def ball_center(theta):
        orbit = 20 * 43 / 2 - 20 * 12 / 2
        return (540 + orbit * math.cos(theta), 960 + orbit * math.sin(theta))

    def ball_phase(theta):
        return -(43 - 12) / 12 * theta - math.pi / 12

spec = {"background": "#000000",
        "simulation": {"mover": {"kind": "gear_ball", "gear": {
            "ring_teeth": 43, "ball_teeth": 12, "module_px": 20,
            "backlash": 0.92}}},
        "visual_design": {"asset_detail": {"level": 1.0}}}
theme = Theme(spec, {}, [{"type": "burst", "time_s": 10.0}])
out = Path(__file__).parent / "prototypes"
out.mkdir(exist_ok=True)


def _ent(x, y, generation, radius=15):
    return {"x": x, "y": y, "vx": 0, "vy": 0, "radius": radius,
            "generation": generation}


def opening_balls():
    return [_ent(540, 860, 0)]


def pile_balls():
    """Dense pile along the bottom arc, stage colour rising by layer,
    plus a few airborne balls.  Gear ball at bottom centre
    (theta = pi/2) scooping through the pile."""
    ents = []
    spacing, row_height = 32.0, 32.0 * 0.8660254
    for row in range(9):
        y = 960 + 392 - row * row_height
        half = math.sqrt(max(0.0, 398.0 ** 2 - (y - 960) ** 2))
        col = -int(half // spacing)
        while col * spacing <= half:
            x = 540 + col * spacing + (16.0 if row % 2 else 0.0)
            if math.hypot(x - 540, y - 960) > 398:
                col += 1
                continue
            if math.hypot(x - 540, y - 1270) < 128:
                col += 1
                continue
            ents.append(_ent(x, y, (row + abs(col) // 6) % 12))
            col += 1
    for x, y, gen in [(350, 900, 6), (730, 860, 8), (540, 760, 4),
                      (430, 1010, 9), (660, 1000, 3)]:
        ents.append(_ent(x, y, gen))
    return ents


def frame(theta, ents, t=1.2, state="running"):
    bx, by = ball_center(theta)
    return {"time_s": t, "state": state, "blade_angle": theta,
            "movers": [{"id": "gear_ball", "x": bx, "y": by,
                        "angle": ball_phase(theta)}],
            "entities": ents}


def render(theta, ents, t=1.2, state="running"):
    img = Image.new("RGB", (1080, 1920), (0, 0, 0))
    theme.draw_frame(img, frame(theta, ents, t, state))
    return img


render(math.pi / 2, opening_balls()).save(out / "opening_scene.png")
render(math.pi / 2, pile_balls(), t=2.4).save(
    out / "representative_composition.png")
render(math.pi / 2, pile_balls()[:40], t=1.6).crop(
    (0, 420, 1080, 1500)).save(out / "hero_asset.png")
sheet = Image.new("RGB", (2160, 1080), (0, 0, 0))
for i, theta in enumerate([2.35, 1.95, math.pi / 2, 1.20]):
    crop = render(theta, pile_balls(), t=1.0 + i * 0.7).crop(
        (0, 420, 1080, 1500)).resize((540, 540))
    sheet.paste(crop, (i * 540, 270))
sheet.save(out / "asset_sheet.png")
print("prototypes written")
