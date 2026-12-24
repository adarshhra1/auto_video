import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from sse.formation import sample_formation, SHAPES


def test_all_shapes_sample():
    for shape in SHAPES:
        cfg = {"shape": shape, "center": {"x": 540, "y": 980},
               "size_px": 330, "spacing_px": 24,
               "polygon": [[0, -1], [1, 1], [-1, 1]],
               "mask": ["#.#", ".#.", "#.#"], "text": "A",
               "source_image": "assets/themes/formation-drop-disc/"
               "meme_sources/nyan-cat-source.webp",
               "source_crop": [220, 120, 450, 330],
               "grid_columns": 24, "quantize_colors": 8}
        slots = sample_formation(cfg)
        assert len(slots) >= 3, shape
        assert all(0 <= s["generation"] < 12 for s in slots)


def test_ring_count_and_outline():
    filled = sample_formation({"shape": "ring", "size_px": 330, "spacing_px": 21})
    outline = sample_formation({"shape": "heart", "size_px": 330,
                                "spacing_px": 21, "fill": False})
    assert len(filled) > 400
    assert 20 < len(outline) < len(filled)


def test_bake_expected_counts_formation_spawn():
    from sse.bake.baker import _expected_counts_by_event
    from sse.rendering.overlay import count_sequence
    events = [{"type": "spawn", "accepted": True, "step_index": 0,
               "entity_count_before": 0, "entity_count_after": 536}]
    assert _expected_counts_by_event(events) == [(0, 536)]
    frames = [{"entity_count": c} for c in (536, 536, 536)]
    assert count_sequence(frames) == [536, 536, 536]


def test_bake_expected_counts_split_starts_one():
    from sse.bake.baker import _expected_counts_by_event
    events = [
        {"type": "spawn", "accepted": True, "step_index": 0,
         "entity_count_before": 0, "entity_count_after": 1},
        {"type": "split", "accepted": True, "step_index": 10,
         "entity_count_before": 1, "entity_count_after": 2},
        {"type": "split", "accepted": False, "step_index": 12,
         "entity_count_before": 2, "entity_count_after": 2},
    ]
    assert _expected_counts_by_event(events) == [(0, 1), (10, 2)]


def test_disc_flat_cylinder_centre_bounces_higher():
    cfg = {"shape": "disc", "center": {"x": 540, "y": 1040},
           "count": 1600, "radius_x_px": 460, "radius_y_px": 221,
           "drop_height_px": 250, "drop_gravity_y": 1200,
           "cycle_seconds": 35, "centre_launch_speed_px_per_s": 760,
           "edge_launch_speed_px_per_s": 580}
    slots = sample_formation(cfg)
    assert len(slots) == 1600
    centre = [x["bounce_height_px"] for x in slots if x["radial_fraction"] < 0.2]
    edge = [x["bounce_height_px"] for x in slots if x["radial_fraction"] >= 0.85]
    assert sum(centre) / len(centre) > 1.4 * (sum(edge) / len(edge))
    assert all(abs((x["floor_y"] - x["y"]) - 250) < 1e-6 for x in slots)


def test_lineup_percent_monotonic_and_ends_100():
    from sse.rendering.overlay import lineup_percent_sequence
    cfg = {"shape": "disc", "center": {"x": 540, "y": 1040},
           "count": 160, "radius_x_px": 460, "radius_y_px": 221,
           "drop_height_px": 250, "drop_gravity_y": 1200,
           "cycle_seconds": 35, "centre_launch_speed_px_per_s": 760,
           "edge_launch_speed_px_per_s": 580,
           "reform_error_threshold_px": 14.0}
    slots = sample_formation(cfg)
    spec = {"simulation": {"formation": cfg}}
    frames = []
    for i in range(101):
        phase = "held" if i == 0 else ("reformed" if i == 100 else "dropped")
        # Error shrinks linearly; landings accumulate linearly.
        frac = i / 100.0
        frames.append({
            "formation_phase": phase,
            "entities": [{"x": s["x"],
                          "y": s["y"] + (1 - frac) * 200.0}
                         for s in slots],
            "disc_bounce": {"landings": int(frac * 10000)},
        })
    percents = lineup_percent_sequence(frames, spec)
    assert percents[0] == 0
    assert percents[-1] == 100
    assert all(a <= b for a, b in zip(percents, percents[1:]))
    assert 40 <= percents[50] <= 60


