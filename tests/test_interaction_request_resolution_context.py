"""Tests for resolution context ownership by interaction requests."""

import unittest

from coordinator.information_resolution import (
    InformationRequirement,
    ResolutionCandidate,
    ResolutionContext,
    ResourceReference,
)
from coordinator.interaction.request_manager import RequestManager
from coordinator.interaction.session_manager import SessionManager


class InteractionRequestResolutionContextTests(unittest.TestCase):
    def setUp(self) -> None:
        self.sessions = SessionManager()
        self.requests = RequestManager(self.sessions)
        self.session = self.sessions.create_session()

    def test_each_request_gets_an_independent_empty_context(self) -> None:
        first = self.requests.create_request(
            self.session.session_id,
            "Find a source document.",
        )
        self.requests.transition_request(first.request_id, "rejected")

        second = self.requests.create_request(
            self.session.session_id,
            "Find another source document.",
        )

        self.assertIsInstance(first.resolution_context, ResolutionContext)
        self.assertIsInstance(second.resolution_context, ResolutionContext)
        self.assertIsNot(first.resolution_context, second.resolution_context)
        self.assertEqual(first.resolution_context, ResolutionContext())
        self.assertEqual(second.resolution_context, ResolutionContext())

    def test_transition_stores_resolution_context_without_losing_it(self) -> None:
        request = self.requests.create_request(
            self.session.session_id,
            "Find a source document.",
        )
        requirement = InformationRequirement(
            requirement_id="source",
            description="Source text document",
            kind="file",
        )
        first = ResourceReference(
            resource_type="file",
            resource_id="file-1",
        )
        second = ResourceReference(
            resource_type="file",
            resource_id="file-2",
        )
        context = ResolutionContext(
            requirements=(requirement,),
            candidates=(
                ResolutionCandidate(
                    requirement_id="source",
                    resource_reference=first,
                    description="First document",
                ),
                ResolutionCandidate(
                    requirement_id="source",
                    resource_reference=second,
                    description="Second document",
                ),
            ),
        )

        updated = self.requests.transition_request(
            request.request_id,
            "awaiting_parameters",
            resolution_context=context,
            question="Which document?",
        )

        self.assertIs(updated.resolution_context, context)
        self.assertEqual(
            updated.resolution_context.candidates[1].resource_reference,
            second,
        )

    def test_context_can_be_updated_without_changing_request_status(self) -> None:
        request = self.requests.create_request(
            self.session.session_id,
            "Find a source document.",
        )
        requirement = InformationRequirement(
            requirement_id="source",
            description="Source text document",
            kind="file",
        )
        context = ResolutionContext(requirements=(requirement,))

        updated = self.requests.update_resolution_context(
            request.request_id,
            context,
        )

        self.assertIs(updated, request)
        self.assertEqual(updated.status, "received")
        self.assertIs(updated.resolution_context, context)

    def test_invalid_context_update_does_not_mutate_request(self) -> None:
        request = self.requests.create_request(
            self.session.session_id,
            "Find a source document.",
        )
        original_context = request.resolution_context
        original_updated_at = request.updated_at

        with self.assertRaises(TypeError):
            self.requests.update_resolution_context(
                request.request_id,
                {"requirements": ()},
            )

        self.assertIs(request.resolution_context, original_context)
        self.assertEqual(request.updated_at, original_updated_at)

    def test_invalid_resolution_context_does_not_mutate_request(self) -> None:
        request = self.requests.create_request(
            self.session.session_id,
            "Find a source document.",
        )
        original_context = request.resolution_context
        original_updated_at = request.updated_at

        with self.assertRaises(TypeError):
            self.requests.transition_request(
                request.request_id,
                "awaiting_parameters",
                resolution_context={"requirements": ()},
                question="Which document?",
            )

        self.assertEqual(request.status, "received")
        self.assertIs(request.resolution_context, original_context)
        self.assertIsNone(request.question)
        self.assertEqual(request.updated_at, original_updated_at)


if __name__ == "__main__":
    unittest.main()
