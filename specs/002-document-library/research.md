# Research: Document Library (Feature 002)

Each entry gives the **Decision**, the **Rationale** and the **Alternatives considered**. Spec references point to [spec.md](spec.md). R-numbers continue independently of Feature 001's research.

## R1. Upload API shape: one file per request

**Decision**: `POST /api/documents` takes one multipart field `file` per request. The web interface sends each dropped file as its own request, at most 3 at a time. Responses:
- `202 Accepted` with the new `Document` (status `pending`).
- `409` duplicate.
- `413` too large.
- `415` unsupported type.
- `422` empty file.

Every rejection has the same body, `ApiError {code, message, existing_document}` ([contracts/openapi-documents.yaml](contracts/openapi-documents.yaml)).

**Rationale**:
- Each file gets its own status, progress and error (US1-3, US2-6, roadmap AC-6) without a batch format that mixes partial successes.
- The status codes are the roadmap's AC-4 (413 and 415). Together with `code`, they give the "reason the web interface can tell apart" (FR-004).
- 202 says what happens: the document exists, and processing follows.

**Alternatives considered**:
- A multi-file request returning a list of per-file results: one slow file holds back every result, and partial failure needs a 207-style body.
- `201 Created`: also correct, but it hides that processing is still to come.

## R2. Enforcing the size limit and storing files

**Decision**:
- The size check runs twice:
  - The endpoint first checks `Content-Length` and rejects anything over `MAX_UPLOAD_MB` + 1 MiB (allowance for multipart overhead) with 413, before reading the body.
  - It then streams the part to `DATA_DIR/tmp/<uuid>` in 1 MiB chunks, computing SHA-256 and counting bytes as it goes, and stops with 413 as soon as the count passes the limit.
- An accepted file is renamed atomically to `DATA_DIR/files/<sha256>`. The stored name never comes from the user (FR-018).
- The display name is the basename of the supplied filename:
  - control characters and path separators stripped
  - Unicode NFC
  - at most 255 characters
  - `"untitled"` if nothing is left

**Rationale**:
- Content addressing makes duplicate detection and storage the same fact, and path traversal impossible.
- Streaming keeps memory flat for 25 MB files and meets SC-001 (hashing 25 MB takes well under a second).
- `MAX_UPLOAD_MB` is checked on the file bytes, not the request size, so the limit means what the message says.

**Alternatives considered**:
- Storing files under their original names: needs collision handling and opens path-traversal risk.
- Storing files in SQLite BLOBs: bloats the single database file and slows backups and vacuums.

## R3. Recognising file types (FR-002)

**Decision**: The type is decided by a small hand-written check of the file extension and the first bytes of the content:

| Extension | Content check | Type |
|---|---|---|
| `.pdf` | starts with `%PDF-` | `pdf` |
| `.docx` | ZIP (`PK\x03\x04`) with `word/document.xml`, or an OLE container (`D0 CF 11 E0`) that holds the `EncryptedPackage` and `EncryptionInfo` entries, which is how Word stores password-protected DOCX | `docx` |
| `.md`, `.markdown` | no NUL byte in the first 8 KiB | `markdown` |
| `.txt` | no NUL byte in the first 8 KiB | `text` |

Anything else, or a mismatch (for example a renamed PNG saved as `.pdf`), gives `415` with `code: unsupported_type`, and the message lists the supported types. Extensions are compared case-insensitively.

**Rationale**:
- The check needs no new dependency and no system library. `python-magic` needs `libmagic` in the image (Constitution XI).
- Accepting the OLE container for `.docx` lets a password-protected DOCX reach processing and fail with "password-protected" (spec edge case), rather than being called "unsupported". `.doc` files are still rejected by extension (Assumptions).
- An old `.doc` file renamed to `.docx` uses the same OLE container, so the container alone is not enough (clarification 2026-11-28). The check scans the file's bytes, in 1 MiB blocks with an overlap so a name is never missed at a block boundary, for the UTF-16LE directory-entry names `EncryptedPackage` and `EncryptionInfo`, which only an encrypted DOCX has. An OLE `.docx` without both is `unsupported_type`. This needs only the standard library and reads at most the 25 MB size limit.

