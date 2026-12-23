"""Duplicate/overlap suppression utilities for candidates from the same source."""
from __future__ import annotations

from typing import Any


def overlap_fraction(a_start: float, a_end: float, b_start: float, b_end: float) -> float:
    overlap = min(a_end, b_end) - max(a_start, b_start)
    if overlap <= 0:
        return 0.0
    shorter = min(a_end - a_start, b_end - b_start)
    return overlap / shorter if shorter > 0 else 0.0


def suppress_overlaps(candidates: list[dict[str, Any]], threshold: float = 0.5) -> list[dict[str, Any]]:
    """Suppress same-source overlapping candidates, preserving merge links and reasons."""
    ordered = sorted(candidates, key=lambda c: (
        -float(c.get("total_score") or 0.0),
        float(c.get("start_seconds") or 0.0),
        str(c.get("candidate_uid") or ""),
    ))
    kept: list[dict[str, Any]] = []
    for cand in ordered:
        if cand.get("status") == "suppressed":
            continue
        duplicate_of = None
        for winner in kept:
            if winner.get("source_uid") != cand.get("source_uid"):
                continue
            if overlap_fraction(
                float(winner["start_seconds"]), float(winner["end_seconds"]),
                float(cand["start_seconds"]), float(cand["end_seconds"]),
            ) >= threshold:
                duplicate_of = winner
                break
        if duplicate_of is not None:
            cand["status"] = "suppressed"
            cand["suppress_reason"] = "duplicate_overlap: overlaps a higher-ranked candidate on the same source"
            cand["merged_into"] = duplicate_of.get("candidate_uid")
            kept.append(cand)
        else:
            kept.append(cand)
    return kept
