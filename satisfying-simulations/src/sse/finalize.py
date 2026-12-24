"""Phase 8 evidence finalization for a verified run.

Generates the standard QA inspection artifacts from the final MP4 and audio
master (9-frame contact sheet, asset-hero cover, 20-frame timeline storyboard,
full-resolution key frames, audio waveform/spectrogram), updates the manifest
artifact/hash fields, and writes a compact evidence summary for the agent. QA
scoring and human review notes remain an explicit agent step.
"""
from __future__ import annotations

import gzip
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sse.assets import file_sha256
from sse.export.verify import verify_export
from sse.paths import SSE_ROOT
from sse.rendering.artifacts import (
    cover_from_asset_image,
    extract_cover,
    extract_jpg_frame,
    make_audio_visuals,
    make_contact_sheet,
    make_storyboard,
)
from sse.run import load_and_validate_spec, update_manifest


def _rel(run_dir: Path, path: Path) -> str:
    try:
        return str(Path(path).resolve().relative_to(Path(run_dir).resolve()))
    except ValueError:
        return str(path)


def _resolve_asset_path(run_dir: Path, rel: str) -> Path | None:
    """Resolve a manifest asset path stored relative to SSE_ROOT or run_dir."""
    candidate = Path(rel)
    if candidate.is_absolute():
        return candidate if candidate.is_file() else None
    for base in (Path(run_dir), SSE_ROOT):
        path = (base / candidate).resolve()
        if path.is_file():
            return path
    return None


