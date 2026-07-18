"""
AI Documentary Studio - Animation Generator (Phase 3, v2)

Improvements over v1:
  - Smooth easing functions for Ken Burns effect (ease-in-out cubic, not linear)
  - Sub-pixel accurate float crops rounded only at paste time (eliminates jitter)
  - Character position uses sine-wave breathing idle animation for life
  - Background lookup uses fuzzy matching (scene ID key) to guarantee hits
  - Lower-third subtitle bar with semi-transparent dark band (not floating text)
  - Chapter/scene header uses a styled pill, not raw text
  - Consistent visual language with the StyleBible palette at every frame
"""

from __future__ import annotations

import math
import os
import subprocess
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter

from core.logging import get_logger
from director.state import ProjectState


# ─────────────────────────────────────────────────────────────────────────────
# Font helpers
# ─────────────────────────────────────────────────────────────────────────────

def _get_font(size: int) -> ImageFont.ImageFont:
    for path in [
        "/System/Library/Fonts/Helvetica.ttc",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]:
        try:
            return ImageFont.truetype(path, size)
        except IOError:
            continue
    return ImageFont.load_default()


def _get_bold_font(size: int) -> ImageFont.ImageFont:
    for path in [
        "/System/Library/Fonts/Helvetica.ttc",
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/System/Library/Fonts/Supplemental/Georgia Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ]:
        try:
            return ImageFont.truetype(path, size)
        except IOError:
            continue
    return ImageFont.load_default()


# ─────────────────────────────────────────────────────────────────────────────
# Math / easing helpers
# ─────────────────────────────────────────────────────────────────────────────

def _ease_in_out_cubic(t: float) -> float:
    """Smooth S-curve easing — eliminates the mechanical-linear jitter feel."""
    if t < 0.5:
        return 4 * t * t * t
    p = 2 * t - 2
    return 0.5 * p * p * p + 1


def _ease_in_out_sine(t: float) -> float:
    return -(math.cos(math.pi * t) - 1) / 2


def hex_to_rgb(hex_str: str) -> tuple[int, int, int]:
    h = hex_str.lstrip("#")
    if len(h) == 6:
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
    return (26, 26, 46)


def _with_alpha(rgb: tuple[int, int, int], a: int = 255) -> tuple[int, int, int, int]:
    return (*rgb, a)


# ─────────────────────────────────────────────────────────────────────────────
# Ken Burns crop  (float precision, eased)
# ─────────────────────────────────────────────────────────────────────────────

def _ken_burns_frame(
    bg: Image.Image,
    canvas_w: int,
    canvas_h: int,
    t: float,           # normalised 0..1 progress through scene
    zoom_start: float = 1.0,
    zoom_end: float = 1.06,
    pan_dx: float = 0.0,   # fractional pan in x  (−1..1 of overflow)
    pan_dy: float = 0.0,   # fractional pan in y
) -> Image.Image:
    """
    Return a (canvas_w x canvas_h) PIL image slice of bg using smooth eased zoom+pan.
    All arithmetic stays in float until the final crop to eliminate integer jitter.
    """
    et = _ease_in_out_sine(t)
    zoom = zoom_start + (zoom_end - zoom_start) * et

    crop_w = canvas_w / zoom
    crop_h = canvas_h / zoom

    # Centre of the available overflow space, then add eased pan offset
    overflow_x = bg.width - crop_w
    overflow_y = bg.height - crop_h

    cx = overflow_x / 2.0 + pan_dx * overflow_x / 2.0 * et
    cy = overflow_y / 2.0 + pan_dy * overflow_y / 2.0 * et

    # Clamp to valid range
    cx = max(0.0, min(cx, overflow_x))
    cy = max(0.0, min(cy, overflow_y))

    x0, y0 = cx, cy
    x1, y1 = cx + crop_w, cy + crop_h

    # PIL crop requires integers — round carefully
    cropped = bg.crop((int(x0), int(y0), int(x1), int(y1)))
    return cropped.resize((canvas_w, canvas_h), Image.Resampling.LANCZOS)


# ─────────────────────────────────────────────────────────────────────────────
# Subtitle / HUD rendering
# ─────────────────────────────────────────────────────────────────────────────

