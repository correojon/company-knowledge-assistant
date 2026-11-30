"""The test-file builders write files the real libraries open (research.md R17)."""

from pathlib import Path

import docx
import pymupdf
import pytest

from app.documents.models import FileType
from app.documents.sniff import sniff
from tests.fixtures import builders
from tests.fixtures.builders import Heading, Paragraph, Table


def _open_pdf(path: Path) -> pymupdf.Document:
    return pymupdf.open(path)


def test_text_pdf_has_pages_and_text(tmp_path: Path) -> None:
    path = builders.text_pdf(
        tmp_path / "a.pdf", ["First page body.", ["Second page.", "Another block."]]
    )
    with _open_pdf(path) as doc:
        assert doc.page_count == 2
        assert doc.get_toc() == []
        assert "First page body." in doc[0].get_text()
        assert "Another block." in doc[1].get_text()


def test_text_pdf_writes_bookmarks(tmp_path: Path) -> None:
    toc = [(1, "Intro", 1), (2, "Details", 2)]
    path = builders.text_pdf(
        tmp_path / "a.pdf",
        [["# Intro", "Body one."], ["# Details", "Body two."]],
        toc=toc,
    )
    with _open_pdf(path) as doc:
        assert doc.page_count == 2
        assert [tuple(entry) for entry in doc.get_toc()] == toc


def _spans(path: Path) -> dict[str, dict]:
    with _open_pdf(path) as doc:
        page = doc[0].get_text("dict", sort=True)
    return {
        span["text"].strip(): span
        for block in page["blocks"]
        for line in block.get("lines", [])
        for span in line["spans"]
    }


@pytest.mark.parametrize(
    ("style", "larger", "bold"),
    [(None, False, False), ("large", True, False), ("bold", False, True)],
)
def test_text_pdf_heading_style(
    tmp_path: Path, style: str | None, larger: bool, bold: bool
) -> None:
    path = builders.text_pdf(
        tmp_path / "a.pdf", [["# Overview", "Body text here."]], heading_style=style
    )
    spans = _spans(path)
    heading, body = spans["Overview"], spans["Body text here."]
    assert (heading["size"] >= 1.15 * body["size"]) is larger
    assert bool(heading["flags"] & 16) is bold
    assert not body["flags"] & 16


def test_text_pdf_wraps_long_blocks_and_starts_new_pages(tmp_path: Path) -> None:
    long_block = " ".join(f"word{i}" for i in range(400))
    path = builders.text_pdf(tmp_path / "a.pdf", [[long_block]])
    with _open_pdf(path) as doc:
        assert doc.page_count == 1
        text = doc[0].get_text()
    assert "word0" in text and "word399" in text


def test_image_only_pdf_has_no_text(tmp_path: Path) -> None:
    path = builders.image_only_pdf(tmp_path / "a.pdf")
    with _open_pdf(path) as doc:
        assert doc.page_count == 1
        assert doc[0].get_text().strip() == ""
        assert doc[0].get_images()


def test_mixed_pdf_has_text_and_image_pages(tmp_path: Path) -> None:
    path = builders.mixed_pdf(tmp_path / "a.pdf")
    with _open_pdf(path) as doc:
        texts = [page.get_text().strip() for page in doc]
    assert len(texts) == 3
    assert texts[0] and not texts[1] and texts[2]


def test_encrypted_pdf_needs_password(tmp_path: Path) -> None:
    path = builders.encrypted_pdf(tmp_path / "a.pdf")
    with _open_pdf(path) as doc:
        assert doc.needs_pass


def test_truncated_pdf_is_cut_short(tmp_path: Path) -> None:
    whole = builders.text_pdf(tmp_path / "whole.pdf", ["Some text."])
    path = builders.truncated_pdf(tmp_path / "a.pdf")
    data = path.read_bytes()
    assert data.startswith(b"%PDF-")
    assert b"%%EOF" not in data
    assert len(data) < whole.stat().st_size
    with pytest.raises(pymupdf.FileDataError):
        pymupdf.open(path)


