"""The Astrolabe Reliquary — simple pitch-black theme (v1.2).

Research-led simplification: solid pitch-black field (spec background is
honoured as a flat fill, so a black spec gives pure #000000 corners), one
huge chamber, a plain ivory/white long sword on a brass centre pivot with
brass accents only, and glossy stage-colour balls whose hue is a
deterministic spectrum function of generation.  No starfield, nebula,
glow, trails, ambient particles or text.

Consumes baked frame data only: never advances physics or invents events.
Geometry is unchanged — chamber inner radius 460 px centred on (540, 960),
sensor blade axis 40->462 px, ball body radius as baked (15 px nominal).
Burst removes chamber and sword; brass shards fly out while the baked
balls spill.  Split feedback is one thin ring, only from baked split
events.
"""
from __future__ import annotations

import bisect
import colorsys
import math
import random
from typing import Any

import numpy as np
from PIL import Image, ImageDraw

INK = (0, 0, 0)
IVORY = (250, 248, 240)
IVORY_SHADE = (213, 207, 191)
BRASS = (186, 140, 66)
BRASS_LIGHT = (232, 196, 128)
BRASS_DARK = (110, 80, 36)
CENTER = (540.0, 960.0)
CHAMBER_R = 460.0

# Kept for spec compatibility (validation / batch mutations).  Decorative
# knobs from the richer v1.1 look are accepted but intentionally ignored:
# this theme has no stars, nebula, glow, halo, trails or ambient motes.
ASSET_DETAIL_DEFAULTS: dict[str, Any] = {
    "rivet_count": 0,
    "bracket_plates": 0,
    "dial_ticks": 0,
    "wall_segment_count": 160,
    "shard_count": 96,
    "blade_jewel_color": "#BA8C42",
    "shock_color": "#BA8C42",
    "blade_glow": 0.0,
    "orb_halo": 0.0,
    "bronze_tint": 0.0,
    "star_count": 0,
    "spark_count": 0,
    "ambient_count": 0,
    "trail_strength": 0.0,
    "nebula_strength": 0.0,
}


def generation_color(generation: int) -> tuple[int, int, int]:
    """Deterministic stage colour: hue steps 30 degrees per generation.

    Generation 0 is red, then orange, yellow, green, cyan, blue, violet,
    magenta and back around the spectrum every 12 generations.  Same
    generation always gives the same colour; no randomness, no palette
    dependence.
    """
    hue = ((int(generation) % 12) * 30.0) / 360.0
    r, g, b = colorsys.hsv_to_rgb(hue, 0.78, 1.0)
    return (round(r * 255), round(g * 255), round(b * 255))


GEN_COLORS = tuple(generation_color(i) for i in range(12))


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


def _shade(rgb: tuple[int, int, int], factor: float) -> tuple[int, int, int]:
    return tuple(max(0, min(255, int(round(c * factor)))) for c in rgb)  # type: ignore[return-value]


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


