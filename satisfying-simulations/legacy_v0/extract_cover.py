#!/usr/bin/env python3
"""Extract a deliberate cover frame from a rendered video."""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _ffmpeg() -> str:
    import os
    env = os.environ.get("SATISFYING_FFMPEG")
    if env and Path(env).exists():
        return env
    local = ROOT / ".venv" / "bin" / "ffmpeg"
    return str(local) if local.exists() else "ffmpeg"


def extract_cover(video: Path, out_path: Path, percent: float = 80.0) -> Path:
    probe = subprocess.run(
        [_ffmpeg().replace("ffmpeg", "ffprobe"), "-v", "error", "-show_entries", "format=duration",
         "-of", "default=nw=1:nk=1", str(video)],
        capture_output=True, text=True, check=True,
    )
    dur = float(probe.stdout.strip())
    t = max(0.0, min(dur - 0.12, dur * percent / 100.0))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    for backoff in (0.0, 0.12, 0.3, 0.6):
        tt = max(0.0, t - backoff)
        subprocess.run(
            [_ffmpeg(), "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{tt:.3f}", "-i", str(video),
             "-frames:v", "1", "-q:v", "2", str(out_path)],
            check=True,
        )
        if out_path.exists() and out_path.stat().st_size > 0:
            return out_path
    raise RuntimeError(f"could not extract cover at {t:.3f}s from {video}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Extract a cover frame from a video.")
    parser.add_argument("video", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--percent", type=float, default=80.0)
    args = parser.parse_args(argv)
    path = extract_cover(args.video, args.out, args.percent)
    print(f"Cover: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
