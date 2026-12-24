"""Spiked Ball Arena — simple pitch-black theme (v1.2).

Research-led simplification: solid pitch-black field (spec background is
honoured as a flat fill, so a black spec gives pure #000000 corners), one
huge silver internal ring gear, and one orbiting spiked gear ball that
rolls around the inside and scoops through the pile at the bottom.
Glossy stage-colour balls take a deterministic spectrum hue from their
generation.  No starfield, nebula, glow, trails, floor grid or text.

No robot, no arm.  Ring teeth and ball teeth drawn here are exactly the
polygons the engine builds colliders/sensors from (sse.gear), so gear
meshing and sensor alignment are unchanged.  Bake-only: draw_frame never
advances physics; the gear ball centre and spin come from the baked
mover snapshot.  Burst removes the ring gear and gear ball; silver
shards fly out while the baked balls spill.
asset_detail.level scales shard count only.
"""
from __future__ import annotations

import colorsys
import math
import random
import sys
from pathlib import Path

from PIL import Image, ImageDraw

# Theme modules are materialized into run folders; sse.gear may not be
# importable there, so fall back to the same math inline if needed.
try:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "src"))
    from sse.gear import GearMesh, gear_from_spec
except Exception:  # pragma: no cover - materialized copy fallback
    GearMesh = None
    gear_from_spec = None

W, H = 1080, 1920
CX, CY = 540.0, 960.0
INK = (0, 0, 0)
SILVER_DARK = (86, 94, 106)
SILVER = (168, 178, 192)
SILVER_LIGHT = (222, 230, 240)
SILVER_PALE = (244, 248, 252)
EDGE = (28, 32, 38)


def generation_color(generation: int) -> tuple[int, int, int]:
    """Deterministic stage colour: hue steps 30 degrees per generation.

    Generation 0 is red, then orange, yellow, green, cyan, blue, violet,
    magenta and back around the spectrum every 12 generations.
    """
    hue = ((int(generation) % 12) * 30.0) / 360.0
    r, g, b = colorsys.hsv_to_rgb(hue, 0.78, 1.0)
    return (round(r * 255), round(g * 255), round(b * 255))


BALL_COLORS = [generation_color(i) for i in range(12)]


def _parse_hex(value, default):
    if not isinstance(value, str):
        return default
    raw = value.strip().lstrip("#")
    if len(raw) == 3:
        raw = "".join(ch * 2 for ch in raw)
    if len(raw) != 6:
        return default
    try:
        return (int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16))
    except ValueError:
        return default


def _lerp(a, b, t):
    t = max(0.0, min(1.0, t))
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def _shade(col, f):
    return tuple(max(0, min(255, int(round(c * f)))) for c in col)


def _disc_gradient(d, cx, cy, r, inner, outer, s, steps=18, light=(-0.35, -0.4)):
    """Concentric discs with the centre drifting toward the key light."""
    for i in range(steps, 0, -1):
        f = i / steps
        rr = r * f
        ox, oy = light[0] * r * (1 - f), light[1] * r * (1 - f)
        d.ellipse([(cx + ox - rr) * s, (cy + oy - rr) * s,
                   (cx + ox + rr) * s, (cy + oy + rr) * s],
                  fill=_lerp(inner, outer, f ** 0.8))


