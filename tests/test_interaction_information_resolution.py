"""Tests for goal information resolution in the interaction service."""

import unittest

from coordinator.catalog_resolver import CatalogResolver
from coordinator.information_resolution import (
    GoalDefinition,
    GoalParameterBinding,
    InformationRequirement,
    InformationResolver,
    ResolutionCandidate,
    ResolutionContext,
    ResolutionResult,
    ResolutionSelection,
    ResolvedInformation,
    ResourceReference,
)
from coordinator.interaction.request_manager import RequestManager
from coordinator.interaction.service import ApplicationInteractionService
from coordinator.interaction.session_manager import SessionManager
from coordinator.request_interpreter import RequestInterpreter


class StaticInformationResolver(InformationResolver):
    def __init__(self, result):
        self.results = list(result) if isinstance(result, list) else [result]
        self.calls = []

    def resolve(self, requirements, context):
        self.calls.append((requirements, context))
        index = min(len(self.calls) - 1, len(self.results) - 1)
        return self.results[index]


class InteractionInformationResolutionTests(unittest.TestCase):
    def setUp(self):
        self.session_manager = SessionManager()
        self.request_manager = RequestManager(self.session_manager)
        self.session = self.session_manager.create_session()
        self.source_requirement = InformationRequirement(
            requirement_id="source-file",
            description="Archivo de texto de origen",
            kind="file",
            constraints={"extensions": [".txt"]},
        )
        self.goal = GoalDefinition(
            goal_id="create_powerpoint_from_text_file",
            description="Crear una diapositiva desde un archivo de texto",
            information_requirements=(self.source_requirement,),
            parameter_bindings=(
                GoalParameterBinding(
                    requirement_id="source-file",
                    operation_id="extract_slide_content",
                    parameter_name="input_path",
                ),
            ),
        )

    def _build_service(self, resolver):
        return ApplicationInteractionService(
            request_manager=self.request_manager,
            request_interpreter=RequestInterpreter(),
            catalog_resolver=CatalogResolver(),
            goal_definitions={self.goal.goal_id: self.goal},
            information_resolver=resolver,
        )

    def test_resolved_information_is_bound_before_plan_construction(self):
        context = ResolutionContext(
            requirements=(self.source_requirement,),
            resolved_information=(
                ResolvedInformation(
                    requirement_id="source-file",
                    value=r"C:\docs\source.txt",
                    resource_reference=ResourceReference(
                        resource_type="file",
                        resource_id="file-123",
                    ),
                ),
            ),
        )
        resolver = StaticInformationResolver(
            ResolutionResult(status="resolved", context=context)
        )
        service = self._build_service(resolver)

        result = service.submit_request(
            self.session.session_id,
            (
                "Crear una diapositiva de PowerPoint a partir de un archivo "
                'de texto output_path="result.pptx"'
            ),
        )

        request = self.request_manager.get_request(result.request_id)
        self.assertEqual(result.status, "awaiting_approval")
        self.assertIsNotNone(result.plan)
        self.assertEqual(
            result.plan.operations[0].parameters["input_path"],
            r"C:\docs\source.txt",
        )
        self.assertEqual(
            request.resolution_context.resolved_information,
            context.resolved_information,
        )
        self.assertEqual(len(resolver.calls), 1)

    def test_ambiguous_information_suspends_request_with_context(self):
        reference_a = ResourceReference("file", "file-a")
        reference_b = ResourceReference("file", "file-b")
        context = ResolutionContext(
            requirements=(self.source_requirement,),
            candidates=(
                ResolutionCandidate(
                    "source-file", reference_a, "informe.txt"
                ),
                ResolutionCandidate(
                    "source-file", reference_b, "resumen.txt"
                ),
            ),
        )
        resolver = StaticInformationResolver(
            ResolutionResult(
                status="ambiguous",
                context=context,
                question="Encontré dos archivos. ¿Cuál querés usar?",
            )
        )
        service = self._build_service(resolver)

        result = service.submit_request(
            self.session.session_id,
            (
                "Crear una diapositiva de PowerPoint a partir de un archivo "
                'de texto output_path="result.pptx"'
            ),
        )

        request = self.request_manager.get_request(result.request_id)
        self.assertEqual(result.status, "awaiting_parameters")
        self.assertEqual(
            result.question,
            "Encontré dos archivos. ¿Cuál querés usar?",
        )
        self.assertEqual(result.missing_parameters, ())
        self.assertEqual(request.resolution_context.candidates, context.candidates)
        self.assertIsNone(result.plan)

    def test_selection_response_resumes_resolution_and_builds_plan(self):
        reference_a = ResourceReference("file", "file-a")
        reference_b = ResourceReference("file", "file-b")
        candidates = (
            ResolutionCandidate("source-file", reference_a, "informe.txt"),
            ResolutionCandidate("source-file", reference_b, "resumen.txt"),
        )
        ambiguous_context = ResolutionContext(
            requirements=(self.source_requirement,),
            candidates=candidates,
        )
        resolved_context = ResolutionContext(
            requirements=(self.source_requirement,),
            candidates=candidates,
            selections=(ResolutionSelection("source-file", reference_b),),
            resolved_information=(
                ResolvedInformation(
                    "source-file", r"C:\docs\resumen.txt", reference_b
                ),
            ),
        )
        resolver = StaticInformationResolver([
            ResolutionResult(
                status="ambiguous", context=ambiguous_context,
                question="Encontré dos archivos. ¿Cuál querés usar?",
            ),
            ResolutionResult(status="resolved", context=resolved_context),
        ])
        service = self._build_service(resolver)
        initial = service.submit_request(
            self.session.session_id,
            (
                "Crear una diapositiva de PowerPoint a partir de un archivo "
                'de texto output_path="result.pptx"'
            ),
        )

        result = service.respond_to_request(
            initial.request_id, "el segundo de los archivos que encontraste"
        )

        request = self.request_manager.get_request(initial.request_id)
        expected_selection = ResolutionSelection("source-file", reference_b)
        self.assertEqual(result.status, "awaiting_approval")
        self.assertIsNotNone(result.plan)
        self.assertEqual(
            result.plan.operations[0].parameters["input_path"],
            r"C:\docs\resumen.txt",
        )
        self.assertEqual(len(resolver.calls), 2)
        self.assertEqual(resolver.calls[1][1].selections, (expected_selection,))
        self.assertEqual(request.resolution_context.candidates, candidates)
        self.assertEqual(request.resolution_context.selections, (expected_selection,))
        self.assertEqual(
            request.responses,
            ["el segundo de los archivos que encontraste"],
        )

    def test_invalid_candidate_selection_keeps_context_and_does_not_rerun(self):
        context = ResolutionContext(
            requirements=(self.source_requirement,),
            candidates=(
                ResolutionCandidate(
                    "source-file", ResourceReference("file", "file-a"),
                    "informe.txt",
                ),
                ResolutionCandidate(
                    "source-file", ResourceReference("file", "file-b"),
                    "resumen.txt",
                ),
            ),
        )
        resolver = StaticInformationResolver(
            ResolutionResult(
                status="ambiguous", context=context,
                question="Encontré dos archivos. ¿Cuál querés usar?",
            )
        )
        service = self._build_service(resolver)
        initial = service.submit_request(
            self.session.session_id,
            (
                "Crear una diapositiva de PowerPoint a partir de un archivo "
                'de texto output_path="result.pptx"'
            ),
        )

        result = service.respond_to_request(initial.request_id, "el tercero")

        request = self.request_manager.get_request(initial.request_id)
        self.assertEqual(result.status, "awaiting_parameters")
        self.assertEqual(request.resolution_context, context)
        self.assertEqual(len(resolver.calls), 1)

    def test_unavailable_information_rejects_request(self):
        context = ResolutionContext(
            requirements=(self.source_requirement,),
        )
        resolver = StaticInformationResolver(
            ResolutionResult(
                status="unavailable",
                context=context,
                message="No se encontró el archivo.",
            )
        )
        service = self._build_service(resolver)

        result = service.submit_request(
            self.session.session_id,
            (
                "Crear una diapositiva de PowerPoint a partir de un archivo "
                'de texto output_path="result.pptx"'
            ),
        )

        self.assertEqual(result.status, "rejected")
        self.assertEqual(result.error_code, "information_unavailable")
        self.assertIsNone(result.plan)

    def test_resolved_status_without_required_information_stays_pending(self):
        context = ResolutionContext(
            requirements=(self.source_requirement,),
        )
        resolver = StaticInformationResolver(
            ResolutionResult(status="resolved", context=context)
        )
        service = self._build_service(resolver)

        result = service.submit_request(
            self.session.session_id,
            (
                "Crear una diapositiva de PowerPoint a partir de un archivo "
                'de texto output_path="result.pptx"'
            ),
        )

        self.assertEqual(result.status, "awaiting_parameters")
        self.assertIsNone(result.plan)
        self.assertIn("source-file", result.question)


if __name__ == "__main__":
    unittest.main()
