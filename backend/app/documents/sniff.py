"""Recognise a supported file type from its extension and first bytes (R3)."""

import zipfile
from collections.abc import Iterable
from pathlib import Path, PurePosixPath

from app.documents.models import FileType

PDF_MAGIC = b"%PDF-"
ZIP_MAGIC = b"PK\x03\x04"
OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
DOCX_MAIN_PART = "word/document.xml"
ENCRYPTED_DOCX_ENTRIES = (
    "EncryptedPackage".encode("utf-16-le"),
    "EncryptionInfo".encode("utf-16-le"),
)
TEXT_PROBE_BYTES = 8 * 1024
SCAN_BLOCK_BYTES = 1024 * 1024

EXTENSIONS: dict[str, FileType] = {
    ".pdf": FileType.PDF,
    ".docx": FileType.DOCX,
    ".md": FileType.MARKDOWN,
    ".markdown": FileType.MARKDOWN,
    ".txt": FileType.TEXT,
}


def sniff(path: Path, filename: str) -> FileType | None:
    """Return the file's type, or ``None`` if unsupported or the content mismatches."""
    suffix = PurePosixPath(filename.replace("\\", "/")).suffix.lower()
    file_type = EXTENSIONS.get(suffix)
    if file_type is None:
        return None
    with path.open("rb") as handle:
        head = handle.read(TEXT_PROBE_BYTES)
    match file_type:
        case FileType.PDF:
            matches = head.startswith(PDF_MAGIC)
        case FileType.DOCX:
            matches = _is_docx(path, head)
        case FileType.MARKDOWN | FileType.TEXT:
            matches = b"\x00" not in head
    return file_type if matches else None


def _is_docx(path: Path, head: bytes) -> bool:
    if head.startswith(ZIP_MAGIC):
        try:
            with zipfile.ZipFile(path) as archive:
                return DOCX_MAIN_PART in archive.namelist()
        except zipfile.BadZipFile:
            # A truncated DOCX still names its main part in a local header; it must
            # reach processing and fail there as unreadable (spec edge cases).
            return _contains_all(path, [DOCX_MAIN_PART.encode()])
    if head.startswith(OLE_MAGIC):
        return _contains_all(path, ENCRYPTED_DOCX_ENTRIES)
    return False


def _contains_all(path: Path, needles: Iterable[bytes]) -> bool:
    """Scan the file in overlapping blocks so no needle is missed at a boundary."""
    remaining = set(needles)
    overlap = max(len(needle) for needle in remaining) - 1
    tail = b""
    with path.open("rb") as handle:
        while remaining and (block := handle.read(SCAN_BLOCK_BYTES)):
            window = tail + block
            remaining = {needle for needle in remaining if needle not in window}
            tail = window[-overlap:] if overlap else b""
    return not remaining
