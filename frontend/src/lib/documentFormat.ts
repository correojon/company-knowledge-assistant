import type { Chunk, Document } from "@/api/documents"

export const TYPE_LABELS: Record<Document["file_type"], string> = {
  pdf: "PDF",
  docx: "DOCX",
  markdown: "Markdown",
  text: "Text",
}

export const STATUS_VARIANTS: Record<
  Document["status"],
  "secondary" | "outline" | "destructive"
> = {
  pending: "outline",
  processing: "outline",
  ready: "secondary",
  failed: "destructive",
}

/** Bytes in binary units with one decimal, e.g. 1536 -> "1.5 KB". */
export function formatSize(bytes: number): string {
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

export function formatTime(iso: string): string {
  return new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })
}

/** "p. 3" for one page, "pp. 3–4" for a range, null when the piece has no page (US3-2). */
export function formatPages({ page_start, page_end }: Pick<Chunk, "page_start" | "page_end">) {
  if (page_start === null) return null
  const end = page_end ?? page_start
  return end === page_start ? `p. ${page_start}` : `pp. ${page_start}–${end}`
}
