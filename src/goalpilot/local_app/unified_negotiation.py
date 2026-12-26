"""Structured offline negotiation adapter for the four-week unified draft.

Only the frozen ``goalpilot.negotiation.propose`` entry is used.  The default
model is an offline deterministic stub that swaps two equal-duration non-locked
blocks, so tests and the local UI can exercise the real three-role pipeline
without network access or credentials.  The returned structure contains
proposal blocks, validation and diffs; it never exposes prompts or hidden
reasoning.
"""

from __future__ import annotations

import copy
import hashlib
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from goalpilot.memory_layers import LayeredMemoryStore, StaleVersionError
from goalpilot.negotiation import (
    MODE_NEGOTIATION,
    NegotiationInput,
    NegotiationLimits,
    ScriptedModel,
    propose,
)

from .unified_memory import normalize_owner_id
from .unified_plan import (
    APP_TZ,
    UNIFIED_STATUS_CONFLICT,
    build_unified_schedule,
    diff_unified_blocks,
    unified_available_slots,
    unified_recovery_actions,
)


UNIFIED_NEGOTIATION_SCENARIO = "demo_unified_tradeoff"
UNIFIED_ROUTINE_SCENARIO = "demo_unified_routine"
DEFAULT_REFERENCES = (
    "ref_deadline_rule",
    "ref_locked_block",
    "ref_memory_basis",
    "ref_capacity_total",
)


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


