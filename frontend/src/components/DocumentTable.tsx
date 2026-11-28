import type { Document } from "@/api/documents"
import { Badge } from "@/components/ui/badge"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"

const TYPE_LABELS: Record<Document["file_type"], string> = {
  pdf: "PDF",
  docx: "DOCX",
  markdown: "Markdown",
  text: "Text",
}

const STATUS_VARIANTS: Record<Document["status"], "secondary" | "outline" | "destructive"> = {
  pending: "outline",
  processing: "outline",
  ready: "secondary",
  failed: "destructive",
}

/** Bytes in binary units with one decimal, e.g. 1536 -> "1.5 KB". */
function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  const units = ["KB", "MB", "GB"]
  let value = bytes / 1024
  let unit = 0
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024
    unit += 1
  }
  return `${value.toFixed(1)} ${units[unit]}`
}

function formatTime(iso: string): string {
  return new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })
}

/** The library (FR-013): one row per document, in the order given (newest first). */
export function DocumentTable({ documents }: { documents: Document[] | null }) {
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
        </TableRow>
      </TableHeader>
      <TableBody>
        {documents.map((document) => (
          <TableRow key={document.id}>
            <TableCell className="max-w-xs truncate font-medium">{document.filename}</TableCell>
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
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}
