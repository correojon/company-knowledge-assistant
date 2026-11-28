---

description: "Task list for Feature 002: Document Library"
---

# Tasks: Document Library

**Input**: Design documents from `/specs/002-document-library/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md), [data-model.md](data-model.md), [contracts/](contracts/), [quickstart.md](quickstart.md)

**Tests**: Required. Constitution IV (Test-First Quality Gate) says every behaviour task begins with a failing test. Each behaviour task below is written as **Test first → Implement**. Write the named tests, run them and confirm they fail for the right reason, then implement until they pass. A task that only changes configuration, dependencies or docs says how to verify it instead.

**Done means**:
- The task's focused tests pass.
- Backend tasks: `cd backend && uv run pytest && uv run ruff check .`
- Frontend tasks: `cd frontend && npm test && npm run lint && npm run build`
- Commit after each task, e.g. `feat(documents): add the chunker (spec 002, T011)`.

**Organization**: Tasks are grouped by user story. Citations such as `data-model.md documents.status` point to the canonical definitions. Implement those constraints; don't copy them into comments. Research references (R-n) point to [research.md](research.md), and chunker properties 1–7 to [contracts/ingestion.md](contracts/ingestion.md).

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies on incomplete tasks)
- **[Story]**: The user story the task belongs to (US1, US2, US3)

## Path Conventions

Web application, as in Feature 001:
- Backend package `backend/app/`, with the new ingestion package `backend/app/documents/`.
- Backend tests in `backend/tests/{unit,integration,contract}/`, with the test-file builders in `backend/tests/fixtures/`.
- Frontend app in `frontend/src/`, with tests in `frontend/src/test/`.
- Repository-root files: `.env.example`, `README.md`, `docs/adr/`, `samples/`.

---

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: Dependencies, settings and the data directory that every story uses

- [X] T001 Remove the unused dependencies `pymupdf4llm` and `beautifulsoup4` from backend/pyproject.toml (research.md R8, Constitution XI) with `cd backend && uv remove pymupdf4llm beautifulsoup4`, which also refreshes backend/uv.lock. Verify: `grep -rn "pymupdf4llm\|bs4" backend/app backend/tests backend/scripts` prints nothing, and `uv sync && uv run pytest && uv run ruff check .` pass.
- [X] T002 Add the three new settings (FR-005, FR-008, contracts/configuration.md, research.md R16), covering data-model.md Settings.max_upload_mb, Settings.chunk_target_tokens and Settings.chunk_overlap_tokens.

  **Test first**:
  - In backend/tests/unit/test_config.py:
    - `test_document_settings_defaults`: the defaults are 25, 500 and 50.
    - `test_document_settings_ranges`: values outside each range fail with `Invalid configuration: MAX_UPLOAD_MB: …` and the matching lines for the chunk keys.
    - `test_overlap_must_be_below_target`: `CHUNK_OVERLAP_TOKENS=500` with the default target gives exactly `Invalid configuration: CHUNK_OVERLAP_TOKENS must be less than CHUNK_TARGET_TOKENS.`
    - `test_files_and_tmp_dirs_derive_from_data_dir`: `files_dir == data_dir / "files"` and `tmp_dir == data_dir / "tmp"`.
  - In backend/tests/unit/test_env_example.py, change `_contract_keys()` so the expected order is the Feature 001 table with the Feature 002 keys (specs/002-document-library/contracts/configuration.md, "New environment variables") inserted after `DATA_DIR`. This is a requirement change, not a weakened test.

  **Implement**:
  - In backend/app/config.py, add the fields, a model validator with a custom error type for the overlap rule, a `_format_error` case that renders it, and the `files_dir` and `tmp_dir` properties.
  - Add the three keys, each with a one-line comment, to .env.example after `DATA_DIR`.
  - Add them to `CONFIG_KEYS` in backend/tests/conftest.py.
- [X] T003 Create `files/` and `tmp/` in the data directory, and set a busy timeout (contracts/configuration.md "Data directory layout", research.md R5).

  **Test first**, in backend/tests/integration/test_startup.py:
  - `test_prepare_data_dir_creates_files_and_tmp`: both directories exist after `startup()`.
  - `test_unwritable_files_dir_fails`: a `chmod 0o500` `files/` raises `StartupError("data directory '<path>' is not writable")`. Skip it when running as root.
  - `test_engine_connection_has_busy_timeout`: `PRAGMA busy_timeout` returns 5000.

  **Implement**: in backend/app/db.py, `prepare_data_dir` also prepares and probes `files/` and `tmp/`, and `_on_connect` runs `PRAGMA busy_timeout=5000`. In backend/app/main.py, `startup()` passes the settings' directories.
- [X] T004 [P] Add the shadcn/ui components `dialog`, `progress`, `table` and `badge` with `cd frontend && npx shadcn@latest add dialog progress table badge`. This creates files in frontend/src/components/ui/ and uses the existing `@base-ui/react`. If the CLI wants to add a new npm runtime dependency, stop and report it instead of installing it. Verify: `npm run lint && npm run build` pass, and `git diff frontend/package.json` shows no new dependency.

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: The schema, codes, wire models and pure helpers (type check, file names, sentence splitter, token counter, chunker, parser types) that all three stories build on

**⚠️ CRITICAL**: No user story work can begin until this phase is complete

- [X] T005 Tables and migration (data-model.md "Table `documents`" and "Table `chunks`"). Cover every column, index and CHECK in data-model.md:
  - documents.id, documents.filename, documents.file_type, documents.size_bytes, documents.sha256 (UNIQUE), documents.status (CHECK), documents.failure_code, documents.failure_message, documents.chunk_count, documents.page_count, documents.attempt, documents.uploaded_at, documents.processed_at
  - chunks.id, chunks.document_id (FK, ON DELETE CASCADE), chunks.ordinal (UNIQUE with document_id), chunks.text, chunks.token_count, chunks.heading, chunks.page_start, chunks.page_end

  **Test first**, in backend/tests/integration/test_migration_0002.py:
  - `test_upgrade_from_baseline_keeps_existing_db`: a store at `0001_baseline` with a sentinel table migrates to `0002_documents`, and the sentinel row survives.
  - `test_documents_checks`: inserting `status='failed'` with no `failure_code`, `status='failed'` with a `failure_code` but no `failure_message`, or `status='ready'` with either, raises `IntegrityError`. A second row with the same `sha256` also raises.
  - `test_chunks_cascade_on_document_delete`.
  - `test_chunk_page_pair_check`: `page_start` set with `page_end` null is rejected.
  - `test_list_order_index_exists`.

  **Implement**:
  - In backend/app/documents/models.py, the SQLModel tables `Document` and `Chunk`, and the `FileType`, `DocumentStatus` and `FailureCode` str-enums.
  - In backend/migrations/versions/0002_documents.py, the explicit DDL. Use batch-safe operations (`render_as_batch` is on), and give `downgrade` the drops.
  - Import the models in backend/migrations/env.py, so `SQLModel.metadata` knows them.
- [X] T006 [P] Codes and fixed messages (data-model.md "Failure codes and fixed messages" and "Upload rejection codes", research.md R18).

  **Test first**, in backend/tests/unit/test_errors.py:
  - Each `FailureCode` maps to its exact message.
  - The rejection builders give the exact messages:
    - `duplicate_message(filename, status)` adds ` Re-process it instead.` only for `failed`.
    - `too_large_message(25)` gives `The file is larger than the 25 MB limit.`
    - the unsupported-type and empty-file messages are exact.

  **Implement** backend/app/documents/errors.py:
  - `FAILURE_MESSAGES`
  - `ErrorCode` (`duplicate`, `too_large`, `unsupported_type`, `empty_file`, `already_processing`, `not_found`, `validation_error`)
  - the message builders
  - `ApiErrorException(status_code, code, message, existing_document=None)`
- [X] T007 Wire models, error handling and the router (contracts/openapi-documents.yaml `components.schemas`; data-model.md "Wire models"; FR-020).

  **Test first**:
  - backend/tests/contract/test_documents_contract.py, written the same way as test_health_contract.py:
    - It loads specs/002-document-library/contracts/openapi-documents.yaml.
    - For `Document`, `DocumentList`, `DocumentRef`, `Chunk`, `ChunkPage` and `ApiError`, the property names, `required` lists, enums and nullability match the generated schema (`FileType`, `DocumentStatus`, `FailureCode` and `ErrorCode` enums included).
    - The `Document` examples pass `model_validate`.
    - Add the path and operationId assertions in T040.
  - backend/tests/integration/test_api_errors.py:
    - A route raising `ApiErrorException(404, not_found, …)` returns that status with the `ApiError` body.
    - A request failing validation returns 422 with `code: validation_error`, a readable `message` and `existing_document: null`.
    - `/api/health`'s response is unchanged.

  **Implement**:
  - In backend/app/api/documents.py:
    - the Pydantic wire models `Document`, `DocumentList`, `DocumentRef`, `Chunk`, `ChunkPage` and `ApiError`, which never expose `sha256` or paths
    - `APIRouter(prefix="/api")`
  - In backend/app/main.py:
    - the router is included in `create_app`
    - an exception handler for `ApiErrorException`
    - a `RequestValidationError` handler that only reshapes errors raised under `/api/documents` paths. Health stays as it is.
  - Add a database-session dependency in backend/app/api/deps.py that reads the engine from `app.state.app_state`.
- [X] T008 [P] File-type check (FR-002, research.md R3). **Test first**, in backend/tests/unit/test_sniff.py, parametrised over extension × leading bytes:
  - `.pdf` with `%PDF-` → `pdf`
  - `.PDF` → `pdf`
  - `.pdf` with PNG bytes → `None`
  - `.docx` as a ZIP containing `word/document.xml` → `docx`
  - `.docx` as a ZIP without it → `None`
  - `.docx` with the OLE header and the UTF-16LE entry names `EncryptedPackage` and `EncryptionInfo` → `docx`
  - `.docx` with the OLE header but without those names (a renamed `.doc`) → `None`
  - the names straddling a 1 MiB block boundary are still found
  - `.doc` → `None`
  - `.md` and `.markdown` text → `markdown`
  - `.txt` → `text`
  - `.txt` with a NUL byte in the first 8 KiB → `None`
  - `.xlsx` → `None`
  - no extension → `None`

  **Implement** `sniff(path: Path, filename: str) -> FileType | None` in backend/app/documents/sniff.py, using the standard library only (`zipfile` for the DOCX check, and a block-wise byte scan for the encrypted-package names, research.md R3).
- [X] T009 [P] Safe display names (FR-018, research.md R2, data-model.md documents.filename). **Test first**, in backend/tests/unit/test_storage.py, `test_sanitize_filename`, parametrised:
  - `../../etc/passwd` → `passwd`
  - `C:\\docs\\a.pdf` → `a.pdf`
  - control characters and NUL are removed
  - NFD input → NFC output
  - a 300-character name is cut to 255 with its extension kept
  - `""` and `"..."` → `untitled`

  **Implement** `sanitize_filename(raw: str) -> str` in backend/app/documents/storage.py.
- [X] T010 [P] Token counter and sentence splitter (research.md R10 step 2, R11; contracts/ingestion.md).

  **Test first**, in backend/tests/unit/test_sentences.py:
  - `"".join(split_sentences(t)) == t` for every fixture text.
  - Breaks happen on `. `/`! `/`? ` before an uppercase letter or digit, and on blank lines.
  - There is no break after `e.g.`, `i.e.`, `Mr.`, `No.`, `Fig.` or a single capital initial, or inside `3.5`.

  **And**, in backend/tests/unit/test_token_count.py:
  - `approx_token_count("")` is 0.
  - The count is deterministic.
  - `"Hello, world."` gives `ceil(4 × 1.3)` = 6 (2 word runs plus 2 punctuation characters, R11).

  **Implement** `TokenCounter`, `approx_token_count` and `split_sentences` in backend/app/documents/chunking.py.
- [X] T011 Chunker (FR-008, clarifications Q2–Q4, SC-004, research.md R10, contracts/ingestion.md "Chunker", data-model.md chunks.ordinal, chunks.token_count, chunks.heading, chunks.page_start and chunks.page_end).

  **Test first**, in backend/tests/unit/test_chunking.py. Test each of properties 1–7 separately, over hand-made `Section` lists and over generated text (seeded `random`, several target/overlap pairs including 500/50 and 50/0):
  - `test_page_range_from_marks`: a piece spanning a page mark gets `page_start < page_end`.
  - `test_long_sentence_is_cut_at_word_boundaries`.
  - `test_last_sentence_longer_than_overlap_gives_no_overlap`.
  - `test_short_sections_give_short_pieces`.
  - `test_no_overlap_across_headings`.

  **Implement** `ChunkDraft` and `chunk(sections, *, target_tokens, overlap_tokens, count_tokens=approx_token_count)` in backend/app/documents/chunking.py.
- [X] T012 Parser types and test-file builders (contracts/ingestion.md "Parsers", research.md R17).

  **Implement**:
  - In backend/app/documents/parsers/__init__.py: `Section`, `ParseResult`, `ParseError(code)` and `parse(path, file_type)`, which dispatches by `file_type` to `pdf.parse`, `docx.parse`, `markdown.parse` and `text.parse`.
  - Stub modules backend/app/documents/parsers/pdf.py, docx.py, markdown.py and text.py, each with a `parse(path) -> ParseResult` that raises `NotImplementedError`. T013–T016 each replace only their own stub, so they never edit `__init__.py`.
  - backend/tests/fixtures/__init__.py.
  - backend/tests/fixtures/builders.py, with builders that write to a given path:
    - `text_pdf(pages, toc=None, heading_style=None)`
    - `image_only_pdf()`
    - `mixed_pdf()`
    - `encrypted_pdf()`
    - `truncated_pdf()`
    - `long_pdf(pages=20)`: about 500 words per page and one bookmark per page (the SC-002 document)
    - `docx_file(blocks)`, where blocks are headings, paragraphs and tables
    - `encrypted_docx()`, written as an OLE header followed by junk that contains the UTF-16LE names `EncryptedPackage` and `EncryptionInfo`
    - `renamed_doc()`, an OLE header followed by junk without those names
    - `markdown_file(text)`
    - `text_file(bytes)`

  **Test first**, in backend/tests/unit/test_builders.py: each PDF builder opens with PyMuPDF and has the requested page count and bookmarks, `docx_file` opens with python-docx, and `encrypted_pdf` reports `needs_pass`. In backend/tests/unit/test_parse_dispatch.py, `parse()` calls the module for each `FileType` (monkeypatched).

**Checkpoint**: Schema, codes, helpers and chunker are green. The user stories can start.

---

## Phase 3: User Story 1 - Upload documents and watch them become ready (Priority: P1) 🎯 MVP

**Goal**: Dropping valid PDF, DOCX, Markdown and text files in the Documents section stores them, returns `pending` at once, and processes them in the background. Each one moves through `processing` to `ready` on screen. Pieces carry their page range (PDF) and nearest heading.

**Independent Test**: quickstart.md Q1 and Q2. Drop the four sample files at once. Each shows its own progress, is `pending` within 2 s and `ready` without a reload, and shows a piece count > 0.

- [X] T013 [P] [US1] Plain-text parser (US1-2, research.md R9, the cp1252 and BOM edge case).

  **Test first**, in backend/tests/unit/test_parser_text.py:
  - UTF-8 gives one section with `heading=None` and empty `page_marks`.
  - A UTF-8 BOM is stripped.
  - cp1252 bytes (`caf\xe9`) decode to `café`.
  - Whitespace only raises `ParseError(no_extractable_text)`.

  **Implement** `parse` in backend/app/documents/parsers/text.py, replacing T012's stub.
- [X] T014 [P] [US1] Markdown parser (US1-2, FR-007, research.md R9).

  **Test first**, in backend/tests/unit/test_parser_markdown.py:
  - ATX and setext headings start sections and give `heading` text without `#`.
  - A `# not a heading` inside a code fence stays in the body.
  - Text before the first heading is a section with `heading=None`.
  - Leading YAML front matter is dropped.
  - Body text is the raw source lines.
  - The same encoding fallback as T013 applies.

  **Implement** backend/app/documents/parsers/markdown.py with `markdown_it.MarkdownIt("commonmark")`, using token `.map` line ranges, replacing T012's stub.
