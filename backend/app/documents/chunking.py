"""Sentence splitting, token counting and chunking (R10, R11)."""

import re
from typing import Protocol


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
    word_start = max(text.rfind(ch, start, mark) for ch in " \t\n\r\f\v") + 1
    word = text[max(word_start, start) : mark + 1].lstrip(_OPENING_PUNCTUATION)
    return word.lower() in _ABBREVIATIONS or _INITIAL.fullmatch(word) is not None
