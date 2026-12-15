"""Immutable implementation definitions and their authoritative registry."""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any, Literal
from types import MappingProxyType


ConfigurationDataType = Literal["string", "integer", "number", "boolean"]


class _Missing:
    __slots__ = ()

    def __repr__(self) -> str:
        return "MISSING"


MISSING = _Missing()


@dataclass(frozen=True, slots=True)
class ConfigurationConstraints:
    """Declarative constraints admitted for one configuration field."""

    min_length: int | None = None
    max_length: int | None = None
    pattern: str | None = None
    minimum: int | float | None = None
    maximum: int | float | None = None


@dataclass(frozen=True, slots=True)
class ConfigFieldDefinition:
    """Type, presence, default, sensitivity, and constraints for one field."""

    data_type: ConfigurationDataType
    required: bool = False
    default: Any = field(default_factory=lambda: MISSING)
    sensitive: bool = False
    constraints: ConfigurationConstraints = field(
        default_factory=ConfigurationConstraints
    )


def _validate_identifier(value: str, label: str) -> None:
    if not isinstance(value, str) or not value or value.strip() != value:
        raise ValueError(f"{label} must be a non-empty trimmed string.")


def _validate_value(
    value: Any,
    definition: ConfigFieldDefinition,
    *,
    label: str,
) -> None:
    data_type = definition.data_type
    if data_type == "string":
        valid_type = type(value) is str
    elif data_type == "integer":
        valid_type = type(value) is int
    elif data_type == "number":
        valid_type = type(value) in (int, float)
        if valid_type and type(value) is float:
            valid_type = math.isfinite(value)
    elif data_type == "boolean":
        valid_type = type(value) is bool
    else:
        raise ValueError(f"{label} declares an unsupported data type.")

    if not valid_type:
        raise ValueError(f"{label} does not match its declared type.")

    constraints = definition.constraints
    if data_type == "string":
        if constraints.min_length is not None and len(value) < constraints.min_length:
            raise ValueError(f"{label} is shorter than min_length.")
        if constraints.max_length is not None and len(value) > constraints.max_length:
            raise ValueError(f"{label} is longer than max_length.")
        if constraints.pattern is not None and re.fullmatch(constraints.pattern, value) is None:
            raise ValueError(f"{label} does not match pattern.")
    elif data_type in ("integer", "number"):
        if constraints.minimum is not None and value < constraints.minimum:
            raise ValueError(f"{label} is below minimum.")
        if constraints.maximum is not None and value > constraints.maximum:
            raise ValueError(f"{label} is above maximum.")


def _validate_field(name: str, definition: ConfigFieldDefinition) -> None:
    _validate_identifier(name, "Configuration field name")
    if not isinstance(definition, ConfigFieldDefinition):
        raise TypeError("Configuration specifications must contain ConfigFieldDefinition values.")
    if definition.data_type not in ("string", "integer", "number", "boolean"):
        raise ValueError(f"Unsupported configuration type for field {name!r}.")
    if type(definition.required) is not bool or type(definition.sensitive) is not bool:
        raise TypeError("required and sensitive must be booleans.")
    constraints = definition.constraints
    if not isinstance(constraints, ConfigurationConstraints):
        raise TypeError("constraints must be ConfigurationConstraints.")

    if definition.data_type != "string":
        if constraints.min_length is not None or constraints.max_length is not None or constraints.pattern is not None:
            raise ValueError(f"String constraints are incompatible with field {name!r}.")
    else:
        for bound in (constraints.min_length, constraints.max_length):
            if bound is not None and (type(bound) is not int or bound < 0):
                raise ValueError("String length constraints must be non-negative integers.")
        if constraints.minimum is not None or constraints.maximum is not None:
            raise ValueError(f"Numeric constraints are incompatible with field {name!r}.")
        if constraints.min_length is not None and constraints.max_length is not None:
            if constraints.min_length > constraints.max_length:
                raise ValueError("min_length cannot exceed max_length.")
        if constraints.pattern is not None:
            if not isinstance(constraints.pattern, str):
                raise TypeError("pattern must be a string.")
            try:
                re.compile(constraints.pattern)
            except re.error as exc:
                raise ValueError("Invalid configuration field regular expression.") from exc

    if definition.data_type in ("integer", "number"):
        for bound in (constraints.minimum, constraints.maximum):
            if bound is not None:
                if type(bound) not in (int, float) or (
                    type(bound) is float and not math.isfinite(bound)
                ):
                    raise ValueError("Numeric bounds must be finite numbers.")
        if constraints.minimum is not None and constraints.maximum is not None:
            if constraints.minimum > constraints.maximum:
                raise ValueError("minimum cannot exceed maximum.")
    elif constraints.minimum is not None or constraints.maximum is not None:
        raise ValueError(f"Numeric constraints are incompatible with field {name!r}.")

    if definition.default is not MISSING:
        _validate_value(definition.default, definition, label=f"Default for {name!r}")


