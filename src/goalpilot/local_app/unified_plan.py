"""Pure four-week unified planning model for the four-week local UI.

The module keeps the synthetic four-week sample, editable draft validation,
deterministic schedule projection, traceable diffs, and proposal lifecycle
separate from the legacy single-week planner.  It reuses the existing
``goalpilot.schedule.solve`` and ``goalpilot.validate.validate`` contracts and
never performs network or filesystem I/O.
"""

from __future__ import annotations

import copy
import hashlib
import json
from collections.abc import Mapping, Sequence
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from goalpilot.schedule import FEASIBLE, solve
from goalpilot.validate import validate


APP_TZ = ZoneInfo("Asia/Shanghai")
UNIFIED_SCHEMA_VERSION = 1
UNIFIED_SAMPLE_ID = "demo-four-week-synthetic-v1"
UNIFIED_DEFAULT_OWNER = "synthetic-local-user"
UNIFIED_DRAFT_ID = "demo-editable-draft-v1"
UNIFIED_WEEK_COUNT = 4
UNIFIED_DAY_START = time(9, 0)
UNIFIED_DAY_END = time(11, 0)
UNIFIED_DAY_KEYS = ("mon", "tue", "wed", "thu", "fri")
UNIFIED_DAY_NAMES = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")

UNIFIED_STATUS_DRAFT = "draft"
UNIFIED_STATUS_CONFIRMED = "confirmed"
UNIFIED_STATUS_REJECTED = "rejected"
UNIFIED_STATUS_INVALIDATED = "invalidated"
UNIFIED_STATUS_CONFLICT = "conflict"

UNIFIED_PROPOSAL_STATUSES = (
    UNIFIED_STATUS_DRAFT,
    UNIFIED_STATUS_CONFIRMED,
    UNIFIED_STATUS_REJECTED,
    UNIFIED_STATUS_INVALIDATED,
)

UNIFIED_SOURCE_EMPTY = "empty"
UNIFIED_SOURCE_EXAMPLE = "example_preview"
UNIFIED_SOURCE_DRAFT = "local_draft"

UNIFIED_EMPTY_MESSAGE = "尚无四周草案：加载合成示例并复制为可编辑草案后开始。"
UNIFIED_SYNTHETIC_NOTE = (
    "四周作品集为离线合成示例；排程分钟不等于真实完成，缺少执行证据的任务标为未知。"
)

UNIFIED_DEMO_DURATION_SECONDS = 180
UNIFIED_DEMO_RESET = {
    "label": "重置演示",
    "expected": (
        "回到可编辑合成草案初始态：需求 1260 分钟、0 个锁定块、无提案、未确认；"
        "全部任务 ID 保持不变。"
    ),
    "recovery": (
        "若重置失败，点击“刷新四周状态”后重试；记忆撤回 tombstone 为持久审计记录，"
        "不会因重置而复活。"
    ),
}
UNIFIED_DEMO_STEPS = (
    {
        "step": 1,
        "window": "0–30 秒",
        "title": "四周拆解与锁定面试",
        "expected": (
            "统一四周页显示 4 周、4 个里程碑、12 个任务；w2-interview 的排程块标为已锁定，"
            "目标与排程对照可见。"
        ),
        "operation": (
            "点击“重置演示”后点击“下一步”：加载可编辑合成草案并锁定模拟面试块。"
        ),
        "recovery": (
            "若接口失败，点击“刷新四周状态”；若版本冲突，先重置演示再重试。"
            "锁定失败时确认 w2-interview 仍有未锁定排程块。"
        ),
    },
    {
        "step": 2,
        "window": "30–90 秒",
        "title": "减少 120 分钟并显式取舍",
        "expected": (
            "需求从 1260 降至 1140 分钟；锁定块保持不动，三角色离线协商给出移动差异与折叠依据。"
        ),
        "operation": (
            "点击“下一步”：把 w4-thesis-draft 从 180 分钟改为 60 分钟，"
            "并以三角色离线协商生成取舍提案（3 次离线脚本调用）。"
        ),
        "recovery": (
            "若重排阻断，按提示调整需求、截止或预算，或解锁后重新生成；不要静默压缩缺口。"
        ),
    },
    {
        "step": 3,
        "window": "90–140 秒",
        "title": "拒绝后主动重算",
        "expected": (
            "拒绝后计划不变；随后显式重新生成新提案，旧提案留在历史，不自动写入。"
        ),
        "operation": (
            "点击“下一步”：拒绝当前提案，再主动重新生成；确认草案仍为 1140 分钟且未确认。"
        ),
        "recovery": (
            "若提案已失效或版本不匹配，刷新状态并重新生成；若拒绝失败，先核对提案状态仍为待确认。"
        ),
    },
    {
        "step": 4,
        "window": "140–180 秒",
        "title": "校验确认与只读证据",
        "expected": (
            "显式确认后显示已确认计划；只读证据面板展开，列出模式、来源 ID、层级、校验结果与未验证项。"
        ),
        "operation": (
            "点击“下一步”：确认当前提案并展开只读证据；完成状态仍标为未知，不冒充真实完成。"
        ),
        "recovery": (
            "若确认冲突，重新生成提案后确认；若证据缺失，刷新状态并检查本地合成记录。"
        ),
    },
)


def unified_demo_script() -> dict[str, Any]:
    """Return the resettable three-minute demo script metadata."""

    return {
        "title": "三分钟演示（离线合成，可重置）",
        "duration_seconds": UNIFIED_DEMO_DURATION_SECONDS,
        "resettable": True,
        "reset": copy.deepcopy(UNIFIED_DEMO_RESET),
        "steps": [copy.deepcopy(step) for step in UNIFIED_DEMO_STEPS],
    }

_TASK_PATCH_FIELDS = frozenset(
    {"task_id", "title", "minutes", "due_date", "priority", "min_block", "splittable", "depends_on"}
)


class UnifiedPlanError(ValueError):
    """Validation error carrying JSON-ready field issues."""

    def __init__(self, issues: Sequence[Mapping[str, str]]) -> None:
        self.issues = tuple(dict(issue) for issue in issues)
        message = self.issues[0]["message"] if self.issues else "四周草案无效"
        super().__init__(message)


def _issue(field: str, message: str, next_step: str) -> dict[str, str]:
    return {"field": field, "message": message, "next_step": next_step}


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _clone(value: Any) -> Any:
    return json.loads(_canonical(value))


def _parse_date(value: Any, field: str) -> date:
    if not isinstance(value, str) or not value.strip():
        raise UnifiedPlanError([_issue(field, "日期不能为空", "使用 YYYY-MM-DD")])
    try:
        return date.fromisoformat(value.strip()[:10])
    except ValueError as exc:
        raise UnifiedPlanError([_issue(field, "日期格式无效", "使用 YYYY-MM-DD")]) from exc


