"""Loudness QC: limiter ceiling, auto-remediation, job/manifest match.

Regression 2026-12-23: sword-slower-5 loudnorm TP=-2.0 delivered
-1.32 dBTP AAC, QC failed at -1.5, Jobs said done / Home Failed.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from sse.export import exporter  # noqa: E402


def test_limiter_filter_ceiling():
    f = exporter.limiter_filter(-2.3)
    assert "alimiter=limit=0.767" in f
    assert "level=false" in f


def test_loudness_failure_classifier():
    assert exporter._is_loudness_failure(
        ["true peak -1.32 dBTP above target -1.50 dBTP"])
    assert not exporter._is_loudness_failure(["video codec vp9 != h264"])
    assert not exporter._is_loudness_failure(
        ["true peak -1.0 dBTP above target -1.50 dBTP", "no audio stream"])
    assert not exporter._is_loudness_failure([])


def _ffmpeg():
    return os.environ.get("SATISFYING_FFMPEG", "ffmpeg")


@pytest.mark.skipif(not Path("/usr/bin/ffmpeg").exists()
                    and not os.environ.get("SATISFYING_FFMPEG"),
                    reason="ffmpeg unavailable")
def test_synthetic_loud_track_passes_qc(tmp_path, monkeypatch):
    monkeypatch.setenv("SATISFYING_FFMPEG", _ffmpeg())
    monkeypatch.setenv("SATISFYING_FFPROBE",
                       os.environ.get("SATISFYING_FFPROBE", "ffprobe")
                       if Path("/usr/bin/ffprobe").exists() else "ffprobe")
    # paths.py requires env path exists; resolve absolute
    import shutil
    monkeypatch.setenv("SATISFYING_FFMPEG", shutil.which("ffmpeg"))
    monkeypatch.setenv("SATISFYING_FFPROBE", shutil.which("ffprobe"))
    video = tmp_path / "video_only.mp4"
    audio = tmp_path / "audio.wav"
    out = tmp_path / "out.mp4"
    subprocess.run([shutil.which("ffmpeg"), "-y", "-loglevel", "error",
                    "-f", "lavfi", "-i",
                    "color=c=black:s=1080x1920:r=30:d=8",
                    "-vf", "format=yuv420p,setparams="
                    "color_primaries=bt709:color_trc=bt709:colorspace=bt709",
                    "-c:v", "libx264", "-profile:v", "high",
                    "-color_primaries", "bt709",
                    "-color_trc", "bt709", "-colorspace", "bt709",
                    str(video)], check=True)
    # Loud track: pink-noise bed + full-scale click transients with
    # calm->chaos gain ramp (0.35 -> 1.0), peaks at ~0 dBFS.
    subprocess.run([shutil.which("ffmpeg"), "-y", "-loglevel", "error",
                    "-f", "lavfi", "-i",
                    "anoisesrc=color=pink:sample_rate=48000:"
                    "duration=8:amplitude=0.9",
                    "-f", "lavfi", "-i",
                    r"aevalsrc=0.99*sin(2*PI*3000*t)*"
                    r"exp(-40*mod(t\,0.25)):s=48000:d=8",
                    "-filter_complex",
                    "[0:a][1:a]amix=inputs=2:normalize=0,"
                    r"volume=0.35+0.65*min(1\,t/4):eval=frame,"
                    "alimiter=limit=0.99:level=false[a]",
                    "-map", "[a]", "-ac", "2", str(audio)], check=True)
    spec = {"export": {"fps": 30, "audio_bitrate_bps": 192000},
            "simulation": {"audio": {"loudness_target_lufs": -14.0,
                                     "true_peak_max_dbtp": -1.5,
                                     "aac_bitrate_bps": 192000}}}
    report = exporter.mux_master(video, audio, out, spec)
    assert report["written"], report
    assert report["verify"]["passed"], report["verify"]["errors"]
    assert report["verify"]["true_peak_dbtp"] <= -1.45
    assert out.is_file()


def test_runner_render_only_failure_returns_nonzero():
    src = (ROOT / "batch_videos" / "runner.py").read_text()
    assert 'render.get("status") == "failed"' in src
    # check runs before render_only upload-gate block
    assert src.index('error: render failed for') < src.index(
        'if args.only and not args.render_only:')


def test_dashboard_render_job_checks_manifest():
    src = (ROOT / "review_server.py").read_text()
    assert "def render_receipt_ok" in src
    assert 'job["action"] == "render"' in src
    assert "render did not complete" in src


def test_auto_remediation_reencodes_up_to_three_attempts(tmp_path, monkeypatch):
    monkeypatch.setattr(exporter, "_loudnorm_measure",
                        lambda *a, **k: {"input_i": -16.0, "input_tp": 0.0,
                                         "input_lra": 15.0,
                                         "input_thresh": -27.0,
                                         "target_offset": -1.8})
    monkeypatch.setattr(exporter, "select_aac_encoder", lambda: "aac")
    monkeypatch.setattr(exporter, "ffmpeg_encoder_names",
                        lambda: frozenset({"aac"}))
    monkeypatch.setattr(exporter, "ffmpeg_bin", lambda: "ffmpeg")
    calls = []

    def fake_run(cmd, capture_output, text):
        calls.append(cmd)
        Path(cmd[-1]).write_bytes(b"mp4")
        return subprocess.CompletedProcess(cmd, 0, "", "")
    monkeypatch.setattr(exporter.subprocess, "run", fake_run)
    verdicts = iter([
        {"passed": False,
         "errors": ["true peak -1.23 dBTP above target -1.50 dBTP"],
         "true_peak_dbtp": -1.23, "loudness_lufs": -13.89},
        {"passed": False,
         "errors": ["true peak -1.40 dBTP above target -1.50 dBTP"],
         "true_peak_dbtp": -1.40, "loudness_lufs": -13.7},
        {"passed": True, "errors": [], "true_peak_dbtp": -2.4,
         "loudness_lufs": -14.1},
    ])
    monkeypatch.setattr(exporter, "verify_export",
                        lambda *a, **k: next(verdicts))
    spec = {"export": {}, "simulation": {"audio": {}}}
    report = exporter.mux_master(tmp_path / "v.mp4", tmp_path / "a.wav",
                                 tmp_path / "out.mp4", spec)
    assert report["written"] and report["remediated"]
    assert report["attempt"] == 3 and len(calls) == 3
    assert [a["ceiling_dbtp"] for a in report["attempts"]] == [-2.5, -3.5, -4.5]
    assert report["loudnorm_target"]["true_peak_dbtp"] == -4.5
    # limiter margin 1.2 dB under ceiling, at 48 kHz delivery rate
    assert "aresample=48000,alimiter=limit=0.518" in " ".join(calls[2])
    assert exporter.LIMITER_MARGIN_DB >= 1.0
    assert exporter.MAX_MUX_ATTEMPTS == 3


def test_temp_render_artifacts_never_become_cards(tmp_path):
    sys.path.insert(0, str(ROOT))
    import registry as reg
    assert reg.is_temp_artifact("asset-showcase-x.tmp.mp4")
    assert reg.is_temp_artifact("asset-showcase-x.tmp")
    assert reg.is_temp_artifact("x.render-tmp.json")
    assert not reg.is_temp_artifact("asset-showcase-x.mp4")
    assert not reg.is_temp_artifact("asset-showcase-x")
    exports = tmp_path / "runs" / "2026-12-23_x" / "exports"
    exports.mkdir(parents=True)
    (exports / "x.mp4").write_bytes(b"mp4")
    (exports / "x.tmp.mp4").write_bytes(b"partial")
    (exports / "y.render-tmp.mp4").write_bytes(b"partial")
    entries = reg.scan(tmp_path)
    assert "x" in entries
    assert not any(reg.is_temp_artifact(n) for n in entries)
    merged = reg.merge({"z.tmp": {"youtube": {"status": "uploaded"}}}, entries)
    assert "z.tmp" not in merged
    server = (ROOT / "review_server.py").read_text()
    assert "reg.is_temp_artifact(name)" in server
