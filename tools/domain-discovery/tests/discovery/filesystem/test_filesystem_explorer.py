
import json
import sys
import tempfile
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator
from referencing import Registry, Resource

sys.path.insert(
    0,
    str(Path(__file__).resolve().parents[3]),
)

PROJECT_DIR = Path(__file__).resolve().parents[3]
DISCOVERY_DIR = PROJECT_DIR / "discovery"
SCHEMA_DIR = PROJECT_DIR / "common" / "schemas"

sys.path.insert(0, str(PROJECT_DIR))
sys.path.insert(0, str(DISCOVERY_DIR))

from common.models.domain_models import to_dict

from filesystem.explorer.filesystem_explorer import (
    explore_filesystem,
)


def load_json(filename):
    with (SCHEMA_DIR / filename).open(
        "r",
        encoding="utf-8",
    ) as file:
        return json.load(file)


class FileSystemExplorerTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        common_schema = load_json("common.schema.json")
        cls.technical_schema = load_json(
            "technical-model.schema.json"
        )

        cls.registry = Registry().with_resource(
            common_schema["$id"],
            Resource.from_contents(common_schema),
        )

        Draft202012Validator.check_schema(cls.technical_schema)

    def create_tree(self, root):
        root.mkdir()
        (root / "example.txt").write_text(
            "content",
            encoding="utf-8",
        )

        subdirectory = root / "subdirectory"
        subdirectory.mkdir()

        (subdirectory / "nested.bin").write_bytes(b"\x00\x01")

        return root

    def validate_schema(self, model):
        validator = Draft202012Validator(
            self.technical_schema,
            registry=self.registry,
        )

        errors = list(
            validator.iter_errors(to_dict(model))
        )

        self.assertEqual(
            errors,
            [],
            "\n".join(error.message for error in errors),
        )

    def test_discovers_files_and_directories(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = self.create_tree(
                Path(temporary) / "root"
            )

            result = explore_filesystem(root)
            model = result.technical_model

            self.assertEqual(result.issues, ())
            self.assertEqual(len(model.sources), 1)

            entities_by_name = {
                entity.name: entity
                for entity in model.entities
            }

            self.assertEqual(
                entities_by_name["root"].kind,
                "directory",
            )
            self.assertEqual(
                entities_by_name["example.txt"].kind,
                "file",
            )
            self.assertEqual(
                entities_by_name["subdirectory"].kind,
                "directory",
            )
            self.assertEqual(
                entities_by_name["nested.bin"].kind,
                "file",
            )

    def test_file_attributes_and_evidence(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "root"
            self.create_tree(root)

            result = explore_filesystem(root)
            model = result.technical_model

            file_entity = next(
                entity
                for entity in model.entities
                if entity.name == "example.txt"
            )

            attributes = {
                attribute.attribute_id: attribute
                for attribute in file_entity.attributes
            }

            self.assertEqual(
                attributes["path"].value,
                str(root / "example.txt"),
            )
            self.assertEqual(
                attributes["name"].value,
                "example.txt",
            )
            self.assertEqual(
                attributes["extension"].value,
                ".txt",
            )
            self.assertEqual(
                attributes["size_bytes"].value,
                len("content"),
            )
            self.assertIn("modified_at", attributes)

            for attribute in attributes.values():
                self.assertTrue(attribute.evidence)
                self.assertEqual(
                    attribute.evidence[0].source_id,
                    model.sources[0].source_id,
                )

    def test_directory_does_not_have_file_attributes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = self.create_tree(
                Path(temporary) / "root"
            )

            result = explore_filesystem(root)

            directory = next(
                entity
                for entity in result.technical_model.entities
                if entity.name == "subdirectory"
            )

            attribute_ids = {
                attribute.attribute_id
                for attribute in directory.attributes
            }

            self.assertNotIn("extension", attribute_ids)
            self.assertNotIn("size_bytes", attribute_ids)

    def test_relationships_represent_containment(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = self.create_tree(
                Path(temporary) / "root"
            )

            model = explore_filesystem(root).technical_model

            entities = {
                entity.entity_id: entity
                for entity in model.entities
            }

            self.assertEqual(
                len(model.relationships),
                len(model.entities) - 1,
            )

            for relationship in model.relationships:
                self.assertEqual(
                    relationship.relationship_type,
                    "contains",
                )
                self.assertIn(
                    relationship.source_entity_id,
                    entities,
                )
                self.assertIn(
                    relationship.target_entity_id,
                    entities,
                )

    def test_max_depth_zero_discovers_only_root(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = self.create_tree(
                Path(temporary) / "root"
            )

            result = explore_filesystem(
                root,
                max_depth=0,
            )

            self.assertEqual(
                len(result.technical_model.entities),
                1,
            )
            self.assertEqual(result.issues, ())

    def test_max_depth_one_discovers_direct_children(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = self.create_tree(
                Path(temporary) / "root"
            )

            result = explore_filesystem(
                root,
                max_depth=1,
            )

            names = {
                entity.name
                for entity in result.technical_model.entities
            }

            self.assertEqual(
                names,
                {"root", "example.txt", "subdirectory"},
            )

    def test_max_depth_two_discovers_nested_content(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = self.create_tree(
                Path(temporary) / "root"
            )

            result = explore_filesystem(
                root,
                max_depth=2,
            )

            names = {
                entity.name
                for entity in result.technical_model.entities
            }

            self.assertIn("nested.bin", names)

    def test_entity_and_relationship_ids_are_deterministic(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = self.create_tree(
                Path(temporary) / "root"
            )

            first = explore_filesystem(root).technical_model
            second = explore_filesystem(root).technical_model

            self.assertEqual(
                [entity.entity_id for entity in first.entities],
                [entity.entity_id for entity in second.entities],
            )

            self.assertEqual(
                [
                    relationship.relationship_id
                    for relationship in first.relationships
                ],
                [
                    relationship.relationship_id
                    for relationship in second.relationships
                ],
            )

            self.assertEqual(
                [source.source_id for source in first.sources],
                [source.source_id for source in second.sources],
            )

    def test_discovers_multiple_independent_roots(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)

            root_a = self.create_tree(base / "root_a")
            root_b = self.create_tree(base / "root_b")

            result = explore_filesystem((root_a, root_b))
            model = result.technical_model

            self.assertEqual(len(model.sources), 2)

            root_names = {
                entity.name
                for entity in model.entities
                if entity.entity_id in {
                    relationship.source_entity_id
                    for relationship in model.relationships
                } or entity.name in ("root_a", "root_b")
            }

            self.assertIn("root_a", root_names)
            self.assertIn("root_b", root_names)

    def test_rejects_nested_roots(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = self.create_tree(
                Path(temporary) / "root"
            )

            nested_root = root / "subdirectory"

            with self.assertRaisesRegex(
                ValueError,
                "Overlapping filesystem roots",
            ):
                explore_filesystem((root, nested_root))

    def test_duplicate_roots_are_processed_once(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = self.create_tree(
                Path(temporary) / "root"
            )

            result = explore_filesystem((root, root))
            model = result.technical_model

            self.assertEqual(len(model.sources), 1)

            entity_ids = [
                entity.entity_id
                for entity in model.entities
            ]

            self.assertEqual(
                len(entity_ids),
                len(set(entity_ids)),
            )

    def test_nonexistent_root_is_reported(self):
        with tempfile.TemporaryDirectory() as temporary:
            missing = Path(temporary) / "missing"

            result = explore_filesystem(missing)

            self.assertEqual(
                len(result.technical_model.entities),
                0,
            )
            self.assertEqual(len(result.issues), 1)
            self.assertEqual(
                result.issues[0].operation,
                "stat_root",
            )

    def test_file_as_root_is_reported(self):
        with tempfile.TemporaryDirectory() as temporary:
            file_path = Path(temporary) / "example.txt"
            file_path.write_text("content", encoding="utf-8")

            result = explore_filesystem(file_path)

            self.assertEqual(
                len(result.technical_model.entities),
                0,
            )
            self.assertEqual(len(result.issues), 1)
            self.assertEqual(
                result.issues[0].operation,
                "inspect_root",
            )

    def test_invalid_max_depth_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)

            for invalid_depth in (-1, True, 1.5):
                with self.subTest(depth=invalid_depth):
                    with self.assertRaises(ValueError):
                        explore_filesystem(
                            root,
                            max_depth=invalid_depth,
                        )

    def test_empty_roots_are_rejected(self):
        with self.assertRaises(ValueError):
            explore_filesystem(())

    def test_root_symbolic_link_is_not_followed(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            target = self.create_tree(base / "target")
            link = base / "link"

            try:
                link.symlink_to(target, target_is_directory=True)
            except (OSError, NotImplementedError):
                self.skipTest(
                    "Symbolic link creation is not available"
                )

            result = explore_filesystem(link)

            self.assertEqual(
                len(result.technical_model.entities),
                0,
            )
            self.assertEqual(len(result.issues), 1)
            self.assertEqual(
                result.issues[0].operation,
                "inspect_root",
            )

    def test_symbolic_link_entry_is_not_followed(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            root = self.create_tree(base / "root")
            target = base / "target.txt"
            target.write_text("target", encoding="utf-8")

            link = root / "link.txt"

            try:
                link.symlink_to(target)
            except (OSError, NotImplementedError):
                self.skipTest(
                    "Symbolic link creation is not available"
                )

            result = explore_filesystem(root)

            names = {
                entity.name
                for entity in result.technical_model.entities
            }

            self.assertNotIn("link.txt", names)
            self.assertTrue(
                any(
                    issue.operation == "skip_reparse_point"
                    for issue in result.issues
                )
            )

    def test_issues_can_be_serialized_to_json(self):
        with tempfile.TemporaryDirectory() as temporary:
            missing = Path(temporary) / "missing"

            result = explore_filesystem(missing)
            serialized = result.issues_to_json()

            data = json.loads(serialized)

            self.assertEqual(len(data), 1)
            self.assertEqual(
                data[0]["operation"],
                "stat_root",
            )

    def test_generated_model_matches_technical_schema(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = self.create_tree(
                Path(temporary) / "root"
            )

            model = explore_filesystem(root).technical_model

            self.validate_schema(model)

    def test_root_inside_symbolic_link_is_not_followed(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)

            target = base / "target"
            target.mkdir()

            nested = target / "nested"
            nested.mkdir()

            link = base / "link"

            try:
                link.symlink_to(target, target_is_directory=True)
            except (OSError, NotImplementedError):
                self.skipTest(
                    "Symbolic link creation is not available"
                )

            root = link / "nested"
            result = explore_filesystem(root)

            self.assertEqual(
                result.technical_model.entities,
                (),
            )
            self.assertEqual(len(result.issues), 1)
            self.assertEqual(
                result.issues[0].operation,
                "inspect_root",
            )
            self.assertIn(
                "symbolic link or reparse point",
                result.issues[0].message,
            )

if __name__ == "__main__":
    unittest.main()
