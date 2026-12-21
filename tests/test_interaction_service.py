
"""Tests for the application interaction service."""

import unittest
from datetime import datetime, timezone

from coordinator.catalog_resolver import CatalogResolver, POWERPOINT_FROM_TEXT_GOAL
from coordinator.information_resolution import (
    GoalDefinition,
    GoalParameterBinding,
    InformationRequirement,
    InformationResolver,
    ResolutionContext,
    ResolutionResult,
    ResolvedInformation,
)
from coordinator.interaction.request_manager import (
    ActiveRequestError,
    RequestManager,
)
from coordinator.interaction.service import (
    ApplicationInteractionService,
)
from coordinator.interaction.session_manager import SessionManager
from coordinator.request_interpreter import RequestInterpreter

from coordinator.interaction.plan_approval import (
    DuplicatePlanApprovalError,
    PlanApprovalManager,
)
from types import SimpleNamespace
from unittest.mock import Mock

from coordinator.application import CoordinatorApplicationConfig
from coordinator.context_factory import ContextFactory
from coordinator.interaction.run_ownership import RunOwnershipRegistry

class FailingRequestInterpreter(RequestInterpreter):
    """Interpreter used to simulate an unexpected internal error."""

    def interpret(self, request: str):
        raise RuntimeError("Simulated interpreter failure.")


