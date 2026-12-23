"""Disk/memory/CPU/thermal sampling and resource backpressure decisions."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any

from clipper.config import Config


@dataclass
class ResourceSample:
    free_disk_gb: float
    total_disk_gb: float
    memory_total_gb: float
    memory_used_gb: float
    memory_pressure: str
    cpu_load: float
    thermal: str
    state: str

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def memory_total_bytes() -> int:
    try:
        if sys.platform == "darwin":
            out = subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True, timeout=5)
            if out.returncode == 0 and out.stdout.strip().isdigit():
                return int(out.stdout.strip())
        page_size = os.sysconf("SC_PAGE_SIZE")
        pages = os.sysconf("SC_PHYS_PAGES")
        return int(page_size * pages)
    except Exception:
        return 0


def memory_used_bytes() -> int:
    """Best-effort used memory without third-party packages."""
    try:
        if sys.platform == "darwin":
            out = subprocess.run(["vm_stat"], capture_output=True, text=True, timeout=5)
            if out.returncode != 0:
                return 0
            page_size = 16384
            values: dict[str, int] = {}
            for line in out.stdout.splitlines():
                if "page size of" in line and "bytes" in line:
                    parts = line.split("page size of")
                    if len(parts) > 1:
                        digits = "".join(ch for ch in parts[1].split("bytes")[0] if ch.isdigit())
                        if digits:
                            page_size = int(digits)
                if ":" in line:
                    key, _, val = line.partition(":")
                    val = val.strip().rstrip(".")
                    if val.isdigit():
                        values[key.strip()] = int(val)
            active = values.get("Pages active", 0)
            wired = values.get("Pages wired down", 0)
            compressed = values.get("Pages occupied by compressor", 0)
            return (active + wired + compressed) * page_size
        out = subprocess.run(["ps", "-o", "rss=", "-p", str(os.getpid())], capture_output=True, text=True, timeout=5)
        if out.returncode == 0:
            return int(out.stdout.strip() or 0) * 1024
    except Exception:
        return 0
    return 0


def memory_pressure_state(total: int, used: int, sample_rate: float) -> str:
    if total <= 0:
        return "unknown"
    ratio = used / total
    if ratio >= 0.90:
        return "critical"
    if ratio >= 0.80:
        return "elevated"
    if sys.platform == "darwin":
        try:
            out = subprocess.run(["memory_pressure"], capture_output=True, text=True, timeout=5)
            text = (out.stdout or "").lower()
            if "critical" in text:
                return "critical"
            if "warning" in text:
                return "elevated"
        except Exception:
            pass
    return "normal"


def thermal_state() -> str:
    if sys.platform != "darwin":
        return "unknown"
    try:
        out = subprocess.run(["pmset", "-g", "therm"], capture_output=True, text=True, timeout=5)
        text = (out.stdout or "").lower()
        if "cpu_scheduler_limit" in text or "cpu_available" in text:
            return "elevated"
        return "nominal"
    except Exception:
        return "unknown"


def free_disk_gb(path: Path) -> tuple[float, float]:
    usage = shutil.disk_usage(path)
    return usage.free / (1024**3), usage.total / (1024**3)


def sample_resources(base_dir: Path, config: Config) -> ResourceSample:
    free_gb, total_gb = free_disk_gb(base_dir)
    total_mem = memory_total_bytes()
    used_mem = memory_used_bytes()
    pressure = memory_pressure_state(total_mem, used_mem, 0.0)
    used_gb = used_mem / (1024**3)
    total_mem_gb = total_mem / (1024**3)
    try:
        load = os.getloadavg()[0]
    except Exception:
        load = 0.0
    state = "ok"
    if free_gb < config.free_disk_reserve_gb:
        state = "disk_reserve"
    elif used_gb >= config.pause_new_work_memory_gb or pressure == "critical":
        state = "pause_new_work"
    elif used_gb >= config.app_memory_warning_gb or pressure == "elevated":
        state = "warn"
    return ResourceSample(
        free_disk_gb=round(free_gb, 3),
        total_disk_gb=round(total_gb, 3),
        memory_total_gb=round(total_mem_gb, 3),
        memory_used_gb=round(used_gb, 3),
        memory_pressure=pressure,
        cpu_load=round(load, 3),
        thermal=thermal_state(),
        state=state,
    )


class ResourceGate:
    """Backpressure controller. Active captures are never unloaded to make room."""

    def __init__(self, config: Config, base_dir: Path, sampler=None):
        self.config = config
        self.base_dir = base_dir
        self._sampler = sampler or (lambda: sample_resources(base_dir, config))
        self.paused = False
        self.events: list[dict[str, Any]] = []

    def sample(self) -> ResourceSample:
        return self._sampler()

    def can_start_acquisition(self) -> bool:
        state = self.sample().state
        return state not in {"disk_reserve"}

    def can_start_optional_work(self) -> bool:
        """VOD feature extraction / inference / rendering gate."""
        sample = self.sample()
        if sample.free_disk_gb < self.config.free_disk_reserve_gb:
            self._set_paused(True, "disk_reserve")
            return False
        if sample.memory_used_gb >= self.config.pause_new_work_memory_gb or sample.memory_pressure in {"critical", "elevated"}:
            self._set_paused(True, "memory")
            return False
        if self.paused:
            self._set_paused(False, "recovered")
        return True

    def _set_paused(self, value: bool, reason: str) -> None:
        if value != self.paused:
            self.paused = value
            self.events.append({"paused": value, "reason": reason})
