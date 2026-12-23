#!/usr/bin/env python3
"""Build the 0/25/50/75/90/100 percent contact sheet for a rendered video."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
PERCENTS = [0.0, 0.25, 0.50, 0.75, 0.90, 1.0]


def _ffmpeg() -> str:
    import os
    env = os.environ.get("SATISFYING_FFMPEG")
    if env and Path(env).exists():
        return env
    local = ROOT / ".venv" / "bin" / "ffmpeg"
    return str(local) if local.exists() else "ffmpeg"


def _duration(video: Path) -> float:
    out = subprocess.run(
        [_ffmpeg().replace("ffmpeg", "ffprobe"), "-v", "error", "-show_entries", "format=duration",
         "-of", "default=nw=1:nk=1", str(video)],
        capture_output=True, text=True, check=True,
    )
    return float(out.stdout.strip())


def extract_frame(video: Path, t: float, out: Path) -> None:
    for backoff in (0.0, 0.12, 0.3, 0.6):
        tt = max(0.0, t - backoff)
        subprocess.run(
            [_ffmpeg(), "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{tt:.3f}", "-i", str(video),
             "-frames:v", "1", str(out)],
            check=True,
        )
        if out.exists() and out.stat().st_size > 0:
            return
    raise RuntimeError(f"could not extract frame at {t:.3f}s from {video}")


def make_sheet(video: Path, out_path: Path, percents: list[float] | None = None) -> Path:
    percents = percents or PERCENTS
    dur = _duration(video)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        frames = []
        for pct in percents:
            t = max(0.0, min(max(0.0, dur - 0.12), dur * pct))
            frame_path = Path(tmp) / f"f_{int(pct * 100)}.png"
            extract_frame(video, t, frame_path)
            frames.append((pct, t, Image.open(frame_path).convert("RGB").copy()))
        cell_w = 360
        cell_h = int(round(cell_w * 16 / 9))
        label_h = 44
        cols = 3
        rows = (len(frames) + cols - 1) // cols
        sheet = Image.new("RGB", (cols * cell_w, rows * (cell_h + label_h)), (18, 18, 22))
        draw = ImageDraw.Draw(sheet)
        try:
            font = ImageFont.load_default(size=22)
        except Exception:
            font = ImageFont.load_default()
        for i, (pct, t, img) in enumerate(frames):
            img = img.resize((cell_w, cell_h), Image.Resampling.LANCZOS)
            x = (i % cols) * cell_w
            y = (i // cols) * (cell_h + label_h)
            sheet.paste(img, (x, y))
            draw.text((x + 12, y + cell_h + 10), f"{int(pct * 100)}%  t={t:.2f}s", fill=(235, 235, 235), font=font)
        sheet.save(out_path, quality=90)
    return out_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Make a satisfying simulation contact sheet.")
    parser.add_argument("video", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--percentages", default="0,0.25,0.5,0.75,0.9,1.0")
    args = parser.parse_args(argv)
    percents = [float(x) for x in args.percentages.split(",")]
    path = make_sheet(args.video, args.out, percents)
    print(json.dumps({"contact_sheet": str(path)}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
