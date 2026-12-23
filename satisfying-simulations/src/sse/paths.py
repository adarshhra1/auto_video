"""Repo-local path helpers for the Satisfying Simulation Engine."""
from __future__ import annotations

import os
from pathlib import Path

SSE_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = SSE_ROOT.parent
VENV_BIN = REPO_ROOT / ".venv" / "bin"
SPECS_DIR = SSE_ROOT / "specs"
TEMPLATES_DIR = SPECS_DIR / "templates"
APPROVED_SPECS_DIR = SPECS_DIR / "approved"
RUNS_DIR = SSE_ROOT / "runs"
ASSETS_DIR = SSE_ROOT / "assets"
THEMES_DIR = ASSETS_DIR / "themes"
FIXTURES_DIR = SSE_ROOT / "tests" / "fixtures"


def python_exe() -> str:
    """Return the repo-local interpreter path (never global Python)."""
    candidate = VENV_BIN / "python"
    if not candidate.exists():
        raise FileNotFoundError(f"repo-local venv interpreter not found: {candidate}")
    return str(candidate)


def _local_tool(name: str, env_var: str) -> str:
    env = os.environ.get(env_var)
    if env:
        if Path(env).exists():
            return env
        raise FileNotFoundError(f"{env_var} points to a missing file: {env}")
    local = VENV_BIN / name
    if local.exists():
        return str(local)
    raise FileNotFoundError(
        f"repo-local {name} not found at {local}; never fall back to a global tool"
    )


def ffmpeg_bin() -> str:
    return _local_tool("ffmpeg", "SATISFYING_FFMPEG")


def ffprobe_bin() -> str:
    return _local_tool("ffprobe", "SATISFYING_FFPROBE")
