"""PDF parser (research.md R8)."""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

import pymupdf

from app.documents.parsers import ParseResult, Section

_BOLD_FLAG = 16
_TEXT_BLOCK = 0
_BLOCK_SEPARATOR = "\n\n"
_PAGE_JOIN = " "
_SENTENCE_ENDS = ".!?"
_CLOSERS = "\"')]”’"


@dataclass(frozen=True)
class _Line:
    text: str
    size: float
    bold: bool


@dataclass(frozen=True)
class _Block:
    lines: tuple[_Line, ...]


@dataclass(frozen=True)
class _Page:
    number: int  # 1-based physical page index
    blocks: tuple[_Block, ...]


# Where a heading starts: (page, block index, line index) of the heading line, which
# is left out of the body, or (page, None, None) for the top of the page.
_Position = tuple[int, int | None, int | None]


def parse(path: Path) -> ParseResult:
    with pymupdf.open(path) as doc:
        page_count = doc.page_count
        pages = [_read_page(number, page) for number, page in enumerate(doc, 1)]
        toc = doc.get_toc()

    headings = _bookmark_positions(pages, toc)
    return ParseResult(sections=_sections(pages, headings), page_count=page_count)


def _read_page(number: int, page: pymupdf.Page) -> _Page:
    blocks = []
    for block in page.get_text("dict", sort=True)["blocks"]:
        if block["type"] != _TEXT_BLOCK:
            continue
        lines = []
        for line in block["lines"]:
            spans = [span for span in line["spans"] if span["text"].strip()]
            text = _normalise("".join(span["text"] for span in line["spans"]))
            if not text:
                continue
            lines.append(
                _Line(
                    text=text,
                    size=max(span["size"] for span in spans),
                    bold=all(span["flags"] & _BOLD_FLAG for span in spans),
                )
            )
        if lines:
            blocks.append(_Block(tuple(lines)))
    return _Page(number, tuple(blocks))


def _bookmark_positions(
    pages: Sequence[_Page], toc: Iterable[Sequence[object]]
) -> dict[_Position, str]:
    """Place each bookmark on the first line of its page that matches its title.

    A line matches when its normalised text equals or starts with the title. Matching
    continues after the previous bookmark's line on the same page. A title that no
    line matches applies from the top of its page.
    """
    positions: dict[_Position, str] = {}
    cursors: dict[int, tuple[int, int]] = {}
    for _level, raw_title, page_number in toc:
        title = _normalise(str(raw_title))
        if not title or not isinstance(page_number, int):
            continue
        if not 1 <= page_number <= len(pages):
            continue
        page = pages[page_number - 1]
        found = _find_line(page, title.casefold(), cursors.get(page_number, (0, 0)))
        if found is None:
            positions[(page_number, None, None)] = title
        else:
            positions[(page_number, *found)] = title
            cursors[page_number] = (found[0], found[1] + 1)
    return positions


def _find_line(
    page: _Page, title: str, start: tuple[int, int]
) -> tuple[int, int] | None:
    for block_index in range(start[0], len(page.blocks)):
        lines = page.blocks[block_index].lines
        first = start[1] if block_index == start[0] else 0
        for line_index in range(first, len(lines)):
            if lines[line_index].text.casefold().startswith(title):
                return block_index, line_index
    return None


def _sections(
    pages: Sequence[_Page], headings: dict[_Position, str]
) -> tuple[Section, ...]:
    sections: list[Section] = []
    heading: str | None = None
    pieces: list[tuple[int, str]] = []  # (page, block text) of the current section

    def start_section(title: str) -> None:
        nonlocal heading, pieces
        _add_section(sections, heading, pieces)
        heading, pieces = title, []

    for page in pages:
        if (title := headings.get((page.number, None, None))) is not None:
            start_section(title)
        for block_index, block in enumerate(page.blocks):
            lines: list[str] = []
            for line_index, line in enumerate(block.lines):
                title = headings.get((page.number, block_index, line_index))
                if title is None:
                    lines.append(line.text)
                    continue
                if lines:
                    pieces.append((page.number, " ".join(lines)))
                    lines = []
                start_section(title)
            if lines:
                pieces.append((page.number, " ".join(lines)))
    _add_section(sections, heading, pieces)
    return tuple(sections)


def _add_section(
    sections: list[Section], heading: str | None, pieces: Sequence[tuple[int, str]]
) -> None:
    """Join the blocks; a sentence that runs onto the next page is joined by a space."""
    if not pieces:
        return
    text = ""
    marks: list[tuple[int, int]] = []
    previous_page: int | None = None
    for page, piece in pieces:
        new_page = page != previous_page
        if text and new_page and not _ends_sentence(text):
            text += _PAGE_JOIN
        elif text:
            text += _BLOCK_SEPARATOR
        if new_page:
            marks.append((len(text), page))
            previous_page = page
        text += piece
    sections.append(Section(heading=heading, text=text, page_marks=tuple(marks)))


def _ends_sentence(text: str) -> bool:
    stripped = text.rstrip().rstrip(_CLOSERS)
    return stripped.endswith(tuple(_SENTENCE_ENDS))


def _normalise(text: str) -> str:
    return " ".join(text.split())
