#!/usr/bin/env python3
"""FFmpeg utilities for Instagram Reels cuts, concatenation, audio mixing, and validation."""
from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
FFMPEG = str(REPO_ROOT / ".venv" / "bin" / "ffmpeg")
FFPROBE = str(REPO_ROOT / ".venv" / "bin" / "ffprobe")


def run(cmd: list[str]) -> str:
    proc = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return proc.stdout


def probe(path: Path) -> dict:
    out = run(
        [
            FFPROBE,
            "-v",
            "error",
            "-show_format",
            "-show_streams",
            "-of",
            "json",
            str(path),
        ]
    )
    return json.loads(out)


def cut_clip(src: Path, start: float, end: float, out: Path, vertical_crop: bool = False) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    vf = []
    if vertical_crop:
        vf.append("scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,fps=30,format=yuv420p")
    else:
        vf.append("format=yuv420p")

    cmd = [
        FFMPEG,
        "-y",
        "-ss",
        f"{start:.3f}",
        "-to",
        f"{end:.3f}",
        "-i",
        str(src),
        "-vf",
        ",".join(vf),
        "-c:v",
        "libx264",
        "-preset",
        "medium",
        "-crf",
        "18",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-movflags",
        "+faststart",
        str(out),
    ]
    run(cmd)


