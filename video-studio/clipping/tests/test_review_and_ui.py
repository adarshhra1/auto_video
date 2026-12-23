"""Checksum-bound approvals, audit immutability, and local-only review UI (no publishing)."""
from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from clipper.config import load_config
from clipper.review.app import create_app
from clipper.review.approvals import (
    ApprovalError,
    approve_candidate,
    decision_history,
    effective_approval,
    record_decision,
    reject_candidate,
    review_statistics,
)
from clipper.storage.repositories import Repository


def _setup_candidate(repo: Repository, tmp_path: Path, name: str, qc_status: str = "passed",
                     content: bytes = b"fake-mp4-bytes-1") -> tuple[str, str, Path, str]:
    run_id = "run-ui"
    repo.create_run(run_id, "hash", "balanced-v0.2", mode="offline_fixture")
    source_uid = repo.upsert_source(
        run_id, source_type="vod", source_id=f"vid-{name}", creator_id="u1", creator_login="tester",
        title="Title", game_id="509658", game_name="Counter-Strike 2",
        rights_status="allowed", rights_permission="self_owned",
        acquisition_status="processed", disposition="processed",
    )
    cand_uid = repo.insert_candidate(run_id, source_uid, 0.0, 20.0, {
        "candidate_uid": f"cand_{name}", "signals": [{"t": 2.0, "kind": "audio_peak"}],
        "create_reason": "test", "status": "rendered",
    })
    repo.update_candidate(cand_uid, total_score=70.0, coverage=0.75, lane="streamer_reaction",
                          pre_diversity_rank=1, final_rank=1)
    out = tmp_path / f"{name}.mp4"
    out.write_bytes(content)
    checksum = hashlib.sha256(content).hexdigest()
    poster = tmp_path / f"{name}.jpg"
    poster.write_bytes(b"jpg")
    sidecar = tmp_path / f"{name}.json"
    sidecar.write_text('{"output_duration": 20.0, "warnings": [], "profile_status": "generic_only",'
                       ' "rights": {"status": "allowed", "reason": "explicit basis: self_owned"}}')
    render_uid = repo.insert_render(
        candidate_uid=cand_uid, run_id=run_id, render_identity=f"identity-{name}",
        template_id="blur_fit", template_version="blur_fit-v1", source_checksum="srcsum-" + name,
        output_path=str(out), poster_path=str(poster), sidecar_path=str(sidecar),
        output_checksum=checksum, qc_status=qc_status,
        qc={"passed": qc_status == "passed", "warnings": [], "errors": []},
        render_command=["ffmpeg"], settings={"faststart": True}, status="complete",
    )
    return run_id, cand_uid, out, checksum


def test_checksum_bound_approval_and_invalidation(repo: Repository, tmp_path: Path) -> None:
    run_id, cand_uid, out, checksum = _setup_candidate(repo, tmp_path, "alpha")
    pending = effective_approval(repo, cand_uid)
    assert pending["status"] == "pending_review" and pending["valid_approval"] is False

    with pytest.raises(ApprovalError, match="checksum mismatch"):
        approve_candidate(repo, cand_uid, "0" * 64, "reviewer")
    with pytest.raises(ApprovalError, match="reviewer"):
        approve_candidate(repo, cand_uid, checksum, "   ")
    with pytest.raises(ApprovalError, match="decision must be"):
        record_decision(repo, cand_uid, "bad", "reviewer", checksum)
    assert decision_history(repo, cand_uid) == []

    record = approve_candidate(repo, cand_uid, checksum, "reviewer-a")
    assert record["decision"] == "approved"
    assert record["output_checksum"] == checksum
    assert record["rights_warning"]
    approved = effective_approval(repo, cand_uid)
    assert approved["status"] == "approved"
    assert approved["valid_approval"] is True
    assert approved["publishing_allowed"] is False

    # Approvals are append-only and immutable at the storage layer.
    with pytest.raises(sqlite3.IntegrityError):
        repo.conn.execute("UPDATE approvals SET decision = 'rejected'")
    with pytest.raises(sqlite3.IntegrityError):
        repo.conn.execute("DELETE FROM approvals")
    # Repeated identical decision is idempotent (no duplicate row).
    again = approve_candidate(repo, cand_uid, checksum, "reviewer-a")
    assert again["approval_uid"] == record["approval_uid"]
    assert len(decision_history(repo, cand_uid)) == 1

    # Rejection appends a new decision; latest decision governs.
    reject_candidate(repo, cand_uid, checksum, "reviewer-b", "not enough context")
    rejected = effective_approval(repo, cand_uid)
    assert rejected["status"] == "rejected" and rejected["valid_approval"] is False
    assert len(decision_history(repo, cand_uid)) == 2

    # A different candidate's approved file changed after approval is invalidated.
    _, cand_b, out_b, checksum_b = _setup_candidate(repo, tmp_path, "beta", content=b"beta-content")
    approve_candidate(repo, cand_b, checksum_b, "reviewer-a")
    out_b.write_bytes(b"beta-content-tampered")
    tampered = effective_approval(repo, cand_b)
    assert tampered["status"] == "invalidated_checksum_changed"
    assert tampered["valid_approval"] is False
    with pytest.raises(ApprovalError, match="checksum mismatch"):
        approve_candidate(repo, cand_b, checksum_b, "reviewer-a")

    # A new render identity for the same candidate invalidates the prior approval.
    _, cand_c, out_c, checksum_c = _setup_candidate(repo, tmp_path, "gamma", content=b"gamma-content")
    approve_candidate(repo, cand_c, checksum_c, "reviewer-a")
    out_c2 = tmp_path / "gamma-rerender.mp4"
    out_c2.write_bytes(b"gamma-content-v2")
    checksum_c2 = hashlib.sha256(out_c2.read_bytes()).hexdigest()
    repo.insert_render(
        candidate_uid=cand_c, run_id=run_id, render_identity="identity-gamma-v2",
        template_id="blur_fit", template_version="blur_fit-v1", source_checksum="srcsum-gamma",
        output_path=str(out_c2), output_checksum=checksum_c2, qc_status="passed",
        qc={"passed": True}, status="complete",
    )
    rerendered = effective_approval(repo, cand_c)
    assert rerendered["status"] == "invalidated_by_rerender"
    assert rerendered["valid_approval"] is False
    with pytest.raises(ApprovalError, match="checksum mismatch"):
        approve_candidate(repo, cand_c, checksum_c, "reviewer-a")

    # Missing latest output invalidates as well.
    _, cand_d, out_d, checksum_d = _setup_candidate(repo, tmp_path, "delta", content=b"delta-content")
    approve_candidate(repo, cand_d, checksum_d, "reviewer-a")
    out_d.unlink()
    missing = effective_approval(repo, cand_d)
    assert missing["status"] == "invalidated_output_missing"
    assert missing["valid_approval"] is False

    # QC-failed renders can never be approved; quarantined content is not reviewable.
    _, cand_q, _, checksum_q = _setup_candidate(repo, tmp_path, "quarantine", qc_status="failed", content=b"q")
    with pytest.raises(ApprovalError, match="not QC-passed"):
        approve_candidate(repo, cand_q, checksum_q, "reviewer-a")

    stats = review_statistics(repo, run_id)["counts"]
    assert stats["total_renders"] == 6
    assert stats["rejected"] >= 1
    assert stats["invalidated"] >= 2


