"""Persistent, deterministic recovery for synthetic memory evidence.

This module is intentionally separate from :mod:`goalpilot.memory`.  It gives
the recovery experiment a small file backed ledger that can be closed and
opened again in a new process.  The file contains synthetic evidence metadata,
claim references, and audit tombstones only; it does not depend on a model,
database, baseline replay, or an accepted-only package.

The recall policy is explicit: records whose ``policy_version`` differs from
the requested version are filtered out.  Revocation is logical and immediate;
``purge_*`` additionally removes the stored source or claim body while keeping
an audit tombstone so a replayed event cannot resurrect it.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class RecoveryError(ValueError):
    """Base error for invalid or conflicting recovery records."""


class RecoveryOwnerError(RecoveryError):
    """An operation crossed the ledger's owner boundary."""


class RecoveryConflictError(RecoveryError):
    """An event or claim ID was reused with different content."""


def _text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value:
        raise RecoveryError(f"{field} must be a non-empty string")
    return value


def _owner_text(value: Any, field: str) -> str:
    value = _text(value, field)
    if ":" in value:
        raise RecoveryError(f"{field} must not contain ':'")
    return value


def _id(value: Any, owner_id: str, field: str) -> str:
    value = _text(value, field)
    if ":" in value:
        prefix, bare = value.split(":", 1)
        if prefix != owner_id or not bare:
            raise RecoveryOwnerError(f"{field} crosses owner boundary")
        return bare
    return value


def _timestamp(value: datetime | str, field: str) -> datetime:
    if isinstance(value, datetime):
        result = value
    elif isinstance(value, str):
        try:
            result = datetime.fromisoformat(value)
        except ValueError as exc:
            raise RecoveryError(f"{field} must be an ISO 8601 timestamp") from exc
    else:
        raise RecoveryError(f"{field} must be a datetime or ISO 8601 string")
    if result.tzinfo is None or result.utcoffset() is None:
        raise RecoveryError(f"{field} must include a timezone")
    return result.astimezone(timezone.utc)


def _json(value: Any, field: str) -> Any:
    try:
        return json.loads(json.dumps(value, ensure_ascii=False, sort_keys=True))
    except (TypeError, ValueError) as exc:
        raise RecoveryError(f"{field} must be JSON-compatible") from exc


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


def _digest(value: Any) -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _ids(values: Sequence[Any] | None, owner_id: str, field: str) -> tuple[str, ...]:
    if values is None:
        return ()
    if isinstance(values, (str, bytes)) or not isinstance(values, Sequence):
        raise RecoveryError(f"{field} must be a sequence")
    result = tuple(_id(item, owner_id, f"{field}[]") for item in values)
    if len(set(result)) != len(result):
        raise RecoveryError(f"{field} must not contain duplicates")
    return result


def _groups(
    values: Sequence[Sequence[Any]] | None,
    source_ids: tuple[str, ...],
    owner_id: str,
) -> tuple[tuple[str, ...], ...]:
    if values is None:
        # A source list with no explicit grouping means independent support.
        return tuple((source_id,) for source_id in source_ids)
    if isinstance(values, (str, bytes)) or not isinstance(values, Sequence):
        raise RecoveryError("support_groups must be a sequence of groups")
    allowed = set(source_ids)
    result: list[tuple[str, ...]] = []
    for group in values:
        if isinstance(group, (str, bytes)) or not isinstance(group, Sequence):
            raise RecoveryError("each support group must be a sequence")
        normalized = _ids(group, owner_id, "support_groups[]")
        if not normalized:
            raise RecoveryError("support groups must not be empty")
        if any(source_id not in allowed for source_id in normalized):
            raise RecoveryError("support groups must reference source_ids")
        if normalized not in result:
            result.append(normalized)
    if not result:
        raise RecoveryError("support_groups must contain at least one group")
    return tuple(result)


@dataclass(frozen=True, slots=True)
class SourceRecord:
    """A source event and its auditable, non-sensitive metadata."""

    source_id: str
    event_id: str
    owner_id: str
    target_id: str
    observed_at: datetime
    metadata: Mapping[str, Any]
    state: str = "active"

    def to_dict(self, *, include_metadata: bool = True) -> dict[str, Any]:
        result: dict[str, Any] = {
            "source_id": self.source_id,
            "event_id": self.event_id,
            "owner_id": self.owner_id,
            "target_id": self.target_id,
            "observed_at": _iso(self.observed_at),
            "state": self.state,
        }
        if include_metadata:
            result["metadata"] = _json(self.metadata, "metadata")
        return result


