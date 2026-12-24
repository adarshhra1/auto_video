"""Rainbow Spike Rim theme (polished).

Rainbow ring gear: faceted rainbow teeth line the chamber rim
and one rainbow spiked gear ball rolls inside, teeth meshing
continuously. Ring teeth and ball teeth drawn here are exactly
the polygons the engine builds colliders/sensors from (sse.gear
math, inlined), so what splits a ball is what you see. Materials,
top-left key light, soft shadows, glow, depth, glossy candy
balls, tapered trails and a layered shard burst match the spiked
gear ball standard.
Bake-only: Theme(spec, meta, events) and draw_frame(image, frame)
paint baked state only -- frame fields used: time_s, state,
blade_angle, movers[{{id,x,y,angle}}] and
entities[{{x,y,vx,vy,radius,generation}}]. The visible splitter is
drawn on the baked sensor/mover geometry, so what splits a ball is
what you see; chamber decor is non-colliding dressing and the real
collider stays the circular wall_segments chamber from the spec.
No text, no numbers, no watermark, no external assets.
asset_detail.level scales decorative density only.
"""
from __future__ import annotations

import math
import random

from PIL import Image, ImageDraw, ImageFilter

W, H = 1080, 1920
CONFIG = {'kind': 'rainbow-spike-rim',
 'mechanic': 'gear_ball',
 'seed': 219,
 'background': '#0B0714',
 'glow': '#2E1A44',
 'rim': '#5E4A8C',
 'rim_light': '#FFE8FF',
 'accent': '#FF5CC8',
 'accent2': '#64E0FF',
 'generation_colors': ['#FF5C5C',
                       '#FFD640',
                       '#92FFAA',
                       '#64E0FF',
                       '#FF5CC8']}


def _rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _lerp(a, b, t):
    t = max(0.0, min(1.0, t))
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


INK = (6, 8, 14)
WHITE = (255, 255, 255)
BG = _rgb(CONFIG["background"])
GLOW = _rgb(CONFIG["glow"])
RIM = _rgb(CONFIG["rim"])
RIM_LIGHT = _rgb(CONFIG["rim_light"])
ACCENT = _rgb(CONFIG["accent"])
ACCENT2 = _rgb(CONFIG["accent2"])
BALL_COLORS = [_rgb(c) for c in CONFIG["generation_colors"]]
RAINBOW = [(255, 80, 80), (255, 150, 60), (255, 214, 64), (92, 255, 170),
           (64, 200, 255), (120, 110, 255), (255, 92, 200)]


def _shade(col, f):
    """f<1 darken toward ink, f>1 lighten toward white."""
    return _lerp(col, INK, 1 - f) if f < 1 else _lerp(col, WHITE, f - 1)


def _glow(d, x, y, r, col, s, layers=4, peak=90):
    for i in range(layers, 0, -1):
        rr = r * (1 + 0.55 * i)
        d.ellipse([(x - rr) * s, (y - rr) * s, (x + rr) * s, (y + rr) * s],
                  fill=col + (int(peak * (1 - i / (layers + 1))),))


def _disc_gradient(d, cx, cy, r, inner, outer, s, steps=18,
                   light=(-0.35, -0.4)):
    """Concentric discs with the centre drifting toward the key light."""
    for i in range(steps, 0, -1):
        f = i / steps
        rr = r * f
        ox, oy = light[0] * r * (1 - f), light[1] * r * (1 - f)
        d.ellipse([(cx + ox - rr) * s, (cy + oy - rr) * s,
                   (cx + ox + rr) * s, (cy + oy + rr) * s],
                  fill=_lerp(inner, outer, f ** 0.8))



