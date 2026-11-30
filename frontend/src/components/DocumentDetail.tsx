import { useCallback, useEffect, useId, useRef, useState, type ReactNode } from "react"

import {
  deleteDocument,
  documentFileUrl,
  getDocument,
  listDocumentChunks,
  reprocessDocument,
  type Chunk,
  type Document,
} from "@/api/documents"
import { ConfirmDialog } from "@/components/ConfirmDialog"
import { Badge } from "@/components/ui/badge"
import { Button, buttonVariants } from "@/components/ui/button"
import {
  STATUS_VARIANTS,
  TYPE_LABELS,
  formatPages,
  formatSize,
  formatTime,
} from "@/lib/documentFormat"

/** Pieces fetched per request: the first page, then one more per "Show more" (R14). */
export const CHUNK_PAGE_SIZE = 50

type DocumentDetailProps = {
  /** The document as the polled list has it; a status change there triggers a refetch. */
  document: Document
  onClose: () => void
  /** A re-process was accepted; `document` is the row as the server now has it (pending). */
  onReprocessed: (document: Document) => void
  /** The document was deleted. */
  onDeleted: (id: number) => void
}

function Field({ term, children }: { term: string; children: ReactNode }) {
  return (
    <div className="flex gap-2">
      <dt className="w-24 shrink-0 text-muted-foreground">{term}</dt>
      <dd className="min-w-0">{children}</dd>
    </div>
  )
}

function Piece({ chunk }: { chunk: Chunk }) {
  const pages = formatPages(chunk)
  return (
    <li className="flex flex-col gap-1 rounded-lg border p-3">
      {(pages || chunk.heading) && (
        <div className="flex flex-wrap items-baseline gap-2 text-xs text-muted-foreground">
          {pages && <span className="tabular-nums">{pages}</span>}
          {chunk.heading && <span className="font-medium text-foreground">{chunk.heading}</span>}
        </div>
      )}
      <p className="text-sm whitespace-pre-wrap">{chunk.text}</p>
    </li>
  )
}

/**
 * One document's details and its pieces in document order (FR-015), with a download of the
 * original (FR-015a), re-process (FR-016) and delete (FR-017). Mount it with `key={document.id}` so another document starts afresh.
 */
