"""Tests for read-only filesystem information resolution."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from coordinator.filesystem_resolution import (
    FileSystemInformationResolver,
    FileSystemResourceProvider,
)
from coordinator.information_resolution import (
    InformationRequirement,
    ResolutionContext,
)


class FileSystemResourceProviderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / "docs").mkdir()
        (self.root / "docs" / "informe.txt").write_text("informe", encoding="utf-8")
        (self.root / "docs" / "resumen.txt").write_text("resumen", encoding="utf-8")
        (self.root / "docs" / "datos.csv").write_text("a,b", encoding="utf-8")
        self.provider = FileSystemResourceProvider((str(self.root),))

    def tearDown(self):
        self.temp.cleanup()

    def test_search_is_limited_to_allowed_roots_and_extensions(self):
        requirement = InformationRequirement(
            "source", "archivo de texto", "file",
            constraints={"extensions": (".txt",)},
        )

        results = self.provider.search_files(requirement)

        self.assertEqual(
            {Path(item.resource_id).name for item in results},
            {"informe.txt", "resumen.txt"},
        )
        self.assertTrue(
            all(Path(item.resource_id).is_relative_to(self.root) for item in results)
        )

    def test_search_supports_name_and_relative_location_constraints(self):
        requirement = InformationRequirement(
            "source", "informe", "file",
            constraints={
                "extensions": (".txt",),
                "name_contains": "infor",
                "relative_path_contains": "docs",
            },
        )

        results = self.provider.search_files(requirement)

        self.assertEqual(len(results), 1)
        self.assertEqual(Path(results[0].resource_id).name, "informe.txt")

    def test_empty_roots_do_not_search_the_filesystem(self):
        provider = FileSystemResourceProvider(())
        requirement = InformationRequirement("source", "archivo", "file")

        self.assertEqual(provider.search_files(requirement), ())

    def test_rejects_non_directory_roots(self):
        file_path = self.root / "docs" / "informe.txt"
        with self.assertRaises(ValueError):
            FileSystemResourceProvider((str(file_path),))


class FileSystemInformationResolverTests(unittest.TestCase):
    def test_resolves_a_single_matching_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "source.txt"
            path.write_text("contenido", encoding="utf-8")
            requirement = InformationRequirement(
                "source", "archivo de texto", "file",
                constraints={"extensions": (".txt",)},
            )
            resolver = FileSystemInformationResolver(
                FileSystemResourceProvider((directory,))
            )

            result = resolver.resolve(
                (requirement,),
                ResolutionContext(requirements=(requirement,)),
            )

        self.assertEqual(result.status, "resolved")
        self.assertEqual(len(result.context.resolved_information), 1)
        self.assertEqual(
            result.context.resolved_information[0].value,
            str(path.resolve()),
        )
        self.assertEqual(len(result.context.candidates), 1)

    def test_returns_candidates_when_multiple_files_match(self):
        with tempfile.TemporaryDirectory() as directory:
            for name in ("first.txt", "second.txt"):
                (Path(directory) / name).write_text(name, encoding="utf-8")
            requirement = InformationRequirement(
                "source", "archivo de texto", "file",
                constraints={"extensions": (".txt",)},
            )
            resolver = FileSystemInformationResolver(
                FileSystemResourceProvider((directory,))
            )

            result = resolver.resolve(
                (requirement,),
                ResolutionContext(requirements=(requirement,)),
            )

        self.assertEqual(result.status, "ambiguous")
        self.assertEqual(len(result.context.candidates), 2)
        self.assertIn("first.txt", result.question)
        self.assertIn("second.txt", result.question)

    def test_reports_unavailable_when_no_file_matches(self):
        with tempfile.TemporaryDirectory() as directory:
            requirement = InformationRequirement(
                "source", "archivo de texto", "file",
                constraints={"extensions": (".txt",)},
            )
            resolver = FileSystemInformationResolver(
                FileSystemResourceProvider((directory,))
            )

            result = resolver.resolve(
                (requirement,),
                ResolutionContext(requirements=(requirement,)),
            )

        self.assertEqual(result.status, "unavailable")
        self.assertEqual(result.context.candidates, ())


if __name__ == "__main__":
    unittest.main()
