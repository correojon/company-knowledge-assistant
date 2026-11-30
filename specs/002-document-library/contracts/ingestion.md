# Internal contract: ingestion pipeline (Feature 002)

These are the Python interfaces inside `backend/app/documents/`. Feature 003 adds embedding and indexing behind the same seams, so they are kept stable. Types are listed in [../data-model.md](../data-model.md), and the reasons are in [../research.md](../research.md) (R8–R11).

## Parsers: `app/documents/parsers/`

```python
class ParseError(Exception):
    code: FailureCode            # no_extractable_text | password_protected | unreadable

@dataclass(frozen=True)
class Section:
    heading: str | None
    text: str
    page_marks: tuple[tuple[int, int], ...]   # (char_offset, page), ascending; () if no pages

@dataclass(frozen=True)
class ParseResult:
    sections: tuple[Section, ...]
    page_count: int | None

def parse(path: Path, file_type: FileType) -> ParseResult: ...
#   dispatches to pdf.parse / docx.parse / markdown.parse / text.parse
```

Guarantees:
- Every parser is a pure function of the file bytes, so the same file always gives the same `ParseResult`.
- No parser opens the network, writes files or logs content.
- When the whole document has no non-whitespace text, the parser raises `ParseError(no_extractable_text)`. It never returns an empty result.
- `ParseError` carries only a code. Its message is never shown or logged (R18).

## Sentence splitting and token counting: `app/documents/chunking.py`

```python
class TokenCounter(Protocol):
    def __call__(self, text: str) -> int: ...

def approx_token_count(text: str) -> int: ...        # R11 default
def split_sentences(text: str) -> list[str]: ...    # R10 step 2; "".join(...) == text
```

## Chunker

```python
@dataclass(frozen=True)
class ChunkDraft:
    ordinal: int
    text: str
    token_count: int
    heading: str | None
    page_start: int | None
    page_end: int | None

def chunk(
    sections: Sequence[Section],
    *,
    target_tokens: int,
    overlap_tokens: int,
    count_tokens: TokenCounter = approx_token_count,
) -> list[ChunkDraft]: ...
```

These properties are covered by unit tests (SC-004):
1. `token_count ≤ target_tokens` for every draft.
2. No sentence is split, unless that one sentence is longer than `target_tokens`.
3. Each draft's text lies within one section, and `heading` is that section's heading.
4. The overlap between consecutive drafts of the same section is a run of whole sentences of ≤ `overlap_tokens`. Drafts from different sections share no text.
5. Removing each draft's overlap prefix and joining the drafts gives every sentence of every section, in order.
6. `ordinal` runs 0, 1, 2, … with no gaps.
7. For sections with `page_marks`, `page_start ≤ page_end`, and both are the pages of the draft's first and last character.

## Processing service: `app/documents/service.py`

```python
def process_document(engine: Engine, settings: Settings, document_id: int, attempt: int) -> None:
    """Background entry point. Never raises: every outcome is written as a status (R5, R6)."""

def recover_interrupted(engine: Engine, settings: Settings) -> RecoveryReport: ...   # R7, called by startup()
```

Errors are mapped like this:
- `ParseError` → its code.
- Any other exception from a parser → `unreadable`.
- An exception in the commit itself → `unreadable`, plus a log line with the exception type only.