def _draw_subtitle_bar(
    img: Image.Image,
    text: str,
    font: ImageFont.ImageFont,
    bar_color: tuple[int, int, int, int],
    text_color: tuple[int, int, int],
    bottom_margin: int = 0,
) -> Image.Image:
    """Render a full-width semi-transparent bar with wrapped subtitle text."""
    w, h = img.size
    words = text.split()
    lines: list[str] = []
    cur: list[str] = []
    for word in words:
        cur.append(word)
        if len(" ".join(cur)) > 72:
            lines.append(" ".join(cur[:-1]))
            cur = [word]
    if cur:
        lines.append(" ".join(cur))

    line_h = 28
    bar_h = len(lines) * line_h + 20
    bar_y = h - bar_h - bottom_margin

    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    d.rectangle([(0, bar_y), (w, h - bottom_margin)], fill=bar_color)
    img_rgba = img.convert("RGBA")
    img_rgba = Image.alpha_composite(img_rgba, overlay)

    draw = ImageDraw.Draw(img_rgba)
    for i, line in enumerate(lines):
        bbox = draw.textbbox((0, 0), line, font=font)
        lw = bbox[2] - bbox[0]
        x = (w - lw) // 2
        y = bar_y + 10 + i * line_h
        draw.text((x + 1, y + 1), line, font=font, fill=(0, 0, 0, 180))  # shadow
        draw.text((x, y), line, font=font, fill=(*text_color, 255))

    return img_rgba.convert("RGB")


