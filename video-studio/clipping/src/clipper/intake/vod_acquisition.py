"""VOD acquisition adapters and bounded, resumable source-hour processing."""
from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from clipper.config import Config
from clipper.media.index import index_media
from clipper.media.probe import probe_media
from clipper.media.tools import ffmpeg_bin, run_cmd
from clipper.paths import iso_utc, utcnow
from clipper.rights import require_acquisition_rights, require_derivative_rights
from clipper.storage.manifests import sha256_file
from clipper.storage.repositories import Repository
from clipper.twitch.chat import aggregate_chat, load_chat_jsonl, write_chat_aggregates
from clipper.twitch.chat_replay import fetch_vod_chat, save_chat_jsonl


class UnsupportedAcquisition(RuntimeError):
    """Acquisition adapter unavailable or source permission blocked; no retry loop."""


@dataclass
class VodChunkResult:
    source_uid: str
    status: str
    processed_seconds: float
    next_offset: float
    budget_remaining_seconds: float
    deferred_seconds: float
    warnings: list[str]
    error: str | None = None


class LocalFileVodAdapter:
    """Offline/fixture acquisition adapter for local, already-permitted media files."""

    name = "local_file"

    def __init__(self, paths: dict[str, Path] | None = None):
        self.paths = paths or {}

    def acquire(self, source: dict[str, Any], destination: Path) -> Path:
        raw = source.get("local_source_path") or self.paths.get(str(source.get("source_id")))
        if raw:
            path = Path(raw)
            if not path.exists():
                raise FileNotFoundError(f"local source file not found: {path}")
            return path
        raise UnsupportedAcquisition("no permitted local media path for source")


class CommandVodAdapter:
    """yt-dlp adapter (venv-only binary). Fails honestly when unsupported/unavailable."""

    name = "yt_dlp"

    def __init__(self, quality: str = "1080p", max_download_seconds: float | None = None):
        self.quality = quality
        self.max_download_seconds = max_download_seconds

    def acquire(self, source: dict[str, Any], destination: Path) -> Path:
        if source.get("acquisition_method") not in {"yt_dlp", "streamlink"}:
            raise UnsupportedAcquisition(
                "VOD acquisition requires explicit permitted method (yt_dlp/streamlink); "
                "metadata discovery does not grant download rights"
            )
        project_root = Path(__file__).resolve().parents[3]
        repo_root = project_root.parents[1]
        candidates = [
            project_root / ".venv" / "bin" / "yt-dlp",
            repo_root / ".venv" / "bin" / "yt-dlp",
        ]
        tool = next((str(c) for c in candidates if c.exists()), None)
        if not tool:
            raise UnsupportedAcquisition(
                "yt-dlp is not installed in the repo .venv; install the pinned adapter only after "
                "repository/rights audit, or supply a permitted local capture"
            )
        destination.parent.mkdir(parents=True, exist_ok=True)
        tmp = destination.parent / f".tmp-{destination.name}"
        url = source.get("url")
        if not url:
            raise UnsupportedAcquisition("source has no URL")
        ffmpeg_candidates = [
            project_root / ".venv" / "bin" / "ffmpeg",
            repo_root / ".venv" / "bin" / "ffmpeg",
        ]
        ffmpeg_bin_path = next((str(c) for c in ffmpeg_candidates if c.exists()), None)
        cmd = [
            tool, "-f", f"best[height<={self.quality.rstrip('p')}]/best",
            "--no-playlist", "-o", str(tmp),
        ]
        if ffmpeg_bin_path:
            cmd += ["--ffmpeg-location", ffmpeg_bin_path]
        if self.max_download_seconds:
            cmd += ["--download-sections", f"*0-{int(self.max_download_seconds)}"]
        cmd.append(url)
        res = run_cmd(cmd, timeout=(2 if self.max_download_seconds else 6) * 3600)
        if res.returncode != 0:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
            raise UnsupportedAcquisition(f"yt-dlp acquisition failed: {res.stderr.strip()[:300]}")
        os.replace(tmp, destination)
        return destination