export function DocumentDetail({
  document: listed,
  onClose,
  onReprocessed,
  onDeleted,
}: DocumentDetailProps) {
  const headingId = useId()
  const [fetched, setFetched] = useState<Document | null>(null)
  const [chunks, setChunks] = useState<Chunk[] | null>(null)
  const [total, setTotal] = useState(0)
  const [loadingMore, setLoadingMore] = useState(false)
  // Separate, so loading the pieces never clears a failure to load the document.
  const [documentError, setDocumentError] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [confirming, setConfirming] = useState(false)
  // The signal of the current load; a status change aborts the previous one.
  const controller = useRef<AbortController | null>(null)

  const { id, status } = listed

  useEffect(() => {
    const current = new AbortController()
    controller.current = current
    const { signal } = current
    getDocument(id, signal).then(
      (document) => {
        if (signal.aborted) return
        setFetched(document)
        setDocumentError(null)
      },
      () => {
        if (!signal.aborted) setDocumentError("Could not load the document.")
      },
    )
    listDocumentChunks(id, 0, CHUNK_PAGE_SIZE, signal).then(
      (page) => {
        if (signal.aborted) return
        setChunks(page.items)
        setTotal(page.total)
        setLoadingMore(false)
        setError(null)
      },
      () => {
        if (!signal.aborted) setError("Could not load the pieces.")
      },
    )
    return () => current.abort()
  }, [id, status])

  const showMore = useCallback(() => {
    const signal = controller.current?.signal
    if (!signal || signal.aborted || chunks === null) return
    setLoadingMore(true)
    listDocumentChunks(id, chunks.length, CHUNK_PAGE_SIZE, signal).then(
      (page) => {
        if (signal.aborted) return
        setChunks((previous) => [...(previous ?? []), ...page.items])
        setTotal(page.total)
        setLoadingMore(false)
      },
      () => {
        if (signal.aborted) return
        setLoadingMore(false)
        setError("Could not load more pieces.")
      },
    )
  }, [id, chunks])

  const reprocess = useCallback(() => {
    setBusy(true)
    setActionError(null)
    reprocessDocument(id).then(
      (result) => {
        setBusy(false)
        if (result.ok) onReprocessed(result.document)
        else setActionError(result.error.message)
      },
      () => {
        setBusy(false)
        setActionError("Could not re-process the document.")
      },
    )
  }, [id, onReprocessed])

  const remove = useCallback(() => {
    setConfirming(false)
    setBusy(true)
    setActionError(null)
    deleteDocument(id).then(
      (result) => {
        setBusy(false)
        if (result.ok) onDeleted(id)
        else setActionError(result.error.message)
      },
      () => {
        setBusy(false)
        setActionError("Could not delete the document.")
      },
    )
  }, [id, onDeleted])

  // The fetched copy is the fresher one once it arrives, until the list reports a newer
  // status (e.g. pending right after a re-process); the listed one shows meanwhile.
  const document = fetched && fetched.status === listed.status ? fetched : listed
  const active = listed.status === "pending" || listed.status === "processing"

  return (
    <section
      aria-labelledby={headingId}
      className="flex flex-col gap-4 rounded-xl border p-4 ring-1 ring-foreground/5"
    >
      <div className="flex items-start justify-between gap-2">
        <h2 id={headingId} className="min-w-0 text-lg font-semibold break-words">
          {document.filename}
        </h2>
        <div className="flex shrink-0 flex-wrap justify-end gap-2">
          <Button
            variant="outline"
            size="sm"
            disabled={active || busy}
            title={active ? "Already being processed" : undefined}
            onClick={reprocess}
          >
            Re-process
          </Button>
          <Button
            variant="destructive"
            size="sm"
            disabled={busy}
            onClick={() => setConfirming(true)}
          >
            Delete
          </Button>
          <a
            href={documentFileUrl(document.id)}
            download
            className={buttonVariants({ variant: "outline", size: "sm" })}
          >
            Download
          </a>
          <Button variant="ghost" size="sm" aria-label="Close details" onClick={onClose}>
            Close
          </Button>
        </div>
      </div>

      {actionError && (
        <p role="alert" className="text-sm text-destructive">
          {actionError}
        </p>
      )}

      <ConfirmDialog
        open={confirming}
        title="Delete document?"
        description={
          <>
            <span className="font-medium text-foreground break-words">{document.filename}</span>,
            its pieces and its stored file will be removed. This cannot be undone.
          </>
        }
        confirmLabel="Delete"
        onConfirm={remove}
        onCancel={() => setConfirming(false)}
      />

      <dl className="flex flex-col gap-1 text-sm">
        <Field term="Type">{TYPE_LABELS[document.file_type]}</Field>
        <Field term="Size">{formatSize(document.size_bytes)}</Field>
        <Field term="Uploaded">
          <time dateTime={document.uploaded_at}>{formatTime(document.uploaded_at)}</time>
        </Field>
        {document.processed_at && (
          <Field term="Processed">
            <time dateTime={document.processed_at}>{formatTime(document.processed_at)}</time>
          </Field>
        )}
        <Field term="Status">
          <Badge variant={STATUS_VARIANTS[document.status]}>{document.status}</Badge>
        </Field>
        {document.status === "failed" && document.failure_message && (
          <Field term="Reason">
            <span className="text-destructive">{document.failure_message}</span>
          </Field>
        )}
        <Field term="Pieces">{document.chunk_count}</Field>
        {document.page_count !== null && <Field term="Pages">{document.page_count}</Field>}
      </dl>

      {documentError && <p className="text-sm text-destructive">{documentError}</p>}
      {error && <p className="text-sm text-destructive">{error}</p>}

      {chunks === null ? (
        !error && <p className="text-sm text-muted-foreground">Loading pieces…</p>
      ) : chunks.length === 0 ? (
        <p className="text-sm text-muted-foreground">No pieces</p>
      ) : (
        <ol aria-label="Pieces" className="flex flex-col gap-2">
          {chunks.map((chunk) => (
            <Piece key={chunk.id} chunk={chunk} />
          ))}
        </ol>
      )}

      {chunks !== null && chunks.length < total && (
        <Button variant="outline" size="sm" disabled={loadingMore} onClick={showMore}>
          Show more
        </Button>
      )}
    </section>
  )
}
