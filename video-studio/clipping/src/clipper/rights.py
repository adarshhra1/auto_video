"""Rights fail-closed ledger. Approval is never a licence."""
from __future__ import annotations

from dataclasses import dataclass

ALLOWED = "allowed"
DENIED = "denied"
UNKNOWN = "unknown"
EXPIRED = "expired"
REVOKED = "revoked"
BLOCKED = "blocked"

BLOCKING_STATES = {DENIED, EXPIRED, REVOKED, BLOCKED}


@dataclass(frozen=True)
class RightsDecision:
    status: str
    allowed: bool
    reason: str
    cleared_for_publication: bool = False

    def as_dict(self) -> dict:
        return {
            "status": self.status,
            "allowed": self.allowed,
            "reason": self.reason,
            "cleared_for_publication": self.cleared_for_publication,
        }


def evaluate_rights(source: dict, policy: dict | None = None) -> RightsDecision:
    """Fail closed: only an explicit, non-revoked permission allows acquisition.

    Unknown, missing, expired, revoked or blocked rights never allow source
    acquisition or derivative publishing. Approval is a separate review state and
    never upgrades rights.
    """
    policy = policy or {}
    blocked_ids = set(policy.get("revoked_source_ids", [])) | set(policy.get("blocked_source_ids", []))
    source_id = str(source.get("source_id", ""))
    if source_id in blocked_ids:
        return RightsDecision(REVOKED, False, "source is revoked or blocked in rights policy")
    raw_status = source.get("rights_status")
    if not raw_status or str(raw_status).lower() == UNKNOWN:
        raw_status = policy.get("default_source_rights", raw_status or UNKNOWN)
    explicit = str(raw_status).lower()
    if explicit in BLOCKING_STATES:
        return RightsDecision(explicit, False, source.get("rights_reason") or f"rights status is {explicit}")
    if explicit == ALLOWED:
        permission = source.get("rights_permission") or policy.get("permission")
        if permission in {"explicit_creator_permission", "platform_permitted_public", "self_owned"}:
            return RightsDecision(ALLOWED, True, f"explicit basis: {permission}")
        if policy.get("allow_public_discovery"):
            return RightsDecision(ALLOWED, True, "permitted public discovery/acquisition policy")
        return RightsDecision(UNKNOWN, False, "no recorded permission basis; fail closed")
    return RightsDecision(UNKNOWN, False, "rights status unknown; fail closed")


def revoke_source(source: dict) -> dict:
    updated = dict(source)
    updated["rights_status"] = REVOKED
    updated["rights_reason"] = "revoked by policy or user"
    return updated


def require_acquisition_rights(source: dict, policy: dict | None = None) -> RightsDecision:
    decision = evaluate_rights(source, policy)
    if not decision.allowed:
        raise PermissionError(f"rights gate blocked acquisition: {decision.reason}")
    return decision


def require_derivative_rights(source: dict, action: str, policy: dict | None = None) -> RightsDecision:
    decision = evaluate_rights(source, policy)
    if not decision.allowed:
        raise PermissionError(f"rights gate blocked {action}: {decision.reason}")
    # Even allowed acquisition does not automatically clear third-party music or public posting.
    return RightsDecision(decision.status, True, decision.reason, cleared_for_publication=False)
