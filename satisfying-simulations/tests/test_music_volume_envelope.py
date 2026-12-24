"""Music volume envelope + generalised mover coupling (2026-12-23).

Gain: exactly 70% pre-drop -> 100% post-drop of song_volume following intensity +
the drop, clicks unaffected. Mover: the same calm->chaos + beat
multiplier drives sword/blade, hammer, press, plunger and rotor.
"""
import json
import math
import os
import shutil
import struct
import subprocess
import sys
import wave
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import music_integration as music_int  # noqa: E402
import review_server  # noqa: E402
from sse.mechanics import MOVER_CONTRACTS, mover_contract  # noqa: E402
from sse.music import (  # noqa: E402
    build_mix_command,
    make_music_block,
    mix_music_under_clicks,
    mover_speed_multiplier,
    music_config,
    volume_envelope_active,
    volume_envelope_expression,
    volume_gain_curve,
    volume_gain_factor,
)
from sse.validation.spec import validate_spec  # noqa: E402
from test_music_dashboard import _music_root  # noqa: E402
from test_review_server import Server, _post  # noqa: E402

BEATS = [i * 0.5 for i in range(80)]


def _cfg(**overrides):
    block = {
        "enabled": True, "track_id": "ncs:x", "file_path": "music_pool/x.mp3",
        "bpm": 120.0, "beat_times": list(BEATS), "sync_mode": "calm-chaos",
        "song_volume": 0.4, "click_volume": 1.0, "start_offset_s": 0.0,
        "intensity_curve": [0.2] * 13 + [0.85] * 30,
        "drop_mode": True, "drop_time_s": 13.0,
        "calm_score": 0.2, "chaos_score": 0.85,
    }
    block.update(overrides)
    return music_config(block)


# ---------------------------------------------------------------- gain curve

def test_gain_calm_below_chaos_and_smooth():
    cfg = _cfg()
    assert cfg["volume_envelope"] is True
    assert cfg["calm_volume_factor"] == 0.70
    assert cfg["chaos_volume_factor"] == 1.0
    assert volume_gain_factor(cfg, 2.0) == pytest.approx(0.70, abs=0.02)
    assert volume_gain_factor(cfg, 20.0) == pytest.approx(1.0, abs=0.02)
    assert volume_gain_factor(cfg, 2.0) < volume_gain_factor(cfg, 20.0)
    # No abrupt steps anywhere (0.05 s sampling).
    values = [volume_gain_factor(cfg, i * 0.05) for i in range(481)]
    assert max(abs(b - a) for a, b in zip(values, values[1:])) < 0.05
    # Monotonic across the drop ramp.
    ramp = [volume_gain_factor(cfg, 12.0 + i * 0.25) for i in range(9)]
    assert ramp == sorted(ramp)
    curve = volume_gain_curve(cfg, 24.0)
    assert curve[0][0] == 0.0 and curve[-1][0] == 24.0
    assert curve[0][1] < curve[-1][1]


def test_gain_custom_factors_and_off_and_no_segment():
    # Legacy/custom factors are pinned to exactly 70%/100%.
    cfg = _cfg(calm_volume_factor=0.5, chaos_volume_factor=1.2)
    assert volume_gain_factor(cfg, 2.0) == pytest.approx(0.70, abs=0.03)
    assert volume_gain_factor(cfg, 20.0) == pytest.approx(1.0, abs=0.03)
    off = _cfg(volume_envelope=False)
    assert not volume_envelope_active(off)
    assert volume_gain_factor(off, 2.0) == 1.0
    assert volume_envelope_expression(off, 24.0) is None
    # Legacy / pulse-only spec without a segment: flat gain.
    legacy = _cfg(sync_mode="pulse", drop_time_s=None, intensity_curve=[],
                  calm_score=None, chaos_score=None)
    assert not volume_envelope_active(legacy)
    assert volume_gain_factor(legacy, 2.0) == 1.0
    # Drop mode explicitly off wins even in calm-chaos mode.
    assert not volume_envelope_active(_cfg(drop_mode=False))


def test_make_music_block_defaults_envelope_on():
    block = make_music_block({
        "track_id": "ncs:x", "file_path": "music_pool/x.mp3",
        "bpm": 120.0, "beat_times": BEATS,
        "intensity_curve": [0.15] * 40 + [0.85] * 80})
    assert block["volume_envelope"] is True
    assert block["calm_volume_factor"] == 0.70
    assert block["chaos_volume_factor"] == 1.0
    assert block["drop_time_s"] is not None
    assert volume_envelope_active(block)


