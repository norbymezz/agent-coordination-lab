"""PowerPoint agent: create one slide from structured JSON content.

The agent starts its own PowerPoint instance so it never modifies or closes
a presentation belonging to the user. On success, the saved presentation is
left open in PowerPoint.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from shared.models import SlideContent


def read_json_file(file_path: str | Path) -> Any:
    """Read JSON encoded as UTF-8 or BOM-marked UTF-16."""
    raw = Path(file_path).read_bytes()
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = raw.decode("utf-16")
    else:
        text = raw.decode("utf-8-sig")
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

    return {
        "title": title.strip(),
        "summary": summary.strip(),
        "key_points": normalized_points,
    }


def build_body_text(content: SlideContent) -> str:
    """Build the exact body text to be inserted into the slide."""
    sections: list[str] = []
    if content["summary"]:
        sections.append(content["summary"])
    if content["key_points"]:
        sections.append("\n".join(f"• {point}" for point in content["key_points"]))
    return "\n\n".join(sections)


def create_powerpoint_slide(content: SlideContent, output_path: str | Path) -> dict[str, Any]:
    """Create and save one slide using an isolated PowerPoint COM instance.

    Requires Windows, Microsoft PowerPoint, and pywin32. The new presentation
    is left open after a successful save.
    """
    try:
        import pythoncom
        import win32com.client
    except ImportError as exc:
        raise RuntimeError("PowerPoint automation requires pywin32. Install requirements.txt.") from exc

    target = Path(output_path).expanduser().resolve()
    if target.suffix.lower() != ".pptx":
        raise ValueError("Output path must have a .pptx extension.")
    target.parent.mkdir(parents=True, exist_ok=True)

    pythoncom.CoInitialize()
    application = None
    presentation = None
    try:
        # DispatchEx guarantees an independent PowerPoint process.
        application = win32com.client.DispatchEx("PowerPoint.Application")
        application.Visible = True
        presentation = application.Presentations.Add()
        slide = presentation.Slides.Add(1, 2)  # ppLayoutText
        slide.Shapes.Placeholders(1).TextFrame.TextRange.Text = content["title"]
        body_text = build_body_text(content)
        slide.Shapes.Placeholders(2).TextFrame.TextRange.Text = body_text
        # 24 = ppSaveAsOpenXMLPresentation (.pptx).
        presentation.SaveAs(str(target), 24)

        # Keep the saved presentation open for inspection by the user.
        return {
            "status": "success",
            "message": "PowerPoint slide created and saved.",
            "output_path": str(target),
            "slide_index": int(slide.SlideIndex),
            "title": content["title"],
            "body_text": body_text,
        }
    except Exception:
        # On failure, close only the presentation and application created here.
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


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Create a PowerPoint slide from a JSON content file."
    )
    parser.add_argument("input_json", type=Path, help="JSON file with title, summary and key_points")
    parser.add_argument("--output", required=True, type=Path, help="Destination .pptx file")
    args = parser.parse_args()

    try:
        raw_content = read_json_file(args.input_json)
        content = validate_slide_content(raw_content)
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
