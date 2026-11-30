# Data Model: Document Library (Feature 002)

Tables are SQLModel models in `backend/app/documents/models.py`, created by the Alembic migration `0002_documents`. Wire models (Pydantic) live in `backend/app/api/documents.py` and are mirrored in [contracts/openapi-documents.yaml](contracts/openapi-documents.yaml). Research references (R-n) point to [research.md](research.md).

## Table `documents`

| Column | Type | Null | Rule |
|---|---|---|---|
| `id` | INTEGER PK | no | autoincrement |
| `filename` | TEXT | no | display name, sanitised (R2): basename, no control characters or separators, NFC, 1–255 characters |
| `file_type` | TEXT | no | `pdf` \| `docx` \| `markdown` \| `text` (R3) |
| `size_bytes` | INTEGER | no | 1 ≤ size ≤ `MAX_UPLOAD_MB` × 1 048 576 |
| `sha256` | TEXT(64) | no | **UNIQUE**, lowercase hex of the file bytes; also the stored file name `DATA_DIR/files/<sha256>` (R2, R4) |
| `status` | TEXT | no | `pending` \| `processing` \| `ready` \| `failed` (FR-006); CHECK constraint |
| `failure_code` | TEXT | yes | set only when `status = failed`: `no_extractable_text` \| `password_protected` \| `unreadable` \| `interrupted` |
| `failure_message` | TEXT | yes | set only when `status = failed`; always the fixed text for `failure_code` (table below) |
| `chunk_count` | INTEGER | no | default 0; always equals the number of `chunks` rows of the document. A re-process keeps it until the new run commits, which sets it with the new chunks in the same transaction (0 when the run fails) |
| `page_count` | INTEGER | yes | PDFs only, set by processing |
| `attempt` | INTEGER | no | default 0, +1 on each re-process; guards worker commits (R6) |
| `uploaded_at` | DATETIME (UTC) | no | set on insert |
| `processed_at` | DATETIME (UTC) | yes | set when the status becomes `ready` or `failed` |

Indexes: unique on `sha256`; `uploaded_at DESC, id DESC` for the library order (FR-013).

CHECK constraints:
- `(status = 'failed') = (failure_code IS NOT NULL)`
- `(status = 'failed') = (failure_message IS NOT NULL)` (FR-006: a failed document always carries its message)

## Table `chunks` ("pieces" in the spec)

| Column | Type | Null | Rule |
|---|---|---|---|
| `id` | INTEGER PK | no | autoincrement; Feature 003 uses it as the rowid of its vector and full-text index rows |
| `document_id` | INTEGER FK → `documents.id` | no | **ON DELETE CASCADE** (FR-017) |
| `ordinal` | INTEGER | no | 0-based position in the document; UNIQUE with `document_id` |
| `text` | TEXT | no | non-empty, already trimmed |
| `token_count` | INTEGER | no | 1 ≤ count ≤ `CHUNK_TARGET_TOKENS` (R10, R11) |
| `heading` | TEXT | yes | nearest heading above the piece; null when the piece's section has none (FR-007) |
| `page_start` | INTEGER | yes | PDFs only: 1-based page where the text starts (Q4) |
| `page_end` | INTEGER | yes | PDFs only: page where the text ends; `page_end ≥ page_start` |

CHECK: `(page_start IS NULL) = (page_end IS NULL)`. Foreign keys are already enforced by the engine (`PRAGMA foreign_keys=ON`, Feature 001).

## Failure codes and fixed messages (FR-009, FR-010, FR-011, R18)

| `failure_code` | `failure_message` (shown to the user, exact text) |
|---|---|
| `no_extractable_text` | `no extractable text` |
| `password_protected` | `the file is password-protected` |
| `unreadable` | `the file could not be read` |
| `interrupted` | `processing was interrupted` |

## Upload rejection codes (FR-004; nothing is stored)

