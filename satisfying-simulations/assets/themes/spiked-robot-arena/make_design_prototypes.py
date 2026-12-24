"""Generate prototype stills from the theme at several arm angles.

Synthetic bake frames only; no physics is advanced.  Runs standalone
(theme.py is self-contained).
"""
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from PIL import Image
from theme import Theme

spec = {"simulation": {"colliders": [{"shape": "wall_segments", "spikes": {
    "count": 56, "length_px": 44, "half_width_rad": 0.040}}]},
    "visual_design": {"asset_detail": {"level": 1.0}}}
theme = Theme(spec, {}, [{"type": "burst", "time_s": 10.0}])
out = Path(__file__).parent / "prototypes"
out.mkdir(exist_ok=True)


def balls(n=1):
    spots = [(540, 1245, 0, 420, 15, 0), (330, 1180, 380, 260, 15, 1),
             (760, 1150, -420, 180, 15, 2), (420, 700, 300, -320, 14, 3),
             (585, 745, -260, 380, 14, 4), (540, 1390, 180, -300, 13, 5),
             (300, 920, 460, 120, 13, 2), (790, 920, -460, -90, 13, 0)]
    return [{"x": x, "y": y, "vx": vx, "vy": vy, "radius": r,
             "generation": g} for x, y, vx, vy, r, g in spots[:n]]


def frame(angle, ents, t=1.2, state="running"):
    return {"time_s": t, "state": state, "blade_angle": angle,
            "entities": ents}


def render(angle, ents, t=1.2, state="running"):
    img = Image.new("RGB", (1080, 1920))
    theme.draw_frame(img, frame(angle, ents, t, state))
    return img


render(-math.pi / 2, balls(1)).save(out / "opening_scene.png")
render(-math.pi / 3.2, balls(8), t=2.4).save(out / "representative_composition.png")
render(-math.pi / 3.2, balls(5), t=2.4).crop((0, 420, 1080, 1500)).save(
    out / "hero_asset.png")
sheet = Image.new("RGB", (2160, 1080), (4, 6, 12))
for i, angle in enumerate([-math.pi / 2, -math.pi / 4, 0.35, 1.25]):
    crop = render(angle, balls(4), t=1.0 + i * 0.7).crop(
        (0, 420, 1080, 1500)).resize((540, 540))
    sheet.paste(crop, (i * 540, 270))
sheet.save(out / "asset_sheet.png")
print("prototypes written")