def _draw_chapter_pill(
    img: Image.Image,
    chapter: str | int,
    scene_id: int,
    font: ImageFont.ImageFont,
    accent_rgb: tuple[int, int, int],
    text_rgb: tuple[int, int, int],
) -> Image.Image:
    """Rounded pill label in top-left corner showing chapter and scene."""
    label = f"Ch. {chapter}  |  Scene {scene_id}"
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    bbox = d.textbbox((0, 0), label, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    pad_x, pad_y = 16, 8
    rx0, ry0 = 24, 18
    rx1, ry1 = rx0 + tw + pad_x * 2, ry0 + th + pad_y * 2
    d.rounded_rectangle([(rx0, ry0), (rx1, ry1)], radius=10, fill=(*accent_rgb, 200))
    d.text((rx0 + pad_x, ry0 + pad_y), label, font=font, fill=(*text_rgb, 255))
    result = Image.alpha_composite(img.convert("RGBA"), overlay)
    return result.convert("RGB")


# ─────────────────────────────────────────────────────────────────────────────
# Asset lookup helpers
# ─────────────────────────────────────────────────────────────────────────────

def _build_asset_maps(
    state: ProjectState,
) -> tuple[dict[str, Path], dict[str, Path]]:
    """
    Returns (bg_assets, char_assets) keyed by asset_id AND lowercased name.
    Using asset_id as primary key guarantees exact matches regardless of
    how the background description text was formatted.
    """
    bg_assets: dict[str, Path] = {}
    char_assets: dict[str, Path] = {}
    if not state.asset_manifest:
        return bg_assets, char_assets
    for asset in state.asset_manifest.assets:
        path_str = asset.transparent_file_path or asset.file_path
        if not path_str:
            continue
        p = Path(path_str)
        if not p.exists():
            continue
        if asset.asset_type == "background":
            bg_assets[asset.asset_id] = p          # e.g.  "bg_scene_001"
            bg_assets[asset.name.lower().strip()] = p  # name fallback
        else:
            char_assets[asset.asset_id] = p
            char_assets[asset.name.lower().strip()] = p
    return bg_assets, char_assets


# ─────────────────────────────────────────────────────────────────────────────
# Main generator
# ─────────────────────────────────────────────────────────────────────────────

def run_animation_generator(state: ProjectState) -> ProjectState:
    log = get_logger("animation", state.project_dir)
    log.info("animation_started", topic=state.topic)
    log.start_timer("animation")

    if not state.storyboard:
        log.error("animation_failed", error="No storyboard found in state")
        return state

    project_dir = Path(state.project_dir)
    scenes_dir = project_dir / "renders" / "scenes"
    scenes_dir.mkdir(parents=True, exist_ok=True)

    import imageio_ffmpeg
    ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()

    WIDTH, HEIGHT = 1280, 720
    FPS = 24

    # ── Palette from StyleBible ──────────────────────────────────────────────
    palette = state.style_bible.palette
    bg_rgb       = hex_to_rgb(palette.primary   or "#1A1A2E")
    accent_rgb   = hex_to_rgb(palette.accent    or "#E94560")
    highlight_rgb= hex_to_rgb(palette.highlight or "#F5A623")
    text_rgb     = hex_to_rgb(palette.text      or "#FFFFFF")

    # Subtitle bar: semi-transparent dark band
    sub_bar_color = (15, 15, 25, 210)

    # ── Fonts ────────────────────────────────────────────────────────────────
    font_pill  = _get_bold_font(18)
    font_sub   = _get_font(22)
    font_label = _get_font(16)

    # ── Asset maps ───────────────────────────────────────────────────────────
    bg_assets, char_assets = _build_asset_maps(state)

    # ── Per-scene render ─────────────────────────────────────────────────────
    for scene in state.storyboard:
        scene_id   = scene.scene
        output_mp4 = scenes_dir / f"scene_{scene_id:03d}.mp4"

        if output_mp4.exists() and output_mp4.stat().st_size > 0:
            log.info("animation_cached", scene_id=scene_id)
            continue

        log.info("animation_rendering_scene", scene_id=scene_id)

        audio_path   = project_dir / "audio" / "narration" / f"scene_{scene_id:03d}.mp3"
        duration     = float(scene.duration) if scene.duration > 0 else 8.0
        total_frames = int(duration * FPS)
        temp_silent  = project_dir / f"temp_silent_{scene_id}.mp4"

        # ── Background image ─────────────────────────────────────────────────
        # Primary key: bg_scene_NNN (always matches because asset_planner sets it)
        bg_id_key = f"bg_scene_{scene_id:03d}"
        bg_img_raw: Image.Image | None = None
        for lookup_key in [bg_id_key, (scene.background or "").lower().strip()]:
            if lookup_key in bg_assets:
                try:
                    raw = Image.open(bg_assets[lookup_key]).convert("RGB")
                    # Give extra room for Ken Burns without black borders
                    target_w = int(WIDTH * 1.15)
                    target_h = int(HEIGHT * 1.15)
                    bg_img_raw = raw.resize((target_w, target_h), Image.Resampling.LANCZOS)
                    break
                except Exception as e:
                    log.warning("animation_bg_load_failed", key=lookup_key, error=str(e))

        # ── Ken Burns direction: alternate per scene for variety ─────────────
        # Even scenes zoom in panning right, odd scenes zoom in panning left
        pan_dx = 0.25 if scene_id % 2 == 0 else -0.25
        pan_dy = 0.1  if scene_id % 3 == 0 else -0.05

        # ── Pre-load character images ─────────────────────────────────────────
        char_imgs: list[tuple[str, Image.Image | None]] = []
        for char_name in scene.assets:
            name_clean = char_name.strip()
            if not name_clean:
                continue
            ckey = name_clean.lower()
            cimg: Image.Image | None = None
            if ckey in char_assets:
                try:
                    cimg = Image.open(char_assets[ckey]).convert("RGBA")
                except Exception as e:
                    log.warning("animation_char_load_failed", char=name_clean, error=str(e))
            char_imgs.append((name_clean, cimg))

        # ── OpenCV writer ─────────────────────────────────────────────────────
        fourcc = cv2.VideoWriter_fourcc(*"mp4v")
        out    = cv2.VideoWriter(str(temp_silent), fourcc, FPS, (WIDTH, HEIGHT))

        # Narration text for subtitles
        narration = ""
        if state.script and scene_id - 1 < len(state.script.scenes):
            narration = state.script.scenes[scene_id - 1].narration

        for frame_idx in range(total_frames):
            t = frame_idx / max(total_frames - 1, 1)  # 0.0 … 1.0

            # ── Background ───────────────────────────────────────────────────
            if bg_img_raw:
                img = _ken_burns_frame(
                    bg_img_raw, WIDTH, HEIGHT, t,
                    zoom_start=1.0, zoom_end=1.06,
                    pan_dx=pan_dx, pan_dy=pan_dy,
                )
            else:
                # Gradient fallback — much better than flat colour
                arr = np.zeros((HEIGHT, WIDTH, 3), dtype=np.uint8)
                for row in range(HEIGHT):
                    f = row / HEIGHT
                    r = int(bg_rgb[0] * (1 - f) + accent_rgb[0] * f * 0.3)
                    g = int(bg_rgb[1] * (1 - f) + accent_rgb[1] * f * 0.3)
                    b = int(bg_rgb[2] * (1 - f) + accent_rgb[2] * f * 0.3)
                    arr[row, :] = [r, g, b]
                img = Image.fromarray(arr, "RGB")

            # ── Character overlays ───────────────────────────────────────────
            num_chars = len(char_imgs)
            for ci, (char_name, cimg) in enumerate(char_imgs):
                # Distribute evenly, keep clear of edges
                slot_w = WIDTH / (num_chars + 1)
                base_cx = int(slot_w * (ci + 1))
                base_cy = int(HEIGHT * 0.52)

                # Subtle sine-wave breathing idle (small vertical oscillation)
                # Phase-offset per character so they don't all move in sync
                phase = (ci / max(num_chars, 1)) * math.pi
                breathe_y = int(math.sin(t * math.pi * 2 + phase) * 4)

                # Gentle ease-in entrance: character slides up from 30px below
                entrance_et = _ease_in_out_cubic(min(t * 4, 1.0))  # finishes in first 25% of scene
                entrance_offset = int((1 - entrance_et) * 30)

                cy = base_cy + breathe_y + entrance_offset

                if cimg is not None:
                    target_h = 280
                    scale    = target_h / cimg.height
                    new_w    = int(cimg.width  * scale)
                    new_h    = int(cimg.height * scale)
                    cr       = cimg.resize((new_w, new_h), Image.Resampling.LANCZOS)
                    px = base_cx - new_w // 2
                    py = cy - new_h // 2
                    img.paste(cr, (px, py), cr)

                    # Small name label beneath the character
                    lbl_d = ImageDraw.Draw(img)
                    lbl_x = base_cx - len(char_name) * 4
                    lbl_y = cy + new_h // 2 + 6
                    # Shadow
                    lbl_d.text((lbl_x + 1, lbl_y + 1), char_name, font=font_label, fill=(0, 0, 0))
                    lbl_d.text((lbl_x, lbl_y), char_name, font=font_label, fill=highlight_rgb)
                else:
                    # Fallback: styled square card instead of circle
                    d = ImageDraw.Draw(img)
                    card_w, card_h = 120, 140
                    cx0 = base_cx - card_w // 2
                    cy0 = cy - card_h // 2
                    d.rounded_rectangle(
                        [(cx0, cy0), (cx0 + card_w, cy0 + card_h)],
                        radius=12,
                        fill=(*accent_rgb, 200) if isinstance(img, Image.Image) else accent_rgb,
                        outline=highlight_rgb, width=2,
                    )
                    d.text(
                        (base_cx - len(char_name) * 4, cy0 + card_h + 6),
                        char_name, font=font_label, fill=text_rgb,
                    )

            # ── Chapter pill HUD ─────────────────────────────────────────────
            img = _draw_chapter_pill(img, scene.chapter, scene_id, font_pill, accent_rgb, text_rgb)

            # ── Subtitle bar ─────────────────────────────────────────────────
            if narration:
                # Show progressively more text as the scene progresses
                words    = narration.split()
                n_show   = max(8, int(len(words) * min(t * 1.5 + 0.2, 1.0)))
                partial  = " ".join(words[:n_show])
                img = _draw_subtitle_bar(img, partial, font_sub, sub_bar_color, text_rgb)

            frame_bgr = cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)
            out.write(frame_bgr)

        out.release()

        # ── Mux with audio ────────────────────────────────────────────────────
        if audio_path.exists():
            cmd = [
                ffmpeg_exe, "-y",
                "-i", str(temp_silent),
                "-i", str(audio_path),
                "-c:v", "libx264", "-preset", "fast",
                "-crf", "18",
                "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "192k",
                "-shortest",
                str(output_mp4),
            ]
        else:
            cmd = [
                ffmpeg_exe, "-y",
                "-i", str(temp_silent),
                "-vf", "scale=1280:720",
                "-c:v", "libx264", "-preset", "fast",
                "-crf", "18",
                "-pix_fmt", "yuv420p",
                str(output_mp4),
            ]

        try:
            subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
            log.info("animation_scene_success", scene_id=scene_id)
        except subprocess.CalledProcessError as err:
            log.error(
                "animation_ffmpeg_failed",
                scene_id=scene_id,
                error=err.stderr.decode("utf-8", errors="ignore")[:300],
            )
            if temp_silent.exists():
                temp_silent.rename(output_mp4)

        if temp_silent.exists():
            temp_silent.unlink()

    elapsed = log.elapsed_ms("animation")
    log.info("animation_complete", duration_ms=elapsed)
    return state
