"""Dashboard + batch-runner integration for the music pool.

Shared by review_server.py (dashboard) and batch_videos/runner.py so
JSON creation, captions, manifests and the track lifecycle behave
identically whichever route created the video.

Lifecycle (Adarsh, 2026-12-23):
  * Music is ON by default for every new JSON (dashboard setting
    ``music_enabled_default``, default true). Creating JSONs assigns
    a stored pool track per video and picks its calm->chaos segment
    (low intensity for the first ~11-16 s, then the drop into chaos;
    see sse.music). Reuse is allowed: the same track can serve many
    videos, assignment/rendering never consumes it, and usage is
    accounted only on an upload receipt (upload_count, once per
    video). Only an empty pool triggers one synchronous fetch batch
    before assignment; videos that still get no track are created
    with ``spec.music.enabled=false`` and a clear ``music_reason``
    (never a silent clicks-only video pretending to have music).
  * Storage cap is 100 tracks. Manual Fetch tops up toward 100 in
    batches of 10 respecting the NCS allowance (3/day signed out,
    20/day signed in). Downloading beyond 100 replaces an
    already-uploaded track (least recently uploaded / most used);
    never-uploaded tracks are never replaced, and a full
    never-uploaded pool stops fetching and surfaces why.
  * Rejecting/deleting a video or toggling music off drops its
    pending assignment (upload history untouched). Re-roll song
    swaps the track; re-roll segment keeps the song and picks the
    next-best calm->chaos segment.
  * When the stored pool hits 0, dashboard load / next JSON
    creation auto-fetches a batch. Auto-fetch is guarded against
    loops: a fetch that yielded 0 tracks starts a 6h cooldown for
    automatic fetches; the manual Fetch button is always allowed.
    State lives in music_pool/fetch_state.json.

Nothing here deletes used tracks except ``delete_used(confirm=True)``,
which only the dashboard's confirm-gated button endpoint may call.
"""
from __future__ import annotations

import json
import sys
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

