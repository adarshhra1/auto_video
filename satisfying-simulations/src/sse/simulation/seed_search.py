"""Bounded reproducible seed search (Phase 3).

Every candidate uses the exact approved rules and differs only in seeded RNG.
Candidates that miss the opening window, hit a safety limit or leak are
rejected; valid candidates receive explicit weighted component scores and the
best-scoring candidate is selected (never merely the first valid seed).
Payoff has no fixed time (Adarsh, 2026-12-23): the burst happens whenever
the fill-ratio threshold is reached, early or late, and is never rejected
or scored on its timing. Legacy specs carrying payoff_seconds /
payoff_timing_impact are accepted and those fields ignored.
"""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any

from sse.simulation.engine import SwordSplitterEngine


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, value))


def _window_score(value: float | None, window: list[float]) -> float:
    if value is None:
        return 0.0
    lo, hi = float(window[0]), float(window[1])
    if value < lo or value > hi:
        return 0.0
    mid = 0.5 * (lo + hi)
    half = max(1e-6, 0.5 * (hi - lo))
    return _clamp01(1.0 - abs(value - mid) / half * 0.5)


def _quadrant_entropy(events: list[dict[str, Any]], center: tuple[float, float]) -> float:
    counts = [0, 0, 0, 0]
    total = 0
    for event in events:
        if event.get("type") != "split" or not event.get("accepted"):
            continue
        pos = event.get("position_before")
        if not pos:
            continue
        q = (1 if float(pos[0]) >= center[0] else 0) + (2 if float(pos[1]) >= center[1] else 0)
        counts[q] += 1
        total += 1
    if total == 0:
        return 0.0
    entropy = 0.0
    for c in counts:
        if c:
            p = c / total
            entropy -= p * math.log(p)
    return _clamp01(entropy / math.log(4.0))


def _direction_entropy(events: list[dict[str, Any]]) -> float:
    bins = [0] * 8
    total = 0
    for event in events:
        if event.get("type") != "split" or not event.get("accepted"):
            continue
        vel = event.get("velocity_before")
        if not vel:
            continue
        vx, vy = float(vel[0]), float(vel[1])
        if abs(vx) + abs(vy) < 1e-6:
            continue
        angle = math.atan2(vy, vx)
        idx = int((angle + math.pi) / (2.0 * math.pi) * 8) % 8
        bins[idx] += 1
        total += 1
    if total < 2:
        return 0.0
    entropy = 0.0
    for c in bins:
        if c:
            p = c / total
            entropy -= p * math.log(p)
    return _clamp01(entropy / math.log(8.0))


def evaluate_seed(spec: dict[str, Any], seed: int) -> dict[str, Any]:
    engine = SwordSplitterEngine(spec, seed=seed)
    engine.run()
    sim = spec["simulation"]
    search = sim["seed_search"]
    thresholds = search["acceptance_thresholds"]
    # Ignore legacy payoff-timing weight; renormalize the rest to 1.0.
    weights = {k: float(v) for k, v in search["scoring_weights"].items()
               if k != "payoff_timing_impact"}
    _wtotal = sum(weights.values())
    if _wtotal > 0:
        weights = {k: v / _wtotal for k, v in weights.items()}
    events = engine.event_log.events
    splits = [event for event in events if event["type"] == "split" and event.get("accepted")]
    split_times = [float(event["time_s"]) for event in splits]
    reasons: list[str] = []

    first_split = engine.first_split_time
    payoff = engine.burst_time
    peak = max([1] + [int(e.get("entity_count_after") or 0) for e in events if e["type"] in ("split", "spawn")])
    safety_events = [e for e in events if e["type"] == "safety_limit"]
    pre_payoff_safety = [
        e for e in safety_events if payoff is None or float(e["time_s"]) <= float(payoff)
    ]

    if engine.state == "invalid":
        reasons.append("pre_payoff_escape_or_invalid_state")
    if not engine.payoff_reached or payoff is None:
        reasons.append("payoff_not_reached_naturally")
    if pre_payoff_safety:
        reasons.append("safety_cap_hit_before_payoff")
    if engine.safety_violations:
        reasons.append("safety_limit_intervention")
    first_window = thresholds.get("first_split_seconds", [1.5, 3.5])
    if first_split is None or not (float(first_window[0]) <= float(first_split) <= float(first_window[1])):
        reasons.append("first_split_outside_opening_window")
    # No payoff-time window: payoff whenever fill threshold is reached.
    if thresholds.get("zero_pre_payoff_escapes") and any(
        e.get("rule_id") == "pre_payoff_escape" for e in safety_events
    ):
        reasons.append("pre_payoff_escape_or_invalid_state")

    # Component heuristics (0..1); explicit and versioned via spec weights.
    active_span = max(1e-6, (float(payoff) if payoff is not None else engine.time_s) - (float(first_split) if first_split is not None else 0.0))
    gaps = [b - a for a, b in zip(split_times, split_times[1:])]
    max_gap = max(gaps) if gaps else active_span
    dead_ratio = max_gap / active_span
    needed = math.ceil(
        float(next(r for r in sim["rules"] if r["id"] == "burst_rule")["conditions"]["fill_threshold"])
        * (float(sim["colliders"][0]["inner_radius_px"]) / float(sim["entities"][0]["radius_px"])) ** 2
    )
    center = (float(sim["colliders"][0]["center"]["x"]), float(sim["colliders"][0]["center"]["y"]))

    components = {
        "opening_clarity": _window_score(first_split, first_window),
        "split_distribution": _clamp01(1.0 - dead_ratio / 0.25),
        "progression_density": _clamp01(peak / max(1, needed)),
        "spatial_balance": _quadrant_entropy(events, center),
        "trajectory_variety": _direction_entropy(events),
    }
    for key in weights:
        components.setdefault(key, 0.0)
    total_score = 100.0 * sum(float(weights[k]) * float(components.get(k, 0.0)) for k in weights)
    min_score = float(thresholds.get("min_quality_score", 85))
    if total_score < min_score:
        reasons.append("score_below_threshold")

    unique_reasons = sorted(set(reasons))
    return {
        "seed": int(seed),
        "valid": not unique_reasons,
        "rejection_reasons": unique_reasons,
        "total_score": round(total_score, 3),
        "component_scores": {k: round(float(v), 4) for k, v in components.items()},
        "metrics": {
            "first_split_time_s": None if first_split is None else round(float(first_split), 4),
            "payoff_time_s": None if payoff is None else round(float(payoff), 4),
            "terminal_time_s": round(float(engine.time_s), 4),
            "peak_entity_count": int(peak),
            "accepted_splits": len(splits),
            "max_split_gap_s": round(float(max_gap), 4),
            "dead_section_ratio": round(float(dead_ratio), 4),
            "safety_event_count": len(safety_events),
            "pre_payoff_safety_count": len(pre_payoff_safety),
            "payoff_reached": bool(engine.payoff_reached),
            "state": engine.state,
        },
        "event_log_sha256": engine.event_log.sha256(),
        "event_count": len(events),
    }


