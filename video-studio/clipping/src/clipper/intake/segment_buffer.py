"""Atomic segmented capture buffer with rollback/quarantine and rolling retention."""
from __future__ import annotations

import os
import sqlite3
import tempfile
from pathlib import Path
from typing import Any

from clipper.config import Config
from clipper.media.probe import probe_media
from clipper.storage.manifests import sha256_file
from clipper.storage.repositories import Repository


class SegmentBufferError(RuntimeError):
    pass


class SegmentBuffer:
    """Writes temp -> probe -> checksum -> fsync -> atomic rename -> DB commit.

    Incomplete/corrupt temp files are never exposed as complete segments; restart
    reconciliation recovers valid completed segments and quarantines the rest.
    """

    def __init__(self, repo: Repository, config: Config, base_dir: Path, source_uid: str,
                 source_media_start_utc: str | None = None):
        self.repo = repo
        self.config = config
        self.source_uid = source_uid
        self.source_dir = base_dir / "sources" / "segments" / source_uid
        self.durable_dir = self.source_dir / "complete"
        self.tmp_dir = self.source_dir / "tmp"
        self.quarantine_dir = self.source_dir / "quarantine"
        for directory in (self.durable_dir, self.tmp_dir, self.quarantine_dir):
            directory.mkdir(parents=True, exist_ok=True)
        self.source_media_start_utc = source_media_start_utc

    def write_segment(self, seq: int, start_offset: float, duration: float, content: bytes) -> dict[str, Any]:
        """Atomically promote one complete segment. Raises on corrupt media."""
        tmp_path = self.tmp_dir / f".tmp-seg-{seq:06d}.mp4.part"
        final_path = self.durable_dir / f"seg_{seq:06d}.mp4"
        try:
            with open(tmp_path, "wb") as fh:
                fh.write(content)
                fh.flush()
                os.fsync(fh.fileno())
            probe = probe_media(tmp_path)
            if not probe.get("has_video"):
                raise SegmentBufferError("segment has no video stream")
            if probe.get("duration", 0) <= 0:
                raise SegmentBufferError("segment duration is zero")
            checksum = sha256_file(tmp_path)
            os.replace(tmp_path, final_path)
            try:
                dir_fd = os.open(self.durable_dir, os.O_RDONLY)
                try:
                    os.fsync(dir_fd)
                finally:
                    os.close(dir_fd)
            except OSError:
                pass
            self.repo.add_segment(
                self.source_uid, seq, start_offset, duration, str(final_path), checksum, probe
            )
            source = self.repo.get_source(self.source_uid)
            if source:
                acquired = float(source.get("acquired_seconds") or 0.0) + duration
                self.repo.conn.execute(
                    "UPDATE sources SET acquired_seconds = ?, updated_at = strftime('%Y-%m-%dT%H:%M:%SZ','now') WHERE source_uid = ?",
                    (acquired, self.source_uid),
                )
                self.repo.conn.commit()
            return {
                "segment_uid": "seg_" + __import__("hashlib").sha256(
                    f"{self.source_uid}:{seq}".encode()).hexdigest()[:20],
                "seq": seq, "path": str(final_path), "checksum": checksum,
                "duration": duration, "probe": probe,
            }
        except Exception as exc:
            self._quarantine(tmp_path, f"seg_{seq:06d}.failed")
            raise SegmentBufferError(str(exc)) from exc

    def _quarantine(self, path: Path, name: str) -> Path | None:
        if not path.exists():
            return None
        target = self.quarantine_dir / f"{name}-{os.getpid()}-{id(path)}"
        try:
            os.replace(path, target)
        except OSError:
            try:
                os.unlink(path)
            except OSError:
                pass
            return None
        return target

    def reconcile(self) -> dict[str, Any]:
        """Reconcile temp files, DB rows and checksums after an interruption."""
        recovered: list[str] = []
        quarantined: list[str] = []
        for tmp in sorted(self.tmp_dir.glob("*")):
            target = self._quarantine(tmp, tmp.name.lstrip("."))
            if target:
                quarantined.append(str(target))
        missing: list[str] = []
        for seg in self.repo.list_segments(self.source_uid):
            path = Path(seg["path"])
            if not path.exists():
                self.repo.conn.execute(
                    "UPDATE segments SET status = 'quarantined' WHERE segment_uid = ?", (seg["segment_uid"],)
                )
                self.repo.conn.commit()
                missing.append(seg["segment_uid"])
                continue
            if seg["status"] == "complete":
                actual = sha256_file(path)
                if actual != seg["checksum"]:
                    qpath = self._quarantine(path, f"{path.stem}.badchecksum")
                    self.repo.conn.execute(
                        "UPDATE segments SET status = 'quarantined' WHERE segment_uid = ?", (seg["segment_uid"],)
                    )
                    self.repo.conn.commit()
                    if qpath:
                        quarantined.append(str(qpath))
                else:
                    recovered.append(seg["segment_uid"])
        # Orphan files without a DB row are quarantined, never trusted.
        db_paths = {s["path"] for s in self.repo.list_segments(self.source_uid)}
        for file in sorted(self.durable_dir.glob("*.mp4")):
            if str(file) not in db_paths:
                target = self._quarantine(file, f"orphan-{file.name}")
                if target:
                    quarantined.append(str(target))
        return {"recovered": recovered, "quarantined": quarantined, "missing_db_rows": missing}

    def latest_offset(self) -> float:
        segments = [s for s in self.repo.list_segments(self.source_uid) if s["status"] == "complete"]
        if not segments:
            return 0.0
        return max(s["start_offset"] + s["duration"] for s in segments)

    def pin_range(self, start: float, end: float) -> list[str]:
        pinned = []
        for seg in self.repo.list_segments(self.source_uid):
            if seg["status"] != "complete":
                continue
            seg_start = seg["start_offset"]
            seg_end = seg_start + seg["duration"]
            if seg_end >= start and seg_start <= end:
                self.repo.set_segment_pinned(seg["segment_uid"], True)
                pinned.append(seg["segment_uid"])
        return pinned

    def release_pins(self) -> None:
        for seg in self.repo.list_segments(self.source_uid):
            if seg["pinned"]:
                self.repo.set_segment_pinned(seg["segment_uid"], False)

    def cleanup(self) -> list[str]:
        """Delete unpinned segments older than rolling_buffer_minutes. Pinned segments survive."""
        self.reconcile()
        latest = self.latest_offset()
        retention = self.config.rolling_buffer_minutes * 60.0
        removed: list[str] = []
        for seg in self.repo.list_segments(self.source_uid):
            if seg["status"] != "complete" or seg["pinned"]:
                continue
            seg_end = seg["start_offset"] + seg["duration"]
            if latest - seg_end > retention:
                path = Path(seg["path"])
                try:
                    if path.exists():
                        path.unlink()
                except OSError:
                    continue
                self.repo.conn.execute(
                    "UPDATE segments SET status = 'expired' WHERE segment_uid = ?", (seg["segment_uid"],)
                )
                removed.append(seg["segment_uid"])
        self.repo.conn.commit()
        return removed
