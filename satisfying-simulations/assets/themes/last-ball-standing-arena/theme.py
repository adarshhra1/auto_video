"""Last Ball Standing Arena theme (polished v1.1.0).

Bronze champion arena: tiered steps, stepped pedestal, laurel
arcs and a glowing pip ring (no numbers), split by a gold spear rod.
Bake-only: Theme(spec, meta, events).draw_frame(image, frame) paints
baked state only (time_s, state, blade_angle, movers, entities) and
never advances physics. The visible splitter centreline/endpoints sit
exactly on the baked sensor/mover segment, so what splits a ball is
what you see; chamber decor is non-colliding dressing and the real
collider stays the circular wall_segments chamber from the spec.
No text, no watermark, no external assets.
asset_detail scales decorative density only: level (0.3-2.5) plus the
named knobs rivet_count / dial_ticks / shard_count / blade_glow /
orb_halo / blade_jewel_color / shock_color when present.
"""
from __future__ import annotations

import math
import random

from PIL import Image, ImageDraw, ImageFilter

W, H = 1080, 1920
CONFIG = {'kind': 'last-ball-standing-arena',
 'mechanic': 'radial',
 'seed': 304,
 'background': '#120A04',
 'glow': '#3A240E',
 'rim': '#8C5E2E',
 'rim_light': '#FFE8C8',
 'accent': '#FFB84D',
 'accent2': '#FF5C5C',
 'generation_colors': ['#FFB84D',
                       '#FF5C5C',
                       '#64E0FF',
                       '#92FFAA',
                       '#FFF2D8']}


def _rgb(h):
    h = str(h).lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _lerp(a, b, t):
    t = max(0.0, min(1.0, t))
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def _shade(col, f):
    """f<1 darken toward ink, f>1 lighten toward white."""
    ink = (6, 8, 14)
    return _lerp(col, ink, 1 - f) if f < 1 else _lerp(col, (255, 255, 255), f - 1)


BG = _rgb(CONFIG["background"])
GLOW = _rgb(CONFIG["glow"])
RIM = _rgb(CONFIG["rim"])
RIM_LIGHT = _rgb(CONFIG["rim_light"])
ACCENT = _rgb(CONFIG["accent"])
ACCENT2 = _rgb(CONFIG["accent2"])
BALL_COLORS = [_rgb(c) for c in CONFIG["generation_colors"]]
RAINBOW = [(255, 80, 80), (255, 150, 60), (255, 214, 64), (92, 255, 170),
           (64, 200, 255), (120, 110, 255), (255, 92, 200)]
INK = (8, 10, 16)