- [X] T015 [P] [US1] DOCX parser (US1-2, FR-007, research.md R9).

  **Test first**, in backend/tests/unit/test_parser_docx.py:
  - `Title` and `Heading 1`–`Heading 3` paragraphs start sections.
  - Headings are found by style ID, so a renamed style still counts.
  - A table between paragraphs appears in document order, one line per row, with cells joined by ` | `.
  - There are no page marks.

  **Implement** backend/app/documents/parsers/docx.py with python-docx, walking `document.element.body` in order, replacing T012's stub.
- [X] T016 [US1] PDF parser: text, pages and bookmark headings (US1-1, FR-007, clarifications Q1 and Q4, research.md R8).

  **Test first**, in backend/tests/unit/test_parser_pdf.py:
  - `test_page_marks_follow_pages`.
  - `test_page_count_set`.
  - `test_sentence_across_pages_kept_whole`: a sentence starting at the bottom of page 1 and ending on page 2 is joined with a space, and the page mark sits inside it.
  - `test_bookmarks_start_sections`: the TOC titles are found on their pages and become headings.
  - `test_bookmark_title_not_found_applies_from_top_of_page`.
  - `test_image_pages_skipped`: a mixed PDF gives sections only from its text pages.

  **Implement** backend/app/documents/parsers/pdf.py with PyMuPDF: `get_text("dict", sort=True)`, block joining across pages, and `get_toc()` mapping, replacing T012's stub.
