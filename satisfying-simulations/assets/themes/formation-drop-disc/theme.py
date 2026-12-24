"""Formation Drop Disc — flat cylindrical platform, ball sheet drop.

Reference-led (ball.overflow line-up loop, similar not copied): pitch
black, a flat-top cylinder seen in slight perspective (dark elliptical
top face, thin silver side wall), ~1,600 small glossy balls in a flat
spiral sheet hovering over the top, dropped onto the flat surface.
Centre balls bounce a little higher than edge balls (radial profile in
sse.formation disc slots); quantised periods make the sheet line up
again.  Bake-only; theme never advances physics.
"""
from __future__ import annotations

import colorsys
import math

from PIL import Image, ImageDraw

W, H = 1080, 1920
# Radial palette: yellow centre -> orange -> red -> magenta -> violet edge.
PALETTE = [
    (255, 228, 94), (255, 205, 60), (255, 176, 32), (255, 140, 26),
    (250, 105, 30), (240, 70, 45), (225, 45, 80), (205, 30, 130),
    (175, 25, 175), (140, 35, 205), (105, 55, 230), (75, 80, 245),
]


def generation_color(generation: int) -> tuple[int, int, int]:
    return PALETTE[max(0, min(11, int(generation)))]


class Theme:
    def __init__(self, spec=None, meta=None, events=None):
        self.spec = spec or {}
        self._cache = {}
        sim = self.spec.get("simulation") or {}
        formation = sim.get("formation") or {}
        platform = formation.get("platform") or {}
        center = platform.get("center") or formation.get("center") or {
            "x": 540, "y": 1120}
        self.cx, self.cy = float(center["x"]), float(center["y"])
        self.rx = float(platform.get("radius_x_px", 485))
        self.ry = float(platform.get("radius_y_px", 233))
        self.thickness = float(platform.get("thickness_px", 26))

    def _sprite(self, radius, color, s):
        r = max(2, int(round(radius * s)))
        key = (r, color)
        if key in self._cache:
            return self._cache[key]
        ss, pad = 4, 2
        size = (r + pad) * 2
        big = Image.new("RGBA", (size * ss, size * ss), (0, 0, 0, 0))
        d = ImageDraw.Draw(big)
        c = size * ss / 2
        rr = r * ss
        for i in range(12, 0, -1):
            f = i / 12
            rad = rr * f
            ox, oy = -0.34 * rr * (1 - f), -0.38 * rr * (1 - f)
            col = tuple(int(color[k] + (255 - color[k]) * 0.28 * (1 - f)
                            - color[k] * 0.42 * f) for k in range(3))
            col = tuple(max(0, min(255, v)) for v in col)
            d.ellipse([c + ox - rad, c + oy - rad, c + ox + rad, c + oy + rad],
                      fill=col + (255,))
        d.ellipse([c - rr * 0.5, c - rr * 0.62, c - rr * 0.2, c - rr * 0.36],
                  fill=(255, 255, 255, 190))
        spr = big.resize((size, size), Image.LANCZOS)
        self._cache[key] = spr
        return spr

    def draw_frame(self, image, frame):
        w, h = image.size
        s = w / W
        d = ImageDraw.Draw(image, "RGBA")
        d.rectangle([0, 0, w, h], fill=(0, 0, 0, 255))
        cx, cy = self.cx * s, self.cy * s
        rx, ry, th = self.rx * s, self.ry * s, self.thickness * s
        # Flat cylinder: silver side wall (visible thickness), then
        # dark flat top face.  Not a bowl: top is a plane ellipse.
        for i in range(int(th), -1, -1):
            f = i / max(1.0, th)
            shade = int(120 + 95 * (1 - f))
            d.ellipse([cx - rx, cy - ry + i, cx + rx, cy + ry + i],
                      fill=(shade, shade + 4, shade + 12, 255))
        d.ellipse([cx - rx, cy - ry, cx + rx, cy + ry],
                  fill=(16, 18, 24, 255),
                  outline=(215, 222, 235, 255),
                  width=max(2, int(3 * s)))
        for f, alpha in ((0.75, 42), (0.5, 34), (0.25, 26)):
            d.ellipse([cx - rx * f, cy - ry * f, cx + rx * f, cy + ry * f],
                      outline=(190, 200, 215, alpha),
                      width=max(1, int(2 * s)))
        # Back-to-front so front balls occlude rear ones.
        entities = sorted(frame.get("entities", []) or [],
                          key=lambda e: float(e["y"]))
        for ent in entities:
            raw = str(ent.get("color") or "")
            if len(raw) == 7 and raw.startswith("#"):
                try:
                    color = tuple(int(raw[i:i + 2], 16) for i in (1, 3, 5))
                except ValueError:
                    color = generation_color(int(ent.get("generation", 0)))
            else:
                color = generation_color(int(ent.get("generation", 0)))
            spr = self._sprite(float(ent.get("radius", 6)), color, s)
            x, y = float(ent["x"]) * s, float(ent["y"]) * s
            image.paste(spr, (int(x - spr.width / 2),
                              int(y - spr.height / 2)), spr)
        # Front rim highlight over the side wall bottom edge.
        d.arc([cx - rx, cy - ry + th, cx + rx, cy + ry + th],
              start=15, end=165, fill=(235, 240, 248, 255),
              width=max(2, int(3 * s)))