**Alternatives considered**:
- `python-magic` or `filetype`: an extra dependency for four formats.
- Trusting the extension only: fails US2-2, where a renamed image must be rejected.
- Trusting the browser's MIME type: browsers report Markdown inconsistently.

## R4. Duplicates (FR-004, US2-1)

**Decision**:
- `documents.sha256` has a unique index.
- The upload checks for an existing row with that hash and returns 409 with `existing_document {id, filename, status}`.
- The insert itself also catches the unique-constraint error, so two identical files racing in one batch end the same way: the first wins and the second gets 409 naming the first (spec edge case).
- When the existing document has failed, the message adds "re-process it instead".

**Rationale**: The database enforces uniqueness, so no race between the check and the insert can let a duplicate through.

**Alternatives considered**: Checking in application code only: the same file dropped twice at once could slip through.

## R5. Background processing without a queue (FR-003, FR-012, Constitution III)

**Decision**:
- After an accepted upload or a re-process request, the endpoint schedules `process_document(id, attempt)` with FastAPI `BackgroundTasks`.
- The function is synchronous, so Starlette runs it in its thread pool.
- A process-wide `threading.Lock` makes documents process one at a time: a document stays `pending` until it holds the lock, then becomes `processing`.
- SQLite connections set `busy_timeout=5000` so request handlers and the worker never fail with "database is locked".

**Rationale**:
- PyMuPDF is not thread-safe. Its documentation says not to use it from several threads at once, so concurrent parsing is not an option.
- Serial processing matches the spec's scale (tens of documents) and SC-002: about 30 seconds for 20 pages leaves plenty of room.
- No queue, no broker, no extra service.

**Alternatives considered**:
- A `ProcessPoolExecutor`: parallel, but adds process lifecycle and memory cost for no requirement.
- A dedicated worker thread that drains a queue: the same result as the lock, with more code.
- arq, RQ or Celery: ruled out by Constitution III.

## R6. Deleting and re-processing while work is running (FR-016, FR-017, US3-7)

**Decision**: Every document has an `attempt` counter, raised by each re-process. The worker writes its results in one transaction, guarded by `UPDATE documents SET status=…, … WHERE id=:id AND attempt=:attempt`:
- If that updates 0 rows, the document was deleted or re-queued in the meantime, so the transaction is rolled back and the result discarded.
- Chunks are inserted in the same transaction, after the old chunks are deleted, so a re-process replaces them and never duplicates them (US3-4).

Re-processing is refused with `409 already_processing` while the status is `pending` or `processing`.

Delete removes the row first: chunks go through `ON DELETE CASCADE`, and so do Feature 003's index rows later. The stored file is unlinked afterwards. If the unlink fails, the error is logged without any content, and the startup sweep (R7) removes the file later.

**Rationale**: The rule is one atomic, testable check. It needs no locks between the request handlers and the worker, and a deletion during processing can never be undone (FR-017).

**Alternatives considered**: Cancelling the running parse: PyMuPDF has no cancellation, and a stop flag still needs the same guarded commit.

## R7. Recovering after a restart (FR-011, SC-007)

**Decision**: At startup, after migrations and the vector check, `startup()`:
1. sets every `pending` or `processing` document to `failed` with `failure_code=interrupted` and the message "processing was interrupted", and in the same transaction deletes its chunks and sets `chunk_count = 0`. A document interrupted during a re-process still holds its previous pieces, and a failed document never keeps stale pieces;
2. deletes `DATA_DIR/tmp/*`;
3. deletes any file in `DATA_DIR/files/` whose hash has no document row.

It logs counts only.

**Rationale**:
- BackgroundTasks die with the process, so this is the only way to keep the spec's promise that no document stays in "processing" forever.
- Marking documents as failed rather than re-queueing them follows the spec and keeps startup quick.
- The sweep makes deletion complete even after a crash (SC-007).

**Alternatives considered**: Re-queueing interrupted documents automatically: rejected by the spec's edge case. It could also loop forever on a document that crashes the process.

