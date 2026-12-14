"""Unit tests for the deterministic content extraction agent."""

import tempfile
import unittest
from pathlib import Path

from agents.content_agent.main import extract_slide_content


class ExtractSlideContentTests(unittest.TestCase):
    def test_extracts_title_summary_and_bullet_points(self) -> None:
        source = """\ufeffInforme de prueba

Este es el resumen
que ocupa dos líneas.

Puntos:
- Primer punto.
- Segundo punto.
"""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "input.txt"
            path.write_text(source, encoding="utf-8")

            result = extract_slide_content(path)

        self.assertEqual(result["title"], "Informe de prueba")
        self.assertEqual(result["summary"], "Este es el resumen que ocupa dos líneas.")
        self.assertEqual(result["key_points"], ["Primer punto.", "Segundo punto."])

    def test_accepts_numbered_list_items(self) -> None:
        source = "Título\n\n1. Uno\n2) Dos\n"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "input.txt"
            path.write_text(source, encoding="utf-8")

            result = extract_slide_content(path)

        self.assertEqual(result["key_points"], ["Uno", "Dos"])

    def test_rejects_empty_file(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "empty.txt"
            path.write_text("", encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "empty"):
                extract_slide_content(path)

    def test_rejects_title_without_content(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "title.txt"
            path.write_text("Solo título", encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "no slide content"):
                extract_slide_content(path)


if __name__ == "__main__":
    unittest.main()