def _parse_datetime(value: Any, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise UnifiedPlanError([_issue(field, "日期时间不能为空", "使用 ISO 8601 日期时间")])
    text = value.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise UnifiedPlanError([_issue(field, "日期时间格式无效", "使用 ISO 8601 日期时间")]) from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        parsed = parsed.replace(tzinfo=APP_TZ)
    return parsed.astimezone(APP_TZ)


def _minute(value: datetime) -> int:
    return int(value.timestamp() // 60)


def _iso_from_minute(value: int) -> str:
    return datetime.fromtimestamp(value * 60, tz=APP_TZ).isoformat(timespec="seconds")


def _positive_int(value: Any, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise UnifiedPlanError([_issue(field, "必须是正整数", "填写大于 0 的整数")])
    return value


def _nonnegative_int(value: Any, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise UnifiedPlanError([_issue(field, "必须是非负整数", "填写不小于 0 的整数")])
    return value


def _sample_task(
    task_id: str,
    title: str,
    minutes: int,
    due_date: str,
    *,
    priority: int = 1,
    min_block: int = 30,
    splittable: bool = True,
    depends_on: Sequence[str] = (),
) -> dict[str, Any]:
    return {
        "task_id": task_id,
        "title": title,
        "minutes": minutes,
        "due_date": due_date,
        "priority": priority,
        "min_block": min_block,
        "splittable": splittable,
        "depends_on": list(depends_on),
    }


def four_week_sample() -> dict[str, Any]:
    """Return the canonical synthetic four-week portfolio sample."""

    return {
        "schema_version": UNIFIED_SCHEMA_VERSION,
        "sample_id": UNIFIED_SAMPLE_ID,
        "draft_id": UNIFIED_DRAFT_ID,
        "source": "synthetic",
        "read_only": True,
        "goal": {
            "goal_id": "goal-demo-four-week-portfolio",
            "title": "四周完成求职准备与毕设作品集",
            "start_date": "2026-12-28",
            "deadline": "2027-01-24T18:00:00+08:00",
        },
        "milestones": [
            {
                "milestone_id": "ms-w1",
                "title": "完成求职材料与文献综述",
                "due_date": "2027-01-01",
                "week_id": "week-1",
                "task_ids": ["w1-job-materials", "w1-thesis-lit"],
            },
            {
                "milestone_id": "ms-w2",
                "title": "完成模拟面试与实验设计",
                "due_date": "2027-01-08",
                "week_id": "week-2",
                "task_ids": ["w2-interview", "w2-thesis-design"],
            },
            {
                "milestone_id": "ms-w3",
                "title": "完成投递跟进与原型",
                "due_date": "2027-01-15",
                "week_id": "week-3",
                "task_ids": ["w3-applications", "w3-thesis-prototype"],
            },
            {
                "milestone_id": "ms-w4",
                "title": "完成论文初稿与演示",
                "due_date": "2027-01-22",
                "week_id": "week-4",
                "task_ids": ["w4-thesis-draft", "w4-demo"],
            },
        ],
        "weeks": [
            {
                "week_id": "week-1",
                "week_start": "2026-12-28",
                "week_end": "2027-01-03",
                "focus": "求职材料、文献与刷题",
                "tasks": [
                    _sample_task("w1-job-materials", "整理求职材料", 120, "2027-01-03T18:00:00+08:00", priority=1),
                    _sample_task("w1-thesis-lit", "完成文献综述", 120, "2027-01-03T18:00:00+08:00", priority=2),
                    _sample_task("w1-algo", "算法专题练习", 60, "2027-01-03T18:00:00+08:00", priority=3),
                ],
            },
            {
                "week_id": "week-2",
                "week_start": "2027-01-04",
                "week_end": "2027-01-10",
                "focus": "模拟面试与实验设计",
                "tasks": [
                    _sample_task("w2-interview", "完成模拟面试", 120, "2027-01-10T18:00:00+08:00", priority=1),
                    _sample_task("w2-thesis-design", "完成实验设计", 120, "2027-01-10T18:00:00+08:00", priority=2),
                    _sample_task("w2-algo", "算法专题练习", 60, "2027-01-10T18:00:00+08:00", priority=3),
                ],
            },
            {
                "week_id": "week-3",
                "week_start": "2027-01-11",
                "week_end": "2027-01-17",
                "focus": "投递跟进与原型实现",
                "tasks": [
                    _sample_task("w3-applications", "投递并跟进岗位", 90, "2027-01-17T18:00:00+08:00", priority=1),
                    _sample_task("w3-thesis-prototype", "实现毕设原型", 180, "2027-01-17T18:00:00+08:00", priority=2),
                    _sample_task("w3-algo", "算法专题练习", 60, "2027-01-17T18:00:00+08:00", priority=3),
                ],
            },
            {
                "week_id": "week-4",
                "week_start": "2027-01-18",
                "week_end": "2027-01-24",
                "focus": "论文初稿、复盘与演示",
                "tasks": [
                    _sample_task("w4-thesis-draft", "完成论文初稿", 180, "2027-01-24T18:00:00+08:00", priority=1),
                    _sample_task("w4-review", "面试与项目复盘", 90, "2027-01-24T18:00:00+08:00", priority=2),
                    _sample_task("w4-demo", "整理项目演示", 60, "2027-01-24T18:00:00+08:00", priority=3),
                ],
            },
        ],
        "busy": [
            {
                "start": "2026-12-30T09:00:00+08:00",
                "end": "2026-12-30T10:00:00+08:00",
                "label": "课程答辩",
            },
            {
                "start": "2027-01-06T10:00:00+08:00",
                "end": "2027-01-06T11:00:00+08:00",
                "label": "组会",
            },
            {
                "start": "2027-01-13T09:00:00+08:00",
                "end": "2027-01-13T10:00:00+08:00",
                "label": "面试",
            },
            {
                "start": "2027-01-20T09:00:00+08:00",
                "end": "2027-01-20T10:00:00+08:00",
                "label": "体检",
            },
        ],
    }


def copy_four_week_sample() -> dict[str, Any]:
    """Return an editable deep copy that keeps every task ID stable."""

    sample = four_week_sample()
    sample["read_only"] = False
    sample["draft_id"] = UNIFIED_DRAFT_ID
    return sample


def four_week_gap_sample() -> dict[str, Any]:
    """Return the read-only counter-example whose first-week demand exceeds capacity."""

    sample = four_week_sample()
    sample["weeks"][0]["tasks"][0]["minutes"] = 720
    sample["sample_id"] = "demo-four-week-gap-synthetic-v1"
    return normalize_unified_draft(sample)


def normalize_unified_draft(raw: Any) -> dict[str, Any]:
    """Validate and normalize an editable four-week draft."""

    if not isinstance(raw, Mapping):
        raise UnifiedPlanError([_issue("draft", "草案必须是 JSON 对象", "加载合成示例或复制为可编辑草案")])

    issues: list[dict[str, str]] = []
    goal_raw = raw.get("goal")
    if not isinstance(goal_raw, Mapping):
        issues.append(_issue("goal", "缺少目标对象", "提供 goal.title 与 goal.deadline"))
        goal_raw = {}
    title = goal_raw.get("title")
    if not isinstance(title, str) or not title.strip():
        issues.append(_issue("goal.title", "目标标题不能为空", "填写目标标题"))
        title = "未命名目标"
    if len(title.strip()) > 120:
        issues.append(_issue("goal.title", "目标标题不能超过 120 个字符", "缩短目标标题"))
    goal_id = goal_raw.get("goal_id")
    if not isinstance(goal_id, str) or not goal_id.strip():
        goal_id = "goal-demo-four-week-portfolio"
    try:
        start_date = _parse_date(goal_raw.get("start_date", "2026-12-28"), "goal.start_date")
    except UnifiedPlanError as exc:
        issues.extend(exc.issues)
        start_date = date(2026, 12, 28)
    try:
        deadline = _parse_datetime(goal_raw.get("deadline"), "goal.deadline")
    except UnifiedPlanError as exc:
        issues.extend(exc.issues)
        deadline = datetime(2027, 1, 24, 18, 0, tzinfo=APP_TZ)

    raw_weeks = raw.get("weeks")
    if not isinstance(raw_weeks, list) or len(raw_weeks) != UNIFIED_WEEK_COUNT:
        issues.append(_issue("weeks", f"必须包含 {UNIFIED_WEEK_COUNT} 周", "保留四周结构"))
        raw_weeks = list(raw_weeks) if isinstance(raw_weeks, list) else []

    weeks: list[dict[str, Any]] = []
    task_ids: set[str] = set()
    for week_index in range(UNIFIED_WEEK_COUNT):
        item = raw_weeks[week_index] if week_index < len(raw_weeks) else {}
        if not isinstance(item, Mapping):
            issues.append(_issue(f"weeks[{week_index}]", "周对象必须是 JSON 对象", "检查周结构"))
            item = {}
        week_id = item.get("week_id")
        if not isinstance(week_id, str) or not week_id.strip():
            week_id = f"week-{week_index + 1}"
        try:
            week_start = _parse_date(item.get("week_start"), f"weeks[{week_index}].week_start")
            week_end = _parse_date(item.get("week_end"), f"weeks[{week_index}].week_end")
        except UnifiedPlanError as exc:
            issues.extend(exc.issues)
            week_start = start_date + timedelta(days=week_index * 7)
            week_end = week_start + timedelta(days=6)
        if week_end < week_start:
            issues.append(_issue(f"weeks[{week_index}].week_end", "周结束日期不能早于开始日期", "修正周日期"))
        raw_tasks = item.get("tasks")
        if not isinstance(raw_tasks, list) or not raw_tasks:
            issues.append(_issue(f"weeks[{week_index}].tasks", "每周至少需要一个任务", "保留或添加周任务"))
            raw_tasks = []
        tasks: list[dict[str, Any]] = []
        for task_index, task_raw in enumerate(raw_tasks):
            field = f"weeks[{week_index}].tasks[{task_index}]"
            if not isinstance(task_raw, Mapping):
                issues.append(_issue(field, "任务必须是 JSON 对象", "检查任务结构"))
                continue
            task_id = task_raw.get("task_id")
            if not isinstance(task_id, str) or not task_id.strip():
                issues.append(_issue(f"{field}.task_id", "任务 ID 不能为空", "保留稳定任务 ID"))
                continue
            task_id = task_id.strip()
            if task_id in task_ids:
                issues.append(_issue(f"{field}.task_id", f"任务 ID 重复：{task_id}", "使用唯一任务 ID"))
            task_ids.add(task_id)
            task_title = task_raw.get("title")
            if not isinstance(task_title, str) or not task_title.strip():
                issues.append(_issue(f"{field}.title", "任务标题不能为空", "填写任务标题"))
                task_title = task_id
            try:
                minutes = _positive_int(task_raw.get("minutes"), f"{field}.minutes")
            except UnifiedPlanError as exc:
                issues.extend(exc.issues)
                minutes = 1
            try:
                due_date = _parse_datetime(task_raw.get("due_date"), f"{field}.due_date")
            except UnifiedPlanError as exc:
                issues.extend(exc.issues)
                due_date = datetime.combine(week_end, time(18, 0), tzinfo=APP_TZ)
            priority = task_raw.get("priority", 1)
            if isinstance(priority, bool) or not isinstance(priority, int):
                issues.append(_issue(f"{field}.priority", "优先级必须是整数", "使用整数优先级"))
                priority = 1
            min_block = task_raw.get("min_block", 1)
            if isinstance(min_block, bool) or not isinstance(min_block, int) or min_block <= 0:
                issues.append(_issue(f"{field}.min_block", "最小块时长必须是正整数", "使用正整数"))
                min_block = 1
            splittable = task_raw.get("splittable", True)
            if not isinstance(splittable, bool):
                issues.append(_issue(f"{field}.splittable", "splittable 必须是布尔值", "使用 true 或 false"))
                splittable = True
            depends_raw = task_raw.get("depends_on", [])
            if not isinstance(depends_raw, list) or any(not isinstance(dep, str) or not dep for dep in depends_raw):
                issues.append(_issue(f"{field}.depends_on", "依赖必须是任务 ID 字符串数组", "使用任务 ID 数组"))
                depends_raw = []
            tasks.append(
                {
                    "task_id": task_id,
                    "title": task_title.strip(),
                    "minutes": minutes,
                    "due_date": due_date.isoformat(timespec="seconds"),
                    "priority": priority,
                    "min_block": min_block,
                    "splittable": splittable,
                    "depends_on": list(dict.fromkeys(depends_raw)),
                }
            )
        weeks.append(
            {
                "week_id": week_id.strip(),
                "week_start": week_start.isoformat(),
                "week_end": week_end.isoformat(),
                "focus": str(item.get("focus") or ""),
                "tasks": tasks,
            }
        )

    for week in weeks:
        for task in week["tasks"]:
            unknown_dep = sorted(set(task["depends_on"]) - task_ids)
            if unknown_dep:
                issues.append(
                    _issue(
                        f"task:{task['task_id']}.depends_on",
                        "依赖引用了不存在的任务：" + "、".join(unknown_dep),
                        "只引用当前草案中的任务 ID",
                    )
                )

    raw_milestones = raw.get("milestones")
    milestones: list[dict[str, Any]] = []
    milestone_ids: set[str] = set()
    if not isinstance(raw_milestones, list):
        issues.append(_issue("milestones", "里程碑必须是数组", "保留有日期的里程碑"))
        raw_milestones = []
    for index, milestone_raw in enumerate(raw_milestones):
        field = f"milestones[{index}]"
        if not isinstance(milestone_raw, Mapping):
            issues.append(_issue(field, "里程碑必须是 JSON 对象", "检查里程碑结构"))
            continue
        milestone_id = milestone_raw.get("milestone_id")
        if not isinstance(milestone_id, str) or not milestone_id.strip():
            issues.append(_issue(f"{field}.milestone_id", "里程碑 ID 不能为空", "保留稳定里程碑 ID"))
            continue
        if milestone_id in milestone_ids:
            issues.append(_issue(f"{field}.milestone_id", f"里程碑 ID 重复：{milestone_id}", "使用唯一 ID"))
        milestone_ids.add(milestone_id)
        milestone_title = milestone_raw.get("title")
        if not isinstance(milestone_title, str) or not milestone_title.strip():
            issues.append(_issue(f"{field}.title", "里程碑标题不能为空", "填写里程碑标题"))
            milestone_title = milestone_id
        try:
            due_date = _parse_date(milestone_raw.get("due_date"), f"{field}.due_date")
        except UnifiedPlanError as exc:
            issues.extend(exc.issues)
            due_date = start_date
        linked = milestone_raw.get("task_ids", [])
        if not isinstance(linked, list) or any(not isinstance(item, str) or not item for item in linked):
            issues.append(_issue(f"{field}.task_ids", "关联任务必须是任务 ID 数组", "使用任务 ID 数组"))
            linked = []
        unknown_tasks = sorted(set(linked) - task_ids)
        if unknown_tasks:
            issues.append(
                _issue(
                    f"{field}.task_ids",
                    "里程碑引用了不存在的任务：" + "、".join(unknown_tasks),
                    "只引用当前草案中的任务 ID",
                )
            )
        milestones.append(
            {
                "milestone_id": milestone_id.strip(),
                "title": milestone_title.strip(),
                "due_date": due_date.isoformat(),
                "week_id": str(milestone_raw.get("week_id") or ""),
                "task_ids": list(dict.fromkeys(linked)),
            }
        )

    raw_busy = raw.get("busy", [])
    busy: list[dict[str, Any]] = []
    if not isinstance(raw_busy, list):
        issues.append(_issue("busy", "忙碌时段必须是数组", "使用忙碌时段数组"))
        raw_busy = []
    for index, period_raw in enumerate(raw_busy):
        field = f"busy[{index}]"
        if not isinstance(period_raw, Mapping):
            issues.append(_issue(field, "忙碌时段必须是 JSON 对象", "检查忙碌时段结构"))
            continue
        try:
            period_start = _parse_datetime(period_raw.get("start"), f"{field}.start")
            period_end = _parse_datetime(period_raw.get("end"), f"{field}.end")
        except UnifiedPlanError as exc:
            issues.extend(exc.issues)
            continue
        if period_end <= period_start:
            issues.append(_issue(field, "忙碌结束时间必须晚于开始时间", "修正忙碌时段"))
            continue
        busy.append(
            {
                "start": period_start.isoformat(timespec="seconds"),
                "end": period_end.isoformat(timespec="seconds"),
                "label": str(period_raw.get("label") or "忙碌")[:80],
            }
        )

    if deadline <= datetime.combine(start_date, time(0, 0), tzinfo=APP_TZ):
        issues.append(_issue("goal.deadline", "截止时间必须晚于目标开始日期", "修正截止时间"))

    if issues:
        raise UnifiedPlanError(issues)

    total_minutes = sum(task["minutes"] for week in weeks for task in week["tasks"])
    return {
        "schema_version": UNIFIED_SCHEMA_VERSION,
        "sample_id": str(raw.get("sample_id") or UNIFIED_SAMPLE_ID),
        "draft_id": str(raw.get("draft_id") or UNIFIED_DRAFT_ID),
        "source": str(raw.get("source") or "synthetic"),
        "read_only": bool(raw.get("read_only", False)),
        "goal": {
            "goal_id": goal_id.strip(),
            "title": title.strip(),
            "start_date": start_date.isoformat(),
            "deadline": deadline.isoformat(timespec="seconds"),
            "total_minutes": total_minutes,
        },
        "milestones": milestones,
        "weeks": weeks,
        "busy": busy,
        "total_minutes": total_minutes,
    }


def _find_task(weeks: Sequence[Mapping[str, Any]], task_id: str) -> tuple[dict[str, Any], dict[str, Any]] | None:
    for week in weeks:
        for task in week.get("tasks", []):
            if task.get("task_id") == task_id:
                return week, task
    return None


def apply_unified_patch(draft: Any, patch: Any) -> dict[str, Any]:
    """Apply an editable-draft patch while preserving every task ID."""

    normalized = normalize_unified_draft(draft)
    if patch is None:
        return normalized
    if not isinstance(patch, Mapping):
        raise UnifiedPlanError([_issue("patch", "改动必须是 JSON 对象", "提供 goal/tasks/busy 改动")])
    allowed = {"goal", "tasks", "milestones", "weeks", "busy"}
    unknown = sorted(set(patch) - allowed)
    if unknown:
        raise UnifiedPlanError(
            [_issue("patch", "不支持的改动字段：" + "、".join(unknown), "只修改 goal/tasks/milestones/weeks/busy")]
        )

    updated = copy.deepcopy(normalized)
    goal_patch = patch.get("goal")
    if goal_patch is not None:
        if not isinstance(goal_patch, Mapping):
            raise UnifiedPlanError([_issue("goal", "目标改动必须是 JSON 对象", "提供 title/deadline")])
        if "start_date" in goal_patch and goal_patch.get("start_date") != updated["goal"]["start_date"]:
            raise UnifiedPlanError(
                [_issue("goal.start_date", "开始日期不可修改，以保持四周任务 ID 与周次追溯", "只修改标题或截止时间")]
            )
        if "goal_id" in goal_patch and goal_patch.get("goal_id") != updated["goal"]["goal_id"]:
            raise UnifiedPlanError([_issue("goal.goal_id", "目标 ID 不可修改", "保留稳定目标 ID")])
        for key in ("title", "deadline"):
            if key in goal_patch:
                updated["goal"][key] = copy.deepcopy(goal_patch[key])

    tasks_patch = patch.get("tasks")
    if tasks_patch is not None:
        if not isinstance(tasks_patch, list):
            raise UnifiedPlanError([_issue("tasks", "任务改动必须是数组", "按 task_id 提交改动")])
        seen: set[str] = set()
        for index, item in enumerate(tasks_patch):
            if not isinstance(item, Mapping):
                raise UnifiedPlanError([_issue(f"tasks[{index}]", "任务改动必须是 JSON 对象", "按 task_id 提交改动")])
            task_id = item.get("task_id")
            if not isinstance(task_id, str) or not task_id.strip():
                raise UnifiedPlanError([_issue(f"tasks[{index}].task_id", "缺少任务 ID", "提供已有任务 ID")])
            if task_id in seen:
                raise UnifiedPlanError([_issue(f"tasks[{index}].task_id", f"任务改动重复：{task_id}", "每个任务只提交一次")])
            seen.add(task_id)
            found = _find_task(updated["weeks"], task_id)
            if found is None:
                raise UnifiedPlanError([_issue(f"tasks[{index}].task_id", f"未知任务 ID：{task_id}", "只修改当前草案中的任务")])
            _, task = found
            extra = sorted(set(item) - _TASK_PATCH_FIELDS)
            if extra:
                raise UnifiedPlanError(
                    [_issue(f"tasks[{index}]", "任务改动包含不支持字段：" + "、".join(extra), "只修改标题、分钟、截止等允许字段")]
                )
            for key in ("title", "minutes", "due_date", "priority", "min_block", "splittable", "depends_on"):
                if key in item:
                    task[key] = copy.deepcopy(item[key])

    milestones_patch = patch.get("milestones")
    if milestones_patch is not None:
        if not isinstance(milestones_patch, list):
            raise UnifiedPlanError([_issue("milestones", "里程碑改动必须是数组", "按 milestone_id 提交改动")])
        by_id = {item["milestone_id"]: item for item in updated["milestones"]}
        for index, item in enumerate(milestones_patch):
            if not isinstance(item, Mapping):
                raise UnifiedPlanError([_issue(f"milestones[{index}]", "里程碑改动必须是 JSON 对象", "按 milestone_id 提交改动")])
            milestone_id = item.get("milestone_id")
            if milestone_id not in by_id:
                raise UnifiedPlanError([_issue(f"milestones[{index}].milestone_id", "未知里程碑 ID", "只修改当前草案中的里程碑")])
            for key in ("title", "due_date", "week_id", "task_ids"):
                if key in item:
                    by_id[milestone_id][key] = copy.deepcopy(item[key])

    weeks_patch = patch.get("weeks")
    if weeks_patch is not None:
        if not isinstance(weeks_patch, list) or len(weeks_patch) != UNIFIED_WEEK_COUNT:
            raise UnifiedPlanError([_issue("weeks", "周改动必须保留四周结构", "保留四周任务 ID")])
        existing_ids = [
            task["task_id"]
            for week in updated["weeks"]
            for task in week["tasks"]
        ]
        incoming_ids = [
            task.get("task_id")
            for week in weeks_patch
            if isinstance(week, Mapping)
            for task in week.get("tasks", [])
            if isinstance(task, Mapping)
        ]
        if sorted(incoming_ids) != sorted(existing_ids):
            raise UnifiedPlanError([_issue("weeks", "周改动必须保留全部任务 ID", "只修改已有任务的字段")])
        updated["weeks"] = copy.deepcopy(list(weeks_patch))

    if "busy" in patch:
        updated["busy"] = copy.deepcopy(patch["busy"])

    return normalize_unified_draft(updated)


def _subtract_busy(
    start_minute: int,
    end_minute: int,
    busy_intervals: Sequence[tuple[int, int]],
) -> list[tuple[int, int]]:
    pieces: list[tuple[int, int]] = []
    cursor = start_minute
    for busy_start, busy_end in sorted(busy_intervals):
        if busy_end <= cursor:
            continue
        if busy_start >= end_minute:
            break
        if busy_start > cursor:
            pieces.append((cursor, min(busy_start, end_minute)))
        cursor = max(cursor, busy_end)
        if cursor >= end_minute:
            break
    if cursor < end_minute:
        pieces.append((cursor, end_minute))
    return pieces


def _week_slots(
    week: Mapping[str, Any],
    deadline: datetime,
    busy: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    week_start = _parse_date(week["week_start"], "week_start")
    week_end = _parse_date(week["week_end"], "week_end")
    deadline_minute = _minute(deadline)
    busy_intervals = [
        (_minute(_parse_datetime(period["start"], "busy.start")), _minute(_parse_datetime(period["end"], "busy.end")))
        for period in busy
    ]
    slots: list[dict[str, Any]] = []
    for offset in range(7):
        day = week_start + timedelta(days=offset)
        if day > week_end or day.weekday() >= 5:
            continue
        base_start = _minute(datetime.combine(day, UNIFIED_DAY_START, tzinfo=APP_TZ))
        base_end = min(_minute(datetime.combine(day, UNIFIED_DAY_END, tzinfo=APP_TZ)), deadline_minute)
        if base_end <= base_start:
            continue
        pieces = _subtract_busy(base_start, base_end, busy_intervals)
        for index, (start, end) in enumerate(pieces, start=1):
            slots.append(
                {
                    "slot_id": f"{week['week_id']}-{UNIFIED_DAY_KEYS[offset]}-{index}",
                    "week_id": week["week_id"],
                    "date": day.isoformat(),
                    "day_index": offset,
                    "day_name": UNIFIED_DAY_NAMES[offset],
                    "start": _iso_from_minute(start),
                    "end": _iso_from_minute(end),
                    "start_minute": start,
                    "end_minute": end,
                    "minutes": end - start,
                }
            )
    return slots


def _block_identity(block: Mapping[str, Any]) -> tuple[str, str, str, str]:
    return (
        str(block.get("task_id") or ""),
        str(block.get("start") or ""),
        str(block.get("end") or ""),
        str(block.get("slot_id") or ""),
    )


def _block_id(task_id: str, slot_id: str, start: str) -> str:
    return f"{task_id}@{slot_id}@{start}"


def _revision_material(draft: Mapping[str, Any], locked_block_ids: Sequence[str]) -> dict[str, Any]:
    return {
        "draft": draft,
        "locked_block_ids": sorted({item for item in locked_block_ids if isinstance(item, str) and item}),
    }


def unified_revision(draft: Mapping[str, Any], locked_block_ids: Sequence[str] = ()) -> str:
    digest = hashlib.sha256(_canonical(_revision_material(draft, locked_block_ids)).encode("utf-8")).hexdigest()[:16]
    return "urev-" + digest


def unified_available_slots(draft: Any) -> list[dict[str, Any]]:
    """Return every weekday 09:00-11:00 slot after busy and deadline cuts."""

    normalized = normalize_unified_draft(draft)
    deadline = _parse_datetime(normalized["goal"]["deadline"], "goal.deadline")
    slots: list[dict[str, Any]] = []
    for week in normalized["weeks"]:
        slots.extend(_week_slots(week, deadline, normalized["busy"]))
    return slots


def _completion_status(task_id: str, evidence: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    matches = [
        item
        for item in evidence
        if isinstance(item, Mapping)
        and item.get("task_id") == task_id
        and str(item.get("status") or "").lower() in ("completed", "done", "verified")
        and isinstance(item.get("evidence_id"), str)
        and item.get("evidence_id")
    ]
    if matches:
        return {
            "completion": "completed_with_evidence",
            "completion_label": "有执行证据的完成",
            "evidence_ids": sorted({str(item["evidence_id"]) for item in matches}),
        }
    return {
        "completion": "unknown",
        "completion_label": "未知（缺执行证据）",
        "evidence_ids": [],
    }


def build_unified_schedule(
    draft: Any,
    *,
    locked_block_ids: Sequence[str] = (),
    fixed_blocks: Sequence[Mapping[str, Any]] = (),
    explicit_blocks: Sequence[Mapping[str, Any]] | None = None,
    confirmed_blocks: Sequence[Mapping[str, Any]] | None = None,
    execution_evidence: Sequence[Mapping[str, Any]] = (),
    confirmed_at: str | None = None,
) -> dict[str, Any]:
    """Project one four-week draft into traceable weekly and daily schedules."""

    normalized = normalize_unified_draft(draft)
    locked_ids = sorted({item for item in locked_block_ids if isinstance(item, str) and item})
    locked_set = set(locked_ids)
    fixed_by_id = {
        str(block.get("block_id")): dict(block)
        for block in fixed_blocks
        if isinstance(block, Mapping) and block.get("block_id") in locked_set
    }
    deadline = _parse_datetime(normalized["goal"]["deadline"], "goal.deadline")
    milestone_map: dict[str, list[str]] = {}
    for milestone in normalized["milestones"]:
        for task_id in milestone["task_ids"]:
            milestone_map.setdefault(task_id, []).append(milestone["milestone_id"])
    for task_id in milestone_map:
        milestone_map[task_id] = sorted(set(milestone_map[task_id]))

    all_blocks: list[dict[str, Any]] = []
    week_views: list[dict[str, Any]] = []
    task_traces: list[dict[str, Any]] = []
    week_gap_total = 0
    week_capacity_gap_total = 0
    statuses: list[str] = []

    for week in normalized["weeks"]:
        slots = _week_slots(week, deadline, normalized["busy"])
        slot_by_id = {slot["slot_id"]: slot for slot in slots}
        tasks: dict[str, dict[str, Any]] = {}
        week_task_ids: list[str] = []
        week_demand = 0
        for task in week["tasks"]:
            task_id = task["task_id"]
            week_task_ids.append(task_id)
            week_demand += task["minutes"]
            due_minute = min(
                _minute(_parse_datetime(task["due_date"], "task.due_date")),
                _minute(deadline),
            )
            tasks[task_id] = {
                "minutes": task["minutes"],
                "deadline": due_minute,
                "depends_on": list(task["depends_on"]),
                "min_block": task["min_block"],
                "splittable": task["splittable"],
                "slots": [slot["slot_id"] for slot in slots],
            }

        frozen: list[dict[str, Any]] = []
        locked_block_issues: list[str] = []
        for block_id_value in sorted(fixed_by_id):
            block = fixed_by_id[block_id_value]
            if block.get("week_id") != week["week_id"]:
                continue
            start_dt = _parse_datetime(block.get("start"), "fixed.start")
            end_dt = _parse_datetime(block.get("end"), "fixed.end")
            slot_id = str(block.get("slot_id") or "")
            matching_slot = next(
                (
                    slot
                    for slot in slots
                    if _minute(start_dt) >= slot["start_minute"] and _minute(end_dt) <= slot["end_minute"]
                ),
                None,
            )
            if matching_slot is not None:
                slot_id = matching_slot["slot_id"]
            start_minute = _minute(start_dt)
            end_minute = _minute(end_dt)
            fixed_task = tasks.get(str(block.get("task_id") or ""))
            if fixed_task is None:
                locked_block_issues.append(
                    f"locked_unknown_task:{block_id_value}"
                )
            else:
                if end_minute > fixed_task["deadline"]:
                    locked_block_issues.append(
                        f"locked_deadline_conflict:{block_id_value}"
                    )
                if not any(
                    start_minute >= slot["start_minute"]
                    and end_minute <= slot["end_minute"]
                    for slot in slots
                ):
                    locked_block_issues.append(
                        f"locked_outside_available_slot:{block_id_value}"
                    )
            frozen.append(
                {
                    "task_id": str(block.get("task_id") or ""),
                    "start": start_minute,
                    "end": end_minute,
                    "slot_id": slot_id,
                    "block_id": block_id_value,
                }
            )

        fixed_minutes_by_task: dict[str, int] = {}
        for block in frozen:
            task_id = block["task_id"]
            fixed_minutes_by_task[task_id] = fixed_minutes_by_task.get(task_id, 0) + (
                block["end"] - block["start"]
            )
        for task_id, fixed_minutes in fixed_minutes_by_task.items():
            task = tasks.get(task_id)
            if task is not None and fixed_minutes > task["minutes"]:
                locked_block_issues.append(
                    f"locked_exceeds_task_minutes:{task_id}:{fixed_minutes}>{task['minutes']}"
                )

        week_capacity = sum(slot["minutes"] for slot in slots)
        week_blocks: list[dict[str, Any]] = []
        week_status = "feasible"
        week_reasons: list[str] = []
        render_blocks: list[dict[str, Any]] = []
        validation_snapshot = {"tasks": tasks, "slots": slots, "locked": frozen}
        if locked_block_issues:
            week_status = "locked_conflict"
            week_reasons = ["locked_block_immovable", *locked_block_issues]
        elif not slots:
            week_status = "infeasible"
            week_reasons = ["no_available_window"]
        elif explicit_blocks is not None:
            explicit_for_week = [
                dict(block)
                for block in explicit_blocks
                if isinstance(block, Mapping)
                and (
                    block.get("week_id") == week["week_id"]
                    or (
                        _parse_date(str(block.get("start") or "")[:10], "explicit.start")
                        >= _parse_date(week["week_start"], "week_start")
                        and _parse_date(str(block.get("start") or "")[:10], "explicit.start")
                        <= _parse_date(week["week_end"], "week_end")
                    )
                )
            ]
            candidate_for_validate: list[dict[str, Any]] = []
            for block in explicit_for_week:
                start_dt = _parse_datetime(block.get("start"), "explicit.start")
                end_dt = _parse_datetime(block.get("end"), "explicit.end")
                slot_id = str(block.get("slot_id") or "")
                slot = slot_by_id.get(slot_id)
                if slot is None:
                    slot = next(
                        (
                            candidate
                            for candidate in slots
                            if _minute(start_dt) >= candidate["start_minute"]
                            and _minute(end_dt) <= candidate["end_minute"]
                        ),
                        None,
                    )
                if slot is None:
                    week_status = "infeasible"
                    week_reasons = ["candidate_slot_missing"]
                    break
                candidate_for_validate.append(
                    {
                        "task_id": str(block.get("task_id") or ""),
                        "start": _minute(start_dt),
                        "end": _minute(end_dt),
                        "slot_id": slot["slot_id"],
                        "locked": bool(block.get("locked")),
                    }
                )
                render_blocks.append(
                    {
                        "task_id": str(block.get("task_id") or ""),
                        "start": _minute(start_dt),
                        "end": _minute(end_dt),
                        "slot_id": slot["slot_id"],
                        "locked": bool(block.get("locked")),
                        "block_id": str(block.get("block_id") or ""),
                    }
                )
            if week_status == "feasible":
                violations = validate(validation_snapshot, candidate_for_validate)
                if violations:
                    week_status = "infeasible"
                    week_reasons = [violation.message for violation in violations]
                    render_blocks = []
                else:
                    candidate_minutes: dict[str, int] = {}
                    unknown_tasks: set[str] = set()
                    for block in candidate_for_validate:
                        task_id = str(block.get("task_id") or "")
                        if task_id not in tasks:
                            unknown_tasks.add(task_id)
                        candidate_minutes[task_id] = candidate_minutes.get(
                            task_id, 0
                        ) + int(block["end"]) - int(block["start"])
                    demand_issues = [
                        f"task_demand_mismatch:{task_id}:{candidate_minutes.get(task_id, 0)}!={task['minutes']}"
                        for task_id, task in sorted(tasks.items())
                        if candidate_minutes.get(task_id, 0) != task["minutes"]
                    ]
                    demand_issues.extend(
                        f"unknown_task:{task_id}" for task_id in sorted(unknown_tasks)
                    )
                    if demand_issues:
                        week_status = "infeasible"
                        week_reasons = demand_issues
                        render_blocks = []
        else:
            result = solve(tasks, slots, frozen, ("deadline", "task_id"), 1000)
            if result.status != FEASIBLE:
                if result.reason == "locked_conflict" or (
                    frozen and result.reason == "outside_available_slot"
                ):
                    week_status = "locked_conflict"
                    week_reasons = ["locked_block_immovable", *[str(item) for item in result.diagnostics]]
                else:
                    week_status = "infeasible"
                    week_reasons = [str(result.reason or "scheduler_infeasible")]
            else:
                violations = validate(validation_snapshot, result.blocks)
                if violations:
                    week_status = "infeasible"
                    week_reasons = [violation.message for violation in violations]
                else:
                    render_blocks = [
                        {
                            "task_id": block.task_id,
                            "start": block.start,
                            "end": block.end,
                            "slot_id": block.slot_id,
                            "locked": bool(block.locked),
                            "block_id": "",
                        }
                        for block in result.blocks
                    ]

        if week_status == "feasible":
            for block in sorted(render_blocks, key=lambda item: (item["start"], item["end"], item["task_id"])):
                slot = slot_by_id.get(str(block.get("slot_id") or ""))
                if slot is None:
                    week_status = "infeasible"
                    week_reasons = ["candidate_slot_missing"]
                    week_blocks = []
                    break
                start_iso = _iso_from_minute(block["start"])
                end_iso = _iso_from_minute(block["end"])
                original_fixed = next(
                    (
                        item
                        for item in frozen
                        if item["task_id"] == block["task_id"]
                        and item["start"] == block["start"]
                        and item["end"] == block["end"]
                    ),
                    None,
                )
                identifier = (
                    str(block.get("block_id") or "")
                    or (str(original_fixed["block_id"]) if original_fixed is not None else "")
                    or _block_id(block["task_id"], slot["slot_id"], start_iso)
                )
                week_blocks.append(
                    {
                        "block_id": identifier,
                        "task_id": block["task_id"],
                        "label": next(
                            task["title"]
                            for task in week["tasks"]
                            if task["task_id"] == block["task_id"]
                        ),
                        "week_id": week["week_id"],
                        "slot_id": slot["slot_id"],
                        "start": start_iso,
                        "end": end_iso,
                        "date": slot["date"],
                        "day_index": slot["day_index"],
                        "day_name": slot["day_name"],
                        "minutes": block["end"] - block["start"],
                        "locked": identifier in locked_set or bool(block["locked"]),
                        "locked_by_user": identifier in locked_set,
                        "milestone_ids": milestone_map.get(block["task_id"], []),
                    }
                )

        week_scheduled = sum(block["minutes"] for block in week_blocks)
        week_unscheduled = max(0, week_demand - week_scheduled)
        week_capacity_gap = max(0, week_demand - week_capacity)
        week_gap = week_capacity_gap if week_capacity_gap > 0 else week_unscheduled
        if week_status == "feasible" and week_gap > 0:
            week_status = "infeasible"
            week_reasons.append(f"capacity_gap:{week_gap}")
        statuses.append(week_status)
        week_gap_total += week_gap
        week_capacity_gap_total += week_capacity_gap
        all_blocks.extend(week_blocks)

        confirmed_by_task: dict[str, int] = {}
        for block in confirmed_blocks or ():
            if isinstance(block, Mapping) and block.get("task_id"):
                confirmed_by_task[str(block["task_id"])] = confirmed_by_task.get(str(block["task_id"]), 0) + int(block.get("minutes") or 0)
        for task in week["tasks"]:
            task_blocks = [block for block in week_blocks if block["task_id"] == task["task_id"]]
            scheduled_minutes = sum(block["minutes"] for block in task_blocks)
            unscheduled_minutes = max(0, task["minutes"] - scheduled_minutes)
            if scheduled_minutes == task["minutes"] and task["minutes"] > 0:
                schedule_state = "scheduled"
                schedule_state_label = "已排"
            elif scheduled_minutes > 0:
                schedule_state = "partial"
                schedule_state_label = "部分已排"
            else:
                schedule_state = "unscheduled"
                schedule_state_label = "未排"
            confirmed_minutes = confirmed_by_task.get(task["task_id"], 0)
            completion = _completion_status(task["task_id"], execution_evidence)
            task_traces.append(
                {
                    "task_id": task["task_id"],
                    "title": task["title"],
                    "week_id": week["week_id"],
                    "minutes": task["minutes"],
                    "due_date": task["due_date"],
                    "priority": task["priority"],
                    "milestone_ids": milestone_map.get(task["task_id"], []),
                    "block_ids": [block["block_id"] for block in task_blocks],
                    "scheduled_minutes": scheduled_minutes,
                    "unscheduled_minutes": unscheduled_minutes,
                    "schedule_state": schedule_state,
                    "schedule_state_label": schedule_state_label,
                    "is_confirmed": confirmed_minutes >= task["minutes"] and task["minutes"] > 0,
                    "confirmed_minutes": confirmed_minutes,
                    "completion": completion["completion"],
                    "completion_label": completion["completion_label"],
                    "evidence_ids": completion["evidence_ids"],
                }
            )

        week_views.append(
            {
                "week_id": week["week_id"],
                "week_start": week["week_start"],
                "week_end": week["week_end"],
                "focus": week["focus"],
                "status": week_status,
                "status_label": (
                    "可行" if week_status == "feasible" else "锁定冲突" if week_status == "locked_conflict" else "不可行"
                ),
                "demand_minutes": week_demand,
                "capacity_minutes": week_capacity,
                "scheduled_minutes": week_scheduled,
                "unscheduled_minutes": week_unscheduled,
                "capacity_gap_minutes": week_capacity_gap,
                "gap_minutes": week_gap,
                "gap_label": f"缺口 {week_gap} 分钟" if week_gap > 0 else "无缺口",
                "block_count": len(week_blocks),
                "locked_count": sum(1 for block in week_blocks if block["locked"]),
                "reasons": week_reasons,
                "tasks": [trace for trace in task_traces if trace["week_id"] == week["week_id"]],
                "blocks": [dict(block) for block in week_blocks],
            }
        )

    daily: list[dict[str, Any]] = []
    for week in week_views:
        week_start = _parse_date(week["week_start"], "week_start")
        for offset in range(7):
            day = week_start + timedelta(days=offset)
            day_blocks = [
                block
                for block in all_blocks
                if block["week_id"] == week["week_id"] and block["date"] == day.isoformat()
            ]
            daily.append(
                {
                    "date": day.isoformat(),
                    "day_index": offset,
                    "day_name": UNIFIED_DAY_NAMES[offset],
                    "week_id": week["week_id"],
                    "scheduled_minutes": sum(block["minutes"] for block in day_blocks),
                    "block_count": len(day_blocks),
                    "locked_count": sum(1 for block in day_blocks if block["locked"]),
                    "blocks": [dict(block) for block in day_blocks],
                }
            )

    demand_total = sum(week["demand_minutes"] for week in week_views)
    capacity_total = sum(week["capacity_minutes"] for week in week_views)
    scheduled_total = sum(block["minutes"] for block in all_blocks)
    unscheduled_total = max(0, demand_total - scheduled_total)
    capacity_gap_total = sum(week["capacity_gap_minutes"] for week in week_views)
    gap_total = sum(week["gap_minutes"] for week in week_views)
    if "locked_conflict" in statuses:
        overall_status = "locked_conflict"
    elif gap_total > 0 or any(status != "feasible" for status in statuses):
        overall_status = "infeasible"
    else:
        overall_status = "feasible"
    overall_label = {
        "feasible": "可行（已排程，等待显式确认）",
        "infeasible": f"不可行（未排缺口 {gap_total} 分钟）",
        "locked_conflict": "锁定块冲突（不可移动）",
    }[overall_status]
    revision = unified_revision(normalized, locked_ids)
    is_confirmed = (
        overall_status == "feasible"
        and bool(confirmed_blocks)
        and all(trace["is_confirmed"] for trace in task_traces)
    )
    if overall_status == "feasible" and is_confirmed:
        overall_label = "可行（已确认计划）"

    return {
        "schema_version": UNIFIED_SCHEMA_VERSION,
        "sample_id": normalized["sample_id"],
        "draft_id": normalized["draft_id"],
        "synthetic": normalized["source"] == "synthetic",
        "source_note": UNIFIED_SYNTHETIC_NOTE,
        "goal": copy.deepcopy(normalized["goal"]),
        "milestones": copy.deepcopy(normalized["milestones"]),
        "weeks": week_views,
        "tasks": task_traces,
        "blocks": [dict(block) for block in all_blocks],
        "daily": daily,
        "weekly": week_views,
        "locked_block_ids": list(locked_ids),
        "revision": revision,
        "status": overall_status,
        "status_label": overall_label,
        "is_confirmed": is_confirmed,
        "confirmed_at": confirmed_at,
        "summary": {
            "goal_id": normalized["goal"]["goal_id"],
            "goal": normalized["goal"]["title"],
            "start_date": normalized["goal"]["start_date"],
            "deadline": normalized["goal"]["deadline"],
            "total_minutes": demand_total,
            "demand_minutes": demand_total,
            "capacity_minutes": capacity_total,
            "scheduled_minutes": scheduled_total,
            "gap_minutes": gap_total,
            "capacity_gap_minutes": capacity_gap_total,
            "unscheduled_minutes": unscheduled_total,
            "locked_count": sum(1 for block in all_blocks if block["locked"]),
            "block_count": len(all_blocks),
            "status": overall_status,
            "status_label": overall_label,
            "is_confirmed": is_confirmed,
            "confirmed_at": confirmed_at,
            "completion_note": "排程只表示计划；没有执行证据的任务完成状态标为未知。",
        },
        "completion_note": "排程只表示计划；没有执行证据的任务完成状态标为未知。",
    }


def diff_unified_blocks(
    before_blocks: Sequence[Mapping[str, Any]],
    after_blocks: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Return structured before/after differences without any reasoning trace."""

    before = [dict(block) for block in before_blocks if isinstance(block, Mapping)]
    after = [dict(block) for block in after_blocks if isinstance(block, Mapping)]
    before_keys = {_block_identity(block): block for block in before}
    after_keys = {_block_identity(block): block for block in after}
    added = [after_keys[key] for key in sorted(set(after_keys) - set(before_keys))]
    removed = [before_keys[key] for key in sorted(set(before_keys) - set(after_keys))]
    unchanged = [after_keys[key] for key in sorted(set(after_keys) & set(before_keys))]
    unchanged_locked = [block for block in unchanged if block.get("locked")]

    task_ids = sorted(
        {str(block.get("task_id") or "") for block in before + after}
    )
    before_after: list[dict[str, Any]] = []
    moved: list[dict[str, Any]] = []
    for task_id in task_ids:
        task_before = sorted(
            (block for block in before if str(block.get("task_id") or "") == task_id),
            key=lambda item: (str(item.get("start") or ""), str(item.get("block_id") or "")),
        )
        task_after = sorted(
            (block for block in after if str(block.get("task_id") or "") == task_id),
            key=lambda item: (str(item.get("start") or ""), str(item.get("block_id") or "")),
        )
        before_intervals = [
            {"start": block.get("start"), "end": block.get("end"), "slot_id": block.get("slot_id"), "minutes": block.get("minutes")}
            for block in task_before
        ]
        after_intervals = [
            {"start": block.get("start"), "end": block.get("end"), "slot_id": block.get("slot_id"), "minutes": block.get("minutes")}
            for block in task_after
        ]
        changed = before_intervals != after_intervals
        entry = {
            "task_id": task_id,
            "before": before_intervals,
            "after": after_intervals,
            "changed": changed,
        }
        before_after.append(entry)
        if changed:
            moved.append(entry)

    return {
        "added": added,
        "removed": removed,
        "moved": moved,
        "unchanged": unchanged,
        "unchanged_locked": unchanged_locked,
        "before_after": before_after,
        "has_changes": bool(added or removed or moved),
    }


def make_unified_proposal(
    *,
    proposal_id: str,
    base_revision: str,
    memory_version: int,
    plan_version: int,
    owner_id: str,
    draft: Mapping[str, Any],
    schedule: Mapping[str, Any],
    diff: Mapping[str, Any],
    negotiation: Mapping[str, Any],
    locked_block_ids: Sequence[str] = (),
    created_at: str = "",
) -> dict[str, Any]:
    if not isinstance(proposal_id, str) or not proposal_id.strip():
        raise ValueError("proposal_id 必须是非空字符串")
    return {
        "proposal_id": proposal_id.strip(),
        "base_revision": base_revision,
        "memory_version": int(memory_version),
        "plan_version": int(plan_version),
        "owner_id": owner_id,
        "status": UNIFIED_STATUS_DRAFT,
        "created_at": created_at,
        "draft": _clone(dict(draft)),
        "schedule": _clone(dict(schedule)),
        "diff": _clone(dict(diff)),
        "negotiation": _clone(dict(negotiation)),
        "locked_block_ids": sorted({item for item in locked_block_ids if isinstance(item, str) and item}),
        "confirmed_option_id": None,
        "invalidated_reason": None,
        "requests": {},
    }


def _proposal_conflict(proposal: Any, *reasons: str) -> dict[str, Any]:
    return {
        "status": UNIFIED_STATUS_CONFLICT,
        "reasons": list(reasons),
        "proposal": _clone(proposal) if proposal is not None else None,
    }


def invalidate_unified_proposal(proposal: Mapping[str, Any], reason: str) -> dict[str, Any]:
    updated = _clone(dict(proposal))
    if updated.get("status") == UNIFIED_STATUS_DRAFT:
        updated["status"] = UNIFIED_STATUS_INVALIDATED
        updated["invalidated_reason"] = reason
    return updated


def confirm_unified_proposal(
    proposal: Mapping[str, Any],
    *,
    current_revision: str,
    current_memory_version: int,
    owner_id: str,
    request_id: str,
) -> dict[str, Any]:
    if not isinstance(proposal, Mapping):
        return _proposal_conflict(proposal, "invalid_proposal")
    base = _clone(dict(proposal))
    if not isinstance(request_id, str) or not request_id.strip():
        return _proposal_conflict(base, "invalid_request_id")
    request_id = request_id.strip()
    requests = base.get("requests") if isinstance(base.get("requests"), Mapping) else {}
    params = {
        "current_revision": current_revision,
        "current_memory_version": current_memory_version,
        "owner_id": owner_id,
    }
    if request_id in requests:
        record = requests.get(request_id)
        if not isinstance(record, Mapping) or record.get("params") != params:
            return _proposal_conflict(base, "request_id_reused_with_different_params")
        if base.get("status") != UNIFIED_STATUS_CONFIRMED:
            return _proposal_conflict(base, "proposal_not_draft")
        return {"status": UNIFIED_STATUS_CONFIRMED, "proposal": base}
    status = base.get("status")
    if status == UNIFIED_STATUS_INVALIDATED:
        reasons = ["proposal_invalidated"]
        if base.get("invalidated_reason"):
            reasons.append(f"invalidated_reason:{base['invalidated_reason']}")
        return _proposal_conflict(base, *reasons)
    if status != UNIFIED_STATUS_DRAFT:
        return _proposal_conflict(base, "proposal_not_draft")
    if base.get("owner_id") != owner_id:
        return _proposal_conflict(base, "owner_mismatch")
    if base.get("base_revision") != current_revision:
        return _proposal_conflict(base, "base_revision_mismatch", "proposal_expired")
    if base.get("memory_version") != current_memory_version:
        return _proposal_conflict(base, "memory_version_mismatch", "proposal_expired")
    confirmed = _clone(base)
    confirmed["status"] = UNIFIED_STATUS_CONFIRMED
    confirmed["confirmed_option_id"] = "unified-replan"
    requests = dict(requests)
    requests[request_id] = {"action": "confirm", "params": params}
    confirmed["requests"] = requests
    return {"status": UNIFIED_STATUS_CONFIRMED, "proposal": confirmed}


def reject_unified_proposal(
    proposal: Mapping[str, Any],
    *,
    request_id: str,
    owner_id: str,
) -> dict[str, Any]:
    if not isinstance(proposal, Mapping):
        return _proposal_conflict(proposal, "invalid_proposal")
    base = _clone(dict(proposal))
    if not isinstance(request_id, str) or not request_id.strip():
        return _proposal_conflict(base, "invalid_request_id")
    request_id = request_id.strip()
    requests = base.get("requests") if isinstance(base.get("requests"), Mapping) else {}
    params = {"owner_id": owner_id}
    if request_id in requests:
        record = requests.get(request_id)
        if not isinstance(record, Mapping) or record.get("params") != params:
            return _proposal_conflict(base, "request_id_reused_with_different_params")
        if base.get("status") != UNIFIED_STATUS_REJECTED:
            return _proposal_conflict(base, "proposal_not_draft")
        return {"status": UNIFIED_STATUS_REJECTED, "proposal": base}
    status = base.get("status")
    if status == UNIFIED_STATUS_INVALIDATED:
        reasons = ["proposal_invalidated"]
        if base.get("invalidated_reason"):
            reasons.append(f"invalidated_reason:{base['invalidated_reason']}")
        return _proposal_conflict(base, *reasons)
    if status != UNIFIED_STATUS_DRAFT:
        return _proposal_conflict(base, "proposal_not_draft")
    if base.get("owner_id") != owner_id:
        return _proposal_conflict(base, "owner_mismatch")
    rejected = _clone(base)
    rejected["status"] = UNIFIED_STATUS_REJECTED
    requests = dict(requests)
    requests[request_id] = {"action": "reject", "params": params}
    rejected["requests"] = requests
    return {"status": UNIFIED_STATUS_REJECTED, "proposal": rejected}


def unified_recovery_actions(
    status: str,
    reasons: Sequence[str],
    *,
    gap_minutes: int = 0,
) -> list[dict[str, str]]:
    """Map blocked states to explicit user recovery paths."""

    joined = " ".join(str(reason) for reason in reasons)
    actions: list[dict[str, str]] = []
    if "locked" in joined:
        actions.append(
            {
                "code": "unlock_block",
                "label": "显式解锁冲突块",
                "next_step": "锁定块不可移动；请在计划中取消对应锁定后，由用户重新生成提案。",
            }
        )
    if "budget" in joined or "token_limit" in joined or "timeout" in joined:
        actions.append(
            {
                "code": "raise_budget",
                "label": "提高运行预算",
                "next_step": "本次模型或时长预算已耗尽；提高预算后由用户重新生成，不会自动重试。",
            }
        )
    if "expired" in joined or "mismatch" in joined or "stale" in joined or "invalidated" in joined:
        actions.append(
            {
                "code": "refresh_and_regenerate",
                "label": "刷新版本后重新生成",
                "next_step": "草案、锁定或记忆版本已变化；刷新当前状态后由用户显式重新生成提案。",
            }
        )
    if "memory_revoked" in joined:
        actions.append(
            {
                "code": "regenerate_after_revoke",
                "label": "撤回后重新生成",
                "next_step": "旧提案已因记忆来源撤回而失效；由用户重新生成新提案，不自动复活旧版本。",
            }
        )
    if "gap" in joined or status in ("infeasible", "locked_conflict") or gap_minutes > 0:
        actions.append(
            {
                "code": "adjust_demand_or_capacity",
                "label": "调整需求、截止或忙碌时段",
                "next_step": "当前需求超过可用容量或无法满足约束；请延长截止、减少任务分钟或移除忙碌时段后重算。",
            }
        )
    if not actions:
        actions.append(
            {
                "code": "manual_review",
                "label": "检查结构化提案",
                "next_step": "请查看校验结果与前后差异，修改草案后由用户重新生成。",
            }
        )
    return actions


__all__ = [
    "APP_TZ",
    "UNIFIED_DAY_NAMES",
    "UNIFIED_DEFAULT_OWNER",
    "UNIFIED_DEMO_DURATION_SECONDS",
    "UNIFIED_DEMO_RESET",
    "UNIFIED_DEMO_STEPS",
    "UNIFIED_DRAFT_ID",
    "UNIFIED_EMPTY_MESSAGE",
    "UNIFIED_SAMPLE_ID",
    "UNIFIED_SCHEMA_VERSION",
    "UNIFIED_SOURCE_DRAFT",
    "UNIFIED_SOURCE_EMPTY",
    "UNIFIED_SOURCE_EXAMPLE",
    "UNIFIED_STATUS_CONFIRMED",
    "UNIFIED_STATUS_CONFLICT",
    "UNIFIED_STATUS_DRAFT",
    "UNIFIED_STATUS_INVALIDATED",
    "UNIFIED_STATUS_REJECTED",
    "UNIFIED_SYNTHETIC_NOTE",
    "UNIFIED_WEEK_COUNT",
    "UnifiedPlanError",
    "apply_unified_patch",
    "build_unified_schedule",
    "confirm_unified_proposal",
    "copy_four_week_sample",
    "diff_unified_blocks",
    "four_week_sample",
    "four_week_gap_sample",
    "invalidate_unified_proposal",
    "make_unified_proposal",
    "normalize_unified_draft",
    "reject_unified_proposal",
    "unified_available_slots",
    "unified_demo_script",
    "unified_recovery_actions",
    "unified_revision",
]