def _minute_from_iso(value: str) -> int:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return int(parsed.timestamp() // 60)


def _iso_from_minute(value: int) -> str:
    return datetime.fromtimestamp(value * 60, tz=APP_TZ).isoformat(timespec="seconds")


def plan_version_for(revision: str) -> int:
    digest = hashlib.sha256(str(revision).encode("utf-8")).hexdigest()
    return int(digest[:8], 16)


def build_negotiation_snapshot(
    draft: Mapping[str, Any],
    schedule: Mapping[str, Any],
    *,
    locked_block_ids: Sequence[str] = (),
    decision_kind: str = "tradeoff",
) -> dict[str, Any]:
    """Build the read-only snapshot consumed by the frozen negotiation runner."""

    slots = unified_available_slots(draft)
    slots_by_week: dict[str, list[str]] = {}
    for slot in slots:
        slots_by_week.setdefault(str(slot["week_id"]), []).append(str(slot["slot_id"]))

    tasks: dict[str, dict[str, Any]] = {}
    for task in schedule.get("tasks", []):
        if not isinstance(task, Mapping):
            continue
        week_slots = slots_by_week.get(str(task.get("week_id")), [])
        tasks[str(task["task_id"])] = {
            "minutes": int(task["minutes"]),
            "deadline": _minute_from_iso(str(task["due_date"])),
            "depends_on": [],
            "min_block": 1,
            "splittable": True,
            "slots": list(week_slots),
        }

    locked_set = {item for item in locked_block_ids if isinstance(item, str) and item}
    current_blocks: list[dict[str, Any]] = []
    locked_blocks: list[dict[str, Any]] = []
    for block in schedule.get("blocks", []):
        if not isinstance(block, Mapping):
            continue
        start = _minute_from_iso(str(block["start"]))
        end = _minute_from_iso(str(block["end"]))
        locked = bool(block.get("locked")) or str(block.get("block_id")) in locked_set
        normalized = {
            "task_id": str(block["task_id"]),
            "start": start,
            "end": end,
            "slot_id": str(block["slot_id"]),
            "locked": locked,
        }
        current_blocks.append(normalized)
        if locked:
            locked_blocks.append(
                {
                    "task_id": normalized["task_id"],
                    "start": start,
                    "end": end,
                    "slot_id": normalized["slot_id"],
                }
            )

    negotiation_slots = [
        {
            "slot_id": slot["slot_id"],
            "start": _minute_from_iso(slot["start"]),
            "end": _minute_from_iso(slot["end"]),
            "week_id": slot["week_id"],
        }
        for slot in slots
    ]
    hard_constraints = sorted(locked_set)
    if schedule.get("goal", {}).get("deadline"):
        hard_constraints.append("deadline:" + str(schedule["goal"]["deadline"]))

    return {
        "tasks": tasks,
        "slots": negotiation_slots,
        "locked": locked_blocks,
        "current_blocks": current_blocks,
        "references": list(DEFAULT_REFERENCES),
        "decision_kind": "routine_replan" if decision_kind == "routine_replan" else "tradeoff",
        "tradeoff_required": decision_kind != "routine_replan",
        "negotiation_required": decision_kind != "routine_replan",
        "hard_constraints": hard_constraints,
    }


def _block_key(block: Mapping[str, Any]) -> tuple[str, int, int, str]:
    return (
        str(block.get("task_id") or ""),
        int(block.get("start") or 0),
        int(block.get("end") or 0),
        str(block.get("slot_id") or ""),
    )


def _candidate_blocks(snapshot: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Swap two equal-duration non-locked blocks in one week to create a diff."""

    raw_blocks = snapshot.get("current_blocks")
    blocks = [
        {
            "task_id": str(item["task_id"]),
            "start": int(item["start"]),
            "end": int(item["end"]),
            "slot_id": str(item.get("slot_id") or ""),
            "locked": bool(item.get("locked", False)),
        }
        for item in (raw_blocks if isinstance(raw_blocks, list) else [])
        if isinstance(item, Mapping)
    ]
    slots = {
        str(slot["slot_id"]): slot
        for slot in snapshot.get("slots", [])
        if isinstance(slot, Mapping) and slot.get("slot_id")
    }
    candidates: list[tuple[int, int]] = []
    for left_index, left in enumerate(blocks):
        if left["locked"]:
            continue
        left_slot = slots.get(left["slot_id"], {})
        for right_index in range(left_index + 1, len(blocks)):
            right = blocks[right_index]
            if right["locked"]:
                continue
            if left["task_id"] == right["task_id"]:
                continue
            if left["end"] - left["start"] != right["end"] - right["start"]:
                continue
            right_slot = slots.get(right["slot_id"], {})
            if left_slot.get("week_id") != right_slot.get("week_id"):
                continue
            left_task = snapshot.get("tasks", {}).get(left["task_id"], {})
            right_task = snapshot.get("tasks", {}).get(right["task_id"], {})
            if left["slot_id"] not in left_task.get("slots", []) or right["slot_id"] not in right_task.get("slots", []):
                continue
            if max(left["end"], right["end"]) > min(
                int(left_task.get("deadline", 10**18)),
                int(right_task.get("deadline", 10**18)),
            ):
                continue
            candidates.append((left_index, right_index))
            break
        if candidates:
            break
    if candidates:
        left_index, right_index = candidates[0]
        left = blocks[left_index]
        right = blocks[right_index]
        left["start"], right["start"] = right["start"], left["start"]
        left["end"], right["end"] = right["end"], left["end"]
        left["slot_id"], right["slot_id"] = right["slot_id"], left["slot_id"]
    blocks.sort(key=lambda item: (item["start"], item["end"], item["task_id"]))
    return blocks


def _allowed_reference(payload: Mapping[str, Any]) -> str:
    input_payload = payload.get("input") if isinstance(payload.get("input"), Mapping) else {}
    snapshot = input_payload.get("snapshot") if isinstance(input_payload.get("snapshot"), Mapping) else {}
    references = snapshot.get("references")
    if isinstance(references, list):
        for item in references:
            if isinstance(item, str) and item:
                return item
    return DEFAULT_REFERENCES[0]


class DeterministicNegotiationModel:
    """Offline model stub that exercises the real three-role runner."""

    provider = "offline_stub"
    simulated = True
    model_name = "demo_offline_stub"

    def __init__(self, *, failure_mode: str = "positive") -> None:
        self.failure_mode = failure_mode
        self.requests: list[Any] = []
        self._scripted = ScriptedModel(self._respond)

    def _respond(self, request: Any) -> Mapping[str, Any]:
        payload = request.payload if isinstance(request.payload, Mapping) else {}
        input_payload = payload.get("input") if isinstance(payload.get("input"), Mapping) else {}
        plan_version = int(input_payload.get("plan_version") or 0)
        memory_version = int(input_payload.get("memory_version") or 0)
        reference = _allowed_reference(payload)
        if request.role == "planner":
            snapshot = input_payload.get("snapshot") if isinstance(input_payload.get("snapshot"), Mapping) else {}
            blocks = _candidate_blocks(snapshot)
            response = {
                "role": "planner",
                "plan_version": plan_version,
                "memory_version": memory_version,
                "blocks": blocks,
                "references": [reference],
                "reason_codes": ["deadline_preserved", "locked_preserved"],
                "needs_human": False,
            }
            if self.failure_mode == "invalid_structure":
                response["unexpected_field"] = True
            return response
        if request.role == "negotiator":
            return {
                "role": "negotiator",
                "plan_version": plan_version,
                "memory_version": memory_version,
                "decision": "accept",
                "blocks": [],
                "references": [reference],
                "reason_codes": ["planner_candidate_accepted"],
                "needs_human": False,
            }
        if request.role == "validator":
            if self.failure_mode == "validator_needs_human":
                return {
                    "role": "validator",
                    "plan_version": plan_version,
                    "memory_version": memory_version,
                    "decision": "needs_human",
                    "selected_source": "none",
                    "blocks": [],
                    "references": [reference],
                    "reason_codes": ["conflict_unresolved"],
                    "needs_human": True,
                }
            planner = payload.get("planner_proposal") if isinstance(payload.get("planner_proposal"), Mapping) else {}
            blocks = planner.get("blocks") if isinstance(planner.get("blocks"), list) else []
            return {
                "role": "validator",
                "plan_version": plan_version,
                "memory_version": memory_version,
                "decision": "select_planner",
                "selected_source": "planner",
                "blocks": copy.deepcopy(blocks),
                "references": [reference],
                "reason_codes": ["selected_valid_candidate"],
                "needs_human": False,
            }
        raise ValueError(f"unsupported role: {request.role}")

    def complete(self, request: Any) -> Any:
        self.requests.append(request)
        return self._scripted.complete(request)


def _safe_negotiation_result(result: Any) -> dict[str, Any]:
    payload = result.to_dict()
    safe_keys = (
        "schema_version",
        "source",
        "simulated",
        "model_provider",
        "model_identifiers",
        "model_version_status",
        "cost_status",
        "mode",
        "status",
        "stop_reason",
        "owner",
        "scenario_id",
        "as_of",
        "memory_enabled",
        "plan_version",
        "memory_version",
        "versions",
        "candidate_blocks",
        "candidate_diff",
        "references",
        "validation",
        "handoffs",
        "usage",
        "budget",
        "proposal_only",
        "write_attempted",
        "requires_approval",
    )
    safe = {key: copy.deepcopy(payload[key]) for key in safe_keys if key in payload}
    safe["model_calls"] = len(result.calls)
    safe["role_sequence"] = [call.role for call in result.calls]
    safe["internal_reasoning_exposed"] = False
    return safe


def _candidate_iso_blocks(
    candidate_blocks: Sequence[Mapping[str, Any]],
    *,
    base_schedule: Mapping[str, Any],
    draft: Mapping[str, Any],
    locked_block_ids: Sequence[str],
) -> list[dict[str, Any]]:
    slots = {slot["slot_id"]: slot for slot in unified_available_slots(draft)}
    labels = {
        str(task["task_id"]): str(task.get("title") or task["task_id"])
        for task in base_schedule.get("tasks", [])
        if isinstance(task, Mapping) and task.get("task_id")
    }
    milestones: dict[str, list[str]] = {}
    for milestone in draft.get("milestones", []):
        for task_id in milestone.get("task_ids", []):
            milestones.setdefault(str(task_id), []).append(str(milestone["milestone_id"]))
    locked_ids = {item for item in locked_block_ids if isinstance(item, str) and item}
    base_locked = {
        _block_key(
            {
                "task_id": block.get("task_id"),
                "start": _minute_from_iso(str(block.get("start"))),
                "end": _minute_from_iso(str(block.get("end"))),
                "slot_id": block.get("slot_id"),
            }
        ): str(block.get("block_id"))
        for block in base_schedule.get("blocks", [])
        if isinstance(block, Mapping) and block.get("locked")
    }
    rendered: list[dict[str, Any]] = []
    for block in candidate_blocks:
        if not isinstance(block, Mapping):
            continue
        slot_id = str(block.get("slot_id") or "")
        slot = slots.get(slot_id)
        if slot is None:
            continue
        start = int(block["start"])
        end = int(block["end"])
        start_iso = _iso_from_minute(start)
        end_iso = _iso_from_minute(end)
        key = _block_key(
            {
                "task_id": block.get("task_id"),
                "start": start,
                "end": end,
                "slot_id": slot_id,
            }
        )
        identifier = base_locked.get(key) or f"{block['task_id']}@{slot_id}@{start_iso}"
        locked = bool(block.get("locked")) or identifier in locked_ids
        rendered.append(
            {
                "block_id": identifier,
                "task_id": str(block["task_id"]),
                "label": labels.get(str(block["task_id"]), str(block["task_id"])),
                "week_id": slot["week_id"],
                "slot_id": slot_id,
                "start": start_iso,
                "end": end_iso,
                "date": slot["date"],
                "day_index": slot["day_index"],
                "day_name": slot["day_name"],
                "minutes": end - start,
                "locked": locked,
                "locked_by_user": locked,
                "milestone_ids": sorted(set(milestones.get(str(block["task_id"]), []))),
            }
        )
    rendered.sort(key=lambda item: (item["start"], item["end"], item["task_id"]))
    return rendered


def run_unified_negotiation(
    *,
    draft: Mapping[str, Any],
    schedule: Mapping[str, Any],
    memory_store: LayeredMemoryStore,
    owner: str,
    as_of: datetime | str | None,
    memory_enabled: bool,
    memory_version: int,
    locked_block_ids: Sequence[str] = (),
    decision_kind: str = "tradeoff",
    budget: NegotiationLimits | None = None,
    model: Any | None = None,
    failure_mode: str = "positive",
    history_probe: Any = None,
) -> dict[str, Any]:
    """Run the frozen negotiation entry and return a structured UI-safe result."""

    normalized_owner = normalize_owner_id(owner)
    cutoff = _parse_as_of(as_of)
    snapshot = build_negotiation_snapshot(
        draft,
        schedule,
        locked_block_ids=locked_block_ids,
        decision_kind=decision_kind,
    )
    plan_version = plan_version_for(str(schedule.get("revision") or ""))
    input_data = NegotiationInput(
        owner=normalized_owner,
        scenario_id=(
            UNIFIED_ROUTINE_SCENARIO if decision_kind == "routine_replan" else UNIFIED_NEGOTIATION_SCENARIO
        ),
        as_of=cutoff.isoformat(timespec="seconds"),
        snapshot=snapshot,
        plan_version=plan_version,
        memory_version=int(memory_version),
        mode=MODE_NEGOTIATION,
        memory_enabled=bool(memory_enabled),
        budget=budget or NegotiationLimits(),
    )
    negotiation_model = model or DeterministicNegotiationModel(failure_mode=failure_mode)
    try:
        result = propose(
            input_data,
            negotiation_model,
            memory_store=memory_store,
            hard_constraints=snapshot["hard_constraints"],
            history_probe=history_probe,
        )
    except StaleVersionError as exc:
        reasons = ["memory_version_mismatch", "proposal_expired", str(exc)]
        return {
            "mode": "negotiation" if decision_kind != "routine_replan" else "rule_path",
            "status": UNIFIED_STATUS_CONFLICT,
            "stop_reason": "version_mismatch",
            "reasons": reasons,
            "structured": None,
            "candidate_blocks": [],
            "candidate_schedule": None,
            "diff": diff_unified_blocks(schedule.get("blocks", []), schedule.get("blocks", [])),
            "validation": {"passed": False, "detail": "version_mismatch"},
            "references": [],
            "recovery": unified_recovery_actions("conflict", reasons),
            "model_calls": 0,
            "role_sequence": [],
            "internal_reasoning_exposed": False,
            "memory_enabled": bool(memory_enabled),
            "memory_version": int(memory_version),
            "plan_version": plan_version,
        }
    except Exception as exc:  # noqa: BLE001 - surface a structured blocked result.
        reasons = ["negotiation_failed", type(exc).__name__, str(exc)]
        return {
            "mode": "negotiation" if decision_kind != "routine_replan" else "rule_path",
            "status": UNIFIED_STATUS_CONFLICT,
            "stop_reason": "invalid_structure",
            "reasons": reasons,
            "structured": None,
            "candidate_blocks": [],
            "candidate_schedule": None,
            "diff": diff_unified_blocks(schedule.get("blocks", []), schedule.get("blocks", [])),
            "validation": {"passed": False, "detail": "invalid_structure"},
            "references": [],
            "recovery": unified_recovery_actions("conflict", reasons),
            "model_calls": 0,
            "role_sequence": [],
            "internal_reasoning_exposed": False,
            "memory_enabled": bool(memory_enabled),
            "memory_version": int(memory_version),
            "plan_version": plan_version,
        }

    safe = _safe_negotiation_result(result)
    ready = result.status == "ready" and bool(result.candidate_blocks)
    if not ready:
        status = "rule_path" if result.status == "rule_path" else "blocked"
        reasons = [str(result.stop_reason)]
        return {
            "mode": "negotiation" if decision_kind != "routine_replan" else "rule_path",
            "status": status,
            "stop_reason": str(result.stop_reason),
            "reasons": reasons,
            "structured": safe,
            "candidate_blocks": [],
            "candidate_schedule": None,
            "diff": diff_unified_blocks(schedule.get("blocks", []), schedule.get("blocks", [])),
            "validation": copy.deepcopy(safe.get("validation")),
            "references": copy.deepcopy((safe.get("validation") or {}).get("observed_references") or []),
            "recovery": unified_recovery_actions(status, reasons),
            "model_calls": len(result.calls),
            "role_sequence": [call.role for call in result.calls],
            "internal_reasoning_exposed": False,
            "memory_enabled": bool(memory_enabled),
            "memory_version": int(memory_version),
            "plan_version": plan_version,
        }

    candidate_iso = _candidate_iso_blocks(
        result.candidate_blocks,
        base_schedule=schedule,
        draft=draft,
        locked_block_ids=locked_block_ids,
    )
    candidate_schedule = build_unified_schedule(
        draft,
        locked_block_ids=locked_block_ids,
        fixed_blocks=[block for block in schedule.get("blocks", []) if block.get("locked")],
        explicit_blocks=candidate_iso,
    )
    if candidate_schedule.get("status") != "feasible":
        reasons = ["candidate_validation_failed", *candidate_schedule.get("status_label", "").split()]
        return {
            "mode": "negotiation",
            "status": "blocked",
            "stop_reason": "validation_failed",
            "reasons": reasons,
            "structured": safe,
            "candidate_blocks": candidate_iso,
            "candidate_schedule": candidate_schedule,
            "diff": diff_unified_blocks(schedule.get("blocks", []), candidate_iso),
            "validation": copy.deepcopy(safe.get("validation")),
            "references": copy.deepcopy((safe.get("validation") or {}).get("observed_references") or []),
            "recovery": unified_recovery_actions("blocked", reasons),
            "model_calls": len(result.calls),
            "role_sequence": [call.role for call in result.calls],
            "internal_reasoning_exposed": False,
            "memory_enabled": bool(memory_enabled),
            "memory_version": int(memory_version),
            "plan_version": plan_version,
        }

    diff = diff_unified_blocks(schedule.get("blocks", []), candidate_iso)
    return {
        "mode": "negotiation",
        "status": "ready",
        "stop_reason": str(result.stop_reason),
        "reasons": [],
        "structured": safe,
        "candidate_blocks": candidate_iso,
        "candidate_schedule": candidate_schedule,
        "diff": diff,
        "validation": copy.deepcopy(safe.get("validation")),
        "references": copy.deepcopy((safe.get("validation") or {}).get("observed_references") or []),
        "recovery": [],
        "model_calls": len(result.calls),
        "role_sequence": [call.role for call in result.calls],
        "internal_reasoning_exposed": False,
        "memory_enabled": bool(memory_enabled),
        "memory_version": int(memory_version),
        "plan_version": plan_version,
    }


__all__ = [
    "DEFAULT_REFERENCES",
    "DeterministicNegotiationModel",
    "UNIFIED_NEGOTIATION_SCENARIO",
    "UNIFIED_ROUTINE_SCENARIO",
    "build_negotiation_snapshot",
    "plan_version_for",
    "run_unified_negotiation",
]
