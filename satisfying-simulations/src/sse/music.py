"""Beat-synced background music for satisfying-simulation videos.

Canonical import path for the runner/dashboard/next agent (``src`` is on
``sys.path`` in ``pipeline.py`` / ``build_video.py`` / batch runner)::

    from sse.music import append_credit, make_music_block, music_config

Spec contract — optional top-level ``spec.music`` block (legacy specs
without it are valid and mean music disabled)::

    {
      "enabled": true,
      "track_id": "...", "title": "...", "artist": "...",
      "credit_text": "Music: ... (exact text for the caption)",
      "source": "ncs", "file_path": "music_pool/<file>.mp3",
      "bpm": 129.2, "beat_times": [0.42, 0.89, ...],   // song-time seconds
      "sync_mode": "calm-chaos" | "pulse" | "bpm" | "splits",
      "pulse_strength": 0.8, "rotations_per_beat": 0.1,
      "song_volume": 0.4, "click_volume": 1.0,
      // Music volume envelope (Adarsh, 2026-12-24), default on:
      // exactly 70% before the drop, 100% after it (fractions of
      // song_volume); build-up may ramp 0.70 -> 1.00 approaching
      // the drop, reaching 1.00 at the drop, never below 0.70
      // before it and never above 1.00 after it.
      "volume_envelope": true, "calm_volume_factor": 0.70,
      "chaos_volume_factor": 1.0,
      "pre_drop_volume_factor": 0.70,
      "post_drop_volume_factor": 1.0,
      "start_offset_s": 0.0,
      // Calm -> chaos segment (Adarsh, 2026-12-23):
      "intensity_curve": [0.12, 0.18, ...],  // per-second, 0..1, song-time
      "onset_density_curve": [1, 2, ...],    // onset peaks per second
      "drop_mode": true, "calm_multiplier": 0.65,
      // Beat-drop speed (Adarsh, 2026-12-24): post-drop mover
      // speed is at least 4x the actual pre-drop speed.
      "chaos_multiplier": 2.6, "drop_time_s": 13.5,  // video-time
      "post_drop_speed_multiplier": 4.0,
      "pre_drop_mover_speed_rad_per_s": 0.156,
      "post_drop_mover_speed_rad_per_s": 0.624,
      "post_drop_speed_ratio": 4.0,
      "drop_target_min_s": 11.0, "drop_target_max_s": 16.0,
      "calm_score": 0.21, "chaos_score": 0.78,
      "intensity_ratio": 3.7, "segment_score": 4.2, "segment_rank": 0
    }

``file_path`` is relative to the satisfying-simulations root (the music
pool stores ``music_pool/<file>``) or absolute. Beat times are in
song-time; video ``t=0`` maps to ``start_offset_s`` in the song, so a
beat at song-time ``b`` lands at video-time ``b - start_offset_s``.

Sync math (deterministic, pure function of video time ``t``; composed
multiplicatively with whatever mover speed the spec/theme defines —
the radial sword/blade profile (constant/sine/multi_sine/pulse/chirp/
ramp/gravity_rotor) or a frequency mover (bottom hammer, side press,
spring plunger, orbiting cutter/rotor; see ``sse.mechanics``). The
same calm->chaos + beat-pulse multiplier drives every mover kind:
radial movers scale angular velocity, frequency movers integrate
phase at ``frequency_hz * multiplier`` so their stroke/orbit speed
rises and falls with the music instead of running at a fixed rate):

* envelope: ``env(t) = exp(-(t + start_offset_s - b) / tau)`` where
  ``b`` is the latest beat ``<= t + start_offset_s`` and ``tau = 0.25`` s;
  ``env = 0`` before the first beat. Peak 1.0 exactly on a beat.
* ``pulse`` (default, ``pulse_strength = 0.8``):
  ``omega(t) = omega_profile(t) * max(0.2, 1 + pulse_strength * (1.5*env(t) - 0.5))``.
  The trough matters as much as the peak: at the default strength the
  mover runs at 1.8x on a beat and slows to 0.6x between beats
  (peak/trough ratio 3), so the sync is visible instead of a subtle
  speed-up on an otherwise near-constant profile. The old formula
  (``1 + 0.35*env``, tau 0.18) only ever reached 1.35x and never
  slowed below 1.0x, which read as no sync at all.
* ``start_offset_s``: ``make_music_block`` auto-chooses it via
  ``choose_start_offset`` when no explicit offset > 0 is given, so a
  track whose first beat lands late (e.g. 22.7 s in) starts at its
  beat section instead of giving the whole video zero beats. An
  explicit ``start_offset_s > 0`` is never overridden. Audio trim and
  the beat envelope both use the same offset, so they stay aligned.
* Calm -> chaos segment (``drop_mode``, default on): when the track
  carries a per-second ``intensity_curve`` (music_pool analysis:
  RMS + spectral flux + bass, robust-normalised 0..1), assignment
  scores every candidate offset (1 s steps + beat-aligned) x drop
  time in ``[drop_target_min_s, drop_target_max_s]`` (default
  11-16 s into the video) over a ~25 s window (the real video
  duration when known, clamped 20-45 s). Low mean intensity/onset
  density before the drop, high after it, a sharp rise across the
  drop and a high chaos/calm ratio score well; silence/dead intro,
  an already-high start, a weak chaos section and a fading tail are
  penalised (see ``score_segments``). The winning offset becomes
  ``start_offset_s`` (snapped <=0.5 s so the drop lands on a beat),
  and ``drop_time_s``/``calm_score``/``chaos_score``/
  ``intensity_ratio``/``segment_score`` are recorded in the spec.
  Mover coupling (beat-drop, Adarsh 2026-12-24): flat actual
  pre-drop speed ``base * calm_multiplier`` (default 0.65x base)
  until the drop, then a smoothstep ramp over ``speed_ramp_s``
  (default 0.5 s) starting at the drop to post-drop speed, then per-beat escalation
  ``base * chaos_multiplier`` (default 2.6x base), which must be
  at least 4x the actual pre-drop speed
  (``post_drop_speed_multiplier`` >= 4.0, recorded
  pre/post speeds + ratio in the spec; validator fails < 4 when
  music/drop is present). No beat pulse or intensity scaling is
  applied to mover speed in beat-drop mode, otherwise the
  instantaneous post/pre ratio could dip below 4x between beats.
  Legacy specs without a curve/drop keep the old pulse-only math;
  ``gradual`` behaviour keeps the old centred-ramp + intensity
  scaling but must still record a >= 4x chaos/calm ratio.
* ``bpm``: base speed is replaced so the mover does
  ``rotations_per_beat`` revolutions (radial) or cycles (frequency
  movers) per beat: ``|omega_base| = 2*pi*rotations_per_beat*bpm/60``
  rad/s (sign of the spec blade speed preserved), or
  ``frequency_hz = rotations_per_beat*bpm/60`` for hammer/press/
  plunger/orbit movers. The multiplier is target/base, so profile
  shapes scale around the bpm base.
* ``splits``: pulse speed as above, plus split-cooldown release is
  quantised up to the next beat: an entity that would become eligible
  at video-time ``t`` instead becomes eligible at the first beat
  ``>= t`` (never earlier; unchanged if no later beat exists).

Audio: the song is trimmed to ``[start_offset_s, start_offset_s+duration]``
(the chosen calm->chaos segment), padded with silence if the track
ends early, faded in 0.3 s at the very start only (the drop itself is
never faded) / out 0.8 s, scaled by ``song_volume`` and mixed under
the event clicks (scaled by ``click_volume``) with an ``alimiter``
ceiling. Volume envelope (``volume_envelope``, default on, active
when a calm->chaos segment/drop is chosen): the song gain is
``song_volume * factor(t)`` where ``factor`` interpolates
``pre_drop_volume_factor`` (exactly 0.70) ->
``post_drop_volume_factor`` (exactly 1.0) in beat-drop mode:
flat 0.70 until the build-up window, smoothstep ramp
0.70 -> 1.00 over ``buildup_s`` approaching the drop (reaching
1.00 exactly at the drop), flat 1.00 after it; never below 0.70
before the drop, never above 1.00 after it. ``calm_volume_factor``
/ ``chaos_volume_factor`` are kept in sync as aliases (0.70 / 1.0).
Gradual mode keeps the old intensity-blended interpolation.
Clicks are unaffected. Without a
segment (or with the envelope off) the song gain is the flat
``song_volume`` exactly as before. The gain curve is baked into an
ffmpeg ``volume`` expression (piecewise-linear, 0.25 s samples,
``eval=frame``) in ``build_mix_command``. In the pipeline this
produces ``audio/audio_master.wav``; the existing exporter then applies
two-pass loudnorm (-14 LUFS) and encodes AAC. Standalone mixes to
``.m4a``/``.aac`` get single-pass loudnorm + AAC directly.

A missing music file is a hard error raised before seed search / bake /
render (see ``require_music_file``), never a silent clicks-only fallback.
"""
from __future__ import annotations

import bisect
import math
import subprocess
from pathlib import Path
from typing import Any

