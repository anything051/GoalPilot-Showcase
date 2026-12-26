"""Local-app adapter for the frozen layered memory layered memory interface.

This module never changes the frozen memory store.  It seeds a clearly
synthetic L0/L1/L2 example, renders the effective basis for the current draft
and owner, and delegates disabled-memory behaviour to
``LayeredMemoryStore.recall(..., memory_enabled=False)`` so no history is read.
"""

from __future__ import annotations

import copy
import re
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from goalpilot.memory_layers import LayeredMemoryStore, MemoryLayerError

from .unified_plan import UNIFIED_DEFAULT_OWNER


APP_TZ = ZoneInfo("Asia/Shanghai")
MEMORY_DISABLED_NOTE = "记忆已关闭：未读取 L0/L1/L2 历史；仅保留当前硬约束与草案排程。"
MEMORY_EMPTY_NOTE = "当前用户尚无合成分层记忆记录；未读取其他用户的数据。"
MEMORY_SOURCE_NOTE = "分层记忆来自本地 LayeredMemoryStore 的离线合成记录，不代表真实用户历史。"

_OWNER_SAFE = re.compile(r"[^A-Za-z0-9_-]+")


def normalize_owner_id(owner_id: Any) -> str:
    """Return a synthetic owner ID accepted by the negotiation package."""

    raw = str(owner_id or "").strip()
    if not raw:
        raw = UNIFIED_DEFAULT_OWNER
    raw = _OWNER_SAFE.sub("_", raw)
    if not raw.startswith("synthetic"):
        raw = "synthetic-" + raw
    raw = raw[:64]
    if raw == "synthetic":
        raw = UNIFIED_DEFAULT_OWNER
    return raw


def _parse_as_of(as_of: datetime | str | None) -> datetime:
    if isinstance(as_of, datetime):
        parsed = as_of
    elif isinstance(as_of, str) and as_of.strip():
        parsed = datetime.fromisoformat(as_of.strip().replace("Z", "+00:00"))
    else:
        parsed = datetime.now(APP_TZ)
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        parsed = parsed.replace(tzinfo=APP_TZ)
    return parsed.astimezone(APP_TZ)


def _iso_utc(value: datetime) -> str:
    return value.astimezone(ZoneInfo("UTC")).isoformat(timespec="seconds")


def seed_unified_memory(
    store: LayeredMemoryStore,
    owner: str,
    as_of: datetime | str | None = None,
) -> dict[str, Any]:
    """Seed deterministic synthetic L0/L1/L2 data once per owner.

    The function is idempotent: a non-zero memory version is left untouched.
    """

    normalized_owner = normalize_owner_id(owner)
    cutoff = _parse_as_of(as_of)
    if store.current_version(normalized_owner) > 0:
        return {
            "seeded": False,
            "owner_id": normalized_owner,
            "memory_version": store.current_version(normalized_owner),
        }

    active_dates = [
        cutoff - timedelta(days=20),
        cutoff - timedelta(days=13),
        cutoff - timedelta(days=6),
    ]
    for index, occurred in enumerate(active_dates, start=1):
        event_id = f"demo-event-{index}"
        source_id = f"demo-source-{index}"
        occurred_at = occurred.replace(hour=9, minute=0, second=0, microsecond=0)
        store.import_source(
            normalized_owner,
            event_id=event_id,
            source_id=source_id,
            observed_at=occurred_at,
            metadata={"synthetic": True, "fixture": "demo-unified-memory"},
        )
        store.record_choice(
            normalized_owner,
            event_id=event_id,
            source_id=source_id,
            occurred_at=occurred_at,
            claim_key="preferred_slot",
            value="morning",
            scope="goal",
            reason="用户连续三次在上午优先安排深度任务",
            actor="user",
            confirmed=True,
            forced=False,
        )

    forced_at = (cutoff - timedelta(days=3)).replace(hour=9, minute=0, second=0, microsecond=0)
    store.import_source(
        normalized_owner,
        event_id="demo-event-4",
        source_id="demo-source-4",
        observed_at=forced_at,
        metadata={"synthetic": True, "fixture": "demo-unified-memory", "forced": True},
    )
    store.record_choice(
        normalized_owner,
        event_id="demo-event-4",
        source_id="demo-source-4",
        occurred_at=forced_at,
        claim_key="preferred_slot",
        value="afternoon",
        scope="goal",
        reason="唯一可选时段，不升级为长期偏好",
        actor="system",
        confirmed=True,
        forced=True,
    )

    l0_created = cutoff - timedelta(hours=1)
    l0_expires = cutoff + timedelta(days=7)
    store.import_source(
        normalized_owner,
        event_id="demo-l0-import",
        source_id="demo-source-l0",
        observed_at=cutoff,
        metadata={"synthetic": True, "fixture": "demo-unified-memory-l0"},
    )
    store.remember_temporary(
        normalized_owner,
        fact_id="demo-l0-fact-1",
        claim_key="preferred_slot",
        value="morning",
        session_id="demo-session-2026-12-26",
        created_at=l0_created,
        expires_at=l0_expires,
        scope="goal",
        source_id="demo-source-l0",
        reason="当前会话临时偏好：上午先做深度任务",
    )
    return {
        "seeded": True,
        "owner_id": normalized_owner,
        "memory_version": store.current_version(normalized_owner),
    }


