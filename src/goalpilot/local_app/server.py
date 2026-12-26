"""Loopback-only HTTP server for the GoalPilot local workspace."""

from __future__ import annotations

import argparse
import copy
import json
import sys
import threading
import uuid
from collections.abc import Callable, Mapping
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from goalpilot.memory_layers import LayeredMemoryStore, MemoryLayerError
from goalpilot.memory import CrossOwnerError
from goalpilot.negotiation import NegotiationLimits

from .memory_view import build_memory_view, revoke_source
from .product_views import build_coach_view, build_goals_view
from .planner import (
    build_plan,
    gap_sample_input,
    plan_replan,
    sample_input,
    state_revision,
)
from .proposal import (
    PROPOSAL_STATUS_CONFIRMED,
    PROPOSAL_STATUS_DRAFT,
    PROPOSAL_STATUS_REJECTED,
    invalidate_proposal,
    make_proposal,
)
from .store import LocalStateStore, StateError, StateFileError
from .templates import render_local_page
from .unified_memory import (
    build_disabled_unified_memory_view,
    build_unified_memory_view,
    normalize_owner_id,
    seed_unified_memory as seed_unified_memory_records,
)
from .unified_negotiation import (
    DeterministicNegotiationModel,
    run_unified_negotiation,
)
from .unified_plan import (
    UNIFIED_DEFAULT_OWNER,
    UNIFIED_EMPTY_MESSAGE,
    UNIFIED_SOURCE_DRAFT,
    UNIFIED_SOURCE_EMPTY,
    UNIFIED_SOURCE_EXAMPLE,
    UNIFIED_STATUS_CONFLICT,
    UNIFIED_STATUS_DRAFT,
    UnifiedPlanError,
    apply_unified_patch,
    build_unified_schedule,
    confirm_unified_proposal,
    diff_unified_blocks,
    four_week_gap_sample,
    four_week_sample,
    invalidate_unified_proposal,
    make_unified_proposal,
    normalize_unified_draft,
    reject_unified_proposal,
    unified_demo_script,
    unified_recovery_actions,
)
from .unified_state import (
    UNIFIED_STATE_FILE_NAME,
    UnifiedStateStore,
    default_unified_state,
)


LOOPBACK_HOST = "127.0.0.1"
DEFAULT_PORT = 8791
MAX_REQUEST_BYTES = 1_000_000
STATE_SCHEMA_VERSION = 1
DRAFT_SOURCE_EXAMPLE = "example"
DRAFT_SOURCE_LOCAL = "local"
DRAFT_SOURCES = frozenset((DRAFT_SOURCE_EXAMPLE, DRAFT_SOURCE_LOCAL))
REPLAN_OPTION_ID = "replan"

SYNTHETIC_MEMORY_RECORDS = (
    {
        "source_id": "mem-s1",
        "preference": "上午写代码",
        "source": "合成对话",
        "applies_because": "用户说上午更专注",
        "kind": "preference",
    },
    {
        "source_id": "mem-s2",
        "preference": "上午写代码",
        "source": "合成周复盘",
        "applies_because": "连续三次主动选择上午",
        "kind": "preference",
    },
    {
        "source_id": "mem-s3",
        "preference": "晚上运动",
        "source": "合成对话",
        "applies_because": "用户明确要求晚间运动",
        "kind": "preference",
    },
)

UNIFIED_SOURCE_SAVED = "saved"
UNIFIED_SOURCE_LABELS = {
    UNIFIED_SOURCE_EMPTY: "空状态",
    UNIFIED_SOURCE_EXAMPLE: "合成示例预览（只读）",
    UNIFIED_SOURCE_DRAFT: "本地可编辑草案（未确认）",
    UNIFIED_SOURCE_SAVED: "已确认四周计划",
}
UNIFIED_BOUNDARIES = {
    "synthetic_example": "四周作品集为离线合成示例，排程分钟不代表真实完成。",
    "rule_path": "常规重排走冻结规则路径，不调用三角色模型。",
    "negotiation": "需要取舍时运行冻结三角色协商；本地使用离线确定性脚本模型，不联网、不读取凭据。",
    "legacy_replay": "展示版只提供合成数据与离线协商。",
}


class AppError(Exception):
    """Error that maps to a structured JSON response."""

    def __init__(self, status_code: int, code: str, message: str, next_step: str = "") -> None:
        self.status_code = status_code
        self.code = code
        self.message = message
        self.next_step = next_step
        super().__init__(message)

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "code": self.code,
            "message": self.message,
        }
        if self.next_step:
            payload["next_step"] = self.next_step
        return payload


def _utc_now_iso() -> str:
    return (
        datetime.now(timezone.utc)
        .isoformat(timespec="seconds")
        .replace("+00:00", "Z")
    )


def _coerce_negotiation_limits(value: Any) -> NegotiationLimits | None:
    if value is None:
        return None
    if isinstance(value, NegotiationLimits):
        return value
    if not isinstance(value, Mapping):
        raise AppError(
            400,
            "invalid_budget",
            "运行预算必须是 JSON 对象。",
            "提供 max_tokens、elapsed_seconds、max_model_calls。",
        )
    allowed = {"max_tokens", "elapsed_seconds", "max_model_calls"}
    unknown = sorted(set(value) - allowed)
    if unknown:
        raise AppError(
            400,
            "invalid_budget",
            "运行预算包含不支持字段：" + "、".join(unknown),
            "只使用 max_tokens、elapsed_seconds、max_model_calls。",
        )
    try:
        return NegotiationLimits(
            max_tokens=value.get("max_tokens", 12000),
            elapsed_seconds=value.get("elapsed_seconds", 60.0),
            max_model_calls=value.get("max_model_calls", 6),
        )
    except ValueError as exc:
        raise AppError(
            400,
            "invalid_budget",
            "运行预算参数无效。",
            str(exc),
        ) from exc


def _unified_mode_view(
    source: str,
    last_replan: Any,
    proposal: Any,
    *,
    memory_enabled: bool,
) -> dict[str, Any]:
    """Describe the actually selected offline mode without implying a real model."""

    negotiation = last_replan if isinstance(last_replan, Mapping) else None
    if negotiation is None and isinstance(proposal, Mapping):
        candidate = proposal.get("negotiation")
        negotiation = candidate if isinstance(candidate, Mapping) else None
    mode = str(negotiation.get("mode") or "") if negotiation else ""
    try:
        model_calls = int(negotiation.get("model_calls") or 0) if negotiation else 0
    except (TypeError, ValueError):
        model_calls = 0
    role_sequence = (
        [str(role) for role in (negotiation.get("role_sequence") or [])]
        if negotiation
        else []
    )
    if mode == "rule_path":
        execution = "rule_path"
        execution_label = "规则路径"
    elif mode == "negotiation" or role_sequence:
        execution = "offline_negotiation"
        execution_label = "离线三角色协商"
    else:
        execution = "idle"
        execution_label = "尚未重排"
    if model_calls > 0:
        model_label = f"离线脚本调用 {model_calls} 次（非真实模型）"
    else:
        model_label = "模型调用 0 次（非真实模型）"
    data_label = "未加载" if source == UNIFIED_SOURCE_EMPTY else "离线合成数据"
    memory_label = "分层记忆开启" if memory_enabled else "分层记忆关闭（未读历史）"
    return {
        "data": "empty" if source == UNIFIED_SOURCE_EMPTY else "offline_synthetic",
        "data_label": data_label,
        "execution": execution,
        "execution_label": execution_label,
        "model_calls": model_calls,
        "model_label": model_label,
        "model_provider": "offline_stub" if model_calls else "none",
        "role_sequence": role_sequence,
        "real_model": False,
        "memory_enabled": bool(memory_enabled),
        "memory_label": memory_label,
        "label": f"{data_label} · {execution_label} · {model_label}",
    }