class _Gear:
    """Inline copy of sse.gear math: ring/ball tooth polygons are
    exactly the colliders/sensors the engine builds, so the rainbow
    teeth drawn here are the geometry that splits balls."""

    def __init__(self, ring_teeth, ball_teeth, module_px, backlash=0.92):
        self.ring_teeth, self.ball_teeth = ring_teeth, ball_teeth
        self.module_px, self.backlash = module_px, backlash

    @property
    def ring_pitch_radius(self):
        return self.module_px * self.ring_teeth / 2.0

    @property
    def ball_pitch_radius(self):
        return self.module_px * self.ball_teeth / 2.0

    @property
    def orbit_radius(self):
        return self.ring_pitch_radius - self.ball_pitch_radius

    @property
    def ring_tip_radius(self):
        return self.ring_pitch_radius - self.module_px

    @property
    def ring_root_radius(self):
        return self.ring_pitch_radius + 1.25 * self.module_px

    @property
    def ball_tip_radius(self):
        return self.ball_pitch_radius + self.module_px

    @property
    def ball_root_radius(self):
        return self.ball_pitch_radius - 1.25 * self.module_px

    def _half_angles(self, tip_radius, root_radius):
        pitch_half = (math.pi * self.module_px / 2.0) * self.backlash / 2.0
        return pitch_half * 0.55 / tip_radius, pitch_half * 1.25 / root_radius

    def ring_tooth_polygon(self, center, index):
        a = 2.0 * math.pi * index / self.ring_teeth
        tip_hw, root_hw = self._half_angles(
            self.ring_tip_radius, self.ring_root_radius)
        return [(center[0] + r * math.cos(a + da),
                 center[1] + r * math.sin(a + da))
                for r, da in ((self.ring_root_radius, -root_hw),
                              (self.ring_tip_radius, -tip_hw),
                              (self.ring_tip_radius, tip_hw),
                              (self.ring_root_radius, root_hw))]

    def ball_tooth_polygon_local(self, index):
        a = 2.0 * math.pi * index / self.ball_teeth
        tip_hw, root_hw = self._half_angles(
            self.ball_tip_radius, self.ball_root_radius)
        return [(r * math.cos(a + da), r * math.sin(a + da))
                for r, da in ((self.ball_root_radius, -root_hw),
                              (self.ball_tip_radius, -tip_hw),
                              (self.ball_tip_radius, tip_hw),
                              (self.ball_root_radius, root_hw))]



