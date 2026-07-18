"""
AI Documentary Studio — Shared Utilities

Centralises helpers previously copy-pasted across every agent:
  - JSON parsing with markdown-fence stripping
  - Slug generation
  - Duration formatting
"""

from __future__ import annotations

import json
import re
from pathlib import Path


def parse_json(raw: str) -> list | dict:
    """
    Parse JSON from LLM output.

    Handles:
      - Plain JSON
      - ```json ... ``` fenced blocks
      - ``` ... ``` fenced blocks (no language tag)
      - Leading/trailing whitespace
    """
    raw = raw.strip()

    # Strip markdown code fences
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)```", raw, re.IGNORECASE)
    if fence_match:
        raw = fence_match.group(1).strip()

    # Strip any remaining leading ``` lines
    raw = re.sub(r"^```\w*\n?", "", raw)
    raw = re.sub(r"```$", "", raw).strip()

    try:
        return json.loads(raw)
    except json.JSONDecodeError as e:
        # Try to extract the first JSON object or array
        json_match = re.search(r"(\{[\s\S]*\}|\[[\s\S]*\])", raw)
        if json_match:
            return json.loads(json_match.group(1))
        raise ValueError(f"Could not parse JSON from LLM output: {e}\n\nRaw:\n{raw[:500]}")


def seconds_to_timestamp(seconds: int) -> str:
    """Convert integer seconds to HH:MM:SS or MM:SS."""
    h = seconds // 3600
    m = (seconds % 3600) // 60
    s = seconds % 60
    if h > 0:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


def slugify(text: str) -> str:
    """Convert topic text to a filesystem-safe slug."""
    from slugify import slugify as _slugify  # python-slugify
    return _slugify(text, separator="_")


def ensure_dir(path: Path) -> Path:
    """Create directory if it doesn't exist, return it."""
    path.mkdir(parents=True, exist_ok=True)
    return path
