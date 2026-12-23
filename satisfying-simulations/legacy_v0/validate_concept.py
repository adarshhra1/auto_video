#!/usr/bin/env python3
"""Concept spec validator for the Satisfying Simulation Engine (sub-formats A-H)."""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

HEX_RE = re.compile(r"^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")
VALID_FORMATS = tuple("ABCDEFGH")
REQUIRED_TEXT = [
    "title", "concept_one_line", "container", "mover", "objects", "background",
    "escalation_by_second_3", "ending_payoff", "loop_reset", "audio_plan",
    "script_name", "output_name",
]


def _nonempty(value: Any) -> bool:
    if isinstance(value, str):
        return bool(value.strip()) and value.strip().lower() not in ("none", "n/a", "tbd")
    if isinstance(value, (list, dict)):
        return len(value) > 0
    return value is not None


def validate_spec(spec: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if not isinstance(spec, dict):
        return ["spec must be a JSON object"]

    fmt = spec.get("sub_format")
    if fmt not in VALID_FORMATS:
        errors.append("sub_format must be one of A, B, C, D, E, F, G, H")
        fmt = "?"

    for field in REQUIRED_TEXT:
        if not _nonempty(spec.get(field)):
            errors.append(f"{field} is required and must be non-empty")
    for field in ("container", "mover", "objects"):
        value = spec.get(field)
        if not isinstance(value, (str, list, dict)) or (isinstance(value, str) and not value.strip()):
            errors.append(f"{field} must be a non-empty string, list or object")

    hook = spec.get("hook_text", "")
    if not isinstance(hook, str):
        errors.append("hook_text must be a string")
        hook = ""
    words = [w for w in hook.split() if w.strip()]
    if fmt == "A":
        if words and len(words) > 8:
            errors.append("hook_text must be at most 8 words")
    else:
        if not hook.strip():
            errors.append(f"hook_text is required for sub-format {fmt}")
        elif fmt == "B" and len(words) > 5:
            errors.append("hook_text must be at most 5 words for sub-format B")
        elif len(words) > 8:
            errors.append("hook_text must be at most 8 words")

    counter = spec.get("counter_type")
    if fmt in ("C", "D", "F"):
        if not _nonempty(counter):
            errors.append(f"counter_type is mandatory for sub-format {fmt}")
    elif counter is not None and not isinstance(counter, str):
        errors.append("counter_type must be a string")

    pred = spec.get("prediction_choice")
    if fmt in ("D", "E", "F"):
        if not _nonempty(pred):
            errors.append(f"prediction_choice (visible pick) is mandatory for sub-format {fmt}")
    elif pred is not None and not isinstance(pred, str):
        errors.append("prediction_choice must be a string or null")

    palette = spec.get("palette")
    if not isinstance(palette, list):
        errors.append("palette must be a list of 5 to 6 colours")
    else:
        if not (5 <= len(palette) <= 6):
            errors.append("palette must contain 5 to 6 colours")
        for colour in palette:
            if not isinstance(colour, str) or not HEX_RE.match(colour):
                errors.append(f"palette entry {colour!r} is not a hex colour")

    changed = spec.get("changed_surface_elements")
    if not isinstance(changed, list):
        errors.append("changed_surface_elements must be a list")
    else:
        good = [x for x in changed if isinstance(x, str) and x.strip()]
        if len(good) < 3:
            errors.append("changed_surface_elements must list at least 3 distinct surface changes")
        if len(set(good)) < len(good):
            errors.append("changed_surface_elements must not contain duplicates")

    rule_numbers = spec.get("rule_numbers")
    if not isinstance(rule_numbers, (dict, list, str)) or not _nonempty(rule_numbers):
        errors.append("rule_numbers is required (exact own rule values)")

    duration = spec.get("duration_seconds")
    if isinstance(duration, bool) or not isinstance(duration, (int, float)):
        errors.append("duration_seconds must be a number")
    elif not (12 <= float(duration) <= 45):
        errors.append("duration_seconds must be between 12 and 45")

    width, height = spec.get("width"), spec.get("height")
    if width != 1080 or height != 1920:
        if not (isinstance(width, int) and isinstance(height, int) and width * 16 == height * 9):
            errors.append("width/height must be 9:16 (canonical final is 1080x1920)")
    # The runbook fixes the final canvas at exactly 1080x1920.
    if width != 1080 or height != 1920:
        errors.append("width must be 1080 and height must be 1920")

    fps = spec.get("fps")
    if isinstance(fps, bool) or fps != 30:
        errors.append("fps must be exactly 30")

    seed = spec.get("seed")
    if isinstance(seed, bool) or not isinstance(seed, int):
        errors.append("seed must be an integer")

    if fmt in ("E", "H") and not _nonempty(spec.get("single_variable")):
        errors.append(f"single_variable is required for sub-format {fmt}")
    if fmt == "G" and spec.get("flat_2d") is not True:
        errors.append("flat_2d must be true for sub-format G")

    script_name = spec.get("script_name")
    if isinstance(script_name, str) and not script_name.endswith(".py"):
        errors.append("script_name should end with .py")
    output_name = spec.get("output_name")
    if isinstance(output_name, str) and not output_name.endswith(".mp4"):
        errors.append("output_name should end with .mp4")

    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate a satisfying simulation concept spec.")
    parser.add_argument("spec", type=Path, help="Path to concept spec JSON")
    parser.add_argument("--json", action="store_true", help="Emit machine-readable result")
    args = parser.parse_args(argv)
    try:
        spec = json.loads(args.spec.read_text())
    except Exception as exc:
        errors = [f"cannot parse JSON: {exc}"]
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
    sys.exit(main())
