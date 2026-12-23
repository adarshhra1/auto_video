"""Deterministic balanced-v0.2 ranker, missing-signal reweighting, diversity, candidate windows."""
from __future__ import annotations

import copy

import pytest

from clipper.config import Config
from clipper.detection.candidate_windows import (
    Detection,
    chat_bucket_peaks,
    detections_from_features,
    generate_candidates,
    merge_detections,
)
from clipper.ranking.deduplicate import overlap_fraction, suppress_overlaps
from clipper.ranking.diversity import select_diverse, selection_summary
from clipper.ranking.score import SCORE_VERSION, WEIGHTS, rank_pre_diversity, score_candidate


def full_metrics() -> dict:
    return {
        "audience_reaction": {
            "chat_spike_ratio": 4.0, "unique_chatters": 18, "emote_diversity": 0.7, "persistence": 0.8,
        },
        "audio_intensity": {
            "peak_rms_ratio": 3.0, "onset_strength": 0.9, "sustained_energy": 0.8,
            "peak_dbfs": -4.0, "clipping_ratio": 0.0,
        },
        "gameplay_event": {
            "visual_activity": 0.2, "motion_peak": 0.35, "game_event_confidence": None,
            "validated_profile": False, "profile_status": "generic_only",
        },
        "event_structure": {
            "build_up": 0.9, "onset_confidence": 0.9, "duration_fit": 1.0,
            "post_event_reaction": 0.8, "context_completeness": 0.9,
        },
        "cross_signal": {"coinciding_categories": ["chat", "audio", "visual"], "coincidence_strength": 0.8},
        "clip_quality": {
            "boundary_confidence": 0.9, "dead_space_ratio": 0.1, "media_integrity": 1.0,
            "duration_fit": 1.0, "crop_suitability": 1.0,
        },
    }


def test_weights_and_score_formula_contract() -> None:
    assert SCORE_VERSION == "balanced-v0.2"
    assert WEIGHTS == {
        "audience_reaction": 25.0,
        "audio_intensity": 20.0,
        "gameplay_event": 25.0,
        "event_structure": 15.0,
        "cross_signal": 10.0,
        "clip_quality": 5.0,
    }
    assert sum(WEIGHTS.values()) == 100.0
    result = score_candidate(full_metrics())
    assert 0.0 <= result.total_score <= 100.0
    assert result.total_score > 50.0
    assert result.coverage == pytest.approx(1.0)
    assert result.score_version == "balanced-v0.2"
    comps = result.as_dict()["components"]
    assert abs(sum(c["effective_weight_renormalized"] for c in comps.values() if isinstance(c, dict) and "available" in c) - 1.0) < 1e-4


def test_missing_signals_reweighted_not_zeroed() -> None:
    metrics = full_metrics()
    full = score_candidate(metrics)
    no_chat = copy.deepcopy(metrics)
    no_chat["audience_reaction"] = None
    partial = score_candidate(no_chat)
    assert partial.coverage == pytest.approx(0.75)
    comps = partial.as_dict()["components"]
    assert comps["audience_reaction"]["available"] is False
    assert comps["audience_reaction"]["normalized"] is None
    # Audio weight effective share becomes 20/75 instead of 20/100
    assert comps["audio_intensity"]["effective_weight_renormalized"] == pytest.approx(20 / 75, abs=1e-5)
    assert partial.total_score > 0
    # Keeping all other components equal should not drop proportionally to missing weight.
    assert partial.total_score >= full.total_score * 0.8
    empty = score_candidate({})
    assert empty.total_score == 0.0 and empty.coverage == 0.0
    assert empty.lane == "generic"


def test_ranker_is_deterministic_and_tie_breaks() -> None:
    cands = [
        {"candidate_uid": "c_b", "source_uid": "s1", "start_seconds": 10.0, "raw_metrics": full_metrics()},
        {"candidate_uid": "c_a", "source_uid": "s1", "start_seconds": 10.0, "raw_metrics": full_metrics()},
        {"candidate_uid": "c_c", "source_uid": "s2", "start_seconds": 5.0, "raw_metrics": full_metrics()},
    ]
    first = rank_pre_diversity(copy.deepcopy(cands))
    second = rank_pre_diversity(copy.deepcopy(cands))
    assert [(c["candidate_uid"], c["total_score"]) for c in first] == [
        (c["candidate_uid"], c["total_score"]) for c in second
    ]
    # Earlier start wins tie, then candidate_uid.
    assert [c["candidate_uid"] for c in first] == ["c_c", "c_a", "c_b"]


