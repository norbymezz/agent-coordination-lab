"""Declarative execution plan data structures.

These models describe requested work only. Runtime state, selected
implementations, transport details, and execution results belong elsewhere.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class PlanOperation:
    """One occurrence of a catalog operation within a plan."""

    id: str
    operation: str
    parameters: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Plan:
    """An ordered, linear sequence of semantic operations."""

    plan_id: str
    operations: list[PlanOperation]
