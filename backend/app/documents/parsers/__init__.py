"""Parsers: one module per file type, and the types they share (ingestion contract)."""

from dataclasses import dataclass
from pathlib import Path

from app.documents.models import FailureCode, FileType


@dataclass(frozen=True)
class Section:
    heading: str | None
    text: str
    page_marks: tuple[tuple[int, int], ...] = ()


@dataclass(frozen=True)
class ParseResult:
    sections: tuple[Section, ...]
    page_count: int | None


class ParseError(Exception):
    """A parse failure that carries only a failure code, never content (R18)."""

    def __init__(self, code: FailureCode) -> None:
        super().__init__(code.value)
        self.code = code


# Imported after the shared types, which the parser modules import from here.
from app.documents.parsers import docx, markdown, pdf, text  # noqa: E402

_PARSERS = {
    FileType.PDF: pdf,
    FileType.DOCX: docx,
    FileType.MARKDOWN: markdown,
    FileType.TEXT: text,
}


def parse(path: Path, file_type: FileType) -> ParseResult:
    """Extract the sections of a stored file with the parser for its type."""
    # Look the function up on each call, so a module's ``parse`` can be replaced.
    return _PARSERS[file_type].parse(path)
