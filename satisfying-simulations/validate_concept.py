#!/usr/bin/env python3
"""Validate a Satisfying Simulation Engine v2 JSON spec (default format A).

Usage:
  ../.venv/bin/python validate_concept.py specs/templates/default_sword_splitter.json
  ../.venv/bin/python validate_concept.py spec.json --json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from sse.validation.spec import validate_spec  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate a satisfying simulation concept spec.")
    parser.add_argument("spec", type=Path, help="Path to spec JSON")
    parser.add_argument("--json", action="store_true", help="Emit machine-readable result")
    args = parser.parse_args(argv)
    try:
        spec = json.loads(args.spec.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        errors = [f"cannot parse JSON: {exc}"]
        spec = {}
    else:
        errors = validate_spec(spec)
    if args.json:
        print(json.dumps({"spec": str(args.spec), "valid": not errors, "errors": errors}, indent=2))
    elif errors:
        print(f"INVALID: {args.spec}")
        for err in errors:
            print(f"  - {err}")
    else:
        print(f"VALID: {args.spec} ({spec.get('sub_format')} {spec.get('title')})")
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
