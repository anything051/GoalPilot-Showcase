"""Read-only memory view built from synthetic local records.

The projection is intentionally pure: it does not read or write files, import
the local app store/server, or mutate the records supplied by the caller.  It
accepts the compact local display shape as well as dictionary shapes emitted
by :mod:`goalpilot.memory` and :mod:`goalpilot.memory_recovery`.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, is_dataclass
from datetime import datetime
from typing import Any

from goalpilot.memory import MemoryConflictError


NO_EVIDENCE = "无证据记录"

_PREFERENCE_KEYS = ("preference", "text", "content", "value", "claim_value")
_SOURCE_KEYS = (
    "source",
    "source_description",
    "source_detail",
    "source_label",
    "provenance",
    "origin",
    "evidence_source",
)
_REASON_KEYS = (
    "applies_because",
    "reason",
    "applicability",
    "applicable_reason",
    "rationale",
    "why",
)
_SUGGESTION_KEYS = ("suggestion", "suggestion_text", "next_step")
_CREATED_AT_KEYS = (
    "created_at",
    "occurred_at",
    "observed_at",
    "valid_from",
    "timestamp",
)
_KIND_KEYS = ("kind", "type")


@dataclass(frozen=True, slots=True)
class _NormalizedRecord:
    source_id: str
    kind: str
    preference: str
    source: str
    applies_because: str
    created_at: str
    suggestion_text: str | None

    @property
    def has_evidence(self) -> bool:
        return (
            self.preference != NO_EVIDENCE
            and self.source != NO_EVIDENCE
            and self.applies_because != NO_EVIDENCE
        )


def _as_mapping(value: Any, context: str) -> Mapping[str, Any]:
    if isinstance(value, Mapping):
        return value
    if is_dataclass(value) and not isinstance(value, type):
        return asdict(value)
    to_dict = getattr(value, "to_dict", None)
    if callable(to_dict):
        converted = to_dict()
        if isinstance(converted, Mapping):
            return converted
    raise ValueError(f"{context} must be a mapping or expose to_dict()")


def _optional_mapping(value: Any) -> Mapping[str, Any]:
    if value is None:
        return {}
    try:
        return _as_mapping(value, "nested value")
    except (TypeError, ValueError):
        return {}


def _text_value(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        text = value.strip()
        return text or None
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, (Mapping, list, tuple)):
        try:
            return json.dumps(
                value,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
                default=str,
            )
        except (TypeError, ValueError):
            text = str(value).strip()
            return text or None
    text = str(value).strip()
    return text or None


def _first_text(
    mappings: Sequence[Mapping[str, Any]],
    keys: Sequence[str],
) -> str | None:
    for mapping in mappings:
        for key in keys:
            if key not in mapping:
                continue
            text = _text_value(mapping[key])
            if text is not None and text != NO_EVIDENCE:
                return text
    return None


def _suggestion_from(
    mappings: Sequence[Mapping[str, Any]],
) -> str | None:
    for mapping in mappings:
        for key in _SUGGESTION_KEYS:
            if key not in mapping:
                continue
            raw = mapping[key]
            if isinstance(raw, Mapping):
                raw = raw.get("text", raw.get("value"))
            text = _text_value(raw)
            if text is not None and text != NO_EVIDENCE:
                return text
    return None


def _created_at_from(mappings: Sequence[Mapping[str, Any]]) -> str:
    for mapping in mappings:
        for key in _CREATED_AT_KEYS:
            if key not in mapping:
                continue
            text = _text_value(mapping[key])
            if text is not None:
                return text
    return ""


def _require_source_id(value: Any, context: str) -> str:
    if isinstance(value, Mapping):
        value = value.get("source_id", value.get("id"))
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{context} must be a non-empty string")
    return value.strip()


def _optional_source_id(mapping: Mapping[str, Any], key: str) -> str | None:
    if key not in mapping or mapping[key] is None:
        return None
    value = mapping[key]
    if not isinstance(value, str):
        raise ValueError(f"{key} must be a non-empty string")
    text = value.strip()
    return text or None


def _sequence_items(value: Any) -> list[Any]:
    if isinstance(value, Mapping):
        return [value]
    if isinstance(value, str):
        return [value]
    if isinstance(value, (bytes, bytearray)):
        return []
    if isinstance(value, Sequence):
        return list(value)
    return []


def _source_ids_from_list(value: Any, field: str) -> list[str]:
    result: list[str] = []
    for item in _sequence_items(value):
        if isinstance(item, Mapping):
            candidate = item.get("source_id", item.get("id"))
        else:
            candidate = item
        result.append(_require_source_id(candidate, f"{field}[]"))
    return result


def _normalize_record(raw_record: Any, index: int) -> list[_NormalizedRecord]:
    record = _as_mapping(raw_record, f"records[{index}]")
    metadata = _optional_mapping(record.get("metadata"))
    snapshot = _optional_mapping(record.get("snapshot"))
    details = _optional_mapping(record.get("details"))
    base_contexts = (record, metadata, snapshot, details)

    source_items: list[Mapping[str, Any]] = []
    if "sources" in record:
        for raw_source in _sequence_items(record["sources"]):
            source_items.append(
                _as_mapping(raw_source, f"records[{index}].sources[]")
            )

    source_by_id: dict[str, Mapping[str, Any]] = {}
    source_order: list[tuple[str, Mapping[str, Any]]] = []
    for source_item in source_items:
        source_id = (
            _optional_source_id(source_item, "source_id")
            or _optional_source_id(source_item, "event_id")
            or _optional_source_id(source_item, "id")
        )
        if source_id is None:
            raise ValueError(f"records[{index}].sources[] missing source_id")
        source_by_id[source_id] = source_item
        source_order.append((source_id, source_item))

    entries: list[tuple[str, Mapping[str, Any]]] = []
    direct_source_id = _optional_source_id(record, "source_id")
    if direct_source_id is not None:
        entries.append((direct_source_id, source_by_id.get(direct_source_id, {})))

    if not entries:
        event_id = _optional_source_id(record, "event_id")
        if event_id is not None:
            entries.append((event_id, source_by_id.get(event_id, {})))

    if not entries and "source_ids" in record:
        for source_id in _source_ids_from_list(record["source_ids"], "source_ids"):
            entries.append((source_id, source_by_id.get(source_id, {})))

    if not entries:
        entries.extend(source_order)

    if not entries:
        for key in ("id", "claim_id"):
            fallback = _optional_source_id(record, key)
            if fallback is not None:
                entries.append((fallback, source_by_id.get(fallback, {})))
                break

    if not entries:
        raise ValueError(f"records[{index}] missing source_id")

    normalized: list[_NormalizedRecord] = []
    for source_id, source_map in entries:
        source_metadata = _optional_mapping(source_map.get("metadata"))
        lookup_contexts = (
            record,
            metadata,
            snapshot,
            details,
            source_map,
            source_metadata,
        )
        created_contexts = (
            source_map,
            source_metadata,
            record,
            metadata,
            snapshot,
            details,
        )
        preference = _first_text(lookup_contexts, _PREFERENCE_KEYS) or NO_EVIDENCE
        source = _first_text(lookup_contexts, _SOURCE_KEYS) or NO_EVIDENCE
        applies_because = _first_text(lookup_contexts, _REASON_KEYS) or NO_EVIDENCE
        kind = _first_text(lookup_contexts, _KIND_KEYS) or "unknown"
        normalized.append(
            _NormalizedRecord(
                source_id=source_id,
                kind=kind,
                preference=preference,
                source=source,
                applies_because=applies_because,
                created_at=_created_at_from(created_contexts),
                suggestion_text=_suggestion_from(lookup_contexts),
            )
        )
    return normalized


def _materialize_records(records: Any) -> list[Any]:
    if isinstance(records, (str, bytes, bytearray, Mapping)):
        raise ValueError("records must be a sequence of mappings")
    try:
        return list(records)
    except TypeError as exc:
        raise ValueError("records must be a sequence of mappings") from exc


def _normalize_records(records: Any) -> list[_NormalizedRecord]:
    normalized: list[_NormalizedRecord] = []
    seen: dict[str, _NormalizedRecord] = {}
    for index, raw_record in enumerate(_materialize_records(records)):
        for record in _normalize_record(raw_record, index):
            previous = seen.get(record.source_id)
            if previous is not None:
                if previous != record:
                    raise MemoryConflictError(
                        f"source_id {record.source_id!r} has conflicting content"
                    )
                continue
            seen[record.source_id] = record
            normalized.append(record)
    return normalized


def _normalize_revoked(revoked_source_ids: Any) -> set[str]:
    if revoked_source_ids is None:
        values: Iterable[Any] = ()
    elif isinstance(revoked_source_ids, str):
        values = (revoked_source_ids,)
    else:
        try:
            values = list(revoked_source_ids)
        except TypeError as exc:
            raise ValueError("revoked_source_ids must be an iterable of strings") from exc
    result: set[str] = set()
    for value in values:
        result.add(_require_source_id(value, "revoked_source_ids[]"))
    return result


def _suggestion_key(text: str) -> str:
    return " ".join(text.split()).casefold()


def _suggestion_text(record: _NormalizedRecord) -> str:
    if record.suggestion_text is not None:
        return record.suggestion_text
    return f"建议保持：{record.preference}"


def _revoke_impact(
    record: _NormalizedRecord,
    *,
    status: str,
    groups: Mapping[str, Sequence[_NormalizedRecord]],
    canonical_texts: Mapping[str, str],
    source_group_keys: Mapping[str, Sequence[str]],
    revoked: set[str],
) -> str:
    keys = source_group_keys.get(record.source_id, ())
    if not keys:
        if not record.has_evidence:
            if status == "revoked":
                return "已撤回；无证据记录，不改变建议"
            return "无证据记录，撤回后不改变建议"
        if status == "revoked":
            return "已撤回；无建议依赖此来源"
        return "撤回后不改变建议"

    parts: list[str] = []
    for key in keys:
        text = canonical_texts[key]
        active_ids = sorted(
            {
                contributor.source_id
                for contributor in groups[key]
                if contributor.source_id not in revoked
            }
        )
        if status == "revoked":
            if active_ids:
                parts.append(
                    f"已撤回；建议仍保留：{text}（由 {', '.join(active_ids)} 支撑）"
                )
            else:
                parts.append(f"已撤回；建议已移除：{text}")
            continue
        remaining = [source_id for source_id in active_ids if source_id != record.source_id]
        if remaining:
            parts.append(
                f"撤回后将保留建议：{text}（仍由 {', '.join(remaining)} 支撑）"
            )
        else:
            parts.append(f"撤回后将移除建议：{text}")
    return "；".join(parts)


def _build_view(
    records: Sequence[_NormalizedRecord],
    revoked: set[str],
) -> dict[str, Any]:
    groups: dict[str, list[_NormalizedRecord]] = {}
    group_order: list[str] = []
    for record in records:
        if not record.has_evidence:
            continue
        key = _suggestion_key(_suggestion_text(record))
        if key not in groups:
            groups[key] = []
            group_order.append(key)
        groups[key].append(record)

    canonical_texts = {
        key: _suggestion_text(groups[key][0])
        for key in group_order
    }
    suggestions: list[dict[str, Any]] = []
    for key in group_order:
        based_on = sorted(
            {
                record.source_id
                for record in groups[key]
                if record.source_id not in revoked
            }
        )
        if not based_on:
            continue
        suggestions.append({"text": canonical_texts[key], "based_on": based_on})

    source_group_keys: dict[str, list[str]] = {}
    for key in group_order:
        for record in groups[key]:
            source_group_keys.setdefault(record.source_id, []).append(key)

    items: list[dict[str, Any]] = []
    for record in records:
        status = "revoked" if record.source_id in revoked else "active"
        items.append(
            {
                "source_id": record.source_id,
                "preference": record.preference,
                "source": record.source,
                "applies_because": record.applies_because,
                "revoke_impact": _revoke_impact(
                    record,
                    status=status,
                    groups=groups,
                    canonical_texts=canonical_texts,
                    source_group_keys=source_group_keys,
                    revoked=revoked,
                ),
                "status": status,
            }
        )

    return {
        "items": items,
        "suggestions": suggestions,
        "revoked_source_ids": sorted(revoked),
    }


def build_memory_view(
    records: Iterable[Any],
    *,
    revoked_source_ids: Iterable[str] = (),
) -> dict[str, Any]:
    """Build a deterministic, JSON-ready memory view from synthetic records."""

    normalized = _normalize_records(records)
    revoked = _normalize_revoked(revoked_source_ids)
    return _build_view(normalized, revoked)


def revoke_source(
    records: Iterable[Any],
    source_id: str,
    *,
    revoked_source_ids: Iterable[str] = (),
) -> dict[str, Any]:
    """Return a new revoked set and recomputed view without mutating inputs."""

    normalized = _normalize_records(records)
    revoked = _normalize_revoked(revoked_source_ids)
    known_ids = {record.source_id for record in normalized}

    if not isinstance(source_id, str) or not source_id.strip():
        return {
            "ok": False,
            "reasons": ["source_id 必须是非空字符串"],
            "revoked_source_ids": sorted(revoked),
            "view": _build_view(normalized, revoked),
        }

    normalized_source_id = source_id.strip()
    if normalized_source_id not in known_ids and normalized_source_id not in revoked:
        return {
            "ok": False,
            "reasons": [f"未知来源 source_id：{normalized_source_id}"],
            "revoked_source_ids": sorted(revoked),
            "view": _build_view(normalized, revoked),
        }

    new_revoked = set(revoked)
    new_revoked.add(normalized_source_id)
    return {
        "ok": True,
        "reasons": [],
        "revoked_source_ids": sorted(new_revoked),
        "view": _build_view(normalized, new_revoked),
    }


__all__ = ["NO_EVIDENCE", "build_memory_view", "revoke_source"]
