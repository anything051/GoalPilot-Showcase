"""Owner-scoped L0/L1/L2 layered memory store.

The store reuses two existing primitives instead of re-implementing them:

* :func:`goalpilot.memory.assess_choice` classifies confirmed choice events
  into ``active`` / ``forced`` / ``unknown``.
* :func:`goalpilot.memory.aggregate_choices` applies the existing 28-day,
  three-distinct-date, 75%-support policy for L2 aggregation.
* :class:`goalpilot.memory_recovery.MemoryRecoveryLedger` owns source
  import/deduplication and revocation tombstones, so a restart or a duplicate
  import can never resurrect a revoked source.

Every owner has its own ledger, state file and scalar version file.  Recalling
with ``memory_enabled=False`` reads only the scalar version file and never
touches L0/L1/L2 or the ledger, which lets a probe prove zero historical reads.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from goalpilot.memory import (
    Alternative,
    ChoiceEvidence,
    ChoiceSnapshot,
    CrossOwnerError,
    MemoryConflictError,
    aggregate_choices,
    assess_choice,
)
from goalpilot.memory_recovery import (
    MemoryRecoveryLedger,
    RecoveryError,
    RecoveryOwnerError,
    SourceRecord,
)

from .models import (
    L0Fact,
    L1Choice,
    L2Preference,
    RecallResult,
    RecalledPreference,
    RetractionReceipt,
)


class MemoryLayerError(ValueError):
    """Base error for rejected layered memory operations."""


class UnknownSourceError(MemoryLayerError):
    """A choice or temporary fact referenced a source that was never imported."""


class SourceRevokedError(MemoryLayerError):
    """An operation tried to use a source that was already revoked or purged."""


class ChoiceNotConfirmedError(MemoryLayerError):
    """Only confirmed choice events may enter L1."""


class StaleVersionError(MemoryLayerError):
    """A proposal referenced an outdated ``memory_version``."""


HistoryProbe = Callable[[str, str], None]


@dataclass
class _OwnerState:
    owner: str
    ledger: MemoryRecoveryLedger
    l1: dict[str, L1Choice] = field(default_factory=dict)
    l2: dict[str, L2Preference] = field(default_factory=dict)
    l0: dict[str, L0Fact] = field(default_factory=dict)
    last_as_of: datetime | None = None
    version: int = 0


def _require_text(value: Any, field_name: str) -> str:
    if not isinstance(value, str) or not value:
        raise MemoryLayerError(f"{field_name} must be a non-empty string")
    return value


def _require_owner(value: Any) -> str:
    owner = _require_text(value, "owner")
    if ":" in owner:
        raise MemoryLayerError("owner must not contain ':'")
    return owner


def _parse_ts(value: Any, field_name: str) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError as exc:
            raise MemoryLayerError(f"{field_name} must be an ISO 8601 timestamp") from exc
    else:
        raise MemoryLayerError(f"{field_name} must be an ISO 8601 string or datetime")
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise MemoryLayerError(f"{field_name} must include a timezone")
    return parsed.astimezone(timezone.utc)


def _scoped_id(owner: str, value: Any, field_name: str) -> str:
    raw = _require_text(value, field_name)
    if ":" in raw:
        prefix, bare = raw.split(":", 1)
        if not prefix or not bare:
            raise MemoryLayerError(f"{field_name} is malformed")
        if prefix != owner:
            raise CrossOwnerError(f"{field_name} crosses owner boundary")
        return bare
    return raw


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


def _digest(value: Any) -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _write_json_atomic(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, sort_keys=True, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def _synthesize_snapshot(
    owner: str,
    event_id: str,
    occurred_at: datetime,
    value: str,
    original_value: str | None,
    forced: bool,
    actor: str,
    reason: str,
    confirmed: bool,
    alternatives: Sequence[Any] | None,
) -> ChoiceSnapshot:
    if alternatives is not None:
        if isinstance(alternatives, (str, bytes)) or not isinstance(alternatives, Sequence):
            raise MemoryLayerError("alternatives must be a sequence")
        normalized = [
            item if isinstance(item, Alternative) else Alternative.from_mapping(item)
            for item in alternatives
        ]
    else:
        original_id = original_value if original_value else f"original-{value}"
        if original_id == value:
            original_id = "original"
        normalized = [
            Alternative(
                id=original_id,
                start="2000-01-01T08:00:00+00:00",
                end="2000-01-01T09:00:00+00:00",
                feasible=not forced,
                original=True,
            ),
            Alternative(
                id=value,
                start="2000-01-01T09:00:00+00:00",
                end="2000-01-01T10:00:00+00:00",
                feasible=True,
                original=False,
            ),
        ]
    return ChoiceSnapshot(
        owner_id=owner,
        event_id=event_id,
        calendar_version="layered-v1",
        alternatives=normalized,
        actor=actor,
        reason=reason,
        confirmed=confirmed,
        occurred_at=occurred_at,
    )


def _same_choice_content(left: L1Choice, right: L1Choice) -> bool:
    left_payload = left.to_dict()
    right_payload = right.to_dict()
    left_payload.pop("retracted", None)
    right_payload.pop("retracted", None)
    return left_payload == right_payload


class LayeredMemoryStore:
    """Owner-scoped L0/L1/L2 store with ledger-backed retraction."""

    SCHEMA_VERSION = 1
    POLICY_VERSION = "memory-policy-v1"

    def __init__(
        self,
        root: str | os.PathLike[str],
        *,
        history_probe: HistoryProbe | None = None,
    ) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self._history_probe = history_probe
        self._owners: dict[str, _OwnerState] = {}

    # ------------------------------------------------------------------
    # Paths and persistence helpers
    # ------------------------------------------------------------------

    def _slug(self, owner: str) -> str:
        safe = re.sub(r"[^A-Za-z0-9_.-]", "_", owner)[:32] or "owner"
        digest = hashlib.sha256(owner.encode("utf-8")).hexdigest()[:16]
        return f"{safe}-{digest}"

    def _ledger_path(self, owner: str) -> Path:
        return self.root / f"{self._slug(owner)}.ledger.json"

    def _state_path(self, owner: str) -> Path:
        return self.root / f"{self._slug(owner)}.state.json"

    def _version_path(self, owner: str) -> Path:
        return self.root / f"{self._slug(owner)}.version.json"

    def _read_version_file(self, owner: str) -> int:
        path = self._version_path(owner)
        if not path.exists():
            return 0
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise MemoryLayerError(f"cannot read version file for {owner!r}") from exc
        if data.get("owner_id") != owner:
            raise CrossOwnerError("version file owner does not match requested owner")
        version = data.get("memory_version", 0)
        if isinstance(version, bool) or not isinstance(version, int) or version < 0:
            raise MemoryLayerError("memory_version must be a non-negative integer")
        return version

    def _write_version_file(self, state: _OwnerState) -> None:
        _write_json_atomic(
            self._version_path(state.owner),
            {
                "schema_version": self.SCHEMA_VERSION,
                "owner_id": state.owner,
                "memory_version": state.version,
            },
        )

    def _persist(self, state: _OwnerState) -> None:
        payload = {
            "schema_version": self.SCHEMA_VERSION,
            "owner_id": state.owner,
            "memory_version": state.version,
            "last_as_of": _iso(state.last_as_of) if state.last_as_of else None,
            "l1_events": {key: value.to_dict() for key, value in state.l1.items()},
            "l2_preferences": {key: value.to_dict() for key, value in state.l2.items()},
        }
        _write_json_atomic(self._state_path(state.owner), payload)
        self._write_version_file(state)

    def _load_state_file(
        self, owner: str
    ) -> tuple[dict[str, L1Choice], dict[str, L2Preference], datetime | None, int]:
        path = self._state_path(owner)
        if not path.exists():
            return {}, {}, None, 0
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise MemoryLayerError(f"cannot read layered state for {owner!r}") from exc
        if data.get("schema_version") != self.SCHEMA_VERSION:
            raise MemoryLayerError("unsupported layered memory schema")
        if data.get("owner_id") != owner:
            raise CrossOwnerError("layered state owner does not match requested owner")
        l1: dict[str, L1Choice] = {}
        for raw in data.get("l1_events", {}).values():
            event = L1Choice.from_dict(raw)
            if event.owner_id != owner:
                raise CrossOwnerError("L1 event owner does not match requested owner")
            l1[event.event_id] = event
        l2: dict[str, L2Preference] = {}
        for raw in data.get("l2_preferences", {}).values():
            preference = L2Preference.from_dict(raw)
            if preference.owner_id != owner:
                raise CrossOwnerError("L2 preference owner does not match requested owner")
            l2[preference.preference_id] = preference
        last_as_of = _parse_ts(data["last_as_of"], "last_as_of") if data.get("last_as_of") else None
        version = data.get("memory_version", 0)
        if isinstance(version, bool) or not isinstance(version, int) or version < 0:
            raise MemoryLayerError("memory_version must be a non-negative integer")
        return l1, l2, last_as_of, version

    def _ensure_state(self, owner: str) -> _OwnerState:
        owner = _require_owner(owner)
        existing = self._owners.get(owner)
        if existing is not None:
            return existing
        ledger_path = self._ledger_path(owner)
        ledger = MemoryRecoveryLedger(ledger_path, owner)
        l1, l2, last_as_of, state_version = self._load_state_file(owner)
        version = max(state_version, self._read_version_file(owner))
        changed = False
        reconciled: dict[str, L1Choice] = {}
        for event_id, event in l1.items():
            if not event.retracted and self._ledger_source_state(ledger, event.source_id) != "active":
                event = L1Choice.from_dict({**event.to_dict(), "retracted": True})
                changed = True
            reconciled[event_id] = event
        state = _OwnerState(
            owner=owner,
            ledger=ledger,
            l1=reconciled,
            l2=l2,
            l0={},
            last_as_of=last_as_of,
            version=version,
        )
        if changed:
            cutoff = last_as_of or self._fallback_cutoff(state)
            state.l2 = self._derive_l2(state, cutoff)
            state.last_as_of = cutoff
            state.version += 1
            self._persist(state)
        self._owners[owner] = state
        return state

    @staticmethod
    def _ledger_source_state(ledger: MemoryRecoveryLedger, source_id: str) -> str:
        try:
            return ledger.source_state(source_id)
        except (RecoveryError, RecoveryOwnerError):
            return "unknown"

    @staticmethod
    def _fallback_cutoff(state: _OwnerState) -> datetime:
        if state.l1:
            return max(event.occurred_at for event in state.l1.values())
        return datetime.now(timezone.utc)

    # ------------------------------------------------------------------
    # Probe handling
    # ------------------------------------------------------------------

    @staticmethod
    def _call_probe(probe: Any, owner: str, layer: str) -> None:
        if probe is None:
            return
        if callable(probe):
            probe(owner, layer)
            return
        record = getattr(probe, "record", None)
        if callable(record):
            record(owner, layer)
            return
        raise MemoryLayerError("history_probe must be callable or expose record(owner, layer)")

    # ------------------------------------------------------------------
    # L0: current-session temporary facts
    # ------------------------------------------------------------------

    def remember_temporary(
        self,
        owner: str,
        *,
        fact_id: str,
        claim_key: str,
        value: str,
        session_id: str,
        created_at: datetime | str,
        expires_at: datetime | str,
        scope: str = "user",
        source_id: str | None = None,
        reason: str = "",
    ) -> L0Fact:
        owner = _require_owner(owner)
        state = self._ensure_state(owner)
        fact_id = _scoped_id(owner, fact_id, "fact_id")
        claim_key = _require_text(claim_key, "claim_key")
        value = _require_text(value, "value")
        scope = _require_text(scope, "scope")
        session_id = _require_text(session_id, "session_id")
        created = _parse_ts(created_at, "created_at")
        expires = _parse_ts(expires_at, "expires_at")
        if expires <= created:
            raise MemoryLayerError("expires_at must be after created_at")
        normalized_source: str | None = None
        if source_id is not None:
            normalized_source = _scoped_id(owner, source_id, "source_id")
            source_state = self._ledger_source_state(state.ledger, normalized_source)
            if source_state == "unknown":
                raise UnknownSourceError(f"unknown source: {normalized_source}")
            if source_state != "active":
                raise SourceRevokedError(f"source {normalized_source!r} is not active")
        fact = L0Fact(
            fact_id=fact_id,
            owner_id=owner,
            claim_key=claim_key,
            value=value,
            scope=scope,
            session_id=session_id,
            source_id=normalized_source,
            reason=reason if isinstance(reason, str) else str(reason),
            created_at=created,
            expires_at=expires,
        )
        previous = state.l0.get(fact_id)
        if previous is not None:
            if previous.to_dict() == fact.to_dict():
                return previous
            raise MemoryConflictError(f"temporary fact {fact_id!r} has conflicting content")
        state.l0[fact_id] = fact
        state.version += 1
        self._persist(state)
        return fact

    def expire_temporary(self, owner: str, as_of: datetime | str) -> int:
        owner = _require_owner(owner)
        state = self._ensure_state(owner)
        cutoff = _parse_ts(as_of, "as_of")
        expired = [
            fact_id
            for fact_id, fact in state.l0.items()
            if not fact.is_active(cutoff)
        ]
        for fact_id in expired:
            del state.l0[fact_id]
        if expired:
            state.version += 1
            self._persist(state)
        return len(expired)

    # ------------------------------------------------------------------
    # Sources and L1: confirmed choice events
    # ------------------------------------------------------------------

    def import_source(
        self,
        owner: str,
        *,
        event_id: str,
        observed_at: datetime | str,
        source_id: str | None = None,
        target_id: str = "memory",
        metadata: Mapping[str, Any] | None = None,
    ) -> SourceRecord:
        owner = _require_owner(owner)
        state = self._ensure_state(owner)
        event_id = _scoped_id(owner, event_id, "event_id")
        target_id = _scoped_id(owner, target_id, "target_id")
        normalized_source = _scoped_id(owner, source_id, "source_id") if source_id is not None else None
        try:
            return state.ledger.import_event(
                event_id=event_id,
                target_id=target_id,
                observed_at=observed_at,
                source_id=normalized_source,
                metadata=metadata,
            )
        except RecoveryOwnerError as exc:
            raise CrossOwnerError(str(exc)) from exc
        except RecoveryError as exc:
            raise MemoryLayerError(str(exc)) from exc

    def record_choice(
        self,
        owner: str,
        *,
        event_id: str,
        source_id: str,
        occurred_at: datetime | str,
        claim_key: str,
        value: str,
        scope: str = "user",
        reason: str = "",
        actor: str = "user",
        confirmed: bool = True,
        forced: bool = False,
        original_value: str | None = None,
        alternatives: Sequence[Any] | None = None,
    ) -> L1Choice:
        owner = _require_owner(owner)
        state = self._ensure_state(owner)
        event_id = _scoped_id(owner, event_id, "event_id")
        source_id = _scoped_id(owner, source_id, "source_id")
        occurred = _parse_ts(occurred_at, "occurred_at")
        claim_key = _require_text(claim_key, "claim_key")
        value = _require_text(value, "value")
        scope = _require_text(scope, "scope")
        actor = _require_text(actor, "actor").lower()
        if not isinstance(confirmed, bool) or not isinstance(forced, bool):
            raise MemoryLayerError("confirmed and forced must be booleans")
        if not confirmed:
            raise ChoiceNotConfirmedError("only confirmed choice events may enter L1")
        if not isinstance(reason, str):
            raise MemoryLayerError("reason must be a string")
        source_state = self._ledger_source_state(state.ledger, source_id)
        if source_state == "unknown":
            raise UnknownSourceError(f"unknown source: {source_id}")
        snapshot = _synthesize_snapshot(
            owner=owner,
            event_id=event_id,
            occurred_at=occurred,
            value=value,
            original_value=original_value,
            forced=forced,
            actor=actor,
            reason=reason,
            confirmed=confirmed,
            alternatives=alternatives,
        )
        assessment = assess_choice(snapshot)
        if assessment.chosen_slot is not None and assessment.chosen_slot != value:
            raise MemoryLayerError(
                "value must match the chosen alternative in the supplied snapshot"
            )
        classification = assessment.classification
        if forced and classification == "active":
            classification = "forced"
        candidate = L1Choice(
            event_id=event_id,
            owner_id=owner,
            source_id=source_id,
            occurred_at=occurred,
            claim_key=claim_key,
            value=value,
            scope=scope,
            reason=reason,
            actor=actor,
            confirmed=confirmed,
            classification=classification,
            retracted=False,
            original_value=original_value,
            forced=forced or classification == "forced",
            include_reason=assessment.include_reason,
            exclude_reason=assessment.exclude_reason,
        )
        previous = state.l1.get(event_id)
        if previous is not None:
            if _same_choice_content(previous, candidate):
                return previous
            raise MemoryConflictError(f"choice event {event_id!r} has conflicting content")
        if source_state != "active":
            raise SourceRevokedError(f"source {source_id!r} is not active")
        state.l1[event_id] = candidate
        if state.last_as_of is None or occurred > state.last_as_of:
            state.last_as_of = occurred
        state.l2 = self._derive_l2(state, state.last_as_of)
        state.version += 1
        self._persist(state)
        return candidate

    def l1_events(
        self,
        owner: str,
        *,
        include_retracted: bool = True,
    ) -> tuple[L1Choice, ...]:
        owner = _require_owner(owner)
        state = self._ensure_state(owner)
        events = [
            event
            for event in state.l1.values()
            if include_retracted or not event.retracted
        ]
        events.sort(key=lambda item: (item.occurred_at, item.event_id))
        return tuple(events)

    # ------------------------------------------------------------------
    # Retraction and L2 recomputation
    # ------------------------------------------------------------------

    def retract_source(
        self,
        owner: str,
        source_id: str,
        *,
        as_of: datetime | str | None = None,
    ) -> RetractionReceipt:
        owner = _require_owner(owner)
        state = self._ensure_state(owner)
        source_id = _scoped_id(owner, source_id, "source_id")
        prior_state = self._ledger_source_state(state.ledger, source_id)
        if prior_state == "unknown":
            raise UnknownSourceError(f"unknown source: {source_id}")
        try:
            state.ledger.revoke_source(source_id)
        except RecoveryOwnerError as exc:
            raise CrossOwnerError(str(exc)) from exc
        except RecoveryError as exc:
            raise MemoryLayerError(str(exc)) from exc

        cleared = sorted(
            fact_id
            for fact_id, fact in state.l0.items()
            if fact.source_id == source_id
        )
        for fact_id in cleared:
            del state.l0[fact_id]

        invalidated: list[str] = []
        for event_id, event in list(state.l1.items()):
            if event.source_id == source_id and not event.retracted:
                state.l1[event_id] = L1Choice.from_dict({**event.to_dict(), "retracted": True})
                invalidated.append(event_id)
        invalidated.sort()

        cutoff = (
            _parse_ts(as_of, "as_of")
            if as_of is not None
            else (state.last_as_of or self._fallback_cutoff(state))
        )
        previous_l2 = _digest({key: value.to_dict() for key, value in state.l2.items()})
        state.l2 = self._derive_l2(state, cutoff)
        state.last_as_of = cutoff
        current_l2 = _digest({key: value.to_dict() for key, value in state.l2.items()})
        l2_changed = previous_l2 != current_l2
        changed = prior_state == "active" or bool(cleared) or bool(invalidated) or l2_changed
        if changed:
            state.version += 1
            self._persist(state)
        return RetractionReceipt(
            owner=owner,
            source_id=source_id,
            cleared_l0_fact_ids=tuple(cleared),
            invalidated_l1_event_ids=tuple(invalidated),
            recomputed_l2_preference_ids=tuple(sorted(state.l2)),
            memory_version=state.version,
        )

    def recompute(
        self,
        owner: str,
        as_of: datetime | str,
    ) -> tuple[L2Preference, ...]:
        owner = _require_owner(owner)
        state = self._ensure_state(owner)
        cutoff = _parse_ts(as_of, "as_of")
        previous = _digest({key: value.to_dict() for key, value in state.l2.items()})
        state.l2 = self._derive_l2(state, cutoff)
        state.last_as_of = cutoff
        current = _digest({key: value.to_dict() for key, value in state.l2.items()})
        if previous != current:
            state.version += 1
            self._persist(state)
        return tuple(sorted(state.l2.values(), key=lambda item: item.preference_id))

    def l2_preferences(self, owner: str) -> tuple[L2Preference, ...]:
        owner = _require_owner(owner)
        state = self._ensure_state(owner)
        return tuple(sorted(state.l2.values(), key=lambda item: item.preference_id))

    def _derive_l2(self, state: _OwnerState, as_of: datetime) -> dict[str, L2Preference]:
        groups: dict[tuple[str, str], list[L1Choice]] = {}
        retracted_ids: list[str] = []
        for event in state.l1.values():
            if event.retracted:
                retracted_ids.append(event.event_id)
                continue
            if event.classification != "active":
                continue
            groups.setdefault((event.claim_key, event.scope), []).append(event)
        derived: dict[str, L2Preference] = {}
        for claim_key, scope in sorted(groups):
            events = sorted(groups[(claim_key, scope)], key=lambda item: (item.occurred_at, item.event_id))
            evidences: list[ChoiceEvidence] = []
            for event in events:
                snapshot = _synthesize_snapshot(
                    owner=state.owner,
                    event_id=event.event_id,
                    occurred_at=event.occurred_at,
                    value=event.value,
                    original_value=event.original_value,
                    forced=event.forced,
                    actor=event.actor,
                    reason=event.reason,
                    confirmed=event.confirmed,
                    alternatives=None,
                )
                evidences.append(
                    ChoiceEvidence(
                        owner_id=state.owner,
                        event_id=event.event_id,
                        occurred_at=event.occurred_at,
                        snapshot=snapshot,
                        claim_key=event.claim_key,
                        value=event.value,
                        supports=True,
                    )
                )
            aggregation = aggregate_choices(
                evidences,
                claim_key=claim_key,
                as_of=as_of,
                owner_id=state.owner,
                revoked_ids=retracted_ids,
            )
            if aggregation.memory is None:
                continue
            decisions = tuple(
                {
                    "event_id": decision.event_id,
                    "included": decision.included,
                    "reason": decision.reason,
                }
                for decision in aggregation.decisions
            )
            digest = hashlib.sha256(
                f"{state.owner}|{scope}|{claim_key}|{aggregation.memory.value}".encode("utf-8")
            ).hexdigest()[:16]
            preference = L2Preference(
                preference_id=f"l2-{digest}",
                owner_id=state.owner,
                claim_key=claim_key,
                value=str(aggregation.memory.value),
                scope=scope,
                valid_from=aggregation.memory.valid_from,
                valid_to=aggregation.memory.valid_to,
                source_event_ids=tuple(aggregation.memory.source_ids),
                opposing_event_ids=tuple(aggregation.memory.opposing_ids),
                support_count=aggregation.support_count,
                opposing_count=aggregation.opposing_count,
                ratio=aggregation.ratio,
                distinct_dates=aggregation.distinct_dates,
                decisions=decisions,
                policy_version=aggregation.memory.policy_version,
                computed_at=as_of,
            )
            derived[preference.preference_id] = preference
        return derived

    # ------------------------------------------------------------------
    # Versioning and proposal rejection
    # ------------------------------------------------------------------

    def current_version(self, owner: str) -> int:
        owner = _require_owner(owner)
        state = self._owners.get(owner)
        if state is not None:
            return state.version
        return self._read_version_file(owner)

    def require_current_version(self, owner: str, memory_version: int) -> int:
        owner = _require_owner(owner)
        if isinstance(memory_version, bool) or not isinstance(memory_version, int):
            raise MemoryLayerError("memory_version must be an integer")
        current = self.current_version(owner)
        if memory_version != current:
            raise StaleVersionError(
                f"stale memory_version {memory_version}; current is {current}"
            )
        return current

    def validate_proposal(self, owner: str, proposal: Any) -> bool:
        if isinstance(proposal, Mapping):
            version = proposal.get("memory_version")
        else:
            version = proposal
        self.require_current_version(owner, version)
        return True

    # ------------------------------------------------------------------
    # Frozen recall interface
    # ------------------------------------------------------------------

    def recall(
        self,
        owner: str,
        as_of: datetime | str,
        memory_enabled: bool,
        *,
        hard_constraints: Iterable[Any] = (),
        history_probe: Any = None,
    ) -> RecallResult:
        owner = _require_owner(owner)
        cutoff = _parse_ts(as_of, "as_of")
        if not isinstance(memory_enabled, bool):
            raise MemoryLayerError("memory_enabled must be a boolean")
        constraints = tuple(hard_constraints)
        if not memory_enabled:
            return RecallResult(
                owner=owner,
                as_of=cutoff,
                memory_enabled=False,
                preferences=(),
                effective_source_ids=(),
                memory_version=self.current_version(owner),
                hard_constraints=constraints,
            )

        probe = history_probe if history_probe is not None else self._history_probe
        self._call_probe(probe, owner, "L0")
        state = self._ensure_state(owner)
        self._call_probe(probe, owner, "L1")
        self._call_probe(probe, owner, "L2")
        version = state.version
        preferences: list[RecalledPreference] = []

        active_l0 = sorted(
            (
                fact
                for fact in state.l0.values()
                if fact.owner_id == owner and fact.is_active(cutoff)
            ),
            key=lambda item: (item.claim_key, item.scope, item.fact_id),
        )
        for fact in active_l0:
            source_ids = (fact.source_id,) if fact.source_id else ()
            preferences.append(
                RecalledPreference(
                    preference_id=f"l0-{fact.fact_id}",
                    layer="L0",
                    claim_key=fact.claim_key,
                    value=fact.value,
                    scope=fact.scope,
                    source_ids=source_ids,
                    source_chain={
                        "layer": "L0",
                        "fact_id": fact.fact_id,
                        "session_id": fact.session_id,
                        "created_at": _iso(fact.created_at),
                        "expires_at": _iso(fact.expires_at),
                        "source_id": fact.source_id,
                        "reason": fact.reason,
                    },
                    explanation="current-session temporary fact",
                    memory_version=version,
                )
            )

        derived = self._derive_l2(state, cutoff)
        for preference in sorted(derived.values(), key=lambda item: item.preference_id):
            if not preference.is_active(cutoff):
                continue
            l1_source_ids = [
                state.l1[event_id].source_id if event_id in state.l1 else ""
                for event_id in preference.source_event_ids
            ]
            source_ids = tuple(sorted({item for item in l1_source_ids if item}))
            preferences.append(
                RecalledPreference(
                    preference_id=preference.preference_id,
                    layer="L2",
                    claim_key=preference.claim_key,
                    value=preference.value,
                    scope=preference.scope,
                    source_ids=source_ids,
                    source_chain={
                        "layer": "L2",
                        "l1_event_ids": list(preference.source_event_ids),
                        "l1_source_ids": l1_source_ids,
                        "opposing_event_ids": list(preference.opposing_event_ids),
                        "aggregation_basis": {
                            "policy_version": preference.policy_version,
                            "support_count": preference.support_count,
                            "opposing_count": preference.opposing_count,
                            "ratio": preference.ratio,
                            "distinct_dates": preference.distinct_dates,
                            "decisions": [dict(item) for item in preference.decisions],
                        },
                    },
                    explanation=(
                        "cross-session preference aggregated from "
                        f"{preference.support_count} supporting L1 events on "
                        f"{preference.distinct_dates} distinct dates"
                    ),
                    memory_version=version,
                )
            )

        preferences.sort(
            key=lambda item: (
                item.claim_key,
                item.scope,
                0 if item.layer == "L0" else 1,
                item.preference_id,
            )
        )
        effective = tuple(
            sorted({source_id for item in preferences for source_id in item.source_ids})
        )
        return RecallResult(
            owner=owner,
            as_of=cutoff,
            memory_enabled=True,
            preferences=tuple(preferences),
            effective_source_ids=effective,
            memory_version=version,
            hard_constraints=constraints,
        )


def recall(
    owner: str,
    as_of: datetime | str,
    memory_enabled: bool,
    *,
    store: LayeredMemoryStore,
    hard_constraints: Iterable[Any] = (),
    history_probe: Any = None,
) -> RecallResult:
    """Module-level convenience wrapper around ``LayeredMemoryStore.recall``."""

    if not isinstance(store, LayeredMemoryStore):
        raise MemoryLayerError("store must be a LayeredMemoryStore")
    return store.recall(
        owner,
        as_of,
        memory_enabled,
        hard_constraints=hard_constraints,
        history_probe=history_probe,
    )
