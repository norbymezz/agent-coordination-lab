"""Tests for the independent verification evaluator."""

import unittest

from coordinator.catalog import VerificationCriterion, VerificationDefinition
from coordinator.execution_control import ExecutionControlView
from coordinator.execution_record import OperationResult
from coordinator.verification import (
    VerificationContextView, VerificationEffectsView, VerificationEvidence,
    VerificationEvaluator, VerificationObservation, VerificationRequest,
)

CRITERIA = VerificationDefinition(
    criteria=(
        VerificationCriterion("file_exists", "The output file exists."),
        VerificationCriterion("content_matches", "The output content matches."),
    ),
    evidence=("artifact",),
    scope="output artifact",
)


class Control:
    def __init__(self, state="active", scope="plan_execution", remaining=5.0):
        self.state, self.scope, self.remaining = state, scope, remaining

    def view(self):
        return ExecutionControlView(
            run_id="run-1", state=self.state, interruption_cause=None,
            interruption_sequence=None, pending_request_id=None, scope=self.scope,
            remaining_time_seconds=self.remaining,
        )


class Provider:
    def __init__(self, evidence=None, error=None):
        self.evidence, self.error, self.calls = evidence, error, []

    def verify(self, request, timeout_seconds):
        self.calls.append((request, timeout_seconds))
        if self.error:
            raise self.error
        return self.evidence


def make_request(control=None, execution_status="succeeded"):
    return VerificationRequest(
        plan_operation_id="plan-op-1",
        operation_id="create_slide_from_text",
        resolved_parameters={"output_path": "C:/output.pptx"},
        verification=CRITERIA,
        effects=VerificationEffectsView(),
        operation_result=OperationResult(
            plan_operation_id="plan-op-1", execution_status=execution_status,
            data={"output_path": "C:/output.pptx"},
        ),
        context=VerificationContextView(
            observations={"file": {"exists": True}},
            evidence_sources={"artifact": "output.pptx"},
        ),
        control_view_provider=control or Control(),
    )


def complete_evidence():
    return VerificationEvidence((
        VerificationObservation("file_exists", "satisfied", ("artifact.file_exists",)),
        VerificationObservation("content_matches", "satisfied", ("artifact.content_matches",)),
    ))


