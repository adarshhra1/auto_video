"""Bounce Tower Disc theme (polished).

Violet carnival tower: glossy stacked bounce discs and a brass pole
behind the play plane, string lights on the collar, and a floor hammer
whose striking plate top face is exactly the baked bottom_hammer sensor
segment (x-150..x+150 at the mover y; nothing of the head rises above
that line).  Touching the plate splits a ball (sensor only).  Discs are
non-colliding backdrop; the collider stays the circular wall_segments
chamber.  Bake-only; asset_detail.level scales decor.
"""

from __future__ import annotations

import math
import random

from PIL import Image, ImageDraw, ImageFilter

W, H = 1080, 1920
CONFIG = {
    'kind': 'bounce-tower-disc',
    'mechanic': 'bottom_hammer',
    'seed': 117,
    'background': '#0B0A18',
    'glow': '#2A2050',
    'rim': '#4A3E8C',
    'rim_light': '#D8D2FF',
    'accent': '#FFD640',
    'accent2': '#FF7AC2',
    'generation_colors': ['#FFD640', '#FF7AC2', '#64E0FF', '#92FFAA', '#FF8A5C'],
}


def _rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _lerp(a, b, t):
    t = max(0.0, min(1.0, t))
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


INK = (6, 9, 16)


def _shade(col, f):
    """f<1 darken toward ink, f>1 lighten toward white."""
    return _lerp(col, INK, 1 - f) if f < 1 else _lerp(col, (255, 255, 255), f - 1)


BG = _rgb(CONFIG["background"])
GLOW = _rgb(CONFIG["glow"])
RIM = _rgb(CONFIG["rim"])
RIM_LIGHT = _rgb(CONFIG["rim_light"])
ACCENT = _rgb(CONFIG["accent"])
ACCENT2 = _rgb(CONFIG["accent2"])
BALL_COLORS = [_rgb(c) for c in CONFIG["generation_colors"]]


def _glow(d, x, y, r, col, s, layers=4, peak=90):
    for i in range(layers, 0, -1):
        rr = r * (1 + 0.55 * i)
        d.ellipse([(x - rr) * s, (y - rr) * s, (x + rr) * s, (y + rr) * s],
                  fill=col + (int(peak * (1 - i / (layers + 1))),))


def _disc_gradient(d, cx, cy, r, inner, outer, s, steps=20, light=(-0.35, -0.4)):
    """Concentric discs, centre drifting toward the top-left key light."""
    for i in range(steps, 0, -1):
        f = i / steps
        rr = r * f
        ox, oy = light[0] * r * (1 - f), light[1] * r * (1 - f)
        d.ellipse([(cx + ox - rr) * s, (cy + oy - rr) * s,
                   (cx + ox + rr) * s, (cy + oy + rr) * s],
                  fill=_lerp(inner, outer, f ** 0.8))


