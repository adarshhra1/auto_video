"""
AI Documentary Studio - Animation Generator (Phase 3, v3)

Core philosophy: ONE image on screen at a time.

Inspired by Kurzgesagt-style 2D documentary animation:
  - Each scene's assets are shown SEQUENTIALLY as full-screen images
  - The background illustration is the first "beat" of every scene
  - Each character/prop asset gets its own dedicated time window on screen
  - Between beats: smooth cross-fade transition (0.5s)
  - Within each beat: gentle Ken Burns (eased zoom + pan) keeps it alive
  - Subtitle lower-third bar shows progressive narration text
  - Chapter pill HUD in top-left corner

No overlapping layers. No characters pasted on top of backgrounds.
The visual story is told through sequential full-frame illustrations.
"""

from __future__ import annotations

import math
import os
import subprocess
from pathlib import Path
from typing import Optional

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from core.logging import get_logger
from director.state import ProjectState


# ─────────────────────────────────────────────────────────────────────────────
# Constants
# ─────────────────────────────────────────────────────────────────────────────

WIDTH, HEIGHT = 1280, 720
FPS = 24
CROSSFADE_FRAMES = int(FPS * 0.5)   # 0.5s cross-fade between beats
MIN_BEAT_FRAMES  = int(FPS * 2.5)   # each image shown for at least 2.5s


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
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ]:
        try:
            return ImageFont.truetype(path, size)
        except IOError:
            continue
    return ImageFont.load_default()


# ─────────────────────────────────────────────────────────────────────────────
# Math helpers
# ─────────────────────────────────────────────────────────────────────────────

def _ease_in_out_sine(t: float) -> float:
    return -(math.cos(math.pi * t) - 1) / 2


def _ease_in_out_cubic(t: float) -> float:
    if t < 0.5:
        return 4 * t * t * t
    p = 2 * t - 2
    return 0.5 * p * p * p + 1


def hex_to_rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    if len(h) == 6:
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
    return (20, 20, 35)


# ─────────────────────────────────────────────────────────────────────────────
# Image loading  — fit to canvas, RGBA-aware, returns RGB
# ─────────────────────────────────────────────────────────────────────────────

def _load_full_frame(
    path: Path,
    bg_rgb: tuple[int, int, int],
    target_w: int = WIDTH,
    target_h: int = HEIGHT,
) -> Image.Image:
    """
    Load any image (RGB or RGBA) and fit it into a (target_w x target_h) RGB canvas.

    For character/prop PNGs (transparent bg): placed centred on a coloured background.
    For background images: cropped/scaled to fill the canvas.
    """
    img = Image.open(path)

    if img.mode == "RGBA":
        # Transparent asset: centre-fit on a solid background
        canvas = Image.new("RGB", (target_w, target_h), bg_rgb)
        # Scale to fill ~80% of height, keep aspect ratio
        scale = (target_h * 0.80) / img.height
        new_w = int(img.width  * scale)
        new_h = int(img.height * scale)
        resized = img.resize((new_w, new_h), Image.Resampling.LANCZOS)
        px = (target_w - new_w) // 2
        py = (target_h - new_h) // 2
        canvas.paste(resized, (px, py), resized)
        return canvas
    else:
        img = img.convert("RGB")
        # Background image: scale to cover, then centre-crop
        img_ratio = img.width / img.height
        canvas_ratio = target_w / target_h
        if img_ratio > canvas_ratio:
            # Wider than canvas — scale by height
            new_h = target_h
            new_w = int(img.width * target_h / img.height)
        else:
            # Taller than canvas — scale by width
            new_w = target_w
            new_h = int(img.height * target_w / img.width)
        img = img.resize((new_w, new_h), Image.Resampling.LANCZOS)
        x = (new_w - target_w) // 2
        y = (new_h - target_h) // 2
        return img.crop((x, y, x + target_w, y + target_h))


