"""Resolve interpreted goals into validated catalog operation plans."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any, Mapping

from coordinator.catalog import (
    OperationDefinition,
    get_operation_definition,
)
from coordinator.plan import Plan, PlanOperation
from coordinator.request_interpreter import RequestInterpretation
from coordinator.validator import ValidationResult, validate_plan


POWERPOINT_FROM_TEXT_GOAL = "create_powerpoint_from_text_file"


@dataclass(frozen=True, slots=True)
class CatalogResolution:
    """Outcome of resolving a candidate request against the catalog."""

    plan: Plan | None
    validation: ValidationResult | None
    missing_parameters: tuple[str, ...] = ()
    error_code: str | None = None

    @property
    def resolved(self) -> bool:
        return self.plan is not None and self.validation is not None and self.validation.valid


class CatalogResolver:
    """Build executable plans exclusively from supported goals and catalog entries."""

    def resolve(
        self,
        interpretation: RequestInterpretation,
        *,
        resolved_parameters: Mapping[tuple[str, str], Any] | None = None,
    ) -> CatalogResolution:
        if not isinstance(interpretation, RequestInterpretation):
            raise TypeError("interpretation must be a RequestInterpretation.")

        goal_id = interpretation.operation_id
        if goal_id is None:
            return CatalogResolution(
                plan=None, validation=None, error_code="unrecognized_request",
            )

        supplied = dict(interpretation.parameters)
        bound_parameters = dict(resolved_parameters or {})

        if goal_id == POWERPOINT_FROM_TEXT_GOAL:
            operation_parameters = {
                "extract_slide_content": {"input_path"},
                "create_slide_from_text": {"output_path"},
            }
        else:
            definition = get_operation_definition(goal_id)
            operation_parameters = {
                goal_id: (
                    {parameter.name for parameter in definition.parameters}
                    if definition is not None
                    else set()
                )
            }

        for target, value in bound_parameters.items():
            if (
                not isinstance(target, tuple)
                or len(target) != 2
                or target[0] not in operation_parameters
                or target[1] not in operation_parameters[target[0]]
            ):
                return CatalogResolution(
                    plan=None, validation=None, error_code="unknown_parameter",
                )
            supplied.setdefault(target[1], value)

        if goal_id == POWERPOINT_FROM_TEXT_GOAL:
            declared = {"input_path", "output_path"}
            if set(supplied) - declared:
                return CatalogResolution(
                    plan=None, validation=None, error_code="unknown_parameter",
                )
            missing = tuple(
                name for name in ("input_path", "output_path")
                if name not in supplied
            )
            if missing:
                return CatalogResolution(
                    plan=None, validation=None, missing_parameters=missing,
                )
            plan = Plan(
                plan_id=str(uuid.uuid4()),
                operations=[
                    PlanOperation(
                        id="read-source",
                        operation="extract_slide_content",
                        parameters={"input_path": supplied["input_path"]},
                    ),
                    PlanOperation(
                        id="create-slide",
                        operation="create_slide_from_text",
                        parameters={
                            "content": {"$ref": "read-source.content"},
                            "output_path": supplied["output_path"],
                        },
                    ),
                ],
            )
        else:
            definition = get_operation_definition(goal_id)
            if definition is None:
                return CatalogResolution(
                    plan=None, validation=None, error_code="unknown_catalog_operation",
                )
            declared = {parameter.name for parameter in definition.parameters}
            if set(supplied) - declared:
                return CatalogResolution(
                    plan=None, validation=None, error_code="unknown_parameter",
                )
            missing = tuple(
                parameter.name
                for parameter in definition.parameters
                if parameter.required and parameter.name not in supplied
            )
            if missing:
                return CatalogResolution(
                    plan=None, validation=None, missing_parameters=missing,
                )
            plan = Plan(
                plan_id=str(uuid.uuid4()),
                operations=[
                    PlanOperation(
                        id="operation-1",
                        operation=goal_id,
                        parameters=supplied,
                    )
                ],
            )

        validation = validate_plan(plan)
        if not validation.valid:
            return CatalogResolution(
                plan=None, validation=validation, error_code="plan_validation_failed",
            )
        return CatalogResolution(plan=plan, validation=validation)

    def describe_plan(
        self,
        plan: Plan,
    ) -> tuple[OperationDefinition, ...]:
        """Return catalog definitions for the operations in a plan."""
        if not isinstance(plan, Plan):
            raise TypeError("plan must be a Plan.")
        definitions = []
        for operation in plan.operations:
            definition = get_operation_definition(operation.operation)
            if definition is None:
                raise ValueError(f"Unknown catalog operation: {operation.operation!r}.")
            definitions.append(definition)
        return tuple(definitions)
