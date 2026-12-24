"""Structured event-log schema and JSONL tests (Section 3.3)."""
from __future__ import annotations

import json

import pytest

from sse.events.event_log import EVENT_FIELDS, EventLog


def test_event_log_fields_jsonl_and_hash(tmp_path) -> None:
    log = EventLog("run-test", 7)
    log.add(
        "spawn",
        step_index=0,
        time_s=0.0,
        rule_id="initial_spawn",
        entity_id="e0",
        generation=0,
        position_before=(540, 960),
        velocity_before=(0, 0),
        position_after=(540, 960),
        velocity_after=(0, 0),
        accepted=True,
        entity_count_before=0,
        entity_count_after=1,
        fill_ratio_before=0.0,
        fill_ratio_after=0.001,
    )
    log.add(
        "collision",
        step_index=12,
        time_s=0.05,
        rule_id="split_rule",
        entity_id="e0",
        generation=0,
        contacting_object_id="blade",
        cooldown_result="eligible",
        accepted=False,
        entity_count_before=1,
        entity_count_after=1,
        fill_ratio_before=0.001,
        fill_ratio_after=0.001,
    )
    assert len(log.events) == 2
    for event in log.events:
        assert tuple(event.keys()) == EVENT_FIELDS
        assert event["run_id"] == "run-test"
        assert event["seed"] == 7
        assert event["position_before"] == [540.0, 960.0] or event["position_before"] is None
    first_hash = log.sha256()
    assert len(first_hash) == 64
    path = log.write_jsonl(tmp_path / "events.jsonl")
    lines = path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 2
    parsed = [json.loads(line) for line in lines]
    assert parsed[0]["type"] == "spawn"
    assert parsed[1]["cooldown_result"] == "eligible"
    # Identical sequences hash identically; a changed event changes the hash.
    other = EventLog("run-test", 7)
    for event in log.events:
        other.events.append(dict(event))
    assert other.sha256() == first_hash
    other.events[1]["accepted"] = True
    assert other.sha256() != first_hash


def test_event_log_rejects_unknown_event_type() -> None:
    log = EventLog("run-test", 1)
    with pytest.raises(ValueError, match="unknown event type"):
        log.add("made_up", step_index=0, time_s=0.0)


def test_event_log_supports_all_required_event_types() -> None:
    log = EventLog("run-test", 1)
    required = [
        "spawn", "split", "collision", "elimination", "state_transition",
        "burst_trigger", "payoff_trigger", "burst", "reset", "safety_limit", "rejected_event",
    ]
    for index, event_type in enumerate(required):
        log.add(event_type, step_index=index, time_s=index * 0.01, accepted=True)
    assert log.types_present() == set(required) - {"payoff_trigger"}  # legacy name normalized
