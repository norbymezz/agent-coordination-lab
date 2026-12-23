
"""Tests for explicit operation catalog admission."""

import json
import unittest
from dataclasses import replace
import ast
import coordinator.catalog as catalog

from coordinator.catalog import (
    OPERATION_CATALOG,
    AuthorizationRequirement,
    ConditionDefinition,
    EffectDefinition,
    Effects,
    FieldDefinition,
    ImplementationReference,
    OperationDefinition,
    ParameterDefinition,
    Preconditions,
    ResultSchema,
    VerificationCriterion,
    VerificationDefinition,
    get_operation_definition,
)
from coordinator.catalog_admission import (
    CatalogAdmissionApproval,
    CatalogAdmissionCandidate,
    approve_catalog_admission,
    materialize_approved_operation,
    prepare_catalog_admission,
    render_approved_operation_source,
    validate_catalog_admission,
)


def make_proposal(
    *,
    operation_id="test_catalog_admission_operation",
    status="accepted_for_catalog_review",
    parameter_type="string",
    parameter_required=True,
    default_value=None,
):
    return {
        "proposal_id": "proposal-test-001",
        "operation_id": operation_id,
        "name": "Test operation",
        "description": "A test operation proposal.",
        "parameters": [
            {
                "parameter_id": "parameter-source",
                "name": "source",
                "description": "Source identifier.",
                "value_type": parameter_type,
                "required": parameter_required,
                "default_value": default_value,
                "evidence": [],
            }
        ],
        "semantic_action_refs": ["semantic-action-test"],
        "technical_entity_refs": ["technical-entity-test"],
        "technical_member_refs": [
            {
                "entity_id": "technical-entity-test",
                "member_id": "technical-member-test",
            }
        ],
        "preconditions": [],
        "effects": [],
        "authorization_requirements": [],
        "verification_criteria": [],
        "status": status,
        "evidence": [],
    }


def make_review(proposal_id="proposal-test-001"):
    criteria = (
        "operation_identity",
        "operation_granularity",
        "operational_contract",
        "traceability",
        "verifiability",
    )
    return {
        "proposal_id": proposal_id,
        "decision": "accepted",
        "criterion_results": [
            {
                "criterion_id": criterion_id,
                "result": "met",
                "observations": ["Criterion explicitly reviewed."],
            }
            for criterion_id in criteria
        ],
        "rationale": "The proposal satisfies all review criteria.",
    }


def make_definition(
    *,
    operation_id="test_catalog_admission_operation",
    parameter_type="string",
    parameter_required=True,
):
    return {
        "operation_id": operation_id,
        "description": "A complete test operation definition.",
        "parameters": [
            {
                "name": "source",
                "data_type": parameter_type,
                "required": parameter_required,
                "description": "Source identifier.",
            }
        ],
        "required_capabilities": ["test_capability"],
        "result_schema": {
            "fields": [
                {
                    "name": "result",
                    "data_type": "string",
                    "required": True,
                    "description": "Operation result.",
                }
            ]
        },
        "preconditions": {
            "environment": [],
            "resources": [],
            "application": [],
        },
        "effects": {
            "state_changes": [],
            "resource_changes": [],
            "external_effects": [],
        },
        "authorization_requirements": [
            {
                "requirement_id": "test_authorization",
                "description": "Authorization to perform the test operation.",
                "consent_required": True,
            }
        ],
        "implementations": [
            {"implementation_id": "test_implementation"}
        ],
        "verification": {
            "criteria": [
                {
                    "criterion_id": "result_is_valid",
                    "description": "The operation result is valid.",
                }
            ],
            "evidence": ["The structured operation result."],
            "scope": "The operation result.",
        },
    }


def make_candidate(
    *,
    operation_id="test_catalog_admission_operation",
    proposal_status="accepted_for_catalog_review",
):
    proposal = make_proposal(
        operation_id=operation_id,
        status=proposal_status,
    )
    review = make_review()
    definition = make_definition(operation_id=operation_id)

    return prepare_catalog_admission(proposal, review, definition)


