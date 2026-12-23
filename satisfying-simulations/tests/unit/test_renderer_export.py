"""Renderer protocol, export verification, and FFmpeg/FFprobe tests."""
from __future__ import annotations

import gzip
import hashlib
import json
import struct
import subprocess
from pathlib import Path

import pytest

from sse.audio.synth import synthesize_audio
from sse.bake.baker import canonical_state_hash
from sse.export.exporter import mux_master, select_aac_encoder, video_encode_args
from sse.export.verify import (
    full_decode,
    measure_loudness,
    probe,
    top_level_boxes,
    verify_export,
)
from sse.paths import ffmpeg_bin, ffprobe_bin
from sse.rendering.renderer import RenderError, render_from_bake


def _write_minimal_bake(run_dir) -> None:
    baked = run_dir / "baked"
    baked.mkdir(parents=True, exist_ok=True)
    frames = []
    for index in range(3):
        x = 540.0 + index * 30.0
        frames.append({
            "frame_index": index,
            "step_index": index * 16,
            "time_s": round(index / 30.0, 6),
            "state": "post_burst" if index == 2 else "running",
            "entity_count": 1,
            "fill_ratio": 0.001063,
            "blade_angle": -1.3 + index * 0.05,
            "event_range": [0, 0],
            "entities": [
                {
                    "id": "e0",
                    "generation": index,
                    "radius": 15.0,
                    "x": x,
                    "y": 960.0,
                    "vx": 10.0,
                    "vy": -5.0,
                    "angle": 0.0,
                }
            ],
        })
    meta = {
        "bake_version": 2,
        "run_id": "renderer-test",
        "seed": 1,
        "spec_sha256": "test",
        "fps": 30,
        "frame_count": len(frames),
        "duration_seconds": round(len(frames) / 30.0, 6),
        "precision_decimals": 6,
        "state_hash": canonical_state_hash(frames),
        "event_log_sha256": "event-hash",
        "event_count": 0,
        "loop_transition": {
            "type": "fade_to_frame0",
            "seconds": 0.4,
            "frames": 12,
            "presentation_only": True,
            "after_physical_payoff_hold": True,
        },
    }
    (baked / "bake.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    with gzip.open(baked / "frames.jsonl.gz", "wt", encoding="utf-8") as handle:
        for frame in frames:
            handle.write(json.dumps(frame, sort_keys=True, separators=(",", ":")) + "\n")
    (run_dir / "events.jsonl").write_text("", encoding="utf-8")


def _write_test_theme(run_dir) -> None:
    (run_dir / "theme.py").write_text(
        '''"""Minimal theme used only to test the renderer protocol."""
from PIL import ImageDraw


class Theme:
    def __init__(self, spec, meta, events):
        self.spec = spec

    def draw_frame(self, image, frame):
        draw = ImageDraw.Draw(image)
        draw.rectangle([0, 0, image.width, image.height], fill=(7, 9, 12))
        scale = image.width / 1080.0
        cx, cy = 540.0 * scale, 960.0 * scale
        r = 300.0 * scale
        draw.ellipse([cx - r, cy - r, cx + r, cy + r], outline=(212, 163, 115), width=max(1, int(8 * scale)))
        for entity in frame["entities"]:
            ex = entity["x"] * scale
            ey = entity["y"] * scale
            er = entity["radius"] * scale
            draw.ellipse([ex - er, ey - er, ex + er, ey + er], fill=(242, 232, 207))
''',
        encoding="utf-8",
    )


def _sha(path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_renderer_failure_preserves_bake_then_renders_with_theme(tmp_path, template_spec) -> None:
    run_dir = tmp_path / "run"
    _write_minimal_bake(run_dir)
    paths = [
        run_dir / "baked" / "bake.json",
        run_dir / "baked" / "frames.jsonl.gz",
        run_dir / "events.jsonl",
    ]
    before = {path: _sha(path) for path in paths}
    out = run_dir / "exports" / "preview.mp4"

    # Missing theme (Gate 2 assets not delivered) fails cleanly, no output.
    with pytest.raises(RenderError, match="theme module not found"):
        render_from_bake(run_dir, out, template_spec, preview=True)
    assert not out.exists()
    assert {path: _sha(path) for path in paths} == before

    # Fix the render problem only: add theme.py and rerun without re-baking.
    _write_test_theme(run_dir)
    report = render_from_bake(run_dir, out, template_spec, preview=True)
    assert report["baked_frame_count"] == 3
    assert report["fade_frame_count"] == 12
    assert report["frame_count"] == 15
    assert report["duration_seconds"] == pytest.approx(0.5)
    assert report["blank_frames_detected"] == 0
    assert out.exists() and out.stat().st_size > 0
    assert {path: _sha(path) for path in paths} == before

    info = probe(out)
    video = next(s for s in info["streams"] if s["codec_type"] == "video")
    assert video["codec_name"] == "h264"
    assert video["profile"] == "High"
    assert video["width"] == 720 and video["height"] == 1280
    assert video["pix_fmt"] == "yuv420p"
    assert video["r_frame_rate"] == "30/1"
    boxes = top_level_boxes(out)
    assert boxes.index("moov") < boxes.index("mdat")

    # Full verifier runs end-to-end and correctly fails preview resolution and
    # missing audio while confirming the rest of the media properties.
    report = verify_export(out, template_spec)
    assert report["passed"] is False
    assert report["video"]["codec_name"] == "h264"
    assert report["video"]["profile"] == "High"
    assert any("resolution 720x1280" in err for err in report["errors"])
    assert any("no audio stream" in err for err in report["errors"])


def test_renderer_rejects_uniform_blank_frames(tmp_path, template_spec) -> None:
    run_dir = tmp_path / "run"
    _write_minimal_bake(run_dir)
    (run_dir / "theme.py").write_text(
        "from PIL import ImageDraw\n"
        "class Theme:\n"
        "    def __init__(self, spec, meta, events): pass\n"
        "    def draw_frame(self, image, frame):\n"
        "        ImageDraw.Draw(image).rectangle([0, 0, image.width, image.height], fill=(0, 0, 0))\n",
        encoding="utf-8",
    )
    out = run_dir / "exports" / "blank.mp4"
    with pytest.raises(RenderError, match="uniform/blank"):
        render_from_bake(run_dir, out, template_spec, preview=True)
    assert not out.exists()
    assert not list(out.parent.glob("*.render-tmp.mp4"))


def test_video_encode_args_match_export_contract(template_spec) -> None:
    args = video_encode_args(template_spec)
    joined = " ".join(args)
    assert "libx264" in args
    assert "-profile:v high" in joined
    assert "-pix_fmt yuv420p" in joined
    assert "-crf 19" in joined
    assert "-r 30" in joined
    assert "+faststart" in joined
    for flag in ("bt709",):
        assert args.count(flag) == 3


def test_top_level_boxes_parser(tmp_path) -> None:
    path = tmp_path / "fake.mp4"
    data = b""
    for box_type, payload in ((b"ftyp", b"isom" + b"\0" * 8), (b"moov", b"mvhd"), (b"mdat", b"data")):
        data += struct.pack(">I4s", 8 + len(payload), box_type) + payload
    path.write_bytes(data)
    assert top_level_boxes(path) == ["ftyp", "moov", "mdat"]


def test_verify_export_missing_and_empty_files(tmp_path) -> None:
    missing = verify_export(tmp_path / "missing.mp4")
    assert missing["passed"] is False
    assert "does not exist" in missing["errors"][0]
    empty = tmp_path / "empty.mp4"
    empty.write_bytes(b"")
    assert verify_export(empty)["passed"] is False


def test_ffmpeg_export_ffprobe_verification_properties(tmp_path, template_spec) -> None:
    """Encode a tiny synthetic 1 s clip with the required codecs/flags and
    confirm FFprobe/full-decode/loudness verification parses real media."""
    clip = tmp_path / "probe.mp4"
    cmd = [
        ffmpeg_bin(), "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", "color=c=black:s=1080x1920:r=30:d=1",
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=1",
        "-c:v", "libx264", "-preset", "veryfast", "-profile:v", "high",
        "-pix_fmt", "yuv420p", "-crf", "19", "-r", "30",
        "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
        "-movflags", "+faststart", "-shortest", str(clip),
    ]
    subprocess.run(cmd, check=True)
    info = probe(clip)
    video = next(s for s in info["streams"] if s["codec_type"] == "video")
    audio = next(s for s in info["streams"] if s["codec_type"] == "audio")
    assert video["codec_name"] == "h264" and video["profile"] == "High"
    assert video["width"] == 1080 and video["height"] == 1920
    assert video["pix_fmt"] == "yuv420p"
    assert audio["codec_name"] == "aac"
    assert int(audio["sample_rate"]) == 48000 and int(audio["channels"]) == 2
    ok, err = full_decode(clip)
    assert ok, err
    loudness, peak, loudness_err = measure_loudness(clip)
    assert loudness is not None and peak is not None, loudness_err

    report = verify_export(clip, template_spec)
    assert report["passed"] is False
    # Only the duration window and loudness target are expected to fail for a
    # 1 s synthetic sine clip; codec/profile/resolution/fps/pix_fmt/audio
    # properties, faststart, and full decode must all pass.
    for err_text in report["errors"]:
        assert "duration" in err_text or "loudness" in err_text, err_text
    assert report["video"]["profile"] == "High"
    assert report["video"]["width"] == 1080 and report["video"]["height"] == 1920
    assert report["video"]["pix_fmt"] == "yuv420p"
    assert report["audio"]["codec_name"] == "aac"
    boxes = report["faststart_boxes"]
    assert boxes.index("moov") < boxes.index("mdat")
    # FFprobe binary is repo-local and usable.
    assert "ffprobe" in ffprobe_bin()


def test_mux_master_loudnorm_and_aac_stream_properties(tmp_path) -> None:
    """Exercise the two-pass loudnorm mux path and verify AAC-LC stereo 48 kHz."""
    spec = json.loads(
        (Path(__file__).resolve().parents[2] / "specs" / "templates" / "default_sword_splitter.json")
        .read_text(encoding="utf-8")
    )
    video = tmp_path / "video-only.mp4"
    subprocess.run(
        [
            ffmpeg_bin(), "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", "color=c=black:s=1080x1920:r=30:d=1.5",
            "-c:v", "libx264", "-preset", "veryfast", "-profile:v", "high",
            "-pix_fmt", "yuv420p", "-crf", "19", "-r", "30",
            "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709",
            "-movflags", "+faststart", str(video),
        ],
        check=True,
    )
    events = [
        {
            "run_id": "mux-test", "seed": 1, "time_s": round(0.1 + i * 0.12, 3),
            "type": "split", "accepted": True,
            "position_before": [300 + i * 20, 960], "generation": i % 4,
        }
        for i in range(10)
    ]
    events.append({
        "run_id": "mux-test", "seed": 1, "time_s": 1.2, "type": "burst",
        "accepted": True, "position_before": [540, 960], "generation": 4,
    })
    wav = tmp_path / "audio.wav"
    synthesize_audio(
        events, 1.5, spec["simulation"]["audio"], seed=1, out_wav=wav,
        event_map_path=tmp_path / "audio_map.json",
    )
    out = tmp_path / "master.mp4"
    report = mux_master(video, wav, out, spec, verify=False)
    assert report["audio_encoder"] == select_aac_encoder()
    assert report["audio_bitrate_bps"] == 192000
    info = probe(out)
    audio = next(s for s in info["streams"] if s["codec_type"] == "audio")
    video_stream = next(s for s in info["streams"] if s["codec_type"] == "video")
    assert audio["codec_name"] == "aac"
    assert str(audio["profile"]).lower() == "lc"
    assert int(audio["sample_rate"]) == 48000 and int(audio["channels"]) == 2
    if report["audio_encoder"] == "aac_at":
        assert 155000 <= int(audio["bit_rate"]) <= 197000
    assert video_stream["codec_name"] == "h264"
    assert video_stream["profile"] == "High" and video_stream["pix_fmt"] == "yuv420p"
    loudness, peak, err = measure_loudness(out)
    assert loudness is not None and peak is not None, err
    # Muxed clip verifies structurally; only the expected 1.5 s duration and
    # short-clip loudness target fail the full 33-55 s spec verifier.
    verified = verify_export(out, spec)
    for err_text in verified["errors"]:
        assert "duration" in err_text or "loudness" in err_text, err_text
    boxes = verified["faststart_boxes"]
    assert boxes.index("moov") < boxes.index("mdat")

    # A verification failure must not write the target or replace an existing
    # valid export (the short clip legitimately fails duration/loudness here).
    prior = out.read_bytes()
    failed = mux_master(video, wav, out, spec, verify=True)
    assert failed["written"] is False
    assert failed["verify"]["passed"] is False
    assert out.read_bytes() == prior
    fresh_target = tmp_path / "verify-failed.mp4"
    failed_fresh = mux_master(video, wav, fresh_target, spec, verify=True)
    assert failed_fresh["written"] is False
    assert not fresh_target.exists()
    assert not list(tmp_path.glob("*.tmp.mp4"))
