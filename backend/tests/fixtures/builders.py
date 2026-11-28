"""Builders that write test documents in code, so no binary fixture is committed (R17).

Every builder takes the path to write and returns it.

PDF pages are given as a list; each page is a string (one block) or a list of blocks.
A block starting with ``"# "`` is a heading line, drawn as set by ``heading_style``:
``None`` draws it like body text, ``"large"`` at 1.5 × the body size and ``"bold"`` in
bold at the body size. Blocks are separated by a blank line, so PyMuPDF reports each
one as its own block.
"""

import random
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import docx
import pymupdf

HeadingStyle = Literal["large", "bold"] | None
TocEntry = tuple[int, str, int]

PAGE_WIDTH, PAGE_HEIGHT = 595, 842  # A4 in points
MARGIN = 56
BODY_FONT, BOLD_FONT = "helv", "hebo"
BODY_SIZE = 10
LARGE_HEADING_SIZE = BODY_SIZE * 1.5
LINE_SPACING = 1.3
HEADING_PREFIX = "# "

OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
OLE_JUNK = bytes(range(32, 127)) * 40


def text_pdf(
    path: Path,
    pages: Sequence[str | Sequence[str]],
    toc: Sequence[TocEntry] | None = None,
    heading_style: HeadingStyle = None,
) -> Path:
    doc = _text_document(pages, heading_style)
    if toc:
        doc.set_toc([list(entry) for entry in toc])
    doc.save(path)
    doc.close()
    return path


def image_only_pdf(path: Path) -> Path:
    doc = pymupdf.open()
    _add_image_page(doc)
    doc.save(path)
    doc.close()
    return path


def mixed_pdf(path: Path) -> Path:
    """Three pages: text, image only, text."""
    doc = _text_document(["Text on the first page."], None)
    _add_image_page(doc)
    _add_text_page(doc, ["Text on the third page."], None)
    doc.save(path)
    doc.close()
    return path


def encrypted_pdf(path: Path) -> Path:
    doc = _text_document(["Confidential text."], None)
    doc.save(
        path,
        encryption=pymupdf.PDF_ENCRYPT_AES_256,
        owner_pw="owner-secret",
        user_pw="user-secret",
    )
    doc.close()
    return path


def truncated_pdf(path: Path) -> Path:
    """A text PDF cut in half, so its cross-reference table and trailer are missing."""
    doc = _text_document(["Text that will be cut off."], None)
    data = doc.tobytes()
    doc.close()
    path.write_bytes(data[: len(data) // 2])
    return path


def long_pdf(path: Path, pages: int = 20) -> Path:
    """About 500 words per page and one bookmark per page (the SC-002 document)."""
    rng = random.Random(2)
    vocabulary = [
        "pump", "valve", "pressure", "service", "operator", "manual", "system",
        "check", "filter", "motor", "safety", "inspect", "monthly", "replace",
        "the", "a", "of", "and", "before", "after", "each", "unit", "seal", "flow",
    ]  # fmt: skip
    contents: list[list[str]] = []
    toc: list[TocEntry] = []
    for number in range(1, pages + 1):
        title = f"Section {number}"
        toc.append((1, title, number))
        paragraphs = []
        for _ in range(5):
            sentences = []
            for _ in range(5):
                words = rng.choices(vocabulary, k=20)
                sentences.append(" ".join(words).capitalize() + ".")
            paragraphs.append(" ".join(sentences))
        contents.append([HEADING_PREFIX + title, *paragraphs])
    return text_pdf(path, contents, toc=toc, heading_style="large")


@dataclass(frozen=True)
class Heading:
    text: str
    level: int = 1  # 0 is the Title style, 1-9 the Heading styles


@dataclass(frozen=True)
class Paragraph:
    text: str


@dataclass(frozen=True)
class Table:
    rows: Sequence[Sequence[str]]


DocxBlock = Heading | Paragraph | Table


def docx_file(path: Path, blocks: Sequence[DocxBlock]) -> Path:
    document = docx.Document()
    for block in blocks:
        match block:
            case Heading(text=text, level=level):
                document.add_heading(text, level)
            case Paragraph(text=text):
                document.add_paragraph(text)
            case Table(rows=rows):
                table = document.add_table(rows=len(rows), cols=max(map(len, rows)))
                for row, values in zip(table.rows, rows, strict=True):
                    for cell, value in zip(row.cells, values, strict=False):
                        cell.text = value
    document.save(str(path))
    return path


def encrypted_docx(path: Path) -> Path:
    """An OLE header, then junk holding the entry names of an encrypted package."""
    names = "EncryptedPackage".encode("utf-16-le") + "EncryptionInfo".encode(
        "utf-16-le"
    )
    path.write_bytes(OLE_MAGIC + OLE_JUNK + names + OLE_JUNK)
    return path


def renamed_doc(path: Path) -> Path:
    """An OLE header, then junk without those names: a legacy .doc renamed to .docx."""
    path.write_bytes(OLE_MAGIC + OLE_JUNK)
    return path


def markdown_file(path: Path, text: str) -> Path:
    path.write_bytes(text.encode("utf-8"))
    return path


def text_file(path: Path, data: bytes) -> Path:
    path.write_bytes(data)
    return path


def _text_document(
    pages: Sequence[str | Sequence[str]], heading_style: HeadingStyle
) -> pymupdf.Document:
    doc = pymupdf.open()
    for page in pages:
        _add_text_page(doc, [page] if isinstance(page, str) else page, heading_style)
    return doc


def _add_text_page(
    doc: pymupdf.Document, blocks: Sequence[str], heading_style: HeadingStyle
) -> None:
    page = doc.new_page(width=PAGE_WIDTH, height=PAGE_HEIGHT)
    y = MARGIN
    for block in blocks:
        font, size, text = BODY_FONT, BODY_SIZE, block
        if block.startswith(HEADING_PREFIX):
            text = block.removeprefix(HEADING_PREFIX)
            if heading_style == "large":
                size = LARGE_HEADING_SIZE
            elif heading_style == "bold":
                font = BOLD_FONT
        for line in _wrap(text, font, size):
            y += size * LINE_SPACING
            if y > PAGE_HEIGHT - MARGIN:
                raise ValueError("the blocks do not fit on one page")
            page.insert_text((MARGIN, y), line, fontname=font, fontsize=size)
        y += BODY_SIZE * LINE_SPACING  # a blank line ends the block


def _wrap(text: str, font: str, size: float) -> list[str]:
    width = PAGE_WIDTH - 2 * MARGIN
    lines: list[str] = []
    current = ""
    for word in text.split():
        candidate = f"{current} {word}" if current else word
        if current and pymupdf.get_text_length(candidate, font, size) > width:
            lines.append(current)
            current = word
        else:
            current = candidate
    lines.append(current)
    return lines


def _add_image_page(doc: pymupdf.Document) -> None:
    page = doc.new_page(width=PAGE_WIDTH, height=PAGE_HEIGHT)
    pixmap = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 64, 64), False)
    pixmap.clear_with(180)
    page.insert_image(pymupdf.Rect(MARGIN, MARGIN, 300, 300), pixmap=pixmap)
