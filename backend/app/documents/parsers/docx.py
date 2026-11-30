"""DOCX parser (research.md R9)."""

import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import docx
from docx.opc.exceptions import PackageNotFoundError
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph

from app.documents.models import FailureCode
from app.documents.parsers import ParseError, ParseResult, Section
from app.documents.sniff import OLE_MAGIC

# Built-in style IDs, which stay the same when Word localises or renames the style.
_HEADING_STYLE_IDS = frozenset({"Title", *(f"Heading{n}" for n in range(1, 10))})
_CELL_SEPARATOR = " | "
_BLOCK_SEPARATOR = "\n\n"
_P = qn("w:p")
_TBL = qn("w:tbl")
_SDT = qn("w:sdt")
_SDT_CONTENT = qn("w:sdtContent")


def parse(path: Path) -> ParseResult:
    with path.open("rb") as handle:
        # Sniffing lets an OLE container through only when it holds an encrypted
        # package (R3), so reaching here with one means password protection.
        if handle.read(len(OLE_MAGIC)) == OLE_MAGIC:
            raise ParseError(FailureCode.PASSWORD_PROTECTED)
    try:
        document = docx.Document(str(path))
    except (zipfile.BadZipFile, PackageNotFoundError, KeyError, OSError) as exc:
        code = (
            FailureCode.PASSWORD_PROTECTED
            if "encrypt" in str(exc).lower()
            else FailureCode.UNREADABLE
        )
        raise ParseError(code) from exc

    sections: list[Section] = []
    heading: str | None = None
    blocks: list[str] = []
    for element in _blocks(document.element.body):
        if element.tag == _P:
            paragraph = Paragraph(element, document)
            text = paragraph.text.strip()
            if element.style in _HEADING_STYLE_IDS and text:
                _add_section(sections, heading, blocks)
                heading, blocks = text, []
            elif text:
                blocks.append(text)
        elif element.tag == _TBL:
            table = _table_text(Table(element, document))
            if table:
                blocks.append(table)
    _add_section(sections, heading, blocks)

    if not sections:
        raise ParseError(FailureCode.NO_EXTRACTABLE_TEXT)
    return ParseResult(sections=tuple(sections), page_count=None)


def _blocks(container: Any) -> Iterator[Any]:
    """Paragraphs and tables in document order, including those inside block-level
    content controls (``w:sdt``), which templates and cover pages often use."""
    for element in container.iterchildren():
        if element.tag in (_P, _TBL):
            yield element
        elif element.tag == _SDT:
            for content in element.iterchildren(_SDT_CONTENT):
                yield from _blocks(content)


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
