"""Local video, cover, and caption validation for Instagram Reels."""

from __future__ import annotations

import json
import re
import struct
import subprocess
from fractions import Fraction
from pathlib import Path
from typing import Any

from .config import resolve_ffprobe_path

MAX_VIDEO_BYTES = 300 * 1024 * 1024
MAX_COVER_BYTES = 8 * 1024 * 1024
MAX_CAPTION_CHARS = 2200
MAX_HASHTAGS = 30
MAX_MENTIONS = 20
MAX_VIDEO_BITRATE = 25_000_000
RECOMMENDED_AUDIO_BITRATE = 128_000
MIN_DURATION_SECONDS = 3.0
MAX_DURATION_SECONDS = 15 * 60.0
MIN_FPS = 23.0
MAX_FPS = 60.0
MAX_WIDTH = 1920

HASHTAG_RE = re.compile(r"(?<!\w)#[\w]+", re.UNICODE)
MENTION_RE = re.compile(r"(?<!\w)@[\w.]+", re.UNICODE)


def _new_result() -> dict[str, Any]:
    return {"ok": True, "errors": [], "warnings": [], "info": {}}


def _finish(result: dict[str, Any], *, strict: bool = False) -> dict[str, Any]:
    errors = result["errors"]
    warnings = result["warnings"]
    result["ok"] = not errors and not (strict and warnings)
    return result


def _parse_rate(value: str | None) -> float | None:
    if not value:
        return None
    try:
        if "/" in value:
            numerator, denominator = value.split("/", 1)
            denominator_value = float(denominator)
            if denominator_value == 0:
                return None
            return float(numerator) / denominator_value
        return float(value)
    except (TypeError, ValueError, ZeroDivisionError):
        return None


def _parse_float(value: Any) -> float | None:
    try:
        if value is None or value == "":
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _parse_int(value: Any) -> int | None:
    try:
        if value is None or value == "":
            return None
        return int(float(value))
    except (TypeError, ValueError):
        return None


def run_ffprobe(path: Path, ffprobe_path: Path | None = None) -> dict[str, Any]:
    probe = Path(ffprobe_path) if ffprobe_path else resolve_ffprobe_path()
    if not probe.is_file():
        raise RuntimeError(
            f"Repo-local ffprobe not found at {probe}; set FFPROBE_PATH or use .venv/bin/ffprobe"
        )
    command = [
        str(probe),
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(path),
    ]
    completed = subprocess.run(
        command,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "").strip()[:800]
        raise RuntimeError(f"ffprobe failed (exit {completed.returncode}): {detail}")
    try:
        return json.loads(completed.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"ffprobe returned invalid JSON: {exc}") from exc


def _iter_boxes(
    data: bytes,
    start: int,
    end: int,
) -> list[tuple[str, int, int, int]]:
    """Return (type, offset, size, header_size) for boxes in data[start:end]."""

    boxes: list[tuple[str, int, int, int]] = []
    cursor = start
    while cursor + 8 <= end:
        size = struct.unpack(">I", data[cursor : cursor + 4])[0]
        box_type = data[cursor + 4 : cursor + 8].decode("latin-1")
        header_size = 8
        if size == 1:
            if cursor + 16 > end:
                break
            size = struct.unpack(">Q", data[cursor + 8 : cursor + 16])[0]
            header_size = 16
        elif size == 0:
            size = end - cursor
        if size < header_size or cursor + size > end:
            break
        boxes.append((box_type, cursor, size, header_size))
        cursor += size
    return boxes


def read_top_level_boxes(path: Path) -> list[tuple[str, int, int]]:
    """Read top-level ISO BMFF boxes without loading the whole video."""

    boxes: list[tuple[str, int, int]] = []
    file_size = path.stat().st_size
    with path.open("rb") as handle:
        offset = 0
        while offset + 8 <= file_size:
            handle.seek(offset)
            header = handle.read(16)
            if len(header) < 8:
                break
            size = struct.unpack(">I", header[:4])[0]
            box_type = header[4:8].decode("latin-1")
            header_size = 8
            if size == 1:
                if len(header) < 16:
                    break
                size = struct.unpack(">Q", header[8:16])[0]
                header_size = 16
            elif size == 0:
                size = file_size - offset
            if size < header_size or offset + size > file_size:
                break
            boxes.append((box_type, offset, size))
            offset += size
    return boxes