def test_review_ui_local_routes_and_decisions(repo: Repository, tmp_path: Path) -> None:
    run_id, cand_uid, out, checksum = _setup_candidate(repo, tmp_path, "ui")
    config = load_config()
    app = create_app(repo, config, run_id=run_id)
    client = TestClient(app)

    paths = {getattr(route, "path", "") for route in app.routes}
    forbidden = [p for p in paths if any(word in p.lower() for word in ("upload", "publish", "schedule"))]
    assert forbidden == []

    health = client.get("/healthz").json()
    assert health["ok"] is True
    assert health["publishing_enabled"] is False
    assert health["llm_enabled"] is False and health["hosted_ai_enabled"] is False
    assert health["bind_host"] == "127.0.0.1"

    gallery = client.get("/")
    assert gallery.status_code == 200
    assert "Publishing disabled" in gallery.text
    assert "Approve" not in gallery.text or "approve/reject" in gallery.text
    detail = client.get(f"/candidate/{cand_uid}")
    assert detail.status_code == 200
    assert checksum in detail.text
    assert "Approve (checksum-bound)" in detail.text
    assert "Publishing is disabled" in detail.text
    assert client.get("/publish").status_code == 404
    assert client.get("/upload").status_code == 404
    assert client.get("/schedule").status_code == 404

    media = client.get(f"/media/{repo.latest_render_for_candidate(cand_uid)['render_uid']}")
    assert media.status_code == 200 and media.content == out.read_bytes()
    poster = client.get(f"/poster/{repo.latest_render_for_candidate(cand_uid)['render_uid']}")
    assert poster.status_code == 200

    # Wrong checksum is rejected with 409; valid approve redirects to detail page.
    bad = client.post(
        f"/candidate/{cand_uid}/decision",
        data={"decision": "approved", "reviewer": "human", "output_checksum": "0" * 64},
        follow_redirects=False,
    )
    assert bad.status_code == 409
    invalid = client.post(
        f"/candidate/{cand_uid}/decision",
        data={"decision": "maybe", "reviewer": "human", "output_checksum": checksum},
        follow_redirects=False,
    )
    assert invalid.status_code == 400
    good = client.post(
        f"/candidate/{cand_uid}/decision",
        data={"decision": "approved", "reviewer": "human", "output_checksum": checksum,
              "rights_warning": "approval is not a licence"},
        follow_redirects=False,
    )
    assert good.status_code == 303
    assert good.headers["location"] == f"/candidate/{cand_uid}"
    final = client.get(f"/candidate/{cand_uid}")
    assert "approved" in final.text
    assert "Decision history (immutable)" in final.text
    assert effective_approval(repo, cand_uid)["valid_approval"] is True
