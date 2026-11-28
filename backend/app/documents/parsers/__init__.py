"""Parsers: one module per file type, and the types they share (ingestion contract)."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Section:
    heading: str | None
    text: str
    page_marks: tuple[tuple[int, int], ...] = ()
