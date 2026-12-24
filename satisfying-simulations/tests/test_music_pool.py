"""Tests for music_pool. Fake HTTP only -- no network."""
import json
import math
import struct
import sys
import wave
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import music_pool as mp  # noqa: E402


def fake_mp3(tag: bytes) -> bytes:
    # ID3 header + padding; distinct bytes per tag so sha256 differs.
    return b"ID3" + tag * 40000


def ncs_listing(slugs_genres):
    objs = ",".join(
        '{"slug":"%s","path":"/%s","artistLinks":[{"name":"A","href":"/artist/a"}],"title":"T","g":"%s","b":128}' % (s, s, g)
        for s, g in slugs_genres)
    return f"<html><script>[{objs}]</script></html>".encode()


def ncs_track_page(slug, title="Song " , artist="Artist", genre="House"):
    title = title + slug
    ld = {
        "@context": "https://schema.org",
        "@graph": [{
            "@type": "MusicRecording",
            "url": f"https://ncs.io/{slug}",
            "name": title,
            "byArtist": [{"@type": "MusicGroup", "name": artist}],
            "genre": genre,
            "description": f"{title} is a {genre} track. 128 BPM, A minor.",
            "audio": {"@type": "AudioObject",
                      "contentUrl": f"https://audio.ncs.io/{slug}/original-x.mp3"},
        }],
    }
    credit = (f"Song: {artist} - {title} [NCS Release]\n"
              "Music provided by NoCopyrightSounds\n"
              f"Free Download/Stream: https://ncs.io/{slug}")
    return (f'<html><script type="application/ld+json">{json.dumps(ld)}</script>'
            f"<pre>{credit}</pre></html>").encode()


class FakeHTTP:
    """Routes URL -> (status, headers, body) or callable. Records calls."""

    def __init__(self, routes):
        self.routes = routes
        self.calls = []

    def __call__(self, url, headers, timeout):
        self.calls.append(url)
        assert "User-Agent" in headers
        for prefix, resp in self.routes.items():
            if url.startswith(prefix):
                return resp(url) if callable(resp) else resp
        return 404, {}, b"not found"


def make_pool(tmp_path, routes, analyse=None):
    return mp.MusicPool(
        pool_dir=tmp_path / "music_pool",
        http_get=FakeHTTP(routes),
        analyse_fn=analyse or (lambda p: {
            "bpm": 128.0, "beat_times": [i * 0.469 for i in range(200)],
            "duration_s": 180.0, "method": "fake",
            "intensity_curve": [0.15] * 60 + [0.85] * 120,
            "onset_density_curve": [1.0] * 60 + [6.0] * 120,
            "profile_version": 1}),
        sleep_fn=lambda s: None, rate_limit_s=0)


def ncs_routes(slugs, fail_downloads=(), same_bytes=False):
    listing = ncs_listing([(s, "House") for s in slugs])

    def track(url):
        slug = url.rsplit("/", 1)[-1]
        return 200, {"content-type": "text/html"}, ncs_track_page(slug)

    def download(url):
        slug = url.rsplit("/", 1)[-1]
        if slug in fail_downloads:
            return 429, {"content-type": "text/html"}, b"daily limit"
        body = fake_mp3(b"same") if same_bytes else fake_mp3(slug.encode())
        return 200, {"content-type": "audio/mpeg"}, body

    return {
        "https://ncs.io/free-music/": (200, {}, listing),
        "https://ncs.io/api/download/": download,
        "https://ncs.io/": track,
        "https://pixabay.com/": (403, {}, b"bot wall"),
    }


def seed_ledger(pool, n_available=0, n_used=0):
    ledger = pool.load()
    for i in range(n_available + n_used):
        status = "available" if i < n_available else "used"
        ledger["tracks"].append({
            "track_id": f"ncs:old{i}", "title": f"Old {i}", "artist": "A",
            "source": "ncs", "source_url": f"https://ncs.io/old{i}",
            "credit_text": "credit", "licence": "NCS",
            "file_path": f"music_pool/old{i}.mp3", "sha256": f"{i:064d}",
            "bpm": 120.0, "beat_times": [0.0, 0.5], "duration_s": 100.0,
            "status": status, "assigned_video": None,
            "downloaded_at": "2026-01-01T00:00:00+00:00",
            "used_at": None, "genre": "House"})
    pool.save(ledger)
    return ledger


