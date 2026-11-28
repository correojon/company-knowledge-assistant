"""Approximate token counting (research.md R11, contracts/ingestion.md)."""

import math

import pytest

from app.documents.chunking import TokenCounter, approx_token_count


def test_empty_text_is_zero() -> None:
    assert approx_token_count("") == 0


def test_whitespace_only_is_zero() -> None:
    assert approx_token_count(" \n\t ") == 0


def test_count_is_deterministic() -> None:
    text = "The quick brown fox, 3.5 times faster; jumps over the lazy dog!"
    assert len({approx_token_count(text) for _ in range(5)}) == 1


def test_hello_world() -> None:
    # 2 word runs ("Hello", "world") + 2 punctuation characters ("," and ".").
    assert approx_token_count("Hello, world.") == math.ceil(4 * 1.3)


@pytest.mark.parametrize(
    ("text", "units"),
    [
        ("word", 1),
        ("two words", 2),
        ("a.b", 3),
        ("snake_case_name", 1),
        ("ten 10 times", 3),
        ("?!", 2),
        ("café", 1),
    ],
)
def test_units_times_one_point_three_rounded_up(text: str, units: int) -> None:
    assert approx_token_count(text) == math.ceil(units * 13 / 10)


def test_approx_token_count_is_a_token_counter() -> None:
    counter: TokenCounter = approx_token_count
    assert counter("one two") == 3
