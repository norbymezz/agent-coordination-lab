"""End-to-end tests for sequential Executor orchestration."""

import unittest
from datetime import datetime, timezone

from coordinator.authorization import (
    AuthorizationRequirementResult, AuthorizationResult,
)
from coordinator.conditions import ConditionEvaluation
from coordinator.event_stream import EventContract, EventStream
from coordinator.execution_context import ExecutionContext
from coordinator.execution_control import ExecutionControl
from coordinator.execution_record import ExecutionRecord
from coordinator.executor import Executor
from coordinator.implementations.registry import ImplementationDefinition, Registry
from coordinator.invocation import InvocationResponse
from coordinator.plan import Plan, PlanOperation
from coordinator.runtime_context import build_runtime_context
from coordinator.verification import (
    VerificationEvaluator, VerificationEvidence, VerificationObservation,
    VerificationResult,
)
from coordinator.availability import ProbeResult


BASE_TIME = datetime(2026, 1, 1, tzinfo=timezone.utc)

_RECORD_EVENTS = (
    "record_created", "plan_validation_completed", "execution_started",
    "authorization_result_recorded", "precondition_result_recorded",
    "availability_result_recorded", "operation_result_updated",
    "verification_result_recorded", "follow_up_started", "execution_closed",
)
_CONTROL_EVENTS = (
    "cancellation_requested", "interruption_acknowledged",
    "plan_stage_admitted", "child_work_admitted", "work_started",
    "work_admission_completed", "follow_up_scope_started",
    "follow_up_verification_admitted", "work_admission_superseded",
    "control_closed", "timeout_occurred",
)


class _Authorization:
    def evaluate(self, request, timeout_seconds, *, work_runner=None):
        requirements = tuple(
            AuthorizationRequirementResult(
                requirement_id=item.requirement_id,
                policy_status="permitted",
                consent_status="approved" if item.consent_required else "not_required",
                evidence={},
            )
            for item in request.requirements
        )
        return AuthorizationResult(
            plan_operation_id=request.plan_operation_id,
            operation_id=request.operation_id,
            status="authorized",
            policy_status="permitted",
            policy_evidence={},
            consent_status="approved" if requirements else "not_required",
            requirements=requirements,
        )


class _Conditions:
    def evaluate(self, request, timeout_seconds, *, work_runner=None):
        return ConditionEvaluation(
            plan_operation_id=request.plan_operation_id,
            operation_id=request.operation_id,
            condition_id=request.condition.condition_id,
            status="satisfied",
            evidence={"checked": True},
        )


class _Verification:
    def evaluate(self, request, timeout_seconds, *, work_runner=None):
        return VerificationResult(
            plan_operation_id=request.plan_operation_id,
            status="verified",
            evidence=("independent-check:passed",),
        )


class _FailingVerification:
    def evaluate(self, request, timeout_seconds, *, work_runner=None):
        return VerificationResult(
            plan_operation_id=request.plan_operation_id,
            status="failed",
            evidence=("independent-check:failed",),
        )


class _FollowUpProvider:
    def __init__(self, control_holder):
        self.control_holder = control_holder
        self.calls = []
        self.requests = []

    def verify(self, request, timeout_seconds):
        active = [
            item for item in self.control_holder["control"].admissions.values()
            if item.follow_up and item.plan_operation_id == request.plan_operation_id
        ]
        if len(active) != 1 or active[0].status != "started":
            raise AssertionError("Provider must run only after Follow-up admission starts.")
        self.calls.append(request.plan_operation_id)
        self.requests.append(request)
        return VerificationEvidence(tuple(
            VerificationObservation(
                criterion_id=item.criterion_id,
                status="satisfied",
                evidence_refs=(f"evidence:{item.criterion_id}",),
            )
            for item in request.verification.criteria
        ))