def _event_to_layer_item(event: Any) -> dict[str, Any]:
    return {
        "event_id": event.event_id,
        "source_id": event.source_id,
        "claim_key": event.claim_key,
        "value": event.value,
        "scope": event.scope,
        "occurred_at": _iso_utc(event.occurred_at),
        "confirmed": event.confirmed,
        "classification": event.classification,
        "forced": event.forced,
        "retracted": event.retracted,
        "status": "retracted" if event.retracted else "active",
        "status_label": "已撤回" if event.retracted else "有效",
        "reason": event.reason,
    }


def build_disabled_unified_memory_view(
    owner: str,
    as_of: datetime | str | None,
    *,
    memory_version: int = 0,
    hard_constraints: Sequence[Any] = (),
    revoked_source_ids: Sequence[str] = (),
    draft_context: Mapping[str, Any] | None = None,
    note: str = MEMORY_DISABLED_NOTE,
) -> dict[str, Any]:
    """Return a no-store view for disabled memory without touching history."""

    normalized_owner = normalize_owner_id(owner)
    cutoff = _parse_as_of(as_of)
    constraints = [copy.deepcopy(item) for item in hard_constraints]
    return {
        "enabled": False,
        "owner_id": normalized_owner,
        "as_of": _iso_utc(cutoff),
        "memory_version": int(memory_version),
        "effective_source_ids": [],
        "hard_constraints": constraints,
        "revoked_source_ids": sorted({str(item) for item in revoked_source_ids if item}),
        "draft_context": copy.deepcopy(dict(draft_context or {"scope": "current_draft"})),
        "synthetic": True,
        "source": "LayeredMemoryStore",
        "source_note": MEMORY_SOURCE_NOTE,
        "history_read": False,
        "preferences": [],
        "layers": {"L0": [], "L1": [], "L2": []},
        "layer_counts": {"L0": 0, "L1": 0, "L2": 0},
        "expanded_layers": [],
        "note": note,
    }


