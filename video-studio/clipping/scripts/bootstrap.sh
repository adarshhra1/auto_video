#!/usr/bin/env bash
# Reproducible bootstrap. Python packages stay in the shared repo-local .venv.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
REPO_ROOT="$(cd "$ROOT/../.." && pwd)"
VENV="$REPO_ROOT/.venv"
PY="$VENV/bin/python"

echo "== Clipper bootstrap =="
OS="$(uname -s)"
ARCH="$(uname -m)"
echo "OS: $OS  Architecture: $ARCH"
if [ "$OS" != "Darwin" ]; then
  echo "ERROR: target environment is macOS; detected $OS. Native FFmpeg/Keychain assumptions may differ." >&2
  exit 1
fi
if [ ! -x "$PY" ]; then
  echo "ERROR: shared repo venv missing at $VENV" >&2
  echo "Create it from repo root (documented deviation: clipping shares root .venv):" >&2
  echo "  python3 -m venv .venv && .venv/bin/python -m pip install -e \"video-studio/clipping[test]\"" >&2
  exit 1
fi
if ! "$PY" -c "import sys; assert '.venv' in sys.executable; print('Python', sys.version.split()[0], sys.executable)"; then
  echo "ERROR: interpreter is not inside a .venv" >&2
  exit 1
fi
echo "Installing pinned Python dependencies into shared repo .venv only..."
"$PY" -m pip install --disable-pip-version-check -e "$ROOT[test]" >/dev/null
"$PY" - <<'PY'
import importlib.metadata as m
import sys
assert ".venv" in sys.executable, sys.executable
for name in ("httpx", "websockets", "pydantic", "PyYAML", "fastapi", "uvicorn", "jinja2", "numpy", "pillow", "pytest"):
    print(f"  {name} {m.version(name)}")
PY
if [ -x "$VENV/bin/ffmpeg" ] && [ -x "$VENV/bin/ffprobe" ]; then
  echo "FFmpeg/FFprobe: repo-local $VENV/bin"
else
  echo "WARNING: repo-local FFmpeg/FFprobe not found in $VENV/bin; install native FFmpeg with libx264 + AAC." >&2
fi
if command -v brew >/dev/null 2>&1; then
  echo "Optional native tools (not installed automatically): streamlink, yt-dlp (must be inside repo .venv if added later)."
fi
echo "Bootstrap checks passed. Run: scripts/clipper doctor --write-report"
