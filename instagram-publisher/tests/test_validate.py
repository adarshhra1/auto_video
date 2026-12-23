from __future__ import annotations

import struct
from pathlib import Path

from instagram_publisher import validate as validate_module
from instagram_publisher.validate import (
    inspect_mp4_structure,
    validate_caption,
    validate_cover,
    validate_video,
)


def _box(box_type: bytes, payload: bytes = b"") -> bytes:
    return struct.pack(">I", 8 + len(payload)) + box_type + payload


def _valid_probe() -> dict:
    return {
        "format": {
            "format_name": "mov,mp4,m4a,3gp,3g2,mj2",
            "duration": "30.0",
            "size": "5000000",
            "bit_rate": "1200000",
        },
        "streams": [
            {
                "codec_type": "video",
                "codec_name": "h264",
                "width": 1080,
                "height": 1920,
                "pix_fmt": "yuv420p",
                "field_order": "progressive",
                "avg_frame_rate": "30/1",
                "r_frame_rate": "30/1",
                "bit_rate": "1000000",
            },
            {
                "codec_type": "audio",
                "codec_name": "aac",
                "channels": 2,
                "sample_rate": "48000",
                "bit_rate": "128000",
            },
        ],
    }


def _make_video(tmp_path: Path, name: str = "reel.mp4") -> Path:
    path = tmp_path / name
    path.write_bytes(
        _box(b"ftyp", b"isom")
        + _box(b"moov", _box(b"mvhd", b"\x00" * 8))
        + _box(b"mdat", b"\x00" * 16)
    )
    return path


def test_inspect_mp4_structure_detects_faststart_and_edit_list(tmp_path: Path) -> None:
    good = tmp_path / "good.mp4"
    elst = _box(b"elst", b"\x00" * 16)
    edts = _box(b"edts", elst)
    trak = _box(b"trak", edts)
    moov = _box(b"moov", trak)
    good.write_bytes(_box(b"ftyp", b"isom") + moov + _box(b"mdat", b"\x00"))
    info = inspect_mp4_structure(good)
    assert info["moov_before_mdat"] is True
    assert info["has_edit_list"] is True

    bad = tmp_path / "bad.mp4"
    bad.write_bytes(_box(b"ftyp", b"isom") + _box(b"mdat", b"\x00") + moov)
    info_bad = inspect_mp4_structure(bad)
    assert info_bad["moov_before_mdat"] is False


def test_validate_video_accepts_valid_metadata(tmp_path: Path, monkeypatch) -> None:
    path = _make_video(tmp_path)
    monkeypatch.setattr(validate_module, "run_ffprobe", lambda *a, **k: _valid_probe())
    monkeypatch.setattr(
        validate_module,
        "inspect_mp4_structure",
        lambda *a, **k: {"boxes": ["ftyp", "moov", "mdat"], "moov_before_mdat": True},
    )
    result = validate_video(path, ffprobe_path=tmp_path / "ffprobe")
    assert result["ok"] is True
    assert result["errors"] == []
    assert result["info"]["width"] == 1080
    assert result["info"]["height"] == 1920


def test_validate_video_rejects_bad_media_fields(tmp_path: Path, monkeypatch) -> None:
    path = _make_video(tmp_path)
    probe = _valid_probe()
    probe["streams"][0].update(
        {
            "codec_name": "vp9",
            "pix_fmt": "yuv444p",
            "field_order": "tt",
            "width": 3840,
            "height": 2160,
            "avg_frame_rate": "120/1",
            "r_frame_rate": "120/1",
        }
    )
    probe["streams"][1].update({"codec_name": "mp3", "channels": 6, "sample_rate": "96000"})
    probe["format"]["duration"] = "1.0"
    monkeypatch.setattr(validate_module, "run_ffprobe", lambda *a, **k: probe)
    monkeypatch.setattr(
        validate_module,
        "inspect_mp4_structure",
        lambda *a, **k: {"boxes": ["ftyp", "mdat", "moov"], "moov_before_mdat": False},
    )
    result = validate_video(path, ffprobe_path=tmp_path / "ffprobe")
    assert result["ok"] is False
    joined = " ".join(result["errors"])
    assert "codec" in joined
    assert "4:2:0" in joined
    assert "interlaced" in joined
    assert "Frame rate" in joined
    assert "Duration" in joined
    assert "Audio codec" in joined
    assert "moov atom" in joined


def test_validate_video_requires_audio_stream(tmp_path: Path, monkeypatch) -> None:
    path = _make_video(tmp_path)
    probe = _valid_probe()
    probe["streams"] = [probe["streams"][0]]
    monkeypatch.setattr(validate_module, "run_ffprobe", lambda *a, **k: probe)
    monkeypatch.setattr(
        validate_module,
        "inspect_mp4_structure",
        lambda *a, **k: {"boxes": ["ftyp", "moov", "mdat"], "moov_before_mdat": True},
    )
    result = validate_video(path, ffprobe_path=tmp_path / "ffprobe")
    assert result["ok"] is False
    assert any("No audio stream" in item for item in result["errors"])


def test_validate_caption_limits() -> None:
    assert validate_caption("hello #world @friend")["ok"] is True
    too_long = "x" * 2201
    assert validate_caption(too_long)["ok"] is False
    too_many_tags = " ".join(f"#tag{i}" for i in range(31))
    assert validate_caption(too_many_tags)["ok"] is False
    too_many_mentions = " ".join(f"@user{i}" for i in range(21))
    assert validate_caption(too_many_mentions)["ok"] is False


def test_validate_cover_accepts_jpeg(tmp_path: Path) -> None:
    try:
        from PIL import Image
    except ImportError:
        return
    path = tmp_path / "cover.jpg"
    Image.new("RGB", (108, 192), color=(10, 20, 30)).save(path, format="JPEG")
    result = validate_cover(path)
    assert result["ok"] is True
    assert result["info"]["width"] == 108

    bad = tmp_path / "cover.png"
    Image.new("RGB", (108, 192), color=(10, 20, 30)).save(bad, format="PNG")
    bad_result = validate_cover(bad)
    assert bad_result["ok"] is False
