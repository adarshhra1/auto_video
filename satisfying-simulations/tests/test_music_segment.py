"""Calm->chaos segment selection, sword envelope, reuse + cap 100.

Synthetic curves only; no network, rendering, uploading or deleting
real tracks (replacement is exercised on tmp fake tracks).
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import music_integration as music_int  # noqa: E402
import music_pool as mp  # noqa: E402
import review_server  # noqa: E402
from sse.music import (  # noqa: E402
    build_mix_command, choose_segment, make_music_block,
    music_config, music_speed_multiplier, score_segments,
    section_multiplier)
from test_music_dashboard import _ledger, _music_root, _track, _write_pool  # noqa: E402
from test_review_server import Server, _post  # noqa: E402

BEATS = [i * 0.5 for i in range(400)]


def calm_chaos_curve():
    # Quiet intro, loud drop at 40 s, quiet again at 100 s.
    return [0.15] * 40 + [0.85] * 60 + [0.2] * 40


# -- scorer -----------------------------------------------------------------

def test_scorer_picks_calm_then_chaos_drop_in_range():
    seg = choose_segment(calm_chaos_curve(), BEATS)
    assert seg is not None
    assert 11.0 <= seg["drop_time_s"] <= 16.0
    # Drop lands on the loud section starting at 40 s.
    assert abs(seg["start_offset_s"] + seg["drop_time_s"] - 40.0) <= 1.0
    assert seg["calm_score"] < 0.3 < seg["chaos_score"]
    assert seg["intensity_ratio"] > 2.5


def test_scorer_penalises_silence_and_already_high_start():
    # Silence then chaos scores worse than calm music then chaos.
    silent = [0.0] * 40 + [0.85] * 60
    calm = calm_chaos_curve()
    assert (score_segments(calm, BEATS)[0]["segment_score"]
            > score_segments(silent, BEATS)[0]["segment_score"])
    # A track that starts loud and stays loud has no good segment:
    # best ratio stays near 1.
    loud = [0.85] * 120
    best = score_segments(loud, BEATS)[0]
    assert best["intensity_ratio"] < 1.2
    assert best["segment_score"] < score_segments(calm, BEATS)[0][
        "segment_score"]


def test_scorer_drop_range_custom_and_short_curve():
    seg = choose_segment(calm_chaos_curve(), BEATS,
                         drop_target_min_s=5.0, drop_target_max_s=8.0)
    assert 5.0 <= seg["drop_time_s"] <= 8.0
    assert choose_segment([0.5] * 10, BEATS) is None
    assert score_segments([], BEATS) == []


def test_reroll_segment_excludes_current_offset():
    curve = calm_chaos_curve()
    first = choose_segment(curve, BEATS)
    second = choose_segment(
        curve, BEATS, exclude_offsets=[first["start_offset_s"]])
    assert second is not None
    assert abs(second["start_offset_s"] - first["start_offset_s"]) >= 5.0
    ranked = score_segments(curve, BEATS)
    assert all(abs(a["start_offset_s"] - b["start_offset_s"]) >= 5.0
               for i, a in enumerate(ranked) for b in ranked[i + 1:])


def test_offset_alignment_drop_on_beat_and_audio_trim():
    beats = [0.37 + i * 0.47 for i in range(300)]
    seg = choose_segment(calm_chaos_curve(), beats)
    drop_song = seg["start_offset_s"] + seg["drop_time_s"]
    assert min(abs(drop_song - b) for b in beats) < 1e-6
    block = make_music_block({
        "track_id": "ncs:x", "file_path": "music_pool/x.mp3",
        "bpm": 128.0, "beat_times": beats,
        "intensity_curve": calm_chaos_curve()})
    assert block["start_offset_s"] == seg["start_offset_s"]
    assert block["drop_time_s"] == seg["drop_time_s"]
    cmd = build_mix_command("ffmpeg", Path("clicks.wav"),
                            Path("song.mp3"), Path("out.wav"), 25.0,
                            music_config(block))
    joined = " ".join(cmd)
    assert f"atrim=start={block['start_offset_s']:.6f}" in joined
    # Short fade-in at video start only; drop is not faded.
    assert "afade=t=in:st=0:d=0.300000" in joined


def test_make_music_block_drop_mode_off_keeps_legacy_offset():
    block = make_music_block({
        "track_id": "ncs:x", "file_path": "music_pool/x.mp3",
        "bpm": 128.0, "beat_times": [22.7, 23.2, 23.7, 24.2],
        "intensity_curve": calm_chaos_curve()}, drop_mode=False)
    assert block["drop_time_s"] is None
    assert block["start_offset_s"] == 22.6  # late-first-beat rule


# -- sword envelope -----------------------------------------------------------

def _block():
    return make_music_block({
        "track_id": "ncs:x", "file_path": "music_pool/x.mp3",
        "bpm": 120.0, "beat_times": BEATS,
        "intensity_curve": calm_chaos_curve()})


def test_section_multiplier_calm_below_one_chaos_above():
    block = _block()
    drop = block["drop_time_s"]
    calm = section_multiplier(block, 2.0)
    chaos = section_multiplier(block, drop + 5.0)
    assert 0.5 < calm < 1.0
    assert chaos == 2.6  # >=4x calm 0.65 (2026-12-24)
    # Ramp is smooth and monotonic across the drop.
    values = [section_multiplier(block, drop - 1.0 + i * 0.25)
              for i in range(9)]
    assert values == sorted(values)
    assert values[0] < values[-1]


def test_speed_multiplier_beat_drop_flat_4x_no_pulse():
    block = _block()
    drop = block["drop_time_s"]
    # Beat-drop: no pulse on speed; flat post = 4x flat pre.
    beat_after = min(b - block["start_offset_s"] for b in BEATS
                     if b - block["start_offset_s"] > drop + 2)
    peak = music_speed_multiplier(block, beat_after, 1.0)
    trough = music_speed_multiplier(block, beat_after + 0.45, 1.0)
    assert peak == trough == 2.6
    # Calm section on a beat is slower than chaos section on a beat.
    beat_calm = min(b - block["start_offset_s"] for b in BEATS
                    if b - block["start_offset_s"] > 2)
    assert music_speed_multiplier(block, beat_calm, 1.0) < peak
    # Drop mode off: pulse only, calm/chaos identical shape.
    off = dict(block, drop_mode=False, drop_time_s=None)
    assert section_multiplier(off, 2.0) == 1.0
    assert section_multiplier(off, drop + 5.0) == 1.0


# -- reuse / usage accounting / cap ------------------------------------------

def _pool(tmp_path, tracks):
    _write_pool(tmp_path, tracks)
    return mp.MusicPool(pool_dir=tmp_path / "music_pool")


def test_assignment_reuse_does_not_count_usage(tmp_path):
    pool = _pool(tmp_path, [_track(1)])
    a = pool.assign_random("v1", seed=1)
    b = pool.assign_random("v2", seed=2)  # same song again: allowed
    assert a["track_id"] == b["track_id"]
    assert a["upload_count"] == 0
    assert sorted(b["assigned_videos"]) == ["v1", "v2"]
    # Upload of v1 counts once; v2 pending assignment survives.
    used = pool.mark_used("v1")
    assert used["upload_count"] == 1
    assert used["assigned_videos"] == ["v2"]
    assert pool.mark_used("v1")["upload_count"] == 1  # idempotent
    # Releasing v2 does not un-count the upload.
    pool.release("v2")
    track = pool.get_track(a["track_id"])
    assert track["upload_count"] == 1
    assert track["uploaded_video_ids"] == ["v1"]
    assert track["status"] == "used"
    # And it can be assigned yet again.
    assert pool.assign_random("v3")["track_id"] == a["track_id"]


def test_cap_100_replacement_only_uploaded_lru(tmp_path):
    tracks = [_track(i) for i in range(100)]
    # Two uploaded tracks: old-most-used vs recent.
    tracks[3].update(upload_count=5, uploaded_video_ids=["a"] * 0 + ["x1"],
                     last_uploaded_at="2026-01-01T00:00:00+00:00",
                     used_at="2026-01-01T00:00:00+00:00", status="used")
    tracks[7].update(upload_count=1, uploaded_video_ids=["x2"],
                     last_uploaded_at="2026-06-01T00:00:00+00:00",
                     used_at="2026-06-01T00:00:00+00:00", status="used")
    pool = _pool(tmp_path, tracks)
    assert pool.pool_status()["slots_free"] == 2  # replaceable only
    # Store directly (fetch HTTP is covered elsewhere): one new
    # track replaces the least-recently-uploaded used track.
    pool._last_replaced = []
    ledger = pool.load()
    new = pool._store_track(ledger, {
        "track_id": "ncs:new", "title": "New", "artist": "A",
        "source": "ncs", "source_url": None, "credit_text": "c",
        "licence": "NCS", "genre": "house", "bpm_hint": 120.0},
        b"ID3" + b"n" * 60000)
    assert new["track_id"] == "ncs:new"
    assert pool._last_replaced == ["ncs:fake-3"]
    after = pool.load()
    assert len(after["tracks"]) == 100
    ids = {t["track_id"] for t in after["tracks"]}
    assert "ncs:fake-3" not in ids and "ncs:fake-7" in ids
    assert after["deleted_history"][-1]["reason"] == "replaced_beyond_cap"
    # Never-uploaded tracks are all still there.
    assert sum(1 for t in after["tracks"]
               if t["upload_count"] == 0) == 99


def test_cap_full_never_uploaded_refuses_fetch(tmp_path):
    pool = _pool(tmp_path, [_track(i) for i in range(100)])
    result = pool.fetch_tracks(n=10, seed=1)
    assert result["refused"] is True
    assert "never-uploaded" in result["errors"][0]
    assert len(pool.load()["tracks"]) == 100


def test_ensure_profile_lazy(tmp_path):
    track = _track(1)
    track["intensity_curve"] = []
    track["onset_density_curve"] = []
    track["profile_version"] = None
    _write_pool(tmp_path, [track])
    calls = []

    def analyse(path):
        calls.append(path)
        return {"bpm": 128.0, "beat_times": BEATS,
                "duration_s": 120.0, "method": "fake",
                "intensity_curve": calm_chaos_curve(),
                "onset_density_curve": [1.0] * 140,
                "profile_version": 1}

    pool = mp.MusicPool(pool_dir=tmp_path / "music_pool",
                        analyse_fn=analyse)
    out = pool.ensure_profile(track["track_id"])
    assert out["intensity_curve"] == calm_chaos_curve()
    assert len(calls) == 1
    pool.ensure_profile(track["track_id"])  # cached, no re-analyse
    assert len(calls) == 1


# -- dashboard endpoints -------------------------------------------------------

def test_reroll_segment_endpoint(tmp_path):
    root = _music_root(tmp_path, 2)
    with Server(root) as srv:
        status, _, body = _post(srv, "/api/create-jsons", {
            "count": 1, "seed_name": "delta", "date": "2026-12-24"})
        assert status == 200, body
        created = json.loads(body)["created"][0]
        name = created["name"]
        before = created["music"]
        assert before["drop_time_s"] is not None
        status, _, body = _post(srv, "/api/music/reroll-segment",
                                {"name": name})
        assert status == 200, body
        data = json.loads(body)
        assert data["segment"]["start_offset_s"] != before["start_offset_s"]
        assert abs(data["segment"]["start_offset_s"]
                   - before["start_offset_s"]) >= 5.0
        assert 11.0 <= data["segment"]["drop_time_s"] <= 16.0
        # Same song, usage untouched.
        assert data["music"]["track_id"] == before["track_id"]
        assert _ledger(root)["tracks"][0]["upload_count"] == 0


def test_refresh_segments_updates_awaiting_keeps_decision(tmp_path):
    root = _music_root(tmp_path, 1)
    with Server(root) as srv:
        status, _, body = _post(srv, "/api/create-jsons", {
            "count": 1, "seed_name": "delta", "date": "2026-12-24"})
        assert status == 200, body
        name = json.loads(body)["created"][0]["name"]
    # Simulate a pre-segment spec: strip segment fields.
    manifest = json.loads((root / "batch_videos/batches/2026-12-24"
                           / "manifest.json").read_text())
    spec_path = Path(manifest["variants"][0]["spec_path"])
    spec = json.loads(spec_path.read_text())
    for key in ("drop_time_s", "calm_score", "chaos_score",
                "intensity_ratio", "segment_score", "segment_rank",
                "intensity_curve", "onset_density_curve"):
        spec["music"][key] = None if key != "intensity_curve" else []
        if key == "onset_density_curve":
            spec["music"][key] = []
    spec["music"]["start_offset_s"] = 0.0
    spec_path.write_text(json.dumps(spec, indent=2))
    result = review_server.refresh_music_segments(root)
    assert result["updated"] == [name], result
    spec = json.loads(spec_path.read_text())
    assert spec["music"]["drop_time_s"] is not None
    assert spec["music"]["intensity_curve"]
    # Second run: already segmented, skipped.
    result = review_server.refresh_music_segments(root)
    assert result["updated"] == [] and name in result["skipped"]


def test_music_settings_drop_roundtrip(tmp_path):
    root = _music_root(tmp_path, 1)
    with Server(root) as srv:
        status, _, body = _post(srv, "/api/music/settings", {
            "music_drop_mode": False, "music_calm_multiplier": 0.7,
            "music_chaos_multiplier": 1.5,
            "music_drop_target_min_s": 10,
            "music_drop_target_max_s": 15})
        assert status == 200, body
        saved = json.loads(body)["settings"]
        assert saved["music_drop_mode"] is False
        assert saved["music_calm_multiplier"] == 0.7
        # Chaos raised to >=4x calm (0.7*4=2.8), 2026-12-24.
        assert saved["music_chaos_multiplier"] == 2.8
        status, _, _ = _post(srv, "/api/music/settings", {
            "music_drop_target_min_s": 20,
            "music_drop_target_max_s": 10})
        assert status == 400
