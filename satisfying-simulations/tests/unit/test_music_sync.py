"""Beat-sync music: envelope math, validator, engine, mix, caption credit."""
from __future__ import annotations

import math
import os
import shutil
import subprocess
import wave
from pathlib import Path

import pytest

from sse.music import (
    append_credit,
    beat_envelope,
    bpm_angular_speed,
    build_mix_command,
    choose_start_offset,
    make_music_block,
    mix_music_under_clicks,
    music_config,
    music_speed_multiplier,
    next_beat_video_time,
    quantise_to_next_beat,
    require_music_file,
)
from sse.validation.spec import validate_spec

BEATS = [0.5, 1.0, 1.5, 2.0]


def _music(**overrides) -> dict:
    block = {
        "enabled": True,
        "track_id": "ncs-sky-high",
        "title": "Sky High",
        "artist": "Elektronomia",
        "credit_text": "Music: Elektronomia - Sky High (NCS)",
        "source": "ncs",
        "file_path": "music_pool/skyhigh.mp3",
        "bpm": 129.2,
        "beat_times": list(BEATS),
        "sync_mode": "pulse",
        "pulse_strength": 0.35,
        "rotations_per_beat": 0.1,
        "song_volume": 0.4,
        "click_volume": 1.0,
        "start_offset_s": 0.0,
    }
    block.update(overrides)
    return block


# ---------------------------------------------------------------- envelope

def test_envelope_peak_at_beat_and_decay() -> None:
    assert beat_envelope(0.5, BEATS) == pytest.approx(1.0)
    assert beat_envelope(0.5 + 0.25, BEATS) == pytest.approx(math.exp(-1.0))
    assert beat_envelope(0.9, BEATS) == pytest.approx(math.exp(-0.4 / 0.25))
    assert beat_envelope(0.49, BEATS) == 0.0  # before first beat
    assert beat_envelope(1.0, []) == 0.0


def test_envelope_start_offset_shifts_beats() -> None:
    # Video t=0 maps to song start_offset: beat at song 1.0 lands at
    # video 0.75 when offset is 0.25.
    assert beat_envelope(0.75, BEATS, start_offset_s=0.25) == pytest.approx(1.0)
    assert next_beat_video_time(0.1, BEATS, start_offset_s=0.25) == pytest.approx(0.25)
    # Beat before the offset still contributes its decay tail at t=0.
    assert beat_envelope(0.0, [0.4], start_offset_s=0.5) == pytest.approx(
        math.exp(-0.1 / 0.25)
    )


def test_pulse_multiplier_above_base_at_beat() -> None:
    cfg = music_config(_music())
    assert music_speed_multiplier(cfg, 0.5, 1.45) == pytest.approx(1.35)
    assert music_speed_multiplier(cfg, 0.5, 1.45) > 1.0
    # Between beats the multiplier troughs below 1 (visible slow-down),
    # it does not merely decay back to a constant 1.0.
    assert music_speed_multiplier(cfg, 1.49, 1.45) < 1.0
    # Disabled music never changes speed.
    off = music_config(_music(enabled=False))
    assert music_speed_multiplier(off, 0.5, 1.45) == 1.0
    assert music_speed_multiplier(music_config({}), 0.5, 1.45) == 1.0


def test_bpm_mode_speed_calc() -> None:
    # 0.1 rotations/beat at 129.2 bpm = 2*pi*0.1*129.2/60 rad/s.
    assert bpm_angular_speed(129.2, 0.1) == pytest.approx(
        2 * math.pi * 0.1 * 129.2 / 60
    )
    cfg = music_config(_music(sync_mode="bpm"))
    mult = music_speed_multiplier(cfg, 0.0, 1.45)
    assert 1.45 * mult == pytest.approx(bpm_angular_speed(129.2, 0.1))
    # Sign of the spec blade speed is preserved.
    neg = music_speed_multiplier(cfg, 0.0, -1.45)
    assert -1.45 * neg == pytest.approx(-bpm_angular_speed(129.2, 0.1))


def test_splits_quantise_to_next_beat() -> None:
    assert quantise_to_next_beat(1.2, BEATS) == pytest.approx(1.5)
    assert quantise_to_next_beat(1.5, BEATS) == pytest.approx(1.5)
    assert quantise_to_next_beat(2.5, BEATS) == pytest.approx(2.5)  # no beat left
    assert quantise_to_next_beat(1.2, BEATS, start_offset_s=0.25) == pytest.approx(1.25)


