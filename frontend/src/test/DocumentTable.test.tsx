import { act, fireEvent, render, screen, within } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import type { Document, UploadResult } from "@/api/documents"
import { DocumentTable } from "@/components/DocumentTable"
import { DocumentsPage } from "@/components/DocumentsPage"
import { ACTIVE_POLL_MS, IDLE_POLL_MS, useDocuments } from "@/hooks/useDocuments"

// Each list call parks here until the test settles it, so the test controls timing.
type ListCall = { resolve: (items: Document[]) => void; reject: (error: Error) => void }
const listCalls: ListCall[] = []
type UploadCall = { file: File; resolve: (result: UploadResult) => void }
const uploadCalls: UploadCall[] = []

vi.mock("@/api/documents", () => ({
  listDocuments: () =>
    new Promise<Document[]>((resolve, reject) => {
      listCalls.push({ resolve, reject })
    }),
  uploadDocument: (file: File) =>
    new Promise<UploadResult>((resolve) => {
      uploadCalls.push({ file, resolve })
    }),
  getDocument: () => new Promise(() => {}),
  listDocumentChunks: () => new Promise(() => {}),
  reprocessDocument: () => new Promise(() => {}),
  deleteDocument: () => new Promise(() => {}),
  documentFileUrl: (id: number) => `/api/documents/${id}/file`,
}))

function makeDocument(overrides: Partial<Document> = {}): Document {
  return {
    id: 1,
    filename: "handbook.pdf",
    file_type: "pdf",
    size_bytes: 1536,
    status: "ready",
    failure_code: null,
    failure_message: null,
    chunk_count: 12,
    page_count: 3,
    uploaded_at: "2026-11-28T09:15:02Z",
    processed_at: "2026-11-28T09:15:05Z",
    ...overrides,
  }
}

async function advance(ms: number) {
  await act(() => vi.advanceTimersByTimeAsync(ms))
}

/** Settle the oldest unsettled list call. */
async function answer(items: Document[]) {
  const call = listCalls.shift()
  if (!call) throw new Error("no list request in flight")
  await act(async () => call.resolve(items))
}

function Library() {
  const { documents } = useDocuments()
  return <DocumentTable documents={documents} />
}

function rows() {
  // The first row is the header.
  return screen.getAllByRole("row").slice(1)
}

beforeEach(() => {
  vi.useFakeTimers()
  listCalls.length = 0
  uploadCalls.length = 0
})

afterEach(() => {
  vi.useRealTimers()
})

