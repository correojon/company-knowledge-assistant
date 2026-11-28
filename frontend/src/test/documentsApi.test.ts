import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import {
  deleteDocument,
  documentFileUrl,
  getDocument,
  listDocumentChunks,
  listDocuments,
  reprocessDocument,
  uploadDocument,
  type ApiError,
  type Chunk,
  type ChunkPage,
  type Document,
} from "@/api/documents"

const doc: Document = {
  id: 7,
  filename: "pump-manual.pdf",
  file_type: "pdf",
  size_bytes: 482113,
  status: "pending",
  failure_code: null,
  failure_message: null,
  chunk_count: 0,
  page_count: null,
  uploaded_at: "2026-11-28T09:15:02Z",
  processed_at: null,
}

describe("listDocuments", () => {
  const fetchMock = vi.fn<typeof fetch>()

  beforeEach(() => {
    fetchMock.mockReset()
    vi.stubGlobal("fetch", fetchMock)
  })

  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it("returns the typed items on 200", async () => {
    fetchMock.mockResolvedValue(Response.json({ items: [doc] }))

    const items: Document[] = await listDocuments()

    expect(items).toEqual([doc])
    expect(fetchMock).toHaveBeenCalledWith("/api/documents", expect.anything())
  })

  it("rejects on a non-2xx status", async () => {
    fetchMock.mockResolvedValue(Response.json({}, { status: 500 }))

    await expect(listDocuments()).rejects.toThrow("500")
  })

  it("rejects when fetch rejects", async () => {
    fetchMock.mockRejectedValue(new TypeError("Failed to fetch"))

    await expect(listDocuments()).rejects.toThrow("Failed to fetch")
  })
})

/** A minimal stand-in for XMLHttpRequest that a test drives by hand. */
class FakeXhr {
  static last: FakeXhr | undefined

  method = ""
  url = ""
  body: unknown = undefined
  status = 0
  responseText = ""
  readonly upload = {
    onprogress: null as ((event: ProgressEvent) => void) | null,
  }
  onload: (() => void) | null = null
  onerror: (() => void) | null = null
  onabort: (() => void) | null = null

  constructor() {
    FakeXhr.last = this
  }

  open(method: string, url: string) {
    this.method = method
    this.url = url
  }

  send(body: unknown) {
    this.body = body
  }

  progress(loaded: number, total: number) {
    this.upload.onprogress?.({ lengthComputable: true, loaded, total } as ProgressEvent)
  }

  respond(status: number, body: unknown) {
    this.status = status
    this.responseText = JSON.stringify(body)
    this.onload?.()
  }

  fail() {
    this.onerror?.()
  }
}

function current(): FakeXhr {
  if (!FakeXhr.last) throw new Error("no request was sent")
  return FakeXhr.last
}

describe("uploadDocument", () => {
  const file = new File(["%PDF-1.7 hello"], "pump-manual.pdf", { type: "application/pdf" })

  beforeEach(() => {
    FakeXhr.last = undefined
    vi.stubGlobal("XMLHttpRequest", FakeXhr)
  })

  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it("posts the file as multipart form data", () => {
    void uploadDocument(file)

    const xhr = current()
    expect(xhr.method).toBe("POST")
    expect(xhr.url).toBe("/api/documents")
    expect(xhr.body).toBeInstanceOf(FormData)
    expect((xhr.body as FormData).get("file")).toBe(file)
  })

  it("reports progress fractions", () => {
    const onProgress = vi.fn()
    void uploadDocument(file, onProgress)

    current().progress(25, 100)
    current().progress(100, 100)

    expect(onProgress.mock.calls).toEqual([[0.25], [1]])
  })

  it("resolves ok with the document on 202", async () => {
    const result = uploadDocument(file)
    current().respond(202, doc)

    await expect(result).resolves.toEqual({ ok: true, document: doc })
  })

  it.each([
    [409, "duplicate", { id: 3, filename: "pump-manual.pdf", status: "ready" }],
    [413, "too_large", null],
    [415, "unsupported_type", null],
    [422, "validation_error", null],
  ] as const)("resolves not ok with the ApiError body on %i", async (status, code, existing) => {
    const error: ApiError = { code, message: "Refused.", existing_document: existing }
    const result = uploadDocument(file)
    current().respond(status, error)

    await expect(result).resolves.toEqual({ ok: false, error })
  })

  it("rejects on another status", async () => {
    const result = uploadDocument(file)
    current().respond(500, { detail: "Internal Server Error" })

    await expect(result).rejects.toThrow("500")
  })

  it("rejects on a network error", async () => {
    const result = uploadDocument(file)
    current().fail()

    await expect(result).rejects.toThrow()
  })
})

