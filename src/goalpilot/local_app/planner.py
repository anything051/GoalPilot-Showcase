"""Plan adapter for the local GoalPilot workspace.

The adapter turns the short local-app input (goal, minutes, deadline, busy
periods) into available windows and calls the existing deterministic scheduler
and independent validator. It does not implement a second scheduling algorithm.
"""

from __future__ import annotations

import copy
import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from goalpilot.schedule import FEASIBLE, Block, solve
from goalpilot.validate import validate


APP_TIMEZONE_NAME = "Asia/Shanghai"
APP_TZ = ZoneInfo(APP_TIMEZONE_NAME)
CONTRACT_VERSION = 1
SOLVER_NAME = "goalpilot.schedule.solve + goalpilot.validate.validate"
DAY_KEYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
DAY_LABELS = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")
BASE_START = time(9, 0)
BASE_END = time(11, 0)
MAX_GOAL_LENGTH = 120
MAX_WEEK_MINUTES = 7 * 24 * 60
MAX_BUSY_LABEL_LENGTH = 80


@dataclass(frozen=True)
class _BusyPeriod:
    start_minute: int
    end_minute: int
    label: str


@dataclass(frozen=True)
class _Window:
    slot_id: str
    day_index: int
    start_minute: int
    end_minute: int

    @property
    def minutes(self) -> int:
        return self.end_minute - self.start_minute


@dataclass(frozen=True)
class _NormalizedInput:
    goal: str
    total_minutes: int
    deadline: datetime
    busy: tuple[_BusyPeriod, ...]
    week_start: date

    def to_dict(self) -> dict[str, Any]:
        return {
            "goal": self.goal,
            "total_minutes": self.total_minutes,
            "deadline": self.deadline.isoformat(timespec="seconds"),
            "busy": [
                {
                    "start": _iso_from_minute(period.start_minute),
                    "end": _iso_from_minute(period.end_minute),
                    "label": period.label,
                }
                for period in self.busy
            ],
        }


class PlanInputError(ValueError):
    """Raised when local-app input fails field validation."""

    def __init__(self, issues: Sequence[Mapping[str, str]]) -> None:
        self.issues = tuple(dict(issue) for issue in issues)
        super().__init__(self.issues[0]["message"] if self.issues else "invalid input")


def _sample_input(*, total_minutes: int) -> dict[str, Any]:
    return {
        "goal": "完成本周面试准备与毕设推进",
        "total_minutes": total_minutes,
        "deadline": "2027-01-01T11:00",
        "busy": [
            {
                "start": "2026-12-28T09:00",
                "end": "2026-12-28T10:00",
                "label": "面试",
            },
            {
                "start": "2026-12-30T09:00",
                "end": "2026-12-30T11:00",
                "label": "课程答辩",
            },
        ],
    }


def sample_input() -> dict[str, Any]:
    """Return a feasible synthetic sample (300 demand / 420 capacity)."""

    return copy.deepcopy(_sample_input(total_minutes=300))


def gap_sample_input() -> dict[str, Any]:
    """Return the AG-aligned synthetic gap sample (600 / 420 / 180)."""

    return copy.deepcopy(_sample_input(total_minutes=600))


def _issue(field: str, message: str, next_step: str) -> dict[str, str]:
    return {"field": field, "message": message, "next_step": next_step}


def _parse_datetime(value: Any, field_name: str, example: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name}不能为空（示例：{example}）")
    text = value.strip()
    if "T" not in text and " " not in text:
        raise ValueError(f"{field_name}需包含日期与时分（示例：{example}）")
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field_name}不是有效的 ISO 8601 日期时间") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        parsed = parsed.replace(tzinfo=APP_TZ)
    if parsed.second or parsed.microsecond:
        raise ValueError(f"{field_name}只支持整分钟精度")
    return parsed.astimezone(APP_TZ)


