"""Sentence splitting, token counting and chunking (R10, R11)."""

import re
from bisect import bisect_right
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Protocol

from app.documents.parsers import Section


class TokenCounter(Protocol):
    def __call__(self, text: str) -> int: ...


_TOKEN_UNITS = re.compile(r"\w+|[^\w\s]")
# 1.3 tokens per unit, as a fraction so the result is exact.
_TOKENS_PER_UNIT_NUM = 13
_TOKENS_PER_UNIT_DEN = 10


def approx_token_count(text: str) -> int:
    """Word runs plus punctuation characters, times 1.3, rounded up (R11)."""
    units = len(_TOKEN_UNITS.findall(text))
    return -(-units * _TOKENS_PER_UNIT_NUM // _TOKENS_PER_UNIT_DEN)


_BOUNDARY = re.compile(
    r"(?P<end>[.!?])\s+(?=[A-Z0-9À-Þ])"  # end mark, whitespace, capital or digit
    r"|\n[ \t\r\f\v]*\n\s*"  # a blank line, with the whitespace that follows it
)
_ABBREVIATIONS = frozenset({"e.g.", "i.e.", "mr.", "mrs.", "ms.", "dr.", "no.", "fig."})
_INITIAL = re.compile(r"[A-Z]\.")
_OPENING_PUNCTUATION = "([{\"'"
# How far back to look for the start of the word before a ``.``. Longer than any
# abbreviation plus opening punctuation, and it keeps skipped boundaries from
# rescanning the whole sentence each time (which made long runs quadratic).
_WORD_LOOKBACK = 32


def split_sentences(text: str) -> list[str]:
    """Split ``text`` into sentences; ``"".join(result) == text`` (R10 step 2).

    Each sentence keeps the whitespace that follows it, so the next one starts
    at its first visible character.
    """
    sentences: list[str] = []
    start = 0
    for match in _BOUNDARY.finditer(text):
        mark = match.start("end")
        if match.group("end") and _ends_with_abbreviation(text, start, mark):
            continue
        sentences.append(text[start : match.end()])
        start = match.end()
    if start < len(text):
        sentences.append(text[start:])
    return sentences


def _ends_with_abbreviation(text: str, start: int, mark: int) -> bool:
    """Whether the word ending at the ``.`` at ``mark`` is a known abbreviation."""
    if text[mark] != ".":
        return False
    low = max(start, mark - _WORD_LOOKBACK)
    word_start = max(text.rfind(ch, low, mark) for ch in " \t\n\r\f\v") + 1
    word = text[max(word_start, low) : mark + 1].lstrip(_OPENING_PUNCTUATION)
    return word.lower() in _ABBREVIATIONS or _INITIAL.fullmatch(word) is not None


@dataclass(frozen=True)
class ChunkDraft:
    ordinal: int
    text: str
    token_count: int
    heading: str | None
    page_start: int | None
    page_end: int | None


@dataclass(frozen=True)
class _Unit:
    """A span of the section text: a whole sentence, or one part of a long one."""

    start: int
    end: int
    whole: bool


_WORD = re.compile(r"\S+")


def chunk(
    sections: Sequence[Section],
    *,
    target_tokens: int,
    overlap_tokens: int,
    count_tokens: TokenCounter = approx_token_count,
) -> list[ChunkDraft]:
    """Cut sections into pieces of whole sentences (R10, contracts/ingestion.md)."""
    drafts: list[ChunkDraft] = []
    for section in sections:
        for start, end in _pack(
            section.text, target_tokens, overlap_tokens, count_tokens
        ):
            text = section.text[start:end]
            page_start = page_end = None
            if section.page_marks:
                page_start = _page_at(section.page_marks, start)
                page_end = _page_at(section.page_marks, end - 1)
            drafts.append(
                ChunkDraft(
                    ordinal=len(drafts),
                    text=text,
                    token_count=count_tokens(text),
                    heading=section.heading,
                    page_start=page_start,
                    page_end=page_end,
                )
            )
    return drafts


def _pack(
    text: str, target: int, overlap: int, count_tokens: TokenCounter
) -> list[tuple[int, int]]:
    """Group the units of one section into ``(start, end)`` spans of the text."""

    def size(units: list[_Unit]) -> int:
        return count_tokens(text[units[0].start : units[-1].end])

    pieces: list[tuple[int, int]] = []
    current: list[_Unit] = []
    for unit in _units(text, target, count_tokens):
        if current and size([*current, unit]) > target:
            pieces.append((current[0].start, current[-1].end))
            current = _overlap(current, overlap, size)
            while current and size([*current, unit]) > target:
                current = current[1:]
        current.append(unit)
    if current:
        pieces.append((current[0].start, current[-1].end))
    return pieces


def _overlap(
    piece: list[_Unit], overlap: int, size: Callable[[list[_Unit]], int]
) -> list[_Unit]:
    """The longest run of trailing whole sentences of ``piece`` within ``overlap``."""
    k = len(piece)
    while k > 0 and piece[k - 1].whole and size(piece[k - 1 :]) <= overlap:
        k -= 1
    return piece[k:]


def _units(text: str, target: int, count_tokens: TokenCounter) -> list[_Unit]:
    """Sentences without surrounding whitespace; long ones cut into parts."""
    units: list[_Unit] = []
    offset = 0
    for sentence in split_sentences(text):
        start = offset + len(sentence) - len(sentence.lstrip())
        end = offset + len(sentence.rstrip())
        offset += len(sentence)
        if start >= end:
            continue
        if count_tokens(text[start:end]) <= target:
            units.append(_Unit(start, end, whole=True))
        else:
            units.extend(_cut_long(text, start, end, target, count_tokens))
    return units


def _cut_long(
    text: str, start: int, end: int, target: int, count_tokens: TokenCounter
) -> list[_Unit]:
    """Cut a too-long sentence at word boundaries into parts of at most ``target``."""
    parts: list[_Unit] = []
    part_start: int | None = None
    part_end = start
    for word in _WORD.finditer(text, start, end):
        if (
            part_start is not None
            and count_tokens(text[part_start : word.end()]) <= target
        ):
            part_end = word.end()
            continue
        if part_start is not None:
            parts.append(_Unit(part_start, part_end, whole=False))
        if count_tokens(word.group()) <= target:
            part_start, part_end = word.start(), word.end()
        else:  # one word longer than the target: cut it by characters
            pieces = _cut_word(text, word.start(), word.end(), target, count_tokens)
            parts.extend(pieces[:-1])
            part_start, part_end = pieces[-1].start, pieces[-1].end
    if part_start is not None:
        parts.append(_Unit(part_start, part_end, whole=False))
    return parts


def _cut_word(
    text: str, start: int, end: int, target: int, count_tokens: TokenCounter
) -> list[_Unit]:
    parts: list[_Unit] = []
    part_start = start
    for position in range(start + 1, end + 1):
        if (
            count_tokens(text[part_start:position]) > target
            and position - 1 > part_start
        ):
            parts.append(_Unit(part_start, position - 1, whole=False))
            part_start = position - 1
    parts.append(_Unit(part_start, end, whole=False))
    return parts


def _page_at(marks: tuple[tuple[int, int], ...], offset: int) -> int:
    """The page of the last mark at or before ``offset``, else the first page."""
    index = bisect_right(marks, offset, key=lambda mark: mark[0]) - 1
    return marks[max(index, 0)][1]
