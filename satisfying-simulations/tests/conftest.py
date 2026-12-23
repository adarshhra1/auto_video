"""Shared pytest fixtures for the Satisfying Simulation Engine tests."""
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

TEMPLATE_PATH = ROOT / "specs" / "templates" / "default_sword_splitter.json"


@pytest.fixture()
def template_spec() -> dict:
    return json.loads(TEMPLATE_PATH.read_text(encoding="utf-8"))


@pytest.fixture()
def spec_factory(template_spec):
    def make() -> dict:
        return copy.deepcopy(template_spec)

    return make
