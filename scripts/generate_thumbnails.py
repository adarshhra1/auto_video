#!/usr/bin/env python3
"""Create thumbnails and covers from the video's main asset hero image.

The active rule is asset-first: pass ``--asset-image`` with an enlarged,
high-resolution hero rendering of the video's main asset (for the Astrolabe
Reliquary / sword videos, the ceremonial sword blade). The legacy video-frame
fallback is kept only for projects that do not have a reusable asset yet.
"""
from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
FFMPEG = ROOT / ".venv/bin/ffmpeg"
FFPROBE = ROOT / ".venv/bin/ffprobe"
INK = (7, 9, 13)


def run(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, cwd=ROOT, check=True, text=True, capture_output=True)


def prepare_asset_base(
    asset_image: Path,
    out_png: Path,
    width: int,
    height: int,
) -> None:
    """Cover-fit an asset hero image into the target canvas."""
    with Image.open(asset_image) as source:
        rgba = source.convert("RGBA")
        scale = max(width / rgba.width, height / rgba.height)
        new_size = (
            max(1, round(rgba.width * scale)),
            max(1, round(rgba.height * scale)),
        )
        resized = rgba.resize(new_size, Image.Resampling.LANCZOS)
        left = (new_size[0] - width) // 2
        top = (new_size[1] - height) // 2
        cropped = resized.crop((left, top, left + width, top + height))
        canvas = Image.new("RGBA", (width, height), (*INK, 255))
        canvas.alpha_composite(cropped)
        canvas.convert("RGB").save(out_png)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--video", type=Path, required=True)
    parser.add_argument("--title", required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument(
        "--asset-image",
        type=Path,
        default=None,
        help="Enlarged hero image of the video's main asset (preferred).",
    )
    parser.add_argument(
        "--main-asset",
        default=None,
        help="Name of the video's main asset (recorded in thumbnail_source.json).",
    )
    args = parser.parse_args()

    args.out_dir.mkdir(parents=True, exist_ok=True)
    words = args.title.split()
    lines: list[str] = []
    line = ""
    for word in words:
        if len(line) + len(word) + 1 > 28 and line:
            lines.append(line)
            line = word
        else:
            line = (line + " " + word).strip()
    if line:
        lines.append(line)
    title_file = args.out_dir / "thumbnail_title.txt"
    title_file.write_text("\n".join(lines[:3]), encoding="utf-8")

    font = (
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf"
        if Path("/System/Library/Fonts/Supplemental/Arial Bold.ttf").exists()
        else "/System/Library/Fonts/Arial.ttf"
    )
    overlay = (
        f"drawtext=fontfile='{font}':textfile='{title_file}':fontcolor=white:"
        "fontsize=52:line_spacing=8:box=1:boxcolor=black@0.72:boxborderw=22:"
        "x=54:y=54"
    )
    yt = args.out_dir / "youtube_thumbnail.jpg"
    ig = args.out_dir / "instagram_cover.jpg"

    if args.asset_image is not None:
        if not args.asset_image.is_file():
            raise SystemExit(f"asset hero image not found: {args.asset_image}")
        yt_base = args.out_dir / ".youtube_asset_base.png"
        ig_base = args.out_dir / ".instagram_asset_base.png"
        prepare_asset_base(args.asset_image, yt_base, 1280, 720)
        prepare_asset_base(args.asset_image, ig_base, 1080, 1920)
        try:
            run(
                [
                    str(FFMPEG),
                    "-y",
                    "-i",
                    str(yt_base),
                    "-frames:v",
                    "1",
                    "-vf",
                    overlay,
                    "-q:v",
                    "2",
                    str(yt),
                ]
            )
            run(
                [
                    str(FFMPEG),
                    "-y",
                    "-i",
                    str(ig_base),
                    "-frames:v",
                    "1",
                    "-vf",
                    overlay,
                    "-q:v",
                    "2",
                    str(ig),
                ]
            )
        finally:
            yt_base.unlink(missing_ok=True)
            ig_base.unlink(missing_ok=True)
        source = "main_asset"
        frame_s = None
    else:
        # Legacy fallback for projects without a reusable asset: sample frame 0.
        at = 0.0
        run(
            [
                str(FFMPEG),
                "-y",
                "-ss",
                str(at),
                "-i",
                str(args.video),
                "-frames:v",
                "1",
                "-vf",
                "scale=1280:720:force_original_aspect_ratio=increase,"
                f"crop=1280:720,{overlay}",
                "-q:v",
                "2",
                str(yt),
            ]
        )
        run(
            [
                str(FFMPEG),
                "-y",
                "-ss",
                str(at),
                "-i",
                str(args.video),
                "-frames:v",
                "1",
                "-vf",
                "scale=1080:1920:force_original_aspect_ratio=increase,"
                f"crop=1080:1920,{overlay}",
                "-q:v",
                "2",
                str(ig),
            ]
        )
        source = "video_frame_fallback"
        frame_s = round(at, 2)

    title_file.unlink(missing_ok=True)
    report = {
        "ok": True,
        "youtube_thumbnail": str(yt),
        "instagram_cover": str(ig),
        "source": source,
        "asset_image": str(args.asset_image) if args.asset_image else None,
        "main_asset": args.main_asset,
        "frame_s": frame_s,
    }
    (args.out_dir / "thumbnail_source.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