def concat_clips(clips: list[Path], out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    inputs: list[str] = []
    filters: list[str] = []
    for i, clip in enumerate(clips):
        inputs.extend(["-i", str(clip)])
        filters.append(
            f"[{i}:v]scale=1080:1920:force_original_aspect_ratio=decrease,"
            f"pad=1080:1920:(ow-iw)/2:(oh-ih)/2,fps=30,setsar=1,format=yuv420p[v{i}];"
        )
        filters.append(f"[{i}:a]aformat=sample_rates=48000:channel_layouts=stereo[a{i}];")

    streams = "".join(f"[v{i}][a{i}]" for i in range(len(clips)))
    filter_complex = "".join(filters) + f"{streams}concat=n={len(clips)}:v=1:a=1[v][a]"

    cmd = [
        FFMPEG,
        "-y",
        *inputs,
        "-filter_complex",
        filter_complex,
        "-map",
        "[v]",
        "-map",
        "[a]",
        "-c:v",
        "libx264",
        "-preset",
        "medium",
        "-crf",
        "18",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-movflags",
        "+faststart",
        str(out),
    ]
    run(cmd)


def mix_reel(
    video: Path,
    out: Path,
    voice: Path | None = None,
    music: Path | None = None,
    music_volume: float = 0.14,
    subtitles: Path | None = None,
) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    video_duration = float(probe(video).get("format", {}).get("duration", 0))
    cmd: list[str] = [FFMPEG, "-y", "-i", str(video)]
    input_idx = 1
    voice_idx = None
    music_idx = None

    if voice:
        cmd.extend(["-i", str(voice)])
        voice_idx = input_idx
        input_idx += 1
    if music:
        cmd.extend(["-stream_loop", "-1", "-i", str(music)])
        music_idx = input_idx
        input_idx += 1

    filter_parts: list[str] = []
    video_map = "0:v"
    if subtitles:
        sub_escaped = str(subtitles).replace("\\", "/").replace(":", "\\:")
        if subtitles.suffix.lower() == ".ass":
            filter_parts.append(f"[0:v]ass='{sub_escaped}'[vout]")
        else:
            filter_parts.append(f"[0:v]subtitles='{sub_escaped}'[vout]")
        video_map = "[vout]"

    audio_map: str | None = None
    # Pad/trim every audio source to the authored video length so a short
    # voiceover can never truncate the closing hold. Music loops forever, so
    # it must be trimmed explicitly as well.
    fit = f"apad,atrim=0:{video_duration:.3f}" if video_duration else "apad"
    if voice_idx is not None and music_idx is not None:
        filter_parts.append(
            f"[{voice_idx}:a]aformat=sample_rates=48000:channel_layouts=stereo,{fit},asplit=2[vo][vo_sc];"
            f"[{music_idx}:a]aformat=sample_rates=48000:channel_layouts=stereo,volume={music_volume},{fit}[bgm];"
            f"[bgm][vo_sc]sidechaincompress=threshold=0.03:ratio=6:attack=20:release=250[bgm_ducked];"
            f"[vo][bgm_ducked]amix=inputs=2:duration=first:dropout_transition=2,"
            f"loudnorm=I=-14:TP=-1.5:LRA=11[aout]"
        )
        audio_map = "[aout]"
    elif voice_idx is not None:
        filter_parts.append(
            f"[{voice_idx}:a]aformat=sample_rates=48000:channel_layouts=stereo,{fit},"
            f"loudnorm=I=-14:TP=-1.5:LRA=11[aout]"
        )
        audio_map = "[aout]"
    elif music_idx is not None:
        filter_parts.append(
            f"[{music_idx}:a]aformat=sample_rates=48000:channel_layouts=stereo,"
            f"volume={music_volume},{fit},loudnorm=I=-14:TP=-1.5:LRA=11[aout]"
        )
        audio_map = "[aout]"
    else:
        # Keep original video audio if present
        info = probe(video)
        has_audio = any(s.get("codec_type") == "audio" for s in info.get("streams", []))
        if has_audio:
            filter_parts.append("[0:a]loudnorm=I=-14:TP=-1.5:LRA=11[aout]")
            audio_map = "[aout]"

    if filter_parts:
        cmd.extend(["-filter_complex", ";".join(filter_parts)])

    cmd.extend(["-map", video_map])
    if audio_map:
        cmd.extend(["-map", audio_map, "-c:a", "aac", "-b:a", "192k", "-ar", "48000"])
    else:
        cmd.append("-an")

    cmd.extend(
        [
            "-c:v",
            "libx264",
            "-preset",
            "medium",
            "-crf",
            "18",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(out),
        ]
    )
    run(cmd)


def check_reel(
    path: Path,
    expected_duration: float | None = None,
    width: int = 1080,
    height: int = 1920,
    max_duration: float = 90.0,
) -> dict:
    info = probe(path)
    streams = info.get("streams", [])
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    duration = float(info.get("format", {}).get("duration", 0))

    issues: list[str] = []
    if not v_stream:
        issues.append("Missing video stream")
    else:
        if v_stream.get("width") != width or v_stream.get("height") != height:
            issues.append(f"Expected {width}x{height}, got {v_stream.get('width')}x{v_stream.get('height')}")
        if v_stream.get("codec_name") != "h264":
            issues.append(f"Expected h264 video codec, got {v_stream.get('codec_name')}")
        if v_stream.get("pix_fmt") != "yuv420p":
            issues.append(f"Expected yuv420p pixel format, got {v_stream.get('pix_fmt')}")
        frame_rate = str(v_stream.get("r_frame_rate", ""))
        if frame_rate not in {"30/1", "60/2"}:
            issues.append(f"Expected 30 fps, got {frame_rate}")
    if not a_stream:
        issues.append("Missing audio stream (Reels usually perform better with audio)")
    else:
        if a_stream.get("codec_name") != "aac":
            issues.append(f"Expected aac audio codec, got {a_stream.get('codec_name')}")
        if a_stream.get("sample_rate") != "48000":
            issues.append(f"Expected 48 kHz audio, got {a_stream.get('sample_rate')}")
    if duration > max_duration:
        issues.append(f"Duration {duration:.1f}s exceeds the {max_duration:.0f}s limit")
    if expected_duration is not None and abs(duration - expected_duration) > 0.35:
        issues.append(
            f"Duration {duration:.2f}s differs from expected {expected_duration:.2f}s"
        )

    header = path.read_bytes()[:2_000_000]
    moov = header.find(b"moov")
    mdat = header.find(b"mdat")
    if moov < 0 or (mdat >= 0 and moov > mdat):
        issues.append("Missing +faststart moov atom at the start of the file")

    decode = subprocess.run(
        [FFMPEG, "-v", "error", "-i", str(path), "-f", "null", "-"],
        capture_output=True,
        text=True,
    )
    if decode.returncode or decode.stderr.strip():
        issues.append("Full decode failed: " + decode.stderr.strip()[:200])

    return {
        "file": str(path),
        "duration_s": round(duration, 2),
        "width": v_stream.get("width") if v_stream else None,
        "height": v_stream.get("height") if v_stream else None,
        "fps": v_stream.get("r_frame_rate") if v_stream else None,
        "video_codec": v_stream.get("codec_name") if v_stream else None,
        "pix_fmt": v_stream.get("pix_fmt") if v_stream else None,
        "audio_codec": a_stream.get("codec_name") if a_stream else None,
        "sample_rate": a_stream.get("sample_rate") if a_stream else None,
        "faststart": moov >= 0 and (mdat < 0 or moov < mdat),
        "instagram_ready": len(issues) == 0,
        "issues": issues,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="FFmpeg helpers for Instagram Reels")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_cut = sub.add_parser("cut", help="Trim a video clip")
    p_cut.add_argument("--input", "-i", type=Path, required=True)
    p_cut.add_argument("--start", type=float, required=True)
    p_cut.add_argument("--end", type=float, required=True)
    p_cut.add_argument("--out", "-o", type=Path, required=True)
    p_cut.add_argument("--vertical-crop", action="store_true")

    p_concat = sub.add_parser("concat", help="Concatenate clips at 1080x1920")
    p_concat.add_argument("--inputs", nargs="+", type=Path, required=True)
    p_concat.add_argument("--out", "-o", type=Path, required=True)

    p_mix = sub.add_parser("mix", help="Mux video + voiceover + optional music + optional subtitles")
    p_mix.add_argument("--video", type=Path, required=True)
    p_mix.add_argument("--voice", type=Path, default=None)
    p_mix.add_argument("--music", type=Path, default=None)
    p_mix.add_argument("--music-volume", type=float, default=0.14)
    p_mix.add_argument("--subtitles", type=Path, default=None)
    p_mix.add_argument("--out", "-o", type=Path, required=True)

    p_check = sub.add_parser("check-reel", help="Verify final MP4 meets Instagram Reels specs")
    p_check.add_argument("--input", "-i", type=Path, required=True)
    p_check.add_argument("--expected-duration", type=float, default=None)
    p_check.add_argument("--width", type=int, default=1080)
    p_check.add_argument("--height", type=int, default=1920)
    p_check.add_argument("--max-duration", type=float, default=90.0)

    args = parser.parse_args()
    if args.cmd == "cut":
        cut_clip(args.input, args.start, args.end, args.out, args.vertical_crop)
        print(json.dumps({"ok": True, "out": str(args.out)}))
    elif args.cmd == "concat":
        concat_clips(args.inputs, args.out)
        print(json.dumps({"ok": True, "out": str(args.out)}))
    elif args.cmd == "mix":
        mix_reel(args.video, args.out, args.voice, args.music, args.music_volume, args.subtitles)
        print(json.dumps(check_reel(args.out), indent=2))
    elif args.cmd == "check-reel":
        print(
            json.dumps(
                check_reel(
                    args.input,
                    args.expected_duration,
                    args.width,
                    args.height,
                    args.max_duration,
                ),
                indent=2,
            )
        )


if __name__ == "__main__":
    main()