# ─────────────────────────────────────────────────────────────────────────────
# Ken Burns  — eased zoom+pan on a pre-scaled image
# ─────────────────────────────────────────────────────────────────────────────

def _ken_burns(
    img: Image.Image,
    t: float,
    zoom_start: float = 1.0,
    zoom_end: float = 1.06,
    pan_dx: float = 0.0,
    pan_dy: float = 0.0,
) -> Image.Image:
    """
    Apply eased Ken Burns crop to a (W x H) image.
    img must already be larger than (WIDTH x HEIGHT) to allow crop room.
    """
    et   = _ease_in_out_sine(t)
    zoom = zoom_start + (zoom_end - zoom_start) * et

    crop_w = WIDTH  / zoom
    crop_h = HEIGHT / zoom

    overflow_x = img.width  - crop_w
    overflow_y = img.height - crop_h

    cx = overflow_x / 2 + pan_dx * overflow_x / 2 * et
    cy = overflow_y / 2 + pan_dy * overflow_y / 2 * et

    cx = max(0.0, min(cx, overflow_x))
    cy = max(0.0, min(cy, overflow_y))

    cropped = img.crop((int(cx), int(cy), int(cx + crop_w), int(cy + crop_h)))
    return cropped.resize((WIDTH, HEIGHT), Image.Resampling.LANCZOS)


# ─────────────────────────────────────────────────────────────────────────────
# HUD overlays
# ─────────────────────────────────────────────────────────────────────────────