describe("document detail and actions", () => {
  const fetchMock = vi.fn<typeof fetch>()

  beforeEach(() => {
    fetchMock.mockReset()
    vi.stubGlobal("fetch", fetchMock)
  })

  afterEach(() => {
    vi.unstubAllGlobals()
  })

  const notFound: ApiError = {
    code: "not_found",
    message: "Document not found.",
    existing_document: null,
  }
  const alreadyProcessing: ApiError = {
    code: "already_processing",
    message: "This document is already being processed.",
    existing_document: null,
  }

  it("getDocument returns the typed document on 200", async () => {
    fetchMock.mockResolvedValue(Response.json(doc))

    const result: Document = await getDocument(7)

    expect(result).toEqual(doc)
    expect(fetchMock).toHaveBeenCalledWith("/api/documents/7", expect.anything())
  })

  it("getDocument rejects on 404", async () => {
    fetchMock.mockResolvedValue(Response.json(notFound, { status: 404 }))

    await expect(getDocument(7)).rejects.toThrow("404")
  })

  it("listDocumentChunks sends offset and limit and returns the page", async () => {
    const chunk: Chunk = {
      id: 11,
      ordinal: 50,
      text: "Check the seal.",
      token_count: 4,
      heading: "Maintenance",
      page_start: 3,
      page_end: 4,
    }
    const page: ChunkPage = { items: [chunk], total: 51, offset: 50, limit: 50 }
    fetchMock.mockResolvedValue(Response.json(page))

    const result = await listDocumentChunks(7, 50, 50)

    expect(result).toEqual(page)
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/documents/7/chunks?offset=50&limit=50",
      expect.anything(),
    )
  })

  it("listDocumentChunks rejects on a non-2xx status", async () => {
    fetchMock.mockResolvedValue(Response.json(notFound, { status: 404 }))

    await expect(listDocumentChunks(7, 0, 50)).rejects.toThrow("404")
  })

  it("reprocessDocument posts and resolves ok with the document on 202", async () => {
    fetchMock.mockResolvedValue(Response.json(doc, { status: 202 }))

    await expect(reprocessDocument(7)).resolves.toEqual({ ok: true, document: doc })
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/documents/7/reprocess",
      expect.objectContaining({ method: "POST" }),
    )
  })

  it.each([
    [409, alreadyProcessing],
    [404, notFound],
  ] as const)("reprocessDocument resolves not ok with the ApiError on %i", async (status, error) => {
    fetchMock.mockResolvedValue(Response.json(error, { status }))

    await expect(reprocessDocument(7)).resolves.toEqual({ ok: false, error })
  })

  it("reprocessDocument rejects on another status", async () => {
    fetchMock.mockResolvedValue(Response.json({}, { status: 500 }))

    await expect(reprocessDocument(7)).rejects.toThrow("500")
  })

  it("deleteDocument sends DELETE and resolves ok on 204", async () => {
    fetchMock.mockResolvedValue(new Response(null, { status: 204 }))

    await expect(deleteDocument(7)).resolves.toEqual({ ok: true })
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/documents/7",
      expect.objectContaining({ method: "DELETE" }),
    )
  })

  it("deleteDocument resolves not ok with the ApiError on 404", async () => {
    fetchMock.mockResolvedValue(Response.json(notFound, { status: 404 }))

    await expect(deleteDocument(7)).resolves.toEqual({ ok: false, error: notFound })
  })

  it("deleteDocument rejects on another status", async () => {
    fetchMock.mockResolvedValue(Response.json({}, { status: 500 }))

    await expect(deleteDocument(7)).rejects.toThrow("500")
  })

  it("documentFileUrl points at the file route", () => {
    expect(documentFileUrl(7)).toBe("/api/documents/7/file")
  })
})