# -- cap --------------------------------------------------------------------

def test_fetch_refuses_when_pool_full_no_network(tmp_path):
    pool = make_pool(tmp_path, ncs_routes(["a1", "a2"]))
    assert mp.CAP == 100
    seed_ledger(pool, n_available=100)  # all never-uploaded: no replace
    result = pool.fetch_tracks(n=10, seed=1)
    assert result["refused"] is True
    assert result["fetched"] == []
    assert "never-uploaded" in result["errors"][0]
    assert pool.http_get.calls == []  # no network at all when full
    assert pool.active_count() == 100


def test_fetch_never_exceeds_cap(tmp_path):
    slugs = [f"s{i}" for i in range(10)]
    pool = make_pool(tmp_path, ncs_routes(slugs))
    seed_ledger(pool, n_available=99)
    result = pool.fetch_tracks(n=10, seed=7, sources=("ncs",))
    assert len(result["fetched"]) == 1  # only one slot free
    assert pool.active_count() == 100
    assert result["seed"] == 7
    ledger = pool.load()
    assert ledger["fetch_log"][-1]["seed"] == 7


def test_fetch_ten_from_empty_and_track_fields(tmp_path):
    slugs = [f"s{i}" for i in range(12)]
    pool = make_pool(tmp_path, ncs_routes(slugs))
    result = pool.fetch_tracks(n=10, seed=3, sources=("ncs",))
    assert len(result["fetched"]) == 10
    assert pool.active_count() == 10
    track = result["fetched"][0]
    assert set(track.keys()) == set(mp.TRACK_FIELDS)
    assert track["status"] == "available"
    assert track["bpm"] == 128.0
    assert track["beat_times"][:3] == [0.0, 0.469, 0.938]
    assert track["upload_count"] == 0
    assert track["assigned_videos"] == []
    assert len(track["intensity_curve"]) == 180
    assert track["duration_s"] == 180.0
    assert "Music provided by NoCopyrightSounds" in track["credit_text"]
    assert track["file_path"].startswith("music_pool/")
    assert (tmp_path / track["file_path"]).exists()
    assert len(track["sha256"]) == 64


# -- dedupe + partial failure ------------------------------------------------

def test_dedupe_against_history_track_id(tmp_path):
    pool = make_pool(tmp_path, ncs_routes(["old0", "new1"]))
    seed_ledger(pool, n_used=1)  # ncs:old0 used: still deduped forever
    result = pool.fetch_tracks(n=10, seed=1, sources=("ncs",))
    ids = [t["track_id"] for t in result["fetched"]]
    assert ids == ["ncs:new1"]
    assert result["skipped"] >= 1


def test_dedupe_by_sha256(tmp_path):
    pool = make_pool(tmp_path, ncs_routes(["x1", "x2"], same_bytes=True))
    result = pool.fetch_tracks(n=10, seed=1, sources=("ncs",))
    assert len(result["fetched"]) == 1  # second identical bytes skipped
    assert result["skipped"] >= 1


def test_fetch_partial_failure(tmp_path):
    slugs = ["ok1", "bad1", "ok2"]
    pool = make_pool(tmp_path, ncs_routes(slugs, fail_downloads={"bad1"}))
    result = pool.fetch_tracks(n=10, seed=1, sources=("ncs",))
    assert sorted(t["track_id"] for t in result["fetched"]) == ["ncs:ok1", "ncs:ok2"]
    assert any("bad1" in e for e in result["errors"])
    assert pool.active_count() == 2


def test_pixabay_fallback_blocked_is_partial_not_fatal(tmp_path):
    pool = make_pool(tmp_path, ncs_routes(["only1"]))
    result = pool.fetch_tracks(n=10, seed=1)  # ncs + pixabay (403)
    assert len(result["fetched"]) == 1
    assert any("pixabay" in e for e in result["errors"])


