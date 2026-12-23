"""Structured JSON manifests and checksum helpers."""
from __future__ import annotations

import hashlib
from pathlib import Path

from clipper.paths import atomic_write_json, utcnow, iso_utc


def sha256_file(path: Path, chunk_size: int = 1 << 20) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(chunk_size)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write_manifest(path: Path, data: dict) -> str:
    payload = dict(data)
    payload.setdefault("generated_at", iso_utc(utcnow()))
    body = {k: v for k, v in payload.items() if k != "manifest_sha256"}
    canonical = __import__("json").dumps(body, sort_keys=True, separators=(",", ":"))
    payload["manifest_sha256"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    atomic_write_json(path, payload)
    return payload["manifest_sha256"]


def read_manifest(path: Path) -> dict:
    import json

    return json.loads(path.read_text())
