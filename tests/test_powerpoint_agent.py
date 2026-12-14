"""Unit tests for PowerPoint payload validation and slide text formatting."""

import json
import tempfile
import unittest
from pathlib import Path

from agents.powerpoint_agent.main import (
    build_body_text,
    create_powerpoint_slide,
    read_json_file,
    validate_slide_content,
)


class ReadJsonFileTests(unittest.TestCase):
    def test_reads_utf8_json(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "content.json"
            path.write_text(json.dumps({"title": "Título"}, ensure_ascii=False), encoding="utf-8")
            self.assertEqual(read_json_file(path), {"title": "Título"})

    def test_reads_utf8_bom_json(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "content.json"
            path.write_text(json.dumps({"title": "Título"}, ensure_ascii=False), encoding="utf-8-sig")
            self.assertEqual(read_json_file(path), {"title": "Título"})

    def test_reads_powershell_utf16_json(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "content.json"
            path.write_bytes(json.dumps({"title": "Título"}, ensure_ascii=False).encode("utf-16"))
            self.assertEqual(read_json_file(path), {"title": "Título"})


class ValidateSlideContentTests(unittest.TestCase):
    def test_validates_and_normalizes_payload(self) -> None:
        result = validate_slide_content({
            "title": "  Informe  ",
            "summary": "  Resumen. ",
            "key_points": [" Punto uno. ", "", "Punto dos."],
        })
        self.assertEqual(result, {
            "title": "Informe",
            "summary": "Resumen.",
            "key_points": ["Punto uno.", "Punto dos."],
        })

    def test_rejects_non_object_payload(self) -> None:
        with self.assertRaisesRegex(ValueError, "JSON object"):
            validate_slide_content(["not", "an", "object"])

    def test_rejects_missing_title(self) -> None:
        with self.assertRaisesRegex(ValueError, "title"):
            validate_slide_content({"summary": "Texto", "key_points": []})

    def test_rejects_invalid_key_points(self) -> None:
        with self.assertRaisesRegex(ValueError, "list of strings"):
            validate_slide_content({"title": "Título", "summary": "Resumen", "key_points": [1]})

    def test_rejects_empty_body(self) -> None:
        with self.assertRaisesRegex(ValueError, "summary or at least one"):
            validate_slide_content({"title": "Título", "summary": " ", "key_points": []})

    def test_builds_body_text(self) -> None:
        content = validate_slide_content({"title": "Título", "summary": "Resumen.", "key_points": ["Uno.", "Dos."]})
        self.assertEqual(build_body_text(content), "Resumen.\n\n• Uno.\n• Dos.")

    def test_builds_body_with_points_only(self) -> None:
        content = validate_slide_content({"title": "Título", "summary": "", "key_points": ["Uno."]})
        self.assertEqual(build_body_text(content), "• Uno.")

    def test_refuses_to_overwrite_existing_presentation(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "existing.pptx"
            target.write_bytes(b"keep this file")
            content = {"title": "Title", "summary": "Summary", "key_points": []}
            with self.assertRaisesRegex(FileExistsError, "not overwritten"):
                create_powerpoint_slide(content, target)
            self.assertEqual(target.read_bytes(), b"keep this file")


if __name__ == "__main__":
    unittest.main()
