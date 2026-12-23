"""Repo-local FFmpeg/FFprobe discovery and subprocess helper (argument arrays only)."""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
REPO_ROOT = PROJECT_ROOT.parents[1]


def _first_existing(candidates: list[Path | None]) -> str | None:
    for candidate in candidates:
        if candidate and candidate.exists():
            return str(candidate)
    return None


def ffmpeg_bin() -> str:
    env = os.environ.get("CLIPPER_FFMPEG") or os.environ.get("FFMPEG_PATH")
    if env and Path(env).exists():
        return env
    found = _first_existing([
        REPO_ROOT / ".venv" / "bin" / "ffmpeg",
        REPO_ROOT / ".venv" / "bin" / "ffmpeg.exe",
    ])
    if found:
        return found
    which = shutil.which("ffmpeg")
    if which:
        return which
    raise RuntimeError("FFmpeg not found; expected repo .venv/bin/ffmpeg or Homebrew ffmpeg")


def ffprobe_bin() -> str:
    env = os.environ.get("CLIPPER_FFPROBE") or os.environ.get("FFPROBE_PATH")
    if env and Path(env).exists():
        return env
    found = _first_existing([
        REPO_ROOT / ".venv" / "bin" / "ffprobe",
        REPO_ROOT / ".venv" / "bin" / "ffprobe.exe",
    ])
    if found:
        return found
    which = shutil.which("ffprobe")
    if which:
        return which
    raise RuntimeError("FFprobe not found; expected repo .venv/bin/ffprobe or Homebrew ffprobe")


def run_cmd(args: list[str], timeout: float | None = None, check: bool = False) -> subprocess.CompletedProcess:
    result = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    if check and result.returncode != 0:
        raise RuntimeError(f"command failed ({result.returncode}): {args[0]} {args[1] if len(args) > 1 else ''}: {result.stderr[:500]}")
    return result
