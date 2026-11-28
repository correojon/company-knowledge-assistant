# Implementation Plan: Document Library

**Branch**: `002-document-library` | **Date**: 2026-11-28 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/002-document-library/spec.md`

## Summary

Add a document library to the walking skeleton. The flow:
1. **Upload.** The Documents section gets a drag-and-drop and file-picker upload. Each file goes up in its own request with upload progress.
2. **Checks before anything is stored.** The backend rejects duplicates, unsupported types, oversized files and empty files, each with a distinct code and a fixed message.
3. **Storage.** Accepted files are saved by content hash and return `202 pending`.
4. **Processing.** FastAPI `BackgroundTasks` and a process-wide lock process one document at a time:
   - Hand-written parsers turn each file into heading-delimited sections. PDFs use PyMuPDF (bookmarks first, then a font-size and bold fallback), DOCX uses python-docx, Markdown uses markdown-it-py, and plain text is read directly.
   - A hand-written chunker packs whole sentences into pieces of at most 500 tokens, with up to 50 tokens of sentence-aligned overlap. It never crosses a heading and records each piece's page range.
5. **Library actions.** The library lists documents, polls their status, shows paged pieces, and offers download, re-process (guarded by an `attempt` counter) and delete (cascade, then file unlink).
6. **Restarts.** Startup marks interrupted documents as failed and removes orphaned files.

## Technical Context

**Language/Version**: Python 3.12 (backend); TypeScript ~6.0 with React 19 on Node 26 (frontend). Unchanged from Feature 001.

**Primary Dependencies**:
- **Backend, already declared and now used**: PyMuPDF (`pymupdf`), `python-docx`, `markdown-it-py`, `python-multipart`.
- **Backend, removed as unused**: `pymupdf4llm` and `beautifulsoup4` (R8, Constitution XI).
- **Frontend**: no new runtime dependencies. shadcn/ui components (`dialog`, `progress`, `table`, `badge`) are added through the shadcn CLI as source files on the existing `@base-ui/react`.

**Storage**:
- The SQLite file from Feature 001 gains two tables, `documents` and `chunks`, through the Alembic migration `0002_documents`. Chunks delete with their document (`ON DELETE CASCADE`).
- Original files live at `DATA_DIR/files/<sha256>`, and in-flight uploads at `DATA_DIR/tmp/`.

**Testing**:
- pytest:
  - unit tests: chunker property tests, sentence splitter, token counter, file-type sniffing, filename sanitising, one parser test file per format
  - integration tests through `TestClient`: every endpoint and every error code, the processing service, startup recovery
  - contract test against `contracts/openapi-documents.yaml`
- Fixtures are generated in code (R17). The Feature 001 socket guard stays on.
- Vitest with Testing Library: upload queue, document table polling, detail view and confirm dialog.
- CI's contract-drift job is unchanged.

**Target Platform**: Docker Compose on Linux, macOS and Windows/WSL2. Native runs use uv and npm.

**Project Type**: Web application (backend and frontend)

**Performance Goals**:
- An upload is acknowledged within 2 s (SC-001).
- A 20-page text PDF is ready within 30 s (SC-002).
- Status changes are visible within 5 s: 2 s polling while anything is active (FR-014).
- The backend test suite still finishes in under 2 minutes (Feature 001 SC-004).

**Constraints**:
- Zero cost, offline tests, no OCR.
- No queue or worker service (Constitution III).
- Document content and file names never appear in logs (R18).
- PyMuPDF is used from one thread at a time (R5).

**Scale/Scope**:
- One shared library of tens to a few hundred documents, each at most 25 MB.
- 7 endpoints, 2 tables, 4 parsers, 1 chunker.
- 1 page (Documents) with a detail panel.
- 1 ADR (002, PDF extraction).

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Principle | How this plan complies | Status |
|---|---|---|
| I. Zero cost | Only free, local libraries that are already declared; no services | PASS |
| II. Grounded answers | Pieces carry a page range and heading, which is what citations in Features 003 and 004 will show; extraction is deterministic, and nothing is generated | PASS (groundwork) |
| III. Simple by default | Same SQLite file; files on disk; `BackgroundTasks` and a lock instead of a queue (R5); polling instead of SSE (R12); no auth | PASS |
| IV. Test-first | Each acceptance scenario maps to a test written first (Verification map); parsing and chunking get property and fixture tests, as the constitution asks for document parsing; the migration has a test | PASS |
| V. No framework magic | Parsers, sentence splitter, token counter and chunker are hand-written; no LangChain or LlamaIndex splitters; `pymupdf4llm` is removed (R8, R10) | PASS |
| VI. Reproducible | `docker compose up` unchanged; three new settings with defaults in `.env.example` and the parity test; files live on the existing `app-data` volume | PASS |
| VII. Documented decisions | `docs/adr/002-pdf-extraction.md`: PyMuPDF and its AGPL implications, the heading heuristic, the 500-token default and the embedding model's 512-token limit; research.md R1–R18 | PASS |
| VIII. Scope fixed | No OCR (image-only text is reported as "no extractable text"); no auth; no integrations | PASS |
| IX. Clear and stable contracts | Pydantic wire models; `contracts/openapi-documents.yaml` plus a contract test; generated TS types and the existing drift check; `/api/health` unchanged (backward compatible) | PASS |
| X. Security and data stewardship | Content-addressed storage (no path traversal); sanitised display names rendered as text; no content or file names in logs; fixed failure messages; document text stored as data only | PASS |
| XI. Maintainable simplicity | Two unused dependencies removed; no new runtime dependencies; one module per format; one guarded-commit rule for every race (R6) | PASS |
| Tech constraints | Python 3.12, FastAPI, pydantic-settings, SQLModel, SQLite, Alembic, uv; React, TS, Vite, Tailwind; ruff, pytest, Vitest; CI extended, not replaced | PASS |

**Post-design re-check (after Phase 1)**: PASS.
- The design adds two tables, seven endpoints, no services and no runtime dependencies.
- One licensing consequence (PyMuPDF AGPL) is documented in ADR-002 instead of being left implicit.
- The piece size default is 500 tokens, within the 512-token input of the planned embedding model. Feature 003 should replace the approximate token counter with the model's tokenizer to make that limit exact (R11).

## Project Structure

### Documentation (this feature)

```text
specs/002-document-library/
├── plan.md              # This file
├── research.md          # Phase 0: decisions R1–R18
├── data-model.md        # Phase 1: tables, codes and messages, status transitions, pipeline types
├── quickstart.md        # Phase 1: validation runbook Q1–Q8
├── contracts/
│   ├── openapi-documents.yaml   # /api/documents endpoints
│   ├── ingestion.md             # internal parser / chunker / service interfaces
│   └── configuration.md         # new settings, data dir layout
├── checklists/requirements.md
└── tasks.md             # Phase 2 (/speckit-tasks)
```

### Source Code (repository root)

```text
.env.example                         # + MAX_UPLOAD_MB, CHUNK_TARGET_TOKENS, CHUNK_OVERLAP_TOKENS
README.md                            # + Documents section: types, limit, statuses, messages, chunk settings
docs/adr/002-pdf-extraction.md       # new
samples/                             # new: 4 small demo documents + an image-only PDF (quickstart)

