#!/usr/bin/env python3
"""Analyze reference reels in reference_reels/ for cuts, transitions, look, pacing, and sound design."""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
from pathlib import Path

from ffmpeg_utils import FFMPEG, FFPROBE, probe
from transcribe import transcribe_file

REPO_ROOT = Path(__file__).resolve().parent.parent
HF_BIN = str(REPO_ROOT / "scripts" / "hf")
VIDEO_EXTS = {".mp4", ".mov", ".webm", ".mkv", ".m4v"}


def _run_best_effort(cmd: list[str]) -> tuple[int, str, str]:
    env = os.environ.copy()
    env["PATH"] = f"{REPO_ROOT / '.venv' / 'bin'}:{REPO_ROOT / '.tools' / 'bin'}:{REPO_ROOT / 'node_modules' / '.bin'}:{env.get('PATH', '')}"
    env["HYPERFRAMES_FFMPEG_PATH"] = FFMPEG
    env["HYPERFRAMES_FFPROBE_PATH"] = FFPROBE
    proc = subprocess.run(cmd, capture_output=True, text=True, env=env)
    return proc.returncode, proc.stdout, proc.stderr


def make_contact_sheet(video: Path, out_jpg: Path, duration: float) -> Path:
    out_jpg.parent.mkdir(parents=True, exist_ok=True)
    # Sample 12 evenly spaced frames into a 4x3 grid (1080x1440-ish legible sheet)
    fps = max(0.1, 12.0 / max(duration, 1.0))
    cmd = [
        FFMPEG,
        "-y",
        "-i",
        str(video),
        "-vf",
        f"fps={fps:.4f},scale=270:480:force_original_aspect_ratio=decrease,pad=270:480:(ow-iw)/2:(oh-ih)/2,tile=4x3",
        "-frames:v",
        "1",
        "-q:v",
        "3",
        str(out_jpg),
    ]
    subprocess.run(cmd, capture_output=True, text=True, check=True)
    return out_jpg


def analyze_audio_ffmpeg(video: Path) -> dict:
    _, _, stderr = _run_best_effort(
        [
            FFMPEG,
            "-i",
            str(video),
            "-af",
            "silencedetect=noise=-35dB:d=0.25,ebur128=peak=true",
            "-f",
            "null",
            "-",
        ]
    )
    silences = [float(m.group(1)) for m in re.finditer(r"silence_duration:\s*([0-9.]+)", stderr)]
    integrated = None
    m_i = re.findall(r"I:\s*(-?[0-9.]+)\s*LUFS", stderr)
    if m_i:
        integrated = float(m_i[-1])
    true_peak = None
    m_tp = re.findall(r"Peak:\s*(-?[0-9.]+)\s*dBFS", stderr)
    if m_tp:
        true_peak = float(m_tp[-1])
    return {
        "integrated_lufs": integrated,
        "true_peak_dbfs": true_peak,
        "silence_count": len(silences),
        "total_silence_s": round(sum(silences), 2),
    }


def analyze_one(video: Path, out_root: Path, whisper_model: str) -> dict:
    out_dir = out_root / video.stem
    out_dir.mkdir(parents=True, exist_ok=True)

    info = probe(video)
    streams = info.get("streams", [])
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), {})
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    duration = float(info.get("format", {}).get("duration", 0.0))

    contact_sheet = make_contact_sheet(video, out_dir / "contact_sheet.jpg", duration)

    # HyperFrames measure commands (JSON)
    hf_metrics: dict[str, object] = {}
    for subcmd, extra in [("probe", []), ("cuts", []), ("events", ["--map"]), ("look", [])]:
        rc, stdout, stderr = _run_best_effort([HF_BIN, "measure", subcmd, str(video), *extra, "--json"])
        if rc == 0 and stdout.strip():
            try:
                hf_metrics[subcmd] = json.loads(stdout)
            except json.JSONDecodeError:
                hf_metrics[subcmd] = {"raw": stdout.strip()}
        else:
            hf_metrics[subcmd] = {"error": stderr.strip() or f"exit {rc}"}

    audio_stats = analyze_audio_ffmpeg(video) if a_stream else {"has_audio": False}

    transcript_summary = None
    if a_stream:
        tr = transcribe_file(video, model_size=whisper_model, language=None, max_words=3)
        (out_dir / "transcript.json").write_text(json.dumps(tr, indent=2), encoding="utf-8")
        wpm = round((tr["word_count"] / max(duration, 1.0)) * 60.0, 1)
        transcript_summary = {
            "language": tr["language"],
            "word_count": tr["word_count"],
            "wpm": wpm,
            "sample_text": " ".join(w["text"] for w in tr["words"][:40]),
        }

    report = {
        "file": str(video),
        "name": video.name,
        "duration_s": round(duration, 2),
        "width": v_stream.get("width"),
        "height": v_stream.get("height"),
        "r_frame_rate": v_stream.get("r_frame_rate"),
        "contact_sheet": str(contact_sheet),
        "audio": audio_stats,
        "transcript": transcript_summary,
        "hyperframes_measure": hf_metrics,
    }
    (out_dir / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Analyze reference reels for style extraction")
    parser.add_argument("--dir", type=Path, default=REPO_ROOT / "reference_reels", help="Directory with reference reels")
    parser.add_argument("--input", "-i", type=Path, default=None, help="Analyze a single video file instead of --dir")
    parser.add_argument("--out", "-o", type=Path, default=REPO_ROOT / "work" / "reference_analysis", help="Output analysis directory")
    parser.add_argument("--model", default="base.en", help="Whisper model for pacing/WPM analysis")
    args = parser.parse_args()

    videos = [args.input] if args.input else sorted(p for p in args.dir.iterdir() if p.is_file() and p.suffix.lower() in VIDEO_EXTS)
    if not videos:
        print(json.dumps({"ok": False, "error": f"No video files found in {args.dir}"}))
        return

    args.out.mkdir(parents=True, exist_ok=True)
    reports = [analyze_one(v, args.out, args.model) for v in videos]

    lines = ["# Reference Reels Analysis Summary", ""]
    for r in reports:
        lines.append(f"## {r['name']}")
        lines.append(f"- **Specs:** {r['width']}x{r['height']}, {r['duration_s']}s, fps `{r['r_frame_rate']}`")
        lines.append(f"- **Contact sheet:** `{r['contact_sheet']}`")
        lines.append(f"- **Audio:** {json.dumps(r['audio'])}")
        if r.get("transcript"):
            lines.append(f"- **Speech WPM:** {r['transcript']['wpm']} ({r['transcript']['word_count']} words)")
            lines.append(f"- **Opening transcript:** {r['transcript']['sample_text']}")
        cuts = r.get("hyperframes_measure", {}).get("cuts")
        if isinstance(cuts, dict) and "shots" in cuts:
            lines.append(f"- **Detected shots:** {len(cuts['shots'])}")
        lines.append("")

    summary_path = args.out / "summary.md"
    summary_path.write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps({"ok": True, "analyzed": len(reports), "summary": str(summary_path)}, indent=2))


if __name__ == "__main__":
    main()