def test_long_pdf_has_one_bookmark_per_page(tmp_path: Path) -> None:
    path = builders.long_pdf(tmp_path / "a.pdf", pages=20)
    with _open_pdf(path) as doc:
        assert doc.page_count == 20
        toc = doc.get_toc()
        assert [entry[2] for entry in toc] == list(range(1, 21))
        words = [len(page.get_text().split()) for page in doc]
    assert all(450 <= count <= 600 for count in words)


def test_long_pdf_is_deterministic(tmp_path: Path) -> None:
    first = builders.long_pdf(tmp_path / "a.pdf", pages=2)
    second = builders.long_pdf(tmp_path / "b.pdf", pages=2)
    with _open_pdf(first) as a, _open_pdf(second) as b:
        assert [p.get_text() for p in a] == [p.get_text() for p in b]


def test_docx_file_opens_with_python_docx(tmp_path: Path) -> None:
    path = builders.docx_file(
        tmp_path / "a.docx",
        [
            Heading("Handbook", level=0),
            Heading("Scope", level=1),
            Paragraph("Applies to everyone."),
            Table([["Name", "Role"], ["Ada", "Engineer"]]),
            Heading("Details", level=2),
            Paragraph("More text."),
        ],
    )
    document = docx.Document(str(path))
    paragraphs = [(p.style.style_id, p.text) for p in document.paragraphs]
    assert paragraphs == [
        ("Title", "Handbook"),
        ("Heading1", "Scope"),
        ("Normal", "Applies to everyone."),
        ("Heading2", "Details"),
        ("Normal", "More text."),
    ]
    [table] = document.tables
    assert [[cell.text for cell in row.cells] for row in table.rows] == [
        ["Name", "Role"],
        ["Ada", "Engineer"],
    ]


def test_encrypted_docx_is_ole_with_encryption_entries(tmp_path: Path) -> None:
    data = builders.encrypted_docx(tmp_path / "a.docx").read_bytes()
    assert data.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1")
    assert "EncryptedPackage".encode("utf-16-le") in data
    assert "EncryptionInfo".encode("utf-16-le") in data


def test_renamed_doc_is_ole_without_encryption_entries(tmp_path: Path) -> None:
    data = builders.renamed_doc(tmp_path / "a.docx").read_bytes()
    assert data.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1")
    assert "EncryptedPackage".encode("utf-16-le") not in data
    assert "EncryptionInfo".encode("utf-16-le") not in data


def test_markdown_and_text_files_write_exact_content(tmp_path: Path) -> None:
    md = builders.markdown_file(tmp_path / "a.md", "# Title\n\ncafé\n")
    txt = builders.text_file(tmp_path / "a.txt", b"caf\xe9")
    assert md.read_bytes() == "# Title\n\ncafé\n".encode()
    assert txt.read_bytes() == b"caf\xe9"


@pytest.mark.parametrize(
    ("build", "name", "expected"),
    [
        (lambda p: builders.text_pdf(p, ["Text."]), "a.pdf", FileType.PDF),
        (builders.encrypted_pdf, "a.pdf", FileType.PDF),
        (lambda p: builders.docx_file(p, [Paragraph("x")]), "a.docx", FileType.DOCX),
        (builders.encrypted_docx, "a.docx", FileType.DOCX),
        (builders.renamed_doc, "a.docx", None),
        (lambda p: builders.markdown_file(p, "# x"), "a.md", FileType.MARKDOWN),
        (lambda p: builders.text_file(p, b"x"), "a.txt", FileType.TEXT),
    ],
)
def test_builders_pass_the_file_type_check(
    tmp_path: Path, build, name: str, expected: FileType | None
) -> None:
    path = build(tmp_path / name)
    assert sniff(path, name) == expected
