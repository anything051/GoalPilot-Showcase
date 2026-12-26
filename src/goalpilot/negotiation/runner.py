"""Single-role and three-role negotiation execution with fail-closed checks."""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from ..memory_layers import LayeredMemoryStore, StaleVersionError
from ..validate import Violation, validate as validate_schedule
from .budget import (
    NegotiationLimits,
    RuntimeBudget,
    TokenUsage,
    public_budget_stop,
)
from .models import (
    MODE_NEGOTIATION,
    MODE_SINGLE_ROLE,
    ROLE_NEGOTIATOR,
    ROLE_PLANNER,
    ROLE_VALIDATOR,
    STATUS_NEEDS_HUMAN,
    STATUS_READY,
    STATUS_RULE_PATH,
    STOP_CONFLICT_UNRESOLVED,
    STOP_INVALID_STRUCTURE,
    STOP_MODEL_ERROR,
    STOP_PLANNER_NEEDS_HUMAN,
    STOP_PROPOSAL_READY,
    STOP_ROUTINE_RULE_PATH,
    STOP_VALIDATION_FAILED,
    STOP_VERSION_MISMATCH,
    CallRecord,
    ModelReply,
    ModelRequest,
    NegotiationInput,
    NegotiationResult,
    RoleHandoff,
    SCORING_ONLY_SNAPSHOT_KEYS,
    UsageSummary,
    ValidationResult,
    canonical_json,
    digest_json,
    json_clone,
)
from .providers import ModelClient, ModelProviderError


_COMMON_PROMPT = (
    "这是 GoalPilot 的合成数据只读协商，不接真实日历，不写入任何外部系统。"
    "只输出一个 JSON 对象，不要 Markdown、解释或额外字段。"
)

_PLANNER_SYSTEM_PROMPT = (
    _COMMON_PROMPT
    + "\n你是 GoalPilot 的规划者，角色字面量固定为 \"planner\"。\n"
    "输出字段严格为：\n"
    '{"role":"planner","plan_version":<整数>,"memory_version":<整数>,'
    '"blocks":[{"task_id":"<字符串>","start":<整数>,"end":<整数>,'
    '"slot_id":"<字符串>","locked":<布尔，可选>}],'
    '"references":["<只能来自 snapshot.references>"],'
    '"reason_codes":["<短 snake_case 代码>"],"needs_human":<布尔>}\n'
    "要求：\n"
    "1. role 必须是 \"planner\"；plan_version 与 memory_version 必须原样回显输入。\n"
    "2. blocks 必须覆盖每个任务的全部 minutes，并满足 deadline、depends_on、"
    "min_block、splittable、允许时段与 locked 块；锁定的块必须原样复制并写 locked=true。\n"
    "3. 只能引用 snapshot.references 中的 ID；reason_codes 只写短代码，不写推理过程。\n"
    "4. 若无法给出合规提案，needs_human=true、blocks=[]，并用 reason_codes 说明原因。\n"
    "5. 只提交候选提案，不执行写入。"
)

_SINGLE_ROLE_SYSTEM_PROMPT = (
    _PLANNER_SYSTEM_PROMPT
    + "\n本次是单角色直接提案基线：你的输出就是最终候选，仍须通过同一套 validate、版本与引用检查。"
)

_NEGOTIATOR_SYSTEM_PROMPT = (
    _COMMON_PROMPT
    + "\n你是 GoalPilot 的协商者，角色字面量固定为 \"negotiator\"。\n"
    "输入包含 input、planner_proposal 与 planner_validation。"
    "你必须审查规划者提案：有依据时提出反案，否则接受或转人工。\n"
    "输出字段严格为：\n"
    '{"role":"negotiator","plan_version":<整数>,"memory_version":<整数>,'
    '"decision":"accept|counter|needs_human",'
    '"blocks":[{"task_id":"<字符串>","start":<整数>,"end":<整数>,'
    '"slot_id":"<字符串>","locked":<布尔，可选>}],'
    '"references":["<只能来自 snapshot.references>"],'
    '"reason_codes":["<短 snake_case 代码>"],"needs_human":<布尔>}\n'
    "要求：\n"
    "1. role 必须是 \"negotiator\"；plan_version 与 memory_version 必须原样回显输入。\n"
    "2. decision=\"accept\" 时 blocks=[]、needs_human=false；"
    "decision=\"counter\" 时必须给出完整合规反案、blocks 非空且 references 至少 1 个来自 snapshot.references；"
    "decision=\"needs_human\" 时 blocks=[]、needs_human=true。\n"
    "3. 反案必须基于输入快照和引用，不接受无依据反案；reason_codes 只写短代码，不写推理过程。\n"
    "4. 只提交候选提案，不执行写入。"
)

_VALIDATOR_SYSTEM_PROMPT = (
    _COMMON_PROMPT
    + "\n你是 GoalPilot 的校验者，角色字面量固定为 \"validator\"。\n"
    "输入包含 input、planner_proposal、planner_validation、negotiator_proposal 与 negotiator_validation。"
    "你必须独立审阅候选并给出最终选择或转人工。\n"
    "输出字段严格为：\n"
    '{"role":"validator","plan_version":<整数>,"memory_version":<整数>,'
    '"decision":"select_planner|select_negotiator|needs_human",'
    '"selected_source":"planner|negotiator|none",'
    '"blocks":[{"task_id":"<字符串>","start":<整数>,"end":<整数>,'
    '"slot_id":"<字符串>","locked":<布尔，可选>}],'
    '"references":["<只能来自 snapshot.references>"],'
    '"reason_codes":["<短 snake_case 代码>"],"needs_human":<布尔>}\n'
    "要求：\n"
    "1. role 必须是 \"validator\"；plan_version 与 memory_version 必须原样回显输入。\n"
    "2. decision=\"select_planner\" 时 selected_source=\"planner\"，blocks 必须是规划者候选的完整副本；"
    "decision=\"select_negotiator\" 时 selected_source=\"negotiator\"，blocks 必须是协商者反案的完整副本；"
    "decision=\"needs_human\" 时 selected_source=\"none\"、blocks=[]、needs_human=true。\n"
    "3. 最终候选必须满足快照的全部硬约束；references 只能来自 snapshot.references；"
    "reason_codes 只写短代码，不写推理过程。\n"
    "4. 只提交候选提案，不执行写入。"
)


