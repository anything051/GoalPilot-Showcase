"""Repository-isolated local JSON state for the GoalPilot local app."""

from __future__ import annotations

import copy
import json
import os
import tempfile
import threading
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .proposal import (
    PROPOSAL_STATUSES,
    PROPOSAL_STATUS_CONFIRMED,
    PROPOSAL_STATUS_CONFLICT,
    PROPOSAL_STATUS_DRAFT,
    PROPOSAL_STATUS_INVALIDATED,
    PROPOSAL_STATUS_REJECTED,
    confirm_proposal,
    invalidate_proposal,
    reject_proposal,
)
from .planner import state_revision
from .replan import block_id


STATE_SCHEMA_VERSION = 1
DEFAULT_STATE_DIR_NAME = ".goalpilot-showcase"
DEFAULT_STATE_FILE_NAME = "state.json"
STATE_DIR_ENV = "GOALPILOT_SHOWCASE_STATE_DIR"
STATE_FILE_ENV = "GOALPILOT_SHOWCASE_STATE_FILE"

PROPOSAL_STATE_KEY = "proposal"
PROPOSALS_STATE_KEY = "proposals"
PROPOSAL_REQUESTS_STATE_KEY = "proposal_requests"

_PATH_LOCKS: dict[str, threading.RLock] = {}
_PATH_LOCKS_GUARD = threading.Lock()


def _lock_for(path: Path) -> threading.RLock:
    key = str(path)
    with _PATH_LOCKS_GUARD:
        lock = _PATH_LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _PATH_LOCKS[key] = lock
        return lock


def _utc_now_iso() -> str:
    return (
        datetime.now(timezone.utc)
        .isoformat(timespec="seconds")
        .replace("+00:00", "Z")
    )


class StateError(RuntimeError):
    """Base error for local state handling."""


class StatePathError(StateError):
    """Raised when a state file would be written inside the repository."""


class StateFileError(StateError):
    """Raised when the local state file cannot be read or written safely."""


def repository_root() -> Path:
    return Path(__file__).resolve().parents[3]


def default_state_path(
    *,
    environ: Mapping[str, str] | None = None,
    home: Path | None = None,
) -> Path:
    """Resolve the default state file outside the repository."""

    env = os.environ if environ is None else environ
    explicit_file = env.get(STATE_FILE_ENV)
    if explicit_file:
        return Path(explicit_file).expanduser()
    explicit_dir = env.get(STATE_DIR_ENV)
    if explicit_dir:
        return Path(explicit_dir).expanduser() / DEFAULT_STATE_FILE_NAME
    base_home = Path.home() if home is None else Path(home)
    return base_home.expanduser() / DEFAULT_STATE_DIR_NAME / DEFAULT_STATE_FILE_NAME


def _is_within(path: Path, root: Path) -> bool:
    return path == root or root in path.parents


def _validate_state_shape(state: Any) -> None:
    if not isinstance(state, Mapping):
        raise StateFileError("状态文件根节点必须是 JSON 对象")
    if state.get("schema_version") != STATE_SCHEMA_VERSION:
        raise StateFileError("状态文件 schema_version 不受支持")
    if not isinstance(state.get("saved_at"), str) or not state["saved_at"].strip():
        raise StateFileError("状态文件缺少 saved_at")
    if not isinstance(state.get("input"), Mapping):
        raise StateFileError("状态文件缺少 input 对象")
    plan = state.get("plan")
    if not isinstance(plan, Mapping):
        raise StateFileError("状态文件缺少 plan 对象")
    if plan.get("status") != "feasible":
        raise StateFileError("状态文件只允许保存可行计划")
    selected = state.get("selected_option_id")
    options = plan.get("options")
    if not isinstance(selected, str) or not selected:
        raise StateFileError("状态文件缺少 selected_option_id")
    if not isinstance(options, list) or not any(
        isinstance(option, Mapping) and option.get("option_id") == selected
        for option in options
    ):
        raise StateFileError("状态文件的已选方案不在保存的计划中")
    if state.get(PROPOSAL_STATE_KEY) is not None:
        _validate_proposal_shape(state.get(PROPOSAL_STATE_KEY))
    proposals = state.get(PROPOSALS_STATE_KEY)
    if proposals is not None:
        if not isinstance(proposals, Mapping):
            raise StateFileError("状态文件的 proposals 必须是 JSON 对象")
        for proposal_id, proposal in proposals.items():
            if not isinstance(proposal_id, str) or not proposal_id.strip():
                raise StateFileError("状态文件的提案历史缺少有效 proposal_id")
            _validate_proposal_shape(proposal)
            if proposal.get("proposal_id") != proposal_id:
                raise StateFileError("状态文件的提案历史键与 proposal_id 不一致")
    requests = state.get(PROPOSAL_REQUESTS_STATE_KEY)
    if requests is not None and not isinstance(requests, Mapping):
        raise StateFileError("状态文件的 proposal_requests 必须是 JSON 对象")