def _draw_chapter_pill(
    img: Image.Image,
    chapter: str | int,
    scene_id: int,
    font: ImageFont.ImageFont,
    accent_rgb: tuple[int, int, int],
    text_rgb:   tuple[int, int, int],
) -> Image.Image:
    label   = f"Ch. {chapter}  |  Scene {scene_id}"
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    bbox = d.textbbox((0, 0), label, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    px, py = 16, 8
    x0, y0 = 24, 18
    x1, y1 = x0 + tw + px * 2, y0 + th + py * 2
    d.rounded_rectangle([(x0, y0), (x1, y1)], radius=10, fill=(*accent_rgb, 200))
    d.text((x0 + px, y0 + py), label, font=font, fill=(*text_rgb, 255))
    return Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")


def _draw_subtitle_bar(
    img: Image.Image,
    text: str,
    font: ImageFont.ImageFont,
    text_rgb: tuple[int, int, int],
    alpha: int = 210,       # bar opacity 0-255
    fade: float = 1.0,      # overall opacity multiplier for fade-in
) -> Image.Image:
    """Full-width semi-transparent subtitle band at the bottom."""
    w, h = img.size

    # Word-wrap at ~72 chars
    words  = text.split()
    lines: list[str] = []
    cur:   list[str] = []
    for word in words:
        cur.append(word)
        if len(" ".join(cur)) > 72:
            lines.append(" ".join(cur[:-1]))
            cur = [word]
    if cur:
        lines.append(" ".join(cur))

    line_h = 30
    bar_h  = len(lines) * line_h + 20
    bar_y  = h - bar_h

    bar_alpha = int(alpha * fade)
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    d.rectangle([(0, bar_y), (w, h)], fill=(10, 10, 20, bar_alpha))

    for i, line in enumerate(lines):
        bbox = d.textbbox((0, 0), line, font=font)
        lw   = bbox[2] - bbox[0]
        x    = (w - lw) // 2
        y    = bar_y + 10 + i * line_h
        txt_alpha = int(255 * fade)
        d.text((x + 1, y + 1), line, font=font, fill=(0,   0,   0,   txt_alpha))
        d.text((x,     y    ), line, font=font, fill=(*text_rgb, txt_alpha))

    return Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")


def _draw_asset_label(
    img: Image.Image,
    label: str,
    font: ImageFont.ImageFont,
    highlight_rgb: tuple[int, int, int],
    fade: float = 1.0,
) -> Image.Image:
    """Small label in the bottom-right corner naming the current asset."""
    if not label:
        return img
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    bbox = d.textbbox((0, 0), label, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    x = img.width  - tw - 24
    y = img.height - th - 60   # sit just above subtitle bar
    a = int(200 * fade)
    d.text((x + 1, y + 1), label, font=font, fill=(0, 0, 0, a))
    d.text((x,     y    ), label, font=font, fill=(*highlight_rgb, a))
    return Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")


# ─────────────────────────────────────────────────────────────────────────────
# Cross-fade between two numpy BGR frames
# ─────────────────────────────────────────────────────────────────────────────

def _crossfade_frames(
    frame_a: np.ndarray,
    frame_b: np.ndarray,
    n: int,
) -> list[np.ndarray]:
    """Return n interpolated BGR frames blending a → b."""
    out = []
    for i in range(n):
        t = _ease_in_out_cubic((i + 1) / n)
        blended = cv2.addWeighted(frame_a, 1.0 - t, frame_b, t, 0)
        out.append(blended)
    return out


# ─────────────────────────────────────────────────────────────────────────────
# Asset map builder
# ─────────────────────────────────────────────────────────────────────────────

def _build_asset_maps(state: ProjectState) -> tuple[dict[str, Path], dict[str, Path]]:
    """
    Returns (bg_assets, fg_assets).
    bg_assets: keyed by asset_id (e.g. "bg_scene_001") and lowercased name.
    fg_assets: characters + props, keyed by asset_id and lowercased name.
    """
    bg: dict[str, Path] = {}
    fg: dict[str, Path] = {}
    if not state.asset_manifest:
        return bg, fg
    for asset in state.asset_manifest.assets:
        path_str = asset.transparent_file_path or asset.file_path
        if not path_str:
            continue
        p = Path(path_str)
        if not p.exists():
            continue
        d = bg if asset.asset_type == "background" else fg
        d[asset.asset_id]              = p
        d[asset.name.lower().strip()]  = p
    return bg, fg


# ─────────────────────────────────────────────────────────────────────────────
# Main entry point
# ─────────────────────────────────────────────────────────────────────────────

def run_animation_generator(state: ProjectState) -> ProjectState:
    log = get_logger("animation", state.project_dir)
    log.info("animation_started", topic=state.topic)
    log.start_timer("animation")

    if not state.storyboard:
        log.error("animation_failed", error="No storyboard found")
        return state

    project_dir = Path(state.project_dir)
    scenes_dir  = project_dir / "renders" / "scenes"
    scenes_dir.mkdir(parents=True, exist_ok=True)

    import imageio_ffmpeg
    ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()

    # ── Palette ──────────────────────────────────────────────────────────────
    palette       = state.style_bible.palette
    bg_rgb        = hex_to_rgb(palette.primary   or "#1A1A2E")
    accent_rgb    = hex_to_rgb(palette.accent    or "#E94560")
    highlight_rgb = hex_to_rgb(palette.highlight or "#F5A623")
    text_rgb      = hex_to_rgb(palette.text      or "#FFFFFF")

    # ── Fonts ─────────────────────────────────────────────────────────────────
    font_pill  = _get_bold_font(18)
    font_sub   = _get_font(22)
    font_label = _get_font(14)

    # ── Asset maps ────────────────────────────────────────────────────────────
    bg_assets, fg_assets = _build_asset_maps(state)

    # ── Per-scene render ──────────────────────────────────────────────────────
    for scene in state.storyboard:
        scene_id   = scene.scene
        output_mp4 = scenes_dir / f"scene_{scene_id:03d}.mp4"

        if output_mp4.exists() and output_mp4.stat().st_size > 0:
            log.info("animation_cached", scene_id=scene_id)
            continue

        log.info("animation_rendering_scene", scene_id=scene_id)

        audio_path   = project_dir / "audio" / "narration" / f"scene_{scene_id:03d}.mp3"
        duration     = float(scene.duration) if scene.duration > 0 else 8.0
        total_frames = max(int(duration * FPS), MIN_BEAT_FRAMES)

        narration = ""
        if state.script and scene_id - 1 < len(state.script.scenes):
            narration = state.script.scenes[scene_id - 1].narration

        # ── Collect ordered beat images for this scene ─────────────────────
        # Beat 0: background
        # Beats 1..N: each character/prop asset listed in scene.assets
        # Each beat is shown for an equal share of the scene duration.

        beat_images: list[tuple[str, Optional[Image.Image]]] = []

        # Background beat
        bg_img: Optional[Image.Image] = None
        bg_key = f"bg_scene_{scene_id:03d}"
        for lookup in [bg_key, (scene.background or "").lower().strip()]:
            if lookup in bg_assets:
                try:
                    raw = Image.open(bg_assets[lookup]).convert("RGB")
                    # Upscale 15% to give Ken Burns room
                    kb_w = int(WIDTH  * 1.15)
                    kb_h = int(HEIGHT * 1.15)
                    bg_img = raw.resize((kb_w, kb_h), Image.Resampling.LANCZOS)
                    break
                except Exception as e:
                    log.warning("animation_bg_load_failed", key=lookup, error=str(e))

        beat_images.append(("", bg_img))    # label = "" for background (no label needed)

        # Foreground asset beats
        for asset_name in scene.assets:
            name_clean = asset_name.strip()
            if not name_clean:
                continue
            akey = name_clean.lower()
            aimg: Optional[Image.Image] = None
            if akey in fg_assets:
                try:
                    raw = Image.open(fg_assets[akey])
                    # Upscale for Ken Burns
                    kb_w = int(WIDTH  * 1.15)
                    kb_h = int(HEIGHT * 1.15)
                    # Load as full-frame (handles transparent RGBA onto bg)
                    full = _load_full_frame(fg_assets[akey], bg_rgb)
                    full = full.resize((kb_w, kb_h), Image.Resampling.LANCZOS)
                    aimg = full
                except Exception as e:
                    log.warning("animation_asset_load_failed", asset=name_clean, error=str(e))
            beat_images.append((name_clean, aimg))

        # ── Distribute frames across beats ────────────────────────────────
        n_beats = len(beat_images)
        # Reserve cross-fade frames between beats
        usable_frames  = total_frames - CROSSFADE_FRAMES * max(n_beats - 1, 0)
        frames_per_beat= max(usable_frames // n_beats, MIN_BEAT_FRAMES)

        # ── Gradient fallback canvas ──────────────────────────────────────
        def _gradient_canvas() -> np.ndarray:
            arr = np.zeros((HEIGHT, WIDTH, 3), dtype=np.uint8)
            for row in range(HEIGHT):
                f = row / HEIGHT
                r = int(bg_rgb[0] * (1 - f) + accent_rgb[0] * f * 0.25)
                g = int(bg_rgb[1] * (1 - f) + accent_rgb[1] * f * 0.25)
                b = int(bg_rgb[2] * (1 - f) + accent_rgb[2] * f * 0.25)
                arr[row, :] = [b, g, r]   # BGR for OpenCV
            return arr

        # ── Pre-render each beat into a list of BGR numpy frames ──────────
        # Ken Burns direction alternates per beat for variety
        all_bgr_frames: list[np.ndarray] = []

        for beat_idx, (beat_label, beat_img) in enumerate(beat_images):
            pan_dx = 0.2 * (1 if beat_idx % 2 == 0 else -1)
            pan_dy = 0.05 * (1 if beat_idx % 3 != 0 else -1)

            beat_frames: list[np.ndarray] = []
            for fi in range(frames_per_beat):
                t = fi / max(frames_per_beat - 1, 1)

                if beat_img is not None:
                    pil_frame = _ken_burns(beat_img, t, pan_dx=pan_dx, pan_dy=pan_dy)
                else:
                    pil_frame = Image.fromarray(
                        cv2.cvtColor(_gradient_canvas(), cv2.COLOR_BGR2RGB)
                    )

                # Subtitle text — reveal progressively based on global scene time
                global_frame_start = beat_idx * (frames_per_beat + CROSSFADE_FRAMES)
                global_fi          = global_frame_start + fi
                global_total       = total_frames
                word_frac          = min((global_fi / max(global_total - 1, 1)) * 1.6 + 0.1, 1.0)
                words              = narration.split()
                n_words            = max(6, int(len(words) * word_frac))
                partial_narration  = " ".join(words[:n_words])

                # Subtitle fade-in at beat start
                sub_fade = _ease_in_out_cubic(min(fi / max(int(FPS * 0.3), 1), 1.0))

                # Overlays
                pil_frame = _draw_chapter_pill(
                    pil_frame, scene.chapter, scene_id,
                    font_pill, accent_rgb, text_rgb,
                )
                if beat_label:   # show asset name only for fg beats
                    pil_frame = _draw_asset_label(
                        pil_frame, beat_label, font_label, highlight_rgb, fade=sub_fade
                    )
                if partial_narration:
                    pil_frame = _draw_subtitle_bar(
                        pil_frame, partial_narration, font_sub, text_rgb, fade=sub_fade
                    )

                bgr = cv2.cvtColor(np.array(pil_frame), cv2.COLOR_RGB2BGR)
                beat_frames.append(bgr)

            all_bgr_frames.extend(beat_frames)

            # Cross-fade into next beat (if there is one)
            if beat_idx < n_beats - 1:
                next_label, next_img = beat_images[beat_idx + 1]
                # Render first frame of next beat for the fade target
                if next_img is not None:
                    next_pil = _ken_burns(next_img, 0.0, pan_dx=-pan_dx, pan_dy=-pan_dy)
                else:
                    next_pil = Image.fromarray(
                        cv2.cvtColor(_gradient_canvas(), cv2.COLOR_BGR2RGB)
                    )
                # Add HUD to next frame too so fade looks consistent
                next_pil = _draw_chapter_pill(
                    next_pil, scene.chapter, scene_id,
                    font_pill, accent_rgb, text_rgb,
                )
                next_bgr = cv2.cvtColor(np.array(next_pil), cv2.COLOR_RGB2BGR)
                last_bgr = beat_frames[-1]
                fade_frames = _crossfade_frames(last_bgr, next_bgr, CROSSFADE_FRAMES)
                all_bgr_frames.extend(fade_frames)

        # ── Write to temp silent video ────────────────────────────────────
        temp_silent = project_dir / f"temp_silent_{scene_id}.mp4"
        fourcc = cv2.VideoWriter_fourcc(*"mp4v")
        out    = cv2.VideoWriter(str(temp_silent), fourcc, FPS, (WIDTH, HEIGHT))
        for frame in all_bgr_frames:
            out.write(frame)
        out.release()

        # ── Mux with narration audio ──────────────────────────────────────
        if audio_path.exists():
            cmd = [
                ffmpeg_exe, "-y",
                "-i", str(temp_silent),
                "-i", str(audio_path),
                "-c:v", "libx264", "-preset", "fast", "-crf", "18",
                "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "192k",
                "-shortest",
                str(output_mp4),
            ]
        else:
            cmd = [
                ffmpeg_exe, "-y",
                "-i", str(temp_silent),
                "-c:v", "libx264", "-preset", "fast", "-crf", "18",
                "-pix_fmt", "yuv420p",
                str(output_mp4),
            ]

        try:
            subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
            log.info("animation_scene_success", scene_id=scene_id, beats=n_beats)
        except subprocess.CalledProcessError as err:
            log.error(
                "animation_ffmpeg_failed",
                scene_id=scene_id,
                error=err.stderr.decode("utf-8", errors="ignore")[:400],
            )
            if temp_silent.exists():
                temp_silent.rename(output_mp4)

        if temp_silent.exists():
            temp_silent.unlink()

    elapsed = log.elapsed_ms("animation")
    log.info("animation_complete", duration_ms=elapsed)
    return state