backend/
├── pyproject.toml                   # − pymupdf4llm, − beautifulsoup4
├── migrations/versions/0002_documents.py
├── app/
│   ├── config.py                    # + 3 settings, overlap < target validator, files_dir/tmp_dir
│   ├── db.py                        # prepare_data_dir creates files/ and tmp/; busy_timeout pragma
│   ├── main.py                      # startup() calls recover_interrupted; include documents router
│   ├── api/
│   │   └── documents.py             # 7 endpoints, wire models, ApiError handler
│   └── documents/
│       ├── __init__.py
│       ├── models.py                # SQLModel tables Document, Chunk; enums
│       ├── errors.py                # failure and rejection codes, fixed messages
│       ├── storage.py               # stream to tmp + hash + size limit, sniff type, sanitize name, store/unlink
│       ├── sniff.py                 # extension + magic bytes → FileType | None (R3)
│       ├── chunking.py              # approx_token_count, split_sentences, chunk()
│       ├── service.py               # upload, process_document (lock, guarded commit), reprocess, delete, recover_interrupted
│       └── parsers/
│           ├── __init__.py          # Section, ParseResult, ParseError, parse()
│           ├── pdf.py
│           ├── docx.py
│           ├── markdown.py
│           └── text.py
└── tests/
    ├── conftest.py                  # + new CONFIG_KEYS; documents client fixture
    ├── fixtures/builders.py         # PDF/DOCX/MD/TXT builders (R17)
    ├── unit/
    │   ├── test_chunking.py         # properties 1–7 (contracts/ingestion.md)
    │   ├── test_sentences.py
    │   ├── test_sniff.py
    │   ├── test_storage.py          # sanitize, size limit, hash
    │   ├── test_parser_pdf.py
    │   ├── test_parser_docx.py
    │   ├── test_parser_markdown.py
    │   ├── test_parser_text.py
    │   └── test_config.py           # + new settings
    ├── integration/
    │   ├── test_documents_upload.py # 202 / 409 / 413 / 415 / 422, nothing stored on rejection
    │   ├── test_documents_library.py# list order, detail, chunks paging, download, 404s
    │   ├── test_documents_processing.py # pending→processing→ready/failed, re-process, delete races
    │   ├── test_documents_recovery.py   # interrupted → failed, tmp and orphan sweep
    │   ├── test_migration_0002.py
    │   └── test_no_content_in_logs.py
    └── contract/
        └── test_documents_contract.py

