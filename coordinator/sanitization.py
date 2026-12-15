"""Central sanitization for diagnostic and invocation data."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


def _sensitive_text(values: tuple[Any, ...]) -> tuple[str, ...]:
    return tuple(
        sorted(
            {str(value) for value in values if value is not None and str(value)},
            key=len,
            reverse=True,
        )
    )


def sanitize_text(value: str, sensitive_values: tuple[Any, ...] = ()) -> str:
    """Remove direct textual occurrences of known sensitive values."""
    result = value
    for secret in _sensitive_text(sensitive_values):
        result = result.replace(secret, "[REDACTED]")
    return result


def sanitize_value(value: Any, sensitive_values: tuple[Any, ...] = ()) -> Any:
    """Recursively sanitize strings in supported structured data."""
    if isinstance(value, str):
        return sanitize_text(value, sensitive_values)
    if isinstance(value, Mapping):
        return {
            sanitize_text(str(key), sensitive_values): sanitize_value(item, sensitive_values)
            for key, item in value.items()
        }
    if isinstance(value, tuple):
        return tuple(sanitize_value(item, sensitive_values) for item in value)
    if isinstance(value, list):
        return [sanitize_value(item, sensitive_values) for item in value]
    if isinstance(value, (set, frozenset)):
        return frozenset(sanitize_value(item, sensitive_values) for item in value)
    return value


def sensitive_configuration_values(
    normalized_configuration: Mapping[str, Any],
    specification: Mapping[str, Any],
) -> tuple[Any, ...]:
    """Return configured values declared sensitive by the implementation schema."""
    return tuple(
        normalized_configuration[name]
        for name, definition in specification.items()
        if definition.sensitive and name in normalized_configuration
    )