@dataclass(frozen=True, slots=True)
class MemoryClaim:
    """A derived claim with explicit source support groups."""

    claim_id: str
    owner_id: str
    target_id: str
    claim_key: str
    value: Any
    policy_version: str
    observed_at: datetime
    valid_from: datetime
    valid_to: datetime
    source_ids: tuple[str, ...]
    support_groups: tuple[tuple[str, ...], ...]
    state: str = "active"
    supersedes: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "claim_id": self.claim_id,
            "owner_id": self.owner_id,
            "target_id": self.target_id,
            "claim_key": self.claim_key,
            "value": _json(self.value, "value"),
            "policy_version": self.policy_version,
            "observed_at": _iso(self.observed_at),
            "valid_from": _iso(self.valid_from),
            "valid_to": _iso(self.valid_to),
            "source_ids": list(self.source_ids),
            "support_groups": [list(group) for group in self.support_groups],
            "state": self.state,
            "supersedes": list(self.supersedes),
        }


@dataclass(frozen=True, slots=True)
class RecallSource:
    """Source metadata returned alongside one recalled claim."""

    source_id: str
    event_id: str
    target_id: str
    observed_at: datetime
    support_group: tuple[str, ...]
    metadata: Mapping[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_id": self.source_id,
            "event_id": self.event_id,
            "target_id": self.target_id,
            "observed_at": _iso(self.observed_at),
            "support_group": list(self.support_group),
            "metadata": _json(self.metadata, "metadata"),
        }


@dataclass(frozen=True, slots=True)
class RecallItem:
    """One claim visible at a fixed owner, target, policy, and time."""

    claim_id: str
    owner_id: str
    target_id: str
    claim_key: str
    value: Any
    policy_version: str
    observed_at: datetime
    valid_from: datetime
    valid_to: datetime
    support_groups: tuple[tuple[str, ...], ...]
    sources: tuple[RecallSource, ...]

    @property
    def source_ids(self) -> tuple[str, ...]:
        return tuple(source.source_id for source in self.sources)

    def to_dict(self) -> dict[str, Any]:
        return {
            "claim_id": self.claim_id,
            "owner_id": self.owner_id,
            "target_id": self.target_id,
            "claim_key": self.claim_key,
            "value": _json(self.value, "value"),
            "policy_version": self.policy_version,
            "observed_at": _iso(self.observed_at),
            "valid_from": _iso(self.valid_from),
            "valid_to": _iso(self.valid_to),
            "support_groups": [list(group) for group in self.support_groups],
            "sources": [source.to_dict() for source in self.sources],
        }


@dataclass(frozen=True, slots=True)
class DeletionReceipt:
    """Audit result separating logical revocation, cleared bodies, and work left."""

    operation: str
    owner_id: str
    item_id: str
    logical_revocation: bool
    cleared: tuple[str, ...]
    pending: tuple[str, ...]
    recorded_at: datetime

    def to_dict(self) -> dict[str, Any]:
        return {
            "operation": self.operation,
            "owner_id": self.owner_id,
            "item_id": self.item_id,
            "logical_revocation": self.logical_revocation,
            "cleared": list(self.cleared),
            "pending": list(self.pending),
            "recorded_at": _iso(self.recorded_at),
        }


