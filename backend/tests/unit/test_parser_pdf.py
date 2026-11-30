"""The PDF parser (US1-1, FR-007, clarifications Q1 and Q4, research.md R8)."""

from collections.abc import Sequence
from pathlib import Path

import pytest

from app.documents.chunking import split_sentences
from app.documents.models import FailureCode
from app.documents.parsers import ParseError, ParseResult, Section
from app.documents.parsers import pdf as pdf_parser
from tests.fixtures import builders
from tests.fixtures.builders import HeadingStyle, TocEntry


def _parse(
    tmp_path: Path,
    pages: Sequence[str | Sequence[str]],
    toc: Sequence[TocEntry] | None = None,
    heading_style: HeadingStyle = None,
) -> ParseResult:
    path = builders.text_pdf(
        tmp_path / "doc.pdf", pages, toc=toc, heading_style=heading_style
    )
    return pdf_parser.parse(path)


def test_page_marks_follow_pages(tmp_path: Path) -> None:
    result = _parse(
        tmp_path, ["Page one text.", ["Page two text.", "More on two."], "Page three."]
    )

    first = "Page one text.\n\n"
    second = "Page two text.\n\nMore on two.\n\n"
    assert result.sections == (
        Section(
            heading=None,
            text=first + second + "Page three.",
            page_marks=((0, 1), (len(first), 2), (len(first + second), 3)),
        ),
    )


def test_page_count_set(tmp_path: Path) -> None:
    result = _parse(tmp_path, ["One.", "Two.", "Three.", "Four."])

    assert result.page_count == 4


def test_sentence_across_pages_kept_whole(tmp_path: Path) -> None:
    result = _parse(
        tmp_path,
        [
            ["An opening paragraph.", "The pump must be checked by the"],
            "operator every month. Then log it.",
        ],
    )

    (section,) = result.sections
    head = "An opening paragraph.\n\nThe pump must be checked by the "
    assert section.text == head + "operator every month. Then log it."
    assert section.page_marks == ((0, 1), (len(head), 2))

    sentences = split_sentences(section.text)
    crossing = "The pump must be checked by the operator every month. "
    assert crossing in sentences
    start = section.text.index(crossing)
    assert start < len(head) < start + len(crossing)


def test_bookmarks_start_sections(tmp_path: Path) -> None:
    result = _parse(
        tmp_path,
        [
            ["Cover text.", "# Introduction", "Intro body."],
            ["# Maintenance", "Check the pump.", "# Safety notes", "Wear gloves."],
        ],
        toc=[(1, "Introduction", 1), (1, "Maintenance", 2), (2, "Safety notes", 2)],
    )

    assert result.sections == (
        Section(heading=None, text="Cover text.", page_marks=((0, 1),)),
        Section(heading="Introduction", text="Intro body.", page_marks=((0, 1),)),
        Section(heading="Maintenance", text="Check the pump.", page_marks=((0, 2),)),
        Section(heading="Safety notes", text="Wear gloves.", page_marks=((0, 2),)),
    )


def test_bookmark_matches_a_line_that_starts_with_its_title(tmp_path: Path) -> None:
    result = _parse(
        tmp_path,
        [["Before.", "# 2 Maintenance schedule", "Body."]],
        toc=[(1, "2 Maintenance", 1)],
    )

    assert [s.heading for s in result.sections] == [None, "2 Maintenance"]
    assert result.sections[1].text == "Body."


def test_bookmark_title_not_found_applies_from_top_of_page(tmp_path: Path) -> None:
    result = _parse(
        tmp_path,
        ["Page one text.", ["Page two text.", "More."]],
        toc=[(1, "A title not on the page", 2)],
    )

    assert result.sections == (
        Section(heading=None, text="Page one text.", page_marks=((0, 1),)),
        Section(
            heading="A title not on the page",
            text="Page two text.\n\nMore.",
            page_marks=((0, 2),),
        ),
    )


def test_image_pages_skipped(tmp_path: Path) -> None:
    result = pdf_parser.parse(builders.mixed_pdf(tmp_path / "mixed.pdf"))

    first = "Text on the first page.\n\n"
    assert result.page_count == 3
    assert result.sections == (
        Section(
            heading=None,
            text=first + "Text on the third page.",
            page_marks=((0, 1), (len(first), 3)),
        ),
    )


