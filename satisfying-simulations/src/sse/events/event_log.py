"""Structured event log required by Section 3.3 of the runbook."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

REQUIRED_EVENT_TYPES = {
    "spawn", "split", "collision", "elimination", "state_transition",
    "burst_trigger", "payoff_trigger", "burst", "reset", "safety_limit", "rejected_event",
}

EVENT_FIELDS = (
    "run_id", "seed", "step_index", "time_s", "type", "rule_id", "entity_id",
    "generation", "position_before", "velocity_before", "position_after",
    "velocity_after", "contacting_object_id", "cooldown_result", "accepted",
    "entity_count_before", "entity_count_after", "fill_ratio_before",
    "fill_ratio_after", "result_entity_ids",
)


def _round_vec(value: Any, decimals: int = 4) -> list[float] | None:
    if value is None:
        return None
    return [round(float(value[0]), decimals), round(float(value[1]), decimals)]


class EventLog:
    """Collects canonical event dictionaries and writes JSONL + hashes."""

    def __init__(self, run_id: str, seed: int) -> None:
        self.run_id = str(run_id)
        self.seed = int(seed)
        self.events: list[dict[str, Any]] = []

    def add(
        self,
        event_type: str,
        *,
        step_index: int,
        time_s: float,
        rule_id: str | None = None,
        entity_id: str | None = None,
        generation: int | None = None,
        position_before: Any = None,
        velocity_before: Any = None,
        position_after: Any = None,
        velocity_after: Any = None,
        contacting_object_id: str | None = None,
        cooldown_result: str | None = None,
        accepted: bool | None = None,
        entity_count_before: int | None = None,
        entity_count_after: int | None = None,
        fill_ratio_before: float | None = None,
        fill_ratio_after: float | None = None,
        result_entity_ids: list[str] | None = None,
    ) -> dict[str, Any]:
        # Canonical name is burst_trigger; payoff_trigger is the legacy
        # name in existing run event logs and is normalized on write.
        if event_type == "payoff_trigger":
            event_type = "burst_trigger"
        if event_type not in REQUIRED_EVENT_TYPES:
            raise ValueError(f"unknown event type {event_type!r}")
        event = {
            "run_id": self.run_id,
            "seed": self.seed,
            "step_index": int(step_index),
            "time_s": round(float(time_s), 6),
            "type": event_type,
            "rule_id": rule_id,
            "entity_id": entity_id,
            "generation": generation,
            "position_before": _round_vec(position_before),
            "velocity_before": _round_vec(velocity_before),
            "position_after": _round_vec(position_after),
            "velocity_after": _round_vec(velocity_after),
            "contacting_object_id": contacting_object_id,
            "cooldown_result": cooldown_result,
            "accepted": accepted,
            "entity_count_before": entity_count_before,
            "entity_count_after": entity_count_after,
            "fill_ratio_before": (
                None if fill_ratio_before is None else round(float(fill_ratio_before), 6)
            ),
            "fill_ratio_after": (
                None if fill_ratio_after is None else round(float(fill_ratio_after), 6)
            ),
            "result_entity_ids": result_entity_ids,
        }
        self.events.append(event)
        return event

    def types_present(self) -> set[str]:
        return {event["type"] for event in self.events}

    def canonical_bytes(self) -> bytes:
        return b"\n".join(
            json.dumps(event, sort_keys=True, separators=(",", ":")).encode("utf-8")
            for event in self.events
        )

    def sha256(self) -> str:
        return hashlib.sha256(self.canonical_bytes()).hexdigest()

    def write_jsonl(self, path: Path) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as handle:
            for event in self.events:
                handle.write(json.dumps(event, sort_keys=True, separators=(",", ":")))
                handle.write("\n")
        return path
