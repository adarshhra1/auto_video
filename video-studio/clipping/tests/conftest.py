"""Shared fixtures for clipping pipeline tests (real local SQLite + FFmpeg)."""
from __future__ import annotations

from pathlib import Path

import pytest

from clipper.config import Config, load_config
from clipper.storage import db as dbmod
from clipper.storage.repositories import Repository


@pytest.fixture()
def config() -> Config:
    return load_config()


@pytest.fixture()
def repo(tmp_path: Path) -> Repository:
    conn = dbmod.connect(tmp_path / "state.sqlite")
    return Repository(conn)
