#!/usr/bin/env python3
"""Reject thumbnail assets that are malformed, blank, or not asset-first."""
from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FFPROBE = ROOT / ".venv/bin/ffprobe"


def probe(path: Path) -> dict:
    p = subprocess.run(
        [
            str(FFPROBE),
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height",
            "-of",
            "json",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(p.stdout)["streams"][0]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--youtube", type=Path, required=True)
    ap.add_argument("--instagram", type=Path, required=True)
    ap.add_argument("--title", required=True)
    ap.add_argument(
        "--source-json",
        type=Path,
        default=None,
        help="thumbnail_source.json from generate_thumbnails.py (defaults next to --youtube)",
    )
    a = ap.parse_args()
    issues: list[str] = []
    for path, w, h in [(a.youtube, 1280, 720), (a.instagram, 1080, 1920)]:
        if not path.is_file():
            issues.append(f"missing {path}")
            continue
        if path.stat().st_size < 20_000:
            issues.append(f"suspiciously small {path.name}")
        try:
            d = probe(path)
            if (d.get("width"), d.get("height")) != (w, h):
                issues.append(f"{path.name} must be {w}x{h}, got {d}")
        except Exception as e:
            issues.append(f"cannot inspect {path.name}: {e}")

    source_json = a.source_json or (a.youtube.parent / "thumbnail_source.json")
    if source_json.is_file():
        try:
            source = json.loads(source_json.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as e:
            issues.append(f"cannot read {source_json.name}: {e}")
        else:
            if source.get("source") != "main_asset":
                issues.append(
                    "thumbnails were not generated from the enlarged main asset "
                    f"(source={source.get('source')!r}); pass --asset-image with the "
                    "video's main-asset hero render"
                )
            if source.get("source") == "main_asset" and not source.get("asset_image"):
                issues.append("main-asset thumbnail report has no asset_image path")

    words = a.title.split()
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
    if len(lines) > 3:
        issues.append("title needs more than 3 lines; shorten the title/hook")
    result = {"ok": not issues, "issues": issues, "title_lines": lines}
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if not issues else 1)


if __name__ == "__main__":
    main()
