"""Tests for interaction application composition."""

from __future__ import annotations

import unittest
from unittest.mock import Mock, patch

from coordinator.application import CoordinatorApplicationConfig
from coordinator.interaction.application import InteractionApplication
from coordinator.interaction.plan_approval import PlanApprovalManager
from coordinator.interaction.request_manager import RequestManager
from coordinator.interaction.run_ownership import RunOwnershipRegistry
from coordinator.interaction.service import ApplicationInteractionService
from coordinator.interaction.session_manager import SessionManager


class InteractionApplicationTests(unittest.TestCase):

    def setUp(self) -> None:
        self.config = CoordinatorApplicationConfig(
            content_agent_url="http://localhost:8001",
            powerpoint_agent_url="http://localhost:8002",
            verification_agent_url="http://localhost:8003",
        )

    @patch("coordinator.interaction.application.build_coordinator")
    def test_composes_shared_dependencies(self, build_coordinator: Mock) -> None:
        coordinator = Mock()
        build_coordinator.return_value = coordinator

        app = InteractionApplication(self.config)

        self.assertIsInstance(app.session_manager, SessionManager)
        self.assertIsInstance(app.request_manager, RequestManager)
        self.assertIsInstance(app.run_ownership, RunOwnershipRegistry)
        self.assertIsInstance(app.plan_approval_manager, PlanApprovalManager)
        self.assertIsInstance(
            app.interaction_service,
            ApplicationInteractionService,
        )

        self.assertIs(
            app.request_manager._session_manager,
            app.session_manager,
        )
        self.assertIs(
            app.interaction_service._request_manager,
            app.request_manager,
        )
        self.assertIs(
            app.interaction_service._plan_approval_manager,
            app.plan_approval_manager,
        )

        self.assertIs(
            app.consent_provider._broker,
            app.consent_broker,
        )
        self.assertIs(
            app.consent_provider._owner_session_resolver.__self__,
            app.run_ownership,
        )
        self.assertIs(
            app.consent_provider._owner_session_resolver.__func__,
            RunOwnershipRegistry.resolve,
        )

        build_coordinator.assert_called_once_with(
            self.config,
            consent_provider=app.consent_provider,
        )
        self.assertIs(app.coordinator, coordinator)

    @patch("coordinator.interaction.application.build_coordinator")
    def test_shutdown_delegates_to_coordinator(
        self,
        build_coordinator: Mock,
    ) -> None:
        coordinator = Mock()
        build_coordinator.return_value = coordinator

        app = InteractionApplication(self.config)
        app.shutdown(wait=False)

        coordinator.shutdown.assert_called_once_with(wait=False)


if __name__ == "__main__":
    unittest.main()
