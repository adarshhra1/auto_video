"""Deterministic event-driven audio synthesis for satisfying simulations.

The simulation records an event log (time, kind, intensity/frequency). After the
simulation finishes we synthesize a 48 kHz stereo buffer offline with numpy, cap
simultaneous voices, write a WAV and let FFmpeg loudness-normalise and mux it.
"""
from __future__ import annotations

import math
import random
import wave
from dataclasses import dataclass
from pathlib import Path

import numpy as np

SAMPLE_RATE = 48000
MAX_SIMULTANEOUS = 8

PENTATONIC = [261.63, 293.66, 329.63, 392.00, 440.00, 523.25, 587.33, 659.25, 783.99, 880.00]


@dataclass
class AudioEvent:
    time: float
    kind: str
    intensity: float = 0.5
    frequency: float | None = None

    def to_dict(self) -> dict:
        return {
            "time": round(self.time, 4),
            "kind": self.kind,
            "intensity": round(self.intensity, 4),
            "frequency": self.frequency,
        }


def _tone(freq: float, duration: float, attack: float, decay: float, harmonics: float = 0.0) -> np.ndarray:
    n = max(1, int(duration * SAMPLE_RATE))
    t = np.arange(n, dtype=np.float64) / SAMPLE_RATE
    env = np.minimum(1.0, t / max(attack, 1e-4)) * np.exp(-t / max(decay, 1e-4))
    wave_f = np.sin(2 * math.pi * freq * t)
    if harmonics:
        wave_f += harmonics * np.sin(2 * math.pi * freq * 2.01 * t) * np.exp(-t / (decay * 0.5))
    return wave_f * env


def _voice(event: AudioEvent, rng: random.Random) -> np.ndarray:
    kind = event.kind
    inten = max(0.05, min(1.0, event.intensity))
    if kind == "pop":
        freq = event.frequency or (600.0 + 800.0 * inten)
        return _tone(freq, 0.055, 0.002, 0.018, 0.25) * (0.35 + 0.65 * inten)
    if kind == "click":
        freq = event.frequency or (1200.0 + 900.0 * inten)
        return _tone(freq, 0.03, 0.001, 0.008, 0.15) * (0.3 + 0.5 * inten)
    if kind in ("bounce", "thump"):
        freq = event.frequency or (180.0 + 260.0 * inten)
        return _tone(freq, 0.16, 0.003, 0.055, 0.2) * (0.45 + 0.55 * inten)
    if kind == "elimination":
        freq = event.frequency or 130.0
        return _tone(freq, 0.24, 0.004, 0.09, 0.35) * (0.5 + 0.5 * inten)
    if kind == "note":
        freq = event.frequency or PENTATONIC[int(rng.random() * len(PENTATONIC))]
        return _tone(freq, 0.34, 0.004, 0.16, 0.18) * (0.35 + 0.45 * inten)
    if kind == "sweep":
        dur = 0.35
        n = int(dur * SAMPLE_RATE)
        t = np.arange(n) / SAMPLE_RATE
        f0 = event.frequency or 220.0
        f1 = f0 * 3.0
        phase = 2 * math.pi * (f0 * t + (f1 - f0) * t * t / (2 * dur))
        env = np.minimum(1.0, t / 0.01) * np.exp(-t / 0.18)
        return np.sin(phase) * env * (0.3 + 0.5 * inten)
    if kind == "payoff":
        dt = 1.0 / SAMPLE_RATE
        total = 1.15
        out = np.zeros(int(total * SAMPLE_RATE))
        notes = [event.frequency or 261.63, (event.frequency or 261.63) * 1.25, (event.frequency or 261.63) * 1.5,
                 (event.frequency or 261.63) * 2.0]
        for idx, freq in enumerate(notes):
            v = _tone(freq, 0.75, 0.005, 0.32, 0.2)
            start = int(idx * 0.035 * SAMPLE_RATE)
            end = min(len(out), start + len(v))
            out[start:end] += v[: end - start] * 0.3
        burst = _tone(90.0, 0.5, 0.002, 0.16, 0.4) * 0.8
        out[: len(burst)] += burst
        return out * (0.6 + 0.4 * inten)
    if kind == "win":
        base = event.frequency or 392.0
        total = 0.95
        out = np.zeros(int(total * SAMPLE_RATE))
        for idx, ratio in enumerate((1.0, 1.25, 1.5, 2.0)):
            v = _tone(base * ratio, 0.5, 0.004, 0.22, 0.15)
            start = int(idx * 0.11 * SAMPLE_RATE)
            end = min(len(out), start + len(v))
            out[start:end] += v[: end - start] * 0.35
        return out
    # Unknown kinds stay silent rather than producing noise.
    return np.zeros(1)


def synthesize(events: list[AudioEvent], duration: float, out_wav: Path, seed: int) -> dict:
    """Synthesize the event log into a stereo 48 kHz WAV with capped voices."""
    total = int(math.ceil(duration * SAMPLE_RATE))
    left = np.zeros(total, dtype=np.float64)
    right = np.zeros(total, dtype=np.float64)
    rng = random.Random(seed)
    active: list[int] = []
    voices = 0
    skipped = 0

    for event in sorted(events, key=lambda e: (e.time, e.kind)):
        if event.time < 0 or event.time >= duration:
            continue
        start = int(event.time * SAMPLE_RATE)
        active = [end for end in active if end > start]
        if len(active) >= MAX_SIMULTANEOUS:
            skipped += 1
            continue
        voice = _voice(event, rng)
        end = min(total, start + len(voice))
        seg = voice[: end - start]
        pan = 0.5 + 0.28 * math.sin(event.time * 1.7 + event.intensity * 3.1)
        left[start:end] += seg * (1.0 - pan * 0.55)
        right[start:end] += seg * (0.45 + pan * 0.55)
        active.append(end)
        voices += 1

    stereo = np.stack([left, right], axis=1)
    peak = float(np.max(np.abs(stereo))) if stereo.size else 0.0
    if peak > 0:
        stereo = stereo / peak * 0.78
    pcm = np.int16(np.clip(stereo, -1.0, 1.0) * 32767.0)
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(pcm.tobytes())
    return {
        "events_total": len(events),
        "events_sounded": voices,
        "events_skipped_voice_cap": skipped,
        "peak_before_normalise": round(peak, 4),
    }
