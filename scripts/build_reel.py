#!/usr/bin/env python3
"""End-to-end local Reel build: caption sync, checks, snapshots, render, delivery."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from html import escape as html_escape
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


def caption_scene(transcript: dict, total: float, accent: str) -> str:
    groups = []
    for g in transcript.get("groups", []):
        words = [
            {"text": w["text"], "start": float(w["start"])}
            for w in g.get("words", [])
        ]
        if words:
            groups.append(
                {
                    "id": g["id"],
                    "start": float(g["start"]),
                    "end": float(g["end"]),
                    "words": words,
                }
            )

    group_markup = []
    timeline_lines = []
    for index, g in enumerate(groups):
        word_lines = "\n".join(
            f'            <span class="cap-word" id="cap-{index}-w{windex}" '
            f'data-start="{w["start"]:.3f}">{html_escape(w["text"])}</span>'
            for windex, w in enumerate(g["words"])
        )
        group_markup.append(
            f'      <div class="cap-group" id="cap-{index}" '
            f'data-start="{g["start"]:.3f}" '
            f'data-duration="{max(0.1, g["end"] - g["start"]):.3f}" '
            f'data-layout-allow-safe-zone>\n'
            f'        <div class="cap-pill">\n'
            f'{word_lines}\n'
            f'        </div>\n'
            f'      </div>'
        )
        timeline_lines.append(
            f'''    const group{index} = document.getElementById("cap-{index}");
    const words{index} = group{index}.querySelectorAll(".cap-word");

    tl.set(".cap-group", {{ autoAlpha: 0 }}, {g["start"]:.3f});
    tl.set(group{index}, {{ autoAlpha: 1 }}, {g["start"]:.3f});
    tl.fromTo(
      group{index},
      {{ y: 10 }},
      {{ y: 0, duration: 0.1, ease: "power3.out" }},
      {g["start"]:.3f},
    );

    words{index}.forEach((word, wordIndex) => {{
      const nextStart =
        wordIndex + 1 < words{index}.length
          ? parseFloat(words{index}[wordIndex + 1].dataset.start)
          : {g["end"]:.3f};
      tl.set(word, {{ color: "{accent}", scale: 1.08 }}, parseFloat(word.dataset.start));
      tl.set(word, {{ color: "#FFFFFF", scale: 1 }}, nextStart);
    }});

    tl.set(group{index}, {{ autoAlpha: 0 }}, {g["end"]:.3f});'''
        )

    markup_block = "\n".join(group_markup)
    timeline_block = "\n\n".join(timeline_lines)
    return f'''<template>
  <style>
    #root {{
      position: absolute;
      inset: 0;
      overflow: hidden;
      pointer-events: none;
    }}

    .caption-scrim {{
      position: absolute;
      left: 0;
      top: 1380px;
      width: 1080px;
      height: 280px;
      background: linear-gradient(
        to bottom,
        rgba(6, 9, 12, 0) 0%,
        rgba(6, 9, 12, 0.86) 20%,
        rgba(6, 9, 12, 0.86) 80%,
        rgba(6, 9, 12, 0) 100%
      );
      pointer-events: none;
    }}

    .cap-group {{
      position: absolute;
      left: 120px;
      top: 1460px;
      width: 768px;
      min-height: 80px;
      display: flex;
      justify-content: center;
      align-items: center;
      z-index: 2;
      opacity: 0;
      visibility: hidden;
    }}

    .cap-pill {{
      display: inline-flex;
      flex-wrap: wrap;
      justify-content: center;
      gap: 10px;
      padding: 0;
      background: transparent;
      border: 0;
      box-shadow: none;
    }}

    .cap-word {{
      font-size: 44px;
      font-weight: 800;
      line-height: 1.08;
      letter-spacing: -0.02em;
      color: #FFFFFF;
      transform-origin: 50% 65%;
      display: inline-block;
      text-shadow: 0 3px 8px rgba(0, 0, 0, 0.88);
    }}
  </style>

  <div
    id="root"
    data-composition-id="captions"
    data-width="1080"
    data-height="1920"
  >
    <div class="caption-scrim"></div>
{markup_block}
  </div>

  <script>
    // Timed caption groups are authored in the HTML above; this timeline only
    // controls their visibility and the active-word highlight.
    const tl = gsap.timeline({{ paused: true }});

{timeline_block}

    window.__timelines = window.__timelines || {{}};
    window.__timelines["captions"] = tl;
  </script>
</template>
'''


def marked_handoff(finding: dict, project_html: str) -> bool:
    """Allow overlap only between two explicitly marked full-frame plates."""
    if finding.get("code") != "content_overlap":
        return False
    selectors = f"{finding.get('selector', '')} {finding.get('containerSelector', '')}"
    ids = set(re.findall(r"#([A-Za-z][\w-]*)", selectors))
    if len(ids) < 2:
        return False

    owners: dict[str, str] = {}
    sections = re.findall(
        r'<section\s+id="([^"]+)"[^>]*data-layout-allow-occlusion[^>]*>(.*?)</section>',
        project_html,
        re.S,
    )
    for section_id, body in sections:
        owners[section_id] = section_id
        for element_id in re.findall(r'id="([^"]+)"', body):
            owners[element_id] = section_id

    plate_ids = {owners[element_id] for element_id in ids if element_id in owners}
    return len(plate_ids) >= 2


def sync_project(
    project: Path,
    transcript_path: Path,
    audio_path: Path,
    work: Path,
    accent: str,
) -> float:
    project.mkdir(parents=True, exist_ok=True)
    (project / "assets").mkdir(exist_ok=True)
    shutil.copy2(audio_path, project / "assets/voiceover.mp3")
    tr = json.loads(transcript_path.read_text(encoding="utf-8"))
    audio_total = round(float(tr.get("duration", duration(audio_path))), 3)
    words = tr.get("words", [])
    wpm = round(len(words) / audio_total * 60, 1) if audio_total else 0.0
    if wpm > 180:
        raise SystemExit(
            f"Narration pace is {wpm} WPM (target 150-175). Trim the script or "
            "slow the TTS rate before building; rushed voiceovers hurt retention."
        )
    last_word_end = max(
        [float(w.get("end", 0.0)) for w in words],
        default=audio_total,
    )
    # Never inherit stale authored durations: they leave a visible hold with no
    # narration at the end. Keep a short breathing beat after the last word.
    total = round(max(last_word_end + 0.35, audio_total + 0.15), 2)
    index = project / "index.html"
    html = index.read_text(encoding="utf-8")

    def sync_duration(match: re.Match[str]) -> str:
        tag = match.group(0)
        duration_match = re.search(r'data-duration="([0-9.]+)"', tag)
        if not duration_match:
            return tag
        authored = float(duration_match.group(1))
        if 'id="vo"' in tag:
            value = audio_total
        else:
            start_match = re.search(r'data-start="([0-9.]+)"', tag)
            start = float(start_match.group(1)) if start_match else 0.0
            # Keep authored scene boundaries; only trim hosts that overrun the
            # narration-driven reel length.
            value = min(authored, max(0.1, total - start))
        value = round(value, 3)
        return tag[: duration_match.start(1)] + str(value) + tag[duration_match.end(1) :]

    html = re.sub(r"<[^>]+data-duration=\"[0-9.]+\"[^>]*>", sync_duration, html)
    index.write_text(html, encoding="utf-8")
    cap = project / "scenes/captions.html"
    cap.parent.mkdir(exist_ok=True)
    cap.write_text(caption_scene(tr, total, accent), encoding="utf-8")
    return total


def derive_hook(script_text: str, fallback: str) -> str:
    """Use the first sentence as a short, thumbnail-safe hook.

    Scripts are commonly a single paragraph; taking the whole first line would
    turn the entire narration into the cover title and fail thumbnail QA.
    """
    first_line = next((line.strip() for line in script_text.splitlines() if line.strip()), "")
    if not first_line:
        return fallback
    sentence = re.split(r"(?<=[.!?])\s+", first_line, maxsplit=1)[0].strip()
    if len(sentence) > 90:
        sentence = sentence[:87].rstrip() + "..."
    return sentence


def require_script_approval(work: Path, script_path: Path) -> None:
    """Block production unless the exact script was scored and user-approved."""
    approval_path = work / "script_approval.json"
    if not approval_path.exists():
        raise SystemExit(
            "Script is not approved. Run scripts/script_forge.py for this slug, "
            "show the script to the user, then record confirmation with "
            f"`scripts/script_forge.py --slug {work.name} --approve`. "
            "Use --allow-unapproved-script only for legacy/manual builds."
        )
    approval = json.loads(approval_path.read_text(encoding="utf-8"))
    if approval.get("status") != "approved":
        raise SystemExit(f"Script approval status is {approval.get('status')!r}, not 'approved'.")
    current_hash = hashlib.sha256(script_path.read_bytes()).hexdigest()
    if approval.get("script_sha256") != current_hash:
        raise SystemExit(
            "script.txt changed after approval. Rerun script_forge.py, reconfirm "
            "with the user, and approve the new script."
        )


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
    ap.add_argument("--music", type=Path, default=None, help="Optional background bed; ducked under voiceover")
    ap.add_argument("--music-volume", type=float, default=0.14)
    ap.add_argument(
        "--asset-image",
        type=Path,
        default=None,
        help="Enlarged hero image of the video's main asset for thumbnail/cover generation",
    )
    ap.add_argument(
        "--main-asset",
        default=None,
        help="Name of the video's main asset (e.g. 'ceremonial sword blade')",
    )
    ap.add_argument(
        "--allow-unapproved-script",
        action="store_true",
        help="Legacy escape hatch: bypass the user script-approval gate",
    )
    ap.add_argument(
        "--strict-check",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Fail on HyperFrames warnings as well as errors (default: on)",
    )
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
    if script_path.exists():
        if not args.allow_unapproved_script:
            require_script_approval(work, script_path)
    else:
        if not args.allow_unapproved_script:
            raise SystemExit(
                f"Missing script: {script_path}. Write and score one with "
                "scripts/script_forge.py, show it to the user, and approve it "
                "before building. (Use --allow-unapproved-script only for "
                "legacy/manual builds.)"
            )
        # Legacy topic-only builds: give metadata generation a real fallback.
        script_path.write_text(topic + "\n", encoding="utf-8")
    hook = args.hook or derive_hook(script_path.read_text(encoding="utf-8"), topic)
    metadata_path = work / "metadata.json"
    run([str(PYTHON), str(ROOT / "scripts/generate_metadata.py"), "--slug", args.slug, "--platform", args.platform, "--genre", args.genre, "--topic", topic, "--hook", hook, "--script", str(script_path), "--out", str(metadata_path)])
    style_dir = args.style_reference_dir or ROOT / "style_references" / args.genre
    previous_manifest: dict = {}
    if (work / "project.json").exists():
        try:
            previous_manifest = json.loads((work / "project.json").read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            previous_manifest = {}
    asset_image = args.asset_image
    if asset_image is None and previous_manifest.get("main_asset_image"):
        asset_image = Path(previous_manifest["main_asset_image"])
    if asset_image is not None:
        asset_image = Path(asset_image).resolve()
    main_asset = args.main_asset or previous_manifest.get("main_asset")
    if args.platform in {"youtube", "instagram"} and asset_image is None:
        raise SystemExit(
            "Asset-first thumbnails require --asset-image PATH (an enlarged hero "
            "render of the video's main asset); see .agents/rules/visual_continuity.md"
        )
    if asset_image is not None and not asset_image.is_file():
        raise SystemExit(f"main asset hero image not found: {asset_image}")
    manifest = {"slug": args.slug, "platform": args.platform, "genre": args.genre, "topic": topic, "hook": hook, "project": str(project), "script": str(script_path), "metadata": str(metadata_path), "style_reference_dir": str(style_dir), "style_reference_files": sorted(str(p) for p in style_dir.glob("*") if p.is_file()), "main_asset": main_asset, "main_asset_image": str(asset_image) if asset_image else None}
    (work / "project.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    accent = "#F4B942" if args.genre == "finance" else "#FF4D4F"
    total = sync_project(project, transcript, voiceover, work, accent)
    pipeline_gate = subprocess.run([str(PYTHON), str(ROOT / "scripts/pipeline_audit.py"), str(project)], cwd=ROOT, text=True, capture_output=True)
    if pipeline_gate.returncode:
        raise SystemExit("Pipeline animation audit failed:\n" + pipeline_gate.stdout)
    visual_gate = subprocess.run([str(PYTHON), str(ROOT / "scripts/visual_quality.py"), str(project), "--platform", args.platform, "--genre", args.genre], cwd=ROOT, text=True, capture_output=True)
    if visual_gate.returncode:
        raise SystemExit("Visual quality gate failed:\n" + visual_gate.stdout)
    check_env = os.environ.copy()
    check_env["HYPERFRAMES_RENDER_LOCK_DIR"] = str(ROOT / "work" / ".hyperframes-render-locks")
    safe_zone = "reels" if args.platform == "instagram" else "youtube"

    # Review every authored scene boundary, not only quarter points.
    project_html = "\n".join(
        p.read_text(encoding="utf-8", errors="ignore")
        for p in project.rglob("*.html")
    )
    scene_times = sorted(
        {
            round(float(value), 3)
            for value in re.findall(r'data-start="([0-9.]+)"', project_html)
            if 0 <= float(value) <= total
        }
    )
    # Sample just before scene ends too: stale animations and empty handoffs
    # usually appear at the seam, not at the scene start.
    seam_times = sorted(
        {
            round(float(start) + float(length) - 0.05, 3)
            for start, length in re.findall(
                r'data-start="([0-9.]+)"[^>]*data-duration="([0-9.]+)"',
                project_html,
            )
            if 0 <= float(start) + float(length) - 0.05 <= total
        }
    )
    check_cmd = [
        str(HF),
        "check",
        str(project),
        "--safe-zone",
        safe_zone,
        "--samples",
        "15",
        "--at-transitions",
        "--json",
    ]
    if args.strict_check:
        check_cmd.append("--strict")
    check_at = sorted(
        {0.0, *scene_times, *seam_times, round(max(0, total - 0.1), 3)}
    )
    check_cmd.extend(["--at", ",".join(str(value) for value in check_at[:40])])
    check = subprocess.run(
        check_cmd,
        cwd=ROOT,
        text=True,
        capture_output=True,
        env=check_env,
    )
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

    # Only known benign audio/browser messages may be ignored. Layout problems
    # must block delivery even when HyperFrames reports them as warnings.
    # Headless Chrome has no audio device; that one notice is benign. Everything
    # else (console errors, failed requests, warnings) must reach the gate.
    nonfatal_codes = {"web_audio_bypass"}
    blocking_codes = {
        "content_overlap",
        "outside_safe_zone",
        "text_below_floor",
        "text_occluded",
        "text_over_line",
        "container_overflow",
        "text_outside_caption_zone",
        "line_unread",
    }
    visual_findings = [
        f
        for f in findings(check_json)
        if f.get("code") not in nonfatal_codes
        and not marked_handoff(f, project_html)
        and (
            f.get("severity") == "error"
            or f.get("code") in blocking_codes
        )
    ]
    suppressed_handoffs = [
        f for f in findings(check_json) if marked_handoff(f, project_html)
    ]
    if visual_findings:
        messages = [
            f"{f.get('code')} @ {f.get('time')}: {f.get('message')}"
            for f in visual_findings[:5]
        ]
        raise SystemExit("HyperFrames check failed:\n" + "\n".join(messages))

    times = [0.0]
    for x in (total * .25, total * .5, total * .75, max(0, total - .1)):
        if x not in times: times.append(round(x, 3))
    for value in scene_times + seam_times:
        if 0 <= value <= total and value not in times:
            times.append(value)
    times = sorted(times)
    run([str(HF), "snapshot", str(project), "--at", ",".join(map(str, times)), "--out", str(work / "snapshots")])
    frame_gate = subprocess.run([str(PYTHON), str(ROOT / "scripts/frame_gate.py"), str(work / "snapshots")], cwd=ROOT, text=True, capture_output=True)
    if frame_gate.returncode:
        raise SystemExit("Rendered frame gate failed:\n" + frame_gate.stdout)

    thumb_qa = None
    final = ROOT / "output" / f"{args.slug}.mp4"
    raw = work / "raw_render.mp4"
    if args.render:
        run([str(HF), "render", str(project), "-o", str(raw)])
        mix_cmd = [
            str(PYTHON),
            str(ROOT / "scripts/ffmpeg_utils.py"),
            "mix",
            "--video",
            str(raw),
            "--out",
            str(final),
        ]
        music = args.music
        if music is None:
            for candidate in (work / "music.mp3", ROOT / "inputs/assets/music.mp3"):
                if candidate.exists():
                    music = candidate
                    break
        if music:
            mix_cmd.extend(
                ["--music", str(music), "--music-volume", str(args.music_volume)]
            )
        run(mix_cmd)
        verify_cmd = [
            str(PYTHON),
            str(ROOT / "scripts/ffmpeg_utils.py"),
            "check-reel",
            "--input",
            str(final),
            "--expected-duration",
            str(total),
        ]
        if args.platform == "youtube":
            verify_cmd.extend(
                ["--width", "1920", "--height", "1080", "--max-duration", "420"]
            )
        verified = json.loads(run(verify_cmd, capture=True).stdout)
        if not verified.get("instagram_ready"):
            raise SystemExit(json.dumps(verified, indent=2))
        thumbnails = None
        if args.platform in {"youtube", "instagram"}:
            title = json.loads(metadata_path.read_text(encoding="utf-8")).get("title", hook)
            thumb_cmd = [str(PYTHON), str(ROOT / "scripts/generate_thumbnails.py"), "--video", str(final), "--title", title, "--out-dir", str(work / "thumbnails")]
            if asset_image:
                thumb_cmd.extend(["--asset-image", str(asset_image)])
            if main_asset:
                thumb_cmd.extend(["--main-asset", str(main_asset)])
            thumb_run = run(thumb_cmd, capture=True)
            thumbnails = json.loads(thumb_run.stdout)
            source_json = work / "thumbnails" / "thumbnail_source.json"
            thumb_qa_run = run([str(PYTHON), str(ROOT / "scripts/thumbnail_qa.py"), "--youtube", thumbnails["youtube_thumbnail"], "--instagram", thumbnails["instagram_cover"], "--title", title, "--source-json", str(source_json)], capture=True)
            thumb_qa = json.loads(thumb_qa_run.stdout[thumb_qa_run.stdout.find("{") :])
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

    report = {
        "slug": args.slug,
        "platform": platform,
        "project": str(project),
        "duration_s": total,
        "quality_gate": {
            "blocking_hyperframes_findings": len(visual_findings),
            "whitelisted_crossfade_handoffs": len(suppressed_handoffs),
        },
        "pipeline_audit": json.loads(pipeline_gate.stdout),
        "frame_gate": json.loads(frame_gate.stdout),
        "visual_quality": json.loads(visual_gate.stdout),
        "checked": check_json,
        "verified": verified,
        "thumbnail_qa": thumb_qa,
        "delivered_to": delivered,
        "built_at": datetime.now(timezone.utc).isoformat(),
    }
    (work / "build_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({"ok": True, "project": str(project), "duration_s": total, "output": str(final) if args.render else None, "delivered_to": delivered, "report": str(work / "build_report.json")}, indent=2))


if __name__ == "__main__":
    main()
