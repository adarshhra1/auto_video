#!/usr/bin/env python3
"""Export verifier for Satisfying Simulation Engine outputs.

Checks the exact contract in Section 3.1 / 5 of the runbook: 1080x1920, 30 fps,
H.264 High, yuv420p, square pixels, AAC-LC stereo 48 kHz, faststart, full
decode, loudness window and true peak.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import struct
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_FFMPEG = ROOT / ".venv" / "bin" / "ffmpeg"
DEFAULT_FFPROBE = ROOT / ".venv" / "bin" / "ffprobe"


def tool(name: str, env_var: str) -> str:
    env = os.environ.get(env_var)
    if env and Path(env).exists():
        return env
    local = ROOT / ".venv" / "bin" / name
    if local.exists():
        return str(local)
    found = shutil.which(name) or shutil.which(name.replace("ffprobe", "ffprobe"))
    if found:
        return found
    raise FileNotFoundError(f"{name} not found (checked {local} and PATH)")


def ffmpeg_bin() -> str:
    return tool("ffmpeg", "SATISFYING_FFMPEG")


def ffprobe_bin() -> str:
    return tool("ffprobe", "SATISFYING_FFPROBE")


def probe(path: Path) -> dict[str, Any]:
    out = subprocess.run(
        [ffprobe_bin(), "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
        capture_output=True, text=True, check=True,
    )
    return json.loads(out.stdout)


def _parse_ratio(value: str) -> float:
    if not value:
        return 0.0
    if "/" in value:
        a, b = value.split("/", 1)
        return float(a) / float(b) if float(b) else 0.0
    return float(value)


def top_level_boxes(path: Path) -> list[str]:
    boxes: list[str] = []
    size = path.stat().st_size
    with path.open("rb") as fh:
        offset = 0
        while offset + 8 <= size:
            fh.seek(offset)
            header = fh.read(8)
            if len(header) < 8:
                break
            box_size, box_type = struct.unpack(">I4s", header)
            name = box_type.decode("latin-1", "replace")
            boxes.append(name)
            if box_size == 1:
                ext = fh.read(8)
                if len(ext) < 8:
                    break
                box_size = struct.unpack(">Q", ext)[0]
                if box_size <= 0:
                    break
                offset += box_size
            elif box_size == 0:
                break
            else:
                offset += box_size
    return boxes


def measure_loudness(path: Path) -> tuple[float | None, float | None, str]:
    proc = subprocess.run(
        [ffmpeg_bin(), "-hide_banner", "-nostats", "-i", str(path),
         "-af", "loudnorm=I=-14:TP=-1.5:LRA=11:print_format=json", "-f", "null", "-"],
        capture_output=True, text=True,
    )
    text = proc.stderr
    start = text.rfind("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return None, None, text[-400:]
    try:
        data = json.loads(text[start : end + 1])
        return float(data.get("input_i")), float(data.get("input_tp")), ""
    except Exception as exc:  # noqa: BLE001
        return None, None, f"json parse failed: {exc}"


def full_decode(path: Path) -> tuple[bool, str]:
    proc = subprocess.run(
        [ffmpeg_bin(), "-hide_banner", "-v", "error", "-i", str(path), "-f", "null", "-"],
        capture_output=True, text=True,
    )
    ok = proc.returncode == 0 and not proc.stderr.strip()
    return ok, proc.stderr.strip()[-500:]


def verify_export(path: Path, spec: dict[str, Any] | None = None) -> dict[str, Any]:
    errors: list[str] = []
    if not path.exists():
        return {"path": str(path), "passed": False, "errors": ["file does not exist"]}
    info = probe(path)
    fmt = info.get("format", {})
    streams = info.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if fmt.get("format_name") and "mp4" not in fmt["format_name"]:
        errors.append(f"container is {fmt.get('format_name')}, expected mp4")
    if video is None:
        errors.append("no video stream")
    else:
        if video.get("codec_name") != "h264":
            errors.append(f"video codec {video.get('codec_name')} != h264")
        if str(video.get("profile", "")).lower() != "high":
            errors.append(f"video profile {video.get('profile')} != High")
        if video.get("width") != 1080 or video.get("height") != 1920:
            errors.append(f"resolution {video.get('width')}x{video.get('height')} != 1080x1920")
        if video.get("pix_fmt") != "yuv420p":
            errors.append(f"pixel format {video.get('pix_fmt')} != yuv420p")
        sar = video.get("sample_aspect_ratio", "1:1")
        if sar not in ("1:1", "0:1", None):
            errors.append(f"sample aspect ratio {sar} is not square pixels")
        r_fps = _parse_ratio(video.get("r_frame_rate", "0/1"))
        avg_fps = _parse_ratio(video.get("avg_frame_rate", "0/1"))
        if abs(r_fps - 30.0) > 0.02 or abs(avg_fps - 30.0) > 0.02:
            errors.append(f"frame rate r={r_fps:.3f} avg={avg_fps:.3f}, expected 30 fps")
        field_order = str(video.get("field_order", "progressive")).lower()
        if field_order not in ("progressive", "unknown", ""):
            errors.append(f"field order {field_order} is not progressive")
        for key in ("color_space", "color_primaries", "color_transfer"):
            val = str(video.get(key, "")).lower()
            if val and val != "bt709":
                errors.append(f"{key} {val} != bt709")
    if audio is None:
        errors.append("no audio stream")
    else:
        if audio.get("codec_name") != "aac":
            errors.append(f"audio codec {audio.get('codec_name')} != aac")
        profile = str(audio.get("profile", "")).lower()
        if profile and profile != "lc":
            errors.append(f"audio profile {audio.get('profile')} != LC")
        if int(audio.get("sample_rate", 0)) != 48000:
            errors.append(f"audio sample rate {audio.get('sample_rate')} != 48000")
        if int(audio.get("channels", 0)) != 2:
            errors.append(f"audio channels {audio.get('channels')} != 2")
    try:
        duration = float(fmt.get("duration", 0.0))
    except (TypeError, ValueError):
        duration = 0.0
    if spec is not None:
        target = float(spec.get("duration_seconds", 0.0))
        if target and abs(duration - target) > 0.2:
            errors.append(f"duration {duration:.3f}s does not match spec {target:.3f}s")
    boxes = top_level_boxes(path)
    try:
        moov_i = boxes.index("moov")
        mdat_i = boxes.index("mdat")
        if moov_i > mdat_i:
            errors.append("moov atom is after mdat (faststart missing)")
    except ValueError:
        errors.append("could not find moov/mdat boxes for faststart check")
    decode_ok, decode_err = full_decode(path)
    if not decode_ok:
        errors.append(f"full decode failed: {decode_err}")
    input_i, input_tp, lerr = measure_loudness(path)
    if input_i is None:
        errors.append(f"could not measure loudness: {lerr}")
    else:
        if not (-16.0 <= input_i <= -12.0):
            errors.append(f"integrated loudness {input_i:.2f} LUFS outside -16..-12")
        if input_tp is not None and input_tp > -0.9:
            errors.append(f"true peak {input_tp:.2f} dBTP above -1 dBTP target tolerance")
    return {
        "path": str(path),
        "passed": not errors,
        "errors": errors,
        "duration": round(duration, 3),
        "loudness_lufs": input_i,
        "true_peak_dbtp": input_tp,
        "faststart_boxes": boxes[:6],
        "video": {k: video.get(k) for k in ("codec_name", "profile", "width", "height", "pix_fmt", "r_frame_rate", "avg_frame_rate")} if video else None,
        "audio": {k: audio.get(k) for k in ("codec_name", "profile", "sample_rate", "channels", "bit_rate")} if audio else None,
        "size_bytes": path.stat().st_size,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify a satisfying simulation MP4 export.")
    parser.add_argument("video", type=Path)
    parser.add_argument("--spec", type=Path, default=None)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    spec = json.loads(args.spec.read_text()) if args.spec else None
    report = verify_export(args.video, spec)
    if args.json:
        print(json.dumps(report, indent=2))
    elif report["passed"]:
        print(f"PASS: {report['path']} ({report['duration']}s, {report['loudness_lufs']} LUFS, TP {report['true_peak_dbtp']})")
    else:
        print(f"FAIL: {report['path']}")
        for err in report["errors"]:
            print(f"  - {err}")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
