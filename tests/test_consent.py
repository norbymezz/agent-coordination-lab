"""Tests for the in-memory remote consent broker."""

import threading
import time
import unittest
from dataclasses import FrozenInstanceError

from coordinator.authorization import ConsentDecision
from coordinator.consent import (
    ConsentBroker,
    ConsentEffectView,
    ConsentRequestNotFoundError,
    ConsentRequestNotPending,
)


def open_request(broker, session="session-1", timeout=2.0):
    return broker.open_request(
        owner_session_id=session,
        run_id="run-1",
        plan_operation_id="plan-op-1",
        operation_id="create_slide_from_text",
        requirement_id="write_file",
        requirement_description="Create the requested output file.",
        effects=(
            ConsentEffectView(
                description="Create a PowerPoint file.",
                scope="Output file",
                persistence="Persistent",
                reversibility="Can be deleted",
            ),
        ),
        timeout_seconds=timeout,
    )


class ConsentBrokerTests(unittest.TestCase):
    def setUp(self):
        self.broker = ConsentBroker()

    def test_opens_and_lists_pending_request_for_owner(self):
        prompt = open_request(self.broker)

        self.assertEqual(
            self.broker.get_pending("session-1"),
            (prompt,),
        )
        self.assertEqual(self.broker.get_pending("session-2"), ())

    def test_prompt_is_immutable_and_contains_only_allowlisted_fields(self):
        prompt = open_request(self.broker)

        with self.assertRaises(FrozenInstanceError):
            prompt.operation_id = "other"

        self.assertFalse(hasattr(prompt, "resolved_parameters"))
        self.assertFalse(hasattr(prompt, "context"))
        self.assertFalse(hasattr(prompt, "owner_session_id"))

    def test_accepts_owner_approval(self):
        prompt = open_request(self.broker)

        status = self.broker.respond(
            owner_session_id="session-1",
            consent_request_id=prompt.consent_request_id,
            decision="approved",
        )

        self.assertEqual(status, "approved")
        self.assertEqual(
            self.broker.wait_for_decision(prompt.consent_request_id, 1),
            ConsentDecision("approved"),
        )

    def test_accepts_owner_denial(self):
        prompt = open_request(self.broker)
        self.broker.respond(
            owner_session_id="session-1",
            consent_request_id=prompt.consent_request_id,
            decision="denied",
        )

        self.assertEqual(
            self.broker.wait_for_decision(prompt.consent_request_id, 1),
            ConsentDecision("denied"),
        )

    def test_rejects_response_from_another_session(self):
        prompt = open_request(self.broker)

        with self.assertRaises(PermissionError):
            self.broker.respond(
                owner_session_id="session-2",
                consent_request_id=prompt.consent_request_id,
                decision="approved",
            )

        self.assertEqual(
            self.broker.get_status(prompt.consent_request_id),
            "pending",
        )

    def test_rejects_duplicate_response(self):
        prompt = open_request(self.broker)
        self.broker.respond(
            owner_session_id="session-1",
            consent_request_id=prompt.consent_request_id,
            decision="approved",
        )

        with self.assertRaises(ConsentRequestNotPending):
            self.broker.respond(
                owner_session_id="session-1",
                consent_request_id=prompt.consent_request_id,
                decision="denied",
            )

    def test_expires_request_and_rejects_late_response(self):
        prompt = open_request(self.broker, timeout=0.05)
        time.sleep(0.08)

        self.assertEqual(
            self.broker.get_status(prompt.consent_request_id),
            "expired",
        )
        with self.assertRaises(ConsentRequestNotPending):
            self.broker.respond(
                owner_session_id="session-1",
                consent_request_id=prompt.consent_request_id,
                decision="approved",
            )

    def test_wait_returns_unknown_when_request_expires(self):
        prompt = open_request(self.broker, timeout=0.05)

        result = self.broker.wait_for_decision(
            prompt.consent_request_id, 1
        )

        self.assertEqual(
            result,
            ConsentDecision("unknown", "consent_timeout"),
        )

    def test_unavailable_request_returns_unknown(self):
        prompt = open_request(self.broker)
        self.broker.mark_unavailable(prompt.consent_request_id)

        self.assertEqual(
            self.broker.wait_for_decision(prompt.consent_request_id, 1),
            ConsentDecision("unknown", "consent_unavailable"),
        )

    def test_unavailable_is_terminal(self):
        prompt = open_request(self.broker)
        self.broker.mark_unavailable(prompt.consent_request_id)

        with self.assertRaises(ConsentRequestNotPending):
            self.broker.respond(
                owner_session_id="session-1",
                consent_request_id=prompt.consent_request_id,
                decision="approved",
            )

    def test_concurrent_responses_allow_exactly_one_winner(self):
        prompt = open_request(self.broker)
        barrier = threading.Barrier(3)
        outcomes = []
        lock = threading.Lock()

        def respond(decision):
            barrier.wait()
            try:
                result = self.broker.respond(
                    owner_session_id="session-1",
                    consent_request_id=prompt.consent_request_id,
                    decision=decision,
                )
            except ConsentRequestNotPending:
                result = "rejected"
            with lock:
                outcomes.append(result)

        threads = [
            threading.Thread(target=respond, args=("approved",)),
            threading.Thread(target=respond, args=("denied",)),
        ]
        for thread in threads:
            thread.start()
        barrier.wait()
        for thread in threads:
            thread.join()

        self.assertEqual(
            sum(value in ("approved", "denied") for value in outcomes),
            1,
        )
        self.assertEqual(outcomes.count("rejected"), 1)

    def test_wait_timeout_does_not_approve_or_expire_request_early(self):
        prompt = open_request(self.broker, timeout=2)

        result = self.broker.wait_for_decision(
            prompt.consent_request_id, 0.05
        )

        self.assertEqual(
            result,
            ConsentDecision("unknown", "consent_wait_timeout"),
        )
        self.assertEqual(
            self.broker.get_status(prompt.consent_request_id),
            "pending",
        )

    def test_unknown_consent_request_raises_specific_error(self):
        with self.assertRaises(ConsentRequestNotFoundError):
            self.broker.get_status("unknown-consent-id")

if __name__ == "__main__":
    unittest.main()
