import json
import math
from pathlib import Path

from sse.gear import GearMesh
from sse.simulation.engine import SwordSplitterEngine
from sse.validation.spec import validate_spec

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / "batch_videos/batches/2026-12-23/specs/spiked-ball-arena-002.json"
CENTER = (540.0, 960.0)


def _seg_intersect(p1, p2, p3, p4):
    d = (p2[0] - p1[0]) * (p4[1] - p3[1]) - (p2[1] - p1[1]) * (p4[0] - p3[0])
    if abs(d) < 1e-12:
        return False
    t = ((p3[0] - p1[0]) * (p4[1] - p3[1])
         - (p3[1] - p1[1]) * (p4[0] - p3[0])) / d
    u = ((p3[0] - p1[0]) * (p2[1] - p1[1])
         - (p3[1] - p1[1]) * (p2[0] - p1[0])) / d
    return 0 < t < 1 and 0 < u < 1


def _poly_intersect(a, b):
    return any(_seg_intersect(a[i], a[(i + 1) % len(a)],
                              b[j], b[(j + 1) % len(b)])
               for i in range(len(a)) for j in range(len(b)))


def test_gear_mesh_math():
    gear = GearMesh(43, 12, 20, 0.92)
    assert gear.ring_pitch_radius == 430
    assert gear.ball_pitch_radius == 120
    assert gear.orbit_radius == 310
    assert gear.ring_tip_radius == 410
    assert gear.ring_root_radius == 455
    assert gear.ball_tip_radius == 140
    assert gear.ball_root_radius == 95
    assert math.isclose(gear.spin_ratio, -31 / 12)
    # Phase lock: ball gap centred outward when ring tooth centred there.
    for k in range(43):
        theta = 2 * math.pi * k / 43
        phase = 12 * (theta - gear.ball_phase(theta)) / (2 * math.pi)
        assert math.isclose(phase % 1, 0.5, abs_tol=1e-9)


def test_teeth_never_overlap_while_meshing():
    gear = GearMesh(43, 12, 20, 0.92)
    ring = [gear.ring_tooth_polygon(CENTER, i) for i in range(43)]
    for k in range(360):
        theta = 2 * math.pi * k / 360
        for j in range(12):
            ball_tooth = gear.ball_tooth_polygon(CENTER, theta, j)
            assert not any(_poly_intersect(ball_tooth, ring_tooth)
                           for ring_tooth in ring)


def test_spiked_ball_spec_valid_and_sensor_only():
    spec = json.loads(SPEC.read_text())
    assert validate_spec(spec) == []
    engine = SwordSplitterEngine(spec)
    assert len(engine.spike_shapes) == 43
    assert len(engine.mover_shapes) == 13  # core + 12 teeth
    assert all(shape.sensor for shape in engine.mover_shapes)
    assert engine.entity_count == 1
    # Gear ball centre stays on the orbit circle, phase locked.
    for _ in range(240):
        engine.step_substep()
    snap = engine.snapshot()
    mover = snap["movers"][0]
    dist = math.hypot(mover["x"] - 540, mover["y"] - 960)
    assert math.isclose(dist, 310, abs_tol=1.0)