def search_seeds(
    spec: dict[str, Any],
    *,
    seed_start: int | None = None,
    seed_end: int | None = None,
    out_dir: Path | None = None,
) -> dict[str, Any]:
    search = spec["simulation"]["seed_search"]
    start = int(search["seed_start"] if seed_start is None else seed_start)
    end = int(search["seed_end"] if seed_end is None else seed_end)
    if end < start:
        raise ValueError("seed_end must be >= seed_start")
    results = [evaluate_seed(spec, seed) for seed in range(start, end + 1)]
    valid = [r for r in results if r["valid"]]
    valid.sort(key=lambda r: (-r["total_score"], r["seed"]))
    selected = valid[0] if valid else None
    fallback = False
    if selected is None:
        # Soft fallback: only a quality-score miss may fall back --
        # never escapes, safety interventions, invalid state, or a
        # payoff that was not reached. Payoff timing is never a reason
        # (Adarsh, 2026-12-23: payoff whenever fill threshold reached).
        soft = {"score_below_threshold"}
        safe = [r for r in results
                if set(r["rejection_reasons"]) <= soft
                and r["metrics"]["payoff_reached"]
                and r["metrics"]["state"] != "invalid"
                and r["metrics"]["pre_payoff_safety_count"] == 0]
        safe.sort(key=lambda r: (-r["total_score"], r["seed"]))
        if safe:
            selected = safe[0]
            fallback = True
    summary: dict[str, Any] = {
        "seed_start": start,
        "seed_end": end,
        "candidates": len(results),
        "valid_candidates": len(valid),
        "selected": selected,
        "fallback": fallback,
        "results": results,
    }
    if out_dir is not None:
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        jsonl_path = out_dir / "seed-search.jsonl"
        with jsonl_path.open("w", encoding="utf-8") as handle:
            for result in results:
                handle.write(json.dumps(result, sort_keys=True, separators=(",", ":")) + "\n")
        spec_hash = hashlib.sha256(
            json.dumps(spec, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        selected_payload = {
            "spec_sha256": spec_hash,
            "selected_seed": None if selected is None else selected["seed"],
            "total_score": None if selected is None else selected["total_score"],
            "fallback": fallback,
            "rationale": (
                "no valid candidate passed all acceptance criteria"
                if selected is None
                else (
                    f"fallback: no candidate passed all criteria; best "
                    f"safe candidate seed {selected['seed']} "
                    f"(score {selected['total_score']}, payoff "
                    f"{selected['metrics']['payoff_time_s']}s) selected; "
                    f"only soft misses "
                    f"{selected['rejection_reasons']}; Adarsh reviews "
                    f"payoff himself"
                    if fallback else
                    f"highest weighted score ({selected['total_score']}) among "
                    f"{len(valid)} valid candidates in seeds {start}-{end}; "
                    f"first split {selected['metrics']['first_split_time_s']}s, "
                    f"payoff {selected['metrics']['payoff_time_s']}s, "
                    f"peak {selected['metrics']['peak_entity_count']}, "
                    f"zero pre-payoff safety interventions"
                )
            ),
            "candidates_evaluated": len(results),
            "valid_candidates": len(valid),
            "rejection_reasons_by_seed": {
                str(r["seed"]): r["rejection_reasons"] for r in results if not r["valid"]
            },
        }
        (out_dir / "selected-seed.json").write_text(
            json.dumps(selected_payload, indent=2) + "\n", encoding="utf-8"
        )
        summary["seed_search_path"] = str(jsonl_path)
        summary["selected_seed_path"] = str(out_dir / "selected-seed.json")
    return summary
