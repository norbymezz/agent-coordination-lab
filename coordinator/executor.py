"""Sequential orchestration for one validated plan execution."""

from __future__ import annotations

import math
import time
from dataclasses import replace
from datetime import datetime, timezone
from typing import Callable

from coordinator.authorization import (
    AuthorizationContextView, AuthorizationEffectsView, AuthorizationEvaluator,
    AuthorizationRequest,
)
from coordinator.availability import Availability
from coordinator.catalog import get_operation_definition
from coordinator.conditions import (
    ConditionContextView, ConditionEvaluationRequest, ConditionEvaluator,
    aggregate_precondition_result,
)
from coordinator.dispatcher import Dispatcher
from coordinator.event_stream import CommitResult, EventStream
from coordinator.execution_context import ExecutionContext
from coordinator.follow_up_admission import (
    create_follow_up_admission_gate,
    create_follow_up_verification_runner,
)
from coordinator.execution_control import ExecutionControl
from coordinator.execution_record import (
    ExecutionRecord, ExecutionStatus, OperationResult,
)
from coordinator.implementations.registry import Registry
from coordinator.plan import Plan
from coordinator.runtime_context import RuntimeContext
from coordinator.validator import resolve_operation_parameters, validate_plan, _matches_type
from coordinator.verification import (
    VerificationContextView, VerificationEffectsView, VerificationEvaluator,
    VerificationRequest,
)
from coordinator.work_admission import (
    WorkAdmissionGate, WorkAdmissionRunner, create_executor_admission_gate,
    create_stage_work_runner,
)


