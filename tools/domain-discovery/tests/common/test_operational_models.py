import unittest
import json
import sys
from pathlib import Path

sys.path.insert(
    0,
    str(Path(__file__).resolve().parents[2])
)

from common.models.operational_models import (
    OperationalProposal,
    ProposalParameter,
    ReviewCriterionResult,
    OperationalProposalReview,
    PROPOSAL_STATUSES,
    REVIEW_CRITERIA,
    apply_operational_proposal_review,
)

from common.models.domain_models import (
    EvidenceReference,
    SourceReference,
    TechnicalEntity,
    TechnicalMember,
    TechnicalMemberReference,
    TechnicalModel,
    to_json,
)

from common.models.semantic_models import (
    SemanticAction,
    SemanticModel,
    SemanticParameter,
)

class OperationalProposalTests(unittest.TestCase):

    def create_proposal(self):
        parameter = ProposalParameter(
            parameter_id="output_path",
            name="Ruta de salida",
            description="Ubicación donde se guardará el archivo.",
            value_type="file_path",
            required=True,
        )

        return OperationalProposal(
            proposal_id="proposal-create-presentation",
            operation_id="create_presentation",
            name="Crear presentación",
            description="Crear una presentación a partir de contenido.",
            parameters=(parameter,),
            semantic_action_refs=("create_presentation",),
            technical_entity_refs=("presentation",),
            technical_member_refs=(
                TechnicalMemberReference(
                    entity_id="presentation",
                    member_id="presentations_add",
                ),
            ),
            preconditions=("El contenido de origen debe estar disponible.",),
            effects=("Se crea un archivo de presentación.",),
            authorization_requirements=("Escritura en el destino.",),
            verification_criteria=("El archivo de salida debe existir.",),
        )

    def create_validation_models(self):
        source = SourceReference(
            source_id="powerpoint-source",
            uri="file:///powerpoint",
            title="PowerPoint Type Library",
        )

        entity = TechnicalEntity(
            entity_id="presentation",
            name="Presentation",
            kind="class",
            members=(
                TechnicalMember(
                    member_id="presentations_add",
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
            name="Crear presentación",
            description="Genera una presentación.",
            parameters=(
                SemanticParameter(
                    parameter_id="output_path",
                    name="Ruta de salida",
                    description="Destino de la presentación.",
                    value_type="file_path",
                    required=True,
                ),
            ),
            technical_entity_refs=("presentation",),
            technical_member_refs=(
                TechnicalMemberReference(
                    entity_id="presentation",
                    member_id="presentations_add",
                ),
            ),
        )

        semantic_model = SemanticModel(
            domain_id="powerpoint",
            generated_at="2026-12-22T10:00:00Z",
            actions=(action,),
        )

        return technical_model, semantic_model

    def test_proposal_creation(self):
        proposal = self.create_proposal()

        self.assertEqual(proposal.operation_id, "create_presentation")
        self.assertEqual(proposal.status, "proposed")

    def test_initial_status_is_proposed(self):
        proposal = self.create_proposal()

        self.assertEqual(proposal.status, "proposed")
        self.assertIn("proposed", PROPOSAL_STATUSES)

    def test_all_supported_statuses_are_declared(self):
        self.assertEqual(
            set(PROPOSAL_STATUSES),
            {
                "proposed",
                "rejected",
                "accepted_for_catalog_review",
            },
        )

    def test_invalid_status_is_rejected(self):
        with self.assertRaises(ValueError):
            OperationalProposal(
                proposal_id="proposal-1",
                operation_id="operation-1",
                name="Test",
                description="Test proposal",
                status="enabled",
            )

    def test_duplicate_parameter_ids_are_rejected(self):
        parameter = ProposalParameter(
            parameter_id="path",
            name="Path",
            description="Output path",
        )

        with self.assertRaises(ValueError):
            OperationalProposal(
                proposal_id="proposal-1",
                operation_id="operation-1",
                name="Test",
                description="Test proposal",
                parameters=(parameter, parameter),
            )

    def test_duplicate_semantic_references_are_rejected(self):
        with self.assertRaises(ValueError):
            OperationalProposal(
                proposal_id="proposal-1",
                operation_id="operation-1",
                name="Test",
                description="Test proposal",
                semantic_action_refs=("create", "create"),
            )

    def test_json_serialization(self):
        proposal = self.create_proposal()

        data = json.loads(to_json(proposal))

        self.assertEqual(
            data["operation_id"],
            "create_presentation",
        )
        self.assertEqual(
            data["parameters"][0]["parameter_id"],
            "output_path",
        )
        self.assertEqual(data["status"], "proposed")

    def test_empty_operation_id_is_rejected(self):
        with self.assertRaises(ValueError):
            OperationalProposal(
                proposal_id="proposal-1",
                operation_id="",
                name="Test",
                description="Test proposal",
            )

    def test_list_collections_are_normalized_to_tuples(self):
        parameter = ProposalParameter(
            parameter_id="path",
            name="Ruta",
            description="Ruta de salida.",
        )

        proposal = OperationalProposal(
            proposal_id="proposal-1",
            operation_id="create",
            name="Crear",
            description="Crear un archivo.",
            parameters=[parameter],
            semantic_action_refs=["create"],
            preconditions=["Source must exist."],
        )

        self.assertIsInstance(proposal.parameters, tuple)
        self.assertIsInstance(proposal.semantic_action_refs, tuple)
        self.assertIsInstance(proposal.preconditions, tuple)

    def test_invalid_parameter_element_type_is_rejected(self):
        with self.assertRaises(TypeError):
            OperationalProposal(
                proposal_id="proposal-1",
                operation_id="create",
                name="Crear",
                description="Crear un archivo.",
                parameters=["not-a-parameter"],
            )

    def test_invalid_evidence_element_type_is_rejected(self):
        with self.assertRaises(TypeError):
            OperationalProposal(
                proposal_id="proposal-1",
                operation_id="create",
                name="Crear",
                description="Crear un archivo.",
                evidence=["not-an-evidence-reference"],
            )

    def test_empty_parameter_fields_are_rejected(self):
        with self.assertRaises(ValueError):
            ProposalParameter(
                parameter_id="",
                name="Ruta",
                description="Ruta de salida.",
            )

        with self.assertRaises(ValueError):
            ProposalParameter(
                parameter_id="path",
                name="",
                description="Ruta de salida.",
            )

        with self.assertRaises(ValueError):
            ProposalParameter(
                parameter_id="path",
                name="Ruta",
                description="",
            )

    def test_empty_references_are_rejected(self):
        with self.assertRaises(ValueError):
            OperationalProposal(
                proposal_id="proposal-1",
                operation_id="create",
                name="Crear",
                description="Crear un archivo.",
                semantic_action_refs=("create", ""),
            )

    def test_empty_preconditions_are_rejected(self):
        with self.assertRaises(ValueError):
            OperationalProposal(
                proposal_id="proposal-1",
                operation_id="create",
                name="Crear",
                description="Crear un archivo.",
                preconditions=(" ",),
            )

    def test_invalid_collection_type_is_rejected(self):
        with self.assertRaises(TypeError):
            OperationalProposal(
                proposal_id="proposal-1",
                operation_id="create",
                name="Crear",
                description="Crear un archivo.",
                effects="Creates a file.",
            )

    def test_empty_status_is_rejected(self):
        with self.assertRaises(ValueError):
            OperationalProposal(
                proposal_id="proposal-1",
                operation_id="create",
                name="Crear",
                description="Crear un archivo.",
                status="",
            )

    def test_validate_against_accepts_consistent_models(self):
        technical_model, semantic_model = (
            self.create_validation_models()
        )

        self.create_proposal().validate_against(
            technical_model,
            semantic_model,
        )

    def test_validate_against_rejects_missing_semantic_action_refs(self):
        technical_model, semantic_model = (
            self.create_validation_models()
        )

        proposal = OperationalProposal(
            proposal_id="proposal-1",
            operation_id="create_presentation",
            name="Crear presentación",
            description="Crear una presentación.",
        )

        with self.assertRaisesRegex(
            ValueError,
            "no semantic action references",
        ):
            proposal.validate_against(
                technical_model,
                semantic_model,
            )

    def test_validate_against_rejects_missing_technical_entity_refs(self):
        technical_model, semantic_model = (
            self.create_validation_models()
        )

        proposal = OperationalProposal(
            proposal_id="proposal-1",
            operation_id="create_presentation",
            name="Crear presentación",
            description="Crear una presentación.",
            semantic_action_refs=("create_presentation",),
        )

        with self.assertRaisesRegex(
            ValueError,
            "no technical entity references",
        ):
            proposal.validate_against(
                technical_model,
                semantic_model,
            )

    def test_validate_against_rejects_unknown_semantic_action(self):
        technical_model, semantic_model = (
            self.create_validation_models()
        )

        proposal = OperationalProposal(
            proposal_id="proposal-1",
            operation_id="create_presentation",
            name="Crear presentación",
            description="Crear una presentación.",
            semantic_action_refs=("unknown_action",),
            technical_entity_refs=("presentation",),
        )

        with self.assertRaisesRegex(
            ValueError,
            "Unknown semantic action",
        ):
            proposal.validate_against(
                technical_model,
                semantic_model,
            )

    def test_validate_against_rejects_unsupported_technical_entity(self):
        technical_model, semantic_model = (
            self.create_validation_models()
        )

        proposal = OperationalProposal(
            proposal_id="proposal-1",
            operation_id="create_presentation",
            name="Crear presentación",
            description="Crear una presentación.",
            semantic_action_refs=("create_presentation",),
            technical_entity_refs=("unknown_entity",),
        )

        with self.assertRaisesRegex(
            ValueError,
            "Unknown technical entity",
        ):
            proposal.validate_against(
                technical_model,
                semantic_model,
            )

    def test_validate_against_rejects_unsupported_technical_member(self):
        technical_model, semantic_model = (
            self.create_validation_models()
        )

        proposal = OperationalProposal(
            proposal_id="proposal-1",
            operation_id="create_presentation",
            name="Crear presentación",
            description="Crear una presentación.",
            semantic_action_refs=("create_presentation",),
            technical_entity_refs=("presentation",),
            technical_member_refs=(
                TechnicalMemberReference(
                    entity_id="presentation",
                    member_id="unknown_member",
                ),
            ),
        )

        with self.assertRaisesRegex(
            ValueError,
            "not supported by referenced semantic actions",
        ):
            proposal.validate_against(
                technical_model,
                semantic_model,
            )

    def test_validate_against_rejects_member_outside_proposal_entities(self):
        source = SourceReference(
            source_id="powerpoint-source",
            uri="file:///powerpoint",
            title="PowerPoint Type Library",
        )

        presentation = TechnicalEntity(
            entity_id="presentation",
            name="Presentation",
            kind="class",
        )

        slide = TechnicalEntity(
            entity_id="slide",
            name="Slide",
            kind="class",
            members=(
                TechnicalMember(
                    member_id="presentations_add",
                    name="Add",
                    kind="method",
                ),
            ),
        )

        technical_model = TechnicalModel(
            domain_id="powerpoint",
            generated_at="2026-12-22T10:00:00Z",
            sources=(source,),
            entities=(presentation, slide),
        )

        action = SemanticAction(
            action_id="create_presentation",
            name="Crear presentación",
            description="Genera una presentación.",
            technical_entity_refs=("presentation", "slide"),
            technical_member_refs=(
                TechnicalMemberReference(
                    entity_id="slide",
                    member_id="presentations_add",
                ),
            ),
        )

        semantic_model = SemanticModel(
            domain_id="powerpoint",
            generated_at="2026-12-22T10:00:00Z",
            actions=(action,),
        )

        proposal = OperationalProposal(
            proposal_id="proposal-1",
            operation_id="create_presentation",
            name="Crear presentación",
            description="Crear una presentación.",
            semantic_action_refs=("create_presentation",),
            technical_entity_refs=("presentation",),
            technical_member_refs=(
                TechnicalMemberReference(
                    entity_id="slide",
                    member_id="presentations_add",
                ),
            ),
        )

        with self.assertRaisesRegex(
            ValueError,
            "Technical member entity is not referenced by proposal",
        ):
            proposal.validate_against(
                technical_model,
                semantic_model,
            )

    def test_validate_against_rejects_unsupported_parameter(self):
        technical_model, semantic_model = (
            self.create_validation_models()
        )

        proposal = OperationalProposal(
            proposal_id="proposal-1",
            operation_id="create_presentation",
            name="Crear presentación",
            description="Crear una presentación.",
            parameters=(
                ProposalParameter(
                    parameter_id="unknown_parameter",
                    name="Parámetro desconocido",
                    description="No existe en la acción semántica.",
                ),
            ),
            semantic_action_refs=("create_presentation",),
            technical_entity_refs=("presentation",),
        )

        with self.assertRaisesRegex(
            ValueError,
            "Proposal parameter is not supported",
        ):
            proposal.validate_against(
                technical_model,
                semantic_model,
            )

    def test_validate_against_rejects_unknown_evidence_source(self):
        technical_model, semantic_model = (
            self.create_validation_models()
        )

        proposal = OperationalProposal(
            proposal_id="proposal-1",
            operation_id="create_presentation",
            name="Crear presentación",
            description="Crear una presentación.",
            semantic_action_refs=("create_presentation",),
            technical_entity_refs=("presentation",),
            evidence=(
                EvidenceReference(
                    source_id="missing-source",
                    locator="some-location",
                ),
            ),
        )

        with self.assertRaisesRegex(
            ValueError,
            "Unknown evidence source",
        ):
            proposal.validate_against(
                technical_model,
                semantic_model,
            )

    def test_validate_against_rejects_unknown_parameter_evidence_source(self):
        technical_model, semantic_model = (
            self.create_validation_models()
        )

        proposal = OperationalProposal(
            proposal_id="proposal-1",
            operation_id="create_presentation",
            name="Crear presentación",
            description="Crear una presentación.",
            parameters=(
                ProposalParameter(
                    parameter_id="output_path",
                    name="Ruta de salida",
                    description="Destino de la presentación.",
                    value_type="file_path",
                    required=True,
                    evidence=(
                        EvidenceReference(
                            source_id="missing-source",
                            locator="parameter-definition",
                        ),
                    ),
                ),
            ),
            semantic_action_refs=("create_presentation",),
            technical_entity_refs=("presentation",),
        )

        with self.assertRaisesRegex(
            ValueError,
            "Unknown evidence source",
        ):
            proposal.validate_against(
                technical_model,
                semantic_model,
            )

    def test_validate_against_accepts_same_member_id_across_different_entities(self):
        source = SourceReference(
            source_id="source",
            uri="file:///workspace",
            title="Source",
        )

        entity_1 = TechnicalEntity(
            entity_id="entity-1",
            name="Presentation",
            kind="class",
            members=(
                TechnicalMember(
                    member_id="shared",
                    name="Save",
                    kind="method",
                ),
            ),
        )

        entity_2 = TechnicalEntity(
            entity_id="entity-2",
            name="Document",
            kind="class",
            members=(
                TechnicalMember(
                    member_id="shared",
                    name="Save",
                    kind="method",
                ),
            ),
        )

        technical_model = TechnicalModel(
            domain_id="powerpoint",
            generated_at="2026-12-22T10:00:00Z",
            sources=(source,),
            entities=(entity_1, entity_2),
        )

        action_1 = SemanticAction(
            action_id="save_presentation",
            name="Save presentation",
            description="Save a presentation.",
            technical_entity_refs=("entity-1",),
            technical_member_refs=(
                TechnicalMemberReference(
                    entity_id="entity-1",
                    member_id="shared",
                ),
            ),
        )

        action_2 = SemanticAction(
            action_id="save_document",
            name="Save document",
            description="Save a document.",
            technical_entity_refs=("entity-2",),
            technical_member_refs=(
                TechnicalMemberReference(
                    entity_id="entity-2",
                    member_id="shared",
                ),
            ),
        )

        semantic_model = SemanticModel(
            domain_id="powerpoint",
            generated_at="2026-12-22T10:00:00Z",
            actions=(action_1, action_2),
        )

        proposal = OperationalProposal(
            proposal_id="proposal-1",
            operation_id="save",
            name="Save",
            description="Save an object.",
            semantic_action_refs=(
                "save_presentation",
                "save_document",
            ),
            technical_entity_refs=("entity-1", "entity-2"),
            technical_member_refs=(
                TechnicalMemberReference(
                    entity_id="entity-1",
                    member_id="shared",
                ),
                TechnicalMemberReference(
                    entity_id="entity-2",
                    member_id="shared",
                ),
            ),
        )

        proposal.validate_against(
            technical_model,
            semantic_model,
        )

    def test_validate_against_rejects_parameter_type_mismatch(self):
        technical_model, _ = self.create_validation_models()

        semantic_parameter = SemanticParameter(
            parameter_id="output_path",
            name="Output path",
            description="Destination path.",
            value_type="file_path",
            required=True,
        )

        action = SemanticAction(
            action_id="create_presentation",
            name="Create presentation",
            description="Create a presentation.",
            parameters=(semantic_parameter,),
            technical_entity_refs=("presentation",),
            technical_member_refs=(
                TechnicalMemberReference(
                    entity_id="presentation",
                    member_id="presentations_add",
                ),
            ),
        )

        semantic_model = SemanticModel(
            domain_id="powerpoint",
            generated_at="2026-12-22T10:00:00Z",
            actions=(action,),
        )

        proposal = OperationalProposal(
            proposal_id="proposal-1",
            operation_id="create_presentation",
            name="Create presentation",
            description="Create a presentation.",
            parameters=(
                ProposalParameter(
                    parameter_id="output_path",
                    name="Output path",
                    description="Destination path.",
                    value_type="string",
                    required=True,
                ),
            ),
            semantic_action_refs=("create_presentation",),
            technical_entity_refs=("presentation",),
        )

        with self.assertRaisesRegex(
            ValueError,
            "value_type does not match",
        ):
            proposal.validate_against(technical_model, semantic_model)

    def test_validate_against_rejects_parameter_required_mismatch(self):
        technical_model, _ = self.create_validation_models()

        semantic_parameter = SemanticParameter(
            parameter_id="output_path",
            name="Output path",
            description="Destination path.",
            value_type="file_path",
            required=True,
        )

        action = SemanticAction(
            action_id="create_presentation",
            name="Create presentation",
            description="Create a presentation.",
            parameters=(semantic_parameter,),
            technical_entity_refs=("presentation",),
            technical_member_refs=(
                TechnicalMemberReference(
                    entity_id="presentation",
                    member_id="presentations_add",
                ),
            ),
        )

        semantic_model = SemanticModel(
            domain_id="powerpoint",
            generated_at="2026-12-22T10:00:00Z",
            actions=(action,),
        )

        proposal = OperationalProposal(
            proposal_id="proposal-1",
            operation_id="create_presentation",
            name="Create presentation",
            description="Create a presentation.",
            parameters=(
                ProposalParameter(
                    parameter_id="output_path",
                    name="Output path",
                    description="Destination path.",
                    value_type="file_path",
                    required=False,
                ),
            ),
            semantic_action_refs=("create_presentation",),
            technical_entity_refs=("presentation",),
        )

        with self.assertRaisesRegex(
            ValueError,
            "required flag does not match",
        ):
            proposal.validate_against(technical_model, semantic_model)

    def test_validate_against_rejects_parameter_default_value_mismatch(self):
        technical_model, _ = self.create_validation_models()

        semantic_parameter = SemanticParameter(
            parameter_id="output_path",
            name="Output path",
            description="Destination path.",
            value_type="file_path",
            required=True,
            default_value="semantic.txt",
        )

        action = SemanticAction(
            action_id="create_presentation",
            name="Create presentation",
            description="Create a presentation.",
            parameters=(semantic_parameter,),
            technical_entity_refs=("presentation",),
            technical_member_refs=(
                TechnicalMemberReference(
                    entity_id="presentation",
                    member_id="presentations_add",
                ),
            ),
        )

        semantic_model = SemanticModel(
            domain_id="powerpoint",
            generated_at="2026-12-22T10:00:00Z",
            actions=(action,),
        )

        proposal = OperationalProposal(
            proposal_id="proposal-1",
            operation_id="create_presentation",
            name="Create presentation",
            description="Create a presentation.",
            parameters=(
                ProposalParameter(
                    parameter_id="output_path",
                    name="Output path",
                    description="Destination path.",
                    value_type="file_path",
                    required=True,
                    default_value="proposal.txt",
                ),
            ),
            semantic_action_refs=("create_presentation",),
            technical_entity_refs=("presentation",),
        )

        with self.assertRaisesRegex(
            ValueError,
            "default_value does not match",
        ):
            proposal.validate_against(technical_model, semantic_model)

    def test_validate_against_rejects_conflicting_semantic_parameters(self):
        technical_model, _ = self.create_validation_models()

        parameter_1 = SemanticParameter(
            parameter_id="output_path",
            name="Output path",
            description="Destination path.",
            value_type="file_path",
            required=True,
        )

        parameter_2 = SemanticParameter(
            parameter_id="output_path",
            name="Output path",
            description="Destination path.",
            value_type="string",
            required=True,
        )

        action_1 = SemanticAction(
            action_id="create_presentation",
            name="Create presentation",
            description="Create a presentation.",
            parameters=(parameter_1,),
            technical_entity_refs=("presentation",),
            technical_member_refs=(
                TechnicalMemberReference(
                    entity_id="presentation",
                    member_id="presentations_add",
                ),
            ),
        )

        action_2 = SemanticAction(
            action_id="export_presentation",
            name="Export presentation",
            description="Export a presentation.",
            parameters=(parameter_2,),
            technical_entity_refs=("presentation",),
            technical_member_refs=(
                TechnicalMemberReference(
                    entity_id="presentation",
                    member_id="presentations_add",
                ),
            ),
        )

        semantic_model = SemanticModel(
            domain_id="powerpoint",
            generated_at="2026-12-22T10:00:00Z",
            actions=(action_1, action_2),
        )

        proposal = OperationalProposal(
            proposal_id="proposal-1",
            operation_id="create_and_export",
            name="Create and export",
            description="Create and export a presentation.",
            parameters=(
                ProposalParameter(
                    parameter_id="output_path",
                    name="Output path",
                    description="Destination path.",
                    value_type="file_path",
                    required=True,
                ),
            ),
            semantic_action_refs=(
                "create_presentation",
                "export_presentation",
            ),
            technical_entity_refs=("presentation",),
        )

        with self.assertRaisesRegex(
            ValueError,
            "value_type does not match",
        ):
            proposal.validate_against(technical_model, semantic_model)

    def create_review(self, decision="accepted", unmet_criterion=None):
        criterion_results = []

        for criterion_id in REVIEW_CRITERIA:
            result = (
                "insufficient_information"
                if criterion_id == unmet_criterion
                else "met"
            )

            criterion_results.append(
                ReviewCriterionResult(
                    criterion_id=criterion_id,
                    result=result,
                    observations=(
                        ("Falta información para evaluar este criterio.",)
                        if result == "insufficient_information"
                        else ()
                    ),
                )
            )

        return OperationalProposalReview(
            proposal_id="proposal-create-presentation",
            decision=decision,
            criterion_results=tuple(criterion_results),
            rationale="Evaluación de la propuesta.",
        )

    def test_review_accepts_all_criteria_met(self):
        review = self.create_review()

        self.assertEqual(review.decision, "accepted")
        self.assertEqual(
            len(review.criterion_results),
            len(REVIEW_CRITERIA),
        )

    def test_review_rejects_missing_criterion(self):
        results = tuple(
            ReviewCriterionResult(
                criterion_id=criterion_id,
                result="met",
            )
            for criterion_id in REVIEW_CRITERIA[:-1]
        )

        with self.assertRaisesRegex(
            ValueError,
            "every criterion exactly once",
        ):
            OperationalProposalReview(
                proposal_id="proposal-1",
                decision="accepted",
                criterion_results=results,
                rationale="Review rationale.",
            )

    def test_review_rejects_duplicate_criterion(self):
        results = tuple(
            ReviewCriterionResult(
                criterion_id=criterion_id,
                result="met",
            )
            for criterion_id in REVIEW_CRITERIA[:-1]
        ) + (
            ReviewCriterionResult(
                criterion_id=REVIEW_CRITERIA[0],
                result="met",
            ),
        )

        with self.assertRaisesRegex(
            ValueError,
            "Duplicate criterion_id",
        ):
            OperationalProposalReview(
                proposal_id="proposal-1",
                decision="accepted",
                criterion_results=results,
                rationale="Review rationale.",
            )

    def test_review_rejects_acceptance_with_insufficient_information(self):
        results = tuple(
            ReviewCriterionResult(
                criterion_id=criterion_id,
                result=(
                    "insufficient_information"
                    if criterion_id == "verifiability"
                    else "met"
                ),
            )
            for criterion_id in REVIEW_CRITERIA
        )

        with self.assertRaisesRegex(
            ValueError,
            "every criterion to be met",
        ):
            OperationalProposalReview(
                proposal_id="proposal-1",
                decision="accepted",
                criterion_results=results,
                rationale="Review rationale.",
            )

    def test_review_rejects_rejection_when_all_criteria_are_met(self):
        with self.assertRaisesRegex(
            ValueError,
            "at least one unmet",
        ):
            self.create_review(decision="rejected")

    def test_review_rejects_unknown_criterion(self):
        with self.assertRaisesRegex(
            ValueError,
            "Unknown review criterion",
        ):
            ReviewCriterionResult(
                criterion_id="unknown",
                result="met",
            )

    def test_review_rejects_unknown_result(self):
        with self.assertRaisesRegex(
            ValueError,
            "Invalid review result",
        ):
            ReviewCriterionResult(
                criterion_id=REVIEW_CRITERIA[0],
                result="unknown",
            )

    def test_apply_accepted_review_updates_proposal_status(self):
        proposal = self.create_proposal()
        review = self.create_review()
        technical_model, semantic_model = self.create_validation_models()

        updated_proposal, applied_review = (
            apply_operational_proposal_review(
                proposal,
                review,
                technical_model,
                semantic_model,
            )
        )

        self.assertEqual(
            updated_proposal.status,
            "accepted_for_catalog_review",
        )
        self.assertEqual(proposal.status, "proposed")
        self.assertIs(applied_review, review)

    def test_apply_rejected_review_updates_proposal_status(self):
        proposal = self.create_proposal()
        review = self.create_review(
            decision="rejected",
            unmet_criterion="verifiability",
        )
        technical_model, semantic_model = self.create_validation_models()

        updated_proposal, _ = apply_operational_proposal_review(
            proposal,
            review,
            technical_model,
            semantic_model,
        )

        self.assertEqual(updated_proposal.status, "rejected")
        self.assertEqual(proposal.status, "proposed")

    def test_apply_review_rejects_mismatched_proposal_id(self):
        proposal = self.create_proposal()
        review = OperationalProposalReview(
            proposal_id="another-proposal",
            decision="accepted",
            criterion_results=tuple(
                ReviewCriterionResult(
                    criterion_id=criterion_id,
                    result="met",
                )
                for criterion_id in REVIEW_CRITERIA
            ),
            rationale="Review rationale.",
        )
        technical_model, semantic_model = self.create_validation_models()

        with self.assertRaisesRegex(
            ValueError,
            "does not match",
        ):
            apply_operational_proposal_review(
                proposal,
                review,
                technical_model,
                semantic_model,
            )

    def test_apply_review_rejects_proposal_not_in_proposed_status(self):
        proposal = self.create_proposal()
        proposal = OperationalProposal(
            proposal_id=proposal.proposal_id,
            operation_id=proposal.operation_id,
            name=proposal.name,
            description=proposal.description,
            parameters=proposal.parameters,
            semantic_action_refs=proposal.semantic_action_refs,
            technical_entity_refs=proposal.technical_entity_refs,
            technical_member_refs=proposal.technical_member_refs,
            preconditions=proposal.preconditions,
            effects=proposal.effects,
            authorization_requirements=proposal.authorization_requirements,
            verification_criteria=proposal.verification_criteria,
            status="rejected",
        )

        review = self.create_review()
        technical_model, semantic_model = self.create_validation_models()

        with self.assertRaisesRegex(
            ValueError,
            "Only proposals with status 'proposed'",
        ):
            apply_operational_proposal_review(
                proposal,
                review,
                technical_model,
                semantic_model,
            )

if __name__ == "__main__":
    unittest.main()
