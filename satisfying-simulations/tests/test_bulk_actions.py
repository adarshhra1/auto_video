"""Bulk actions must never be inert (2026-12-23 regression).

Root cause: every bulk handler gated on native confirm(), which
browsers/automation can suppress (silently returns false), while
per-card Render has no confirm and worked. Bulk render/approve/
reject now run immediately via event delegation; upload/cleanup/
delete arm on first click. One bad name must not kill a bulk job.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import review_server  # noqa: E402
from review_ui import DASHBOARD_JS  # noqa: E402
from test_parallel_jobs import _root_with, _wait  # noqa: E402


def test_bulk_js_no_native_confirm_and_delegated():
    js = DASHBOARD_JS
    assert "confirm(" not in js.replace("No native confirm()", "")
    # delegation survives DOM refresh; all bulk attrs handled
    assert "document.addEventListener('click'" in js
    for attr in ("data-bulk-job", "data-bulk-job-selected",
                 "data-bulk-decide", "data-global-bulk-job",
                 "data-global-bulk-decide", "delete-rejected-section"):
        assert attr in js
    # empty selection and errors toast instead of silent return
    assert "Select videos first" in js
    assert "Queued " in js and "already queued" in js
    assert "armConfirm" in js  # upload/delete click-again guard


def test_submit_many_partial_failure_queues_rest(tmp_path):
    names = ["alpha", "beta", "gamma"]
    root = _root_with(tmp_path, names)
    ran = []
    jobs = review_server.JobQueue(
        root, command_runner=lambda argv, cwd, job=None:
        (ran.append(job["name"]), (0, "ok\n"))[1])
    created, errors = jobs.submit_many(
        "render", ["alpha", "nope", "beta", "alpha", "gamma"])
    assert [c["name"] for c in created] == names  # deduped, ordered
    assert errors == [{"name": "nope",
                       "error": "unknown video: nope"}]
    assert _wait(lambda: all(j["status"] == "done"
                             for j in jobs.jobs.values()))
    assert sorted(ran) == names


def test_submit_many_all_bad_creates_nothing(tmp_path):
    root = _root_with(tmp_path, ["alpha"])
    jobs = review_server.JobQueue(
        root, command_runner=lambda argv, cwd, job=None: (0, "ok\n"))
    created, errors = jobs.submit_many("render", ["nope", "nah"])
    assert created == []
    assert len(errors) == 2
