
import threading
import time
import unittest

from coordinator.authorization import (
    AuthorizationContextView,
    AuthorizationEffectsView,
    AuthorizationRequest,
    ConsentDecision,
)
from coordinator.catalog import (
    AuthorizationRequirement,
    EffectDefinition,
)
from coordinator.consent import ConsentBroker
from coordinator.execution_control import ExecutionControlView
from coordinator.remote_consent import RemoteConsentProvider


class FakeControlViewProvider:
    def __init__(self, view):
        self.current_view = view
        self.calls = 0
        self.error = None

    def view(self):
        self.calls += 1
        if self.error is not None:
            raise self.error
        return self.current_view


class ChangingControlViewProvider(FakeControlViewProvider):
    def view(self):
        self.calls += 1
        if self.calls == 1:
            return make_view(run_id="run-1")
        return make_view(run_id="another-run")


class InterruptAfterResponseBroker(ConsentBroker):
    """Interrupts execution immediately after accepting a response."""

    def __init__(self, control_provider):
        super().__init__()
        self.control_provider = control_provider

    def respond(self, *, owner_session_id, consent_request_id, decision):
        result = super().respond(
            owner_session_id=owner_session_id,
            consent_request_id=consent_request_id,
            decision=decision,
        )
        self.control_provider.current_view = make_view(
            state="interrupted",
            scope="interrupted",
        )
        return result


def make_view(
    run_id="run-1",
    state="active",
    scope="plan_execution",
):
    return ExecutionControlView(
        run_id=run_id,
        state=state,
        interruption_cause=None,
        interruption_sequence=None,
        pending_request_id=None,
        scope=scope,
        remaining_time_seconds=None,
    )


def make_request(control_provider=None):
    if control_provider is None:
        control_provider = FakeControlViewProvider(make_view())

    effect = EffectDefinition(
        description="Create a PowerPoint file",
        scope="external",
        persistence="persistent",
        reversibility="partially_reversible",
    )

    requirement = AuthorizationRequirement(
        requirement_id="file_creation",
        description="Permission to create a presentation",
        consent_required=True,
    )

    request = AuthorizationRequest(
        plan_operation_id="plan-op-1",
        operation_id="create_presentation",
        resolved_parameters={},
        requirements=(requirement,),
        effects=AuthorizationEffectsView(
            external_effects=(effect,),
        ),
        context=AuthorizationContextView(
            actor={},
            resources={},
            application={},
            environment={},
        ),
        control_view_provider=control_provider,
    )

    return request, requirement, control_provider


