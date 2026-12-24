"""Hook text + live ball count overlay (Adarsh, 2026-12-24)."""
import copy
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from PIL import Image

from sse.bake.baker import _expected_counts_by_event
from sse.rendering.overlay import (
    HOOK_TEXT, OVERLAY_BOTTOM, apply_overlay_defaults, count_sequence, draw_overlay,
)
from sse.validation.spec import validate_spec

ROOT = Path(__file__).resolve().parents[1]
SPECS = ROOT / "batch_videos/batches/2026-12-24/specs"


def _v7(name):
    return json.loads((SPECS / f"simple-20261224-{name}-v7.json").read_text())


def test_count_sequence_exact_and_peak_frozen():
    frames = [{"entity_count": c} for c in (1, 1, 2, 3, 3, 5, 4, 2)]
    assert count_sequence(frames) == [1, 1, 2, 3, 3, 5, 5, 5]


def test_count_matches_split_events():
    events = [
        {"type": "split", "accepted": True, "step_index": 10},
        {"type": "split", "accepted": False, "step_index": 12},
        {"type": "split", "accepted": True, "step_index": 20},
    ]
    assert _expected_counts_by_event(events) == [(0, 1), (10, 2), (20, 3)]


def test_overlay_layout_bounds_and_pixels():
    spec = {}
    apply_overlay_defaults(spec)
    image = Image.new("RGB", (1080, 1920), (0, 0, 0))
    draw_overlay(image, spec, 1234)
    # White pixels exist in overlay band, none below overlay bottom.
    band = image.crop((0, 80, 1080, OVERLAY_BOTTOM))
    assert band.getextrema()[0][1] == 255
    below = image.crop((0, OVERLAY_BOTTOM, 1080, 1920))
    assert below.getextrema() == ((0, 0), (0, 0), (0, 0))
    # Question fits one line with margins.
    row = image.crop((0, 120, 1080, 200)).convert("L")
    bbox = row.getbbox()
    assert bbox is not None and bbox[0] >= 30 and bbox[2] <= 1050


def test_v7_specs_valid_with_overlay():
    for name in ("astrolabe", "spiked-ball"):
        spec = _v7(name)
        assert validate_spec(spec) == []
        assert spec["on_screen_text"] is True
        assert spec["overlay"]["hook_text"] == HOOK_TEXT
        assert spec["overlay"]["count_mode"] == "live_peak_frozen"
        assert spec["rendering"]["no_text_overlays"] is False
        assert spec["simulation"]["renderer"]["no_text_overlays"] is False
        assert "overlay" in spec["simulation"]["renderer"]["draw_order"]
        assert spec["payoff_tuning"]["payoff_pass"] is True
        assert spec["payoff_tuning"]["chosen_burst_seconds"] < 45


def test_overlay_text_tamper_rejected():
    spec = copy.deepcopy(_v7("astrolabe"))
    spec["overlay"]["hook_text"] = "How many balls?"
    assert any("hook_text" in e for e in validate_spec(spec))
    spec = copy.deepcopy(_v7("astrolabe"))
    spec["on_screen_text"] = False
    assert any("on_screen_text" in e for e in validate_spec(spec))