def build_unified_memory_view(
    store: LayeredMemoryStore,
    owner: str,
    as_of: datetime | str | None,
    *,
    enabled: bool,
    hard_constraints: Sequence[Any] = (),
    revoked_source_ids: Sequence[str] = (),
    history_probe: Callable[[str, str], None] | None = None,
    draft_context: Mapping[str, Any] | None = None,
    expand_layers: bool = True,
) -> dict[str, Any]:
    """Render the effective memory basis for the current draft and owner."""

    normalized_owner = normalize_owner_id(owner)
    cutoff = _parse_as_of(as_of)
    constraints = [copy.deepcopy(item) for item in hard_constraints]
    recall_result = store.recall(
        normalized_owner,
        cutoff,
        bool(enabled),
        hard_constraints=constraints,
        history_probe=history_probe,
    )
    base = {
        "enabled": bool(enabled),
        "owner_id": normalized_owner,
        "as_of": _iso_utc(recall_result.as_of),
        "memory_version": recall_result.memory_version,
        "effective_source_ids": list(recall_result.effective_source_ids),
        "hard_constraints": constraints,
        "revoked_source_ids": sorted({str(item) for item in revoked_source_ids if item}),
        "draft_context": copy.deepcopy(dict(draft_context or {"scope": "current_draft"})),
        "synthetic": True,
        "source": "LayeredMemoryStore",
        "source_note": MEMORY_SOURCE_NOTE,
        "history_read": bool(enabled),
    }
    if not enabled:
        return {
            **base,
            "preferences": [],
            "layers": {"L0": [], "L1": [], "L2": []},
            "layer_counts": {"L0": 0, "L1": 0, "L2": 0},
            "expanded_layers": [],
            "note": MEMORY_DISABLED_NOTE,
        }

    events = store.l1_events(normalized_owner, include_retracted=True)
    derived = store.l2_preferences(normalized_owner)
    source_by_event = {event.event_id: event.source_id for event in events}

    l0_items: list[dict[str, Any]] = []
    preferences: list[dict[str, Any]] = []
    for recalled in recall_result.preferences:
        item = recalled.to_dict()
        item["applies_to"] = copy.deepcopy(dict(draft_context or {"scope": "current_draft"}))
        item["effective_for_draft"] = True
        item["layer_label"] = "L0 当前会话临时事实" if recalled.layer == "L0" else "L2 跨次偏好聚合"
        preferences.append(item)
        if recalled.layer == "L0":
            chain = recalled.source_chain
            l0_items.append(
                {
                    "preference_id": recalled.preference_id,
                    "fact_id": chain.get("fact_id"),
                    "claim_key": recalled.claim_key,
                    "value": recalled.value,
                    "scope": recalled.scope,
                    "session_id": chain.get("session_id"),
                    "source_id": chain.get("source_id"),
                    "reason": chain.get("reason"),
                    "created_at": chain.get("created_at"),
                    "expires_at": chain.get("expires_at"),
                    "status": "active",
                    "status_label": "当前会话有效",
                }
            )

    l1_items = [_event_to_layer_item(event) for event in events]
    l2_items: list[dict[str, Any]] = []
    for preference in derived:
        l2_items.append(
            {
                "preference_id": preference.preference_id,
                "claim_key": preference.claim_key,
                "value": preference.value,
                "scope": preference.scope,
                "support_count": preference.support_count,
                "opposing_count": preference.opposing_count,
                "ratio": preference.ratio,
                "distinct_dates": preference.distinct_dates,
                "policy_version": preference.policy_version,
                "valid_from": _iso_utc(preference.valid_from),
                "valid_to": _iso_utc(preference.valid_to),
                "source_event_ids": list(preference.source_event_ids),
                "source_ids": sorted(
                    {source_by_event[event_id] for event_id in preference.source_event_ids if event_id in source_by_event}
                ),
                "opposing_event_ids": list(preference.opposing_event_ids),
                "decisions": [dict(item) for item in preference.decisions],
                "status": "active" if preference.is_active(cutoff) else "inactive",
                "status_label": "有效" if preference.is_active(cutoff) else "已过期",
            }
        )

    retracted_sources = sorted({event.source_id for event in events if event.retracted})
    revoked = sorted(set(base["revoked_source_ids"]) | set(retracted_sources))
    layer_counts = {"L0": len(l0_items), "L1": len(l1_items), "L2": len(l2_items)}
    layers = (
        {"L0": l0_items, "L1": l1_items, "L2": l2_items}
        if expand_layers
        else {"L0": [], "L1": [], "L2": []}
    )
    note = MEMORY_EMPTY_NOTE if not preferences and not l1_items else ""
    return {
        **base,
        "revoked_source_ids": revoked,
        "preferences": preferences,
        "layers": layers,
        "layer_counts": layer_counts,
        "expanded_layers": ["L0", "L1", "L2"] if expand_layers else [],
        "note": note,
    }


def memory_owner_has_data(store: LayeredMemoryStore, owner: str) -> bool:
    """Return whether the owner has any stored layered memory version."""

    try:
        return store.current_version(normalize_owner_id(owner)) > 0
    except MemoryLayerError:
        return False


__all__ = [
    "MEMORY_DISABLED_NOTE",
    "MEMORY_EMPTY_NOTE",
    "MEMORY_SOURCE_NOTE",
    "build_disabled_unified_memory_view",
    "build_unified_memory_view",
    "memory_owner_has_data",
    "normalize_owner_id",
    "seed_unified_memory",
]
