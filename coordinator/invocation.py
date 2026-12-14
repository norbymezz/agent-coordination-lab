"""Immutable invocation contracts shared by dispatchers and invokers."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

from coordinator.runtime_context import freeze_runtime_value


InvocationStatus = Literal["succeeded", "failed", "indeterminate"]


def _freeze_mapping(value: Mapping[str, Any], label: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise TypeError(f"{label} must be a mapping.")
    frozen = freeze_runtime_value(value)
    if not isinstance(frozen, Mapping):
        raise TypeError(f"{label} must be a mapping.")
    return frozen


@dataclass(frozen=True, slots=True)
class InvocationRequest:
    """Resolved, implementation-scoped input for one invocation."""

    operation_id: str
    plan_operation_id: str
    parameters: Mapping[str, Any]
    implementation_config: Mapping[str, Any]

    def __post_init__(self) -> None:
        for name in ("operation_id", "plan_operation_id"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value or value.strip() != value:
                raise ValueError(f"{name} must be a non-empty trimmed string.")
        object.__setattr__(
            self, "parameters", _freeze_mapping(self.parameters, "parameters")
        )
        object.__setattr__(
            self,
            "implementation_config",
            _freeze_mapping(self.implementation_config, "implementation_config"),
        )


@dataclass(frozen=True, slots=True)
class InvocationResponse:
    """Immutable outcome returned by an implementation invoker."""

    status: InvocationStatus
    data: Any = None
    evidence: tuple[str, ...] = ()
    error: Mapping[str, Any] | None = None

    def __post_init__(self) -> None:
        if self.status not in ("succeeded", "failed", "indeterminate"):
            raise ValueError("Unsupported invocation status.")
        if not isinstance(self.evidence, (tuple, list)):
            raise TypeError("evidence must be a sequence of strings.")
        if not all(isinstance(item, str) for item in self.evidence):
            raise TypeError("evidence entries must be strings.")
        object.__setattr__(self, "evidence", tuple(self.evidence))
        object.__setattr__(self, "data", freeze_runtime_value(self.data))
        if self.error is not None:
            object.__setattr__(
                self, "error", _freeze_mapping(self.error, "error")
            )
        if self.status == "succeeded" and self.error is not None:
            raise ValueError("A succeeded invocation cannot contain an error.")
