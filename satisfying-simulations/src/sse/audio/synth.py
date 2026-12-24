"""Deterministic event-driven audio synthesis (Phase 6).

Only accepted simulation events make sound:

* one short clean click/pop per accepted ``split`` event (bounded pentatonic
  pitch mapped from contact position and generation),
* one distinct, stronger layered burst sound per ``burst`` event plus a few
  restrained deterministic particle pops,
* formation ``formation_landing`` collisions aggregated per 100 ms and
  radial band into soft pentatonic landing notes (pitch by band, gain by
  impact velocity and landing count, pan by x) so the bounce pattern
  itself is the rhythm when no song is used,
* no voiceover, no sound for rejected contacts. Background music
  (spec.music) is mixed under these clicks afterwards by sse.music
  via pipeline cmd_audio; this synth stays clicks-only.

Output is a 48 kHz stereo 16-bit WAV plus an audio event map so timing can be
audited against the baked event log. Simultaneous voices are capped by the
spec (6-10).
"""
from __future__ import annotations

import json
import math
import random
import wave
from pathlib import Path
from typing import Any

import numpy as np

PENTATONIC_HZ = [
    261.63, 293.66, 329.63, 392.00, 440.00,
    523.25, 587.33, 659.25, 783.99, 880.00,
    1046.50, 1174.66, 1318.51, 1567.98, 1760.00,
]


def _split_frequency(event: dict[str, Any]) -> float:
    pos = event.get("position_before") or [540.0, 960.0]
    x = float(pos[0])
    y = float(pos[1])
    generation = int(event.get("generation") or 0)
    n = len(PENTATONIC_HZ)
    # Stable, bounded, musically coherent mapping: position picks the octave
    # region, generation adds a small bounded shift.
    note = int((x / 1080.0) * (n * 0.6) + (y / 1920.0) * (n * 0.25)) + (generation % 3)
    return PENTATONIC_HZ[max(0, min(n - 1, note))]


def _landing_frequency(event: dict[str, Any]) -> float:
    """Radial band -> pentatonic pitch (centre higher, edge lower)."""
    generation = int(event.get("generation") or 0)
    band = max(0, min(11, generation))
    note = len(PENTATONIC_HZ) - 1 - band
    return PENTATONIC_HZ[max(0, min(len(PENTATONIC_HZ) - 1, note))]