class Theme:
    def __init__(self, spec, meta, events):
        self.spec = spec or {}
        self.meta = meta or {}
        self.events = events or []
        sim = self.spec.get("simulation", {})
        chamber = next((c for c in sim.get("colliders", [])
                        if isinstance(c, dict) and c.get("id") == "chamber"),
                       {})
        center = chamber.get("center") or {}
        self.cx = float(center.get("x", 540))
        self.cy = float(center.get("y", 960))
        self.R = float(chamber.get("inner_radius_px", 460))
        sensor = next((x for x in sim.get("sensors", [])
                       if isinstance(x, dict) and x.get("id") == "blade"), {})
        self.blade_inner = float(sensor.get("inner_radius_px", 40))
        self.blade_outer = float(sensor.get("outer_radius_px", self.R))
        if CONFIG["mechanic"] == "radial":
            self.blade_outer = min(max(self.blade_outer, 200.0), self.R)
        self.gear = None
        if CONFIG["mechanic"] == "gear_ball":
            raw = ((sim.get("mover") or {}).get("gear") or {})
            self.gear = _Gear(int(raw.get("ring_teeth", 43)),
                              int(raw.get("ball_teeth", 12)),
                              float(raw.get("module_px", 20)),
                              float(raw.get("backlash", 0.92)))
            # Drawn chamber wall is the ring root, as in the engine.
            self.R = self.gear.ring_root_radius
        detail = (self.spec.get("visual_design") or {}).get(
            "asset_detail") or {}
        raw_d = float(detail.get("level", 1.0)) \
            if isinstance(detail, dict) else 1.0
        self.detail = max(0.3, min(2.5, raw_d))
        self._bg_cache = {}
        self._ball_cache = {}
        self._burst_time = None
        for ev in self.events:
            if isinstance(ev, dict) and ev.get("type") in (
                    "burst", "burst_trigger", "payoff_trigger"):
                self._burst_time = float(
                    ev.get("time_s", ev.get("time", 0)) or 0)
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

    def _pie(self, d, r, start, end, s, fill, cx=None, cy=None):
        cx = self.cx if cx is None else cx
        cy = self.cy if cy is None else cy
        d.pieslice([(cx - r) * s, (cy - r) * s, (cx + r) * s, (cy + r) * s],
                   math.degrees(start), math.degrees(end), fill=fill)

    def _orb(self, d, x, y, r, col, s, core=None):
        """Glossy gradient sphere with glow, rim and specular."""
        _glow(d, x, y, r * 0.9, col, s, layers=3, peak=80)
        _disc_gradient(d, x, y, r, _lerp(col, WHITE, 0.55),
                       _shade(col, 0.45), s, steps=14)
        self._circ(d, x, y, r, s, outline=_lerp(col, WHITE, 0.65),
                   width=max(1, int(2.4 * s)))
        self._arc(d, r * 0.82, 0.45, 2.45, s,
                  _lerp(col, WHITE, 0.6) + (150,), 3, cx=x, cy=y)
        self._circ(d, x - r * 0.36, y - r * 0.42, max(2.0, r * 0.2), s,
                   fill=(255, 255, 255, 235))
        if core is not None:
            self._circ(d, x, y, r * 0.34, s, fill=core)

    def _bolt(self, d, x, y, r, s, marker=None):
        self._circ(d, x, y, r, s, fill=_shade(RIM, 0.4),
                   outline=RIM_LIGHT, width=max(1, int(2 * s)))
        hexpts = [(x + r * 0.52 * math.cos(k * math.pi / 3 + 0.3),
                   y + r * 0.52 * math.sin(k * math.pi / 3 + 0.3))
                  for k in range(6)]
        self._poly(d, hexpts, s, fill=INK)
        self._circ(d, x - r * 0.36, y - r * 0.36, r * 0.22, s,
                   fill=(240, 250, 255, 190))
        if marker is not None:
            _glow(d, x, y, r * 0.5, marker, s, layers=3, peak=110)
            self._circ(d, x, y, r * 0.38, s, fill=_lerp(marker, WHITE, 0.75))

    def _bevel_collar(self, d, s, marker=None):
        """Layered metallic collar just outside the chamber wall."""
        R = self.R
        bands = [(R + 58, _shade(RIM, 0.28), 34),
                 (R + 45, _shade(RIM, 0.5), 28),
                 (R + 34, _shade(RIM, 0.75), 22),
                 (R + 26, RIM, 14),
                 (R + 20, _lerp(RIM, WHITE, 0.55), 7),
                 (R + 12, _shade(RIM, 0.62), 10)]
        for rr, col, width in bands:
            self._circ(d, self.cx, self.cy, rr, s, outline=col,
                       width=max(1, int(width * s)))
        self._arc(d, R + 38, 2.45, 5.6, s, (245, 252, 255, 150), 5)
        self._arc(d, R + 38, 0.35, 2.25, s, (0, 0, 0, 110), 6)
        n = max(12, int(28 * self.detail))
        for i in range(n):
            x, y = self._pt(R + 38, 2 * math.pi * i / n)
            self._bolt(d, x, y, 8, s,
                       marker=marker if i % 4 == 0 else None)

    def _floor_rings(self, d, s, col, radii=(395, 340, 270, 190, 110)):
        for rr in radii:
            if rr >= self.R - 8:
                continue
            self._circ(d, self.cx, self.cy, rr, s, outline=col + (52,),
                       width=max(1, int(2 * s)))
            self._arc(d, rr, 2.8, 5.05, s, (225, 248, 255, 82), 2)

    def _spokes(self, d, s, n, r0, r1, col, alpha=30):
        for i in range(n):
            a = 2 * math.pi * i / n
            self._line(d, [self._pt(r0, a), self._pt(r1, a)], s,
                       fill=col + (alpha,), width=max(1, int(2 * s)))

    def _tick_ring(self, d, s, n, r0, r1, cols, width=3, major_every=4):
        count = max(12, int(n * self.detail))
        for i in range(count):
            a = 2 * math.pi * i / count
            major = i % major_every == 0
            col = cols[(i // major_every) % len(cols)] if major else cols[0]
            self._line(d, [self._pt(r0 if major else (r0 + r1) / 2, a),
                           self._pt(r1, a)], s,
                       fill=col + (190 if major else 95,),
                       width=max(1, int((width + 1.5 if major else width)
                                        * s)))

    # -- background / chamber ---------------------------------------
    def _background(self, w, h):
        if (w, h) in self._bg_cache:
            return self._bg_cache[(w, h)]
        s = w / W
        # vertical backdrop gradient (tiny strip, resized smooth)
        strip = Image.new("RGB", (1, 256))
        top = _lerp(BG, GLOW, 0.55)
        for y in range(256):
            f = y / 255
            col = _lerp(top, BG, f / 0.55) if f < 0.55 else \
                _lerp(BG, _shade(BG, 0.45), (f - 0.55) / 0.45)
            strip.putpixel((0, y), col)
        img = strip.resize((w, h))
        # nebula washes + halo, blurred once (cached background)
        neb = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        nd = ImageDraw.Draw(neb)
        for (x, y, r, col, a) in [(self.cx, self.cy, 620, GLOW, 150),
                                  (180, 300, 330, _shade(ACCENT, 0.55), 62),
                                  (920, 1620, 360, _shade(ACCENT2, 0.5), 55),
                                  (900, 260, 260, _shade(RIM, 0.8), 60),
                                  (160, 1660, 280, _shade(ACCENT, 0.4), 45)]:
            nd.ellipse([(x - r) * s, (y - r) * s, (x + r) * s, (y + r) * s],
                       fill=col + (a,))
        neb = neb.filter(ImageFilter.GaussianBlur(max(1, int(90 * s))))
        img = Image.alpha_composite(img.convert("RGBA"), neb).convert("RGB")
        d = ImageDraw.Draw(img, "RGBA")
        self._backdrop(d, s)
        # distant orbit arcs outside the collar
        for rr, a0, a1, alpha in [(self.R + 110, 3.5, 5.75, 58),
                                  (self.R + 110, 0.35, 2.1, 40),
                                  (self.R + 140, 2.45, 4.35, 32),
                                  (self.R + 140, 5.25, 0.7, 26)]:
            self._arc(d, rr, a0, a1, s, ACCENT + (alpha,), 3)
        # stars (detail-scaled), a few with sparkle crosses
        rng = random.Random(CONFIG["seed"])
        for i in range(int(320 * self.detail)):
            x, y = rng.uniform(0, W), rng.uniform(0, H)
            if math.hypot(x - self.cx, y - self.cy) < self.R + 82:
                continue
            a = rng.randint(28, 150)
            sz = rng.choice([1.4, 1.8, 2.2, 2.8])
            self._circ(d, x, y, sz, s, fill=_lerp(RIM_LIGHT, WHITE, 0.4)
                       + (a,))
            if i % 37 == 0:
                ln = 9
                self._line(d, [(x - ln, y), (x + ln, y)], s,
                           fill=RIM_LIGHT + (90,), width=max(1, int(s)))
                self._line(d, [(x, y - ln), (x, y + ln)], s,
                           fill=RIM_LIGHT + (90,), width=max(1, int(s)))
        # chamber floor: radial-gradient disc + themed dressing
        _disc_gradient(d, self.cx, self.cy, self.R,
                       _lerp(GLOW, WHITE, 0.10), _shade(BG, 0.55), s,
                       steps=26, light=(-0.16, -0.2))
        self._floor_decor(d, s)
        # inner rim shadow (depth) + top-left rim light
        for rr, alpha, width in [(self.R - 4, 120, 16),
                                 (self.R - 16, 60, 12)]:
            self._circ(d, self.cx, self.cy, rr, s,
                       outline=(0, 0, 0, alpha),
                       width=max(1, int(width * s)))
        self._arc(d, self.R - 6, 2.6, 5.25, s, (200, 240, 255, 90), 4)
        self._collar(d, s)
        self._bg_cache[(w, h)] = img
        return img

    def _backdrop(self, d, s):
        pass

    def _floor_decor(self, d, s):
        self._floor_rings(d, s, ACCENT)

    def _collar(self, d, s):
        self._bevel_collar(d, s, marker=ACCENT)


    def _backdrop(self, d, s):
        # rainbow arc bands echoing the rim, above and below
        for base_r, a0, a1 in [(self.R + 128, 3.65, 5.75),
                               (self.R + 128, 0.4, 2.5)]:
            n = 28
            for i in range(n):
                seg = (a1 - a0) / n
                self._arc(d, base_r, a0 + i * seg, a0 + (i + 1) * seg, s,
                          RAINBOW[i % len(RAINBOW)] + (86,), 9)

    def _floor_decor(self, d, s):
        for i in range(14):
            if i % 2:
                continue
            a0 = 2 * math.pi * i / 14
            self._pie(d, self.gear.ring_tip_radius - 6, a0,
                      a0 + 2 * math.pi / 14, s,
                      RAINBOW[i % len(RAINBOW)] + (11,))
        self._floor_rings(d, s, ACCENT,
                          radii=(360, 300, 230, 160, 95))
        self._spokes(d, s, 14, 86, self.gear.ring_tip_radius - 40,
                     RIM_LIGHT, alpha=24)
        self._tick_ring(d, s, 56, self.gear.ring_tip_radius - 38,
                        self.gear.ring_tip_radius - 14, RAINBOW,
                        width=3, major_every=4)
        n = max(8, int(20 * self.detail))
        for i in range(n):
            x, y = self._pt(300, 2 * math.pi * i / n + 0.13)
            self._bolt(d, x, y, 5, s)

    def _collar(self, d, s):
        self._bevel_collar(d, s, marker=ACCENT2)
        # rainbow arc segments riding on the collar band
        n = 42
        for i in range(n):
            a0 = 2 * math.pi * i / n
            self._arc(d, self.R + 26, a0, a0 + 2 * math.pi / n, s,
                      RAINBOW[i % len(RAINBOW)] + (205,), 11)
        # Ring gear teeth: exact collider trapezoids (sse.gear),
        # faceted rainbow shading inside the same polygons.
        for i in range(self.gear.ring_teeth):
            a = 2 * math.pi * i / self.gear.ring_teeth
            pts = self.gear.ring_tooth_polygon((self.cx, self.cy), i)
            col = RAINBOW[i % len(RAINBOW)]
            light = 0.5 + 0.5 * math.cos(a + 2.2)
            base = _lerp(_shade(col, 0.62), _lerp(col, WHITE, 0.35), light)
            self._poly(d, pts, s, fill=_shade(base, 0.72), outline=INK)
            tip_mid = ((pts[1][0] + pts[2][0]) / 2,
                       (pts[1][1] + pts[2][1]) / 2)
            root_mid = ((pts[0][0] + pts[3][0]) / 2,
                        (pts[0][1] + pts[3][1]) / 2)
            self._poly(d, [pts[0], pts[1], tip_mid, root_mid], s,
                       fill=_lerp(base, WHITE, 0.45))
            self._poly(d, [pts[3], root_mid, tip_mid, pts[2]], s,
                       fill=_shade(base, 0.52))
            self._line(d, [tip_mid, root_mid], s,
                       fill=(245, 252, 255, 170),
                       width=max(1, int(1.6 * s)))
            self._line(d, [pts[1], pts[2]], s, fill=(250, 253, 255),
                       width=max(1, int(2.2 * s)))


    # -- mover --------------------------------------------------------
    def _bar_pts(self, ang, r0, r1, hw0, hw1, side0=-1.0, side1=1.0):
        perp = (-math.sin(ang), math.cos(ang))

        def p(r, hw, side):
            q = self._pt(r, ang)
            return (q[0] + perp[0] * hw * side, q[1] + perp[1] * hw * side)
        return [p(r0, hw0, side0), p(r1, hw1, side0),
                p(r1, hw1, side1), p(r0, hw0, side1)]

    def _facet_bar(self, d, s, ang, r0, r1, hw0, hw1, col):
        """Bevelled bar on the sensor centreline: lit facet one side,
        shaded facet the other, bright edge toward the key light."""
        self._poly(d, self._bar_pts(ang, r0, r1, hw0, hw1), s,
                   fill=_shade(col, 0.55), outline=INK)
        self._poly(d, self._bar_pts(ang, r0, r1, hw0, hw1, -1.0, 0.0), s,
                   fill=_lerp(col, WHITE, 0.38))
        self._poly(d, self._bar_pts(ang, r0, r1, hw0, hw1, 0.0, 1.0), s,
                   fill=_shade(col, 0.68))
        edge = self._bar_pts(ang, r0, r1, hw0, hw1, -1.0, -1.0)
        self._line(d, edge[:2], s, fill=(250, 253, 255, 210),
                   width=max(1, int(2.4 * s)))
        edge = self._bar_pts(ang, r0, r1, hw0, hw1, 1.0, 1.0)
        self._line(d, edge[:2], s, fill=(0, 0, 0, 150),
                   width=max(1, int(2.4 * s)))

    def _hub(self, d, s, ang):
        _glow(d, self.cx, self.cy, 34, ACCENT, s, layers=3, peak=70)
        _disc_gradient(d, self.cx, self.cy, 44,
                       _lerp(RIM, WHITE, 0.55), _shade(RIM, 0.4), s,
                       steps=16)
        self._circ(d, self.cx, self.cy, 44, s, outline=RIM_LIGHT,
                   width=max(1, int(4 * s)))
        self._arc(d, 41, 2.6, 5.25, s, (245, 252, 255, 180), 4)
        for i in range(6):
            a = ang + 2 * math.pi * i / 6
            x, y = self._pt(31, a)
            self._bolt(d, x, y, 6.5, s)
        _glow(d, self.cx, self.cy, 15, ACCENT, s, layers=4, peak=120)
        _disc_gradient(d, self.cx, self.cy, 16,
                       _lerp(ACCENT, WHITE, 0.65), ACCENT, s, steps=12)
        self._circ(d, self.cx - 5, self.cy - 6, 4.5, s,
                   fill=(255, 255, 255, 240))

    def _draw_mover(self, img, frame, s):
        d = ImageDraw.Draw(img, "RGBA")
        movers = {m.get("id"): m for m in frame.get("movers") or []}
        if CONFIG["mechanic"] == "gear_ball":
            m = movers.get("gear_ball") or {}
            orbit = self.gear.orbit_radius
            x = float(m.get("x", self.cx))
            y = float(m.get("y", self.cy - orbit))
            self._draw_gear_ball(d, s, x, y, float(m.get("angle", 0.0)))
            return
        ang = frame.get("blade_angle")
        if ang is None and "blade" in movers:
            ang = movers["blade"].get("angle")
        ang = -math.pi / 2 if ang is None else float(ang)
        p0 = self._pt(self.blade_inner, ang)
        p1 = self._pt(self.blade_outer, ang)
        # soft layered shadow, offset down-right from the key light
        for off, alpha, width in [(16, 34, 58), (11, 52, 48), (7, 74, 40)]:
            self._line(d, [(p0[0] + off, p0[1] + off + 4),
                           (p1[0] + off, p1[1] + off + 4)], s,
                       fill=(0, 0, 0, alpha), width=max(1, int(width * s)))
        # coloured glow underlay centred on the sensor segment
        for alpha, width in [(36, 62), (54, 46)]:
            self._line(d, [p0, p1], s, fill=ACCENT + (alpha,),
                       width=max(1, int(width * s)))
        self._rod(d, s, ang, p0, p1)
        self._hub(d, s, ang)


    def _draw_gear_ball(self, d, s, gx, gy, spin):
        """Rainbow spiked gear ball: faceted rainbow teeth (exact
        engine polygons), gradient violet-steel body, glowing core."""
        gear = self.gear
        rr = gear.ball_tip_radius
        for k, alpha in [(1.06, 36), (1.0, 62), (0.94, 88)]:
            d.ellipse([(gx - rr * k + 8) * s, (gy - rr * k + 14) * s,
                       (gx + rr * k + 8) * s, (gy + rr * k + 14) * s],
                      fill=(0, 0, 0, alpha))
        _glow(d, gx, gy, rr * 0.72, ACCENT, s, layers=3, peak=28)
        cos_p, sin_p = math.cos(spin), math.sin(spin)
        for i in range(gear.ball_teeth):
            local = gear.ball_tooth_polygon_local(i)
            pts = [(gx + x * cos_p - y * sin_p, gy + x * sin_p + y * cos_p)
                   for x, y in local]
            a = spin + 2 * math.pi * i / gear.ball_teeth
            col = RAINBOW[i % len(RAINBOW)]
            light = 0.5 + 0.5 * math.cos(a + 2.2)
            base = _lerp(_shade(col, 0.6), _lerp(col, WHITE, 0.4), light)
            self._poly(d, pts, s, fill=_shade(base, 0.7), outline=INK)
            tip_mid = ((pts[1][0] + pts[2][0]) / 2,
                       (pts[1][1] + pts[2][1]) / 2)
            root_mid = ((pts[0][0] + pts[3][0]) / 2,
                        (pts[0][1] + pts[3][1]) / 2)
            self._poly(d, [pts[0], pts[1], tip_mid, root_mid], s,
                       fill=_lerp(base, WHITE, 0.48))
            self._poly(d, [pts[3], root_mid, tip_mid, pts[2]], s,
                       fill=_shade(base, 0.5))
            self._line(d, [tip_mid, root_mid], s,
                       fill=(245, 252, 255, 180),
                       width=max(1, int(1.8 * s)))
            self._line(d, [pts[1], pts[2]], s, fill=(250, 253, 255),
                       width=max(1, int(2.4 * s)))
        root = gear.ball_root_radius
        _disc_gradient(d, gx, gy, root + 3, _lerp(RIM, WHITE, 0.62),
                       _shade(RIM, 0.32), s, steps=22)
        for rad, col, width in [(root - 10, _shade(RIM, 0.35), 6),
                                (root - 26, _lerp(RIM, WHITE, 0.45), 3),
                                (58, _shade(RIM, 0.4), 5),
                                (44, _lerp(RIM, WHITE, 0.5), 3)]:
            d.ellipse([(gx - rad) * s, (gy - rad) * s,
                       (gx + rad) * s, (gy + rad) * s],
                      outline=col, width=max(1, int(width * s)))
        # rainbow arc inlay on the body, rotating with the ball
        for i in range(12):
            a0 = spin + 2 * math.pi * i / 12
            self._arc(d, root - 18, a0, a0 + 2 * math.pi / 12, s,
                      RAINBOW[i % len(RAINBOW)] + (200,), 7, cx=gx, cy=gy)
        d.arc([(gx - root + 3) * s, (gy - root + 3) * s,
               (gx + root - 3) * s, (gy + root - 3) * s],
              start=150, end=300, fill=(240, 250, 255, 180),
              width=max(1, int(4.5 * s)))
        d.arc([(gx - root + 3) * s, (gy - root + 3) * s,
               (gx + root - 3) * s, (gy + root - 3) * s],
              start=20, end=120, fill=(0, 0, 0, 110),
              width=max(1, int(5 * s)))
        # spokes + bolt holes with glowing pins
        for i in range(6):
            a = spin + 2 * math.pi * i / 6
            x, y = gx + 68 * math.cos(a), gy + 68 * math.sin(a)
            d.line([gx * s, gy * s, x * s, y * s], fill=_shade(RIM, 0.55),
                   width=max(1, int(15 * s)))
            d.line([(gx - 4) * s, (gy - 4) * s, (x - 4) * s, (y - 4) * s],
                   fill=_lerp(RIM, WHITE, 0.6) + (120,),
                   width=max(1, int(3 * s)))
            self._circ(d, x, y, 11, s, fill=(9, 15, 25),
                       outline=RIM_LIGHT, width=max(1, int(2 * s)))
            pin = RAINBOW[i % len(RAINBOW)]
            _glow(d, x, y, 3.4, pin, s, layers=2, peak=100)
            self._circ(d, x, y, 3.2, s, fill=_lerp(pin, WHITE, 0.8))
        # hub + pink core with rotating tick ring
        _disc_gradient(d, gx, gy, 34, _lerp(RIM, WHITE, 0.7),
                       _shade(RIM, 0.5), s)
        for i in range(12):
            a = spin * 1.7 + 2 * math.pi * i / 12
            x0, y0 = gx + 24 * math.cos(a), gy + 24 * math.sin(a)
            x1, y1 = gx + 29 * math.cos(a), gy + 29 * math.sin(a)
            d.line([x0 * s, y0 * s, x1 * s, y1 * s], fill=ACCENT + (190,),
                   width=max(1, int(2.6 * s)))
        _glow(d, gx, gy, 16, ACCENT, s, layers=4, peak=120)
        _disc_gradient(d, gx, gy, 15, _lerp(ACCENT, WHITE, 0.7), ACCENT,
                       s, steps=12)
        self._circ(d, gx, gy, 15, s, outline=_lerp(ACCENT, WHITE, 0.75),
                   width=max(1, int(2 * s)))
        self._circ(d, gx - 4, gy - 6, 3.5, s, fill=(255, 248, 240))


    # -- balls / burst ------------------------------------------------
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
            col = _lerp(_lerp(color, WHITE, 0.34), _shade(color, 0.5),
                        f ** 0.75)
            d.ellipse([c + ox - rad, c + oy - rad, c + ox + rad,
                       c + oy + rad], fill=col + (255,))
        d.ellipse([c - rr, c - rr, c + rr, c + rr],
                  outline=_shade(color, 0.35) + (255,), width=max(1, ss))
        # bounce light along the lower rim + crisp specular
        d.arc([c - rr * 0.86, c - rr * 0.86, c + rr * 0.86, c + rr * 0.86],
              start=25, end=140,
              fill=_lerp(color, WHITE, 0.55) + (170,),
              width=max(1, int(rr * 0.14)))
        d.ellipse([c - rr * 0.52, c - rr * 0.66, c - rr * 0.14,
                   c - rr * 0.30], fill=(255, 255, 255, 240))
        d.ellipse([c + rr * 0.28, c + rr * 0.34, c + rr * 0.46,
                   c + rr * 0.48], fill=(255, 255, 255, 90))
        spr = big.resize((size, size), Image.LANCZOS)
        self._ball_cache[key] = spr
        return spr

    def _draw_trails(self, image, entities, s):
        overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
        od = ImageDraw.Draw(overlay)
        steps = max(3, int(7 * self.detail))
        for ent in entities:
            color = BALL_COLORS[int(ent.get("generation", 0))
                                % len(BALL_COLORS)]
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

    def _ball_underlay(self, d, entities, s):
        pass

    def draw_frame(self, image, frame):
        w, h = image.size
        s = w / W
        image.paste(self._background(w, h), (0, 0))
        state = frame.get("state", "running")
        if state != "post_burst":
            self._draw_mover(image, frame, s)
        entities = frame.get("entities", [])
        self._draw_trails(image, entities, s)
        d = ImageDraw.Draw(image, "RGBA")
        self._ball_underlay(d, entities, s)
        for ent in entities:
            color = BALL_COLORS[int(ent.get("generation", 0))
                                % len(BALL_COLORS)]
            spr = self._ball_sprite(float(ent.get("radius", 15)), color, s)
            x, y = float(ent["x"]) * s, float(ent["y"]) * s
            image.paste(spr, (int(x - spr.width / 2),
                              int(y - spr.height / 2)), spr)
        if state == "post_burst":
            self._draw_burst(image, frame, s)

    def _draw_burst(self, image, frame, s):
        d = ImageDraw.Draw(image, "RGBA")
        t = float(frame.get("time_s", 0.0))
        bt = self._burst_time if self._burst_time is not None else t
        age = max(0.0, t - bt)
        fade = max(0.0, 1 - age * 0.55)
        # rim flash + layered shock rings
        for ring_r, col, width, a0 in [(self.R + age * 260, ACCENT, 7, 210),
                                       (self.R + age * 180, ACCENT2, 4, 150),
                                       (self.R + age * 340, RIM_LIGHT, 3, 120)]:
            alpha = int(a0 * fade)
            if alpha > 0:
                self._circ(d, self.cx, self.cy, ring_r, s,
                           outline=col + (alpha,),
                           width=max(1, int(width * s)))
        rng = random.Random(CONFIG["seed"] + 99)
        shard_cols = [ACCENT, ACCENT2, RIM_LIGHT] + BALL_COLORS
        for i in range(int(110 * self.detail)):
            a = rng.uniform(0, 2 * math.pi)
            dist = self.R + age * rng.uniform(120, 460)
            x, y = self._pt(dist, a)
            size = rng.uniform(9, 36)
            rot = a + age * rng.uniform(-3.4, 3.4)
            pts = [(x + size * math.cos(rot + k * 2.4),
                    y + size * 0.45 * math.sin(rot + k * 2.4))
                   for k in range(3)]
            col = shard_cols[i % len(shard_cols)]
            alpha = max(0, int(235 * fade))
            self._poly(d, pts, s, fill=col + (alpha,),
                       outline=(10, 14, 22, 160))
            mid = ((pts[0][0] + pts[1][0]) / 2, (pts[0][1] + pts[1][1]) / 2)
            self._poly(d, [pts[0], mid, pts[2]], s,
                       fill=_lerp(col, WHITE, 0.55) + (alpha,))
        # sparks + candy confetti dots
        for i in range(int(70 * self.detail)):
            a = rng.uniform(0, 2 * math.pi)
            dist = self.R + age * rng.uniform(200, 560)
            x, y = self._pt(dist, a)
            ln = rng.uniform(10, 30)
            col = BALL_COLORS[i % len(BALL_COLORS)] if i % 3 == 0 \
                else (255, 240, 210)
            alpha = max(0, int(220 * fade))
            self._line(d, [(x - ln * math.cos(a), y - ln * math.sin(a)),
                           (x, y)], s, fill=col + (alpha,),
                       width=max(1, int(2.4 * s)))
            if i % 2 == 0:
                self._circ(d, x, y, 3.4, s,
                           fill=col + (max(0, int(230 * fade)),))
