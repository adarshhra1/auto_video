"""Deterministic balanced-v0.2 ranker with missing-signal reweighting and lane evidence."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any

from clipper.ranking.normalize import (
    NORMALIZER_VERSION,
    clamp01,
    inverse_level,
    level_score,
    ratio_score,
    weighted_average,
)

SCORE_VERSION = "balanced-v0.2"
WEIGHTS = {
    "audience_reaction": 25.0,
    "audio_intensity": 20.0,
    "gameplay_event": 25.0,
    "event_structure": 15.0,
    "cross_signal": 10.0,
    "clip_quality": 5.0,
}
VALID_LANES = ("skill/performance", "streamer_reaction", "unexpected_event", "possible_humor", "generic")


def _audience_component(metrics: dict[str, Any]) -> tuple[float | None, dict[str, Any]]:
    raw = metrics.get("audience_reaction")
    if raw is None:
        return None, {"missing_reason": "chat_unavailable_or_no_reaction_features"}
    parts = {
        "chat_spike_vs_baseline": ratio_score(raw.get("chat_spike_ratio"), saturation=4.0),
        "unique_chatters": level_score(raw.get("unique_chatters"), 1.0, 20.0),
        "emote_diversity": level_score(raw.get("emote_diversity"), 0.0, 0.8),
        "persistence": level_score(raw.get("persistence"), 0.0, 1.0),
    }
    norm, avail, missing = weighted_average(parts)
    return norm, {"raw": raw, "parts": parts, "available_parts": avail, "missing_parts": missing,
                  "missing_reason": None if avail else "no_audience_features"}


def _audio_component(metrics: dict[str, Any]) -> tuple[float | None, dict[str, Any]]:
    raw = metrics.get("audio_intensity")
    if raw is None:
        return None, {"missing_reason": "audio_unavailable_or_no_audio_features"}
    parts = {
        "peak_rms_vs_baseline": ratio_score(raw.get("peak_rms_ratio"), saturation=3.0),
        "onset_strength": level_score(raw.get("onset_strength"), 0.0, 1.0),
        "sustained_energy": level_score(raw.get("sustained_energy"), 0.0, 1.0),
        "peak_level": level_score(raw.get("peak_dbfs"), -30.0, -3.0),
        "clipping_quality": inverse_level(raw.get("clipping_ratio"), 0.0, 0.01),
    }
    norm, avail, missing = weighted_average(parts)
    return norm, {"raw": raw, "parts": parts, "available_parts": avail, "missing_parts": missing,
                  "missing_reason": None if avail else "no_audio_features"}


def _gameplay_component(metrics: dict[str, Any]) -> tuple[float | None, dict[str, Any]]:
    raw = metrics.get("gameplay_event")
    if raw is None:
        return None, {"missing_reason": "no_visual_or_gameplay_features"}
    parts = {
        "visual_activity": level_score(raw.get("visual_activity"), 0.0, 0.25),
        "motion_peak": level_score(raw.get("motion_peak"), 0.0, 0.4),
        "game_event_confidence": level_score(raw.get("game_event_confidence"), 0.0, 1.0),
    }
    # visual activity is valid generic gameplay evidence; game event confidence is only present when validated.
    if raw.get("game_event_confidence") is None:
        parts = {k: v for k, v in parts.items() if k != "game_event_confidence"}
    norm, avail, missing = weighted_average(parts)
    return norm, {"raw": raw, "parts": parts, "available_parts": avail, "missing_parts": missing,
                  "missing_reason": None if avail else "no_gameplay_features",
                  "game_event_missing": raw.get("game_event_confidence") is None}


def _structure_component(metrics: dict[str, Any]) -> tuple[float | None, dict[str, Any]]:
    raw = metrics.get("event_structure")
    if raw is None:
        return None, {"missing_reason": "no_event_structure_features"}
    parts = {
        "build_up": level_score(raw.get("build_up"), 0.0, 1.0),
        "onset_confidence": level_score(raw.get("onset_confidence"), 0.0, 1.0),
        "duration_fit": level_score(raw.get("duration_fit"), 0.0, 1.0),
        "post_event_reaction": level_score(raw.get("post_event_reaction"), 0.0, 1.0),
        "context_completeness": level_score(raw.get("context_completeness"), 0.0, 1.0),
    }
    norm, avail, missing = weighted_average(parts)
    return norm, {"raw": raw, "parts": parts, "available_parts": avail, "missing_parts": missing,
                  "missing_reason": None if avail else "no_structure_features"}


def _cross_signal_component(metrics: dict[str, Any]) -> tuple[float | None, dict[str, Any]]:
    raw = metrics.get("cross_signal")
    if raw is None:
        return None, {"missing_reason": "cross_signal_not_evaluable"}
    categories = raw.get("coinciding_categories") or []
    if len(categories) < 2:
        return None, {"raw": raw, "missing_reason": "needs_at_least_two_independent_signals"}
    # Independent measurements of different modalities only; duplicate audio/visual peaks count once.
    independent = sorted(set(categories))
    count_score = level_score(len(independent), 2.0, 4.0)
    window_score = level_score(raw.get("coincidence_strength"), 0.0, 1.0)
    norm, avail, missing = weighted_average({
        "independent_signal_count": count_score,
        "coincidence_strength": window_score,
    })
    return norm, {"raw": raw, "parts": {"independent_signal_count": count_score,
                                         "coincidence_strength": window_score},
                  "available_parts": avail, "missing_parts": missing, "missing_reason": None}


def _clip_quality_component(metrics: dict[str, Any]) -> tuple[float | None, dict[str, Any]]:
    raw = metrics.get("clip_quality")
    if raw is None:
        return None, {"missing_reason": "no_clip_quality_features"}
    parts = {
        "boundary_confidence": level_score(raw.get("boundary_confidence"), 0.0, 1.0),
        "dead_space_avoidance": inverse_level(raw.get("dead_space_ratio"), 0.0, 1.0),
        "media_integrity": level_score(raw.get("media_integrity"), 0.0, 1.0),
        "duration_fit": level_score(raw.get("duration_fit"), 0.0, 1.0),
        "crop_suitability": level_score(raw.get("crop_suitability"), 0.0, 1.0),
    }
    norm, avail, missing = weighted_average(parts)
    return norm, {"raw": raw, "parts": parts, "available_parts": avail, "missing_parts": missing,
                  "missing_reason": None if avail else "no_quality_features"}


COMPONENT_FUNCTIONS = {
    "audience_reaction": _audience_component,
    "audio_intensity": _audio_component,
    "gameplay_event": _gameplay_component,
    "event_structure": _structure_component,
    "cross_signal": _cross_signal_component,
    "clip_quality": _clip_quality_component,
}


@dataclass
class ScoreResult:
    total_score: float
    coverage: float
    components: dict[str, Any]
    lane: str
    lanes: list[dict[str, Any]]
    score_version: str = SCORE_VERSION
    normalizer_version: str = NORMALIZER_VERSION

    def as_dict(self) -> dict[str, Any]:
        return {
            "score_version": self.score_version,
            "normalizer_version": self.normalizer_version,
            "weights": dict(WEIGHTS),
            "components": self.components,
            "total_score": round(self.total_score, 4),
            "coverage": round(self.coverage, 4),
            "confidence": round(self.coverage, 4),
            "lane": self.lane,
            "lanes": self.lanes,
        }


def assign_lanes(metrics: dict[str, Any], components: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
    lanes: list[dict[str, Any]] = []
    game = metrics.get("gameplay_event") or {}
    if game.get("game_event_confidence") is not None and game.get("validated_profile") and game["game_event_confidence"] >= 0.6:
        lanes.append({
            "lane": "skill/performance",
            "evidence": {"game_event_confidence": game["game_event_confidence"],
                         "profile_status": game.get("profile_status")},
            "confidence": round(float(game["game_event_confidence"]), 4),
        })
    audio = metrics.get("audio_intensity") or {}
    audience = metrics.get("audience_reaction") or {}
    audio_norm = (components.get("audio_intensity") or {}).get("normalized")
    audience_norm = (components.get("audience_reaction") or {}).get("normalized")
    speech = metrics.get("speech_evidence") or {}
    speech_strength = float(speech.get("reaction_strength") or 0.0) if isinstance(speech, dict) else 0.0
    if (audio_norm is not None and audio_norm >= 0.55) or (audience_norm is not None and audience_norm >= 0.6) \
            or speech_strength >= 0.45:
        lane_conf = max(audio_norm or 0.0, audience_norm or 0.0, speech_strength)
        lanes.append({
            "lane": "streamer_reaction",
            "evidence": {
                "audio_component": audio_norm,
                "audience_component": audience_norm,
                "speech_reaction_strength": round(speech_strength, 4),
                "peak_rms_ratio": audio.get("peak_rms_ratio"),
                "chat_spike_ratio": audience.get("chat_spike_ratio"),
                "speech_keywords": (speech.get("keyword_hits") if isinstance(speech, dict) else None),
            },
            "confidence": round(float(lane_conf), 4),
        })
    if game.get("game_event_confidence") is not None and game.get("validated_profile") and game["game_event_confidence"] >= 0.7:
        lanes.append({
            "lane": "unexpected_event",
            "evidence": {"game_event_confidence": game["game_event_confidence"],
                         "validated_profile": True},
            "confidence": round(float(game["game_event_confidence"]) * 0.9, 4),
        })
    laughter = metrics.get("laughter_signal")
    if isinstance(laughter, dict) and laughter.get("confidence") is not None and lanes:
        lanes.append({
            "lane": "possible_humor",
            "evidence": {"laughter_confidence": laughter["confidence"],
                         "supporting_reaction": True},
            "confidence": round(float(laughter["confidence"]) * 0.8, 4),
        })
    if not lanes:
        lanes.append({
            "lane": "generic",
            "evidence": {"reason": "evidence does not support a specific lane; generic signals only"},
            "confidence": round(float(components.get("coverage", 0.0)), 4),
        })
    # Primary lane: highest confidence, preferring specific lanes over generic.
    specific = [l for l in lanes if l["lane"] != "generic"]
    primary = max(specific, key=lambda l: (l["confidence"], VALID_LANES.index(l["lane"])))["lane"] if specific else "generic"
    return primary, lanes


def score_candidate(metrics: dict[str, Any]) -> ScoreResult:
    """Score 0..100. Missing components are excluded and weights renormalized; never zeroed."""
    components: dict[str, Any] = {}
    available_weight = 0.0
    for name, weight in WEIGHTS.items():
        fn = COMPONENT_FUNCTIONS[name]
        normalized, detail = fn(metrics)
        available = normalized is not None
        if available:
            available_weight += weight
        components[name] = {
            "weight": weight,
            "available": available,
            "normalized": round(normalized, 6) if normalized is not None else None,
            "weighted_score": round(normalized * weight, 6) if normalized is not None else None,
            "effective_weight": round(weight / 100.0, 4),
            "effective_weight_renormalized": None,
            **detail,
        }
    if available_weight <= 0:
        return ScoreResult(0.0, 0.0, components, "generic", [{"lane": "generic",
                          "evidence": {"reason": "no available components"}, "confidence": 0.0}])
    total = 0.0
    for name, comp in components.items():
        if comp["available"]:
            eff = comp["weight"] / available_weight
            comp["effective_weight_renormalized"] = round(eff, 6)
            total += comp["normalized"] * eff
        else:
            comp["effective_weight_renormalized"] = 0.0
    coverage = available_weight / 100.0
    components["coverage"] = round(coverage, 4)
    lane, lanes = assign_lanes(metrics, components)
    return ScoreResult(total_score=clamp01(total) * 100.0, coverage=coverage,
                       components=components, lane=lane, lanes=lanes)


def tie_break_key(candidate: dict[str, Any]) -> tuple:
    """Deterministic tie-break: score desc, coverage desc, earlier source start, candidate_uid."""
    return (
        -float(candidate.get("total_score") or 0.0),
        -float(candidate.get("coverage") or 0.0),
        float(candidate.get("start_seconds") or 0.0),
        str(candidate.get("candidate_uid") or ""),
    )


def rank_pre_diversity(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    scored = []
    for cand in candidates:
        metrics = cand.get("raw_metrics") or cand.get("metrics") or {}
        result = score_candidate(metrics)
        enriched = dict(cand)
        enriched["score"] = result.as_dict()
        enriched["total_score"] = round(result.total_score, 4)
        enriched["coverage"] = round(result.coverage, 4)
        enriched["lane"] = result.lane
        enriched["lanes"] = result.lanes
        scored.append(enriched)
    scored.sort(key=tie_break_key)
    for idx, cand in enumerate(scored, start=1):
        cand["pre_diversity_rank"] = idx
        cand["tie_break_explanation"] = (
            "ordered by total_score desc, coverage desc, start_seconds asc, candidate_uid asc"
        )
    return scored
