"""Sentence splitting (research.md R10 step 2, contracts/ingestion.md)."""

import pytest

from app.documents.chunking import split_sentences

FIXTURE_TEXTS = [
    "",
    "   ",
    "One sentence without an end",
    "First sentence. Second sentence! Third one? 4 items remain.",
    "Leading spaces.  Two spaces before this.\tA tab before this.",
    "Paragraph one ends here\n\nparagraph two is lower case.\n\n\n  Indented third.",
    "See e.g. The Manual, i.e. Volume 2. Mr. Smith and No. 5 met. Fig. 3 shows it.",
    "J. R. R. Tolkien wrote it. Version 3.5 is out. Pi is 3.14159.",
    "Trailing whitespace after the end.   \n",
    "Ünïcödé text. Ëmphasis follows.\r\n\r\nWindows line endings.",
    "What?! Really... Yes. 2024 was a year.",
]


@pytest.mark.parametrize("text", FIXTURE_TEXTS)
def test_join_gives_back_the_text(text: str) -> None:
    assert "".join(split_sentences(text)) == text


@pytest.mark.parametrize("text", FIXTURE_TEXTS)
def test_no_empty_pieces(text: str) -> None:
    assert all(split_sentences(text))


def test_empty_text_gives_no_sentences() -> None:
    assert split_sentences("") == []


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("One. Two.", ["One. ", "Two."]),
        ("One! Two.", ["One! ", "Two."]),
        ("One? Two.", ["One? ", "Two."]),
        ("Total. 42 remain.", ["Total. ", "42 remain."]),
        ("One.\nTwo.", ["One.\n", "Two."]),
        ("ends lower. next lower.", ["ends lower. next lower."]),
        ("no space.Next", ["no space.Next"]),
        ("first part\n\nsecond part", ["first part\n\n", "second part"]),
        ("first part\n  \n\t\nsecond part", ["first part\n  \n\t\n", "second part"]),
        ("single line\nbreak only", ["single line\nbreak only"]),
    ],
    ids=[
        "full-stop",
        "exclamation",
        "question",
        "digit-after",
        "newline-after",
        "lowercase-after",
        "no-whitespace",
        "blank-line",
        "blank-line-with-spaces",
        "single-newline",
    ],
)
def test_breaks(text: str, expected: list[str]) -> None:
    assert split_sentences(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "Use a tool, e.g. Python works.",
        "Use a tool, E.g. Python works.",
        "The tool, i.e. The Hammer, works.",
        "Ask Mr. Smith today.",
        "See item No. 5 here.",
        "See Fig. 3 for details.",
        "Written by J. Smith today.",
        "Version 3.5 is out.",
        "A list (e.g. Apples) works.",
    ],
    ids=[
        "e.g.",
        "E.g.",
        "i.e.",
        "Mr.",
        "No.",
        "Fig.",
        "initial",
        "decimal",
        "e.g.-in-parentheses",
    ],
)
def test_no_break_after_abbreviations(text: str) -> None:
    assert split_sentences(text) == [text]


def test_breaks_after_abbreviation_sentences_resume() -> None:
    text = "Ask Mr. Smith. He knows."
    assert split_sentences(text) == ["Ask Mr. Smith. ", "He knows."]


def test_a_long_run_of_initials_splits_in_linear_time() -> None:
    """Skipped boundaries (initials) must not rescan the whole sentence each time."""
    import time

    text = "A. " * 400_000 + "End."  # about 1.2 MB; quadratic took 10 s here

    started = time.monotonic()
    sentences = split_sentences(text)
    elapsed = time.monotonic() - started

    assert "".join(sentences) == text
    assert sentences == [text]
    assert elapsed < 3
