"""Tests for concrete local providers used by the desktop workflow."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from coordinator.authorization import (
    AuthorizationContextView,
    AuthorizationEffectsView,
    AuthorizationRequest,
    ConsentDecision,
)
from coordinator.catalog import (
    ConditionDefinition,
    VerificationCriterion,
    VerificationDefinition,
    get_operation_definition,
)
from coordinator.conditions import (
    ConditionContextView,
    ConditionEvaluationRequest,
)
from coordinator.execution_record import OperationResult
from coordinator.local_providers import (
    ConsoleConsentProvider,
    HttpVerificationProvider,
    LocalPolicyProvider,
    WindowsConditionCheckers,
)
from coordinator.verification import (
    VerificationContextView,
    VerificationRequest,
)
from coordinator.verification import (
    VerificationContextView,
    VerificationEffectsView,
    VerificationRequest,
)

class Control:
    def view(self):
        return None


def make_authorization_request(operation_id="create_slide_from_text"):
    definition = get_operation_definition(operation_id)
    requirements = (
        tuple(definition.authorization_requirements)
        if definition is not None
        else ()
    )
    return AuthorizationRequest(
        plan_operation_id="plan-op-1",
        operation_id=operation_id,
        resolved_parameters={
            "input_path": "source.txt",
            "output_path": "output.pptx",
        },
        requirements=requirements,
        effects=AuthorizationEffectsView(),
        context=AuthorizationContextView(
            actor={}, resources={}, application={}, environment={}
        ),
        control_view_provider=Control(),
    )


def make_condition_request(condition, parameters=None):
    return ConditionEvaluationRequest(
        plan_operation_id="plan-op-1",
        operation_id="create_slide_from_text",
        condition=condition,
        resolved_parameters=parameters or {},
        context=ConditionContextView(
            environment={}, resources={}, application={}
        ),
        control_view_provider=Control(),
    )


def make_verification_request(output_path, checks=None, expected_content=None):
    definition = get_operation_definition("create_slide_from_text")
    return VerificationRequest(
        plan_operation_id="plan-op-1",
        operation_id="create_slide_from_text",
        resolved_parameters={"output_path": str(output_path)},
        verification=definition.verification,
        effects=VerificationEffectsView(),
        operation_result=OperationResult(
            plan_operation_id="plan-op-1",
            execution_status="succeeded",
            data={
                "output_path": str(output_path),
                "content": expected_content or {
                    "title": "Test title",
                    "summary": "Test summary",
                    "key_points": ["Point one"],
                },
            },
        ),
        context=VerificationContextView(
            observations={},
            evidence_sources={},
        ),
        control_view_provider=Control(),
    )


class FakeVerificationAdapter:
    def __init__(self, response=None, error=None):
        self.response = response or {
            "checks": {
                "zip_integrity": True,
                "slide_count": True,
                "title": True,
                "body": True,
            }
        }
        self.error = error
        self.calls = []

    def verify_artifact(
        self, base_url, output_path, expected_content, timeout_seconds
    ):
        self.calls.append(
            (base_url, output_path, expected_content, timeout_seconds)
        )
        if self.error:
            raise self.error
        return self.response


class LocalPolicyProviderTests(unittest.TestCase):
    def setUp(self):
        self.provider = LocalPolicyProvider()
        self.request = make_authorization_request()

    def test_declared_operation_is_permitted(self):
        result = self.provider.evaluate_operation_policy(self.request, 2.0)
        self.assertEqual(result.status, "permitted")

    def test_unknown_operation_is_prohibited(self):
        request = make_authorization_request("unknown_operation")
        result = self.provider.evaluate_operation_policy(request, 2.0)
        self.assertEqual(result.status, "prohibited")
        self.assertEqual(result.reason_code, "operation_not_in_catalog")

    def test_declared_requirement_is_permitted(self):
        requirement = self.request.requirements[0]
        result = self.provider.evaluate_requirement_policy(
            self.request, requirement, 2.0
        )
        self.assertEqual(result.status, "permitted")

    def test_undeclared_requirement_is_prohibited(self):
        from coordinator.catalog import AuthorizationRequirement

        requirement = AuthorizationRequirement(
            "undeclared_requirement", "Not declared", False
        )
        result = self.provider.evaluate_requirement_policy(
            self.request, requirement, 2.0
        )
        self.assertEqual(result.status, "prohibited")


class ConsoleConsentProviderTests(unittest.TestCase):
    def setUp(self):
        self.provider = ConsoleConsentProvider()
        self.request = make_authorization_request()
        self.requirement = self.request.requirements[0]

    @patch("builtins.input", return_value="yes")
    def test_yes_approves_consent(self, mocked_input):
        result = self.provider.request_consent(
            self.request, self.requirement, 2.0
        )
        self.assertEqual(result.status, "approved")
        mocked_input.assert_called_once()

    @patch("builtins.input", return_value="no")
    def test_no_denies_consent(self, mocked_input):
        result = self.provider.request_consent(
            self.request, self.requirement, 2.0
        )
        self.assertEqual(result.status, "denied")

    @patch("builtins.input", side_effect=EOFError)
    def test_unavailable_input_returns_unknown(self, mocked_input):
        result = self.provider.request_consent(
            self.request, self.requirement, 2.0
        )
        self.assertEqual(result.status, "unknown")
        self.assertEqual(result.reason_code, "consent_input_unavailable")


class WindowsConditionCheckersTests(unittest.TestCase):
    def setUp(self):
        self.checkers = WindowsConditionCheckers().build()
        self.definition = get_operation_definition("create_slide_from_text")

    def test_builds_all_catalog_condition_checkers(self):
        from coordinator.catalog import OPERATION_CATALOG

        expected = {
            condition.condition_id
            for definition in OPERATION_CATALOG.values()
            for group in (
                definition.preconditions.environment,
                definition.preconditions.resources,
                definition.preconditions.application,
            )
            for condition in group
        }
        self.assertEqual(set(self.checkers), expected)
        self.assertEqual(set(self.checkers), set(WindowsConditionCheckers.CONDITION_IDS))

    def test_source_file_readable(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.txt"
            source.write_text("Input text", encoding="utf-8")
            condition = ConditionDefinition(
                "source_file_readable", "Source file is readable."
            )
            result = self.checkers[condition.condition_id].evaluate(
                make_condition_request(condition, {"input_path": str(source)}),
                2.0,
            )
        self.assertEqual(result.status, "satisfied")

    def test_missing_source_file_is_not_satisfied(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "missing.txt"
            condition = ConditionDefinition(
                "source_file_readable", "Source file is readable."
            )
            result = self.checkers[condition.condition_id].evaluate(
                make_condition_request(condition, {"input_path": str(source)}),
                2.0,
            )
        self.assertEqual(result.status, "not_satisfied")

    def test_destination_file_absent(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "output.pptx"
            condition = ConditionDefinition(
                "destination_file_absent", "Destination does not exist."
            )
            result = self.checkers[condition.condition_id].evaluate(
                make_condition_request(condition, {"output_path": str(target)}),
                2.0,
            )
        self.assertEqual(result.status, "satisfied")

    def test_existing_destination_is_not_satisfied(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "output.pptx"
            target.write_bytes(b"existing")
            condition = ConditionDefinition(
                "destination_file_absent", "Destination does not exist."
            )
            result = self.checkers[condition.condition_id].evaluate(
                make_condition_request(condition, {"output_path": str(target)}),
                2.0,
            )
        self.assertEqual(result.status, "not_satisfied")

    def test_destination_parent_writable(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "output.pptx"
            condition = ConditionDefinition(
                "destination_parent_writable", "Parent is writable."
            )
            result = self.checkers[condition.condition_id].evaluate(
                make_condition_request(condition, {"output_path": str(target)}),
                2.0,
            )
        self.assertEqual(result.status, "satisfied")


class HttpVerificationProviderTests(unittest.TestCase):
    def setUp(self):
        self.adapter = FakeVerificationAdapter()
        self.provider = HttpVerificationProvider(
            "http://localhost:8767", self.adapter
        )

    def _verify(self, output_path, adapter=None):
        provider = (
            self.provider
            if adapter is None
            else HttpVerificationProvider("http://localhost:8767", adapter)
        )
        request = make_verification_request(output_path)
        result = provider.verify(request, 3.0)
        return {
            item.criterion_id: item
            for item in result.observations
        }, result

    def test_all_four_criteria_are_satisfied(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "output.pptx"
            output.write_bytes(b"non-empty")
            observations, _ = self._verify(output)

        self.assertEqual(len(observations), 4)
        self.assertTrue(
            all(item.status == "satisfied" for item in observations.values())
        )
        self.assertEqual(
            observations["output_file_non_empty"].evidence_refs,
            ("local_filesystem:output_file_non_empty",),
        )
        self.assertEqual(
            observations["pptx_package_integrity"].evidence_refs,
            ("verification_agent:pptx_package_integrity",),
        )

    def test_missing_file_remains_not_satisfied_if_agent_is_unavailable(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "missing.pptx"
            adapter = FakeVerificationAdapter(error=ConnectionError())
            observations, _ = self._verify(output, adapter)

        self.assertEqual(
            observations["output_file_non_empty"].status,
            "not_satisfied",
        )
        for criterion_id in (
            "pptx_package_integrity",
            "single_slide",
            "slide_content_matches",
        ):
            self.assertEqual(observations[criterion_id].status, "unknown")

    def test_existing_file_evidence_survives_agent_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "output.pptx"
            output.write_bytes(b"non-empty")
            adapter = FakeVerificationAdapter(error=ConnectionError())
            observations, _ = self._verify(output, adapter)

        self.assertEqual(
            observations["output_file_non_empty"].status,
            "satisfied",
        )
        self.assertEqual(
            observations["pptx_package_integrity"].status,
            "unknown",
        )

    def test_incomplete_content_checks_are_unknown(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "output.pptx"
            output.write_bytes(b"non-empty")
            adapter = FakeVerificationAdapter({
                "checks": {
                    "zip_integrity": True,
                    "slide_count": True,
                    "title": True,
                }
            })
            observations, _ = self._verify(output, adapter)

        self.assertEqual(
            observations["slide_content_matches"].status,
            "unknown",
        )

    def test_explicit_false_content_check_is_not_satisfied(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "output.pptx"
            output.write_bytes(b"non-empty")
            adapter = FakeVerificationAdapter({
                "checks": {
                    "zip_integrity": True,
                    "slide_count": True,
                    "title": True,
                    "body": False,
                }
            })
            observations, _ = self._verify(output, adapter)

        self.assertEqual(
            observations["slide_content_matches"].status,
            "not_satisfied",
        )

    def test_local_file_status_error_is_unknown_without_losing_agent_checks(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "output.pptx"
            output.write_bytes(b"non-empty")
            with patch.object(Path, "stat", side_effect=PermissionError):
                observations, _ = self._verify(output)

        self.assertEqual(
            observations["output_file_non_empty"].status,
            "unknown",
        )
        self.assertEqual(
            observations["pptx_package_integrity"].status,
            "satisfied",
        )

    def test_missing_checks_make_agent_criteria_unknown(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "output.pptx"
            output.write_bytes(b"non-empty")
            adapter = FakeVerificationAdapter({"unexpected": True})
            observations, _ = self._verify(output, adapter)

        self.assertEqual(
            observations["output_file_non_empty"].status,
            "satisfied",
        )
        self.assertTrue(
            all(
                observations[key].status == "unknown"
                for key in (
                    "pptx_package_integrity",
                    "single_slide",
                    "slide_content_matches",
                )
            )
        )


class ExtractionVerificationTests(unittest.TestCase):
    def test_extraction_result_schema_is_verified_without_powerpoint_agent(self):
        from coordinator.catalog import get_operation_definition

        adapter = FakeVerificationAdapter()
        provider = HttpVerificationProvider("http://localhost:8767", adapter)
        definition = get_operation_definition("extract_slide_content")
        content = {
            "title": "Title",
            "summary": "Summary",
            "key_points": ("Point one",),
        }
        request = VerificationRequest(
            plan_operation_id="read-source",
            operation_id="extract_slide_content",
            resolved_parameters={"input_path": "source.txt"},
            verification=definition.verification,
            effects=VerificationEffectsView(),
            operation_result=OperationResult(
                plan_operation_id="read-source",
                execution_status="succeeded",
                data={"content": content, "input_path": "source.txt"},
            ),
            context=VerificationContextView(
                observations={}, evidence_sources={},
            ),
            control_view_provider=Control(),
        )

        result = provider.verify(request, 2.0)

        self.assertEqual(
            [(item.criterion_id, item.status) for item in result.observations],
            [("content_schema_valid", "satisfied")],
        )
        self.assertEqual(adapter.calls, [])


if __name__ == "__main__":
    unittest.main()