class VerificationEvaluatorTests(unittest.TestCase):
    def test_all_satisfied_yields_verified(self):
        result = VerificationEvaluator(Provider(complete_evidence())).evaluate(make_request(), 2.0)
        self.assertEqual(result.status, "verified")
        self.assertEqual(len(result.evidence), 2)

    def test_conclusive_failure_yields_failed_even_with_unknown_criterion(self):
        evidence = VerificationEvidence((
            VerificationObservation("file_exists", "not_satisfied", ("artifact.file_exists",)),
            VerificationObservation("content_matches", "unknown", (), "observation_unavailable"),
        ))
        result = VerificationEvaluator(Provider(evidence)).evaluate(make_request(), 2.0)
        self.assertEqual(result.status, "failed")

    def test_unknown_yields_not_verifiable(self):
        evidence = VerificationEvidence((
            VerificationObservation("file_exists", "satisfied", ("artifact.file_exists",)),
            VerificationObservation("content_matches", "unknown", (), "observation_unavailable"),
        ))
        result = VerificationEvaluator(Provider(evidence)).evaluate(make_request(), 2.0)
        self.assertEqual(result.status, "not_verifiable")

    def test_conclusive_failure_wins_over_missing_other_criterion(self):
        evidence = VerificationEvidence((
            VerificationObservation("file_exists", "not_satisfied", ("artifact.file_exists",)),
        ))
        result = VerificationEvaluator(Provider(evidence)).evaluate(make_request(), 2.0)
        self.assertEqual(result.status, "failed")

    def test_missing_criterion_yields_not_verifiable(self):
        evidence = VerificationEvidence((
            VerificationObservation("file_exists", "satisfied", ("artifact.file_exists",)),
        ))
        result = VerificationEvaluator(Provider(evidence)).evaluate(make_request(), 2.0)
        self.assertEqual(result.status, "not_verifiable")
        self.assertIn("verification_evidence_incomplete", result.errors)

    def test_unexpected_criterion_invalidates_response(self):
        evidence = VerificationEvidence((
            VerificationObservation("file_exists", "satisfied", ("artifact.file_exists",)),
            VerificationObservation("unexpected", "satisfied", ("artifact.unexpected",)),
        ))
        result = VerificationEvaluator(Provider(evidence)).evaluate(make_request(), 2.0)
        self.assertEqual(result.status, "not_verifiable")
        self.assertIn("verification_evidence_unexpected_criterion", result.errors)

    def test_provider_timeout_yields_not_verifiable(self):
        result = VerificationEvaluator(Provider(error=TimeoutError())).evaluate(make_request(), 2.0)
        self.assertEqual(result.errors, ("verification_provider_timeout",))

    def test_provider_exception_is_sanitized(self):
        result = VerificationEvaluator(Provider(error=RuntimeError("secret path"))).evaluate(make_request(), 2.0)
        self.assertEqual(result.errors, ("verification_provider_error",))
        self.assertNotIn("secret path", repr(result))

    def test_follow_up_scope_is_allowed_when_interrupted(self):
        control = Control("interrupted", "post_interruption_follow_up")
        result = VerificationEvaluator(Provider(complete_evidence())).evaluate(make_request(control), 2.0)
        self.assertEqual(result.status, "verified")

    def test_closed_scope_rejects_verification(self):
        control = Control("closed", "closed")
        provider = Provider(complete_evidence())
        result = VerificationEvaluator(provider).evaluate(make_request(control), 2.0)
        self.assertEqual(result.errors, ("verification_scope_closed",))
        self.assertEqual(provider.calls, [])

    def test_interrupted_scope_rejects_new_verification(self):
        control = Control("interrupted", "interrupted")
        provider = Provider(complete_evidence())
        result = VerificationEvaluator(provider).evaluate(make_request(control), 2.0)
        self.assertEqual(result.status, "not_verifiable")
        self.assertEqual(provider.calls, [])

    def test_provider_budget_is_clamped_to_control_remaining_time(self):
        provider = Provider(complete_evidence())
        VerificationEvaluator(provider).evaluate(make_request(Control(remaining=0.25)), 2.0)
        self.assertEqual(provider.calls[0][1], 0.25)

    def test_zero_control_budget_prevents_provider_call(self):
        provider = Provider(complete_evidence())
        result = VerificationEvaluator(provider).evaluate(make_request(Control(remaining=0.0)), 2.0)
        self.assertEqual(result.status, "not_verifiable")
        self.assertEqual(provider.calls, [])

    def test_running_or_blocked_operation_cannot_be_verified(self):
        for status in ("running", "blocked", "not_started"):
            with self.subTest(status=status):
                with self.assertRaisesRegex(ValueError, "terminal dispatched"):
                    make_request(execution_status=status)

    def test_context_is_deeply_immutable_and_defensively_copied(self):
        source = {"nested": {"value": 1}}
        request = VerificationRequest(
            "plan-op-1", "create_slide_from_text", {}, CRITERIA,
            VerificationEffectsView(), OperationResult("plan-op-1", "succeeded"),
            VerificationContextView(source, {}), Control(),
        )
        source["nested"]["value"] = 2
        self.assertEqual(request.context.observations["nested"]["value"], 1)
        with self.assertRaises(TypeError):
            request.context.observations["nested"]["value"] = 3

    def test_duplicate_criterion_ids_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "unique"):
            VerificationDefinition(
                (VerificationCriterion("same", "First"), VerificationCriterion("same", "Second")),
                (), "scope",
            )

    def test_unknown_observation_requires_reason_code(self):
        with self.assertRaisesRegex(ValueError, "reason_code"):
            VerificationObservation("file_exists", "unknown")

    def test_duplicate_provider_observations_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "unique"):
            VerificationEvidence((
                VerificationObservation("file_exists", "satisfied", ("artifact.one",)),
                VerificationObservation("file_exists", "satisfied", ("artifact.two",)),
            ))


    def test_verification_accepts_structural_follow_up_runner(self):
        class Runner:
            def __init__(self):
                self.calls = []

            def run(self, work_kind, work_id, callback):
                self.calls.append((work_kind, work_id))
                return callback()

        runner = Runner()
        provider = Provider(complete_evidence())
        result = VerificationEvaluator(provider).evaluate(
            make_request(Control("interrupted", "post_interruption_follow_up")),
            2.0,
            work_runner=runner,
        )
        self.assertEqual(result.status, "verified")
        self.assertEqual(runner.calls, [
            ("verification", "plan-op-1:verification:create_slide_from_text"),
        ])

    def test_invalid_verification_runner_fails_closed(self):
        provider = Provider(complete_evidence())
        result = VerificationEvaluator(provider).evaluate(
            make_request(), 2.0, work_runner=object(),
        )
        self.assertEqual(result.status, "not_verifiable")
        self.assertEqual(result.errors, ("verification_work_runner_invalid",))
        self.assertEqual(provider.calls, [])


if __name__ == "__main__":
    unittest.main()
