"""Checksum-bound per-clip approval/rejection. Approval is not a licence and never enables publishing."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from clipper.storage.manifests import sha256_file
from clipper.storage.repositories import Repository


class ApprovalError(ValueError):
    pass


def effective_approval(repo: Repository, candidate_uid: str) -> dict[str, Any]:
    """Return current approval validity. Any checksum/rerender change invalidates prior approval."""
    latest_render = repo.latest_render_for_candidate(candidate_uid)
    latest_decision = repo.latest_approval(candidate_uid)
    if latest_render is None:
        return {"status": "pending_review", "valid_approval": False, "reason": "no_render"}
    if latest_decision is None:
        return {"status": "pending_review", "valid_approval": False, "reason": "no_decision",
                "output_checksum": latest_render.get("output_checksum")}
    base = {
        "decision": latest_decision["decision"],
        "reviewer": latest_decision["reviewer"],
        "decided_at": latest_decision["created_at"],
        "decided_checksum": latest_decision["output_checksum"],
        "current_checksum": latest_render.get("output_checksum"),
        "render_uid": latest_render.get("render_uid"),
    }
    if latest_decision["render_uid"] != latest_render["render_uid"]:
        return {**base, "status": "invalidated_by_rerender", "valid_approval": False,
                "reason": "candidate was re-rendered with a new render identity"}
    out_path = Path(latest_render.get("output_path") or "")
    if not out_path.exists():
        return {**base, "status": "invalidated_output_missing", "valid_approval": False,
                "reason": "export file missing"}
    actual = sha256_file(out_path)
    if actual != latest_decision["output_checksum"] or actual != latest_render.get("output_checksum"):
        return {**base, "status": "invalidated_checksum_changed", "valid_approval": False,
                "current_checksum": actual, "reason": "output file checksum changed after decision"}
    if latest_decision["decision"] == "approved":
        return {**base, "status": "approved", "valid_approval": True,
                "publishing_allowed": False, "note": "Approval is for review only; publishing is disabled."}
    return {**base, "status": "rejected", "valid_approval": False, "reason": latest_decision.get("reason")}


def _require_passed_render(repo: Repository, candidate_uid: str) -> dict[str, Any]:
    render = repo.latest_render_for_candidate(candidate_uid)
    if render is None:
        raise ApprovalError("candidate has no render")
    if render.get("status") != "complete" or render.get("qc_status") != "passed":
        raise ApprovalError("candidate render is not QC-passed; quarantine/failed renders cannot be approved")
    return render


def record_decision(repo: Repository, candidate_uid: str, decision: str, reviewer: str,
                    output_checksum: str, reason: str | None = None,
                    rights_warning: str | None = None) -> dict[str, Any]:
    if decision not in {"approved", "rejected"}:
        raise ApprovalError("decision must be approved or rejected")
    reviewer = (reviewer or "").strip()
    if not reviewer:
        raise ApprovalError("reviewer identity is required")
    render = _require_passed_render(repo, candidate_uid)
    out_path = Path(render.get("output_path") or "")
    if not out_path.exists():
        raise ApprovalError("candidate output file is missing")
    actual = sha256_file(out_path)
    if actual != output_checksum or render.get("output_checksum") != output_checksum:
        raise ApprovalError("output checksum mismatch: approval must bind to the exact current export")
    if decision == "approved" and not rights_warning:
        source = repo.get_source(render.get("source_uid") or "") if render.get("source_uid") else None
        rights_warning = (
            "Rights are not cleared automatically for publication; review third-party music/gameplay/creator rights."
        )
    approval_uid = repo.add_approval(candidate_uid, render["render_uid"], output_checksum,
                                     decision, reviewer, reason, rights_warning)
    record = {
        "approval_uid": approval_uid,
        "candidate_uid": candidate_uid,
        "render_uid": render["render_uid"],
        "output_checksum": output_checksum,
        "decision": decision,
        "reviewer": reviewer,
        "reason": reason,
        "rights_warning": rights_warning,
    }
    return record


def approve_candidate(repo: Repository, candidate_uid: str, output_checksum: str, reviewer: str,
                      reason: str | None = None, rights_warning: str | None = None) -> dict[str, Any]:
    return record_decision(repo, candidate_uid, "approved", reviewer, output_checksum, reason, rights_warning)


def reject_candidate(repo: Repository, candidate_uid: str, output_checksum: str, reviewer: str,
                     reason: str | None = None) -> dict[str, Any]:
    return record_decision(repo, candidate_uid, "rejected", reviewer, output_checksum, reason, None)


def decision_history(repo: Repository, candidate_uid: str) -> list[dict[str, Any]]:
    rows = repo.conn.execute(
        "SELECT * FROM approvals WHERE candidate_uid = ? ORDER BY created_at", (candidate_uid,)
    ).fetchall()
    return [dict(r) for r in rows]


def review_statistics(repo: Repository, run_id: str) -> dict[str, Any]:
    renders = repo.list_renders(run_id)
    counts = {"total_renders": len(renders), "approved_valid": 0, "rejected": 0,
              "pending": 0, "invalidated": 0}
    per_candidate = []
    for render in renders:
        cand_uid = render["candidate_uid"]
        status = effective_approval(repo, cand_uid)
        if status["valid_approval"]:
            counts["approved_valid"] += 1
        elif status["status"] == "rejected":
            counts["rejected"] += 1
        elif status["status"].startswith("invalidated"):
            counts["invalidated"] += 1
        else:
            counts["pending"] += 1
        per_candidate.append({"candidate_uid": cand_uid, "render_uid": render["render_uid"],
                              "approval": status})
    counts["decisions"] = len(repo.list_approvals(run_id))
    return {"counts": counts, "candidates": per_candidate}
