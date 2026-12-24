"""Beat-drop behaviour (Adarsh, 2026-12-23; 4x/70-100 rule
2026-12-24; per-beat escalation v6 2026-12-24).

Flat pre-drop speed until the drop, short smooth ramp to at
least 4x pre-drop at the drop, then speed keeps increasing a
little on every beat after the drop until burst (no beat pulse
on speed, so the instantaneous ratio never dips below 4x).
Volume exactly 70%
pre-drop, build-up ramp 70->100% approaching the drop, exactly
100% post-drop. Drop scorer rewards bass re-entry / novelty /
onset jump / build-up / downbeat.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from sse.music import (  # noqa: E402
    choose_segment, mover_section_multiplier, mover_speed_multiplier,
    music_config, score_segment_at, volume_gain_factor,
)


def _cfg(**kw):
    base = {
        "enabled": True, "sync_mode": "calm-chaos", "drop_mode": True,
        "drop_behaviour": "beat-drop", "drop_time_s": 13.0,
        "calm_multiplier": 0.65, "chaos_multiplier": 2.6,
        "post_drop_speed_multiplier": 4.0,
        "speed_ramp_s": 0.35, "buildup_s": 4.0,
        "calm_volume_factor": 0.70, "pre_drop_volume_factor": 0.70,
        "post_drop_volume_factor": 1.0,
        "chaos_volume_factor": 1.0, "volume_envelope": True,
        "pulse_strength": 0.8, "pre_drop_pulse_factor": 0.25,
        "beat_times": [i * 0.5 for i in range(80)],
        "start_offset_s": 0.0,
        # Intensity rises gradually pre-drop; speed must ignore it.
        "intensity_curve": [0.1 + 0.05 * i for i in range(30)],
        "calm_score": 0.2, "chaos_score": 0.9,
    }
    base.update(kw)
    return music_config(base)


def test_speed_flat_calm_before_drop():
    cfg = _cfg()
    vals = [mover_section_multiplier(cfg, t)
            for t in (0.0, 3.0, 8.9, 12.0, 12.99)]
    assert vals == [0.65] * len(vals)


def test_speed_jumps_at_drop_then_escalates_per_beat():
    cfg = _cfg()
    assert mover_section_multiplier(cfg, 13.0) == 0.65
    mid = mover_section_multiplier(cfg, 13.175)
    assert 0.65 < mid < 2.7
    # At drop+ramp, first post-drop beats already escalate a
    # little above the 4x chaos value; never flat afterwards.
    assert mover_section_multiplier(cfg, 13.35) >= 2.6
    assert mover_section_multiplier(cfg, 14.0) > 2.6
    samples = [mover_section_multiplier(cfg, t)
               for t in (14.0, 16.0, 20.0, 25.0, 30.0)]
    assert samples == sorted(samples)
    assert len(set(samples)) == len(samples)
    # Post/pre ratio is at least 4x and keeps growing.
    assert mover_section_multiplier(cfg, 20.0) / \
        mover_section_multiplier(cfg, 12.0) > 4.0


def test_legacy_chaos_raised_to_4x():
    # Legacy calm 0.65 / chaos 1.4 renders at chaos 2.6 (4x).
    cfg = _cfg(chaos_multiplier=1.4, calm_volume_factor=0.35)
    assert cfg["chaos_multiplier"] == 2.6
    assert cfg["calm_volume_factor"] == 0.70
    assert mover_speed_multiplier(cfg, 20.0, 0.24) > 2.6


def test_no_pulse_on_speed_in_beat_drop():
    cfg = _cfg()
    # No pulse dip: pre-drop flat; post-drop monotonic per-beat
    # escalation (base 0.5 keeps absolute speed under the cap).
    assert mover_speed_multiplier(cfg, 10.0, 0.5) == 0.65
    assert mover_speed_multiplier(cfg, 10.45, 0.5) == 0.65
    assert mover_speed_multiplier(cfg, 14.45, 0.5) > \
        mover_speed_multiplier(cfg, 14.0, 0.5) > 2.6


def test_volume_70_then_buildup_to_100_at_drop():
    cfg = _cfg()
    assert volume_gain_factor(cfg, 0.0) == 0.70
    assert volume_gain_factor(cfg, 9.0) == 0.70  # drop-buildup = 9
    samples = [volume_gain_factor(cfg, t)
               for t in (9.0, 10.0, 11.0, 12.0, 12.99, 13.0)]
    assert samples == sorted(samples)  # monotonic build-up
    assert all(0.70 <= v <= 1.0 for v in samples)
    assert abs(volume_gain_factor(cfg, 13.0) - 1.0) < 1e-9
    assert volume_gain_factor(cfg, 13.35) == 1.0
    assert volume_gain_factor(cfg, 20.0) == 1.0


def test_gradual_behaviour_keeps_old_scaling():
    cfg = _cfg(drop_behaviour="gradual")
    # Old centred ramp: already rising just before the drop.
    assert mover_section_multiplier(cfg, 12.9) > 0.65


def test_drop_scorer_rewards_bass_return():
    # Same intensity/onsets; only bass differs. Segment whose drop
    # lands where bass returns must score higher + confidence up.
    intensity = [0.3] * 20 + [0.85] * 20
    onset = [1.0] * 20 + [5.0] * 20
    bass_flat = [0.5] * 40
    bass_return = [0.05] * 20 + [0.95] * 20
    beats = [i * 0.5 for i in range(80)]
    flat = score_segment_at(intensity, 7.0, 13.0, 25.0,
                            onset_density_curve=onset,
                            beat_times=beats, bass_curve=bass_flat)
    ret = score_segment_at(intensity, 7.0, 13.0, 25.0,
                           onset_density_curve=onset,
                           beat_times=beats, bass_curve=bass_return)
    assert ret["drop_bass_jump"] > 0.8
    assert ret["segment_score"] > flat["segment_score"]
    assert ret["drop_confidence"] > flat["drop_confidence"]


def test_choose_segment_finds_bass_drop():
    intensity = [0.35] * 60
    onset = [2.0] * 60
    bass = [0.05] * 30 + [0.95] * 30  # bass returns at song t=30
    beats = [i * 0.5 for i in range(120)]
    seg = choose_segment(intensity, beat_times=beats,
                         onset_density_curve=onset, bass_curve=bass)
    assert seg is not None
    assert abs(seg["drop_song_time_s"] - 30.0) <= 1.0
    assert seg["drop_confidence"] > 0.2


def test_post_drop_absolute_speed_floor():
    # V4 regression: ratio was 4.0x but post speed 0.47-0.57
    # rad/s read as no increase. Floor is absolute, not just ratio.
    from sse.music import MIN_POST_DROP_MOVER_SPEED_RAD_PER_S
    assert MIN_POST_DROP_MOVER_SPEED_RAD_PER_S >= 1.2


def test_v5_visual_mover_phase_speed_jump():
    # Measure actual engine phase d(theta)/dt, not recorded spec
    # numbers: drop-2..drop-1 vs drop+1..drop+2 for both assets.
    import json
    from sse.simulation.engine import SwordSplitterEngine
    from sse.validation.spec import validate_spec
    root = Path(__file__).resolve().parents[1]
    specs = root / "batch_videos" / "batches" / "2026-12-24" / "specs"
    for name in ("astrolabe", "spiked-ball"):
        spec = json.loads(
            (specs / f"simple-20261224-{name}-v5.json").read_text())
        from sse.music import stamp_beat_drop_speeds
        stamp_beat_drop_speeds(spec, 0.5)
        assert validate_spec(spec) == []
        drop = float(spec["music"]["drop_time_s"])
        engine = SwordSplitterEngine(spec, seed=int(spec["seed"]))
        samples = {}
        for t in (drop - 2, drop - 1, drop + 1, drop + 2):
            engine.advance_to_time(t)
            samples[t] = engine.snapshot()["blade_angle"]
        pre = samples[drop - 1] - samples[drop - 2]
        post = samples[drop + 2] - samples[drop + 1]
        assert pre > 0
        assert post / pre >= 4.0 - 1e-6
        assert post >= 1.2


def test_v5_solid_bounce_and_packed_burst():
    import json
    from sse.simulation.engine import SwordSplitterEngine
    root = Path(__file__).resolve().parents[1]
    specs = root / "batch_videos" / "batches" / "2026-12-24" / "specs"
    for name in ("astrolabe", "spiked-ball"):
        spec = json.loads(
            (specs / f"simple-20261224-{name}-v5.json").read_text())
        split = next(r for r in spec["simulation"]["rules"]
                     if r["id"] == "split_rule")
        assert split["blade_contact_mode"] == "solid_bounce_split"
        assert split["blade_passes_through"] is False
        burst = next(r for r in spec["simulation"]["rules"]
                     if r["id"] == "burst_rule")
        assert burst["conditions"]["packed_percent_threshold"] == 100
        engine = SwordSplitterEngine(spec, seed=int(spec["seed"]))
        assert all(not s.sensor for s in engine.mover_shapes)
        engine.run(45)
        assert engine.burst_time is not None and engine.burst_time < 45
        assert engine.burst_packed_percent >= 100
        assert engine.bounce_metrics
        # Children bounce away: normal component relative to the
        # moving surface reverses to positive for every split.
        assert all(m["child_normal_rel"] > 0
                   for m in engine.bounce_metrics)
        assert sum(1 for m in engine.bounce_metrics
                   if m["incident_normal_rel"] < 0) > \
            0.8 * len(engine.bounce_metrics)


def test_v6_beat_escalation_specs():
    import json
    from sse.validation.spec import validate_spec
    root = Path(__file__).resolve().parents[1]
    specs = root / "batch_videos" / "batches" / "2026-12-24" / "specs"
    for name in ("astrolabe", "spiked-ball"):
        spec = json.loads(
            (specs / f"simple-20261224-{name}-v6.json").read_text())
        assert validate_spec(spec) == []
        music = spec["music"]
        assert music["beat_escalation_enabled"] is True
        assert music["beat_escalation_factor_per_beat"] >= 1.01
        table = music["beat_escalation_table"]
        speeds = [r["speed_rad_per_s"] for r in table]
        assert speeds == sorted(speeds)
        assert speeds[-1] > speeds[0] >= 1.2
        assert music["final_mover_speed_rad_per_s"] > \
            music["post_drop_mover_speed_rad_per_s"]
        tuning = spec["payoff_tuning"]
        assert tuning["payoff_pass"] is True
        assert 3.0 <= tuning["chosen_first_split_seconds"] <= 6.0
        assert 32.0 <= tuning["chosen_burst_seconds"] <= 40.0
        assert tuning["burst_packed_percent"] >= 100
        # Measured engine phase speed keeps increasing.
        measured = [
            tuning["measured_phase_pre_rad_per_s"],
            tuning["measured_phase_post_rad_per_s"],
            tuning["measured_phase_mid_rad_per_s"],
            tuning["measured_phase_pre_burst_rad_per_s"],
        ]
        assert measured == sorted(measured)
        assert measured[1] / measured[0] >= 4.0
