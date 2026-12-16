#!/usr/bin/env python3
"""Static visual-storytelling gate for Reel and YouTube composition projects."""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("project", type=Path)
    ap.add_argument("--platform", choices=["instagram", "youtube"], default="instagram")
    args = ap.parse_args()
    html = "\n".join(p.read_text(encoding="utf-8", errors="ignore") for p in args.project.rglob("*.html"))
    ids = re.findall(r'<(?:div|h1|h2|p|svg|img|video|audio)[^>]+id="([^"]+)"', html)
    scene_hosts = re.findall(r'data-composition-src="([^"]+)"', html)
    visual_types = sum(html.count(x) for x in ("<svg", "<img", "<video", "background-image", "background:", "<canvas", "<path", "class=\"card", "class=\"phone", "class=\"dot", "class=\"track"))
    text_nodes = len(re.findall(r'<(?:h1|h2|h3|p|span|div)[^>]*>[^<]{4,}<', html))
    durations = [float(x) for x in re.findall(r'data-duration="([0-9.]+)"', html)]
    timed_elements = len(re.findall(r'data-start="[0-9.]+"', html))
    total = max(durations) if durations else 0
    issues = []
    if not scene_hosts:
        issues.append("No scene hosts found; the project has no structured visual beat plan.")
    if not re.search(r'data-start="0"', html):
        issues.append("No element starts at frame 0; the hook may be blank.")
    if visual_types < max(2, len(scene_hosts) - 1):
        issues.append("Visual variety is low: add footage, diagrams, SVG, screenshots, or meaningful spatial graphics.")
    if text_nodes > visual_types * 8 and visual_types < 4:
        issues.append("Text dominates the composition; replace explanation cards with visual evidence or diagrams.")
    if args.platform == "instagram" and total > 0 and timed_elements < max(10, int(total / 3)):
        issues.append("Beat density is too low for a Reel; add shorter, distinct visual beats.")
    if args.platform == "youtube" and total > 0 and len(scene_hosts) < 7:
        issues.append("Long-form project needs 5–8 meaningful sections, not one extended scene.")
    result = {"ok": not issues, "platform": args.platform, "project": str(args.project), "scene_count": len(scene_hosts), "timed_element_count": timed_elements, "visual_signal_count": visual_types, "text_signal_count": text_nodes, "duration_s": total, "issues": issues}
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if not issues else 1)


if __name__ == "__main__":
    main()
