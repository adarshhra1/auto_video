"""Mandatory export QC: codec/container/dimensions/fps/audio/full decode/black/frozen/contact sheet."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from clipper.config import Config
from clipper.media.audio_features import extract_audio_features
from clipper.media.probe import probe_media
from clipper.media.tools import ffmpeg_bin, run_cmd
from clipper.media.visual_features import extract_visual_features

QC_VERSION = "qc-v1"
ALLOWED_OUTPUT_FPS = (30.0, 50.0, 59.94, 60.0)


def _check(checks: list[dict[str, Any]], name: str, passed: bool, detail: Any = None) -> bool:
    checks.append({"name": name, "passed": bool(passed), "detail": detail})
    return bool(passed)


def make_contact_sheet(video: Path, out_path: Path, duration: float,
                       timestamps: list[float] | None = None) -> Path | None:
    """Low-resolution 2x2 contact sheet from actual decoded frames using Pillow."""
    try:
        from PIL import Image
    except Exception:
        return None
    if timestamps is None:
        timestamps = [duration * frac for frac in (0.05, 0.35, 0.65, 0.95)]
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_dir = out_path.parent / f".contact-{os.getpid()}-{id(out_path)}"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    frames = []
    try:
        for idx, ts in enumerate(timestamps):
            frame_path = tmp_dir / f"f{idx}.jpg"
            extracted = False
            for backoff in (0.0, 0.2, 0.5):
                tt = max(0.0, min(duration - 0.05, ts - backoff))
                res = run_cmd([
                    ffmpeg_bin(), "-y", "-v", "error", "-ss", f"{tt:.3f}", "-i", str(video),
                    "-frames:v", "1", "-vf", "scale=270:480", "-q:v", "3", str(frame_path),
                ], timeout=60)
                if res.returncode == 0 and frame_path.exists() and frame_path.stat().st_size > 0:
                    extracted = True
                    break
            if not extracted:
                continue
            with Image.open(frame_path) as im:
                frames.append(im.convert("RGB").copy())
        if len(frames) < 4:
            return None
        sheet = Image.new("RGB", (540, 960), "black")
        for idx, frame in enumerate(frames[:4]):
            sheet.paste(frame, ((idx % 2) * 270, (idx // 2) * 480))
        sheet.save(out_path, quality=85)
        return out_path
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def run_qc(video_path: Path, config: Config, diagnostic: bool = False,
           contact_sheet_path: Path | None = None) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []
    checks: list[dict[str, Any]] = []
    report: dict[str, Any] = {"qc_version": QC_VERSION, "path": str(video_path), "checks": checks,
                              "errors": errors, "warnings": warnings, "facts": {}}
    if not video_path.exists() or video_path.stat().st_size == 0:
        errors.append("output_missing_or_empty")
        report["passed"] = False
        return report
    try:
        info = probe_media(video_path)
    except Exception as exc:
        errors.append(f"ffprobe_failed: {type(exc).__name__}: {exc}")
        report["passed"] = False
        return report
    report["facts"]["probe"] = info
    # Container
    fmt = str(info.get("format_name") or "")
    if not _check(checks, "container_mp4", "mp4" in fmt, fmt):
        errors.append(f"container_not_mp4: {fmt}")
    video = info.get("video")
    if not video:
        errors.append("missing_video_stream")
        report["passed"] = False
        return report
    if not _check(checks, "video_codec_h264", video.get("codec_name") == "h264", video.get("codec_name")):
        errors.append(f"video_codec_not_h264: {video.get('codec_name')}")
    profile = str(video.get("profile") or "")
    if not _check(checks, "video_profile_high", "high" in profile.lower(), profile):
        errors.append(f"video_profile_not_high: {profile}")
    if not _check(checks, "dimensions_1080x1920", video.get("width") == 1080 and video.get("height") == 1920,
                  f"{video.get('width')}x{video.get('height')}"):
        errors.append(f"wrong_dimensions: {video.get('width')}x{video.get('height')}")
    if not _check(checks, "pixel_format_yuv420p", video.get("pix_fmt") == "yuv420p", video.get("pix_fmt")):
        errors.append(f"pixel_format_not_yuv420p: {video.get('pix_fmt')}")
    sar = video.get("sample_aspect_ratio")
    if not _check(checks, "square_pixels", sar in (None, "1:1", "1/1"), sar):
        errors.append(f"non_square_pixels: {sar}")
    field_order = str(video.get("field_order") or "progressive").lower()
    if not _check(checks, "progressive_scan", field_order not in {"tt", "bb", "tb", "bt"}, field_order):
        errors.append(f"interlaced_output: {field_order}")
    color_space = str(video.get("color_space") or "").lower()
    if not _check(checks, "color_space_bt709", color_space == "bt709", video.get("color_space")):
        errors.append(f"color_space_not_bt709: {video.get('color_space')}")
    r_fps = float(video.get("fps") or 0.0)
    avg_fps = float(video.get("avg_fps") or 0.0)
    constant = abs(r_fps - avg_fps) <= 0.05 if r_fps else False
    if not _check(checks, "constant_frame_rate", constant, {"r_fps": r_fps, "avg_fps": avg_fps}):
        errors.append(f"variable_or_unknown_frame_rate: r={r_fps} avg={avg_fps}")
    fps_supported = any(abs(r_fps - allowed) <= 0.06 for allowed in ALLOWED_OUTPUT_FPS)
    if not _check(checks, "frame_rate_30_to_60_supported", 30.0 <= r_fps <= 60.01 and fps_supported, r_fps):
        errors.append(f"frame_rate_out_of_contract: {r_fps}")
    if not _check(checks, "aspect_ratio_9_16",
                  abs((video.get("width") or 0) / max(1, video.get("height") or 1) - 9 / 16) < 0.001,
                  {"width": video.get("width"), "height": video.get("height")}):
        errors.append("aspect_ratio_not_9_16")
    # Audio
    audio = info.get("audio")
    if not audio:
        errors.append(f"missing_audio_stream: {info.get('audio_missing_reason')}")
        _check(checks, "audio_present", False, "missing")
    else:
        if not _check(checks, "audio_codec_aac", audio.get("codec_name") == "aac", audio.get("codec_name")):
            errors.append(f"audio_codec_not_aac: {audio.get('codec_name')}")
        aprofile = str(audio.get("profile") or "")
        if not _check(checks, "audio_profile_lc", "lc" in aprofile.lower(), aprofile):
            errors.append(f"audio_profile_not_lc: {aprofile}")
        if not _check(checks, "audio_sample_rate_48000", audio.get("sample_rate") == 48000, audio.get("sample_rate")):
            errors.append(f"audio_sample_rate_not_48000: {audio.get('sample_rate')}")
        if not _check(checks, "audio_channels_preserved_1_or_2", audio.get("channels") in (1, 2), audio.get("channels")):
            errors.append(f"unexpected_audio_channels: {audio.get('channels')}")
    # Duration
    duration = float(info.get("duration") or 0.0)
    min_dur = 20.0 if not diagnostic else 0.0
    max_dur = float(config.export.hard_max_duration_seconds)
    if not _check(checks, "duration_within_20_to_180", min_dur <= duration <= max_dur,
                  {"duration": duration, "diagnostic": diagnostic, "max": max_dur}):
        errors.append(f"duration_out_of_range: {duration:.3f}s (min {min_dur}, max {max_dur})")
    report["facts"]["duration"] = round(duration, 4)
    # Full decode
    try:
        decode = run_cmd([ffmpeg_bin(), "-v", "error", "-i", str(video_path), "-f", "null", "-"], timeout=300)
        decode_ok = decode.returncode == 0 and not any(
            needle in (decode.stderr or "") for needle in ("Invalid data", "Error while decoding", "corrupt")
        )
        decode_err = (decode.stderr or "").strip()[:300]
    except Exception as exc:
        decode_ok = False
        decode_err = f"{type(exc).__name__}: {exc}"
    if not _check(checks, "full_decode", decode_ok, decode_err or "ok"):
        errors.append(f"full_decode_failed: {decode_err}")
    # A/V duration drift
    if audio:
        v_dur = video.get("duration") or duration
        a_dur = audio.get("duration") or duration
        drift = abs(float(v_dur) - float(a_dur))
        report["facts"]["av_duration_drift_seconds"] = round(drift, 4)
        if drift > 1.0:
            errors.append(f"av_duration_drift: {drift:.3f}s")
        elif drift > 0.35:
            warnings.append(f"minor_av_duration_drift: {drift:.3f}s")
    # Visual QC
    visual = extract_visual_features(video_path, sample_fps=min(3.0, config.analysis_sample_fps or 3.0))
    report["facts"]["visual"] = visual.get("summary")
    if not visual.get("available"):
        warnings.append(f"visual_qc_unavailable: {visual.get('missing_reason')}")
    else:
        summary = visual["summary"]
        if summary["all_black"]:
            errors.append("visual_qc_all_black")
        elif summary["black_ratio"] > 0.5:
            warnings.append(f"visual_qc_black_ratio:{summary['black_ratio']}")
        if summary["frozen_ratio"] > 0.5:
            errors.append(f"visual_qc_frozen_ratio:{summary['frozen_ratio']}")
        elif summary["frozen_ratio"] > 0.15:
            warnings.append(f"visual_qc_frozen_ratio:{summary['frozen_ratio']}")
        _check(checks, "visual_not_all_black", not summary["all_black"], summary["black_ratio"])
        _check(checks, "visual_not_mostly_frozen", summary["frozen_ratio"] <= 0.5, summary["frozen_ratio"])
    # Audio signal QC
    audio_sig = extract_audio_features(video_path, sample_rate=min(16000, config.analysis_audio_sample_rate))
    report["facts"]["audio_signal"] = audio_sig.get("summary")
    if not audio_sig.get("available"):
        if audio:
            errors.append(f"audio_decode_failed: {audio_sig.get('missing_reason')}")
    else:
        asum = audio_sig["summary"]
        if asum.get("silent"):
            errors.append("audio_qc_silent")
        if asum.get("clipping_ratio", 0.0) > 0.02:
            errors.append(f"audio_qc_clipping: {asum.get('clipping_ratio')}")
        elif asum.get("clipping_ratio", 0.0) > 0.005:
            warnings.append(f"audio_qc_clipping_warning: {asum.get('clipping_ratio')}")
        _check(checks, "audio_not_silent", not asum.get("silent"), asum.get("silence_ratio"))
    # Contact sheet from actual decoded frames
    if contact_sheet_path is not None:
        try:
            sheet = make_contact_sheet(video_path, contact_sheet_path, duration)
            report["facts"]["contact_sheet"] = str(sheet) if sheet else None
            _check(checks, "contact_sheet_generated", sheet is not None, str(sheet) if sheet else None)
            if sheet is None:
                warnings.append("contact_sheet_generation_failed")
        except Exception as exc:
            warnings.append(f"contact_sheet_failed: {type(exc).__name__}")
    report["passed"] = len(errors) == 0
    return report


def quarantine_output(path: Path, quarantine_dir: Path, name: str | None = None) -> Path | None:
    if not path.exists():
        return None
    quarantine_dir.mkdir(parents=True, exist_ok=True)
    target = quarantine_dir / (name or path.name)
    if target.exists():
        target = quarantine_dir / f"{target.stem}-{os.getpid()}{target.suffix}"
    try:
        os.replace(path, target)
        return target
    except OSError:
        try:
            shutil.copy2(path, target)
            path.unlink(missing_ok=True)
        except OSError:
            return None
        return target
