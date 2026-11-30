import { act, fireEvent, render, screen, within } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import type {
  Chunk,
  ChunkPage,
  DeleteResult,
  Document,
  ReprocessResult,
} from "@/api/documents"
import { DocumentsPage } from "@/components/DocumentsPage"
import { ACTIVE_POLL_MS } from "@/hooks/useDocuments"

// Each API call parks here until the test settles it, so the test controls timing.
type Pending<T> = { resolve: (value: T) => void; reject: (error: Error) => void }
type ListCall = Pending<Document[]>
type GetCall = Pending<Document> & { id: number }
type ChunksCall = Pending<ChunkPage> & { id: number; offset: number; limit: number }
const listCalls: ListCall[] = []
const getCalls: GetCall[] = []
const chunksCalls: ChunksCall[] = []
type ReprocessCall = Pending<ReprocessResult> & { id: number }
type DeleteCall = Pending<DeleteResult> & { id: number }
const reprocessCalls: ReprocessCall[] = []
const deleteCalls: DeleteCall[] = []

vi.mock("@/api/documents", () => ({
  listDocuments: () =>
    new Promise<Document[]>((resolve, reject) => {
      listCalls.push({ resolve, reject })
    }),
  uploadDocument: () => new Promise(() => {}),
  getDocument: (id: number) =>
    new Promise<Document>((resolve, reject) => {
      getCalls.push({ id, resolve, reject })
    }),
  listDocumentChunks: (id: number, offset: number, limit: number) =>
    new Promise<ChunkPage>((resolve, reject) => {
      chunksCalls.push({ id, offset, limit, resolve, reject })
    }),
  reprocessDocument: (id: number) =>
    new Promise<ReprocessResult>((resolve, reject) => {
      reprocessCalls.push({ id, resolve, reject })
    }),
  deleteDocument: (id: number) =>
    new Promise<DeleteResult>((resolve, reject) => {
      deleteCalls.push({ id, resolve, reject })
    }),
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
    chunk_count: 3,
    page_count: 7,
    uploaded_at: "2026-11-28T09:15:02Z",
    processed_at: "2026-11-28T09:15:05Z",
    ...overrides,
  }
}

function makeChunk(ordinal: number, overrides: Partial<Chunk> = {}): Chunk {
  return {
    id: 100 + ordinal,
    ordinal,
    text: `Piece number ${ordinal}.`,
    token_count: 12,
    heading: null,
    page_start: null,
    page_end: null,
    ...overrides,
  }
}

function page(items: Chunk[], total: number, offset = 0, limit = 50): ChunkPage {
  return { items, total, offset, limit }
}

function take<T>(calls: T[], what: string): T {
  const call = calls.shift()
  if (!call) throw new Error(`no ${what} request in flight`)
  return call
}

async function answerList(items: Document[]) {
  const call = take(listCalls, "list")
  await act(async () => call.resolve(items))
}

async function answerGet(document: Document) {
  const call = take(getCalls, "get")
  expect(call.id).toBe(document.id)
  await act(async () => call.resolve(document))
}

async function answerChunks(result: ChunkPage) {
  const call = take(chunksCalls, "chunks")
  await act(async () => call.resolve(result))
}

async function answerReprocess(result: ReprocessResult) {
  const call = take(reprocessCalls, "reprocess")
  await act(async () => call.resolve(result))
}

async function answerDelete(result: DeleteResult) {
  const call = take(deleteCalls, "delete")
  await act(async () => call.resolve(result))
}

/** The library row of the named document, or null when it is not listed. */
function row(filename: string) {
  return (
    screen
      .queryAllByRole("row")
      .find((candidate) => within(candidate).queryByRole("button", { name: filename })) ?? null
  )
}

async function advance(ms: number) {
  await act(() => vi.advanceTimersByTimeAsync(ms))
}

/** Render the page with the given library and open the named document. */
async function openDocument(library: Document[], filename: string) {
  render(<DocumentsPage />)
  await answerList(library)
  fireEvent.click(screen.getByRole("button", { name: filename }))
}

function detail(name = "handbook.pdf") {
  return screen.getByRole("region", { name })
}

beforeEach(() => {
  vi.useFakeTimers()
  listCalls.length = 0
  getCalls.length = 0
  chunksCalls.length = 0
  reprocessCalls.length = 0
  deleteCalls.length = 0
})

afterEach(() => {
  vi.useRealTimers()
})

describe("DocumentDetail", () => {
  it("opens from a table row with the document's fields", async () => {
    const other = makeDocument({ id: 2, filename: "notes.md", file_type: "markdown" })
    await openDocument([other, makeDocument()], "handbook.pdf")

    expect(getCalls.map((call) => call.id)).toEqual([1])
    expect(chunksCalls.map(({ id, offset, limit }) => ({ id, offset, limit }))).toEqual([
      { id: 1, offset: 0, limit: 50 },
    ])
    await answerGet(makeDocument())
    await answerChunks(page([], 0))

    const region = detail()
    expect(within(region).getByRole("heading", { name: "handbook.pdf" })).toBeVisible()
    const field = (term: string) =>
      within(region).getByText(term, { selector: "dt" }).nextElementSibling?.textContent
    expect(field("Type")).toBe("PDF")
    expect(field("Size")).toBe("1.5 KB")
    expect(field("Status")).toBe("ready")
    expect(field("Pieces")).toBe("3")
    expect(field("Pages")).toBe("7")
    expect(within(region).getAllByRole("time")[0]).toHaveAttribute(
      "datetime",
      "2026-11-28T09:15:02Z",
    )
  })

  it("shows the failure message of a failed document", async () => {
    const failed = makeDocument({
      status: "failed",
      failure_code: "no_extractable_text",
      failure_message: "no extractable text",
      chunk_count: 0,
      page_count: null,
    })
    await openDocument([failed], "handbook.pdf")
    await answerGet(failed)
    await answerChunks(page([], 0))

    expect(within(detail()).getByText("no extractable text")).toBeVisible()
  })

  it("keeps the document's load error when its pieces load", async () => {
    await openDocument([makeDocument()], "handbook.pdf")
    const get = take(getCalls, "get")
    await act(async () => get.reject(new Error("500")))
    await answerChunks(page([makeChunk(0)], 1))

    expect(within(detail()).getByText("Could not load the document.")).toBeVisible()
    expect(within(detail()).getByText("Piece number 0.")).toBeVisible()
  })

  it("shows each piece's text, page label and heading", async () => {
    await openDocument([makeDocument()], "handbook.pdf")
    await answerGet(makeDocument())
    await answerChunks(
      page(
        [
          makeChunk(0, { page_start: 3, page_end: 3, heading: "Safety" }),
          makeChunk(1, { page_start: 3, page_end: 4 }),
          makeChunk(2, { heading: "Glossary" }),
        ],
        3,
      ),
    )

    const pieces = within(within(detail()).getByRole("list", { name: "Pieces" })).getAllByRole(
      "listitem",
    )
    expect(pieces).toHaveLength(3)
    expect(within(pieces[0]).getByText("Piece number 0.")).toBeVisible()
    expect(within(pieces[0]).getByText("p. 3")).toBeVisible()
    expect(within(pieces[0]).getByText("Safety")).toBeVisible()
    expect(within(pieces[1]).getByText("pp. 3–4")).toBeVisible()
    expect(within(pieces[2]).getByText("Glossary")).toBeVisible()
    expect(within(pieces[2]).queryByText(/^pp?\. /)).toBeNull()
  })

  it("loads the first 50 pieces, then the next 50 with Show more", async () => {
    await openDocument([makeDocument({ chunk_count: 120 })], "handbook.pdf")
    await answerGet(makeDocument({ chunk_count: 120 }))
    const first = Array.from({ length: 50 }, (_, i) => makeChunk(i))
    await answerChunks(page(first, 120))

    const list = () => within(detail()).getByRole("list", { name: "Pieces" })
    expect(within(list()).getAllByRole("listitem")).toHaveLength(50)

    fireEvent.click(within(detail()).getByRole("button", { name: "Show more" }))
    const call = chunksCalls[0]
    expect({ id: call.id, offset: call.offset, limit: call.limit }).toEqual({
      id: 1,
      offset: 50,
      limit: 50,
    })
    const second = Array.from({ length: 50 }, (_, i) => makeChunk(50 + i))
    await answerChunks(page(second, 120, 50))
    expect(within(list()).getAllByRole("listitem")).toHaveLength(100)
    expect(within(list()).getByText("Piece number 99.")).toBeVisible()

    fireEvent.click(within(detail()).getByRole("button", { name: "Show more" }))
    const rest = Array.from({ length: 20 }, (_, i) => makeChunk(100 + i))
    await answerChunks(page(rest, 120, 100))
    expect(within(list()).getAllByRole("listitem")).toHaveLength(120)
    expect(within(detail()).queryByRole("button", { name: "Show more" })).toBeNull()
  })

  it("has a Download link to the original file", async () => {
    await openDocument([makeDocument()], "handbook.pdf")
    await answerGet(makeDocument())
    await answerChunks(page([], 0))

    const link = within(detail()).getByRole("link", { name: /download/i })
    expect(link).toHaveAttribute("href", "/api/documents/1/file")
    expect(link).toHaveAttribute("download")
  })

  it("refetches when the document's status changes in the polled list", async () => {
    const pending = makeDocument({ status: "pending", chunk_count: 0, processed_at: null })
    await openDocument([pending], "handbook.pdf")
    await answerGet(pending)
    await answerChunks(page([], 0))

    // A poll with the same status does not refetch the detail.
    await advance(ACTIVE_POLL_MS)
    await answerList([pending])
    expect(getCalls).toHaveLength(0)
    expect(chunksCalls).toHaveLength(0)

    await advance(ACTIVE_POLL_MS)
    await answerList([makeDocument()])
    expect(getCalls).toHaveLength(1)
    expect(chunksCalls).toHaveLength(1)
    await answerGet(makeDocument())
    await answerChunks(page([makeChunk(0)], 1))

    const region = detail()
    expect(within(region).getByText("ready", { selector: "dd *, dd" })).toBeVisible()
    expect(within(region).getByText("Piece number 0.")).toBeVisible()
  })

  it("closes with the Close button", async () => {
    await openDocument([makeDocument()], "handbook.pdf")
    await answerGet(makeDocument())
    await answerChunks(page([], 0))

    fireEvent.click(within(detail()).getByRole("button", { name: "Close details" }))
    expect(screen.queryByRole("region", { name: "handbook.pdf" })).toBeNull()
  })
})

describe("DocumentDetail actions", () => {
  /** Open the document and settle the detail's first load. */
  async function openLoaded(document: Document, library: Document[] = [document]) {
    await openDocument(library, document.filename)
    await answerGet(document)
    await answerChunks(page([], 0))
  }

  it.each(["pending", "processing"] as const)(
    "disables Re-process while the document is %s",
    async (status) => {
      await openLoaded(makeDocument({ status, chunk_count: 0, processed_at: null }))

      const button = within(detail()).getByRole("button", { name: "Re-process" })
      expect(button).toBeDisabled()
      fireEvent.click(button)
      expect(reprocessCalls).toHaveLength(0)
    },
  )

  it.each(["ready", "failed"] as const)(
    "re-processes a %s document and shows pending at once",
    async (status) => {
      const document = makeDocument(
        status === "failed"
          ? {
              status,
              failure_code: "no_extractable_text",
              failure_message: "no extractable text",
              chunk_count: 0,
            }
          : { status },
      )
      await openLoaded(document)

      fireEvent.click(within(detail()).getByRole("button", { name: "Re-process" }))
      expect(reprocessCalls.map((call) => call.id)).toEqual([1])
      const pending = makeDocument({ status: "pending", chunk_count: document.chunk_count })
      await answerReprocess({ ok: true, document: pending })

      // Before any poll answers, the row and the detail already say pending.
      const listed = row("handbook.pdf")
      expect(listed).not.toBeNull()
      expect(within(listed!).getByText("pending")).toHaveAttribute("data-slot", "badge")
      expect(within(detail()).getByText("pending", { selector: "dd *, dd" })).toBeVisible()
      expect(within(detail()).getByRole("button", { name: "Re-process" })).toBeDisabled()
    },
  )

  it("keeps pending when a poll sent before the re-process answers with the old status", async () => {
    await openLoaded(makeDocument())

    // A poll goes out, then the re-process is accepted before that poll answers.
    await advance(15000)
    expect(listCalls).toHaveLength(1)
    fireEvent.click(within(detail()).getByRole("button", { name: "Re-process" }))
    await answerReprocess({ ok: true, document: makeDocument({ status: "pending" }) })
    await answerList([makeDocument()])

    expect(within(row("handbook.pdf")!).getByText("pending")).toBeVisible()
  })

  it("shows the message of a refused re-process", async () => {
    await openLoaded(makeDocument())

    fireEvent.click(within(detail()).getByRole("button", { name: "Re-process" }))
    await answerReprocess({
      ok: false,
      error: {
        code: "already_processing",
        message: "This document is already being processed.",
        existing_document: null,
      },
    })

    expect(within(detail()).getByText("This document is already being processed.")).toBeVisible()
    expect(within(row("handbook.pdf")!).getByText("ready")).toBeVisible()
  })

  it("shows a message when the re-process request fails", async () => {
    await openLoaded(makeDocument())

    fireEvent.click(within(detail()).getByRole("button", { name: "Re-process" }))
    const call = take(reprocessCalls, "reprocess")
    await act(async () => call.reject(new Error("network down")))

    expect(within(detail()).getByText("Could not re-process the document.")).toBeVisible()
  })

  it("asks to confirm a delete naming the document, and Cancel does nothing", async () => {
    await openLoaded(makeDocument())

    fireEvent.click(within(detail()).getByRole("button", { name: "Delete" }))
    const dialog = screen.getByRole("dialog")
    expect(dialog).toHaveTextContent("handbook.pdf")

    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }))
    await advance(0)
    expect(screen.queryByRole("dialog")).toBeNull()
    expect(deleteCalls).toHaveLength(0)
    expect(row("handbook.pdf")).not.toBeNull()
    expect(detail()).toBeVisible()
  })

  it("deletes after confirming, removing the row and closing the detail", async () => {
    const other = makeDocument({ id: 2, filename: "notes.md", file_type: "markdown" })
    await openLoaded(makeDocument(), [other, makeDocument()])

    fireEvent.click(within(detail()).getByRole("button", { name: "Delete" }))
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Delete" }))
    expect(deleteCalls.map((call) => call.id)).toEqual([1])
    await answerDelete({ ok: true })
    await advance(0)

    expect(screen.queryByRole("dialog")).toBeNull()
    expect(row("handbook.pdf")).toBeNull()
    expect(row("notes.md")).not.toBeNull()
    expect(screen.queryByRole("region", { name: "handbook.pdf" })).toBeNull()
  })

  it("shows the message of a refused delete", async () => {
    await openLoaded(makeDocument())

    fireEvent.click(within(detail()).getByRole("button", { name: "Delete" }))
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Delete" }))
    await answerDelete({
      ok: false,
      error: { code: "not_found", message: "No such document.", existing_document: null },
    })
    await advance(0)

    expect(within(detail()).getByText("No such document.")).toBeVisible()
  })

  it("shows a message when the delete request fails", async () => {
    await openLoaded(makeDocument())

    fireEvent.click(within(detail()).getByRole("button", { name: "Delete" }))
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Delete" }))
    const call = take(deleteCalls, "delete")
    await act(async () => call.reject(new Error("network down")))
    await advance(0)

    expect(within(detail()).getByText("Could not delete the document.")).toBeVisible()
    expect(row("handbook.pdf")).not.toBeNull()
  })
})