def _landing_cues(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Aggregate floor landings into audible notes, not 54k clicks.

    Group by 100 ms bucket + radial band (generation), keep the three
    strongest bands per bucket. Gain follows impact velocity and how
    many balls landed together; pan follows mean x. Deterministic.
    """
    groups: dict[tuple[int, int], dict[str, Any]] = {}
    for index, event in enumerate(events):
        if event.get("accepted") is not True:
            continue
        if event.get("type") != "collision" or \
                event.get("rule_id") != "formation_landing":
            continue
        t = float(event["time_s"])
        bucket = int(t * 10)
        band = max(0, min(11, int(event.get("generation") or 0)))
        pos = event.get("position_before") or [540.0, 960.0]
        vel = event.get("velocity_before") or [0.0, 0.0]
        impact = abs(float(vel[1])) if len(vel) > 1 else 0.0
        group = groups.setdefault((bucket, band), {
            "bucket": bucket, "band": band, "count": 0,
            "time_sum": 0.0, "x_sum": 0.0, "impact_max": 0.0,
            "first_index": index, "event": event})
        group["count"] += 1
        group["time_sum"] += t
        group["x_sum"] += float(pos[0])
        group["impact_max"] = max(group["impact_max"], impact)
    by_bucket: dict[int, list[dict[str, Any]]] = {}
    for group in groups.values():
        by_bucket.setdefault(group["bucket"], []).append(group)
    cues: list[dict[str, Any]] = []
    for bucket in sorted(by_bucket):
        ranked = sorted(
            by_bucket[bucket],
            key=lambda g: (-(g["count"] * max(1.0, g["impact_max"])),
                           g["band"]))[:3]
        for group in sorted(ranked, key=lambda g: g["band"]):
            count = int(group["count"])
            impact = float(group["impact_max"])
            velocity_gain = max(0.35, min(1.0, impact / 760.0))
            count_gain = min(1.0, 0.45 + 0.18 * math.log1p(count))
            gain = round(0.42 * velocity_gain * count_gain, 4)
            mean_x = group["x_sum"] / max(1, count)
            pan = max(-0.65, min(0.65, (mean_x / 1080.0 - 0.5) * 1.3))
            cues.append({
                "event_index": int(group["first_index"]),
                "event_type": "collision",
                "time_s": round(group["time_sum"] / max(1, count), 6),
                "kind": "landing_note",
                "frequency_hz": round(_landing_frequency(group["event"]), 3),
                "duration_s": 0.24,
                "gain": gain,
                "pan": round(pan, 3),
                "derived": False,
                "landing_count": count,
                "radial_band": int(group["band"]),
                "impact_speed_px_per_s": round(impact, 1),
            })
    return cues


def map_events_to_cues(
    events: list[dict[str, Any]],
    *,
    seed: int,
    particle_pops: int = 8,
    landing_notes: bool = True,
) -> list[dict[str, Any]]:
    cues: list[dict[str, Any]] = []
    burst_cues: list[dict[str, Any]] = []
    for index, event in enumerate(events):
        if event.get("accepted") is not True:
            continue
        etype = event.get("type")
        t = float(event["time_s"])
        if etype == "split":
            freq = _split_frequency(event)
            pos = event.get("position_before") or [540.0, 960.0]
            pan = max(-0.6, min(0.6, (float(pos[0]) / 1080.0 - 0.5) * 1.2))
            cues.append({
                "event_index": index,
                "event_type": "split",
                "time_s": round(t, 6),
                "kind": "split_pop",
                "frequency_hz": round(freq, 3),
                "duration_s": 0.065,
                "gain": 0.55,
                "pan": round(pan, 3),
                "derived": False,
            })
        elif etype == "burst":
            burst_cues.append({
                "event_index": index,
                "event_type": "burst",
                "time_s": round(t, 6),
                "kind": "burst",
                "frequency_hz": 130.81,
                "duration_s": 1.45,
                "gain": 1.0,
                "pan": 0.0,
                "derived": False,
            })
            rng = random.Random(seed * 1009 + index)
            pop_times = sorted(rng.uniform(0.05, 1.05) for _ in range(particle_pops))
            for pop_i, dt in enumerate(pop_times):
                freq = PENTATONIC_HZ[rng.randrange(8, len(PENTATONIC_HZ))]
                burst_cues.append({
                    "event_index": index,
                    "event_type": "burst",
                    "time_s": round(t + dt, 6),
                    "kind": "particle_pop",
                    "frequency_hz": round(freq, 3),
                    "duration_s": 0.04,
                    "gain": 0.22,
                    "pan": round(rng.uniform(-0.45, 0.45), 3),
                    "derived": True,
                    "derived_from": "burst",
                })
    landing_cues = _landing_cues(events) if landing_notes else []
    all_cues = cues + burst_cues + landing_cues
    all_cues.sort(key=lambda cue: (cue["time_s"], 0 if cue["event_type"] == "burst" else 1, cue["event_index"]))
    return all_cues


def _envelope(n: int, sample_rate: int, attack: float, release: float) -> np.ndarray:
    env = np.ones(n, dtype=np.float64)
    a = min(n, max(1, int(round(attack * sample_rate))))
    r = min(n, max(1, int(round(release * sample_rate))))
    env[:a] *= np.linspace(0.0, 1.0, a, endpoint=False)
    env[n - r:] *= np.linspace(1.0, 0.0, r, endpoint=False)
    return env


def _half_sine_envelope(n: int) -> np.ndarray:
    return np.sin(np.linspace(0.0, math.pi, n, dtype=np.float64)) ** 0.7


def _render_split_pop(freq: float, duration: float, gain: float, sample_rate: int) -> np.ndarray:
    n = max(1, int(round(duration * sample_rate)))
    t = np.arange(n, dtype=np.float64) / sample_rate
    env = np.minimum(1.0, t / 0.002) * np.exp(-t / 0.016)
    env *= _half_sine_envelope(n)
    body = np.sin(2.0 * math.pi * freq * t)
    overtone = 0.22 * np.sin(2.0 * math.pi * freq * 2.01 * t) * np.exp(-t / 0.008)
    return (body + overtone) * env * gain


def _render_particle_pop(freq: float, duration: float, gain: float, sample_rate: int) -> np.ndarray:
    n = max(1, int(round(duration * sample_rate)))
    t = np.arange(n, dtype=np.float64) / sample_rate
    env = np.minimum(1.0, t / 0.001) * np.exp(-t / 0.009)
    env *= _half_sine_envelope(n)
    return np.sin(2.0 * math.pi * freq * t) * env * gain


def _render_landing_note(freq: float, duration: float, gain: float,
                         sample_rate: int) -> np.ndarray:
    """Soft bell-like landing note with a gentle decay."""
    n = max(1, int(round(duration * sample_rate)))
    t = np.arange(n, dtype=np.float64) / sample_rate
    env = np.minimum(1.0, t / 0.002) * np.exp(-t / 0.07)
    body = (np.sin(2.0 * math.pi * freq * t)
            + 0.35 * np.sin(2.0 * math.pi * freq * 2.0 * t)
            * np.exp(-t / 0.035)
            + 0.12 * np.sin(2.0 * math.pi * freq * 3.01 * t)
            * np.exp(-t / 0.018))
    return body * env * gain


def _render_burst(base_freq: float, duration: float, gain: float, sample_rate: int, seed: int) -> np.ndarray:
    n = max(1, int(round(duration * sample_rate)))
    t = np.arange(n, dtype=np.float64) / sample_rate
    out = np.zeros(n, dtype=np.float64)
    # Strong decaying chord.
    for ratio, amp, decay in ((1.0, 0.55, 0.45), (1.5, 0.32, 0.32), (2.0, 0.26, 0.25), (3.0, 0.12, 0.18)):
        out += amp * np.sin(2.0 * math.pi * base_freq * ratio * t) * np.exp(-t / decay)
    # Low thump via pitch drop.
    inst_f = 95.0 * np.exp(-t / 0.18) + 42.0
    phase = 2.0 * math.pi * np.cumsum(inst_f) / sample_rate
    out += 0.65 * np.sin(phase) * np.exp(-t / 0.22)
    # Restrained deterministic noise burst.
    rng = np.random.default_rng(seed + 7919)
    noise = rng.standard_normal(n)
    smooth = np.convolve(noise, np.ones(24) / 24.0, mode="same")
    out += 0.45 * smooth * np.exp(-t / 0.12)
    out *= _envelope(n, sample_rate, 0.003, 0.25)
    return out * gain


def synthesize_audio(
    events: list[dict[str, Any]],
    duration_seconds: float,
    config: dict[str, Any],
    *,
    seed: int = 0,
    out_wav: Path | None = None,
    event_map_path: Path | None = None,
) -> dict[str, Any]:
    """Render accepted events to a stereo 48 kHz WAV and an audited cue map."""
    sample_rate = int(config.get("sample_rate", 48000))
    channels = int(config.get("channels", 2))
    if sample_rate != 48000 or channels != 2:
        raise ValueError("audio config must be 48 kHz stereo")
    max_voices = int(config.get("max_simultaneous_voices", 8))
    if not (6 <= max_voices <= 10):
        raise ValueError("max_simultaneous_voices must be 6-10")
    total_samples = max(1, int(round(float(duration_seconds) * sample_rate)))
    mix = np.zeros((total_samples, 2), dtype=np.float64)
    cues = map_events_to_cues(
        events, seed=seed,
        landing_notes=config.get("landing_notes") is not False)

    # Apply the polyphony cap in chronological order: reserve burst/particle
    # cues first at equal times, skip split cues when saturated.
    active: list[int] = []  # end sample indices of active voices
    sounded: list[dict[str, Any]] = []
    skipped = 0
    for cue in cues:
        start_s = float(cue["time_s"])
        start = int(round(start_s * sample_rate))
        if start < 0 or start >= total_samples:
            cue = dict(cue, sounded=False, skip_reason="outside_video_duration")
            sounded.append(cue)
            skipped += 1
            continue
        active = [end for end in active if end > start]
        if len(active) >= max_voices:
            cue = dict(cue, sounded=False, skip_reason="voice_cap")
            sounded.append(cue)
            skipped += 1
            continue
        kind = cue["kind"]
        if kind == "split_pop":
            mono = _render_split_pop(cue["frequency_hz"], cue["duration_s"], cue["gain"], sample_rate)
        elif kind == "landing_note":
            mono = _render_landing_note(cue["frequency_hz"], cue["duration_s"], cue["gain"], sample_rate)
        elif kind == "particle_pop":
            mono = _render_particle_pop(cue["frequency_hz"], cue["duration_s"], cue["gain"], sample_rate)
        elif kind == "burst":
            mono = _render_burst(cue["frequency_hz"], cue["duration_s"], cue["gain"], sample_rate, seed + cue["event_index"])
        else:
            cue = dict(cue, sounded=False, skip_reason="unknown_kind")
            sounded.append(cue)
            skipped += 1
            continue
        end = min(total_samples, start + len(mono))
        if end <= start:
            cue = dict(cue, sounded=False, skip_reason="outside_video_duration")
            sounded.append(cue)
            skipped += 1
            continue
        mono = mono[: end - start]
        pan = float(cue.get("pan", 0.0))
        left = math.sqrt((1.0 - pan) / 2.0)
        right = math.sqrt((1.0 + pan) / 2.0)
        mix[start:end, 0] += mono * left * math.sqrt(2.0)
        mix[start:end, 1] += mono * right * math.sqrt(2.0)
        active.append(end)
        sounded.append(dict(cue, sounded=True, skip_reason=None))

    peak = float(np.max(np.abs(mix))) if mix.size else 0.0
    if peak > 0.89:
        mix *= 0.89 / peak

    pcm = np.round(mix * 32767.0).astype("<i2")
    if out_wav is not None:
        out_wav = Path(out_wav)
        out_wav.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(out_wav), "wb") as handle:
            handle.setnchannels(2)
            handle.setsampwidth(2)
            handle.setframerate(sample_rate)
            handle.writeframes(pcm.tobytes())
    if event_map_path is not None:
        event_map_path = Path(event_map_path)
        event_map_path.parent.mkdir(parents=True, exist_ok=True)
        event_map_path.write_text(
            json.dumps({
                "seed": seed,
                "sample_rate": sample_rate,
                "channels": channels,
                "max_simultaneous_voices": max_voices,
                "voice_cap": max_voices,
                "cues": sounded,
            }, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
    return {
        "sample_rate": sample_rate,
        "channels": channels,
        "duration_seconds": round(total_samples / float(sample_rate), 6),
        "peak_linear": round(float(np.max(np.abs(mix))) if mix.size else 0.0, 6),
        "cue_count": len(sounded),
        "cues_sounded": sum(1 for cue in sounded if cue["sounded"]),
        "cues_skipped": skipped,
        "split_cues": sum(
            1 for cue in sounded if cue["kind"] == "split_pop" and cue["sounded"]
        ),
        "burst_cues": sum(
            1 for cue in sounded if cue["kind"] == "burst" and cue["sounded"]
        ),
        "particle_pop_cues": sum(
            1 for cue in sounded if cue["kind"] == "particle_pop" and cue["sounded"]
        ),
        "landing_cues": sum(
            1 for cue in sounded if cue["kind"] == "landing_note" and cue["sounded"]
        ),
        "landing_events_aggregated": sum(
            int(cue.get("landing_count") or 0) for cue in sounded
            if cue["kind"] == "landing_note" and cue["sounded"]
        ),
        "out_wav": None if out_wav is None else str(out_wav),
        "event_map_path": None if event_map_path is None else str(event_map_path),
    }
