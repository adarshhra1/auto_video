"""Regression: no fixed duration/payoff window; human render errors.

2026-12-23: bounce-strong-2 rendered fine at 14.267s but export
verify failed it for duration outside [16.5, 27.5], and runner
reported error as lone '}' (last stdout line of JSON report).
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))


def test_failure_record_extracts_json_errors():
    from batch_videos.runner import _failure_record
    out = ('== Export and verify MP4 ==\n{\n  "verify": {\n'
           '    "passed": false,\n    "errors": [\n'
           '      "duration 14.267s outside export range [16.5, 27.5]"\n'
           '    ]\n  }\n}\n')
    rec = _failure_record(subprocess.CompletedProcess([], 1, stdout=out, stderr=""))
    assert "duration 14.267s" in rec["error"]
    assert rec["error"] != "}"


def test_failure_record_prefers_exception_line():
    from batch_videos.runner import _failure_record
    rec = _failure_record(subprocess.CompletedProcess(
        [], 1, stdout="{\n}\n", stderr="ValueError: boom happened\n"))
    assert rec["error"] == "ValueError: boom happened"


def test_verify_duration_range_is_warning_only(tmp_path, monkeypatch):
    import sse.export.verify as verify
    fake = tmp_path / "v.mp4"
    fake.write_bytes(b"\x00" * 64)
    monkeypatch.setattr(verify, "probe", lambda p: {
        "format": {"format_name": "mov,mp4", "duration": "14.267"},
        "streams": [
            {"codec_type": "video", "codec_name": "h264", "profile": "High",
             "width": 1080, "height": 1920, "pix_fmt": "yuv420p",
             "sample_aspect_ratio": "1:1", "r_frame_rate": "30/1",
             "avg_frame_rate": "30/1", "field_order": "progressive",
             "color_space": "bt709", "color_primaries": "bt709",
             "color_transfer": "bt709"},
            {"codec_type": "audio", "codec_name": "aac", "profile": "LC",
             "sample_rate": "48000", "channels": 2, "bit_rate": "192000"},
        ]})
    monkeypatch.setattr(verify, "top_level_boxes", lambda p: ["ftyp", "moov", "mdat"])
    monkeypatch.setattr(verify, "full_decode", lambda p: (True, ""))
    monkeypatch.setattr(verify, "measure_loudness", lambda p: (-14.0, -2.0, ""))
    spec = {"export": {"duration_seconds_range": [16.5, 27.5]},
            "simulation": {"audio": {"true_peak_max_dbtp": -1.5}}}
    report = verify.verify_export(fake, spec)
    assert report["passed"], report["errors"]
    assert any("advisory" in w for w in report["warnings"])
