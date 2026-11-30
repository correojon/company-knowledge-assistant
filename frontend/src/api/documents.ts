import type { components } from "./schema"

export type Document = components["schemas"]["Document"]
export type ApiError = components["schemas"]["ApiError"]
export type Chunk = components["schemas"]["Chunk"]
export type ChunkPage = components["schemas"]["ChunkPage"]

/** The answer to one upload: the stored document, or the server's reason for refusing it. */
export type UploadResult = { ok: true; document: Document } | { ok: false; error: ApiError }

/** The answer to a re-process request: the re-queued document, or why it was refused. */
export type ReprocessResult = { ok: true; document: Document } | { ok: false; error: ApiError }

/** The answer to a delete request: done, or why it was refused. */
export type DeleteResult = { ok: true } | { ok: false; error: ApiError }

// The statuses whose body is an ApiError (contracts/openapi-documents.yaml uploadDocument).
const REJECTION_STATUSES = new Set([409, 413, 415, 422])

/** Every document, newest first; rejects on network error, non-2xx or bad JSON. */
export async function listDocuments(signal?: AbortSignal): Promise<Document[]> {
  const response = await fetch("/api/documents", { signal })
  if (!response.ok) {
    throw new Error(`Listing documents failed with HTTP ${response.status}`)
  }
  const body = (await response.json()) as components["schemas"]["DocumentList"]
  return body.items
}

/**
 * Upload one file with XMLHttpRequest, because fetch cannot report upload progress (R13).
 * `onProgress` gets the fraction sent, from 0 to 1. Resolves with the document on 202 or
 * the ApiError on a rejection; rejects on a network error or any other response.
 */
export function uploadDocument(
  file: File,
  onProgress?: (fraction: number) => void,
): Promise<UploadResult> {
  return new Promise<UploadResult>((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    xhr.open("POST", "/api/documents")
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable && event.total > 0) onProgress?.(event.loaded / event.total)
    }
    xhr.onload = () => {
      const failed = () => new Error(`Upload failed with HTTP ${xhr.status}`)
      if (xhr.status !== 202 && !REJECTION_STATUSES.has(xhr.status)) {
        reject(failed())
        return
      }
      let body: unknown
      try {
        body = JSON.parse(xhr.responseText)
      } catch {
        reject(failed())
        return
      }
      resolve(
        xhr.status === 202
          ? { ok: true, document: body as Document }
          : { ok: false, error: body as ApiError },
      )
    }
    xhr.onerror = () => reject(new Error("Upload failed: network error"))
    xhr.onabort = () => reject(new Error("Upload aborted"))

    const form = new FormData()
    form.append("file", file)
    xhr.send(form)
  })
}

/** Read a JSON body, or throw when the response is not 2xx. */
async function jsonOrThrow<T>(response: Response, what: string): Promise<T> {
  if (!response.ok) {
    throw new Error(`${what} failed with HTTP ${response.status}`)
  }
  return (await response.json()) as T
}

/** One document; rejects on network error, non-2xx (including 404) or bad JSON. */
export async function getDocument(id: number, signal?: AbortSignal): Promise<Document> {
  const response = await fetch(`/api/documents/${id}`, { signal })
  return jsonOrThrow<Document>(response, "Loading the document")
}

/** A page of the document's pieces in document order; rejects like getDocument. */
export async function listDocumentChunks(
  id: number,
  offset: number,
  limit: number,
  signal?: AbortSignal,
): Promise<ChunkPage> {
  const query = new URLSearchParams({ offset: String(offset), limit: String(limit) })
  const response = await fetch(`/api/documents/${id}/chunks?${query.toString()}`, { signal })
  return jsonOrThrow<ChunkPage>(response, "Loading the pieces")
}

/**
 * Queue the stored file for processing again. Resolves with the document on 202, or the
 * ApiError on 404 or 409 (already_processing); rejects on a network error or any other response.
 */
export async function reprocessDocument(id: number): Promise<ReprocessResult> {
  const response = await fetch(`/api/documents/${id}/reprocess`, { method: "POST" })
  if (response.status === 202) {
    return { ok: true, document: (await response.json()) as Document }
  }
  if (response.status === 404 || response.status === 409) {
    return { ok: false, error: (await response.json()) as ApiError }
  }
  throw new Error(`Re-processing failed with HTTP ${response.status}`)
}

/**
 * Delete the document, its pieces and its stored file. Resolves ok on 204, or with the
 * ApiError on 404; rejects on a network error or any other response.
 */
export async function deleteDocument(id: number): Promise<DeleteResult> {
  const response = await fetch(`/api/documents/${id}`, { method: "DELETE" })
  if (response.status === 204) return { ok: true }
  if (response.status === 404) {
    return { ok: false, error: (await response.json()) as ApiError }
  }
  throw new Error(`Deleting failed with HTTP ${response.status}`)
}

/** Where the original file downloads from, as an attachment (use with `<a download>`). */
export function documentFileUrl(id: number): string {
  return `/api/documents/${id}/file`
}
