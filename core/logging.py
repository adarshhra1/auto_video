"""
AI Documentary Studio — Structured Logger

Writes structured JSON log events to:
  - projects/<slug>/logs/pipeline.log  (JSON lines, one event per line)
  - Console (via rich, coloured)

Usage:
    from core.logging import get_logger
    log = get_logger("research", project_dir="/path/to/project")
    log.info("research_started", topic="Mahabharata")
    log.error("llm_failed", stage="research", error="timeout")
"""

from __future__ import annotations

import json
import logging
import sys
import time
from pathlib import Path
from typing import Any, Optional



class PipelineLogger:
    """
    Structured JSON logger for a single pipeline project.
    Thread-safe; flushes on every write.
    """

    def __init__(self, component: str, log_path: Optional[Path] = None):
        self.component = component
        self.log_path = log_path
        self._start_times: dict[str, float] = {}

        # Ensure log directory exists safely
        if log_path:
            try:
                log_path.parent.mkdir(parents=True, exist_ok=True)
            except Exception as e:
                # Fallback: print to stderr, disable log_path to prevent subsequent failures
                print(f"Warning: Failed to create log directory: {e}", file=sys.stderr)
                self.log_path = None

    def _write(self, level: str, event: str, **fields: Any) -> None:
        record = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "level": level,
            "component": self.component,
            "event": event,
            **fields,
        }
        line = json.dumps(record, default=str)

        # Write to file safely
        if self.log_path:
            try:
                with open(self.log_path, "a", encoding="utf-8") as f:
                    f.write(line + "\n")
            except Exception as e:
                # Fallback: print directly to stderr and continue
                print(f"Warning: Failed to write to pipeline log file: {e}", file=sys.stderr)


        # Console output with colour
        _print_log(level, self.component, event, fields)

    def info(self, event: str, **fields: Any) -> None:
        self._write("INFO", event, **fields)

    def warning(self, event: str, **fields: Any) -> None:
        self._write("WARN", event, **fields)

    def error(self, event: str, **fields: Any) -> None:
        self._write("ERROR", event, **fields)

    def start_timer(self, key: str) -> None:
        self._start_times[key] = time.monotonic()

    def elapsed_ms(self, key: str) -> int:
        if key not in self._start_times:
            return 0
        return int((time.monotonic() - self._start_times[key]) * 1000)


# 
# Console printing
# 

_LEVEL_COLORS = {
    "INFO":  "cyan",
    "WARN":  "yellow",
    "ERROR": "red",
}

try:
    from rich.console import Console as RichConsole
    _console = RichConsole()

    def _print_log(level: str, component: str, event: str, fields: dict) -> None:
        color = _LEVEL_COLORS.get(level, "white")
        extra = " ".join(f"[dim]{k}=[/dim][white]{v}[/white]" for k, v in fields.items() if v is not None)
        _console.print(
            f"[{color}][{level}][/{color}] [{color}]{component}[/{color}] {event} {extra}"
        )
except ImportError:
    def _print_log(level: str, component: str, event: str, fields: dict) -> None:
        extra = " ".join(f"{k}={v}" for k, v in fields.items() if v is not None)
        print(f"[{level}] {component} {event} {extra}")


# 
# Factory
# 

def get_logger(component: str, project_dir: Optional[str] = None) -> PipelineLogger:
    """
    Get a structured logger for the given component.

    Args:
        component: e.g., "research", "script", "illustration"
        project_dir: absolute path to the project directory.
                     If None, logs to console only.
    """
    log_path = None
    if project_dir:
        log_path = Path(project_dir) / "logs" / "pipeline.log"

    return PipelineLogger(component=component, log_path=log_path)
