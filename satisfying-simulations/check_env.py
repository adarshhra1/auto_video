#!/usr/bin/env python3
"""Check the repo-local environment for the Satisfying Simulation Engine."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from sse.validation.doctor import run_doctor  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check satisfying-simulations environment and dependencies.")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    report = run_doctor()
    if args.json:
        print(json.dumps(report, indent=2))
    elif report["passed"]:
        print("PASS: repo-local environment ready")
        print(f"  python: {report['python']['executable']} ({report['python']['version']})")
        print(f"  packages: {report['packages']}")
        print(f"  ffmpeg: {report['ffmpeg']['version']} ({report['ffmpeg']['path']})")
        print(f"  ffprobe: {report['ffprobe']['version']} ({report['ffprobe']['path']})")
        print(
            f"  aac encoders: {report['ffmpeg']['aac_encoders']} "
            f"(selected {report['ffmpeg']['selected_aac_encoder']})"
        )
        for warning in report["warnings"]:
            print(f"  warning: {warning}")
    else:
        print("FAIL: environment check failed")
        for err in report["errors"]:
            print(f"  - {err}")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