def _parse_total_minutes(value: Any) -> int:
    if isinstance(value, bool):
        raise ValueError("总时长必须是正整数（分钟）")
    if isinstance(value, int):
        total = value
    elif isinstance(value, str) and value.strip().isdigit():
        total = int(value.strip())
    else:
        raise ValueError("总时长必须是正整数（分钟）")
    if total <= 0:
        raise ValueError("总时长必须大于 0 分钟")
    if total > MAX_WEEK_MINUTES:
        raise ValueError(f"总时长不能超过一周（{MAX_WEEK_MINUTES} 分钟）")
    return total


def normalize_input(raw: Any) -> _NormalizedInput:
    """Validate and normalize local-app input, collecting all field issues."""

    if not isinstance(raw, Mapping):
        raise PlanInputError(
            (
                _issue(
                    "input",
                    "输入必须是 JSON 对象",
                    "请提交包含 goal、total_minutes、deadline、busy 的对象。",
                ),
            )
        )

    issues: list[dict[str, str]] = []

    goal_raw = raw.get("goal")
    goal = ""
    if not isinstance(goal_raw, str) or not goal_raw.strip():
        issues.append(
            _issue("goal", "目标不能为空", "请填写一个明确的本周目标后重新生成。")
        )
    else:
        goal = " ".join(goal_raw.split())
        if len(goal) > MAX_GOAL_LENGTH:
            issues.append(
                _issue(
                    "goal",
                    f"目标不能超过 {MAX_GOAL_LENGTH} 个字符",
                    "请缩短目标描述后重新生成。",
                )
            )

    total_minutes: int | None = None
    try:
        total_minutes = _parse_total_minutes(raw.get("total_minutes"))
    except ValueError as exc:
        issues.append(
            _issue(
                "total_minutes",
                str(exc),
                "请输入 1 到 10080 之间的整数分钟。",
            )
        )

    deadline: datetime | None = None
    try:
        deadline = _parse_datetime(
            raw.get("deadline"), "截止时间", "2027-01-01T11:00"
        )
    except ValueError as exc:
        issues.append(
            _issue(
                "deadline",
                str(exc),
                "请填写有效日期时间，例如 2027-01-01T11:00（默认按 Asia/Shanghai 解释）。",
            )
        )

    busy: list[_BusyPeriod] = []
    busy_raw = raw.get("busy", [])
    if busy_raw is None:
        busy_raw = []
    if not isinstance(busy_raw, list):
        issues.append(
            _issue(
                "busy",
                "忙碌时段必须是列表",
                "请使用包含 start、end、label 的对象列表。",
            )
        )
    else:
        for index, item in enumerate(busy_raw):
            field_prefix = f"busy[{index}]"
            if not isinstance(item, Mapping):
                issues.append(
                    _issue(
                        field_prefix,
                        "忙碌时段条目必须是对象",
                        "请为每条忙碌时段填写 start、end 与可选 label。",
                    )
                )
                continue
            start: datetime | None = None
            end: datetime | None = None
            try:
                start = _parse_datetime(
                    item.get("start"), f"忙碌时段 {index + 1} 开始时间", "2026-12-28T09:00"
                )
            except ValueError as exc:
                issues.append(
                    _issue(
                        f"{field_prefix}.start",
                        str(exc),
                        "请填写忙碌开始时间，例如 2026-12-28T09:00。",
                    )
                )
            try:
                end = _parse_datetime(
                    item.get("end"), f"忙碌时段 {index + 1} 结束时间", "2026-12-28T10:00"
                )
            except ValueError as exc:
                issues.append(
                    _issue(
                        f"{field_prefix}.end",
                        str(exc),
                        "请填写忙碌结束时间，例如 2026-12-28T10:00。",
                    )
                )
            if start is not None and end is not None and end <= start:
                issues.append(
                    _issue(
                        field_prefix,
                        "忙碌时段的结束时间必须晚于开始时间",
                        "请调整该忙碌时段，或删除无效条目。",
                    )
                )
                continue

            label_raw = item.get("label", "忙碌")
            if label_raw is None:
                label = "忙碌"
            elif not isinstance(label_raw, str):
                issues.append(
                    _issue(
                        f"{field_prefix}.label",
                        "忙碌标签必须是文本",
                        "请填写简短标签，或留空使用“忙碌”。",
                    )
                )
                continue
            else:
                label = " ".join(label_raw.split()) or "忙碌"
                if len(label) > MAX_BUSY_LABEL_LENGTH:
                    issues.append(
                        _issue(
                            f"{field_prefix}.label",
                            f"忙碌标签不能超过 {MAX_BUSY_LABEL_LENGTH} 个字符",
                            "请缩短标签后重新生成。",
                        )
                    )
                    continue

            if start is not None and end is not None:
                busy.append(
                    _BusyPeriod(
                        start_minute=_minute_from_datetime(start),
                        end_minute=_minute_from_datetime(end),
                        label=label,
                    )
                )

    if issues or total_minutes is None or deadline is None:
        raise PlanInputError(issues)

    week_start = deadline.date() - timedelta(days=deadline.weekday())
    return _NormalizedInput(
        goal=goal,
        total_minutes=total_minutes,
        deadline=deadline,
        busy=tuple(busy),
        week_start=week_start,
    )