def _find_boxes(
    data: bytes,
    start: int,
    end: int,
    target: str,
    *,
    depth: int = 0,
) -> list[int]:
    """Recursively find target box offsets inside common MP4 container boxes."""

    if depth > 8:
        return []
    container_types = {
        "moov",
        "trak",
        "edts",
        "mdia",
        "minf",
        "stbl",
        "dinf",
        "udta",
        "mvex",
        "moof",
        "traf",
        "mfra",
    }
    found: list[int] = []
    for box_type, offset, size, header_size in _iter_boxes(data, start, end):
        if box_type == target:
            found.append(offset)
        elif box_type in container_types:
            found.extend(
                _find_boxes(
                    data,
                    offset + header_size,
                    offset + size,
                    target,
                    depth=depth + 1,
                )
            )
    return found


def inspect_mp4_structure(path: Path) -> dict[str, Any]:
    """Inspect faststart order and edit-list presence for MP4/MOV files."""

    info: dict[str, Any] = {
        "boxes": [],
        "moov_before_mdat": None,
        "has_edit_list": None,
        "has_elst_box": None,
    }
    try:
        boxes = read_top_level_boxes(path)
    except OSError as exc:
        info["structure_error"] = str(exc)
        return info
    info["boxes"] = [box_type for box_type, _, _ in boxes]
    moov_offsets = [offset for box_type, offset, _ in boxes if box_type == "moov"]
    mdat_offsets = [offset for box_type, offset, _ in boxes if box_type == "mdat"]
    if moov_offsets and mdat_offsets:
        info["moov_before_mdat"] = min(moov_offsets) < min(mdat_offsets)
    if moov_offsets:
        try:
            with path.open("rb") as handle:
                handle.seek(moov_offsets[0] + 8)
                # The moov box can be large but is normally small metadata.
                moov_size = next(
                    size
                    for box_type, offset, size in boxes
                    if box_type == "moov" and offset == moov_offsets[0]
                )
                payload = handle.read(max(0, moov_size - 8))
            elst_offsets = _find_boxes(payload, 0, len(payload), "elst")
            info["has_elst_box"] = bool(elst_offsets)
            info["has_edit_list"] = bool(elst_offsets)
        except OSError as exc:
            info["structure_error"] = str(exc)
    return info