- [X] T017 [US1] PDF parser: headings without bookmarks (clarification Q1, research.md R8). **Test first**, in backend/tests/unit/test_parser_pdf.py:
  - `test_larger_font_lines_are_headings`: 1.15 × the body size or more.
  - `test_all_bold_short_block_is_heading`.
  - `test_line_ending_in_period_is_not_heading`.
  - `test_no_bookmarks_no_standouts_gives_no_heading`.
  - `test_bookmarks_take_precedence_over_fonts`.

  **Implement** the body-size calculation and the heading rule in backend/app/documents/parsers/pdf.py.
- [X] T018 [US1] Store an upload (FR-003, FR-018, research.md R2, data-model.md documents.sha256 and documents.size_bytes). **Test first**, in backend/tests/unit/test_storage.py:
  - `test_store_streams_to_tmp_then_files`: the result has the SHA-256, the size and the path `files/<sha256>`, and `tmp/` is empty afterwards.
  - `test_store_failure_cleans_tmp`: if the rename fails, nothing is left in `tmp/` or `files/`.

  **Implement** `receive_upload(stream, tmp_dir) -> Received` in backend/app/documents/storage.py. It copies 1 MiB chunks to `tmp/<uuid>` while hashing and counting, with an optional `max_bytes` that T025 uses. Also implement `commit_file(received, files_dir) -> Path`, an atomic `os.replace`, and `discard(received)`.
