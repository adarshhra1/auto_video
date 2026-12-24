"""Ball-formation sampling: many balls arranged as a shape, then dropped.

A formation is a set of ball slots sampled inside (or on the outline of)
a 2D shape.  Shapes come from parametric names (circle, ring, heart,
star, triangle, square, diamond, line, spiral), an explicit polygon, an
ASCII mask, or rendered text.  The engine holds the formation, drops it
under gravity into the disc bowl, then springs every ball back to its
slot so the shape visibly re-forms (the payoff / loop point).

Spec block (``simulation.formation``)::

    {
      "shape": "ring" | "heart" | ... | "polygon" | "mask" | "text",
      "polygon": [[x, y], ...],        # normalised -1..1, for polygon
      "mask": ["##..##", ...],         # '#' cells, for mask
      "text": "A",                     # for text
      "fill": true,                    # fill interior vs outline only
      "center": {"x": 540, "y": 820},
      "size_px": 360,                  # half-extent of the shape
      "spacing_px": 21,                # slot grid spacing (>= 2*radius)
      "rotation_deg": 0,
      "hold_seconds": 1.2,             # held in shape before the drop
      "drop_gravity_y": 1500,
      "reform_at_seconds": 24.0,       # springs engage
      "reform_stiffness": 14.0,
      "reform_damping": 3.2,
      "colour_mode": "radial_bands"    # generation = radial band
    }
"""
from __future__ import annotations

import math
from typing import Any

SHAPES = ("disc", "image", "circle", "ring", "heart", "star", "triangle",
          "square", "diamond", "line", "spiral", "polygon", "mask", "text")


def _inside(shape: str, x: float, y: float, cfg: dict[str, Any]) -> bool:
    """Point-in-shape test in normalised coords (shape spans -1..1)."""
    if shape == "circle":
        return x * x + y * y <= 1.0
    if shape == "ring":
        r2 = x * x + y * y
        return 0.30 <= r2 <= 1.0
    if shape == "square":
        return max(abs(x), abs(y)) <= 0.82
    if shape == "diamond":
        return abs(x) + abs(y) <= 1.0
    if shape == "triangle":
        return y <= 0.75 and y >= -0.85 + 1.6 * abs(x) * 0.94
    if shape == "heart":
        # Classic implicit heart, y down: flip so lobes are on top.
        yy = -y * 1.15 + 0.12
        return (x * x + yy * yy - 0.62) ** 3 - x * x * yy ** 3 <= 0
    if shape == "star":
        r = math.hypot(x, y)
        if r > 1.0:
            return False
        ang = math.atan2(-y, x) + math.pi / 2
        sector = (ang % (2 * math.pi / 5)) / (2 * math.pi / 5)
        edge = 1.0 - 0.62 * abs(sector - 0.5) * 2
        return r <= max(0.38, edge)
    if shape == "line":
        return abs(y) <= 0.06 and abs(x) <= 1.0
    if shape == "polygon":
        poly = cfg.get("polygon") or []
        inside = False
        n = len(poly)
        for i in range(n):
            x1, y1 = float(poly[i][0]), float(poly[i][1])
            x2, y2 = float(poly[(i + 1) % n][0]), float(poly[(i + 1) % n][1])
            if (y1 > y) != (y2 > y):
                xin = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
                if x < xin:
                    inside = not inside
        return inside
    raise ValueError(f"unknown formation shape {shape!r}")


def _mask_slots(cfg: dict[str, Any]) -> list[tuple[float, float]]:
    rows = [str(r) for r in cfg.get("mask") or []]
    if not rows:
        raise ValueError("formation mask shape needs mask rows")
    h, w = len(rows), max(len(r) for r in rows)
    pts = []
    for j, row in enumerate(rows):
        for i, ch in enumerate(row):
            if ch not in " .":
                pts.append(((i + 0.5) / w * 2 - 1, (j + 0.5) / h * 2 - 1))
    return pts


def _text_slots(cfg: dict[str, Any]) -> list[tuple[float, float]]:
    from PIL import Image, ImageDraw, ImageFont
    text = str(cfg.get("text") or "A")
    img = Image.new("L", (400, 400), 0)
    d = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype(
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 300)
    except Exception:
        font = ImageFont.load_default()
    d.text((200, 200), text, fill=255, font=font, anchor="mm")
    px = img.load()
    pts = []
    step = 7
    for j in range(0, 400, step):
        for i in range(0, 400, step):
            if px[i, j] > 128:
                pts.append((i / 200 - 1, j / 200 - 1))
    if not pts:
        raise ValueError("formation text rendered empty")
    return pts