def _components(plan, invoker, verification=None, verification_provider=None):
    contracts = [
        EventContract(name, 1, frozenset({"execution_record"}), lambda data: True)
        for name in _RECORD_EVENTS
    ] + [
        EventContract(name, 1, frozenset({"execution_control"}), lambda data: True)
        for name in _CONTROL_EVENTS
    ]
    stream = EventStream(run_id="run-sequential", contracts=contracts)
    record = ExecutionRecord(
        run_id="run-sequential", plan_id=plan.plan_id,
        event_stream=stream, emitter=stream.register_emitter("execution_record"),
        created_at=BASE_TIME,
    )
    control = ExecutionControl(
        run_id="run-sequential", event_stream=stream,
        emitter=stream.register_emitter("execution_control"),
        clock=lambda: BASE_TIME,
    )
    registry = Registry([
        ImplementationDefinition(
            "fixed_http_agent_workflow", 1, invoker,
            availability_probe=lambda view, timeout: ProbeResult("available"),
        )
    ])
    executor = Executor(
        execution_record=record, execution_control=control, event_stream=stream,
        authorization_evaluator=_Authorization(),
        condition_evaluator=_Conditions(),
        verification_evaluator=(
            VerificationEvaluator(verification_provider)
            if verification_provider is not None else verification or _Verification()
        ),
        registry=registry,
        clock=lambda: BASE_TIME,
    )
    return executor, record, control, stream