class _StructureError(ValueError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class _VersionMismatch(ValueError):
    def __init__(self, observed: Mapping[str, int]) -> None:
        super().__init__("version_mismatch")
        self.observed = dict(observed)


@dataclass(slots=True)
class _CallOutcome:
    ok: bool
    stop_reason: str | None
    parsed: dict[str, Any] | None
    call: CallRecord | None
    observed_versions: dict[str, int] | None
    observed_references: tuple[str, ...]
    structure_passed: bool
    version_passed: bool
    references_passed: bool
    detail: str | None


def _nonnegative_int(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def _snapshot_tasks(snapshot: Mapping[str, Any]) -> Mapping[str, Any]:
    tasks = snapshot.get("tasks")
    return tasks if isinstance(tasks, Mapping) else {}


def _snapshot_slots(snapshot: Mapping[str, Any]) -> Sequence[Any]:
    slots = snapshot.get("slots")
    if isinstance(slots, Sequence) and not isinstance(slots, (str, bytes)):
        return slots
    return ()


def _allowed_references(snapshot: Mapping[str, Any]) -> tuple[str, ...]:
    raw = snapshot.get("references")
    values: list[str] = []
    if isinstance(raw, Sequence) and not isinstance(raw, (str, bytes)):
        for item in raw:
            if isinstance(item, str) and item and item not in values:
                values.append(item)
            elif isinstance(item, Mapping):
                reference = item.get("id")
                if isinstance(reference, str) and reference and reference not in values:
                    values.append(reference)
    return tuple(values)


def _collect_single_id(target: set[str], raw: Any) -> None:
    if raw is None:
        return
    if isinstance(raw, str):
        if raw:
            target.add(raw)
        return
    raise ValueError("snapshot memory residue IDs must be strings")


def _collect_id_sequence(target: set[str], raw: Any) -> None:
    if raw is None:
        return
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
        raise ValueError("snapshot memory residue IDs must be strings")
    for item in raw:
        if not isinstance(item, str):
            raise ValueError("snapshot memory residue IDs must be strings")
        if item:
            target.add(item)


def _collect_memory_residue_ids(snapshot: Mapping[str, Any]) -> set[str]:
    residue: set[str] = set()
    recalled = snapshot.get("recalled_memory")
    if recalled is not None:
        if not isinstance(recalled, Mapping):
            raise ValueError("snapshot recalled_memory must be a mapping")
        _collect_id_sequence(residue, recalled.get("effective_source_ids"))
        preferences = recalled.get("preferences")
        if preferences is not None:
            if not isinstance(preferences, Sequence) or isinstance(
                preferences, (str, bytes)
            ):
                raise ValueError("snapshot recalled_memory preferences must be a sequence")
            for preference in preferences:
                if not isinstance(preference, Mapping):
                    raise ValueError("snapshot recalled_memory preferences must be mappings")
                _collect_id_sequence(residue, preference.get("source_ids"))
                chain = preference.get("source_chain")
                if isinstance(chain, Mapping):
                    _collect_single_id(residue, chain.get("source_id"))
                    _collect_id_sequence(residue, chain.get("l1_source_ids"))
    context = snapshot.get("memory_context")
    if isinstance(context, Mapping):
        source_reference = context.get("source_reference")
        if isinstance(source_reference, str) and source_reference:
            residue.add(source_reference)
    return residue


def _filter_reference_items(raw: Any, residue: set[str]) -> Any:
    if isinstance(raw, Mapping):
        if raw.get("id") in residue or raw.get("source_id") in residue:
            return None
        return json_clone(dict(raw))
    if isinstance(raw, str):
        return None if raw in residue else raw
    return None


def _snapshot_hard_constraints(snapshot: Mapping[str, Any]) -> tuple[Any, ...]:
    raw: Any = snapshot.get("hard_constraints")
    if raw is None:
        raw = snapshot.get("locked")
    if raw is None:
        raw = snapshot.get("frozen")
    if raw is None:
        return ()
    if isinstance(raw, Mapping) or isinstance(raw, (str, bytes)):
        return (json_clone(raw),) if raw else ()
    if isinstance(raw, Sequence):
        return tuple(json_clone(item) for item in raw)
    return (json_clone(raw),)


def _strip_snapshot_memory_residue(snapshot: dict[str, Any]) -> None:
    residue = _collect_memory_residue_ids(snapshot)
    snapshot.pop("recalled_memory", None)
    snapshot.pop("memory_context", None)
    for key in SCORING_ONLY_SNAPSHOT_KEYS:
        snapshot.pop(key, None)
    for key in ("references", "evidence"):
        raw = snapshot.get(key)
        if raw is None:
            continue
        if isinstance(raw, Sequence) and not isinstance(raw, (str, bytes)):
            cleaned = []
            for item in raw:
                filtered = _filter_reference_items(item, residue)
                if filtered is not None:
                    cleaned.append(filtered)
            snapshot[key] = cleaned
        elif isinstance(raw, Mapping):
            filtered = _filter_reference_items(raw, residue)
            if filtered is None:
                snapshot.pop(key, None)
            else:
                snapshot[key] = filtered


def _prepare_memory_input(
    input_data: NegotiationInput,
    memory_store: LayeredMemoryStore | None,
    *,
    hard_constraints: Sequence[Any] | None,
    history_probe: Any,
) -> NegotiationInput:
    if memory_store is None:
        raise ValueError(
            "memory_store is required; the legacy no-store path is not an experiment entry"
        )
    if not isinstance(memory_store, LayeredMemoryStore):
        raise TypeError("memory_store must be a LayeredMemoryStore")
    constraints = (
        tuple(hard_constraints)
        if hard_constraints is not None
        else _snapshot_hard_constraints(input_data.snapshot)
    )
    recalled = memory_store.recall(
        input_data.owner,
        input_data.as_of,
        input_data.memory_enabled,
        hard_constraints=constraints,
        history_probe=history_probe,
    )
    if recalled.memory_version != input_data.memory_version:
        raise StaleVersionError(
            f"stale memory_version {input_data.memory_version}; "
            f"current is {recalled.memory_version}"
        )
    snapshot = json_clone(dict(input_data.snapshot))
    _strip_snapshot_memory_residue(snapshot)
    snapshot["recalled_memory"] = recalled.to_dict()
    if recalled.effective_source_ids:
        raw_references = snapshot.get("references")
        references = (
            list(raw_references)
            if isinstance(raw_references, Sequence)
            and not isinstance(raw_references, (str, bytes))
            else []
        )
        for source_id in recalled.effective_source_ids:
            if source_id not in references:
                references.append(source_id)
        snapshot["references"] = references
    return replace(input_data, snapshot=snapshot)


def _current_blocks(snapshot: Mapping[str, Any]) -> tuple[dict[str, Any], ...]:
    raw: Any = snapshot.get("current_blocks")
    if raw is None:
        raw = snapshot.get("blocks")
    if raw is None:
        plan = snapshot.get("plan")
        if isinstance(plan, Mapping):
            raw = plan.get("blocks")
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
        return ()
    blocks: list[dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, Mapping):
            continue
        task_id = item.get("task_id")
        start = item.get("start")
        end = item.get("end")
        if not isinstance(task_id, str) or not isinstance(start, int) or not isinstance(end, int):
            continue
        blocks.append(
            {
                "task_id": task_id,
                "start": start,
                "end": end,
                "slot_id": item.get("slot_id") if isinstance(item.get("slot_id"), str) else None,
                "locked": bool(item.get("locked", False)),
            }
        )
    return tuple(blocks)


def _candidate_diff(
    current_blocks: Sequence[Mapping[str, Any]],
    candidate_blocks: Sequence[Mapping[str, Any]],
) -> tuple[dict[str, Any], ...]:
    current_counts = Counter(canonical_json(dict(block)) for block in current_blocks)
    diff: list[dict[str, Any]] = []
    for block in candidate_blocks:
        key = canonical_json(dict(block))
        if current_counts[key] > 0:
            current_counts[key] -= 1
        else:
            diff.append({"op": "add", "block": json_clone(dict(block))})
    for block in current_blocks:
        key = canonical_json(dict(block))
        if current_counts[key] > 0:
            current_counts[key] -= 1
            diff.append({"op": "remove", "block": json_clone(dict(block))})
    return tuple(diff)


def _violation_dict(violation: Violation) -> dict[str, Any]:
    return {
        "code": violation.code,
        "message": violation.message,
        "task_id": violation.task_id,
        "expected": violation.expected,
        "actual": violation.actual,
        "blocks": [list(item) for item in violation.blocks],
    }


def _validate_blocks(
    snapshot: Mapping[str, Any],
    blocks: Sequence[Mapping[str, Any]],
) -> tuple[bool, tuple[dict[str, Any], ...], str | None]:
    try:
        violations = validate_schedule(
            snapshot,
            {"blocks": [dict(block) for block in blocks]},
        )
    except (ValueError, TypeError, KeyError) as exc:
        return False, (), f"snapshot_or_candidate_invalid:{type(exc).__name__}"
    return len(violations) == 0, tuple(_violation_dict(item) for item in violations), None


def _require_exact_fields(payload: Mapping[str, Any], expected: frozenset[str]) -> None:
    if set(payload) != expected:
        raise _StructureError("invalid_fields")


def _parse_versions(payload: Mapping[str, Any], input_data: NegotiationInput) -> dict[str, int]:
    plan_version = _nonnegative_int(payload.get("plan_version"))
    memory_version = _nonnegative_int(payload.get("memory_version"))
    if plan_version is None or memory_version is None:
        raise _StructureError("invalid_version_fields")
    observed = {
        "plan_version": plan_version,
        "memory_version": memory_version,
    }
    if observed != input_data.versions:
        raise _VersionMismatch(observed)
    return observed


def _parse_references(payload: Mapping[str, Any], allowed: tuple[str, ...]) -> tuple[str, ...]:
    raw = payload.get("references")
    if not isinstance(raw, list) or len(raw) > 32:
        raise _StructureError("invalid_references")
    references: list[str] = []
    allowed_set = set(allowed)
    for item in raw:
        if not isinstance(item, str) or not item or len(item) > 80 or item in references:
            raise _StructureError("invalid_references")
        if item not in allowed_set:
            raise _StructureError("references_not_allowed")
        references.append(item)
    return tuple(references)


def _parse_reason_codes(payload: Mapping[str, Any]) -> tuple[str, ...]:
    raw = payload.get("reason_codes")
    if not isinstance(raw, list) or len(raw) > 16:
        raise _StructureError("invalid_reason_codes")
    codes: list[str] = []
    for item in raw:
        if (
            not isinstance(item, str)
            or not item
            or len(item) > 64
            or "\n" in item
            or "\r" in item
        ):
            raise _StructureError("invalid_reason_codes")
        codes.append(item)
    return tuple(codes)


def _parse_blocks(
    payload: Mapping[str, Any],
    *,
    allow_empty: bool,
    snapshot: Mapping[str, Any],
) -> tuple[dict[str, Any], ...]:
    raw = payload.get("blocks")
    if not isinstance(raw, list) or len(raw) > 128:
        raise _StructureError("invalid_blocks")
    allowed_keys = {"task_id", "start", "end", "slot_id", "locked"}
    blocks: list[dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, Mapping):
            raise _StructureError("invalid_blocks")
        if not set(item).issubset(allowed_keys):
            raise _StructureError("invalid_blocks")
        task_id = item.get("task_id")
        start = item.get("start")
        end = item.get("end")
        if not isinstance(task_id, str) or not task_id or len(task_id) > 80:
            raise _StructureError("invalid_blocks")
        if isinstance(start, bool) or not isinstance(start, int):
            raise _StructureError("invalid_blocks")
        if isinstance(end, bool) or not isinstance(end, int) or start >= end:
            raise _StructureError("invalid_blocks")
        slot_id = item.get("slot_id")
        if slot_id is not None and (not isinstance(slot_id, str) or not slot_id or len(slot_id) > 80):
            raise _StructureError("invalid_blocks")
        locked = item.get("locked", False)
        if not isinstance(locked, bool):
            raise _StructureError("invalid_blocks")
        blocks.append(
            {
                "task_id": task_id,
                "start": start,
                "end": end,
                "slot_id": slot_id,
                "locked": locked,
            }
        )
    if not allow_empty and not blocks and _snapshot_tasks(snapshot):
        raise _StructureError("empty_blocks")
    return tuple(blocks)


def _parse_planner(
    payload: Mapping[str, Any],
    input_data: NegotiationInput,
    allowed_references: tuple[str, ...],
) -> dict[str, Any]:
    _require_exact_fields(
        payload,
        frozenset(
            {
                "role",
                "plan_version",
                "memory_version",
                "blocks",
                "references",
                "reason_codes",
                "needs_human",
            }
        ),
    )
    if payload.get("role") != ROLE_PLANNER:
        raise _StructureError("wrong_role")
    _parse_versions(payload, input_data)
    references = _parse_references(payload, allowed_references)
    reason_codes = _parse_reason_codes(payload)
    needs_human = payload.get("needs_human")
    if not isinstance(needs_human, bool):
        raise _StructureError("invalid_needs_human")
    blocks = _parse_blocks(
        payload,
        allow_empty=needs_human,
        snapshot=input_data.snapshot,
    )
    if needs_human and blocks:
        raise _StructureError("needs_human_blocks_must_be_empty")
    return {
        "role": ROLE_PLANNER,
        "blocks": blocks,
        "references": references,
        "reason_codes": reason_codes,
        "needs_human": needs_human,
    }


def _parse_negotiator(
    payload: Mapping[str, Any],
    input_data: NegotiationInput,
    allowed_references: tuple[str, ...],
) -> dict[str, Any]:
    _require_exact_fields(
        payload,
        frozenset(
            {
                "role",
                "plan_version",
                "memory_version",
                "decision",
                "blocks",
                "references",
                "reason_codes",
                "needs_human",
            }
        ),
    )
    if payload.get("role") != ROLE_NEGOTIATOR:
        raise _StructureError("wrong_role")
    _parse_versions(payload, input_data)
    decision = payload.get("decision")
    if decision not in ("accept", "counter", "needs_human"):
        raise _StructureError("invalid_decision")
    needs_human = payload.get("needs_human")
    if not isinstance(needs_human, bool):
        raise _StructureError("invalid_needs_human")
    if needs_human != (decision == "needs_human"):
        raise _StructureError("decision_needs_human_mismatch")
    references = _parse_references(payload, allowed_references)
    reason_codes = _parse_reason_codes(payload)
    blocks = _parse_blocks(
        payload,
        allow_empty=decision != "counter",
        snapshot=input_data.snapshot,
    )
    if decision == "counter" and not references:
        raise _StructureError("counter_requires_reference")
    if decision == "accept" and blocks:
        raise _StructureError("accept_blocks_must_be_empty")
    if decision == "needs_human" and blocks:
        raise _StructureError("needs_human_blocks_must_be_empty")
    return {
        "role": ROLE_NEGOTIATOR,
        "decision": decision,
        "blocks": blocks,
        "references": references,
        "reason_codes": reason_codes,
        "needs_human": needs_human,
    }


def _parse_validator(
    payload: Mapping[str, Any],
    input_data: NegotiationInput,
    allowed_references: tuple[str, ...],
) -> dict[str, Any]:
    _require_exact_fields(
        payload,
        frozenset(
            {
                "role",
                "plan_version",
                "memory_version",
                "decision",
                "selected_source",
                "blocks",
                "references",
                "reason_codes",
                "needs_human",
            }
        ),
    )
    if payload.get("role") != ROLE_VALIDATOR:
        raise _StructureError("wrong_role")
    _parse_versions(payload, input_data)
    decision = payload.get("decision")
    selected_source = payload.get("selected_source")
    if decision not in ("select_planner", "select_negotiator", "needs_human"):
        raise _StructureError("invalid_decision")
    expected_source = {
        "select_planner": ROLE_PLANNER,
        "select_negotiator": ROLE_NEGOTIATOR,
        "needs_human": "none",
    }[decision]
    if selected_source != expected_source:
        raise _StructureError("selected_source_mismatch")
    needs_human = payload.get("needs_human")
    if not isinstance(needs_human, bool):
        raise _StructureError("invalid_needs_human")
    if needs_human != (decision == "needs_human"):
        raise _StructureError("decision_needs_human_mismatch")
    references = _parse_references(payload, allowed_references)
    reason_codes = _parse_reason_codes(payload)
    blocks = _parse_blocks(
        payload,
        allow_empty=decision == "needs_human",
        snapshot=input_data.snapshot,
    )
    if decision == "needs_human" and blocks:
        raise _StructureError("needs_human_blocks_must_be_empty")
    return {
        "role": ROLE_VALIDATOR,
        "decision": decision,
        "selected_source": selected_source,
        "blocks": blocks,
        "references": references,
        "reason_codes": reason_codes,
        "needs_human": needs_human,
    }


def _parse_structured(
    role: str,
    payload: Mapping[str, Any],
    input_data: NegotiationInput,
    allowed_references: tuple[str, ...],
) -> dict[str, Any]:
    if role == ROLE_PLANNER:
        return _parse_planner(payload, input_data, allowed_references)
    if role == ROLE_NEGOTIATOR:
        return _parse_negotiator(payload, input_data, allowed_references)
    if role == ROLE_VALIDATOR:
        return _parse_validator(payload, input_data, allowed_references)
    raise _StructureError("wrong_role")


def _observed_versions_from_payload(payload: Any) -> dict[str, int] | None:
    if not isinstance(payload, Mapping):
        return None
    plan_version = _nonnegative_int(payload.get("plan_version"))
    memory_version = _nonnegative_int(payload.get("memory_version"))
    if plan_version is None and memory_version is None:
        return None
    observed: dict[str, int] = {}
    if plan_version is not None:
        observed["plan_version"] = plan_version
    if memory_version is not None:
        observed["memory_version"] = memory_version
    return observed


def _observed_references_from_payload(payload: Any) -> tuple[str, ...]:
    if not isinstance(payload, Mapping):
        return ()
    raw = payload.get("references")
    if not isinstance(raw, list):
        return ()
    return tuple(item for item in raw if isinstance(item, str))


def _summarize_input(role: str, payload: Mapping[str, Any]) -> dict[str, Any]:
    input_payload = payload.get("input")
    snapshot: Mapping[str, Any] = {}
    if isinstance(input_payload, Mapping):
        candidate_snapshot = input_payload.get("snapshot")
        if isinstance(candidate_snapshot, Mapping):
            snapshot = candidate_snapshot
    summary: dict[str, Any] = {
        "role": role,
        "task_count": len(_snapshot_tasks(snapshot)),
        "slot_count": len(_snapshot_slots(snapshot)),
        "reference_count": len(_allowed_references(snapshot)),
        "memory_enabled": bool(input_payload.get("memory_enabled"))
        if isinstance(input_payload, Mapping)
        else False,
        "plan_version": input_payload.get("plan_version")
        if isinstance(input_payload, Mapping)
        else None,
        "memory_version": input_payload.get("memory_version")
        if isinstance(input_payload, Mapping)
        else None,
    }
    recalled = snapshot.get("recalled_memory")
    if isinstance(recalled, Mapping):
        preferences = recalled.get("preferences")
        sources = recalled.get("effective_source_ids")
        constraints = recalled.get("hard_constraints")
        summary["memory_preference_count"] = (
            len(preferences) if isinstance(preferences, list) else 0
        )
        summary["memory_source_count"] = len(sources) if isinstance(sources, list) else 0
        summary["memory_hard_constraint_count"] = (
            len(constraints) if isinstance(constraints, list) else 0
        )
    for key in ("planner_proposal", "negotiator_proposal"):
        value = payload.get(key)
        if isinstance(value, Mapping):
            blocks = value.get("blocks")
            summary[f"{key}_block_count"] = (
                len(blocks) if isinstance(blocks, (list, tuple)) else 0
            )
    for key in ("planner_validation", "negotiator_validation"):
        value = payload.get(key)
        if isinstance(value, Mapping):
            violations = value.get("violations")
            summary[f"{key}_violation_count"] = (
                len(violations) if isinstance(violations, list) else 0
            )
    return summary


def _summarize_output(role: str, parsed: Mapping[str, Any]) -> dict[str, Any]:
    summary: dict[str, Any] = {
        "role": parsed.get("role", role),
        "needs_human": parsed.get("needs_human"),
        "block_count": len(parsed.get("blocks", ())),
        "references": list(parsed.get("references", ())),
        "reason_codes": list(parsed.get("reason_codes", ())),
    }
    if "decision" in parsed:
        summary["decision"] = parsed["decision"]
    if "selected_source" in parsed:
        summary["selected_source"] = parsed["selected_source"]
    return summary


def _validation_summary_for_model(validation: ValidationResult) -> dict[str, Any]:
    return {
        "passed": validation.passed,
        "structure_passed": validation.structure_passed,
        "version_passed": validation.version_passed,
        "references_passed": validation.references_passed,
        "schedule_passed": validation.schedule_passed,
        "violations": [json_clone(dict(item)) for item in validation.violations],
        "detail": validation.detail,
    }


def _candidate_validation(
    *,
    input_data: NegotiationInput,
    blocks: Sequence[Mapping[str, Any]] | None,
    structure_passed: bool,
    version_passed: bool,
    references_passed: bool,
    observed_versions: Mapping[str, int] | None,
    observed_references: Sequence[str],
    detail: str | None = None,
) -> ValidationResult:
    allowed = _allowed_references(input_data.snapshot)
    if blocks is None:
        schedule_passed = False
        violations: tuple[dict[str, Any], ...] = ()
        detail = detail or "no_candidate"
    else:
        schedule_passed, violations, schedule_detail = _validate_blocks(
            input_data.snapshot,
            blocks,
        )
        if schedule_detail is not None and detail is None:
            detail = schedule_detail
    return ValidationResult(
        structure_passed=structure_passed,
        version_passed=version_passed,
        references_passed=references_passed,
        schedule_passed=schedule_passed,
        expected_versions=input_data.versions,
        observed_versions=dict(observed_versions) if observed_versions is not None else None,
        allowed_references=allowed,
        observed_references=tuple(observed_references),
        violations=violations,
        detail=detail,
    )


def _routine_replan_gate(snapshot: Mapping[str, Any]) -> bool:
    if snapshot.get("decision_kind") == "routine_replan":
        return True
    if snapshot.get("tradeoff_required") is False:
        return True
    if snapshot.get("negotiation_required") is False:
        return True
    return False


def _call_role(
    *,
    index: int,
    role: str,
    system_prompt: str,
    payload: Mapping[str, Any],
    input_data: NegotiationInput,
    model: ModelClient,
    budget: RuntimeBudget,
    allowed_references: tuple[str, ...],
) -> _CallOutcome:
    admission = budget.begin_call(role)
    if not admission.allowed:
        return _CallOutcome(
            ok=False,
            stop_reason=public_budget_stop(admission.reason),
            parsed=None,
            call=None,
            observed_versions=None,
            observed_references=(),
            structure_passed=False,
            version_passed=False,
            references_passed=False,
            detail=admission.reason,
        )
    request = ModelRequest(role=role, system_prompt=system_prompt, payload=payload)
    input_digest = digest_json(
        {
            "role": role,
            "prompt_version": request.prompt_version,
            "system_prompt": system_prompt,
            "payload": payload,
        }
    )
    input_summary = _summarize_input(role, payload)
    try:
        reply = model.complete(request)
    except ModelProviderError as exc:
        usage = TokenUsage.unmeasured()
        budget.record_usage(usage)
        stop_reason = (
            public_budget_stop(budget.stop_reason)
            if budget.stop_reason is not None
            else STOP_MODEL_ERROR
        )
        call = CallRecord(
            index=index,
            role=role,
            status="failed",
            stop_reason=stop_reason,
            provider=getattr(model, "provider", "unknown"),
            model=getattr(model, "model_name", "unknown"),
            usage=usage,
            elapsed_ms=None,
            input_digest=input_digest,
            output_digest=None,
            input_summary=input_summary,
            output_summary={"error_code": exc.code},
        )
        return _CallOutcome(
            ok=False,
            stop_reason=stop_reason,
            parsed=None,
            call=call,
            observed_versions=None,
            observed_references=(),
            structure_passed=False,
            version_passed=False,
            references_passed=False,
            detail=exc.code,
        )
    except Exception as exc:
        usage = TokenUsage.unmeasured()
        budget.record_usage(usage)
        stop_reason = (
            public_budget_stop(budget.stop_reason)
            if budget.stop_reason is not None
            else STOP_MODEL_ERROR
        )
        call = CallRecord(
            index=index,
            role=role,
            status="failed",
            stop_reason=stop_reason,
            provider=getattr(model, "provider", "unknown"),
            model=getattr(model, "model_name", "unknown"),
            usage=usage,
            elapsed_ms=None,
            input_digest=input_digest,
            output_digest=None,
            input_summary=input_summary,
            output_summary={"error_code": type(exc).__name__},
        )
        return _CallOutcome(
            ok=False,
            stop_reason=stop_reason,
            parsed=None,
            call=call,
            observed_versions=None,
            observed_references=(),
            structure_passed=False,
            version_passed=False,
            references_passed=False,
            detail=type(exc).__name__,
        )

    if not isinstance(reply, ModelReply):
        usage = TokenUsage.unmeasured()
        budget.record_usage(usage)
        call = CallRecord(
            index=index,
            role=role,
            status="failed",
            stop_reason=STOP_MODEL_ERROR,
            provider=getattr(model, "provider", "unknown"),
            model=getattr(model, "model_name", "unknown"),
            usage=usage,
            elapsed_ms=None,
            input_digest=input_digest,
            output_digest=None,
            input_summary=input_summary,
            output_summary={"error_code": "invalid_model_reply"},
        )
        return _CallOutcome(
            ok=False,
            stop_reason=STOP_MODEL_ERROR,
            parsed=None,
            call=call,
            observed_versions=None,
            observed_references=(),
            structure_passed=False,
            version_passed=False,
            references_passed=False,
            detail="invalid_model_reply",
        )

    budget.record_usage(reply.usage)
    raw_payload: Any = None
    parsed: dict[str, Any] | None = None
    observed_versions: dict[str, int] | None = None
    observed_references: tuple[str, ...] = ()
    structure_passed = False
    version_passed = False
    references_passed = False
    detail: str | None = None
    try:
        raw_payload = json.loads(reply.content)
        if not isinstance(raw_payload, dict):
            raise _StructureError("json_not_object")
        observed_versions = _observed_versions_from_payload(raw_payload)
        observed_references = _observed_references_from_payload(raw_payload)
        parsed = _parse_structured(role, raw_payload, input_data, allowed_references)
        structure_passed = True
        version_passed = True
        references_passed = True
    except _VersionMismatch as exc:
        observed_versions = exc.observed
        structure_passed = True
        version_passed = False
        references_passed = False
        detail = STOP_VERSION_MISMATCH
    except _StructureError as exc:
        structure_passed = False
        version_passed = False
        references_passed = False
        detail = exc.code
    except (json.JSONDecodeError, ValueError, TypeError):
        structure_passed = False
        version_passed = False
        references_passed = False
        detail = "invalid_json"

    if budget.stop_reason is not None:
        stop_reason = public_budget_stop(budget.stop_reason)
    elif detail == STOP_VERSION_MISMATCH:
        stop_reason = STOP_VERSION_MISMATCH
    elif parsed is None:
        stop_reason = STOP_INVALID_STRUCTURE
    elif parsed.get("needs_human"):
        stop_reason = (
            STOP_PLANNER_NEEDS_HUMAN
            if role == ROLE_PLANNER
            else STOP_CONFLICT_UNRESOLVED
        )
    else:
        stop_reason = None

    if parsed is not None:
        output_summary = _summarize_output(role, parsed)
        output_digest = digest_json(parsed)
        call_status = "needs_human" if parsed.get("needs_human") else "ok"
    else:
        output_summary = {"error_code": detail or "invalid_structure"}
        output_digest = None
        call_status = "invalid"

    call = CallRecord(
        index=index,
        role=role,
        status=call_status,
        stop_reason=stop_reason,
        provider=reply.provider,
        model=reply.model,
        usage=reply.usage,
        elapsed_ms=reply.elapsed_ms,
        input_digest=input_digest,
        output_digest=output_digest,
        input_summary=input_summary,
        output_summary=output_summary,
    )
    return _CallOutcome(
        ok=stop_reason is None,
        stop_reason=stop_reason,
        parsed=parsed,
        call=call,
        observed_versions=observed_versions,
        observed_references=observed_references,
        structure_passed=structure_passed,
        version_passed=version_passed,
        references_passed=references_passed,
        detail=detail,
    )


def _finalize(
    *,
    input_data: NegotiationInput,
    model: ModelClient,
    status: str,
    stop_reason: str,
    candidate_blocks: Sequence[Mapping[str, Any]] | None,
    references: Sequence[str],
    validation: ValidationResult,
    calls: list[CallRecord],
    handoffs: list[RoleHandoff],
    budget: RuntimeBudget,
) -> NegotiationResult:
    budget_snapshot = budget.snapshot()
    if status != STATUS_RULE_PATH and budget_snapshot.status == "needs_human":
        status = STATUS_NEEDS_HUMAN
        stop_reason = public_budget_stop(budget_snapshot.stop_reason)
    normalized_blocks = (
        tuple(json_clone(dict(block)) for block in candidate_blocks)
        if candidate_blocks is not None
        else ()
    )
    diff = (
        _candidate_diff(_current_blocks(input_data.snapshot), normalized_blocks)
        if normalized_blocks
        else ()
    )
    usage = UsageSummary.from_calls(
        calls,
        elapsed_seconds=budget_snapshot.elapsed_seconds,
    )
    identifiers = tuple(sorted({call.model for call in calls if call.model}))
    return NegotiationResult(
        mode=input_data.mode,
        status=status,
        stop_reason=stop_reason,
        owner=input_data.owner,
        scenario_id=input_data.scenario_id,
        as_of=input_data.as_of,
        memory_enabled=input_data.memory_enabled,
        plan_version=input_data.plan_version,
        memory_version=input_data.memory_version,
        versions=input_data.versions,
        candidate_blocks=normalized_blocks,
        candidate_diff=diff,
        references=tuple(references),
        validation=validation,
        calls=tuple(calls),
        handoffs=tuple(handoffs),
        usage=usage,
        budget=budget_snapshot,
        model_identifiers=identifiers,
        simulated=bool(getattr(model, "simulated", False)),
        model_provider=getattr(model, "provider", "unknown"),
        requires_approval=status != STATUS_RULE_PATH,
    )


def _rule_path_result(input_data: NegotiationInput, model: ModelClient, budget: RuntimeBudget) -> NegotiationResult:
    allowed = _allowed_references(input_data.snapshot)
    validation = ValidationResult(
        structure_passed=False,
        version_passed=True,
        references_passed=False,
        schedule_passed=False,
        expected_versions=input_data.versions,
        observed_versions=None,
        allowed_references=allowed,
        observed_references=(),
        violations=(),
        detail=STOP_ROUTINE_RULE_PATH,
    )
    return _finalize(
        input_data=input_data,
        model=model,
        status=STATUS_RULE_PATH,
        stop_reason=STOP_ROUTINE_RULE_PATH,
        candidate_blocks=None,
        references=(),
        validation=validation,
        calls=[],
        handoffs=[],
        budget=budget,
    )


def _blocks_equal(left: Sequence[Mapping[str, Any]], right: Sequence[Mapping[str, Any]]) -> bool:
    left_keys = sorted(canonical_json(dict(block)) for block in left)
    right_keys = sorted(canonical_json(dict(block)) for block in right)
    return left_keys == right_keys


def _planner_validation(outcome: _CallOutcome, input_data: NegotiationInput) -> ValidationResult:
    return _candidate_validation(
        input_data=input_data,
        blocks=outcome.parsed.get("blocks") if outcome.parsed else None,
        structure_passed=outcome.structure_passed,
        version_passed=outcome.version_passed,
        references_passed=outcome.references_passed,
        observed_versions=outcome.observed_versions,
        observed_references=outcome.observed_references,
        detail=outcome.detail,
    )


def _run_single_role(
    input_data: NegotiationInput,
    model: ModelClient,
    budget: RuntimeBudget,
    allowed_references: tuple[str, ...],
) -> NegotiationResult:
    calls: list[CallRecord] = []
    handoffs: list[RoleHandoff] = []
    planner = _call_role(
        index=1,
        role=ROLE_PLANNER,
        system_prompt=_SINGLE_ROLE_SYSTEM_PROMPT,
        payload={"input": input_data.to_model_payload()},
        input_data=input_data,
        model=model,
        budget=budget,
        allowed_references=allowed_references,
    )
    if planner.call is not None:
        calls.append(planner.call)
    if planner.stop_reason is not None:
        validation = _planner_validation(planner, input_data)
        handoffs.append(
            RoleHandoff(
                from_role=ROLE_PLANNER,
                to_role="final",
                summary={
                    "stop_reason": planner.stop_reason,
                    "structure_passed": planner.structure_passed,
                    "version_passed": planner.version_passed,
                    "references_passed": planner.references_passed,
                },
            )
        )
        return _finalize(
            input_data=input_data,
            model=model,
            status=STATUS_NEEDS_HUMAN,
            stop_reason=planner.stop_reason,
            candidate_blocks=planner.parsed.get("blocks") if planner.parsed else None,
            references=planner.parsed.get("references", ()) if planner.parsed else (),
            validation=validation,
            calls=calls,
            handoffs=handoffs,
            budget=budget,
        )

    assert planner.parsed is not None
    validation = _planner_validation(planner, input_data)
    handoffs.append(
        RoleHandoff(
            from_role=ROLE_PLANNER,
            to_role="final",
            summary={
                "block_count": len(planner.parsed["blocks"]),
                "reference_count": len(planner.parsed["references"]),
                "schedule_passed": validation.schedule_passed,
                "validation_passed": validation.passed,
            },
        )
    )
    if not validation.passed:
        return _finalize(
            input_data=input_data,
            model=model,
            status=STATUS_NEEDS_HUMAN,
            stop_reason=STOP_VALIDATION_FAILED,
            candidate_blocks=planner.parsed["blocks"],
            references=planner.parsed["references"],
            validation=validation,
            calls=calls,
            handoffs=handoffs,
            budget=budget,
        )
    return _finalize(
        input_data=input_data,
        model=model,
        status=STATUS_READY,
        stop_reason=STOP_PROPOSAL_READY,
        candidate_blocks=planner.parsed["blocks"],
        references=planner.parsed["references"],
        validation=validation,
        calls=calls,
        handoffs=handoffs,
        budget=budget,
    )


def _run_three_role(
    input_data: NegotiationInput,
    model: ModelClient,
    budget: RuntimeBudget,
    allowed_references: tuple[str, ...],
) -> NegotiationResult:
    calls: list[CallRecord] = []
    handoffs: list[RoleHandoff] = []
    base_payload = {"input": input_data.to_model_payload()}

    planner = _call_role(
        index=1,
        role=ROLE_PLANNER,
        system_prompt=_PLANNER_SYSTEM_PROMPT,
        payload=base_payload,
        input_data=input_data,
        model=model,
        budget=budget,
        allowed_references=allowed_references,
    )
    if planner.call is not None:
        calls.append(planner.call)
    planner_validation = _planner_validation(planner, input_data)
    if planner.stop_reason is not None:
        handoffs.append(
            RoleHandoff(
                from_role=ROLE_PLANNER,
                to_role="final",
                summary={
                    "stop_reason": planner.stop_reason,
                    "structure_passed": planner.structure_passed,
                    "version_passed": planner.version_passed,
                    "references_passed": planner.references_passed,
                },
            )
        )
        return _finalize(
            input_data=input_data,
            model=model,
            status=STATUS_NEEDS_HUMAN,
            stop_reason=planner.stop_reason,
            candidate_blocks=planner.parsed.get("blocks") if planner.parsed else None,
            references=planner.parsed.get("references", ()) if planner.parsed else (),
            validation=planner_validation,
            calls=calls,
            handoffs=handoffs,
            budget=budget,
        )

    assert planner.parsed is not None
    planner_proposal = {
        "role": planner.parsed["role"],
        "blocks": planner.parsed["blocks"],
        "references": list(planner.parsed["references"]),
        "reason_codes": list(planner.parsed["reason_codes"]),
        "needs_human": planner.parsed["needs_human"],
    }
    handoffs.append(
        RoleHandoff(
            from_role=ROLE_PLANNER,
            to_role=ROLE_NEGOTIATOR,
            summary={
                "block_count": len(planner.parsed["blocks"]),
                "reference_count": len(planner.parsed["references"]),
                "validation_passed": planner_validation.passed,
                "violation_codes": [item["code"] for item in planner_validation.violations],
            },
        )
    )

    negotiator = _call_role(
        index=2,
        role=ROLE_NEGOTIATOR,
        system_prompt=_NEGOTIATOR_SYSTEM_PROMPT,
        payload={
            "input": input_data.to_model_payload(),
            "planner_proposal": planner_proposal,
            "planner_validation": _validation_summary_for_model(planner_validation),
        },
        input_data=input_data,
        model=model,
        budget=budget,
        allowed_references=allowed_references,
    )
    if negotiator.call is not None:
        calls.append(negotiator.call)
    if negotiator.stop_reason is not None:
        validation = _candidate_validation(
            input_data=input_data,
            blocks=negotiator.parsed.get("blocks") if negotiator.parsed else None,
            structure_passed=negotiator.structure_passed,
            version_passed=negotiator.version_passed,
            references_passed=negotiator.references_passed,
            observed_versions=negotiator.observed_versions,
            observed_references=negotiator.observed_references,
            detail=negotiator.detail,
        )
        handoffs.append(
            RoleHandoff(
                from_role=ROLE_NEGOTIATOR,
                to_role="final",
                summary={
                    "stop_reason": negotiator.stop_reason,
                    "structure_passed": negotiator.structure_passed,
                    "version_passed": negotiator.version_passed,
                    "references_passed": negotiator.references_passed,
                },
            )
        )
        return _finalize(
            input_data=input_data,
            model=model,
            status=STATUS_NEEDS_HUMAN,
            stop_reason=negotiator.stop_reason,
            candidate_blocks=negotiator.parsed.get("blocks") if negotiator.parsed else None,
            references=negotiator.parsed.get("references", ()) if negotiator.parsed else (),
            validation=validation,
            calls=calls,
            handoffs=handoffs,
            budget=budget,
        )

    assert negotiator.parsed is not None
    if negotiator.parsed["decision"] == "counter":
        selected_blocks = negotiator.parsed["blocks"]
        selected_source = ROLE_NEGOTIATOR
    else:
        selected_blocks = planner.parsed["blocks"]
        selected_source = ROLE_PLANNER
    selected_validation = _candidate_validation(
        input_data=input_data,
        blocks=selected_blocks,
        structure_passed=True,
        version_passed=True,
        references_passed=True,
        observed_versions=negotiator.observed_versions or planner.observed_versions,
        observed_references=(
            negotiator.parsed["references"]
            if negotiator.parsed["decision"] == "counter"
            else planner.parsed["references"]
        ),
    )
    negotiator_proposal = {
        "role": negotiator.parsed["role"],
        "decision": negotiator.parsed["decision"],
        "blocks": negotiator.parsed["blocks"],
        "references": list(negotiator.parsed["references"]),
        "reason_codes": list(negotiator.parsed["reason_codes"]),
        "needs_human": negotiator.parsed["needs_human"],
    }
    handoffs.append(
        RoleHandoff(
            from_role=ROLE_NEGOTIATOR,
            to_role=ROLE_VALIDATOR,
            summary={
                "decision": negotiator.parsed["decision"],
                "block_count": len(negotiator.parsed["blocks"]),
                "reference_count": len(negotiator.parsed["references"]),
                "validation_passed": selected_validation.passed,
                "violation_codes": [item["code"] for item in selected_validation.violations],
            },
        )
    )

    validator = _call_role(
        index=3,
        role=ROLE_VALIDATOR,
        system_prompt=_VALIDATOR_SYSTEM_PROMPT,
        payload={
            "input": input_data.to_model_payload(),
            "planner_proposal": planner_proposal,
            "planner_validation": _validation_summary_for_model(planner_validation),
            "negotiator_proposal": negotiator_proposal,
            "negotiator_validation": _validation_summary_for_model(selected_validation),
        },
        input_data=input_data,
        model=model,
        budget=budget,
        allowed_references=allowed_references,
    )
    if validator.call is not None:
        calls.append(validator.call)
    if validator.stop_reason is not None:
        validation = _candidate_validation(
            input_data=input_data,
            blocks=validator.parsed.get("blocks") if validator.parsed else None,
            structure_passed=validator.structure_passed,
            version_passed=validator.version_passed,
            references_passed=validator.references_passed,
            observed_versions=validator.observed_versions,
            observed_references=validator.observed_references,
            detail=validator.detail,
        )
        handoffs.append(
            RoleHandoff(
                from_role=ROLE_VALIDATOR,
                to_role="final",
                summary={
                    "stop_reason": validator.stop_reason,
                    "structure_passed": validator.structure_passed,
                    "version_passed": validator.version_passed,
                    "references_passed": validator.references_passed,
                },
            )
        )
        return _finalize(
            input_data=input_data,
            model=model,
            status=STATUS_NEEDS_HUMAN,
            stop_reason=validator.stop_reason,
            candidate_blocks=validator.parsed.get("blocks") if validator.parsed else None,
            references=validator.parsed.get("references", ()) if validator.parsed else (),
            validation=validation,
            calls=calls,
            handoffs=handoffs,
            budget=budget,
        )

    assert validator.parsed is not None
    if validator.parsed["decision"] == "needs_human":
        validation = _candidate_validation(
            input_data=input_data,
            blocks=(),
            structure_passed=True,
            version_passed=True,
            references_passed=True,
            observed_versions=validator.observed_versions,
            observed_references=validator.observed_references,
            detail=STOP_CONFLICT_UNRESOLVED,
        )
        handoffs.append(
            RoleHandoff(
                from_role=ROLE_VALIDATOR,
                to_role="final",
                summary={
                    "decision": "needs_human",
                    "selected_source": "none",
                    "block_count": 0,
                },
            )
        )
        return _finalize(
            input_data=input_data,
            model=model,
            status=STATUS_NEEDS_HUMAN,
            stop_reason=STOP_CONFLICT_UNRESOLVED,
            candidate_blocks=(),
            references=validator.parsed["references"],
            validation=validation,
            calls=calls,
            handoffs=handoffs,
            budget=budget,
        )

    validator_blocks = validator.parsed["blocks"]
    expected_blocks = (
        planner.parsed["blocks"]
        if validator.parsed["selected_source"] == ROLE_PLANNER
        else negotiator.parsed["blocks"]
    )
    if not _blocks_equal(validator_blocks, expected_blocks):
        validation = _candidate_validation(
            input_data=input_data,
            blocks=validator_blocks,
            structure_passed=False,
            version_passed=True,
            references_passed=True,
            observed_versions=validator.observed_versions,
            observed_references=validator.observed_references,
            detail="selected_candidate_mismatch",
        )
        handoffs.append(
            RoleHandoff(
                from_role=ROLE_VALIDATOR,
                to_role="final",
                summary={
                    "decision": validator.parsed["decision"],
                    "selected_source": validator.parsed["selected_source"],
                    "candidate_mismatch": True,
                },
            )
        )
        return _finalize(
            input_data=input_data,
            model=model,
            status=STATUS_NEEDS_HUMAN,
            stop_reason=STOP_INVALID_STRUCTURE,
            candidate_blocks=validator_blocks,
            references=validator.parsed["references"],
            validation=validation,
            calls=calls,
            handoffs=handoffs,
            budget=budget,
        )

    final_validation = _candidate_validation(
        input_data=input_data,
        blocks=validator_blocks,
        structure_passed=True,
        version_passed=True,
        references_passed=True,
        observed_versions=validator.observed_versions,
        observed_references=validator.parsed["references"],
    )
    handoffs.append(
        RoleHandoff(
            from_role=ROLE_VALIDATOR,
            to_role="final",
            summary={
                "decision": validator.parsed["decision"],
                "selected_source": validator.parsed["selected_source"],
                "block_count": len(validator_blocks),
                "reference_count": len(validator.parsed["references"]),
                "validation_passed": final_validation.passed,
                "violation_codes": [item["code"] for item in final_validation.violations],
            },
        )
    )
    if not final_validation.passed:
        return _finalize(
            input_data=input_data,
            model=model,
            status=STATUS_NEEDS_HUMAN,
            stop_reason=STOP_VALIDATION_FAILED,
            candidate_blocks=validator_blocks,
            references=validator.parsed["references"],
            validation=final_validation,
            calls=calls,
            handoffs=handoffs,
            budget=budget,
        )
    return _finalize(
        input_data=input_data,
        model=model,
        status=STATUS_READY,
        stop_reason=STOP_PROPOSAL_READY,
        candidate_blocks=validator_blocks,
        references=validator.parsed["references"],
        validation=final_validation,
        calls=calls,
        handoffs=handoffs,
        budget=budget,
    )


def propose(
    input_data: NegotiationInput,
    model: ModelClient,
    *,
    runtime_budget: RuntimeBudget | None = None,
    memory_store: LayeredMemoryStore | None = None,
    hard_constraints: Sequence[Any] | None = None,
    history_probe: Any = None,
) -> NegotiationResult:
    """Produce one proposal-only result; never writes to a calendar or store."""

    if not isinstance(input_data, NegotiationInput):
        raise TypeError("input_data must be NegotiationInput")
    if model is None or not hasattr(model, "complete"):
        raise TypeError("model must implement complete(request)")
    budget = runtime_budget if runtime_budget is not None else RuntimeBudget(input_data.budget)
    if not isinstance(budget, RuntimeBudget):
        raise TypeError("runtime_budget must be RuntimeBudget")
    prepared_input = _prepare_memory_input(
        input_data,
        memory_store,
        hard_constraints=hard_constraints,
        history_probe=history_probe,
    )
    if _routine_replan_gate(prepared_input.snapshot):
        return _rule_path_result(prepared_input, model, budget)
    allowed_references = _allowed_references(prepared_input.snapshot)
    if prepared_input.mode == MODE_SINGLE_ROLE:
        return _run_single_role(prepared_input, model, budget, allowed_references)
    if prepared_input.mode == MODE_NEGOTIATION:
        return _run_three_role(prepared_input, model, budget, allowed_references)
    raise ValueError(f"unsupported mode: {prepared_input.mode}")


def run_single_role(
    input_data: NegotiationInput,
    model: ModelClient,
    *,
    runtime_budget: RuntimeBudget | None = None,
    memory_store: LayeredMemoryStore | None = None,
    hard_constraints: Sequence[Any] | None = None,
    history_probe: Any = None,
) -> NegotiationResult:
    return propose(
        replace(input_data, mode=MODE_SINGLE_ROLE),
        model,
        runtime_budget=runtime_budget,
        memory_store=memory_store,
        hard_constraints=hard_constraints,
        history_probe=history_probe,
    )


def run_three_role(
    input_data: NegotiationInput,
    model: ModelClient,
    *,
    runtime_budget: RuntimeBudget | None = None,
    memory_store: LayeredMemoryStore | None = None,
    hard_constraints: Sequence[Any] | None = None,
    history_probe: Any = None,
) -> NegotiationResult:
    return propose(
        replace(input_data, mode=MODE_NEGOTIATION),
        model,
        runtime_budget=runtime_budget,
        memory_store=memory_store,
        hard_constraints=hard_constraints,
        history_probe=history_probe,
    )


__all__ = [
    "NEGOTIATOR_SYSTEM_PROMPT",
    "PLANNER_SYSTEM_PROMPT",
    "SINGLE_ROLE_SYSTEM_PROMPT",
    "VALIDATOR_SYSTEM_PROMPT",
    "propose",
    "run_single_role",
    "run_three_role",
]


# Public prompt aliases are defined after the private constants to keep the
# runtime path explicit while allowing tests and reviewers to inspect them.
PLANNER_SYSTEM_PROMPT = _PLANNER_SYSTEM_PROMPT
SINGLE_ROLE_SYSTEM_PROMPT = _SINGLE_ROLE_SYSTEM_PROMPT
NEGOTIATOR_SYSTEM_PROMPT = _NEGOTIATOR_SYSTEM_PROMPT
VALIDATOR_SYSTEM_PROMPT = _VALIDATOR_SYSTEM_PROMPT
