"""
AI Documentary Studio — Render Agent (Phase 4)

Concatenates all rendered scene mp4 files into a single final documentary video.
- Writes a list of files to be concatenated.
- Executes local FFmpeg concat command to compile the final video without re-encoding.
- Updates state.final_video_path with the final video location.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from director.state import ProjectState
from core.logging import get_logger


def run_render_pipeline(state: ProjectState) -> ProjectState:
    log = get_logger("render", state.project_dir)
    log.info("render_started", topic=state.topic)
    log.start_timer("render")

    project_dir = Path(state.project_dir)
    scenes_dir = project_dir / "renders" / "scenes"
    final_dir = project_dir / "renders" / "final"
    final_dir.mkdir(parents=True, exist_ok=True)

    import imageio_ffmpeg
    ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()

    # Find all generated scene mp4s sorted by scene id
    scene_files = sorted(list(scenes_dir.glob("scene_*.mp4")))
    if not scene_files:
        log.error("render_failed", error="No scene video files found to concatenate")
        return state

    # Create temporary concat list file
    list_path = project_dir / "renders" / "concat_list.txt"
    with open(list_path, "w") as f:
        for sf in scene_files:
            # Paths inside the text file must use forward slashes even on Windows,
            # or relative paths which are safest.
            f.write(f"file 'scenes/{sf.name}'\n")

    output_mp4 = final_dir / "output.mp4"

    # FFmpeg concat copy command (extremely fast, zero quality loss!)
    cmd = [
        ffmpeg_exe, "-y",
        "-f", "concat",
        "-safe", "0",
        "-i", str(list_path),
        "-c", "copy",
        str(output_mp4)
    ]

    try:
        subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=True
        )
        log.info("render_success", final_path=str(output_mp4))
        state.final_video_path = str(output_mp4)
    except subprocess.CalledProcessError as err:
        log.error(
            "render_ffmpeg_failed",
            error=err.stderr.decode("utf-8", errors="ignore")
        )

    # Clean up concat list file
    if list_path.exists():
        list_path.unlink()

    log.info("render_complete", duration_ms=log.elapsed_ms("render"))
    return state
