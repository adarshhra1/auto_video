"""Shared drawing helpers for the Satisfying Simulation Engine.

All layout is written in logical 1080x1920 coordinates. Preview renders draw at
720x1280 (scale 2/3); physics and timing never change between preview and final.
"""
from __future__ import annotations

from typing import Iterable, Sequence

from PIL import Image, ImageDraw, ImageFont

LOGICAL_W = 1080
LOGICAL_H = 1920
SAFE_X0, SAFE_X1 = 65, 1015
SAFE_Y0, SAFE_Y1 = 285, 1250


def parse_color(value: str) -> tuple[int, int, int]:
    value = value.strip().lstrip("#")
    if len(value) == 3:
        value = "".join(ch * 2 for ch in value)
    if len(value) != 6:
        raise ValueError(f"Unsupported colour value: {value!r}")
    return tuple(int(value[i : i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]


def mix(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    t = max(0.0, min(1.0, t))
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(3))  # type: ignore[return-value]


class Canvas:
    def __init__(self, background: str, scale: float = 1.0) -> None:
        self.scale = scale
        self.out_w = int(round(LOGICAL_W * scale))
        self.out_h = int(round(LOGICAL_H * scale))
        self.background = parse_color(background)
        self.image = Image.new("RGB", (self.out_w, self.out_h), self.background)
        self.draw = ImageDraw.Draw(self.image, "RGBA")
        self._fonts: dict[int, ImageFont.FreeTypeFont] = {}

    def px(self, value: float) -> int:
        return int(round(value * self.scale))

    def font(self, logical_size: int) -> ImageFont.FreeTypeFont:
        size = max(8, self.px(logical_size))
        if size not in self._fonts:
            self._fonts[size] = ImageFont.load_default(size=size)
        return self._fonts[size]

    def circle(self, x: float, y: float, r: float, fill=None, outline=None, width: float = 1) -> None:
        x0, y0 = self.px(x - r), self.px(y - r)
        x1, y1 = self.px(x + r), self.px(y + r)
        self.draw.ellipse((x0, y0, x1, y1), fill=fill, outline=outline, width=max(1, self.px(width)))

    def ellipse(self, x: float, y: float, rx: float, ry: float, fill=None, outline=None, width: float = 1) -> None:
        self.draw.ellipse(
            (self.px(x - rx), self.px(y - ry), self.px(x + rx), self.px(y + ry)),
            fill=fill,
            outline=outline,
            width=max(1, self.px(width)),
        )

    def arc(self, x: float, y: float, r: float, start: float, end: float, fill, width: float = 1) -> None:
        self.draw.arc(
            (self.px(x - r), self.px(y - r), self.px(x + r), self.px(y + r)),
            start=start,
            end=end,
            fill=fill,
            width=max(1, self.px(width)),
        )

    def line(self, points: Sequence[tuple[float, float]], fill, width: float = 1) -> None:
        pts = [(self.px(x), self.px(y)) for x, y in points]
        self.draw.line(pts, fill=fill, width=max(1, self.px(width)), joint="curve")

    def polygon(self, points: Iterable[tuple[float, float]], fill=None, outline=None, width: float = 1) -> None:
        pts = [(self.px(x), self.px(y)) for x, y in points]
        self.draw.polygon(pts, fill=fill, outline=outline, width=max(1, self.px(width)))

    def rect(self, x0: float, y0: float, x1: float, y1: float, fill=None, outline=None, width: float = 1) -> None:
        self.draw.rectangle(
            (self.px(x0), self.px(y0), self.px(x1), self.px(y1)),
            fill=fill,
            outline=outline,
            width=max(1, self.px(width)),
        )

    def rounded_rect(
        self, x0: float, y0: float, x1: float, y1: float, radius: float, fill=None, outline=None, width: float = 1
    ) -> None:
        self.draw.rounded_rectangle(
            (self.px(x0), self.px(y0), self.px(x1), self.px(y1)),
            radius=self.px(radius),
            fill=fill,
            outline=outline,
            width=max(1, self.px(width)),
        )

    def text(
        self,
        x: float,
        y: float,
        text: str,
        size: int,
        fill,
        anchor: str = "mm",
        stroke_width: float = 0,
        stroke_fill=None,
        max_width: float | None = None,
    ) -> None:
        font_size = size
        font = self.font(font_size)
        if max_width is not None:
            while font_size > 18 and self.draw.textlength(text, font=font) > self.px(max_width):
                font_size -= 2
                font = self.font(font_size)
        self.draw.text(
            (self.px(x), self.px(y)),
            text,
            font=font,
            fill=fill,
            anchor=anchor,
            stroke_width=self.px(stroke_width) if stroke_width else 0,
            stroke_fill=stroke_fill,
        )

    def blend_to(self, other: Image.Image, alpha: float) -> None:
        alpha = max(0.0, min(1.0, alpha))
        if alpha <= 0:
            return
        self.image = Image.blend(self.image.convert("RGB"), other.convert("RGB"), alpha)
        self.draw = ImageDraw.Draw(self.image, "RGBA")

    def rgb_bytes(self) -> bytes:
        return self.image.convert("RGB").tobytes()

    def snapshot(self) -> Image.Image:
        return self.image.convert("RGB").copy()
