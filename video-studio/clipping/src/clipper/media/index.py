"""Media indexing: probe, feature extraction with provenance, persistence."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from clipper.config import Config
from clipper.media.audio_features import audio_peaks, extract_audio_features
from clipper.media.asr import extract_transcript
from clipper.media.preflight import coalesce_intervals
from clipper.media.probe import probe_media
from clipper.media.tools import ffmpeg_bin, run_cmd
from clipper.media.visual_features import extract_visual_features, visual_activity_peaks
from clipper.storage.manifests import sha256_file
from clipper.storage.repositories import Repository

INDEX_VERSION = "index-v2"


def extract_audio_track_only(video_path: Path, audio_out: Path, sample_rate: int = 16000) -> Path:
    audio_out.parent.mkdir(parents=True, exist_ok=True)
    run_cmd([
        ffmpeg_bin(), "-y", "-v", "error", "-i", str(video_path),
        "-vn", "-ac", "1", "-ar", str(sample_rate), "-c:a", "pcm_s16le", str(audio_out),
    ], timeout=300, check=True)
    return audio_out


def index_media(repo: Repository, config: Config, source_uid: str, run_id: str,
                media_path: Path, offset_seconds: float = 0.0,
                max_seconds: float | None = None) -> dict[str, Any]:
    """Index an immutable source segment and persist timestamped numeric features."""
    source = repo.get_source(source_uid, run_id)
    if source is None:
        raise KeyError(f"unknown source {source_uid}")
    if not media_path.exists():
        repo.add_feature(source_uid, "media_missing", INDEX_VERSION, offset_seconds, offset_seconds,
                         {"path": str(media_path)}, missing_reason="source_missing")
        return {"available": False, "missing_reason": "source_missing"}
    probe = probe_media(media_path)
    checksum = source.get("checksum") or sha256_file(media_path)
    repo.update_source(
        source_uid, run_id,
        local_path=str(media_path), checksum=checksum,
        probe_json=__import__("json").dumps(probe),
        duration_seconds=probe["duration"] if probe["duration"] else source.get("duration_seconds"),
    )
    audio = extract_audio_features(
        media_path, sample_rate=config.analysis_audio_sample_rate,
        max_seconds=max_seconds, offset_seconds=offset_seconds,
        start_seconds=offset_seconds,
    )
    visual = extract_visual_features(
        media_path, sample_fps=config.analysis_sample_fps,
        max_seconds=max_seconds, offset_seconds=offset_seconds,
        start_seconds=offset_seconds,
    )
    # Store summary rows: provenance + raw summary is persisted at bounded granularity.
    repo.add_feature(source_uid, "audio_summary", audio["extractor_version"], offset_seconds,
                     offset_seconds + (audio["summary"] or {}).get("duration_seconds", 0.0),
                     audio.get("summary") or {}, confidence=1.0 if audio.get("available") else None,
                     missing_reason=audio.get("missing_reason"))
    repo.add_feature(source_uid, "visual_summary", visual["extractor_version"], offset_seconds,
                     offset_seconds + (visual["summary"] or {}).get("duration_seconds", 0.0),
                     visual.get("summary") or {}, confidence=1.0 if visual.get("available") else None,
                     missing_reason=visual.get("missing_reason"))
    # Store windows/samples at coarse persisted cadence for audit; extraction itself is deterministic.
    audio_peaks_list = audio_peaks(audio)
    visual_peaks_list = visual_activity_peaks(visual, sample_fps=config.analysis_sample_fps)
    for peak in audio_peaks_list:
        repo.add_feature(source_uid, "audio_peak", audio["extractor_version"],
                         peak["t"], peak["t"] + 0.5, peak, confidence=peak["intensity"])
    for peak in visual_peaks_list:
        repo.add_feature(source_uid, "visual_peak", visual["extractor_version"],
                         peak["t"], peak["t"] + 1.0 / config.analysis_sample_fps, peak,
                         confidence=peak["intensity"])
    if visual.get("available"):
        for cut in visual["summary"]["scene_cuts"]:
            repo.add_feature(source_uid, "scene_cut", visual["extractor_version"], cut, cut, {"t": cut})
    # Compact abnormal spans used by the pre-render quality gate. Coalescing keeps
    # long silent/frozen stretches to a handful of rows instead of one per window.
    if audio.get("available"):
        quiet = [(w["t_start"], w["t_end"]) for w in audio.get("windows", []) if float(w.get("rms", 1.0)) < 0.01]
        for a, b in coalesce_intervals(quiet):
            repo.add_feature(source_uid, "audio_quiet", audio["extractor_version"], a, b,
                             {"rms_threshold": 0.01, "duration": round(b - a, 4)}, confidence=1.0)
    if visual.get("available"):
        samples = visual.get("samples", [])
        for ftype, flag in (("visual_frozen", "frozen"), ("visual_black", "black")):
            spans = [(s["t_start"], s["t_end"]) for s in samples if s.get(flag)]
            for a, b in coalesce_intervals(spans):
                repo.add_feature(source_uid, ftype, visual["extractor_version"], a, b,
                                 {"flag": flag, "duration": round(b - a, 4)}, confidence=1.0)
    if not audio.get("available"):
        repo.add_feature(source_uid, "audio_missing", audio["extractor_version"], offset_seconds,
                         offset_seconds, {"reason": audio.get("missing_reason")},
                         missing_reason=audio.get("missing_reason"))
    transcript = {"available": False, "missing_reason": "asr_disabled", "segments": [], "summary": None}
    if getattr(config, "asr_enabled_by_default", False) and getattr(config, "offline_ml_enabled", True) and audio.get("available"):
        transcript = extract_transcript(
            media_path, sample_rate=config.analysis_audio_sample_rate,
            max_seconds=max_seconds, offset_seconds=offset_seconds,
            start_seconds=offset_seconds,
        )
        if transcript.get("available"):
            repo.add_feature(source_uid, "transcript_summary", transcript["extractor_version"],
                             offset_seconds,
                             offset_seconds + float((transcript.get("summary") or {}).get("duration_seconds", 0.0)),
                             transcript.get("summary") or {}, confidence=1.0)
            for seg in transcript.get("segments") or []:
                repo.add_feature(source_uid, "transcript_segment", transcript["extractor_version"],
                                 float(seg["start"]), float(seg["end"]), seg,
                                 confidence=float(seg.get("confidence", 0.0)))
        else:
            repo.add_feature(source_uid, "transcript_missing", transcript["extractor_version"],
                             offset_seconds, offset_seconds + (audio.get("summary") or {}).get("duration_seconds", 0.0),
                             {"reason": transcript.get("missing_reason")},
                             missing_reason=transcript.get("missing_reason"))
    return {
        "available": True,
        "probe": probe,
        "checksum": checksum,
        "audio": audio,
        "visual": visual,
        "transcript": transcript,
        "audio_peaks": audio_peaks_list,
        "visual_peaks": visual_peaks_list,
    }
