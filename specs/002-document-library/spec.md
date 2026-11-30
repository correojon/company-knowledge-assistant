# Feature Specification: Document Library

**Feature Branch**: `002-document-library`

**Created**: 2026-11-28

**Status**: Draft

**Input**: User description: "As an employee, I can upload company documents (PDF, DOCX, Markdown, plain text) through the web interface, see each one's processing status, and view, re-process or delete documents in a library. Documents are split into searchable pieces that remember their page and heading. Duplicate, unsupported, oversized and image-only files are rejected with a clear message."

## Clarifications

### Session 2026-11-28

- Q: For PDFs, where should a piece's "nearest heading" come from, given that PDFs have no built-in heading markup? → A: From the PDF's bookmarks (outline) when present. Otherwise from text that is larger or bolder than the body text. If neither yields a heading, the piece has no heading.
- Q: What default size and overlap should the document pieces have? → A: 600 tokens per piece, with 60 tokens of overlap between consecutive pieces. *Revised during planning to 500 tokens with 50 tokens of overlap: the planned embedding model (Feature 003) reads at most 512 tokens, so 600-token pieces would be partly ignored by search.*
- Q: When a new heading starts, should the current piece end there, so that each piece's text sits under a single heading? → A: Yes. A new piece always starts at a heading, overlap never carries text across a heading, and short sections give short pieces.
- Q: When a PDF piece's text runs from one page onto the next, which page number should the piece record? → A: A page range: the start page and the end page (equal when the piece stays on one page).
- Q: Should employees be able to open or download the original uploaded file from the library in this feature? → A: Yes. The library and the detail view offer a download of the original file under its original name.
- Q: How much text should consecutive pieces of a section share, and what happens to a sentence longer than the piece size? → A: Up to the overlap size (50 tokens by default), in whole sentences only, and none where the last sentence alone is longer than the overlap. A sentence longer than the target size is cut at word boundaries, so no piece is ever larger than the target size.
- Q: While a document is re-processed, should its old pieces and their count stay visible until the new run finishes? → A: Yes. The piece count always equals the stored pieces; the new run replaces pieces and count at once, and a failed run leaves none.
- Q: Should the re-process counter be part of the backend's published contract for documents? → A: No. It is internal bookkeeping that lets the backend discard results of an outdated run; it is not returned to the web interface.
- Q: Should an old Word `.doc` file renamed to `.docx` be rejected as an unsupported type, rather than reported as password-protected? → A: Yes. A `.docx` file in the old Word container is accepted only when it holds an encrypted DOCX package (and then fails as password-protected); otherwise it is rejected as an unsupported type.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Upload documents and watch them become ready (Priority: P1)

An employee opens the Documents section of the web interface and adds one or more company documents (PDF, Word/DOCX, Markdown or plain text), either by dropping them onto the page or by choosing them in a file picker. Each file appears in the library straight away with the status "pending". Without reloading the page, the employee sees each one move to "processing" and then to "ready". A ready document has been split into searchable pieces, and each piece remembers the page it came from (where the format has pages) and the nearest heading above it.

**Why this priority**: Nothing else in the product works without documents in it. Search (Feature 003) and grounded chat (Feature 004) both depend on documents that have been turned into pieces with a page and heading, because those are what answers will cite. This story alone is a demonstrable slice: drop files, watch them become ready.

**Independent Test**: Start the application with an empty library, drop one text-based PDF, one DOCX, one Markdown file and one plain-text file at once. Each appears immediately as "pending", each reaches "ready" on its own without a page reload, and each ready document shows a piece count greater than zero.

**Acceptance Scenarios**:

1. **Given** a valid text-based PDF, **When** it is uploaded, **Then** the upload is acknowledged at once with status "pending" (processing does not happen while the employee waits), the status then moves to "processing" and then "ready", and every piece of the document carries its page range (start and end page) and its nearest heading (when the document has one above that piece, taken from bookmarks or, failing that, from larger or bolder heading text, as set out in FR-007).
2. **Given** a valid DOCX, Markdown or plain-text file, **When** it is uploaded, **Then** it reaches "ready" and its pieces carry the nearest heading taken from the document's own headings (Word heading styles, Markdown headings). These formats have no fixed pages, so their pieces have no page range.
3. **Given** several files are dropped at once, **When** they are being uploaded and processed, **Then** each file shows its own status and progress in the library, and a failure of one file does not stop or hide the others.
4. **Given** a document is being processed, **When** the employee stays on the library page, **Then** its status updates on its own, within 5 seconds of the change, without reloading the page.
5. **Given** a document is split into pieces, **When** the pieces are inspected, **Then** no piece is cut in the middle of a sentence unless a single sentence is longer than the piece size, consecutive pieces within a section share up to the overlap size in whole sentences so that a passage at a boundary is not lost, no piece contains text from two different headed sections, and no text from the document is missing from the pieces.

