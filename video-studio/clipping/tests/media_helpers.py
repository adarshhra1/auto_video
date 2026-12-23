"""Generate deterministic local MP4 fixtures with FFmpeg for tests (no network)."""
from __future__ import annotations

import wave
from pathlib import Path

import numpy as np

from clipper.media.tools import ffmpeg_bin, run_cmd


def make_fixture_video(path: Path, *, duration: float = 40.0, width: int = 1280, height: int = 720,
                       fps: int = 30, burst_start: float = 20.0, burst_end: float = 28.0) -> Path:
    """Create a test-pattern video with a loud audio burst and scene cuts at the burst."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path.with_suffix(".wav")), "wb") as wav:
        sr = 48000
        t = np.arange(int(sr * duration)) / sr
        amp = np.full_like(t, 0.008)
        mask = (t >= burst_start) & (t < burst_end)
        env = 0.5 + 0.5 * np.sin(2 * np.pi * 2.5 * (t[mask] - burst_start))
        amp[mask] = 0.12 + 0.25 * env
        mono = amp * (np.sin(2 * np.pi * 220 * t) + 0.5 * np.sin(2 * np.pi * 440 * t))
        stereo = np.stack([mono, mono], axis=1)
        pcm = (np.clip(stereo, -1, 1) * 32767).astype(np.int16)
        wav.setnchannels(2)
        wav.setsampwidth(2)
        wav.setframerate(sr)
        wav.writeframes(pcm.tobytes())

    pre = max(0.0, burst_start)
    cut = 1.0
    mid1 = 1.0
    mid2 = 2.0
    post = max(0.0, duration - (burst_start + cut + mid1 + cut + mid2))
    parts: list[str] = []
    inputs: list[str] = []
    durs = [pre, cut, mid1, cut, mid2, post]
    kinds = ["testsrc2"] * 6
    for idx, (dur, kind) in enumerate(zip(durs, kinds)):
        if dur <= 0:
            continue
        tag = f"testsrc2" if kind == "testsrc2" else "smptebars"
        inputs += ["-f", "lavfi", "-i", f"{tag}=size={width}x{height}:rate={fps}:duration={dur:.3f}"]
        parts.append(f"[{len(parts)}:v]")
    # Insert smptebars at the two cut positions (indices 1 and 3 of original layout).
    inputs = []
    segments: list[tuple[str, float]] = []
    if pre > 0:
        segments.append(("testsrc2", pre))
    segments += [("smptebars", cut), ("testsrc2", mid1), ("smptebars", cut), ("testsrc2", mid2)]
    if post > 0:
        segments.append(("testsrc2", post))
    for kind, dur in segments:
        inputs += ["-f", "lavfi", "-i", f"{kind}=size={width}x{height}:rate={fps}:duration={dur:.3f}"]
    concat_inputs = "".join(f"[{idx}:v]" for idx in range(len(segments)))
    filter_complex = f"{concat_inputs}concat=n={len(segments)}:v=1:a=0[v]"
    cmd = [
        ffmpeg_bin(), "-y", "-v", "error", *inputs,
        "-i", str(path.with_suffix(".wav")),
        "-filter_complex", filter_complex,
        "-map", "[v]", "-map", f"{len(segments)}:a",
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "28", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2",
        "-shortest", str(path),
    ]
    res = run_cmd(cmd, timeout=180)
    if res.returncode != 0:
        raise RuntimeError(f"fixture generation failed: {res.stderr[:400]}")
    return path
