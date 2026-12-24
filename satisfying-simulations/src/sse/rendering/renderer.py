"""Bake-only frame renderer (Phase 5).

The renderer never advances physics or invents events. It loads the baked
frames/events and asks the run's Gate 2 theme module (designed assets, no
primitive-only style) to paint each frame at 1080x1920, appends the explicit
presentation-only loop fade to frame 0 (0.4 s) after the physical payoff hold,
and pipes RGB frames to FFmpeg H.264 High/yuv420p/BT.709.

A theme module lives beside the run render artefacts (path in
``simulation.renderer.theme_module``) and exposes::

    class Theme:
        def __init__(self, spec: dict, meta: dict, events: list[dict]) -> None: ...
        def draw_frame(self, image: PIL.Image.Image, frame: dict) -> None: ...

where ``image`` is RGB 1080x1920 (or scaled preview) in logical coordinates.
"""
from __future__ import annotations

import importlib.util
import os
import subprocess
from pathlib import Path
from typing import Any

from PIL import Image

from sse.bake.baker import LOOP_TRANSITION_SECONDS, load_bake
from sse.export.exporter import video_encode_args
from sse.paths import ffmpeg_bin
from sse.rendering.overlay import draw_overlay, overlay_value_sequence


class RenderError(RuntimeError):
    """Raised when the bake or theme module cannot render cleanly."""


def load_theme(theme_path: Path, spec: dict[str, Any], meta: dict[str, Any], events: list[dict[str, Any]]) -> Any:
    theme_path = Path(theme_path)
    if not theme_path.exists():
        raise RenderError(
            f"theme module not found: {theme_path}. Complete Gate 1-2 (designed visual "
            "assets) before rendering; primitive-only placeholders are not permitted."
        )
    spec_obj = importlib.util.spec_from_file_location("sse_run_theme", theme_path)
    if spec_obj is None or spec_obj.loader is None:
        raise RenderError(f"cannot import theme module: {theme_path}")
    module = importlib.util.module_from_spec(spec_obj)
    spec_obj.loader.exec_module(module)
    if not hasattr(module, "Theme"):
        raise RenderError("theme module must define class Theme with draw_frame(image, frame)")
    return module.Theme(spec, meta, events)


def _render_image(theme: Any, frame: dict[str, Any], width: int, height: int,
                  spec: dict[str, Any] | None = None, count: int | None = None) -> Image.Image:
    image = Image.new("RGB", (width, height), (0, 0, 0))
    theme.draw_frame(image, frame)
    if spec is not None and count is not None:
        draw_overlay(image, spec, count)
    return image


def render_from_bake(
    run_dir: Path,
    out_video_only: Path,
    spec: dict[str, Any],
    *,
    preview: bool = False,
    validate_pixels: bool = True,
) -> dict[str, Any]:
    """Render baked frames through the run theme module into video-only MP4."""
    run_dir = Path(run_dir)
    meta, frames, events = load_bake(run_dir)
    theme_rel = spec["simulation"]["renderer"]["theme_module"]
    theme_path = Path(theme_rel)
    if not theme_path.is_absolute():
        theme_path = run_dir / theme_path
    theme = load_theme(theme_path, spec, meta, events)
    width = 720 if preview else int(spec["width"])
    height = 1280 if preview else int(spec["height"])
    loop = meta.get("loop_transition") or {}
    loop_seconds = float(loop.get("seconds", LOOP_TRANSITION_SECONDS))
    fade_count = max(0, int(round(loop_seconds * int(meta["fps"]))))

    out_video_only = Path(out_video_only)
    out_video_only.parent.mkdir(parents=True, exist_ok=True)
    # Encode into a temporary sibling, then atomically replace the target only
    # after the full render passes (a failed/blank render never leaves or
    # overwrites a deliverable video-only file).
    tmp_video = out_video_only.with_name(
        f".{out_video_only.stem}.render-tmp{out_video_only.suffix or '.mp4'}"
    )
    cmd = [
        ffmpeg_bin(), "-y", "-hide_banner", "-loglevel", "error",
        "-f", "rawvideo", "-pix_fmt", "rgb24",
        "-s", f"{width}x{height}", "-r", str(int(meta["fps"])), "-i", "-",
        *video_encode_args(spec),
        str(tmp_video),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdin is not None
    first_image: Image.Image | None = None
    last_image: Image.Image | None = None
    blank_frames = 0
    try:
        counts = overlay_value_sequence(frames, spec)
        for index, frame in enumerate(frames):
            image = _render_image(theme, frame, width, height, spec, counts[index])
            if index == 0:
                first_image = image.copy()
            last_image = image
            if validate_pixels:
                extrema = image.getextrema()
                if all(low == high for low, high in extrema):
                    blank_frames += 1
            proc.stdin.write(image.tobytes())
        # Presentation-only loop transition appended AFTER the physical hold:
        # crossfade the final burst frame back to frame 0 over 0.4 s.
        if first_image is not None and last_image is not None and fade_count > 0:
            for step in range(1, fade_count + 1):
                alpha = step / float(fade_count)
                faded = Image.blend(last_image, first_image, alpha)
                proc.stdin.write(faded.tobytes())
        proc.stdin.close()
        stderr = proc.stderr.read().decode("utf-8", "replace") if proc.stderr else ""
        code = proc.wait()
        if code != 0:
            raise RenderError(f"ffmpeg video encode failed: {stderr[-800:]}")
        if validate_pixels and blank_frames == len(frames):
            raise RenderError("all rendered frames are uniform/blank")
        os.replace(tmp_video, out_video_only)
    except Exception:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        tmp_video.unlink(missing_ok=True)
        raise
    total_frames = len(frames) + fade_count
    return {
        "output": str(out_video_only),
        "preview": preview,
        "width": width,
        "height": height,
        "frame_count": total_frames,
        "baked_frame_count": len(frames),
        "fade_frame_count": fade_count,
        "duration_seconds": round(total_frames / float(meta["fps"]), 6),
        "blank_frames_detected": blank_frames,
        "overlay_count_start": counts[0] if counts else None,
        "overlay_count_peak": counts[-1] if counts else None,
        "overlay_value_start": counts[0] if counts else None,
        "overlay_value_end": counts[-1] if counts else None,
        "overlay_value_mode": (spec.get("overlay") or {}).get("count_mode"),
        "theme_module": str(theme_path),
        "state_hash": meta["state_hash"],
        "event_log_sha256": meta["event_log_sha256"],
    }
