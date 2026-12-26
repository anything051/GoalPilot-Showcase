"""Deterministic conflict replanning for saved local-app plans.

The module validates saved plan input, preserves locked and unaffected blocks,
and delegates affected-block placement to the existing deterministic scheduler
and independent validator.  Window calculation mirrors the public behavior of
``goalpilot.local_app.planner`` because its private helpers are intentionally
left untouched by this task.
"""

from __future__ import annotations

import copy
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from goalpilot.local_app.planner import APP_TIMEZONE_NAME
from goalpilot.schedule import FEASIBLE, Block, solve
from goalpilot.validate import validate


APP_TZ = ZoneInfo(APP_TIMEZONE_NAME)
DAY_KEYS = ("mon", "tue", "wed", "thu", "fri")
BASE_START = time(9, 0)
BASE_END = time(11, 0)
MAX_BUSY_LABEL_LENGTH = 80


class _InvalidInput(Exception):
    def __init__(self, reasons: Iterable[str]) -> None:
        self.reasons = [str(reason) for reason in reasons]
        super().__init__(self.reasons[0] if self.reasons else "invalid replan input")


@dataclass(frozen=True)
class _Window:
    slot_id: str
    day_index: int
    start: int
    end: int

    @property
    def minutes(self) -> int:
        return self.end - self.start


@dataclass(frozen=True)
class _BusyPeriod:
    start: int
    end: int
    label: str


@dataclass(frozen=True)
class _PlanBlock:
    block_id: str
    task_id: str
    label: str
    slot_id: str
    start: int
    end: int
    start_text: str
    end_text: str
    locked: bool
    original_index: int

    @property
    def minutes(self) -> int:
        return self.end - self.start


@dataclass(frozen=True)
class _TaskMeta:
    block: _PlanBlock
    affected: bool


def _field(value: Any, *names: str, default: Any = None) -> Any:
    if isinstance(value, Mapping):
        for name in names:
            if name in value:
                return value[name]
    else:
        for name in names:
            if hasattr(value, name):
                return getattr(value, name)
    return default


def block_id(block: Any) -> str:
    """Return an explicit non-empty block ID or a deterministic derived ID."""

    existing = _field(block, "block_id")
    if isinstance(existing, str) and existing != "":
        return existing
    task_id = _field(block, "task_id")
    slot_id = _field(block, "slot_id")
    start = _field(block, "start")
    return f"{task_id}@{slot_id}@{start}"


