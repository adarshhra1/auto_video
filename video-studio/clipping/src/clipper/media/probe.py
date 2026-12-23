"""FFprobe metadata extraction with normalized frame-rate and stream facts."""
from __future__ import annotations

import json
from fractions import Fraction
from pathlib import Path
from typing import Any

from clipper.media.tools import ffprobe_bin, run_cmd


def parse_fps(value: str | None) -> float:
    if not value or value in {"0/0", "N/A"}:
        return 0.0
    try:
        if "/" in value:
            return float(Fraction(value))
        return float(value)
    except Exception:
        return 0.0


def ffprobe_raw(path: Path) -> dict[str, Any]:
    result = run_cmd([
        ffprobe_bin(), "-v", "error", "-print_format", "json",
        "-show_format", "-show_streams", str(path),
    ], timeout=60)
    if result.returncode != 0:
        raise RuntimeError(f"ffprobe failed for {path}: {result.stderr.strip()[:300]}")
    return json.loads(result.stdout or "{}")


def probe_media(path: Path) -> dict[str, Any]:
    raw = ffprobe_raw(path)
    streams = raw.get("streams", [])
    fmt = raw.get("format", {})
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    duration = 0.0
    for candidate in (fmt.get("duration"), (video or {}).get("duration"), (audio or {}).get("duration")):
        try:
            if candidate is not None:
                duration = float(candidate)
                break
        except (TypeError, ValueError):
            continue
    info: dict[str, Any] = {
        "path": str(path),
        "format_name": fmt.get("format_name"),
        "duration": round(duration, 6),
        "size_bytes": int(fmt.get("size") or 0),
        "bit_rate": int(fmt.get("bit_rate") or 0) if str(fmt.get("bit_rate", "0")).isdigit() else None,
        "has_video": video is not None,
        "has_audio": audio is not None,
        "video": None,
        "audio": None,
        "raw_stream_count": len(streams),
    }
    if video:
        r_fps = parse_fps(video.get("r_frame_rate"))
        avg_fps = parse_fps(video.get("avg_frame_rate"))
        info["video"] = {
            "codec_name": video.get("codec_name"),
            "profile": video.get("profile"),
            "width": int(video.get("width") or 0),
            "height": int(video.get("height") or 0),
            "pix_fmt": video.get("pix_fmt"),
            "sample_aspect_ratio": video.get("sample_aspect_ratio"),
            "display_aspect_ratio": video.get("display_aspect_ratio"),
            "r_frame_rate": video.get("r_frame_rate"),
            "avg_frame_rate": video.get("avg_frame_rate"),
            "fps": round(r_fps, 4),
            "avg_fps": round(avg_fps, 4),
            "field_order": video.get("field_order"),
            "color_space": video.get("color_space"),
            "color_primaries": video.get("color_primaries"),
            "color_transfer": video.get("color_transfer"),
            "nb_frames": int(video["nb_frames"]) if str(video.get("nb_frames", "")).isdigit() else None,
            "duration": float(video["duration"]) if str(video.get("duration", "")).replace(".", "", 1).isdigit() else None,
        }
    if audio:
        info["audio"] = {
            "codec_name": audio.get("codec_name"),
            "profile": audio.get("profile"),
            "sample_rate": int(audio.get("sample_rate") or 0),
            "channels": int(audio.get("channels") or 0),
            "channel_layout": audio.get("channel_layout"),
            "bit_rate": int(audio["bit_rate"]) if str(audio.get("bit_rate", "")).isdigit() else None,
            "duration": float(audio["duration"]) if str(audio.get("duration", "")).replace(".", "", 1).isdigit() else None,
        }
    else:
        info["audio_missing_reason"] = "no_audio_stream"
    if not video:
        info["video_missing_reason"] = "no_video_stream"
    return info
