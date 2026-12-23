"""Reproducible vertical render build: temp output -> QC -> atomic publish + poster + sidecar."""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from clipper.config import Config
from clipper.media.asr import transcript_cues_for_window
from clipper.media.crop import TemplateError, build_video_filter, plan_layout
from clipper.media.preflight import preflight_candidate_quality
from clipper.media.probe import probe_media
from clipper.media.qc import quarantine_output, run_qc
from clipper.media.tools import ffmpeg_bin, run_cmd
from clipper.paths import PROJECT_ROOT, atomic_write_json, iso_utc, parse_utc, utcnow
from clipper.rights import evaluate_rights
from clipper.storage.manifests import sha256_file
from clipper.storage.repositories import Repository

RENDERER_VERSION = "clipper-renderer-v1"
SUPPORTED_FPS = (30.0, 50.0, 59.94, 60.0)
CAPTION_DECISION = "captions_omitted_no_confident_local_asr"
DEFAULT_TEMPLATE = "blur_fit"


class RenderError(RuntimeError):
    pass


def select_output_fps(source_fps: float) -> tuple[float, str]:
    if source_fps <= 0:
        return 30.0, "missing_source_fps_fallback_30"
    if source_fps < 30.0:
        return 30.0, "source_below_30_converted_to_30"
    if source_fps > 60.0:
        return 60.0, "source_above_60_capped_to_60"
    for supported in SUPPORTED_FPS:
        if abs(source_fps - supported) <= 0.06:
            reason = "source_fps_preserved" if supported in {50.0, 59.94, 60.0} else "source_fps_30_preserved"
            return supported, reason
    nearest = min((30.0, 50.0, 60.0), key=lambda s: (abs(s - source_fps), s))
    return nearest, "unsupported_source_fps_normalized_to_nearest_supported"


def fps_rational(fps: float) -> str:
    if abs(fps - 59.94) <= 0.06:
        return "60000/1001"
    if abs(fps - 30.0) <= 0.01:
        return "30"
    if abs(fps - 50.0) <= 0.01:
        return "50"
    if abs(fps - 60.0) <= 0.01:
        return "60"
    return str(fps)


def _slug(text: str, fallback: str = "unknown") -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "-", str(text or "").lower()).strip("-")
    return cleaned[:40] or fallback


def _aac_encoder() -> str:
    # Prefer FFmpeg's portable software AAC encoder. macOS AudioToolbox's
    # aac_at can be listed as available while failing to initialize at runtime.
    return "aac"


def output_stem(candidate: dict[str, Any], source: dict[str, Any]) -> str:
    rank = int(candidate.get("final_rank") or 0)
    game = _slug(source.get("game_name") or "game")
    creator = _slug(source.get("creator_login") or source.get("creator_name") or "creator")
    base_raw = source.get("source_started_at") or source.get("created_at") or iso_utc(utcnow())
    try:
        base_dt = parse_utc(str(base_raw))
    except Exception:
        base_dt = utcnow()
    start_dt = base_dt + timedelta(seconds=float(candidate.get("start_seconds") or 0.0))
    stamp = start_dt.astimezone(timezone.utc).strftime("%Y%m%d-%H%M%S")
    return f"rank{rank:03d}-{game}-{creator}-{stamp}"


def _ass_timestamp(seconds: float) -> str:
    seconds = max(0.0, float(seconds))
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = seconds % 60
    return f"{hours}:{minutes:02d}:{secs:05.2f}"


