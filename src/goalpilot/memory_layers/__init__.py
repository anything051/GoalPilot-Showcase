"""Layered memory (L0/L1/L2) vertical slice for GoalPilot phase 7.

``LayeredMemoryStore.recall(owner, as_of, memory_enabled)`` is the canonical
entry point; :func:`recall` is a module-level convenience wrapper.
"""

from __future__ import annotations

from goalpilot.memory import CrossOwnerError, MemoryConflictError

from .models import (
    L0Fact,
    L1Choice,
    L2Preference,
    RecallResult,
    RecalledPreference,
    RetractionReceipt,
)
from .store import (
    ChoiceNotConfirmedError,
    LayeredMemoryStore,
    MemoryLayerError,
    SourceRevokedError,
    StaleVersionError,
    UnknownSourceError,
    recall,
)

__all__ = [
    "ChoiceNotConfirmedError",
    "CrossOwnerError",
    "L0Fact",
    "L1Choice",
    "L2Preference",
    "LayeredMemoryStore",
    "MemoryConflictError",
    "MemoryLayerError",
    "RecallResult",
    "RecalledPreference",
    "RetractionReceipt",
    "SourceRevokedError",
    "StaleVersionError",
    "UnknownSourceError",
    "recall",
]