def test_larger_font_lines_are_headings(tmp_path: Path) -> None:
    result = _parse(
        tmp_path,
        [
            ["Cover text.", "# Introduction", "Intro body."],
            ["# Maintenance", "Check the pump.", "Then log it."],
        ],
        heading_style="large",
    )

    assert result.sections == (
        Section(heading=None, text="Cover text.", page_marks=((0, 1),)),
        Section(heading="Introduction", text="Intro body.", page_marks=((0, 1),)),
        Section(
            heading="Maintenance",
            text="Check the pump.\n\nThen log it.",
            page_marks=((0, 2),),
        ),
    )


def test_larger_font_threshold_is_115_percent_of_body() -> None:
    body = 10.0
    assert pdf_parser._is_heading(pdf_parser._Line("Title", 11.5, False), 1, body)
    assert not pdf_parser._is_heading(pdf_parser._Line("Title", 11.4, False), 1, body)


def test_all_bold_short_block_is_heading(tmp_path: Path) -> None:
    result = _parse(
        tmp_path,
        [["Cover text.", "# Safety notes", "Wear gloves."]],
        heading_style="bold",
    )

    assert result.sections == (
        Section(heading=None, text="Cover text.", page_marks=((0, 1),)),
        Section(heading="Safety notes", text="Wear gloves.", page_marks=((0, 1),)),
    )


def test_bold_line_inside_a_longer_block_is_not_heading() -> None:
    line = pdf_parser._Line("Safety notes", 10.0, True)
    assert pdf_parser._is_heading(line, 1, 10.0)
    assert not pdf_parser._is_heading(line, 2, 10.0)


def test_long_line_is_not_heading() -> None:
    long_text = "x" * 121
    assert not pdf_parser._is_heading(pdf_parser._Line(long_text, 20.0, True), 1, 10.0)
    assert pdf_parser._is_heading(pdf_parser._Line("x" * 120, 20.0, True), 1, 10.0)


def test_line_ending_in_period_is_not_heading(tmp_path: Path) -> None:
    for style in ("large", "bold"):
        result = _parse(
            tmp_path,
            [["Cover text.", "# A standout sentence.", "Body text."]],
            heading_style=style,
        )

        assert [s.heading for s in result.sections] == [None]
        assert "A standout sentence." in result.sections[0].text


def test_no_bookmarks_no_standouts_gives_no_heading(tmp_path: Path) -> None:
    result = _parse(
        tmp_path,
        [["Cover text.", "# Introduction", "Intro body."], ["# Maintenance", "More."]],
    )

    assert [s.heading for s in result.sections] == [None]
    assert "Introduction" in result.sections[0].text
    assert "Maintenance" in result.sections[0].text


def test_bookmarks_take_precedence_over_fonts(tmp_path: Path) -> None:
    result = _parse(
        tmp_path,
        [["Cover text.", "# Introduction", "Intro body.", "# Not bookmarked", "More."]],
        toc=[(1, "Introduction", 1)],
        heading_style="large",
    )

    assert result.sections == (
        Section(heading=None, text="Cover text.", page_marks=((0, 1),)),
        Section(
            heading="Introduction",
            text="Intro body.\n\nNot bookmarked\n\nMore.",
            page_marks=((0, 1),),
        ),
    )


def _parse_error(path: Path) -> FailureCode:
    with pytest.raises(ParseError) as caught:
        pdf_parser.parse(path)
    return caught.value.code


def test_image_only_raises_no_extractable_text(tmp_path: Path) -> None:
    path = builders.image_only_pdf(tmp_path / "scan.pdf")

    assert _parse_error(path) is FailureCode.NO_EXTRACTABLE_TEXT


def test_encrypted_raises_password_protected(tmp_path: Path) -> None:
    path = builders.encrypted_pdf(tmp_path / "secret.pdf")

    assert _parse_error(path) is FailureCode.PASSWORD_PROTECTED


def test_truncated_raises_unreadable(tmp_path: Path) -> None:
    path = builders.truncated_pdf(tmp_path / "broken.pdf")

    assert _parse_error(path) is FailureCode.UNREADABLE
