"""The PDF parser (US1-1, FR-007, clarifications Q1 and Q4, research.md R8)."""

from collections.abc import Sequence
from pathlib import Path

from app.documents.chunking import split_sentences
from app.documents.parsers import ParseResult, Section
from app.documents.parsers import pdf as pdf_parser
from tests.fixtures import builders
from tests.fixtures.builders import TocEntry


def _parse(
    tmp_path: Path,
    pages: Sequence[str | Sequence[str]],
    toc: Sequence[TocEntry] | None = None,
) -> ParseResult:
    return pdf_parser.parse(builders.text_pdf(tmp_path / "doc.pdf", pages, toc=toc))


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