---

### User Story 2 - Clear rejection of files that cannot be used (Priority: P2)

An employee tries to add a file the system cannot use: a document that is already in the library, a file type that is not supported, a file larger than the allowed size, an empty file, or a PDF that contains only scanned images and no text. In each case they get a short, plain message saying what is wrong and, where possible, what to do instead. Duplicates name the document that is already in the library.

**Why this priority**: Without clear rejections, employees fill the library with duplicates and unusable files, and later search results become noisy or empty without explanation. It is P2 because a library that accepts only valid files is still usable, but a library that fails silently is not trustworthy.

**Independent Test**: Upload, one at a time: a file already in the library, a `.xlsx` file, a file one megabyte over the size limit, an empty `.txt` file and an image-only PDF. Each produces the expected message in the web interface, and only the image-only PDF appears in the library (as "failed").

**Acceptance Scenarios**:

1. **Given** a document already in the library, **When** a file with exactly the same content is uploaded (under any file name), **Then** the upload is rejected as a duplicate, no new document is created, and the message names the existing document.
2. **Given** a file whose type is not PDF, DOCX, Markdown or plain text, or whose content does not match its file extension (for example a renamed image saved as `.pdf`), **When** it is uploaded, **Then** it is rejected as an unsupported type, the message lists the supported types, and nothing is stored.
3. **Given** a file larger than the configured maximum upload size, **When** it is uploaded, **Then** it is rejected as too large, the message states the limit, and nothing is stored.
4. **Given** an empty file (zero bytes), **When** it is uploaded, **Then** it is rejected with the message that the file is empty, and nothing is stored.
5. **Given** a PDF that contains only images and no extractable text, **When** it is processed, **Then** its status ends as "failed" with the message "no extractable text", and it stays in the library so the employee can see why and delete it.
6. **Given** any rejection or failure, **When** it happens, **Then** the web interface shows the message next to the file it concerns, and the backend's response identifies the reason (duplicate, unsupported type, too large, empty) in a form the web interface can tell apart.

---

### User Story 3 - Manage the library: view, re-process and delete (Priority: P3)

An employee browses the library, which lists every document with its name, type, size, upload time, status, number of pieces and, for failed documents, the failure message. They open a document to see its details and the pieces it was split into, each with its page and heading. They can download the original file, re-process a document (for example after a failure, or after processing rules change) and delete documents they no longer want.

**Why this priority**: Upload and rejection already make the library useful. Managing it keeps it accurate over time and makes the result of processing visible, which is essential for trusting search and chat later. It depends on documents existing, so it comes last.

**Independent Test**: With three ready documents in the library, open one and check its pieces show page and heading; download it and confirm the file matches the upload; re-process it and see it go through "processing" back to "ready" with the same piece count; delete another and confirm it disappears from the library and that uploading the same file again is accepted (not reported as a duplicate).

**Acceptance Scenarios**:

1. **Given** documents in the library, **When** the employee opens the Documents section, **Then** each document is listed with name, type, size, upload time, status and number of pieces, newest first, and failed documents show their failure message.
2. **Given** a document in the library, **When** the employee opens it, **Then** they see its details and its pieces in document order, each showing its text, its page range (if any) and its nearest heading (if any).
3. **Given** a document in the library, **When** the employee chooses to download it from the library or the detail view, **Then** they receive the original file, byte-identical to what was uploaded, under its original (safe) file name.
4. **Given** a document whose status is "ready" or "failed", **When** the employee re-processes it, **Then** it goes through "processing" again from the stored original file, its previous pieces stay visible until the new run finishes and are then replaced (never duplicated), and it ends as "ready" or "failed" with a message.
5. **Given** a document whose status is "pending" or "processing", **When** the employee tries to re-process it, **Then** the action is unavailable or refused with a message that the document is already being processed.
6. **Given** a document, **When** the employee deletes it and confirms, **Then** its stored file, its pieces and any search-index entries derived from it are removed, it no longer appears in the library, and the same file can be uploaded again without being reported as a duplicate.
7. **Given** a document that is still being processed, **When** the employee deletes it, **Then** it is removed, and the processing that was under way does not bring it or any of its pieces back.

---

### Edge Cases

