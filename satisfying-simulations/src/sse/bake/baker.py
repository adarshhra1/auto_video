"""Deterministic simulation bake (Phase 4).

Reruns the selected seed from the exact saved spec, records per-render-frame
entity transforms/rotations/IDs/generations/counters and event references, writes
``baked/frames.jsonl.gz`` + ``baked/bake.json`` + ``events.jsonl`` and checks
that the bake reproduces the simulation's event timeline and counts. The frame
renderer consumes this bake only and never advances physics.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import math
from pathlib import Path
from typing import Any

from sse.events.event_log import EventLog
from sse.simulation.engine import SwordSplitterEngine

LOOP_TRANSITION_SECONDS = 0.4


class BakeError(RuntimeError):
    """Raised when a simulation cannot be baked under the contract."""


def _round(value: float, decimals: int) -> float:
    return round(float(value), decimals)


def _round_frame(snapshot: dict[str, Any], frame_index: int, decimals: int, event_range: list[int]) -> dict[str, Any]:
    entities = []
    for ent in snapshot["entities"]:
        entities.append({
            "id": ent["id"],
            "generation": int(ent["generation"]),
            "radius": _round(ent["radius"], decimals),
            "x": _round(ent["x"], decimals),
            "y": _round(ent["y"], decimals),
            "vx": _round(ent["vx"], decimals),
            "vy": _round(ent["vy"], decimals),
            "angle": _round(ent["angle"], decimals),
        })
    return {
        "frame_index": int(frame_index),
        "step_index": int(snapshot["step_index"]),
        "time_s": _round(snapshot["time_s"], decimals),
        "state": snapshot["state"],
        "entity_count": int(snapshot["entity_count"]),
        "fill_ratio": _round(snapshot["fill_ratio"], decimals),
        "blade_angle": None if snapshot["blade_angle"] is None else _round(snapshot["blade_angle"], decimals),
        "event_range": list(event_range),
        "entities": entities,
    }


def canonical_state_hash(frames: list[dict[str, Any]]) -> str:
    digest = hashlib.sha256()
    for frame in frames:
        digest.update(json.dumps(frame, sort_keys=True, separators=(",", ":")).encode("utf-8"))
        digest.update(b"\n")
    return digest.hexdigest()


def _expected_counts_by_event(events: list[dict[str, Any]]) -> list[tuple[int, int]]:
    """Return (step_index, expected_count) checkpoints after each accepted split."""
    count = 1
    checkpoints: list[tuple[int, int]] = [(0, 1)]
    for event in events:
        if event["type"] == "split" and event["accepted"] is True:
            count += 1
            checkpoints.append((int(event["step_index"]), count))
    return checkpoints


def bake_simulation(
    spec: dict[str, Any],
    *,
    seed: int | None = None,
    run_id: str | None = None,
    run_dir: Path | None = None,
) -> dict[str, Any]:
    """Run the selected seed, bake every render frame, validate and optionally write."""
    engine = SwordSplitterEngine(spec, seed=seed, run_id=run_id)
    fps = int(spec["fps"])
    precision = int(spec["simulation"]["bake"]["precision_decimals"])
    frames: list[dict[str, Any]] = []
    max_frames = int(math.ceil(float(spec["duration_seconds"]) * fps)) + fsafe_guard()

    event_cursor = 0
    frame_index = 0
    while True:
        snapshot = engine.snapshot()
        event_range = [event_cursor, len(engine.event_log.events)]
        event_cursor = len(engine.event_log.events)
        frames.append(_round_frame(snapshot, frame_index, precision, event_range))
        if engine.finished:
            break
        target_time = (frame_index + 1) / float(fps)
        engine.advance_to_time(target_time)
        frame_index += 1
        if frame_index > max_frames:
            raise BakeError("bake exceeded configured duration before reaching payoff/hold")

    if engine.state == "invalid":
        raise BakeError(f"simulation invalid during bake: {engine.invalid_reason}")
    if not engine.payoff_reached or engine.burst_time is None:
        raise BakeError("payoff was not reached naturally within duration_seconds")
    if frame_index >= max_frames:
        raise BakeError("bake never reached terminal hold")

    events = engine.event_log.events
    if len(events) != event_cursor:
        raise BakeError("event log changed after final frame snapshot")

    # Bake/simulation correspondence checks.
    checkpoints = _expected_counts_by_event(events)
    cp_index = 0
    expected_count = checkpoints[0][1]
    for frame in frames:
        while cp_index + 1 < len(checkpoints) and checkpoints[cp_index + 1][0] <= frame["step_index"]:
            cp_index += 1
            expected_count = checkpoints[cp_index][1]
        if frame["entity_count"] != expected_count:
            raise BakeError(
                f"entity count mismatch at frame {frame['frame_index']} "
                f"step {frame['step_index']}: bake {frame['entity_count']} vs events {expected_count}"
            )
        if len(frame["entities"]) != frame["entity_count"]:
            raise BakeError(f"frame {frame['frame_index']} entity list length mismatch")
    if frames[-1]["entity_count"] != engine.entity_count:
        raise BakeError("final baked count does not match final simulation count")
    if engine.safety_violations:
        raise BakeError(f"simulation hit safety limits: {engine.safety_violations[:3]}")

    state_hash = canonical_state_hash(frames)
    event_hash = engine.event_log.sha256()
    meta = {
        "bake_version": 2,
        "run_id": engine.run_id,
        "seed": engine.seed,
        "spec_sha256": hashlib.sha256(
            json.dumps(spec, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest(),
        "fps": fps,
        "frame_count": len(frames),
        "duration_seconds": round(len(frames) / float(fps), 6),
        "precision_decimals": precision,
        "state_hash": state_hash,
        "event_log_sha256": event_hash,
        "event_count": len(events),
        "first_split_time_s": engine.first_split_time,
        "payoff_time_s": engine.burst_time,
        "post_burst_hold_seconds": engine.hold_seconds,
        "peak_entity_count": max(frame["entity_count"] for frame in frames),
        "final_entity_count": frames[-1]["entity_count"],
        "safety_violations": engine.safety_violations,
        "bake_validation": {
            "entity_count_matches_events": True,
            "final_count_matches_simulation": True,
            "no_safety_violations": True,
        },
        "loop_transition": {
            "type": "fade_to_frame0",
            "seconds": LOOP_TRANSITION_SECONDS,
            "frames": int(round(LOOP_TRANSITION_SECONDS * fps)),
            "presentation_only": True,
            "after_physical_payoff_hold": True,
        },
    }
    result = {
        "meta": meta,
        "frames": frames,
        "events": events,
        "event_log": engine.event_log,
        "engine": engine,
    }
    if run_dir is not None:
        write_bake(run_dir, result)
    return result


def fsafe_guard() -> int:
    # Small headroom so an exceedance is detected instead of looping forever.
    return 2


def write_bake(run_dir: Path, result: dict[str, Any]) -> Path:
    run_dir = Path(run_dir)
    baked_dir = run_dir / "baked"
    baked_dir.mkdir(parents=True, exist_ok=True)
    events_path = run_dir / "events.jsonl"
    event_log: EventLog = result["event_log"]
    event_log.write_jsonl(events_path)
    frames_path = baked_dir / "frames.jsonl.gz"
    with gzip.open(frames_path, "wt", encoding="utf-8", compresslevel=6) as handle:
        for frame in result["frames"]:
            handle.write(json.dumps(frame, sort_keys=True, separators=(",", ":")))
            handle.write("\n")
    meta_path = baked_dir / "bake.json"
    meta_path.write_text(json.dumps(result["meta"], indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return meta_path


def load_bake(run_dir: Path) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    run_dir = Path(run_dir)
    meta = json.loads((run_dir / "baked" / "bake.json").read_text(encoding="utf-8"))
    frames: list[dict[str, Any]] = []
    with gzip.open(run_dir / "baked" / "frames.jsonl.gz", "rt", encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                frames.append(json.loads(line))
    events: list[dict[str, Any]] = []
    events_path = run_dir / "events.jsonl"
    if events_path.exists():
        with events_path.open("r", encoding="utf-8") as handle:
            for line in handle:
                if line.strip():
                    events.append(json.loads(line))
    if len(frames) != meta["frame_count"]:
        raise BakeError("baked frame count does not match bake.json metadata")
    if canonical_state_hash(frames) != meta["state_hash"]:
        raise BakeError("baked frame state hash mismatch")
    return meta, frames, events
