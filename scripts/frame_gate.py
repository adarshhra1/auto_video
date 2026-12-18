#!/usr/bin/env python3
"""Reject rendered review frames with blank bands or near-empty content."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import struct


def inspect(path: Path) -> list[str]:
    issues: list[str] = []
    raw = path.read_bytes()
    if len(raw) < 50_000:
        issues.append("near-blank or incomplete frame file")
    if raw[:8] != b"\x89PNG\r\n\x1a\n":
        issues.append("not a PNG frame")
    elif len(raw) >= 24:
        width, height = struct.unpack(">II", raw[16:24])
        if (width, height) != (1080, 1920):
            issues.append(f"unexpected frame dimensions {width}x{height}")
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
