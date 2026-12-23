import sys
import unittest
from pathlib import Path

sys.path.insert(
    0,
    str(Path(__file__).resolve().parents[3])
)

from builders.operational.operational_proposal_builder import (
    build_operational_proposal,
)

from common.models.domain_models import (
    EvidenceReference,
    SourceReference,
    TechnicalEntity,
    TechnicalMember,
    TechnicalMemberReference,
    TechnicalModel,
)

from common.models.semantic_models import (
    SemanticAction,
    SemanticModel,
    SemanticParameter,
)

from common.models.operational_models import (
    OperationalProposal,
    ProposalParameter,
)


class OperationalProposalBuilderTests(unittest.TestCase):

    def create_models(self):
        source = SourceReference(
            source_id="source",
            uri="file:///workspace",
            title="Technical source",
        )

        action_evidence = EvidenceReference(
            source_id="source",
            locator="actions.create",
            excerpt="Create operation",
        )

        parameter_evidence = EvidenceReference(
            source_id="source",
            locator="actions.create.parameters.output_path",
            excerpt="Output path parameter",
        )

        entity = TechnicalEntity(
            entity_id="presentation",
            name="Presentation",
            kind="class",
            members=(
                TechnicalMember(
                    member_id="presentation_add",
                    name="Add",
                    kind="method",
                ),
            ),
        )

        technical_model = TechnicalModel(
            domain_id="powerpoint",
            generated_at="2026-12-22T10:00:00Z",
            sources=(source,),
            entities=(entity,),
        )

        action = SemanticAction(
            action_id="create_presentation",
            name="Create presentation",
            description="Creates a presentation.",
            parameters=(
                SemanticParameter(
                    parameter_id="output_path",
                    name="Output path",
                    description="Destination path.",
                    value_type="file_path",
                    required=True,
                    default_value=None,
                    evidence=(parameter_evidence,),
                ),
            ),
            technical_entity_refs=("presentation",),
            technical_member_refs=(
                TechnicalMemberReference(
                    entity_id="presentation",
                    member_id="presentation_add",
                ),
            ),
            evidence=(action_evidence,),
        )

        semantic_model = SemanticModel(
            domain_id="powerpoint",
            generated_at="2026-12-22T10:00:00Z",
            actions=(action,),
        )

        return technical_model, semantic_model

    def test_builds_proposal_from_semantic_action(self):
        technical_model, semantic_model = self.create_models()

        proposal = build_operational_proposal(
            technical_model,
            semantic_model,
            "create_presentation",
        )

        self.assertIsInstance(proposal, OperationalProposal)
        self.assertEqual(
            proposal.proposal_id,
            "proposal-create_presentation",
        )
        self.assertEqual(
            proposal.operation_id,
            "create_presentation",
        )
        self.assertEqual(
            proposal.name,
            "Create presentation",
        )
        self.assertEqual(
            proposal.description,
            "Creates a presentation.",
        )
        self.assertEqual(
            proposal.semantic_action_refs,
            ("create_presentation",),
        )
        self.assertEqual(
            proposal.technical_entity_refs,
            ("presentation",),
        )
        self.assertEqual(
            proposal.technical_member_refs,
            (
                TechnicalMemberReference(
                    entity_id="presentation",
                    member_id="presentation_add",
                ),
            ),
        )
        self.assertEqual(proposal.status, "proposed")

    def test_copies_parameters_and_evidence(self):
        technical_model, semantic_model = self.create_models()

        proposal = build_operational_proposal(
            technical_model,
            semantic_model,
            "create_presentation",
        )

        self.assertEqual(len(proposal.parameters), 1)

        parameter = proposal.parameters[0]

        self.assertIsInstance(parameter, ProposalParameter)
        self.assertEqual(parameter.parameter_id, "output_path")
        self.assertEqual(parameter.name, "Output path")
        self.assertEqual(parameter.description, "Destination path.")
        self.assertEqual(parameter.value_type, "file_path")
        self.assertTrue(parameter.required)
        self.assertIsNone(parameter.default_value)
        self.assertEqual(
            parameter.evidence,
            semantic_model.actions[0].parameters[0].evidence,
        )

        self.assertEqual(
            proposal.evidence,
            semantic_model.actions[0].evidence,
        )

    def test_does_not_infer_operational_properties(self):
        technical_model, semantic_model = self.create_models()

        proposal = build_operational_proposal(
            technical_model,
            semantic_model,
            "create_presentation",
        )

        self.assertEqual(proposal.preconditions, ())
        self.assertEqual(proposal.effects, ())
        self.assertEqual(proposal.authorization_requirements, ())
        self.assertEqual(proposal.verification_criteria, ())

    def test_generates_deterministic_identifiers(self):
        technical_model, semantic_model = self.create_models()

        first = build_operational_proposal(
            technical_model,
            semantic_model,
            "create_presentation",
        )

        second = build_operational_proposal(
            technical_model,
            semantic_model,
            "create_presentation",
        )

        self.assertEqual(first.proposal_id, second.proposal_id)
        self.assertEqual(first.operation_id, second.operation_id)

    def test_rejects_unknown_action(self):
        technical_model, semantic_model = self.create_models()

        with self.assertRaisesRegex(
            ValueError,
            "Unknown semantic action",
        ):
            build_operational_proposal(
                technical_model,
                semantic_model,
                "unknown_action",
            )

    def test_rejects_invalid_technical_model(self):
        _, semantic_model = self.create_models()

        with self.assertRaisesRegex(
            TypeError,
            "technical_model must be a TechnicalModel",
        ):
            build_operational_proposal(
                object(),
                semantic_model,
                "create_presentation",
            )

    def test_rejects_invalid_semantic_model(self):
        technical_model, _ = self.create_models()

        with self.assertRaisesRegex(
            TypeError,
            "semantic_model must be a SemanticModel",
        ):
            build_operational_proposal(
                technical_model,
                object(),
                "create_presentation",
            )

    def test_rejects_empty_action_id(self):
        technical_model, semantic_model = self.create_models()

        with self.assertRaisesRegex(
            ValueError,
            "action_id cannot be empty",
        ):
            build_operational_proposal(
                technical_model,
                semantic_model,
                " ",
            )

    def test_rejects_semantic_technical_domain_mismatch(self):
        technical_model, semantic_model = self.create_models()

        mismatched_model = SemanticModel(
            domain_id="filesystem",
            generated_at="2026-12-22T10:00:00Z",
            actions=semantic_model.actions,
        )

        with self.assertRaisesRegex(
            ValueError,
            "domains do not match",
        ):
            build_operational_proposal(
                technical_model,
                mismatched_model,
                "create_presentation",
            )

    def test_preserves_multiple_technical_members_of_one_semantic_action(self):
        technical_model, semantic_model = self.create_models()

        original_entity = technical_model.entities[0]

        second_member = TechnicalMember(
            member_id="slides_add",
            name="Add",
            kind="method",
        )

        updated_entity = TechnicalEntity(
            entity_id=original_entity.entity_id,
            name=original_entity.name,
            kind=original_entity.kind,
            members=(
                *original_entity.members,
                second_member,
            ),
        )

        technical_model = TechnicalModel(
            domain_id=technical_model.domain_id,
            generated_at=technical_model.generated_at,
            sources=technical_model.sources,
            entities=(updated_entity,),
        )

        original_action = semantic_model.actions[0]

        updated_action = SemanticAction(
            action_id=original_action.action_id,
            name=original_action.name,
            description=original_action.description,
            parameters=original_action.parameters,
            technical_entity_refs=original_action.technical_entity_refs,
            technical_member_refs=(
                *original_action.technical_member_refs,
                TechnicalMemberReference(
                    entity_id="presentation",
                    member_id="slides_add",
                ),
            ),
            evidence=original_action.evidence,
        )

        semantic_model = SemanticModel(
            domain_id=semantic_model.domain_id,
            generated_at=semantic_model.generated_at,
            actions=(updated_action,),
        )

        proposal = build_operational_proposal(
            technical_model,
            semantic_model,
            "create_presentation",
        )

        self.assertEqual(
            proposal.semantic_action_refs,
            ("create_presentation",),
        )
        self.assertEqual(
            proposal.technical_member_refs,
            (
                TechnicalMemberReference(
                    entity_id="presentation",
                    member_id="presentation_add",
                ),
                TechnicalMemberReference(
                    entity_id="presentation",
                    member_id="slides_add",
                ),
            ),
        )

if __name__ == "__main__":
    unittest.main()
