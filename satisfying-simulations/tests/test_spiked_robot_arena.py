import json
from pathlib import Path

from sse.simulation.engine import SwordSplitterEngine
from sse.validation.spec import validate_spec

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / "batch_videos/batches/2026-12-23/specs/spiked-robot-arena-001.json"


def test_spiked_robot_spec_valid_and_teeth_collide():
    spec = json.loads(SPEC.read_text())
    assert validate_spec(spec) == []
    engine = SwordSplitterEngine(spec)
    assert len(engine.spike_shapes) == 112
    assert engine.blade_shape.sensor is True
    assert engine.entity_count == 1
