"""Deterministic per-planning-run call and elapsed-time budget.

The ledger is deliberately independent of model, tool, and orchestration
frameworks. Checkpoints retain admitted call counts and elapsed time so a
restored run continues with the budget it already consumed.
"""

from __future__ import annotations

import math
import time
from dataclasses import asdict, dataclass
from typing import Callable, Literal, Mapping


BudgetStatus = Literal["active", "needs_human"]
BudgetReason = Literal[
    "model_call_limit",
    "readonly_tool_call_limit",
    "time_limit",
]
DecisionReason = BudgetReason | Literal["repair_already_used"]


@dataclass(frozen=True)
class BudgetLimits:
    model_calls: int = 6
    readonly_tool_calls: int = 12
    elapsed_seconds: float = 60.0

    def __post_init__(self) -> None:
        if (
            isinstance(self.model_calls, bool)
            or not isinstance(self.model_calls, int)
            or self.model_calls < 0
        ):
            raise ValueError("model_calls must be a non-negative integer")
        if (
            isinstance(self.readonly_tool_calls, bool)
            or not isinstance(self.readonly_tool_calls, int)
            or self.readonly_tool_calls < 0
        ):
            raise ValueError("readonly_tool_calls must be a non-negative integer")
        if (
            isinstance(self.elapsed_seconds, bool)
            or not isinstance(self.elapsed_seconds, (int, float))
            or not math.isfinite(self.elapsed_seconds)
            or self.elapsed_seconds < 0
        ):
            raise ValueError("elapsed_seconds must be a non-negative number")


@dataclass(frozen=True)
class BudgetDiagnostic:
    code: BudgetReason
    message: str
    elapsed_seconds: float
    model_calls_used: int
    readonly_tool_calls_used: int
    limit: int | float
    attempted: str


@dataclass(frozen=True)
class BudgetDecision:
    allowed: bool
    status: BudgetStatus
    reason: DecisionReason | None = None
    diagnostic: BudgetDiagnostic | None = None


@dataclass(frozen=True)
class BudgetSnapshot:
    limits: BudgetLimits
    model_calls_used: int
    readonly_tool_calls_used: int
    elapsed_seconds: float
    deadline_epoch_seconds: float
    repaired_error_ids: tuple[str, ...]
    status: BudgetStatus
    reason: BudgetReason | None
    diagnostics: tuple[BudgetDiagnostic, ...]

    def to_dict(self) -> dict[str, object]:
        """Return a JSON-serializable checkpoint representation."""
        return {
            "limits": asdict(self.limits),
            "model_calls_used": self.model_calls_used,
            "readonly_tool_calls_used": self.readonly_tool_calls_used,
            "elapsed_seconds": self.elapsed_seconds,
            "deadline_epoch_seconds": self.deadline_epoch_seconds,
            "repaired_error_ids": list(self.repaired_error_ids),
            "status": self.status,
            "reason": self.reason,
            "diagnostics": [asdict(item) for item in self.diagnostics],
        }

    @classmethod
    def from_dict(cls, value: Mapping[str, object]) -> BudgetSnapshot:
        """Rebuild a checkpoint produced by :meth:`to_dict`."""
        limits_value = value["limits"]
        if not isinstance(limits_value, Mapping):
            raise ValueError("snapshot limits must be a mapping")
        diagnostics_value = value.get("diagnostics", ())
        if not isinstance(diagnostics_value, (list, tuple)):
            raise ValueError("snapshot diagnostics must be a sequence")
        diagnostics = tuple(
            BudgetDiagnostic(**item)
            for item in diagnostics_value
            if isinstance(item, Mapping)
        )
        if len(diagnostics) != len(diagnostics_value):
            raise ValueError("each snapshot diagnostic must be a mapping")
        repaired_error_ids_value = value.get("repaired_error_ids", ())
        if not isinstance(repaired_error_ids_value, (list, tuple)):
            raise ValueError("repaired_error_ids must be a sequence")
        if any(
            not isinstance(item, str) or not item
            for item in repaired_error_ids_value
        ):
            raise ValueError("each repaired_error_id must be a non-empty string")
        if len(repaired_error_ids_value) != len(set(repaired_error_ids_value)):
            raise ValueError("repaired_error_ids must be unique")
        return cls(
            limits=BudgetLimits(**limits_value),
            model_calls_used=value["model_calls_used"],
            readonly_tool_calls_used=value["readonly_tool_calls_used"],
            elapsed_seconds=value["elapsed_seconds"],
            deadline_epoch_seconds=value["deadline_epoch_seconds"],
            repaired_error_ids=tuple(repaired_error_ids_value),
            status=value["status"],
            reason=value.get("reason"),
            diagnostics=diagnostics,
        )


