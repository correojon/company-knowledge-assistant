"""Where uploads are kept and how their display names are made safe (R2)."""

import re
import unicodedata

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
