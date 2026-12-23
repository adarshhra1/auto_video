"""The Astrolabe Reliquary — Gate 2 designed theme for astrolabe-reliquary-001.

The module consumes baked frame data only: it never advances physics, invents
events, or changes entity trajectories. Chamber, blade, five alchemical glass
bead sprites, burst shock ring and 160 bronze shards are original locally
rendered artwork built from layered vector-style PIL geometry and downsampled
from supersampled masters for clean phone-size edges.
"""
from __future__ import annotations

import math
import random
from typing import Any

import numpy as np
from PIL import Image, ImageDraw

INK = (7, 9, 13)
GEN_COLORS = (
    (247, 232, 195),  # 0 ivory enamel
    (224, 168, 76),   # 1 antique gold
    (98, 216, 207),   # 2 oxidised teal
    (255, 122, 89),   # 3 ember coral
    (154, 134, 245),  # 4 amethyst glass
)
BRONZE = (176, 126, 54)
BRONZE_LIGHT = (242, 204, 132)
BRONZE_DARK = (58, 40, 18)
TEAL = (98, 216, 207)
IVORY = (247, 232, 195)
GUNMETAL = (31, 36, 40)

ASSET_DETAIL_DEFAULTS: dict[str, Any] = {
    "rivet_count": 32,
    "bracket_plates": 8,
    "dial_ticks": 72,
    "wall_segment_count": 160,
    "shard_count": 160,
    "blade_jewel_color": "#FF7A59",
    "shock_color": "#FF7A59",
    "blade_glow": 1.0,
    "orb_halo": 1.0,
    "bronze_tint": 0.0,
}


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


def _shift_rgb(rgb: tuple[int, int, int], tint: float) -> tuple[int, int, int]:
    if abs(tint) < 1e-9:
        return rgb
    factor = 1.0 + float(tint)
    return tuple(max(0, min(255, int(round(channel * factor)))) for channel in rgb)


