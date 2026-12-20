
"""Resolve interpreted requests into validated catalog plans."""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from coordinator.catalog import (
    OperationDefinition,
    get_operation_definition,
)
from coordinator.plan import Plan, PlanOperation
from coordinator.request_interpreter import RequestInterpretation
from coordinator.validator import ValidationResult, validate_plan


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
    """Build executable plans exclusively from authoritative catalog entries."""

    def resolve(
        self,
        interpretation: RequestInterpretation,
    ) -> CatalogResolution:
        if not isinstance(interpretation, RequestInterpretation):
            raise TypeError(
                "interpretation must be a RequestInterpretation."
            )

        operation_id = interpretation.operation_id
        if operation_id is None:
            return CatalogResolution(
                plan=None,
                validation=None,
                error_code="unrecognized_request",
            )

        definition = get_operation_definition(operation_id)
        if definition is None:
            return CatalogResolution(
                plan=None,
                validation=None,
                error_code="unknown_catalog_operation",
            )

        declared = {parameter.name for parameter in definition.parameters}
        supplied = dict(interpretation.parameters)

        unknown_parameters = set(supplied) - declared
        if unknown_parameters:
            return CatalogResolution(
                plan=None,
                validation=None,
                error_code="unknown_parameter",
            )

        missing = tuple(
            parameter.name
            for parameter in definition.parameters
            if parameter.required and parameter.name not in supplied
        )
        if missing:
            return CatalogResolution(
                plan=None,
                validation=None,
                missing_parameters=missing,
            )

        plan = Plan(
            plan_id=str(uuid.uuid4()),
            operations=[
                PlanOperation(
                    id="operation-1",
                    operation=operation_id,
                    parameters=supplied,
                )
            ],
        )

        validation = validate_plan(plan)
        if not validation.valid:
            return CatalogResolution(
                plan=None,
                validation=validation,
                error_code="plan_validation_failed",
            )

        return CatalogResolution(
            plan=plan,
            validation=validation,
        )

    def describe_plan(
        self,
        plan: Plan,
    ) -> tuple[OperationDefinition, ...]:
        """Return catalog definitions for the operations in a plan."""

        if not isinstance(plan, Plan):
            raise TypeError("plan must be a Plan.")

        definitions = []

        for operation in plan.operations:
            definition = get_operation_definition(
                operation.operation
            )

            if definition is None:
                raise ValueError(
                    f"Unknown catalog operation: "
                    f"{operation.operation!r}."
                )

            definitions.append(definition)

        return tuple(definitions)
