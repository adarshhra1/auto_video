"""2026-12-23 live dashboard/music fixes."""
import json, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import music_integration as music_int
import review_server as rs
from sse.music import make_music_block, music_config
from sse.validation.spec import MUSIC_SYNC_MODES


def test_calm_chaos_default_and_migration(tmp_path):
    assert rs.DEFAULT_SETTINGS["music_sync_mode"] == "calm-chaos"
    assert music_int.DEFAULT_MUSIC_SETTINGS["music_sync_mode"] == "calm-chaos"
    assert "calm-chaos" in MUSIC_SYNC_MODES
    (tmp_path / "dashboard_settings.json").write_text(json.dumps(
        {"music_sync_mode": "pulse", "music_drop_mode": True}))
    assert rs.load_settings(tmp_path)["music_sync_mode"] == "calm-chaos"
    assert music_int.load_music_settings(tmp_path)["music_sync_mode"] == "calm-chaos"
    saved = rs.save_settings(tmp_path, {"music_sync_mode": "pulse"})
    assert saved["music_sync_mode"] == "pulse"
    assert rs.load_settings(tmp_path)["music_sync_mode"] == "pulse"


def test_calm_chaos_block_segment():
    track = {"track_id": "ncs:x", "title": "X", "artist": "A",
             "credit_text": "c", "source": "ncs",
             "file_path": "music_pool/x.mp3", "bpm": 120,
             "beat_times": [i * 0.5 for i in range(240)],
             "intensity_curve": [0.15] * 40 + [0.85] * 80,
             "onset_density_curve": [1.0] * 40 + [6.0] * 80}
    block = make_music_block(track, sync_mode="calm-chaos")
    assert block["drop_mode"] is True
    assert block["drop_time_s"] is not None
    assert music_config(block)["sync_mode"] == "calm-chaos"


def test_instagram_unknown_normalized():
    entry = {"youtube": {"status": "unknown"},
             "instagram": {"status": "unknown"}}
    html = rs._upload_status(entry, ig_ready=False)
    assert "Instagram: blocked (Meta OAuth)" in html
    assert "YouTube: not uploaded" in html
    assert "unknown" not in html
    assert "Instagram: not uploaded" in rs._upload_status(entry, True)


def test_audio_preview_metadata_duration():
    html = rs._audio_preview_html("ncs:x", 142.2)
    assert 'preload="metadata"' in html
    assert "2:22" in html


def test_jobs_history_persists(tmp_path):
    def runner(argv, cwd, job=None):
        return 0, "ok\n"
    q = rs.JobQueue(tmp_path, command_runner=runner)
    job = q._enqueue(q._new_job("render", "vid-1", [(["true"], tmp_path)]))
    for _ in range(50):
        if q.jobs[job["id"]]["status"] == "done":
            break
        time.sleep(0.05)
    assert q.jobs[job["id"]]["status"] == "done"
    q2 = rs.JobQueue(tmp_path, command_runner=runner)
    assert q2.jobs[job["id"]]["status"] == "done"
    assert "ok" in q2.jobs[job["id"]]["log"]