def _choose_cover_frame(run_dir: Path, spec: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
    burst = meta.get("burst_time_s", meta.get("payoff_time_s"))
    burst = float(burst) if burst is not None else float(meta["duration_seconds"])
    threshold = 0.75
    for rule in spec["simulation"]["rules"]:
        if rule.get("id") == "burst_rule":
            threshold = float(rule["conditions"]["fill_threshold"])
            break
    best: dict[str, Any] | None = None
    frames_path = run_dir / "baked" / "frames.jsonl.gz"
    with gzip.open(frames_path, "rt", encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            frame = json.loads(line)
            time_s = float(frame["time_s"])
            if time_s >= burst - 1e-6:
                break
            fill = float(frame["fill_ratio"])
            if fill <= threshold + 1e-6 and (best is None or fill >= best["fill_ratio"]):
                best = {
                    "time_s": time_s,
                    "fill_ratio": fill,
                    "entity_count": int(frame["entity_count"]),
                    "frame_index": int(frame["frame_index"]),
                }
    if best is None:
        best = {
            "time_s": max(0.0, burst - 1.0 / 30.0),
            "fill_ratio": None,
            "entity_count": None,
            "frame_index": None,
        }
    return best


def finalize_run(run_dir: Path) -> dict[str, Any]:
    run_dir = Path(run_dir)
    spec = load_and_validate_spec(run_dir / "spec.json")
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    meta = json.loads((run_dir / "baked" / "bake.json").read_text(encoding="utf-8"))
    final_video = run_dir / "exports" / spec["output_name"]
    if not final_video.is_file():
        raise FileNotFoundError(
            f"final verified MP4 not found: {final_video}; run `pipeline.py export --run-dir {run_dir}` first"
        )

    verify_path = run_dir / "qa" / "verify_report.json"
    verify_report: dict[str, Any] | None = None
    if verify_path.is_file():
        try:
            candidate = json.loads(verify_path.read_text(encoding="utf-8"))
            recorded_hash = (manifest.get("hashes") or {}).get("output_sha256")
            if candidate.get("passed") is True and recorded_hash == file_sha256(final_video):
                verify_report = candidate
        except Exception:  # noqa: BLE001
            verify_report = None
    if verify_report is None:
        verify_report = verify_export(final_video, spec)
        verify_path.parent.mkdir(parents=True, exist_ok=True)
        verify_path.write_text(json.dumps(verify_report, indent=2) + "\n", encoding="utf-8")
    if not verify_report.get("passed"):
        raise RuntimeError(
            "final MP4 failed verification; fix export before finalizing evidence: "
            + "; ".join(verify_report.get("errors", []))
        )

    duration = float(verify_report.get("duration") or (
        float(meta["duration_seconds"]) + float((meta.get("loop_transition") or {}).get("seconds", 0.4))
    ))
    percentages = [int(p) for p in spec["qa"]["contact_sheet_percentages"]]
    if len(percentages) != 9:
        percentages = [0, 5, 10, 25, 50, 75, 90, 95, 100]

    contact_path = run_dir / "contact-sheets" / "contact-sheet.jpg"
    contact_report = make_contact_sheet(
        final_video,
        contact_path,
        duration_seconds=duration,
        percentages=percentages,
    )

    cover_frame = _choose_cover_frame(run_dir, spec, meta)
    cover_path = run_dir / "exports" / "cover.jpg"
    asset_info = manifest.get("asset") or {}
    hero_rel = asset_info.get("main_asset_image")
    hero_source: Path | None = None
    if isinstance(hero_rel, str) and hero_rel.strip():
        hero_source = _resolve_asset_path(run_dir, hero_rel)
    if hero_source is not None:
        cover_report = cover_from_asset_image(hero_source, cover_path)
    else:
        cover_report = extract_cover(final_video, cover_path, float(cover_frame["time_s"]))
        cover_report["source_kind"] = "video_frame_fallback"

    storyboard_path = run_dir / "previews" / "inspection" / "full_timeline_storyboard.jpg"
    storyboard_report = make_storyboard(
        final_video,
        storyboard_path,
        duration_seconds=duration,
        frame_count=20,
    )

    loop_seconds = float((meta.get("loop_transition") or {}).get("seconds", 0.4))
    burst = meta.get("burst_time_s", meta.get("payoff_time_s"))
    burst = float(burst) if burst is not None else float(meta["duration_seconds"])
    hold_end = max(0.0, float(meta["duration_seconds"]) - 0.05)
    key_frame_times = {
        "frame_0000_first_frame.jpg": 0.0,
        "frame_first_split.jpg": float(meta.get("first_split_time_s") or duration * 0.05),
        "frame_dense_90pct.jpg": max(0.0, burst * 0.9),
        "frame_dense_preburst_cover.jpg": float(cover_frame["time_s"]),
        "frame_burst.jpg": min(duration - 0.05, burst + 1.0 / 30.0),
        "frame_burst_plus.jpg": min(duration - 0.05, burst + 0.6),
        "frame_hold_end.jpg": min(duration - 0.05, hold_end),
        "frame_loop_fade.jpg": min(duration - 0.05, float(meta["duration_seconds"]) + loop_seconds * 0.5),
        "frame_final.jpg": max(0.0, duration - 0.05),
    }
    key_frames_dir = run_dir / "qa" / "frames"
    key_frames_dir.mkdir(parents=True, exist_ok=True)
    key_frames: dict[str, dict[str, Any]] = {}
    for filename, time_s in key_frame_times.items():
        key_frames[filename] = extract_jpg_frame(final_video, time_s, key_frames_dir / filename)

    audio_waveform = run_dir / "qa" / "audio_waveform.png"
    audio_spectrogram = run_dir / "qa" / "audio_spectrogram.png"
    audio_visuals = make_audio_visuals(
        run_dir / "audio" / "audio_master.wav",
        audio_waveform,
        audio_spectrogram,
    )

    artifacts_update = {
        "final_mp4": _rel(run_dir, final_video),
        "verify_report": _rel(run_dir, verify_path),
        "contact_sheet": _rel(run_dir, contact_path),
        "cover": _rel(run_dir, cover_path),
        "qa_inspection_storyboard": _rel(run_dir, storyboard_path),
        "qa_frames_dir": _rel(run_dir, key_frames_dir) + "/",
        "audio_waveform": _rel(run_dir, audio_waveform),
        "audio_spectrogram": _rel(run_dir, audio_spectrogram),
    }
    hashes_update = {
        "output_sha256": file_sha256(final_video),
        "cover_sha256": file_sha256(cover_path),
        "contact_sheet_sha256": file_sha256(contact_path),
        "storyboard_sha256": file_sha256(storyboard_path),
        "audio_waveform_sha256": file_sha256(audio_waveform),
        "audio_spectrogram_sha256": file_sha256(audio_spectrogram),
    }
    current_status = manifest.get("status")
    updates: dict[str, Any] = {
        "artifacts": artifacts_update,
        "hashes": hashes_update,
        "qa_evidence": {
            "finalized_at": datetime.now(timezone.utc).isoformat(),
            "duration_seconds": duration,
            "cover_source": cover_report.get("source_kind"),
            "cover_source_image": cover_report.get("source"),
            "main_asset": asset_info.get("main_asset"),
            "cover_time_s": cover_report.get("time_s"),
            "cover_fill_ratio": cover_frame.get("fill_ratio"),
            "cover_entity_count": cover_frame.get("entity_count"),
            "key_frames": {name: info["time_s"] for name, info in key_frames.items()},
            "storyboard_frame_count": storyboard_report["frame_count"],
            "contact_sheet_percentages": percentages,
        },
    }
    if current_status != "completed":
        updates["status"] = "qa_evidence_ready"
    update_manifest(run_dir, updates)

    summary = {
        "video_id": spec["video_id"],
        "title": spec["title"],
        "run_dir": str(run_dir),
        "status": updates.get("status", current_status),
        "asset": manifest.get("asset"),
        "final_mp4": artifacts_update["final_mp4"],
        "cover": artifacts_update["cover"],
        "contact_sheet": artifacts_update["contact_sheet"],
        "storyboard": artifacts_update["qa_inspection_storyboard"],
        "key_frames": {name: _rel(run_dir, key_frames_dir / name) for name in key_frame_times},
        "audio_waveform": artifacts_update["audio_waveform"],
        "audio_spectrogram": artifacts_update["audio_spectrogram"],
        "duration_seconds": duration,
        "cover_source": cover_report.get("source_kind"),
        "cover_source_image": cover_report.get("source"),
        "main_asset": asset_info.get("main_asset"),
        "cover_time_s": cover_report.get("time_s"),
        "cover_fill_ratio": cover_frame.get("fill_ratio"),
        "cover_entity_count": cover_frame.get("entity_count"),
        "verify": {
            "passed": verify_report.get("passed"),
            "duration": verify_report.get("duration"),
            "loudness_lufs": verify_report.get("loudness_lufs"),
            "true_peak_dbtp": verify_report.get("true_peak_dbtp"),
            "size_bytes": verify_report.get("size_bytes"),
            "video": verify_report.get("video"),
            "audio": verify_report.get("audio"),
        },
        "bake": {
            "seed": meta.get("seed"),
            "frame_count": meta.get("frame_count"),
            "duration_seconds": meta.get("duration_seconds"),
            "first_split_time_s": meta.get("first_split_time_s"),
            "burst_time_s": meta.get("burst_time_s", meta.get("payoff_time_s")),
            "peak_entity_count": meta.get("peak_entity_count"),
            "event_count": meta.get("event_count"),
            "state_hash": meta.get("state_hash"),
            "event_log_sha256": meta.get("event_log_sha256"),
        },
        "hashes": hashes_update,
    }
    summary_path = run_dir / "qa" / "evidence_summary.json"
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    summary["evidence_summary"] = _rel(run_dir, summary_path)
    return summary
