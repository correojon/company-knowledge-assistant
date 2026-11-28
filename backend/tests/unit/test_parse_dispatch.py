"""``parse()`` hands each file type to its own parser (contracts/ingestion.md)."""

from pathlib import Path

import pytest

from app.documents import parsers
from app.documents.models import FailureCode, FileType
from app.documents.parsers import ParseError, ParseResult, Section

MODULES = {
    FileType.PDF: parsers.pdf,
    FileType.DOCX: parsers.docx,
    FileType.MARKDOWN: parsers.markdown,
    FileType.TEXT: parsers.text,
}


@pytest.mark.parametrize("file_type", list(FileType))
def test_parse_dispatches_by_file_type(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, file_type: FileType
) -> None:
    calls: list[tuple[str, Path]] = []
    for other_type, module in MODULES.items():

        def fake(path: Path, name: str = other_type.value) -> ParseResult:
            calls.append((name, path))
            return ParseResult(
                sections=(Section(heading=None, text=name),), page_count=None
            )

        monkeypatch.setattr(module, "parse", fake)

    path = tmp_path / "file"
    result = parsers.parse(path, file_type)

    assert calls == [(file_type.value, path)]
    assert result.sections[0].text == file_type.value


def test_parse_error_carries_only_its_code() -> None:
    error = ParseError(FailureCode.PASSWORD_PROTECTED)
    assert error.code is FailureCode.PASSWORD_PROTECTED
    assert isinstance(error, Exception)


def test_parse_result_is_frozen() -> None:
    result = ParseResult(sections=(), page_count=3)
    with pytest.raises(AttributeError):
        result.page_count = 4  # type: ignore[misc]
