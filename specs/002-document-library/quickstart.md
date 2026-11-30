# Quickstart and validation: Document Library (Feature 002)

This runbook proves the acceptance scenarios end to end in the running app. Unit and integration tests cover the same scenarios automatically; this guide is for the real-browser check before merge (docs/feature-workflow.md step 7).
- Endpoint shapes: [contracts/openapi-documents.yaml](contracts/openapi-documents.yaml).
- Messages and statuses: [data-model.md](data-model.md).
- Settings: [contracts/configuration.md](contracts/configuration.md).

## Prerequisites

- Feature 001's prerequisites. The app starts with `docker compose up --build`, and the badge shows **Backend: healthy**.
- The demo files in `samples/` (written for this project and added by this feature, so there are no licensing questions):
  - `pump-manual.pdf`: text PDF with bookmarks, more than one page
  - `onboarding.docx`: headings and a table
  - `release-notes.md`
  - `glossary.txt`
  - `scanned-page.pdf`: image only
- Test files made on the spot:
  - `printf '' > /tmp/empty.txt`
  - `head -c 27262976 /dev/urandom > /tmp/big.pdf` (26 MB)
  - `cp frontend/public/favicon.svg /tmp/fake.pdf`
  - A large text PDF for Q5.4 and Q6 (2500 pages, about 20 MB; building it takes about 3 minutes, and processing it about 5 s):
    `cd backend && uv run python -c "from pathlib import Path; from tests.fixtures.builders import long_pdf; long_pdf(Path('/tmp/large.pdf'), pages=2500)"`
    The samples process in well under a second, too fast to act on while they show **processing**.

## Q1. Upload several files and watch them become ready (US1-1 to US1-4, SC-001, SC-002, SC-008)

1. Open http://localhost:5173 and go to **Documents**.
2. Drag `pump-manual.pdf`, `onboarding.docx`, `release-notes.md` and `glossary.txt` onto the drop area at once.

Expected:
- Each file shows its own upload progress, then **pending** within 2 s.
- Each moves to **processing** and then **ready** without a page reload, with each status change visible within 5 s.
- The PDF is ready in under 30 s.
- Every row shows name, type, size, upload time and a piece count > 0, newest first.

## Q2. Pieces carry page range and heading (US1-1, US1-2, US1-5, US3-2, SC-003)

Open `pump-manual.pdf`. Expected:
- Pieces are listed in order, each with text, a page range such as `p. 3` or `pp. 3–4`, and the heading from the PDF's bookmarks.
- No piece mixes text from two headed sections.

Open `onboarding.docx` and `release-notes.md`. Expected: headings come from the document's headings, and no page range is shown.

From the terminal:

```bash
curl -s localhost:8000/api/documents/1/chunks?limit=5
```

Expected: `token_count ≤ 500`, and `page_start`/`page_end` are set for the PDF.

## Q3. Rejections (US2-1 to US2-4, US2-6, SC-005)

Upload each of these from the web interface, one at a time:

| File | Expected message next to the file | Stored? |
|---|---|---|
| `pump-manual.pdf` again, renamed to `copy.pdf` | `This file is already in the library as "pump-manual.pdf".` | no |
| `/tmp/fake.pdf` (an SVG renamed) | `This file type is not supported. Supported types: …` | no |
| any `.xlsx` | same unsupported message | no |
| `/tmp/big.pdf` | `The file is larger than the 25 MB limit.` | no |
| `/tmp/empty.txt` | `The file is empty.` | no |

Then:

```bash
curl -s -o /dev/null -w '%{http_code}\n' -F file=@/tmp/big.pdf localhost:8000/api/documents
```

Expected: `413`. The same command with `/tmp/fake.pdf` prints `415`.

Also check `docker compose exec backend ls /data/files | wc -l`. Expected: the count is unchanged by these uploads.

## Q4. Image-only PDF fails clearly (US2-5, SC-006)

Upload `scanned-page.pdf`. Expected: it ends as **failed** with `no extractable text`, stays in the library, and can be deleted.

