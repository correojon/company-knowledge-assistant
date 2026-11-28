import { useCallback, useEffect, useId, useRef, useState, type ReactNode } from "react"

import {
  documentFileUrl,
  getDocument,
  listDocumentChunks,
  type Chunk,
  type Document,
} from "@/api/documents"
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
 * original (FR-015a). Mount it with `key={document.id}` so another document starts afresh.
 */
export function DocumentDetail({ document: listed, onClose }: DocumentDetailProps) {
  const headingId = useId()
  const [fetched, setFetched] = useState<Document | null>(null)
  const [chunks, setChunks] = useState<Chunk[] | null>(null)
  const [total, setTotal] = useState(0)
  const [loadingMore, setLoadingMore] = useState(false)
  const [error, setError] = useState<string | null>(null)
  // The signal of the current load; a status change aborts the previous one.
  const controller = useRef<AbortController | null>(null)

  const { id, status } = listed

  useEffect(() => {
    const current = new AbortController()
    controller.current = current
    const { signal } = current
    getDocument(id, signal).then(
      (document) => {
        if (!signal.aborted) setFetched(document)
      },
      () => {
        if (!signal.aborted) setError("Could not load the document.")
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

  // The fetched copy is the fresher one once it arrives; the listed one shows meanwhile.
  const document = fetched ?? listed

  return (
    <section
      aria-labelledby={headingId}
      className="flex flex-col gap-4 rounded-xl border p-4 ring-1 ring-foreground/5"
    >
      <div className="flex items-start justify-between gap-2">
        <h2 id={headingId} className="min-w-0 text-lg font-semibold break-words">
          {document.filename}
        </h2>
        <div className="flex shrink-0 gap-2">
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
