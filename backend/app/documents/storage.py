"""Where uploads are kept and how their display names are made safe (R2)."""

import hashlib
import os
import re
import unicodedata
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

CHUNK_BYTES = 1024 * 1024
MAX_FILENAME_CHARS = 255
FALLBACK_FILENAME = "untitled"
_SEPARATORS = re.compile(r"[/\\]")


def sanitize_filename(raw: str) -> str:
    """Return a safe display name: basename, no control characters, NFC, 1-255 chars."""
    name = unicodedata.normalize("NFC", raw)
    name = _SEPARATORS.split(name)[-1]
    name = "".join(ch for ch in name if unicodedata.category(ch) != "Cc").strip()
    if not name.strip("."):
        return FALLBACK_FILENAME
    return _truncate(name)


def _truncate(name: str) -> str:
    if len(name) <= MAX_FILENAME_CHARS:
        return name
    stem, dot, extension = name.rpartition(".")
    suffix = dot + extension
    if not stem or len(suffix) >= MAX_FILENAME_CHARS:
        return name[:MAX_FILENAME_CHARS]
    return stem[: MAX_FILENAME_CHARS - len(suffix)] + suffix


class FileTooLargeError(Exception):
    """The upload passed `max_bytes`; its temp file has already been removed."""


@dataclass(frozen=True)
class Received:
    """An upload streamed to `tmp/` but not yet committed to `files/`."""

    path: Path
    sha256: str
    size_bytes: int


def receive_upload(
    stream: BinaryIO, tmp_dir: Path, max_bytes: int | None = None
) -> Received:
    """Stream to `tmp/<uuid>` in 1 MiB chunks, hashing and counting bytes."""
    path = tmp_dir / uuid.uuid4().hex
    digest = hashlib.sha256()
    size = 0
    try:
        with path.open("xb") as out:
            while chunk := stream.read(CHUNK_BYTES):
                size += len(chunk)
                if max_bytes is not None and size > max_bytes:
                    raise FileTooLargeError
                digest.update(chunk)
                out.write(chunk)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return Received(path=path, sha256=digest.hexdigest(), size_bytes=size)


def commit_file(received: Received, files_dir: Path) -> Path:
    """Atomically move to `files/<sha256>`; the temp file is gone either way."""
    target = files_dir / received.sha256
    try:
        os.replace(received.path, target)
    except BaseException:
        discard(received)
        raise
    return target


def discard(received: Received) -> None:
    """Remove the temp file, if it is still there."""
    received.path.unlink(missing_ok=True)