class CatalogAdmissionPreparationTests(unittest.TestCase):
    def test_prepares_a_valid_candidate(self):
        candidate = make_candidate()

        self.assertIsInstance(candidate, CatalogAdmissionCandidate)
        self.assertEqual(len(candidate.fingerprint), 64)
        self.assertTrue(candidate.proposal_json)
        self.assertTrue(candidate.review_json)
        self.assertTrue(candidate.definition_json)

    def test_rejects_proposal_not_accepted_for_catalog_review(self):
        proposal = make_proposal(status="proposed")

        with self.assertRaisesRegex(ValueError, "status"):
            prepare_catalog_admission(
                proposal,
                make_review(),
                make_definition(),
            )

    def test_rejects_technical_member_reference_as_string(self):
        proposal = make_proposal()
        proposal["technical_member_refs"] = ["technical-member-test"]

        with self.assertRaisesRegex(TypeError, "mapping"):
            prepare_catalog_admission(
                proposal,
                make_review(),
                make_definition(),
            )

    def test_rejects_technical_member_reference_with_empty_entity_id(self):
        proposal = make_proposal()
        proposal["technical_member_refs"][0]["entity_id"] = ""

        with self.assertRaisesRegex(ValueError, "entity_id"):
            prepare_catalog_admission(
                proposal,
                make_review(),
                make_definition(),
            )

    def test_rejects_duplicate_technical_member_references(self):
        proposal = make_proposal()
        proposal["technical_member_refs"].append(
            dict(proposal["technical_member_refs"][0])
        )

        with self.assertRaisesRegex(ValueError, "duplicates"):
            prepare_catalog_admission(
                proposal,
                make_review(),
                make_definition(),
            )

    def test_rejects_rejected_review(self):
        review = make_review()
        review["decision"] = "rejected"

        with self.assertRaisesRegex(ValueError, "accepted"):
            prepare_catalog_admission(
                make_proposal(),
                review,
                make_definition(),
            )

    def test_rejects_review_with_missing_criterion(self):
        review = make_review()
        review["criterion_results"].pop()

        with self.assertRaisesRegex(ValueError, "every required criterion"):
            prepare_catalog_admission(
                make_proposal(),
                review,
                make_definition(),
            )

    def test_rejects_review_with_unmet_criterion(self):
        review = make_review()
        review["criterion_results"][0]["result"] = "not_met"

        with self.assertRaisesRegex(ValueError, "must be 'met'"):
            prepare_catalog_admission(
                make_proposal(),
                review,
                make_definition(),
            )

    def test_rejects_mismatched_proposal_ids(self):
        review = make_review(proposal_id="another-proposal")

        with self.assertRaisesRegex(ValueError, "does not match"):
            prepare_catalog_admission(
                make_proposal(),
                review,
                make_definition(),
            )

    def test_rejects_incomplete_definition(self):
        definition = make_definition()
        del definition["required_capabilities"]

        with self.assertRaisesRegex(ValueError, "required fields"):
            prepare_catalog_admission(
                make_proposal(),
                make_review(),
                definition,
            )

    def test_rejects_unsupported_data_type(self):
        definition = make_definition(parameter_type="datetime")

        with self.assertRaisesRegex(ValueError, "Unsupported parameter"):
            prepare_catalog_admission(
                make_proposal(),
                make_review(),
                definition,
            )

    def test_rejects_parameter_type_mismatch(self):
        definition = make_definition(parameter_type="integer")

        with self.assertRaisesRegex(ValueError, "does not match"):
            prepare_catalog_admission(
                make_proposal(),
                make_review(),
                definition,
            )

    def test_rejects_parameter_required_flag_mismatch(self):
        definition = make_definition(parameter_required=False)

        with self.assertRaisesRegex(ValueError, "Required flag"):
            prepare_catalog_admission(
                make_proposal(),
                make_review(),
                definition,
            )

    def test_rejects_unrepresentable_parameter_default(self):
        proposal = make_proposal(default_value="default-source")

        with self.assertRaisesRegex(ValueError, "default_value"):
            prepare_catalog_admission(
                proposal,
                make_review(),
                make_definition(),
            )

    def test_rejects_operation_already_in_catalog(self):
        operation_id = "create_slide_from_text"
        proposal = make_proposal(operation_id=operation_id)
        definition = make_definition(operation_id=operation_id)

        with self.assertRaisesRegex(ValueError, "already present"):
            prepare_catalog_admission(
                proposal,
                make_review(),
                definition,
            )

    def test_rejects_definition_that_drops_proposal_effect(self):
        proposal = make_proposal()
        proposal["effects"] = ["Create a persistent output file."]

        with self.assertRaisesRegex(ValueError, "does not represent"):
            prepare_catalog_admission(
                proposal,
                make_review(),
                make_definition(),
            )

    def test_rejects_definition_with_mismatched_operation_id(self):
        definition = make_definition(
            operation_id="another_test_operation"
        )

        with self.assertRaisesRegex(ValueError, "operation_id"):
            prepare_catalog_admission(
                make_proposal(),
                make_review(),
                definition,
            )

    def test_accepts_omitted_optional_default_value(self):
        proposal = make_proposal()
        del proposal["parameters"][0]["default_value"]

        candidate = prepare_catalog_admission(
            proposal,
            make_review(),
            make_definition(),
        )

        self.assertIsInstance(candidate, CatalogAdmissionCandidate)

    def test_rejects_missing_parameter_type_explicitly(self):
        proposal = make_proposal()
        del proposal["parameters"][0]["value_type"]
        del proposal["parameters"][0]["default_value"]

        with self.assertRaisesRegex(ValueError, "no explicit value_type"):
            prepare_catalog_admission(
                proposal,
                make_review(),
                make_definition(),
            )


