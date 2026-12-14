"""Immutable per-execution runtime context and restricted implementation views."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any


def _freeze(value: Any, active: set[int]) -> Any:
    """Copy supported data recursively into immutable containers."""
    if value is None or type(value) in (str, bool, int):
        return value
    if type(value) is float:
        if not math.isfinite(value):
            raise ValueError("Runtime context floats must be finite.")
        return value
    if not isinstance(value, (Mapping, list, tuple, set, frozenset)):
        raise TypeError(f"Unsupported runtime context value type: {type(value).__name__}.")

    identity = id(value)
    if identity in active:
        raise ValueError("Cyclic runtime context structures are not supported.")
    active.add(identity)
    try:
        if isinstance(value, Mapping):
            copied: dict[str, Any] = {}
            for key, item in value.items():
                if type(key) is not str:
                    raise TypeError("Runtime context mapping keys must be strings.")
                copied[key] = _freeze(item, active)
            return MappingProxyType(copied)
        if isinstance(value, (list, tuple)):
            return tuple(_freeze(item, active) for item in value)
        try:
            return frozenset(_freeze(item, active) for item in value)
        except TypeError as exc:
            raise TypeError(
                "Runtime context set members must be immutable and hashable."
            ) from exc
    finally:
        active.remove(identity)


def freeze_runtime_value(value: Any) -> Any:
    """Return an independent, recursively immutable copy of supported data."""
    return _freeze(value, set())


def _freeze_root_mapping(value: Mapping[str, Any], name: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise TypeError(f"{name} must be a mapping.")
    frozen = freeze_runtime_value(value)
    if not isinstance(frozen, Mapping):
        raise TypeError(f"{name} must be a mapping.")
    return frozen


@dataclass(frozen=True, slots=True)
class RuntimeContext:
    """Immutable environment and per-implementation configuration for one run."""

    environment: Mapping[str, Any]
    implementation_config: Mapping[str, Mapping[str, Any]]

    def __post_init__(self) -> None:
        environment = _freeze_root_mapping(self.environment, "environment")
        configurations = _freeze_root_mapping(
            self.implementation_config, "implementation_config"
        )
        for implementation_id, configuration in configurations.items():
            if not implementation_id or implementation_id.strip() != implementation_id:
                raise ValueError(
                    "Implementation configuration identifiers must be non-empty and trimmed."
                )
            if not isinstance(configuration, Mapping):
                raise TypeError(
                    "Each implementation configuration must be a mapping."
                )
        object.__setattr__(self, "environment", environment)
        object.__setattr__(self, "implementation_config", configurations)


@dataclass(frozen=True, slots=True)
class RuntimeContextView:
    """Restricted immutable context supplied to one implementation probe."""

    environment: Mapping[str, Any]
    implementation_config: Mapping[str, Any]

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "environment", _freeze_root_mapping(self.environment, "environment")
        )
        object.__setattr__(
            self,
            "implementation_config",
            _freeze_root_mapping(self.implementation_config, "implementation_config"),
        )

    @classmethod
    def _from_frozen(
        cls,
        environment: Mapping[str, Any],
        implementation_config: Mapping[str, Any],
    ) -> RuntimeContextView:
        """Construct a view from structures already frozen by this module."""
        instance = object.__new__(cls)
        object.__setattr__(instance, "environment", environment)
        object.__setattr__(instance, "implementation_config", implementation_config)
        return instance


def build_runtime_context(
    environment: Mapping[str, Any],
    implementation_config: Mapping[str, Mapping[str, Any]],
) -> RuntimeContext:
    """Validate and freeze the data supplied for a single plan execution."""
    return RuntimeContext(
        environment=environment,
        implementation_config=implementation_config,
    )


def build_runtime_context_view(
    context: RuntimeContext,
    implementation_id: str,
    normalized_configuration: Mapping[str, Any] | None = None,
) -> RuntimeContextView:
    """Build a view exposing only one implementation's immutable configuration."""
    if not isinstance(context, RuntimeContext):
        raise TypeError("context must be a RuntimeContext.")
    if not isinstance(implementation_id, str) or not implementation_id:
        raise ValueError("implementation_id must be a non-empty string.")

    if normalized_configuration is None:
        configuration = context.implementation_config.get(
            implementation_id, MappingProxyType({})
        )
    else:
        configuration = freeze_runtime_value(normalized_configuration)
        if not isinstance(configuration, Mapping):
            raise TypeError("normalized_configuration must be a mapping.")

    return RuntimeContextView._from_frozen(context.environment, configuration)