def test_lane_assignment_evidence() -> None:
    metrics = full_metrics()
    reaction = score_candidate(metrics)
    assert reaction.lane == "streamer_reaction"
    assert reaction.lanes and "evidence" in reaction.lanes[0]
    skill_metrics = copy.deepcopy(metrics)
    skill_metrics["gameplay_event"] = {
        **skill_metrics["gameplay_event"], "game_event_confidence": 0.9, "validated_profile": True,
    }
    skill = score_candidate(skill_metrics)
    assert skill.lane in {"skill/performance", "unexpected_event"}
    assert all(l["evidence"] for l in skill.lanes)


def test_diversity_caps_and_lane_preference(config: Config) -> None:
    # 5 sources x 6 candidates; top source's 4th candidate is capped because similarly strong
    # alternatives exist on other sources (spec: per-source cap applies when alternatives exist).
    ranked = []
    for source_idx in range(5):
        for idx in range(6):
            score = 95.0 if source_idx == 0 else 94.8 - idx * 0.05
            ranked.append({
                "candidate_uid": f"cand_{source_idx}_{idx}", "source_uid": f"s{source_idx}",
                "start_seconds": float(idx), "status": "generated",
                "lane": "streamer_reaction",
                "total_score": score, "coverage": 1.0, "raw_metrics": full_metrics(),
                "pre_diversity_rank": len(ranked) + 1,
            })
    cfg = config.model_copy(update={
        "max_candidates_total": 12, "max_candidates_per_source": 3, "minimum_candidate_score": 1.0,
    })
    selected, excluded = select_diverse(ranked, cfg)
    assert len(selected) == 12
    counts: dict[str, int] = {}
    for cand in selected:
        counts[cand["source_uid"]] = counts.get(cand["source_uid"], 0) + 1
    assert all(count <= 3 for count in counts.values())
    assert counts["s0"] == 3
    assert [c["final_rank"] for c in selected] == list(range(1, 13))
    assert any("per_source_cap" in e["reason"] for e in excluded)
    summary = selection_summary(selected, excluded)
    assert summary["selected_count"] == 12
    assert set(summary["by_lane"]) == {
        "skill/performance", "streamer_reaction", "unexpected_event", "possible_humor", "generic",
    }


def test_diversity_threshold_and_lane_within_5_points(config: Config) -> None:
    ranked = [
        {"candidate_uid": "top", "source_uid": "s1", "start_seconds": 0, "status": "generated",
         "lane": "streamer_reaction", "total_score": 80.0, "coverage": 1.0, "pre_diversity_rank": 1},
        {"candidate_uid": "under", "source_uid": "s1", "start_seconds": 5, "status": "generated",
         "lane": "unexpected_event", "total_score": 77.0, "coverage": 1.0, "pre_diversity_rank": 2},
        {"candidate_uid": "low", "source_uid": "s1", "start_seconds": 9, "status": "generated",
         "lane": "generic", "total_score": 30.0, "coverage": 1.0, "pre_diversity_rank": 3},
        {"candidate_uid": "sup", "source_uid": "s1", "start_seconds": 12, "status": "suppressed",
         "suppress_reason": "duplicate_overlap", "total_score": 90.0, "coverage": 1.0, "pre_diversity_rank": 0},
    ]
    selected, excluded = select_diverse(ranked, config)
    # Top is still selected first; then underrepresented lane selected within 5 points.
    assert selected[0]["candidate_uid"] == "top"
    assert {c["candidate_uid"] for c in selected} == {"top", "under"}
    reasons = {e["candidate_uid"]: e["reason"] for e in excluded}
    assert "below_minimum_score" in reasons["low"]
    assert reasons["sup"] == "duplicate_overlap"


