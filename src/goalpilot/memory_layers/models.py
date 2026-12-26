"""Data models for the layered memory vertical slice.

The package is standard-library only and keeps every layer explicit:

* L0: current-session temporary facts, discarded when they expire.
* L1: confirmed choice events with time, source, reason and retraction state.
* L2: cross-session preference aggregation derived from eligible L1 events.

``MemoryRecoveryLedger`` remains the authority for source revocation, so the
models here only carry the layer-specific fields and deterministic
serialisation helpers.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Mapping


def _json(value: Any, field: str) -> Any:
    try:
        return json.loads(json.dumps(value, ensure_ascii=False, sort_keys=True))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be JSON-compatible") from exc


@dataclass(frozen=True, slots=True)
class L0Fact:
    """A temporary fact that only applies inside the current session."""

    fact_id: str
    owner_id: str
    claim_key: str
    value: str
    scope: str
    session_id: str
    source_id: str | None
    reason: str
    created_at: datetime
    expires_at: datetime

    def is_active(self, as_of: datetime) -> bool:
        return self.created_at <= as_of < self.expires_at

    def to_dict(self) -> dict[str, Any]:
        return {
            "fact_id": self.fact_id,
            "owner_id": self.owner_id,
            "claim_key": self.claim_key,
            "value": self.value,
            "scope": self.scope,
            "session_id": self.session_id,
            "source_id": self.source_id,
            "reason": self.reason,
            "created_at": self.created_at.astimezone(timezone.utc).isoformat(),
            "expires_at": self.expires_at.astimezone(timezone.utc).isoformat(),
        }


@dataclass(frozen=True, slots=True)
class L1Choice:
    """A confirmed choice event retained as raw evidence for aggregation."""

    event_id: str
    owner_id: str
    source_id: str
    occurred_at: datetime
    claim_key: str
    value: str
    scope: str
    reason: str
    actor: str
    confirmed: bool
    classification: str
    retracted: bool
    original_value: str | None = None
    forced: bool = False
    include_reason: str = ""
    exclude_reason: str | None = None

    @property
    def escalation_eligible(self) -> bool:
        return self.classification == "active" and not self.retracted

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "owner_id": self.owner_id,
            "source_id": self.source_id,
            "occurred_at": self.occurred_at.astimezone(timezone.utc).isoformat(),
            "claim_key": self.claim_key,
            "value": self.value,
            "scope": self.scope,
            "reason": self.reason,
            "actor": self.actor,
            "confirmed": self.confirmed,
            "classification": self.classification,
            "retracted": self.retracted,
            "original_value": self.original_value,
            "forced": self.forced,
            "include_reason": self.include_reason,
            "exclude_reason": self.exclude_reason,
        }

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "L1Choice":
        return cls(
            event_id=str(raw["event_id"]),
            owner_id=str(raw["owner_id"]),
            source_id=str(raw["source_id"]),
            occurred_at=_parse_iso(raw["occurred_at"], "occurred_at"),
            claim_key=str(raw["claim_key"]),
            value=str(raw["value"]),
            scope=str(raw.get("scope", "user")),
            reason=str(raw.get("reason", "")),
            actor=str(raw.get("actor", "user")),
            confirmed=bool(raw.get("confirmed", True)),
            classification=str(raw.get("classification", "unknown")),
            retracted=bool(raw.get("retracted", False)),
            original_value=raw.get("original_value"),
            forced=bool(raw.get("forced", False)),
            include_reason=str(raw.get("include_reason", "")),
            exclude_reason=raw.get("exclude_reason"),
        )


@dataclass(frozen=True, slots=True)
class L2Preference:
    """A cross-session preference aggregated from eligible L1 evidence."""

    preference_id: str
    owner_id: str
    claim_key: str
    value: str
    scope: str
    valid_from: datetime
    valid_to: datetime
    source_event_ids: tuple[str, ...]
    opposing_event_ids: tuple[str, ...]
    support_count: int
    opposing_count: int
    ratio: float
    distinct_dates: int
    decisions: tuple[dict[str, Any], ...]
    policy_version: str
    computed_at: datetime

    def is_active(self, as_of: datetime) -> bool:
        return self.valid_from <= as_of < self.valid_to

    def to_dict(self) -> dict[str, Any]:
        return {
            "preference_id": self.preference_id,
            "owner_id": self.owner_id,
            "claim_key": self.claim_key,
            "value": self.value,
            "scope": self.scope,
            "valid_from": self.valid_from.astimezone(timezone.utc).isoformat(),
            "valid_to": self.valid_to.astimezone(timezone.utc).isoformat(),
            "source_event_ids": list(self.source_event_ids),
            "opposing_event_ids": list(self.opposing_event_ids),
            "support_count": self.support_count,
            "opposing_count": self.opposing_count,
            "ratio": self.ratio,
            "distinct_dates": self.distinct_dates,
            "decisions": _json(list(self.decisions), "decisions"),
            "policy_version": self.policy_version,
            "computed_at": self.computed_at.astimezone(timezone.utc).isoformat(),
        }

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "L2Preference":
        return cls(
            preference_id=str(raw["preference_id"]),
            owner_id=str(raw["owner_id"]),
            claim_key=str(raw["claim_key"]),
            value=str(raw["value"]),
            scope=str(raw.get("scope", "user")),
            valid_from=_parse_iso(raw["valid_from"], "valid_from"),
            valid_to=_parse_iso(raw["valid_to"], "valid_to"),
            source_event_ids=tuple(str(item) for item in raw.get("source_event_ids", ())),
            opposing_event_ids=tuple(str(item) for item in raw.get("opposing_event_ids", ())),
            support_count=int(raw.get("support_count", 0)),
            opposing_count=int(raw.get("opposing_count", 0)),
            ratio=float(raw.get("ratio", 0.0)),
            distinct_dates=int(raw.get("distinct_dates", 0)),
            decisions=tuple(dict(item) for item in raw.get("decisions", ())),
            policy_version=str(raw.get("policy_version", "memory-policy-v1")),
            computed_at=_parse_iso(raw["computed_at"], "computed_at"),
        )


@dataclass(frozen=True, slots=True)
class RecalledPreference:
    """One recalled preference with its effective sources and explanation."""

    preference_id: str
    layer: str
    claim_key: str
    value: str
    scope: str
    source_ids: tuple[str, ...]
    source_chain: dict[str, Any]
    explanation: str
    memory_version: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "preference_id": self.preference_id,
            "layer": self.layer,
            "claim_key": self.claim_key,
            "value": self.value,
            "scope": self.scope,
            "source_ids": list(self.source_ids),
            "source_chain": _json(self.source_chain, "source_chain"),
            "explanation": self.explanation,
            "memory_version": self.memory_version,
        }


@dataclass(frozen=True, slots=True)
class RecallResult:
    """The frozen return shape of :meth:`LayeredMemoryStore.recall`."""

    owner: str
    as_of: datetime
    memory_enabled: bool
    preferences: tuple[RecalledPreference, ...]
    effective_source_ids: tuple[str, ...]
    memory_version: int
    hard_constraints: tuple[Any, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "owner": self.owner,
            "as_of": self.as_of.astimezone(timezone.utc).isoformat(),
            "memory_enabled": self.memory_enabled,
            "preferences": [item.to_dict() for item in self.preferences],
            "effective_source_ids": list(self.effective_source_ids),
            "memory_version": self.memory_version,
            "hard_constraints": list(self.hard_constraints),
        }


@dataclass(frozen=True, slots=True)
class RetractionReceipt:
    """Auditable outcome of retracting one source."""

    owner: str
    source_id: str
    cleared_l0_fact_ids: tuple[str, ...]
    invalidated_l1_event_ids: tuple[str, ...]
    recomputed_l2_preference_ids: tuple[str, ...]
    memory_version: int
    logical_revocation: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "owner": self.owner,
            "source_id": self.source_id,
            "cleared_l0_fact_ids": list(self.cleared_l0_fact_ids),
            "invalidated_l1_event_ids": list(self.invalidated_l1_event_ids),
            "recomputed_l2_preference_ids": list(self.recomputed_l2_preference_ids),
            "memory_version": self.memory_version,
            "logical_revocation": self.logical_revocation,
        }


def _parse_iso(value: Any, field: str) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        parsed = datetime.fromisoformat(value)
    else:
        raise ValueError(f"{field} must be a datetime or ISO 8601 string")
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone")
    return parsed.astimezone(timezone.utc)
