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
    SemanticModel,
    SemanticParameter,
    SemanticRelation,
)

from common.models.domain_models import to_json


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
            technical_member_refs=("presentations_add",),
        )

        return SemanticModel(
            domain_id="powerpoint",
            generated_at="2026-12-22T10:00:00Z",
            concepts=(concept,),
            actions=(action,),
        )

    def test_model_creation(self):
        model = self.create_model()

        self.assertEqual(model.domain_id, "powerpoint")
        self.assertEqual(len(model.concepts), 1)
        self.assertEqual(len(model.actions), 1)

    def test_action_can_reference_multiple_technical_members(self):
        action = SemanticAction(
            action_id="create_presentation",
            name="Crear presentación",
            description="Genera una presentación.",
            technical_member_refs=(
                "presentations_add",
                "slides_add",
                "shapes_add_textbox",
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
            technical_member_refs=["member"],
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

if __name__ == "__main__":
    unittest.main()
