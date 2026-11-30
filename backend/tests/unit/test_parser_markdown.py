"""The Markdown parser (US1-2, FR-007, research.md R9)."""

from pathlib import Path

import pytest

from app.documents.models import FailureCode
from app.documents.parsers import ParseError, ParseResult, Section, markdown
from tests.fixtures import builders


def _parse(tmp_path: Path, source: str) -> ParseResult:
    return markdown.parse(builders.markdown_file(tmp_path / "doc.md", source))


def _parse_bytes(tmp_path: Path, data: bytes) -> ParseResult:
    return markdown.parse(builders.text_file(tmp_path / "doc.md", data))


def test_atx_and_setext_headings_start_sections(tmp_path: Path) -> None:
    source = (
        "# Leave policy #\n"
        "Staff get 25 days.\n"
        "\n"
        "Sick leave\n"
        "==========\n"
        "Tell your manager.\n"
        "\n"
        "### Parental leave\n"
        "Sixteen weeks.\n"
        "\n"
        "Carry-over\n"
        "----------\n"
        "Up to five days.\n"
    )

    result = _parse(tmp_path, source)

    assert result == ParseResult(
        sections=(
            Section(heading="Leave policy", text="Staff get 25 days."),
            Section(heading="Sick leave", text="Tell your manager."),
            Section(heading="Parental leave", text="Sixteen weeks."),
            Section(heading="Carry-over", text="Up to five days."),
        ),
        page_count=None,
    )


def test_hash_inside_a_code_fence_stays_in_the_body(tmp_path: Path) -> None:
    source = "# Scripts\nRun this:\n\n```bash\n# not a heading\necho hi\n```\n"

    result = _parse(tmp_path, source)

    assert result.sections == (
        Section(
            heading="Scripts",
            text="Run this:\n\n```bash\n# not a heading\necho hi\n```",
        ),
    )


def test_text_before_the_first_heading_has_no_heading(tmp_path: Path) -> None:
    source = "An introduction.\n\n# First\nBody.\n"

    result = _parse(tmp_path, source)

    assert result.sections == (
        Section(heading=None, text="An introduction."),
        Section(heading="First", text="Body."),
    )


def test_leading_yaml_front_matter_is_dropped(tmp_path: Path) -> None:
    source = "---\ntitle: Handbook\nowner: HR\n---\n# Welcome\nHello.\n"

    result = _parse(tmp_path, source)

    assert result.sections == (Section(heading="Welcome", text="Hello."),)


def test_a_thematic_break_later_is_not_front_matter(tmp_path: Path) -> None:
    source = "# One\nAbove.\n\n---\n\nBelow.\n"

    result = _parse(tmp_path, source)

    assert result.sections == (Section(heading="One", text="Above.\n\n---\n\nBelow."),)


def test_body_text_is_the_raw_source_lines(tmp_path: Path) -> None:
    source = (
        "# Table\n"
        "Some *emphasis* and a [link](https://example.com).\n"
        "\n"
        "| Name | Days |\n"
        "|------|------|\n"
        "| Ann  | 3    |\n"
        "\n"
        "    indented code\n"
        "- item one\n"
        "- item two\n"
    )

    result = _parse(tmp_path, source)

    assert result.sections == (
        Section(
            heading="Table",
            text=(
                "Some *emphasis* and a [link](https://example.com).\n"
                "\n"
                "| Name | Days |\n"
                "|------|------|\n"
                "| Ann  | 3    |\n"
                "\n"
                "    indented code\n"
                "- item one\n"
                "- item two"
            ),
        ),
    )


def test_headings_without_body_text_give_no_section(tmp_path: Path) -> None:
    source = "# Handbook\n## Leave\nTwenty-five days.\n"

    result = _parse(tmp_path, source)

    assert result.sections == (Section(heading="Leave", text="Twenty-five days."),)


def test_crlf_line_endings_are_normalised(tmp_path: Path) -> None:
    result = _parse_bytes(tmp_path, b"# Title\r\nLine one.\r\nLine two.\r\n")

    assert result.sections == (Section(heading="Title", text="Line one.\nLine two."),)


def test_utf8_bom_is_stripped(tmp_path: Path) -> None:
    result = _parse_bytes(tmp_path, b"\xef\xbb\xbf# Title\nBody.\n")

    assert result.sections == (Section(heading="Title", text="Body."),)


def test_cp1252_bytes_are_decoded(tmp_path: Path) -> None:
    result = _parse_bytes(tmp_path, b"# Men\xfa\ncaf\xe9\n")

    assert result.sections == (Section(heading="Menú", text="café"),)


def test_bytes_invalid_in_utf8_and_cp1252_are_unreadable(tmp_path: Path) -> None:
    with pytest.raises(ParseError) as caught:
        _parse_bytes(tmp_path, b"# abc \x81 def\n")

    assert caught.value.code is FailureCode.UNREADABLE


@pytest.mark.parametrize(
    "source", ["", "  \n\n\t\n", "---\ntitle: x\n---\n", "# Only a heading\n"]
)
def test_no_body_text_has_no_extractable_text(tmp_path: Path, source: str) -> None:
    with pytest.raises(ParseError) as caught:
        _parse(tmp_path, source)

    assert caught.value.code is FailureCode.NO_EXTRACTABLE_TEXT


def test_a_leading_thematic_break_pair_is_not_front_matter(tmp_path: Path) -> None:
    """A file that opens with a ``---`` rule keeps the text up to the next rule."""
    source = "---\n\nA note between two rules.\n\n---\n\nMore text.\n"

    result = _parse(tmp_path, source)

    assert result.sections == (
        Section(
            heading=None, text="---\n\nA note between two rules.\n\n---\n\nMore text."
        ),
    )
