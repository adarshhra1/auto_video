#!/usr/bin/env python3
"""Create publishing metadata from a project manifest and content profile."""
from __future__ import annotations

import argparse
import json
from pathlib import Path


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--slug", required=True)
    ap.add_argument("--platform", choices=["instagram", "youtube"], required=True)
    ap.add_argument("--genre", default="general")
    ap.add_argument("--topic", required=True)
    ap.add_argument("--hook", required=True)
    ap.add_argument("--script", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    profile = json.loads((Path(__file__).resolve().parent.parent / "content_profiles" / f"{args.genre}.json").read_text())
    spoken = args.script.read_text(encoding="utf-8").strip()
    hashtags = " ".join(profile.get("caption_hashtags", []))
    if args.platform == "instagram":
        caption = f"{args.hook}\n\n{spoken.splitlines()[-1]}\n\n{profile['instagram_cta']}\n\n{hashtags}"
        data = {"platform":"instagram", "slug":args.slug, "genre":args.genre, "topic":args.topic, "caption":caption, "cover_text":args.hook, "hashtags":profile.get("caption_hashtags", [])}
    else:
        title = args.hook if len(args.hook) <= 90 else args.hook[:87] + "..."
        description = f"{args.topic}\n\nIn this video:\n" + "\n".join(f"- {x}" for x in profile.get("youtube_sections", [])) + f"\n\n{spoken}\n\n{hashtags}"
        data = {"platform":"youtube", "slug":args.slug, "genre":args.genre, "topic":args.topic, "title":title, "description":description, "chapters":profile.get("youtube_sections", []), "tags":profile.get("caption_hashtags", [])}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({"ok":True, "metadata":str(args.out)}, indent=2))


if __name__ == "__main__":
    main()