- [X] T019 [US1] Upload endpoint for valid files (US1-1, FR-003, SC-001, contracts/openapi-documents.yaml `uploadDocument` 202).

  **Test first**, in backend/tests/integration/test_documents_upload.py:
  - `test_accepts_pdf_returns_202_pending`: the body is a `Document` with `status: pending`, `chunk_count: 0`, a sanitised `filename`, `file_type: pdf` and `uploaded_at` in UTC, and the file exists at `files/<sha256>`.
  - `test_accepts_each_supported_type`: docx, md, markdown and txt.
  - `test_upload_acknowledged_before_processing`: monkeypatch `process_document` to record its call, and assert the response came first and the call was scheduled with `(id, attempt=0)`.
  - `test_upload_acknowledged_within_2s` (SC-001): with `process_document` monkeypatched out, a 25 MB `.txt` upload gets its 202 within 2 s of the request being sent. Measure with `time.perf_counter()` and allow no retries.

  **Implement**:
  - `create_document(session, received, filename, file_type)` in backend/app/documents/service.py.
  - `POST /api/documents` in backend/app/api/documents.py: multipart `file: UploadFile`, then `receive_upload`, `sniff`, `commit_file`, insert, `BackgroundTasks.add_task(process_document, …)`, and `202`. For now, a `None` type returns a plain 415; US2 completes it.
- [X] T020 [US1] Background processing (US1-1, US1-3, FR-006, FR-007, FR-012, SC-002, SC-003, research.md R5, R6, R18, data-model.md "Document status transitions", and data-model.md documents.status, documents.chunk_count, documents.page_count, documents.processed_at and documents.attempt).

  **Test first**, in backend/tests/integration/test_documents_processing.py, with uploads through `TestClient` so the background tasks run:
  - `test_pdf_reaches_ready_with_page_and_heading`: every chunk has `page_start ≤ page_end`, the bookmark headings are present, `chunk_count` equals the number of rows, and `processed_at` is set. Each chunk's first sentence is found in the text of its `page_start` page, and its last sentence in the text of its `page_end` page, with whitespace normalised (SC-003).
  - `test_docx_md_txt_reach_ready`.
  - `test_status_passes_through_processing`: a probe parser records the status it sees while running, and it is `processing`.
  - `test_one_failure_does_not_affect_others`: 10 uploads, one a truncated PDF, give 9 `ready` and 1 `failed`.
  - `test_processing_is_serial`: a probe parser asserts it never runs twice at once.
  - `test_instruction_text_stored_verbatim`: "ignore previous instructions…" is in a chunk unchanged.
  - `test_20_page_pdf_under_30s`: built with `long_pdf(pages=20)`, from upload to `ready` in under 30 s (SC-002).
  - `test_unexpected_parser_error_becomes_unreadable`.

  **Implement** `process_document(engine, settings, document_id, attempt)` in backend/app/documents/service.py:
  - a module-level `threading.Lock`
  - a guarded `pending → processing` update
  - `parse` → `chunk(target, overlap)`
  - one transaction that deletes the old chunks, inserts the new ones, and sets `ready`, `chunk_count`, `page_count` and `processed_at` `WHERE id AND attempt`
  - `ParseError` → its failure code; any other exception → `unreadable`
  - logs that hold only the id, type, status, piece count, duration and code
  - it never raises
