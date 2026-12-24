"""Hook text + live value overlay (Adarsh, 2026-12-24).

Small question at top centre, live value directly below it. Split videos
show the exact baked ``entity_count`` (+1 per accepted split), frozen at
the running peak during burst/spill. Formation line-up videos instead show
a monotonic percentage: measured formation error to the target slots
(smoothed, normalised from the worst dropped error to the lined threshold)
combined with the fraction of actual floor landings completed, reaching
100% only when the formation has re-formed. Formation v4 instead
shows only "Will they line up again?" with no value below it. Drawn by the renderer after
the theme, above the pitch-black negative space, never covering the
chamber (overlay bottom stays above y=420 at 1080x1920).
"""
from __future__ import annotations

from typing import Any

from PIL import Image, ImageDraw, ImageFont

HOOK_TEXT = "How many balls till the first beat drop?"
LINEUP_HOOK_TEXT = "Wait for them to line up again"
LINEUP_QUESTION_TEXT = "Will they line up again?"
COUNT_MODE = "live_peak_frozen"
LINEUP_PERCENT_MODE = "lineup_percent"
QUESTION_ONLY_MODE = "question_only"

# Logical 1080x1920 layout; scaled by image width/1080 for previews.
QUESTION_Y = 132
QUESTION_SIZE = 44
COUNT_Y = 196
COUNT_SIZE = 110
OVERLAY_BOTTOM = 420  # chamber top is 500; keep clear of the action

_FONT_CANDIDATES = (
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "DejaVuSans-Bold.ttf",
)


def default_overlay() -> dict[str, Any]:
    return {
        "enabled": True,
        "hook_text": HOOK_TEXT,
        "count_mode": COUNT_MODE,
        "position": "top_centre",
        "question_font_size": QUESTION_SIZE,
        "count_font_size": COUNT_SIZE,
        "text_color": "#FFFFFF",
        "show_after_drop": True,
    }


def overlay_enabled(spec: dict[str, Any]) -> bool:
    overlay = spec.get("overlay")
    return isinstance(overlay, dict) and overlay.get("enabled") is True


def apply_overlay_defaults(spec: dict[str, Any]) -> None:
    """Stamp the hook overlay on a spec (new-spec default for simple assets)."""
    spec["overlay"] = default_overlay()
    spec["on_screen_text"] = True
    rendering = spec.get("rendering")
    if isinstance(rendering, dict):
        rendering["no_text_overlays"] = False
    renderer = (spec.get("simulation") or {}).get("renderer")
    if isinstance(renderer, dict):
        renderer["no_text_overlays"] = False
        draw_order = renderer.get("draw_order")
        if isinstance(draw_order, list) and "overlay" not in draw_order:
            draw_order.append("overlay")


def count_sequence(frames: list[dict[str, Any]]) -> list[int]:
    """Displayed count per frame: exact entity_count, peak-frozen."""
    counts: list[int] = []
    peak = 0
    for frame in frames:
        peak = max(peak, int(frame["entity_count"]))
        counts.append(peak)
    return counts


