"""PowerPoint agent: create one slide from structured JSON content."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from shared.http_server import run_json_server
from shared.models import SlideContent


def read_json_file(file_path: str | Path) -> Any:
    """Read JSON encoded as UTF-8 or BOM-marked UTF-16."""
    raw = Path(file_path).read_bytes()
    text = raw.decode("utf-16") if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else raw.decode("utf-8-sig")
    return json.loads(text)


def validate_slide_content(value: Any) -> SlideContent:
    """Validate and normalize the JSON payload before starting PowerPoint."""
    if not isinstance(value, dict):
        raise ValueError("Slide content must be a JSON object.")
    title = value.get("title")
    summary = value.get("summary")
    key_points = value.get("key_points")
    if not isinstance(title, str) or not title.strip():
        raise ValueError("'title' must be a non-empty string.")
    if not isinstance(summary, str):
        raise ValueError("'summary' must be a string.")
    if not isinstance(key_points, list) or not all(isinstance(point, str) for point in key_points):
        raise ValueError("'key_points' must be a list of strings.")
    normalized_points = [point.strip() for point in key_points if point.strip()]
    if not summary.strip() and not normalized_points:
        raise ValueError("Slide content must include a summary or at least one key point.")
    return {"title": title.strip(), "summary": summary.strip(), "key_points": normalized_points}


def build_body_text(content: SlideContent) -> str:
    """Build the exact body text to be inserted into the slide."""
    sections: list[str] = []
    if content["summary"]:
        sections.append(content["summary"])
    if content["key_points"]:
        sections.append("\n".join(f"• {point}" for point in content["key_points"]))
    return "\n\n".join(sections)


def create_powerpoint_slide(content: SlideContent, output_path: str | Path) -> dict[str, Any]:
    """Create and save one slide using an isolated PowerPoint COM instance."""
    target = Path(output_path).expanduser().resolve()
    if target.suffix.lower() != ".pptx":
        raise ValueError("Output path must have a .pptx extension.")
    if target.exists():
        raise FileExistsError(f"Output file already exists: {target}. Choose a different path; existing files are not overwritten.")
    target.parent.mkdir(parents=True, exist_ok=True)

    try:
        import pythoncom
        import win32com.client
    except ImportError as exc:
        raise RuntimeError("PowerPoint automation requires pywin32. Install requirements.txt.") from exc

    pythoncom.CoInitialize()
    application = None
    presentation = None
    try:
        application = win32com.client.DispatchEx("PowerPoint.Application")
        application.Visible = True
        presentation = application.Presentations.Add()
        slide = presentation.Slides.Add(1, 2)  # ppLayoutText
        slide.Shapes.Placeholders(1).TextFrame.TextRange.Text = content["title"]
        body_text = build_body_text(content)
        slide.Shapes.Placeholders(2).TextFrame.TextRange.Text = body_text
        presentation.SaveAs(str(target), 24)  # ppSaveAsOpenXMLPresentation
        return {
            "status": "success",
            "message": "PowerPoint slide created and saved.",
            "output_path": str(target),
            "slide_index": int(slide.SlideIndex),
            "title": content["title"],
            "body_text": body_text,
        }
    except Exception:
        if presentation is not None:
            try:
                presentation.Close()
            except Exception:
                pass
        if application is not None:
            try:
                application.Quit()
            except Exception:
                pass
        raise
    finally:
        pythoncom.CoUninitialize()


def handle_create_request(payload: dict[str, Any]) -> dict[str, Any]:
    """HTTP adapter for a structured slide creation request."""
    content = validate_slide_content(payload.get("content"))
    output_path = payload.get("output_path")
    if not isinstance(output_path, str) or not output_path.strip():
        raise ValueError("'output_path' must be a non-empty string.")
    return create_powerpoint_slide(content, output_path)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the PowerPoint agent.")
    parser.add_argument("input_json", nargs="?", type=Path, help="JSON file with slide content (CLI mode)")
    parser.add_argument("--output", type=Path, help="Destination .pptx file (CLI mode)")
    parser.add_argument("--serve", action="store_true", help="Run as a local HTTP agent")
    parser.add_argument("--host", default="127.0.0.1", help="HTTP bind address")
    parser.add_argument("--port", type=int, default=8766, help="HTTP port")
    args = parser.parse_args()

    if args.serve:
        run_json_server(args.host, args.port, {"/create": handle_create_request}, "PowerPoint Agent")
        return 0
    if args.input_json is None or args.output is None:
        parser.error("input_json and --output are required unless --serve is used")

    try:
        content = validate_slide_content(read_json_file(args.input_json))
        result = create_powerpoint_slide(content, args.output)
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError, RuntimeError) as exc:
        print(json.dumps({"status": "error", "message": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1
    except Exception as exc:
        print(json.dumps({"status": "error", "message": f"PowerPoint automation failed: {exc}"}, ensure_ascii=False), file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
