"""Versioned deterministic normalization helpers (all outputs 0..1)."""
from __future__ import annotations

from typing import Any

NORMALIZER_VERSION = "norm-v0.1"


def clamp01(value: float) -> float:
    if value != value:  # NaN
        return 0.0
    return max(0.0, min(1.0, float(value)))


def ratio_score(ratio: float | None, saturation: float = 4.0) -> float | None:
    """Map a baseline-relative ratio (1.0 = baseline) to 0..1, saturating at 1+saturation."""
    if ratio is None:
        return None
    return clamp01((float(ratio) - 1.0) / max(saturation, 1e-6))


def level_score(value: float | None, low: float, high: float) -> float | None:
    if value is None:
        return None
    if high <= low:
        return clamp01(value)
    return clamp01((float(value) - low) / (high - low))


def inverse_level(value: float | None, low: float, high: float) -> float | None:
    score = level_score(value, low, high)
    return None if score is None else clamp01(1.0 - score)


def present_score(value: float | None) -> float | None:
    return None if value is None else clamp01(float(value))


def weighted_average(parts: dict[str, float | None]) -> tuple[float | None, dict[str, float], list[str]]:
    """Average available normalized parts, excluding missing (not zero)."""
    available = {k: clamp01(v) for k, v in parts.items() if v is not None}
    missing = [k for k, v in parts.items() if v is None]
    if not available:
        return None, {}, missing
    return sum(available.values()) / len(available), available, missing


def describe_normalization() -> dict[str, Any]:
    return {
        "version": NORMALIZER_VERSION,
        "functions": {
            "ratio_score": "clamp01((ratio - 1) / saturation), saturation default 4",
            "level_score": "clamp01((value - low) / (high - low))",
            "inverse_level": "1 - level_score",
            "weighted_average": "mean of available normalized parts; missing excluded and reported",
        },
    }
