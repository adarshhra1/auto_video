"""Bounded live capture: <= configured concurrency, monotonic 2-hour deadline, atomic segments."""
from __future__ import annotations

import hashlib
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from clipper.config import Config
from clipper.intake.segment_buffer import SegmentBuffer, SegmentBufferError
from clipper.media.tools import ffmpeg_bin, run_cmd
from clipper.storage.repositories import Repository
from clipper.telemetry.resource_monitor import ResourceGate
from clipper.twitch.auth import AuthRequired


@dataclass
class LiveSegment:
    seq: int
    start_offset: float
    duration: float
    data: bytes


@dataclass
class LiveCaptureResult:
    source_uid: str
    status: str
    segments: int
    captured_seconds: float
    reason: str | None = None
    retries: int = 0
    first_segment_wall: float | None = None


class LocalFileLiveAdapter:
    """Deterministic fixture adapter that emits real MP4 segments from a local file."""

    name = "local_file_live"

    def __init__(self, path: Path, segment_seconds: int = 5, max_segments: int | None = None):
        self.path = Path(path)
        self.segment_seconds = segment_seconds
        self.max_segments = max_segments

    def segments(self, total_seconds: float, deadline_monotonic: float, clock: Callable[[], float]):
        import tempfile

        import shutil

        tmp_root = Path(__file__).resolve().parents[3] / "tmp"
        tmp_root.mkdir(parents=True, exist_ok=True)
        tmp_dir = Path(tempfile.mkdtemp(prefix="live_fixture_", dir=str(tmp_root)))
        try:
            out_pattern = tmp_dir / "seg-%04d.mp4"
            res = run_cmd([
                ffmpeg_bin(), "-y", "-v", "error", "-i", str(self.path),
                "-c", "copy", "-f", "segment", "-segment_time", str(self.segment_seconds),
                "-reset_timestamps", "1", str(out_pattern),
            ], timeout=300)
            if res.returncode != 0:
                raise RuntimeError(f"fixture segmenting failed: {res.stderr[:200]}")
            files = sorted(tmp_dir.glob(out_pattern.name.replace("%04d", "*")))
            seq = 0
            offset = 0.0
            for file in files:
                if self.max_segments is not None and seq >= self.max_segments:
                    break
                if clock() >= deadline_monotonic:
                    break
                data = file.read_bytes()
                # Segment durations are nominal; probe-based buffer records actual media.
                duration = min(float(self.segment_seconds), max(0.0, total_seconds - offset))
                seq += 1
                yield LiveSegment(seq=seq, start_offset=offset, duration=duration, data=data)
                offset += duration
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)