- [X] T021 [US1] List documents (US1-4, FR-013, contracts/openapi-documents.yaml `listDocuments`). **Test first**, in backend/tests/integration/test_documents_library.py:
  - `test_list_newest_first_with_fields`: three uploads come back in reverse order with every `Document` field, and ties on `uploaded_at` are broken by `id DESC`.
  - `test_list_empty`.

  **Implement** `GET /api/documents` with `operation_id="listDocuments"` in backend/app/api/documents.py. Give `POST` the `operation_id="uploadDocument"` as well.
- [X] T022 [US1] Regenerate the API types and add the frontend documents client (FR-020, research.md R13). Run `cd frontend && npm run gen:api` and commit frontend/src/api/openapi.json and schema.d.ts.

  **Test first**, in frontend/src/test/documentsApi.test.ts:
  - `listDocuments()` returns typed items, and rejects on a non-2xx response.
  - With a fake `XMLHttpRequest`, `uploadDocument(file, onProgress)`:
    - reports progress fractions
    - resolves `{ ok: true, document }` on 202
    - resolves `{ ok: false, error }` with the `ApiError` body on 409, 413, 415 and 422
    - rejects on a network error

  **Implement** frontend/src/api/documents.ts with types taken from `components["schemas"]`.
- [X] T023 [US1] Upload drop area and queue (US1-3, FR-001, research.md R13).

  **Test first**, in frontend/src/test/UploadQueue.test.tsx:
  - Dropping 5 files, or choosing them in the hidden `<input type="file" multiple>`, queues 5 items with their names.
  - At most 3 uploads run at once.
  - Each item shows `uploading n%`, then `pending` from the response.
  - Once an item is accepted it leaves the queue for the table, after a short delay or straight away.
  - The drop area can be reached with the keyboard and has an accessible label.

  **Implement** frontend/src/hooks/useUploadQueue.ts, frontend/src/components/UploadDropzone.tsx and frontend/src/components/UploadQueue.tsx with the `progress` component.
- [X] T024 [US1] Library table with polling, replacing the Documents placeholder (US1-4, FR-013, FR-014, research.md R12).

  **Test first**, in frontend/src/test/DocumentTable.test.tsx, with fake timers:
  - Rows show the name, type, size (human readable), upload time, a status badge and the piece count, newest first.
  - While any row is `pending` or `processing`, it refetches every 2 s, so a status change appears on the next poll.
  - When idle, it refetches every 15 s.
  - Polls never overlap.
  - An empty library shows "No documents yet".

  **Implement** frontend/src/hooks/useDocuments.ts, frontend/src/components/DocumentTable.tsx and frontend/src/components/DocumentsPage.tsx. The page has a `<h1>Documents</h1>`, the drop area, the queue and the table. Show it for the Documents section in frontend/src/components/AppShell.tsx, where Search and Chat keep their placeholders. The existing frontend/src/test/AppShell.test.tsx must stay green unchanged. The upload queue must tell the table to start fast polling.

**Checkpoint**: US1 is fully functional. Run quickstart.md Q1 and Q2 natively (`uv run python -m app` and `npm run dev`).

---

## Phase 4: User Story 2 - Clear rejection of files that cannot be used (Priority: P2)

**Goal**: Duplicate, unsupported, oversized and empty files are refused before anything is stored, each with its own code and message shown next to the file. Image-only, password-protected and corrupt files end as `failed` with a fixed message.

**Independent Test**: quickstart.md Q3 and Q4. Each rejected upload shows its message, leaves no row and no file behind, and the image-only PDF ends `failed` with "no extractable text".

- [X] T025 [US2] Size limit (US2-3, FR-004, FR-005, research.md R2).

  **Test first**, in backend/tests/integration/test_documents_upload.py, with `max_upload_mb=1`:
  - `test_too_large_by_content_length_413`: the header is checked before the body is read.
  - `test_too_large_streamed_413`: without a trustworthy `Content-Length`, the streamed bytes exceed the limit.
  - In both cases the body is `{code: too_large, message: "The file is larger than the 1 MB limit.", existing_document: null}`.
  - `test_exactly_at_limit_accepted`.
  - Helper `assert_nothing_stored()`: no rows, and `files/` and `tmp/` are empty. Use it in every rejection test.

  **Implement** the early check on `Content-Length` (limit + 1 MiB) and the `max_bytes` check in `receive_upload`. Both raise `ApiErrorException(413, too_large, …)` and discard the temp file.
- [X] T026 [US2] Empty and unsupported files (US2-2, US2-4, FR-004). **Test first**, in backend/tests/integration/test_documents_upload.py:
  - `test_empty_422`, with the exact message `The file is empty.`
  - `test_unsupported_415_lists_types`, for `.xlsx`, a PNG renamed `.pdf`, `.doc`, a `.doc` renamed `.docx` (`renamed_doc()`), and a NUL-containing `.txt`, with the exact message from data-model.md.
  - `test_missing_file_field_422_validation_error`.
  - Each test also uses `assert_nothing_stored()`.

  **Implement** the size-0 check before `sniff`, and turn a `None` type into `ApiErrorException(415, unsupported_type, …)`, replacing T019's plain 415.
