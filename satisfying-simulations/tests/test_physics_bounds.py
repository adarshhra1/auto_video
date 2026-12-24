"""No arbitrary physics bounds (Adarsh, 2026-12-23).

Restitution 0.55-0.92 was invented in the strict validator; the
dashboard allowed 0-1.5 and then saving failed. Sanity only now.
"""
import copy
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

import review_server  # noqa: E402
from batch_videos.variants import generate_variants  # noqa: E402
from sse.validation.spec import validate_spec  # noqa: E402

SEED = json.loads((ROOT / "specs" / "seed.json").read_text())


def test_dashboard_params_accept_wide_physics():
    for rest in (0.3, 1.1):
        spec = copy.deepcopy(SEED)
        review_server._apply_params(ROOT, spec, {
            "chamber_restitution": rest, "ball_restitution": rest,
            "ball_friction": 1.2, "gravity_y": -500,
            "sword_speed_multiplier": 0.5, "bounce_multiplier": 3.5,
            "duration_seconds": 8})
        assert validate_spec(spec) == [], rest


def test_combine_mutations_never_invalid():
    variants = generate_variants(
        copy.deepcopy(SEED), "2026-12-24", 6,
        mutation_slugs=["ball-bouncier", "ball-slippery",
                        "bounce-strong", "sword-slower"],
        combine=True)
    assert len(variants) == 6
    for variant in variants:
        assert validate_spec(variant["spec"]) == [], variant["video_id"]