class VodBudget:
    """Tracks source-media duration newly processed from VODs in one manual run."""

    def __init__(self, limit_seconds: float):
        self.limit_seconds = max(0.0, limit_seconds)
        self.charged_seconds = 0.0

    @property
    def remaining_seconds(self) -> float:
        return max(0.0, self.limit_seconds - self.charged_seconds)

    def charge(self, seconds: float) -> None:
        self.charged_seconds += max(0.0, seconds)


def process_vod(
    repo: Repository,
    config: Config,
    run_id: str,
    source_uid: str,
    adapter,
    budget: VodBudget,
    chunk_seconds: float = 300.0,
    rights_policy: dict[str, Any] | None = None,
    profile_manager=None,
    base_dir: Path | None = None,
) -> VodChunkResult:
    """Process one VOD sequentially within budget, committing offsets only after durable writes."""
    source = repo.get_source(source_uid, run_id)
    warnings: list[str] = []
    if source is None:
        return VodChunkResult(source_uid, "failed", 0.0, 0.0, budget.remaining_seconds, 0.0, [],
                              "unknown source")
    try:
        require_acquisition_rights(source, rights_policy)
    except PermissionError as exc:
        repo.update_source(source_uid, run_id, acquisition_status="blocked_rights",
                           rights_status="denied", rights_reason=str(exc), disposition="blocked",
                           skip_reason=str(exc))
        return VodChunkResult(source_uid, "blocked", 0.0, repo.get_vod_offset(source_uid)["next_offset"],
                              budget.remaining_seconds, 0.0, [], str(exc))

    data_dir = Path(base_dir) if base_dir is not None else (Path(__file__).resolve().parents[3] / "data")
    local_path = source.get("local_path")
    try:
        if not local_path or not Path(local_path).exists():
            dest = data_dir / "sources" / "vods" / source_uid / "source.mp4"
            acquired = Path(adapter.acquire(source, dest))
            local_path = str(acquired)
        probe = probe_media(Path(local_path))
        if not probe.get("has_video"):
            raise RuntimeError("source has no video stream")
        checksum = source.get("checksum") or sha256_file(Path(local_path))
        repo.update_source(source_uid, run_id, local_path=local_path, checksum=checksum,
                           probe_json=json.dumps(probe), acquisition_status="acquired",
                           acquisition_method=getattr(adapter, "name", "unknown"),
                           duration_seconds=probe["duration"])
    except UnsupportedAcquisition as exc:
        repo.update_source(source_uid, run_id, acquisition_status="blocked",
                           disposition="blocked", skip_reason=str(exc))
        return VodChunkResult(source_uid, "blocked", 0.0, repo.get_vod_offset(source_uid)["next_offset"],
                              budget.remaining_seconds, 0.0, [], str(exc))
    except Exception as exc:
        repo.update_source(source_uid, run_id, acquisition_status="failed", disposition="failed",
                           skip_reason=f"{type(exc).__name__}: {exc}")
        return VodChunkResult(source_uid, "failed", 0.0, repo.get_vod_offset(source_uid)["next_offset"],
                              budget.remaining_seconds, 0.0, [], str(exc))

    offset_state = repo.get_vod_offset(source_uid)
    next_offset = float(offset_state["next_offset"])
    total_duration = float(probe["duration"])
    if next_offset >= total_duration - 0.05:
        repo.update_source(source_uid, run_id, acquisition_status="processed",
                           disposition="processed", skip_reason=None)
        return VodChunkResult(source_uid, "already_complete", 0.0, next_offset,
                              budget.remaining_seconds, 0.0, warnings)

    remaining_media = total_duration - next_offset
    allowance = min(chunk_seconds, remaining_media, budget.remaining_seconds)
    if allowance <= 0.05:
        repo.update_source(source_uid, run_id, acquisition_status="deferred",
                           disposition="deferred", skip_reason="VOD source-hour budget reached; resume next run",
                           deferred_seconds=remaining_media)
        return VodChunkResult(source_uid, "deferred", 0.0, next_offset, budget.remaining_seconds,
                              remaining_media, warnings, "budget_reached")

    # Rights must also pass before derivative feature/media processing.
    try:
        require_derivative_rights(repo.get_source(source_uid, run_id) or source, "analysis", rights_policy)
    except PermissionError as exc:
        repo.update_source(source_uid, run_id, acquisition_status="blocked_rights",
                           disposition="blocked", skip_reason=str(exc))
        return VodChunkResult(source_uid, "blocked", 0.0, next_offset, budget.remaining_seconds,
                              remaining_media, [], str(exc))

    try:
        indexed = index_media(repo, config, source_uid, run_id, Path(local_path),
                              offset_seconds=next_offset, max_seconds=allowance)
        if not indexed.get("available"):
            raise RuntimeError(f"indexing failed: {indexed.get('missing_reason')}")
        # Persist optional chat aggregates aligned to source-media time. Missing replay is null.
        chat_path = data_dir / "chat" / f"{source.get('source_id')}.jsonl"
        base_ts = source.get("source_started_at") or source.get("created_at") or source.get("published_at")
        chat_meta: dict[str, Any] = {"available": False}
        if not chat_path.exists() and getattr(config, "chat_replay_enabled", True) \
                and getattr(adapter, "name", "") != "local_file":
            replay = fetch_vod_chat(
                str(source.get("source_id") or ""), start_seconds=0.0, end_seconds=total_duration,
                base_ts_iso=base_ts,
            )
            chat_meta = {
                "available": replay.get("available"),
                "events": len(replay.get("events") or []),
                "requests": replay.get("requests"),
                "truncated": replay.get("truncated"),
                "reason": replay.get("reason"),
            }
            if replay.get("events"):
                save_chat_jsonl(chat_path, replay["events"])
            else:
                warnings.append(
                    f"chat_replay_unavailable: {replay.get('reason') or 'no_events'} "
                    f"after {replay.get('requests', 0)} requests"
                )
            repo.add_feature(source_uid, "chat_replay_meta", "chat-replay-v1", next_offset,
                             next_offset + allowance, chat_meta,
                             confidence=1.0 if replay.get("available") else None,
                             missing_reason=None if replay.get("available") else (replay.get("reason") or "no_chat_events"))
        if chat_path.exists():
            events = load_chat_jsonl(chat_path)
            aggregates = aggregate_chat(events, bucket_seconds=1.0, source_start_ts=base_ts)
            if aggregates.get("available"):
                for bucket in aggregates["buckets"]:
                    repo.add_chat_bucket(source_uid, float(bucket.get("media_time", bucket["bucket_start"])),
                                         bucket["messages"], bucket["unique_chatters"],
                                         bucket["emote_diversity"])
                write_chat_aggregates(data_dir / "chat" / "aggregates" / f"{source_uid}.json",
                                      aggregates)
                if not chat_meta.get("available"):
                    chat_meta = {"available": True, "events": len(events)}
            else:
                warnings.append("chat_unavailable: chat replay file had no valid aligned events")
        else:
            warnings.append("chat_unavailable: VOD chat replay not assumed; scoring uses other signals")
            repo.add_feature(source_uid, "chat_missing", "chat-v1", next_offset,
                             next_offset + allowance, {"reason": "no_chat_replay"},
                             missing_reason="no_chat_replay")
        # Durable commit happens after features are committed to SQLite.
        new_offset = min(total_duration, next_offset + allowance)
        analysed = float(offset_state["analysed_seconds"]) + allowance
        charged = float(offset_state["budget_charged_seconds"]) + allowance
        repo.commit_vod_offset(source_uid, new_offset, new_offset, analysed, charged)
        budget.charge(allowance)
        status = "processed" if new_offset >= total_duration - 0.05 else "partial"
        deferred = max(0.0, total_duration - new_offset)
        repo.update_source(
            source_uid, run_id,
            acquisition_status="processed" if status == "processed" else "partial",
            disposition="processed" if status == "processed" else "partial",
            processed_seconds=analysed, deferred_seconds=deferred,
        )
        return VodChunkResult(source_uid, status, allowance, new_offset, budget.remaining_seconds,
                              deferred, warnings)
    except Exception as exc:
        repo.update_source(source_uid, run_id, acquisition_status="failed", disposition="failed",
                           skip_reason=f"{type(exc).__name__}: {exc}")
        return VodChunkResult(source_uid, "failed", 0.0, next_offset, budget.remaining_seconds,
                              remaining_media, warnings, str(exc))