class RemoteConsentProviderTests(unittest.TestCase):
    def setUp(self):
        self.broker = ConsentBroker()
        self.provider = RemoteConsentProvider(
            broker=self.broker,
            owner_session_resolver=lambda run_id: "session-1",
            poll_interval_seconds=0.01,
        )

    def start_request(self, provider, request, requirement, timeout=1.0):
        result = {}

        thread = threading.Thread(
            target=lambda: result.setdefault(
                "decision",
                provider.request_consent(request, requirement, timeout),
            )
        )
        thread.start()
        return thread, result

    def wait_for_prompt(self):
        deadline = time.monotonic() + 1.0
        while time.monotonic() < deadline:
            prompts = self.broker.get_pending("session-1")
            if prompts:
                return prompts[0]
            time.sleep(0.005)
        self.fail("Consent prompt was not registered.")

    def test_owner_receives_prompt_and_can_approve(self):
        request, requirement, _ = make_request()
        thread, result = self.start_request(
            self.provider, request, requirement
        )

        prompt = self.wait_for_prompt()

        self.assertEqual(prompt.run_id, "run-1")
        self.assertEqual(prompt.operation_id, "create_presentation")
        self.assertEqual(prompt.requirement_id, "file_creation")
        self.assertEqual(len(prompt.effects), 1)

        self.broker.respond(
            owner_session_id="session-1",
            consent_request_id=prompt.consent_request_id,
            decision="approved",
        )

        thread.join(timeout=1.0)
        self.assertFalse(thread.is_alive())
        self.assertEqual(result["decision"], ConsentDecision("approved"))

    def test_owner_can_deny(self):
        request, requirement, _ = make_request()
        thread, result = self.start_request(
            self.provider, request, requirement
        )

        prompt = self.wait_for_prompt()
        self.broker.respond(
            owner_session_id="session-1",
            consent_request_id=prompt.consent_request_id,
            decision="denied",
        )

        thread.join(timeout=1.0)
        self.assertFalse(thread.is_alive())
        self.assertEqual(result["decision"], ConsentDecision("denied"))

    def test_interruption_makes_pending_request_unavailable(self):
        request, requirement, control = make_request()
        thread, result = self.start_request(
            self.provider, request, requirement
        )

        prompt = self.wait_for_prompt()
        control.current_view = make_view(
            state="interrupted",
            scope="interrupted",
        )

        thread.join(timeout=1.0)
        self.assertFalse(thread.is_alive())
        self.assertEqual(
            result["decision"],
            ConsentDecision("unknown", "execution_control_blocked"),
        )
        self.assertEqual(
            self.broker.get_status(prompt.consent_request_id),
            "unavailable",
        )

    def test_closed_execution_blocks_consent(self):
        request, requirement, control = make_request()
        control.current_view = make_view(
            state="closed",
            scope="closed",
        )

        decision = self.provider.request_consent(
            request, requirement, 1.0
        )

        self.assertEqual(
            decision,
            ConsentDecision("unknown", "execution_control_blocked"),
        )
        self.assertEqual(self.broker.get_pending("session-1"), ())

    def test_control_view_mismatch_blocks_consent(self):
        control = ChangingControlViewProvider(make_view())
        request, requirement, _ = make_request(control)

        decision = self.provider.request_consent(
            request, requirement, 1.0
        )

        self.assertEqual(
            decision,
            ConsentDecision("unknown", "control_view_mismatch"),
        )
        self.assertEqual(self.broker.get_pending("session-1"), ())

    def test_control_view_error_returns_unknown(self):
        request, requirement, control = make_request()
        control.error = RuntimeError("control unavailable")

        decision = self.provider.request_consent(
            request, requirement, 1.0
        )

        self.assertEqual(
            decision,
            ConsentDecision("unknown", "control_view_unavailable"),
        )

    def test_owner_resolution_error_returns_unknown(self):
        provider = RemoteConsentProvider(
            broker=self.broker,
            owner_session_resolver=lambda run_id: (
                (_ for _ in ()).throw(RuntimeError("unavailable"))
            ),
        )
        request, requirement, _ = make_request()

        decision = provider.request_consent(
            request, requirement, 1.0
        )

        self.assertEqual(
            decision,
            ConsentDecision("unknown", "consent_owner_unavailable"),
        )

    def test_timeout_returns_unknown(self):
        request, requirement, _ = make_request()

        decision = self.provider.request_consent(
            request, requirement, 0.05
        )

        self.assertEqual(
            decision,
            ConsentDecision("unknown", "consent_timeout"),
        )

    def test_control_is_rechecked_after_approval(self):
        control = FakeControlViewProvider(make_view())
        request, requirement, _ = make_request(control)

        self.broker = InterruptAfterResponseBroker(control)
        self.provider = RemoteConsentProvider(
            broker=self.broker,
            owner_session_resolver=lambda run_id: "session-1",
            poll_interval_seconds=0.01,
        )

        thread, result = self.start_request(
            self.provider, request, requirement
        )

        prompt = self.wait_for_prompt()

        self.broker.respond(
            owner_session_id="session-1",
            consent_request_id=prompt.consent_request_id,
            decision="approved",
        )

        thread.join(timeout=1.0)
        self.assertFalse(thread.is_alive())
        self.assertEqual(
            result["decision"],
            ConsentDecision("unknown", "execution_control_blocked"),
        )


if __name__ == "__main__":
    unittest.main()