def _parse_datetime(value: Any, field_name: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise _InvalidInput([f"{field_name} 必须是非空 ISO 8601 日期时间字符串"])
    text = value.strip()
    if "T" not in text and " " not in text:
        raise _InvalidInput([f"{field_name} 需包含日期与时分：{value!r}"])
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise _InvalidInput([f"{field_name} 不是有效的 ISO 8601 日期时间：{value!r}"]) from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        parsed = parsed.replace(tzinfo=APP_TZ)
    if parsed.second or parsed.microsecond:
        raise _InvalidInput([f"{field_name} 只支持整分钟精度：{value!r}"])
    return parsed.astimezone(APP_TZ)


def _minute_from_datetime(value: datetime) -> int:
    return int(value.timestamp() // 60)


def _iso_from_minute(value: int) -> str:
    return datetime.fromtimestamp(value * 60, tz=APP_TZ).isoformat(timespec="seconds")


def _parse_busy_intervals(raw: Any) -> list[_BusyPeriod]:
    if raw is None:
        return []
    if not isinstance(raw, (list, tuple)):
        raise _InvalidInput(["busy_intervals 必须是忙碌时段对象列表"])
    periods: list[_BusyPeriod] = []
    for index, item in enumerate(raw):
        if not isinstance(item, Mapping):
            raise _InvalidInput([f"busy_intervals[{index}] 必须是对象"])
        start = _parse_datetime(item.get("start"), f"busy_intervals[{index}].start")
        end = _parse_datetime(item.get("end"), f"busy_intervals[{index}].end")
        if end <= start:
            raise _InvalidInput([f"busy_intervals[{index}] 的结束时间必须晚于开始时间"])
        label_raw = item.get("label", "忙碌")
        if label_raw is None:
            label = "忙碌"
        elif not isinstance(label_raw, str):
            raise _InvalidInput([f"busy_intervals[{index}].label 必须是文本"])
        else:
            label = " ".join(label_raw.split()) or "忙碌"
        if len(label) > MAX_BUSY_LABEL_LENGTH:
            raise _InvalidInput(
                [f"busy_intervals[{index}].label 不能超过 {MAX_BUSY_LABEL_LENGTH} 个字符"]
            )
        periods.append(
            _BusyPeriod(
                start=_minute_from_datetime(start),
                end=_minute_from_datetime(end),
                label=label,
            )
        )
    return sorted(periods, key=lambda period: (period.start, period.end, period.label))


def _parse_locked_block_ids(raw: Any) -> set[str]:
    if raw is None:
        return set()
    if isinstance(raw, (str, bytes, Mapping)) or not isinstance(raw, Iterable):
        raise _InvalidInput(["locked_block_ids 必须是 block_id 字符串列表"])
    locked: set[str] = set()
    for index, item in enumerate(raw):
        if not isinstance(item, str) or not item.strip():
            raise _InvalidInput([f"locked_block_ids[{index}] 必须是非空字符串"])
        locked.add(item)
    return locked


def _extract_option(saved_plan: Any) -> Mapping[str, Any]:
    if not isinstance(saved_plan, Mapping):
        raise _InvalidInput(["saved_plan 必须是对象"])
    if "blocks" in saved_plan:
        return saved_plan
    if "plan" not in saved_plan:
        raise _InvalidInput(["saved_plan 必须包含 blocks 或 plan"])
    plan = saved_plan.get("plan")
    if not isinstance(plan, Mapping):
        raise _InvalidInput(["saved_plan.plan 必须是对象"])
    if "blocks" in plan and "options" not in plan:
        selected = saved_plan.get("selected_option_id")
        option_id = plan.get("option_id")
        if selected is not None and option_id is not None and selected != option_id:
            raise _InvalidInput(["saved_plan.selected_option_id 与方案不一致"])
        return plan
    status = plan.get("status")
    if status is not None and status != "feasible":
        raise _InvalidInput(["saved_plan.plan.status 必须是 feasible"])
    options = plan.get("options")
    if not isinstance(options, list) or not options:
        raise _InvalidInput(["saved_plan.plan.options 必须是非空方案列表"])
    selected = saved_plan.get("selected_option_id", plan.get("selected_option_id"))
    if not isinstance(selected, str) or not selected.strip():
        raise _InvalidInput(["saved_plan 缺少有效的 selected_option_id"])
    matches = [
        option
        for option in options
        if isinstance(option, Mapping) and option.get("option_id") == selected
    ]
    if len(matches) != 1:
        raise _InvalidInput([f"saved_plan 中找不到唯一已选方案：{selected!r}"])
    return matches[0]


def _parse_plan_blocks(option: Mapping[str, Any], locked_ids: set[str]) -> list[_PlanBlock]:
    raw_blocks = option.get("blocks")
    if not isinstance(raw_blocks, list) or not raw_blocks:
        raise _InvalidInput(["方案 blocks 必须是非空列表"])

    blocks: list[_PlanBlock] = []
    seen_ids: set[str] = set()
    for index, raw in enumerate(raw_blocks):
        if not isinstance(raw, Mapping):
            raise _InvalidInput([f"blocks[{index}] 必须是对象"])
        task_id = raw.get("task_id")
        if not isinstance(task_id, str) or not task_id.strip():
            raise _InvalidInput([f"blocks[{index}].task_id 必须是非空字符串"])
        slot_id = raw.get("slot_id")
        if not isinstance(slot_id, str) or not slot_id.strip():
            raise _InvalidInput([f"blocks[{index}].slot_id 必须是非空字符串"])
        label_raw = raw.get("label", task_id)
        if label_raw is None:
            label = task_id
        elif not isinstance(label_raw, str):
            raise _InvalidInput([f"blocks[{index}].label 必须是文本"])
        else:
            label = label_raw or task_id

        start_dt = _parse_datetime(raw.get("start"), f"blocks[{index}].start")
        end_dt = _parse_datetime(raw.get("end"), f"blocks[{index}].end")
        start = _minute_from_datetime(start_dt)
        end = _minute_from_datetime(end_dt)
        start_text = raw["start"]
        end_text = raw["end"]
        if end <= start:
            raise _InvalidInput([f"blocks[{index}] 的结束时间必须晚于开始时间"])
        minutes_raw = raw.get("minutes", end - start)
        if isinstance(minutes_raw, bool) or not isinstance(minutes_raw, int) or minutes_raw <= 0:
            raise _InvalidInput([f"blocks[{index}].minutes 必须是正整数"])
        if minutes_raw != end - start:
            raise _InvalidInput([f"blocks[{index}].minutes 与起止时间不一致"])

        locked_raw = raw.get("locked", False)
        if not isinstance(locked_raw, bool):
            raise _InvalidInput([f"blocks[{index}].locked 必须是布尔值"])
        existing_id = raw.get("block_id")
        if existing_id is not None and not isinstance(existing_id, str):
            raise _InvalidInput([f"blocks[{index}].block_id 必须是字符串"])
        identifier = block_id(raw)
        if identifier in seen_ids:
            raise _InvalidInput([f"方案中存在重复 block_id：{identifier}"])
        seen_ids.add(identifier)
        blocks.append(
            _PlanBlock(
                block_id=identifier,
                task_id=task_id,
                label=label,
                slot_id=slot_id,
                start=start,
                end=end,
                start_text=start_text,
                end_text=end_text,
                locked=locked_raw or identifier in locked_ids,
                original_index=index,
            )
        )

    unknown_locked = sorted(locked_ids - seen_ids)
    if unknown_locked:
        raise _InvalidInput(
            [f"未知 locked_block_id：{identifier}" for identifier in unknown_locked]
        )

    ordered = sorted(blocks, key=lambda item: (item.start, item.end, item.block_id))
    for previous, current in zip(ordered, ordered[1:]):
        if current.start < previous.end:
            raise _InvalidInput(
                [
                    "原方案块存在重叠："
                    f"{previous.block_id} 与 {current.block_id} 重叠"
                ]
            )
    return blocks


def _merge_intervals(intervals: Iterable[tuple[int, int]]) -> list[tuple[int, int]]:
    ordered = sorted((start, end) for start, end in intervals if end > start)
    merged: list[tuple[int, int]] = []
    for start, end in ordered:
        if not merged or start > merged[-1][1]:
            merged.append((start, end))
            continue
        previous_start, previous_end = merged[-1]
        merged[-1] = (previous_start, max(previous_end, end))
    return merged


def _subtract_intervals(
    start: int, end: int, blocked: list[tuple[int, int]]
) -> list[tuple[int, int]]:
    pieces: list[tuple[int, int]] = []
    cursor = start
    for block_start, block_end in blocked:
        if block_end <= cursor:
            continue
        if block_start >= end:
            break
        if block_start > cursor:
            pieces.append((cursor, min(block_start, end)))
        cursor = max(cursor, block_end)
        if cursor >= end:
            break
    if cursor < end:
        pieces.append((cursor, end))
    return pieces


def _base_windows(deadline: datetime) -> list[_Window]:
    deadline_minute = _minute_from_datetime(deadline)
    week_start: date = deadline.date() - timedelta(days=deadline.weekday())
    windows: list[_Window] = []
    for day_index, day_key in enumerate(DAY_KEYS):
        day = week_start + timedelta(days=day_index)
        start = datetime.combine(day, BASE_START, tzinfo=APP_TZ)
        end = datetime.combine(day, BASE_END, tzinfo=APP_TZ)
        start_minute = _minute_from_datetime(start)
        end_minute = min(_minute_from_datetime(end), deadline_minute)
        if end_minute > start_minute:
            windows.append(
                _Window(
                    slot_id=f"{day_key}-1",
                    day_index=day_index,
                    start=start_minute,
                    end=end_minute,
                )
            )
    return windows


def _available_windows(
    base_windows: list[_Window], busy_periods: list[_BusyPeriod]
) -> list[_Window]:
    blocked = _merge_intervals((period.start, period.end) for period in busy_periods)
    available: list[_Window] = []
    for base in base_windows:
        pieces = _subtract_intervals(base.start, base.end, blocked)
        for index, (start, end) in enumerate(pieces, start=1):
            available.append(
                _Window(
                    slot_id=f"{DAY_KEYS[base.day_index]}-{index}",
                    day_index=base.day_index,
                    start=start,
                    end=end,
                )
            )
    return available


def _containing_window(block: _PlanBlock, windows: list[_Window]) -> _Window | None:
    for window in windows:
        if window.start <= block.start and block.end <= window.end:
            return window
    return None


def _fixed_slot_id(block: _PlanBlock, windows: list[_Window], fallback: _Window) -> str:
    for window in windows:
        if (
            window.slot_id == block.slot_id
            and window.start <= block.start
            and block.end <= window.end
        ):
            return window.slot_id
    return fallback.slot_id


def _overlaps_busy(block: _PlanBlock, busy_periods: list[_BusyPeriod]) -> bool:
    return any(block.start < period.end and period.start < block.end for period in busy_periods)


def _empty_diff() -> dict[str, list[str]]:
    return {"moved": [], "added": [], "removed": [], "unchanged_locked": []}


def _result(
    status: str,
    *,
    candidate: list[dict[str, Any]] | None = None,
    diff: dict[str, list[str]] | None = None,
    reasons: Iterable[str] = (),
    gap_minutes: int = 0,
    conflicts: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "status": status,
        "candidate": candidate,
        "diff": _empty_diff() if diff is None else diff,
        "reasons": [str(reason) for reason in reasons],
        "gap_minutes": int(gap_minutes),
        "conflicts": [] if conflicts is None else conflicts,
    }


def _invalid(reasons: Iterable[str]) -> dict[str, Any]:
    deduplicated: list[str] = []
    seen: set[str] = set()
    for reason in reasons:
        text = str(reason)
        if text not in seen:
            seen.add(text)
            deduplicated.append(text)
    return _result("invalid", reasons=deduplicated or ["重排输入无效"])


def _conflict_details(
    locked_blocks: list[_PlanBlock], busy_periods: list[_BusyPeriod]
) -> list[dict[str, Any]]:
    conflicts: list[dict[str, Any]] = []
    for block in sorted(locked_blocks, key=lambda item: (item.start, item.end, item.block_id)):
        for period in busy_periods:
            if block.start < period.end and period.start < block.end:
                conflicts.append(
                    {
                        "block_id": block.block_id,
                        "busy_start": _iso_from_minute(period.start),
                        "busy_end": _iso_from_minute(period.end),
                        "busy_label": period.label,
                    }
                )
    conflicts.sort(
        key=lambda item: (
            item["block_id"],
            item["busy_start"],
            item["busy_end"],
            item["busy_label"],
        )
    )
    return conflicts


def _render_block(
    *,
    block: _PlanBlock,
    slot_id: str | None,
    start: int,
    end: int,
    locked: bool,
    identifier: str,
    preserve_original_times: bool,
) -> tuple[int, int, dict[str, Any]]:
    start_text = block.start_text
    end_text = block.end_text
    if not preserve_original_times:
        start_text = _iso_from_minute(start)
        end_text = _iso_from_minute(end)
    rendered = {
        "task_id": block.task_id,
        "label": block.label,
        "slot_id": slot_id,
        "start": start_text,
        "end": end_text,
        "minutes": end - start,
        "locked": locked,
        "block_id": identifier,
    }
    return start, end, rendered


def _derive_candidate_id(
    task_id: str, slot_id: str | None, start_minute: int, used: set[str]
) -> str:
    base = f"{task_id}@{slot_id}@{_iso_from_minute(start_minute)}"
    candidate = base
    suffix = 2
    while candidate in used:
        candidate = f"{base}#{suffix}"
        suffix += 1
    used.add(candidate)
    return candidate


def _build_diff(
    original_blocks: list[_PlanBlock], candidate_blocks: list[dict[str, Any]]
) -> dict[str, list[str]]:
    original_by_id = {block.block_id: block for block in original_blocks}
    candidate_by_id = {block["block_id"]: block for block in candidate_blocks}
    moved: list[str] = []
    added: list[str] = []
    removed: list[str] = []
    unchanged_locked: list[str] = []
    for identifier in sorted(candidate_by_id):
        candidate = candidate_by_id[identifier]
        original = original_by_id.get(identifier)
        if original is None:
            added.append(identifier)
            continue
        if original.locked:
            unchanged_locked.append(identifier)
        else:
            candidate_start = _minute_from_datetime(
                _parse_datetime(candidate["start"], "candidate.start")
            )
            candidate_end = _minute_from_datetime(
                _parse_datetime(candidate["end"], "candidate.end")
            )
            if candidate_start != original.start or candidate_end != original.end:
                moved.append(identifier)
    for identifier in sorted(original_by_id):
        if identifier not in candidate_by_id:
            removed.append(identifier)
    return {
        "moved": sorted(moved),
        "added": sorted(added),
        "removed": sorted(removed),
        "unchanged_locked": sorted(unchanged_locked),
    }


def _replan_plan(
    saved_plan: Any,
    locked_block_ids: Any,
    busy_intervals: Any,
    deadline: Any,
) -> dict[str, Any]:
    deadline_dt = _parse_datetime(deadline, "deadline")
    deadline_minute = _minute_from_datetime(deadline_dt)
    busy_periods = _parse_busy_intervals(busy_intervals)
    locked_ids = _parse_locked_block_ids(locked_block_ids)
    option = _extract_option(saved_plan)
    blocks = _parse_plan_blocks(option, locked_ids)

    base_windows = _base_windows(deadline_dt)
    available = _available_windows(base_windows, busy_periods)
    capacity = sum(window.minutes for window in available)
    demand = sum(block.minutes for block in blocks)
    gap = max(0, demand - capacity)
    slots = [
        {"slot_id": window.slot_id, "start": window.start, "end": window.end}
        for window in available
    ]
    all_slot_ids = [window.slot_id for window in available]

    locked_blocks = [block for block in blocks if block.locked]
    conflicts = _conflict_details(locked_blocks, busy_periods)
    if conflicts:
        reasons = [
            (
                f"锁定块 {conflict['block_id']} 与忙碌时段 "
                f"“{conflict['busy_label']}”（{conflict['busy_start']}–{conflict['busy_end']}）"
                "硬冲突；锁定块不会被移动、解锁或删减。"
            )
            for conflict in conflicts
        ]
        return _result("conflict", reasons=reasons, conflicts=conflicts)

    fixed_windows: dict[str, _Window] = {}
    locked_outside: list[str] = []
    for block in blocks:
        window = _containing_window(block, available)
        if window is not None:
            fixed_windows[block.block_id] = window
        elif block.locked:
            locked_outside.append(block.block_id)
    if locked_outside:
        reasons = [
            f"锁定块 {identifier} 不在更新后的可用窗口或截止范围内，且不能被移动。"
            for identifier in sorted(locked_outside)
        ]
        if gap > 0:
            reasons.append(
                f"需求 {demand} 分钟，更新后可用 {capacity} 分钟，缺口 {gap} 分钟。"
            )
        return _result("infeasible", reasons=reasons, gap_minutes=gap)

    affected: list[_PlanBlock] = []
    fixed: list[_PlanBlock] = []
    for block in sorted(blocks, key=lambda item: (item.original_index, item.block_id)):
        if block.locked:
            fixed.append(block)
            continue
        if (
            _overlaps_busy(block, busy_periods)
            or block.end > deadline_minute
            or block.block_id not in fixed_windows
        ):
            affected.append(block)
        else:
            fixed.append(block)

    tasks: dict[str, dict[str, Any]] = {}
    frozen: list[dict[str, Any]] = []
    metas: dict[str, _TaskMeta] = {}
    for index, block in enumerate(fixed):
        task_key = f"fixed-{index:06d}"
        window = fixed_windows[block.block_id]
        slot_id = _fixed_slot_id(block, available, window)
        tasks[task_key] = {
            "minutes": block.minutes,
            "slots": [slot_id],
            "min_block": block.minutes,
            "splittable": False,
            "depends_on": [],
            "deadline": deadline_minute,
        }
        frozen.append(
            {
                "task_id": task_key,
                "start": block.start,
                "end": block.end,
                "slot_id": slot_id,
                "locked": True,
            }
        )
        metas[task_key] = _TaskMeta(block=block, affected=False)

    for index, block in enumerate(affected):
        task_key = f"affected-{index:06d}"
        tasks[task_key] = {
            "minutes": block.minutes,
            "slots": all_slot_ids,
            "min_block": block.minutes,
            "splittable": False,
            "depends_on": [],
            "deadline": deadline_minute,
        }
        metas[task_key] = _TaskMeta(block=block, affected=True)

    result = solve(tasks, slots, frozen, ("deadline", "task_id"), 1000)
    used_solver = "whole-block"
    if result.status != FEASIBLE and gap == 0 and affected:
        split_tasks = copy.deepcopy(tasks)
        for index in range(len(affected)):
            task_key = f"affected-{index:06d}"
            split_tasks[task_key]["min_block"] = 1
            split_tasks[task_key]["splittable"] = True
        result = solve(split_tasks, slots, frozen, ("deadline", "task_id"), 1000)
        used_solver = "split-fallback"

    if result.status != FEASIBLE:
        diagnostics = list(result.diagnostics)
        if gap > 0:
            reasons = [
                f"容量不足：需求 {demand} 分钟，更新后可用 {capacity} 分钟，缺口 {gap} 分钟。"
            ]
        else:
            reasons = [f"排程器未能生成可行重排：{result.reason or result.status.value}。"]
            reasons.extend(diagnostics)
        return _result("infeasible", reasons=reasons, gap_minutes=gap)

    grouped: dict[str, list[Block]] = {task_key: [] for task_key in metas}
    for block in result.blocks:
        grouped.setdefault(block.task_id, []).append(block)

    candidate_entries: list[tuple[int, int, str, dict[str, Any]]] = []
    used_ids = {block.block_id for block in blocks}
    for task_key, meta in metas.items():
        placed = sorted(
            grouped.get(task_key, []),
            key=lambda item: (item.start, item.end, item.slot_id or ""),
        )
        if not placed:
            raise _InvalidInput([f"内部校验失败：任务 {task_key} 未生成重排块"])
        if not meta.affected:
            if len(placed) != 1:
                raise _InvalidInput([f"内部校验失败：固定块 {meta.block.block_id} 被拆分"])
            placed_block = placed[0]
            window = fixed_windows[meta.block.block_id]
            slot_id = _fixed_slot_id(meta.block, available, window)
            start_minute, end_minute, rendered = _render_block(
                block=meta.block,
                slot_id=slot_id,
                start=meta.block.start,
                end=meta.block.end,
                locked=meta.block.locked,
                identifier=meta.block.block_id,
                preserve_original_times=True,
            )
            candidate_entries.append((start_minute, end_minute, task_key, rendered))
            continue
        for piece_index, placed_block in enumerate(placed):
            if piece_index == 0:
                identifier = meta.block.block_id
            else:
                identifier = _derive_candidate_id(
                    meta.block.task_id,
                    placed_block.slot_id,
                    placed_block.start,
                    used_ids,
                )
            start_minute, end_minute, rendered = _render_block(
                block=meta.block,
                slot_id=placed_block.slot_id,
                start=placed_block.start,
                end=placed_block.end,
                locked=False,
                identifier=identifier,
                preserve_original_times=False,
            )
            candidate_entries.append((start_minute, end_minute, task_key, rendered))

    candidate_entries.sort(
        key=lambda item: (
            item[0],
            item[1],
            item[3]["task_id"],
            item[3]["slot_id"] or "",
            item[3]["block_id"],
        )
    )
    candidate = [item[3] for item in candidate_entries]
    candidate_ids = [block["block_id"] for block in candidate]
    if len(candidate_ids) != len(set(candidate_ids)):
        raise _InvalidInput(["内部校验失败：重排结果存在重复 block_id"])

    validate_tasks: dict[str, dict[str, Any]] = {}
    for task_key, meta in metas.items():
        if meta.affected:
            allowed_slots = all_slot_ids
        else:
            window = fixed_windows[meta.block.block_id]
            allowed_slots = [_fixed_slot_id(meta.block, available, window)]
        validate_tasks[task_key] = {
            "minutes": meta.block.minutes,
            "slots": allowed_slots,
            "min_block": 1 if meta.affected else meta.block.minutes,
            "splittable": meta.affected,
            "depends_on": [],
            "deadline": deadline_minute,
        }
    task_key_by_block_id = {
        meta.block.block_id: task_key for task_key, meta in metas.items()
    }
    validate_locked = [
        {
            "task_id": task_key_by_block_id[block.block_id],
            "start": block.start,
            "end": block.end,
            "slot_id": _fixed_slot_id(block, available, fixed_windows[block.block_id]),
        }
        for block in locked_blocks
    ]
    validation_blocks = [
        {
            "task_id": task_key,
            "start": start_minute,
            "end": end_minute,
            "slot_id": rendered["slot_id"],
            "locked": rendered["locked"],
        }
        for start_minute, end_minute, task_key, rendered in candidate_entries
    ]

    violations = validate(
        {"tasks": validate_tasks, "slots": slots, "locked": validate_locked},
        validation_blocks,
    )
    if violations:
        raise _InvalidInput(
            ["重排结果未通过独立校验：" + "；".join(violation.message for violation in violations)]
        )

    if sum(block["minutes"] for block in candidate) != demand:
        raise _InvalidInput(["内部校验失败：重排前后总时长不守恒"])
    for block in candidate:
        start = _minute_from_datetime(_parse_datetime(block["start"], "candidate.start"))
        end = _minute_from_datetime(_parse_datetime(block["end"], "candidate.end"))
        if end > deadline_minute:
            raise _InvalidInput([f"内部校验失败：块 {block['block_id']} 超过截止时间"])
        if any(start < period.end and period.start < end for period in busy_periods):
            raise _InvalidInput([f"内部校验失败：块 {block['block_id']} 与忙碌时段重叠"])
    for block in locked_blocks:
        candidate_by_id = {item["block_id"]: item for item in candidate}
        rendered = candidate_by_id.get(block.block_id)
        if rendered is None or not rendered["locked"]:
            raise _InvalidInput([f"内部校验失败：锁定块 {block.block_id} 未保持不变"])

    diff = _build_diff(blocks, candidate)
    reasons = [
        (
            f"已重排 {len(affected)} 个受影响块（策略：{used_solver}），"
            f"保留 {len(fixed)} 个固定块，总时长 {demand} 分钟守恒。"
        )
    ]
    return _result("feasible", candidate=candidate, diff=diff, reasons=reasons, gap_minutes=0)


def replan_plan(
    saved_plan: Any,
    locked_block_ids: Any,
    busy_intervals: Any,
    deadline: Any,
) -> dict[str, Any]:
    """Replan affected blocks without mutating inputs or raising bare exceptions."""

    try:
        return _replan_plan(saved_plan, locked_block_ids, busy_intervals, deadline)
    except _InvalidInput as exc:
        return _invalid(exc.reasons)
    except Exception as exc:
        return _invalid([f"内部校验异常：{type(exc).__name__}: {exc}"])


__all__ = ["block_id", "replan_plan"]
