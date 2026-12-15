"""Immutable, explicit context supplied to one plan execution."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from coordinator.runtime_context import freeze_runtime_value


def _freeze_scope(value: Mapping[str, Any], name: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise TypeError(f"{name} must be a mapping.")
    frozen = freeze_runtime_value(value)
    if not isinstance(frozen, Mapping):
        raise TypeError(f"{name} must be a mapping.")
    return frozen


@dataclass(frozen=True, slots=True)
class ExecutionContext:
    """Explicit facts available to collaborators during one plan execution.

    The six scopes are deliberately separate. Empty mappings mean that no
    facts were supplied for a scope; collaborators must not infer facts from
    unrelated scopes or from arbitrary RuntimeContext keys.

    The environment scope is canonical. Until RuntimeContext is narrowed,
    its environment field is a compatibility projection and must match this
    value at Executor entry.
    """

    actor: Mapping[str, Any] = field(default_factory=dict)
    resources: Mapping[str, Any] = field(default_factory=dict)
    application: Mapping[str, Any] = field(default_factory=dict)
    environment: Mapping[str, Any] = field(default_factory=dict)
    observations: Mapping[str, Any] = field(default_factory=dict)
    evidence_sources: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for name in (
            "actor", "resources", "application", "environment",
            "observations", "evidence_sources",
        ):
            object.__setattr__(self, name, _freeze_scope(getattr(self, name), name))


def build_execution_context(
    *,
    actor: Mapping[str, Any] | None = None,
    resources: Mapping[str, Any] | None = None,
    application: Mapping[str, Any] | None = None,
    environment: Mapping[str, Any] | None = None,
    observations: Mapping[str, Any] | None = None,
    evidence_sources: Mapping[str, Any] | None = None,
) -> ExecutionContext:
    """Validate and defensively freeze the explicit execution context."""
    return ExecutionContext(
        actor={} if actor is None else actor,
        resources={} if resources is None else resources,
        application={} if application is None else application,
        environment={} if environment is None else environment,
        observations={} if observations is None else observations,
        evidence_sources={} if evidence_sources is None else evidence_sources,
    )
