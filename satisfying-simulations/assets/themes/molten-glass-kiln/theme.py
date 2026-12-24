"""Molten Glass Kiln — rich foundry theme for baked format-A simulations (v1.1).

Consumes baked frame data only.  Physics geometry is unchanged and read from
the spec: the cutter arm's glowing centreline spans exactly
``simulation.sensors[id=blade]`` inner→outer radius at the baked
``blade_angle``, and the refractory wall's inner lip sits on
``simulation.colliders[id=chamber]`` radius.  Artwork is original local
PIL/numpy rendering: brick foundry backdrop with pipes and chains, angularly
lit iron kiln plates, glowing vents, a furnace-cavity interior with cracks
and coal glow, a forged radial cutter with hot teeth and turquoise glass
bearing, glossy molten-glass marbles with contact shadows and velocity
trails, split flashes (only when the bake carries split events) and a burst
of refractory shards, sparks, smoke and double heat rings.  No text, no
external images.  Static layers/sprites are pre-rendered once per resolution.
"""
from __future__ import annotations

import bisect
import math
import random
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

INK = (8, 11, 15)
COLORS = ((255, 224, 173), (255, 151, 66), (55, 220, 199),
          (241, 91, 76), (163, 126, 255))
CENTER = (540.0, 960.0)

ASSET_DETAIL_DEFAULTS: dict[str, Any] = {
    "plate_count": 48,
    "rivet_count": 48,
    "vent_count": 12,
    "shard_count": 110,
    "spark_count": 110,
    "ember_count": 64,
    "cutter_glow": 1.0,
    "orb_halo": 1.0,
    "heat_glow": 1.0,
    "trail_strength": 1.0,
    "shock_color": "#FF8A43",
}


def _hex(value: Any, fallback: tuple[int, int, int]) -> tuple[int, int, int]:
    if not isinstance(value, str):
        return fallback
    raw = value.strip().lstrip("#")
    if len(raw) == 3:
        raw = "".join(ch * 2 for ch in raw)
    if len(raw) != 6:
        return fallback
    try:
        return (int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16))
    except ValueError:
        return fallback


def _shade(rgb: tuple[int, int, int], factor: float) -> tuple[int, int, int]:
    return tuple(max(0, min(255, int(round(c * factor)))) for c in rgb)  # type: ignore[return-value]


def _mix(a: tuple[int, int, int], b: tuple[int, int, int],
         t: float) -> tuple[int, int, int]:
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(3))  # type: ignore[return-value]