# ---------------------------------------------------------------- validator

def test_validator_legacy_spec_without_music_valid(spec_factory) -> None:
    spec = spec_factory()
    assert "music" not in spec
    assert validate_spec(spec) == []
    assert music_config(spec)["enabled"] is False


def test_validator_accepts_music_block(spec_factory) -> None:
    spec = spec_factory()
    spec["music"] = _music()
    assert validate_spec(spec) == []
    # simulation.audio.music may mirror the enabled block.
    spec["simulation"]["audio"]["music"] = True
    assert validate_spec(spec) == []
    # Disabled block with partial fields is fine.
    spec["music"] = {"enabled": False}
    spec["simulation"]["audio"]["music"] = False
    assert validate_spec(spec) == []


@pytest.mark.parametrize(
    "mutate",
    [
        lambda m: m.update(sync_mode="wobble"),
        lambda m: m.update(beat_times=[1.0, 0.5]),
        lambda m: m.update(beat_times=[-0.5, 0.5]),
        lambda m: m.update(beat_times=[0.5, float("inf")]),
        lambda m: m.update(song_volume=-0.1),
        lambda m: m.update(click_volume=float("nan")),
        lambda m: m.update(file_path=""),
        lambda m: m.update(bpm=0),
        lambda m: m.update(start_offset_s=-1),
        lambda m: m.update(enabled="yes"),
        lambda m: m.update(mystery=1),
        lambda m: m.update(sync_mode="bpm", bpm=None),
        lambda m: m.update(sync_mode="pulse", beat_times=[]),
        lambda m: m.update(sync_mode="splits", beat_times=[]),
    ],
)
def test_validator_rejects_invalid_music(spec_factory, mutate) -> None:
    spec = spec_factory()
    spec["music"] = _music()
    mutate(spec["music"])
    errors = validate_spec(spec)
    assert any("music" in err for err in errors), errors


def test_validator_rejects_simulation_music_without_spec_music(spec_factory) -> None:
    spec = spec_factory()
    spec["simulation"]["audio"]["music"] = True
    assert validate_spec(spec)


# ---------------------------------------------------------------- engine

def _engine(spec):
    from sse.simulation.engine import SwordSplitterEngine

    return SwordSplitterEngine(spec)


def test_engine_pulse_speed_exceeds_base_at_beat(spec_factory) -> None:
    spec = spec_factory()
    spec["music"] = _music(beat_times=[0.0, 0.5, 1.0])
    engine = _engine(spec)
    base = engine.blade_angular_speed
    # Beat at t=0: initial blade velocity is pulsed up.
    assert engine.blade_body.angular_velocity == pytest.approx(base * 1.35)
    # Multiplier is a pure function of time (deterministic).
    assert engine._music_multiplier(0.5) == pytest.approx(1.35)
    assert engine._music_multiplier(0.5) == engine._music_multiplier(0.5)


def test_engine_bpm_mode_sets_base_speed(spec_factory) -> None:
    spec = spec_factory()
    spec["music"] = _music(sync_mode="bpm", beat_times=[])
    engine = _engine(spec)
    engine.step_substep()
    assert engine.blade_body.angular_velocity == pytest.approx(
        bpm_angular_speed(129.2, 0.1)
    )


def test_engine_splits_quantises_cooldown(spec_factory) -> None:
    spec = spec_factory()
    spec["music"] = _music(sync_mode="splits", beat_times=[0.0, 2.0, 4.0])
    engine = _engine(spec)
    assert engine._quantise_eligible(1.2) == pytest.approx(2.0)
    spec2 = spec_factory()
    engine2 = _engine(spec2)  # legacy, no music
    assert engine2._quantise_eligible(1.2) == pytest.approx(1.2)
    assert engine2._music_multiplier(0.0) == 1.0


