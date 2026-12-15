"""Tests for operation-scoped authorization evaluation."""

import unittest
from dataclasses import FrozenInstanceError

from coordinator.authorization import (
    AuthorizationContextView,
    AuthorizationEvaluator,
    AuthorizationEffectsView,
    AuthorizationRequest,
    ConsentDecision,
    PolicyDecision,
)
from coordinator.catalog import AuthorizationRequirement, EffectDefinition, Effects
from coordinator.execution_control import ExecutionControlView


class Control:
    def __init__(self):
        self.state = "active"
        self.scope = "plan_execution"

    def view(self):
        return ExecutionControlView(
            run_id="run-1",
            state=self.state,
            interruption_cause=None,
            interruption_sequence=None,
            pending_request_id=None,
            scope=self.scope,
            remaining_time_seconds=10.0,
        )


class Policy:
    def __init__(self, operation=None, requirements=None):
        self.operation = operation or PolicyDecision("permitted", {"rule": "baseline"})
        self.requirements = requirements or {}
        self.operation_calls = 0
        self.requirement_calls = []

    def evaluate_operation_policy(self, request, timeout_seconds):
        self.operation_calls += 1
        if isinstance(self.operation, Exception):
            raise self.operation
        return self.operation

    def evaluate_requirement_policy(self, request, requirement, timeout_seconds):
        self.requirement_calls.append(requirement.requirement_id)
        value = self.requirements.get(
            requirement.requirement_id, PolicyDecision("permitted", {"rule": "requirement"})
        )
        if isinstance(value, Exception):
            raise value
        if callable(value):
            return value(request, requirement, timeout_seconds)
        return value


class Consent:
    def __init__(self, decisions=None):
        self.decisions = decisions or {}
        self.calls = []

    def request_consent(self, request, requirement, timeout_seconds):
        self.calls.append(requirement.requirement_id)
        value = self.decisions.get(requirement.requirement_id, ConsentDecision("approved"))
        if isinstance(value, Exception):
            raise value
        return value


def make_request(control=None, requirements=None):
    control = control or Control()
    requirements = requirements if requirements is not None else (
        AuthorizationRequirement("write_file", "Create the requested file.", True),
    )
    return AuthorizationRequest(
        plan_operation_id="operation-1",
        operation_id="create_slide_from_text",
        resolved_parameters={"output_path": "C:/output.pptx"},
        requirements=tuple(requirements),
        effects=AuthorizationEffectsView.from_catalog(
            Effects(resource_changes=[
                EffectDefinition(
                    description="Create output",
                    scope="output file",
                    persistence="persistent",
                    reversibility="deletable",
                )
            ])
        ),
        context=AuthorizationContextView(
            actor={"kind": "user"},
            resources={"output": "C:/output.pptx"},
            application={"name": "PowerPoint"},
            environment={"platform": "windows"},
        ),
        control_view_provider=control,
    )


