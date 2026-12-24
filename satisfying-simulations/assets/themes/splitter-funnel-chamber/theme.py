"""Splitter Funnel Chamber theme (polished).

Teal industrial glass chamber: riveted funnel deflector panels and a
glowing V-cradle floor inlay behind the play plane, brushed-steel bolted
collar, and a faceted splitter rod.  The rod centreline is exactly the
baked radial sensor segment (inner_radius -> outer_radius along
blade_angle) and its point ends at outer_radius; touching it is what
splits a ball (sensor only, it never pushes or carries).  Chamber decor
is non-colliding dressing behind glass; the collider stays the circular
wall_segments chamber.  Bake-only; asset_detail.level scales decor.
"""

from __future__ import annotations

import math
import random

from PIL import Image, ImageDraw, ImageFilter

W, H = 1080, 1920
CONFIG = {
    'kind': 'splitter-funnel-chamber',
    'mechanic': 'radial',
    'seed': 100,
    'background': '#061014',
    'glow': '#0E3440',
    'rim': '#2E6B7A',
    'rim_light': '#BFE8F2',
    'accent': '#37DCC7',
    'accent2': '#FFB84D',
    'generation_colors': ['#37DCC7', '#FFB84D', '#FF7A59', '#7EE8FA', '#B49CFF'],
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
            (self.cx, self.cy, 640, (14, 74, 88), 130),
            (150, 280, 320, (10, 60, 84), 70),
            (940, 1640, 360, (88, 58, 18), 52),
            (920, 240, 250, (12, 92, 84), 55),
            (140, 1680, 280, (16, 52, 96), 50)])
        d = ImageDraw.Draw(img, "RGBA")
        # side conduits with glowing nodes, outside the collar
        for x in (64, W - 64):
            self._line(d, [(x, 120), (x, H - 120)], s,
                       fill=_shade(RIM, 0.42), width=max(1, int(10 * s)))
            self._line(d, [(x - 4, 120), (x - 4, H - 120)], s,
                       fill=RIM_LIGHT + (90,), width=max(1, int(3 * s)))
            for i in range(int(7 * self.detail) + 3):
                y = 220 + i * (H - 440) / max(1, int(7 * self.detail) + 2)
                _glow(d, x, y, 6, ACCENT if i % 2 else ACCENT2, s,
                      layers=3, peak=100)
                self._circ(d, x, y, 7, s, fill=_shade(RIM, 0.4),
                           outline=RIM_LIGHT, width=max(1, int(2 * s)))
                self._circ(d, x, y, 3, s,
                           fill=ACCENT if i % 2 else ACCENT2)
        self._particles(d, s, 300, (170, 235, 245), CONFIG["seed"],
                        sparkle_every=41)
        self._floor(d, s, _lerp(GLOW, ACCENT, 0.16), _shade(BG, 0.7))
        self._funnel_panels(d, s)
        self._v_cradle(d, s)
        self._collar(d, s, width=30, bolts=28, bolt_glow_every=4)
        self._bg_cache[(w, h)] = img
        return img

    def _funnel_panels(self, d, s):
        """Glass funnel deflectors behind the play plane (backdrop)."""
        for sign in (-1, 1):
            # drop shadow, then framed translucent glass panel
            base = [(self.cx + sign * 348, self.cy - 318),
                    (self.cx + sign * 118, self.cy - 196),
                    (self.cx + sign * 118, self.cy - 138),
                    (self.cx + sign * 348, self.cy - 238)]
            self._poly(d, [(x + 10, y + 16) for x, y in base], s,
                       fill=(0, 0, 0, 110))
            self._poly(d, base, s, fill=_lerp(RIM, BG, 0.35) + (225,),
                       outline=RIM_LIGHT, width=max(1, int(4 * s)))
            inner = [(self.cx + sign * 330, self.cy - 302),
                     (self.cx + sign * 136, self.cy - 202),
                     (self.cx + sign * 136, self.cy - 152),
                     (self.cx + sign * 330, self.cy - 238)]
            self._poly(d, inner, s, fill=ACCENT + (42,),
                       outline=ACCENT + (150,), width=max(1, int(2 * s)))
            # chevron grooves guiding toward the centre gap
            for k in range(4):
                t0 = 0.16 + k * 0.21
                x0 = self.cx + sign * (330 - 194 * t0)
                y0 = self.cy - 302 + 100 * t0
                self._line(d, [(x0, y0), (x0 - sign * 34, y0 + 30),
                               (x0, y0 + 58)], s, fill=ACCENT2 + (190,),
                           width=max(1, int(6 * s)))
            # glass sheen + frame bolts
            self._line(d, [base[0], base[1]], s, fill=(240, 253, 255, 200),
                       width=max(1, int(5 * s)))
            for (x, y) in base:
                self._bolt(d, x - sign * 14, y + (12 if y < self.cy - 200 else -4),
                           7, s)
        # centre throat glow between the panels
        _glow(d, self.cx, self.cy - 190, 18, ACCENT, s, layers=4, peak=36)

    def _v_cradle(self, d, s):
        """Glowing V cradle etched into the chamber floor."""
        v = [(self.cx - 308, self.cy + 318), (self.cx, self.cy + 438),
             (self.cx + 308, self.cy + 318)]
        self._line(d, [(x, y + 14) for x, y in v], s, fill=(0, 0, 0, 130),
                   width=max(1, int(34 * s)))
        self._line(d, v, s, fill=_shade(RIM, 0.55),
                   width=max(1, int(30 * s)))
        self._line(d, v, s, fill=RIM, width=max(1, int(20 * s)))
        self._line(d, v, s, fill=ACCENT2, width=max(1, int(7 * s)))
        self._line(d, [(x, y - 7) for x, y in v], s,
                   fill=(255, 240, 210, 190), width=max(1, int(3 * s)))
        for t in (0.18, 0.38, 0.62, 0.82):
            for sign in (-1, 1):
                x = self.cx + sign * 308 * (1 - t)
                y = self.cy + 318 + 120 * t
                _glow(d, x, y, 5, ACCENT2, s, layers=3, peak=110)
                self._circ(d, x, y, 5.5, s, fill=(255, 238, 205))
        self._bolt(d, self.cx, self.cy + 438, 11, s, glow_col=ACCENT2)

    # -- mover: faceted splitter rod on the sensor segment ------------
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
        # trailing glow wedge + soft shadow (decor, behind the rod)
        for k, alpha in [(0.16, 26), (0.09, 40)]:
            pts = [(self.cx, self.cy), self._pt(self.blade_outer, ang - k),
                   self._pt(self.blade_outer, ang)]
            self._poly(d, pts, s, fill=ACCENT + (alpha,))
        self._line(d, [(p0[0] + 9, p0[1] + 14), (p1[0] + 9, p1[1] + 14)], s,
                   fill=(0, 0, 0, 110), width=max(1, int(30 * s)))
        # tapered diamond-section rod: lit facet / shaded facet
        def at(r, off):
            return (self.cx + r * ux + off * px, self.cy + r * uy + off * py)
        w0, wm = 24, 15
        mid_r = self.blade_inner + (self.blade_outer - self.blade_inner) * 0.72
        self._poly(d, [at(self.blade_inner, w0), at(mid_r, wm), p1,
                       at(mid_r, -wm), at(self.blade_inner, -w0)], s,
                   fill=_shade(RIM, 0.62), outline=INK,
                   width=max(1, int(2 * s)))
        self._poly(d, [at(self.blade_inner, w0), at(mid_r, wm), p1,
                       (self.cx + self.blade_inner * ux,
                        self.cy + self.blade_inner * uy)], s,
                   fill=_lerp(RIM_LIGHT, ACCENT, 0.35))
        self._poly(d, [at(self.blade_inner, -w0), at(mid_r, -wm), p1,
                       (self.cx + self.blade_inner * ux,
                        self.cy + self.blade_inner * uy)], s,
                   fill=_shade(RIM, 0.8))
        # glowing amber core exactly on the sensor centreline
        _glow(d, (p0[0] + p1[0]) / 2, (p0[1] + p1[1]) / 2, 60, ACCENT2, s,
              layers=2, peak=26)
        self._line(d, [p0, p1], s, fill=ACCENT2, width=max(1, int(7 * s)))
        self._line(d, [p0, p1], s, fill=(255, 244, 214),
                   width=max(1, int(2.6 * s)))
        # collar rings along the rod
        for f in (0.3, 0.55, 0.8):
            r = self.blade_inner + (self.blade_outer - self.blade_inner) * f
            wd = w0 + (4 - w0) * f + 5
            self._line(d, [at(r, wd), at(r, -wd)], s, fill=_shade(RIM, 0.45),
                       width=max(1, int(11 * s)))
            self._line(d, [at(r, wd), at(r, -wd)], s, fill=ACCENT,
                       width=max(1, int(4 * s)))
        # hub: bolted gear disc + glowing core
        self._circ(d, self.cx + 6, self.cy + 10, 52, s, fill=(0, 0, 0, 110))
        _disc_gradient(d, self.cx, self.cy, 50, _lerp(RIM_LIGHT, ACCENT, 0.25),
                       _shade(RIM, 0.42), s, steps=18)
        self._circ(d, self.cx, self.cy, 50, s, outline=RIM_LIGHT,
                   width=max(1, int(4 * s)))
        self._circ(d, self.cx, self.cy, 36, s, outline=_shade(RIM, 0.4),
                   width=max(1, int(5 * s)))
        for i in range(8):
            x, y = self._pt(42, ang + 2 * math.pi * i / 8)
            self._bolt(d, x, y, 6, s)
        _glow(d, self.cx, self.cy, 17, ACCENT, s, layers=4, peak=120)
        _disc_gradient(d, self.cx, self.cy, 16, (240, 255, 250), ACCENT, s,
                       steps=12)
        self._circ(d, self.cx - 6, self.cy - 7, 4.5, s, fill=(255, 255, 255))

