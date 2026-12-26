"""Frozen data models and redacted result projections for negotiation runs."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from .budget import BudgetSnapshot, NegotiationLimits, TokenUsage


SCHEMA_VERSION = 1
SOURCE = "synthetic"

MODE_SINGLE_ROLE = "single_role"
MODE_NEGOTIATION = "negotiation"
MODES = (MODE_SINGLE_ROLE, MODE_NEGOTIATION)

ROLE_PLANNER = "planner"
ROLE_NEGOTIATOR = "negotiator"
ROLE_VALIDATOR = "validator"
ROLES = (ROLE_PLANNER, ROLE_NEGOTIATOR, ROLE_VALIDATOR)

STATUS_READY = "ready"
STATUS_NEEDS_HUMAN = "needs_human"
STATUS_RULE_PATH = "rule_path"

STOP_PROPOSAL_READY = "proposal_ready"
STOP_ROUTINE_RULE_PATH = "routine_replan_rule_path"
STOP_BUDGET_EXHAUSTED = "budget_exhausted"
STOP_TIMEOUT = "timeout"
STOP_INVALID_STRUCTURE = "invalid_structure"
STOP_VERSION_MISMATCH = "version_mismatch"
STOP_CONFLICT_UNRESOLVED = "conflict_unresolved"
STOP_VALIDATION_FAILED = "validation_failed"
STOP_MODEL_ERROR = "model_error"
STOP_PLANNER_NEEDS_HUMAN = "planner_needs_human"

_OWNER_PATTERN = re.compile(r"^synthetic[A-Za-z0-9_-]{0,63}$")
_SCENARIO_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")

SCORING_ONLY_SNAPSHOT_KEYS = (
    "objective",
    "memory_context",
    "conflict_level",
    "preference_state",
    "preference_target",
    "source_reference",
    "scoring",
)


def canonical_json(value: Any) -> str:
    """Return canonical JSON used for digests and stable comparisons."""

    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def json_clone(value: Any) -> Any:
    """Deep-copy a JSON-compatible value, rejecting non-JSON inputs."""

    return json.loads(canonical_json(value))


def digest_json(value: Any) -> str:
    return "sha256:" + hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def _nonnegative_int(value: Any, field_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{field_name} must be a non-negative integer")
    return value


@dataclass(frozen=True, slots=True)
class NegotiationInput:
    """Read-only synthetic input shared by single-role and negotiation modes."""

    owner: str
    scenario_id: str
    as_of: str
    snapshot: Mapping[str, Any]
    plan_version: int
    memory_version: int
    mode: str
    memory_enabled: bool
    budget: NegotiationLimits = field(default_factory=NegotiationLimits)

    def __post_init__(self) -> None:
        if not isinstance(self.owner, str) or not _OWNER_PATTERN.match(self.owner):
            raise ValueError("owner must be a synthetic owner identifier")
        if not isinstance(self.scenario_id, str) or not _SCENARIO_PATTERN.match(
            self.scenario_id
        ):
            raise ValueError("scenario_id must be a short slug")
        if not isinstance(self.as_of, str) or not self.as_of.strip():
            raise ValueError("as_of must be a non-empty ISO 8601 string")
        try:
            parsed_as_of = datetime.fromisoformat(self.as_of.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("as_of must be an ISO 8601 timestamp") from exc
        if parsed_as_of.tzinfo is None:
            raise ValueError("as_of must include a timezone")
        if not isinstance(self.snapshot, Mapping):
            raise ValueError("snapshot must be a mapping")
        try:
            snapshot = json_clone(dict(self.snapshot))
        except (TypeError, ValueError) as exc:
            raise ValueError("snapshot must be JSON-compatible") from exc
        if not isinstance(snapshot, dict):
            raise ValueError("snapshot must be a JSON object")
        _nonnegative_int(self.plan_version, "plan_version")
        _nonnegative_int(self.memory_version, "memory_version")
        if self.mode not in MODES:
            raise ValueError(f"mode must be one of {MODES}")
        if not isinstance(self.memory_enabled, bool):
            raise ValueError("memory_enabled must be a boolean")
        if not isinstance(self.budget, NegotiationLimits):
            raise ValueError("budget must be NegotiationLimits")
        object.__setattr__(self, "snapshot", snapshot)

    @property
    def versions(self) -> dict[str, int]:
        return {
            "plan_version": self.plan_version,
            "memory_version": self.memory_version,
        }

    def to_model_payload(self) -> dict[str, Any]:
        snapshot = json_clone(self.snapshot)
        for key in SCORING_ONLY_SNAPSHOT_KEYS:
            snapshot.pop(key, None)
        return {
            "owner": self.owner,
            "scenario_id": self.scenario_id,
            "as_of": self.as_of,
            "snapshot": snapshot,
            "plan_version": self.plan_version,
            "memory_version": self.memory_version,
            "mode": self.mode,
            "memory_enabled": self.memory_enabled,
            "budget": self.budget.to_dict(),
        }


@dataclass(frozen=True, slots=True)
class ModelRequest:
    """One role-scoped model request; the role literal is always explicit."""

    role: str
    system_prompt: str
    payload: Mapping[str, Any]
    prompt_version: str = "offline_v1"

    def __post_init__(self) -> None:
        if self.role not in ROLES:
            raise ValueError(f"role must be one of {ROLES}")
        if not isinstance(self.system_prompt, str) or not self.system_prompt.strip():
            raise ValueError("system_prompt must be a non-empty string")
        if not isinstance(self.payload, Mapping):
            raise ValueError("payload must be a mapping")
        try:
            payload = json_clone(dict(self.payload))
        except (TypeError, ValueError) as exc:
            raise ValueError("payload must be JSON-compatible") from exc
        if not isinstance(payload, dict):
            raise ValueError("payload must be a JSON object")
        object.__setattr__(self, "payload", payload)


@dataclass(frozen=True, slots=True)
class ModelReply:
    """Provider response after transport/API parsing, before strict role parsing."""

    content: str
    usage: TokenUsage = field(default_factory=TokenUsage.unmeasured)
    model: str = "unknown"
    elapsed_ms: int | None = None
    provider: str = "unknown"
    raw_response_id: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.content, str):
            raise ValueError("content must be a string")
        if not isinstance(self.usage, TokenUsage):
            raise ValueError("usage must be TokenUsage")
        if not isinstance(self.model, str) or not self.model:
            raise ValueError("model must be a non-empty string")
        if self.elapsed_ms is not None:
            if (
                isinstance(self.elapsed_ms, bool)
                or not isinstance(self.elapsed_ms, int)
                or self.elapsed_ms < 0
            ):
                raise ValueError("elapsed_ms must be a non-negative integer or None")
        if not isinstance(self.provider, str) or not self.provider:
            raise ValueError("provider must be a non-empty string")
        if self.raw_response_id is not None and not isinstance(self.raw_response_id, str):
            raise ValueError("raw_response_id must be a string or None")


@dataclass(frozen=True, slots=True)
class CallRecord:
    """Redacted record of one admitted model call; never stores raw content."""

    index: int
    role: str
    status: str
    stop_reason: str | None
    provider: str
    model: str
    usage: TokenUsage
    elapsed_ms: int | None
    input_digest: str
    output_digest: str | None
    input_summary: Mapping[str, Any]
    output_summary: Mapping[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "role": self.role,
            "status": self.status,
            "stop_reason": self.stop_reason,
            "provider": self.provider,
            "model": self.model,
            "usage": self.usage.to_dict(),
            "elapsed_ms": self.elapsed_ms,
            "input_digest": self.input_digest,
            "output_digest": self.output_digest,
            "input_summary": json_clone(dict(self.input_summary)),
            "output_summary": json_clone(dict(self.output_summary)),
        }


@dataclass(frozen=True, slots=True)
class RoleHandoff:
    """Structured handoff summary between two roles, without hidden reasoning."""

    from_role: str
    to_role: str
    summary: Mapping[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "from_role": self.from_role,
            "to_role": self.to_role,
            "summary": json_clone(dict(self.summary)),
        }


@dataclass(frozen=True, slots=True)
class ValidationResult:
    """Independent structure, version, reference, and schedule checks."""

    structure_passed: bool
    version_passed: bool
    references_passed: bool
    schedule_passed: bool
    expected_versions: Mapping[str, int]
    observed_versions: Mapping[str, int] | None
    allowed_references: tuple[str, ...]
    observed_references: tuple[str, ...]
    violations: tuple[Mapping[str, Any], ...] = ()
    detail: str | None = None

    @property
    def passed(self) -> bool:
        return (
            self.structure_passed
            and self.version_passed
            and self.references_passed
            and self.schedule_passed
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "structure_passed": self.structure_passed,
            "version_passed": self.version_passed,
            "references_passed": self.references_passed,
            "schedule_passed": self.schedule_passed,
            "expected_versions": json_clone(dict(self.expected_versions)),
            "observed_versions": (
                None
                if self.observed_versions is None
                else json_clone(dict(self.observed_versions))
            ),
            "allowed_references": list(self.allowed_references),
            "observed_references": list(self.observed_references),
            "violations": [json_clone(dict(item)) for item in self.violations],
            "detail": self.detail,
        }


@dataclass(frozen=True, slots=True)
class UsageSummary:
    """Measured/unmeasured usage aggregated from redacted call records."""

    model_calls: int
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    measured_calls: int
    unmeasured_calls: int
    elapsed_seconds: float
    by_role: Mapping[str, Mapping[str, int]]
    cost_status: str = "unmeasured"

    @classmethod
    def from_calls(
        cls,
        calls: Sequence[CallRecord],
        *,
        elapsed_seconds: float,
    ) -> "UsageSummary":
        by_role: dict[str, dict[str, int]] = {}
        for call in calls:
            bucket = by_role.setdefault(
                call.role,
                {
                    "model_calls": 0,
                    "prompt_tokens": 0,
                    "completion_tokens": 0,
                    "total_tokens": 0,
                    "measured_calls": 0,
                    "unmeasured_calls": 0,
                },
            )
            bucket["model_calls"] += 1
            bucket["prompt_tokens"] += call.usage.prompt
            bucket["completion_tokens"] += call.usage.completion
            bucket["total_tokens"] += call.usage.total
            if call.usage.measured:
                bucket["measured_calls"] += 1
            else:
                bucket["unmeasured_calls"] += 1
        return cls(
            model_calls=len(calls),
            prompt_tokens=sum(call.usage.prompt for call in calls),
            completion_tokens=sum(call.usage.completion for call in calls),
            total_tokens=sum(call.usage.total for call in calls),
            measured_calls=sum(1 for call in calls if call.usage.measured),
            unmeasured_calls=sum(1 for call in calls if not call.usage.measured),
            elapsed_seconds=elapsed_seconds,
            by_role=by_role,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "model_calls": self.model_calls,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
            "measured_calls": self.measured_calls,
            "unmeasured_calls": self.unmeasured_calls,
            "elapsed_seconds": self.elapsed_seconds,
            "by_role": json_clone(dict(self.by_role)),
            "cost_status": self.cost_status,
        }


@dataclass(frozen=True, slots=True)
class NegotiationResult:
    """Proposal-only output of :func:`goalpilot.negotiation.propose`."""

    mode: str
    status: str
    stop_reason: str
    owner: str
    scenario_id: str
    as_of: str
    memory_enabled: bool
    plan_version: int
    memory_version: int
    versions: Mapping[str, int]
    candidate_blocks: tuple[Mapping[str, Any], ...]
    candidate_diff: tuple[Mapping[str, Any], ...]
    references: tuple[str, ...]
    validation: ValidationResult
    calls: tuple[CallRecord, ...]
    handoffs: tuple[RoleHandoff, ...]
    usage: UsageSummary
    budget: BudgetSnapshot
    model_identifiers: tuple[str, ...]
    simulated: bool
    model_provider: str
    schema_version: int = SCHEMA_VERSION
    source: str = SOURCE
    model_version_status: str = "unverified"
    cost_status: str = "unmeasured"
    proposal_only: bool = True
    write_attempted: bool = False
    requires_approval: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "source": self.source,
            "simulated": self.simulated,
            "model_provider": self.model_provider,
            "model_identifiers": list(self.model_identifiers),
            "model_version_status": self.model_version_status,
            "cost_status": self.cost_status,
            "mode": self.mode,
            "status": self.status,
            "stop_reason": self.stop_reason,
            "owner": self.owner,
            "scenario_id": self.scenario_id,
            "as_of": self.as_of,
            "memory_enabled": self.memory_enabled,
            "plan_version": self.plan_version,
            "memory_version": self.memory_version,
            "versions": json_clone(dict(self.versions)),
            "candidate_blocks": [json_clone(dict(item)) for item in self.candidate_blocks],
            "candidate_diff": [json_clone(dict(item)) for item in self.candidate_diff],
            "references": list(self.references),
            "validation": self.validation.to_dict(),
            "calls": [call.to_dict() for call in self.calls],
            "handoffs": [handoff.to_dict() for handoff in self.handoffs],
            "usage": self.usage.to_dict(),
            "budget": self.budget.to_dict(),
            "proposal_only": self.proposal_only,
            "write_attempted": self.write_attempted,
            "requires_approval": self.requires_approval,
        }

    def to_json(self, *, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=indent, sort_keys=True)


__all__ = [
    "MODE_NEGOTIATION",
    "MODE_SINGLE_ROLE",
    "MODES",
    "ROLE_NEGOTIATOR",
    "ROLE_PLANNER",
    "ROLE_VALIDATOR",
    "ROLES",
    "SCHEMA_VERSION",
    "SOURCE",
    "STATUS_NEEDS_HUMAN",
    "STATUS_READY",
    "STATUS_RULE_PATH",
    "STOP_BUDGET_EXHAUSTED",
    "STOP_CONFLICT_UNRESOLVED",
    "STOP_INVALID_STRUCTURE",
    "STOP_MODEL_ERROR",
    "STOP_PLANNER_NEEDS_HUMAN",
    "STOP_PROPOSAL_READY",
    "STOP_ROUTINE_RULE_PATH",
    "STOP_TIMEOUT",
    "STOP_VALIDATION_FAILED",
    "STOP_VERSION_MISMATCH",
    "CallRecord",
    "ModelReply",
    "ModelRequest",
    "NegotiationInput",
    "NegotiationResult",
    "RoleHandoff",
    "UsageSummary",
    "ValidationResult",
    "canonical_json",
    "digest_json",
    "json_clone",
]