class StreamlinkLiveAdapter:
    """Bounded live capture adapter using repo-local Streamlink + FFmpeg segmenter.

    Caller must pass a permitted live stream URL; rights checks remain fail-closed
    outside this adapter.
    """

    name = "streamlink_live"

    def __init__(self, url: str, quality: str = "720p", segment_seconds: int = 5):
        self.url = url
        self.quality = quality
        self.segment_seconds = segment_seconds

    @staticmethod
    def find_binary() -> Path | None:
        project_root = Path(__file__).resolve().parents[3]
        repo_root = project_root.parents[1]
        candidates = [
            project_root / ".venv" / "bin" / "streamlink",
            repo_root / ".venv" / "bin" / "streamlink",
        ]
        return next((c for c in candidates if c.exists()), None)

    def _streamlink_quality(self) -> str:
        quality = (self.quality or "best").strip()
        # Twitch reports 60 fps qualities as e.g. 720p60 rather than plain 720p.
        if quality in {"720p", "1080p"}:
            return f"{quality}60"
        return quality

    def segments(self, total_seconds: float, deadline_monotonic: float, clock: Callable[[], float]):
        import shutil
        import subprocess
        import tempfile

        tool = self.find_binary()
        if tool is None:
            raise AuthRequired("streamlink is not installed in the repo .venv")
        if not self.url:
            raise AuthRequired("StreamlinkLiveAdapter requires a permitted stream URL")

        tmp_root = Path(__file__).resolve().parents[3] / "tmp"
        tmp_root.mkdir(parents=True, exist_ok=True)
        tmp_dir = Path(tempfile.mkdtemp(prefix="streamlink_live_", dir=str(tmp_root)))
        out_pattern = tmp_dir / "seg-%04d.mp4"
        streamlink_proc: subprocess.Popen[bytes] | None = None
        ffmpeg_proc: subprocess.Popen[bytes] | None = None
        emitted: set[Path] = set()
        seq = 0
        offset = 0.0
        try:
            streamlink_proc = subprocess.Popen(
                [str(tool), "--stdout", "--loglevel", "error", self.url, self._streamlink_quality()],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            assert streamlink_proc.stdout is not None
            ffmpeg_proc = subprocess.Popen(
                [
                    ffmpeg_bin(), "-y", "-v", "error", "-i", "pipe:0",
                    "-c", "copy", "-f", "segment", "-segment_time", str(self.segment_seconds),
                    "-reset_timestamps", "1", str(out_pattern),
                ],
                stdin=streamlink_proc.stdout,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
            )
            streamlink_proc.stdout.close()

            while clock() < deadline_monotonic:
                files = sorted(tmp_dir.glob("seg-*.mp4"))
                # Only emit completed segments (all but the last while ffmpeg is running).
                ready = files[:-1] if ffmpeg_proc.poll() is None else files
                for file in ready:
                    if file in emitted:
                        continue
                    emitted.add(file)
                    data = file.read_bytes()
                    if not data:
                        continue
                    seq += 1
                    duration = float(self.segment_seconds)
                    yield LiveSegment(seq=seq, start_offset=offset, duration=duration, data=data)
                    offset += duration
                if ffmpeg_proc.poll() is not None:
                    break
                time.sleep(0.25)

            if seq == 0 and streamlink_proc.poll() not in (None, 0):
                stderr = (streamlink_proc.stderr.read() if streamlink_proc.stderr else b"").decode(errors="replace")
                raise AuthRequired(f"streamlink capture failed: {stderr.strip()[:300]}")
        finally:
            for proc in (ffmpeg_proc, streamlink_proc):
                if proc is not None and proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        proc.kill()
            shutil.rmtree(tmp_dir, ignore_errors=True)


class LiveCaptureManager:
    def __init__(self, repo: Repository, config: Config, base_dir: Path,
                 resource_gate: ResourceGate | None = None,
                 monotonic: Callable[[], float] | None = None,
                 cancel_event: threading.Event | None = None):
        self.repo = repo
        self.config = config
        self.base_dir = base_dir
        self.resource_gate = resource_gate
        self.monotonic = monotonic or time.monotonic
        self.cancel_event = cancel_event or threading.Event()

    def capture_sources(self, run_id: str, sources: list[dict[str, Any]],
                        adapters: dict[str, Any], max_retries: int = 2) -> dict[str, LiveCaptureResult]:
        """Capture up to max_concurrent_live_captures live sources in parallel."""
        selected = [s for s in sources if s.get("selected")][: self.config.max_concurrent_live_captures]
        results: dict[str, LiveCaptureResult] = {}
        if not selected:
            return results
        deadline = self.monotonic() + self.config.max_live_run_hours * 3600.0
        with ThreadPoolExecutor(max_workers=min(self.config.max_concurrent_live_captures, len(selected))) as pool:
            futures = {
                pool.submit(self._capture_one, run_id, source, adapters.get(source["source_uid"]),
                            deadline, max_retries): source
                for source in selected
            }
            for fut, source in futures.items():
                uid = source["source_uid"]
                try:
                    results[uid] = fut.result()
                except Exception as exc:
                    self.repo.add_failure(run_id, uid, "live_capture", type(exc).__name__, str(exc))
                    results[uid] = LiveCaptureResult(uid, "failed", 0, 0.0, str(exc))
                    self.repo.update_source(uid, run_id, acquisition_status="failed",
                                            disposition="failed", skip_reason=str(exc))
        return results

    def _capture_one(self, run_id: str, source: dict[str, Any], adapter, deadline: float,
                     max_retries: int) -> LiveCaptureResult:
        uid = source["source_uid"]
        source_id = str(source.get("source_id"))
        if adapter is None:
            msg = "no permitted live acquisition adapter configured (blocked, not an infinite retry)"
            self.repo.update_source(uid, run_id, acquisition_status="blocked", disposition="blocked",
                                    skip_reason=msg, rights_reason=msg)
            return LiveCaptureResult(uid, "blocked", 0, 0.0, msg)
        project_root = Path(__file__).resolve().parents[3]
        if source.get("local_source_path"):
            try:
                probe = __import__("clipper.media.probe", fromlist=["probe_media"]).probe_media(Path(source["local_source_path"]))
                total_seconds = float(probe.get("duration") or 0.0)
            except Exception:
                total_seconds = 0.0
        else:
            total_seconds = 0.0
        buffer = SegmentBuffer(self.repo, self.config, self.base_dir, uid)
        seq = 0
        captured = 0.0
        retries = 0
        status = "completed"
        reason = None
        first_segment_wall: float | None = None
        attempt = 0
        while attempt <= max_retries:
            attempt += 1
            try:
                for seg in adapter.segments(total_seconds, deadline, self.monotonic):
                    if self.cancel_event.is_set():
                        status, reason = "cancelled", "cancelled by user"
                        break
                    if self.monotonic() >= deadline:
                        status, reason = "timed_out", "max_live_run_hours reached"
                        break
                    if self.resource_gate and not self.resource_gate.can_start_acquisition():
                        status, reason = "paused_disk_reserve", "free disk reserve reached"
                        break
                    if first_segment_wall is None:
                        # Adapters emit a completed segment once it ends, so the
                        # media start wall time is roughly now minus its duration.
                        first_segment_wall = time.time() - float(seg.duration) + float(seg.start_offset)
                    seq += 1
                    promoted = buffer.write_segment(seq, seg.start_offset, seg.duration, seg.data)
                    captured += float(promoted["duration"])
                if status == "cancelled":
                    break
                if self.monotonic() >= deadline:
                    status, reason = "timed_out", "max_live_run_hours reached"
                break
            except SegmentBufferError as exc:
                retries += 1
                reason = f"segment_corrupt: {exc}"
                if retries > max_retries:
                    status = "failed"
                    break
                continue
            except AuthRequired as exc:
                status, reason = "blocked_chat_or_capture", str(exc)
                break
            except Exception as exc:
                retries += 1
                reason = f"{type(exc).__name__}: {exc}"
                if retries > max_retries:
                    status = "failed"
                    break
                continue
        if status == "completed" and self.monotonic() >= deadline:
            status, reason = "timed_out", "max_live_run_hours reached"
        repo_status = {
            "completed": "captured",
            "timed_out": "captured_partial_timeout",
            "cancelled": "cancelled",
            "paused_disk_reserve": "paused",
        }.get(status, status)
        self.repo.update_source(
            uid, run_id, acquisition_status=repo_status, disposition=status,
            skip_reason=reason, acquired_seconds=captured,
            source_started_at=source.get("source_started_at") or source.get("created_at"),
        )
        return LiveCaptureResult(uid, status, seq, captured, reason, retries, first_segment_wall)
