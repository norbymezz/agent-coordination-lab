"""Tests for deterministic PowerPoint package verification."""

import tempfile
import unittest
import zipfile
from pathlib import Path

from agents.verification_agent.main import verify_powerpoint_file


EXPECTED = {"title": "Report", "summary": "Summary text.", "key_points": ["First point.", "Second point."]}


def write_presentation(path: Path, title: str = "Report", body: str = "Summary text.\n\n• First point.\n• Second point.", slide_count: int = 1) -> None:
    presentation = (
        '<p:presentation xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<p:sldIdLst>' + "".join(f'<p:sldId id="{256+i}" r:id="rId{i+1}"/>' for i in range(slide_count)) +
        '</p:sldIdLst></p:presentation>'
    )
    relationships = (
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' +
        "".join(f'<Relationship Id="rId{i+1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="slides/slide{i+1}.xml"/>' for i in range(slide_count)) +
        '</Relationships>'
    )
    slide = (
        '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
        'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
        '<p:cSld><p:spTree>'
        '<p:sp><p:nvSpPr><p:nvPr><p:ph type="title"/></p:nvPr></p:nvSpPr><p:txBody><a:p><a:r><a:t>' + title + '</a:t></a:r></a:p></p:txBody></p:sp>'
        '<p:sp><p:nvSpPr><p:nvPr><p:ph type="body"/></p:nvPr></p:nvSpPr><p:txBody>' +
        "".join('<a:p><a:r><a:t>' + line + '</a:t></a:r></a:p>' for line in body.split("\n")) +
        '</p:txBody></p:sp>'
        '</p:spTree></p:cSld></p:sld>'
    )
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        archive.writestr("ppt/presentation.xml", presentation)
        archive.writestr("ppt/_rels/presentation.xml.rels", relationships)
        for index in range(slide_count):
            archive.writestr(f"ppt/slides/slide{index+1}.xml", slide)


class VerificationAgentTests(unittest.TestCase):
    def test_accepts_matching_single_slide(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "result.pptx"
            write_presentation(path)
            result = verify_powerpoint_file(path, EXPECTED)
        self.assertTrue(result["valid"])
        self.assertTrue(all(result["checks"].values()))
        self.assertEqual(result["actual"]["title"], "Report")

    def test_detects_wrong_title(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "result.pptx"
            write_presentation(path, title="Different")
            result = verify_powerpoint_file(path, EXPECTED)
        self.assertFalse(result["valid"])
        self.assertFalse(result["checks"]["title"])

    def test_detects_wrong_body(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "result.pptx"
            write_presentation(path, body="Unexpected text.")
            result = verify_powerpoint_file(path, EXPECTED)
        self.assertFalse(result["valid"])
        self.assertFalse(result["checks"]["body"])

    def test_detects_multiple_slides(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "result.pptx"
            write_presentation(path, slide_count=2)
            result = verify_powerpoint_file(path, EXPECTED)
        self.assertFalse(result["valid"])
        self.assertFalse(result["checks"]["slide_count"])

    def test_rejects_missing_file_as_invalid_result(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            result = verify_powerpoint_file(Path(directory) / "missing.pptx", EXPECTED)
        self.assertFalse(result["valid"])
        self.assertFalse(result["checks"]["file_exists"])

    def test_rejects_invalid_expected_content(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "expected_content"):
                verify_powerpoint_file(Path(directory) / "missing.pptx", None)


if __name__ == "__main__":
    unittest.main()