class SequentialExecutorTests(unittest.TestCase):
    def test_executes_in_plan_order_and_verifies_failed_invocation_before_progression(self):
        calls = []

        def invoker(request, timeout):
            calls.append(request.plan_operation_id)
            if request.plan_operation_id == "first":
                return InvocationResponse(
                    "failed", error={"code": "reported_failure"},
                    evidence=("partial-effect-observed",),
                )
            return InvocationResponse(
                "succeeded", data={
                    "output_path": "second.pptx",
                    "output_size_bytes": 128,
                },
                evidence=("artifact-created",),
            )

        plan = Plan(
            plan_id="plan-sequential",
            operations=[
                PlanOperation(
                    "first", "create_slide_from_text",
                    {"content": {"title": "First", "summary": "Summary", "key_points": []}, "output_path": "first.pptx"},
                ),
                PlanOperation(
                    "second", "create_slide_from_text",
                    {"content": {"title": "Second", "summary": "Summary", "key_points": []}, "output_path": "second.pptx"},
                ),
            ],
        )
        executor, record, control, stream = _components(plan, invoker)

        result = executor.execute(
            plan=plan,
            execution_context=ExecutionContext(),
            runtime_context=build_runtime_context({}, {}),
            timeout_seconds=30,
        )

        self.assertEqual(result.status, "success")
        self.assertEqual(calls, ["first", "second"])
        self.assertEqual(
            [item.execution_status for item in result.operation_results],
            ["failed", "succeeded"],
        )
        self.assertEqual(
            [item.status for item in result.verification_results],
            ["verified", "verified"],
        )
        self.assertEqual(control.state, "closed")
        self.assertFalse(stream.snapshot().closed)

    def test_resolves_prior_verified_operation_result_before_next_invocation(self):
        calls = []

        def invoker(request, timeout):
            calls.append(dict(request.parameters))
            if request.operation_id == "extract_slide_content":
                return InvocationResponse(
                    "succeeded",
                    data={
                        "content": {"title": "Extracted", "summary": "Text", "key_points": ["Point"]},
                        "input_path": "source.txt",
                    },
                )
            output_path = request.parameters["output_path"]
            return InvocationResponse(
                "succeeded",
                data={"output_path": output_path, "output_size_bytes": 128},
                evidence=("artifact-created",),
            )

        plan = Plan(
            plan_id="plan-sequential",
            operations=[
                PlanOperation(
                    "first", "extract_slide_content",
                    {"input_path": "source.txt"},
                ),
                PlanOperation(
                    "second", "create_slide_from_text",
                    {
                        "content": {"$ref": "first.content"},
                        "output_path": "second.pptx",
                    },
                ),
            ],
        )
        executor, _, _, _ = _components(plan, invoker)

        result = executor.execute(
            plan=plan,
            execution_context=ExecutionContext(),
            runtime_context=build_runtime_context({}, {}),
            timeout_seconds=30,
        )

        self.assertEqual(result.status, "success")
        self.assertEqual(calls[1]["content"]["title"], "Extracted")

    def test_failed_operation_result_is_not_published_for_references(self):
        calls = []

        def invoker(request, timeout):
            calls.append(request.plan_operation_id)
            if request.plan_operation_id == "first":
                return InvocationResponse("failed", error={"code": "failed"})
            return InvocationResponse(
                "succeeded",
                data={"output_path": "second.pptx", "output_size_bytes": 64},
            )

        plan = Plan(
            plan_id="plan-sequential",
            operations=[
                PlanOperation(
                    "first", "create_slide_from_text",
                    {"input_path": "source.txt", "output_path": "first.pptx"},
                ),
                PlanOperation(
                    "second", "create_slide_from_text",
                    {
                        "input_path": {"$ref": "first.output_path"},
                        "output_path": "second.pptx",
                    },
                ),
            ],
        )
        executor, _, _, _ = _components(plan, invoker)

        result = executor.execute(
            plan=plan,
            execution_context=ExecutionContext(),
            runtime_context=build_runtime_context({}, {}),
            timeout_seconds=30,
        )

        self.assertEqual(result.status, "execution_failed")
        self.assertEqual(calls, ["first"])

    def test_interrupted_invocation_leaves_verification_for_coordinator_follow_up(self):
        control_holder = {}
        plan = Plan(
            plan_id="plan-sequential",
            operations=[
                PlanOperation(
                    "first", "create_slide_from_text",
                    {"content": {"title": "First", "summary": "Summary", "key_points": []}, "output_path": "first.pptx"},
                )
            ],
        )

        def invoker(request, timeout):
            control_holder["control"].request_cancel("cancel-during-invocation")
            return InvocationResponse("succeeded")

        executor, record, control, _ = _components(plan, invoker)
        control_holder["control"] = control

        result = executor.execute(
            plan=plan,
            execution_context=ExecutionContext(),
            runtime_context=build_runtime_context({}, {}),
            timeout_seconds=30,
        )

        self.assertEqual(result.status, "running")
        self.assertEqual(control.state, "interrupted")
        self.assertEqual(result.operation_results[0].execution_status, "succeeded")
        self.assertEqual(result.verification_results, ())

        follow_up = executor.begin_follow_up(
            started_at=BASE_TIME.replace(second=10),
            deadline=BASE_TIME.replace(second=40),
        )

        self.assertTrue(follow_up.committed)
        self.assertEqual(record.status, "running")
        self.assertIsNotNone(record.follow_up_deadline)
        self.assertEqual(control.view().scope, "post_interruption_follow_up")

    def test_follow_up_verifies_original_dispatched_operation_without_redispatch(self):
        control_holder = {}
        invocations = []

        plan = Plan(
            plan_id="plan-sequential",
            operations=[
                PlanOperation(
                    "first", "create_slide_from_text",
                    {"content": {"title": "First", "summary": "Summary", "key_points": []}, "output_path": "first.pptx"},
                )
            ],
        )

        def invoker(request, timeout):
            invocations.append(request.plan_operation_id)
            control_holder["control"].request_cancel("cancel-during-invocation")
            return InvocationResponse("succeeded", evidence=("artifact-created",))

        # Construct the run first so the provider can assert the effective
        # Follow-up admission state at the exact provider-call boundary.
        provider = _FollowUpProvider(control_holder)
        executor, record, control, _ = _components(
            plan, invoker, verification_provider=provider,
        )
        control_holder["control"] = control

        result = executor.execute(
            plan=plan,
            execution_context=ExecutionContext(
                observations={"source": "original-observation"},
                evidence_sources={"artifact": "original-source"},
            ),
            runtime_context=build_runtime_context({}, {}),
            timeout_seconds=30,
        )
        self.assertEqual(result.status, "running")
        self.assertEqual(result.verification_results, ())

        started_at = BASE_TIME.replace(second=10)
        deadline = BASE_TIME.replace(second=40)
        self.assertTrue(executor.begin_follow_up(
            started_at=started_at, deadline=deadline,
        ).committed)

        pending = executor.process_follow_up_verifications()

        self.assertTrue(pending.is_empty)
        self.assertEqual(invocations, ["first"])
        self.assertEqual(provider.calls, ["first"])
        self.assertEqual(
            provider.requests[0].context.observations,
            {"source": "original-observation"},
        )
        self.assertEqual(
            provider.requests[0].context.evidence_sources,
            {"artifact": "original-source"},
        )
        self.assertEqual(len(record.verification_results), 1)
        self.assertEqual(record.verification_results[0].status, "verified")
        follow_up_admissions = [
            item for item in control.admissions.values() if item.follow_up
        ]
        self.assertEqual(len(follow_up_admissions), 1)
        self.assertEqual(follow_up_admissions[0].status, "completed")
        self.assertEqual(control.state, "interrupted")
        self.assertIsNone(record.finished_at)

    def test_failed_verification_stops_later_operations(self):
        calls = []
        plan = Plan(
            plan_id="plan-sequential",
            operations=[
                PlanOperation(
                    "first", "create_slide_from_text",
                    {"content": {"title": "First", "summary": "Summary", "key_points": []}, "output_path": "first.pptx"},
                ),
                PlanOperation(
                    "second", "create_slide_from_text",
                    {"content": {"title": "Second", "summary": "Summary", "key_points": []}, "output_path": "second.pptx"},
                ),
            ],
        )
        executor, _, _, _ = _components(
            plan,
            lambda request, timeout: calls.append(request.plan_operation_id)
            or InvocationResponse("succeeded"),
            verification=_FailingVerification(),
        )

        result = executor.execute(
            plan=plan,
            execution_context=ExecutionContext(),
            runtime_context=build_runtime_context({}, {}),
            timeout_seconds=30,
        )

        self.assertEqual(result.status, "verification_failed")
        self.assertEqual(calls, ["first"])
        self.assertEqual(
            [item.execution_status for item in result.operation_results],
            ["succeeded", "not_started"],
        )
        self.assertEqual(
            [item.status for item in result.verification_results],
            ["failed"],
        )

    def test_validation_failure_closes_record_and_control_in_one_commit(self):
        plan = Plan(plan_id="plan-sequential", operations=[])
        executor, record, control, stream = _components(
            plan, lambda *_: InvocationResponse("succeeded")
        )

        result = executor.execute(
            plan=plan,
            execution_context=ExecutionContext(),
            runtime_context=build_runtime_context({}, {}),
            timeout_seconds=30,
        )

        self.assertEqual(result.status, "validation_failed")
        self.assertEqual(control.state, "closed")
        self.assertEqual(
            [event.event_type for event in stream.snapshot().events[-3:]],
            [
                "plan_validation_completed",
                "execution_closed",
                "control_closed",
            ],
        )
        self.assertEqual(result.operation_results, ())

    def test_environment_mismatch_is_rejected_before_record_mutation(self):
        plan = Plan(
            plan_id="plan-sequential",
            operations=[
                PlanOperation(
                    "first", "create_slide_from_text",
                    {"content": {"title": "First", "summary": "Summary", "key_points": []}, "output_path": "first.pptx"},
                )
            ],
        )
        executor, record, _, _ = _components(plan, lambda *_: InvocationResponse("succeeded"))

        with self.assertRaisesRegex(ValueError, "must match"):
            executor.execute(
                plan=plan,
                execution_context=ExecutionContext(environment={"os": "windows"}),
                runtime_context=build_runtime_context({"os": "linux"}, {}),
                timeout_seconds=30,
            )

        self.assertEqual(record.status, "pending")
        self.assertEqual(len(record.events), 1)


if __name__ == "__main__":
    unittest.main()