## R8. PDF extraction and headings (FR-007, FR-009, FR-010, clarification Q1)

**Decision**: Use **PyMuPDF**, which is already declared. Blocks come from `page.get_text("dict", sort=True)`, which gives spans with font size and flags (bold = bit 4).

- **Bookmarks first.** If `doc.get_toc()` is not empty, each entry `(level, title, page)` becomes a heading. Its position is the first line on that page whose normalised text equals or starts with the title. If no line matches, the heading applies from the top of the page (spec edge case).
- **Font fallback.** Without bookmarks:
  - The body size is the font size that covers the most characters.
  - A line is a heading if it is at most 120 characters, does not end in `.`, and either its size is at least 1.15 × the body size, or all its spans are bold and it is its own block.
- **Image-only pages.** Pages that give no text are skipped. If no page gives text, the result is `failed / no_extractable_text` with the message "no extractable text" (FR-009). No OCR.
- **Password protection.** `doc.needs_pass` gives `failed / password_protected`.
- **Other errors.** A PyMuPDF open or parse error gives `failed / unreadable`.
- **Page numbers** are the 1-based physical page index (Assumptions).
- **Not used.** `pymupdf4llm` (Markdown conversion) and `beautifulsoup4` stay unused. They are removed from `pyproject.toml` in this feature (Constitution XI): Feature 002 hand-writes its extraction (Constitution V), and no later feature in the roadmap needs either one.

**License note (ADR-002)**: PyMuPDF is dual-licensed: AGPL-3.0, or a commercial license. The repository is MIT and public, which satisfies AGPL's source-availability requirement for the public demo, including the network-use clause. Anyone running a closed fork would need to replace the PDF module or buy the commercial license. This trade-off is recorded in `docs/adr/002-pdf-extraction.md`.

**Probe (2026-11-28, PyMuPDF 2.1)**:
- `get_toc()` returns bookmark entries.
- Span `size` and `flags` (bold = 16) are reported.
- An AES-encrypted PDF reports `needs_pass`.
- A page with only an image returns `""`.

**Alternatives considered**:
- `pypdf` (BSD): permissive, but it gives no reliable span-level font size and is slower.
- `pdfplumber` / `pdfminer.six` (MIT): provide font information, but are 5–10× slower on large files and add a new dependency.
- `pymupdf4llm`: heading detection by its own heuristics, opaque (Constitution V) and harder to test against the spec's rules.

## R9. DOCX, Markdown and plain text (FR-007, edge cases)

**Decision**:
- **DOCX** (python-docx):
  - The body is walked in document order, covering both paragraphs and tables.
  - Paragraphs styled `Title` or `Heading 1`–`Heading 9` (built-in style IDs, so localised style names still work) are headings.
  - Each table row becomes one line, with its cells joined by ` | `.
  - An OLE container (which reaches the parser only when it holds an encrypted package, R3), or a `zipfile` error mentioning encryption, gives `password_protected`. Any other parse error gives `unreadable`.
- **Markdown** (markdown-it-py, CommonMark):
  - The token stream gives the heading lines and their text, so ATX and setext headings are found and a `#` inside a code fence is ignored.
  - Body text is the raw source lines between headings, so code blocks and tables are kept exactly as written.
  - YAML front matter at the very top is dropped.
- **Plain text**: no headings; the whole file is one section.
- **Encoding** (Markdown and text): try UTF-8 with an optional BOM first, then cp1252. Bytes that are invalid in both, or text that is empty after stripping, gives `unreadable` or `no_extractable_text`.
- **No pages**: none of these formats has pages, so `page_start` and `page_end` are null.

**Rationale**: python-docx and markdown-it-py are already declared and well maintained. Using the parser's own headings meets the spec's "heading styles / heading lines" exactly.

**Alternatives considered**:
- Regex `^#` for Markdown headings: wrong inside code fences, and misses setext headings.
- `mammoth` for DOCX: converts to HTML, which we would then have to parse again.

## R10. The chunker (FR-008, clarifications Q2–Q4, SC-004)

