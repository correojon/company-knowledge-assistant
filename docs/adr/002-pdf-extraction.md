# ADR-002: PDF extraction and piece size

- **Status:** Accepted
- **Date:** 2026-11-29
- **Feature:** 002 document library (FR-007, FR-008, FR-009, FR-010)

## Context

The document library turns uploaded PDF, DOCX, Markdown and text files into pieces for Feature 003 to search. PDFs are the hardest format. For each one we need:

- the text of every page, with the 1-based physical page number, so a piece can name the pages it came from
- the headings, so a piece never crosses a section boundary and can show which section it belongs to
- a clear failure for password-protected PDFs, unreadable PDFs and PDFs that contain only images (no OCR)

The extraction is hand-written (Constitution V) so that its rules are the spec's rules and can be tested against them. The library underneath has to report, for each piece of text, its font size and whether it is bold. It also has to read the PDF's bookmarks (its outline).

The pieces are later embedded by `BAAI/bge-small-en-v1.5`, the roadmap's embedding model. It reads at most 512 tokens per input and silently ignores the rest.

## Decision

### PyMuPDF for PDFs

Use **PyMuPDF** (`pymupdf`, already declared). Text comes from `page.get_text("dict", sort=True)`, which gives spans with their font size and flags (bold is bit 4, value 16). Bookmarks come from `doc.get_toc()`. Password protection is `doc.needs_pass`. A probe on 2026-11-28 with PyMuPDF 2.1 confirmed each of these, and that a page with only an image gives no text.

`pymupdf4llm` and `beautifulsoup4` are no longer declared by the project (T001). `pymupdf4llm` still appears in `uv.lock` and is still installed, because PyMuPDF 2.1 itself depends on it (and on `pymupdf-layout`). Our code doesn't import it.

### Headings: bookmarks first, font size as the fallback

- **Bookmarks.** If the PDF has bookmarks, each entry `(level, title, page)` is a heading. It starts at the first line on that page whose text equals or starts with the title, ignoring case. If no line matches, the heading applies from the top of the page.
- **Font fallback.** Without bookmarks:
  - the body size is the font size that covers the most characters
  - a line is a heading if it has at most 120 characters, doesn't end in `.`, and either its size is at least 1.15 × the body size, or it is bold throughout and is a block of its own

Authors who add bookmarks have already marked the structure, so we trust that first. The font rule covers the many PDFs exported without an outline.

### One document at a time

Documents are processed one at a time: a process-wide `threading.Lock` in `app/documents/service.py` lets only one parse run. PyMuPDF is not thread-safe, and its documentation says not to use it from several threads at once. FastAPI's background tasks run in a thread pool, so without the lock two uploads would parse at the same time. A document waits as `pending` until it holds the lock, then becomes `processing`.

### Pieces of 500 tokens with 50 of overlap

The defaults are `CHUNK_TARGET_TOKENS=500` and `CHUNK_OVERLAP_TOKENS=50`. The clarified default was 600 tokens, which is more than the embedding model's 512-token input, so the end of the longest pieces would never have been searchable. FR-008 was revised to 500. The 12 tokens left over cover the two special tokens the model adds to every input, plus a little counting error.

Tokens are counted with `ApproxTokenCounter`: one token per run of word characters, plus one per punctuation character, times 1.3, rounded up. It needs no model download or network, so tests stay offline. The chunker receives the counter as a parameter, so it can be replaced without changing the chunker.

## Consequences

- **License.** PyMuPDF is dual-licensed: AGPL-3.0, or a commercial license from Artifex. This repository is MIT-licensed and public, which meets the AGPL's requirement to make the source available, including its network-use clause for the public demo. The MIT license still applies to our own code, but anyone who distributes or runs the application as a whole takes on the AGPL's terms through PyMuPDF. A fork that wants to stay closed-source, including one only offered as a network service, must either replace the PDF parser (`backend/app/documents/parsers/pdf.py`, the only module that imports PyMuPDF) or buy a commercial license.
- **Headings are a heuristic.** Bookmarks that don't match any line, or PDFs that mark headings by colour or position only, give coarser sections. Pieces then carry a less precise heading, but no text is lost and no sentence is split.
- **Throughput.** Serial processing suits the spec's scale (tens of documents). A 20-page PDF is well within SC-002's 30 seconds, but a large batch is processed one document after another.
- **The 500 limit is approximate.** The approximate counter can undercount text heavy in identifiers, numbers or rare words, which the real tokenizer splits into more tokens. A piece could then still pass 512 real tokens and have its end ignored. **Feature 003** should switch `count_tokens` to the embedding model's own tokenizer when it adds embeddings (`tokenizers` is already installed through fastembed), and add a test that no stored piece passes 512 real tokens.

## Alternatives

- **`pypdf`** (BSD): permissively licensed, but it gives no reliable font size per span, so the heading fallback isn't possible, and it is slower.
- **`pdfplumber` / `pdfminer.six`** (MIT): give font information and are permissively licensed, but are 5–10 times slower on large files and would add a new dependency.
- **`pymupdf4llm`**: converts PDFs to Markdown and finds headings with its own rules. Those rules are opaque (Constitution V) and harder to test against the spec's.
- **Parallel processing** with a `ProcessPoolExecutor`: would sidestep thread safety, but adds process lifecycle and memory cost that no requirement asks for.
- **Loading the bge tokenizer now**: makes the 500 limit exact today, but needs the model files, so tests would either use the network or vendor a 700 KB `tokenizer.json` before the feature that needs it.