class _GearFallback:
    """Inline copy of sse.gear math for materialized run copies."""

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
        self.spec = spec if isinstance(spec, dict) else {}
        self.meta = meta if isinstance(meta, dict) else {}
        self.events = events or []
        # Flat solid background; default pitch black.
        self.ink = _parse_hex(self.spec.get("background"), INK)
        sim = self.spec.get("simulation", {})
        gear = None
        if gear_from_spec is not None:
            try:
                gear = gear_from_spec(sim)
            except Exception:
                gear = None
        if gear is None:
            raw = ((sim.get("mover") or {}).get("gear") or {})
            gear = _GearFallback(int(raw.get("ring_teeth", 43)),
                                 int(raw.get("ball_teeth", 12)),
                                 float(raw.get("module_px", 20)),
                                 float(raw.get("backlash", 0.92)))
        self.gear = gear
        self.R = gear.ring_root_radius
        detail = (self.spec.get("visual_design") or {}).get("asset_detail") or {}
        raw_d = float(detail.get("level", 1.0)) if isinstance(detail, dict) else 1.0
        self.detail = max(0.3, min(2.5, raw_d))
        self._bg_cache = {}
        self._ball_cache = {}
        self._burst_time = None
        for ev in self.events:
            if ev.get("type") in ("burst", "burst_trigger", "payoff_trigger"):
                self._burst_time = float(ev.get("time_s", ev.get("time", 0)) or 0)
                break

    # -- background: solid black + silver ring gear --------------------
    def _background(self, w, h, bursted=False):
        key = (w, h, bursted)
        if key in self._bg_cache:
            return self._bg_cache[key]
        s = w / W
        img = Image.new("RGB", (w, h), self.ink)
        if bursted:
            # Ring gear gone: plain solid field for the spill.
            self._bg_cache[key] = img
            return img
        d = ImageDraw.Draw(img, "RGBA")
        R = self.R
        # Solid interior disc (same flat colour as the background).
        d.ellipse([(CX - R) * s, (CY - R) * s, (CX + R) * s, (CY + R) * s],
                  fill=self.ink)
        # Thin silver outer rim just outside the tooth roots.
        for rr, col, width in [(R + 16, SILVER_DARK, 12),
                               (R + 13, SILVER, 5),
                               (R + 24, _shade(SILVER_DARK, 0.7), 2)]:
            d.ellipse([(CX - rr) * s, (CY - rr) * s,
                       (CX + rr) * s, (CY + rr) * s],
                      outline=col, width=max(1, int(width * s)))
        d.arc([(CX - R - 13) * s, (CY - R - 13) * s,
               (CX + R + 13) * s, (CY + R + 13) * s],
              start=150, end=300, fill=SILVER_PALE + (140,),
              width=max(1, int(3 * s)))
        # Ring gear teeth: exact collider trapezoids (sse.gear), plain
        # faceted silver shading inside the same polygons.
        for i in range(self.gear.ring_teeth):
            a = 2 * math.pi * i / self.gear.ring_teeth
            pts = self.gear.ring_tooth_polygon((CX, CY), i)
            light = 0.5 + 0.5 * math.cos(a + 2.2)
            base_col = _lerp((110, 120, 134), (228, 236, 246), light)
            d.polygon([(x * s, y * s) for x, y in pts],
                      fill=_shade(base_col, 0.78), outline=EDGE)
            tip_mid = ((pts[1][0] + pts[2][0]) / 2, (pts[1][1] + pts[2][1]) / 2)
            root_mid = ((pts[0][0] + pts[3][0]) / 2, (pts[0][1] + pts[3][1]) / 2)
            d.polygon([(x * s, y * s) for x, y in (pts[0], pts[1], tip_mid, root_mid)],
                      fill=_lerp(base_col, SILVER_PALE, 0.45))
            d.polygon([(x * s, y * s) for x, y in (pts[3], root_mid, tip_mid, pts[2])],
                      fill=_shade(base_col, 0.58))
            d.line([pts[1][0] * s, pts[1][1] * s, pts[2][0] * s, pts[2][1] * s],
                   fill=SILVER_PALE, width=max(1, int(2.0 * s)))
        self._bg_cache[key] = img
        return img

    # -- balls: glossy, subtle specular, no halo or trails -------------
    def _ball_sprite(self, radius, color, s):
        r = max(3, int(round(radius * s)))
        key = (r, color)
        if key in self._ball_cache:
            return self._ball_cache[key]
        ss = 4
        pad = max(2, int(r * 0.12))
        size = (r + pad) * 2
        big = Image.new("RGBA", (size * ss, size * ss), (0, 0, 0, 0))
        d = ImageDraw.Draw(big)
        c = size * ss / 2
        rr = r * ss
        steps = 22
        for i in range(steps, 0, -1):
            f = i / steps
            rad = rr * f
            ox, oy = -0.36 * rr * (1 - f), -0.40 * rr * (1 - f)
            col = _lerp(_lerp(color, (255, 255, 255), 0.30),
                        _shade(color, 0.42), f ** 0.75)
            d.ellipse([c + ox - rad, c + oy - rad, c + ox + rad, c + oy + rad],
                      fill=col + (255,))
        d.ellipse([c - rr, c - rr, c + rr, c + rr],
                  outline=_shade(color, 0.32) + (255,), width=max(1, ss))
        # One subtle specular pin, upper-left.
        d.ellipse([c - rr * 0.52, c - rr * 0.64, c - rr * 0.22, c - rr * 0.38],
                  fill=(255, 255, 255, 205))
        spr = big.resize((size, size), Image.LANCZOS)
        self._ball_cache[key] = spr
        return spr

    # -- spiked gear ball ----------------------------------------------
    def _draw_gear_ball(self, img, gx, gy, spin, s):
        """Plain silver spiked ball.  Tooth polygons exactly as the
        engine builds them; body is brushed silver with dark cutouts."""
        d = ImageDraw.Draw(img, "RGBA")
        gear = self.gear
        cos_p, sin_p = math.cos(spin), math.sin(spin)
        for i in range(gear.ball_teeth):
            local = gear.ball_tooth_polygon_local(i)
            pts = [(gx + x * cos_p - y * sin_p, gy + x * sin_p + y * cos_p)
                   for x, y in local]
            a = spin + 2 * math.pi * i / gear.ball_teeth
            light = 0.5 + 0.5 * math.cos(a + 2.2)
            base_col = _lerp((116, 126, 140), (236, 242, 250), light)
            d.polygon([(x * s, y * s) for x, y in pts],
                      fill=_shade(base_col, 0.78), outline=EDGE)
            tip_mid = ((pts[1][0] + pts[2][0]) / 2, (pts[1][1] + pts[2][1]) / 2)
            root_mid = ((pts[0][0] + pts[3][0]) / 2, (pts[0][1] + pts[3][1]) / 2)
            d.polygon([(x * s, y * s) for x, y in (pts[0], pts[1], tip_mid, root_mid)],
                      fill=_lerp(base_col, SILVER_PALE, 0.45))
            d.polygon([(x * s, y * s) for x, y in (pts[3], root_mid, tip_mid, pts[2])],
                      fill=_shade(base_col, 0.58))
            d.line([pts[1][0] * s, pts[1][1] * s, pts[2][0] * s, pts[2][1] * s],
                   fill=SILVER_PALE, width=max(1, int(2.2 * s)))
        root = gear.ball_root_radius
        _disc_gradient(d, gx, gy, root + 3, (196, 206, 220), (52, 60, 72), s,
                       steps=22)
        for rad, col, width in [(root - 8, EDGE, 5),
                                (root - 24, SILVER, 3),
                                (56, EDGE, 4)]:
            d.ellipse([(gx - rad) * s, (gy - rad) * s,
                       (gx + rad) * s, (gy + rad) * s],
                      outline=col, width=max(1, int(width * s)))
        d.arc([(gx - root + 3) * s, (gy - root + 3) * s,
               (gx + root - 3) * s, (gy + root - 3) * s],
              start=150, end=300, fill=SILVER_PALE + (170,),
              width=max(1, int(4 * s)))
        # Six dark cutouts on spokes, rotating with the ball.
        for i in range(6):
            a = spin + 2 * math.pi * i / 6
            x, y = gx + 68 * math.cos(a), gy + 68 * math.sin(a)
            d.line([gx * s, gy * s, x * s, y * s], fill=(70, 80, 94),
                   width=max(1, int(13 * s)))
            d.ellipse([(x - 12) * s, (y - 12) * s, (x + 12) * s, (y + 12) * s],
                      fill=(10, 12, 16), outline=SILVER_LIGHT,
                      width=max(1, int(2 * s)))
        # Plain hub with a subtle specular.
        _disc_gradient(d, gx, gy, 32, (232, 238, 246), (96, 106, 120), s)
        d.ellipse([(gx - 32) * s, (gy - 32) * s, (gx + 32) * s, (gy + 32) * s],
                  outline=EDGE, width=max(1, int(2 * s)))
        d.ellipse([(gx - 13) * s, (gy - 17) * s, (gx - 3) * s, (gy - 8) * s],
                  fill=(255, 255, 255, 220))

    def draw_frame(self, image, frame):
        w, h = image.size
        s = w / W
        state = frame.get("state", "running")
        bursted = state == "post_burst"
        image.paste(self._background(w, h, bursted=bursted), (0, 0))
        movers = frame.get("movers") or []
        # One or two gear balls (zero-g artefact_count 2 = opposite
        # phase gear_ball_2); dedupe by id for older bakes.
        gear_movers = list({m.get("id"): m for m in movers
                            if str(m.get("id", "")).startswith("gear_ball")}.values())
        if not bursted:
            for gear_mover in gear_movers:
                self._draw_gear_ball(image, float(gear_mover["x"]),
                                     float(gear_mover["y"]),
                                     float(gear_mover["angle"]), s)
        for ent in frame.get("entities", []) or []:
            color = generation_color(int(ent.get("generation", 0)))
            spr = self._ball_sprite(float(ent.get("radius", 15)), color, s)
            x, y = float(ent["x"]) * s, float(ent["y"]) * s
            image.paste(spr, (int(x - spr.width / 2), int(y - spr.height / 2)), spr)
        if bursted:
            self._draw_burst(image, frame, s)

    def _draw_burst(self, image, frame, s):
        """Thin silver ring + silver shards; balls spill from the bake."""
        d = ImageDraw.Draw(image, "RGBA")
        t = float(frame.get("time_s", 0.0))
        bt = self._burst_time if self._burst_time is not None else t
        age = max(0.0, t - bt)
        if age > 2.4:
            return
        fade = max(0.0, 1 - age * 0.5)
        if age <= 1.1:
            ring_r = self.R + 620 * age
            alpha = int(190 * (1 - age / 1.1) ** 1.3)
            if alpha > 0:
                d.ellipse([(CX - ring_r) * s, (CY - ring_r) * s,
                           (CX + ring_r) * s, (CY + ring_r) * s],
                          outline=SILVER_LIGHT + (alpha,),
                          width=max(1, int(3 * s)))
        rng = random.Random(99)
        shards = int(84 * self.detail)
        for i in range(shards):
            a = rng.uniform(0, 2 * math.pi)
            speed = rng.uniform(140, 520)
            dist = self.R + age * speed
            x = CX + dist * math.cos(a)
            y = CY + dist * math.sin(a) + 240 * age * age
            size = rng.uniform(10, 34)
            rot = a + age * rng.uniform(-3.0, 3.0)
            pts = [(x + size * math.cos(rot + k * 2.4),
                    y + size * 0.45 * math.sin(rot + k * 2.4)) for k in range(3)]
            col = SILVER_LIGHT if i % 3 else SILVER
            alpha = max(0, int(235 * fade))
            d.polygon([(px * s, py * s) for px, py in pts],
                      fill=col + (alpha,), outline=EDGE + (160,))
            mid = ((pts[0][0] + pts[1][0]) / 2, (pts[0][1] + pts[1][1]) / 2)
            d.polygon([(px * s, py * s) for px, py in (pts[0], mid, pts[2])],
                      fill=_lerp(col, (255, 255, 255), 0.5) + (alpha,))