class Theme:
    def __init__(self, spec, meta, events):
        self.spec = spec or {}
        self.meta = meta or {}
        self.events = events or []
        sim = self.spec.get("simulation", {}) or {}
        chamber = next((c for c in sim.get("colliders", [])
                        if isinstance(c, dict) and c.get("id") == "chamber"), {})
        center = chamber.get("center") or {}
        self.cx = float(center.get("x", 540))
        self.cy = float(center.get("y", 960))
        self.R = float(chamber.get("inner_radius_px", 460))
        sensor = next((s for s in sim.get("sensors", [])
                       if isinstance(s, dict) and s.get("id") == "blade"), {})
        s_center = sensor.get("center") or {}
        self.sensor_cx = float(s_center.get("x", self.cx))
        self.sensor_cy = float(s_center.get("y", self.cy))
        self.blade_inner = float(sensor.get("inner_radius_px", 40))
        self.blade_outer = float(sensor.get("outer_radius_px", self.R))
        detail = (self.spec.get("visual_design") or {}).get("asset_detail") or {}
        self.detail_cfg = detail if isinstance(detail, dict) else {}
        try:
            raw_d = float(self.detail_cfg.get("level", 1.0))
        except (TypeError, ValueError):
            raw_d = 1.0
        self.detail = max(0.3, min(2.5, raw_d))
        self.blade_glow = self._num("blade_glow", 1.0)
        self.orb_halo = self._num("orb_halo", 1.0)
        jewel = self.detail_cfg.get("blade_jewel_color")
        self.jewel = _rgb(jewel) if isinstance(jewel, str) and len(jewel) == 7 else ACCENT2
        shock = self.detail_cfg.get("shock_color")
        self.shock = _rgb(shock) if isinstance(shock, str) and len(shock) == 7 else ACCENT
        self._bg_cache = {}
        self._ball_cache = {}
        self._burst_time = None
        for ev in self.events:
            if isinstance(ev, dict) and ev.get("type") in (
                    "burst", "burst_trigger", "payoff_trigger"):
                self._burst_time = float(ev.get("time_s", ev.get("time", 0)) or 0)
                break

    def _num(self, key, default):
        try:
            return max(0.0, min(3.0, float(self.detail_cfg.get(key, default))))
        except (TypeError, ValueError):
            return default

    def _count(self, key, default):
        """Named asset_detail knob wins; else level scales the default."""
        if key in self.detail_cfg:
            try:
                return max(0, int(self.detail_cfg[key]))
            except (TypeError, ValueError):
                pass
        return max(0, int(round(default * self.detail)))

    # -- drawing helpers ----------------------------------------------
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

    @staticmethod
    def _glow(d, x, y, r, col, s, layers=4, peak=90):
        for i in range(layers, 0, -1):
            rr = r * (1 + 0.55 * i)
            d.ellipse([(x - rr) * s, (y - rr) * s, (x + rr) * s, (y + rr) * s],
                      fill=col + (max(0, min(255, int(peak * (1 - i / (layers + 1))))),))

    @staticmethod
    def _disc_gradient(d, cx, cy, r, inner, outer, s, steps=22, light=(-0.35, -0.4)):
        for i in range(steps, 0, -1):
            f = i / steps
            rr = r * f
            ox, oy = light[0] * r * (1 - f), light[1] * r * (1 - f)
            d.ellipse([(cx + ox - rr) * s, (cy + oy - rr) * s,
                       (cx + ox + rr) * s, (cy + oy + rr) * s],
                      fill=_lerp(inner, outer, f ** 0.8))

    def _bolt(self, d, x, y, r, s, col=None, glow_col=None):
        col = col or RIM_LIGHT
        self._circ(d, x, y, r, s, fill=_shade(RIM, 0.45), outline=col,
                   width=max(1, int(2 * s)))
        hexpts = [(x + r * 0.52 * math.cos(k * math.pi / 3 + 0.4),
                   y + r * 0.52 * math.sin(k * math.pi / 3 + 0.4))
                  for k in range(6)]
        self._poly(d, hexpts, s, fill=INK)
        self._circ(d, x - r * 0.38, y - r * 0.38, max(1.2, r * 0.2), s,
                   fill=(245, 250, 255, 200))
        if glow_col is not None:
            self._glow(d, x, y, r * 0.5, glow_col, s, layers=3, peak=110)
            self._circ(d, x, y, max(1.6, r * 0.34), s, fill=(240, 252, 255))

    def _jewel(self, d, x, y, r, s, col):
        self._glow(d, x, y, r * 1.1, col, s, layers=4,
                   peak=int(120 * self.blade_glow))
        self._disc_gradient(d, x, y, r, _lerp(col, (255, 255, 255), 0.65),
                            _shade(col, 0.55), s, steps=12)
        self._circ(d, x, y, r, s, outline=_lerp(col, (255, 255, 255), 0.6),
                   width=max(1, int(2 * s)))
        self._circ(d, x - r * 0.36, y - r * 0.42, max(1.4, r * 0.24), s,
                   fill=(255, 255, 255, 240))

    # -- background / chamber -----------------------------------------
    def _background(self, w, h):
        if (w, h) in self._bg_cache:
            return self._bg_cache[(w, h)]
        s = w / W
        # vertical backdrop gradient
        strip = Image.new("RGB", (1, 256))
        top = _lerp(BG, GLOW, 0.55)
        for y in range(256):
            f = y / 255
            col = _lerp(top, BG, f / 0.55) if f < 0.55 else \
                _lerp(BG, _shade(BG, 0.35), (f - 0.55) / 0.45)
            strip.putpixel((0, y), col)
        img = strip.resize((w, h))
        # nebula washes + halo, blurred once (cached background)
        neb = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        nd = ImageDraw.Draw(neb)
        for (x, y, r, col, a) in [(self.cx, self.cy, 640, GLOW, 150),
                                  (170, 290, 340, ACCENT, 42),
                                  (930, 1630, 370, ACCENT2, 36),
                                  (910, 250, 270, ACCENT2, 30),
                                  (150, 1670, 290, ACCENT, 30)]:
            nd.ellipse([(x - r) * s, (y - r) * s, (x + r) * s, (y + r) * s],
                       fill=col + (a,))
        neb = neb.filter(ImageFilter.GaussianBlur(max(1, int(90 * s))))
        img = Image.alpha_composite(img.convert("RGBA"), neb).convert("RGB")
        d = ImageDraw.Draw(img, "RGBA")
        # distant orbit arcs outside the collar
        for rr, a0, a1, alpha in [(self.R + 108, 200, 330, 56),
                                  (self.R + 108, 20, 120, 40),
                                  (self.R + 140, 140, 250, 32),
                                  (self.R + 140, 300, 40, 26)]:
            d.arc([(self.cx - rr) * s, (self.cy - rr) * s,
                   (self.cx + rr) * s, (self.cy + rr) * s],
                  start=a0, end=a1, fill=ACCENT + (alpha,),
                  width=max(1, int(3 * s)))
        # stars / dust (detail-scaled), a few with sparkle crosses
        rng = random.Random(CONFIG["seed"])
        for i in range(int(340 * self.detail)):
            x, y = rng.uniform(0, W), rng.uniform(0, H)
            if math.hypot(x - self.cx, y - self.cy) < self.R + 82:
                continue
            a = rng.randint(28, 150)
            sz = rng.choice([1.4, 1.8, 2.2, 2.8]) * s
            col = ACCENT if i % 5 == 0 else (210, 230, 255)
            d.ellipse([x * s - sz, y * s - sz, x * s + sz, y * s + sz],
                      fill=col + (a,))
            if i % 37 == 0:
                ln = 9 * s
                d.line([x * s - ln, y * s, x * s + ln, y * s],
                       fill=(235, 245, 255, 90), width=max(1, int(s)))
                d.line([x * s, y * s - ln, x * s, y * s + ln],
                       fill=(235, 245, 255, 90), width=max(1, int(s)))
        # chamber floor: radial-gradient disc (top-left key light)
        self._disc_gradient(d, self.cx, self.cy, self.R,
                            _lerp(GLOW, ACCENT, 0.16), _shade(BG, 0.55),
                            s, steps=26, light=(-0.16, -0.2))
        self._decor_floor(d, s)
        # inner rim shadow (depth) + top-left rim light
        for rr, alpha, width in [(self.R - 4, 120, 16), (self.R - 16, 58, 12)]:
            self._circ(d, self.cx, self.cy, rr, s, outline=(0, 0, 0, alpha),
                       width=max(1, int(width * s)))
        self._arc(d, self.R - 6, math.radians(150), math.radians(300), s,
                  (240, 248, 255, 90), 4)
        self._collar(d, s)
        self._decor_outer(d, s)
        # soft vignette top/bottom for depth
        for i in range(24):
            a = int(70 * (1 - i / 24))
            d.rectangle([0, i * 9 * s, w, (i + 1) * 9 * s], fill=(0, 0, 0, a // 3))
            d.rectangle([0, h - (i + 1) * 9 * s, w, h - i * 9 * s],
                        fill=(0, 0, 0, a // 2))
        self._bg_cache[(w, h)] = img
        return img

    def _collar(self, d, s):
        """Bevelled metallic collar outside the R collider wall."""
        R = self.R
        for rr, col, width in [(R + 52, _shade(BG, 0.4), 30),
                               (R + 42, _shade(RIM, 0.5), 26),
                               (R + 32, RIM, 20),
                               (R + 24, _lerp(RIM, RIM_LIGHT, 0.45), 12),
                               (R + 15, RIM_LIGHT, 6),
                               (R + 8, _shade(RIM, 0.65), 9)]:
            self._circ(d, self.cx, self.cy, rr, s, outline=col,
                       width=max(1, int(width * s)))
        self._arc(d, R + 34, math.radians(140), math.radians(320), s,
                  (248, 252, 255, 150), 5)
        self._arc(d, R + 34, math.radians(20), math.radians(130), s,
                  (0, 0, 0, 110), 6)
        # accent underglow ring + tick ring (detail-scaled)
        self._circ(d, self.cx, self.cy, R + 46, s, outline=ACCENT + (64,),
                   width=max(1, int(4 * s)))
        ticks = self._count("dial_ticks", 56)
        for i in range(ticks):
            a = 2 * math.pi * i / max(1, ticks)
            p0, p1 = self._pt(R + 18, a), self._pt(R + 27, a)
            self._line(d, [p0, p1], s,
                       fill=ACCENT + (70 if i % 4 else 140,),
                       width=max(1, int(2 * s)))
        bolts = self._count("rivet_count", 28)
        for i in range(bolts):
            a = 2 * math.pi * i / max(1, bolts) + 0.11
            x, y = self._pt(R + 36, a)
            self._bolt(d, x, y, 8, s,
                       glow_col=ACCENT if i % 4 == 0 else None)

    # -- balls / trails -------------------------------------------------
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
        for i in range(5, 0, -1):  # coloured glow halo (orb_halo scaled)
            gr = rr + pad * ss * i / 5
            d.ellipse([c - gr, c - gr, c + gr, c + gr],
                      fill=color + (int((7 + 6 * (5 - i)) * self.orb_halo),))
        d.ellipse([c - rr, c - rr + 3 * ss, c + rr, c + rr + 3 * ss],
                  fill=(0, 0, 0, 95))  # soft contact shadow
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
              width=max(1, int(rr * 0.14)))  # bounce light, lower rim
        d.ellipse([c - rr * 0.52, c - rr * 0.66, c - rr * 0.14, c - rr * 0.30],
                  fill=(255, 255, 255, 240))  # crisp specular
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
        entities = frame.get("entities", []) or []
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
        for ring_r, col, width, a0 in [(self.R + age * 260, self.shock, 7, 210),
                                       (self.R + age * 180, ACCENT2, 4, 150),
                                       (self.R + age * 340, RIM_LIGHT, 3, 120)]:
            alpha = int(a0 * fade)
            if alpha > 0:
                self._circ(d, self.cx, self.cy, ring_r, s,
                           outline=col + (alpha,),
                           width=max(1, int(width * s)))
        rng = random.Random(CONFIG["seed"] + 99)
        shards = self._count("shard_count", 110)
        for i in range(shards):
            a = rng.uniform(0, 2 * math.pi)
            dist = self.R + age * rng.uniform(120, 460)
            x, y = self.cx + dist * math.cos(a), self.cy + dist * math.sin(a)
            size = rng.uniform(9, 36)
            rot = a + age * rng.uniform(-3.4, 3.4)
            pts = [(x + size * math.cos(rot + k * 2.4),
                    y + size * 0.45 * math.sin(rot + k * 2.4)) for k in range(3)]
            col = BALL_COLORS[i % len(BALL_COLORS)] if i % 3 else RIM_LIGHT
            alpha = max(0, int(235 * fade))
            self._poly(d, pts, s, fill=col + (alpha,), outline=(10, 14, 22, 160))
            mid = ((pts[0][0] + pts[1][0]) / 2, (pts[0][1] + pts[1][1]) / 2)
            self._poly(d, [pts[0], mid, pts[2]], s,
                       fill=_lerp(col, (255, 255, 255), 0.55) + (alpha,))
        for i in range(int(70 * self.detail)):  # sparks + confetti dots
            a = rng.uniform(0, 2 * math.pi)
            dist = self.R + age * rng.uniform(200, 560)
            x, y = self.cx + dist * math.cos(a), self.cy + dist * math.sin(a)
            ln = rng.uniform(10, 30)
            col = BALL_COLORS[i % len(BALL_COLORS)] if i % 3 == 0 else (255, 240, 210)
            self._line(d, [(x - ln * math.cos(a), y - ln * math.sin(a)), (x, y)],
                       s, fill=col + (max(0, int(220 * fade)),),
                       width=max(1, int(2.4 * s)))
            if i % 2 == 0:
                self._circ(d, x, y, 3.4, s,
                           fill=col + (max(0, int(230 * fade)),))

    # -- champion arena floor -------------------------------------------
    def _decor_floor(self, d, s):
        # tiered stone/bronze arena steps
        for i, rr in enumerate((428, 348, 268, 188)):
            base = _lerp(RIM, ACCENT, 0.10 + 0.07 * i)
            self._circ(d, self.cx, self.cy + 8, rr, s, fill=(0, 0, 0, 70))
            self._disc_gradient(d, self.cx, self.cy, rr,
                                _lerp(base, (255, 240, 210), 0.20),
                                _shade(base, 0.42), s, steps=18,
                                light=(-0.14, -0.18))
            self._arc(d, rr - 3, math.radians(150), math.radians(310), s,
                      (255, 238, 200, 130), 5)
            self._arc(d, rr - 3, math.radians(15), math.radians(125), s,
                      (0, 0, 0, 110), 6)
        # radial aisle spokes + floor rivets (detail-scaled)
        spokes = int(16 * self.detail)
        for i in range(spokes):
            a = 2 * math.pi * i / max(1, spokes)
            self._line(d, [self._pt(96, a), self._pt(420, a)], s,
                       fill=_shade(RIM, 0.5) + (110,),
                       width=max(1, int(5 * s)))
            self._line(d, [self._pt(96, a), self._pt(420, a)], s,
                       fill=ACCENT + (44,), width=max(1, int(2 * s)))
        for rr in (308, 228):
            n = int(28 * self.detail)
            for i in range(n):
                a = 2 * math.pi * i / max(1, n) + rr
                x, y = self._pt(rr, a)
                self._circ(d, x, y, 4.4, s, fill=_shade(RIM, 0.45),
                           outline=_lerp(RIM, (255, 240, 210), 0.6),
                           width=max(1, int(s)))
                self._circ(d, x - 1.6, y - 1.6, 1.6, s,
                           fill=(255, 248, 230, 190))
        # stepped champion pedestal at the arena base (dressing, behind balls)
        tiers = [(400, 372, 58), (318, 330, 52), (236, 292, 48)]
        for width, y_off, height in tiers:
            x0, x1 = self.cx - width / 2, self.cx + width / 2
            y0 = self.cy + y_off - height
            y1 = self.cy + y_off
            d.rounded_rectangle([(x0 + 8) * s, (y0 + 10) * s, (x1 + 8) * s, (y1 + 10) * s],
                                radius=14 * s, fill=(0, 0, 0, 110))
            for i in range(10):  # bronze gradient strips, top-lit
                f = i / 10
                yy0 = y0 + height * f
                yy1 = y0 + height * (f + 0.1)
                col = _lerp(_lerp(RIM, ACCENT, 0.38), _shade(RIM, 0.45), f)
                d.rectangle([x0 * s, yy0 * s, x1 * s, yy1 * s], fill=col)
            d.rounded_rectangle([x0 * s, y0 * s, x1 * s, y1 * s],
                                radius=14 * s, outline=_lerp(ACCENT, (255, 255, 255), 0.35),
                                width=max(1, int(4 * s)))
            self._line(d, [(x0 + 16, y0 + 5), (x1 - 16, y0 + 5)], s,
                       fill=(255, 244, 214, 220), width=max(1, int(4 * s)))
            for fx in (-0.36, 0.0, 0.36):
                self._jewel(d, self.cx + fx * width, (y0 + y1) / 2, 9, s,
                            ACCENT if fx == 0 else ACCENT2)
        # laurel arcs flanking the pedestal
        for sign in (-1, 1):
            for k in range(int(9 * self.detail)):
                a = math.radians(58 + k * 9) if sign > 0 else math.radians(122 - k * 9)
                x, y = self._pt(404, a)
                leaf = [(x + 26 * math.cos(a + 0.5), y + 26 * math.sin(a + 0.5)),
                        (x + 10 * math.cos(a - 1.2), y + 10 * math.sin(a - 1.2)),
                        (x - 16 * math.cos(a + 0.2), y - 16 * math.sin(a + 0.2))]
                self._poly(d, leaf, s, fill=_lerp((92, 160, 84), ACCENT, 0.35),
                           outline=_shade((92, 160, 84), 0.5))
        # centre medallion under the rod hub
        self._disc_gradient(d, self.cx, self.cy, 84,
                            _lerp(RIM, ACCENT, 0.35), _shade(RIM, 0.35),
                            s, steps=16)
        self._circ(d, self.cx, self.cy, 84, s,
                   outline=_lerp(ACCENT, (255, 255, 255), 0.3),
                   width=max(1, int(4 * s)))
        self._circ(d, self.cx, self.cy, 66, s, outline=ACCENT + (150,),
                   width=max(1, int(3 * s)))

    def _decor_outer(self, d, s):
        # hanging champion banners outside the top rim (no text)
        for sign, col in ((-1, ACCENT2), (1, ACCENT)):
            x = self.cx + sign * 428
            y0, y1 = self.cy - 640, self.cy - 392
            self._line(d, [(x - 62, y0), (x + 62, y0)], s,
                       fill=_shade(RIM, 0.55), width=max(1, int(12 * s)))
            pts = [(x - 54, y0), (x + 54, y0), (x + 54, y1),
                   (x, y1 - 58), (x - 54, y1)]
            shadow = [(px + 8, py + 10) for px, py in pts]
            self._poly(d, shadow, s, fill=(0, 0, 0, 100))
            self._poly(d, pts, s, fill=_shade(col, 0.72), outline=INK)
            self._poly(d, [(x - 54, y0), (x - 6, y0), (x - 6, y1 - 30),
                           (x, y1 - 58), (x - 54, y1)], s,
                       fill=_lerp(col, (255, 248, 224), 0.28))
            self._circ(d, x, y0 + 92, 30, s, outline=(255, 244, 214, 220),
                       width=max(1, int(5 * s)))
            self._jewel(d, x, y0 + 92, 14, s, ACCENT if sign < 0 else ACCENT2)
            for k in range(3):
                self._line(d, [(x - 38, y0 + 168 + k * 34),
                               (x + 38, y0 + 168 + k * 34)], s,
                           fill=(255, 244, 214, 170), width=max(1, int(6 * s)))
        # glowing pip ring in bronze sockets on the collar (no numbers)
        for i in range(20):
            a = 2 * math.pi * i / 20
            x, y = self._pt(self.R + 36, a)
            col = ACCENT if i % 2 == 0 else ACCENT2
            self._circ(d, x + 3, y + 5, 17, s, fill=(0, 0, 0, 110))
            self._disc_gradient(d, x, y, 16, _lerp(RIM, (255, 240, 210), 0.5),
                                _shade(RIM, 0.4), s, steps=10)
            self._circ(d, x, y, 16, s, outline=RIM_LIGHT,
                       width=max(1, int(2 * s)))
            self._jewel(d, x, y, 9, s, col)

    # -- champion splitter rod --------------------------------------------
    def _draw_mover(self, image, s, frame):
        """Sensor segment runs blade_inner..blade_outer along
        blade_angle from the sensor centre: the rod centreline and its
        tip sit exactly on that segment."""
        d = ImageDraw.Draw(image, "RGBA")
        movers = {m.get("id"): m for m in frame.get("movers") or []}
        ang = frame.get("blade_angle")
        if ang is None and "blade" in movers:
            ang = movers["blade"].get("angle")
        ang = -math.pi / 2 if ang is None else float(ang)
        cx, cy = self.sensor_cx, self.sensor_cy
        inner = max(0.0, self.blade_inner)
        outer = min(max(self.blade_outer, inner + 60), self.R + 6)
        dirx, diry = math.cos(ang), math.sin(ang)
        perp = (-diry, dirx)
        p0 = (cx + inner * dirx, cy + inner * diry)
        p1 = (cx + outer * dirx, cy + outer * diry)
        # cast shadow + warm glow along the rod
        for dx, dy, alpha, wd in [(12, 18, 64, 46), (7, 11, 84, 34)]:
            self._line(d, [(p0[0] + dx, p0[1] + dy), (p1[0] + dx, p1[1] + dy)],
                       s, fill=(0, 0, 0, alpha), width=max(1, int(wd * s)))
        self._line(d, [p0, p1], s,
                   fill=ACCENT + (int(52 * self.blade_glow),),
                   width=max(1, int(44 * s)))
        # tapered faceted gold spear, tip exactly at the segment end
        base_w = 17
        pts = [(p0[0] + perp[0] * base_w, p0[1] + perp[1] * base_w),
               (cx + (outer - 54) * dirx + perp[0] * 8,
                cy + (outer - 54) * diry + perp[1] * 8),
               p1,
               (cx + (outer - 54) * dirx - perp[0] * 8,
                cy + (outer - 54) * diry - perp[1] * 8),
               (p0[0] - perp[0] * base_w, p0[1] - perp[1] * base_w)]
        self._poly(d, pts, s, fill=_shade(RIM, 0.5), outline=INK)
        self._poly(d, [pts[0], pts[1], p1, p0], s,
                   fill=_lerp(ACCENT, (255, 248, 224), 0.42))
        self._poly(d, [pts[4], p0, p1, pts[3]], s,
                   fill=_lerp(RIM, ACCENT, 0.30))
        self._line(d, [p0, p1], s, fill=(255, 246, 220, 235),
                   width=max(1, int(4 * s)))
        self._line(d, [pts[0], pts[1]], s, fill=(255, 252, 240, 200),
                   width=max(1, int(3 * s)))
        # jewel inlays + engraved bands along the shaft
        span = outer - inner
        for f in (0.24, 0.48, 0.72):
            jx = cx + (inner + span * f) * dirx
            jy = cy + (inner + span * f) * diry
            self._jewel(d, jx, jy, 10 - f * 3, s,
                        ACCENT2 if f == 0.48 else self.jewel)
        for f in (0.36, 0.60, 0.84):
            bx = cx + (inner + span * f) * dirx
            by = cy + (inner + span * f) * diry
            bw = base_w * (1 - f * 0.55)
            self._line(d, [(bx + perp[0] * bw, by + perp[1] * bw),
                           (bx - perp[0] * bw, by - perp[1] * bw)], s,
                       fill=_shade(RIM, 0.45), width=max(1, int(5 * s)))
        # crossguard near the base
        gx = cx + (inner + 26) * dirx
        gy = cy + (inner + 26) * diry
        for sign in (-1, 1):
            ex, ey = gx + sign * perp[0] * 62, gy + sign * perp[1] * 62
            self._line(d, [(gx, gy), (ex, ey)], s, fill=_shade(RIM, 0.55),
                       width=max(1, int(20 * s)))
            self._line(d, [(gx, gy), (ex, ey)], s,
                       fill=_lerp(ACCENT, (255, 248, 224), 0.3),
                       width=max(1, int(10 * s)))
            self._jewel(d, ex, ey, 12, s, ACCENT2)
        # crowned hub medallion at the sensor centre
        self._circ(d, cx + 6, cy + 10, 58, s, fill=(0, 0, 0, 100))
        for i in range(12):
            a = ang + 2 * math.pi * i / 12
            tooth = [(cx + 44 * math.cos(a - 0.16), cy + 44 * math.sin(a - 0.16)),
                     (cx + 66 * math.cos(a), cy + 66 * math.sin(a)),
                     (cx + 44 * math.cos(a + 0.16), cy + 44 * math.sin(a + 0.16))]
            light = 0.5 + 0.5 * math.cos(a + 2.2)
            col = _lerp(_shade(RIM, 0.7), _lerp(ACCENT, (255, 248, 224), 0.4), light)
            self._poly(d, tooth, s, fill=col, outline=INK)
        self._disc_gradient(d, cx, cy, 48, _lerp(ACCENT, (255, 248, 224), 0.45),
                            _shade(RIM, 0.4), s, steps=16)
        self._circ(d, cx, cy, 48, s, outline=RIM_LIGHT,
                   width=max(1, int(3 * s)))
        self._circ(d, cx, cy, 34, s, outline=ACCENT2 + (190,),
                   width=max(1, int(3 * s)))
        self._jewel(d, cx, cy, 19, s, ACCENT2)

