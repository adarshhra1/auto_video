"""FFmpeg master assembly (Phase 7).

The renderer encodes H.264 High/yuv420p/BT.709 video-only from baked frames (or
frame pipe). This module loudness-normalises the event-driven audio master to
~-14 LUFS and muxes AAC stereo 48 kHz with MP4 faststart, then verifies export.
"""
from __future__ import annotations

import functools
import json
import os
import subprocess
from pathlib import Path
from typing import Any

from sse.export.verify import verify_export
from sse.paths import ffmpeg_bin


@functools.lru_cache(maxsize=1)
def ffmpeg_encoder_names() -> frozenset[str]:
    """Return the encoder names reported by the repo-local FFmpeg build."""
    proc = subprocess.run(
        [ffmpeg_bin(), "-hide_banner", "-encoders"],
        capture_output=True, text=True, check=False,
    )
    names: set[str] = set()
    for line in (proc.stdout or "").splitlines():
        parts = line.split()
        # Encoder listing rows look like: " A....D aac   AAC (Advanced Audio Coding)"
        if len(parts) >= 2 and len(parts[0]) == 6 and parts[0][0] != " ":
            names.add(parts[1])
    return frozenset(names)


def select_aac_encoder() -> str:
    """Prefer Apple AudioToolbox AAC (true CBR) when present, else native AAC.

    FFmpeg's native AAC encoder is ABR and can produce far below the nominal
    bitrate on sparse event audio, while the Section 7/8 contract requires a
    measured 160-192 kbps AAC-LC stream. On macOS the repo-local FFmpeg ships
    ``aac_at`` which honours 192 kbps CBR. The selected encoder is recorded in
    the export report/manifest.
    """
    if "aac_at" in ffmpeg_encoder_names():
        return "aac_at"
    return "aac"


def ffmpeg_thread_args() -> list[str]:
    """Per-render ffmpeg thread cap for parallel renders.

    Dashboard sets SSE_FFMPEG_THREADS=2 when render concurrency > 1
    (5 renders x unbounded x264 would oversubscribe the Mac).
    Unset/invalid = ffmpeg default (all cores, single render).
    """
    raw = os.environ.get("SSE_FFMPEG_THREADS", "")
    try:
        n = int(raw)
    except ValueError:
        return []
    return ["-threads", str(n)] if n > 0 else []


def video_encode_args(spec: dict[str, Any]) -> list[str]:
    export = spec["export"]
    crf = int(export.get("crf", 19))
    return [
        *ffmpeg_thread_args(),
        "-c:v", "libx264",
        "-preset", "medium",
        "-crf", str(crf),
        "-profile:v", "high",
        "-pix_fmt", "yuv420p",
        "-r", str(int(export.get("fps", 30))),
        "-color_primaries", "bt709",
        "-color_trc", "bt709",
        "-colorspace", "bt709",
        "-movflags", "+faststart",
    ]