def test_mix_command_envelope_expression_and_flat_legacy(tmp_path):
    cfg = _cfg()
    cmd = build_mix_command("ffmpeg", tmp_path / "c.wav",
                            tmp_path / "s.mp3", tmp_path / "o.wav",
                            24.0, cfg)
    joined = " ".join(cmd)
    assert "eval=frame" in joined and "asetnsamples=n=512" in joined
    assert "afade=t=in:st=0:d=0.300000" in joined
    assert "alimiter" in joined
    # Clicks keep their flat volume.
    assert "volume=1.000000[clicks]" in joined
    flat = build_mix_command(
        "ffmpeg", tmp_path / "c.wav", tmp_path / "s.mp3",
        tmp_path / "o.wav", 24.0, _cfg(volume_envelope=False))
    assert "volume=0.400000" in " ".join(flat)
    assert "eval=frame" not in " ".join(flat)


# ---------------------------------------------------------------- audio RMS

def _ffmpeg():
    return os.environ.get("SATISFYING_FFMPEG") or shutil.which("ffmpeg")


def _write_wav(path, samples, rate=48000):
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(2)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        frames = b"".join(
            struct.pack("<hh", int(max(-1.0, min(1.0, v)) * 32767),
                        int(max(-1.0, min(1.0, v)) * 32767))
            for v in samples)
        handle.writeframes(frames)


def _rms_window(path, start_s, end_s, rate=48000):
    with wave.open(str(path), "rb") as handle:
        handle.setpos(int(start_s * rate))
        raw = handle.readframes(int((end_s - start_s) * rate))
    values = struct.unpack(f"<{len(raw) // 2}h", raw)
    return math.sqrt(sum(v * v for v in values) / max(1, len(values)))


def test_synthetic_audio_rms_calm_vs_chaos(tmp_path):
    ffmpeg = _ffmpeg()
    if not ffmpeg:
        pytest.skip("ffmpeg not available")
    rate = 48000
    # Constant-amplitude song, silent clicks: only the envelope
    # can change the level between calm and chaos windows.
    song = [0.5 * math.sin(2 * math.pi * 220 * i / rate)
            for i in range(rate * 24)]
    _write_wav(tmp_path / "song.wav", song)
    _write_wav(tmp_path / "clicks.wav", [0.0] * (rate * 24))
    out = tmp_path / "mixed.wav"
    info = mix_music_under_clicks(tmp_path / "clicks.wav",
                                  tmp_path / "song.wav", out, 24.0,
                                  _cfg(), ffmpeg=ffmpeg)
    assert info["volume_envelope_active"] is True
    calm_rms = _rms_window(out, 4.0, 8.0)
    chaos_rms = _rms_window(out, 17.0, 21.0)
    # 0.70 -> 1.0 factor amplitude (limiter ceiling 0.89 is not
    # hit: chaos peak = 0.5 * 0.4 = 0.2).
    assert chaos_rms / calm_rms == pytest.approx(1.0 / 0.70, rel=0.15)
    # Clicks unaffected: silent song + constant clicks stay level.
    _write_wav(tmp_path / "silent.wav", [0.0] * (rate * 24))
    clicks = [0.3 * math.sin(2 * math.pi * 880 * i / rate)
              for i in range(rate * 24)]
    _write_wav(tmp_path / "clicks2.wav", clicks)
    out2 = tmp_path / "mixed2.wav"
    mix_music_under_clicks(tmp_path / "clicks2.wav",
                           tmp_path / "silent.wav", out2, 24.0,
                           _cfg(), ffmpeg=ffmpeg)
    ratio = _rms_window(out2, 17.0, 21.0) / _rms_window(out2, 4.0, 8.0)
    assert ratio == pytest.approx(1.0, rel=0.05)


# ---------------------------------------------------------------- spec compat

