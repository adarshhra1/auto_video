"""Diversity selection: top-N cap, per-source cap, within-5-point lane preference."""
from __future__ import annotations

from typing import Any

from clipper.config import Config
from clipper.ranking.score import VALID_LANES, tie_break_key


def select_diverse(candidates: list[dict[str, Any]], config: Config) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return (selected, exclusions). Selection is deterministic and auditable."""
    eligible = [
        c for c in candidates
        if c.get("status") != "suppressed"
        and float(c.get("total_score") or 0.0) >= config.minimum_candidate_score
    ]
    eligible.sort(key=tie_break_key)
    excluded: list[dict[str, Any]] = []
    # Threshold exclusions
    for c in candidates:
        if c.get("status") == "suppressed":
            excluded.append({"candidate_uid": c.get("candidate_uid"), "reason": c.get("suppress_reason") or "suppressed",
                             "pre_diversity_rank": c.get("pre_diversity_rank")})
        elif float(c.get("total_score") or 0.0) < config.minimum_candidate_score:
            excluded.append({"candidate_uid": c.get("candidate_uid"),
                             "reason": f"below_minimum_score ({c.get('total_score')} < {config.minimum_candidate_score})",
                             "pre_diversity_rank": c.get("pre_diversity_rank")})
    selected: list[dict[str, Any]] = []
    remaining = list(eligible)
    source_counts: dict[str, int] = {}
    lane_counts: dict[str, int] = {}
    while remaining and len(selected) < config.max_candidates_total:
        top = remaining[0]
        top_score = float(top.get("total_score") or 0.0)
        similar = [c for c in remaining if float(c.get("total_score") or 0.0) >= top_score - 5.0]
        # Within 5 points, prefer an underrepresented evidence lane (no quotas forced).
        min_lane_count = min(lane_counts.get(c.get("lane", "generic"), 0) for c in similar)
        lane_preferred = [
            c for c in similar
            if lane_counts.get(c.get("lane", "generic"), 0) == min_lane_count
        ]
        pick = lane_preferred[0] if lane_preferred else top
        # Source cap: skip only when similarly strong alternatives exist elsewhere.
        source_uid = str(pick.get("source_uid"))
        if source_counts.get(source_uid, 0) >= config.max_candidates_per_source:
            alternatives = [
                c for c in similar
                if str(c.get("source_uid")) != source_uid
                and source_counts.get(str(c.get("source_uid")), 0) < config.max_candidates_per_source
                and float(c.get("total_score") or 0.0) >= float(pick.get("total_score") or 0.0) - 5.0
            ]
            if alternatives:
                excluded.append({
                    "candidate_uid": pick.get("candidate_uid"),
                    "reason": f"per_source_cap ({config.max_candidates_per_source}) with similarly strong alternative",
                    "pre_diversity_rank": pick.get("pre_diversity_rank"),
                })
                remaining.remove(pick)
                continue
        adjusted = pick is not top
        chosen = dict(pick)
        chosen["final_rank"] = len(selected) + 1
        chosen["diversity_adjustment"] = (
            f"selected from within-5-point group to prefer underrepresented lane ({chosen.get('lane')})"
            if adjusted else "selected in pre-diversity order"
        )
        chosen["pre_diversity_rank_preserved"] = chosen.get("pre_diversity_rank")
        selected.append(chosen)
        source_counts[source_uid] = source_counts.get(source_uid, 0) + 1
        lane = chosen.get("lane", "generic")
        lane_counts[lane] = lane_counts.get(lane, 0) + 1
        remaining.remove(pick)
    for c in remaining:
        excluded.append({
            "candidate_uid": c.get("candidate_uid"),
            "reason": "not_selected_within_top_N_after_diversity",
            "pre_diversity_rank": c.get("pre_diversity_rank"),
        })
    return selected, excluded


def selection_summary(selected: list[dict[str, Any]], excluded: list[dict[str, Any]]) -> dict[str, Any]:
    by_lane = {lane: 0 for lane in VALID_LANES}
    for c in selected:
        by_lane[c.get("lane", "generic")] = by_lane.get(c.get("lane", "generic"), 0) + 1
    return {
        "selected_count": len(selected),
        "excluded_count": len(excluded),
        "by_lane": by_lane,
        "exclusions": excluded,
    }
