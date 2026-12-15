"""Multi-run Coordinator: per-run composition and immutable administration views."""

from __future__ import annotations

import math
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable, Literal

from coordinator.authorization import AuthorizationEvaluator
from coordinator.conditions import ConditionEvaluator
from coordinator.event_stream import EventContract, EventStream
from coordinator.execution_context import ExecutionContext
from coordinator.execution_control import ExecutionControl
from coordinator.execution_record import ExecutionRecord, ExecutionRecordView
from coordinator.executor import Executor
from coordinator.implementations.registry import Registry
from coordinator.plan import Plan
from coordinator.runtime_context import RuntimeContext
from coordinator.verification import VerificationEvaluator


CoordinatorLifecycle = Literal["created", "starting", "running", "finalizing", "finished"]
AdministrativeResult = Literal[
    "succeeded", "failed", "cancelled", "initialization_failed"
]


@dataclass(frozen=True, slots=True)
class CoordinatorActionResult:
    """Immutable result of an administrative Coordinator request."""

    accepted: bool
    reason: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.accepted, bool):
            raise TypeError("accepted must be a bool.")
        if self.reason is not None and not isinstance(self.reason, str):
            raise TypeError("reason must be a string or None.")


@dataclass(frozen=True, slots=True)
class CoordinatorExecutionView:
    """Immutable administrative projection of one run."""

    run_id: str
    lifecycle: CoordinatorLifecycle
    result: AdministrativeResult | None
    created_at: datetime
    start_requested_at: datetime | None
    started_at: datetime | None
    finished_at: datetime | None
    failure_code: str | None
    execution: ExecutionRecordView | None
    events: tuple[object, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.run_id, str) or not self.run_id:
            raise ValueError("run_id must be a non-empty string.")
        if self.lifecycle not in {"created", "starting", "running", "finalizing", "finished"}:
            raise ValueError("Unsupported Coordinator lifecycle.")
        if self.result not in {None, "succeeded", "failed", "cancelled", "initialization_failed"}:
            raise ValueError("Unsupported administrative result.")
        if self.failure_code is not None and not isinstance(self.failure_code, str):
            raise TypeError("failure_code must be a string or None.")
        if self.execution is not None and not isinstance(self.execution, ExecutionRecordView):
            raise TypeError("execution must be an ExecutionRecordView or None.")
        object.__setattr__(self, "events", tuple(self.events))


@dataclass(slots=True)
class _RunEntry:
    """Private mutable ownership record for one isolated run."""

    run_id: str
    plan: Plan
    execution_context: ExecutionContext
    runtime_context: RuntimeContext
    timeout_seconds: float
    created_at: datetime
    event_stream: EventStream | None = None
    execution_record: ExecutionRecord | None = None
    execution_control: ExecutionControl | None = None
    executor: Executor | None = None
    lifecycle: CoordinatorLifecycle = "created"
    result: AdministrativeResult | None = None
    start_requested_at: datetime | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    failure_code: str | None = None
    future: Future | None = None
    cancel_request_id: str | None = None


# Event names are fixed by the ExecutionRecord and ExecutionControl contracts.
_RECORD_EVENT_TYPES = (
    "record_created",
    "plan_validation_completed",
    "execution_started",
    "authorization_result_recorded",
    "authorization_result_updated",
    "precondition_result_recorded",
    "precondition_result_updated",
    "availability_result_recorded",
    "availability_result_updated",
    "operation_result_updated",
    "verification_result_recorded",
    "follow_up_started",
    "follow_up_item_finalized",
    "execution_closed",
)

_CONTROL_EVENT_TYPES = (
    "cancellation_requested",
    "cancellation_withdrawn",
    "interruption_acknowledged",
    "timeout_occurred",
    "cancellation_no_longer_applicable",
    "control_closed",
    "follow_up_scope_started",
    "plan_stage_admitted",
    "child_work_admitted",
    "work_started",
    "work_admission_completed",
    "follow_up_verification_admitted",
    "work_admission_superseded",
    "work_admission_finalized",
)


