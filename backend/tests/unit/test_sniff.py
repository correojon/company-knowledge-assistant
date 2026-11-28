"""File-type check from extension and leading bytes (FR-002, research.md R3)."""

import io
import zipfile
from pathlib import Path

import pytest

from app.documents.models import FileType
from app.documents.sniff import sniff

OLE_HEADER = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
PNG_HEADER = b"\x89PNG\r\n\x1a\n"
ENCRYPTED_PACKAGE = "EncryptedPackage".encode("utf-16-le")
ENCRYPTION_INFO = "EncryptionInfo".encode("utf-16-le")
MIB = 1024 * 1024
DOCX_PARTS = ["[Content_Types].xml", "word/document.xml"]


def _zip(names: list[str]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name in names:
            archive.writestr(name, "<xml/>")
    return buffer.getvalue()


def _ole(*entries: bytes) -> bytes:
    return OLE_HEADER + b"\x00" * 504 + b"".join(e + b"\x00" * 64 for e in entries)


def _straddling_ole() -> bytes:
    """An OLE file whose ``EncryptedPackage`` name crosses the 1 MiB mark."""
    padding = MIB - len(OLE_HEADER) - len(ENCRYPTED_PACKAGE) // 2
    prefix = OLE_HEADER + b"\x00" * padding
    data = prefix + ENCRYPTED_PACKAGE + b"\x00" * 128 + ENCRYPTION_INFO
    assert len(prefix) < MIB < len(prefix) + len(ENCRYPTED_PACKAGE)
    return data


@pytest.mark.parametrize(
    ("filename", "content", "expected"),
    [
        ("report.pdf", b"%PDF-1.7\n...", FileType.PDF),
        ("REPORT.PDF", b"%PDF-1.4\n...", FileType.PDF),
        ("image.pdf", PNG_HEADER + b"\x00" * 32, None),
        ("letter.docx", _zip(DOCX_PARTS), FileType.DOCX),
        ("sheet.docx", _zip(["[Content_Types].xml", "xl/workbook.xml"]), None),
        ("secret.docx", _ole(ENCRYPTION_INFO, ENCRYPTED_PACKAGE), FileType.DOCX),
        ("old.docx", _ole("WordDocument".encode("utf-16-le")), None),
        ("big-secret.docx", _straddling_ole(), FileType.DOCX),
        ("old.doc", _ole(ENCRYPTION_INFO, ENCRYPTED_PACKAGE), None),
        ("notes.md", b"# Title\n\nSome text.\n", FileType.MARKDOWN),
        ("notes.markdown", b"# Title\n", FileType.MARKDOWN),
        ("notes.txt", b"Plain text.\n", FileType.TEXT),
        ("binary.txt", b"abc\x00def", None),
        ("table.xlsx", _zip(["xl/workbook.xml"]), None),
        ("README", b"Plain text.\n", None),
    ],
)
def test_sniff(
    tmp_path: Path, filename: str, content: bytes, expected: FileType | None
) -> None:
    path = tmp_path / "upload.bin"
    path.write_bytes(content)

    assert sniff(path, filename) == expected


def test_nul_after_first_8_kib_is_still_text(tmp_path: Path) -> None:
    path = tmp_path / "upload.bin"
    path.write_bytes(b"a" * 8192 + b"\x00")

    assert sniff(path, "late.txt") == FileType.TEXT


def test_truncated_docx_still_counts_as_docx(tmp_path: Path) -> None:
    """A corrupt DOCX must reach processing and fail there as unreadable."""
    content = _zip(DOCX_PARTS)
    path = tmp_path / "upload.bin"
    path.write_bytes(content[: len(content) // 2 + 40])

    assert sniff(path, "cut.docx") == FileType.DOCX


def test_docx_that_is_not_a_valid_zip_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "upload.bin"
    path.write_bytes(b"PK\x03\x04 not really a zip")

    assert sniff(path, "broken.docx") is None