def _disc_slots(cfg):
    """Flat-cylinder disc: phyllotaxis balls on an elliptical top face.

    Each slot is a vertical column over the flat top: (x, floor_y) is
    where the ball lands on the cylinder top in perspective, y is the
    held sheet position drop_height above it.  Bounce period is
    quantised by radius (centre fewer, higher bounces; edge more,
    lower bounces) so every ball lands together after cycle_seconds
    and the sheet lines up again.
    """
    center = cfg.get("center") or {"x": 540, "y": 1120}
    cx, cy = float(center["x"]), float(center["y"])
    rx = float(cfg.get("radius_x_px", cfg.get("size_px", 460)))
    ry = float(cfg.get("radius_y_px", rx * 0.48))
    count = int(cfg.get("count", 1600))
    drop_h = float(cfg.get("drop_height_px", 250))
    gravity = float(cfg.get("drop_gravity_y", 1200))
    cycle = float(cfg.get("cycle_seconds", 35.0))
    centre_n = int(cfg.get("centre_oscillations", 28))
    edge_n = int(cfg.get("edge_oscillations", 36))
    golden = math.pi * (3.0 - math.sqrt(5.0))
    slots = []
    for i in range(count):
        r = math.sqrt((i + 0.5) / count)
        a = i * golden
        x = cx + rx * r * math.cos(a)
        floor_y = cy + ry * r * math.sin(a)
        # Continuous radial falloff: centre bounce higher, edge
        # lower, smooth dome/wave surface (no terraced bands).
        centre_launch = float(cfg.get(
            "centre_launch_speed_px_per_s", gravity * cycle / centre_n / 2.0))
        edge_launch = float(cfg.get(
            "edge_launch_speed_px_per_s", gravity * cycle / edge_n / 2.0))
        f = r * r * (3.0 - 2.0 * r)  # smoothstep
        launch = centre_launch + (edge_launch - centre_launch) * f
        period = 2.0 * launch / gravity
        n = cycle / period
        height = launch * launch / (2.0 * gravity)
        slots.append({
            "x": x, "y": floor_y - drop_h, "floor_y": floor_y,
            "radial_fraction": r, "oscillations": n,
            "bounce_period_s": period,
            "launch_speed_px_per_s": launch,
            "bounce_height_px": height,
            "generation": int(round(r * 11)),
        })
    return slots