| HTTP | `code` | `message` |
|---|---|---|
| 409 | `duplicate` | `This file is already in the library as "<filename>".` For a failed document, ` Re-process it instead.` is added. |
| 413 | `too_large` | `The file is larger than the <N> MB limit.` |
| 415 | `unsupported_type` | `This file type is not supported. Supported types: PDF, DOCX, Markdown (.md, .markdown), plain text (.txt).` |
| 422 | `empty_file` | `The file is empty.` |

Other request errors, such as `409 already_processing`, `404 not_found` and `422 validation_error`, use the same `ApiError` shape ([contracts/openapi-documents.yaml](contracts/openapi-documents.yaml)).

## Document status transitions

```text
                upload accepted
                      │
                      ▼
   ┌──────────►  pending ──── worker takes the lock ───►  processing
   │                                                         │
   │ re-process                                  ┌───────────┴───────────┐
   │ (ready|failed only;                         ▼                       ▼
   │  attempt += 1,                            ready                  failed
   │  chunks kept until                     (chunks written)   (failure_code set, 0 chunks)
   │  the new run commits)                       │                       │
   └─────────────────────────────────────────────┴───────────────────────┘

   startup: pending | processing ──► failed (interrupted, chunks removed)   (R7)
   delete:  any status ──► row removed (chunks cascade), file unlinked (R6)
```

Rules:
- `pending → processing` and `processing → ready|failed` are written only `WHERE id = :id AND attempt = :attempt`. Zero rows updated means the result is discarded (R6).
- Re-processing a document in `pending` or `processing` is refused (`409 already_processing`, FR-016, US3-5).
- On re-process, the previous chunks stay visible until the new run commits. The new run deletes them and inserts the new ones in one transaction. A failed re-run leaves 0 chunks (`chunk_count = 0`), so a document is never `failed` with stale pieces.

## Processing pipeline (in memory, `backend/app/documents/`)

```text
stored file ──► parser (by file_type) ──► list[Section] ──► chunk() ──► list[ChunkDraft] ──► guarded commit
                 pdf.py docx.py              heading,         R10           text, token_count,
                 markdown.py text.py         text,                          heading, page_start,
                                             page_marks                     page_end, ordinal
```

- **`Section`**: `heading: str | None`, `text: str`, `page_marks: list[tuple[int, int]]` (character offset → page, ascending; empty for formats without pages). Text before the first heading forms a section with `heading=None`.
- **`ParseResult`**: `sections: list[Section]`, `page_count: int | None`.
- **`ParseError(code)`**: raised by parsers with one of the failure codes above.
- **`ChunkDraft`**: what `chunk()` returns, the `chunks` columns without ids.

Interfaces are in [contracts/ingestion.md](contracts/ingestion.md).

## Settings added (`app/config.py`)

| Field | Env var | Type | Default | Rule |
|---|---|---|---|---|
| `max_upload_mb` | `MAX_UPLOAD_MB` | int | 25 | 1–1024 |
| `chunk_target_tokens` | `CHUNK_TARGET_TOKENS` | int | 500 | 50–8192 |
| `chunk_overlap_tokens` | `CHUNK_OVERLAP_TOKENS` | int | 50 | 0 ≤ value < `chunk_target_tokens` |

Derived paths: `files_dir = data_dir / "files"` and `tmp_dir = data_dir / "tmp"`. Both are created by `prepare_data_dir`.

## Wire models (summary; full schemas in the OpenAPI contract)

- **`Document`**: `id`, `filename`, `file_type`, `size_bytes`, `status`, `failure_code`, `failure_message`, `chunk_count`, `page_count`, `uploaded_at`, `processed_at`. `sha256`, `attempt` and the stored path are internal and not exposed.
- **`DocumentList`**: `items: Document[]`, newest first (FR-013).
- **`Chunk`**: `id`, `ordinal`, `text`, `token_count`, `heading`, `page_start`, `page_end`.
- **`ChunkPage`**: `items: Chunk[]`, `total`, `offset`, `limit`.
- **`ApiError`**: `code`, `message`, `existing_document: DocumentRef | null`.
- **`DocumentRef`**: `id`, `filename`, `status`.
