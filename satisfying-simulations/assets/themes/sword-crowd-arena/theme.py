"""Sword Crowd Arena theme (polished).

Stadium arena: tiered crowd stands and pennants outside a white marble
ring with gold trim, radial arena floor, and a broad ceremonial sword.
The blade centreline is exactly the baked radial sensor segment
(inner_radius -> outer_radius along blade_angle) and the point ends at
outer_radius; touching it splits a ball (sensor only, never pushes).
Crowd and stands are non-colliding dressing; the collider stays the
circular wall_segments chamber.  Bake-only; asset_detail.level scales
decor (crowd density, particles, trails, burst).
"""

from __future__ import annotations

import math
import random

from PIL import Image, ImageDraw, ImageFilter

W, H = 1080, 1920
CONFIG = {
    'kind': 'sword-crowd-arena',
    'mechanic': 'radial',
    'seed': 168,
    'background': '#0C0A12',
    'glow': '#33284A',
    'rim': '#8C84B8',
    'rim_light': '#FFFFFF',
    'accent': '#FFC84D',
    'accent2': '#FF5C7A',
    'generation_colors': ['#FFC84D', '#FF5C7A', '#64E0FF', '#92FFAA', '#FFFFFF'],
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
            (self.cx, self.cy, 660, (64, 48, 104), 125),
            (150, 260, 330, (104, 52, 84), 58),
            (935, 280, 320, (44, 62, 120), 58),
            (920, 1660, 360, (96, 64, 24), 48),
            (150, 1680, 300, (30, 84, 74), 44)])
        d = ImageDraw.Draw(img, "RGBA")
        self._particles(d, s, 220, (240, 232, 255), CONFIG["seed"],
                        sparkle_every=47, clear=self.R + 150)
        self._floodlights(d, s)
        self._crowd(d, s)
        self._floor(d, s, _lerp(GLOW, ACCENT, 0.13), _shade(BG, 0.72),
                    tick_n=60)
        # arena centre medallion under the hub
        _disc_gradient(d, self.cx, self.cy, 92, _lerp(GLOW, ACCENT, 0.3),
                       _shade(BG, 0.8), s, steps=16)
        self._circ(d, self.cx, self.cy, 92, s, outline=ACCENT + (170,),
                   width=max(1, int(4 * s)))
        self._circ(d, self.cx, self.cy, 74, s, outline=ACCENT2 + (130,),
                   width=max(1, int(3 * s)))
        self._marble_ring(d, s)
        self._pennants(d, s)
        self._bg_cache[(w, h)] = img
        return img

    def _floodlights(self, d, s):
        for x, y in [(120, 210), (W - 120, 210), (120, H - 210), (W - 120, H - 210)]:
            _glow(d, x, y, 22, (255, 240, 200), s, layers=4, peak=62)
            d.rounded_rectangle([(x - 52) * s, (y - 38) * s, (x + 52) * s,
                                 (y + 38) * s], radius=14 * s,
                                fill=_shade(RIM, 0.42), outline=_shade(RIM, 1.1),
                                width=max(1, int(3 * s)))
            for dx in (-26, 0, 26):
                for dy in (-16, 16):
                    self._circ(d, x + dx, y + dy, 11, s,
                               fill=(255, 248, 224),
                               outline=_shade(RIM, 0.6),
                               width=max(1, int(2 * s)))
            self._line(d, [(x, y + 30), (x, y + 92 if y < H / 2 else y - 92)],
                       s, fill=_shade(RIM, 0.55), width=max(1, int(10 * s)))

    def _crowd(self, d, s):
        """Tiered stands: three rows of tiny spectators outside the ring."""
        rng = random.Random(11)
        rows = [(self.R + 58, 13, 1.0), (self.R + 92, 12, 0.82),
                (self.R + 124, 11, 0.66)]
        for row_i, (rr, body_r, bright) in enumerate(rows):
            # stand tier band behind the row
            self._circ(d, self.cx, self.cy, rr + 16, s,
                       outline=_lerp(BG, RIM, 0.4 + row_i * 0.14),
                       width=max(1, int(34 * s)))
            n = max(24, int((64 + row_i * 10) * min(1.7, self.detail)))
            for i in range(n):
                a = 2 * math.pi * i / n + row_i * 0.05 + rng.uniform(-0.015, 0.015)
                x, y = self._pt(rr + rng.uniform(-5, 5), a)
                if not (-30 < x < W + 30 and -30 < y < H + 30):
                    continue
                col = BALL_COLORS[rng.randrange(len(BALL_COLORS))]
                col = _lerp(col, BG, 1 - bright)
                bob = rng.uniform(-3, 3)
                # body, head, occasional raised arms / glow stick
                self._circ(d, x, y + bob, body_r, s,
                           fill=_lerp(col, BG, 0.3))
                self._circ(d, x, y - body_r - 4 + bob, body_r * 0.62, s,
                           fill=_lerp(col, (255, 255, 255), 0.45))
                self._circ(d, x - body_r * 0.3, y - body_r * 1.2 + bob,
                           body_r * 0.2, s, fill=(255, 255, 255, 170))
                if rng.random() < 0.16:
                    _glow(d, x + body_r, y - body_r * 1.6, 5, col, s,
                          layers=2, peak=90)
                    self._circ(d, x + body_r, y - body_r * 1.6, 3.6, s,
                               fill=_shade(col, 1.5))

    def _marble_ring(self, d, s):
        R = self.R
        for rr, col, wd in [(R + 30, _shade(RIM, 0.4), 30),
                            (R + 22, (226, 232, 246), 30),
                            (R + 15, (248, 250, 255), 20),
                            (R + 6, ACCENT, 6),
                            (R + 2, (210, 218, 238), 5)]:
            self._circ(d, self.cx, self.cy, rr, s, outline=col,
                       width=max(1, int(wd * s)))
        self._arc(d, R + 16, math.radians(140), math.radians(320), s,
                  (255, 255, 255, 220), 6)
        self._arc(d, R + 16, math.radians(18), math.radians(124), s,
                  (70, 60, 110, 130), 7)
        self._circ(d, self.cx, self.cy, R - 6, s, outline=(0, 0, 0, 100),
                   width=max(1, int(13 * s)))
        # gold studs set into the marble
        n = max(14, int(28 * min(1.5, self.detail)))
        for i in range(n):
            a = 2 * math.pi * i / n
            x, y = self._pt(R + 17, a)
            if i % 4 == 0:
                _glow(d, x, y, 6, ACCENT, s, layers=3, peak=105)
            self._circ(d, x, y, 6.5, s, fill=ACCENT,
                       outline=_shade(ACCENT, 0.5), width=max(1, int(2 * s)))
            self._circ(d, x - 2, y - 2, 2, s, fill=(255, 250, 230))

    def _pennants(self, d, s):
        """Coloured pennant triangles strung above the stands."""
        for sign in (-1, 1):
            pts = [(self.cx + sign * 470, self.cy - 640),
                   (self.cx + sign * 120, self.cy - 560)]
            self._line(d, pts, s, fill=RIM_LIGHT + (130,),
                       width=max(1, int(3 * s)))
            n = max(5, int(9 * min(1.5, self.detail)))
            for i in range(n):
                t = (i + 0.5) / n
                x = pts[0][0] + (pts[1][0] - pts[0][0]) * t
                y = pts[0][1] + (pts[1][1] - pts[0][1]) * t + 26 * math.sin(math.pi * t)
                col = BALL_COLORS[i % len(BALL_COLORS)]
                self._poly(d, [(x - 17, y), (x + 17, y), (x, y + 42)], s,
                           fill=col + (225,), outline=_shade(col, 0.5))

    # -- mover: ceremonial sword on the sensor segment ----------------
    def _draw_mover(self, img, s, frame):
        d = ImageDraw.Draw(img, "RGBA")
        ang = frame.get("blade_angle")
        if ang is None:
            movers = {m.get("id"): m for m in frame.get("movers") or []}
            ang = (movers.get("blade") or {}).get("angle", -math.pi / 2)
        ang = float(ang)
        p0 = self._pt(self.blade_inner, ang)
        p1 = self._pt(self.blade_outer, ang)
        ux, uy = math.cos(ang), math.sin(ang)
        px, py = -uy, ux

        def at(r, off):
            return (self.cx + r * ux + off * px, self.cy + r * uy + off * py)
        # trailing glow + shadow
        for k, alpha in [(0.15, 24), (0.08, 38)]:
            pts = [(self.cx, self.cy), self._pt(self.blade_outer, ang - k),
                   self._pt(self.blade_outer, ang)]
            self._poly(d, pts, s, fill=ACCENT + (alpha,))
        self._line(d, [(p0[0] + 10, p0[1] + 15), (p1[0] + 10, p1[1] + 15)], s,
                   fill=(0, 0, 0, 115), width=max(1, int(42 * s)))
        # broad tapered blade, point exactly at outer_radius
        base_r = self.blade_inner + 26
        mid_r = self.blade_inner + (self.blade_outer - self.blade_inner) * 0.74
        blade = [at(base_r, 30), at(mid_r, 15), p1, at(mid_r, -15),
                 at(base_r, -30)]
        self._poly(d, blade, s, fill=(150, 166, 196), outline=(70, 84, 116),
                   width=max(1, int(2.5 * s)))
        self._poly(d, [at(base_r, 30), at(mid_r, 15), p1, at(base_r, 0)], s,
                   fill=(246, 250, 255))
        self._poly(d, [at(base_r, 0), p1, at(mid_r, -15), at(base_r, -30)], s,
                   fill=(188, 202, 226))
        # fuller groove + gold inlay on the exact centreline
        self._line(d, [at(base_r + 8, 0), at(self.blade_outer - 46, 0)], s,
                   fill=(120, 138, 170), width=max(1, int(9 * s)))
        self._line(d, [at(base_r + 8, 0), at(self.blade_outer - 46, 0)], s,
                   fill=ACCENT, width=max(1, int(4 * s)))
        self._line(d, [at(base_r, 27), at(mid_r, 13), p1], s,
                   fill=(255, 255, 255, 230), width=max(1, int(3 * s)))
        # gold crossguard with gem ends, near the hub
        g0, g1 = at(base_r, 68), at(base_r, -68)
        self._line(d, [(g0[0] + 6, g0[1] + 9), (g1[0] + 6, g1[1] + 9)], s,
                   fill=(0, 0, 0, 110), width=max(1, int(24 * s)))
        self._line(d, [g0, g1], s, fill=_shade(ACCENT, 0.62),
                   width=max(1, int(22 * s)))
        self._line(d, [g0, g1], s, fill=ACCENT, width=max(1, int(13 * s)))
        self._line(d, [at(base_r - 4, 64), at(base_r - 4, -64)], s,
                   fill=_shade(ACCENT, 1.5), width=max(1, int(4 * s)))
        for gx, gy in (g0, g1):
            _glow(d, gx, gy, 11, ACCENT2, s, layers=3, peak=110)
            _disc_gradient(d, gx, gy, 12, _shade(ACCENT2, 1.55),
                           _shade(ACCENT2, 0.55), s, steps=12)
            self._circ(d, gx, gy, 12, s, outline=_shade(ACCENT, 0.6),
                       width=max(1, int(3 * s)))
            self._circ(d, gx - 4, gy - 5, 3.4, s, fill=(255, 255, 255))
        # pommel hub with ruby core
        self._circ(d, self.cx + 6, self.cy + 10, 50, s, fill=(0, 0, 0, 115))
        _disc_gradient(d, self.cx, self.cy, 48, _shade(ACCENT, 1.35),
                       _shade(ACCENT, 0.45), s, steps=18)
        self._circ(d, self.cx, self.cy, 48, s, outline=_shade(ACCENT, 0.55),
                   width=max(1, int(4 * s)))
        self._circ(d, self.cx, self.cy, 35, s, outline=_shade(ACCENT, 0.6),
                   width=max(1, int(5 * s)))
        for i in range(8):
            x, y = self._pt(41, ang + 2 * math.pi * i / 8)
            self._circ(d, x, y, 5.5, s, fill=_shade(ACCENT, 0.55),
                       outline=_shade(ACCENT, 1.5), width=max(1, int(1.6 * s)))
        _glow(d, self.cx, self.cy, 16, ACCENT2, s, layers=4, peak=125)
        _disc_gradient(d, self.cx, self.cy, 15, _shade(ACCENT2, 1.6),
                       _shade(ACCENT2, 0.6), s, steps=12)
        self._circ(d, self.cx - 5, self.cy - 6, 4.2, s, fill=(255, 255, 255))