**Decision**: A hand-written pure function, `chunk(sections, target_tokens, overlap_tokens, count_tokens) -> list[Chunk]`:

1. **Sections.** Parsers emit `Section(heading, text, page_marks)`. `page_marks` maps character offsets to page numbers. Blocks of the same section on consecutive pages are joined with a single space when the first does not end a sentence, otherwise with `\n\n`, so a sentence that crosses a page break stays one sentence.
2. **Sentences.** A regex sentence splitter breaks on `.`, `!` or `?` followed by whitespace and an uppercase letter or digit, and on blank lines. It does not break after common abbreviations ("e.g.", "i.e.", "Mr.", "No.", "Fig.", single capital initials) or between digits ("3.5").
3. **Packing.** Sentences are added until the next one would pass `target_tokens`.
4. **Overlap.** The next piece starts with the longest run of trailing whole sentences of the previous piece whose total is ≤ `overlap_tokens`. When the last sentence alone is longer than `overlap_tokens`, there is no overlap at that boundary. This keeps "never split a sentence" absolute.
5. **Long sentences.** A sentence longer than `target_tokens` is cut at word boundaries into target-sized parts (the only allowed split, FR-008).
6. **Sections are boundaries.** Each section is chunked on its own, so no piece and no overlap crosses a heading (Q3). Text before the first heading is a section with `heading=None`.
7. **Page range.** `page_start` and `page_end` come from the page marks at the piece's first and last character (Q4).

**Rationale**: The rules are exactly the spec's, so they can be property-tested:
- no sentence is split
- no piece exceeds the target
- the overlap ≤ 50 tokens
- removing the overlaps rebuilds the text (SC-004)
- every piece belongs to one section

**Alternatives considered**:
- LangChain or LlamaIndex splitters: framework magic (Constitution V), and they do not guarantee sentence integrity.
- NLTK punkt or spaCy sentence splitting: more accurate, but a large dependency and a model download. The regex rules are good enough for English business documents, and the fixtures cover the abbreviations.

## R11. Counting tokens

**Decision**: `count_tokens` is a small protocol with a default `ApproxTokenCounter`: one token per run of word characters, plus one per punctuation character, multiplied by 1.3 and rounded up. 1.3 is the usual subword-to-word ratio for English. The chunker receives the counter as a parameter.

**Rationale**:
- The counter is deterministic and needs no network or model download, so tests stay offline (Feature 001 R11).
- Feature 003 can switch in the embedding model's real tokenizer (`tokenizers` is already installed by fastembed) without changing the chunker.

**Embedding limit, and why the default is 500**: `BAAI/bge-small-en-v1.5`, the embedding model chosen in the roadmap, reads at most **512** tokens and silently ignores the rest. The clarified default of 600 would have left the end of the longest pieces unsearchable, so FR-008 was revised to **500 tokens with 50 of overlap**. The 12-token margin covers the two special tokens the model adds to every input, plus a little counting error.

**Residual risk, for Feature 003**: the approximate counter can still undercount for text heavy in identifiers, numbers or rare words, which the real tokenizer splits into more pieces. When Feature 003 adds embeddings, it should switch `count_tokens` to the embedding model's tokenizer so that the 500 limit is exact, and add a test that no stored piece exceeds 512 real tokens. This is noted in `docs/adr/002-pdf-extraction.md` → Consequences.

**Alternatives considered**:
- `tiktoken`: a new dependency, a vocabulary download, and the wrong tokenizer for the embedding model anyway.
- Loading the bge tokenizer now: needs the model files, so either tests use the network or a 700 KB `tokenizer.json` is vendored before the feature that needs it.

## R12. Status updates in the web interface (FR-014, US1-4)

**Decision**: The Documents page polls `GET /api/documents` every **2 s** while any document is `pending` or `processing`, or any upload is in flight. Otherwise it polls every **15 s** so changes made in another tab still appear. Polls run one at a time, as in `useHealth`. An open detail view refetches the document when its status changes.

**Rationale**: 2 s polling plus the worker's status write keeps changes visible within 5 s (FR-014) and is cheap for a local SQLite query. Polling needs nothing new on the server.

