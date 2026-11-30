import { act, fireEvent, render, screen, within } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import type { ApiError, Document, UploadResult } from "@/api/documents"
import { UploadDropzone } from "@/components/UploadDropzone"
import { UploadQueue } from "@/components/UploadQueue"
import { ACCEPTED_LINGER_MS, useUploadQueue } from "@/hooks/useUploadQueue"

// Each call parks here until the test settles it, so the test controls timing.
type Call = {
  file: File
  onProgress?: (fraction: number) => void
  resolve: (result: UploadResult) => void
  reject: (error: Error) => void
}
const calls: Call[] = []

vi.mock("@/api/documents", () => ({
  uploadDocument: (file: File, onProgress?: (fraction: number) => void) =>
    new Promise<UploadResult>((resolve, reject) => {
      calls.push({ file, onProgress, resolve, reject })
    }),
}))

function documentFor(file: File, id: number): Document {
  return {
    id,
    filename: file.name,
    file_type: "text",
    size_bytes: file.size,
    status: "pending",
    failure_code: null,
    failure_message: null,
    chunk_count: 0,
    page_count: null,
    uploaded_at: "2026-11-28T09:15:02Z",
    processed_at: null,
  }
}

function Harness({ onAccepted }: { onAccepted?: (document: Document) => void }) {
  const { items, addFiles, retry, dismiss } = useUploadQueue({ onAccepted })
  return (
    <>
      <UploadDropzone onFiles={addFiles} />
      <UploadQueue items={items} onRetry={retry} onDismiss={dismiss} />
    </>
  )
}

function files(count: number): File[] {
  return Array.from({ length: count }, (_, i) => new File([`body ${i}`], `file-${i}.txt`))
}

function dropzone() {
  return screen.getByRole("button", { name: /upload documents/i })
}

function queueItems() {
  return within(screen.getByRole("list", { name: "Uploads" })).queryAllByRole("listitem")
}

function item(name: string) {
  const found = queueItems().find((li) => li.textContent?.includes(name))
  if (!found) throw new Error(`no queue item for ${name}`)
  return within(found)
}

async function settle() {
  await act(async () => {})
}

beforeEach(() => {
  calls.length = 0
})

afterEach(() => {
  vi.useRealTimers()
})

