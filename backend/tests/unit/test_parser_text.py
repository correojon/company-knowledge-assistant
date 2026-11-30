"""The plain-text parser (research.md R9, the cp1252 and BOM edge case)."""

from pathlib import Path

import pytest

from app.documents.models import FailureCode
from app.documents.parsers import ParseError, ParseResult, Section, text
from tests.fixtures import builders


def _parse(tmp_path: Path, data: bytes) -> ParseResult:
    return text.parse(builders.text_file(tmp_path / "doc.txt", data))


def test_utf8_gives_one_section_without_heading_or_pages(tmp_path: Path) -> None:
    body = "First line.\n\nSecond paragraph, with ünïcödé.\n"

    result = _parse(tmp_path, body.encode("utf-8"))

    assert result == ParseResult(
        sections=(Section(heading=None, text=body, page_marks=()),),
        page_count=None,
    )


def test_utf8_bom_is_stripped(tmp_path: Path) -> None:
    result = _parse(tmp_path, b"\xef\xbb\xbfHello there.")

    assert result.sections[0].text == "Hello there."


def test_cp1252_bytes_are_decoded(tmp_path: Path) -> None:
    result = _parse(tmp_path, b"caf\xe9")

    assert result.sections[0].text == "café"


@pytest.mark.parametrize("data", [b"", b"   \n\t\r\n  ", b"\xef\xbb\xbf \n"])
def test_whitespace_only_has_no_extractable_text(tmp_path: Path, data: bytes) -> None:
    with pytest.raises(ParseError) as caught:
        _parse(tmp_path, data)

    assert caught.value.code is FailureCode.NO_EXTRACTABLE_TEXT


def test_undecodable_raises_unreadable(tmp_path: Path) -> None:
    # 0x81 is undefined in cp1252 and is not a valid UTF-8 start byte.
    with pytest.raises(ParseError) as caught:
        _parse(tmp_path, b"abc \x81 def")

    assert caught.value.code is FailureCode.UNREADABLE


def test_same_bytes_give_the_same_result(tmp_path: Path) -> None:
    data = "Déjà vu.\n".encode()

    assert _parse(tmp_path, data) == _parse(tmp_path, data)


@pytest.mark.parametrize(
    "data",
    [
        b"First paragraph.\r\n\r\nSecond paragraph.\r\n",  # Windows
        b"First paragraph.\r\rSecond paragraph.\r",  # classic Mac
    ],
)
def test_line_endings_become_lf(tmp_path: Path, data: bytes) -> None:
    result = _parse(tmp_path, data)

    assert result.sections[0].text == "First paragraph.\n\nSecond paragraph.\n"