SYNC_MODES = ("calm-chaos", "pulse", "bpm", "splits")
ENVELOPE_TAU_S = 0.25
DEFAULT_PULSE_STRENGTH = 0.8
MIN_SPEED_MULTIPLIER = 0.2
MAX_SPEED_MULTIPLIER = 2.8
DEFAULT_CALM_MULTIPLIER = 0.65
# Post-drop speed >= 4x actual pre-drop speed (2026-12-24):
# default chaos = calm * 4 = 2.6.
DEFAULT_POST_DROP_SPEED_MULTIPLIER = 4.0
MIN_POST_DROP_SPEED_MULTIPLIER = 4.0
DEFAULT_CHAOS_MULTIPLIER = 2.6
# Absolute post-drop angular-speed floor (2026-12-24 v5): a 4x
# ratio alone is not enough -- v4 post speeds 0.47-0.57 rad/s
# (27-33 deg/s, 11-13 s/revolution) read as "not increasing" on
# screen. Angular movers (sword/gear orbit) must reach at least
# this post-drop speed so the jump is plainly visible; pre-drop
# is then >= 0.30 rad/s at exactly 4x. Validator + payoff tuning
# enforce it; retune cooldown/ball speed for payoff, never by
# slowing the mover below the floor.
MIN_POST_DROP_MOVER_SPEED_RAD_PER_S = 1.2
# Per-beat escalation after the drop (Adarsh, 2026-12-24 v6):
# speed does not stay at the 4x drop value. Every beat after the
# drop multiplies mover speed by a small factor (default 1.02,
# smooth-ramped over 0.18 s), monotonic until burst. 1.02/beat
# compounds to roughly 2.3-2.9x the drop speed by a 32-40 s
# burst at 120-140 BPM -- plainly increasing second to second
# without the mover blurring/tunnelling. Absolute safety cap
# 5.0 rad/s; engine adaptive micro-substeps keep surface
# displacement <= half a ball radius per physics step.
DEFAULT_BEAT_ESCALATION_FACTOR_PER_BEAT = 1.02
MIN_BEAT_ESCALATION_FACTOR_PER_BEAT = 1.01
DEFAULT_BEAT_ESCALATION_RAMP_S = 0.18
MAX_MOVER_SPEED_RAD_PER_S = 5.0
# Ball-speed escalation after the drop (Adarsh, 2026-12-24 v9):
# balls themselves keep getting faster, not only the mover.
# Every beat after the drop multiplies every ball velocity by
# 1.02 (smooth-ramped, capped cumulative factor), on top of the
# dramatic split-bounce boost. Before the drop factor is exactly
# 1.0 (calm slow start). Legacy specs opt in explicitly via
# ball_speed_escalation_enabled so v7/v8 reproduce unchanged;
# mechanics/dashboard defaults stamp it on for new specs.
DEFAULT_BALL_SPEED_ESCALATION_FACTOR_PER_BEAT = 1.025
MIN_BALL_SPEED_ESCALATION_FACTOR_PER_BEAT = 1.015
DEFAULT_BALL_SPEED_ESCALATION_RAMP_S = 0.18
DEFAULT_BALL_SPEED_ESCALATION_MAX_FACTOR = 3.25
# Music volume envelope: fractions of song_volume, calm -> chaos.
DEFAULT_VOLUME_ENVELOPE = True
DEFAULT_CALM_VOLUME_FACTOR = 0.70
DEFAULT_CHAOS_VOLUME_FACTOR = 1.0
VOLUME_RAMP_S = 1.0
VOLUME_CURVE_STEP_S = 0.25
DEFAULT_DROP_TARGET_MIN_S = 11.0
DEFAULT_DROP_TARGET_MAX_S = 16.0
DEFAULT_SEGMENT_WINDOW_S = 25.0
DROP_RAMP_S = 1.0
# Beat-drop behaviour (Adarsh, 2026-12-23; speed/volume rules
# tightened 2026-12-24): speed does NOT track beats/sec or
# intensity. Mover stays flat at calm_multiplier until the drop,
# then ramps over speed_ramp_s to chaos_multiplier >= 4x calm.
# Volume is exactly 70% before the drop (build-up ramp 70->100%
# approaching the drop) and exactly 100% after it.
DROP_BEHAVIOURS = ("beat-drop", "gradual")
DEFAULT_DROP_BEHAVIOUR = "beat-drop"
DEFAULT_BUILDUP_S = 4.0
DEFAULT_PRE_DROP_VOLUME_FACTOR = 0.70
DEFAULT_POST_DROP_VOLUME_FACTOR = 1.0
DEFAULT_SPEED_RAMP_S = 0.5
DEFAULT_PRE_DROP_PULSE_FACTOR = 0.25
FADE_IN_S = 0.3
FADE_OUT_S = 0.8
LIMITER_CEILING = 0.89

MUSIC_DEFAULTS: dict[str, Any] = {
    "enabled": False,
    "track_id": "",
    "title": "",
    "artist": "",
    "credit_text": "",
    "source": "",
    "file_path": "",
    "bpm": None,
    "beat_times": [],
    "sync_mode": "calm-chaos",
    "pulse_strength": DEFAULT_PULSE_STRENGTH,
    "rotations_per_beat": 0.1,
    "song_volume": 0.4,
    "click_volume": 1.0,
    "volume_envelope": DEFAULT_VOLUME_ENVELOPE,
    "calm_volume_factor": DEFAULT_CALM_VOLUME_FACTOR,
    "chaos_volume_factor": DEFAULT_CHAOS_VOLUME_FACTOR,
    "start_offset_s": 0.0,
    "intensity_curve": [],
    "onset_density_curve": [],
    "bass_curve": [],
    "drop_behaviour": DEFAULT_DROP_BEHAVIOUR,
    "buildup_s": DEFAULT_BUILDUP_S,
    "pre_drop_volume_factor": DEFAULT_PRE_DROP_VOLUME_FACTOR,
    "post_drop_volume_factor": DEFAULT_POST_DROP_VOLUME_FACTOR,
    "post_drop_speed_multiplier": DEFAULT_POST_DROP_SPEED_MULTIPLIER,
    "pre_drop_mover_speed_rad_per_s": None,
    "post_drop_mover_speed_rad_per_s": None,
    "post_drop_speed_ratio": None,
    "beat_escalation_enabled": True,
    "beat_escalation_factor_per_beat":
        DEFAULT_BEAT_ESCALATION_FACTOR_PER_BEAT,
    "beat_escalation_ramp_s": DEFAULT_BEAT_ESCALATION_RAMP_S,
    "beat_escalation_max_mover_speed_rad_per_s":
        MAX_MOVER_SPEED_RAD_PER_S,
    "beat_escalation_beat_times_video_s": [],
    "beat_escalation_table": [],
    "ball_speed_escalation_enabled": False,
    "ball_speed_escalation_factor_per_beat":
        DEFAULT_BALL_SPEED_ESCALATION_FACTOR_PER_BEAT,
    "ball_speed_escalation_ramp_s":
        DEFAULT_BALL_SPEED_ESCALATION_RAMP_S,
    "ball_speed_escalation_max_factor":
        DEFAULT_BALL_SPEED_ESCALATION_MAX_FACTOR,
    "final_ball_speed_factor": None,
    "final_mover_speed_rad_per_s": None,
    "final_speed_ratio_vs_pre_drop": None,
    "final_speed_ratio_vs_drop": None,
    "speed_ramp_s": DEFAULT_SPEED_RAMP_S,
    "pre_drop_pulse_factor": DEFAULT_PRE_DROP_PULSE_FACTOR,
    "drop_mode": True,
    "calm_multiplier": DEFAULT_CALM_MULTIPLIER,
    "chaos_multiplier": DEFAULT_CHAOS_MULTIPLIER,
    "drop_time_s": None,
    "drop_target_min_s": DEFAULT_DROP_TARGET_MIN_S,
    "drop_target_max_s": DEFAULT_DROP_TARGET_MAX_S,
    "calm_score": None,
    "chaos_score": None,
    "intensity_ratio": None,
    "segment_score": None,
    "segment_rank": None,
    "drop_confidence": None,
    "drop_novelty": None,
    "drop_bass_jump": None,
    "drop_onset_jump": None,
    "drop_buildup": None,
    "drop_downbeat": None,
}
MUSIC_KEYS = set(MUSIC_DEFAULTS)


def _raw_music(spec_or_music: Any) -> dict[str, Any]:
    """Accept a full spec, a music block, a pool track, or None."""
    if not isinstance(spec_or_music, dict):
        return {}
    nested = spec_or_music.get("music")
    if isinstance(nested, dict):
        return nested
    return spec_or_music


