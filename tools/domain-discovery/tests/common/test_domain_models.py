import unittest
import json
import sys
from pathlib import Path

sys.path.insert(
    0,
    str(Path(__file__).resolve().parents[2])
)

from common.models.domain_models import (
    SourceReference,
    EvidenceReference,
    TechnicalParameter,
    TechnicalAttribute,
    TechnicalEntity,
    TechnicalMember,
    TechnicalModel,
    TechnicalRelationship,
    to_dict,
    to_json,
)


class TechnicalModelTests(unittest.TestCase):

    def create_model(self):
        source = SourceReference(
            source_id="office-pia",
            uri="file:///powerpoint-type-library",
            title="PowerPoint Type Library",
        )

        evidence = EvidenceReference(
            source_id="office-pia",
            locator="Presentation.Slides",
        )

        member = TechnicalMember(
            member_id="slides",
            name="Slides",
            kind="property",
            value_type="Slides",
            evidence=(evidence,),
        )

        entity = TechnicalEntity(
            entity_id="presentation",
            name="Presentation",
            kind="com-interface",
            members=(member,),
        )

        return TechnicalModel(
            domain_id="powerpoint",
            generated_at="2026-12-22T10:00:00Z",
            sources=(source,),
            entities=(entity,),
        )

    def test_model_creation(self):
        model = self.create_model()

        self.assertEqual(model.domain_id, "powerpoint")
        self.assertEqual(len(model.entities), 1)

    def test_json_serialization(self):
        model = self.create_model()

        serialized = to_json(model)
        data = json.loads(serialized)

        self.assertEqual(data["domain_id"], "powerpoint")
        self.assertEqual(
            data["entities"][0]["members"][0]["name"],
            "Slides",
        )

    def test_dictionary_serialization(self):
        model = self.create_model()

        data = to_dict(model)

        self.assertIsInstance(data, dict)
        self.assertIn("relationships", data)

    def test_duplicate_entity_ids_are_rejected(self):
        model = self.create_model()
        entity = model.entities[0]

        with self.assertRaises(ValueError):
            TechnicalModel(
                domain_id="powerpoint",
                generated_at="2026-12-22T10:00:00Z",
                sources=model.sources,
                entities=(entity, entity),
            )

    def test_unknown_relationship_entity_is_rejected(self):
        model = self.create_model()

        relationship = TechnicalRelationship(
            relationship_id="relationship-1",
            source_entity_id="presentation",
            target_entity_id="unknown",
            relationship_type="contains",
        )

        with self.assertRaises(ValueError):
            TechnicalModel(
                domain_id="powerpoint",
                generated_at="2026-12-22T10:00:00Z",
                sources=model.sources,
                entities=model.entities,
                relationships=(relationship,),
            )

    def test_unknown_evidence_source_is_rejected(self):
        entity = TechnicalEntity(
            entity_id="presentation",
            name="Presentation",
            kind="com-interface",
            evidence=(
                EvidenceReference(
                    source_id="missing-source",
                    locator="somewhere",
                ),
            ),
        )

        with self.assertRaises(ValueError):
            TechnicalModel(
                domain_id="powerpoint",
                generated_at="2026-12-22T10:00:00Z",
                entities=(entity,),
            )

    def test_duplicate_member_ids_within_entity_are_rejected(self):
        member_a = TechnicalMember(
            member_id="slides",
            name="Slides",
            kind="property",
        )
        member_b = TechnicalMember(
            member_id="slides",
            name="SlideCollection",
            kind="property",
        )

        with self.assertRaises(ValueError):
            TechnicalEntity(
                entity_id="presentation",
                name="Presentation",
                kind="com-interface",
                members=(member_a, member_b),
            )

    def test_duplicate_parameter_ids_within_member_are_rejected(self):
        parameter_a = TechnicalParameter(
            parameter_id="index",
            name="Index",
        )
        parameter_b = TechnicalParameter(
            parameter_id="index",
            name="Position",
        )

        with self.assertRaises(ValueError):
            TechnicalMember(
                member_id="item",
                name="Item",
                kind="method",
                parameters=(parameter_a, parameter_b),
            )

    def test_list_collections_are_normalized_to_tuples(self):
        parameter = TechnicalParameter(
            parameter_id="index",
            name="Index",
        )
        member = TechnicalMember(
            member_id="item",
            name="Item",
            kind="method",
            parameters=[parameter],
        )
        entity = TechnicalEntity(
            entity_id="presentation",
            name="Presentation",
            kind="com-interface",
            members=[member],
        )
        model = TechnicalModel(
            domain_id="powerpoint",
            generated_at="2026-12-22T10:00:00Z",
            entities=[entity],
        )

        self.assertIsInstance(model.entities, tuple)
        self.assertIsInstance(entity.members, tuple)
        self.assertIsInstance(member.parameters, tuple)

    def test_invalid_collection_element_type_is_rejected(self):
        with self.assertRaises(TypeError):
            TechnicalEntity(
                entity_id="presentation",
                name="Presentation",
                kind="com-interface",
                members=["not-a-member"],
            )

    def test_empty_required_fields_are_rejected(self):
        with self.assertRaises(ValueError):
            SourceReference(
                source_id="",
                uri="file:///source",
                title="Source",
            )

        with self.assertRaises(ValueError):
            TechnicalModel(
                domain_id="",
                generated_at="2026-12-22T10:00:00Z",
            )

        with self.assertRaises(ValueError):
            TechnicalModel(
                domain_id="powerpoint",
                generated_at="",
            )

    def test_empty_schema_version_is_rejected(self):
        with self.assertRaises(ValueError):
            TechnicalModel(
                domain_id="powerpoint",
                generated_at="2026-12-22T10:00:00Z",
                schema_version="",
            )

    def test_relationship_com_metadata(self):
        relationship = TechnicalRelationship(
            relationship_id="relationship-1",
            source_entity_id="presentation",
            target_entity_id="presentation",
            relationship_type="implements",
            implementation_flags=["FDEFAULT", "FSOURCE"],
            source_index=10,
            implementation_index=2,
        )

        self.assertEqual(
            relationship.implementation_flags,
            ("FDEFAULT", "FSOURCE"),
        )
        self.assertEqual(relationship.source_index, 10)
        self.assertEqual(relationship.implementation_index, 2)

    def test_relationship_without_com_metadata(self):
        relationship = TechnicalRelationship(
            relationship_id="relationship-1",
            source_entity_id="presentation",
            target_entity_id="presentation",
            relationship_type="contains",
        )

        self.assertIsNone(relationship.implementation_flags)
        self.assertIsNone(relationship.source_index)
        self.assertIsNone(relationship.implementation_index)

    def test_invalid_relationship_metadata_is_rejected(self):
        with self.assertRaises(TypeError):
            TechnicalRelationship(
                relationship_id="relationship-1",
                source_entity_id="presentation",
                target_entity_id="presentation",
                relationship_type="implements",
                implementation_flags=["FDEFAULT", 123],
            )

        with self.assertRaises(TypeError):
            TechnicalRelationship(
                relationship_id="relationship-1",
                source_entity_id="presentation",
                target_entity_id="presentation",
                relationship_type="implements",
                source_index=True,
            )

        with self.assertRaises(TypeError):
            TechnicalRelationship(
                relationship_id="relationship-1",
                source_entity_id="presentation",
                target_entity_id="presentation",
                relationship_type="implements",
                implementation_index="2",
            )


    def test_technical_attribute_accepts_json_scalars(self):
        values = ("text", 42, 3.14, True, None)

        for index, value in enumerate(values):
            with self.subTest(value=value):
                attribute = TechnicalAttribute(
                    attribute_id=f"attribute-{index}",
                    name="Value",
                    value=value,
                )
                self.assertEqual(attribute.value, value)

    def test_technical_attribute_rejects_compound_values(self):
        for value in ([1, 2], {"key": "value"}, (1, 2)):
            with self.subTest(value=value):
                with self.assertRaises(TypeError):
                    TechnicalAttribute(
                        attribute_id="attribute-1",
                        name="Invalid",
                        value=value,
                    )

    def test_technical_attribute_rejects_non_finite_numbers(self):
        for value in (float("nan"), float("inf"), float("-inf")):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    TechnicalAttribute(
                        attribute_id="attribute-1",
                        name="Invalid",
                        value=value,
                    )

    def test_duplicate_attribute_ids_within_entity_are_rejected(self):
        attribute_a = TechnicalAttribute(
            attribute_id="size",
            name="Size",
            value=100,
        )
        attribute_b = TechnicalAttribute(
            attribute_id="size",
            name="Width",
            value=200,
        )

        with self.assertRaises(ValueError):
            TechnicalEntity(
                entity_id="file",
                name="File",
                kind="filesystem-file",
                attributes=(attribute_a, attribute_b),
            )

    def test_unknown_attribute_evidence_source_is_rejected(self):
        attribute = TechnicalAttribute(
            attribute_id="size",
            name="Size",
            value=100,
            evidence=(
                EvidenceReference(
                    source_id="missing-source",
                    locator="file.size",
                ),
            ),
        )

        entity = TechnicalEntity(
            entity_id="file",
            name="File",
            kind="filesystem-file",
            attributes=(attribute,),
        )

        with self.assertRaises(ValueError):
            TechnicalModel(
                domain_id="filesystem",
                generated_at="2026-12-22T10:00:00Z",
                entities=(entity,),
            )

    def test_attribute_evidence_is_validated(self):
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

        self.assertEqual(len(model.entities), 1)

    def test_attribute_collections_are_normalized_to_tuples(self):
        attribute = TechnicalAttribute(
            attribute_id="size",
            name="Size",
            value=1024,
        )
        entity = TechnicalEntity(
            entity_id="file",
            name="example.txt",
            kind="filesystem-file",
            attributes=[attribute],
        )

        self.assertIsInstance(entity.attributes, tuple)

if __name__ == "__main__":
    unittest.main()
