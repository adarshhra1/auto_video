"""Environment and dependency doctor for the Satisfying Simulation Engine."""
from __future__ import annotations

import importlib
import platform
import subprocess
import sys
from pathlib import Path
from typing import Any

from sse.paths import REPO_ROOT, SSE_ROOT, VENV_BIN, ffmpeg_bin, ffprobe_bin

REQUIRED_PATHS = [
    "AGENTS.md",
    "PIPELINE.md",
    "requirements.txt",
    "specs/templates/default_sword_splitter.json",
    "specs/templates/visual_design_sheet.md",
    "specs/templates/theme_module.py",
    "pipeline.py",
    "src/sse/simulation/engine.py",
    "src/sse/bake/baker.py",
    "src/sse/audio/synth.py",
    "src/sse/export/verify.py",
    "src/sse/rendering/renderer.py",
    "tests/unit",
    "tests/integration",
    "tests/fixtures",
    "runs",
]


def _package_version(name: str) -> str | None:
    try:
        module = importlib.import_module(name)
    except Exception:  # noqa: BLE001
        return None
    return str(getattr(module, "__version__", getattr(module, "version", "unknown")))


def _tool_version(binary: str, flag: str = "-version") -> str | None:
    try:
        proc = subprocess.run([binary, flag], capture_output=True, text=True, check=False)
    except Exception:  # noqa: BLE001
        return None
    text = (proc.stdout or proc.stderr or "").strip().splitlines()
    return text[0] if text else None


def read_requirements(path: Path | None = None) -> dict[str, str]:
    path = path or (SSE_ROOT / "requirements.txt")
    pinned: dict[str, str] = {}
    if not path.exists():
        return pinned
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "==" in line:
            name, version = line.split("==", 1)
            pinned[name.strip().lower()] = version.strip()
    return pinned


def check_environment() -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []
    venv_python = (VENV_BIN / "python").resolve() if (VENV_BIN / "python").exists() else None
    current_python = Path(sys.executable).resolve()
    expected_prefix = (REPO_ROOT / ".venv").resolve()
    actual_prefix = Path(sys.prefix).resolve()
    # macOS venv python symlinks resolve back to the Homebrew interpreter, so
    # compare sys.prefix (the active environment) instead of only executable.
    is_venv = venv_python is not None and actual_prefix == expected_prefix
    if not is_venv:
        errors.append(
            f"interpreter {current_python} has prefix {actual_prefix}, not the repo-local "
            f"venv {expected_prefix}; run with ../.venv/bin/python"
        )

    pinned = read_requirements()
    packages: dict[str, str | None] = {}
    import_names = {
        "pillow": "PIL",
        "pymunk": "pymunk",
        "numpy": "numpy",
        "pytest": "pytest",
        "cffi": "cffi",
        "pycparser": "pycparser",
    }
    for name in sorted(pinned):
        if name in import_names:
            version = _package_version(import_names[name])
            packages[name] = version
            expected = pinned[name]
            if version != expected:
                errors.append(f"package {name} is {version!r}, requirements pin {expected!r}")
    if packages.get("pymunk") is None:
        errors.append("pymunk is not importable; install requirements.txt into the repo .venv")
    elif not str(packages["pymunk"]).startswith("7."):
        errors.append(f"pymunk is {packages['pymunk']}, Section 5.1 requires Pymunk 7")
    if int(packages.get("pymunk", "0").split(".")[0] or 0) < 7:
        errors.append("pymunk 7+ required")

    ffmpeg_version = None
    ffprobe_version = None
    try:
        ffmpeg_version = _tool_version(ffmpeg_bin())
    except Exception as exc:  # noqa: BLE001
        errors.append(f"ffmpeg unavailable: {exc}")
    try:
        ffprobe_version = _tool_version(ffprobe_bin())
    except Exception as exc:  # noqa: BLE001
        errors.append(f"ffprobe unavailable: {exc}")

    missing_paths = [rel for rel in REQUIRED_PATHS if not (SSE_ROOT / rel).exists()]
    for rel in missing_paths:
        errors.append(f"required project path missing: {rel}")

    aac_encoders: list[str] = []
    selected_aac_encoder: str | None = None
    try:
        from sse.export.exporter import ffmpeg_encoder_names, select_aac_encoder

        available = ffmpeg_encoder_names()
        aac_encoders = [name for name in ("aac", "aac_at") if name in available]
        selected_aac_encoder = select_aac_encoder()
        if selected_aac_encoder == "aac":
            warnings.append(
                "aac_at encoder unavailable; falling back to native ABR AAC "
                "(nominal bitrate is still passed but measured stream bitrate can be lower)"
            )
    except Exception as exc:  # noqa: BLE001
        warnings.append(f"could not inspect FFmpeg AAC encoders: {exc}")

    return {
        "passed": not errors,
        "errors": errors,
        "warnings": warnings,
        "python": {
            "version": platform.python_version(),
            "executable": str(current_python),
            "repo_venv_python": None if venv_python is None else str(venv_python),
            "is_repo_venv": is_venv,
            "prefix": sys.prefix,
        },
        "packages": packages,
        "pinned_requirements": pinned,
        "ffmpeg": {
            "path": None,
            "version": ffmpeg_version,
            "aac_encoders": aac_encoders,
            "selected_aac_encoder": selected_aac_encoder,
        },
        "ffprobe": {"path": None, "version": ffprobe_version},
        "repo_root": str(REPO_ROOT),
        "sse_root": str(SSE_ROOT),
    }


def run_doctor() -> dict[str, Any]:
    report = check_environment()
    try:
        report["ffmpeg"]["path"] = ffmpeg_bin()
    except Exception:  # noqa: BLE001
        pass
    try:
        report["ffprobe"]["path"] = ffprobe_bin()
    except Exception:  # noqa: BLE001
        pass
    return report
