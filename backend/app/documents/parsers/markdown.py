"""Markdown parser (research.md R9)."""

import re
from pathlib import Path

from markdown_it import MarkdownIt

from app.documents.models import FailureCode
from app.documents.parsers import ParseError, ParseResult, Section
from app.documents.parsers.text import decode_text

_NEWLINES = re.compile(r"\r\n?")
_FRONT_MATTER_OPEN = "---"
_FRONT_MATTER_CLOSE = frozenset({"---", "..."})
# A YAML mapping line such as ``title: Handbook``. Without one, a leading ``---``
# pair is two thematic breaks around ordinary text, which must be kept.
_YAML_KEY = re.compile(r"^[A-Za-z_][\w-]*\s*:(\s|$)")


def parse(path: Path) -> ParseResult:
    content = _NEWLINES.sub("\n", decode_text(path.read_bytes()))
    lines = _drop_front_matter(content.split("\n"))
    tokens = MarkdownIt("commonmark").parse("\n".join(lines))

    sections: list[Section] = []
    heading: str | None = None
    body_start = 0
    for index, token in enumerate(tokens):
        # Only top-level headings: one inside a list or quote stays in the body.
        if token.type != "heading_open" or token.level != 0 or token.map is None:
            continue
        start, end = token.map
        _add_section(sections, heading, lines[body_start:start])
        heading = tokens[index + 1].content.strip()
        body_start = end
    _add_section(sections, heading, lines[body_start:])

    if not sections:
        raise ParseError(FailureCode.NO_EXTRACTABLE_TEXT)
    return ParseResult(sections=tuple(sections), page_count=None)


def _drop_front_matter(lines: list[str]) -> list[str]:
    """Remove a YAML block that opens on the very first line and is closed."""
    if not lines or lines[0].rstrip() != _FRONT_MATTER_OPEN:
        return lines
    for index in range(1, len(lines)):
        if lines[index].rstrip() in _FRONT_MATTER_CLOSE:
            if any(_YAML_KEY.match(line) for line in lines[1:index]):
                return lines[index + 1 :]
            return lines
    return lines


def _add_section(
    sections: list[Section], heading: str | None, lines: list[str]
) -> None:
    """Append the raw body lines as a section, without blank lines at either end."""
    start, end = 0, len(lines)
    while start < end and not lines[start].strip():
        start += 1
    while end > start and not lines[end - 1].strip():
        end -= 1
    if start < end:
        sections.append(Section(heading=heading, text="\n".join(lines[start:end])))
