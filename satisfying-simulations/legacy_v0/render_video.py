#!/usr/bin/env python3
"""One-command entry point: render a satisfying simulation from a concept spec."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from simengine.render import render_video  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Render a Satisfying Simulation Engine video from a concept spec.")
    parser.add_argument("--spec", type=Path, required=True, help="Concept spec JSON")
    parser.add_argument("--preview", action="store_true", help="Render 720x1280 preview at 30 fps")
    parser.add_argument("--out-dir", type=Path, default=None, help="Output directory (default outputs/)")
    parser.add_argument("--cover-percent", type=float, default=80.0)
    parser.add_argument("--skip-verify", action="store_true")
    args = parser.parse_args(argv)
    report = render_video(
        args.spec,
        preview=args.preview,
        out_dir=args.out_dir,
        cover_percent=args.cover_percent,
        skip_verify=args.skip_verify,
    )
    print(json.dumps({
        "output": report["output"],
        "contact_sheet": report["contact_sheet"],
        "cover": report["cover"],
        "mode_summary": report["mode_summary"],
        "audio": report["audio"],
        "verify": report["verify"],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