describe("DocumentTable", () => {
  it("shows name, type, size, upload time, status badge and pieces, newest first", async () => {
    render(<Library />)
    await answer([
      makeDocument({
        id: 2,
        filename: "notes.md",
        file_type: "markdown",
        size_bytes: 2_621_440,
        status: "processing",
        chunk_count: 0,
        uploaded_at: "2026-11-28T10:00:00Z",
      }),
      makeDocument({ id: 1 }),
    ])

    const [first, second] = rows()
    const firstCells = within(first).getAllByRole("cell").map((cell) => cell.textContent)
    expect(firstCells.slice(0, 2)).toEqual(["notes.md", "Markdown"])
    expect(firstCells[2]).toBe("2.5 MB")
    expect(within(first).getByText("processing")).toHaveAttribute("data-slot", "badge")
    expect(firstCells[5]).toBe("0")
    expect(within(first).getByRole("time")).toHaveAttribute(
      "datetime",
      "2026-11-28T10:00:00Z",
    )

    const secondCells = within(second).getAllByRole("cell").map((cell) => cell.textContent)
    expect(secondCells.slice(0, 3)).toEqual(["handbook.pdf", "PDF", "1.5 KB"])
    expect(within(second).getByText("ready")).toHaveAttribute("data-slot", "badge")
    expect(secondCells[5]).toBe("12")
  })

  it("shows the failure message of a failed document", async () => {
    render(<Library />)
    await answer([
      makeDocument({
        status: "failed",
        failure_code: "no_extractable_text",
        failure_message: "no extractable text",
        chunk_count: 0,
      }),
    ])

    expect(within(rows()[0]).getByText("no extractable text")).toBeVisible()
  })

  it("has a Download link to the original file on each row", async () => {
    render(<Library />)
    await answer([makeDocument({ id: 2, filename: "notes.md" }), makeDocument({ id: 1 })])

    const [first, second] = rows()
    const firstLink = within(first).getByRole("link", { name: /download/i })
    expect(firstLink).toHaveAttribute("href", "/api/documents/2/file")
    expect(firstLink).toHaveAttribute("download")
    const secondLink = within(second).getByRole("link", { name: /download/i })
    expect(secondLink).toHaveAttribute("href", "/api/documents/1/file")
    expect(secondLink).toHaveAttribute("download")
  })

  it("shows No documents yet for an empty library", async () => {
    render(<Library />)
    await answer([])

    expect(screen.getByText("No documents yet")).toBeVisible()
  })

  it("refetches every 2 s while a document is pending, showing the change", async () => {
    render(<Library />)
    await answer([makeDocument({ status: "pending", chunk_count: 0 })])

    await advance(ACTIVE_POLL_MS - 1)
    expect(listCalls).toHaveLength(0)
    await advance(1)
    expect(listCalls).toHaveLength(1)
    await answer([makeDocument({ status: "processing", chunk_count: 0 })])
    expect(within(rows()[0]).getByText("processing")).toBeVisible()

    await advance(ACTIVE_POLL_MS)
    await answer([makeDocument({ status: "ready" })])
    expect(within(rows()[0]).getByText("ready")).toBeVisible()
  })

  it("refetches every 15 s when nothing is active", async () => {
    render(<Library />)
    await answer([makeDocument()])

    await advance(ACTIVE_POLL_MS)
    expect(listCalls).toHaveLength(0)
    await advance(IDLE_POLL_MS - ACTIVE_POLL_MS - 1)
    expect(listCalls).toHaveLength(0)
    await advance(1)
    expect(listCalls).toHaveLength(1)
  })

  it("never starts a poll while one is in flight", async () => {
    render(<Library />)
    await answer([makeDocument({ status: "pending" })])

    await advance(ACTIVE_POLL_MS)
    expect(listCalls).toHaveLength(1)
    // The request hangs for much longer than the cadence: no second request starts.
    await advance(ACTIVE_POLL_MS * 5)
    expect(listCalls).toHaveLength(1)

    await answer([makeDocument({ status: "pending" })])
    expect(listCalls).toHaveLength(0)
    await advance(ACTIVE_POLL_MS)
    expect(listCalls).toHaveLength(1)
  })

  it("keeps polling after a failed request", async () => {
    render(<Library />)
    await act(async () => listCalls.shift()!.reject(new Error("offline")))

    await advance(IDLE_POLL_MS)
    expect(listCalls).toHaveLength(1)
  })
})

describe("DocumentsPage", () => {
  it("has the heading, the drop area, the queue and the table", async () => {
    render(<DocumentsPage />)
    await answer([])

    expect(screen.getByRole("heading", { level: 1, name: "Documents" })).toBeVisible()
    expect(screen.getByRole("button", { name: /upload documents/i })).toBeVisible()
    expect(screen.getByRole("list", { name: "Uploads" })).toBeInTheDocument()
    expect(screen.getByText("No documents yet")).toBeVisible()
  })

  it("starts fast polling when the upload queue has a file accepted", async () => {
    render(<DocumentsPage />)
    await answer([])

    const file = new File(["hello"], "hello.txt")
    fireEvent.change(screen.getByLabelText("Choose files"), { target: { files: [file] } })
    await act(async () =>
      uploadCalls.shift()!.resolve({
        ok: true,
        document: makeDocument({
          filename: "hello.txt",
          file_type: "text",
          status: "pending",
          chunk_count: 0,
        }),
      }),
    )

    // The table refetches right away instead of waiting for the idle cadence.
    expect(listCalls).toHaveLength(1)
    await answer([makeDocument({ filename: "hello.txt", status: "pending", chunk_count: 0 })])
    expect(within(screen.getByRole("table")).getByText("hello.txt")).toBeVisible()

    await advance(ACTIVE_POLL_MS)
    expect(listCalls).toHaveLength(1)
  })
})