class Coordinator:
    """Create and retain isolated per-run execution components.

    Run administration is serialized under a short-lived lock. Executor work
    and collaborator calls always run outside that lock.
    """

    def __init__(
        self,
        *,
        authorization_evaluator: AuthorizationEvaluator,
        condition_evaluator: ConditionEvaluator,
        verification_evaluator: VerificationEvaluator,
        registry: Registry,
        follow_up_duration_seconds: float,
        max_workers: int = 4,
        clock: Callable[[], datetime] | None = None,
        run_id_factory: Callable[[], str] | None = None,
    ) -> None:
        for name, collaborator, method in (
            ("authorization_evaluator", authorization_evaluator, "evaluate"),
            ("condition_evaluator", condition_evaluator, "evaluate"),
            ("verification_evaluator", verification_evaluator, "evaluate"),
        ):
            if not callable(getattr(collaborator, method, None)):
                raise TypeError(f"{name} must implement {method}().")
        if not isinstance(registry, Registry):
            raise TypeError("registry must be a Registry.")
        if (
            isinstance(follow_up_duration_seconds, bool)
            or not isinstance(follow_up_duration_seconds, (int, float))
            or not math.isfinite(follow_up_duration_seconds)
            or follow_up_duration_seconds <= 0
        ):
            raise ValueError("follow_up_duration_seconds must be a positive finite number.")
        if isinstance(max_workers, bool) or not isinstance(max_workers, int) or max_workers < 1:
            raise ValueError("max_workers must be a positive integer.")
        if clock is not None and not callable(clock):
            raise TypeError("clock must be callable.")
        if run_id_factory is not None and not callable(run_id_factory):
            raise TypeError("run_id_factory must be callable.")

        self._authorization_evaluator = authorization_evaluator
        self._condition_evaluator = condition_evaluator
        self._verification_evaluator = verification_evaluator
        self._registry = registry
        self._follow_up_duration_seconds = float(follow_up_duration_seconds)
        self._max_workers = max_workers
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._run_id_factory = run_id_factory or (lambda: str(uuid.uuid4()))
        self._lock = threading.RLock()
        self._runs: dict[str, _RunEntry] = {}
        self._shutdown = False
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="agent-run")

    def create_execution(
        self,
        *,
        plan: Plan,
        execution_context: ExecutionContext,
        runtime_context: RuntimeContext,
        timeout_seconds: float,
    ) -> str:
        """Allocate a run identifier and compose isolated per-run components."""
        if not isinstance(plan, Plan):
            raise TypeError("plan must be a Plan.")
        if not isinstance(execution_context, ExecutionContext):
            raise TypeError("execution_context must be an ExecutionContext.")
        if not isinstance(runtime_context, RuntimeContext):
            raise TypeError("runtime_context must be a RuntimeContext.")
        if dict(execution_context.environment) != dict(runtime_context.environment):
            raise ValueError("ExecutionContext.environment must match RuntimeContext.environment.")
        if (
            isinstance(timeout_seconds, bool)
            or not isinstance(timeout_seconds, (int, float))
            or not math.isfinite(timeout_seconds)
            or timeout_seconds <= 0
        ):
            raise ValueError("timeout_seconds must be a positive finite number.")

        run_id = self._run_id_factory()
        if not isinstance(run_id, str) or not run_id.strip():
            raise ValueError("run_id_factory must return a non-empty string.")
        created_at = self._clock()
        if not isinstance(created_at, datetime) or created_at.tzinfo is None or created_at.utcoffset() is None:
            raise ValueError("Coordinator clock must return a timezone-aware datetime.")

        entry = _RunEntry(
            run_id=run_id,
            plan=plan,
            execution_context=execution_context,
            runtime_context=runtime_context,
            timeout_seconds=float(timeout_seconds),
            created_at=created_at,
        )
        with self._lock:
            if self._shutdown:
                raise RuntimeError("Coordinator is shut down and cannot create executions.")
            if run_id in self._runs:
                raise ValueError(f"run_id_factory returned a duplicate identifier: {run_id}.")
            # Retain the allocated identifier before constructing any run component.
            self._runs[run_id] = entry
            try:
                contracts = tuple(
                    EventContract(name, 1, frozenset({"execution_record"}))
                    for name in _RECORD_EVENT_TYPES
                ) + tuple(
                    EventContract(name, 1, frozenset({"execution_control"}))
                    for name in _CONTROL_EVENT_TYPES
                )
                stream = EventStream(
                    run_id=run_id,
                    contracts=contracts,
                    clock=self._clock,
                )
                entry.event_stream = stream
                record_emitter = stream.register_emitter("execution_record")
                control_emitter = stream.register_emitter("execution_control")
                record = ExecutionRecord(
                    run_id=run_id,
                    plan_id=plan.plan_id,
                    event_stream=stream,
                    emitter=record_emitter,
                    created_at=created_at,
                    clock=self._clock,
                )
                entry.execution_record = record
                control = ExecutionControl(
                    run_id=run_id,
                    event_stream=stream,
                    emitter=control_emitter,
                    clock=self._clock,
                )
                entry.execution_control = control
                entry.executor = Executor(
                    execution_record=record,
                    execution_control=control,
                    event_stream=stream,
                    authorization_evaluator=self._authorization_evaluator,
                    condition_evaluator=self._condition_evaluator,
                    verification_evaluator=self._verification_evaluator,
                    registry=self._registry,
                    clock=self._clock,
                )
            except Exception:
                self._retain_initialization_failure(entry)
        return run_id

    def execute(self, run_id: str) -> CoordinatorActionResult:
        """Request one asynchronous start; the worker must win start arbitration."""
        with self._lock:
            entry = self._require_run(run_id)
            if self._shutdown:
                return CoordinatorActionResult(False, "coordinator_shutting_down")
            if entry.lifecycle != "created":
                return CoordinatorActionResult(False, "execution_already_started_or_finished")
            entry.start_requested_at = self._clock()
            entry.lifecycle = "starting"
            try:
                entry.future = self._pool.submit(self._run_entry, run_id)
            except Exception:
                self._finalize_pre_executor_failure(entry)
                return CoordinatorActionResult(False, "worker_submission_failed")
            return CoordinatorActionResult(True)

    def cancel_execution(self, run_id: str) -> CoordinatorActionResult:
        """Cancel before start or request cooperative interruption after start."""
        with self._lock:
            entry = self._require_run(run_id)
            if entry.lifecycle in {"created", "starting"}:
                self._finalize_pre_start_cancellation(entry)
                return CoordinatorActionResult(entry.lifecycle == "finished", entry.failure_code)
            if entry.lifecycle == "running":
                request_id = entry.cancel_request_id or f"coordinator-cancel-{entry.run_id}"
                for _ in range(8):
                    try:
                        result = entry.execution_control.request_cancel(request_id)
                    except RuntimeError as error:
                        if "stale_state" in str(error):
                            continue
                        return CoordinatorActionResult(False, "cancellation_commit_failed")
                    if result.accepted:
                        entry.cancel_request_id = request_id
                        return CoordinatorActionResult(True)
                    return CoordinatorActionResult(False, result.reason or "cancellation_rejected")
                return CoordinatorActionResult(False, "control_state_busy")
            return CoordinatorActionResult(False, "execution_not_cancellable")

    def _run_entry(self, run_id: str) -> None:
        with self._lock:
            entry = self._require_run(run_id)
            if entry.lifecycle != "starting":
                return
            try:
                entry.started_at = self._clock()
            except Exception:
                self._finalize_pre_executor_failure(entry)
                return
            entry.lifecycle = "running"
            executor = entry.executor
        try:
            executor.execute(plan=entry.plan, execution_context=entry.execution_context,
                             runtime_context=entry.runtime_context, timeout_seconds=entry.timeout_seconds)
        except Exception:
            with self._lock:
                if entry.execution_record is not None and entry.execution_record.status == "pending":
                    self._finalize_pre_executor_failure(entry)
                elif entry.execution_record is not None and entry.execution_record.state.finished_at is not None:
                    self._finish_from_record(entry)
                else:
                    # Executor owns technical record mutation. Preserve the open
                    # record for diagnosis rather than rewriting its status here.
                    entry.lifecycle = "finalizing"
                    entry.failure_code = "executor_execution_failed"
            return
        self._complete_interrupted_run(entry)

    def _complete_interrupted_run(self, entry: _RunEntry) -> None:
        """Own the bounded Follow-up policy while Executor owns technical closure."""
        executor = entry.executor
        record = entry.execution_record
        if executor is None or record is None:
            with self._lock:
                self._finalize_pre_executor_failure(entry)
            return
        if record.finished_at is not None:
            with self._lock:
                self._finish_from_record(entry)
            return

        try:
            pending = executor.pending_work()
            if pending.is_empty:
                finalized = executor.finalize_interrupted(timestamp=self._clock())
                if not finalized.committed:
                    raise RuntimeError(finalized.rejection_reason or "interrupted_finalization_rejected")
                with self._lock:
                    self._finish_from_record(entry)
                return

            eligible = executor.eligible_follow_up_verifications()
            if not eligible:
                finalized = executor.finalize_interrupted(timestamp=self._clock())
                if finalized.committed:
                    with self._lock:
                        self._finish_from_record(entry)
                    return
                if finalized.rejection_reason != "eligible_verification_pending":
                    raise RuntimeError(finalized.rejection_reason or "interrupted_finalization_rejected")
                # The Executor's fresh snapshot found a newly eligible outcome;
                # re-enter the Follow-up decision from that authoritative state.
                eligible = executor.eligible_follow_up_verifications()
                if not eligible:
                    raise RuntimeError("follow_up_eligibility_changed")

            started_at = self._clock()
            deadline = started_at + timedelta(seconds=self._follow_up_duration_seconds)
            started = None
            for _ in range(8):
                eligible = executor.eligible_follow_up_verifications()
                if not eligible:
                    finalized = executor.finalize_interrupted(timestamp=self._clock())
                    if finalized.committed:
                        with self._lock:
                            self._finish_from_record(entry)
                        return
                    if finalized.rejection_reason == "eligible_verification_pending":
                        continue
                    raise RuntimeError(finalized.rejection_reason or "interrupted_finalization_rejected")
                started = executor.begin_follow_up(started_at=started_at, deadline=deadline)
                if started.committed:
                    break
                if started.rejection_reason != "stale_state":
                    raise RuntimeError(started.rejection_reason or "follow_up_start_rejected")
            if started is None or not started.committed:
                raise RuntimeError("follow_up_start_state_busy")

            monotonic_deadline = time.monotonic() + self._follow_up_duration_seconds
            pending = executor.process_follow_up_verifications()
            while pending.items and time.monotonic() < monotonic_deadline:
                eligible = executor.eligible_follow_up_verifications()
                if eligible:
                    pending = executor.process_follow_up_verifications()
                    continue
                time.sleep(min(0.05, max(0.0, monotonic_deadline - time.monotonic())))
                pending = executor.pending_work()

            # Executor rechecks the authoritative snapshot and deadline before
            # resolving obligations and atomically closing all three resources.
            final_timestamp = self._clock()
            if pending.items:
                final_timestamp = max(final_timestamp, deadline)
            finalized = executor.finalize_follow_up(timestamp=final_timestamp)
            if not finalized.committed:
                # A stale attempt is retried only from a fresh authoritative view.
                for _ in range(8):
                    pending = executor.pending_work()
                    if pending.items and self._clock() < deadline:
                        time.sleep(min(0.01, max(0.0, (deadline - self._clock()).total_seconds())))
                        continue
                    final_timestamp = self._clock()
                    if pending.items:
                        final_timestamp = max(final_timestamp, deadline)
                    finalized = executor.finalize_follow_up(timestamp=final_timestamp)
                    if finalized.committed:
                        break
                if not finalized.committed:
                    raise RuntimeError(finalized.rejection_reason or "follow_up_finalization_rejected")
            with self._lock:
                self._finish_from_record(entry)
        except Exception:
            with self._lock:
                entry.lifecycle = "finalizing"
                entry.failure_code = "interrupted_finalization_failed"

    def _finish_from_record(self, entry: _RunEntry) -> None:
        record, stream = entry.execution_record, entry.event_stream
        if record is None or stream is None:
            self._finalize_pre_executor_failure(entry)
            return
        view = record.view()
        if view.finished_at is None:
            entry.lifecycle = "finalizing"
            entry.failure_code = "interrupted_execution_requires_follow_up"
            return
        try:
            if not stream.is_closed:
                stream.close()
            entry.result = "succeeded" if view.status == "success" else ("cancelled" if view.status == "cancelled" else "failed")
            entry.finished_at = self._clock()
            entry.lifecycle = "finished"
            entry.failure_code = None
        except Exception:
            entry.lifecycle = "finalizing"
            entry.failure_code = "event_stream_finalization_failed"

    def _finalize_pre_start_cancellation(self, entry: _RunEntry) -> None:
        control, record, stream = entry.execution_control, entry.execution_record, entry.event_stream
        if control is None or record is None or stream is None:
            self._finalize_pre_executor_failure(entry)
            return
        request_id = f"coordinator-cancel-{entry.run_id}"
        try:
            requested = control.request_cancel(request_id)
            if not requested.accepted and control.view().state != "cancellation_pending":
                raise RuntimeError("pre-start cancellation request rejected")
            acknowledged = control.acknowledge_cancel(request_id)
            if not acknowledged.accepted and control.view().state != "interrupted":
                raise RuntimeError("pre-start cancellation acknowledgement rejected")
            timestamp = self._clock()
            rp = record.prepare_close("cancelled", timestamp=timestamp)
            cp = control.prepare_close()
            if rp.transition is None or cp.transition is None:
                raise RuntimeError("pre-start cancellation close preparation rejected")
            committed = stream.commit_and_close(rp.transition, cp.transition)
            if not committed.committed:
                raise RuntimeError("pre-start cancellation transaction rejected")
            entry.result, entry.finished_at, entry.lifecycle = "cancelled", timestamp, "finished"
        except Exception:
            entry.lifecycle = "finalizing"
            entry.failure_code = "pre_start_cancellation_finalization_failed"

    def _finalize_pre_executor_failure(self, entry: _RunEntry) -> None:
        self._close_failed_run(entry, "initialization_failed", "worker_initialization_failed")

    def _close_failed_run(self, entry: _RunEntry, status: str, failure_code: str) -> None:
        record, control, stream = entry.execution_record, entry.execution_control, entry.event_stream
        if record is None or control is None or stream is None:
            entry.result, entry.failure_code = "initialization_failed", failure_code
            entry.finished_at, entry.lifecycle = self._clock(), "finished"
            return
        try:
            timestamp = self._clock()
            rp, cp = record.prepare_close(status, timestamp=timestamp), control.prepare_close()
            if rp.transition is None or cp.transition is None:
                raise RuntimeError("failure close preparation rejected")
            committed = stream.commit_and_close(rp.transition, cp.transition)
            if not committed.committed:
                raise RuntimeError("failure close transaction rejected")
            entry.result = "initialization_failed" if status == "initialization_failed" else "failed"
            entry.failure_code, entry.finished_at, entry.lifecycle = failure_code, timestamp, "finished"
        except Exception:
            entry.lifecycle = "finalizing"
            entry.failure_code = "failure_finalization_failed"


    def retry_finalization(self, run_id: str) -> CoordinatorActionResult:
        with self._lock:
            entry = self._require_run(run_id)

            if entry.lifecycle == "finished":
                record = entry.execution_record
                stream = entry.event_stream
                if (
                    record is not None
                    and stream is not None
                    and record.view().finished_at is not None
                    and stream.is_closed
                ):
                    return CoordinatorActionResult(True)
                return CoordinatorActionResult(
                    False, "run_finalization_state_changed",
                )

            if entry.lifecycle != "finalizing":
                return CoordinatorActionResult(False, "run_not_finalizing")

            stream = entry.event_stream
            record = entry.execution_record
            executor = entry.executor

            if stream is None:
                entry.result = "initialization_failed"
                entry.finished_at = self._clock()
                entry.failure_code = None
                entry.lifecycle = "finished"
                return CoordinatorActionResult(True)

        if record is None:
            return CoordinatorActionResult(False, "execution_record_unavailable")

        if record.view().finished_at is None:
            if stream.is_closed:
                return CoordinatorActionResult(
                    False, "closed_stream_with_open_execution_record",
                )
            if executor is None:
                return CoordinatorActionResult(False, "executor_unavailable")

            finalized = None
            for _ in range(8):
                try:
                    finalized = executor.finalize_pending_interruption(
                        timestamp=self._clock(),
                    )
                except Exception:
                    return CoordinatorActionResult(
                        False, "technical_finalization_failed",
                    )

                if finalized.committed:
                    break

                if finalized.rejection_reason == "stale_state":
                    continue

                if finalized.rejection_reason in {
                    "execution_record_closed",
                    "stream_closed",
                }:
                    # Another retry may have completed technical closure.
                    if (
                        record.view().finished_at is not None
                        and stream.is_closed
                    ):
                        break

                return CoordinatorActionResult(
                    False,
                    finalized.rejection_reason
                    or "technical_finalization_rejected",
                )

            if finalized is None or (
                not finalized.committed
                and not (
                    record.view().finished_at is not None
                    and stream.is_closed
                )
            ):
                return CoordinatorActionResult(
                    False, "technical_finalization_state_busy",
                )

        with self._lock:
            if entry.lifecycle == "finished":
                if (
                    record.view().finished_at is not None
                    and stream.is_closed
                ):
                    return CoordinatorActionResult(True)
                return CoordinatorActionResult(
                    False, "run_finalization_state_changed",
                )

            if entry.lifecycle != "finalizing":
                return CoordinatorActionResult(
                    False, "run_finalization_state_changed",
                )

            self._finish_from_record(entry)

            if entry.lifecycle != "finished":
                return CoordinatorActionResult(
                    False,
                    entry.failure_code or "administrative_finalization_failed",
                )

            return CoordinatorActionResult(True)

    def shutdown(self, *, wait: bool = True) -> None:
        """Stop accepting starts without cancelling or rewriting active runs."""
        if not isinstance(wait, bool):
            raise TypeError("wait must be a bool.")
        with self._lock:
            if self._shutdown:
                return
            self._shutdown = True
        self._pool.shutdown(wait=wait, cancel_futures=False)

    def get_execution(self, run_id: str) -> CoordinatorExecutionView:
        """Return an immutable administrative and technical snapshot."""
        with self._lock:
            entry = self._require_run(run_id)
            return self._view(entry)

    def get_active_executions(self) -> tuple[CoordinatorExecutionView, ...]:
        """Return immutable views of all runs not administratively finished."""
        with self._lock:
            return tuple(
                self._view(entry)
                for entry in self._runs.values()
                if entry.lifecycle in {"created", "starting", "running", "finalizing"}
            )

    def _retain_initialization_failure(self, entry: _RunEntry) -> None:
        entry.failure_code = "run_initialization_failed"
        try:
            finished_at = self._clock()
            if (
                not isinstance(finished_at, datetime)
                or finished_at.tzinfo is None
                or finished_at.utcoffset() is None
            ):
                raise ValueError("Coordinator clock returned an invalid timestamp.")
        except Exception:
            # Preserve the allocated run even when the clock itself failed.
            finished_at = entry.created_at

        record = entry.execution_record
        control = entry.execution_control
        stream = entry.event_stream
        finalized = False
        if record is not None and control is not None and stream is not None:
            try:
                record_preparation = record.prepare_close(
                    "initialization_failed", timestamp=finished_at
                )
                control_preparation = control.prepare_close()
                if (
                    record_preparation.transition is not None
                    and control_preparation.transition is not None
                ):
                    committed = stream.commit(
                        record_preparation.transition,
                        control_preparation.transition,
                    )
                    if committed.committed:
                        stream.close()
                        finalized = True
            except Exception:
                finalized = False
        elif stream is not None:
            stream.close()
            finalized = stream.is_closed
        else:
            # No technical run resources were created; retain the administrative
            # initialization failure without fabricating an ExecutionRecord.
            finalized = True

        if finalized:
            entry.result = "initialization_failed"
            entry.finished_at = finished_at
            entry.lifecycle = "finished"
        else:
            entry.failure_code = "initialization_finalization_failed"
            entry.finished_at = None
            entry.lifecycle = "finalizing"

    def _require_run(self, run_id: str) -> _RunEntry:
        if not isinstance(run_id, str) or not run_id:
            raise ValueError("run_id must be a non-empty string.")
        try:
            return self._runs[run_id]
        except KeyError as exc:
            raise KeyError(f"Unknown run_id: {run_id}.") from exc

    @staticmethod
    def _view(entry: _RunEntry) -> CoordinatorExecutionView:
        record_view = entry.execution_record.view() if entry.execution_record is not None else None
        events = entry.event_stream.events if entry.event_stream is not None else ()
        return CoordinatorExecutionView(
            run_id=entry.run_id,
            lifecycle=entry.lifecycle,
            result=entry.result,
            created_at=entry.created_at,
            start_requested_at=entry.start_requested_at,
            started_at=entry.started_at,
            finished_at=entry.finished_at,
            failure_code=entry.failure_code,
            execution=record_view,
            events=events,
        )
