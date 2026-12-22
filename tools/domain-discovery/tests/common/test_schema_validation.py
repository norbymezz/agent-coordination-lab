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
    TechnicalEntity,
    TechnicalMember,
    TechnicalModel,
    TechnicalRelationship,
    TechnicalParameter,
    to_dict,
)

from common.models.semantic_models import (
    SemanticAction,
    SemanticConcept,
    SemanticModel,
    SemanticParameter,
    SemanticRelation,
)

from common.models.operational_models import OperationalProposal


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

        concept = SemanticConcept(
            concept_id="presentation",
            name="Presentation",
            description="A presentation document.",
            category="document",
            evidence=(evidence,),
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
            technical_member_refs=("create-presentation",),
            evidence=(evidence,),
        )

        relation = SemanticRelation(
            relation_id="creates-presentation",
            source_id="create-presentation",
            target_id="presentation",
            relation_type="produces",
            evidence=(evidence,),
        )

        return SemanticModel(
            domain_id="powerpoint",
            generated_at="2026-12-22T10:00:00Z",
            concepts=(concept,),
            actions=(action,),
            relations=(relation,),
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
            technical_member_refs=("create-presentation",),
            preconditions=("Source content is available.",),
            effects=("A presentation file is created.",),
            authorization_requirements=("Write access to destination.",),
            verification_criteria=("Output file exists.",),
            evidence=(evidence,),
        )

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

if __name__ == "__main__":
    unittest.main()
