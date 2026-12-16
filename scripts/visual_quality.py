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
    ap.add_argument("--genre", choices=["finance", "comedy", "education", "general"], default="general")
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
    if args.genre == "finance":
        finance_signals = {
            "case_file": html.lower().count("case-file") + html.lower().count("case file"),
            "evidence": html.lower().count("evidence") + html.lower().count("source"),
            "timeline": html.lower().count("timeline") + html.lower().count("data-start"),
            "chart_or_diagram": html.lower().count("<svg") + html.lower().count("chart") + html.lower().count("path"),
        }
        if finance_signals["case_file"] < 1:
            issues.append("Finance video needs a visible case-file or subject framing.")
        if finance_signals["evidence"] < 1:
            issues.append("Finance video needs an evidence/source treatment, not only abstract advice cards.")
        if finance_signals["chart_or_diagram"] < 1:
            issues.append("Finance video needs an explanatory chart or diagram.")
        if text_nodes > visual_types * 6:
            issues.append("Finance video is too text-led; replace cards with evidence artifacts, charts, or annotated objects.")
    result = {"ok": not issues, "platform": args.platform, "genre": args.genre, "project": str(args.project), "scene_count": len(scene_hosts), "timed_element_count": timed_elements, "visual_signal_count": visual_types, "text_signal_count": text_nodes, "duration_s": total, "issues": issues}
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if not issues else 1)


if __name__ == "__main__":
    main()