def _ease(edge0: float, edge1: float, value: np.ndarray) -> np.ndarray:
    span = max(1e-9, edge1 - edge0)
    t = np.clip((value - edge0) / span, 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def _count(detail: dict[str, Any], key: str, lo: int, hi: int) -> int:
    try:
        return max(lo, min(hi, int(round(float(detail[key])))))
    except (TypeError, ValueError, KeyError):
        return int(ASSET_DETAIL_DEFAULTS[key])


def _float(detail: dict[str, Any], key: str, lo: float, hi: float) -> float:
    try:
        return max(lo, min(hi, float(detail[key])))
    except (TypeError, ValueError, KeyError):
        return float(ASSET_DETAIL_DEFAULTS[key])


def _light_factor(angle: float) -> float:
    """Ring shading lit from the upper-left, warmed from below."""
    return 0.70 + 0.50 * max(0.0, math.cos(angle + 2.35)) ** 1.4 \
        + 0.14 * max(0.0, math.sin(angle)) ** 2 \
        - 0.14 * max(0.0, math.cos(angle - 0.79)) ** 2


class Theme:
    """Dark iron kiln with a sensor-aligned radial molten-glass cutter."""

    def __init__(self, spec: dict[str, Any], meta: dict[str, Any],
                 events: list[dict[str, Any]]) -> None:
        self.spec = spec if isinstance(spec, dict) else {}
        self.meta = meta if isinstance(meta, dict) else {}
        self.events = events or []
        self.burst = next((e for e in self.events
                           if e.get("type") == "burst"), None)
        self.burst_time = (None if self.burst is None
                           else float(self.burst["time_s"]))
        self.split_events: list[tuple[float, float, float]] = []
        for event in self.events:
            if str(event.get("type", "")).lower() not in (
                    "split", "blade_contact_begin", "split_event"):
                continue
            try:
                x = float(event.get("x", event.get("position", [0, 0])[0]))
                y = float(event.get("y", event.get("position", [0, 0])[1]))
                self.split_events.append((float(event["time_s"]), x, y))
            except (TypeError, ValueError, IndexError, KeyError):
                continue
        self.split_events.sort()
        self._split_times = [s[0] for s in self.split_events]

        palette = self.spec.get("palette")
        parsed = [_hex(c, COLORS[i % len(COLORS)])
                  for i, c in enumerate(palette[:5])] \
            if isinstance(palette, list) else []
        self.colors = tuple(parsed) if len(parsed) >= 5 else COLORS
        self.background_color = _hex(self.spec.get("background"), INK)
        simulation = self.spec.get("simulation", {}) \
            if isinstance(self.spec.get("simulation"), dict) else {}
        sensor = next((item for item in simulation.get("sensors", [])
                       if isinstance(item, dict) and item.get("id") == "blade"),
                      {})
        self.sensor_inner = float(sensor.get("inner_radius_px", 40) or 40)
        self.sensor_outer = float(sensor.get("outer_radius_px", 460) or 460)
        chamber = next((item for item in simulation.get("colliders", [])
                        if isinstance(item, dict)
                        and item.get("id") == "chamber"), {})
        self.chamber_radius = float(chamber.get("inner_radius_px", 460) or 460)

        visual = self.spec.get("visual_design") \
            if isinstance(self.spec.get("visual_design"), dict) else {}
        raw_detail = visual.get("asset_detail") \
            if isinstance(visual.get("asset_detail"), dict) else {}
        detail = dict(ASSET_DETAIL_DEFAULTS)
        detail.update(raw_detail)
        # Accept the astrolabe-style alias so shared specs still scale detail.
        if "plate_count" not in raw_detail and "wall_segment_count" in raw_detail:
            detail["plate_count"] = raw_detail["wall_segment_count"]
        self.detail = detail
        self.plate_count = _count(detail, "plate_count", 8, 360)
        self.rivet_count = _count(detail, "rivet_count", 0, 360)
        self.vent_count = _count(detail, "vent_count", 0, 64)
        self.shard_count = _count(detail, "shard_count", 0, 500)
        self.spark_count = _count(detail, "spark_count", 0, 400)
        self.ember_count = _count(detail, "ember_count", 0, 300)
        self.cutter_glow = _float(detail, "cutter_glow", 0.0, 2.5)
        self.orb_halo = _float(detail, "orb_halo", 0.0, 2.5)
        self.heat_glow = _float(detail, "heat_glow", 0.0, 2.5)
        self.trail_strength = _float(detail, "trail_strength", 0.0, 2.5)
        self.shock_color = _hex(detail.get("shock_color"), (255, 138, 67))
        self._prepared_key: tuple[int, int] | None = None
        self._prepared = False
        self._ball_cache: dict[tuple[int, int], Image.Image] = {}
        self._prev_blade_angle: float | None = None
        self._blade_dir = 1.0

    # ------------------------------------------------------------------
    # Asset construction (once per resolution)
    # ------------------------------------------------------------------
    def _ensure_prepared(self, width: int, height: int) -> None:
        key = (int(width), int(height))
        if self._prepared and self._prepared_key == key:
            return
        scale = width / 1080.0
        self.scale = scale
        self.pixel_width, self.pixel_height = int(width), int(height)
        self.background = self._build_background(width, height, scale)
        self.chamber_top_px = int(round((960.0 - (self.chamber_radius + 128))
                                        * scale))
        self.chamber_overlay = self._build_chamber_overlay(width, scale)
        self.cutter_sprite = self._build_cutter_sprite(scale)
        self._prepare_mover_crop(self.cutter_sprite, scale, 88.0, 98.0)
        self.ball_sprites = [self._make_ball_sprite(c, scale, i)
                             for i, c in enumerate(self.colors)]
        self._ball_cache = {}
        self.shard_sprites = self._build_shard_sprites(scale)
        self.shock_sprite = self._build_shock_sprite()
        self.flash_sprite = self._build_flash_sprite()
        self.smoke_sprite = self._build_smoke_sprite()
        self.shard_states = self._build_shard_states()
        self.spark_states = self._build_spark_states()
        self._prepared_key = key
        self._prepared = True

    def _build_background(self, width: int, height: int,
                          scale: float) -> Image.Image:
        xs = (np.arange(width, dtype=np.float32) + 0.5) * (1080.0 / width)
        ys = (np.arange(height, dtype=np.float32) + 0.5) * (1920.0 / height)
        xx, yy = np.meshgrid(xs, ys)
        radius = np.sqrt((xx - 540.0) ** 2 + (yy - 960.0) ** 2)
        heat = self.heat_glow
        glow = np.exp(-((radius / 620.0) ** 2))
        furnace = np.exp(-(((radius - 540.0) / 230.0) ** 2))
        floor = np.exp(-(((yy - 1620.0) / 300.0) ** 2)) \
            * np.exp(-(((xx - 540.0) / 520.0) ** 2))
        vignette = 1.0 - 0.44 * np.clip(radius / 1300.0, 0, 1) ** 2
        base = np.zeros((height, width, 3), dtype=np.float32)
        base[..., 0] = self.background_color[0] + glow * 22 * heat \
            + furnace * 34 * heat + floor * 30 * heat
        base[..., 1] = self.background_color[1] + glow * 13 * heat \
            + furnace * 15 * heat + floor * 13 * heat
        base[..., 2] = self.background_color[2] + glow * 12 \
            + furnace * 5 + floor * 4
        base *= vignette[..., None]
        rgb = Image.fromarray(np.clip(base, 0, 255).astype(np.uint8),
                              "RGB").convert("RGBA")

        ss = 2
        layer = Image.new("RGBA", (width * ss, height * ss), (0, 0, 0, 0))
        draw = ImageDraw.Draw(layer)
        u = scale * ss
        cx, cy = 540 * u, 960 * u
        # Faint foundry brickwork.
        rng = random.Random(602210)
        brick_w, brick_h = 132.0, 54.0
        for row in range(int(1920 / brick_h) + 1):
            offset = (row % 2) * brick_w / 2
            for col in range(-1, int(1080 / brick_w) + 2):
                x0 = col * brick_w + offset
                y0 = row * brick_h
                if math.hypot(x0 + brick_w / 2 - 540,
                              y0 + brick_h / 2 - 960) < 600:
                    continue
                shade = rng.uniform(0.75, 1.3)
                fill = (*_shade((34, 30, 30), shade), 72)
                draw.rounded_rectangle(
                    [x0 * u + 3 * u, y0 * u + 3 * u,
                     (x0 + brick_w) * u - 3 * u, (y0 + brick_h) * u - 3 * u],
                    radius=5 * u, fill=fill,
                    outline=(70, 52, 44, 70), width=max(1, int(round(1.4 * u))))
        # Great arch + concentric foundry rings.
        for rad, col, wd in ((612, (255, 140, 70, 66), 3.0),
                             (664, (120, 110, 100, 70), 2.0),
                             (742, (90, 100, 102, 56), 2.4),
                             (884, (80, 76, 70, 48), 2.0)):
            r = rad * u
            draw.ellipse([cx - r, cy - r, cx + r, cy + r], outline=col,
                         width=max(1, int(round(wd * u))))
        for index in range(36):
            a = 2 * math.pi * index / 36
            draw.line([cx + 742 * math.cos(a) * u, cy + 742 * math.sin(a) * u,
                       cx + 762 * math.cos(a) * u, cy + 762 * math.sin(a) * u],
                      fill=(150, 120, 92, 90),
                      width=max(1, int(round(2.2 * u))))
        # Side pipes with valves and hanging chains (silhouette depth).
        for side_x, flip in ((64.0, 1), (1016.0, -1)):
            draw.rounded_rectangle([(side_x - 17) * u, 210 * u,
                                    (side_x + 17) * u, 1710 * u],
                                   radius=16 * u, fill=(26, 30, 33, 235),
                                   outline=(96, 84, 72, 200),
                                   width=max(1, int(round(2.4 * u))))
            draw.line([(side_x - 7) * u, 230 * u, (side_x - 7) * u, 1690 * u],
                      fill=(170, 150, 128, 110),
                      width=max(1, int(round(4 * u))))
            for py in (430.0, 960.0, 1490.0):
                draw.ellipse([(side_x - 26) * u, (py - 26) * u,
                              (side_x + 26) * u, (py + 26) * u],
                             fill=(40, 44, 46, 255),
                             outline=(196, 120, 66, 255),
                             width=max(1, int(round(4 * u))))
                for k in range(4):
                    a = math.pi / 4 + k * math.pi / 2
                    draw.line([side_x * u, py * u,
                               (side_x + 19 * math.cos(a)) * u,
                               (py + 19 * math.sin(a)) * u],
                              fill=(214, 140, 80, 255),
                              width=max(1, int(round(4.4 * u))))
                draw.ellipse([(side_x - 6) * u, (py - 6) * u,
                              (side_x + 6) * u, (py + 6) * u],
                             fill=(55, 220, 199, 255))
            # Chain from the top corner.
            for i in range(15):
                px = side_x + flip * (18 + i * 7)
                py = 24 + i * 30
                draw.ellipse([(px - 9) * u, (py - 13) * u,
                              (px + 9) * u, (py + 13) * u],
                             outline=(120, 116, 108, 118),
                             width=max(1, int(round(3.4 * u))))
        # Static ember dust.
        for _ in range(90):
            x, y = rng.uniform(20, 1060), rng.uniform(20, 1900)
            if math.hypot(x - 540, y - 960) < 580:
                continue
            r = rng.uniform(1.0, 3.0) * u
            draw.ellipse([x * u - r, y * u - r, x * u + r, y * u + r],
                         fill=(255, 170, 90, rng.randint(40, 150)))
        # Floor shadow / reflected heat (soft stacked ellipses).
        for rx, ry, dy, col in ((430, 46, 1618, (0, 0, 0, 60)),
                                (320, 32, 1618, (255, 130, 60, 20)),
                                (190, 20, 1618, (255, 190, 110, 22))):
            for shrink, alpha_scale in ((1.0, 0.35), (0.82, 0.55), (0.62, 0.8)):
                draw.ellipse([cx - rx * shrink * u, (dy - ry * shrink) * u,
                              cx + rx * shrink * u, (dy + ry * shrink) * u],
                             fill=(*col[:3], int(col[3] * alpha_scale)))
        layer = layer.resize((width, height), Image.Resampling.LANCZOS)
        return Image.alpha_composite(rgb, layer).convert("RGB")

    def _interior_disc(self, size: int) -> Image.Image:
        coords = (np.arange(size, dtype=np.float32) + 0.5) / size * 2 - 1
        xx, yy = np.meshgrid(coords, coords)
        r = np.sqrt(xx ** 2 + yy ** 2)
        centre = np.exp(-((r / 0.66) ** 2))
        coal = np.exp(-(((yy - 0.88) / 0.40) ** 2)) * np.clip(1 - r, 0, 1)
        edge = _ease(0.70, 1.0, r)
        heat = self.heat_glow
        rgb = np.zeros((size, size, 3), dtype=np.float32)
        rgb[..., 0] = 14 + centre * 26 * heat + coal * 92 * heat - edge * 6
        rgb[..., 1] = 10 + centre * 14 * heat + coal * 34 * heat - edge * 4
        rgb[..., 2] = 12 + centre * 12 - edge * 5
        alpha = (1.0 - _ease(0.995, 1.0, r)) * 255
        rgba = np.dstack([np.clip(rgb, 0, 255), alpha]).astype(np.uint8)
        return Image.fromarray(rgba, "RGBA")

    def _build_chamber_overlay(self, width: int, scale: float) -> Image.Image:
        ss = 2
        chamber_r = self.chamber_radius
        outer_r = chamber_r + 118.0
        top_logical = 960.0 - (chamber_r + 128.0)
        height_logical = 2 * (chamber_r + 128.0)
        target_h = int(round(height_logical * scale))
        hi_w, hi_h = width * ss, target_h * ss
        u = scale * ss
        cx = width / 2.0 * ss
        cy = (960.0 - top_logical) * scale * ss
        overlay = Image.new("RGBA", (hi_w, hi_h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)

        def disc(rad: float, fill, dy: float = 0.0) -> None:
            r = rad * u
            draw.ellipse([cx - r, cy + dy * u - r, cx + r, cy + dy * u + r],
                         fill=fill)

        def ring(rad: float, col, wd: float) -> None:
            r = rad * u
            draw.ellipse([cx - r, cy - r, cx + r, cy + r], outline=col,
                         width=max(1, int(round(wd * u))))

        def arc(rad: float, start: float, end: float, col, wd: float) -> None:
            r = rad * u
            draw.arc([cx - r, cy - r, cx + r, cy + r], start=start, end=end,
                     fill=col, width=max(1, int(round(wd * u))))

        # Drop shadow + furnace cavity interior.
        disc(outer_r + 10, (0, 0, 0, 105), dy=15.0)
        disc(outer_r + 4, (0, 0, 0, 70), dy=8.0)
        interior = self._interior_disc(int(round(chamber_r * 2 * u)))
        overlay.alpha_composite(
            interior, (int(cx - chamber_r * u), int(cy - chamber_r * u)))
        draw = ImageDraw.Draw(overlay)
        # Concentric firebrick courses + glowing cracks inside the cavity.
        for rad in (chamber_r - 58, chamber_r - 128, chamber_r - 208,
                    chamber_r - 298):
            if rad > 60:
                ring(rad, (120, 76, 52, 52), 2.2)
        rng = random.Random(90210)
        for _ in range(15):
            a = rng.uniform(0, math.tau)
            rad = rng.uniform(chamber_r * 0.45, chamber_r * 0.94)
            x, y = cx + rad * math.cos(a) * u, cy + rad * math.sin(a) * u
            pts = [(x, y)]
            for _step in range(4):
                a += rng.uniform(-0.5, 0.5)
                x += rng.uniform(16, 42) * math.cos(a) * u
                y += rng.uniform(16, 42) * math.sin(a) * u
                pts.append((x, y))
            draw.line(pts, fill=(255, 138, 60, 62),
                      width=max(1, int(round(2.6 * u))))
            draw.line(pts, fill=(255, 205, 130, 84),
                      width=max(1, int(round(1.2 * u))))
        # Coal bed glow + dark lumps along the bottom inner arc.
        arc(chamber_r - 22, 34, 146, (255, 120, 45, 74), 19.0)
        arc(chamber_r - 15, 48, 132, (255, 180, 90, 88), 8.0)
        for index in range(34):
            a = math.radians(38 + index * (104 / 33) + rng.uniform(-1, 1))
            rad = chamber_r - rng.uniform(12, 40)
            px, py = cx + rad * math.cos(a) * u, cy + rad * math.sin(a) * u
            r = rng.uniform(7, 15) * u
            draw.ellipse([px - r, py - r * 0.72, px + r, py + r * 0.72],
                         fill=(24, 20, 20, 235),
                         outline=(255, 130, 60, 130),
                         width=max(1, int(round(1.6 * u))))
        arc(chamber_r - 30, 168, 258, (255, 240, 220, 44), 20.0)  # glass sheen

        # Outer toothed iron ring.
        for index in range(60):
            a = 2 * math.pi * index / 60
            shade = _light_factor(a)
            pts = [(cx + rad * math.cos(a + da) * u,
                    cy + rad * math.sin(a + da) * u)
                   for rad, da in ((outer_r - 14, -0.024), (outer_r + 2, -0.015),
                                   (outer_r + 2, 0.015), (outer_r - 14, 0.024))]
            draw.polygon(pts, fill=(*_shade((58, 60, 62), shade), 255))

        # Angularly lit collar bands.
        for rad, base_col, wd in ((chamber_r + 88, (52, 56, 58), 34.0),
                                  (chamber_r + 62, (34, 38, 40), 20.0)):
            steps = 144
            for index in range(steps):
                a0 = 360.0 * index / steps
                col = _shade(base_col, _light_factor(math.radians(a0 + 1.25)))
                arc(rad, a0 - 0.4, a0 + 360.0 / steps + 0.4, (*col, 255), wd)

        # Broad iron/copper kiln plates with bevels (the physics wall band).
        plate_r = chamber_r + 30.0
        ring(plate_r, (26, 22, 20, 255), 64.0)
        for index in range(self.plate_count):
            seg = 360.0 / self.plate_count
            start, end = index * seg + 0.55, (index + 1) * seg - 0.55
            shade = _light_factor(math.radians((start + end) / 2))
            if index % 4 == 0:
                base_col = (196, 104, 58)      # copper-hot plate
            elif index % 2 == 0:
                base_col = (104, 116, 118)     # brushed iron
            else:
                base_col = (82, 94, 98)
            col = _shade(base_col, shade)
            arc(plate_r, start, end, (*col, 255), 58.0)
            arc(plate_r - 26, start, end,
                (*_mix(col, (255, 226, 180), 0.5), 235), 4.0)
            arc(plate_r + 26, start, end, (16, 18, 20, 235), 4.0)
            if index % 3 == 0:  # heat stain / scorch speckle
                a = math.radians((start + end) / 2 + rng.uniform(-1, 1))
                rad = plate_r + rng.uniform(-18, 18)
                px, py = cx + rad * math.cos(a) * u, cy + rad * math.sin(a) * u
                r = rng.uniform(2.5, 5.5) * u
                draw.ellipse([px - r, py - r, px + r, py + r],
                             fill=(255, 130, 60, 84))

        # Glowing vents set radially into the collar.
        for index in range(self.vent_count):
            a = 2 * math.pi * index / max(1, self.vent_count)
            px, py = cx + (chamber_r + 88) * math.cos(a) * u, \
                cy + (chamber_r + 88) * math.sin(a) * u
            ux, uy = math.cos(a), math.sin(a)
            vx, vy = -uy, ux
            pts = [(px + (ux * 17 + vx * 8) * u, py + (uy * 17 + vy * 8) * u),
                   (px + (ux * 17 - vx * 8) * u, py + (uy * 17 - vy * 8) * u),
                   (px + (-ux * 17 - vx * 8) * u, py + (-uy * 17 - vy * 8) * u),
                   (px + (-ux * 17 + vx * 8) * u, py + (-uy * 17 + vy * 8) * u)]
            draw.polygon(pts, fill=(18, 20, 22, 255),
                         outline=(214, 120, 64, 255))
            for offset in (-9.0, 0.0, 9.0):
                draw.line([px + (ux * offset - vx * 5) * u,
                           py + (uy * offset - vy * 5) * u,
                           px + (ux * offset + vx * 5) * u,
                           py + (uy * offset + vy * 5) * u],
                          fill=(255, 160, 76, 245),
                          width=max(1, int(round(3.2 * u))))

        # Rivets with shadow/body/specular.
        for index in range(self.rivet_count):
            a = 2 * math.pi * index / max(1, self.rivet_count) \
                + math.pi / max(1, self.rivet_count)
            px, py = cx + (chamber_r + 62) * math.cos(a) * u, \
                cy + (chamber_r + 62) * math.sin(a) * u
            shade = _light_factor(a)
            for rad, col, dx, dy in (
                    (6.6, (8, 10, 12, 255), 1.2, 1.6),
                    (5.5, (*_shade((216, 142, 78), shade), 255), 0, 0),
                    (3.2, (*_shade((246, 190, 118), shade), 255), -0.8, -0.9)):
                r = rad * u
                draw.ellipse([px + dx * u - r, py + dy * u - r,
                              px + dx * u + r, py + dy * u + r], fill=col)
            r = 1.4 * u
            draw.ellipse([px - 1.8 * u - r, py - 2.0 * u - r,
                          px - 1.8 * u + r, py - 2.0 * u + r],
                         fill=(255, 244, 214, 240))

        # Molten inner lip exactly on the chamber radius.
        ring(chamber_r + 1.5, (255, 130, 60, 100), 9.0)
        ring(chamber_r + 0.6, (255, 196, 120, 255), 2.6)
        ring(chamber_r + 5.0, (255, 240, 210, 170), 1.8)
        for index in range(24):
            a = 2 * math.pi * index / 24
            px, py = cx + plate_r * math.cos(a) * u, cy + plate_r * math.sin(a) * u
            r = 2.7 * u
            draw.ellipse([px - r, py - r, px + r, py + r],
                         fill=(255, 205, 140, 225))
        return overlay.resize((width, target_h), Image.Resampling.LANCZOS)

    def _build_cutter_sprite(self, scale: float) -> Image.Image:
        half_logical = max(self.sensor_outer, self.chamber_radius) + 24.0
        half_px = int(math.ceil(half_logical * scale))
        target = half_px * 2
        ss = 2
        hi = target * ss
        unit = hi / (half_logical * 2)

        def pt(x: float, y: float) -> tuple[float, float]:
            return (hi / 2 + x * unit, hi / 2 + y * unit)

        def scaled(points):
            return [pt(x, y) for x, y in points]

        layer = Image.new("RGBA", (hi, hi), (0, 0, 0, 0))
        draw = ImageDraw.Draw(layer)
        inner, outer = self.sensor_inner, self.sensor_outer
        glow = max(0.0, min(2.5, self.cutter_glow))
        # Heat halo along the arm.
        for wd, alpha, col in ((52, 18, (255, 130, 60)),
                               (32, 28, (255, 160, 80)),
                               (16, 38, (255, 200, 120))):
            draw.polygon(scaled([(inner - 22, 0), (inner + 90, -wd / 2),
                                 (outer - 60, -wd / 3), (outer + 8, 0),
                                 (outer - 60, wd / 3), (inner + 90, wd / 2)]),
                         fill=(*col, min(255, int(alpha * glow))))
        # Forged tapered arm body, faceted top/bottom.
        arm = [(inner - 6, -15), (inner + 90, -19), (outer - 70, -13),
               (outer, 0), (outer - 70, 13), (inner + 90, 19),
               (inner - 6, 15)]
        draw.polygon(scaled(arm), fill=(66, 58, 54, 255),
                     outline=(14, 15, 17, 255))
        draw.polygon(scaled([(inner - 6, -15), (inner + 90, -19),
                             (outer - 70, -13), (outer, 0), (outer - 90, -3),
                             (inner + 60, -5)]),
                     fill=(150, 128, 112, 255))
        draw.polygon(scaled([(inner - 6, 15), (inner + 90, 19),
                             (outer - 70, 13), (outer, 0), (outer - 90, 3),
                             (inner + 60, 5)]),
                     fill=(44, 38, 36, 255))
        # Copper spine plate + cooling holes + rivets.
        draw.polygon(scaled([(inner + 26, -8), (outer - 96, -6),
                             (outer - 62, 0), (outer - 96, 6),
                             (inner + 26, 8)]),
                     fill=(178, 96, 52, 255), outline=(70, 38, 20, 255))
        span = max(1.0, outer - inner)
        hole_count = max(2, int(span / 74))
        for index in range(hole_count):
            x = inner + span * (index + 0.5) / hole_count
            gx, gy = pt(x, 0)
            for rad, col in ((7.5, (24, 20, 18, 255)),
                             (5.2, (255, 150, 70, 255)),
                             (2.6, (255, 226, 170, 255))):
                r = rad * unit
                draw.ellipse([gx - r, gy - r, gx + r, gy + r], fill=col)
        # Saw teeth with hot tips along the lower edge.
        tooth_count = max(4, int(span / 34))
        for index in range(tooth_count):
            x = inner + span * (index + 0.5) / tooth_count
            draw.polygon(scaled([(x - 8, 11), (x + 8, 11), (x + 2, 27)]),
                         fill=(196, 200, 202, 255), outline=(30, 32, 34, 255))
            draw.polygon(scaled([(x - 2.5, 20), (x + 5, 20), (x + 2, 27)]),
                         fill=(255, 160, 76, 255))
        # Glowing centreline = exact sensor path, inner→outer.
        draw.line([pt(inner, 0), pt(outer, 0)], fill=(255, 170, 84, 235),
                  width=max(1, int(round(5.5 * unit))))
        draw.line([pt(inner, 0), pt(outer, 0)], fill=(255, 240, 205, 255),
                  width=max(1, int(round(2.2 * unit))))
        # Pointed tip cap at the outer sensor end.
        draw.polygon(scaled([(outer - 34, -9), (outer, 0), (outer - 34, 9),
                             (outer - 24, 0)]),
                     fill=(232, 236, 238, 255), outline=(40, 42, 44, 255))
        # Bearing hub: iron rings, spokes, turquoise glass core.
        hub = pt(0, 0)
        for index in range(12):
            a = 2 * math.pi * index / 12
            draw.line([hub[0] + 52 * math.cos(a) * unit,
                       hub[1] + 52 * math.sin(a) * unit,
                       hub[0] + 62 * math.cos(a) * unit,
                       hub[1] + 62 * math.sin(a) * unit],
                      fill=(150, 104, 64, 255),
                      width=max(1, int(round(7 * unit))))
        for rad, fill, outline in (
                (58, (24, 28, 30, 255), (8, 10, 12, 255)),
                (50, (96, 102, 104, 255), (30, 32, 34, 255)),
                (41, (36, 40, 42, 255), (214, 130, 70, 255)),
                (31, (140, 92, 54, 255), (52, 34, 20, 255)),
                (22, (20, 34, 36, 255), (255, 205, 150, 255))):
            r = rad * unit
            draw.ellipse([hub[0] - r, hub[1] - r, hub[0] + r, hub[1] + r],
                         fill=fill, outline=outline,
                         width=max(1, int(round(2.4 * unit))))
        for index in range(8):
            a = 2 * math.pi * index / 8 + 0.39
            px, py = hub[0] + 45 * math.cos(a) * unit, \
                hub[1] + 45 * math.sin(a) * unit
            r = 4.2 * unit
            draw.ellipse([px - r, py - r, px + r, py + r],
                         fill=(232, 168, 100, 255), outline=(60, 40, 22, 255))
        # Turquoise molten-glass core with hot centre.
        for rad, col in ((19, (55, 220, 199, 90)), (15, (55, 220, 199, 255)),
                         (9, (150, 245, 232, 255)), (4.5, (255, 246, 220, 255))):
            r = rad * unit
            draw.ellipse([hub[0] - r, hub[1] - r, hub[0] + r, hub[1] + r],
                         fill=col)
        r = 3.4 * unit
        draw.ellipse([hub[0] - 6 * unit - r, hub[1] - 7 * unit - r,
                      hub[0] - 6 * unit + r, hub[1] - 7 * unit + r],
                     fill=(255, 255, 250, 245))
        return layer.resize((target, target), Image.Resampling.LANCZOS)

    def _make_ball_sprite(self, color: tuple[int, int, int], scale: float,
                          seed_index: int = 0) -> Image.Image:
        logical_box = 54.0
        target = max(18, int(round(logical_box * scale)))
        ss = 4
        hi = target * ss
        coords = ((np.arange(hi, dtype=np.float32) + 0.5) / hi * logical_box
                  - 27.0)
        xx, yy = np.meshgrid(coords, coords)
        xn, yn = xx / 15.0, yy / 15.0
        r = np.sqrt(xn ** 2 + yn ** 2)
        base = np.array(color, dtype=np.float32) / 255.0
        white = np.array((1.0, 0.97, 0.90), dtype=np.float32)
        hot = np.array((1.0, 0.82, 0.52), dtype=np.float32)

        highlight = np.sqrt((xn + 0.28) ** 2 + (yn + 0.34) ** 2)
        core_t = np.clip(1.0 - highlight / 1.5, 0, 1) ** 1.1
        dark = base * 0.24 + 0.014
        bright = np.clip(base * 1.06 + 0.12, 0, 1)
        inside = dark[None, None, :] + (bright - dark)[None, None, :] \
            * core_t[..., None]
        # Molten swirl + bubbles + hot heart.
        swirl = np.exp(-(((yn - 0.42 * np.sin(2.8 * xn + seed_index * 1.7))
                          / 0.15) ** 2)) * np.clip(1 - r, 0, 1)
        inside += swirl[..., None] * (hot[None, None, :] * 0.34)
        heart = np.exp(-(((xn - 0.05) / 0.34) ** 2 + ((yn - 0.10) / 0.30) ** 2))
        inside += heart[..., None] * hot[None, None, :] * 0.30
        rng = random.Random(4100 + seed_index * 197)
        for _ in range(6):
            bx, by = rng.uniform(-0.55, 0.55), rng.uniform(-0.55, 0.55)
            br = rng.uniform(0.045, 0.10)
            bubble = np.exp(-(((xn - bx) / br) ** 2 + ((yn - by) / br) ** 2))
            inside += bubble[..., None] * white[None, None, :] * 0.22
        rim = _ease(0.74, 0.985, r) * np.clip(-0.62 * xn - 0.78 * yn, 0, 1) ** 1.1
        inside += rim[..., None] * (base * 0.30 + white * 0.70)[None, None, :] * 0.95
        low = _ease(0.82, 0.995, r) * np.clip(0.62 * xn + 0.78 * yn, 0, 1) ** 2
        inside += low[..., None] * hot[None, None, :] * 0.36
        inside *= (1.0 - 0.28 * _ease(0.88, 1.0, r)[..., None])
        spec = np.exp(-(((xn + 0.35) / 0.15) ** 2 + ((yn + 0.41) / 0.10) ** 2))
        inside += spec[..., None] * white[None, None, :] * 1.0
        spec2 = np.exp(-(((xn - 0.33) / 0.07) ** 2 + ((yn - 0.27) / 0.065) ** 2))
        inside += spec2[..., None] * white[None, None, :] * 0.36
        inside = np.clip(inside, 0, 1)

        body = 1.0 - _ease(0.985, 1.012, r)
        halo = 0.24 * self.orb_halo * np.exp(-(((r - 0.98) / 0.48) ** 2)) \
            * (1.0 - _ease(1.45, 1.90, r))
        shadow_r = np.sqrt((xn - 0.20) ** 2 + (yn - 0.26) ** 2)
        shadow = 0.42 * (1.0 - _ease(0.72, 1.08, shadow_r))
        halo_col = base * 0.75 + hot * 0.25
        alpha = np.clip(body + (1 - body) * (halo + shadow * (1 - halo)), 0, 1)
        premul = (inside * body[..., None]
                  + halo_col[None, None, :] * ((1 - body) * halo)[..., None])
        rgb = np.where(alpha[..., None] > 1e-5,
                       premul / np.maximum(alpha[..., None], 1e-5),
                       halo_col[None, None, :])
        rgba = np.zeros((hi, hi, 4), dtype=np.float32)
        rgba[..., :3] = np.clip(rgb, 0, 1) * 255
        rgba[..., 3] = alpha * 255
        sprite = Image.fromarray(np.round(rgba).astype(np.uint8), "RGBA")
        return sprite.resize((target, target), Image.Resampling.LANCZOS)

    def _ball_sprite(self, generation: int, radius: float) -> Image.Image:
        gen = generation % len(self.ball_sprites)
        if abs(radius - 15.0) < 0.6:
            return self.ball_sprites[gen]
        key = (gen, int(round(radius * 2)))
        if key not in self._ball_cache:
            base = self.ball_sprites[gen]
            size = max(10, int(round(base.width * radius / 15.0)))
            self._ball_cache[key] = base.resize((size, size),
                                                Image.Resampling.LANCZOS)
        return self._ball_cache[key]


    def _prepare_mover_crop(self, sprite: Image.Image, scale: float,
                            back: float, half_height: float) -> None:
        """Crop the mover sprite to its content for fast per-frame rotation.

        Rotating the full square sprite dominates frame cost; the cropped
        arm (hub + shaft) is ~6x fewer pixels with identical geometry.
        """
        cx, cy = sprite.width / 2.0, sprite.height / 2.0
        x0 = max(0, int(round(cx - back * scale)))
        y0 = max(0, int(round(cy - half_height * scale)))
        y1 = min(sprite.height, int(round(cy + half_height * scale)))
        self._mover_crop = sprite.crop((x0, y0, sprite.width, y1))
        self._mover_hub = (cx - x0, cy - y0)
        self._mover_center = (self._mover_crop.width / 2.0,
                              self._mover_crop.height / 2.0)

    def _paste_mover(self, image: Image.Image, angle: float,
                     scale: float) -> None:
        phi = -angle
        rotated = self._mover_crop.rotate(
            math.degrees(phi), resample=Image.Resampling.BICUBIC, expand=True)
        vx = self._mover_hub[0] - self._mover_center[0]
        vy = self._mover_hub[1] - self._mover_center[1]
        rx = math.cos(phi) * vx + math.sin(phi) * vy
        ry = -math.sin(phi) * vx + math.cos(phi) * vy
        hub_x = rotated.width / 2.0 + rx
        hub_y = rotated.height / 2.0 + ry
        image.paste(rotated,
                    (int(round(540.0 * scale - hub_x)),
                     int(round(960.0 * scale - hub_y))), rotated)

    def _build_shard_sprites(self, scale: float) -> list[Image.Image]:
        logical_box = 48.0
        target = max(18, int(round(logical_box * scale)))
        ss = 4
        hi = target * ss
        unit = hi / logical_box
        variants = [
            ([(-16, -11), (-3, -14), (13, -10), (16, 2), (8, 13), (-5, 14), (-15, 5)],
             (150, 84, 52), (255, 190, 120), True),
            ([(-15, -10), (0, -14), (15, -8), (16, 4), (5, 14), (-10, 11), (-16, 1)],
             (96, 104, 106), (226, 232, 234), False),
            ([(-16, -7), (-4, -14), (12, -11), (16, 0), (11, 13), (-3, 14), (-14, 7)],
             (178, 98, 56), (255, 214, 150), True),
            ([(-14, -13), (1, -14), (14, -7), (15, 5), (6, 13), (-7, 13), (-16, 4)],
             (74, 82, 86), (204, 214, 216), False),
        ]
        sprites = []
        for points, face, edge, hot_edge in variants:
            layer = Image.new("RGBA", (hi, hi), (0, 0, 0, 0))
            draw = ImageDraw.Draw(layer)

            def pt(x, y):
                return (hi / 2 + x * unit, hi / 2 + y * unit)

            draw.polygon([pt(x * 1.22, y * 1.22) for x, y in points],
                         fill=(255, 140, 70, 54))
            draw.polygon([pt(x, y) for x, y in points],
                         fill=(*face, 255), outline=(22, 20, 20, 255))
            draw.polygon([pt(points[0][0] * 0.55, points[0][1] * 0.55),
                          pt(points[1][0] * 0.55, points[1][1] * 0.55),
                          pt(points[2][0] * 0.55, points[2][1] * 0.55),
                          pt(0, 0)],
                         fill=(*_shade(face, 1.24), 230))
            draw.polygon([pt(points[3][0] * 0.6, points[3][1] * 0.6),
                          pt(points[4][0] * 0.6, points[4][1] * 0.6),
                          pt(0, 0)],
                         fill=(*_shade(face, 0.60), 230))
            draw.line([pt(*points[0]), pt(*points[1]), pt(*points[2])],
                      fill=(*edge, 250), width=max(1, int(round(2.0 * unit))))
            if hot_edge:
                draw.line([pt(points[4][0] * 0.92, points[4][1] * 0.92),
                           pt(points[5][0] * 0.92, points[5][1] * 0.92),
                           pt(points[6][0] * 0.92, points[6][1] * 0.92)],
                          fill=(255, 160, 76, 250),
                          width=max(1, int(round(2.8 * unit))))
            sprites.append(layer.resize((target, target),
                                        Image.Resampling.LANCZOS))
        return sprites

    def _build_shock_sprite(self) -> Image.Image:
        size = 512
        coords = (np.arange(size, dtype=np.float32) + 0.5) / size * 2 - 1
        xx, yy = np.meshgrid(coords, coords)
        r = np.sqrt(xx ** 2 + yy ** 2)
        ring = np.exp(-(((r - 0.80) / 0.030) ** 2))
        inner = np.exp(-(((r - 0.78) / 0.011) ** 2))
        haze = np.exp(-(((r - 0.60) / 0.22) ** 2)) * 0.045
        alpha = np.clip(ring * 0.88 + inner * 0.32 + haze, 0, 1)
        rgba = np.zeros((size, size, 4), dtype=np.float32)
        rgba[..., 0] = min(255.0, float(self.shock_color[0]) + 25)
        rgba[..., 1] = np.minimum(255.0, float(self.shock_color[1])
                                  + 80 * np.clip(inner + ring * 0.4, 0, 1))
        rgba[..., 2] = np.minimum(255.0, float(self.shock_color[2])
                                  + 95 * np.clip(inner, 0, 1))
        rgba[..., 3] = alpha * 255
        return Image.fromarray(np.round(rgba).astype(np.uint8), "RGBA")

    def _build_flash_sprite(self) -> Image.Image:
        size = 384
        coords = (np.arange(size, dtype=np.float32) + 0.5) / size * 2 - 1
        xx, yy = np.meshgrid(coords, coords)
        r = np.sqrt(xx ** 2 + yy ** 2)
        alpha = np.clip(np.exp(-((r / 0.44) ** 2)) * 0.95
                        + np.exp(-((r / 0.17) ** 2)) * 0.6, 0, 1)
        rgba = np.zeros((size, size, 4), dtype=np.float32)
        rgba[..., 0], rgba[..., 1], rgba[..., 2] = 255, 214, 160
        rgba[..., 3] = alpha * 255
        return Image.fromarray(np.round(rgba).astype(np.uint8), "RGBA")

    def _build_smoke_sprite(self) -> Image.Image:
        size = 192
        coords = (np.arange(size, dtype=np.float32) + 0.5) / size * 2 - 1
        xx, yy = np.meshgrid(coords, coords)
        blob = np.exp(-(((xx + 0.2) / 0.55) ** 2 + ((yy - 0.1) / 0.45) ** 2))
        blob += 0.7 * np.exp(-(((xx - 0.35) / 0.42) ** 2
                                + ((yy + 0.25) / 0.38) ** 2))
        rgba = np.zeros((size, size, 4), dtype=np.float32)
        rgba[..., 0], rgba[..., 1], rgba[..., 2] = 120, 104, 96
        rgba[..., 3] = np.clip(blob, 0, 1) * 115
        return Image.fromarray(np.round(rgba).astype(np.uint8), "RGBA") \
            .filter(ImageFilter.GaussianBlur(6))

    def _build_shard_states(self) -> list[dict[str, float]]:
        if self.burst is None:
            return []
        seed = int(self.meta.get("seed", 0) or 0)
        states = []
        for index in range(self.shard_count):
            angle = 2 * math.pi * index / max(1, self.shard_count)
            rad = self.chamber_radius + 30
            x, y = 540 + rad * math.cos(angle), 960 + rad * math.sin(angle)
            rng = random.Random(seed * 999983 + index * 7919)
            speed = rng.uniform(430, 1120)
            sideways = rng.uniform(-150, 150)
            ux, uy = math.cos(angle), math.sin(angle)
            states.append({
                "x": x, "y": y,
                "vx": ux * speed - uy * sideways,
                "vy": uy * speed + ux * sideways,
                "spin": rng.uniform(-8, 8),
                "base_angle": angle + math.pi / 2 + rng.uniform(-0.7, 0.7),
                "variant": index % 4,
            })
        return states

    def _build_spark_states(self) -> list[dict[str, float]]:
        rng = random.Random(271828)
        return [{"angle": rng.uniform(0, math.tau),
                 "speed": rng.uniform(360, 1120),
                 "life": rng.uniform(0.5, 1.5),
                 "size": rng.uniform(1.6, 3.6)}
                for _ in range(self.spark_count)]

    # ------------------------------------------------------------------
    # Compatibility helpers (v1.0 private API used by old prototypes)
    # ------------------------------------------------------------------
    def _base(self, image: Image.Image, scale: float,
              chamber_visible: bool) -> None:
        self._ensure_prepared(int(round(1080 * scale)),
                              int(round(1920 * scale)))
        canvas = Image.new("RGBA", image.size, (*self.background_color, 255))
        bg = self.background.resize(image.size, Image.Resampling.LANCZOS) \
            if self.background.size != image.size else self.background
        canvas.paste(bg.convert("RGBA"), (0, 0))
        if chamber_visible:
            top = int(round(self.chamber_top_px * image.width
                            / max(1, self.pixel_width)))
            overlay = self.chamber_overlay.resize(
                (image.width, int(round(self.chamber_overlay.height
                                        * image.width / self.pixel_width))),
                Image.Resampling.LANCZOS)
            canvas.alpha_composite(overlay, (0, top))
        image.paste(canvas.convert(image.mode) if image.mode != "RGBA"
                    else canvas, (0, 0))

    def _cutter(self, image: Image.Image, scale: float, angle: float) -> None:
        self._ensure_prepared(int(round(1080 * scale)),
                              int(round(1920 * scale)))
        self._paste_mover(image, angle, scale)

    def _ball(self, image: Image.Image, x: float, y: float, radius: float,
              color: tuple[int, int, int], scale: float) -> None:
        self._ensure_prepared(int(round(1080 * scale)),
                              int(round(1920 * scale)))
        gen = min(range(len(self.colors)),
                  key=lambda i: sum((self.colors[i][j] - color[j]) ** 2
                                    for j in range(3)))
        sprite = self._ball_sprite(gen, radius)
        px, py = x * scale, y * scale
        if image.mode == "RGBA":
            image.alpha_composite(sprite, (int(round(px - sprite.width / 2)),
                                           int(round(py - sprite.height / 2))))
        else:
            image.paste(sprite, (int(round(px - sprite.width / 2)),
                                 int(round(py - sprite.height / 2))), sprite)

    def _burst(self, image: Image.Image, elapsed: float, scale: float) -> None:
        self._ensure_prepared(int(round(1080 * scale)),
                              int(round(1920 * scale)))
        overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
        self._draw_burst_effects(image, overlay, elapsed)
        image.paste(overlay, (0, 0), overlay)

    # ------------------------------------------------------------------
    # Frame composition
    # ------------------------------------------------------------------
    def _draw_burst_effects(self, image: Image.Image, overlay: Image.Image,
                            elapsed: float) -> None:
        scale = self.scale
        if elapsed < 0:
            return
        cx, cy = 540 * scale, 960 * scale
        if elapsed <= 0.45:
            target = max(8, int(round((540 + 1550 * elapsed) * scale)))
            flash = self.flash_sprite.resize((target, target),
                                             Image.Resampling.BICUBIC)
            opacity = (1.0 - elapsed / 0.45) ** 1.6
            flash.putalpha(flash.getchannel("A").point(
                lambda v: int(v * opacity)))
            image.paste(flash, (int(cx - target / 2), int(cy - target / 2)),
                        flash)
        for delay, speed, life in ((0.0, 740.0, 1.2), (0.16, 570.0, 1.4)):
            t = elapsed - delay
            if 0 <= t <= life:
                radius = self.chamber_radius + 20 + speed * t
                opacity = max(0.0, 1.0 - t / life) ** 1.35
                target = max(8, int(round(radius * 2 * scale)))
                ring = self.shock_sprite.resize((target, target),
                                                Image.Resampling.BICUBIC)
                ring.putalpha(ring.getchannel("A").point(
                    lambda v: int(v * opacity)))
                image.paste(ring, (int(cx - target / 2), int(cy - target / 2)),
                            ring)
        if elapsed <= 2.4:
            for index in range(14):
                a = 2 * math.pi * index / 14 + 0.18
                dist = (self.chamber_radius + 40 + 165 * elapsed) * scale
                px = cx + dist * math.cos(a)
                py = cy + dist * math.sin(a) - 46 * elapsed * scale
                size = int((200 + 280 * elapsed) * scale)
                puff = self.smoke_sprite.resize((size, size),
                                                Image.Resampling.BICUBIC)
                fade = max(0.0, 1.0 - elapsed / 2.4)
                puff.putalpha(puff.getchannel("A").point(
                    lambda v: int(v * fade * 0.85)))
                overlay.alpha_composite(puff, (int(px - size / 2),
                                               int(py - size / 2)))
        draw = ImageDraw.Draw(overlay)
        for spark in self.spark_states:
            if elapsed > spark["life"]:
                continue
            fade = 1.0 - elapsed / spark["life"]
            vx = math.cos(spark["angle"]) * spark["speed"]
            vy = math.sin(spark["angle"]) * spark["speed"]
            x = 540 + vx * elapsed
            y = 960 + vy * elapsed + 280 * elapsed * elapsed
            t0 = max(0.0, elapsed - 0.028)
            x0, y0 = 540 + vx * t0, 960 + vy * t0 + 280 * t0 * t0
            draw.line([x0 * scale, y0 * scale, x * scale, y * scale],
                      fill=(255, 206, 140, int(235 * fade)),
                      width=max(1, int(round(spark["size"] * scale))))
        if elapsed <= 2.6:
            for state in self.shard_states:
                x = state["x"] + state["vx"] * elapsed
                y = state["y"] + state["vy"] * elapsed \
                    + 280 * elapsed * elapsed
                px, py = x * scale, y * scale
                margin = 64 * scale
                if not (-margin <= px <= self.pixel_width + margin
                        and -margin <= py <= self.pixel_height + margin):
                    continue
                draw.line([(x - state["vx"] * 0.028) * scale,
                           (y - state["vy"] * 0.028) * scale, px, py],
                          fill=(255, 170, 90, 42),
                          width=max(1, int(round(3.5 * scale))))
                sprite = self.shard_sprites[int(state["variant"])]
                rotated = sprite.rotate(
                    -math.degrees(state["base_angle"]
                                  + state["spin"] * elapsed),
                    resample=Image.Resampling.BICUBIC)
                overlay.alpha_composite(
                    rotated, (int(round(px - rotated.width / 2)),
                              int(round(py - rotated.height / 2))))

    def _draw_trails_and_fx(self, overlay: Image.Image,
                            frame: dict[str, Any], entities: list,
                            bursted: bool) -> None:
        scale = self.scale
        draw = ImageDraw.Draw(overlay)
        time_s = float(frame.get("time_s", 0.0))
        # Rising embers (deterministic, slow) for living foundry air.
        for index in range(self.ember_count):
            rng = random.Random(8800 + index * 41)
            bx, by = rng.uniform(30, 1050), rng.uniform(30, 1890)
            phase, rise = rng.uniform(0, math.tau), rng.uniform(14, 34)
            x = bx + 16 * math.sin(time_s * 0.5 + phase)
            y = (by - time_s * rise) % 1920
            twinkle = 0.5 + 0.5 * math.sin(time_s * 2.3 + phase * 3)
            alpha = int(34 + 110 * twinkle)
            r = max(1.0, rng.uniform(1.3, 3.0) * scale)
            col = rng.choice([(255, 190, 110), (255, 150, 80),
                              (255, 226, 170)])
            draw.ellipse([x * scale - r, y * scale - r,
                          x * scale + r, y * scale + r], fill=(*col, alpha))
        if self.trail_strength > 0:
            dense = len(entities) > 380
            for entity in entities:
                vx = float(entity.get("vx", 0) or 0)
                vy = float(entity.get("vy", 0) or 0)
                speed = math.hypot(vx, vy)
                if speed < (260 if dense else 130):
                    continue
                gen = int(entity.get("generation", 0)) % len(self.colors)
                col = self.colors[gen]
                length = min(speed * 0.085, 96.0) * self.trail_strength
                if dense:
                    length *= 0.55
                ux, uy = vx / speed, vy / speed
                x, y = float(entity["x"]), float(entity["y"])
                for step in range(5, 0, -1):
                    t0, t1 = (step - 1) / 5, step / 5
                    alpha = int((1 - t0) * (92 if dense else 136))
                    width = max(1, int(round((1 - t0 * 0.75) * 13 * scale)))
                    draw.line([(x - ux * length * t1) * scale,
                               (y - uy * length * t1) * scale,
                               (x - ux * length * t0) * scale,
                               (y - uy * length * t0) * scale],
                              fill=(*col, alpha), width=width)
        if self.split_events and not bursted:
            lo = bisect.bisect_left(self._split_times, time_s - 0.38)
            hi = bisect.bisect_right(self._split_times, time_s)
            for when, x, y in self.split_events[lo:hi][-24:]:
                progress = (time_s - when) / 0.38
                rad = (16 + 58 * progress) * scale
                alpha = int(210 * (1 - progress))
                draw.ellipse([x * scale - rad, y * scale - rad,
                              x * scale + rad, y * scale + rad],
                             outline=(255, 226, 180, alpha),
                             width=max(1, int(round(3.2 * (1 - progress)
                                                    * scale))))
                r = max(1.0, 5 * (1 - progress) * scale)
                draw.ellipse([x * scale - r, y * scale - r,
                              x * scale + r, y * scale + r],
                             fill=(255, 244, 214, alpha))

    def draw_frame(self, image: Image.Image, frame: dict[str, Any]) -> None:
        width, height = image.size
        self._ensure_prepared(width, height)
        scale = self.scale
        image.paste(self.background, (0, 0))
        time_s = float(frame.get("time_s", 0.0))
        bursted = self.burst_time is not None and time_s >= self.burst_time
        entities = frame.get("entities", []) or []
        overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))

        if bursted:
            self._draw_burst_effects(image, overlay, time_s - self.burst_time)
        else:
            image.paste(self.chamber_overlay, (0, self.chamber_top_px),
                        self.chamber_overlay)
            # Furnace breathing glow on the molten lip.
            draw = ImageDraw.Draw(overlay)
            pulse = 0.5 + 0.5 * math.sin(time_s * 2.2)
            for rad, alpha, wd in (
                    (self.chamber_radius + 3, int(30 + 36 * pulse), 10),
                    (self.chamber_radius + 0.6, int(46 + 50 * pulse), 3)):
                r = rad * scale
                draw.ellipse([540 * scale - r, 960 * scale - r,
                              540 * scale + r, 960 * scale + r],
                             outline=(255, 140, 66, alpha),
                             width=max(1, int(round(wd * scale))))

        if not bursted and frame.get("blade_angle") is not None:
            angle = float(frame["blade_angle"])
            if self._prev_blade_angle is not None:
                delta = (angle - self._prev_blade_angle + math.pi) \
                    % math.tau - math.pi
                if abs(delta) > 1e-6:
                    self._blade_dir = 1.0 if delta > 0 else -1.0
            self._prev_blade_angle = angle
            draw = ImageDraw.Draw(overlay)
            cx, cy = 540 * scale, 960 * scale
            for span, alpha in ((0.24, 8), (0.16, 14), (0.09, 22)):
                pts = [(cx, cy)]
                for i in range(13):
                    a = angle - self._blade_dir * span * i / 12
                    pts.append((cx + self.sensor_outer * scale * math.cos(a),
                                cy + self.sensor_outer * scale * math.sin(a)))
                draw.polygon(pts, fill=(255, 160, 84,
                                        int(alpha * min(1.6, self.cutter_glow))))
            self._paste_mover(image, angle, scale)

        self._draw_trails_and_fx(overlay, frame, entities, bursted)
        image.paste(overlay, (0, 0), overlay)

        for entity in entities:
            sprite = self._ball_sprite(int(entity.get("generation", 0)),
                                       float(entity.get("radius", 15.0) or 15.0))
            px, py = float(entity["x"]) * scale, float(entity["y"]) * scale
            image.paste(sprite, (int(round(px - sprite.width / 2)),
                                 int(round(py - sprite.height / 2))), sprite)
