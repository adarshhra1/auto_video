"""Neon Race Tracks theme (polished v1.1.0).

Three glowing neon race lanes on asphalt with chequered bands
and floodlights, squeezed by carbon press walls with neon faces.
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
CONFIG = {'kind': 'neon-race-tracks',
 'mechanic': 'side_press',
 'seed': 287,
 'background': '#080612',
 'glow': '#241040',
 'rim': '#4A2E7A',
 'rim_light': '#F0E4FF',
 'accent': '#FF3FD8',
 'accent2': '#3FE8FF',
 'generation_colors': ['#FF3FD8',
                       '#3FE8FF',
                       '#FFE83F',
                       '#7AFF5C',
                       '#FF7A3F']}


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

    # -- neon race lanes (floor dressing) -------------------------------
    def _decor_floor(self, d, s):
        lane_cols = [ACCENT, ACCENT2, (255, 232, 63)]
        # asphalt texture: faint horizontal seams clipped to chords
        rng = random.Random(CONFIG["seed"] + 5)
        for i in range(int(260 * self.detail)):
            a = rng.uniform(0, 2 * math.pi)
            r = (self.R - 26) * math.sqrt(rng.uniform(0, 1))
            x, y = self.cx + r * math.cos(a), self.cy + r * math.sin(a)
            ln = rng.uniform(8, 30)
            self._line(d, [(x - ln / 2, y), (x + ln / 2, y)], s,
                       fill=(200, 210, 255, rng.randint(10, 34)),
                       width=max(1, int(2 * s)))
        # tyre-mark arcs
        for rr, a0, a1 in [(352, 0.4, 2.2), (322, 3.4, 5.4), (262, 1.2, 2.9)]:
            self._arc(d, rr, a0, a1, s, (0, 0, 0, 92), 17)
            self._arc(d, rr, a0, a1, s, (16, 14, 30, 130), 9)
        # three vertical neon lanes
        for i, xoff in enumerate((-300, 0, 300)):
            col = lane_cols[i]
            x = self.cx + xoff
            chord = math.sqrt(max(1.0, self.R ** 2 - xoff ** 2)) - 30
            half_w = 76
            # lane bed with bevelled edges
            d.rectangle([(x - half_w) * s, (self.cy - chord) * s,
                         (x + half_w) * s, (self.cy + chord) * s],
                        fill=_lerp(BG, col, 0.13) + (235,))
            d.rectangle([(x - half_w + 10) * s, (self.cy - chord) * s,
                         (x + half_w - 10) * s, (self.cy + chord) * s],
                        fill=_lerp(BG, col, 0.07) + (235,))
            for dx in (-half_w, half_w):  # glowing edge tubes
                for wd, alpha in [(22, 44), (11, 110), (5, 255)]:
                    self._line(d, [(x + dx, self.cy - chord),
                                   (x + dx, self.cy + chord)], s,
                               fill=col + (alpha,), width=max(1, int(wd * s)))
                self._line(d, [(x + dx, self.cy - chord),
                               (x + dx, self.cy + chord)], s,
                           fill=(255, 255, 255, 230), width=max(1, int(2 * s)))
            for ey in (self.cy - chord, self.cy + chord):  # lane end caps
                self._line(d, [(x - half_w, ey), (x + half_w, ey)], s,
                           fill=col + (200,), width=max(1, int(7 * s)))
                self._line(d, [(x - half_w, ey), (x + half_w, ey)], s,
                           fill=(255, 255, 255, 220), width=max(1, int(2 * s)))
            dashes = int(11 * self.detail)
            for k in range(dashes):  # centre dashes
                y = self.cy - chord + (k + 0.5) * 2 * chord / max(1, dashes)
                d.rounded_rectangle([(x - 7) * s, (y - 30) * s,
                                     (x + 7) * s, (y + 30) * s],
                                    radius=7 * s, fill=(255, 255, 255, 150))
                d.rounded_rectangle([(x - 3) * s, (y - 30) * s,
                                     (x + 3) * s, (y + 30) * s],
                                    radius=3 * s, fill=col + (220,))
        # chequered start/finish bands near top and bottom of the disc
        for sign in (-1, 1):
            for row in range(2):
                y = self.cy + sign * (368 + row * 34)
                for k in range(16):
                    x = self.cx - 360 + k * 45
                    if math.hypot(x + 22 - self.cx, y + 17 - self.cy) > self.R - 18:
                        continue
                    col = (238, 240, 248, 205) if (k + row) % 2 == 0 else (12, 12, 22, 215)
                    d.rectangle([x * s, y * s, (x + 45) * s, (y + 34) * s],
                                fill=col)

    def _decor_outer(self, d, s):
        # floodlight fixtures + glow outside the top rim
        for sign, col in ((-1, ACCENT), (1, ACCENT2)):
            x, y = self.cx + sign * 430, self.cy - 560
            self._glow(d, x, y, 58, col, s, layers=7, peak=52)
            self._line(d, [(x, y + 26), (x - sign * 60, y + 150)], s,
                       fill=_shade(RIM, 0.6), width=max(1, int(12 * s)))
            d.rounded_rectangle([(x - 52) * s, (y - 30) * s,
                                 (x + 52) * s, (y + 30) * s],
                                radius=14 * s, fill=_shade(RIM, 0.5),
                                outline=RIM_LIGHT, width=max(1, int(3 * s)))
            for k in (-1, 0, 1):
                self._jewel(d, x + k * 32, y, 11, s, col)

    # -- neon press walls -------------------------------------------------
    def _draw_mover(self, image, s, frame):
        """Sensor segments are vertical lines x = mover x, y in
        cy-R..cy+R: each panel face sits exactly on that line and the
        panel body extends outward, clipped to the chamber chord."""
        d = ImageDraw.Draw(image, "RGBA")
        movers = {m.get("id"): m for m in frame.get("movers") or []}
        for mid, sign, col in (("press_left", -1, ACCENT),
                               ("press_right", 1, ACCENT2)):
            m = movers.get(mid) or {}
            x = float(m.get("x", self.cx + sign * self.R))
            dx = min(abs(x - self.cx), self.R)
            chord = math.sqrt(max(1.0, self.R ** 2 - dx ** 2))
            outer = x + sign * 98
            x0, x1 = min(x, outer), max(x, outer)
            y0, y1 = self.cy - chord, self.cy + chord
            # cast shadow inward + neon floor glow at the face
            for k, alpha in [(26, 34), (14, 52)]:
                d.rectangle([min(x, x - sign * k) * s, y0 * s,
                             max(x, x - sign * k) * s, y1 * s],
                            fill=(0, 0, 0, alpha))
            d.rectangle([min(x, x - sign * 30) * s, y0 * s,
                         max(x, x - sign * 30) * s, y1 * s],
                        fill=col + (int(26 * self.blade_glow),))
            # piston rods from panel back toward the rim
            for fy in (-0.55, 0.0, 0.55):
                yy = self.cy + fy * chord
                rim_x = self.cx + sign * math.sqrt(
                    max(1.0, self.R ** 2 - (yy - self.cy) ** 2))
                self._line(d, [(outer, yy), (rim_x, yy)], s,
                           fill=_shade(RIM, 0.55), width=max(1, int(26 * s)))
                self._line(d, [(outer, yy - 6), (rim_x, yy - 6)], s,
                           fill=_lerp(RIM, RIM_LIGHT, 0.6),
                           width=max(1, int(7 * s)))
                self._circ(d, rim_x, yy, 17, s, fill=_shade(RIM, 0.5),
                           outline=RIM_LIGHT, width=max(1, int(3 * s)))
            # carbon panel body: vertical gradient strips + bevel
            strips = 8
            for i in range(strips):
                f = i / strips
                sx0 = x + sign * 98 * f
                sx1 = x + sign * 98 * (f + 1 / strips)
                shade = _lerp(_lerp(RIM, col, 0.30), _shade(RIM, 0.38), f)
                d.rectangle([min(sx0, sx1) * s, y0 * s,
                             max(sx0, sx1) * s, y1 * s], fill=shade)
            # hazard chevrons on the outer half of the panel
            chev = int(9 * self.detail)
            for k in range(chev):
                yy = y0 + (k + 0.5) * (y1 - y0) / max(1, chev)
                cxp = x + sign * 70
                pts = [(cxp - sign * 22, yy - 30), (cxp + sign * 16, yy),
                       (cxp - sign * 22, yy + 30)]
                self._line(d, pts, s, fill=col + (200,),
                           width=max(1, int(11 * s)))
            # glowing studs down the panel + end caps
            studs = int(7 * self.detail)
            for k in range(studs):
                yy = y0 + (k + 0.5) * (y1 - y0) / max(1, studs)
                self._jewel(d, x + sign * 34, yy, 10, s, col)
            for yy in (y0, y1):
                d.rounded_rectangle([x0 * s, (yy - 17) * s, x1 * s, (yy + 17) * s],
                                    radius=12 * s, fill=_shade(RIM, 0.55),
                                    outline=RIM_LIGHT, width=max(1, int(3 * s)))
                self._bolt(d, x + sign * 49, yy, 9, s, glow_col=col)
            # neon face tube exactly on the sensor line
            for wd, alpha in [(30, 40), (16, 100), (8, 255)]:
                self._line(d, [(x, y0), (x, y1)], s,
                           fill=col + (int(alpha * min(1.0, self.blade_glow)),),
                           width=max(1, int(wd * s)))
            self._line(d, [(x, y0), (x, y1)], s, fill=(255, 255, 255, 240),
                       width=max(1, int(3 * s)))