class Executor:
    """Own plan progression and preserve the atomic record/control boundary."""

    def __init__(
        self, *, execution_record: ExecutionRecord,
        execution_control: ExecutionControl, event_stream: EventStream,
        authorization_evaluator: AuthorizationEvaluator | None = None,
        condition_evaluator: ConditionEvaluator | None = None,
        verification_evaluator: VerificationEvaluator | None = None,
        registry: Registry | None = None,
        availability: Availability | None = None, dispatcher: Dispatcher | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        if not isinstance(execution_record, ExecutionRecord):
            raise TypeError("execution_record must be an ExecutionRecord.")
        if not isinstance(execution_control, ExecutionControl):
            raise TypeError("execution_control must be an ExecutionControl.")
        if not isinstance(event_stream, EventStream):
            raise TypeError("event_stream must be an EventStream.")
        if execution_record.event_stream is not event_stream or execution_control.event_stream is not event_stream:
            raise ValueError("ExecutionRecord and ExecutionControl must belong to the supplied EventStream.")
        if execution_record.run_id != execution_control.run_id or execution_record.run_id != event_stream.run_id:
            raise ValueError("Executor components must belong to the same run.")
        if authorization_evaluator is not None and not callable(getattr(authorization_evaluator, "evaluate", None)):
            raise TypeError("authorization_evaluator must implement evaluate().")
        if condition_evaluator is not None and not callable(getattr(condition_evaluator, "evaluate", None)):
            raise TypeError("condition_evaluator must implement evaluate().")
        if verification_evaluator is not None and not callable(getattr(verification_evaluator, "evaluate", None)):
            raise TypeError("verification_evaluator must implement evaluate().")
        if registry is not None and not isinstance(registry, Registry):
            raise TypeError("registry must be a Registry.")
        if clock is not None and not callable(clock):
            raise TypeError("clock must be callable.")
        self._execution_record = execution_record
        self._execution_control = execution_control
        self._event_stream = event_stream
        self._authorization_evaluator = authorization_evaluator
        self._condition_evaluator = condition_evaluator
        self._verification_evaluator = verification_evaluator
        self._availability = availability or Availability()
        self._dispatcher = dispatcher or Dispatcher()
        self._registry = registry
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._root_gate: WorkAdmissionGate = create_executor_admission_gate(execution_control)
        self._follow_up_inputs: tuple[Plan, ExecutionContext, RuntimeContext] | None = None

    def view(self):
        """Expose the read-only control view required by evaluator requests."""
        return self._execution_control.view()

    def execute(
        self, *, plan: Plan, execution_context: ExecutionContext,
        runtime_context: RuntimeContext, timeout_seconds: float,
    ):
        """Validate and execute a linear plan sequentially; return its record view."""
        if not isinstance(plan, Plan):
            raise TypeError("plan must be a Plan.")
        if not isinstance(execution_context, ExecutionContext):
            raise TypeError("execution_context must be an ExecutionContext.")
        if execution_context.operation_results:
            raise ValueError(
                "ExecutionContext.operation_results must be empty when a new execution starts."
            )
        if not isinstance(runtime_context, RuntimeContext):
            raise TypeError("runtime_context must be a RuntimeContext.")
        if dict(execution_context.environment) != dict(runtime_context.environment):
            raise ValueError("ExecutionContext.environment must match RuntimeContext.environment.")
        if (isinstance(timeout_seconds, bool) or not isinstance(timeout_seconds, (int, float))
                or not math.isfinite(timeout_seconds) or timeout_seconds <= 0):
            raise ValueError("timeout_seconds must be a positive finite number.")
        if plan.plan_id != self._execution_record.plan_id:
            raise ValueError("plan_id does not match the Executor's ExecutionRecord.")
        if self._execution_record.status != "pending":
            raise RuntimeError("Executor.execute() is one-shot and requires a pending record.")
        if any(item is None for item in (
            self._authorization_evaluator, self._condition_evaluator,
            self._verification_evaluator, self._registry,
        )):
            raise RuntimeError("Sequential execution collaborators were not configured.")

        validation = validate_plan(plan)
        if not validation.valid:
            record_preparation = self._execution_record.prepare_record_validation_result(
                validation, timestamp=self._clock(),
            )
            control_preparation = self._execution_control.prepare_close()
            if record_preparation.transition is None:
                raise RuntimeError(
                    f"Unable to record plan validation: {record_preparation.rejection_reason}."
                )
            if control_preparation.transition is None:
                raise RuntimeError(
                    f"Unable to close ExecutionControl: {control_preparation.rejection_reason}."
                )
            result = self.commit_prepared(
                record_transition=record_preparation.transition,
                control_transition=control_preparation.transition,
            )
            if not result.committed:
                raise RuntimeError(f"Validation-failure commit rejected: {result.rejection_reason}.")
            return self._execution_record.view()
        self._follow_up_inputs = (plan, execution_context, runtime_context)
        self._execution_record.record_validation_result(validation, timestamp=self._clock())
        self._execution_record.start(plan, timestamp=self._clock())
        deadline = time.monotonic() + float(timeout_seconds)
        terminal_status: ExecutionStatus = "success"
        for operation in plan.operations:
            interruption = self._acknowledge_pending_interruption()
            if interruption is not None:
                terminal_status = interruption
                break
            remaining = self._remaining(deadline)
            if remaining <= 0:
                self._acknowledge_plan_timeout()
                terminal_status = "timed_out"
                break
            definition = get_operation_definition(operation.operation)
            if definition is None:
                terminal_status = "validation_failed"
                break
            try:
                resolved_parameters = resolve_operation_parameters(
                    operation.parameters, execution_context.operation_results,
                )
            except (TypeError, ValueError):
                # The plan passed static validation; a reference that cannot
                # be resolved now is a runtime dependency failure.
                terminal_status = "execution_failed"
                break
            resolved_operation = replace(
                operation, parameters=resolved_parameters,
            )
            stage_result = self._execute_operation(
                resolved_operation, definition, execution_context, runtime_context,
                deadline=deadline,
            )
            if stage_result is not None:
                terminal_status = stage_result
                break
            latest_verification = next(
                (
                    item for item in reversed(self._execution_record.verification_results)
                    if item.plan_operation_id == operation.id
                ),
                None,
            )
            if latest_verification is None or latest_verification.status != "verified":
                terminal_status = "not_verifiable"
                break
            completed_result = next(
                (
                    item for item in reversed(self._execution_record.operation_results)
                    if item.plan_operation_id == operation.id
                    and item.execution_status == "succeeded"
                ),
                None,
            )
            if completed_result is not None:
                operation_result_data = completed_result.data
                public_result = {}
                for result_field in definition.result_schema.fields:
                    if result_field.name not in operation_result_data:
                        if result_field.required:
                            terminal_status = "execution_failed"
                            break
                        continue
                    value = operation_result_data[result_field.name]
                    if not _matches_type(value, result_field.data_type):
                        terminal_status = "execution_failed"
                        break
                    public_result[result_field.name] = value
                if terminal_status != "success":
                    break
                execution_context = execution_context.with_operation_result(
                    operation.id, public_result,
                )
            interruption = self._acknowledge_pending_interruption()
            if interruption is not None:
                terminal_status = interruption
                break
            if self._remaining(deadline) <= 0:
                self._acknowledge_plan_timeout()
                terminal_status = "timed_out"
                break

        if terminal_status in {"cancelled", "timed_out"}:
            from coordinator.pending_work import detect_pending_work
            snapshot = self._event_stream.snapshot()
            control_snapshot = self._execution_control.snapshot(snapshot)
            record_view = self._execution_record.view(snapshot)
            if control_snapshot.state.state == "interrupted":
                pending = detect_pending_work(control_snapshot, record_view)
                if not pending.is_empty:
                    # Coordinator owns the follow-up window. Keep the record and
                    # control scope open so it can admit eligible verification.
                    return record_view

        self._close_execution(terminal_status)
        return self._execution_record.view()

    @staticmethod
    def _remaining(deadline: float) -> float:
        return max(0.0, deadline - time.monotonic())

    def _acknowledge_pending_interruption(self) -> ExecutionStatus | None:
        view = self._execution_control.view()
        if view.state == "interrupted":
            return "timed_out" if view.interruption_cause == "timeout" else "cancelled"
        if view.state == "cancellation_pending" and view.pending_request_id is not None:
            result = self._execution_control.acknowledge_cancel(view.pending_request_id)
            if result.accepted or self._execution_control.view().state == "interrupted":
                return "cancelled"
        return None

    def _acknowledge_plan_timeout(self) -> None:
        self._execution_control.acknowledge_timeout(
            scope="plan", deadline=self._clock(),
        )

    def _execute_operation(
        self, operation, definition, execution_context: ExecutionContext,
        runtime_context: RuntimeContext, *, deadline: float,
    ) -> ExecutionStatus | None:
        plan_operation_id = operation.id
        permit_result = self._root_gate.admit_stage(
            admission_id=f"stage-{plan_operation_id}",
            work_id=f"{plan_operation_id}:stage",
            plan_operation_id=plan_operation_id,
        )
        if not permit_result.accepted or permit_result.permit is None:
            return self._status_from_control_or_rejection(permit_result.reason)
        permit = permit_result.permit
        started = self._root_gate.start_stage(permit)
        if not started.accepted:
            self._root_gate.complete_stage(permit)
            return self._status_from_control_or_rejection(started.reason)
        runner = create_stage_work_runner(
            self._root_gate, permit, allowed_work_kinds=(
                "authorization_evaluation", "condition_evaluation",
                "availability_probe", "consent", "invocation", "verification",
            ),
        )
        outcome: ExecutionStatus | None = None
        try:
            outcome = self._execute_admitted_operation(
                operation, definition, execution_context, runtime_context,
                runner, deadline,
            )
        finally:
            completed = self._root_gate.complete_stage(permit)
            if not completed.accepted and outcome is None:
                outcome = self._status_from_control_or_rejection(completed.reason)
        return outcome

    def _execute_admitted_operation(
        self, operation, definition, execution_context, runtime_context,
        runner: WorkAdmissionRunner, deadline: float,
    ) -> ExecutionStatus | None:
        operation_id = definition.operation_id
        plan_operation_id = operation.id
        if self._interruption_observed():
            self._block_operation(plan_operation_id)
            return self._status_from_control_or_rejection(None)
        if self._budget_expired(deadline):
            self._block_operation(plan_operation_id)
            return "timed_out"
        authorization = self._authorization_evaluator.evaluate(
            AuthorizationRequest(
                plan_operation_id=plan_operation_id, operation_id=operation_id,
                resolved_parameters=operation.parameters,
                requirements=tuple(definition.authorization_requirements),
                effects=AuthorizationEffectsView.from_catalog(definition.effects),
                context=AuthorizationContextView(
                    actor=execution_context.actor, resources=execution_context.resources,
                    application=execution_context.application, environment=execution_context.environment,
                ),
                control_view_provider=self,
            ), self._remaining(deadline), work_runner=runner,
        )
        self._execution_record.record_stage_result("authorization", authorization, timestamp=self._clock())
        if self._interruption_observed():
            self._block_operation(plan_operation_id)
            return self._status_from_control_or_rejection(None)
        if self._budget_expired(deadline):
            self._block_operation(plan_operation_id)
            return "timed_out"
        if authorization.status != "authorized":
            self._block_operation(plan_operation_id)
            return "authorization_failed"

        condition_definitions = tuple(
            (*definition.preconditions.environment, *definition.preconditions.resources,
             *definition.preconditions.application)
        )
        evaluations = []
        for condition in condition_definitions:
            if self._interruption_observed() or self._remaining(deadline) <= 0:
                break
            evaluations.append(self._condition_evaluator.evaluate(
                ConditionEvaluationRequest(
                    plan_operation_id=plan_operation_id, operation_id=operation_id,
                    condition=condition, resolved_parameters=operation.parameters,
                    context=ConditionContextView(
                        environment=execution_context.environment,
                        resources=execution_context.resources,
                        application=execution_context.application,
                    ), control_view_provider=self,
                ), self._remaining(deadline), work_runner=runner,
            ))
        preconditions = aggregate_precondition_result(
            plan_operation_id=plan_operation_id, operation_id=operation_id,
            conditions=condition_definitions, evaluations=tuple(evaluations),
        )
        self._execution_record.record_stage_result("precondition", preconditions, timestamp=self._clock())
        if self._interruption_observed():
            self._block_operation(plan_operation_id)
            return self._status_from_control_or_rejection(None)
        if self._budget_expired(deadline):
            self._block_operation(plan_operation_id)
            return "timed_out"
        if preconditions.status != "satisfied":
            self._block_operation(plan_operation_id)
            return "precondition_failed"

        availability = self._availability.assess(
            definition, plan_operation_id, runtime_context, self._registry,
            self._remaining(deadline), work_runner=runner,
        )
        self._execution_record.record_stage_result("availability", availability, timestamp=self._clock())
        if self._interruption_observed():
            self._block_operation(plan_operation_id)
            return self._status_from_control_or_rejection(None)
        if self._budget_expired(deadline):
            self._block_operation(plan_operation_id)
            return "timed_out"
        if availability.status != "available":
            self._block_operation(plan_operation_id)
            return "availability_failed"

        dispatch = self._dispatcher.dispatch(
            definition, plan_operation_id, availability, operation.parameters,
            runtime_context, self._registry, self._remaining(deadline), work_runner=runner,
            on_invocation_started=lambda: self._execution_record.update_operation_result(
                OperationResult(
                    plan_operation_id=plan_operation_id,
                    execution_status="running",
                ),
                timestamp=self._clock(),
            ),
        )
        if dispatch.response is None:
            if self._interruption_observed():
                self._block_operation(plan_operation_id)
                return self._status_from_control_or_rejection(None)
            self._block_operation(plan_operation_id)
            return "execution_failed"

        response = dispatch.response
        operation_result_data = response.data if hasattr(response.data, "items") else {}
        operation_result = OperationResult(
            plan_operation_id=plan_operation_id, execution_status=response.status,
            data=operation_result_data,
            evidence={"items": response.evidence},
            error=(str(response.error) if response.error is not None else None),
        )
        self._execution_record.update_operation_result(operation_result, timestamp=self._clock())

        if self._interruption_observed():
            return self._status_from_control_or_rejection(None)
        if self._budget_expired(deadline):
            return "timed_out"
        verification = self._verification_evaluator.evaluate(
            VerificationRequest(
                plan_operation_id=plan_operation_id, operation_id=operation_id,
                resolved_parameters=operation.parameters,
                verification=definition.verification,
                effects=VerificationEffectsView(
                    state_changes=tuple(definition.effects.state_changes),
                    resource_changes=tuple(definition.effects.resource_changes),
                    external_effects=tuple(definition.effects.external_effects),
                ),
                operation_result=operation_result,
                context=VerificationContextView(
                    observations=execution_context.observations,
                    evidence_sources=execution_context.evidence_sources,
                ), control_view_provider=self,
            ), self._remaining(deadline), work_runner=runner,
        )
        self._execution_record.record_verification_result(verification, timestamp=self._clock())
        if self._interruption_observed():
            return self._status_from_control_or_rejection(None)
        if self._budget_expired(deadline):
            return "timed_out"
        if verification.status == "verified":
            return None
        if verification.status == "failed":
            return "verification_failed"
        return "not_verifiable"

    def _budget_expired(self, deadline: float) -> bool:
        if self._remaining(deadline) > 0:
            return False
        self._acknowledge_plan_timeout()
        return True

    def _interruption_observed(self) -> bool:
        return self._execution_control.view().state in {"interrupted", "cancellation_pending"}

    def _block_operation(self, plan_operation_id: str) -> None:
        self._execution_record.update_operation_result(OperationResult(
            plan_operation_id=plan_operation_id, execution_status="blocked",
        ), timestamp=self._clock())

    def _status_from_control_or_rejection(self, reason: str | None) -> ExecutionStatus:
        view = self._execution_control.view()
        if view.state == "interrupted":
            return "timed_out" if view.interruption_cause == "timeout" else "cancelled"
        if view.state == "cancellation_pending":
            if view.pending_request_id is not None:
                self._execution_control.acknowledge_cancel(view.pending_request_id)
            return "cancelled"
        if reason and "timeout" in reason:
            return "timed_out"
        if reason and any(token in reason for token in ("interrupted", "cancellation")):
            return "cancelled"
        return "execution_failed"

    def _close_execution(self, status: ExecutionStatus) -> CommitResult:
        record_preparation = self._execution_record.prepare_close(status, timestamp=self._clock())
        if record_preparation.transition is None:
            raise RuntimeError(f"Unable to close ExecutionRecord: {record_preparation.rejection_reason}.")
        control_preparation = self._execution_control.prepare_close()
        if control_preparation.transition is None:
            raise RuntimeError(f"Unable to close ExecutionControl: {control_preparation.rejection_reason}.")
        result = self.commit_prepared(
            record_transition=record_preparation.transition,
            control_transition=control_preparation.transition,
        )
        if not result.committed:
            raise RuntimeError(f"Execution closure commit rejected: {result.rejection_reason}.")
        return result

    def begin_follow_up(self, *, started_at: datetime, deadline: datetime) -> CommitResult:
        """Atomically start follow-up only when pending work exists in one coherent snapshot."""
        from coordinator.pending_work import detect_pending_work
        snapshot = self._event_stream.snapshot()
        pending = detect_pending_work(
            self._execution_control.snapshot(snapshot),
            self._execution_record.view(snapshot),
        )
        if pending.is_empty:
            return CommitResult(False, rejection_reason="no_pending_work")
        record_preparation = self._execution_record.prepare_set_follow_up_window(
            started_at=started_at, deadline=deadline,
        )
        control_preparation = self._execution_control.prepare_start_follow_up(
            started_at=started_at, deadline=deadline,
        )
        if record_preparation.transition is None:
            return CommitResult(False, rejection_reason=record_preparation.rejection_reason)
        if control_preparation.transition is None:
            return CommitResult(False, rejection_reason=control_preparation.rejection_reason)
        record_transition = record_preparation.transition
        control_transition = control_preparation.transition
        if (
            record_transition.expected_state is not snapshot.states.get("execution_record")
            or control_transition.expected_state is not snapshot.states.get("execution_control")
        ):
            return CommitResult(False, rejection_reason="stale_state")
        return self.commit_prepared(
            record_transition=record_transition,
            control_transition=control_transition,
        )

    def pending_work(self):
        """Return pending obligations derived from one coherent run snapshot."""
        from coordinator.pending_work import detect_pending_work
        snapshot = self._event_stream.snapshot()
        return detect_pending_work(
            self._execution_control.snapshot(snapshot),
            self._execution_record.view(snapshot),
        )

    def eligible_follow_up_verifications(self):
        """Return terminal verification obligations from one coherent snapshot."""
        from coordinator.pending_work import detect_pending_work

        snapshot = self._event_stream.snapshot()
        control_snapshot = self._execution_control.snapshot(snapshot)
        record_view = self._execution_record.view(snapshot)
        pending = detect_pending_work(control_snapshot, record_view)
        terminal = {
            item.plan_operation_id
            for item in record_view.operation_results
            if item.execution_status in {"succeeded", "failed", "indeterminate"}
        }
        return tuple(
            item for item in pending.verification
            if item.plan_operation_id in terminal
        )

    def process_follow_up_verifications(self):
        """Process currently eligible verification obligations without resuming the plan."""
        from coordinator.pending_work import detect_pending_work

        if self._follow_up_inputs is None:
            raise RuntimeError("The original validated execution inputs are unavailable.")
        if self._verification_evaluator is None:
            raise RuntimeError("VerificationEvaluator was not configured.")

        plan, execution_context, _runtime_context = self._follow_up_inputs
        plan_operations = {item.id: item for item in plan.operations}
        gate = create_follow_up_admission_gate(
            self._execution_control, self._execution_record,
        )

        # Re-read the authoritative snapshot before each obligation. This avoids
        # acting on an obligation resolved by another committed transition.
        initial_snapshot = self._event_stream.snapshot()
        initial_control = self._execution_control.snapshot(initial_snapshot)
        initial_record = self._execution_record.view(initial_snapshot)
        if (
            initial_control.state.state != "interrupted"
            or initial_control.state.scope_closed
            or initial_control.state.follow_up_started_at is None
            or initial_control.state.follow_up_deadline is None
            or initial_record.follow_up_started_at != initial_control.state.follow_up_started_at
            or initial_record.follow_up_deadline != initial_control.state.follow_up_deadline
        ):
            raise RuntimeError("An active, matching Follow-up window is required.")

        pending = detect_pending_work(initial_control, initial_record)
        for item in pending.verification:
            snapshot = self._event_stream.snapshot()
            control_snapshot = self._execution_control.snapshot(snapshot)
            record_view = self._execution_record.view(snapshot)
            current = detect_pending_work(control_snapshot, record_view)
            if not any(
                candidate.category == "verification"
                and candidate.plan_operation_id == item.plan_operation_id
                for candidate in current.items
            ):
                continue

            operation_result = next(
                (
                    result for result in record_view.operation_results
                    if result.plan_operation_id == item.plan_operation_id
                ),
                None,
            )
            if operation_result is None or operation_result.execution_status not in {
                "succeeded", "failed", "indeterminate",
            }:
                # A still-running invocation is not eligible for verification.
                # A later Coordinator pass may revisit it after its outcome is recorded.
                continue

            plan_operation = plan_operations.get(item.plan_operation_id)
            if plan_operation is None:
                raise RuntimeError("Pending verification does not belong to the original plan.")
            definition = get_operation_definition(plan_operation.operation)
            if definition is None:
                raise RuntimeError("The original validated operation is no longer in the catalog.")

            now = self._clock()
            remaining = (control_snapshot.state.follow_up_deadline - now).total_seconds()
            if remaining <= 0:
                break

            runner = create_follow_up_verification_runner(
                gate, plan_operation_id=item.plan_operation_id,
            )
            verification = self._verification_evaluator.evaluate(
                VerificationRequest(
                    plan_operation_id=item.plan_operation_id,
                    operation_id=definition.operation_id,
                    resolved_parameters=plan_operation.parameters,
                    verification=definition.verification,
                    effects=VerificationEffectsView(
                        state_changes=tuple(definition.effects.state_changes),
                        resource_changes=tuple(definition.effects.resource_changes),
                        external_effects=tuple(definition.effects.external_effects),
                    ),
                    operation_result=operation_result,
                    context=VerificationContextView(
                        observations=execution_context.observations,
                        evidence_sources=execution_context.evidence_sources,
                    ),
                    control_view_provider=self,
                ),
                remaining,
                work_runner=runner,
            )
            self._execution_record.record_verification_result(
                verification, timestamp=self._clock(),
            )

        final_snapshot = self._event_stream.snapshot()
        return detect_pending_work(
            self._execution_control.snapshot(final_snapshot),
            self._execution_record.view(final_snapshot),
        )

    def finalize_follow_up(self, *, timestamp: datetime) -> CommitResult:
        """Resolve Follow-up obligations and atomically close record, control, and stream."""
        from coordinator.follow_up import FollowUpResolution
        from coordinator.pending_work import detect_pending_work
        snapshot = self._event_stream.snapshot()
        if snapshot.closed:
            return CommitResult(False, rejection_reason="stream_closed")
        control_snapshot = self._execution_control.snapshot(snapshot)
        record_view = self._execution_record.view(snapshot)
        control_state = control_snapshot.state
        if control_state.state != "interrupted" or control_state.scope_closed:
            return CommitResult(False, rejection_reason="follow_up_not_active")
        if (
            control_state.follow_up_started_at is None
            or control_state.follow_up_deadline is None
            or record_view.follow_up_started_at != control_state.follow_up_started_at
            or record_view.follow_up_deadline != control_state.follow_up_deadline
        ):
            return CommitResult(False, rejection_reason="follow_up_window_mismatch")
        if record_view.finished_at is not None:
            return CommitResult(False, rejection_reason="execution_record_closed")
        if not isinstance(timestamp, datetime) or timestamp.tzinfo is None or timestamp.utcoffset() is None:
            return CommitResult(False, rejection_reason="invalid_timestamp")
        if timestamp < control_state.follow_up_started_at:
            return CommitResult(False, rejection_reason="invalid_timestamp")
        pending = detect_pending_work(control_snapshot, record_view)
        expired = timestamp >= control_state.follow_up_deadline
        status_by_cause: dict[str, ExecutionStatus] = {
            "cancellation": "cancelled",
            "timeout": "timed_out",
        }
        status = status_by_cause.get(control_state.interruption_cause)
        if status is None:
            return CommitResult(False, rejection_reason="interruption_cause_missing")
        if pending.items and not expired:
            return CommitResult(False, rejection_reason="follow_up_work_pending")
        resolutions = tuple(
            FollowUpResolution(
                category=item.category,
                plan_operation_id=item.plan_operation_id,
                work_kind=item.work_kind,
                status={
                    "readiness": "unknown",
                    "execution": "indeterminate",
                    "verification": "not_verifiable",
                }[item.category],
                finalized_at=timestamp,
                admission_id=item.admission_id,
                work_id=item.work_id,
                reason="follow_up_deadline_expired",
            )
            for item in pending.items
        )
        record_preparation = self._execution_record.prepare_finalize_follow_up(
            resolutions, status, timestamp=timestamp,
        )
        control_preparation = self._execution_control.prepare_finalize_follow_up(
            timestamp=timestamp,
        )
        if record_preparation.transition is None:
            return CommitResult(False, rejection_reason=record_preparation.rejection_reason)
        if control_preparation.transition is None:
            return CommitResult(False, rejection_reason=control_preparation.rejection_reason)
        record_transition = record_preparation.transition
        control_transition = control_preparation.transition
        if (
            record_transition.expected_state is not snapshot.states.get("execution_record")
            or control_transition.expected_state is not snapshot.states.get("execution_control")
        ):
            return CommitResult(False, rejection_reason="stale_state")
        return self._event_stream.commit_and_close(record_transition, control_transition)

    def finalize_pending_interruption(self, *, timestamp: datetime) -> CommitResult:
        """Retry technical closure without repeating execution or verification."""
        from coordinator.pending_work import detect_pending_work

        if (
            not isinstance(timestamp, datetime)
            or timestamp.tzinfo is None
            or timestamp.utcoffset() is None
        ):
            return CommitResult(False, rejection_reason="invalid_timestamp")

        snapshot = self._event_stream.snapshot()
        if snapshot.closed:
            return CommitResult(False, rejection_reason="stream_closed")

        control_snapshot = self._execution_control.snapshot(snapshot)
        record_view = self._execution_record.view(snapshot)
        control_state = control_snapshot.state

        if record_view.finished_at is not None:
            return CommitResult(False, rejection_reason="execution_record_closed")

        if control_state.state != "interrupted":
            return CommitResult(
                False,
                rejection_reason="interrupted_execution_not_finalizable",
            )

        started_at = control_state.follow_up_started_at
        deadline = control_state.follow_up_deadline

        if (started_at is None) != (deadline is None):
            return CommitResult(False, rejection_reason="follow_up_window_mismatch")

        if started_at is None:
            return self.finalize_interrupted(timestamp=timestamp)

        if (
            record_view.follow_up_started_at != started_at
            or record_view.follow_up_deadline != deadline
        ):
            return CommitResult(False, rejection_reason="follow_up_window_mismatch")

        pending = detect_pending_work(control_snapshot, record_view)

        if pending.items and timestamp < deadline:
            return CommitResult(False, rejection_reason="follow_up_work_pending")

        final_timestamp = max(timestamp, deadline) if pending.items else timestamp
        return self.finalize_follow_up(timestamp=final_timestamp)

    def finalize_interrupted(self, *, timestamp: datetime) -> CommitResult:
        """Resolve pending obligations and close record/control without Follow-up scope."""
        from coordinator.follow_up import FollowUpResolution
        from coordinator.pending_work import detect_pending_work

        snapshot = self._event_stream.snapshot()
        if snapshot.closed:
            return CommitResult(False, rejection_reason="stream_closed")
        control_snapshot = self._execution_control.snapshot(snapshot)
        record_view = self._execution_record.view(snapshot)
        control_state = control_snapshot.state
        if (
            control_state.state != "interrupted"
            or control_state.scope_closed
            or control_state.follow_up_started_at is not None
            or control_state.follow_up_deadline is not None
        ):
            return CommitResult(False, rejection_reason="interrupted_without_follow_up_not_applicable")
        if record_view.finished_at is not None:
            return CommitResult(False, rejection_reason="execution_record_closed")
        if not isinstance(timestamp, datetime) or timestamp.tzinfo is None or timestamp.utcoffset() is None:
            return CommitResult(False, rejection_reason="invalid_timestamp")
        if record_view.started_at is not None and timestamp < record_view.started_at:
            return CommitResult(False, rejection_reason="invalid_timestamp")

        pending = detect_pending_work(control_snapshot, record_view)
        terminal_operation_ids = {
            item.plan_operation_id
            for item in record_view.operation_results
            if item.execution_status in {"succeeded", "failed", "indeterminate"}
        }
        if any(
            item.category == "verification"
            and item.plan_operation_id in terminal_operation_ids
            for item in pending.items
        ):
            return CommitResult(False, rejection_reason="eligible_verification_pending")
        resolutions = tuple(
            FollowUpResolution(
                category=item.category,
                plan_operation_id=item.plan_operation_id,
                work_kind=item.work_kind,
                status={
                    "readiness": "unknown",
                    "execution": "indeterminate",
                    "verification": "not_verifiable",
                }[item.category],
                finalized_at=timestamp,
                admission_id=item.admission_id,
                work_id=item.work_id,
                reason="interrupted_without_follow_up",
            )
            for item in pending.items
        )
        status_by_cause: dict[str, ExecutionStatus] = {
            "cancellation": "cancelled",
            "timeout": "timed_out",
        }
        status = status_by_cause.get(control_state.interruption_cause)
        if status is None:
            return CommitResult(False, rejection_reason="interruption_cause_missing")
        record_preparation = self._execution_record.prepare_finalize_interrupted(
            resolutions, status, timestamp=timestamp,
        )
        control_preparation = self._execution_control.prepare_finalize_interrupted(
            timestamp=timestamp,
        )
        if record_preparation.transition is None:
            return CommitResult(False, rejection_reason=record_preparation.rejection_reason)
        if control_preparation.transition is None:
            return CommitResult(False, rejection_reason=control_preparation.rejection_reason)
        record_transition = record_preparation.transition
        control_transition = control_preparation.transition
        if (
            record_transition.expected_state is not snapshot.states.get("execution_record")
            or control_transition.expected_state is not snapshot.states.get("execution_control")
        ):
            return CommitResult(False, rejection_reason="stale_state")
        return self.commit_prepared(
            record_transition=record_transition,
            control_transition=control_transition,
        )

    def commit_prepared(self, *, record_transition, control_transition) -> CommitResult:
        """Atomically commit one prepared transition from each state owner."""
        from coordinator.event_stream import PreparedTransition
        if not isinstance(record_transition, PreparedTransition):
            raise TypeError("record_transition must be a PreparedTransition.")
        if not isinstance(control_transition, PreparedTransition):
            raise TypeError("control_transition must be a PreparedTransition.")
        if record_transition.state_cell is not self._execution_record._state_cell:
            raise ValueError("record_transition does not target this Executor's ExecutionRecord.")
        if control_transition.state_cell is not self._execution_control._state_cell:
            raise ValueError("control_transition does not target this Executor's ExecutionControl.")
        return self._event_stream.commit(record_transition, control_transition)
