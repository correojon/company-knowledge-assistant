"""The chunker (FR-008, SC-004, research.md R10, contracts/ingestion.md)."""

import random
import re
from bisect import bisect_right

import pytest

from app.documents.chunking import (
    ChunkDraft,
    approx_token_count,
    chunk,
    split_sentences,
)
from app.documents.parsers import Section

SIZE_PAIRS = [(500, 50), (50, 0), (50, 20), (120, 30), (200, 0)]
SEEDS = [1, 2, 3]


def _generated_sections(seed: int) -> list[Section]:
    """Sections of sentences made of globally unique words, some sentences very long."""
    rng = random.Random(seed)
    counter = 0
    sections: list[Section] = []
    for index in range(rng.randint(2, 5)):
        sentences: list[str] = []
        for _ in range(rng.randint(1, 40)):
            length = rng.choice([1, 3, 8, 15, 25]) if rng.random() < 0.95 else 420
            words = [f"w{counter + i}" for i in range(length)]
            counter += length
            words[0] = words[0].upper()
            sentences.append(" ".join(words) + rng.choice([".", "!", "?"]))
            sentences.append(rng.choice([" ", " ", "  ", "\n\n"]))
        text = "".join(sentences)
        marks: tuple[tuple[int, int], ...] = ()
        if rng.random() < 0.7:
            offsets = sorted(rng.sample(range(1, len(text)), k=min(4, len(text) - 1)))
            page = rng.randint(1, 5)
            marks = ((0, page), *((o, page + i + 1) for i, o in enumerate(offsets)))
        heading = None if index == 0 and rng.random() < 0.5 else f"Heading {index}"
        sections.append(Section(heading=heading, text=text, page_marks=marks))
    return sections


def _cases() -> list[tuple[int, int, int]]:
    return [(seed, t, o) for seed in SEEDS for t, o in SIZE_PAIRS]


def _section_drafts(
    sections: list[Section], drafts: list[ChunkDraft]
) -> list[tuple[Section, list[ChunkDraft]]]:
    """Group drafts by the section they came from; drafts come out in section order."""
    groups: list[tuple[Section, list[ChunkDraft]]] = []
    it = iter(drafts)
    pending = next(it, None)
    for section in sections:
        own: list[ChunkDraft] = []
        position = 0
        while pending is not None and pending.heading == section.heading:
            found = section.text.find(pending.text, position)
            if found < 0:
                break
            own.append(pending)
            position = found + 1
            pending = next(it, None)
        groups.append((section, own))
    assert pending is None, "a draft does not belong to any section"
    return groups


def _overlap_words(previous: ChunkDraft, current: ChunkDraft) -> int:
    """Number of leading words of ``current`` repeated from the end of ``previous``."""
    prev_words = previous.text.split()
    cur_words = current.text.split()
    for k in range(min(len(prev_words), len(cur_words)), 0, -1):
        if prev_words[-k:] == cur_words[:k]:
            return k
    return 0


def _prefix_with_words(text: str, k: int) -> str:
    matches = list(re.finditer(r"\S+", text))
    return text[: matches[k - 1].end()] if k else ""


def _page_at(marks: tuple[tuple[int, int], ...], offset: int) -> int:
    offsets = [o for o, _ in marks]
    return marks[max(bisect_right(offsets, offset) - 1, 0)][1]


# Properties 1-7, over generated text ------------------------------------------------


@pytest.mark.parametrize(("seed", "target", "overlap"), _cases())
def test_property_1_no_draft_exceeds_target(
    seed: int, target: int, overlap: int
) -> None:
    drafts = chunk(
        _generated_sections(seed), target_tokens=target, overlap_tokens=overlap
    )
    assert drafts
    for draft in drafts:
        assert draft.token_count == approx_token_count(draft.text)
        assert 0 < draft.token_count <= target


@pytest.mark.parametrize(("seed", "target", "overlap"), _cases())
def test_property_2_sentences_are_not_split(
    seed: int, target: int, overlap: int
) -> None:
    sections = _generated_sections(seed)
    drafts = chunk(sections, target_tokens=target, overlap_tokens=overlap)
    for section, own in _section_drafts(sections, drafts):
        for sentence in (s.strip() for s in split_sentences(section.text)):
            if sentence and approx_token_count(sentence) <= target:
                assert any(sentence in d.text for d in own), sentence[:40]