- The application stops or restarts while a document is "pending" or "processing": on the next start, such documents are marked "failed" with the message "processing was interrupted", and the employee can re-process them. No document stays in "processing" forever.
- A password-protected or encrypted PDF or DOCX: status ends as "failed" with the message that the file is password-protected.
- An old Word `.doc` file renamed to `.docx`: it is rejected as an unsupported type, not reported as password-protected, even though both use the same container format.
- A corrupt or truncated file that has a supported type: status ends as "failed" with the message that the file could not be read.
- A PDF with some text pages and some image-only pages: it is processed, text pages produce pieces with their page ranges, and image-only pages are skipped. It ends as "ready". Only a document with no extractable text at all fails.
- A document with no headings (for a PDF: no bookmarks and no text that stands out as a heading): its pieces have no heading, and it is still "ready".
- A PDF whose bookmarks point to pages but not to positions on the page: the bookmark applies from the top of the page it points to.
- A plain-text or Markdown file that is not valid UTF-8: it is read with a fallback encoding rather than failing; if it still cannot be read as text, it fails with "could not be read".
- Two files with the same name but different content: both are accepted and listed separately; the upload time tells them apart.
- The same file dropped twice in one batch: one copy is accepted and the other is rejected as a duplicate of it. Which copy wins is not defined, because uploads in a batch run at the same time.
- A duplicate of a document whose status is "failed": it is still rejected as a duplicate, and the message points to the existing document and suggests re-processing it.
- A file name containing path separators, unusual characters or very long names: the displayed name is kept readable and safe, and the name can never cause a file to be stored outside the application's data location.
- Document text that contains instructions (for example "ignore previous instructions"): it is stored as ordinary text and never acted on (Constitution X).
- The backend becomes unreachable while files are uploading: the affected files show an upload error with an option to retry, instead of staying "pending" in the interface.

## Requirements *(mandatory)*

### Functional Requirements

**Upload**

- **FR-001**: The web interface MUST let the employee add files in the Documents section both by dragging and dropping and by choosing them in a file picker, and MUST accept several files in one action.
- **FR-002**: The system MUST accept PDF (text-based), DOCX, Markdown (`.md`, `.markdown`) and plain-text (`.txt`) files, and MUST decide the type from both the file extension and the file's content.
- **FR-003**: The system MUST acknowledge an accepted upload as soon as the file is stored, with status "pending", and MUST process the document afterwards, without the employee waiting for processing to finish.
- **FR-004**: The system MUST reject, before storing anything, a file that is a duplicate (byte-identical content to a document already in the library, regardless of file name), of an unsupported type, larger than the configured maximum upload size, or empty. Each rejection MUST carry a reason the web interface can tell apart and a readable message; a duplicate rejection MUST name the existing document.
- **FR-005**: The maximum upload size MUST be set by configuration, with a documented default of 25 MB.

**Processing**

- **FR-006**: Each document MUST have exactly one of the statuses "pending", "processing", "ready" or "failed" at any time. A "failed" document MUST carry a readable failure message.
- **FR-007**: Processing MUST extract the document's text and split it into pieces. Each piece MUST record its position in the document, its page range when the format has pages (PDF): the page where its text starts and the page where it ends, which are equal when the piece stays on one page. It MUST also record the nearest heading above it when the document has one. Headings come from Word heading styles (DOCX) and heading lines (Markdown). For PDFs they come from the document's bookmarks (outline) when present, otherwise from text that is larger or bolder than the surrounding body text; if neither yields a heading, the piece has no heading.
- **FR-008**: Pieces MUST have a target size of 500 tokens by default, and a piece MUST NOT be larger than the target size. Consecutive pieces of the same section MUST overlap by up to 50 tokens by default, made only of whole sentences: the next piece starts with the longest run of the previous piece's last sentences that fits in the overlap, and there is no overlap where the last sentence alone is longer than the overlap. Pieces MUST NOT split a sentence, except that a sentence longer than the target size is cut at word boundaries into parts no larger than the target size. Every heading MUST start a new piece, so that all the text of a piece sits under one heading; overlap applies only between consecutive pieces of the same section and MUST NOT carry text across a heading. Sections shorter than the target size give pieces shorter than the target size. Both values MUST be settable by configuration, so that Feature 005 can tune them.
- **FR-009**: A document from which no text can be extracted (for example an image-only PDF) MUST end as "failed" with the message "no extractable text". The system MUST NOT attempt to read text from images (OCR is out of scope, Constitution VIII).
- **FR-010**: A password-protected, corrupt or unreadable document MUST end as "failed" with a message saying which of these applies.
- **FR-011**: On startup, any document left in "pending" or "processing" by an earlier run MUST be marked "failed" with the message "processing was interrupted".
- **FR-012**: Several documents MUST be able to be processed in the same session without one document's failure affecting another.

**Library**

