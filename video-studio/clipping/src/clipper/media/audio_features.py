"""Deterministic numpy audio feature extraction from a 16 kHz mono derived track."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np

from clipper.media.tools import ffmpeg_bin, run_cmd

EXTRACTOR_VERSION = "audio-numpy-v1"


def decode_pcm(path: Path, sample_rate: int = 16000, max_seconds: float | None = None,
               start_seconds: float = 0.0) -> tuple[np.ndarray | None, str | None]:
    if not path.exists():
        return None, "source_missing"
    args = [ffmpeg_bin(), "-v", "error"]
    if start_seconds > 0:
        args += ["-ss", f"{start_seconds:.3f}"]
    args += [
        "-i", str(path),
        "-vn", "-ac", "1", "-ar", str(sample_rate), "-f", "s16le", "-acodec", "pcm_s16le",
    ]
    if max_seconds is not None:
        args += ["-t", str(max_seconds)]
    args += ["-"]
    try:
        result = __import__("subprocess").run(args, capture_output=True, timeout=180)
    except Exception as exc:
        return None, f"decode_error:{type(exc).__name__}"
    if result.returncode != 0:
        stderr = result.stderr.decode("utf-8", "replace")
        if "does not contain any stream" in stderr or "Output file does not contain any stream" in stderr:
            return None, "no_audio_stream"
        return None, "decode_failed"
    if not result.stdout:
        return None, "empty_audio"
    samples = np.frombuffer(result.stdout, dtype=np.int16).astype(np.float32) / 32768.0
    return samples, None


def extract_audio_features(
    path: Path,
    sample_rate: int = 16000,
    window_seconds: float = 0.5,
    max_seconds: float | None = None,
    offset_seconds: float = 0.0,
    start_seconds: float = 0.0,
) -> dict[str, Any]:
    samples, error = decode_pcm(path, sample_rate, max_seconds, start_seconds)
    base = {
        "extractor_version": EXTRACTOR_VERSION,
        "sample_rate": sample_rate,
        "window_seconds": window_seconds,
        "source_id": str(path),
        "offset_seconds": offset_seconds,
    }
    if samples is None:
        return {
            **base,
            "available": False,
            "missing_reason": error or "unknown",
            "windows": [],
            "summary": None,
        }
    hop = max(1, int(round(sample_rate * window_seconds)))
    n_windows = max(1, int(np.ceil(len(samples) / hop)))
    windows: list[dict[str, Any]] = []
    prev_spectrum = None
    for idx in range(n_windows):
        chunk = samples[idx * hop:(idx + 1) * hop]
        if len(chunk) == 0:
            break
        rms = float(np.sqrt(np.mean(np.square(chunk))))
        peak = float(np.max(np.abs(chunk)))
        clipping_ratio = float(np.mean(np.abs(chunk) >= 0.999))
        rms_dbfs = float(20.0 * np.log10(max(rms, 1e-9)))
        peak_dbfs = float(20.0 * np.log10(max(peak, 1e-9)))
        padded = np.zeros(hop, dtype=np.float32)
        padded[:len(chunk)] = chunk
        spectrum = np.abs(np.fft.rfft(padded * np.hanning(len(padded))))
        if prev_spectrum is None:
            flux = 0.0
        else:
            denom = np.linalg.norm(prev_spectrum) * np.linalg.norm(spectrum) + 1e-9
            flux = float(1.0 - np.dot(prev_spectrum, spectrum) / denom)
        prev_spectrum = spectrum
        windows.append({
            "t_start": round(offset_seconds + idx * window_seconds, 4),
            "t_end": round(offset_seconds + (idx + 1) * window_seconds, 4),
            "rms": round(rms, 6),
            "rms_dbfs": round(rms_dbfs, 3),
            "peak": round(peak, 6),
            "peak_dbfs": round(peak_dbfs, 3),
            "clipping_ratio": round(clipping_ratio, 6),
            "spectral_flux": round(max(0.0, flux), 6),
            "onset": False,
        })
    fluxes = np.array([w["spectral_flux"] for w in windows], dtype=float)
    rms_series = np.array([w["rms"] for w in windows], dtype=float)
    if len(fluxes) >= 3:
        median = float(np.median(fluxes))
        mad = float(np.median(np.abs(fluxes - median))) + 1e-6
        for idx, w in enumerate(windows):
            w["onset"] = bool(fluxes[idx] > median + 3.0 * mad and fluxes[idx] > 0.02)
    peak_rms = float(np.max(rms_series)) if len(rms_series) else 0.0
    mean_rms = float(np.mean(rms_series)) if len(rms_series) else 0.0
    silence_ratio = float(np.mean(rms_series < 0.01)) if len(rms_series) else 1.0
    summary = {
        "windows": len(windows),
        "duration_seconds": round(len(samples) / sample_rate, 4),
        "mean_rms": round(mean_rms, 6),
        "peak_rms": round(peak_rms, 6),
        "peak_level_dbfs": round(float(20.0 * np.log10(max(float(np.max(np.abs(samples))), 1e-9))), 3),
        "peak_dbfs": round(float(np.max(np.abs(samples))), 6),
        "clipping_ratio": round(float(np.mean(np.abs(samples) >= 0.999)), 6),
        "silence_ratio": round(silence_ratio, 4),
        "onsets": sum(1 for w in windows if w["onset"]),
        "silent": bool(silence_ratio >= 0.98),
        "clipped": bool(float(np.mean(np.abs(samples) >= 0.999)) > 0.005),
    }
    return {**base, "available": True, "missing_reason": None, "windows": windows, "summary": summary}


def audio_peaks(features: dict[str, Any], baseline: float | None = None) -> list[dict[str, Any]]:
    if not features.get("available"):
        return []
    windows = features.get("windows", [])
    if not windows:
        return []
    rms = np.array([w["rms"] for w in windows], dtype=float)
    base = baseline if baseline is not None else max(float(np.median(rms)), 1e-4)
    peaks = []
    for idx, w in enumerate(windows):
        ratio = w["rms"] / max(base, 1e-4)
        if (ratio >= 1.8 and w["rms"] >= 0.03) or (w["onset"] and w["rms"] >= 0.04):
            peaks.append({
                "t": w["t_start"],
                "intensity": round(float(min(1.0, max(ratio / 4.0, w["rms"] * 2.5))), 4),
                "kind": "audio_peak",
                "ratio_vs_baseline": round(ratio, 3),
            })
    return peaks