def _ease(edge0: float, edge1: float, value: np.ndarray) -> np.ndarray:
    span = max(1e-9, edge1 - edge0)
    t = np.clip((value - edge0) / span, 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


class Theme:
    """Original nocturnal brass-and-glass astrolabe reliquary renderer."""

    def __init__(self, spec: dict[str, Any], meta: dict[str, Any], events: list[dict[str, Any]]) -> None:
        self.spec = spec
        self.meta = meta
        self.events = events
        self.burst_event = next(
            (event for event in events if event.get("type") == "burst"),
            None,
        )
        self.burst_time = (
            None if self.burst_event is None else float(self.burst_event["time_s"])
        )
        self.burst_step = (
            None if self.burst_event is None else int(self.burst_event["step_index"])
        )
        self.ink = _parse_hex(spec.get("background"), INK)
        palette = spec.get("palette")
        parsed = [_parse_hex(color, GEN_COLORS[index % len(GEN_COLORS)]) for index, color in enumerate(palette[:6])] if isinstance(palette, list) else []
        self.gen_colors = tuple(parsed[:5]) if len(parsed) >= 5 else GEN_COLORS
        self.accent = self.gen_colors[2]
        visual = spec.get("visual_design") if isinstance(spec.get("visual_design"), dict) else {}
        raw_detail = visual.get("asset_detail") if isinstance(visual.get("asset_detail"), dict) else {}
        detail = dict(ASSET_DETAIL_DEFAULTS)
        detail.update(raw_detail)
        self.detail = detail
        self.rivet_count = int(detail["rivet_count"])
        self.bracket_plates = int(detail["bracket_plates"])
        self.dial_ticks = int(detail["dial_ticks"])
        self.wall_segment_count = int(detail["wall_segment_count"])
        self.shard_count = int(detail["shard_count"])
        self.blade_jewel = _parse_hex(detail["blade_jewel_color"], GEN_COLORS[3])
        self.shock_color = _parse_hex(detail["shock_color"], GEN_COLORS[3])
        self.blade_glow = float(detail["blade_glow"])
        self.orb_halo = float(detail["orb_halo"])
        self.bronze_tint = float(detail["bronze_tint"])
        self._prepared_key: tuple[int, int] | None = None
        self._prepared = False

    # ------------------------------------------------------------------
    # Asset construction (once per target resolution)
    # ------------------------------------------------------------------
    def _ensure_prepared(self, width: int, height: int) -> None:
        key = (int(width), int(height))
        if self._prepared and self._prepared_key == key:
            return
        scale = width / 1080.0
        self.scale = scale
        self.pixel_width = int(width)
        self.pixel_height = int(height)
        self.background = self._build_background(width, height, scale)
        self.chamber_top_px = int(round(400.0 * scale))
        self.chamber_overlay = self._build_chamber_overlay(width, scale)
        self.blade_sprite = self._build_blade_sprite(scale)
        self.orb_sprites = [
            self._make_orb_sprite(color, scale) for color in self.gen_colors
        ]
        self.shard_sprites = self._build_shard_sprites(scale)
        self.shock_sprite = self._build_shock_sprite()
        self.shard_states = self._build_shard_states()
        self._prepared_key = key
        self._prepared = True

    def _build_background(self, width: int, height: int, scale: float) -> Image.Image:
        ss = 2
        hi_w, hi_h = width * ss, height * ss
        xs = (np.arange(hi_w, dtype=np.float32) + 0.5) * (1080.0 / hi_w)
        ys = (np.arange(hi_h, dtype=np.float32) + 0.5) * (1920.0 / hi_h)
        xx, yy = np.meshgrid(xs, ys)
        radius = np.sqrt((xx - 540.0) ** 2 + (yy - 960.0) ** 2)
        glow = np.exp(-((radius / 560.0) ** 2))
        warm = np.exp(-(((radius - 500.0) / 230.0) ** 2)) * 0.16
        vignette = 1.0 - 0.30 * np.clip(radius / 1250.0, 0.0, 1.0) ** 2

        base = np.zeros((hi_h, hi_w, 3), dtype=np.float32)
        base[..., 0] = self.ink[0] + glow * 8.0 + warm * 13.0
        base[..., 1] = self.ink[1] + glow * 24.0 + warm * 8.0
        base[..., 2] = self.ink[2] + glow * 29.0 + warm * 4.0
        base *= vignette[..., None]
        rgb = Image.fromarray(np.clip(base, 0.0, 255.0).astype(np.uint8), "RGB").convert("RGBA")

        layer = Image.new("RGBA", (hi_w, hi_h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(layer)
        cx = hi_w / 2.0
        cy = hi_h / 2.0
        u = scale * ss

        def circle(radius: float, outline: tuple[int, int, int, int], line_px: float) -> None:
            r = radius * u
            draw.ellipse(
                [cx - r, cy - r, cx + r, cy + r],
                outline=outline,
                width=max(1, int(round(line_px * u))),
            )

        # Restrained engraved astrolabe rings outside the chamber collar.
        circle(552.0, (46, 66, 68, 82), 1.6)
        circle(602.0, (78, 92, 84, 46), 1.1)
        circle(676.0, (52, 72, 74, 64), 1.5)
        circle(760.0, (58, 70, 62, 38), 1.1)
        circle(902.0, (42, 58, 62, 46), 1.4)

        # Broken arcs on the mid dial ring.
        for start in range(0, 360, 30):
            bbox_r = 676.0 * u
            draw.arc(
                [cx - bbox_r, cy - bbox_r, cx + bbox_r, cy + bbox_r],
                start=start + 4,
                end=start + 21,
                fill=(112, 92, 54, 74),
                width=max(1, int(round(2.0 * u))),
            )

        # Fine graduated outer ring (tick count varies by asset detail).
        for index in range(self.dial_ticks):
            angle = 2.0 * math.pi * index / float(self.dial_ticks)
            inner = 760.0 if index % 6 else 748.0
            outer = 770.0
            x0 = cx + inner * math.cos(angle) * u
            y0 = cy + inner * math.sin(angle) * u
            x1 = cx + outer * math.cos(angle) * u
            y1 = cy + outer * math.sin(angle) * u
            draw.line(
                [x0, y0, x1, y1],
                fill=(92, 96, 78, 56 if index % 6 else 104),
                width=max(1, int(round(1.2 * u))),
            )

        # Cardinal diamond nodes on the dial ring.
        for angle in (0.0, math.pi / 2, math.pi, 3 * math.pi / 2):
            px = cx + 902.0 * math.cos(angle) * u
            py = cy + 902.0 * math.sin(angle) * u
            s = 6.0 * u
            draw.polygon(
                [(px, py - s), (px + s, py), (px, py + s), (px - s, py)],
                fill=(102, 78, 42, 112),
                outline=(150, 118, 66, 120),
            )

        rgb = Image.alpha_composite(rgb, layer)
        return rgb.convert("RGB").resize((width, height), Image.Resampling.LANCZOS)

    def _build_chamber_overlay(self, width: int, scale: float) -> Image.Image:
        ss = 2
        top_logical = 400.0
        height_logical = 1120.0
        target_h = int(round(height_logical * scale))
        hi_w = width * ss
        hi_h = target_h * ss
        u = scale * ss
        cx = (width / 2.0) * ss
        cy = ((960.0 - top_logical) * scale * ss)
        overlay = Image.new("RGBA", (hi_w, hi_h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)

        def disc(radius: float, fill: tuple[int, int, int, int]) -> None:
            r = radius * u
            draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=fill)

        def outline_circle(radius: float, col: tuple[int, int, int, int], width_px: float) -> None:
            r = radius * u
            draw.ellipse(
                [cx - r, cy - r, cx + r, cy + r],
                outline=col,
                width=max(1, int(round(width_px * u))),
            )

        # Outer gunmetal support collar with beveled steps.
        disc(541.0, (3, 5, 8, 155))
        disc(536.5, (22, 26, 30, 255))
        disc(533.0, (46, 44, 40, 255))
        disc(529.0, (29, 32, 34, 255))
        disc(519.0, (22, 25, 28, 255))
        disc(499.0, (14, 17, 21, 255))
        disc(491.0, (52, 39, 22, 255))

        # Bronze bracket plates around the collar.
        for index in range(self.bracket_plates):
            angle_deg = index * (360.0 / float(self.bracket_plates)) - 90.0
            bbox_r = 529.0 * u
            draw.arc(
                [cx - bbox_r, cy - bbox_r, cx + bbox_r, cy + bbox_r],
                start=angle_deg - 8.5,
                end=angle_deg + 8.5,
                fill=(58, 47, 30, 255),
                width=max(1, int(round(30.0 * u))),
            )
            draw.arc(
                [cx - bbox_r, cy - bbox_r, cx + bbox_r, cy + bbox_r],
                start=angle_deg - 7.0,
                end=angle_deg + 7.0,
                fill=(128, 96, 48, 225),
                width=max(1, int(round(3.0 * u))),
            )

        # Brass rivet bosses on the collar.
        for index in range(self.rivet_count):
            angle = 2.0 * math.pi * index / float(self.rivet_count) + math.pi / float(self.rivet_count)
            px = cx + 515.0 * math.cos(angle) * u
            py = cy + 515.0 * math.sin(angle) * u
            r_outer = 5.2 * u
            r_inner = 3.4 * u
            draw.ellipse([px - r_outer, py - r_outer, px + r_outer, py + r_outer],
                         fill=(12, 14, 17, 255))
            draw.ellipse(
                [px - r_inner, py - r_inner, px + r_inner, py + r_inner],
                fill=_shift_rgb((168, 124, 57), self.bronze_tint) + (255,),
            )
            hl = 1.3 * u
            draw.ellipse(
                [px - 1.5 * u - hl, py - 1.6 * u - hl,
                 px - 1.5 * u + hl, py - 1.6 * u + hl],
                fill=(250, 224, 164, 210),
            )

        # Segmented warm bronze wall, slightly alternated for hand-built depth.
        disc(488.0, (36, 28, 17, 255))
        for index in range(self.wall_segment_count):
            seg = 360.0 / float(self.wall_segment_count)
            start = index * seg + 0.22
            end = (index + 1) * seg - 0.22
            if index % 5 == 0:
                color = _shift_rgb((164, 118, 52), self.bronze_tint)
            elif index % 2 == 0:
                color = _shift_rgb((152, 108, 47), self.bronze_tint)
            else:
                color = _shift_rgb((134, 93, 40), self.bronze_tint)
            bbox_r = 488.0 * u
            draw.arc(
                [cx - bbox_r, cy - bbox_r, cx + bbox_r, cy + bbox_r],
                start=start,
                end=end,
                fill=color + (255,),
                width=max(1, int(round(28.0 * u))),
            )

        # Cut the open chamber interior after painting the segmented wall.
        disc(460.0, (0, 0, 0, 0))

        # Inner lip bevel, teal enamel line, and top-left key highlight.
        outline_circle(464.0, (120, 82, 34, 230), 2.4)
        outline_circle(462.3, (247, 218, 154, 205), 1.7)
        outline_circle(460.6, (98, 216, 207, 220), 1.35)
        outline_circle(488.0, (28, 20, 11, 230), 2.6)
        outline_circle(533.0, (105, 102, 88, 160), 1.4)
        for start, end, col in (
            (178, 278, (255, 238, 196, 170)),
            (18, 152, (10, 10, 12, 150)),
        ):
            bbox_r = 465.0 * u
            draw.arc(
                [cx - bbox_r, cy - bbox_r, cx + bbox_r, cy + bbox_r],
                start=start,
                end=end,
                fill=col,
                width=max(1, int(round(2.0 * u))),
            )

        return overlay.resize((width, target_h), Image.Resampling.LANCZOS)

    def _build_blade_sprite(self, scale: float) -> Image.Image:
        half_px = int(math.ceil(470.0 * scale))
        target = half_px * 2
        ss = 2
        hi = target * ss
        unit = hi / 940.0

        def pt(x: float, y: float) -> tuple[float, float]:
            return (hi / 2.0 + x * unit, hi / 2.0 + y * unit)

        def scaled(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
            return [pt(x, y) for x, y in points]

        layer = Image.new("RGBA", (hi, hi), (0, 0, 0, 0))
        draw = ImageDraw.Draw(layer)

        # Restrained warm halo along the blade shaft (kept subtle so beads read).
        glow = max(0.0, min(2.0, self.blade_glow))
        for width, alpha in ((30.0, 16), (18.0, 24), (8.0, 30)):
            draw.line(
                [pt(72.0, 0.0), pt(448.0, 0.0)],
                fill=(255, 208, 140, min(255, int(round(alpha * glow)))),
                width=max(1, int(round(width * unit))),
            )

        # Ricasso and neck joining the guard to the central hub.
        draw.polygon(
            scaled([(18.0, -7.5), (78.0, -8.5), (78.0, 8.5), (18.0, 7.5)]),
            fill=(118, 86, 38, 255),
            outline=(34, 26, 16, 255),
        )
        draw.line(
            [pt(22.0, -3.0), pt(74.0, -3.4)],
            fill=(246, 214, 146, 200),
            width=max(1, int(round(2.4 * unit))),
        )

        # Orohaned crossguard quillons.
        guard = [
            (58.0, -37.0), (68.0, -31.0), (70.0, -12.0), (86.0, -8.0),
            (86.0, 8.0), (70.0, 12.0), (68.0, 31.0), (58.0, 37.0),
            (61.0, 15.0), (65.0, 6.0), (65.0, -6.0), (61.0, -15.0),
        ]
        draw.polygon(
            scaled(guard),
            fill=(208, 158, 78, 255),
            outline=(44, 32, 17, 255),
        )
        draw.line(
            [pt(68.0, -29.0), pt(69.0, -14.0)],
            fill=(255, 232, 182, 200),
            width=max(1, int(round(2.2 * unit))),
        )
        draw.line(
            [pt(68.0, 29.0), pt(69.0, 14.0)],
            fill=(92, 60, 24, 220),
            width=max(1, int(round(2.2 * unit))),
        )
        for gy in (-31.0, 31.0):
            gx, gyp = pt(63.0, gy)
            r = 5.2 * unit
            draw.ellipse([gx - r, gyp - r, gx + r, gyp + r],
                         fill=(42, 32, 19, 255), outline=(14, 12, 10, 255))
            ri = 3.6 * unit
            draw.ellipse([gx - ri, gyp - ri, gx + ri, gyp + ri], fill=(98, 216, 207, 255))
            rh = 1.25 * unit
            draw.ellipse([gx - 1.2 * unit - rh, gyp - 1.2 * unit - rh,
                          gx - 1.2 * unit + rh, gyp - 1.2 * unit + rh],
                         fill=(236, 255, 250, 235))

        # Main leaf-shaped ivory-enamel blade with beveled brass fuller.
        blade = [
            (78.0, -7.0), (130.0, -10.5), (248.0, -13.0), (374.0, -10.5),
            (426.0, -5.2), (462.0, 0.0), (426.0, 5.2), (374.0, 10.5),
            (248.0, 13.0), (130.0, 10.5), (78.0, 7.0),
        ]
        draw.polygon(
            scaled(blade),
            fill=(234, 224, 201, 255),
            outline=(37, 31, 22, 255),
        )
        # Lower bevel shadow strip.
        draw.polygon(
            scaled([
                (86.0, 3.5), (248.0, 6.2), (388.0, 4.8), (452.0, 0.8),
                (426.0, 5.2), (374.0, 10.5), (248.0, 13.0),
                (130.0, 10.5), (78.0, 7.0),
            ]),
            fill=(158, 128, 78, 210),
        )
        # Upper edge highlight line.
        draw.line(
            [pt(88.0, -7.2), pt(128.0, -10.0), pt(248.0, -12.4),
             pt(374.0, -9.8), pt(430.0, -4.4)],
            fill=(255, 252, 235, 235),
            width=max(1, int(round(2.4 * unit))),
        )
        # Brass fuller groove down the spine.
        draw.polygon(
            scaled([
                (104.0, -3.4), (386.0, -2.8), (420.0, 0.0),
                (386.0, 2.8), (104.0, 3.4),
            ]),
            fill=(186, 134, 53, 255),
            outline=(78, 51, 19, 235),
        )
        draw.line(
            [pt(108.0, -1.0), pt(384.0, -0.8)],
            fill=(255, 230, 168, 190),
            width=max(1, int(round(1.4 * unit))),
        )
        draw.line(
            [pt(108.0, 1.5), pt(384.0, 1.3)],
            fill=(62, 40, 14, 190),
            width=max(1, int(round(1.3 * unit))),
        )
        # Small teal inset near the tip keep the blade readable in motion.
        draw.polygon(
            scaled([(392.0, 0.0), (402.0, -3.1), (412.0, 0.0), (402.0, 3.1)]),
            fill=(98, 216, 207, 235),
            outline=(25, 47, 48, 235),
        )

        # Central hub / pommel jewel (within the 40 px inner sensor gap).
        hub = pt(0.0, 0.0)
        for radius, fill, outline in (
            (32.0, (30, 25, 18, 255), (8, 9, 11, 255)),
            (28.0, (148, 104, 45, 255), (48, 33, 16, 255)),
            (24.0, (22, 28, 34, 255), (95, 69, 32, 255)),
            (19.0, (196, 148, 70, 255), (43, 31, 16, 255)),
            (14.0, (17, 23, 29, 255), (86, 62, 30, 255)),
        ):
            r = radius * unit
            draw.ellipse([hub[0] - r, hub[1] - r, hub[0] + r, hub[1] + r],
                         fill=fill, outline=outline,
                         width=max(1, int(round(1.8 * unit))))
        for index in range(8):
            angle = 2.0 * math.pi * index / 8.0
            px = hub[0] + 25.2 * math.cos(angle) * unit
            py = hub[1] + 25.2 * math.sin(angle) * unit
            r = 1.9 * unit
            draw.ellipse([px - r, py - r, px + r, py + r], fill=(255, 232, 176, 190))
        jewel_r = 8.8 * unit
        draw.ellipse(
            [hub[0] - jewel_r, hub[1] - jewel_r, hub[0] + jewel_r, hub[1] + jewel_r],
            fill=self.blade_jewel + (255,),
            outline=(70, 24, 17, 255),
            width=max(1, int(round(1.8 * unit))),
        )
        spec_r = 2.6 * unit
        draw.ellipse(
            [hub[0] - 2.8 * unit - spec_r, hub[1] - 3.0 * unit - spec_r,
             hub[0] - 2.8 * unit + spec_r, hub[1] - 3.0 * unit + spec_r],
            fill=(255, 246, 222, 240),
        )

        return layer.resize((target, target), Image.Resampling.LANCZOS)

    def _make_orb_sprite(self, color: tuple[int, int, int], scale: float) -> Image.Image:
        logical_box = 48.0
        target = max(16, int(round(logical_box * scale)))
        ss = 4
        hi = target * ss
        coords = ((np.arange(hi, dtype=np.float32) + 0.5) / hi * logical_box - 24.0)
        xx, yy = np.meshgrid(coords, coords)
        # Normalize to collision radius 15 px.
        xn = xx / 15.0
        yn = yy / 15.0
        r = np.sqrt(xn * xn + yn * yn)
        base = np.array(color, dtype=np.float32) / 255.0
        white = np.array((1.0, 0.98, 0.93), dtype=np.float32)
        teal = np.array(self.accent, dtype=np.float32) / 255.0
        ink = np.array(self.ink, dtype=np.float32) / 255.0

        # Dark glass interior with upper-left key light and lower-right shadow.
        highlight_dist = np.sqrt((xn + 0.28) ** 2 + (yn + 0.36) ** 2)
        core_t = np.clip(1.0 - highlight_dist / 1.65, 0.0, 1.0) ** 1.25
        dark = base * 0.17 + 0.018
        bright = np.clip(base * 0.94 + 0.06, 0.0, 1.0)
        inside = dark[None, None, :] + (bright - dark)[None, None, :] * core_t[..., None]

        # Glassy inner facet crescent.
        facet = np.exp(-((xn * 0.85 + 0.10) ** 2 / 0.36 + (yn * 0.7 - 0.18) ** 2 / 0.10))
        inside += facet[..., None] * (base[None, None, :] * 0.22 + 0.04)

        # Crisp upper-left rim light, a faint teal lower-right reflection.
        rim_arc = _ease(0.76, 0.985, r) * np.clip(-0.62 * xn - 0.78 * yn, 0.0, 1.0) ** 1.2
        rim_color = base * 0.45 + white * 0.55
        inside += rim_arc[..., None] * rim_color[None, None, :] * 0.85
        low_rim = _ease(0.84, 0.995, r) * np.clip(0.62 * xn + 0.78 * yn, 0.0, 1.0) ** 2
        inside += low_rim[..., None] * teal[None, None, :] * 0.26

        # Edge caustic and dark outline keep beads separate in the dense pile.
        edge_darken = _ease(0.86, 1.0, r)
        inside *= (1.0 - 0.34 * edge_darken[..., None])
        edge_light = (
            _ease(0.885, 0.965, r)
            * (1.0 - _ease(0.975, 1.01, r))
            * np.clip(-0.55 * xn - 0.83 * yn, 0.0, 1.0)
        )
        inside += edge_light[..., None] * white[None, None, :] * 0.55

        # Primary specular pin and tiny secondary glint.
        spec = np.exp(-(((xn + 0.34) / 0.16) ** 2 + ((yn + 0.40) / 0.11) ** 2))
        inside += spec[..., None] * white[None, None, :] * 0.92
        spec2 = np.exp(-(((xn - 0.30) / 0.075) ** 2 + ((yn - 0.25) / 0.07) ** 2))
        inside += spec2[..., None] * white[None, None, :] * 0.34
        inside = np.clip(inside, 0.0, 1.0)

        body_alpha = 1.0 - _ease(0.985, 1.012, r)
        halo = 0.115 * max(0.0, min(2.0, self.orb_halo)) * np.exp(-(((r - 0.96) / 0.42) ** 2))
        halo *= 1.0 - _ease(1.32, 1.60, r)
        halo_color = base * 0.65 + ink * 0.35

        alpha = body_alpha + (1.0 - body_alpha) * halo
        premul = (
            inside * body_alpha[..., None]
            + halo_color[None, None, :] * ((1.0 - body_alpha) * halo)[..., None]
        )
        rgb = np.where(alpha[..., None] > 1e-5, premul / np.maximum(alpha[..., None], 1e-5), halo_color[None, None, :])
        rgba = np.zeros((hi, hi, 4), dtype=np.float32)
        rgba[..., :3] = np.clip(rgb, 0.0, 1.0) * 255.0
        rgba[..., 3] = np.clip(alpha, 0.0, 1.0) * 255.0
        sprite = Image.fromarray(np.round(rgba).astype(np.uint8), "RGBA")
        return sprite.resize((target, target), Image.Resampling.LANCZOS)

    def _build_shard_sprites(self, scale: float) -> list[Image.Image]:
        logical_box = 40.0
        target = max(16, int(round(logical_box * scale)))
        ss = 4
        hi = target * ss
        unit = hi / logical_box
        sprites: list[Image.Image] = []
        variants = [
            ([(-12, -8), (-2, -10), (10, -7), (12, 1), (6, 9), (-4, 10), (-11, 4)],
             (186, 134, 54), (244, 210, 142), True),
            ([(-11, -7), (0, -10), (11, -6), (12, 3), (4, 10), (-7, 8), (-12, 1)],
             (154, 108, 44), (236, 202, 130), False),
            ([(-12, -5), (-3, -10), (9, -8), (12, 0), (8, 9), (-2, 10), (-10, 5)],
             (170, 120, 48), (250, 222, 154), True),
            ([(-10, -9), (1, -10), (10, -5), (11, 4), (5, 9), (-5, 9), (-12, 3)],
             (142, 98, 39), (232, 194, 118), False),
        ]

        def pt(x: float, y: float) -> tuple[float, float]:
            return (hi / 2.0 + x * unit, hi / 2.0 + y * unit)

        for points, face, edge, has_teal in variants:
            layer = Image.new("RGBA", (hi, hi), (0, 0, 0, 0))
            draw = ImageDraw.Draw(layer)
            poly = [pt(x, y) for x, y in points]
            draw.polygon(poly, fill=(*face, 255), outline=(32, 22, 12, 255))
            # Beveled facet across the shard face.
            draw.polygon(
                [pt(points[0][0] * 0.55, points[0][1] * 0.55),
                 pt(points[1][0] * 0.55, points[1][1] * 0.55),
                 pt(points[2][0] * 0.55, points[2][1] * 0.55),
                 pt(0.0, 0.0)],
                fill=tuple(min(255, c + 22) for c in face) + (220,),
            )
            # Bright upper bevel edge.
            draw.line(
                [pt(points[0][0], points[0][1]), pt(points[1][0], points[1][1]),
                 pt(points[2][0], points[2][1])],
                fill=(*edge, 235),
                width=max(1, int(round(1.5 * unit))),
            )
            # Dark fracture shadow on lower edge.
            draw.line(
                [pt(points[4][0], points[4][1]), pt(points[5][0], points[5][1])],
                fill=(32, 21, 10, 220),
                width=max(1, int(round(1.6 * unit))),
            )
            if has_teal:
                draw.line(
                    [pt(points[5][0] * 0.9, points[5][1] * 0.9),
                     pt(points[6][0] * 0.9, points[6][1] * 0.9)],
                    fill=(98, 216, 207, 230),
                    width=max(1, int(round(2.0 * unit))),
                )
            sprites.append(layer.resize((target, target), Image.Resampling.LANCZOS))
        return sprites

    def _build_shock_sprite(self) -> Image.Image:
        size = 512
        coords = (np.arange(size, dtype=np.float32) + 0.5) / size * 2.0 - 1.0
        xx, yy = np.meshgrid(coords, coords)
        r = np.sqrt(xx * xx + yy * yy)
        ring = np.exp(-(((r - 0.78) / 0.032) ** 2))
        inner = np.exp(-(((r - 0.76) / 0.012) ** 2))
        haze = np.exp(-(((r - 0.58) / 0.20) ** 2)) * 0.07
        alpha = np.clip(ring * 0.74 + inner * 0.22 + haze, 0.0, 1.0)
        rgba = np.zeros((size, size, 4), dtype=np.float32)
        rgba[..., 0] = np.minimum(255.0, float(self.shock_color[0]))
        rgba[..., 1] = np.minimum(255.0, float(self.shock_color[1]) + 70.0 * np.clip(inner + ring * 0.4, 0.0, 1.0))
        rgba[..., 2] = np.minimum(255.0, float(self.shock_color[2]) + 95.0 * np.clip(inner, 0.0, 1.0))
        rgba[..., 3] = alpha * 255.0
        return Image.fromarray(np.round(rgba).astype(np.uint8), "RGBA")

    def _build_shard_states(self) -> list[dict[str, float]]:
        if self.burst_event is None:
            return []
        seed = int(self.meta.get("seed", 0))
        origin_step = int(self.burst_step or 0)
        sx = 540.0
        sy = 1110.0
        states: list[dict[str, float]] = []
        for index in range(self.shard_count):
            angle = 2.0 * math.pi * index / float(self.shard_count)
            x = 540.0 + 474.0 * math.cos(angle)
            y = 960.0 + 474.0 * math.sin(angle)
            dx, dy = x - sx, y - sy
            dist = math.hypot(dx, dy) or 1.0
            ux, uy = dx / dist, dy / dist
            rng = random.Random(seed * 1000003 + origin_step * 97 + index * 7919)
            speed = rng.uniform(470.0, 1180.0)
            sideways = rng.uniform(-150.0, 150.0)
            vx = ux * speed - uy * sideways
            vy = uy * speed + ux * sideways
            states.append({
                "x": x,
                "y": y,
                "vx": vx,
                "vy": vy,
                "spin": rng.uniform(-8.0, 8.0),
                "base_angle": angle + math.pi / 2.0 + rng.uniform(-0.7, 0.7),
                "variant": index % 4,
            })
        return states

    # ------------------------------------------------------------------
    # Frame composition
    # ------------------------------------------------------------------
    def _is_bursted(self, frame: dict[str, Any]) -> bool:
        if self.burst_event is None or self.burst_time is None:
            return False
        return float(frame["time_s"]) >= self.burst_time - 1e-9

    def _draw_burst_effects(self, image: Image.Image, elapsed: float) -> None:
        scale = self.scale
        if elapsed < 0.0:
            return
        # Expanding coral shock ring from the burst event only.
        if elapsed <= 1.15:
            radius = 430.0 + 720.0 * elapsed
            opacity = max(0.0, 1.0 - elapsed / 1.15) ** 1.35
            target = max(8, int(round(radius * 2.0 * scale)))
            ring = self.shock_sprite.resize((target, target), Image.Resampling.BICUBIC)
            if opacity < 0.999:
                alpha = ring.getchannel("A").point(lambda value: int(value * opacity))
                ring.putalpha(alpha)
            cx = int(round(540.0 * scale))
            cy = int(round(960.0 * scale))
            image.paste(ring, (cx - target // 2, cy - target // 2), ring)

        # Shards are a visual-only consequence of the burst event at elapsed=0.
        if elapsed <= 2.6:
            gravity = 520.0
            for state in self.shard_states:
                x = state["x"] + state["vx"] * elapsed
                y = state["y"] + state["vy"] * elapsed + 0.5 * gravity * elapsed * elapsed
                px = x * scale
                py = y * scale
                margin = 40.0 * scale
                if px < -margin or px > self.pixel_width + margin or py < -margin or py > self.pixel_height + margin:
                    continue
                sprite = self.shard_sprites[int(state["variant"])]
                degrees = math.degrees(
                    -(state["base_angle"] + state["spin"] * elapsed)
                )
                rotated = sprite.rotate(degrees, resample=Image.Resampling.BICUBIC, expand=False)
                image.paste(
                    rotated,
                    (int(round(px - rotated.width / 2.0)), int(round(py - rotated.height / 2.0))),
                    rotated,
                )

    def draw_frame(self, image: Image.Image, frame: dict[str, Any]) -> None:
        width, height = image.size
        self._ensure_prepared(width, height)
        scale = self.scale
        image.paste(self.background, (0, 0))
        bursted = self._is_bursted(frame)

        if bursted and self.burst_time is not None:
            elapsed = max(0.0, float(frame["time_s"]) - self.burst_time)
            self._draw_burst_effects(image, elapsed)
        else:
            image.paste(self.chamber_overlay, (0, self.chamber_top_px), self.chamber_overlay)

        if not bursted:
            blade_angle = frame.get("blade_angle")
            if blade_angle is not None:
                degrees = -math.degrees(float(blade_angle))
                rotated = self.blade_sprite.rotate(
                    degrees,
                    resample=Image.Resampling.BICUBIC,
                    expand=False,
                )
                cx = int(round(540.0 * scale))
                cy = int(round(960.0 * scale))
                image.paste(
                    rotated,
                    (cx - rotated.width // 2, cy - rotated.height // 2),
                    rotated,
                )

        for entity in frame["entities"]:
            generation = int(entity.get("generation", 0))
            sprite = self.orb_sprites[generation % len(self.orb_sprites)]
            px = float(entity["x"]) * scale
            py = float(entity["y"]) * scale
            left = int(round(px - sprite.width / 2.0))
            top = int(round(py - sprite.height / 2.0))
            image.paste(sprite, (left, top), sprite)
