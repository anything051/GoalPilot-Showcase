"""Read-only product views for the multi-page local GoalPilot workspace.

Every builder here is pure: it accepts the JSON-ready state mapping produced by
``LocalApp.state()`` (or a plain mapping) and returns a new JSON-ready view
model without reading files or mutating its input.

Progress figures come only from local synthetic/draft plan data.  When no plan
data exists the views return an explicit empty state instead of fabricating a
percentage or completion claim.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date, datetime, timedelta
from typing import Any


PLAN_VIEW_MODES = ("day", "week")
DAY_NAMES = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")

GOALS_EMPTY_MESSAGE = "尚无本地计划数据：生成并确认计划后，将在此按阶段与周汇总长期目标。"
COACH_EMPTY_MESSAGE = "尚无本地计划数据：生成草案或确认计划后，将在此汇总本周执行概览。"
PROGRESS_NOTE = "进度只按本地排程分钟汇总，不代表真实完成；无数据的阶段与周不推算进度。"
COACH_READ_ONLY_NOTE = (
    "教练页只读；任何写入（确认/拒绝/锁定/重排/记忆撤回）请前往规划页确认流程。"
)

SOURCE_LABELS = {
    "saved": "已保存计划",
    "local_draft": "本地草案（未确认）",
    "example_preview": "示例预览（只读，非真实进度）",
}

STAGE_TEMPLATES = (
    {
        "stage_id": "stage-1",
        "name": "阶段一 · 准备与排程",
        "start_offset_days": 0,
        "end_offset_days": 6,
        "milestones": ("完成当周排程并确认计划", "核对锁定块与忙碌冲突"),
    },
    {
        "stage_id": "stage-2",
        "name": "阶段二 · 执行与调整",
        "start_offset_days": 7,
        "end_offset_days": 13,
        "milestones": ("按周复盘执行情况", "处理冲突重排提案"),
    },
    {
        "stage_id": "stage-3",
        "name": "阶段三 · 复盘与收尾",
        "start_offset_days": 14,
        "end_offset_days": 20,
        "milestones": ("汇总完成与缺口", "复盘记忆偏好来源"),
    },
)

EVIDENCE_ITEMS = (
    {
        "label": "排程独立校验",
        "detail": "每个方案包含独立校验违规计数（本地合成计算）。",
        "kind": "evidence",
    },
    {
        "label": "记忆来源与撤回",
        "detail": "合成记忆记录、来源与撤回状态。",
        "kind": "evidence",
    },
    {
        "label": "真实浏览器 / 真机渲染",
        "detail": "未验证（沙盒限制）。",
        "kind": "unverified",
    },
    {
        "label": "真实日历 / 个人数据",
        "detail": "未接入。",
        "kind": "unverified",
    },
    {
        "label": "实际执行完成度",
        "detail": "未验证：本页只显示排程数据，不推断真实完成。",
        "kind": "unverified",
    },
)


def _parse_date(value: Any) -> date | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if len(text) < 10:
        return None
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def _parse_datetime(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def _overlaps(block: Mapping[str, Any], period: Mapping[str, Any]) -> bool:
    block_start = _parse_datetime(block.get("start"))
    block_end = _parse_datetime(block.get("end"))
    period_start = _parse_datetime(period.get("start"))
    period_end = _parse_datetime(period.get("end"))
    if None in (block_start, block_end, period_start, period_end):
        return False
    return block_start < period_end and period_start < block_end


def _block_id(block: Mapping[str, Any]) -> str:
    explicit = block.get("block_id")
    if isinstance(explicit, str) and explicit:
        return explicit
    return f"{block.get('task_id', '')}@{block.get('slot_id', '')}@{block.get('start', '')}"


def _options(plan: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    options = plan.get("options")
    if not isinstance(options, list):
        return []
    return [item for item in options if isinstance(item, Mapping)]


def _selected_option(
    plan: Mapping[str, Any],
    option_id: Any = None,
) -> Mapping[str, Any] | None:
    options = _options(plan)
    if option_id is not None:
        for option in options:
            if option.get("option_id") == option_id:
                return option
    return options[0] if options else None


def _int_value(value: Any) -> int:
    if isinstance(value, bool):
        return 0
    if isinstance(value, (int, float)):
        return int(value)
    return 0


def _totals(
    *,
    demand_minutes: int,
    capacity_minutes: int,
    scheduled_minutes: int,
    gap_minutes: int,
    block_count: int,
    locked_count: int,
    conflict_count: int,
) -> dict[str, int]:
    return {
        "demand_minutes": demand_minutes,
        "capacity_minutes": capacity_minutes,
        "scheduled_minutes": scheduled_minutes,
        "gap_minutes": gap_minutes,
        "block_count": block_count,
        "locked_count": locked_count,
        "conflict_count": conflict_count,
    }


def _empty_annotations() -> dict[str, Any]:
    return {
        "locked_block_ids": [],
        "conflict_block_ids": [],
        "gap_minutes": None,
        "has_gap": False,
        "gap_label": "无数据",
        "status": None,
        "infeasible": False,
    }


def _empty_plan_views(message: str = "") -> dict[str, Any]:
    empty_totals = _totals(
        demand_minutes=0,
        capacity_minutes=0,
        scheduled_minutes=0,
        gap_minutes=0,
        block_count=0,
        locked_count=0,
        conflict_count=0,
    )
    return {
        "has_plan": False,
        "status": None,
        "goal": "",
        "option_id": "",
        "annotations": _empty_annotations(),
        "totals": dict(empty_totals),
        "day": {
            "unit": "day",
            "days": [],
            "totals": dict(empty_totals),
            "annotations": _empty_annotations(),
        },
        "week": {
            "unit": "week",
            "weeks": [],
            "totals": dict(empty_totals),
            "annotations": _empty_annotations(),
        },
        "message": message,
    }


def build_plan_views(
    plan: Any,
    *,
    option_id: Any = None,
    locked_block_ids: Sequence[Any] = (),
) -> dict[str, Any]:
    """Build day and week projections from one plan with identical annotations."""

    if not isinstance(plan, Mapping):
        return _empty_plan_views()
    status = plan.get("status")
    if status not in ("feasible", "infeasible"):
        return _empty_plan_views(str(plan.get("message") or ""))

    locked_set = {
        item for item in (locked_block_ids or ()) if isinstance(item, str) and item
    }
    option = _selected_option(plan, option_id)
    raw_blocks = option.get("blocks") if isinstance(option, Mapping) else None
    blocks = (
        [block for block in raw_blocks if isinstance(block, Mapping)]
        if isinstance(raw_blocks, list)
        else []
    )
    raw_busy = plan.get("busy")
    busy_periods = (
        [
            period
            for period in raw_busy
            if isinstance(period, Mapping) and period.get("affects_plan")
        ]
        if isinstance(raw_busy, list)
        else []
    )
    raw_windows = plan.get("available_windows")
    windows = (
        [window for window in raw_windows if isinstance(window, Mapping)]
        if isinstance(raw_windows, list)
        else []
    )
    week_start = _parse_date(plan.get("week_start"))

    normalized_blocks: list[dict[str, Any]] = []
    for block in blocks:
        identifier = _block_id(block)
        block_start = _parse_date(block.get("start"))
        day_index: int | None = None
        if block_start is not None and week_start is not None:
            offset = (block_start - week_start).days
            if 0 <= offset < 7:
                day_index = offset
        conflicts = [
            str(period.get("label") or "忙碌")
            for period in busy_periods
            if _overlaps(block, period)
        ]
        normalized_blocks.append(
            {
                "block_id": identifier,
                "label": str(block.get("label") or block.get("task_id") or "块"),
                "task_id": str(block.get("task_id") or ""),
                "slot_id": str(block.get("slot_id") or ""),
                "start": str(block.get("start") or ""),
                "end": str(block.get("end") or ""),
                "date": block_start.isoformat() if block_start else "",
                "day_index": day_index,
                "minutes": _int_value(block.get("minutes")),
                "locked": bool(block.get("locked")) or identifier in locked_set,
                "locked_by_user": identifier in locked_set,
                "conflict": bool(conflicts),
                "conflicts_with": conflicts,
            }
        )

    demand_minutes = _int_value(plan.get("demand_minutes"))
    capacity_minutes = _int_value(plan.get("capacity_minutes"))
    gap_minutes = _int_value(plan.get("gap_minutes"))
    scheduled_minutes = sum(block["minutes"] for block in normalized_blocks)
    locked_ids = sorted(block["block_id"] for block in normalized_blocks if block["locked"])
    conflict_ids = sorted(
        block["block_id"] for block in normalized_blocks if block["conflict"]
    )
    gap_label = f"缺口 {gap_minutes} 分钟" if gap_minutes > 0 else "无缺口"
    annotations = {
        "locked_block_ids": locked_ids,
        "conflict_block_ids": conflict_ids,
        "gap_minutes": gap_minutes,
        "has_gap": gap_minutes > 0,
        "gap_label": gap_label,
        "status": status,
        "infeasible": status == "infeasible",
    }
    totals = _totals(
        demand_minutes=demand_minutes,
        capacity_minutes=capacity_minutes,
        scheduled_minutes=scheduled_minutes,
        gap_minutes=gap_minutes,
        block_count=len(normalized_blocks),
        locked_count=len(locked_ids),
        conflict_count=len(conflict_ids),
    )

    days: list[dict[str, Any]] = []
    for offset in range(7):
        day_date = week_start + timedelta(days=offset) if week_start else None
        day_windows = [
            window for window in windows if _int_value(window.get("day_index")) == offset
        ]
        day_blocks = [block for block in normalized_blocks if block["day_index"] == offset]
        day_busy = (
            [
                period
                for period in busy_periods
                if _parse_date(period.get("start")) == day_date
            ]
            if day_date is not None
            else []
        )
        days.append(
            {
                "unit": "day",
                "day_index": offset,
                "day_name": DAY_NAMES[offset],
                "date": day_date.isoformat() if day_date else "",
                "available_minutes": sum(
                    _int_value(window.get("minutes")) for window in day_windows
                ),
                "scheduled_minutes": sum(block["minutes"] for block in day_blocks),
                "blocks": [dict(block) for block in day_blocks],
                "busy": [
                    {
                        "label": str(period.get("label") or "忙碌"),
                        "start": str(period.get("start") or ""),
                        "end": str(period.get("end") or ""),
                        "overlap_minutes": _int_value(period.get("overlap_minutes")),
                    }
                    for period in day_busy
                ],
                "block_count": len(day_blocks),
                "locked_count": sum(1 for block in day_blocks if block["locked"]),
                "conflict_count": sum(1 for block in day_blocks if block["conflict"]),
            }
        )

    week_end = (week_start + timedelta(days=6)).isoformat() if week_start else ""
    week_unit = {
        "unit": "week",
        "week_start": week_start.isoformat() if week_start else "",
        "week_end": week_end,
        "goal": str(plan.get("goal") or ""),
        "status": status,
        "demand_minutes": demand_minutes,
        "capacity_minutes": capacity_minutes,
        "scheduled_minutes": scheduled_minutes,
        "gap_minutes": gap_minutes,
        "has_gap": gap_minutes > 0,
        "gap_label": gap_label,
        "block_count": len(normalized_blocks),
        "locked_count": len(locked_ids),
        "conflict_count": len(conflict_ids),
        "locked_block_ids": locked_ids,
        "conflict_block_ids": conflict_ids,
        "days": [
            {
                "date": day["date"],
                "day_index": day["day_index"],
                "day_name": day["day_name"],
                "available_minutes": day["available_minutes"],
                "scheduled_minutes": day["scheduled_minutes"],
                "block_count": day["block_count"],
                "locked_count": day["locked_count"],
                "conflict_count": day["conflict_count"],
            }
            for day in days
        ],
        "blocks": [dict(block) for block in normalized_blocks],
    }

    return {
        "has_plan": True,
        "status": status,
        "goal": str(plan.get("goal") or ""),
        "option_id": str(option.get("option_id") or "") if isinstance(option, Mapping) else "",
        "annotations": annotations,
        "totals": dict(totals),
        "day": {
            "unit": "day",
            "days": days,
            "totals": dict(totals),
            "annotations": dict(annotations),
        },
        "week": {
            "unit": "week",
            "weeks": [week_unit],
            "totals": dict(totals),
            "annotations": dict(annotations),
        },
        "message": "",
    }


def _active_plan(state: Mapping[str, Any]) -> dict[str, Any] | None:
    saved = state.get("saved")
    if isinstance(saved, Mapping) and isinstance(saved.get("plan"), Mapping):
        return {
            "plan": saved["plan"],
            "source": "saved",
            "saved_at": saved.get("saved_at"),
            "selected_option_id": saved.get("selected_option_id"),
        }
    draft = state.get("draft")
    if isinstance(draft, Mapping):
        source = "example_preview" if state.get("draft_source") == "example" else "local_draft"
        return {
            "plan": draft,
            "source": source,
            "saved_at": None,
            "selected_option_id": None,
        }
    return None


def build_goals_view(state: Any) -> dict[str, Any]:
    """Build the long-term goals page: stages plus weekly plan aggregation."""

    if not isinstance(state, Mapping):
        state = {}
    active = _active_plan(state)
    if active is None:
        return {
            "has_data": False,
            "empty_message": GOALS_EMPTY_MESSAGE,
            "data_source": None,
            "source_label": "无数据",
            "synthetic_stage_template": True,
            "progress_note": PROGRESS_NOTE,
            "stages": [],
        }

    plan = active["plan"]
    source = active["source"]
    locked = state.get("locked_block_ids")
    locked_ids = list(locked) if isinstance(locked, list) else []
    plan_views = build_plan_views(
        plan,
        option_id=active.get("selected_option_id"),
        locked_block_ids=locked_ids,
    )
    totals = plan_views["totals"]
    week_start = _parse_date(plan.get("week_start"))
    status = plan.get("status")
    scheduled = totals["scheduled_minutes"]
    demand = totals["demand_minutes"]
    gap = totals["gap_minutes"]

    stages: list[dict[str, Any]] = []
    for template in STAGE_TEMPLATES:
        if week_start is not None:
            start: date | None = week_start + timedelta(days=template["start_offset_days"])
            end: date | None = week_start + timedelta(days=template["end_offset_days"])
        else:
            start = end = None
        in_stage = bool(
            week_start is not None and start is not None and end is not None
            and start <= week_start <= end
        )
        weeks: list[dict[str, Any]] = []
        if in_stage:
            weeks.append(
                {
                    "week_start": week_start.isoformat(),
                    "week_end": (week_start + timedelta(days=6)).isoformat(),
                    "week_goal": str(plan.get("goal") or ""),
                    "status": status,
                    "planned_minutes": scheduled,
                    "demand_minutes": demand,
                    "capacity_minutes": totals["capacity_minutes"],
                    "gap_minutes": gap,
                    "gap_label": f"缺口 {gap} 分钟" if gap > 0 else "无缺口",
                    "completion_label": f"已排程 {scheduled} / 需求 {demand} 分钟",
                    "block_count": totals["block_count"],
                    "locked_count": totals["locked_count"],
                    "conflict_count": totals["conflict_count"],
                }
            )
            gap_suffix = f"，缺口 {gap} 分钟" if gap > 0 else ""
            progress = {
                "known": True,
                "scheduled_minutes": scheduled,
                "demand_minutes": demand,
                "gap_minutes": gap,
                "label": f"排程覆盖 {scheduled}/{demand} 分钟{gap_suffix}",
                "is_real_completion": False,
            }
            milestone_status = "有排程数据（非完成）"
        else:
            progress = {
                "known": False,
                "scheduled_minutes": None,
                "demand_minutes": None,
                "gap_minutes": None,
                "label": "无数据",
                "is_real_completion": False,
            }
            milestone_status = "无数据"
        stages.append(
            {
                "stage_id": template["stage_id"],
                "name": template["name"],
                "start": start.isoformat() if start else "",
                "end": end.isoformat() if end else "",
                "milestones": [
                    {"title": title, "status": milestone_status}
                    for title in template["milestones"]
                ],
                "progress": progress,
                "weeks": weeks,
            }
        )

    return {
        "has_data": True,
        "empty_message": "",
        "data_source": source,
        "source_label": SOURCE_LABELS.get(source, source),
        "synthetic_stage_template": True,
        "progress_note": PROGRESS_NOTE,
        "stages": stages,
    }


def build_coach_view(state: Any) -> dict[str, Any]:
    """Build the read-only coach page summary from local state."""

    if not isinstance(state, Mapping):
        state = {}
    active = _active_plan(state)
    if active is None:
        overview: dict[str, Any] = {
            "has_data": False,
            "empty_message": COACH_EMPTY_MESSAGE,
            "source": None,
            "source_label": "无数据",
        }
    else:
        plan = active["plan"]
        locked = state.get("locked_block_ids")
        locked_ids = list(locked) if isinstance(locked, list) else []
        views = build_plan_views(
            plan,
            option_id=active.get("selected_option_id"),
            locked_block_ids=locked_ids,
        )
        totals = views["totals"]
        option = _selected_option(plan, active.get("selected_option_id"))
        overview = {
            "has_data": True,
            "empty_message": "",
            "source": active["source"],
            "source_label": SOURCE_LABELS.get(active["source"], active["source"]),
            "goal": str(plan.get("goal") or ""),
            "status": plan.get("status"),
            "week_start": str(plan.get("week_start") or ""),
            "deadline": str(plan.get("deadline") or ""),
            "demand_minutes": totals["demand_minutes"],
            "capacity_minutes": totals["capacity_minutes"],
            "scheduled_minutes": totals["scheduled_minutes"],
            "gap_minutes": totals["gap_minutes"],
            "gap_label": views["annotations"]["gap_label"],
            "option_count": len(_options(plan)),
            "selected_option_id": str(option.get("option_id") or "")
            if isinstance(option, Mapping)
            else "",
            "block_count": totals["block_count"],
            "locked_count": totals["locked_count"],
            "conflict_count": totals["conflict_count"],
            "saved_at": active.get("saved_at"),
            "is_real_completion": False,
        }

    memory = state.get("memory")
    memory_items: list[dict[str, Any]] = []
    memory_suggestions: list[dict[str, Any]] = []
    if isinstance(memory, Mapping):
        raw_items = memory.get("items")
        if isinstance(raw_items, list):
            for item in raw_items:
                if not isinstance(item, Mapping):
                    continue
                status = str(item.get("status") or "active")
                memory_items.append(
                    {
                        "source_id": str(item.get("source_id") or ""),
                        "preference": str(item.get("preference") or "无证据记录"),
                        "source": str(item.get("source") or "无证据记录"),
                        "applies_because": str(item.get("applies_because") or "无证据记录"),
                        "status": status,
                        "status_label": "已撤回" if status == "revoked" else "有效",
                    }
                )
        raw_suggestions = memory.get("suggestions")
        if isinstance(raw_suggestions, list):
            for suggestion in raw_suggestions:
                if not isinstance(suggestion, Mapping):
                    continue
                based_on = suggestion.get("based_on")
                memory_suggestions.append(
                    {
                        "text": str(suggestion.get("text") or ""),
                        "based_on": [
                            str(entry)
                            for entry in (based_on if isinstance(based_on, list) else [])
                            if isinstance(entry, str)
                        ],
                    }
                )

    records: list[dict[str, Any]] = []
    last_error = state.get("last_error")
    if isinstance(last_error, Mapping):
        records.append(
            {
                "kind": "refusal",
                "label": "输入被拒（未修改状态）",
                "detail": str(last_error.get("message") or "输入无效"),
                "next_step": str(last_error.get("next_step") or ""),
            }
        )
    if state.get("draft_rejected"):
        records.append(
            {
                "kind": "rejected",
                "label": "提案被拒绝",
                "detail": "拒绝不会覆盖已保存计划。",
                "next_step": "修改输入后重新生成草案。",
            }
        )
    proposal = state.get("proposal")
    if isinstance(proposal, Mapping):
        proposal_status = proposal.get("status")
        if proposal_status == "rejected":
            records.append(
                {
                    "kind": "rejected",
                    "label": "重排提案被拒绝",
                    "detail": "已保留原已保存计划。",
                    "next_step": "可调整锁定块后重新生成重排提案。",
                }
            )
        elif proposal_status == "invalidated":
            records.append(
                {
                    "kind": "invalidated",
                    "label": "提案已失效",
                    "detail": str(
                        proposal.get("invalidated_reason") or "基础版本或锁定已变更。"
                    ),
                    "next_step": "请重新生成重排提案。",
                }
            )
    replan_candidates = (state.get("replan_failure"), state.get("replan"))
    seen_replan_statuses: set[str] = set()
    for replan in replan_candidates:
        if not isinstance(replan, Mapping):
            continue
        replan_status = str(replan.get("status") or "")
        if replan_status not in ("conflict", "infeasible", "invalid"):
            continue
        if replan_status in seen_replan_statuses:
            continue
        seen_replan_statuses.add(replan_status)
        reasons = replan.get("reasons")
        detail = (
            "；".join(str(reason) for reason in reasons)
            if isinstance(reasons, list)
            else ""
        )
        records.append(
            {
                "kind": "needs_human",
                "label": "重排转人工处理",
                "detail": detail or replan_status,
                "next_step": "请检查锁定块与忙碌时段后重试。",
            }
        )

    return {
        "read_only": True,
        "write_note": COACH_READ_ONLY_NOTE,
        "week_overview": overview,
        "memory_preferences": memory_items,
        "memory_suggestions": memory_suggestions,
        "memory_empty_message": "尚无合成记忆记录。" if not memory_items else "",
        "refusal_handoff_records": records,
        "refusal_handoff_empty_message": "暂无拒答或转人工记录。" if not records else "",
        "evidence_items": [dict(item) for item in EVIDENCE_ITEMS],
    }


__all__ = [
    "PLAN_VIEW_MODES",
    "DAY_NAMES",
    "GOALS_EMPTY_MESSAGE",
    "COACH_EMPTY_MESSAGE",
    "PROGRESS_NOTE",
    "COACH_READ_ONLY_NOTE",
    "build_plan_views",
    "build_goals_view",
    "build_coach_view",
]
