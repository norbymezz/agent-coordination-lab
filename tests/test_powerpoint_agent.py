"""Unit tests for PowerPoint payload validation and slide text formatting."""

import unittest

from agents.powerpoint_agent.main import build_body_text, validate_slide_content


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
            validate_slide_content({
                "title": "Título", "summary": "Resumen", "key_points": [1]
            })

    def test_rejects_empty_body(self) -> None:
        with self.assertRaisesRegex(ValueError, "summary or at least one"):
            validate_slide_content({
                "title": "Título", "summary": " ", "key_points": []
            })

    def test_builds_body_text(self) -> None:
        content = validate_slide_content({
            "title": "Título",
            "summary": "Resumen.",
            "key_points": ["Uno.", "Dos."],
        })
        self.assertEqual(build_body_text(content), "Resumen.\n\n• Uno.\n• Dos.")

    def test_builds_body_with_points_only(self) -> None:
        content = validate_slide_content({
            "title": "Título", "summary": "", "key_points": ["Uno."]
        })
        self.assertEqual(build_body_text(content), "• Uno.")


if __name__ == "__main__":
    unittest.main()
