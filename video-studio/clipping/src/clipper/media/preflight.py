"""Pre-render quality gate from persisted abnormal audio/visual spans.

The full export QC still runs after FFmpeg; this gate avoids spending a render on
windows the source feature index already shows as silent, frozen or black.
Rows of type ``audio_quiet``, ``visual_frozen`` and ``visual_black`` are compact
coalesced spans persisted by :mod:`clipper.media.index`.
"""
from __future__ import annotations

from typing import Any

ABNORMAL_FEATURE_TYPES = ("audio_quiet", "visual_frozen", "visual_black")


def coalesce_intervals(intervals: list[tuple[float, float]], gap: float = 0.05) -> list[tuple[float, float]]:
    clean = sorted((float(a), float(b)) for a, b in intervals if float(b) > float(a))
    if not clean:
        return []
    merged: list[list[float]] = [[clean[0][0], clean[0][1]]]
    for start, end in clean[1:]:
        if start <= merged[-1][1] + gap:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return [(round(a, 4), round(b, 4)) for a, b in merged]


def _span_ratio(rows: list[dict[str, Any]], start: float, end: float) -> float:
    duration = max(0.001, end - start)
    covered = 0.0
    for row in rows:
        a = max(start, float(row.get("t_start", start)))
        b = min(end, float(row.get("t_end", row.get("t_start", start))))
        if b > a:
            covered += b - a
    return round(min(1.0, covered / duration), 4)


def preflight_candidate_quality(features: list[dict[str, Any]], start: float, end: float) -> dict[str, Any]:
    by_type: dict[str, list[dict[str, Any]]] = {name: [] for name in ABNORMAL_FEATURE_TYPES}
    for row in features:
        ftype = row.get("feature_type")
        if ftype in by_type:
            by_type[ftype].append(row)
    silence_ratio = _span_ratio(by_type["audio_quiet"], start, end)
    frozen_ratio = _span_ratio(by_type["visual_frozen"], start, end)
    black_ratio = _span_ratio(by_type["visual_black"], start, end)
    errors: list[str] = []
    warnings: list[str] = []
    if silence_ratio >= 0.98:
        errors.append(f"preflight_audio_silent:{silence_ratio}")
    if frozen_ratio > 0.5:
        errors.append(f"preflight_visual_frozen:{frozen_ratio}")
    elif frozen_ratio > 0.15:
        warnings.append(f"preflight_visual_frozen_warning:{frozen_ratio}")
    if black_ratio > 0.5:
        errors.append(f"preflight_visual_black:{black_ratio}")
    return {
        "passed": not errors,
        "errors": errors,
        "warnings": warnings,
        "silence_ratio": silence_ratio,
        "frozen_ratio": frozen_ratio,
        "black_ratio": black_ratio,
        "duration_seconds": round(max(0.0, end - start), 3),
    }