def test_engine_music_composes_with_sine_profile(spec_factory) -> None:
    spec = spec_factory()
    blade = spec["simulation"]["sensors"][0]
    blade["speed_profile"] = {
        "type": "sine", "amplitude": 0.2, "period_s": 4.0, "phase_rad": 0.0,
    }
    spec["music"] = _music(beat_times=[1.0])
    engine = _engine(spec)
    t = 1.0  # on the beat; sine factor 1 + 0.2*sin(pi/2) = 1.2
    expected = engine.blade_angular_speed * 1.2 * 1.35
    assert engine._profile_omega(t) * engine._music_multiplier(t) == pytest.approx(expected)


# ---------------------------------------------------------------- audio mix

def test_mix_command_construction(tmp_path) -> None:
    cfg = music_config(_music(start_offset_s=2.5, song_volume=0.4, click_volume=0.9))
    cmd = build_mix_command(
        "ffmpeg", tmp_path / "clicks.wav", tmp_path / "song.mp3",
        tmp_path / "out.wav", 5.0, cfg,
    )
    joined = " ".join(cmd)
    assert "atrim=start=2.500000:end=7.500000" in joined
    assert "volume=0.400000" in joined
    assert "volume=0.900000" in joined
    assert "afade=t=in:st=0:d=0.300000" in joined
    assert "afade=t=out:st=4.200000:d=0.800000" in joined
    assert "amix=inputs=2" in joined and "alimiter" in joined
    assert "pcm_s16le" in joined
    # AAC standalone gets loudnorm + aac.
    cmd_aac = build_mix_command(
        "ffmpeg", tmp_path / "c.wav", tmp_path / "s.mp3",
        tmp_path / "out.m4a", 5.0, cfg,
    )
    joined_aac = " ".join(cmd_aac)
    assert "loudnorm=I=-14:TP=-1.5" in joined_aac and "aac" in joined_aac


def _ffmpeg() -> str | None:
    return os.environ.get("SATISFYING_FFMPEG") or shutil.which("ffmpeg")


def test_actual_mix_with_synthetic_clicks(tmp_path) -> None:
    ffmpeg = _ffmpeg()
    if not ffmpeg:
        pytest.skip("ffmpeg not available")
    # Synthetic clicks wav (48k stereo, 5s) via the real synth.
    from sse.audio.synth import synthesize_audio

    events = [{
        "type": "split", "time_s": 0.5, "accepted": True, "generation": 1,
        "position_before": [540.0, 960.0],
    }, {
        "type": "burst", "time_s": 4.0, "accepted": True, "generation": 5,
        "position_before": [540.0, 960.0],
    }]
    clicks = tmp_path / "clicks.wav"
    synthesize_audio(
        events, 5.0,
        {"sample_rate": 48000, "channels": 2, "max_simultaneous_voices": 8},
        seed=3, out_wav=clicks,
    )
    # Prefer the real VM test track when present; else a sine tone.
    skyhigh = Path.home() / "workspace/music_pipeline/testdata/skyhigh.mp3"
    if skyhigh.is_file():
        song = skyhigh
    else:
        song = tmp_path / "song.mp3"
        subprocess.run(
            [ffmpeg, "-y", "-loglevel", "error", "-f", "lavfi",
             "-i", "sine=frequency=220:duration=8", str(song)],
            check=True,
        )
    cfg = music_config(_music(start_offset_s=1.0))
    out = tmp_path / "mixed.wav"
    info = mix_music_under_clicks(clicks, song, out, 5.0, cfg, ffmpeg=ffmpeg)
    assert info["enabled"] and info["track_id"] == "ncs-sky-high"
    with wave.open(str(out), "rb") as handle:
        assert handle.getframerate() == 48000
        assert handle.getnchannels() == 2
        assert handle.getnframes() / 48000 == pytest.approx(5.0, abs=0.05)
    # Song is actually audible in the mix (non-silent between clicks).
    probe = subprocess.run(
        [ffmpeg, "-hide_banner", "-i", str(out), "-af", "volumedetect",
         "-f", "null", "-"],
        capture_output=True, text=True, check=False,
    )
    assert "mean_volume" in probe.stderr
    mean = float(probe.stderr.split("mean_volume:")[1].split("dB")[0])
    assert mean > -60.0


