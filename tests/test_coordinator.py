"""Tests for coordinator delegation and independent artifact verification."""

import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from coordinator.main import run_workflow
from coordinator.coordinator import Coordinator
from coordinator.execution_context import ExecutionContext
from coordinator.implementations.registry import Registry
from coordinator.plan import Plan, PlanOperation
from coordinator.runtime_context import build_runtime_context
from coordinator.execution_record import OperationResult, VerificationResult
from coordinator.validator import validate_plan


class CoordinatorWorkflowTests(unittest.TestCase):
    def test_delegates_and_verifies_output(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "input.txt"
            source.write_text("Source text", encoding="utf-8")
            output = root / "result.pptx"
            log = root / "events.jsonl"
            content = {"title": "Title", "summary": "Summary", "key_points": ["Point"]}

            def fake_request(url, payload=None, timeout=30):
                if url.endswith("/health"):
                    return {"status": "ok", "agent": "test"}
                if url.endswith("/extract"):
                    return {"status": "success", "result": content}
                if url.endswith("/create"):
                    self.assertEqual(payload["content"], content)
                    output.write_bytes(b"pptx-test")
                    return {"status": "success", "result": {"status": "success", "output_path": str(output)}}
                if url.endswith("/verify"):
                    self.assertEqual(payload["output_path"], str(output))
                    self.assertEqual(payload["expected_content"], content)
                    return {"status": "success", "result": {
                        "status": "success", "valid": True,
                        "checks": {"file_integrity": True}, "errors": [],
                    }}
                self.fail(f"Unexpected URL: {url}")

            with patch("coordinator.main.request_json", side_effect=fake_request):
                result = run_workflow(source, output, log_path=log)

            self.assertEqual(result["status"], "success")
            self.assertTrue(result["verification"]["valid"])
            self.assertEqual(result["output_size_bytes"], len(b"pptx-test"))
            events = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
            self.assertEqual(events[-1]["status"], "verified")
            self.assertEqual(events[-1]["stage"], "workflow")
            self.assertIn("artifact_verification", [event["stage"] for event in events])

    def test_rejects_failed_artifact_verification(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "input.txt"
            source.write_text("Source text", encoding="utf-8")
            output = root / "result.pptx"

            def fake_request(url, payload=None, timeout=30):
                if url.endswith("/health"):
                    return {"status": "ok", "agent": "test"}
                if url.endswith("/extract"):
                    return {"status": "success", "result": {"title": "Title", "summary": "Summary", "key_points": ["Point"]}}
                if url.endswith("/create"):
                    output.write_bytes(b"not-really-a-pptx")
                    return {"status": "success", "result": {"status": "success"}}
                if url.endswith("/verify"):
                    return {"status": "success", "result": {
                        "status": "success", "valid": False, "errors": ["Slide title does not match."],
                    }}
                self.fail(f"Unexpected URL: {url}")

            with patch("coordinator.main.request_json", side_effect=fake_request):
                with self.assertRaisesRegex(RuntimeError, "Artifact verification failed"):
                    run_workflow(source, output, log_path=root / "events.jsonl")

    def test_rejects_missing_input(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            missing = Path(directory) / "missing.txt"
            with self.assertRaisesRegex(FileNotFoundError, "does not exist"):
                run_workflow(missing, Path(directory) / "result.pptx")

    def test_rejects_non_pptx_output(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "input.txt"
            source.write_text("Source", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "pptx"):
                run_workflow(source, Path(directory) / "result.pdf")


# General multi-run Coordinator composition tests.


_COORDINATOR_BASE_TIME = datetime(2026, 1, 1, tzinfo=timezone.utc)


class _CoordinatorAuthorization:
    def evaluate(self, *args, **kwargs):
        raise AssertionError("Evaluator must not run during run creation.")


class _CoordinatorConditions:
    def evaluate(self, *args, **kwargs):
        raise AssertionError("Evaluator must not run during run creation.")


class _CoordinatorVerification:
    def evaluate(self, *args, **kwargs):
        raise AssertionError("Evaluator must not run during run creation.")


def _multi_run_coordinator(*, run_ids=None, clock=None):
    identifiers = iter(run_ids or ("run-1", "run-2", "run-3"))
    return Coordinator(
        authorization_evaluator=_CoordinatorAuthorization(),
        condition_evaluator=_CoordinatorConditions(),
        verification_evaluator=_CoordinatorVerification(),
        registry=Registry([]),
        follow_up_duration_seconds=5,
        max_workers=2,
        clock=clock or (lambda: _COORDINATOR_BASE_TIME),
        run_id_factory=lambda: next(identifiers),
    )


def _create_coordinated_run(coordinator, plan_id="plan-1"):
    return coordinator.create_execution(
        plan=Plan(plan_id=plan_id, operations=[]),
        execution_context=ExecutionContext(),
        runtime_context=build_runtime_context({}, {}),
        timeout_seconds=30,
    )


class GeneralCoordinatorCompositionTests(unittest.TestCase):
    def test_create_execution_builds_isolated_pending_run_components(self):
        coordinator = _multi_run_coordinator()
        run_id = _create_coordinated_run(coordinator)
        view = coordinator.get_execution(run_id)
        entry = coordinator._runs[run_id]

        self.assertEqual(run_id, "run-1")
        self.assertEqual(view.lifecycle, "created")
        self.assertIsNone(view.result)
        self.assertEqual(view.execution.status, "pending")
        self.assertEqual(view.execution.run_id, run_id)
        self.assertEqual([event.event_type for event in view.events], ["record_created"])
        self.assertIs(entry.executor._event_stream, entry.event_stream)
        self.assertIs(entry.executor._execution_record, entry.execution_record)
        self.assertIs(entry.executor._execution_control, entry.execution_control)
        self.assertFalse(entry.event_stream.is_closed)

    def test_each_run_has_distinct_state_and_event_stream(self):
        coordinator = _multi_run_coordinator()
        first = _create_coordinated_run(coordinator, "plan-a")
        second = _create_coordinated_run(coordinator, "plan-b")
        first_entry = coordinator._runs[first]
        second_entry = coordinator._runs[second]

        self.assertNotEqual(first, second)
        self.assertIsNot(first_entry.event_stream, second_entry.event_stream)
        self.assertIsNot(first_entry.execution_record, second_entry.execution_record)
        self.assertIsNot(first_entry.execution_control, second_entry.execution_control)
        self.assertIsNot(first_entry.executor, second_entry.executor)
        self.assertEqual(first_entry.event_stream.run_id, first)
        self.assertEqual(second_entry.event_stream.run_id, second)

    def test_get_active_executions_returns_immutable_views(self):
        coordinator = _multi_run_coordinator()
        first = _create_coordinated_run(coordinator, "plan-a")
        second = _create_coordinated_run(coordinator, "plan-b")
        active = coordinator.get_active_executions()

        self.assertEqual({item.run_id for item in active}, {first, second})
        with self.assertRaises(AttributeError):
            active.append(None)
        with self.assertRaises((AttributeError, TypeError)):
            active[0].events[0].event_type = "changed"

    def test_duplicate_run_identifier_is_rejected_without_replacing_existing_run(self):
        coordinator = _multi_run_coordinator(run_ids=("same-id", "same-id"))
        first = _create_coordinated_run(coordinator)
        with self.assertRaisesRegex(ValueError, "duplicate identifier"):
            _create_coordinated_run(coordinator, "plan-second")

        self.assertEqual(coordinator.get_execution(first).execution.plan_id, "plan-1")
        self.assertEqual(len(coordinator._runs), 1)

    def test_initialization_failure_is_retained_and_queryable(self):
        calls = 0

        def failing_clock():
            nonlocal calls
            calls += 1
            if calls > 1:
                raise RuntimeError("internal clock detail")
            return _COORDINATOR_BASE_TIME

        coordinator = _multi_run_coordinator(clock=failing_clock)
        run_id = _create_coordinated_run(coordinator)
        view = coordinator.get_execution(run_id)

        self.assertEqual(view.lifecycle, "finished")
        self.assertEqual(view.result, "initialization_failed")
        self.assertEqual(view.failure_code, "run_initialization_failed")
        self.assertEqual(len(coordinator._runs), 1)

    def test_constructor_rejects_invalid_follow_up_duration_and_worker_count(self):
        kwargs = dict(
            authorization_evaluator=_CoordinatorAuthorization(),
            condition_evaluator=_CoordinatorConditions(),
            verification_evaluator=_CoordinatorVerification(),
            registry=Registry([]),
            follow_up_duration_seconds=5,
        )
        with self.assertRaises(ValueError):
            Coordinator(**{**kwargs, "follow_up_duration_seconds": 0})
        with self.assertRaises(ValueError):
            Coordinator(**kwargs, max_workers=0)



class _DeferredCoordinatorPool:
    def __init__(self):
        self.callback = None
        self.future = None

    def submit(self, callback, *args):
        from concurrent.futures import Future
        self.callback = lambda: callback(*args)
        self.future = Future()
        return self.future

    def shutdown(self, **kwargs):
        return None


class _SuccessfulFollowUpVerifier:
    def evaluate(self, request, timeout_seconds, *, work_runner):
        work_runner.run("verification", f"verify-{request.plan_operation_id}", lambda: None)
        return VerificationResult(request.plan_operation_id, "verified")


def _valid_coordinated_plan(plan_id="plan-follow-up"):
    return Plan(
        plan_id=plan_id,
        operations=[
            PlanOperation(
                id="first",
                operation="create_slide_from_text",
                parameters={"input_path": "first.txt", "output_path": "first.pptx"},
            ),
        ],
    )


def _replace_pool_with_deferred(coordinator):
    pool = _DeferredCoordinatorPool()
    coordinator._pool.shutdown()
    coordinator._pool = pool
    return pool


class GeneralCoordinatorExecutionTests(unittest.TestCase):
    def test_cancel_before_start_closes_pending_run_without_operation_slots(self):
        coordinator = _multi_run_coordinator()
        run_id = _create_coordinated_run(coordinator)
        result = coordinator.cancel_execution(run_id)
        view = coordinator.get_execution(run_id)

        self.assertTrue(result.accepted)
        self.assertEqual(view.lifecycle, "finished")
        self.assertEqual(view.result, "cancelled")
        self.assertEqual(view.execution.status, "cancelled")
        self.assertEqual(view.execution.operation_results, ())
        self.assertEqual(view.events[-1].event_type, "control_closed")
        coordinator.shutdown()

    def test_cancel_wins_starting_handshake_and_worker_never_enters_executor(self):
        coordinator = _multi_run_coordinator()
        pool = _DeferredCoordinatorPool()
        coordinator._pool.shutdown()
        coordinator._pool = pool
        run_id = _create_coordinated_run(coordinator)

        self.assertTrue(coordinator.execute(run_id).accepted)
        self.assertEqual(coordinator.get_execution(run_id).lifecycle, "starting")
        self.assertTrue(coordinator.cancel_execution(run_id).accepted)
        pool.callback()
        view = coordinator.get_execution(run_id)

        self.assertEqual(view.lifecycle, "finished")
        self.assertEqual(view.result, "cancelled")
        self.assertIsNone(view.started_at)
        self.assertEqual(view.execution.operation_results, ())
        pool.shutdown()

    def test_start_wins_handshake_and_executor_runs_once(self):
        coordinator = _multi_run_coordinator()
        pool = _DeferredCoordinatorPool()
        coordinator._pool.shutdown()
        coordinator._pool = pool
        run_id = _create_coordinated_run(coordinator)

        self.assertTrue(coordinator.execute(run_id).accepted)
        pool.callback()
        view = coordinator.get_execution(run_id)

        self.assertEqual(view.lifecycle, "finished")
        self.assertEqual(view.execution.status, "validation_failed")
        self.assertEqual(view.result, "failed")
        self.assertIsNotNone(view.started_at)
        self.assertFalse(coordinator.execute(run_id).accepted)
        pool.shutdown()



    def test_running_cancellation_uses_execution_control_request(self):
        coordinator = _multi_run_coordinator()
        run_id = _create_coordinated_run(coordinator)
        coordinator._runs[run_id].lifecycle = "running"

        first = coordinator.cancel_execution(run_id)
        event_count = len(coordinator.get_execution(run_id).events)
        second = coordinator.cancel_execution(run_id)
        view = coordinator.get_execution(run_id)

        self.assertTrue(first.accepted)
        self.assertTrue(second.accepted)
        self.assertEqual(view.lifecycle, "running")
        self.assertEqual(coordinator._runs[run_id].execution_control.view().state, "cancellation_pending")
        self.assertEqual(
            sum(event.event_type == "cancellation_requested" for event in view.events), 1
        )
        self.assertEqual(len(view.events), event_count)
        coordinator.shutdown()

    def test_runs_execute_and_finalize_independently(self):
        coordinator = _multi_run_coordinator()
        pool = _DeferredCoordinatorPool()
        coordinator._pool.shutdown()
        coordinator._pool = pool
        first = _create_coordinated_run(coordinator, "plan-first")
        second = _create_coordinated_run(coordinator, "plan-second")

        self.assertTrue(coordinator.execute(first).accepted)
        first_worker = pool.callback
        self.assertTrue(coordinator.execute(second).accepted)
        second_worker = pool.callback
        first_worker()
        first_view = coordinator.get_execution(first)
        second_view = coordinator.get_execution(second)

        self.assertEqual(first_view.lifecycle, "finished")
        self.assertEqual(second_view.lifecycle, "starting")
        second_worker()
        second_view = coordinator.get_execution(second)
        self.assertEqual(second_view.lifecycle, "finished")
        self.assertNotEqual(first_view.run_id, second_view.run_id)
        self.assertIsNot(coordinator._runs[first].event_stream, coordinator._runs[second].event_stream)
        pool.shutdown()

    def test_interruption_with_readiness_only_finalizes_without_follow_up(self):
        coordinator = _multi_run_coordinator()
        pool = _replace_pool_with_deferred(coordinator)
        plan = _valid_coordinated_plan()
        run_id = coordinator.create_execution(
            plan=plan, execution_context=ExecutionContext(),
            runtime_context=build_runtime_context({}, {}), timeout_seconds=30,
        )
        entry = coordinator._runs[run_id]
        executor, record, control = entry.executor, entry.execution_record, entry.execution_control

        def interrupted_execution(**kwargs):
            record.record_validation_result(validate_plan(plan))
            record.start(plan)
            stage = control.admit_stage(
                admission_id="stage-ready", work_id="stage-ready-work", plan_operation_id="first",
            )
            readiness = control.admit_child_work(
                admission_id="condition-ready", work_id="condition-ready-work",
                work_kind="condition_evaluation", stage_admission_id=stage.permit.admission_id,
                plan_operation_id="first",
            )
            control.start_work(readiness.permit)
            control.request_cancel("cancel-ready")
            control.acknowledge_cancel("cancel-ready")
            executor._follow_up_inputs = (plan, entry.execution_context, entry.runtime_context)

        executor.execute = interrupted_execution
        self.assertTrue(coordinator.execute(run_id).accepted)
        pool.callback()
        view = coordinator.get_execution(run_id)

        self.assertEqual(view.lifecycle, "finished")
        self.assertEqual(view.result, "cancelled")
        self.assertEqual(view.execution.status, "cancelled")
        self.assertIsNone(view.execution.follow_up_started_at)
        self.assertEqual(
            [(item.category, item.status, item.reason) for item in view.execution.follow_up_resolutions],
            [("readiness", "unknown", "interrupted_without_follow_up")],
        )
        self.assertTrue(entry.event_stream.is_closed)
        pool.shutdown()

    def test_eligible_verification_runs_inside_bounded_follow_up_and_closes_atomically(self):
        coordinator = _multi_run_coordinator()
        pool = _replace_pool_with_deferred(coordinator)
        plan = _valid_coordinated_plan()
        run_id = coordinator.create_execution(
            plan=plan, execution_context=ExecutionContext(),
            runtime_context=build_runtime_context({}, {}), timeout_seconds=30,
        )
        entry = coordinator._runs[run_id]
        executor, record, control = entry.executor, entry.execution_record, entry.execution_control
        executor._verification_evaluator = _SuccessfulFollowUpVerifier()

        def interrupted_execution(**kwargs):
            record.record_validation_result(validate_plan(plan))
            record.start(plan)
            stage = control.admit_stage(
                admission_id="stage-invoke", work_id="stage-invoke-work", plan_operation_id="first",
            )
            invocation = control.admit_child_work(
                admission_id="invoke-complete", work_id="invoke-complete-work",
                work_kind="invocation", stage_admission_id=stage.permit.admission_id,
                plan_operation_id="first",
            )
            control.start_work(invocation.permit)
            record.update_operation_result(
                OperationResult("first", "running"),
            )
            record.update_operation_result(
                OperationResult("first", "succeeded"),
            )
            control.complete_admission(invocation.permit)
            control.complete_admission(stage.permit)
            control.request_cancel("cancel-after-dispatch")
            control.acknowledge_cancel("cancel-after-dispatch")
            executor._follow_up_inputs = (plan, entry.execution_context, entry.runtime_context)

        executor.execute = interrupted_execution
        self.assertTrue(coordinator.execute(run_id).accepted)
        pool.callback()
        view = coordinator.get_execution(run_id)

        self.assertEqual(view.lifecycle, "finished")
        self.assertEqual(view.result, "cancelled")
        self.assertEqual(view.execution.status, "cancelled")
        self.assertIsNotNone(view.execution.follow_up_started_at)
        self.assertEqual(view.execution.verification_results[0].status, "verified")
        self.assertEqual(view.execution.follow_up_resolutions, ())
        self.assertTrue(entry.event_stream.is_closed)
        self.assertEqual(view.events[-1].event_type, "control_closed")
        pool.shutdown()

    def test_follow_up_deadline_finalizes_unresolved_readiness_without_success_mapping(self):
        coordinator = _multi_run_coordinator()
        coordinator._follow_up_duration_seconds = 0.02
        pool = _replace_pool_with_deferred(coordinator)
        plan = _valid_coordinated_plan()
        run_id = coordinator.create_execution(
            plan=plan, execution_context=ExecutionContext(),
            runtime_context=build_runtime_context({}, {}), timeout_seconds=30,
        )
        entry = coordinator._runs[run_id]
        executor, record, control = entry.executor, entry.execution_record, entry.execution_control
        executor._verification_evaluator = _SuccessfulFollowUpVerifier()

        def interrupted_execution(**kwargs):
            record.record_validation_result(validate_plan(plan))
            record.start(plan)
            stage = control.admit_stage(
                admission_id="stage-pending", work_id="stage-pending-work", plan_operation_id="first",
            )
            readiness = control.admit_child_work(
                admission_id="condition-pending", work_id="condition-pending-work",
                work_kind="condition_evaluation", stage_admission_id=stage.permit.admission_id,
                plan_operation_id="first",
            )
            invocation = control.admit_child_work(
                admission_id="invoke-terminal", work_id="invoke-terminal-work",
                work_kind="invocation", stage_admission_id=stage.permit.admission_id,
                plan_operation_id="first",
            )
            control.start_work(readiness.permit)
            control.start_work(invocation.permit)
            record.update_operation_result(OperationResult("first", "running"))
            record.update_operation_result(OperationResult("first", "succeeded"))
            control.complete_admission(invocation.permit)
            control.request_cancel("cancel-deadline")
            control.acknowledge_cancel("cancel-deadline")
            executor._follow_up_inputs = (plan, entry.execution_context, entry.runtime_context)

        executor.execute = interrupted_execution
        self.assertTrue(coordinator.execute(run_id).accepted)
        pool.callback()
        view = coordinator.get_execution(run_id)

        self.assertEqual(view.lifecycle, "finished")
        self.assertEqual(view.result, "cancelled")
        self.assertEqual(view.execution.status, "cancelled")
        self.assertEqual(view.execution.verification_results[0].status, "verified")
        self.assertEqual(
            [(item.category, item.status, item.reason) for item in view.execution.follow_up_resolutions],
            [("readiness", "unknown", "follow_up_deadline_expired")],
        )
        self.assertTrue(entry.event_stream.is_closed)
        pool.shutdown()

    def test_worker_submission_failure_is_retained_as_initialization_failure(self):
        coordinator = _multi_run_coordinator()
        run_id = _create_coordinated_run(coordinator)

        def fail_submit(*args, **kwargs):
            raise RuntimeError("private worker failure")

        coordinator._pool.submit = fail_submit
        result = coordinator.execute(run_id)
        view = coordinator.get_execution(run_id)

        self.assertFalse(result.accepted)
        self.assertEqual(result.reason, "worker_submission_failed")
        self.assertEqual(view.lifecycle, "finished")
        self.assertEqual(view.result, "initialization_failed")
        self.assertEqual(view.failure_code, "worker_initialization_failed")
        coordinator.shutdown()


if __name__ == "__main__":
    unittest.main()
