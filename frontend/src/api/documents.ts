import type { components } from "./schema"

export type Document = components["schemas"]["Document"]
export type ApiError = components["schemas"]["ApiError"]

/** The answer to one upload: the stored document, or the server's reason for refusing it. */
export type UploadResult = { ok: true; document: Document } | { ok: false; error: ApiError }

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
