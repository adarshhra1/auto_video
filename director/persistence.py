"""
AI Documentary Studio — State Persistence (v2)

Handles all JSON serialization/deserialization of ProjectState.
Phase 2: no API changes, but included here for completeness.
"""

from __future__ import annotations

import json
import shutil
import time
from pathlib import Path
from typing import Any

from rich.console import Console

from director.state import ProjectState

console = Console()


def get_state_path(project_dir: str) -> Path:
    return Path(project_dir) / "director" / "state.json"


def save_state(state: ProjectState) -> Path:
    """Serialize and write ProjectState to disk. Atomic write via temp file with retries."""
    path = get_state_path(state.project_dir)
    path.parent.mkdir(parents=True, exist_ok=True)

    data = state.to_dict()
    json_str = json.dumps(data, indent=2, ensure_ascii=False, default=str)

    # Write to temp file then rename for atomicity
    tmp_path = path.with_suffix(".tmp")
    
    for attempt in range(3):
        try:
            tmp_path.write_text(json_str, encoding="utf-8")
            # Using replace is atomic on POSIX, but might fail on Windows if target is open
            if path.exists():
                tmp_path.replace(path)
            else:
                tmp_path.rename(path)
            break
        except Exception as e:
            if attempt == 2:
                console.print(f"[red]Error saving state to {path}: {e}[/red]")
                raise
            time.sleep(0.1)

    console.print(f"[dim] State saved → {path}[/dim]")
    return path


def load_state(project_dir: str) -> ProjectState | None:
    """Load ProjectState from disk. Safely archives corrupted states."""
    path = get_state_path(project_dir)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return ProjectState(**data)
    except Exception as e:
        console.print(f"[yellow] Could not load state from {path}: {e}[/yellow]")
        try:
            backup_path = path.with_name(f"state.json.corrupted_{int(time.time())}")
            shutil.copy2(path, backup_path)
            console.print(f"[yellow] Archived corrupted state to: {backup_path.name}[/yellow]")
        except Exception as backup_err:
            console.print(f"[red] Failed to archive corrupted state: {backup_err}[/red]")
        return None


def save_json(data: Any, path: Path) -> None:
    """Generic JSON writer with safety retry."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    json_str = json.dumps(data, indent=2, ensure_ascii=False, default=str)
    
    tmp_path = path.with_suffix(".tmp")
    for attempt in range(3):
        try:
            tmp_path.write_text(json_str, encoding="utf-8")
            if path.exists():
                tmp_path.replace(path)
            else:
                tmp_path.rename(path)
            break
        except Exception:
            if attempt == 2:
                raise
            time.sleep(0.1)


def load_json(path: Path) -> Any | None:
    """Generic JSON loader. Returns None if file not found or corrupted."""
    path = Path(path)
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        console.print(f"[yellow] Corrupted JSON file {path.name} ignored: {e}[/yellow]")
        return None