class ApplicationInteractionServiceTests(unittest.TestCase):
    def _build_execution_service(
        self,
        *,
        coordinator=None,
        run_ownership=None,
        timeout=120.0,
    ):
        if coordinator is None:
            coordinator = Mock()
            coordinator.create_execution.return_value = "run-123"
            coordinator.get_execution.return_value = SimpleNamespace(
                lifecycle="created"
            )
            coordinator.execute.return_value = SimpleNamespace(
                accepted=True,
                reason=None,
            )

        config = CoordinatorApplicationConfig(
            content_agent_url="http://localhost:8001",
            powerpoint_agent_url="http://localhost:8002",
            verification_agent_url="http://localhost:8003",
        )

        service = ApplicationInteractionService(
            request_manager=self.request_manager,
            request_interpreter=RequestInterpreter(),
            catalog_resolver=CatalogResolver(),
            plan_approval_manager=PlanApprovalManager(),
            coordinator=coordinator,
            context_factory=ContextFactory(config),
            run_ownership=run_ownership or RunOwnershipRegistry(),
            execution_timeout_seconds=timeout,
        )

        return service, coordinator

    def _create_approved_request(self, service):
        result = service.submit_request(
            self.session.session_id,
            (
                "Crear una diapositiva de PowerPoint a partir de un archivo "
                'de texto input_path="source.txt" '
                'output_path="result.pptx"'
            ),
        )
        service.approve_request(result.request_id)
        return result
    def setUp(self) -> None:
        self.session_manager = SessionManager()
        self.request_manager = RequestManager(self.session_manager)
        self.session = self.session_manager.create_session()

        self.service = ApplicationInteractionService(
            request_manager=self.request_manager,
            request_interpreter=RequestInterpreter(),
            catalog_resolver=CatalogResolver(),
        )

    def test_unrecognized_request_is_rejected(self) -> None:
        result = self.service.submit_request(
            self.session.session_id,
            "What is the weather today?",
        )

        self.assertEqual(result.status, "rejected")
        self.assertEqual(result.error_code, "unrecognized_request")
        self.assertIsNone(result.plan)
        self.assertIsNone(result.question)
        self.assertIsNone(self.session.current_request_id)

    def test_missing_parameters_require_user_input(self) -> None:
        result = self.service.submit_request(
            self.session.session_id,
            "Crear una diapositiva de PowerPoint a partir de un archivo de texto.",
        )

        self.assertEqual(result.status, "awaiting_parameters")
        self.assertEqual(
            result.missing_parameters,
            ("input_path", "output_path"),
        )
        self.assertIsNotNone(result.question)
        self.assertIsNone(result.plan)
        self.assertEqual(
            self.session.current_request_id,
            result.request_id,
        )

    def test_complete_request_produces_plan_pending_approval(self) -> None:
        result = self.service.submit_request(
            self.session.session_id,
            (
                "Crear una diapositiva de PowerPoint a partir de un archivo "
                'de texto input_path="C:\\docs\\source.txt" '
                'output_path="C:\\docs\\result.pptx"'
            ),
        )

        self.assertEqual(result.status, "awaiting_approval")
        self.assertIsNotNone(result.plan)
        self.assertIsNone(result.question)
        self.assertEqual(result.missing_parameters, ())
        self.assertIsNone(result.error_code)

        self.assertEqual(len(result.plan.operations), 2)
        extraction, creation = result.plan.operations
        self.assertEqual(extraction.operation, "extract_slide_content")
        self.assertEqual(
            extraction.parameters["input_path"],
            "C:\\docs\\source.txt",
        )
        self.assertEqual(creation.operation, "create_slide_from_text")
        self.assertEqual(
            creation.parameters["content"],
            {"$ref": "read-source.content"},
        )
        self.assertEqual(
            creation.parameters["output_path"],
            "C:\\docs\\result.pptx",
        )
        self.assertEqual(
            self.session.current_request_id,
            result.request_id,
        )

    def test_result_preserves_request_and_session_ids(self) -> None:
        result = self.service.submit_request(
            self.session.session_id,
            "What is the weather today?",
        )

        request = self.request_manager.get_request(result.request_id)

        self.assertEqual(request.request_id, result.request_id)
        self.assertEqual(request.session_id, self.session.session_id)
        self.assertEqual(result.session_id, self.session.session_id)

    def test_request_is_preserved_in_session_history(self) -> None:
        result = self.service.submit_request(
            self.session.session_id,
            "What is the weather today?",
        )

        history = self.request_manager.get_session_requests(
            self.session.session_id
        )

        self.assertEqual(len(history), 1)
        self.assertEqual(history[0].request_id, result.request_id)
        self.assertEqual(history[0].status, "rejected")

    def test_second_request_is_rejected_while_first_is_active(self) -> None:
        first = self.service.submit_request(
            self.session.session_id,
            "Crear una diapositiva de PowerPoint a partir de un archivo de texto.",
        )

        self.assertEqual(first.status, "awaiting_parameters")

        with self.assertRaises(ActiveRequestError):
            self.service.submit_request(
                self.session.session_id,
                "What is the weather today?",
            )

    def test_unexpected_interpreter_error_marks_request_failed(self) -> None:
        failing_service = ApplicationInteractionService(
            request_manager=self.request_manager,
            request_interpreter=FailingRequestInterpreter(),
            catalog_resolver=CatalogResolver(),
        )

        result = failing_service.submit_request(
            self.session.session_id,
            "A request that triggers an internal failure.",
        )

        self.assertEqual(result.status, "failed")
        self.assertEqual(result.error_code, "internal_error")
        self.assertIsNone(result.plan)
        self.assertIsNone(self.session.current_request_id)

    def test_invalid_session_is_rejected_before_interpretation(self) -> None:
        with self.assertRaises(KeyError):
            self.service.submit_request(
                "unknown-session",
                "What is the weather today?",
            )

    def test_partial_response_keeps_request_awaiting_parameters(self) -> None:
        initial = self.service.submit_request(
            self.session.session_id,
            "Crear una diapositiva de PowerPoint a partir de un archivo de texto.",
        )

        result = self.service.respond_to_request(
            initial.request_id,
            'input_path="C:\\docs\\source.txt"',
        )

        request = self.request_manager.get_request(initial.request_id)

        self.assertEqual(result.status, "awaiting_parameters")
        self.assertEqual(result.missing_parameters, ("output_path",))
        self.assertEqual(request.original_text, initial.question.replace(
            "¿Podés indicar los siguientes parámetros: input_path, output_path?",
            "Crear una diapositiva de PowerPoint a partir de un archivo de texto.",
        ))
        self.assertEqual(len(request.responses), 1)

    def test_complete_response_produces_plan_pending_approval(self) -> None:
        initial = self.service.submit_request(
            self.session.session_id,
            "Crear una diapositiva de PowerPoint a partir de un archivo de texto.",
        )

        self.service.respond_to_request(
            initial.request_id,
            'input_path="C:\\docs\\source.txt"',
        )
        result = self.service.respond_to_request(
            initial.request_id,
            'output_path="C:\\docs\\result.pptx"',
        )

        request = self.request_manager.get_request(initial.request_id)

        self.assertEqual(result.status, "awaiting_approval")
        self.assertIsNotNone(result.plan)
        self.assertEqual(result.missing_parameters, ())
        self.assertIsNone(result.question)
        self.assertEqual(len(request.responses), 2)
        self.assertEqual(
            request.original_text,
            "Crear una diapositiva de PowerPoint a partir de un archivo de texto.",
        )

    def test_natural_language_output_path_completes_request(self) -> None:
        initial = self.service.submit_request(
            self.session.session_id,
            "Crear una diapositiva de PowerPoint a partir de un archivo de texto.",
        )

        self.service.respond_to_request(
            initial.request_id,
            'input_path="C:\\\\docs\\\\source.txt"',
        )
        partial = self.service.respond_to_request(
            initial.request_id,
            "El archivo de salida debería ser "
            "D:/Control por voz-prueba/salida/ventas.tptx",
        )
        self.assertEqual(partial.status, "awaiting_parameters")

        result = self.service.respond_to_request(
            initial.request_id,
            "El archivo de salida debería ser "
            "D:\\control por voz-prueba\\salida\\ventas.pptx",
        )

        self.assertEqual(result.status, "awaiting_approval")
        self.assertEqual(result.missing_parameters, ())
        self.assertIsNotNone(result.plan)
        self.assertEqual(
            result.plan.operations[1].parameters["output_path"],
            "D:\\control por voz-prueba\\salida\\ventas.pptx",
        )

    def test_spoken_output_path_is_resolved_after_goal_information(self) -> None:
        requirement = InformationRequirement(
            requirement_id="source-file",
            description="archivo de texto de origen",
            kind="file",
        )
        source = ResolvedInformation(
            requirement_id="source-file",
            value="C:\\docs\\source.txt",
        )

        class ExistingSourceResolver(InformationResolver):
            def resolve(self, requirements, context):
                return ResolutionResult(
                    status="resolved",
                    context=ResolutionContext(
                        requirements=requirements,
                        resolved_information=context.resolved_information or (source,),
                        candidates=context.candidates,
                        selections=context.selections,
                        attempts=context.attempts,
                    ),
                )

        goal = GoalDefinition(
            goal_id=POWERPOINT_FROM_TEXT_GOAL,
            description="Crear una diapositiva a partir de un archivo de texto",
            information_requirements=(requirement,),
            parameter_bindings=(
                GoalParameterBinding(
                    requirement_id="source-file",
                    operation_id="extract_slide_content",
                    parameter_name="input_path",
                ),
            ),
        )
        service = ApplicationInteractionService(
            request_manager=self.request_manager,
            request_interpreter=RequestInterpreter(),
            catalog_resolver=CatalogResolver(),
            goal_definitions={POWERPOINT_FROM_TEXT_GOAL: goal},
            information_resolver=ExistingSourceResolver(),
        )

        initial = service.submit_request(
            self.session.session_id,
            "Crear una diapositiva de PowerPoint a partir de un archivo de texto.",
        )
        self.assertEqual(initial.status, "awaiting_parameters")
        self.assertEqual(initial.missing_parameters, ("output_path",))

        result = service.respond_to_request(
            initial.request_id,
            "Guarda el archivo en D:/control por voz-prueba/salida/ventas.pptx",
        )

        self.assertEqual(result.status, "awaiting_approval")
        self.assertEqual(result.missing_parameters, ())
        self.assertEqual(
            result.plan.operations[0].parameters["input_path"],
            "C:\\docs\\source.txt",
        )
        self.assertEqual(
            result.plan.operations[1].parameters["output_path"],
            "D:/control por voz-prueba/salida/ventas.pptx",
        )

    def test_irrelevant_response_preserves_pending_request(self) -> None:
        initial = self.service.submit_request(
            self.session.session_id,
            "Crear una diapositiva de PowerPoint a partir de un archivo de texto.",
        )

        result = self.service.respond_to_request(
            initial.request_id,
            "Quizás mañana.",
        )

        request = self.request_manager.get_request(initial.request_id)

        self.assertEqual(result.status, "awaiting_parameters")
        self.assertEqual(
            result.missing_parameters,
            ("input_path", "output_path"),
        )
        self.assertEqual(request.responses, ["Quizás mañana."])
        self.assertEqual(
            request.original_text,
            "Crear una diapositiva de PowerPoint a partir de un archivo de texto.",
        )
        self.assertEqual(
            self.session.current_request_id,
            initial.request_id,
        )

    def test_response_is_rejected_when_request_is_not_awaiting_parameters(
        self,
    ) -> None:
        initial = self.service.submit_request(
            self.session.session_id,
            (
                "Crear una diapositiva de PowerPoint a partir de un archivo "
                'de texto input_path="source.txt" '
                'output_path="result.pptx"'
            ),
        )

        request = self.request_manager.get_request(initial.request_id)
        original_updated_at = request.updated_at

        with self.assertRaises(ValueError):
            self.service.respond_to_request(
                initial.request_id,
                'input_path="another.txt"',
            )

        self.assertEqual(request.status, "awaiting_approval")
        self.assertEqual(request.responses, [])
        self.assertEqual(request.updated_at, original_updated_at)

    def test_approve_request_registers_approval_without_execution(self) -> None:
        result = self.service.submit_request(
            self.session.session_id,
            (
                "Crear una diapositiva de PowerPoint a partir de un archivo "
                'de texto input_path="source.txt" '
                'output_path="result.pptx"'
            ),
        )

        approved = self.service.approve_request(result.request_id)

        request = self.request_manager.get_request(result.request_id)
        approval = self.service.get_plan_approval(result.request_id)

        self.assertEqual(approved.status, "awaiting_approval")
        self.assertEqual(request.status, "awaiting_approval")
        self.assertIsNotNone(approval)
        self.assertEqual(approval.request_id, result.request_id)
        self.assertEqual(approval.plan_id, result.plan.plan_id)
        self.assertEqual(approval.approved_revision, 1)
        self.assertEqual(len(approval.digest), 64)
        self.assertIsNone(request.run_id)

    def test_approve_request_rejects_duplicate_approval(self) -> None:
        result = self.service.submit_request(
            self.session.session_id,
            (
                "Crear una diapositiva de PowerPoint a partir de un archivo "
                'de texto input_path="source.txt" '
                'output_path="result.pptx"'
            ),
        )

        self.service.approve_request(result.request_id)

        with self.assertRaises(DuplicatePlanApprovalError):
            self.service.approve_request(result.request_id)

    def test_approve_request_rejects_request_without_plan(self) -> None:
        result = self.service.submit_request(
            self.session.session_id,
            "Crear una diapositiva de PowerPoint a partir de un archivo de texto.",
        )

        with self.assertRaises(ValueError):
            self.service.approve_request(result.request_id)

    def test_approve_request_rejects_request_in_wrong_state(self) -> None:
        result = self.service.submit_request(
            self.session.session_id,
            "What is the weather today?",
        )

        with self.assertRaises(ValueError):
            self.service.approve_request(result.request_id)

    def test_reject_request_rejects_pending_plan(self):
        result = self.service.submit_request(
            self.session.session_id,
            (
                "Crear una diapositiva de PowerPoint a partir de un archivo "
                'de texto input_path="source.txt" '
                'output_path="result.pptx"'
            ),
        )

        rejected = self.service.reject_request(result.request_id)

        request = self.request_manager.get_request(result.request_id)

        self.assertEqual(rejected.status, "rejected")
        self.assertEqual(rejected.error_code, "plan_rejected")
        self.assertEqual(request.status, "rejected")
        self.assertIsNone(self.session.current_request_id)
        self.assertIsNone(
            self.service.get_plan_approval(result.request_id)
        )

    def test_reject_request_revokes_previous_approval(self):
        result = self.service.submit_request(
            self.session.session_id,
            (
                "Crear una diapositiva de PowerPoint a partir de un archivo "
                'de texto input_path="source.txt" '
                'output_path="result.pptx"'
            ),
        )

        self.service.approve_request(result.request_id)

        self.assertIsNotNone(
            self.service.get_plan_approval(result.request_id)
        )

        rejected = self.service.reject_request(result.request_id)

        self.assertEqual(rejected.status, "rejected")
        self.assertIsNone(
            self.service.get_plan_approval(result.request_id)
        )

    def test_reject_request_rejects_request_in_wrong_state(self):
        result = self.service.submit_request(
            self.session.session_id,
            "Crear una diapositiva de PowerPoint a partir de un archivo de texto.",
        )

        with self.assertRaises(ValueError):
            self.service.reject_request(result.request_id)

        request = self.request_manager.get_request(result.request_id)
        self.assertEqual(request.status, "awaiting_parameters")

    def test_get_plan_approval_returns_none_before_approval(self) -> None:
        result = self.service.submit_request(
            self.session.session_id,
            (
                "Crear una diapositiva de PowerPoint a partir de un archivo "
                'de texto input_path="source.txt" '
                'output_path="result.pptx"'
            ),
        )

        self.assertIsNone(
            self.service.get_plan_approval(result.request_id)
        )

    def test_start_execution_rejects_request_without_approval(self):
        service, coordinator = self._build_execution_service()
        result = service.submit_request(
            self.session.session_id,
            (
                "Crear una diapositiva de PowerPoint a partir de un archivo "
                'de texto input_path="source.txt" '
                'output_path="result.pptx"'
            ),
        )

        started = service.start_execution(result.request_id)

        self.assertEqual(started.status, "failed")
        self.assertEqual(started.error_code, "plan_not_approved")
        coordinator.create_execution.assert_not_called()

    def test_start_execution_rejects_request_in_wrong_state(self):
        service, _ = self._build_execution_service()
        result = service.submit_request(
            self.session.session_id,
            "What is the weather today?",
        )

        with self.assertRaises(ValueError):
            service.start_execution(result.request_id)

    def test_start_execution_rejects_modified_approved_plan(self):
        service, coordinator = self._build_execution_service()
        result = self._create_approved_request(service)

        request = self.request_manager.get_request(result.request_id)
        request.plan.operations[1].parameters["output_path"] = "changed.pptx"

        started = service.start_execution(result.request_id)

        self.assertEqual(started.status, "failed")
        self.assertEqual(
            started.error_code,
            "plan_approval_mismatch",
        )
        coordinator.create_execution.assert_not_called()

    def test_start_execution_handles_creation_failure(self):
        coordinator = Mock()
        coordinator.create_execution.side_effect = RuntimeError(
            "Creation failed."
        )
        service, coordinator = self._build_execution_service(
            coordinator=coordinator,
        )
        result = self._create_approved_request(service)

        started = service.start_execution(result.request_id)

        self.assertEqual(started.status, "failed")
        self.assertEqual(
            started.error_code,
            "execution_creation_failed",
        )
        coordinator.execute.assert_not_called()

    def test_start_execution_rejects_uninitialized_execution(self):
        coordinator = Mock()
        coordinator.create_execution.return_value = "run-123"
        coordinator.get_execution.return_value = SimpleNamespace(
            lifecycle="finished"
        )
        service, coordinator = self._build_execution_service(
            coordinator=coordinator,
        )
        result = self._create_approved_request(service)

        started = service.start_execution(result.request_id)

        self.assertEqual(started.status, "failed")
        self.assertEqual(
            started.error_code,
            "execution_initialization_failed",
        )
        coordinator.execute.assert_not_called()

    def test_start_execution_cancels_when_ownership_registration_fails(self):
        ownership = Mock()
        ownership.register.side_effect = RuntimeError(
            "Ownership registration failed."
        )
        service, coordinator = self._build_execution_service(
            run_ownership=ownership,
        )
        result = self._create_approved_request(service)

        started = service.start_execution(result.request_id)

        self.assertEqual(started.status, "failed")
        self.assertEqual(
            started.error_code,
            "run_ownership_registration_failed",
        )
        coordinator.cancel_execution.assert_called_once_with("run-123")
        coordinator.execute.assert_not_called()

    def test_start_execution_cancels_created_run_when_rejected(self):
        coordinator = Mock()
        coordinator.create_execution.return_value = "run-123"
        coordinator.get_execution.return_value = SimpleNamespace(
            lifecycle="created"
        )
        coordinator.execute.return_value = SimpleNamespace(
            accepted=False,
            reason="execution_rejected",
        )
        service, coordinator = self._build_execution_service(
            coordinator=coordinator,
        )
        result = self._create_approved_request(service)

        started = service.start_execution(result.request_id)

        self.assertEqual(started.status, "failed")
        self.assertEqual(started.error_code, "execution_rejected")
        coordinator.cancel_execution.assert_called_once_with("run-123")

    def test_start_execution_does_not_cancel_run_that_already_started(self):
        coordinator = Mock()
        coordinator.create_execution.return_value = "run-123"
        coordinator.get_execution.side_effect = [
            SimpleNamespace(lifecycle="created"),
            SimpleNamespace(lifecycle="running"),
        ]
        coordinator.execute.side_effect = RuntimeError("Start failed.")

        service, coordinator = self._build_execution_service(
            coordinator=coordinator,
        )
        result = self._create_approved_request(service)

        started = service.start_execution(result.request_id)

        self.assertEqual(started.status, "failed")
        self.assertEqual(started.error_code, "execution_start_failed")
        coordinator.get_execution.assert_called()
        coordinator.cancel_execution.assert_not_called()

    def test_start_execution_registers_run_and_transitions_to_executing(self):
        service, coordinator = self._build_execution_service(timeout=45.0)
        result = self._create_approved_request(service)

        started = service.start_execution(result.request_id)

        request = self.request_manager.get_request(result.request_id)

        self.assertEqual(started.status, "executing")
        self.assertEqual(request.status, "executing")
        self.assertEqual(started.request_id, result.request_id)
        self.assertEqual(request.run_id, "run-123")
        self.assertEqual(
            service._run_ownership.resolve("run-123"),
            self.session.session_id,
        )

        coordinator.create_execution.assert_called_once()
        self.assertEqual(
            coordinator.create_execution.call_args.kwargs[
                "timeout_seconds"
            ],
            45.0,
        )
        coordinator.execute.assert_called_once_with("run-123")

    def test_refresh_execution_keeps_running_request_executing(self):
        service, coordinator = self._build_execution_service()
        result = self._create_approved_request(service)
        service.start_execution(result.request_id)

        coordinator.get_execution.return_value = SimpleNamespace(
            run_id="run-123",
            lifecycle="running",
        )

        refreshed = service.refresh_execution(result.request_id)

        self.assertEqual(refreshed.status, "executing")
        self.assertEqual(
            self.request_manager.get_request(result.request_id).status,
            "executing",
        )

    def test_refresh_execution_completes_consistent_success(self):
        service, coordinator = self._build_execution_service()
        result = self._create_approved_request(service)
        service.start_execution(result.request_id)

        coordinator.get_execution.return_value = SimpleNamespace(
            run_id="run-123",
            lifecycle="finished",
            result="succeeded",
            execution=SimpleNamespace(
                status="success",
                finished_at=datetime.now(timezone.utc),
            ),
        )

        refreshed = service.refresh_execution(result.request_id)

        self.assertEqual(refreshed.status, "completed")

    def test_refresh_execution_rejects_inconsistent_success_snapshot(self):
        service, coordinator = self._build_execution_service()
        result = self._create_approved_request(service)
        service.start_execution(result.request_id)

        coordinator.get_execution.return_value = SimpleNamespace(
            run_id="run-123",
            lifecycle="finished",
            result="succeeded",
            execution=SimpleNamespace(
                status="failed",
                finished_at=datetime.now(timezone.utc),
            ),
        )

        with self.assertRaises(RuntimeError):
            service.refresh_execution(result.request_id)

        request = self.request_manager.get_request(result.request_id)
        self.assertEqual(request.status, "executing")

    def test_refresh_execution_maps_cancelled_result(self):
        service, coordinator = self._build_execution_service()
        result = self._create_approved_request(service)
        service.start_execution(result.request_id)

        coordinator.get_execution.return_value = SimpleNamespace(
            run_id="run-123",
            lifecycle="finished",
            result="cancelled",
            execution=None,
        )

        refreshed = service.refresh_execution(result.request_id)

        self.assertEqual(refreshed.status, "cancelled")

    def test_refresh_execution_maps_failed_result(self):
        service, coordinator = self._build_execution_service()
        result = self._create_approved_request(service)
        service.start_execution(result.request_id)

        coordinator.get_execution.return_value = SimpleNamespace(
            run_id="run-123",
            lifecycle="finished",
            result="failed",
            failure_code="operation_failed",
            execution=None,
        )

        refreshed = service.refresh_execution(result.request_id)

        self.assertEqual(refreshed.status, "failed")
        self.assertEqual(refreshed.error_code, "operation_failed")

    def test_refresh_execution_preserves_request_on_query_failure(self):
        service, coordinator = self._build_execution_service()
        result = self._create_approved_request(service)
        service.start_execution(result.request_id)

        coordinator.get_execution.side_effect = RuntimeError(
            "Temporary query failure."
        )

        with self.assertRaisesRegex(
            RuntimeError,
            "Temporary query failure",
        ):
            service.refresh_execution(result.request_id)

        request = self.request_manager.get_request(result.request_id)
        self.assertEqual(request.status, "executing")

    def test_refresh_execution_rejects_wrong_session_ownership(self):
        ownership = Mock()
        ownership.resolve.return_value = "another-session"

        service, coordinator = self._build_execution_service(
            run_ownership=ownership,
        )
        result = self._create_approved_request(service)
        service.start_execution(result.request_id)

        with self.assertRaises(PermissionError):
            service.refresh_execution(result.request_id)

        coordinator.get_execution.assert_called_once()
        request = self.request_manager.get_request(result.request_id)
        self.assertEqual(request.status, "executing")

    def test_describe_plan_delegates_to_catalog_resolver(self):
        result = self.service.submit_request(
            self.session.session_id,
            (
                "Crear una diapositiva de PowerPoint a partir de un archivo "
                'de texto input_path="source.txt" '
                'output_path="result.pptx"'
            ),
        )

        definitions = self.service.describe_plan(result.plan)

        self.assertEqual(
            [item.operation_id for item in definitions],
            ["extract_slide_content", "create_slide_from_text"],
        )

    def test_describe_plan_returns_none_without_plan(self):
        self.assertIsNone(self.service.describe_plan(None))

    def test_spoken_output_path_with_correction_completes_request(self):
        initial = self.service.submit_request(
            self.session.session_id,
            (
                "Crear una diapositiva de PowerPoint a partir de un archivo "
                'de texto input_path="C:\\docs\\source.txt".'
            ),
        )

        self.service.respond_to_request(
            initial.request_id,
            "Quiero que guardes el archivo en "
            "D:\\control por voz-prueba\\ventas.",
        )

        result = self.service.respond_to_request(
            initial.request_id,
            "No, no, me equivoqué. Quiero que guardes el archivo en "
            "D:/control por voz-prueba/salida/ventas.pptx",
        )

        self.assertEqual(result.status, "awaiting_approval")
        self.assertEqual(result.missing_parameters, ())
        self.assertIsNotNone(result.plan)

        self.assertEqual(
            result.plan.operations[1].parameters["output_path"],
            "D:/control por voz-prueba/salida/ventas.pptx",
        )

if __name__ == "__main__":
    unittest.main()