def _loudnorm_measure(audio_wav: Path, target_i: float, target_tp: float, lra: float = 11.0) -> dict[str, float]:
    proc = subprocess.run(
        [
            ffmpeg_bin(), "-hide_banner", "-nostats",
            *ffmpeg_thread_args(), "-i", str(audio_wav),
            "-af", f"loudnorm=I={target_i}:TP={target_tp}:LRA={lra}:print_format=json",
            "-f", "null", "-",
        ],
        capture_output=True, text=True,
    )
    text = proc.stderr
    start = text.rfind("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise RuntimeError(f"loudnorm measurement failed: {text[-400:]}")
    data = json.loads(text[start:end + 1])
    return {
        "input_i": float(data["input_i"]),
        "input_tp": float(data["input_tp"]),
        "input_lra": float(data["input_lra"]),
        "input_thresh": float(data["input_thresh"]),
        "target_offset": float(data["target_offset"]),
    }


# True-peak safety: loudnorm TP is a target, not a hard ceiling, and AAC
# encoding overshoots it (2026-12-23: TP=-2.0 loudnorm delivered -1.32 dBTP,
# failing QC at -1.5). A lookahead limiter after loudnorm caps sample peaks
# below the loudnorm target, and a QC loudness/true-peak failure triggers
# automatic re-encodes at progressively lower ceilings (up to 3 attempts
# total) before failing. 2026-12-23 splitter-funnel: limiter at -3.3 dB
# still delivered -1.40 dBTP -- loudnorm upsamples to 192 kHz, so limiting
# there then downsampling to 48 kHz for AAC recreated intersample peaks.
# Fix: resample to the 48 kHz delivery rate BEFORE the limiter, keep a
# 1.2 dB limiter margin under the loudnorm ceiling, and start loudnorm
# 1 dB under the QC target.
LIMITER_MARGIN_DB = 1.2
REMEDIATION_DROP_DB = 1.0
MAX_MUX_ATTEMPTS = 3


def limiter_filter(ceiling_dbtp: float) -> str:
    """alimiter chain capping peaks at ceiling (sample-peak, level=false
    so it never re-normalises upward)."""
    limit = 10 ** (ceiling_dbtp / 20.0)
    return (f"alimiter=limit={limit:.6f}:attack=5:release=50:"
            "level=false:latency=true")


def _is_loudness_failure(errors: list[str]) -> bool:
    return bool(errors) and all(
        "true peak" in e or "integrated loudness" in e for e in errors)



def mux_master(
    video_only: Path,
    audio_wav: Path,
    out_mp4: Path,
    spec: dict[str, Any],
    *,
    verify: bool = True,
) -> dict[str, Any]:
    """Two-pass loudnorm + AAC mux + atomic rename, optionally verify export."""
    video_only = Path(video_only)
    audio_wav = Path(audio_wav)
    out_mp4 = Path(out_mp4)
    export = spec["export"]
    audio_cfg = spec["simulation"]["audio"]
    target_i = float(audio_cfg.get("loudness_target_lufs", -14.0))
    target_tp = float(audio_cfg.get("true_peak_max_dbtp", -1.5))
    # Leave AAC encoding headroom so the delivered true peak stays <= target.
    norm_tp = min(target_tp - 1.0, -2.5)
    bitrate = int(audio_cfg.get("aac_bitrate_bps", export.get("audio_bitrate_bps", 192000)))
    tmp_out = out_mp4.with_suffix(".tmp.mp4")
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    preferred_encoder = select_aac_encoder()
    encoders = [preferred_encoder]
    if preferred_encoder == "aac_at" and "aac" in ffmpeg_encoder_names():
        encoders.append("aac")

    attempts: list[dict[str, Any]] = []
    # Attempt 1: normal ceiling. Attempts 2-3 (only on loudness/TP QC
    # failure): re-encode audio 1 dB lower each time. Video is copied, so
    # remediation is cheap and never re-renders frames. The volume
    # envelope's chaos gain is already baked into audio_wav, and the
    # limiter sits after loudnorm, so envelope peaks are capped too.
    ceilings = tuple(norm_tp - REMEDIATION_DROP_DB * i
                       for i in range(MAX_MUX_ATTEMPTS))
    for attempt_no, ceiling_tp in enumerate(ceilings, start=1):
        measured = _loudnorm_measure(audio_wav, target_i, ceiling_tp)
        filter_spec = (
            f"loudnorm=I={target_i}:TP={ceiling_tp}:LRA=11:"
            f"measured_I={measured['input_i']}:measured_TP={measured['input_tp']}:"
            f"measured_LRA={measured['input_lra']}:measured_thresh={measured['input_thresh']}:"
            f"offset={measured['target_offset']}:linear=true,"
            "aresample=48000,"
            + limiter_filter(ceiling_tp - LIMITER_MARGIN_DB)
        )
        proc: subprocess.CompletedProcess[str] | None = None
        audio_encoder = preferred_encoder
        for candidate in encoders:
            audio_encoder = candidate
            candidate_filter = filter_spec
            encoder_args = ["-c:a", audio_encoder, "-b:a", str(bitrate)]
            if audio_encoder == "aac_at":
                encoder_args += ["-aac_at_mode", "cbr"]
            else:
                # Native AAC is ABR; low-level dither keeps bitrate in
                # window (peak -80 dBFS, before limiter headroom check).
                candidate_filter += (
                    ",aeval=val(0)+0.0001*(2*random(0)-1)"
                    "|val(1)+0.0001*(2*random(1)-1)"
                )
            cmd = [
                ffmpeg_bin(), "-y", "-hide_banner", "-loglevel", "error",
                *ffmpeg_thread_args(),
                "-i", str(video_only), "-i", str(audio_wav),
                "-map", "0:v:0", "-map", "1:a:0",
                "-c:v", "copy",
                "-af", candidate_filter,
                *encoder_args, "-ar", "48000", "-ac", "2",
                "-movflags", "+faststart", "-shortest",
                "-map_metadata", "-1",
                str(tmp_out),
            ]
            proc = subprocess.run(cmd, capture_output=True, text=True)
            if proc.returncode == 0:
                break
            tmp_out.unlink(missing_ok=True)
        if proc is None or proc.returncode != 0:
            error = proc.stderr[-800:] if proc is not None else "no AAC encoder was available"
            tmp_out.unlink(missing_ok=True)
            raise RuntimeError(f"ffmpeg mux failed: {error}")
        report: dict[str, Any] = {
            "output": None,
            "loudnorm_measure": measured,
            "loudnorm_target": {"integrated_lufs": target_i,
                                "true_peak_dbtp": ceiling_tp},
            "limiter_ceiling_dbtp": ceiling_tp - LIMITER_MARGIN_DB,
            "audio_bitrate_bps": bitrate,
            "audio_encoder": audio_encoder,
            "attempt": attempt_no,
            "remediated": attempt_no > 1,
        }
        if verify:
            verification = verify_export(tmp_out, spec)
            verification["checked_temp_path"] = str(tmp_out)
            verification["path"] = str(out_mp4)
            report["verify"] = verification
            attempts.append({
                "attempt": attempt_no, "ceiling_dbtp": ceiling_tp,
                "passed": verification["passed"],
                "errors": verification.get("errors", []),
                "true_peak_dbtp": verification.get("true_peak_dbtp"),
                "loudness_lufs": verification.get("loudness_lufs"),
            })
            report["attempts"] = attempts
            if not verification["passed"]:
                if attempt_no < MAX_MUX_ATTEMPTS and _is_loudness_failure(
                        verification.get("errors", [])):
                    # Auto-remediate at lower ceiling; keep tmp
                    # overwritten by next attempt, never publish failed.
                    continue
                tmp_out.unlink(missing_ok=True)
                report["written"] = False
                return report
        os.replace(tmp_out, out_mp4)
        report["output"] = str(out_mp4)
        report["written"] = True
        return report
    raise RuntimeError("unreachable: mux attempts exhausted")
