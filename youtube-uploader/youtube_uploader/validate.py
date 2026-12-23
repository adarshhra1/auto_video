"""Video (ffprobe) and metadata validation before spending upload quota."""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path
from typing import Any, Callable

from .errors import ValidationError

TITLE_MAX = 100
DESCRIPTION_MAX = 5000
TAGS_COMBINED_MAX = 500
SHORTS_MAX_SECONDS = 180.0
PRIVACY_CHOICES = ("private", "unlisted", "public")
# User rule 2026-12-23: uploads are visible to people by default.
# Pass --privacy private|unlisted explicitly to override.
DEFAULT_PRIVACY = "public"

ProbeRunner = Callable[[Path, Path | None], dict[str, Any]]


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _ffprobe(path: Path, ffprobe_path: Path | None) -> dict[str, Any]:
    binary = str(ffprobe_path) if ffprobe_path else "ffprobe"
    try:
        proc = subprocess.run(
            [
                binary,
                "-v", "error",
                "-show_streams",
                "-show_format",
                "-of", "json",
                str(path),
            ],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
    except FileNotFoundError as exc:
        raise ValidationError(
            "ffprobe not found; install ffmpeg or pass --ffprobe"
        ) from exc
    except subprocess.TimeoutExpired as exc:
        raise ValidationError(f"ffprobe timed out on {path}") from exc
    if proc.returncode != 0:
        raise ValidationError(
            f"ffprobe could not read {path}: {proc.stderr.strip()[:500]}"
        )
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise ValidationError(f"ffprobe returned invalid JSON for {path}") from exc


def _fps(stream: dict[str, Any]) -> float | None:
    rate = stream.get("avg_frame_rate") or stream.get("r_frame_rate")
    if not rate or "/" not in str(rate):
        return None
    num, _, den = str(rate).partition("/")
    try:
        den_f = float(den)
        return round(float(num) / den_f, 3) if den_f else None
    except ValueError:
        return None


def validate_video(
    video: str | Path,
    *,
    ffprobe_path: Path | None = None,
    probe_runner: ProbeRunner | None = None,
    strict: bool = False,
) -> dict[str, Any]:
    """Validate a local video file; returns a JSON-serializable report.

    Shorts classification: square or vertical and <= 3 minutes is
    categorized as a Short by YouTube. Anything else is a warning
    (an error only with strict=True), never a silent assumption.
    """
    path = Path(video).expanduser()
    errors: list[str] = []
    warnings: list[str] = []
    if not path.is_file():
        raise ValidationError(f"Video file not found: {path}")
    size = path.stat().st_size
    if size <= 0:
        raise ValidationError(f"Video file is empty: {path}")

    probe = (probe_runner or _ffprobe)(path, ffprobe_path)
    streams = probe.get("streams") or []
    fmt = probe.get("format") or {}
    video_stream = next(
        (s for s in streams if s.get("codec_type") == "video"), None
    )
    audio_stream = next(
        (s for s in streams if s.get("codec_type") == "audio"), None
    )
    if video_stream is None:
        errors.append("no video stream found (corrupt or audio-only file)")

    width = int(video_stream.get("width") or 0) if video_stream else 0
    height = int(video_stream.get("height") or 0) if video_stream else 0
    duration_raw = fmt.get("duration") or (
        video_stream.get("duration") if video_stream else None
    )
    try:
        duration = float(duration_raw) if duration_raw is not None else None
    except (TypeError, ValueError):
        duration = None
    if duration is None or duration <= 0:
        errors.append("could not determine a positive duration")

    orientation = None
    if width and height:
        orientation = (
            "vertical" if height > width
            else "square" if height == width
            else "landscape"
        )
    shorts_eligible = bool(
        orientation in ("vertical", "square")
        and duration is not None
        and duration <= SHORTS_MAX_SECONDS
    )
    if not shorts_eligible and not errors:
        warnings.append(
            "not Shorts-classified: YouTube categorizes square/vertical "
            f"videos up to 3 minutes as Shorts (this file: "
            f"{orientation or 'unknown orientation'}, "
            f"{duration if duration is not None else '?'}s); it would "
            "upload as a regular video"
        )
    if audio_stream is None:
        warnings.append("no audio stream; Shorts usually carry audio")
    if duration is not None and duration > 15 * 60:
        warnings.append(
            "longer than 15 minutes; channel must be verified for "
            "long uploads"
        )

    ok = not errors and not (strict and warnings)
    return {
        "ok": ok,
        "path": str(path),
        "size_bytes": size,
        "sha256": sha256_file(path),
        "duration_seconds": duration,
        "width": width or None,
        "height": height or None,
        "orientation": orientation,
        "shorts_eligible": shorts_eligible,
        "video_codec": video_stream.get("codec_name") if video_stream else None,
        "audio_codec": audio_stream.get("codec_name") if audio_stream else None,
        "fps": _fps(video_stream) if video_stream else None,
        "container": fmt.get("format_name"),
        "errors": errors,
        "warnings": warnings,
    }


def validate_metadata(
    *,
    title: str,
    description: str,
    tags: list[str] | None = None,
    privacy: str | None = DEFAULT_PRIVACY,
    category_id: str = "24",
) -> dict[str, Any]:
    """Validate upload metadata. Privacy defaults to public."""
    errors: list[str] = []
    warnings: list[str] = []
    title = (title or "").strip()
    description = description or ""
    clean_tags = [t.strip().lstrip("#") for t in (tags or []) if t.strip()]

    if not title:
        errors.append("title is required")
    elif len(title) > TITLE_MAX:
        errors.append(f"title is {len(title)} chars; max {TITLE_MAX}")
    if "<" in title or ">" in title:
        errors.append("title must not contain < or >")
    if len(description) > DESCRIPTION_MAX:
        errors.append(
            f"description is {len(description)} chars; max {DESCRIPTION_MAX}"
        )
    if "<" in description or ">" in description:
        errors.append("description must not contain < or >")
    # API rule: combined tag length, counting quotes around multi-word tags.
    combined = sum(len(t) + (2 if " " in t else 0) for t in clean_tags)
    if clean_tags:
        combined += len(clean_tags) - 1  # commas between tags
    if combined > TAGS_COMBINED_MAX:
        errors.append(
            f"tags combined length is {combined}; max {TAGS_COMBINED_MAX}"
        )
    if privacy is None:
        privacy = DEFAULT_PRIVACY
    if privacy not in PRIVACY_CHOICES:
        errors.append(f"privacy must be one of {PRIVACY_CHOICES}")
    if not str(category_id).isdigit():
        errors.append("category_id must be a numeric YouTube category id")
    if privacy == "public":
        warnings.append(
            "privacy=public (default): visible to everyone "
            "immediately on upload"
        )
    return {
        "ok": not errors,
        "title": title,
        "description": description,
        "tags": clean_tags,
        "tags_combined_length": combined,
        "privacy": privacy,
        "category_id": str(category_id),
        "errors": errors,
        "warnings": warnings,
    }