@pytest.mark.parametrize(("seed", "target", "overlap"), _cases())
def test_property_3_drafts_lie_within_one_section(
    seed: int, target: int, overlap: int
) -> None:
    sections = _generated_sections(seed)
    drafts = chunk(sections, target_tokens=target, overlap_tokens=overlap)
    groups = _section_drafts(sections, drafts)
    assert sum(len(own) for _, own in groups) == len(drafts)
    for section, own in groups:
        assert own
        for draft in own:
            assert draft.heading == section.heading
            assert draft.text in section.text
            assert draft.text == draft.text.strip()


@pytest.mark.parametrize(("seed", "target", "overlap"), _cases())
def test_property_4_overlap_is_whole_sentences_within_limit(
    seed: int, target: int, overlap: int
) -> None:
    sections = _generated_sections(seed)
    drafts = chunk(sections, target_tokens=target, overlap_tokens=overlap)
    groups = _section_drafts(sections, drafts)
    for section, own in groups:
        whole = {s.strip() for s in split_sentences(section.text)}
        for previous, current in zip(own, own[1:], strict=False):
            k = _overlap_words(previous, current)
            if not k:
                continue
            shared = _prefix_with_words(current.text, k)
            assert approx_token_count(shared) <= overlap
            for sentence in split_sentences(shared):
                assert sentence.strip() in whole
    for (_, left), (_, right) in zip(groups, groups[1:], strict=False):
        if left and right:
            assert _overlap_words(left[-1], right[0]) == 0


@pytest.mark.parametrize(("seed", "target", "overlap"), _cases())
def test_property_5_removing_overlaps_rebuilds_the_text(
    seed: int, target: int, overlap: int
) -> None:
    sections = _generated_sections(seed)
    drafts = chunk(sections, target_tokens=target, overlap_tokens=overlap)
    for section, own in _section_drafts(sections, drafts):
        words: list[str] = []
        previous: ChunkDraft | None = None
        for draft in own:
            k = _overlap_words(previous, draft) if previous else 0
            words.extend(draft.text.split()[k:])
            previous = draft
        assert words == section.text.split()


@pytest.mark.parametrize(("seed", "target", "overlap"), _cases())
def test_property_6_ordinals_have_no_gaps(seed: int, target: int, overlap: int) -> None:
    drafts = chunk(
        _generated_sections(seed), target_tokens=target, overlap_tokens=overlap
    )
    assert [d.ordinal for d in drafts] == list(range(len(drafts)))


@pytest.mark.parametrize(("seed", "target", "overlap"), _cases())
def test_property_7_page_range_matches_first_and_last_character(
    seed: int, target: int, overlap: int
) -> None:
    sections = _generated_sections(seed)
    drafts = chunk(sections, target_tokens=target, overlap_tokens=overlap)
    for section, own in _section_drafts(sections, drafts):
        position = 0
        for draft in own:
            start = section.text.find(draft.text, position)
            position = start + 1
            if not section.page_marks:
                assert draft.page_start is None and draft.page_end is None
                continue
            end = start + len(draft.text) - 1
            assert draft.page_start == _page_at(section.page_marks, start)
            assert draft.page_end == _page_at(section.page_marks, end)
            assert draft.page_start <= draft.page_end


def test_is_deterministic() -> None:
    sections = _generated_sections(7)
    assert chunk(sections, target_tokens=80, overlap_tokens=20) == chunk(
        sections, target_tokens=80, overlap_tokens=20
    )


# Hand-made cases -------------------------------------------------------------------


def test_page_range_from_marks() -> None:
    first = "Alpha beta gamma delta. " * 3
    second = "Epsilon zeta eta theta. " * 3
    text = (first + second).strip()
    section = Section(heading="Intro", text=text, page_marks=((0, 3), (len(first), 4)))
    drafts = chunk([section], target_tokens=500, overlap_tokens=50)
    assert len(drafts) == 1
    assert (drafts[0].page_start, drafts[0].page_end) == (3, 4)
    assert drafts[0].page_start < drafts[0].page_end


