import unittest
import json
import sys
from pathlib import Path

sys.path.insert(
    0,
    str(Path(__file__).resolve().parents[2])
)

from common.models.semantic_models import (
    SemanticAction,
    SemanticConcept,
    SemanticInterpretationRule,
    SemanticModel,
    SemanticParameter,
    SemanticRelation,
)

from common.models.domain_models import (
    EvidenceReference,
    SourceReference,
    TechnicalEntity,
    TechnicalMember,
    TechnicalMemberReference,
    TechnicalModel,
    TechnicalRelationship,
    to_json,
)


class SemanticModelTests(unittest.TestCase):

    def create_model(self):
        concept = SemanticConcept(
            concept_id="presentation",
            name="Presentación",
            description="Documento compuesto por diapositivas.",
            category="document",
        )

        action = SemanticAction(
            action_id="create_presentation",
            name="Crear presentación",
            description="Genera una presentación a partir de contenido.",
            parameters=(
                SemanticParameter(
                    parameter_id="output_path",
                    name="Destino",
                    description="Ruta donde guardar la presentación.",
                    value_type="file_path",
                    required=True,
                ),
            ),
            output_concept_ids=("presentation",),
            technical_entity_refs=("presentation",),
            technical_member_refs=(
                TechnicalMemberReference(
                    entity_id="presentation",
                    member_id="presentations_add",
                ),
            ),
        )

        return SemanticModel(
            domain_id="powerpoint",
            generated_at="2026-12-22T10:00:00Z",
            concepts=(concept,),
            actions=(action,),
        )

    def create_filesystem_models(self):
        source = SourceReference(
            source_id="filesystem-root",
            uri="file:///workspace",
            title="Filesystem root",
        )

        directory = TechnicalEntity(
            entity_id="directory-1",
            name="workspace",
            kind="directory",
        )

        file = TechnicalEntity(
            entity_id="file-1",
            name="example.txt",
            kind="file",
        )

        technical_relationship = TechnicalRelationship(
            relationship_id="contains-1",
            source_entity_id="directory-1",
            target_entity_id="file-1",
            relationship_type="contains",
        )

        technical_model = TechnicalModel(
            domain_id="filesystem",
            generated_at="2026-12-22T10:00:00Z",
            sources=(source,),
            entities=(directory, file),
            relationships=(technical_relationship,),
        )

        directory_rule = SemanticInterpretationRule(
            rule_id="filesystem.directory.v1",
            description=(
                "A technical entity with kind 'directory' "
                "is interpreted as Directory."
            ),
        )

        file_rule = SemanticInterpretationRule(
            rule_id="filesystem.file.v1",
            description=(
                "A technical entity with kind 'file' "
                "is interpreted as File."
            ),
        )

        contains_rule = SemanticInterpretationRule(
            rule_id="filesystem.contains.v1",
            description=(
                "A technical relationship with type 'contains' "
                "is interpreted as contains."
            ),
        )

        directory_concept = SemanticConcept(
            concept_id="Directory",
            name="Directory",
            description="A filesystem directory.",
            category="filesystem_object",
            technical_entity_refs=("directory-1",),
            interpretation_rule_refs=("filesystem.directory.v1",),
        )

        file_concept = SemanticConcept(
            concept_id="File",
            name="File",
            description="A filesystem file.",
            category="filesystem_object",
            technical_entity_refs=("file-1",),
            interpretation_rule_refs=("filesystem.file.v1",),
        )

        contains_relation = SemanticRelation(
            relation_id="directory-contains-file",
            source_id="Directory",
            target_id="File",
            relation_type="contains",
            technical_relationship_refs=("contains-1",),
            interpretation_rule_refs=("filesystem.contains.v1",),
        )

        semantic_model = SemanticModel(
            domain_id="filesystem",
            generated_at="2026-12-22T10:00:00Z",
            concepts=(directory_concept, file_concept),
            relations=(contains_relation,),
            interpretation_rules=(
                directory_rule,
                file_rule,
                contains_rule,
            ),
        )

        return technical_model, semantic_model

    def test_model_creation(self):
        model = self.create_model()

        self.assertEqual(model.domain_id, "powerpoint")
        self.assertEqual(len(model.concepts), 1)
        self.assertEqual(len(model.actions), 1)

    def test_validate_against_accepts_consistent_models(self):
        technical_model, semantic_model = (
            self.create_filesystem_models()
        )

        semantic_model.validate_against(technical_model)

    def test_validate_against_rejects_unknown_technical_entity(self):
        technical_model, semantic_model = (
            self.create_filesystem_models()
        )

        invalid_directory = SemanticConcept(
            concept_id="Directory",
            name="Directory",
            description="A filesystem directory.",
            category="filesystem_object",
            technical_entity_refs=("missing-directory",),
            interpretation_rule_refs=("filesystem.directory.v1",),
        )

        invalid_semantic_model = SemanticModel(
            domain_id="filesystem",
            generated_at="2026-12-22T10:00:00Z",
            concepts=(
                invalid_directory,
                semantic_model.concepts[1],
            ),
            relations=semantic_model.relations,
            interpretation_rules=semantic_model.interpretation_rules,
        )

        with self.assertRaisesRegex(
            ValueError,
            "Unknown technical entity",
        ):
            invalid_semantic_model.validate_against(technical_model)

    def test_validate_against_rejects_mismatched_relationship_endpoints(self):
        technical_model, semantic_model = (
            self.create_filesystem_models()
        )

        invalid_relation = SemanticRelation(
            relation_id="directory-contains-directory",
            source_id="Directory",
            target_id="Directory",
            relation_type="contains",
            technical_relationship_refs=("contains-1",),
            interpretation_rule_refs=("filesystem.contains.v1",),
        )

        invalid_semantic_model = SemanticModel(
            domain_id="filesystem",
            generated_at="2026-12-22T10:00:00Z",
            concepts=semantic_model.concepts,
            relations=(invalid_relation,),
            interpretation_rules=semantic_model.interpretation_rules,
        )

        with self.assertRaisesRegex(
            ValueError,
            "Technical relationship target does not match",
        ):
            invalid_semantic_model.validate_against(technical_model)

    def test_validate_against_rejects_unknown_technical_relationship(self):
        technical_model, semantic_model = (
            self.create_filesystem_models()
        )

        invalid_relation = SemanticRelation(
            relation_id="directory-contains-file",
            source_id="Directory",
            target_id="File",
            relation_type="contains",
            technical_relationship_refs=("missing-relationship",),
            interpretation_rule_refs=("filesystem.contains.v1",),
        )

        invalid_semantic_model = SemanticModel(
            domain_id="filesystem",
            generated_at="2026-12-22T10:00:00Z",
            concepts=semantic_model.concepts,
            relations=(invalid_relation,),
            interpretation_rules=semantic_model.interpretation_rules,
        )

        with self.assertRaisesRegex(
            ValueError,
            "Unknown technical relationship",
        ):
            invalid_semantic_model.validate_against(technical_model)

    def test_validate_against_rejects_different_domains(self):
        technical_model, semantic_model = (
            self.create_filesystem_models()
        )

        incompatible_technical_model = TechnicalModel(
            domain_id="powerpoint",
            generated_at=technical_model.generated_at,
            sources=technical_model.sources,
            entities=technical_model.entities,
            relationships=technical_model.relationships,
        )

        with self.assertRaisesRegex(
            ValueError,
            "domain",
        ):
            semantic_model.validate_against(
                incompatible_technical_model
            )

    def test_validate_against_rejects_unknown_evidence_source(self):
        technical_model, semantic_model = (
            self.create_filesystem_models()
        )

        invalid_directory = SemanticConcept(
            concept_id="Directory",
            name="Directory",
            description="A filesystem directory.",
            category="filesystem_object",
            evidence=(
                EvidenceReference(
                    source_id="missing-source",
                    locator="directory-1",
                ),
            ),
            technical_entity_refs=("directory-1",),
            interpretation_rule_refs=("filesystem.directory.v1",),
        )

        invalid_semantic_model = SemanticModel(
            domain_id="filesystem",
            generated_at="2026-12-22T10:00:00Z",
            concepts=(
                invalid_directory,
                semantic_model.concepts[1],
            ),
            relations=semantic_model.relations,
            interpretation_rules=semantic_model.interpretation_rules,
        )

        with self.assertRaisesRegex(
            ValueError,
            "Unknown evidence source",
        ):
            invalid_semantic_model.validate_against(technical_model)

    def test_validate_against_accepts_valid_evidence_sources(self):
        technical_model, semantic_model = (
            self.create_filesystem_models()
        )

        valid_evidence = EvidenceReference(
            source_id="filesystem-root",
            locator="directory-1",
        )

        directory = SemanticConcept(
            concept_id="Directory",
            name="Directory",
            description="A filesystem directory.",
            category="filesystem_object",
            evidence=(valid_evidence,),
            technical_entity_refs=("directory-1",),
            interpretation_rule_refs=("filesystem.directory.v1",),
        )

        valid_semantic_model = SemanticModel(
            domain_id="filesystem",
            generated_at="2026-12-22T10:00:00Z",
            concepts=(
                directory,
                semantic_model.concepts[1],
            ),
            relations=semantic_model.relations,
            interpretation_rules=semantic_model.interpretation_rules,
        )

        valid_semantic_model.validate_against(technical_model)

    def test_validate_against_rejects_invalid_technical_model_type(self):
        _, semantic_model = self.create_filesystem_models()

        with self.assertRaisesRegex(
            TypeError,
            "TechnicalModel",
        ):
            semantic_model.validate_against({})

    def test_model_rejects_unknown_interpretation_rule(self):
        with self.assertRaisesRegex(
            ValueError,
            "Unknown interpretation rule referenced",
        ):
            SemanticModel(
                domain_id="filesystem",
                generated_at="2026-12-22T10:00:00Z",
                concepts=(
                    SemanticConcept(
                        concept_id="Directory",
                        name="Directory",
                        description="A filesystem directory.",
                        category="filesystem_object",
                        technical_entity_refs=("directory-1",),
                        interpretation_rule_refs=("missing.rule",),
                    ),
                ),
            )

    def test_action_can_reference_multiple_technical_members(self):
        action = SemanticAction(
            action_id="create_presentation",
            name="Crear presentación",
            description="Genera una presentación.",
            technical_member_refs=(
                TechnicalMemberReference(
                    entity_id="presentation",
                    member_id="presentations_add",
                ),
                TechnicalMemberReference(
                    entity_id="presentation",
                    member_id="slides_add",
                ),
                TechnicalMemberReference(
                    entity_id="presentation",
                    member_id="shapes_add_textbox",
                ),
            ),
        )

        self.assertEqual(len(action.technical_member_refs), 3)

    def test_action_references_existing_concepts(self):
        model = self.create_model()

        self.assertIn(
            "presentation",
            model.actions[0].output_concept_ids,
        )

    def test_unknown_concept_reference_is_rejected(self):
        action = SemanticAction(
            action_id="create_presentation",
            name="Crear presentación",
            description="Genera una presentación.",
            output_concept_ids=("unknown_concept",),
        )

        with self.assertRaises(ValueError):
            SemanticModel(
                domain_id="powerpoint",
                generated_at="2026-12-22T10:00:00Z",
                actions=(action,),
            )

    def test_duplicate_action_ids_are_rejected(self):
        model = self.create_model()
        action = model.actions[0]

        with self.assertRaises(ValueError):
            SemanticModel(
                domain_id="powerpoint",
                generated_at="2026-12-22T10:00:00Z",
                concepts=model.concepts,
                actions=(action, action),
            )

    def test_unknown_relation_target_is_rejected(self):
        relation = SemanticRelation(
            relation_id="relation-1",
            source_id="create_presentation",
            target_id="unknown",
            relation_type="uses",
        )

        with self.assertRaises(ValueError):
            SemanticModel(
                domain_id="powerpoint",
                generated_at="2026-12-22T10:00:00Z",
                actions=(
                    SemanticAction(
                        action_id="create_presentation",
                        name="Crear presentación",
                        description="Genera una presentación.",
                    ),
                ),
                relations=(relation,),
            )

    def test_json_serialization(self):
        model = self.create_model()

        data = json.loads(to_json(model))

        self.assertEqual(
            data["actions"][0]["action_id"],
            "create_presentation",
        )
        self.assertEqual(
            data["actions"][0]["parameters"][0]["name"],
            "Destino",
        )

    def test_duplicate_concept_ids_are_rejected(self):
        concept = SemanticConcept(
            concept_id="presentation",
            name="Presentación",
            description="Documento.",
            category="document",
        )

        with self.assertRaises(ValueError):
            SemanticModel(
                domain_id="powerpoint",
                generated_at="2026-12-22T10:00:00Z",
                concepts=(concept, concept),
            )

    def test_concept_and_action_id_collision_is_rejected(self):
        concept = SemanticConcept(
            concept_id="create",
            name="Creación",
            description="Acción de creación.",
            category="action",
        )
        action = SemanticAction(
            action_id="create",
            name="Crear",
            description="Crea un objeto.",
        )

        with self.assertRaises(ValueError):
            SemanticModel(
                domain_id="powerpoint",
                generated_at="2026-12-22T10:00:00Z",
                concepts=(concept,),
                actions=(action,),
            )

    def test_duplicate_parameter_ids_are_rejected(self):
        parameters = (
            SemanticParameter(
                parameter_id="path",
                name="Ruta",
                description="Primera ruta.",
            ),
            SemanticParameter(
                parameter_id="path",
                name="Destino",
                description="Segunda ruta.",
            ),
        )

        with self.assertRaises(ValueError):
            SemanticAction(
                action_id="create",
                name="Crear",
                description="Crea un objeto.",
                parameters=parameters,
            )

    def test_list_collections_are_normalized_to_tuples(self):
        parameter = SemanticParameter(
            parameter_id="path",
            name="Ruta",
            description="Ruta de destino.",
        )
        action = SemanticAction(
            action_id="create",
            name="Crear",
            description="Crea un objeto.",
            parameters=[parameter],
            input_concept_ids=["source"],
            technical_member_refs=[
                TechnicalMemberReference(
                    entity_id="entity-1",
                    member_id="member",
                )
            ],
        )
        concept = SemanticConcept(
            concept_id="source",
            name="Origen",
            description="Objeto de origen.",
            category="document",
        )
        model = SemanticModel(
            domain_id="powerpoint",
            generated_at="2026-12-22T10:00:00Z",
            concepts=[concept],
            actions=[action],
        )

        self.assertIsInstance(model.concepts, tuple)
        self.assertIsInstance(model.actions, tuple)
        self.assertIsInstance(action.parameters, tuple)
        self.assertIsInstance(action.input_concept_ids, tuple)
        self.assertIsInstance(action.technical_member_refs, tuple)

    def test_invalid_collection_element_type_is_rejected(self):
        with self.assertRaises(TypeError):
            SemanticModel(
                domain_id="powerpoint",
                generated_at="2026-12-22T10:00:00Z",
                concepts=["not-a-concept"],
            )

    def test_empty_required_fields_are_rejected(self):
        with self.assertRaises(ValueError):
            SemanticConcept(
                concept_id="",
                name="Presentación",
                description="Documento.",
                category="document",
            )

        with self.assertRaises(ValueError):
            SemanticModel(
                domain_id="",
                generated_at="2026-12-22T10:00:00Z",
            )

    def test_empty_schema_version_is_rejected(self):
        with self.assertRaises(ValueError):
            SemanticModel(
                domain_id="powerpoint",
                generated_at="2026-12-22T10:00:00Z",
                schema_version="",
            )

    def test_validate_against_accepts_member_from_referenced_entity(self):
        source = SourceReference(
            source_id="source",
            uri="file:///workspace",
            title="Source",
        )

        entity = TechnicalEntity(
            entity_id="entity-1",
            name="Presentation",
            kind="class",
            members=(
                TechnicalMember(
                    member_id="save",
                    name="Save",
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
            action_id="save_presentation",
            name="Save presentation",
            description="Saves a presentation.",
            technical_entity_refs=("entity-1",),
            technical_member_refs=(
                TechnicalMemberReference(
                    entity_id="entity-1",
                    member_id="save",
                ),
            ),
        )

        semantic_model = SemanticModel(
            domain_id="powerpoint",
            generated_at="2026-12-22T10:00:00Z",
            actions=(action,),
        )

        semantic_model.validate_against(technical_model)

    def test_validate_against_rejects_unknown_technical_member(self):
        source = SourceReference(
            source_id="source",
            uri="file:///workspace",
            title="Source",
        )

        entity = TechnicalEntity(
            entity_id="entity-1",
            name="Presentation",
            kind="class",
            members=(
                TechnicalMember(
                    member_id="save",
                    name="Save",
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
            action_id="save_presentation",
            name="Save presentation",
            description="Saves a presentation.",
            technical_entity_refs=("entity-1",),
            technical_member_refs=(
                TechnicalMemberReference(
                    entity_id="entity-1",
                    member_id="missing-member",
                ),
            ),
        )

        semantic_model = SemanticModel(
            domain_id="powerpoint",
            generated_at="2026-12-22T10:00:00Z",
            actions=(action,),
        )

        with self.assertRaisesRegex(
            ValueError,
            "Unknown technical member referenced by action",
        ):
            semantic_model.validate_against(technical_model)

    def test_validate_against_rejects_member_from_unreferenced_entity(self):
        source = SourceReference(
            source_id="source",
            uri="file:///workspace",
            title="Source",
        )

        entity_1 = TechnicalEntity(
            entity_id="entity-1",
            name="Presentation",
            kind="class",
        )

        entity_2 = TechnicalEntity(
            entity_id="entity-2",
            name="Slide",
            kind="class",
            members=(
                TechnicalMember(
                    member_id="save",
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

        action = SemanticAction(
            action_id="save_presentation",
            name="Save presentation",
            description="Saves a presentation.",
            technical_entity_refs=("entity-1",),
            technical_member_refs=(
                TechnicalMemberReference(
                    entity_id="entity-2",
                    member_id="save",
                ),
            ),
        )

        semantic_model = SemanticModel(
            domain_id="powerpoint",
            generated_at="2026-12-22T10:00:00Z",
            actions=(action,),
        )

        with self.assertRaisesRegex(
            ValueError,
            "Technical member entity is not referenced by action",
        ):
            semantic_model.validate_against(technical_model)

    def test_validate_against_rejects_ambiguous_technical_member(self):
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
                    member_id="save",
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
                    member_id="save",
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

        action = SemanticAction(
            action_id="save",
            name="Save",
            description="Save an object.",
            technical_entity_refs=("entity-1", "entity-2"),
            technical_member_refs=(
                TechnicalMemberReference(
                    entity_id="entity-1",
                    member_id="save",
                ),
            ),
        )

        semantic_model = SemanticModel(
            domain_id="powerpoint",
            generated_at="2026-12-22T10:00:00Z",
            actions=(action,),
        )

        semantic_model.validate_against(technical_model)

if __name__ == "__main__":
    unittest.main()
