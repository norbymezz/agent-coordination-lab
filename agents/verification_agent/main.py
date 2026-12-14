"""Deterministically inspect a generated PowerPoint package and its slide content."""

from __future__ import annotations

import argparse
import json
import posixpath
import sys
import zipfile
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

from shared.http_server import run_json_server

_NS = {
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "rel": "http://schemas.openxmlformats.org/package/2006/relationships",
}


def _validate_expected_content(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("'expected_content' must be a JSON object.")
    title = value.get("title")
    summary = value.get("summary")
    points = value.get("key_points")
    if not isinstance(title, str) or not title.strip():
        raise ValueError("'title' must be a non-empty string.")
    if not isinstance(summary, str):
        raise ValueError("'summary' must be a string.")
    if not isinstance(points, list) or not all(isinstance(item, str) for item in points):
        raise ValueError("'key_points' must be a list of strings.")
    normalized_points = [item.strip() for item in points if item.strip()]
    if not summary.strip() and not normalized_points:
        raise ValueError("Expected slide content must include a summary or key point.")
    return {"title": title.strip(), "summary": summary.strip(), "key_points": normalized_points}


def _normalize_text(value: str) -> str:
    return " ".join(value.split())


def _shape_text(shape: ET.Element) -> str:
    paragraphs: list[str] = []
    for paragraph in shape.findall(".//a:p", _NS):
        pieces = [node.text or "" for node in paragraph.findall(".//a:t", _NS)]
        paragraphs.append("".join(pieces))
    return "\n".join(paragraphs).strip()


def _read_slide_text(package: zipfile.ZipFile, slide_path: str) -> tuple[str, str]:
    root = ET.fromstring(package.read(slide_path))
    title_parts: list[str] = []
    body_parts: list[str] = []
    for shape in root.findall(".//p:sp", _NS):
        placeholder = shape.find("./p:nvSpPr/p:nvPr/p:ph", _NS)
        placeholder_type = placeholder.get("type", "obj") if placeholder is not None else ""
        text = _shape_text(shape)
        if not text:
            continue
        if placeholder_type in {"title", "ctrTitle"}:
            title_parts.append(text)
        elif placeholder_type in {"body", "obj", "subTitle"}:
            body_parts.append(text)
    return "\n".join(title_parts).strip(), "\n".join(body_parts).strip()


def verify_powerpoint_file(output_path: str | Path, expected_content: Any) -> dict[str, Any]:
    """Verify package integrity, slide count, title, and body against expected content."""
    expected = _validate_expected_content(expected_content)
    path = Path(output_path).expanduser().resolve()
    checks = {
        "file_exists": path.is_file(),
        "zip_integrity": False,
        "presentation_structure": False,
        "slide_count": False,
        "title": False,
        "body": False,
    }
    errors: list[str] = []
    actual_title = ""
    actual_body = ""

    if not checks["file_exists"]:
        errors.append(f"PowerPoint file does not exist: {path}")
        return {"status": "success", "valid": False, "output_path": str(path),
                "checks": checks, "actual": {"title": actual_title, "body": actual_body}, "errors": errors}

    try:
        with zipfile.ZipFile(path, "r") as package:
            bad_member = package.testzip()
            checks["zip_integrity"] = bad_member is None
            if bad_member is not None:
                errors.append(f"Corrupt ZIP member: {bad_member}")

            required = {"[Content_Types].xml", "ppt/presentation.xml", "ppt/_rels/presentation.xml.rels"}
            names = set(package.namelist())
            missing = sorted(required - names)
            if missing:
                errors.append(f"Missing required PowerPoint package parts: {', '.join(missing)}")
            else:
                presentation = ET.fromstring(package.read("ppt/presentation.xml"))
                relationships = ET.fromstring(package.read("ppt/_rels/presentation.xml.rels"))
                relation_targets = {
                    rel.get("Id"): rel.get("Target")
                    for rel in relationships.findall("rel:Relationship", _NS)
                }
                slide_ids = presentation.findall(".//p:sldId", _NS)
                slide_paths: list[str] = []
                for slide_id in slide_ids:
                    relation_id = slide_id.get(f"{{{_NS['r']}}}id")
                    target = relation_targets.get(relation_id)
                    if not target:
                        continue
                    slide_paths.append(posixpath.normpath(posixpath.join("ppt", target)))
                checks["presentation_structure"] = len(slide_paths) == len(slide_ids) and bool(slide_paths)
                checks["slide_count"] = len(slide_ids) == 1
                if not checks["presentation_structure"]:
                    errors.append("Presentation contains an unresolved or missing slide relationship.")
                if not checks["slide_count"]:
                    errors.append(f"Expected exactly one slide; found {len(slide_ids)}.")

                if checks["presentation_structure"] and checks["slide_count"]:
                    actual_title, actual_body = _read_slide_text(package, slide_paths[0])
                    checks["title"] = _normalize_text(actual_title) == _normalize_text(expected["title"])
                    expected_body_parts = []
                    if expected["summary"]:
                        expected_body_parts.append(expected["summary"])
                    if expected["key_points"]:
                        expected_body_parts.append("\n".join(f"• {point}" for point in expected["key_points"]))
                    expected_body = "\n\n".join(expected_body_parts)
                    checks["body"] = _normalize_text(actual_body) == _normalize_text(expected_body)
                    if not checks["title"]:
                        errors.append("Slide title does not match the expected title.")
                    if not checks["body"]:
                        errors.append("Slide body does not match the expected summary and key points.")
    except (zipfile.BadZipFile, ET.ParseError, KeyError, OSError) as exc:
        errors.append(f"Could not inspect PowerPoint package: {exc}")

    valid = all(checks.values())
    return {
        "status": "success",
        "valid": valid,
        "output_path": str(path),
        "checks": checks,
        "actual": {"title": actual_title, "body": actual_body},
        "errors": errors,
    }


def handle_verify_request(payload: dict[str, Any]) -> dict[str, Any]:
    output_path = payload.get("output_path")
    if not isinstance(output_path, str) or not output_path.strip():
        raise ValueError("'output_path' must be a non-empty string.")
    return verify_powerpoint_file(output_path, payload.get("expected_content"))


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the deterministic PowerPoint verification agent.")
    parser.add_argument("input_json", nargs="?", type=Path, help="JSON file with output_path and expected_content")
    parser.add_argument("--serve", action="store_true", help="Run as a local HTTP agent")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8767)
    args = parser.parse_args()

    if args.serve:
        run_json_server(args.host, args.port, {"/verify": handle_verify_request}, "Verification Agent")
        return 0
    if args.input_json is None:
        parser.error("input_json is required unless --serve is used")
    try:
        payload = json.loads(args.input_json.read_text(encoding="utf-8-sig"))
        if not isinstance(payload, dict):
            raise ValueError("Input JSON must be an object.")
        result = handle_verify_request(payload)
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
        print(json.dumps({"status": "error", "message": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["valid"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
