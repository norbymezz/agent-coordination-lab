import copy
import json
import sys
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator
from referencing import Registry, Resource

sys.path.insert(
    0,
    str(Path(__file__).resolve().parents[2])
)

from common.models.domain_models import (
    EvidenceReference,
    SourceReference,
    TechnicalAttribute,
    TechnicalEntity,
    TechnicalMember,
    TechnicalMemberReference,
    TechnicalModel,
    TechnicalRelationship,
    TechnicalParameter,
    to_dict,
)

from common.models.semantic_models import (
    SemanticAction,
    SemanticConcept,
    SemanticInterpretationRule,
    SemanticModel,
    SemanticParameter,
    SemanticRelation,
)

from common.models.operational_models import (
    OperationalProposal,
    OperationalProposalReview,
    ReviewCriterionResult,
)


SCHEMA_DIR = (
    Path(__file__).resolve().parents[2]
    / "common"
    / "schemas"
)


def load_schema(filename):
    with (SCHEMA_DIR / filename).open(
        "r",
        encoding="utf-8",
    ) as file:
        return json.load(file)


def create_registry(common_schema):
    return Registry().with_resource(
        common_schema["$id"],
        Resource.from_contents(common_schema),
    )


class SchemaValidationTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.common_schema = load_schema("common.schema.json")

        cls.schemas = {
            "technical": load_schema("technical-model.schema.json"),
            "semantic": load_schema("semantic-model.schema.json"),
            "operational": load_schema("operational-proposal.schema.json"),
            "operational_review": load_schema("operational-proposal-review.schema.json"),
        }

        cls.registry = create_registry(cls.common_schema)

        for schema in cls.schemas.values():
            Draft202012Validator.check_schema(schema)

    def create_evidence(self):
        return EvidenceReference(
            source_id="source-1",
            locator="documentation/section-1",
            excerpt="Discovered information",
        )

    def create_technical_model(self):
        evidence = self.create_evidence()

        source = SourceReference(
            source_id="source-1",
            uri="file:///technical-documentation",
            title="Technical documentation",
        )

        parameter = TechnicalParameter(
            parameter_id="output-path",
            name="OutputPath",
            type_name="String",
            required=True,
            evidence=(evidence,),
        )

        member = TechnicalMember(
            member_id="create-presentation",
            name="CreatePresentation",
            kind="method",
            parameters=(parameter,),
            evidence=(evidence,),
        )

        entity = TechnicalEntity(
            entity_id="presentation",
            name="Presentation",
            kind="class",
            members=(member,),
            evidence=(evidence,),
        )

        target = TechnicalEntity(
            entity_id="slide",
            name="Slide",
            kind="class",
        )

        relationship = TechnicalRelationship(
            relationship_id="presentation-contains-slide",
            source_entity_id="presentation",
            target_entity_id="slide",
            relationship_type="contains",
            evidence=(evidence,),
        )

        return TechnicalModel(
            domain_id="powerpoint",
            generated_at="2026-12-22T10:00:00Z",
            sources=(source,),
            entities=(entity, target),
            relationships=(relationship,),
        )

    def create_semantic_model(self):
        evidence = self.create_evidence()

        rule = SemanticInterpretationRule(
            rule_id="powerpoint.presentation.v1",
            description=(
                "A technical presentation entity is interpreted "
                "as a Presentation."
            ),
        )

        concept = SemanticConcept(
            concept_id="presentation",
            name="Presentation",
            description="A presentation document.",
            category="document",
            evidence=(evidence,),
            technical_entity_refs=("presentation",),
            interpretation_rule_refs=(
                "powerpoint.presentation.v1",
            ),
        )

        parameter = SemanticParameter(
            parameter_id="output-path",
            name="Output path",
            description="Destination of the presentation.",
            value_type="file_path",
            required=True,
            evidence=(evidence,),
        )

        action = SemanticAction(
            action_id="create-presentation",
            name="Create presentation",
            description="Creates a presentation document.",
            parameters=(parameter,),
            output_concept_ids=("presentation",),
            technical_entity_refs=("presentation",),
            technical_member_refs=(
                TechnicalMemberReference(
                    entity_id="presentation",
                    member_id="create-presentation",
                ),
            ),
            evidence=(evidence,),
        )

        relation = SemanticRelation(
            relation_id="creates-presentation",
            source_id="create-presentation",
            target_id="presentation",
            relation_type="produces",
            evidence=(evidence,),
            interpretation_rule_refs=(),
        )

        return SemanticModel(
            domain_id="powerpoint",
            generated_at="2026-12-22T10:00:00Z",
            concepts=(concept,),
            actions=(action,),
            relations=(relation,),
            interpretation_rules=(rule,),
        )

    def create_operational_proposal(self):
        evidence = self.create_evidence()

        return OperationalProposal(
            proposal_id="proposal-1",
            operation_id="create_presentation",
            name="Create presentation",
            description="Creates a presentation from structured content.",
            parameters=(),
            semantic_action_refs=("create-presentation",),
            technical_entity_refs=("presentation",),
            technical_member_refs=(
                TechnicalMemberReference(
                    entity_id="presentation",
                    member_id="create-presentation",
                ),
            ),
            preconditions=("Source content is available.",),
            effects=("A presentation file is created.",),
            authorization_requirements=("Write access to destination.",),
            verification_criteria=("Output file exists.",),
            evidence=(evidence,),
        )

    def create_operational_review_document(self):
        return {
            "proposal_id": "proposal-1",
            "decision": "accepted",
            "criterion_results": [
                {
                    "criterion_id": criterion_id,
                    "result": "met",
                    "observations": [],
                }
                for criterion_id in (
                    "operation_identity",
                    "operation_granularity",
                    "operational_contract",
                    "traceability",
                    "verifiability",
                )
            ],
            "rationale": "All review criteria are met.",
        }
    def validate_model(self, model, schema):
        validator = Draft202012Validator(
            schema,
            registry=self.registry,
        )

        errors = list(validator.iter_errors(to_dict(model)))

        self.assertEqual(
            errors,
            [],
            "\n".join(error.message for error in errors),
        )

    def test_technical_model_matches_schema(self):
        self.validate_model(
            self.create_technical_model(),
            self.schemas["technical"],
        )

    def test_semantic_model_matches_schema(self):
        self.validate_model(
            self.create_semantic_model(),
            self.schemas["semantic"],
        )

    def test_semantic_references_must_be_unique(self):
        data = to_dict(self.create_semantic_model())

        validator = Draft202012Validator(
            self.schemas["semantic"],
            registry=self.registry,
        )

        duplicate_cases = (
            (
                "concept technical entities",
                ("concepts", 0, "technical_entity_refs"),
                "presentation",
            ),
            (
                "concept interpretation rules",
                ("concepts", 0, "interpretation_rule_refs"),
                "powerpoint.presentation.v1",
            ),
            (
                "relation technical relationships",
                ("relations", 0, "technical_relationship_refs"),
                "relationship-1",
            ),
            (
                "relation interpretation rules",
                ("relations", 0, "interpretation_rule_refs"),
                "powerpoint.presentation.v1",
            ),
        )

        for description, path, value in duplicate_cases:
            with self.subTest(reference_type=description):
                invalid_data = copy.deepcopy(data)

                target = invalid_data

                for key in path[:-1]:
                    target = target[key]

                target[path[-1]] = [value, value]

                self.assertFalse(
                    validator.is_valid(invalid_data)
                )

    def test_operational_proposal_matches_schema(self):
        self.validate_model(
            self.create_operational_proposal(),
            self.schemas["operational"],
        )

    def test_invalid_proposal_status_is_rejected_by_schema(self):
        data = to_dict(self.create_operational_proposal())
        data["status"] = "enabled"

        validator = Draft202012Validator(
            self.schemas["operational"],
            registry=self.registry,
        )

        self.assertFalse(validator.is_valid(data))

    def test_unknown_property_is_rejected(self):
        data = to_dict(self.create_semantic_model())
        data["unexpected_field"] = "not allowed"

        validator = Draft202012Validator(
            self.schemas["semantic"],
            registry=self.registry,
        )

        self.assertFalse(validator.is_valid(data))

    def test_relationship_com_metadata_matches_schema(self):
        model = self.create_technical_model()
        relationship = model.relationships[0]

        relationship_with_metadata = TechnicalRelationship(
            relationship_id=relationship.relationship_id,
            source_entity_id=relationship.source_entity_id,
            target_entity_id=relationship.target_entity_id,
            relationship_type=relationship.relationship_type,
            evidence=relationship.evidence,
            implementation_flags=("FDEFAULT", "FSOURCE"),
            source_index=10,
            implementation_index=2,
        )

        model_with_metadata = TechnicalModel(
            domain_id=model.domain_id,
            generated_at=model.generated_at,
            sources=model.sources,
            entities=model.entities,
            relationships=(relationship_with_metadata,),
        )

        self.validate_model(
            model_with_metadata,
            self.schemas["technical"],
        )

    def test_relationship_com_metadata_rejects_invalid_values(self):
        data = to_dict(self.create_technical_model())
        relationship = data["relationships"][0]

        relationship["source_index"] = -1

        validator = Draft202012Validator(
            self.schemas["technical"],
            registry=self.registry,
        )

        self.assertFalse(validator.is_valid(data))

    def test_technical_model_with_attributes_matches_schema(self):
        source = SourceReference(
            source_id="filesystem-root",
            uri="file:///tmp",
            title="Filesystem root",
        )
        evidence = EvidenceReference(
            source_id="filesystem-root",
            locator="/tmp/example.txt:size",
        )
        attribute = TechnicalAttribute(
            attribute_id="size",
            name="Size",
            value=1024,
            value_type="integer",
            evidence=(evidence,),
        )
        entity = TechnicalEntity(
            entity_id="file",
            name="example.txt",
            kind="filesystem-file",
            attributes=(attribute,),
        )
        model = TechnicalModel(
            domain_id="filesystem",
            generated_at="2026-12-22T10:00:00Z",
            sources=(source,),
            entities=(entity,),
        )

        self.validate_model(model, self.schemas["technical"])

    def test_technical_schema_accepts_legacy_entity_without_attributes(self):
        data = to_dict(self.create_technical_model())

        for entity in data["entities"]:
            entity.pop("attributes", None)

        validator = Draft202012Validator(
            self.schemas["technical"],
            registry=self.registry,
        )

        self.assertTrue(validator.is_valid(data))

    def test_technical_schema_rejects_attribute_without_id(self):
        data = to_dict(self.create_technical_model())
        data["entities"][0]["attributes"] = [
            {
                "name": "Size",
                "value": 1024,
                "evidence": [],
            }
        ]

        validator = Draft202012Validator(
            self.schemas["technical"],
            registry=self.registry,
        )

        self.assertFalse(validator.is_valid(data))

    def test_technical_schema_rejects_compound_attribute_values(self):
        for value in ([1, 2], {"key": "value"}):
            with self.subTest(value=value):
                data = to_dict(self.create_technical_model())
                data["entities"][0]["attributes"] = [
                    {
                        "attribute_id": "invalid",
                        "name": "Invalid",
                        "value": value,
                        "evidence": [],
                    }
                ]

                validator = Draft202012Validator(
                    self.schemas["technical"],
                    registry=self.registry,
                )

                self.assertFalse(validator.is_valid(data))

    def test_operational_proposal_review_matches_schema(self):
        review = OperationalProposalReview(
            proposal_id="proposal-1",
            decision="accepted",
            criterion_results=tuple(
                ReviewCriterionResult(
                    criterion_id=criterion_id,
                    result="met",
                )
                for criterion_id in (
                    "operation_identity",
                    "operation_granularity",
                    "operational_contract",
                    "traceability",
                    "verifiability",
                )
            ),
            rationale="All review criteria are met.",
        )

        self.validate_model(
            review,
            self.schemas["operational_review"],
        )

    def test_operational_review_schema_rejects_unknown_property(self):
        document = self.create_operational_review_document()
        document["unexpected"] = "value"

        validator = Draft202012Validator(
            self.schemas["operational_review"]
        )

        self.assertFalse(validator.is_valid(document))


    def test_operational_review_schema_rejects_invalid_decision(self):
        document = self.create_operational_review_document()
        document["decision"] = "pending"

        validator = Draft202012Validator(
            self.schemas["operational_review"]
        )

        self.assertFalse(validator.is_valid(document))


    def test_operational_review_schema_rejects_invalid_result(self):
        document = self.create_operational_review_document()
        document["criterion_results"][0]["result"] = "unknown"

        validator = Draft202012Validator(
            self.schemas["operational_review"]
        )

        self.assertFalse(validator.is_valid(document))


    def test_operational_review_schema_rejects_missing_criterion(self):
        document = self.create_operational_review_document()
        document["criterion_results"].pop()

        validator = Draft202012Validator(
            self.schemas["operational_review"]
        )

        self.assertFalse(validator.is_valid(document))


    def test_operational_review_schema_rejects_duplicate_criterion(self):
        document = self.create_operational_review_document()
        document["criterion_results"][4]["criterion_id"] = (
            document["criterion_results"][0]["criterion_id"]
        )

        validator = Draft202012Validator(
            self.schemas["operational_review"]
        )

        self.assertFalse(validator.is_valid(document))

if __name__ == "__main__":
    unittest.main()