class Theme:
    """Pitch-black chamber, plain ivory sword, brass accents only."""

    def __init__(self, spec: dict[str, Any], meta: dict[str, Any],
                 events: list[dict[str, Any]]) -> None:
        self.spec = spec if isinstance(spec, dict) else {}
        self.meta = meta if isinstance(meta, dict) else {}
        self.events = events or []
        self.burst_event = next(
            (e for e in self.events if e.get("type") == "burst"), None)
        self.burst_time = (None if self.burst_event is None
                           else float(self.burst_event["time_s"]))
        self.burst_step = (None if self.burst_event is None
                           else int(self.burst_event.get("step_index", 0)))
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

        # Flat solid background.  Default pitch black; a black spec stays
        # pure #000000 everywhere outside the chamber ring.
        self.ink = _parse_hex(self.spec.get("background"), INK)
        self.gen_colors = GEN_COLORS
        self.accent = BRASS
        visual = self.spec.get("visual_design") \
            if isinstance(self.spec.get("visual_design"), dict) else {}
        raw_detail = visual.get("asset_detail") \
            if isinstance(visual.get("asset_detail"), dict) else {}
        detail = dict(ASSET_DETAIL_DEFAULTS)
        detail.update(raw_detail)
        self.detail = detail
        self.wall_segment_count = _count(detail, "wall_segment_count", 8, 720)
        self.shard_count = _count(detail, "shard_count", 0, 240)
        self.bronze_tint = _float(detail, "bronze_tint", -0.3, 0.3)
        self._prepared_key: tuple[int, int] | None = None
        self._prepared = False
        self._orb_cache: dict[tuple[int, int], Image.Image] = {}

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
        self.background = Image.new("RGB", (width, height), self.ink)
        self.chamber_top_px = int(round(460.0 * scale))
        self.chamber_overlay = self._build_chamber_overlay(width, scale)
        self.blade_sprite = self._build_blade_sprite(scale)
        self._prepare_mover_crop(self.blade_sprite, scale, 84.0, 70.0)
        self.orb_sprites = [self._make_orb_sprite(c, scale, 15.0)
                            for c in self.gen_colors]
        self._orb_cache = {}
        self.shard_sprites = self._build_shard_sprites(scale)
        self.shock_sprite = self._build_shock_sprite()
        self.shard_states = self._build_shard_states()
        self._prepared_key = key
        self._prepared = True

    def _brass(self, factor: float = 1.0) -> tuple[int, int, int]:
        return _shade(BRASS, factor * (1.0 + self.bronze_tint))

    def _build_chamber_overlay(self, width: int, scale: float) -> Image.Image:
        """Thin segmented brass ring; interior stays solid background."""
        ss = 2
        top_logical, height_logical = 460.0, 1000.0
        target_h = int(round(height_logical * scale))
        u = scale * ss
        cx = width / 2.0 * ss
        cy = (960.0 - top_logical) * scale * ss
        overlay = Image.new("RGBA", (width * ss, target_h * ss), (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)

        def disc(rad: float, fill) -> None:
            r = rad * u
            draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=fill)

        def ring(rad: float, col, width_px: float) -> None:
            r = rad * u
            draw.ellipse([cx - r, cy - r, cx + r, cy + r], outline=col,
                         width=max(1, int(round(width_px * u))))

        def arc(rad: float, start: float, end: float, col, width_px: float) -> None:
            r = rad * u
            draw.arc([cx - r, cy - r, cx + r, cy + r], start=start, end=end,
                     fill=col, width=max(1, int(round(width_px * u))))

        # Solid interior disc (same flat colour as the background).
        disc(CHAMBER_R, (*self.ink, 255))
        # Segmented brass wall, segments aligned to the physics wall,
        # gently lit from the upper-left.  Inner edge is exactly r=460.
        ring(474.0, (*_shade(BRASS_DARK, 1.0 + self.bronze_tint), 255), 28.0)
        for index in range(self.wall_segment_count):
            seg = 360.0 / self.wall_segment_count
            start, end = index * seg + 0.18, (index + 1) * seg - 0.18
            mid = math.radians((start + end) / 2.0)
            light = 0.86 + 0.22 * max(0.0, math.cos(mid + 2.35))
            arc(474.0, start, end, (*self._brass(light), 255), 26.0)
        ring(461.2, (*IVORY, 255), 2.4)          # ivory inner lip
        ring(487.0, (*_shade(BRASS_DARK, 0.8), 255), 2.0)  # outer edge
        arc(474.0, 150, 285, (*BRASS_LIGHT, 120), 3.0)     # key-light sheen
        return overlay.resize((width, target_h), Image.Resampling.LANCZOS)

    def _build_blade_sprite(self, scale: float) -> Image.Image:
        """Plain ivory long sword; brass guard, grip and centre pivot."""
        half_px = int(math.ceil(470.0 * scale))
        target = half_px * 2
        ss = 2
        hi = target * ss
        unit = hi / 940.0

        def pt(x: float, y: float) -> tuple[float, float]:
            return (hi / 2.0 + x * unit, hi / 2.0 + y * unit)

        def scaled(points):
            return [pt(x, y) for x, y in points]

        layer = Image.new("RGBA", (hi, hi), (0, 0, 0, 0))
        draw = ImageDraw.Draw(layer)
        brass = self._brass()
        brass_dark = _shade(BRASS_DARK, 1.0 + self.bronze_tint)

        # Grip through the pivot, small brass pommel opposite the blade.
        draw.polygon(scaled([(-30, -8), (40, -8), (40, 8), (-30, 8)]),
                     fill=(*brass_dark, 255), outline=(40, 30, 14, 255))
        for x in (-18, -4, 12, 26):
            draw.line([pt(x, -8), pt(x, 8)], fill=(*brass, 255),
                      width=max(1, int(round(3.0 * unit))))
        px, py = pt(-38, 0)
        r = 11.0 * unit
        draw.ellipse([px - r, py - r, px + r, py + r], fill=(*brass, 255),
                     outline=(40, 30, 14, 255),
                     width=max(1, int(round(1.6 * unit))))

        # Plain ivory blade: axis and tip (x=462) match the sensor.
        blade = [(48, -13), (300, -11), (410, -6), (462, 0),
                 (410, 6), (300, 11), (48, 13)]
        draw.polygon(scaled(blade), fill=(*IVORY, 255),
                     outline=(96, 90, 74, 255))
        draw.polygon(scaled([(48, 0), (300, 1.5), (410, 1.0), (462, 0),
                             (410, 6), (300, 11), (48, 13)]),
                     fill=(*IVORY_SHADE, 255))
        draw.line([pt(52, -1.0), pt(408, -0.6), pt(458, 0)],
                  fill=(255, 255, 255, 255),
                  width=max(1, int(round(2.0 * unit))))

        # Brass crossguard.
        guard = [(45, -54), (53, -43), (53, 43), (45, 54),
                 (37, 43), (37, -43)]
        draw.polygon(scaled(guard), fill=(*brass, 255),
                     outline=(40, 30, 14, 255))
        draw.line([pt(45, -48), pt(45, 48)], fill=(*BRASS_LIGHT, 220),
                  width=max(1, int(round(2.4 * unit))))

        # Centre pivot: brass ring, black seat, brass hub, ivory pin.
        hub = pt(0, 0)
        for rad, fill, outline in ((25, brass, (40, 30, 14)),
                                   (17, self.ink, brass_dark),
                                   (9.5, brass, (40, 30, 14))):
            r = rad * unit
            draw.ellipse([hub[0] - r, hub[1] - r, hub[0] + r, hub[1] + r],
                         fill=(*fill, 255), outline=(*outline, 255),
                         width=max(1, int(round(1.8 * unit))))
        r = 3.0 * unit
        draw.ellipse([hub[0] - r, hub[1] - r, hub[0] + r, hub[1] + r],
                     fill=(*IVORY, 255))
        return layer.resize((target, target), Image.Resampling.LANCZOS)

    def _make_orb_sprite(self, color: tuple[int, int, int], scale: float,
                         radius: float) -> Image.Image:
        """Glossy sphere: smooth shading, one subtle specular, no halo."""
        logical_box = (radius + 3.0) * 2.0
        target = max(12, int(round(logical_box * scale)))
        ss = 4
        hi = target * ss
        coords = ((np.arange(hi, dtype=np.float32) + 0.5) / hi * logical_box
                  - logical_box / 2.0) / radius
        xx, yy = np.meshgrid(coords, coords)
        r2 = xx ** 2 + yy ** 2
        r = np.sqrt(r2)
        base = np.array(color, dtype=np.float32) / 255.0
        # Sphere normal dotted with an upper-left key light.
        nz = np.sqrt(np.clip(1.0 - r2, 0.0, 1.0))
        diffuse = np.clip(-0.42 * xx - 0.52 * yy + 0.74 * nz, 0.0, 1.0)
        rgb = base[None, None, :] * (0.34 + 0.78 * diffuse[..., None])
        # Subtle specular pin, upper-left.
        spec = np.exp(-(((xx + 0.36) / 0.16) ** 2 + ((yy + 0.42) / 0.11) ** 2))
        rgb += spec[..., None] * 0.55
        # Slight dark rim so packed balls stay separate.
        rgb *= (1.0 - 0.22 * np.clip((r - 0.86) / 0.14, 0.0, 1.0) ** 2)[..., None]
        alpha = np.clip((1.0 - r) * radius * ss / 2.0 + 0.5, 0.0, 1.0)
        rgba = np.zeros((hi, hi, 4), dtype=np.float32)
        rgba[..., :3] = np.clip(rgb, 0, 1) * 255
        rgba[..., 3] = alpha * 255
        sprite = Image.fromarray(np.round(rgba).astype(np.uint8), "RGBA")
        return sprite.resize((target, target), Image.Resampling.LANCZOS)

    def _orb_sprite(self, generation: int, radius: float) -> Image.Image:
        gen = int(generation) % len(self.gen_colors)
        if abs(radius - 15.0) < 0.6:
            return self.orb_sprites[gen]
        key = (gen, int(round(radius * 2)))
        if key not in self._orb_cache:
            self._orb_cache[key] = self._make_orb_sprite(
                self.gen_colors[gen], self.scale, radius)
        return self._orb_cache[key]

    def _prepare_mover_crop(self, sprite: Image.Image, scale: float,
                            back: float, half_height: float) -> None:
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
        """Plain brass/ivory wall shards, no glow silhouette."""
        logical_box = 44.0
        target = max(16, int(round(logical_box * scale)))
        ss = 4
        hi = target * ss
        unit = hi / logical_box
        variants = [
            ([(-16, -7), (14, -9), (17, 3), (-10, 9)], self._brass(1.0)),
            ([(-15, -9), (12, -6), (16, 6), (-8, 10)], self._brass(0.82)),
            ([(-16, -5), (15, -8), (12, 8), (-12, 7)], IVORY_SHADE),
            ([(-14, -10), (13, -7), (17, 4), (-9, 9)], self._brass(1.14)),
        ]
        sprites = []
        for points, face in variants:
            layer = Image.new("RGBA", (hi, hi), (0, 0, 0, 0))
            draw = ImageDraw.Draw(layer)

            def pt(x, y):
                return (hi / 2 + x * unit, hi / 2 + y * unit)

            draw.polygon([pt(x, y) for x, y in points],
                         fill=(*face, 255), outline=(36, 28, 16, 255))
            draw.line([pt(*points[0]), pt(*points[1])],
                      fill=(*BRASS_LIGHT, 255),
                      width=max(1, int(round(2.0 * unit))))
            sprites.append(layer.resize((target, target),
                                        Image.Resampling.LANCZOS))
        return sprites

    def _build_shock_sprite(self) -> Image.Image:
        """One thin brass ring, no haze."""
        size = 512
        coords = (np.arange(size, dtype=np.float32) + 0.5) / size * 2 - 1
        xx, yy = np.meshgrid(coords, coords)
        r = np.sqrt(xx ** 2 + yy ** 2)
        alpha = np.exp(-(((r - 0.82) / 0.012) ** 2)) * 0.9
        rgba = np.zeros((size, size, 4), dtype=np.float32)
        rgba[..., 0], rgba[..., 1], rgba[..., 2] = BRASS_LIGHT
        rgba[..., 3] = np.clip(alpha, 0, 1) * 255
        return Image.fromarray(np.round(rgba).astype(np.uint8), "RGBA")

    def _build_shard_states(self) -> list[dict[str, float]]:
        if self.burst_event is None:
            return []
        seed = int(self.meta.get("seed", 0) or 0)
        origin_step = int(self.burst_step or 0)
        sx, sy = 540.0, 1110.0
        states = []
        for index in range(self.shard_count):
            angle = 2 * math.pi * index / max(1, self.shard_count)
            x, y = 540 + 474 * math.cos(angle), 960 + 474 * math.sin(angle)
            dx, dy = x - sx, y - sy
            dist = math.hypot(dx, dy) or 1.0
            ux, uy = dx / dist, dy / dist
            rng = random.Random(seed * 1000003 + origin_step * 97 + index * 7919)
            speed = rng.uniform(420, 980)
            sideways = rng.uniform(-110, 110)
            states.append({
                "x": x, "y": y,
                "vx": ux * speed - uy * sideways,
                "vy": uy * speed + ux * sideways,
                "spin": rng.uniform(-6, 6),
                "base_angle": angle + math.pi / 2 + rng.uniform(-0.5, 0.5),
                "variant": index % 4,
            })
        return states

    # ------------------------------------------------------------------
    # Frame composition
    # ------------------------------------------------------------------
    def _is_bursted(self, frame: dict[str, Any]) -> bool:
        if self.burst_time is None:
            return frame.get("state") == "post_burst"
        return float(frame.get("time_s", 0.0)) >= self.burst_time - 1e-9

    def _draw_burst_effects(self, image: Image.Image, elapsed: float) -> None:
        """Thin shock ring + brass shards; balls spill from the bake."""
        if elapsed < 0 or elapsed > 2.4:
            return
        scale = self.scale
        cx, cy = 540.0 * scale, 960.0 * scale
        if elapsed <= 1.1:
            radius = 460.0 + 620.0 * elapsed
            target = max(8, int(round(radius * 2 / 0.82 * scale)))
            ring = self.shock_sprite.resize((target, target),
                                            Image.Resampling.BICUBIC)
            opacity = (1.0 - elapsed / 1.1) ** 1.3
            ring.putalpha(ring.getchannel("A").point(
                lambda v: int(v * opacity)))
            image.paste(ring, (int(cx - target / 2), int(cy - target / 2)),
                        ring)
        fade = 1.0 if elapsed <= 1.3 else max(0.0, 1.0 - (elapsed - 1.3) / 1.1)
        if fade <= 0:
            return
        overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
        for state in self.shard_states:
            x = state["x"] + state["vx"] * elapsed
            y = state["y"] + state["vy"] * elapsed + 240 * elapsed * elapsed
            px, py = x * scale, y * scale
            margin = 60 * scale
            if not (-margin <= px <= self.pixel_width + margin
                    and -margin <= py <= self.pixel_height + margin):
                continue
            sprite = self.shard_sprites[int(state["variant"])]
            if fade < 1.0:
                sprite = sprite.copy()
                sprite.putalpha(sprite.getchannel("A").point(
                    lambda v: int(v * fade)))
            degrees = -math.degrees(state["base_angle"]
                                    + state["spin"] * elapsed)
            rotated = sprite.rotate(degrees,
                                    resample=Image.Resampling.BICUBIC)
            overlay.alpha_composite(
                rotated, (int(round(px - rotated.width / 2)),
                          int(round(py - rotated.height / 2))))
        image.paste(overlay, (0, 0), overlay)

    def _draw_split_rings(self, image: Image.Image,
                          frame: dict[str, Any]) -> None:
        """One thin ivory ring per recent baked split; nothing invented."""
        if not self.split_events:
            return
        scale = self.scale
        time_s = float(frame.get("time_s", 0.0))
        lo = bisect.bisect_left(self._split_times, time_s - 0.30)
        hi = bisect.bisect_right(self._split_times, time_s)
        recent = self.split_events[lo:hi][-16:]
        if not recent:
            return
        overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)
        for when, x, y in recent:
            progress = (time_s - when) / 0.30
            rad = (18 + 42 * progress) * scale
            alpha = int(170 * (1 - progress))
            draw.ellipse([x * scale - rad, y * scale - rad,
                          x * scale + rad, y * scale + rad],
                         outline=(*IVORY, alpha),
                         width=max(1, int(round(2.4 * (1 - progress) * scale))))
        image.paste(overlay, (0, 0), overlay)

    def draw_frame(self, image: Image.Image, frame: dict[str, Any]) -> None:
        width, height = image.size
        self._ensure_prepared(width, height)
        scale = self.scale
        image.paste(self.background, (0, 0))
        bursted = self._is_bursted(frame)
        entities = frame.get("entities", []) or []

        if not bursted:
            image.paste(self.chamber_overlay, (0, self.chamber_top_px),
                        self.chamber_overlay)
            if frame.get("blade_angle") is not None:
                self._paste_mover(image, float(frame["blade_angle"]), scale)
                # Second opposing sword (zero-g artefact_count 2):
                # baked movers carry blade_2; fall back to spec count.
                movers = frame.get("movers") or []
                second = next((m for m in movers if m.get("id") == "blade_2"), None)
                artefact_count = ((self.spec.get("simulation") or {})
                                  .get("mover") or {}).get("artefact_count", 1)
                if second is not None:
                    self._paste_mover(image, float(second["angle"]), scale)
                elif artefact_count == 2:
                    self._paste_mover(image, float(frame["blade_angle"]) + math.pi, scale)
            self._draw_split_rings(image, frame)

        for entity in entities:
            sprite = self._orb_sprite(int(entity.get("generation", 0)),
                                      float(entity.get("radius", 15.0) or 15.0))
            px, py = float(entity["x"]) * scale, float(entity["y"]) * scale
            image.paste(sprite, (int(round(px - sprite.width / 2)),
                                 int(round(py - sprite.height / 2))), sprite)

        if bursted and self.burst_time is not None:
            elapsed = max(0.0, float(frame.get("time_s", 0.0)) - self.burst_time)
            self._draw_burst_effects(image, elapsed)
