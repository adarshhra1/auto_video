"""Render-retry regression tests (2026-12-23 payoff incident).

Retry died in create_run (run folder already exists) before seed
search, and the runner reported the previous attempt's stale
selected-seed.json rejection reasons (payoff_timing_outside_target)
as if fresh, even after payoff timing was removed everywhere.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from batch_videos.runner import _failure_record  # noqa: E402
from sse.run import create_run  # noqa: E402


def _result():
    return subprocess.CompletedProcess(
        args=["build"], returncode=1, stdout="== Validate spec ==\n",
        stderr="FileExistsError: run directory already exists")


def test_failure_record_ignores_stale_selected_seed(tmp_path):
    (tmp_path / "selected-seed.json").write_text(json.dumps({
        "selected_seed": None, "candidates_evaluated": 40,
        "rejection_reasons_by_seed": {"1": ["payoff_timing_outside_target"]},
    }))
    old = time.time() - 3600
    os.utime(tmp_path / "selected-seed.json", (old, old))
    rec = _failure_record(_result(), tmp_path, attempt_started_at=time.time())
    assert "payoff_timing" not in rec["error"]
    assert "already exists" in rec["error"]


def test_failure_record_uses_fresh_selected_seed(tmp_path):
    (tmp_path / "selected-seed.json").write_text(json.dumps({
        "selected_seed": None, "candidates_evaluated": 40,
        "rejection_reasons_by_seed": {"1": ["score_below_threshold"]},
    }))
    rec = _failure_record(_result(), tmp_path,
                          attempt_started_at=time.time() - 10)
    assert "score_below_threshold" in rec["error"]


def test_create_run_reuse_refreshes_spec(tmp_path):
    fixture = ROOT / "batch_videos" / "tests" / "seed_fixture.json"
    spec = json.loads(fixture.read_text())
    spec_path = tmp_path / "spec.json"
    spec_path.write_text(json.dumps(spec))
    runs = tmp_path / "runs"
    run_dir = create_run(spec_path, runs_dir=runs)
    # Simulate a spec fix after a failed attempt, then retry.
    spec["title"] = "fixed title"
    spec_path.write_text(json.dumps(spec))
    again = create_run(spec_path, runs_dir=runs, reuse_existing=True)
    assert again == run_dir
    refreshed = json.loads((run_dir / "spec.json").read_text())
    assert refreshed["title"] == "fixed title"
    manifest = json.loads((run_dir / "manifest.json").read_text())
    assert manifest["selected_seed"] is None
    assert manifest["seed_search"] is None
