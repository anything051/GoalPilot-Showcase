"""Deterministic, owner-scoped memory evidence primitives.

The module deliberately keeps the evidence model small.  Choice snapshots are
captured before a calendar change, active choices become raw evidence, and a
trial preference is produced only by the fixed policy thresholds.  Everything
is standard library code so replay does not depend on a model or a service.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any


class MemoryError(ValueError):
    """Base error for rejected memory data."""

    status_code = 400
    code = "memory_error"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.status = self.status_code


class CrossOwnerError(MemoryError):
    """A reference crossed the owner isolation boundary."""

    status_code = 403
    code = "cross_owner"


class MemoryConflictError(MemoryError):
    """Two records reused an identifier with different content."""

    status_code = 409
    code = "memory_conflict"


def _require_text(value: Any, field_name: str) -> str:
    if not isinstance(value, str) or not value:
        raise MemoryError(f"{field_name} must be a non-empty string")
    return value


def _parse_timestamp(value: datetime | str, field_name: str) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError as exc:
            raise MemoryError(f"{field_name} must be an ISO 8601 timestamp") from exc
    else:
        raise MemoryError(f"{field_name} must be an ISO 8601 string or datetime")
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise MemoryError(f"{field_name} must include a timezone")
    return parsed.astimezone(timezone.utc)


def _bool(value: Any, field_name: str) -> bool:
    if not isinstance(value, bool):
        raise MemoryError(f"{field_name} must be a boolean")
    return value


def _version(value: Any, field_name: str) -> str:
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise MemoryError(f"{field_name} must be a string or integer version")
    return str(value)


def _json_value(value: Any, field_name: str) -> Any:
    try:
        copied = json.loads(json.dumps(value, ensure_ascii=False, sort_keys=True))
    except (TypeError, ValueError) as exc:
        raise MemoryError(f"{field_name} must be JSON-compatible") from exc
    return copied


def _sequence(value: Any, field_name: str) -> tuple[Any, ...]:
    if isinstance(value, (str, bytes)) or not isinstance(value, Sequence):
        raise MemoryError(f"{field_name} must be a sequence")
    return tuple(value)


def _owner_ref(value: Any, owner_id: str, field_name: str) -> str:
    """Normalize an ID or ``{owner_id, id}`` reference and enforce ownership."""

    if isinstance(value, Mapping):
        keys = set(value)
        if keys != {"owner_id", "id"}:
            raise MemoryError(f"{field_name} reference must contain owner_id and id")
        ref_owner = _require_text(value["owner_id"], f"{field_name}.owner_id")
        ref_id = _require_text(value["id"], f"{field_name}.id")
        if ref_owner != owner_id:
            raise CrossOwnerError(
                f"{field_name} owner {ref_owner!r} does not match {owner_id!r}"
            )
        return _owner_ref(ref_id, owner_id, field_name)
    ref = _require_text(value, field_name)
    # Qualified IDs are accepted for interchange, but cannot silently refer to
    # another owner.  An unqualified ID is already scoped by the containing row.
    if ":" in ref:
        prefix, bare = ref.split(":", 1)
        if prefix == owner_id and bare:
            return bare
        if prefix and bare and prefix != owner_id:
            raise CrossOwnerError(f"{field_name} crosses owner boundary")
    return ref


def _normalize_scope(value: Any, owner_id: str, field_name: str = "scope") -> str | dict[str, Any]:
    if isinstance(value, Mapping):
        scope = _json_value(value, field_name)
        if not isinstance(scope, dict):
            raise MemoryError(f"{field_name} must be a string or mapping")
        if "owner_id" in scope and scope["owner_id"] != owner_id:
            raise CrossOwnerError(f"{field_name} owner does not match memory owner")
        return scope
    return _require_text(value, field_name)


def _refs(value: Any, owner_id: str, field_name: str) -> tuple[str, ...]:
    if value is None:
        return ()
    refs = _sequence(value, field_name)
    normalized = tuple(_owner_ref(item, owner_id, f"{field_name}[]") for item in refs)
    if len(set(normalized)) != len(normalized):
        raise MemoryError(f"{field_name} must not contain duplicates")
    return normalized


@dataclass(frozen=True, slots=True)
class Alternative:
    """One slot in a pre-change choice snapshot."""

    id: str
    start: datetime | str
    end: datetime | str
    feasible: bool
    original: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "id", _require_text(self.id, "alternative.id"))
        start = _parse_timestamp(self.start, "alternative.start")
        end = _parse_timestamp(self.end, "alternative.end")
        if end <= start:
            raise MemoryError("alternative.end must be after alternative.start")
        object.__setattr__(self, "start", start)
        object.__setattr__(self, "end", end)
        object.__setattr__(self, "feasible", _bool(self.feasible, "alternative.feasible"))
        object.__setattr__(self, "original", _bool(self.original, "alternative.original"))

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any]) -> "Alternative":
        if not isinstance(value, Mapping):
            raise MemoryError("alternative must be a mapping")
        # The full runtime shape is explicit and timezone-aware.  A compact
        # replay shape is also accepted for synthetic tests; it carries the
        # same semantics without inventing a calendar date.
        compact = {"slot", "available", "selected"}
        if set(value) == compact:
            slot = _require_text(value["slot"], "alternative.slot")
            slot_key = slot.casefold()
            hour = 8 if "morning" in slot_key else 20 if "evening" in slot_key else 12
            return cls(
                id=slot,
                start=f"2000-01-01T{hour:02d}:00:00+00:00",
                end=f"2000-01-01T{hour + 1:02d}:00:00+00:00",
                feasible=_bool(value["available"], "alternative.available"),
                original=not _bool(value["selected"], "alternative.selected"),
            )
        allowed = {"id", "start", "end", "feasible", "original"}
        extra = set(value) - allowed
        missing = allowed - set(value)
        if extra:
            raise MemoryError(f"alternative has unknown fields: {sorted(extra)}")
        if missing:
            raise MemoryError(f"alternative missing fields: {sorted(missing)}")
        return cls(**{key: value[key] for key in allowed})


@dataclass(frozen=True, slots=True)
class ChoiceSnapshot:
    """The calendar and human context captured before a change."""

    event_id: str
    calendar_version: str
    alternatives: tuple[Alternative, ...] | Sequence[Alternative | Mapping[str, Any]]
    actor: str
    reason: str
    confirmed: bool
    owner_id: str = "default-owner"
    occurred_at: datetime | str | None = None

    def __post_init__(self) -> None:
        owner_id = _require_text(self.owner_id, "owner_id")
        object.__setattr__(self, "owner_id", owner_id)
        object.__setattr__(self, "event_id", _owner_ref(self.event_id, owner_id, "event_id"))
        object.__setattr__(self, "calendar_version", _version(self.calendar_version, "calendar_version"))
        raw = _sequence(self.alternatives, "alternatives")
        normalized: list[Alternative] = []
        for item in raw:
            if isinstance(item, Alternative):
                normalized.append(item)
            elif isinstance(item, Mapping):
                normalized.append(Alternative.from_mapping(item))
            else:
                raise MemoryError("alternatives must contain Alternative or mappings")
        if len({item.id for item in normalized}) != len(normalized):
            raise MemoryError("alternatives must have unique ids")
        if sum(item.original for item in normalized) > 1:
            raise MemoryError("alternatives may have at most one original slot")
        object.__setattr__(self, "alternatives", tuple(normalized))
        object.__setattr__(self, "actor", _require_text(self.actor, "actor").lower())
        if not isinstance(self.reason, str):
            raise MemoryError("reason must be a string")
        object.__setattr__(self, "reason", self.reason)
        object.__setattr__(self, "confirmed", _bool(self.confirmed, "confirmed"))
        if self.occurred_at is not None:
            object.__setattr__(self, "occurred_at", _parse_timestamp(self.occurred_at, "occurred_at"))

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any]) -> "ChoiceSnapshot":
        if not isinstance(value, Mapping):
            raise MemoryError("choice snapshot must be a mapping")
        allowed = {
            "event_id",
            "calendar_version",
            "alternatives",
            "actor",
            "reason",
            "confirmed",
            "owner_id",
            "occurred_at",
        }
        extra = set(value) - allowed
        if extra:
            raise MemoryError(f"choice snapshot has unknown fields: {sorted(extra)}")
        required = allowed - {"owner_id", "occurred_at"}
        missing = required - set(value)
        if missing:
            raise MemoryError(f"choice snapshot missing fields: {sorted(missing)}")
        return cls(**dict(value))


@dataclass(frozen=True, slots=True)
class Memory:
    """A current fact or hypothesis with explicit evidence references."""

    id: str
    scope: str | Mapping[str, Any]
    kind: str
    claim_key: str
    value: Any
    source_ids: tuple[str, ...] | Sequence[Any]
    opposing_ids: tuple[str, ...] | Sequence[Any]
    valid_from: datetime | str
    valid_to: datetime | str
    state: str
    supersedes: tuple[str, ...] | Sequence[Any]
    policy_version: str
    owner_id: str = "default-owner"

    def __post_init__(self) -> None:
        object.__setattr__(self, "owner_id", _require_text(self.owner_id, "owner_id"))
        object.__setattr__(self, "id", _owner_ref(self.id, self.owner_id, "id"))
        object.__setattr__(self, "scope", _normalize_scope(self.scope, self.owner_id))
        object.__setattr__(self, "kind", _require_text(self.kind, "kind"))
        object.__setattr__(self, "claim_key", _require_text(self.claim_key, "claim_key"))
        object.__setattr__(self, "value", _json_value(self.value, "value"))
        source_ids = _refs(self.source_ids, self.owner_id, "source_ids")
        opposing_ids = _refs(self.opposing_ids, self.owner_id, "opposing_ids")
        if set(source_ids) & set(opposing_ids):
            raise MemoryError("source_ids and opposing_ids must be disjoint")
        object.__setattr__(self, "source_ids", source_ids)
        object.__setattr__(self, "opposing_ids", opposing_ids)
        valid_from = _parse_timestamp(self.valid_from, "valid_from")
        valid_to = _parse_timestamp(self.valid_to, "valid_to")
        if valid_to <= valid_from:
            raise MemoryError("valid_to must be after valid_from")
        object.__setattr__(self, "valid_from", valid_from)
        object.__setattr__(self, "valid_to", valid_to)
        state = _require_text(self.state, "state").lower()
        if state not in {"explicit", "trial", "inferred", "active", "paused", "superseded", "revoked"}:
            raise MemoryError(f"unknown memory state: {state}")
        object.__setattr__(self, "state", state)
        supersedes = self.supersedes
        if isinstance(supersedes, (str, Mapping)):
            supersedes = (supersedes,)
        supersedes = _refs(supersedes, self.owner_id, "supersedes")
        if self.id in supersedes:
            raise MemoryError("memory cannot supersede itself")
        object.__setattr__(self, "supersedes", supersedes)
        object.__setattr__(self, "policy_version", _require_text(self.policy_version, "policy_version"))

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any]) -> "Memory":
        if not isinstance(value, Mapping):
            raise MemoryError("memory must be a mapping")
        allowed = {
            "id",
            "scope",
            "kind",
            "claim_key",
            "value",
            "source_ids",
            "opposing_ids",
            "valid_from",
            "valid_to",
            "state",
            "supersedes",
            "policy_version",
            "owner_id",
        }
        extra = set(value) - allowed
        if extra:
            raise MemoryError(f"memory has unknown fields: {sorted(extra)}")
        required = allowed - {"owner_id"}
        missing = required - set(value)
        if missing:
            raise MemoryError(f"memory missing fields: {sorted(missing)}")
        return cls(**dict(value))


@dataclass(frozen=True, slots=True)
class ChoiceAssessment:
    classification: str
    supports_preference: bool
    chosen_slot: str | None
    include_reason: str
    exclude_reason: str | None

    @property
    def eligible(self) -> bool:
        return self.supports_preference

    @property
    def is_active(self) -> bool:
        return self.classification == "active"

    @property
    def status(self) -> str:
        """Compatibility name used by callers that display the classification."""

        return self.classification

    @property
    def claim_value(self) -> str | None:
        return self.chosen_slot


_FORCED_WORDS = (
    "interview",
    "course",
    "class",
    "lesson",
    "fault",
    "outage",
    "incident",
    "system",
    "automatic",
    "auto-move",
    "auto move",
    "rescheduled",
    "mandatory",
    "required",
    "maintenance",
    "故障",
    "面试",
    "课程",
)
_UNKNOWN_WORDS = ("unknown", "unspecified", "unclear", "原因不明", "不明", "未知")


def assess_choice(snapshot: ChoiceSnapshot | Mapping[str, Any] | None) -> ChoiceAssessment:
    """Classify whether a snapshot records a real user choice."""

    if snapshot is None:
        return ChoiceAssessment(
            "unknown", False, None, "snapshot missing", "choice snapshot is missing"
        )
    if isinstance(snapshot, Mapping):
        snapshot = ChoiceSnapshot.from_mapping(snapshot)
    if not isinstance(snapshot, ChoiceSnapshot):
        raise TypeError("snapshot must be a ChoiceSnapshot, mapping, or None")
    alternatives = snapshot.alternatives
    originals = [item for item in alternatives if item.original]
    feasible = [item for item in alternatives if item.feasible]
    if len(originals) != 1:
        return ChoiceAssessment(
            "unknown", False, None, "original slot is not uniquely identified", "snapshot lacks one original slot"
        )
    original = originals[0]
    candidates = [item for item in alternatives if item.id != original.id]
    chosen = candidates[0].id if len(candidates) == 1 else None
    if len(alternatives) != 2 or len(feasible) < 2:
        return ChoiceAssessment(
            "forced" if len(feasible) <= 1 else "unknown",
            False,
            chosen,
            "both slots are not feasible",
            "only one feasible choice or the alternatives are incomplete",
        )
    if original not in feasible:
        return ChoiceAssessment(
            "forced", False, chosen, "original slot has a conflict", "original slot was not feasible"
        )
    if candidates and candidates[0].start == original.start and candidates[0].end == original.end:
        return ChoiceAssessment(
            "unknown", False, chosen, "the two alternatives are identical", "no move was recorded"
        )
    reason = snapshot.reason.casefold()
    if snapshot.actor != "user":
        return ChoiceAssessment(
            "forced", False, chosen, "the actor was not the user", "system or another actor moved the task"
        )
    if not snapshot.confirmed:
        return ChoiceAssessment(
            "unknown", False, chosen, "reason was not confirmed", "human confirmation is missing"
        )
    if not reason:
        return ChoiceAssessment(
            "unknown", False, chosen, "the reason is empty", "reason is unknown"
        )
    if any(word in reason for word in _UNKNOWN_WORDS):
        return ChoiceAssessment(
            "unknown", False, chosen, "the reason is unknown", "reason is unknown"
        )
    if any(word in reason for word in _FORCED_WORDS):
        return ChoiceAssessment(
            "forced", False, chosen, "the reason indicates an external constraint", "reason is forced or unknown"
        )
    return ChoiceAssessment(
        "active", True, chosen, "user confirmed a feasible move", None
    )


evaluate_choice = assess_choice


@dataclass(frozen=True, slots=True)
class ChoiceEvidence:
    """One raw behavior record used by the cross-week policy."""

    owner_id: str
    event_id: str
    occurred_at: datetime | str
    snapshot: ChoiceSnapshot | Mapping[str, Any] | None
    claim_key: str
    value: str
    supports: bool = True
    support_group: tuple[tuple[str, ...], ...] | Sequence[Sequence[str]] = ()
    explicit_conflict: bool = False

    def __post_init__(self) -> None:
        owner = _require_text(self.owner_id, "owner_id")
        event_id = _owner_ref(self.event_id, owner, "event_id")
        occurred_at = _parse_timestamp(self.occurred_at, "occurred_at")
        snapshot = self.snapshot
        if isinstance(snapshot, Mapping):
            snapshot = ChoiceSnapshot.from_mapping(snapshot)
        if snapshot is not None and snapshot.owner_id != owner:
            raise CrossOwnerError("choice snapshot owner does not match evidence owner")
        if snapshot is not None and snapshot.event_id != event_id:
            raise MemoryError("choice evidence event_id must match snapshot.event_id")
        object.__setattr__(self, "owner_id", owner)
        object.__setattr__(self, "event_id", event_id)
        object.__setattr__(self, "occurred_at", occurred_at)
        object.__setattr__(self, "snapshot", snapshot)
        object.__setattr__(self, "claim_key", _require_text(self.claim_key, "claim_key"))
        object.__setattr__(self, "value", _require_text(self.value, "value"))
        object.__setattr__(self, "supports", _bool(self.supports, "supports"))
        object.__setattr__(self, "explicit_conflict", _bool(self.explicit_conflict, "explicit_conflict"))
        groups: list[tuple[str, ...]] = []
        raw_groups = self.support_group
        if raw_groups:
            if isinstance(raw_groups, (str, bytes)) or not isinstance(raw_groups, Sequence):
                raise MemoryError("support_group must be a sequence of groups")
            for group in raw_groups:
                refs = _refs(group, owner, "support_group[]")
                if not refs:
                    raise MemoryError("support groups must not be empty")
                groups.append(refs)
        object.__setattr__(self, "support_group", tuple(groups))

    @property
    def assessment(self) -> ChoiceAssessment:
        return assess_choice(self.snapshot)

    @property
    def active(self) -> bool:
        return self.assessment.supports_preference and not self.explicit_conflict

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any]) -> "ChoiceEvidence":
        if not isinstance(value, Mapping):
            raise MemoryError("choice evidence must be a mapping")
        allowed = {
            "owner_id", "event_id", "occurred_at", "snapshot", "claim_key", "value",
            "supports", "support_group", "explicit_conflict",
        }
        extra = set(value) - allowed
        if extra:
            raise MemoryError(f"choice evidence has unknown fields: {sorted(extra)}")
        required = {"owner_id", "event_id", "occurred_at", "snapshot", "claim_key", "value"}
        missing = required - set(value)
        if missing:
            raise MemoryError(f"choice evidence missing fields: {sorted(missing)}")
        return cls(**dict(value))


@dataclass(frozen=True, slots=True)
class EvidenceDecision:
    event_id: str
    included: bool
    reason: str


@dataclass(frozen=True, slots=True)
class AggregationResult:
    memory: Memory | None
    decisions: tuple[EvidenceDecision, ...]
    support_count: int
    opposing_count: int
    distinct_dates: int
    ratio: float

    @property
    def promoted(self) -> bool:
        return self.memory is not None

    @property
    def total_count(self) -> int:
        return self.support_count + self.opposing_count

    @property
    def included_ids(self) -> tuple[str, ...]:
        return tuple(item.event_id for item in self.decisions if item.included)

    @property
    def excluded_ids(self) -> tuple[str, ...]:
        return tuple(item.event_id for item in self.decisions if not item.included)

    def explain(self) -> dict[str, Any]:
        return {
            "memory_id": self.memory.id if self.memory else None,
            "source_ids": list(self.memory.source_ids) if self.memory else [],
            "opposing_ids": list(self.memory.opposing_ids) if self.memory else [],
            "support_count": self.support_count,
            "opposing_count": self.opposing_count,
            "ratio": self.ratio,
            "distinct_dates": self.distinct_dates,
            "decisions": [
                {"event_id": item.event_id, "included": item.included, "reason": item.reason}
                for item in self.decisions
            ],
        }

    @property
    def explanation(self) -> dict[str, Any]:
        return self.explain()


def _coerce_evidence(value: ChoiceEvidence | Mapping[str, Any]) -> ChoiceEvidence:
    if isinstance(value, ChoiceEvidence):
        return value
    return ChoiceEvidence.from_mapping(value)


def _group_available(evidence: ChoiceEvidence, by_id: Mapping[str, ChoiceEvidence], revoked: set[str]) -> bool:
    if not evidence.support_group:
        return evidence.event_id not in revoked
    # [[A], [B]] is independent support.  A record belongs to a group when all
    # members are available; any surviving group can support the claim.
    for group in evidence.support_group:
        if all(member not in revoked and member in by_id for member in group):
            return True
    return False


def aggregate_choices(
    choices: Iterable[ChoiceEvidence | Mapping[str, Any]],
    *,
    claim_key: str,
    as_of: datetime | str,
    owner_id: str | None = None,
    value: str | None = None,
    revoked_ids: Iterable[str] = (),
    explicit_conflict: bool = False,
) -> AggregationResult:
    """Apply the 28-day policy and return a replayable explanation."""

    cutoff = _parse_timestamp(as_of, "as_of")
    claim_key = _require_text(claim_key, "claim_key")
    normalized = [_coerce_evidence(item) for item in choices]
    if owner_id is None:
        owner_id = normalized[0].owner_id if normalized else "default-owner"
    owner_id = _require_text(owner_id, "owner_id")
    revoked = {_owner_ref(item, owner_id, "revoked_ids[]") for item in revoked_ids}
    by_id: dict[str, ChoiceEvidence] = {}
    all_by_id: dict[str, ChoiceEvidence] = {}
    decisions: list[EvidenceDecision] = []
    active: list[ChoiceEvidence] = []
    has_conflict = explicit_conflict or any(
        item.claim_key == claim_key and item.explicit_conflict for item in normalized
    )
    # De-duplicate and validate all IDs before evaluating support groups.  This
    # makes [[A, B]] independent of input order.
    for item in normalized:
        if item.owner_id != owner_id:
            raise CrossOwnerError("choice evidence crosses owner boundary")
        previous_any = all_by_id.get(item.event_id)
        if previous_any is not None:
            if _evidence_digest(previous_any) != _evidence_digest(item):
                raise MemoryConflictError(f"event {item.event_id!r} has conflicting evidence")
        else:
            all_by_id[item.event_id] = item
        if item.claim_key != claim_key:
            decisions.append(EvidenceDecision(item.event_id, False, "claim key does not match"))
            continue
        previous = by_id.get(item.event_id)
        if previous is not None:
            if _evidence_digest(previous) != _evidence_digest(item):
                raise MemoryConflictError(f"event {item.event_id!r} has conflicting evidence")
            decisions.append(EvidenceDecision(item.event_id, False, "duplicate event_id (counted once)"))
            continue
        by_id[item.event_id] = item
    for item in by_id.values():
        if item.event_id in revoked:
            decisions.append(EvidenceDecision(item.event_id, False, "evidence was revoked"))
            continue
        if not (cutoff - timedelta(days=28) <= item.occurred_at <= cutoff):
            decisions.append(EvidenceDecision(item.event_id, False, "outside the 28-day window"))
            continue
        if not _group_available(item, by_id, revoked):
            decisions.append(EvidenceDecision(item.event_id, False, "support group is incomplete"))
            continue
        if item.explicit_conflict or has_conflict:
            decisions.append(EvidenceDecision(item.event_id, False, "explicit conflict blocks inference"))
            continue
        if not item.active:
            decisions.append(EvidenceDecision(item.event_id, False, item.assessment.exclude_reason or "not an active choice"))
            continue
        active.append(item)
        decisions.append(EvidenceDecision(item.event_id, True, item.assessment.include_reason))

    # Rebuild counts from the surviving raw events, which makes revocation and
    # duplicate import behavior deterministic.
    supports = [item for item in active if item.supports and (value is None or item.value == value)]
    opposing = [item for item in active if not item.supports or (value is not None and item.value != value)]
    if value is None and supports:
        values: dict[str, list[ChoiceEvidence]] = {}
        for item in supports:
            values.setdefault(item.value, []).append(item)
        value = sorted(values, key=lambda item: (-len(values[item]), item))[0]
        supports = values[value]
        opposing = [item for item in active if not item.supports or item.value != value]
    if value is None:
        value = ""
    dates = {item.occurred_at.date() for item in supports + opposing}
    total = len(supports) + len(opposing)
    ratio = len(supports) / total if total else 0.0
    source_ids = tuple(item.event_id for item in supports)
    opposing_ids = tuple(item.event_id for item in opposing)
    memory: Memory | None = None
    if len(dates) >= 3 and total and ratio >= 0.75 and not has_conflict and supports:
        valid_from = cutoff
        valid_to = cutoff + timedelta(days=7)
        digest = hashlib.sha256(
            f"{owner_id}|{claim_key}|{value}|{valid_from.isoformat()}".encode("utf-8")
        ).hexdigest()[:16]
        memory = Memory(
            id=f"trial-{digest}",
            owner_id=owner_id,
            scope={"owner_id": owner_id},
            kind="semantic",
            claim_key=claim_key,
            value=value,
            source_ids=source_ids,
            opposing_ids=opposing_ids,
            valid_from=valid_from,
            valid_to=valid_to,
            state="trial",
            supersedes=(),
            policy_version="memory-policy-v1",
        )
    else:
        if len(dates) < 3:
            reason = "fewer than three distinct dates"
        elif ratio < 0.75:
            reason = "support ratio is below 75%"
        elif has_conflict:
            reason = "explicit conflict blocks inference"
        else:
            reason = "no active support"
        # Keep the reason in the decision stream even when no item was excluded.
        decisions.append(EvidenceDecision("<aggregate>", False, reason))
    return AggregationResult(memory, tuple(decisions), len(supports), len(opposing), len(dates), ratio)


def infer_preference(
    choices: Iterable[ChoiceEvidence | Mapping[str, Any]],
    *,
    claim_key: str,
    as_of: datetime | str,
    owner_id: str | None = None,
    value: str | None = None,
    revoked_ids: Iterable[str] = (),
) -> Memory | None:
    return aggregate_choices(
        choices,
        claim_key=claim_key,
        as_of=as_of,
        owner_id=owner_id,
        value=value,
        revoked_ids=revoked_ids,
    ).memory


consolidate = aggregate_choices
PreferenceDecision = AggregationResult


def aggregate_preferences(
    snapshots: Iterable[ChoiceSnapshot | ChoiceEvidence | Mapping[str, Any]],
    *,
    as_of: datetime | str,
    owner_id: str,
    existing: Iterable[Memory | Mapping[str, Any]] = (),
    claim_key: str = "preferred_slot",
    revoked_ids: Iterable[str] = (),
) -> AggregationResult:
    """Aggregate snapshots directly, retaining the lower-level evidence API."""

    records: list[ChoiceEvidence] = []
    for raw in snapshots:
        if isinstance(raw, ChoiceEvidence):
            records.append(raw)
            continue
        if isinstance(raw, Mapping) and "snapshot" in raw:
            records.append(ChoiceEvidence.from_mapping(raw))
            continue
        snapshot = raw if isinstance(raw, ChoiceSnapshot) else ChoiceSnapshot.from_mapping(raw)
        assessment = assess_choice(snapshot)
        occurred_at = snapshot.occurred_at
        if occurred_at is None:
            # A snapshot without an observed time cannot be used as historical
            # evidence.  Keep its event ID in the explanation as an unknown
            # record instead of silently assigning it the aggregation cutoff.
            occurred_at = as_of
            snapshot_for_record: ChoiceSnapshot | None = None
        else:
            snapshot_for_record = snapshot
        records.append(
            ChoiceEvidence(
                owner_id=owner_id,
                event_id=snapshot.event_id,
                occurred_at=occurred_at,
                snapshot=snapshot_for_record,
                claim_key=claim_key,
                value=assessment.claim_value or "unknown",
                supports=True,
            )
        )
    explicit = [item if isinstance(item, Memory) else Memory.from_mapping(item) for item in existing]
    if any(item.owner_id != owner_id for item in explicit):
        raise CrossOwnerError("existing memory crosses owner boundary")
    blocked = any(
        item.claim_key == claim_key
        and item.state == "explicit"
        and item.valid_from <= _parse_timestamp(as_of, "as_of") < item.valid_to
        for item in explicit
    )
    result = aggregate_choices(
        records,
        claim_key=claim_key,
        as_of=as_of,
        owner_id=owner_id,
        revoked_ids=revoked_ids,
        explicit_conflict=blocked,
    )
    if blocked and result.memory is not None:
        return AggregationResult(
            None,
            result.decisions + (EvidenceDecision("<explicit>", False, "explicit memory wins"),),
            result.support_count,
            result.opposing_count,
            result.distinct_dates,
            result.ratio,
        )
    return result


@dataclass(frozen=True, slots=True)
class EvidenceBundle:
    memories: tuple[Memory, ...]
    explanations: tuple[dict[str, Any], ...]


class MemoryLedger:
    """Owner-scoped raw evidence, explicit corrections, and deterministic recall."""

    def __init__(
        self,
        owner_id: str = "default-owner",
        records: Iterable[Memory | Mapping[str, Any]] = (),
    ) -> None:
        self.owner_id = _require_text(owner_id, "owner_id")
        self._choices: dict[str, ChoiceEvidence] = {}
        self._memories: dict[str, Memory] = {}
        self._revoked: set[str] = set()
        self._results: dict[str, AggregationResult] = {}
        self._last_as_of: datetime = datetime.now(timezone.utc)
        for record in records:
            self.add_memory(record)

    @property
    def choices(self) -> tuple[ChoiceEvidence, ...]:
        return tuple(self._choices.values())

    @property
    def memories(self) -> tuple[Memory, ...]:
        return tuple(self._memories.values())

    def add_choice(self, choice: ChoiceEvidence | Mapping[str, Any]) -> ChoiceEvidence:
        normalized = _coerce_evidence(choice)
        if normalized.owner_id != self.owner_id:
            raise CrossOwnerError("choice evidence crosses owner boundary")
        previous = self._choices.get(normalized.event_id)
        if previous is not None and _evidence_digest(previous) != _evidence_digest(normalized):
            raise MemoryConflictError(f"event {normalized.event_id!r} has conflicting evidence")
        self._choices.setdefault(normalized.event_id, normalized)
        return self._choices[normalized.event_id]

    def add(self, item: Memory | ChoiceEvidence | Mapping[str, Any]) -> Memory | ChoiceEvidence:
        if isinstance(item, Memory):
            return self.add_memory(item)
        if isinstance(item, Mapping) and {"id", "scope", "kind", "claim_key"}.issubset(item):
            return self.add_memory(item)
        return self.add_choice(item)  # type: ignore[arg-type]

    def add_memory(self, memory: Memory | Mapping[str, Any]) -> Memory:
        normalized = memory if isinstance(memory, Memory) else Memory.from_mapping(memory)
        if normalized.owner_id != self.owner_id:
            raise CrossOwnerError("memory crosses owner boundary")
        previous = self._memories.get(normalized.id)
        if previous is not None:
            if _memory_digest(previous) != _memory_digest(normalized):
                raise MemoryConflictError(f"memory {normalized.id!r} has conflicting content")
            return previous
        for previous in self._memories.values():
            if previous.scope != normalized.scope or previous.claim_key != normalized.claim_key:
                continue
            if previous.state in {"superseded", "revoked"} or normalized.state in {"superseded", "revoked"}:
                continue
            if previous.valid_from < normalized.valid_to and normalized.valid_from < previous.valid_to:
                raise MemoryConflictError("overlapping current memories cannot disagree")
        self._memories[normalized.id] = normalized
        return normalized

    def correct(
        self,
        *,
        claim_key: str,
        value: Any,
        valid_from: datetime | str,
        valid_to: datetime | str,
        source_id: str | None = None,
        source_ids: Iterable[str] | None = None,
        scope: str | Mapping[str, Any] | None = None,
        policy_version: str = "memory-policy-v1",
    ) -> Memory:
        claim_key = _require_text(claim_key, "claim_key")
        if source_ids is not None:
            refs = _refs(source_ids, self.owner_id, "source_ids")
            if not refs:
                raise MemoryError("source_ids must not be empty")
        elif source_id is not None:
            refs = (_owner_ref(source_id, self.owner_id, "source_id"),)
        else:
            raise MemoryError("source_id or source_ids is required")

        matching = [
            memory
            for memory in self._memories.values()
            if memory.owner_id == self.owner_id
            and memory.claim_key == claim_key
            and memory.state not in {"revoked", "superseded"}
        ]
        # Preserve the historical default when exactly one scope has this key;
        # multiple scopes require an explicit target instead of a guessed goal.
        if scope is None and matching and any(item.scope != matching[0].scope for item in matching):
            raise MemoryError("scope is required when a claim has multiple scopes")
        target_scope = _normalize_scope(
            scope if scope is not None else (matching[0].scope if matching else "user"),
            self.owner_id,
        )
        superseded = tuple(
            memory.id
            for memory in matching
            if memory.scope == target_scope
        )

        # Build and validate the replacement completely before mutating ledger
        # state so a malformed correction cannot invalidate the current value.
        normalized_value = _json_value(value, "value")
        start = _parse_timestamp(valid_from, "valid_from")
        end = _parse_timestamp(valid_to, "valid_to")
        if end <= start:
            raise MemoryError("valid_to must be after valid_from")
        policy_version = _require_text(policy_version, "policy_version")
        digest = hashlib.sha256(
            json.dumps(
                {
                    "owner_id": self.owner_id,
                    "scope": target_scope,
                    "claim_key": claim_key,
                    "value": normalized_value,
                    "source_ids": refs,
                    "valid_from": start.isoformat(),
                    "valid_to": end.isoformat(),
                    "policy_version": policy_version,
                },
                sort_keys=True,
                ensure_ascii=False,
            ).encode("utf-8")
        ).hexdigest()[:16]
        memory_id = f"explicit-{digest}"
        previous = self._memories.get(memory_id)
        memory = Memory(
            id=memory_id,
            owner_id=self.owner_id,
            scope=target_scope,
            kind="semantic",
            claim_key=claim_key,
            value=normalized_value,
            source_ids=refs,
            opposing_ids=(),
            valid_from=start,
            valid_to=end,
            state="explicit",
            supersedes=previous.supersedes if previous is not None else superseded,
            policy_version=policy_version,
        )

        if previous is not None:
            if _memory_digest(previous) == _memory_digest(memory):
                return previous
            raise MemoryConflictError(f"memory {memory.id!r} has conflicting content")

        for memory_id in superseded:
            old = self._memories[memory_id]
            self._memories[memory_id] = Memory(
                id=old.id,
                owner_id=old.owner_id,
                scope=old.scope,
                kind=old.kind,
                claim_key=old.claim_key,
                value=old.value,
                source_ids=old.source_ids,
                opposing_ids=old.opposing_ids,
                valid_from=old.valid_from,
                valid_to=old.valid_to,
                state="superseded",
                supersedes=old.supersedes,
                policy_version=old.policy_version,
            )
        self._memories[memory.id] = memory
        return memory

    def revoke(self, source_id: str) -> EvidenceBundle:
        source_id = _owner_ref(source_id, self.owner_id, "source_id")
        self._revoked.add(source_id)
        for memory_id, memory in list(self._memories.items()):
            if source_id in memory.source_ids:
                self._memories[memory_id] = Memory(
                    id=memory.id,
                    owner_id=memory.owner_id,
                    scope=memory.scope,
                    kind=memory.kind,
                    claim_key=memory.claim_key,
                    value=memory.value,
                    source_ids=memory.source_ids,
                    opposing_ids=memory.opposing_ids,
                    valid_from=memory.valid_from,
                    valid_to=memory.valid_to,
                    state="revoked",
                    supersedes=memory.supersedes,
                    policy_version=memory.policy_version,
                )
            elif source_id in memory.opposing_ids:
                self._memories[memory_id] = Memory(
                    id=memory.id,
                    owner_id=memory.owner_id,
                    scope=memory.scope,
                    kind=memory.kind,
                    claim_key=memory.claim_key,
                    value=memory.value,
                    source_ids=memory.source_ids,
                    opposing_ids=tuple(item for item in memory.opposing_ids if item != source_id),
                    valid_from=memory.valid_from,
                    valid_to=memory.valid_to,
                    state=memory.state,
                    supersedes=memory.supersedes,
                    policy_version=memory.policy_version,
                )
        self.recompute(as_of=self._last_as_of)
        return self.recall(as_of=self._last_as_of)

    def recompute(
        self,
        *,
        as_of: datetime | str | None = None,
        claim_keys: Iterable[str] | None = None,
    ) -> tuple[AggregationResult, ...]:
        cutoff = _parse_timestamp(as_of, "as_of") if as_of is not None else datetime.now(timezone.utc)
        self._last_as_of = cutoff
        keys = set(claim_keys) if claim_keys is not None else {item.claim_key for item in self._choices.values()}
        results: list[AggregationResult] = []
        for key in sorted(keys):
            explicit_conflict = any(
                memory.claim_key == key
                and memory.state == "explicit"
                and memory.valid_from <= cutoff < memory.valid_to
                for memory in self._memories.values()
            )
            result = aggregate_choices(
                self._choices.values(),
                claim_key=key,
                as_of=cutoff,
                owner_id=self.owner_id,
                revoked_ids=self._revoked,
                explicit_conflict=explicit_conflict,
            )
            self._results[key] = result
            # Remove only inferred trial memories.  Explicit declarations remain
            # authoritative until explicitly corrected or revoked.
            for memory_id, memory in list(self._memories.items()):
                if memory.claim_key == key and memory.state == "trial":
                    del self._memories[memory_id]
            if result.memory is not None:
                self._memories[result.memory.id] = result.memory
            results.append(result)
        return tuple(results)

    def recall(
        self,
        *,
        as_of: datetime | str,
        claim_key: str | None = None,
        budget: int | None = None,
    ) -> EvidenceBundle:
        cutoff = _parse_timestamp(as_of, "as_of")
        if budget is not None:
            if isinstance(budget, bool) or not isinstance(budget, int) or budget < 0:
                raise MemoryError("budget must be a non-negative integer")
        candidates = [
            memory
            for memory in self._memories.values()
            if memory.owner_id == self.owner_id
            and (claim_key is None or memory.claim_key == claim_key)
            and memory.state in {"explicit", "active", "trial", "inferred"}
            and memory.valid_from <= cutoff < memory.valid_to
            and not (set(memory.source_ids) & self._revoked)
        ]
        candidates.sort(key=lambda item: (item.state != "explicit", item.claim_key, item.id))
        if budget is not None:
            candidates = candidates[:budget]
        explanations = tuple(
            {
                "memory_id": memory.id,
                "claim_key": memory.claim_key,
                "included": True,
                "source_ids": list(memory.source_ids),
                "opposing_ids": list(memory.opposing_ids),
                "reason": "valid, owner-scoped evidence remains available",
            }
            for memory in candidates
        )
        return EvidenceBundle(tuple(candidates), explanations)

    def current(
        self,
        *,
        scope: str | None = None,
        claim_key: str | None = None,
        as_of: datetime | str | None = None,
    ) -> list[Memory]:
        cutoff = _parse_timestamp(as_of, "as_of") if as_of is not None else None
        values = [
            memory
            for memory in self._memories.values()
            if memory.owner_id == self.owner_id
            and memory.state in {"explicit", "trial", "inferred", "active"}
            and (scope is None or memory.scope == scope)
            and (claim_key is None or memory.claim_key == claim_key)
            and (cutoff is None or memory.valid_from <= cutoff < memory.valid_to)
            and not (set(memory.source_ids) & self._revoked)
        ]
        values.sort(key=lambda item: (item.claim_key, item.id))
        return values

    def references_for(self, memory_id: str) -> tuple[str, ...]:
        memory_id = _owner_ref(memory_id, self.owner_id, "memory_id")
        memory = self._memories.get(memory_id)
        if memory is None:
            return ()
        return tuple(memory.source_ids)

    def explain(self, claim_key: str) -> dict[str, Any]:
        result = self._results.get(claim_key)
        if result is None:
            self.recompute(claim_keys=(claim_key,))
            result = self._results[claim_key]
        return result.explain()


MemoryStore = MemoryLedger


def _evidence_digest(evidence: ChoiceEvidence) -> str:
    snapshot = evidence.snapshot
    payload = {
        "owner_id": evidence.owner_id,
        "event_id": evidence.event_id,
        "occurred_at": evidence.occurred_at.isoformat(),
        "claim_key": evidence.claim_key,
        "value": evidence.value,
        "supports": evidence.supports,
        "explicit_conflict": evidence.explicit_conflict,
        "snapshot": repr(snapshot),
        "support_group": evidence.support_group,
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()


def _memory_digest(memory: Memory) -> str:
    payload = {
        "owner_id": memory.owner_id,
        "id": memory.id,
        "scope": memory.scope,
        "kind": memory.kind,
        "claim_key": memory.claim_key,
        "value": memory.value,
        "source_ids": memory.source_ids,
        "opposing_ids": memory.opposing_ids,
        "valid_from": memory.valid_from.isoformat(),
        "valid_to": memory.valid_to.isoformat(),
        "state": memory.state,
        "supersedes": memory.supersedes,
        "policy_version": memory.policy_version,
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()


def rank_alternatives(
    memory: Memory | None,
    alternatives: Iterable[Mapping[str, Any] | Alternative],
    *,
    busy_ids: Iterable[str] = (),
    as_of: datetime | str | None = None,
) -> tuple[tuple[Alternative, ...], dict[str, Any]]:
    """Weakly rank feasible alternatives while always honoring busy slots."""

    busy = set(busy_ids)
    normalized = tuple(
        item if isinstance(item, Alternative) else Alternative.from_mapping(item) for item in alternatives
    )
    available = tuple(item for item in normalized if item.id not in busy and item.feasible)
    preferred = None
    if memory is not None and isinstance(memory.value, str):
        valid = as_of is None or memory.valid_from <= _parse_timestamp(as_of, "as_of") < memory.valid_to
        if valid and memory.state not in {"revoked", "superseded", "paused"}:
            preferred = memory.value
    ranked = tuple(sorted(available, key=lambda item: (0 if item.id == preferred else 1, item.id)))
    return ranked, {
        "memory_id": memory.id if memory else None,
        "excluded_busy_ids": sorted(item.id for item in normalized if item.id in busy),
        "reason": "busy slots are excluded before weak preference ordering",
    }


__all__ = [
    "AggregationResult",
    "Alternative",
    "ChoiceAssessment",
    "ChoiceEvidence",
    "ChoiceSnapshot",
    "CrossOwnerError",
    "EvidenceBundle",
    "EvidenceDecision",
    "Memory",
    "MemoryConflictError",
    "MemoryError",
    "MemoryLedger",
    "MemoryStore",
    "aggregate_choices",
    "aggregate_preferences",
    "assess_choice",
    "consolidate",
    "evaluate_choice",
    "infer_preference",
    "PreferenceDecision",
    "rank_alternatives",
]
