#!/usr/bin/env python3
"""Static guardrails for scene-local animation timing and readable handoffs."""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path


ANIM_RE = re.compile(r"(?:fromTo|from|to|set)\(\s*([\"'`])([^\"'`]+)\1\s*,")
PLATE_RE = re.compile(r'<(?:div|section)[^>]*class="([^"]*\bplate\b[^"]*)"[^>]*data-start="([0-9.]+)"')


def classes(selector: str) -> set[str]:
    return set(re.findall(r"\.([A-Za-z_][\w-]*)", selector))


def audit_file(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8", errors="ignore")
    plates = [(float(start), match.group(1)) for match, start in [(m, m.group(2)) for m in PLATE_RE.finditer(text)]]
    if len(plates) < 2:
        return []
    counts: dict[str, int] = {}
    for cls in re.findall(r'class="([^"]+)"', text):
        for name in cls.split():
            counts[name] = counts.get(name, 0) + 1
    issues: list[str] = []
    script = text[text.find("<script"):]
    for match in ANIM_RE.finditer(script):
        selector = match.group(2)
        selected = classes(selector)
        repeated = sorted(name for name in selected if counts.get(name, 0) > 1)
        if repeated and ".plate:nth-child" not in selector and ".plate#" not in selector and ".desk:nth-child" not in selector:
            issues.append(f"{path}: animation selector {selector!r} targets repeated classes {repeated} without scene scoping")
    starts = sorted(start for start, _ in plates)
    if starts[0] != 0:
        issues.append(f"{path}: first plate starts at {starts[0]}, so frame 0 may be unpopulated")
    if any(b - a > 12 for a, b in zip(starts, starts[1:])):
        issues.append(f"{path}: scene gap exceeds 12 seconds; add a meaningful beat or hold")
    return issues


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("project", type=Path)
    args = ap.parse_args()
    issues = []
    for path in sorted(args.project.rglob("*.html")):
        if path.name == "index.html":
            continue
        issues.extend(audit_file(path))
    result = {"ok": not issues, "project": str(args.project), "issues": issues}
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if not issues else 1)


if __name__ == "__main__":
    main()