frontend/src/
├── api/
│   ├── openapi.json, schema.d.ts    # regenerated
│   └── documents.ts                 # list/get/chunks/reprocess/delete fetch wrappers; uploadDocument (XHR + progress)
├── hooks/
│   ├── useDocuments.ts              # polling 2 s active / 15 s idle (R12)
│   └── useUploadQueue.ts            # per-file state, max 3 concurrent, retry
├── components/
│   ├── DocumentsPage.tsx            # replaces the Documents placeholder
│   ├── UploadDropzone.tsx           # drag-and-drop + file picker (multiple)
│   ├── UploadQueue.tsx              # per-file progress, rejection message, retry
│   ├── DocumentTable.tsx            # name, type, size, uploaded, status badge, pieces, failure message, actions
│   ├── DocumentDetail.tsx           # details, paged pieces with page range + heading, download/re-process/delete
│   ├── ConfirmDialog.tsx
│   └── ui/                          # + dialog, progress, table, badge (shadcn)
└── test/
    ├── documentsApi.test.ts
    ├── UploadQueue.test.tsx
    ├── DocumentTable.test.tsx
    └── DocumentDetail.test.tsx
```

**Structure Decision**: Keep the Feature 001 web-application layout. Ingestion is a new package, `backend/app/documents/`, with the HTTP layer in `app/api/documents.py`, mirroring `app/llm/` and `app/api/health.py`. Parsers sit one per module behind a single `parse()` dispatcher. Feature 003 then adds embedding as a step after chunking in `service.py`, without touching the parsers.

## Verification map (acceptance scenario → test or check)

| Spec item | Verified by |
|---|---|
| US1-1, FR-003, SC-001 | `test_documents_upload.py::test_accepts_pdf_returns_202_pending` (response before processing); `::test_upload_acknowledged_within_2s` (25 MB, timed); `test_documents_processing.py::test_pdf_reaches_ready_with_page_and_heading` |
| US1-2, FR-007 | `test_parser_docx.py` (heading styles, tables, no pages); `test_parser_markdown.py` (ATX/setext, `#` in fences ignored, front matter) |
| US1-3, FR-012, SC-008 | `test_documents_processing.py::test_one_failure_does_not_affect_others` (10 files, one corrupt); `UploadQueue.test.tsx` (per-file state, max 3 concurrent) |
| US1-4, FR-014 | `DocumentTable.test.tsx` with fake timers: status change shown on the next 2 s poll; idle 15 s cadence; quickstart Q1 |
| US1-5, FR-008, SC-004 | `test_chunking.py` properties 1–7 over the fixture corpus plus generated text; `test_sentences.py` (abbreviations, decimals, blank lines) |
| Clarification Q1 (PDF headings) | `test_parser_pdf.py`: bookmarks used; bookmark title not found → top of page; no bookmarks → larger/bold lines; neither → `heading=None` |
| Clarification Q4 (page range), SC-003 | `test_parser_pdf.py::test_sentence_across_pages_kept_whole`; `test_chunking.py::test_page_range_from_marks`; `test_documents_processing.py::test_pdf_reaches_ready_with_page_and_heading` (every chunk has `page_start ≤ page_end`, and its first and last sentences are found on those pages) |
| US2-1, FR-004 duplicate | `test_documents_upload.py::test_duplicate_any_name_409_names_existing`; `::test_same_file_twice_concurrently_one_wins`; `::test_duplicate_of_failed_suggests_reprocess` |
| US2-2 | `test_sniff.py` (table of extension × magic bytes); `test_documents_upload.py::test_unsupported_415_lists_types` (`.xlsx`, renamed PNG, `.doc`, `.doc` renamed `.docx`) |
| US2-3, FR-005 | `test_documents_upload.py::test_too_large_413_states_limit` (with `max_upload_mb=1`; Content-Length early reject and streamed reject) |
| US2-4 | `test_documents_upload.py::test_empty_422` |
| US2-5, FR-009, SC-006 | `test_parser_pdf.py::test_image_only_raises_no_extractable_text`; processing test → `failed`, message `no extractable text`, document listed |
| US2-6, SC-005 | `UploadQueue.test.tsx` (each `ApiError.code` → message next to its file); upload tests assert `files/` and `tmp/` are empty and no row exists after each rejection |
| US3-1, FR-013 | `test_documents_library.py::test_list_newest_first_with_fields`; `DocumentTable.test.tsx` (columns, failure message) |
| US3-2, FR-015 | `test_documents_library.py::test_chunks_in_order_paged`; `DocumentDetail.test.tsx` (page range "p. 3" / "pp. 3–4", heading, Show more) |
| US3-3, FR-015a | `test_documents_library.py::test_download_byte_identical_with_safe_filename` (non-ASCII name, `filename*`); download link tests in `DocumentDetail.test.tsx` and `DocumentTable.test.tsx` |
| US3-4, FR-016 | `test_documents_processing.py::test_reprocess_replaces_chunks` (same count, new ids, no duplicates) |
| US3-5 | `test_documents_processing.py::test_reprocess_while_pending_409`; button disabled in `DocumentDetail.test.tsx` |
| US3-6, FR-017, SC-007 | `test_documents_processing.py::test_delete_removes_row_chunks_file_then_reupload_ok` |
| US3-7 | `test_documents_processing.py::test_delete_during_processing_not_resurrected` (worker paused on an event; delete; resume; 0 rows, 0 chunks) |
| Edge: restart during processing, FR-011 | `test_documents_recovery.py` (pending/processing → failed `interrupted`; tmp emptied; orphan file removed) |
| Edge: password-protected, corrupt | `test_parser_pdf.py`, `test_parser_docx.py` (encrypted → `password_protected`; truncated → `unreadable`) |
| Edge: mixed text/image PDF | `test_parser_pdf.py::test_image_pages_skipped_ready` |
| Edge: cp1252 / BOM text | `test_parser_text.py` |
| Edge: unsafe file names, FR-018 | `test_storage.py::test_sanitize_filename` (`../../etc/passwd`, NUL, 300 characters, empty → `untitled`); stored path is always `files/<sha256>` |
| Edge: "ignore previous instructions" text, FR-019 | `test_documents_processing.py::test_instruction_text_stored_verbatim`; `test_no_content_in_logs.py` (`caplog` has no fixture text or file names) |
| Edge: backend unreachable mid-upload | `UploadQueue.test.tsx::test_network_error_offers_retry` |
| FR-020, Constitution IX | `test_documents_contract.py` (same method as `test_health_contract.py`); CI `contract` job |
| FR-005, FR-008 settings | `test_config.py` (defaults, ranges, overlap < target message); `test_env_example.py` parity (existing) |
| Migration | `test_migration_0002.py`: upgrade from `0001_baseline` with an existing DB; tables, indexes, CHECKs and cascade work |
| SC-002 | `test_documents_processing.py::test_20_page_pdf_under_30s` (`long_pdf(pages=20)`, about 500 words per page with bookmarks; marked `slow` but run in CI); quickstart Q1 |
| FR-021, SC-009 | README review in quickstart Q1–Q7 |