def _minute_from_datetime(value: datetime) -> int:
    return int(value.timestamp() // 60)


def _iso_from_minute(value: int) -> str:
    return datetime.fromtimestamp(value * 60, tz=APP_TZ).isoformat(timespec="seconds")


def _display_from_minute(value: int) -> str:
    return datetime.fromtimestamp(value * 60, tz=APP_TZ).strftime("%Y-%m-%d %H:%M")


def _merge_intervals(intervals: Sequence[tuple[int, int]]) -> list[tuple[int, int]]:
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
    start: int, end: int, blocked: Sequence[tuple[int, int]]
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


def _base_windows(normalized: _NormalizedInput) -> list[_Window]:
    deadline_minute = _minute_from_datetime(normalized.deadline)
    windows: list[_Window] = []
    for day_index in range(5):
        day = normalized.week_start + timedelta(days=day_index)
        start = datetime.combine(day, BASE_START, tzinfo=APP_TZ)
        end = datetime.combine(day, BASE_END, tzinfo=APP_TZ)
        start_minute = _minute_from_datetime(start)
        end_minute = min(_minute_from_datetime(end), deadline_minute)
        if end_minute <= start_minute:
            continue
        windows.append(
            _Window(
                slot_id=f"{DAY_KEYS[day_index]}-1",
                day_index=day_index,
                start_minute=start_minute,
                end_minute=end_minute,
            )
        )
    return windows


def _available_windows(
    base: Sequence[_Window], busy: Sequence[_BusyPeriod]
) -> list[_Window]:
    blocked = _merge_intervals(
        [(period.start_minute, period.end_minute) for period in busy]
    )
    available: list[_Window] = []
    for base_window in base:
        pieces = _subtract_intervals(
            base_window.start_minute, base_window.end_minute, blocked
        )
        for index, (start, end) in enumerate(pieces, start=1):
            available.append(
                _Window(
                    slot_id=f"{DAY_KEYS[base_window.day_index]}-{index}",
                    day_index=base_window.day_index,
                    start_minute=start,
                    end_minute=end,
                )
            )
    return available


def _busy_overlap(
    base: Sequence[_Window], period: _BusyPeriod
) -> int:
    return sum(
        max(
            0,
            min(period.end_minute, window.end_minute)
            - max(period.start_minute, window.start_minute),
        )
        for window in base
    )


def _busy_payload(
    normalized: _NormalizedInput, base: Sequence[_Window]
) -> list[dict[str, Any]]:
    payload: list[dict[str, Any]] = []
    for period in normalized.busy:
        overlap = _busy_overlap(base, period)
        payload.append(
            {
                "start": _iso_from_minute(period.start_minute),
                "end": _iso_from_minute(period.end_minute),
                "label": period.label,
                "affects_plan": overlap > 0,
                "overlap_minutes": overlap,
            }
        )
    return payload


def _windows_payload(
    windows: Sequence[_Window], week_start: date
) -> list[dict[str, Any]]:
    return [
        {
            "slot_id": window.slot_id,
            "day_index": window.day_index,
            "day": DAY_LABELS[window.day_index],
            "date": (week_start + timedelta(days=window.day_index)).isoformat(),
            "start": _iso_from_minute(window.start_minute),
            "end": _iso_from_minute(window.end_minute),
            "minutes": window.minutes,
        }
        for window in windows
    ]


def _balanced_allocations(
    total_minutes: int, windows: Sequence[_Window]
) -> list[int]:
    allocations: list[int] = []
    remaining = total_minutes
    for index, window in enumerate(windows):
        windows_left = len(windows) - index
        if remaining <= 0:
            allocations.append(0)
            continue
        target = (remaining + windows_left - 1) // windows_left
        take = min(window.minutes, target, remaining)
        allocations.append(take)
        remaining -= take
    return allocations


def _option_payload(
    *,
    option_id: str,
    title: str,
    rationale: str,
    blocks: Sequence[Block],
    label_for_task: Mapping[str, str],
    capacity_minutes: int,
    busy_count: int,
    busy_overlap_minutes: int,
    deadline_minute: int,
    solver_status: str,
) -> dict[str, Any]:
    rendered_blocks: list[dict[str, Any]] = []
    for block in sorted(
        blocks,
        key=lambda item: (item.start, item.end, item.task_id, item.slot_id or ""),
    ):
        reasons = _block_reasons(
            block=block,
            capacity_minutes=capacity_minutes,
            busy_count=busy_count,
            busy_overlap_minutes=busy_overlap_minutes,
            deadline_minute=deadline_minute,
        )
        rendered_blocks.append(
            {
                "task_id": block.task_id,
                "label": label_for_task.get(block.task_id, block.task_id),
                "slot_id": block.slot_id,
                "start": _iso_from_minute(block.start),
                "end": _iso_from_minute(block.end),
                "minutes": block.minutes,
                "locked": block.locked,
                "reasons": reasons,
                "reason": "；".join(reason["text"] for reason in reasons),
            }
        )
    scheduled_minutes = sum(block.minutes for block in blocks)
    return {
        "option_id": option_id,
        "title": title,
        "status": "FEASIBLE",
        "rationale": rationale,
        "scheduled_minutes": scheduled_minutes,
        "blocks": rendered_blocks,
        "validation": {"violations": 0, "messages": []},
        "solver_status": solver_status,
    }


def _block_reasons(
    *,
    block: Block,
    capacity_minutes: int,
    busy_count: int,
    busy_overlap_minutes: int,
    deadline_minute: int,
) -> list[dict[str, str]]:
    if busy_count:
        conflict_text = (
            f"冲突避让：已避开 {busy_count} 个忙碌时段"
            f"（共 {busy_overlap_minutes} 分钟）。"
        )
    else:
        conflict_text = "冲突避让：当前没有忙碌时段冲突。"
    return [
        {
            "code": "capacity",
            "label": "容量",
            "text": (
                f"容量：本周可用 {capacity_minutes} 分钟，"
                f"本段安排 {block.minutes} 分钟。"
            ),
        },
        {
            "code": "deadline",
            "label": "截止",
            "text": (
                f"截止：本段结束于 {_display_from_minute(block.end)}，"
                f"不晚于 {_display_from_minute(deadline_minute)}。"
            ),
        },
        {
            "code": "conflict",
            "label": "冲突避让",
            "text": conflict_text,
        },
    ]


def _run_option(
    *,
    option_id: str,
    title: str,
    rationale: str,
    tasks: Mapping[str, Mapping[str, Any]],
    slots: Sequence[Mapping[str, Any]],
    label_for_task: Mapping[str, str],
    capacity_minutes: int,
    busy_count: int,
    busy_overlap_minutes: int,
    deadline_minute: int,
) -> tuple[dict[str, Any] | None, list[str]]:
    snapshot = {"tasks": dict(tasks), "slots": list(slots), "locked": []}
    result = solve(
        snapshot["tasks"],
        snapshot["slots"],
        snapshot["locked"],
        ("deadline", "task_id"),
        1000,
    )
    if result.status != FEASIBLE:
        return None, [result.reason or "solver did not return FEASIBLE"]
    violations = validate(snapshot, result.blocks)
    if violations:
        return None, [violation.message for violation in violations]
    payload = _option_payload(
        option_id=option_id,
        title=title,
        rationale=rationale,
        blocks=result.blocks,
        label_for_task=label_for_task,
        capacity_minutes=capacity_minutes,
        busy_count=busy_count,
        busy_overlap_minutes=busy_overlap_minutes,
        deadline_minute=deadline_minute,
        solver_status=result.status.value,
    )
    return payload, []


def _invalid_payload(issues: Sequence[Mapping[str, str]]) -> dict[str, Any]:
    return {
        "contract_version": CONTRACT_VERSION,
        "ok": False,
        "status": "invalid",
        "errors": [dict(issue) for issue in issues],
        "message": "输入有误，尚未生成计划。",
        "next_step": "请按字段提示修正后重新生成。",
        "options": [],
        "gap_minutes": None,
    }


def _base_payload(
    normalized: _NormalizedInput,
    available: Sequence[_Window],
    busy_payload: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    capacity_minutes = sum(window.minutes for window in available)
    gap_minutes = max(0, normalized.total_minutes - capacity_minutes)
    busy_overlap_minutes = sum(int(item["overlap_minutes"]) for item in busy_payload)
    return {
        "contract_version": CONTRACT_VERSION,
        "goal": normalized.goal,
        "demand_minutes": normalized.total_minutes,
        "capacity_minutes": capacity_minutes,
        "gap_minutes": gap_minutes,
        "deadline": normalized.deadline.isoformat(timespec="seconds"),
        "week_start": normalized.week_start.isoformat(),
        "timezone": APP_TIMEZONE_NAME,
        "available_windows": _windows_payload(available, normalized.week_start),
        "busy": [dict(item) for item in busy_payload],
        "busy_overlap_minutes": busy_overlap_minutes,
        "input": normalized.to_dict(),
    }


def _plan_for_input(normalized: _NormalizedInput) -> dict[str, Any]:
    base = _base_windows(normalized)
    available = _available_windows(base, normalized.busy)
    busy_payload = _busy_payload(normalized, base)
    payload = _base_payload(normalized, available, busy_payload)

    if normalized.total_minutes > payload["capacity_minutes"]:
        gap = payload["gap_minutes"]
        payload.update(
            {
                "ok": False,
                "status": "infeasible",
                "reason": "capacity_shortage",
                "options": [],
                "single_option_reason": None,
                "message": (
                    f"不可行：需求 {normalized.total_minutes} 分钟，"
                    f"本周可用 {payload['capacity_minutes']} 分钟，缺口 {gap} 分钟。"
                ),
                "next_step": (
                    f"将总时长减少至少 {gap} 分钟、减少忙碌时段或延长截止时间后重新生成。"
                ),
                "solver": {
                    "name": SOLVER_NAME,
                    "objectives": ["deadline", "task_id"],
                    "status": "NOT_RUN_CAPACITY_SHORTAGE",
                },
            }
        )
        return payload

    slots = [
        {
            "slot_id": window.slot_id,
            "start": window.start_minute,
            "end": window.end_minute,
        }
        for window in available
    ]
    deadline_minute = _minute_from_datetime(normalized.deadline)
    all_slot_ids = [window.slot_id for window in available]
    frontload_tasks = {
        "goal": {
            "minutes": normalized.total_minutes,
            "slots": all_slot_ids,
            "min_block": 1,
            "splittable": True,
            "depends_on": [],
            "deadline": deadline_minute,
        }
    }
    frontload, frontload_errors = _run_option(
        option_id="frontload",
        title="方案 A · 早段优先",
        rationale="按截止时间与可用窗口从左到右安排，优先使用最早可用时段。",
        tasks=frontload_tasks,
        slots=slots,
        label_for_task={"goal": "目标推进"},
        capacity_minutes=payload["capacity_minutes"],
        busy_count=len(normalized.busy),
        busy_overlap_minutes=payload["busy_overlap_minutes"],
        deadline_minute=deadline_minute,
    )
    if frontload is None:
        payload.update(
            {
                "ok": False,
                "status": "error",
                "reason": "solver_failed",
                "options": [],
                "single_option_reason": None,
                "message": "排程器未能生成通过独立校验的方案。",
                "next_step": "请调整总时长、截止时间或忙碌时段后重试。",
                "solver": {
                    "name": SOLVER_NAME,
                    "objectives": ["deadline", "task_id"],
                    "status": "FAILED",
                    "errors": frontload_errors,
                },
            }
        )
        return payload

    allocations = _balanced_allocations(normalized.total_minutes, available)
    balanced_tasks: dict[str, dict[str, Any]] = {}
    balanced_labels: dict[str, str] = {}
    for index, (window, minutes) in enumerate(zip(available, allocations), start=1):
        if minutes <= 0:
            continue
        task_id = f"spread-{index:02d}"
        balanced_tasks[task_id] = {
            "minutes": minutes,
            "slots": [window.slot_id],
            "min_block": 1,
            "splittable": True,
            "depends_on": [],
            "deadline": deadline_minute,
        }
        balanced_labels[task_id] = f"均衡推进 {index}"

    balanced, balanced_errors = _run_option(
        option_id="balanced",
        title="方案 B · 分窗均衡",
        rationale="把需求按全部可用窗口均衡分配，降低单日集中度。",
        tasks=balanced_tasks,
        slots=slots,
        label_for_task=balanced_labels,
        capacity_minutes=payload["capacity_minutes"],
        busy_count=len(normalized.busy),
        busy_overlap_minutes=payload["busy_overlap_minutes"],
        deadline_minute=deadline_minute,
    )

    options = [frontload]
    single_option_reason: str | None = None
    if balanced is not None:
        frontload_occupancy = sorted(
            (block["start"], block["end"]) for block in frontload["blocks"]
        )
        balanced_occupancy = sorted(
            (block["start"], block["end"]) for block in balanced["blocks"]
        )
        if balanced_occupancy != frontload_occupancy:
            options.append(balanced)
        elif len(available) == 1:
            single_option_reason = "当前截止范围内只有一个可用窗口，无法形成不同的可行安排。"
        elif normalized.total_minutes == payload["capacity_minutes"]:
            single_option_reason = (
                "需求恰好等于全部可用容量，所有可用窗口都必须占满，因此只有一个可行安排。"
            )
        else:
            single_option_reason = "当前可用窗口不足以形成与早段优先不同的可行占用，因此只有一个可行安排。"
    elif len(available) == 1:
        single_option_reason = "当前截止范围内只有一个可用窗口，无法形成不同的可行安排。"
    else:
        single_option_reason = (
            "分窗均衡方案未通过现有排程或独立校验，当前只有一个可行安排："
            + "；".join(balanced_errors)
        )

    if len(options) == 1:
        message = f"已生成 1 个可行方案：{single_option_reason}"
        next_step = "可确认保存该方案；也可修改输入后重新生成。"
    else:
        message = f"已生成 {len(options)} 个可行方案，请比较后确认或拒绝。"
        next_step = "选择方案并确认保存；也可拒绝后修改输入重新生成。"

    payload.update(
        {
            "ok": True,
            "status": "feasible",
            "reason": "all_tasks_scheduled",
            "options": options,
            "single_option_reason": single_option_reason,
            "message": message,
            "next_step": next_step,
            "solver": {
                "name": SOLVER_NAME,
                "objectives": ["deadline", "task_id"],
                "limit_ms": 1000,
                "status": "FEASIBLE",
            },
        }
    )
    return payload


def build_plan(raw: Any) -> dict[str, Any]:
    """Build an explainable weekly plan from local-app input.

    Invalid input returns ``status=invalid`` rather than raising. Capacity
    shortage returns ``status=infeasible`` with an explicit gap in minutes.
    """

    try:
        normalized = normalize_input(raw)
    except PlanInputError as exc:
        return _invalid_payload(exc.issues)
    return _plan_for_input(normalized)


def state_revision(state: Any) -> str:
    """Return a deterministic revision for the saved plan portion of state."""

    if not isinstance(state, Mapping):
        return "rev-empty"
    raw_locks = state.get("locked_block_ids")
    normalized_locks = (
        sorted({item for item in raw_locks if isinstance(item, str) and item})
        if isinstance(raw_locks, list)
        else []
    )
    material = {
        "input": state.get("input"),
        "plan": state.get("plan"),
        "selected_option_id": state.get("selected_option_id"),
        "locked_block_ids": normalized_locks,
    }
    encoded = json.dumps(
        material,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    ).encode("utf-8")
    return "rev-" + hashlib.sha256(encoded).hexdigest()[:16]


def _empty_replan_result(status: str, reasons: Sequence[str]) -> dict[str, Any]:
    return {
        "status": status,
        "candidate": None,
        "diff": {"moved": [], "added": [], "removed": [], "unchanged_locked": []},
        "reasons": [str(reason) for reason in reasons],
        "gap_minutes": 0,
        "conflicts": [],
    }


def build_replan_plan(
    raw_input: Any,
    replan_result: Mapping[str, Any],
    *,
    selected_option_id: str = "replan",
) -> dict[str, Any]:
    """Wrap a feasible replan candidate in the normal local-app plan shape."""

    normalized = normalize_input(raw_input)
    if not isinstance(replan_result, Mapping) or replan_result.get("status") != "feasible":
        raise ValueError("只有 feasible 的重排结果可以生成提案计划")
    candidate = replan_result.get("candidate")
    if not isinstance(candidate, list) or not candidate:
        raise ValueError("重排结果缺少可行块列表")

    base = _base_windows(normalized)
    available = _available_windows(base, normalized.busy)
    busy_payload = _busy_payload(normalized, base)
    payload = _base_payload(normalized, available, busy_payload)
    deadline_minute = _minute_from_datetime(normalized.deadline)
    capacity_minutes = int(payload["capacity_minutes"])
    busy_overlap_minutes = int(payload["busy_overlap_minutes"])
    busy_count = len(normalized.busy)

    rendered_blocks: list[dict[str, Any]] = []
    for raw_block in candidate:
        if not isinstance(raw_block, Mapping):
            raise ValueError("重排结果中的块必须是对象")
        task_id = raw_block.get("task_id")
        block_id_value = raw_block.get("block_id")
        slot_id = raw_block.get("slot_id")
        start = raw_block.get("start")
        end = raw_block.get("end")
        minutes = raw_block.get("minutes")
        if not isinstance(task_id, str) or not task_id:
            raise ValueError("重排结果块缺少 task_id")
        if not isinstance(block_id_value, str) or not block_id_value:
            raise ValueError("重排结果块缺少 block_id")
        if not isinstance(slot_id, str) or not slot_id:
            raise ValueError("重排结果块缺少 slot_id")
        if not isinstance(start, str) or not isinstance(end, str):
            raise ValueError("重排结果块缺少起止时间")
        if isinstance(minutes, bool) or not isinstance(minutes, int) or minutes <= 0:
            raise ValueError("重排结果块 minutes 必须是正整数")

        block = Block(
            task_id=task_id,
            start=_minute_from_datetime(_parse_datetime(start, "重排块开始时间", "2026-12-28T09:00")),
            end=_minute_from_datetime(_parse_datetime(end, "重排块结束时间", "2026-12-28T10:00")),
            slot_id=slot_id,
            locked=bool(raw_block.get("locked", False)),
        )
        reasons = _block_reasons(
            block=block,
            capacity_minutes=capacity_minutes,
            busy_count=busy_count,
            busy_overlap_minutes=busy_overlap_minutes,
            deadline_minute=deadline_minute,
        )
        rendered_blocks.append(
            {
                "task_id": task_id,
                "block_id": block_id_value,
                "label": str(raw_block.get("label") or task_id),
                "slot_id": slot_id,
                "start": start,
                "end": end,
                "minutes": minutes,
                "locked": bool(raw_block.get("locked", False)),
                "reasons": reasons,
                "reason": "；".join(reason["text"] for reason in reasons),
            }
        )

    option = {
        "option_id": selected_option_id,
        "title": "方案 R · 冲突重排",
        "status": "FEASIBLE",
        "rationale": "保留锁定块与未受影响块，只移动受忙碌或截止变化影响的块。",
        "scheduled_minutes": sum(block["minutes"] for block in rendered_blocks),
        "blocks": rendered_blocks,
        "validation": {"violations": 0, "messages": []},
        "solver_status": "REPLAN_FEASIBLE",
        "diff": copy.deepcopy(dict(replan_result.get("diff") or {})),
    }
    payload.update(
        {
            "ok": True,
            "status": "feasible",
            "reason": "replanned",
            "options": [option],
            "single_option_reason": None,
            "message": "已根据锁定块与忙碌变化生成重排提案，请确认或拒绝。",
            "next_step": "确认后写回已保存计划；拒绝则保留原已保存计划。",
            "replan": copy.deepcopy(dict(replan_result)),
            "solver": {
                "name": SOLVER_NAME,
                "objectives": ["deadline", "task_id"],
                "status": "REPLAN_FEASIBLE",
            },
        }
    )
    return payload


def plan_replan(
    saved_state: Any,
    *,
    input_snapshot: Any = None,
    locked_block_ids: Any = None,
) -> dict[str, Any]:
    """Merge input changes, run replan, and wrap feasible output as a plan."""

    from .replan import replan_plan

    if not isinstance(saved_state, Mapping):
        result = _empty_replan_result("invalid", ["缺少已保存计划，无法重排"])
        return {
            "status": "invalid",
            "input": None,
            "locked_block_ids": [],
            "replan": result,
            "plan": None,
        }

    base_input = saved_state.get("input")
    merged_input: Any = copy.deepcopy(base_input) if isinstance(base_input, Mapping) else {}
    if input_snapshot is not None:
        if not isinstance(input_snapshot, Mapping):
            result = _empty_replan_result("invalid", ["input 必须是对象"])
            return {
                "status": "invalid",
                "input": None,
                "locked_block_ids": [],
                "replan": result,
                "plan": None,
            }
        merged_input.update(copy.deepcopy(dict(input_snapshot)))

    try:
        normalized = normalize_input(merged_input)
    except PlanInputError as exc:
        reasons = [issue["message"] for issue in exc.issues]
        result = _empty_replan_result("invalid", reasons)
        return {
            "status": "invalid",
            "input": None,
            "locked_block_ids": [],
            "replan": result,
            "plan": None,
        }

    normalized_input = normalized.to_dict()
    if locked_block_ids is None:
        locks: Any = copy.deepcopy(saved_state.get("locked_block_ids", []))
    else:
        locks = copy.deepcopy(locked_block_ids)
    result = replan_plan(
        saved_state,
        locks,
        normalized_input["busy"],
        normalized_input["deadline"],
    )
    plan = None
    if result.get("status") == "feasible":
        plan = build_replan_plan(normalized_input, result)
    return {
        "status": result.get("status", "invalid"),
        "input": normalized_input,
        "locked_block_ids": sorted(locks) if isinstance(locks, list) and all(
            isinstance(item, str) for item in locks
        ) else locks,
        "replan": result,
        "plan": plan,
    }


__all__ = [
    "APP_TIMEZONE_NAME",
    "CONTRACT_VERSION",
    "PlanInputError",
    "build_replan_plan",
    "build_plan",
    "gap_sample_input",
    "normalize_input",
    "plan_replan",
    "sample_input",
    "state_revision",
]