class LocalApp:
    """In-memory draft state plus repository-isolated persisted plan state."""

    def __init__(
        self,
        store: LocalStateStore,
        *,
        now: Callable[[], str] | None = None,
    ) -> None:
        self.store = store
        self._now = now or _utc_now_iso
        self._lock = threading.RLock()
        self._saved: dict[str, Any] | None = None
        self._draft: dict[str, Any] | None = None
        self._draft_source: str | None = None
        self._draft_rejected = False
        self._last_error: dict[str, Any] | None = None
        self._state_warning: str | None = None
        self._proposal: dict[str, Any] | None = None
        self._replan_result: dict[str, Any] | None = None
        self._last_replan_failure: dict[str, Any] | None = None
        self._locked_block_ids: list[str] = []
        self._memory_revoked_source_ids: list[str] = []
        self._unified_memory_store: LayeredMemoryStore | None = None
        self._unified_state_store = UnifiedStateStore(
            self.store.path.parent / UNIFIED_STATE_FILE_NAME,
            repo_root=self.store.repo_root,
        )
        self._unified: dict[str, Any] = default_unified_state()

        try:
            self._saved = self.store.load()
        except StateFileError as exc:
            self._state_warning = str(exc)
            self._saved = None

        if self._saved is not None:
            proposal = self._saved.get("proposal")
            if isinstance(proposal, Mapping):
                self._proposal = copy.deepcopy(dict(proposal))
                replan = proposal.get("replan")
                if isinstance(replan, Mapping):
                    self._replan_result = copy.deepcopy(dict(replan))
            locked = self._saved.get("locked_block_ids")
            if isinstance(locked, list):
                self._locked_block_ids = [
                    item for item in locked if isinstance(item, str) and item
                ]
            revoked = self._saved.get("memory_revoked_source_ids")
            if isinstance(revoked, list):
                self._memory_revoked_source_ids = [
                    item for item in revoked if isinstance(item, str) and item
                ]

        try:
            loaded_unified = self._unified_state_store.load()
        except StateFileError as exc:
            self._state_warning = str(exc)
            loaded_unified = None
        if loaded_unified is not None:
            merged = default_unified_state()
            merged.update(loaded_unified)
            self._unified = merged

        if self._saved is None:
            self._draft = build_plan(sample_input())
            self._draft_source = DRAFT_SOURCE_EXAMPLE
            self._draft_rejected = False

    def _current_revision(self) -> str:
        return state_revision(self._saved) if self._saved is not None else "rev-empty"

    def _refresh_from_store(self) -> None:
        try:
            state = self.store.load()
        except StateFileError as exc:
            raise AppError(
                500,
                "state_read_failed",
                "无法读取本地状态文件。",
                str(exc),
            ) from exc
        if state is None:
            return
        self._saved = state
        proposal = state.get("proposal")
        self._proposal = (
            copy.deepcopy(dict(proposal)) if isinstance(proposal, Mapping) else None
        )
        replan = proposal.get("replan") if isinstance(proposal, Mapping) else None
        self._replan_result = copy.deepcopy(dict(replan)) if isinstance(replan, Mapping) else None
        locked = state.get("locked_block_ids")
        self._locked_block_ids = (
            [item for item in locked if isinstance(item, str) and item]
            if isinstance(locked, list)
            else []
        )
        revoked = state.get("memory_revoked_source_ids")
        self._memory_revoked_source_ids = (
            [item for item in revoked if isinstance(item, str) and item]
            if isinstance(revoked, list)
            else []
        )

    def memory_view(self) -> dict[str, Any]:
        return build_memory_view(
            SYNTHETIC_MEMORY_RECORDS,
            revoked_source_ids=self._memory_revoked_source_ids,
        )

    def _proposal_conflict_response(
        self,
        result: Mapping[str, Any],
        *,
        action: str,
    ) -> dict[str, Any]:
        reasons = [
            str(reason)
            for reason in (result.get("reasons") or ["proposal_conflict"])
        ]
        message = (
            "确认已过期或与当前版本冲突，未修改本地状态。"
            if action == "confirm"
            else "拒绝请求与当前提案状态冲突，未修改本地状态。"
        )
        return {
            "ok": False,
            "status": "conflict",
            "action": action,
            "reasons": reasons,
            "proposal": copy.deepcopy(result.get("proposal")),
            "error": {
                "code": "proposal_conflict",
                "message": message,
                "next_step": "请刷新当前提案与版本后重试。",
                "reasons": reasons,
            },
        }

    def _persist_saved_extras(
        self,
        *,
        invalidate_draft_reason: str | None = None,
        **updates: Any,
    ) -> None:
        if self._saved is None:
            return
        try:
            state = self.store.load()
        except StateFileError as exc:
            raise AppError(
                500,
                "state_read_failed",
                "无法读取本地状态文件。",
                str(exc),
            ) from exc
        if state is None:
            state = copy.deepcopy(self._saved)
        updated = copy.deepcopy(dict(state))
        for key, value in updates.items():
            updated[key] = copy.deepcopy(value)
        if invalidate_draft_reason:
            current = updated.get("proposal")
            if (
                isinstance(current, Mapping)
                and current.get("status") == PROPOSAL_STATUS_DRAFT
            ):
                invalidated = invalidate_proposal(
                    current, reason=invalidate_draft_reason
                )["proposal"]
                history = updated.get("proposals")
                history = dict(history) if isinstance(history, Mapping) else {}
                history[invalidated["proposal_id"]] = invalidated
                updated["proposal"] = invalidated
                updated["proposals"] = history
                self._proposal = copy.deepcopy(invalidated)
        try:
            self.store.save(updated)
        except StateFileError as exc:
            raise AppError(
                500,
                "state_write_failed",
                "无法写入本地状态文件。",
                str(exc),
            ) from exc
        self._saved = updated

    def _invalidate_current_draft_proposal(self, reason: str) -> None:
        if self._saved is None:
            return
        try:
            state = self.store.load()
        except StateFileError as exc:
            raise AppError(
                500,
                "state_read_failed",
                "无法读取本地状态文件。",
                str(exc),
            ) from exc
        if state is None:
            return
        current = state.get("proposal")
        if not isinstance(current, Mapping) or current.get("status") != PROPOSAL_STATUS_DRAFT:
            return
        invalidated = invalidate_proposal(current, reason=reason)["proposal"]
        updated = copy.deepcopy(dict(state))
        history = updated.get("proposals")
        history = dict(history) if isinstance(history, Mapping) else {}
        history[invalidated["proposal_id"]] = invalidated
        updated["proposal"] = invalidated
        updated["proposals"] = history
        try:
            self.store.save(updated)
        except StateFileError as exc:
            raise AppError(
                500,
                "state_write_failed",
                "无法写入本地状态文件。",
                str(exc),
            ) from exc
        self._saved = updated
        self._proposal = copy.deepcopy(invalidated)

    def _selected_saved_option(self) -> Mapping[str, Any] | None:
        if self._saved is None:
            return None
        plan = self._saved.get("plan")
        if not isinstance(plan, Mapping):
            return None
        options = plan.get("options")
        if not isinstance(options, list):
            return None
        selected = self._saved.get("selected_option_id")
        for option in options:
            if isinstance(option, Mapping) and option.get("option_id") == selected:
                return option
        return None

    def _save_plan_preserving_proposals(self, saved: Mapping[str, Any]) -> dict[str, Any]:
        try:
            existing = self.store.load()
        except StateFileError as exc:
            raise AppError(
                500,
                "state_read_failed",
                "无法读取本地状态文件。",
                str(exc),
            ) from exc
        if existing is None:
            final = copy.deepcopy(dict(saved))
            if self._memory_revoked_source_ids:
                final["memory_revoked_source_ids"] = list(
                    self._memory_revoked_source_ids
                )
        else:
            final = copy.deepcopy(dict(existing))
            current = final.get("proposal")
            if isinstance(current, Mapping) and current.get("status") in (
                PROPOSAL_STATUS_DRAFT,
                PROPOSAL_STATUS_CONFIRMED,
            ):
                reason = (
                    "input_changed"
                    if current.get("input_snapshot") != saved.get("input")
                    else "superseded_by_new_proposal"
                )
                invalidated = invalidate_proposal(current, reason=reason)["proposal"]
                history = final.get("proposals")
                history = dict(history) if isinstance(history, Mapping) else {}
                history[invalidated["proposal_id"]] = invalidated
                final["proposals"] = history
                final["proposal"] = invalidated
            final["schema_version"] = STATE_SCHEMA_VERSION
            final["saved_at"] = saved["saved_at"]
            final["input"] = copy.deepcopy(saved["input"])
            final["plan"] = copy.deepcopy(saved["plan"])
            final["selected_option_id"] = saved["selected_option_id"]
            final.pop("locked_block_ids", None)
            if self._memory_revoked_source_ids:
                final["memory_revoked_source_ids"] = list(
                    self._memory_revoked_source_ids
                )
            else:
                final.pop("memory_revoked_source_ids", None)
        try:
            self.store.save(final)
        except StateFileError as exc:
            raise AppError(
                500,
                "state_write_failed",
                "无法写入本地状态文件。",
                str(exc),
            ) from exc
        return final

    # ------------------------------------------------------------------
    # four-week unified four-week workspace
    # ------------------------------------------------------------------

    def _unified_owner(self) -> str:
        return normalize_owner_id(self._unified.get("owner_id"))

    def _unified_revoked_source_ids(self, owner: str | None = None) -> list[str]:
        target = normalize_owner_id(owner or self._unified_owner())
        revoked = self._unified.get("revoked_source_ids_by_owner")
        if not isinstance(revoked, Mapping):
            return []
        values = revoked.get(target)
        if not isinstance(values, list):
            return []
        return sorted({str(item) for item in values if isinstance(item, str) and item})

    def _unified_memory_dir(self) -> Path:
        return self.store.path.parent / "layered-memory"

    def _unified_get_memory_store(self) -> LayeredMemoryStore:
        if self._unified_memory_store is None:
            self._unified_memory_store = LayeredMemoryStore(
                self._unified_memory_dir()
            )
        return self._unified_memory_store

    def _unified_memory_version(self) -> int:
        owner = self._unified_owner()
        if self._unified_memory_store is None and not self._unified_memory_dir().exists():
            return 0
        return self._unified_get_memory_store().current_version(owner)

    def _unified_memory_context(
        self,
        draft: Mapping[str, Any] | None,
        schedule: Mapping[str, Any] | None,
    ) -> dict[str, Any]:
        if draft is None or schedule is None:
            return {"scope": "no_draft"}
        return {
            "scope": "current_draft",
            "draft_id": draft.get("draft_id"),
            "goal_id": (draft.get("goal") or {}).get("goal_id"),
            "revision": schedule.get("revision"),
            "source": self._unified.get("source"),
        }

    def _unified_hard_constraints(
        self,
        schedule: Mapping[str, Any] | None,
    ) -> list[str]:
        if not isinstance(schedule, Mapping):
            return []
        constraints = [
            str(item)
            for item in schedule.get("locked_block_ids", [])
            if isinstance(item, str) and item
        ]
        deadline = (schedule.get("goal") or {}).get("deadline")
        if isinstance(deadline, str) and deadline:
            constraints.append("deadline:" + deadline)
        return constraints

    def _unified_memory_view(
        self,
        draft: Mapping[str, Any] | None,
        schedule: Mapping[str, Any] | None,
    ) -> dict[str, Any]:
        owner = self._unified_owner()
        enabled = bool(self._unified.get("memory_enabled", True))
        revoked = self._unified_revoked_source_ids(owner)
        context = self._unified_memory_context(draft, schedule)
        constraints = self._unified_hard_constraints(schedule)
        if draft is None or schedule is None:
            view = build_disabled_unified_memory_view(
                owner,
                self._now(),
                memory_version=0,
                hard_constraints=constraints,
                revoked_source_ids=revoked,
                draft_context=context,
                note=UNIFIED_EMPTY_MESSAGE,
            )
            view["enabled"] = enabled
            view["note"] = UNIFIED_EMPTY_MESSAGE
            return view
        if not enabled:
            return build_disabled_unified_memory_view(
                owner,
                self._now(),
                memory_version=self._unified_memory_version(),
                hard_constraints=constraints,
                revoked_source_ids=revoked,
                draft_context=context,
            )
        store = self._unified_get_memory_store()
        return build_unified_memory_view(
            store,
            owner,
            self._now(),
            enabled=True,
            hard_constraints=constraints,
            revoked_source_ids=revoked,
            draft_context=context,
        )

    def _unified_build_schedule(
        self,
        draft: Mapping[str, Any],
        *,
        confirmed: bool = False,
    ) -> dict[str, Any]:
        locked_ids = [
            item
            for item in self._unified.get("locked_block_ids", [])
            if isinstance(item, str) and item
        ]
        locked_set = set(locked_ids)
        fixed_blocks = [
            copy.deepcopy(dict(block))
            for block in self._unified.get("locked_blocks", [])
            if isinstance(block, Mapping)
            and str(block.get("block_id") or "") in locked_set
        ]
        saved = self._unified.get("saved")
        if (
            confirmed
            and isinstance(saved, Mapping)
            and saved.get("draft") == draft
            and isinstance(saved.get("blocks"), list)
        ):
            confirmed_blocks = copy.deepcopy(list(saved["blocks"]))
            return build_unified_schedule(
                draft,
                locked_block_ids=locked_ids,
                fixed_blocks=fixed_blocks,
                explicit_blocks=confirmed_blocks,
                confirmed_blocks=confirmed_blocks,
                execution_evidence=saved.get("execution_evidence") or (),
                confirmed_at=saved.get("confirmed_at"),
            )
        return build_unified_schedule(
            draft,
            locked_block_ids=locked_ids,
            fixed_blocks=fixed_blocks,
        )

    def _unified_save(self) -> None:
        self._unified["updated_at"] = _utc_now_iso()
        try:
            self._unified_state_store.save(self._unified)
        except StateFileError as exc:
            raise AppError(
                500,
                "unified_state_write_failed",
                "无法写入统一四周状态文件。",
                str(exc),
            ) from exc

    def _unified_invalidate_current_proposal(self, reason: str) -> bool:
        current = self._unified.get("proposal")
        if not isinstance(current, Mapping) or current.get("status") != UNIFIED_STATUS_DRAFT:
            return False
        invalidated = invalidate_unified_proposal(current, reason)
        history = dict(self._unified.get("proposals") or {})
        history[invalidated["proposal_id"]] = invalidated
        self._unified["proposals"] = history
        self._unified["proposal"] = invalidated
        return True

    def _unified_history(self) -> list[dict[str, Any]]:
        history = self._unified.get("proposals")
        if not isinstance(history, Mapping):
            return []
        items = [copy.deepcopy(dict(item)) for item in history.values() if isinstance(item, Mapping)]
        items.sort(key=lambda item: (str(item.get("created_at") or ""), str(item.get("proposal_id") or "")))
        return items[-20:]

    def _unified_empty_view(self) -> dict[str, Any]:
        memory = self._unified_memory_view(None, None)
        memory_enabled = bool(self._unified.get("memory_enabled", True))
        return {
            "ok": True,
            "has_draft": False,
            "source": UNIFIED_SOURCE_EMPTY,
            "source_label": UNIFIED_SOURCE_LABELS[UNIFIED_SOURCE_EMPTY],
            "read_only": True,
            "empty": True,
            "empty_message": UNIFIED_EMPTY_MESSAGE,
            "draft": None,
            "schedule": None,
            "memory": memory,
            "proposal": None,
            "proposal_history": self._unified_history(),
            "last_replan": copy.deepcopy(self._unified.get("last_replan")),
            "last_error": copy.deepcopy(self._unified.get("last_error")),
            "revision": "urev-empty",
            "locked_block_ids": [],
            "locked_blocks": [],
            "confirmed": False,
            "confirmed_at": None,
            "synthetic": True,
            "synthetic_note": UNIFIED_EMPTY_MESSAGE,
            "boundaries": copy.deepcopy(UNIFIED_BOUNDARIES),
            "mode": _unified_mode_view(
                UNIFIED_SOURCE_EMPTY,
                self._unified.get("last_replan"),
                self._unified.get("proposal"),
                memory_enabled=memory_enabled,
            ),
            "demo": unified_demo_script(),
        }

    def unified_view(self) -> dict[str, Any]:
        """Return the complete JSON-ready unified four-week workspace view."""

        with self._lock:
            source = str(self._unified.get("source") or UNIFIED_SOURCE_EMPTY)
            draft = self._unified.get("draft")
            if source == UNIFIED_SOURCE_EMPTY or not isinstance(draft, Mapping):
                return self._unified_empty_view()
            draft_copy = copy.deepcopy(dict(draft))
            if source == UNIFIED_SOURCE_EXAMPLE:
                draft_copy["read_only"] = True
            confirmed = source == UNIFIED_SOURCE_SAVED
            schedule = self._unified_build_schedule(draft_copy, confirmed=confirmed)
            memory = self._unified_memory_view(draft_copy, schedule)
            memory_enabled = bool(self._unified.get("memory_enabled", True))
            return {
                "ok": True,
                "has_draft": True,
                "source": source,
                "source_label": UNIFIED_SOURCE_LABELS.get(source, source),
                "read_only": source == UNIFIED_SOURCE_EXAMPLE,
                "empty": False,
                "empty_message": "",
                "draft": draft_copy,
                "schedule": schedule,
                "memory": memory,
                "proposal": copy.deepcopy(self._unified.get("proposal")),
                "proposal_history": self._unified_history(),
                "last_replan": copy.deepcopy(self._unified.get("last_replan")),
                "last_error": copy.deepcopy(self._unified.get("last_error")),
                "revision": schedule.get("revision"),
                "locked_block_ids": list(schedule.get("locked_block_ids") or []),
                "locked_blocks": copy.deepcopy(self._unified.get("locked_blocks") or []),
                "confirmed": bool(confirmed and schedule.get("is_confirmed")),
                "confirmed_at": schedule.get("confirmed_at"),
                "synthetic": True,
                "synthetic_note": schedule.get("source_note"),
                "boundaries": copy.deepcopy(UNIFIED_BOUNDARIES),
                "mode": _unified_mode_view(
                    source,
                    self._unified.get("last_replan"),
                    self._unified.get("proposal"),
                    memory_enabled=memory_enabled,
                ),
                "demo": unified_demo_script(),
            }

    def load_unified_example(self, variant: str = "feasible") -> dict[str, Any]:
        if variant not in ("feasible", "gap"):
            raise AppError(
                400,
                "invalid_unified_example",
                "不支持的四周示例类型。",
                "variant 只能是 feasible 或 gap。",
            )
        with self._lock:
            draft = four_week_gap_sample() if variant == "gap" else four_week_sample()
            self._unified_invalidate_current_proposal("input_changed")
            self._unified.update(
                {
                    "source": UNIFIED_SOURCE_EXAMPLE,
                    "draft": copy.deepcopy(draft),
                    "locked_block_ids": [],
                    "locked_blocks": [],
                    "last_replan": None,
                    "last_error": None,
                }
            )
            if self._unified.get("memory_enabled", True):
                store = self._unified_get_memory_store()
                seed_unified_memory_records(store, self._unified_owner(), self._now())
            self._unified_save()
            return {"ok": True, "unified": self.unified_view()}

    def copy_unified_example(self) -> dict[str, Any]:
        with self._lock:
            if self._unified.get("source") != UNIFIED_SOURCE_EXAMPLE:
                raise AppError(
                    409,
                    "not_unified_example",
                    "当前不是四周示例预览，无需复制。",
                    "请先加载四周合成示例。",
                )
            draft = copy.deepcopy(self._unified.get("draft"))
            if not isinstance(draft, Mapping):
                raise AppError(409, "no_unified_draft", "当前没有可复制的四周示例。")
            draft = copy.deepcopy(dict(draft))
            draft["read_only"] = False
            draft["draft_id"] = "demo-editable-draft-v1"
            try:
                draft = normalize_unified_draft(draft)
            except UnifiedPlanError as exc:
                raise AppError(
                    422,
                    "invalid_unified_draft",
                    "四周示例无法复制为可编辑草案。",
                    str(exc),
                ) from exc
            self._unified.update(
                {
                    "source": UNIFIED_SOURCE_DRAFT,
                    "draft": draft,
                    "last_error": None,
                }
            )
            self._unified_save()
            return {"ok": True, "draft": copy.deepcopy(draft), "unified": self.unified_view()}

    def reset_unified_demo(self) -> dict[str, Any]:
        """Reset the synthetic editable draft without changing durable memory tombstones."""

        with self._lock:
            draft = copy.deepcopy(four_week_sample())
            draft["read_only"] = False
            try:
                draft = normalize_unified_draft(draft)
            except UnifiedPlanError as exc:
                raise AppError(
                    500,
                    "invalid_unified_reset_fixture",
                    "四周合成草案初始态无效。",
                    str(exc),
                ) from exc
            self._unified.update(
                {
                    "source": UNIFIED_SOURCE_DRAFT,
                    "draft": draft,
                    "saved": None,
                    "locked_block_ids": [],
                    "locked_blocks": [],
                    "proposal": None,
                    "proposals": {},
                    "last_replan": None,
                    "last_error": None,
                    "memory_enabled": True,
                    "owner_id": UNIFIED_DEFAULT_OWNER,
                }
            )
            store = self._unified_get_memory_store()
            seed_unified_memory_records(store, self._unified_owner(), self._now())
            self._unified_save()
            return {
                "ok": True,
                "reset": True,
                "reset_note": unified_demo_script()["reset"]["expected"],
                "unified": self.unified_view(),
            }

    def update_unified_draft(
        self,
        patch: Any,
        *,
        base_revision: Any = None,
    ) -> dict[str, Any]:
        with self._lock:
            source = self._unified.get("source")
            draft = self._unified.get("draft")
            if source == UNIFIED_SOURCE_EMPTY or not isinstance(draft, Mapping):
                raise AppError(
                    409,
                    "no_unified_draft",
                    "当前没有可编辑的四周草案。",
                    "请先加载合成示例并复制为可编辑草案。",
                )
            if source == UNIFIED_SOURCE_EXAMPLE:
                raise AppError(
                    409,
                    "example_read_only",
                    "四周示例预览只读，不能直接修改。",
                    "请先复制为可编辑草案。",
                )
            current_schedule = self._unified_build_schedule(
                draft,
                confirmed=source == UNIFIED_SOURCE_SAVED,
            )
            if base_revision is not None and str(base_revision) != str(current_schedule.get("revision")):
                reasons = ["base_revision_mismatch", "proposal_expired"]
                return {
                    "ok": False,
                    "status": "conflict",
                    "reasons": reasons,
                    "recovery": unified_recovery_actions("conflict", reasons),
                    "unified": self.unified_view(),
                }
            try:
                updated = apply_unified_patch(draft, patch)
            except UnifiedPlanError as exc:
                raise AppError(
                    422,
                    "invalid_unified_draft",
                    "四周草案改动无效。",
                    "；".join(f"{issue['field']}: {issue['message']}" for issue in exc.issues),
                ) from exc
            if updated == draft:
                return {"ok": True, "changed": False, "unified": self.unified_view()}
            self._unified_invalidate_current_proposal("input_changed")
            self._unified.update(
                {
                    "draft": updated,
                    "source": UNIFIED_SOURCE_DRAFT,
                    "last_error": None,
                }
            )
            self._unified_save()
            return {"ok": True, "changed": True, "draft": copy.deepcopy(updated), "unified": self.unified_view()}

    def set_unified_locks(
        self,
        block_ids: Any,
        *,
        base_revision: Any,
    ) -> dict[str, Any]:
        with self._lock:
            source = self._unified.get("source")
            draft = self._unified.get("draft")
            if source == UNIFIED_SOURCE_EMPTY or not isinstance(draft, Mapping):
                raise AppError(409, "no_unified_draft", "当前没有可锁定的四周草案。")
            if source == UNIFIED_SOURCE_EXAMPLE:
                raise AppError(
                    409,
                    "example_read_only",
                    "四周示例预览只读，不能锁定块。",
                    "请先复制为可编辑草案。",
                )
            if not isinstance(base_revision, str) or not base_revision.strip():
                raise AppError(
                    400,
                    "missing_base_revision",
                    "锁定请求缺少 base_revision。",
                    "请刷新当前四周草案并携带 revision 后重试。",
                )
            if isinstance(block_ids, (str, bytes, Mapping)) or not isinstance(block_ids, list):
                raise AppError(
                    400,
                    "invalid_locked_block_ids",
                    "block_ids 必须是字符串数组。",
                )
            normalized: list[str] = []
            for index, item in enumerate(block_ids):
                if not isinstance(item, str) or not item.strip():
                    raise AppError(
                        400,
                        "invalid_locked_block_ids",
                        f"第 {index + 1} 个 block_id 无效。",
                    )
                normalized.append(item.strip())
            normalized = sorted(set(normalized))
            current_schedule = self._unified_build_schedule(
                draft,
                confirmed=source == UNIFIED_SOURCE_SAVED,
            )
            if base_revision.strip() != str(current_schedule.get("revision")):
                reasons = ["base_revision_mismatch", "lock_version_conflict"]
                return {
                    "ok": False,
                    "status": "conflict",
                    "reasons": reasons,
                    "recovery": unified_recovery_actions("conflict", reasons),
                    "unified": self.unified_view(),
                }
            current_blocks = {
                str(block.get("block_id")): copy.deepcopy(dict(block))
                for block in current_schedule.get("blocks", [])
                if isinstance(block, Mapping) and block.get("block_id")
            }
            existing_blocks = {
                str(block.get("block_id")): copy.deepcopy(dict(block))
                for block in self._unified.get("locked_blocks", [])
                if isinstance(block, Mapping) and block.get("block_id")
            }
            known = set(current_blocks) | set(existing_blocks)
            unknown = sorted(set(normalized) - known)
            if unknown:
                return {
                    "ok": False,
                    "status": "unknown_block_id",
                    "unknown": unknown,
                    "reasons": ["unknown_block_id"],
                    "recovery": unified_recovery_actions("conflict", ["unknown_block_id"]),
                    "unified": self.unified_view(),
                }
            locked_blocks = [
                current_blocks.get(item) or existing_blocks[item] for item in normalized
            ]
            changed = (
                normalized != list(self._unified.get("locked_block_ids") or [])
                or locked_blocks != list(self._unified.get("locked_blocks") or [])
            )
            if changed:
                self._unified_invalidate_current_proposal("locks_changed")
                self._unified["locked_block_ids"] = normalized
                self._unified["locked_blocks"] = locked_blocks
                self._unified["last_error"] = None
                self._unified_save()
            return {
                "ok": True,
                "changed": changed,
                "locked_block_ids": list(normalized),
                "unified": self.unified_view(),
            }

    def update_unified_memory(
        self,
        enabled: Any,
        *,
        owner_id: Any = None,
    ) -> dict[str, Any]:
        if not isinstance(enabled, bool):
            raise AppError(
                400,
                "invalid_memory_setting",
                "memory_enabled 必须是布尔值。",
            )
        with self._lock:
            previous_enabled = bool(self._unified.get("memory_enabled", True))
            previous_owner = self._unified_owner()
            next_owner = (
                normalize_owner_id(owner_id)
                if owner_id is not None
                else previous_owner
            )
            changed = enabled != previous_enabled or next_owner != previous_owner
            if changed:
                reason = "owner_changed" if next_owner != previous_owner else "memory_context_changed"
                self._unified_invalidate_current_proposal(reason)
                self._unified["memory_enabled"] = enabled
                self._unified["owner_id"] = next_owner
                self._unified["last_error"] = None
                self._unified_save()
            return {
                "ok": True,
                "changed": changed,
                "unified": self.unified_view(),
            }

    def seed_unified_memory(self) -> dict[str, Any]:
        with self._lock:
            if not self._unified.get("memory_enabled", True):
                raise AppError(
                    409,
                    "memory_disabled",
                    "分层记忆已关闭，不能读取或初始化历史。",
                    "请先显式开启分层记忆。",
                )
            owner = self._unified_owner()
            store = self._unified_get_memory_store()
            before = store.current_version(owner)
            seeded = seed_unified_memory_records(store, owner, self._now())
            after = store.current_version(owner)
            if after != before or seeded.get("seeded"):
                self._unified_invalidate_current_proposal("memory_changed")
                self._unified["last_error"] = None
                self._unified_save()
            return {
                "ok": True,
                "seeded": bool(seeded.get("seeded")),
                "memory_version": after,
                "unified": self.unified_view(),
            }

    def revoke_unified_memory(self, source_id: Any) -> dict[str, Any]:
        if not isinstance(source_id, str) or not source_id.strip():
            raise AppError(
                400,
                "invalid_memory_source",
                "撤回记忆必须提供非空 source_id。",
            )
        with self._lock:
            if not self._unified.get("memory_enabled", True):
                raise AppError(
                    409,
                    "memory_disabled",
                    "分层记忆已关闭，未读取历史，也不能撤回来源。",
                    "请先显式开启分层记忆后再撤回。",
                )
            owner = self._unified_owner()
            store = self._unified_get_memory_store()
            before = store.current_version(owner)
            try:
                receipt = store.retract_source(
                    owner,
                    source_id.strip(),
                    as_of=self._now(),
                )
            except (MemoryLayerError, CrossOwnerError) as exc:
                raise AppError(
                    400,
                    "invalid_memory_source",
                    "无法撤回该分层记忆来源。",
                    str(exc),
                ) from exc
            after = store.current_version(owner)
            revoked_map = dict(self._unified.get("revoked_source_ids_by_owner") or {})
            current = list(revoked_map.get(owner) or [])
            current.append(source_id.strip())
            revoked_map[owner] = sorted({str(item) for item in current if item})
            self._unified["revoked_source_ids_by_owner"] = revoked_map
            current_proposal = self._unified.get("proposal")
            if (
                isinstance(current_proposal, Mapping)
                and current_proposal.get("memory_version") != after
            ):
                self._unified_invalidate_current_proposal("memory_revoked")
            elif after != before:
                self._unified_invalidate_current_proposal("memory_revoked")
            self._unified["last_error"] = None
            self._unified_save()
            return {
                "ok": True,
                "source_id": source_id.strip(),
                "memory_version": after,
                "revoked_source_ids": revoked_map[owner],
                "invalidated_event_ids": list(receipt.invalidated_l1_event_ids),
                "unified": self.unified_view(),
            }

    def _unified_store_blocked(
        self,
        result: Mapping[str, Any],
        *,
        mode: str,
    ) -> dict[str, Any]:
        payload = copy.deepcopy(dict(result))
        payload.setdefault("mode", mode)
        payload.setdefault("status", "blocked")
        payload.setdefault("recovery", unified_recovery_actions(
            str(payload.get("status") or "blocked"),
            payload.get("reasons") or [],
            gap_minutes=int((payload.get("candidate_schedule") or {}).get("summary", {}).get("gap_minutes") or 0),
        ))
        self._unified["last_replan"] = copy.deepcopy(payload)
        recovery = payload.get("recovery") or []
        self._unified["last_error"] = {
            "code": str(payload.get("stop_reason") or payload.get("status") or "blocked"),
            "message": "四周重排已阻断，未修改已确认计划。",
            "next_step": recovery[0]["next_step"] if recovery else "请调整草案或预算后显式重新生成。",
            "recovery": copy.deepcopy(recovery),
        }
        self._unified_save()
        return {
            "ok": False,
            "status": str(payload.get("status") or "blocked"),
            "mode": str(payload.get("mode") or mode),
            "result": payload,
            "reasons": copy.deepcopy(payload.get("reasons") or []),
            "recovery": copy.deepcopy(recovery),
            "unified": self.unified_view(),
        }

    def replan_unified(
        self,
        *,
        mode: str = "tradeoff",
        patch: Any = None,
        budget: Any = None,
        base_revision: Any = None,
        memory_version: Any = None,
        failure_mode: str = "positive",
        history_probe: Any = None,
    ) -> dict[str, Any]:
        if mode not in ("routine", "tradeoff"):
            raise AppError(
                400,
                "invalid_replan_mode",
                "四周重排模式只能是 routine 或 tradeoff。",
            )
        limits = _coerce_negotiation_limits(budget)
        with self._lock:
            source = self._unified.get("source")
            draft = self._unified.get("draft")
            if source == UNIFIED_SOURCE_EMPTY or not isinstance(draft, Mapping):
                raise AppError(
                    409,
                    "no_unified_draft",
                    "当前没有可重排的四周草案。",
                    "请先加载并复制四周合成示例。",
                )
            if source == UNIFIED_SOURCE_EXAMPLE:
                raise AppError(
                    409,
                    "example_read_only",
                    "四周示例预览只读，不能生成提案。",
                    "请先复制为可编辑草案。",
                )
            base_draft = copy.deepcopy(dict(draft))
            base_schedule = self._unified_build_schedule(
                base_draft,
                confirmed=source == UNIFIED_SOURCE_SAVED,
            )
            if base_schedule.get("status") != "feasible":
                reasons = [
                    str(base_schedule.get("status") or "infeasible"),
                    *[
                        str(reason)
                        for week in base_schedule.get("weeks", [])
                        for reason in (week.get("reasons") or [])
                    ],
                ]
                blocked = {
                    "mode": "rule_path" if mode == "routine" else "negotiation",
                    "status": "blocked",
                    "stop_reason": "schedule_infeasible",
                    "reasons": reasons,
                    "structured": None,
                    "candidate_blocks": [],
                    "candidate_schedule": base_schedule,
                    "diff": diff_unified_blocks(base_schedule.get("blocks", []), base_schedule.get("blocks", [])),
                    "validation": {"passed": False, "detail": "schedule_infeasible"},
                    "recovery": unified_recovery_actions(
                        str(base_schedule.get("status") or "infeasible"),
                        reasons,
                        gap_minutes=int((base_schedule.get("summary") or {}).get("gap_minutes") or 0),
                    ),
                    "model_calls": 0,
                    "role_sequence": [],
                    "internal_reasoning_exposed": False,
                }
                return self._unified_store_blocked(blocked, mode=mode)
            if base_revision is not None and str(base_revision) != str(base_schedule.get("revision")):
                reasons = ["base_revision_mismatch", "proposal_expired"]
                return {
                    "ok": False,
                    "status": "conflict",
                    "reasons": reasons,
                    "recovery": unified_recovery_actions("conflict", reasons),
                    "unified": self.unified_view(),
                }
            current_memory_version = self._unified_memory_version()
            if memory_version is not None:
                if isinstance(memory_version, bool):
                    raise AppError(
                        400,
                        "invalid_memory_version",
                        "memory_version 必须是整数。",
                    )
                try:
                    supplied_memory_version = int(memory_version)
                except (TypeError, ValueError) as exc:
                    raise AppError(
                        400,
                        "invalid_memory_version",
                        "memory_version 必须是整数。",
                    ) from exc
                if supplied_memory_version != current_memory_version:
                    reasons = ["memory_version_mismatch", "proposal_expired"]
                    return {
                        "ok": False,
                        "status": "conflict",
                        "reasons": reasons,
                        "recovery": unified_recovery_actions("conflict", reasons),
                        "unified": self.unified_view(),
                    }
            try:
                candidate_draft = apply_unified_patch(base_draft, patch)
            except UnifiedPlanError as exc:
                raise AppError(
                    422,
                    "invalid_unified_draft",
                    "重排草案改动无效。",
                    "；".join(f"{issue['field']}: {issue['message']}" for issue in exc.issues),
                ) from exc
            if candidate_draft == base_draft:
                candidate_schedule = copy.deepcopy(base_schedule)
            else:
                candidate_schedule = self._unified_build_schedule(
                    candidate_draft,
                    confirmed=False,
                )
            if candidate_schedule.get("status") != "feasible":
                reasons = [
                    str(candidate_schedule.get("status") or "infeasible"),
                    *[
                        str(reason)
                        for week in candidate_schedule.get("weeks", [])
                        for reason in (week.get("reasons") or [])
                    ],
                ]
                blocked = {
                    "mode": "rule_path" if mode == "routine" else "negotiation",
                    "status": "blocked",
                    "stop_reason": "candidate_schedule_infeasible",
                    "reasons": reasons,
                    "structured": None,
                    "candidate_blocks": [],
                    "candidate_schedule": candidate_schedule,
                    "diff": diff_unified_blocks(base_schedule.get("blocks", []), candidate_schedule.get("blocks", [])),
                    "validation": {"passed": False, "detail": "candidate_schedule_infeasible"},
                    "recovery": unified_recovery_actions(
                        str(candidate_schedule.get("status") or "infeasible"),
                        reasons,
                        gap_minutes=int((candidate_schedule.get("summary") or {}).get("gap_minutes") or 0),
                    ),
                    "model_calls": 0,
                    "role_sequence": [],
                    "internal_reasoning_exposed": False,
                }
                return self._unified_store_blocked(blocked, mode=mode)
            store = self._unified_get_memory_store()
            raw = run_unified_negotiation(
                draft=candidate_draft,
                schedule=candidate_schedule,
                memory_store=store,
                owner=self._unified_owner(),
                as_of=self._now(),
                memory_enabled=bool(self._unified.get("memory_enabled", True)),
                memory_version=current_memory_version,
                locked_block_ids=list(self._unified.get("locked_block_ids") or []),
                decision_kind="routine_replan" if mode == "routine" else "tradeoff",
                budget=limits,
                model=DeterministicNegotiationModel(failure_mode=failure_mode),
                history_probe=history_probe,
            )
            if mode == "routine" and raw.get("status") == "rule_path":
                rule_result = {
                    **copy.deepcopy(raw),
                    "mode": "rule_path",
                    "status": "ready",
                    "reasons": [],
                    "candidate_blocks": copy.deepcopy(candidate_schedule.get("blocks", [])),
                    "candidate_schedule": copy.deepcopy(candidate_schedule),
                    "diff": diff_unified_blocks(
                        base_schedule.get("blocks", []),
                        candidate_schedule.get("blocks", []),
                    ),
                    "validation": {
                        "passed": True,
                        "detail": "routine_replan_rule_path",
                        "violations": [],
                    },
                    "recovery": [],
                }
                negotiation_result = rule_result
            else:
                negotiation_result = raw
            if negotiation_result.get("status") != "ready":
                return self._unified_store_blocked(negotiation_result, mode=mode)
            proposed_schedule = copy.deepcopy(negotiation_result["candidate_schedule"])
            overall_diff = diff_unified_blocks(
                base_schedule.get("blocks", []),
                proposed_schedule.get("blocks", []),
            )
            now = self._now()
            proposal_id = "uprop-" + uuid.uuid4().hex[:12]
            proposal = make_unified_proposal(
                proposal_id=proposal_id,
                base_revision=str(base_schedule.get("revision") or ""),
                memory_version=current_memory_version,
                plan_version=int(negotiation_result.get("plan_version") or 0),
                owner_id=self._unified_owner(),
                draft=candidate_draft,
                schedule=proposed_schedule,
                diff=overall_diff,
                negotiation=negotiation_result,
                locked_block_ids=list(self._unified.get("locked_block_ids") or []),
                created_at=now,
            )
            history = dict(self._unified.get("proposals") or {})
            previous = self._unified.get("proposal")
            if isinstance(previous, Mapping) and previous.get("proposal_id"):
                if previous.get("status") == UNIFIED_STATUS_DRAFT:
                    previous = invalidate_unified_proposal(previous, "superseded_by_new_proposal")
                history[str(previous["proposal_id"])] = copy.deepcopy(previous)
            history[proposal_id] = proposal
            self._unified["proposals"] = history
            self._unified["proposal"] = proposal
            self._unified["last_replan"] = copy.deepcopy(negotiation_result)
            self._unified["last_error"] = None
            self._unified_save()
            return {
                "ok": True,
                "status": "ready",
                "mode": "rule_path" if mode == "routine" else "negotiation",
                "proposal": copy.deepcopy(proposal),
                "result": copy.deepcopy(negotiation_result),
                "diff": copy.deepcopy(overall_diff),
                "unified": self.unified_view(),
            }

    def confirm_unified_proposal(
        self,
        proposal_id: Any = None,
        *,
        request_id: Any = None,
        current_revision: Any = None,
    ) -> dict[str, Any]:
        with self._lock:
            proposal = self._unified.get("proposal")
            if not isinstance(proposal, Mapping):
                reasons = ["no_proposal"]
                return {
                    "ok": False,
                    "status": "conflict",
                    "action": "confirm",
                    "reasons": reasons,
                    "recovery": unified_recovery_actions("conflict", reasons),
                }
            if proposal_id is not None and str(proposal_id) != str(proposal.get("proposal_id")):
                reasons = ["proposal_not_current"]
                return {
                    "ok": False,
                    "status": "conflict",
                    "action": "confirm",
                    "reasons": reasons,
                    "proposal": copy.deepcopy(proposal),
                    "recovery": unified_recovery_actions("conflict", reasons),
                }
            draft = self._unified.get("draft")
            schedule = (
                self._unified_build_schedule(draft, confirmed=self._unified.get("source") == UNIFIED_SOURCE_SAVED)
                if isinstance(draft, Mapping)
                else None
            )
            current_rev = (
                str(current_revision)
                if current_revision is not None
                else str((schedule or {}).get("revision") or "")
            )
            current_mem = self._unified_memory_version()
            request_key = (
                str(request_id)
                if isinstance(request_id, str) and request_id.strip()
                else f"confirm:{proposal.get('proposal_id')}:{current_rev}:{current_mem}"
            )
            result = confirm_unified_proposal(
                proposal,
                current_revision=current_rev,
                current_memory_version=current_mem,
                owner_id=self._unified_owner(),
                request_id=request_key,
            )
            if result.get("status") == UNIFIED_STATUS_CONFLICT:
                reasons = [str(item) for item in (result.get("reasons") or ["proposal_conflict"])]
                return {
                    "ok": False,
                    "status": "conflict",
                    "action": "confirm",
                    "reasons": reasons,
                    "proposal": copy.deepcopy(result.get("proposal")),
                    "recovery": unified_recovery_actions("conflict", reasons),
                }
            confirmed = copy.deepcopy(dict(result["proposal"]))
            confirmed_schedule = copy.deepcopy(dict(confirmed["schedule"]))
            confirmed_at = self._now()
            saved = {
                "draft": copy.deepcopy(dict(confirmed["draft"])),
                "blocks": copy.deepcopy(list(confirmed_schedule.get("blocks") or [])),
                "locked_block_ids": list(confirmed_schedule.get("locked_block_ids") or []),
                "confirmed_at": confirmed_at,
                "revision": confirmed_schedule.get("revision"),
                "memory_version": confirmed.get("memory_version"),
                "owner_id": confirmed.get("owner_id"),
                "execution_evidence": [],
            }
            draft_copy = copy.deepcopy(saved["draft"])
            draft_copy["read_only"] = False
            locked_ids = set(saved["locked_block_ids"])
            self._unified.update(
                {
                    "source": UNIFIED_SOURCE_SAVED,
                    "draft": draft_copy,
                    "saved": saved,
                    "locked_block_ids": list(saved["locked_block_ids"]),
                    "locked_blocks": [
                        copy.deepcopy(block)
                        for block in saved["blocks"]
                        if str(block.get("block_id") or "") in locked_ids
                    ],
                    "proposal": confirmed,
                    "proposals": {
                        **dict(self._unified.get("proposals") or {}),
                        str(confirmed["proposal_id"]): confirmed,
                    },
                    "last_error": None,
                }
            )
            self._unified_save()
            return {
                "ok": True,
                "status": "confirmed",
                "proposal": copy.deepcopy(confirmed),
                "saved": copy.deepcopy(saved),
                "revision": confirmed_schedule.get("revision"),
                "unified": self.unified_view(),
            }

    def reject_unified_proposal(
        self,
        proposal_id: Any = None,
        *,
        request_id: Any = None,
    ) -> dict[str, Any]:
        with self._lock:
            proposal = self._unified.get("proposal")
            if not isinstance(proposal, Mapping):
                reasons = ["no_proposal"]
                return {
                    "ok": False,
                    "status": "conflict",
                    "action": "reject",
                    "reasons": reasons,
                    "recovery": unified_recovery_actions("conflict", reasons),
                }
            if proposal_id is not None and str(proposal_id) != str(proposal.get("proposal_id")):
                reasons = ["proposal_not_current"]
                return {
                    "ok": False,
                    "status": "conflict",
                    "action": "reject",
                    "reasons": reasons,
                    "proposal": copy.deepcopy(proposal),
                    "recovery": unified_recovery_actions("conflict", reasons),
                }
            request_key = (
                str(request_id)
                if isinstance(request_id, str) and request_id.strip()
                else f"reject:{proposal.get('proposal_id')}:{self._unified_owner()}"
            )
            result = reject_unified_proposal(
                proposal,
                request_id=request_key,
                owner_id=self._unified_owner(),
            )
            if result.get("status") == UNIFIED_STATUS_CONFLICT:
                reasons = [str(item) for item in (result.get("reasons") or ["proposal_conflict"])]
                return {
                    "ok": False,
                    "status": "conflict",
                    "action": "reject",
                    "reasons": reasons,
                    "proposal": copy.deepcopy(result.get("proposal")),
                    "recovery": unified_recovery_actions("conflict", reasons),
                }
            rejected = copy.deepcopy(dict(result["proposal"]))
            history = dict(self._unified.get("proposals") or {})
            history[str(rejected["proposal_id"])] = rejected
            self._unified["proposals"] = history
            self._unified["proposal"] = rejected
            self._unified_save()
            return {
                "ok": True,
                "status": "rejected",
                "proposal": copy.deepcopy(rejected),
                "saved": copy.deepcopy(self._unified.get("saved")),
                "revision": (
                    self._unified_build_schedule(
                        self._unified["draft"],
                        confirmed=self._unified.get("source") == UNIFIED_SOURCE_SAVED,
                    ).get("revision")
                    if isinstance(self._unified.get("draft"), Mapping)
                    else "urev-empty"
                ),
                "unified": self.unified_view(),
            }

    def state(self) -> dict[str, Any]:
        with self._lock:
            self._refresh_from_store()
            payload = {
                "ok": True,
                "app": {
                    "name": "GoalPilot Local",
                    "bind": LOOPBACK_HOST,
                    "offline": True,
                    "manual_start_stop": True,
                    "contract_version": STATE_SCHEMA_VERSION,
                },
                "sample_input": sample_input(),
                "gap_sample_input": gap_sample_input(),
                "draft": self._draft,
                "draft_source": self._draft_source,
                "draft_rejected": self._draft_rejected,
                "saved": self._saved,
                "proposal": copy.deepcopy(self._proposal),
                "replan": copy.deepcopy(self._replan_result),
                "replan_failure": copy.deepcopy(self._last_replan_failure),
                "revision": self._current_revision(),
                "locked_block_ids": list(self._locked_block_ids),
                "memory": self.memory_view(),
                "memory_records": copy.deepcopy(list(SYNTHETIC_MEMORY_RECORDS)),
                "unified": self.unified_view(),
                "last_error": self._last_error,
                "state_file": self.store.path.name,
                "unified_state_file": self._unified_state_store.path.name,
                "state_warning": self._state_warning,
                "persistence": {
                    "mode": "local-json",
                    "repository_isolated": True,
                },
            }
            payload["views"] = {
                "goals": build_goals_view(payload),
                "coach": build_coach_view(payload),
                "unified": payload["unified"],
            }
            return payload

    def goals_view(self) -> dict[str, Any]:
        """Read-only long-term goals view derived from current local state."""

        return build_goals_view(self.state())

    def coach_view(self) -> dict[str, Any]:
        """Read-only coach summary derived from current local state."""

        return build_coach_view(self.state())

    def plan(
        self,
        raw_input: Any,
        *,
        source: str = DRAFT_SOURCE_LOCAL,
    ) -> dict[str, Any]:
        if not isinstance(source, str) or source not in DRAFT_SOURCES:
            raise AppError(
                400,
                "invalid_draft_source",
                f"不支持的草案来源：{source!r}",
                "草案来源只能是 local 或 example。",
            )
        result = build_plan(raw_input)
        with self._lock:
            if result.get("status") == "invalid":
                self._last_error = result
                return result
            if source == DRAFT_SOURCE_LOCAL and self._saved is not None:
                self._refresh_from_store()
                current = self._proposal
                if (
                    isinstance(current, Mapping)
                    and current.get("status") == PROPOSAL_STATUS_DRAFT
                    and current.get("input_snapshot") != result.get("input")
                ):
                    self._invalidate_current_draft_proposal("input_changed")
            self._draft = result
            self._draft_source = source
            self._draft_rejected = False
            self._last_error = None
            return result

    def copy_example(self) -> dict[str, Any]:
        with self._lock:
            if self._draft is None:
                raise AppError(
                    409,
                    "no_draft",
                    "当前没有可复制的示例预览。",
                    "请先加载示例预览后再复制为本地草案。",
                )
            if self._draft_source != DRAFT_SOURCE_EXAMPLE:
                raise AppError(
                    409,
                    "not_example_preview",
                    "当前草案不是示例预览，无需复制。",
                    "请直接使用当前本地草案，或重新加载示例预览。",
                )
            self._draft_source = DRAFT_SOURCE_LOCAL
            self._draft_rejected = False
            self._last_error = None
            return {
                "ok": True,
                "draft": copy.deepcopy(self._draft),
                "draft_source": DRAFT_SOURCE_LOCAL,
            }

    def confirm(
        self,
        option_id: Any,
        *,
        request_id: str | None = None,
        proposal_id: str | None = None,
        current_revision: Any = None,
    ) -> dict[str, Any]:
        if not isinstance(option_id, str) or not option_id.strip():
            raise AppError(
                400,
                "option_required",
                "确认时必须指定 option_id。",
                "请选择一个可行方案后再次确认。",
            )
        with self._lock:
            self._refresh_from_store()
            proposal = self._proposal
            explicit_proposal = proposal_id is not None or request_id is not None
            use_proposal = isinstance(proposal, Mapping) and (
                explicit_proposal
                or (
                    self._draft is None
                    and proposal.get("status") == PROPOSAL_STATUS_DRAFT
                )
            )
            if use_proposal:
                target_proposal_id = proposal_id or proposal.get("proposal_id")
                revision = (
                    current_revision
                    if current_revision is not None
                    else self._current_revision()
                )
                request_key = request_id or (
                    f"confirm:{target_proposal_id}:{option_id}:{revision}"
                )
                try:
                    result = self.store.confirm_saved_proposal(
                        current_revision=revision,
                        option_id=option_id,
                        request_id=request_key,
                        proposal_id=proposal_id,
                        apply_to_plan=True,
                    )
                except StateFileError as exc:
                    raise AppError(
                        500,
                        "state_write_failed",
                        "无法写入本地状态文件。",
                        str(exc),
                    ) from exc
                if result.get("status") == "conflict":
                    return self._proposal_conflict_response(result, action="confirm")
                try:
                    state = self.store.load()
                except StateFileError as exc:
                    raise AppError(
                        500,
                        "state_read_failed",
                        "无法读取本地状态文件。",
                        str(exc),
                    ) from exc
                self._saved = state
                self._proposal = copy.deepcopy(result.get("proposal"))
                replan = (result.get("proposal") or {}).get("replan")
                self._replan_result = copy.deepcopy(replan) if isinstance(replan, Mapping) else None
                locked = (state or {}).get("locked_block_ids")
                self._locked_block_ids = [
                    item for item in locked if isinstance(item, str) and item
                ] if isinstance(locked, list) else []
                self._draft = None
                self._draft_source = None
                self._draft_rejected = False
                self._last_error = None
                self._state_warning = None
                return {
                    "ok": True,
                    "status": "confirmed",
                    "saved": copy.deepcopy(state),
                    "proposal": copy.deepcopy(result.get("proposal")),
                    "revision": state_revision(state),
                    "locked_block_ids": list(self._locked_block_ids),
                }
            if self._draft is None:
                raise AppError(
                    409,
                    "no_draft",
                    "当前没有可确认的草案。",
                    "请先生成草案并选择方案。",
                )
            if self._draft_source != DRAFT_SOURCE_LOCAL:
                raise AppError(
                    409,
                    "example_read_only",
                    "示例来源的预览只读，不能直接确认或保存。",
                    "请先显式复制为本地草案，再确认保存。",
                )
            if self._draft_rejected:
                raise AppError(
                    409,
                    "draft_rejected",
                    "当前草案已被拒绝，不能直接确认。",
                    "请修改输入后重新生成草案。",
                )
            if self._draft.get("status") != "feasible":
                raise AppError(
                    409,
                    "draft_not_feasible",
                    "当前草案不可行，不能确认。",
                    "请按缺口提示修改输入后重新生成。",
                )
            options = self._draft.get("options")
            if not isinstance(options, list) or not any(
                isinstance(option, Mapping) and option.get("option_id") == option_id
                for option in options
            ):
                raise AppError(
                    400,
                    "unknown_option",
                    f"草案中不存在方案：{option_id}",
                    "请从当前草案的可行方案中选择。",
                )
            saved = {
                "schema_version": STATE_SCHEMA_VERSION,
                "saved_at": self._now(),
                "input": self._draft.get("input"),
                "plan": self._draft,
                "selected_option_id": option_id,
            }
            final = self._save_plan_preserving_proposals(saved)
            self._saved = final
            current_proposal = final.get("proposal")
            self._proposal = (
                copy.deepcopy(dict(current_proposal))
                if isinstance(current_proposal, Mapping)
                else None
            )
            self._replan_result = None
            self._locked_block_ids = []
            self._draft = None
            self._draft_source = None
            self._draft_rejected = False
            self._last_error = None
            self._state_warning = None
            return {
                "ok": True,
                "saved": copy.deepcopy(final),
                "revision": state_revision(final),
                "locked_block_ids": [],
            }

    def reject(
        self,
        *,
        request_id: str | None = None,
        proposal_id: str | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            self._refresh_from_store()
            proposal = self._proposal
            explicit_proposal = proposal_id is not None or request_id is not None
            use_proposal = isinstance(proposal, Mapping) and (
                explicit_proposal
                or (
                    self._draft is None
                    and proposal.get("status") == PROPOSAL_STATUS_DRAFT
                )
            )
            if use_proposal:
                target_proposal_id = proposal_id or proposal.get("proposal_id")
                request_key = request_id or f"reject:{target_proposal_id}"
                try:
                    result = self.store.reject_saved_proposal(
                        request_id=request_key,
                        proposal_id=proposal_id,
                    )
                except StateFileError as exc:
                    raise AppError(
                        500,
                        "state_write_failed",
                        "无法写入本地状态文件。",
                        str(exc),
                    ) from exc
                if result.get("status") == "conflict":
                    return self._proposal_conflict_response(result, action="reject")
                try:
                    state = self.store.load()
                except StateFileError as exc:
                    raise AppError(
                        500,
                        "state_read_failed",
                        "无法读取本地状态文件。",
                        str(exc),
                    ) from exc
                self._saved = state
                self._proposal = copy.deepcopy(result.get("proposal"))
                self._draft = None
                self._draft_source = None
                self._draft_rejected = True
                self._last_error = None
                return {
                    "ok": True,
                    "status": "rejected",
                    "draft_rejected": True,
                    "proposal": copy.deepcopy(result.get("proposal")),
                    "saved": copy.deepcopy(state),
                    "revision": state_revision(state),
                    "locked_block_ids": list(self._locked_block_ids),
                    "message": "已拒绝重排提案；原已保存计划保持不变。",
                }
            if self._draft is None:
                raise AppError(
                    409,
                    "no_draft",
                    "当前没有可拒绝的提案。",
                    "请先生成草案。",
                )
            if self._draft.get("status") != "feasible":
                raise AppError(
                    409,
                    "no_feasible_proposal",
                    "当前没有可拒绝的可行提案。",
                    "请修改输入后重新生成。",
                )
            if self._draft_rejected:
                return {
                    "ok": True,
                    "draft_rejected": True,
                    "message": "本次提案已拒绝；请修改输入后重新生成。",
                }
            self._draft_rejected = True
            return {
                "ok": True,
                "draft_rejected": True,
                "message": "已拒绝本次提案；已保存计划保持不变，请修改输入后重新生成。",
            }

    def set_locks(self, block_ids: Any, *, base_revision: Any = None) -> dict[str, Any]:
        if isinstance(block_ids, (str, bytes, Mapping)) or not isinstance(block_ids, list):
            raise AppError(
                400,
                "invalid_locked_block_ids",
                "锁定块列表必须是字符串数组。",
                "请传入当前已保存计划中的 block_id 列表。",
            )
        normalized: list[str] = []
        for index, item in enumerate(block_ids):
            if not isinstance(item, str) or not item.strip():
                raise AppError(
                    400,
                    "invalid_locked_block_ids",
                    f"锁定块列表第 {index + 1} 项不是有效 block_id。",
                    "请传入非空 block_id 字符串。",
                )
            normalized.append(item.strip())
        if not isinstance(base_revision, str) or not base_revision.strip():
            raise AppError(
                400,
                "missing_base_revision",
                "锁定请求缺少客户端读取时的基准版本，不能默认覆盖锁。",
                "请刷新当前状态并携带 base_revision 后重试。",
            )
        with self._lock:
            try:
                result = self.store.set_saved_locks(
                    block_ids=normalized,
                    base_revision=base_revision.strip(),
                )
            except StateFileError as exc:
                raise AppError(
                    500,
                    "state_write_failed",
                    "无法写入本地状态文件。",
                    str(exc),
                ) from exc
            status = result.get("status")
            if status == "no_saved_plan":
                raise AppError(
                    409,
                    "no_saved_plan",
                    "尚无已保存计划，无法锁定块。",
                    "请先确认保存一个可行计划。",
                )
            if status == "missing_base_revision":
                raise AppError(
                    400,
                    "missing_base_revision",
                    "锁定请求缺少客户端读取时的基准版本，不能默认覆盖锁。",
                    "请刷新当前状态并携带 base_revision 后重试。",
                )
            if status == "invalid_locked_block_ids":
                raise AppError(
                    400,
                    "invalid_locked_block_ids",
                    "锁定块列表必须是字符串数组。",
                    "请传入当前已保存计划中的 block_id 列表。",
                )
            if status == "unknown_block_id":
                unknown = result.get("unknown") or []
                raise AppError(
                    400,
                    "unknown_block_id",
                    "锁定列表中包含当前已保存计划不存在的块。",
                    "未知 block_id：" + "、".join(unknown),
                )
            if status == "conflict":
                reasons = list(result.get("reasons") or ["lock_version_conflict"])
                self._saved = copy.deepcopy(result.get("saved"))
                self._locked_block_ids = list(result.get("locked_block_ids") or [])
                return {
                    "ok": False,
                    "status": "conflict",
                    "reasons": reasons,
                    "revision": result.get("revision"),
                    "locked_block_ids": copy.deepcopy(result.get("locked_block_ids")),
                    "saved": copy.deepcopy(result.get("saved")),
                    "error": {
                        "code": "lock_version_conflict",
                        "message": "锁定版本已过期，未修改本地状态。",
                        "next_step": "请刷新当前版本与锁后重试。",
                        "reasons": reasons,
                    },
                }
            if status != "ok":
                raise AppError(
                    500,
                    "lock_update_failed",
                    "无法更新锁。",
                    f"未预期的状态：{status!r}",
                )
            saved = result.get("saved")
            self._saved = copy.deepcopy(saved)
            proposal = saved.get("proposal") if isinstance(saved, Mapping) else None
            self._proposal = (
                copy.deepcopy(dict(proposal))
                if isinstance(proposal, Mapping)
                else None
            )
            replan = proposal.get("replan") if isinstance(proposal, Mapping) else None
            self._replan_result = (
                copy.deepcopy(dict(replan)) if isinstance(replan, Mapping) else None
            )
            self._locked_block_ids = list(result.get("locked_block_ids") or [])
            return {
                "ok": True,
                "locked_block_ids": list(self._locked_block_ids),
                "revision": result.get("revision"),
                "saved": copy.deepcopy(self._saved),
            }

    def replan(
        self,
        *,
        input_snapshot: Any = None,
        busy: Any = None,
        deadline: Any = None,
        locked_block_ids: Any = None,
    ) -> dict[str, Any]:
        with self._lock:
            self._refresh_from_store()
            if self._saved is None:
                raise AppError(
                    409,
                    "no_saved_plan",
                    "尚无已保存计划，无法冲突重排。",
                    "请先确认保存一个可行计划。",
                )
            override: dict[str, Any] | None = None
            if input_snapshot is not None:
                if not isinstance(input_snapshot, Mapping):
                    override = input_snapshot  # type: ignore[assignment]
                else:
                    override = copy.deepcopy(dict(input_snapshot))
            if busy is not None or deadline is not None:
                if override is None:
                    override = {}
                if isinstance(override, dict):
                    if busy is not None:
                        override["busy"] = copy.deepcopy(busy)
                    if deadline is not None:
                        override["deadline"] = copy.deepcopy(deadline)
            saved_locks = sorted(
                {
                    item
                    for item in self._locked_block_ids
                    if isinstance(item, str) and item
                }
            )
            outcome: dict[str, Any] | None = None
            if locked_block_ids is not None:
                probe = plan_replan(
                    self._saved,
                    input_snapshot=override,
                    locked_block_ids=locked_block_ids,
                )
                if probe["status"] == "invalid":
                    outcome = probe
                elif isinstance(locked_block_ids, list):
                    requested_locks = sorted(
                        {
                            item
                            for item in locked_block_ids
                            if isinstance(item, str) and item
                        }
                    )
                    if requested_locks == saved_locks:
                        outcome = probe
            if outcome is None:
                outcome = plan_replan(
                    self._saved,
                    input_snapshot=override,
                    locked_block_ids=saved_locks,
                )
            result = outcome["replan"]
            if outcome["status"] != "feasible" or not isinstance(outcome.get("plan"), Mapping):
                self._last_replan_failure = {
                    "status": outcome["status"],
                    "reasons": copy.deepcopy(list(result.get("reasons", []))),
                }
                return {
                    "ok": False,
                    "status": outcome["status"],
                    "replan": copy.deepcopy(result),
                    "reasons": copy.deepcopy(result.get("reasons", [])),
                    "input": copy.deepcopy(outcome.get("input")),
                    "locked_block_ids": copy.deepcopy(outcome.get("locked_block_ids")),
                    "plan": None,
                    "proposal": None,
                }

            plan = copy.deepcopy(dict(outcome["plan"]))
            normalized_input = copy.deepcopy(dict(outcome["input"]))
            revision = self._current_revision()
            try:
                state = self.store.load()
            except StateFileError as exc:
                raise AppError(
                    500,
                    "state_read_failed",
                    "无法读取本地状态文件。",
                    str(exc),
                ) from exc
            history = (state or {}).get("proposals")
            history = history if isinstance(history, Mapping) else {}
            sequence = len(history) + 1
            while True:
                proposal_id = f"p-{revision.removeprefix('rev-')[:10]}-{sequence}"
                if proposal_id not in history:
                    break
                sequence += 1
            try:
                proposal = make_proposal(
                    proposal_id=proposal_id,
                    base_revision=revision,
                    input_snapshot=normalized_input,
                    plan=plan,
                    selected_option_id=REPLAN_OPTION_ID,
                )
                proposal["replan"] = copy.deepcopy(result)
                proposal["locked_block_ids"] = sorted(
                    {
                        item
                        for item in (outcome.get("locked_block_ids") or [])
                        if isinstance(item, str) and item
                    }
                )
                saved_result = self.store.save_proposal(proposal)
            except StateFileError as exc:
                raise AppError(
                    500,
                    "state_write_failed",
                    "无法写入本地状态文件。",
                    str(exc),
                ) from exc
            except ValueError as exc:
                raise AppError(
                    500,
                    "proposal_build_failed",
                    "无法生成重排提案。",
                    str(exc),
                ) from exc
            if saved_result.get("status") != "saved":
                return self._proposal_conflict_response(saved_result, action="replan")
            try:
                state = self.store.load()
            except StateFileError as exc:
                raise AppError(
                    500,
                    "state_read_failed",
                    "无法读取本地状态文件。",
                    str(exc),
                ) from exc
            self._saved = state
            self._proposal = copy.deepcopy(saved_result.get("proposal"))
            self._replan_result = copy.deepcopy(result)
            self._last_replan_failure = None
            self._locked_block_ids = list(proposal["locked_block_ids"])
            self._draft = None
            self._draft_source = None
            self._draft_rejected = False
            self._last_error = None
            return {
                "ok": True,
                "status": "feasible",
                "replan": copy.deepcopy(result),
                "proposal": copy.deepcopy(proposal),
                "plan": copy.deepcopy(plan),
                "revision": revision,
                "locked_block_ids": list(proposal["locked_block_ids"]),
            }

    def revoke_memory(self, source_id: Any) -> dict[str, Any]:
        with self._lock:
            self._refresh_from_store()
            result = revoke_source(
                SYNTHETIC_MEMORY_RECORDS,
                source_id,
                revoked_source_ids=self._memory_revoked_source_ids,
            )
            if result.get("ok"):
                revoked = list(result.get("revoked_source_ids") or [])
                self._memory_revoked_source_ids = revoked
                if self._saved is not None:
                    self._persist_saved_extras(memory_revoked_source_ids=revoked)
            return {
                "ok": bool(result.get("ok")),
                "reasons": copy.deepcopy(result.get("reasons", [])),
                "revoked_source_ids": list(result.get("revoked_source_ids") or []),
                "memory": copy.deepcopy(result.get("view")),
            }

class GoalPilotHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(
        self,
        address: tuple[str, int],
        app: LocalApp,
        *,
        quiet: bool = False,
    ) -> None:
        self.app = app
        self.quiet = quiet
        super().__init__(address, GoalPilotRequestHandler)


class GoalPilotRequestHandler(BaseHTTPRequestHandler):
    server_version = "GoalPilotLocal/1.0"
    protocol_version = "HTTP/1.1"
    server: GoalPilotHTTPServer

    def log_message(self, format: str, *args: Any) -> None:
        if not self.server.quiet:
            super().log_message(format, *args)

    def _security_headers(self) -> None:
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; style-src 'unsafe-inline'; "
            "script-src 'unsafe-inline'; connect-src 'self'; "
            "img-src 'self' data:; base-uri 'none'; form-action 'self'; "
            "frame-ancestors 'none'",
        )

    def _send_bytes(self, status_code: int, content_type: str, body: bytes) -> None:
        self.send_response(status_code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self._security_headers()
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _send_json(self, status_code: int, payload: Mapping[str, Any]) -> None:
        body = json.dumps(
            payload,
            ensure_ascii=False,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
        self._send_bytes(status_code, "application/json; charset=utf-8", body)

    def _send_html(self, status_code: int, html: str) -> None:
        self._send_bytes(status_code, "text/html; charset=utf-8", html.encode("utf-8"))

    def _send_app_error(self, error: AppError) -> None:
        self._send_json(
            error.status_code,
            {
                "ok": False,
                "error": error.to_dict(),
            },
        )

    def _read_json_body(self) -> Any:
        raw_length = self.headers.get("Content-Length")
        if raw_length is None:
            return {}
        try:
            length = int(raw_length)
        except ValueError as exc:
            raise AppError(400, "invalid_content_length", "Content-Length 无效。") from exc
        if length < 0 or length > MAX_REQUEST_BYTES:
            raise AppError(
                413,
                "request_too_large",
                "请求体超过本地接口限制。",
                "请缩小输入内容后重试。",
            )
        if length == 0:
            return {}
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise AppError(
                400,
                "invalid_json",
                "请求体不是有效的 UTF-8 JSON。",
                "请提交 JSON 对象后重试。",
            ) from exc

    def do_HEAD(self) -> None:
        self.do_GET()

    def do_GET(self) -> None:
        path = urlsplit(self.path).path
        try:
            if path in ("/", "/index.html"):
                self._send_html(200, render_local_page())
                return
            if path == "/api/plan":
                self._send_json(200, self.server.app.state())
                return
            if path == "/api/health":
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "bind": LOOPBACK_HOST,
                        "offline": True,
                    },
                )
                return
            if path == "/api/goals":
                self._send_json(
                    200,
                    {"ok": True, "goals": self.server.app.goals_view()},
                )
                return
            if path == "/api/coach":
                self._send_json(
                    200,
                    {"ok": True, "coach": self.server.app.coach_view()},
                )
                return
            if path == "/api/memory":
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "memory": self.server.app.memory_view(),
                        "memory_records": copy.deepcopy(
                            list(SYNTHETIC_MEMORY_RECORDS)
                        ),
                        "revoked_source_ids": list(
                            self.server.app._memory_revoked_source_ids
                        ),
                    },
                )
                return
            if path == "/api/unified":
                self._send_json(
                    200,
                    {"ok": True, "unified": self.server.app.unified_view()},
                )
                return
            raise AppError(
                404,
                "not_found",
                "未找到请求的本地资源。",
                "请访问首页、/api/plan、/api/goals 或 /api/coach。",
            )
        except AppError as exc:
            self._send_app_error(exc)
        except Exception as exc:  # noqa: BLE001 - keep local server responsive.
            self._send_json(
                500,
                {
                    "ok": False,
                    "error": {
                        "code": "internal_error",
                        "message": "本地服务处理请求时发生错误。",
                        "next_step": str(exc),
                    },
                },
            )

    def do_POST(self) -> None:
        path = urlsplit(self.path).path
        try:
            if path == "/api/plan":
                raw = self._read_json_body()
                source = DRAFT_SOURCE_LOCAL
                payload = raw
                if isinstance(raw, Mapping) and "source" in raw:
                    source = raw.get("source")
                    payload = raw.get("input")
                result = self.server.app.plan(payload, source=source)
                status_code = 422 if result.get("status") == "invalid" else 200
                response = result if status_code == 422 else {
                    **result,
                    "draft_source": source,
                }
                self._send_json(status_code, response)
                return
            if path == "/api/copy-example":
                self._read_json_body()
                self._send_json(200, self.server.app.copy_example())
                return
            if path == "/api/locks":
                raw = self._read_json_body()
                if not isinstance(raw, Mapping):
                    raise AppError(
                        400,
                        "invalid_body",
                        "锁定请求体必须是 JSON 对象。",
                    )
                if "block_ids" in raw:
                    block_ids = raw.get("block_ids")
                elif "locked_block_ids" in raw:
                    block_ids = raw.get("locked_block_ids")
                else:
                    raise AppError(
                        400,
                        "missing_locked_block_ids",
                        "锁定请求缺少 block_ids，不能省略后默认清空锁。",
                        "请传入当前勾选的 block_id 列表。",
                    )
                if "base_revision" in raw:
                    base_revision = raw.get("base_revision")
                elif "current_revision" in raw:
                    base_revision = raw.get("current_revision")
                elif "revision" in raw:
                    base_revision = raw.get("revision")
                else:
                    raise AppError(
                        400,
                        "missing_base_revision",
                        "锁定请求缺少 base_revision，不能默认覆盖锁。",
                        "请刷新当前状态并携带 base_revision 后重试。",
                    )
                result = self.server.app.set_locks(
                    block_ids, base_revision=base_revision
                )
                status_code = 409 if result.get("status") == "conflict" else 200
                self._send_json(status_code, result)
                return
            if path == "/api/replan":
                raw = self._read_json_body()
                if not isinstance(raw, Mapping):
                    raise AppError(
                        400,
                        "invalid_body",
                        "重排请求体必须是 JSON 对象。",
                    )
                result = self.server.app.replan(
                    input_snapshot=raw.get("input"),
                    busy=raw.get("busy"),
                    deadline=raw.get("deadline"),
                    locked_block_ids=raw.get("locked_block_ids"),
                )
                status_code = 422 if result.get("status") == "invalid" else 200
                self._send_json(status_code, result)
                return
            if path == "/api/confirm":
                raw = self._read_json_body()
                if not isinstance(raw, Mapping):
                    raise AppError(
                        400,
                        "invalid_body",
                        "确认请求体必须是 JSON 对象。",
                    )
                result = self.server.app.confirm(
                    raw.get("option_id"),
                    request_id=raw.get("request_id"),
                    proposal_id=raw.get("proposal_id"),
                    current_revision=raw.get("current_revision"),
                )
                status_code = 409 if result.get("status") == "conflict" else 200
                self._send_json(status_code, result)
                return
            if path == "/api/reject":
                raw = self._read_json_body()
                if not isinstance(raw, Mapping):
                    raise AppError(
                        400,
                        "invalid_body",
                        "拒绝请求体必须是 JSON 对象。",
                    )
                result = self.server.app.reject(
                    request_id=raw.get("request_id"),
                    proposal_id=raw.get("proposal_id"),
                )
                status_code = 409 if result.get("status") == "conflict" else 200
                self._send_json(status_code, result)
                return
            if path == "/api/memory/revoke":
                raw = self._read_json_body()
                if not isinstance(raw, Mapping):
                    raise AppError(
                        400,
                        "invalid_body",
                        "撤回记忆请求体必须是 JSON 对象。",
                    )
                result = self.server.app.revoke_memory(raw.get("source_id"))
                if not result.get("ok"):
                    self._send_json(
                        400,
                        {
                            **result,
                            "error": {
                                "code": "invalid_memory_source",
                                "message": "无法撤回该记忆来源。",
                                "next_step": "；".join(result.get("reasons") or []),
                            },
                        },
                    )
                    return
                self._send_json(200, result)
                return
            if path in ("/api/unified/load-example", "/api/unified/load-gap-example"):
                raw = self._read_json_body()
                if not isinstance(raw, Mapping):
                    raise AppError(
                        400,
                        "invalid_body",
                        "四周示例请求体必须是 JSON 对象。",
                    )
                variant = (
                    "gap"
                    if path == "/api/unified/load-gap-example"
                    else raw.get("variant", "feasible")
                )
                result = self.server.app.load_unified_example(variant)
                self._send_json(200, result)
                return
            if path == "/api/unified/copy-example":
                self._read_json_body()
                self._send_json(200, self.server.app.copy_unified_example())
                return
            if path == "/api/unified/reset-demo":
                self._read_json_body()
                self._send_json(200, self.server.app.reset_unified_demo())
                return
            if path == "/api/unified/draft":
                raw = self._read_json_body()
                if not isinstance(raw, Mapping):
                    raise AppError(
                        400,
                        "invalid_body",
                        "四周草案改动请求体必须是 JSON 对象。",
                    )
                if "patch" in raw:
                    patch = raw.get("patch")
                else:
                    patch = {
                        key: value
                        for key, value in raw.items()
                        if key not in ("base_revision", "current_revision")
                    }
                base_revision = raw.get("base_revision", raw.get("current_revision"))
                result = self.server.app.update_unified_draft(
                    patch,
                    base_revision=base_revision,
                )
                status_code = 409 if result.get("status") == "conflict" else 200
                self._send_json(status_code, result)
                return
            if path == "/api/unified/locks":
                raw = self._read_json_body()
                if not isinstance(raw, Mapping):
                    raise AppError(
                        400,
                        "invalid_body",
                        "四周锁定请求体必须是 JSON 对象。",
                    )
                if "block_ids" in raw:
                    block_ids = raw.get("block_ids")
                elif "locked_block_ids" in raw:
                    block_ids = raw.get("locked_block_ids")
                else:
                    raise AppError(
                        400,
                        "missing_locked_block_ids",
                        "四周锁定请求缺少 block_ids。",
                        "请传入当前四周排程中的 block_id 列表。",
                    )
                base_revision = raw.get(
                    "base_revision",
                    raw.get("current_revision", raw.get("revision")),
                )
                result = self.server.app.set_unified_locks(
                    block_ids,
                    base_revision=base_revision,
                )
                status_code = (
                    409
                    if result.get("status") == "conflict"
                    else 400
                    if result.get("status") == "unknown_block_id"
                    else 200
                )
                self._send_json(status_code, result)
                return
            if path == "/api/unified/memory":
                raw = self._read_json_body()
                if not isinstance(raw, Mapping):
                    raise AppError(
                        400,
                        "invalid_body",
                        "四周记忆设置请求体必须是 JSON 对象。",
                    )
                enabled = raw.get("enabled", raw.get("memory_enabled"))
                result = self.server.app.update_unified_memory(
                    enabled,
                    owner_id=raw.get("owner_id"),
                )
                self._send_json(200, result)
                return
            if path == "/api/unified/memory/seed":
                self._read_json_body()
                self._send_json(200, self.server.app.seed_unified_memory())
                return
            if path == "/api/unified/memory/revoke":
                raw = self._read_json_body()
                if not isinstance(raw, Mapping):
                    raise AppError(
                        400,
                        "invalid_body",
                        "四周记忆撤回请求体必须是 JSON 对象。",
                    )
                result = self.server.app.revoke_unified_memory(raw.get("source_id"))
                self._send_json(200, result)
                return
            if path in ("/api/unified/replan", "/api/unified/regenerate"):
                raw = self._read_json_body()
                if not isinstance(raw, Mapping):
                    raise AppError(
                        400,
                        "invalid_body",
                        "四周重排请求体必须是 JSON 对象。",
                    )
                mode = (
                    "tradeoff"
                    if path == "/api/unified/regenerate"
                    else raw.get("mode", "tradeoff")
                )
                result = self.server.app.replan_unified(
                    mode=mode,
                    patch=raw.get("patch"),
                    budget=raw.get("budget"),
                    base_revision=raw.get("base_revision", raw.get("current_revision")),
                    memory_version=raw.get("memory_version"),
                )
                status_code = 409 if result.get("status") == "conflict" else 200
                self._send_json(status_code, result)
                return
            if path == "/api/unified/confirm":
                raw = self._read_json_body()
                if not isinstance(raw, Mapping):
                    raise AppError(
                        400,
                        "invalid_body",
                        "四周提案确认请求体必须是 JSON 对象。",
                    )
                result = self.server.app.confirm_unified_proposal(
                    raw.get("proposal_id"),
                    request_id=raw.get("request_id"),
                    current_revision=raw.get("current_revision"),
                )
                status_code = 409 if result.get("status") == "conflict" else 200
                self._send_json(status_code, result)
                return
            if path == "/api/unified/reject":
                raw = self._read_json_body()
                if not isinstance(raw, Mapping):
                    raise AppError(
                        400,
                        "invalid_body",
                        "四周提案拒绝请求体必须是 JSON 对象。",
                    )
                result = self.server.app.reject_unified_proposal(
                    raw.get("proposal_id"),
                    request_id=raw.get("request_id"),
                )
                status_code = 409 if result.get("status") == "conflict" else 200
                self._send_json(status_code, result)
                return
            raise AppError(
                404,
                "not_found",
                "未找到请求的本地接口。",
                "可用接口：GET /api/plan、GET /api/goals、GET /api/coach、GET /api/unified、POST /api/plan、POST /api/copy-example、POST /api/locks、POST /api/replan、POST /api/confirm、POST /api/reject、GET /api/memory、POST /api/memory/revoke，以及 /api/unified/* 四周接口。",
            )
        except AppError as exc:
            self._send_app_error(exc)
        except Exception as exc:  # noqa: BLE001 - keep local server responsive.
            self._send_json(
                500,
                {
                    "ok": False,
                    "error": {
                        "code": "internal_error",
                        "message": "本地服务处理请求时发生错误。",
                        "next_step": str(exc),
                    },
                },
            )