def test_missing_music_file_fails_clearly(tmp_path) -> None:
    spec = {"music": _music(file_path="music_pool/nope.mp3")}
    with pytest.raises(FileNotFoundError, match="music file does not exist"):
        require_music_file(spec, root=tmp_path)
    assert require_music_file({"music": {"enabled": False}}, root=tmp_path) is None
    assert require_music_file({}, root=tmp_path) is None


# ---------------------------------------------------------------- caption

def test_append_credit_idempotent_and_exact() -> None:
    caption = "A tiny story.\n\n#satisfying #simulation"
    once = append_credit(caption, _music())
    assert once == caption + "\n\nMusic: Elektronomia - Sky High (NCS)"
    assert append_credit(once, _music()) == once
    # Spec / track / string forms all work.
    assert append_credit(caption, {"music": _music()}) == once
    assert append_credit(caption, "Music: X") == caption + "\n\nMusic: X"
    # Disabled / empty credit leaves caption untouched.
    assert append_credit(caption, _music(enabled=False)) == caption
    assert append_credit(caption, _music(credit_text="")) == caption
    assert append_credit("", _music()) == "Music: Elektronomia - Sky High (NCS)"


def test_make_music_block_from_pool_track() -> None:
    track = {
        "track_id": "abc", "title": "T", "artist": "A",
        "credit_text": "Music: A - T", "source": "ncs",
        "file_path": "music_pool/abc.mp3", "bpm": 120.0,
        "beat_times": [0.5, 1.0], "status": "assigned",
    }
    block = make_music_block(track, sync_mode="bpm", start_offset_s=3.0)
    assert block["enabled"] is True
    assert block["file_path"] == "music_pool/abc.mp3"
    assert block["sync_mode"] == "bpm" and block["start_offset_s"] == 3.0
    assert "status" not in block



# ------------------------------------------------- visible pulse / offset

def test_default_pulse_peak_trough_ratio_visible() -> None:
    # Default strength 0.8: 1.8x on the beat, 0.6x in the trough.
    cfg = music_config(_music(pulse_strength=0.8, beat_times=[0.5, 5.0]))
    peak = music_speed_multiplier(cfg, 0.5, 1.45)
    trough = music_speed_multiplier(cfg, 4.99, 1.45)  # env ~ 0
    assert peak == pytest.approx(1.8)
    assert trough == pytest.approx(0.6, abs=1e-6)
    assert peak / trough >= 2.5
    # Default (no pulse_strength in block) is the strong pulse.
    block = _music(beat_times=[0.5, 5.0])
    del block["pulse_strength"]
    assert music_config(block)["pulse_strength"] == pytest.approx(0.8)
    # splits mode shares the trough+peak pulse.
    splits = music_config(_music(
        sync_mode="splits", pulse_strength=0.8, beat_times=[0.5, 5.0]))
    assert music_speed_multiplier(splits, 0.5, 1.45) == pytest.approx(1.8)
    assert music_speed_multiplier(splits, 4.99, 1.45) == pytest.approx(
        0.6, abs=1e-6)
    # No beats -> no constant trough slowing the whole video.
    empty = music_config(_music(pulse_strength=0.8, beat_times=[]))
    assert music_speed_multiplier(empty, 1.0, 1.45) == 1.0
    # Extreme strength is clamped, never stalls/reverses the blade.
    extreme = music_config(_music(pulse_strength=5.0, beat_times=[0.5, 5.0]))
    assert music_speed_multiplier(extreme, 4.99, 1.45) == pytest.approx(0.2)


def test_choose_start_offset_late_first_beat() -> None:
    # RIDE WITH ME case: first beat at 22.709 s gave zero beats in a
    # ~21 s video at offset 0; auto offset starts at the beat section.
    beats = [22.709, 23.591, 24.497, 25.379, 26.261]
    assert choose_start_offset(beats) == pytest.approx(22.609)
    # Early first beat: keep the song intro.
    assert choose_start_offset([0.093, 0.557, 0.998]) == 0.0
    assert choose_start_offset([0.906, 1.37, 1.811]) == 0.0
    assert choose_start_offset([]) == 0.0
    assert choose_start_offset(None) == 0.0