def _validate_proposal_shape(proposal: Any) -> None:
    if not isinstance(proposal, Mapping):
        raise StateFileError("提案必须是 JSON 对象")
    proposal_id = proposal.get("proposal_id")
    if not isinstance(proposal_id, str) or not proposal_id.strip():
        raise StateFileError("提案缺少 proposal_id")
    if "base_revision" not in proposal or proposal.get("base_revision") is None:
        raise StateFileError("提案缺少 base_revision")
    if not isinstance(proposal.get("input_snapshot"), Mapping):
        raise StateFileError("提案缺少 input_snapshot 对象")
    if not isinstance(proposal.get("plan"), Mapping):
        raise StateFileError("提案缺少 plan 对象")
    selected = proposal.get("selected_option_id")
    if not isinstance(selected, str) or not selected:
        raise StateFileError("提案缺少 selected_option_id")
    if proposal.get("status") not in PROPOSAL_STATUSES:
        raise StateFileError("提案 status 不受支持")
    if not isinstance(proposal.get("requests", {}), Mapping):
        raise StateFileError("提案 requests 必须是 JSON 对象")
    reason = proposal.get("invalidated_reason")
    if reason is not None and not isinstance(reason, str):
        raise StateFileError("提案 invalidated_reason 必须是字符串或 null")