def test_validator_accepts_envelope_and_legacy(spec_factory):
    spec = spec_factory()
    assert validate_spec(spec) == []  # legacy, no music block
    spec["music"] = {
        "enabled": True, "track_id": "ncs:x", "title": "T",
        "artist": "A", "credit_text": "Music: A - T", "source": "ncs",
        "file_path": "music_pool/x.mp3", "bpm": 120.0,
        "beat_times": [0.5, 1.0], "sync_mode": "calm-chaos",
        "volume_envelope": True, "calm_volume_factor": 0.70,
        "chaos_volume_factor": 1.0, "drop_time_s": 13.0,
        "pre_drop_volume_factor": 0.70,
        "post_drop_volume_factor": 1.0,
        "calm_multiplier": 0.65, "chaos_multiplier": 2.6,
        "post_drop_speed_multiplier": 4.0,
    }
    from sse.music import stamp_beat_drop_speeds
    blade = next(x for x in spec["simulation"]["sensors"]
                 if x.get("id") == "blade")
    stamp_beat_drop_speeds(
        spec, blade["angular_speed_rad_per_s"])
    assert validate_spec(spec) == []
    # <4x post-drop speed fails validation when music/drop present.
    bad_ratio = json.loads(json.dumps(spec))
    bad_ratio["music"]["chaos_multiplier"] = 1.4
    assert any(">= 4.0" in e for e in validate_spec(bad_ratio))
    for mutate in (
            lambda m: m.update(volume_envelope="yes"),
            lambda m: m.update(calm_volume_factor=-0.1),
            lambda m: m.update(chaos_volume_factor=float("inf"))):
        bad = json.loads(json.dumps(spec))
        mutate(bad["music"])
        assert any("music" in e for e in validate_spec(bad))


# ---------------------------------------------------------------- mover coupling

def test_mover_multiplier_frequency_bpm_and_pulse():
    cfg = _cfg()
    calm = mover_speed_multiplier(cfg, 2.45, 0.7, speed_kind="frequency")
    chaos = mover_speed_multiplier(cfg, 20.0, 0.7, speed_kind="frequency")
    assert calm < 1.0 < chaos
    # Same multiplier as the radial mover (one coupling for all).
    assert calm == pytest.approx(
        mover_speed_multiplier(cfg, 2.45, 1.45, speed_kind="angular"))
    bpm = _cfg(sync_mode="bpm", drop_time_s=None, drop_mode=False)
    # 0.1 cycles/beat at 120 bpm = 0.2 Hz; base 0.7 Hz.
    mult = mover_speed_multiplier(bpm, 0.0, 0.7, speed_kind="frequency")
    assert 0.7 * mult == pytest.approx(0.2)
    assert set(MOVER_CONTRACTS) == {
        "radial_sweep", "bottom_hammer", "side_press",
        "spring_plunger", "orbit_cutter", "gear_ball"}
    assert mover_contract("bottom_hammer").label == "hammer"
    assert mover_contract("orbit_cutter").speed_field == "frequency_hz"


def _engine(spec):
    from sse.simulation.engine import SwordSplitterEngine
    return SwordSplitterEngine(spec)


@pytest.mark.parametrize("kind,frequency,stroke", [
    ("bottom_hammer", 0.7, 160.0),
    ("side_press", 0.6, 450.0),
    ("spring_plunger", 0.6, 240.0),
    ("orbit_cutter", 0.55, 180.0),
])
def test_engine_frequency_mover_speeds_up_in_chaos(
        spec_factory, kind, frequency, stroke):
    def build(music):
        spec = spec_factory()
        spec["simulation"]["mover"] = {
            "kind": kind, "frequency_hz": frequency,
            "base_frequency_hz": frequency, "stroke_px": stroke}
        if music:
            spec["music"] = {
                "enabled": True, "track_id": "ncs:x",
                "file_path": "music_pool/x.mp3", "bpm": 120.0,
                "beat_times": list(BEATS), "sync_mode": "calm-chaos",
                "intensity_curve": [0.85] * 60, "drop_mode": True,
                "drop_time_s": 0.0, "calm_score": 0.2,
                "chaos_score": 0.85}
        return _engine(spec)

    off = build(False)
    on = build(True)
    assert on._mover_music_multiplier(2.0) > 1.2
    assert off._mover_music_multiplier(2.0) == 1.0
    for _ in range(240):  # 1 s of fixed steps
        off.step_substep()
        on.step_substep()
    # Phase advanced further with music (chaos section + pulse).
    assert on._mover_phase_integral_s > off._mover_phase_integral_s + 0.1
    assert off._mover_phase_integral_s == pytest.approx(1.0, abs=0.01)


