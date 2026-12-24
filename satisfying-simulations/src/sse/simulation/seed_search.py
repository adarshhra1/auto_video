"""Bounded reproducible seed search (Phase 3).

Every candidate uses the exact approved rules and differs only in seeded RNG.
No payoff acceptance rules (Adarsh, 2026-12-23): burst timing, hitting a
population/spawn/speed cap, and never bursting are all acceptable outcomes.
Candidates are scored only to pick the best-looking seed; the only rejection
is a genuinely invalid simulation state (e.g. non-finite coordinates or a
chamber escape). Legacy payoff fields in specs are ignored.

Exception: a spec carrying payoff_tuning metadata (auto mover-speed
tuning, sse.simulation.payoff_tuning) was tuned at one seed for a
burst window; seed selection then ranks candidates in tiers --
burst in the target window first, then burst <= max_burst_seconds,
then the rest -- with the usual score inside each tier. Still no
rejection: if no seed bursts in window, the best other seed wins.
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
    burst_time = engine.burst_time
    peak = max([1] + [int(e.get("entity_count_after") or 0) for e in events if e["type"] in ("split", "spawn")])
    safety_events = [e for e in events if e["type"] == "safety_limit"]
    if engine.state == "invalid":
        reasons.append("invalid_state")
    first_window = thresholds.get("first_split_seconds", [1.5, 3.5])

    # Component heuristics (0..1); explicit and versioned via spec weights.
    active_span = max(1e-6, (float(burst_time) if burst_time is not None else engine.time_s) - (float(first_split) if first_split is not None else 0.0))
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
    # Score only ranks candidates; it never rejects one.

    unique_reasons = sorted(set(reasons))
    return {
        "seed": int(seed),
        "valid": not unique_reasons,
        "rejection_reasons": unique_reasons,
        "total_score": round(total_score, 3),
        "component_scores": {k: round(float(v), 4) for k, v in components.items()},
        "metrics": {
            "first_split_time_s": None if first_split is None else round(float(first_split), 4),
            "burst_time_s": None if burst_time is None else round(float(burst_time), 4),
            "payoff_time_s": None if burst_time is None else round(float(burst_time), 4),
            "terminal_time_s": round(float(engine.time_s), 4),
            "peak_entity_count": int(peak),
            "accepted_splits": len(splits),
            "max_split_gap_s": round(float(max_gap), 4),
            "dead_section_ratio": round(float(dead_ratio), 4),
            "safety_event_count": len(safety_events),
            "burst_reached": bool(engine.burst_reached),
            "payoff_reached": bool(engine.burst_reached),
            "state": engine.state,
        },
        "event_log_sha256": engine.event_log.sha256(),
        "event_count": len(events),
    }


def _payoff_tier(spec: dict[str, Any], result: dict[str, Any]) -> int:
    """0 = burst in tuned window, 1 = burst <= max, 2 = other/no tuning."""
    tuning = spec.get("payoff_tuning")
    if not isinstance(tuning, dict) or tuning.get("enabled") is not True:
        return 2
    burst = result["metrics"].get("burst_time_s")
    if burst is None:
        return 2
    window = tuning.get("target_window_seconds") or [32.0, 40.0]
    if float(window[0]) <= float(burst) <= float(window[1]):
        return 0
    if float(burst) <= float(tuning.get("max_burst_seconds", 42.5)):
        return 1
    return 2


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
    # Payoff-tuned specs: burst-window tier first (see module docstring),
    # score inside the tier. Untuned specs all share tier 2 = old order.
    valid.sort(key=lambda r: (_payoff_tier(spec, r), -r["total_score"], r["seed"]))
    selected = valid[0] if valid else None
    fallback = False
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
                "every candidate ended in an invalid simulation state"
                if selected is None
                else (
                    f"highest weighted score ({selected['total_score']}) among "
                    f"{len(valid)} candidates in seeds {start}-{end}; "
                    f"first split {selected['metrics']['first_split_time_s']}s, "
                    f"burst {selected['metrics']['burst_time_s']}s, "
                    f"peak {selected['metrics']['peak_entity_count']}"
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