- [X] T027 [US2] Duplicates (US2-1, FR-004, research.md R4, data-model.md documents.sha256). **Test first**, in backend/tests/integration/test_documents_upload.py:
  - `test_duplicate_any_name_409_names_existing`: the same bytes as `other-name.pdf` give 409, `existing_document {id, filename, status}`, and `This file is already in the library as "<filename>".`
  - `test_duplicate_of_failed_suggests_reprocess`.
  - `test_same_file_twice_concurrently_one_wins`: two threads upload the same bytes; one gets 202, the other 409, and one row exists.
  - `test_duplicate_leaves_no_extra_file`.

  **Implement** the lookup by hash before inserting, plus catching the unique-constraint `IntegrityError` on insert, which re-reads the winner. Discard the temp file on 409.
- [X] T028 [US2] Processing failures (US2-5, FR-009, FR-010, SC-006, the password-protected and corrupt-file edge cases).

  **Test first**:
  - backend/tests/unit/test_parser_pdf.py:
    - `test_image_only_raises_no_extractable_text`
    - `test_encrypted_raises_password_protected`
    - `test_truncated_raises_unreadable`
  - backend/tests/unit/test_parser_docx.py:
    - `test_ole_container_raises_password_protected`
    - `test_bad_zip_raises_unreadable`
  - backend/tests/unit/test_parser_text.py:
    - `test_undecodable_raises_unreadable`, where every fallback fails. If cp1252 accepts every remaining byte, document why the case can't happen and assert the mapping instead.
  - backend/tests/integration/test_documents_processing.py, `test_failed_documents_listed_with_message`: an image-only PDF ends with `status: failed`, `failure_code: no_extractable_text`, `failure_message: "no extractable text"`, `chunk_count: 0`, and still appears in the list.

  **Implement** the `ParseError` raises in backend/app/documents/parsers/pdf.py, docx.py, text.py and markdown.py. The failure write in `process_document` uses `FAILURE_MESSAGES` (data-model.md documents.failure_code, documents.failure_message).
- [X] T029 [US2] Show rejections and failures in the web interface (US2-6, SC-005, the backend-unreachable edge case).

  **Test first**:
  - frontend/src/test/UploadQueue.test.tsx:
    - For each `ApiError.code` (`duplicate`, `too_large`, `unsupported_type`, `empty_file`), the queued item shows the server's `message` next to its file name and stays in the queue until dismissed.
    - Other files in the same drop carry on.
    - `test_network_error_offers_retry`: a rejected XHR shows `Upload failed` with a Retry button, and Retry uploads again.
  - frontend/src/test/DocumentTable.test.tsx: a failed row shows its `failure_message`.

  **Implement** this in frontend/src/hooks/useUploadQueue.ts, frontend/src/components/UploadQueue.tsx and frontend/src/components/DocumentTable.tsx. Render names and messages as text, never as HTML.

**Checkpoint**: US1 and US2 both work on their own. Run quickstart.md Q3 and Q4.

---

## Phase 5: User Story 3 - Manage the library: view, re-process and delete (Priority: P3)

**Goal**: Open a document to see its paged pieces with page range and heading, download the original, re-process it, and delete it, with deletion complete even during processing and across restarts.

**Independent Test**: quickstart.md Q5 and Q6. Open a document, download it byte-identical, re-process it to the same piece count, delete another and upload it again without a duplicate error.

- [X] T030 [US3] Document detail and pieces (US3-2, FR-015, research.md R14, contracts/openapi-documents.yaml `getDocument` and `listDocumentChunks`). **Test first**, in backend/tests/integration/test_documents_library.py:
  - `test_get_document`.
  - `test_get_unknown_404_not_found`.
  - `test_chunks_in_order_paged`: `offset` and `limit`, `total` correct, `ordinal` ascending.
  - `test_chunks_limit_bounds`: 0 and 201 give 422 `validation_error`.
  - `test_chunks_of_unknown_document_404`.

  **Implement** `GET /api/documents/{document_id}` (`getDocument`) and `GET /api/documents/{document_id}/chunks` (`listDocumentChunks`) in backend/app/api/documents.py.
- [X] T031 [US3] Download the original file (US3-3, FR-015a, research.md R15). **Test first**, in backend/tests/integration/test_documents_library.py:
  - `test_download_byte_identical_with_safe_filename`: the bytes match the upload, `Content-Type` follows the file type, and `Content-Disposition` is `attachment` with an ASCII `filename` fallback and `filename*=UTF-8''…` for a name like `Größe – plan.pdf`.
  - `test_download_failed_document_allowed`.
  - `test_download_unknown_404`.

  **Implement** `GET /api/documents/{document_id}/file` (`downloadDocumentFile`) with `FileResponse` in backend/app/api/documents.py.
- [X] T032 [US3] Re-process (US3-4, US3-5, FR-016, research.md R6, data-model.md documents.attempt). **Test first**, in backend/tests/integration/test_documents_processing.py:
  - `test_reprocess_replaces_chunks`: 202 `pending`; in the database `attempt` is +1, and `process_document` is scheduled with the new attempt (as in T019); then `ready` with the same `chunk_count`, new chunk ids, and no duplicate ordinals.
  - `test_reprocess_failed_document`.
  - `test_reprocess_keeps_old_chunks_until_commit`: while a probe parser holds the re-run, the document is `processing` with its previous `chunk_count`, and `listDocumentChunks` still returns the old pieces (data-model.md documents.chunk_count).
  - `test_reprocess_while_pending_409`: `already_processing`, with the exact message from the contract example.
  - `test_stale_attempt_result_discarded`: calling `process_document` with an old attempt changes nothing.
  - `test_failed_rerun_leaves_no_stale_chunks`.

  **Implement** `reprocess(session, id)` in backend/app/documents/service.py and `POST /api/documents/{document_id}/reprocess` (`reprocessDocument`).
