"""Tests for interaction application composition."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from coordinator.application import CoordinatorApplicationConfig
from coordinator.filesystem_resolution import FileSystemInformationResolver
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
        self.assertIsNone(app.information_resolver)
        self.assertIsNone(app.goal_definitions)
        self.assertIsNone(app.interaction_service._information_resolver)
        self.assertEqual(app.interaction_service._goal_definitions, {})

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
    def test_resolves_source_file_and_builds_plan(
        self,
        build_coordinator: Mock,
    ) -> None:
        coordinator = Mock()
        build_coordinator.return_value = coordinator
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.txt"
            source.write_text("Texto de prueba", encoding="utf-8")
            config = CoordinatorApplicationConfig(
                content_agent_url="http://localhost:8001",
                powerpoint_agent_url="http://localhost:8002",
                verification_agent_url="http://localhost:8003",
                filesystem_allowed_roots=(directory,),
            )
            app = InteractionApplication(config)
            session = app.interaction_service.create_session()

            result = app.interaction_service.submit_request(
                session.session_id,
                (
                    "Crear una diapositiva de PowerPoint a partir de un "
                    'archivo de texto output_path="result.pptx"'
                ),
            )

        self.assertEqual(result.status, "awaiting_approval")
        self.assertIsNotNone(result.plan)
        self.assertEqual(
            result.plan.operations[0].parameters["input_path"],
            str(source.resolve()),
        )
        self.assertEqual(
            result.plan.operations[1].parameters["output_path"],
            "result.pptx",
        )

    @patch("coordinator.interaction.application.build_coordinator")
    def test_ambiguous_files_can_be_selected_and_resolved(
        self,
        build_coordinator: Mock,
    ) -> None:
        coordinator = Mock()
        build_coordinator.return_value = coordinator
        with tempfile.TemporaryDirectory() as directory:
            first = Path(directory) / "first.txt"
            second = Path(directory) / "second.txt"
            first.write_text("Primero", encoding="utf-8")
            second.write_text("Segundo", encoding="utf-8")
            config = CoordinatorApplicationConfig(
                content_agent_url="http://localhost:8001",
                powerpoint_agent_url="http://localhost:8002",
                verification_agent_url="http://localhost:8003",
                filesystem_allowed_roots=(directory,),
            )
            app = InteractionApplication(config)
            session = app.interaction_service.create_session()
            initial = app.interaction_service.submit_request(
                session.session_id,
                (
                    "Crear una diapositiva de PowerPoint a partir de un "
                    'archivo de texto output_path="result.pptx"'
                ),
            )

            self.assertEqual(initial.status, "awaiting_parameters")
            selected = app.interaction_service.respond_to_request(
                initial.request_id,
                "el segundo",
            )

        self.assertEqual(selected.status, "awaiting_approval")
        self.assertEqual(
            selected.plan.operations[0].parameters["input_path"],
            str(second.resolve()),
        )

    @patch("coordinator.interaction.application.build_coordinator")
    def test_explicit_source_path_does_not_require_filesystem_search(
        self,
        build_coordinator: Mock,
    ) -> None:
        coordinator = Mock()
        build_coordinator.return_value = coordinator
        app = InteractionApplication(self.config)
        session = app.interaction_service.create_session()

        result = app.interaction_service.submit_request(
            session.session_id,
            (
                "Crear una diapositiva de PowerPoint a partir de un "
                'archivo de texto input_path="D:\\\\docs\\\\source.txt" '
                'output_path="D:\\\\docs\\\\result.pptx"'
            ),
        )

        self.assertEqual(result.status, "awaiting_approval")
        self.assertIsNotNone(result.plan)
        self.assertEqual(
            result.plan.operations[0].parameters["input_path"],
            "D:\\\\docs\\\\source.txt",
        )

    @patch("coordinator.interaction.application.build_coordinator")
    def test_uses_only_configured_filesystem_roots(self, build_coordinator: Mock) -> None:
        coordinator = Mock()
        build_coordinator.return_value = coordinator
        with tempfile.TemporaryDirectory() as directory:
            config = CoordinatorApplicationConfig(
                content_agent_url="http://localhost:8001",
                powerpoint_agent_url="http://localhost:8002",
                verification_agent_url="http://localhost:8003",
                filesystem_allowed_roots=(directory,),
            )

            app = InteractionApplication(config)

        self.assertEqual(
            app.filesystem_resource_provider.allowed_roots,
            (Path(directory).resolve(),),
        )
        self.assertIsInstance(
            app.information_resolver,
            FileSystemInformationResolver,
        )
        self.assertIn(
            "create_powerpoint_from_text_file",
            app.goal_definitions,
        )
        self.assertIs(
            app.interaction_service._information_resolver,
            app.information_resolver,
        )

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
