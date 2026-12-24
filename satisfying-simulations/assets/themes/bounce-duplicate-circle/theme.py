"""Bounce Duplicate Circle theme (polished).

Minimal glass duplicate ring: thin luminous double bevel, faint echo
rings and caustic arcs over a deep blue gradient, and a slim glowing
duplicate rod.  The rod centreline is exactly the baked radial sensor
segment (inner_radius -> outer_radius along blade_angle); the tip bead
edge ends at outer_radius.  Touching it splits a ball (sensor only).
Decor is non-colliding; the collider stays the circular wall_segments
chamber.  Bake-only; asset_detail.level scales decor.
"""

from __future__ import annotations

import math
import random

from PIL import Image, ImageDraw, ImageFilter

W, H = 1080, 1920
CONFIG = {
    'kind': 'bounce-duplicate-circle',
    'mechanic': 'radial',
    'seed': 151,
    'background': '#030812',
    'glow': '#0A2440',
    'rim': '#1E5AA8',
    'rim_light': '#CDEBFF',
    'accent': '#3FA9FF',
    'accent2': '#9BE8FF',
    'generation_colors': ['#3FA9FF', '#9BE8FF', '#E8F6FF', '#64FFD8', '#7A9BFF'],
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
            (self.cx, self.cy, 660, (16, 58, 110), 135),
            (180, 300, 330, (12, 66, 120), 62),
            (910, 1620, 370, (18, 44, 104), 66),
            (900, 260, 260, (10, 84, 96), 48),
            (160, 1660, 290, (26, 40, 110), 52)])
        d = ImageDraw.Draw(img, "RGBA")
        self._particles(d, s, 340, (190, 228, 255), CONFIG["seed"],
                        sparkle_every=31)
        # chamber floor: deep glass disc, barely-there machining
        _disc_gradient(d, self.cx, self.cy, self.R,
                       _lerp(GLOW, ACCENT, 0.18), _shade(BG, 0.65), s,
                       steps=28, light=(-0.18, -0.22))
        for rr, alpha in [(404, 46), (332, 34), (252, 28), (168, 24)]:
            self._circ(d, self.cx, self.cy, rr, s, outline=ACCENT + (alpha,),
                       width=max(1, int(2 * s)))
            self._arc(d, rr, math.radians(155), math.radians(295), s,
                      RIM_LIGHT + (alpha + 44,), 2)
        # echo rings: the duplicate motif, outside and inside the rim
        for rr, alpha, wd in [(self.R + 44, 44, 3), (self.R + 78, 24, 2),
                              (self.R - 64, 36, 3), (self.R - 118, 20, 2)]:
            self._circ(d, self.cx, self.cy, rr, s, outline=ACCENT + (alpha,),
                       width=max(1, int(wd * s)))
        # caustic arcs drifting across the floor
        rng = random.Random(CONFIG["seed"] + 7)
        for i in range(int(9 * self.detail) + 3):
            rr = rng.uniform(120, 410)
            a0 = rng.uniform(0, 2 * math.pi)
            self._arc(d, rr, a0, a0 + rng.uniform(0.5, 1.3), s,
                      ACCENT2 + (rng.randint(36, 84),), 3)
        # fine tick ring (detail-scaled)
        ticks = int(72 * self.detail)
        for i in range(ticks):
            a = 2 * math.pi * i / max(1, ticks)
            ln = 16 if i % 6 == 0 else 9
            self._line(d, [self._pt(self.R - 26, a),
                           self._pt(self.R - 26 + ln, a)], s,
                       fill=ACCENT2 + (120 if i % 6 == 0 else 58,),
                       width=max(1, int(2 * s)))
        self._glass_rim(d, s)
        self._bg_cache[(w, h)] = img
        return img

    def _glass_rim(self, d, s):
        """Thin luminous double-bevel ring at the collider radius."""
        R = self.R
        for rr, col, wd in [(R + 16, ACCENT + (42,), 22),
                            (R + 9, _shade(RIM, 0.55), 12),
                            (R + 5, RIM, 8),
                            (R + 2, ACCENT, 5),
                            (R, (240, 250, 255), 3),
                            (R - 4, ACCENT2 + (150,), 3)]:
            self._circ(d, self.cx, self.cy, rr, s, outline=col,
                       width=max(1, int(wd * s)))
        # key-light sweep + soft occlusion opposite
        self._arc(d, R + 5, math.radians(138), math.radians(322), s,
                  (255, 255, 255, 205), 5)
        self._arc(d, R + 5, math.radians(18), math.radians(122), s,
                  (0, 0, 0, 110), 6)
        self._circ(d, self.cx, self.cy, R - 8, s, outline=(0, 0, 0, 90),
                   width=max(1, int(12 * s)))
        # four glowing cardinal nodes on the rim
        for i in range(4):
            x, y = self._pt(R + 4, math.pi / 4 + i * math.pi / 2)
            _glow(d, x, y, 8, ACCENT2, s, layers=3, peak=115)
            self._circ(d, x, y, 7, s, fill=(242, 251, 255),
                       outline=ACCENT, width=max(1, int(2 * s)))

    # -- mover: slim duplicate rod on the sensor segment --------------
    def _draw_mover(self, img, s, frame):
        d = ImageDraw.Draw(img, "RGBA")
        ang = frame.get("blade_angle")
        if ang is None:
            movers = {m.get("id"): m for m in frame.get("movers") or []}
            ang = (movers.get("blade") or {}).get("angle", -math.pi / 2)
        ang = float(ang)
        p0 = self._pt(self.blade_inner, ang)
        p1 = self._pt(self.blade_outer, ang)
        # faint echo wedge trailing the rod (glow, not a second rod)
        for k, alpha in [(0.2, 20), (0.12, 32), (0.06, 44)]:
            pts = [(self.cx, self.cy), self._pt(self.blade_outer, ang - k),
                   self._pt(self.blade_outer, ang)]
            self._poly(d, pts, s, fill=ACCENT + (alpha,))
        self._line(d, [(p0[0] + 7, p0[1] + 11), (p1[0] + 7, p1[1] + 11)], s,
                   fill=(0, 0, 0, 100), width=max(1, int(18 * s)))
        # glow sheath, glass body, white core on the exact centreline
        self._line(d, [p0, p1], s, fill=ACCENT + (70,),
                   width=max(1, int(30 * s)))
        self._line(d, [p0, p1], s, fill=ACCENT + (150,),
                   width=max(1, int(16 * s)))
        self._line(d, [p0, p1], s, fill=_lerp(ACCENT, (255, 255, 255), 0.55),
                   width=max(1, int(8 * s)))
        self._line(d, [p0, p1], s, fill=(248, 253, 255),
                   width=max(1, int(3.2 * s)))
        # duplicate echo beads along the rod
        for f in (0.34, 0.58, 0.82):
            r = self.blade_inner + (self.blade_outer - self.blade_inner) * f
            x, y = self._pt(r, ang)
            _glow(d, x, y, 9, ACCENT2, s, layers=3, peak=100)
            self._circ(d, x, y, 8.5, s, fill=_lerp(ACCENT, (255, 255, 255), 0.35),
                       outline=(255, 255, 255, 220), width=max(1, int(2 * s)))
            self._circ(d, x - 3, y - 3, 2.6, s, fill=(255, 255, 255))
        # tip bead: outer edge exactly at outer_radius
        bx, by = self._pt(self.blade_outer - 17, ang)
        _glow(d, bx, by, 17, ACCENT, s, layers=4, peak=125)
        _disc_gradient(d, bx, by, 17, (245, 252, 255), ACCENT, s, steps=14)
        self._circ(d, bx, by, 17, s, outline=(255, 255, 255, 230),
                   width=max(1, int(2.5 * s)))
        self._circ(d, bx - 6, by - 7, 4.5, s, fill=(255, 255, 255))
        # glass hub orb
        self._circ(d, self.cx + 5, self.cy + 9, 44, s, fill=(0, 0, 0, 105))
        _glow(d, self.cx, self.cy, 34, ACCENT, s, layers=3, peak=70)
        _disc_gradient(d, self.cx, self.cy, 42,
                       _lerp(ACCENT2, (255, 255, 255), 0.4), _shade(RIM, 0.5),
                       s, steps=20)
        self._circ(d, self.cx, self.cy, 42, s, outline=RIM_LIGHT,
                   width=max(1, int(3.5 * s)))
        self._circ(d, self.cx, self.cy, 30, s, outline=ACCENT2 + (160,),
                   width=max(1, int(3 * s)))
        self._arc(d, 36, math.radians(150), math.radians(300), s,
                  (255, 255, 255, 190), 4)
        _glow(d, self.cx, self.cy, 13, ACCENT2, s, layers=4, peak=125)
        _disc_gradient(d, self.cx, self.cy, 12, (255, 255, 255), ACCENT2, s,
                       steps=12)
        self._circ(d, self.cx - 14, self.cy - 16, 6, s,
                   fill=(255, 255, 255, 235))