class Theme:
    def __init__(self, spec, meta, events):
        self.spec = spec or {}
        self.meta = meta or {}
        self.events = events or []
        sim = self.spec.get("simulation", {})
        chamber = next((c for c in sim.get("colliders", [])
                        if isinstance(c, dict) and c.get("id") == "chamber"), {})
        center = chamber.get("center") or {}
        self.cx = float(center.get("x", 540))
        self.cy = float(center.get("y", 960))
        self.R = float(chamber.get("inner_radius_px", 460))
        sensor = next((x for x in sim.get("sensors", [])
                       if isinstance(x, dict) and x.get("id") == "blade"), {})
        self.blade_inner = float(sensor.get("inner_radius_px", 40))
        self.blade_outer = float(sensor.get("outer_radius_px", self.R))
        self.blade_outer = min(max(self.blade_outer, 200.0), self.R)
        detail = (self.spec.get("visual_design") or {}).get("asset_detail") or {}
        raw = float(detail.get("level", 1.0)) if isinstance(detail, dict) else 1.0
        self.detail = max(0.3, min(2.5, raw))
        self._bg_cache = {}
        self._ball_cache = {}
        self._burst_time = None
        for ev in self.events:
            if isinstance(ev, dict) and ev.get("type") in (
                    "burst", "burst_trigger", "payoff_trigger"):
                self._burst_time = float(ev.get("time_s", ev.get("time", 0)) or 0)
                break

    # -- helpers -----------------------------------------------------
    def _pt(self, r, a, cx=None, cy=None):
        return ((self.cx if cx is None else cx) + r * math.cos(a),
                (self.cy if cy is None else cy) + r * math.sin(a))

    @staticmethod
    def _circ(d, x, y, r, s, **kw):
        d.ellipse([(x - r) * s, (y - r) * s, (x + r) * s, (y + r) * s], **kw)

    @staticmethod
    def _line(d, pts, s, **kw):
        d.line([(x * s, y * s) for x, y in pts], **kw)

    @staticmethod
    def _poly(d, pts, s, **kw):
        d.polygon([(x * s, y * s) for x, y in pts], **kw)

    def _arc(self, d, r, start, end, s, fill, width, cx=None, cy=None):
        cx = self.cx if cx is None else cx
        cy = self.cy if cy is None else cy
        d.arc([(cx - r) * s, (cy - r) * s, (cx + r) * s, (cy + r) * s],
              math.degrees(start), math.degrees(end),
              fill=fill, width=max(1, int(width * s)))

    def _bolt(self, d, x, y, r, s, col=None, glow_col=None):
        col = col or RIM_LIGHT
        self._circ(d, x, y, r, s, fill=_shade(RIM, 0.45), outline=col,
                   width=max(1, int(2 * s)))
        hexpts = [(x + r * 0.52 * math.cos(k * math.pi / 3 + 0.3),
                   y + r * 0.52 * math.sin(k * math.pi / 3 + 0.3))
                  for k in range(6)]
        self._poly(d, hexpts, s, fill=INK)
        self._circ(d, x - r * 0.38, y - r * 0.38, max(1.2, r * 0.22), s,
                   fill=(245, 252, 255, 200))
        if glow_col is not None:
            _glow(d, x, y, r * 0.4, glow_col, s, layers=3, peak=110)
            self._circ(d, x, y, r * 0.34, s, fill=_shade(glow_col, 1.55))

    def _collar(self, d, s, width=30, bolts=28, bolt_glow_every=0):
        """Bevelled metallic chamber collar outside the R collider."""
        R = self.R
        for rr, col, wd in [(R + width + 12, _shade(RIM, 0.3), 26),
                            (R + width, _shade(RIM, 0.55), 22),
                            (R + width * 0.62, RIM, width * 0.62),
                            (R + width * 0.34, _shade(RIM, 1.35), width * 0.34),
                            (R + 7, RIM_LIGHT, 6),
                            (R + 2, _shade(RIM, 0.5), 5)]:
            self._circ(d, self.cx, self.cy, rr, s, outline=col,
                       width=max(1, int(wd * s)))
        # key-light arc top-left, occlusion arc bottom-right
        self._arc(d, R + width * 0.55, math.radians(140), math.radians(320),
                  s, (250, 253, 255, 150), 5)
        self._arc(d, R + width * 0.55, math.radians(15), math.radians(125),
                  s, (0, 0, 0, 120), 6)
        # inner rim shadow for depth, just inside the collider
        self._circ(d, self.cx, self.cy, R - 5, s, outline=(0, 0, 0, 110),
                   width=max(1, int(14 * s)))
        self._arc(d, R - 12, math.radians(150), math.radians(300), s,
                  RIM_LIGHT + (80,), 4)
        if bolts:
            n = max(8, int(bolts * self.detail)) if self.detail < 1 else bolts
            for i in range(n):
                a = 2 * math.pi * i / n
                x, y = self._pt(R + width * 0.55, a)
                gc = ACCENT if bolt_glow_every and i % bolt_glow_every == 0 else None
                self._bolt(d, x, y, 8, s, glow_col=gc)

    def _backdrop(self, w, h, nebula):
        s = w / W
        strip = Image.new("RGB", (1, 256))
        top = _lerp(BG, GLOW, 0.85)
        for y in range(256):
            f = y / 255
            col = _lerp(top, BG, f / 0.55) if f < 0.55 else \
                _lerp(BG, _shade(BG, 0.45), (f - 0.55) / 0.45)
            strip.putpixel((0, y), col)
        img = strip.resize((w, h))
        neb = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        nd = ImageDraw.Draw(neb)
        for (x, y, r, col, a) in nebula:
            nd.ellipse([(x - r) * s, (y - r) * s, (x + r) * s, (y + r) * s],
                       fill=col + (a,))
        neb = neb.filter(ImageFilter.GaussianBlur(max(1, int(90 * s))))
        return Image.alpha_composite(img.convert("RGBA"), neb).convert("RGB")

    def _particles(self, d, s, count, col, seed, rmin=1.2, rmax=2.8,
                   sparkle_every=0, clear=None):
        rng = random.Random(seed)
        clear = self.R + 84 if clear is None else clear
        for i in range(int(count * self.detail)):
            x, y = rng.uniform(0, W), rng.uniform(0, H)
            if math.hypot(x - self.cx, y - self.cy) < clear:
                continue
            a = rng.randint(26, 150)
            rr = rng.uniform(rmin, rmax)
            self._circ(d, x, y, rr, s, fill=col + (a,))
            if sparkle_every and i % sparkle_every == 0:
                ln = 9
                self._line(d, [(x - ln, y), (x + ln, y)], s,
                           fill=col + (90,), width=max(1, int(s)))
                self._line(d, [(x, y - ln), (x, y + ln)], s,
                           fill=col + (90,), width=max(1, int(s)))

    def _floor(self, d, s, inner, outer, rings=(395, 330, 255, 175, 105),
               spokes=24, tick_r=384, tick_n=56):
        _disc_gradient(d, self.cx, self.cy, self.R, inner, outer, s,
                       steps=26, light=(-0.16, -0.2))
        for i in range(12):
            if i % 2:
                continue
            d.pieslice([(self.cx - 398) * s, (self.cy - 428) * s,
                        (self.cx + 398) * s, (self.cy + 428) * s],
                       start=i * 30, end=i * 30 + 30,
                       fill=RIM_LIGHT + (9,))
        for rr in rings:
            self._circ(d, self.cx, self.cy, rr, s,
                       outline=ACCENT + (44,), width=max(1, int(2 * s)))
            self._arc(d, rr, math.radians(160), math.radians(290), s,
                      RIM_LIGHT + (80,), 2)
        if spokes:
            for i in range(spokes):
                a = 2 * math.pi * i / spokes
                self._line(d, [self._pt(96, a), self._pt(398, a)], s,
                           fill=ACCENT + (26,), width=max(1, int(2 * s)))
        ticks = int(tick_n * self.detail)
        for i in range(ticks):
            a = 2 * math.pi * i / max(1, ticks)
            self._line(d, [self._pt(tick_r - 12, a), self._pt(tick_r, a)], s,
                       fill=ACCENT + (70 if i % 4 else 135,),
                       width=max(1, int(2 * s)))

    # -- balls / trails / burst --------------------------------------
    def _ball_sprite(self, radius, color, s):
        r = max(3, int(round(radius * s)))
        key = (r, color)
        if key in self._ball_cache:
            return self._ball_cache[key]
        ss = 4
        pad = max(6, int(r * 0.85))
        size = (r + pad) * 2
        big = Image.new("RGBA", (size * ss, size * ss), (0, 0, 0, 0))
        d = ImageDraw.Draw(big)
        c = size * ss / 2
        rr = r * ss
        for i in range(5, 0, -1):
            gr = rr + pad * ss * i / 5
            d.ellipse([c - gr, c - gr, c + gr, c + gr],
                      fill=color + (int(7 + 6 * (5 - i)),))
        d.ellipse([c - rr, c - rr + 3 * ss, c + rr, c + rr + 3 * ss],
                  fill=(0, 0, 0, 95))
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
        d.arc([c - rr * 0.86, c - rr * 0.86, c + rr * 0.86, c + rr * 0.86],
              start=25, end=140,
              fill=_lerp(color, (255, 255, 255), 0.55) + (170,),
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

    def draw_frame(self, image, frame):
        w, h = image.size
        s = w / W
        image.paste(self._background(w, h), (0, 0))
        state = frame.get("state", "running")
        if state != "post_burst":
            self._draw_mover(image, s, frame)
        entities = frame.get("entities", [])
        self._draw_trails(image, entities, s)
        for ent in entities:
            color = BALL_COLORS[int(ent.get("generation", 0)) % len(BALL_COLORS)]
            spr = self._ball_sprite(float(ent.get("radius", 15)), color, s)
            x, y = float(ent["x"]) * s, float(ent["y"]) * s
            image.paste(spr, (int(x - spr.width / 2), int(y - spr.height / 2)), spr)
        if state == "post_burst":
            self._draw_burst(image, frame, s)

    def _draw_burst(self, image, frame, s):
        d = ImageDraw.Draw(image, "RGBA")
        t = float(frame.get("time_s", 0.0))
        bt = self._burst_time if self._burst_time is not None else t
        age = max(0.0, t - bt)
        fade = max(0.0, 1 - age * 0.55)
        for ring_r, col, width, a0 in [(self.R + age * 260, ACCENT, 7, 210),
                                       (self.R + age * 180, ACCENT2, 4, 150),
                                       (self.R + age * 340, RIM_LIGHT, 3, 120)]:
            alpha = int(a0 * fade)
            if alpha > 0:
                self._circ(d, self.cx, self.cy, ring_r, s,
                           outline=col + (alpha,),
                           width=max(1, int(width * s)))
        rng = random.Random(CONFIG["seed"] + 99)
        for i in range(int(110 * self.detail)):
            a = rng.uniform(0, 2 * math.pi)
            dist = self.R + age * rng.uniform(120, 460)
            x, y = self._pt(dist, a)
            size = rng.uniform(9, 36)
            rot = a + age * rng.uniform(-3.4, 3.4)
            pts = [(x + size * math.cos(rot + k * 2.4),
                    y + size * 0.45 * math.sin(rot + k * 2.4)) for k in range(3)]
            col = self._burst_color(i)
            alpha = max(0, int(235 * fade))
            self._poly(d, pts, s, fill=col + (alpha,),
                       outline=(10, 14, 22, 160))
            mid = ((pts[0][0] + pts[1][0]) / 2, (pts[0][1] + pts[1][1]) / 2)
            self._poly(d, [pts[0], mid, pts[2]], s,
                       fill=_lerp(col, (255, 255, 255), 0.55) + (alpha,))
        for i in range(int(70 * self.detail)):
            a = rng.uniform(0, 2 * math.pi)
            dist = self.R + age * rng.uniform(200, 560)
            x, y = self._pt(dist, a)
            ln = rng.uniform(10, 30)
            col = BALL_COLORS[i % len(BALL_COLORS)] if i % 3 == 0 else (255, 240, 210)
            self._line(d, [(x - ln * math.cos(a), y - ln * math.sin(a)), (x, y)],
                       s, fill=col + (max(0, int(220 * fade)),),
                       width=max(1, int(2.4 * s)))
            if i % 2 == 0:
                self._circ(d, x, y, 3.4, s,
                           fill=col + (max(0, int(230 * fade)),))

    def _burst_color(self, i):
        return RIM_LIGHT if i % 3 else (ACCENT if i % 2 else ACCENT2)


    # -- background ---------------------------------------------------
    def _background(self, w, h):
        if (w, h) in self._bg_cache:
            return self._bg_cache[(w, h)]
        s = w / W
        img = self._backdrop(w, h, [
            (self.cx, self.cy, 640, (52, 38, 110), 130),
            (160, 260, 320, (96, 40, 110), 62),
            (930, 300, 300, (24, 70, 120), 60),
            (920, 1660, 360, (110, 66, 20), 50),
            (150, 1680, 300, (30, 90, 70), 46)])
        d = ImageDraw.Draw(img, "RGBA")
        self._particles(d, s, 280, (225, 218, 255), CONFIG["seed"],
                        sparkle_every=37)
        self._floor(d, s, _lerp(GLOW, ACCENT2, 0.14), _shade(BG, 0.7))
        # confetti flecks etched on the floor (detail-scaled)
        rng = random.Random(CONFIG["seed"] + 5)
        for i in range(int(90 * self.detail)):
            a, r = rng.uniform(0, 2 * math.pi), 430 * math.sqrt(rng.random())
            x, y = self._pt(r, a)
            col = BALL_COLORS[i % len(BALL_COLORS)]
            self._circ(d, x, y, rng.uniform(2, 4.5), s, fill=col + (70,))
        self._tower(d, s)
        self._collar(d, s, width=30, bolts=0)
        self._string_lights(d, s)
        self._bg_cache[(w, h)] = img
        return img

    def _string_lights(self, d, s):
        n = max(16, int(36 * min(1.6, self.detail)))
        for i in range(n):
            a = 2 * math.pi * i / n
            x, y = self._pt(self.R + 17, a)
            col = BALL_COLORS[i % len(BALL_COLORS)]
            _glow(d, x, y, 7, col, s, layers=3, peak=115)
            self._circ(d, x, y, 8, s, fill=_shade(col, 0.75),
                       outline=(255, 255, 255, 210), width=max(1, int(2 * s)))
            self._circ(d, x - 2.6, y - 2.6, 2.4, s, fill=(255, 255, 255, 235))

    def _tower(self, d, s):
        """Stacked glossy discs on a brass pole, behind the play plane."""
        # pole with shadow + highlight
        self._line(d, [(self.cx + 8, self.cy - 330), (self.cx + 8, self.cy + 330)],
                   s, fill=(0, 0, 0, 100), width=max(1, int(26 * s)))
        self._line(d, [(self.cx, self.cy - 330), (self.cx, self.cy + 330)], s,
                   fill=_shade(ACCENT, 0.55), width=max(1, int(20 * s)))
        self._line(d, [(self.cx - 5, self.cy - 330), (self.cx - 5, self.cy + 330)],
                   s, fill=_shade(ACCENT, 1.45), width=max(1, int(5 * s)))
        _glow(d, self.cx, self.cy - 348, 20, ACCENT, s, layers=4, peak=120)
        _disc_gradient(d, self.cx, self.cy - 348, 19, (255, 250, 220), ACCENT,
                       s, steps=12)
        self._circ(d, self.cx - 6, self.cy - 355, 5, s, fill=(255, 255, 255))
        for i, (r, y) in enumerate([(228, -218), (182, -66), (136, 86), (96, 222)]):
            col = BALL_COLORS[i % len(BALL_COLORS)]
            cy = self.cy + y
            # soft shadow, thick rim, glossy top face
            d.ellipse([(self.cx - r) * s, (cy - 16) * s,
                       (self.cx + r) * s, (cy + 44) * s], fill=(0, 0, 0, 105))
            d.ellipse([(self.cx - r) * s, (cy - 30) * s,
                       (self.cx + r) * s, (cy + 42) * s],
                      fill=_shade(col, 0.42), outline=_shade(col, 0.3),
                      width=max(1, int(3 * s)))
            for k in range(9):  # fluted side wall of the disc
                fx = self.cx - r * 0.88 + k * r * 0.22
                fy = cy + 6 + 30 * math.sqrt(max(0.0, 1 - ((fx - self.cx) / r) ** 2))
                self._line(d, [(fx, fy - 22), (fx, fy)], s,
                           fill=_shade(col, 0.62) + (170,),
                           width=max(1, int(5 * s)))
            d.ellipse([(self.cx - r) * s, (cy - 42) * s,
                       (self.cx + r) * s, (cy + 22) * s],
                      fill=_lerp(col, BG, 0.28), outline=_shade(col, 1.25),
                      width=max(1, int(4 * s)))
            d.ellipse([(self.cx - r * 0.82) * s, (cy - 34) * s,
                       (self.cx + r * 0.82) * s, (cy + 14) * s],
                      fill=_lerp(col, BG, 0.45), outline=col + (170,),
                      width=max(1, int(3 * s)))
            # sheen arc + rim studs
            d.arc([(self.cx - r * 0.94) * s, (cy - 40) * s,
                   (self.cx + r * 0.94) * s, (cy + 20) * s],
                  start=165, end=320, fill=(255, 255, 255, 190),
                  width=max(1, int(5 * s)))
            studs = max(6, int(14 * self.detail))
            for k in range(studs):
                a = 2 * math.pi * k / studs
                x = self.cx + r * 0.91 * math.cos(a)
                yy = cy - 10 + 27 * math.sin(a)
                self._circ(d, x, yy, 4.5, s, fill=_shade(col, 1.5))
            _glow(d, self.cx, cy - 10, r * 0.34, col, s, layers=2, peak=34)

    # -- mover: hammer, striking face = sensor segment ----------------
    def _draw_mover(self, img, s, frame):
        d = ImageDraw.Draw(img, "RGBA")
        movers = {m.get("id"): m for m in frame.get("movers") or []}
        m = movers.get("hammer") or {}
        x = float(m.get("x", self.cx))
        y = float(m.get("y", self.cy + self.R - 70))
        # guide rails + base housing behind the head (backdrop dressing)
        for sign in (-1, 1):
            rx = x + sign * 196
            self._line(d, [(rx, self.cy + 120), (rx, self.cy + self.R + 6)], s,
                       fill=_shade(RIM, 0.55), width=max(1, int(20 * s)))
            self._line(d, [(rx - 5, self.cy + 120), (rx - 5, self.cy + self.R + 6)],
                       s, fill=RIM_LIGHT + (110,), width=max(1, int(4 * s)))
            for k in range(5):
                yy = self.cy + 170 + k * 66
                self._bolt(d, rx, yy, 7, s)
        # pistons + springs below the head
        for sign in (-1, 1):
            px = x + sign * 104
            self._line(d, [(px, y + 66), (px, self.cy + self.R + 24)], s,
                       fill=_shade(RIM, 0.5), width=max(1, int(34 * s)))
            self._line(d, [(px - 8, y + 66), (px - 8, self.cy + self.R + 24)], s,
                       fill=RIM_LIGHT + (120,), width=max(1, int(6 * s)))
            coils = max(3, int(6 * self.detail))
            for k in range(coils):
                yy = y + 92 + k * 30
                if yy > self.cy + self.R + 6:
                    break
                self._line(d, [(px - 30, yy), (px + 30, yy + 15)], s,
                           fill=_shade(ACCENT2, 0.85), width=max(1, int(8 * s)))
                self._line(d, [(px - 30, yy - 3), (px + 30, yy + 12)], s,
                           fill=_shade(ACCENT2, 1.45), width=max(1, int(3 * s)))
        # head shadow, then body: top face exactly at y, width exactly 300
        d.rounded_rectangle([(x - 150) * s, (y + 14) * s, (x + 150) * s,
                             (y + 96) * s], radius=22 * s, fill=(0, 0, 0, 115))
        d.rounded_rectangle([(x - 150) * s, y * s, (x + 150) * s, (y + 84) * s],
                            radius=20 * s, fill=_shade(RIM, 0.72),
                            outline=RIM_LIGHT, width=max(1, int(4 * s)))
        d.rectangle([(x - 150) * s, y * s, (x + 150) * s, (y + 26) * s],
                    fill=_shade(RIM, 1.18))
        # segmented candy striking pads; their top edge is the sensor line
        for i in range(6):
            x0 = x - 150 + i * 50
            col = BALL_COLORS[i % len(BALL_COLORS)]
            _glow(d, x0 + 25, y + 4, 16, col, s, layers=2, peak=52)
            d.rounded_rectangle([(x0 + 3) * s, y * s, (x0 + 47) * s,
                                 (y + 24) * s], radius=8 * s, fill=col,
                                outline=_shade(col, 0.45),
                                width=max(1, int(3 * s)))
            d.line([(x0 + 8) * s, (y + 4) * s, (x0 + 42) * s, (y + 4) * s],
                   fill=(255, 255, 255, 220), width=max(1, int(4 * s)))
        # face plate detail below the pads
        for i in range(5):
            bx = x - 120 + i * 60
            self._bolt(d, bx, y + 56, 9, s,
                       glow_col=ACCENT if i == 2 else None)
        self._line(d, [(x - 138, y + 34), (x + 138, y + 34)], s,
                   fill=RIM_LIGHT + (130,), width=max(1, int(3 * s)))