class CatalogAdmissionApprovalTests(unittest.TestCase):
    def test_approval_is_bound_to_candidate_fingerprint(self):
        candidate = make_candidate()

        approval = approve_catalog_admission(
            candidate,
            approver="test-reviewer",
            rationale="Explicit test approval.",
        )

        self.assertEqual(
            approval.candidate_fingerprint,
            candidate.fingerprint,
        )
        self.assertEqual(approval.approver, "test-reviewer")

    def test_rejects_approval_for_another_candidate(self):
        candidate = make_candidate()
        another_candidate = make_candidate(
            operation_id="another_test_catalog_operation"
        )

        approval = approve_catalog_admission(
            another_candidate,
            approver="test-reviewer",
            rationale="Approval for another candidate.",
        )

        with self.assertRaisesRegex(ValueError, "does not match"):
            materialize_approved_operation(candidate, approval)

    def test_rejects_candidate_content_changed_after_preparation(self):
        candidate = make_candidate()
        approval = approve_catalog_admission(
            candidate,
            approver="test-reviewer",
            rationale="Explicit test approval.",
        )

        changed_proposal = json.loads(candidate.proposal_json)
        changed_proposal["description"] = "Modified after approval."

        changed_candidate = replace(
            candidate,
            proposal_json=json.dumps(changed_proposal),
        )

        with self.assertRaisesRegex(ValueError, "fingerprint"):
            materialize_approved_operation(changed_candidate, approval)

    def test_rejects_empty_approver(self):
        candidate = make_candidate()

        with self.assertRaisesRegex(ValueError, "approver"):
            approve_catalog_admission(
                candidate,
                approver=" ",
                rationale="Explicit test approval.",
            )

    def test_rejects_empty_approval_rationale(self):
        candidate = make_candidate()

        with self.assertRaisesRegex(ValueError, "rationale"):
            approve_catalog_admission(
                candidate,
                approver="test-reviewer",
                rationale=" ",
            )