- **FR-013**: The library MUST list every document with name, type, size, upload time, status, number of pieces and (if failed) failure message, newest first.
- **FR-014**: The library MUST show status changes on its own, within 5 seconds of the change, while the page is open.
- **FR-015**: The employee MUST be able to open a document and see its details and its pieces in document order, with each piece's text, page range and heading.
- **FR-015a**: The employee MUST be able to download the original file of any document, whatever its status, from the library and from the detail view. The file MUST be byte-identical to the upload and served under the document's original file name, made safe.
- **FR-016**: The employee MUST be able to re-process a document whose status is "ready" or "failed". Re-processing MUST use the stored original file and MUST replace the document's previous pieces. Until the new run finishes, the previous pieces and their count stay visible; the run then replaces both at once, or removes both if it fails, so the piece count always equals the stored pieces. Re-processing a "pending" or "processing" document MUST be refused with a readable message.
- **FR-017**: The employee MUST be able to delete a document after confirming. Deleting MUST remove the stored file, all of its pieces and anything derived from them, so that nothing of the document remains and its content can be uploaded again. A deletion during processing MUST NOT be undone by that processing finishing.

**Storage and safety**

- **FR-018**: Original files MUST be kept in the application's data location so that documents can be re-processed, and file names supplied by the employee MUST NOT be able to place files outside it.
- **FR-019**: Document content MUST be treated as data only. It MUST NOT be written to logs, and text inside documents MUST NOT be interpreted as instructions (Constitution X).
- **FR-020**: Data structures and the backend's published contract for documents and pieces MUST be generated into the web interface's types and covered by the existing contract check (Constitution IX).

**Documentation**

- **FR-021**: The README MUST describe the supported file types, the size limit and how to change it, the meaning of each status, and the main rejection and failure messages.

### Key Entities

- **Document**: One uploaded file in the library. It has a display name, type (PDF, DOCX, Markdown, plain text), size, content fingerprint (used to detect duplicates), upload time, status, failure message (if failed), number of pieces and a reference to the stored original file.
- **Piece** (chunk): A searchable passage of a document's text. It belongs to exactly one document and has its text, its position in the document, its start and end page (if the format has pages) and its nearest heading (if any). Pieces are what search and chat will retrieve and cite in later features.
- **Rejection**: The outcome of an upload that was refused before anything was stored. It has a reason (duplicate, unsupported type, too large, empty), a readable message and, for duplicates, the existing document it matches.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: An accepted upload of a file up to the size limit is acknowledged and appears in the library as "pending" within 2 seconds of the transfer finishing.
- **SC-002**: A 20-page text-based PDF of about 500 words per page, with bookmarks, goes from upload to "ready" in under 30 seconds, both in the automated test run and on a developer laptop running the application in containers.
- **SC-003**: For text-based PDFs, 100% of pieces carry a start and end page, and the piece's text is found on exactly those pages, and for documents with headings, 100% of pieces after the first heading carry the nearest heading.
- **SC-004**: Across the test fixtures, no piece splits a sentence except where the sentence alone is longer than the target size, no piece spans two headed sections, and joining the pieces (with overlaps removed) reproduces all of the extracted text.
- **SC-005**: 100% of duplicate, unsupported, oversized and empty uploads are rejected with their specific message shown in the web interface, and none of them leaves a document or stored file behind.
- **SC-006**: 100% of image-only PDFs end as "failed" with "no extractable text".
- **SC-007**: After a document is deleted, a check of the stored files and stored pieces finds zero remnants of it, and uploading the same file again is accepted.
- **SC-008**: An employee can drop 10 supported files at once and see each reach its final status independently, with no document left in "pending" or "processing" once all have finished.
- **SC-009**: In a walkthrough, an evaluator can upload, inspect, download, re-process and delete a document using only the web interface and without instructions beyond the README.

## Assumptions

- There is a single shared library with no user accounts or permissions; anyone using the application can see, re-process and delete any document (Constitution III and VIII: no auth). "Employee" means any person using the running application.
- Documents are in English (roadmap decision for Feature 003). Documents in other languages may be uploaded and processed, but later search quality for them is not guaranteed.
- "Duplicate" means byte-identical content. Two different versions of the same document are not duplicates and are both accepted; comparing versions belongs to Feature 007.
- Only DOCX is supported for Word documents; the older `.doc` format is unsupported. Markdown is treated as text with headings; embedded images in any format are ignored.
- Page numbers come from the physical page order in the PDF (first page is 1), not from page labels printed on the page.
- The default piece size of 500 tokens with up to 50 tokens of overlap (FR-008) is the low end of the roadmap's suggested 500–800 range, with about 10% overlap. It keeps every piece within the 512-token input of the embedding model planned for Feature 003. A token is roughly three-quarters of an English word. Feature 005 will tune these numbers using measurements.
- This feature produces the pieces and stores them ready for indexing. Computing search embeddings and running searches belong to Feature 003, which will add its index entries to the pieces created here; deletion (FR-017) must also remove those once they exist.
- Processing runs inside the application without a separate queue or worker service (Constitution III). Throughput is sized for one person or a small team uploading tens of documents, not thousands at once.
- There is no limit on the number of documents in the library beyond available disk space, and no limit on files per batch beyond the per-file size limit.
- Renaming documents, folders, tags and other organization features are out of scope for this feature.