describe("UploadQueue", () => {
  it("queues every dropped file by name", () => {
    render(<Harness />)

    fireEvent.drop(dropzone(), { dataTransfer: { files: files(5) } })

    expect(queueItems().map((li) => li.textContent)).toEqual(
      files(5).map((f) => expect.stringContaining(f.name)),
    )
  })

  it("queues every file chosen in the hidden multiple file input", () => {
    render(<Harness />)
    const input = screen.getByLabelText("Choose files")
    expect(input).toHaveAttribute("type", "file")
    expect(input).toHaveAttribute("multiple")

    fireEvent.change(input, { target: { files: files(5) } })

    expect(queueItems()).toHaveLength(5)
  })

  it("runs at most 3 uploads at once", async () => {
    render(<Harness />)

    fireEvent.drop(dropzone(), { dataTransfer: { files: files(5) } })
    await settle()
    expect(calls.map((c) => c.file.name)).toEqual(["file-0.txt", "file-1.txt", "file-2.txt"])
    expect(item("file-4.txt").getByText("waiting")).toBeInTheDocument()

    await act(async () => calls[0].resolve({ ok: true, document: documentFor(calls[0].file, 1) }))
    expect(calls).toHaveLength(4)

    await act(async () => calls[1].reject(new Error("Upload failed: network error")))
    expect(calls).toHaveLength(5)
  })

  it("shows uploading n%, then the status from the response", async () => {
    render(<Harness />)

    fireEvent.drop(dropzone(), { dataTransfer: { files: files(1) } })
    await settle()
    expect(item("file-0.txt").getByText("uploading 0%")).toBeInTheDocument()

    act(() => calls[0].onProgress?.(0.42))
    expect(item("file-0.txt").getByText("uploading 42%")).toBeInTheDocument()
    expect(item("file-0.txt").getByRole("progressbar")).toBeInTheDocument()

    await act(async () => calls[0].resolve({ ok: true, document: documentFor(calls[0].file, 1) }))
    expect(item("file-0.txt").getByText("pending")).toBeInTheDocument()
  })

  it("removes an accepted item after a short delay and reports it", async () => {
    vi.useFakeTimers()
    const onAccepted = vi.fn()
    render(<Harness onAccepted={onAccepted} />)

    fireEvent.drop(dropzone(), { dataTransfer: { files: files(1) } })
    await settle()
    const accepted = documentFor(calls[0].file, 1)
    await act(async () => calls[0].resolve({ ok: true, document: accepted }))
    expect(onAccepted).toHaveBeenCalledWith(accepted)
    expect(queueItems()).toHaveLength(1)

    act(() => vi.advanceTimersByTime(ACCEPTED_LINGER_MS))
    expect(queueItems()).toHaveLength(0)
  })

  // One example per rejection code, with the server's messages (data-model.md).
  const rejections: ApiError[] = [
    {
      code: "duplicate",
      message: 'This file is already in the library as "handbook.pdf".',
      existing_document: { id: 7, filename: "handbook.pdf", status: "ready" },
    },
    { code: "too_large", message: "The file is larger than the 25 MB limit.", existing_document: null },
    {
      code: "unsupported_type",
      message:
        "This file type is not supported. Supported types: PDF, DOCX, Markdown (.md, .markdown), plain text (.txt).",
      existing_document: null,
    },
    { code: "empty_file", message: "The file is empty.", existing_document: null },
  ]

  it.each(rejections)(
    "shows the $code message next to the file and keeps it until dismissed",
    async (error) => {
      vi.useFakeTimers()
      render(<Harness />)

      fireEvent.drop(dropzone(), { dataTransfer: { files: files(1) } })
      await settle()
      await act(async () => calls[0].resolve({ ok: false, error }))

      const rejected = item("file-0.txt")
      expect(rejected.getByText("file-0.txt")).toBeVisible()
      expect(rejected.getByText(error.message)).toBeVisible()

      // Unlike an accepted item, a rejection does not leave on its own.
      act(() => vi.advanceTimersByTime(ACCEPTED_LINGER_MS * 10))
      expect(queueItems()).toHaveLength(1)

      fireEvent.click(rejected.getByRole("button", { name: "Dismiss file-0.txt" }))
      expect(queueItems()).toHaveLength(0)
    },
  )

  it("lets the other files of the same drop carry on after a rejection", async () => {
    render(<Harness />)

    fireEvent.drop(dropzone(), { dataTransfer: { files: files(4) } })
    await settle()
    await act(async () => calls[0].resolve({ ok: false, error: rejections[0] }))
    await act(async () => calls[1].resolve({ ok: true, document: documentFor(calls[1].file, 2) }))

    expect(item("file-0.txt").getByText(rejections[0].message)).toBeVisible()
    expect(item("file-1.txt").getByText("pending")).toBeInTheDocument()
    expect(item("file-2.txt").getByText("uploading 0%")).toBeInTheDocument()
    expect(item("file-3.txt").getByText("uploading 0%")).toBeInTheDocument()
    expect(calls.map((c) => c.file.name)).toEqual([
      "file-0.txt",
      "file-1.txt",
      "file-2.txt",
      "file-3.txt",
    ])
  })

  it("renders file names and messages as text, never as HTML", async () => {
    const { container } = render(<Harness />)
    const name = "<img src=x onerror=alert(1)>.txt"

    fireEvent.drop(dropzone(), { dataTransfer: { files: [new File(["x"], name)] } })
    await settle()
    const message = 'This file is already in the library as "<b>bold</b>".'
    await act(async () =>
      calls[0].resolve({
        ok: false,
        error: { code: "duplicate", message, existing_document: null },
      }),
    )

    expect(item(name).getByText(message)).toBeVisible()
    expect(container.querySelector("img, b")).toBeNull()
  })

  it("test_network_error_offers_retry", async () => {
    render(<Harness />)

    fireEvent.drop(dropzone(), { dataTransfer: { files: files(1) } })
    await settle()
    await act(async () => calls[0].reject(new Error("Upload failed: network error")))
    expect(item("file-0.txt").getByText(/Upload failed/)).toBeVisible()

    fireEvent.click(item("file-0.txt").getByRole("button", { name: "Retry" }))
    await settle()
    expect(calls).toHaveLength(2)
    expect(calls[1].file.name).toBe("file-0.txt")
    expect(item("file-0.txt").getByText("uploading 0%")).toBeInTheDocument()
  })

  it("lets the keyboard reach the drop area and open the file picker", () => {
    render(<Harness />)
    const area = dropzone()
    const input = screen.getByLabelText<HTMLInputElement>("Choose files")
    const click = vi.spyOn(input, "click")

    area.focus()
    expect(area).toHaveFocus()
    fireEvent.keyDown(area, { key: "Enter" })
    fireEvent.keyDown(area, { key: " " })

    expect(click).toHaveBeenCalledTimes(2)
  })
})