## Implementation order (input for /speckit-tasks)

1. **Settings and data dir**: 3 settings and the validator, `.env.example`, `CONFIG_KEYS`, `files/` and `tmp/` creation, `busy_timeout`. Remove the unused dependencies.
2. **Schema**: SQLModel tables, migration `0002_documents`, migration test.
3. **Pure helpers**: filename sanitising, type sniffing, token counter, sentence splitter.
4. **Chunker**: property tests first, then `chunk()`.
5. **Parsers**: fixture builders first, then text → Markdown → DOCX → PDF (bookmarks, then the font fallback, then failure codes).
6. **Upload endpoint**: streaming storage, the four rejections, `202 pending`, `ApiError` handler, contract test.
7. **Processing service**: lock, guarded commit, status transitions, background scheduling.
8. **Library endpoints**: list, get, chunks paging, download, re-process, delete. Race tests.
9. **Startup recovery** and the log-hygiene test.
10. **Frontend API**: regenerate the types, `documents.ts` (XHR upload with progress).
11. **Frontend UI**: shadcn components, upload queue, table and polling, detail and confirm dialog. Replace the Documents placeholder.
12. **Docs and samples**: ADR-002, README section, `samples/`.
13. **Validation**: quickstart Q1–Q8 in containers.

## Complexity Tracking

No constitution violations to justify.