def validate_configuration_spec(
    specification: Mapping[str, ConfigFieldDefinition],
) -> Mapping[str, ConfigFieldDefinition]:
    """Validate and defensively copy an implementation configuration schema."""
    if not isinstance(specification, Mapping):
        raise TypeError("configuration must be a mapping.")
    copied: dict[str, ConfigFieldDefinition] = {}
    for name, definition in specification.items():
        _validate_field(name, definition)
        copied[name] = definition
    return MappingProxyType(copied)


class ConfigurationValidationError(ValueError):
    """Sanitized configuration validation failure with a stable diagnostic code."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


def normalize_configuration(
    specification: Mapping[str, ConfigFieldDefinition],
    supplied: Mapping[str, Any],
) -> Mapping[str, Any]:
    """Apply declared defaults and validate one implementation's runtime config."""
    if not isinstance(specification, Mapping):
        raise TypeError("configuration specification must be a mapping.")
    if not isinstance(supplied, Mapping):
        raise ConfigurationValidationError("implementation_config_invalid")

    extra = set(supplied) - set(specification)
    if extra:
        raise ConfigurationValidationError("implementation_config_invalid")

    normalized: dict[str, Any] = {}
    for name, definition in specification.items():
        if name in supplied:
            value = supplied[name]
        elif definition.default is not MISSING:
            value = definition.default
        elif definition.required:
            raise ConfigurationValidationError("implementation_config_missing")
        else:
            continue
        try:
            _validate_value(value, definition, label=f"Configuration field {name!r}")
        except (TypeError, ValueError):
            raise ConfigurationValidationError("implementation_config_invalid") from None
        normalized[name] = value
    return MappingProxyType(normalized)


@dataclass(frozen=True, slots=True)
class ImplementationDefinition:
    """Immutable description of one invocable implementation candidate."""

    implementation_id: str
    priority: int
    invoker: Callable[..., Any]
    configuration: Mapping[str, ConfigFieldDefinition] = field(default_factory=dict)
    availability_probe: Callable[..., Any] | None = None

    def __post_init__(self) -> None:
        _validate_identifier(self.implementation_id, "implementation_id")
        if type(self.priority) is not int:
            raise TypeError("priority must be an integer.")
        if not callable(self.invoker):
            raise TypeError("invoker must be callable.")
        if self.availability_probe is not None and not callable(self.availability_probe):
            raise TypeError("availability_probe must be callable when provided.")
        object.__setattr__(
            self,
            "configuration",
            validate_configuration_spec(self.configuration),
        )


class Registry:
    """Read-only registry built once from the implementation definitions."""

    __slots__ = ("_definitions",)

    def __setattr__(self, name: str, value: Any) -> None:
        if hasattr(self, name):
            raise AttributeError("Registry is immutable after construction.")
        object.__setattr__(self, name, value)

    def __init__(self, definitions: Iterable[ImplementationDefinition] = ()) -> None:
        registered: dict[str, ImplementationDefinition] = {}
        for definition in definitions:
            if not isinstance(definition, ImplementationDefinition):
                raise TypeError("Registry entries must be ImplementationDefinition values.")
            if definition.implementation_id in registered:
                raise ValueError(
                    f"Duplicate implementation_id: {definition.implementation_id!r}."
                )
            registered[definition.implementation_id] = definition
        self._definitions = MappingProxyType(registered)

    @property
    def definitions(self) -> Mapping[str, ImplementationDefinition]:
        """Return the immutable authoritative definition mapping."""
        return self._definitions

    def get(self, implementation_id: str) -> ImplementationDefinition | None:
        """Return a definition, or None when the identifier is not registered."""
        return self._definitions.get(implementation_id)

    def __contains__(self, implementation_id: object) -> bool:
        return implementation_id in self._definitions

    def __len__(self) -> int:
        return len(self._definitions)

    def __iter__(self):
        return iter(self._definitions)


ImplementationRegistry = Registry
