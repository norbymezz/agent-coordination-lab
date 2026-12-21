"""Tests for the HTTP representation of request interpretation evidence."""

import json
import unittest

from coordinator.http_api.handler import InteractionRequestHandler
from coordinator.information_resolution import (
    InformationRequirement,
    ResolutionAttempt,
    ResolutionCandidate,
    ResolutionContext,
    ResolutionSelection,
    ResolvedInformation,
    ResourceReference,
)
from coordinator.request_interpreter import RequestInterpretation


class RequestEvidenceDtoTests(unittest.TestCase):
    def setUp(self) -> None:
        self.handler = object.__new__(InteractionRequestHandler)

    def test_resolution_context_dto_exposes_resolution_evidence(self) -> None:
        reference = ResourceReference(
            resource_type="file",
            resource_id="C:\\docs\\source.txt",
            metadata={
                "name": "source.txt",
                "allowed_root": "C:\\docs",
                "relative_path": "source.txt",
            },
        )
        context = ResolutionContext(
            requirements=(
                InformationRequirement(
                    requirement_id="source-file",
                    description="archivo de texto de origen",
                    kind="file",
                    constraints={"extensions": [".txt"]},
                ),
            ),
            resolved_information=(
                ResolvedInformation(
                    requirement_id="source-file",
                    value="C:\\docs\\source.txt",
                    resource_reference=reference,
                ),
            ),
            candidates=(
                ResolutionCandidate(
                    requirement_id="source-file",
                    resource_reference=reference,
                    description="source.txt",
                ),
            ),
            selections=(
                ResolutionSelection(
                    requirement_id="source-file",
                    resource_reference=reference,
                ),
            ),
            attempts=(
                ResolutionAttempt(
                    requirement_id="source-file",
                    status="resolved",
                    message="One matching file was found.",
                ),
            ),
        )

        result = self.handler._resolution_context_dto(context)

        self.assertEqual(
            result["resolved_information"][0]["value"],
            "C:\\docs\\source.txt",
        )
        self.assertEqual(
            result["resolved_information"][0]["resource_reference"]["resource_type"],
            "file",
        )
        self.assertEqual(
            result["resolved_information"][0]["resource_reference"]["metadata"]["allowed_root"],
            "C:\\docs",
        )
        self.assertEqual(result["candidates"][0]["description"], "source.txt")
        self.assertEqual(result["selections"][0]["requirement_id"], "source-file")
        self.assertEqual(result["attempts"][0]["status"], "resolved")
        json.dumps(result, ensure_ascii=False, allow_nan=False)

    def test_interpretation_dto_exposes_only_interpreted_operation_and_parameters(
        self,
    ) -> None:
        interpretation = RequestInterpretation(
            operation_id="create_powerpoint_from_text_file",
            parameters={"output_path": "D:/output/result.pptx"},
        )

        result = self.handler._interpretation_dto(interpretation)

        self.assertEqual(
            result,
            {
                "operation_id": "create_powerpoint_from_text_file",
                "parameters": {
                    "output_path": "D:/output/result.pptx",
                },
            },
        )

    def test_missing_interpretation_is_serialized_as_null(self) -> None:
        self.assertIsNone(self.handler._interpretation_dto(None))


if __name__ == "__main__":
    unittest.main()
