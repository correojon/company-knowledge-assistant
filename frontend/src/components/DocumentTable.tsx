import { documentFileUrl, type Document } from "@/api/documents"
import { Badge } from "@/components/ui/badge"
import { buttonVariants } from "@/components/ui/button"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { STATUS_VARIANTS, TYPE_LABELS, formatSize, formatTime } from "@/lib/documentFormat"

type DocumentTableProps = {
  documents: Document[] | null
  /** Open the document's detail view (FR-015); without it, names are plain text. */
  onOpen?: (document: Document) => void
  /** The document whose detail view is open, marked on its row. */
  selectedId?: number | null
}

/** The library (FR-013): one row per document, in the order given (newest first). */
export function DocumentTable({ documents, onOpen, selectedId = null }: DocumentTableProps) {
  if (documents === null) {
    return <p className="text-sm text-muted-foreground">Loading documents…</p>
  }
  if (documents.length === 0) {
    return <p className="text-sm text-muted-foreground">No documents yet</p>
  }
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>Name</TableHead>
          <TableHead>Type</TableHead>
          <TableHead>Size</TableHead>
          <TableHead>Uploaded</TableHead>
          <TableHead>Status</TableHead>
          <TableHead className="text-right">Pieces</TableHead>
          <TableHead>
            <span className="sr-only">Actions</span>
          </TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {documents.map((document) => (
          <TableRow
            key={document.id}
            data-state={document.id === selectedId ? "selected" : undefined}
          >
            <TableCell className="max-w-xs truncate font-medium">
              {onOpen ? (
                <button
                  type="button"
                  className="max-w-full truncate text-left underline-offset-4 hover:underline focus-visible:underline focus-visible:outline-none"
                  aria-expanded={document.id === selectedId}
                  onClick={() => onOpen(document)}
                >
                  {document.filename}
                </button>
              ) : (
                document.filename
              )}
            </TableCell>
            <TableCell>{TYPE_LABELS[document.file_type]}</TableCell>
            <TableCell className="tabular-nums">{formatSize(document.size_bytes)}</TableCell>
            <TableCell>
              <time dateTime={document.uploaded_at}>{formatTime(document.uploaded_at)}</time>
            </TableCell>
            <TableCell className="whitespace-normal">
              <div className="flex flex-col gap-1">
                <Badge variant={STATUS_VARIANTS[document.status]}>{document.status}</Badge>
                {document.status === "failed" && document.failure_message && (
                  <span className="text-xs text-destructive">{document.failure_message}</span>
                )}
              </div>
            </TableCell>
            <TableCell className="text-right tabular-nums">{document.chunk_count}</TableCell>
            <TableCell className="text-right">
              <a
                href={documentFileUrl(document.id)}
                download
                aria-label={`Download ${document.filename}`}
                className={buttonVariants({ variant: "ghost", size: "sm" })}
              >
                Download
              </a>
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}
