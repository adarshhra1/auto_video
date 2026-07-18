"""
AI Documentary Studio — Animation Generator (Phase 3)

Generates video frames for each storyboard scene and merges them with narration audio.
- Renders beautiful visual frames containing background gradients, characters as stylized cards,
  visual notes, and subtitles using Pillow.
- Applies subtle camera movement (continuous zoom-in transition) at 24fps.
- Encodes silent frames via OpenCV and merges with gTTS narration audio using local FFmpeg.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from director.state import ProjectState
from core.logging import get_logger

# Use default system font or fall back to basic font
def _get_font(size: int) -> ImageFont.ImageFont:
    try:
        # Mac standard fonts
        return ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", size)
    except IOError:
        try:
            return ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial.ttf", size)
        except IOError:
            return ImageFont.load_default()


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

    width, height = 1280, 720
    fps = 24

    palette = state.style_bible.palette
    bg_color = palette.primary or "#1A1A2E"
    accent_color = palette.accent or "#E94560"
    highlight_color = palette.highlight or "#F5A623"
    text_color = palette.text or "#FFFFFF"

    # Resolve colors to RGB tuples
    def hex_to_rgb(hex_str: str) -> tuple[int, int, int]:
        h = hex_str.lstrip('#')
        if len(h) == 6:
            return tuple(int(h[i:i+2], 16) for i in (0, 2, 4))
        return (26, 26, 46)

    bg_rgb = hex_to_rgb(bg_color)
    accent_rgb = hex_to_rgb(accent_color)
    highlight_rgb = hex_to_rgb(highlight_color)
    text_rgb = hex_to_rgb(text_color)

    font_title = _get_font(28)
    font_body = _get_font(20)
    font_sub = _get_font(24)

    for scene in state.storyboard:
        scene_id = scene.scene
        output_mp4 = scenes_dir / f"scene_{scene_id:03d}.mp4"

        # Cache: skip if already generated
        if output_mp4.exists() and output_mp4.stat().st_size > 0:
            log.info("animation_cached", scene_id=scene_id, path=str(output_mp4))
            continue

        log.info("animation_rendering_scene", scene_id=scene_id)

        # Get audio narration file
        audio_path = project_dir / "audio" / "narration" / f"scene_{scene_id:03d}.mp3"
        
        # Determine scene duration
        duration = float(scene.duration) if scene.duration > 0 else 8.0
        
        # Total frames to generate
        total_frames = int(duration * fps)

        # Temp silent video path
        temp_silent = project_dir / f"temp_silent_{scene_id}.mp4"

        # Set up OpenCV VideoWriter
        fourcc = cv2.VideoWriter_fourcc(*'mp4v')
        out = cv2.VideoWriter(str(temp_silent), fourcc, fps, (width, height))

        # Generate frames
        for frame_idx in range(total_frames):
            # 1. Base frame with gradient/solid background
            img = Image.new("RGB", (width, height), bg_rgb)
            draw = ImageDraw.Draw(img)

            # Apply subtle camera zoom effect (100% to 106%)
            zoom = 1.0 + (frame_idx / total_frames) * 0.06

            # 2. Draw chapter and scene ID header
            header_text = f"Chapter: {scene.chapter} | Scene {scene_id}"
            draw.text((40, 30), header_text, font=font_title, fill=highlight_rgb)

            # 3. Draw visual elements (characters/props as cards)
            # Layout character circles dynamically
            char_list = [c for c in scene.assets if c.strip()]
            num_chars = len(char_list)
            for char_idx, char_name in enumerate(char_list):
                # Calculate center coordinates with zoom factor
                cx = int(width / (num_chars + 1) * (char_idx + 1))
                cy = int(height * 0.45)
                radius = int(80 * zoom)

                # Draw character circle
                draw.ellipse(
                    [cx - radius, cy - radius, cx + radius, cy + radius],
                    fill=accent_rgb,
                    outline=text_rgb,
                    width=3
                )
                # Draw character label
                label_y = cy + radius + 15
                draw.text(
                    (cx - len(char_name) * 5, label_y),
                    char_name,
                    font=font_body,
                    fill=text_rgb
                )

            # Draw background label in corner
            if scene.background:
                bg_label = f"Background: {scene.background}"
                draw.text((40, height - 120), bg_label, font=font_body, fill=highlight_rgb)

            # 4. Draw narration text wrapped centered at the bottom (subtitles)
            # Find narration from script scenes
            narration_text = ""
            if state.script and scene_id - 1 < len(state.script.scenes):
                narration_text = state.script.scenes[scene_id - 1].narration

            # Wrap narration text
            words = narration_text.split()
            lines = []
            current_line = []
            for w in words:
                current_line.append(w)
                # rough wrapping at 60 chars
                if len(" ".join(current_line)) > 60:
                    lines.append(" ".join(current_line))
                    current_line = []
            if current_line:
                lines.append(" ".join(current_line))

            sub_y = height - 80 - (len(lines) * 25)
            for line_idx, line in enumerate(lines):
                line_w = len(line) * 10
                draw.text(
                    (int(width / 2 - line_w / 2), sub_y + line_idx * 30),
                    line,
                    font=font_sub,
                    fill=text_rgb
                )

            # 5. Convert Image to OpenCV BGR format and write
            frame = cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)
            out.write(frame)

        out.release()

        # Merge audio & video using local FFmpeg
        if audio_path.exists():
            cmd = [
                ffmpeg_exe, "-y",
                "-i", str(temp_silent),
                "-i", str(audio_path),
                "-c:v", "libx264", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "128k",
                "-shortest",
                str(output_mp4)
            ]
        else:
            cmd = [
                ffmpeg_exe, "-y",
                "-i", str(temp_silent),
                "-c:v", "libx264", "-pix_fmt", "yuv420p",
                str(output_mp4)
            ]

        try:
            subprocess.run(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=True
            )
            log.info("animation_scene_success", scene_id=scene_id)
        except subprocess.CalledProcessError as err:
            log.error(
                "animation_ffmpeg_failed",
                scene_id=scene_id,
                error=err.stderr.decode("utf-8", errors="ignore")
            )
            # Copy silent temp as fallback
            if temp_silent.exists():
                temp_silent.rename(output_mp4)

        if temp_silent.exists():
            temp_silent.unlink()

    log.info("animation_complete", duration_ms=log.elapsed_ms("animation"))
    return state
