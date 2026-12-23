"""Sampled visual features: motion, brightness, black/frozen detection, scene cuts."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np

from clipper.media.tools import ffmpeg_bin

EXTRACTOR_VERSION = "visual-numpy-v1"
FRAME_W = 64
FRAME_H = 36


def decode_sampled_video(path: Path, sample_fps: float = 3.0, width: int = FRAME_W,
                         height: int = FRAME_H, max_seconds: float | None = None,
                         start_seconds: float = 0.0) -> tuple[np.ndarray | None, str | None]:
    if not path.exists():
        return None, "source_missing"
    import subprocess

    args = [ffmpeg_bin(), "-v", "error"]
    if start_seconds > 0:
        args += ["-ss", f"{start_seconds:.3f}"]
    args += ["-i", str(path)]
    if max_seconds is not None:
        args += ["-t", f"{max_seconds:.3f}"]
    args += [
        "-an", "-vf", f"fps={sample_fps},scale={width}:{height}",
        "-pix_fmt", "rgb24", "-f", "rawvideo", "-",
    ]
    try:
        result = subprocess.run(args, capture_output=True, timeout=180)
    except Exception as exc:
        return None, f"decode_error:{type(exc).__name__}"
    if result.returncode != 0:
        stderr = result.stderr.decode("utf-8", "replace")
        if "matches no streams" in stderr or "does not contain any stream" in stderr:
            return None, "no_video_stream"
        return None, "decode_failed"
    frame_bytes = width * height * 3
    count = len(result.stdout) // frame_bytes
    if count == 0:
        return None, "no_video_frames"
    frames = np.frombuffer(result.stdout[:count * frame_bytes], dtype=np.uint8)
    frames = frames.reshape(count, height, width, 3).astype(np.float32) / 255.0
    return frames, None


def extract_visual_features(path: Path, sample_fps: float = 3.0, max_seconds: float | None = None,
                            offset_seconds: float = 0.0, start_seconds: float = 0.0) -> dict[str, Any]:
    frames, error = decode_sampled_video(path, sample_fps=sample_fps, max_seconds=max_seconds,
                                         start_seconds=start_seconds)
    base = {
        "extractor_version": EXTRACTOR_VERSION,
        "sample_fps": sample_fps,
        "source_id": str(path),
        "offset_seconds": offset_seconds,
    }
    if frames is None:
        return {**base, "available": False, "missing_reason": error or "unknown", "samples": [], "summary": None}
    interval = 1.0 / sample_fps
    samples: list[dict[str, Any]] = []
    prev_gray = None
    diffs: list[float] = []
    for idx in range(frames.shape[0]):
        frame = frames[idx]
        gray = frame.mean(axis=2)
        brightness = float(gray.mean())
        dark_ratio = float(np.mean(gray < 0.06))
        if prev_gray is None:
            motion = 0.0
        else:
            motion = float(np.mean(np.abs(gray - prev_gray)))
        diffs.append(motion)
        prev_gray = gray
        samples.append({
            "t_start": round(offset_seconds + idx * interval, 4),
            "t_end": round(offset_seconds + (idx + 1) * interval, 4),
            "motion": round(motion, 6),
            "brightness": round(brightness, 6),
            "dark_ratio": round(dark_ratio, 4),
            "black": bool(brightness < 0.03 and dark_ratio > 0.95),
            "frozen": False,
        })
    # Frozen: consecutive frames with near-zero difference and non-black content.
    frozen_run = 0
    for idx, sample in enumerate(samples):
        if idx == 0:
            continue
        if diffs[idx] < 0.0015 and not sample["black"]:
            frozen_run += 1
            if frozen_run >= max(2, int(round(sample_fps * 1.5))):
                sample["frozen"] = True
        else:
            frozen_run = 0
    # Scene cuts: motion spike relative to local median.
    motion_arr = np.array(diffs, dtype=float)
    for idx in range(2, len(samples)):
        window = motion_arr[max(0, idx - 8):idx]
        local = float(np.median(window)) if len(window) else 0.0
        if motion_arr[idx] > 0.18 and motion_arr[idx] > max(0.02, local * 2.8):
            samples[idx]["scene_cut"] = True
        else:
            samples[idx]["scene_cut"] = False
    for idx, sample in enumerate(samples):
        sample.setdefault("scene_cut", False)
    black_ratio = float(np.mean([s["black"] for s in samples]))
    frozen_ratio = float(np.mean([s["frozen"] for s in samples]))
    movement = float(np.mean(motion_arr)) if len(motion_arr) else 0.0
    summary = {
        "samples": len(samples),
        "duration_seconds": round(len(samples) * interval, 4),
        "mean_motion": round(movement, 6),
        "max_motion": round(float(np.max(motion_arr)) if len(motion_arr) else 0.0, 6),
        "mean_brightness": round(float(np.mean([s["brightness"] for s in samples])), 6),
        "black_ratio": round(black_ratio, 4),
        "frozen_ratio": round(frozen_ratio, 4),
        "all_black": bool(black_ratio >= 0.99),
        "static": bool(movement < 0.002 and black_ratio < 0.5),
        "scene_cuts": [s["t_start"] for s in samples if s.get("scene_cut")],
        "cuts": sum(1 for s in samples if s.get("scene_cut")),
    }
    return {**base, "available": True, "missing_reason": None, "samples": samples, "summary": summary}


def visual_activity_peaks(features: dict[str, Any], sample_fps: float = 3.0) -> list[dict[str, Any]]:
    if not features.get("available"):
        return []
    samples = features.get("samples", [])
    if not samples:
        return []
    motion = np.array([s["motion"] for s in samples], dtype=float)
    median = max(float(np.median(motion)), 0.002)
    peaks = []
    for idx, sample in enumerate(samples):
        if sample.get("scene_cut") or (sample["motion"] > max(0.05, median * 2.5) and sample["motion"] > 0.04):
            peaks.append({
                "t": sample["t_start"],
                "intensity": round(float(min(1.0, sample["motion"] / max(median * 6.0, 0.05))), 4),
                "kind": "visual_peak",
                "scene_cut": bool(sample.get("scene_cut")),
            })
    return peaks