def test_candidate_windows_merge_bounds_and_suppression(config: Config) -> None:
    source = {
        "source_uid": "src_x", "source_id": "v1", "duration_seconds": 120.0,
        "created_at": "2026-12-20T10:00:00Z",
    }
    detections = [
        Detection(t=20.0, kind="audio_peak", intensity=0.8, ratio=3.0),
        Detection(t=22.0, kind="chat_peak", intensity=0.7, ratio=2.5),
        Detection(t=23.0, kind="visual_peak", intensity=0.6, ratio=0.6),
        # Separate cluster 8s later: its 20s minimum window overlaps the first by >50%.
        Detection(t=28.0, kind="audio_peak", intensity=0.4, ratio=1.6),
        Detection(t=80.0, kind="audio_peak", intensity=0.9, ratio=3.2),
    ]
    merged = merge_detections(detections, merge_gap_seconds=4.0)
    assert len(merged) == 3  # 20/22/23 merge; 28 separate; 80 separate
    candidates, rejected = generate_candidates(source, detections, config, source_duration=120.0)
    assert not rejected
    for cand in candidates:
        duration = cand["end_seconds"] - cand["start_seconds"]
        assert config.candidate_min_seconds - 0.06 <= duration <= config.candidate_hard_max_seconds
        assert 0.0 <= cand["start_seconds"] < cand["end_seconds"] <= 120.0
        assert cand["create_reason"]
        assert cand["signals"]
        assert cand["source_start_ts"] and cand["source_end_ts"]
        assert cand["candidate_uid"].startswith("cand_")
    # Overlapping windows on the same source are suppressed with merge provenance.
    assert any(c["status"] == "suppressed" for c in candidates)
    suppressed = [c for c in candidates if c["status"] == "suppressed"]
    assert suppressed[0]["merged_into"]
    assert any(c["merged_into"] == suppressed[0]["candidate_uid"] or c["candidate_uid"] != suppressed[0]["merged_into"] for c in candidates)
    # Stable candidate UIDs across repeated generation.
    again, _ = generate_candidates(source, detections, config, source_duration=120.0)
    assert [c["candidate_uid"] for c in candidates] == [c["candidate_uid"] for c in again]


def test_candidate_generation_rejections_and_short_media(config: Config) -> None:
    source = {"source_uid": "src_short", "duration_seconds": 10.0, "created_at": "2026-12-20T10:00:00Z"}
    cands, rejected = generate_candidates(source, [Detection(t=4.0, kind="audio_peak", intensity=1.0)], config)
    assert not cands
    assert rejected and rejected[0]["reason"] == "insufficient_pre_post_context"
    cands, rejected = generate_candidates(source, [], config)
    assert not cands and rejected[0]["reason"] == "no_detections"


def test_chat_bucket_peaks_and_detections_from_features() -> None:
    buckets = []
    for i in range(40):
        buckets.append({"media_time": float(i), "messages": 20 if 20 <= i <= 21 else 2,
                        "unique_chatters": 12 if 20 <= i <= 21 else 2,
                        "emote_diversity": 0.5})
    peaks = chat_bucket_peaks(buckets, window=15, min_ratio=2.0, min_messages=3)
    assert any(abs(p.t - 20.0) < 1e-6 for p in peaks)
    features = [
        {"feature_type": "audio_peak", "t_start": 20.0, "value": {"intensity": 0.9, "ratio_vs_baseline": 3.4}},
        {"feature_type": "visual_peak", "t_start": 20.0, "value": {"intensity": 0.7, "scene_cut": True}},
        {"feature_type": "game_event", "t_start": 20.0, "value": {"confidence": 0.8}},
    ]
    dets = detections_from_features(features, buckets)
    kinds = {d.kind for d in dets}
    assert {"audio_peak", "visual_peak", "game_event", "chat_peak"} <= kinds
    assert [d.t for d in dets] == sorted(d.t for d in dets)


def test_overlap_suppression_helper() -> None:
    assert overlap_fraction(0, 25, 5, 30) == pytest.approx(20 / 25)
    assert overlap_fraction(0, 10, 20, 30) == 0.0
    rows = [
        {"candidate_uid": "a", "source_uid": "s1", "start_seconds": 0, "end_seconds": 25,
         "status": "generated", "total_score": 80.0},
        {"candidate_uid": "b", "source_uid": "s1", "start_seconds": 5, "end_seconds": 30,
         "status": "generated", "total_score": 70.0},
        {"candidate_uid": "c", "source_uid": "s2", "start_seconds": 5, "end_seconds": 30,
         "status": "generated", "total_score": 60.0},
    ]
    kept = suppress_overlaps(rows)
    by_uid = {c["candidate_uid"]: c for c in kept}
    assert by_uid["a"]["status"] == "generated"
    assert by_uid["b"]["status"] == "suppressed"
    assert by_uid["b"]["merged_into"] == "a"
    assert by_uid["c"]["status"] == "generated"
