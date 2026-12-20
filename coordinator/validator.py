"""Structural validation for declarative execution plans and result references."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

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
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if data_type == "boolean":
        return isinstance(value, bool)
    if data_type == "object":
        return isinstance(value, dict) or isinstance(value, Mapping)
    if data_type == "array":
        return isinstance(value, (list, tuple))
    return False


def _contains_reference(value: Any) -> bool:
    if isinstance(value, Mapping):
        return "$ref" in value or any(_contains_reference(item) for item in value.values())
    if isinstance(value, (list, tuple)):
        return any(_contains_reference(item) for item in value)
    return False


def _reference_target(
    reference: str, previous: Mapping[str, Any]
) -> tuple[str, str] | None:
    """Resolve operation ids containing dots without ambiguous splitting."""
    matches = [
        (operation_id, reference[len(operation_id) + 1:])
        for operation_id in previous
        if reference.startswith(operation_id + ".")
        and reference[len(operation_id) + 1:]
    ]
    return matches[0] if len(matches) == 1 else None


def _reference_type_compatible(source_type: str, target_type: str) -> bool:
    return source_type == target_type or (
        source_type == "integer" and target_type == "number"
    )


def validate_plan(plan: Plan) -> ValidationResult:
    """Validate literals and references to declared fields of prior operations."""
    errors: list[ValidationIssue] = []
    if not plan.operations:
        errors.append(ValidationIssue(
            code="empty_plan", path="operations",
            message="A plan must contain at least one operation.",
        ))

    seen_ids: set[str] = set()
    prior_operations: dict[str, Any] = {}
    all_ids = {item.id for item in plan.operations}

    for index, plan_operation in enumerate(plan.operations):
        operation_path = f"operations[{index}]"
        if plan_operation.id in seen_ids:
            errors.append(ValidationIssue(
                code="duplicate_operation_id", path=f"{operation_path}.id",
                message=f"Operation instance id '{plan_operation.id}' is duplicated within the plan.",
            ))
        seen_ids.add(plan_operation.id)

        definition = get_operation_definition(plan_operation.operation)
        if definition is None:
            errors.append(ValidationIssue(
                code="unknown_operation", path=f"{operation_path}.operation",
                message=f"Operation '{plan_operation.operation}' is not present in the operation catalog.",
            ))
            prior_operations[plan_operation.id] = None
            continue

        declared_parameters = {item.name: item for item in definition.parameters}
        for parameter_name, value in plan_operation.parameters.items():
            path = f"{operation_path}.parameters.{parameter_name}"
            parameter_definition = declared_parameters.get(parameter_name)
            if parameter_definition is None:
                errors.append(ValidationIssue(
                    code="unknown_parameter", path=path,
                    message=f"Parameter '{parameter_name}' is not declared for operation '{plan_operation.operation}'.",
                ))
                continue

            if _contains_reference(value):
                if not isinstance(value, Mapping) or set(value) != {"$ref"} or not isinstance(value.get("$ref"), str):
                    errors.append(ValidationIssue(
                        code="malformed_reference", path=path,
                        message="A result reference must be an object containing only a string '$ref' value.",
                    ))
                    continue
                reference = value["$ref"]
                target = _reference_target(reference, prior_operations)
                if target is None:
                    # A matching later id is a forward dependency; otherwise the source is unknown/ambiguous.
                    later_matches = [
                        operation_id for operation_id in all_ids - set(prior_operations)
                        if reference.startswith(operation_id + ".")
                    ]
                    code = "future_dependency" if later_matches else "unknown_reference_operation"
                    errors.append(ValidationIssue(
                        code=code, path=path,
                        message="Result references must identify exactly one earlier operation in this plan.",
                    ))
                    continue

                source_id, field_name = target
                source_operation = prior_operations[source_id]
                if source_operation is None:
                    errors.append(ValidationIssue(
                        code="unknown_reference_operation", path=path,
                        message=f"Referenced operation '{source_id}' has no known catalog definition.",
                    ))
                    continue
                source_definition = get_operation_definition(source_operation.operation)
                source_field = next(
                    (item for item in source_definition.result_schema.fields if item.name == field_name),
                    None,
                )
                if source_field is None:
                    errors.append(ValidationIssue(
                        code="undeclared_result_field", path=path,
                        message=f"Field '{field_name}' is not declared in the result schema of '{source_id}'.",
                    ))
                    continue
                if not _reference_type_compatible(source_field.data_type, parameter_definition.data_type):
                    errors.append(ValidationIssue(
                        code="reference_type_mismatch", path=path,
                        message=f"Referenced field type '{source_field.data_type}' is incompatible with parameter type '{parameter_definition.data_type}'.",
                    ))
                continue

            if not _matches_type(value, parameter_definition.data_type):
                errors.append(ValidationIssue(
                    code="parameter_type_mismatch", path=path,
                    message=f"Parameter '{parameter_name}' must have type '{parameter_definition.data_type}'.",
                ))

        for parameter_name, parameter_definition in declared_parameters.items():
            if parameter_definition.required and parameter_name not in plan_operation.parameters:
                errors.append(ValidationIssue(
                    code="missing_required_parameter",
                    path=f"{operation_path}.parameters.{parameter_name}",
                    message=f"Required parameter '{parameter_name}' is missing.",
                ))
        prior_operations[plan_operation.id] = plan_operation

    valid = not errors
    return ValidationResult(
        valid=valid, errors=errors, warnings=[], plan=plan if valid else None,
    )


def resolve_operation_parameters(
    parameters: Mapping[str, Any],
    operation_results: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    """Resolve top-level references against verified results in the current context."""
    resolved: dict[str, Any] = {}
    for name, value in parameters.items():
        if isinstance(value, Mapping) and "$ref" in value:
            if set(value) != {"$ref"} or not isinstance(value["$ref"], str):
                raise ValueError(f"Malformed result reference for parameter '{name}'.")
            reference = value["$ref"]
            matches = [
                (operation_id, reference[len(operation_id) + 1:])
                for operation_id in operation_results
                if reference.startswith(operation_id + ".")
                and reference[len(operation_id) + 1:]
            ]
            if len(matches) != 1:
                raise ValueError(f"Result reference '{reference}' is unavailable or ambiguous.")
            operation_id, field_name = matches[0]
            result = operation_results[operation_id]
            if field_name not in result:
                raise ValueError(f"Result field '{reference}' is unavailable.")
            resolved[name] = result[field_name]
        elif _contains_reference(value):
            raise ValueError(f"Nested result references are not supported for parameter '{name}'.")
        else:
            resolved[name] = value
    return resolved