class RuntimeBudget:
    """Track one planning run's model calls, read-only tools, and time.

    A repair is a model call with ``purpose="repair"`` and a stable
    ``repair_key`` for its error-handling chain. Each key is admitted once,
    while all repairs and normal calls share the model-call counter.

    Checkpoints persist a wall-clock deadline so downtime counts toward the
    run limit. Each process measures its own live interval with a monotonic
    clock; monotonic values are never compared across a restore.
    """

    def __init__(
        self,
        *,
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], float] = time.time,
        limits: BudgetLimits = BudgetLimits(),
    ) -> None:
        self._clock = clock
        self._wall_clock = wall_clock
        self._anchor = float(clock())
        self._elapsed_before_restore = 0.0
        self.limits = limits
        self._deadline_epoch_seconds = float(wall_clock()) + limits.elapsed_seconds
        self.model_calls_used = 0
        self.readonly_tool_calls_used = 0
        self._repaired_error_ids: set[str] = set()
        self.status: BudgetStatus = "active"
        self.reason: BudgetReason | None = None
        self.diagnostics: list[BudgetDiagnostic] = []

    @classmethod
    def restore(
        cls,
        snapshot: BudgetSnapshot | Mapping[str, object],
        *,
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], float] = time.time,
    ) -> RuntimeBudget:
        """Resume from a snapshot while retaining all consumed budget."""
        if not isinstance(snapshot, BudgetSnapshot):
            snapshot = BudgetSnapshot.from_dict(snapshot)
        if (
            isinstance(snapshot.deadline_epoch_seconds, bool)
            or not isinstance(snapshot.deadline_epoch_seconds, (int, float))
            or not math.isfinite(snapshot.deadline_epoch_seconds)
        ):
            raise ValueError("invalid deadline_epoch_seconds in snapshot")
        if (
            isinstance(snapshot.elapsed_seconds, bool)
            or not isinstance(snapshot.elapsed_seconds, (int, float))
            or not math.isfinite(snapshot.elapsed_seconds)
            or snapshot.elapsed_seconds < 0
        ):
            raise ValueError("invalid elapsed_seconds in snapshot")
        if any(
            not isinstance(item, str) or not item
            for item in snapshot.repaired_error_ids
        ):
            raise ValueError("invalid repaired_error_ids in snapshot")
        if len(snapshot.repaired_error_ids) != len(set(snapshot.repaired_error_ids)):
            raise ValueError("duplicate repaired_error_ids in snapshot")
        budget = cls(clock=clock, wall_clock=wall_clock, limits=snapshot.limits)
        budget._deadline_epoch_seconds = snapshot.deadline_epoch_seconds
        wall_elapsed = max(
            0.0,
            float(wall_clock())
            - (snapshot.deadline_epoch_seconds - snapshot.limits.elapsed_seconds),
        )
        budget._elapsed_before_restore = max(snapshot.elapsed_seconds, wall_elapsed)
        budget.model_calls_used = snapshot.model_calls_used
        budget.readonly_tool_calls_used = snapshot.readonly_tool_calls_used
        budget._repaired_error_ids = set(snapshot.repaired_error_ids)
        budget.status = snapshot.status
        budget.reason = snapshot.reason
        budget.diagnostics = list(snapshot.diagnostics)
        budget._validate_restored_state()
        if (
            budget.status == "active"
            and budget.elapsed_seconds >= budget.limits.elapsed_seconds
        ):
            budget._stop(
                "time_limit",
                budget.elapsed_seconds,
                budget.limits.elapsed_seconds,
                "restore",
            )
        return budget

    def consume_model_call(
        self, *, purpose: str = "normal", repair_key: str | None = None
    ) -> BudgetDecision:
        """Admit one normal, retry, or repair model call from the shared cap."""
        if not purpose or not isinstance(purpose, str):
            raise ValueError("purpose must be a non-empty string")
        if purpose == "repair":
            if not isinstance(repair_key, str) or not repair_key:
                raise ValueError("repair calls require a non-empty repair_key")
        elif repair_key is not None:
            raise ValueError("repair_key is only valid for repair calls")
        stopped = self._existing_stop()
        if stopped:
            return stopped
        elapsed = self.elapsed_seconds
        if elapsed >= self.limits.elapsed_seconds:
            return self._stop(
                "time_limit", elapsed, self.limits.elapsed_seconds, f"model_call:{purpose}"
            )
        if self.model_calls_used >= self.limits.model_calls:
            return self._stop(
                "model_call_limit", elapsed, self.limits.model_calls, f"model_call:{purpose}"
            )
        if purpose == "repair" and repair_key in self._repaired_error_ids:
            return BudgetDecision(
                allowed=False, status="active", reason="repair_already_used"
            )
        self.model_calls_used += 1
        if purpose == "repair":
            self._repaired_error_ids.add(repair_key)
        return BudgetDecision(allowed=True, status="active")

    def consume_readonly_tool_call(self) -> BudgetDecision:
        """Admit one read-only tool call from the planning-run cap."""
        stopped = self._existing_stop()
        if stopped:
            return stopped
        elapsed = self.elapsed_seconds
        if elapsed >= self.limits.elapsed_seconds:
            return self._stop(
                "time_limit", elapsed, self.limits.elapsed_seconds, "readonly_tool_call"
            )
        if self.readonly_tool_calls_used >= self.limits.readonly_tool_calls:
            return self._stop(
                "readonly_tool_call_limit",
                elapsed,
                self.limits.readonly_tool_calls,
                "readonly_tool_call",
            )
        self.readonly_tool_calls_used += 1
        return BudgetDecision(allowed=True, status="active")

    @property
    def elapsed_seconds(self) -> float:
        """Elapsed time, including saved time and downtime across restores."""
        return self._elapsed_before_restore + max(0.0, float(self._clock()) - self._anchor)

    def snapshot(self) -> BudgetSnapshot:
        """Capture state; crossing the deadline records a terminal diagnostic."""
        elapsed = self.elapsed_seconds
        if self.status == "active" and elapsed >= self.limits.elapsed_seconds:
            self._stop("time_limit", elapsed, self.limits.elapsed_seconds, "checkpoint")
        return BudgetSnapshot(
            limits=self.limits,
            model_calls_used=self.model_calls_used,
            readonly_tool_calls_used=self.readonly_tool_calls_used,
            elapsed_seconds=self.elapsed_seconds,
            deadline_epoch_seconds=self._deadline_epoch_seconds,
            repaired_error_ids=tuple(sorted(self._repaired_error_ids)),
            status=self.status,
            reason=self.reason,
            diagnostics=tuple(self.diagnostics),
        )

    def _existing_stop(self) -> BudgetDecision | None:
        if self.status != "needs_human":
            return None
        return BudgetDecision(
            allowed=False,
            status=self.status,
            reason=self.reason,
            diagnostic=self.diagnostics[-1] if self.diagnostics else None,
        )

    def _stop(
        self,
        reason: BudgetReason,
        elapsed: float,
        limit: int | float,
        attempted: str,
    ) -> BudgetDecision:
        diagnostic = BudgetDiagnostic(
            code=reason,
            message=self._message(reason),
            elapsed_seconds=elapsed,
            model_calls_used=self.model_calls_used,
            readonly_tool_calls_used=self.readonly_tool_calls_used,
            limit=limit,
            attempted=attempted,
        )
        self.status = "needs_human"
        self.reason = reason
        self.diagnostics.append(diagnostic)
        return BudgetDecision(
            allowed=False,
            status=self.status,
            reason=reason,
            diagnostic=diagnostic,
        )

    def _validate_restored_state(self) -> None:
        if (
            isinstance(self.model_calls_used, bool)
            or not isinstance(self.model_calls_used, int)
            or not 0 <= self.model_calls_used <= self.limits.model_calls
        ):
            raise ValueError("invalid model_calls_used in snapshot")
        if (
            isinstance(self.readonly_tool_calls_used, bool)
            or not isinstance(self.readonly_tool_calls_used, int)
            or not 0 <= self.readonly_tool_calls_used <= self.limits.readonly_tool_calls
        ):
            raise ValueError("invalid readonly_tool_calls_used in snapshot")
        if (
            isinstance(self._elapsed_before_restore, bool)
            or not isinstance(self._elapsed_before_restore, (int, float))
            or not math.isfinite(self._elapsed_before_restore)
            or self._elapsed_before_restore < 0
        ):
            raise ValueError("invalid elapsed_seconds in snapshot")
        if (
            isinstance(self._deadline_epoch_seconds, bool)
            or not isinstance(self._deadline_epoch_seconds, (int, float))
            or not math.isfinite(self._deadline_epoch_seconds)
        ):
            raise ValueError("invalid deadline_epoch_seconds in snapshot")
        if any(
            not isinstance(item, str) or not item for item in self._repaired_error_ids
        ):
            raise ValueError("invalid repaired_error_ids in snapshot")
        if self.status not in ("active", "needs_human"):
            raise ValueError("invalid status in snapshot")
        if self.status == "needs_human" and self.reason is None:
            raise ValueError("needs_human snapshot must include a reason")
        if self.reason not in (
            None,
            "model_call_limit",
            "readonly_tool_call_limit",
            "time_limit",
        ):
            raise ValueError("invalid reason in snapshot")
        if self.status == "needs_human" and not self.diagnostics:
            raise ValueError("needs_human snapshot must retain a diagnostic")
        if self.status == "active" and self.reason is not None:
            raise ValueError("active snapshot cannot include a stop reason")
        if any(not isinstance(item, BudgetDiagnostic) for item in self.diagnostics):
            raise ValueError("invalid diagnostics in snapshot")

    @staticmethod
    def _message(reason: BudgetReason) -> str:
        return {
            "model_call_limit": "model call budget exhausted; human decision required",
            "readonly_tool_call_limit": "read-only tool budget exhausted; human decision required",
            "time_limit": "planning time budget exhausted; human decision required",
        }[reason]