def test_engine_hammer_calm_slower_than_chaos(spec_factory):
    spec = spec_factory()
    spec["simulation"]["mover"] = {
        "kind": "bottom_hammer", "frequency_hz": 0.7,
        "base_frequency_hz": 0.7, "stroke_px": 160.0}
    spec["music"] = {
        "enabled": True, "track_id": "ncs:x",
        "file_path": "music_pool/x.mp3", "bpm": 120.0,
        "beat_times": list(BEATS), "sync_mode": "calm-chaos",
        "intensity_curve": [0.2] * 13 + [0.85] * 30,
        "drop_mode": True, "drop_time_s": 13.0,
        "calm_score": 0.2, "chaos_score": 0.85}
    engine = _engine(spec)
    assert engine._mover_music_multiplier(2.45) < 1.0
    assert engine._mover_music_multiplier(20.0) > 1.2


# ---------------------------------------------------------------- dashboard

def test_dashboard_settings_envelope_roundtrip(tmp_path):
    root = _music_root(tmp_path, 1)
    with Server(root) as srv:
        status, _, body = _post(srv, "/api/music/settings", {
            "music_volume_envelope": False,
            "music_calm_volume_factor": 0.5,
            "music_chaos_volume_factor": 1.1})
        assert status == 200, body
        saved = json.loads(body)["settings"]
        assert saved["music_volume_envelope"] is False
        # Pinned to exactly 70% pre / 100% post (2026-12-24).
        assert saved["music_calm_volume_factor"] == 0.70
        assert saved["music_chaos_volume_factor"] == 1.0
        status, _, _ = _post(srv, "/api/music/settings", {
            "music_calm_volume_factor": -1})
        assert status == 400
    settings = music_int.load_music_settings(root)
    assert settings["music_volume_envelope"] is False


def test_dashboard_new_assignment_and_drawer_controls(tmp_path):
    root = _music_root(tmp_path, 2)
    with Server(root) as srv:
        status, _, body = _post(srv, "/api/create-jsons", {
            "count": 1, "seed_name": "delta", "date": "2026-12-24"})
        assert status == 200, body
        created = json.loads(body)["created"][0]
        name = created["name"]
        assert created["music"]["volume_envelope"] is True
        assert created["music"]["calm_volume_factor"] == 0.70
        assert created["music"]["chaos_volume_factor"] == 1.0
        status, _, body = srv.request("GET", "/")
        assert status == 200
        page = body.decode()
    # Settings + drawer controls, mover labels, curve overlay.
    for needle in ("set-music-volume-envelope", "set-music-calm-vol",
                   "set-music-chaos-vol", "Calm mover x",
                   "Chaos mover x", "music-volume-envelope",
                   "music-calm-vol", "music-chaos-vol",
                   "volume 70% pre-drop", "intensity · - - volume"):
        assert needle in page, needle
    assert "Calm sword x" not in page
    # Drawer save persists envelope settings and marks stale path.
    result = review_server.record_music_toggle(root, name, {
        "enabled": True, "volume_envelope": False,
        "calm_volume_factor": 0.5, "chaos_volume_factor": 1.1})
    assert result["music"]["volume_envelope"] is False
    assert result["music"]["calm_volume_factor"] == 0.70


def test_refresh_stamps_envelope_on_segmented_legacy(tmp_path):
    root = _music_root(tmp_path, 1)
    with Server(root) as srv:
        status, _, body = _post(srv, "/api/create-jsons", {
            "count": 1, "seed_name": "delta", "date": "2026-12-24"})
        assert status == 200, body
        name = json.loads(body)["created"][0]["name"]
    manifest = json.loads((root / "batch_videos/batches/2026-12-24"
                           / "manifest.json").read_text())
    spec_path = Path(manifest["variants"][0]["spec_path"])
    spec = json.loads(spec_path.read_text())
    for key in ("volume_envelope", "calm_volume_factor",
                "chaos_volume_factor"):
        spec["music"].pop(key, None)
    spec_path.write_text(json.dumps(spec, indent=2))
    result = review_server.refresh_music_segments(root)
    assert result["updated"] == [name], result
    spec = json.loads(spec_path.read_text())
    assert spec["music"]["volume_envelope"] is True
    assert spec["music"]["calm_volume_factor"] == 0.70
    # Second run: already stamped, skipped. Explicit off respected.
    result = review_server.refresh_music_segments(root)
    assert result["updated"] == [] and name in result["skipped"]
    spec["music"]["volume_envelope"] = False
    spec_path.write_text(json.dumps(spec, indent=2))
    result = review_server.refresh_music_segments(root)
    assert result["updated"] == []