class AuthorizationEvaluatorTests(unittest.TestCase):
    def test_authorizes_only_after_policy_and_required_consent(self):
        policy = Policy()
        consent = Consent()
        result = AuthorizationEvaluator(policy, consent).evaluate(make_request(), 2.0)

        self.assertEqual(result.status, "authorized")
        self.assertEqual(result.policy_status, "permitted")
        self.assertEqual(result.consent_status, "approved")
        self.assertEqual(result.requirements[0].consent_status, "approved")
        self.assertEqual(consent.calls, ["write_file"])

    def test_policy_prohibition_denies_and_never_requests_consent(self):
        policy = Policy(
            operation=PolicyDecision("prohibited", {"rule": "deny"})
        )
        consent = Consent()
        result = AuthorizationEvaluator(policy, consent).evaluate(make_request(), 2.0)

        self.assertEqual(result.status, "denied")
        self.assertEqual(result.consent_status, "not_requested")
        self.assertEqual(consent.calls, [])

    def test_requirement_prohibition_denies_even_when_baseline_permits(self):
        policy = Policy(requirements={
            "write_file": PolicyDecision("prohibited", {"rule": "deny"})
        })
        consent = Consent()
        result = AuthorizationEvaluator(policy, consent).evaluate(make_request(), 2.0)

        self.assertEqual(result.status, "denied")
        self.assertEqual(result.requirements[0].policy_status, "prohibited")
        self.assertEqual(consent.calls, [])

    def test_unknown_policy_fails_closed_and_does_not_request_consent(self):
        policy = Policy(requirements={
            "write_file": PolicyDecision("unknown", {}, "policy_data_missing")
        })
        consent = Consent()
        result = AuthorizationEvaluator(policy, consent).evaluate(make_request(), 2.0)

        self.assertEqual(result.status, "unknown")
        self.assertEqual(result.consent_status, "not_requested")
        self.assertEqual(result.requirements[0].reason_code, "policy_data_missing")
        self.assertEqual(consent.calls, [])

    def test_all_policy_checks_finish_before_any_consent_request(self):
        requirements = (
            AuthorizationRequirement("first", "First permission.", True),
            AuthorizationRequirement("second", "Second permission.", False),
        )
        policy = Policy(requirements={
            "second": PolicyDecision("prohibited", {"rule": "deny"})
        })
        consent = Consent()
        result = AuthorizationEvaluator(policy, consent).evaluate(
            make_request(requirements=requirements), 2.0
        )

        self.assertEqual(policy.requirement_calls, ["first", "second"])
        self.assertEqual(consent.calls, [])
        self.assertEqual(result.status, "denied")
        self.assertEqual(result.requirements[0].consent_status, "not_requested")

    def test_explicit_consent_denial_denies_authorization(self):
        consent = Consent({"write_file": ConsentDecision("denied", "user_declined")})
        result = AuthorizationEvaluator(Policy(), consent).evaluate(make_request(), 2.0)

        self.assertEqual(result.status, "denied")
        self.assertEqual(result.consent_status, "denied")
        self.assertEqual(result.requirements[0].reason_code, "user_declined")

    def test_missing_consent_provider_is_unknown_not_approval(self):
        result = AuthorizationEvaluator(Policy()).evaluate(make_request(), 2.0)

        self.assertEqual(result.status, "unknown")
        self.assertEqual(result.requirements[0].consent_status, "unknown")
        self.assertEqual(result.reason_code, "authorization_unknown")

    def test_no_requirements_still_requires_baseline_policy_permission(self):
        request = make_request(requirements=())
        result = AuthorizationEvaluator(Policy()).evaluate(request, 2.0)

        self.assertEqual(result.status, "authorized")
        self.assertEqual(result.consent_status, "not_required")
        self.assertEqual(result.requirements, ())

        unknown_policy = Policy(operation=PolicyDecision("unknown", {}))
        result = AuthorizationEvaluator(unknown_policy).evaluate(request, 2.0)
        self.assertEqual(result.status, "unknown")

    def test_policy_errors_are_unknown_and_do_not_leak_exception_text(self):
        policy = Policy(requirements={
            "write_file": RuntimeError("secret-token-123")
        })
        result = AuthorizationEvaluator(policy, Consent()).evaluate(make_request(), 2.0)

        self.assertEqual(result.status, "unknown")
        self.assertEqual(result.requirements[0].reason_code, "requirement_policy_error")
        self.assertNotIn("secret-token-123", repr(result))

    def test_timeout_is_unknown(self):
        policy = Policy(operation=TimeoutError("private detail"))
        result = AuthorizationEvaluator(policy).evaluate(make_request(), 2.0)

        self.assertEqual(result.status, "unknown")
        self.assertEqual(result.policy_status, "unknown")
        self.assertEqual(result.reason_code, "operation_policy_timeout")

    def test_interruption_before_stage_prevents_policy_and_consent_calls(self):
        control = Control()
        control.state = "interrupted"
        control.scope = "post_interruption_follow_up"
        policy = Policy()
        consent = Consent()
        result = AuthorizationEvaluator(policy, consent).evaluate(
            make_request(control), 2.0
        )

        self.assertEqual(result.status, "unknown")
        self.assertEqual(result.policy_status, "unknown")
        self.assertEqual(
            result.requirements[0].reason_code,
            "interrupted_before_requirement_evaluation",
        )
        self.assertEqual(policy.operation_calls, 0)
        self.assertEqual(policy.requirement_calls, [])
        self.assertEqual(consent.calls, [])

    def test_interruption_between_requirement_checks_stops_later_checks(self):
        control = Control()

        def interrupt_after_first(request, requirement, timeout):
            control.state = "interrupted"
            control.scope = "post_interruption_follow_up"
            return PolicyDecision("permitted", {"checked": requirement.requirement_id})

        policy = Policy(requirements={"first": interrupt_after_first})
        request = make_request(
            control,
            (
                AuthorizationRequirement("first", "First permission.", False),
                AuthorizationRequirement("second", "Second permission.", False),
            ),
        )
        result = AuthorizationEvaluator(policy).evaluate(request, 2.0)

        self.assertEqual(policy.requirement_calls, ["first"])
        self.assertEqual(result.requirements[1].policy_status, "unknown")
        self.assertEqual(
            result.requirements[1].reason_code,
            "interrupted_before_requirement_evaluation",
        )

    def test_request_and_result_are_deeply_immutable(self):
        parameters = {"nested": {"value": "original"}}
        request = make_request()
        result = AuthorizationEvaluator(Policy(), Consent()).evaluate(request, 2.0)

        with self.assertRaises(TypeError):
            request.resolved_parameters["new"] = "value"
        with self.assertRaises(FrozenInstanceError):
            result.status = "denied"
        with self.assertRaises(TypeError):
            result.policy_evidence["new"] = "value"

    def test_rejects_non_positive_timeout(self):
        evaluator = AuthorizationEvaluator(Policy())
        for value in (0, -1):
            with self.subTest(value=value), self.assertRaises(ValueError):
                evaluator.evaluate(make_request(), value)


if __name__ == "__main__":
    unittest.main()