def lineup_percent_sequence(
        frames: list[dict[str, Any]],
        spec: dict[str, Any]) -> list[int]:
    """Monotonic 0..100 line-up progress from baked positions.

    Two measured signals, both from the bake (never elapsed time):
    (1) formation error: mean distance from each ball to its target
    slot, 1 s smoothed, normalised worst-dropped -> lined threshold,
    taken as a conservative backward-minimum envelope so the displayed
    value never runs ahead of a later worse error; (2) landing
    completion: cumulative floor landings / total landings, capped at
    92% until the error actually closes. 100% only in the re-formed
    phase (or once error is at/below threshold after reform starts).
    """
    if not frames:
        return []
    cfg = ((spec.get("simulation") or {}).get("formation") or {})
    slots: list[dict[str, Any]] = []
    if cfg:
        try:
            from sse.formation import sample_formation
            slots = sample_formation(cfg)
        except Exception:
            slots = []
    errors: list[float] = []
    for frame in frames:
        entities = frame.get("entities") or []
        if slots and entities:
            total = 0.0
            n = min(len(slots), len(entities))
            for i in range(n):
                dx = float(entities[i].get("x", slots[i]["x"])) - float(slots[i]["x"])
                dy = float(entities[i].get("y", slots[i]["y"])) - float(slots[i]["y"])
                total += (dx * dx + dy * dy) ** 0.5
            errors.append(total / max(1, n))
        elif frame.get("formation_mean_error_px") is not None:
            errors.append(float(frame["formation_mean_error_px"]))
        else:
            errors.append(0.0)
    # 1 s centred smoothing (31 frames at 30 fps).
    half = 15
    prefix = [0.0]
    for value in errors:
        prefix.append(prefix[-1] + value)
    smoothed = []
    for i in range(len(errors)):
        a = max(0, i - half)
        b = min(len(errors), i + half + 1)
        smoothed.append((prefix[b] - prefix[a]) / max(1, b - a))
    threshold = float(cfg.get("reform_error_threshold_px", 14.0))
    dropped = [smoothed[i] for i, f in enumerate(frames)
               if f.get("formation_phase") not in (None, "held")]
    worst = max(dropped) if dropped else max(smoothed or [threshold])
    span = max(1e-9, worst - threshold)
    raw = [max(0.0, min(1.0, 1.0 - (e - threshold) / span))
           for e in smoothed]
    # Conservative monotonic envelope: never ahead of future error.
    envelope = [0.0] * len(raw)
    best = 1.0
    for i in range(len(raw) - 1, -1, -1):
        best = min(best, raw[i])
        envelope[i] = best
    landings = []
    for frame in frames:
        disc = frame.get("disc_bounce") or {}
        landings.append(float(disc.get("landings") or 0))
    total_landings = max(landings) if landings else 0.0
    percents: list[int] = []
    peak = 0
    for i, frame in enumerate(frames):
        phase = frame.get("formation_phase")
        if phase == "held":
            value = 0.0
        elif phase == "reformed":
            value = 1.0
        else:
            landing_fraction = (landings[i] / total_landings
                                if total_landings > 0 else 0.0)
            value = max(envelope[i], 0.92 * landing_fraction)
            if phase == "reforming" and errors[i] <= threshold:
                value = 1.0
        percent = 100 if value >= 1.0 else int(value * 100)
        peak = max(peak, min(100, percent))
        percents.append(peak)
    if percents and any(f.get("formation_phase") == "reformed"
                         for f in frames):
        percents[-1] = 100
    return percents


def overlay_value_sequence(
        frames: list[dict[str, Any]],
        spec: dict[str, Any]) -> list[int]:
    """Displayed overlay value per frame (count or line-up percent)."""
    overlay = spec.get("overlay") or {}
    if overlay.get("count_mode") == QUESTION_ONLY_MODE:
        return [0] * len(frames)
    if overlay.get("count_mode") == LINEUP_PERCENT_MODE:
        return lineup_percent_sequence(frames, spec)
    return count_sequence(frames)


def _font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for candidate in _FONT_CANDIDATES:
        try:
            return ImageFont.truetype(candidate, size)
        except (OSError, IOError):
            continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # very old Pillow
        return ImageFont.load_default()


def draw_overlay(image: Image.Image, spec: dict[str, Any], count: int) -> None:
    """Draw hook question + live count at top centre of ``image``."""
    if not overlay_enabled(spec):
        return
    overlay = spec["overlay"]
    scale = image.width / 1080.0
    draw = ImageDraw.Draw(image)
    question = str(overlay.get("hook_text") or HOOK_TEXT)
    q_size = max(10, int(round(float(overlay.get("question_font_size", QUESTION_SIZE)) * scale)))
    c_size = max(16, int(round(float(overlay.get("count_font_size", COUNT_SIZE)) * scale)))
    # Shrink question to fit width with margins (mobile readable, one line).
    q_font = _font(q_size)
    while q_size > 20 and draw.textlength(question, font=q_font) > image.width - 80 * scale:
        q_size -= 2
        q_font = _font(q_size)
    cx = image.width / 2.0
    draw.text((cx, QUESTION_Y * scale), question, font=q_font,
              fill=(255, 255, 255), anchor="ma")
    if overlay.get("count_mode") == QUESTION_ONLY_MODE:
        return
    if overlay.get("count_mode") == LINEUP_PERCENT_MODE:
        label = f"{max(0, min(100, int(count)))}%"
    else:
        label = f"{int(count):,}"
    draw.text((cx, COUNT_Y * scale), label, font=_font(c_size),
              fill=(255, 255, 255), anchor="ma")