def test_landing_notes_aggregated_pentatonic():
    from sse.audio.synth import map_events_to_cues, synthesize_audio
    events = []
    for i in range(2000):
        events.append({
            "type": "collision", "rule_id": "formation_landing",
            "accepted": True, "time_s": (i % 100) / 10.0,
            "generation": i % 12,
            "position_before": [100.0 + (i % 9) * 100.0, 1100.0],
            "velocity_before": [0.0, 700.0],
        })
    cues = map_events_to_cues(events, seed=7)
    landing = [c for c in cues if c["kind"] == "landing_note"]
    # 100 buckets x at most 3 bands, far below 2000 raw landings.
    assert 0 < len(landing) <= 300
    assert all(c["gain"] <= 0.42 for c in landing)
    assert all(-0.65 <= c["pan"] <= 0.65 for c in landing)
    stats = synthesize_audio(
        events, 11.0,
        {"sample_rate": 48000, "channels": 2,
         "max_simultaneous_voices": 10, "landing_notes": True},
        seed=7)
    assert stats["landing_cues"] > 0
    assert stats["peak_linear"] <= 0.89


def test_formation_v3_spec_music_off_percent():
    import json
    from sse.validation.spec import validate_spec
    root = Path(__file__).resolve().parents[1]
    spec = json.loads((root / "batch_videos/batches/2026-12-24/specs/"
                       "formation-20261224-cylinder-drop-v3.json").read_text())
    assert validate_spec(spec) == []
    assert spec["music"]["enabled"] is False
    assert "credit_text" not in spec["music"]
    assert spec["overlay"]["count_mode"] == "lineup_percent"
    assert spec["simulation"]["audio"]["landing_notes"] is True
    assert spec["simulation"]["audio"]["music"] is False


def test_formation_v4_spec_question_only_higher_drop():
    import json
    from PIL import Image
    from sse.rendering.overlay import draw_overlay, overlay_value_sequence
    from sse.validation.spec import validate_spec
    root = Path(__file__).resolve().parents[1]
    spec = json.loads((root / "batch_videos/batches/2026-12-24/specs/"
                       "formation-20261224-cylinder-drop-v4.json").read_text())
    assert validate_spec(spec) == []
    assert spec["simulation"]["formation"]["drop_height_px"] == 500
    assert spec["overlay"]["hook_text"] == "Will they line up again?"
    assert spec["overlay"]["count_mode"] == "question_only"
    assert spec["music"]["enabled"] is False
    assert spec["simulation"]["audio"]["music"] is False
    assert spec["simulation"]["audio"]["landing_notes"] is True
    assert overlay_value_sequence([{"entity_count": 1600}], spec) == [0]
    image = Image.new("RGB", (1080, 1920), (0, 0, 0))
    draw_overlay(image, spec, 1600)
    # Question pixels near top; nothing drawn where count/% used to sit.
    assert image.crop((0, 120, 1080, 200)).getbbox() is not None
    assert image.crop((0, 210, 1080, 420)).getbbox() is None


def test_meme_nyan_cat_image_formation_spec():
    import json
    from sse.validation.spec import validate_spec
    root = Path(__file__).resolve().parents[1]
    spec = json.loads((root / "batch_videos/batches/2026-12-24/specs/"
                       "formation-20261224-meme-nyan-cat-v1.json").read_text())
    assert validate_spec(spec) == []
    slots = sample_formation(spec["simulation"]["formation"])
    assert 1500 <= len(slots) <= 1700
    assert all(slot.get("color", "").startswith("#") for slot in slots)
    centre = [x["bounce_height_px"] for x in slots
              if x["radial_fraction"] < 0.2]
    edge = [x["bounce_height_px"] for x in slots
            if x["radial_fraction"] >= 0.85]
    assert sum(centre) / len(centre) > sum(edge) / len(edge)
    assert spec["overlay"]["hook_text"] == "Will they line up again?"
    assert spec["overlay"]["count_mode"] == "question_only"
    assert spec["music"]["enabled"] is False
    assert spec["simulation"]["audio"]["landing_notes"] is True
