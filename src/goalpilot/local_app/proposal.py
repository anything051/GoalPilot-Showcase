"""Pure proposal lifecycle logic for the GoalPilot local app.

This module performs no disk I/O. A proposal is a JSON-serialisable dict
bound to a proposal id, a base revision and a deep copy of the input
snapshot and plan. All transitions return a new dict and never mutate the
caller's proposal. Conflicts are reported as ``status="conflict"`` with
machine-readable ``reasons`` instead of raising bare exceptions.
"""

from __future__ import annotations

import copy
from collections.abc import Mapping
from typing import Any


PROPOSAL_STATUS_DRAFT = "draft"
PROPOSAL_STATUS_CONFIRMED = "confirmed"
PROPOSAL_STATUS_REJECTED = "rejected"
PROPOSAL_STATUS_INVALIDATED = "invalidated"
PROPOSAL_STATUS_CONFLICT = "conflict"

PROPOSAL_STATUSES = (
    PROPOSAL_STATUS_DRAFT,
    PROPOSAL_STATUS_CONFIRMED,
    PROPOSAL_STATUS_REJECTED,
    PROPOSAL_STATUS_INVALIDATED,
)

_INVALIDATED_REASON_REQUIRED = "invalid_invalidation_reason"


def _non_empty_str(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _option_ids(plan: Any) -> list[str]:
    if not isinstance(plan, Mapping):
        return []
    options = plan.get("options")
    if not isinstance(options, list):
        return []
    return [
        option["option_id"]
        for option in options
        if isinstance(option, Mapping) and isinstance(option.get("option_id"), str)
    ]


def _requests(proposal: Mapping[str, Any]) -> dict[str, Any]:
    requests = proposal.get("requests")
    if not isinstance(requests, Mapping):
        return {}
    return copy.deepcopy(dict(requests))


def _conflict(proposal: Any, *reasons: str) -> dict[str, Any]:
    return {
        "status": PROPOSAL_STATUS_CONFLICT,
        "reasons": list(reasons),
        "proposal": copy.deepcopy(proposal),
    }


def make_proposal(
    *,
    proposal_id: str,
    base_revision: Any,
    input_snapshot: Mapping[str, Any],
    plan: Mapping[str, Any],
    selected_option_id: str,
) -> dict[str, Any]:
    """Create a draft proposal bound to a revision and deep-copied inputs."""

    if not _non_empty_str(proposal_id):
        raise ValueError("proposal_id 必须是非空字符串")
    if base_revision is None or (isinstance(base_revision, str) and not base_revision.strip()):
        raise ValueError("base_revision 不能为空")
    if not isinstance(input_snapshot, Mapping):
        raise ValueError("input_snapshot 必须是对象")
    if not isinstance(plan, Mapping):
        raise ValueError("plan 必须是对象")
    if not _non_empty_str(selected_option_id):
        raise ValueError("selected_option_id 必须是非空字符串")

    return {
        "proposal_id": proposal_id.strip(),
        "base_revision": copy.deepcopy(base_revision),
        "input_snapshot": copy.deepcopy(dict(input_snapshot)),
        "plan": copy.deepcopy(dict(plan)),
        "selected_option_id": selected_option_id,
        "status": PROPOSAL_STATUS_DRAFT,
        "confirmed_option_id": None,
        "invalidated_reason": None,
        "requests": {},
    }


def confirm_proposal(
    proposal: Mapping[str, Any],
    *,
    current_revision: Any,
    option_id: str,
    request_id: str,
) -> dict[str, Any]:
    """Confirm a draft proposal if the revision and option still match."""

    if not isinstance(proposal, Mapping):
        return _conflict(proposal, "invalid_proposal")
    base = copy.deepcopy(dict(proposal))
    if not _non_empty_str(request_id):
        return _conflict(base, "invalid_request_id")
    if not _non_empty_str(option_id):
        return _conflict(base, "invalid_option_id")

    status = base.get("status")
    requests = _requests(base)
    params = {"option_id": option_id, "current_revision": current_revision}

    if status == PROPOSAL_STATUS_INVALIDATED:
        reasons = ["proposal_invalidated"]
        invalidated_reason = base.get("invalidated_reason")
        if isinstance(invalidated_reason, str) and invalidated_reason:
            reasons.append(f"invalidated_reason:{invalidated_reason}")
        return _conflict(base, *reasons)

    if request_id in requests:
        record = requests.get(request_id)
        if (
            not isinstance(record, Mapping)
            or record.get("action") != "confirm"
            or record.get("params") != params
        ):
            return _conflict(base, "request_id_reused_with_different_params")
        if status != PROPOSAL_STATUS_CONFIRMED:
            return _conflict(base, "proposal_not_draft")
        return {"status": PROPOSAL_STATUS_CONFIRMED, "proposal": base}

    if status != PROPOSAL_STATUS_DRAFT:
        return _conflict(base, "proposal_not_draft")
    if current_revision != base.get("base_revision"):
        return _conflict(base, "base_revision_mismatch")
    if option_id not in _option_ids(base.get("plan")):
        return _conflict(base, "option_not_found")

    confirmed = base
    confirmed["status"] = PROPOSAL_STATUS_CONFIRMED
    confirmed["confirmed_option_id"] = option_id
    confirmed["invalidated_reason"] = None
    requests[request_id] = {
        "action": "confirm",
        "params": params,
        "status": PROPOSAL_STATUS_CONFIRMED,
    }
    confirmed["requests"] = requests
    return {"status": PROPOSAL_STATUS_CONFIRMED, "proposal": confirmed}


def reject_proposal(
    proposal: Mapping[str, Any],
    *,
    request_id: str,
) -> dict[str, Any]:
    """Reject a draft proposal; repeated identical requests are idempotent."""

    if not isinstance(proposal, Mapping):
        return _conflict(proposal, "invalid_proposal")
    base = copy.deepcopy(dict(proposal))
    if not _non_empty_str(request_id):
        return _conflict(base, "invalid_request_id")

    status = base.get("status")
    requests = _requests(base)

    if status == PROPOSAL_STATUS_INVALIDATED:
        reasons = ["proposal_invalidated"]
        invalidated_reason = base.get("invalidated_reason")
        if isinstance(invalidated_reason, str) and invalidated_reason:
            reasons.append(f"invalidated_reason:{invalidated_reason}")
        return _conflict(base, *reasons)

    if request_id in requests:
        record = requests.get(request_id)
        if (
            not isinstance(record, Mapping)
            or record.get("action") != "reject"
            or record.get("params") != {}
        ):
            return _conflict(base, "request_id_reused_with_different_params")
        if status != PROPOSAL_STATUS_REJECTED:
            return _conflict(base, "proposal_not_draft")
        return {"status": PROPOSAL_STATUS_REJECTED, "proposal": base}

    if status != PROPOSAL_STATUS_DRAFT:
        return _conflict(base, "proposal_not_draft")

    rejected = base
    rejected["status"] = PROPOSAL_STATUS_REJECTED
    rejected["invalidated_reason"] = None
    requests[request_id] = {
        "action": "reject",
        "params": {},
        "status": PROPOSAL_STATUS_REJECTED,
    }
    rejected["requests"] = requests
    return {"status": PROPOSAL_STATUS_REJECTED, "proposal": rejected}


def invalidate_proposal(
    proposal: Mapping[str, Any],
    *,
    reason: str,
) -> dict[str, Any]:
    """Invalidate a proposal and record the first invalidation reason."""

    if not isinstance(proposal, Mapping):
        return _conflict(proposal, "invalid_proposal")
    base = copy.deepcopy(dict(proposal))
    reason_text = reason.strip() if isinstance(reason, str) else ""
    if not reason_text:
        return _conflict(base, _INVALIDATED_REASON_REQUIRED)

    if base.get("status") == PROPOSAL_STATUS_INVALIDATED:
        return {"status": PROPOSAL_STATUS_INVALIDATED, "proposal": base}

    base["status"] = PROPOSAL_STATUS_INVALIDATED
    base["invalidated_reason"] = reason_text
    return {"status": PROPOSAL_STATUS_INVALIDATED, "proposal": base}


__all__ = [
    "PROPOSAL_STATUSES",
    "PROPOSAL_STATUS_CONFIRMED",
    "PROPOSAL_STATUS_CONFLICT",
    "PROPOSAL_STATUS_DRAFT",
    "PROPOSAL_STATUS_INVALIDATED",
    "PROPOSAL_STATUS_REJECTED",
    "confirm_proposal",
    "invalidate_proposal",
    "make_proposal",
    "reject_proposal",
]
