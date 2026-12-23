#!/usr/bin/env python3
"""Reject rendered review frames with blank bands or near-empty content."""
from __future__ import annotations

import argparse
import json
import subprocess
import struct
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
FFMPEG = ROOT / ".venv/bin/ffmpeg"
WIDTH = 1080
HEIGHT = 1920


def pixel_stats(path: Path) -> dict[str, float]:
    """Decode the PNG and measure whether it actually contains a composition."""
    result = subprocess.run(
        [
            str(FFMPEG),
            "-v",
            "error",
            "-i",
            str(path),
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-",
        ],
        capture_output=True,
    )
    expected = WIDTH * HEIGHT * 3
    if result.returncode or len(result.stdout) != expected:
        return {"luma_std": 0.0, "top_dark": 1.0, "bottom_dark": 1.0}

    frame = np.frombuffer(result.stdout, dtype=np.uint8).reshape(HEIGHT, WIDTH, 3)
    luminance = frame.mean(axis=2)
    band = 160
    return {
        "luma_std": float(luminance.std()),
        "top_dark": float((luminance[:band] < 12).mean()),
        "bottom_dark": float((luminance[-band:] < 12).mean()),
    }


def inspect(path: Path) -> list[str]:
    issues: list[str] = []
    raw = path.read_bytes()
    if len(raw) < 50_000:
        issues.append("near-blank or incomplete frame file")
    if raw[:8] != b"\x89PNG\r\n\x1a\n":
        issues.append("not a PNG frame")
    elif len(raw) >= 24:
        width, height = struct.unpack(">II", raw[16:24])
        if (width, height) != (WIDTH, HEIGHT):
            issues.append(f"unexpected frame dimensions {width}x{height}")

    stats = pixel_stats(path)
    if stats["luma_std"] < 8:
        issues.append(f"near-blank frame (luma std {stats['luma_std']:.1f})")
    if stats["top_dark"] > 0.98:
        issues.append(f"top black band ({stats['top_dark']:.0%} dark)")
    if stats["bottom_dark"] > 0.98:
        issues.append(f"bottom black band ({stats['bottom_dark']:.0%} dark)")
    return issues


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("directory", type=Path)
    args = ap.parse_args()
    frames = sorted(args.directory.glob("frame-*.png"))
    issues = {str(path): inspect(path) for path in frames}
    issues = {path: values for path, values in issues.items() if values}
    result = {"ok": bool(frames) and not issues, "frames": len(frames), "issues": issues}
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result["ok"] else 1)


if __name__ == "__main__":
    main()
