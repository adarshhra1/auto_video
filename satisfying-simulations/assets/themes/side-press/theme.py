"""Rich renderer shared by the four format-A impact mover themes.

One module, four distinct machines, identical physics geometry:

- ``bottom_hammer``  -- forge hammer: riveted anvil head, glowing strike
  plate, chrome piston, guide columns and a floor housing.
- ``side_press``     -- hydraulic press: twin ram plates, chrome piston
  rods, wall-mounted cylinder barrels, pressure gauges and hoses.
- ``spring_plunger`` -- spring plunger: mushroom head on a shaded coil
  spring over a guide rod, ringed pedestal base.
- ``orbiting_cutter``-- orbiting saw: truss arm, toothed spinning disc
  whose rim ends exactly at the sensor tip, orbit track and centre hub.

The renderer consumes baked frame data only.  It never advances physics,
invents motion, or moves a contact surface: every mover silhouette stays
inside the envelope the original flat renderer used (hammer head
300x64 at the mover point, press plate 56x300 with its wedge tip 38px
from centre, plunger cap/spring envelope, cutter arm 320px from the
mover point), and the chamber wall stays at radius 460 around
(540, 960) in 1080x1920 logical space.  Balls are drawn in front of the
mover so contact stays readable; the chamber rim is drawn last so balls
read as contained.

Detail is scalable through ``visual_design.asset_detail`` (the validated
knobs in ``ASSET_DETAIL_DEFAULTS``): rivets, bracket plates, dial ticks,
wall segments, burst shards, mover glow, orb halo, metal tint and the
jewel / shock colours.  No text is ever drawn.
"""
from __future__ import annotations

import math
import random
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

CX, CY = 540.0, 960.0
CHAMBER_R = 460.0

ASSET_DETAIL_DEFAULTS: dict[str, Any] = {
    "rivet_count": 48,
    "bracket_plates": 12,
    "dial_ticks": 120,
    "wall_segment_count": 200,
    "shard_count": 220,
    "blade_jewel_color": "#FFD166",
    "shock_color": "#FFB35C",
    "blade_glow": 1.25,
    "orb_halo": 1.0,
    "bronze_tint": 0.0,
}

# Per-machine identity.  ``accent`` is the working light of the machine,
# ``accent2`` its secondary glow, the metals shade its bodywork.
IDENTITIES: dict[str, dict[str, Any]] = {
    "bottom_hammer": {
        "accent": (255, 122, 26), "accent2": (255, 196, 92),
        "jewel": (255, 209, 102), "shock": (255, 179, 92),
        "metal_hi": (96, 104, 112), "metal": (52, 58, 64),
        "metal_lo": (22, 26, 30), "bg_tint": (26, 14, 6),
        "pattern": "embers",
    },
    "side_press": {
        "accent": (34, 211, 238), "accent2": (125, 240, 255),
        "jewel": (103, 232, 249), "shock": (103, 232, 249),
        "metal_hi": (104, 122, 130), "metal": (48, 64, 72),
        "metal_lo": (18, 28, 34), "bg_tint": (4, 18, 24),
        "pattern": "blueprint",
    },
    "spring_plunger": {
        "accent": (217, 70, 239), "accent2": (167, 139, 250),
        "jewel": (240, 171, 252), "shock": (232, 121, 249),
        "metal_hi": (118, 110, 138), "metal": (62, 56, 82),
        "metal_lo": (26, 22, 40), "bg_tint": (18, 6, 28),
        "pattern": "rings",
    },
    "orbit_cutter": {
        "accent": (56, 189, 248), "accent2": (224, 242, 254),
        "jewel": (125, 211, 252), "shock": (125, 211, 252),
        "metal_hi": (110, 128, 146), "metal": (54, 68, 86),
        "metal_lo": (20, 28, 40), "bg_tint": (4, 12, 28),
        "pattern": "spokes",
    },
}
IDENTITIES["radial_sweep"] = IDENTITIES["orbit_cutter"]

DEFAULT_PALETTE = ["#FFE0AD", "#FF9742", "#37DCC7", "#F15B4C", "#A37EFF"]


def _parse_hex(value: Any, default: tuple[int, int, int]) -> tuple[int, int, int]:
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


def _mix(a: tuple[int, ...], b: tuple[int, ...], t: float) -> tuple[int, int, int]:
    t = max(0.0, min(1.0, t))
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(3))  # type: ignore[return-value]


def _shift(rgb: tuple[int, int, int], tint: float) -> tuple[int, int, int]:
    if abs(tint) < 1e-9:
        return rgb
    factor = 1.0 + float(tint)
    return tuple(max(0, min(255, int(round(c * factor)))) for c in rgb)  # type: ignore[return-value]


def _rgba(rgb: tuple[int, int, int], alpha: float) -> tuple[int, int, int, int]:
    return (rgb[0], rgb[1], rgb[2], max(0, min(255, int(round(alpha)))))


