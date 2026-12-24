"""Spiked Robot Arena theme (polished).

Original design inspired only by the broad reference qualities Adarsh
pointed at (spiked circular chamber + moving spiked machine).  The
chamber teeth drawn here use exactly the geometry the engine builds
colliders from (spec colliders[].spikes), and the robot arm lies on
the radial sensor segment, so what splits a ball is what you see.
Polish pass: richer steel/candy materials, consistent top-left key
light, glow, soft shadows, depth in the backdrop and floor, tapered
trails and a layered shard burst.  No geometry, identity or physics
binding changed.  Bake-only: draw_frame never advances physics.
asset_detail.level scales decorative density (stars, rivets, ticks,
trail steps, burst shards); it never changes colliders/sensors.
"""
from __future__ import annotations

import math
import random

from PIL import Image, ImageDraw, ImageFilter

W, H = 1080, 1920
CX, CY, R = 540.0, 960.0, 460.0
BALL_COLORS = [
    (64, 224, 255), (255, 92, 168), (255, 214, 64),
    (92, 255, 170), (255, 122, 89), (168, 140, 255),
]
STEEL_DARK = (38, 46, 60)
STEEL = (92, 108, 130)
STEEL_LIGHT = (196, 212, 230)
STEEL_PALE = (232, 242, 252)
CYAN = (64, 224, 255)
CORAL = (255, 122, 89)
INK = (8, 12, 20)


def _lerp(a, b, t):
    t = max(0.0, min(1.0, t))
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def _shade(col, f):
    """f<1 darken toward ink, f>1 lighten toward white."""
    return _lerp(col, INK, 1 - f) if f < 1 else _lerp(col, (255, 255, 255), f - 1)


def _glow(d, x, y, r, col, s, layers=4, peak=90):
    for i in range(layers, 0, -1):
        rr = r * (1 + 0.55 * i)
        d.ellipse([(x - rr) * s, (y - rr) * s, (x + rr) * s, (y + rr) * s],
                  fill=col + (int(peak * (1 - i / (layers + 1))),))


def _disc_gradient(d, cx, cy, r, inner, outer, s, steps=18, light=(-0.35, -0.4)):
    """Concentric discs with the centre drifting toward the key light."""
    for i in range(steps, 0, -1):
        f = i / steps
        rr = r * f
        ox, oy = light[0] * r * (1 - f), light[1] * r * (1 - f)
        d.ellipse([(cx + ox - rr) * s, (cy + oy - rr) * s,
                   (cx + ox + rr) * s, (cy + oy + rr) * s],
                  fill=_lerp(inner, outer, f ** 0.8))


