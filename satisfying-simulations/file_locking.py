"""Cross-process file locking + atomic writes for parallel jobs.

Parallel renders (up to 5) run as separate runner subprocesses that
all update the same batch manifest; the dashboard process updates
registry/settings/caption bank; music fetch/assign/mark-used touch
the pool ledger from several processes. Every shared-state write
goes through here:

* ``locked(path)`` — exclusive advisory lock (fcntl.flock on POSIX,
  msvcrt on Windows) on a sibling ``<name>.lock`` file, held for the
  whole read-modify-write critical section.
* ``atomic_write_text`` / ``atomic_write_json`` — write to a temp
  file in the same directory, fsync, os.replace. Readers never see
  a torn file, even if a writer is killed mid-write.

Lock files are tiny and stay behind; deleting them would break the
locking protocol, so nothing here ever unlinks a lock file.
"""
from __future__ import annotations

import json
import os
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path

try:  # POSIX (macOS/Linux)
    import fcntl

    def _lock(fd):
        fcntl.flock(fd, fcntl.LOCK_EX)

    def _unlock(fd):
        fcntl.flock(fd, fcntl.LOCK_UN)
except ImportError:  # pragma: no cover - Windows fallback
    import msvcrt

    def _lock(fd):
        msvcrt.locking(fd, msvcrt.LK_LOCK, 1)

    def _unlock(fd):
        try:
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        except OSError:
            pass


# Re-entrancy guard: flock is per open-file-description, so a second
# acquire in the same thread would deadlock against itself. Track
# held locks per thread and nest instead.
_local = threading.local()


def _held() -> dict:
    held = getattr(_local, "held", None)
    if held is None:
        held = _local.held = {}
    return held


@contextmanager
def locked(path):
    """Exclusive lock guarding read-modify-write of ``path``."""
    path = Path(path)
    key = str(path.resolve()) if path.parent.exists() else str(path)
    held = _held()
    if key in held:
        held[key][1] += 1
        try:
            yield
        finally:
            held[key][1] -= 1
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = path.with_name(path.name + ".lock")
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o644)
    try:
        _lock(fd)
        held[key] = [fd, 1]
        try:
            yield
        finally:
            del held[key]
            _unlock(fd)
    finally:
        os.close(fd)


def atomic_write_text(path, text: str, encoding: str = "utf-8") -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent),
                               prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding=encoding) as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def atomic_write_json(path, payload, indent: int = 2) -> None:
    atomic_write_text(
        path, json.dumps(payload, indent=indent, ensure_ascii=False) + "\n")


def locked_update_json(path, mutator, default=None):
    """Locked read-modify-write of a JSON file; returns new payload.

    ``mutator(payload)`` may mutate in place and/or return a
    replacement payload.
    """
    path = Path(path)
    with locked(path):
        if path.is_file():
            payload = json.loads(path.read_text(encoding="utf-8"))
        else:
            payload = default() if callable(default) else default
        result = mutator(payload)
        if result is not None:
            payload = result
        atomic_write_json(path, payload)
        return payload
