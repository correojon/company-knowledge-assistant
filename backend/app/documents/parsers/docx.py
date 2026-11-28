"""DOCX parser (research.md R9)."""

from pathlib import Path

import docx
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph

from app.documents.models import FailureCode
from app.documents.parsers import ParseError, ParseResult, Section

# Built-in style IDs, which stay the same when Word localises or renames the style.
_HEADING_STYLE_IDS = frozenset({"Title", *(f"Heading{n}" for n in range(1, 10))})
_CELL_SEPARATOR = " | "
_BLOCK_SEPARATOR = "\n\n"


def parse(path: Path) -> ParseResult:
    document = docx.Document(str(path))

    sections: list[Section] = []
    heading: str | None = None
    blocks: list[str] = []
    for element in document.element.body.iterchildren():
        if element.tag == qn("w:p"):
            paragraph = Paragraph(element, document)
            text = paragraph.text.strip()
            if element.style in _HEADING_STYLE_IDS and text:
                _add_section(sections, heading, blocks)
                heading, blocks = text, []
            elif text:
                blocks.append(text)
        elif element.tag == qn("w:tbl"):
            table = _table_text(Table(element, document))
            if table:
                blocks.append(table)
    _add_section(sections, heading, blocks)

    if not sections:
        raise ParseError(FailureCode.NO_EXTRACTABLE_TEXT)
    return ParseResult(sections=tuple(sections), page_count=None)


def _table_text(table: Table) -> str:
    """One line per row, with its cells joined by `` | ``; empty rows are left out."""
    lines = []
    for row in table.rows:
        cells = []
        previous = None
        for cell in row.cells:
            # A horizontally merged cell is repeated for every grid column it spans.
            if cell._tc is previous:
                continue
            previous = cell._tc
            cells.append(" ".join(cell.text.split()))
        if any(cells):
            lines.append(_CELL_SEPARATOR.join(cells))
    return "\n".join(lines)


def _add_section(
    sections: list[Section], heading: str | None, blocks: list[str]
) -> None:
    if blocks:
        sections.append(Section(heading=heading, text=_BLOCK_SEPARATOR.join(blocks)))