def music_config(spec_or_music: Any) -> dict[str, Any]:
    """Return the music block with defaults filled (never mutates input).

    Legacy specs without ``music`` return ``enabled=False`` defaults.
    Unknown keys are dropped here; the validator rejects them in specs.
    """
    raw = _raw_music(spec_or_music)
    cfg = dict(MUSIC_DEFAULTS)
    for key in MUSIC_KEYS:
        if key in raw and raw[key] is not None:
            cfg[key] = raw[key]
    cfg["enabled"] = cfg["enabled"] is True
    cfg["beat_times"] = [float(b) for b in (cfg["beat_times"] or [])]
    cfg["beat_escalation_enabled"] = \
        cfg.get("beat_escalation_enabled") is not False
    cfg["beat_escalation_beat_times_video_s"] = [
        float(b) for b in
        (cfg.get("beat_escalation_beat_times_video_s") or [])]
    cfg["beat_escalation_table"] = [
        dict(r) for r in (cfg.get("beat_escalation_table") or [])
        if isinstance(r, dict)]
    cfg["ball_speed_escalation_enabled"] = \
        cfg.get("ball_speed_escalation_enabled") is True
    cfg["intensity_curve"] = [float(v) for v in (cfg["intensity_curve"] or [])]
    cfg["onset_density_curve"] = [
        float(v) for v in (cfg["onset_density_curve"] or [])]
    cfg["bass_curve"] = [float(v) for v in (cfg["bass_curve"] or [])]
    if cfg.get("drop_behaviour") not in DROP_BEHAVIOURS:
        cfg["drop_behaviour"] = DEFAULT_DROP_BEHAVIOUR
    cfg["drop_mode"] = cfg["drop_mode"] is not False
    cfg["volume_envelope"] = cfg["volume_envelope"] is not False
    if cfg["bpm"] is not None:
        cfg["bpm"] = float(cfg["bpm"])
    for key in ("pulse_strength", "rotations_per_beat", "song_volume",
                "click_volume", "calm_volume_factor",
                "chaos_volume_factor", "start_offset_s",
                "calm_multiplier", "chaos_multiplier",
                "drop_target_min_s", "drop_target_max_s",
                "buildup_s", "pre_drop_volume_factor", "speed_ramp_s",
                "post_drop_volume_factor",
                "post_drop_speed_multiplier",
                "beat_escalation_factor_per_beat",
                "beat_escalation_ramp_s",
                "beat_escalation_max_mover_speed_rad_per_s",
                "ball_speed_escalation_factor_per_beat",
                "ball_speed_escalation_ramp_s",
                "ball_speed_escalation_max_factor",
                "pre_drop_pulse_factor"):
        cfg[key] = float(cfg[key])
    for key in ("pre_drop_mover_speed_rad_per_s",
                "post_drop_mover_speed_rad_per_s",
                "post_drop_speed_ratio",
                "final_mover_speed_rad_per_s",
                "final_speed_ratio_vs_pre_drop",
                "final_speed_ratio_vs_drop",
                "final_ball_speed_factor"):
        cfg[key] = None if cfg[key] is None else float(cfg[key])
    for key in ("drop_time_s", "calm_score", "chaos_score",
                "intensity_ratio", "segment_score", "drop_confidence",
                "drop_novelty", "drop_bass_jump", "drop_onset_jump",
                "drop_buildup", "drop_downbeat"):
        cfg[key] = None if cfg[key] is None else float(cfg[key])
    cfg["segment_rank"] = (None if cfg["segment_rank"] is None
                           else int(cfg["segment_rank"]))
    _normalise_beat_drop(cfg)
    return cfg


def _normalise_beat_drop(cfg: dict[str, Any]) -> None:
    """Enforce the 2026-12-24 beat-drop speed/volume invariants.

    Effective config only (the spec record is checked separately
    by the validator): when a drop is present, chaos is raised to
    at least ``calm * max(4, post_drop_speed_multiplier)`` and
    the volume factors are pinned to exactly 0.70 pre / 1.00
    post, so even a legacy spec (calm 0.65 / chaos 1.4, volume
    0.35 -> 1.0) renders with >= 4x post-drop speed and
    70% -> 100% volume. ``post_drop_speed_multiplier`` itself is
    floored at 4.0.
    """
    if cfg.get("post_drop_speed_multiplier") is None or \
            float(cfg["post_drop_speed_multiplier"]) < \
            MIN_POST_DROP_SPEED_MULTIPLIER:
        cfg["post_drop_speed_multiplier"] = \
            MIN_POST_DROP_SPEED_MULTIPLIER
    if cfg.get("drop_time_s") is None or cfg.get("drop_mode") is False:
        return
    calm = float(cfg.get("calm_multiplier", DEFAULT_CALM_MULTIPLIER))
    required = calm * float(cfg["post_drop_speed_multiplier"])
    if float(cfg.get("chaos_multiplier", DEFAULT_CHAOS_MULTIPLIER)) \
            < required:
        cfg["chaos_multiplier"] = required
    # Per-beat escalation is required with a drop (v6): floor
    # the per-beat factor, keep the safety cap at/above the
    # absolute post-drop floor.
    if float(cfg.get("beat_escalation_factor_per_beat") or 0) < \
            MIN_BEAT_ESCALATION_FACTOR_PER_BEAT:
        cfg["beat_escalation_factor_per_beat"] = \
            DEFAULT_BEAT_ESCALATION_FACTOR_PER_BEAT
    if float(cfg.get(
            "beat_escalation_max_mover_speed_rad_per_s") or 0) < \
            MIN_POST_DROP_MOVER_SPEED_RAD_PER_S:
        cfg["beat_escalation_max_mover_speed_rad_per_s"] = \
            MAX_MOVER_SPEED_RAD_PER_S
    cfg["beat_escalation_enabled"] = True
    cfg["pre_drop_volume_factor"] = DEFAULT_PRE_DROP_VOLUME_FACTOR
    cfg["post_drop_volume_factor"] = DEFAULT_POST_DROP_VOLUME_FACTOR
    cfg["calm_volume_factor"] = DEFAULT_PRE_DROP_VOLUME_FACTOR
    cfg["chaos_volume_factor"] = DEFAULT_POST_DROP_VOLUME_FACTOR