**Alternatives considered**: Server-sent events (`sse-starlette` is declared for Feature 004): pushes changes instantly, but adds connection handling and reconnection logic for a 5-second requirement.

## R13. Upload progress in the browser (US1-3, roadmap AC-6)

**Decision**: Uploads use `XMLHttpRequest`, behind a small typed wrapper `uploadDocument(file, onProgress)` in `src/api/documents.ts`, because `fetch` cannot report upload progress. Each queued file shows:
- `uploading n%`, then
- the server's status, or
- its rejection message (US2-6), or
- `upload failed — Retry` on a network error (spec edge case).

The wrapper returns `Document | ApiError`, both typed from the generated schema (Constitution IX).

**Alternatives considered**:
- `fetch` with streaming request bodies: these report how much has been sent to the stream, not how much has reached the server, and need HTTP/2 and duplex streaming.
- axios: a dependency for one feature.

## R14. Document detail and piece pagination (FR-015)

**Decision**:
- `GET /api/documents/{id}` returns the document.
- `GET /api/documents/{id}/chunks?offset=0&limit=50` returns `{items, total}` in document order (`limit` at most 200).
- The detail view shows the first 50 pieces with a "Show more" button.

**Rationale**: A 25 MB PDF can produce thousands of pieces. Paging keeps the response and the DOM small, and the library list stays light (FR-013).

## R15. Downloading the original file (FR-015a, clarification Q5)

**Decision**:
- `GET /api/documents/{id}/file` streams `DATA_DIR/files/<sha256>` with `FileResponse`, the type's MIME type, and `Content-Disposition: attachment` using both a quoted ASCII `filename` fallback and an RFC 5987 `filename*=UTF-8''…` form.
- It works for any status, including `failed`.
- In the web interface it is a plain link with the `download` attribute.

**Rationale**: `attachment` behaves the same for every format (the clarification chose download, not in-browser viewing). The two `Content-Disposition` forms keep non-ASCII names intact in all current browsers.

## R16. Settings added (FR-005, FR-008)

**Decision**: New `Settings` fields, each in `.env.example` with a one-line explanation, and in the conftest's `CONFIG_KEYS` isolation list:

| Variable | Default | Validation |
|---|---|---|
| `MAX_UPLOAD_MB` | `25` | integer, 1–1024 |
| `CHUNK_TARGET_TOKENS` | `500` | integer, 50–8192 |
| `CHUNK_OVERLAP_TOKENS` | `50` | integer, ≥ 0 and < `CHUNK_TARGET_TOKENS` |

Invalid values stop startup with the existing one-line-per-setting messages (Feature 001 FR-011 style). Details are in [contracts/configuration.md](contracts/configuration.md).

## R17. Test fixtures built in code

**Decision**: Test documents are generated by builder functions in `backend/tests/fixtures/builders.py`:
- PyMuPDF writes text PDFs (with and without bookmarks, large and bold headings, text spanning pages), image-only PDFs, mixed PDFs, encrypted PDFs and truncated PDFs.
- python-docx writes DOCX files (with headings and tables).
- Inline strings provide Markdown and text, including cp1252 bytes, a BOM and front matter.

A 20-page PDF builder serves the SC-002 timing check.

**Rationale**: No binary blobs in git. Every fixture is readable and documents what it tests, and the fixtures are the same on every machine.

**Alternatives considered**: Committed sample files: opaque, hard to vary, and they invite licensing questions. Two or three small, freely licensed sample documents are still added under `samples/` for the quickstart demo.

## R18. Keeping document content out of logs (FR-019, Constitution X)

**Decision**:
- Processing logs only the document id, type, status, piece count, duration and `failure_code`. It never logs extracted text, file names or exception messages from parsers, which can quote content.
- `failure_message` is always one of the fixed strings in [data-model.md](data-model.md), never parser output.
- Display names in the UI are rendered as text, never as HTML.

**Rationale**: Fixed messages keep content out of logs and are easy to test (`caplog`). File names can be confidential too.