_HERE = Path(__file__).resolve().parent
for _p in (str(_HERE), str(_HERE / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import music_pool  # noqa: E402
from sse.music import (  # noqa: E402
    append_credit,
    stamp_beat_drop_speeds,
    apply_segment,
    choose_segment,
    choose_start_offset,  # noqa: F401  (re-exported for dashboard)
    make_music_block,
    music_config,
    score_segments,
    volume_envelope_active,  # noqa: F401  (re-exported for dashboard)
    volume_gain_factor,  # noqa: F401  (re-exported for dashboard)
    mover_section_multiplier,  # noqa: F401  (curve overlay)
)

CAP = music_pool.CAP
AUTO_FETCH_COOLDOWN_HOURS = 6
SETTINGS_FILE = "dashboard_settings.json"
FETCH_STATE_FILE = "fetch_state.json"
NCS_ALLOWANCE_NOTE = (
    "NCS allowance: 3 downloads/day signed out, 20/day signed in. "
    "A fetch of 10 signed out usually lands about 3 from NCS (Pixabay "
    "may fill some of the gap); fetch again tomorrow to top up, or "
    "sign in to NCS later for the higher allowance. Partial fetches "
    "are normal; the pool stores up to 100 tracks and fetching "
    "beyond that replaces an already-uploaded song."
)

DEFAULT_MUSIC_SETTINGS: dict[str, Any] = {
    "music_enabled_default": True,
    "music_sync_mode": "calm-chaos",
    "music_pulse_strength": 0.8,
    "music_rotations_per_beat": 0.1,
    "music_song_volume": 0.4,
    "music_click_volume": 1.0,
    # Volume envelope (2026-12-24): exactly 70% pre-drop ->
    # 100% post-drop of song_volume; build-up ramps 70->100%
    # approaching the drop (sse.music).
    "music_volume_envelope": True,
    "music_calm_volume_factor": 0.70,
    "music_chaos_volume_factor": 1.0,
    "music_genres": [],
    # Calm -> chaos segment (drop mode on by default).
    "music_drop_mode": True,
    "music_calm_multiplier": 0.65,
    # Post-drop mover speed >= 4x actual pre-drop (2026-12-24).
    "music_chaos_multiplier": 2.6,
    "music_post_drop_speed_multiplier": 4.0,
    "music_post_drop_volume_factor": 1.0,
    "music_drop_target_min_s": 11.0,
    "music_drop_target_max_s": 16.0,
    # Beat-drop behaviour: flat calm speed, volume build-up, jump.
    "music_drop_behaviour": "beat-drop",
    "music_buildup_s": 4.0,
    "music_pre_drop_volume_factor": 0.70,
    "music_speed_ramp_s": 0.5,
    # Per-beat escalation after drop (2026-12-24 v6).
    "music_beat_escalation_factor_per_beat": 1.02,
    "music_beat_escalation_ramp_s": 0.18,
    "music_beat_escalation_max_mover_speed_rad_per_s": 5.0,
    # Ball-speed escalation after drop (2026-12-24 v9).
    "music_ball_speed_escalation_factor_per_beat": 1.025,
    "music_ball_speed_escalation_ramp_s": 0.18,
    "music_ball_speed_escalation_max_factor": 3.25,
    "music_pre_drop_pulse_factor": 0.25,
    "_music_sync_mode_explicit": False,
}

# Injectable fetch hook for tests: fetcher(root, n, genres) -> dict
# shaped like music_pool.fetch_tracks(). None = real pool fetch.
FETCHER_OVERRIDE: Callable | None = None


def _now() -> datetime:
    return datetime.now(timezone.utc)


def pool_dir(root: Path) -> Path:
    return Path(root) / "music_pool"


def get_pool(root: Path) -> music_pool.MusicPool:
    return music_pool.MusicPool(pool_dir(root))


def load_music_settings(root: Path) -> dict:
    """Music defaults from dashboard_settings.json (defaults if absent)."""
    settings = dict(DEFAULT_MUSIC_SETTINGS)
    path = Path(root) / SETTINGS_FILE
    if path.is_file():
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            saved = None
        if isinstance(saved, dict):
            settings.update({k: v for k, v in saved.items()
                             if k in DEFAULT_MUSIC_SETTINGS})
    # Migration (2026-12-23): pulse was the old default while drop
    # mode was already on, i.e. calm-chaos in all but name. Legacy
    # saved "pulse" without the explicit-choice marker becomes
    # calm-chaos; saving Settings stamps the marker so a later
    # explicit pulse choice sticks.
    if settings.get("music_sync_mode") == "pulse" and not settings.get(
            "_music_sync_mode_explicit"):
        settings["music_sync_mode"] = "calm-chaos"
        settings["music_drop_mode"] = True
    _normalise_music_settings(settings)
    if isinstance(settings.get("music_genres"), str):
        settings["music_genres"] = [
            g.strip().lower() for g in settings["music_genres"].split(",")
            if g.strip()]
    return settings


def _normalise_music_settings(settings: dict) -> dict:
    """Pin beat-drop settings to the 2026-12-24 rule in place.

    Legacy saved defaults (volume 35%, chaos 1.4 with calm 0.65)
    are upgraded: volume exactly 70% pre / 100% post, chaos at
    least calm * max(4, post_drop_speed_multiplier).
    """
    settings["music_calm_volume_factor"] = 0.70
    settings["music_chaos_volume_factor"] = 1.0
    settings["music_pre_drop_volume_factor"] = 0.70
    settings["music_post_drop_volume_factor"] = 1.0
    mult = settings.get("music_post_drop_speed_multiplier", 4.0)
    try:
        mult = float(mult)
    except (TypeError, ValueError):
        mult = 4.0
    settings["music_post_drop_speed_multiplier"] = max(4.0, mult)
    try:
        calm = float(settings.get("music_calm_multiplier", 0.65))
        chaos = float(settings.get("music_chaos_multiplier", 2.6))
    except (TypeError, ValueError):
        calm, chaos = 0.65, 2.6
    settings["music_calm_multiplier"] = calm
    settings["music_chaos_multiplier"] = max(
        chaos, calm * settings["music_post_drop_speed_multiplier"])
    try:
        esc = float(settings.get(
            "music_beat_escalation_factor_per_beat", 1.02))
    except (TypeError, ValueError):
        esc = 1.02
    settings["music_beat_escalation_factor_per_beat"] = max(1.01, esc)
    try:
        ball_esc = float(settings.get(
            "music_ball_speed_escalation_factor_per_beat", 1.025))
    except (TypeError, ValueError):
        ball_esc = 1.02
    settings["music_ball_speed_escalation_factor_per_beat"] = \
        max(1.015, ball_esc)
    return settings


def stamp_spec_beat_drop(spec: dict) -> dict:
    """Record pre/post mover speeds + ratio into spec.music.

    Base speed from simulation.mover / blade sensor. No-op when
    music is absent/disabled or no base speed is recorded.
    """
    if not isinstance(spec, dict):
        return spec
    music = spec.get("music")
    if not isinstance(music, dict) or not music.get("enabled"):
        return spec
    sim = spec.get("simulation") or {}
    mover = sim.get("mover") or {}
    base = mover.get("angular_speed_rad_per_s",
                     mover.get("frequency_hz"))
    if not isinstance(base, (int, float)) or not base:
        blade = next(
            (x for x in sim.get("sensors") or []
             if isinstance(x, dict) and x.get("id") == "blade"), None)
        base = (blade or {}).get("angular_speed_rad_per_s")
    if isinstance(base, (int, float)) and base:
        stamp_beat_drop_speeds(spec, float(base))
    return spec


def _block_overrides(settings: dict) -> dict:
    return {
        "sync_mode": settings.get("music_sync_mode", "calm-chaos"),
        "pulse_strength": float(settings.get("music_pulse_strength", 0.8)),
        "rotations_per_beat": float(
            settings.get("music_rotations_per_beat", 0.1)),
        "song_volume": float(settings.get("music_song_volume", 0.4)),
        "click_volume": float(settings.get("music_click_volume", 1.0)),
        "volume_envelope": settings.get(
            "music_volume_envelope", True) is not False,
        "calm_volume_factor": float(
            settings.get("music_calm_volume_factor", 0.70)),
        "chaos_volume_factor": float(
            settings.get("music_chaos_volume_factor", 1.0)),
        # 0 = auto: make_music_block picks the calm->chaos segment
        # (or the legacy late-first-beat offset without a profile).
        # Explicit user offset > 0 is never overridden.
        "start_offset_s": 0.0,
        "drop_mode": settings.get("music_drop_mode", True) is not False,
        "calm_multiplier": float(
            settings.get("music_calm_multiplier", 0.65)),
        "chaos_multiplier": float(
            settings.get("music_chaos_multiplier", 2.6)),
        "post_drop_speed_multiplier": float(settings.get(
            "music_post_drop_speed_multiplier", 4.0)),
        "post_drop_volume_factor": float(settings.get(
            "music_post_drop_volume_factor", 1.0)),
        "drop_target_min_s": float(
            settings.get("music_drop_target_min_s", 11.0)),
        "drop_target_max_s": float(
            settings.get("music_drop_target_max_s", 16.0)),
        "drop_behaviour": settings.get(
            "music_drop_behaviour", "beat-drop"),
        "buildup_s": float(settings.get("music_buildup_s", 4.0)),
        "pre_drop_volume_factor": float(
            settings.get("music_pre_drop_volume_factor", 0.70)),
        "speed_ramp_s": float(settings.get("music_speed_ramp_s", 0.5)),
        "pre_drop_pulse_factor": float(
            settings.get("music_pre_drop_pulse_factor", 0.25)),
        "beat_escalation_enabled": True,
        "beat_escalation_factor_per_beat": float(settings.get(
            "music_beat_escalation_factor_per_beat", 1.02)),
        "beat_escalation_ramp_s": float(settings.get(
            "music_beat_escalation_ramp_s", 0.18)),
        "beat_escalation_max_mover_speed_rad_per_s": float(
            settings.get(
                "music_beat_escalation_max_mover_speed_rad_per_s",
                5.0)),
        "ball_speed_escalation_enabled": True,
        "ball_speed_escalation_factor_per_beat": float(
            settings.get(
                "music_ball_speed_escalation_factor_per_beat",
                1.02)),
        "ball_speed_escalation_ramp_s": float(
            settings.get(
                "music_ball_speed_escalation_ramp_s", 0.18)),
        "ball_speed_escalation_max_factor": float(
            settings.get(
                "music_ball_speed_escalation_max_factor", 3.25)),
    }


def disabled_block(settings: dict) -> dict:
    return make_music_block({}, enabled=False, **_block_overrides(settings))


# ------------------------------------------------------------ fetch state

def load_fetch_state(root: Path) -> dict:
    path = pool_dir(root) / FETCH_STATE_FILE
    if path.is_file():
        try:
            state = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(state, dict):
                return state
        except (OSError, ValueError):
            pass
    return {}


def _save_fetch_state(root: Path, state: dict) -> None:
    directory = pool_dir(root)
    directory.mkdir(parents=True, exist_ok=True)
    (directory / FETCH_STATE_FILE).write_text(
        json.dumps(state, indent=2) + "\n", encoding="utf-8")


def record_fetch_attempt(root: Path, result: dict | None = None,
                         manual: bool = False) -> dict:
    """Record a fetch attempt; zero-yield starts the auto cooldown."""
    state = load_fetch_state(root)
    fetched = 0
    errors: list[str] = []
    if result:
        fetched = len(result.get("fetched") or [])
        errors = [str(e) for e in (result.get("errors") or [])][:10]
    state.update({
        "last_fetch_attempt_at": _now().isoformat(timespec="seconds"),
        "last_fetch_manual": bool(manual),
        "last_fetch_yield": fetched,
        "last_fetch_errors": errors,
        "cooldown_hours": AUTO_FETCH_COOLDOWN_HOURS,
    })
    _save_fetch_state(root, state)
    return state


def auto_fetch_cooldown(root: Path) -> dict:
    """{active, until, remaining_s}: 6h after a zero-yield fetch."""
    state = load_fetch_state(root)
    attempt = state.get("last_fetch_attempt_at")
    if not attempt or state.get("last_fetch_yield"):
        return {"active": False, "until": None, "remaining_s": 0}
    try:
        when = datetime.fromisoformat(str(attempt))
    except ValueError:
        return {"active": False, "until": None, "remaining_s": 0}
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    until = when + timedelta(hours=AUTO_FETCH_COOLDOWN_HOURS)
    remaining = (until - _now()).total_seconds()
    return {"active": remaining > 0,
            "until": until.isoformat(timespec="seconds"),
            "remaining_s": max(0, int(remaining))}


def _default_fetcher(root: Path, n: int, genres) -> dict:
    return get_pool(root).fetch_tracks(
        n=n, genres=list(genres) if genres else None)


def ensure_tracks(root: Path, need: int, settings: dict | None = None,
                  fetcher: Callable | None = None,
                  auto: bool = True) -> dict:
    """Fetch one batch only if the pool is empty (reuse covers need).

    Assignment never consumes a track, so any stored track can
    serve any number of new videos; topping up toward the 100 cap
    is the manual Fetch button's job, in batches respecting the
    NCS allowance. Returns {attempted, fetched, errors, reason,
    available, stored_count, slots_free}.
    """
    root = Path(root)
    settings = settings or load_music_settings(root)
    status = get_pool(root).pool_status()
    stored = status["stored_count"]
    info = {"attempted": False, "fetched": 0, "errors": [],
            "reason": None, "available": stored,
            "stored_count": stored,
            "slots_free": status["slots_free"]}
    if stored > 0:
        return info
    fetch = fetcher or FETCHER_OVERRIDE
    if fetch is None and not (root / "music_pool.py").is_file():
        # Not a real install root (e.g. a test fixture): never reach
        # the network from here.
        info["reason"] = "music pool unavailable (music_pool.py missing)"
        return info
    if auto:
        cooldown = auto_fetch_cooldown(root)
        if cooldown["active"]:
            info["reason"] = (
                "auto-fetch on cooldown until "
                f"{cooldown['until']} (last fetch yielded 0 tracks; "
                "NCS signed-out allowance is 3/day). Use Fetch songs "
                "in the Music tab to try manually.")
            return info
    info["attempted"] = True
    try:
        result = (fetch or _default_fetcher)(
            root, 10, settings.get("music_genres") or None)
    except Exception as exc:  # fetch failure must not block JSONs
        result = {"fetched": [], "errors": [f"fetch failed: {exc}"]}
    record_fetch_attempt(root, result, manual=not auto)
    info["fetched"] = len(result.get("fetched") or [])
    info["errors"] = [str(e) for e in (result.get("errors") or [])][:10]
    after = get_pool(root).pool_status()
    info["available"] = after["stored_count"]
    info["stored_count"] = after["stored_count"]
    info["slots_free"] = after["slots_free"]
    if after["stored_count"] == 0:
        detail = next((e for e in info["errors"]
                       if "allowance" in e or "403" in e),
                      info["errors"][0] if info["errors"]
                      else "no tracks returned")
        info["reason"] = (
            f"music fetch landed {info['fetched']} track(s), pool "
            f"still empty: {detail}")
    return info


# ------------------------------------------------------------ assignment

def assign_for_videos(root: Path, video_ids: list[str],
                      settings: dict | None = None,
                      fetcher: Callable | None = None,
                      music_enabled: bool | None = None,
                      durations: dict | None = None) -> dict:
    """Assign one track per new video id. Returns {video_id: info}.

    info = {enabled, track, block, reason, fetch}. Reuse is allowed
    (same track may serve several videos; usage counts only on
    upload). Each assigned track's intensity profile is ensured
    lazily, then the calm->chaos segment is chosen for the video's
    duration when known. Videos without a track get a disabled
    block + reason; the caller records both.
    """
    root = Path(root)
    settings = settings or load_music_settings(root)
    enabled_default = (settings["music_enabled_default"]
                       if music_enabled is None else bool(music_enabled))
    if not enabled_default:
        return {vid: {"enabled": False, "track": None,
                      "block": disabled_block(settings),
                      "reason": "music turned off (default or this batch)",
                      "fetch": None}
                for vid in video_ids}
    fetch_info = ensure_tracks(root, len(video_ids), settings, fetcher)
    ensure_profiles_async(root)
    pool = get_pool(root)
    results = {}
    for vid in video_ids:
        track = pool.assign_random(vid)
        if track is None:
            reason = fetch_info.get("reason") or (
                "no music tracks stored; fetch songs in the Music "
                "tab, then re-roll/toggle music on for this video")
            results[vid] = {"enabled": False, "track": None,
                            "block": disabled_block(settings),
                            "reason": f"music pending: {reason}",
                            "fetch": fetch_info}
        else:
            track = pool.ensure_profile(track["track_id"]) or track
            block = make_music_block(
                track, duration_s=(durations or {}).get(vid),
                **_block_overrides(settings))
            results[vid] = {"enabled": True, "track": track,
                            "block": block, "reason": None,
                            "fetch": fetch_info}
    return results


def music_manifest_fields(info: dict) -> dict:
    """Manifest/registry music fields for one assignment info dict."""
    block = info.get("block") or {}
    track = info.get("track") or {}
    return {
        "music_track_id": block.get("track_id") or None,
        "music": {
            "enabled": bool(info.get("enabled")),
            "track_id": block.get("track_id") or None,
            "title": block.get("title") or track.get("title"),
            "artist": block.get("artist") or track.get("artist"),
            "source": block.get("source") or track.get("source"),
            "bpm": block.get("bpm"),
            "credit_text": block.get("credit_text") or "",
            "start_offset_s": block.get("start_offset_s"),
            "drop_mode": block.get("drop_mode"),
            "volume_envelope": block.get("volume_envelope"),
            "calm_volume_factor": block.get("calm_volume_factor"),
            "chaos_volume_factor": block.get("chaos_volume_factor"),
            "drop_time_s": block.get("drop_time_s"),
            "calm_score": block.get("calm_score"),
            "chaos_score": block.get("chaos_score"),
            "intensity_ratio": block.get("intensity_ratio"),
            "segment_score": block.get("segment_score"),
            "drop_behaviour": block.get("drop_behaviour"),
            "buildup_s": block.get("buildup_s"),
            "pre_drop_volume_factor": block.get(
                "pre_drop_volume_factor"),
            "post_drop_volume_factor": block.get(
                "post_drop_volume_factor"),
            "post_drop_speed_multiplier": block.get(
                "post_drop_speed_multiplier"),
            "pre_drop_mover_speed_rad_per_s": block.get(
                "pre_drop_mover_speed_rad_per_s"),
            "post_drop_mover_speed_rad_per_s": block.get(
                "post_drop_mover_speed_rad_per_s"),
            "post_drop_speed_ratio": block.get(
                "post_drop_speed_ratio"),
            "calm_multiplier": block.get("calm_multiplier"),
            "chaos_multiplier": block.get("chaos_multiplier"),
            "speed_ramp_s": block.get("speed_ramp_s"),
            "drop_confidence": block.get("drop_confidence"),
            "reason": info.get("reason"),
        },
        "music_reason": info.get("reason"),
    }


def caption_with_credit(caption: str, block: dict | None) -> str:
    return append_credit(caption or "", block or {})


def strip_credit(caption: str, credit_text: str | None) -> str:
    credit = (credit_text or "").strip()
    text = caption or ""
    if credit and credit in text:
        text = text.replace(f"\n\n{credit}", "").replace(credit, "")
    return text.rstrip()


# ------------------------------------------------------------ lifecycle

def _ledger_exists(root: Path) -> bool:
    return (pool_dir(root) / "ledger.json").is_file()


def mark_used(root: Path, video_id: str, track_id: str | None = None):
    """Upload receipt recorded -> upload_count += 1 (idempotent).

    Only an upload receipt counts as usage; creating/rendering a
    video never does. No-op without a pool.
    """
    if not _ledger_exists(root):
        return None
    return get_pool(root).mark_used(video_id, track_id=track_id)


def release(root: Path, video_id: str):
    """Reject/delete/toggle-off -> track back to available."""
    if not _ledger_exists(root):
        return None
    return get_pool(root).release(video_id)


def reroll(root: Path, video_id: str):
    """Re-roll song: different stored track, profile ensured."""
    if not _ledger_exists(root):
        return None
    pool = get_pool(root)
    track = pool.reroll(video_id)
    if track is not None:
        track = pool.ensure_profile(track["track_id"]) or track
    return track


def reroll_segment(root: Path, video_id: str, current_block: dict,
                   duration_s: float | None = None) -> dict:
    """Re-roll segment: same song, next-best calm->chaos segment.

    Ensures the track profile (force-retrying a failed analysis),
    excludes the current offset (and any within 5 s), and returns a
    new music block preserving the current settings. Raises
    ValueError with a clear reason when no profile/segment exists.
    """
    block = music_config(current_block or {})
    track_id = block.get("track_id")
    if not block.get("enabled") or not track_id:
        raise ValueError("no music track assigned to this video")
    if not _ledger_exists(root):
        raise ValueError("music pool unavailable")
    pool = get_pool(root)
    track = pool.ensure_profile(track_id, force=True)
    if track is None:
        raise ValueError(f"track {track_id} is no longer in the pool")
    curve = track.get("intensity_curve") or block.get("intensity_curve")
    if not curve:
        raise ValueError(
            "could not analyse this track's intensity profile "
            f"({track.get('analysis_method') or 'no analysis'}); "
            "segment re-roll unavailable for this song")
    segment = choose_segment(
        curve, beat_times=track.get("beat_times") or block.get("beat_times"),
        duration_s=duration_s,
        drop_target_min_s=float(block["drop_target_min_s"]),
        drop_target_max_s=float(block["drop_target_max_s"]),
        onset_density_curve=(track.get("onset_density_curve")
                             or block.get("onset_density_curve")),
        bass_curve=(track.get("bass_curve")
                    or block.get("bass_curve")),
        exclude_offsets=[float(block.get("start_offset_s") or 0.0)])
    if segment is None:
        raise ValueError(
            "no other calm->chaos segment found in this track; "
            "re-roll the song instead")
    new_block = dict(block)
    # Identity fields always come from the ledger track, never from
    # a possibly stale block (track/offset mismatch guard).
    for key in ("track_id", "title", "artist", "credit_text",
                "source", "file_path"):
        if track.get(key) is not None:
            new_block[key] = track[key]
    if track.get("bpm"):
        new_block["bpm"] = track["bpm"]
    new_block["sync_mode"] = "calm-chaos"
    new_block["drop_mode"] = True
    new_block["intensity_curve"] = curve
    new_block["onset_density_curve"] = (
        track.get("onset_density_curve")
        or block.get("onset_density_curve") or [])
    new_block["bass_curve"] = (
        track.get("bass_curve") or block.get("bass_curve") or [])
    new_block["beat_times"] = (track.get("beat_times")
                               or block.get("beat_times") or [])
    apply_segment(new_block, segment)
    return music_config(new_block)


def segment_for_block(root: Path, current_block: dict,
                      duration_s: float | None = None) -> dict:
    """Best segment for the block's current track (refresh path).

    Like reroll_segment but without excluding the current offset;
    used to upgrade awaiting-review/stale specs that predate
    segment selection. Raises ValueError when impossible.
    """
    block = music_config(current_block or {})
    track_id = block.get("track_id")
    if not block.get("enabled") or not track_id:
        raise ValueError("no music track assigned to this video")
    if not _ledger_exists(root):
        raise ValueError("music pool unavailable")
    pool = get_pool(root)
    track = pool.ensure_profile(track_id)
    if track is None:
        raise ValueError(f"track {track_id} is no longer in the pool")
    curve = track.get("intensity_curve") or block.get("intensity_curve")
    if not curve:
        raise ValueError(
            "could not analyse this track's intensity profile "
            f"({track.get('analysis_method') or 'no analysis'})")
    segment = choose_segment(
        curve, beat_times=track.get("beat_times") or block.get("beat_times"),
        duration_s=duration_s,
        drop_target_min_s=float(block["drop_target_min_s"]),
        drop_target_max_s=float(block["drop_target_max_s"]),
        onset_density_curve=(track.get("onset_density_curve")
                             or block.get("onset_density_curve")),
        bass_curve=(track.get("bass_curve")
                    or block.get("bass_curve")))
    if segment is None:
        raise ValueError("no calm->chaos segment found in this track")
    new_block = dict(block)
    # Identity fields always come from the ledger track, never from
    # a possibly stale block (track/offset mismatch guard).
    for key in ("track_id", "title", "artist", "credit_text",
                "source", "file_path"):
        if track.get(key) is not None:
            new_block[key] = track[key]
    if track.get("bpm"):
        new_block["bpm"] = track["bpm"]
    new_block["sync_mode"] = "calm-chaos"
    new_block["drop_mode"] = True
    new_block["intensity_curve"] = curve
    new_block["onset_density_curve"] = (
        track.get("onset_density_curve")
        or block.get("onset_density_curve") or [])
    new_block["bass_curve"] = (
        track.get("bass_curve") or block.get("bass_curve") or [])
    new_block["beat_times"] = (track.get("beat_times")
                               or block.get("beat_times") or [])
    if not new_block.get("bpm") and track.get("bpm"):
        new_block["bpm"] = track["bpm"]
    apply_segment(new_block, segment)
    return music_config(new_block)


def delete_used(root: Path, confirm: bool = False) -> dict:
    """Adarsh's Delete used songs button ONLY (confirm required)."""
    if confirm is not True:
        raise ValueError(
            "delete-used requires explicit confirmation "
            "({\"confirm\": true}); nothing deleted")
    return get_pool(root).delete_used()


# ------------------------------------------------------------ status/audio

_BEST_SEGMENT_CACHE: dict = {}


def _best_segment_preview(track, settings):
    curve = track.get("intensity_curve") or []
    if not curve:
        return None
    key = (track.get("track_id"), len(curve),
           round(sum(curve), 3), curve[0], curve[-1],
           float(settings.get("music_drop_target_min_s", 11.0)),
           float(settings.get("music_drop_target_max_s", 16.0)))
    if key not in _BEST_SEGMENT_CACHE:
        ranked = score_segments(
            curve, beat_times=track.get("beat_times"),
            drop_target_min_s=key[5], drop_target_max_s=key[6],
            onset_density_curve=track.get("onset_density_curve"),
            bass_curve=track.get("bass_curve"), limit=1)
        _BEST_SEGMENT_CACHE[key] = ranked[0] if ranked else None
    return _BEST_SEGMENT_CACHE[key]


_PROFILE_THREADS: dict = {}
_PROFILE_LOCK = threading.Lock()


def ensure_profiles_async(root: Path) -> bool:
    """Analyse missing intensity profiles in a background thread.

    Tracks fetched before profiles existed sat at "intensity
    pending" forever because analysis only ran on assignment
    (2026-12-23). Dashboard load / pool status now kicks this off
    automatically; assignment still ensures its chosen track
    synchronously. One thread per root; returns True if started
    or already running with pending work.
    """
    root = Path(root)
    try:
        tracks = get_pool(root).pool_status()["tracks"]
    except Exception:
        return False
    pending = [t["track_id"] for t in tracks
               if not t.get("intensity_curve")
               or not t.get("bass_curve")]
    if not pending:
        return False
    key = str(root.resolve()) if root.exists() else str(root)
    with _PROFILE_LOCK:
        thread = _PROFILE_THREADS.get(key)
        if thread is not None and thread.is_alive():
            return True
        def _work():
            pool = get_pool(root)
            for track_id in pending:
                try:
                    pool.ensure_profile(track_id)
                except Exception:
                    pass
        thread = threading.Thread(target=_work, daemon=True,
                                  name="music-profile-analysis")
        _PROFILE_THREADS[key] = thread
        thread.start()
    return True


def pool_status(root: Path, jobs: list | None = None) -> dict:
    root = Path(root)
    analysing = ensure_profiles_async(root)
    status = get_pool(root).pool_status()
    counts = dict(status["counts"])
    counts["archive"] = status["used_on_upload"]
    settings = load_music_settings(root)
    cooldown = auto_fetch_cooldown(root)
    tracks = []
    for track in status["tracks"]:
        item = dict(track)
        item.pop("beat_times", None)  # long; BPM is what the UI shows
        item.pop("onset_density_curve", None)
        item.pop("bass_curve", None)
        item["beat_count"] = len(track.get("beat_times") or [])
        item["profile_ready"] = bool(track.get("intensity_curve"))
        # Best calm->chaos segment preview (cached per track/curve).
        item["best_segment"] = _best_segment_preview(track, settings)
        item["preview_url"] = f"/api/music/audio/{track['track_id']}"
        # Direct check (resolve_audio_path reloads the ledger; with
        # 100 tracks that made dashboard render take seconds).
        _filename = Path(str(track.get("file_path") or "")).name
        item["file_exists"] = bool(
            _filename and (pool_dir(root) / _filename).is_file())
        tracks.append(item)
    fetch_jobs = [j for j in (jobs or [])
                  if j.get("action") == "music_fetch"][:5]
    stored = status["stored_count"]
    return {
        "cap": status["cap"],
        "stored_count": stored,
        "active_count": stored,
        "slots_free": status["slots_free"],
        "free_slots": status["free_slots"],
        "replaceable_count": status["replaceable_count"],
        "counts": counts,
        "available": counts["available"],
        "assigned": counts["assigned"],
        "used": status["used_on_upload"],
        "used_on_upload": status["used_on_upload"],
        "never_uploaded": status["never_uploaded"],
        "total_uploads": status["total_uploads"],
        "archive": counts["archive"],
        # Reuse: every stored track can be assigned again.
        "pool_remaining": stored,
        "can_fetch": status["slots_free"] > 0,
        "fetch_label": (
            f"Fetch songs (batch of 10 toward {status['cap']}; "
            f"{stored} stored, {status['slots_free']} slot"
            f"{'s' if status['slots_free'] != 1 else ''} incl. "
            "replaceable uploaded)"
            if status["slots_free"] > 0
            else f"Pool full ({stored}/{status['cap']} stored, all "
                 "never-uploaded; nothing may be replaced)"),
        "tracks": tracks,
        "settings": settings,
        "fetch_state": load_fetch_state(root),
        "auto_fetch_cooldown": cooldown,
        "fetch_jobs": fetch_jobs,
        "fetch_running": any(j.get("status") in ("queued", "running")
                             for j in fetch_jobs),
        "profile_analysing": analysing,
        "profile_pending": sum(
            1 for t in tracks if not t["profile_ready"]),
        "ncs_allowance_note": NCS_ALLOWANCE_NOTE,
    }

def resolve_audio_path(root: Path, track_id: str) -> Path | None:
    """Pool audio file for a track_id, traversal-guarded.

    Only files recorded in the ledger, resolved inside music_pool/,
    are servable; anything else (../, absolute paths, unknown ids)
    returns None.
    """
    if not track_id or "/" in track_id or "\\" in track_id \
            or track_id in (".", ".."):
        return None
    ledger_path = pool_dir(root) / "ledger.json"
    if not ledger_path.is_file():
        return None
    try:
        ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    track = next((t for t in ledger.get("tracks", [])
                  if t.get("track_id") == track_id), None)
    if track is None:
        return None
    filename = Path(str(track.get("file_path") or "")).name
    if not filename:
        return None
    base = pool_dir(root).resolve()
    candidate = (base / filename).resolve()
    if base not in candidate.parents or not candidate.is_file():
        return None
    return candidate


def should_auto_fetch_on_load(root: Path) -> tuple[bool, str]:
    """Dashboard load: stored pool empty -> fetch a batch (guarded)."""
    root = Path(root)
    if not load_music_settings(root)["music_enabled_default"]:
        return False, "music default off"
    if not (root / "music_pool.py").is_file() and not _ledger_exists(root):
        return False, "music pool unavailable"
    status = get_pool(root).pool_status()
    if status["stored_count"] > 0:
        return False, "pool not empty (reuse covers assignment)"
    cooldown = auto_fetch_cooldown(root)
    if cooldown["active"]:
        return False, f"auto-fetch cooldown until {cooldown['until']}"
    return True, "stored pool empty"
