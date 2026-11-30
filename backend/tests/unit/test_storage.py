"""Storage helpers (FR-018, research.md R2, data-model.md documents.filename)."""

import hashlib
import io
import os
import unicodedata
from pathlib import Path

import pytest

from app.documents import storage
from app.documents.storage import (
    FileTooLargeError,
    commit_file,
    discard,
    receive_upload,
    sanitize_filename,
)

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


@pytest.fixture
def dirs(tmp_path: Path) -> tuple[Path, Path]:
    tmp_dir, files_dir = tmp_path / "tmp", tmp_path / "files"
    tmp_dir.mkdir()
    files_dir.mkdir()
    return tmp_dir, files_dir


def test_store_streams_to_tmp_then_files(dirs: tuple[Path, Path]) -> None:
    tmp_dir, files_dir = dirs
    data = os.urandom(storage.CHUNK_BYTES * 2 + 123)

    received = receive_upload(io.BytesIO(data), tmp_dir)

    assert received.sha256 == hashlib.sha256(data).hexdigest()
    assert received.size_bytes == len(data)
    assert received.path.parent == tmp_dir
    stored = commit_file(received, files_dir)
    assert stored == files_dir / received.sha256
    assert stored.read_bytes() == data
    assert list(tmp_dir.iterdir()) == []


def test_store_empty_stream(dirs: tuple[Path, Path]) -> None:
    tmp_dir, _ = dirs
    received = receive_upload(io.BytesIO(b""), tmp_dir)
    assert received.size_bytes == 0
    assert received.sha256 == hashlib.sha256(b"").hexdigest()


def test_store_failure_cleans_tmp(
    dirs: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    tmp_dir, files_dir = dirs
    received = receive_upload(io.BytesIO(b"hello"), tmp_dir)

    def failing_replace(src: object, dst: object) -> None:
        raise OSError("rename failed")

    monkeypatch.setattr(storage.os, "replace", failing_replace)
    with pytest.raises(OSError, match="rename failed"):
        commit_file(received, files_dir)

    assert list(tmp_dir.iterdir()) == []
    assert list(files_dir.iterdir()) == []


def test_read_failure_cleans_tmp(dirs: tuple[Path, Path]) -> None:
    tmp_dir, _ = dirs

    class BrokenStream(io.RawIOBase):
        def read(self, size: int = -1) -> bytes:
            raise OSError("connection lost")

    with pytest.raises(OSError, match="connection lost"):
        receive_upload(BrokenStream(), tmp_dir)
    assert list(tmp_dir.iterdir()) == []


def test_max_bytes_stops_and_cleans_tmp(dirs: tuple[Path, Path]) -> None:
    tmp_dir, _ = dirs
    with pytest.raises(FileTooLargeError):
        receive_upload(io.BytesIO(b"x" * 11), tmp_dir, max_bytes=10)
    assert list(tmp_dir.iterdir()) == []


def test_max_bytes_allows_exact_limit(dirs: tuple[Path, Path]) -> None:
    tmp_dir, _ = dirs
    received = receive_upload(io.BytesIO(b"x" * 10), tmp_dir, max_bytes=10)
    assert received.size_bytes == 10


def test_discard_removes_tmp_file(dirs: tuple[Path, Path]) -> None:
    tmp_dir, _ = dirs
    received = receive_upload(io.BytesIO(b"hello"), tmp_dir)
    discard(received)
    discard(received)
    assert list(tmp_dir.iterdir()) == []