## Q5. Download, re-process, delete (US3-3 to US3-7, SC-007, SC-009)

1. **Download.** From the detail view of `pump-manual.pdf`, choose **Download**. Then run `cmp ~/Downloads/pump-manual.pdf samples/pump-manual.pdf`. Expected: no output (byte-identical), and the file has its original name.
2. **Re-process.** Choose **Re-process** on `pump-manual.pdf`. Expected: it goes through processing back to ready, with the same piece count. While it is pending or processing, **Re-process** is disabled.
3. **Delete.** Delete `glossary.txt` and confirm the dialog. Expected:
   - It disappears from the library.
   - `docker compose exec backend sh -c 'ls /data/files | wc -l'` drops by one.
   - Uploading `glossary.txt` again is accepted (not reported as a duplicate).
4. **Delete during processing.** Upload `/tmp/large.pdf` and delete it while it shows **processing** (you have about 5 s, so open its details as soon as it appears). Expected: it does not come back once processing would have finished, and no pieces remain for it:

   ```bash
   curl -s localhost:8000/api/documents                       # not listed
   curl -s -o /dev/null -w '%{http_code}\n' localhost:8000/api/documents/<id>/chunks   # 404
   ```

## Q6. Restart during processing (FR-011)

Upload `/tmp/large.pdf` and run `docker compose restart backend` while it is **processing**. Its processing takes only about 5 s, so start both from the terminal (if `large.pdf` is already in the library, delete it first):

```bash
curl -s -o /dev/null -F file=@/tmp/large.pdf localhost:8000/api/documents && docker compose restart backend
```
 Expected: after the restart it shows **failed** with `processing was interrupted`. Re-process brings it to ready.

## Q7. Configuration (FR-005, FR-008)

1. Set `MAX_UPLOAD_MB=1` in `.env` and run `docker compose up -d backend`. Upload `/tmp/big.pdf` (the samples are all well under 1 MB). Expected: `The file is larger than the 1 MB limit.` Set `MAX_UPLOAD_MB` back to `25` afterwards.
2. Set `CHUNK_OVERLAP_TOKENS=500` and run `docker compose up -d backend`. Expected: the backend refuses to start (`docker compose logs backend` shows `Invalid configuration: CHUNK_OVERLAP_TOKENS must be less than CHUNK_TARGET_TOKENS.`, and the container exits with code 2). Set it back to `50` and run `docker compose up -d`.

## Q8. Automated checks (Constitution IV, IX)

```bash
cd backend && uv run pytest && uv run ruff check .
cd frontend && npm test && npm run lint && npm run build
cd frontend && npm run gen:api && git diff --exit-code -- src/api   # contract is fresh
```

Expected: all pass, offline.

## Validation record (T043, 2026-11-30)

Run against a fresh clone of commit dc51cb8 with `docker compose up --build`, using the fake LLM provider (ports changed to 5174/8001 so the run didn't clash with a stack that was already running).

| Check | Result |
|---|---|
| SC-001: transfer finished to **pending** | API: 0.01 s from upload to 202, and listed 0.05 s or less after the 202. Browser: under 0.5 s. |
| SC-002: 20-page, about 500 words per page PDF with bookmarks, upload to **ready** | API: 0.16 s for `long_pdf(pages=20)`, 40 pieces. Browser (`pump-manual.pdf`): under 0.5 s. |
| SC-009: UI walkthrough using only README.md | Passed: upload, inspect, download, re-process and delete, with no extra instructions. |
| Q1–Q7 | All passed: API steps scripted, browser steps run by the user. |
| Q8 | pytest 759 passed, ruff clean, npm test 92 passed, lint and build clean, `gen:api` gives no diff. |

Deviations found and fixed in this runbook: Q7.1 used `pump-manual.pdf` (13 KB, so a duplicate, not too large). Q5.4 and Q6 had no file that took long enough to process (`/tmp/large.pdf` added). README.md and spec.md needed no changes.