def write_ass_captions(cues: list[dict[str, Any]], path: Path) -> Path:
    """Write a 1080x1920 ASS caption track positioned in the lower review-safe lane."""
    header = "\n".join([
        "[Script Info]",
        "ScriptType: v4.00+",
        "PlayResX: 1080",
        "PlayResY: 1920",
        "WrapStyle: 0",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding",
        "Style: Captions,Arial,52,&H00FFFFFF,&H00FFFFFF,&H00000000,&H90000000,-1,0,0,0,100,100,0,0,1,4,2,2,110,110,360,1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ])
    events = []
    for cue in cues:
        text = str(cue.get("text") or "").replace("\n", " ").replace("{", "(").replace("}", ")").strip()
        if not text:
            continue
        events.append(
            f"Dialogue: 0,{_ass_timestamp(cue['start'])},{_ass_timestamp(cue['end'])},Captions,,0,0,0,,{text}"
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(header + "\n" + "\n".join(events) + "\n", encoding="utf-8")
    return path


def _caption_signature(cues: list[dict[str, Any]]) -> str:
    payload = [[round(float(c["start"]), 2), round(float(c["end"]), 2), str(c["text"])] for c in cues]
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def compute_render_identity(source_checksum: str, candidate: dict[str, Any], plan: dict[str, Any],
                            config: Config, output_fps: float, has_audio: bool, channels: int,
                            caption_decision: str = CAPTION_DECISION) -> str:
    payload = {
        "renderer_version": RENDERER_VERSION,
        "source_checksum": source_checksum,
        "source_uid": candidate.get("source_uid"),
        "start_seconds": round(float(candidate.get("start_seconds") or 0.0), 3),
        "end_seconds": round(float(candidate.get("end_seconds") or 0.0), 3),
        "template_id": plan["template_id"],
        "template_version": plan["template_version"],
        "layout": {k: plan[k] for k in ("regions", "facecam_region", "stretch", "canvas_width", "canvas_height")},
        "output_fps": output_fps,
        "audio": {"has_audio": has_audio, "channels": channels, "codec": config.export.audio_codec,
                  "bitrate": config.export.audio_bitrate_stereo if channels > 1 else config.export.audio_bitrate_mono,
                  "loudness_lufs": config.export.audio_loudness_target_lufs,
                  "true_peak_db": config.export.audio_true_peak_db},
        "captions": caption_decision,
        "background_music": False,
        "watermark": False,
        "export": config.export.model_dump(mode="json"),
        "config_hash": config.config_hash(),
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def build_render_command(input_path: Path, output_path: Path, start: float, duration: float,
                         plan: dict[str, Any], config: Config, output_fps: float,
                         has_audio: bool, channels: int,
                         subtitle_path: Path | None = None,
                         caption_decision: str = CAPTION_DECISION) -> tuple[list[str], dict[str, Any]]:
    video_filter = build_video_filter(plan)
    keyint = 15 if output_fps <= 30.0 else 30
    bitrate = config.export.video_bitrate_30fps if output_fps <= 30.0 else config.export.video_bitrate_50_60fps
    bitrate_bps = _parse_bitrate(bitrate)
    maxrate = int(bitrate_bps * 1.5)
    bufsize = int(bitrate_bps * 2.0)
    caption_filter = ""
    if subtitle_path is not None:
        sub_path = str(subtitle_path.resolve()).replace("\\", "/").replace("'", "'\\''")
        caption_filter = f",subtitles=filename='{sub_path}'"
    filter_complex = (
        f"{video_filter.replace('[vout]', '[vlayout]')};"
        f"[vlayout]fps={fps_rational(output_fps)},setsar=1{caption_filter},format=yuv420p[vout]"
    )
    args = [
        ffmpeg_bin(), "-y", "-hide_banner", "-loglevel", "error",
        "-ss", f"{start:.3f}", "-i", str(input_path),
        "-filter_complex", filter_complex,
        "-map", "[vout]",
    ]
    if has_audio:
        channels_out = 2 if channels >= 2 else 1
        audio_bitrate = config.export.audio_bitrate_stereo if channels_out == 2 else config.export.audio_bitrate_mono
        filter_complex += (
            f";[0:a:0]loudnorm=I={config.export.audio_loudness_target_lufs}:"
            f"TP={config.export.audio_true_peak_db}:LRA=11,aresample=48000[aout]"
        )
        # Rebuild args with updated filter graph
        args[args.index("-filter_complex") + 1] = filter_complex
        args += [
            "-map", "[aout]",
            "-c:a", _aac_encoder(), "-b:a", audio_bitrate, "-ar", "48000", "-ac", str(channels_out),
        ]
    args += [
        "-c:v", "libx264", "-preset", "medium", "-profile:v", "high", "-pix_fmt", "yuv420p",
        "-b:v", bitrate, "-maxrate", str(maxrate), "-bufsize", str(bufsize),
        "-r", fps_rational(output_fps), "-fps_mode", "cfr",
        "-g", str(keyint), "-bf", "2", "-x264-params", f"keyint={keyint}:min-keyint={keyint}:scenecut=0:bframes=2:open-gop=0",
        "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709",
        "-t", f"{duration:.3f}",
        "-map_metadata", "-1", "-movflags", "+faststart",
        "-f", "mp4", str(output_path),
    ]
    settings = {
        "renderer_version": RENDERER_VERSION,
        "output_fps": output_fps,
        "output_fps_rational": fps_rational(output_fps),
        "video_codec": "libx264",
        "video_profile": "high",
        "pix_fmt": "yuv420p",
        "video_bitrate": bitrate,
        "maxrate": maxrate,
        "bufsize": bufsize,
        "gop": keyint,
        "bframes": 2,
        "closed_gop": True,
        "color_space": "bt709",
        "audio_present": has_audio,
        "audio_channels_out": (2 if channels >= 2 else 1) if has_audio else 0,
        "audio_loudness_lufs": config.export.audio_loudness_target_lufs,
        "audio_true_peak_db": config.export.audio_true_peak_db,
        "captions": caption_decision,
        "add_background_music": False,
        "watermark": False,
        "faststart": True,
        "template_id": plan["template_id"],
        "template_version": plan["template_version"],
        "layout_regions": plan.get("regions"),
    }
    return args, settings


def _parse_bitrate(text: str) -> int:
    text = str(text).strip()
    match = re.match(r"^(\d+(?:\.\d+)?)([kKmM]?)$", text)
    if not match:
        return 8_000_000
    value = float(match.group(1))
    unit = match.group(2).lower()
    if unit == "m":
        value *= 1_000_000
    elif unit == "k":
        value *= 1_000
    return int(value)


def _extract_poster(video: Path, poster: Path, duration: float, peak_time: float | None = None) -> bool:
    poster.parent.mkdir(parents=True, exist_ok=True)
    target = duration * 0.5
    for base in [t for t in (peak_time, target, duration * 0.25, duration * 0.75) if t is not None]:
        for backoff in (0.0, 0.2, 0.5):
            t = max(0.0, min(duration - 0.05, base - backoff))
            res = run_cmd([
                ffmpeg_bin(), "-y", "-v", "error", "-ss", f"{t:.3f}", "-i", str(video),
                "-frames:v", "1", "-q:v", "2", str(poster),
            ], timeout=60)
            if res.returncode == 0 and poster.exists() and poster.stat().st_size > 0:
                return True
    return False


def render_candidate(repo: Repository, config: Config, run_id: str, candidate: dict[str, Any],
                     template_id: str = DEFAULT_TEMPLATE, facecam_region: dict[str, Any] | None = None,
                     base_dir: Path | None = None, allow_diagnostic: bool = False,
                     rights_policy: dict[str, Any] | None = None) -> dict[str, Any]:
    base_dir = base_dir or (PROJECT_ROOT / "data")
    candidate_uid = candidate["candidate_uid"]
    source = repo.get_source(candidate["source_uid"], run_id) or repo.get_source(candidate["source_uid"])
    if source is None:
        return {"status": "failed", "error": "unknown_source", "candidate_uid": candidate_uid}
    rights = evaluate_rights(source, rights_policy)
    if not rights.allowed:
        repo.add_failure(run_id, source["source_uid"], "render_rights", "PermissionError", rights.reason)
        return {"status": "blocked_rights", "error": rights.reason, "candidate_uid": candidate_uid}
    start = float(candidate["start_seconds"])
    end = float(candidate["end_seconds"])
    preflight = preflight_candidate_quality(
        repo.list_features(source["source_uid"]), start, end,
    )
    if not preflight["passed"]:
        reason = "; ".join(preflight["errors"])
        repo.add_failure(run_id, source["source_uid"], "render_preflight", "PreflightError", reason)
        repo.update_candidate(candidate_uid, status="excluded_pre_render", warnings=preflight["errors"])
        return {"status": "rejected_pre_render", "error": reason, "preflight": preflight,
                "candidate_uid": candidate_uid}
    local_path = Path(source.get("local_path") or "")
    if not local_path.exists():
        msg = f"source media missing: {local_path}"
        repo.add_failure(run_id, source["source_uid"], "render", "FileNotFoundError", msg, retryable=True)
        return {"status": "failed", "error": msg, "candidate_uid": candidate_uid}
    try:
        probe = probe_media(local_path)
    except Exception as exc:
        msg = f"source probe failed: {exc}"
        repo.add_failure(run_id, source["source_uid"], "render", type(exc).__name__, msg)
        return {"status": "failed", "error": msg, "candidate_uid": candidate_uid}
    video = probe.get("video") or {}
    audio = probe.get("audio")
    if not video:
        msg = "source_has_no_video"
        repo.add_failure(run_id, source["source_uid"], "render", "RenderError", msg)
        return {"status": "failed", "error": msg, "candidate_uid": candidate_uid}
    if not audio:
        msg = "source_missing_audio: mandatory QC requires AAC-LC audio stream"
        repo.add_failure(run_id, source["source_uid"], "render", "RenderError", msg)
        return {"status": "failed", "error": msg, "candidate_uid": candidate_uid}
    try:
        plan = plan_layout(template_id, int(video["width"]), int(video["height"]),
                           facecam_region=facecam_region, allow_diagnostic=allow_diagnostic)
    except TemplateError as exc:
        repo.add_failure(run_id, source["source_uid"], "render_template", "TemplateError", str(exc))
        return {"status": "rejected_template", "error": str(exc), "candidate_uid": candidate_uid}
    checksum = source.get("checksum")
    if not checksum:
        checksum = sha256_file(local_path)
    duration = max(0.1, end - start)
    source_fps = float(video.get("fps") or 0.0)
    output_fps, fps_reason = select_output_fps(source_fps)
    channels = int(audio.get("channels") or 2)
    transcript_rows = repo.list_features(source["source_uid"], "transcript_segment")
    caption_cues = transcript_cues_for_window(transcript_rows, start, end)
    if caption_cues:
        caption_decision = f"captions_local_asr_{len(caption_cues)}cues_{_caption_signature(caption_cues)}"
    else:
        caption_decision = CAPTION_DECISION
    identity = compute_render_identity(
        checksum, candidate, plan, config, output_fps, True, channels, caption_decision=caption_decision
    )
    render_uid = "rnd_" + identity[:20]
    existing = repo.get_render(render_uid)
    if existing and existing.get("status") == "complete" and existing.get("qc_status") == "passed":
        out_path = Path(existing.get("output_path") or "")
        if out_path.exists() and sha256_file(out_path) == existing.get("output_checksum"):
            return {**existing, "reused": True, "candidate_uid": candidate_uid}
    stem = output_stem(candidate, source)
    if template_id != DEFAULT_TEMPLATE:
        stem = f"{stem}-{_slug(template_id)}"
    final_dir = base_dir / "exports" / run_id / "review"
    final_path = final_dir / f"{stem}.mp4"
    poster_path = final_dir / f"{stem}.jpg"
    sidecar_path = final_dir / f"{stem}.json"
    tmp_dir = base_dir / "tmp" / run_id
    tmp_dir.mkdir(parents=True, exist_ok=True)
    tmp_path = tmp_dir / f".tmp-{identity[:12]}.mp4"
    subtitle_path = None
    if caption_cues:
        subtitle_path = write_ass_captions(caption_cues, tmp_dir / f".captions-{identity[:12]}.ass")
    quarantine_dir = base_dir / "candidates" / "quarantine" / run_id
    qc_sheet = base_dir / "candidates" / "qc" / run_id / f"{stem}-contact.jpg"
    cmd, settings = build_render_command(
        local_path, tmp_path, start, duration, plan, config, output_fps, True, channels,
        subtitle_path=subtitle_path, caption_decision=caption_decision,
    )
    failure_uid = None
    try:
        if tmp_path.exists():
            tmp_path.unlink()
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
        if result.returncode != 0 or not tmp_path.exists() or tmp_path.stat().st_size == 0:
            raise RenderError(f"ffmpeg_failed({result.returncode}): {(result.stderr or '')[:400]}")
        qc = run_qc(tmp_path, config, diagnostic=allow_diagnostic, contact_sheet_path=qc_sheet)
        if not qc["passed"]:
            qpath = quarantine_output(tmp_path, quarantine_dir, f"{stem}-qc-failed.mp4")
            error = "; ".join(qc["errors"]) or "qc_failed"
            record = {
                "candidate_uid": candidate_uid, "run_id": run_id, "render_identity": identity,
                "template_id": plan["template_id"], "template_version": plan["template_version"],
                "source_checksum": checksum, "output_path": None, "poster_path": None,
                "sidecar_path": None, "output_checksum": None, "qc_status": "failed",
                "qc": qc, "render_command": cmd, "settings": settings,
                "status": "quarantined", "error": error,
            }
            if existing:
                repo.update_render(render_uid, **record)
            else:
                repo.insert_render(render_uid=render_uid, **record)
            repo.add_failure(run_id, source["source_uid"], "render_qc", "QCError", error)
            repo.update_candidate(candidate_uid, status="quarantined", warnings=qc.get("warnings", []))
            return {"status": "quarantined", "render_uid": render_uid, "qc": qc,
                    "quarantined_path": str(qpath) if qpath else None, "error": error,
                    "candidate_uid": candidate_uid}
        final_dir.mkdir(parents=True, exist_ok=True)
        os.replace(tmp_path, final_path)
        out_checksum = sha256_file(final_path)
        peak_time = None
        if candidate.get("signals"):
            rel = max(0.0, min(duration - 0.2, float(candidate["signals"][0].get("t", start)) - start))
            peak_time = rel
        poster_ok = _extract_poster(final_path, poster_path, duration, peak_time=peak_time)
        warnings = list(qc.get("warnings", []))
        if caption_cues:
            warnings.append(f"captions_burned_local_asr: {len(caption_cues)} confident cue(s)")
        else:
            warnings.append("captions_omitted: no confident local ASR caption exists in this window")
        sidecar = {
            "run_id": run_id,
            "candidate_id": candidate_uid,
            "source_id": source.get("source_id"),
            "source_type": source.get("source_type"),
            "creator": source.get("creator_login") or source.get("creator_name"),
            "creator_id": source.get("creator_id"),
            "game": source.get("game_name"),
            "source_start_timestamp": candidate.get("source_start_ts"),
            "source_end_timestamp": candidate.get("source_end_ts"),
            "source_media_start_seconds": start,
            "source_media_end_seconds": end,
            "output_duration": round(duration, 3),
            "rank": candidate.get("final_rank"),
            "pre_diversity_rank": candidate.get("pre_diversity_rank"),
            "total_score": candidate.get("total_score"),
            "component_scores": (candidate.get("score") or {}).get("components"),
            "score_version": (candidate.get("score") or {}).get("score_version"),
            "signal_coverage": candidate.get("coverage"),
            "lane": candidate.get("lane"),
            "lanes": candidate.get("lanes", []),
            "profile_status": (candidate.get("raw_metrics") or {}).get("gameplay_event", {}).get("profile_status", "generic_only"),
            "template": {"id": plan["template_id"], "version": plan["template_version"],
                         "reason": plan.get("reason"), "regions": plan.get("regions")},
            "render_settings": settings,
            "render_identity": identity,
            "captions": {"decision": caption_decision, "cues": caption_cues,
                         "source": "local_faster_whisper" if caption_cues else None},
            "renderer_version": RENDERER_VERSION,
            "source_checksum": checksum,
            "output_checksum": out_checksum,
            "rights": {**rights.as_dict(), "cleared_for_publication": False,
                       "note": "Approval is not a licence; third-party music/visual rights require separate review."},
            "qc_status": "passed",
            "qc_report": qc,
            "warnings": warnings,
            "output_fps": output_fps,
            "output_fps_reason": fps_reason,
            "poster_path": str(poster_path) if poster_ok else None,
            "approval_status": "pending_review",
            "publishing_enabled": False,
        }
        atomic_write_json(sidecar_path, sidecar)
        record = {
            "candidate_uid": candidate_uid, "run_id": run_id, "render_identity": identity,
            "template_id": plan["template_id"], "template_version": plan["template_version"],
            "source_checksum": checksum, "output_path": str(final_path),
            "poster_path": str(poster_path) if poster_ok else None,
            "sidecar_path": str(sidecar_path), "output_checksum": out_checksum,
            "qc_status": "passed", "qc": qc, "render_command": cmd, "settings": settings,
            "status": "complete", "error": None,
        }
        if existing:
            repo.update_render(render_uid, **record)
        else:
            repo.insert_render(render_uid=render_uid, **record)
        repo.update_candidate(candidate_uid, status="rendered", warnings=warnings)
        return {"status": "complete", "render_uid": render_uid, "candidate_uid": candidate_uid,
                "output_path": str(final_path), "poster_path": str(poster_path) if poster_ok else None,
                "sidecar_path": str(sidecar_path), "output_checksum": out_checksum,
                "render_identity": identity, "qc": qc, "warnings": warnings, "reused": False}
    except BaseException as exc:
        qpath = quarantine_output(tmp_path, quarantine_dir, f"{stem}-failed.mp4")
        error = f"{type(exc).__name__}: {exc}"
        record = {
            "candidate_uid": candidate_uid, "run_id": run_id, "render_identity": identity,
            "template_id": plan["template_id"], "template_version": plan["template_version"],
            "source_checksum": checksum, "output_path": None, "poster_path": None,
            "sidecar_path": None, "output_checksum": None, "qc_status": "not_run",
            "qc": None, "render_command": cmd, "settings": settings,
            "status": "failed", "error": error,
        }
        try:
            if existing:
                repo.update_render(render_uid, **record)
            else:
                repo.insert_render(render_uid=render_uid, **record)
            repo.add_failure(run_id, source["source_uid"], "render", type(exc).__name__, error, retryable=True)
            repo.update_candidate(candidate_uid, status="render_failed")
        except Exception:
            pass
        if isinstance(exc, (KeyboardInterrupt, SystemExit)):
            raise
        return {"status": "failed", "render_uid": render_uid, "error": error,
                "candidate_uid": candidate_uid, "quarantined_path": str(qpath) if qpath else None}
