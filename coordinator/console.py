"""Interactive console application for the initial desktop-control workflow."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Callable

from coordinator.application import (
    CoordinatorApplicationConfig,
    build_coordinator,
)
from coordinator.catalog_resolver import CatalogResolution, CatalogResolver
from coordinator.execution_context import build_execution_context
from coordinator.plan import Plan
from coordinator.request_interpreter import (
    RequestInterpretation,
    RequestInterpreter,
)
from coordinator.runtime_context import build_runtime_context


@dataclass(frozen=True, slots=True)
class ConsoleRunResult:
    """Summary returned by one console invocation."""

    status: str
    run_id: str | None = None
    lifecycle_result: str | None = None
    execution_status: str | None = None
    error_code: str | None = None


class ConsoleApplication:
    """Collect a request, validate a plan and delegate execution to Coordinator."""

    def __init__(
        self,
        config: CoordinatorApplicationConfig,
        *,
        execution_timeout_seconds: float = 120.0,
        poll_interval_seconds: float = 0.25,
        coordinator_factory: Callable = build_coordinator,
        interpreter: RequestInterpreter | None = None,
        resolver: CatalogResolver | None = None,
        input_fn: Callable[[str], str] = input,
        output_fn: Callable[[str], None] = print,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        if not isinstance(config, CoordinatorApplicationConfig):
            raise TypeError("config must be a CoordinatorApplicationConfig.")

        if (
            isinstance(execution_timeout_seconds, bool)
            or not isinstance(execution_timeout_seconds, (int, float))
            or execution_timeout_seconds <= 0
        ):
            raise ValueError("execution_timeout_seconds must be positive.")

        if (
            isinstance(poll_interval_seconds, bool)
            or not isinstance(poll_interval_seconds, (int, float))
            or poll_interval_seconds <= 0
        ):
            raise ValueError("poll_interval_seconds must be positive.")

        self._config = config
        self._execution_timeout_seconds = float(execution_timeout_seconds)
        self._poll_interval_seconds = float(poll_interval_seconds)

        self._coordinator_factory = coordinator_factory
        self._interpreter = interpreter or RequestInterpreter()
        self._resolver = resolver or CatalogResolver()

        self._input = input_fn
        self._output = output_fn
        self._sleep = sleep_fn

    def run(self) -> ConsoleRunResult:
        """Execute one complete request through the Coordinator."""

        self._output("Desktop Control Console")
        self._output("Enter a request to create a PowerPoint slide from a text file.")

        try:
            request = self._input("Request: ")
        except (EOFError, KeyboardInterrupt):
            return self._result("input_unavailable")

        try:
            interpretation = self._interpreter.interpret(request)
        except (TypeError, ValueError) as exc:
            self._output(f"Request interpretation failed: {exc}")
            return self._result("interpretation_failed")

        resolution = self._resolver.resolve(interpretation)

        if resolution.error_code == "unrecognized_request":
            self._output("The request is not recognized.")
            return self._result("request_rejected", error_code=resolution.error_code)

        if resolution.error_code:
            self._output(f"Catalog resolution failed: {resolution.error_code}")
            return self._result(
                "resolution_failed",
                error_code=resolution.error_code,
            )

        resolution = self._collect_missing_parameters(
            interpretation,
            resolution,
        )

        if resolution is None:
            return self._result("input_unavailable")

        if not resolution.resolved:
            self._output("The request could not be resolved into a valid plan.")
            return self._result(
                "resolution_failed",
                error_code=resolution.error_code,
            )

        plan = resolution.plan
        assert plan is not None

        self._display_plan(plan)

        if not self._confirm_plan():
            self._output("Plan rejected by operator.")
            return self._result("operator_declined")

        coordinator = None
        run_id = None

        try:
            coordinator = self._coordinator_factory(self._config)

            environment: dict[str, Any] = {}

            execution_context = build_execution_context(
                environment=environment,
            )

            runtime_context = build_runtime_context(
                environment,
                {
                    "fixed_http_agent_workflow": {
                        "content_agent_url": self._config.content_agent_url,
                        "powerpoint_agent_url": self._config.powerpoint_agent_url,
                    }
                },
            )

            run_id = coordinator.create_execution(
                plan=plan,
                execution_context=execution_context,
                runtime_context=runtime_context,
                timeout_seconds=self._execution_timeout_seconds,
            )

            self._output(f"Execution created: {run_id}")

            action = coordinator.execute(run_id)

            if not action.accepted:
                self._output(
                    f"Execution was not accepted: {action.reason}"
                )
                return self._result(
                    "execution_rejected",
                    run_id=run_id,
                    error_code=action.reason,
                )

            return self._wait_for_completion(coordinator, run_id)

        except Exception as exc:
            self._output(
                f"Console execution failed: {type(exc).__name__}: {exc}"
            )
            return self._result(
                "console_error",
                run_id=run_id,
                error_code=type(exc).__name__,
            )

        finally:
            if coordinator is not None:
                coordinator.shutdown(wait=True)

    def _collect_missing_parameters(
        self,
        interpretation: RequestInterpretation,
        resolution: CatalogResolution,
    ) -> CatalogResolution | None:
        parameters = dict(interpretation.parameters)

        while resolution.missing_parameters:
            for parameter_name in resolution.missing_parameters:
                try:
                    value = self._input(
                        f"Enter {parameter_name}: "
                    ).strip()
                except (EOFError, KeyboardInterrupt):
                    return None

                if not value:
                    self._output(
                        f"Parameter {parameter_name} cannot be empty."
                    )
                    return None

                parameters[parameter_name] = value

            updated_interpretation = RequestInterpretation(
                operation_id=interpretation.operation_id,
                parameters=parameters,
            )

            resolution = self._resolver.resolve(updated_interpretation)

            if resolution.error_code:
                return resolution

        return resolution

    def _display_plan(self, plan: Plan) -> None:
        self._output("")
        self._output("VALIDATED PLAN")
        self._output(f"Plan ID: {plan.plan_id}")

        for index, operation in enumerate(plan.operations, start=1):
            self._output(f"Operation {index}: {operation.operation}")

            for name, value in operation.parameters.items():
                self._output(f"  {name}: {value}")

    def _confirm_plan(self) -> bool:
        try:
            answer = self._input(
                "Approve this plan? [y/N]: "
            ).strip().lower()
        except (EOFError, KeyboardInterrupt):
            return False

        return answer in {"y", "yes"}

    def _wait_for_completion(
        self,
        coordinator,
        run_id: str,
    ) -> ConsoleRunResult:
        self._output("Execution accepted. Waiting for completion...")

        while True:
            view = coordinator.get_execution(run_id)

            if view.lifecycle == "finished":
                break

            self._sleep(self._poll_interval_seconds)

        self._output("")
        self._output("EXECUTION FINISHED")
        self._output(f"Run ID: {view.run_id}")
        self._output(f"Lifecycle result: {view.result}")

        execution_status = None

        if view.execution is not None:
            execution_status = view.execution.status
            self._output(f"Execution status: {execution_status}")

        if view.failure_code:
            self._output(f"Failure code: {view.failure_code}")

        self._output("Events:")

        for event in view.events:
            self._output(f"  {event}")

        return ConsoleRunResult(
            status="execution_finished",
            run_id=run_id,
            lifecycle_result=view.result,
            execution_status=execution_status,
            error_code=view.failure_code,
        )

    @staticmethod
    def _result(
        status: str,
        *,
        run_id: str | None = None,
        lifecycle_result: str | None = None,
        execution_status: str | None = None,
        error_code: str | None = None,
    ) -> ConsoleRunResult:
        return ConsoleRunResult(
            status=status,
            run_id=run_id,
            lifecycle_result=lifecycle_result,
            execution_status=execution_status,
            error_code=error_code,
        )