def create_server(
    *,
    host: str = LOOPBACK_HOST,
    port: int = DEFAULT_PORT,
    state_path: str | Path | None = None,
    repo_root: str | Path | None = None,
    environ: Mapping[str, str] | None = None,
    now: Callable[[], str] | None = None,
    quiet: bool = False,
) -> GoalPilotHTTPServer:
    """Create a loopback-only local HTTP server.

    The host is deliberately restricted to ``127.0.0.1``; non-loopback bind
    requests are rejected before any socket is opened.
    """

    if host != LOOPBACK_HOST:
        raise ValueError(f"local app only binds {LOOPBACK_HOST}, got {host!r}")
    if isinstance(port, bool) or not isinstance(port, int) or not 0 <= port <= 65535:
        raise ValueError("port must be an integer between 0 and 65535")
    store = LocalStateStore(
        state_path,
        repo_root=repo_root,
        environ=environ,
    )
    app = LocalApp(store, now=now)
    return GoalPilotHTTPServer((LOOPBACK_HOST, port), app, quiet=quiet)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run the GoalPilot local workspace on 127.0.0.1 only."
    )
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--state-file", type=Path, default=None)
    parser.add_argument("--state-dir", type=Path, default=None)
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)

    if args.state_file is not None and args.state_dir is not None:
        parser.error("--state-file 与 --state-dir 不能同时使用")
    state_path = args.state_file
    if state_path is None and args.state_dir is not None:
        state_path = args.state_dir / "state.json"

    try:
        server = create_server(
            port=args.port,
            state_path=state_path,
            quiet=args.quiet,
        )
    except (OSError, ValueError, StateError) as exc:
        print(f"GoalPilot local app failed to start: {exc}", file=sys.stderr)
        return 1

    host, port = server.server_address[:2]
    print(f"GoalPilot Local: http://{host}:{port}")
    print(f"State file: {server.app.store.path}")
    print("Stop: press Ctrl+C")
    sys.stdout.flush()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nGoalPilot Local stopped.")
    finally:
        server.server_close()
    return 0


__all__ = [
    "DEFAULT_PORT",
    "LOOPBACK_HOST",
    "AppError",
    "GoalPilotHTTPServer",
    "LocalApp",
    "create_server",
    "main",
]
