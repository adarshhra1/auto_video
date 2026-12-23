"""Offline local ASR (faster-whisper) with confidence gating for captions/signals.

Model resolution is strictly local: environment override, repo `models/`, or an
already-cached Hugging Face snapshot. No hosted transcription endpoints are used.
"""
from __future__ import annotations

import math
import os
from pathlib import Path
from typing import Any

from clipper.media.audio_features import decode_pcm

ASR_EXTRACTOR_VERSION = "asr-faster-whisper-v1"
_MODEL_CACHE: dict[str, Any] = {}


def find_local_whisper_model() -> Path | None:
    env_path = os.environ.get("CLIPPER_WHISPER_MODEL")
    if env_path and Path(env_path).expanduser().exists():
        return Path(env_path).expanduser()
    project_root = Path(__file__).resolve().parents[3]
    repo_root = project_root.parents[1]
    for base in (project_root / "models", repo_root / "models"):
        if base.exists():
            for candidate in sorted(base.iterdir()):
                if candidate.is_dir() and (candidate / "model.bin").exists():
                    return candidate
                if candidate.is_file() and candidate.name.startswith("model") and candidate.stat().st_size > 1_000_000:
                    return candidate
    hf_root = Path(os.environ.get("HF_HOME", Path.home() / ".cache" / "huggingface")) / "hub"
    for pattern in ("models--Systran--faster-whisper-base.en", "models--Systran--faster-whisper-base",
                    "models--*faster-whisper*"):
        for model_dir in sorted(hf_root.glob(pattern)):
            snapshots = model_dir / "snapshots"
            if not snapshots.exists():
                continue
            for snap in sorted(snapshots.iterdir(), reverse=True):
                if (snap / "model.bin").exists():
                    return snap
    return None


def _load_model(path: Path):
    key = str(path.resolve())
    if key not in _MODEL_CACHE:
        from faster_whisper import WhisperModel

        _MODEL_CACHE[key] = WhisperModel(
            key, device="cpu", compute_type="int8", local_files_only=True
        )
    return _MODEL_CACHE[key]


def extract_transcript(
    path: Path,
    sample_rate: int = 16000,
    max_seconds: float | None = None,
    offset_seconds: float = 0.0,
    start_seconds: float = 0.0,
    min_confidence: float = 0.42,
    language: str | None = None,
) -> dict[str, Any]:
    base: dict[str, Any] = {
        "extractor_version": ASR_EXTRACTOR_VERSION,
        "source_id": str(path),
        "offset_seconds": offset_seconds,
        "available": False,
        "missing_reason": None,
        "segments": [],
        "summary": None,
        "model": None,
    }
    model_path = find_local_whisper_model()
    if model_path is None:
        base["missing_reason"] = "local_whisper_model_not_found"
        return base
    base["model"] = str(model_path)
    samples, error = decode_pcm(path, sample_rate, max_seconds, start_seconds)
    if samples is None or len(samples) == 0:
        base["missing_reason"] = error or "empty_audio"
        return base
    try:
        model = _load_model(model_path)
        raw_segments, info = model.transcribe(
            samples, beam_size=5, vad_filter=True, word_timestamps=True,
            condition_on_previous_text=False, language=language,
        )
        segments: list[dict[str, Any]] = []
        for seg in raw_segments:
            text = str(seg.text or "").strip()
            if not text:
                continue
            avg_logprob = float(seg.avg_logprob if seg.avg_logprob is not None else -1.0)
            no_speech = float(seg.no_speech_prob if seg.no_speech_prob is not None else 0.0)
            confidence = max(0.0, min(1.0, math.exp(avg_logprob))) * max(0.0, 1.0 - no_speech)
            confident = (
                confidence >= min_confidence
                and avg_logprob >= -0.85
                and no_speech <= 0.6
                and len(text) >= 2
            )
            words = []
            for w in (seg.words or []):
                word_text = str(w.word or "").strip()
                if not word_text:
                    continue
                words.append({
                    "word": word_text,
                    "start": round(offset_seconds + float(w.start), 3),
                    "end": round(offset_seconds + float(w.end), 3),
                    "probability": round(float(w.probability if w.probability is not None else confidence), 4),
                })
            segments.append({
                "start": round(offset_seconds + float(seg.start), 3),
                "end": round(offset_seconds + float(seg.end), 3),
                "text": text,
                "confidence": round(confidence, 4),
                "avg_logprob": round(avg_logprob, 4),
                "no_speech_prob": round(no_speech, 4),
                "confident": confident,
                "words": words,
            })
        base["language"] = getattr(info, "language", None)
        base["language_probability"] = round(float(getattr(info, "language_probability", 0.0) or 0.0), 4)
        base["segments"] = segments
        base["available"] = True
        confident_segments = [s for s in segments if s["confident"]]
        base["summary"] = {
            "duration_seconds": round(len(samples) / sample_rate, 4),
            "segments": len(segments),
            "confident_segments": len(confident_segments),
            "confidence_threshold": min_confidence,
            "spoken_seconds": round(sum(max(0.0, s["end"] - s["start"]) for s in confident_segments), 3),
            "language": base.get("language"),
            "model": str(model_path),
        }
        return base
    except Exception as exc:
        base["missing_reason"] = f"asr_error:{type(exc).__name__}:{str(exc)[:160]}"
        return base


def transcript_cues_for_window(
    segments: list[dict[str, Any]],
    start_seconds: float,
    end_seconds: float,
    min_confidence: float = 0.42,
) -> list[dict[str, Any]]:
    """Return clip-local caption cues from confident transcript segments."""
    cues: list[dict[str, Any]] = []
    for row in segments:
        value = row.get("value") if isinstance(row.get("value"), dict) else row
        if not value:
            continue
        if value.get("confident") is False:
            continue
        confidence = float(value.get("confidence", 0.0))
        if confidence < min_confidence:
            continue
        s = max(start_seconds, float(value.get("start", row.get("t_start", 0.0))))
        e = min(end_seconds, float(value.get("end", row.get("t_end", 0.0))))
        if e - s < 0.4:
            continue
        text = str(value.get("text") or "").strip()
        if not text:
            continue
        cues.append({
            "start": round(s - start_seconds, 3),
            "end": round(e - start_seconds, 3),
            "text": text,
            "confidence": round(confidence, 4),
            "source_start": round(s, 3),
            "source_end": round(e, 3),
        })
    cues.sort(key=lambda c: (c["start"], c["end"]))
    return cues