class MemoryRecoveryLedger:
    """Owner-scoped JSON ledger with deterministic cross-session recovery."""

    SCHEMA_VERSION = 1
    ACTIVE_STATES = frozenset({"active", "explicit", "trial", "inferred"})

    def __init__(self, path: str | os.PathLike[str], owner_id: str, *, create: bool = True) -> None:
        self.path = Path(path)
        self.owner_id = _owner_text(owner_id, "owner_id")
        self._closed = False
        if self.path.exists():
            self._data = self._read()
            stored_owner = self._data.get("owner_id")
            if stored_owner != self.owner_id:
                raise RecoveryOwnerError("ledger owner does not match stored owner")
        elif create:
            self._data = {
                "schema_version": self.SCHEMA_VERSION,
                "owner_id": self.owner_id,
                "sources": {},
                "events": {},
                "claims": {},
                "audit": [],
            }
            self._write()
        else:
            raise RecoveryError(f"ledger does not exist: {self.path}")
        self._validate_data()

    def _ensure_open(self) -> None:
        if self._closed:
            raise RecoveryError("ledger is closed")

    def _read(self) -> dict[str, Any]:
        try:
            with self.path.open("r", encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, json.JSONDecodeError) as exc:
            raise RecoveryError(f"cannot read ledger: {self.path}") from exc
        if not isinstance(data, dict):
            raise RecoveryError("ledger root must be an object")
        return data

    def _write(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix=f".{self.path.name}.", suffix=".tmp", dir=self.path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(self._data, handle, ensure_ascii=False, sort_keys=True, indent=2)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, self.path)
        finally:
            try:
                os.unlink(temporary)
            except FileNotFoundError:
                pass

    def _validate_data(self) -> None:
        if self._data.get("schema_version") != self.SCHEMA_VERSION:
            raise RecoveryError("unsupported memory recovery ledger schema")
        if not isinstance(self._data.get("sources"), dict):
            raise RecoveryError("ledger sources must be an object")
        if not isinstance(self._data.get("events"), dict):
            raise RecoveryError("ledger events must be an object")
        if not isinstance(self._data.get("claims"), dict):
            raise RecoveryError("ledger claims must be an object")
        if not isinstance(self._data.get("audit"), list):
            raise RecoveryError("ledger audit must be a list")
        active_claims: list[MemoryClaim] = []
        for raw in self._data["claims"].values():
            claim = self._claim_from_dict(raw)
            if claim.state in self.ACTIVE_STATES:
                active_claims.append(claim)
        for index, left in enumerate(active_claims):
            for right in active_claims[index + 1 :]:
                if self._same_value_scope(left, right) and self._intervals_overlap(left, right):
                    raise RecoveryError(
                        "ledger contains overlapping active single-value claims "
                        f"for target {left.target_id!r} and key {left.claim_key!r}"
                    )

    @staticmethod
    def _same_value_scope(left: MemoryClaim, right: MemoryClaim) -> bool:
        # policy_version describes the derivation policy, not a separate scope.
        return (
            left.owner_id == right.owner_id
            and left.target_id == right.target_id
            and left.claim_key == right.claim_key
        )

    @staticmethod
    def _intervals_overlap(left: MemoryClaim, right: MemoryClaim) -> bool:
        return left.valid_from < right.valid_to and right.valid_from < left.valid_to

    def close(self) -> None:
        """Flush and close this instance; a new instance can reopen the path."""

        if not self._closed:
            self._write()
            self._closed = True

    def __enter__(self) -> "MemoryRecoveryLedger":
        self._ensure_open()
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()

    @staticmethod
    def _event_digest(*, target_id: str, observed_at: datetime, metadata: Mapping[str, Any]) -> str:
        return _digest({
            "target_id": target_id,
            "observed_at": _iso(observed_at),
            "metadata": _json(metadata, "metadata"),
        })

    def import_event(
        self,
        *,
        event_id: str,
        target_id: str,
        observed_at: datetime | str,
        source_id: str | None = None,
        metadata: Mapping[str, Any] | None = None,
    ) -> SourceRecord:
        """Import one source event, deduplicated by ``(owner_id, event_id)``.

        A revoked or purged event is returned in its existing state.  Replaying
        it therefore cannot restore the source body or make a claim visible.
        A changed payload for the same event ID raises ``RecoveryConflictError``.
        """

        self._ensure_open()
        event_id = _id(event_id, self.owner_id, "event_id")
        source_id = _id(source_id or event_id, self.owner_id, "source_id")
        target_id = _id(target_id, self.owner_id, "target_id")
        observed = _timestamp(observed_at, "observed_at")
        if metadata is None:
            metadata = {}
        if not isinstance(metadata, Mapping):
            raise RecoveryError("metadata must be an object")
        metadata_value = _json(metadata, "metadata")
        if not isinstance(metadata_value, dict):
            raise RecoveryError("metadata must be an object")
        event_digest = self._event_digest(
            target_id=target_id, observed_at=observed, metadata=metadata_value
        )
        events = self._data["events"]
        existing = events.get(event_id)
        if existing is not None:
            if existing.get("digest") != event_digest:
                raise RecoveryConflictError(f"event {event_id!r} has conflicting content")
            existing_source_id = existing["source_id"]
            source = self._data["sources"].get(existing_source_id)
            if source is None:
                return SourceRecord(
                    source_id=existing_source_id,
                    event_id=event_id,
                    owner_id=self.owner_id,
                    target_id=existing["target_id"],
                    observed_at=_timestamp(existing["observed_at"], "observed_at"),
                    metadata={},
                    state=existing.get("state", "purged"),
                )
            return self._source_from_dict(source)
        if source_id in self._data["sources"] or any(
            event.get("source_id") == source_id for event in events.values()
        ):
            raise RecoveryConflictError(f"source {source_id!r} is already used")
        state = "active"
        events[event_id] = {
            "source_id": source_id,
            "target_id": target_id,
            "observed_at": _iso(observed),
            "digest": event_digest,
            "state": state,
        }
        self._data["sources"][source_id] = {
            "source_id": source_id,
            "event_id": event_id,
            "owner_id": self.owner_id,
            "target_id": target_id,
            "observed_at": _iso(observed),
            "metadata": metadata_value,
            "state": state,
        }
        self._write()
        return self._source_from_dict(self._data["sources"][source_id])

    def _source_from_dict(self, value: Mapping[str, Any]) -> SourceRecord:
        return SourceRecord(
            source_id=_id(value["source_id"], self.owner_id, "source_id"),
            event_id=_id(value["event_id"], self.owner_id, "event_id"),
            owner_id=self.owner_id,
            target_id=_id(value["target_id"], self.owner_id, "target_id"),
            observed_at=_timestamp(value["observed_at"], "observed_at"),
            metadata=_json(value.get("metadata", {}), "metadata"),
            state=_text(value.get("state", "active"), "state"),
        )

    def add_claim(
        self,
        *,
        claim_id: str,
        target_id: str,
        claim_key: str,
        value: Any,
        policy_version: str,
        observed_at: datetime | str,
        valid_from: datetime | str,
        valid_to: datetime | str,
        source_ids: Sequence[str],
        support_groups: Sequence[Sequence[str]] | None = None,
        supersedes: Sequence[str] = (),
        state: str = "active",
    ) -> MemoryClaim:
        """Store one claim and mark explicitly superseded claims as historical."""

        self._ensure_open()
        claim_id = _id(claim_id, self.owner_id, "claim_id")
        target_id = _id(target_id, self.owner_id, "target_id")
        claim_key = _text(claim_key, "claim_key")
        policy_version = _text(policy_version, "policy_version")
        observed = _timestamp(observed_at, "observed_at")
        start = _timestamp(valid_from, "valid_from")
        end = _timestamp(valid_to, "valid_to")
        if end <= start:
            raise RecoveryError("valid_to must be after valid_from")
        state = _text(state, "state").lower()
        if state not in self.ACTIVE_STATES | {"superseded", "revoked"}:
            raise RecoveryError(f"unknown claim state: {state}")
        normalized_sources = _ids(source_ids, self.owner_id, "source_ids")
        if not normalized_sources:
            raise RecoveryError("source_ids must contain at least one source")
        groups = _groups(support_groups, normalized_sources, self.owner_id)
        normalized_supersedes = _ids(supersedes, self.owner_id, "supersedes")
        if claim_id in normalized_supersedes:
            raise RecoveryError("claim cannot supersede itself")
        for source_id in normalized_sources:
            source = self._data["sources"].get(source_id)
            if source is None:
                raise RecoveryError(f"unknown source: {source_id}")
            if source.get("state") in {"revoked", "purged"}:
                raise RecoveryError(f"source {source_id!r} is not active")
            if source.get("target_id") != target_id:
                raise RecoveryError("claim target_id must match every source")
        existing = self._data["claims"].get(claim_id)
        normalized_value = _json(value, "value")
        candidate = MemoryClaim(
            claim_id=claim_id,
            owner_id=self.owner_id,
            target_id=target_id,
            claim_key=claim_key,
            value=normalized_value,
            policy_version=policy_version,
            observed_at=observed,
            valid_from=start,
            valid_to=end,
            source_ids=normalized_sources,
            support_groups=groups,
            state=state,
            supersedes=normalized_supersedes,
        )
        if existing is not None:
            previous = self._claim_from_dict(existing)
            if previous.to_dict() != candidate.to_dict():
                raise RecoveryConflictError(f"claim {claim_id!r} has conflicting content")
            return previous
        superseded_rows: list[dict[str, Any]] = []
        if normalized_supersedes and state not in self.ACTIVE_STATES:
            raise RecoveryError("only an active correction can supersede claims")
        for old_id in normalized_supersedes:
            old = self._data["claims"].get(old_id)
            if old is None:
                raise RecoveryError(f"unknown superseded claim: {old_id}")
            if old["owner_id"] != self.owner_id:
                raise RecoveryOwnerError("superseded claim crosses owner boundary")
            old_claim = self._claim_from_dict(old)
            if (old_claim.target_id, old_claim.claim_key) != (target_id, claim_key):
                raise RecoveryError("a claim can only supersede the same target and claim_key")
            if old_claim.state not in self.ACTIVE_STATES:
                raise RecoveryError("only an active claim can be superseded")
            superseded_rows.append(old)

        superseded_ids = set(normalized_supersedes)
        for old_id, raw in self._data["claims"].items():
            old_claim = self._claim_from_dict(raw)
            if (
                candidate.state in self.ACTIVE_STATES
                and old_claim.state in self.ACTIVE_STATES
                and self._same_value_scope(old_claim, candidate)
                and self._intervals_overlap(old_claim, candidate)
                and old_id not in superseded_ids
            ):
                raise RecoveryConflictError(
                    "active single-value claim overlaps for "
                    f"target {target_id!r}, claim_key {claim_key!r}: {old_id!r}"
                )
        for old in superseded_rows:
            old["state"] = "superseded"
        self._data["claims"][claim_id] = candidate.to_dict()
        self._write()
        return candidate

    def _claim_from_dict(self, value: Mapping[str, Any]) -> MemoryClaim:
        sources = _ids(value["source_ids"], self.owner_id, "source_ids")
        return MemoryClaim(
            claim_id=_id(value["claim_id"], self.owner_id, "claim_id"),
            owner_id=self.owner_id,
            target_id=_id(value["target_id"], self.owner_id, "target_id"),
            claim_key=_text(value["claim_key"], "claim_key"),
            value=_json(value["value"], "value"),
            policy_version=_text(value["policy_version"], "policy_version"),
            observed_at=_timestamp(value["observed_at"], "observed_at"),
            valid_from=_timestamp(value["valid_from"], "valid_from"),
            valid_to=_timestamp(value["valid_to"], "valid_to"),
            source_ids=sources,
            support_groups=_groups(value["support_groups"], sources, self.owner_id),
            state=_text(value.get("state", "active"), "state"),
            supersedes=_ids(value.get("supersedes", ()), self.owner_id, "supersedes"),
        )

    def _active_groups(
        self, claim: MemoryClaim, cutoff: datetime
    ) -> tuple[tuple[str, ...], ...]:
        active: list[tuple[str, ...]] = []
        for group in claim.support_groups:
            if all(
                source_id in self._data["sources"]
                and self._data["sources"][source_id].get("state") == "active"
                and _timestamp(self._data["sources"][source_id]["observed_at"], "observed_at") <= cutoff
                for source_id in group
            ):
                active.append(group)
        return tuple(active)

    def recall(
        self,
        *,
        target_id: str,
        policy_version: str,
        as_of: datetime | str,
        claim_key: str | None = None,
        owner_id: str | None = None,
    ) -> tuple[RecallItem, ...]:
        """Return claims visible under owner, target, policy, and time filters.

        Policy mismatches are filtered, as documented by this module.  A claim
        is visible only when at least one complete support group remains after
        logical revocation and when it is valid and observed by ``as_of``.
        """

        self._ensure_open()
        if owner_id is not None and _owner_text(owner_id, "owner_id") != self.owner_id:
            raise RecoveryOwnerError("recall owner does not match ledger owner")
        target_id = _id(target_id, self.owner_id, "target_id")
        policy_version = _text(policy_version, "policy_version")
        cutoff = _timestamp(as_of, "as_of")
        requested_key = _text(claim_key, "claim_key") if claim_key is not None else None
        result: list[RecallItem] = []
        for raw in self._data["claims"].values():
            claim = self._claim_from_dict(raw)
            if claim.owner_id != self.owner_id or claim.target_id != target_id:
                continue
            if claim.policy_version != policy_version:
                continue
            if requested_key is not None and claim.claim_key != requested_key:
                continue
            if claim.state not in self.ACTIVE_STATES:
                continue
            if not (claim.valid_from <= cutoff < claim.valid_to and claim.observed_at <= cutoff):
                continue
            groups = self._active_groups(claim, cutoff)
            if not groups:
                continue
            sources: list[RecallSource] = []
            seen: set[str] = set()
            for group in groups:
                for source_id in group:
                    if source_id in seen:
                        continue
                    source = self._source_from_dict(self._data["sources"][source_id])
                    seen.add(source_id)
                    sources.append(
                        RecallSource(
                            source_id=source.source_id,
                            event_id=source.event_id,
                            target_id=source.target_id,
                            observed_at=source.observed_at,
                            support_group=group,
                            metadata=source.metadata,
                        )
                    )
            if not sources:
                continue
            result.append(
                RecallItem(
                    claim_id=claim.claim_id,
                    owner_id=self.owner_id,
                    target_id=claim.target_id,
                    claim_key=claim.claim_key,
                    value=claim.value,
                    policy_version=claim.policy_version,
                    observed_at=claim.observed_at,
                    valid_from=claim.valid_from,
                    valid_to=claim.valid_to,
                    support_groups=groups,
                    sources=tuple(sources),
                )
            )
        result.sort(key=lambda item: (item.observed_at, item.claim_id))
        return tuple(result)

    def revoke_source(self, source_id: str) -> DeletionReceipt:
        """Logically revoke a source immediately while retaining its audit row."""

        self._ensure_open()
        source_id = _id(source_id, self.owner_id, "source_id")
        source = self._data["sources"].get(source_id)
        if source is None:
            event = next((item for item in self._data["events"].values() if item["source_id"] == source_id), None)
            if event is None:
                raise RecoveryError(f"unknown source: {source_id}")
            if event.get("state") != "purged":
                event["state"] = "revoked"
        else:
            source["state"] = "revoked"
            event = self._data["events"][source["event_id"]]
            event["state"] = "revoked"
        receipt = DeletionReceipt(
            operation="revoke_source",
            owner_id=self.owner_id,
            item_id=source_id,
            logical_revocation=True,
            cleared=(),
            pending=("source_body", "derived_index", "summary_cache"),
            recorded_at=datetime.now(timezone.utc),
        )
        self._data["audit"].append(receipt.to_dict())
        self._write()
        return receipt

    def purge_source(self, source_id: str) -> DeletionReceipt:
        """Revoke a source and remove its stored body, retaining a tombstone."""

        self._ensure_open()
        source_id = _id(source_id, self.owner_id, "source_id")
        source = self._data["sources"].get(source_id)
        event = next((item for item in self._data["events"].values() if item["source_id"] == source_id), None)
        if source is None and event is None:
            raise RecoveryError(f"unknown source: {source_id}")
        if event is None:
            raise RecoveryError(f"source {source_id!r} has no event tombstone")
        event["state"] = "purged"
        self._data["sources"].pop(source_id, None)
        receipt = DeletionReceipt(
            operation="purge_source",
            owner_id=self.owner_id,
            item_id=source_id,
            logical_revocation=True,
            cleared=("source_body",),
            pending=("derived_index", "summary_cache"),
            recorded_at=datetime.now(timezone.utc),
        )
        self._data["audit"].append(receipt.to_dict())
        self._write()
        return receipt

    def purge_claim(self, claim_id: str) -> DeletionReceipt:
        """Remove a claim body while retaining source events and audit history."""

        self._ensure_open()
        claim_id = _id(claim_id, self.owner_id, "claim_id")
        if claim_id not in self._data["claims"]:
            raise RecoveryError(f"unknown claim: {claim_id}")
        self._data["claims"].pop(claim_id)
        receipt = DeletionReceipt(
            operation="purge_claim",
            owner_id=self.owner_id,
            item_id=claim_id,
            logical_revocation=True,
            cleared=("claim_record",),
            pending=("derived_index", "summary_cache"),
            recorded_at=datetime.now(timezone.utc),
        )
        self._data["audit"].append(receipt.to_dict())
        self._write()
        return receipt

    @property
    def audit(self) -> tuple[Mapping[str, Any], ...]:
        self._ensure_open()
        return tuple(_json(item, "audit") for item in self._data["audit"])

    def source_state(self, source_id: str) -> str:
        """Return active, revoked, or purged state after reopening."""

        self._ensure_open()
        source_id = _id(source_id, self.owner_id, "source_id")
        source = self._data["sources"].get(source_id)
        if source is not None:
            return _text(source.get("state", "active"), "state")
        event = next((item for item in self._data["events"].values() if item["source_id"] == source_id), None)
        if event is None:
            raise RecoveryError(f"unknown source: {source_id}")
        return _text(event.get("state", "purged"), "state")


MemoryRecoveryStore = MemoryRecoveryLedger

__all__ = [
    "DeletionReceipt",
    "MemoryClaim",
    "MemoryRecoveryLedger",
    "MemoryRecoveryStore",
    "RecallItem",
    "RecallSource",
    "RecoveryConflictError",
    "RecoveryError",
    "RecoveryOwnerError",
    "SourceRecord",
]
