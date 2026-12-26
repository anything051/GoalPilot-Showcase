"""Shared per-run budget for the negotiation package.

The package reuses runtime's call/time ledger for admission and elapsed-time
accounting, and adds a run-scoped token cap. One instance is shared by every
role in a run; a denied admission or an over-budget response never triggers
an automatic retry.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from ..runtime_budget import BudgetLimits, RuntimeBudget as BaseRuntimeBudget


@dataclass(frozen=True, slots=True)
class NegotiationLimits:
    """Per-run token, elapsed-time, and model-call limits."""

    max_tokens: int = 12000
    elapsed_seconds: float = 60.0
    max_model_calls: int = 6

    def __post_init__(self) -> None:
        if (
            isinstance(self.max_tokens, bool)
            or not isinstance(self.max_tokens, int)
            or self.max_tokens < 0
        ):
            raise ValueError("max_tokens must be a non-negative integer")
        if (
            isinstance(self.max_model_calls, bool)
            or not isinstance(self.max_model_calls, int)
            or self.max_model_calls < 0
        ):
            raise ValueError("max_model_calls must be a non-negative integer")
        if (
            isinstance(self.elapsed_seconds, bool)
            or not isinstance(self.elapsed_seconds, (int, float))
            or not math.isfinite(self.elapsed_seconds)
            or self.elapsed_seconds < 0
        ):
            raise ValueError("elapsed_seconds must be a non-negative finite number")

    def to_dict(self) -> dict[str, Any]:
        return {
            "max_tokens": self.max_tokens,
            "elapsed_seconds": self.elapsed_seconds,
            "max_model_calls": self.max_model_calls,
        }


def _optional_nonnegative_int(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


@dataclass(frozen=True, slots=True)
class TokenUsage:
    """Normalized provider usage; missing usage stays explicitly unmeasured."""

    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None

    def __post_init__(self) -> None:
        prompt = _optional_nonnegative_int(self.prompt_tokens)
        completion = _optional_nonnegative_int(self.completion_tokens)
        total = _optional_nonnegative_int(self.total_tokens)
        if self.prompt_tokens is not None and prompt is None:
            raise ValueError("prompt_tokens must be a non-negative integer or None")
        if self.completion_tokens is not None and completion is None:
            raise ValueError("completion_tokens must be a non-negative integer or None")
        if self.total_tokens is not None and total is None:
            raise ValueError("total_tokens must be a non-negative integer or None")
        if total is None and prompt is not None and completion is not None:
            total = prompt + completion
        object.__setattr__(self, "prompt_tokens", prompt)
        object.__setattr__(self, "completion_tokens", completion)
        object.__setattr__(self, "total_tokens", total)

    @classmethod
    def unmeasured(cls) -> "TokenUsage":
        return cls()

    @classmethod
    def from_mapping(cls, value: Any) -> "TokenUsage":
        if not isinstance(value, Mapping):
            return cls()
        return cls(
            prompt_tokens=_optional_nonnegative_int(value.get("prompt_tokens")),
            completion_tokens=_optional_nonnegative_int(value.get("completion_tokens")),
            total_tokens=_optional_nonnegative_int(value.get("total_tokens")),
        )

    @property
    def measured(self) -> bool:
        return self.total_tokens is not None

    @property
    def total(self) -> int:
        return self.total_tokens or 0

    @property
    def prompt(self) -> int:
        return self.prompt_tokens or 0

    @property
    def completion(self) -> int:
        return self.completion_tokens or 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
            "measured": self.measured,
            "cost_status": "unmeasured",
        }


@dataclass(frozen=True, slots=True)
class BudgetAdmission:
    allowed: bool
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class BudgetSnapshot:
    limits: NegotiationLimits
    model_calls_used: int
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    elapsed_seconds: float
    status: str
    stop_reason: str | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "limits": self.limits.to_dict(),
            "model_calls_used": self.model_calls_used,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
            "elapsed_seconds": self.elapsed_seconds,
            "status": self.status,
            "stop_reason": self.stop_reason,
        }


class RuntimeBudget:
    """Run-scoped token and elapsed-time budget shared by all roles."""

    def __init__(
        self,
        limits: NegotiationLimits | None = None,
        *,
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], float] = time.time,
    ) -> None:
        self.limits = limits or NegotiationLimits()
        self._base = BaseRuntimeBudget(
            limits=BudgetLimits(
                model_calls=self.limits.max_model_calls,
                readonly_tool_calls=0,
                elapsed_seconds=self.limits.elapsed_seconds,
            ),
            clock=clock,
            wall_clock=wall_clock,
        )
        self._prompt_tokens = 0
        self._completion_tokens = 0
        self._total_tokens = 0
        self._stop_reason: str | None = None

    @property
    def prompt_tokens(self) -> int:
        return self._prompt_tokens

    @property
    def completion_tokens(self) -> int:
        return self._completion_tokens

    @property
    def total_tokens(self) -> int:
        return self._total_tokens

    @property
    def stop_reason(self) -> str | None:
        return self._stop_reason

    def begin_call(self, role: str) -> BudgetAdmission:
        """Admit one model call, charging the shared call counter."""

        if not isinstance(role, str) or not role:
            raise ValueError("role must be a non-empty string")
        self._refresh_time()
        if self._stop_reason is not None:
            return BudgetAdmission(allowed=False, reason=self._stop_reason)
        if self._total_tokens >= self.limits.max_tokens:
            self._stop("token_limit")
            return BudgetAdmission(allowed=False, reason=self._stop_reason)
        decision = self._base.consume_model_call(purpose="normal")
        if not decision.allowed:
            mapped = self._map_base_reason(decision.reason)
            self._stop(mapped)
            return BudgetAdmission(allowed=False, reason=self._stop_reason)
        return BudgetAdmission(allowed=True)

    def record_usage(self, usage: TokenUsage) -> None:
        """Record one admitted call's usage, even when it is unmeasured."""

        if not isinstance(usage, TokenUsage):
            raise TypeError("usage must be TokenUsage")
        if usage.prompt_tokens is not None:
            self._prompt_tokens += usage.prompt_tokens
        if usage.completion_tokens is not None:
            self._completion_tokens += usage.completion_tokens
        if usage.total_tokens is not None:
            self._total_tokens += usage.total_tokens
        elif usage.prompt_tokens is not None and usage.completion_tokens is not None:
            self._total_tokens += usage.prompt_tokens + usage.completion_tokens
        self._refresh_time()
        if self._total_tokens > self.limits.max_tokens:
            self._stop("token_limit")

    def snapshot(self) -> BudgetSnapshot:
        self._refresh_time()
        base_snapshot = self._base.snapshot()
        if base_snapshot.status == "needs_human" and self._stop_reason is None:
            self._stop(self._map_base_reason(base_snapshot.reason))
        status = "needs_human" if self._stop_reason else "active"
        return BudgetSnapshot(
            limits=self.limits,
            model_calls_used=base_snapshot.model_calls_used,
            prompt_tokens=self._prompt_tokens,
            completion_tokens=self._completion_tokens,
            total_tokens=self._total_tokens,
            elapsed_seconds=base_snapshot.elapsed_seconds,
            status=status,
            stop_reason=self._stop_reason,
        )

    def _refresh_time(self) -> None:
        if self._stop_reason is None and self._base.elapsed_seconds >= self.limits.elapsed_seconds:
            self._stop("time_limit")

    def _stop(self, reason: str) -> None:
        if self._stop_reason is None:
            self._stop_reason = reason

    @staticmethod
    def _map_base_reason(reason: str | None) -> str:
        if reason == "time_limit":
            return "time_limit"
        if reason == "model_call_limit":
            return "model_call_limit"
        return reason or "budget_exhausted"


def public_budget_stop(reason: str | None) -> str:
    """Map internal budget reasons to the public stop-reason vocabulary."""

    if reason == "time_limit":
        return "timeout"
    return "budget_exhausted"


__all__ = [
    "BudgetAdmission",
    "BudgetSnapshot",
    "NegotiationLimits",
    "RuntimeBudget",
    "TokenUsage",
    "public_budget_stop",
]