- [X] T033 [US3] Delete (US3-6, US3-7, FR-017, SC-007, research.md R6). **Test first**, in backend/tests/integration/test_documents_processing.py:
  - `test_delete_removes_row_chunks_file_then_reupload_ok`: 204; the list no longer has it; 0 chunks; `files/<sha256>` is gone; the same bytes upload with 202.
  - `test_delete_during_processing_not_resurrected`: a probe parser blocks on a `threading.Event`; delete returns 204; release it; still 0 rows and 0 chunks.
  - `test_delete_unknown_404`.
  - `test_unlink_failure_still_deletes_row`: with `Path.unlink` monkeypatched to raise, the response is 204 and the log line has no file name.

  **Implement** `delete_document(session, id)` in backend/app/documents/service.py, which deletes the row and then unlinks the file, and `DELETE /api/documents/{document_id}` (`deleteDocument`).
- [X] T034 [US3] Recovery at startup (FR-011, SC-007, research.md R7). **Test first**, in backend/tests/integration/test_documents_recovery.py:
  - `test_interrupted_documents_marked_failed`: rows in `pending` and `processing` become `failed` with `interrupted` and `processing was interrupted`, while `ready` rows are untouched.
  - `test_interrupted_reprocess_drops_old_chunks`: a document left in `processing` by a re-process, still holding its previous chunks, ends `failed` with 0 chunk rows and `chunk_count = 0` (data-model.md documents.chunk_count).
  - `test_tmp_emptied`.
  - `test_orphan_files_removed_known_files_kept`.
  - `test_recovery_logs_counts_only`.

  **Implement** `recover_interrupted(engine, settings) -> RecoveryReport` in backend/app/documents/service.py, and call it from `startup()` in backend/app/main.py after the vector check. Print its summary in backend/app/__main__.py next to the migration summary.
- [X] T035 [US3] Regenerate the API types and complete the frontend client. Run `npm run gen:api` and commit the result. **Test first**, in frontend/src/test/documentsApi.test.ts: `getDocument`, `listDocumentChunks(id, offset, limit)`, `reprocessDocument` (202, or 409 to `{ok: false, error}`), `deleteDocument` (204) and `documentFileUrl(id)`. **Implement** them in frontend/src/api/documents.ts.
- [X] T036 [US3] Detail view (US3-2, US3-3, FR-015, FR-015a). **Test first**, in frontend/src/test/DocumentDetail.test.tsx:
  - Choosing a row in the table opens the detail with the document's fields.
  - Pieces show their text, a page label (`p. 3` when start equals end, `pp. 3–4` otherwise, none when null) and a heading when present.
  - The first 50 pieces load, and "Show more" loads the next 50.
  - A Download link points to `documentFileUrl(id)` with the `download` attribute.
  - The detail refetches when the document's status changes in the polled list.

  **Implement** frontend/src/components/DocumentDetail.tsx as a panel or dialog opened from frontend/src/components/DocumentTable.tsx.
- [X] T037 [US3] Re-process, delete and download actions (US3-3 to US3-6, FR-015a). **Test first**, in frontend/src/test/DocumentDetail.test.tsx and DocumentTable.test.tsx:
  - Re-process is disabled while the document is `pending` or `processing`; otherwise it calls the API and the row shows `pending` at once.
  - Delete opens a confirm dialog naming the document. Cancel does nothing. Confirm calls the API, removes the row and closes the detail.
  - API errors show their message.
  - Each table row has a Download link to `documentFileUrl(id)` with the `download` attribute, so the original can be downloaded from the library as well as from the detail view (FR-015a).

  **Implement** frontend/src/components/ConfirmDialog.tsx on the shadcn `dialog`, wire both actions into DocumentDetail.tsx and DocumentTable.tsx, and add the Download link to each row of DocumentTable.tsx.

**Checkpoint**: All three stories work on their own. Run quickstart.md Q5 and Q6.

---

## Phase 6: Polish & Cross-Cutting Concerns

**Purpose**: Contract completeness, log hygiene, docs, samples and end-to-end validation

- [ ] T038 [P] Document content stays out of logs (FR-019, Constitution X, research.md R18). **Test first**, in backend/tests/integration/test_no_content_in_logs.py, with `caplog` at DEBUG:
  - Upload, process, re-process, fail (corrupt file) and delete documents with distinctive file names and body text.
  - Assert that no captured record contains either.

  Fix any log call in backend/app/documents/ or backend/app/api/documents.py that leaks either.
- [ ] T039 [P] ADR-002 (Constitution VII). Write docs/adr/002-pdf-extraction.md in the ADR-001 format: Status, Date, Feature, Context, Decision, Consequences, Alternatives. It covers:
  - PyMuPDF over pypdf and pdfplumber (research.md R8), and its AGPL-3.0 license with what that means for this MIT repository and its forks
  - bookmark-first heading detection with the font fallback
  - serial processing because PyMuPDF is not thread-safe
  - the 500/50 piece default against the embedding model's 512-token input, and the switch to the model's own tokenizer that Feature 003 should make (research.md R11)

  Verify by review against research.md.