def test_pixabay_parser_json_ld():
    page = ('<script type="application/ld+json">'
            '{"@type":"MusicRecording","name":"Beat","author":{"name":"DJ"},'
            '"audio":{"contentUrl":"https://cdn.pixabay.com/audio/x.mp3"}}'
            "</script>")
    info = mp.parse_pixabay_track_page(page, "https://pixabay.com/music/beat-1/")
    assert info["title"] == "Beat"
    assert info["artist"] == "DJ"
    assert info["content_url"].endswith("x.mp3")


def test_ncs_parsers():
    info = mp.parse_ncs_track_page(ncs_track_page("abc").decode(), "abc")
    assert info["title"] == "Song abc"
    assert info["artist"] == "Artist"
    assert info["genre"] == "House"
    assert info["bpm_hint"] == 128.0
    assert info["download_url"] == "https://ncs.io/api/download/abc"
    assert "https://ncs.io/abc" in info["credit_text"]
    cands = mp.parse_ncs_listing(
        ncs_listing([("a", "House"), ("b", "Drum & Bass")]).decode())
    assert [(c["slug"], c["genre"]) for c in cands] == [
        ("a", "House"), ("b", "Drum & Bass")]


# -- lifecycle ----------------------------------------------------------------

def test_assign_release_reroll_mark_used(tmp_path):
    pool = make_pool(tmp_path, ncs_routes(["t1", "t2", "t3"]))
    pool.fetch_tracks(n=3, seed=1, sources=("ncs",))

    track = pool.assign_random("video-1", seed=5)
    assert track["status"] == "assigned"
    assert track["assigned_video"] == "video-1"
    # Idempotent: same video gets same track, no second slot consumed.
    assert pool.assign_random("video-1", seed=99)["track_id"] == track["track_id"]
    assert pool.pool_status()["counts"] == {"available": 2, "assigned": 1, "used": 0}

    rerolled = pool.reroll("video-1", seed=5)
    assert rerolled["track_id"] != track["track_id"]
    assert rerolled["status"] == "assigned"

    released = pool.release("video-1")
    assert released["track_id"] == rerolled["track_id"]
    assert released["status"] == "available"
    assert pool.release("video-1") is None

    again = pool.assign_random("video-2", seed=5)
    # Assignment does not count as usage.
    assert again["upload_count"] == 0
    used = pool.mark_used("video-2")
    assert used["track_id"] == again["track_id"]
    assert used["status"] == "used"
    assert used["used_at"] and used["last_uploaded_at"]
    assert used["upload_count"] == 1
    assert used["uploaded_video_ids"] == ["video-2"]
    assert used["assigned_videos"] == []
    # Idempotent: a second platform/retry does not double-count.
    assert pool.mark_used("video-2")["upload_count"] == 1
    # Stored count is unchanged by upload; file is kept; reuse allowed.
    assert pool.active_count() == 3
    assert (tmp_path / used["file_path"]).exists()
    # Selection spreads across least-uploaded first, but once every
    # track has been uploaded the same song comes round again.
    for vid in ("video-3", "video-4"):
        pool.assign_random(vid, seed=1)
        pool.mark_used(vid)
    reused = pool.assign_random("video-5", seed=1)
    assert reused["upload_count"] == 1  # a previously uploaded song
    pool.release("video-5")
    assert pool.get_track(used["track_id"])["upload_count"] == 1


def test_assign_none_when_empty_and_reroll_keeps_only_track(tmp_path):
    pool = make_pool(tmp_path, ncs_routes(["solo"]))
    assert pool.assign_random("v") is None
    pool.fetch_tracks(n=1, seed=1, sources=("ncs",))
    only = pool.assign_random("v", seed=1)
    assert pool.reroll("v", seed=2)["track_id"] == only["track_id"]


