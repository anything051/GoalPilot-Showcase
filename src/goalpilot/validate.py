"""Independent validation of a proposed schedule.

This module intentionally does not import the scheduler or reuse its placement
logic.  It checks candidate overlap, locked-block preservation, minute
conservation, deadlines, splittability, minimum block size, available slots,
and task dependencies.  Available slots are treated as the union of each
task's allowed time intervals, preserving filters, deadlines, locks and real
time gaps.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Iterable, Mapping


TIME_OVERLAP = "time_overlap"
LOCKED_OVERWRITTEN = "locked_overwritten"
MINUTE_CONSERVATION = "minute_conservation"
INVALID_BLOCK = "invalid_block"
DEADLINE_EXCEEDED = "deadline_exceeded"
UNSPLITTABLE_SPLIT = "unsplittable_split"
OUTSIDE_AVAILABLE_SLOT = "outside_available_slot"
DEPENDENCY_VIOLATION = "dependency_violation"
MIN_BLOCK_VIOLATION = "min_block_violation"


@dataclass(frozen=True)
class Violation:
    code: str
    message: str
    task_id: str | None = None
    blocks: tuple[tuple[str | None, int, int], ...] = ()
    expected: int | None = None
    actual: int | None = None

    @property
    def kind(self) -> str:
        return self.code


@dataclass(frozen=True)
class _CandidateBlock:
    task_id: str | None
    start: int
    end: int
    slot_id: str | None = None
    locked: bool | None = None

    @property
    def minutes(self) -> int:
        return self.end - self.start


@dataclass(frozen=True)
class _LockedBlock:
    task_id: str | None
    start: int
    end: int
    slot_id: str | None = None


@dataclass(frozen=True)
class _Slot:
    slot_id: str
    start: int
    end: int


@dataclass(frozen=True)
class _TaskSpec:
    task_id: str
    minutes: int
    deadline: int | None
    depends_on: tuple[str, ...]
    min_block: int
    splittable: bool
    allowed_slots: frozenset[str] | None


_MISSING = object()
_NO_DEFAULT = object()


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


def _bool_value(value: Any, field_name: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"{field_name} must be a boolean")
    return value


def _positive_int(value: Any, field_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{field_name} must be a positive integer")
    return value


def _nonnegative_int(value: Any, field_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{field_name} must be a non-negative integer")
    return value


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
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    else:
        raise ValueError(f"{field_name} must be an integer minute or ISO-8601 time")
    if parsed.tzinfo is None:
        raise ValueError(f"{field_name} must include a timezone")
    if parsed.second or parsed.microsecond:
        raise ValueError(f"{field_name} must use whole-minute precision")
    return int(parsed.timestamp() // 60)


def _task_specs(snapshot: Any) -> dict[str, _TaskSpec]:
    raw_tasks = _field(snapshot, "tasks", default=None)
    if raw_tasks is None:
        if isinstance(snapshot, Mapping) and not any(
            key in snapshot for key in ("locked", "frozen", "slots")
        ):
            raw_tasks = snapshot
        else:
            return {}

    if isinstance(raw_tasks, Mapping):
        if any(
            key in raw_tasks
            for key in (
                "task_id",
                "id",
                "minutes",
                "remaining_minutes",
                "duration_minutes",
                "duration",
            )
        ):
            raw_items = [(None, raw_tasks)]
        else:
            raw_items = list(raw_tasks.items())
    elif hasattr(raw_tasks, "task_id") or hasattr(raw_tasks, "id"):
        raw_items = [(None, raw_tasks)]
    else:
        raw_items = [(None, item) for item in raw_tasks]

    specs: dict[str, _TaskSpec] = {}
    for index, (key, spec) in enumerate(raw_items):
        if isinstance(spec, (int, float)) and not isinstance(spec, bool):
            task_id = key
            if task_id is None:
                raise ValueError("scalar task specs require a task ID key")
            minutes = _positive_int(spec, f"task {task_id} minutes")
            deadline = None
            depends_on: tuple[str, ...] = ()
            min_block = 1
            splittable = True
            allowed_slots = None
            task_id = str(task_id)
            specs[task_id] = _TaskSpec(
                task_id=task_id,
                minutes=minutes,
                deadline=deadline,
                depends_on=depends_on,
                min_block=min_block,
                splittable=splittable,
                allowed_slots=allowed_slots,
            )
            continue

        task_id = _field(spec, "task_id", "id", default=key)
        if task_id is None:
            task_id = f"task-{index:04d}"
        task_id = str(task_id)
        remaining_raw = _field(spec, "remaining_minutes", default=None)
        if remaining_raw is not None:
            minutes = _nonnegative_int(remaining_raw, f"task {task_id} remaining_minutes")
        else:
            total = _field(spec, "minutes", "duration_minutes", "duration")
            completed = _field(spec, "completed_minutes", default=0)
            total_minutes = _positive_int(total, f"task {task_id} minutes")
            completed_minutes = _nonnegative_int(
                completed, f"task {task_id} completed_minutes"
            )
            minutes = total_minutes - completed_minutes

        deadline_raw = _field(spec, "deadline", default=None)
        deadline = (
            None
            if deadline_raw is None
            else _minute_value(deadline_raw, "task deadline")
        )
        depends_raw = _field(spec, "depends_on", "dependencies", default=())
        if isinstance(depends_raw, str):
            depends_on = (depends_raw,)
        elif depends_raw is None:
            depends_on = ()
        else:
            depends_on = tuple(sorted(str(item) for item in depends_raw))
        min_block = _positive_int(
            _field(spec, "min_block", default=1), f"task {task_id} min_block"
        )
        splittable = _bool_value(
            _field(spec, "splittable", default=True), f"task {task_id} splittable"
        )
        allowed_raw = _field(spec, "allowed_slots", "slots", default=None)
        if allowed_raw is None:
            allowed_slots = None
        elif isinstance(allowed_raw, str):
            allowed_slots = frozenset((allowed_raw,))
        else:
            allowed_slots = frozenset(str(item) for item in allowed_raw)
        specs[task_id] = _TaskSpec(
            task_id=task_id,
            minutes=minutes,
            deadline=deadline,
            depends_on=depends_on,
            min_block=min_block,
            splittable=splittable,
            allowed_slots=allowed_slots,
        )

    completed_map = _field(snapshot, "completed_minutes", default=None)
    if isinstance(completed_map, Mapping):
        for task_id, minutes in completed_map.items():
            task_key = str(task_id)
            if task_key in specs:
                existing = specs[task_key]
                specs[task_key] = _TaskSpec(
                    task_id=existing.task_id,
                    minutes=existing.minutes - _nonnegative_int(
                        minutes, f"task {task_key} completed_minutes"
                    ),
                    deadline=existing.deadline,
                    depends_on=existing.depends_on,
                    min_block=existing.min_block,
                    splittable=existing.splittable,
                    allowed_slots=existing.allowed_slots,
                )

    return specs


def _task_requirements(snapshot: Any) -> dict[str, int]:
    return {task_id: spec.minutes for task_id, spec in _task_specs(snapshot).items()}


def _normalize_slots(snapshot: Any) -> dict[str, _Slot] | None:
    if isinstance(snapshot, Mapping):
        if "slots" not in snapshot:
            return None
        raw_slots = snapshot["slots"]
    elif hasattr(snapshot, "slots"):
        raw_slots = getattr(snapshot, "slots")
    else:
        return None
    if raw_slots is None:
        return None

    if isinstance(raw_slots, Mapping):
        if "start" in raw_slots or "begin" in raw_slots:
            raw_items = [(None, raw_slots)]
        else:
            raw_items = list(raw_slots.items())
    elif hasattr(raw_slots, "start") or hasattr(raw_slots, "begin"):
        raw_items = [(None, raw_slots)]
    else:
        raw_items = [(None, item) for item in raw_slots]

    slots: dict[str, _Slot] = {}
    for index, (key, spec) in enumerate(raw_items):
        if isinstance(spec, (tuple, list)):
            if len(spec) == 3:
                slot_id, start_raw, end_raw = spec
            elif len(spec) == 2:
                slot_id = key if key is not None else f"slot-{index:04d}"
                start_raw, end_raw = spec
            else:
                continue
            start = _minute_value(start_raw, "slot start")
            end = _minute_value(end_raw, "slot end")
        elif isinstance(spec, Mapping) or hasattr(spec, "start"):
            slot_id = _field(spec, "slot_id", "id", default=key)
            if slot_id is None:
                slot_id = f"slot-{index:04d}"
            start = _minute_value(_field(spec, "start", "begin"), "slot start")
            end_raw = _field(spec, "end", "finish", default=_MISSING)
            if end_raw is _MISSING:
                end = start + int(_field(spec, "minutes", "duration"))
            else:
                end = _minute_value(end_raw, "slot end")
        else:
            continue
        if start < end:
            slots[str(slot_id)] = _Slot(str(slot_id), start, end)
    return slots


def _infer_task_for_slot(slot_id: str, snapshot: Any) -> str | None:
    raw_tasks = _field(snapshot, "tasks", default=None)
    if not isinstance(raw_tasks, Mapping):
        return None
    owners: list[str] = []
    for key, spec in raw_tasks.items():
        if isinstance(spec, Mapping):
            task_id = str(_field(spec, "task_id", "id", default=key))
            allowed = _field(spec, "allowed_slots", "slots", default=None)
        else:
            task_id = str(key)
            allowed = None
        if allowed is None:
            continue
        if isinstance(allowed, str):
            allowed = [allowed]
        if slot_id in {str(item) for item in allowed}:
            owners.append(task_id)
    return owners[0] if len(owners) == 1 else None


def _normalize_candidate_blocks(candidate: Any) -> tuple[list[_CandidateBlock], list[Violation]]:
    if candidate is None:
        raw_blocks: Any = []
    elif isinstance(candidate, Mapping):
        raw_blocks = None
        for key in ("blocks", "schedule", "plan", "candidate"):
            if key in candidate:
                raw_blocks = candidate[key]
                break
        if raw_blocks is None:
            if any(key in candidate for key in ("task_id", "id")) and any(
                key in candidate for key in ("start", "begin")
            ):
                raw_blocks = [candidate]
            else:
                raw_blocks = []
    elif hasattr(candidate, "blocks"):
        raw_blocks = candidate.blocks
    else:
        raw_blocks = candidate

    blocks: list[_CandidateBlock] = []
    violations: list[Violation] = []
    for index, raw in enumerate(raw_blocks):
        try:
            task_id_raw = _field(raw, "task_id", "id", default=None)
            if task_id_raw is None:
                raise ValueError("candidate block task_id is required")
            start = _minute_value(_field(raw, "start", "begin"), "candidate block start")
            end_raw = _field(raw, "end", "finish", default=_MISSING)
            if end_raw is _MISSING:
                end = start + int(_field(raw, "minutes", "duration"))
            else:
                end = _minute_value(end_raw, "candidate block end")
            if start >= end:
                raise ValueError("candidate block must have start < end")
            slot_id = _field(raw, "slot_id", "slot", default=None)
            locked_raw = _field(raw, "locked", default=_MISSING)
            if locked_raw is not _MISSING and not isinstance(locked_raw, bool):
                raise ValueError("candidate block locked must be a boolean")
            blocks.append(
                _CandidateBlock(
                    task_id=None if task_id_raw is None else str(task_id_raw),
                    start=start,
                    end=end,
                    slot_id=None if slot_id is None else str(slot_id),
                    locked=None if locked_raw is _MISSING else locked_raw,
                )
            )
        except (ValueError, TypeError, KeyError) as exc:
            violations.append(
                Violation(
                    code=INVALID_BLOCK,
                    message=f"candidate block {index} is invalid: {exc}",
                )
            )
    return blocks, violations


def _iter_locked_specs(snapshot: Any) -> list[tuple[str | None, Any]]:
    raw = _field(snapshot, "locked", default=None)
    if raw is None:
        raw = _field(snapshot, "frozen", default=[])
    if raw is None:
        return []
    if isinstance(raw, Mapping):
        if "blocks" in raw:
            return [(None, item) for item in raw["blocks"]]
        if any(key in raw for key in ("task_id", "id", "start", "begin", "slot_id")):
            return [(None, raw)]
        specs: list[tuple[str | None, Any]] = []
        for task_id, value in raw.items():
            if isinstance(value, Mapping) and "blocks" in value:
                specs.extend((str(task_id), item) for item in value["blocks"])
            elif isinstance(value, (list, tuple)) and not (
                len(value) == 2
                and all(isinstance(part, (int, float)) and not isinstance(part, bool)
                        for part in value)
            ):
                specs.extend((str(task_id), item) for item in value)
            else:
                specs.append((str(task_id), value))
        return specs
    return [(None, item) for item in raw]


def _normalize_locked_blocks(
    snapshot: Any,
    slots: Mapping[str, _Slot],
) -> tuple[list[_LockedBlock], list[Violation]]:
    blocks: list[_LockedBlock] = []
    violations: list[Violation] = []
    for index, (injected_task_id, raw) in enumerate(_iter_locked_specs(snapshot)):
        try:
            if isinstance(raw, str):
                slot = slots.get(raw)
                if slot is None:
                    raise ValueError(f"locked slot {raw!r} is not defined")
                task_id = injected_task_id or _infer_task_for_slot(raw, snapshot)
                blocks.append(_LockedBlock(task_id, slot.start, slot.end, slot.slot_id))
                continue

            if isinstance(raw, (tuple, list)):
                if len(raw) == 3:
                    task_id_raw, start_raw, end_raw = raw
                    slot_id = None
                elif len(raw) == 2:
                    task_id_raw = injected_task_id
                    start_raw, end_raw = raw
                    slot_id = None
                else:
                    raise ValueError("locked tuple must have 2 or 3 values")
                task_id = None if task_id_raw is None else str(task_id_raw)
                start = _minute_value(start_raw, "locked start")
                end = _minute_value(end_raw, "locked end")
            else:
                task_id_raw = _field(raw, "task_id", "id", default=injected_task_id)
                task_id = None if task_id_raw is None else str(task_id_raw)
                slot_id_raw = _field(raw, "slot_id", "slot", default=None)
                slot_id = None if slot_id_raw is None else str(slot_id_raw)
                start_raw = _field(raw, "start", "begin", default=_MISSING)
                end_raw = _field(raw, "end", "finish", default=_MISSING)
                if slot_id is not None and (start_raw is _MISSING or end_raw is _MISSING):
                    slot = slots.get(slot_id)
                    if slot is None:
                        raise ValueError(f"locked slot {slot_id!r} is not defined")
                    start = (
                        slot.start
                        if start_raw is _MISSING
                        else _minute_value(start_raw, "locked start")
                    )
                    if end_raw is _MISSING:
                        duration_raw = _field(raw, "minutes", "duration", default=None)
                        end = (
                            slot.end
                            if duration_raw is None
                            else start + int(duration_raw)
                        )
                    else:
                        end = _minute_value(end_raw, "locked end")
                else:
                    start = _minute_value(start_raw, "locked start")
                    if end_raw is _MISSING:
                        end = start + int(_field(raw, "minutes", "duration"))
                    else:
                        end = _minute_value(end_raw, "locked end")

            if start >= end:
                raise ValueError("locked block must have start < end")
            blocks.append(_LockedBlock(task_id, start, end, slot_id))
        except (ValueError, TypeError, KeyError) as exc:
            violations.append(
                Violation(
                    code=LOCKED_OVERWRITTEN,
                    message=f"locked block {index} is invalid: {exc}",
                )
            )
    return blocks, violations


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


def _allowed_intervals(
    task: _TaskSpec | None,
    slots: Mapping[str, _Slot],
) -> list[tuple[int, int]]:
    intervals = [
        (slot.start, slot.end)
        for slot in slots.values()
        if task is None
        or task.allowed_slots is None
        or slot.slot_id in task.allowed_slots
    ]
    return _merge_intervals(intervals)


def _block_inside_allowed_slot(
    block: _CandidateBlock,
    task: _TaskSpec | None,
    slots: Mapping[str, _Slot],
) -> bool:
    intervals = _allowed_intervals(task, slots)
    if not any(start <= block.start and block.end <= end for start, end in intervals):
        return False
    if block.slot_id is not None:
        slot = slots.get(block.slot_id)
        if slot is None:
            return False
        if (
            task is not None
            and task.allowed_slots is not None
            and slot.slot_id not in task.allowed_slots
        ):
            return False
    return True


def _cyclic_task_ids(specs: Mapping[str, _TaskSpec]) -> list[str]:
    known = set(specs)
    pending = {
        task_id: set(spec.depends_on) & known
        for task_id, spec in specs.items()
    }
    resolved: set[str] = set()
    while len(resolved) < len(specs):
        ready = [
            task_id
            for task_id, dependencies in pending.items()
            if task_id not in resolved and dependencies <= resolved
        ]
        if not ready:
            break
        resolved.update(ready)
    return sorted(known - resolved)


def validate(snapshot: Any, candidate: Any) -> list[Violation]:
    """Return all independent schedule violations, sorted deterministically."""
    task_specs = _task_specs(snapshot)
    requirements = {task_id: spec.minutes for task_id, spec in task_specs.items()}
    slots = _normalize_slots(snapshot)
    candidate_blocks, violations = _normalize_candidate_blocks(candidate)
    locked_blocks, locked_errors = _normalize_locked_blocks(snapshot, slots or {})
    violations.extend(locked_errors)

    ordered_blocks = sorted(
        candidate_blocks,
        key=lambda block: (block.start, block.end, block.task_id or "", block.slot_id or ""),
    )
    for index, first in enumerate(ordered_blocks):
        for second in ordered_blocks[index + 1 :]:
            if second.start >= first.end:
                break
            if first.start < second.end and second.start < first.end:
                violations.append(
                    Violation(
                        code=TIME_OVERLAP,
                        message=(
                            f"blocks overlap: {first.task_id}@{first.start}-{first.end} "
                            f"and {second.task_id}@{second.start}-{second.end}"
                        ),
                        task_id=first.task_id if first.task_id == second.task_id else None,
                        blocks=(
                            (first.task_id, first.start, first.end),
                            (second.task_id, second.start, second.end),
                        ),
                    )
                )

    for locked in locked_blocks:
        exact = any(
            block.task_id == locked.task_id
            and block.start == locked.start
            and block.end == locked.end
            and block.locked is True
            for block in candidate_blocks
        )
        overlapping_other = any(
            (block.task_id, block.start, block.end) != (locked.task_id, locked.start, locked.end)
            and block.start < locked.end
            and locked.start < block.end
            for block in candidate_blocks
        )
        if not exact or overlapping_other:
            violations.append(
                Violation(
                    code=LOCKED_OVERWRITTEN,
                    message=(
                        f"locked block {locked.task_id}@{locked.start}-{locked.end} "
                        "is missing or covered by a different block"
                    ),
                    task_id=locked.task_id,
                    blocks=((locked.task_id, locked.start, locked.end),),
                )
            )

    blocks_by_task: dict[str, list[_CandidateBlock]] = {}
    for block in candidate_blocks:
        if block.task_id is not None:
            blocks_by_task.setdefault(block.task_id, []).append(block)
    for task_blocks in blocks_by_task.values():
        task_blocks.sort(
            key=lambda block: (block.start, block.end, block.slot_id or "")
        )

    for block in candidate_blocks:
        task = None if block.task_id is None else task_specs.get(block.task_id)
        if task is None:
            continue
        if task.deadline is not None and block.end > task.deadline:
            violations.append(
                Violation(
                    code=DEADLINE_EXCEEDED,
                    message=(
                        f"block {block.task_id}@{block.start}-{block.end} ends after "
                        f"deadline {task.deadline}"
                    ),
                    task_id=block.task_id,
                    blocks=((block.task_id, block.start, block.end),),
                )
            )
        if block.minutes < task.min_block:
            violations.append(
                Violation(
                    code=MIN_BLOCK_VIOLATION,
                    message=(
                        f"block {block.task_id}@{block.start}-{block.end} has "
                        f"{block.minutes} minutes, below min_block {task.min_block}"
                    ),
                    task_id=block.task_id,
                    blocks=((block.task_id, block.start, block.end),),
                )
            )

    for task_id, task in task_specs.items():
        task_blocks = blocks_by_task.get(task_id, [])
        if not task.splittable and len(task_blocks) > 1:
            violations.append(
                Violation(
                    code=UNSPLITTABLE_SPLIT,
                    message=(
                        f"unsplittable task {task_id!r} is split across "
                        f"{len(task_blocks)} blocks"
                    ),
                    task_id=task_id,
                    blocks=tuple(
                        (block.task_id, block.start, block.end)
                        for block in task_blocks
                    ),
                )
            )

    if slots is not None:
        for block in candidate_blocks:
            task = None if block.task_id is None else task_specs.get(block.task_id)
            if _block_inside_allowed_slot(block, task, slots):
                continue
            violations.append(
                Violation(
                    code=OUTSIDE_AVAILABLE_SLOT,
                    message=(
                        f"block {block.task_id}@{block.start}-{block.end} is outside "
                        "its available slots"
                    ),
                    task_id=block.task_id,
                    blocks=((block.task_id, block.start, block.end),),
                )
            )

    for task_id, task in task_specs.items():
        for dependency in task.depends_on:
            if dependency not in task_specs:
                violations.append(
                    Violation(
                        code=DEPENDENCY_VIOLATION,
                        message=(
                            f"task {task_id!r} depends on unknown task {dependency!r}"
                        ),
                        task_id=task_id,
                    )
                )
                continue

            task_blocks = blocks_by_task.get(task_id, [])
            if not task_blocks:
                continue
            dependency_blocks = blocks_by_task.get(dependency, [])
            if not dependency_blocks:
                violations.append(
                    Violation(
                        code=DEPENDENCY_VIOLATION,
                        message=(
                            f"task {task_id!r} has scheduled blocks but dependency "
                            f"{dependency!r} has none"
                        ),
                        task_id=task_id,
                        blocks=tuple(
                            (block.task_id, block.start, block.end)
                            for block in task_blocks
                        ),
                    )
                )
                continue

            dependency_end = max(block.end for block in dependency_blocks)
            violating_blocks = [
                block for block in task_blocks if block.start < dependency_end
            ]
            if violating_blocks:
                first = violating_blocks[0]
                violations.append(
                    Violation(
                        code=DEPENDENCY_VIOLATION,
                        message=(
                            f"task {task_id!r} starts at {first.start}, before "
                            f"dependency {dependency!r} finishes at {dependency_end}"
                        ),
                        task_id=task_id,
                        blocks=((first.task_id, first.start, first.end),),
                    )
                )

    cyclic = _cyclic_task_ids(task_specs)
    if cyclic:
        violations.append(
            Violation(
                code=DEPENDENCY_VIOLATION,
                message=f"dependency cycle involves: {', '.join(cyclic)}",
                task_id=cyclic[0],
            )
        )

    actual_minutes: dict[str, int] = {}
    for block in candidate_blocks:
        if block.task_id is None:
            continue
        actual_minutes[block.task_id] = (
            actual_minutes.get(block.task_id, 0) + block.minutes
        )

    all_task_ids = sorted(set(requirements) | set(actual_minutes))
    for task_id in all_task_ids:
        expected = requirements.get(task_id, 0)
        actual = actual_minutes.get(task_id, 0)
        if actual != expected:
            violations.append(
                Violation(
                    code=MINUTE_CONSERVATION,
                    message=(
                        f"task {task_id!r} has {actual} candidate minutes, expected {expected}"
                    ),
                    task_id=task_id,
                    expected=expected,
                    actual=actual,
                )
            )

    order = {
        TIME_OVERLAP: 0,
        LOCKED_OVERWRITTEN: 1,
        MINUTE_CONSERVATION: 2,
        INVALID_BLOCK: 3,
        DEADLINE_EXCEEDED: 4,
        UNSPLITTABLE_SPLIT: 5,
        OUTSIDE_AVAILABLE_SLOT: 6,
        DEPENDENCY_VIOLATION: 7,
        MIN_BLOCK_VIOLATION: 8,
    }
    return sorted(
        violations,
        key=lambda violation: (
            order.get(violation.code, 99),
            violation.task_id or "",
            violation.message,
        ),
    )
