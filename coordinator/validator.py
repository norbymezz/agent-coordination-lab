"""Structural validation for declarative execution plans."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from coordinator.catalog import get_operation_definition
from coordinator.plan import Plan


@dataclass(frozen=True)
class ValidationIssue:
    """One actionable validation finding."""

    code: str
    path: str
    message: str


@dataclass(frozen=True)
class ValidationResult:
    """Outcome of validating a complete plan."""

    valid: bool
    errors: list[ValidationIssue]
    warnings: list[ValidationIssue]
    plan: Plan | None


def _matches_type(value: Any, data_type: str) -> bool:
    """Return whether a literal value matches a catalog primitive type."""
    if data_type == "string":
        return isinstance(value, str)
    if data_type == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if data_type == "number":
        return (
            isinstance(value, (int, float))
            and not isinstance(value, bool)
        )
    if data_type == "boolean":
        return isinstance(value, bool)
    if data_type == "object":
        return isinstance(value, dict)
    if data_type == "array":
        return isinstance(value, list)
    return False


def _contains_reference(value: Any) -> bool:
    """Detect the reserved result-reference marker anywhere in a value."""
    if isinstance(value, dict):
        return "$ref" in value or any(
            _contains_reference(item) for item in value.values()
        )
    if isinstance(value, list):
        return any(_contains_reference(item) for item in value)
    return False


def validate_plan(plan: Plan) -> ValidationResult:
    """Validate plan structure and literal parameters against the catalog.

    This validator does not resolve result references, assess implementation
    availability, evaluate live preconditions, or perform authorization.
    """
    errors: list[ValidationIssue] = []

    if not plan.operations:
        errors.append(
            ValidationIssue(
                code="empty_plan",
                path="operations",
                message="A plan must contain at least one operation.",
            )
        )

    seen_ids: set[str] = set()

    for index, plan_operation in enumerate(plan.operations):
        operation_path = f"operations[{index}]"

        if plan_operation.id in seen_ids:
            errors.append(
                ValidationIssue(
                    code="duplicate_operation_id",
                    path=f"{operation_path}.id",
                    message=(
                        f"Operation instance id '{plan_operation.id}' "
                        "is duplicated within the plan."
                    ),
                )
            )
        else:
            seen_ids.add(plan_operation.id)

        definition = get_operation_definition(plan_operation.operation)
        if definition is None:
            errors.append(
                ValidationIssue(
                    code="unknown_operation",
                    path=f"{operation_path}.operation",
                    message=(
                        f"Operation '{plan_operation.operation}' "
                        "is not present in the operation catalog."
                    ),
                )
            )
            continue

        declared_parameters = {
            parameter.name: parameter for parameter in definition.parameters
        }
        supplied_parameters = plan_operation.parameters

        for parameter_name in supplied_parameters:
            parameter_path = (
                f"{operation_path}.parameters.{parameter_name}"
            )
            if parameter_name not in declared_parameters:
                errors.append(
                    ValidationIssue(
                        code="unknown_parameter",
                        path=parameter_path,
                        message=(
                            f"Parameter '{parameter_name}' is not declared "
                            f"for operation '{plan_operation.operation}'."
                        ),
                    )
                )
                continue

            value = supplied_parameters[parameter_name]
            if _contains_reference(value):
                errors.append(
                    ValidationIssue(
                        code="unsupported_reference",
                        path=parameter_path,
                        message=(
                            "Result references are not supported by the "
                            "current literal-parameter validator."
                        ),
                    )
                )
                continue

            parameter_definition = declared_parameters[parameter_name]
            if not _matches_type(value, parameter_definition.data_type):
                errors.append(
                    ValidationIssue(
                        code="parameter_type_mismatch",
                        path=parameter_path,
                        message=(
                            f"Parameter '{parameter_name}' must have type "
                            f"'{parameter_definition.data_type}'."
                        ),
                    )
                )

        for parameter_name, parameter_definition in declared_parameters.items():
            if parameter_definition.required and parameter_name not in supplied_parameters:
                errors.append(
                    ValidationIssue(
                        code="missing_required_parameter",
                        path=f"{operation_path}.parameters.{parameter_name}",
                        message=(
                            f"Required parameter '{parameter_name}' "
                            "is missing."
                        ),
                    )
                )

    valid = not errors
    return ValidationResult(
        valid=valid,
        errors=errors,
        warnings=[],
        plan=plan if valid else None,
    )