class LocalStateStore:
    """Atomic JSON state storage with a hard repository-boundary guard."""

    def __init__(
        self,
        path: str | Path | None = None,
        *,
        repo_root: str | Path | None = None,
        environ: Mapping[str, str] | None = None,
    ) -> None:
        self.repo_root = Path(repo_root or repository_root()).expanduser().resolve()
        raw_path = (
            default_state_path(environ=environ)
            if path is None
            else Path(path).expanduser()
        )
        self.path = raw_path.resolve()
        self._assert_outside_repository(self.path)

    def _assert_outside_repository(self, candidate: Path) -> None:
        if _is_within(candidate.resolve(), self.repo_root):
            raise StatePathError(
                f"本地状态文件必须位于仓库外，拒绝写入仓库内路径：{candidate}"
            )

    def load(self) -> dict[str, Any] | None:
        if not self.path.exists():
            return None
        if not self.path.is_file():
            raise StateFileError(f"状态路径不是文件：{self.path}")
        try:
            raw = self.path.read_text(encoding="utf-8")
            state = json.loads(raw)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise StateFileError(f"无法读取本地状态文件：{exc}") from exc
        _validate_state_shape(state)
        return state

    def save(self, state: Mapping[str, Any]) -> None:
        _validate_state_shape(state)
        parent = self.path.parent
        try:
            parent.mkdir(parents=True, exist_ok=True)
            self._assert_outside_repository(self.path)
            payload = (
                json.dumps(
                    state,
                    ensure_ascii=False,
                    indent=2,
                    sort_keys=True,
                    allow_nan=False,
                )
                + "\n"
            )
            descriptor, temporary_name = tempfile.mkstemp(
                prefix=".goalpilot-state-",
                suffix=".tmp",
                dir=str(parent),
            )
            temporary_path = Path(temporary_name)
            descriptor_open = True
            try:
                os.fchmod(descriptor, 0o600)
                handle = os.fdopen(descriptor, "w", encoding="utf-8")
                descriptor_open = False
                with handle:
                    handle.write(payload)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(temporary_path, self.path)
            except BaseException:
                if descriptor_open:
                    try:
                        os.close(descriptor)
                    except OSError:
                        pass
                temporary_path.unlink(missing_ok=True)
                raise
        except StateError:
            raise
        except (OSError, TypeError, ValueError) as exc:
            raise StateFileError(f"无法写入本地状态文件：{exc}") from exc

    def set_saved_locks(
        self,
        *,
        block_ids: Any,
        base_revision: Any,
        invalidate_draft_reason: str = "locks_changed",
    ) -> dict[str, Any]:
        """Replace saved locks only when the client base revision matches."""

        with _lock_for(self.path):
            state = self.load()
            if state is None:
                return {
                    "status": "no_saved_plan",
                    "revision": "rev-empty",
                    "locked_block_ids": [],
                    "saved": None,
                }
            persisted_revision = state_revision(state)
            raw_locks = state.get("locked_block_ids")
            current_locks = (
                sorted({item for item in raw_locks if isinstance(item, str) and item})
                if isinstance(raw_locks, list)
                else []
            )
            snapshot = {
                "revision": persisted_revision,
                "locked_block_ids": current_locks,
                "saved": copy.deepcopy(state),
            }
            if not isinstance(base_revision, str) or not base_revision.strip():
                return {
                    "status": "missing_base_revision",
                    "reasons": ["missing_base_revision"],
                    **snapshot,
                }
            if base_revision.strip() != persisted_revision:
                return {
                    "status": "conflict",
                    "reasons": ["lock_version_conflict", "base_revision_mismatch"],
                    **snapshot,
                }
            if isinstance(block_ids, (str, bytes, Mapping)) or not isinstance(
                block_ids, list
            ):
                return {
                    "status": "invalid_locked_block_ids",
                    "reasons": ["invalid_locked_block_ids"],
                    **snapshot,
                }
            normalized: list[str] = []
            for index, item in enumerate(block_ids):
                if not isinstance(item, str) or not item.strip():
                    return {
                        "status": "invalid_locked_block_ids",
                        "reasons": [f"invalid_locked_block_ids:{index + 1}"],
                        **snapshot,
                    }
                normalized.append(item.strip())
            selected = state.get("selected_option_id")
            plan = state.get("plan")
            options = plan.get("options") if isinstance(plan, Mapping) else None
            option = next(
                (
                    item
                    for item in (options or [])
                    if isinstance(item, Mapping)
                    and item.get("option_id") == selected
                ),
                None,
            )
            blocks = option.get("blocks") if isinstance(option, Mapping) else None
            known = {
                block_id(block)
                for block in (blocks or [])
                if isinstance(block, Mapping)
            }
            unknown = sorted(set(normalized) - known)
            if unknown:
                return {
                    "status": "unknown_block_id",
                    "unknown": unknown,
                    "reasons": ["unknown_block_id"],
                    **snapshot,
                }
            locks = sorted(set(normalized))
            locks_changed = locks != current_locks
            updated = copy.deepcopy(dict(state))
            updated["locked_block_ids"] = locks
            if locks_changed and invalidate_draft_reason:
                current = updated.get(PROPOSAL_STATE_KEY)
                if (
                    isinstance(current, Mapping)
                    and current.get("status") == PROPOSAL_STATUS_DRAFT
                ):
                    invalidated = invalidate_proposal(
                        current, reason=invalidate_draft_reason
                    )["proposal"]
                    history = updated.get(PROPOSALS_STATE_KEY)
                    history = dict(history) if isinstance(history, Mapping) else {}
                    history[invalidated["proposal_id"]] = invalidated
                    updated[PROPOSAL_STATE_KEY] = invalidated
                    updated[PROPOSALS_STATE_KEY] = history
            if locks_changed:
                self.save(updated)
            return {
                "status": "ok",
                "locked_block_ids": locks,
                "revision": state_revision(updated),
                "saved": copy.deepcopy(updated),
                "locks_changed": locks_changed,
            }


    def _proposal_conflict(
        self, proposal: Any, *reasons: str
    ) -> dict[str, Any]:
        return {
            "status": PROPOSAL_STATUS_CONFLICT,
            "reasons": list(reasons),
            "proposal": copy.deepcopy(proposal),
        }

    def _resolve_proposal(
        self, state: Mapping[str, Any] | None, proposal_id: str | None
    ) -> Mapping[str, Any] | None:
        if state is None:
            return None
        current = state.get(PROPOSAL_STATE_KEY)
        if proposal_id is None:
            return current if isinstance(current, Mapping) else None
        proposals = state.get(PROPOSALS_STATE_KEY)
        if isinstance(proposals, Mapping) and proposal_id in proposals:
            candidate = proposals[proposal_id]
            if isinstance(candidate, Mapping):
                return candidate
        if isinstance(current, Mapping) and current.get("proposal_id") == proposal_id:
            return current
        return None

    def load_proposal(self, proposal_id: str | None = None) -> dict[str, Any] | None:
        """Return the current proposal (or a historical one by id)."""

        state = self.load()
        proposal = self._resolve_proposal(state, proposal_id)
        if proposal is None:
            return None
        return copy.deepcopy(dict(proposal))

    def save_proposal(self, proposal: Mapping[str, Any]) -> dict[str, Any]:
        """Persist a draft proposal, invalidating any superseded predecessor."""

        if not isinstance(proposal, Mapping):
            return self._proposal_conflict(None, "invalid_proposal")
        candidate = copy.deepcopy(dict(proposal))
        try:
            _validate_proposal_shape(candidate)
        except StateFileError:
            return self._proposal_conflict(candidate, "invalid_proposal")
        if candidate.get("status") != PROPOSAL_STATUS_DRAFT:
            return self._proposal_conflict(candidate, "proposal_not_draft")

        with _lock_for(self.path):
            state = self.load()
            now = _utc_now_iso()
            if state is None:
                plan = candidate.get("plan")
                selected = candidate.get("selected_option_id")
                if not isinstance(plan, Mapping) or plan.get("status") != "feasible":
                    return self._proposal_conflict(candidate, "plan_not_feasible")
                options = plan.get("options")
                if not isinstance(options, list) or not any(
                    isinstance(option, Mapping)
                    and option.get("option_id") == selected
                    for option in options
                ):
                    return self._proposal_conflict(
                        candidate, "selected_option_not_in_plan"
                    )
                state = {
                    "schema_version": STATE_SCHEMA_VERSION,
                    "saved_at": now,
                    "input": copy.deepcopy(candidate["input_snapshot"]),
                    "plan": copy.deepcopy(dict(plan)),
                    "selected_option_id": selected,
                    PROPOSAL_STATE_KEY: None,
                    PROPOSALS_STATE_KEY: {},
                    PROPOSAL_REQUESTS_STATE_KEY: {},
                }
            else:
                state = copy.deepcopy(state)

            proposals = state.get(PROPOSALS_STATE_KEY)
            proposals = dict(proposals) if isinstance(proposals, Mapping) else {}
            current = state.get(PROPOSAL_STATE_KEY)
            invalidated: list[str] = []

            if isinstance(current, Mapping):
                current_id = current.get("proposal_id")
                if current_id == candidate["proposal_id"]:
                    if current == candidate:
                        return {
                            "status": "saved",
                            "proposal": copy.deepcopy(candidate),
                            "invalidated": [],
                            "unchanged": True,
                        }
                    return self._proposal_conflict(
                        candidate, "proposal_id_already_exists"
                    )
                previous = copy.deepcopy(dict(current))
                previous_status = previous.get("status")
                if previous_status in (
                    PROPOSAL_STATUS_DRAFT,
                    PROPOSAL_STATUS_CONFIRMED,
                ):
                    if previous.get("input_snapshot") != candidate["input_snapshot"]:
                        reason = "input_changed"
                    else:
                        reason = "superseded_by_new_proposal"
                    previous = invalidate_proposal(previous, reason=reason)["proposal"]
                    invalidated.append(previous["proposal_id"])
                    proposals[previous["proposal_id"]] = previous
                else:
                    proposals.setdefault(previous["proposal_id"], previous)

            existing_history = proposals.get(candidate["proposal_id"])
            if existing_history is not None and existing_history != candidate:
                return self._proposal_conflict(candidate, "proposal_id_already_exists")

            proposals[candidate["proposal_id"]] = candidate
            state[PROPOSAL_STATE_KEY] = candidate
            state[PROPOSALS_STATE_KEY] = proposals
            state.setdefault(PROPOSAL_REQUESTS_STATE_KEY, {})
            state["saved_at"] = now
            self.save(state)
            return {
                "status": "saved",
                "proposal": copy.deepcopy(candidate),
                "invalidated": invalidated,
            }

    def _check_request_ledger(
        self,
        state: Mapping[str, Any],
        *,
        request_id: Any,
        proposal_id: Any,
        action: str,
        params: Mapping[str, Any],
        proposal: Mapping[str, Any],
    ) -> dict[str, Any] | None:
        ledger = state.get(PROPOSAL_REQUESTS_STATE_KEY)
        ledger = ledger if isinstance(ledger, Mapping) else {}
        existing = ledger.get(request_id)
        if existing is None:
            return None
        if (
            not isinstance(existing, Mapping)
            or existing.get("proposal_id") != proposal_id
            or existing.get("action") != action
            or existing.get("params") != dict(params)
        ):
            return self._proposal_conflict(
                proposal, "request_id_reused_with_different_params"
            )
        return None

    def _commit_proposal_transition(
        self,
        state: Mapping[str, Any],
        *,
        proposal: Mapping[str, Any],
        request_id: str,
        action: str,
        params: Mapping[str, Any],
        apply_confirmed_plan: bool = False,
    ) -> None:
        updated_state = copy.deepcopy(dict(state))
        proposals = updated_state.get(PROPOSALS_STATE_KEY)
        proposals = dict(proposals) if isinstance(proposals, Mapping) else {}
        proposals[proposal["proposal_id"]] = copy.deepcopy(dict(proposal))
        updated_state[PROPOSALS_STATE_KEY] = proposals
        current = updated_state.get(PROPOSAL_STATE_KEY)
        if (
            isinstance(current, Mapping)
            and current.get("proposal_id") == proposal["proposal_id"]
        ):
            updated_state[PROPOSAL_STATE_KEY] = copy.deepcopy(dict(proposal))
        if apply_confirmed_plan and action == "confirm":
            confirmed_option = proposal.get("confirmed_option_id")
            plan = proposal.get("plan")
            input_snapshot = proposal.get("input_snapshot")
            if (
                not isinstance(confirmed_option, str)
                or not confirmed_option
                or not isinstance(plan, Mapping)
                or not isinstance(input_snapshot, Mapping)
            ):
                raise StateFileError("确认提案缺少可写回的输入或方案")
            updated_state["input"] = copy.deepcopy(dict(input_snapshot))
            updated_state["plan"] = copy.deepcopy(dict(plan))
            updated_state["selected_option_id"] = confirmed_option
            # Locks are owned by the persisted state (set_locks) and are never
            # rewritten from a proposal; confirm preconditions guarantee the
            # proposal was created against these exact saved locks.
        ledger = updated_state.get(PROPOSAL_REQUESTS_STATE_KEY)
        ledger = dict(ledger) if isinstance(ledger, Mapping) else {}
        ledger[request_id] = {
            "proposal_id": proposal["proposal_id"],
            "action": action,
            "params": dict(params),
        }
        updated_state[PROPOSAL_REQUESTS_STATE_KEY] = ledger
        updated_state["saved_at"] = _utc_now_iso()
        self.save(updated_state)

    def _confirm_precondition_conflict(
        self,
        state: Mapping[str, Any],
        proposal: Mapping[str, Any],
        *,
        current_revision: Any,
    ) -> dict[str, Any] | None:
        """Require persisted, proposal-base and request revisions to agree."""

        persisted_revision = state_revision(state)
        if proposal.get("base_revision") != persisted_revision:
            return self._proposal_conflict(
                proposal, "base_revision_mismatch", "state_changed_since_proposal"
            )
        if current_revision != persisted_revision:
            return self._proposal_conflict(
                proposal, "base_revision_mismatch", "request_revision_mismatch"
            )
        proposal_locks = proposal.get("locked_block_ids")
        if isinstance(proposal_locks, list):
            raw_locks = state.get("locked_block_ids")
            current_locks = (
                sorted({item for item in raw_locks if isinstance(item, str) and item})
                if isinstance(raw_locks, list)
                else []
            )
            normalized_proposal_locks = sorted(
                {item for item in proposal_locks if isinstance(item, str) and item}
            )
            if normalized_proposal_locks != current_locks:
                return self._proposal_conflict(proposal, "locked_block_ids_mismatch")
        return None

    def confirm_saved_proposal(
        self,
        *,
        current_revision: Any,
        option_id: str,
        request_id: str,
        proposal_id: str | None = None,
        apply_to_plan: bool = False,
    ) -> dict[str, Any]:
        """Confirm the saved (or named historical) proposal without overwriting."""

        if not isinstance(request_id, str) or not request_id.strip():
            return self._proposal_conflict(None, "invalid_request_id")
        if not isinstance(option_id, str) or not option_id.strip():
            return self._proposal_conflict(None, "invalid_option_id")

        with _lock_for(self.path):
            state = self.load()
            if state is None:
                return self._proposal_conflict(None, "no_saved_proposal")
            target = self._resolve_proposal(state, proposal_id)
            if target is None:
                return self._proposal_conflict(None, "proposal_not_found")
            target = copy.deepcopy(dict(target))
            params = {"option_id": option_id, "current_revision": current_revision}
            ledger_conflict = self._check_request_ledger(
                state,
                request_id=request_id,
                proposal_id=target.get("proposal_id"),
                action="confirm",
                params=params,
                proposal=target,
            )
            if ledger_conflict is not None:
                return ledger_conflict
            if target.get("status") == PROPOSAL_STATUS_DRAFT:
                precondition_conflict = self._confirm_precondition_conflict(
                    state,
                    target,
                    current_revision=current_revision,
                )
                if precondition_conflict is not None:
                    return precondition_conflict
            result = confirm_proposal(
                target,
                current_revision=current_revision,
                option_id=option_id,
                request_id=request_id,
            )
            if result["status"] == PROPOSAL_STATUS_CONFLICT:
                return result
            updated = result["proposal"]
            if updated == target:
                return {
                    "status": PROPOSAL_STATUS_CONFIRMED,
                    "proposal": copy.deepcopy(updated),
                }
            self._commit_proposal_transition(
                state,
                proposal=updated,
                request_id=request_id,
                action="confirm",
                params=params,
                apply_confirmed_plan=apply_to_plan,
            )
            return {
                "status": PROPOSAL_STATUS_CONFIRMED,
                "proposal": copy.deepcopy(updated),
            }

    def reject_saved_proposal(
        self,
        *,
        request_id: str,
        proposal_id: str | None = None,
    ) -> dict[str, Any]:
        """Reject the saved (or named historical) proposal without overwriting."""

        if not isinstance(request_id, str) or not request_id.strip():
            return self._proposal_conflict(None, "invalid_request_id")

        with _lock_for(self.path):
            state = self.load()
            if state is None:
                return self._proposal_conflict(None, "no_saved_proposal")
            target = self._resolve_proposal(state, proposal_id)
            if target is None:
                return self._proposal_conflict(None, "proposal_not_found")
            target = copy.deepcopy(dict(target))
            ledger_conflict = self._check_request_ledger(
                state,
                request_id=request_id,
                proposal_id=target.get("proposal_id"),
                action="reject",
                params={},
                proposal=target,
            )
            if ledger_conflict is not None:
                return ledger_conflict
            result = reject_proposal(target, request_id=request_id)
            if result["status"] == PROPOSAL_STATUS_CONFLICT:
                return result
            updated = result["proposal"]
            if updated == target:
                return {
                    "status": PROPOSAL_STATUS_REJECTED,
                    "proposal": copy.deepcopy(updated),
                }
            self._commit_proposal_transition(
                state,
                proposal=updated,
                request_id=request_id,
                action="reject",
                params={},
            )
            return {
                "status": PROPOSAL_STATUS_REJECTED,
                "proposal": copy.deepcopy(updated),
            }


__all__ = [
    "DEFAULT_STATE_DIR_NAME",
    "DEFAULT_STATE_FILE_NAME",
    "PROPOSALS_STATE_KEY",
    "PROPOSAL_REQUESTS_STATE_KEY",
    "PROPOSAL_STATE_KEY",
    "STATE_DIR_ENV",
    "STATE_FILE_ENV",
    "STATE_SCHEMA_VERSION",
    "LocalStateStore",
    "StateError",
    "StateFileError",
    "StatePathError",
    "default_state_path",
    "repository_root",
]
