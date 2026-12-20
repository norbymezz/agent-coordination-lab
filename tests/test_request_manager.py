
"""Tests for in-memory request lifecycle management."""

import unittest

from coordinator.interaction.request_manager import (
    ActiveRequestError,
    InvalidRequestTransitionError,
    RequestManager,
    RequestNotFoundError,
)
from coordinator.interaction.session_manager import (
    SessionManager,
)


class RequestManagerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.session_manager = SessionManager()
        self.request_manager = RequestManager(self.session_manager)
        self.session = self.session_manager.create_session()

    def test_create_request_registers_it_in_session(self) -> None:
        request = self.request_manager.create_request(
            self.session.session_id,
            "Create a presentation.",
        )

        self.assertEqual(request.status, "received")
        self.assertEqual(request.session_id, self.session.session_id)
        self.assertEqual(request.original_text, "Create a presentation.")
        self.assertEqual(
            self.session.request_ids,
            [request.request_id],
        )
        self.assertEqual(
            self.session.current_request_id,
            request.request_id,
        )

    def test_create_request_generates_unique_ids(self) -> None:
        first_session = self.session_manager.create_session()
        second_session = self.session_manager.create_session()

        first = self.request_manager.create_request(
            first_session.session_id,
            "First request",
        )
        second = self.request_manager.create_request(
            second_session.session_id,
            "Second request",
        )

        self.assertNotEqual(first.request_id, second.request_id)

    def test_create_request_rejects_empty_text(self) -> None:
        for text in ("", "   "):
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    self.request_manager.create_request(
                        self.session.session_id,
                        text,
                    )

    def test_create_request_rejects_unknown_session(self) -> None:
        with self.assertRaises(KeyError):
            self.request_manager.create_request(
                "unknown-session",
                "A request",
            )

    def test_create_request_rejects_second_active_request(self) -> None:
        self.request_manager.create_request(
            self.session.session_id,
            "First request",
        )

        with self.assertRaises(ActiveRequestError):
            self.request_manager.create_request(
                self.session.session_id,
                "Second request",
            )

    def test_get_request_returns_created_request(self) -> None:
        request = self.request_manager.create_request(
            self.session.session_id,
            "A request",
        )

        retrieved = self.request_manager.get_request(request.request_id)

        self.assertIs(retrieved, request)

    def test_get_request_rejects_unknown_id(self) -> None:
        with self.assertRaises(RequestNotFoundError):
            self.request_manager.get_request("unknown-request")

    def test_get_request_rejects_invalid_id(self) -> None:
        for request_id in ("", "   ", None):
            with self.subTest(request_id=request_id):
                with self.assertRaises(ValueError):
                    self.request_manager.get_request(request_id)

    def test_get_session_requests_returns_history(self) -> None:
        first = self.request_manager.create_request(
            self.session.session_id,
            "First request",
        )
        self.request_manager.transition_request(
            first.request_id,
            "rejected",
        )
        second = self.request_manager.create_request(
            self.session.session_id,
            "Second request",
        )

        history = self.request_manager.get_session_requests(
            self.session.session_id
        )

        self.assertEqual(history, (first, second))

    def test_get_session_requests_rejects_unknown_session(self) -> None:
        with self.assertRaises(KeyError):
            self.request_manager.get_session_requests("unknown-session")

    def test_transition_received_to_awaiting_parameters(self) -> None:
        request = self.request_manager.create_request(
            self.session.session_id,
            "Create a presentation.",
        )

        updated = self.request_manager.transition_request(
            request.request_id,
            "awaiting_parameters",
            missing_parameters=("input_path",),
            question="What is the source file?",
        )

        self.assertEqual(updated.status, "awaiting_parameters")
        self.assertEqual(updated.missing_parameters, ("input_path",))
        self.assertEqual(updated.question, "What is the source file?")
        self.assertEqual(
            self.session.current_request_id,
            request.request_id,
        )

    def test_transition_awaiting_parameters_can_repeat(self) -> None:
        request = self.request_manager.create_request(
            self.session.session_id,
            "Create a presentation.",
        )
        self.request_manager.transition_request(
            request.request_id,
            "awaiting_parameters",
            missing_parameters=("input_path",),
        )

        updated = self.request_manager.transition_request(
            request.request_id,
            "awaiting_parameters",
            missing_parameters=("output_path",),
        )

        self.assertEqual(updated.missing_parameters, ("output_path",))

    def test_transition_to_awaiting_approval(self) -> None:
        request = self.request_manager.create_request(
            self.session.session_id,
            "Create a presentation.",
        )

        updated = self.request_manager.transition_request(
            request.request_id,
            "awaiting_approval",
        )

        self.assertEqual(updated.status, "awaiting_approval")

    def test_transition_awaiting_approval_can_repeat(self) -> None:
        request = self.request_manager.create_request(
            self.session.session_id,
            "Create a presentation.",
        )
        self.request_manager.transition_request(
            request.request_id,
            "awaiting_approval",
        )

        updated = self.request_manager.transition_request(
            request.request_id,
            "awaiting_approval",
        )

        self.assertEqual(updated.status, "awaiting_approval")

    def test_transition_to_executing_and_completed(self) -> None:
        request = self.request_manager.create_request(
            self.session.session_id,
            "Create a presentation.",
        )
        self.request_manager.transition_request(
            request.request_id,
            "awaiting_approval",
        )
        self.request_manager.transition_request(
            request.request_id,
            "executing",
            run_id="run-123",
        )

        updated = self.request_manager.transition_request(
            request.request_id,
            "completed",
        )

        self.assertEqual(updated.status, "completed")
        self.assertEqual(updated.run_id, "run-123")
        self.assertIsNone(self.session.current_request_id)

    def test_terminal_transition_releases_session_for_new_request(self) -> None:
        first = self.request_manager.create_request(
            self.session.session_id,
            "First request",
        )
        self.request_manager.transition_request(
            first.request_id,
            "rejected",
        )

        second = self.request_manager.create_request(
            self.session.session_id,
            "Second request",
        )

        self.assertEqual(
            self.session.current_request_id,
            second.request_id,
        )
        self.assertEqual(
            self.session.request_ids,
            [first.request_id, second.request_id],
        )

    def test_failed_request_releases_session(self) -> None:
        request = self.request_manager.create_request(
            self.session.session_id,
            "A request",
        )

        self.request_manager.transition_request(
            request.request_id,
            "failed",
            error_code="interpretation_failed",
        )

        self.assertEqual(request.status, "failed")
        self.assertEqual(request.error_code, "interpretation_failed")
        self.assertIsNone(self.session.current_request_id)

    def test_cancelled_request_releases_session(self) -> None:
        request = self.request_manager.create_request(
            self.session.session_id,
            "A request",
        )
        self.request_manager.transition_request(
            request.request_id,
            "awaiting_approval",
        )

        self.request_manager.transition_request(
            request.request_id,
            "cancelled",
        )

        self.assertEqual(request.status, "cancelled")
        self.assertIsNone(self.session.current_request_id)

    def test_rejected_request_releases_session(self) -> None:
        request = self.request_manager.create_request(
            self.session.session_id,
            "A request",
        )

        self.request_manager.transition_request(
            request.request_id,
            "rejected",
        )

        self.assertEqual(request.status, "rejected")
        self.assertIsNone(self.session.current_request_id)

    def test_invalid_transition_is_rejected_without_mutation(self) -> None:
        request = self.request_manager.create_request(
            self.session.session_id,
            "A request",
        )
        original_updated_at = request.updated_at

        with self.assertRaises(InvalidRequestTransitionError):
            self.request_manager.transition_request(
                request.request_id,
                "completed",
            )

        self.assertEqual(request.status, "received")
        self.assertEqual(request.updated_at, original_updated_at)
        self.assertEqual(
            self.session.current_request_id,
            request.request_id,
        )

    def test_terminal_request_cannot_transition_again(self) -> None:
        request = self.request_manager.create_request(
            self.session.session_id,
            "A request",
        )
        self.request_manager.transition_request(
            request.request_id,
            "rejected",
        )

        with self.assertRaises(InvalidRequestTransitionError):
            self.request_manager.transition_request(
                request.request_id,
                "received",
            )

    def test_invalid_missing_parameters_are_rejected(self) -> None:
        request = self.request_manager.create_request(
            self.session.session_id,
            "A request",
        )

        with self.assertRaises(ValueError):
            self.request_manager.transition_request(
                request.request_id,
                "awaiting_parameters",
                missing_parameters=("input_path", ""),
            )

        self.assertEqual(request.status, "received")

    def test_invalid_question_is_rejected(self) -> None:
        request = self.request_manager.create_request(
            self.session.session_id,
            "A request",
        )

        with self.assertRaises(TypeError):
            self.request_manager.transition_request(
                request.request_id,
                "awaiting_parameters",
                question=123,
            )

        self.assertEqual(request.status, "received")

    def test_invalid_run_id_is_rejected(self) -> None:
        request = self.request_manager.create_request(
            self.session.session_id,
            "A request",
        )

        with self.assertRaises(ValueError):
            self.request_manager.transition_request(
                request.request_id,
                "awaiting_approval",
                run_id=" ",
            )

        self.assertEqual(request.status, "received")

    def test_transition_updates_timestamp(self) -> None:
        request = self.request_manager.create_request(
            self.session.session_id,
            "A request",
        )
        previous_updated_at = request.updated_at

        updated = self.request_manager.transition_request(
            request.request_id,
            "awaiting_approval",
        )

        self.assertGreaterEqual(
            updated.updated_at,
            previous_updated_at,
        )


    def test_invalid_transition_metadata_does_not_partially_mutate_request(
        self,
    ) -> None:
        request = self.request_manager.create_request(
            self.session.session_id,
            "A request",
        )

        original_status = request.status
        original_missing_parameters = request.missing_parameters
        original_question = request.question
        original_updated_at = request.updated_at
        original_current_request_id = self.session.current_request_id

        with self.assertRaises(TypeError):
            self.request_manager.transition_request(
                request.request_id,
                "awaiting_parameters",
                missing_parameters=("input_path",),
                question=123,
            )

        self.assertEqual(request.status, original_status)
        self.assertEqual(
            request.missing_parameters,
            original_missing_parameters,
        )
        self.assertEqual(request.question, original_question)
        self.assertEqual(request.updated_at, original_updated_at)
        self.assertEqual(
            self.session.current_request_id,
            original_current_request_id,
        )

    def test_add_response_records_response(self) -> None:
        request = self.request_manager.create_request(
            self.session.session_id,
            "Create a presentation.",
        )
        self.request_manager.transition_request(
            request.request_id,
            "awaiting_parameters",
            missing_parameters=("input_path", "output_path"),
        )

        updated = self.request_manager.add_response(
            request.request_id,
            'input_path="C:\\docs\\source.txt"',
        )

        self.assertEqual(
            updated.responses,
            ['input_path="C:\\docs\\source.txt"'],
        )
        self.assertEqual(updated.status, "awaiting_parameters")


    def test_add_response_accumulates_responses(self) -> None:
        request = self.request_manager.create_request(
            self.session.session_id,
            "Create a presentation.",
        )
        self.request_manager.transition_request(
            request.request_id,
            "awaiting_parameters",
        )

        self.request_manager.add_response(
            request.request_id,
            'input_path="source.txt"',
        )
        self.request_manager.add_response(
            request.request_id,
            'output_path="result.pptx"',
        )

        self.assertEqual(
            request.responses,
            [
                'input_path="source.txt"',
                'output_path="result.pptx"',
            ],
        )

    def test_add_response_rejects_request_not_awaiting_parameters(self) -> None:
        request = self.request_manager.create_request(
            self.session.session_id,
            "Create a presentation.",
        )

        with self.assertRaises(InvalidRequestTransitionError):
            self.request_manager.add_response(
                request.request_id,
                "input_path=source.txt",
            )


    def test_add_response_rejects_invalid_text(self) -> None:
        request = self.request_manager.create_request(
            self.session.session_id,
            "Create a presentation.",
        )
        self.request_manager.transition_request(
            request.request_id,
            "awaiting_parameters",
        )

        for response in ("", "   "):
            with self.subTest(response=response):
                with self.assertRaises(ValueError):
                    self.request_manager.add_response(
                        request.request_id,
                        response,
                    )

        with self.assertRaises(TypeError):
            self.request_manager.add_response(
                request.request_id,
                123,
            )

        self.assertEqual(request.responses, [])

if __name__ == "__main__":
    unittest.main()
