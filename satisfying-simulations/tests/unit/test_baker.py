"""Deterministic bake and bake/event correspondence tests (Phase 4, 5.4)."""
from __future__ import annotations

import gzip
import json

import pytest

from sse.bake.baker import BakeError, bake_simulation, canonical_state_hash, load_bake, write_bake
from sse.simulation.engine import SwordSplitterEngine


def _quick_spec(spec_factory) -> dict:
    """Shorter run using a tiny threshold; bake logic itself is unchanged."""
    spec = spec_factory()
    spec["simulation"]["rules"][1]["conditions"]["fill_threshold"] = 0.005
    spec["duration_seconds"] = 20.0
    spec["export"]["duration_seconds_range"] = [33, 55]
    return spec


def test_bake_is_deterministic_and_matches_events(spec_factory) -> None:
    spec = _quick_spec(spec_factory)
    a = bake_simulation(spec)
    b = bake_simulation(spec)
    assert a["meta"]["state_hash"] == b["meta"]["state_hash"]
    assert a["meta"]["event_log_sha256"] == b["meta"]["event_log_sha256"]
    assert a["meta"]["frame_count"] == b["meta"]["frame_count"]
    frames = a["frames"]
    assert frames[0]["frame_index"] == 0
    assert frames[0]["entity_count"] == 1
    assert frames[-1]["state"] == "post_burst"
    assert len(frames) == a["meta"]["frame_count"]
    assert canonical_state_hash(frames) == a["meta"]["state_hash"]

    # Frame event ranges are contiguous and cover the full event log.
    cursor = 0
    for frame in frames:
        lo, hi = frame["event_range"]
        assert lo == cursor
        assert hi >= lo
        cursor = hi
        assert len(frame["entities"]) == frame["entity_count"]
    assert cursor == len(a["events"])
    assert a["meta"]["event_count"] == len(a["events"])
    assert a["meta"]["peak_entity_count"] == max(f["entity_count"] for f in frames)

    # Entity count per frame reproduces the accepted split timeline.
    split_steps = sorted(
        int(event["step_index"])
        for event in a["events"]
        if event["type"] == "split" and event["accepted"] is True
    )
    count = 1
    split_index = 0
    for frame in frames:
        step = frame["step_index"]
        while split_index < len(split_steps) and split_steps[split_index] <= step:
            count += 1
            split_index += 1
        assert frame["entity_count"] == count
    assert split_index == len(split_steps)

    # Engine and bake use the same selected seed.
    engine = SwordSplitterEngine(spec)
    engine.run()
    assert a["meta"]["seed"] == spec["seed"]
    assert a["meta"]["event_log_sha256"] == engine.event_log.sha256()
    assert a["meta"]["payoff_time_s"] == pytest.approx(engine.burst_time)


def test_bake_and_load_roundtrip_writes_all_artifacts(spec_factory, tmp_path) -> None:
    spec = _quick_spec(spec_factory)
    result = bake_simulation(spec, run_dir=tmp_path)
    assert (tmp_path / "events.jsonl").exists()
    assert (tmp_path / "baked" / "frames.jsonl.gz").exists()
    assert (tmp_path / "baked" / "bake.json").exists()
    meta, frames, events = load_bake(tmp_path)
    assert meta["state_hash"] == result["meta"]["state_hash"]
    assert meta["frame_count"] == len(frames) == result["meta"]["frame_count"]
    assert len(events) == len(result["events"])
    with gzip.open(tmp_path / "baked" / "frames.jsonl.gz", "rt", encoding="utf-8") as handle:
        first = json.loads(handle.readline())
    assert first["frame_index"] == 0
    assert first["entities"][0]["id"] == "e0"
    assert first["entities"][0]["generation"] == 0
    # Re-writing from the same result is deterministic.
    write_bake(tmp_path, result)
    assert json.loads((tmp_path / "baked" / "bake.json").read_text())["state_hash"] == meta["state_hash"]


def test_bake_succeeds_when_burst_not_reached(spec_factory) -> None:
    # No payoff rules (2026-12-23): no burst within duration still bakes.
    spec = spec_factory()
    spec["duration_seconds"] = 3.0
    result = bake_simulation(spec)
    assert result["meta"]["burst_time_s"] is None


def test_load_bake_detects_corrupted_frames(spec_factory, tmp_path) -> None:
    spec = _quick_spec(spec_factory)
    bake_simulation(spec, run_dir=tmp_path)
    frames_path = tmp_path / "baked" / "frames.jsonl.gz"
    with gzip.open(frames_path, "rt", encoding="utf-8") as handle:
        lines = handle.readlines()
    corrupt = json.loads(lines[1])
    corrupt["entity_count"] = 999
    lines[1] = json.dumps(corrupt, sort_keys=True, separators=(",", ":")) + "\n"
    with gzip.open(frames_path, "wt", encoding="utf-8") as handle:
        handle.writelines(lines)
    with pytest.raises(BakeError, match="state hash"):
        load_bake(tmp_path)