class Theme:
    def __init__(self, spec, meta, events):
        self.spec = spec
        self.meta = meta
        self.events = events
        sim = spec.get("simulation", {})
        chamber = next((c for c in sim.get("colliders", [])
                        if c.get("shape") == "wall_segments"), {})
        spikes = chamber.get("spikes") or {}
        self.spike_count = int(spikes.get("count", 56))
        self.spike_length = float(spikes.get("length_px", 44))
        self.spike_half_width = float(spikes.get("half_width_rad", 0.040))
        detail = (spec.get("visual_design") or {}).get("asset_detail") or {}
        raw = float(detail.get("level", 1.0)) if isinstance(detail, dict) else 1.0
        self.detail = max(0.3, min(2.5, raw))
        self._bg_cache = {}
        self._ball_cache = {}
        self._burst_time = None
        for ev in events or []:
            if ev.get("type") in ("burst", "burst_trigger", "payoff_trigger"):
                self._burst_time = float(ev.get("time_s", ev.get("time", 0)) or 0)
                break

    # -- static background + chamber ---------------------------------
    def _background(self, w, h):
        key = (w, h)
        if key in self._bg_cache:
            return self._bg_cache[key]
        s = w / W
        det = self.detail
        # vertical backdrop gradient (tiny strip, resized smooth)
        strip = Image.new("RGB", (1, 256))
        for y in range(256):
            f = y / 255
            col = _lerp((14, 26, 44), (3, 5, 11), f) if f < 0.55 else \
                _lerp((7, 14, 26), (2, 3, 8), (f - 0.55) / 0.45)
            strip.putpixel((0, y), col)
        img = strip.resize((w, h))
        # nebula washes + halo, blurred once (cached background)
        neb = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        nd = ImageDraw.Draw(neb)
        for (x, y, r, col, a) in [(CX, CY, 620, (18, 70, 96), 120),
                                  (180, 300, 330, (30, 60, 120), 70),
                                  (920, 1620, 360, (70, 34, 92), 60),
                                  (900, 260, 260, (16, 84, 96), 55),
                                  (160, 1660, 280, (96, 44, 60), 45)]:
            nd.ellipse([(x - r) * s, (y - r) * s, (x + r) * s, (y + r) * s],
                       fill=col + (a,))
        neb = neb.filter(ImageFilter.GaussianBlur(max(1, int(90 * s))))
        img = Image.alpha_composite(img.convert("RGBA"), neb).convert("RGB")
        d = ImageDraw.Draw(img, "RGBA")
        # distant orbit arcs outside the collar
        for rr, a0, a1, alpha in [(566, 200, 330, 60), (566, 20, 120, 42),
                                  (596, 140, 250, 34), (596, 300, 40, 28)]:
            d.arc([(CX - rr) * s, (CY - rr) * s, (CX + rr) * s, (CY + rr) * s],
                  start=a0, end=a1, fill=(110, 200, 235, alpha),
                  width=max(1, int(3 * s)))
        # stars (detail-scaled), a few with sparkle crosses
        rng = random.Random(7)
        for i in range(int(340 * det)):
            x, y = rng.uniform(0, W), rng.uniform(0, H)
            if math.hypot(x - CX, y - CY) < R + 78:
                continue
            a = rng.randint(28, 150)
            sz = rng.choice([1.4, 1.8, 2.2, 2.8]) * s
            d.ellipse([x * s - sz, y * s - sz, x * s + sz, y * s + sz],
                      fill=(185, 228, 255, a))
            if i % 37 == 0:
                ln = 9 * s
                d.line([x * s - ln, y * s, x * s + ln, y * s],
                       fill=(190, 235, 255, 90), width=max(1, int(s)))
                d.line([x * s, y * s - ln, x * s, y * s + ln],
                       fill=(190, 235, 255, 90), width=max(1, int(s)))
        # chamber floor: radial-gradient disc, panel wedges, machining
        _disc_gradient(d, CX, CY, R, (26, 42, 62), (6, 10, 18), s, steps=26,
                       light=(-0.16, -0.2))
        for i in range(12):
            if i % 2:
                continue
            d.pieslice([(CX - 428) * s, (CY - 428) * s,
                        (CX + 428) * s, (CY + 428) * s],
                       start=i * 30, end=i * 30 + 30, fill=(120, 190, 230, 9))
        for rr, alpha, width in [(430, 60, 2), (360, 42, 2), (280, 34, 2),
                                 (190, 30, 2), (110, 38, 2)]:
            d.ellipse([(CX - rr) * s, (CY - rr) * s, (CX + rr) * s, (CY + rr) * s],
                      outline=(100, 185, 220, alpha), width=max(1, int(width * s)))
            d.arc([(CX - rr) * s, (CY - rr) * s, (CX + rr) * s, (CY + rr) * s],
                  start=160, end=290, fill=(220, 245, 255, alpha + 30),
                  width=max(1, int(width * s)))
        for i in range(24):
            a = 2 * math.pi * i / 24
            d.line([(CX + 96 * math.cos(a)) * s, (CY + 96 * math.sin(a)) * s,
                    (CX + 428 * math.cos(a)) * s, (CY + 428 * math.sin(a)) * s],
                   fill=(90, 155, 190, 30), width=max(1, int(2 * s)))
        # floor rivets + cyan tick ring (detail-scaled)
        ticks = int(56 * det)
        for i in range(ticks):
            a = 2 * math.pi * i / ticks
            x0, y0 = CX + 402 * math.cos(a), CY + 402 * math.sin(a)
            x1, y1 = CX + 414 * math.cos(a), CY + 414 * math.sin(a)
            d.line([x0 * s, y0 * s, x1 * s, y1 * s],
                   fill=CYAN + (70 if i % 4 else 130,), width=max(1, int(2 * s)))
        for i in range(int(24 * det)):
            a = 2 * math.pi * i / max(1, int(24 * det)) + 0.13
            x, y = CX + 322 * math.cos(a), CY + 322 * math.sin(a)
            d.ellipse([(x - 4) * s, (y - 4) * s, (x + 4) * s, (y + 4) * s],
                      fill=(16, 24, 38), outline=(140, 175, 205, 120),
                      width=max(1, int(s)))
            d.ellipse([(x - 2.4) * s, (y - 2.4) * s, (x - 0.4) * s, (y - 0.4) * s],
                      fill=(230, 245, 255, 150))
        # inner rim shadow (depth) + top-left rim light
        for rr, alpha, width in [(R - 4, 120, 16), (R - 16, 60, 12)]:
            d.ellipse([(CX - rr) * s, (CY - rr) * s, (CX + rr) * s, (CY + rr) * s],
                      outline=(0, 0, 0, alpha), width=max(1, int(width * s)))
        d.arc([(CX - R + 6) * s, (CY - R + 6) * s, (CX + R - 6) * s, (CY + R - 6) * s],
              start=150, end=300, fill=(190, 235, 255, 90),
              width=max(1, int(4 * s)))
        # outer collar: bevelled metallic bands
        for rr, col, width in [(516, (12, 17, 26), 34), (502, (26, 34, 48), 28),
                               (490, STEEL_DARK, 22), (482, STEEL, 14),
                               (476, STEEL_LIGHT, 7), (468, (44, 56, 74), 10)]:
            d.ellipse([(CX - rr) * s, (CY - rr) * s, (CX + rr) * s, (CY + rr) * s],
                      outline=col, width=max(1, int(width * s)))
        d.arc([(CX - 494) * s, (CY - 494) * s, (CX + 494) * s, (CY + 494) * s],
              start=140, end=320, fill=(245, 252, 255, 150),
              width=max(1, int(5 * s)))
        d.arc([(CX - 494) * s, (CY - 494) * s, (CX + 494) * s, (CY + 494) * s],
              start=20, end=130, fill=(0, 0, 0, 110), width=max(1, int(6 * s)))
        # collar bolts with hex socket + highlight; glowing markers
        for i in range(28):
            a = 2 * math.pi * i / 28
            x, y = CX + 494 * math.cos(a), CY + 494 * math.sin(a)
            d.ellipse([(x - 8) * s, (y - 8) * s, (x + 8) * s, (y + 8) * s],
                      fill=(20, 28, 40), outline=STEEL_LIGHT,
                      width=max(1, int(2 * s)))
            hexpts = [(x + 4.2 * math.cos(a + k * math.pi / 3),
                       y + 4.2 * math.sin(a + k * math.pi / 3)) for k in range(6)]
            d.polygon([(px * s, py * s) for px, py in hexpts], fill=(8, 12, 20))
            d.ellipse([(x - 5.5) * s, (y - 5.5) * s, (x - 2.5) * s, (y - 2.5) * s],
                      fill=(240, 250, 255, 190))
            if i % 4 == 0:
                _glow(d, x, y, 4, CYAN, s, layers=3, peak=110)
                d.ellipse([(x - 3) * s, (y - 3) * s, (x + 3) * s, (y + 3) * s],
                          fill=(220, 252, 255))
        # inward spikes: EXACT collider geometry (base on inner radius,
        # tip spike_length inward), faceted machined steel shading only
        for i in range(self.spike_count):
            a = 2 * math.pi * i / self.spike_count
            hw = self.spike_half_width
            b0 = (CX + R * math.cos(a - hw), CY + R * math.sin(a - hw))
            b1 = (CX + R * math.cos(a + hw), CY + R * math.sin(a + hw))
            tip_r = R - self.spike_length
            tip = (CX + tip_r * math.cos(a), CY + tip_r * math.sin(a))
            mid = (CX + (R - 6) * math.cos(a), CY + (R - 6) * math.sin(a))
            light = 0.5 + 0.5 * math.cos(a + 2.2)
            base_col = _lerp((62, 78, 100), (205, 224, 242), light)
            d.polygon([(x * s, y * s) for x, y in (b0, b1, tip)],
                      fill=_shade(base_col, 0.72), outline=INK)
            d.polygon([(x * s, y * s) for x, y in (b0, mid, tip)],
                      fill=_lerp(base_col, STEEL_PALE, 0.5))
            # shadow facet sliver + ridge + tip glint (inside polygon)
            inner = (CX + (R - 16) * math.cos(a), CY + (R - 16) * math.sin(a))
            d.polygon([(x * s, y * s) for x, y in (b1, inner, tip)],
                      fill=_shade(base_col, 0.5))
            d.line([tip[0] * s, tip[1] * s, mid[0] * s, mid[1] * s],
                   fill=(245, 252, 255), width=max(1, int(2 * s)))
            d.ellipse([(tip[0] - 2) * s, (tip[1] - 2) * s,
                       (tip[0] + 2) * s, (tip[1] + 2) * s],
                      fill=(255, 255, 255, 200))
        self._bg_cache[key] = img
        return img

    # -- balls --------------------------------------------------------
    def _ball_sprite(self, radius, color, s):
        r = max(3, int(round(radius * s)))
        key = (r, color)
        if key in self._ball_cache:
            return self._ball_cache[key]
        ss = 4  # supersample for a smooth candy gradient
        pad = max(6, int(r * 0.85))
        size = (r + pad) * 2
        big = Image.new("RGBA", (size * ss, size * ss), (0, 0, 0, 0))
        d = ImageDraw.Draw(big)
        c = size * ss / 2
        rr = r * ss
        # coloured glow halo + soft contact shadow
        for i in range(5, 0, -1):
            gr = rr + pad * ss * i / 5
            d.ellipse([c - gr, c - gr, c + gr, c + gr],
                      fill=color + (int(7 + 6 * (5 - i)),))
        d.ellipse([c - rr, c - rr + 3 * ss, c + rr, c + rr + 3 * ss],
                  fill=(0, 0, 0, 95))
        # radial candy body: dark rim -> saturated -> lit upper-left
        steps = 22
        for i in range(steps, 0, -1):
            f = i / steps
            rad = rr * f
            ox, oy = -0.38 * rr * (1 - f), -0.42 * rr * (1 - f)
            col = _lerp(_lerp(color, (255, 255, 255), 0.34),
                        _shade(color, 0.5), f ** 0.75)
            d.ellipse([c + ox - rad, c + oy - rad, c + ox + rad, c + oy + rad],
                      fill=col + (255,))
        d.ellipse([c - rr, c - rr, c + rr, c + rr],
                  outline=_shade(color, 0.35) + (255,), width=max(1, ss))
        # bounce light along the lower rim + crisp specular
        d.arc([c - rr * 0.86, c - rr * 0.86, c + rr * 0.86, c + rr * 0.86],
              start=25, end=140, fill=_lerp(color, (255, 255, 255), 0.55) + (170,),
              width=max(1, int(rr * 0.14)))
        d.ellipse([c - rr * 0.52, c - rr * 0.66, c - rr * 0.14, c - rr * 0.30],
                  fill=(255, 255, 255, 240))
        d.ellipse([c + rr * 0.28, c + rr * 0.34, c + rr * 0.46, c + rr * 0.48],
                  fill=(255, 255, 255, 90))
        spr = big.resize((size, size), Image.LANCZOS)
        self._ball_cache[key] = spr
        return spr

    def _draw_trails(self, image, entities, s):
        overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
        od = ImageDraw.Draw(overlay)
        steps = max(3, int(7 * self.detail))
        for ent in entities:
            color = BALL_COLORS[int(ent.get("generation", 0)) % len(BALL_COLORS)]
            x, y = float(ent["x"]), float(ent["y"])
            vx, vy = float(ent.get("vx", 0)), float(ent.get("vy", 0))
            speed = math.hypot(vx, vy)
            if speed <= 240:
                continue
            rad = float(ent.get("radius", 15))
            span = min(0.085, 0.04 + speed / 26000)
            for k in range(steps, 0, -1):
                f = k / steps
                tx, ty = x - vx * span * f, y - vy * span * f
                tr = max(1.5, rad * (1 - 0.72 * f))
                od.ellipse([(tx - tr) * s, (ty - tr) * s,
                            (tx + tr) * s, (ty + tr) * s],
                           fill=color + (int(96 * (1 - f) + 10),))
        image.paste(overlay, (0, 0), overlay)

    # -- robot mover --------------------------------------------------
    def _draw_robot(self, img, angle, t, s):
        d = ImageDraw.Draw(img, "RGBA")
        ux, uy = math.cos(angle), math.sin(angle)
        px, py = -uy, ux
        # soft arm shadow on the floor (offset down-right)
        for off in (-13, 13):
            x0, y0 = CX + 46 * ux + off * px + 7, CY + 46 * uy + off * py + 10
            x1, y1 = CX + 438 * ux + off * px + 7, CY + 438 * uy + off * py + 10
            d.line([x0 * s, y0 * s, x1 * s, y1 * s], fill=(0, 0, 0, 90),
                   width=max(1, int(17 * s)))
        # twin rails: dark body, steel face, top highlight stripe
        for off, col, width in [(-13, (22, 30, 42), 17), (13, (22, 30, 42), 17),
                                (-13, STEEL, 11), (13, STEEL, 11),
                                (-16, STEEL_PALE, 3), (10, STEEL_PALE, 3)]:
            x0, y0 = CX + 46 * ux + off * px, CY + 46 * uy + off * py
            x1, y1 = CX + 438 * ux + off * px, CY + 438 * uy + off * py
            d.line([x0 * s, y0 * s, x1 * s, y1 * s], fill=col,
                   width=max(1, int(width * s)))
        # glowing energy conduit down the sensor centreline, dashes
        # travelling outward with time (presentation only)
        dash = 26
        start = 58 + (t * 130) % (dash * 2)
        rr = start
        while rr < 432:
            x0, y0 = CX + rr * ux, CY + rr * uy
            x1, y1 = CX + min(rr + dash, 438) * ux, CY + min(rr + dash, 438) * uy
            d.line([x0 * s, y0 * s, x1 * s, y1 * s], fill=CYAN + (150,),
                   width=max(1, int(4 * s)))
            d.line([x0 * s, y0 * s, x1 * s, y1 * s], fill=(225, 252, 255, 220),
                   width=max(1, int(1.6 * s)))
            rr += dash * 2
        for rr in range(90, 430, 42):
            x, y = CX + rr * ux, CY + rr * uy
            d.line([(x - 16 * px) * s, (y - 16 * py) * s,
                    (x + 16 * px) * s, (y + 16 * py) * s],
                   fill=(30, 40, 56), width=max(1, int(10 * s)))
            d.line([(x - 16 * px) * s, (y - 16 * py) * s,
                    (x + 16 * px) * s, (y + 16 * py) * s],
                   fill=STEEL_LIGHT, width=max(1, int(4 * s)))
            _glow(d, x, y, 4, CYAN, s, layers=2, peak=90)
            d.ellipse([(x - 3.4) * s, (y - 3.4) * s, (x + 3.4) * s, (y + 3.4) * s],
                      fill=(225, 252, 255))
        # spiked gear wheel riding the arm at r=330 (geometry unchanged)
        gx, gy = CX + 330 * ux, CY + 330 * uy
        gear_r, teeth = 76.0, 16
        rot = -angle * 2.3 + t * 0.0
        d.ellipse([(gx - gear_r - 22) * s, (gy - gear_r - 10) * s,
                   (gx + gear_r + 36) * s, (gy + gear_r + 44) * s],
                  fill=(0, 0, 0, 95))
        for i in range(teeth):
            a = rot + 2 * math.pi * i / teeth
            hw = math.pi / teeth * 0.52
            b0 = (gx + gear_r * math.cos(a - hw), gy + gear_r * math.sin(a - hw))
            b1 = (gx + gear_r * math.cos(a + hw), gy + gear_r * math.sin(a + hw))
            tip = (gx + (gear_r + 30) * math.cos(a), gy + (gear_r + 30) * math.sin(a))
            mid = (gx + (gear_r + 2) * math.cos(a), gy + (gear_r + 2) * math.sin(a))
            light = 0.5 + 0.5 * math.cos(a + 2.2)
            base_col = _lerp((68, 84, 108), (220, 236, 250), light)
            d.polygon([(x * s, y * s) for x, y in (b0, b1, tip)],
                      fill=_shade(base_col, 0.7), outline=INK)
            d.polygon([(x * s, y * s) for x, y in (b0, mid, tip)],
                      fill=_lerp(base_col, STEEL_PALE, 0.5))
            d.line([tip[0] * s, tip[1] * s, mid[0] * s, mid[1] * s],
                   fill=(245, 252, 255), width=max(1, int(2 * s)))
        _disc_gradient(d, gx, gy, gear_r + 4, (150, 172, 198), (24, 32, 46), s)
        for rad, col, width in [(gear_r - 8, (16, 22, 34), 5),
                                (gear_r - 24, (120, 145, 172), 3),
                                (40, (18, 26, 40), 4)]:
            d.ellipse([(gx - rad) * s, (gy - rad) * s,
                       (gx + rad) * s, (gy + rad) * s],
                      outline=col, width=max(1, int(width * s)))
        d.arc([(gx - gear_r + 2) * s, (gy - gear_r + 2) * s,
               (gx + gear_r - 2) * s, (gy + gear_r - 2) * s],
              start=150, end=300, fill=(240, 250, 255, 170),
              width=max(1, int(4 * s)))
        # spokes + bolt holes with cyan pins
        for i in range(6):
            a = rot + 2 * math.pi * i / 6
            x, y = gx + 48 * math.cos(a), gy + 48 * math.sin(a)
            d.line([gx * s, gy * s, x * s, y * s], fill=(52, 66, 88),
                   width=max(1, int(13 * s)))
            d.ellipse([(x - 10) * s, (y - 10) * s, (x + 10) * s, (y + 10) * s],
                      fill=(10, 16, 26), outline=STEEL_LIGHT,
                      width=max(1, int(2 * s)))
            d.ellipse([(x - 3) * s, (y - 3) * s, (x + 3) * s, (y + 3) * s],
                      fill=CYAN)
        _disc_gradient(d, gx, gy, 22, (210, 228, 245), (70, 88, 112), s)
        _glow(d, gx, gy, 10, CORAL, s, layers=3, peak=100)
        _disc_gradient(d, gx, gy, 10, (255, 224, 205), CORAL, s, steps=10)
        d.ellipse([(gx - 10) * s, (gy - 10) * s, (gx + 10) * s, (gy + 10) * s],
                  outline=(255, 225, 205), width=max(1, int(2 * s)))

    def _panel(self, img, box, radius, top, bottom, s, outline=STEEL_PALE):
        """Rounded panel with vertical gradient + gloss, clipped."""
        x0, y0, x1, y1 = [v * s for v in box]
        wpx, hpx = max(2, int(x1 - x0)), max(2, int(y1 - y0))
        strip = Image.new("RGB", (1, 128))
        for y in range(128):
            strip.putpixel((0, y), _lerp(top, bottom, y / 127))
        panel = strip.resize((wpx, hpx)).convert("RGBA")
        pd = ImageDraw.Draw(panel, "RGBA")
        pd.ellipse([-wpx * 0.2, -hpx * 0.55, wpx * 0.75, hpx * 0.35],
                   fill=(255, 255, 255, 20))
        mask = Image.new("L", (wpx, hpx), 0)
        ImageDraw.Draw(mask).rounded_rectangle(
            [0, 0, wpx - 1, hpx - 1], radius=int(radius * s), fill=255)
        img.paste(panel, (int(x0), int(y0)), mask)
        d = ImageDraw.Draw(img, "RGBA")
        d.rounded_rectangle([x0, y0, x1, y1], radius=int(radius * s),
                            outline=outline, width=max(1, int(3.5 * s)))
        d.arc([x0 + 3 * s, y0 + 3 * s, x1 - 3 * s, y1 - 3 * s],
              start=160, end=285, fill=(255, 255, 255, 130),
              width=max(1, int(2 * s)))

    def _draw_robot_body(self, img, angle, t, s):
        d = ImageDraw.Draw(img, "RGBA")
        # layered soft shadow + floor glow under the robot
        for rr, alpha in [(104, 40), (90, 70), (78, 95)]:
            d.ellipse([(CX - rr) * s, (CY + 62 - rr * 0.42) * s,
                       (CX + rr) * s, (CY + 62 + rr * 0.42) * s],
                      fill=(0, 0, 0, alpha))
        _glow(d, CX, CY + 70, 52, CYAN, s, layers=3, peak=34)
        # shoulder spikes (identity preserved, faceted)
        for side in (-1, 1):
            for k in range(3):
                bx = CX + side * (62 + k * 4)
                by = CY - 6 + k * 26
                tip = (CX + side * 118, by - 16)
                d.polygon([(bx * s, (by - 13) * s), (bx * s, (by + 13) * s),
                           (tip[0] * s, tip[1] * s)],
                          fill=_shade(STEEL_LIGHT, 0.78), outline=INK)
                d.polygon([(bx * s, (by - 13) * s), (bx * s, by * s),
                           (tip[0] * s, tip[1] * s)], fill=STEEL_PALE)
        # neck
        d.rounded_rectangle([(CX - 20) * s, (CY - 30) * s,
                             (CX + 20) * s, (CY - 8) * s],
                            radius=int(6 * s), fill=(30, 40, 56),
                            outline=(120, 150, 180), width=max(1, int(2 * s)))
        # torso + inner chest panel (same silhouette)
        self._panel(img, (CX - 68, CY - 18, CX + 68, CY + 96), 26,
                    (72, 92, 120), (30, 40, 58), s)
        d = ImageDraw.Draw(img, "RGBA")
        self._panel(img, (CX - 52, CY - 2, CX + 52, CY + 80), 18,
                    (25, 37, 56), (10, 16, 28), s, outline=(110, 150, 185))
        d = ImageDraw.Draw(img, "RGBA")
        # chest vents + screws
        for side in (-1, 1):
            for k in range(3):
                y = CY + 14 + k * 9
                d.line([(CX + side * 34) * s, y * s, (CX + side * 46) * s, y * s],
                       fill=(130, 200, 230, 110), width=max(1, int(2.4 * s)))
            for (x, y) in [(CX + side * 58, CY - 8), (CX + side * 58, CY + 86)]:
                d.ellipse([(x - 4) * s, (y - 4) * s, (x + 4) * s, (y + 4) * s],
                          fill=(18, 26, 40), outline=STEEL_LIGHT,
                          width=max(1, int(1.6 * s)))
                d.line([(x - 2.4) * s, y * s, (x + 2.4) * s, y * s],
                       fill=STEEL_PALE, width=max(1, int(1.4 * s)))
        # chest core: pulsing glow, rotating tick ring (presentation)
        pulse = 0.5 + 0.5 * math.sin(t * 6.0)
        core_r = 17 + 3 * pulse
        _glow(d, CX, CY + 38, core_r + 6, CYAN, s, layers=4, peak=72)
        for i in range(12):
            a = t * 1.4 + 2 * math.pi * i / 12
            x0, y0 = CX + 27 * math.cos(a), CY + 38 + 27 * math.sin(a)
            x1, y1 = CX + 32 * math.cos(a), CY + 38 + 32 * math.sin(a)
            d.line([x0 * s, y0 * s, x1 * s, y1 * s], fill=CYAN + (170,),
                   width=max(1, int(2.4 * s)))
        _disc_gradient(d, CX, CY + 38, core_r, (240, 254, 255), CYAN, s, steps=12)
        d.ellipse([(CX - core_r) * s, (CY + 38 - core_r) * s,
                   (CX + core_r) * s, (CY + 38 + core_r) * s],
                  outline=(210, 250, 255), width=max(1, int(2.5 * s)))
        for i, col in enumerate(BALL_COLORS[:4]):
            x = CX - 36 + i * 24
            _glow(d, x, CY + 74, 6, col, s, layers=2, peak=80)
            d.ellipse([(x - 6) * s, (CY + 68) * s, (x + 6) * s, (CY + 80) * s],
                      fill=col, outline=(255, 255, 255, 160),
                      width=max(1, int(1.4 * s)))
            d.ellipse([(x - 3) * s, (CY + 70) * s, (x - 0.5) * s, (CY + 72.5) * s],
                      fill=(255, 255, 255, 220))
        # head dome + face (same silhouette)
        self._panel(img, (CX - 58, CY - 112, CX + 58, CY - 22), 30,
                    (90, 112, 142), (40, 52, 72), s)
        d = ImageDraw.Draw(img, "RGBA")
        self._panel(img, (CX - 44, CY - 98, CX + 44, CY - 38), 20,
                    (16, 32, 52), (5, 10, 20), s, outline=(110, 190, 225))
        d = ImageDraw.Draw(img, "RGBA")
        # face glass streak
        d.polygon([((CX - 38) * s, (CY - 94) * s), ((CX - 14) * s, (CY - 94) * s),
                   ((CX - 30) * s, (CY - 44) * s), ((CX - 42) * s, (CY - 44) * s)],
                  fill=(190, 235, 255, 34))
        # eyes track the arm direction slightly; blink-free glow eyes
        ex = 7 * math.cos(angle)
        ey = 4 * math.sin(angle)
        for side in (-1, 1):
            x, y = CX + side * 22 + ex, CY - 72 + ey
            _glow(d, x, y, 9, CYAN, s, layers=4, peak=88)
            _disc_gradient(d, x, y, 7.5, (245, 255, 255), CYAN, s, steps=8)
            d.ellipse([(x - 3) * s, (y - 4.5) * s, (x - 0.5) * s, (y - 2) * s],
                      fill=(255, 255, 255))
        d.arc([(CX - 18) * s, (CY - 62) * s, (CX + 18) * s, (CY - 34) * s],
              start=15, end=165, fill=CYAN, width=max(1, int(4.5 * s)))
        d.arc([(CX - 18) * s, (CY - 62) * s, (CX + 18) * s, (CY - 34) * s],
              start=35, end=120, fill=(230, 252, 255), width=max(1, int(1.8 * s)))
        # antenna + ear discs
        d.line([CX * s, (CY - 112) * s, CX * s, (CY - 146) * s],
               fill=STEEL_LIGHT, width=max(1, int(5 * s)))
        _glow(d, CX, CY - 153, 9, CORAL, s, layers=3, peak=110)
        _disc_gradient(d, CX, CY - 153, 9, (255, 230, 210), CORAL, s, steps=10)
        d.ellipse([(CX - 9) * s, (CY - 162) * s, (CX + 9) * s, (CY - 144) * s],
                  outline=(255, 228, 208), width=max(1, int(2 * s)))
        for side in (-1, 1):
            x = CX + side * 62
            _disc_gradient(d, x, CY - 69, 13, (205, 224, 242), (56, 72, 96), s,
                           steps=10)
            d.ellipse([(x - 13) * s, (CY - 82) * s, (x + 13) * s, (CY - 56) * s],
                      outline=STEEL_PALE, width=max(1, int(2.5 * s)))
            _glow(d, x, CY - 69, 5, CYAN, s, layers=2, peak=100)
            d.ellipse([(x - 5) * s, (CY - 74) * s, (x + 5) * s, (CY - 64) * s],
                      fill=(220, 252, 255))

    # -- frame --------------------------------------------------------
    def draw_frame(self, image, frame):
        w, h = image.size
        s = w / W
        image.paste(self._background(w, h), (0, 0))
        t = float(frame.get("time_s", 0.0))
        angle = frame.get("blade_angle")
        state = frame.get("state", "running")
        if angle is not None and state != "post_burst":
            self._draw_robot(image, float(angle), t, s)
        entities = frame.get("entities", [])
        self._draw_trails(image, entities, s)
        for ent in entities:
            color = BALL_COLORS[int(ent.get("generation", 0)) % len(BALL_COLORS)]
            spr = self._ball_sprite(float(ent.get("radius", 15)), color, s)
            x, y = float(ent["x"]) * s, float(ent["y"]) * s
            image.paste(spr, (int(x - spr.width / 2), int(y - spr.height / 2)), spr)
        if angle is not None and state != "post_burst":
            self._draw_robot_body(image, float(angle), t, s)
        if state == "post_burst":
            self._draw_burst(image, frame, s)

    def _draw_burst(self, image, frame, s):
        d = ImageDraw.Draw(image, "RGBA")
        t = float(frame.get("time_s", 0.0))
        bt = self._burst_time if self._burst_time is not None else t
        age = max(0.0, t - bt)
        fade = max(0.0, 1 - age * 0.55)
        # rim flash + double shock rings
        for ring_r, col, width, a0 in [(R + age * 260, CYAN, 7, 210),
                                       (R + age * 180, CORAL, 4, 150),
                                       (R + age * 340, STEEL_PALE, 3, 120)]:
            alpha = int(a0 * fade)
            if alpha > 0:
                d.ellipse([(CX - ring_r) * s, (CY - ring_r) * s,
                           (CX + ring_r) * s, (CY + ring_r) * s],
                          outline=col + (alpha,), width=max(1, int(width * s)))
        rng = random.Random(99)
        shards = int(110 * self.detail)
        for i in range(shards):
            a = rng.uniform(0, 2 * math.pi)
            dist = R + age * rng.uniform(120, 460)
            x, y = CX + dist * math.cos(a), CY + dist * math.sin(a)
            size = rng.uniform(9, 36)
            rot = a + age * rng.uniform(-3.4, 3.4)
            pts = [(x + size * math.cos(rot + k * 2.4),
                    y + size * 0.45 * math.sin(rot + k * 2.4)) for k in range(3)]
            col = STEEL_LIGHT if i % 3 else (CYAN if i % 2 else CORAL)
            alpha = max(0, int(235 * fade))
            d.polygon([(px * s, py * s) for px, py in pts],
                      fill=col + (alpha,), outline=(10, 14, 22, 160))
            mid = ((pts[0][0] + pts[1][0]) / 2, (pts[0][1] + pts[1][1]) / 2)
            d.polygon([(px * s, py * s) for px, py in (pts[0], mid, pts[2])],
                      fill=_lerp(col, (255, 255, 255), 0.55) + (alpha,))
        # sparks + candy confetti dots
        for i in range(int(70 * self.detail)):
            a = rng.uniform(0, 2 * math.pi)
            dist = R + age * rng.uniform(200, 560)
            x, y = CX + dist * math.cos(a), CY + dist * math.sin(a)
            ln = rng.uniform(10, 30)
            col = BALL_COLORS[i % len(BALL_COLORS)] if i % 3 == 0 else (255, 240, 210)
            d.line([(x - ln * math.cos(a)) * s, (y - ln * math.sin(a)) * s,
                    x * s, y * s], fill=col + (max(0, int(220 * fade)),),
                   width=max(1, int(2.4 * s)))
            if i % 2 == 0:
                d.ellipse([(x - 3.4) * s, (y - 3.4) * s,
                           (x + 3.4) * s, (y + 3.4) * s],
                          fill=col + (max(0, int(230 * fade)),))