class Theme:
    """Designed impact-mover renderer (see module docstring)."""

    def __init__(self, spec: dict[str, Any], meta: dict[str, Any],
                 events: list[dict[str, Any]]) -> None:
        self.spec = spec or {}
        self.meta = meta or {}
        self.events = events or []
        self.background_hex = self.spec.get("background", "#080B0F")
        self.ink = _parse_hex(self.background_hex, (8, 11, 15))
        palette = self.spec.get("palette") or DEFAULT_PALETTE
        self.palette = [
            _parse_hex(c, _parse_hex(DEFAULT_PALETTE[i % len(DEFAULT_PALETTE)], (255, 255, 255)))
            for i, c in enumerate(palette)
        ] or [_parse_hex(c, (255, 255, 255)) for c in DEFAULT_PALETTE]
        mover_spec = (self.spec.get("simulation", {}).get("mover") or {})
        self.kind = mover_spec.get("kind", "radial_sweep")
        self.frequency = float(mover_spec.get("frequency_hz") or 0.6)
        self.identity = IDENTITIES.get(self.kind, IDENTITIES["radial_sweep"])

        visual = self.spec.get("visual_design") if isinstance(self.spec.get("visual_design"), dict) else {}
        raw_detail = visual.get("asset_detail") if isinstance(visual.get("asset_detail"), dict) else {}
        if not raw_detail and isinstance(self.spec.get("asset_detail"), dict):
            raw_detail = self.spec["asset_detail"]
        detail = dict(ASSET_DETAIL_DEFAULTS)
        # Per-machine jewel/shock defaults unless the spec overrides them.
        detail["blade_jewel_color"] = "#%02X%02X%02X" % self.identity["jewel"]
        detail["shock_color"] = "#%02X%02X%02X" % self.identity["shock"]
        detail.update(raw_detail)
        self.detail = detail
        self.rivet_count = max(0, int(detail["rivet_count"]))
        self.bracket_plates = max(0, int(detail["bracket_plates"]))
        self.dial_ticks = max(0, int(detail["dial_ticks"]))
        self.wall_segment_count = max(24, int(detail["wall_segment_count"]))
        self.shard_count = max(0, int(detail["shard_count"]))
        self.jewel = _parse_hex(detail["blade_jewel_color"], self.identity["jewel"])
        self.shock = _parse_hex(detail["shock_color"], self.identity["shock"])
        self.blade_glow = max(0.0, float(detail["blade_glow"]))
        self.orb_halo = max(0.0, float(detail["orb_halo"]))
        tint = float(detail["bronze_tint"])
        self.accent = self.identity["accent"]
        self.accent2 = self.identity["accent2"]
        self.metal_hi = _shift(self.identity["metal_hi"], tint)
        self.metal = _shift(self.identity["metal"], tint)
        self.metal_lo = _shift(self.identity["metal_lo"], tint)

        burst = next((e for e in self.events if e.get("type") == "burst"), None)
        self.burst_time = None if burst is None else float(burst["time_s"])
        # Recent split/contact events drive impact sparks when positions exist.
        self.impact_events = [
            e for e in self.events
            if e.get("type") != "burst" and "time_s" in e and "x" in e and "y" in e
            and any(k in str(e.get("type", "")) for k in ("split", "contact", "impact"))
        ]

        self._prepared_key: tuple[int, int] | None = None
        self._ball_cache: dict[tuple[int, int], Image.Image] = {}
        self._prev_balls: dict[Any, tuple[float, float, float]] = {}

    # ------------------------------------------------------------------
    # Static preparation (once per target resolution)
    # ------------------------------------------------------------------
    def _prepare(self, width: int, height: int) -> None:
        if self._prepared_key == (width, height):
            return
        self.scale = width / 1080.0
        self.width, self.height = width, height
        self._ball_cache = {}
        self.bg = self._build_background(width, height)
        self.rim = self._build_rim()
        self.glow_sprite = self._build_glow()
        self.hammer_head = self._build_hammer_head()
        self.press_plate = self._build_press_plate()
        self.plunger_head = self._build_plunger_head()
        self.plunger_base = self._build_plunger_base()
        self.cutter_arm = self._build_cutter_arm()
        self.cutter_disc = self._build_cutter_disc()
        self.hub = self._build_hub()
        self.shards = self._build_shards()
        self._prepared_key = (width, height)

    def _build_background(self, width: int, height: int) -> Image.Image:
        s = self.scale
        yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)
        cx, cy = CX * s, CY * s
        dist = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2) / max(1.0, 760.0 * s)
        vertical = (yy / max(1, height))[..., None]
        top = np.array(_mix(self.ink, self.identity["bg_tint"], 0.55), np.float32)
        bottom = np.array(_mix(self.ink, (0, 0, 0), 0.45), np.float32)
        img = top[None, None, :] * (1 - vertical) + bottom[None, None, :] * vertical
        # Radial machine glow behind the chamber + soft vignette.
        glow = np.exp(-(dist ** 2) * 1.9)[..., None]
        img += np.array(self.accent, np.float32)[None, None, :] * glow * 0.16
        vignette = np.clip(1.0 - 0.55 * np.clip(dist - 0.75, 0, None) ** 2, 0.35, 1.0)
        img *= vignette[..., None]
        # Chamber interior: glassy disc, lighter toward the top-left light.
        chamber = dist * 760.0 <= CHAMBER_R
        light = np.clip(1.0 - ((xx - (cx - 190 * s)) ** 2 + (yy - (cy - 240 * s)) ** 2)
                        / max(1.0, (720 * s) ** 2), 0, 1)
        interior = (np.array(_mix(self.ink, self.metal, 0.30), np.float32)[None, None, :]
                    + np.array(self.accent, np.float32)[None, None, :] * 0.05
                    + light[..., None] * 15.0)
        img = np.where(chamber[..., None], interior, img)
        # Inner shadow just inside the wall for depth.
        ring_dist = np.abs(dist * 760.0 - (CHAMBER_R - 14))
        shadow = np.exp(-(ring_dist / 26.0) ** 2)[..., None]
        img *= np.where(chamber[..., None], 1.0 - 0.38 * shadow, 1.0)
        image = Image.fromarray(np.clip(img, 0, 255).astype(np.uint8), "RGB")
        draw = ImageDraw.Draw(image, "RGBA")
        self._draw_backdrop(draw, s)
        self._draw_chamber_back(draw, s)
        return image

    def _draw_backdrop(self, draw: ImageDraw.ImageDraw, s: float) -> None:
        """Architecture + per-machine pattern behind the chamber."""
        cx, cy = CX * s, CY * s
        # Grand arch and side columns with accent light strips.
        for r, alpha, wdt in ((640, 46, 3), (596, 30, 2)):
            draw.arc((cx - r * s, cy - r * s, cx + r * s, cy + r * s),
                     180, 360, fill=_rgba(self.metal_hi, alpha + 40), width=max(1, int(wdt * s)))
        for side in (-1, 1):
            x = cx + side * 512 * s
            draw.rectangle((x - 17 * s, cy - 560 * s, x + 17 * s, cy + 620 * s),
                           fill=_rgba(self.metal_lo, 150))
            draw.rectangle((x - 2.5 * s, cy - 560 * s, x + 2.5 * s, cy + 620 * s),
                           fill=_rgba(self.accent, 44))
            for i in range(7):
                y = cy + (-500 + i * 170) * s
                draw.ellipse((x - 4 * s, y - 4 * s, x + 4 * s, y + 4 * s),
                             fill=_rgba(self.accent2, 120))
        # Floor reflection pool under the chamber.
        for i in range(14):
            t = i / 13
            rx, ry = (440 - 320 * t) * s, (56 - 40 * t) * s
            y = cy + (542 + 22 * t) * s
            draw.ellipse((cx - rx, y - ry, cx + rx, y + ry),
                         fill=_rgba(self.accent, 3 + 9 * (1 - t)))
        pattern = self.identity["pattern"]
        rng = random.Random(hash(self.kind) & 0xFFFF)
        if pattern == "embers":
            for _ in range(150):
                x, y = rng.uniform(30, 1050) * s, rng.uniform(60, 1860) * s
                if math.hypot(x - cx, y - cy) < 500 * s:
                    continue
                r = rng.uniform(1.2, 3.6) * s
                draw.ellipse((x - r, y - r, x + r, y + r),
                             fill=_rgba(self.accent2, rng.uniform(28, 130)))
        elif pattern == "blueprint":
            step = 90 * s
            x = step
            while x < self.width:
                draw.line((x, 0, x, self.height), fill=_rgba(self.accent, 13), width=1)
                x += step
            y = step
            while y < self.height:
                draw.line((0, y, self.width, y), fill=_rgba(self.accent, 13), width=1)
                y += step
            for r in (560, 640, 720):
                draw.ellipse((cx - r * s, cy - r * s, cx + r * s, cy + r * s),
                             outline=_rgba(self.accent, 26), width=max(1, int(1.6 * s)))
        elif pattern == "rings":
            for r in range(540, 980, 62):
                for i in range(72):
                    a = math.tau * i / 72 + r
                    x, y = cx + r * s * math.cos(a), cy + r * s * math.sin(a)
                    if 0 <= x < self.width and 0 <= y < self.height:
                        draw.ellipse((x - 2.2 * s, y - 2.2 * s, x + 2.2 * s, y + 2.2 * s),
                                     fill=_rgba(self.accent2, 44))
        else:  # spokes
            for i in range(36):
                a = math.tau * i / 36
                x0, y0 = cx + 540 * s * math.cos(a), cy + 540 * s * math.sin(a)
                x1, y1 = cx + 900 * s * math.cos(a), cy + 900 * s * math.sin(a)
                draw.line((x0, y0, x1, y1), fill=_rgba(self.accent, 17),
                          width=max(1, int(2 * s)))
            for r in (580, 700, 820):
                draw.ellipse((cx - r * s, cy - r * s, cx + r * s, cy + r * s),
                             outline=_rgba(self.accent, 22), width=max(1, int(1.6 * s)))

    def _draw_chamber_back(self, draw: ImageDraw.ImageDraw, s: float) -> None:
        cx, cy = CX * s, CY * s
        # Faint inner guide circles.
        for r, alpha in ((330, 30), (205, 22)):
            draw.ellipse((cx - r * s, cy - r * s, cx + r * s, cy + r * s),
                         outline=_rgba(self.metal_hi, alpha), width=max(1, int(1.6 * s)))
        # Dial ticks inside the wall (asset_detail dial_ticks).
        for i in range(self.dial_ticks):
            a = math.tau * i / max(1, self.dial_ticks)
            major = i % 10 == 0
            r0 = (CHAMBER_R - (34 if major else 24)) * s
            r1 = (CHAMBER_R - 12) * s
            draw.line((cx + r0 * math.cos(a), cy + r0 * math.sin(a),
                       cx + r1 * math.cos(a), cy + r1 * math.sin(a)),
                      fill=_rgba(self.accent if major else self.metal_hi, 115 if major else 45),
                      width=max(1, int((3.2 if major else 1.8) * s)))
        # Glass highlight sweep, upper-left.
        for i in range(5):
            r = (CHAMBER_R - 34 - i * 11) * s
            draw.arc((cx - r, cy - r, cx + r, cy + r), 176, 244,
                     fill=(255, 255, 255, 15 - i * 2), width=max(1, int(6 * s)))

    def _build_rim(self) -> Image.Image:
        """Segmented chamber wall, supersampled; pasted over balls."""
        s = self.scale
        ss = 2
        size = int(round(1120 * s * ss))
        rim = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        draw = ImageDraw.Draw(rim, "RGBA")
        c = size / 2
        k = s * ss  # logical -> supersampled px

        def ring(r_logical: float, color, width_logical: float) -> None:
            r = r_logical * k
            draw.ellipse((c - r, c - r, c + r, c + r), outline=color,
                         width=max(1, int(round(width_logical * k))))

        # Outer glow + shadow seat.
        for r, alpha in ((512, 26), (502, 40), (494, 60)):
            ring(r, _rgba(self.accent, alpha * min(1.6, self.blade_glow)), 10)
        ring(496, _rgba(self.metal_lo, 255), 14)
        # Segmented wall band 460..492, alternating machined shades.
        segs = self.wall_segment_count
        for i in range(segs):
            a0 = 360.0 * i / segs
            a1 = 360.0 * (i + 1) / segs
            shade = _mix(self.metal, self.metal_hi, 0.55 if i % 2 else 0.12)
            # Light falls from upper-left: brighten segments facing it.
            mid = math.radians((a0 + a1) / 2)
            shade = _mix(shade, (255, 255, 255),
                         max(0.0, -math.cos(mid) * 0.5 - math.sin(mid) * 0.5) * 0.22)
            r = 476 * k
            draw.arc((c - r, c - r, c + r, c + r), a0, a1 - (0.55 if segs <= 220 else 0.2),
                     fill=_rgba(shade, 255), width=max(1, int(round(32 * k))))
        ring(492, _rgba(self.metal_hi, 230), 3)
        ring(461.5, _rgba(self.accent2, 235), 3)          # physics wall line
        ring(458, _rgba(self.accent, 90 * min(1.8, self.blade_glow)), 5)
        # Bracket plates clamped around the wall.
        for i in range(self.bracket_plates):
            a = math.tau * i / max(1, self.bracket_plates) + 0.13
            bx, by = c + 476 * k * math.cos(a), c + 476 * k * math.sin(a)
            tang = a + math.pi / 2
            hw, hh = 34 * k, 27 * k
            pts = []
            for dx, dy in ((-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh)):
                pts.append((bx + dx * math.cos(tang) - dy * math.sin(tang),
                            by + dx * math.sin(tang) + dy * math.cos(tang)))
            draw.polygon(pts, fill=_rgba(_mix(self.metal, self.metal_lo, 0.35), 255),
                         outline=_rgba(self.metal_hi, 255))
            draw.line((pts[0], pts[1]), fill=_rgba(self.accent, 170),
                      width=max(1, int(3 * k)))
            for dx in (-hw * 0.62, hw * 0.62):
                px = bx + dx * math.cos(tang)
                py = by + dx * math.sin(tang)
                rr = 5.5 * k
                draw.ellipse((px - rr, py - rr, px + rr, py + rr),
                             fill=_rgba(self.metal_hi, 255), outline=_rgba(self.metal_lo, 255))
        # Rivets around the band.
        for i in range(self.rivet_count):
            a = math.tau * i / max(1, self.rivet_count)
            px, py = c + 476 * k * math.cos(a), c + 476 * k * math.sin(a)
            rr = 4.6 * k
            draw.ellipse((px - rr, py - rr, px + rr, py + rr),
                         fill=_rgba(_mix(self.metal_hi, (255, 255, 255), 0.25), 255),
                         outline=_rgba(self.metal_lo, 255))
            draw.ellipse((px - rr * 0.45, py - rr * 0.55, px + rr * 0.05, py - rr * 0.05),
                         fill=(255, 255, 255, 200))
        out = int(round(1120 * s))
        return rim.resize((out, out), Image.Resampling.LANCZOS)

    def _build_glow(self) -> Image.Image:
        size = 256
        yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
        d = np.sqrt((xx - size / 2) ** 2 + (yy - size / 2) ** 2) / (size / 2)
        alpha = np.clip(1 - d, 0, 1) ** 2.2
        rgba = np.zeros((size, size, 4), np.uint8)
        rgba[..., 0], rgba[..., 1], rgba[..., 2] = self.accent
        rgba[..., 3] = (alpha * 255).astype(np.uint8)
        return Image.fromarray(rgba, "RGBA")

    def _paste_glow(self, image: Image.Image, x: float, y: float,
                    radius_logical: float, strength: float) -> None:
        if strength <= 0.01 or self.blade_glow <= 0:
            return
        d = max(4, int(round(radius_logical * 2 * self.scale)))
        glow = self.glow_sprite.resize((d, d), Image.Resampling.BILINEAR)
        alpha = glow.getchannel("A").point(
            lambda v: int(v * min(1.0, strength * self.blade_glow * 0.55)))
        glow.putalpha(alpha)
        image.paste(glow, (int(round(x - d / 2)), int(round(y - d / 2))), glow)

    # ------------------------------------------------------------------
    # Mover sprites (supersampled masters, scaled to target)
    # ------------------------------------------------------------------
    def _finish_sprite(self, sprite: Image.Image, logical_w: float,
                       logical_h: float) -> Image.Image:
        return sprite.resize(
            (max(1, int(round(logical_w * self.scale))),
             max(1, int(round(logical_h * self.scale)))),
            Image.Resampling.LANCZOS)

    @staticmethod
    def _vgrad(draw: ImageDraw.ImageDraw, box, top, bottom) -> None:
        x0, y0, x1, y1 = box
        steps = max(2, int(y1 - y0))
        for i in range(steps):
            t = i / max(1, steps - 1)
            draw.line((x0, y0 + i, x1, y0 + i), fill=_rgba(_mix(top, bottom, t), 255))

    def _build_hammer_head(self) -> Image.Image:
        """320x96 canvas; head body 300x64 centred (mover point = centre)."""
        ss = 3
        img = Image.new("RGBA", (320 * ss, 96 * ss), (0, 0, 0, 0))
        d = ImageDraw.Draw(img, "RGBA")
        # Drop shadow + bevelled anvil body.
        d.rounded_rectangle((16 * ss, 30 * ss, 312 * ss, 90 * ss), radius=13 * ss,
                            fill=(0, 0, 0, 130))
        body = Image.new("RGBA", img.size, (0, 0, 0, 0))
        bd = ImageDraw.Draw(body, "RGBA")
        self._vgrad(bd, (10 * ss, 16 * ss, 310 * ss, 80 * ss),
                    _mix(self.metal_hi, (255, 255, 255), 0.18), self.metal_lo)
        clip = Image.new("L", img.size, 0)
        ImageDraw.Draw(clip).rounded_rectangle(
            (10 * ss, 16 * ss, 310 * ss, 80 * ss), radius=13 * ss, fill=255)
        img.paste(body, (0, 0), clip)
        d = ImageDraw.Draw(img, "RGBA")
        d.rounded_rectangle((10 * ss, 16 * ss, 310 * ss, 80 * ss), radius=13 * ss,
                            outline=_rgba(_mix(self.metal_hi, (255, 255, 255), 0.3), 255),
                            width=2 * ss)
        # Glowing strike plate across the top face (the contact surface).
        for i in range(14):
            t = i / 13
            col = _mix((255, 246, 220), self.accent, t)
            d.line((16 * ss, (17 + i) * ss, 304 * ss, (17 + i) * ss),
                   fill=_rgba(col, 255), width=ss)
        d.line((16 * ss, 16 * ss, 304 * ss, 16 * ss), fill=(255, 252, 240, 255), width=2 * ss)
        # Hazard chevrons on both cheeks (no text, pure pattern).
        for side_x in (22, 262):
            for i in range(3):
                x = (side_x + i * 13) * ss
                d.polygon([(x, 66 * ss), (x + 8 * ss, 66 * ss), (x + 16 * ss, 40 * ss),
                           (x + 8 * ss, 40 * ss)], fill=_rgba(self.accent, 235))
        # Centre boss + jewel indicator + rivets.
        d.rounded_rectangle((128 * ss, 38 * ss, 192 * ss, 74 * ss), radius=8 * ss,
                            fill=_rgba(self.metal_lo, 255),
                            outline=_rgba(self.metal_hi, 255), width=2 * ss)
        d.ellipse((148 * ss, 46 * ss, 172 * ss, 70 * ss), fill=_rgba(self.jewel, 255),
                  outline=(255, 255, 255, 220), width=2 * ss)
        d.ellipse((154 * ss, 50 * ss, 163 * ss, 59 * ss), fill=(255, 255, 255, 230))
        for x in (34, 74, 246, 286):
            d.ellipse(((x - 5) * ss, 48 * ss, (x + 5) * ss, 58 * ss),
                      fill=_rgba(self.metal_hi, 255), outline=_rgba(self.metal_lo, 255))
        return self._finish_sprite(img, 320, 96)

    def _build_press_plate(self) -> Image.Image:
        """96x340 canvas, plate 56x300 centred, wedge tip at +38 (right)."""
        ss = 3
        img = Image.new("RGBA", (96 * ss, 340 * ss), (0, 0, 0, 0))
        d = ImageDraw.Draw(img, "RGBA")
        d.rounded_rectangle((24 * ss, 26 * ss, 80 * ss, 330 * ss), radius=10 * ss,
                            fill=(0, 0, 0, 120))
        body = Image.new("RGBA", img.size, (0, 0, 0, 0))
        bd = ImageDraw.Draw(body, "RGBA")
        for i in range(56 * ss):  # horizontal metal gradient, light from left
            t = i / (56 * ss)
            col = _mix(_mix(self.metal_hi, (255, 255, 255), 0.15), self.metal_lo, t)
            bd.line(((20 * ss + i, 20 * ss), (20 * ss + i, 320 * ss)),
                    fill=_rgba(col, 255))
        clip = Image.new("L", img.size, 0)
        ImageDraw.Draw(clip).rounded_rectangle(
            (20 * ss, 20 * ss, 76 * ss, 320 * ss), radius=9 * ss, fill=255)
        img.paste(body, (0, 0), clip)
        d = ImageDraw.Draw(img, "RGBA")
        d.rounded_rectangle((20 * ss, 20 * ss, 76 * ss, 320 * ss), radius=9 * ss,
                            outline=_rgba(_mix(self.metal_hi, (255, 255, 255), 0.3), 255),
                            width=2 * ss)
        # Segmented armour ribs + hazard stripes at both ends.
        for y in range(52, 300, 42):
            d.line((24 * ss, y * ss, 72 * ss, y * ss), fill=_rgba(self.metal_lo, 200),
                   width=3 * ss)
            d.line((24 * ss, (y + 3) * ss, 72 * ss, (y + 3) * ss),
                   fill=_rgba(self.metal_hi, 160), width=ss)
        for y0 in (24, 292):
            for i in range(4):
                x = (24 + i * 13) * ss
                d.polygon([(x, (y0 + 20) * ss), (x + 7 * ss, (y0 + 20) * ss),
                           (x + 13 * ss, y0 * ss), (x + 6 * ss, y0 * ss)],
                          fill=_rgba(self.accent, 230))
        # Glowing contact face + wedge tip (tip reaches exactly +38).
        for i in range(8):
            col = _mix(self.accent2, self.accent, i / 7)
            d.line(((69 + i) * ss, 30 * ss, (69 + i) * ss, 310 * ss),
                   fill=_rgba(col, 255), width=ss)
        d.polygon([(86 * ss, 170 * ss), (66 * ss, 146 * ss), (66 * ss, 194 * ss)],
                  fill=_rgba(self.accent2, 255), outline=(255, 255, 255, 230))
        # Jewel + rivets.
        d.ellipse((36 * ss, 158 * ss, 60 * ss, 182 * ss), fill=_rgba(self.jewel, 255),
                  outline=(255, 255, 255, 220), width=2 * ss)
        d.ellipse((42 * ss, 163 * ss, 50 * ss, 171 * ss), fill=(255, 255, 255, 230))
        for y in (44, 110, 230, 296):
            d.ellipse((30 * ss, (y - 5) * ss, 40 * ss, (y + 5) * ss),
                      fill=_rgba(self.metal_hi, 255), outline=_rgba(self.metal_lo, 255))
        return self._finish_sprite(img, 96, 340)

    def _build_plunger_head(self) -> Image.Image:
        """110x64 canvas; mushroom cap 84 wide, contact rim on top."""
        ss = 3
        img = Image.new("RGBA", (110 * ss, 64 * ss), (0, 0, 0, 0))
        d = ImageDraw.Draw(img, "RGBA")
        d.ellipse((16 * ss, 26 * ss, 98 * ss, 58 * ss), fill=(0, 0, 0, 120))
        body = Image.new("RGBA", img.size, (0, 0, 0, 0))
        bd = ImageDraw.Draw(body, "RGBA")
        self._vgrad(bd, (13 * ss, 8 * ss, 97 * ss, 50 * ss),
                    _mix(self.metal_hi, (255, 255, 255), 0.22), self.metal_lo)
        clip = Image.new("L", img.size, 0)
        cd = ImageDraw.Draw(clip)
        cd.pieslice((13 * ss, 2 * ss, 97 * ss, 62 * ss), 180, 360, fill=255)
        cd.rectangle((13 * ss, 32 * ss, 97 * ss, 50 * ss), fill=255)
        img.paste(body, (0, 0), clip)
        d = ImageDraw.Draw(img, "RGBA")
        # Glowing contact rim along the dome.
        for i in range(6):
            r = (42 - i) * ss
            d.arc((55 * ss - r, 32 * ss - r * 0.72, 55 * ss + r, 32 * ss + r * 0.72),
                  185, 355, fill=_rgba(_mix((255, 240, 255), self.accent, i / 5), 255),
                  width=2 * ss)
        d.rounded_rectangle((13 * ss, 42 * ss, 97 * ss, 54 * ss), radius=6 * ss,
                            fill=_rgba(self.metal_lo, 255),
                            outline=_rgba(self.accent, 255), width=2 * ss)
        d.ellipse((46 * ss, 20 * ss, 64 * ss, 38 * ss), fill=_rgba(self.jewel, 255),
                  outline=(255, 255, 255, 220), width=2 * ss)
        d.ellipse((50 * ss, 23 * ss, 57 * ss, 30 * ss), fill=(255, 255, 255, 230))
        for x in (26, 84):
            d.ellipse(((x - 4) * ss, 44 * ss, (x + 4) * ss, 52 * ss),
                      fill=_rgba(self.metal_hi, 255))
        return self._finish_sprite(img, 110, 64)

    def _build_plunger_base(self) -> Image.Image:
        """110x76 canvas; base cap 84x58 centred on the mover point."""
        ss = 3
        img = Image.new("RGBA", (110 * ss, 76 * ss), (0, 0, 0, 0))
        d = ImageDraw.Draw(img, "RGBA")
        d.rounded_rectangle((18 * ss, 18 * ss, 100 * ss, 72 * ss), radius=11 * ss,
                            fill=(0, 0, 0, 125))
        body = Image.new("RGBA", img.size, (0, 0, 0, 0))
        bd = ImageDraw.Draw(body, "RGBA")
        self._vgrad(bd, (13 * ss, 9 * ss, 97 * ss, 67 * ss),
                    _mix(self.metal_hi, (255, 255, 255), 0.15), self.metal_lo)
        clip = Image.new("L", img.size, 0)
        ImageDraw.Draw(clip).rounded_rectangle(
            (13 * ss, 9 * ss, 97 * ss, 67 * ss), radius=11 * ss, fill=255)
        img.paste(body, (0, 0), clip)
        d = ImageDraw.Draw(img, "RGBA")
        d.rounded_rectangle((13 * ss, 9 * ss, 97 * ss, 67 * ss), radius=11 * ss,
                            outline=_rgba(_mix(self.metal_hi, (255, 255, 255), 0.3), 255),
                            width=2 * ss)
        for y in (24, 52):
            d.line((18 * ss, y * ss, 92 * ss, y * ss), fill=_rgba(self.accent, 200),
                   width=3 * ss)
        d.ellipse((44 * ss, 27 * ss, 66 * ss, 49 * ss), fill=_rgba(self.jewel, 255),
                  outline=(255, 255, 255, 220), width=2 * ss)
        d.ellipse((49 * ss, 31 * ss, 56 * ss, 38 * ss), fill=(255, 255, 255, 230))
        return self._finish_sprite(img, 110, 76)

    def _build_cutter_arm(self) -> Image.Image:
        """760x760 canvas, mover point at centre, arm reaching +x to disc."""
        ss = 2
        size = 760 * ss
        img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        d = ImageDraw.Draw(img, "RGBA")
        c = 380 * ss
        # Shadow, truss chords, cross braces, glowing spine.
        d.line((c, c + 12 * ss, c + 272 * ss, c + 12 * ss), fill=(0, 0, 0, 110),
               width=30 * ss)
        for dy in (-17, 17):
            d.line((c, c + dy * ss, c + 268 * ss, c + dy * ss),
                   fill=_rgba(self.metal, 255), width=11 * ss)
            d.line((c, c + (dy - 3) * ss, c + 268 * ss, c + (dy - 3) * ss),
                   fill=_rgba(self.metal_hi, 255), width=3 * ss)
        for i in range(6):
            x0 = c + (18 + i * 42) * ss
            x1 = x0 + 42 * ss
            d.line((x0, c - 17 * ss, x1, c + 17 * ss), fill=_rgba(self.metal_hi, 230),
                   width=5 * ss)
            d.line((x0, c + 17 * ss, x1, c - 17 * ss), fill=_rgba(self.metal_lo, 230),
                   width=5 * ss)
        d.line((c, c, c + 272 * ss, c), fill=_rgba(self.accent, 255), width=6 * ss)
        d.line((c, c, c + 272 * ss, c), fill=(255, 255, 255, 235), width=2 * ss)
        # Root boss at the mover point.
        d.ellipse((c - 30 * ss, c - 30 * ss, c + 30 * ss, c + 30 * ss),
                  fill=_rgba(self.metal, 255), outline=_rgba(self.metal_hi, 255),
                  width=3 * ss)
        d.ellipse((c - 13 * ss, c - 13 * ss, c + 13 * ss, c + 13 * ss),
                  fill=_rgba(self.jewel, 255), outline=(255, 255, 255, 220), width=2 * ss)
        return self._finish_sprite(img, 760, 760)

    def _build_cutter_disc(self) -> Image.Image:
        """140x140 canvas; toothed disc radius 50 (rim = sensor tip)."""
        ss = 3
        img = Image.new("RGBA", (140 * ss, 140 * ss), (0, 0, 0, 0))
        d = ImageDraw.Draw(img, "RGBA")
        c = 70 * ss
        d.ellipse((c - 52 * ss, c - 46 * ss, c + 56 * ss, c + 58 * ss),
                  fill=(0, 0, 0, 110))
        teeth = 28
        pts = []
        for i in range(teeth * 2):
            a = math.tau * i / (teeth * 2)
            r = (50 if i % 2 == 0 else 43) * ss
            pts.append((c + r * math.cos(a), c + r * math.sin(a)))
        d.polygon(pts, fill=_rgba(_mix(self.metal_hi, (255, 255, 255), 0.35), 255),
                  outline=_rgba(self.metal_lo, 255))
        body = Image.new("RGBA", img.size, (0, 0, 0, 0))
        bd = ImageDraw.Draw(body, "RGBA")
        self._vgrad(bd, (c - 42 * ss, c - 42 * ss, c + 42 * ss, c + 42 * ss),
                    _mix(self.metal_hi, (255, 255, 255), 0.4), self.metal)
        clip = Image.new("L", img.size, 0)
        ImageDraw.Draw(clip).ellipse(
            (c - 42 * ss, c - 42 * ss, c + 42 * ss, c + 42 * ss), fill=255)
        img.paste(body, (0, 0), clip)
        d = ImageDraw.Draw(img, "RGBA")
        # Hot glowing rim + cooling slots + hub.
        for r, col, wdt in ((49, (255, 255, 255), 3), (46, self.accent2, 4),
                            (42, self.accent, 3)):
            rr = r * ss
            d.ellipse((c - rr, c - rr, c + rr, c + rr), outline=_rgba(col, 255),
                      width=wdt * ss)
        for i in range(6):
            a = math.tau * i / 6
            x, y = c + 29 * ss * math.cos(a), c + 29 * ss * math.sin(a)
            d.ellipse((x - 7 * ss, y - 7 * ss, x + 7 * ss, y + 7 * ss),
                      fill=_rgba(self.metal_lo, 255), outline=_rgba(self.accent, 220),
                      width=2 * ss)
        d.ellipse((c - 15 * ss, c - 15 * ss, c + 15 * ss, c + 15 * ss),
                  fill=_rgba(self.metal_lo, 255), outline=_rgba(self.metal_hi, 255),
                  width=3 * ss)
        d.ellipse((c - 8 * ss, c - 8 * ss, c + 8 * ss, c + 8 * ss),
                  fill=_rgba(self.jewel, 255))
        d.ellipse((c - 5 * ss, c - 6 * ss, c + 1 * ss, c), fill=(255, 255, 255, 230))
        return self._finish_sprite(img, 140, 140)

    def _build_hub(self) -> Image.Image:
        ss = 3
        img = Image.new("RGBA", (120 * ss, 120 * ss), (0, 0, 0, 0))
        d = ImageDraw.Draw(img, "RGBA")
        c = 60 * ss
        d.ellipse((c - 46 * ss, c - 40 * ss, c + 50 * ss, c + 54 * ss),
                  fill=(0, 0, 0, 110))
        for r, col in ((44, self.metal_lo), (38, self.metal), (30, self.metal_hi)):
            rr = r * ss
            d.ellipse((c - rr, c - rr, c + rr, c + rr), fill=_rgba(col, 255))
        for i in range(8):
            a = math.tau * i / 8
            x, y = c + 34 * ss * math.cos(a), c + 34 * ss * math.sin(a)
            d.ellipse((x - 4 * ss, y - 4 * ss, x + 4 * ss, y + 4 * ss),
                      fill=_rgba(self.accent, 255))
        d.ellipse((c - 18 * ss, c - 18 * ss, c + 18 * ss, c + 18 * ss),
                  fill=_rgba(self.jewel, 255), outline=(255, 255, 255, 220), width=2 * ss)
        d.ellipse((c - 11 * ss, c - 13 * ss, c - 2 * ss, c - 4 * ss),
                  fill=(255, 255, 255, 230))
        return self._finish_sprite(img, 120, 120)

    def _build_shards(self) -> list[dict[str, float]]:
        rng = random.Random(20261223)
        shards = []
        for i in range(self.shard_count):
            shards.append({
                "angle": math.tau * i / max(1, self.shard_count) + rng.uniform(-0.02, 0.02),
                "speed": rng.uniform(260, 980),
                "size": rng.uniform(7, 30),
                "spin": rng.uniform(-7, 7),
                "shade": rng.random(),
                "delay": rng.uniform(0, 0.08),
            })
        return shards

    # ------------------------------------------------------------------
    # Balls: glossy sprites with halo, cached per generation/radius
    # ------------------------------------------------------------------
    def _ball_sprite(self, generation: int, radius_px: float) -> Image.Image:
        bucket = max(3, int(round(radius_px / 2.0)) * 2)
        key = (generation % len(self.palette), bucket)
        cached = self._ball_cache.get(key)
        if cached is not None:
            return cached
        color = np.array(self.palette[key[0]], np.float32)
        pad = int(math.ceil(bucket * (0.55 + 0.75 * self.orb_halo))) + 2
        size = bucket * 2 + pad * 2
        yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
        nx = (xx - size / 2) / bucket
        ny = (yy - size / 2) / bucket
        r2 = nx ** 2 + ny ** 2
        inside = r2 <= 1.0
        nz = np.sqrt(np.clip(1 - r2, 0, 1))
        # Light from upper-left, fresnel rim, deep base shade.
        diffuse = np.clip(0.32 + 0.85 * np.clip(-0.45 * nx - 0.55 * ny + 0.72 * nz, 0, 1.4), 0, 1.25)
        fresnel = np.clip(1 - nz, 0, 1) ** 2.4
        rgb = color[None, None, :] * diffuse[..., None]
        rgb += np.array(self.accent2, np.float32)[None, None, :] * fresnel[..., None] * 0.28
        rgb += (np.clip(ny, 0, 1) ** 3)[..., None] * color[None, None, :] * 0.22  # bounce
        # Specular glints.
        spec = np.exp(-(((nx + 0.38) ** 2 + (ny + 0.46) ** 2) / 0.045))
        spec2 = np.exp(-(((nx - 0.42) ** 2 + (ny - 0.5) ** 2) / 0.09)) * 0.35
        rgb += (spec + spec2)[..., None] * 255.0
        alpha = np.where(inside, 255.0, 0.0)
        # Soft edge + coloured halo outside the sphere.
        edge = np.clip((1.04 - np.sqrt(r2)) / 0.08, 0, 1)
        alpha = np.maximum(alpha * edge, np.clip(1 - np.sqrt(r2), 0, 1) ** 2
                           * 120.0 * self.orb_halo)
        halo_rgb = np.broadcast_to(color, rgb.shape)
        rgb = np.where(inside[..., None], rgb, halo_rgb)
        rgba = np.dstack([np.clip(rgb, 0, 255), np.clip(alpha, 0, 255)]).astype(np.uint8)
        sprite = Image.fromarray(rgba, "RGBA")
        self._ball_cache[key] = sprite
        return sprite

    # ------------------------------------------------------------------
    # Movers (dynamic mechanisms around the fixed silhouettes)
    # ------------------------------------------------------------------
    def _draw_hammer(self, image: Image.Image, draw: ImageDraw.ImageDraw,
                     mover: dict[str, Any], now: float) -> None:
        s = self.scale
        x, y = float(mover["x"]) * s, float(mover["y"]) * s
        cx = CX * s
        floor_y = (CY + CHAMBER_R) * s
        # Guide columns + floor housing (behind balls).
        for side in (-1, 1):
            gx = cx + side * 178 * s
            draw.rounded_rectangle((gx - 15 * s, (CY + 190) * s, gx + 15 * s, floor_y + 90 * s),
                                   radius=8 * s, fill=_rgba(self.metal, 225),
                                   outline=_rgba(self.metal_hi, 200), width=max(1, int(2 * s)))
            draw.line((gx - side * 15 * s, (CY + 210) * s, gx - side * 15 * s, floor_y + 70 * s),
                      fill=_rgba(self.accent, 150), width=max(2, int(3.5 * s)))
            for i in range(4):
                by = (CY + 260 + i * 86) * s
                draw.ellipse((gx - 5 * s, by - 5 * s, gx + 5 * s, by + 5 * s),
                             fill=_rgba(self.metal_hi, 255))
        for side in (-1, 1):  # guide column caps
            gx = cx + side * 178 * s
            draw.rounded_rectangle((gx - 22 * s, (CY + 172) * s, gx + 22 * s, (CY + 206) * s),
                                   radius=7 * s, fill=_rgba(self.metal_lo, 255),
                                   outline=_rgba(self.accent, 220), width=max(1, int(2 * s)))
        # Housing: stepped trapezoid mount below the chamber floor.
        draw.polygon([(cx - 230 * s, floor_y + 150 * s), (cx + 230 * s, floor_y + 150 * s),
                      (cx + 168 * s, floor_y - 6 * s), (cx - 168 * s, floor_y - 6 * s)],
                     fill=_rgba(self.metal_lo, 255), outline=_rgba(self.metal_hi, 220))
        draw.rounded_rectangle((cx - 252 * s, floor_y + 138 * s, cx + 252 * s, floor_y + 176 * s),
                               radius=10 * s, fill=_rgba(self.metal, 255),
                               outline=_rgba(self.metal_hi, 255), width=max(1, int(2 * s)))
        for i in range(9):  # hazard stripe band on the housing
            hx = cx + (-198 + i * 46) * s
            draw.polygon([(hx, floor_y + 128 * s), (hx + 22 * s, floor_y + 128 * s),
                          (hx + 40 * s, floor_y + 82 * s), (hx + 18 * s, floor_y + 82 * s)],
                         fill=_rgba(self.accent, 215))
        draw.ellipse((cx - 24 * s, floor_y + 30 * s, cx + 24 * s, floor_y + 78 * s),
                     fill=_rgba(self.jewel, 255), outline=(255, 255, 255, 210),
                     width=max(1, int(2 * s)))
        # Chrome piston from head underside into the housing sleeve.
        head_bottom = y + 26 * s
        sleeve_top = floor_y - 40 * s
        draw.rectangle((x - 17 * s, head_bottom, x + 17 * s, floor_y + 30 * s),
                       fill=_rgba(_mix(self.metal_hi, (255, 255, 255), 0.45), 255))
        draw.rectangle((x - 17 * s, head_bottom, x - 5 * s, floor_y + 30 * s),
                       fill=(255, 255, 255, 150))
        draw.rounded_rectangle((x - 34 * s, sleeve_top, x + 34 * s, floor_y + 44 * s),
                               radius=9 * s, fill=_rgba(self.metal, 255),
                               outline=_rgba(self.accent, 230), width=max(1, int(2.5 * s)))
        for i in range(3):
            ry = sleeve_top + (16 + i * 24) * s
            draw.line((x - 34 * s, ry, x + 34 * s, ry), fill=_rgba(self.metal_lo, 220),
                      width=max(1, int(3 * s)))
        # Heat glow + rising embers around the strike plate.
        pulse = 0.72 + 0.28 * math.sin(now * math.tau * self.frequency)
        self._paste_glow(image, x, y - 34 * s, 215, 0.85 * pulse)
        rng = random.Random(int(now * 9) + 7)
        for _ in range(16):
            ex = x + rng.uniform(-150, 150) * s
            ey = y - rng.uniform(44, 150) * s
            r = rng.uniform(1.6, 4.2) * s
            draw.ellipse((ex - r, ey - r, ex + r, ey + r),
                         fill=_rgba(self.accent2, rng.uniform(70, 200)))
        # Head sprite: canvas centre = mover point.
        head = self.hammer_head
        image.paste(head, (int(round(x - head.width / 2)),
                           int(round(y - head.height / 2))), head)

    def _draw_press(self, image: Image.Image, draw: ImageDraw.ImageDraw,
                    mover: dict[str, Any], now: float) -> None:
        s = self.scale
        x, y = float(mover["x"]) * s, float(mover["y"]) * s
        direction = 1 if "left" in str(mover.get("id", "")) else -1
        if direction == 1 and x > CX * s:
            direction = -1
        if direction == -1 and x < CX * s and "right" not in str(mover.get("id", "")):
            direction = 1
        # Chamber wall x at this height.
        dy = min(CHAMBER_R - 30, abs(float(mover["y"]) - CY))
        wall_dx = math.sqrt(max(60.0 ** 2, CHAMBER_R ** 2 - dy ** 2))
        wall_x = (CX - direction * wall_dx) * s
        back_x = x - direction * 28 * s
        available = abs(back_x - wall_x)
        barrel_len = min(190 * s, available * 0.58)
        barrel_end = wall_x + direction * barrel_len
        # Guide rails top/bottom.
        rail_wall_x = (CX - direction * math.sqrt(CHAMBER_R ** 2 - 196 ** 2)) * s
        for side in (-1, 1):
            ry = y + side * 196 * s
            draw.line((rail_wall_x, ry, back_x, ry),
                      fill=_rgba(self.metal, 235), width=max(3, int(11 * s)))
            draw.line((rail_wall_x, ry - 3 * s, back_x, ry - 3 * s),
                      fill=_rgba(self.accent, 110), width=max(1, int(2.5 * s)))
        # Hoses curving from barrel to wall ports.
        for side in (-1, 1):
            pts = []
            for i in range(21):
                t = i / 20
                hx = barrel_end + (wall_x - barrel_end) * t
                hy = y + side * (86 + 52 * math.sin(t * math.pi)) * s
                pts.append((hx, hy))
            draw.line(pts, fill=_rgba(self.metal_lo, 235), width=max(3, int(8 * s)))
            draw.line(pts, fill=_rgba(self.accent, 90), width=max(1, int(3 * s)))
        # Cylinder barrel with cooling fins + end cap.
        for dy_off in (-92, 92):
            by = y + dy_off * s
            x0, x1 = sorted((wall_x, barrel_end))
            draw.rounded_rectangle((x0, by - 37 * s, x1, by + 37 * s), radius=16 * s,
                                   fill=_rgba(_mix(self.metal, self.metal_hi, 0.35), 255),
                                   outline=_rgba(self.metal_hi, 255),
                                   width=max(1, int(2.5 * s)))
            fin_count = max(2, int(barrel_len / (26 * s)))
            for i in range(fin_count):
                fx = x0 + (i + 0.5) * (x1 - x0) / fin_count
                draw.line((fx, by - 37 * s, fx, by + 37 * s),
                          fill=_rgba(self.metal_lo, 190), width=max(1, int(4 * s)))
            draw.line((x0 + 6 * s, by - 24 * s, x1 - 6 * s, by - 24 * s),
                      fill=(255, 255, 255, 110), width=max(1, int(4 * s)))
            # Chrome piston rod barrel -> plate.
            draw.line((barrel_end, by, back_x, by),
                      fill=_rgba(_mix(self.metal_hi, (255, 255, 255), 0.55), 255),
                      width=max(3, int(17 * s)))
            draw.line((barrel_end, by - 5 * s, back_x, by - 5 * s),
                      fill=(255, 255, 255, 170), width=max(1, int(4 * s)))
            draw.ellipse((barrel_end - 15 * s, by - 15 * s, barrel_end + 15 * s, by + 15 * s),
                         fill=_rgba(self.metal_lo, 255), outline=_rgba(self.accent, 255),
                         width=max(1, int(2.5 * s)))
        # Pressure gauge on the upper barrel; needle reads plate closure.
        gx = (wall_x + barrel_end) / 2
        gy = y - 92 * s
        gr = 34 * s
        draw.ellipse((gx - gr, gy - gr, gx + gr, gy + gr), fill=_rgba((10, 18, 22), 255),
                     outline=_rgba(self.metal_hi, 255), width=max(2, int(4 * s)))
        for i in range(13):
            a = math.radians(135 + i * 22.5)
            draw.line((gx + (gr - 9 * s) * math.cos(a), gy + (gr - 9 * s) * math.sin(a),
                       gx + (gr - 3 * s) * math.cos(a), gy + (gr - 3 * s) * math.sin(a)),
                      fill=_rgba(self.accent2 if i > 8 else self.metal_hi, 255),
                      width=max(1, int(2.5 * s)))
        closure = max(0.0, min(1.0, 1.0 - abs(float(mover["x"]) - CX) / 320.0))
        na = math.radians(135 + closure * 270)
        draw.line((gx, gy, gx + (gr - 11 * s) * math.cos(na),
                   gy + (gr - 11 * s) * math.sin(na)),
                  fill=_rgba(self.jewel, 255), width=max(2, int(4 * s)))
        draw.ellipse((gx - 5 * s, gy - 5 * s, gx + 5 * s, gy + 5 * s),
                     fill=(255, 255, 255, 255))
        # Contact-face glow, then the plate sprite (mirrored for right).
        self._paste_glow(image, x + direction * 34 * s, y, 190, 0.7)
        plate = self.press_plate
        if direction < 0:
            plate = plate.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
        image.paste(plate, (int(round(x - plate.width / 2)),
                            int(round(y - plate.height / 2))), plate)

    def _draw_plunger(self, image: Image.Image, draw: ImageDraw.ImageDraw,
                      mover: dict[str, Any], now: float) -> None:
        s = self.scale
        x, y = float(mover["x"]) * s, float(mover["y"]) * s
        cx = CX * s
        floor_y = (CY + CHAMBER_R) * s
        # Ringed pedestal below the base cap to the chamber floor.
        draw.polygon([(cx - 150 * s, floor_y + 128 * s), (cx + 150 * s, floor_y + 128 * s),
                      (cx + 96 * s, y + 34 * s), (cx - 96 * s, y + 34 * s)],
                     fill=_rgba(self.metal_lo, 255), outline=_rgba(self.metal_hi, 210))
        for i, ry in enumerate((floor_y + 34 * s, floor_y + 72 * s, floor_y + 108 * s)):
            half = (118 + i * 14) * s
            draw.line((cx - half, ry, cx + half, ry), fill=_rgba(self.accent, 170 - i * 35),
                      width=max(2, int(4 * s)))
        draw.rounded_rectangle((cx - 176 * s, floor_y + 118 * s, cx + 176 * s, floor_y + 152 * s),
                               radius=10 * s, fill=_rgba(self.metal, 255),
                               outline=_rgba(self.metal_hi, 255), width=max(1, int(2 * s)))
        # Guide rod through the coil.
        head_bottom = y - 132 * s
        base_top = y - 26 * s
        draw.line((x, head_bottom - 8 * s, x, base_top + 10 * s),
                  fill=_rgba(_mix(self.metal_hi, (255, 255, 255), 0.5), 255),
                  width=max(3, int(13 * s)))
        # Energy rings pulsing around the spring.
        phase = (now * self.frequency) % 1.0
        for i in range(3):
            t = (phase + i / 3) % 1.0
            ry = head_bottom + (base_top - head_bottom) * t
            rx = (58 + 30 * t) * s
            draw.ellipse((x - rx, ry - 13 * s, x + rx, ry + 13 * s),
                         outline=_rgba(self.accent, 150 * (1 - t)),
                         width=max(1, int(3.5 * s)))
        # Coil spring: shaded helix inside the original envelope.
        coils = 5.0
        pts = []
        steps = 220
        for i in range(steps + 1):
            t = i / steps
            a = t * coils * math.tau
            pts.append((x + 35 * s * math.cos(a),
                        head_bottom + (base_top - head_bottom) * t + 5 * s * math.sin(a)))
        draw.line(pts, fill=_rgba(self.metal_lo, 255), width=max(4, int(13 * s)))
        draw.line(pts, fill=_rgba(_mix(self.accent, self.accent2, 0.25), 255), width=max(3, int(8 * s)))
        hi_pts = [(px - 2.5 * s, py - 3 * s) for px, py in pts]
        draw.line(hi_pts, fill=_rgba(self.accent2, 230), width=max(1, int(3.5 * s)))
        # Glow at the head, then head + base sprites.
        pulse = 0.72 + 0.28 * math.sin(now * math.tau * self.frequency + 1.2)
        self._paste_glow(image, x, y - 160 * s, 150, 0.85 * pulse)
        head = self.plunger_head
        image.paste(head, (int(round(x - head.width / 2)),
                           int(round(y - 178 * s))), head)
        base = self.plunger_base
        image.paste(base, (int(round(x - base.width / 2)),
                           int(round(y - base.height / 2))), base)

    def _draw_cutter(self, image: Image.Image, draw: ImageDraw.ImageDraw,
                     mover: dict[str, Any], now: float) -> None:
        s = self.scale
        x, y = float(mover["x"]) * s, float(mover["y"]) * s
        angle = float(mover.get("angle", 0.0))
        cx, cy = CX * s, CY * s
        orbit_r = math.hypot(float(mover["x"]) - CX, float(mover["y"]) - CY)
        # Orbit track + tether to the centre hub.
        if orbit_r > 40:
            for i in range(72):
                a0 = math.tau * i / 72
                a1 = a0 + math.tau / 144
                r = orbit_r * s
                draw.arc((cx - r, cy - r, cx + r, cy + r),
                         math.degrees(a0), math.degrees(a1),
                         fill=_rgba(self.accent, 95), width=max(1, int(3 * s)))
            draw.line((cx, cy, x, y), fill=_rgba(self.metal_lo, 255),
                      width=max(3, int(15 * s)))
            draw.line((cx, cy, x, y), fill=_rgba(self.accent, 200),
                      width=max(1, int(4 * s)))
        # Motion arc trail behind the disc.
        disc_cx = float(mover["x"]) + 270 * math.cos(angle)
        disc_cy = float(mover["y"]) + 270 * math.sin(angle)
        disc_orbit = math.hypot(disc_cx - CX, disc_cy - CY)
        if disc_orbit > 60:
            disc_a = math.atan2(disc_cy - CY, disc_cx - CX)
            for i in range(14):
                t = i / 14
                a0 = disc_a - 0.62 * t
                a1 = disc_a - 0.62 * (t + 1 / 14)
                r = disc_orbit * s
                draw.arc((cx - r, cy - r, cx + r, cy + r),
                         math.degrees(min(a0, a1)), math.degrees(max(a0, a1)),
                         fill=_rgba(self.accent, 150 * (1 - t)),
                         width=max(1, int((16 - 12 * t) * s)))
        # Arm sprite rotated about the mover point.
        arm = self.cutter_arm.rotate(-math.degrees(angle),
                                     resample=Image.Resampling.BICUBIC, expand=False)
        image.paste(arm, (int(round(x - arm.width / 2)),
                          int(round(y - arm.height / 2))), arm)
        # Spinning toothed disc; rim ends at the 320px sensor tip.
        spin = -math.degrees(angle + now * 9.0)
        disc = self.cutter_disc.rotate(spin, resample=Image.Resampling.BICUBIC,
                                       expand=False)
        dx, dy = disc_cx * s, disc_cy * s
        self._paste_glow(image, dx, dy, 118, 0.95)
        image.paste(disc, (int(round(dx - disc.width / 2)),
                           int(round(dy - disc.height / 2))), disc)
        # Sparks streaming tangentially off the rim.
        rng = random.Random(int(now * 24) + 3)
        tangent = angle + math.pi / 2
        for _ in range(11):
            a = angle + rng.uniform(-0.9, 0.9)
            r0 = 50 * s
            sx, sy = dx + r0 * math.cos(a), dy + r0 * math.sin(a)
            length = rng.uniform(10, 36) * s
            draw.line((sx, sy, sx + length * math.cos(tangent + rng.uniform(-0.4, 0.4)),
                       sy + length * math.sin(tangent + rng.uniform(-0.4, 0.4))),
                      fill=_rgba(self.accent2, rng.uniform(90, 230)),
                      width=max(1, int(2.6 * s)))
        # Centre hub on top of the tether.
        hub = self.hub
        image.paste(hub, (int(round(cx - hub.width / 2)),
                          int(round(cy - hub.height / 2))), hub)

    def _draw_mover(self, image: Image.Image, draw: ImageDraw.ImageDraw,
                    mover: dict[str, Any], now: float) -> None:
        if self.kind == "bottom_hammer":
            self._draw_hammer(image, draw, mover, now)
        elif self.kind == "side_press":
            self._draw_press(image, draw, mover, now)
        elif self.kind == "spring_plunger":
            self._draw_plunger(image, draw, mover, now)
        elif self.kind == "orbit_cutter":
            self._draw_cutter(image, draw, mover, now)
        else:  # radial sweep fallback: glowing arm centre -> mover
            s = self.scale
            x, y = float(mover["x"]) * s, float(mover["y"]) * s
            draw.line((CX * s, CY * s, x, y), fill=_rgba(self.metal_lo, 255),
                      width=max(4, int(22 * s)))
            draw.line((CX * s, CY * s, x, y), fill=_rgba(self.accent, 255),
                      width=max(2, int(9 * s)))
            self._paste_glow(image, x, y, 90, 0.9)
            hub = self.hub
            image.paste(hub, (int(round(CX * s - hub.width / 2)),
                              int(round(CY * s - hub.height / 2))), hub)

    # ------------------------------------------------------------------
    # Burst + impact effects
    # ------------------------------------------------------------------
    def _draw_burst(self, image: Image.Image, draw: ImageDraw.ImageDraw,
                    elapsed: float) -> None:
        s = self.scale
        cx, cy = CX * s, CY * s
        # Flash + expanding shock rings.
        flash = max(0.0, 1.0 - elapsed * 2.6)
        self._paste_glow(image, cx, cy, 560, 1.5 * flash)
        for i, speed in enumerate((980, 700)):
            r = (CHAMBER_R + speed * elapsed) * s
            alpha = max(0.0, 220 * (1 - elapsed * (1.1 + i * 0.5)))
            if alpha > 4:
                draw.ellipse((cx - r, cy - r, cx + r, cy + r),
                             outline=_rgba(self.shock, alpha),
                             width=max(1, int((13 - i * 5) * s * max(0.25, 1 - elapsed))))
        # Wall segments blowing outward.
        segs = min(self.wall_segment_count, 160)
        spread = min(1.0, elapsed * 1.6)
        for i in range(segs):
            a = math.tau * i / segs
            r = (476 + 190 * spread + 60 * math.sin(i * 12.9898) * spread) * s
            px, py = cx + r * math.cos(a), cy + r * math.sin(a)
            half = (math.pi * 476 / segs) * s * (1 - 0.35 * spread)
            tang = a + math.pi / 2 + elapsed * 0.7 * math.sin(i * 78.233)
            shade = _mix(self.metal, self.metal_hi, 0.5 if i % 2 else 0.1)
            alpha = 255 * max(0.0, 1 - max(0.0, elapsed - 0.9) * 1.4)
            draw.line((px - half * math.cos(tang), py - half * math.sin(tang),
                       px + half * math.cos(tang), py + half * math.sin(tang)),
                      fill=_rgba(shade, alpha), width=max(2, int(30 * s)))
            draw.line((px - half * math.cos(tang), py - half * math.sin(tang),
                       px + half * math.cos(tang), py + half * math.sin(tang)),
                      fill=_rgba(self.accent, alpha * 0.55), width=max(1, int(4 * s)))
        # Metal/accent shards with gravity drop.
        for shard in self.shards:
            t = max(0.0, elapsed - shard["delay"])
            if t <= 0:
                continue
            dist = CHAMBER_R + shard["speed"] * t - 190 * t * t
            px = cx + dist * s * math.cos(shard["angle"])
            py = cy + dist * s * math.sin(shard["angle"]) + 330 * t * t * s
            size = shard["size"] * s * max(0.3, 1 - t * 0.35)
            alpha = 255 * max(0.0, 1 - max(0.0, t - 0.8) * 1.5)
            if alpha <= 4:
                continue
            rot = shard["angle"] + shard["spin"] * t
            col = _mix(self.metal_hi, self.accent, shard["shade"] * 0.75)
            pts = [(px + size * math.cos(rot), py + size * math.sin(rot)),
                   (px + size * 0.45 * math.cos(rot + 2.4), py + size * 0.45 * math.sin(rot + 2.4)),
                   (px + size * 0.45 * math.cos(rot - 2.4), py + size * 0.45 * math.sin(rot - 2.4))]
            draw.polygon(pts, fill=_rgba(col, alpha))

    def _draw_impacts(self, draw: ImageDraw.ImageDraw, now: float) -> None:
        s = self.scale
        for event in self.impact_events:
            age = now - float(event["time_s"])
            if age < 0 or age > 0.28:
                continue
            x, y = float(event["x"]) * s, float(event["y"]) * s
            t = age / 0.28
            r = (16 + 74 * t) * s
            draw.ellipse((x - r, y - r, x + r, y + r),
                         outline=_rgba(self.shock, 215 * (1 - t)),
                         width=max(1, int(5 * s * (1 - t) + 1)))
            rng = random.Random(int(float(event["time_s"]) * 1000) + int(x))
            for _ in range(14):
                a = rng.uniform(0, math.tau)
                r0 = (10 + 60 * t) * s
                r1 = r0 + rng.uniform(12, 34) * s * (1 - t)
                draw.line((x + r0 * math.cos(a), y + r0 * math.sin(a),
                           x + r1 * math.cos(a), y + r1 * math.sin(a)),
                          fill=_rgba(self.accent2, 235 * (1 - t)),
                          width=max(1, int(3 * s)))

    # ------------------------------------------------------------------
    def draw_frame(self, image: Image.Image, frame: dict[str, Any]) -> None:
        self._prepare(image.width, image.height)
        s = self.scale
        now = float(frame.get("time_s", 0.0))
        bursted = self.burst_time is not None and now >= self.burst_time
        image.paste(self.bg, (0, 0))
        draw = ImageDraw.Draw(image, "RGBA")

        movers = frame.get("movers") or []
        if not movers and frame.get("blade_angle") is not None:
            angle = float(frame["blade_angle"])
            movers = [{"id": "blade", "x": CX + 250 * math.cos(angle),
                       "y": CY + 250 * math.sin(angle), "angle": angle}]
        if not bursted:
            for mover in movers:
                self._draw_mover(image, draw, mover, now)
                draw = ImageDraw.Draw(image, "RGBA")

        # Motion trails from the previous frame (or baked velocity).
        entities = frame.get("entities", [])
        overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
        odraw = ImageDraw.Draw(overlay, "RGBA")
        new_prev: dict[Any, tuple[float, float, float]] = {}
        for entity in entities:
            ex, ey = float(entity["x"]), float(entity["y"])
            eid = entity.get("id", id(entity))
            new_prev[eid] = (ex, ey, now)
            gen = int(entity.get("generation", 0)) % len(self.palette)
            col = self.palette[gen]
            radius = float(entity.get("radius", 15))
            trail_from = None
            vx, vy = entity.get("vx"), entity.get("vy")
            if vx is not None and vy is not None:
                speed = math.hypot(float(vx), float(vy))
                if speed > 260:
                    back = min(0.11, 64.0 / speed)
                    trail_from = (ex - float(vx) * back, ey - float(vy) * back, speed)
            elif eid in self._prev_balls:
                px, py, pt = self._prev_balls[eid]
                dt = now - pt
                if 0 < dt < 0.12:
                    speed = math.hypot(ex - px, ey - py) / dt
                    if speed > 260:
                        trail_from = (px, py, speed)
            if trail_from is not None:
                tx, ty, speed = trail_from
                strength = min(1.0, (speed - 260) / 900)
                for i in range(4):
                    t0, t1 = i / 4, (i + 1) / 4
                    odraw.line(((tx + (ex - tx) * t0) * s, (ty + (ey - ty) * t0) * s,
                                (tx + (ex - tx) * t1) * s, (ty + (ey - ty) * t1) * s),
                               fill=_rgba(col, 26 + 95 * strength * t1),
                               width=max(1, int(radius * 1.15 * s * t1)))
        self._prev_balls = new_prev
        image.paste(overlay, (0, 0), overlay)

        # Glossy balls in front of the mover.
        for entity in entities:
            gen = int(entity.get("generation", 0))
            radius_px = max(2.0, float(entity.get("radius", 15)) * s)
            sprite = self._ball_sprite(gen, radius_px)
            px, py = float(entity["x"]) * s, float(entity["y"]) * s
            image.paste(sprite, (int(round(px - sprite.width / 2)),
                                 int(round(py - sprite.height / 2))), sprite)

        draw = ImageDraw.Draw(image, "RGBA")
        if bursted:
            self._draw_burst(image, draw, now - float(self.burst_time))
        else:
            rim = self.rim
            image.paste(rim, (int(round(CX * s - rim.width / 2)),
                              int(round(CY * s - rim.height / 2))), rim)
            draw = ImageDraw.Draw(image, "RGBA")
            self._draw_impacts(draw, now)