def validate_video(
    video_path: Path | str,
    *,
    ffprobe_path: Path | str | None = None,
    strict: bool = False,
) -> dict[str, Any]:
    result = _new_result()
    path = Path(video_path).expanduser()
    info = result["info"]
    info["path"] = str(path)
    if not path.exists():
        result["errors"].append(f"Video file not found: {path}")
        return _finish(result, strict=strict)
    if not path.is_file():
        result["errors"].append(f"Video path is not a file: {path}")
        return _finish(result, strict=strict)
    try:
        file_size = path.stat().st_size
    except OSError as exc:
        result["errors"].append(f"Video file is not readable: {exc}")
        return _finish(result, strict=strict)
    info["size_bytes"] = file_size
    if file_size <= 0:
        result["errors"].append("Video file is empty")
    if file_size > MAX_VIDEO_BYTES:
        result["errors"].append(
            f"Video is {file_size / (1024 * 1024):.1f} MB; Reels API limit is 300 MB"
        )
    suffix = path.suffix.lower()
    if suffix not in {".mp4", ".mov"}:
        result["errors"].append("Container must be MP4 or MOV (.mp4/.mov)")

    try:
        probe_data = run_ffprobe(path, Path(ffprobe_path) if ffprobe_path else None)
    except Exception as exc:
        result["errors"].append(str(exc))
        return _finish(result, strict=strict)

    fmt = probe_data.get("format", {}) or {}
    streams = probe_data.get("streams", []) or []
    format_name = str(fmt.get("format_name", "")).lower()
    info["format_name"] = format_name
    if "mp4" not in format_name and "mov" not in format_name:
        result["errors"].append(
            f"ffprobe container {format_name!r} is not MP4/MOV"
        )
    duration = _parse_float(fmt.get("duration"))
    if duration is None:
        video_stream = next(
            (s for s in streams if s.get("codec_type") == "video"), None
        )
        duration = _parse_float(video_stream.get("duration")) if video_stream else None
    info["duration_seconds"] = duration
    if duration is None:
        result["errors"].append("Could not determine video duration")
    elif not (MIN_DURATION_SECONDS <= duration <= MAX_DURATION_SECONDS):
        result["errors"].append(
            f"Duration {duration:.2f}s outside Reels range "
            f"{MIN_DURATION_SECONDS:.0f}s..{MAX_DURATION_SECONDS:.0f}s"
        )

    video_stream = next(
        (s for s in streams if s.get("codec_type") == "video"), None
    )
    if video_stream is None:
        result["errors"].append("No video stream found")
    else:
        codec = str(video_stream.get("codec_name", "")).lower()
        info["video_codec"] = codec
        if codec not in {"h264", "hevc"}:
            result["errors"].append(
                f"Video codec {codec!r} not supported; use H.264 or HEVC"
            )
        width = _parse_int(video_stream.get("width"))
        height = _parse_int(video_stream.get("height"))
        info["width"] = width
        info["height"] = height
        if not width or not height:
            result["errors"].append("Could not determine video dimensions")
        else:
            if width > MAX_WIDTH:
                result["errors"].append(
                    f"Video width {width}px exceeds max width {MAX_WIDTH}px"
                )
            aspect = width / height
            info["aspect_ratio"] = round(aspect, 6)
            if not (0.01 <= aspect <= 10.0):
                result["errors"].append(
                    f"Aspect ratio {aspect:.4f} outside accepted range 0.01..10"
                )
            if abs(aspect - (9 / 16)) > 0.02:
                result["warnings"].append(
                    f"Aspect ratio {width}x{height} is not 9:16 (recommended for Reels)"
                )
        pix_fmt = str(video_stream.get("pix_fmt", "")).lower()
        info["pix_fmt"] = pix_fmt
        if "420" not in pix_fmt:
            result["errors"].append(
                f"Pixel format {pix_fmt!r} must be 4:2:0 chroma subsampling"
            )
        field_order = str(video_stream.get("field_order", "") or "").lower()
        info["field_order"] = field_order
        if field_order in {"tt", "bb", "tb", "bt"}:
            result["errors"].append(
                f"Video is interlaced (field_order={field_order}); progressive scan required"
            )
        elif field_order not in {"progressive", "unknown", ""}:
            result["warnings"].append(
                f"Unrecognized field_order {field_order!r}; verify progressive scan"
            )
        avg_rate = _parse_rate(video_stream.get("avg_frame_rate"))
        raw_rate = _parse_rate(video_stream.get("r_frame_rate"))
        info["fps"] = round(avg_rate, 3) if avg_rate else None
        if avg_rate is None or raw_rate is None:
            result["errors"].append("Could not determine frame rate")
        else:
            if not (MIN_FPS <= avg_rate <= MAX_FPS):
                result["errors"].append(
                    f"Frame rate {avg_rate:.2f} FPS outside 23..60 FPS"
                )
            if abs(avg_rate - raw_rate) > 0.5:
                result["warnings"].append(
                    f"Frame rate varies (avg {avg_rate:.2f}, raw {raw_rate:.2f}); CFR preferred"
                )
        stream_bitrate = _parse_int(video_stream.get("bit_rate"))
        format_bitrate = _parse_int(fmt.get("bit_rate"))
        video_bitrate = stream_bitrate or format_bitrate
        info["video_bitrate"] = video_bitrate
        if video_bitrate and video_bitrate > MAX_VIDEO_BITRATE:
            result["errors"].append(
                f"Video bitrate {video_bitrate / 1_000_000:.2f} Mbps exceeds 25 Mbps"
            )
        if str(video_stream.get("codec_name", "")).lower() == "h264":
            # Closed GOP is not exposed as a reliable ffprobe field; record it
            # as a warning so the user can verify encoder settings if needed.
            result["warnings"].append(
                "Closed GOP is not directly verifiable from ffprobe; "
                "encode with closed GOP (x264 open-gop=0) if Meta rejects the file"
            )

    audio_stream = next(
        (s for s in streams if s.get("codec_type") == "audio"), None
    )
    if audio_stream is None:
        result["errors"].append(
            "No audio stream found; AAC mono/stereo audio is required"
        )
    else:
        audio_codec = str(audio_stream.get("codec_name", "")).lower()
        info["audio_codec"] = audio_codec
        if audio_codec != "aac":
            result["errors"].append(
                f"Audio codec {audio_codec!r} not supported; use AAC"
            )
        channels = _parse_int(audio_stream.get("channels"))
        info["audio_channels"] = channels
        if channels not in {1, 2}:
            result["errors"].append(
                f"Audio channels {channels!r} not supported; use mono or stereo"
            )
        sample_rate = _parse_int(audio_stream.get("sample_rate"))
        info["audio_sample_rate"] = sample_rate
        if sample_rate is None or sample_rate > 48000:
            result["errors"].append(
                f"Audio sample rate {sample_rate!r} must be <= 48000 Hz"
            )
        audio_bitrate = _parse_int(audio_stream.get("bit_rate"))
        info["audio_bitrate"] = audio_bitrate
        if audio_bitrate and audio_bitrate > RECOMMENDED_AUDIO_BITRATE:
            result["warnings"].append(
                f"Audio bitrate {audio_bitrate / 1000:.0f} kbps exceeds Meta's "
                "sample 128 kbps recommendation; flag for review if upload is rejected"
            )

    if suffix in {".mp4", ".mov"} and file_size > 0:
        structure = inspect_mp4_structure(path)
        info["structure"] = structure
        if structure.get("moov_before_mdat") is False:
            result["errors"].append(
                "moov atom appears after mdat; remux with -movflags +faststart"
            )
        elif structure.get("moov_before_mdat") is None:
            if "ftyp" in structure.get("boxes", []):
                result["warnings"].append(
                    "Could not locate both moov and mdat boxes for faststart check"
                )
        if structure.get("has_edit_list"):
            result["warnings"].append(
                "Edit list (elst) present; Meta recommends no edit lists "
                "(re-encode with -use_editlist 0 / no B-frame delay if rejected)"
            )

    return _finish(result, strict=strict)


