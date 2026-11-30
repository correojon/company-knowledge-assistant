"""The DOCX parser (US1-2, FR-007, research.md R9)."""

from pathlib import Path

import docx as python_docx
import pytest

from app.documents.models import FailureCode
from app.documents.parsers import ParseError, ParseResult, Section
from app.documents.parsers import docx as docx_parser
from tests.fixtures import builders
from tests.fixtures.builders import DocxBlock, Heading, Paragraph, Table


def _parse(tmp_path: Path, blocks: list[DocxBlock]) -> ParseResult:
    return docx_parser.parse(builders.docx_file(tmp_path / "doc.docx", blocks))


def test_title_and_heading_styles_start_sections(tmp_path: Path) -> None:
    result = _parse(
        tmp_path,
        [
            Heading("Employee handbook", level=0),
            Paragraph("Welcome to the company."),
            Heading("Leave", level=1),
            Paragraph("Staff get 25 days."),
            Heading("Sick leave", level=2),
            Paragraph("Tell your manager."),
            Heading("Notes", level=3),
            Paragraph("Ask HR."),
        ],
    )

    assert result == ParseResult(
        sections=(
            Section(heading="Employee handbook", text="Welcome to the company."),
            Section(heading="Leave", text="Staff get 25 days."),
            Section(heading="Sick leave", text="Tell your manager."),
            Section(heading="Notes", text="Ask HR."),
        ),
        page_count=None,
    )


def test_text_before_the_first_heading_has_no_heading(tmp_path: Path) -> None:
    result = _parse(
        tmp_path,
        [Paragraph("An introduction."), Heading("First"), Paragraph("Body.")],
    )

    assert result.sections == (
        Section(heading=None, text="An introduction."),
        Section(heading="First", text="Body."),
    )


def test_paragraphs_of_a_section_are_separated_by_a_blank_line(
    tmp_path: Path,
) -> None:
    result = _parse(
        tmp_path,
        [Heading("Leave"), Paragraph("First paragraph"), Paragraph("Second one.")],
    )

    assert result.sections == (
        Section(heading="Leave", text="First paragraph\n\nSecond one."),
    )


def test_headings_are_found_by_style_id_when_the_style_is_renamed(
    tmp_path: Path,
) -> None:
    path = builders.docx_file(
        tmp_path / "doc.docx",
        [Heading("Urlaub"), Paragraph("25 Tage."), Heading("Krankheit", level=2)],
    )
    document = python_docx.Document(str(path))
    document.styles["Heading 1"].name = "Überschrift 1"
    document.styles["Heading 2"].name = "Überschrift 2"
    document.add_paragraph("Melden.")
    document.save(str(path))

    result = docx_parser.parse(path)

    assert result.sections == (
        Section(heading="Urlaub", text="25 Tage."),
        Section(heading="Krankheit", text="Melden."),
    )


def test_a_custom_style_named_like_a_heading_is_body_text(tmp_path: Path) -> None:
    path = tmp_path / "doc.docx"
    document = python_docx.Document()
    document.styles.add_style("Fake", 1).name = "Heading 1 copy"
    document.add_paragraph("Not a heading.", style="Heading 1 copy")
    document.save(str(path))

    result = docx_parser.parse(path)

    assert result.sections == (Section(heading=None, text="Not a heading."),)


def test_a_table_appears_in_document_order_one_line_per_row(tmp_path: Path) -> None:
    result = _parse(
        tmp_path,
        [
            Heading("Allowances"),
            Paragraph("Before the table."),
            Table([["Name", "Days"], ["Ann", "3"], ["Bob", "5"]]),
            Paragraph("After the table."),
        ],
    )

    assert result.sections == (
        Section(
            heading="Allowances",
            text=(
                "Before the table.\n\nName | Days\nAnn | 3\nBob | 5\n\nAfter the table."
            ),
        ),
    )


def test_there_are_no_page_marks(tmp_path: Path) -> None:
    result = _parse(
        tmp_path,
        [Heading("One"), Paragraph("Text."), Table([["a", "b"]])],
    )

    assert result.page_count is None
    assert all(section.page_marks == () for section in result.sections)


def test_headings_without_body_text_give_no_section(tmp_path: Path) -> None:
    result = _parse(
        tmp_path,
        [Heading("Handbook", level=0), Heading("Leave"), Paragraph("25 days.")],
    )

    assert result.sections == (Section(heading="Leave", text="25 days."),)


def test_empty_paragraphs_are_skipped(tmp_path: Path) -> None:
    result = _parse(
        tmp_path,
        [Heading("One"), Paragraph(""), Paragraph("Text."), Paragraph("   ")],
    )

    assert result.sections == (Section(heading="One", text="Text."),)


@pytest.mark.parametrize(
    "blocks",
    [[], [Paragraph("   ")], [Heading("Only a heading")], [Table([["", " "]])]],
)
def test_no_body_text_has_no_extractable_text(
    tmp_path: Path, blocks: list[DocxBlock]
) -> None:
    with pytest.raises(ParseError) as caught:
        _parse(tmp_path, blocks)

    assert caught.value.code is FailureCode.NO_EXTRACTABLE_TEXT


def test_ole_container_raises_password_protected(tmp_path: Path) -> None:
    with pytest.raises(ParseError) as caught:
        docx_parser.parse(builders.encrypted_docx(tmp_path / "secret.docx"))

    assert caught.value.code is FailureCode.PASSWORD_PROTECTED


@pytest.mark.parametrize("cut", ["truncated", "not_a_zip"])
def test_bad_zip_raises_unreadable(tmp_path: Path, cut: str) -> None:
    path = builders.docx_file(tmp_path / "doc.docx", [Paragraph("Some text.")])
    data = path.read_bytes()
    path.write_bytes(data[: len(data) // 2] if cut == "truncated" else b"PK\x03\x04")

    with pytest.raises(ParseError) as caught:
        docx_parser.parse(path)

    assert caught.value.code is FailureCode.UNREADABLE


def test_text_inside_block_content_controls_is_kept(tmp_path: Path) -> None:
    """Templates and cover pages keep body text in ``w:sdt`` content controls."""
    from docx.oxml import OxmlElement

    document = python_docx.Document()
    document.add_heading("Policy", level=1)
    wrapped = document.add_paragraph("Text inside a content control.")
    document.add_paragraph("Text after it.")

    sdt = OxmlElement("w:sdt")
    sdt_content = OxmlElement("w:sdtContent")
    wrapped._p.addprevious(sdt)
    sdt.append(OxmlElement("w:sdtPr"))
    sdt.append(sdt_content)
    sdt_content.append(wrapped._p)  # moves the paragraph into the control
    path = tmp_path / "template.docx"
    document.save(str(path))

    result = docx_parser.parse(path)

    assert result.sections == (
        Section(
            heading="Policy",
            text="Text inside a content control.\n\nText after it.",
        ),
    )