def test_make_music_block_auto_offset_never_overrides_explicit() -> None:
    track = {
        "track_id": "late", "title": "Late", "artist": "A",
        "credit_text": "Music: A - Late", "source": "ncs",
        "file_path": "music_pool/late.mp3", "bpm": 68.0,
        "beat_times": [22.709, 23.591, 24.497, 25.379],
    }
    # No offset / offset 0 from settings -> auto.
    assert make_music_block(track)["start_offset_s"] == pytest.approx(22.609)
    assert make_music_block(
        track, start_offset_s=0.0)["start_offset_s"] == pytest.approx(22.609)
    # Explicit user offset > 0 wins.
    assert make_music_block(
        track, start_offset_s=10.0)["start_offset_s"] == pytest.approx(10.0)
    # Default pulse strength on a fresh block is the visible 0.8.
    assert make_music_block(track)["pulse_strength"] == pytest.approx(0.8)


def test_spec_to_multiplier_integration_late_beat_track() -> None:
    # Spec-shaped block -> music_config -> multiplier: with the auto
    # offset the first beat lands at video t=0.1 and pulses hard,
    # instead of multiplier == 1.0 for the whole video.
    spec = {"music": _music(
        pulse_strength=0.8, start_offset_s=22.609,
        beat_times=[22.709, 23.591, 24.497, 25.379, 26.261])}
    cfg = music_config(spec)
    assert music_speed_multiplier(cfg, 0.1, 1.45) == pytest.approx(1.8)
    assert music_speed_multiplier(cfg, 0.0, 1.45) == pytest.approx(0.6)
    vals = [music_speed_multiplier(cfg, i / 100, 1.45) for i in range(2100)]
    assert max(vals) == pytest.approx(1.8, abs=0.01)
    assert min(vals) < 0.7

# ---------------------------------------------------------------- pipeline

def _fake_run(tmp_path, spec) -> Path:
    import json as _json

    run_dir = tmp_path / "run"
    (run_dir / "baked").mkdir(parents=True)
    (run_dir / "spec.json").write_text(_json.dumps(spec), encoding="utf-8")
    (run_dir / "manifest.json").write_text("{}", encoding="utf-8")
    (run_dir / "baked" / "bake.json").write_text(
        _json.dumps({"duration_seconds": 5.0, "seed": 3,
                     "loop_transition": {"seconds": 0.0}}),
        encoding="utf-8",
    )
    (run_dir / "events.jsonl").write_text(
        _json.dumps({"type": "split", "time_s": 0.5, "accepted": True,
                     "generation": 1, "position_before": [540.0, 960.0]}) + "\n",
        encoding="utf-8",
    )
    return run_dir


def test_pipeline_audio_mixes_music_and_records_manifest(spec_factory, tmp_path) -> None:
    ffmpeg = _ffmpeg()
    if not ffmpeg:
        pytest.skip("ffmpeg not available")
    import argparse
    import json as _json
    import sys

    root = Path(__file__).resolve().parents[2]
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    import pipeline

    song = tmp_path / "song.wav"
    subprocess.run(
        [ffmpeg, "-y", "-loglevel", "error", "-f", "lavfi",
         "-i", "sine=frequency=330:duration=8", "-ar", "48000", str(song)],
        check=True,
    )
    spec = spec_factory()
    spec["music"] = _music(file_path=str(song))
    run_dir = _fake_run(tmp_path, spec)
    assert pipeline.cmd_audio(argparse.Namespace(run_dir=str(run_dir))) == 0
    assert (run_dir / "audio" / "audio_master.wav").is_file()
    assert (run_dir / "audio" / "audio_clicks.wav").is_file()
    manifest = _json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["audio"]["music"]["enabled"] is True
    assert manifest["audio"]["music"]["track_id"] == "ncs-sky-high"
    assert manifest["artifacts"]["audio_clicks"] == "audio/audio_clicks.wav"


def test_pipeline_audio_missing_music_fails_before_synth(spec_factory, tmp_path) -> None:
    import argparse
    import sys

    root = Path(__file__).resolve().parents[2]
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    import pipeline

    spec = spec_factory()
    spec["music"] = _music(file_path=str(tmp_path / "missing.mp3"))
    run_dir = _fake_run(tmp_path, spec)
    with pytest.raises(FileNotFoundError, match="music file does not exist"):
        pipeline.cmd_audio(argparse.Namespace(run_dir=str(run_dir)))
    assert not (run_dir / "audio" / "audio_master.wav").exists()
