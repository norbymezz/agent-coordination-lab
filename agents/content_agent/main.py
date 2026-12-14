"""Content agent: convert a UTF-8 text file into structured slide content.

This first version is deliberately deterministic. It uses the document's
first non-empty line as the title, the first prose paragraph as the summary,
and explicitly marked list items as key points. It does not generate or
rewrite content semantically.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from shared.models import SlideContent


_BULLET_PATTERN = re.compile(r"^(?:[-*•]|\d+[.)])\s+(.*)$")


def extract_slide_content(file_path: str | Path) -> SlideContent:
    """Read a text file and extract title, summary, and explicit list items.

    Raises:
        FileNotFoundError: If the input file does not exist.
        ValueError: If the file is empty or has no usable title.
        UnicodeDecodeError: If the file is not valid UTF-8.
    """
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

    return {
        "title": title,
        "summary": summary,
        "key_points": key_points,
    }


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


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Extract structured slide content from a UTF-8 text file."
    )
    parser.add_argument("input_file", type=Path, help="Path to the source text file")
    args = parser.parse_args()

    try:
        result = extract_slide_content(args.input_file)
    except (OSError, UnicodeError, ValueError) as exc:
        print(f"Content Agent error: {exc}", file=sys.stderr)
        return 1

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
