"""Content agent: extract structured slide content from a UTF-8 text file."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

from shared.http_server import run_json_server
from shared.models import SlideContent


_BULLET_PATTERN = re.compile(r"^(?:[-*•]|\d+[.)])\s+(.*)$")


def extract_slide_content(file_path: str | Path) -> SlideContent:
    """Extract title, first prose paragraph, and explicitly marked list items."""
    path = Path(file_path)
    text = path.read_text(encoding="utf-8-sig")
    lines = [line.strip() for line in text.splitlines()]

    title_index = next((i for i, line in enumerate(lines) if line), None)
    if title_index is None:
        raise ValueError("The input file is empty.")

    title = lines[title_index]
    body_lines = lines[title_index + 1 :]
    key_points: list[str] = []
    prose_lines: list[str] = []

    for line in body_lines:
        if not line:
            prose_lines.append("")
            continue
        bullet_match = _BULLET_PATTERN.match(line)
        if bullet_match:
            point = bullet_match.group(1).strip()
            if point:
                key_points.append(point)
        else:
            prose_lines.append(line)

    paragraphs = [
        " ".join(part for part in paragraph if part).strip()
        for paragraph in _split_paragraphs(prose_lines)
    ]
    summary = next((paragraph for paragraph in paragraphs if paragraph), "")
    if not summary and not key_points:
        raise ValueError("The input file contains a title but no slide content.")

    return {"title": title, "summary": summary, "key_points": key_points}


def _split_paragraphs(lines: list[str]) -> list[list[str]]:
    paragraphs: list[list[str]] = []
    current: list[str] = []
    for line in lines:
        if not line:
            if current:
                paragraphs.append(current)
                current = []
        else:
            current.append(line)
    if current:
        paragraphs.append(current)
    return paragraphs


def handle_extract_request(payload: dict[str, Any]) -> dict[str, Any]:
    """HTTP adapter; the agent's extraction logic remains transport-independent."""
    input_path = payload.get("input_path")
    if not isinstance(input_path, str) or not input_path.strip():
        raise ValueError("'input_path' must be a non-empty string.")
    return extract_slide_content(input_path)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the content agent.")
    parser.add_argument("input_file", nargs="?", type=Path, help="Source text file (CLI mode)")
    parser.add_argument("--serve", action="store_true", help="Run as a local HTTP agent")
    parser.add_argument("--host", default="127.0.0.1", help="HTTP bind address")
    parser.add_argument("--port", type=int, default=8765, help="HTTP port")
    args = parser.parse_args()

    if args.serve:
        run_json_server(args.host, args.port, {"/extract": handle_extract_request}, "Content Agent")
        return 0
    if args.input_file is None:
        parser.error("input_file is required unless --serve is used")

    try:
        result = extract_slide_content(args.input_file)
    except (OSError, UnicodeError, ValueError) as exc:
        print(f"Content Agent error: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
