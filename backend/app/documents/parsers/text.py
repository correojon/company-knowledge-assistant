"""Plain-text parser (research.md R9)."""

import re
from pathlib import Path

from app.documents.models import FailureCode
from app.documents.parsers import ParseError, ParseResult, Section

# Windows (CRLF) and classic Mac (CR) line endings become LF, as in markdown.py, so
# pieces carry no stray CR and blank lines still split paragraphs.
_NEWLINES = re.compile(r"\r\n?")


def decode_text(data: bytes) -> str:
    """Decode Markdown or text bytes: UTF-8 with an optional BOM, then cp1252 (R9)."""
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ParseError(FailureCode.UNREADABLE)


def parse(path: Path) -> ParseResult:
    content = _NEWLINES.sub("\n", decode_text(path.read_bytes()))
    if not content.strip():
        raise ParseError(FailureCode.NO_EXTRACTABLE_TEXT)
    return ParseResult(sections=(Section(heading=None, text=content),), page_count=None)