def beat_escalation_beat_times(
    cfg: dict[str, Any], until_s: float | None = None,
) -> list[float]:
    """Video-time beats after the drop that escalate mover speed.

    Detected beats (song-time minus start offset) strictly after
    drop_time_s. If detection is sparse (median gap > 1.5x the
    BPM interval, or too few beats), fall back to a BPM grid
    anchored at the drop so escalation never stalls.
    """
    cfg = music_config(cfg) if "beat_escalation_enabled" not in cfg \
        or "calm_multiplier" not in cfg else cfg
    drop = cfg.get("drop_time_s")
    if drop is None or cfg.get("drop_mode") is False:
        return []
    drop = float(drop)
    until = float(until_s) if until_s is not None else 60.0
    offset = float(cfg.get("start_offset_s") or 0.0)
    beats = sorted(
        round(float(b) - offset, 6) for b in (cfg.get("beat_times") or [])
        if drop + 1e-6 < float(b) - offset <= until)
    bpm = cfg.get("bpm")
    if bpm and float(bpm) > 0:
        interval = 60.0 / float(bpm)
        expected = max(1, int((until - drop) / interval))
        gaps = [beats[i + 1] - beats[i] for i in range(len(beats) - 1)]
        median_gap = sorted(gaps)[len(gaps) // 2] if gaps else None
        if len(beats) < 0.6 * expected or (
                median_gap is not None and median_gap > 1.5 * interval):
            beats = []
            t = drop + interval
            while t <= until + 1e-9:
                beats.append(round(t, 6))
                t += interval
    return beats


def beat_escalation_factor(cfg: dict[str, Any], t_video: float) -> float:
    """Cumulative per-beat escalation factor at video-time t.

    1.0 at/before the drop; each beat after the drop multiplies
    speed by beat_escalation_factor_per_beat, smoothstep-ramped
    over beat_escalation_ramp_s, so speed is monotonic
    non-decreasing and visibly steps up on every beat.
    """
    if cfg.get("beat_escalation_enabled") is False:
        return 1.0
    drop = cfg.get("drop_time_s")
    if drop is None or float(t_video) <= float(drop):
        return 1.0
    factor = max(
        MIN_BEAT_ESCALATION_FACTOR_PER_BEAT,
        float(cfg.get("beat_escalation_factor_per_beat")
              or DEFAULT_BEAT_ESCALATION_FACTOR_PER_BEAT))
    ramp = max(0.01, float(cfg.get("beat_escalation_ramp_s")
                           or DEFAULT_BEAT_ESCALATION_RAMP_S))
    exponent = 0.0
    for beat in beat_escalation_beat_times(cfg, until_s=float(t_video)):
        x = min(1.0, max(0.0, (float(t_video) - beat) / ramp))
        exponent += x * x * (3.0 - 2.0 * x)
    return factor ** exponent


def ball_speed_escalation_factor(cfg: dict[str, Any], t_video: float) -> float:
    """Cumulative ball-speed factor at video-time t (v9).

    Exactly 1.0 at/before the drop (calm slow start) and when
    disabled (legacy specs). Each beat after the drop multiplies
    ball speed by ball_speed_escalation_factor_per_beat,
    smoothstep-ramped over ball_speed_escalation_ramp_s and
    capped at ball_speed_escalation_max_factor, so balls keep
    getting faster and more chaotic until burst.
    """
    if cfg.get("ball_speed_escalation_enabled") is not True:
        return 1.0
    drop = cfg.get("drop_time_s")
    if drop is None or cfg.get("drop_mode") is False or \
            float(t_video) <= float(drop):
        return 1.0
    factor = max(
        MIN_BALL_SPEED_ESCALATION_FACTOR_PER_BEAT,
        float(cfg.get("ball_speed_escalation_factor_per_beat")
              or DEFAULT_BALL_SPEED_ESCALATION_FACTOR_PER_BEAT))
    ramp = max(0.01, float(cfg.get("ball_speed_escalation_ramp_s")
                           or DEFAULT_BALL_SPEED_ESCALATION_RAMP_S))
    cap = max(1.0, float(cfg.get("ball_speed_escalation_max_factor")
                         or DEFAULT_BALL_SPEED_ESCALATION_MAX_FACTOR))
    exponent = 0.0
    for beat in beat_escalation_beat_times(cfg, until_s=float(t_video)):
        x = min(1.0, max(0.0, (float(t_video) - beat) / ramp))
        exponent += x * x * (3.0 - 2.0 * x)
    return min(cap, factor ** exponent)


def beat_escalation_table(
    cfg: dict[str, Any], base_speed: float,
    until_s: float | None = None,
) -> list[dict[str, float]]:
    """Recorded per-beat speed table from drop to until_s/burst."""
    cfg = music_config(cfg)
    drop = cfg.get("drop_time_s")
    if drop is None:
        return []
    until = float(until_s) if until_s is not None else 45.0
    base = abs(float(base_speed))
    chaos = float(cfg["chaos_multiplier"])
    cap = float(cfg["beat_escalation_max_mover_speed_rad_per_s"])
    rows = [{
        "beat_index": 0, "time_s": round(float(drop), 6),
        "escalation_factor": 1.0,
        "multiplier": round(chaos, 6),
        "speed_rad_per_s": round(min(cap, base * chaos), 6),
        "ball_speed_factor": round(
            ball_speed_escalation_factor(cfg, float(drop)), 6),
    }]
    ramp = float(cfg["beat_escalation_ramp_s"])
    for i, beat in enumerate(
            beat_escalation_beat_times(cfg, until_s=until), start=1):
        # Speed once this beat's ramp completes (or at burst).
        t_eval = min(until, beat + ramp)
        esc = beat_escalation_factor(cfg, t_eval)
        rows.append({
            "beat_index": i, "time_s": round(beat, 6),
            "escalation_factor": round(esc, 6),
            "multiplier": round(chaos * esc, 6),
            "speed_rad_per_s": round(min(cap, base * chaos * esc), 6),
            "ball_speed_factor": round(
                ball_speed_escalation_factor(cfg, t_eval), 6),
        })
    return rows



def beat_drop_speeds(
    cfg: dict[str, Any], base_speed: float,
    until_s: float | None = None,
) -> dict[str, Any]:
    """Actual pre/post-drop mover speeds + ratio for a base speed.

    ``base_speed`` is the spec mover speed (angular rad/s for
    radial/gear movers, Hz for frequency movers). Pre = base *
    calm_multiplier, post = base * effective chaos_multiplier
    (see ``_normalise_beat_drop``); ratio = post / pre >= 4
    whenever a drop is present.
    """
    cfg = music_config(cfg)
    base = float(base_speed)
    pre = base * float(cfg["calm_multiplier"])
    post = base * float(cfg["chaos_multiplier"])
    ratio = (post / pre) if pre else float(cfg["chaos_multiplier"]) / \
        float(cfg["calm_multiplier"])
    until = float(until_s) if until_s is not None else 45.0
    table = beat_escalation_table(cfg, base, until_s=until)
    cap = float(cfg["beat_escalation_max_mover_speed_rad_per_s"])
    final = min(cap, post * beat_escalation_factor(cfg, until)) \
        if table else post
    return {
        "pre_drop_mover_speed_rad_per_s": round(pre, 6),
        "post_drop_mover_speed_rad_per_s": round(post, 6),
        "post_drop_speed_ratio": round(ratio, 6),
        "post_drop_speed_multiplier": float(
            cfg["post_drop_speed_multiplier"]),
        "beat_escalation_enabled": True,
        "beat_escalation_factor_per_beat": float(
            cfg["beat_escalation_factor_per_beat"]),
        "beat_escalation_ramp_s": float(
            cfg["beat_escalation_ramp_s"]),
        "beat_escalation_max_mover_speed_rad_per_s": cap,
        "beat_escalation_beat_times_video_s": [
            r["time_s"] for r in table[1:]],
        "beat_escalation_table": table,
        "final_mover_speed_rad_per_s": round(final, 6),
        "final_speed_ratio_vs_pre_drop": round(
            final / pre, 6) if pre else None,
        "final_speed_ratio_vs_drop": round(
            final / post, 6) if post else None,
        "ball_speed_escalation_enabled": bool(
            cfg.get("ball_speed_escalation_enabled")),
        "ball_speed_escalation_factor_per_beat": float(
            cfg["ball_speed_escalation_factor_per_beat"]),
        "ball_speed_escalation_ramp_s": float(
            cfg["ball_speed_escalation_ramp_s"]),
        "ball_speed_escalation_max_factor": float(
            cfg["ball_speed_escalation_max_factor"]),
        "final_ball_speed_factor": round(
            ball_speed_escalation_factor(cfg, until), 6),
    }


def stamp_beat_drop_speeds(
    spec: dict[str, Any], base_speed: float,
    until_s: float | None = None,
) -> dict[str, Any]:
    """Record pre/post/final speeds + beat table in spec.music.

    ``until_s`` is the predicted burst time when known, so the
    recorded beat table ends at the burst; otherwise the spec
    duration (default 45 s) is used.
    """
    music = spec.setdefault("music", {})
    if not isinstance(music, dict):
        return spec
    if until_s is None:
        until_s = float(spec.get("duration_seconds") or 45.0)
    speeds = beat_drop_speeds(music, base_speed, until_s=until_s)
    music.update(speeds)
    # Keep aliases/defaults in sync in the record too.
    cfg = music_config(music)
    for key in ("calm_multiplier", "chaos_multiplier",
                "calm_volume_factor", "chaos_volume_factor",
                "pre_drop_volume_factor", "post_drop_volume_factor"):
        music[key] = cfg[key]
    return spec


def choose_start_offset(
    beat_times: list[float] | tuple[float, ...] | None,
    duration_s: float = 24.0,
) -> float:
    """Offset so beats cover the video from the start.

    Returns 0.0 when the first beat already lands within 1.0 s (the
    common case: song intro is fine). When the first beat is late,
    start 0.1 s before it so the first beat hits almost immediately
    and audio + envelope stay aligned. If that first window is nearly
    empty (isolated early beat, then a long gap), fall back to the
    densest ``duration_s`` window instead.
    """
    beats = sorted(float(b) for b in (beat_times or []) if float(b) >= 0)
    if not beats or beats[0] <= 1.0:
        return 0.0
    duration = float(duration_s) if duration_s and float(duration_s) > 0 else 24.0
    first_offset = max(0.0, beats[0] - 0.1)
    in_first = sum(1 for b in beats
                   if first_offset <= b < first_offset + duration)
    if in_first >= 3:
        return round(first_offset, 6)
    # Densest window: try each beat as the window anchor.
    best_offset, best_count = first_offset, in_first
    for beat in beats:
        offset = max(0.0, beat - 0.1)
        count = sum(1 for b in beats if offset <= b < offset + duration)
        if count > best_count:
            best_offset, best_count = offset, count
    return round(best_offset, 6)


# ----------------------------------------------------------------------
# Calm -> chaos segment selection
# ----------------------------------------------------------------------

def segment_window_s(duration_s: float | None = None) -> float:
    """Scoring window: ~25 s, or the real video duration clamped."""
    if duration_s and float(duration_s) > 0:
        return min(45.0, max(20.0, float(duration_s)))
    return DEFAULT_SEGMENT_WINDOW_S


class _SegmentScorer:
    """Prefix-sum scorer: O(1) window means per candidate.

    Scoring every offset x drop for a 100-track pool on dashboard
    load must stay fast, so curves are converted/prefixed once.
    """

    def __init__(self, intensity_curve, onset_density_curve=None,
                 beat_times=None, bass_curve=None):
        self.curve = [float(v) for v in (intensity_curve or [])]
        self.onset = ([float(v) for v in onset_density_curve]
                      if onset_density_curve else None)
        self.bass = ([float(v) for v in bass_curve]
                     if bass_curve else None)
        self.beats = sorted(float(b) for b in (beat_times or [])
                            if float(b) >= 0)
        self._prefix = self._make_prefix(self.curve)
        self._onset_prefix = (self._make_prefix(self.onset)
                              if self.onset else None)
        self._bass_prefix = (self._make_prefix(self.bass)
                             if self.bass else None)
        self._silence_prefix = self._make_prefix(
            [1.0 if v < 0.03 else 0.0 for v in self.curve])

    @staticmethod
    def _make_prefix(values):
        prefix = [0.0]
        for v in values:
            prefix.append(prefix[-1] + v)
        return prefix

    @staticmethod
    def _mean(values, prefix, start_s, end_s):
        if not values or end_s <= start_s:
            return 0.0
        lo = max(0, int(math.floor(start_s)))
        hi = min(len(values), int(math.ceil(end_s)))
        if hi <= lo:
            idx = min(len(values) - 1, max(0, int(start_s)))
            return values[idx]
        return (prefix[hi] - prefix[lo]) / (hi - lo)

    def score(self, offset_s, drop_time_s, window_s):
        offset = max(0.0, float(offset_s))
        drop = float(drop_time_s)
        window = float(window_s)
        drop_song = offset + drop
        end_song = offset + window
        mean = lambda a, b: self._mean(self.curve, self._prefix, a, b)  # noqa: E731
        calm = mean(offset, drop_song)
        chaos = mean(drop_song, end_song)
        ratio = chaos / max(calm, 0.05)
        sharpness = mean(drop_song, drop_song + 3.0) - mean(
            drop_song - 3.0, drop_song)
        onset_calm = onset_chaos = None
        onset_bonus = 0.0
        if self.onset:
            onset_calm = self._mean(self.onset, self._onset_prefix,
                                    offset, drop_song)
            onset_chaos = self._mean(self.onset, self._onset_prefix,
                                     drop_song, end_song)
            onset_bonus = (0.35 * min(onset_chaos, 6.0) / 6.0
                           - 0.35 * min(onset_calm, 6.0) / 6.0)
        # --- Beat-drop components (2026-12-23) ---
        # Novelty: feature change across the drop boundary.
        novelty = abs(mean(drop_song, drop_song + 3.0)
                      - mean(drop_song - 3.0, drop_song))
        # Bass re-entry: low-end absent in build, back at drop.
        bass_jump = 0.0
        if self.bass:
            bass_jump = (
                self._mean(self.bass, self._bass_prefix,
                           drop_song, drop_song + 3.0)
                - self._mean(self.bass, self._bass_prefix,
                             drop_song - 3.0, drop_song))
            novelty = 0.6 * novelty + 0.4 * abs(bass_jump)
        # Onset-density jump across the boundary (normalised).
        onset_jump = 0.0
        if self.onset:
            onset_jump = (
                self._mean(self.onset, self._onset_prefix,
                           drop_song, drop_song + 3.0)
                - self._mean(self.onset, self._onset_prefix,
                             drop_song - 3.0, drop_song)) / 6.0
        # Build-up ramp: intensity/onsets rising in last 4 s pre-drop
        # vs the 4 s before that.
        buildup = (mean(drop_song - 4.0, drop_song)
                   - mean(drop_song - 8.0, drop_song - 4.0))
        if self.onset:
            buildup += 0.5 * (
                self._mean(self.onset, self._onset_prefix,
                           drop_song - 4.0, drop_song)
                - self._mean(self.onset, self._onset_prefix,
                             drop_song - 8.0, drop_song - 4.0)) / 6.0
        # Downbeat: nearest beat index divisible by 4 (bar start),
        # discounted by distance from the beat grid.
        downbeat = 0.0
        if self.beats:
            idx = bisect.bisect_left(self.beats, drop_song)
            cands = [i for i in (idx - 1, idx) if 0 <= i < len(self.beats)]
            if cands:
                nearest = min(cands, key=lambda i: abs(self.beats[i] - drop_song))
                dist = abs(self.beats[nearest] - drop_song)
                phase = 1.0 if nearest % 4 == 0 else 0.25
                downbeat = phase * max(0.0, 1.0 - dist / 0.25)
        drop_bonus = (1.4 * novelty + 1.6 * max(0.0, bass_jump)
                      + 0.8 * max(0.0, onset_jump)
                      + 0.7 * max(0.0, buildup) + 0.35 * downbeat)
        confidence = min(1.0, max(0.0,
            0.30 * min(1.0, novelty / 0.5)
            + 0.30 * min(1.0, max(0.0, bass_jump) / 0.5)
            + 0.15 * min(1.0, max(0.0, onset_jump) / 0.5)
            + 0.15 * min(1.0, max(0.0, buildup) / 0.3)
            + 0.10 * downbeat))
        score = (2.2 * math.log(max(ratio, 0.05))
                 + 1.6 * chaos - 1.4 * calm + 1.2 * sharpness
                 + onset_bonus + drop_bonus - 0.03 * abs(drop - 13.5))
        silence_frac = self._mean(self.curve, self._silence_prefix,
                                  offset, drop_song)
        if silence_frac > 0.35:
            score -= (silence_frac - 0.35) * 5.0
        if calm < 0.04:
            score -= (0.04 - calm) * 25.0
        first3 = mean(offset, offset + 3.0)
        if first3 > 0.55:
            score -= (first3 - 0.55) * 2.0
        if calm > 0.5:
            score -= (calm - 0.5) * 1.5
        if chaos < 0.35:
            score -= (0.35 - chaos) * 2.0
        tail = mean(end_song - 3.0, end_song)
        if tail < 0.2:
            score -= (0.2 - tail) * 1.0
        if self.beats:
            beats_in = (bisect.bisect_left(self.beats, end_song)
                        - bisect.bisect_left(self.beats, offset))
            if beats_in < window * 0.8:
                score -= (window * 0.8 - beats_in) * 0.03
        return {
            "start_offset_s": round(offset, 3),
            "drop_time_s": round(drop, 3),
            "drop_song_time_s": round(drop_song, 3),
            "window_s": round(window, 3),
            "calm_score": round(calm, 4),
            "chaos_score": round(chaos, 4),
            "intensity_ratio": round(ratio, 4),
            "sharpness": round(sharpness, 4),
            "onset_calm": (None if onset_calm is None
                           else round(onset_calm, 3)),
            "onset_chaos": (None if onset_chaos is None
                            else round(onset_chaos, 3)),
            "segment_score": round(score, 4),
            "drop_confidence": round(confidence, 4),
            "drop_novelty": round(novelty, 4),
            "drop_bass_jump": round(bass_jump, 4),
            "drop_onset_jump": round(onset_jump, 4),
            "drop_buildup": round(buildup, 4),
            "drop_downbeat": round(downbeat, 4),
        }


def score_segment_at(intensity_curve, offset_s: float, drop_time_s: float,
                     window_s: float = DEFAULT_SEGMENT_WINDOW_S,
                     onset_density_curve=None, beat_times=None,
                     bass_curve=None) -> dict:
    """Score one (offset, drop) candidate. Pure/deterministic.

    calm_score = mean intensity before the drop, chaos_score = mean
    intensity after it (both 0..1); intensity_ratio = chaos/calm.
    segment_score rewards ratio, chaos level and a sharp rise across
    the drop, and penalises silence/dead intro, an already-high
    start, weak chaos and a fading tail.
    """
    return _SegmentScorer(intensity_curve, onset_density_curve,
                          beat_times, bass_curve=bass_curve).score(
                              offset_s, drop_time_s, window_s)

def score_segments(intensity_curve, beat_times=None,
                   duration_s: float | None = None,
                   drop_target_min_s: float = DEFAULT_DROP_TARGET_MIN_S,
                   drop_target_max_s: float = DEFAULT_DROP_TARGET_MAX_S,
                   onset_density_curve=None, bass_curve=None,
                   exclude_offsets=None, limit: int = 10) -> list[dict]:
    """Ranked calm->chaos candidates, best first, >=5 s apart.

    Candidate offsets and drop times step 1 s (choose_segment then
    snaps the winner <=0.5 s so the drop lands exactly on a beat);
    for each offset the best drop time in the target range is kept.
    Offsets
    within 5 s of an excluded or higher-ranked offset are suppressed
    so re-roll segment lands on a genuinely different segment.
    Returns [] when the curve is too short to hold a segment.
    """
    curve = [float(v) for v in (intensity_curve or [])]
    window = segment_window_s(duration_s)
    if len(curve) < 18:
        return []
    window = min(window, float(len(curve)))
    drop_lo = max(5.0, float(drop_target_min_s))
    drop_hi = max(drop_lo, float(drop_target_max_s))
    drop_hi = min(drop_hi, window - 5.0)
    if drop_hi < drop_lo:
        return []
    beats = sorted(float(b) for b in (beat_times or []) if float(b) >= 0)
    max_offset = len(curve) - window
    offsets = [float(i) for i in range(int(max_offset) + 1)]
    drop_steps = []
    d = drop_lo
    while d <= drop_hi + 1e-9:
        drop_steps.append(round(d, 3))
        d += 1.0
    if drop_steps[-1] < drop_hi:
        drop_steps.append(round(drop_hi, 3))
    excluded = [float(o) for o in (exclude_offsets or [])]
    scorer = _SegmentScorer(curve, onset_density_curve, beats,
                            bass_curve=bass_curve)
    best_by_offset = []
    for offset in offsets:
        best = None
        for drop_t in drop_steps:
            scored = scorer.score(offset, drop_t, window)
            if best is None or scored["segment_score"] > best["segment_score"]:
                best = scored
        if best is not None:
            best_by_offset.append(best)
    best_by_offset.sort(key=lambda c: (-c["segment_score"],
                                       c["start_offset_s"]))
    ranked: list[dict] = []
    for cand in best_by_offset:
        if any(abs(cand["start_offset_s"] - o) < 5.0 for o in excluded):
            continue
        if any(abs(cand["start_offset_s"] - r["start_offset_s"]) < 5.0
               for r in ranked):
            continue
        cand = dict(cand)
        cand["segment_rank"] = len(ranked)
        ranked.append(cand)
        if len(ranked) >= max(1, int(limit)):
            break
    return ranked


def choose_segment(intensity_curve, beat_times=None,
                   duration_s: float | None = None,
                   drop_target_min_s: float = DEFAULT_DROP_TARGET_MIN_S,
                   drop_target_max_s: float = DEFAULT_DROP_TARGET_MAX_S,
                   onset_density_curve=None, bass_curve=None,
                   exclude_offsets=None) -> dict | None:
    """Best calm->chaos segment, drop snapped onto a nearby beat.

    Snapping shifts the offset by <=0.5 s so offset+drop_time lands
    exactly on a beat: audio trim, beat envelope, mover ramp and
    volume envelope then all agree on where the drop is.
    """
    ranked = score_segments(
        intensity_curve, beat_times=beat_times, duration_s=duration_s,
        drop_target_min_s=drop_target_min_s,
        drop_target_max_s=drop_target_max_s,
        onset_density_curve=onset_density_curve, bass_curve=bass_curve,
        exclude_offsets=exclude_offsets, limit=1)
    if not ranked:
        return None
    best = dict(ranked[0])
    beats = sorted(float(b) for b in (beat_times or []) if float(b) >= 0)
    if beats:
        drop_song = best["start_offset_s"] + best["drop_time_s"]
        # Prefer a downbeat (every 4th beat) when one is in snap
        # range; otherwise snap to the nearest beat.
        downbeats = [b for i, b in enumerate(beats) if i % 4 == 0]
        near_down = [b for b in downbeats if abs(b - drop_song) <= 0.5]
        nearest = (min(near_down, key=lambda b: abs(b - drop_song))
                   if near_down else
                   min(beats, key=lambda b: abs(b - drop_song)))
        shift = nearest - drop_song
        if abs(shift) <= 0.5 and best["start_offset_s"] + shift >= 0:
            best["start_offset_s"] = round(best["start_offset_s"] + shift, 3)
            best["drop_song_time_s"] = round(nearest, 3)
    return best


def apply_segment(block: dict, segment: dict | None) -> dict:
    """Write a chosen segment into a music block (in place, returned)."""
    if not segment:
        return block
    block["start_offset_s"] = float(segment["start_offset_s"])
    block["drop_time_s"] = float(segment["drop_time_s"])
    block["calm_score"] = float(segment["calm_score"])
    block["chaos_score"] = float(segment["chaos_score"])
    block["intensity_ratio"] = float(segment["intensity_ratio"])
    block["segment_score"] = float(segment["segment_score"])
    block["segment_rank"] = int(segment.get("segment_rank") or 0)
    for key in ("drop_confidence", "drop_novelty", "drop_bass_jump",
                "drop_onset_jump", "drop_buildup", "drop_downbeat"):
        if segment.get(key) is not None:
            block[key] = float(segment[key])
    return block


def make_music_block(track: dict[str, Any], **overrides: Any) -> dict[str, Any]:
    """Build a ``spec.music`` block from a music_pool track dict.

    Copies track_id/title/artist/credit_text/source/file_path/bpm/
    beat_times/intensity_curve/onset_density_curve verbatim; keyword
    overrides win (sync_mode, volumes, start_offset_s, ...). Enabled
    by default.

    Segment choice: with ``drop_mode`` on (default) and an
    intensity_curve on the track, the best calm->chaos segment is
    chosen (see ``choose_segment``) and its offset/scores recorded.
    Special overrides: ``duration_s`` (video duration, scoring
    window), ``exclude_offsets`` (re-roll segment: skip these).
    An explicit ``start_offset_s > 0`` is never overridden; segment
    scores are then computed for that offset instead. Without a
    curve, the legacy late-first-beat ``choose_start_offset`` runs.
    Passing offset 0 (or nothing) means "auto".
    """
    duration_s = overrides.pop("duration_s", None)
    exclude_offsets = overrides.pop("exclude_offsets", None)
    block = dict(MUSIC_DEFAULTS)
    block["enabled"] = True
    for key in ("track_id", "title", "artist", "credit_text", "source",
                "file_path", "bpm", "beat_times", "intensity_curve",
                "onset_density_curve", "bass_curve"):
        if track.get(key) is not None:
            block[key] = track[key]
    block.update(overrides)
    explicit_offset = overrides.get("start_offset_s")
    has_explicit = explicit_offset is not None and float(explicit_offset) > 0
    drop_on = block.get("drop_mode") is not False
    curve = block.get("intensity_curve") or []
    if drop_on and curve:
        if has_explicit:
            # Score the user's offset at its best in-range drop time.
            window = segment_window_s(duration_s)
            drops = [float(block["drop_target_min_s"]) + i
                     for i in range(int(float(block["drop_target_max_s"])
                                        - float(block["drop_target_min_s"])) + 1)]
            scored = [score_segment_at(
                curve, float(explicit_offset), d, window,
                onset_density_curve=block.get("onset_density_curve"),
                beat_times=block.get("beat_times"),
                bass_curve=block.get("bass_curve")) for d in drops]
            best = max(scored, key=lambda c: c["segment_score"])
            best["segment_rank"] = 0
            apply_segment(block, best)
            block["start_offset_s"] = float(explicit_offset)
        else:
            segment = choose_segment(
                curve, beat_times=block.get("beat_times"),
                duration_s=duration_s,
                drop_target_min_s=float(block["drop_target_min_s"]),
                drop_target_max_s=float(block["drop_target_max_s"]),
                onset_density_curve=block.get("onset_density_curve"),
                bass_curve=block.get("bass_curve"),
                exclude_offsets=exclude_offsets)
            if segment:
                apply_segment(block, segment)
            else:
                block["start_offset_s"] = choose_start_offset(
                    block.get("beat_times") or [])
    elif not has_explicit:
        block["start_offset_s"] = choose_start_offset(
            block.get("beat_times") or [])
    return music_config(block)

def music_enabled(spec_or_music: Any) -> bool:
    return music_config(spec_or_music)["enabled"]


# ----------------------------------------------------------------------
# Beat envelope / speed math
# ----------------------------------------------------------------------

def beat_envelope(
    t_video: float,
    beat_times: list[float] | tuple[float, ...],
    start_offset_s: float = 0.0,
    tau: float = ENVELOPE_TAU_S,
) -> float:
    """Exp-decay envelope after the latest beat; peak 1.0 on the beat."""
    if not beat_times or tau <= 0:
        return 0.0
    song_t = float(t_video) + float(start_offset_s)
    idx = bisect.bisect_right(beat_times, song_t) - 1
    if idx < 0:
        return 0.0
    return math.exp(-(song_t - float(beat_times[idx])) / tau)


def next_beat_video_time(
    t_video: float,
    beat_times: list[float] | tuple[float, ...],
    start_offset_s: float = 0.0,
) -> float | None:
    """First beat at video-time >= t_video, or None if none remains."""
    if not beat_times:
        return None
    song_t = float(t_video) + float(start_offset_s)
    idx = bisect.bisect_left(beat_times, song_t - 1e-9)
    if idx >= len(beat_times):
        return None
    return float(beat_times[idx]) - float(start_offset_s)


def quantise_to_next_beat(
    t_video: float,
    beat_times: list[float] | tuple[float, ...],
    start_offset_s: float = 0.0,
) -> float:
    """Round a release time up to the next beat (never earlier)."""
    nxt = next_beat_video_time(t_video, beat_times, start_offset_s)
    if nxt is None:
        return float(t_video)
    return max(float(t_video), nxt)


def bpm_angular_speed(bpm: float, rotations_per_beat: float) -> float:
    """Radial mover speed magnitude in rad/s for rotations_per_beat."""
    return 2.0 * math.pi * float(rotations_per_beat) * float(bpm) / 60.0


def bpm_mover_frequency(bpm: float, rotations_per_beat: float) -> float:
    """Frequency-mover cycles/s for rotations_per_beat at bpm."""
    return float(rotations_per_beat) * float(bpm) / 60.0


def intensity_at(cfg: dict[str, Any], t_video: float) -> float | None:
    """Interpolated intensity at video-time t, or None without a curve."""
    curve = cfg.get("intensity_curve") or []
    if not curve:
        return None
    song_t = float(t_video) + float(cfg.get("start_offset_s") or 0.0)
    if song_t <= 0:
        return float(curve[0])
    idx = int(math.floor(song_t))
    if idx >= len(curve) - 1:
        return float(curve[-1])
    frac = song_t - idx
    return float(curve[idx]) * (1.0 - frac) + float(curve[idx + 1]) * frac


def mover_section_multiplier(cfg: dict[str, Any], t_video: float) -> float:
    """Calm->chaos envelope: calm before drop, chaos after.

    Beat-drop (default): flat calm until drop_time_s, smoothstep
    ramp over speed_ramp_s starting at the drop, then
    per-beat escalation on every beat until burst; effective chaos is at least 4x calm (2026-12-24), so
    post-drop mover speed is at least 4x the actual pre-drop
    speed. Gradual: old 1 s centred ramp modulated by local
    intensity (x0.9..x1.1). 1.0 when drop_mode is off or no
    segment was chosen (legacy specs keep pulse-only behaviour).
    """
    if not cfg.get("enabled") or cfg.get("drop_mode") is False:
        return 1.0
    drop = cfg.get("drop_time_s")
    if drop is None:
        return 1.0
    calm = float(cfg.get("calm_multiplier", DEFAULT_CALM_MULTIPLIER))
    chaos = float(cfg.get("chaos_multiplier", DEFAULT_CHAOS_MULTIPLIER))
    # >= 4x post/pre even for a raw/legacy cfg dict.
    multiplier = max(
        MIN_POST_DROP_SPEED_MULTIPLIER,
        float(cfg.get("post_drop_speed_multiplier")
              or DEFAULT_POST_DROP_SPEED_MULTIPLIER))
    chaos = max(chaos, calm * multiplier)
    if cfg.get("drop_behaviour", DEFAULT_DROP_BEHAVIOUR) == "beat-drop":
        # Flat calm until the drop itself; fast ramp at the drop;
        # per-beat escalation after. No intensity scaling.
        ramp = max(0.05, float(cfg.get("speed_ramp_s",
                                       DEFAULT_SPEED_RAMP_S)))
        t = float(t_video)
        if t < float(drop):
            return calm
        # Per-beat escalation (v6): after reaching chaos at the
        # drop, every following beat multiplies speed again;
        # never flat, monotonic until burst (absolute cap is
        # applied in mover_speed_multiplier, which knows base).
        esc = beat_escalation_factor(cfg, t)
        if t >= float(drop) + ramp:
            return chaos * esc
        x = (t - float(drop)) / ramp
        return (calm + (chaos - calm)
                * (x * x * (3.0 - 2.0 * x))) * esc
    x = (float(t_video) - (float(drop) - DROP_RAMP_S / 2.0)) / DROP_RAMP_S
    x = min(1.0, max(0.0, x))
    smooth = x * x * (3.0 - 2.0 * x)
    base = calm + (chaos - calm) * smooth
    intensity = intensity_at(cfg, t_video)
    if intensity is not None:
        base *= 0.9 + 0.2 * min(1.0, max(0.0, intensity))
    return base


# Back-compat name (specs/tests written for the sword-only era).
section_multiplier = mover_section_multiplier


def _smoothstep(x: float) -> float:
    x = min(1.0, max(0.0, float(x)))
    return x * x * (3.0 - 2.0 * x)


def volume_envelope_active(cfg: dict[str, Any]) -> bool:
    """True when the gain envelope should shape the song volume.

    Needs music on, the envelope on, drop mode on and a chosen
    segment (``drop_time_s``). Legacy/pulse-only specs without a
    segment keep the flat ``song_volume`` gain.
    """
    return bool(
        cfg.get("enabled")
        and cfg.get("volume_envelope") is not False
        and cfg.get("drop_mode") is not False
        and cfg.get("drop_time_s") is not None
    )


def _volume_anchors(cfg: dict[str, Any]) -> tuple[float, float] | None:
    """(calm, chaos) intensity anchors for normalising the curve.

    Uses the segment scores recorded in the spec; falls back to
    mean intensity before the drop vs the 10 s after it, computed
    deterministically from (intensity_curve, start_offset_s,
    drop_time_s). None when the gap is too small to normalise by.
    """
    calm, chaos = cfg.get("calm_score"), cfg.get("chaos_score")
    if calm is not None and chaos is not None \
            and float(chaos) - float(calm) >= 0.03:
        return float(calm), float(chaos)
    curve = cfg.get("intensity_curve") or []
    drop = cfg.get("drop_time_s")
    if not curve or drop is None:
        return None
    offset = float(cfg.get("start_offset_s") or 0.0)

    def mean(a: float, b: float) -> float:
        lo = max(0, int(math.floor(a)))
        hi = min(len(curve), int(math.ceil(b)))
        if hi <= lo:
            return float(curve[min(len(curve) - 1, max(0, lo))])
        return sum(float(v) for v in curve[lo:hi]) / (hi - lo)

    calm = mean(offset, offset + float(drop))
    chaos = mean(offset + float(drop), offset + float(drop) + 10.0)
    if chaos - calm < 0.03:
        return None
    return calm, chaos


def volume_gain_factor(cfg: dict[str, Any], t_video: float) -> float:
    """Song gain factor at video-time t (fraction of song_volume).

    1.0 when the envelope is inactive. Beat-drop (2026-12-24):
    exactly 0.70 before the drop, with the build-up window
    ramping 0.70 -> 1.00 approaching the drop and reaching 1.00
    exactly at it, then exactly 1.00 after; never below 0.70
    pre-drop, never above 1.00 post-drop (legacy calm/chaos
    volume values in a spec are pinned to 0.70/1.00 here).
    Gradual: old calm -> chaos interpolation with
    u = 0.75*u_drop + 0.25*u_intensity. Pure/deterministic.
    """
    if not volume_envelope_active(cfg):
        return 1.0
    calm_f = float(cfg.get("calm_volume_factor",
                           DEFAULT_CALM_VOLUME_FACTOR))
    chaos_f = float(cfg.get("chaos_volume_factor",
                            DEFAULT_CHAOS_VOLUME_FACTOR))
    drop = float(cfg["drop_time_s"])
    if cfg.get("drop_behaviour", DEFAULT_DROP_BEHAVIOUR) == "beat-drop":
        # Exactly 70% pre-drop; build-up ramps 70% -> 100%
        # approaching the drop, reaching 100% at the drop;
        # exactly 100% after. Pinned regardless of legacy
        # calm/chaos/pre volume values recorded in the spec.
        t = float(t_video)
        buildup = max(0.1, float(cfg.get("buildup_s", DEFAULT_BUILDUP_S)))
        pre_f = DEFAULT_PRE_DROP_VOLUME_FACTOR
        post_f = DEFAULT_POST_DROP_VOLUME_FACTOR
        if t < drop - buildup:
            return pre_f
        if t < drop:
            u = _smoothstep((t - (drop - buildup)) / buildup)
            return pre_f + (post_f - pre_f) * u
        return post_f
    u_drop = _smoothstep(
        (float(t_video) - (drop - VOLUME_RAMP_S / 2.0)) / VOLUME_RAMP_S)
    anchors = _volume_anchors(cfg)
    if anchors is None or not (cfg.get("intensity_curve") or []):
        u = u_drop
    else:
        calm, chaos = anchors
        # Triangular smoothing (+-1 s) so per-second curve jitter
        # cannot step the gain.
        intensity = (
            0.25 * (intensity_at(cfg, float(t_video) - 1.0) or 0.0)
            + 0.5 * (intensity_at(cfg, float(t_video)) or 0.0)
            + 0.25 * (intensity_at(cfg, float(t_video) + 1.0) or 0.0))
        u_intensity = _smoothstep((intensity - calm) / (chaos - calm))
        u = 0.75 * u_drop + 0.25 * u_intensity
    return calm_f + (chaos_f - calm_f) * min(1.0, max(0.0, u))


def volume_gain_curve(
    cfg: dict[str, Any], duration_s: float,
    step_s: float = VOLUME_CURVE_STEP_S,
) -> list[tuple[float, float]]:
    """[(t, factor)] samples 0..duration inclusive (preview + mix)."""
    duration = max(0.0, float(duration_s))
    step = float(step_s) if step_s and float(step_s) > 0 else VOLUME_CURVE_STEP_S
    points = []
    t = 0.0
    while t < duration - 1e-9:
        points.append((round(t, 6), volume_gain_factor(cfg, t)))
        t += step
    points.append((round(duration, 6), volume_gain_factor(cfg, duration)))
    return points


def volume_envelope_expression(
    cfg: dict[str, Any], duration_s: float,
) -> str | None:
    """ffmpeg volume expression for song_volume*factor(t), or None.

    Piecewise-linear between 0.25 s gain samples, written as a flat
    sum of clipped ramps ``g0 + sum(slope_i * clip(t-t_i,0,dt))``
    (nested ``if`` chains overflow ffmpeg's expression parser at
    video lengths; flat sums do not). Plateau segments with ~zero
    slope are omitted. Commas are escaped for the filtergraph.
    None when the envelope is inactive (flat gain, legacy chain).
    """
    if not volume_envelope_active(cfg):
        return None
    song_volume = float(cfg.get("song_volume", 0.4))
    points = volume_gain_curve(cfg, duration_s)
    gains = [(t, song_volume * factor) for t, factor in points]
    expr = f"{gains[0][1]:.6f}"
    for (t0, g0), (t1, g1) in zip(gains, gains[1:]):
        span = max(1e-6, t1 - t0)
        slope = (g1 - g0) / span
        if abs(slope) < 1e-7:
            continue
        expr += (f"+{slope:.6f}*clip(t-{t0:.3f}\\,0\\,{span:.3f})")
    return expr


def mover_speed_multiplier(
    cfg: dict[str, Any],
    t_video: float,
    base_speed: float,
    speed_kind: str = "angular",
) -> float:
    """Multiplier applied to the mover speed at video-time t.

    ``cfg`` is a ``music_config`` dict. Returns 1.0 when disabled.
    ``speed_kind`` is ``"angular"`` for the radial sword/blade
    (base_speed = angular_speed_rad_per_s, sign preserved in bpm
    mode) or ``"frequency"`` for hammer/press/plunger/orbit movers
    (base_speed = frequency_hz). Beat-drop with a chosen drop: section
    envelope only (flat pre, ramp at drop to >= 4x pre, then per-beat escalation;
    no pulse, no cap). Otherwise pulse/splits: beat pulse (1.8x
    on beat, 0.6x between at default strength) composed with the
    calm->chaos section envelope, for every mover kind. For ``bpm``
    mode with a zero base speed the multiplier is the section
    envelope only and the caller must use ``bpm_angular_speed`` /
    ``bpm_mover_frequency`` directly as the base (engine does).
    """
    if not cfg.get("enabled"):
        return 1.0
    section = mover_section_multiplier(cfg, t_video)
    mode = cfg.get("sync_mode", "calm-chaos")
    if (cfg.get("drop_behaviour", DEFAULT_DROP_BEHAVIOUR) == "beat-drop"
            and cfg.get("drop_time_s") is not None
            and cfg.get("drop_mode") is not False
            and mode != "bpm"):
        # Beat-drop speed rule (2026-12-24): flat pre-drop speed,
        # short smooth ramp to >=4x at the drop, then per-beat
        # escalation (v6) until burst. No beat pulse. Absolute
        # safety cap only (anti-tunnelling, with engine adaptive
        # micro-substeps); cap is far above the drop speed so
        # escalation stays visible for the whole video.
        if speed_kind == "angular" and float(base_speed) != 0:
            cap = float(cfg.get(
                "beat_escalation_max_mover_speed_rad_per_s")
                or MAX_MOVER_SPEED_RAD_PER_S)
            return min(section, cap / abs(float(base_speed)))
        return section
    if mode == "bpm":
        base = float(base_speed)
        if base == 0.0 or not cfg.get("bpm"):
            return section
        if speed_kind == "frequency":
            target = bpm_mover_frequency(
                cfg["bpm"], cfg["rotations_per_beat"])
            return (target / base) * section
        signed = math.copysign(
            bpm_angular_speed(cfg["bpm"], cfg["rotations_per_beat"]), base
        )
        return (signed / base) * section
    # pulse and splits share the trough+peak envelope: fast on the
    # beat, visibly slower between beats. No beats -> pulse part is
    # 1.0 (a constant trough would just slow the whole video), but
    # the calm->chaos section envelope still applies.
    if not cfg.get("beat_times"):
        return section
    env = beat_envelope(t_video, cfg["beat_times"], cfg["start_offset_s"])
    strength = float(cfg["pulse_strength"])
    mult = 1.0 + strength * (1.5 * env - 0.5)
    return min(MAX_SPEED_MULTIPLIER,
               max(MIN_SPEED_MULTIPLIER, mult * section))


def music_speed_multiplier(
    cfg: dict[str, Any],
    t_video: float,
    base_angular_speed: float,
) -> float:
    """Back-compat wrapper: radial (angular) mover multiplier."""
    return mover_speed_multiplier(cfg, t_video, base_angular_speed,
                                  speed_kind="angular")

# ----------------------------------------------------------------------
# Caption credit
# ----------------------------------------------------------------------

def append_credit(caption: str, music: Any) -> str:
    """Append the exact ``credit_text`` after story + hashtags.

    ``music`` may be a full spec, a ``spec.music`` block, a music_pool
    track dict, or a plain credit string. Idempotent: if the exact
    credit text is already in the caption it is returned unchanged.
    Disabled music / empty credit returns the caption unchanged.
    """
    if isinstance(music, str):
        credit = music.strip()
    else:
        raw = _raw_music(music)
        if raw.get("enabled") is False:
            return caption
        credit = str(raw.get("credit_text") or "").strip()
    if not credit or credit in caption:
        return caption
    base = caption.rstrip()
    if not base:
        return credit
    return f"{base}\n\n{credit}"


# ----------------------------------------------------------------------
# File resolution / early failure
# ----------------------------------------------------------------------

def resolve_music_path(cfg: dict[str, Any], root: Path | None = None) -> Path:
    """Resolve file_path (absolute, or relative to the repo root)."""
    raw = str(cfg.get("file_path") or "").strip()
    if not raw:
        raise FileNotFoundError("spec.music.enabled is true but music.file_path is empty")
    path = Path(raw)
    if path.is_absolute():
        return path
    if root is None:
        from sse.paths import SSE_ROOT

        root = SSE_ROOT
    return Path(root) / path


def require_music_file(spec_or_music: Any, root: Path | None = None) -> Path | None:
    """Fail clearly, before any long work, if enabled music is missing.

    Returns the resolved path, or None when music is disabled.
    """
    cfg = music_config(spec_or_music)
    if not cfg["enabled"]:
        return None
    path = resolve_music_path(cfg, root)
    if not path.is_file():
        raise FileNotFoundError(
            "spec.music is enabled but the music file does not exist: "
            f"{path} (track_id={cfg['track_id']!r}, file_path={cfg['file_path']!r}); "
            "fetch/assign a track from music_pool.py or disable spec.music"
        )
    return path


# ----------------------------------------------------------------------
# Audio mix (ffmpeg)
# ----------------------------------------------------------------------

def build_mix_command(
    ffmpeg: str,
    clicks_wav: Path,
    song_path: Path,
    out_path: Path,
    duration_s: float,
    cfg: dict[str, Any],
) -> list[str]:
    """ffmpeg command mixing the trimmed/faded song under the clicks.

    Song chain: atrim[start_offset, +duration] -> asetpts -> apad ->
    atrim[0, duration] -> aresample 48k stereo -> volume (flat
    song_volume, or the calm->chaos volume-envelope expression
    song_volume*factor(t) with eval=frame) -> afade in 0.3s / out
    0.8s. Clicks: aresample -> volume=click_volume (unaffected by
    the envelope).
    Mix: amix(normalize=0) -> alimiter(0.89). WAV out is pcm_s16le
    (pipeline exporter loudnorms + AAC-encodes it); .m4a/.aac out adds
    single-pass loudnorm I=-14:TP=-1.5 and AAC 192k directly.
    """
    duration = float(duration_s)
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError(f"mix duration must be positive, got {duration_s!r}")
    offset = float(cfg["start_offset_s"])
    fade_out_start = max(0.0, duration - FADE_OUT_S)
    fade_out_d = min(FADE_OUT_S, duration)
    fade_in_d = min(FADE_IN_S, duration)
    envelope_expr = volume_envelope_expression(cfg, duration)
    if envelope_expr is not None:
        # Small frames so eval=frame gain steps stay inaudible.
        volume_filter = (f"asetnsamples=n=512:p=0,"
                         f"volume='{envelope_expr}':eval=frame,")
    else:
        volume_filter = f"volume={float(cfg['song_volume']):.6f},"
    song_chain = (
        f"[1:a]atrim=start={offset:.6f}:end={offset + duration:.6f},"
        "asetpts=PTS-STARTPTS,apad,"
        f"atrim=start=0:end={duration:.6f},asetpts=PTS-STARTPTS,"
        "aresample=48000,aformat=channel_layouts=stereo,"
        f"{volume_filter}"
        f"afade=t=in:st=0:d={fade_in_d:.6f},"
        f"afade=t=out:st={fade_out_start:.6f}:d={fade_out_d:.6f}[song]"
    )
    clicks_chain = (
        "[0:a]aresample=48000,aformat=channel_layouts=stereo,"
        f"volume={float(cfg['click_volume']):.6f}[clicks]"
    )
    mix_chain = (
        "[clicks][song]amix=inputs=2:duration=first:"
        f"dropout_transition=0:normalize=0,alimiter=limit={LIMITER_CEILING}"
    )
    suffix = Path(out_path).suffix.lower()
    if suffix in (".m4a", ".aac"):
        filter_complex = (
            f"{clicks_chain};{song_chain};"
            f"{mix_chain},loudnorm=I=-14:TP=-1.5:LRA=11[out]"
        )
        codec = ["-c:a", "aac", "-b:a", "192000"]
    else:
        filter_complex = f"{clicks_chain};{song_chain};{mix_chain}[out]"
        codec = ["-c:a", "pcm_s16le"]
    return [
        str(ffmpeg), "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(clicks_wav), "-i", str(song_path),
        "-filter_complex", filter_complex,
        "-map", "[out]", "-ar", "48000", "-ac", "2",
        "-t", f"{duration:.6f}", *codec, str(out_path),
    ]


def mix_music_under_clicks(
    clicks_wav: Path,
    song_path: Path,
    out_path: Path,
    duration_s: float,
    cfg: dict[str, Any],
    *,
    ffmpeg: str | None = None,
) -> dict[str, Any]:
    """Run the mix; raise RuntimeError with ffmpeg stderr on failure."""
    clicks_wav, song_path, out_path = Path(clicks_wav), Path(song_path), Path(out_path)
    if not clicks_wav.is_file():
        raise FileNotFoundError(f"clicks wav not found: {clicks_wav}")
    if not song_path.is_file():
        raise FileNotFoundError(f"music file not found: {song_path}")
    if ffmpeg is None:
        from sse.paths import ffmpeg_bin

        ffmpeg = ffmpeg_bin()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = build_mix_command(ffmpeg, clicks_wav, song_path, out_path, duration_s, cfg)
    result = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if result.returncode != 0 or not out_path.is_file():
        raise RuntimeError(
            f"ffmpeg music mix failed ({result.returncode}): "
            f"{(result.stderr or result.stdout)[-800:]}"
        )
    return {
        "enabled": True,
        "track_id": cfg.get("track_id", ""),
        "title": cfg.get("title", ""),
        "artist": cfg.get("artist", ""),
        "credit_text": cfg.get("credit_text", ""),
        "source": cfg.get("source", ""),
        "file_path": cfg.get("file_path", ""),
        "bpm": cfg.get("bpm"),
        "sync_mode": cfg.get("sync_mode", "calm-chaos"),
        "pulse_strength": cfg.get("pulse_strength"),
        "rotations_per_beat": cfg.get("rotations_per_beat"),
        "song_volume": cfg.get("song_volume"),
        "click_volume": cfg.get("click_volume"),
        "volume_envelope": cfg.get("volume_envelope"),
        "volume_envelope_active": volume_envelope_active(cfg),
        "calm_volume_factor": cfg.get("calm_volume_factor"),
        "chaos_volume_factor": cfg.get("chaos_volume_factor"),
        "pre_drop_volume_factor": cfg.get("pre_drop_volume_factor"),
        "post_drop_volume_factor": cfg.get("post_drop_volume_factor"),
        "post_drop_speed_multiplier": cfg.get(
            "post_drop_speed_multiplier"),
        "pre_drop_mover_speed_rad_per_s": cfg.get(
            "pre_drop_mover_speed_rad_per_s"),
        "post_drop_mover_speed_rad_per_s": cfg.get(
            "post_drop_mover_speed_rad_per_s"),
        "post_drop_speed_ratio": cfg.get("post_drop_speed_ratio"),
        "volume_gain_factor_start": round(volume_gain_factor(cfg, 0.0), 6),
        "volume_gain_factor_end": round(
            volume_gain_factor(cfg, float(duration_s)), 6),
        "start_offset_s": cfg.get("start_offset_s"),
        "drop_mode": cfg.get("drop_mode"),
        "drop_time_s": cfg.get("drop_time_s"),
        "calm_score": cfg.get("calm_score"),
        "chaos_score": cfg.get("chaos_score"),
        "intensity_ratio": cfg.get("intensity_ratio"),
        "segment_score": cfg.get("segment_score"),
        "duration_seconds": round(float(duration_s), 6),
        "fade_in_s": FADE_IN_S,
        "fade_out_s": FADE_OUT_S,
        "mixed_wav": str(out_path),
    }