def validate_cover(cover_path: Path | str, *, strict: bool = False) -> dict[str, Any]:
    result = _new_result()
    path = Path(cover_path).expanduser()
    info = result["info"]
    info["path"] = str(path)
    if not path.is_file():
        result["errors"].append(f"Cover file not found: {path}")
        return _finish(result, strict=strict)
    file_size = path.stat().st_size
    info["size_bytes"] = file_size
    if file_size > MAX_COVER_BYTES:
        result["errors"].append(
            f"Cover is {file_size / (1024 * 1024):.2f} MB; limit is 8 MB"
        )
    if path.suffix.lower() not in {".jpg", ".jpeg"}:
        result["errors"].append("Cover must be a JPEG (.jpg/.jpeg)")
    try:
        from PIL import Image, ImageCms  # type: ignore

        with Image.open(path) as image:
            info["format"] = image.format
            info["mode"] = image.mode
            info["width"], info["height"] = image.size
            if image.format != "JPEG":
                result["errors"].append(
                    f"Cover format {image.format!r} is not JPEG"
                )
            if image.mode not in {"RGB", "L"}:
                result["errors"].append(
                    f"Cover mode {image.mode!r} is not sRGB-compatible RGB JPEG"
                )
            icc_profile = image.info.get("icc_profile")
            if icc_profile:
                try:
                    profile = ImageCms.ImageCmsProfile(
                        __import__("io").BytesIO(icc_profile)
                    )
                    description = ImageCms.getProfileDescription(profile).strip()
                    info["icc_profile"] = description
                    if "srgb" not in description.lower():
                        result["warnings"].append(
                            f"Cover ICC profile {description!r} may not be sRGB"
                        )
                except Exception:
                    result["warnings"].append(
                        "Could not inspect cover ICC profile; verify it is sRGB"
                    )
    except ImportError:
        header = path.read_bytes()[:4]
        if not header.startswith(b"\xff\xd8"):
            result["errors"].append("Cover file does not have a JPEG header")
    except Exception as exc:
        result["errors"].append(f"Could not read cover image: {exc}")
    return _finish(result, strict=strict)


def validate_caption(caption: str, *, strict: bool = False) -> dict[str, Any]:
    result = _new_result()
    text = caption or ""
    hashtags = HASHTAG_RE.findall(text)
    mentions = MENTION_RE.findall(text)
    info = result["info"]
    info["characters"] = len(text)
    info["hashtags"] = len(hashtags)
    info["mentions"] = len(mentions)
    if len(text) > MAX_CAPTION_CHARS:
        result["errors"].append(
            f"Caption is {len(text)} characters; limit is {MAX_CAPTION_CHARS}"
        )
    if len(hashtags) > MAX_HASHTAGS:
        result["errors"].append(
            f"Caption has {len(hashtags)} hashtags; limit is {MAX_HASHTAGS}"
        )
    if len(mentions) > MAX_MENTIONS:
        result["errors"].append(
            f"Caption has {len(mentions)} @mentions; limit is {MAX_MENTIONS}"
        )
    return _finish(result, strict=strict)