def test_long_sentence_is_cut_at_word_boundaries() -> None:
    words = [f"word{i}" for i in range(200)]
    text = "Short opener. " + " ".join(words) + ". Short closer."
    drafts = chunk([Section(None, text)], target_tokens=50, overlap_tokens=10)
    assert len(drafts) > 4
    assert all(d.token_count <= 50 for d in drafts)
    original = set(text.split())
    for draft in drafts:
        assert set(draft.text.split()) <= original
    rebuilt: list[str] = []
    for previous, draft in zip([None, *drafts], drafts, strict=False):
        k = _overlap_words(previous, draft) if previous else 0
        rebuilt.extend(draft.text.split()[k:])
    assert rebuilt == text.split()


def test_last_sentence_longer_than_overlap_gives_no_overlap() -> None:
    short = "One two."  # 3 units: 4 tokens
    long = "This sentence has quite a few words in it and so it is long."  # 15 units
    text = f"{short} {short} {long} Next sentence starts here."
    drafts = chunk([Section(None, text)], target_tokens=50, overlap_tokens=10)
    assert len(drafts) == 1  # everything fits: no boundary yet
    filler = " ".join(f"Filler sentence number {i}." for i in range(4))  # 5 units each
    text = f"{filler} {long} Next sentence starts here."
    drafts = chunk([Section(None, text)], target_tokens=50, overlap_tokens=10)
    assert len(drafts) == 2
    assert drafts[0].text.endswith(long)
    assert drafts[1].text == "Next sentence starts here."


def test_overlap_takes_the_longest_run_of_trailing_sentences() -> None:
    sentences = [f"Item {i} ok." for i in range(20)]  # 4 units: 6 tokens each
    drafts = chunk(
        [Section(None, " ".join(sentences))], target_tokens=50, overlap_tokens=13
    )
    assert len(drafts) > 1
    for previous, current in zip(drafts, drafts[1:], strict=False):
        # Two trailing sentences (8 units: 11 tokens) fit in 13; three (16) would not.
        tail = " ".join(split_sentences(previous.text)[-2:]).replace("  ", " ")
        assert current.text.startswith(tail)


def test_short_sections_give_short_pieces() -> None:
    sections = [
        Section(None, "Preamble text before any heading."),
        Section("Scope", "This policy covers travel."),
        Section("Limits", "Meals up to 50 EUR per day."),
    ]
    drafts = chunk(sections, target_tokens=500, overlap_tokens=50)
    assert [(d.ordinal, d.heading, d.text) for d in drafts] == [
        (0, None, "Preamble text before any heading."),
        (1, "Scope", "This policy covers travel."),
        (2, "Limits", "Meals up to 50 EUR per day."),
    ]
    assert all(d.token_count < 500 for d in drafts)
    assert all(d.page_start is None and d.page_end is None for d in drafts)


def test_no_overlap_across_headings() -> None:
    body = " ".join(f"Sentence {i} here." for i in range(30))
    sections = [Section("A", body), Section("B", body.replace("here", "below"))]
    drafts = chunk(sections, target_tokens=50, overlap_tokens=20)
    first_b = next(i for i, d in enumerate(drafts) if d.heading == "B")
    assert first_b > 1
    assert "here" not in drafts[first_b].text
    assert drafts[first_b].text.startswith("Sentence 0 below.")
    assert all("below" not in d.text for d in drafts[:first_b])
    # Within a section the overlap does apply.
    assert _overlap_words(drafts[0], drafts[1]) > 0


def test_blank_sections_give_no_pieces() -> None:
    sections = [Section("Empty", "  \n\n "), Section("Full", "Some text.")]
    drafts = chunk(sections, target_tokens=50, overlap_tokens=0)
    assert [(d.ordinal, d.heading) for d in drafts] == [(0, "Full")]


def test_custom_token_counter_is_used() -> None:
    def count_chars(text: str) -> int:
        return len(text)

    text = "Aaaa bbbb. Cccc dddd. Eeee ffff."
    drafts = chunk(
        [Section(None, text)],
        target_tokens=21,
        overlap_tokens=0,
        count_tokens=count_chars,
    )
    assert [d.text for d in drafts] == ["Aaaa bbbb. Cccc dddd.", "Eeee ffff."]
    assert [d.token_count for d in drafts] == [21, 10]