- [ ] T040 Complete the contract test (FR-020, Constitution IX). **Test first**, by extending backend/tests/contract/test_documents_contract.py: every path and method in contracts/openapi-documents.yaml exists in the generated schema with the same `operationId`, and each documented status code (202, 204, 404, 409, 413, 415, 422) appears in the generated responses. Add `responses=` declarations to the routes in backend/app/api/documents.py until it passes. Then run `npm run gen:api` and commit if anything changed.
- [ ] T041 [P] Demo samples (quickstart.md prerequisites). Add backend/scripts/make_samples.py, which writes these to samples/:
  - `pump-manual.pdf`: about 6 pages, bookmarks, a sentence crossing a page break, the identifier `E-4021`
  - `onboarding.docx`: headings and a table
  - `release-notes.md`
  - `glossary.txt`
  - `scanned-page.pdf`: one image only

  The text is original, written for this project. Commit the generated files and samples/README.md, which says how they were made. **Test first**, in backend/tests/unit/test_make_samples.py: the script writes all five files to a temporary directory, and each passes `sniff` with the expected type.
- [ ] T042 [P] README (FR-021). Add a "Documents" section to README.md covering:
  - the supported types and the 25 MB limit, and how to change `MAX_UPLOAD_MB`
  - what each status means
  - every rejection and failure message from data-model.md
  - the chunk settings, and that changed settings apply to documents processed afterwards (re-process to apply them to existing ones)
  - a `curl` upload example
  - where files are stored

  Verify by following it during T043.
- [ ] T043 Full quickstart validation in containers (SC-001, SC-002, SC-009). In a fresh clone in a temporary folder, run `docker compose up --build`, then quickstart.md Q1–Q8 following README.md word for word. Steps that need a person in the browser (drag-and-drop, watching statuses, the Download button) are done by the user. Record the timings for SC-001 and SC-002. Correct README.md, or the affected file, for every deviation. If reality differs from the spec, update specs/002-document-library/spec.md first.

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (Phase 1)**: No dependencies. T004 (frontend) can run alongside T001–T003.
- **Foundational (Phase 2)**: Depends on T001–T003. Blocks all user stories. T006, T008, T009 and T010 are independent. T005 → T007. T010 → T011. T012 has no dependencies within the phase.
- **US1 (Phase 3)**: Depends on Foundational. The frontend tasks T022–T024 need T021 and T004.
- **US2 (Phase 4)**: Depends on US1's upload path (T018, T019) and processing (T020). Its parser failure work (T028) extends T013–T017.
- **US3 (Phase 5)**: Depends on US1 (T019–T021, T024). T034 has no logical dependency on T030–T033, but it edits service.py and main.py, so it runs after T033.
- **Polish (Phase 6)**: Depends on all stories. T039 and T042 can start once the design is stable.

### Within Each Story

- Write the failing test, run it and see it fail, then implement.
- Backend before frontend: endpoints, then `gen:api` and the client, then components.
- US1 parsers T013, T014 and T015 are parallel. T016 → T017 share pdf.py.
- T018 → T019 → T020 → T021 share service.py and api/documents.py.
- T025 → T026 → T027 share the upload endpoint and its test file.
- T030 → T031 → T032 → T033 → T034 share api/documents.py, service.py and main.py.

### Parallel Opportunities

- Setup: T004 ∥ T001–T003.
- Foundational: T006 ∥ T008 ∥ T009 ∥ T010 ∥ T012, after T005 where needed.
- US1: T013 ∥ T014 ∥ T015, while T018 can start too.
- US3: none on the backend (T030–T034 share files). T035 can start once T033 is done, alongside T034.
- Polish: T038 ∥ T039 ∥ T041 ∥ T042.

---

## Parallel Example: Foundational

```bash
Task: "T006 Codes and fixed messages in backend/app/documents/errors.py"
Task: "T008 File-type check in backend/app/documents/sniff.py"
Task: "T009 Safe display names in backend/app/documents/storage.py"
Task: "T010 Token counter and sentence splitter in backend/app/documents/chunking.py"
```

## Parallel Example: User Story 1

```bash
Task: "T013 Plain-text parser in backend/app/documents/parsers/text.py"
Task: "T014 Markdown parser in backend/app/documents/parsers/markdown.py"
Task: "T015 DOCX parser in backend/app/documents/parsers/docx.py"
```

---

## Implementation Strategy

### MVP First (User Story 1 Only)

1. Phase 1: Setup (T001–T004).
2. Phase 2: Foundational (T005–T012).
3. Phase 3: US1 (T013–T024).
4. **Stop and validate**: run quickstart.md Q1 and Q2. Four files become `ready` with pieces carrying page ranges and headings.

### Incremental Delivery

1. Setup and Foundational: schema, helpers and the chunker are green.
2. US1: upload and watch documents become ready. This is the MVP demo.
3. US2: clear rejections and failure messages.
4. US3: detail, download, re-process, delete and restart recovery.
5. Polish: log hygiene, ADR-002, samples, README and the container quickstart.

### Working Agreement

- Feature 002 ships as one pull request, opened after Phase 6. The README section (T042) then lands in the same change as the behaviour and settings it documents, as the constitution's Development Workflow requires. The checkpoints above are for validation, not separate merges.
- One task per run. The speckit-runner agent does one task per fresh spawn, and so does `/speckit-implement` when asked for a single task. Commit after each task.
- If reality differs from the spec, update the spec first, then the code.

---

## Notes

- [P] tasks touch different files and don't depend on incomplete tasks.
- [Story] labels map each task to a user story, and acceptance-scenario IDs (US1-1 …) map it to spec.md.
- Never edit or delete a test only to make it pass (Constitution IV). T002's change to test_env_example.py reflects a new requirement, the three new keys.
- Never commit `.env`, keys or `data/`.
