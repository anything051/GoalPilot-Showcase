"""Repository-isolated persistence for the four-week unified four-week view.

The legacy single-week workspace keeps using ``state.json``.  The unified
four-week draft, its confirmed snapshot, memory settings and proposal history
live in a separate file so existing local-app contracts and state-file
assertions remain unchanged.
"""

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

from .store import StateFileError, StatePathError
from .unified_plan import UNIFIED_DEFAULT_OWNER, UNIFIED_SOURCE_EMPTY


UNIFIED_STATE_SCHEMA_VERSION = 1
UNIFIED_STATE_FILE_NAME = "unified-state.json"
UNIFIED_SOURCES = frozenset(
    {"empty", "example_preview", "local_draft", "saved"}
)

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


def _is_within(path: Path, root: Path) -> bool:
    return path == root or root in path.parents


def default_unified_state() -> dict[str, Any]:
    """Return a fresh, empty unified state that has not touched disk."""

    return {
        "schema_version": UNIFIED_STATE_SCHEMA_VERSION,
        "source": UNIFIED_SOURCE_EMPTY,
        "draft": None,
        "saved": None,
        "locked_block_ids": [],
        "locked_blocks": [],
        "memory_enabled": True,
        "owner_id": UNIFIED_DEFAULT_OWNER,
        "revoked_source_ids_by_owner": {},
        "proposal": None,
        "proposals": {},
        "last_replan": None,
        "last_error": None,
        "updated_at": None,
    }


def _validate_string_list(value: Any, field: str) -> None:
    if not isinstance(value, list) or any(
        not isinstance(item, str) or not item for item in value
    ):
        raise StateFileError(f"统一状态字段 {field} 必须是字符串数组")


def _validate_unified_state(state: Any) -> None:
    if not isinstance(state, Mapping):
        raise StateFileError("统一状态文件根节点必须是 JSON 对象")
    if state.get("schema_version") != UNIFIED_STATE_SCHEMA_VERSION:
        raise StateFileError("统一状态文件 schema_version 不受支持")
    if state.get("source") not in UNIFIED_SOURCES:
        raise StateFileError("统一状态文件 source 不受支持")
    for field in ("draft", "saved", "proposal", "last_replan", "last_error"):
        value = state.get(field)
        if value is not None and not isinstance(value, Mapping):
            raise StateFileError(f"统一状态字段 {field} 必须是 JSON 对象或 null")
    proposals = state.get("proposals")
    if not isinstance(proposals, Mapping):
        raise StateFileError("统一状态字段 proposals 必须是 JSON 对象")
    _validate_string_list(state.get("locked_block_ids"), "locked_block_ids")
    locked_blocks = state.get("locked_blocks")
    if not isinstance(locked_blocks, list) or any(
        not isinstance(item, Mapping) for item in locked_blocks
    ):
        raise StateFileError("统一状态字段 locked_blocks 必须是对象数组")
    if not isinstance(state.get("memory_enabled"), bool):
        raise StateFileError("统一状态字段 memory_enabled 必须是布尔值")
    if not isinstance(state.get("owner_id"), str) or not state["owner_id"].strip():
        raise StateFileError("统一状态字段 owner_id 必须是非空字符串")
    revoked = state.get("revoked_source_ids_by_owner")
    if not isinstance(revoked, Mapping):
        raise StateFileError("统一状态字段 revoked_source_ids_by_owner 必须是对象")
    for owner, source_ids in revoked.items():
        if not isinstance(owner, str) or not owner:
            raise StateFileError("统一状态撤回记录缺少有效 owner")
        _validate_string_list(source_ids, f"revoked_source_ids_by_owner.{owner}")


class UnifiedStateStore:
    """Atomic JSON storage for the unified draft with a repo boundary guard."""

    def __init__(
        self,
        path: str | os.PathLike[str],
        *,
        repo_root: str | os.PathLike[str],
    ) -> None:
        self.repo_root = Path(repo_root).expanduser().resolve()
        self.path = Path(path).expanduser().resolve()
        self._assert_outside_repository(self.path)

    def _assert_outside_repository(self, candidate: Path) -> None:
        if _is_within(candidate.resolve(), self.repo_root):
            raise StatePathError(
                f"统一状态文件必须位于仓库外，拒绝写入仓库内路径：{candidate}"
            )

    def load(self) -> dict[str, Any] | None:
        if not self.path.exists():
            return None
        if not self.path.is_file():
            raise StateFileError(f"统一状态路径不是文件：{self.path}")
        try:
            raw = self.path.read_text(encoding="utf-8")
            state = json.loads(raw)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise StateFileError(f"无法读取统一状态文件：{exc}") from exc
        _validate_unified_state(state)
        return copy.deepcopy(dict(state))

    def save(self, state: Mapping[str, Any]) -> None:
        payload_state = copy.deepcopy(dict(state))
        payload_state["schema_version"] = UNIFIED_STATE_SCHEMA_VERSION
        payload_state["updated_at"] = _utc_now_iso()
        _validate_unified_state(payload_state)
        parent = self.path.parent
        with _lock_for(self.path):
            try:
                parent.mkdir(parents=True, exist_ok=True)
                self._assert_outside_repository(self.path)
                payload = (
                    json.dumps(
                        payload_state,
                        ensure_ascii=False,
                        indent=2,
                        sort_keys=True,
                        allow_nan=False,
                    )
                    + "\n"
                )
                descriptor, temporary_name = tempfile.mkstemp(
                    prefix=".goalpilot-unified-",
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
            except StatePathError:
                raise
            except (OSError, TypeError, ValueError) as exc:
                raise StateFileError(f"无法写入统一状态文件：{exc}") from exc


__all__ = [
    "UNIFIED_SOURCES",
    "UNIFIED_STATE_FILE_NAME",
    "UNIFIED_STATE_SCHEMA_VERSION",
    "UnifiedStateStore",
    "default_unified_state",
]