def test_delete_used_keeps_tombstone_for_dedupe(tmp_path):
    pool = make_pool(tmp_path, ncs_routes(["d1"]))
    pool.fetch_tracks(n=1, seed=1, sources=("ncs",))
    pool.assign_random("v", seed=1)
    used = pool.mark_used("v")
    path = tmp_path / used["file_path"]
    assert path.exists()
    out = pool.delete_used()
    assert out["deleted_files"] == 1
    assert out["removed_tracks"] == 1
    assert not path.exists()
    ledger = pool.load()
    assert ledger["tracks"] == []
    assert ledger["deleted_history"][0]["track_id"] == "ncs:d1"
    # Same song is not re-downloaded after deletion.
    result = pool.fetch_tracks(n=1, seed=1, sources=("ncs",))
    assert result["fetched"] == []


def test_import_manual_pack_cap_and_dedupe(tmp_path):
    pack = tmp_path / "pack"
    pack.mkdir()
    (pack / "StreamBeats One.mp3").write_bytes(fake_mp3(b"one"))
    (pack / "StreamBeats Two.mp3").write_bytes(fake_mp3(b"two"))
    (pack / "notes.txt").write_text("ignore me")
    pool = make_pool(tmp_path, {})
    seed_ledger(pool, n_available=99)
    out = pool.import_manual_pack(pack, genre="electronic")
    assert len(out["imported"]) == 1  # cap: one slot
    assert out["imported"][0]["source"] == "streambeats"
    assert pool.active_count() == 100
    # Source files untouched.
    assert (pack / "StreamBeats One.mp3").exists()


def test_ledger_atomic_no_tmp_left(tmp_path):
    pool = make_pool(tmp_path, ncs_routes(["a"]))
    pool.fetch_tracks(n=1, seed=1, sources=("ncs",))
    leftovers = list((tmp_path / "music_pool").glob("*.tmp"))
    assert leftovers == []
    json.loads((tmp_path / "music_pool" / "ledger.json").read_text())


# -- beat analysis --------------------------------------------------------------

def test_analyse_beats_synthetic_click_track(tmp_path):
    """120 BPM click track -> bpm near 120, beats on the grid. Needs ffmpeg."""
    import shutil
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg not available")
    sr, bpm_true, dur = 22050, 120.0, 20.0
    period = 60.0 / bpm_true
    path = tmp_path / "clicks.wav"
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        frames = bytearray()
        for i in range(int(sr * dur)):
            t = i / sr
            phase = t % period
            # Short decaying 180 Hz thump at each beat, accent every 4.
            amp = math.exp(-phase * 30) * (1.0 if int(t / period) % 4 == 0 else 0.7)
            val = int(12000 * amp * math.sin(2 * math.pi * 180 * t))
            frames += struct.pack("<h", max(-32767, min(32767, val)))
        wf.writeframes(bytes(frames))
    out = mp.analyse_beats(str(path))
    assert out["duration_s"] == pytest.approx(dur, abs=0.2)
    assert out["bpm"] is not None
    # Accept 120 or a metrical multiple (60/240) -- envelope inputs for the
    # sword just need a consistent grid.
    assert any(abs(out["bpm"] - b) < 4 for b in (60, 120, 240)), out
    assert len(out["beat_times"]) >= 10
    assert out["beat_times"] == sorted(out["beat_times"])
    gaps = [b - a for a, b in zip(out["beat_times"], out["beat_times"][1:])]
    assert all(0.2 < g < 1.2 for g in gaps)
    assert len(out["intensity_curve"]) >= 19
    assert all(0.0 <= v <= 1.0 for v in out["intensity_curve"])
    assert len(out["onset_density_curve"]) == len(out["intensity_curve"])


def test_ncs_download_206_full_range_accepted(tmp_path):
    routes = ncs_routes(["r1"])
    orig = routes["https://ncs.io/api/download/"]
    routes["https://ncs.io/api/download/"] = lambda url: (
        206, {"content-type": "audio/mpeg",
              "content-range": "bytes 0-999/1000"}, orig(url)[2])
    pool = make_pool(tmp_path, routes)
    result = pool.fetch_tracks(n=1, seed=1, sources=("ncs",))
    assert len(result["fetched"]) == 1