def _resolve_source_image(raw: str):
    from pathlib import Path
    path = Path(str(raw)).expanduser()
    candidates = [path] if path.is_absolute() else [
        Path.cwd() / path,
        Path(__file__).resolve().parents[2] / path,
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise ValueError(f"formation source_image not found: {raw!r}")


_IMAGE_CACHE = {}


def _load_formation_image(cfg):
    """Open any image format, first frame, EXIF-upright, downscaled.

    Returns (rgb_image, alpha_mask_or_None). Downscaling to <=360px
    keeps background flood-fill fast for arbitrary photos; the ball
    grid is only ~40-90 columns so no detail that matters is lost.
    """
    from PIL import Image, ImageOps
    cache_key = (str(cfg.get("source_image")),
                 tuple(cfg.get("source_crop") or ()))
    try:
        stat = _resolve_source_image(
            str(cfg.get("source_image"))).stat()
        cache_key += (stat.st_mtime_ns, stat.st_size)
    except Exception:
        pass
    if cache_key in _IMAGE_CACHE:
        cached_image, cached_alpha = _IMAGE_CACHE[cache_key]
        return cached_image.copy(), (
            None if cached_alpha is None else cached_alpha.copy())
    source = cfg.get("source_image")
    if not source:
        raise ValueError("formation image shape needs source_image")
    image = Image.open(_resolve_source_image(str(source)))
    if getattr(image, "is_animated", False):
        image.seek(0)
    image = ImageOps.exif_transpose(image)
    crop = cfg.get("source_crop")
    if crop:
        if len(crop) != 4:
            raise ValueError("formation source_crop must be [x0, y0, x1, y1]")
        image = image.crop(tuple(int(v) for v in crop))
    if max(image.size) > 360:
        image.thumbnail((360, 360), Image.LANCZOS)
    alpha = None
    if image.mode in ("RGBA", "LA", "P"):
        rgba = image.convert("RGBA")
        alpha_arr = __import__("numpy").asarray(rgba)[:, :, 3]
        if int(alpha_arr.min()) < 250:
            alpha = alpha_arr > 40
        image = rgba.convert("RGB")
    else:
        image = image.convert("RGB")
    if len(_IMAGE_CACHE) > 8:
        _IMAGE_CACHE.clear()
    _IMAGE_CACHE[cache_key] = (
        image.copy(), None if alpha is None else alpha.copy())
    return image, alpha


def _foreground_mask(image, alpha, cfg):
    """Foreground mask for arbitrary backgrounds.

    Alpha wins when present. Otherwise dominant border colours are
    background candidates (white, black, solid colour, checkerboard),
    flood-filled from the border so enclosed details (eyes, white
    fur inside the silhouette) stay foreground. A photo scene whose
    border is not mostly one background keeps the full rectangle,
    which is the recognisable formation for scene memes.
    """
    import numpy as np
    from collections import deque
    arr = np.asarray(image).astype(int)
    height, width = arr.shape[:2]
    if alpha is not None and alpha.shape == (height, width):
        if 0.02 < float(alpha.mean()) < 0.995:
            return alpha
    border = np.concatenate([
        arr[0, :, :], arr[-1, :, :], arr[:, 0, :], arr[:, -1, :]])
    quantised = (border // 24).astype(int)
    keys, counts = np.unique(
        quantised[:, 0] * 4096 + quantised[:, 1] * 64 + quantised[:, 2],
        return_counts=True)
    order = np.argsort(-counts)
    # Only a near-solid border is background: one dominant colour,
    # or two light checkerboard colours. Scene memes (flames, room,
    # blinds) keep the full rectangle, which reads as the meme.
    centres = []
    shares = [counts[idx] / len(border) for idx in order[:2]]
    def _centre(idx):
        return border[(quantised[:, 0] * 4096 + quantised[:, 1] * 64
                       + quantised[:, 2]) == keys[idx]].mean(axis=0)
    if shares and shares[0] >= 0.55:
        centres = [_centre(order[0])]
    elif len(shares) == 2 and sum(shares) >= 0.85:
        pair = [_centre(order[0]), _centre(order[1])]
        if all(c.max() - c.min() <= 40 and c.max() >= 150
               for c in pair):
            centres = pair
    if not centres:
        return np.ones((height, width), dtype=bool)
    distance_max = float(cfg.get("background_distance", 46))
    candidate = np.zeros((height, width), dtype=bool)
    for centre in centres:
        candidate |= (np.sqrt(((arr - centre) ** 2).sum(axis=2))
                      <= distance_max)
    # Legacy light low-saturation background (checkerboard/white).
    saturation = arr.max(axis=2) - arr.min(axis=2)
    candidate |= ((saturation <= float(
        cfg.get("background_saturation_min", 35)))
        & (arr.max(axis=2) >= float(cfg.get("background_dark_max", 175))))
    border_candidate = float(np.concatenate([
        candidate[0, :], candidate[-1, :],
        candidate[:, 0], candidate[:, -1]]).mean())
    if border_candidate < 0.85:
        return np.ones((height, width), dtype=bool)
    # C-speed flood fill: candidate=white, foreground=black, fill
    # border-connected candidate red; enclosed candidate stays white.
    from PIL import Image as _Image, ImageDraw as _Draw
    canvas = _Image.fromarray(
        np.where(candidate, 255, 0).astype("uint8")).convert("RGB")
    seeds = ([(x, 0) for x in range(width)]
             + [(x, height - 1) for x in range(width)]
             + [(0, y) for y in range(height)]
             + [(width - 1, y) for y in range(height)])
    px = canvas.load()
    for x, y in seeds:
        if px[x, y] == (255, 255, 255):
            _Draw.floodfill(canvas, (x, y), (255, 0, 0))
    background = np.asarray(canvas)[:, :, 1] == 0
    background &= candidate
    foreground = ~background
    fraction = float(foreground.mean())
    if fraction < 0.12 or fraction > 0.995:
        return np.ones((height, width), dtype=bool)
    return foreground


def analyze_image_formation(cfg):
    """Auto parameters for any image: grid/spacing for ~target balls.

    Returns dict with grid_columns, spacing_px, formation_center,
    estimated balls, foreground fraction, aspect. Dashboard create
    uses this so any dropped-in image works without hand tuning.
    """
    image, alpha = _load_formation_image(cfg)
    foreground = _foreground_mask(image, alpha, cfg)
    ys, xs = __import__("numpy").where(foreground)
    if len(xs) == 0:
        raise ValueError("formation image sampled zero foreground pixels")
    box_w = int(xs.max()) - int(xs.min()) + 1
    box_h = int(ys.max()) - int(ys.min()) + 1
    aspect = box_h / max(1, box_w)
    fraction = float(foreground[
        int(ys.min()):int(ys.max()) + 1,
        int(xs.min()):int(xs.max()) + 1].mean())
    target = int(cfg.get("target_count", 1600))
    columns = int(round((target / max(0.05, aspect * fraction)) ** 0.5))
    columns = max(24, min(110, columns))
    rows = max(8, int(round(columns * aspect)))
    # Fit inside the frame: width <= 900px, height <= 640px, centre
    # high enough that the 500px drop lands on the cylinder.
    spacing = min(900.0 / columns, 640.0 / rows, 16.0)
    spacing = max(8.0, spacing)
    width_px, height_px = columns * spacing, rows * spacing
    centre_y = 470.0
    if centre_y - height_px / 2 < 150:
        centre_y = 150 + height_px / 2
    return {"grid_columns": columns, "grid_rows": rows,
            "spacing_px": round(spacing, 2),
            "formation_center": {"x": 540, "y": round(centre_y, 1)},
            "estimated_balls": int(columns * rows * fraction),
            "foreground_fraction": round(fraction, 3),
            "aspect": round(aspect, 3),
            "formation_width_px": round(width_px),
            "formation_height_px": round(height_px)}


def _image_slots(cfg):
    """Sample an image/meme into coloured ball slots over the cylinder.

    Generic: any format/background. Background removal and grid
    sizing auto-adapt (see _foreground_mask / analyze helper);
    explicit grid_columns/spacing in cfg still win. Colours are
    median-cut quantised; each slot carries its local colour. Slots
    use flat-cylinder column physics: x fixed, floor_y on the
    elliptical platform top, radial launch profile (centre bounce
    higher than edge).
    """
    from PIL import Image, ImageEnhance
    import numpy as np

    image, alpha = _load_formation_image(cfg)
    foreground = _foreground_mask(image, alpha, cfg)
    ys, xs = np.where(foreground)
    if len(xs) == 0:
        raise ValueError("formation image sampled zero foreground pixels")
    box = (int(xs.min()), int(ys.min()),
           int(xs.max()) + 1, int(ys.max()) + 1)
    image = image.crop(box)
    foreground = foreground[box[1]:box[3], box[0]:box[2]]

    auto = analyze_image_formation(cfg) if (
        not cfg.get("grid_columns") or not cfg.get("spacing_px")) else {}
    columns = max(8, int(cfg.get("grid_columns")
                         or auto.get("grid_columns", 63)))
    rows = max(4, int(round(columns * image.height / image.width)))
    small = image.resize((columns, rows), Image.BOX)
    mask_small = np.asarray(
        Image.fromarray((foreground * 255).astype("uint8")).resize(
            (columns, rows), Image.BOX)) > float(
                cfg.get("mask_threshold", 90))
    colours = max(2, min(32, int(cfg.get("quantize_colors", 14))))
    small = ImageEnhance.Color(small).enhance(
        float(cfg.get("saturation_boost", 1.35)))
    small = ImageEnhance.Contrast(small).enhance(
        float(cfg.get("contrast_boost", 1.1)))
    quantized = small.quantize(
        colors=colours, method=Image.MEDIANCUT).convert("RGB")

    center = cfg.get("center") or {"x": 540, "y": 1040}
    platform = cfg.get("platform") or {}
    pc = platform.get("center") or center
    pcx, pcy = float(pc["x"]), float(pc["y"])
    prx = float(platform.get("radius_x_px", cfg.get("radius_x_px", 485)))
    pry = float(platform.get("radius_y_px", cfg.get("radius_y_px", 233)))
    formation_center = cfg.get("formation_center") or auto.get(
        "formation_center") or {"x": 540, "y": 470}
    fcx, fcy = float(formation_center["x"]), float(formation_center["y"])
    spacing = float(cfg.get("spacing_px") or auto.get("spacing_px", 14))
    gravity = float(cfg.get("drop_gravity_y", 1200))
    centre_launch = float(cfg.get("centre_launch_speed_px_per_s", 760))
    edge_launch = float(cfg.get("edge_launch_speed_px_per_s", 580))
    slots = []
    for row in range(rows):
        for col in range(columns):
            if not mask_small[row, col]:
                continue
            x = fcx + (col - (columns - 1) / 2.0) * spacing
            y = fcy + (row - (rows - 1) / 2.0) * spacing
            depth = (row / max(1, rows - 1) * 2.0 - 1.0) * 0.72
            x_fraction = max(-0.98, min(0.98, (x - pcx) / prx))
            floor_y = pcy + pry * depth * math.sqrt(
                max(0.0, 1.0 - x_fraction * x_fraction))
            radial = min(1.0, math.hypot(
                x_fraction, (floor_y - pcy) / pry))
            smooth = radial * radial * (3.0 - 2.0 * radial)
            launch = centre_launch + (edge_launch - centre_launch) * smooth
            red, green, blue = quantized.getpixel((col, row))
            slots.append({
                "x": x, "y": y, "floor_y": floor_y,
                "radial_fraction": radial,
                "oscillations": float(cfg.get("cycle_seconds", 35.0))
                * gravity / (2.0 * launch),
                "bounce_period_s": 2.0 * launch / gravity,
                "launch_speed_px_per_s": launch,
                "bounce_height_px": launch * launch / (2.0 * gravity),
                "generation": int(round(radial * 11)),
                "color": f"#{red:02X}{green:02X}{blue:02X}",
                "image_col": col, "image_row": row,
            })
    if not slots:
        raise ValueError("formation image sampled zero balls")
    return slots

def sample_formation(cfg: dict[str, Any]) -> list[dict[str, Any]]:
    """Return ball slots [{x, y, generation}] in world px."""
    shape = str(cfg.get("shape", "ring"))
    if shape not in SHAPES:
        raise ValueError(f"formation shape must be one of {SHAPES}")
    center = cfg.get("center") or {"x": 540, "y": 820}
    cx, cy = float(center["x"]), float(center["y"])
    size = float(cfg.get("size_px", 360))
    spacing = float(cfg.get("spacing_px", 21))
    fill = cfg.get("fill", True) is not False
    rot = math.radians(float(cfg.get("rotation_deg", 0)))
    cos_r, sin_r = math.cos(rot), math.sin(rot)

    if shape == "disc":
        return _disc_slots(cfg)
    if shape == "image":
        return _image_slots(cfg)
    norm: list[tuple[float, float]] = []
    if shape == "mask":
        norm = _mask_slots(cfg)
    elif shape == "text":
        norm = _text_slots(cfg)
    elif shape == "spiral":
        turns = float(cfg.get("turns", 4.0))
        count = int(cfg.get("count", 420))
        for i in range(count):
            f = i / max(1, count - 1)
            a = f * turns * 2 * math.pi
            r = 0.08 + 0.92 * f
            norm.append((r * math.cos(a), r * math.sin(a)))
    else:
        step = spacing / size
        n = int(1.0 / step) + 1
        for j in range(-n, n + 1):
            for i in range(-n, n + 1):
                x, y = i * step, j * step
                if abs(x) > 1.02 or abs(y) > 1.02:
                    continue
                if not _inside(shape, x, y, cfg):
                    continue
                if not fill:
                    edge = any(
                        not _inside(shape, x + dx * step, y + dy * step, cfg)
                        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)))
                    if not edge:
                        continue
                norm.append((x, y))
    if not norm:
        raise ValueError(f"formation shape {shape!r} sampled zero balls")

    slots = []
    for x, y in norm:
        wx = cx + size * (x * cos_r - y * sin_r)
        wy = cy + size * (x * sin_r + y * cos_r)
        band = int(math.hypot(x, y) * 6)
        slots.append({"x": wx, "y": wy, "generation": band % 12})
    return slots
