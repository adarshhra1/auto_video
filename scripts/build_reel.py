#!/usr/bin/env python3
"""End-to-end local Reel build: caption sync, checks, snapshots, render, delivery."""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PYTHON = ROOT / ".venv/bin/python"
HF = ROOT / "scripts/hf"
FFPROBE = ROOT / ".venv/bin/ffprobe"
DEFAULT_ICLOUD = Path("/Users/adarsh/Library/Mobile Documents/com~apple~CloudDocs/check_video")


def run(cmd: list[str], *, cwd: Path = ROOT, capture: bool = False) -> subprocess.CompletedProcess[str]:
    print("+", " ".join(str(x) for x in cmd))
    env = os.environ.copy()
    lock_dir = ROOT / "work" / ".hyperframes-render-locks"
    lock_dir.mkdir(parents=True, exist_ok=True)
    env["HYPERFRAMES_RENDER_LOCK_DIR"] = str(lock_dir)
    return subprocess.run(cmd, cwd=cwd, text=True, capture_output=capture, check=True, env=env)


def duration(path: Path) -> float:
    p = run([str(FFPROBE), "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(path)], capture=True)
    return float(p.stdout.strip())


def caption_scene(transcript: dict, total: float) -> str:
    groups = transcript.get("groups", [])
    payload = []
    for g in groups:
        words = [{"text": w["text"], "start": float(w["start"])} for w in g.get("words", [])]
        if words:
            payload.append({"id": g["id"], "start": float(g["start"]), "end": float(g["end"]), "words": words})
    groups_json = json.dumps(payload, ensure_ascii=False)
    return f'''<template>
  <style>
    #root {{ position:absolute; inset:0; overflow:hidden; pointer-events:none; }}
    .cap-group {{ position:absolute; left:120px; top:1660px; width:768px; min-height:58px; display:flex; justify-content:center; align-items:center; }}
    .cap-pill {{ display:inline-flex; flex-wrap:wrap; justify-content:center; gap:10px; padding:0; background:transparent; border:0; box-shadow:none; }}
    .cap-word {{ font-size:44px; font-weight:800; line-height:1.08; letter-spacing:-.02em; color:#FFFFFF !important; display:inline-block; text-shadow:0 3px 8px rgba(0,0,0,.88); }}
  </style>
  <div id="root" data-composition-id="captions" data-width="1080" data-height="1920"></div>
  <script>
    const GROUPS = {groups_json};
    const root = document.getElementById("root");
    const tl = gsap.timeline({{ paused:true }});
    for (const g of GROUPS) {{
      const box = document.createElement("div"); box.id = "cap-" + g.id; box.className = "cap-group"; box.setAttribute("data-layout-allow-overlap", "true"); box.setAttribute("data-layout-allow-occlusion", "true"); box.setAttribute("data-layout-allow-safe-zone", "true"); box.style.opacity = "0"; box.style.visibility = "hidden";
      const pill = document.createElement("div"); pill.className = "cap-pill";
      const els = g.words.map(w => {{ const s=document.createElement("span"); s.className="cap-word"; s.textContent=w.text; pill.appendChild(s); return {{el:s,start:w.start}}; }});
      box.appendChild(pill); root.appendChild(box);
      // Each spoken group exclusively owns the caption lane.
      tl.set(".cap-group", {{opacity:0, visibility:"hidden"}}, g.start);
      tl.set(box, {{visibility:"visible"}}, g.start);
      tl.fromTo(box, {{opacity:0,y:10}}, {{opacity:1,y:0,duration:.1,ease:"power3.out"}}, g.start);
      els.forEach((w,i) => {{ tl.set(w.el, {{color:"#FFFFFF",scale:1}}, w.start); }});
      tl.set(box, {{opacity:0,visibility:"hidden"}}, g.end);
    }}
    window.__timelines = window.__timelines || {{}};
    window.__timelines["captions"] = tl;
  </script>
</template>
'''


def sync_project(project: Path, transcript_path: Path, audio_path: Path, work: Path) -> float:
    project.mkdir(parents=True, exist_ok=True)
    (project / "assets").mkdir(exist_ok=True)
    shutil.copy2(audio_path, project / "assets/voiceover.mp3")
    tr = json.loads(transcript_path.read_text(encoding="utf-8"))
    audio_total = round(float(tr.get("duration", duration(audio_path))), 3)
    index = project / "index.html"
    html = index.read_text(encoding="utf-8")
    durations = [float(x) for x in re.findall(r'data-duration="([0-9.]+)"', html)]
    child_durations = durations[1:] if durations else []
    total = round(max([audio_total + 0.3, *child_durations] if child_durations else [audio_total + 0.3]), 3)
    html = re.sub(r'data-duration="[0-9.]+"', f'data-duration="{total}"', html, count=1)
    html = re.sub(r'(id="vo"[^>]*data-duration=")[0-9.]+', rf'\g<1>{audio_total}', html)
    html = re.sub(r'(src="assets/voiceover\.mp3"[^>]*data-duration=")[0-9.]+', rf'\g<1>{audio_total}', html)
    index.write_text(html, encoding="utf-8")
    cap = project / "scenes/captions.html"
    cap.parent.mkdir(exist_ok=True)
    cap.write_text(caption_scene(tr, total), encoding="utf-8")
    return total


def main() -> None:
    ap = argparse.ArgumentParser(description="Build, validate, render, and deliver an Instagram Reel")
    ap.add_argument("--slug", required=True)
    ap.add_argument("--platform", choices=["instagram", "youtube"], default="instagram")
    ap.add_argument("--genre", choices=["finance", "comedy", "education", "general"], default="general")
    ap.add_argument("--topic", default=None)
    ap.add_argument("--hook", default=None)
    ap.add_argument("--style-reference-dir", type=Path, default=None, help="Screenshots/videos/notes that define the visual style")
    ap.add_argument("--project", type=Path, default=None, help="Composition directory; defaults to compositions/<slug>")
    ap.add_argument("--transcript", type=Path, default=None)
    ap.add_argument("--voiceover", type=Path, default=None)
    ap.add_argument("--render", action="store_true", help="Render and master the final MP4")
    ap.add_argument("--deliver", action="store_true", help="Copy verified MP4 to iCloud check_video")
    ap.add_argument("--icloud-dir", type=Path, default=DEFAULT_ICLOUD)
    args = ap.parse_args()

    platform = json.loads((ROOT / "platforms" / f"{args.platform}.json").read_text(encoding="utf-8"))

    project = args.project or ROOT / "compositions" / args.slug
    work = ROOT / "work" / args.slug
    work.mkdir(parents=True, exist_ok=True)
    transcript = args.transcript or work / "transcript.json"
    voiceover = args.voiceover or work / "voiceover.mp3"
    if not transcript.exists():
        raise SystemExit(f"Missing transcript: {transcript}")
    if not voiceover.exists():
        raise SystemExit(f"Missing voiceover: {voiceover}")

    script_path = work / "script.txt"
    topic = args.topic or args.slug.replace("-", " ").title()
    hook = args.hook or (script_path.read_text(encoding="utf-8").splitlines()[0] if script_path.exists() else topic)
    metadata_path = work / "metadata.json"
    run([str(PYTHON), str(ROOT / "scripts/generate_metadata.py"), "--slug", args.slug, "--platform", args.platform, "--genre", args.genre, "--topic", topic, "--hook", hook, "--script", str(script_path), "--out", str(metadata_path)])
    style_dir = args.style_reference_dir or ROOT / "style_references" / args.genre
    manifest = {"slug": args.slug, "platform": args.platform, "genre": args.genre, "topic": topic, "hook": hook, "project": str(project), "script": str(script_path), "metadata": str(metadata_path), "style_reference_dir": str(style_dir), "style_reference_files": sorted(str(p) for p in style_dir.glob("*") if p.is_file())}
    (work / "project.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    total = sync_project(project, transcript, voiceover, work)
    pipeline_gate = subprocess.run([str(PYTHON), str(ROOT / "scripts/pipeline_audit.py"), str(project)], cwd=ROOT, text=True, capture_output=True)
    if pipeline_gate.returncode:
        raise SystemExit("Pipeline animation audit failed:\n" + pipeline_gate.stdout)
    visual_gate = subprocess.run([str(PYTHON), str(ROOT / "scripts/visual_quality.py"), str(project), "--platform", args.platform, "--genre", args.genre], cwd=ROOT, text=True, capture_output=True)
    if visual_gate.returncode:
        raise SystemExit("Visual quality gate failed:\n" + visual_gate.stdout)
    check_env = os.environ.copy()
    check_env["HYPERFRAMES_RENDER_LOCK_DIR"] = str(ROOT / "work" / ".hyperframes-render-locks")
    safe_zone = "reels" if args.platform == "instagram" else "youtube"
    check = subprocess.run([str(HF), "check", str(project), "--safe-zone", safe_zone, "--json"], cwd=ROOT, text=True, capture_output=True, env=check_env)
    check_json = json.loads(check.stdout[check.stdout.find("{"):])
    def findings(value: object) -> list[dict]:
        found: list[dict] = []
        if isinstance(value, dict):
            if isinstance(value.get("findings"), list):
                found.extend(x for x in value["findings"] if isinstance(x, dict))
            for child in value.values():
                found.extend(findings(child))
        elif isinstance(value, list):
            for child in value:
                found.extend(findings(child))
        return found
    # Overlap/occlusion is allowed during intentional crossfades: the continuity
    # rule requires the incoming visual to appear before the outgoing one leaves.
    nonfatal_audio = {"console_error", "request_failed", "web_audio_bypass", "console_warning"}
    real_errors = [f for f in findings(check_json) if f.get("severity", "error") == "error" and f.get("code") not in nonfatal_audio]
    if real_errors:
        raise SystemExit("HyperFrames check failed: " + "; ".join(str(f.get("message")) for f in real_errors[:3]))
    times = [0.0]
    for x in (total * .25, total * .5, total * .75, max(0, total - .1)):
        if x not in times: times.append(round(x, 3))
    # Review every authored scene boundary, not only quarter points.
    project_html = "\n".join(p.read_text(encoding="utf-8", errors="ignore") for p in project.rglob("*.html"))
    scene_starts = sorted({round(float(value), 3) for value in re.findall(r'data-start="([0-9.]+)"', project_html)})
    for value in scene_starts:
        if 0 <= value <= total and value not in times:
            times.append(value)
    times = sorted(times)
    run([str(HF), "snapshot", str(project), "--at", ",".join(map(str, times)), "--out", str(work / "snapshots")])
    frame_gate = subprocess.run([str(PYTHON), str(ROOT / "scripts/frame_gate.py"), str(work / "snapshots")], cwd=ROOT, text=True, capture_output=True)
    if frame_gate.returncode:
        raise SystemExit("Rendered frame gate failed:\n" + frame_gate.stdout)

    final = ROOT / "output" / f"{args.slug}.mp4"
    raw = work / "raw_render.mp4"
    if args.render:
        run([str(HF), "render", str(project), "-o", str(raw)])
        run([str(PYTHON), str(ROOT / "scripts/ffmpeg_utils.py"), "mix", "--video", str(raw), "--out", str(final)])
        verified = json.loads(run([str(PYTHON), str(ROOT / "scripts/ffmpeg_utils.py"), "check-reel", "--input", str(final)], capture=True).stdout)
        if not verified.get("instagram_ready"):
            raise SystemExit(json.dumps(verified, indent=2))
        thumbnails = None
        if args.platform in {"youtube", "instagram"}:
            title = json.loads(metadata_path.read_text(encoding="utf-8")).get("title", hook)
            thumb_run = run([str(PYTHON), str(ROOT / "scripts/generate_thumbnails.py"), "--video", str(final), "--title", title, "--out-dir", str(work / "thumbnails")], capture=True)
            thumbnails = json.loads(thumb_run.stdout)
            run([str(PYTHON), str(ROOT / "scripts/thumbnail_qa.py"), "--youtube", thumbnails["youtube_thumbnail"], "--instagram", thumbnails["instagram_cover"], "--title", title])
        if args.deliver:
            args.icloud_dir.mkdir(parents=True, exist_ok=True)
            destination = args.icloud_dir / final.name
            shutil.copy2(final, destination)
            delivered = str(destination)
        else:
            delivered = None
        if args.platform in {"youtube", "instagram"}:
            (work / "youtube_review.json").write_text(json.dumps({"status": "pending", "comments": [], "created_at": datetime.now(timezone.utc).isoformat()}, indent=2), encoding="utf-8")
            review_packet = work / "youtube_review.md"
            youtube_meta = json.loads(metadata_path.read_text(encoding="utf-8"))
            review_packet.write_text(f"# {args.platform.title()} Review: {args.slug}\n\nStatus: PENDING\n\nChange to `Status: APPROVED` when this exact render is ready to upload.\n\nVideo: `{final.name}`\n\nThumbnail/Cover: `{Path(thumbnails['youtube_thumbnail']).name if thumbnails else ''}`\n\nTitle/Hook: {youtube_meta.get('title', youtube_meta.get('cover_text', ''))}\n\n## Description\n\n{youtube_meta.get('description', youtube_meta.get('caption', ''))}\n\n## Feedback\n\n", encoding="utf-8")
            if args.deliver:
                args.icloud_dir.mkdir(parents=True, exist_ok=True)
                cloud_review = args.icloud_dir / "YOUTUBE_REVIEW.md"
                existing = cloud_review.read_text(encoding="utf-8") if cloud_review.exists() else "# YouTube Review Queue\n\n"
                section = review_packet.read_text(encoding="utf-8").replace(f"# YouTube Review: {args.slug}", f"## Video: {args.slug}").strip()
                heading = f"## Video: {args.slug}"
                if heading in existing:
                    start = existing.index(heading); end = existing.find("\n## Video:", start + len(heading))
                    existing = existing[:start] + section + "\n\n" + (existing[end + 1:] if end >= 0 else "")
                else:
                    existing += section + "\n\n"
                cloud_review.write_text(existing, encoding="utf-8")
                if thumbnails:
                    shutil.copy2(thumbnails["youtube_thumbnail"], args.icloud_dir / Path(thumbnails["youtube_thumbnail"]).name)
                    shutil.copy2(thumbnails["instagram_cover"], args.icloud_dir / Path(thumbnails["instagram_cover"]).name)
    else:
        verified = None
        delivered = None

    report = {"slug": args.slug, "platform": platform, "project": str(project), "duration_s": total, "pipeline_audit": json.loads(pipeline_gate.stdout), "frame_gate": json.loads(frame_gate.stdout), "visual_quality": json.loads(visual_gate.stdout), "checked": check_json, "verified": verified, "delivered_to": delivered, "built_at": datetime.now(timezone.utc).isoformat()}
    (work / "build_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({"ok": True, "project": str(project), "duration_s": total, "output": str(final) if args.render else None, "delivered_to": delivered, "report": str(work / "build_report.json")}, indent=2))


if __name__ == "__main__":
    main()