class CatalogAdmissionMaterializationTests(unittest.TestCase):
    def test_materializes_existing_catalog_dataclasses(self):
        candidate = make_candidate()
        approval = approve_catalog_admission(
            candidate,
            approver="test-reviewer",
            rationale="Explicit test approval.",
        )

        operation = materialize_approved_operation(candidate, approval)

        self.assertIsInstance(operation, OperationDefinition)
        self.assertEqual(
            operation.operation_id,
            "test_catalog_admission_operation",
        )
        self.assertEqual(
            operation.parameters,
            [
                ParameterDefinition(
                    name="source",
                    data_type="string",
                    required=True,
                    description="Source identifier.",
                )
            ],
        )
        self.assertEqual(
            operation.result_schema,
            ResultSchema(
                fields=[
                    FieldDefinition(
                        name="result",
                        data_type="string",
                        required=True,
                        description="Operation result.",
                    )
                ]
            ),
        )
        self.assertEqual(
            operation.authorization_requirements,
            [
                AuthorizationRequirement(
                    requirement_id="test_authorization",
                    description="Authorization to perform the test operation.",
                    consent_required=True,
                )
            ],
        )
        self.assertEqual(
            operation.implementations,
            [ImplementationReference("test_implementation")],
        )
        self.assertEqual(
            operation.verification,
            VerificationDefinition(
                criteria=(
                    VerificationCriterion(
                        "result_is_valid",
                        "The operation result is valid.",
                    ),
                ),
                evidence=("The structured operation result.",),
                scope="The operation result.",
            ),
        )

    def test_materialization_does_not_mutate_candidate(self):
        candidate = make_candidate()
        original = (
            candidate.proposal_json,
            candidate.review_json,
            candidate.definition_json,
            candidate.fingerprint,
        )
        approval = approve_catalog_admission(
            candidate,
            approver="test-reviewer",
            rationale="Explicit test approval.",
        )

        materialize_approved_operation(candidate, approval)

        self.assertEqual(
            (
                candidate.proposal_json,
                candidate.review_json,
                candidate.definition_json,
                candidate.fingerprint,
            ),
            original,
        )

    def test_materialization_does_not_modify_authoritative_catalog(self):
        candidate = make_candidate()
        approval = approve_catalog_admission(
            candidate,
            approver="test-reviewer",
            rationale="Explicit test approval.",
        )
        original_catalog_ids = set(OPERATION_CATALOG)

        operation = materialize_approved_operation(candidate, approval)

        self.assertNotIn(operation.operation_id, OPERATION_CATALOG)
        self.assertEqual(set(OPERATION_CATALOG), original_catalog_ids)
        self.assertIsNone(get_operation_definition(operation.operation_id))

    def test_candidate_and_approval_are_immutable(self):
        candidate = make_candidate()
        approval = approve_catalog_admission(
            candidate,
            approver="test-reviewer",
            rationale="Explicit test approval.",
        )

        with self.assertRaises(AttributeError):
            candidate.fingerprint = "changed"

        with self.assertRaises(AttributeError):
            approval.approver = "changed"

    def test_validate_catalog_admission_accepts_valid_documents(self):
        proposal = make_proposal()
        review = make_review()
        definition = make_definition()

        validate_catalog_admission(proposal, review, definition)


class CatalogAdmissionSourceGenerationTests(unittest.TestCase):
    def _approved_candidate(self):
        candidate = prepare_catalog_admission(
            make_proposal(),
            make_review(),
            make_definition(),
        )
        approval = approve_catalog_admission(
            candidate,
            approver="test-approver",
            rationale="Explicit approval for source generation.",
        )
        return candidate, approval

    def test_generates_valid_python_catalog_entry(self):
        candidate, approval = self._approved_candidate()

        source = render_approved_operation_source(candidate, approval)

        parsed = ast.parse(
            "{\n" + source + "\n}",
            mode="eval",
        )

        self.assertIsInstance(parsed.body, ast.Dict)
        self.assertEqual(len(parsed.body.keys), 1)

    def test_generated_entry_reconstructs_materialized_definition(self):
        candidate, approval = self._approved_candidate()

        source = render_approved_operation_source(candidate, approval)

        generated_catalog = eval(
            compile(
                ast.parse("{\n" + source + "\n}", mode="eval"),
                "<generated-catalog-entry>",
                "eval",
            ),
            vars(catalog),
        )

        expected = materialize_approved_operation(candidate, approval)

        self.assertEqual(
            generated_catalog[expected.operation_id],
            expected,
        )

    def test_source_generation_is_deterministic(self):
        candidate, approval = self._approved_candidate()

        first = render_approved_operation_source(candidate, approval)
        second = render_approved_operation_source(candidate, approval)

        self.assertEqual(first, second)

    def test_source_generation_does_not_modify_authoritative_catalog(self):
        candidate, approval = self._approved_candidate()
        original_catalog = dict(OPERATION_CATALOG)

        render_approved_operation_source(candidate, approval)

        self.assertEqual(dict(OPERATION_CATALOG), original_catalog)

    def test_rejects_approval_for_another_candidate(self):
        candidate, approval = self._approved_candidate()

        other_candidate = replace(
            candidate,
            fingerprint="0" * 64,
        )

        with self.assertRaisesRegex(ValueError, "does not match"):
            render_approved_operation_source(
                other_candidate,
                approval,
            )

if __name__ == "__main__":
    unittest.main()
