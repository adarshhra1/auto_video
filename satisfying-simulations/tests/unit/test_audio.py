"""Event-driven audio mapping, alignment, cap and WAV format tests (Phase 6)."""
from __future__ import annotations

import hashlib
import json
import wave

import pytest

from sse.audio.synth import map_events_to_cues, synthesize_audio


def _event(event_type: str, time_s: float, *, accepted: bool = True, index: int = 0, x: float = 540.0) -> dict:
    return {
        "run_id": "audio-test",
        "seed": 3,
        "step_index": int(round(time_s * 480)),
        "time_s": time_s,
        "type": event_type,
        "rule_id": "split_rule" if event_type in ("split", "collision") else "burst_rule",
        "entity_id": f"e{index}",
        "generation": index % 4,
        "position_before": [x, 960.0],
        "velocity_before": [0.0, 0.0],
        "accepted": accepted,
    }


def _audio_config(**overrides) -> dict:
    config = {
        "event_driven": True,
        "music": False,
        "voiceover": False,
        "sample_rate": 48000,
        "channels": 2,
        "max_simultaneous_voices": 8,
        "sound_only_for_accepted_events": True,
    }
    config.update(overrides)
    return config


def test_cues_only_from_accepted_events() -> None:
    events = [
        _event("spawn", 0.0, index=0),
        _event("collision", 0.5, accepted=True, index=0),
        _event("split", 0.5, accepted=True, index=0),
        _event("collision", 0.6, accepted=False, index=1),
        _event("rejected_event", 0.6, accepted=False, index=1),
        _event("burst", 4.0, accepted=True, index=9),
    ]
    cues = map_events_to_cues(events, seed=3)
    split_cues = [c for c in cues if c["event_type"] == "split"]
    burst_cues = [c for c in cues if c["event_type"] == "burst"]
    assert len(split_cues) == 1
    assert split_cues[0]["time_s"] == pytest.approx(0.5)
    assert split_cues[0]["kind"] == "split_pop"
    assert all(c["derived"] is False for c in split_cues)
    # Burst is one strong sound plus restrained deterministic particle pops.
    assert sum(1 for c in burst_cues if c["kind"] == "burst") == 1
    pops = [c for c in burst_cues if c["kind"] == "particle_pop"]
    assert len(pops) == 8
    assert all(c["derived_from"] == "burst" for c in pops)
    assert all(4.05 <= c["time_s"] <= 5.05 for c in pops)
    # No cue exists for rejected/cooldown contact or non-sound events.
    assert not any(c["time_s"] == 0.6 for c in cues)
    assert not any(c["event_type"] in ("spawn", "collision", "rejected_event") for c in cues)
    # Deterministic mapping.
    assert map_events_to_cues(events, seed=3) == cues


def test_synthesize_audio_writes_48k_stereo_wav_and_event_map(tmp_path) -> None:
    events = [
        _event("split", 0.25, index=0, x=300.0),
        _event("split", 0.5, index=1, x=700.0),
        _event("collision", 0.6, accepted=False, index=2),
        _event("burst", 2.0, index=9),
    ]
    wav_a = tmp_path / "a.wav"
    map_a = tmp_path / "a.json"
    stats_a = synthesize_audio(
        events, 4.0, _audio_config(), seed=3, out_wav=wav_a, event_map_path=map_a
    )
    wav_b = tmp_path / "b.wav"
    stats_b = synthesize_audio(events, 4.0, _audio_config(), seed=3, out_wav=wav_b)
    assert stats_a["sample_rate"] == 48000
    assert stats_a["channels"] == 2
    assert stats_a["duration_seconds"] == pytest.approx(4.0)
    assert stats_a["split_cues"] == 2
    assert stats_a["burst_cues"] == 1
    assert stats_a["particle_pop_cues"] == 8
    assert stats_a["peak_linear"] <= 0.890001
    assert hashlib.sha256(wav_a.read_bytes()).hexdigest() == hashlib.sha256(wav_b.read_bytes()).hexdigest()
    with wave.open(str(wav_a), "rb") as handle:
        assert handle.getframerate() == 48000
        assert handle.getnchannels() == 2
        assert handle.getsampwidth() == 2
        assert handle.getnframes() == 4 * 48000
    event_map = json.loads(map_a.read_text(encoding="utf-8"))
    assert event_map["seed"] == 3
    assert event_map["sample_rate"] == 48000
    assert event_map["max_simultaneous_voices"] == 8
    assert len(event_map["cues"]) == stats_a["cue_count"]
    # Split cues land at the exact event times (sample-level alignment).
    split_cues = [c for c in event_map["cues"] if c["event_type"] == "split"]
    assert [c["time_s"] for c in split_cues] == [0.25, 0.5]
    assert all(c["sounded"] is True for c in split_cues)
    # Rejected events have no cue anywhere in the map.
    assert all(c["time_s"] not in (0.6,) for c in event_map["cues"])


def test_polyphony_cap_limits_simultaneous_voices(tmp_path) -> None:
    events = [_event("split", 0.5, index=i) for i in range(20)]
    wav = tmp_path / "cap.wav"
    map_path = tmp_path / "cap.json"
    stats = synthesize_audio(
        events,
        1.0,
        _audio_config(max_simultaneous_voices=6),
        seed=1,
        out_wav=wav,
        event_map_path=map_path,
    )
    assert stats["cues_sounded"] == 6
    assert stats["cues_skipped"] == 14
    cues = json.loads(map_path.read_text(encoding="utf-8"))["cues"]
    skipped = [c for c in cues if not c["sounded"]]
    assert len(skipped) == 14
    assert all(c["skip_reason"] == "voice_cap" for c in skipped)


def test_audio_config_validation() -> None:
    with pytest.raises(ValueError, match="48 kHz stereo"):
        synthesize_audio([], 1.0, _audio_config(sample_rate=44100))
    with pytest.raises(ValueError, match="max_simultaneous_voices"):
        synthesize_audio([], 1.0, _audio_config(max_simultaneous_voices=50))
