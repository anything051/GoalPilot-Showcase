"""Deterministic, offline feasibility scheduling.

The scheduler accepts plain dictionaries or attribute objects.  A task needs
``task_id`` and ``minutes``; optional fields are ``deadline``, ``depends_on``,
``min_block``, ``splittable`` and ``slots`` (allowed slot IDs).  Slots need an
ID plus ``start``/``end`` (or ``start``/``minutes``).  Times are integer
minutes or timezone-aware ISO-8601 minute timestamps.  Frozen entries are
locked blocks and are preserved verbatim.

The feasibility pass is deliberately greedy: ready tasks are selected by
``(deadline, task_id)`` and blocks fill available intervals from left to right.
Each task's allowed slots are treated as the union of their time intervals, so
adjacent slots form one continuous window while real time gaps remain gaps.
Only a small set of necessary conditions can prove infeasibility.  If greedy
placement fails without such a proof, the result is ``Unknown`` rather than
``Infeasible``.  ``objectives`` is accepted for the runtime contract; this
feasibility pass always keeps the required deadline/stable-ID order.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from math import inf
from time import monotonic
from typing import Any, ClassVar, Iterable, Mapping


class SolveStatus(str, Enum):
    FEASIBLE = "FEASIBLE"
    INFEASIBLE = "INFEASIBLE"
    UNKNOWN = "UNKNOWN"


FEASIBLE = SolveStatus.FEASIBLE
INFEASIBLE = SolveStatus.INFEASIBLE
UNKNOWN = SolveStatus.UNKNOWN


@dataclass(frozen=True)
class Block:
    task_id: str
    start: int
    end: int
    slot_id: str | None = None
    locked: bool = False

    @property
    def minutes(self) -> int:
        return self.end - self.start


@dataclass(frozen=True)
class SolveResult:
    blocks: tuple[Block, ...] = ()
    unscheduled: tuple[tuple[str, int], ...] = ()
    reason: str = ""
    diagnostics: tuple[str, ...] = ()
    status: ClassVar[SolveStatus] = SolveStatus.UNKNOWN

    @property
    def unscheduled_minutes(self) -> dict[str, int]:
        return dict(self.unscheduled)


@dataclass(frozen=True)
class Feasible(SolveResult):
    status: ClassVar[SolveStatus] = SolveStatus.FEASIBLE


@dataclass(frozen=True)
class Infeasible(SolveResult):
    status: ClassVar[SolveStatus] = SolveStatus.INFEASIBLE


@dataclass(frozen=True)
class Unknown(SolveResult):
    status: ClassVar[SolveStatus] = SolveStatus.UNKNOWN


@dataclass(frozen=True)
class _Task:
    task_id: str
    minutes: int
    deadline: int | None
    depends_on: tuple[str, ...]
    min_block: int
    splittable: bool
    allowed_slots: frozenset[str] | None


@dataclass(frozen=True)
class _Slot:
    slot_id: str
    start: int
    end: int


_MISSING = object()
_NO_DEFAULT = object()


class _LockedConflict(Exception):
    pass


def _field(value: Any, *names: str, default: Any = _NO_DEFAULT) -> Any:
    if isinstance(value, Mapping):
        for name in names:
            if name in value:
                return value[name]
    else:
        for name in names:
            if hasattr(value, name):
                return getattr(value, name)
    if default is _NO_DEFAULT:
        raise ValueError(f"missing field: {'/'.join(names)}")
    return default


def _minute_value(value: Any, field_name: str) -> int:
    if isinstance(value, bool):
        raise ValueError(f"{field_name} must be an integer minute or ISO-8601 time")
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)

    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            raise ValueError(f"{field_name} cannot be empty")
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError(f"{field_name} is not a valid ISO-8601 time") from exc
    else:
        raise ValueError(f"{field_name} must be an integer minute or ISO-8601 time")

    if parsed.tzinfo is None:
        raise ValueError(f"{field_name} must include a timezone")
    if parsed.second or parsed.microsecond:
        raise ValueError(f"{field_name} must use whole-minute precision")
    return int(parsed.timestamp() // 60)


def _positive_int(value: Any, field_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{field_name} must be a positive integer")
    return value


def _bool_value(value: Any, field_name: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"{field_name} must be a boolean")
    return value


def _normalize_tasks(tasks: Any) -> dict[str, _Task]:
    if tasks is None:
        return {}

    if isinstance(tasks, Mapping):
        if any(key in tasks for key in ("task_id", "id", "minutes", "duration_minutes")):
            raw_items = [(None, tasks)]
        else:
            raw_items = list(tasks.items())
    elif hasattr(tasks, "task_id") or hasattr(tasks, "id"):
        raw_items = [(None, tasks)]
    else:
        raw_items = [(None, item) for item in tasks]

    normalized: dict[str, _Task] = {}
    for index, (key, spec) in enumerate(raw_items):
        if isinstance(spec, (int, float)) and not isinstance(spec, bool):
            task_id = key
            if task_id is None:
                raise ValueError("scalar task specs require a task ID key")
            minutes_raw = spec
            deadline_raw = None
            depends_raw: Any = ()
            min_block_raw = 1
            splittable_raw = True
            allowed_raw = None
        else:
            task_id = _field(spec, "task_id", "id", default=key)
            if task_id is None:
                task_id = f"task-{index:04d}"
            minutes_raw = _field(spec, "minutes", "duration_minutes", "duration")
            deadline_raw = _field(spec, "deadline", default=None)
            depends_raw = _field(spec, "depends_on", "dependencies", default=())
            min_block_raw = _field(spec, "min_block", default=1)
            splittable_raw = _field(spec, "splittable", default=True)
            allowed_raw = _field(spec, "allowed_slots", "slots", default=None)

        task_id = str(task_id)
        if task_id in normalized:
            raise ValueError(f"duplicate task ID: {task_id}")

        if isinstance(depends_raw, str):
            dependencies = (depends_raw,)
        elif depends_raw is None:
            dependencies = ()
        else:
            dependencies = tuple(sorted(str(item) for item in depends_raw))

        if allowed_raw is None:
            allowed_slots = None
        elif isinstance(allowed_raw, str):
            allowed_slots = frozenset((allowed_raw,))
        else:
            allowed_slots = frozenset(str(item) for item in allowed_raw)

        deadline = None if deadline_raw is None else _minute_value(deadline_raw, "deadline")
        normalized[task_id] = _Task(
            task_id=task_id,
            minutes=_positive_int(minutes_raw, f"task {task_id} minutes"),
            deadline=deadline,
            depends_on=dependencies,
            min_block=_positive_int(min_block_raw, f"task {task_id} min_block"),
            splittable=_bool_value(splittable_raw, f"task {task_id} splittable"),
            allowed_slots=allowed_slots,
        )

    return normalized


def _normalize_slots(slots: Any) -> list[_Slot]:
    if slots is None:
        return []

    if isinstance(slots, Mapping):
        if "start" in slots or "begin" in slots:
            raw_items = [(None, slots)]
        else:
            raw_items = list(slots.items())
    elif hasattr(slots, "start") or hasattr(slots, "begin"):
        raw_items = [(None, slots)]
    else:
        raw_items = [(None, item) for item in slots]

    normalized: list[_Slot] = []
    seen: set[str] = set()
    for index, (key, spec) in enumerate(raw_items):
        if isinstance(spec, _Slot):
            slot = spec
        elif isinstance(spec, (tuple, list)):
            if len(spec) == 3:
                slot_id, start_raw, end_raw = spec
            elif len(spec) == 2:
                slot_id = key if key is not None else f"slot-{index:04d}"
                start_raw, end_raw = spec
            else:
                raise ValueError("slot tuples must be (start, end) or (slot_id, start, end)")
            slot = _Slot(
                slot_id=str(slot_id),
                start=_minute_value(start_raw, "slot start"),
                end=_minute_value(end_raw, "slot end"),
            )
        else:
            slot_id = _field(spec, "slot_id", "id", default=key)
            if slot_id is None:
                slot_id = f"slot-{index:04d}"
            start_raw = _field(spec, "start", "begin")
            end_raw = _field(spec, "end", "finish", default=_MISSING)
            start = _minute_value(start_raw, f"slot {slot_id} start")
            if end_raw is _MISSING:
                duration_raw = _field(spec, "minutes", "duration")
                end = start + _positive_int(duration_raw, f"slot {slot_id} duration")
            else:
                end = _minute_value(end_raw, f"slot {slot_id} end")
            slot = _Slot(slot_id=str(slot_id), start=start, end=end)

        if slot.start >= slot.end:
            raise ValueError(f"slot {slot.slot_id} must have start < end")
        if slot.slot_id in seen:
            raise ValueError(f"duplicate slot ID: {slot.slot_id}")
        seen.add(slot.slot_id)
        normalized.append(slot)

    return normalized


def _infer_task_for_slot(slot_id: str, tasks: Mapping[str, _Task]) -> str | None:
    owners = [
        task.task_id
        for task in tasks.values()
        if task.allowed_slots is not None and slot_id in task.allowed_slots
    ]
    return owners[0] if len(owners) == 1 else None


def _iter_frozen_specs(frozen: Any) -> list[tuple[str | None, Any]]:
    if frozen is None:
        return []
    if isinstance(frozen, Mapping):
        if "blocks" in frozen:
            return [(None, item) for item in frozen["blocks"]]
        if any(key in frozen for key in ("task_id", "id", "start", "begin", "slot_id")):
            return [(None, frozen)]

        specs: list[tuple[str | None, Any]] = []
        for task_id, value in frozen.items():
            if isinstance(value, Mapping):
                if "blocks" in value:
                    specs.extend((str(task_id), item) for item in value["blocks"])
                else:
                    specs.append((str(task_id), value))
            elif isinstance(value, (list, tuple)):
                if len(value) == 2 and all(
                    isinstance(part, (int, float)) and not isinstance(part, bool)
                    for part in value
                ):
                    specs.append((str(task_id), value))
                else:
                    specs.extend((str(task_id), item) for item in value)
            else:
                specs.append((str(task_id), value))
        return specs
    return [(None, item) for item in frozen]


def _normalize_frozen(
    frozen: Any,
    tasks: Mapping[str, _Task],
    slots_by_id: Mapping[str, _Slot],
) -> list[Block]:
    blocks: list[Block] = []
    for injected_task_id, spec in _iter_frozen_specs(frozen):
        if isinstance(spec, Block):
            task_id = spec.task_id
            slot_id = spec.slot_id
            start = spec.start
            end = spec.end
        elif isinstance(spec, str):
            slot_id = spec
            slot = slots_by_id.get(slot_id)
            if slot is None:
                raise _LockedConflict(f"frozen slot {slot_id!r} is not defined")
            task_id = injected_task_id or _infer_task_for_slot(slot_id, tasks)
            if task_id is None:
                raise _LockedConflict(f"cannot infer task for frozen slot {slot_id!r}")
            start, end = slot.start, slot.end
        elif isinstance(spec, (tuple, list)):
            if len(spec) == 3:
                task_id, start_raw, end_raw = spec
                slot_id = None
            elif len(spec) == 2:
                task_id = injected_task_id
                start_raw, end_raw = spec
                slot_id = None
            else:
                raise _LockedConflict("frozen tuples must be (task_id, start, end) or (start, end)")
            if task_id is None:
                raise _LockedConflict("frozen block is missing a task ID")
            start = _minute_value(start_raw, "frozen start")
            end = _minute_value(end_raw, "frozen end")
        else:
            task_id = _field(spec, "task_id", "id", default=injected_task_id)
            slot_id = _field(spec, "slot_id", "slot", default=None)
            start_raw = _field(spec, "start", "begin", default=_MISSING)
            end_raw = _field(spec, "end", "finish", default=_MISSING)
            if slot_id is not None and (start_raw is _MISSING or end_raw is _MISSING):
                slot = slots_by_id.get(str(slot_id))
                if slot is None:
                    raise _LockedConflict(f"frozen slot {slot_id!r} is not defined")
                if start_raw is _MISSING:
                    start = slot.start
                else:
                    start = _minute_value(start_raw, "frozen start")
                if end_raw is _MISSING:
                    duration_raw = _field(spec, "minutes", "duration", default=None)
                    if duration_raw is None:
                        end = slot.end
                    else:
                        end = start + _positive_int(duration_raw, "frozen duration")
                else:
                    end = _minute_value(end_raw, "frozen end")
            else:
                if start_raw is _MISSING:
                    raise _LockedConflict("frozen block is missing start")
                start = _minute_value(start_raw, "frozen start")
                if end_raw is _MISSING:
                    duration_raw = _field(spec, "minutes", "duration")
                    end = start + _positive_int(duration_raw, "frozen duration")
                else:
                    end = _minute_value(end_raw, "frozen end")

            if task_id is None and slot_id is not None:
                task_id = _infer_task_for_slot(str(slot_id), tasks)
            if task_id is None:
                raise _LockedConflict("frozen block is missing a task ID")
            task_id = str(task_id)

        if task_id not in tasks:
            raise _LockedConflict(f"frozen block references unknown task {task_id!r}")
        if start >= end:
            raise _LockedConflict(f"frozen block for {task_id!r} has a non-positive interval")
        blocks.append(
            Block(
                task_id=task_id,
                start=start,
                end=end,
                slot_id=None if slot_id is None else str(slot_id),
                locked=True,
            )
        )
    return blocks


def _merge_intervals(intervals: Iterable[tuple[int, int]]) -> list[tuple[int, int]]:
    ordered = sorted((start, end) for start, end in intervals if start < end)
    if not ordered:
        return []
    merged: list[list[int]] = []
    for start, end in ordered:
        if not merged or start > merged[-1][1]:
            merged.append([start, end])
        elif end > merged[-1][1]:
            merged[-1][1] = end
    return [(start, end) for start, end in merged]


def _subtract_occupied(
    start: int,
    end: int,
    occupied: list[tuple[int, int]],
) -> list[tuple[int, int]]:
    gaps: list[tuple[int, int]] = []
    cursor = start
    for busy_start, busy_end in occupied:
        if busy_end <= cursor:
            continue
        if busy_start >= end:
            break
        if busy_start > cursor:
            gaps.append((cursor, min(busy_start, end)))
        cursor = max(cursor, busy_end)
        if cursor >= end:
            break
    if cursor < end:
        gaps.append((cursor, end))
    return gaps


def _interval_gaps(
    intervals: Iterable[tuple[int, int]],
    occupied: list[tuple[int, int]],
    *,
    lower: int | None = None,
    upper: int | None = None,
) -> list[tuple[int, int]]:
    gaps: list[tuple[int, int]] = []
    for interval_start, interval_end in intervals:
        start = interval_start if lower is None else max(interval_start, lower)
        end = interval_end if upper is None else min(interval_end, upper)
        if start < end:
            gaps.extend(_subtract_occupied(start, end, occupied))
    return gaps


def _allowed_intervals(task: _Task, slots: list[_Slot]) -> list[tuple[int, int]]:
    intervals = [
        (slot.start, slot.end)
        for slot in slots
        if task.allowed_slots is None or slot.slot_id in task.allowed_slots
    ]
    return _merge_intervals(intervals)


def _slot_id_for_block(
    task: _Task,
    start: int,
    end: int,
    slots: list[_Slot],
) -> str | None:
    for slot in sorted(slots, key=lambda item: (item.start, item.slot_id)):
        if task.allowed_slots is not None and slot.slot_id not in task.allowed_slots:
            continue
        if slot.start <= start and end <= slot.end:
            return slot.slot_id
    return None


def _block_inside_allowed_slot(
    task: _Task,
    block: Block,
    slots: list[_Slot],
    slots_by_id: Mapping[str, _Slot],
) -> bool:
    intervals = _allowed_intervals(task, slots)
    if not any(start <= block.start and block.end <= end for start, end in intervals):
        return False
    if block.slot_id is not None:
        slot = slots_by_id.get(block.slot_id)
        if slot is None:
            return False
        if task.allowed_slots is not None and slot.slot_id not in task.allowed_slots:
            return False
    return True


def _available_capacity(
    intervals: list[tuple[int, int]],
    occupied: list[tuple[int, int]],
    deadline: int | None,
) -> int:
    gaps = _interval_gaps(intervals, occupied, upper=deadline)
    return sum(end - start for start, end in _merge_intervals(gaps))


def _usable_capacity(
    intervals: list[tuple[int, int]],
    occupied: list[tuple[int, int]],
    deadline: int | None,
    min_block: int,
) -> int:
    gaps = _interval_gaps(intervals, occupied, upper=deadline)
    return sum(
        end - start
        for start, end in _merge_intervals(gaps)
        if end - start >= min_block
    )


def _max_contiguous_gap(
    intervals: list[tuple[int, int]],
    occupied: list[tuple[int, int]],
    deadline: int | None,
) -> int:
    gaps = _interval_gaps(intervals, occupied, upper=deadline)
    return max((end - start for start, end in gaps), default=0)


def _deadline_key(task: _Task) -> tuple[int | float, str]:
    return (task.deadline if task.deadline is not None else inf, task.task_id)


def _unscheduled_items(remaining: Mapping[str, int]) -> tuple[tuple[str, int], ...]:
    return tuple(
        sorted((task_id, minutes) for task_id, minutes in remaining.items() if minutes > 0)
    )


def _sorted_blocks(blocks: Iterable[Block]) -> tuple[Block, ...]:
    return tuple(
        sorted(
            blocks,
            key=lambda block: (
                block.start,
                block.end,
                block.task_id,
                block.slot_id or "",
                block.locked,
            ),
        )
    )


def _expired(deadline: float | None) -> bool:
    return deadline is not None and monotonic() >= deadline


def _place_task(
    task: _Task,
    remaining: int,
    slots: list[_Slot],
    occupied: list[tuple[int, int]],
    earliest_start: int | None,
    time_deadline: float | None,
) -> list[Block] | None:
    placed: list[Block] = []
    intervals = _allowed_intervals(task, slots)
    for gap_start, gap_end in _interval_gaps(
        intervals,
        occupied,
        lower=earliest_start,
        upper=task.deadline,
    ):
        if remaining <= 0:
            break
        if _expired(time_deadline):
            return None
        gap_length = gap_end - gap_start

        if not task.splittable:
            if remaining > gap_length:
                continue
            chunk = remaining
        else:
            if gap_length < task.min_block:
                continue
            if remaining <= gap_length:
                if remaining < task.min_block:
                    return None
                chunk = remaining
            else:
                chunk = gap_length
                if remaining - chunk < task.min_block:
                    chunk = remaining - task.min_block
                if chunk < task.min_block:
                    continue

        block = Block(
            task_id=task.task_id,
            start=gap_start,
            end=gap_start + chunk,
            slot_id=_slot_id_for_block(task, gap_start, gap_start + chunk, slots),
            locked=False,
        )
        placed.append(block)
        occupied = _merge_intervals((*occupied, (block.start, block.end)))
        remaining -= chunk

    return placed if remaining == 0 else None


def solve(
    tasks: Any,
    slots: Any,
    frozen: Any,
    objectives: Any,
    limit_ms: int | float | None,
) -> SolveResult:
    """Return ``Feasible``, ``Infeasible`` or ``Unknown`` for the given input."""
    _ = objectives

    if limit_ms is None:
        time_deadline = None
    elif isinstance(limit_ms, bool) or not isinstance(limit_ms, (int, float)):
        raise ValueError("limit_ms must be a number or None")
    else:
        time_deadline = monotonic() + max(0.0, float(limit_ms)) / 1000.0
        if limit_ms <= 0:
            return Unknown(reason="time_limit", diagnostics=("time budget is zero",))

    tasks_by_id = _normalize_tasks(tasks)
    normalized_slots = _normalize_slots(slots)
    slots_by_id = {slot.slot_id: slot for slot in normalized_slots}

    try:
        frozen_blocks = _normalize_frozen(frozen, tasks_by_id, slots_by_id)
    except _LockedConflict as exc:
        return Infeasible(reason="locked_conflict", diagnostics=(str(exc),))

    if _expired(time_deadline):
        return Unknown(reason="time_limit", diagnostics=("time budget exhausted",))

    for task in tasks_by_id.values():
        if task.min_block > task.minutes:
            return Infeasible(
                reason="no_contiguous_window",
                diagnostics=(f"task {task.task_id!r} min_block exceeds its minutes",),
            )

    for task in tasks_by_id.values():
        for dependency in task.depends_on:
            if dependency not in tasks_by_id:
                return Infeasible(
                    reason="unknown_dependency",
                    diagnostics=(f"task {task.task_id!r} depends on unknown task {dependency!r}",),
                )

    pending_dependencies = {
        task.task_id: set(task.depends_on) for task in tasks_by_id.values()
    }
    resolved: set[str] = set()
    while len(resolved) < len(tasks_by_id):
        ready = [
            task_id
            for task_id in tasks_by_id
            if task_id not in resolved and pending_dependencies[task_id] <= resolved
        ]
        if not ready:
            cyclic = sorted(task_id for task_id in tasks_by_id if task_id not in resolved)
            return Infeasible(
                reason="dependency_cycle",
                diagnostics=(f"dependency cycle involves: {', '.join(cyclic)}",),
            )
        resolved.add(min(ready))

    frozen_blocks.sort(
        key=lambda block: (block.start, block.end, block.task_id, block.slot_id or "")
    )
    for previous, current in zip(frozen_blocks, frozen_blocks[1:]):
        if current.start < previous.end:
            return Infeasible(
                reason="locked_conflict",
                diagnostics=(
                    f"frozen blocks overlap: {previous.task_id}@{previous.start}-{previous.end} "
                    f"and {current.task_id}@{current.start}-{current.end}",
                ),
            )

    frozen_by_task: dict[str, list[Block]] = {
        task_id: [] for task_id in tasks_by_id
    }
    for block in frozen_blocks:
        task = tasks_by_id[block.task_id]
        frozen_by_task[block.task_id].append(block)
        if not _block_inside_allowed_slot(
            task, block, normalized_slots, slots_by_id
        ):
            return Infeasible(
                reason="outside_available_slot",
                diagnostics=(
                    f"locked block for {block.task_id!r} at "
                    f"{block.start}-{block.end} is outside its available slots",
                ),
            )
        if task.deadline is not None and block.end > task.deadline:
            return Infeasible(
                reason="deadline_exceeded",
                diagnostics=(
                    f"locked block for {block.task_id!r} ends at {block.end}, "
                    f"after deadline {task.deadline}",
                ),
            )
        if block.minutes < task.min_block:
            return Infeasible(
                reason="min_block_violation",
                diagnostics=(
                    f"locked block for {block.task_id!r} has {block.minutes} minutes, "
                    f"below min_block {task.min_block}",
                ),
            )

    frozen_minutes: dict[str, int] = {task_id: 0 for task_id in tasks_by_id}
    for block in frozen_blocks:
        frozen_minutes[block.task_id] += block.minutes

    remaining: dict[str, int] = {}
    for task_id, task in tasks_by_id.items():
        if frozen_minutes[task_id] > task.minutes:
            return Infeasible(
                reason="locked_conflict",
                diagnostics=(
                    f"frozen minutes for {task_id!r} exceed task minutes: "
                    f"{frozen_minutes[task_id]} > {task.minutes}",
                ),
            )
        if not task.splittable and frozen_by_task[task_id]:
            if len(frozen_by_task[task_id]) != 1 or frozen_minutes[task_id] != task.minutes:
                return Infeasible(
                    reason="unsplittable_split",
                    diagnostics=(
                        f"unsplittable task {task_id!r} has locked blocks totaling "
                        f"{frozen_minutes[task_id]} minutes across "
                        f"{len(frozen_by_task[task_id])} block(s), but requires "
                        f"one block of {task.minutes} minutes",
                    ),
                )
        remaining[task_id] = task.minutes - frozen_minutes[task_id]
        if 0 < remaining[task_id] < task.min_block:
            return Infeasible(
                reason="no_contiguous_window",
                diagnostics=(
                    f"remaining minutes for {task_id!r} are below min_block: "
                    f"{remaining[task_id]} < {task.min_block}",
                ),
            )

    for task in tasks_by_id.values():
        task_frozen = frozen_by_task[task.task_id]
        if not task_frozen:
            continue
        task_start = min(block.start for block in task_frozen)
        for dependency in task.depends_on:
            dependency_frozen = frozen_by_task[dependency]
            if not dependency_frozen:
                continue
            dependency_end = max(block.end for block in dependency_frozen)
            if task_start < dependency_end:
                return Infeasible(
                    reason="dependency_violation",
                    diagnostics=(
                        f"locked blocks for {task.task_id!r} start at {task_start}, "
                        f"before dependency {dependency!r} finishes at {dependency_end}",
                    ),
                )

    occupied = _merge_intervals((block.start, block.end) for block in frozen_blocks)
    total_remaining = sum(remaining.values())
    global_capacity = _available_capacity(
        _merge_intervals((slot.start, slot.end) for slot in normalized_slots),
        occupied,
        deadline=None,
    )
    if total_remaining > global_capacity:
        return Infeasible(
            reason="capacity_shortage",
            diagnostics=(
                f"movable demand {total_remaining} exceeds available capacity {global_capacity}",
            ),
        )

    for task in tasks_by_id.values():
        needed = remaining[task.task_id]
        if needed == 0:
            continue
        eligible = _allowed_intervals(task, normalized_slots)
        if task.splittable:
            usable = _usable_capacity(eligible, occupied, task.deadline, task.min_block)
            if needed > usable:
                return Infeasible(
                    reason="capacity_shortage",
                    diagnostics=(
                        f"task {task.task_id!r} needs {needed} usable minutes before deadline "
                        f"but only {usable} are available",
                    ),
                )
            if _max_contiguous_gap(eligible, occupied, task.deadline) < task.min_block:
                return Infeasible(
                    reason="no_contiguous_window",
                    diagnostics=(
                        f"task {task.task_id!r} has no window of at least {task.min_block} minutes",
                    ),
                )
        else:
            if _max_contiguous_gap(eligible, occupied, task.deadline) < needed:
                return Infeasible(
                    reason="no_contiguous_window",
                    diagnostics=(
                        f"task {task.task_id!r} needs one contiguous window of {needed} minutes",
                    ),
                )

    task_blocks: dict[str, list[Block]] = {
        task_id: [block for block in frozen_blocks if block.task_id == task_id]
        for task_id in tasks_by_id
    }
    task_end: dict[str, int | None] = {
        task_id: max((block.end for block in blocks), default=None)
        for task_id, blocks in task_blocks.items()
    }
    done: set[str] = set()

    while len(done) < len(tasks_by_id):
        if _expired(time_deadline):
            return Unknown(
                blocks=_sorted_blocks(block for blocks in task_blocks.values() for block in blocks),
                unscheduled=_unscheduled_items(remaining),
                reason="time_limit",
                diagnostics=("time budget exhausted during greedy placement",),
            )

        ready = [
            task_id
            for task_id in tasks_by_id
            if task_id not in done and pending_dependencies[task_id] <= done
        ]
        if not ready:
            cyclic = sorted(task_id for task_id in tasks_by_id if task_id not in done)
            return Infeasible(
                reason="dependency_cycle",
                diagnostics=(f"dependency cycle involves: {', '.join(cyclic)}",),
            )

        task_id = min(ready, key=lambda item: _deadline_key(tasks_by_id[item]))
        task = tasks_by_id[task_id]
        earliest_start = max(
            (
                task_end[dependency]
                for dependency in task.depends_on
                if task_end[dependency] is not None
            ),
            default=None,
        )

        if earliest_start is not None and any(
            block.start < earliest_start for block in task_blocks[task_id]
        ):
            return Unknown(
                blocks=_sorted_blocks(block for blocks in task_blocks.values() for block in blocks),
                unscheduled=_unscheduled_items(remaining),
                reason="greedy_incomplete",
                diagnostics=(
                    f"locked blocks for {task_id!r} start before dependencies complete",
                ),
            )

        needed = remaining[task_id]
        if needed > 0:
            placed = _place_task(
                task,
                needed,
                normalized_slots,
                occupied,
                earliest_start,
                time_deadline,
            )
            if placed is None:
                if _expired(time_deadline):
                    return Unknown(
                        blocks=_sorted_blocks(
                            block for blocks in task_blocks.values() for block in blocks
                        ),
                        unscheduled=_unscheduled_items(remaining),
                        reason="time_limit",
                        diagnostics=("time budget exhausted during greedy placement",),
                    )
                return Unknown(
                    blocks=_sorted_blocks(
                        block for blocks in task_blocks.values() for block in blocks
                    ),
                    unscheduled=_unscheduled_items(remaining),
                    reason="greedy_incomplete",
                    diagnostics=(
                        f"greedy placement could not place {remaining[task_id]} minutes "
                        f"of {task_id!r}",
                    ),
                )

            task_blocks[task_id].extend(placed)
            for block in placed:
                occupied = _merge_intervals((*occupied, (block.start, block.end)))
            remaining[task_id] = 0
            task_end[task_id] = max(block.end for block in task_blocks[task_id])

        done.add(task_id)

    return Feasible(
        blocks=_sorted_blocks(block for blocks in task_blocks.values() for block in blocks),
        reason="all_tasks_scheduled",
    )
