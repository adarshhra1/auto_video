"""
AI Documentary Studio — State Persistence (v2)

Handles all JSON serialization/deserialization of ProjectState.
Phase 2: no API changes, but included here for completeness.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from rich.console import Console

from director.state import ProjectState

console = Console()


def get_state_path(project_dir: str) -> Path:
    return Path(project_dir) / "director" / "state.json"


def save_state(state: ProjectState) -> Path:
    """Serialize and write ProjectState to disk. Atomic write via temp file."""
    path = get_state_path(state.project_dir)
    path.parent.mkdir(parents=True, exist_ok=True)

    data = state.to_dict()
    json_str = json.dumps(data, indent=2, ensure_ascii=False, default=str)

    # Write to temp file then rename for atomicity
    tmp_path = path.with_suffix(".tmp")
    tmp_path.write_text(json_str, encoding="utf-8")
    tmp_path.replace(path)

    console.print(f"[dim] State saved → {path}[/dim]")
    return path


def load_state(project_dir: str) -> ProjectState | None:
    """Load ProjectState from disk. Returns None if not found."""
    path = get_state_path(project_dir)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return ProjectState(**data)
    except Exception as e:
        console.print(f"[yellow]️  Could not load state from {path}: {e}[/yellow]")
        return None


def save_json(data: Any, path: Path) -> None:
    """Generic JSON writer. Creates parent directories."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, indent=2, ensure_ascii=False, default=str),
        encoding="utf-8",
    )


def load_json(path: Path) -> Any | None:
    """Generic JSON loader. Returns None if file not found."""
    path = Path(path)
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None
