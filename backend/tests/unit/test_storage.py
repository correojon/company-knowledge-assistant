"""Storage helpers (FR-018, research.md R2, data-model.md documents.filename)."""

import unicodedata

import pytest

from app.documents.storage import sanitize_filename

NFD_NAME = unicodedata.normalize("NFD", "café.pdf")
LONG_NAME = "a" * 296 + ".pdf"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("../../etc/passwd", "passwd"),
        ("C:\\docs\\a.pdf", "a.pdf"),
        ("re\x00po\x07rt\x1f\x7f.pdf", "report.pdf"),
        ("line\nbreak\r\ttab.txt", "linebreaktab.txt"),
        (NFD_NAME, unicodedata.normalize("NFC", "café.pdf")),
        (LONG_NAME, "a" * 251 + ".pdf"),
        ("", "untitled"),
        ("...", "untitled"),
        ("..", "untitled"),
        ("docs/", "untitled"),
        ("\x00\x01", "untitled"),
        ("plain.md", "plain.md"),
    ],
    ids=[
        "posix-traversal",
        "windows-path",
        "control-and-nul",
        "whitespace-controls",
        "nfd-to-nfc",
        "long-name-keeps-extension",
        "empty",
        "three-dots",
        "two-dots",
        "trailing-separator",
        "only-controls",
        "unchanged",
    ],
)
def test_sanitize_filename(raw: str, expected: str) -> None:
    assert sanitize_filename(raw) == expected


def test_sanitized_name_is_at_most_255_characters() -> None:
    assert len(sanitize_filename(LONG_NAME)) == 255
    assert len(sanitize_filename("b" * 400)) == 255
