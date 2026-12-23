"""Section 4 Phase 8 QA rubric helper (100-point score, 85 pass threshold)."""
from __future__ import annotations

import math
from typing import Any


def evaluate_qa(
    spec: dict[str, Any],
    category_scores: dict[str, float],
    *,
    critical_defects: list[str] | None = None,
    automatic_rejections: list[str] | None = None,
    notes: list[str] | None = None,
) -> dict[str, Any]:
    qa = spec["qa"]
    weights: dict[str, int] = qa["score_weights"]
    critical_defects = list(critical_defects or [])
    automatic_rejections = list(automatic_rejections or [])
    errors: list[str] = []

    missing = sorted(set(weights) - set(category_scores))
    unknown = sorted(set(category_scores) - set(weights))
    if missing:
        errors.append(f"missing category scores: {missing}")
    if unknown:
        errors.append(f"unknown category scores: {unknown}")

    breakdown: dict[str, dict[str, float]] = {}
    total = 0.0
    for key, available in weights.items():
        raw_score = category_scores.get(key, 0.0)
        if isinstance(raw_score, bool) or not isinstance(raw_score, (int, float)):
            errors.append(f"category {key} score must be a finite number")
            score = 0.0
        else:
            score = float(raw_score)
            if not math.isfinite(score):
                errors.append(f"category {key} score must be a finite number")
                score = 0.0
        if score < 0 or score > available:
            errors.append(f"category {key} score {score} outside 0..{available}")
        fraction = score / available if available else 0.0
        if fraction < float(qa["min_category_fraction"]):
            errors.append(
                f"category {key} below {qa['min_category_fraction'] * 100:.0f}% floor "
                f"({score:.2f}/{available})"
            )
        breakdown[key] = {
            "score": round(score, 2),
            "available": float(available),
            "fraction": round(fraction, 4),
        }
        total += score

    required_score = float(qa["pass_score"])
    if not math.isfinite(total) or total < required_score:
        errors.append(f"total score {total:.2f} below pass threshold {required_score:.0f}")
    if critical_defects and qa.get("critical_defect_allowed") is False:
        errors.append(f"critical defects present: {critical_defects}")
    if automatic_rejections:
        errors.append(f"automatic rejection triggered: {automatic_rejections}")

    return {
        "passed": not errors,
        "total_score": round(total, 2) if math.isfinite(total) else None,
        "pass_score": required_score,
        "category_breakdown": breakdown,
        "critical_defects": critical_defects,
        "automatic_rejections": automatic_rejections,
        "notes": list(notes or []),
        "errors": errors,
    }
